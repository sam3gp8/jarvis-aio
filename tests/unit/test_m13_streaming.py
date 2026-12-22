"""M13 — Conversational reflex: provider token streaming (llm_provider.py).

The streaming primitive lets TTS speak the first sentence while the rest of the
answer still generates. Every provider exposes ``chat_stream`` yielding event
dicts — ``{"type":"text","delta":str}`` chunks then one
``{"type":"final","result":{...}}`` carrying the same dict ``chat`` returns.
A backend without native streaming falls back to a single whole-answer delta, so
the caller never special-cases it. Tool calls are accumulated across deltas and
surfaced ONLY in the final event (never spoken), so a split tool call executes
once, after it is whole and authorised.
"""
import types

import pytest


@pytest.fixture
def llm(load):
    return load("llm_provider")


@pytest.fixture(autouse=True)
def _fresh_ttfa(llm):
    llm.reset_first_audio_stats()
    yield
    llm.reset_first_audio_stats()


# ── fake streaming SDK objects ───────────────────────────────────────────────
def _tool_delta(index=0, id=None, name=None, arguments=None):
    fn = None
    if name is not None or arguments is not None:
        fn = types.SimpleNamespace(name=name, arguments=arguments)
    return types.SimpleNamespace(index=index, id=id, function=fn)


def _chunk(content=None, tool_calls=None, finish_reason=None, usage=None):
    delta = types.SimpleNamespace(content=content, tool_calls=tool_calls)
    choice = types.SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return types.SimpleNamespace(choices=[choice], usage=usage)


class _StreamCompletions:
    def __init__(self, chunks, raise_times=0, exc=None):
        self._chunks = chunks
        self._raise_times = raise_times
        self._exc = exc
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._raise_times > 0:
            self._raise_times -= 1
            raise self._exc
        return iter(self._chunks)


class _StreamClient:
    def __init__(self, chunks, raise_times=0, exc=None):
        self.chat = types.SimpleNamespace(
            completions=_StreamCompletions(chunks, raise_times, exc))


def _openai(llm, client, **attrs):
    p = object.__new__(llm.OpenAIProvider)
    p.api_key, p.model, p.base_url = "k", "gpt-x", None
    p.name, p.tier = "openai", "conversation"
    p._client = client
    for k, v in attrs.items():
        setattr(p, k, v)
    return p


def _ollama(llm, client, **attrs):
    p = object.__new__(llm.OllamaProvider)
    p.api_key, p.model, p.base_url = "ollama", "qwen", None
    p.name, p.tier = "ollama", "conversation"
    p._client = client
    for k, v in attrs.items():
        setattr(p, k, v)
    return p


def _text(events):
    return "".join(e["delta"] for e in events if e.get("type") == "text")


def _final(events):
    finals = [e for e in events if e.get("type") == "final"]
    assert len(finals) == 1, f"expected exactly one final event, got {len(finals)}"
    return finals[0]["result"]


# ── capability flags ─────────────────────────────────────────────────────────
def test_openai_and_ollama_stream_cloud_and_local(llm):
    assert llm.OpenAIProvider.supports_streaming(object.__new__(llm.OpenAIProvider))
    assert llm.OllamaProvider.supports_streaming(object.__new__(llm.OllamaProvider))


def test_backends_without_streaming_report_false(llm):
    for cls in (llm.GroqProvider, llm.GeminiProvider, llm.AnthropicProvider):
        assert cls.supports_streaming(object.__new__(cls)) is False


# ── whole-answer fallback (the base contract) ────────────────────────────────
def test_base_chat_stream_emits_whole_answer_as_one_delta(llm):
    class _Whole(llm.LLMProvider):
        def chat(self, messages, tools=None, max_tokens=512, temperature=0.7,
                 model_override=None, thinking=None, run_state=None):
            return {"text": "hello world", "tool_calls": []}

    p = _Whole("k", "m")
    assert p.supports_streaming() is False
    events = list(p.chat_stream([{"role": "user", "content": "hi"}]))
    assert [e["type"] for e in events] == ["text", "final"]
    assert _text(events) == "hello world"
    assert _final(events)["text"] == "hello world"


# ── OpenAI-compatible real streaming ─────────────────────────────────────────
def test_openai_streams_text_deltas_in_order(llm):
    client = _StreamClient([_chunk("Hel"), _chunk("lo, "), _chunk("Sam"),
                            _chunk(finish_reason="stop")])
    p = _openai(llm, client)
    events = list(p.chat_stream([{"role": "user", "content": "hi"}]))
    assert [e["delta"] for e in events if e["type"] == "text"] == ["Hel", "lo, ", "Sam"]
    result = _final(events)
    assert result["text"] == "Hello, Sam"
    assert result["tool_calls"] == []
    assert result["finish_reason"] == "stop"
    # the request actually asked the server to stream
    assert client.chat.completions.calls[0].get("stream") is True


def test_openai_records_time_to_first_audio(llm):
    client = _StreamClient([_chunk("Hi"), _chunk(finish_reason="stop")])
    p = _openai(llm, client)
    list(p.chat_stream([{"role": "user", "content": "hi"}]))
    stats = llm.first_audio_stats()
    assert len(stats) == 1
    assert stats[0]["provider"] == "openai" and stats[0]["tier"] == "conversation"
    assert stats[0]["count"] == 1 and stats[0]["streamed"] == 1
    assert stats[0]["avg_ms"] is not None


def test_tool_call_split_across_deltas_executes_once_and_is_not_spoken(llm):
    chunks = [
        _chunk(tool_calls=[_tool_delta(0, id="call_1", name="control_device",
                                       arguments='{"entity')]),
        _chunk(tool_calls=[_tool_delta(0, arguments='_id":"light.lr"}')]),
        _chunk(finish_reason="tool_calls"),
    ]
    p = _openai(llm, _StreamClient(chunks))
    events = list(p.chat_stream([{"role": "user", "content": "lights"}], tools=[{"x": 1}]))
    # nothing spoken for a tool call
    assert _text(events) == ""
    result = _final(events)
    assert len(result["tool_calls"]) == 1          # assembled once, not per-delta
    tc = result["tool_calls"][0]
    assert tc["id"] == "call_1" and tc["name"] == "control_device"
    assert tc["args"] == {"entity_id": "light.lr"}  # args reassembled whole


def test_partial_text_survives_a_mid_stream_break(llm):
    class _Boom:
        def __iter__(self):
            yield _chunk("Half ")
            yield _chunk("a sen")
            raise RuntimeError("connection dropped")

    client = _StreamClient([])
    client.chat.completions.create = lambda **kw: iter(_Boom())
    p = _openai(llm, client)
    events = list(p.chat_stream([{"role": "user", "content": "hi"}]))
    assert _text(events) == "Half a sen"
    assert _final(events)["text"] == "Half a sen"


def test_falls_back_to_whole_answer_when_stream_cannot_start(llm):
    client = _StreamClient([])
    p = _openai(llm, client)
    # streaming open fails outright; chat() still returns a whole answer
    p._open_stream = lambda kwargs: (_ for _ in ()).throw(RuntimeError("no stream"))
    p.chat = lambda messages, **kw: {"text": "whole answer", "tool_calls": []}
    events = list(p.chat_stream([{"role": "user", "content": "hi"}]))
    assert _text(events) == "whole answer"
    assert _final(events)["text"] == "whole answer"


# ── Ollama: gate slot + 503 backoff on open ──────────────────────────────────
def test_ollama_stream_uses_the_concurrency_gate(llm):
    p = _ollama(llm, _StreamClient([_chunk("hi"), _chunk(finish_reason="stop")]))
    ctx = p._stream_context()
    # the gate's slot() context manager, not a no-op nullcontext
    assert ctx is not None and hasattr(ctx, "__enter__") and hasattr(ctx, "__exit__")
    import contextlib
    assert not isinstance(ctx, contextlib.nullcontext)


def test_ollama_backs_off_a_503_on_stream_open(llm, monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)  # no real backoff wait

    class _Busy(Exception):
        status_code = 503

    client = _StreamClient([_chunk("ok"), _chunk(finish_reason="stop")],
                           raise_times=1, exc=_Busy("server busy"))
    p = _ollama(llm, client)
    events = list(p.chat_stream([{"role": "user", "content": "hi"}]))
    assert _text(events) == "ok"
    assert len(client.chat.completions.calls) == 2   # 503 once, then success


def test_ollama_releases_the_gate_on_early_close(llm):
    # A barge-in closes the generator before it is exhausted; the gate slot must
    # be released (no deadlock for the next turn).
    p = _ollama(llm, _StreamClient([_chunk("one"), _chunk("two"),
                                    _chunk(finish_reason="stop")]))
    gen = p.chat_stream([{"role": "user", "content": "hi"}])
    assert next(gen)["delta"] == "one"
    gen.close()                      # must not raise, must release the slot
    # a second full turn still completes (slot was freed)
    p2 = _ollama(llm, _StreamClient([_chunk("again"), _chunk(finish_reason="stop")]))
    assert _text(list(p2.chat_stream([{"role": "user", "content": "hi"}]))) == "again"
