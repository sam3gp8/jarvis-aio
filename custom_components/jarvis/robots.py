"""
JARVIS robot fleet (MCU-GCR-002, M19 — machines beyond the house core; gap 12).

Vacuums and mowers are one capability class: a robot that works an area and
should not be set loose where a person is, nor sent to an area another robot is
already working. This module holds the deterministic, offline helpers that make
that safe — discovery, state classification, the segment-response parser (with
the #774 entity-keyed unwrap fix), and the two dispatch guards the roadmap names:

* **Occupancy guard** — JARVIS does not start a robot in an area that looks
  occupied unless the owner says so.
* **No-overlap guard** — JARVIS does not send a second robot to an area it just
  sent another robot to.

No world-mutating call lives here — actuation stays in the agent's robot tools,
behind the universal actuator seam and the authority check. These helpers are
read-only / bookkeeping, so they add no kernel actuator path. Never raise.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

_LOGGER = logging.getLogger(__name__)

ROBOT_DOMAINS = ("vacuum", "lawn_mower")

# Normalised "the robot is working an area right now" states. A busy robot holds
# its area for the no-overlap guard; "returning" counts (it was just working it).
_BUSY_STATES = {"cleaning", "mowing", "returning"}
# States that mean the robot needs a human — surfaced by a later alert slice.
_ALERT_STATES = {"error"}

# How long a dispatch "holds" an area for the no-overlap guard (a typical clean /
# mow outlasts a few minutes; this is the window in which a second robot sent to
# the same area is treated as an overlap). Internal; not a user setting.
_DISPATCH_HOLD_S = 1800

# room(lowercased) -> (entity_id, ts) of the last robot JARVIS dispatched there.
_DISPATCH: dict[str, tuple[str, float]] = {}

# entity_id -> last classified phase, for alert edge detection.
_LAST_ROBOT: dict[str, str] = {}
# spoken alert line -> ts, cross-call dedupe.
_ALERT_SPOKEN: dict[str, float] = {}
_ALERT_DEDUPE_S = 1800
# True once a "clean while away" offer has been made for the current away episode;
# cleared when someone comes home.
_AWAY_CLEAN_OFFERED = {"v": False}

# Attribute-text keywords that mean the robot needs a human even if its state
# isn't literally "error" (a bin that's full, a brush tangled, a robot stuck).
_PROBLEM_WORDS = (
    "full", "stuck", "tangl", "trapped", "cliff", "jam", "blocked", "lost",
    "wedged", "error", "fault", "empty the", "bin ", "dustbin", "stranded",
)
_BIN_FULL_WORDS = ("full", "empty the", "dustbin", "bin full", "bin is full")


def reset() -> None:
    """Clear the dispatch + alert memory (tests / reload)."""
    _DISPATCH.clear()
    _LAST_ROBOT.clear()
    _ALERT_SPOKEN.clear()
    _AWAY_CLEAN_OFFERED["v"] = False


def robot_alerts_enabled(hass) -> bool:
    """Whether JARVIS speaks up when a robot needs a human (error / stuck /
    bin-full). Off by default — a proactive surface the owner turns on."""
    return _as_bool(_opt(hass, "robot_alerts_enabled", False), False)


def clean_when_away_enabled(hass) -> bool:
    """Whether JARVIS offers to run the vacuum once everyone has left. Off by
    default — a proactive surface the owner turns on. Suggestion-first: the offer
    never starts a robot on its own."""
    return _as_bool(_opt(hass, "robot_clean_when_away", False), False)


# ── config ───────────────────────────────────────────────────────────────────

def _opt(hass, key: str, default=None):
    try:
        from .const import DOMAIN
        for data in (hass.data.get(DOMAIN, {}) or {}).values() if hass else ():
            rc = data.get("runtime_config") if isinstance(data, dict) else None
            if isinstance(rc, dict) and rc.get(key) not in (None, ""):
                return rc[key]
    except Exception:
        pass
    try:
        from . import jarvis_config
        v = jarvis_config.get(key, None)
        return default if v in (None, "") else v
    except Exception:
        return default


def _as_bool(v, default: bool = False) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def area_guard_enabled(hass) -> bool:
    """Whether the occupancy + no-overlap guards apply. ON by default — a robot
    loosed into an occupied room, or two robots into one area, is the failure the
    roadmap calls out. The owner can turn it off, and any single dispatch can
    override it with ``force``."""
    return _as_bool(_opt(hass, "robot_area_guard_enabled", True), True)


# ── pure helpers (unit-testable without HA) ───────────────────────────────────

def robot_kind(entity_id: str) -> Optional[str]:
    dom = str(entity_id or "").split(".", 1)[0]
    if dom == "vacuum":
        return "vacuum"
    if dom == "lawn_mower":
        return "mower"
    return None


def classify_state(state) -> str:
    """Normalise a robot state to working / busy / idle / error / unavailable."""
    s = str(state or "").strip().lower()
    if s in ("unavailable", "unknown", "none", ""):
        return "unavailable"
    if s in _ALERT_STATES:
        return "error"
    if s in ("cleaning", "mowing"):
        return "working"
    if s == "returning":
        return "returning"
    if s in ("docked", "idle", "paused"):
        return s
    return s


def is_busy_state(state) -> bool:
    return str(state or "").strip().lower() in _BUSY_STATES


def parse_segments(resp, entity_id: str) -> list:
    """Parse a ``vacuum.get_segments`` response into ``[(name, segment_id), …]``.

    Fixes #774: a service called with ``return_response`` on a specific entity
    comes back keyed by that entity_id — ``{"vacuum.x": {"segments": [...]}}`` —
    so the real payload must be unwrapped from under the entity_id first (the
    weather-forecast path already does this). Then the many shapes integrations
    use are handled: a ``{"segments": [...]}`` envelope, a bare list, or a
    name→id mapping. Never raises; returns ``[]`` when nothing parses."""
    try:
        raw = resp
        # #774 unwrap: {entity_id: <payload>} → <payload>
        if isinstance(raw, dict) and isinstance(raw.get(entity_id), (dict, list)):
            raw = raw[entity_id]
        if isinstance(raw, list):
            entries = raw
        elif isinstance(raw, dict):
            entries = raw.get("segments")
            if not isinstance(entries, list):
                entries = []
        else:
            entries = []
        pairs: list = []
        for e in entries:
            if isinstance(e, dict) and "segment_id" in e and "name" in e:
                pairs.append((str(e["name"]), e["segment_id"]))
            elif isinstance(e, (list, tuple)) and len(e) >= 2:
                pairs.append((str(e[0]), e[1]))
        if not pairs and isinstance(raw, dict):
            for k, v in raw.items():
                if k not in ("segments",) and isinstance(v, (int, str)):
                    pairs.append((str(k), v))
        return pairs
    except Exception:
        return []


def match_segment(pairs: list, room: str):
    """Find the (name, segment_id) for a room name — exact first, then a
    substring match either way. None when nothing matches."""
    want = str(room or "").strip().lower()
    if not want:
        return None
    return (next((p for p in pairs if p[0].strip().lower() == want), None)
            or next((p for p in pairs if want in p[0].strip().lower()
                     or p[0].strip().lower() in want), None))


# ── discovery + occupancy / overlap guards ────────────────────────────────────

def robots(hass) -> list:
    """Every vacuum.* and lawn_mower.* entity as a uniform record. Never raises."""
    out: list[dict] = []
    try:
        from . import presence, audio_routing
        for dom in ROBOT_DOMAINS:
            for st in hass.states.async_all(dom):
                aid = None
                try:
                    aid = audio_routing.entity_area(hass, st.entity_id)
                except Exception:
                    aid = None
                attrs = getattr(st, "attributes", {}) or {}
                out.append({
                    "entity_id": st.entity_id,
                    "kind": robot_kind(st.entity_id),
                    "name": attrs.get("friendly_name", st.entity_id),
                    "state": getattr(st, "state", None),
                    "area_id": aid,
                    "area": presence._area_room_name(hass, aid) if aid else None,
                })
    except Exception:
        pass
    return out


def area_is_occupied(hass, room_name: str, *, locations=None) -> bool:
    """True when a room looks occupied right now: a person the whereabouts model
    places there, or a motion/occupancy/presence sensor in that area reading
    'on'. Best-effort; False on any error (a guard that fails open would be worse
    than one that occasionally lets a clean through)."""
    room = str(room_name or "").strip().lower()
    if not room:
        return False
    try:
        from . import presence
        loc = locations if locations is not None else presence.per_person_locations(hass)
        if presence.people_in_room(loc, room):
            return True
    except Exception:
        pass
    try:
        from . import presence, audio_routing
        for st in hass.states.async_all("binary_sensor"):
            attrs = getattr(st, "attributes", {}) or {}
            if attrs.get("device_class") not in ("motion", "occupancy", "presence"):
                continue
            if str(getattr(st, "state", "")).strip().lower() != "on":
                continue
            aid = audio_routing.entity_area(hass, st.entity_id)
            if presence._area_room_name(hass, aid) == room:
                return True
    except Exception:
        pass
    return False


def record_dispatch(room_name: str, entity_id: str, now: Optional[float] = None) -> None:
    room = str(room_name or "").strip().lower()
    if room:
        _DISPATCH[room] = (entity_id, time.time() if now is None else now)


def another_robot_recently_sent(room_name: str, entity_id: str,
                                now: Optional[float] = None,
                                window: float = _DISPATCH_HOLD_S) -> Optional[str]:
    """The entity_id of a DIFFERENT robot JARVIS sent to this room within the
    window, or None. Backs the no-overlap guard without needing a robot to
    report which segment it is on."""
    room = str(room_name or "").strip().lower()
    rec = _DISPATCH.get(room)
    if not rec:
        return None
    other, ts = rec
    now = time.time() if now is None else now
    if other and other != entity_id and (now - ts) < window:
        return other
    return None


# ── robot alerts (stuck / bin-full / error) ───────────────────────────────────

def _robot_label(entity_id: str, friendly_name: str = "") -> str:
    name = str(friendly_name or "").strip() or str(entity_id or "").split(".", 1)[-1].replace("_", " ")
    return name.strip() or "the robot"


def _problem_reason(attrs: dict) -> Optional[str]:
    """A human-readable problem drawn from a robot's attributes (error/status
    text, or a bin-full flag), or None. Portable across integrations that carry
    the detail in different attribute names."""
    for key in ("error", "status", "last_error", "state_reason", "message"):
        val = attrs.get(key)
        if isinstance(val, str) and val.strip():
            low = val.strip().lower()
            if low in ("none", "ok", "no error", "clear"):
                continue
            if any(w in low for w in _PROBLEM_WORDS):
                return val.strip()
    # explicit bin-full style boolean attributes
    for key in ("bin_full", "dustbin_full", "bin", "mop_full"):
        v = attrs.get(key)
        if isinstance(v, bool) and v:
            return "the bin is full"
        if isinstance(v, str) and v.strip().lower() in ("full", "true", "on"):
            return "the bin is full"
    return None


def alert_line(label: str, phase: str, reason: Optional[str]) -> str:
    if reason:
        return f"{label} needs you: {reason}."
    if phase == "error":
        return f"{label} has stopped with an error."
    return f"{label} needs attention."


async def observe_robot(hass, entity_id: str, new_state, old_state=None, *,
                        attrs: Optional[dict] = None, friendly_name: str = "",
                        now: Optional[float] = None, announce=None) -> dict:
    """Process one robot state change and speak up once when it enters a state
    that needs a human (error, or a problem named in its attributes). Edge-only,
    deduped. Never raises. Seam injectable (sync or async announce)."""
    try:
        if not robot_alerts_enabled(hass):
            return {"skip": "disabled"}
        attrs = attrs or {}
        now = time.time() if now is None else now
        phase = classify_state(new_state)
        prev = _LAST_ROBOT.get(entity_id)
        if prev is None and old_state is not None:
            prev = classify_state(old_state)
        _LAST_ROBOT[entity_id] = phase

        reason = _problem_reason(attrs)
        is_problem = phase == "error" or reason is not None
        was_problem = prev == "error"
        if not is_problem:
            return {"skip": "ok", "phase": phase}
        if was_problem and reason is None:
            return {"skip": "no_edge", "phase": phase}

        label = _robot_label(entity_id, friendly_name or attrs.get("friendly_name", ""))
        msg = alert_line(label, phase, reason)
        last = _ALERT_SPOKEN.get(msg)
        if last is not None and now - last < _ALERT_DEDUPE_S:
            return {"skip": "deduped", "phase": phase}
        _ALERT_SPOKEN[msg] = now
        res = (announce or (lambda t: None))(msg)
        if hasattr(res, "__await__"):
            await res
        return {"alert": "robot_problem", "phase": phase, "message": msg,
                "reason": reason}
    except Exception as exc:
        _LOGGER.debug("JARVIS robot alert observe error (%s): %s", entity_id, exc)
        return {"skip": "error"}


# ── "clean when everyone leaves" (suggestion-first) ────────────────────────────

def _dockable_vacuum(hass):
    """A docked/idle vacuum that could be run now, or None."""
    try:
        for st in hass.states.async_all("vacuum"):
            if classify_state(getattr(st, "state", None)) in ("docked", "idle"):
                return st
    except Exception:
        pass
    return None


def clean_when_away_suggestion(hass, now: float = None, *, everyone_away=None) -> list:
    """When everyone has just left and a vacuum is idle, OFFER to run it — a
    suggestion, never an action. One offer per away episode; re-armed when someone
    comes home. Off unless the owner enables it. Never raises."""
    out: list = []
    try:
        if not clean_when_away_enabled(hass):
            return out
        if everyone_away is None:
            from . import presence
            everyone_away = presence.everyone_confidently_away(hass)
        if not everyone_away:
            _AWAY_CLEAN_OFFERED["v"] = False      # re-arm for the next time out
            return out
        if _AWAY_CLEAN_OFFERED["v"]:
            return out
        vac = _dockable_vacuum(hass)
        if vac is None:
            return out
        _AWAY_CLEAN_OFFERED["v"] = True
        label = _robot_label(vac.entity_id,
                             getattr(vac, "attributes", {}).get("friendly_name", ""))
        lang = "en"
        try:
            from . import cognition
            lang = cognition._lang(hass)
        except Exception:
            lang = "en"
        try:
            from . import anticipation_i18n as _ai
            msg = _ai.message("robot_clean_away", lang, robot=label)
        except Exception:
            msg = f"Everyone's out — shall I run {label} while the house is empty?"
        out.append({
            "type": "anticipation_clean_away", "urgency": "low",
            "message": msg, "pattern_key": "clean_when_away", "offer": True,
        })
    except Exception as exc:
        _LOGGER.debug("JARVIS clean-when-away error: %s", exc)
    return out


# ── alert watcher ──────────────────────────────────────────────────────────────

class RobotAlertWatcher:
    """Listens for vacuum.* / lawn_mower.* state changes and speaks a one-off
    alert when a robot needs a human. Checks the enable switch per event, so
    toggling needs no reload. Tracker + announce getters injectable for tests."""

    def __init__(self, hass, tracker=None, *, honorific_getter=None,
                 tts_getter=None, speakers_getter=None):
        self.hass = hass
        self._tracker = tracker
        self._unsub = None
        self._honorific_getter = honorific_getter or (lambda: "")
        self._tts_getter = tts_getter or (lambda: None)
        self._speakers_getter = speakers_getter or (lambda: [])

    def _default_tracker(self, entities, cb):
        from homeassistant.helpers.event import async_track_state_change_event
        return async_track_state_change_event(self.hass, entities, cb)

    async def _announce(self, text: str) -> None:
        try:
            from . import tts_helper
            tts = self._tts_getter()
            speakers = self._speakers_getter() or []
            if not tts or not speakers:
                return
            await tts_helper.async_announce(
                self.hass, text, tts, speakers, context="robot")
        except Exception as exc:
            _LOGGER.debug("JARVIS robot alert announce failed: %s", exc)

    async def async_start(self) -> None:
        entities = []
        try:
            for dom in ROBOT_DOMAINS:
                entities += [st.entity_id for st in self.hass.states.async_all(dom)]
        except Exception:
            entities = []
        if not entities:
            _LOGGER.info("JARVIS robot alerts: no robots found.")
            return

        from homeassistant.core import callback

        # @callback: this only schedules a coroutine, so it must run on the event
        # loop. A plain def is dispatched to an executor thread, where
        # async_create_task trips HA's thread-safety guard and _handle is never
        # awaited — the robot alert would silently never fire (HA 2026.x).
        @callback
        def _cb(event):
            self.hass.async_create_task(self._handle(event))

        self._unsub = (self._tracker or self._default_tracker)(entities, _cb)
        _LOGGER.info("JARVIS robot alerts active on: %s", ", ".join(entities))

    async def _handle(self, event) -> None:
        try:
            new = event.data.get("new_state")
            if new is None:
                return
            old = event.data.get("old_state")
            await observe_robot(
                self.hass, new.entity_id, new.state,
                getattr(old, "state", None) if old is not None else None,
                attrs=getattr(new, "attributes", {}) or {},
                friendly_name=getattr(new, "attributes", {}).get("friendly_name", ""),
                announce=self._announce)
        except Exception as exc:
            _LOGGER.debug("JARVIS robot alert handler error: %s", exc)

    async def async_stop(self) -> None:
        if self._unsub:
            try:
                self._unsub()
            except Exception:
                pass
            self._unsub = None
