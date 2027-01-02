"""
JARVIS — Presence awareness.

Reads HA's person.* entities, zone states, and (when available) mmWave room
sensors to know who is home and where. Provides a concise summary string for
the conversation agent's context.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from typing import Optional

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# ── Spoken-from-room signal (voice-ID the speaker → whereabouts) ──────────────
# When an identified person speaks to a satellite, the satellite's HA area is a
# strong, fresh location fix for THAT person: they are in that room right now. The
# conversation path records it here (only when face/voice actually identified the
# speaker — not presence alone) and per_person_locations consumes it as the
# highest-priority whereabouts signal. Bounded, in-memory, best-effort.
_SPEAKER_LOC: dict = {}            # person_lower -> {"person", "room", "ts"}
_SPEAKER_LOC_WINDOW = 150.0        # seconds a spoken-from-room fix stays fresh
_SPEAKER_LOC_MAX = 32             # cap the store


def note_speaker_location(person: str, room: str) -> None:
    """Record that an identified person just spoke from ``room`` (the satellite's
    area). The strongest, freshest per-person location fix. Bounded; never raises.

    The room is canonicalised to lower case so this fix keys the same as every
    other room name in the system — area names resolve through
    :func:`_area_room_name`, which also lower-cases, while the satellite area name
    arrives here in its registry capitalisation. Without this, a person located by
    speaking would land in e.g. "Dining room" while the presence sensors report
    "dining room", splitting the same room in two: the vacate sweep and the
    whereabouts model would then disagree on whether that room is occupied."""
    try:
        name = (person or "").strip()
        rm = (room or "").strip().lower()
        if not name or not rm:
            return
        _SPEAKER_LOC[name.lower()] = {"person": name, "room": rm, "ts": time.time()}
        if len(_SPEAKER_LOC) > _SPEAKER_LOC_MAX:
            oldest = min(_SPEAKER_LOC.items(), key=lambda kv: kv[1].get("ts", 0.0))
            _SPEAKER_LOC.pop(oldest[0], None)
    except Exception:   # pragma: no cover - defensive
        pass


def _recent_speaker_rooms() -> dict:
    """``{person_lower: {"room", "age_s"}}`` for speakers who spoke within the fresh
    window. Never raises."""
    out: dict = {}
    try:
        now = time.time()
        for key, v in list(_SPEAKER_LOC.items()):
            age = now - float(v.get("ts", 0.0))
            if age <= _SPEAKER_LOC_WINDOW and v.get("room"):
                out[key] = {"room": v["room"], "age_s": int(age)}
    except Exception:   # pragma: no cover - defensive
        pass
    return out


# ── Room-change detection (anticipate arrivals/moves) ─────────────────────────
# Tracks each identified person's last-known room so the proactive brain learns
# MOVEMENT, not just a static snapshot: who just arrived in a room, or moved
# between rooms. Fed into the observer's reasoning context (9.226.0). Only a KNOWN
# room updates the tracker — a person whose room goes unknown keeps their last
# placement, so re-appearing elsewhere later reads as a real move, not a reset.
_LAST_ROOM: dict = {}            # person_lower -> {"room", "ts"}
_ROOM_TXN_MAX = 32               # cap the tracker


def room_transitions(loc: Optional[dict], store: Optional[dict] = None) -> list:
    """Diff a :func:`per_person_locations` result against the last call and return
    the per-person room CHANGES — ``[{"person", "from", "to"}]`` — updating the
    tracker in place. ``to`` is always a known room; ``from`` is the previous known
    room or ``None`` for a first placement ("arrived"). People with an unknown room
    are left as-is (their last placement persists). ``store`` lets an independent
    consumer (e.g. presence-follow) keep its OWN last-room snapshot, so two callers
    don't race over one shared tracker. Bounded; never raises."""
    st = _LAST_ROOM if store is None else store
    out: list = []
    try:
        now = time.time()
        for e in (loc or {}).get("people") or []:
            name = (e.get("name") or "").strip()
            room = e.get("room")
            if not name or not room:
                continue
            key = name.lower()
            prev = st.get(key)
            prev_room = prev.get("room") if prev else None
            if room != prev_room:
                out.append({"person": name, "from": prev_room, "to": room})
            st[key] = {"room": room, "ts": now}
        if len(st) > _ROOM_TXN_MAX:
            oldest = min(st.items(), key=lambda kv: kv[1].get("ts", 0.0))
            st.pop(oldest[0], None)
    except Exception:   # pragma: no cover - defensive
        pass
    return out

# SHADOW (#237, Epistemic Fabric — Conflict): get_presence_summary() also
# adjudicates each person's own backing device_trackers through kernel.conflict —
# one kernel.provenance.Provenance per tracker (value = its home/away/zone state,
# source = the tracker entity, reliability by source_type, observed-at from the
# state's last_updated) — and logs the resolved winner, whether it is CONTESTED
# (trackers disagree within the margin) and whether it AGREES with HA's own
# person.state. This is the primitive's canonical case: the phone says home, the
# watch says away. Observe-only: HA's own resolution still stands and the summary
# is unchanged; a consumer reads the adjudicated value authoritatively only at
# enforce (owner-gated). Flip CONFLICT_SHADOW to False to silence it.
CONFLICT_SHADOW = True

# PARITY (Epistemic Fabric — Conflict): over a rolling window of the per-person
# adjudications the shadow computes, log how often kernel.conflict's
# reliability-weighted winner AGREES with HA's native person.state and how often
# it would DEFER (CONTESTED). That is the quantified bar the owner-gated enforce
# rung needs — a consumer should read the adjudicated value only once it tracks
# HA closely and rarely defers. Rides inside the shadow emission (so it shares
# the same real reads); observe-only, drives nothing. Flip CONFLICT_PARITY off
# to silence it.
CONFLICT_PARITY = True
_CONFLICT_PARITY_WINDOW = 200
_conflict_verdicts: deque = deque(maxlen=_CONFLICT_PARITY_WINDOW)

# SHADOW (Epistemic Fabric — Conflict, multi-source fusion): get_presence_summary()
# also logs the world-model fusion of each person's whereabouts across independent
# source *types* — HA's own person.state vs a recent camera recognition — via
# WorldModel.fuse_presence (kernel.conflict over kernel.provenance records). This
# broadens the conflict adjudication from the per-device_tracker shadow above to
# whole source types, and is the multi-source verdict the Conflict enforce rung
# will read. Observe-only: HA's resolution still stands. Flip off to silence it.
PRESENCE_FUSION_SHADOW = True

# Trust prior by device_tracker source_type: GPS is strongest, a router/ping
# weaker, a BLE/beacon weaker still. Unknown sources get a neutral prior. These
# feed kernel.conflict's reliability term; the tracker's own assertion is taken
# at confidence 1.0 (it definitively reports a state), so trust lives here.
_TRACKER_RELIABILITY = {
    "gps": 0.9, "router": 0.7, "bluetooth": 0.6, "bluetooth_le": 0.55,
}
_DEFAULT_TRACKER_RELIABILITY = 0.5


def _norm_presence(state) -> Optional[str]:
    """Canonicalize a person/tracker state for conflict grouping: 'home', 'away'
    (from not_home/away), or a lower-cased zone name; None for unknown/
    unavailable so it contributes no vote."""
    s = str(state or "").strip().lower()
    if s in ("", "unknown", "unavailable", "none"):
        return None
    if s == "not_home":
        return "away"
    return s


def _emit_presence_conflict_shadow(hass: HomeAssistant) -> None:
    """For each person with ≥2 backing device_trackers, adjudicate the trackers
    through kernel.conflict and log the winner / contested / agreement with HA's
    own person.state (shadow). Best-effort, never raises — the presence summary
    is unaffected either way."""
    try:
        import time as _t
        from .kernel import conflict as _conflict
        from .kernel import provenance as _prov
        now = _t.time()
        for pstate in hass.states.async_all("person"):
            try:
                trackers = pstate.attributes.get("device_trackers") or []
                if len(trackers) < 2:
                    continue  # no possible conflict with fewer than two sources
                records = []
                reliabilities = {}
                for tid in trackers:
                    tstate = hass.states.get(tid)
                    if not tstate:
                        continue
                    val = _norm_presence(tstate.state)
                    if val is None:
                        continue
                    stype = str(tstate.attributes.get("source_type", "")).lower()
                    reliabilities[tid] = _TRACKER_RELIABILITY.get(
                        stype, _DEFAULT_TRACKER_RELIABILITY)
                    try:
                        observed = tstate.last_updated.timestamp()
                    except Exception:
                        observed = now
                    records.append(_prov.record(
                        val, source=tid, confidence=1.0, now=(lambda o=observed: o)))
                if len(records) < 2:
                    continue
                res = _conflict.resolve(records, reliabilities=reliabilities, now=now)
                ha_state = _norm_presence(pstate.state)
                verdict = ("CONTESTED" if res.contested
                           else "AGREEMENT" if (res.resolved and res.value == ha_state)
                           else "DIVERGENCE" if res.resolved
                           else "—")
                _LOGGER.debug(
                    "presence_conflict(shadow): %s kernel=%r ha=%r resolved=%s %s",
                    pstate.entity_id, res.value, ha_state, res.resolved, verdict)
                # PARITY: accumulate this real adjudication's verdict.
                if CONFLICT_PARITY and verdict != "—":
                    _conflict_verdicts.append(verdict)
            except Exception:
                continue
        _emit_presence_conflict_parity()
    except Exception:   # pragma: no cover - defensive
        pass


def _emit_presence_fusion_shadow(hass: HomeAssistant) -> None:
    """Log the world-model multi-source presence fusion per person — HA's own
    person.state vs a recent camera recognition, adjudicated through
    WorldModel.fuse_presence (kernel.conflict). Observe-only, best-effort, never
    raises — the presence summary is unaffected. Only a genuine ≥2-source case
    (a resolved or contested fusion) is logged."""
    if not PRESENCE_FUSION_SHADOW:
        return
    try:
        from .kernel.world_model import WorldModel
        wm = WorldModel(hass)
        for pstate in hass.states.async_all("person"):
            try:
                name = (pstate.attributes.get("friendly_name")
                        or pstate.entity_id.split(".", 1)[-1])
                res = wm.fuse_presence(name)
                if res.resolved or res.contested:
                    verdict = "CONTESTED" if res.contested else "resolved"
                    _LOGGER.debug(
                        "presence_fusion(shadow): %s kernel=%r %s ranked=%s",
                        pstate.entity_id, res.value, verdict,
                        [[v, round(s, 3)] for v, s in res.ranked])
            except Exception:
                continue
    except Exception:   # pragma: no cover - defensive
        pass


def _emit_presence_conflict_parity() -> None:
    """PARITY (Epistemic Fabric — Conflict): log the accumulated agreement and
    contested rates of kernel.conflict's winner vs HA's native person.state over
    the rolling window. Best-effort, never raises; reads the window, drives
    nothing."""
    if not CONFLICT_PARITY:
        return
    try:
        n = len(_conflict_verdicts)
        if n == 0:
            return
        agree = sum(1 for v in _conflict_verdicts if v == "AGREEMENT")
        diverge = sum(1 for v in _conflict_verdicts if v == "DIVERGENCE")
        contested = sum(1 for v in _conflict_verdicts if v == "CONTESTED")
        decided = agree + diverge            # non-contested resolutions
        agree_rate = (agree / decided) if decided else 0.0
        contested_rate = contested / n
        _LOGGER.debug(
            "presence_conflict(parity): agree_rate=%.2f (%d/%d) "
            "contested_rate=%.2f n=%d", agree_rate, agree, decided,
            contested_rate, n)
    except Exception:   # pragma: no cover - defensive
        pass


def _person_state(hass: HomeAssistant, entity_id: str) -> dict:
    """Extract useful data from a person.* entity."""
    state = hass.states.get(entity_id)
    if not state:
        return {}
    return {
        "name":  state.attributes.get("friendly_name", entity_id.split(".", 1)[-1]),
        "state": state.state,  # 'home', 'not_home', or a zone name
        "latitude":  state.attributes.get("latitude"),
        "longitude": state.attributes.get("longitude"),
    }


# ── User-bound "presence = home" signal (panel: Presence & Sleep) ─────────────
# Let a user explicitly anchor "someone is home" to entities of their own
# choosing (an input_boolean they toggle, a reliable mmWave/occupancy sensor, a
# person/device_tracker, …) instead of relying only on HA's person.* tracking.
# This is the owner's explicit control asked for in the multi-user + "all options
# in UI" rules, and the fix for false "nobody home" while someone IS home (the
# intrusion/lights-off-while-home complaint): bind the entity that proves you're
# in and JARVIS stops treating an open door as an intruder or sweeping the lights
# off around you.
#
# Semantics are deliberately ADDITIVE and FAIL-SAFE:
#   * the binding can only ADD a "someone is home" signal (OR-ed with person.*);
#     it never forces "away", so a wrong/dead bound entity can never fabricate an
#     empty house that turns off the lights or fires an intrusion alert;
#   * a bound entity counts only in a DEFINITE home/on state — unknown /
#     unavailable / missing never counts (fail toward the existing behaviour);
#   * an empty binding (the default) returns False everywhere, so nothing changes
#     for users who configure nothing.
_HOME_ON_STATES = ("home", "on", "true", "1", "occupied", "present", "detected")


def _cfg_entity_list(key: str) -> list[str]:
    """Read a config value that holds a list of entity_ids (the panel saves a
    JSON list; a legacy comma string is tolerated). Never raises."""
    try:
        from . import jarvis_config
        v = jarvis_config.get(key, []) or []
    except Exception:
        return []
    if isinstance(v, str):
        v = [x.strip() for x in v.split(",")]
    if not isinstance(v, (list, tuple, set)):
        return []
    return [str(e).strip() for e in v if str(e).strip()]


def home_binding_entities() -> list[str]:
    """The user's chosen 'presence = home' entities (empty = feature off)."""
    return _cfg_entity_list("presence_home_entities")


def home_binding_on(hass) -> bool:
    """True iff at least one user-bound 'presence = home' entity is in a definite
    home/on state. Unknown/unavailable/missing entities never count, and an empty
    binding is always False — so this only ever ADDS a 'someone is home' signal
    and changes nothing when unconfigured. Never raises (intrusion-safety read)."""
    try:
        for eid in home_binding_entities():
            st = hass.states.get(eid)
            if st is None:
                continue
            if str(st.state or "").strip().lower() in _HOME_ON_STATES:
                return True
    except Exception:
        return False
    return False


def everyone_confidently_away(hass) -> bool:
    """True only when there are tracked people and EVERY one is explicitly away
    (not_home/away). Unknown or unavailable presence returns False — fail open,
    so actions like scheduled briefings are only suppressed when we are sure the
    house is empty, not merely because presence is uncertain (v6.95.0).

    A user-bound 'presence = home' entity that is definitively on is an explicit
    'someone is home' signal and short-circuits to False (never away), so the
    owner can stop the empty-house lights-off sweep / away suppression firing
    around them regardless of how their phones are tracked."""
    try:
        if home_binding_on(hass):
            return False
        summ = get_presence_summary(hass)
        people = summ.get("people", [])
        if not people or summ.get("home_count", 0) > 0:
            return False
        return all(str(p.get("state", "")).lower() in ("not_home", "away")
                   for p in people)
    except Exception:
        return False


# Device classes that mean "a human is (still) in this area". mmWave/radar
# presence sensors (Shelly Presence Gen4, Aqara FP2, Everything Presence, ESPHome
# LD2410/LD2420, …) report one of these. `motion` is deliberately excluded from
# the awareness summary — it's transient and would make the "who's where" view
# flap — but audio_routing still uses it for immediate room routing.
_PRESENCE_CLASSES = ("occupancy", "presence")

# A radar occupant/target count sensor has no standard device_class, so it's
# recognised by name shape: a numeric "...count" naming a person/target/object.
_COUNT_NAME_TOKENS = ("target", "person", "people", "occupan", "object", "presence")


def _to_number(value) -> Optional[float]:
    """Parse a state string to a float, or None (unknown/unavailable/non-numeric)."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # drop NaN


def _area_room_name(hass, area_id: Optional[str]) -> Optional[str]:
    """The HA area's human name (lowercased) for an area_id, or None."""
    if not area_id:
        return None
    try:
        from homeassistant.helpers import area_registry as ar
        area = ar.async_get(hass).async_get_area(area_id)
        nm = getattr(area, "name", None) if area else None
        return nm.lower() if nm else None
    except Exception:
        return None


def _is_outdoor_sensor(hass, entity_id: str, friendly_name: str = "") -> bool:
    """True when a presence/occupancy sensor watches the OUTSIDE world — a yard,
    porch, driveway, gate, or walkway. Such a sensor going "on" is a passing
    car, a porch-light shadow, an animal, or wind; it is NOT a person inside the
    house to be located. Treating it as an occupied "room" is what produced the
    nervous ``"front yard occupied (unidentified)"`` status from ordinary
    outdoor motion. The who's-where model is about indoor occupancy, so outdoor
    zones are dropped here — the camera / intrusion path owns the outside world.
    Reuses the integration-wide ``outdoor`` classifier (explicit config → HA
    area → name keywords). Never raises; defaults to indoor on any error."""
    try:
        from . import outdoor
        return outdoor.is_outdoor(hass, entity_id, friendly_name or None)
    except Exception:
        return False


def get_presence_summary(hass: HomeAssistant) -> dict:
    """
    Return a summary of who's home and where.

    Shape:
      {
        "total_people":  int,
        "home_count":    int,
        "away_count":    int,
        "people":        [{"name": "Sam", "state": "home", ...}, ...],
        "rooms":         {"kitchen": [], "living room": []},   # occupied areas
        "room_details":  {"living room": {"occupants": 2, "lux": 40.0}},
        "anyone_home":   bool,
      }

    ``rooms`` keys are occupied areas (mmWave/radar presence sensors, mapped to
    their HA area). ``room_details`` adds occupant count + illuminance per room
    where a radar count / illuminance sensor exists in that area.
    """
    # Respect the user's excluded_entities for people too — entity_filter drops
    # exclusions everywhere JARVIS enumerates entities, presence included, so an
    # excluded person must not be announced as home/away (#581). Hoisted here so
    # the room-detection block below reuses the same _excl.
    try:
        from .entity_filter import is_excluded as _excl
    except Exception:
        _excl = lambda _h, _e: False

    people = []
    _seen_trackers: set = set()
    for state in hass.states.async_all("person"):
        if _excl(hass, state.entity_id):
            continue
        # De-duplicate two person.* entities that track an IDENTICAL set of
        # device_trackers (the same human on the same phone), so they aren't
        # double-counted even without an explicit exclusion (#581).
        _trk = frozenset(state.attributes.get("device_trackers") or [])
        if _trk and _trk in _seen_trackers:
            continue
        info = _person_state(hass, state.entity_id)
        if info:
            people.append(info)
            if _trk:
                _seen_trackers.add(_trk)

    home_count = sum(1 for p in people if p.get("state") == "home")
    away_count = len(people) - home_count

    # Room detection via mmWave/radar presence sensors (Shelly Presence Gen4,
    # Aqara FP2, Everything Presence, ESPHome LD2410, …). Recognise the whole
    # presence family (`occupancy` + `presence`), and map each sensor to the HA
    # AREA its device is assigned to — far more reliable than parsing the sensor's
    # own name, which turns e.g. "Presence Gen4 Occupancy" into a bogus room.
    rooms: dict[str, list[str]] = {}
    room_details: dict[str, dict] = {}
    _area_to_room: dict[str, str] = {}   # area_id -> room, for occupied areas only
    try:
        from .entity_filter import is_nonperson_object_sensor as _nonperson
    except Exception:
        _nonperson = lambda _e, _n=None: False
    try:
        from .audio_routing import entity_area as _entity_area
    except Exception:
        _entity_area = lambda _h, _e: None

    for state in hass.states.async_all("binary_sensor"):
        if state.state != "on":
            continue
        if state.attributes.get("device_class") not in _PRESENCE_CLASSES:
            continue
        if _excl(hass, state.entity_id):
            continue  # user excluded this sensor (e.g. a virtual occupancy sensor)
        name = state.attributes.get("friendly_name", state.entity_id)
        if _nonperson(state.entity_id, name):
            continue  # #254: a car/animal/package detector is not a human being present
        if _is_outdoor_sensor(hass, state.entity_id, name):
            continue  # a yard/porch/driveway zone tripping on a car or porch light
                      # is scenery, not a person inside to locate (stops the false
                      # "front yard occupied (unidentified)" status)

        # Prefer the HA area the device is in; fall back to parsing the name.
        area_id = _entity_area(hass, state.entity_id)
        room = _area_room_name(hass, area_id)
        if room:
            if area_id:
                _area_to_room[area_id] = room
        else:
            room = name.lower().replace("presence", "").replace("occupancy", "").strip()
        if room:
            rooms.setdefault(room, [])

    # Occupant COUNT and ILLUMINANCE from radar/light sensors, attributed to an
    # occupied room by HA area — so JARVIS knows "2 people in the living room at
    # 40 lux", not just that the room is occupied. Only for rooms already detected
    # as occupied, so idle sensors elsewhere add no noise.
    if _area_to_room:
        for state in hass.states.async_all("sensor"):
            area_id = _entity_area(hass, state.entity_id)
            room = _area_to_room.get(area_id) if area_id else None
            if not room or _excl(hass, state.entity_id):
                continue
            val = _to_number(state.state)
            if val is None:
                continue
            dc = state.attributes.get("device_class")
            nm = str(state.attributes.get("friendly_name", state.entity_id)).lower()
            det = room_details.setdefault(room, {})
            if dc == "illuminance":
                if det.get("lux") is None or val > det["lux"]:
                    det["lux"] = val
            elif "count" in nm and any(tok in nm for tok in _COUNT_NAME_TOKENS):
                iv = int(val)
                if det.get("occupants") is None or iv > det["occupants"]:
                    det["occupants"] = iv

    if CONFLICT_SHADOW:
        _emit_presence_conflict_shadow(hass)   # #237: observe-only
    if PRESENCE_FUSION_SHADOW:
        _emit_presence_fusion_shadow(hass)     # multi-source fusion: observe-only

    # A user-bound "presence = home" entity that is definitively on adds an
    # explicit "someone is home" signal (never forces away). home_count stays the
    # real person count — this only lifts anyone_home so the away-gated behaviours
    # (briefings, the empty-house lights-off sweep, robots, wellness) back off.
    return {
        "total_people": len(people),
        "home_count":   home_count,
        "away_count":   away_count,
        "people":       people,
        "rooms":        rooms,
        "room_details": room_details,   # {room: {"occupants": int, "lux": float}}
        "anyone_home":  home_count > 0 or home_binding_on(hass),
    }


def presence_room_status(hass: HomeAssistant) -> dict:
    """Per-room occupancy status from mmWave/radar presence sensors, for the
    presence-follow vacancy sweep. Returns ``{room: "occupied"|"clear"}`` for each
    HA AREA (keyed by the area's lowercased name) that has at least one
    ``occupancy``/``presence`` ``binary_sensor`` in a DEFINITE state:

      * ``"occupied"`` — at least one such sensor reads ``on``;
      * ``"clear"``    — none reads ``on`` and at least one affirmatively reads
                         ``off``.

    A room whose presence sensors are ALL ``unavailable``/``unknown`` (or that has
    no such sensor, or only a bare ``motion`` sensor) is OMITTED — we then have no
    proof it is empty, so a caller must not darken it. This is what makes the
    occupied→clear vacancy sweep safe against a sensor that just restarted (it
    drops to ``unavailable``, not ``off``) and against PIR-only rooms (bare
    ``motion`` clears while a person sits still, which is not evidence the room is
    empty, so it is never a basis to turn lights off here). Mirrors
    :func:`get_presence_summary`'s sensor filters (user exclusions, non-person
    object detectors, outdoor zones) and its room resolution (HA area name first,
    else the cleaned sensor name — a parsed name only darkens lights when it
    matches a real area, so a non-area room is a harmless no-op). Never raises."""
    out: dict = {}
    try:
        from .entity_filter import is_excluded as _excl
    except Exception:   # pragma: no cover - defensive
        _excl = lambda _h, _e: False
    try:
        from .entity_filter import is_nonperson_object_sensor as _nonperson
    except Exception:   # pragma: no cover - defensive
        _nonperson = lambda _e, _n=None: False
    try:
        from .audio_routing import entity_area as _entity_area
    except Exception:   # pragma: no cover - defensive
        _entity_area = lambda _h, _e: None
    seen: dict = {}   # room -> {"on": bool, "off": bool}
    try:
        for state in hass.states.async_all("binary_sensor"):
            if state.attributes.get("device_class") not in _PRESENCE_CLASSES:
                continue
            raw = str(state.state or "").strip().lower()
            if raw not in ("on", "off"):
                continue   # unavailable/unknown → no evidence either way
            name = state.attributes.get("friendly_name", state.entity_id)
            if _excl(hass, state.entity_id):
                continue
            if _nonperson(state.entity_id, name):
                continue
            if _is_outdoor_sensor(hass, state.entity_id, name):
                continue
            room = _area_room_name(hass, _entity_area(hass, state.entity_id))
            if not room:
                # Same name-parse fallback as get_presence_summary, so a sensor
                # with no HA area still maps to a room (and darkens lights when
                # that name matches an area).
                room = (name.lower().replace("presence", "")
                        .replace("occupancy", "").strip())
            if not room:
                continue
            rec = seen.setdefault(room, {"on": False, "off": False})
            rec["on" if raw == "on" else "off"] = True
    except Exception:   # pragma: no cover - defensive
        return out
    for room, rec in seen.items():
        out[room] = "occupied" if rec["on"] else "clear"
    return out


def presence_context_string(hass: HomeAssistant) -> str:
    """
    One-line summary suitable for injecting into the LLM system prompt.
    Example: "Sam is home. Alex is away. 3 presence sensors active: kitchen, office."
    """
    data = get_presence_summary(hass)
    if not data["people"]:
        return "No person entities configured in Home Assistant."

    bits: list[str] = []
    for p in data["people"]:
        state = p["state"]
        if state == "home":
            bits.append(f"{p['name']} is home")
        elif state == "not_home":
            bits.append(f"{p['name']} is away")
        else:
            # A zone name like 'Work' or 'School'
            bits.append(f"{p['name']} is at {state.replace('_', ' ')}")

    summary = ". ".join(bits) + "."
    if data["rooms"]:
        details = data.get("room_details", {})
        parts: list[str] = []
        for room in data["rooms"].keys():
            d = details.get(room) or {}
            extra: list[str] = []
            occ = d.get("occupants")
            if occ:
                extra.append(f"{occ} {'person' if occ == 1 else 'people'}")
            lux = d.get("lux")
            if lux is not None:
                extra.append(f"{round(lux)} lux")
            parts.append(f"{room} ({', '.join(extra)})" if extra else room)
        summary += f" Occupied areas: {', '.join(parts)}."
    # Per-person whereabouts (ambient presence): who is in which room, fused from
    # person.state + face recognition + mmWave occupancy. Additive and gated —
    # empty (and so a no-op) unless there is identified/occupied location to add.
    # Gated by BOTH the model master (person_whereabouts) and the narration switch
    # (narrate_whereabouts, default off): the room-level location clause leaks into
    # every prompt built from this string, which the model then spoke back as
    # constant "you're in the <room>" announcements (9.256.0). Off keeps the model
    # for routing/follow-you; it only stops it being narrated.
    if _whereabouts_enabled() and narrate_whereabouts_enabled():
        try:
            wa = whereabouts_clause(hass, summary=data)
            if wa:
                summary += " " + wa
        except Exception:
            pass
    return summary


# ── Per-person whereabouts fusion (ambient presence) ──────────────────────────
def _whereabouts_enabled() -> bool:
    """Kill-switch for per-person whereabouts (default on). Set the
    ``person_whereabouts`` config key false to drop the clause. Never raises."""
    try:
        from . import jarvis_config
        v = jarvis_config.get("person_whereabouts", True)
        if v is False or (isinstance(v, str)
                          and v.strip().lower() in ("false", "0", "off", "no")):
            return False
    except Exception:
        pass
    return True


def narrate_whereabouts_enabled() -> bool:
    """Whether JARVIS may PROACTIVELY narrate a resident's room-level whereabouts —
    the "Who's where: Sam in the dining room" clause injected into the ambient
    reasoning/reply context. DEFAULT OFF (9.256.0): residents heard it as constant,
    often-wrong spoken announcements of their location around the house.

    This is SEPARATE from the ``person_whereabouts`` master (:func:`_whereabouts_enabled`),
    which powers the fused per-person room MODEL. Turning narration off leaves that
    model fully intact — follow-you, room-aware audio routing, and "is this motion
    notable given who's present" all keep using it — it only stops the model from
    being spoken. Set the ``narrate_whereabouts`` config key true to restore the
    clause for anyone who wants the ambient location read-out. Never raises."""
    try:
        from . import jarvis_config
        v = jarvis_config.get("narrate_whereabouts", False)
        if v is True or (isinstance(v, str)
                         and v.strip().lower() in ("true", "1", "on", "yes")):
            return True
    except Exception:
        pass
    return False


def _is_resident(name: str) -> bool:
    """Whether a recognized face name is a flagged household resident (vs a guest)
    — the guard that keeps whereabouts inference from attributing a room to a
    resident while a guest might be the one in it. Never raises."""
    try:
        from . import face_roster
        return bool(face_roster.is_resident(name))
    except Exception:
        return False


def _attribute_face_room(hass, cam, home_room: Optional[str],
                         occupied_rooms: set) -> tuple:
    """The room a face sighting on ``cam`` counts for, deciding by the FLOOR PLAN
    first. Returns ``(room, ambiguous)``.

    The floor plan records which rooms each camera's field of view covers. When a
    camera covers a SINGLE room it frames that room and the sighting is unambiguous.
    When it covers MORE THAN ONE room its view spans a boundary (Sam's dining-room
    camera also looks into the living room, and is zoned to prove it), so a sighting
    cannot be pinned to the camera's mounting area alone. We resolve such an ambiguous
    sighting to the one covered room a live occupancy/zone sensor reads OCCUPIED (the
    zones/sensors are the supporting detail); if none or several are occupied we fall
    back to the camera's home room but flag it ``ambiguous`` so the lights sweep will
    not hold a neighbouring room on a sighting that is really next door. No floor-plan
    coverage for this camera → unchanged (home room, not ambiguous). Never raises."""
    try:
        from .camera_coverage import covered_rooms_for_camera
        covered = covered_rooms_for_camera(hass, cam)
    except Exception:
        covered = []
    if len(covered) <= 1:
        return home_room, False
    occupied = [r for r in covered if r in occupied_rooms]
    if len(occupied) == 1:
        return occupied[0], False
    return home_room, True


def per_person_locations(hass: HomeAssistant, summary: Optional[dict] = None) -> dict:
    """Best-known ROOM per identified person, fused from HA ``person.state``, recent
    face recognition (who → camera → room), and mmWave room occupancy.

    Conservative by design: a face sighting pins the room; otherwise a room is
    attributed to a person ONLY in the unambiguous sole-occupant case — exactly one
    home resident unlocated, exactly one occupied room unclaimed, no guest face
    seen, and that room not sensor-known to hold more than one person. Any occupied
    room with no safe attribution stays *unidentified*. Never fabricates identity;
    never raises.

    Returns ``{"people": [{name, state, room|None, basis, age_s, role}],
    "unidentified_rooms": [room, ...]}`` (``basis`` is ``"face"`` / ``"inferred"`` /
    ``None``).
    """
    out: dict = {"people": [], "unidentified_rooms": []}
    try:
        data = summary if isinstance(summary, dict) else get_presence_summary(hass)
    except Exception:
        return out
    people = data.get("people") or []
    rooms = data.get("rooms") or {}
    room_details = data.get("room_details") or {}
    occupied_rooms = set(rooms.keys())   # rooms a presence/occupancy sensor reads on

    # Face sightings → freshest room per person; which rooms a face already claims;
    # whether any non-resident (guest) is currently seen. The room a camera sighting
    # counts for is decided by the floor plan (see _attribute_face_room): a camera
    # whose FOV spans rooms does not pin the person to its mounting area.
    face_room: dict[str, dict] = {}   # name_lower -> {"room", "age_s", "ambiguous"}
    claimed_rooms: set = set()
    guest_sighted = False
    try:
        from .recognition import who_is_where, last_seen_at
        from .audio_routing import entity_area
        for cam, nm in (who_is_where(hass) or {}).items():
            if not nm:
                continue
            if not _is_resident(nm):
                guest_sighted = True
            room = _area_room_name(hass, entity_area(hass, cam))
            if not room:
                continue
            room, ambiguous = _attribute_face_room(hass, cam, room, occupied_rooms)
            if not room:
                continue
            age = None
            try:
                ls = last_seen_at(hass, cam)
                if ls is not None:
                    age = ls.get("age_seconds")
            except Exception:
                age = None
            key = nm.strip().lower()
            prev = face_room.get(key)
            if prev is None or (isinstance(age, int) and
                                (prev.get("age_s") is None or age < prev["age_s"])):
                face_room[key] = {"room": room, "age_s": age, "ambiguous": ambiguous}
            claimed_rooms.add(room)
    except Exception:
        pass

    # A person who just SPOKE from a room (voice/face-identified) is the strongest,
    # freshest fix — it wins over a camera sighting.
    speaker_rooms = _recent_speaker_rooms()

    for p in people:
        name = p.get("name") or ""
        key = name.strip().lower()
        entry = {"name": name, "state": p.get("state") or "", "room": None,
                 "basis": None, "age_s": None, "role": "resident",
                 "ambiguous": False}
        sp = speaker_rooms.get(key)
        fr = face_room.get(key)
        if sp:
            entry["room"] = sp["room"]
            entry["basis"] = "spoke"
            entry["age_s"] = sp.get("age_s")
            claimed_rooms.add(sp["room"])
        elif fr:
            entry["room"] = fr["room"]
            entry["basis"] = "face"
            entry["age_s"] = fr.get("age_s")
            entry["ambiguous"] = bool(fr.get("ambiguous"))
        out["people"].append(entry)

    # Safe sole-occupant inference: one unlocated home resident + one unclaimed
    # occupied room + no guest seen + that room is not multi-occupant.
    unclaimed = [r for r in rooms.keys() if r not in claimed_rooms]
    unlocated_home = [e for e in out["people"]
                      if e["state"] == "home" and e["room"] is None]
    if len(unlocated_home) == 1 and len(unclaimed) == 1 and not guest_sighted:
        room = unclaimed[0]
        occ = (room_details.get(room) or {}).get("occupants")
        if occ in (None, 1):
            unlocated_home[0]["room"] = room
            unlocated_home[0]["basis"] = "inferred"
            claimed_rooms.add(room)

    out["unidentified_rooms"] = [r for r in rooms.keys() if r not in claimed_rooms]
    return out


def people_in_room(loc: dict, room: Optional[str]) -> list:
    """Names of identified people that ``per_person_locations()`` placed in
    ``room``. Empty when ``room`` is falsy or nobody is attributed there. Lets a
    caller that already has the fused model (e.g. the proactive observer) ask
    "who is in the room this event happened in?" without recomputing. Never
    raises."""
    if not room:
        return []
    try:
        return [p["name"] for p in (loc.get("people") or [])
                if p.get("name") and p.get("room") == room]
    except Exception:
        return []


def whereabouts_clause(hass: HomeAssistant, summary: Optional[dict] = None,
                       loc: Optional[dict] = None) -> str:
    """Compact "who is where" clause for the presence context — identified people
    by room (with freshness), plus occupied rooms that stay unidentified. ``''``
    when there is nothing to add. ``loc`` may be a precomputed
    ``per_person_locations()`` result to reuse (so a caller that already has one
    does not recompute it); otherwise it is computed here. Never raises."""
    try:
        if loc is None:
            loc = per_person_locations(hass, summary=summary)
    except Exception:
        return ""
    bits: list[str] = []
    for e in loc.get("people", []):
        room = e.get("room")
        if not room:
            continue
        tail = ""
        if e.get("basis") in ("face", "spoke"):
            age = e.get("age_s")
            if isinstance(age, int):
                tail = (" (just now)" if age < 60
                        else f" ({age // 60}m ago)" if age < 3600
                        else f" ({age // 3600}h ago)")
        elif e.get("basis") == "inferred":
            tail = " (inferred)"
        bits.append(f"{e['name']} in the {room}{tail}")
    for r in loc.get("unidentified_rooms", []):
        bits.append(f"{r} occupied (unidentified)")
    if not bits:
        return ""
    return "Who's where: " + "; ".join(bits) + "."


def find_person(hass: HomeAssistant, name: str) -> Optional[dict]:
    """Find a person entity by friendly name (case-insensitive, partial match OK)."""
    needle = name.lower().strip()
    for state in hass.states.async_all("person"):
        friendly = state.attributes.get("friendly_name", "").lower()
        if needle in friendly or needle in state.entity_id.lower():
            return _person_state(hass, state.entity_id)
    return None
