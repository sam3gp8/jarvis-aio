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

import logging
import re
from datetime import datetime, timedelta, timezone

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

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


def _fmt_forecast_day(entry: dict | None, label: str, unit: str) -> str | None:
    """Format one daily forecast entry as a compact spoken fact (#679). Returns
    None when there's nothing worth saying."""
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
        parts.append(f"precipitation {precip}")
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
            today_summary = _fmt_forecast_day(today, "today:", unit)
            if today_summary:
                parts.append(today_summary)
        else:
            overnight_low = _overnight_low_from_hourly(hourly, now)
            if overnight_low is not None:
                parts.append(f"overnight low about {overnight_low:g}{unit}")
            elif today and today.get("templow") is not None:
                parts.append(f"overnight low {today.get('templow')}{unit}")
            tomorrow_summary = _fmt_forecast_day(tomorrow, "tomorrow:", unit)
            if tomorrow_summary:
                parts.append(tomorrow_summary)
            elif today:
                today_summary = _fmt_forecast_day(today, "today:", unit)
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


def _scrub_false_security_claims(text: str, has_open: bool) -> str:
    """Safety guard (#590): when the gathered facts show something actually
    open/unlocked, drop any sentence that falsely asserts the home is fully
    secure. "The perimeter is secure" while a door or garage is open is a
    safety-relevant hallucination that must not survive on the model's goodwill
    alone. Runs ONLY when something is genuinely open; otherwise the text is
    returned unchanged. If EVERY sentence is a false-security claim it returns
    empty (#868) — the caller then falls back to the fact-only `_plain_briefing`,
    rather than reintroducing the very claim this guard removed."""
    if not text or not has_open:
        return text
    import re
    claim = re.compile(
        r"(?i)("
        r"perimeter[^.!?]*\bsecure"
        # #590 follow-up: cover the grander phrasings a model reaches for — "the
        # estate remains secure", "the premises are secure" — and a bare
        # "sensors are secure" that omits the word "perimeter".
        r"|\b(?:house|home|residence|property|place|estate|premises|building"
        r"|grounds|compound|apartment|flat)\b[^.!?]*\bsecure"
        r"|\b(?:all\s+)?(?:perimeter\s+)?sensors?\b[^.!?]*\bsecure\b"
        r"|\b(?:everything|all)\b[^.!?]*\b(?:secure|safe|locked\s+up)\b"
        r"|\b(?:all|the|your)\b[^.!?]*\b(?:doors?|windows?|entrances?|gates?)\b"
        r"[^.!?]*\b(?:are|is|'s)\b[^.!?]*\b(?:locked|secured)\b"
        r"|\bsecured\s+for\s+the\s+night\b"
        r"|\ball\s+clear\b"
        r")")
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [s for s in sentences if not claim.search(s)]
    out = " ".join(kept).strip()
    return out


def _scrub_unconfirmed_action_claims(text: str) -> str:
    """Safety guard (#590 follow-up): the briefing composer only gathers context
    and speaks — it never calls a Home Assistant service. So any sentence that
    claims JARVIS performed a device action ("I've routed the playlist", "I
    adjusted the climate", "the lights have been turned on", "climate controls
    have adjusted") is a hallucination, however confident — and prompt grounding
    alone did not hold. Drop such sentences deterministically.

    Verbs are device-control verbs only, never report/cognition verbs like noted
    or reviewed, in a claiming voice: first person with the verb close behind the
    subject (so "I noted the door is open" is NOT read as "I opened it"), or a
    device subject in a completed/passive frame ("the lights have been turned
    on"). "play"/"start" are deliberately excluded — "the music has been playing"
    reports a state, it does not claim JARVIS started it. If EVERY sentence is an
    unconfirmed-action claim it returns empty (#868) — the caller then falls back
    to the fact-only `_plain_briefing`, rather than reintroducing a claim this
    guard removed (a single-sentence "I have secured the terrace awning" must not
    survive just because it was the whole output)."""
    if not text:
        return text
    import re
    core = (
        r"(?:adjust|re-?rout|rout|illuminat|dimm?|brighten|preheat|warm|cool|"
        r"lock|unlock|secur|arm|disarm|activat|deactivat|enabl|disabl|engag|"
        r"disengag|queu|cue|resum|paus|lower|rais|clos|open|dispatch|set|shut|"
        r"turn(?:ed|ing)?\s+(?:on|off|up|down)|switch(?:ed|ing)?\s+(?:on|off))"
    )
    fp_verb = core + r"(?:ed|ing|s|d)?"      # first person: past OR gerund
    dev_verb = core + r"(?:ed|d)?"           # device subject: completed only
    claim = re.compile(
        r"(?i)(?:"
        # First person, verb immediately behind the subject + connectives.
        r"\b(?:i|we)(?:['’]ve|\s+(?:have|had|then|also|just|already|recently"
        r"|now|proceeded\s+to|gone\s+ahead\s+and|taken\s+the\s+liberty\s+of))*"
        r"\s*" + fp_verb + r"\b"
        r"|"
        # Device subject in a completed/passive action frame.
        r"\b(?:the\s+)?(?:climate|thermostat|heating|cooling|lights?|lamps?|"
        r"blinds?|shades?|curtains?|music|playlist|audio|speakers?|scenes?|"
        r"controls?)\b[^.!?]*?\b(?:have|has|been|were|was)\b[^.!?]*?"
        + dev_verb + r"\b"
        r")")
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [s for s in sentences if not claim.search(s)]
    out = " ".join(kept).strip()
    return out


def _gather_calendar(hass: HomeAssistant) -> list[str]:
    """Today's calendar events, if a calendar.* entity exists with a next event."""
    events = []
    for state in hass.states.async_all("calendar"):
        if state.state != "on":
            continue
        msg = state.attributes.get("message")
        start = state.attributes.get("start_time")
        if msg and start:
            events.append(f"{msg} at {start[11:16]}")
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

    # #590: deterministically drop a false "all secure" claim when the gathered
    # facts show something actually open/unlocked — a safety-relevant statement
    # must not survive on the model's goodwill alone. Only the LLM output is
    # scrubbed; the plain fallback below is built from facts and never asserts
    # false security.
    if briefing_text:
        briefing_text = _scrub_false_security_claims(briefing_text, bool(open_things))
        # #590 follow-up: the composer performs no actions, so strip any claim
        # that it did (routed music, adjusted climate, turned on lights, locked
        # up). Unconditional — prompt grounding alone did not hold on 9.161.0.
        briefing_text = _scrub_unconfirmed_action_claims(briefing_text)

    # The model sometimes returns an empty completion (a local-model hiccup, or
    # an unusual prompt). Rather than silently skip the announce, read the facts
    # already gathered — a plain briefing beats no briefing. Log a REDACTED reason
    # (provider status + fact count, never content) so a fallback that fires often
    # is diagnosable (#581).
    if not briefing_text:
        _LOGGER.warning(
            "JARVIS briefing: empty model output (%s) — reading %d gathered fact "
            "line(s) instead", _empty_reason, len(context_lines or []))
        briefing_text = _plain_briefing(greeting, honorific, context_lines)

    await hass.async_add_executor_job(
        save_message, "assistant", f"[Briefing] {briefing_text}", "briefing"
    )

    announced = False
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
            await async_announce(hass, briefing_text, tts_entity, speakers)
            announced = True

    return {"success": True, "briefing": briefing_text, "context": context,
            "announced": announced}
