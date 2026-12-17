"""#725: the agent loop's end-to-end turn deadline.

A per-request HTTP timeout bounds one provider call; these tests pin that the
agent loop ALSO bounds the whole turn — no new iteration/retry starts past the
configured deadline — while an unbounded budget leaves the loop untouched, and
every finished turn records attributable phase timings.

Time is driven by monkeypatching ``turn_budget.monotonic`` (which the budget
reads), advanced by the scripted model on each call, so nothing sleeps.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def mods(load):
    tb = load("turn_budget")
    tb.reset_recent()
    load("actuation")
    agent = load("agent")
    return agent, tb


class _ScriptedClock:
    """A tool-capable model that advances a fake monotonic clock by ``step`` on
    every call and returns a scripted sequence of turns."""
    name = "gemini"
    model = "gemini-2.5-flash"

    def __init__(self, turns, clock, step):
        self._turns = list(turns)
        self._clock = clock
        self._step = step
        self.calls = 0

    def supports_tools(self):
        return True

    def supports_vision(self):
        return False

    def chat(self, messages=None, tools=None, max_tokens=512, temperature=0.7,
             run_state=None, **kw):
        self.calls += 1
        self._clock["t"] += self._step
        t = self._turns.pop(0) if self._turns else {"text": "", "tool_calls": []}
        return {"text": t.get("text", ""),
                "tool_calls": t.get("tool_calls", []), "raw": None}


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


def _ctl(entity_id, call_id):
    return {"id": call_id, "name": "control_device",
            "args": {"action": "turn_on", "entity_id": entity_id}}


def _install_clock(tb, monkeypatch, start=1000.0):
    clock = {"t": start}
    monkeypatch.setattr(tb, "monotonic", lambda: clock["t"])
    return clock


@pytest.mark.asyncio
async def test_deadline_stops_loop_before_next_iteration(mods, monkeypatch):
    """A 10s voice deadline + a model that spends 6s/call and always wants another
    tool call: iteration 1 runs (t→1006), iteration 2 runs (t→1012), iteration 3
    is blocked because the budget is spent — JARVIS returns the honest deadline
    line, not a false 'done', and the turn is recorded as deadline-hit."""
    agent, tb = mods
    clock = _install_clock(tb, monkeypatch)
    _no_verify_sleep(agent, monkeypatch)
    h = FakeHass()
    h.states.set("light.led", "off", friendly_name="LED")
    _device_responds(h)
    model = _ScriptedClock(
        [{"text": "", "tool_calls": [_ctl("light.led", "c1")]}] * 5,
        clock, step=6.0,
    )
    _patch_provider(agent, monkeypatch, model)

    reply = await agent.run_agent(
        h, messages=[{"role": "user", "content": "do a lot of things"}],
        persona="", provider_name="gemini", api_key="k", model="gemini-2.5-flash",
        hass_api=None, config={"llm_turn_deadline_s": 10}, interactive=True,
    )
    await h.drain()

    assert model.calls == 2                       # 3rd iteration never started
    assert "taking longer" in reply.lower()
    rec = tb.recent()[0]
    assert rec["deadline_hit"] is True
    assert rec["mode"] == "voice"
    assert rec["iterations"] == 3                 # stopped AT the 3rd


@pytest.mark.asyncio
async def test_unbounded_budget_runs_to_max_iterations(mods, monkeypatch):
    """deadline 0 = unbounded: a model that always calls a tool runs the full cap
    (MAX_TOOL_ITERATIONS) and ends on the summary call — the deadline changes
    nothing. The turn is recorded, not deadline-hit."""
    agent, tb = mods
    clock = _install_clock(tb, monkeypatch)
    _no_verify_sleep(agent, monkeypatch)
    h = FakeHass()
    h.states.set("light.led", "off", friendly_name="LED")
    _device_responds(h)
    # cap+1 so even the summary call has a scripted turn
    turns = [{"text": "", "tool_calls": [_ctl("light.led", "c1")]}] * agent.MAX_TOOL_ITERATIONS
    turns.append({"text": "All done, sir.", "tool_calls": []})
    model = _ScriptedClock(turns, clock, step=6.0)
    _patch_provider(agent, monkeypatch, model)

    reply = await agent.run_agent(
        h, messages=[{"role": "user", "content": "keep going"}],
        persona="", provider_name="gemini", api_key="k", model="gemini-2.5-flash",
        hass_api=None, config={"llm_turn_deadline_s": 0}, interactive=True,
    )
    await h.drain()

    # all cap iterations ran + the max-iteration summary call
    assert model.calls == agent.MAX_TOOL_ITERATIONS + 1
    assert reply == "All done, sir."
    rec = tb.recent()[0]
    assert rec["deadline_hit"] is False


@pytest.mark.asyncio
async def test_normal_turn_records_phase_timings(mods, monkeypatch):
    """A one-shot answer (no tool call) records a turn with provider timing and no
    deadline hit — the latency is attributable even on a fast, healthy turn."""
    agent, tb = mods
    clock = _install_clock(tb, monkeypatch)
    _no_verify_sleep(agent, monkeypatch)
    h = FakeHass()
    _device_responds(h)
    model = _ScriptedClock(
        [{"text": "Paris, sir.", "tool_calls": []}], clock, step=2.0,
    )
    _patch_provider(agent, monkeypatch, model)

    reply = await agent.run_agent(
        h, messages=[{"role": "user", "content": "capital of France?"}],
        persona="", provider_name="gemini", api_key="k", model="gemini-2.5-flash",
        hass_api=None, config={"llm_turn_deadline_s": 45}, interactive=True,
    )
    await h.drain()

    assert reply == "Paris, sir."
    assert model.calls == 1
    rec = tb.recent()[0]
    assert rec["deadline_hit"] is False
    assert rec["iterations"] == 1
    assert rec["total_s"] == pytest.approx(2.0)   # one 2s model call
