"""
JARVIS owner confirmation — "shall I go ahead?" decided in code, not by the model.

Some actions need the user's own yes: changing the Home Assistant setup
(``administer_home``) or ringing a number that isn't a saved contact
(``place_call``). Those tools used to take a ``confirm`` flag that the *model*
filled in, so a model that skipped the question, or misread the answer, could
approve its own action.

Here the model can only PROPOSE. The sequence is:

1. ``begin_turn`` — the conversation handler marks a live turn, and only for a
   signed-in user or a voice device. Automations firing by themselves and
   scheduled work have neither.
2. ``propose`` — a tool stores the exact action and the question. Nothing runs.
3. ``ask`` — when the reply is ready, the stored question is made the last thing
   said, word for word, whatever the model wrote. A proposal whose question was
   never asked can't be approved.
4. ``take_reply`` — the next message from the same user or device in the same
   conversation. A plain yes returns the stored action; anything else drops it.

The model is not consulted in step 4 and cannot supply the yes. Proposals are held
in memory only, one per conversation, and expire. Pure and HA-free.
"""
from __future__ import annotations

import contextvars
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

# Long enough to hear the question and think; short enough that a stray "yes"
# later in the day can't land on it.
TTL_S = 120.0

# Actionable mobile-push answers (issue #857). A plain "yes" in the conversation
# still works; these let the owner tap Yes/No on the confirmation push instead of
# opening the chat. Each proposal carries an unguessable token that rides on the
# notification's action names, so a tap resolves exactly one proposal.
ACTION_YES_PREFIX = "JARVIS_CONFIRM_YES:"
ACTION_NO_PREFIX = "JARVIS_CONFIRM_NO:"
CONFIRM_TAG = "jarvis_owner_confirm"

NOBODY_TO_ASK = ("this needs the user's own yes, and nobody is in this "
                 "conversation to give it. Tell them to ask for it directly.")
ONE_AT_A_TIME = ("another action is already waiting for the user's yes. Only one "
                 "can wait at a time: ask for this one after they've answered.")


@dataclass(frozen=True)
class Speaker:
    """Who is talking, as far as Home Assistant knows for certain: a signed-in
    user, a voice device, or neither."""
    conversation: str
    user_id: str = ""
    device_id: str = ""

    @classmethod
    def of(cls, conversation: str, user_input: Any) -> "Speaker":
        ctx = getattr(user_input, "context", None)
        return cls(str(conversation or ""),
                   str(getattr(ctx, "user_id", None) or ""),
                   str(getattr(user_input, "device_id", None) or ""))

    @property
    def present(self) -> bool:
        return bool(self.user_id or self.device_id)


@dataclass
class Turn:
    speaker: Speaker
    subject: str = ""      # the resolved person, "" when unidentified


@dataclass
class Proposal:
    question: str
    label: str             # for the log: no full phone numbers
    run: Callable[[], Awaitable[tuple]]    # → (succeeded, what to tell the user)
    turn: Turn
    asked_at: Optional[float] = None
    token: str = ""        # rides on the mobile push's Yes/No actions (#857)
    pushed: bool = False   # one actionable push per proposal, no re-send on retry


_TURN: "contextvars.ContextVar[Optional[Turn]]" = contextvars.ContextVar(
    "jarvis_owner_confirm_turn", default=None)
_PENDING: dict[Speaker, Proposal] = {}
# token → speaker, so a push tap finds the one proposal it belongs to.
_BY_TOKEN: dict[str, Speaker] = {}


def _drop(speaker: Speaker) -> Optional[Proposal]:
    """Forget whatever this speaker was asked, token index included."""
    held = _PENDING.pop(speaker, None)
    if held is not None and held.token:
        _BY_TOKEN.pop(held.token, None)
    return held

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


def subject_of(requester: Any) -> str:
    return str(getattr(requester, "effective_subject", "") or "")


def begin_turn(speaker: Speaker, requester: Any = None) -> Optional[Turn]:
    """Allow tools in the current task to propose, when someone is there to ask.
    Clears whatever this speaker was asked before."""
    _drop(speaker)
    turn = Turn(speaker, subject_of(requester)) if speaker.present else None
    _TURN.set(turn)
    return turn


def propose(question: str, label: str,
            run: Callable[[], Awaitable[tuple]]) -> str:
    """Hold ``run`` until the user agrees. Returns "" when held, else the reason it
    can't be, worded for the model."""
    turn = _TURN.get()
    if turn is None:
        return NOBODY_TO_ASK
    held = _PENDING.get(turn.speaker)
    if held is not None and held.turn is turn and held.question != question:
        return ONE_AT_A_TIME
    _drop(turn.speaker)          # clear a same-question re-propose, token and all
    token = secrets.token_urlsafe(18)
    _PENDING[turn.speaker] = Proposal(question, label, run, turn, token=token)
    _BY_TOKEN[token] = turn.speaker
    return ""


def ask(turn: Optional[Turn], reply: str) -> str:
    """The reply to give, ending with this turn's question if there is one. Checking
    the model's own wording isn't enough: it can name the right things and ask
    something else, and the yes would then approve what the user never heard."""
    held = _PENDING.get(turn.speaker) if turn is not None else None
    if held is None or held.turn is not turn:
        if held is not None and held.asked_at is not None:
            # Two messages overlapped and this reply comes after the other's
            # question, so a yes now would be answering this one.
            _drop(turn.speaker)
        return reply
    text = str(reply or "").rstrip()
    if not text.endswith(held.question):
        text = f"{text} {held.question}".strip()
    held.asked_at = time.monotonic()
    return text


def discard(speaker: Speaker) -> None:
    _drop(speaker)


def discard_user(user_id: str) -> None:
    """Drop everything a user was asked, when they've moved on somewhere else."""
    for speaker in [s for s in list(_PENDING) if user_id and s.user_id == user_id]:
        _drop(speaker)


def take_reply(speaker: Speaker, text: str, requester: Any = None) -> Optional[Proposal]:
    """The speaker's next message. Returns the proposal to run on a plain yes, else
    None. Either way it is used up."""
    held = _drop(speaker)
    if held is None or held.asked_at is None:
        return None
    if time.monotonic() - held.asked_at > TTL_S:
        return None
    if subject_of(requester) != held.turn.subject:
        return None          # someone else, or no longer sure who
    return held if is_yes(text) else None


# ── actionable mobile push: Yes/No buttons (issue #857) ───────────────────────


def pending(speaker: Speaker) -> Optional[Proposal]:
    """The currently-asked, unexpired proposal for a speaker, else None. Used by
    the conversation layer to decide whether to send an actionable push."""
    held = _PENDING.get(speaker)
    if held is None or held.asked_at is None:
        return None
    if time.monotonic() - held.asked_at > TTL_S:
        _drop(speaker)
        return None
    return held


def action_name(verdict: str, token: str) -> str:
    """The notification action string for a Yes/No button."""
    prefix = ACTION_YES_PREFIX if verdict == "yes" else ACTION_NO_PREFIX
    return prefix + str(token or "")


def parse_action(action: Any) -> tuple[str, str]:
    """Return ``(verdict, token)`` for one of our confirm actions, else ``("", "")``."""
    action = str(action or "")
    if action.startswith(ACTION_YES_PREFIX):
        return "yes", action[len(ACTION_YES_PREFIX):]
    if action.startswith(ACTION_NO_PREFIX):
        return "no", action[len(ACTION_NO_PREFIX):]
    return "", ""


def take_action(verdict: str, token: str, *,
                user_id: str = "") -> tuple[str, Optional[Proposal]]:
    """Resolve a mobile notification tap. Returns ``(outcome, proposal)``:

    * ``("run", proposal)`` — a valid Yes; the caller runs ``proposal.run()``.
    * ``("declined", None)`` — a valid No; the proposal is dropped.
    * ``("invalid", None)`` — unknown/stale token, expired, or the wrong person.

    Safety mirrors the spoken-yes path: the token must match a live, asked,
    unexpired proposal (single-use); the tap must come from an authenticated HA
    user; and when the turn had a signed-in user it must be that same user. A
    rejected identity does NOT consume the proposal, so the real owner can still
    answer. Pure and HA-free — the event plumbing lives in ``__init__``.
    """
    token = str(token or "")
    speaker = _BY_TOKEN.get(token)
    if speaker is None:
        return "invalid", None
    held = _PENDING.get(speaker)
    if held is None or held.token != token:
        _BY_TOKEN.pop(token, None)          # stale index entry
        return "invalid", None
    if held.asked_at is None or (time.monotonic() - held.asked_at > TTL_S):
        _drop(speaker)
        return "invalid", None
    # Identity: an unauthenticated tap never counts; a signed-in turn is pinned to
    # that same user. A voice-device-only turn has no user to pin to, and the push
    # reached only the owner's own notify target, so any authenticated tap stands.
    if not user_id or (speaker.user_id and user_id != speaker.user_id):
        return "invalid", None
    _drop(speaker)                          # single-use, whichever button
    return ("run", held) if verdict == "yes" else ("declined", None)
