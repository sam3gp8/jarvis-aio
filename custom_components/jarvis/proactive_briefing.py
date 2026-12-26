"""
JARVIS — Proactive Briefing System (v5.8.01).

Triggers briefings automatically when JARVIS determines they're warranted.
Collects camera detection snapshots for inclusion in briefings.
Pushes briefings to phone when user is away.

Triggers:
  - Arrival home (person.* → home): welcome briefing
  - Significant security events accumulated (3+ in 30 min)
  - Time-based (morning briefing, evening summary)
  - Unusual activity detected by cameras

Camera snapshots are stored in a ring buffer — the last N detection
snapshots with their analysis text. Briefings include a summary of
recent detections without re-analyzing images.
"""
from __future__ import annotations

import json
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from homeassistant.core import HomeAssistant, Event, callback
from homeassistant.util import dt as dt_util

from .kernel.world_model import WorldModel

_LOGGER = logging.getLogger(__name__)


# ── Camera snapshot ring buffer ─────────────────────────────────────────────

@dataclass
class CameraSnapshot:
    """A detection snapshot stored for briefing inclusion."""
    timestamp: float
    camera_name: str
    camera_entity: str
    analysis: str          # The LLM analysis text
    detection_type: str    # "person", "vehicle", "motion", "doorbell"
    urgency: str = "low"   # low, medium, high


# Ring buffer — last 50 snapshots
_SNAPSHOTS: deque[CameraSnapshot] = deque(maxlen=50)


def record_snapshot(
    camera_name: str,
    camera_entity: str,
    analysis: str,
    detection_type: str = "motion",
    urgency: str = "low",
) -> None:
    """Called by camera.py after analyzing a snapshot."""
    _SNAPSHOTS.append(CameraSnapshot(
        timestamp=time.time(),
        camera_name=camera_name,
        camera_entity=camera_entity,
        analysis=analysis,
        detection_type=detection_type,
        urgency=urgency,
    ))
    _LOGGER.debug(
        "Proactive: recorded snapshot from %s (%s, %s)",
        camera_name, detection_type, urgency,
    )


def get_recent_snapshots(hours: float = 12) -> list[CameraSnapshot]:
    """Get snapshots from the last N hours."""
    cutoff = time.time() - (hours * 3600)
    return [s for s in _SNAPSHOTS if s.timestamp > cutoff]


def get_snapshot_summary(hours: float = 12) -> str:
    """Build a text summary of recent camera detections for briefing inclusion."""
    recent = get_recent_snapshots(hours)
    if not recent:
        return ""

    # Group by camera
    by_camera: dict[str, list[CameraSnapshot]] = {}
    for s in recent:
        by_camera.setdefault(s.camera_name, []).append(s)

    lines = []
    for cam, snaps in by_camera.items():
        types = {}
        for s in snaps:
            types[s.detection_type] = types.get(s.detection_type, 0) + 1
        type_str = ", ".join(f"{count} {dtype}" for dtype, count in types.items())
        latest = snaps[-1]
        lines.append(
            f"  {cam}: {len(snaps)} detection(s) ({type_str}). "
            f"Latest: {latest.analysis[:120]}"
        )

    return "Camera detections:\n" + "\n".join(lines)


# ── Event accumulator for proactive triggers ────────────────────────────────

@dataclass
class _ProactiveState:
    hass: Optional[HomeAssistant] = None
    config: dict = field(default_factory=dict)
    unsub_presence: Optional[object] = None
    unsub_timer: Optional[object] = None
    security_events: list = field(default_factory=list)  # timestamps
    last_briefing_time: float = 0.0
    last_arrival_briefing: float = 0.0
    running: bool = False

_STATE = _ProactiveState()

# Minimum time between proactive briefings (minutes)
BRIEFING_COOLDOWN = 30
ARRIVAL_COOLDOWN = 60  # Don't re-brief on every presence toggle
SECURITY_THRESHOLD = 3  # events in 30 min to trigger security briefing


# ── Arrival detection ───────────────────────────────────────────────────────

def _anyone_home(hass) -> bool:
    """True if any registered person or tracked device is home.

    MCU Phase C (C3): presence context read through the WorldModel facade, which
    reads the same async_all(domain) source and preserves each entity's state
    verbatim — behaviour-identical. Already best-effort (swallows failures)."""
    try:
        wm = WorldModel(hass)
        for dom in ("person", "device_tracker"):
            for d in wm.devices(domain=dom):
                if d["state"] == "home":
                    return True
    except Exception:
        pass
    return False


def _arrival_greeting_allowed(hass, config, old_state, new_state) -> bool:
    """Gate the welcome-home greeting (issue #400): honour an off-switch, a
    minimum time-away so a brief Wi-Fi dropout isn't treated as an 'arrival',
    and quiet hours (no spoken greeting overnight — the previous gate only fired
    when sleep *detection* saw someone in a bedroom, so homes without a bedroom
    sensor got greeted at 05:52). Never blocks on an error."""
    try:
        if not config.get("arrival_greeting_enabled", True):
            return False
        try:
            min_away = float(config.get("arrival_min_away_minutes", 10) or 0)
        except (TypeError, ValueError):
            min_away = 10.0
        if min_away > 0 and old_state is not None:
            try:
                away_s = (new_state.last_changed - old_state.last_changed).total_seconds()
                if 0 <= away_s < min_away * 60:
                    return False
            except Exception:
                pass
        from . import sleep_detection
        if sleep_detection._in_quiet_hours(
                config.get("observer_quiet_start", "22:00"),
                config.get("observer_quiet_end", "07:00")):
            return False
    except Exception:
        return True
    return True


@callback
def _on_state_changed(event: Event) -> None:
    """Watch for person arrivals and security event accumulation."""
    if not _STATE.running:
        return

    entity_id = event.data.get("entity_id", "")
    new_state = event.data.get("new_state")
    old_state = event.data.get("old_state")
    if not new_state:
        return

    # ── Person arrived home ─────────────────────────────────────────
    if entity_id.startswith("person."):
        old_val = old_state.state if old_state else "unknown"
        new_val = new_state.state
        if old_val != "home" and new_val == "home":
            if not _arrival_greeting_allowed(
                    _STATE.hass, _STATE.config, old_state, new_state):
                return
            now = time.time()
            if (now - _STATE.last_arrival_briefing) > ARRIVAL_COOLDOWN * 60:
                _STATE.last_arrival_briefing = now
                person_name = new_state.attributes.get(
                    "friendly_name", entity_id.split(".")[-1].title()
                )
                _LOGGER.info("Proactive: %s arrived home — triggering welcome briefing", person_name)
                _STATE.hass.async_create_task(
                    _trigger_briefing("arrival", person_name=person_name)
                )
            return

    # ── Security event accumulation ─────────────────────────────────
    # Watch for doors opening, locks unlocking, motion at unusual times
    domain = entity_id.split(".")[0]
    is_security = False

    if domain == "binary_sensor":
        dc = new_state.attributes.get("device_class", "")
        if dc in ("door", "window", "garage_door") and new_state.state == "on":
            is_security = True
    elif domain == "lock" and new_state.state == "unlocked":
        is_security = True

    if is_security:
        # Open windows / unlocked doors are NORMAL when a registered user is
        # home — only treat them as security-relevant when the house is empty.
        if _anyone_home(_STATE.hass):
            return
        now = time.time()
        _STATE.security_events.append(now)
        # Clean old events (> 30 min)
        _STATE.security_events = [t for t in _STATE.security_events if now - t < 1800]

        if (len(_STATE.security_events) >= SECURITY_THRESHOLD
                and (now - _STATE.last_briefing_time) > BRIEFING_COOLDOWN * 60):
            _LOGGER.info(
                "Proactive: %d security events in 30min (house empty) — triggering security briefing",
                len(_STATE.security_events),
            )
            _STATE.hass.async_create_task(_trigger_briefing("security"))
            _STATE.security_events.clear()


# ── Briefing trigger ────────────────────────────────────────────────────────

async def _trigger_briefing(
    reason: str,
    person_name: str = "",
) -> None:
    """Fire a proactive briefing through the existing briefing system."""
    hass = _STATE.hass
    config = _STATE.config
    now = time.time()

    if (now - _STATE.last_briefing_time) < BRIEFING_COOLDOWN * 60:
        _LOGGER.debug("Proactive: briefing cooldown active, skipping")
        return

    _STATE.last_briefing_time = now
    # #597: per-person, presence-aware form of address (global fallback unchanged).
    from . import honorific as _honor
    honorific = _honor.resolve(hass, base=config.get("honorific", "sir"))

    # Gather camera snapshot summary
    snap_summary = get_snapshot_summary(hours=4)

    # Check if anyone is home (C3: via the WorldModel facade — same source).
    anyone_home = any(
        d["state"] == "home" for d in WorldModel(hass).devices(domain="person")
    )

    # Build extra context based on reason
    extra_context = ""
    if reason == "arrival":
        extra_context = f"{person_name} just arrived home. This is a welcome briefing."
    elif reason == "security":
        extra_context = (
            "Multiple security events detected in a short period. "
            "Summarize what happened and any concerns."
        )
    elif reason == "scheduled":
        extra_context = "This is a scheduled briefing."

    if snap_summary:
        extra_context += f"\n\n{snap_summary}"

    # Try to use the existing briefing service
    try:
        from .briefing import _gather_weather, _gather_open_things, _gather_overnight_events
        from .briefing import _gather_calendar, _gather_energy_anomalies, _greeting_instruction
        from .directive_helper import build_system_prompt
        from .tts_helper import resolve_tts_for_context, async_announce
        from .audio_routing import observer_speak_target
        from . import sleep_detection

        # Gather context
        context_lines = [f"It is {datetime.now().strftime('%A %B %-d, %-I:%M %p')}."]
        weather = await _gather_weather(hass)
        if weather:
            context_lines.append(f"Weather: {weather}.")
        open_things = _gather_open_things(hass)
        if open_things:
            context_lines.append(f"Open/unlocked: {', '.join(open_things)}.")
        events = await hass.async_add_executor_job(_gather_overnight_events, hass, 4)
        if events:
            context_lines.append(f"Recent events: {'; '.join(events[:5])}.")
        if extra_context:
            context_lines.append(extra_context)

        context = "\n".join(context_lines)

        task = (
            f"You are delivering a proactive briefing ({reason}) to {honorific}. "
            f"{_greeting_instruction(hass, honorific)}"
            f"Cover only the important items. Under 100 words. Be direct. "
            # #868 grounding parity with briefing.async_briefing: anticipation
            # must never become invented fact.
            f"State only facts present in the context above. Never invent people, "
            f"names, messages, appointments, reservations, deliveries, playlists, "
            f"rooms, devices, or entity states that the context does not show. "
            f"This briefing performs no actions, so never claim you adjusted, "
            f"routed, locked, secured, or otherwise changed anything. Only call the "
            f"perimeter secure when the context shows no open doors, covers, or "
            f"unlocked locks. If a detail is not in the context, omit it."
        )
        system = build_system_prompt(hass, honorific, task)

        # Generate briefing via LLM
        from .llm_provider import create_provider, create_tier_provider
        try:
            provider = await hass.async_add_executor_job(
                create_tier_provider, config, "reasoning",
            )
        except Exception:
            from . import ha_secrets as _hs
            from .const import resolve_provider_base_url
            _provider_name = config.get("llm_provider", "groq")
            provider = await hass.async_add_executor_job(
                create_provider,
                _provider_name,
                await _hs.async_get_provider_key(hass, _provider_name),
                config.get("model", "openai/gpt-oss-120b"),
                resolve_provider_base_url(config, _provider_name),
            )

        result = await hass.async_add_executor_job(
            provider.chat,
            [
                {"role": "system", "content": system},
                {"role": "user", "content": context},
            ],
            # Reasoning-tier models (e.g. gpt-oss) spend hidden tokens before the
            # visible answer; 300 was too tight and truncated welcome briefings to
            # just the greeting (issue #79). Give room to think *and* answer.
            None, 1000, 0.6,
        )
        briefing_text = result.get("text", "").strip()
        if not briefing_text:
            return

        # #868: the proactive path previously skipped the deterministic safety
        # guards that briefing.async_briefing applies, so a hallucinated false
        # "all secure" or an invented action claim ("I've secured the awning")
        # could be spoken/pushed verbatim. Run the same scrubs here, and on an
        # all-unsafe output fall back to a fact-only briefing rather than speaking
        # the hallucination. Defensive: a guard import/apply must never itself
        # drop a briefing, but if it fails the failure is logged (not silent).
        try:
            from .briefing import (
                _scrub_false_security_claims,
                _scrub_unconfirmed_action_claims,
                _plain_briefing,
                _time_greeting,
            )
            briefing_text = _scrub_false_security_claims(briefing_text, bool(open_things))
            briefing_text = _scrub_unconfirmed_action_claims(briefing_text)
            if not briefing_text:
                _LOGGER.warning(
                    "JARVIS proactive briefing (%s): empty/unsafe after scrub — "
                    "using fact-only fallback", reason)
                briefing_text = _plain_briefing(_time_greeting(), honorific, context_lines)
        except Exception as exc:   # pragma: no cover - defensive
            _LOGGER.warning("JARVIS proactive briefing: safety scrub skipped (%s)", exc)

        _LOGGER.info("Proactive briefing (%s): %s", reason, briefing_text[:100])

        # Persist so the full briefing is retrievable in the UI (#232) — phone
        # notifications truncate long ones. Tagged device_id="briefing" with a
        # "[Briefing] " prefix, mirroring briefing.async_briefing.
        try:
            from .database import save_message
            await hass.async_add_executor_job(
                save_message, "assistant", f"[Briefing] {briefing_text}", "briefing")
        except Exception as exc:
            _LOGGER.debug("briefing persist failed: %s", exc)

        # Route: speak at home, push notification when away
        if anyone_home:
            # Check sleep
            bedroom_areas = config.get("bedroom_areas", []) or []
            sleeping, _ = sleep_detection.is_sleeping(
                hass,
                bedroom_area_ids=bedroom_areas,
                quiet_start=config.get("observer_quiet_start", "22:00"),
                quiet_end=config.get("observer_quiet_end", "07:00"),
            )

            if sleeping:
                # Push to phone instead of speaking
                await _push_to_phone(hass, config, briefing_text, reason)
            else:
                # Speak via announcement speakers
                tts_entity = resolve_tts_for_context(
                    hass, "briefing",
                    config.get("tts_engine", "auto"),
                    config.get("tts_premium_engine") or None,
                    config.get("tts_premium_contexts") or [],
                )
                broadcast_group = config.get("broadcast_group") or None
                targets, mode = observer_speak_target(
                    hass, urgency="medium", broadcast_group=broadcast_group,
                )
                if tts_entity and targets:
                    await async_announce(
                        hass, briefing_text, tts_entity, targets,
                        context="briefing",
                    )
                # Also push to phone for record
                await _push_to_phone(hass, config, briefing_text, reason)
        else:
            # Everyone away — push only
            await _push_to_phone(hass, config, briefing_text, reason)

    except Exception as exc:
        _LOGGER.warning("Proactive briefing failed: %s", exc)


async def _push_to_phone(
    hass: HomeAssistant,
    config: dict,
    message: str,
    reason: str,
) -> None:
    """Push briefing to phone via configured notify service."""
    notify_svc = config.get("notify_service", "")
    if not notify_svc:
        _LOGGER.debug("Proactive: no notify_service configured, skipping push")
        return

    try:
        svc_domain, svc_name = notify_svc.split(".", 1)
        title = {
            "arrival": "JARVIS — Welcome Home",
            "security": "JARVIS — Security Alert",
            "scheduled": "JARVIS — Briefing",
            "camera": "JARVIS — Camera Alert",
        }.get(reason, "JARVIS — Briefing")

        payload = {"message": message, "title": title}
        try:
            from . import driving_mode
            reason_cat = {
                "arrival": driving_mode.CAT_BRIEFING,
                "scheduled": driving_mode.CAT_BRIEFING,
                "security": driving_mode.CAT_SECURITY,
                "camera": driving_mode.CAT_SECURITY,
            }.get(reason, driving_mode.CAT_BRIEFING)
            merged = driving_mode.augment_data_for_category(hass, config, reason_cat)
            if merged:
                payload["data"] = merged
        except Exception:
            pass

        await hass.services.async_call(
            svc_domain, svc_name, payload, blocking=False,
        )
        _LOGGER.info("Proactive: pushed to phone via %s", notify_svc)
    except Exception as exc:
        _LOGGER.warning("Proactive: phone push failed: %s", exc)


# ── Start / Stop ────────────────────────────────────────────────────────────

async def start(hass: HomeAssistant, config: dict) -> None:
    """Start proactive briefing system."""
    if _STATE.running:
        await stop()

    _STATE.hass = hass
    _STATE.config = config
    _STATE.running = True
    _STATE.unsub_presence = hass.bus.async_listen("state_changed", _on_state_changed)
    _LOGGER.info("JARVIS Proactive Briefing system started")


async def stop() -> None:
    """Stop proactive briefing system."""
    if _STATE.unsub_presence:
        try:
            _STATE.unsub_presence()
        except Exception:
            pass
    _STATE.running = False
    _LOGGER.info("JARVIS Proactive Briefing system stopped")
