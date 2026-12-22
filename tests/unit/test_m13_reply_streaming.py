"""M13 — the HA chat-log streaming bridge (reply_streaming.py).

The bridge feeds JARVIS's streamed answer tokens into HA's chat log so TTS can
start before the whole answer exists. These tests use a fake chat log (HA is not
importable in the unit sandbox) that records deltas as they arrive, proving they
reach HA mid-generation and that the path fails closed.
"""
import asyncio

import pytest


@pytest.fixture
def rs(load):
    return load("reply_streaming")


class _FakeChatLog:
    """Stands in for HA's ChatLog: consumes the delta async-generator and records
    each delta the moment it arrives, onto a shared timeline."""

    def __init__(self, timeline, fail=False):
        self._timeline = timeline
        self._fail = fail

    async def async_add_delta_content_stream(self, agent_id, stream):
        if self._fail:
            raise RuntimeError("this HA has no delta streaming")
        async for d in stream:
            if "content" in d:
                self._timeline.append(("recv", d["content"]))


def test_capability_probes(rs):
    assert rs.streaming_reply_enabled({"streaming_reply": True})
    assert not rs.streaming_reply_enabled({"streaming_reply": False})
    assert not rs.streaming_reply_enabled({})
    assert not rs.streaming_reply_enabled(None)

    good = _FakeChatLog([])
    assert rs.chat_log_can_stream(good)
    assert not rs.chat_log_can_stream(None)
    assert not rs.chat_log_can_stream(object())        # no delta method

    assert rs.wants_streaming({"streaming_reply": True}, good)
    assert not rs.wants_streaming({"streaming_reply": True}, object())
    assert not rs.wants_streaming({"streaming_reply": False}, good)


async def test_first_audio_arrives_before_full_answer(rs):
    timeline = []
    chat_log = _FakeChatLog(timeline)
    bridge = rs.ReplyStreamBridge()

    async def _agent():
        # Emit tokens with loop turns between, as a real streamed turn would.
        for ch in ["Good ", "evening, ", "sir."]:
            bridge.on_delta(ch)
            timeline.append(("emit", ch))
            await asyncio.sleep(0)
        timeline.append(("answer_complete",))
        return "Good evening, sir."

    result = await rs.run_streamed(lambda: _agent(), bridge, chat_log, "agent.jarvis")

    assert result == "Good evening, sir."
    assert bridge.spoke is True
    # HA received the first token before the whole answer was assembled.
    assert ("recv", "Good ") in timeline
    assert timeline.index(("recv", "Good ")) < timeline.index(("answer_complete",))
    # every token reached HA, in order
    assert [e[1] for e in timeline if e[0] == "recv"] == ["Good ", "evening, ", "sir."]


async def test_feed_error_fails_closed(rs):
    # HA rejects the stream: the agent still finishes, result returns, and the
    # bridge reports nothing spoke so the caller falls back to whole-answer.
    bridge = rs.ReplyStreamBridge()
    chat_log = _FakeChatLog([], fail=True)

    async def _agent():
        bridge.on_delta("partial")
        return "whole answer"

    result = await rs.run_streamed(lambda: _agent(), bridge, chat_log, "agent.jarvis")
    assert result == "whole answer"
    assert bridge.spoke is False


async def test_non_streaming_turn_produces_empty_stream(rs):
    # A provider that never streams: on_delta is never called, the generator
    # emits nothing, spoke stays False, and the agent result still returns.
    timeline = []
    bridge = rs.ReplyStreamBridge()
    chat_log = _FakeChatLog(timeline)

    async def _agent():
        return "whole answer, sir."

    result = await rs.run_streamed(lambda: _agent(), bridge, chat_log, "agent.jarvis")
    assert result == "whole answer, sir."
    assert bridge.spoke is False
    assert timeline == []            # HA got no content deltas
