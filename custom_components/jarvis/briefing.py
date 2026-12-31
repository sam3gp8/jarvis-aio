"""
JARVIS — Morning / on-demand briefing.

Gathers context from around the house and produces a Jarvis-style spoken
briefing. Respects the time (good morning / good afternoon / good evening)
and includes:
  - Time + weather (if weather.* entity exists)
  - Who's home (if person.* entities exist)
  - Overnight sentinel events (last N hours)
  - Open doors/windows right now
  - Calendar events today (if calendar.* entity exists)
  - Unusual energy usage
"""
from __future__ import annotations

from collections.abc import Mapping
import logging
import re
from datetime import datetime, timedelta, timezone

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from .briefing_guard import (
    AnnouncementProvenance,
    _apply_briefing_guards,
    _is_greeting_only,
    _scrub_false_security_claims,
    _scrub_unconfirmed_action_claims,
    _scrub_ungrounded_claims,
    async_record_provenance,
)
from .const import JARVIS_PERSONA
from .database import get_recent_messages, save_message
from .directive_helper import build_system_prompt
from .presence import get_presence_summary
from .tts_helper import async_announce

_LOGGER = logging.getLogger(__name__)

BRIEFING_MODEL = "openai/gpt-oss-120b"


def _time_greeting() -> str:
    hour = datetime.now().hour
    if hour < 12:
        return "Good morning"
    if hour < 17:
        return "Good afternoon"
    if hour < 22:
        return "Good evening"
    return "Still awake"


def _greeting_instruction(hass, honorific: str) -> str:
    """The briefing task's opening clause.

    English homes pin the exact greeting ("Good evening, {honorific}."). On a
    non-English home, forcing that literal English string fought the language
    directive that build_system_prompt now appends (v7.99.5) — on reasoning-tier
    models the model burned its token budget reconciling "open in English" vs
    "answer in <language>" and truncated to just the greeting (issue #79). So
    ask for the configured-language equivalent instead, preserving the
    time-of-day greeting while letting it be spoken in the household language."""
    from .language import language_name
    greeting = _time_greeting()
    lname = language_name(hass)
    if not lname:
        return f"Begin with '{greeting}, {honorific}.' "
    return (
        f"Open by greeting {honorific} with the {lname} equivalent of "
        f"'{greeting}', then continue in {lname}. "
    )


def _arrival_greeting_instruction(hass, honorific: str, person_name: str) -> str:
    """Opening clause for a homecoming briefing (#885).

    An arrival briefing is a personal welcome, not the generic time-of-day
    briefing: greet the resident who arrived by name with 'Welcome home', not
    'Good evening, sir'. Language-aware, mirroring ``_greeting_instruction``."""
    from .language import language_name
    name = (person_name or "").strip()
    lname = language_name(hass)
    if not lname:
        return f"Open with 'Welcome home, {name}.' " if name else "Open with 'Welcome home.' "
    tail = f", {name}" if name else ""
    return (
        f"Open by welcoming them home — say the {lname} equivalent of "
        f"'Welcome home{tail}', then continue in {lname}. "
    )


# Both briefing composers (``briefing.async_briefing`` and
# ``proactive_briefing._trigger_briefing``) paraphrase the SAME ``_gather_weather``
# line at temperature>0, which let one path say "17.1°C" and another "16.3
# degrees" from identical context (#885). Require verbatim measurement units so
# the spoken weather reads consistently across every briefing path.
UNIT_FIDELITY_INSTRUCTION = (
    "Preserve every measurement exactly as written in the context — keep "
    "temperatures with their degree unit (e.g. \u00b0C or \u00b0F) and "
    "precipitation with its unit (e.g. mm); do not drop units, change the unit "
    "style, or round the numbers. "
)


def _pick_briefing_period(now: datetime | None = None) -> str:
    """Classify the briefing time as morning/afternoon/evening/night, to choose
    which forecast horizon to include (#679)."""
    hour = (now or dt_util.now()).hour
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    if hour < 22:
        return "evening"
    return "night"


def _fmt_forecast_day(
        entry: dict | None, label: str, unit: str,
        precip_unit: str = "mm") -> str | None:
    """Format one daily forecast entry as a compact spoken fact (#679). Returns
    None when there's nothing worth saying.

    Precipitation carries its unit (#885): the bare "precipitation 1.6" read oddly
    and let the LLM drop or misstate it. The unit comes from the weather entity's
    ``precipitation_unit`` attribute (default mm)."""
    if not entry:
        return None
    cond = entry.get("condition")
    high = entry.get("temperature")
    low = entry.get("templow")
    precip = entry.get("precipitation")
    parts = [label]
    if cond:
        parts.append(str(cond))
    if high is not None and low is not None:
        parts.append(f"high {high}{unit}, low {low}{unit}")
    elif high is not None:
        parts.append(f"high {high}{unit}")
    if precip:
        parts.append(f"precipitation {precip}{precip_unit}")
    # Only a bare label means no real content.
    return " ".join(parts) if len(parts) > 1 else None


def _overnight_low_from_hourly(hourly: list[dict], now: datetime) -> float | None:
    """Lowest temperature over the next ~12 hours (the overnight window) from an
    hourly forecast (#679)."""
    lows: list[float] = []
    for entry in hourly or []:
        dt_raw = entry.get("datetime")
        if not dt_raw:
            continue
        dt = dt_util.parse_datetime(str(dt_raw))
        if dt is None:
            continue
        if now <= dt <= (now + timedelta(hours=12)):
            temp = entry.get("temperature")
            if isinstance(temp, (int, float)):
                lows.append(float(temp))
    return min(lows) if lows else None


async def _async_weather_forecasts(
        hass: HomeAssistant, entity_id: str) -> tuple[list[dict], list[dict]]:
    """Fetch daily + hourly forecasts via the ``weather.get_forecasts`` service,
    with a safe empty fallback (#679). ``get_forecasts`` is a read-only/meta
    service (classified as such in kernel_bypass_check), so this does not actuate
    the home."""
    daily: list[dict] = []
    hourly: list[dict] = []
    for forecast_type in ("daily", "hourly"):
        try:
            response = await hass.services.async_call(
                "weather", "get_forecasts",
                {"entity_id": entity_id, "type": forecast_type},
                blocking=True, return_response=True,
            )
        except Exception as exc:
            _LOGGER.debug("JARVIS briefing: weather %s forecast unavailable for "
                          "%s: %s", forecast_type, entity_id, exc)
            continue
        if isinstance(response, dict):
            payload = response.get(entity_id) or {}
            entries = payload.get("forecast") or []
            if isinstance(entries, list):
                parsed = [e for e in entries if isinstance(e, dict)]
                if forecast_type == "daily":
                    daily = parsed
                else:
                    hourly = parsed
    return daily, hourly


async def _gather_weather(hass: HomeAssistant) -> str:
    """Return a weather summary with period-appropriate forecast detail (#679).

    Morning/day briefings include today's forecast; evening/night briefings
    include the overnight outlook (low) and tomorrow's forecast. Uses the
    ``weather.get_forecasts`` service when available and falls back to the legacy
    ``forecast`` state attribute so older weather entities still work. This is
    what makes a taught "briefings must include the forecast" preference
    actionable: the forecast is now present in the briefing context, so the
    model may state it (the composer is instructed to state only facts in the
    context, and before this there was no forecast there to state)."""
    for state in hass.states.async_all("weather"):
        attrs = state.attributes
        temp = attrs.get("temperature")
        cond = state.state
        unit = attrs.get("temperature_unit", "°")
        precip_unit = attrs.get("precipitation_unit", "mm")

        daily, hourly = await _async_weather_forecasts(hass, state.entity_id)
        if not daily:
            # Legacy weather entities exposed the forecast as a state attribute.
            legacy = attrs.get("forecast") or []
            daily = [e for e in legacy if isinstance(e, dict)]

        parts = [f"{cond}"]
        if temp is not None:
            parts.append(f"currently {temp}{unit}")

        now = dt_util.now()
        period = _pick_briefing_period(now)
        today = daily[0] if len(daily) > 0 else None
        tomorrow = daily[1] if len(daily) > 1 else None

        if period in ("morning", "afternoon"):
            today_summary = _fmt_forecast_day(today, "today:", unit, precip_unit)
            if today_summary:
                parts.append(today_summary)
        else:
            overnight_low = _overnight_low_from_hourly(hourly, now)
            if overnight_low is not None:
                parts.append(f"overnight low about {overnight_low:g}{unit}")
            elif today and today.get("templow") is not None:
                parts.append(f"overnight low {today.get('templow')}{unit}")
            tomorrow_summary = _fmt_forecast_day(tomorrow, "tomorrow:", unit, precip_unit)
            if tomorrow_summary:
                parts.append(tomorrow_summary)
            elif today:
                today_summary = _fmt_forecast_day(today, "today:", unit, precip_unit)
                if today_summary:
                    parts.append(today_summary)
        return ", ".join(parts)
    return ""


def _gather_open_things(hass: HomeAssistant) -> list[str]:
    """Doors, windows, locks that are currently open/unlocked.

    Each item is annotated with whether JARVIS can actually *act* on it, so the
    briefing LLM never offers control it does not have (#247): a door/window
    reported by a `binary_sensor` is read-only — JARVIS can report it is open but
    has no service to close it; a `cover` (motorised window/garage) can be closed;
    a `lock` can be locked. A `cover`/`lock` entity with the SAME friendly name as
    a sensor means the sensor is in fact controllable, so we don't mislabel it.
    """
    # Names that DO have a controllable actuator behind them.
    controllable_names = set()
    for state in hass.states.async_all("cover"):
        controllable_names.add(state.attributes.get("friendly_name", state.entity_id))
    for state in hass.states.async_all("lock"):
        controllable_names.add(state.attributes.get("friendly_name", state.entity_id))

    items = []
    seen_names = set()
    for state in hass.states.async_all("binary_sensor"):
        dc = state.attributes.get("device_class")
        if dc in ("door", "window", "garage_door") and state.state == "on":
            name = state.attributes.get("friendly_name", state.entity_id)
            seen_names.add(name)
            if name in controllable_names:
                items.append(f"{name} is open")
            else:
                # Read-only sensor: tag it so the briefing LLM neither offers to
                # close it NOR narrates that it can't (#247 follow-up — the stray
                # "I'm unable to lock it" every briefing is noise). The tag is a
                # directive, not prose to relay.
                items.append(
                    f"{name} is open [read-only sensor: report as open only; "
                    f"do not offer to close it and do not say you cannot]")
    # Open perimeter covers (garage/door/gate/window) that exist only as a `cover`
    # entity, not behind one of the binary_sensors handled above (#590: an open
    # garage was a `cover` with no matching sensor, so it was invisible to the
    # briefing and "the perimeter is secure" went unchallenged). Blinds, shades,
    # awnings and curtains are not perimeter openings and are skipped.
    for state in hass.states.async_all("cover"):
        if state.state != "open":
            continue
        if state.attributes.get("device_class") not in ("garage", "door", "gate", "window"):
            continue
        name = state.attributes.get("friendly_name", state.entity_id)
        if name in seen_names:
            continue   # same physical opening already reported by its sensor
        seen_names.add(name)
        items.append(f"{name} is open")
    for state in hass.states.async_all("lock"):
        if state.state == "unlocked":
            name = state.attributes.get("friendly_name", state.entity_id)
            items.append(f"{name} is unlocked")
    return items


# Deterministic briefing safety & grounding guards (#590, #868) live in leaf
# module `briefing_guard.py` and are re-exported at top of this module so
# existing callers and tests importing from `briefing` stay compatible.


def _gather_calendar(hass: HomeAssistant) -> list[str]:
    """Today's calendar events, if a calendar.* entity exists with a next event.

    All-day events (#884): a calendar entity reports an all-day event with
    ``start_time`` "YYYY-MM-DD 00:00:00" and ``all_day: true``. Rendering that as
    "at 00:00" is wrong — and since TTS humanization (#789) speaks 00:00 as
    "midnight", the briefing actively claims a midnight event (e.g. a bin
    collection "at midnight"). Describe all-day events as "(all day)" instead,
    matching comms.py's agenda formatting."""
    events = []
    for state in hass.states.async_all("calendar"):
        if state.state != "on":
            continue
        msg = state.attributes.get("message")
        start = state.attributes.get("start_time")
        if not msg or not start:
            continue
        all_day = bool(state.attributes.get("all_day"))
        # Some calendar platforms omit the all_day flag but still emit a
        # midnight-to-midnight span; treat a 00:00 start with a 00:00 (or
        # time-less) end as all-day too, so the bin-day case is covered either
        # way. A genuine timed event starting at 00:00 keeps a non-midnight end
        # and is still rendered "at 00:00".
        if not all_day and isinstance(start, str) and start[11:16] == "00:00":
            end = state.attributes.get("end_time")
            if not isinstance(end, str) or end[11:16] == "00:00":
                all_day = True
        if all_day:
            events.append(f"{msg} (all day)")
        elif isinstance(start, str) and len(start) >= 16:
            events.append(f"{msg} at {start[11:16]}")
        else:
            events.append(str(msg))
    return events


def _gather_energy_anomalies(hass: HomeAssistant) -> list[str]:
    """Look for *power sensors showing unexpectedly high draw."""
    anomalies = []
    for state in hass.states.async_all("sensor"):
        if state.attributes.get("device_class") != "power":
            continue
        try:
            val = float(state.state)
        except (ValueError, TypeError):
            continue
        if val > 500:  # arbitrary "that's a lot" threshold
            name = state.attributes.get("friendly_name", state.entity_id)
            unit = state.attributes.get("unit_of_measurement", "W")
            anomalies.append(f"{name} is drawing {val:.0f}{unit}")
    return anomalies


def _gather_overnight_events(hass: HomeAssistant, hours: int = 12) -> list[str]:
    """Sentinel events from the database in the last N hours."""
    import sqlite3
    from pathlib import Path
    from .paths import config_path
    from .sqlite_utils import ClosingConnection
    db = config_path("jarvis", "conversations.db", hass=hass)
    events = []
    try:
        if not db.exists():
            return []
        since = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)).isoformat()
        with sqlite3.connect(str(db), factory=ClosingConnection) as conn:
            rows = conn.execute(
                "SELECT timestamp, detail FROM sentinel_events WHERE timestamp > ? "
                "ORDER BY timestamp DESC LIMIT 10",
                (since,),
            ).fetchall()
        for ts, detail in rows:
            events.append(f"{ts[11:16]}: {detail}")
    except Exception as exc:
        _LOGGER.debug("JARVIS briefing: could not read sentinel events: %s", exc)
    return events


# Internal square-bracketed directives (e.g. "[read-only sensor: report as open
# only; …]") are instructions for the briefing LLM, never spoken content. Strip
# them before the deterministic fallback reads the raw context lines aloud (#581).
_ANNOTATION_RE = re.compile(r"\s*\[[^\]]*\]")


def _plain_briefing(greeting: str, honorific: str, context_lines: list[str]) -> str:
    """A deterministic briefing read straight from the gathered facts, used when
    the language model returns nothing so the briefing still happens instead of
    silently skipping. Internal [bracketed] directives are stripped so they are
    never spoken aloud (#581)."""
    facts = [_ANNOTATION_RE.sub("", ln or "").strip() for ln in (context_lines or [])]
    facts = [ln for ln in facts if ln]
    if not facts:
        return f"{greeting}, {honorific}. Nothing notable to report."
    return f"{greeting}, {honorific}. " + " ".join(facts)


async def async_briefing(
    hass: HomeAssistant,
    call: ServiceCall,
    groq_client,
    honorific: str,
    tts_entity: str | None,
    speakers: list[str],
) -> dict:
    """
    Service: jarvis.briefing
    Gather context and deliver a Jarvis-voiced briefing.
    """
    announce = call.data.get("announce", True)
    include_weather  = call.data.get("include_weather", True)
    include_calendar = call.data.get("include_calendar", True)
    include_presence = call.data.get("include_presence", True)
    include_events   = call.data.get("include_events", True)
    include_energy   = call.data.get("include_energy", True)
    overnight_hours  = int(call.data.get("hours", 12))

    # Gather everything
    context_lines = [f"It is {datetime.now().strftime('%A %B %-d, %-I:%M %p')}."]

    if include_weather:
        weather = await _gather_weather(hass)
        if weather:
            context_lines.append(f"Weather: {weather}.")

    if include_presence:
        presence = get_presence_summary(hass)
        if presence["people"]:
            home = [p["name"] for p in presence["people"] if p["state"] == "home"]
            away = [p["name"] for p in presence["people"] if p["state"] != "home"]
            if home:
                context_lines.append(f"At home: {', '.join(home)}.")
            if away:
                context_lines.append(f"Away: {', '.join(away)}.")

    if include_events:
        events = await hass.async_add_executor_job(
            _gather_overnight_events, hass, overnight_hours
        )
        if events:
            context_lines.append(
                f"Events in the last {overnight_hours} hours:\n- " + "\n- ".join(events)
            )

    open_things = _gather_open_things(hass)
    if open_things:
        context_lines.append(f"Currently open/unlocked: {', '.join(open_things)}.")

    if include_calendar:
        cal_events = _gather_calendar(hass)
        if cal_events:
            context_lines.append(f"Calendar: {', '.join(cal_events)}.")

    # Curated household knowledge (#884): a scheduled briefing is the main place
    # durable routines the owner taught via the Memory panel (e.g. "bins go out
    # Monday night for Tuesday morning collection") should be acted on, yet
    # briefings never received them — so the model had to guess what an all-day
    # calendar entry meant. Inject the household subject, bounded and fail-safe,
    # mirroring the conversation turn's injection (the household subject is
    # shared, so this is privacy-safe; requester=None keeps it household-scoped).
    if call.data.get("include_knowledge", True):
        try:
            from . import knowledge
            kn_block = await knowledge.prompt_block_async(
                hass, "", subjects=["household"], limit=8, requester=None)
            if kn_block:
                context_lines.append(kn_block)
        except Exception as exc:
            _LOGGER.debug("JARVIS briefing: household knowledge inject failed: %s", exc)

    if include_energy:
        energy = _gather_energy_anomalies(hass)
        if energy:
            context_lines.append(f"High power draw: {', '.join(energy)}.")

    # Home upkeep (M15, gap 6): low batteries, long-offline devices, pending
    # updates, stale backup. A pull, so a finding appears once per briefing, not
    # on every state change. Read-only — JARVIS never installs or changes anything.
    if call.data.get("include_upkeep", True):
        try:
            from . import upkeep
            if upkeep.upkeep_watch_enabled(hass):
                up = upkeep.briefing_line(hass)
                if up:
                    context_lines.append(up)
        except Exception:
            pass

    # Network awareness (M18, gap 11): new device, unusual destination, or other
    # findings from the owner's network monitor (Sentinel/AdGuard/router/IDS).
    # A pull, surfaced once per finding. Read-only — JARVIS reports; the monitor
    # acts.
    if call.data.get("include_network", True):
        try:
            from . import network_watch
            if network_watch.network_awareness_enabled(hass):
                nw = network_watch.briefing_line(hass)
                if nw:
                    context_lines.append(nw)
        except Exception:
            pass

    # Workshop (M19, gap 12): a running 3D print surfaces here as progress — a
    # pull, once per briefing — while finishes, failures and pauses are pushed as
    # alerts by the workshop watcher. Read-only; silent when nothing is printing.
    if call.data.get("include_workshop", True):
        try:
            from . import workshop
            if workshop.workshop_alerts_enabled(hass):
                ws = workshop.briefing_line(hass)
                if ws:
                    context_lines.append(ws)
        except Exception:
            pass

    # Active natural hazards near home (v6.78.0) — earthquakes, severe weather
    # warnings, wildfires. Read-only scan; silent when nothing is active.
    if call.data.get("include_hazards", True):
        try:
            from . import hazard_monitor
            hz = await hazard_monitor.scan_now(hass)
            if hz.get("ok"):
                bits = []
                for q in hz.get("earthquakes", []) or []:
                    mag = q.get("mag")
                    magtxt = f"magnitude {mag:.1f}" if isinstance(mag, (int, float)) else "an earthquake"
                    bits.append(f"{magtxt} quake {q.get('dist_km')} km away ({q.get('place')})")
                for w in hz.get("weather", []) or []:
                    bits.append(f"{w.get('severity')} weather alert: {w.get('event')}"
                                + (f" for {w.get('area')}" if w.get("area") else ""))
                for d in hz.get("disasters", []) or []:
                    bits.append(f"{d.get('category')}: {d.get('title')} "
                                f"{d.get('dist_km')} km away")
                if bits:
                    context_lines.append("Active hazards nearby: " + "; ".join(bits) + ".")
        except Exception:
            pass

    # Camera detection summary from proactive briefing system
    try:
        from .proactive_briefing import get_snapshot_summary
        snap_summary = get_snapshot_summary(hours=overnight_hours)
        if snap_summary:
            context_lines.append(snap_summary)
    except Exception:
        pass

    context = "\n".join(context_lines)

    # Ask Groq to compose the briefing
    greeting = _time_greeting()
    task = (
        f"You are delivering a spoken briefing to {honorific}. "
        f"{_greeting_instruction(hass, honorific)}Then concisely cover the important items. "
        f"Under 120 words. Be efficient — do not list trivia. "
        f"If nothing is noteworthy, say so briefly. "
        f"Square-bracketed annotations in the context are internal directives for "
        f"you, not spoken content — never read or repeat them verbatim. "
        f"{UNIT_FIDELITY_INSTRUCTION}"
        f"An all-day calendar entry has no clock time — describe it as happening "
        f"that day, never 'at midnight'. When the context includes a household "
        f"routine that explains a calendar entry (e.g. a recurring collection "
        f"day), use the routine's detail rather than inventing a time. "
        f"State ONLY facts present in the context above. Never claim you performed "
        f"an action unless the context explicitly confirms it happened, and never "
        f"invent people, names, messages, appointments, or entity states. This "
        f"briefing never performs actions, so never say you routed music, adjusted "
        f"the climate, turned on lights, or locked anything. If a "
        f"detail is not in the context, leave it out — a shorter truthful briefing "
        f"is better than an invented one. "
        f"Your prime directive should inform what you surface — protect, steward, "
        f"anticipate — but anticipation must never become invented fact. Lead with "
        f"anything that affects their safety or wellbeing, and only call the "
        f"perimeter secure when the context shows no open doors, covers, or "
        f"unlocked locks."
    )
    system = build_system_prompt(hass, honorific, task)

    _empty_reason = "no text returned"
    try:
        result = await hass.async_add_executor_job(
            lambda: groq_client.chat(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": f"Context:\n{context}"},
                ],
                max_tokens=1500,
                temperature=0.6,
            )
        )
        briefing_text = (result.get("text") or "").strip()
        if not briefing_text:
            # Redacted: provider status only, never the content or context.
            _empty_reason = f"finish_reason={result.get('finish_reason')!r}"
    except Exception as exc:
        _LOGGER.error("JARVIS briefing error: %s", exc)
        briefing_text = ""
        _empty_reason = f"exception={type(exc).__name__}"

    raw_text = briefing_text
    scrub_reasons: list[str] = []
    fallback_text = _plain_briefing(greeting, honorific, context_lines)

    # #590 / #868: deterministically drop false "all secure" claims, invented
    # action claims, and ungrounded named claims absent from context. Only the
    # LLM output is scrubbed; the plain fallback below is built from facts.
    if briefing_text:
        briefing_text, scrub_reasons = _apply_briefing_guards(
            briefing_text, context_lines, bool(open_things)
        )
        if not briefing_text and scrub_reasons:
            _empty_reason = f"scrubbed_empty:{','.join(scrub_reasons)}"

    # The model sometimes returns an empty completion (a local-model hiccup, or
    # an unusual prompt). Rather than silently skip the announce, read the facts
    # already gathered — a plain briefing beats no briefing. Log a REDACTED reason
    # (provider status + fact count, never content) so a fallback that fires often
    # is diagnosable (#581).
    used_fallback = False
    if not briefing_text:
        _LOGGER.warning(
            "JARVIS briefing: empty model output (%s) — reading %d gathered fact "
            "line(s) instead", _empty_reason, len(context_lines or []))
        briefing_text = fallback_text
        used_fallback = True

    await hass.async_add_executor_job(
        save_message, "assistant", f"[Briefing] {briefing_text}", "briefing"
    )

    raw_data = getattr(call, "data", None)
    trigger_val = (
        str(raw_data.get("trigger", "service"))
        if isinstance(raw_data, Mapping)
        else "service"
    )
    prov = {
        "subsystem": "briefing",
        "trigger": trigger_val,
        "context_lines": list(context_lines or ()),
        "has_open": bool(open_things),
        "raw_text": raw_text,
        "scrub_reasons": list(scrub_reasons),
        "fallback_text": fallback_text,
        "is_fallback": used_fallback,
        "executed_actions": [],
    }

    announced = False
    announce_attempted = False
    if announce:
        _LOGGER.info(
            "JARVIS briefing announce: tts=%s, speakers=%s, text_len=%d, first_50=%s",
            tts_entity, speakers, len(briefing_text or ""),
            (briefing_text or "")[:50],
        )
        if not briefing_text:
            _LOGGER.warning("JARVIS briefing: empty text, skipping announce")
        elif not tts_entity:
            _LOGGER.warning("JARVIS briefing: no TTS entity resolved")
        elif not speakers:
            _LOGGER.warning(
                "JARVIS briefing: no announcement speakers configured — choose "
                "them in Settings \u2192 Announcement Speakers")
        else:
            announce_attempted = True
            res = await async_announce(
                hass,
                briefing_text,
                tts_entity,
                speakers,
                context="briefing",
                provenance=prov,
            )
            # Real async_announce returns bool; test stubs that return None
            # indicate the announce call was invoked successfully.
            announced = res is not False

    if not announce_attempted:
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
                delivery_channel="stored_only",
                tts_entity=str(tts_entity or ""),
                targets=tuple(str(s) for s in (speakers or ()) if s),
                executed_actions=(),
                delivered=False,
            ),
        )

    return {"success": True, "briefing": briefing_text, "context": context,
            "announced": announced}
