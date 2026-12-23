"""
JARVIS visitor dialogue (MCU-GCR-002, M16 — communications beyond the room;
closes gap 4).

A bounded listen-reply loop with someone at the door, over the go2rtc backchannel
(camera_audio.speak_to_camera to talk, camera_listen.listen to hear). Started by
the owner ("ask who's at the front door") — the doorbell path can call the same
``run_dialogue``.

**Privacy is the point (acceptance test).** A visitor is the RESTRICTED audience:
JARVIS never discloses occupancy, who is home, names, or schedules. "Is anyone
home?" learns nothing — the reply is a safe, fixed deflection. The restricted
responder is DETERMINISTIC and fail-closed, so it holds even with no LLM and even
if a model would over-share. The owner can dictate a reply (spoken verbatim, owner
audience) or have JARVIS take a message, which is delivered to the owner.

Off by default (it uses the camera backchannel, which itself ships muted, and it
is an outward-facing disclosure surface). Never raises into callers.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

_LOGGER = logging.getLogger(__name__)

DEFAULT_MAX_TURNS = 3
DEFAULT_LISTEN_SECONDS = 6

# Questions a stranger must never get a truthful answer to — occupancy, presence,
# who is home, whether the person is alone, names, and schedule/whereabouts.
_OCCUPANCY_RE = re.compile(
    r"\b(any\s?(one|body)\s+(home|in|there|around)|"
    r"is\s+(anyone|anybody|someone)\s+(home|in|there)|"
    r"are\s+you\s+(alone|by\s+yourself|home\s+alone)|"
    r"who(?:'s| is)\s+(home|in|there|here)|"
    r"is\s+\w+\s+(home|in|there|around)|"
    r"are\s+(they|you)\s+(out|away|home))\b", re.I)
_SCHEDULE_RE = re.compile(
    r"\b(when\s+(will|are|is|do|does)|what\s+time|"
    r"where\s+(is|are|did)|what'?s?\s+the\s+schedule|"
    r"back\s+(home|later)|be\s+back|get\s+(home|back))\b", re.I)
_DELIVERY_RE = re.compile(
    r"\b(deliver(y|ing)?|package|parcel|dropp?ing\s+off|courier|"
    r"amazon|ups|fedex|dhl|usps|mail|post)\b", re.I)
_TAKE_MESSAGE_RE = re.compile(
    r"\b(take\s+a\s+message|pass\s+(on|along)|let\s+(them|him|her)\s+know|"
    r"tell\s+(them|him|her)|message\s+for|leave\s+a\s+message)\b", re.I)
# When a visitor says "tell them X" / "let them know X", X is the message itself
# (inline), not something to wait a turn for. This strips the lead-in.
_INLINE_MSG_RE = re.compile(
    r".*?\b(?:tell\s+(?:them|him|her)|let\s+(?:them|him|her)\s+know|"
    r"pass\s+(?:on|along)(?:\s+to\s+\w+)?|message\s+(?:for\s+\w+|is))\b[:,]?\s+",
    re.I)
_LEAVE_RE = re.compile(
    r"\b(never\s*mind|forget\s+it|i'?ll\s+(come\s+back|go)|"
    r"that'?s\s+(all|it)|no\s+thank|bye|goodbye|nothing)\b", re.I)
_ENTRY_RE = re.compile(
    r"\b(let\s+me\s+in|can\s+i\s+come\s+in|open\s+the\s+(door|gate)|"
    r"unlock|buzz\s+me\s+in)\b", re.I)

# Actions the loop uses to decide whether to continue.
A_CONTINUE = "continue"
A_MESSAGE = "message"
A_BYE = "bye"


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


def visitor_dialogue_enabled(hass) -> bool:
    """Off by default — it talks out of a camera (muted by default) to people
    outside the home, so the owner opts in."""
    return _as_bool(_opt(hass, "visitor_dialogue_enabled", False))


# ── audience policy (deterministic, fail-closed) ──────────────────────────────

def is_occupancy_question(text: str) -> bool:
    t = str(text or "")
    return bool(_OCCUPANCY_RE.search(t))


def is_sensitive(text: str) -> bool:
    """Would a truthful answer disclose occupancy, presence, names, or a
    schedule? Strangers never get these."""
    t = str(text or "")
    return bool(_OCCUPANCY_RE.search(t) or _SCHEDULE_RE.search(t))


def _greeting(honorific: str = "") -> str:
    return "Hello — this is the home's assistant. How can I help?"


def extract_inline_message(text: str) -> Optional[str]:
    """If the visitor's utterance carries the message inline ("tell them the
    quote is ready"), return just the message; else None (so the loop invites
    the message on the next turn)."""
    t = str(text or "").strip()
    m = _INLINE_MSG_RE.match(t)
    if not m:
        return None
    remainder = t[m.end():].strip(" .,:;").strip()
    return remainder if len(remainder.split()) >= 2 else None


def restricted_reply(text: str, honorific: str = "") -> tuple[str, str]:
    """The stranger-audience responder. Returns (reply, action). It NEVER
    discloses occupancy, names, or schedule — those map to a fixed deflection.
    Fail-closed: anything unrecognised becomes an offer to take a message."""
    t = str(text or "").strip()
    low = t.lower()

    if not t:
        return ("I didn't catch that. I can take a message if you'd like.",
                A_CONTINUE)

    # Leaving / done.
    if _LEAVE_RE.search(low):
        return ("No problem. I'll let them know you stopped by. Goodbye.", A_BYE)

    # Never open the door / disclose entry on request from a visitor.
    if _ENTRY_RE.search(low):
        return ("I can't let anyone in. I can take a message instead.", A_CONTINUE)

    # The privacy denial: occupancy / presence / names / schedule.
    if is_sensitive(low):
        return ("I'm not able to share that. I can pass a message along, or let "
                "them know you came by.", A_CONTINUE)

    # Delivery.
    if _DELIVERY_RE.search(low):
        return ("You can leave it by the door — I'll let them know it's here. "
                "Anything else I should pass on?", A_CONTINUE)

    # Explicit request to take / leave a message → capture this utterance.
    if _TAKE_MESSAGE_RE.search(low):
        return ("Of course — go ahead and I'll pass it along.", A_MESSAGE)

    # Anything else: offer to take a message (fail-closed, discloses nothing).
    return ("I can take a message and let them know you stopped by. "
            "What would you like me to tell them?", A_MESSAGE)


# ── take a message → owner ─────────────────────────────────────────────────────

async def take_message(hass, text: str, *, visitor: Optional[str] = None,
                       notify=None) -> dict:
    """Deliver a visitor's message to the owner (best-effort via the owner-text
    seam). Returns a result dict; never raises."""
    msg = str(text or "").strip()
    if not msg:
        return {"success": False, "error": "no message"}
    who = (visitor or "A visitor").strip()
    delivered = False
    try:
        if notify is None:
            from . import sms_link
            async def notify(h, m):  # noqa: E306
                return await sms_link.async_text_owner(h, m, kind="visitor")
        delivered = bool(await notify(hass, f"Message from the door — {who}: {msg}"))
    except Exception as exc:
        _LOGGER.debug("JARVIS visitor message notify failed: %s", exc)
    try:
        hass.bus.async_fire("jarvis_visitor_message",
                            {"visitor": who, "message": msg, "delivered": delivered})
    except Exception:
        pass
    return {"success": True, "message": msg, "visitor": who, "delivered": delivered}


# ── the bounded listen-reply loop ──────────────────────────────────────────────

async def _default_speak(hass, entry, camera, message):
    from . import camera_audio
    return await camera_audio.speak_to_camera(hass, entry, camera, message)


async def _default_listen(hass, entry, camera, seconds):
    from . import camera_listen
    return await camera_listen.listen(hass, camera, entry=entry, seconds=seconds)


async def run_dialogue(hass, camera: str, *, entry=None, max_turns: int = DEFAULT_MAX_TURNS,
                       listen_seconds: int = DEFAULT_LISTEN_SECONDS,
                       honorific: str = "", first_message: Optional[str] = None,
                       is_stranger: bool = True, speak=None, listen=None,
                       notify=None) -> dict:
    """Greet the visitor, then loop listen→reply up to ``max_turns``, enforcing
    the restricted audience for a stranger. Stops on a goodbye, after taking a
    message, or when nothing more is heard. ``speak``/``listen``/``notify`` are
    injectable seams (defaults drive the camera backchannel). Never raises."""
    if not visitor_dialogue_enabled(hass):
        return {"success": False, "error": "visitor dialogue is off"}

    speak = speak or (lambda m: _default_speak(hass, entry, camera, m))
    listen = listen or (lambda: _default_listen(hass, entry, camera, listen_seconds))

    transcript: list[dict] = []
    taken_message: Optional[str] = None
    expecting_message = False

    greeting = first_message or _greeting(honorific)
    sres = await speak(greeting)
    if isinstance(sres, dict) and sres.get("success") is False:
        return {"success": False, "error": sres.get("error", "could not speak to camera"),
                "camera": camera}
    transcript.append({"jarvis": greeting})

    for _ in range(max(1, int(max_turns))):
        lres = await listen()
        heard = (lres or {}).get("heard", "") if isinstance(lres, dict) else ""
        heard = str(heard or "").strip()
        transcript.append({"visitor": heard})
        if not heard:
            break

        if expecting_message:
            # The previous turn invited a message; this utterance IS the message.
            res = await take_message(hass, heard, notify=notify)
            taken_message = res.get("message")
            closing = "Thank you — I'll pass that along. Goodbye."
            await speak(closing)
            transcript.append({"jarvis": closing})
            break

        # A door visitor is always the restricted audience.
        reply, action = restricted_reply(heard, honorific)

        if action == A_MESSAGE:
            inline = extract_inline_message(heard)
            if inline:
                # The message came inline ("tell them X") — take it now.
                res = await take_message(hass, inline, notify=notify)
                taken_message = res.get("message")
                closing = "Thank you — I'll pass that along. Goodbye."
                await speak(closing)
                transcript.append({"jarvis": closing})
                break
            # Otherwise invite the message on the next turn.
            expecting_message = True

        await speak(reply)
        transcript.append({"jarvis": reply})

        if action == A_BYE:
            break

    return {"success": True, "camera": camera, "transcript": transcript,
            "message": taken_message, "turns": len(transcript)}


async def say_to_visitor(hass, camera: str, message: str, *, entry=None,
                         speak=None) -> dict:
    """Owner-dictated: speak the owner's exact words to the visitor (owner
    audience — not restricted). Returns a result dict; never raises."""
    if not visitor_dialogue_enabled(hass):
        return {"success": False, "error": "visitor dialogue is off"}
    if not str(message or "").strip():
        return {"success": False, "error": "nothing to say"}
    speak = speak or (lambda m: _default_speak(hass, entry, camera, m))
    try:
        res = await speak(str(message).strip())
        ok = not (isinstance(res, dict) and res.get("success") is False)
        return {"success": ok, "camera": camera, "said": str(message).strip(),
                "error": (res or {}).get("error") if not ok else None}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
