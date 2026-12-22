"""
JARVIS — continued conversation / turn-taking (v6.88.0).

Natural turn-taking: after JARVIS asks something, keep the satellite listening
for the reply without a new wake word. This module decides when a response
invites a follow-up (should_continue) and reads the enable flag; conversation.py
sets continue_conversation on the result accordingly, and the assist pipeline
honors it by reopening the mic.

Conservative, and ON by default (kill-switchable via
continued_conversation_enabled). It only continues on a clear question or an
explicit offer to act — it will not hold the mic open after a plain statement,
so a plain "Done." ends the turn exactly as before. This default-on behaviour
is what lets a person answer JARVIS's "…would you like me to?" without saying
the wake word again.

The external-speaker reopen timing IS implemented here (schedule_reopen): for a
mic-only satellite whose reply plays on a separate speaker, JARVIS watches that
speaker and reopens the satellite mic only once it goes idle — so the mic doesn't
capture JARVIS's own reply.

Multi-satellite continuity is implemented too (opt-in): if the starting room has
gone completely empty by reopen time and the person has moved to another room
that has a satellite, the follow-up mic reopens on that room's satellite so the
conversation follows them. It stays on the original satellite in any ambiguous
case. Barge-in and always-on no-wake response remain firmware/hardware concerns
on the satellite itself and are out of scope here.
"""
from __future__ import annotations

import re
import time as _time

_INVITE = re.compile(
    r"(?i)\b(let me know|which (?:one )?would you|shall i|would you like|"
    r"do you want me to|should i|want me to)\b"
)


def _clog(message: str) -> None:
    """Best-effort structured log to the panel's live log (category CONT), so a
    reopen that silently didn't happen is diagnosable from diagnostics. Never
    raises."""
    try:
        from .websocket import jarvis_log
        jarvis_log("CONT", message)
    except Exception:
        pass


def enabled() -> bool:
    """Whether continued conversation is turned on (ON by default). Set
    continued_conversation_enabled to False to turn it off."""
    try:
        from . import jarvis_config
        return bool(jarvis_config.get("continued_conversation_enabled", True))
    except Exception:
        # If config can't be read, default to the on behaviour too — it's
        # conservative (only continues on a question/offer) and matches the
        # resolved default the panel shows.
        return True


def should_continue(text: str) -> bool:
    """True when the response invites a reply, so the satellite should keep
    listening without a new wake word. Conservative: a trailing question, or a
    clear offer to act. A plain statement returns False."""
    t = (text or "").strip()
    if not t:
        return False
    if t.endswith("?"):
        return True
    return bool(_INVITE.search(t))


def follow_up_mode() -> bool:
    """Whether to keep listening for a follow-up after ANY reply, not only after
    JARVIS asks a question or offers to act (``continued_conversation_follow_up``,
    default OFF).

    Opt-in and OFF by default on purpose: holding the mic open after every reply
    is the natural back-and-forth some owners want, but for a satellite that sits
    near a TV it re-triggers on ambient dialogue — exactly the failure the
    relevance gate guards against. An owner who wants true conversation mode turns
    this on; everyone else keeps the conservative question/offer trigger."""
    try:
        from . import jarvis_config
        return bool(jarvis_config.get("continued_conversation_follow_up", False))
    except Exception:
        return False


def should_reopen(text: str) -> bool:
    """Whether the mic should reopen for a follow-up after this reply: the
    conservative question/offer trigger, OR the opt-in always-follow-up mode.
    An empty reply never reopens — JARVIS said nothing, so there's nothing to
    follow up on and the mic would only capture ambient speech."""
    if not (text or "").strip():
        return False
    return should_continue(text) or follow_up_mode()


# ── Follow-up grace window ───────────────────────────────────────────────────
# When JARVIS deliberately reopens the mic for a follow-up, the very next turn on
# that satellite is an EXPECTED answer to JARVIS — not ambient speech. The
# relevance gate otherwise tightens to STRICT during quiet hours or nearby media
# and would drop a short, signal-less reply ("yes", "the warm one", "a bit
# lower") precisely when the owner is answering. A single-shot, short-lived grace
# per device lets that one follow-up through the strict tightening (it still runs
# the ordinary non-strict gate, which only drops empty/bare-filler input).
_FOLLOWUP_GRACE: dict[str, float] = {}   # device_id -> expiry (monotonic secs)
_FOLLOWUP_GRACE_MAX = 64
_FOLLOWUP_TTL = 12.0


def note_followup_expected(device_id: str | None, ttl: float = _FOLLOWUP_TTL) -> None:
    """Record that the next turn from ``device_id`` is an expected follow-up."""
    if not device_id:
        return
    now = _time.monotonic()
    _FOLLOWUP_GRACE[device_id] = now + max(1.0, ttl)
    if len(_FOLLOWUP_GRACE) > _FOLLOWUP_GRACE_MAX:
        for k in [k for k, v in _FOLLOWUP_GRACE.items() if v < now]:
            _FOLLOWUP_GRACE.pop(k, None)


def consume_followup(device_id: str | None) -> bool:
    """True if a follow-up was expected on ``device_id`` and is still within the
    window. Single-shot: the grace is consumed on read so only the immediate
    follow-up turn is exempted, never a later ambient utterance."""
    if not device_id:
        return False
    exp = _FOLLOWUP_GRACE.pop(device_id, None)
    return exp is not None and _time.monotonic() <= exp


# ── Interruption context (M13 barge-in) ──────────────────────────────────────
# When a new utterance cuts off JARVIS mid-announcement, the next turn must see
# what it was saying, so a correction ("no, the OTHER lamp") resolves against the
# interrupted answer rather than starting cold. The interrupted text + its
# context are stashed per device and consumed by the turn that interrupted.
_INTERRUPTED: dict[str, dict] = {}       # device_id -> {text, context, at}
_INTERRUPTED_MAX = 64
_INTERRUPTION_TTL = 30.0


def note_interruption(device_id: str | None, text: str,
                      context: str = "", ttl: float = _INTERRUPTION_TTL) -> None:
    """Record that JARVIS was cut off mid-``text`` on ``device_id``."""
    if not device_id or not text:
        return
    now = _time.monotonic()
    _INTERRUPTED[device_id] = {"text": text, "context": context or "",
                               "expires": now + max(1.0, ttl)}
    if len(_INTERRUPTED) > _INTERRUPTED_MAX:
        for k in [k for k, v in _INTERRUPTED.items() if v["expires"] < now]:
            _INTERRUPTED.pop(k, None)


def consume_interruption(device_id: str | None) -> dict | None:
    """The interrupted announcement on ``device_id`` if still fresh, else None.
    Single-shot: cleared on read so only the immediately following turn sees it."""
    if not device_id:
        return None
    rec = _INTERRUPTED.pop(device_id, None)
    if rec is None or _time.monotonic() > rec["expires"]:
        return None
    return rec


# ── Speaker-aware follow-up reopen ──────────────────────────────────────────
# For a mic-only satellite whose reply plays on a SEPARATE speaker, Home
# Assistant's continue_conversation reopens the mic based on the satellite's own
# (instant) playback — before the speaker has finished — so the mic captures
# JARVIS's own reply. Instead JARVIS watches the reply speaker and reopens the
# satellite mic only once it goes idle. General: any satellite + any speaker.
_PLAYING_STATES = {"playing", "buffering"}
_DONE_STATES = {"idle", "paused", "standby", "off", "unavailable", "unknown"}


def speaker_reopen_enabled() -> bool:
    """Whether JARVIS drives the follow-up reopen itself, timed to the separate
    speaker finishing (default on). Set False to fall back to Home Assistant's
    built-in continue_conversation reopen."""
    try:
        from . import jarvis_config
        return bool(jarvis_config.get("continued_conversation_speaker_reopen", True))
    except Exception:
        return True


def satellite_for_device(hass, device_id: str):
    """The assist_satellite entity_id belonging to `device_id`, or None."""
    if not device_id:
        return None
    try:
        from homeassistant.helpers import entity_registry as er
        reg = er.async_get(hass)
        for ent in reg.entities.values():
            if ent.device_id == device_id and ent.domain == "assist_satellite":
                return ent.entity_id
    except Exception:
        return None
    return None


def _device_for_satellite(hass, satellite_entity_id: str) -> str | None:
    """The device_id that owns ``satellite_entity_id`` (so a handed-off follow-up
    is graced on the room it actually reopens on), or None."""
    if not satellite_entity_id:
        return None
    try:
        from homeassistant.helpers import entity_registry as er
        reg = er.async_get(hass)
        ent = reg.async_get(satellite_entity_id)
        return ent.device_id if ent else None
    except Exception:
        return None


def _speech_seconds(text: str) -> float:
    """Rough spoken-duration estimate (~12 chars/sec), used as a floor and as the
    fallback when the speaker never reports a 'playing' state (e.g. a Cast group)."""
    return min(20.0, max(1.5, len(text or "") / 12.0 + 0.8))


def _multi_satellite_enabled() -> bool:
    """Whether the follow-up may hand off to a satellite in another room once the
    starting room has emptied (default off — opt-in, conservative)."""
    try:
        from . import jarvis_config
        return bool(jarvis_config.get("continued_conversation_multi_satellite", False))
    except Exception:
        return False


def _pick_reopen_target(hass, original_satellite: str) -> str:
    """Which satellite to reopen for the follow-up.

    Default (and whenever handoff is off): the original satellite. With
    multi-satellite handoff on: if the starting room is COMPLETELY EMPTY and the
    person has moved to another room that has a satellite, reopen that room's
    satellite so the conversation follows them. Deliberately conservative — it
    hands off only on a clearly-empty start room *and* a clearly-occupied room
    that owns a satellite; anything ambiguous stays on the original satellite, so
    a brief presence dropout never throws the follow-up into the wrong room.
    """
    if not _multi_satellite_enabled():
        return original_satellite
    try:
        from . import audio_routing
        start_area = audio_routing.entity_area(hass, original_satellite)
        # No resolvable area, or the start room still reads occupied → stay put.
        if not start_area or audio_routing.is_area_occupied(hass, start_area):
            return original_satellite
        # Start room empty: hand the follow-up to a satellite in an occupied room.
        for area in audio_routing.currently_occupied_areas(hass):
            if area == start_area:
                continue
            sats = audio_routing.satellites_in_area(hass, area)
            if sats:
                return sats[0]
    except Exception:
        pass
    return original_satellite


async def _reopen_after_speaker(hass, satellite_entity_id: str,
                                speaker_entity_id: str, reply_text: str) -> None:
    """Wait for the reply to finish on `speaker_entity_id`, then reopen the
    satellite mic to listen for the follow-up (no wake word, no announcement)."""
    import asyncio
    import time as _t

    est = _speech_seconds(reply_text)
    started = False
    # Phase 1: give the speaker up to ~4s to actually start the announcement.
    for _ in range(16):
        await asyncio.sleep(0.25)
        st = hass.states.get(speaker_entity_id)
        if st is not None and st.state in _PLAYING_STATES:
            started = True
            break
    if started:
        # Phase 2: wait for it to go idle again, capped so we never hang.
        deadline = _t.monotonic() + est + 8.0
        while _t.monotonic() < deadline:
            await asyncio.sleep(0.25)
            st = hass.states.get(speaker_entity_id)
            if st is None or st.state in _DONE_STATES:
                break
        await asyncio.sleep(0.5)   # small settle so the reply tail isn't captured
    else:
        # Speaker never reported playing — fall back to the spoken-length estimate
        # so the mic still reopens at a sane time.
        await asyncio.sleep(est)

    # Presence has settled by now (we waited for the reply to finish), so decide
    # whether to follow the person to another room's satellite.
    target = _pick_reopen_target(hass, satellite_entity_id)
    # Grace the device the mic actually reopens on so the owner's immediate
    # answer isn't dropped by the strict gate (quiet hours / nearby media).
    note_followup_expected(_device_for_satellite(hass, target))
    try:
        # Open the mic WITHOUT a preannounce chime and without a start message —
        # the same "just reopen the mic" shape voice_confirm uses to reliably
        # re-arm a satellite. The earlier call passed an empty start_message and
        # left preannounce at its default (True), so some satellites played a
        # preannounce tone — or treated the empty message oddly — instead of a
        # clean silent reopen for the follow-up.
        await hass.services.async_call(
            "assist_satellite",
            "start_conversation",
            {"entity_id": target, "preannounce": False},
            blocking=False,
        )
        _clog(f"mic reopened on {target} (speaker idle={'yes' if started else 'est'})")
    except Exception as exc:
        # If the reopen fails, the turn simply ends — the user can wake normally.
        _clog(f"reopen FAILED on {target}: {exc}")


def schedule_reopen(hass, satellite_entity_id: str,
                    speaker_entity_id: str, reply_text: str) -> bool:
    """Schedule a speaker-aware follow-up mic reopen (non-blocking). Returns True
    if scheduled."""
    if not satellite_entity_id or not speaker_entity_id:
        _clog(f"reopen NOT scheduled: sat={satellite_entity_id!r} "
              f"speaker={speaker_entity_id!r}")
        return False
    _clog(f"reopen scheduled: watch {speaker_entity_id} → reopen "
          f"{satellite_entity_id}")
    hass.async_create_task(
        _reopen_after_speaker(hass, satellite_entity_id, speaker_entity_id, reply_text)
    )
    return True
