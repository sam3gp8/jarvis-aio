"""
JARVIS text messages through the Google Voice integration (MCU-GCR-002, M16
outside channel, owner-only slice).

Two abilities, each behind its own switch, both OFF by default (roadmap rule 1):

* ``sms_owner_enabled`` — JARVIS texts the owner. Alerts that already push to
  the owner's phone (intrusion, hazard, cognitive alerts, appliance alerts,
  "tell me when you see them", the ``send_notification`` tool) and reminders
  that fire are also sent as a text to ``sms_owner_number``.
* ``sms_inbound_enabled`` — the owner texts JARVIS. When a new text arrives
  from an approved number (``sms_owner_number`` plus ``sms_allowed_numbers``),
  JARVIS answers it in the same conversation. Replies run with a read-only tool
  set: a text can ask about the house, calendar and weather, but cannot
  actuate anything, because a sender number is not proof of identity.

Transport is the separate Google Voice integration (``google_voice.send_sms``,
repo sam3gp8/google-voice-ha). It is disposable transport (rule 7): the owner
number, approved numbers and the journal stay inside JARVIS. Only numbers the
owner typed into JARVIS are ever texted, so nothing reaches anyone outside the
household without the owner's own grant (rule 4); learning cannot add a number.

Google Voice 0.6.0 and later fires ``google_voice_message_received`` for each
new incoming text, so several texts in one check, or the same text twice, are
each answered. Older versions expose the inbox only as a polled sensor
(``Google Voice latest``: the newest conversation's text, ``thread_id`` and
``read``), which can miss those; it is used only when the sensor does not say
that events are fired. The inbox is checked once a minute, so a reply can lag
by about that long. The sender is read from the conversation id
(``t.+15551234567``); a group conversation or any other id form is ignored. The
sensor does not say who wrote a text, so there a message is answered only while
its conversation is unread; otherwise a text the owner sends from Google Voice
to someone else would be answered. Events cover incoming texts only.

Never raises into callers: every public coroutine returns a bool / None.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from typing import Optional

_LOGGER = logging.getLogger(__name__)

GV_DOMAIN = "google_voice"
GV_SEND = "send_sms"
GV_EVENT = "google_voice_message_received"

# Owner-text limits: one text is short, and a looping alert must not be able to
# flood the owner's phone or burn the Google Voice account's sending reputation.
MAX_CHARS = 320
OUT_MAX_PER_WINDOW = 10
OUT_WINDOW_S = 3600.0
DEDUP_WINDOW_S = 120.0

# Inbound limits: a chatty or spoofed sender cannot run the model in a loop.
IN_MAX_PER_WINDOW = 20
IN_WINDOW_S = 3600.0
REPLY_TIMEOUT_S = 180.0    # a stuck model must not hold up the next text
HISTORY_TURNS = 6          # messages kept per sender for a follow-up question

# Read-only tools a texted question may use. Nothing here changes the home.
READ_ONLY_TOOLS = frozenset({
    "get_entity_state", "search_entities", "get_area_devices",
    "get_home_summary", "calendar_agenda", "calendar_lookup",
    "weather_forecast",
})

_OUT_TS: list[float] = []
_IN_TS: list[float] = []
_RECENT: dict[str, float] = {}           # owner-text dedup: text -> sent at
_ECHOES: deque = deque(maxlen=50)        # (normalized text, sent at) we sent
_HISTORY: dict[str, list[dict]] = {}     # number -> chat messages
_REPLYING: dict[str, asyncio.Lock] = {}  # number -> one answer at a time
_ENTRY = {"entry": None}                 # config entry, for the model config


def reset_for_tests() -> None:
    _OUT_TS.clear()
    _IN_TS.clear()
    _RECENT.clear()
    _ECHOES.clear()
    _HISTORY.clear()
    _REPLYING.clear()
    _ENTRY["entry"] = None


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
    number is taken as US/Canada, where personal Google Voice numbers live."""
    digits = re.sub(r"[\s().-]", "", str(value or ""))
    if re.fullmatch(r"\+[1-9]\d{6,14}", digits):
        return digits
    if re.fullmatch(r"1?[2-9]\d{9}", digits):
        return "+1" + digits[-10:]
    return None


def owner_number(hass) -> Optional[str]:
    return normalize_number(_opt(hass, "sms_owner_number", ""))


def approved_numbers(hass) -> set[str]:
    """The owner's number plus the numbers the owner listed. Only numbers typed
    into JARVIS by the owner; nothing learned is ever added."""
    raw = _opt(hass, "sms_allowed_numbers", "") or ""
    items = raw if isinstance(raw, (list, tuple)) else re.split(r"[,;\n]", str(raw))
    out = {n for n in (normalize_number(i) for i in items) if n}
    own = owner_number(hass)
    if own:
        out.add(own)
    return out


def owner_texts_enabled(hass) -> bool:
    return _as_bool(_opt(hass, "sms_owner_enabled", False)) and bool(owner_number(hass))


def inbound_enabled(hass) -> bool:
    return _as_bool(_opt(hass, "sms_inbound_enabled", False))


def transport_ready(hass) -> bool:
    try:
        return bool(hass.services.has_service(GV_DOMAIN, GV_SEND))
    except Exception:
        return False


# ── sending ─────────────────────────────────────────────────────────────────

def _norm_text(text: str) -> str:
    return " ".join(str(text or "").split())


def _clip(text: str) -> str:
    text = _norm_text(text)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS - 1].rstrip() + "…"


def _log(msg: str) -> None:
    try:
        from .websocket import jarvis_log
        jarvis_log("SMS", msg)
    except Exception:
        _LOGGER.debug("sms: %s", msg)


def _mask(number: str) -> str:
    return f"…{number[-4:]}" if number else "?"


async def _send(hass, text: str, *, recipient: str | None = None,
                thread_id: str | None = None) -> bool:
    data = {"message": text}
    if thread_id:
        data["thread_id"] = thread_id
    else:
        data["recipient"] = recipient
    try:
        await hass.services.async_call("google_voice", "send_sms", data, blocking=True)
    except Exception as exc:
        _log(f"send failed: {exc}")
        return False
    _ECHOES.append((_norm_text(text)[:255], time.monotonic()))
    return True


async def async_text_owner(hass, message: str, *, kind: str = "alert") -> bool:
    """Text ``message`` to the owner's number when the owner turned the switch
    on. Returns True only when Google Voice accepted it. Never raises.

    Deduplicated (the same text within two minutes is sent once, so call sites
    that both push and fall back cannot double-text) and rate limited."""
    try:
        if not owner_texts_enabled(hass) or not transport_ready(hass):
            return False
        text = _clip(message)
        if not text:
            return False
        now = time.monotonic()
        for key, ts in list(_RECENT.items()):
            if now - ts >= DEDUP_WINDOW_S:
                _RECENT.pop(key, None)
        if text in _RECENT:
            return False
        _OUT_TS[:] = [t for t in _OUT_TS if now - t < OUT_WINDOW_S]
        if len(_OUT_TS) >= OUT_MAX_PER_WINDOW:
            _log(f"owner text skipped ({kind}): rate limit")
            return False
        _RECENT[text] = now
        number = owner_number(hass)
        if not await _send(hass, text, recipient=number):
            _RECENT.pop(text, None)
            return False
        _OUT_TS.append(now)
        _log(f"texted owner {_mask(number)} ({kind}, {len(text)} chars)")
        return True
    except Exception as exc:
        _LOGGER.debug("sms owner text failed: %s", exc)
        return False


def text_owner_soon(hass, message: str, *, kind: str = "alert") -> None:
    """Fire-and-forget wrapper for sync call sites. Never raises."""
    try:
        if owner_texts_enabled(hass):
            hass.async_create_task(async_text_owner(hass, message, kind=kind))
    except Exception:
        pass


def resolve_recipient(hass, to: str) -> tuple[Optional[str], bool]:
    """Map ``to`` — a saved SIP contact's name, or a phone number — to a
    normalized ``+E.164`` number and whether it is an *approved* recipient (the
    owner's own number or one the owner listed in ``sms_allowed_numbers``, plus
    any name/number the owner saved as a SIP contact, since the owner entered
    those too). Returns ``(None, False)`` when ``to`` is not a number and matches
    no saved contact. Learning never adds a recipient — only numbers/contacts the
    owner typed in resolve here (rule 4)."""
    raw = str(to or "").strip()
    if not raw:
        return None, False
    approved = approved_numbers(hass)
    # A saved SIP contact by name (case-insensitive). The owner entered these, so
    # a match counts as approved.
    try:
        from . import sip_call
        for name, number in (sip_call.contacts(hass) or {}).items():
            if str(name).strip().lower() == raw.lower():
                num = normalize_number(number)
                if num:
                    return num, True
    except Exception:
        pass
    num = normalize_number(raw)
    if not num:
        return None, False
    return num, (num in approved)


async def async_send_text(hass, to: str, message: str, *,
                          allow_unapproved: bool = False,
                          kind: str = "send_text") -> dict:
    """Send a text to a recipient. Returns a JSON-safe dict: ``{"success": True,
    "to": "…1234"}`` or ``{"error": …}``. Never raises.

    Transport must be ready (the Google Voice send service present). The
    recipient is resolved through :func:`resolve_recipient`; an *unapproved*
    number (one the owner never typed and not a saved contact) is refused unless
    ``allow_unapproved`` is set — which only the owner-operated panel does, where
    the number is the owner's own explicit action. The agent texting tool passes
    it false, so the model can only text the owner, a listed number, or a saved
    contact. Shares the owner-text rate limit and dedup so neither the panel nor
    the model can flood a number."""
    try:
        if not transport_ready(hass):
            return {"error": "texting isn't available — turn on SMS in "
                    "JARVIS Settings → Text messages and connect Google Voice"}
        text = _clip(message)
        if not text:
            return {"error": "what should I say?"}
        number, approved = resolve_recipient(hass, to)
        if not number:
            return {"error": f"I don't have a number for '{to}'. Add them as a "
                    "contact, or give me the number."}
        if not approved and not allow_unapproved:
            return {"error": "that number isn't the owner, a listed number, or a "
                    "saved contact — I only text numbers you've given me."}
        now = time.monotonic()
        _OUT_TS[:] = [t for t in _OUT_TS if now - t < OUT_WINDOW_S]
        if len(_OUT_TS) >= OUT_MAX_PER_WINDOW:
            _log(f"text to {_mask(number)} skipped ({kind}): rate limit")
            return {"error": "too many texts just now; try again shortly"}
        dkey = f"{number}|{_norm_text(text)[:255]}"
        for key, ts in list(_RECENT.items()):
            if now - ts >= DEDUP_WINDOW_S:
                _RECENT.pop(key, None)
        if dkey in _RECENT:
            return {"error": "I just sent that same text a moment ago"}
        _RECENT[dkey] = now
        if not await _send(hass, text, recipient=number):
            _RECENT.pop(dkey, None)
            return {"error": "the text didn't go through"}
        _OUT_TS.append(now)
        _log(f"texted {_mask(number)} ({kind}, {len(text)} chars)")
        return {"success": True, "to": _mask(number)}
    except Exception as exc:
        _LOGGER.debug("sms send_text failed: %s", exc)
        return {"error": "the text couldn't be sent"}


# ── receiving ───────────────────────────────────────────────────────────────

def sender_from_thread(thread_id) -> Optional[str]:
    """The other party of a one-to-one SMS conversation (``t.+15551234567``),
    or None for a group or any other id form."""
    tid = str(thread_id or "")
    if not tid.startswith("t."):
        return None
    return normalize_number(tid[2:])


def _is_echo(text: str) -> bool:
    now = time.monotonic()
    t = _norm_text(text)[:255]
    return any(e == t and now - ts < 3600 for e, ts in _ECHOES)


def inbound_message(hass, old_state, new_state) -> Optional[tuple[str, str, str]]:
    """Decide whether a change of the ``Google Voice latest`` sensor is a new
    text JARVIS should answer. Returns (number, thread_id, text) or None.
    Pure apart from reading config; no I/O."""
    if new_state is None or old_state is None:
        return None
    bad = ("unknown", "unavailable", "")
    if old_state.state in bad or new_state.state in bad:
        return None       # startup / reconnect: the inbox snapshot is not news
    text = new_state.state
    attrs = new_state.attributes or {}
    if attrs.get("message_event") == GV_EVENT:
        return None       # this text also arrives as an event; answer it once
    if text == old_state.state and attrs.get("thread_id") == (
            old_state.attributes or {}).get("thread_id"):
        return None
    if attrs.get("read") is not False:
        return None       # outgoing, or already handled on a phone
    return _approved_text(hass, attrs.get("thread_id"), text)


def _approved_text(hass, thread_id, text: str) -> Optional[tuple[str, str, str]]:
    """(number, thread_id, text) for a one-to-one text from an approved number
    that JARVIS did not send itself, else None."""
    number = sender_from_thread(thread_id)
    if not number or number not in approved_numbers(hass):
        return None
    if _is_echo(text):
        return None
    return number, str(thread_id), text


def event_message(hass, data) -> Optional[tuple[str, str, str]]:
    """The same decision for a Google Voice message event, which is fired once
    per new incoming text. Pure apart from reading config; no I/O.

    ``read`` is not checked: it belongs to the conversation, so JARVIS's reply
    to one text could mark the next one read before it is reported."""
    text = str(data.get("text") or "")
    if not text.strip():
        return None
    found = _approved_text(hass, data.get("thread_id"), text)
    sender = data.get("sender")
    if found and sender and normalize_number(sender) != found[0]:
        return None       # the sender and the conversation disagree
    return found


async def _default_reply(hass, number: str, text: str) -> str:
    """Answer one texted message with JARVIS's model and read-only tools."""
    from . import jarvis_config
    from .agent import run_agent
    from .const import CONF_MODEL, DEFAULT_MODEL, DOMAIN, resolve_provider_base_url
    from .cognitive_core import _provider_api_key
    entry = _ENTRY["entry"]
    rc = None
    try:
        rc = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get("runtime_config")
    except Exception:
        rc = None
    config = dict(await hass.async_add_executor_job(
        jarvis_config.effective_config_with_runtime, entry, rc) or {})
    provider = config.get("llm_provider", "groq")
    honorific = config.get("honorific", "sir")
    persona = (
        "You are JARVIS, answering a text message from "
        f"{honorific}'s approved phone. Reply as one plain text message, at most "
        "two short sentences, no markdown or lists. You can look things up but "
        "you cannot change anything in the home by text; if asked to, say it "
        "needs to be done in person, by voice or in the app."
    )
    history = _HISTORY.setdefault(number, [])
    history.append({"role": "user", "content": text})
    del history[:-HISTORY_TURNS]
    answer = await run_agent(
        hass,
        messages=list(history),
        persona=persona,
        provider_name=provider,
        api_key=await hass.async_add_executor_job(_provider_api_key, config, provider),
        model=config.get(CONF_MODEL, DEFAULT_MODEL),
        base_url=resolve_provider_base_url(config, provider),
        temperature=0.4,
        config=config,
        allowed_tools=set(READ_ONLY_TOOLS),
        interactive=False,
    )
    answer = _norm_text(answer)
    if answer:
        history.append({"role": "assistant", "content": answer})
        del history[:-HISTORY_TURNS]
    return answer


async def async_handle_inbound(hass, old_state, new_state, *, reply_fn=None) -> bool:
    """Answer a new text from an approved number. True when a reply was sent."""
    try:
        if not inbound_enabled(hass):
            return False
        found = inbound_message(hass, old_state, new_state)
        return bool(found) and await _answer(hass, *found, reply_fn=reply_fn)
    except Exception as exc:
        _log(f"inbound text failed: {exc!r}")
        return False


async def async_handle_event(hass, data, *, reply_fn=None) -> bool:
    """Answer a text reported by a Google Voice event. True when a reply was
    sent. Never raises."""
    try:
        if not inbound_enabled(hass):
            return False
        found = event_message(hass, data)
        return bool(found) and await _answer(hass, *found, reply_fn=reply_fn)
    except Exception as exc:
        _log(f"inbound text failed: {exc!r}")
        return False


async def _answer(hass, number: str, thread_id: str, text: str, *, reply_fn=None) -> bool:
    """Rate limit, then reply in the same conversation. Texts from one number
    are answered one at a time, in order, so each sees the previous exchange."""
    async with _REPLYING.setdefault(number, asyncio.Lock()):
        now = time.monotonic()
        _IN_TS[:] = [t for t in _IN_TS if now - t < IN_WINDOW_S]
        if len(_IN_TS) >= IN_MAX_PER_WINDOW:
            _log(f"text from {_mask(number)} not answered: rate limit")
            return False
        _IN_TS.append(now)
        _log(f"text from {_mask(number)} ({len(text)} chars)")
        reply = await asyncio.wait_for(
            (reply_fn or _default_reply)(hass, number, text), REPLY_TIMEOUT_S)
        reply = _clip(reply or "")
        if not reply:
            return False
        if not await _send(hass, reply, thread_id=thread_id):
            return False
        _log(f"replied to {_mask(number)} ({len(reply)} chars)")
        return True


def _latest_sensor_ids(hass) -> list[str]:
    """Entity ids of Google Voice's ``latest`` sensor (one per account)."""
    try:
        from homeassistant.helpers import entity_registry as er
        reg = er.async_get(hass)
        return [e.entity_id for e in reg.entities.values()
                if e.platform == GV_DOMAIN and str(e.unique_id).endswith("_latest")]
    except Exception:
        return []


def async_setup(hass, entry=None):
    """Listen for new texts. Returns an unsubscribe callable. Cheap when the
    switch is off or Google Voice is not installed: the event never fires, or
    the handler returns at the first check."""
    _ENTRY["entry"] = entry
    try:
        from homeassistant.core import callback
        from homeassistant.helpers.event import async_track_state_change_event
    except Exception:
        return lambda: None

    @callback
    def _received(event) -> None:
        hass.async_create_task(async_handle_event(hass, event.data))

    unsub_event = hass.bus.async_listen(GV_EVENT, _received)
    ids = _latest_sensor_ids(hass)
    if not ids:
        return unsub_event

    # Google Voice before 0.6.0 only has the sensor.
    @callback
    def _changed(event) -> None:
        data = event.data
        hass.async_create_task(async_handle_inbound(
            hass, data.get("old_state"), data.get("new_state")))

    _log(f"listening for texts on {', '.join(ids)}")
    unsub_sensor = async_track_state_change_event(hass, ids, _changed)

    def _unsub() -> None:
        unsub_event()
        unsub_sensor()

    return _unsub
