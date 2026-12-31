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
import re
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
    tracker_last_away: dict = field(default_factory=dict)  # entity -> (seconds, epoch)
    non_resident_names: tuple = ()
    non_resident_checked_at: float = 0.0
    last_briefing_time: float = 0.0
    last_arrival_briefing: float = 0.0
    running: bool = False

_STATE = _ProactiveState()

# Minimum time between proactive briefings (minutes)
BRIEFING_COOLDOWN = 30
ARRIVAL_COOLDOWN = 60  # Don't re-brief on every presence toggle
SECURITY_THRESHOLD = 3  # events in 30 min to trigger security briefing
# #885: a source device_tracker's away duration is only meaningful for the person
# arrival that immediately follows it; the knowledge-derived non-resident cache
# expires so Memory-panel edits take effect without a restart.
_SOURCE_AWAY_FRESH_SECONDS = 10.0
_SOURCE_AWAY_RETENTION_SECONDS = 3600.0
_NON_RESIDENT_CACHE_SECONDS = 300.0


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
        # #885: arrival_greeting_enabled is shared by two features with different
        # historical defaults — this proactive full-briefing path (ON when unset)
        # and the dedicated short-welcome subsystem in arrival_greeting.py (OFF
        # when unset). Flipping this default to False would silently stop arrival
        # briefings in homes that rely on it today, and the key's absence cannot
        # distinguish a fresh install from an existing one, so today's default is
        # preserved here (zero regression). The non-resident filter below is what
        # fixes the reported bug (greeting a non-person admin account).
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
        # #885: a person.* entity can stay not_home long after its source
        # device_tracker merely lost GPS lock and re-acquired it seconds later
        # (e.g. a 100 m-accuracy wobble while sitting at home). The person-level
        # away check above is defeated by that stale not_home span, so also honour
        # the source tracker's OWN continuous away duration — but only from the
        # home transition that immediately preceded this one (never a stale
        # reading from hours ago).
        if min_away > 0:
            attrs = getattr(new_state, "attributes", None) or {}
            source = attrs.get("source")
            rec = _STATE.tracker_last_away.get(source) if isinstance(source, str) else None
            if rec is not None:
                try:
                    src_away_s, changed_ts = rec
                    age_s = abs(new_state.last_changed.timestamp() - changed_ts)
                    if (age_s <= _SOURCE_AWAY_FRESH_SECONDS
                            and 0 <= src_away_s < min_away * 60):
                        _LOGGER.debug(
                            "Proactive: %s arrived but source %s was away only %.1fs "
                            "— skipping welcome briefing",
                            getattr(new_state, "entity_id", "?"), source, src_away_s)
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


def _non_resident_names_from_facts(facts) -> tuple:
    """Names a household has declared system/non-household accounts in curated
    knowledge (#885). Matches whole words in the fact so a short resident name
    cannot be excluded by an incidental substring in some unrelated fact."""
    out: set = set()
    for f in facts or ():
        if not isinstance(f, dict):
            continue
        key = str(f.get("key") or "")
        val = str(f.get("value") or "")
        blob = f"{key} {val}".lower()
        if not ("not a household person" in blob or "system account" in blob
                or "service account" in blob or "not a person" in blob):
            continue
        # "My Home Administrator account" -> "My Home Administrator"
        cand = re.split(r"\b(?:account|user|profile)\b", key, flags=re.I)[0].strip()
        if cand and re.search(r"\b" + re.escape(cand.lower()) + r"\b", blob):
            out.add(cand.casefold())
    return tuple(sorted(out))


async def _refresh_non_resident_names(hass) -> None:
    """Refresh the household non-resident name cache off the event loop
    (``knowledge.all_facts`` is synchronous SQLite). Fail-open on any error, and
    only mark the cache fresh on success so the next arrival retries rather than
    staying fail-open for the whole cache window."""
    try:
        from . import knowledge
        facts = await hass.async_add_executor_job(
            lambda: knowledge.all_facts(subjects=["household"]))
        _STATE.non_resident_names = _non_resident_names_from_facts(facts)
        _STATE.non_resident_checked_at = time.time()
    except Exception as exc:
        _LOGGER.debug("Proactive: non-resident knowledge refresh failed: %s", exc)


def _arrival_person_is_eligible(name: str) -> bool:
    """Whether an arriving ``person.*`` should get a welcome briefing (#885).

    Excludes a non-resident person entity (e.g. a Home Assistant system/
    administrator account sharing a device_tracker with a real resident) by two
    independent signals: (1) curated household knowledge that declares the
    account a system/non-household account, and (2) the face roster once the home
    has flagged at least one resident. A home that set up neither keeps the prior
    behaviour (any person arrival briefs), so this stays zero-regression for
    unconfigured installs. Never raises."""
    try:
        cand = (name or "").casefold()
        # Knowledge-declared system/service accounts are never welcomed, even on
        # installs that never set up a face roster (the reported case).
        if cand and cand in _STATE.non_resident_names:
            return False
        from . import face_roster
        if not face_roster.residents():
            return True
        return bool(name) and face_roster.is_resident(name)
    except Exception:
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

    # #885: remember each device_tracker's last continuous not_home duration
    # (with its transition timestamp) so the arrival gate can tell a real trip
    # from a brief GPS wobble without relying on hours-old person-entity state.
    if (entity_id.startswith("device_tracker.") and old_state is not None
            and old_state.state != "home" and new_state.state == "home"):
        try:
            now_ts = time.time()
            _STATE.tracker_last_away = {
                k: v for k, v in _STATE.tracker_last_away.items()
                if now_ts - v[1] <= _SOURCE_AWAY_RETENTION_SECONDS
            }
            _STATE.tracker_last_away[entity_id] = (
                (new_state.last_changed - old_state.last_changed).total_seconds(),
                new_state.last_changed.timestamp(),
            )
        except Exception:
            pass

    # ── Person arrived home ─────────────────────────────────────────
    if entity_id.startswith("person."):
        old_val = old_state.state if old_state else "unknown"
        new_val = new_state.state
        if old_val != "home" and new_val == "home":
            if not _arrival_greeting_allowed(
                    _STATE.hass, _STATE.config, old_state, new_state):
                return
            person_name = new_state.attributes.get(
                "friendly_name", entity_id.split(".")[-1].title()
            )
            # #885: don't greet a non-resident person entity — e.g. a Home
            # Assistant system/administrator account linked to the same GPS
            # device as a real resident, which flips to home a fraction of a
            # second before the person and otherwise steals the welcome (and the
            # cooldown). Checked BEFORE the cooldown is consumed so the real
            # resident's near-simultaneous arrival still briefs.
            if not _arrival_person_is_eligible(person_name):
                _LOGGER.debug(
                    "Proactive: %s arrived but is not a flagged resident — "
                    "skipping welcome briefing", person_name)
                return
            # #885: the arrival cooldown is CHECKED here to avoid spawning a task
            # on every presence toggle, but CONSUMED in _trigger_briefing only
            # after the async eligibility re-check succeeds — so a suppressed
            # non-resident arrival cannot block a real resident's welcome for an
            # hour.
            if (time.time() - _STATE.last_arrival_briefing) > ARRIVAL_COOLDOWN * 60:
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

    # #885: refresh (off-loop) and re-check eligibility before any briefing or
    # cooldown state is touched, so a stale cache or a Memory-panel edit cannot
    # let a system/non-household account steal a welcome.
    if reason == "arrival" and person_name:
        if (time.time() - _STATE.non_resident_checked_at) > _NON_RESIDENT_CACHE_SECONDS:
            await _refresh_non_resident_names(hass)
        if not _arrival_person_is_eligible(person_name):
            _LOGGER.debug(
                "Proactive: %s arrived but is not an eligible resident — "
                "skipping welcome briefing", person_name)
            return

    now = time.time()

    if (now - _STATE.last_briefing_time) < BRIEFING_COOLDOWN * 60:
        _LOGGER.debug("Proactive: briefing cooldown active, skipping")
        return

    # #885: consume the 60-minute arrival cooldown only now — after the
    # eligibility re-check — so a suppressed non-resident arrival never blocks a
    # genuine resident's welcome.
    if reason == "arrival" and person_name:
        if (now - _STATE.last_arrival_briefing) <= ARRIVAL_COOLDOWN * 60:
            _LOGGER.debug("Proactive: arrival cooldown active, skipping")
            return
        _STATE.last_arrival_briefing = now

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
        from .briefing import (
            _gather_calendar, _gather_energy_anomalies, _greeting_instruction,
            _arrival_greeting_instruction, UNIT_FIDELITY_INSTRUCTION,
        )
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

        # #885: a homecoming is a personal welcome, not the generic time-of-day
        # briefing — open with "Welcome home, <name>" for an arrival, keep the
        # time-of-day opener for scheduled/security briefings.
        if reason == "arrival":
            opener = _arrival_greeting_instruction(hass, honorific, person_name)
        else:
            opener = _greeting_instruction(hass, honorific)
        task = (
            f"You are delivering a proactive briefing ({reason}) to {honorific}. "
            f"{opener}"
            f"Cover only the important items. Under 100 words. Be direct. "
            f"{UNIT_FIDELITY_INSTRUCTION}"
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

        raw_text = briefing_text
        scrub_reasons: list[str] = []
        fallback_text = ""
        used_fallback = False

        # #868: run the full briefing safety & grounding guards (false-security,
        # unconfirmed-action, and Fix D grounded-fact validator) via leaf module
        # briefing_guard (no jc.briefing attribute pinning) and fall back to the
        # fact-only summary when scrubbed empty.
        try:
            from .briefing import _plain_briefing, _time_greeting
            fallback_text = _plain_briefing(_time_greeting(), honorific, context_lines)
        except Exception:
            fallback_text = ""

        try:
            from .briefing_guard import _apply_briefing_guards
            briefing_text, scrub_reasons = _apply_briefing_guards(
                briefing_text, context_lines, bool(open_things)
            )
            if not briefing_text:
                _LOGGER.warning(
                    "JARVIS proactive briefing (%s): empty/unsafe after scrub (%s) — "
                    "using fact-only fallback", reason, ",".join(scrub_reasons) or "empty")
                briefing_text = fallback_text
                used_fallback = bool(fallback_text)
        except Exception as exc:   # pragma: no cover - defensive
            _LOGGER.warning("JARVIS proactive briefing: safety scrub error (failing closed): %s", exc)
            scrub_reasons.append("guard_error")
            briefing_text = fallback_text
            used_fallback = bool(fallback_text)

        if not briefing_text:
            return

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

        notify_svc = str(config.get("notify_service", "") or "").strip()
        prov = {
            "subsystem": "proactive_briefing",
            "trigger": str(reason or "proactive"),
            "context_lines": list(context_lines or ()),
            "has_open": bool(open_things),
            "raw_text": raw_text,
            "scrub_reasons": list(scrub_reasons),
            "fallback_text": fallback_text,
            "is_fallback": used_fallback,
            "notify_target": notify_svc,
            "executed_actions": [],
        }

        # Route: speak at home, push notification when away
        tts_attempted = False
        push_delivered = False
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
                push_res = await _push_to_phone(hass, config, briefing_text, reason)
                push_delivered = bool(notify_svc) if push_res is None else bool(push_res)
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
                    tts_attempted = True
                    await async_announce(
                        hass, briefing_text, tts_entity, targets,
                        context="briefing",
                        provenance=prov,
                    )
                # Also push to phone for record
                push_res = await _push_to_phone(hass, config, briefing_text, reason)
                push_delivered = bool(notify_svc) if push_res is None else bool(push_res)
        else:
            # Everyone away — push only
            push_res = await _push_to_phone(hass, config, briefing_text, reason)
            push_delivered = bool(notify_svc) if push_res is None else bool(push_res)

        if not tts_attempted:
            from .briefing_guard import AnnouncementProvenance, async_record_provenance
            await async_record_provenance(
                hass,
                AnnouncementProvenance(
                    context="briefing",
                    subsystem=prov["subsystem"],
                    trigger=prov["trigger"],
                    context_lines=tuple(prov["context_lines"]),
                    raw_text=raw_text,
                    final_text=briefing_text,
                    scrubbed=bool(scrub_reasons),
                    scrub_reasons=tuple(scrub_reasons),
                    delivery_channel="notify" if notify_svc else "stored_only",
                    tts_entity="",
                    targets=(notify_svc,) if notify_svc else (),
                    executed_actions=(),
                    delivered=push_delivered,
                ),
            )

    except Exception as exc:
        _LOGGER.warning("Proactive briefing failed: %s", exc)


async def _push_to_phone(
    hass: HomeAssistant,
    config: dict,
    message: str,
    reason: str,
) -> bool:
    """Push briefing to phone via configured notify service.

    Applies a final fail-closed delivery-boundary guard (#868 Fix C) so
    unconfirmed-action or invented-sensor claims cannot leak over push even if
    an upstream guard failed. Returns True when the notify service call
    succeeded, False when unconfigured, blocked, or failed.
    """
    notify_svc = config.get("notify_service", "")
    if not notify_svc:
        _LOGGER.debug("Proactive: no notify_service configured, skipping push")
        return False

    try:
        from .briefing_guard import guard_briefing_delivery
        safe_msg, push_reasons, _ = guard_briefing_delivery(message, None, False)
        if not safe_msg:
            _LOGGER.warning(
                "Proactive push boundary guard blocked unsafe briefing (%s)",
                ",".join(push_reasons) or "empty",
            )
            return False
        message = safe_msg
    except Exception as exc:
        _LOGGER.warning("Proactive push boundary guard error (failing closed): %s", exc)
        return False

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
            from .driving_mode import (
                CAT_BRIEFING,
                CAT_SECURITY,
                augment_data_for_category,
            )
            reason_cat = {
                "arrival": CAT_BRIEFING,
                "scheduled": CAT_BRIEFING,
                "security": CAT_SECURITY,
                "camera": CAT_SECURITY,
            }.get(reason, CAT_BRIEFING)
            merged = augment_data_for_category(hass, config, reason_cat)
            if merged:
                payload["data"] = merged
        except Exception:
            pass

        await hass.services.async_call(
            svc_domain, svc_name, payload, blocking=False,
        )
        _LOGGER.info("Proactive: pushed to phone via %s", notify_svc)
        return True
    except Exception as exc:
        _LOGGER.warning("Proactive: phone push failed: %s", exc)
        return False


# ── Start / Stop ────────────────────────────────────────────────────────────

async def start(hass: HomeAssistant, config: dict) -> None:
    """Start proactive briefing system."""
    if _STATE.running:
        await stop()

    _STATE.hass = hass
    _STATE.config = config
    await _refresh_non_resident_names(hass)  # #885: seed non-resident cache off-loop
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
