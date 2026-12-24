"""
JARVIS owner confirmation — "shall I go ahead?" decided in code, not by the model.

Some actions need the user's own yes: changing the Home Assistant setup
(``administer_home``) or ringing a number that isn't a saved contact
(``place_call``). Those tools used to take a ``confirm`` flag that the *model*
filled in, so a model that skipped the question, or misread the answer, could
approve its own action.

Here the model can only PROPOSE. The sequence is:

1. ``propose`` — a tool, during a live conversation turn, stores the exact action
   and the question to ask. Nothing runs.
2. ``arm`` — when that turn's reply is ready, the conversation handler checks the
   user is actually being told the details (the number, the names). If the model
   left them out, the question is added; if the reply was already spoken, the
   proposal is dropped. A proposal that was never put to the user can't be used.
3. ``take_reply`` — the user's NEXT message in the same conversation. A plain yes
   returns the stored action to run as it was described; anything else drops it.

The model is not consulted in step 3 and cannot supply the yes. Work with no user
present (scheduled follow-ups, answered texts, automations) never opens a turn,
so it can't propose at all. Proposals are held in memory only, one per
conversation, and expire. Pure and HA-free.
"""
from __future__ import annotations

import contextvars
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional, Sequence

# Long enough to hear the question and think; short enough that a stray "yes"
# later in the day can't land on it.
TTL_S = 120.0


@dataclass
class _Turn:
    key: str
    requester: str = ""


@dataclass
class Proposal:
    question: str
    details: tuple
    run: Callable[[], Awaitable[str]]
    turn: _Turn
    armed_at: Optional[float] = None


_TURN: "contextvars.ContextVar[Optional[_Turn]]" = contextvars.ContextVar(
    "jarvis_owner_confirm_turn", default=None)
_PENDING: dict[str, Proposal] = {}

# Whole-message answers only. "yes" plus a new instruction is a new request, and
# goes to the agent, which has to propose again.
_YES = frozenset({
    # en
    "yes", "yes please", "yeah", "yep", "yup", "sure", "do it", "yes do it",
    "go ahead", "yes go ahead", "please do", "ok", "okay", "confirm",
    "confirmed", "affirmative", "proceed", "absolutely", "correct",
    # de, nl, sv, da, nb
    "ja", "ja bitte", "ja mach das", "mach das", "mach es", "bestätigt", "klar",
    "ja graag", "doe maar", "ja tack", "gör det", "ja tak", "gør det", "ja takk",
    "gjør det",
    # fr, es, it, pt, ro
    "oui", "oui vas-y", "vas-y", "d'accord", "sí", "si", "sí por favor",
    "hazlo", "adelante", "sì", "sì grazie", "fallo", "procedi", "sim",
    "sim por favor", "pode fazer", "da",
    # fi, tr
    "kyllä", "joo", "evet", "tamam",
    # cs, sk, pl, ru, uk
    "ano", "áno", "jo", "tak", "да", "да пожалуйста", "давай", "так",
    # zh
    "是", "是的", "好", "好的", "可以", "确认", "確認", "對", "对",
})


def _norm(text: str) -> str:
    t = re.sub(r"[.,!?;:。，！？]+", " ", str(text or "").casefold())
    t = " ".join(t.split())
    return re.sub(r"^(?:jarvis )|(?: (?:jarvis|sir|ma'am))$", "", t).strip()


def is_yes(text: str) -> bool:
    """A message that is nothing but agreement."""
    return _norm(text) in _YES


def requester_key(requester: Any) -> str:
    return str(getattr(requester, "effective_subject", "") or "")


def begin_turn(key: str, requester: Any = None) -> _Turn:
    """Mark the current task as a live conversation turn, which is what allows a
    tool to propose. Hand the result to :func:`arm` with the reply."""
    current = _Turn(str(key or ""), requester_key(requester))
    _TURN.set(current)
    return current


def propose(question: str, details: Sequence[Any],
            run: Callable[[], Awaitable[str]]) -> bool:
    """Hold ``run`` until the user agrees. False when no user is in the
    conversation to ask. ``details`` are what the user must be told; a tuple
    among them lists alternatives (an entity id or its friendly name)."""
    current = _TURN.get()
    if current is None or not current.key:
        return False
    _PENDING[current.key] = Proposal(
        question, tuple(details), run, current)
    return True


def _mentions(text: str, detail: Any) -> bool:
    if isinstance(detail, tuple):
        return any(_mentions(text, d) for d in detail if d)
    detail = str(detail or "")
    digits = re.sub(r"\D", "", detail)
    if len(digits) >= 3 and not re.search(r"[^\W\d_]", detail):
        # A phone number: every digit of the local part, however it's spaced.
        return digits[-7:] in re.sub(r"\D", "", text)
    return detail.casefold() in text.casefold()


def arm(current: _Turn, reply: str, *, already_spoken: bool = False) -> str:
    """Make this turn's proposal answerable, once the user has been told what it
    is. Returns the reply to give, with the question added if it was missing."""
    held = _PENDING.get(current.key)
    if held is None or held.turn is not current:
        return reply
    text = str(reply or "")
    if not all(_mentions(text, d) for d in held.details):
        if already_spoken:
            _PENDING.pop(current.key, None)
            return reply
        text = f"{text.rstrip()} {held.question}".strip()
    held.armed_at = time.monotonic()
    return text


def discard(key: str) -> None:
    _PENDING.pop(str(key or ""), None)


def take_reply(key: str, text: str, requester: Any = None) -> Optional[Proposal]:
    """The user's next message. Returns the proposal to run on a plain yes, else
    None. Either way it is used up."""
    held = _PENDING.pop(str(key or ""), None)
    if held is None or held.armed_at is None:
        return None
    if time.monotonic() - held.armed_at > TTL_S:
        return None
    who = requester_key(requester)
    if who and held.turn.requester and who != held.turn.requester:
        return None          # someone else answered
    return held if is_yes(text) else None
