"""
JARVIS call announcer (MCU-GCR-002, M16 — communications beyond the room; part
of gap 5).

When a companion-app phone-state sensor goes to "ringing", JARVIS announces
"<caller> is calling" on the household's announcement speakers — but stays silent
in sleep / quiet hours unless the owner has flagged that caller urgent. It reads
a phone-state sensor; it never places or answers a call (that's the SIP slice).

Portable: no hardcoded entity ids. It watches the sensors the owner lists, or
auto-detects ``sensor.*_phone_state`` (the Home Assistant Android companion app's
call-state sensor). Caller id, where a setup exposes it, comes from a configurable
attribute; otherwise the announcement is generic. Off by default — it's a
proactive interruption surface — with a panel switch. Never raises into callers.
"""
from __future__ import annotations

import logging
from typing import Optional

_LOGGER = logging.getLogger(__name__)

RINGING = "ringing"
_CALLER_ATTR_FALLBACKS = ("caller", "caller_id", "caller_name", "last_caller",
                          "number", "phone_number")


# ── config ───────────────────────────────────────────────────────────────────

def _opt(hass, key: str, default=None):
    """Panel-live runtime_config first, then config.json. Never raises."""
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


def _as_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _as_list(v) -> list[str]:
    if v is None or v == "":
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [s.strip() for s in str(v).split(",") if s.strip()]


def enabled(hass) -> bool:
    """Off by default — announcing calls is a proactive interruption surface."""
    return _as_bool(_opt(hass, "call_announcer_enabled", False))


def urgent_callers(hass) -> list[str]:
    return _as_list(_opt(hass, "call_announce_urgent", []))


def configured_sensors(hass) -> list[str]:
    return _as_list(_opt(hass, "call_announce_sensors", []))


def _caller_attribute(hass) -> Optional[str]:
    v = _opt(hass, "call_announce_caller_attribute", None)
    return str(v).strip() if v else None


# ── classification ────────────────────────────────────────────────────────────

def _norm(s) -> str:
    return str(s or "").strip().lower()


def is_urgent_caller(hass, caller: Optional[str]) -> bool:
    """True if the caller matches one of the owner's urgent entries (substring,
    either direction, case-insensitive). An empty caller is never urgent."""
    c = _norm(caller)
    if not c:
        return False
    for u in urgent_callers(hass):
        un = _norm(u)
        if un and (un in c or c in un):
            return True
    return False


def caller_name(state, attr: Optional[str] = None) -> str:
    """Best-effort caller id from the phone-state sensor's attributes, or ''."""
    attrs = getattr(state, "attributes", {}) or {}
    if attr and attrs.get(attr):
        return str(attrs[attr]).strip()
    for k in _CALLER_ATTR_FALLBACKS:
        if attrs.get(k):
            return str(attrs[k]).strip()
    return ""


def announce_text(caller: Optional[str]) -> str:
    c = (caller or "").strip()
    return f"{c} is calling." if c else "There's an incoming call."


def is_ringing(state_value) -> bool:
    return _norm(state_value) == RINGING


def decide(*, enabled: bool, sleeping: bool, urgent: bool) -> tuple[bool, str]:
    """The core rule (acceptance test): announce unless we're asleep / in quiet
    hours and the caller isn't flagged urgent."""
    if not enabled:
        return False, "call announcer off"
    if sleeping and not urgent:
        return False, "quiet/sleep hours; caller not flagged urgent"
    return True, "urgent caller" if urgent else "announce"


# ── sleep resolution ─────────────────────────────────────────────────────────

def _resolve_sleeping(hass) -> bool:
    try:
        from . import sleep_detection as sd
        bedroom = _as_list(_opt(hass, "bedroom_areas", []))
        sleeping, _ = sd.is_sleeping(
            hass,
            bedroom_area_ids=bedroom,
            quiet_start=str(_opt(hass, "observer_quiet_start", "22:00")),
            quiet_end=str(_opt(hass, "observer_quiet_end", "07:00")),
        )
        return bool(sleeping)
    except Exception:
        return False


# ── announce ─────────────────────────────────────────────────────────────────

async def handle_ringing(hass, *, caller: Optional[str], honorific: str,
                         tts_entity, speakers, sleeping: Optional[bool] = None,
                         announce=None) -> dict:
    """Decide and (if allowed) announce an incoming call. ``sleeping`` and
    ``announce`` are injectable for tests. Never raises."""
    try:
        if not enabled(hass):
            return {"announced": False, "reason": "off"}
        urgent = is_urgent_caller(hass, caller)
        if sleeping is None:
            sleeping = _resolve_sleeping(hass)
        ok, reason = decide(enabled=True, sleeping=sleeping, urgent=urgent)
        if not ok:
            return {"announced": False, "reason": reason, "urgent": urgent}

        text = announce_text(caller)
        # Respect mutes / rate-limit / dedup; urgent callers bypass (critical).
        try:
            from . import output_gate
            allowed, gate_reason = output_gate.can_announce(
                entity_id="call_announcer", category="call",
                urgency=("critical" if urgent else "high"),
                message=text, hass=hass,
            )
        except Exception:
            allowed, gate_reason = True, "gate unavailable"
        if not allowed:
            return {"announced": False, "reason": gate_reason, "urgent": urgent}

        if announce is None:
            from .tts_helper import async_announce as announce
        # async_announce returns a delivery bool: False when there is no working
        # speaker/TTS engine or every target failed, so nothing was played. Don't
        # report a silent non-delivery as a success (cf. #595 in notify_queue;
        # relay.py checks `if not delivered`).
        spoke = bool(await announce(hass, text, tts_entity, speakers))
        try:
            from . import output_gate
            output_gate.record_announcement(
                entity_id="call_announcer", category="call",
                urgency=("critical" if urgent else "high"), message=text,
                was_spoken=spoke)
        except Exception:
            pass
        if not spoke:
            return {"announced": False, "caller": (caller or ""), "urgent": urgent,
                    "reason": "not_delivered"}
        return {"announced": True, "caller": (caller or ""), "urgent": urgent,
                "reason": reason}
    except Exception as exc:
        _LOGGER.debug("JARVIS call announcer: %s", exc)
        return {"announced": False, "reason": f"error: {exc}"}


# ── listener wiring ──────────────────────────────────────────────────────────

def _discover_sensors(hass) -> list[str]:
    """Phone-state sensors: the owner's list, else sensor.*_phone_state."""
    ids = configured_sensors(hass)
    if ids:
        return ids
    found = []
    try:
        for st in hass.states.async_all("sensor"):
            if st.entity_id.endswith("_phone_state") or \
               st.attributes.get("device_class") == "phone_state":
                found.append(st.entity_id)
    except Exception:
        pass
    return found


def async_setup_listener(hass, *, honorific_getter, tts_getter, speakers_getter):
    """Register a ringing-edge listener on the phone-state sensors. Returns an
    unsub (or a no-op) so the caller can tear it down. Dormant when disabled or
    when there's no phone-state sensor to watch."""
    if not enabled(hass):
        return lambda: None
    sensors = _discover_sensors(hass)
    if not sensors:
        _LOGGER.info("JARVIS call announcer on, but no phone-state sensor found "
                     "(set call_announce_sensors).")
        return lambda: None

    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_state_change_event

    async def _fire(new_state):
        caller = caller_name(new_state, _caller_attribute(hass))
        await handle_ringing(
            hass, caller=caller, honorific=honorific_getter(),
            tts_entity=tts_getter(), speakers=speakers_getter())

    # @callback: a state-change listener that only schedules a coroutine
    # (hass.async_create_task) must run on the event loop. A plain def is
    # dispatched to an executor thread, where async_create_task trips HA's
    # thread-safety guard and the announcement never fires (HA 2026.x).
    @callback
    def _cb(event):
        try:
            new = event.data.get("new_state")
            old = event.data.get("old_state")
            if new is None:
                return
            # Edge: only fire when the state transitions INTO ringing.
            if is_ringing(new.state) and not is_ringing(getattr(old, "state", None)):
                hass.async_create_task(_fire(new))
        except Exception as exc:
            _LOGGER.debug("JARVIS call announcer cb: %s", exc)

    _LOGGER.info("JARVIS call announcer watching: %s", ", ".join(sensors))
    return async_track_state_change_event(hass, sensors, _cb)
