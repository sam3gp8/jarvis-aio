"""Presence-follow — "the house follows you" (Deepen Ambient Presence #3).

As an identified resident moves between rooms, this computes what it would take to
FOLLOW them: move the media that was playing in the room they left onto a speaker
in the room they entered. SHADOW by default — it logs the would-be plan through
the kernel actuator seam's :func:`actuation.plan_shadow` and actuates NOTHING. The
owner-gated :data:`PRESENCE_FOLLOW_ENFORCE` flip turns that logged plan into a real
one-step ``media_player.play_media`` through the universal actuator seam
(:func:`actuation.execute_actuator`) — never flipped autonomously.

Entirely best-effort and off every authoritative path; honours the
``person_whereabouts`` master switch and only follows identified residents. It
keeps its OWN last-room tracker so it never races the observer's movement context.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Owner-gated, DEFAULT OFF. False (default): presence-follow only SHADOW-logs what
# it would move. True: it executes a one-step play_media on the target through the
# actuator seam. Registered in enforcement.py so the owner flips it from the panel
# Governance tab. Never flipped autonomously.
PRESENCE_FOLLOW_ENFORCE = False

# SHADOW master (module side). The ``presence_follow`` config key (default on) and
# the person_whereabouts master also gate it; any one off disables it.
PRESENCE_FOLLOW_SHADOW = True

# How often run() actually acts, in seconds — owner-tunable via the
# ``presence_follow_interval`` config key. A fast default so the lights a resident's
# arrival turns on (and the vacate sweep that darkens the room they left) keep up
# with them; clamped to a sane floor/ceiling. The scheduler ticks at the floor and
# re-reads this each tick (see __init__), so a change from the panel takes effect
# within a couple of seconds without a restart.
DEFAULT_INTERVAL_S = 3
MIN_INTERVAL_S = 2
MAX_INTERVAL_S = 300


def tick_interval() -> int:
    """The presence-follow cadence in seconds: the owner's
    ``presence_follow_interval`` clamped to ``[MIN_INTERVAL_S, MAX_INTERVAL_S]``,
    defaulting to ``DEFAULT_INTERVAL_S``. A blank/invalid value falls back to the
    default. Never raises."""
    try:
        from . import jarvis_config
        raw = jarvis_config.get("presence_follow_interval", DEFAULT_INTERVAL_S)
    except Exception:   # pragma: no cover - defensive
        return DEFAULT_INTERVAL_S
    try:
        v = int(float(raw))
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_S
    return max(MIN_INTERVAL_S, min(MAX_INTERVAL_S, v))

# Presence-follow's OWN last-room snapshot — independent of presence._LAST_ROOM so
# the two movement consumers never consume each other's transitions.
_FOLLOW_LAST_ROOM: dict = {}

# In-memory shadow tally (resets on restart) — the evidence a later owner-gated
# PRESENCE_FOLLOW_ENFORCE flip is earned against: how often "the house would follow
# you" has fired (media + lights), broken down by person and room, with a sample of
# the most recent plan. Surfaced via :func:`follow_summary` (diagnostics + the panel
# Governance tab). Observe-only bookkeeping; never affects whether a follow happens.
_FOLLOW_SHADOW_KEY = "_presence_follow_shadow"


def _fresh_tally() -> dict:
    return {"ticks": 0, "transitions": 0, "media_follows": 0, "light_follows": 0,
            "light_offs": 0, "home_offs": 0,
            "by_person": {}, "by_room": {}, "last": None}


# Leave-home edge tracker: the home's occupancy as of the LAST tick, so the
# all-lights-off step fires only on the home→empty transition — not every tick
# while the house stays empty. None (never observed) and True (someone was home)
# both mean "may fire this tick"; False means we already darkened the house on a
# previous tick. Independent of presence._LAST_ROOM.
_HOME_OCCUPIED: dict = {"v": None}

# Leave-home RE-SWEEP cadence. The all-off fires immediately on the home→empty
# edge, then re-checks at most this often while the house STAYS empty — so a light
# that comes on AFTER everyone has left (a schedule, another automation, a stray
# actuation, a restart while out) is still turned off, not left on until someone
# returns. This is the only off-path for a room with a motion-only sensor or none
# (the per-room vacancy sweep needs an occupancy/presence sensor). Bounded so a
# light that keeps coming back on can't make us issue turn_off every tick.
_HOME_OFF_RESWEEP_S = 60.0
_HOME_OFF_LAST: dict = {"ts": 0.0}

# Anti-fight set: lights the leave-home all-off has already turned off during the
# CURRENT away period. The re-sweep skips a light that is back on but is in here —
# something (an away-mode/holiday schedule, another automation, a JARVIS alert)
# re-enabled it on purpose, so we yield rather than override it every minute.
# Cleared when the house is occupied again (a fresh away period starts empty).
_HOME_OFF_DONE: set = set()

# Whole-home vacancy edge tracker: the set of rooms an occupancy/presence sensor
# reported OCCUPIED as of the LAST tick (keyed by lowercased area name). A room
# that was occupied and now AFFIRMATIVELY reads clear is seeded for the vacate
# sweep — so the lights go out when the people in ANY room leave, not only a room
# a resident was identified moving out of (which misses a move to an untracked
# spot, a guest, or leaving the house directly). A room whose sensors merely went
# unavailable is NOT here (presence.presence_room_status omits it), so losing
# sight of a room never darkens it. Resets on restart; independent of
# presence._LAST_ROOM.
_OCCUPIED_ROOMS_PREV: set = set()

# Rooms a resident has LEFT that we still want to darken once they empty. The
# arrive/media follow is edge-triggered on the move, but darkening the room left
# behind must WAIT: at the instant of the move that room almost always still reads
# occupied (mmWave/motion sensors hold "on" for seconds-to-minutes after the last
# motion), so a one-shot vacate at the transition misses nearly every time. So a
# room a resident leaves is remembered here and the vacate is RETRIED every tick
# until the room reads empty (lights go out), the person returns (cancelled), or
# it ages out. Keyed by lower-cased room; value carries the original room string
# (for the actuation/tally) and who left. Independent of presence._LAST_ROOM.
_PENDING_VACATE: dict = {}
_PENDING_VACATE_MAX = 64
# Stop retrying a room that never clears or never had follow-lights on after this
# long (lights turned off by hand, a sensor stuck "on", etc.). Seconds.
_VACATE_TTL = 1800.0

# How fresh a camera/last-known placement must be to keep a room "occupied" when
# that room's own occupancy/presence sensor reads clear. Older than this, the live
# clear sensor wins (a stale sighting no longer holds the lights on); within it, a
# just-seen/just-heard person still holds, so nobody present is left in the dark.
# Seconds.
_CLEAR_OVERRIDE_FRESH_S = 60.0

# Lights JARVIS's own light-follow turned ON (by entity id) — the set the
# continuous vacancy sweep (:func:`_sweep_clear_rooms`) is allowed to turn back
# OFF once the room is empty. This is what lets the sweep re-darken a room JARVIS
# itself keeps re-lighting (the fused camera/inference follow-you is more
# sensitive than the occupancy sensor that would clear it) WITHOUT ever fighting a
# light a person or another automation switched on in an empty room — those are
# never in here. Entries are pruned the moment a light is no longer on (we or
# anyone turned it off, or it went unavailable), so the set stays current and
# bounded. A light re-lit by a genuine room entry is added again then, and at that
# instant the room reads occupied, so nothing darkens it until it empties once
# more. The set is PERSISTED (see below) so a restart still knows which lights
# JARVIS turned on and can darken a now-empty room that was lit before the reboot.
_FOLLOW_LIT: set = set()

# Durable backing for _FOLLOW_LIT so it survives a restart (the whole point of
# Sam's "Jarvis doesn't remember what lights it turned prior to restart"). Loaded
# once per process at the top of run(); re-saved only when the set changes.
_FOLLOW_LIT_LOADED = False          # have we restored from disk this process yet?
_FOLLOW_LIT_SAVED: set = set()      # last snapshot written, so we don't write every tick


def _follow_lit_path(hass=None) -> str:
    from .paths import config_path_str
    return config_path_str("jarvis", "follow_lit.json", hass=hass)


def _follow_lit_persist(hass=None) -> None:
    """Write the JARVIS-lit set to its durable file (atomic temp+replace) so the
    next boot knows which lights to darken once their room is empty. Updates the
    saved snapshot. Never raises (blocking I/O — call via the executor)."""
    try:
        import json
        import os
        payload = {"saved_at": time.time(), "lights": sorted(_FOLLOW_LIT)}
        path = _follow_lit_path(hass)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp, path)
        _FOLLOW_LIT_SAVED.clear()
        _FOLLOW_LIT_SAVED.update(_FOLLOW_LIT)
    except Exception as exc:   # pragma: no cover - defensive
        _LOGGER.debug("follow_lit persist failed: %s", exc)


def _follow_lit_load(hass=None):
    """Return the persisted JARVIS-lit set, or ``None`` when NO record exists yet —
    a fresh install, or the first boot after updating from a version that didn't
    track this — so the caller can bootstrap from the lights that are on right now.
    A present-but-empty or unreadable file returns an empty set (a record exists;
    do not bootstrap). Blocking I/O — call via the executor. Never raises."""
    try:
        import json
        with open(_follow_lit_path(hass), encoding="utf-8") as f:
            payload = json.load(f)
        return set(payload.get("lights") or [])
    except FileNotFoundError:
        return None                     # no record yet → bootstrap
    except Exception as exc:   # pragma: no cover - defensive
        _LOGGER.debug("follow_lit load failed: %s", exc)
        return set()                    # unreadable → treat as empty, don't adopt


def _bootstrap_follow_lit(hass) -> None:
    """First run with no persisted record: adopt the follow-lights that are ON in a
    room an occupancy sensor AFFIRMATIVELY reads clear as JARVIS-lit, so a room that
    was already lit before the record existed (e.g. right after updating from an
    older version) is darkened too, not left on forever. Only clear rooms, only
    follow-managed on-lights; the sweep's :func:`_room_is_vacant` gate still has the
    final say before anything is turned off. One-time. Never raises."""
    try:
        from . import presence
        status = presence.presence_room_status(hass)
    except Exception:   # pragma: no cover - defensive
        return
    try:
        for room, state in status.items():
            if state != "clear":
                continue
            for e in _follow_lights_in_room(hass, room):
                st = hass.states.get(e)
                if st is not None and st.state == "on":
                    _FOLLOW_LIT.add(e)
    except Exception:   # pragma: no cover - defensive
        pass


async def _restore_follow_lit(hass) -> None:
    """Once per process, restore the JARVIS-lit set from disk (or bootstrap from the
    lights on now when there is no record yet), then persist it so a record always
    exists from here on. No-op where the host can't run blocking work in an executor
    (the unit-test fakes), so the in-memory behaviour is unchanged there. Never
    raises."""
    global _FOLLOW_LIT_LOADED
    if _FOLLOW_LIT_LOADED:
        return
    ex = getattr(hass, "async_add_executor_job", None)
    if ex is None:
        return
    _FOLLOW_LIT_LOADED = True
    try:
        restored = await ex(_follow_lit_load, hass)
    except Exception:   # pragma: no cover - defensive
        restored = set()
    if restored is None:
        _bootstrap_follow_lit(hass)     # no record yet → adopt lit empty rooms once
    else:
        _FOLLOW_LIT.update(restored)
    _FOLLOW_LIT_SAVED.clear()
    _FOLLOW_LIT_SAVED.update(_FOLLOW_LIT)
    try:
        await ex(_follow_lit_persist, hass)
    except Exception:   # pragma: no cover - defensive
        pass


def _note_departure(person: Optional[str], from_room: Optional[str],
                    to_room: Optional[str]) -> None:
    """Record that ``person`` left ``from_room`` (so its lights are darkened once
    it empties) and cancel any pending darkening of the room they just ENTERED (a
    resident is back in it). Bounded; never raises."""
    try:
        if to_room:
            _PENDING_VACATE.pop(str(to_room).lower(), None)
        if from_room:
            key = str(from_room).lower()
            if key not in _PENDING_VACATE:
                _PENDING_VACATE[key] = {"person": person, "room": from_room,
                                        "ts": time.time()}
        if len(_PENDING_VACATE) > _PENDING_VACATE_MAX:
            oldest = min(_PENDING_VACATE.items(),
                         key=lambda kv: kv[1].get("ts", 0.0))
            _PENDING_VACATE.pop(oldest[0], None)
    except Exception:   # pragma: no cover - defensive
        pass


def _seed_vacancy_from_sensors(hass) -> None:
    """Seed the vacate sweep for every room that an occupancy/presence sensor
    reported occupied on a previous tick and now AFFIRMATIVELY reads clear — the
    widen-to-all-of-HA half: lights go out when the people in ANY room leave, not
    only a room a resident was identified moving out of. Edge-triggered via
    :data:`_OCCUPIED_ROOMS_PREV`. A room whose sensors merely went unavailable
    (no 'clear' reading) is NOT seeded — losing sight of a room is not proof it is
    empty — and a PIR-only or sensor-less room never enters the occupied set at
    all (see :func:`presence.presence_room_status`). The sweep's
    :func:`_room_is_vacant` gate is still the final say before anything darkens.
    Best-effort; never raises."""
    try:
        from . import presence
        status = presence.presence_room_status(hass)
    except Exception:   # pragma: no cover - defensive
        return
    try:
        occupied_now = {r for r, s in status.items() if s == "occupied"}
        clear_now = {r for r, s in status.items() if s == "clear"}
        for room in (_OCCUPIED_ROOMS_PREV & clear_now):
            _note_departure(None, room, None)   # person unknown; vacate on empty
        _OCCUPIED_ROOMS_PREV.clear()
        _OCCUPIED_ROOMS_PREV.update(occupied_now)
    except Exception:   # pragma: no cover - defensive
        pass


def _follow_store(hass) -> dict:
    """The presence-follow shadow tally dict in ``hass.data`` (created on first
    use). Never raises — returns a throwaway tally if ``hass.data`` is unavailable,
    so tally bookkeeping can never break the follow itself."""
    try:
        return hass.data.setdefault(DOMAIN, {}).setdefault(
            _FOLLOW_SHADOW_KEY, _fresh_tally())
    except Exception:   # pragma: no cover - defensive
        return _fresh_tally()


def _bump(store: dict, person: Optional[str], room: Optional[str], kind: str):
    """Count one follow step of ``kind`` ('media'/'light') against ``person`` and
    ``room`` in the tally. Defensive — unknowns bucket under '?'."""
    bp = store["by_person"].setdefault(person or "?", {"media": 0, "light": 0})
    bp[kind] = bp.get(kind, 0) + 1
    br = store["by_room"].setdefault(room or "?", {"media": 0, "light": 0})
    br[kind] = br.get(kind, 0) + 1


def _explain_on_lights(hass, limit: int = 25) -> list:
    """Diagnostics: for every follow-managed light currently ON, say WHY the
    empty-room sweep has not turned it off — so a "a light is still on" report is
    settled from the device state instead of guessed from the code. Read-only; it
    never actuates and never raises.

    Per light: its ``room``, whether JARVIS lit it (``jarvis_lit`` — only those the
    sweep may ever darken), the room's occupancy reading (``room_status``:
    ``occupied`` / ``clear`` / ``no_sensor``), whether the room is vacant by every
    signal (``vacant``), and a one-word ``reason``:

    - ``not_jarvis_lit`` — a person or another automation turned it on; left alone.
    - ``no_occupancy_sensor`` — the room has no occupancy/presence sensor to read
      clear, so the continuous sweep can never act (only a real departure can).
    - ``room_occupied`` — the occupancy sensor still reads the room occupied.
    - ``seen_present`` — the sensor reads clear but the fused model / a camera still
      places someone there, so the fail-closed vacancy gate holds the light on.
    - ``sweep_should_darken`` — JARVIS-lit, clear AND vacant: the sweep is turning
      it off. If such a light is STILL on in the next report, a turn-off is failing
      (the retry path), which this reason isolates from every other cause above.
    """
    out: list = []
    try:
        on = _all_lights_on(hass)
    except Exception:   # pragma: no cover - defensive
        return out
    if not on:
        return out
    try:
        from . import presence, audio_routing
    except Exception:   # pragma: no cover - defensive
        return out
    try:
        status = presence.presence_room_status(hass)
    except Exception:   # pragma: no cover - defensive
        status = {}
    try:
        loc = presence.per_person_locations(hass)
    except Exception:   # pragma: no cover - defensive
        loc = {}
    for e in on[:limit]:
        try:
            room = presence._area_room_name(hass, audio_routing.entity_area(hass, e))
        except Exception:   # pragma: no cover - defensive
            room = None
        jlit = e in _FOLLOW_LIT
        rs = status.get(room) if room else None
        room_status = rs if rs in ("occupied", "clear") else (
            "no_sensor" if room else "unknown")
        try:
            vacant = bool(_room_is_vacant(hass, loc or {}, room)) if room else False
        except Exception:   # pragma: no cover - defensive
            vacant = False
        if not jlit:
            reason = "not_jarvis_lit"
        elif room_status == "no_sensor":
            reason = "no_occupancy_sensor"
        elif room_status == "occupied":
            reason = "room_occupied"
        elif not vacant:
            reason = "seen_present"
        else:
            reason = "sweep_should_darken"
        out.append({"entity_id": e, "room": room, "jarvis_lit": jlit,
                    "room_status": room_status, "vacant": vacant, "reason": reason})
    return out


def follow_summary(hass) -> dict:
    """The presence-follow shadow tally for diagnostics / the panel Governance tab:
    the current enforce + shadow + enabled state, plus how often a follow would have
    fired (media / lights), by person and room, and the most recent plan sample.
    Also ``on_lights`` — why each follow-managed light that is on has not been swept
    off (see :func:`_explain_on_lights`), so a "still on" report is conclusive.
    Mirrors :func:`authority_bridge.parity_summary`. Never raises (9.229.0)."""
    out = {
        "enforce": bool(PRESENCE_FOLLOW_ENFORCE),
        "shadow": bool(PRESENCE_FOLLOW_SHADOW),
    }
    try:
        out["enabled"] = bool(_enabled())
    except Exception:   # pragma: no cover - defensive
        out["enabled"] = None
    try:
        store = (hass.data.get(DOMAIN) or {}).get(_FOLLOW_SHADOW_KEY)
        if store:
            out.update({
                "ticks": store.get("ticks", 0),
                "transitions": store.get("transitions", 0),
                "media_follows": store.get("media_follows", 0),
                "light_follows": store.get("light_follows", 0),
                "light_offs": store.get("light_offs", 0),
                "home_offs": store.get("home_offs", 0),
                "pending_vacate": len(_PENDING_VACATE),
                "by_person": dict(store.get("by_person", {})),
                "by_room": dict(store.get("by_room", {})),
                "last": store.get("last"),
            })
    except Exception:   # pragma: no cover - defensive
        pass
    try:
        out["on_lights"] = _explain_on_lights(hass)
    except Exception:   # pragma: no cover - defensive
        pass
    return out


def _enabled() -> bool:
    """Whether presence-follow runs at all (shadow logging included): the module
    SHADOW flag AND the ``presence_follow`` config key (default on) AND the
    ``person_whereabouts`` master. Never raises."""
    if not PRESENCE_FOLLOW_SHADOW:
        return False
    try:
        from . import presence
        if not presence._whereabouts_enabled():
            return False
        from . import jarvis_config
        return bool(jarvis_config.get("presence_follow", True))
    except Exception:   # pragma: no cover - defensive
        return True


def _follow_allowlist(key: str) -> set:
    """The owner's chosen entity_ids for one follow channel (``follow_lights`` /
    ``follow_speakers``), as a set. An EMPTY set means "no restriction — use every
    entity in the room" (the default and backward-compatible behaviour). Accepts a
    bare string or a list from the config store. Never raises."""
    try:
        from . import jarvis_config
        v = jarvis_config.get(key, None)
    except Exception:   # pragma: no cover - defensive
        return set()
    if not v:
        return set()
    if isinstance(v, str):
        v = [v]
    try:
        return {str(e) for e in v if e}
    except Exception:   # pragma: no cover - defensive
        return set()


def _restrict(entities, allow: set) -> list:
    """``entities`` filtered to the owner's allowlist, or unchanged when the
    allowlist is empty (opt-in restriction). Order preserved. Never raises."""
    try:
        if not allow:
            return list(entities)
        return [e for e in entities if e in allow]
    except Exception:   # pragma: no cover - defensive
        return list(entities)


def _follow_exclude_lights() -> set:
    """Lights the owner has EXCLUDED from follow-you (``follow_exclude_lights``).
    Presence-follow never turns one of these ON when a resident enters a room, and
    never turns one OFF in the per-room vacate / clear-room sweeps — the house just
    leaves them to you as you move between rooms (the living-room ceiling light that
    is too bright over the TV, say). They stay fully controllable on command: the
    agent and local-engine control paths don't consult this, so "turn on/off the
    ceiling light" still works. The leave-home all-off (:func:`_all_lights_on`) is a
    separate safety behaviour and still applies, so leaving the house turns
    everything off. An empty / absent value excludes nothing (the default). Accepts a
    bare string or a list. Never raises."""
    return _follow_allowlist("follow_exclude_lights")


def _follow_lights_in_room(hass, room) -> list:
    """``light.*`` in ``room`` that follow-you may act on: every light in the room,
    or — when the owner set a ``follow_lights`` allowlist — only those, and in either
    case MINUS any light on the ``follow_exclude_lights`` list (which presence-follow
    leaves alone, never turning it on as you enter or off as you leave). This is the
    single gate for the arrive (turn-on) and per-room vacate (turn-off) halves, so an
    excluded light is untouched by both while staying controllable on command."""
    from . import audio_routing
    lights = _restrict(audio_routing.lights_in_room(hass, room),
                       _follow_allowlist("follow_lights"))
    excl = _follow_exclude_lights()
    if excl:
        return [e for e in lights if e not in excl]
    return lights


def _follow_speakers_in_room(hass, room) -> list:
    """Speakers in ``room`` the owner has allowed for follow-you (all of them when
    no speaker allowlist is set)."""
    from . import audio_routing
    return _restrict(audio_routing.speakers_in_room(hass, room),
                     _follow_allowlist("follow_speakers"))


def _playing_source(hass, room: str):
    """An actively-playing media_player in ``room`` with a resumable content id —
    the source of a follow. Returns ``(entity_id, content_id, content_type)`` or
    ``None``. Never raises."""
    try:
        for mp in _follow_speakers_in_room(hass, room):
            st = hass.states.get(mp)
            if st is None or st.state != "playing":
                continue
            cid = st.attributes.get("media_content_id")
            ctype = st.attributes.get("media_content_type")
            if cid and ctype:
                return (mp, str(cid), str(ctype))
    except Exception:   # pragma: no cover - defensive
        pass
    return None


def _target_player(hass, room: str) -> Optional[str]:
    """A speaker in the room the person entered, to receive the follow, or None —
    restricted to the owner's follow-you speaker allowlist when one is set."""
    try:
        spk = _follow_speakers_in_room(hass, room)
        return spk[0] if spk else None
    except Exception:   # pragma: no cover - defensive
        return None


def follow_plan(hass, person: str, from_room: Optional[str], to_room: Optional[str]) -> Optional[dict]:
    """What following ``person`` from ``from_room`` → ``to_room`` would do: move the
    media playing in from_room onto a speaker in to_room. Returns
    ``{person, source, target, media_content_id, media_content_type}`` or ``None``
    when there is nothing to follow (no from_room, nothing playing there, no target
    speaker, or target == source). Pure-ish (reads states); never raises."""
    if not from_room or not to_room:
        return None
    try:
        src = _playing_source(hass, from_room)
        if not src:
            return None
        tgt = _target_player(hass, to_room)
        if not tgt or tgt == src[0]:
            return None
        return {"person": person, "source": src[0], "target": tgt,
                "media_content_id": src[1], "media_content_type": src[2]}
    except Exception:   # pragma: no cover - defensive
        return None


def light_follow_plan(hass, to_room: Optional[str]) -> Optional[dict]:
    """The light half of "the house follows you": the lights to turn on so the
    room a resident just entered isn't dark. Returns ``{room, targets}`` for the
    ``light.*`` entities in ``to_room`` that are currently OFF, or ``None`` (no
    room, no lights there, or they're all already on). Reads state only; never
    raises (9.228.0)."""
    if not to_room:
        return None
    try:
        off = []
        for e in _follow_lights_in_room(hass, to_room):
            st = hass.states.get(e)
            if st is not None and st.state == "off":
                off.append(e)
        if not off:
            return None
        return {"room": to_room, "targets": off}
    except Exception:   # pragma: no cover - defensive
        return None


def _fresh_fix_in_room(loc: dict, room: str, max_age: float) -> bool:
    """Whether the fused whereabouts model places someone in ``room`` by a CURRENT
    fix — seen or heard there within ``max_age`` seconds. A placement with an older
    or unknown age is treated as stale.

    An AMBIGUOUS camera sighting never counts: the floor plan says that camera's
    field of view spans more than one room (presence flags it via
    ``per_person_locations``), so a person it saw may be standing in the next room,
    not this one — it must not hold this room's lights on while the room's own radar
    reads clear. A spoke/inferred fix, or an unambiguous single-room camera, still
    holds. Never raises."""
    try:
        for p in (loc.get("people") or []):
            if p.get("room") != room:
                continue
            if p.get("basis") == "face" and p.get("ambiguous"):
                continue   # camera's FOV spans rooms — can't confirm THIS one
            age = p.get("age_s")
            if isinstance(age, (int, float)) and age <= max_age:
                return True
    except Exception:   # pragma: no cover - defensive
        return False
    return False


def _room_is_vacant(hass, loc: dict, room: Optional[str]) -> bool:
    """Whether ``room`` holds nobody NOW — the safety gate before darkening a room
    a resident just left. True only when no person is currently placed there by the
    fused whereabouts model AND no occupancy/presence sensor reports the room
    occupied (so a still-present housemate or guest keeps the lights on). Fail
    CLOSED — any uncertainty returns False, so a room is never darkened on doubt.

    A dedicated occupancy/presence sensor (mmWave/radar — it detects a SEATED
    person, unlike a bare PIR, which is why :func:`presence.presence_room_status`
    counts only that family) reading ``clear`` NOW is authoritative that the room is
    empty: it overrides a STALE camera / last-known placement that would otherwise
    pin a person here indefinitely (a face the camera saw minutes ago while the
    radar reads clear = they have left — exactly Sam's dining room: occupancy Clear,
    lights held on by a 4-minute-old sighting). A FRESH fix — someone seen or heard
    there within :data:`_CLEAR_OVERRIDE_FRESH_S` — still holds, so a person actually
    present (e.g. briefly in a radar blind spot) is never left in the dark. The one
    fresh fix that does NOT hold is an AMBIGUOUS camera sighting: when the floor plan
    shows that camera's field of view spans into another room, the person it saw may
    be next door (Sam's dining camera also frames the living room), so it cannot keep
    these lights on against the room's own clear radar — see :func:`_fresh_fix_in_room`
    and :func:`presence._attribute_face_room`. A room with NO working occupancy sensor
    (sensor absent / all unavailable) keeps the old fail-closed behaviour: any
    placement, camera included, holds it. Never raises."""
    if not room:
        return False
    try:
        from . import presence
        try:
            sensor_clear = presence.presence_room_status(hass).get(room) == "clear"
        except Exception:   # pragma: no cover - defensive
            sensor_clear = False
        if presence.people_in_room(loc, room):
            # Someone is placed here. Hold the room UNLESS a working occupancy
            # sensor reads clear and the only placement is stale.
            if not sensor_clear or _fresh_fix_in_room(loc, room, _CLEAR_OVERRIDE_FRESH_S):
                return False                   # present (or the sensor can't vouch for empty)
        summ = presence.get_presence_summary(hass)
        if room in (summ.get("rooms") or {}):
            return False                       # a presence sensor still sees someone
        return True
    except Exception:   # pragma: no cover - defensive
        return False


def vacate_plan(hass, loc: dict, from_room: Optional[str]) -> Optional[dict]:
    """The light half of "the house lets go of you": the lights to turn OFF in a
    room a resident just LEFT, once that room is empty. Returns ``{room, targets}``
    for the ``light.*`` entities in ``from_room`` that are currently ON, or ``None``
    (no from_room, the room is still occupied, no lights there, or they're all
    already off). Reads state only; never raises."""
    if not from_room:
        return None
    try:
        if not _room_is_vacant(hass, loc, from_room):
            return None
        on = []
        for e in _follow_lights_in_room(hass, from_room):
            st = hass.states.get(e)
            if st is not None and st.state == "on":
                on.append(e)
        if not on:
            return None
        return {"room": from_room, "targets": on}
    except Exception:   # pragma: no cover - defensive
        return None


def _all_lights_on(hass) -> list:
    """Every ``light.*`` entity that is currently ON, skipping user-excluded ones
    and voice-satellite status rings (:func:`audio_routing.is_satellite_status_light`
    — JARVIS's own puck LEDs are not room lights) — the targets of the leave-home
    all-off step. Honours the owner's ``follow_lights`` allowlist when one is set (so
    leaving home turns off only the lights chosen for follow-you); otherwise every
    light in the house. Never raises."""
    try:
        from .entity_filter import is_excluded as _excl
    except Exception:   # pragma: no cover - defensive
        _excl = lambda _h, _e: False
    try:
        from . import audio_routing
        _is_ring = audio_routing.is_satellite_status_light
    except Exception:   # pragma: no cover - defensive
        _is_ring = lambda _h, _e: False
    allow = _follow_allowlist("follow_lights")
    on = []
    try:
        for st in hass.states.async_all("light"):
            if st.state != "on":
                continue
            if _excl(hass, st.entity_id):
                continue
            if _is_ring(hass, st.entity_id):
                continue
            if allow and st.entity_id not in allow:
                continue
            on.append(st.entity_id)
    except Exception:   # pragma: no cover - defensive
        return []
    return on


def _away_sweep_enabled() -> bool:
    """Owner opt-in (``presence_follow_away_sweep``, default OFF): while the house
    is empty, keep re-checking and turn off interior lights that come on after
    everyone left. OFF (default, fleet-safe) = the leave-home all-off fires once,
    on departure, as it always has. Never raises."""
    try:
        from . import jarvis_config
        return bool(jarvis_config.get("presence_follow_away_sweep", False))
    except Exception:   # pragma: no cover - defensive
        return False


def _home_off_targets(hass) -> list:
    """The lights the leave-home all-off may turn off: every ON light from
    :func:`_all_lights_on` MINUS two protections that keep the all-off safe for any
    home —

      * OUTDOOR lights (porch, security, landscape, driveway) are left ON — you
        generally want the exterior lit when you are away, not auto-darkened.
      * a light in a room a presence/occupancy sensor still reads OCCUPIED is left
        ON — a guest or pet-sitter nobody tracks keeps their room lit even though
        no tracked resident is home.

    Honours the owner's ``follow_lights`` allowlist and ``excluded_entities``
    (inherited from ``_all_lights_on``). Never raises."""
    try:
        on = _all_lights_on(hass)
    except Exception:   # pragma: no cover - defensive
        return []
    if not on:
        return []
    try:   # exterior lighting stays on when the house empties
        from . import outdoor
        on = [e for e in on if not outdoor.is_outdoor(hass, e, None)]
    except Exception:   # pragma: no cover - defensive
        pass
    try:   # a room a sensor still sees someone in stays lit (untracked guest/sitter)
        from . import presence, audio_routing
        occupied = set((presence.get_presence_summary(hass).get("rooms") or {}))
        if occupied:
            on = [e for e in on
                  if presence._area_room_name(
                      hass, audio_routing.entity_area(hass, e)) not in occupied]
    except Exception:   # pragma: no cover - defensive
        pass
    return on


def home_off_plan(hass) -> Optional[dict]:
    """The leave-the-residence step: while the home is empty (everyone confidently
    away), the interior ``light.*`` still ON — so the lights go out behind you when
    you leave. Fires once on the home→empty edge (:data:`_HOME_OCCUPIED`). When the
    owner opts into :func:`_away_sweep_enabled` it then RE-SWEEPS while the house
    stays empty, at most once per :data:`_HOME_OFF_RESWEEP_S`, so a light that comes
    on AFTER everyone left (a schedule, another automation, a restart while out) is
    turned off rather than left on until someone returns — the only off-path for a
    room with a motion-only sensor or none. The targets are filtered by
    :func:`_home_off_targets` (exterior lights and sensor-occupied rooms left on),
    and the re-sweep yields to a light something re-enabled (:data:`_HOME_OFF_DONE`)
    so it never fights an away-mode / holiday / alert light. Returns ``{targets}``
    or ``None``. Never raises."""
    try:
        from . import presence
        away = presence.everyone_confidently_away(hass)
    except Exception:   # pragma: no cover - defensive
        return None
    prev = _HOME_OCCUPIED.get("v")
    _HOME_OCCUPIED["v"] = (not away)           # record this tick's occupancy
    if not away:
        _HOME_OFF_DONE.clear()                 # someone home → fresh next away period
        return None                            # (or presence unsure — never darken)
    now = time.time()
    edge = prev is not False                   # first tick the house reads empty
    if not edge:
        if not _away_sweep_enabled():
            return None                        # fire-once default: no repeat sweep
        if (now - _HOME_OFF_LAST.get("ts", 0.0)) < _HOME_OFF_RESWEEP_S:
            return None                        # bounded re-sweep cadence
    targets = _home_off_targets(hass)
    if not edge:
        # Yield to whatever turned a light we already darkened back on, rather than
        # override it every minute (away-mode schedule, holiday lights, an alert).
        targets = [e for e in targets if e not in _HOME_OFF_DONE]
    if not targets:
        return None                            # house already dark; nothing to do
    _HOME_OFF_LAST["ts"] = now
    _HOME_OFF_DONE.update(targets)
    return {"targets": targets}


async def _shadow_or_execute(hass, *, capability, entity_id, domain, service,
                             data, action, expected) -> bool:
    """SHADOW-log one follow step via the actuator seam, and execute it only under
    the owner-gated enforce flip (through execute_actuator — the universal seam,
    never a raw service call).

    Returns whether the step is handled: True for a shadow-only step (enforce off —
    nothing is actuated, so there is nothing to retry) or an enforced actuation the
    seam CONFIRMED (``execute_actuator`` → ``(True, …)``); False when enforcing and
    the actuator reported the call failed or was blocked. A caller managing follow
    scope (the vacate / clear-room sweeps) must drop a light from :data:`_FOLLOW_LIT`
    / :data:`_PENDING_VACATE` only on True and leave it in scope to retry on False —
    otherwise a turn-off that silently fails strands the light ON and out of scope,
    never retried (the exact "the light stayed on" loop)."""
    from . import actuation
    actuation.plan_shadow(capability, entity_id, action, expected=expected)
    if not PRESENCE_FOLLOW_ENFORCE:
        return True
    try:
        ok, _detail = await actuation.execute_actuator(
            hass, capability=capability, entity_id=entity_id, domain=domain,
            service=service, data=dict(data), action=action)
    except Exception:   # pragma: no cover - execute_actuator shouldn't raise for control flow
        return False
    return bool(ok)


async def _run_vacate_sweep(hass, loc: dict, store: dict, mode: str) -> int:
    """Retry darkening every room a resident has left (:data:`_PENDING_VACATE`):
    once the room reads empty and still has follow-lights on, turn them off; drop
    the room when it's darkened or has aged out. This is the DEPART half done
    right — it no longer fires only on the move (when the room just vacated almost
    always still reads occupied) but keeps checking until the sensors actually
    clear. Honours the same enforce gate / shadow seam as every other follow step.
    Returns how many rooms were darkened this tick. Never raises."""
    found = 0
    now = time.time()
    for key in list(_PENDING_VACATE.keys()):
        rec = _PENDING_VACATE.get(key) or {}
        room = rec.get("room") or key
        person = rec.get("person")
        try:
            vplan = vacate_plan(hass, loc, room)
        except Exception:   # pragma: no cover - defensive
            vplan = None
        if vplan and vplan.get("targets"):
            _LOGGER.info(
                "presence-follow(%s): would turn off %d light(s) in the %s "
                "(now empty)", mode, len(vplan["targets"]), vplan["room"])
            ok = await _shadow_or_execute(
                hass, capability="light.turn_off",
                entity_id=vplan["targets"][0], domain="light",
                service="turn_off", data={"entity_id": vplan["targets"]},
                action="vacate_lights", expected=("off",))
            if ok:
                _PENDING_VACATE.pop(key, None)   # drop only once the turn-off is confirmed
                found += 1
                store["light_offs"] += 1
                _bump(store, person, vplan["room"], "light_off")
                store["last"] = {
                    "person": person, "from": vplan["room"], "to": None,
                    "kind": "light_off", "mode": mode,
                    "detail": len(vplan["targets"]), "ts": now}
            # not ok → leave queued; retry next tick (TTL still ages it out below)
        elif (now - float(rec.get("ts", now))) > _VACATE_TTL:
            _PENDING_VACATE.pop(key, None)   # gave up waiting for it to clear
    return found


async def _sweep_clear_rooms(hass, loc: dict, store: dict, mode: str) -> int:
    """Turn JARVIS's own follow-you lights back off in any room an occupancy sensor
    AFFIRMATIVELY reads clear — the self-healing half of the depart behaviour.

    The edge-seeded sweep (:func:`_run_vacate_sweep`) only acts on a room it caught
    going occupied→clear or that a resident was identified leaving, so it misses a
    room lit WHILE already empty: a light-follow the mmWave never registered as
    occupied (the fused camera/inference model that lights a room is more sensitive
    than the occupancy sensor that would later clear it), or a light re-lit after
    the room was already swept. This pass needs no transition — if a sensor says
    the room is clear now and it is vacant (:func:`_room_is_vacant`: no identified
    person placed there and no presence sensor seeing it), the follow-you lights in
    it go off.

    Scope — only lights JARVIS itself turned on (:data:`_FOLLOW_LIT`): a light a
    person or another automation switched on in an empty room is NEVER touched
    here, so the sweep never fights deliberate control; but a room JARVIS keeps
    re-lighting (the exact loop that left Sam's kitchen on) is darkened every time
    it empties, not just once. No flicker and nobody left in the dark: while any
    signal — the occupancy sensor OR the fused model that sees from a camera — puts
    a person in the room, :func:`_room_is_vacant` is False and nothing is darkened,
    so a room is only ever darkened when it is empty by every signal at once. Only
    rooms with a real occupancy/presence sensor are considered
    (:func:`presence.presence_room_status` omits PIR-only and sensor-less rooms,
    and a sensor merely gone unavailable is neither occupied nor clear), and the
    follow_lights allowlist is honoured. Same enforce gate / shadow seam as every
    other follow step. Returns how many rooms it darkened this tick. Never raises."""
    try:
        from . import presence
        status = presence.presence_room_status(hass)
    except Exception:   # pragma: no cover - defensive
        return 0
    # Keep the Jarvis-lit set current: drop any light no longer on (we or anyone
    # turned it off, or it went unavailable) so an owner who takes a light back
    # over — switches it off, or off then on — removes it from our scope.
    try:
        for e in list(_FOLLOW_LIT):
            st = hass.states.get(e)
            if st is None or st.state != "on":
                _FOLLOW_LIT.discard(e)
    except Exception:   # pragma: no cover - defensive
        pass
    if not _FOLLOW_LIT:
        return 0
    found = 0
    now = time.time()
    try:
        for room, state in status.items():
            if state != "clear":
                continue                         # occupied / unavailable → leave it
            try:
                vplan = vacate_plan(hass, loc, room)
            except Exception:   # pragma: no cover - defensive
                vplan = None
            if not (vplan and vplan.get("targets")):
                continue
            # Only re-darken lights JARVIS's follow-you turned on — never one a
            # person or another automation switched on in this empty room.
            targets = [e for e in vplan["targets"] if e in _FOLLOW_LIT]
            if not targets:
                continue
            _LOGGER.info(
                "presence-follow(%s): would turn off %d light(s) JARVIS lit in the "
                "%s (empty — continuous sweep)", mode, len(targets), vplan["room"])
            ok = await _shadow_or_execute(
                hass, capability="light.turn_off",
                entity_id=targets[0], domain="light",
                service="turn_off", data={"entity_id": targets},
                action="vacate_lights", expected=("off",))
            if not ok:
                continue   # turn-off failed/blocked — keep in _FOLLOW_LIT, retry next tick
            _PENDING_VACATE.pop(str(room).lower(), None)   # supersedes a queued vacate
            _FOLLOW_LIT.difference_update(targets)   # drop only once the turn-off is confirmed
            found += 1
            store["light_offs"] += 1
            _bump(store, None, vplan["room"], "light_off")
            store["last"] = {
                "person": None, "from": vplan["room"], "to": None,
                "kind": "light_off", "mode": mode,
                "detail": len(targets), "ts": now}
    except Exception:   # pragma: no cover - defensive
        pass
    return found


async def run(hass) -> int:
    """Per tick: detect resident room moves and, for each, SHADOW-log the would-be
    follow — media carried to the new room and that room's dark lights turned on —
    then sweep every room a resident has left and darken it once it reads empty
    (retried across ticks, not only at the move), plus, when the whole house goes
    empty, every light turned off. Executes only under the owner-gated enforce
    flip. Returns how many follow steps were found. Never raises into the
    scheduler."""
    if not _enabled():
        return 0
    found = 0
    # Restore which lights JARVIS turned on BEFORE a restart (or bootstrap from the
    # lights on now the first time), before the sweep's prune, so a now-empty room
    # lit before the reboot is darkened rather than left on.
    await _restore_follow_lit(hass)
    try:
        from . import presence
        store = _follow_store(hass)
        store["ticks"] += 1
        mode = "ENFORCE" if PRESENCE_FOLLOW_ENFORCE else "shadow"
        loc = presence.per_person_locations(hass)
        for t in presence.room_transitions(loc, store=_FOLLOW_LAST_ROOM):
            person = t.get("person") or ""
            to_room = t.get("to")
            if not presence._is_resident(person):
                continue                      # only follow known residents
            store["transitions"] += 1
            plan = follow_plan(hass, person, t.get("from"), to_room)
            if plan:
                found += 1
                store["media_follows"] += 1
                _bump(store, person, to_room, "media")
                store["last"] = {
                    "person": person, "from": t.get("from"), "to": to_room,
                    "kind": "media", "mode": mode,
                    "detail": plan["media_content_type"], "ts": time.time()}
                _LOGGER.info(
                    "presence-follow(%s): would follow %s to the %s — resume %s "
                    "from %s on %s", mode, person, to_room,
                    plan["media_content_type"], plan["source"], plan["target"])
                await _shadow_or_execute(
                    hass, capability="media_player.play_media",
                    entity_id=plan["target"], domain="media_player",
                    service="play_media",
                    data={"entity_id": plan["target"],
                          "media_content_id": plan["media_content_id"],
                          "media_content_type": plan["media_content_type"]},
                    action="follow_media", expected=("playing",))
            # Arrive half: turn a room's dark lights ON only for a genuine
            # room→room MOVE (a known from_room). A first placement after a
            # restart — or the first time anyone is located anywhere — reports
            # from=None; treating that as an "arrival" is what lit a room at every
            # reboot even though the lights were off and nobody had walked in.
            # Media-follow already requires a from_room (follow_plan returns None
            # without one); this brings the light half in line.
            lplan = light_follow_plan(hass, to_room) if t.get("from") else None
            if lplan:
                found += 1
                store["light_follows"] += 1
                _bump(store, person, to_room, "light")
                store["last"] = {
                    "person": person, "from": t.get("from"), "to": to_room,
                    "kind": "light", "mode": mode,
                    "detail": len(lplan["targets"]), "ts": time.time()}
                _LOGGER.info(
                    "presence-follow(%s): would turn on %d light(s) in the %s for "
                    "%s", mode, len(lplan["targets"]), to_room, person)
                await _shadow_or_execute(
                    hass, capability="light.turn_on",
                    entity_id=lplan["targets"][0], domain="light",
                    service="turn_on", data={"entity_id": lplan["targets"]},
                    action="follow_lights", expected=("on",))
                # Remember these are JARVIS-lit, so the clear-room sweep may turn
                # them back off once the room empties (but leaves owner/automation
                # lights alone). Harmless in shadow mode: an un-actuated light stays
                # off and is pruned from the set on the next sweep.
                _FOLLOW_LIT.update(lplan["targets"])
            # Depart half: remember the room this resident just LEFT so it's
            # darkened once it actually empties (retried by the sweep below), and
            # cancel any pending darkening of the room they just entered.
            _note_departure(person, t.get("from"), to_room)
        # Widen to all of HA: seed the vacate sweep for any room whose occupancy
        # sensor just cleared, so lights go out when the people in a room leave
        # even when no resident was identified moving out of it. Runs every tick,
        # independent of the transition loop above.
        _seed_vacancy_from_sensors(hass)
        # Darken every room a resident has left, once it reads empty — the sweep
        # retries each tick, so the lights go out when the sensors clear rather
        # than only at the instant of the move (when the room still reads occupied).
        found += await _run_vacate_sweep(hass, loc, store, mode)
        # Self-healing: darken any room an occupancy sensor affirmatively reads
        # clear that still has follow-lights on — including one lit WHILE already
        # empty (a fused-model light-follow the mmWave never saw occupied, a light
        # switched on after the edge sweep, or a restart with the lights on), which
        # the edge-seeded sweep above cannot catch. Anti-fight keeps it from
        # overriding a light deliberately re-enabled in an empty room.
        found += await _sweep_clear_rooms(hass, loc, store, mode)
        # Leave-the-residence: when the house has just gone empty, all lights off.
        hplan = home_off_plan(hass)
        if hplan:
            found += 1
            store["home_offs"] += 1
            store["last"] = {
                "person": None, "from": "home", "to": None,
                "kind": "home_off", "mode": mode,
                "detail": len(hplan["targets"]), "ts": time.time()}
            _LOGGER.info(
                "presence-follow(%s): would turn off %d light(s) across the home "
                "— everyone is away", mode, len(hplan["targets"]))
            await _shadow_or_execute(
                hass, capability="light.turn_off",
                entity_id=hplan["targets"][0], domain="light",
                service="turn_off", data={"entity_id": hplan["targets"]},
                action="home_lights_off", expected=("off",))
        # Persist the JARVIS-lit set if it changed this tick (a light-follow lit a
        # room, or the sweep darkened one), so a restart remembers it. Bounded: only
        # writes on a real change, not every tick.
        ex = getattr(hass, "async_add_executor_job", None)
        if ex is not None and _FOLLOW_LIT != _FOLLOW_LIT_SAVED:
            try:
                await ex(_follow_lit_persist, hass)
            except Exception:   # pragma: no cover - defensive
                pass
    except Exception as exc:   # pragma: no cover - best-effort
        _LOGGER.debug("presence-follow run failed: %s", exc)
    return found
