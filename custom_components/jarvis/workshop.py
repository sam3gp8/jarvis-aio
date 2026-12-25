"""
JARVIS workshop watch (MCU-GCR-002, M19 — machines beyond the house core; gap 12).

A 3D printer is the household machine that runs the longest unattended and fails
the most expensively: a print can detach, turn to spaghetti, or jam hours into a
job while no one is watching. Home Assistant surfaces every mainstream printer
stack — OctoPrint, Moonraker/Klipper (Mainsail/Fluidd), Bambu Lab, PrusaLink —
as a state ``sensor.*`` (printing / paused / finished / error) and a progress
``sensor.*`` (0–100 %). This module reads those and speaks up at the moments that
matter.

Design rules this module holds to:

* **Quiet by default, notable-only.** Off until the owner turns it on. Even then
  it pushes an alert *only* on a finish, a failure, or a pause — the moments a
  person acts on. Ongoing progress is a **pull**: it rides the briefing, never an
  interruption. (JARVIS's speak-vs-quiet discipline — a running print is not news.)
* **Deterministic and offline.** The finish/failure/pause decision is a pure state
  read; it works with every LLM provider down. The one optional model call is a
  look at the print-bed camera *after a failure* — a rare edge, gracefully skipped
  when no camera or vision provider is set up.
* **Portable, never hard-coded.** No vendor or entity id is baked in. A printer is
  found by a vendor/integration token in its id/name (octoprint, moonraker, bambu,
  prusa, klipper, …) plus a state/progress hint, or by the owner's explicit list.
  Exclusions are honoured.
* **No world-mutating service call.** Alerts go out through the shared announce
  helper; the failure look-see reuses the camera analyze path. So the actuation
  kernel's bypass ledger is untouched, and there is no new agent tool — the owner
  already has ``look_at_camera`` for an on-demand check.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Vendor / integration tokens that mark an entity as belonging to a 3D printer.
# Portable across the mainstream HA printer stacks; the owner's explicit entity
# list is the escape hatch for anything unusual.
_PRINTER_HINTS: tuple[str, ...] = (
    "octoprint", "moonraker", "klipper", "mainsail", "fluidd", "bambu",
    "prusa", "prusalink", "creality", "anycubic", "elegoo", "sovol", "voron",
    "3d_print", "3dprint", "3d_printer", "printer", "print",
)

# Tokens that mark the *state* entity of a printer (vs. its many temperature /
# progress / fan sensors).
_STATE_HINTS: tuple[str, ...] = ("state", "status", "stage", "phase")

# Tokens that mark the *progress* entity of a printer.
_PROGRESS_HINTS: tuple[str, ...] = (
    "progress", "percent", "percentage", "completion", "complete", "job",
)

# State vocabulary → canonical phase. Matched against the value's tokens, anchored
# (a token equals or begins with a needle), never a mid-word substring.
_PHASES: tuple[tuple[tuple[str, ...], str], ...] = (
    # order matters: failed / paused / done are checked before the broad "printing"
    (("error", "failed", "fail", "fault", "cancelled", "canceled", "cancelling",
      "canceling", "aborted", "abort", "stopped", "halt", "dead", "offline_error"), "failed"),
    (("paused", "pausing", "pause"), "paused"),
    (("finished", "finish", "complete", "completed", "done", "success",
      "succeeded"), "done"),
    (("printing", "running", "busy", "working", "resuming", "resume",
      "heating", "bed_leveling", "leveling", "calibrating", "prepare",
      "preparing", "slicing"), "printing"),
    (("operational", "idle", "standby", "ready", "online", "waiting",
      "prepared", "on", "off", "available"), "idle"),
    (("unavailable", "unknown", "none", "offline", "disconnected", "null"), "offline"),
)

# A print is treated as finished when progress reaches this percent, for the stacks
# (OctoPrint) that return to "operational" instead of emitting a "finished" state.
_FINISH_PCT = 99.0
# Below this, a job is considered reset (a new print started) — clears the
# finish-once latch.
_RESET_PCT = 5.0

# Cross-entity spoken-line dedupe window (seconds): the same alert line is not
# spoken twice inside this window, whichever entity fired it (a printer that
# reports both an explicit "finished" state and a 100 % progress would otherwise
# announce twice).
_SPEAK_DEDUPE_S = 300

# Last classified phase per state entity, to detect an edge across a restart-safe
# window. Module-level; resets on restart (a fresh read re-establishes the edge).
_LAST_PHASE: dict[str, str] = {}
# Progress entities for which a finish has already been announced this job.
_JOB_DONE: set[str] = set()
# message → last-spoken ts, for the cross-entity dedupe gate.
_SPOKEN: dict[str, float] = {}


def reset() -> None:
    """Clear all module memory (tests / reload)."""
    _LAST_PHASE.clear()
    _JOB_DONE.clear()
    _SPOKEN.clear()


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


def workshop_alerts_enabled(hass) -> bool:
    """Off by default — a proactive interruption surface is owner-chosen."""
    return _as_bool(_opt(hass, "workshop_alerts_enabled", False), False)


def camera_check_enabled(hass) -> bool:
    """When a print fails, look at the print-bed camera for a confirming still.
    On by default *within* the feature (only reached once alerts are enabled, and
    only on the rare failure edge)."""
    return _as_bool(_opt(hass, "workshop_camera_check", True), True)


# ── pure helpers (unit-testable without HA) ────────────────────────────────────

def _tokens(s) -> list[str]:
    """Lowercase word tokens of a string: camelCase boundaries first, then any
    non-alphanumeric separator ('PrintFinished' → print, finished)."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(s or ""))
    return [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]


def _has_hint(entity_id: str, friendly_name: str, hints: tuple[str, ...]) -> bool:
    hay = f"{entity_id} {friendly_name}".lower()
    toks = set(_tokens(hay))
    for h in hints:
        if "_" in h or " " in h:          # multi-word hint: substring on the haystack
            if h.replace(" ", "_") in hay.replace(" ", "_") or h in hay:
                return True
        elif any(t == h or t.startswith(h) for t in toks):
            return True
    return False


def classify_state(value) -> Optional[str]:
    """Map a printer state value to a canonical phase
    (printing/paused/done/failed/idle/offline), or None if it names no phase."""
    raw = str(value if value is not None else "").strip()
    toks = _tokens(raw)
    if not toks:
        # An empty / whitespace value is an offline/unknown reading.
        return "offline"
    for needles, phase in _PHASES:
        for t in toks:
            if any(t == k or t.startswith(k) for k in needles):
                return phase
    return None


def is_printer_state_entity(entity_id: str, friendly_name: str, value) -> bool:
    """A portable test for a printer's *state* entity: a vendor hint in id/name,
    plus either a state/status word or a value that classifies as a print phase."""
    if not _has_hint(entity_id, friendly_name, _PRINTER_HINTS):
        return False
    if _has_hint(entity_id, friendly_name, _STATE_HINTS):
        return True
    return classify_state(value) is not None


def is_printer_progress_entity(entity_id: str, friendly_name: str) -> bool:
    """A printer's *progress* entity: a vendor hint plus a progress word."""
    return (_has_hint(entity_id, friendly_name, _PRINTER_HINTS)
            and _has_hint(entity_id, friendly_name, _PROGRESS_HINTS))


def progress_pct(value, unit: str = "") -> Optional[float]:
    """Normalise a progress reading to 0–100. A 0–1 fraction (no % unit) is scaled
    up; a percent is clamped. None when the value isn't a number."""
    try:
        v = float(str(value).strip().rstrip("%").strip())
    except (TypeError, ValueError):
        return None
    if v != v:                                   # NaN
        return None
    u = str(unit or "").strip()
    if u != "%" and 0.0 <= v <= 1.0:
        v *= 100.0
    return max(0.0, min(100.0, v))


def printer_name(entity_id: str, friendly_name: str = "") -> str:
    """A clean display name for the printer: the friendly name (or object id) with
    a trailing state/status/progress word stripped off."""
    obj = str(entity_id or "").split(".", 1)[-1]
    name = str(friendly_name or obj).strip()
    low = name.lower()
    for word in (_STATE_HINTS + _PROGRESS_HINTS):
        for sep in (" ", "_"):
            tail = f"{sep}{word}"
            if low.endswith(tail):
                name = name[: -len(tail)]
                low = name.lower()
    name = name.replace("_", " ").strip()
    return name or "the printer"


def finish_line(name: str) -> str:
    return f"{name} has finished its print."


def failure_line(name: str) -> str:
    return f"{name} reports a print failure."


def pause_line(name: str) -> str:
    return f"{name} has paused its print."


# ── spoken-line dedupe gate ────────────────────────────────────────────────────

def _speak_gate(msg: str, now: float, window: int = _SPEAK_DEDUPE_S) -> bool:
    """True when ``msg`` may be spoken now (not spoken within the window). Records
    the time on success."""
    msg = (msg or "").strip()
    if not msg:
        return False
    last = _SPOKEN.get(msg)
    if last is not None and now - last < window:
        return False
    _SPOKEN[msg] = now
    return True


# ── camera-check seam (default reuses the vision analyze path) ─────────────────

_FAILURE_PROMPT = (
    "A 3D printer's print just failed. Look at the print bed. Briefly and "
    "factually, say what you see — is there a failed or detached print, a tangle "
    "of stray filament ('spaghetti'), or does the bed look clear? Do not "
    "speculate beyond the image."
)


async def _default_camera_check(hass, camera_entity: str, honorific: str = "") -> Optional[str]:
    """Snapshot the print-bed camera and return a one-line description, or None if
    no camera/vision is available. Reuses the camera analyze path (its own
    classified call sites); never raises into the caller."""
    try:
        from . import camera as camera_mod
        fc = camera_mod._FakeCall(
            {"entity_id": camera_entity, "prompt": _FAILURE_PROMPT, "announce": False})
        res = await camera_mod.async_analyze_camera(
            hass, fc, None, honorific or "", None, [], gate_announce=False)
        if res and res.get("success"):
            return str(res.get("analysis") or "").strip() or None
    except Exception as exc:
        _LOGGER.debug("JARVIS workshop camera check failed (%s): %s", camera_entity, exc)
    return None


def _excluded(hass, entity_id: str) -> bool:
    try:
        from .entity_filter import is_excluded
        return bool(is_excluded(hass, entity_id))
    except Exception:
        return False


def printer_camera(hass, printer_entity_id: str, friendly_name: str = "") -> Optional[str]:
    """Resolve the camera that watches a printer: the owner's explicit
    ``workshop_printer_camera`` (a single camera id, or a map of printer id/token →
    camera), else a camera.* whose name shares a token with the printer. None when
    nothing matches."""
    explicit = _opt(hass, "workshop_printer_camera", None)
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    if isinstance(explicit, dict):
        name_toks = set(_tokens(f"{printer_entity_id} {friendly_name}"))
        for key, cam in explicit.items():
            ktoks = set(_tokens(key))
            if str(key).strip() in (printer_entity_id, friendly_name) or (
                    ktoks and ktoks & name_toks):
                if isinstance(cam, str) and cam.strip():
                    return cam.strip()
    # Auto: a camera whose object-id tokens overlap the printer's (minus the
    # generic vendor/state words, which would match every camera).
    try:
        generic = set(_PRINTER_HINTS) | set(_STATE_HINTS) | set(_PROGRESS_HINTS)
        ptoks = set(_tokens(str(printer_entity_id).split(".", 1)[-1])
                    + _tokens(friendly_name)) - generic
        if not ptoks:
            return None
        for st in hass.states.async_all("camera"):
            eid = st.entity_id
            if _excluded(hass, eid):
                continue
            ctoks = set(_tokens(eid.split(".", 1)[-1])
                        + _tokens(getattr(st, "attributes", {}).get("friendly_name", "")))
            if ptoks & ctoks:
                return eid
    except Exception:
        pass
    return None


# ── observe steps (sync decision core; async only for the camera look) ─────────

async def observe_state(hass, entity_id: str, new_value, old_value=None, *,
                        friendly_name: str = "", now: Optional[float] = None,
                        announce=None, camera_check=None,
                        honorific: str = "") -> dict:
    """Process one printer *state* change. Pushes a finish / failure / pause alert
    on the matching edge (deduped), and on a failure looks at the print-bed camera
    when enabled. Never raises. Seams injectable."""
    try:
        if not workshop_alerts_enabled(hass):
            return {"skip": "disabled"}
        new_phase = classify_state(new_value)
        if new_phase is None:
            return {"skip": "unknown_state"}
        now = time.time() if now is None else now
        prev = _LAST_PHASE.get(entity_id)
        if prev is None:
            prev = classify_state(old_value) if old_value is not None else None
        _LAST_PHASE[entity_id] = new_phase

        if new_phase == prev:
            return {"skip": "no_change", "phase": new_phase}

        name = printer_name(entity_id, friendly_name)
        announce = announce or (lambda text: _noop_announce())

        if new_phase == "failed":
            msg = failure_line(name)
            if not _speak_gate(msg, now):
                return {"skip": "deduped", "phase": new_phase}
            visual = None
            if camera_check_enabled(hass):
                cam = printer_camera(hass, entity_id, friendly_name)
                if cam:
                    chk = camera_check or (
                        lambda c: _default_camera_check(hass, c, honorific))
                    visual = await _maybe_await(chk(cam))
            spoken = f"{msg} {visual}".strip() if visual else msg
            await _speak(announce, spoken)
            return {"alert": "failure", "phase": new_phase, "message": spoken,
                    "visual": visual}

        if new_phase == "done" or (new_phase == "idle" and prev == "printing"
                                   and _recent_progress_high(hass, entity_id, friendly_name)):
            msg = finish_line(name)
            if not _speak_gate(msg, now):
                return {"skip": "deduped", "phase": new_phase}
            await _speak(announce, msg)
            return {"alert": "finish", "phase": new_phase, "message": msg}

        if new_phase == "paused" and prev == "printing":
            msg = pause_line(name)
            if not _speak_gate(msg, now):
                return {"skip": "deduped", "phase": new_phase}
            await _speak(announce, msg)
            return {"alert": "pause", "phase": new_phase, "message": msg}

        return {"skip": "no_alert", "phase": new_phase, "prev": prev}
    except Exception as exc:
        _LOGGER.debug("JARVIS workshop observe_state error (%s): %s", entity_id, exc)
        return {"skip": "error"}


async def observe_progress(hass, entity_id: str, new_value, *, unit: str = "",
                           friendly_name: str = "", now: Optional[float] = None,
                           announce=None) -> dict:
    """Process one printer *progress* reading. Announces a finish once when progress
    reaches 100 % (for stacks that return to 'operational' without a 'finished'
    state), deduped and latched until a new job resets the bar. Never raises."""
    try:
        if not workshop_alerts_enabled(hass):
            return {"skip": "disabled"}
        pct = progress_pct(new_value, unit)
        if pct is None:
            return {"skip": "not_numeric"}
        now = time.time() if now is None else now
        if pct < _RESET_PCT:
            _JOB_DONE.discard(entity_id)       # new print started — re-arm
            return {"skip": "running", "pct": pct}
        if pct < _FINISH_PCT:
            return {"skip": "running", "pct": pct}
        if entity_id in _JOB_DONE:
            return {"skip": "already_announced", "pct": pct}
        _JOB_DONE.add(entity_id)
        name = printer_name(entity_id, friendly_name)
        msg = finish_line(name)
        if not _speak_gate(msg, now):
            return {"skip": "deduped", "pct": pct}
        await _speak(announce or (lambda text: _noop_announce()), msg)
        return {"alert": "finish", "pct": pct, "message": msg}
    except Exception as exc:
        _LOGGER.debug("JARVIS workshop observe_progress error (%s): %s", entity_id, exc)
        return {"skip": "error"}


def _recent_progress_high(hass, state_entity_id: str, friendly_name: str) -> bool:
    """Best-effort: does a progress entity for the same printer read >= the finish
    bar right now? Used to tell a completion (printing → operational at ~100 %) from
    a cancel (printing → operational at a low %)."""
    try:
        name_toks = set(_tokens(str(state_entity_id).split(".", 1)[-1])
                        + _tokens(friendly_name))
        for st in hass.states.async_all("sensor"):
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            if not is_printer_progress_entity(st.entity_id, fn):
                continue
            ptoks = set(_tokens(st.entity_id.split(".", 1)[-1]) + _tokens(fn))
            # same-printer heuristic: share a non-generic token
            generic = set(_PRINTER_HINTS) | set(_STATE_HINTS) | set(_PROGRESS_HINTS)
            if not ((ptoks - generic) & (name_toks - generic)):
                continue
            unit = getattr(st, "attributes", {}).get("unit_of_measurement", "")
            pct = progress_pct(st.state, unit)
            if pct is not None and pct >= _FINISH_PCT:
                return True
    except Exception:
        pass
    return False


async def _maybe_await(res):
    if hasattr(res, "__await__"):
        return await res
    return res


async def _noop_announce():
    return None


async def _speak(announce, text: str) -> None:
    if not text:
        return
    try:
        res = announce(text)
        if hasattr(res, "__await__"):
            await res
    except Exception as exc:
        _LOGGER.debug("JARVIS workshop announce failed: %s", exc)


# ── briefing (the progress surface — a pull, once per briefing) ────────────────

def active_prints(hass) -> list[dict]:
    """Every printer currently printing, with its progress % and job name where
    available. Read-only; never raises."""
    out: list[dict] = []
    try:
        progress = []
        for st in hass.states.async_all("sensor"):
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            if is_printer_progress_entity(st.entity_id, fn) and not _excluded(hass, st.entity_id):
                unit = getattr(st, "attributes", {}).get("unit_of_measurement", "")
                progress.append((st.entity_id, fn, progress_pct(st.state, unit)))
        for st in state_entities(hass):
            phase = classify_state(st.state)
            if phase != "printing":
                continue
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            name = printer_name(st.entity_id, fn)
            pct = _match_progress(st.entity_id, fn, progress)
            out.append({"printer": name, "entity_id": st.entity_id, "pct": pct})
    except Exception:
        pass
    return out


def _match_progress(state_eid: str, friendly_name: str, progress: list) -> Optional[float]:
    generic = set(_PRINTER_HINTS) | set(_STATE_HINTS) | set(_PROGRESS_HINTS)
    stoks = set(_tokens(state_eid.split(".", 1)[-1]) + _tokens(friendly_name)) - generic
    for eid, fn, pct in progress:
        ptoks = set(_tokens(eid.split(".", 1)[-1]) + _tokens(fn)) - generic
        if stoks & ptoks:
            return pct
    return None


def status_report(hass) -> dict:
    """The workshop_status tool payload: every detected printer with its phase and
    progress %. Read-only; never raises."""
    printers: list[dict] = []
    try:
        progress = []
        for st in progress_entities(hass):
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            unit = getattr(st, "attributes", {}).get("unit_of_measurement", "")
            progress.append((st.entity_id, fn, progress_pct(st.state, unit)))
        for st in state_entities(hass):
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            phase = classify_state(st.state)
            printers.append({
                "printer": printer_name(st.entity_id, fn),
                "entity_id": st.entity_id,
                "state": st.state,
                "phase": phase,
                "pct": _match_progress(st.entity_id, fn, progress),
            })
    except Exception:
        pass
    return {"enabled": workshop_alerts_enabled(hass), "printers": printers,
            "count": len(printers)}


def briefing_line(hass) -> Optional[str]:
    """One line for the briefing when a print is running, else None. A pull, so it
    appears once per briefing rather than on every progress tick."""
    if not workshop_alerts_enabled(hass):
        return None
    prints = active_prints(hass)
    if not prints:
        return None
    bits = []
    for p in prints:
        pct = p.get("pct")
        if pct is not None:
            bits.append(f"{p['printer']} is {round(pct)}% through a print")
        else:
            bits.append(f"{p['printer']} is printing")
    return "; ".join(bits) + "."


# ── discovery + watcher ────────────────────────────────────────────────────────

def state_entities(hass) -> list:
    """Printer state entities (state objects): the owner's explicit list plus any
    auto-detected one. De-duplicated, exclusions honoured. Never raises."""
    out = []
    seen: set[str] = set()
    want = set(_as_list(_opt(hass, "workshop_printer_entities", [])))
    try:
        for st in hass.states.async_all("sensor"):
            eid = st.entity_id
            if eid in seen or _excluded(hass, eid):
                continue
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            if eid in want or is_printer_state_entity(eid, fn, st.state):
                out.append(st)
                seen.add(eid)
    except Exception:
        pass
    return out


def progress_entities(hass) -> list:
    out = []
    seen: set[str] = set()
    try:
        for st in hass.states.async_all("sensor"):
            eid = st.entity_id
            if eid in seen or _excluded(hass, eid):
                continue
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            if is_printer_progress_entity(eid, fn):
                out.append(st)
                seen.add(eid)
    except Exception:
        pass
    return out


def watched_entities(hass) -> list:
    """Entity ids the watcher should listen on: explicit printer entities plus
    auto-detected state and progress entities."""
    ids: list[str] = []
    seen: set[str] = set()
    for eid in _as_list(_opt(hass, "workshop_printer_entities", [])):
        if eid not in seen and not _excluded(hass, eid):
            ids.append(eid)
            seen.add(eid)
    for st in state_entities(hass) + progress_entities(hass):
        if st.entity_id not in seen:
            ids.append(st.entity_id)
            seen.add(st.entity_id)
    return sorted(ids)


class WorkshopWatcher:
    """Listens for printer state and progress ``sensor.*`` changes and routes each
    through the observe steps. The handler checks the enable switch per event so
    toggling needs no reload. The tracker and announce getters are injectable so the
    logic is unit-testable without Home Assistant."""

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
                self.hass, text, tts, speakers, context="workshop")
        except Exception as exc:
            _LOGGER.debug("JARVIS workshop announce failed: %s", exc)

    async def async_start(self) -> None:
        entities = watched_entities(self.hass)
        if not entities:
            _LOGGER.info("JARVIS workshop: no 3D-printer entities found.")
            return

        from homeassistant.core import callback

        # @callback: only schedules a coroutine, so it must run on the event loop.
        # A plain def is dispatched to an executor thread, where async_create_task
        # trips HA's thread-safety guard and _handle is never awaited — the
        # workshop alert would silently never fire (HA 2026.x).
        @callback
        def _cb(event):
            self.hass.async_create_task(self._handle(event))

        self._unsub = (self._tracker or self._default_tracker)(entities, _cb)
        _LOGGER.info("JARVIS workshop active on: %s", ", ".join(entities))

    async def _handle(self, event) -> None:
        try:
            new = event.data.get("new_state")
            if new is None:
                return
            old = event.data.get("old_state")
            attrs = getattr(new, "attributes", {}) or {}
            fn = attrs.get("friendly_name", "")
            eid = new.entity_id
            if is_printer_progress_entity(eid, fn):
                await observe_progress(
                    self.hass, eid, new.state,
                    unit=attrs.get("unit_of_measurement", ""),
                    friendly_name=fn, announce=self._announce)
            else:
                await observe_state(
                    self.hass, eid, new.state,
                    getattr(old, "state", None) if old is not None else None,
                    friendly_name=fn, announce=self._announce,
                    honorific=self._honorific_getter() or "")
        except Exception as exc:
            _LOGGER.debug("JARVIS workshop handler error: %s", exc)

    async def async_stop(self) -> None:
        if self._unsub:
            try:
                self._unsub()
            except Exception:
                pass
            self._unsub = None
