"""
JARVIS hazard watch (MCU-GCR-002, M17 — care & emergency reach; the smoke/CO/
water half of gap 7).

The intrusion path already arms the emergency escalation ladder (see
``escalation.py``). This module does the same for the life-safety hazards the
roadmap names — **smoke, carbon monoxide, gas and water** — by watching their
binary sensors, driving each reading through the durable hazard lifecycle
(``hazard_situation``), and arming the ladder when a hazard is confirmed and
goes unacknowledged.

Why a lifecycle, not just a state read:

* ``hazard_situation`` tracks an episode's acknowledged state across restarts, so
  the ladder can stop the instant the owner acknowledges and never re-arm a
  hazard that is already being handled.
* It reports a **stale or unavailable** sensor rather than treating silence as
  safety — a dead smoke detector is itself worth surfacing, and it never clears
  an open hazard.

Design rules (shared with the ladder): deterministic and offline (no model),
off until the owner enables **Emergency escalation** (this reuses that switch —
no new toggle), and it never clears a hazard just because a sensor dropped
offline. Never raises into callers.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Home Assistant binary_sensor device_class → JARVIS hazard kind
# (hazard_situation.SUPPORTED_HAZARDS = smoke/co/gas/water/freeze). Freeze has its
# own temperature lifecycle elsewhere, so it is not watched here.
SAFETY_DEVICE_CLASSES = {
    "smoke": "smoke",
    "carbon_monoxide": "co",
    "gas": "gas",
    "moisture": "water",
}

_DISPLAY = {
    "smoke": "Smoke",
    "co": "Carbon monoxide",
    "gas": "Gas",
    "water": "Water",
}

# binary_sensor states that mean the hazard is present / absent / unreadable.
_ACTIVE_STATES = {"on", "detected", "wet", "unsafe"}
_CLEAR_STATES = {"off", "clear", "dry", "safe", "normal"}
_DEAD_STATES = {"unavailable", "unknown", "none", ""}


# ── config ─────────────────────────────────────────────────────────────────────

def enabled(hass) -> bool:
    """Reuses the Emergency-escalation switch — one control covers intrusion and
    hazard escalation. Off by default."""
    try:
        from . import escalation
        return escalation.escalation_enabled(hass)
    except Exception:
        return False


# ── pure helpers (unit-testable without HA) ──────────────────────────────────────

def hazard_kind_for(device_class) -> Optional[str]:
    return SAFETY_DEVICE_CLASSES.get(str(device_class or "").strip().lower())


def classify_state(state_str) -> Optional[str]:
    """'active' | 'clear' | 'unavailable' | None (ignore)."""
    s = str(state_str or "").strip().lower()
    if s in _ACTIVE_STATES:
        return "active"
    if s in _CLEAR_STATES:
        return "clear"
    if s in _DEAD_STATES:
        return "unavailable"
    return None


def hazard_message(hk: str, where: str) -> str:
    label = _DISPLAY.get(hk, hk.title())
    where = str(where or "").strip()
    if hk == "water":
        base = f"Water leak detected by {where}." if where else "A water leak was detected."
    else:
        base = f"{label} detected by {where}." if where else f"{label} was detected."
    return base


# ── default seams (wrap the real subsystems; injectable for tests) ───────────────

def _default_report(hass, *, hk, sensor_id, active, critical=False, unavailable=False) -> dict:
    try:
        from . import hazard_situation
        mgr = hazard_situation._get_lifecycle_manager(hass)
        if mgr is None:
            return {}
        return mgr.report_reading(hk, sensor_id, active=active, critical=critical,
                                  unavailable=unavailable)
    except Exception as exc:
        _LOGGER.debug("JARVIS hazard report failed (%s/%s): %s", hk, sensor_id, exc)
        return {}


def _default_arm(hass, *, alert_key, kind, message) -> dict:
    try:
        from . import escalation
        return escalation.arm(hass, alert_key=alert_key, kind=kind, message=message)
    except Exception as exc:
        _LOGGER.debug("JARVIS hazard arm failed (%s): %s", alert_key, exc)
        return {"armed": False}


def _default_disarm(hass, *, alert_key, reason) -> dict:
    try:
        from . import escalation
        return escalation.disarm(hass, alert_key, reason=reason)
    except Exception:
        return {"disarmed": False}


# ── the observe step (sync; run via async_add_executor_job from the watcher) ─────

def observe(hass, entity_id: str, state_str, device_class, friendly_name: str = "",
            *, report=None, arm=None, disarm=None) -> dict:
    """Process one safety-sensor reading. Drives the hazard lifecycle and arms /
    disarms the ladder. Never raises. Seams are injectable for tests."""
    try:
        if not enabled(hass):
            return {"skip": "disabled"}
        hk = hazard_kind_for(device_class)
        if hk is None:
            return {"skip": "not_safety"}
        cls = classify_state(state_str)
        if cls is None:
            return {"skip": "ignored_state"}

        report = report or (lambda **kw: _default_report(hass, **kw))
        arm = arm or (lambda **kw: _default_arm(hass, **kw))
        disarm = disarm or (lambda **kw: _default_disarm(hass, **kw))

        from . import escalation
        key = escalation.hazard_alert_key(hk, entity_id)

        if cls == "active":
            res = report(hk=hk, sensor_id=entity_id, active=True, critical=True,
                         unavailable=False) or {}
            # Arm only on a freshly emitted alert the owner hasn't acknowledged.
            if res.get("alert_emitted") and not res.get("acknowledged"):
                a = arm(alert_key=key, kind="hazard",
                        message=hazard_message(hk, friendly_name or entity_id))
                return {"hazard": hk, "sensor": entity_id, "armed": bool(a.get("armed")),
                        "arm_reason": a.get("reason")}
            return {"hazard": hk, "sensor": entity_id, "armed": False,
                    "reason": "deduplicated_or_acknowledged"}

        if cls == "clear":
            report(hk=hk, sensor_id=entity_id, active=False, critical=False,
                   unavailable=False)
            disarm(alert_key=key, reason="cleared")
            return {"hazard": hk, "sensor": entity_id, "cleared": True}

        # unavailable / unknown: report the dead sensor, never clear, never escalate.
        report(hk=hk, sensor_id=entity_id, active=False, critical=False,
               unavailable=True)
        return {"hazard": hk, "sensor": entity_id, "degraded": True}
    except Exception as exc:
        _LOGGER.debug("JARVIS hazard observe error (%s): %s", entity_id, exc)
        return {"skip": "error"}


# ── watcher ──────────────────────────────────────────────────────────────────────

def discover_sensors(hass) -> list:
    """Every binary_sensor with a life-safety device_class. Never raises."""
    out = []
    try:
        for st in hass.states.async_all("binary_sensor"):
            dc = (getattr(st, "attributes", {}) or {}).get("device_class")
            if hazard_kind_for(dc):
                out.append(st.entity_id)
    except Exception:
        pass
    return sorted(out)


class HazardWatcher:
    """Listens for life-safety sensor changes and feeds each through ``observe``.
    Registered on the sensors present at setup; the handler checks the
    Emergency-escalation switch each event, so toggling it needs no reload. The
    tracker is injectable so the logic is unit-testable without Home Assistant."""

    def __init__(self, hass, tracker=None):
        self.hass = hass
        self._tracker = tracker
        self._unsub = None

    def _default_tracker(self, sensors, cb):
        from homeassistant.helpers.event import async_track_state_change_event
        return async_track_state_change_event(self.hass, sensors, cb)

    async def async_start(self) -> None:
        sensors = discover_sensors(self.hass)
        if not sensors:
            _LOGGER.info("JARVIS hazard watch: no smoke/CO/gas/water sensors found.")
            return

        from homeassistant.core import callback

        # @callback: a state-change listener that calls a loop-only API
        # (hass.async_add_executor_job) must run on the event loop. A plain def is
        # dispatched to an executor thread, violating HA's "call on the loop"
        # contract — flagged prominently because this is a life-safety watcher
        # (smoke/CO/gas/water). The body is non-blocking, so loop execution is
        # correct (HA 2026.x).
        @callback
        def _cb(event):
            try:
                new = event.data.get("new_state")
                if new is None:
                    return
                attrs = getattr(new, "attributes", {}) or {}
                self.hass.async_add_executor_job(
                    observe, self.hass, new.entity_id, new.state,
                    attrs.get("device_class"), attrs.get("friendly_name", ""))
            except Exception as exc:
                _LOGGER.debug("JARVIS hazard watch cb: %s", exc)

        self._unsub = (self._tracker or self._default_tracker)(sensors, _cb)
        _LOGGER.info("JARVIS hazard watch active on: %s", ", ".join(sensors))

        # Level-triggered startup sweep. The listener above is edge-only: a sensor
        # that is ALREADY active at setup — including after a restart or a JARVIS
        # update (every release resets the soak) while a hazard is live — never
        # fires a state-change edge, so observe() would never see it and the ladder
        # would never arm for a hazard present the whole time. Feed each sensor's
        # CURRENT state through observe once. The durable lifecycle dedups an
        # episode that was already open (and, if acknowledged, won't re-emit), so
        # this never re-alerts a hazard the owner is already handling, and observe
        # itself is a no-op when Emergency escalation is off.
        for entity_id in sensors:
            st = self.hass.states.get(entity_id)
            if st is None:
                continue
            attrs = getattr(st, "attributes", {}) or {}
            self.hass.async_add_executor_job(
                observe, self.hass, entity_id, st.state,
                attrs.get("device_class"), attrs.get("friendly_name", ""))

    async def async_stop(self) -> None:
        if self._unsub:
            try:
                self._unsub()
            except Exception:
                pass
            self._unsub = None
