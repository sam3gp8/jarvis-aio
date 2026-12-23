"""M13 — barge-in: a new utterance stops JARVIS mid-announcement.

tts_helper keeps a registry of what's playing on which speakers; stop_announcement
cuts a casual reply but protects a grave/safety announcement unless an explicit
stop command forces it. continued_conversation carries the cut-off text into the
next turn so a correction resolves in context.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def tts(load):
    mod = load("tts_helper")
    mod._ACTIVE_ANNOUNCEMENTS.clear()
    return mod


@pytest.fixture
def cc(load):
    mod = load("continued_conversation")
    mod._INTERRUPTED.clear()
    return mod


def test_register_active_clear(tts):
    rec = tts.register_announcement(["media_player.kitchen"], "reply",
                                    "Dinner is in ten minutes, sir.")
    assert tts.active_announcement(["media_player.kitchen"]) is rec
    assert tts.active_announcement(["media_player.den"]) is None
    tts.clear_announcement(["media_player.kitchen"])
    assert tts.active_announcement(["media_player.kitchen"]) is None


def test_active_expires_after_estimated_end(tts):
    rec = tts.register_announcement(["media_player.kitchen"], "reply", "hi")
    assert tts.active_announcement(["media_player.kitchen"]) is rec
    rec["end"] = rec["start"] - 1        # pretend playback finished
    assert tts.active_announcement(["media_player.kitchen"]) is None


async def test_stop_cuts_a_casual_reply(tts):
    h = FakeHass()
    tts.register_announcement(["media_player.kitchen"], "reply",
                              "The weather tomorrow is cloudy with...")
    rec = await tts.stop_announcement(h, ["media_player.kitchen"])
    assert rec is not None and rec["context"] == "reply"
    assert ("media_player", "media_stop") in [(d, s) for d, s, _ in h.service_calls]
    assert tts.active_announcement(["media_player.kitchen"]) is None   # cleared


async def test_grave_announcement_survives_casual_speech(tts):
    h = FakeHass()
    tts.register_announcement(["media_player.hall"], "hazard",
                              "Smoke detected in the kitchen. Evacuate now.")
    rec = await tts.stop_announcement(h, ["media_player.hall"], force=False)
    assert rec is None                                   # not stopped
    assert h.service_calls == []                         # no media_stop
    assert tts.active_announcement(["media_player.hall"]) is not None  # still playing


async def test_grave_announcement_yields_to_explicit_stop(tts):
    h = FakeHass()
    tts.register_announcement(["media_player.hall"], "hazard",
                              "Smoke detected in the kitchen. Evacuate now.")
    rec = await tts.stop_announcement(h, ["media_player.hall"], force=True)
    assert rec is not None and rec["grave"] is True
    assert ("media_player", "media_stop") in [(d, s) for d, s, _ in h.service_calls]


async def test_stop_when_nothing_playing_is_noop(tts):
    h = FakeHass()
    assert await tts.stop_announcement(h, ["media_player.kitchen"]) is None
    assert h.service_calls == []


def test_interruption_context_is_single_shot(cc):
    cc.note_interruption("dev-1", "I was setting the living room lamp to 40%",
                         "reply")
    rec = cc.consume_interruption("dev-1")
    assert rec and "living room lamp" in rec["text"]
    assert cc.consume_interruption("dev-1") is None       # consumed once


def test_interruption_context_expires(cc):
    cc.note_interruption("dev-1", "something", "reply", ttl=10.0)
    cc._INTERRUPTED["dev-1"]["expires"] = cc._time.monotonic() - 1
    assert cc.consume_interruption("dev-1") is None


def test_interruption_ignores_empty(cc):
    cc.note_interruption("dev-1", "", "reply")
    assert cc.consume_interruption("dev-1") is None
    cc.note_interruption(None, "text", "reply")
    assert cc.consume_interruption(None) is None
