"""
JARVIS camera-event perception (MCU-GCR-002, M18 — new perception inputs; the
observer half of gap 21).

Modern cameras (ONVIF, Frigate, Reolink, …) expose their on-device detections —
a person, a vehicle, an animal, a line-crossing, a doorbell press — as Home
Assistant ``event.*`` entities. JARVIS's vision tier already *looks* at camera
frames and narrates them, but that costs a model call. These detection events are
free: the camera did the work. This module reads them as a **low-cost perception
signal** into the observer's awareness buffer, so "what happened outside?" and the
briefing can mention a detection even when the vision tier never ran.

Design rules this module holds to:

* **Cheap and offline.** No model call, no world-mutating service call. A detection
  is recorded into the observer's recent-events buffer (the same place camera
  reviews land) and nothing else. Deterministic; never raises into callers.
* **De-duplicated against the vision narration.** If the vision tier already
  narrated the same camera/area within the window, the richer narration wins and
  the cheap event is dropped — JARVIS does not say "person at the door" twice.
* **Portable, never hard-coded.** No vendor or entity id is baked in: a detection
  entity is found by its ``event`` device_class (motion/doorbell) or by a
  recognised detection class in its ``event_types``, plus an explicit owner list.
  Exclusions are honoured.
* **Off by default.** A new perception surface stays dormant until the owner turns
  it on.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Default window (seconds): both the per-(entity, detection) debounce and the
# look-back used to suppress a detection the vision tier already narrated.
_DEFAULT_DEDUP_S = 120

# Canonical detection label ← the many strings cameras use for the same thing.
# Matched against the event_type's TOKENS (camelCase and separators split out), so
# "PersonDetected", "person_detected" and "person" all map to "person" while
# "loitering" is NOT dragged into "doorbell" by the trailing "ring". A token
# matches a needle when it equals the needle or begins with it (anchored, never a
# mid-word substring).
_PERCEPTION_CLASSES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("person", "people", "human", "pedestrian"), "person"),
    (("vehicle", "car", "truck", "motorcycle", "motorbike", "bus", "bicycle"), "vehicle"),
    (("animal", "dog", "cat", "pet"), "animal"),
    (("face", "known", "recognized", "recognised"), "face"),
    (("package", "parcel", "delivery"), "package"),
    (("linecross", "crossline", "cross", "crossing", "tripwire",
      "intrusion", "region", "zone"), "line crossing"),
    (("doorbell", "ring", "button", "press", "pressed", "chime", "visitor"), "doorbell"),
    (("sound", "audio", "noise", "cry", "glass", "gunshot", "scream", "bark"), "sound"),
    (("motion", "movement", "moving", "activity"), "motion"),
)

# event_types that carry no detection — the entity's idle / startup value.
_IGNORE_EVENT_TYPES = {"", "none", "initial", "idle", "clear", "off", "unknown"}

# Per-(entity_id, label) last-recorded time, so one detection repeating within the
# window isn't recorded over and over. Module-level; resets on restart (fine).
_LAST: dict[tuple[str, str], float] = {}


def reset() -> None:
    """Clear the per-detection debounce memory (tests / reload)."""
    _LAST.clear()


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


def _as_list(v) -> list:
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str):
        return [p.strip() for p in v.split(",") if p.strip()]
    return []


def camera_events_enabled(hass) -> bool:
    """Off by default — reading camera detections into awareness is an owner-chosen
    perception surface."""
    return _as_bool(_opt(hass, "camera_events_enabled", False), False)


def dedup_seconds(hass) -> int:
    try:
        v = int(_opt(hass, "camera_event_dedup_seconds", _DEFAULT_DEDUP_S))
    except (TypeError, ValueError):
        return _DEFAULT_DEDUP_S
    return max(5, min(3600, v))


# ── pure helpers (unit-testable without HA) ───────────────────────────────────

def _tokens(s) -> list[str]:
    """Split an event_type into lowercase word tokens: camelCase boundaries first
    ('PersonDetected' → person, detected), then any non-alphanumeric separator."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(s or ""))
    return [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]


def classify_event_type(event_type) -> Optional[str]:
    """Map a camera's event_type to a canonical detection label, or None to ignore
    an idle/startup value. An unrecognised but real detection keeps its own cleaned
    name so it is never silently swallowed."""
    raw = str(event_type or "").strip()
    if raw.lower() in _IGNORE_EVENT_TYPES:
        return None
    toks = _tokens(raw)
    if not toks:
        return None
    for needles, label in _PERCEPTION_CLASSES:
        for t in toks:
            if any(t == k or t.startswith(k) for k in needles):
                return label
    # A real but unmapped detection class — surface it as itself, tidied.
    return raw.replace("_", " ").strip().lower()


def looks_like_camera_event(device_class, event_types) -> bool:
    """A portable, vendor-neutral test for a camera/ONVIF detection entity: either
    HA classes it motion/doorbell, or it advertises a recognised detection class."""
    if str(device_class or "").strip().lower() in ("motion", "doorbell"):
        return True
    for et in (event_types or []):
        if classify_event_type(et) in (
                "person", "vehicle", "animal", "face", "package",
                "line crossing", "doorbell", "sound", "motion"):
            return True
    return False


def camera_token(entity_id: str, friendly_name: str = "") -> str:
    """A stable lowercased token naming the camera an event entity belongs to, used
    to match against a vision narration's camera name. The trailing detection word
    (…_person, …_motion) is stripped so event.front_door_person → 'front door'."""
    obj = str(entity_id or "").split(".", 1)[-1]
    name = str(friendly_name or obj).strip().lower()
    for suffix_set, _label in _PERCEPTION_CLASSES:
        for k in suffix_set:
            for sep in ("_", " "):
                tail = f"{sep}{k}"
                if name.endswith(tail):
                    name = name[: -len(tail)]
    return name.replace("_", " ").strip()


def summary_line(label: str, friendly_name: str, area: Optional[str] = None) -> str:
    where = (friendly_name or "").strip()
    base = f"{label} detected"
    if where:
        base += f" ({where})"
    if area:
        base += f" in the {area}"
    return base


# ── de-dup seam (default reads the observer's recent camera narration) ─────────

def _default_is_vision_recent(hass, *, area, token, within_s) -> bool:
    """True when the vision tier already narrated the same camera/area within the
    window, so the cheap detection should defer to it. Best-effort; False on any
    error (fail toward recording — a missed dedup only means one extra line)."""
    try:
        from . import observer
        cutoff = time.time() - float(within_s)
        tkn = (token or "").strip().lower()
        ar = (area or "").strip().lower()
        for ev in observer.recent_camera_narrations(within_s):
            if ev.get("ts", 0) < cutoff:
                continue
            cam = str(ev.get("camera") or "").strip().lower()
            evar = str(ev.get("area") or "").strip().lower()
            if ar and evar and ar == evar:
                return True
            if tkn and cam and (tkn in cam or cam in tkn):
                return True
    except Exception:
        pass
    return False


def _default_record(hass, *, camera, summary, area) -> None:
    try:
        from . import observer
        observer.record_camera_event(
            camera, summary, category="perception", notable=False)
    except Exception as exc:
        _LOGGER.debug("JARVIS camera-event record failed (%s): %s", camera, exc)


# ── the observe step (sync, cheap, no I/O — safe on the event loop) ────────────

def observe(hass, entity_id: str, event_type, *, friendly_name: str = "",
            area: Optional[str] = None, now: Optional[float] = None,
            record=None, is_vision_recent=None) -> dict:
    """Process one camera detection. Records a cheap perception line into the
    observer's awareness buffer unless disabled, idle, debounced, or already
    covered by a recent vision narration. Never raises. Seams injectable."""
    try:
        if not camera_events_enabled(hass):
            return {"skip": "disabled"}
        label = classify_event_type(event_type)
        if label is None:
            return {"skip": "idle"}

        now = time.time() if now is None else now
        window = dedup_seconds(hass)
        key = (entity_id, label)
        last = _LAST.get(key)          # None ⇒ never seen ⇒ never debounce the first
        if last is not None and now - last < window:
            return {"skip": "debounced", "label": label}
        _LAST[key] = now

        record = record or (lambda **kw: _default_record(hass, **kw))
        vision_recent = is_vision_recent or (
            lambda **kw: _default_is_vision_recent(hass, **kw))
        token = camera_token(entity_id, friendly_name)

        if vision_recent(area=area, token=token, within_s=window):
            return {"skip": "vision_covered", "label": label}

        record(camera=(token or friendly_name or entity_id),
               summary=summary_line(label, friendly_name, area), area=area)
        return {"recorded": True, "label": label, "camera": token,
                "summary": summary_line(label, friendly_name, area)}
    except Exception as exc:
        _LOGGER.debug("JARVIS camera-event observe error (%s): %s", entity_id, exc)
        return {"skip": "error"}


# ── discovery + watcher ────────────────────────────────────────────────────────

def _excluded(hass, entity_id: str) -> bool:
    try:
        from .entity_filter import is_excluded
        return bool(is_excluded(hass, entity_id))
    except Exception:
        return False


def event_entities(hass) -> list:
    """Camera/ONVIF detection entities: the owner's explicit list plus any event.*
    entity that classes as a camera event. De-duplicated; exclusions honoured.
    Never raises."""
    out: list[str] = []
    seen: set[str] = set()
    want = set(_as_list(_opt(hass, "camera_event_entities", [])))
    try:
        for st in hass.states.async_all("event"):
            eid = st.entity_id
            if eid in seen or _excluded(hass, eid):
                continue
            attrs = getattr(st, "attributes", {}) or {}
            if eid in want or looks_like_camera_event(
                    attrs.get("device_class"), attrs.get("event_types")):
                out.append(eid)
                seen.add(eid)
    except Exception:
        pass
    # Keep an explicit id even if it isn't live yet (owner knows their setup).
    for eid in want:
        if eid not in seen and not _excluded(hass, eid):
            out.append(eid)
            seen.add(eid)
    return sorted(out)


class CameraEventsWatcher:
    """Listens for camera detection ``event.*`` state changes and feeds each
    through ``observe``. Registered on the entities present at setup; the handler
    checks the enable switch each event, so toggling it needs no reload. The
    tracker is injectable so the logic is unit-testable without Home Assistant."""

    def __init__(self, hass, tracker=None):
        self.hass = hass
        self._tracker = tracker
        self._unsub = None

    def _default_tracker(self, entities, cb):
        from homeassistant.helpers.event import async_track_state_change_event
        return async_track_state_change_event(self.hass, entities, cb)

    async def async_start(self) -> None:
        entities = event_entities(self.hass)
        if not entities:
            _LOGGER.info("JARVIS camera events: no camera detection entities found.")
            return

        from homeassistant.core import callback

        # @callback: run on the event loop, matching the module's sibling
        # listeners. A plain def is dispatched to an executor thread; the body
        # only touches in-memory buffers (GIL-safe) but belongs on the loop by
        # HA's contract (HA 2026.x).
        @callback
        def _cb(event):
            try:
                new = event.data.get("new_state")
                if new is None:
                    return
                attrs = getattr(new, "attributes", {}) or {}
                area = None
                try:
                    from . import audio_routing
                    area = audio_routing.entity_area(self.hass, new.entity_id)
                except Exception:
                    area = None
                observe(self.hass, new.entity_id, attrs.get("event_type"),
                        friendly_name=attrs.get("friendly_name", ""), area=area)
            except Exception as exc:
                _LOGGER.debug("JARVIS camera events cb: %s", exc)

        self._unsub = (self._tracker or self._default_tracker)(entities, _cb)
        _LOGGER.info("JARVIS camera events active on: %s", ", ".join(entities))

    async def async_stop(self) -> None:
        if self._unsub:
            try:
                self._unsub()
            except Exception:
                pass
            self._unsub = None
