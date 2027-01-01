"""M21 gap 19 — AI Task provider: the pure, Home-Assistant-free core.

HA's AI Task platform (2025.8+) lets an automation, script or the dashboard hand
one job to an AI entity — ``generate_data`` (typed structured output), a yes/no or
free-form question about text or an attachment ("evaluate"), and, where a cloud
image provider is configured, ``generate_image``. Registering a JARVIS AI Task
entity means a household can keep its one AI inside ordinary automations instead of
bolting a second conversation integration beside JARVIS.

The entity itself lives in ``ai_task.py`` (it subclasses HA's ``AITaskEntity`` and so
can only be imported inside real Home Assistant). Everything that can be reasoned
about without HA — the governance gate, the restricted-audience privacy rule for
attachments, the structured-output prompt and parse, the M11 claim typing, and the
cloud-only image gate — lives here so it is pure and unit-testable.

Non-negotiables this core encodes:
  * An AI Task has no requester identity, so the M3 privacy guard treats its audience
    as RESTRICTED: no private-room camera snapshot, no resident disclosure.
  * The entity only generates data/images. It holds no conversation and calls no
    actuator — device changes still go through the authority-gated agent tools.
  * Local-first: the data/evaluate path never requires a cloud provider; only
    image generation does, and its absence never blocks data.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# M11 claim typing — a value an AI generated is an *inference*, labelled as such,
# never asserted as fact. (Same vocabulary the kernel's inquiry primitive defines;
# the label is used directly, not the engine — see whatif.py for the same choice.)
CLAIM_TYPE_GENERATED = "inference"

_THINK_RE = re.compile(r"<think>.*?</think>", re.I | re.S)
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


# ── config access (mirrors car.py / whatif.py) ────────────────────────────────

def _opt(hass, key: str, default=None):
    """Read a runtime/config option. Tolerates a missing hass or data shape."""
    try:
        from .const import DOMAIN
    except Exception:
        DOMAIN = "jarvis"
    try:
        data = (hass.data.get(DOMAIN) or {}) if hass is not None else {}
    except Exception:
        return default
    for _eid, bucket in (data.items() if isinstance(data, dict) else []):
        if not isinstance(bucket, dict):
            continue
        rc = bucket.get("runtime_config")
        if isinstance(rc, dict) and key in rc:
            return rc[key]
    return default


def _as_bool(v, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def enabled(hass) -> bool:
    """The AI Task entity is a new capability surface, so it ships OFF by default
    and is turned on from the panel (Sam's "every option in the UI" rule)."""
    return _as_bool(_opt(hass, "ai_task_enabled", False), False)


# ── restricted-audience privacy rule for attachments ──────────────────────────

def attachment_decision(media_content_id: str, *, is_private_room: bool,
                        audience_restricted: bool = True) -> tuple:
    """An AI Task carries no requester identity, so its audience is restricted.
    A camera snapshot of a private room must not be handed to a restricted or
    unknown audience. Returns (allow: bool, reason: str).

    Non-camera attachments and snapshots of non-private areas are allowed.
    """
    mcid = str(media_content_id or "")
    looks_camera = ("camera" in mcid.lower()) or mcid.lower().startswith("media-source://camera")
    if looks_camera and is_private_room and audience_restricted:
        return (False, "A camera snapshot of a private room can't go to an AI Task "
                       "(no requester, so the audience is restricted).")
    return (True, "")


def restricted_by_default() -> bool:
    """An AI Task started by an automation has no requester — always restricted."""
    return True


_PRIVATE_ROOM_WORDS = ("bedroom", "bathroom", "bath", "ensuite", "en-suite",
                       "toilet", "washroom", "shower", "dressing", "nursery")


def looks_private_room(area_name: str = "", *, area_id=None,
                       bedroom_area_ids=()) -> bool:
    """Is a camera's area a private room? True if its area id is a configured
    bedroom area, or its area name reads private (bedroom/bathroom/…). Fails CLOSED:
    an unknown area (no id and no name) is treated as private so its snapshot is
    refused rather than leaked."""
    ids = set(bedroom_area_ids or ())
    if area_id is not None and area_id in ids:
        return True
    name = str(area_name or "").strip().lower()
    aid = str(area_id or "").strip().lower()
    if not name and not aid:
        return True  # can't tell → private
    hay = name + " " + aid
    return any(w in hay for w in _PRIVATE_ROOM_WORDS)


# ── structured output: prompt + parse ─────────────────────────────────────────

def structure_field_names(structure) -> list:
    """Best-effort field names from HA's ``structure`` selector schema: a plain
    dict mapping name → spec, or a voluptuous-style schema exposing ``.schema``."""
    if structure is None:
        return []
    schema = getattr(structure, "schema", structure)
    if isinstance(schema, dict):
        names = []
        for k in schema.keys():
            # vol.Required/Optional wrap the key; str() yields the field name.
            name = getattr(k, "schema", k)
            names.append(str(name))
        return names
    return []


def build_data_messages(instructions: str, structure=None, *, system: Optional[str] = None,
                        honorific: Optional[str] = None) -> list:
    """Build the provider message list for a data task. When a structure is given,
    the model is told to return a single JSON object with exactly those keys and no
    prose. The system prompt makes clear this is a data job with no device control."""
    sys_txt = system or (
        "You are JARVIS generating data for a home automation. You are not having a "
        "conversation and you cannot control any device, run any scene, or call any "
        "service — only produce the requested data. Be accurate and concise; if you "
        "are inferring rather than certain, still answer but do not invent specifics."
    )
    fields = structure_field_names(structure)
    user = str(instructions or "")
    if fields:
        user += (
            "\n\nReturn ONLY a single JSON object with exactly these keys: "
            + ", ".join(fields)
            + ". No explanation, no markdown, no code fence — just the JSON object."
        )
    msgs = [{"role": "system", "content": sys_txt}]
    if honorific:
        msgs[0]["content"] += " Address no one; this is a background task."
    msgs.append({"role": "user", "content": user})
    return msgs


def clean_text(text: str) -> str:
    """Strip a reasoning model's <think> block and a surrounding ```json fence."""
    s = _THINK_RE.sub("", str(text or "")).strip()
    # drop a leading ```json / ``` and a trailing ```
    s = re.sub(r"^\s*```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```\s*$", "", s)
    return s.strip()


def parse_data_response(text: str, structure=None) -> tuple:
    """Parse a provider reply into the task's ``data``. Returns (data, ok, note).

    With a structure: expect a JSON object; keep the requested keys (noting any that
    are missing); non-JSON → ok False with an empty object and a plain note (never a
    fabricated value). Without a structure (an "evaluate" question): return the
    cleaned free-form answer as {"text": ...}.
    """
    cleaned = clean_text(text)
    fields = structure_field_names(structure)
    if not fields:
        return ({"text": cleaned}, True, "")
    # pull the first {...} object out, in case the model added stray prose
    obj_txt = cleaned
    if not obj_txt.startswith("{"):
        m = re.search(r"\{.*\}", cleaned, re.S)
        if m:
            obj_txt = m.group(0)
    try:
        parsed = json.loads(obj_txt)
    except Exception:
        return ({}, False, "The model did not return valid JSON for the requested "
                           "structure.")
    if not isinstance(parsed, dict):
        return ({}, False, "The model returned JSON but not an object.")
    data = {k: parsed.get(k) for k in fields}
    missing = [k for k in fields if parsed.get(k) is None]
    note = ("" if not missing
            else "Missing from the model's answer: " + ", ".join(missing) + ".")
    return (data, True, note)


def provenance(provider: str, model: str) -> dict:
    """The M11-typed provenance for a generated result, for the logbook/chat log —
    a generated field is an inference, labelled, not asserted as fact."""
    return {"claim_type": CLAIM_TYPE_GENERATED,
            "generated_by": "%s:%s" % (provider or "?", model or "?")}


# ── cloud-only image gate ─────────────────────────────────────────────────────

def _image_provider(hass) -> str:
    return str(_opt(hass, "ai_task_image_provider", "") or "").strip()


# Provider → default image model. The panel field takes a provider name, or
# "provider:model" to choose another model when one of these is retired.
IMAGE_MODELS = {
    "openai": "gpt-image-2.6-flare",
    "gemini": "gemini-3.1-flash-image",
}


def image_target(hass) -> Optional[tuple]:
    """(provider, model) from the setting, or None when blank or unsupported."""
    provider, _, model = _image_provider(hass).partition(":")
    provider = provider.strip().lower()
    if provider not in IMAGE_MODELS:
        return None
    return provider, model.strip() or IMAGE_MODELS[provider]


def image_request(provider: str, model: str, prompt: str, api_key: str) -> dict:
    """The HTTP request (url, headers, json) that draws one image."""
    if provider == "openai":
        return {
            "url": "https://api.openai.com/v1/images/generations",
            "headers": {"Authorization": f"Bearer {api_key}"},
            "json": {"model": model, "prompt": prompt, "n": 1},
        }
    from urllib.parse import quote
    name = quote(model.removeprefix("models/"), safe="")
    return {
        "url": "https://generativelanguage.googleapis.com/v1beta/models/"
               f"{name}:generateContent",
        "headers": {"x-goog-api-key": api_key},
        "json": {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
        },
    }


def parse_image_response(provider: str, body) -> tuple:
    """(image bytes, mime type, revised prompt) from a provider's answer. Raises
    ValueError, with a reason fit to show, when it holds no image."""
    import base64
    body = body if isinstance(body, dict) else {}
    if provider == "openai":
        item = (body.get("data") or [{}])[0] or {}
        if item.get("b64_json"):
            fmt = str(body.get("output_format") or "png")
            return (base64.b64decode(item["b64_json"]), f"image/{fmt}",
                    item.get("revised_prompt"))
        raise ValueError("the provider returned no image")
    blocked = (body.get("promptFeedback") or {}).get("blockReason")
    if blocked:
        raise ValueError(f"the provider declined the request ({blocked})")
    for cand in body.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            blob = part.get("inlineData") or {}
            mime = str(blob.get("mimeType") or "")
            if blob.get("data") and mime.startswith("image/") and not part.get("thought"):
                return base64.b64decode(blob["data"]), mime, None
    raise ValueError("the provider returned no image")


def image_generation_available(hass) -> tuple:
    """generate_image works only when a cloud image provider is configured; the
    offline data path never depends on it. Returns (available: bool, reason)."""
    prov = _image_provider(hass)
    if not prov:
        return (False, "Image generation needs a cloud image provider set in "
                       "Settings → Conversation; the data path works without it.")
    if image_target(hass) is None:
        return (False, f"JARVIS can't generate images with '{prov}'. Set the image "
                       "provider to openai or gemini in Settings → Conversation.")
    return (True, "")


def supported_feature_names(hass) -> list:
    """Which AITaskEntityFeature flags the entity advertises. GENERATE_DATA and
    SUPPORT_ATTACHMENTS always; GENERATE_IMAGE only with a cloud image provider."""
    names = ["GENERATE_DATA", "SUPPORT_ATTACHMENTS"]
    if image_generation_available(hass)[0]:
        names.append("GENERATE_IMAGE")
    return names
