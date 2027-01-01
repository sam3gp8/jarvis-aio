"""
JARVIS — Camera image analysis via Groq vision.

Smart about camera sources:
  - Frigate cameras → pulls event snapshot (high-res, cropped to detection)
    falls back to /latest.jpg if no recent event, then to standard snapshot
  - Nest cameras (Google Home-migrated, WebRTC) → uses event_media endpoint
    when a recent doorbell/motion event is available
  - Any other camera → standard async_get_image()

Also provides push-based auto-analysis helpers used by automations:
  - async_analyze_on_doorbell: listens for nest_event / doorbell events
  - async_analyze_on_frigate: listens for frigate/events MQTT new-person events
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re
from datetime import datetime, timezone
from typing import Optional

import aiohttp

from homeassistant.core import HomeAssistant, ServiceCall, Event, callback
from homeassistant.helpers import entity_registry as er, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import get_url

from .camera_backends import find_backend
from .camera_view import PUBLIC_AREA_PATTERNS as _PUBLIC_AREA_PATTERNS
from .const import JARVIS_PERSONA, DOMAIN
from .database import save_message
from .directive_helper import build_system_prompt
from .tts_helper import async_announce

try:
    from .recognition import (last_seen_at, recognition_context_string,
                              resident_present, corroborated_identity)
    _RECOGNITION_AVAILABLE = True
except ImportError:
    _RECOGNITION_AVAILABLE = False

_LOGGER = logging.getLogger(__name__)


async def camera_get_image(hass, *args, **kwargs):
    """Fetch a camera snapshot via HA's camera component.

    Imported lazily on purpose: ``homeassistant.components.camera`` pulls in that
    component's optional, native-backed deps (e.g. TurboJPEG). Importing it at
    module load would make the whole JARVIS integration fail to import anywhere
    those aren't installed (a bare test/CI env, or any install without the camera
    stack), even for code paths that never touch a camera. Deferring the import to
    call time keeps the integration importable and is harmless at runtime, where
    the camera component is already loaded by the time we grab a frame."""
    from homeassistant.components.camera import async_get_image
    return await async_get_image(hass, *args, **kwargs)


VISION_MODEL = "qwen/qwen3.6-27b"

# Minimum JPEG size — anything smaller is almost certainly a black/broken frame
MIN_IMAGE_SIZE = 2_000  # ~2 KB

# Cache of recent nest/frigate events keyed by camera entity_id
# {entity_id: {"event_id": str, "device_id": str, "ts": datetime, "source": "nest"|"frigate"}}
_EVENT_CACHE: dict[str, dict] = {}
EVENT_FRESH_SECONDS = 120  # events older than this are considered stale


# ─── Configurable model resolution (vision + camera-reasoning) ───────────────
def _camera_entry(hass: HomeAssistant):
    for entry in hass.config_entries.async_entries(DOMAIN):
        return entry
    return None


def _cfg_opt(hass: HomeAssistant, key: str, default=None):
    """Runtime-aware config read via the canonical resolver (runtime_config →
    config.json → options → data → default)."""
    from . import jarvis_config
    return jarvis_config.runtime_get(hass, _camera_entry(hass), key, default)


VISION_THINKING_MAX_TOKENS_DEFAULT = 1024

# ── Discretionary-vision rate limit (issue #421) ───────────────────────────────
# Automatic / event-triggered camera analyses (generic HA motion, auto event
# reviews) can burn through a provider's daily token budget — e.g. Groq's TPD
# cap — when they fire often. ``vision_min_interval`` (seconds; 0 = off, the
# default, so behaviour is unchanged unless opted in) sets a GLOBAL minimum gap
# between these DISCRETIONARY analyses. Explicit calls — the analyze_camera
# service / agent tool, doorbell presses, person-confirmation — are never
# throttled (they are things the user or a safety path asked for). The existing
# per-camera motion debounce still applies on top of this.
VISION_MIN_INTERVAL_DEFAULT = 0
_last_auto_vision_ts: float = float("-inf")


def _auto_vision_interval(hass: HomeAssistant) -> float:
    """Configured minimum seconds between discretionary vision analyses, or 0
    (off). Never raises; a non-numeric / negative value reads as off."""
    try:
        n = float(_cfg_opt(hass, "vision_min_interval", VISION_MIN_INTERVAL_DEFAULT) or 0)
    except (TypeError, ValueError):
        return 0.0
    return n if n > 0 else 0.0


def _claim_auto_vision_slot(hass: HomeAssistant, now: Optional[float] = None) -> bool:
    """For a DISCRETIONARY analysis: True if it may run now (and claims the slot),
    False if it falls within ``vision_min_interval`` of the last allowed one. A
    zero/unset interval always allows (behaviour unchanged). Single event loop +
    no await between the check and the claim, so no lock is needed. ``now`` is
    injectable for tests; production passes none and uses the monotonic clock."""
    global _last_auto_vision_ts
    interval = _auto_vision_interval(hass)
    if interval <= 0:
        return True
    import time as _time
    t = _time.monotonic() if now is None else float(now)
    if t - _last_auto_vision_ts < interval:
        return False
    _last_auto_vision_ts = t
    return True


def _vision_max_tokens(hass: HomeAssistant, base: int, thinking: bool) -> int:
    """Effective max_tokens for a vision-pipeline call. A thinking model spends
    part of the budget on internal reasoning before its answer, so with
    thinking on it needs the larger, configurable budget instead of the tight
    non-thinking default (`base`)."""
    if not thinking:
        return base
    try:
        n = int(_cfg_opt(hass, "vision_thinking_max_tokens", VISION_THINKING_MAX_TOKENS_DEFAULT))
        return n if n > 0 else VISION_THINKING_MAX_TOKENS_DEFAULT
    except Exception:
        return VISION_THINKING_MAX_TOKENS_DEFAULT


_PROVIDER_CACHE: dict = {}


def _base_url_cfg(hass: HomeAssistant) -> dict:
    """Endpoint config for provider construction. Reads config entries, so call
    it on the event loop and hand the result to :func:`_make_client`."""
    return {
        "custom_base_url": _cfg_opt(hass, "custom_base_url", ""),
        "ollama_base_url": _cfg_opt(hass, "ollama_base_url", ""),
        "llm_base_url": _cfg_opt(hass, "llm_base_url", ""),
    }


def _make_client(hass: HomeAssistant, provider: str, model: str, fallback,
                 base_cfg: dict | None = None):
    """
    Create an LLM provider for the given provider/model from current config.
    Returns `fallback` if creation isn't possible (missing key, error) so the
    camera pipeline degrades gracefully rather than failing.

    Successfully-created providers are cached by (provider, model, key, base_url)
    so repeated camera analyses reuse one client — constructing a provider does
    blocking SSL setup, so callers run this in an executor (see call sites) and
    the cache keeps that off the hot path.
    """
    try:
        if not provider or not model:
            return fallback
        from . import ha_secrets
        api_key = ha_secrets.get_provider_key_sync(provider)
        from .const import resolve_provider_base_url
        base_url = resolve_provider_base_url(
            base_cfg if base_cfg is not None else _base_url_cfg(hass), provider)
        # Ollama needs no key at all; Custom is explicitly allowed to have
        # none as long as its endpoint is configured.
        if not api_key and provider not in ("ollama", "custom"):
            return fallback
        if not api_key and provider == "custom" and not base_url:
            return fallback
        key = (provider, model, api_key, base_url or "")
        cached = _PROVIDER_CACHE.get(key)
        if cached is not None:
            return cached
        from .llm_provider import create_provider
        client = create_provider(provider, api_key, model, base_url)
        try:
            # Attribute this client's measured token usage to the vision tier, so
            # the cost telemetry's by_tier split counts camera/vision spend as
            # "vision" rather than "unknown" (MCU Tranche 1 — token cost
            # accounting). Best-effort: a provider factory must never fail on a
            # telemetry tag (a stubbed client in tests may not accept the attr).
            client.tier = "vision"
        except Exception:  # pragma: no cover - telemetry tag is best-effort
            pass
        _PROVIDER_CACHE[key] = client
        return client
    except Exception as exc:
        _LOGGER.warning(
            "camera: could not create %s/%s provider (%s) — using fallback",
            provider, model, exc,
        )
        return fallback


async def async_make_client(hass: HomeAssistant, provider: str, model: str, fallback):
    """Executor wrapper for :func:`_make_client` so async callers avoid blocking
    secrets/config file I/O on Home Assistant's event loop."""
    try:                                    # config-entry reads stay on the loop
        base_cfg = _base_url_cfg(hass)
    except Exception:
        base_cfg = {}                       # no custom endpoints → provider defaults
    return await hass.async_add_executor_job(
        _make_client, hass, provider, model, fallback, base_cfg)


# Cap concurrent camera LLM calls (issue #378). A vision/reasoning call runs the
# provider SDK in a Home Assistant executor (SyncWorker) thread and ties that
# thread up for its whole duration; a slow or hung provider (the issue's Gemini
# retry sitting in time.sleep) therefore holds a thread hostage. Without a cap,
# stacked analyses — many cameras, or repeated motion while a provider is slow —
# can occupy every executor thread and make HA unresponsive. This bounds how many
# executor threads camera analysis can ever hold at once; together with the
# per-request provider timeouts (llm_provider.PROVIDER_HTTP_TIMEOUT_S) a slow
# provider degrades vision gracefully instead of freezing the instance.
VISION_MAX_CONCURRENCY = 2
_VISION_SEMAPHORE = asyncio.Semaphore(VISION_MAX_CONCURRENCY)


async def _capped_camera_chat(hass: HomeAssistant, client, **chat_kwargs):
    """Run an LLM ``chat()`` in an executor under the camera concurrency cap
    (issue #378). Holds a semaphore slot for the real duration of the call, so the
    number of executor threads camera analysis can tie up is bounded no matter how
    slow the provider is."""
    async with _VISION_SEMAPHORE:
        return await hass.async_add_executor_job(
            lambda: client.chat(**chat_kwargs))


async def _vision_describe(hass, client, messages, model, thinking, camera_name=""):
    """Run the vision pass and return a cleaned description (<think> stripped).

    #520: a reasoning vision model (Qwen) may ignore the /no_think nudge on some
    turns and emit a <think> block that the tight non-thinking budget truncates,
    so _strip_think leaves nothing and the frame is skipped ("no usable view") —
    intermittently, depending on whether the model reasons that turn. When the
    no-think pass comes back empty, retry ONCE with the larger thinking budget so
    the model has room to finish reasoning AND still emit the description, which
    _strip_think then cleanly separates. Only the empty path pays the retry."""
    result = await _capped_camera_chat(
        hass, client, messages=messages,
        max_tokens=_vision_max_tokens(hass, 300, thinking),
        model_override=model or None, thinking=thinking)
    analysis = _strip_think((result.get("text") or "").strip())
    if not thinking and len(analysis) < 3:
        retry = await _capped_camera_chat(
            hass, client, messages=messages,
            max_tokens=_vision_max_tokens(hass, 300, True),
            model_override=model or None, thinking=False)
        retry_analysis = _strip_think((retry.get("text") or "").strip())
        if len(retry_analysis) >= 3:
            analysis = retry_analysis
            try:
                from .websocket import jarvis_log
                jarvis_log("CAMERA", f"{camera_name}: vision recovered on a "
                                     f"larger-budget retry ({model})")
            except Exception:
                pass
    return analysis


def _vision_model_rejects_images(exc) -> bool:
    """True when the error is the API refusing our image content because the
    configured vision model is text-only — e.g. Groq's
    'messages[1].content must be a string' 400 for gpt-oss / other LLMs."""
    return "must be a string" in str(exc)


def _no_think_suffix(model: str) -> str:
    """A vision-prompt suffix that stops a reasoning model from spending its
    whole token budget on hidden <think> and returning no visible description
    (#514).

    On the OpenAI-compatible Ollama path (provider 'openai' pointed at Ollama)
    we cannot send Ollama's native ``think: false`` option, and a reasoning
    vision model (Qwen3 / Qwen3-VL, DeepSeek-R1, …) otherwise emits a <think>
    block that exhausts the budget — `_strip_think` then removes the truncated
    reasoning and the analysis comes back empty ("no usable description"). The
    plain-English line steers any model; Qwen3 additionally honours the
    ``/no_think`` control token via its chat template. Models that don't think
    (gemma3, minicpm, ministral) are unaffected — they already answer directly."""
    base = ("\n\nAnswer directly with the description only. Do not output any "
            "reasoning, analysis, or <think> tags.")
    if "qwen" in (model or "").lower():
        base += " /no_think"
    return base


def _strip_think(text: str) -> str:
    """Remove model 'thinking' traces (e.g. Gemma/Qwen <think>…</think> or
    <|think|>…) that otherwise leave the real answer empty or unparseable."""
    if not text:
        return ""
    import re
    t = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    t = re.sub(r"<\|?think\|?>.*?<\|?/?think\|?>", "", t, flags=re.DOTALL | re.IGNORECASE)
    # A dangling, unterminated <think> with no closing tag — drop from it onward.
    t = re.sub(r"<\|?/?think\|?>.*$", "", t, flags=re.DOTALL | re.IGNORECASE)
    return t.strip()


def _parse_json_obj(raw: str):
    """Best-effort extraction of a JSON object from an LLM response."""
    import json as _json
    import re
    if not raw:
        return None
    s = _strip_think(raw).strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?", "", s).rstrip("`").strip()
    try:
        return _json.loads(s)
    except Exception:
        m = re.search(r"\{.*\}", s, re.DOTALL)
        if m:
            try:
                return _json.loads(m.group(0))
            except Exception:
                return None
    return None


def _guess_detection_type(prompt: str, analysis: str) -> str:
    al = (analysis or "").lower()
    if "person" in al or "someone" in al or "individual" in al:
        return "person"
    if "vehicle" in al or "car" in al or "truck" in al:
        return "vehicle"
    if "doorbell" in (prompt or "").lower() or "package" in al:
        return "doorbell"
    return "motion"


# Scene-severity rubric for the camera-reasoning model. Pulled out as a constant
# so the grading policy is reviewable and unit-testable without an LLM call.
# The headline rule (v9.78.0): being unrecognised is NOT by itself notable —
# ordinary passers-by and anyone in public space are routine, so JARVIS stops
# announcing every stranger (and every person out on the street) it ever sees.
_SCENE_SEVERITY_RUBRIC = (
    "Severity levels:\n"
    "- 'urgent': a genuine security concern — an unrecognised person "
    "approaching, lingering at, or standing at a door or entry; someone "
    "apparently trying to enter or tamper; a stranger ON the property at an "
    "unusual hour; a prowler. These are rare.\n"
    "- 'notable': worth a quiet heads-up but not alarming — a delivery, "
    "package, or mail dropped off or taken; an unrecognised person who comes "
    "ONTO the property or right up to the home (walking up a path, driveway, "
    "or steps; onto a porch; into a private yard) without yet engaging an "
    "entry.\n"
    "- 'routine': everything else — a recognised resident coming or going; a "
    "person, vehicle, or animal simply passing by on a street, sidewalk, road, "
    "or other public area, or merely visible in the distance or on a "
    "neighbouring property (ordinary passing foot or road traffic is routine "
    "EVEN IF the person is unrecognised); an empty or unchanged scene; a car "
    "parked or passing; a pet or wild animal; weather, shadows, lights, or "
    "normal indoor activity. When unsure, choose 'routine'.\n"
    "KEY RULE: being unrecognised is NOT by itself notable or urgent. Judge by "
    "what the person is DOING and WHERE — not merely that you can't name them. "
    "A person only rises to 'notable' or 'urgent' when they are on, entering, "
    "or actively engaging the property, or clearly behaving suspiciously. "
    "Anyone merely present, passing through, or out in public space — someone "
    "walking down the street or sidewalk, a neighbour, a passer-by, traffic — "
    "is 'routine', recognised or not. Do NOT announce ordinary passers-by.\n"
    "On an indoor camera when household residents are home and no alarm/breach is "
    "active, an unlabelled person is routine unless they are clearly behaving "
    "suspiciously.\n"
)

# Property-only scope (v9.80.0). When on (the default), JARVIS confines its
# attention to its own property and disregards anything beyond the boundary, so a
# street-facing camera doesn't narrate the public road at all. Reinforces the
# rubric's "passers-by are routine" with a harder instruction to ignore
# off-property activity entirely. Suppressed for a manual analyze (the user
# explicitly asked to look) and toggleable off via `camera_property_scope_only`.
_PROPERTY_SCOPE_DIRECTIVE = (
    "SCOPE — PROPERTY ONLY: consider only what happens ON this property — the home "
    "itself and its own grounds (yard, driveway, path, porch, entryways). Treat "
    "everything beyond the property line as out of scope: the street, road, "
    "sidewalk, a neighbour's property, vehicles parked or passing in the road, and "
    "anything in the far distance. Do NOT describe, flag, or raise the severity "
    "for people, vehicles, or activity that is off the property — judge the scene "
    "only by what occurs on it. If the only activity is off-property (someone "
    "walking down the street, a car driving past, a neighbour next door), the "
    "scene is 'routine' and there is nothing worth saying.\n"
)


def _property_scope_only(hass: HomeAssistant) -> bool:
    """Whether auto camera reviews are confined to the property (default True).
    'Unless specifically told otherwise': a manual analyze bypasses this, and the
    `camera_property_scope_only` option turns it off to watch public areas too.
    Never raises — on any config-read error it fails safe to property-only."""
    try:
        return bool(_cfg_opt(hass, "camera_property_scope_only", True))
    except Exception:
        return True


async def _reason_about_scene(
    hass: HomeAssistant,
    reasoning_client,
    reasoning_model: str,
    camera_name: str,
    description: str,
    det_type: str,
    covered: list | None = None,
    frigate_dets: dict | None = None,
    property_only: bool = True,
    public_areas: list | None = None,
    offsite_areas: list | None = None,
    boundary: str = "",
    beyond_property: bool = False,
    indoor: Optional[bool] = None,
    presence_line: str = "",
    recognition_line: str = "",
) -> dict:
    """
    Camera-reasoning step: interpret a raw vision description into a judgment.
    Returns {notable, severity, category, summary, speak, on_property}.

    ``public_areas`` / ``offsite_areas`` are the parts of this camera's view that
    are not the property (a named Street; a neighbouring lot), ``boundary`` is the
    floor-plan description of where the property ends in the frame, and
    ``beyond_property`` says the view reaches past the property line at all.

    ``on_property`` is the model's explicit verdict on whether anything described
    is on the home's own ground (None when it gave none). Under property-only
    scope an off-property-only scene is forced to routine/"empty" in code, so a
    car next door can neither be announced nor learned as a vehicle event here.

    On any failure this fails QUIET (routine, nothing spoken); genuine intrusions
    are handled by the separate always-on intrusion path.
    """
    now = datetime.now().strftime("%A %I:%M %p")
    context = ""
    try:
        from . import observer
        context = observer.get_recent_context(600) or ""
    except Exception:
        pass

    # Property-only scope: the generic directive, plus — when the floor plan tells
    # us this camera's view reaches a named public area (a Street / Easement the
    # owner drew) — an explicit callout naming it, so the boundary is grounded in
    # the floor plan rather than guessed from the image. (v9.81.0)
    scope_block = ""
    _off_all = [str(a) for a in list(public_areas or []) + list(offsite_areas or []) if a]
    if property_only:
        scope_block = _PROPERTY_SCOPE_DIRECTIVE
        if _off_all:
            scope_block += (
                "Per the home's floor plan, this camera's view extends over these "
                "areas that are NOT part of the property: "
                + ", ".join(_off_all) + ". Anything "
                "happening there — e.g. out on the street — is off-property and out "
                "of scope: do not describe, flag, or raise severity for it.\n"
            )
    # Where the property ends in this camera's frame, from the floor plan. Given
    # in both modes: even a manual look must not report a neighbour's car as being
    # in this home's driveway. (v9.130.0)
    if boundary:
        scope_block += "CAMERA VIEW (from the home's floor plan): " + boundary + "\n"
    # An explicit location verdict, so the code — not prose — can act on it.
    _locate = bool(property_only or boundary or beyond_property)
    if _locate:
        scope_block += (
            "LOCATION: never say something is in this home's driveway, yard or "
            "grounds unless the description places it on this home's property. If "
            "the description puts a vehicle or person on a street or a neighbouring "
            "property, the summary must say that. When nothing is happening on the "
            "property, set \"on_property\" to false and \"category\" to \"empty\", "
            "and word the summary so it cannot be misread — for example 'Nothing "
            "on the property; a car is parked on the neighbouring property.'\n"
        )
    system = (
        "You are JARVIS's camera-reasoning module. Given a description of what a "
        "camera saw, classify how much it warrants the resident's attention. "
        "Default to 'routine' — the large majority of footage is routine.\n"
        + _SCENE_SEVERITY_RUBRIC
        + scope_block
        + "You may be given Frigate object-detector ground truth: if the description "
        "claims a PERSON but Frigate reports NO person, treat it as a likely false "
        "positive (a shadow, reflection, or headlight — very common in night or "
        "infrared footage) and choose 'routine'.\n"
        "Respond with ONLY a JSON object: "
        '{"severity": "urgent|notable|routine", '
        '"notable": true|false, '
        + ('"on_property": true|false, ' if _locate else "")
        + '"category": "delivery|package|mail|person|known_resident|vehicle|animal|empty|other", '
        '"summary": "<one concise factual sentence for the log>", '
        '"speak": "<what JARVIS should say aloud, in his voice, ONLY if severity is urgent or notable; otherwise an empty string>"}'
    )
    # Pin the human-readable values to the household language (#341). The vision
    # analysis is already language-forced (build_system_prompt), but this
    # reasoning summary is what gets stored as scene/observer memory and later
    # recalled in chat — so a drift here surfaces as a foreign-language camera
    # line in an otherwise on-language reply. Keep the JSON keys + enum values
    # English so parsing is unaffected.
    try:
        from .language import language_name
        _lname = language_name(hass)
        if _lname:
            system += (
                f'\nWrite the "summary" and "speak" values in {_lname}. Keep the '
                'JSON keys and the severity/category enum values exactly as '
                'specified (in English).'
            )
    except Exception:
        pass
    fg_line = ""
    if frigate_dets:
        _present = [l for l, v in frigate_dets.items() if v]
        if "person" in frigate_dets and not frigate_dets["person"]:
            fg_line = ("Frigate detector: NO person"
                       + (f" (currently sees: {', '.join(_present)})" if _present else "")
                       + "\n")
        elif _present:
            fg_line = f"Frigate detector currently sees: {', '.join(_present)}\n"
        else:
            fg_line = "Frigate detector: nothing detected\n"
        if beyond_property and _present:
            # Whole-frame detections: true of a car on the street or next door too.
            fg_line = (fg_line.rstrip("\n")
                       + " (anywhere in the frame, including beyond the property "
                       "line — this alone does not place it on the property)\n")
    # Areas in view, marking any the floor plan says are off-property so the model
    # reads the boundary from the plan, not the pixels.
    areas_line = ""
    if covered or offsite_areas:
        _pub_l = {str(p).strip().lower() for p in (public_areas or [])}
        _off_l = {str(p).strip().lower() for p in (offsite_areas or [])}
        _parts, _seen = [], set()
        for c in list(covered or []) + list(offsite_areas or []):
            if not c or str(c).strip().lower() in _seen:
                continue
            _seen.add(str(c).strip().lower())
            label = str(c)
            if str(c).strip().lower() in _pub_l:
                label += " [public — NOT the property]"
            elif str(c).strip().lower() in _off_l:
                label += " [NOT the property]"
            _parts.append(label)
        if _parts:
            areas_line = f"Areas in view: {', '.join(_parts)}\n"
    # Presence / recognition / placement context, so the triage step does not
    # escalate an unlabelled resident on an indoor or entry camera into a
    # "stranger" (#41). Each line is best-effort and omitted when unknown/empty.
    loc_line = ""
    if indoor is True:
        loc_line = "Camera location: indoor\n"
    elif indoor is False:
        loc_line = "Camera location: outdoor\n"
    presence_l = f"Household presence: {presence_line.strip()}\n" if presence_line and presence_line.strip() else ""
    recog_l = f"Face recognition: {recognition_line.strip()}\n" if recognition_line and recognition_line.strip() else ""
    user = (
        f"Camera: {camera_name}\n"
        + areas_line
        + loc_line
        + f"Time: {now}\n"
        f"Detection: {det_type}\n"
        + fg_line
        + presence_l
        + recog_l
        + f"Vision description: {description}\n"
        + (f"\nRecent home activity:\n{context}" if context and context != "quiet — no notable recent activity" else "")
    )
    try:
        result = await _capped_camera_chat(
            hass, reasoning_client,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_tokens=220,
            temperature=0.3,
            model_override=reasoning_model or None,
            # thinking left unset (None): the camera-reasoning model isn't
            # the vision toggle's model, and some models (e.g. gemini-3.8-
            # flash) 400 on the "minimal" level we'd otherwise send —
            # leave it unset so it applies its own default.
        )
        data = _parse_json_obj((result.get("text") or "").strip())
        if isinstance(data, dict):
            speak = str(data.get("speak", "") or "").strip()
            severity = str(data.get("severity", "") or "").strip().lower()
            notable = bool(data.get("notable", severity in ("urgent", "notable")))
            if severity not in _SEV_RANK:
                severity = "notable" if notable else "routine"
            category = str(data.get("category", det_type) or det_type)
            on_property = _as_tristate(data.get("on_property"))
            # Property-only scope, decided in code: the model says nothing
            # described is on this home's ground → it is not this home's event.
            # It cannot be announced, and it is filed as "empty" so a car next
            # door is not learned or remembered as a vehicle on this property.
            # An "urgent" verdict is left alone — fail toward alerting.
            if property_only and on_property is False and severity != "urgent":
                severity, notable, speak, category = "routine", False, "", "empty"
            return {
                "notable": notable,
                "severity": severity,
                "category": category,
                "summary": (str(data.get("summary", "") or description))[:300],
                "speak": speak or None,
                "on_property": on_property,
            }
    except Exception as exc:
        _LOGGER.warning("camera: reasoning step failed (%s) — failing quiet", exc)

    # Fallback: the reasoning step produced nothing usable. Fail QUIET — treat as
    # routine and don't announce. A broken or empty analysis must not spam the
    # resident; genuine intrusions are handled by the separate always-on
    # intrusion path, not this scene narration. (v7.94.0)
    return {"notable": False, "severity": "routine", "category": det_type,
            "summary": description or "", "speak": None, "on_property": None}


def _as_tristate(value) -> Optional[bool]:
    """A model's true/false field as True / False, or None when it gave neither
    (missing, null, or anything else) — never guess a verdict that wasn't made."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("true", "yes"):
            return True
        if v in ("false", "no"):
            return False
    return None


# ─── Utility: detect camera integration ──────────────────────────────────────

def _disabled_cameras() -> set:
    """Entity ids the user has switched OFF in Settings -> Cameras. These are
    the cameras JARVIS must NOT use (v7.0.0)."""
    try:
        from . import jarvis_config
        val = jarvis_config.get("disabled_cameras")
        if isinstance(val, str) and val.strip():
            import json
            val = json.loads(val)
        if isinstance(val, (list, tuple)):
            return {str(x) for x in val}
    except Exception:
        pass
    return set()


def active_camera_states(hass) -> list:
    """Camera states the user has enabled. No disabled entries => every camera;
    all disabled => none. The single gate for every place JARVIS enumerates
    cameras (event watch, cognition, package watch)."""
    try:
        disabled = _disabled_cameras()
        return [s for s in hass.states.async_all("camera") if s.entity_id not in disabled]
    except Exception:
        return []


def active_cameras(hass) -> list:
    """Entity ids of the cameras the user has enabled."""
    return [s.entity_id for s in active_camera_states(hass)]


def camera_enabled(entity_id) -> bool:
    return str(entity_id) not in _disabled_cameras()


def _camera_integration(hass: HomeAssistant, entity_id: str) -> str:
    """
    Return 'frigate', 'nest', or 'other' based on which integration owns the
    camera entity.
    """
    reg = er.async_get(hass)
    entry = reg.async_get(entity_id)
    if entry is None:
        return "other"
    if entry.platform == "frigate":
        return "frigate"
    if entry.platform == "nest":
        return "nest"
    return "other"


def _camera_friendly_name(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    if state:
        name = state.attributes.get("friendly_name")
        if name:
            return name
    reg = er.async_get(hass)
    entry = reg.async_get(entity_id)
    if entry:
        return entry.name or entry.original_name or entity_id
    return entity_id


# ─── Spoken-reference → camera entity resolution (#541) ──────────────────────
# A small on-device model (and a voice pipeline that spells "5" as "five", or a
# TTS proxy that rewrites digits) rarely emits a valid camera entity_id. It
# guesses: ``camera.five`` for "cam 5", ``camera.garage`` for "the garage
# camera" — entities that do not exist — and the look fails or lands on nothing.
# These helpers resolve a loose spoken reference to a real camera so the look
# lands on the right feed, and return the available list when it genuinely
# cannot, so the model can retry with a real id instead of guessing again.

# Number WORDS → digits, English + German (the two languages in the report).
_NUM_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12",
    "null": "0", "eins": "1", "ein": "1", "eine": "1", "zwei": "2", "drei": "3",
    "vier": "4", "fünf": "5", "fuenf": "5", "sechs": "6", "sieben": "7",
    "acht": "8", "neun": "9", "zehn": "10", "elf": "11", "zwölf": "12",
    "zwoelf": "12",
}

# Words that carry no camera identity — the noun itself, articles/prepositions,
# and the command verbs a spoken reference often drags in ("check the garage
# camera"). Stripped before number / area matching so "check cam four" reduces
# to the number 4 and "the garage camera" to "garage" (English + German).
_CAM_WORDS = {"cam", "cams", "camera", "cameras", "kamera", "kameras",
              "feed", "feeds"}
_CAM_STOP = _CAM_WORDS | {
    "the", "a", "an", "in", "on", "at", "of", "my", "please",
    "der", "die", "das", "den", "dem", "im", "auf", "vor", "von", "mal", "bitte",
    # command verbs that ride along on a spoken reference
    "check", "checks", "show", "look", "see", "watch", "view", "get", "go",
    "prüfe", "pruefe", "prüf", "pruef", "schau", "schaue", "zeig", "zeige",
    "guck", "gucke", "sieh",
}


def _norm_cam(s: str) -> str:
    """Lowercase, drop a ``camera.`` prefix, flatten ``._-`` to spaces, and map
    number words to digits token-wise. Pure; the shared normaliser for both the
    reference and each candidate so they compare on equal terms."""
    s = (s or "").strip().lower()
    if s.startswith("camera."):
        s = s[len("camera."):]
    s = re.sub(r"[._\-]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    return " ".join(_NUM_WORDS.get(t, t) for t in s.split(" "))


def resolve_camera(ref: str, cameras: list) -> Optional[str]:
    """Resolve a loose spoken reference to exactly one camera entity_id, or
    ``None`` when nothing matches *or* the match is ambiguous.

    ``cameras`` is a list of ``{"entity_id", "name", "area"}`` dicts. Pure — no
    hass, no I/O — so the matching rules are unit-testable directly. Returns a
    result only when it is unambiguous; a tie resolves to ``None`` so the caller
    asks rather than guesses. Match order, most specific first:

      1. exact entity_id, with or without the ``camera.`` domain;
      2. exact normalised match against a camera's id or friendly name
         ("Kamera 4" ≡ "kamera vier" ≡ "cam 4");
      3. a bare number ("5", "five", "cam 5") → the one camera whose id or name
         carries that number as a whole token;
      4. an area / name reference ("garage", "the garage camera") → the one
         camera whose friendly name or HA area contains every content token.
    """
    if not ref or not cameras:
        return None
    raw = str(ref).strip().lower()
    by_id = {}
    for c in cameras:
        eid = c.get("entity_id")
        if eid:
            by_id[eid.lower()] = eid
    # 1. exact entity_id (as given, or with the domain added)
    if raw in by_id:
        return by_id[raw]
    if ("camera." + raw) in by_id:
        return by_id["camera." + raw]

    rn = _norm_cam(ref)
    if not rn:
        return None

    views = []
    for c in cameras:
        eid = c.get("entity_id")
        if not eid:
            continue
        views.append((
            eid,
            _norm_cam(eid),
            _norm_cam(c.get("name", "")),
            _norm_cam(c.get("area", "")),
        ))

    def _unique(ids):
        ids = list(dict.fromkeys(ids))
        return ids[0] if len(ids) == 1 else None

    # 2. exact normalised match on id or friendly name
    hit = _unique([eid for (eid, idn, name, _a) in views if rn in (idn, name)])
    if hit:
        return hit

    # Split the reference into numbers vs. identifying words (filler dropped).
    parts = rn.split()
    nums = [t for t in parts if t.isdigit()]
    content = [t for t in parts if t not in _CAM_STOP and not t.isdigit()]

    # 3. a number reference ("5", "cam 5", "check camera five") with no other
    #    identifying word → the one camera carrying that number as a whole token
    if len(nums) == 1 and not content:
        num = nums[0]
        hit = _unique([
            eid for (eid, idn, name, _a) in views
            if re.search(rf"\b{num}\b", idn) or re.search(rf"\b{num}\b", name)
        ])
        if hit:
            return hit

    # 4. an area / name reference ("garage", "the garage camera") → the one
    #    camera whose friendly name or HA area contains every content token
    if content:
        hit = _unique([
            eid for (eid, _idn, name, area) in views
            if all(t in (set(name.split()) | set(area.split())) for t in content)
        ])
        if hit:
            return hit

    return None


def _camera_area_name(hass: HomeAssistant, entity_id: str) -> str:
    """The HA area NAME for a camera (via its entity/device), ``""`` if none.
    Used only for loose reference matching; never raises."""
    try:
        from .audio_routing import entity_area
        from homeassistant.helpers import area_registry as ar
        aid = entity_area(hass, entity_id)
        if not aid:
            return ""
        reg = ar.async_get(hass)
        area = reg.async_get_area(aid)
        return (getattr(area, "name", None) or aid) or ""
    except Exception:
        return ""


def _camera_catalog(hass: HomeAssistant) -> list:
    """Every enabled camera as ``{entity_id, name, area}`` for resolution and for
    listing choices back to the model. Never raises."""
    out = []
    for s in active_camera_states(hass):
        eid = s.entity_id
        out.append({
            "entity_id": eid,
            "name": _camera_friendly_name(hass, eid),
            "area": _camera_area_name(hass, eid),
        })
    return out


def resolve_camera_entity(hass: HomeAssistant, ref: str):
    """Map a spoken/guessed camera reference to a real entity to analyse.

    Returns ``(entity_id, None)`` on a confident resolution, or
    ``(None, [names])`` listing the available cameras when nothing matched — so
    the tool can answer with real choices instead of failing on a hallucinated
    id. A reference that is already a live ``camera.*`` entity wins outright (an
    explicit look honours exactly what was asked, enabled-list or not). Never
    raises."""
    ref = str(ref or "").strip()
    try:
        if ref.startswith("camera.") and hass.states.get(ref) is not None:
            return ref, None
    except Exception:
        pass
    cams = _camera_catalog(hass)
    hit = resolve_camera(ref, cams)
    if hit:
        return hit, None
    return None, [c["name"] or c["entity_id"] for c in cams]


# ─── Frigate-specific fetch ──────────────────────────────────────────────────

def _frigate_camera_name(entity_id: str) -> str:
    """
    Frigate entities are named like 'camera.front_door'. Frigate's API uses the
    camera name without the 'camera.' prefix and with original casing. HA
    lowercases entity IDs, but Frigate is case-insensitive on most endpoints.
    """
    return entity_id.split(".", 1)[-1]


async def _fetch_frigate_image(
    hass: HomeAssistant, entity_id: str, *, crop: bool = False
) -> Optional[bytes]:
    """
    Try Frigate's higher-quality endpoints in order:
      1. Recent event snapshot (cropped to detection, best quality)
      2. Latest full frame
      3. None — caller should fall back to HA's standard snapshot

    Uses HA's internal URL. The /api/frigate/notifications/... endpoint is
    public (no auth). The /api/frigate/{cam}/latest.jpg endpoint requires
    the Frigate integration to be configured with unauthenticated access
    or we need to fall through to the default snapshot.

    When ``crop`` is True, request Frigate's face-cropped snapshot
    (``snapshot.jpg?crop=1``) first and fall back to the uncropped frame on a
    non-200 or empty response — so auto-enrolled reference photos and pinned
    face cards show the actual person instead of a ~25–40px silhouette in a
    wide-angle room shot.
    """
    session = async_get_clientsession(hass)
    try:
        base_url = get_url(hass, allow_internal=True, prefer_external=False)
    except Exception:
        base_url = "http://127.0.0.1:8123"

    camera = _frigate_camera_name(entity_id)
    if crop and (_EVENT_CACHE.get(entity_id) or {}).get("label", "person") != "person":
        return None   # the last event was a car or a pet, not the person wanted

    async def _grab(url: str) -> Optional[bytes]:
        try:
            async with session.get(
                url, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    if len(data) > MIN_IMAGE_SIZE:
                        _LOGGER.debug(
                            "JARVIS: got Frigate event snapshot (%d bytes)", len(data))
                        return data
                else:
                    _LOGGER.debug(
                        "JARVIS: Frigate event snapshot returned %d", resp.status)
        except Exception as exc:
            _LOGGER.debug("JARVIS: Frigate event snapshot failed: %s", exc)
        return None

    # 1. Try cached event snapshot — best quality, event-cropped, public endpoint
    cached = _EVENT_CACHE.get(entity_id)
    if cached and cached.get("source") == "frigate":
        age = (datetime.now(timezone.utc).replace(tzinfo=None) - cached["ts"]).total_seconds()
        if age < EVENT_FRESH_SECONDS:
            event_id = cached.get("event_id")
            if event_id:
                base = f"{base_url}/api/frigate/notifications/{event_id}/snapshot.jpg"
                if crop:
                    data = await _grab(base + "?crop=1")
                    if data:
                        return data
                data = await _grab(base)
                if data:
                    return data

    return None


# ─── Nest event-media fetch ──────────────────────────────────────────────────

async def _fetch_nest_event_image(
    hass: HomeAssistant, entity_id: str
) -> Optional[bytes]:
    """
    Fetch the event snapshot from the Nest integration's event_media endpoint.
    Only works if a recent doorbell/motion event is cached.

    Uses the HTTP API with no auth headers — inside HA core, the aiohttp
    session shares the same auth context when hitting 127.0.0.1. If that
    fails (which it often does for authenticated endpoints), tries the
    Nest integration's Python API directly.
    """
    cached = _EVENT_CACHE.get(entity_id)
    if not cached or cached.get("source") != "nest":
        return None

    age = (datetime.now(timezone.utc).replace(tzinfo=None) - cached["ts"]).total_seconds()
    if age >= EVENT_FRESH_SECONDS:
        _LOGGER.debug("JARVIS: Nest event too old (%ds) for %s", int(age), entity_id)
        return None

    device_id = cached.get("device_id")
    event_id  = cached.get("event_id")
    if not device_id or not event_id:
        return None

    # Preferred: use the Nest integration's in-process API.
    # The integration stores its data at hass.data["nest"].
    try:
        nest_data = hass.data.get("nest")
        if nest_data:
            # Iterate subscribers to find device event media
            for sub in getattr(nest_data, "subscribers", []):
                try:
                    device = sub.device_manager.devices.get(device_id)
                    if device:
                        # Newer Nest integration exposes event media via MediaStore
                        media_store = getattr(sub, "media_store", None)
                        if media_store:
                            media = await media_store.async_get_media(device_id, event_id)
                            if media and hasattr(media, "contents"):
                                data = media.contents
                                if data and len(data) > MIN_IMAGE_SIZE:
                                    _LOGGER.debug(
                                        "JARVIS: got Nest media via Python API (%d bytes)",
                                        len(data),
                                    )
                                    return data
                except Exception as inner_exc:
                    _LOGGER.debug("JARVIS: Nest Python API error: %s", inner_exc)
    except Exception as exc:
        _LOGGER.debug("JARVIS: Nest hass.data access failed: %s", exc)

    _LOGGER.debug(
        "JARVIS: Nest event media not retrievable via in-process API — "
        "live snapshot fallback will be attempted."
    )
    return None


# ─── Unified snapshot function ───────────────────────────────────────────────

async def _prewarm_stream(hass: HomeAssistant, entity_id: str, settle: float = 2.5) -> bool:
    """
    Wake an on-demand stream so a live frame can be grabbed. Nest (and other
    WebRTC/RTSP) cameras don't keep a stream running when nobody is viewing —
    that's the "click the camera first" behaviour. Requesting the stream here
    mirrors that click. Best-effort: any failure is non-fatal.
    """
    try:
        from homeassistant.components import camera as ha_camera
        req = getattr(ha_camera, "async_request_stream", None)
        if req is not None:
            try:
                await req(hass, entity_id, fmt="hls")
            except TypeError:
                await req(hass, entity_id, "hls")  # older positional signature
            await asyncio.sleep(settle)
            return True
        # Fallback: resolving the stream source can be enough to spin it up.
        src = getattr(ha_camera, "async_get_stream_source", None)
        if src is not None:
            url = await src(hass, entity_id)
            if url:
                await asyncio.sleep(settle)
                return True
    except Exception as exc:
        _LOGGER.debug("JARVIS: stream pre-warm failed for %s: %s", entity_id, exc)
    return False


def frame_stats(jpeg_bytes: bytes) -> Optional[tuple]:
    """(mean_luma, stddev_luma, width, height) or None if Pillow can't read it."""
    try:
        import io
        from PIL import Image, ImageStat
        img = Image.open(io.BytesIO(jpeg_bytes)).convert("L")
        stat = ImageStat.Stat(img)
        return (stat.mean[0], stat.stddev[0], img.width, img.height)
    except Exception:
        return None


def _looks_blank(jpeg_bytes: bytes) -> bool:
    """
    Best-effort detection of a near-uniform black frame — what an idle Nest
    WebRTC stream tends to return. Uses Pillow if available; if it isn't, we
    can't tell and return False (never reject on this basis). Thresholds are
    conservative so a genuinely dark night scene (which still has sensor noise
    / variance) is NOT treated as blank.
    """
    s = frame_stats(jpeg_bytes)
    if s is None:
        return False
    mean, std = s[0], s[1]
    return mean < 12 and std < 8


# A "successful" snapshot this small from a streaming camera is a placeholder
# thumbnail or filler, not a real frame (v6.46.3 — diagnosed from a live 2KB
# / 13ms "OK" that rendered as a black tile). Real frames are tens of KB.
SMALL_SUSPECT_SIZE = 12_000


async def probe_camera(hass: HomeAssistant, entity_id: str) -> dict:
    """
    Diagnostic mirror of _get_best_image: walks the same tiers but reports
    WHAT happened at each — backend match, backend fetch, standard snapshot,
    blank check, stream-wake retry — with reasons and timings. Built for the
    panel's camera DIAG button (v6.46.2), after three rounds of debugging
    blank Nest tiles blind. Keep the tier order in sync with _get_best_image.
    """
    import time as _t
    t0 = _t.monotonic()
    out: dict = {"entity_id": entity_id, "tiers": []}

    # Source override (v6.47.0): probe what frames actually come from.
    source = resolve_camera_source(hass, entity_id)
    if source != entity_id:
        out["override"] = source
        out["tiers"].append(["override",
                             f"frames sourced from {source} (camera_overrides)"])
        entity_id = source

    st = hass.states.get(entity_id)
    out["state"] = st.state if st else "MISSING"
    out["available"] = bool(st) and st.state != "unavailable"
    attrs = (st.attributes if st else {}) or {}
    out["attrs"] = {
        "brand": attrs.get("brand"), "model": attrs.get("model_name"),
        "supported_features": attrs.get("supported_features"),
        "frontend_stream_type": str(attrs.get("frontend_stream_type") or ""),
    }
    try:
        reg = er.async_get(hass)
        entry = reg.async_get(entity_id)
        out["platform"] = entry.platform if entry else None
    except Exception:
        out["platform"] = None

    if not out["available"]:
        out["verdict"] = ("entity missing from HA" if not st
                          else "entity UNAVAILABLE in HA — fix the source "
                               "integration first (nothing JARVIS can fetch)")
        out["elapsed_ms"] = int((_t.monotonic() - t0) * 1000)
        return out

    # Tier 1 — specialised backend
    backend = None
    try:
        backend = find_backend(hass, entity_id)
    except Exception as exc:
        out["tiers"].append(["backend-match", f"error: {exc}"])
    if backend:
        try:
            data = await backend.fetch_best_image(hass, entity_id, _EVENT_CACHE)
            if data:
                out["tiers"].append([f"backend:{backend.name}", f"OK {len(data)//1024}KB"])
                out["verdict"] = f"frames available via {backend.name} backend"
                out["elapsed_ms"] = int((_t.monotonic() - t0) * 1000)
                return out
            cached = _EVENT_CACHE.get(entity_id)
            out["tiers"].append([f"backend:{backend.name}",
                                 "no image — no recent event media cached"
                                 if not cached else "no image — cached event unusable"])
        except Exception as exc:
            out["tiers"].append([f"backend:{backend.name}", f"error: {exc}"])
    else:
        out["tiers"].append(["backend-match", "none (generic camera path)"])

    # Tier 2 — standard HA snapshot
    image = None
    tiny_first = None
    try:
        image = await camera_get_image(hass, entity_id, timeout=8)
        c = image.content if (image and image.content) else b""
        fs = frame_stats(c)
        lum = f" · lum μ{fs[0]:.0f} σ{fs[1]:.0f} {fs[2]}×{fs[3]}" if fs else ""
        if len(c) <= MIN_IMAGE_SIZE:
            out["tiers"].append(["snapshot", f"too small ({len(c)}B)"])
        elif _looks_blank(c):
            out["tiers"].append(["snapshot", f"BLANK frame ({len(c)//1024}KB{lum}) — "
                                             "camera idle, black filler"])
        elif len(c) <= SMALL_SUSPECT_SIZE:
            tiny_first = c
            out["tiers"].append(["snapshot",
                                 f"SUSPECT: only {len(c)//1024}KB{lum} — placeholder-"
                                 "sized, not a real frame; trying stream wake"])
        else:
            out["tiers"].append(["snapshot", f"OK {len(c)//1024}KB{lum}"])
            out["verdict"] = "frames available via standard snapshot"
            out["elapsed_ms"] = int((_t.monotonic() - t0) * 1000)
            return out
    except Exception as exc:
        out["tiers"].append(["snapshot", f"error: {type(exc).__name__}: {exc}"])

    # Tier 3 — wake the on-demand stream, retry once
    try:
        await _prewarm_stream(hass, entity_id)
        image = await camera_get_image(hass, entity_id, timeout=10)
        c = image.content if (image and image.content) else b""
        fs = frame_stats(c)
        lum = f" · lum μ{fs[0]:.0f} σ{fs[1]:.0f} {fs[2]}×{fs[3]}" if fs else ""
        if len(c) > MIN_IMAGE_SIZE and not _looks_blank(c) and \
                (not tiny_first or len(c) > len(tiny_first)):
            out["tiers"].append(["wake-retry", f"OK {len(c)//1024}KB{lum}"])
            out["verdict"] = "frames available after stream wake (slow path)"
        elif tiny_first:
            out["tiers"].append(["wake-retry", f"no better ({len(c)}B{lum})"])
            out["verdict"] = ("only a placeholder-sized frame available — the "
                              "camera/HA is serving a thumbnail, not real video. "
                              + _no_frame_verdict(out))
        else:
            out["tiers"].append(["wake-retry", f"still unusable ({len(c)}B{lum})"])
            out["verdict"] = _no_frame_verdict(out)
    except Exception as exc:
        out["tiers"].append(["wake-retry", f"error: {type(exc).__name__}: {exc}"])
        out["verdict"] = (("only a placeholder-sized frame available. "
                           + _no_frame_verdict(out)) if tiny_first
                          else _no_frame_verdict(out))

    out["elapsed_ms"] = int((_t.monotonic() - t0) * 1000)
    return out


def _no_frame_verdict(out: dict) -> str:
    if out.get("platform") == "nest":
        return ("NO FRAME from any tier. Nest cameras only yield event media "
                "after a motion/doorbell event, and WebRTC-only models can't "
                "snapshot while idle — walk in front of it, then probe again. "
                "If that still fails, check the Google Nest integration's "
                "event subscriptions (Pub/Sub).")
    return "NO FRAME from any tier — check the camera's source integration."


def display_name(entity_id: str, friendly: Optional[str],
                 names: Optional[dict]) -> str:
    """JARVIS-only camera display name (v6.48.0): the `camera_names` runtime
    map wins, else the HA friendly name, else the entity id. Blank or
    non-string custom names are ignored — they mean 'revert'."""
    n = (names or {}).get(entity_id)
    if isinstance(n, str) and n.strip():
        return n.strip()
    return friendly or entity_id


def merge_camera_name(names: Optional[dict], entity_id: str,
                      new_name: Optional[str]) -> dict:
    """Pure read-modify-write for the camera_names map: a non-blank name sets
    the entry; blank/None removes it (revert to the HA name). Returns a new
    dict — callers persist it."""
    out = dict(names or {})
    if isinstance(new_name, str) and new_name.strip():
        out[entity_id] = new_name.strip()
    else:
        out.pop(entity_id, None)
    return out


def resolve_camera_source(hass: HomeAssistant, entity_id: str) -> str:
    """
    v6.47.0: honor the `camera_overrides` runtime map — {original: source}.
    Built for Nest cameras restreamed through go2rtc/Frigate: HA's native
    Nest path serves expiring WebRTC streams and placeholder snapshots, so
    the override lets the Nest entity keep its identity (chips, doorbell
    events, names) while every FRAME quietly comes from the restream twin.
    Falls back to the original if the target doesn't exist.
    """
    try:
        from . import jarvis_config
        ov = jarvis_config.get("camera_overrides", {}) or {}
        target = ov.get(entity_id)
        if target and target != entity_id and hass.states.get(target):
            return str(target)
    except Exception:
        pass
    return entity_id


async def _get_best_image(
    hass: HomeAssistant,
    entity_id: str,
    *,
    prefer_live: bool = False,
) -> Optional[bytes]:
    """
    Try the best source for this camera type, fall back to standard snapshot.
    Returns raw JPEG bytes or None if nothing worked.

    Uses the camera_backends registry so new camera systems (UniFi, Reolink,
    Blue Iris, anything future) can be added without modifying this function.

    When ``prefer_live=True`` (used by package monitoring, which inspects
    current porch state and compares independent frames across a confirmation
    beat), a live HA snapshot is tried BEFORE any cached backend event image so
    a frozen Frigate/Nest event snapshot isn't re-read across checks. Idle
    on-demand cameras (Nest WebRTC) still fall back to fresh event media if the
    live snapshot is blank or unavailable.
    """
    # 0. Source override (v6.47.0) — restreamed twins take over frame duty.
    entity_id = resolve_camera_source(hass, entity_id)

    async def _try_backend() -> Optional[bytes]:
        backend = find_backend(hass, entity_id)
        if not backend:
            return None
        try:
            data = await backend.fetch_best_image(hass, entity_id, _EVENT_CACHE)
            if data:
                _LOGGER.debug(
                    "JARVIS: got image via backend '%s' (%d bytes)",
                    backend.name, len(data),
                )
                return data
            _LOGGER.debug(
                "JARVIS: backend '%s' returned no image — falling back to standard snapshot",
                backend.name,
            )
        except Exception as exc:
            _LOGGER.debug(
                "JARVIS: backend '%s' error: %s — falling back",
                backend.name, exc,
            )
        return None

    # 1. Try the appropriate specialised backend (Frigate, Nest, etc.) unless
    #    the caller specifically wants the current live frame first.
    if not prefer_live:
        data = await _try_backend()
        if data:
            return data

    # 2. Standard HA snapshot. On-demand streams (Nest WebRTC) return black when
    #    idle, so: grab → if blank/too-small, wake the stream and retry once.
    # v6.46.3: a first-pass frame under SMALL_SUSPECT_SIZE is treated as a
    # placeholder even when not literally black (live diagnosis: 2KB/13ms
    # "OK" frames rendering as black tiles) — wake and retry for a real one,
    # keeping the tiny frame only as a last resort.
    def _usable(img, min_size=MIN_IMAGE_SIZE) -> Optional[bytes]:
        c = img.content if (img and img.content) else b""
        if len(c) > min_size and not _looks_blank(c):
            return c
        return None

    image = None
    try:
        image = await camera_get_image(hass, entity_id, timeout=10)
    except Exception as exc:
        _LOGGER.debug("JARVIS: first snapshot attempt failed for %s: %s", entity_id, exc)

    good = _usable(image, min_size=SMALL_SUSPECT_SIZE) if image else None
    if good:
        return good
    tiny_first = _usable(image) if image else None   # small-but-nonblank fallback

    # When prefer_live missed (e.g. idle Nest WebRTC returning blank), give the
    # fresh backend event media a chance before paying a stream-wake delay.
    if prefer_live:
        data = await _try_backend()
        if data and not _looks_blank(data):
            return data

    # Blank, empty, tiny, or errored — wake the on-demand stream, try once more.
    _LOGGER.info(
        "JARVIS: %s snapshot blank/tiny/empty — waking stream and retrying", entity_id,
    )
    await _prewarm_stream(hass, entity_id)
    try:
        image = await camera_get_image(hass, entity_id, timeout=15)
        good = _usable(image) if image else None
        if good and (not tiny_first or len(good) > len(tiny_first)):
            return good
        if tiny_first:
            _LOGGER.debug(
                "JARVIS: %s wake retry no better — returning tiny first frame "
                "(%dB, likely placeholder)", entity_id, len(tiny_first))
            return tiny_first
        # Still unusable. Returning a black frame makes the vision model
        # hallucinate "obstructed", so signal a clean failure instead.
        size = len(image.content) if (image and image.content) else 0
        _LOGGER.warning(
            "JARVIS: %s still blank/empty after stream wake (%d bytes) — "
            "on-demand WebRTC camera with no active stream?",
            entity_id, size,
        )
    except Exception as exc:
        _LOGGER.error("JARVIS: snapshot retry failed for %s: %s", entity_id, exc)

    return None


# ─── Multi-frame (temporal) capture ──────────────────────────────────────────

def _downscale_jpeg(jpeg_bytes: bytes, max_dim: int = 1024) -> bytes:
    """Shrink a frame so its longest side is <= max_dim, cutting vision tokens.
    Uses Pillow if available; returns the original bytes if it isn't or on error."""
    try:
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(jpeg_bytes))
        w, h = img.size
        if max(w, h) <= max_dim:
            return jpeg_bytes
        scale = max_dim / float(max(w, h))
        img = img.convert("RGB").resize((max(1, int(w * scale)), max(1, int(h * scale))))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=85)
        return out.getvalue()
    except Exception:
        return jpeg_bytes


async def _capture_frame_sequence(
    hass: HomeAssistant,
    entity_id: str,
    count: int = 3,
    interval: float = 1.2,
    max_dim: int = 1024,
) -> list[bytes]:
    """
    Capture up to `count` usable frames spaced `interval`s apart for temporal
    analysis. Prewarms the stream once so on-demand (WebRTC) feeds aren't black
    on the first grab, rejects blank/too-small frames, and downscales each to
    keep tokens low. If the stream never yields a clean sequence, falls back to
    the single best image so callers always get at least one frame when possible.
    """
    frames: list[bytes] = []
    try:
        await _prewarm_stream(hass, entity_id)
    except Exception:
        pass
    count = max(1, count)
    for i in range(count):
        try:
            img = await camera_get_image(hass, entity_id, timeout=10)
            c = img.content if (img and img.content) else b""
            if len(c) > MIN_IMAGE_SIZE and not _looks_blank(c):
                frames.append(_downscale_jpeg(c, max_dim))
        except Exception as exc:
            _LOGGER.debug("JARVIS: frame %d capture failed for %s: %s", i, entity_id, exc)
        if i < count - 1:
            await asyncio.sleep(interval)
    if not frames:
        best = await _get_best_image(hass, entity_id)
        if best:
            frames.append(_downscale_jpeg(best, max_dim))
    _LOGGER.debug("JARVIS: captured %d frame(s) from %s", len(frames), entity_id)
    return frames


def _make_contact_sheet(frames: list[bytes], max_cols: int = 2,
                        cell_max: int = 512) -> Optional[bytes]:
    """
    Tile sequential frames into ONE labelled image (Frame 1, Frame 2, … in
    chronological order). This lets temporal analysis work with ANY vision
    provider — including single-image models like Groq — and uses far fewer
    tokens than sending each frame separately. Returns None if Pillow is
    unavailable, so the caller can fall back to multiple image parts.
    """
    if len(frames) < 2:
        return None
    try:
        import io
        from PIL import Image, ImageDraw
        imgs = []
        for fb in frames:
            try:
                imgs.append(Image.open(io.BytesIO(fb)).convert("RGB"))
            except Exception:
                pass
        if len(imgs) < 2:
            return None
        cells = []
        for im in imgs:
            w, h = im.size
            scale = cell_max / float(max(w, h))
            if scale < 1:
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))))
            cells.append(im)
        n = len(cells)
        cols = min(max_cols, n)
        rows = (n + cols - 1) // cols
        cw = max(im.width for im in cells)
        ch = max(im.height for im in cells)
        pad, label_h = 6, 18
        sheet = Image.new(
            "RGB",
            (cols * cw + (cols + 1) * pad, rows * (ch + label_h) + (rows + 1) * pad),
            (16, 16, 20),
        )
        draw = ImageDraw.Draw(sheet)
        for idx, im in enumerate(cells):
            r, c = divmod(idx, cols)
            x = pad + c * (cw + pad)
            y = pad + r * (ch + label_h + pad)
            draw.text((x + 2, y + 2), f"Frame {idx + 1}", fill=(120, 200, 255))
            sheet.paste(im, (x, y + label_h))
        out = io.BytesIO()
        sheet.save(out, format="JPEG", quality=85)
        return out.getvalue()
    except Exception:
        return None


# ─── Main service ────────────────────────────────────────────────────────────

def _parse_coverage_rooms(fpc_raw, entity_id: str) -> list:
    """Floor-plan 'covered' area names for a camera entity, from a
    floor_plan_cameras value (JSON string or dict of floor -> [camera,...]).
    Returns [] when the camera has no coverage recorded. Pure/defensive."""
    try:
        data = fpc_raw
        if isinstance(data, str):
            import json
            data = json.loads(data) if data.strip() else {}
        if not isinstance(data, dict):
            return []
        for _floor, cams in data.items():
            if not isinstance(cams, list):
                continue
            for cam in cams:
                if isinstance(cam, dict) and cam.get("entity") == entity_id:
                    cov = (cam.get("coverage") or {}).get("covered") or []
                    return [str(r) for r in cov if r]
    except Exception:
        pass
    return []


def _camera_coverage_rooms(hass: HomeAssistant, entity_id: str) -> list:
    """The areas this camera is known (from the floor plan) to see. Used to tell
    the vision model which rooms are in frame, so it reports on every covered
    area — not just the one the camera is named after."""
    return _parse_coverage_rooms(_cfg_opt(hass, "floor_plan_cameras", "{}"), entity_id)


# Floor-plan outdoor areas whose NAME marks them as public / off-property. A
# camera whose coverage reaches one of these is told that part of its view is not
# the property, so property-only scope is grounded in the floor plan the owner
# actually drew (e.g. a named "Street" / "Easement" area) rather than guessed from
# the image. (v9.81.0)
# NB: "easement" is deliberately NOT here — an easement is the owner's own land
# (others merely hold a right over it), so it counts as on-property by default. A
# household that wants theirs excluded can tag that area {"scope":"public"}.
# The list itself (_PUBLIC_AREA_PATTERNS, imported above) lives in camera_view so
# the name rule has one home.


def _view_profile(hass: HomeAssistant, entity_id: str) -> Optional[dict]:
    """What an outdoor camera placed on the floor plan actually frames — the
    home's areas in view, and where the property ends in the left / centre / right
    of the picture — computed from the plan's rooms, the camera's position and
    the `floor_plan_property` polygon. None for an indoor camera, one not on the
    plan, or on any error, so callers fall back to the saved coverage list.
    Never raises. (v9.130.0)"""
    try:
        from . import camera_view
        return camera_view.view_profile(
            _cfg_opt(hass, "floor_plan_rooms", "{}"),
            _cfg_opt(hass, "floor_plan_cameras", "{}"),
            _cfg_opt(hass, "floor_plan_property", "{}"),
            entity_id,
            units=str(_cfg_opt(hass, "floor_plan_units", "imperial") or "imperial"),
        )
    except Exception:
        return None


def _camera_is_indoor(hass: HomeAssistant, entity_id: str) -> Optional[bool]:
    """True/False as the floor plan marks this camera, or None when it is not
    placed on the plan (so the caller does not know). Never raises."""
    try:
        from . import camera_view
        found = camera_view.find_camera(_cfg_opt(hass, "floor_plan_cameras", "{}"), entity_id)
        if not found:
            return None
        return found[1].get("indoor") is not False
    except Exception:
        return None


def _frame_context(hass: HomeAssistant, entity_id: str, scoped: bool) -> dict:
    """What this camera's frame contains, for both the vision and the reasoning
    step. Returns:

    ``areas``            areas in view (the home's own, then named public ones)
    ``hint``             the fragment appended to the vision task
    ``boundary``         where the property ends in the frame ("" when unknown)
    ``public``           named public areas in view (e.g. ["Street"])
    ``offsite``          other off-property labels (e.g. ["a neighbouring property"])
    ``beyond_property``  True when the view reaches past the property line

    An OUTDOOR camera placed on the floor plan is read from the plan's geometry
    (v9.130.0). The saved ``covered`` list answers "which rooms can this camera
    CONFIRM a person in" (≥70% of the room); as a description of the frame it
    named the wrong area (a Front Yard camera "covers the Driveway") and never
    mentioned anything past the property line, so a car on a neighbour's driveway
    was narrated as parked on this home's. The view profile says which of the
    home's areas are in frame and where the property ends in the left / centre /
    right of the picture, from the ``floor_plan_property`` polygon the owner drew.
    Any other camera keeps the saved coverage list. Never raises."""
    covered = _camera_coverage_rooms(hass, entity_id)
    view = _view_profile(hass, entity_id)
    if view:
        try:
            from . import camera_view
            own, off = camera_view.areas_in_view(view)
            public = list(view.get("public") or [])
            boundary = camera_view.briefing(view)
            advisory = camera_view.boundary_advisory(view)
            beyond = bool(view.get("beyond"))
            hint = " " + boundary
            if beyond:
                hint += _VISION_SCOPE_HINT if scoped else _VISION_PLACE_HINT
            return {"areas": own + public, "hint": hint, "boundary": boundary,
                    "boundary_advisory": advisory,
                    "public": public,
                    "offsite": [a for a in off if a not in public],
                    "beyond_property": beyond}
        except Exception:   # pragma: no cover - defensive: fall through to the old path
            pass
    hint = _coverage_hint(covered)
    public = _public_areas_in_view(hass, covered)
    # No geometry for this camera. Unless the plan says it is an indoor one, still
    # ask the model not to adopt the street's or a neighbour's contents.
    if scoped and _camera_is_indoor(hass, entity_id) is not True:
        hint += _VISION_SCOPE_GENERIC
    return {"areas": covered, "hint": hint, "boundary": "",
            "boundary_advisory": "", "public": public,
            "offsite": [], "beyond_property": bool(public)}


# Vision-step scope (v9.130.0). The property-only directive used to reach only the
# text-only REASONING step; the vision model — the one that can actually see where
# things are — was asked to "note vehicles" with no idea where the property ends,
# so a car on a neighbour's driveway came back as "a vehicle parked on the
# driveway" and the reasoning step had nothing to correct it with. These tell the
# vision model to place what it describes.
_VISION_PLACE_HINT = (
    " For every person, vehicle or object you mention, say where it is. If it is "
    "beyond the property limits described above, say so in those words — for "
    "example 'a car is parked on the neighbouring property' or 'a van is passing "
    "on the street' — and never describe it as being in this home's driveway or "
    "yard. If you cannot tell which side of the boundary something is on, say that "
    "plainly instead of guessing."
)
_VISION_SCOPE_HINT = (
    " Describe what is happening ON this home's property." + _VISION_PLACE_HINT
)
# No floor-plan geometry for this camera: still ask the model not to adopt a
# neighbour's or the street's contents as the home's own.
_VISION_SCOPE_GENERIC = (
    " If a person, vehicle or object you mention is not on this home's own property "
    "— it is on a street, a sidewalk or a neighbouring property — say so explicitly "
    "rather than placing it in this home's yard or driveway."
)


def _public_area_names(hass: HomeAssistant) -> set:
    """Lower-cased names of floor-plan areas that are OFF the property — a public
    road, sidewalk, easement, etc. An area counts as public when it is tagged one
    explicitly ({"scope":"public"} or {"public":true}) or is an `outdoor` area
    whose name matches a public pattern. Interior rooms and the owner's own
    outdoor areas (yard, driveway, porch…) are never public. Never raises; returns
    an empty set when there's no floor plan, so the generic property directive
    still applies. (v9.81.0)"""
    out: set = set()
    try:
        import json as _json
        raw = _cfg_opt(hass, "floor_plan_rooms", "{}")
        data = _json.loads(raw) if isinstance(raw, str) else (raw or {})
        if not isinstance(data, dict):
            return out
        for _floor, fdata in data.items():
            rooms = (fdata or {}).get("rooms") if isinstance(fdata, dict) else None
            for r in (rooms or []):
                if not isinstance(r, dict):
                    continue
                name = str(r.get("name") or "").strip()
                if not name:
                    continue
                explicit_pub = r.get("scope") == "public" or r.get("public") is True
                explicit_priv = r.get("scope") == "property" or r.get("public") is False
                if explicit_priv:
                    continue
                is_outdoor = str(r.get("type") or "").lower() == "outdoor"
                nl = name.lower()
                if explicit_pub or (is_outdoor and any(p in nl for p in _PUBLIC_AREA_PATTERNS)):
                    out.add(nl)
    except Exception:
        pass
    return out


def _public_areas_in_view(hass: HomeAssistant, covered: list) -> list:
    """Of a camera's covered floor-plan areas, those that are public/off-property
    (original casing, order preserved). Empty when none or no floor plan. Never
    raises. (v9.81.0)"""
    try:
        pub = _public_area_names(hass)
        if not pub:
            return []
        return [c for c in (covered or []) if str(c).strip().lower() in pub]
    except Exception:
        return []


def _coverage_hint(covered: list) -> str:
    """A prompt fragment telling the model which floor-plan areas are in view."""
    covered = [c for c in (covered or []) if c]
    if not covered:
        return ""
    if len(covered) == 1:
        return f" This camera's view covers the {covered[0]}."
    areas = ", ".join(covered[:-1]) + f" and {covered[-1]}"
    return (
        f" This camera's view spans more than one area — {areas}. "
        f"Report what is visible in EACH of those areas, and attribute any person "
        f"or activity to the specific area it is in."
    )


# Objects Frigate can report per camera; used to ground the vision pass so a
# hallucinated night-time "person" can be discounted against what Frigate's
# detector actually sees.
_FRIGATE_LABELS = (
    "person", "car", "truck", "dog", "cat", "bicycle", "motorcycle",
    "package", "bird", "bear", "horse",
)

# Always-on caution for night / infrared frames (the leading cause of phantom
# people): shadows and objects are not humans unless clearly so.
_LOWLIGHT_HINT = (
    " If this is a night or infrared (black-and-white) image, be especially "
    "careful: shadows, furniture, garden objects, mannequins, statues, and "
    "reflections are NOT people or animals. Only report a person or animal if a "
    "living being is clearly and unambiguously visible; if you are unsure, say so "
    "rather than guessing."
    # A fogged, glared or very dark lens produces confident nonsense about
    # objects too — a bin became "a vehicle and a large container parked on the
    # driveway" on a hazy infrared frame. (v9.130.0)
    " The same goes for vehicles and objects: do not report one you cannot "
    "clearly make out, and if the view is foggy, glared, blurred or too dark to "
    "tell what something is, say that the view is unclear."
)


def _frigate_detections(hass: HomeAssistant, entity_id: str) -> Optional[dict]:
    """Best-effort: what Frigate's object detector currently reports for this
    camera, read from its per-object occupancy/count entities. Returns a
    {label: present_bool} map, or None when no such entities exist (so grounding
    is skipped rather than wrongly assuming an empty scene). Never raises."""
    try:
        cam = _frigate_camera_name(entity_id)
        if not cam:
            return None

        def _state_present(eid: str):
            st = hass.states.get(eid)
            if st is None:
                return None
            s = str(getattr(st, "state", "")).strip().lower()
            if s in ("", "unavailable", "unknown", "none"):
                return None
            if s in ("on", "true", "detected", "yes"):
                return True
            if s in ("off", "false", "clear", "no"):
                return False
            try:
                return float(s) > 0
            except (TypeError, ValueError):
                return None

        found: dict = {}
        for label in _FRIGATE_LABELS:
            for cand in (
                f"binary_sensor.{cam}_{label}",
                f"binary_sensor.{cam}_{label}_occupancy",
                f"sensor.{cam}_{label}",
                f"sensor.{cam}_{label}_count",
            ):
                v = _state_present(cand)
                if v is not None:
                    found[label] = bool(found.get(label)) or v
        return found or None
    except Exception:
        return None


# Frigate's per-camera object sensors cover the WHOLE frame. On a camera whose
# view reaches past the property line, "car: present" is just as true of a car on
# the street or next door — so stated bare it reads as confirmation that a car is
# on the property. Say what it does and does not establish. (v9.130.0)
_FRIGATE_WHOLE_FRAME_NOTE = (
    " Frigate reports objects anywhere in the frame, including beyond the property "
    "line, so this does not by itself place them on the property."
)


def _frigate_ground_hint(dets: Optional[dict], *, beyond_property: bool = False) -> str:
    """Prompt fragment stating Frigate's ground truth, emphasising the
    person-absent case (the situation that causes false 'people at night').
    ``beyond_property`` — this camera's view reaches past the property line — adds
    the caveat that a whole-frame detection does not locate the object."""
    if not dets:
        return ""
    present = [l for l, v in dets.items() if v]
    note = _FRIGATE_WHOLE_FRAME_NOTE if (beyond_property and present) else ""
    if "person" in dets and not dets["person"]:
        also = (" It does currently detect: " + ", ".join(present) + ".") if present else ""
        return (
            " Frigate's object detector currently reports NO person on this "
            "camera." + also + " Weigh that heavily before reporting a person." + note
        )
    if present:
        return (" Frigate's object detector currently reports: "
                + ", ".join(present) + "." + note)
    return ""


# Camera scene severity, worst-to-least. Auto reviews announce only when the
# severity meets the configured alert level, so JARVIS observes everything but
# speaks only when it matters. (v7.94.0)
_SEV_RANK = {"routine": 0, "notable": 1, "urgent": 2}
# Minimum severity rank each alert level will announce.
_LEVEL_RANK = {"off": 99, "urgent": 2, "important": 1, "all": 0}


def _alert_level(hass: HomeAssistant) -> str:
    """Configured camera alert level: off | urgent | important | all. Defaults to
    'urgent' (observe, alert only on urgent), honouring the older
    camera_important_only boolean when the new key isn't set."""
    lvl = _cfg_opt(hass, "camera_alert_level", None)
    if lvl:
        return str(lvl).strip().lower()
    if _cfg_opt(hass, "camera_important_only", None) is False:
        return "all"
    return "urgent"


def _announce_decision(judgment: dict, analysis: str, *, gate_announce: bool,
                       level: str, narrate_whereabouts: bool = False) -> Optional[str]:
    """Pure decision: what (if anything) to say for a camera judgment. Returns the
    text to announce, or None to stay silent. Analysis/logging happen regardless —
    only the announcement is gated.

    - Manual analyze request (gate_announce False): always report (the user asked).
    - Automatic review: announce only when the scene's severity meets the alert
      level. 'urgent' (default) speaks only for genuine threats; 'important' adds
      deliveries/notable people; 'all' narrates anything notable; 'off' is silent.
    A judgment with no/failed severity is treated as routine unless explicitly
    notable, so a broken or empty analysis never speaks.

    RESIDENT WHEREABOUTS (9.267.0): a recognised resident moving around their own
    home is not a spoken alert. On auto-review, a ``known_resident`` scene stays
    silent unless the owner has opted into location narration
    (``narrate_whereabouts``). This stops false "Sam is in the kitchen" /
    location recitals — the vision model occasionally over-rates a resident at
    night, and without this that slips past even an 'urgent' alert level. A
    genuine intrusion is a separate always-on path (unknown person / armed-away),
    unaffected because it never classifies as ``known_resident``; manual "what do
    you see" (gate_announce False) and 'all' mode are also unaffected."""
    speak = (judgment.get("speak") or "")
    speak = speak.strip() if isinstance(speak, str) else ""
    summary = str(judgment.get("summary") or "")
    if not gate_announce:
        return (speak or analysis) or None
    if level == "off":
        return None
    category = str(judgment.get("category", "") or "").strip().lower()
    if category == "known_resident" and not narrate_whereabouts:
        return None
    severity = str(judgment.get("severity", "") or "").strip().lower()
    rank = _SEV_RANK.get(severity)
    if rank is None:
        rank = 1 if bool(judgment.get("notable")) else 0
    if rank >= _LEVEL_RANK.get(level, 2):
        return (speak or (summary if level == "all" else "")) or None
    return None


def _armed_away(hass: HomeAssistant) -> bool:
    """True when any alarm panel is armed in an AWAY posture (``armed_away`` /
    ``armed_vacation``). The home is empty by the resident's own declaration, so
    presence-based stranger suppression must NOT apply — a person indoors while
    armed-away is exactly what we want flagged. Best-effort; never raises."""
    try:
        for st in hass.states.async_all("alarm_control_panel"):
            if str(getattr(st, "state", "")).lower() in ("armed_away", "armed_vacation"):
                return True
    except Exception:
        pass
    return False


def _join_names(names: list) -> str:
    """'Sam', 'Sam and Alex', or 'Sam, Alex, and Max' — for soft presence hints."""
    names = [str(n).strip() for n in names if str(n or "").strip()]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def _recent_person_change(hass: HomeAssistant, secs: float = 120.0) -> Optional[str]:
    """Friendly name of a ``person.*`` entity whose state changed within ``secs``,
    preferring one now ``home`` (an arrival) — else None. Lets an entry/outdoor
    camera avoid calling a person a stranger right after a resident came or went,
    without muting vigilance the rest of the time. Best-effort; never raises."""
    try:
        try:
            from .entity_filter import is_excluded as _excl
        except Exception:
            _excl = lambda _h, _e: False
        now = datetime.now(timezone.utc)
        best: Optional[str] = None
        for st in hass.states.async_all("person"):
            try:
                if _excl(hass, st.entity_id):
                    continue
            except Exception:
                pass   # an exclusion-check failure must not blind the arrival signal
            changed = getattr(st, "last_changed", None)
            if changed is None:
                continue
            try:
                if getattr(changed, "tzinfo", None) is None:
                    changed = changed.replace(tzinfo=timezone.utc)
                age = (now - changed).total_seconds()
            except Exception:
                continue
            if age < 0 or age > secs:
                continue
            nm = st.attributes.get("friendly_name") or st.entity_id.split(".", 1)[-1]
            if str(getattr(st, "state", "")).lower() == "home":
                return nm          # an arrival — strongest signal
            best = best or nm      # a departure still contextualises the frame
        return best
    except Exception:
        return None


def _recognition_hint(hass: HomeAssistant, entity_id: str) -> str:
    """Face-recognition context for the vision prompt. Tiers, in order:

    1. A fresh, confident recognition ON THIS camera → name the person directly.
    1b. Home-wide fallback: no match on this camera, but a flagged resident was
       confidently recognised on ANOTHER camera within the last few minutes. A
       person here is then almost certainly that resident, not a stranger —
       per-camera recognition is incomplete by nature (a subject whose back is to
       one camera still shows a face to another), so without this a resident whose
       face a given camera can't see gets narrated as an 'unidentified person' and,
       at the 'important' alert level, announced as one.
    3. Presence guard (no face match anywhere): on an INDOOR camera with residents
       tracked home (and not armed-away), a person is routine — steer the model off
       a false stranger call. OUTDOOR/unplaced cameras keep vigilance EXCEPT right
       after a resident arrival/departure (≤120s), when the person is likely them.

    Deliberately soft throughout: it steers away from a false stranger alarm while
    still letting the model flag a genuine stranger it can plainly see. Returns ''
    when recognition is unavailable or nothing qualifies. Never raises."""
    if not _RECOGNITION_AVAILABLE:
        return ""
    try:
        # ── Tier 1: a fresh, confident, named match on THIS camera ──────────────
        # Default the is_confident gate from confidence so this works with the live
        # last_seen_at() (which sets is_confident) AND legacy stubs that set only
        # confidence; the per-field checks below still enforce name/threshold/age.
        last = last_seen_at(hass, entity_id)
        if last:
            default_conf = float(last.get("confidence", 0) or 0) >= 60
            if last.get("is_confident", default_conf) is not False:
                name = last.get("name", "")
                confidence = float(last.get("confidence", 0) or 0)
                age = last.get("age_seconds", 999)
                # Reject every unknown variant, not just the bare "unknown": now
                # that Tier 1 actually fires off the live cache, a confident
                # "unknown person" / "unrecognized" reading must not be named.
                is_unknown = last.get("is_unknown")
                if is_unknown is None:
                    is_unknown = name.strip().lower() in (
                        "unknown", "unknown person", "unknown_face",
                        "unrecognized", "unrecognised")
                if name and not is_unknown and confidence >= 60 and age < 60:
                    return (
                        f"\n\nIMPORTANT: Face recognition has identified the person "
                        f"on camera as '{name}' (confidence {confidence:.0f}%). "
                        f"Refer to them by name in your description."
                    )
        # ── Tier 1b: a flagged resident recognised elsewhere moments ago ────────
        resident = resident_present(hass)   # any camera, ≤180s, confident, flagged resident
        if resident:
            return (
                f"\n\nCONTEXT: Face recognition identified household resident "
                f"'{resident}' in the home moments ago (on another camera). A person "
                f"seen here is most likely '{resident}' or another resident. Do NOT "
                f"describe them as 'unidentified' or flag a stranger unless the image "
                f"clearly shows someone who is not a resident of this home."
            )
        # ── Tier 2: Frigate + LLM corroboration (false-stranger fix) ────────────
        # Frigate detected a person on THIS camera but couldn't name them, while the
        # best-effort LLM matcher does name a resident here: two independent signals
        # agree, so steer the model off a false stranger call. Narration only — it
        # never stands an intrusion alert down (resident_present ignores the guess
        # cache). Gated on the opt-in llm_face_recognition flag, AND never when the
        # home is armed away: a declared-empty home must not have its stranger call
        # softened by a best-effort guess that could mis-name an intruder as a
        # resident (the trusted Tier 1/1b matches above may still name a confirmed
        # resident; only this guess tier is suppressed, like the Tier-3 guard).
        try:
            if _cfg_opt(hass, "llm_face_recognition", False) and not _armed_away(hass):
                live_person = None
                try:
                    dets = _frigate_detections(hass, entity_id)
                    if dets is not None:
                        live_person = bool(dets.get("person"))
                except Exception:
                    live_person = None
                corro = corroborated_identity(hass, entity_id,
                                              live_frigate_person=live_person)
                if corro and corro.get("name"):
                    return (
                        f"\n\nCONTEXT: Frigate detected a person on this camera and "
                        f"JARVIS's face matcher identifies them as household resident "
                        f"'{corro['name']}' "
                        f"(~{float(corro.get('confidence', 0) or 0):.0f}%). Two "
                        f"independent signals agree, so a person here is most likely "
                        f"'{corro['name']}', not a stranger. Do NOT describe them as "
                        f"'unidentified' or flag a stranger unless the image clearly "
                        f"shows someone who is not a resident of this home."
                    )
        except Exception:
            pass
        # ── Tier 3: presence guard (no face match anywhere) ─────────────────────
        if _armed_away(hass):
            return ""   # declared-empty home: never soften a stranger call
        indoor = _camera_is_indoor(hass, entity_id)
        summary: dict = {}
        try:
            from .presence import get_presence_summary
            summary = get_presence_summary(hass) or {}
        except Exception:
            summary = {}
        home_count = int(summary.get("home_count", 0) or 0)
        home_names = [p.get("name") for p in (summary.get("people") or [])
                      if str(p.get("state", "")).lower() == "home" and p.get("name")]
        if indoor is True and home_count > 0:
            who = _join_names(home_names) or f"{home_count} resident(s)"
            return (
                f"\n\nCONTEXT: This is an indoor camera and household resident(s) "
                f"{who} are currently home. Do NOT describe a person here as an "
                f"unidentified stranger unless the scene clearly shows suspicious "
                f"activity."
            )
        # Outdoor / unplaced: keep stranger vigilance, except just after an
        # arrival or departure, when a person at an entry is most likely a resident.
        moved = _recent_person_change(hass, 120.0)
        if moved:
            return (
                f"\n\nCONTEXT: Household resident '{moved}' arrived or left moments "
                f"ago (their presence just changed). A person on this camera is most "
                f"likely '{moved}' or another resident — do not flag a stranger "
                f"unless the image clearly shows someone who is not a resident of "
                f"this home."
            )
    except Exception:
        pass
    return ""


_PERSON_WORDS = re.compile(
    r"\b(person|someone|somebody|individual|man|woman|men|women|people|child|"
    r"children|boy|girl|human|face|intruder)\b")


def _mentions_person(text: str) -> bool:
    """Whether a vision description mentions a person — the cue to attempt a
    best-effort / Tier-2 LLM face match or pin an unknown snapshot. Never raises."""
    try:
        return bool(_PERSON_WORDS.search((text or "").lower()))
    except Exception:
        return False


async def async_analyze_camera(
    hass: HomeAssistant,
    call: ServiceCall,
    groq_client,
    honorific: str,
    tts_entity: str | None,
    speakers: list[str],
    gate_announce: bool = False,
    force_images: Optional[list] = None,
    throttle: bool = False,
) -> dict:
    """
    Service: jarvis.analyze_camera
    Captures the best snapshot, sends it to the configured VISION model, then
    runs a CAMERA-REASONING step that interprets the scene (notable? what is it?)
    and incorporates the result into JARVIS's awareness. When gate_announce is
    True (auto/event-triggered reviews), only notable scenes are spoken; manual
    service calls always report.

    When ``throttle`` is True (automatic / event-triggered analyses, #421), the
    call is dropped before any capture or vision request if it falls within the
    configured ``vision_min_interval`` of the last discretionary analysis — so a
    frequent trigger can't exhaust a provider's daily token budget. Explicit
    calls leave it False and are never throttled.
    """
    entity_id: str = call.data["entity_id"]
    prompt: str    = call.data.get("prompt", "Describe what you see. Note anything unusual or worth attention.")
    announce: bool = call.data.get("announce", True)

    camera_name = _camera_friendly_name(hass, entity_id)
    integration = _camera_integration(hass, entity_id)

    # Discretionary-vision rate limit (#421): skip BEFORE capturing a frame or
    # calling the model, so a throttled analysis costs neither tokens nor work.
    if throttle and not _claim_auto_vision_slot(hass):
        _LOGGER.debug(
            "JARVIS: vision throttled (vision_min_interval) — skipping auto-analysis of %s",
            entity_id)
        try:
            from .websocket import jarvis_log
            jarvis_log("CAMERA",
                       f"{camera_name}: auto-analysis throttled (vision_min_interval)")
        except Exception:
            pass
        return {"success": False, "error": "throttled", "camera": camera_name}

    _LOGGER.info("JARVIS: analyzing %s (%s, source=%s)", entity_id, camera_name, integration)

    # Snapshot (default) or a short multi-frame clip for temporal understanding.
    # force_images lets a caller supply pre-fetched frames (e.g. doorbell event
    # media that already captured the subject) and skip live capture entirely.
    clip_frames = max(1, int(call.data.get("frames", 1) or 1))
    clip_interval = float(call.data.get("interval", 1.2) or 1.2)
    if force_images:
        frame_bytes = [fb for fb in force_images if fb]
    elif clip_frames > 1:
        frame_bytes = await _capture_frame_sequence(
            hass, entity_id, count=clip_frames, interval=clip_interval)
    else:
        one = await _get_best_image(hass, entity_id)
        frame_bytes = [one] if one else []

    if not frame_bytes:
        msg = (
            f"{honorific}, I could not get a usable image from {camera_name}. "
            f"This camera may use WebRTC (no snapshot support) or be offline."
        )
        _LOGGER.error("JARVIS: no usable image for %s", entity_id)
        try:
            from .websocket import jarvis_log
            jarvis_log("CAMERA", f"{camera_name}: no usable image (WebRTC/offline?)")
        except Exception:
            pass
        if announce:
            await async_announce(hass, msg, tts_entity, speakers)
        return {"success": False, "error": "no_image", "camera": camera_name}

    # Temporal clip: prefer a single labelled contact sheet (works with any
    # vision provider, fewer tokens); fall back to multiple image parts.
    is_clip = len(frame_bytes) > 1
    sheet = _make_contact_sheet(frame_bytes) if is_clip else None
    if sheet is not None:
        images_b64 = [base64.b64encode(sheet).decode()]
    else:
        images_b64 = [base64.b64encode(fb).decode() for fb in frame_bytes]

    # ── Incorporate face recognition (if we know who's on camera) ──────────
    recognition_hint = _recognition_hint(hass, entity_id)

    # ── Vision call ───────────────────────────────────────────────────────────
    # Floor-plan coverage: tell the model which areas this camera actually sees,
    # so it reports on EVERY covered area (e.g. the Living Room that a Dining
    # Room camera also frames), not just the room it's named after (v7.91.0).
    # Property-only scope applies to automatic reviews; a manual analyze
    # (gate_announce False — the user explicitly asked to look) sees everything.
    _scoped = gate_announce and _property_scope_only(hass)
    _frame = _frame_context(hass, entity_id, _scoped)
    cov_rooms, cov_hint = _frame["areas"], _frame["hint"]
    beyond_property = _frame["beyond_property"]
    # Advisory boundary note (static plan geometry) — prompt text only; it
    # never gates or suppresses anything, it just helps the model place
    # what it sees relative to the property line.
    _adv = _frame.get("boundary_advisory") or ""
    if _adv:
        cov_hint = cov_hint + " " + _adv
    # Ground the vision pass against Frigate's actual detections + a low-light
    # caution, so IR shadows/objects aren't reported as people (v7.92.0).
    frigate_dets = _frigate_detections(hass, entity_id)
    ground_hint = _frigate_ground_hint(frigate_dets, beyond_property=beyond_property)
    if is_clip:
        seq = ("a single contact sheet whose tiles are labelled Frame 1, Frame 2, … "
               "in chronological order" if sheet is not None
               else f"{len(images_b64)} sequential frames in chronological order")
        task = (
            f"You are analysing {seq} from the camera feed '{camera_name}'.{cov_hint} Captured "
            f"about {clip_interval:.0f}s apart. Describe what HAPPENS over the sequence "
            f"— motion, who or what appears or leaves, packages set down or removed, "
            f"direction of travel. If the scene is static, say so in a few words. "
            f"Describe the scene naturally: do NOT mention frames, tiles, a contact "
            f"sheet, or the tile labels ('Frame 1', 'Frame 2', …) — they are only an "
            f"internal capture format, not part of the scene. "
            f"Under 90 words.{ground_hint}{_LOWLIGHT_HINT}{recognition_hint}"
        )
    else:
        task = (
            f"You are analysing the camera feed '{camera_name}'.{cov_hint} "
            f"Describe what you see clearly and concisely — as JARVIS would. "
            f"Note specific details: people, vehicles, packages, unusual activity. "
            f"Under 80 words unless something truly warrants more detail."
            f"{ground_hint}{_LOWLIGHT_HINT}{recognition_hint}"
        )
    # The home's configured language is forced on the analysis by
    # build_system_prompt (issue #140, #307): it appends the FORCED task language
    # directive — no "reply in the user's language" escape clause — so the model
    # does not read the English prompt text as "the user wrote English".
    system = build_system_prompt(hass, honorific, task)
    vision_provider = _cfg_opt(hass, "vision_provider", "groq") or "groq"
    vision_model = _cfg_opt(hass, "vision_model", VISION_MODEL) or VISION_MODEL
    # Construct off the event loop — creating a provider does blocking SSL setup.
    vision_client = await async_make_client(
        hass, vision_provider, vision_model, groq_client)
    _tier2_match = None   # a graduated Tier-2 LLM face match, if one is made (#41 §8A)
    try:
        vision_thinking = bool(_cfg_opt(hass, "vision_thinking_enabled", False))
        _vision_messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": (
                    [
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpeg;base64,{b}"}}
                        for b in images_b64
                    ]
                    + [{"type": "text",
                         "text": prompt + ("" if vision_thinking
                                           else _no_think_suffix(vision_model))}]
                ),
            },
        ]
        analysis = await _vision_describe(
            hass, vision_client, _vision_messages, vision_model,
            vision_thinking, camera_name)
        # Best-effort LLM resident recognition (#140 Phase 3; Tier-2 assist #41 §8).
        # Opt-in, reuses the frame we already captured, and NEVER feeds the
        # intrusion stand-down. When a person is on camera, Tier 1 has no fresh
        # named match here, and at least one resident's matcher has GRADUATED, run
        # it inline (tight timeout, fail-open) so a graduated hit can steer the
        # reasoning step away from a false stranger call. Otherwise keep the
        # background fire-and-forget path so the Faces tab still trains.
        try:
            from . import llm_recognition
            from . import recognition as _rec2
            if (images_b64 and _cfg_opt(hass, "llm_face_recognition", False)
                    and _mentions_person(analysis)):
                _has_tier1 = False
                try:
                    _ls = last_seen_at(hass, entity_id)
                    if _ls:
                        _n = _ls.get("name", "")
                        _c = float(_ls.get("confidence", 0) or 0)
                        _a = _ls.get("age_seconds", 999)
                        _has_tier1 = bool(
                            _n and _n.lower() != "unknown" and _c >= 60
                            and _a is not None and _a <= 60)
                except Exception:
                    _has_tier1 = False
                # Run the matcher inline (tight timeout, fail-open) when Tier 1 has
                # no match here AND either a resident has graduated OR Frigate has a
                # recent person sighting on this camera — the latter lets a FRESH
                # guess corroborate Frigate on this very frame and steer the
                # reasoning step off a false stranger call, before graduation. When
                # neither holds, keep the background path so the Faces tab trains.
                _frig_person = None
                try:
                    if isinstance(frigate_dets, dict):
                        _frig_person = bool(frigate_dets.get("person"))
                except Exception:
                    _frig_person = None
                # A whole frame, not the clip's contact sheet: tiles shrink faces.
                _face_b64 = (base64.b64encode(frame_bytes[len(frame_bytes) // 2]).decode()
                             if is_clip else images_b64[0])
                _run_inline = (not _has_tier1) and (
                    _rec2.has_graduated_llm_residents()
                    or _rec2.frigate_person_recent(hass, entity_id, live_hint=_frig_person))
                if _run_inline:
                    try:
                        # Shielded: a local model often needs longer than this
                        # reply can wait, and its guess is still worth keeping.
                        _tier2_match = await asyncio.wait_for(
                            asyncio.shield(hass.async_create_task(
                                llm_recognition.identify_and_store(
                                    hass, _face_b64, entity_id))),
                            timeout=4.0)
                    except Exception:
                        _tier2_match = None   # fail open — never stall analysis
                elif not _has_tier1:
                    hass.async_create_task(
                        llm_recognition.identify_and_store(hass, _face_b64, entity_id))
        except Exception:
            pass
    except Exception as exc:
        # A text-only model rejects the image content array with a 400 like
        # "messages[1].content must be a string". Surface the real cause and the
        # fix instead of the raw API error.
        if _vision_model_rejects_images(exc):
            friendly = (
                f"vision model '{vision_model}' does not accept images — set "
                f"'vision_model' to a vision-capable model (e.g. 'moondream' on "
                f"Ollama, or a Llama/Qwen vision model on Groq)"
            )
            _LOGGER.error("JARVIS vision (%s/%s): %s [raw: %s]",
                          vision_provider, vision_model, friendly, exc)
            try:
                from .websocket import jarvis_log
                jarvis_log("CAMERA", f"{camera_name}: {friendly}")
            except Exception:
                pass
            return {"success": False, "error": friendly, "camera": camera_name}
        _LOGGER.error("JARVIS vision error (%s/%s): %s", vision_provider, vision_model, exc)
        try:
            from .websocket import jarvis_log
            jarvis_log("CAMERA", f"{camera_name}: vision error ({vision_provider}/{vision_model}) — {exc}")
        except Exception:
            pass
        return {"success": False, "error": str(exc)}

    # ── Camera-reasoning step: interpret the scene ────────────────────────────
    if len(analysis) < 3:
        # Vision returned nothing usable (an empty reply, or a thinking-only reply
        # that stripped to nothing — common with reasoning-mode vision models).
        # Treat as "no clear observation": log it, don't mark notable, never
        # announce. (v7.94.0)
        _LOGGER.info("JARVIS: %s → vision returned no usable description; skipping",
                     camera_name)
        try:
            from .websocket import jarvis_log
            jarvis_log("CAMERA", f"{camera_name}: no usable view from vision model "
                                 f"({vision_provider}/{vision_model}) — skipped")
        except Exception:
            pass
        return {
            "success": True, "analysis": "", "summary": "",
            "notable": False, "category": "empty", "severity": "routine",
            "speak": None, "spoke": False, "camera": camera_name,
        }
    det_type = _guess_detection_type(prompt, analysis)
    # Best-effort unknown-face surfacing (#140-b): when best-effort recognition is
    # ON and a person is in frame, make sure Recently Seen shows a labelable card
    # even with no face backend and no reference photo — otherwise it stays empty
    # and the dataset can't be bootstrapped on the fly. Pins the analysed frame;
    # fire-and-forget; its cache never feeds intrusion, and a named recognition
    # for this camera suppresses the unknown row (see recognition.recent_faces).
    try:
        if (images_b64 and _cfg_opt(hass, "llm_face_recognition", False)
                and _mentions_person(analysis)):
            from . import recognition as _rec_unknown
            hass.async_create_task(
                _rec_unknown.capture_unknown_snapshot(
                    hass, entity_id,
                    base64.b64encode(frame_bytes[len(frame_bytes) // 2]).decode()))
    except Exception:
        pass
    rsn_provider = _cfg_opt(hass, "camera_reasoning_provider", "groq") or "groq"
    rsn_model = _cfg_opt(hass, "camera_reasoning_model", "openai/gpt-oss-120b") or "openai/gpt-oss-120b"
    rsn_client = await async_make_client(
        hass, rsn_provider, rsn_model, groq_client)
    # The reasoning step gets the same floor-plan facts the vision step did —
    # which areas in view are not the property (a named Street; a neighbouring
    # lot past the property line) and where the property ends in the frame — so
    # the boundary is read from the plan rather than guessed. `_scoped` (set
    # above) confines an automatic review to the property; a manual look is not
    # confined, but is still told where things are.
    # Give the reasoning step the same presence/recognition/placement facts the
    # Tier-1/Tier-3 vision hint used, so an unlabelled resident indoors or at an
    # entry is triaged as routine rather than a stranger (#41). All best-effort.
    _indoor = _camera_is_indoor(hass, entity_id)
    try:
        from .presence import presence_context_string as _pcs
        _presence_line = _pcs(hass) or ""
    except Exception:
        _presence_line = ""
    try:
        # Armed away ⇒ no LLM guesses in the reasoning context either (only
        # trusted recognitions), so a declared-empty home's stranger call isn't
        # softened by a best-effort match. Mirrors the _recognition_hint guard.
        _recog_line = (recognition_context_string(
            hass, include_guesses=not _armed_away(hass))
            if _RECOGNITION_AVAILABLE else "")
    except Exception:
        _recog_line = ""
    # A soft, clearly-labelled LLM identity for the reasoning step so a known
    # resident is triaged as routine rather than a stranger (#41 §8A). Prefer a
    # GRADUATED Tier-2 match (≥75%); otherwise a Frigate + LLM CORROBORATED guess
    # (Frigate saw a person here and the matcher names a resident). Never an
    # intrusion signal — both read only the guess cache, never the trusted one.
    try:
        from . import recognition as _rec3
        _soft = None
        from . import face_roster as _roster3
        # A guess must never soften the reasoning step when the home is armed away
        # (declared empty) — the stranger call stands. Trusted recognition still
        # flows via recognition_context_string above. Mirrors the _recognition_hint
        # Tier-2 armed-away guard so both narration paths agree.
        _armed = _armed_away(hass)
        if (not _armed) and _tier2_match and _roster3.is_resident(_tier2_match.get("name", "")):
            _mc = float(_tier2_match.get("confidence", 0) or 0)
            if _mc >= 75.0 and _rec3.is_llm_graduated(_tier2_match.get("name", "")):
                _soft = (f"LLM face matcher (graduated) identifies household resident "
                         f"'{_tier2_match.get('name', '')}' (~{_mc:.0f}%)")
        if _soft is None and not _armed:
            _live = (bool(frigate_dets.get("person"))
                     if isinstance(frigate_dets, dict) else None)
            _corro = _rec3.corroborated_identity(hass, entity_id,
                                                 live_frigate_person=_live)
            if _corro and _corro.get("name"):
                _soft = (f"Frigate and the LLM face matcher agree this is household "
                         f"resident '{_corro['name']}' "
                         f"(~{float(_corro.get('confidence', 0) or 0):.0f}%)")
        if _soft:
            _recog_line = (f"{_recog_line} {_soft}".strip() if _recog_line else _soft)
    except Exception:
        pass
    judgment = await _reason_about_scene(
        hass, rsn_client, rsn_model, camera_name, analysis, det_type,
        covered=cov_rooms, frigate_dets=frigate_dets,
        property_only=_scoped,
        public_areas=_frame["public"] or None,
        offsite_areas=_frame["offsite"] or None,
        boundary=_frame["boundary"],
        beyond_property=beyond_property,
        indoor=_indoor,
        presence_line=_presence_line,
        recognition_line=_recog_line,
    )
    summary = judgment["summary"]

    # Surface the review in the JARVIS Logs tab (this is what the Diagnostics
    # "check Logs for the result" toast refers to).
    try:
        from .websocket import jarvis_log
        flag = " ⚠NOTABLE" if judgment["notable"] else ""
        jarvis_log("CAMERA", f"{camera_name} [{judgment['category']}]{flag}: {summary}")
    except Exception:
        pass

    # ── Incorporate into the rest of JARVIS ───────────────────────────────────
    # Memory (queryable later)
    await hass.async_add_executor_job(
        save_message, "assistant", f"[Camera: {camera_name}] {summary}", "camera"
    )
    # Observer awareness buffer (feeds briefings & "what happened outside")
    try:
        from . import observer
        observer.record_camera_event(
            camera_name, summary, judgment["category"], judgment["notable"],
        )
    except Exception:
        pass
    # Scene memory (v8.3.0): persist the description over time so JARVIS can later
    # answer "where did I last see X?" / "what changed on the porch?". Best-effort,
    # off-loop; the fuller vision `analysis` text is richer for object recall than
    # the one-line reasoning summary.
    try:
        from .vision import scene_memory
        _scene_desc = analysis or summary
        if _scene_desc:
            await hass.async_add_executor_job(
                lambda: scene_memory.record_scene(entity_id, _scene_desc))
    except Exception:
        pass
    # Pattern learning — the vision model's semantic verdict (delivery / person /
    # vehicle / animal …) is the richest camera signal there is; record it as a
    # normalised, de-duped learnable event so routines like "a package arrives
    # midday" or "someone at the door → porch light" can be mined. (v7.97.0)
    try:
        from . import camera_learning
        camera_learning.record_camera_event(
            hass, camera_entity=entity_id, label=judgment["category"], source="vision",
        )
    except Exception:
        pass
    # Proactive-briefing snapshot record
    try:
        from .proactive_briefing import record_snapshot
        record_snapshot(
            camera_name=camera_name,
            camera_entity=entity_id,
            analysis=summary,
            detection_type=judgment["category"],
            urgency="medium" if judgment["notable"] else "low",
        )
    except Exception:
        pass

    # ── Announce — gated by notability + important-only for auto reviews ──────
    spoke = False
    if announce:
        # A recognised resident in their own home is not a spoken alert unless the
        # owner opted into location narration (9.267.0).
        _narrate_wa = False
        try:
            from . import presence
            _narrate_wa = presence.narrate_whereabouts_enabled()
        except Exception:
            _narrate_wa = False
        _say = _announce_decision(
            judgment, analysis,
            gate_announce=gate_announce, level=_alert_level(hass),
            narrate_whereabouts=_narrate_wa,
        )
        if _say:
            await async_announce(hass, _say, tts_entity, speakers)
            spoke = True

    _LOGGER.info(
        "JARVIS: %s → notable=%s cat=%s | %s",
        camera_name, judgment["notable"], judgment["category"], summary[:80],
    )
    # Shadow mode (kernel Phase 1): record the completed scene analysis on the
    # event bus. Best-effort; never affects the analysis result returned below.
    try:
        from .events import publish as _publish_event
        from .kernel import from_camera_analysis
        _cat = judgment.get("category")
        _publish_event(hass, from_camera_analysis(
            entity_id, summary or analysis,
            objects=[_cat] if _cat else None,
            importance=0.6 if judgment.get("notable") else 0.3,
        ))
    except Exception:
        pass
    return {
        "success": True,
        "analysis": analysis,
        "summary": summary,
        "notable": judgment["notable"],
        "category": judgment["category"],
        "speak": judgment.get("speak"),
        "spoke": spoke,
        "camera": camera_name,
        "source": integration,
        "image_bytes": sum(len(fb) for fb in frame_bytes),
    }


# ─── Event listeners for push-based analysis ─────────────────────────────────

def _nest_device_to_camera(hass: HomeAssistant, nest_device_id: str) -> Optional[str]:
    """Look up which camera entity belongs to this Nest device ID."""
    try:
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)

        # Find the HA device whose identifiers contain the nest_device_id.
        # HA 2026.08+ deprecated using DeviceRegistry.devices as a mapping
        # (.values()/.get()/membership), removed in 2027.9; iterating the
        # registry directly is the supported replacement and yields DeviceEntry.
        # Normalise defensively so this still works on older cores whose
        # iteration yields device ids instead of entries.
        target_device_id: Optional[str] = None
        for device in dev_reg.devices:
            if isinstance(device, str):
                device = dev_reg.devices[device]
            for identifier_tuple in device.identifiers:
                # identifier_tuple is (domain, identifier_str)
                if len(identifier_tuple) >= 2 and nest_device_id in str(identifier_tuple[1]):
                    if identifier_tuple[0] == "nest":
                        target_device_id = device.id
                        break
            if target_device_id:
                break

        if not target_device_id:
            return None

        # Find the camera entity belonging to that device
        for ent in ent_reg.entities.values():
            if ent.device_id == target_device_id and ent.domain == "camera":
                return ent.entity_id
    except Exception as exc:
        _LOGGER.debug("JARVIS: _nest_device_to_camera error: %s", exc)

    return None


@callback
def _handle_nest_event(hass: HomeAssistant, event: Event) -> None:
    """
    Cache nest_event data so subsequent analyze_camera calls can fetch the
    high-res event-media image.
    """
    try:
        data = event.data
        device_id = data.get("device_id") or data.get("nest_device_id")
        event_id  = data.get("nest_event_id") or data.get("event_id")
        if not device_id or not event_id:
            return

        entity_id = _nest_device_to_camera(hass, device_id)
        if not entity_id:
            return

        _EVENT_CACHE[entity_id] = {
            "event_id": event_id,
            "device_id": device_id,
            "ts": datetime.now(timezone.utc).replace(tzinfo=None),
            "source": "nest",
        }
        _LOGGER.debug("JARVIS: cached Nest event %s for %s", event_id, entity_id)
        try:
            hass.bus.async_fire("jarvis_camera_event", {
                "entity_id": entity_id,
                "source": "nest",
                "label": str(data.get("event_type") or data.get("type") or "motion"),
                "confidence": None,
            })
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:
        _LOGGER.debug("JARVIS: error caching Nest event: %s", exc)


@callback
def _handle_frigate_event(hass: HomeAssistant, event: Event) -> None:
    """
    Cache Frigate event data. Frigate publishes events via MQTT on
    frigate/events with payload containing type (new/update/end) and data.
    HA's MQTT integration fires state changes on frigate/events sensors.
    """
    try:
        data = event.data
        # Frigate events payload structure
        if data.get("type") == "new":
            after = data.get("after") or data.get("before") or {}
            camera_name = after.get("camera")
            event_id    = after.get("id")
            if not camera_name or not event_id:
                return

            entity_id = f"camera.{camera_name.lower()}"
            if not hass.states.get(entity_id):
                return

            _EVENT_CACHE[entity_id] = {
                "event_id": event_id,
                "label": str(after.get("label") or ""),
                "device_id": camera_name,
                "ts": datetime.now(timezone.utc).replace(tzinfo=None),
                "source": "frigate",
            }
            _LOGGER.debug("JARVIS: cached Frigate event %s for %s", event_id, entity_id)
            # Surface an importance signal the command-center panel can auto-focus on.
            try:
                _score = after.get("score") or after.get("top_score")
                hass.bus.async_fire("jarvis_camera_event", {
                    "entity_id": entity_id,
                    "source": "frigate",
                    "label": str(after.get("label", "object")),
                    "confidence": round(float(_score) * 100) if _score is not None else None,
                })
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:
        _LOGGER.debug("JARVIS: error caching Frigate event: %s", exc)


def register_event_listeners(hass: HomeAssistant) -> list:
    """
    Register HA event listeners that populate _EVENT_CACHE for
    push-based camera analysis. Returns a list of unsub callables.
    """
    unsubs = []

    # These handlers cache event data and fire `jarvis_camera_event` via
    # hass.bus.async_fire — a loop-only API. They must be registered as
    # `@callback` so HA runs them on the event loop; a bare lambda is neither a
    # callback nor a coroutine, so HA dispatches it to an executor thread, and the
    # async_fire inside then trips HA's thread-safety guard (HA 2026.x). The
    # bodies are non-blocking, so loop execution is correct.
    @callback
    def _nest_listener(e: Event) -> None:
        _handle_nest_event(hass, e)

    @callback
    def _frigate_listener(e: Event) -> None:
        _handle_frigate_event(hass, e)

    # Nest — the integration fires events like 'nest_event' or device triggers
    try:
        unsubs.append(hass.bus.async_listen("nest_event", _nest_listener))
    except Exception as exc:
        _LOGGER.debug("JARVIS: could not subscribe to nest_event: %s", exc)

    # Frigate — events are on the MQTT bus; HA re-fires them as 'frigate_event'
    # but the most reliable source is the bus event from the Frigate HA integration
    try:
        unsubs.append(hass.bus.async_listen("frigate_event", _frigate_listener))
    except Exception as exc:
        _LOGGER.debug("JARVIS: could not subscribe to frigate_event: %s", exc)

    # Learn from what the cameras see: turn each jarvis_camera_event (the
    # semantic Frigate/Nest detection above) into a normalised, de-duped,
    # learnable event in the pattern store — so "front door sees a person ~5:40pm"
    # and "driveway sees a vehicle → garage opens" become minable routines rather
    # than raw snapshot churn. (v7.97.0)
    try:
        from . import camera_learning
        unsubs.append(hass.bus.async_listen(
            "jarvis_camera_event", lambda e: camera_learning.on_camera_event(hass, e)))
    except Exception as exc:
        _LOGGER.debug("JARVIS: could not subscribe camera learning: %s", exc)

    _LOGGER.info("JARVIS: camera event listeners registered (%d subscriptions)", len(unsubs))
    return unsubs


# ─── Auto-analyze helpers for automation-less use ────────────────────────────

class _FakeCall:
    """Minimal ServiceCall stand-in for internal async_analyze_camera calls."""
    def __init__(self, data: dict):
        self.data = data


_SUBJECT_PAT = re.compile(
    r"\b(person|people|man|woman|men|women|someone|somebody|individual|child|"
    r"children|kid|figure|delivery|courier|mail\s*carrier|package|parcel|box|"
    r"vehicle|car|truck|van|suv|motorcyc|bicycle|dog|cat|animal|visitor|"
    r"stranger|guest|face)\b", re.I,
)
_NO_SUBJECT_PAT = re.compile(
    r"\b(no one|no-one|nobody|no person|no people|empty|deserted|unoccupied|"
    r"nothing notable|nothing of note|no visible|no activity|no movement|"
    r"appears? (?:empty|clear|quiet|still)|static scene|just (?:the )?(?:yard|"
    r"street|driveway|grass|lawn|porch))\b", re.I,
)


def _scene_has_subject(analysis: str) -> bool:
    """
    Heuristic: did the vision pass actually capture a subject (person/vehicle/
    package/animal) rather than an empty scene? Used to decide whether to fall
    back to the recorded event media for a doorbell press where the live frames
    may show an already-empty doorway.
    """
    if not analysis:
        return False
    if _NO_SUBJECT_PAT.search(analysis) and not _SUBJECT_PAT.search(analysis):
        return False
    return bool(_SUBJECT_PAT.search(analysis))


async def _analyze_doorbell_press(
    hass: HomeAssistant,
    groq_client,
    honorific: str,
    tts_entity: str | None,
    speakers: list[str],
    entity_id: str,
    reason: str,
) -> dict:
    """
    Doorbell PRESS analysis. Someone deliberately rang, so capture matters.

    Strategy: analyse the live clip first (it shows the *current* state — the
    visitor may still be standing there). If that clip caught no subject — the
    person stepped away in the seconds before capture — fall back to the most
    recent recorded EVENT MEDIA, which froze the subject at the moment of the
    press. Whichever pass actually found someone is the one announced (gated on
    notability) and logged for training. Neither pass announces on its own; the
    announcement is issued once, here, for the chosen result.
    """
    prompt = (
        f"{reason}. Someone is at the door. Identify who is there and what they "
        f"are doing — appearance, clothing, whether they carry a package or wait, "
        f"any vehicle behind them. Focus on what {honorific} would want to know."
    )

    # Pass 1 — live clip (announce suppressed; we decide below)
    live_call = _FakeCall({
        "entity_id": entity_id, "prompt": prompt,
        "announce": False, "frames": 3, "interval": 1.2,
    })
    res = await async_analyze_camera(
        hass, live_call, groq_client, honorific, tts_entity, speakers, gate_announce=True,
    )
    used = "live"

    # Pass 2 — recorded event media fallback when the live clip caught no subject
    if not (res.get("success") and _scene_has_subject(res.get("analysis", ""))):
        ev = await _fetch_nest_event_image(hass, entity_id)
        if ev:
            ev = _downscale_jpeg(ev)
            ev_call = _FakeCall({
                "entity_id": entity_id,
                "prompt": prompt + " (This frame was captured at the moment the doorbell rang.)",
                "announce": False,
            })
            res2 = await async_analyze_camera(
                hass, ev_call, groq_client, honorific, tts_entity, speakers,
                gate_announce=True, force_images=[ev],
            )
            # Prefer the event-media pass if it found a subject, or if the live
            # pass failed outright.
            if res2.get("success") and (
                _scene_has_subject(res2.get("analysis", "")) or not res.get("success")
            ):
                res, used = res2, "event-media"

    # Single, notability-gated announcement for the chosen result
    if res.get("success"):
        if res.get("notable") and res.get("speak"):
            await async_announce(hass, res["speak"], tts_entity, speakers)
            res["spoke"] = True
        # Training data — every analysed press, regardless of whether it spoke
        try:
            from . import doorbell_training
            await hass.async_add_executor_job(
                doorbell_training.log_event,
                _camera_friendly_name(hass, entity_id), entity_id, used, res,
            )
        except Exception as exc:
            _LOGGER.debug("JARVIS: doorbell training log error: %s", exc)
        # Package/mail detection — reuse the press description (no extra vision call)
        try:
            from . import package_monitor
            await package_monitor.note_from_doorbell(
                hass, groq_client, honorific, tts_entity, speakers,
                entity_id, res.get("analysis", ""),
            )
        except Exception as exc:
            _LOGGER.debug("JARVIS: doorbell package note error: %s", exc)

    _LOGGER.info(
        "JARVIS doorbell press on %s analysed (%s frames) → notable=%s",
        entity_id, used, res.get("notable"),
    )
    return res


async def async_visitor_observation(
    hass: HomeAssistant,
    groq_client,
    honorific: str,
    entity_id: str,
) -> None:
    """
    SILENT visitor learning. A person event at the door is analysed for the
    training dataset and the cognitive record — never spoken, never pushed.
    Doorbell-press announcements remain the only voiced camera events; this just
    lets JARVIS quietly learn who comes and goes (couriers' patterns, regulars,
    strangers) now that vision calls cost effectively nothing.
    Prefers the recorded event media (it froze the person), falls back to live.
    """
    await asyncio.sleep(2)
    img = await _fetch_nest_event_image(hass, entity_id)
    if not img:
        img = await _get_best_image(hass, entity_id)
    if not img:
        return
    img = _downscale_jpeg(img)
    fc = _FakeCall({
        "entity_id": entity_id,
        "prompt": (
            "A person was detected at the door (no doorbell press). Briefly note "
            "who: appearance, apparent purpose (delivery, passer-by, approaching, "
            "leaving), any package or vehicle. One or two sentences."
        ),
        "announce": False,
    })
    res = await async_analyze_camera(
        hass, fc, groq_client, honorific, None, [],
        gate_announce=True, force_images=[img],
    )
    if res.get("success"):
        try:
            from . import doorbell_training
            await hass.async_add_executor_job(
                doorbell_training.log_event,
                _camera_friendly_name(hass, entity_id), entity_id, "visitor", res,
            )
        except Exception as exc:
            _LOGGER.debug("JARVIS: visitor learning log error: %s", exc)
        _LOGGER.info("JARVIS visitor observation on %s logged (silent)", entity_id)


async def async_auto_analyze_on_event(
    hass: HomeAssistant,
    groq_client,
    honorific: str,
    tts_entity: str | None,
    speakers: list[str],
    entity_id: str,
    reason: str = "Motion detected",
    doorbell: bool = False,
    announce: bool = True,
) -> None:
    """
    Auto-analyze a camera event. For doorbell presses (doorbell=True) this uses
    the press-specific path with event-media fallback. Otherwise (manual service
    / non-doorbell) it analyses a short live clip with notability-gated announce.

    ``announce=False`` runs the same analysis SILENTLY — no spoken result — so a
    high-frequency trigger (e.g. a generic HA motion sensor, #140) can feed scene
    learning and best-effort face recognition without adding spoken alerts. The
    recognition hook inside :func:`async_analyze_camera` fires either way.
    """
    await asyncio.sleep(3)  # let event propagate & media become fetchable

    if doorbell:
        await _analyze_doorbell_press(
            hass, groq_client, honorific, tts_entity, speakers, entity_id, reason,
        )
        return

    call = _FakeCall({
        "entity_id": entity_id,
        "prompt": (
            f"{reason}. Describe what you see clearly. "
            f"If there is a person, describe their appearance and what they're doing. "
            f"If there is a vehicle or package, note it. "
            f"Focus on what {honorific} would want to know."
        ),
        "announce": bool(announce),
        "frames": 3,
        "interval": 1.2,
    })
    await async_analyze_camera(
        hass, call, groq_client, honorific,
        tts_entity if announce else None, speakers if announce else [],
        gate_announce=True, throttle=True,
    )
