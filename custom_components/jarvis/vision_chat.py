"""
JARVIS photo input (MCU-GCR-002, M18 — new perception inputs; closes gap 10).

Until now vision ran only on *camera* entities — there was no way to simply show
JARVIS a picture and ask about it. This module lets the owner share an image in
the panel chat (or a companion-app share) and ask a question about it, routed to
the Vision role.

Privacy rules this module holds to:

* **Request-scoped, never retained.** The image lives only for the duration of
  the one turn that asks about it. Nothing here stores it, caches it, or writes
  it to disk or the log, so there is nothing for another resident to retrieve
  later — a shared photo is gone the moment the answer returns.
* **Never logged.** Image bytes never reach `jarvis_log` or `_LOGGER`; only sizes
  and outcomes are logged.
* **Owner-initiated, guarded.** On by default (a user types a question against a
  picture they chose), but behind a panel switch, and with a hard size cap so a
  huge upload can't block the event loop or the provider.

Deterministic about *routing* (the configured Vision provider/model), not about
the answer; it reuses the same vision client the camera path uses. Never raises
into callers: returns a result dict and logs on failure.
"""
from __future__ import annotations

import base64
import binascii
import logging
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Allowed image types (what common vision models accept). A share of anything
# else is refused rather than passed through.
ALLOWED_MIME = ("image/jpeg", "image/png", "image/webp", "image/gif")

# Hard cap on the decoded image size. A vision provider and the executor thread
# both hold the bytes, so an unbounded upload is a denial-of-service on the loop.
MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MiB

DEFAULT_MAX_TOKENS = 700

_SYSTEM = (
    "You are JARVIS, the household assistant, looking at an image the owner has "
    "just shared with you in chat. Answer their question about the image plainly "
    "and briefly, describing only what you can actually see. If the question asks "
    "for something the image doesn't show, say so. You are a helpful assistant, "
    "not a medical, legal or safety authority: do not diagnose, and for anything "
    "consequential suggest confirming with a professional."
)


# ── config ───────────────────────────────────────────────────────────────────

def _opt(hass, key: str, default=None):
    """Panel-live runtime_config first, then config.json. Never raises."""
    try:
        from .const import DOMAIN
        for data in (hass.data.get(DOMAIN, {}) or {}).values() if hass else ():
            rc = data.get("runtime_config") if isinstance(data, dict) else None
            if isinstance(rc, dict) and rc.get(key) not in (None, ""):
                return rc[key]
    except Exception:
        pass
    try:
        from . import jarvis_config
        v = jarvis_config.get(key, None)
        return default if v in (None, "") else v
    except Exception:
        return default


def _as_bool(v, default: bool = False) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def photo_chat_enabled(hass) -> bool:
    """On by default — sharing a picture to ask about it is a benign, always
    owner-initiated action. The switch lets an owner who never wants an image
    leaving the box (vision may be a cloud model) turn it off."""
    return _as_bool(_opt(hass, "photo_chat_enabled", True), True)


# ── image parsing ────────────────────────────────────────────────────────────

def parse_image(image: str) -> tuple:
    """Parse a shared image into ``(mime, base64_str)`` or raise ``ValueError``.

    Accepts a ``data:<mime>;base64,<data>`` URL (what the panel sends). The mime
    must be an allowed image type and the decoded bytes within the size cap."""
    if not isinstance(image, str) or not image.strip():
        raise ValueError("no image provided")
    raw = image.strip()
    if not raw.startswith("data:"):
        raise ValueError("image must be a data URL")
    try:
        header, b64 = raw.split(",", 1)
    except ValueError:
        raise ValueError("malformed image data URL")
    mime = header[len("data:"):].split(";", 1)[0].strip().lower()
    if mime not in ALLOWED_MIME:
        raise ValueError(f"unsupported image type: {mime or 'unknown'}")
    if ";base64" not in header.lower():
        raise ValueError("image must be base64-encoded")
    b64 = b64.strip()
    # Validate decodability and enforce the size cap on the DECODED bytes.
    try:
        decoded = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("image is not valid base64")
    if not decoded:
        raise ValueError("image is empty")
    if len(decoded) > MAX_IMAGE_BYTES:
        raise ValueError(
            f"image is too large ({len(decoded) // 1024} KiB; "
            f"limit {MAX_IMAGE_BYTES // (1024 * 1024)} MiB)")
    return mime, b64


# ── the ask ──────────────────────────────────────────────────────────────────

def _vision_provider_model(hass) -> tuple:
    provider = str(_opt(hass, "vision_provider", "groq") or "groq")
    try:
        from .camera import VISION_MODEL as _VM
    except Exception:
        _VM = "qwen/qwen3.6-27b"
    model = str(_opt(hass, "vision_model", _VM) or _VM)
    return provider, model


async def ask(hass, *, text: str, image: str, honorific: Optional[str] = None,
              chat=None) -> dict:
    """Answer a question about a shared image, routed to the Vision role.

    ``text`` is the owner's question; ``image`` a ``data:`` URL. ``chat`` is an
    injectable seam — a callable ``(messages, **kw) -> {"text": ...}`` — used in
    tests so no real provider/client is needed; by default it runs the configured
    vision client in an executor. The image is held only for this call and is
    never stored or logged. Returns ``{"ok", "response"}`` or ``{"ok": False,
    "error"}``. Never raises."""
    question = str(text or "").strip()
    try:
        if not photo_chat_enabled(hass):
            return {"ok": False, "error": "photo input is turned off",
                    "disabled": True}
        try:
            mime, b64 = parse_image(image)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if not question:
            question = "What is in this image?"

        addr = f"{honorific}, " if honorific else ""
        prompt = f"{addr}{question}".strip()
        messages = [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:{mime};base64,{b64}"}},
                {"type": "text", "text": prompt},
            ]},
        ]

        provider, model = _vision_provider_model(hass)
        if chat is None:
            chat = await _default_chat(hass, provider, model)
        if chat is None:
            return {"ok": False,
                    "error": "no vision model is configured or reachable"}

        try:
            result = await hass.async_add_executor_job(
                lambda: chat(messages=messages, max_tokens=DEFAULT_MAX_TOKENS,
                             model_override=model or None))
        except TypeError:
            # An injected test seam may be a plain callable without the executor.
            result = chat(messages=messages, max_tokens=DEFAULT_MAX_TOKENS,
                          model_override=model or None)

        answer = _clean((result or {}).get("text", ""))
        if not answer:
            return {"ok": False,
                    "error": f"the vision model '{model}' returned nothing — "
                             "it may not accept images"}
        _LOGGER.debug("JARVIS: photo chat answered (%s/%s, %d chars)",
                      provider, model, len(answer))
        return {"ok": True, "response": answer, "provider": provider,
                "model": model}
    except Exception as exc:
        _LOGGER.debug("JARVIS: photo chat failed: %s", exc)
        return {"ok": False, "error": "could not analyse the image"}


def _clean(text: str) -> str:
    text = str(text or "").strip()
    # Reuse the camera path's <think>-stripping so a reasoning vision model's
    # scratchpad never leaks into the chat answer.
    try:
        from .camera import _strip_think
        text = _strip_think(text).strip()
    except Exception:
        pass
    return text


async def _default_chat(hass, provider: str, model: str):
    """Build the configured vision client and return its ``chat`` callable, or
    None if a client can't be made. Construction does blocking SSL/secret I/O, so
    it runs off the loop via the camera path's executor-wrapped maker."""
    try:
        from .camera import async_make_client
        client = await async_make_client(hass, provider, model, None)
        if client is None:
            return None
        return client.chat
    except Exception as exc:
        _LOGGER.debug("JARVIS: vision client build failed: %s", exc)
        return None
