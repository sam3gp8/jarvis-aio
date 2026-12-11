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
            "by_person": {}, "by_room": {}, "last": None}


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


def follow_summary(hass) -> dict:
    """The presence-follow shadow tally for diagnostics / the panel Governance tab:
    the current enforce + shadow + enabled state, plus how often a follow would have
    fired (media / lights), by person and room, and the most recent plan sample.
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
                "by_person": dict(store.get("by_person", {})),
                "by_room": dict(store.get("by_room", {})),
                "last": store.get("last"),
            })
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


def _playing_source(hass, room: str):
    """An actively-playing media_player in ``room`` with a resumable content id —
    the source of a follow. Returns ``(entity_id, content_id, content_type)`` or
    ``None``. Never raises."""
    try:
        from . import audio_routing
        for mp in audio_routing.speakers_in_room(hass, room):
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
    """A speaker in the room the person entered, to receive the follow, or None."""
    try:
        from . import audio_routing
        spk = audio_routing.speakers_in_room(hass, room)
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
        from . import audio_routing
        off = []
        for e in audio_routing.lights_in_room(hass, to_room):
            st = hass.states.get(e)
            if st is not None and st.state == "off":
                off.append(e)
        if not off:
            return None
        return {"room": to_room, "targets": off}
    except Exception:   # pragma: no cover - defensive
        return None


async def _shadow_or_execute(hass, *, capability, entity_id, domain, service,
                             data, action, expected):
    """SHADOW-log one follow step via the actuator seam, and execute it only under
    the owner-gated enforce flip (through execute_actuator — the universal seam,
    never a raw service call)."""
    from . import actuation
    actuation.plan_shadow(capability, entity_id, action, expected=expected)
    if PRESENCE_FOLLOW_ENFORCE:
        await actuation.execute_actuator(
            hass, capability=capability, entity_id=entity_id, domain=domain,
            service=service, data=dict(data), action=action)


async def run(hass) -> int:
    """Per tick: detect resident room moves and, for each, SHADOW-log the would-be
    follow — media carried to the new room AND that room's dark lights turned on —
    executing only under the owner-gated enforce flip. Returns how many follow
    steps were found. Never raises into the scheduler."""
    if not _enabled():
        return 0
    found = 0
    try:
        from . import presence
        store = _follow_store(hass)
        store["ticks"] += 1
        loc = presence.per_person_locations(hass)
        for t in presence.room_transitions(loc, store=_FOLLOW_LAST_ROOM):
            person = t.get("person") or ""
            to_room = t.get("to")
            if not presence._is_resident(person):
                continue                      # only follow known residents
            store["transitions"] += 1
            mode = "ENFORCE" if PRESENCE_FOLLOW_ENFORCE else "shadow"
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
            lplan = light_follow_plan(hass, to_room)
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
    except Exception as exc:   # pragma: no cover - best-effort
        _LOGGER.debug("presence-follow run failed: %s", exc)
    return found
