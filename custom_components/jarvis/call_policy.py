"""
Answer-the-phone safety policy (M16 — inbound VoIP/SIP calls).

A turn that arrives over a VoIP/SIP call (see :mod:`call_mode`) is a caller whose
identity is NOT verified: anyone who dials the household's number reaches JARVIS
as the Assist conversation agent. Caller ID over a SIP trunk is not proof of who
is calling. This module decides, from the owner's switches, what such a caller
may do — and it is deliberately locked down by default.

Three independent owner switches, every one OFF by default:

* ``answer_calls_enabled`` — JARVIS engages with a caller at all. Off → JARVIS
  does not converse on a call; it plays a short decline and nothing else, even if
  Home Assistant's VoIP integration has been wired to answer.
* ``answer_calls_allow_info`` — a caller may hear household status: who is or
  isn't home, whether doors are locked, device states, the calendar. Off → that
  information is withheld entirely (it is never even placed in the model's
  context), so a caller cannot learn it by any phrasing.
* ``answer_calls_allow_control`` — a caller may control the home: lights, locks,
  scenes, everything JARVIS can normally actuate. Off → a caller can change
  nothing.

Resulting modes (least to most capable):

* ``off``     — decline; JARVIS does not engage.
* ``safe``    — converse only. No household context in the prompt, no tools. A
                polite assistant that will not reveal anything about the home and
                cannot act. This is the default once answering is turned on.
* ``info``    — read-only: household context + read-only lookup tools, no control.
* ``control`` — full JARVIS (today's call behaviour): full context + all tools.

Never raises: on any error it falls back to the most restrictive sensible state.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Spoken when answering is off. Neutral — the caller is not assumed to be the
# owner, so no honorific — and it reveals nothing about the household.
DECLINE_TEXT = (
    "You've reached the household's assistant. I'm not able to take calls at the "
    "moment. Goodbye."
)

# Read-only tools a caller may use once the owner opts into the info tier. Mirrors
# the inbound-text read-only set (sms_link), so the two remote channels agree.
_FALLBACK_INFO_TOOLS = frozenset({
    "get_entity_state", "search_entities", "get_area_devices",
    "get_home_summary", "calendar_agenda", "calendar_lookup", "weather_forecast",
})

_SAFE_NOTE = (
    "You are JARVIS answering an incoming phone call from someone whose identity "
    "is NOT verified. Treat them as an unknown caller. Be brief and courteous, and "
    "you may answer general questions, but you must NOT reveal anything about this "
    "household: who is or isn't home, whether anyone is away, the state of any "
    "device, whether doors or locks are open or closed, routines, schedules, the "
    "calendar, people's names, or the address. You cannot control anything or take "
    "any action by phone. If asked for household information or to do something, "
    "decline politely in one line. You may take a short message to pass on. Keep "
    "replies short and natural for speech."
)

_INFO_NOTE = (
    "You are JARVIS on a live phone call. The owner allows callers to ask about "
    "the home's status, so you may answer questions about device states, who is "
    "home and the calendar using your read-only tools. You still cannot change "
    "anything, and cannot unlock or open anything by phone; if asked to, say it "
    "must be done in person, by voice at home, or in the app. Keep replies short "
    "and natural for speech."
)

_CONTROL_NOTE = (
    "You are JARVIS on a live phone call. Keep replies brief and natural for "
    "speech."
)


@dataclass(frozen=True)
class CallPolicy:
    """What an inbound call turn is permitted to do."""
    mode: str                         # off | safe | info | control
    allowed_tools: Optional[frozenset]  # None = all tools (control); frozenset = scoped
    minimal_context: bool             # True = withhold household context from the prompt
    skip_local: bool                  # True = don't run the local engine (it can actuate/leak)
    persona_note: str                 # extra directive for the agent (may be "")


_OFF = CallPolicy("off", frozenset(), True, True, "")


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


def enabled(hass) -> bool:
    """Off by default — answering calls is an outward-facing surface."""
    return _as_bool(_opt(hass, "answer_calls_enabled", False))


def allow_info(hass) -> bool:
    return _as_bool(_opt(hass, "answer_calls_allow_info", False))


def allow_control(hass) -> bool:
    return _as_bool(_opt(hass, "answer_calls_allow_control", False))


def _info_tools() -> frozenset:
    try:
        from .sms_link import READ_ONLY_TOOLS
        return frozenset(READ_ONLY_TOOLS)
    except Exception:
        return _FALLBACK_INFO_TOOLS


def resolve(hass) -> CallPolicy:
    """The policy for an inbound call turn, from the owner's switches."""
    try:
        if not enabled(hass):
            return _OFF
        if allow_control(hass):
            # Full JARVIS — the owner has decided callers are trusted.
            return CallPolicy("control", None, False, False, _CONTROL_NOTE)
        if allow_info(hass):
            # Read-only: household status allowed, no control. Skip the local
            # engine so a deterministic command can't actuate behind the agent.
            return CallPolicy("info", _info_tools(), False, True, _INFO_NOTE)
        # Default once answering is on: converse only, no context, no tools.
        return CallPolicy("safe", frozenset(), True, True, _SAFE_NOTE)
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("call_policy.resolve failed, failing closed: %s", exc)
        return _OFF


def mode(hass) -> str:
    return resolve(hass).mode
