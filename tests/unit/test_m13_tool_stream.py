"""M13 — streaming the agentic tool loop (tool_driver.py).

run_tool_loop can stream the answer: given an ``on_text_delta`` callback and a
streaming-capable client, it emits each visible-text chunk as it generates (so a
caller can feed HA's chat log and start TTS on the first sentence). Tool calls
are driven to completion first and never spoken — only the final answer text
streams. A non-streaming client, or no callback, uses the whole-answer path.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def td(load):
    return load("tool_driver")


def _text(s):
    return {"type": "text", "delta": s}


def _final(text="", tool_calls=None):
    return {"type": "final",
            "result": {"text": text, "tool_calls": tool_calls or [],
                       "finish_reason": "stop"}}


class _StreamClient:
    """A client whose chat_stream yields a scripted event list per model turn."""

    def __init__(self, steps):
        self._steps = list(steps)
        self.stream_calls = 0

    def supports_streaming(self):
        return True

    def chat_stream(self, **kw):
        self.stream_calls += 1
        for ev in self._steps.pop(0):
            yield ev

    def chat(self, **kw):  # pragma: no cover — streaming path is under test
        step = self._steps.pop(0)
        return [e for e in step if e["type"] == "final"][-1]["result"]


class _BlockingClient:
    def __init__(self, result):
        self._result = result
        self.chat_calls = 0

    def supports_streaming(self):
        return False

    def chat(self, **kw):
        self.chat_calls += 1
        return self._result


async def test_conversational_turn_streams_the_answer_live(td):
    hass = FakeHass()
    deltas = []
    client = _StreamClient([[_text("Good "), _text("evening, "), _text("Sam."),
                             _final(tool_calls=[])]])
    out = await td.run_tool_loop(
        hass, client, system="S", user="hi", tools=[{"type": "function",
        "function": {"name": "noop"}}], handlers={}, native=True,
        on_text_delta=deltas.append)
    assert deltas == ["Good ", "evening, ", "Sam."]      # streamed as generated
    assert out["text"] == "Good evening, Sam."
    assert out["used"] == "native"


async def test_tool_call_runs_first_and_is_never_spoken(td):
    hass = FakeHass()
    spoken = []
    calls = []

    def _get(args):
        calls.append(args)
        return "result: 21C"

    client = _StreamClient([
        # step 1: a tool call, no visible text
        [_final(tool_calls=[{"id": "c1", "name": "get_temp", "args": {"room": "lr"}}])],
        # step 2: the terminal answer streams
        [_text("It's "), _text("21 degrees."), _final(tool_calls=[])],
    ])
    out = await td.run_tool_loop(
        hass, client, system="S", user="temp?",
        tools=[{"type": "function", "function": {"name": "get_temp"}}],
        handlers={"get_temp": _get}, native=True, on_text_delta=spoken.append)
    assert calls == [{"room": "lr"}]                 # the tool actually ran
    assert spoken == ["It's ", "21 degrees."]        # only the answer was spoken
    assert out["text"] == "It's 21 degrees."


async def test_async_on_text_delta_is_awaited(td):
    hass = FakeHass()
    got = []

    async def _sink(chunk):
        got.append(chunk)

    client = _StreamClient([[_text("one"), _text("two"), _final(tool_calls=[])]])
    out = await td.run_tool_loop(
        hass, client, system="S", user="hi", tools=[], handlers={},
        native=True, on_text_delta=_sink)
    assert got == ["one", "two"]
    assert out["text"] == "onetwo"


async def test_non_streaming_client_uses_whole_answer_path(td):
    hass = FakeHass()
    deltas = []
    client = _BlockingClient({"text": "whole answer", "tool_calls": []})
    out = await td.run_tool_loop(
        hass, client, system="S", user="hi", tools=[], handlers={},
        native=True, on_text_delta=deltas.append)
    assert deltas == []                     # nothing streamed
    assert client.chat_calls == 1           # blocking path taken
    assert out["text"] == "whole answer"


async def test_no_callback_still_streams_nothing_and_returns_answer(td):
    # Without on_text_delta the loop uses the blocking path even on a streaming
    # client, so existing callers are unaffected.
    hass = FakeHass()
    client = _StreamClient([[_text("ignored"), _final(text="blocking", tool_calls=[])]])
    out = await td.run_tool_loop(
        hass, client, system="S", user="hi", tools=[], handlers={}, native=True)
    assert client.stream_calls == 0         # never streamed
    assert out["text"] == "blocking"
