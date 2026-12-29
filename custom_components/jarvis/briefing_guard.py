"""JARVIS — Deterministic briefing safety/grounding guards & provenance (#590, #868).

Kept as a leaf module (no dependency on ``briefing``, ``proactive_briefing``,
``summary``, or ``tts_helper``) so every announcement path — scheduled/manual
briefing, proactive briefing, conversation summary, and the final TTS/notify
delivery boundary — shares one guard pipeline and one provenance recorder
without circular or upward imports.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import importlib
import logging
import re
import sys
from typing import Any, Iterable

_LOGGER = logging.getLogger(__name__)

# ── Sentence splitting & bare-greeting detection ───────────────────────────────
# Never split on common English title abbreviations ("Mr. Stark.", "Dr. Lee.").
_SENTENCE_SPLIT_RE = re.compile(
    r"(?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bProf\.)(?<!\bSt\.)(?<=[.!?])\s+"
)

# Single-sentence bare greeting left over after all factual sentences were
# scrubbed (English + common European languages). Requires either no trailing
# words, a known bare honorific ("sir", "ma'am", ...), or a comma before a
# short name/title ("Good evening, Mr. Stark.") so genuine one-liners like
# "Good morning update." are never misclassified.
_GREETING_ONLY_RE = re.compile(
    r"(?i)^(?:"
    r"good\s+(?:morning|afternoon|evening|day)|still\s+awake|"
    r"hello|hi|hey|greetings|welcome\s+(?:home|back)|"
    r"guten\s+(?:morgen|tag|abend)|hallo|"
    r"bonjour|bonsoir|salut|"
    r"hola|buenos\s+d[ií]as|buenas\s+(?:tardes|noches)|"
    r"ciao|buongiorno|buonasera"
    r")(?:"
    r"\s+(?:sir|ma'am|madam|boss|chief|everyone)"
    r"|,\s*(?:(?:mr|mrs|ms|dr|prof|herr|frau|mme|m)\.\s+)?"
    r"[^\W\d_]+(?:\s+[^\W\d_]+){0,2}"
    r")?\s*[.!?]?$"
)

# ── False-security claim guard (#590) ────────────────────────────────────────
_FALSE_SECURITY_RE = re.compile(
    r"(?i)("
    r"perimeter[^.!?]*\bsecure"
    r"|\b(?:house|home|residence|property|place|estate|premises|building"
    r"|grounds|compound|apartment|flat)\b[^.!?]*\bsecure"
    r"|\b(?:all\s+)?(?:perimeter\s+)?sensors?\b[^.!?]*\bsecure\b"
    r"|\b(?:everything|all)\b[^.!?]*\b(?:secure|safe|locked\s+up)\b"
    r"|\b(?:all|the|your)\b[^.!?]*\b(?:doors?|windows?|entrances?|gates?)\b"
    r"[^.!?]*\b(?:are|is|'s)\b[^.!?]*\b(?:locked|secured)\b"
    r"|\bsecured\s+for\s+the\s+night\b"
    r"|\ball\s+clear\b"
    r")"
)

# ── Unconfirmed device-action claim guard (#590, #868) ───────────────────────
_ACTION_CORE = (
    r"(?:adjust|re-?rout|rout|illuminat|dimm?|brighten|preheat|warm|cool|"
    r"lock|unlock|secur|arm|disarm|activat|deactivat|enabl|disabl|engag|"
    r"disengag|queu|cue|resum|paus|lower|rais|clos|open|dispatch|set|shut|"
    r"turn(?:ed|ing)?\s+(?:on|off|up|down)|switch(?:ed|ing)?\s+(?:on|off))"
)
_FP_ACTION_VERB = _ACTION_CORE + r"(?:ed|ing|s|d)?"
_DEV_ACTION_VERB = _ACTION_CORE + r"(?:ed|d)?"

_UNCONFIRMED_ACTION_RE = re.compile(
    r"(?i)(?:"
    # First person, device-control verb immediately behind subject + connectives.
    r"\b(?:i|we)(?:['’]ve|\s+(?:have|had|then|also|just|already|recently"
    r"|now|proceeded\s+to|gone\s+ahead\s+and|taken\s+the\s+liberty\s+of))*"
    r"\s*" + _FP_ACTION_VERB + r"\b"
    r"|"
    # #868 (DB 303): unsolicited butler-action perimeter/security inspection
    # ("I've taken the liberty of checking the remaining perimeter sensors").
    # Narrowed to perimeter/sensor/security sweeps so benign phrasing like
    # "I've taken the liberty of summarizing your calendar" is preserved.
    r"\b(?:i|we)(?:['’]ve|\s+have)?\s+taken\s+the\s+liberty\s+of\s+"
    r"(?:check|inspect|verif|scan)(?:ing)?\b[^.!?]{0,45}"
    r"\b(?:perimeter|sensors?|security|alarms?|entrances?)\b"
    r"|"
    # Device subject in a completed/passive action frame.
    r"\b(?:the\s+)?(?:climate|thermostat|heating|cooling|lights?|lamps?|"
    r"blinds?|shades?|curtains?|awnings?|shutters?|music|playlist|audio|"
    r"speakers?|scenes?|controls?)\b[^.!?]*?\b(?:have|has|been|were|was)\b[^.!?]*?"
    + _DEV_ACTION_VERB + r"\b"
    r"|"
    # Perfect-passive actuation on physical openings ("doors/windows/gates have
    # been secured/locked/closed/armed"), deliberately excluding stative
    # security alerts like "has been unlocked since 2:15 am" / "has been
    # disarmed since 3 am" and clauses anchored by "since".
    r"\b(?:the\s+)?(?:doors?|windows?|gates?|garages?|locks?|alarms?)\b"
    r"[^.!?]{0,30}\b(?:have|has)\s+been\s+"
    r"(?:secured|locked|closed|armed|adjusted)\b(?![^.!?]{0,20}\bsince\b)"
    r")"
)

# ── Fix D (#868): precompiled grounded-fact validator patterns ───────────────
_INVENTED_SENSOR_CAT_RE = re.compile(
    r"(?i)\b(?:(?:non-?essential|auxiliary|remote)\s+)?"
    r"(?:mobile\s+)?(?P<cat>telemetry|tracking)\s+sensors?\b"
)

_NEG_UPKEEP_RE = re.compile(
    r"(?i)\b(?:no|none|zero|nothing|neither|not|don't|doesn't|aren't|isn't|"
    r"haven't|hasn't|without)\b[^.!?]{0,30}"
    r"\b(?:offline|unavailable|low\s+batter|updates?\s+(?:are\s+|is\s+)?"
    r"(?:pending|available)|pending\s+updates?|overdue|stale|failed)\b"
)
_UPKEEP_OFFLINE_RE = re.compile(
    r"(?i)(?:\b(?:sensors?|devices?|trackers?|nodes?|cameras?|thermostats?|"
    r"locks?|lights?)\b[^.!?]{0,40}\b(?:offline|unavailable)\b"
    r"|\b(?:offline|unavailable)\s+(?:sensors?|devices?|trackers?|nodes?|cameras?)\b)"
)
_UPKEEP_BATTERY_RE = re.compile(
    r"(?i)\b(?:low\s+batter(?:y|ies)|batter(?:y|ies)\s+(?:is|are)\s+low)\b"
)
_UPKEEP_UPDATES_RE = re.compile(
    r"(?i)(?:\bupdates?\s+(?:are\s+|is\s+)?pending\b|\bpending\s+updates?\b"
    r"|\b(?:software|system|firmware|ha|home\s+assistant|integration|add-?on)\s+"
    r"updates?\s+(?:are\s+|is\s+)?available\b)"
)
_UPKEEP_BACKUP_RE = re.compile(
    r"(?i)\bbackup\b[^.!?]{0,30}\b(?:overdue|stale|failed|missing)\b"
)
_CTX_OFFLINE_RE = re.compile(
    r"(?i)\b(?:offline|unavailable|disconnected|unreachable|lost\s+connection)\b"
)
_CTX_BATTERY_RE = re.compile(r"(?i)\bbatter(?:y|ies)\b")
_CTX_UPDATE_RE = re.compile(r"(?i)\bupdates?\b")
_CTX_BACKUP_RE = re.compile(r"(?i)\bbackups?\b")

_OPENING_STOPWORDS = frozenset({
    "the", "a", "an", "your", "my", "our", "this", "that", "one", "some",
    "remaining", "other", "another", "nearby", "currently", "still", "was",
    "is", "are", "were", "left", "been", "being", "also", "and", "or",
    "only", "notice", "appears", "seems", "looks", "like", "reported",
    "shows", "note", "while", "however", "meanwhile", "actually", "just",
    "simply", "someone", "brief", "small", "main",
})
_OPENING_NOUN_ALT = (
    r"garage\s+doors?|doors?|windows?|gates?|garages?|locks?|"
    r"awnings?|shutters?|skylights?|hatch(?:es)?"
)
_OPENING_NO_QUAL_LEAD = (
    r"the|your|our|my|a|an|that|this|is|are|was|were|has|have|had|"
    r"remains?|left|standing|open|ajar|unlatched|unlocked|unsecured|"
    r"only|notice|appears?|seems?|looks?|like|reported|shows?|note|"
    r"while|however|meanwhile|currently|actually|still|also|someone"
)
_NEG_OPENING_RE = re.compile(
    r"(?i)\b(?:no|none|nothing|neither|not|aren't|isn't|without)\b[^.!?]{0,30}"
    r"\b(?:open|ajar|unlatched|unlocked|unsecured)\b"
)
_WEATHER_WINDOW_IDIOM_RE = re.compile(
    r"(?i)\b(?:weather\s+window|window\s+of\s+(?:opportunity|time|clear))\b"
)
_OPENING_CLAIM_RE = re.compile(
    r"(?i)(?:^|[.!?,;:]\s+|\b(?:the|your|our|my|a|an|that|this)\s+)"
    r"(?P<qual>(?:(?!(?:" + _OPENING_NO_QUAL_LEAD + r")\b)[a-z]+\s+){0,2})"
    r"(?P<kind>" + _OPENING_NOUN_ALT + r")\b"
    r"[^.!?]{0,35}\b(?:is|are|was|were|remains?|left|standing)\b"
    r"[^.!?]{0,20}\b(?:open|ajar|unlatched|unlocked|unsecured)\b"
)
_OPENING_LEFT_CLAIM_RE = re.compile(
    r"(?i)\bleft\s+(?:(?:the|your|our|my|a|an)\s+)?"
    r"(?P<qual>(?:(?!(?:" + _OPENING_NO_QUAL_LEAD + r")\b)[a-z]+\s+){0,2})"
    r"(?P<kind>" + _OPENING_NOUN_ALT + r")\b"
    r"[^.!?]{0,15}\b(?:open|ajar|unlatched|unlocked|unsecured)\b"
)
_CTX_OPENING_LINE_RE = re.compile(r"(?i)\b(?:open|unlocked|ajar|unlatched)\b")
_CTX_OPENING_NOUN_RE = re.compile(
    r"(?i)\b(?:garage|doors?|windows?|gates?|locks?|awnings?|shutters?|skylights?|hatch(?:es)?)\b"
)

_NEG_DELIVERY_RE = re.compile(
    r"(?i)\b(?:no|none|zero|not|without|haven't|hasn't|aren't|isn't|"
    r"don't|doesn't)\b[^.!?]{0,30}"
    r"\b(?:packages?|parcels?|deliver(?:y|ies)|couriers?|shipments?)\b"
)
_SOFTWARE_PACKAGE_RE = re.compile(
    r"(?i)\b(?:(?:software|system|python|os|apt|pip|hacs|npm|node)\s+packages?|"
    r"packages?\s+updates?)\b"
)
_DELIVERY_CLAIM_RE = re.compile(
    r"(?i)\b(?:couriers?|packages?|parcels?|deliver(?:y|ies)|shipments?)\b"
)
_CTX_DELIVERY_RE = re.compile(
    r"(?i)\b(?:packages?|parcels?|deliver\w*|couriers?|shipments?|"
    r"ups|fedex|usps|dhl|amazon|postal|mailbox|mail\s+deliver\w*)\b"
)

_USUAL_ESTABLISHMENT_RE = re.compile(r"(?i)\busual\s+establishment\b")
_CTX_ESTABLISHMENT_RE = re.compile(r"(?i)\bestablishment\b")
_NEG_RESERVATION_RE = re.compile(
    r"(?i)(?:\b(?:no|none|zero|clear|free|empty|not|without|don't|doesn't|"
    r"aren't|isn't|haven't|hasn't)\b[^.!?]{0,30}"
    r"\b(?:reservations?|appointments?|meetings?|events?|schedule|calendar)\b"
    r"|\b(?:schedule|calendar)\s+(?:is|remains?)\s+(?:clear|free|empty)\b)"
)
_RESERVATION_CLAIM_RE = re.compile(
    r"(?i)\b(?:reservations?|table\s+(?:is\s+)?(?:booked|reserved|confirmed))\b"
)
_CTX_RESERVATION_RE = re.compile(
    r"(?i)\b(?:calendar|reserv\w*|dinner|lunch|restaurant|hotel|flight|"
    r"table\s+(?:for|at|booked|reserved))\b"
)
_APPOINTMENT_CLAIM_RE = re.compile(
    r"(?i)\b(?P<appt>appointments?|meetings?|dentist|doctor|conference)\b"
)
_CTX_CALENDAR_RE = re.compile(r"(?i)\bcalendar\b")

_NEG_MESSAGE_RE = re.compile(
    r"(?i)\b(?:no|none|zero|not|without|don't|doesn't|aren't|isn't|"
    r"haven't|hasn't)\b[^.!?]{0,30}"
    r"\b(?:unread|new|missed)?\s*(?:emails?|messages?|voicemails?|texts?|calls?)\b"
)
_MESSAGE_CLAIM_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:unread|new|received|incoming)\s+(?:emails?|messages?|voicemails?|texts?)"
    r"|missed\s+calls?"
    r"|you\s+have\s+(?:a|an|\d+)\s+(?:emails?|messages?|voicemails?|texts?)"
    r"|(?:an?\s+)?(?:email|message|voicemail)\s+(?:arrived|from|is\s+waiting|waiting)"
    r")\b"
)
_CTX_MESSAGE_RE = re.compile(
    r"(?i)\b(?:messages?|emails?|voicemails?|sms|texts?|"
    r"missed\s+calls?|phone\s+calls?|inbox|caller)\b"
)

_PLAYLIST_CLAIM_RE = re.compile(
    r"(?i)(?:\b(?:usual|preferred|favou?rite|evening|morning|arrival)\s+"
    r"(?:evening\s+|morning\s+)?playlist\b"
    r"|\b(?:queue|cue|play|start|route)\b[^.!?]{0,30}\bplaylist\b)"
)
_CTX_PLAYLIST_RE = re.compile(
    r"(?i)\b(?:playlists?|music|spotify|sonos|media_player|album|songs?|tracks?|radio)\b"
)
_AWNING_CLAIM_RE = re.compile(r"(?i)\bawnings?\b")
_CTX_AWNING_RE = re.compile(r"(?i)\bawnings?\b")
_INDOOR_CLIMATE_RE = re.compile(
    r"(?i)\b(?:climate\s+controls?|thermostats?|hvac|"
    r"(?!(?:the|global|local|outdoor|outside|economic|political)\s+)"
    r"(?:[a-z]+\s+){1,2}climate)\b"
)
_CTX_CLIMATE_RE = re.compile(
    r"(?i)\b(?:climate|thermostats?|hvac|heating|cooling|heat\s+pump|"
    r"furnace|boiler|air\s+condition\w*|heizung|klima\w*|radiator|chauffage)\b"
)

_PERSON_ARRIVAL_RE = re.compile(
    r"\b(?P<name>[A-Z][a-z]{2,})\s+"
    r"(?:has\s+|just\s+|recently\s+|already\s+)?"
    r"(?:arrived(?:\s+home)?|returned(?:\s+home)?|got\s+home|came\s+home|"
    r"left\s+(?:home|the\s+house)|departed(?:\s+home)?)\b"
)
_NON_PERSON_SUBJECTS = frozenset({
    "the", "your", "our", "this", "that", "someone", "everyone", "anybody",
    "nobody", "no", "all", "weather", "rain", "storm", "snow", "package",
    "parcel", "courier", "delivery", "mail", "guest", "guests", "visitor",
    "visitors", "spring", "summer", "autumn", "winter", "morning", "evening",
    "night", "today", "yesterday", "tomorrow", "good", "welcome", "sir",
    "madam", "she", "they", "who",
})


# ── Helpers ──────────────────────────────────────────────────────────────────
def coerce_str_tuple(value: Any) -> tuple[str, ...]:
    """Coerce ``None``, a bare ``str``, or an iterable into a ``tuple[str, ...]``.

    Prevents bare strings from iterating character-by-character when callers
    pass a single string for ``context_lines``, ``targets``, ``scrub_reasons``,
    or ``executed_actions``.
    """
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value else ()
    if isinstance(value, Iterable):
        return tuple(str(x) for x in value if x is not None and str(x) != "")
    return (str(value),)


def _sanitize_log_token(value: Any, max_len: int = 64) -> str:
    """Strip CR/LF control characters before interpolating into log lines."""
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()[:max_len]


def _split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT_RE.split((text or "").strip()) if s.strip()]


def _normalize_opening_kind(raw_kind: str) -> str:
    k = " ".join(raw_kind.lower().split())
    if k.startswith("garage"):
        return "garage"
    if k == "hatches":
        return "hatch"
    if k.endswith("s"):
        return k[:-1]
    return k


def _has_word(haystack: str, word: str) -> bool:
    return bool(re.search(rf"(?i)\b{re.escape(word)}\b", haystack))


# ── Core scrubbers ───────────────────────────────────────────────────────────
def _scrub_false_security_claims(text: str, has_open: bool) -> str:
    """Safety guard (#590): when gathered facts show something open/unlocked,
    drop any sentence falsely asserting the home is fully secure."""
    if not text or not has_open:
        return text
    kept = [s for s in _split_sentences(text) if not _FALSE_SECURITY_RE.search(s)]
    return " ".join(kept).strip()


def _scrub_unconfirmed_action_claims(text: str) -> str:
    """Safety guard (#590, #868): drop sentences claiming JARVIS performed a
    device action during a read-only briefing."""
    if not text:
        return text
    kept = [s for s in _split_sentences(text) if not _UNCONFIRMED_ACTION_RE.search(s)]
    return " ".join(kept).strip()


def _is_greeting_only(text: str) -> bool:
    """True when scrubbing left only a bare greeting with no factual content."""
    s = (text or "").strip()
    if not s:
        return True
    sents = _split_sentences(s)
    if len(sents) > 1:
        return False
    return bool(_GREETING_ONLY_RE.match(s))


# ── Fix D domain validators ──────────────────────────────────────────────────
def _check_invented_sensor_category(sent: str, ctx: str) -> str | None:
    m = _INVENTED_SENSOR_CAT_RE.search(sent)
    if m and not _has_word(ctx, m.group("cat")):
        return "invented_sensor_category"
    return None


def _check_ungrounded_upkeep(sent: str, ctx: str) -> str | None:
    if _NEG_UPKEEP_RE.search(sent):
        return None
    if _UPKEEP_OFFLINE_RE.search(sent) and not _CTX_OFFLINE_RE.search(ctx):
        return "ungrounded_upkeep_status"
    if _UPKEEP_BATTERY_RE.search(sent) and not _CTX_BATTERY_RE.search(ctx):
        return "ungrounded_upkeep_status"
    if _UPKEEP_UPDATES_RE.search(sent) and not _CTX_UPDATE_RE.search(ctx):
        return "ungrounded_upkeep_status"
    if _UPKEEP_BACKUP_RE.search(sent) and not _CTX_BACKUP_RE.search(ctx):
        return "ungrounded_upkeep_status"
    return None


def _opening_grounded_in_lines(
    core_token: str,
    qual_words: list[str],
    ctx_lines: tuple[str, ...],
) -> bool:
    """Verify an opening claim against individual context lines so unrelated
    entities ("Kitchen Kettle" + "Bedroom Window is open") cannot cross-match."""
    for raw_line in ctx_lines:
        line = raw_line.lower()
        has_core = _has_word(line, core_token) or _has_word(line, core_token + "s")
        if has_core:
            if not qual_words or any(_has_word(line, q) for q in qual_words):
                return True
        # Paraphrase tolerance: "Front Entrance is open" satisfies "The front
        # door is open" ONLY when the open line has all qualifier words and
        # does not explicitly name a different opening noun.
        if (
            qual_words
            and _CTX_OPENING_LINE_RE.search(line)
            and all(_has_word(line, q) for q in qual_words)
            and not _CTX_OPENING_NOUN_RE.search(line)
        ):
            return True
    return False


def _check_ungrounded_opening(
    sent: str,
    ctx_lines: tuple[str, ...],
) -> str | None:
    if _NEG_OPENING_RE.search(sent) or _WEATHER_WINDOW_IDIOM_RE.search(sent):
        return None
    for pattern in (_OPENING_CLAIM_RE, _OPENING_LEFT_CLAIM_RE):
        for m in pattern.finditer(sent):
            core_token = _normalize_opening_kind(m.group("kind"))
            qual_words = [
                w for w in m.group("qual").lower().split()
                if w not in _OPENING_STOPWORDS and len(w) > 2
            ]
            if not _opening_grounded_in_lines(core_token, qual_words, ctx_lines):
                return "ungrounded_opening"
    return None


def _check_ungrounded_delivery(sent: str, ctx: str) -> str | None:
    if _NEG_DELIVERY_RE.search(sent) or _SOFTWARE_PACKAGE_RE.search(sent):
        return None
    if _DELIVERY_CLAIM_RE.search(sent) and not _CTX_DELIVERY_RE.search(ctx):
        return "ungrounded_delivery"
    return None


def _check_ungrounded_reservation_or_message(sent: str, ctx: str) -> str | None:
    if _USUAL_ESTABLISHMENT_RE.search(sent) and not _CTX_ESTABLISHMENT_RE.search(ctx):
        return "ungrounded_reservation"
    if not _NEG_RESERVATION_RE.search(sent):
        if _RESERVATION_CLAIM_RE.search(sent) and not _CTX_RESERVATION_RE.search(ctx):
            return "ungrounded_reservation"
        appt_m = _APPOINTMENT_CLAIM_RE.search(sent)
        if appt_m:
            base = appt_m.group("appt").lower().rstrip("s")
            if not _CTX_CALENDAR_RE.search(ctx) and not re.search(
                rf"(?i)\b{re.escape(base)}\w*\b", ctx
            ):
                return "ungrounded_reservation"
    if not _NEG_MESSAGE_RE.search(sent):
        if _MESSAGE_CLAIM_RE.search(sent) and not _CTX_MESSAGE_RE.search(ctx):
            return "ungrounded_message"
    return None


def _check_ungrounded_media_or_device(sent: str, ctx: str) -> str | None:
    if _PLAYLIST_CLAIM_RE.search(sent) and not _CTX_PLAYLIST_RE.search(ctx):
        return "ungrounded_playlist"
    if _AWNING_CLAIM_RE.search(sent) and not _CTX_AWNING_RE.search(ctx):
        return "ungrounded_device"
    if _INDOOR_CLIMATE_RE.search(sent) and not _CTX_CLIMATE_RE.search(ctx):
        return "ungrounded_device"
    return None


def _check_ungrounded_person(sent: str, ctx: str) -> str | None:
    for m in _PERSON_ARRIVAL_RE.finditer(sent):
        name = m.group("name").lower()
        if name in _NON_PERSON_SUBJECTS:
            continue
        if not _has_word(ctx, name):
            return "ungrounded_person"
    return None


def _scrub_ungrounded_claims(
    text: str,
    context_lines: list[str] | tuple[str, ...] | None = None,
) -> tuple[str, list[str]]:
    """Fix D (#868): deterministic grounded-fact validator for high-risk named
    claim categories absent from the gathered briefing context.

    Targets the concrete hallucination families documented in #868 (DB IDs
    300/303/308/309/314) while preserving grounded facts, negations, neutral
    status lines, and non-English briefings.
    Returns ``(scrubbed_text, list_of_triggered_rule_names)``.
    """
    if not text:
        return text, []

    ctx_lines = coerce_str_tuple(context_lines)
    ctx = "\n".join(ctx_lines).lower()
    kept: list[str] = []
    reasons: list[str] = []

    for sent in _split_sentences(text):
        drop_reason = (
            _check_invented_sensor_category(sent, ctx)
            or _check_ungrounded_upkeep(sent, ctx)
            or _check_ungrounded_opening(sent, ctx_lines)
            or _check_ungrounded_delivery(sent, ctx)
            or _check_ungrounded_reservation_or_message(sent, ctx)
            or _check_ungrounded_media_or_device(sent, ctx)
            or _check_ungrounded_person(sent, ctx)
        )
        if drop_reason is not None:
            if drop_reason not in reasons:
                reasons.append(drop_reason)
        else:
            kept.append(sent)

    return " ".join(kept).strip(), reasons


def _apply_briefing_guards(
    text: str,
    context_lines: list[str] | tuple[str, ...] | None,
    has_open: bool,
) -> tuple[str, list[str]]:
    """Run all deterministic briefing safety & grounding guards in order (#590, #868).

    Returns ``(safe_text, reasons)``. If at least one sentence was dropped and
    the remainder is empty or a bare greeting only, returns ``("", reasons)``
    so callers substitute a fact-only fallback or fail closed.
    """
    if not text:
        return "", []
    reasons: list[str] = []
    cur = text

    after_sec = _scrub_false_security_claims(cur, bool(has_open))
    if after_sec != cur:
        reasons.append("false_security")
        cur = after_sec

    if cur:
        after_act = _scrub_unconfirmed_action_claims(cur)
        if after_act != cur:
            reasons.append("unconfirmed_action")
            cur = after_act

    if cur:
        after_gr, gr_reasons = _scrub_ungrounded_claims(cur, context_lines)
        for r in gr_reasons:
            if r not in reasons:
                reasons.append(r)
        cur = after_gr

    if reasons and (not cur or _is_greeting_only(cur)):
        if cur:
            reasons.append("greeting_only_after_scrub")
        return "", reasons
    return cur, reasons


def guard_briefing_delivery(
    text: str,
    context_lines: list[str] | tuple[str, ...] | None = None,
    has_open: bool = False,
    *,
    fallback_text: str = "",
    is_fallback: bool = False,
) -> tuple[str, list[str], bool]:
    """Final delivery-boundary guard for TTS and push briefings (#868 Fix C).

    - Deterministic fact-only fallbacks (``is_fallback=True`` matching
      ``fallback_text``) bypass LLM-prose scrubbing so factual event history
      lines are never stripped.
    - When ``context_lines`` is provided, runs the full guard pipeline
      (false-security + unconfirmed-action + Fix D grounded-fact validator).
    - When ``context_lines`` is omitted (e.g. direct caller on
      ``async_announce(..., context="briefing")`` or ``_push_to_phone``), runs
      context-independent guards (false-security + unconfirmed-action +
      invented-sensor-category + bare-greeting cleanup).
    - Always fails closed: if scrubbing empties the text and no
      ``fallback_text`` is available, returns ``("", reasons, True)``.

    Returns ``(final_text, added_reasons, was_modified)``.
    """
    if not text:
        return "", [], False
    if is_fallback and fallback_text and text == fallback_text:
        return text, [], False

    before = text
    reasons: list[str] = []

    if context_lines is not None:
        guarded, reasons = _apply_briefing_guards(text, context_lines, has_open)
    else:
        cur = _scrub_false_security_claims(text, bool(has_open))
        if cur != text:
            reasons.append("false_security")
        if cur:
            after_act = _scrub_unconfirmed_action_claims(cur)
            if after_act != cur:
                reasons.append("unconfirmed_action")
            cur = after_act
        if cur:
            kept: list[str] = []
            for sent in _split_sentences(cur):
                inv = _check_invented_sensor_category(sent, "")
                if inv:
                    if inv not in reasons:
                        reasons.append(inv)
                else:
                    kept.append(sent)
            cur = " ".join(kept).strip()
        if reasons and (not cur or _is_greeting_only(cur)):
            if cur:
                reasons.append("greeting_only_after_scrub")
            cur = ""
        guarded = cur

    modified = (guarded != before) or bool(reasons)
    if not guarded:
        fb = (fallback_text or "").strip()
        if fb:
            reasons.append("fallback_used")
            return fb, reasons, True
        return "", reasons, True
    return guarded, reasons, modified


# ── Unified provenance record & persistence (#868 Fix C) ─────────────────────
@dataclass(frozen=True)
class AnnouncementProvenance:
    """Immutable provenance record for a spoken, pushed, or stored briefing."""

    context: str
    subsystem: str
    trigger: str
    context_lines: tuple[str, ...]
    raw_text: str
    final_text: str
    scrubbed: bool
    scrub_reasons: tuple[str, ...]
    delivery_channel: str
    tts_entity: str
    targets: tuple[str, ...]
    executed_actions: tuple[str, ...]
    delivered: bool


def _resolve_database_module():
    """Return the loaded database module without pinning package attributes.

    In unit tests under the synthetic ``jc`` package, returns ``jc.database``
    ONLY when a test has loaded it (avoiding ambient SQLite writes to shared
    temp dirs and preventing ``jc.database`` attribute pinning). In Home
    Assistant production, imports ``custom_components.jarvis.database`` lazily
    if needed.
    """
    pkg = __package__ or ""
    key = f"{pkg}.database" if pkg else "database"
    mod = sys.modules.get(key)
    if mod is None and pkg and pkg != "jc":
        mod = importlib.import_module(key)
    return mod


async def async_record_provenance(hass, record: AnnouncementProvenance) -> None:
    """Emit structured provenance log and persist to ``announcement_provenance``
    on the executor thread (best-effort, never breaks announcement delivery)."""
    _LOGGER.info(
        "JARVIS announce: subsystem=%s trigger=%s context=%s channel=%s "
        "tts=%s targets=%d scrubbed=%s reasons=%s delivered=%s len=%d",
        _sanitize_log_token(record.subsystem),
        _sanitize_log_token(record.trigger),
        _sanitize_log_token(record.context),
        _sanitize_log_token(record.delivery_channel, 32),
        _sanitize_log_token(record.tts_entity, 128),
        len(record.targets),
        record.scrubbed,
        ",".join(_sanitize_log_token(r, 48) for r in record.scrub_reasons) or "none",
        record.delivered,
        len(record.final_text),
    )
    try:
        db_mod = _resolve_database_module()
        save_fn = getattr(db_mod, "save_announcement_provenance", None)
        if not callable(save_fn):
            return
        exec_fn = getattr(hass, "async_add_executor_job", None)
        if not callable(exec_fn):
            return
        job = partial(
            save_fn,
            context=record.context,
            subsystem=record.subsystem,
            trigger=record.trigger,
            context_lines=list(record.context_lines),
            raw_text=record.raw_text,
            final_text=record.final_text,
            scrubbed=record.scrubbed,
            scrub_reasons=list(record.scrub_reasons),
            delivery_channel=record.delivery_channel,
            tts_entity=record.tts_entity,
            targets=list(record.targets),
            executed_actions=list(record.executed_actions),
            delivered=record.delivered,
        )
        await exec_fn(job)
    except Exception as exc:
        _LOGGER.debug("JARVIS announce provenance persist skipped: %s", exc)
