"""M4 Acceptance Tests — Unified cognitive context and cycle (v9.275.0)."""
from __future__ import annotations

import asyncio
import threading
import time
import pytest


@pytest.fixture
def kcycle(load):
    return load("kernel.cycle")


@pytest.fixture
def kcorr(load):
    return load("kernel.correlation")


@pytest.fixture
def kwm(load):
    return load("kernel.working_memory")


@pytest.fixture
def cc(load):
    return load("cognitive_core")


def test_cognitive_context_schema_and_roundtrip(kcycle):
    ctx = kcycle.CognitiveContext(
        cycle_id="cyc-101",
        started_ts=1234.5,
        world_state={"people_count": 2},
        beliefs={"home_occupied": True},
        uncertainty={"presence_confidence": 0.9},
        situation={"occupancy": "occupied"},
        attention={"high_urgency": False},
        working_memory={"total": 3},
        identity={"requester": "alice"},
        intent={"goal": "proactive_dispatch"},
        plan=[{"type": "offer", "message": "Close garage"}],
        authority={"subsystem": "proactive_dispatch"},
        autonomy={"planned_count": 1},
        execution={"planned": 1},
        verification={"parity_ok": True},
        outcome={"status": "ok"},
    )
    assert ctx.schema_version == kcycle.CONTEXT_SCHEMA_VERSION
    raw = ctx.to_dict()
    rebuilt = kcycle.CognitiveContext.from_dict(raw)
    assert rebuilt.cycle_id == "cyc-101"
    assert rebuilt.schema_version == kcycle.CONTEXT_SCHEMA_VERSION
    assert rebuilt.world_state == {"people_count": 2}
    assert rebuilt.beliefs == {"home_occupied": True}
    assert rebuilt.identity == {"requester": "alice"}
    assert rebuilt.plan == [{"type": "offer", "message": "Close garage"}]
    assert rebuilt.outcome == {"status": "ok"}


def test_single_correlation_id_spans_perception_to_outcome(kcycle, kcorr):
    observed_cids = []

    def _p(ctx):
        observed_cids.append(("perceive", kcorr.current(), ctx.cycle_id))
        ctx.world_state["temp"] = 70

    def _i(ctx):
        observed_cids.append(("interpret", kcorr.current(), ctx.cycle_id))
        ctx.beliefs["comfortable"] = True

    def _d(ctx):
        observed_cids.append(("decide", kcorr.current(), ctx.cycle_id))
        ctx.plan.append({"action": "noop", "cycle_id": ctx.cycle_id})

    def _a(ctx):
        observed_cids.append(("act", kcorr.current(), ctx.cycle_id))
        ctx.execution["count"] = len(ctx.plan)

    def _r(ctx):
        observed_cids.append(("reflect", kcorr.current(), ctx.cycle_id))
        ctx.outcome["status"] = "ok"

    res = kcycle.standard_cycle({
        kcycle.PERCEIVE: _p,
        kcycle.INTERPRET: _i,
        kcycle.DECIDE: _d,
        kcycle.ACT: _a,
        kcycle.REFLECT: _r,
    }).run_context(kcycle.CognitiveContext(cycle_id="corr-m4-001"))

    assert res.trace.ok is True
    assert len(observed_cids) == 5
    for _phase, active_cid, ctx_cid in observed_cids:
        assert active_cid == "corr-m4-001"
        assert ctx_cid == "corr-m4-001"
    assert res.context.outcome["status"] == "ok"


def test_non_critical_fault_rolls_back_without_corrupting_context(kcycle):
    def _perceive(ctx):
        ctx.situation["occupancy"] = "occupied"
        ctx.identity["requester"] = "owner"

    def _flaky_interpret(ctx):
        # Partially mutates unrelated context then raises.
        ctx.situation["occupancy"] = "CORRUPTED"
        ctx.beliefs["partial"] = True
        raise ValueError("sensor parse glitch")

    def _decide(ctx):
        # Must see clean pre-fault situation and identity.
        assert ctx.situation["occupancy"] == "occupied"
        assert ctx.identity["requester"] == "owner"
        assert "partial" not in ctx.beliefs
        ctx.plan.append({"action": "keep_going"})

    cycle = kcycle.CognitiveCycle([
        kcycle.CycleStep(kcycle.PERCEIVE, _perceive),
        kcycle.CycleStep(kcycle.INTERPRET, _flaky_interpret, critical=False),
        kcycle.CycleStep(kcycle.DECIDE, _decide),
    ], on_error=kcycle.ON_ERROR_CONTINUE)

    res = cycle.run_context(kcycle.CognitiveContext(cycle_id="fault-iso-1"))
    assert res.trace.ok is False
    assert len(res.context.faults) == 1
    assert res.context.faults[0]["step"] == kcycle.INTERPRET
    assert res.context.situation["occupancy"] == "occupied"
    assert res.context.plan == [{"action": "keep_going"}]


def test_critical_step_fault_halts_cycle(kcycle):
    ran_decide = []

    def _bad_perceive(ctx):
        raise RuntimeError("world model offline")

    def _decide(ctx):
        ran_decide.append(True)

    cycle = kcycle.CognitiveCycle([
        kcycle.CycleStep(kcycle.PERCEIVE, _bad_perceive, critical=True),
        kcycle.CycleStep(kcycle.DECIDE, _decide),
    ], on_error=kcycle.ON_ERROR_CONTINUE)

    res = cycle.run_context(kcycle.CognitiveContext(cycle_id="crit-1"))
    assert res.trace.ok is False
    assert ran_decide == []
    assert res.context.faults[0]["critical"] is True


def test_cancellation_and_step_budget_bound_cycle(kcycle):
    cancel = threading.Event()
    visited = []

    def _s1(ctx):
        visited.append("s1")
        cancel.set()

    def _s2(ctx):
        visited.append("s2")

    cycle = kcycle.CognitiveCycle([
        kcycle.CycleStep("s1", _s1),
        kcycle.CycleStep("s2", _s2),
    ])
    res = cycle.run_context(
        kcycle.CognitiveContext(cycle_id="cancel-1"),
        cancel_event=cancel,
    )
    assert visited == ["s1"]
    assert res.context.cancelled is True

    # Step budget stops after max_steps.
    visited_b = []
    steps = [
        kcycle.CycleStep(f"p{i}", lambda ctx, idx=i: visited_b.append(idx))
        for i in range(5)
    ]
    res_b = kcycle.CognitiveCycle(steps).run_context(
        kcycle.CognitiveContext(cycle_id="budget-1"),
        budget=kcycle.CycleBudget(max_steps=2),
    )
    assert visited_b == [0, 1]
    assert any(f.get("error") == "step_budget_exceeded" for f in res_b.context.faults)


def test_async_cycle_execution(kcycle):
    async def _p(ctx):
        await asyncio.sleep(0)
        ctx.world_state["async"] = True

    def _d(ctx):
        ctx.plan.append({"async_ok": ctx.world_state.get("async")})

    res = asyncio.run(
        kcycle.CognitiveCycle([
            kcycle.CycleStep(kcycle.PERCEIVE, _p),
            kcycle.CycleStep(kcycle.DECIDE, _d),
        ]).run_context_async(kcycle.CognitiveContext(cycle_id="async-1"))
    )
    assert res.trace.ok is True
    assert res.context.plan == [{"async_ok": True}]


def test_working_memory_deterministic_eviction_and_pins(kwm):
    mem = kwm.WorkingMemory(capacity=3)
    t0 = 1000.0
    mem.remember(kwm.KIND_CONSTRAINT, "safety_pin", content="lockdown", salience=0.2, pinned=True, now=t0)
    mem.remember(kwm.KIND_OBSERVATION, "obs_a", content="a", salience=0.9, now=t0)
    mem.remember(kwm.KIND_OBSERVATION, "obs_b", content="b", salience=0.4, now=t0 + 1)
    # Adding a 4th item must evict lowest-scoring non-pinned item (obs_b), keeping pinned item.
    mem.remember(kwm.KIND_ACTION, "act_c", content="c", salience=0.8, now=t0 + 2)
    snap = mem.snapshot(now=t0 + 2)
    subjects = {it.subject for it in snap.salient}
    assert snap.total == 3
    assert "safety_pin" in subjects
    assert "obs_b" not in subjects
    assert "act_c" in subjects


def test_authoritative_tick_cycle_parity_working_memory_and_journal(cc, kwm, fake_hass, tmp_path):
    fake_hass.config.config_dir = str(tmp_path)
    kwm.shared().clear()
    actions = [
        {"type": "proactive", "urgency": "normal", "message": "Garage left open"},
        {"type": "energy", "urgency": "low", "message": "High draw detected"},
    ]
    res = cc.run_authoritative_tick_cycle(
        fake_hass,
        {"mode": "normal"},
        actions=actions,
        people=2,
        anyone_home=True,
        sleeping=False,
        cycle_id="tick-m4-42",
    )
    assert res.trace.ok is True
    assert res.context.cycle_id == "tick-m4-42"
    assert res.context.verification["parity_ok"] is True
    assert len(res.context.plan) == 2
    assert all(p["cycle_id"] == "tick-m4-42" for p in res.context.plan)
    assert res.context.situation["occupancy"] == "occupied"
    assert res.context.beliefs["home_occupied"] is True

    # Working memory entries carry the same cycle correlation ID.
    snap = kwm.shared().snapshot(now=time.time())
    cycle_items = [it for it in snap.salient if it.correlation_id == "tick-m4-42"]
    assert len(cycle_items) >= 1

    # Journal records and reconstructs the cycle from disk.
    cc._cycle_journal(fake_hass).record(res)
    rebuilt = cc.reconstruct_cycle("tick-m4-42", hass=fake_hass)
    assert rebuilt is not None
    assert rebuilt["cycle_id"] == "tick-m4-42"
    assert rebuilt["parsed_context"].plan == res.context.plan
    assert rebuilt["parsed_context"].situation["occupancy"] == "occupied"


def test_step_and_total_time_budgets_enforced(kcycle):
    # Deterministic fake clock for sync max_step_ms and max_total_ms.
    # Calls to now(): started, step0 guard, step0 t0, step0 end, step1 guard.
    ticks = iter([0.0, 0.0, 0.0, 0.050, 0.050])
    cycle = kcycle.CognitiveCycle(
        [
            kcycle.CycleStep("slow", lambda ctx: ctx.world_state.update({"ran": True})),
            kcycle.CycleStep("next", lambda ctx: ctx.plan.append({"ok": True})),
        ],
        now=lambda: next(ticks),
    )
    res = cycle.run_context(
        kcycle.CognitiveContext(cycle_id="time-1"),
        budget=kcycle.CycleBudget(max_total_ms=20.0, max_step_ms=10.0),
    )
    assert any(f.get("error") == "step_time_budget_exceeded" for f in res.context.faults)
    assert any(f.get("error") == "time_budget_exceeded" for f in res.context.faults)

    # Async step timeout via max_step_ms.
    async def _hang(ctx):
        await asyncio.sleep(0.2)

    res_async = asyncio.run(
        kcycle.CognitiveCycle([
            kcycle.CycleStep("hang", _hang),
        ]).run_context_async(
            kcycle.CognitiveContext(cycle_id="async-to-1"),
            budget=kcycle.CycleBudget(max_step_ms=20.0),
        )
    )
    assert res_async.trace.ok is False
    assert any(f.get("error") == "step_time_budget_exceeded" for f in res_async.context.faults)


def test_multiple_consumers_see_consistent_canonical_context(kcycle):
    seen = {}

    def _perceive(ctx):
        ctx.identity["requester"] = "alice"
        ctx.situation["occupancy"] = "occupied"
        ctx.situation["sleeping"] = True

    def _interpret(ctx):
        ctx.beliefs["quiet_mode"] = ctx.situation["sleeping"]

    def _decide_consumer(ctx):
        seen["decide"] = (
            ctx.identity["requester"],
            ctx.situation["occupancy"],
            ctx.beliefs["quiet_mode"],
        )
        ctx.plan.append({"type": "notify", "quiet": ctx.beliefs["quiet_mode"]})

    def _act_consumer(ctx):
        seen["act"] = (
            ctx.identity["requester"],
            ctx.situation["occupancy"],
            ctx.beliefs["quiet_mode"],
            list(ctx.plan),
        )

    res = kcycle.standard_cycle({
        kcycle.PERCEIVE: _perceive,
        kcycle.INTERPRET: _interpret,
        kcycle.DECIDE: _decide_consumer,
        kcycle.ACT: _act_consumer,
    }).run_context(kcycle.CognitiveContext(cycle_id="cons-1"))

    assert res.trace.ok is True
    assert seen["decide"] == ("alice", "occupied", True)
    assert seen["act"] == ("alice", "occupied", True, [{"type": "notify", "quiet": True}])


def test_async_cycle_journal_offload_and_path_isolation(kcycle, tmp_path):
    j1_path = str(tmp_path / "j1.json")
    j2_path = str(tmp_path / "j2.json")
    j1 = kcycle.CycleJournal(capacity=10, path=j1_path)
    j2 = kcycle.CycleJournal(capacity=10, path=j2_path)

    res = asyncio.run(
        kcycle.CognitiveCycle([
            kcycle.CycleStep(kcycle.PERCEIVE, lambda ctx: ctx.world_state.update({"ok": 1})),
        ]).run_context_async(kcycle.CognitiveContext(cycle_id="iso-j1"), journal=j1)
    )
    assert res.trace.ok is True
    assert j1.reconstruct("iso-j1") is not None
    assert j2.reconstruct("iso-j1") is None

