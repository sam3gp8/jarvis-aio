"""#725: the end-to-end turn latency budget (pure module).

Covers deadline resolution (voice vs. long-form, clamps, unbounded opt-out),
the budget's time math + attempt gating, the run_state hand-off to/from the
provider layer, provider-timing accumulation, and the diagnostics ring. Time is
driven by monkeypatching ``turn_budget.monotonic`` so nothing sleeps.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def tb(load):
    mod = load("turn_budget")
    mod.reset_recent()
    return mod


# ── resolve_deadline_s ────────────────────────────────────────────────────────
def test_resolve_defaults_voice_vs_longform(tb):
    assert tb.resolve_deadline_s({}, True) == tb.DEFAULT_VOICE_DEADLINE_S
    assert tb.resolve_deadline_s({}, False) == tb.DEFAULT_LONGFORM_DEADLINE_S
    assert tb.resolve_deadline_s(None, True) == tb.DEFAULT_VOICE_DEADLINE_S


def test_resolve_reads_the_right_key(tb):
    cfg = {"llm_turn_deadline_s": 20, "llm_turn_deadline_longform_s": 240}
    assert tb.resolve_deadline_s(cfg, True) == 20.0
    assert tb.resolve_deadline_s(cfg, False) == 240.0


def test_resolve_zero_or_negative_is_unbounded(tb):
    assert tb.resolve_deadline_s({"llm_turn_deadline_s": 0}, True) == 0.0
    assert tb.resolve_deadline_s({"llm_turn_deadline_s": -5}, True) == 0.0


def test_resolve_clamps_floor_and_ceiling(tb):
    assert tb.resolve_deadline_s({"llm_turn_deadline_s": 1}, True) == tb.MIN_DEADLINE_S
    assert tb.resolve_deadline_s(
        {"llm_turn_deadline_s": 99999}, True) == tb.MAX_DEADLINE_S


def test_resolve_junk_and_blank_fall_back_to_default(tb):
    assert tb.resolve_deadline_s({"llm_turn_deadline_s": "nope"}, True) == \
        tb.DEFAULT_VOICE_DEADLINE_S
    assert tb.resolve_deadline_s({"llm_turn_deadline_s": ""}, True) == \
        tb.DEFAULT_VOICE_DEADLINE_S
    assert tb.resolve_deadline_s({"llm_turn_deadline_s": None}, True) == \
        tb.DEFAULT_VOICE_DEADLINE_S
    # a numeric string is honoured
    assert tb.resolve_deadline_s({"llm_turn_deadline_s": "30"}, True) == 30.0


# ── TurnBudget time math ───────────────────────────────────────────────────────
def _clock(tb, monkeypatch):
    """Install a controllable monotonic clock; return a setter."""
    state = {"t": 1000.0}
    monkeypatch.setattr(tb, "monotonic", lambda: state["t"])
    return state


def test_budget_elapsed_remaining_expired(tb, monkeypatch):
    clk = _clock(tb, monkeypatch)
    b = tb.TurnBudget(30.0)                      # starts at t=1000
    assert b.remaining_s() == 30.0 and not b.expired()
    clk["t"] = 1025.0
    assert b.elapsed_s() == 25.0 and b.remaining_s() == 5.0 and not b.expired()
    clk["t"] = 1031.0
    assert b.remaining_s() == -1.0 and b.expired()


def test_unbounded_budget_never_expires(tb, monkeypatch):
    clk = _clock(tb, monkeypatch)
    b = tb.TurnBudget(0)
    assert b.deadline_monotonic is None
    clk["t"] = 1_000_000.0
    assert not b.expired()
    assert b.remaining_s() == float("inf")
    assert b.can_start_attempt()


def test_can_start_attempt_first_is_never_blocked(tb, monkeypatch):
    _clock(tb, monkeypatch)
    b = tb.TurnBudget(30.0)
    # At t=start, remaining == total > 0 → the first attempt always runs.
    assert b.can_start_attempt()


def test_can_start_attempt_respects_remaining_and_reserve(tb, monkeypatch):
    clk = _clock(tb, monkeypatch)
    b = tb.TurnBudget(30.0)
    clk["t"] = 1028.0                            # 2s left
    assert b.can_start_attempt()                 # >0 remaining
    assert b.can_start_attempt(reserve_s=1.0)    # 2 > 1
    assert not b.can_start_attempt(reserve_s=5.0)  # 2 !> 5
    clk["t"] = 1030.0                            # 0 left
    assert not b.can_start_attempt()


# ── run_state hand-off ─────────────────────────────────────────────────────────
def test_attach_sets_deadline_and_timings(tb, monkeypatch):
    _clock(tb, monkeypatch)
    b = tb.TurnBudget(30.0)
    rs: dict = {}
    b.attach(rs)
    assert rs[tb.RS_DEADLINE] == 1030.0
    assert rs[tb.RS_TIMINGS] == {}
    b.attach(None)                               # no-op, no raise


def test_attach_unbounded_sets_none_deadline(tb, monkeypatch):
    _clock(tb, monkeypatch)
    b = tb.TurnBudget(0)
    rs: dict = {}
    b.attach(rs)
    assert rs[tb.RS_DEADLINE] is None


def test_deadline_passed(tb, monkeypatch):
    clk = _clock(tb, monkeypatch)
    assert tb.deadline_passed(None) is False
    assert tb.deadline_passed({}) is False
    assert tb.deadline_passed({tb.RS_DEADLINE: None}) is False
    rs = {tb.RS_DEADLINE: 1030.0}
    assert tb.deadline_passed(rs) is False
    clk["t"] = 1030.0
    assert tb.deadline_passed(rs) is True
    clk["t"] = 1031.0
    assert tb.deadline_passed(rs) is True


def test_record_provider_timing_accumulates(tb):
    rs: dict = {}
    tb.record_provider_timing(rs, provider_s=1.5, attempts=1)
    tb.record_provider_timing(rs, provider_s=0.5, incomplete_retry_s=2.0, attempts=1)
    assert rs[tb.RS_TIMINGS] == {
        "provider_s": 2.0, "incomplete_retry_s": 2.0, "attempts": 2,
    }
    tb.record_provider_timing(None)              # no-op, no raise


def test_absorb_pulls_and_resets(tb, monkeypatch):
    _clock(tb, monkeypatch)
    b = tb.TurnBudget(30.0)
    rs: dict = {}
    tb.record_provider_timing(rs, provider_s=1.2, incomplete_retry_s=0.3, attempts=2)
    b.absorb(rs)
    assert b.attempts == 2
    assert b.timings["provider_s"] == pytest.approx(1.2)
    assert b.timings["incomplete_retry_s"] == pytest.approx(0.3)
    # reset so the next iteration isn't double-counted
    assert rs[tb.RS_TIMINGS] == {}
    # a second iteration adds on top
    tb.record_provider_timing(rs, provider_s=0.8, attempts=1)
    b.absorb(rs)
    assert b.attempts == 3
    assert b.timings["provider_s"] == pytest.approx(2.0)


# ── diagnostics ring ───────────────────────────────────────────────────────────
def test_summary_and_record_turn(tb, monkeypatch):
    clk = _clock(tb, monkeypatch)
    b = tb.TurnBudget(30.0)
    b.iterations = 2
    b.add("tool_exec_s", 0.4)
    b.add("provider_s", 1.1)
    b.note_deadline("hit")
    clk["t"] = 1003.0
    s = b.summary()
    assert s["total_s"] == 3.0 and s["deadline_hit"] is True
    assert s["iterations"] == 2 and s["reason"] == "hit"
    assert s["phases"]["tool_exec_s"] == 0.4

    tb.record_turn("gemini/gemini-2.5-flash", True, b)
    recent = tb.recent()
    assert len(recent) == 1
    assert recent[0]["served_by"] == "gemini/gemini-2.5-flash"
    assert recent[0]["mode"] == "voice"
    assert recent[0]["deadline_hit"] is True


def test_recent_is_newest_first_and_bounded(tb):
    for i in range(25):
        b = tb.TurnBudget(0)
        b.iterations = i
        tb.record_turn(f"p/m{i}", False, b)
    recent = tb.recent(limit=5)
    assert len(recent) == 5
    # newest first
    assert [r["iterations"] for r in recent] == [24, 23, 22, 21, 20]
    # ring is capped at 20
    assert len(tb.recent(limit=1000)) == 20
