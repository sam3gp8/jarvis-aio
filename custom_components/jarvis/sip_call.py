"""
JARVIS places phone calls over SIP (MCU-GCR-002, M16 outside channel — calling
slice; sibling of sms_link.py's texting slice).

One ability behind one switch, OFF by default (roadmap rule 1): when
``sip_enabled`` is on and a call service is configured, JARVIS can place a voice
call — to ring a contact the owner entered ("call Mum"), or a number the owner
just spoke, optionally speaking a short message when the call connects.

Transport is whatever SIP service the owner's own Home Assistant already
exposes (``sip_call_service`` — e.g. a ``voip.*`` service, a ``notify.*`` SIP
bridge, or a ``script.*`` the owner wrote). This keeps the integration portable:
JARVIS does not embed a SIP stack or hardcode one vendor, it drives the service
the owner points it at. The SIP account password is a secret — it lives in Home
Assistant's ``secrets.yaml`` as ``jarvis_sip_password`` (write-only; never read
back to the panel, diagnostics or logs) so the owner can reference it from their
SIP config the native way, ``!secret jarvis_sip_password``.

Grant rule (rule 4): JARVIS never calls out without a matching grant or the
owner's confirmation. A number the owner entered as a contact, or the owner's
own number, is a standing grant; any other number must be confirmed on the turn.
Learning can never add a contact — only numbers the owner typed are callable
unprompted.

Never raises into callers: every public coroutine returns a bool / dict / None.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

try:  # pragma: no cover - HA is always present at runtime
    from homeassistant.exceptions import ServiceValidationError
except Exception:  # pragma: no cover - unit sandbox without homeassistant
    class ServiceValidationError(Exception):
        """Fallback so the voice-retry path imports without homeassistant."""

_LOGGER = logging.getLogger(__name__)

# A call is intrusive — a looping or confused model must not be able to dial in a
# loop. Tighter than SMS: a handful an hour, no identical call within two minutes.
CALL_MAX_PER_WINDOW = 5
CALL_WINDOW_S = 3600.0
DEDUP_WINDOW_S = 120.0
MSG_MAX_CHARS = 300

_CALL_TS: list[float] = []
_RECENT: dict[str, float] = {}           # destination -> last-placed monotonic


def reset_for_tests() -> None:
    _CALL_TS.clear()
    _RECENT.clear()


# ── config ──────────────────────────────────────────────────────────────────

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


def _as_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def normalize_number(value) -> Optional[str]:
    """``+15551234567`` form, or None if it is not a phone number. A 10-digit
    number is taken as US/Canada. Extensions / SIP URIs (``sip:...`` or
    ``name@host``) are passed through verbatim so a PBX extension still dials."""
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.lower().startswith("sip:") or "@" in raw:
        return raw
    digits = re.sub(r"[\s().-]", "", raw)
    if re.fullmatch(r"\+[1-9]\d{6,14}", digits):
        return digits
    if re.fullmatch(r"1?[2-9]\d{9}", digits):
        return "+1" + digits[-10:]
    if re.fullmatch(r"\d{2,6}", digits):     # a PBX extension
        return digits
    return None


def call_service(hass) -> str:
    """The ``domain.service`` the owner configured to place a call, or ""."""
    return str(_opt(hass, "sip_call_service", "") or "").strip()


def sip_enabled(hass) -> bool:
    return _as_bool(_opt(hass, "sip_enabled", False))


def feature_enabled(hass) -> bool:
    """On only when the owner turned it on AND configured a call service."""
    return sip_enabled(hass) and "." in call_service(hass)


def owner_number(hass) -> Optional[str]:
    # Reuse the owner's number from the texting slice when present, else sip_from.
    return normalize_number(_opt(hass, "sms_owner_number", "")) or \
        normalize_number(_opt(hass, "sip_from", ""))


def contacts(hass) -> dict[str, str]:
    """Owner-entered name → destination map. Only what the owner typed; nothing
    learned is ever added (rule 4). Keys are lowercased for lookup."""
    raw = _opt(hass, "sip_contacts", {}) or {}
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for name, dest in raw.items():
            d = normalize_number(dest)
            if name and d:
                out[str(name).strip().lower()] = d
    return out


def _field_name(hass, key: str, default: str) -> str:
    """A configurable payload field name, defaulting to a common one. Lets JARVIS
    conform to the call service's convention (the SIP gateway's, another SIP
    server's, or a plain notify service) instead of fixing one wire shape."""
    v = str(_opt(hass, key, "") or "").strip()
    return v or default


def build_payload(hass, dest: str, message: str | None) -> dict:
    """The service-call data for ``sip_call_service``. Field NAMES are
    configurable so the payload matches whatever the call service expects; the
    gateway's convention is just one supported shape. ``sip_call_extra`` adds any
    fixed fields a service needs (trunk, from-extension, …)."""
    data: dict = {}
    extra = _opt(hass, "sip_call_extra", {}) or {}
    if isinstance(extra, dict):
        for k, v in extra.items():
            if str(k).strip():
                data[str(k).strip()] = v
    data[_field_name(hass, "sip_call_number_field", "number")] = dest
    if message:
        data[_field_name(hass, "sip_call_message_field", "message")] = \
            str(message)[:MSG_MAX_CHARS]
    frm = str(_opt(hass, "sip_from", "") or "").strip()
    if frm:
        data[_field_name(hass, "sip_call_caller_id_field", "caller_id")] = frm
    return data


def _service_supports_voice(hass) -> bool:
    """True when the configured call service is one JARVIS KNOWS accepts the voice
    fields — the Google Voice place-call service (``tts_entity``/``language`` since
    0.7.0, ``voice`` since 0.8.0; an older build rejects the ``voice`` field and the
    call is retried without it). Any other service is unknown, so the voice fields
    are not sent by default — the owner can still turn them on for it explicitly."""
    return call_service(hass).split(".", 1)[0].strip().lower() == "google_voice"


def send_voice(hass) -> bool:
    """Whether to speak the call in JARVIS's own voice (``tts_entity``/voice/
    language) rather than the call engine's default.

    ON by default wherever the call service is known to accept the fields (Google
    Voice); OFF for any other service, which may not have them. An explicit panel
    value wins either way, so the owner can turn it off for Google Voice or on for
    another service. A service without the fields is never sent them by default."""
    v = _opt(hass, "sip_call_send_voice", None)
    if v in (None, ""):
        return _service_supports_voice(hass)
    return _as_bool(v)


def _picked_voice_fields(hass) -> dict:
    """The engine, language and voice picked for calls in the panel, or ``{}``.

    The panel lists these from Home Assistant itself (its TTS engines, then the
    chosen engine's languages, then that language's voices), so they are sent as
    picked. A blank engine means "speak calls the way JARVIS speaks" and returns
    ``{}``; with an engine picked, a blank language or voice means the engine's
    own default, and JARVIS's voice for its reply engine is NOT borrowed, because
    a voice ID only exists inside its engine. The language goes with the voice
    because the voice was picked from that language's list (Piper included)."""
    engine = str(_opt(hass, "sip_call_tts_engine", "") or "").strip()
    if not engine.startswith("tts."):
        return {}
    out = {_field_name(hass, "sip_call_tts_entity_field", "tts_entity"): engine}
    language = str(_opt(hass, "sip_call_tts_language", "") or "").strip()
    if language:
        out[_field_name(hass, "sip_call_language_field", "language")] = language
        voice = str(_opt(hass, "sip_call_tts_voice", "") or "").strip()
        if voice:
            out[_field_name(hass, "sip_call_voice_field", "voice")] = voice
    return out


def _voice_fields(hass) -> dict:
    """JARVIS's configured speaking voice as payload fields, or ``{}``.

    Added only when ``sip_call_send_voice`` is on. Carries the engine (``tts_entity``)
    and, when set, the engine's voice ID (e.g. ``en_GB-jarvis-medium``) and a
    language — exactly what JARVIS speaks replies with, so a call sounds like JARVIS.
    The voice ID only exists inside its engine, so it is sent together with
    ``tts_entity`` and never alone; language is sent only when the engine needs it
    (Piper encodes language in the voice name, so none is sent for Piper). Field
    NAMES are configurable like the rest of the payload, so a call service that
    names these differently still works. Never raises; an unresolved engine → ``{}``
    (the call then uses the engine's own default voice)."""
    if not send_voice(hass):
        return {}
    picked = _picked_voice_fields(hass)
    if picked:
        return picked
    try:
        from . import tts_helper
        configured = str(_opt(hass, "tts_engine", "auto") or "auto")
        tts_entity = tts_helper.resolve_tts_entity(hass, configured)
        if not tts_entity:
            return {}
        out = {_field_name(hass, "sip_call_tts_entity_field", "tts_entity"): tts_entity}
        voice = (tts_helper.voice_options(hass, tts_entity) or {}).get("voice")
        if voice:
            out[_field_name(hass, "sip_call_voice_field", "voice")] = voice
        language = tts_helper.voice_language(hass, tts_entity)
        if language:
            out[_field_name(hass, "sip_call_language_field", "language")] = language
        return out
    except Exception:
        return {}


def transport_ready(hass) -> bool:
    svc = call_service(hass)
    if "." not in svc:
        return False
    domain, name = svc.split(".", 1)
    try:
        return bool(hass.services.has_service(domain, name))
    except Exception:
        return False


# ── grant resolution ──────────────────────────────────────────────────────────

def resolve_destination(hass, to: str) -> tuple[Optional[str], bool]:
    """Map a spoken ``to`` to (destination, has_grant).

    * A contact NAME the owner entered → its number, standing grant.
    * A number equal to a contact's number or the owner's own number → grant.
    * Any other valid number/extension/URI → no standing grant (needs confirm).
    * Unparseable → (None, False).
    """
    key = str(to or "").strip().lower()
    cmap = contacts(hass)
    if key in cmap:
        return cmap[key], True
    dest = normalize_number(to)
    if not dest:
        return None, False
    granted = dest in set(cmap.values())
    own = owner_number(hass)
    if own and dest == own:
        granted = True
    return dest, granted


# ── placing ─────────────────────────────────────────────────────────────────

def _log(msg: str) -> None:
    try:
        from .websocket import jarvis_log
        jarvis_log("SIP", msg)
    except Exception:
        _LOGGER.debug("sip: %s", msg)


def _mask(dest: str) -> str:
    d = str(dest or "")
    return f"…{d[-4:]}" if len(d) >= 4 else "?"


# Emergency and special-service numbers JARVIS must NEVER place — and must never
# imply it can reach. Refused before any dispatch, independent of the call
# service (a SIP gateway refuses these too). N11 service codes + the common
# emergency numbers; premium 900 area code / 976 exchange are refused as well.
_BLOCKED_SHORT = frozenset({
    "911", "988", "999", "112", "000",
    "211", "311", "411", "511", "611", "711", "811",
})


def is_blocked_number(dest: str) -> bool:
    """True for an emergency / special-service / premium number JARVIS won't dial.
    A SIP URI or a PBX extension is left to the call service to accept or refuse."""
    raw = str(dest or "").strip()
    if raw.lower().startswith("sip:") or "@" in raw:
        return False
    digits = re.sub(r"\D", "", raw)
    if digits in _BLOCKED_SHORT:
        return True
    na = digits[1:] if len(digits) == 11 and digits.startswith("1") else digits
    if len(na) == 10 and (na.startswith("900") or na[3:6] == "976"):
        return True
    return False


def _spawn(hass, coro):
    """Run ``coro`` detached so a long call never holds up the voice turn. Prefers
    HA's background-task API (not awaited on shutdown), then a plain task, then a
    bare asyncio future for tests. Never raises."""
    try:
        maker = getattr(hass, "async_create_background_task", None)
        if maker is not None:
            return maker(coro, "jarvis_sip_call")
        maker = getattr(hass, "async_create_task", None)
        if maker is not None:
            return maker(coro)
    except Exception:
        pass
    try:
        import asyncio
        return asyncio.ensure_future(coro)
    except Exception:
        try:
            coro.close()
        except Exception:
            pass
        return None


async def _dispatch_with_voice_retry(hass, domain: str, name: str, data: dict,
                                     voice_field: str) -> None:
    """Place the call with ``blocking=True`` so a rejected voice surfaces as
    ``ServiceValidationError`` *before* anything is dialed, and on that error retry
    ONCE without the voice field — a call must not be lost over a voice setting.
    A ``ServiceValidationError`` means nothing was dialed, so the retry can never
    ring twice; any other error (or a successful dial) is never retried. Runs in
    the background and never raises."""
    try:
        await hass.services.async_call(domain, name, data, blocking=True)
    except ServiceValidationError as exc:
        if voice_field and voice_field in data:
            retry = {k: v for k, v in data.items() if k != voice_field}
            try:
                await hass.services.async_call(domain, name, retry, blocking=True)
                _log(f"call retried without JARVIS voice ({exc})")
            except Exception as exc2:
                _log(f"call failed after dropping voice: {exc2}")
        else:
            _log(f"call rejected: {exc}")
    except Exception as exc:
        _log(f"call failed: {exc}")


async def place_call(hass, *, to: str, message: str | None = None,
                     purpose: str | None = None, confirm: bool = False) -> dict:
    """Place a SIP call. Returns a JSON-safe dict: ``{"success": True, ...}`` on
    accept, or ``{"error": ...}`` (with ``needs_confirmation`` when a grant is
    missing). Never raises. Never calls out without a grant or confirmation."""
    try:
        if not sip_enabled(hass):
            return {"error": "SIP calling is off — turn it on in "
                    "JARVIS Settings → SIP"}
        svc = call_service(hass)
        if "." not in svc:
            return {"error": "no SIP call service configured — set one in "
                    "JARVIS Settings → SIP"}
        dest, granted = resolve_destination(hass, to)
        if not dest:
            return {"error": f"I don't have a number for '{to}'. Add them as a "
                    "SIP contact, or give me the number."}
        if is_blocked_number(dest):
            return {"error": "I can't place emergency or special-service calls — "
                    "please dial that yourself."}
        if not granted and not confirm:
            return {"error": "that number isn't a saved contact — confirm you "
                    "want me to call it", "needs_confirmation": True,
                    "to": _mask(dest)}
        if not transport_ready(hass):
            return {"error": f"the SIP call service '{svc}' isn't available right "
                    "now"}
        now = time.monotonic()
        for key, ts in list(_RECENT.items()):
            if now - ts >= DEDUP_WINDOW_S:
                _RECENT.pop(key, None)
        if dest in _RECENT:
            return {"error": "I just tried that number a moment ago"}
        _CALL_TS[:] = [t for t in _CALL_TS if now - t < CALL_WINDOW_S]
        if len(_CALL_TS) >= CALL_MAX_PER_WINDOW:
            _log(f"call to {_mask(dest)} skipped: rate limit")
            return {"error": "too many calls just now; try again shortly"}
        domain, name = svc.split(".", 1)
        data = build_payload(hass, dest, message)
        vfields = _voice_fields(hass)
        if vfields:
            # Speak the call in JARVIS's own voice. A rejected voice must not lose
            # the call, so this path dispatches in the background with blocking=True
            # (so ServiceValidationError surfaces before any dialing) and retries
            # once without the voice field. The turn is never held: place_call still
            # returns "calling" at once.
            data.update(vfields)
            voice_field = _field_name(hass, "sip_call_voice_field", "voice")
            _spawn(hass, _dispatch_with_voice_retry(hass, domain, name, data, voice_field))
        else:
            # Fire-and-forget: a call service (e.g. a SIP gateway) can block until
            # the call ends, up to minutes — that must never hold up a voice reply.
            # We dispatch non-blocking and return as soon as the call is placed; the
            # outcome (answered / voicemail / failed) comes from the service's own
            # event. Synchronous rejections (unknown service, bad field, refused
            # number) still raise here and surface at once.
            try:
                await hass.services.async_call(domain, name, data, blocking=False)
            except Exception as exc:
                _log(f"call to {_mask(dest)} failed: {exc}")
                return {"error": f"the call didn't go through: {exc}"}
        _RECENT[dest] = now
        _CALL_TS.append(now)
        _log(f"call → {_mask(dest)} via {svc}"
             + (f" ({purpose})" if purpose else ""))
        return {"success": True, "status": "calling", "to": _mask(dest), "via": svc}
    except Exception as exc:
        _LOGGER.debug("sip place_call failed: %s", exc)
        return {"error": "the call couldn't be placed"}


# ── calling-readiness probe (Google Voice google_voice.probe_calling) ─────────
PROBE_DOMAIN = "google_voice"
PROBE_SERVICE = "probe_calling"


def _summarize_probe(resp) -> str:
    """A short, safe status line from the probe's response (the service already
    hides secrets). Bounded; never leaks a large blob."""
    if isinstance(resp, dict):
        for key in ("status", "detail", "message", "result", "state"):
            v = resp.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()[:300]
        if resp:
            return "; ".join(f"{k}={resp[k]}" for k in list(resp)[:4])[:300]
    return "calling probe ran"


def probe_available(hass) -> bool:
    try:
        return bool(hass.services.has_service(PROBE_DOMAIN, PROBE_SERVICE))
    except Exception:
        return False


async def probe_calling(hass) -> dict:
    """Run the Google Voice calling-readiness probe when installed. Returns
    ``{"available": bool, "detail": str}``. Places no call. Never raises."""
    if not probe_available(hass):
        return {"available": False,
                "detail": "no calling probe service is installed "
                          "(install/update the Google Voice integration)"}
    try:
        # Literal domain/service so the actuator-bypass gate sees this is the
        # "google_voice" communication domain (not a world-mutating call).
        resp = await hass.services.async_call(
            "google_voice", "probe_calling", {}, blocking=True, return_response=True)
        return {"available": True, "detail": _summarize_probe(resp)}
    except Exception:
        # Older builds of the service may not return a response.
        try:
            await hass.services.async_call(
                "google_voice", "probe_calling", {}, blocking=True)
            return {"available": True,
                    "detail": "calling probe ran; check Home Assistant for the "
                              "result"}
        except Exception as exc:
            return {"available": True, "detail": f"calling probe failed: {exc}"}


# ── secret presence (write-only credential lives in secrets.yaml) ─────────────

def has_sip_password_sync(hass=None) -> bool:
    """True when a SIP password is stored in secrets.yaml. Presence only — the
    value is never returned anywhere. Blocking; call via the executor."""
    try:
        from . import ha_secrets
        path = ha_secrets._path_from_hass(hass) if hass is not None else None
        return bool(ha_secrets.get_secret_sync(
            ha_secrets.secret_key_for("sip_password"), "", path))
    except Exception:
        return False
