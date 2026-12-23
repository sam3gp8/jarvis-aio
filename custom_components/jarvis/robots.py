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


def reset() -> None:
    """Clear the dispatch memory (tests / reload)."""
    _DISPATCH.clear()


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
