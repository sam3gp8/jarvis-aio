"""M13 — streaming the native agent loop (agent.run_agent).

When the caller passes on_text_delta and the client can stream, run_agent's
native loop streams the turn: the terminal answer's text chunks are emitted live
(so TTS can start early) while a tool call is driven to completion first and
never spoken. A streaming client with no callback, or a stream that yields
nothing, falls back to the whole-answer chat() path with all its error recovery.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def agent(load):
    load("actuation")
    load("tool_driver")   # same instance agent.py imports for _collect_stream
    return load("agent")


def _text(s):
    return {"type": "text", "delta": s}


def _final(text="", tool_calls=None):
    return {"type": "final",
            "result": {"text": text, "tool_calls": tool_calls or [],
                       "raw": None, "finish_reason": "stop"}}


class _StreamingNative:
    """A tool-capable, streaming model. Each entry in ``stream_turns`` is the
    scripted event list for one model turn; ``blocking`` backs chat() for the
    empty-stream fallback."""
    name = "groq"
    model = "stream-model"

    def __init__(self, stream_turns, blocking=None):
        self._turns = list(stream_turns)
        self._blocking = blocking or {"text": "", "tool_calls": [], "raw": None}
        self.chat_calls = 0
        self.stream_calls = 0

    def supports_tools(self):
        return True

    def supports_vision(self):
        return False

    def supports_streaming(self):
        return True

    def chat_stream(self, messages=None, tools=None, max_tokens=512,
                    temperature=0.7, run_state=None, **kw):
        self.stream_calls += 1
        for ev in (self._turns.pop(0) if self._turns else [_final()]):
            yield ev

    def chat(self, messages=None, tools=None, max_tokens=512, temperature=0.7, **kw):
        self.chat_calls += 1
        return dict(self._blocking)


def _device_responds(h):
    async def _acall(domain, service, data=None, blocking=True, **kw):
        h.service_calls.append((domain, service, dict(data or {})))
        reached = {"turn_on": "on", "turn_off": "off"}.get(service)
        if reached is not None and (data or {}).get("entity_id"):
            h.states.set((data or {})["entity_id"], reached)
    h.services.async_call = _acall


def _no_verify_sleep(agent, monkeypatch):
    async def _nosleep(_secs):
        return None
    monkeypatch.setattr(agent, "_VERIFY_SLEEP", _nosleep)


def _patch_provider(agent, monkeypatch, model):
    async def _fake(*a, **k):
        return model
    monkeypatch.setattr(agent, "_create_provider_with_fallback", _fake)


async def _run(agent, h, text, on_text_delta=None):
    return await agent.run_agent(
        h, messages=[{"role": "user", "content": text}], persona="",
        provider_name="groq", api_key="k", model="stream-model",
        hass_api=None, config={}, on_text_delta=on_text_delta)


@pytest.mark.asyncio
async def test_terminal_answer_streams_live(agent, monkeypatch):
    h = FakeHass()
    model = _StreamingNative([[_text("Good "), _text("evening, "), _text("sir."),
                               _final(tool_calls=[])]])
    _patch_provider(agent, monkeypatch, model)
    spoken = []

    reply = await _run(agent, h, "hello", on_text_delta=spoken.append)

    assert spoken == ["Good ", "evening, ", "sir."]   # streamed as generated
    assert "Good evening, sir." in reply
    assert model.stream_calls == 1 and model.chat_calls == 0


@pytest.mark.asyncio
async def test_tool_call_runs_first_then_answer_streams(agent, monkeypatch):
    _no_verify_sleep(agent, monkeypatch)
    h = FakeHass()
    h.states.set("light.led", "off", friendly_name="LED")
    _device_responds(h)
    model = _StreamingNative([
        # turn 1: a tool call, no spoken text
        [_final(tool_calls=[{"id": "c1", "name": "control_device",
                             "args": {"action": "turn_on",
                                      "entity_id": "light.led"}}])],
        # turn 2: the answer streams
        [_text("The LED "), _text("is on, sir."), _final(tool_calls=[])],
    ])
    _patch_provider(agent, monkeypatch, model)
    spoken = []

    reply = await _run(agent, h, "turn on the LED", on_text_delta=spoken.append)
    await h.drain()

    assert ("light", "turn_on") in [(d, s) for d, s, _ in h.service_calls]
    assert h.states.get("light.led").state == "on"
    assert spoken == ["The LED ", "is on, sir."]      # only the answer was spoken
    assert "on" in reply.lower()
    assert model.chat_calls == 0                      # streamed throughout


@pytest.mark.asyncio
async def test_no_callback_uses_whole_answer(agent, monkeypatch):
    h = FakeHass()
    model = _StreamingNative([], blocking={"text": "whole answer, sir.",
                                           "tool_calls": [], "raw": None})
    _patch_provider(agent, monkeypatch, model)

    reply = await _run(agent, h, "hello", on_text_delta=None)

    assert model.stream_calls == 0 and model.chat_calls == 1
    assert "whole answer" in reply


@pytest.mark.asyncio
async def test_empty_stream_falls_back_to_blocking(agent, monkeypatch):
    # A stream that yields nothing usable must not swallow the turn: the loop
    # falls through to chat() (so all its error recovery still runs), and since
    # nothing was spoken there is no double-speak.
    h = FakeHass()
    model = _StreamingNative(
        [[_final(tool_calls=[])]],       # streams no text and no tool call
        blocking={"text": "recovered answer, sir.", "tool_calls": [], "raw": None})
    _patch_provider(agent, monkeypatch, model)
    spoken = []

    reply = await _run(agent, h, "hello", on_text_delta=spoken.append)

    assert spoken == []                  # nothing streamed
    assert model.chat_calls == 1         # fell back to the robust path
    assert "recovered answer" in reply
