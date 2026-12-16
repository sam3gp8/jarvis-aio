"""Ollama overload resilience (speed-up work).

Ollama answers HTTP 503 "server busy, maximum pending requests exceeded" when
its request queue overruns. JARVIS fans out many local calls (per-camera vision
+ classifier / reasoning / review / embeddings), and on the conversation path a
503 counts as a failure — two in a row trip the connectivity breaker OPEN and
drop JARVIS into local-only mode. Two Ollama-only defences keep that from
happening: a process-wide concurrency gate that stops the fan-out overrunning
the queue, and a short bounded backoff that rides out a transient 503 instead of
surfacing it as a hard failure. Cloud backends are untouched.
"""
import threading
import time

import pytest


@pytest.fixture
def llm(load):
    return load("llm_provider")


# ── _is_ollama_busy_error ────────────────────────────────────────────────────

class _Status503(Exception):
    def __init__(self, msg="nope"):
        super().__init__(msg)
        self.status_code = 503


def test_busy_error_matches_503_status(llm):
    assert llm._is_ollama_busy_error(_Status503())


def test_busy_error_matches_ollama_text(llm):
    msg = ("Error code: 503 - {'error': {'message': 'server busy, please try "
           "again.  maximum pending requests exceeded', 'type': 'api_error'}}")
    assert llm._is_ollama_busy_error(Exception(msg))


@pytest.mark.parametrize("msg", [
    "invalid api key",
    "connection refused",
    "model 'gemma4:99b' not found",
    "401 unauthorized",
])
def test_busy_error_rejects_hard_failures(llm, msg):
    # A hard failure must NOT be treated as transient — it should surface (and,
    # on the conversation path, be allowed to trip the breaker) rather than spin.
    assert not llm._is_ollama_busy_error(Exception(msg))


# ── _run_with_ollama_resilience (gate + backoff) ─────────────────────────────

@pytest.fixture(autouse=True)
def _no_real_sleep(llm, monkeypatch):
    """Keep the backoff instant and record the delays it would have slept."""
    slept = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: slept.append(s))
    return slept


@pytest.fixture(autouse=True)
def _unlimited_gate(llm, monkeypatch):
    """Default most tests to an un-throttled gate; concurrency tests override."""
    monkeypatch.setattr(llm, "_configured_ollama_concurrency", lambda: 0)


def test_success_passes_through_without_retry(llm):
    calls = {"n": 0}

    def call():
        calls["n"] += 1
        return {"text": "ok"}

    assert llm._run_with_ollama_resilience(call) == {"text": "ok"}
    assert calls["n"] == 1


def test_transient_503_is_retried_then_succeeds(llm, _no_real_sleep):
    calls = {"n": 0}

    def call():
        calls["n"] += 1
        if calls["n"] <= 2:
            raise _Status503()
        return {"text": "recovered"}

    assert llm._run_with_ollama_resilience(call) == {"text": "recovered"}
    assert calls["n"] == 3                      # two 503s, third try wins
    assert len(_no_real_sleep) == 2             # backed off before each retry
    assert _no_real_sleep == sorted(_no_real_sleep)  # non-decreasing backoff


def test_persistent_503_exhausts_retries_and_raises(llm):
    calls = {"n": 0}

    def call():
        calls["n"] += 1
        raise _Status503("still busy")

    with pytest.raises(_Status503):
        llm._run_with_ollama_resilience(call)
    # initial attempt + OLLAMA_BUSY_MAX_RETRIES retries
    assert calls["n"] == llm.OLLAMA_BUSY_MAX_RETRIES + 1


def test_hard_error_propagates_immediately(llm):
    calls = {"n": 0}

    def call():
        calls["n"] += 1
        raise ValueError("model not found")

    with pytest.raises(ValueError):
        llm._run_with_ollama_resilience(call)
    assert calls["n"] == 1                      # no retry on a non-503


# ── _OllamaConcurrencyGate ───────────────────────────────────────────────────

def test_gate_default_is_generous_and_neutral(llm):
    # A generous default never throttles ordinary use — it only clips a runaway
    # fan-out. (Guards against an accidental low default that would serialise and
    # slow the voice path.)
    assert llm.OLLAMA_MAX_CONCURRENCY_DEFAULT >= 4


def test_gate_unlimited_never_blocks(llm, monkeypatch):
    monkeypatch.setattr(llm, "_configured_ollama_concurrency", lambda: 0)
    gate = llm._OllamaConcurrencyGate()
    with gate.slot():
        assert gate._in_flight == 0             # no accounting when unlimited


def test_gate_accounting_returns_to_zero(llm, monkeypatch):
    monkeypatch.setattr(llm, "_configured_ollama_concurrency", lambda: 4)
    gate = llm._OllamaConcurrencyGate()
    with gate.slot():
        assert gate._in_flight == 1
    assert gate._in_flight == 0


def test_gate_caps_concurrency(llm, monkeypatch):
    limit = 2
    monkeypatch.setattr(llm, "_configured_ollama_concurrency", lambda: limit)
    gate = llm._OllamaConcurrencyGate()

    lock = threading.Lock()
    state = {"cur": 0, "max": 0}
    start = threading.Barrier(6)

    def worker():
        start.wait()
        with gate.slot():
            with lock:
                state["cur"] += 1
                state["max"] = max(state["max"], state["cur"])
            time.sleep(0.05)
            with lock:
                state["cur"] -= 1

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert state["max"] <= limit
    assert gate._in_flight == 0


# ── wiring: OllamaProvider.chat uses the resilience path ─────────────────────

def test_ollama_provider_chat_retries_503(llm, monkeypatch):
    """The provider's chat() must route the base round-trip through the gate +
    backoff — a 503 on the first try is ridden out, not surfaced."""
    calls = {"n": 0}

    def fake_base_chat(self, messages, tools=None, max_tokens=512, temperature=0.7,
                       model_override=None, thinking=None, run_state=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _Status503()
        return {"text": "ok", "tool_calls": [], "raw": None,
                "finish_reason": "stop", "reasoning": ""}

    monkeypatch.setattr(llm.OpenAIProvider, "chat", fake_base_chat)
    p = object.__new__(llm.OllamaProvider)        # bypass __init__ (no HTTP client)
    p.model = "gemma4:26b-a4b"

    out = p.chat([{"role": "user", "content": "hi"}])
    assert out["text"] == "ok"
    assert calls["n"] == 2                          # retried past the transient 503
