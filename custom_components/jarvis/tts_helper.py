"""
JARVIS — shared TTS announcement helper.

Supports **hybrid TTS routing**: use a cheap local voice for routine chat,
and a premium voice (e.g. ElevenLabs) for "cinematic" moments like briefings,
doorbell announcements, or sentinel alerts.

Configuration flow:
  - CONF_TTS_ENGINE (default tts_helper auto-pick): used for all routine replies
  - CONF_TTS_PREMIUM_ENGINE (optional): used for high-impact contexts
  - CONF_TTS_PREMIUM_CONTEXTS (list): which contexts route to premium, e.g.
    ["briefing", "doorbell", "camera", "sentinel"]

When a context isn't in the premium list, we use the regular TTS engine.
When the premium engine isn't set at all, everything uses regular.
"""
from __future__ import annotations

import logging
import re
import time as _time
from typing import Optional, Sequence

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Context labels — passed by each calling service to tell us what it is.
# Services pass one of these strings via the 'context' parameter.
KNOWN_CONTEXTS = {
    "chat",        # normal conversation
    "briefing",    # morning / on-demand briefing
    "proactive_briefing",  # arrival / security / scheduled proactive briefing
    "camera",      # camera analysis (doorbell included)
    "doorbell",    # explicitly a doorbell event
    "sentinel",    # proactive alerts
    "reminder",    # reminder announcements
    "routine",     # routine narration (goodnight, goodmorning, etc.)
    "recognition", # face recognition announcement
    "summary",     # conversation summary
    "appliance",   # appliance cycle complete (v5.7.00)
    "reply",       # direct conversation reply (v5.7.00)
    "announcement",# "Say Something" relay + notify-queue house broadcast (#595)
}

# Contexts that are safety- or emergency-grade. A grave announcement must not be
# cut off by casual speech — only an explicit stop command may interrupt it
# (M13 barge-in; roadmap rule "Safety and grave announcements cannot be cut off
# by casual speech"). Everything else is interruptible when barge-in is on.
GRAVE_CONTEXTS = {
    "hazard", "intrusion", "emergency", "safety", "alarm", "sentinel",
    "evacuate", "smoke", "co", "gas", "leak", "grave",
}


# ─── Announcement registry (M13 barge-in) ─────────────────────────────────────
# Tracks which speakers JARVIS is (probably) still speaking through, so a new
# utterance can stop the announcement it is talking over. Delivery is fire-and-
# forget (tts.speak, blocking=False), so there is no completion callback — each
# record carries an estimated end time from the text length, and a lookup past
# that time reports nothing active. In-memory, process-local, reset on reload.
_ACTIVE_ANNOUNCEMENTS: dict[str, dict] = {}


def _estimate_speech_seconds(text: str) -> float:
    """Rough spoken duration of ``text`` — ~2.6 words/sec, floored and capped so
    a one-word reply still registers briefly and a long briefing can't pin the
    registry open forever."""
    words = len((text or "").split())
    return max(1.5, min(90.0, words / 2.6 + 0.6))


def register_announcement(speakers: Sequence[str], context: str,
                          text: str) -> dict:
    """Mark ``speakers`` as speaking ``text`` now. Returns the record."""
    now = _time.monotonic()
    rec = {
        "context": (context or "").lower(),
        "text": text or "",
        "start": now,
        "end": now + _estimate_speech_seconds(text),
        "grave": (context or "").lower() in GRAVE_CONTEXTS,
        "speakers": [s for s in speakers if s],
    }
    for sp in rec["speakers"]:
        _ACTIVE_ANNOUNCEMENTS[sp] = rec
    return rec


def active_announcement(speakers: Sequence[str]) -> Optional[dict]:
    """The announcement currently playing on any of ``speakers``, or None once
    its estimated end time has passed."""
    now = _time.monotonic()
    for sp in speakers or ():
        rec = _ACTIVE_ANNOUNCEMENTS.get(sp)
        if rec and now < rec["end"]:
            return rec
    return None


def clear_announcement(speakers: Sequence[str]) -> None:
    for sp in speakers or ():
        _ACTIVE_ANNOUNCEMENTS.pop(sp, None)


async def stop_announcement(hass: HomeAssistant, speakers: Sequence[str], *,
                            force: bool = False) -> Optional[dict]:
    """Stop an in-flight announcement on ``speakers`` and return the interrupted
    record, or None if nothing was stopped.

    A grave/safety announcement is stopped only when ``force`` is True (an
    explicit stop command). Casual speech (force False) leaves it playing and
    returns None, so an evacuation or intrusion alert is never cut off by someone
    talking over it."""
    rec = active_announcement(speakers)
    if rec is None:
        return None
    if rec.get("grave") and not force:
        return None
    targets = [sp for sp in rec.get("speakers", []) if sp]
    if targets:
        try:
            await hass.services.async_call(
                "media_player", "media_stop",
                {"entity_id": targets}, blocking=False)
        except Exception as exc:
            _LOGGER.debug("barge-in media_stop failed: %s", exc)
    clear_announcement(targets or speakers)
    return rec


# ─── TTS entity discovery ────────────────────────────────────────────────────

def _get_preferred_pipeline(hass: HomeAssistant):
    """The user's PREFERRED Assist pipeline object, or None.

    Best-effort and HA-version tolerant: ``async_get_pipeline`` returns the
    preferred pipeline when no id is given, but its arity has differed across
    releases, so both call shapes are tried. Any failure yields None.
    """
    try:
        from homeassistant.components import assist_pipeline
    except Exception:
        return None
    getp = getattr(assist_pipeline, "async_get_pipeline", None)
    if getp is None:
        return None
    for args in ((hass,), (hass, None)):
        try:
            pipeline = getp(*args)
        except TypeError:
            continue          # wrong arity for this HA version — try the other
        except Exception:
            return None
        if pipeline is not None:
            return pipeline
    return None


def preferred_pipeline_tts_entity(hass: HomeAssistant) -> str | None:
    """The ``tts.*`` entity of the user's preferred Assist pipeline, when it is a
    real, currently-available entity — else None.

    This is the engine the user explicitly chose to speak with in Home
    Assistant, so JARVIS's auto-pick honors it before falling back to a local
    default. Without this, a site with an OpenAI (or any cloud) TTS pipeline
    still got Piper on every JARVIS-routed reply/announcement, because the
    auto-pick was hardcoded to prefer Piper (issue #496). Only a value that
    looks like a tts entity AND resolves to a live state qualifies, so a legacy
    platform-name engine or a disabled entity falls through to the default.
    """
    pipeline = _get_preferred_pipeline(hass)
    eng = getattr(pipeline, "tts_engine", None) if pipeline is not None else None
    if isinstance(eng, str) and eng.startswith("tts.") and hass.states.get(eng):
        return eng
    return None


def find_best_tts_entity(hass: HomeAssistant) -> str | None:
    """
    Auto-discover the TTS entity JARVIS should speak through by default.

    Priority:
      0. the user's PREFERRED Assist pipeline engine, when it's a live tts.*
         entity — that's the voice they actually chose (issue #496);
      1. piper > edge_tts > any tts.*  (a sensible free/local default).

    A user who wants JARVIS pinned to a specific engine regardless of their
    pipeline still sets ``tts_engine`` explicitly; this auto-pick only runs when
    that is left on "auto".
    """
    pref = preferred_pipeline_tts_entity(hass)
    if pref:
        return pref
    states = hass.states.async_all("tts")
    for state in states:
        if "piper" in state.entity_id.lower():
            return state.entity_id
    for state in states:
        if "edge" in state.entity_id.lower():
            return state.entity_id
    if states:
        return states[0].entity_id
    return None


def find_premium_tts_entity(hass: HomeAssistant) -> str | None:
    """
    Auto-discover a premium TTS entity.
    Priority: elevenlabs > openai > azure > any non-local.
    Explicitly EXCLUDES home_assistant_cloud — that's Nabu Casa's basic
    TTS, not premium quality. It also doesn't support Piper voice options.
    """
    states = hass.states.async_all("tts")
    for preferred in ("elevenlabs", "eleven_labs", "openai", "azure"):
        for state in states:
            if preferred in state.entity_id.lower():
                return state.entity_id
    return None


# Backward compat alias
find_piper_entity = find_best_tts_entity


def resolve_tts_entity(hass: HomeAssistant, configured: str) -> str | None:
    """Resolve the regular TTS entity. Preserved for backward compat."""
    if configured and configured != "auto":
        if hass.states.get(configured):
            return configured
        _LOGGER.warning("JARVIS: TTS entity '%s' not found — falling back to auto", configured)
    found = find_best_tts_entity(hass)
    if found:
        return found
    _LOGGER.debug("JARVIS: no TTS entity found — broadcast disabled")
    return None


def resolve_tts_for_context(
    hass: HomeAssistant,
    context: str,
    regular_configured: str,
    premium_configured: Optional[str] = None,
    premium_contexts: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """
    Pick the right TTS entity for the given context.

    If context is in premium_contexts AND a premium engine is available,
    return the premium engine. Otherwise return the regular engine.

    premium_contexts is sanitized here — unknown strings are dropped and
    an empty list falls through to regular TTS for everything.

    This means a user can set:
      premium_engine = "tts.elevenlabs"
      premium_contexts = ["briefing", "doorbell", "camera", "recognition"]

    And then:
      - Normal chat replies use Piper (free)
      - Morning briefing uses ElevenLabs (cinematic)
      - Doorbell announcements use ElevenLabs (important)
      - Camera analysis uses ElevenLabs (important)
      - Sentinel "door left open" uses Piper (routine)
      - Face recognition uses ElevenLabs (impressive)
    """
    # Sanitize premium_contexts: keep only recognised context names so a
    # typo in the addon UI doesn't silently break routing.
    cleaned = set()
    for c in (premium_contexts or []):
        c = (c or "").strip().lower()
        if c in KNOWN_CONTEXTS:
            cleaned.add(c)
        elif c:
            _LOGGER.debug(
                "JARVIS TTS: unknown premium context '%s' ignored", c
            )
    premium_contexts = cleaned
    premium_contexts = set(premium_contexts or [])

    # If this context qualifies for premium treatment...
    if context in premium_contexts:
        # Try the explicitly configured premium engine first
        if premium_configured and premium_configured != "auto":
            if hass.states.get(premium_configured):
                _LOGGER.debug("JARVIS: context '%s' → premium TTS %s",
                              context, premium_configured)
                return premium_configured
            _LOGGER.debug(
                "JARVIS: configured premium TTS '%s' not found — trying auto",
                premium_configured,
            )
        # Fall through to auto-discover
        found = find_premium_tts_entity(hass)
        if found:
            _LOGGER.debug("JARVIS: context '%s' → auto-picked premium TTS %s",
                          context, found)
            return found
        # No premium TTS available — fall through to regular (no warning log,
        # this is expected when running free-only)

    # Regular path — the normal TTS engine
    return resolve_tts_entity(hass, regular_configured)


def _base_lang(code) -> str:
    """'de-DE' / 'de_DE' / 'DE' → 'de'; anything else → ''."""
    if not isinstance(code, str) or not code.strip() or code.strip() == "*":
        return ""
    return code.strip().replace("_", "-").split("-")[0].lower()


# ── Human-friendly clock times for speech (#789) ──────────────────────────────
# Piper/espeak read "8:00 PM" as "eight zero zero P M" and "00:00" as
# "zero zero zero zero", which sounds robotic and is momentarily confusing.
# Rewrite clock times in the final spoken text the way a person says them
# ("8 pm", "midnight", "noon") right before it is handed to TTS.
#
# English only: :func:`humanize_spoken_text` applies this solely when the spoken
# language is English, so a German or Russian voice never gets English words
# injected (#334 — JARVIS now speaks 22 languages). This touches spoken/display
# text only; entity states, schedules and stored timestamps are unaffected.

# 12-hour clock with an explicit am/pm — unambiguously a wall-clock time, so it
# is always safe to rewrite. Consumes the am/pm so the 24h pass can't re-tag it.
_SPEAK_TIME_12H_RE = re.compile(r"\b(\d{1,2}):([0-5]\d)\s*([AaPp])\.?[Mm]\.?\b")

# 24-hour clock WITHOUT am/pm. Only the unambiguous forms — a leading-zero hour
# (00–09) or an hour of 13–23 — are rewritten, so a bare "2:30" / "8:30" / "12:00"
# (a timer, score or ratio, not a wall clock) is left alone. JARVIS's own time
# strings use "%I:%M %p" (am/pm → 12h pass) or "%H:%M" (zero-padded → here), so
# both of its formats are covered without touching ambiguous free text. The
# negative lookahead stops a re-match of a time the 12h pass already tagged.
_SPEAK_TIME_24H_RE = re.compile(r"\b(0\d|1[3-9]|2[0-3]):([0-5]\d)\b(?!\s*[AaPp]\.?[Mm])")


def _humanize_times_en(text: str) -> str:
    """Rewrite English clock times in ``text`` the way a person says them, for
    TTS. Pure and total: returns ``text`` unchanged when there is nothing to do,
    and never raises on normal string input."""
    if not text or ":" not in text:
        return text

    def _repl_12h(m: "re.Match") -> str:
        hour, minute = int(m.group(1)), int(m.group(2))
        if not (1 <= hour <= 12):
            return m.group(0)  # e.g. "13:00 PM" — malformed, leave as-is
        ampm = "am" if m.group(3).lower() == "a" else "pm"
        if minute == 0:
            if hour == 12:
                return "midnight" if ampm == "am" else "noon"
            return f"{hour} {ampm}"
        return f"{hour}:{minute:02d} {ampm}"

    def _repl_24h(m: "re.Match") -> str:
        hour, minute = int(m.group(1)), int(m.group(2))
        if hour == 0 and minute == 0:
            return "midnight"
        if hour == 12 and minute == 0:
            return "noon"
        ampm = "am" if hour < 12 else "pm"
        h12 = hour % 12 or 12
        if minute == 0:
            return f"{h12} {ampm}"
        return f"{h12}:{minute:02d} {ampm}"

    text = _SPEAK_TIME_12H_RE.sub(_repl_12h, text)
    text = _SPEAK_TIME_24H_RE.sub(_repl_24h, text)
    return text


def humanize_spoken_text(hass, text, tts_entity, language=None, runtime_configs=None) -> str:
    """Make ``text`` sound natural when spoken, for the shared TTS egress paths
    (#789). Currently: human-friendly clock times, English only.

    The spoken base language is taken from ``language`` when given, else from the
    resolved voice name (a Piper ``en_GB-jarvis-*`` / ``de_DE-*`` voice encodes
    it), else assumed English — the default install. Non-English speech is
    returned unchanged so no English words leak into another language (#334).
    Fail-safe: any error returns the original ``text``."""
    try:
        if not text:
            return text
        base = _base_lang(language)
        if not base:
            try:
                voice, lang, _is_piper = _resolve_voice_language(hass, tts_entity, runtime_configs)
                base = _base_lang(lang) or _base_lang(voice)
            except Exception:
                base = ""
        if base and base != "en":
            return text
        return _humanize_times_en(text)
    except Exception:
        return text


def pipeline_voice_for_language(hass: HomeAssistant, language, agent_id=None):
    """``(tts_engine, tts_voice, tts_language)`` of the Assist pipeline that
    speaks ``language``, or ``(None, None, None)``.

    Used for voice replies in a non-English turn (issue #718): the Jarvis Piper
    voice is English, so a German turn must be spoken by the German pipeline's
    engine and voice, not by the preferred (English) pipeline's engine with
    ``en_GB-jarvis-*`` forced on top. A pipeline whose conversation agent is
    ``agent_id`` wins over one that only shares the language. Only a live
    ``tts.*`` entity qualifies. Best-effort and HA-version tolerant."""
    want = _base_lang(language)
    if not want:
        return None, None, None
    try:
        from homeassistant.components import assist_pipeline
        getter = getattr(assist_pipeline, "async_get_pipelines", None)
        pipelines = list(getter(hass)) if getter else []
    except Exception:
        return None, None, None
    matches = []
    for p in pipelines:
        eng = getattr(p, "tts_engine", None)
        if not (isinstance(eng, str) and eng.startswith("tts.") and hass.states.get(eng)):
            continue
        langs = {_base_lang(getattr(p, "language", None)),
                 _base_lang(getattr(p, "tts_language", None))}
        if want in langs:
            matches.append(p)
    if not matches:
        return None, None, None
    if agent_id:
        own = [p for p in matches if getattr(p, "conversation_engine", None) == agent_id]
        if own:
            matches = own
    p = matches[0]
    return p.tts_engine, getattr(p, "tts_voice", None), getattr(p, "tts_language", None)


def reply_tts_for_language(hass: HomeAssistant, configured, language, agent_id=None):
    """``(tts_entity, voice, tts_language)`` for a routed voice reply.

    English, an unknown language, or an explicitly configured engine keep the
    existing behaviour (``voice``/``language`` None → the JARVIS voice logic in
    :func:`async_announce`). A non-English turn with ``tts_engine`` on auto uses
    the engine + voice of the pipeline for that language (issue #718); without
    such a pipeline it falls back to the existing behaviour."""
    base = _base_lang(language)
    auto = not configured or configured == "auto"
    if auto and base and base != "en":
        eng, voice, tts_lang = pipeline_voice_for_language(hass, language, agent_id)
        if eng:
            # "" (not None) = the pipeline names no voice: use the engine's own
            # default rather than forcing the English Jarvis voice onto it.
            return eng, voice or "", tts_lang
    return resolve_tts_entity(hass, configured), None, None


# ─── The announce primitive ──────────────────────────────────────────────────

# Piper ships the JARVIS voice at several qualities. If the configured one is
# missing (a Piper update dropped/renamed it), fall back to ANOTHER jarvis quality
# before Piper's own default voice, so a single missing quality doesn't make
# announcements come out in the wrong voice intermittently.
_JARVIS_VOICE_QUALITIES = ("high", "medium", "low", "x_low")
_JARVIS_VOICE_RE = re.compile(r"^(.*-jarvis)-([a-z_]+)$", re.IGNORECASE)


def _jarvis_voice_alternates(voice) -> list[str]:
    """Other-quality variants of an ``<lang>-jarvis-<quality>`` Piper voice, in a
    sensible order, excluding the one given. ``[]`` when ``voice`` is not a
    jarvis-quality voice. Pure; never raises. Used to keep JARVIS's own voice on a
    speech path when the requested quality isn't installed, instead of dropping
    straight to the engine's default voice."""
    try:
        if not isinstance(voice, str):
            return []
        m = _JARVIS_VOICE_RE.match(voice)
        if not m:
            return []
        stem, cur = m.group(1), m.group(2).lower()
        return [f"{stem}-{q}" for q in _JARVIS_VOICE_QUALITIES if q != cur]
    except Exception:
        return []


def _pick_jarvis_voice(runtime_configs, is_piper: bool) -> Optional[str]:
    """The Piper voice option to request for JARVIS speech, or None to let the
    engine use its own default.

    Follows the configured ``voice_quality`` (default "medium", matching what the
    bootstrap installs) instead of a fixed quality — asking for
    ``en_GB-jarvis-high`` when only ``en_GB-jarvis-medium`` is on disk is exactly
    what triggers VoiceNotFoundError. ``tts_use_ha_voice`` overrides everything
    (use the engine's own voice). Pure/defensive so it's unit-testable."""
    if not is_piper:
        return None
    use_ha_voice = False
    voice_quality = "medium"
    for rc in runtime_configs or []:
        if not isinstance(rc, dict):
            continue
        if rc.get("tts_use_ha_voice"):
            use_ha_voice = True
        if rc.get("voice_quality"):
            voice_quality = str(rc["voice_quality"])
    if use_ha_voice:
        return None
    return f"en_GB-jarvis-{voice_quality}"


def _preferred_pipeline_voice(hass, tts_entity):
    """(voice, language) from an Assist pipeline that speaks through
    ``tts_entity``, else (None, None). Best-effort and HA-version tolerant."""
    try:
        from homeassistant.components import assist_pipeline
        getter = getattr(assist_pipeline, "async_get_pipelines", None)
        pipelines = list(getter(hass)) if getter else []
        for p in pipelines:   # prefer the pipeline using this exact engine
            if getattr(p, "tts_engine", None) == tts_entity and getattr(p, "tts_voice", None):
                return p.tts_voice, getattr(p, "tts_language", None)
        for p in pipelines:   # else any pipeline that names a voice
            if getattr(p, "tts_voice", None):
                return p.tts_voice, getattr(p, "tts_language", None)
    except Exception:
        pass
    return None, None


def _resolve_voice_language(hass, tts_entity, runtime_configs=None):
    """``(voice, language, is_piper)`` for ``tts_entity`` — the raw inputs the two
    public helpers below split between ``tts.speak``'s ``options`` (voice) and its
    top-level ``language`` field. Piper → the ``en_GB-jarvis`` voice at the
    configured quality (no language — it's encoded in the voice name); otherwise →
    an explicit ``tts_voice``/``tts_language`` from config if set, else the
    voice+language of the Assist pipeline on this engine. Defensive."""
    if not tts_entity:
        return None, None, False
    if runtime_configs is None:
        try:
            from .const import DOMAIN
            runtime_configs = [
                (_ed.get("runtime_config") or {})
                for _ed in (hass.data.get(DOMAIN) or {}).values()
                if isinstance(_ed, dict)
            ]
        except Exception:
            runtime_configs = []
    is_piper = "piper" in tts_entity.lower()
    jarvis_voice = _pick_jarvis_voice(runtime_configs, is_piper)
    if jarvis_voice:
        return jarvis_voice, None, is_piper
    voice = language = None
    for rc in runtime_configs or []:
        if isinstance(rc, dict):
            voice = rc.get("tts_voice") or voice
            language = rc.get("tts_language") or language
    if not voice:
        voice, language = _preferred_pipeline_voice(hass, tts_entity)
    return voice, language, is_piper


def voice_options(hass, tts_entity, runtime_configs=None) -> dict:
    """The ``options`` dict to attach to ``tts.speak`` so JARVIS speaks in the
    chosen voice on EVERY speech path — chat, observer, and ``jarvis.speak`` —
    not only Piper (issue #400). ``{}`` means "accept the engine default".

    Carries the **voice only**. ``language`` is NEVER put in ``options``: HA's
    ``tts.speak`` rejects it there (``Invalid options found: ['language']`` — a
    regression seen on Cloud TTS, #404) — it is a top-level service field, so
    callers read it from :func:`voice_language` and pass it as ``language=``."""
    voice, _language, _is_piper = _resolve_voice_language(hass, tts_entity, runtime_configs)
    return {"voice": voice} if voice else {}


def voice_language(hass, tts_entity, runtime_configs=None):
    """The value for ``tts.speak``'s top-level ``language`` field, or ``None``.

    Only for a NON-Piper engine when a language is known: Piper infers language
    from the voice name, and a language hint can knock it onto a default voice, so
    Piper never gets one (#400/#404). Pair with :func:`voice_options`: options
    carries the voice, this carries the language field."""
    voice, language, is_piper = _resolve_voice_language(hass, tts_entity, runtime_configs)
    if voice and language and not is_piper:
        return language
    return None


BRIEFING_GUARD_CONTEXTS = frozenset({"briefing", "proactive_briefing"})


async def async_announce(
    hass: HomeAssistant,
    text: str,
    tts_entity: str | None,
    speakers: Sequence[str],
    use_announce: bool = True,
    context: str = "chat",
    voice: str | None = None,
    language: str | None = None,
    provenance: dict | None = None,
    executed_actions: Sequence[str] | None = None,
) -> bool:
    """
    Speak text via tts_entity to the given speaker list. No-op if either empty.

    Returns True if the reply was handed to at least one speaker, False if it
    could not be delivered at all — callers that silence a satellite when they
    route a reply here rely on this so a delivery failure doesn't turn into
    total silence.

    Delivery (v5.9.12): uses the `tts.speak` service, which renders through the
    named TTS entity and plays to the given media_players. This is the delivery
    that reliably produces audio across Cast, Nest, Sonos and Wyoming-satellite
    media_players.

    (v5.9.11 attempted `media_player.play_media` with a media-source URL to force
    the voice. That path succeeds *silently* on some targets — notably Cast
    groups, which don't honor the `announce` flag — returning no error while
    producing no sound. Because the conversation layer silences the satellite
    whenever it routes a reply here, that silent success meant no audio at all.
    Reverted to tts.speak, which is proven to play on these targets.)

    The jarvis voice is requested via the `voice` option. We deliberately do NOT
    send a `language` field alongside it: with some Piper/Wyoming builds, a
    language hint makes the engine fall back to a language-default voice instead
    of honoring the explicit `voice`. The voice string already encodes its
    language (en_GB), so Piper infers it correctly.

    `context` is accepted for logging; callers resolve the entity beforehand.
    `voice`/`language`, when given (not None), replace the JARVIS voice pick;
    ``voice=""`` means the engine's own default voice (#718).

    `provenance` / `executed_actions` (#868 Fix C): when ``context`` is in
    ``BRIEFING_GUARD_CONTEXTS`` and no ``executed_actions`` are declared, a
    final delivery-boundary scrub ensures unconfirmed action / false-security /
    ungrounded claims cannot reach speakers even if a caller forgot to scrub.
    Non-briefing contexts (``reply``, ``chat``, ``sentinel``, etc.) are never
    action-scrubbed so legitimate confirmations stay intact.
    """
    if not text or not tts_entity or not speakers:
        return False

    from .briefing_guard import (
        AnnouncementProvenance,
        async_record_provenance,
        coerce_str_tuple,
        guard_briefing_delivery,
    )

    prov = dict(provenance) if isinstance(provenance, dict) else {}
    exec_acts = coerce_str_tuple(
        executed_actions if executed_actions is not None
        else prov.get("executed_actions")
    )
    raw_for_prov = (
        str(prov["raw_text"])
        if "raw_text" in prov and prov["raw_text"] is not None
        else str(text)
    )
    scrub_reasons = list(coerce_str_tuple(prov.get("scrub_reasons")))
    boundary_scrubbed = False
    ctx_norm = str(context or "").strip().lower()
    notify_target = str(prov.get("notify_target") or "").strip()

    def _build_prov_record(final_text: str, target_list: Sequence[str], delivered: bool) -> AnnouncementProvenance:
        all_targets = list(coerce_str_tuple(target_list))
        channel = "tts"
        if notify_target:
            if notify_target not in all_targets:
                all_targets.append(notify_target)
            channel = "tts+notify"
        return AnnouncementProvenance(
            context=str(context or ""),
            subsystem=str(prov.get("subsystem") or context or "tts"),
            trigger=str(prov.get("trigger") or context or ""),
            context_lines=coerce_str_tuple(prov.get("context_lines")),
            raw_text=raw_for_prov,
            final_text=final_text,
            scrubbed=bool(boundary_scrubbed or scrub_reasons),
            scrub_reasons=tuple(scrub_reasons),
            delivery_channel=channel,
            tts_entity=str(tts_entity or ""),
            targets=tuple(all_targets),
            executed_actions=exec_acts,
            delivered=delivered,
        )

    # #868 Fix C: fail-closed final delivery-boundary safety guard for briefings.
    if ctx_norm in BRIEFING_GUARD_CONTEXTS and not exec_acts:
        fallback = str(prov.get("fallback_text") or "").strip()
        try:
            guarded, boundary_reasons, was_modified = guard_briefing_delivery(
                text,
                prov.get("context_lines"),
                bool(prov.get("has_open", False)),
                fallback_text=fallback,
                is_fallback=bool(prov.get("is_fallback", False)),
            )
            if was_modified or boundary_reasons:
                boundary_scrubbed = True
                for r in boundary_reasons:
                    tag = f"boundary:{r}"
                    if tag not in scrub_reasons and r not in scrub_reasons:
                        scrub_reasons.append(tag)
                text = guarded
        except Exception as exc:
            _LOGGER.warning("JARVIS announce boundary guard error (failing closed): %s", exc)
            boundary_scrubbed = True
            if "boundary:guard_error" not in scrub_reasons:
                scrub_reasons.append("boundary:guard_error")
            text = fallback
            if text and "boundary:fallback_used" not in scrub_reasons:
                scrub_reasons.append("boundary:fallback_used")

        if not text:
            _LOGGER.warning(
                "JARVIS announce boundary guard blocked unsafe briefing (%s)",
                ",".join(scrub_reasons) or "empty",
            )
            await async_record_provenance(hass, _build_prov_record("", speakers, False))
            return False

    # Tidy address-comma artifacts left by a blank honorific (#400 #8). No-op on
    # well-formed text, so it is safe on every announcement.
    try:
        from .text_tidy import tidy_address
        text = tidy_address(text)
    except Exception:
        pass

    # Speak clock times the way a person says them — "8 pm", not "eight zero zero
    # P M" (#789). English only; non-English speech is left untouched.
    text = humanize_spoken_text(hass, text, tts_entity, language=language)

    # Final safety net: never speak through a TV/movie player, whatever routing
    # produced this list. Logs (with context) if it has to drop one.
    try:
        from .audio_routing import drop_display_targets
        speakers = drop_display_targets(hass, speakers, context)
    except Exception as exc:
        _LOGGER.warning("JARVIS: display-target filter failed (TTS may reach a screen): %s", exc)
    if not speakers:
        if provenance is not None or boundary_scrubbed or ctx_norm in BRIEFING_GUARD_CONTEXTS:
            await async_record_provenance(hass, _build_prov_record(text, (), False))
        return False

    _LOGGER.debug("JARVIS announce [%s]: %s → %s", context, tts_entity, speakers)

    # Record what's now playing on these speakers so a later utterance can barge
    # in and stop it (M13). Best-effort — never let bookkeeping block speech.
    try:
        register_announcement(speakers, context, text)
    except Exception:
        pass

    is_piper = "piper" in tts_entity.lower()

    # Pick the JARVIS Piper voice at the configured quality (or the engine's own
    # voice when tts_use_ha_voice is set). Read from the live runtime_config
    # (seeded from config.json at setup, updated by the panel) so we don't import
    # jarvis_config on this path.
    try:
        from .const import DOMAIN
        _rcs = [
            (_ed.get("runtime_config") or {})
            for _ed in (hass.data.get(DOMAIN) or {}).values()
            if isinstance(_ed, dict)
        ]
    except Exception:
        _rcs = []
    # The voice/engine options for this speech path — the JARVIS Piper voice, or
    # (non-Piper / tts_use_ha_voice) the configured or pipeline voice+language,
    # so every path speaks in the chosen voice, not just Piper (issue #400).
    if voice is not None:
        # Explicit voice from the caller (e.g. the pipeline for the turn's
        # language, #718): it overrides the JARVIS voice; "" = the engine's own
        # default voice. Piper still gets no language field — the voice name
        # encodes it.
        opts = {"voice": voice} if voice else {}
        lang = language if (language and not is_piper) else None
    else:
        opts = voice_options(hass, tts_entity, _rcs)
        lang = voice_language(hass, tts_entity, _rcs)

    service_data = {
        "media_player_entity_id": list(speakers),
        "message": text,
        "cache": True,
    }
    if opts:
        # If the voice isn't installed (VoiceNotFoundError), the per-speaker
        # fallback below retries without it and uses the engine's default voice,
        # so a missing custom voice is never fatal.
        service_data["options"] = opts
    if lang:
        # Language is a top-level field, NOT an option — tts.speak rejects it in
        # options (#404). Harmless for engines that ignore it.
        service_data["language"] = lang

    delivered_ok = False
    try:
        await hass.services.async_call(
            "tts", "speak", service_data,
            target={"entity_id": tts_entity}, blocking=False,
        )
        try:
            from .diagnostics.service_health import record_usage
            record_usage("tts", True)
        except Exception:
            pass
        delivered_ok = True
    except Exception as exc:
        # One bad target must not silence everyone (v6.78.2). A single
        # tts.speak carrying the whole speaker list fails as a unit, so a
        # broadcast to every media_player in the house died entirely if one
        # of them (an off TV, a stale Cast entity) rejected the call — while
        # a room-routed reply to a single speaker worked fine. Retry
        # per-speaker so the reachable ones still hear it.
        #
        # And crucially, retry each speaker WITHOUT the voice options as a last
        # resort: a custom Piper voice removed or renamed by a Piper update
        # (e.g. en_GB-jarvis-high) makes tts.speak reject the call, and because
        # the conversation layer silences the satellite whenever it routes a
        # reply here, that rejection meant total silence. Falling back to the
        # engine's default voice keeps the reply audible.
        _LOGGER.warning("JARVIS TTS batch failed (%s): %s — retrying per speaker",
                        context, exc)
        base_opts = service_data.get("options")
        if base_opts is not None:
            # Try the requested voice, then other installed JARVIS voice qualities,
            # and only then the engine's own default voice (None) as a last resort —
            # so a single missing quality keeps JARVIS's voice instead of flipping
            # to Piper's default voice intermittently.
            opt_variants = [base_opts]
            if isinstance(base_opts, dict) and base_opts.get("voice"):
                opt_variants += [{**base_opts, "voice": alt}
                                 for alt in _jarvis_voice_alternates(base_opts["voice"])]
            opt_variants.append(None)
        else:
            opt_variants = [None]
        delivered, failed = 0, []
        for spk in list(speakers):
            spk_ok = False
            last_err = f"{spk}: unknown"
            for opts in opt_variants:
                try:
                    one = {
                        "media_player_entity_id": [spk],
                        "message": text,
                        "cache": True,
                    }
                    if opts:
                        one["options"] = opts
                    if lang:
                        one["language"] = lang
                    await hass.services.async_call(
                        "tts", "speak", one,
                        target={"entity_id": tts_entity}, blocking=False,
                    )
                    delivered += 1
                    spk_ok = True
                    if opts is None and base_opts is not None:
                        _LOGGER.info(
                            "JARVIS TTS: voice option failed on %s — used the "
                            "engine's default voice so the reply is still heard", spk)
                    break
                except Exception as sub:
                    last_err = f"{spk}: {str(sub)[:60]}"
            if not spk_ok:
                failed.append(last_err)
        try:
            from .diagnostics.service_health import record_usage
            record_usage("tts", delivered > 0,
                         None if delivered else str(exc)[:120])
        except Exception:
            pass
        if delivered:
            _LOGGER.info("JARVIS TTS delivered to %d/%d speaker(s); failed: %s",
                         delivered, len(list(speakers)), failed or "none")
        else:
            _LOGGER.warning("JARVIS TTS failed on every speaker (%s): %s",
                            context, failed)
        delivered_ok = delivered > 0

    if provenance is not None or boundary_scrubbed or ctx_norm in BRIEFING_GUARD_CONTEXTS:
        await async_record_provenance(hass, _build_prov_record(text, speakers, delivered_ok))
    return delivered_ok
