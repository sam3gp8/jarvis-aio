"""JARVIS — Conversation summary service."""
from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant, ServiceCall

from .briefing_guard import (
    AnnouncementProvenance,
    _apply_briefing_guards,
    async_record_provenance,
)
from .const import JARVIS_PERSONA
from .database import get_recent_messages, save_message
from .directive_helper import build_system_prompt
from .tts_helper import async_announce

_LOGGER = logging.getLogger(__name__)

SUMMARY_MODEL = "openai/gpt-oss-120b"


async def async_summarise(
    hass: HomeAssistant,
    call: ServiceCall,
    groq_client,
    honorific: str,
    tts_entity: str | None,
    speakers: list[str],
) -> dict:
    """
    Service: jarvis.conversation_summary
    Summarises recent conversation history and delivers a Jarvis briefing.
    """
    hours:   int        = int(call.data.get("hours", 24))
    device_id: str|None = call.data.get("device_id")
    announce: bool      = call.data.get("announce", True)
    store: bool         = call.data.get("store", True)

    messages = await hass.async_add_executor_job(
        lambda: get_recent_messages(hours=hours, device_id=device_id, limit=300)
    )

    if not messages:
        summary = (
            f"Nothing to report, {honorific}. "
            f"The last {_period(hours)} appear to have been remarkably quiet."
        )
        empty_prov = {
            "subsystem": "summary",
            "trigger": "conversation_summary",
            "context_lines": [],
            "has_open": False,
            "raw_text": summary,
            "scrub_reasons": [],
            "fallback_text": summary,
            "is_fallback": True,
            "executed_actions": [],
        }
        if announce and tts_entity and speakers:
            await async_announce(
                hass, summary, tts_entity, speakers,
                context="briefing", provenance=empty_prov,
            )
        else:
            await async_record_provenance(
                hass,
                AnnouncementProvenance(
                    context="briefing",
                    subsystem="summary",
                    trigger="conversation_summary",
                    context_lines=(),
                    raw_text=summary,
                    final_text=summary,
                    scrubbed=False,
                    scrub_reasons=(),
                    delivery_channel="stored_only",
                    tts_entity=str(tts_entity or ""),
                    targets=tuple(str(s) for s in (speakers or ()) if s),
                    executed_actions=(),
                    delivered=False,
                ),
            )
        return {"success": True, "summary": summary, "message_count": 0}

    # ── Build transcript ──────────────────────────────────────────────────────
    lines = []
    for m in messages:
        ts      = m["timestamp"][:16].replace("T", " ")
        speaker = "You" if m["role"] == "user" else "JARVIS"
        lines.append(f"[{ts}] {speaker}: {m['content']}")
    transcript = "\n".join(lines)

    task = (
        f"Summarise the following conversation transcript from the past {_period(hours)}. "
        f"3–5 sentences maximum. Highlight anything notable, unusual, or actionable. "
        f"Speak as JARVIS giving a briefing to {honorific}. "
        f"Extract the essence — do not list every exchange. "
        f"State ONLY facts present in the transcript. Never claim you performed a "
        f"device action unless the transcript explicitly confirms it, and never "
        f"invent people, reservations, packages, or sensor states."
    )
    system = build_system_prompt(hass, honorific, task)

    try:
        result = await hass.async_add_executor_job(
            lambda: groq_client.chat(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": f"Transcript:\n\n{transcript}"},
                ],
                max_tokens=300,
            )
        )
        raw_summary = (result.get("text") or "").strip()
    except Exception as exc:  # pylint: disable=broad-except
        _LOGGER.error("JARVIS summary Groq error: %s", exc)
        return {"success": False, "error": str(exc)}

    fallback_summary = (
        f"Nothing further to report from the past {_period(hours)}, {honorific}."
    )
    summary, scrub_reasons = _apply_briefing_guards(raw_summary, lines, has_open=False)
    used_fallback = False
    if not summary:
        summary = fallback_summary
        used_fallback = True

    if store:
        await hass.async_add_executor_job(
            save_message, "assistant", f"[Summary — {_period(hours)}] {summary}", "summary"
        )

    prov = {
        "subsystem": "summary",
        "trigger": "conversation_summary",
        "context_lines": list(lines),
        "has_open": False,
        "raw_text": raw_summary,
        "scrub_reasons": list(scrub_reasons),
        "fallback_text": fallback_summary,
        "is_fallback": used_fallback,
        "executed_actions": [],
    }
    if announce and tts_entity and speakers:
        await async_announce(
            hass, summary, tts_entity, speakers,
            context="briefing", provenance=prov,
        )
    else:
        await async_record_provenance(
            hass,
            AnnouncementProvenance(
                context="briefing",
                subsystem="summary",
                trigger="conversation_summary",
                context_lines=tuple(lines),
                raw_text=raw_summary,
                final_text=summary,
                scrubbed=bool(scrub_reasons),
                scrub_reasons=tuple(scrub_reasons),
                delivery_channel="stored_only",
                tts_entity=str(tts_entity or ""),
                targets=tuple(str(s) for s in (speakers or ()) if s),
                executed_actions=(),
                delivered=False,
            ),
        )

    _LOGGER.info("JARVIS summary: %d messages → %d chars", len(messages), len(summary))
    return {"success": True, "summary": summary, "message_count": len(messages), "period_hours": hours}


def _period(hours: int) -> str:
    if hours <= 1:
        return "hour"
    if hours <= 24:
        return f"{hours} hours"
    days = hours // 24
    return f"{days} day{'s' if days > 1 else ''}"
