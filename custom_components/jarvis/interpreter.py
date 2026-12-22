"""
JARVIS interpreter mode (MCU-GCR-002, M16 — communications beyond the room;
closes gap 17).

Two-language live interpreting for a visitor or a call: explicit start and stop,
and it also ends on an inactivity timeout. While active, each spoken turn is
translated into the other language and read back, bypassing normal handling —
until the owner says "stop interpreting", the stop tool runs, or it times out.

Local-first: translation rides whatever reasoning model is configured; with no
model reachable it degrades gracefully (it says it can't translate and keeps the
session) rather than erroring. Off by default — it hijacks the conversation path
while on. Single session at a time (one visitor/call). Never raises into callers.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

_LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 180            # inactivity window before it ends on its own
MIN_TIMEOUT_S = 30
MAX_TIMEOUT_S = 3600

# "stop interpreting" in a handful of languages, so either speaker can end it.
_STOP_RE = re.compile(
    r"\b(stop|end|finish|cancel|quit)\s+(interpreting|interpreter|translating|"
    r"translation)\b|\binterpreter\s+(off|stop|done)\b|\bstop\s+the\s+interpreter\b|"
    r"\b(alto|pare|basta|arr[êe]te|arr[êe]tez|halt|stopp|fermati|para)\b", re.I)

# Module-level single session (resets on reload, like sleep_detection/output_gate).
_SESSION: Optional[dict] = None


# ── config ───────────────────────────────────────────────────────────────────

def _opt(hass, key: str, default=None):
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


def interpreter_enabled(hass) -> bool:
    """Off by default — while on it routes every turn through translation."""
    return _as_bool(_opt(hass, "interpreter_enabled", False))


def _timeout_s(hass) -> int:
    try:
        v = int(_opt(hass, "interpreter_timeout_s", DEFAULT_TIMEOUT_S))
    except (TypeError, ValueError):
        v = DEFAULT_TIMEOUT_S
    return max(MIN_TIMEOUT_S, min(MAX_TIMEOUT_S, v))


# ── language naming ────────────────────────────────────────────────────────────

def _lang_name(hass, code: str) -> str:
    try:
        from . import language
        name = language.language_name(hass, code)
        if name:
            return name
    except Exception:
        pass
    return str(code or "").strip() or "the other language"


# ── session lifecycle ──────────────────────────────────────────────────────────

def _now() -> float:
    return time.time()


def start(hass, lang_a: str, lang_b: str, *, timeout_s: Optional[int] = None) -> dict:
    """Begin an interpreting session between two languages. Returns a dict."""
    global _SESSION
    a = str(lang_a or "").strip()
    b = str(lang_b or "").strip()
    if not a or not b:
        return {"success": False, "error": "Interpreter needs two languages."}
    if a.lower() == b.lower():
        return {"success": False, "error": "Those are the same language."}
    to = int(timeout_s) if timeout_s else _timeout_s(hass)
    to = max(MIN_TIMEOUT_S, min(MAX_TIMEOUT_S, to))
    name_a, name_b = _lang_name(hass, a), _lang_name(hass, b)
    _SESSION = {"lang_a": a, "lang_b": b, "name_a": name_a, "name_b": name_b,
                "started_at": _now(), "last_at": _now(), "timeout_s": to}
    return {"success": True, "lang_a": a, "lang_b": b, "name_a": name_a,
            "name_b": name_b, "timeout_s": to,
            "message": f"Interpreter on, between {name_a} and {name_b}. "
                       f"Say 'stop interpreting' to end."}


def active_session() -> Optional[dict]:
    return dict(_SESSION) if _SESSION else None


def is_active(hass) -> bool:
    """A session exists and the feature is enabled. (Expiry is handled lazily on
    the next turn, so a stale session is stopped with a spoken timeout notice.)"""
    return bool(_SESSION) and interpreter_enabled(hass)


def is_expired(now: Optional[float] = None) -> bool:
    if not _SESSION:
        return False
    now = now if now is not None else _now()
    return (now - _SESSION.get("last_at", 0)) > _SESSION.get("timeout_s", DEFAULT_TIMEOUT_S)


def touch(now: Optional[float] = None) -> None:
    if _SESSION:
        _SESSION["last_at"] = now if now is not None else _now()


def stop(reason: str = "command") -> dict:
    global _SESSION
    was = _SESSION is not None
    _SESSION = None
    return {"success": True, "stopped": was, "reason": reason}


def is_stop_command(text: str) -> bool:
    return bool(_STOP_RE.search(str(text or "")))


# ── translation ────────────────────────────────────────────────────────────────

def _shared_client(hass):
    try:
        from .const import DOMAIN
        for data in (hass.data.get(DOMAIN, {}) or {}).values():
            if isinstance(data, dict) and data.get("client") is not None:
                return data["client"]
    except Exception:
        pass
    return None


async def _default_translate(hass, text: str, name_a: str, name_b: str) -> Optional[str]:
    """One-shot translation via the configured reasoning model. Returns None when
    no model is reachable (caller degrades gracefully)."""
    provider = _shared_client(hass)
    if provider is None:
        return None
    system = (
        f"You are a live interpreter between {name_a} and {name_b}. Detect which "
        f"of the two languages the message is in and translate it into the OTHER "
        f"one. Output ONLY the translation — no quotes, no language labels, no "
        f"explanation. Preserve meaning, tone and names."
    )
    try:
        resp = await hass.async_add_executor_job(
            lambda: provider.chat(
                [{"role": "system", "content": system},
                 {"role": "user", "content": str(text)}],
                temperature=0.0, max_tokens=400,
            )
        )
        out = resp.get("text", "") if isinstance(resp, dict) else str(resp)
        return str(out or "").strip() or None
    except Exception as exc:
        _LOGGER.warning("JARVIS interpreter translate failed: %s", exc)
        return None


async def translate(hass, text: str, *, translator=None) -> Optional[str]:
    """Translate one utterance for the active session. ``translator`` is an
    injectable coroutine (hass, text, name_a, name_b) -> str|None, for tests."""
    if not _SESSION:
        return None
    fn = translator or _default_translate
    return await fn(hass, text, _SESSION["name_a"], _SESSION["name_b"])


# ── per-turn handler (the conversation hook calls this while active) ────────────

async def async_handle_turn(hass, text: str, *, translator=None,
                            now: Optional[float] = None) -> Optional[str]:
    """While interpreting, translate the turn (or end on a stop command / timeout)
    and return the line to speak. Returns None when there is no active session, so
    the caller handles the turn normally. Never raises."""
    try:
        if not is_active(hass):
            return None
        t = str(text or "").strip()

        if is_stop_command(t):
            stop("command")
            return "Interpreter mode off."

        if is_expired(now):
            stop("timeout")
            return "Interpreter mode timed out and is now off."

        if not t:
            return None  # nothing to translate; let the pipeline handle silence

        out = await translate(hass, t, translator=translator)
        touch(now)
        if not out:
            # No model reachable — degrade gracefully, keep the session.
            return "I can't translate right now — the language model isn't reachable."
        return out
    except Exception as exc:
        _LOGGER.debug("JARVIS interpreter turn: %s", exc)
        return None
