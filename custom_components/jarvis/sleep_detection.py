"""
JARVIS — Sleep detection (v5.7.00, area-driven).

Determines whether Sam is asleep or napping. Rules (simple and explainable):

  SLEEPING =
    (occupancy in any bedroom-flagged area) AND (in quiet hours)
    OR
    (manual nap service still active)

User configures bedroom areas via a per-area toggle in the JARVIS options flow.
No ML, no opaque classifier.

Integrates with:
  - bedroom_areas: list of HA area_ids user flagged as bedrooms
  - observer_quiet_start / _end: the nightly quiet hours window
  - jarvis.nap service: manual override
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import Iterable, Optional

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .audio_routing import is_any_bedroom_occupied

_LOGGER = logging.getLogger(__name__)


# Module-level manual nap override
_NAP_UNTIL: Optional[datetime] = None


def set_nap(duration_minutes: int = 30) -> None:
    """Called by jarvis.nap service — sets manual mute for N minutes."""
    global _NAP_UNTIL
    _NAP_UNTIL = dt_util.utcnow() + timedelta(minutes=duration_minutes)
    _LOGGER.info("JARVIS: manual nap for %d min until %s", duration_minutes, _NAP_UNTIL)


def clear_nap() -> None:
    """Explicit wake — cancels manual nap override."""
    global _NAP_UNTIL
    _NAP_UNTIL = None
    _LOGGER.info("JARVIS: manual nap cleared")


# ── User-bound asleep / awake signals (panel: Presence & Sleep) ───────────────
# Let a user explicitly anchor the sleep state to entities of their own choosing
# — a bed/sleep sensor, an "I'm up" input_boolean, a sleep-mode scene helper —
# instead of relying only on the bedroom-occupancy-during-quiet-hours heuristic.
# This is the owner's explicit control asked for in the multi-user + "all options
# in UI" rules, and the fix for "JARVIS thinks I'm asleep while I'm up" (and the
# reverse): bind the entity that proves the state and it wins.
#
# FAIL-SAFE: a bound entity counts only in a DEFINITE on state — unknown /
# unavailable / missing never counts, so a dead sensor can't pin you "asleep"
# (over-suppressing everything) or falsely "awake". Empty lists (the default)
# are a no-op, so nothing changes for users who configure nothing. When BOTH an
# asleep and an awake entity are active at once (a config contradiction), the
# asleep binding wins — a dedicated bed/sleep sensor is stronger evidence than a
# transient "awake" proxy, and it is the safer tie-break for quiet delivery.
_ASLEEP_ON_STATES = ("on", "true", "1", "asleep", "sleeping", "in_bed", "in bed",
                     "deep", "rem", "light_sleep", "light sleep", "detected")
_AWAKE_ON_STATES = ("on", "true", "1", "awake", "up", "active")


def _bound_entities(key: str) -> list[str]:
    """Read a config list of entity_ids (panel saves a JSON list; a legacy comma
    string is tolerated). Never raises."""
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


def _first_entity_on(hass, entity_ids: Iterable[str], on_states: tuple) -> Optional[str]:
    """Return the first bound entity that is in a DEFINITE on state, else None.
    Unknown/unavailable/missing are skipped (never a signal). Never raises."""
    try:
        for eid in entity_ids:
            st = hass.states.get(eid)
            if st is None:
                continue
            raw = str(st.state or "").strip().lower()
            if raw in ("", "unknown", "unavailable", "none"):
                continue
            if raw in on_states:
                return eid
    except Exception:
        return None
    return None


def _in_quiet_hours(quiet_start: str, quiet_end: str) -> bool:
    """Check if current local time is within the configured quiet window.
    Handles windows that cross midnight (e.g. 22:00 → 07:00)."""
    try:
        start = time.fromisoformat(quiet_start)
        end   = time.fromisoformat(quiet_end)
    except (ValueError, TypeError):
        _LOGGER.warning("invalid quiet hours '%s' -> '%s'", quiet_start, quiet_end)
        return False
    now_local = dt_util.now().time()
    if start <= end:
        return start <= now_local < end
    return now_local >= start or now_local < end


def is_sleeping(
    hass: HomeAssistant,
    *,
    bedroom_area_ids: Iterable[str] = (),
    quiet_start: str = "22:00",
    quiet_end: str = "07:00",
) -> tuple[bool, str]:
    """
    Return (sleeping, reason_string).

    Priority:
      1. Manual nap override (highest)
      2. Bedroom occupancy during quiet hours
      3. Otherwise not sleeping
    """
    global _NAP_UNTIL

    # Manual nap check
    if _NAP_UNTIL is not None:
        if dt_util.utcnow() < _NAP_UNTIL:
            minutes_left = (_NAP_UNTIL - dt_util.utcnow()).total_seconds() / 60
            return True, f"manual nap ({minutes_left:.0f}min remaining)"
        _NAP_UNTIL = None

    # User-bound asleep / awake entities (panel: Presence & Sleep). Explicit owner
    # config beats both the wearable auto-discovery and the occupancy heuristic.
    # asleep wins over awake on a simultaneous (contradictory) hit — see the note
    # on _ASLEEP_ON_STATES above. No-op when neither list is configured.
    asleep_hit = _first_entity_on(hass, _bound_entities("sleep_asleep_entities"),
                                  _ASLEEP_ON_STATES)
    if asleep_hit:
        return True, f"bound asleep entity ({asleep_hit})"
    awake_hit = _first_entity_on(hass, _bound_entities("sleep_awake_entities"),
                                 _AWAKE_ON_STATES)
    if awake_hit:
        return False, f"bound awake entity ({awake_hit})"

    # Wearable sleep signal (v6.63.0) — if a biometric sleep entity is present
    # and enabled, it's stronger evidence than bedroom occupancy. Opt-in; returns
    # None when unavailable, so this is a no-op on systems without a wearable.
    try:
        from . import biometrics
        sig = biometrics.sleep_signal(hass)
        if sig is True:
            return True, "wearable reports asleep"
        if sig is False and not (bedroom_area_ids and _in_quiet_hours(quiet_start, quiet_end)):
            # wearable says awake and no strong occupancy signal → trust awake
            return False, "wearable reports awake"
    except Exception:
        pass

    # Bedroom + quiet hours
    if bedroom_area_ids and _in_quiet_hours(quiet_start, quiet_end):
        occupied, area_id = is_any_bedroom_occupied(hass, bedroom_area_ids)
        if occupied:
            return True, f"bedroom ({area_id}) occupied during quiet hours"

    return False, "awake"


def should_suppress(
    hass: HomeAssistant,
    *,
    urgency: str,
    bedroom_area_ids: Iterable[str] = (),
    quiet_start: str = "22:00",
    quiet_end: str = "07:00",
) -> tuple[bool, str]:
    """
    Should this announcement be suppressed due to sleep state?

    Critical NEVER suppresses (safety override).
    High:   audio suppressed, caller may still send push notification.
    Medium/Low: always suppressed when sleeping.
    """
    if urgency == "critical":
        return False, "critical urgency overrides sleep"

    sleeping, reason = is_sleeping(
        hass,
        bedroom_area_ids=bedroom_area_ids,
        quiet_start=quiet_start,
        quiet_end=quiet_end,
    )
    if sleeping:
        return True, reason
    return False, "awake"
