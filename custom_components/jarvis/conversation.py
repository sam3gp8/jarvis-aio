"""JARVIS conversation agent — provider-agnostic via LLMProvider interface."""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.components.conversation import ConversationEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent, llm
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ALL_SPEAKERS_VALUE,
    CONF_BROADCAST_SPEAKERS,
    CONF_CAST_ANNOUNCE,
    CONF_CAST_SPEAKERS,
    CONF_DIRECTIVE,
    CONF_DIRECTIVE_PRESET,
    CONF_HONORIFIC,
    CONF_MODEL,
    CONF_REPLY_SPEAKERS,
    CONF_ROOM_ROUTING,
    CONF_TTS_ENGINE,
    CONF_USE_HASS_API,
    CONF_EXTRA_LLM_APIS,
    CONF_VOICE_SATELLITES,
    DEFAULT_DIRECTIVE_PRESET,
    DEFAULT_HONORIFIC,
    DEFAULT_MODEL,
    DEFAULT_ROOM_ROUTING,
    DEFAULT_TTS_ENGINE,
    DOMAIN,
    JARVIS_PERSONA,
    get_directive,
)
from .audio_routing import reply_targets
from .database import save_message
from .llm_provider import create_provider
from .presence import presence_context_string
from .tts_helper import resolve_tts_entity, async_announce, reply_tts_for_language


# ── Multi-wake dedup ────────────────────────────────────────────────────────
# When multiple satellites hear "Hey Jarvis" simultaneously, HA fires
# separate pipelines for each. This dedup ensures only the FIRST pipeline
# actually processes the request and routes audio. Subsequent duplicates
# within the window get a silent cached response (no duplicate TTS).

_DEDUP_WINDOW = 4.0  # seconds — covers STT variance between satellites
_dedup_cache: dict[str, tuple[float, str | None, str | None]] = {}
# key = normalized text, value = (timestamp, response_text_or_None, winning_device_id)


def _dedup_key(text: str) -> str:
    """Normalize text for dedup comparison."""
    return text.lower().strip().rstrip(".,!?")


def _check_and_claim_dedup(text: str, device_id: str | None) -> tuple[bool, str | None]:
    """
    Check if this is a duplicate wake-up AND claim the slot if not.

    Returns (is_duplicate, cached_response_or_None).
    If is_duplicate is True, caller should return a silent response without
    processing or routing audio again.
    """
    key = _dedup_key(text)
    now = time.time()

    # Clean old entries
    stale = [k for k, (ts, _, _) in _dedup_cache.items() if now - ts > _DEDUP_WINDOW * 2]
    for k in stale:
        _dedup_cache.pop(k, None)

    if key in _dedup_cache:
        ts, cached_resp, winning_device = _dedup_cache[key]
        if now - ts < _DEDUP_WINDOW and device_id != winning_device:
            # Another device already claimed this text
            return True, cached_resp

    # Claim the slot — first pipeline to arrive wins
    _dedup_cache[key] = (now, None, device_id)
    return False, None


def _record_dedup_response(text: str, response: str) -> None:
    """Update the cached response after processing completes."""
    key = _dedup_key(text)
    if key in _dedup_cache:
        ts, _, device_id = _dedup_cache[key]
        _dedup_cache[key] = (ts, response, device_id)

try:
    from .recognition import recognition_context_string
    _RECOGNITION_CTX = True
except ImportError:
    _RECOGNITION_CTX = False

_LOGGER = logging.getLogger(__name__)

MAX_HISTORY  = 20   # messages kept in per-conversation context window
MAX_ITERS    = 8    # max agentic tool-call iterations per request
from .paths import config_path_str

PERSONA_FILE = config_path_str("jarvis_persona.txt")

# Module-level persona cache. Loaded lazily via executor to avoid blocking
# the event loop with file I/O on every conversation turn. Invalidated
# automatically when the file's mtime changes.
_persona_cache: dict = {"mtime": 0.0, "text": None, "checked": 0.0}
_PERSONA_MTIME_TTL = 30.0  # re-stat at most every 30s


_COMMAND_VERBS = {
    "turn", "set", "lock", "unlock", "open", "close", "shut", "dim", "brighten",
    "arm", "disarm", "activate", "run", "play", "pause", "stop", "mute", "unmute",
    "increase", "decrease", "switch", "enable", "disable", "start", "resume",
    "lower", "raise", "toggle", "cancel", "snooze", "remind", "ignore",
    "tell", "show", "give", "list", "check", "read", "announce", "make",
    # #554: other supported languages' leading imperatives. The gate was
    # English-only, so during media (strict mode) a real command in another
    # language — "Mach LED aus" — carried no positive signal and was dropped as
    # ambient. Checked as the FIRST word, like the English set, so it stays
    # bounded; mirrors the local engine's own localized command verbs (#511).
    # German
    "schalte", "schalt", "mach", "mache", "stelle", "stell", "dimme", "dimm",
    "öffne", "schließe", "schließ", "verriegele", "entriegele", "starte",
    "aktiviere", "deaktiviere", "spiele", "pausiere", "zeige",
    # French
    "allume", "éteins", "ouvre", "ferme", "active", "désactive", "joue",
    "verrouille", "déverrouille", "règle",
    # Spanish
    "enciende", "apaga", "abre", "cierra", "activa", "desactiva", "reproduce",
    "bloquea", "pon",
    # Italian
    "accendi", "spegni", "apri", "chiudi", "attiva", "disattiva", "suona",
    "blocca", "metti",
    # #865: #554 added device-CONTROL verbs but not the REQUEST/INFO imperatives
    # people use to ask for a briefing/status (the English set already has
    # tell/show/give/list/check/read/announce/remind/ignore). Without their
    # localized forms, a real request in another language carried no positive
    # signal and was dropped by the STRICT gate (media nearby / quiet hours) as
    # ambient — the reported "Gib mir … einen Briefing" / "Ignoriere die Uhrzeit".
    # First-word only, like the rest of the set, so it stays bounded.
    # German request/info
    "gib", "ignoriere", "ignorier", "sag", "sage", "erzähle", "erzähl",
    "zeig", "lies", "lese", "nenne", "nenn", "liste", "prüfe", "prüf",
    "checke", "erinnere", "erinner", "wecke", "weck", "beende", "spiel",
    "setze", "setz", "hol", "hole", "suche", "such", "finde", "melde",
    "berichte", "fasse", "fass", "überprüfe", "gib's",
    # French request/info (incl. common enclitic-pronoun imperatives)
    "donne", "donne-moi", "dis", "dis-moi", "montre", "montre-moi", "liste",
    "vérifie", "lis", "rappelle", "raconte", "raconte-moi", "cherche", "trouve",
    # Spanish request/info (incl. enclitic forms)
    "da", "dame", "di", "dime", "muestra", "muéstrame", "lista", "comprueba",
    "revisa", "lee", "recuerda", "recuérdame", "cuenta", "cuéntame", "busca",
    "encuentra", "ignora", "informa",
    # Italian request/info (incl. enclitic forms)
    "dai", "dammi", "dimmi", "mostra", "mostrami", "elenca", "controlla",
    "verifica", "leggi", "ricorda", "ricordami", "racconta", "raccontami",
    "cerca", "trova", "fammi",
}
_QUESTION_STARTS = {
    "what", "what's", "whats", "when", "when's", "where", "where's", "who",
    "who's", "why", "how", "how's", "is", "are", "can", "could", "would",
    "should", "do", "does", "did", "will", "whose", "which",
    # #865: localized question words so a genuine non-English question (e.g.
    # "Wie ist der Zustand des Hauses?") still passes the STRICT gate. First
    # word only, like the English set.
    # German
    "was", "wann", "wo", "wer", "warum", "wieso", "weshalb", "wie", "ist",
    "sind", "war", "kann", "kannst", "könnt", "könnte", "könntest", "soll",
    "sollst", "sollte", "wird", "wirst", "würde", "würdest", "hast", "habt",
    "hat", "gibt", "welche", "welcher", "welches", "wen", "wem",
    # French
    "que", "quoi", "quand", "où", "qui", "pourquoi", "comment", "quel",
    "quelle", "quels", "quelles", "combien", "est", "sont", "peux", "peut",
    "pourrais", "dois",
    # Spanish
    "qué", "cuándo", "dónde", "quién", "cómo", "cuál", "cuáles", "cuánto",
    "cuánta", "cuántos", "está", "están", "puedes", "puede", "hay",
    # Italian
    "che", "cosa", "quando", "dove", "chi", "perché", "come", "quale",
    "quali", "quanto", "qual", "è", "sono", "puoi", "può",
}
# Device/control nouns that signal a genuine home command. Deliberately EXCLUDES
# bare room names (basement, kitchen…) — those appear in ambient speech too, and
# a real room command almost always also carries a device or action word.
_DOMAIN_KEYWORDS = {
    "light", "lights", "lamp", "lamps", "door", "doors", "lock", "locks",
    "window", "windows", "thermostat", "temperature", "heat", "heating",
    "cooling", "alarm", "scene", "fan", "blinds", "shades", "cover", "curtains",
    "volume", "plug", "outlet", "sensor", "camera", "climate", "brightness",
    "weather", "sump", "dehumidifier", "washer", "dryer", "thermostat",
    # #865: localized device/control nouns (parity with the English set) so a
    # non-English command that names a device anywhere in the sentence passes
    # the STRICT gate, matching how the English nouns already behave.
    # German
    "licht", "lichter", "lampe", "lampen", "tür", "türen", "fenster",
    "schloss", "schlösser", "heizung", "temperatur", "klima", "alarm",
    "kamera", "kameras", "rollladen", "rollläden", "jalousie", "jalousien",
    "steckdose", "steckdosen", "lüfter", "ventilator", "szene", "szenen",
    "wetter", "helligkeit", "lautstärke", "thermostat",
    # French
    "lumière", "lumières", "lampe", "porte", "portes", "fenêtre", "fenêtres",
    "serrure", "chauffage", "température", "climatisation", "alarme", "caméra",
    "volet", "volets", "store", "stores", "prise", "ventilateur", "scène",
    "météo", "luminosité",
    # Spanish
    "luz", "luces", "lámpara", "puerta", "puertas", "ventana", "ventanas",
    "cerradura", "calefacción", "temperatura", "clima", "alarma", "cámara",
    "persiana", "persianas", "enchufe", "ventilador", "escena", "tiempo",
    "brillo", "volumen",
    # Italian
    "luce", "luci", "lampada", "porta", "porte", "finestra", "finestre",
    "serratura", "riscaldamento", "temperatura", "allarme", "telecamera",
    "tapparella", "tapparelle", "presa", "ventilatore", "scena", "meteo",
    "luminosità",
}
_FILLER = {
    # Pure discourse markers / sentence fragments that are NEVER a valid
    # standalone instruction or answer. Deliberately EXCLUDES greetings (hi,
    # hello), affirmatives/negatives (yes, no, sure, okay) and acknowledgments
    # (thanks) — those are real inputs (greeting handler, yes/no answers) and
    # must pass the gate.
    "so", "um", "uh", "hmm", "oh", "mean", "like", "know", "and", "but",
    "wait", "well", "anyway", "actually", "i", "me", "you", "we", "they",
    "it", "that", "this", "there", "here",
}


# Unambiguous "stop / cancel / be quiet" tokens across the supported languages.
# A command built from these is a barge-in: the user wants JARVIS, or whatever is
# playing, to stop NOW. Deliberately narrow — only words that read as a stop/
# cancel/silence intent on their own, never generic ones like German "aus" (off)
# or Spanish "para" (also "for"), which appear in ordinary commands and ambient
# speech. Used by :func:`_is_stop_command` as an any-position signal, bounded to a
# short utterance so a long sentence that merely contains "stop" isn't force-passed.
_STOP_TOKENS = {
    # English
    "stop", "cancel", "halt", "abort", "enough", "quiet", "silence", "shush",
    # German
    "stopp", "ruhe", "schluss", "abbrechen",
    # French
    "arrête", "arretez", "arrêtez", "chut", "assez",
    # Spanish
    "basta", "silencio", "cállate", "callate",
    # Italian
    "ferma", "fermati", "zitto", "silenzio",
}


def _is_stop_command(text: str) -> bool:
    """A short utterance that reads as a stop / cancel / be-quiet barge-in.

    "stop"/"halt" are already first-word command verbs, so the point of this is to
    catch a stop token that is NOT the first word — "musik stop", "please stop",
    "ok jarvis stop" — which the first-word check misses. During media playback the
    relevance gate runs STRICT and drops anything carrying no positive signal, so
    "MUSIK STOP!" shouted over a playing speaker was being binned as ambient (#717).
    A stop command must always win over that gate.

    Bounded to <=4 words so a long ambient/TV sentence that merely contains the
    word "stop" ("…he just wouldn't stop talking…") is NOT force-passed; a genuine
    barge-in is short. Returns True = treat as addressed to JARVIS."""
    t = (text or "").strip().lower()
    if not t:
        return False
    words = [w.strip(".,!?¡¿;:'\"") for w in t.split()]
    words = [w for w in words if w]
    if not words or len(words) > 4:
        return False
    return any(w in _STOP_TOKENS for w in words)


def _is_addressed_to_jarvis(text: str, strict: bool = False) -> bool:
    """
    Relevance gate: does this utterance look like it's actually addressed to
    JARVIS (a command or question), versus ambient speech a satellite happened
    to transcribe — TV dialogue, background conversation, sentence fragments?

    Tuned for HIGH PRECISION on the PASS side: it never drops anything carrying
    a command verb, a question word, a device keyword, or the name "Jarvis", so
    a real instruction is never rejected. It only filters input that has NONE of
    those signals and clearly reads as filler or a stray fragment. The PRIMARY
    defense against TV noise is wake-word gating on the satellite; this is a
    backstop for whatever slips through. Returns True = process, False = ignore.

    ``strict`` tightens the default: when media is playing near the satellite
    (so ambient speech is almost certainly the TV/movie), input that carried no
    positive signal is REJECTED rather than passed.
    """
    t = (text or "").strip().lower()
    if not t:
        return False
    words = t.split()

    # ── Positive signals — any one means: definitely process ──
    if "jarvis" in words:
        return True
    if _is_stop_command(t):
        return True          # barge-in: "stop"/"musik stop"/"be quiet" always wins
    if words[0].strip(".,!?") in _COMMAND_VERBS:
        return True          # imperative — also protects compound commands
    if words[0].strip(".,!?") in _QUESTION_STARTS:
        return True          # a question — including multi-part ones
    if any(w.strip(".,!?") in _DOMAIN_KEYWORDS for w in words):
        return True          # mentions a device/control noun

    # ── No command signal at all. Reject obvious non-commands. ──
    # Bare interjection / filler ("So", "Yeah", "I mean", "Wait but")
    if len(words) <= 3 and all(w.strip(".,!?'") in _FILLER for w in words):
        return False
    # Rambling narrative with no command structure (TV dialogue tends to span
    # multiple clauses). This is a TV/movie filter, so it only fires in STRICT
    # mode (media actually playing nearby). In a quiet room a multi-sentence
    # utterance with no command word is far more likely to be a genuine
    # conversational instruction or correction — e.g. "that wasn't a question.
    # it was a correction. please look again" — than ambient noise, so it is
    # NOT dropped: that matches this gate's stated bias (better to occasionally
    # answer ambient speech than to drop a real request), with wake-word gating
    # and multi-wake dedup as the primary defenses. (In strict mode the trailing
    # ``return not strict`` already drops everything that reaches it, so this
    # only ever changed the quiet-room outcome anyway.)
    if strict:
        sentence_breaks = t.count(".") + t.count("?") + t.count("!")
        if sentence_breaks >= 2 and len(words) >= 8:
            return False

    # Default: PASS in a quiet room (better to occasionally answer ambient
    # speech than to drop a real request). But when media is playing nearby
    # (strict), the ambient source is almost certainly the TV/movie, so anything
    # that reached here without a positive signal is dropped.
    return not strict


def _is_connectivity_failure(text: str) -> bool:
    """
    Detect the sentinel strings run_agent returns when ALL providers fail.

    run_agent never raises on network failure — it returns an apologetic
    string. We match on the stable phrase fragments so a real LLM answer
    that happens to mention connectivity isn't misclassified (those sentinels
    always pair 'reasoning systems' with a connectivity phrase).
    """
    if not text:
        return True
    t = text.lower()
    return "reasoning systems" in t and (
        "connecting to" in t or "connectivity issues" in t
    )


def _sync_load_persona() -> tuple[float, str | None]:
    """Synchronous persona file read. Must be called from an executor thread."""
    try:
        if os.path.exists(PERSONA_FILE):
            mtime = os.path.getmtime(PERSONA_FILE)
            with open(PERSONA_FILE) as f:
                text = f.read().strip() or None
            return mtime, text
    except OSError:
        pass
    return 0.0, None


async def _ensure_persona_loaded(hass: HomeAssistant) -> None:
    """Check & refresh the persona cache if needed. Called from async context."""
    import time as _time
    now = _time.time()
    # Rate-limit mtime checks so we don't stat every turn
    if (now - _persona_cache["checked"]) < _PERSONA_MTIME_TTL and _persona_cache["text"] is not None:
        return
    _persona_cache["checked"] = now
    mtime, text = await hass.async_add_executor_job(_sync_load_persona)
    if mtime != _persona_cache["mtime"] or _persona_cache["text"] is None:
        _persona_cache["mtime"] = mtime
        _persona_cache["text"] = text


_FALLBACKS = [
    "Technical difficulties, {honorific}. Even I have them occasionally. Please try again.",
    "I appear to be having connectivity issues, {honorific}. Bear with me.",
    "Something is interfering with my systems, {honorific}. One moment.",
]


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    shared = hass.data.get(DOMAIN, {}).get(config_entry.entry_id, {})
    client = shared.get("client")
    if client is None:
        # Fallback — the shared client is normally created in the integration's
        # async_setup_entry; only unusual setup orders land here. Resolving the
        # configuration and the API key both touch disk, so do it from this async
        # caller (executor-backed) instead of the entity constructor.
        from . import ha_secrets as _hs
        from . import jarvis_config as _jc
        from .const import resolve_provider_base_url

        effective = await hass.async_add_executor_job(
            _jc.effective_config, config_entry
        )
        provider_name = effective.get("llm_provider", "groq")
        base_url = resolve_provider_base_url(effective, provider_name)
        api_key = await _hs.async_get_provider_key(hass, provider_name)
        model = effective.get(CONF_MODEL) or DEFAULT_MODEL
        client = await hass.async_add_executor_job(
            create_provider, provider_name, api_key, model, base_url
        )

    async_add_entities([JarvisAgent(hass, config_entry, client)])


# ── Room-aware command resolution (#675) ──────────────────────────────────────
# A voice command often omits the place: "turn on the lights", "is it warm in
# here", "play music". A butler standing in the room knows "here" means this room;
# JARVIS should too. The per-turn context now tells the model which room it is
# being addressed from (derived from the satellite's HA area), so an unqualified
# command resolves to the CALLER'S room rather than guessing or sweeping the whole
# house. When the room is unknown (a text/chat turn, or a satellite with no area
# assigned), JARVIS is told to CONFIRM which room/entities before acting on a
# command that would otherwise go house-wide — never to blast every light or
# speaker by default. Pure context/guidance: it adds no tool and changes no
# actuator; the model still chooses and the authority gate still applies.
def _room_aware_context(area_name: str) -> str:
    """The per-turn room-awareness guidance (#675). ``area_name`` non-empty →
    "resolve an unqualified request to <room>"; empty → "room unknown, confirm
    before acting house-wide". Pure; never raises."""
    room = (area_name or "").strip()
    if room:
        return (
            "## Where you're being addressed from\n"
            f"You are being spoken to from the {room}. When a request names no "
            f"place — \"turn on the lights\", \"is it warm in here\", \"play "
            f"music\", \"lock up\" — it means the {room}: act there, and prefer "
            f"entities in the {room} when resolving an unqualified device. Do not "
            f"act house-wide for such a request unless the user names another area "
            f"or clearly means the whole home (\"all the lights\", \"every room\", "
            f"\"the whole house\")."
        )
    return (
        "## Where you're being addressed from\n"
        "The room this request came from is unknown (a text/chat turn, or a voice "
        "satellite with no Home Assistant area assigned). If a command names no "
        "place and would otherwise affect many entities house-wide — all the "
        "lights, every speaker — do NOT act house-wide by default: briefly ask "
        "which room or which entities to use, then act once answered. A request "
        "that already names a place, targets one specific entity, or clearly means "
        "the whole home proceeds normally."
    )


class JarvisAgent(conversation.ConversationEntity):
    """
    JARVIS conversation agent — Groq-powered, HA home control.
    ConversationEntityFeature.CONTROL enables home device control.
    """

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = ConversationEntityFeature.CONTROL

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client=None,
    ) -> None:
        self.hass  = hass
        self.entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="JARVIS",
            manufacturer="Stark Industries",
            model="JARVIS AI Assistant",
            sw_version="4.0.0",
        )
        self._histories: dict[str, list[dict]] = {}
        self._threaded: set = set()   # conversations already seeded from history
        self._fallback_idx = 0

        # The shared LLM provider (created in the integration's async_setup_entry)
        # is injected by the platform setup, so conversation automatically honours
        # the user's chosen backend (Groq/OpenAI/Anthropic/Ollama/custom).
        # No blocking config/secret reads happen here — see async_setup_entry.
        if client is None:
            shared = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
            client = shared.get("client")
        self._client = client
        _LOGGER.info(
            "JARVIS agent initialised — provider=%s, model=%s",
            getattr(self._client, "name", "unknown"),
            self._model(),
        )

    # ── Config helpers ────────────────────────────────────────────────────────

    def _opt(self, key: str, default=None):
        """Config read via the canonical resolver (runtime_config → config.json →
        options → data → default)."""
        from . import jarvis_config
        return jarvis_config.runtime_get(self.hass, self.entry, key, default)

    def _rt_opt(self, key: str, default=None):
        """
        Runtime-aware read via the canonical resolver: panel runtime_config →
        config.json → options → data → default. The panel writes model/provider
        changes to runtime_config, so those take effect on the next request
        without a restart (run_agent re-resolves provider/model per call).
        """
        from . import jarvis_config
        return jarvis_config.runtime_get(self.hass, self.entry, key, default)

    def _model(self) -> str:
        return self._opt(CONF_MODEL, DEFAULT_MODEL)

    def _honorific(self) -> str:
        # #597: per-person, presence-aware form of address. Falls back to the
        # global honorific (unchanged) when no per-person mapping applies.
        from . import honorific
        return honorific.resolve(self.hass, self.entry,
                                 base=self._opt(CONF_HONORIFIC, DEFAULT_HONORIFIC))

    def _use_hass_api(self) -> bool:
        return bool(self._opt(CONF_USE_HASS_API, True))

    def _llm_api_ids(self):
        """The Home Assistant LLM API id(s) to expose to the agent.

        Always the built-in ``"assist"`` API, plus any extra registered HA LLM
        APIs the user selected (#564) — e.g. the MCP Client integration or a
        HACS LLM-tool provider. HA's ``async_get_api`` accepts a list and
        returns a single merged API (tools + execution routing), so the agent
        needs no further wiring. Returns a bare ``"assist"`` string when nothing
        extra is configured, keeping the common path byte-for-byte unchanged.
        """
        extras = self._opt(CONF_EXTRA_LLM_APIS, []) or []
        # The options flow stores a list (multi-select); the panel stores a
        # comma-separated string — accept either.
        if isinstance(extras, str):
            extras = extras.split(",")
        ids = ["assist"]
        seen = {"assist"}
        try:
            for e in extras:
                s = str(e).strip()
                if s and s not in seen:
                    seen.add(s)
                    ids.append(s)
        except TypeError:
            pass
        return ids[0] if len(ids) == 1 else ids

    def _broadcast_fallback_speakers(self) -> list[str]:
        """The broadcast/announcement speakers briefings deliver to (e.g. a Cast
        group). Used as a reply fallback when the paired room speaker won't play —
        an idle/off Cast device that accepts tts.speak and produces no sound, or a
        mic-only satellite that can't speak the reply itself. Resolved directly
        (not room/pairing-aware) so it can never resolve back to the same
        non-playing speaker."""
        import json as _json
        for key in ("announcement_speakers", CONF_BROADCAST_SPEAKERS,
                    CONF_CAST_SPEAKERS, "broadcast_group"):
            raw = self._opt(key, None)
            if not raw:
                continue
            if isinstance(raw, str):
                raw = raw.strip()
                if raw.startswith("["):
                    try:
                        raw = _json.loads(raw)
                    except Exception:
                        raw = [raw]
                else:
                    raw = [raw]
            if isinstance(raw, (list, tuple)):
                out = [str(x) for x in raw
                       if x and not str(x).startswith("assist_satellite.")]
                if out:
                    return out
        return []

    def _speakers(self, device_id: str | None = None) -> list[str]:
        """
        Choose which speakers to broadcast a DIRECT REPLY to.

        Uses the three-tier audio architecture (audio_routing.reply_targets):
          - voice_satellites are excluded from speaking
          - reply_speakers used for direct conversation
          - room-aware: speak to kitchen puck → reply via kitchen Google
          - falls back to broadcast_speakers if no reply_speakers configured
          - falls back to legacy cast_speakers for backward compatibility
          - satellite_pairings from panel Settings override area registry
        """
        # Read satellite_pairings from runtime_config
        sat_pairings = None
        try:
            import json as _json
            _data = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
            _rc = _data.get("runtime_config", {}) if isinstance(_data, dict) else {}
            _raw = _rc.get("satellite_pairings")
            if _raw:
                _parsed = _json.loads(_raw) if isinstance(_raw, str) else _raw
                if isinstance(_parsed, dict) and _parsed:
                    sat_pairings = _parsed
        except Exception:
            pass

        return reply_targets(
            self.hass,
            device_id=device_id,
            voice_satellites=self._opt(CONF_VOICE_SATELLITES, []) or [],
            reply_speakers=self._opt(CONF_REPLY_SPEAKERS, []) or [],
            broadcast_speakers=self._opt(CONF_BROADCAST_SPEAKERS, []) or [],
            legacy_cast_speakers=self._opt(CONF_CAST_SPEAKERS, []) or [],
            room_routing=bool(self._opt(CONF_ROOM_ROUTING, DEFAULT_ROOM_ROUTING)),
            satellite_pairings=sat_pairings,
        )

    def _media_playing_near(self, device_id: str | None,
                            exclude: str | set | None = None) -> bool:
        """True if media is actively playing near this satellite — the designated
        movie player (TV) anywhere, or any media_player in the satellite's own
        area. Used to tighten the relevance gate and pause continued-conversation
        follow-ups during media, so TV/movie dialogue isn't answered as a command.

        ``exclude`` names speaker(s) that are JARVIS's OWN output, not ambient
        media — chiefly the separate Cast speaker a reply was just routed to. In
        a satellite_pairings setup the reply plays on a DIFFERENT device than the
        mic satellite, so the same-device ``own`` check below never covers it;
        counting JARVIS's own reply as "media playing" then suppressed the very
        follow-up reopen it was deciding. Exclude it so only genuinely external
        media tightens the gate or blocks the reopen.
        """
        hass = self.hass
        _exclude = set()
        if isinstance(exclude, str):
            _exclude = {exclude}
        elif exclude:
            _exclude = set(exclude)
        try:
            movie = self._rt_opt("movie_media_player", "") or ""
            if movie:
                st = hass.states.get(movie)
                # The owner's designated TV/movie player: treat "on" as audible,
                # not just "playing". Many TV integrations (SamsungTV, LG, …)
                # report "on" while showing content and only flip to "playing"
                # while casting — so a plain-"playing" check missed the exact case
                # the reporter hit (TV on in the next room, its dialogue answered
                # as a command). A TV the owner flagged as the movie player being
                # ON is reason enough to tighten the ambient gate house-wide.
                if st is not None and str(st.state).lower() in (
                        "playing", "buffering", "on"):
                    return True
            if not device_id:
                return False
            from . import audio_routing, continued_conversation as _cc
            sat = _cc.satellite_for_device(hass, device_id)
            area = audio_routing.entity_area(hass, sat) if sat else None
            # #554: JARVIS casting its own reply or follow-up prompt onto the
            # satellite's OWN speaker is not ambient TV. Counting it flipped the
            # relevance gate to strict for the user's very next turn — so a reply
            # (or an answer to JARVIS's own question) that carried no English
            # keyword was dropped as "media playing", the follow-up stalled, and
            # only a satellite restart (which resets its media_player to idle)
            # recovered it. Exclude that speaker so only genuinely external media
            # tightens the gate.
            own = self._satellite_speaker(device_id)
            if own:
                _exclude.add(own)
            if area:
                for e in audio_routing._entities_by_domain(hass, "media_player"):
                    if e in _exclude:
                        continue
                    if audio_routing.entity_area(hass, e) != area:
                        continue
                    st = hass.states.get(e)
                    if st is not None and str(st.state).lower() in (
                            "playing", "buffering"):
                        return True
        except Exception:
            pass
        return False

    def _in_quiet_hours(self) -> bool:
        """Whether the local time is inside the configured quiet window
        (``observer_quiet_start`` → ``observer_quiet_end``, crossing midnight).
        Used to tighten the relevance gate at night so ambient/TV speech a
        satellite transcribes isn't answered aloud while the house is asleep.
        Never raises."""
        try:
            from . import sleep_detection
            return sleep_detection._in_quiet_hours(
                str(self._rt_opt("observer_quiet_start", "22:00")),
                str(self._rt_opt("observer_quiet_end", "07:00")),
            )
        except Exception:
            return False

    def _satellite_speaker(self, device_id: str) -> str | None:
        """
        Given the device_id of the wake-word/voice satellite, return its
        associated media_player entity (the same physical box).
        """
        try:
            from homeassistant.helpers import device_registry as dr, entity_registry as er
            ent_reg = er.async_get(self.hass)
            for ent in ent_reg.entities.values():
                if ent.device_id == device_id and ent.domain == "media_player":
                    if self.hass.states.get(ent.entity_id):
                        return ent.entity_id
        except Exception as exc:
            _LOGGER.debug("JARVIS: satellite speaker lookup error: %s", exc)
        return None

    def _routes_to_separate_speaker(self, device_id: str | None) -> bool:
        """True when a voice turn from ``device_id`` would route its reply to a
        SEPARATE, reachable speaker — a ``satellite_pairings`` target, or a real
        speaker in the satellite's area that isn't the mic box itself (see
        ``audio_routing.reply_target``).

        When that's so, the reply must play the WHOLE answer on that speaker (the
        Cast path in the reply block), NOT stream into HA's chat log. A streamed
        reply is spoken by HA's pipeline on the MIC satellite, so on a
        separate-speaker setup it comes out of the little ESP box instead of the
        owner's paired room speaker — the reported "it routed to the satellite,
        not the designated speaker" silence. Mirrors the reply block's pairing
        lookup so the two agree. Never raises; False on any trouble (then the
        normal streaming / pipeline delivery decides as before)."""
        if not device_id:
            return False
        try:
            from .audio_routing import reply_target
            sat_pairings = None
            try:
                import json as _json
                _data = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
                _rc = _data.get("runtime_config", {}) if isinstance(_data, dict) else {}
                _raw = _rc.get("satellite_pairings")
                if _raw:
                    _parsed = _json.loads(_raw) if isinstance(_raw, str) else _raw
                    if isinstance(_parsed, dict) and _parsed:
                        sat_pairings = _parsed
            except Exception:
                pass
            speaker = reply_target(
                self.hass, device_id=device_id, satellite_pairings=sat_pairings)
            if not speaker or speaker.startswith("assist_satellite."):
                return False
            st = self.hass.states.get(speaker)
            return st is not None and st.state not in ("unavailable", "unknown")
        except Exception as exc:
            _LOGGER.debug("reply-route probe failed: %s", exc)
            return False

    async def _push_confirm_prompt(self, proposal, text: str) -> None:
        """Best-effort actionable Yes/No push for a pending owner confirmation
        (#857). Off unless ``confirm_push_actions`` is on and a notify service is
        configured. Never raises: the spoken/typed yes is always the fallback, so
        any failure here just means the owner answers in the conversation."""
        try:
            if not bool(self._opt("confirm_push_actions", False)):
                return
            notify_svc = str(self._opt("notify_service", "") or "").strip()
            if not notify_svc or "." not in notify_svc:
                return
            from . import owner_confirm
            domain, service = notify_svc.split(".", 1)
            await self.hass.services.async_call(
                domain, service,
                {
                    "title": "JARVIS — confirm?",
                    "message": str(text),
                    "data": {
                        "tag": owner_confirm.CONFIRM_TAG,
                        "actions": [
                            {"action": owner_confirm.action_name("yes", proposal.token),
                             "title": "Yes"},
                            {"action": owner_confirm.action_name("no", proposal.token),
                             "title": "No"},
                        ],
                    },
                },
                blocking=False,
            )
            try:
                from .websocket import jarvis_log
                jarvis_log("CONFIRM", "actionable push sent: %s" % (proposal.label[:60],))
            except Exception:
                pass
        except Exception as exc:
            _LOGGER.debug("Owner-confirm push failed: %s", exc)

    def _tts_entity(self) -> str | None:
        return resolve_tts_entity(self.hass, self._opt(CONF_TTS_ENGINE, DEFAULT_TTS_ENGINE))

    def _use_announce(self) -> bool:
        return bool(self._opt(CONF_CAST_ANNOUNCE, True))

    # ── Supported languages ───────────────────────────────────────────────────

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return "*"

    # ── Persona ───────────────────────────────────────────────────────────────

    def _directive(self) -> str:
        """Return the active prime directive text."""
        preset = self._opt(CONF_DIRECTIVE_PRESET, DEFAULT_DIRECTIVE_PRESET)
        custom = self._opt(CONF_DIRECTIVE, "")
        return get_directive(preset, custom)

    def _persona(self) -> str:
        """Build the STATIC system prompt — prime directive + persona only.

        Order matters: prime directive FIRST (unrelenting core purpose), then
        character/style. This prefix is byte-identical from one turn to the
        next.

        v9.146.0 (#561): the per-turn live context (time, presence, weather,
        home snapshot) is NOT glued on here any more — ``_live_context()``
        returns it separately and the agent delivers it at the END of the
        request, right before the user's turn. Keeping the persona (and the
        tool schemas that follow it) byte-stable lets local inference backends
        (llama.cpp / vLLM / Ollama) reuse the KV-cache for the whole static
        prefix instead of re-evaluating ~10k tokens every time the clock
        minute changes.
        """
        base = JARVIS_PERSONA
        cached = _persona_cache.get("text")
        if cached:
            base = cached

        # Prime directive always comes first
        directive = self._directive()
        base = f"{directive}\n\n---\n\n{base}"
        return base.replace("{honorific}", self._honorific())

    def _live_context(self) -> str:
        """Per-turn dynamic context — time, presence, recent recognitions,
        weather, and the home-state snapshot.

        Delivered at the TAIL of the request (merged into the user turn by the
        agent), never in the system prompt, so the static prefix stays
        KV-cache-stable across turns and minute boundaries (#561).
        """
        # Inject live context — time, presence, weather summary
        import datetime as _dt
        ctx_parts = [f"Current time: {_dt.datetime.now().strftime('%A %B %-d, %-I:%M %p')}."]

        # Temperature unit, so freeform mentions (not just quoted sensor values)
        # follow the household's Home Assistant unit system rather than defaulting
        # to Fahrenheit.
        try:
            _tu = self.hass.config.units.temperature_unit
            if _tu:
                ctx_parts.append(
                    f"This household uses {_tu} for temperature; always express "
                    f"temperatures in {_tu}."
                )
        except Exception:
            pass

        try:
            presence = presence_context_string(self.hass)
            if presence:
                ctx_parts.append(f"Presence: {presence}")
                # Presence is context, not something to narrate. Without this the
                # model volunteered "you're in the <room>" location read-outs
                # unprompted (9.256.0). A resident can still ask where someone is.
                ctx_parts.append(
                    "Do not volunteer where a resident is, that they moved rooms, "
                    "or which way they are facing unless they explicitly ask."
                )
        except Exception as exc:
            _LOGGER.debug("JARVIS: presence context error: %s", exc)

        # Recent face recognitions
        if _RECOGNITION_CTX:
            try:
                faces = recognition_context_string(self.hass)
                if faces:
                    ctx_parts.append(faces)
            except Exception as exc:
                _LOGGER.debug("JARVIS: recognition context error: %s", exc)

        # Weather summary
        try:
            for state in self.hass.states.async_all("weather"):
                temp = state.attributes.get("temperature")
                unit = state.attributes.get("temperature_unit", "°")
                ctx_parts.append(f"Weather: {state.state}, {temp}{unit}.")
                break
        except Exception:
            pass

        # v5.6.0: Full home state awareness (HGA-inspired)
        try:
            from .home_state import get_home_summary
            home_summary = get_home_summary(self.hass)
            if home_summary:
                ctx_parts.append(f"\n## Home state snapshot\n{home_summary}")
        except Exception as exc:
            _LOGGER.debug("JARVIS: home state summary error: %s", exc)

        context_block = "\n\n## Current context (live data)\n" + "\n".join(ctx_parts)
        return context_block.replace("{honorific}", self._honorific())

    # ── Room-aware command resolution (#675) ──────────────────────────────────
    def _caller_area_name(self, user_input) -> str:
        """Friendly name of the HA area the addressing voice device is in, or ''.
        Resolves the satellite's room the same way music routing does: the HA
        device's ``area_id`` first, then the satellite entity's area as a fallback.
        Never raises."""
        hass = self.hass
        device_id = getattr(user_input, "device_id", None)
        if device_id:
            try:
                from homeassistant.helpers import device_registry as dr, area_registry as ar
                dev = dr.async_get(hass).async_get(device_id)
                aid = getattr(dev, "area_id", None) if dev else None
                if aid:
                    area = ar.async_get(hass).async_get_area(aid)
                    nm = (getattr(area, "name", None) or "").strip()
                    if nm:
                        return nm
            except Exception:
                pass
        sat = getattr(user_input, "satellite_id", None)
        if sat:
            try:
                from . import music
                aid = music._area_of(hass, sat)
                if aid:
                    nm = (music._area_name(hass, aid) or "").strip()
                    if nm:
                        return nm
            except Exception:
                pass
        return ""

    def _caller_area_context(self, user_input) -> str:
        """Per-turn room-awareness block (#675): tell the model which room it is
        being addressed from so an unqualified command resolves there, and — when
        the room is unknown — to confirm rather than act house-wide. Default on;
        the ``room_aware_commands`` config key set false reverts to the prior
        location-agnostic behavior (returns ''). Never raises."""
        try:
            from . import jarvis_config
            v = jarvis_config.get("room_aware_commands", True)
            if v is False or (isinstance(v, str)
                              and v.strip().lower() in ("false", "0", "off", "no")):
                return ""
        except Exception:
            pass
        try:
            area = self._caller_area_name(user_input)
            # Diagnostic (#675 follow-up): make the resolved caller room — and the
            # device_id / satellite_id it was resolved from — visible, so an owner can
            # confirm whether the satellite's area is actually reaching JARVIS. Enable
            # with `logger: custom_components.jarvis: debug`.
            _LOGGER.debug(
                "room-aware: addressed from %s (device_id=%s, satellite_id=%s)",
                repr(area) if area else "<unknown room>",
                getattr(user_input, "device_id", None),
                getattr(user_input, "satellite_id", None))
            return _room_aware_context(area)
        except Exception:
            return ""

    def _note_speaker_whereabouts(self, user_input) -> None:
        """Voice-ID the speaker and record their room for whereabouts fusion: who
        just spoke, from which room (the satellite's area). Fires only when identity
        is established by face or voice (not presence alone — that would be circular)
        and the caller's room is known. Gated by the whereabouts kill-switch. Never
        raises — purely a best-effort presence signal."""
        try:
            from . import presence
            if not presence._whereabouts_enabled():
                return
            room = self._caller_area_name(user_input)
            if not room:
                return
            from . import identity
            ident = identity.resolve(
                self.hass, device_id=getattr(user_input, "device_id", None))
            method = getattr(ident, "method", "") or ""
            if ident and ident.known and ("face" in method or "voice" in method):
                presence.note_speaker_location(ident.person, room)
        except Exception:
            pass

    # ── Conversation history ──────────────────────────────────────────────────

    def _history(self, cid: str) -> list[dict]:
        h = self._histories.setdefault(cid, [])
        if len(h) > MAX_HISTORY:
            self._histories[cid] = h[-MAX_HISTORY:]
        return self._histories[cid]

    async def _maybe_seed_history(self, cid: str, history: list) -> None:
        """Seed a fresh conversation with recent cross-session history, once,
        so JARVIS continues where you left off across sessions (v6.86.0)."""
        if cid in self._threaded:
            return
        self._threaded.add(cid)
        if history:
            return  # window already holds this session's turns — don't reseed
        from . import memory_thread
        enabled, hours, limit = memory_thread.config()
        if not enabled:
            return
        seeded = await memory_thread.load_recent(self.hass, hours, limit)
        if seeded:
            history[:0] = seeded  # prepend prior context ahead of this turn

    # ── HA LLM tool integration ───────────────────────────────────────────────

    async def _get_hass_api(self, user_input: conversation.ConversationInput):
        try:
            ctx = llm.LLMContext(**_ha_kwargs(
                llm.LLMContext,
                platform=DOMAIN,
                context=user_input.context,
                user_prompt=user_input.text,
                language=user_input.language,
                assistant=conversation.HOME_ASSISTANT_AGENT,
                device_id=user_input.device_id,
            ))
            api = await llm.async_get_api(self.hass, self._llm_api_ids(), ctx)
            _LOGGER.debug("JARVIS: %d HA tools available", len(api.tools))
            return api
        except Exception as exc:  # pylint: disable=broad-except
            _LOGGER.debug("JARVIS: HA Assist API unavailable (%s) — chat-only mode", exc)
            return None

    # ── LLM calls (provider-agnostic) ─────────────────────────────────────────

    def _llm_text(self, messages: list[dict], persona: str,
                  run_state: dict[str, Any] | None = None) -> str:
        """Plain text call — no tools. Uses the LLMProvider interface."""
        result = self._client.chat(
            messages=[{"role": "system", "content": persona}] + messages,
            max_tokens=512,
            temperature=0.7,
            run_state=run_state,
        )
        return result["text"]

    def _llm_with_tools(self, messages: list[dict], persona: str, tools: list[dict],
                        run_state: dict[str, Any] | None = None) -> dict:
        """Call with function-calling tools. Returns standardised dict.

        Returns:
          {"type": "text", "text": "..."}               when no tool calls
          {"type": "tool_calls",
           "text": "...",
           "calls": [{"id", "name", "args"}, ...]}      when tools invoked
        """
        result = self._client.chat(
            messages=[{"role": "system", "content": persona}] + messages,
            tools=tools or None,
            max_tokens=1024,
            temperature=0.7,
            run_state=run_state,
        )
        if result["tool_calls"]:
            return {
                "type":  "tool_calls",
                "text":  result["text"],
                "calls": result["tool_calls"],
            }
        return {"type": "text", "text": result["text"]}

    # ── Agentic loop ──────────────────────────────────────────────────────────

    async def _agentic_loop(
        self,
        messages: list[dict],
        persona: str,
        hass_api,
        user_input: conversation.ConversationInput,
    ) -> str:
        """LLM → execute HA tools → feed results back → repeat until text."""
        if hass_api is None or not hass_api.tools:
            return await self.hass.async_add_executor_job(
                self._llm_text, messages, persona
            )

        tools = [
            {
                "type": "function",
                "function": {
                    "name":        t.name,
                    "description": t.description,
                    "parameters":  t.parameters,
                },
            }
            for t in hass_api.tools
        ]

        working = list(messages)
        llm_run_state: dict[str, Any] = {}
        for _ in range(MAX_ITERS):
            result = await self.hass.async_add_executor_job(
                self._llm_with_tools, working, persona, tools, llm_run_state
            )
            if result["type"] == "text":
                return result["text"]

            working.append({
                "role":       "assistant",
                "content":    result.get("text") or "",
                "tool_calls": [
                    {
                        "id":   c["id"],
                        "type": "function",
                        "function": {
                            "name":      c["name"],
                            "arguments": json.dumps(c["args"]),
                        },
                    }
                    for c in result["calls"]
                ],
            })

            for call in result["calls"]:
                try:
                    tool_input = llm.ToolInput(**_ha_kwargs(
                        llm.ToolInput,
                        tool_name=call["name"],
                        tool_args=call["args"],
                        platform=DOMAIN,
                        context=user_input.context,
                        user_prompt=user_input.text,
                        language=user_input.language,
                        assistant=conversation.HOME_ASSISTANT_AGENT,
                        device_id=user_input.device_id,
                    ))
                    tool_result = await hass_api.async_call_tool(tool_input)
                    result_str = (
                        json.dumps(tool_result)
                        if isinstance(tool_result, dict)
                        else str(tool_result)
                    )
                except Exception as exc:  # pylint: disable=broad-except
                    _LOGGER.warning("JARVIS tool '%s' failed: %s", call["name"], exc)
                    result_str = f"Error: {exc}"

                working.append({
                    "role":         "tool",
                    "tool_call_id": call["id"],
                    "content":      result_str,
                })

        # Max iterations — ask for a plain summary of what was done
        working.append({"role": "user", "content": "Briefly summarise what you have done."})
        return await self.hass.async_add_executor_job(
            self._llm_text, working, persona, llm_run_state
        )

    # ── Main entry point ──────────────────────────────────────────────────────

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log=None,
    ) -> conversation.ConversationResult:
        # HA's ConversationEntity.async_process is @final and sets up the chat
        # session/log before calling this method — so JARVIS must implement only
        # _async_handle_message and must NOT override async_process (a prior shim
        # did, which bypassed that setup on current HA). Wrap the body so an
        # unexpected error becomes a spoken + logged message with a real trace,
        # instead of HA's opaque "Unexpected error during intent recognition"
        # that leaves nothing in JARVIS's own diagnostics.
        # Tag every LLM call THIS turn drives with one correlation id, so token
        # telemetry can attribute the turn's full spend across the tiers it
        # touches (MCU Tranche 1 — token cost accounting). Observe-only: the id
        # is pure telemetry metadata and changes no behaviour. Best-effort — if
        # the provider module can't be reached, fall back to a no-op scope.
        import contextlib as _ctxlib
        try:
            from . import llm_provider as _llm
            import uuid as _uuid
            _conv = (getattr(user_input, "conversation_id", None)
                     or getattr(user_input, "device_id", None) or "conv")
            _scope = _llm.correlation_scope(f"{_conv}:{_uuid.uuid4().hex[:8]}")
        except Exception:
            _scope = _ctxlib.nullcontext()

        # Scope the turn's pipeline language so task prompts built mid-turn —
        # above all camera analysis — follow the language the request arrived in,
        # not the household's global HA language (issue #541: a German voice
        # query had its camera narration come back in Russian). No-op when the
        # pipeline reports no language.
        try:
            from .language import request_language_scope as _rls
            _lang_scope = _rls(getattr(user_input, "language", None))
        except Exception:
            _lang_scope = _ctxlib.nullcontext()

        with _scope, _lang_scope:
            try:
                return await self._handle_message_impl(user_input, chat_log)
            except Exception:
                import traceback as _tb
                last = _tb.format_exc().strip().splitlines()[-1][:200]
                try:
                    from .websocket import jarvis_log
                    jarvis_log("ERROR", f"conversation handler crashed: {last}")
                except Exception:
                    pass
                _LOGGER.exception("JARVIS conversation handler crashed")
                ir = intent.IntentResponse(language=user_input.language)
                ir.async_set_speech(
                    "I ran into an internal error handling that request.")
                return conversation.ConversationResult(
                    response=ir,
                    conversation_id=getattr(user_input, "conversation_id", None)
                    or "default",
                )

    async def _handle_message_impl(
        self,
        user_input: conversation.ConversationInput,
        chat_log=None,
    ) -> conversation.ConversationResult:
        shared = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
        if shared.get("client") is not None:
            self._client = shared["client"]
        from .websocket import jarvis_log
        device_id = getattr(user_input, 'device_id', None)
        jarvis_log("CONV", f"ENTRY text='{user_input.text[:60]}' device={device_id}")
        _LOGGER.warning(
            "JARVIS async_process ENTRY: text='%s' device_id='%s'",
            user_input.text[:60], device_id,
        )

        # Transcribed voice text arriving here means STT just worked (HA's
        # pipeline transcribed speech and routed it to us). Record it as a real
        # STT success so the health panel reflects reality, not a synthetic poke
        # (v6.70.3). Only voice-originated turns count — device_id present.
        if device_id and (user_input.text or "").strip():
            try:
                from .diagnostics.service_health import record_usage
                record_usage("stt", True)
            except Exception:
                pass

        # ── v5.7.01: Multi-wake dedup ────────────────────────────────────
        # If another satellite already processed this exact text within
        # the dedup window, return the cached response WITHOUT routing
        # audio again. This prevents 3 speakers all talking at once.
        is_dup, cached = _check_and_claim_dedup(user_input.text, device_id)
        if is_dup:
            _LOGGER.warning(
                "JARVIS dedup: suppressing duplicate from device=%s "
                "(already handled), text='%s'",
                device_id, user_input.text[:40],
            )
            jarvis_log("DEDUP", f"suppressed duplicate from {device_id}")
            ir = intent.IntentResponse(language=user_input.language)
            # Return empty speech so HA pipeline completes silently
            ir.async_set_speech(cached or "")
            return conversation.ConversationResult(
                response=ir,
                conversation_id=user_input.conversation_id or device_id or "default",
            )

        # Interpreter mode (M16): while a two-language session is active, each
        # turn is translated into the other language and read back, bypassing
        # normal handling — until "stop interpreting", the stop tool, or a
        # timeout. Runs after dedup, before the ambient gates, so both speakers
        # are interpreted regardless of presence/relevance.
        try:
            from . import interpreter
            if interpreter.is_active(self.hass):
                spoken = await interpreter.async_handle_turn(self.hass, user_input.text)
                if spoken is not None:
                    ir = intent.IntentResponse(language=user_input.language)
                    ir.async_set_speech(spoken)
                    return conversation.ConversationResult(
                        response=ir,
                        conversation_id=(user_input.conversation_id
                                         or device_id or "default"),
                    )
        except Exception as exc:
            _LOGGER.debug("JARVIS interpreter hook skipped: %s", exc)

        # #554: a turn arriving over a VoIP/SIP call (HA's built-in `voip`
        # integration, or a configured call integration) is a caller speaking TO
        # JARVIS over an open, full-duplex line — not ambient room audio from an
        # always-listening satellite. The presence/relevance ambient gates and the
        # wake-word mic-reopen are satellite concerns that only gatekeep a call and
        # stall it; over a call JARVIS runs full-duplex. Resolve it once here.
        from . import call_mode
        _is_call = call_mode.is_call(self.hass, device_id)

        # ── v5.7.01: Presence gate — only the occupied room responds ─────
        # Uses mmWave / occupancy sensors to determine if anyone is in the
        # satellite's area. If the area is NOT occupied, suppress this
        # pipeline so only the satellite in the user's actual room answers.
        # v6.36.0: OFF by default. It silences the satellite you're speaking
        # to whenever that room's presence sensor hasn't registered you yet (or
        # is flaky), which reads as "voice stopped working". The multi-wake
        # dedup above already stops several satellites answering at once, so the
        # gate is opt-in for homes with reliable per-room presence. A call is
        # never presence-gated — the caller is on the line regardless of room.
        if device_id and not _is_call and self._opt("presence_gate", False):
            try:
                from .audio_routing import entity_area, is_area_occupied
                from homeassistant.helpers import (
                    device_registry as _dr,
                    entity_registry as _er,
                )
                dev_reg = _dr.async_get(self.hass)
                dev = dev_reg.async_get(device_id)
                sat_area = dev.area_id if dev else None

                if sat_area and not is_area_occupied(self.hass, sat_area):
                    # Double check: are ANY areas occupied? If no sensors
                    # report occupancy anywhere, skip the gate entirely
                    # (sensors might be offline / not configured).
                    from .audio_routing import currently_occupied_areas
                    occupied = currently_occupied_areas(self.hass)
                    if occupied:
                        _LOGGER.warning(
                            "JARVIS presence gate: suppressing pipeline from "
                            "device=%s area='%s' (not occupied, occupied=%s)",
                            device_id, sat_area, occupied,
                        )
                        jarvis_log(
                            "GATE",
                            f"suppressed {sat_area} (not occupied, "
                            f"occupied={occupied})",
                        )
                        ir = intent.IntentResponse(language=user_input.language)
                        ir.async_set_speech("")
                        return conversation.ConversationResult(
                            response=ir,
                            conversation_id=(
                                user_input.conversation_id
                                or device_id or "default"
                            ),
                        )
                    else:
                        _LOGGER.debug(
                            "JARVIS presence gate: no occupied areas "
                            "detected anywhere — skipping gate (sensors "
                            "may be offline)"
                        )
            except Exception as exc:
                _LOGGER.debug("Presence gate check failed (non-fatal): %s", exc)

        cid       = user_input.conversation_id or user_input.device_id or "default"
        honorific = self._honorific()
        # Warm persona cache (reads file in executor) before sync _persona()
        await _ensure_persona_loaded(self.hass)
        persona   = self._persona()
        # v9.146.0 (#561): per-turn dynamic context (time/presence/weather/home
        # snapshot, plus the memory + knowledge blocks below) is accumulated
        # separately and delivered at the TAIL of the request — never glued onto
        # the static system prompt — so the persona + tool-schema prefix stays
        # KV-cache-stable across turns.
        live_context = self._live_context()
        turn_extra: list[str] = []
        # #675: which room this command came from, so an unqualified request
        # ("turn on the lights") resolves to the caller's room — or, when the room
        # is unknown, is confirmed rather than acted on house-wide. First in the
        # tail so it leads the live context.
        _room_ctx = self._caller_area_context(user_input)
        if _room_ctx:
            turn_extra.append(_room_ctx)
        # Voice-ID the speaker → whereabouts: when face/voice identifies who is
        # speaking, record that they are in the room they spoke from (the
        # satellite's area), the freshest per-person location fix.
        self._note_speaker_whereabouts(user_input)
        history   = self._history(cid)
        await self._maybe_seed_history(cid, history)

        history.append({"role": "user", "content": user_input.text})
        # Blocking SQLite write — off the event loop, like the assistant-message
        # save below and the memory writes just after (HA flags sync DB I/O on the
        # loop).
        await self.hass.async_add_executor_job(
            save_message, "user", user_input.text, cid,
        )

        # #M2/#M3: resolve the standardized requester once before memory &
        # knowledge recall so unknown/contested speakers stay restricted to
        # household scope (never defaulting to "primary"/owner).
        _turn_requester = None
        _mem_subject = ""
        try:
            from . import identity as _identity
            _uid = getattr(getattr(user_input, "context", None), "user_id", None)
            _dev = getattr(user_input, "device_id", None)
            _area = self._caller_area_name(user_input)
            _turn_requester = _identity.resolve_assertions(
                self.hass, user_id=_uid, device_id=_dev, area_id=_area,
            )
            _mem_subject = _turn_requester.effective_subject or ""
            if _identity.IDENTITY_FABRIC_SHADOW:
                _legacy_id = _identity.resolve(self.hass, device_id=_dev, area_id=_area)
                _identity.compare_pipeline_parity(
                    self.hass, _legacy_id,
                    device_id=_dev, area_id=_area, user_id=_uid,
                )
        except Exception:
            _turn_requester = None
            _mem_subject = ""

        # v5.6.1: Store user message in long-term memory
        try:
            from .memory import store_memory, get_conversation_context
            await self.hass.async_add_executor_job(
                lambda: store_memory(user_input.text, role="user",
                    device_id=user_input.device_id or "", conversation_id=cid,
                    person=_mem_subject)
            )
            # Retrieve relevant past context and carry it in the per-turn tail
            # (not the system prompt) so the cache-stable prefix is preserved.
            mem_context = await self.hass.async_add_executor_job(
                get_conversation_context, user_input.text, 3, _mem_subject,
            )
            if mem_context:
                turn_extra.append(mem_context)
        except Exception as exc:
            _LOGGER.debug("Memory store/retrieve: %s", exc)

        # v6.25.0 / #M3: Inject curated knowledge scoped strictly to the
        # established requester (or household-only when unknown/contested).
        try:
            from . import knowledge
            subjects = [_mem_subject, "household"] if _mem_subject else ["household"]
            if knowledge.is_shared_subject(knowledge.PEOPLE_SUBJECT):
                subjects.append(knowledge.PEOPLE_SUBJECT)
            kn_block = await knowledge.prompt_block_async(
                self.hass, user_input.text, subjects=subjects,
                requester=(_mem_subject or None))
            if kn_block:
                turn_extra.append(kn_block)
        except Exception as exc:
            _LOGGER.debug("Knowledge inject: %s", exc)

        # v9.146.0 (#561): assemble the per-turn tail — live context first, then
        # recalled memory + curated knowledge. The agent appends this to the
        # user's turn so the static system prompt + tool schemas stay cached.
        turn_context = live_context
        if turn_extra:
            turn_context = turn_context + "\n\n" + "\n\n".join(turn_extra)

        hass_api = await self._get_hass_api(user_input) if self._use_hass_api() else None

        cast_routed = False  # tracks whether Cast speaker is handling TTS
        streamed_to_chat_log = False  # M13: HA's chat log streamed the reply's TTS
        reopen_speaker: str | None = None   # separate speaker the reply played on
        reopen_device: str | None = None    # the wake/voice satellite's device_id

        # v5.9.07: Proactive offer yes/no — resolved before main pipeline.
        offer_reply = None
        from . import owner_confirm
        _speaker = owner_confirm.Speaker.of(cid, user_input)
        try:
            from . import cognitive_core
            pending = cognitive_core.get_pending_offer()
            if pending:
                # This message answers the offer, the newer question, so it can't
                # also answer an action JARVIS asked about earlier.
                owner_confirm.discard(_speaker)
                low = user_input.text.strip().lower()
                affirm = low in ("yes", "yes please", "yeah", "yep", "sure",
                                 "do it", "go ahead", "please do", "okay", "ok",
                                 "affirmative", "please")
                deny = low in ("no", "no thanks", "nope", "don't", "do not",
                               "negative", "leave it", "nevermind", "never mind",
                               "cancel", "stop")
                if affirm:
                    res = await cognitive_core.accept_pending_offer()
                    if res.get("now_autonomous"):
                        offer_reply = (
                            f"Done, {honorific}. I've noticed you consistently "
                            f"want this — I'll handle it automatically from now on. "
                            f"Say 'stop doing that on your own' to revoke."
                        )
                    elif res.get("ok"):
                        left = max(0, 3 - res.get("approvals", 0))
                        offer_reply = f"Done, {honorific}."
                        if 0 < left <= 2:
                            offer_reply += (
                                " (A couple more times and I'll handle this "
                                "automatically.)"
                            )
                    elif res.get("reason") == "stale_state":
                        offer_reply = f"That's already taken care of, {honorific}."
                    else:
                        offer_reply = f"I wasn't able to complete that, {honorific}."
                    jarvis_log("OFFER", f"accepted: {offer_reply[:60]}")
                elif deny:
                    await cognitive_core.async_decline_pending_offer()
                    offer_reply = f"Understood, {honorific}. I'll leave it."
                    jarvis_log("OFFER", "declined")
                else:
                    await cognitive_core.async_decline_pending_offer()
        except Exception as exc:
            _LOGGER.debug("Offer handling skipped: %s", exc)

        if offer_reply is not None:
            # Short-circuit: deliver the offer response directly.
            offer_reply = offer_reply.replace("{honorific}", honorific)
            try:
                from .text_tidy import tidy_address
                offer_reply = tidy_address(offer_reply)
            except Exception:
                pass
            ir = intent.IntentResponse(language=user_input.language)
            ir.async_set_speech(offer_reply)
            return conversation.ConversationResult(response=ir, conversation_id=cid)

        # v5.9.16: Relevance gate. Satellites without strict wake-word gating
        # pick up TV/background speech, which the pipeline transcribes and sends
        # here as if it were a command. Drop input that clearly isn't addressed
        # to JARVIS (filler, fragments, rambling dialogue) BEFORE it reaches the
        # local engine or the agent — staying silent rather than acting on, or
        # chattering back at, ambient noise. Toggle off via `relevance_gate`.
        #
        # VOICE TURNS ONLY (device_id present). Typed panel / text-Assist input
        # has no satellite, so it carries no ambient noise and is, by definition,
        # deliberately addressed to JARVIS. Gating it dropped legitimate typed
        # messages — a multi-sentence correction tripped the "rambling dialogue"
        # heuristic — and surfaced in the chat panel as the empty-speech error
        # "(JARVIS returned no text.)". The presence gate above is voice-only
        # (``if device_id``) for the same reason.
        # Tighten the gate to STRICT (drop input carrying no command/question/
        # device/"jarvis" signal) when media is playing nearby OR during quiet
        # hours. Both are cases where un-addressed speech a satellite transcribes
        # is almost certainly ambient (the TV/movie, or someone asleep with it on)
        # rather than a command — and answering it aloud, especially casting a
        # reply to a speaker at night, is exactly the reported failure. A real
        # command (a verb, a question word, a device noun, or "Jarvis") still
        # passes in strict mode, so a genuine late-night request is never dropped.
        _media_near = self._media_playing_near(device_id)
        _quiet = self._in_quiet_hours()
        _strict_gate = _media_near or _quiet
        # An expected follow-up (JARVIS just reopened this satellite's mic) is an
        # answer TO JARVIS, not ambient speech — so don't let the strict gate drop
        # a short, signal-less reply during quiet hours or nearby media. Single-
        # shot per device: only the immediate follow-up is exempted, and the
        # ordinary non-strict gate still runs (it drops empty/bare-filler input).
        if _strict_gate and device_id:
            try:
                from . import continued_conversation as _ccg
                if _ccg.consume_followup(device_id):
                    _strict_gate = False
                    jarvis_log("GATE", "follow-up grace: strict gate relaxed for "
                               "expected reply")
            except Exception:
                pass
        if (device_id and not _is_call and self._opt("relevance_gate", True)
                and not _is_addressed_to_jarvis(user_input.text, strict=_strict_gate)):
            _why = " (media playing)" if _media_near else (" (quiet hours)" if _quiet else "")
            jarvis_log("GATE", f"ignored ambient input{_why}: '{user_input.text.strip()[:60]}'")
            _LOGGER.info("JARVIS relevance gate: ignored '%s' (media_near=%s quiet=%s)",
                         user_input.text.strip()[:80], _media_near, _quiet)
            ir = intent.IntentResponse(language=user_input.language)
            ir.async_set_speech("")  # silence — do not respond to ambient speech
            return conversation.ConversationResult(response=ir, conversation_id=cid)

        # M13 barge-in: this utterance is addressed to JARVIS (it passed the
        # relevance gate). If JARVIS is still speaking an announcement on this
        # device's speaker, stop it so the user isn't talked over, and remember
        # what was cut off so this turn can answer the correction in context. A
        # grave/safety announcement is only cut by an explicit stop command.
        # Default off (a capability switch), fail-closed.
        try:
            if bool(self._opt("barge_in", False)):
                _bi_device = getattr(user_input, "device_id", None)
                _bi_speakers = self._speakers(_bi_device) if _bi_device else []
                if _bi_speakers:
                    from . import tts_helper as _tts
                    _force = _is_stop_command(user_input.text)
                    _interrupted = await _tts.stop_announcement(
                        self.hass, _bi_speakers, force=_force)
                    if _interrupted:
                        from . import continued_conversation as _cc
                        _itext = (_interrupted.get("text", "") or "")[:400]
                        _cc.note_interruption(
                            _bi_device, _itext, _interrupted.get("context", ""))
                        # Carry the cut-off answer into THIS turn so a correction
                        # ("no, the other one") resolves against what JARVIS was
                        # saying, not from cold.
                        if _itext:
                            turn_context = (turn_context + "\n\n"
                                            + "The user interrupted you while you "
                                            "were saying: \"" + _itext + "\". Treat "
                                            "this new message as a correction or "
                                            "follow-up to that, not a fresh topic.")
                        jarvis_log("BARGE-IN", "stopped announcement "
                                   f"({_interrupted.get('context') or 'reply'}) "
                                   f"on {_bi_device}")
        except Exception as _bi_exc:
            _LOGGER.debug("barge-in check failed: %s", _bi_exc)

        # ── Answer-the-phone safety ───────────────────────────────────────
        # A VoIP/SIP call turn (#554) is a caller whose identity is NOT
        # verified — anyone who dials the household's number reaches JARVIS.
        # Gate what such a caller may do from the owner's switches (all default
        # OFF, see call_policy): decline unless answering is enabled, then
        # withhold household context AND tools unless the owner has opted a
        # caller into hearing status / controlling devices. All of this is
        # scoped to _is_call, so a normal in-home turn is byte-for-byte
        # unchanged (the flags below stay at their no-op defaults).
        _call_tools = None       # None = unrestricted (control / non-call)
        _call_minimal = False    # True = withhold household context from the prompt
        _call_skip_local = False # True = don't run the local engine on this turn
        _call_directive = None   # extra agent directive for the call tier
        if _is_call:
            from . import call_policy
            _cp = call_policy.resolve(self.hass)
            if _cp.mode == "off":
                jarvis_log("CALL", "answer_calls is off — declining the call turn")
                ir = intent.IntentResponse(language=user_input.language)
                ir.async_set_speech(call_policy.DECLINE_TEXT)
                return conversation.ConversationResult(
                    response=ir, conversation_id=cid)
            _call_tools = _cp.allowed_tools
            _call_minimal = _cp.minimal_context
            _call_skip_local = _cp.skip_local
            _call_directive = _cp.persona_note or None
            jarvis_log("CALL", f"answering a call in '{_cp.mode}' mode")

        try:
            # v5.7.00: Local engine is PRIMARY. Complexity scoring decides
            # whether to escalate to LLM. Handles 95%+ of requests at zero
            # API cost. Only genuinely complex/creative/analytical requests
            # fall through to the configured LLM agent.
            from .local_engine import try_local, score_complexity
            # Direct-reasoning (#469): an install that fronts JARVIS with its own
            # agent (one that already triaged the request) can skip JARVIS's
            # local-first classification — try_local + complexity scoring — and
            # send the request STRAIGHT to the reasoning agent, saving the
            # double-classification latency. Default OFF: the local engine stays
            # primary and still handles ~95% of requests at zero API cost for
            # everyone else. Offline safety is preserved below (a doomed LLM call
            # still falls back to a forced local salvage pass).
            _direct = bool(self._opt("direct_reasoning", False))
            # Confirm/answer in the language the request came in (#522): the
            # pipeline language (a German satellite → "de") is priority #1 in the
            # language resolution, so a German command is confirmed in German even
            # when JARVIS's output_language is Auto and the system is English.
            _req_lang = getattr(user_input, "language", None)
            # The user's answer to "shall I go ahead?" from the previous turn. A
            # plain yes runs the action exactly as it was described; the model has
            # no part in it. Any other message drops it.
            _agreed = owner_confirm.take_reply(
                _speaker, user_input.text, _turn_requester)
            # A restricted call (safe/info) never runs the local engine either: it
            # can actuate a deterministic command or answer a household query, both
            # off-limits to an unverified caller.
            local_result = None if (_direct or _agreed or _call_skip_local) else await try_local(
                self.hass, user_input.text, honorific, lang=_req_lang,
                device_id=getattr(user_input, "device_id", None))

            if _agreed:
                from .agent import requester_scope
                with requester_scope(_turn_requester):
                    _ok, response_text = await _agreed.run()
                jarvis_log("CONFIRM", "%s agreed to: %s (%s)" % (
                    _agreed.turn.subject or "unidentified speaker",
                    _agreed.label[:80], "done" if _ok else "failed"))
            elif local_result and local_result.handled:
                response_text = local_result.text
                _LOGGER.info("JARVIS local: %s", response_text[:100])
                jarvis_log("LOCAL", f"handled: {response_text[:80]}")
            else:
                complexity = -1 if _direct else score_complexity(user_input.text)
                # v5.9.06: Connectivity-aware escalation. If the circuit breaker
                # is OPEN (LLM known-unreachable), skip the doomed network call
                # entirely and attempt an offline salvage pass instead.
                from . import connectivity
                if not connectivity.allow_request():
                    jarvis_log("OFFLINE", f"LLM down — local salvage: {user_input.text[:60]}")
                    salvage = None if _call_skip_local else await try_local(
                        self.hass, user_input.text, honorific, force=True,
                        lang=_req_lang
                    )
                    if salvage and salvage.handled:
                        response_text = salvage.text
                        _LOGGER.info("JARVIS offline-salvage: %s", response_text[:100])
                    elif _call_skip_local:
                        # A restricted caller must not be offered local control
                        # even during an outage.
                        response_text = (
                            "I'm sorry, I can't help with that over the phone "
                            "right now."
                        )
                    else:
                        response_text = (
                            f"I'm offline at the moment, {honorific}, so I can't "
                            f"handle that request — it needs my reasoning systems. "
                            f"I can still control your devices, report status, and "
                            f"run scenes. I'll be back to full capability once "
                            f"connectivity returns."
                        )
                else:
                    # Complex request — use the configured LLM agent.
                    from .agent import run_agent
                    from . import ha_secrets as _hs
                    from . import jarvis_config as _jc
                    # Default: the big Main Agent model handles the escalation.
                    provider_name = self._rt_opt("llm_provider", "groq")
                    model_val = self._rt_opt(CONF_MODEL, DEFAULT_MODEL)
                    # Fast-chat tier (latency work): a simple conversational turn
                    # the regex engine couldn't template — one that escalates yet
                    # scores below the threshold — goes to the small/fast model
                    # instead of the big Main Agent. Anything complex (or direct-
                    # reasoning, complexity=-1) is unchanged. Best-effort: a fault
                    # here just leaves the Main Agent model in place.
                    _tier = None
                    try:
                        from . import fast_chat as _fast
                        _tier = _fast.fast_tier_target({
                            "fast_chat_enabled": self._rt_opt("fast_chat_enabled", False),
                            "fast_model":        self._rt_opt("fast_model", ""),
                            "fast_provider":     self._rt_opt("fast_provider", ""),
                            "fast_chat_max_complexity": self._rt_opt(
                                "fast_chat_max_complexity", 70),
                            "llm_provider":      provider_name,
                        }, complexity)
                    except Exception:
                        _tier = None
                    if _tier:
                        provider_name = _tier["provider"]
                        model_val = _tier["model"]
                    jarvis_log("AGENT",
                               f"direct reasoning (local triage off): {user_input.text[:60]}"
                               if _direct else
                               (f"fast-chat → {model_val} (complexity={complexity}): {user_input.text[:60]}"
                                if _tier else
                                f"LLM needed (complexity={complexity}): {user_input.text[:60]}"))
                    # Credentials live only in secrets.yaml, keyed per provider,
                    # so resolving via a shared field can't send the wrong
                    # provider's key to a different provider's API.
                    api_key_val = await _hs.async_get_provider_key(self.hass, provider_name)
                    from .const import resolve_provider_base_url
                    base_url_val = resolve_provider_base_url({
                        "custom_base_url": self._rt_opt("custom_base_url", ""),
                        "ollama_base_url": self._rt_opt("ollama_base_url", ""),
                        "llm_base_url": self._rt_opt("llm_base_url", ""),
                    }, provider_name)

                    # The reasoning-tier fallback needs the FULL config, not
                    # entry.data|options — those are empty on panel-configured
                    # installs, which left the fallback unable to resolve a
                    # provider and forced the "offline" message even when a
                    # working tier was configured. Use the single source of
                    # truth (jarvis_config) plus live panel runtime_config.
                    eff_config = await self.hass.async_add_executor_job(
                        _jc.effective_config, self.entry
                    )
                    try:
                        _rc = self.hass.data.get(DOMAIN, {}).get(
                            self.entry.entry_id, {}).get("runtime_config", {})
                        if isinstance(_rc, dict):
                            eff_config = {**eff_config,
                                          **{k: v for k, v in _rc.items()
                                             if v not in (None, "")}}
                    except Exception:
                        pass

                    # _turn_requester was resolved before memory/knowledge recall above (#M2/#M3).

                    async def _answer(bridge=None):
                        """One agent run. Only a live turn like this lets a tool
                        ask for a yes, and its question always gets asked."""
                        turn = owner_confirm.begin_turn(_speaker, _turn_requester)
                        kw = {"on_text_delta": bridge.on_delta} if bridge else {}
                        reply = await run_agent(self.hass, **kw, **_agent_kwargs)
                        if _is_connectivity_failure(reply):
                            return reply
                        asked = owner_confirm.ask(turn, reply)
                        if bridge and bridge.received and asked != reply:
                            # The reply is already being spoken: add the question.
                            bridge.on_delta(asked[len(str(reply or "").rstrip()):])
                        # #857: when a confirmation is now pending, also offer it as
                        # an actionable Yes/No push (once — a retry/stream fallback
                        # must not re-send). Best-effort; the spoken yes still works.
                        if turn is not None:
                            _pend = owner_confirm.pending(turn.speaker)
                            if _pend is not None and not _pend.pushed:
                                _pend.pushed = True
                                await self._push_confirm_prompt(_pend, asked)
                        return asked

                    try:
                        _agent_kwargs = dict(
                            messages=history,
                            persona=persona,
                            provider_name=provider_name,
                            api_key=api_key_val,
                            model=model_val,
                            base_url=base_url_val,
                            hass_api=hass_api,
                            user_input=user_input,
                            temperature=0.7,
                            config=eff_config,
                            turn_context=turn_context,
                            requester=_turn_requester,
                            # Answer-the-phone tiers (no-op for non-call turns):
                            # restrict tools, and for a safe call withhold all
                            # household context from the prompt.
                            allowed_tools=_call_tools,
                            minimal_context=_call_minimal,
                            extra_directive=_call_directive,
                        )
                        # M13 conversational reflex: when the owner has turned on
                        # streaming_reply and this HA exposes the chat-log delta
                        # API, stream the answer's tokens into the chat log so TTS
                        # starts on the first sentence. Fail-closed: any problem,
                        # or a provider that can't stream, leaves response_text set
                        # by the normal whole-answer path and streamed stays False.
                        _want_stream = False
                        try:
                            from . import reply_streaming as _rs
                            _want_stream = _rs.wants_streaming(eff_config, chat_log)
                            # A paired / area setup routes the whole reply to a
                            # SEPARATE room speaker (the Cast path below). Streaming
                            # into HA's chat log instead makes HA speak the reply on
                            # the mic satellite (the ESP box), not that speaker — the
                            # reported "it played on the satellite, not the
                            # designated speaker". On a separate-speaker turn, don't
                            # stream; let the Cast path play the whole answer where
                            # the owner actually hears it.
                            if _want_stream and self._routes_to_separate_speaker(
                                    getattr(user_input, "device_id", None)):
                                _want_stream = False
                                try:
                                    jarvis_log("REPLY", "stream skipped: reply routes "
                                               "to a separate speaker (Cast path)")
                                except Exception:
                                    pass
                        except Exception:
                            _want_stream = False
                        if _want_stream:
                            try:
                                _bridge = _rs.ReplyStreamBridge()
                                _agent_id = (getattr(self, "entity_id", None)
                                             or "conversation.jarvis")
                                response_text = await _rs.run_streamed(
                                    lambda: _answer(_bridge),
                                    _bridge, chat_log, _agent_id)
                                streamed_to_chat_log = bool(_bridge.spoke)
                            except Exception as _stream_exc:
                                _LOGGER.warning(
                                    "Streaming reply failed, using whole answer: %s",
                                    _stream_exc)
                                streamed_to_chat_log = False
                                response_text = await _answer()
                        else:
                            response_text = await _answer()
                        # Agent returns a connectivity sentinel string on total
                        # failure; treat that as a breaker failure + salvage.
                        if _is_connectivity_failure(response_text):
                            connectivity.record_failure()
                            salvage = None if _call_skip_local else await try_local(
                                self.hass, user_input.text, honorific, force=True,
                                lang=_req_lang
                            )
                            if salvage and salvage.handled:
                                response_text = salvage.text
                        else:
                            connectivity.record_success()
                    except Exception as agent_exc:  # pylint: disable=broad-except
                        _LOGGER.warning("Agent call raised: %s", agent_exc)
                        connectivity.record_failure()
                        salvage = None if _call_skip_local else await try_local(
                            self.hass, user_input.text, honorific, force=True,
                            lang=_req_lang
                        )
                        if salvage and salvage.handled:
                            response_text = salvage.text
                        elif _call_skip_local:
                            response_text = (
                                "I'm sorry, I can't help with that over the "
                                "phone right now."
                            )
                        else:
                            response_text = (
                                f"I've lost connection to my reasoning systems, "
                                f"{honorific}. I can still control devices and "
                                f"report status while I reconnect."
                            )
            response_text = response_text.replace("{honorific}", honorific)
            # Tidy address-comma artifacts left by a blank honorific (#400 #8).
            try:
                from .text_tidy import tidy_address
                response_text = tidy_address(response_text)
            except Exception:
                pass

            # v5.7.01: Record the winning response so duplicate pipelines
            # arriving slightly later will get caught by dedup
            _record_dedup_response(user_input.text, response_text)

            # v5.8.03: Log command for cognitive core pattern learning
            # v6.29.0: attribute to the resolved person so per-person command
            # patterns are real (falls back to "unknown" when not confident).
            try:
                from . import cognitive_core, identity, voice_recognition
                handler = "local" if local_result and local_result.handled else "agent"
                dev = getattr(user_input, "device_id", None)
                who = identity.resolve(self.hass, device_id=dev).person
                cognitive_core.log_command(
                    text=user_input.text,
                    handled_by=handler,
                    person=who,
                )
                # Voice learns over time: if we know who this is from other
                # signals but the voice service doesn't yet, flag an enrollment
                # opportunity so the pending sample can be labelled automatically.
                voice_recognition.maybe_fire_enrollment(self.hass, dev)
            except Exception:
                pass

            # v5.7.03: Route reply to paired Cast speaker. The satellite
            # handles wake/STT, JARVIS routes TTS output to the real
            # speaker in the room (Google Home, Nest Audio, etc.) for
            # better audio quality. Satellite pairings from the panel
            # Settings determine which speaker each satellite uses.
            try:
                device_id_route = getattr(user_input, 'device_id', None)
                # M13: when the reply already streamed through HA's chat log, HA's
                # own voice pipeline speaks it — do not also route it to a Cast
                # speaker, or the answer would play twice.
                if device_id_route and not streamed_to_chat_log:
                    from .audio_routing import reply_target
                    # Read satellite_pairings from runtime_config
                    sat_pairings = None
                    try:
                        import json as _json
                        _data = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
                        _rc = _data.get("runtime_config", {}) if isinstance(_data, dict) else {}
                        _raw = _rc.get("satellite_pairings")
                        if _raw:
                            _parsed = _json.loads(_raw) if isinstance(_raw, str) else _raw
                            if isinstance(_parsed, dict) and _parsed:
                                sat_pairings = _parsed
                    except Exception:
                        pass

                    speaker = reply_target(
                        self.hass,
                        device_id=device_id_route,
                        satellite_pairings=sat_pairings,
                    )
                    # A mic-only satellite (e.g. Waveshare with the DAC off), or
                    # one whose room has no real speaker, resolves to itself and
                    # can't play the reply. Fall back to the configured
                    # reply/broadcast speakers — the same ones proactive audio
                    # (the briefing) already uses successfully — so the reply is
                    # heard instead of lost.
                    if not speaker or speaker.startswith("assist_satellite."):
                        for cand in self._speakers(device_id_route):
                            if cand.startswith("assist_satellite."):
                                continue
                            st = self.hass.states.get(cand)
                            if st is not None and st.state not in ("unavailable", "unknown"):
                                _LOGGER.info(
                                    "JARVIS reply: satellite can't speak, using "
                                    "configured reply speaker %s", cand)
                                speaker = cand
                                break
                    if speaker and not speaker.startswith("assist_satellite."):
                        # #718: a non-English turn speaks with the engine +
                        # voice of the pipeline for its language, not with the
                        # English Jarvis voice of the preferred pipeline.
                        tts_ent, reply_voice, reply_lang = reply_tts_for_language(
                            self.hass, self._opt("tts_engine", "auto"),
                            getattr(user_input, "language", None),
                            getattr(self, "entity_id", None),
                        )
                        sp = self.hass.states.get(speaker)
                        sp_reachable = sp is not None and sp.state not in (
                            "unavailable", "unknown")
                        if tts_ent and sp_reachable:
                            _LOGGER.info(
                                "JARVIS reply → Cast: tts=%s speaker=%s",
                                tts_ent, speaker,
                            )
                            # Fire-and-forget to the paired speaker, then silence
                            # the satellite. This is the delivery that worked.
                            # v7.50–v7.51 changed this to await + poll the speaker
                            # for a 'playing' state + fall back to broadcast; that
                            # misfired on idle Cast speakers that play fine but don't
                            # report 'playing' during a short announce, breaking the
                            # working case. Reverted to the original behavior.
                            self.hass.async_create_task(
                                async_announce(
                                    self.hass, response_text,
                                    tts_ent, [speaker],
                                    context="reply",
                                    voice=reply_voice,
                                    language=reply_lang,
                                )
                            )
                            cast_routed = True
                            reopen_speaker = speaker
                            reopen_device = device_id_route
                            try:
                                jarvis_log("REPLY", f"→ Cast {speaker} via {tts_ent}")
                            except Exception:
                                pass
                        elif not sp_reachable:
                            # The reply speaker is offline — do NOT silence the
                            # satellite, or the reply is lost entirely. Let the
                            # satellite speak instead.
                            _LOGGER.warning(
                                "JARVIS reply: Cast speaker %s is unavailable — "
                                "the satellite will speak the reply instead", speaker)
                            try:
                                jarvis_log("REPLY", f"speaker {speaker} unavailable "
                                           "— satellite will speak")
                            except Exception:
                                pass
                        else:
                            _LOGGER.warning("JARVIS reply: no TTS entity found")
                            try:
                                jarvis_log("REPLY", "no TTS entity — satellite will speak")
                            except Exception:
                                pass
                    else:
                        _LOGGER.info(
                            "JARVIS reply: no Cast pairing for device=%s, "
                            "pipeline speaker fallback",
                            device_id_route,
                        )
                        try:
                            jarvis_log("REPLY", f"no Cast pairing for device="
                                       f"{device_id_route} — satellite plays "
                                       f"(resolved={speaker})")
                        except Exception:
                            pass
            except Exception as exc:
                _LOGGER.warning("Reply routing error: %s", exc)

            # Now safe to do blocking DB operations
            history.append({"role": "assistant", "content": response_text})
            try:
                await self.hass.async_add_executor_job(
                    save_message, "assistant", response_text, cid,
                )
            except Exception:
                pass
            _LOGGER.debug("JARVIS → %s", response_text[:120])

            # Store assistant response in long-term memory (same owner as the turn
            # it answers, so scoped recall keeps the pair together — audit §5C).
            try:
                await self.hass.async_add_executor_job(
                    lambda: store_memory(response_text, role="assistant",
                        device_id=user_input.device_id or "", conversation_id=cid,
                        person=_mem_subject)
                )
            except Exception:
                pass

        except Exception as exc:  # pylint: disable=broad-except
            _LOGGER.error(
                "JARVIS API error (%s): %s | model=%s",
                type(exc).__name__, exc, self._model(),
            )
            response_text = _FALLBACKS[self._fallback_idx % len(_FALLBACKS)].format(
                honorific=honorific
            )
            self._fallback_idx += 1
            if history and history[-1]["role"] == "user":
                history.pop()

        ir = intent.IntentResponse(language=user_input.language)
        # When JARVIS routed the whole reply to a Cast speaker itself, suppress
        # the pipeline's TTS to the satellite — only the Cast device should talk,
        # or the answer plays twice. If Cast routing failed or wasn't attempted,
        # the response carries the full text so the satellite / chat shows it.
        #
        # A streamed reply (streamed_to_chat_log) MUST still carry its full text
        # here. HA's own streaming conversation agents set the whole answer as the
        # canonical IntentResponse speech even while streaming it into the chat log
        # for early TTS — the voice pipeline plays the stream once, and this text
        # is what the Assist text chat, the logbook, and any pipeline that does not
        # consume the delta stream for TTS actually show/speak. Blanking it here
        # (the earlier behaviour) left every text-chat turn, and voice turns whose
        # pipeline does not stream TTS, with an empty reply (#blank-reply).
        if cast_routed:
            ir.async_set_speech("")
        else:
            ir.async_set_speech(response_text)
        result = conversation.ConversationResult(response=ir, conversation_id=cid)
        # v6.88.0: keep listening for a follow-up when JARVIS invited one, so
        # natural turn-taking works without a new wake word. Set defensively —
        # older HA cores may not carry the field.
        try:
            from . import continued_conversation as _cc
            if _is_call:
                # #554: a VoIP/SIP call is a full-duplex, open line — keep it
                # listening for the caller's next turn (HA's voip pipeline re-arms
                # on continue_conversation) and never run the wake-word satellite
                # mic-reopen, which doesn't apply to a call and is exactly what
                # stalled the intercom follow-ups.
                result.continue_conversation = True
            elif _cc.enabled() and _cc.should_reopen(response_text):
                # Exclude the speaker the reply was just cast to: in a
                # satellite_pairings setup it's a different device than the mic
                # satellite, so JARVIS's own reply would otherwise read as
                # "media playing nearby" and suppress the very reopen below.
                _ext_media = self._media_playing_near(
                    reopen_device, exclude=reopen_speaker)
                if _ext_media:
                    jarvis_log("CONT", "no reopen: external media playing near "
                               f"{reopen_device}")
                else:
                    sat_ent = (_cc.satellite_for_device(self.hass, reopen_device)
                               if reopen_device else None)
                    if (cast_routed and reopen_speaker and sat_ent
                            and _cc.speaker_reopen_enabled()):
                        # The reply is playing on a SEPARATE speaker, not the
                        # mic-only satellite. HA's continue_conversation would
                        # reopen the mic based on the satellite's own (instant)
                        # playback — before the speaker finishes — so the mic
                        # would capture JARVIS's own reply. Instead JARVIS watches
                        # the speaker and reopens the mic only once it goes idle.
                        _cc.schedule_reopen(
                            self.hass, sat_ent, reopen_speaker, response_text)
                    else:
                        # Satellite plays the reply itself (or no separate
                        # speaker) — HA's built-in reopen timing is correct here.
                        # Grace the follow-up so the strict gate won't drop it.
                        # ``reopen_device`` is only set when a SEPARATE Cast speaker
                        # handled the reply; it stays None when the reply streamed
                        # (streaming_reply on) or the satellite spoke it itself —
                        # the common case — so fall back to THIS turn's own
                        # satellite device. Gracing None is a silent no-op, which
                        # left the owner's answer to JARVIS's own follow-up question
                        # dropped by the strict quiet-hours/media gate: JARVIS asked,
                        # reopened the mic, then ignored the reply (no response).
                        _reopen_dev = reopen_device or device_id
                        _cc.note_followup_expected(_reopen_dev)
                        jarvis_log("CONT", "continue_conversation=True "
                                   f"(sat plays; device={_reopen_dev})")
                        result.continue_conversation = True
            elif _cc.enabled():
                jarvis_log("CONT", "no reopen: reply did not invite a follow-up "
                           "(not a question/offer; follow-up mode off)")
        except Exception:
            pass
        return result


def _ha_kwargs(cls, **kwargs):
    """Keep only the kwargs that cls's constructor accepts. Home Assistant's LLM
    API changed fields across versions — 2026.8 moved the context out of
    ToolInput into LLMContext and dropped user_prompt — so we pass the
    intersection and stay compatible with old and new HA (v7.21.1). Never raises."""
    try:
        import inspect
        allowed = inspect.signature(cls).parameters
        return {k: v for k, v in kwargs.items() if k in allowed}
    except Exception:
        return kwargs
