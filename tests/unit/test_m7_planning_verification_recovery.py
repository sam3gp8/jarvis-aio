"""M7 Acceptance Tests — Advanced planning, verification and recovery (v9.278.0)."""
from __future__ import annotations

import pytest


@pytest.fixture
def kplan(load):
    return load("kernel.plan")


@pytest.fixture
def kjournal(load):
    return load("kernel.journal")


def test_multi_constraint_plan_and_mandatory_blocking(kplan):
    c_safety = kplan.PlanConstraint("no_hazard", "safety", lambda ctx: not ctx.get("hazard_active"), mandatory=True)
    c_time = kplan.PlanConstraint("quiet_hours", "time", lambda ctx: not ctx.get("sleeping"), mandatory=True)
    c_pref = kplan.PlanConstraint("prefer_eco", "resource", lambda ctx: ctx.get("eco", False), mandatory=False)

    # Mandatory violation blocks execution without running any step.
    ran = []
    plan = kplan.Plan(
        goal="Evening prep",
        steps=(kplan.Step("light.turn_on", idempotency_key="l1", postconditions=("light_on",)),),
    )
    res_blocked = kplan.execute_saga(
        plan,
        run_step=lambda s: (ran.append(s.action) or True),
        constraints=(c_safety, c_time, c_pref),
        context={"hazard_active": True, "sleeping": False, "eco": False},
    )
    assert ran == []
    assert res_blocked.forward_report.ok is False
    assert res_blocked.verification_state == kplan.VERIFY_FAILURE
    assert "no_hazard" in res_blocked.detail

    # Satisfied mandatory constraints allow execution even if soft constraint is unmet.
    res_ok = kplan.execute_saga(
        plan,
        run_step=lambda s: (ran.append(s.action) or True),
        check=lambda cond, step: True,
        constraints=(c_safety, c_time, c_pref),
        context={"hazard_active": False, "sleeping": False, "eco": False},
    )
    assert ran == ["light.turn_on"]
    assert res_ok.forward_report.ok is True
    assert res_ok.verification_state == kplan.VERIFY_SUCCESS


def test_alternatives_preconditions_and_selection_explanation(kplan):
    cand1 = kplan.Step("climate.set_temperature", preconditions=("hvac_online",))
    cand2 = kplan.Step("fan.turn_on", preconditions=("fan_online",))

    sel = kplan.select_plan_alternative(
        [cand1, cand2],
        check=lambda cond, step: cond == "fan_online",
    )
    assert sel.selected is cand2
    assert "fan.turn_on" in sel.explanation
    assert "skipped 1 earlier candidate" in sel.explanation
    assert sel.rejected == (("climate.set_temperature", "precondition_unmet"),)


def test_all_six_verification_states_distinguished(kplan):
    p = kplan.Plan(goal="Verify states", steps=(kplan.Step("light.turn_on", id="s1", postconditions=("on",)),))
    ok_rep = kplan.PlanReport(plan_id=p.id, ok=True, outcomes=(kplan.StepOutcome("s1", "light.turn_on", kplan.DONE),))
    fail_rep = kplan.PlanReport(plan_id=p.id, ok=False, outcomes=(kplan.StepOutcome("s1", "light.turn_on", kplan.FAILED),))
    part_rep = kplan.PlanReport(
        plan_id=p.id,
        ok=False,
        outcomes=(
            kplan.StepOutcome("s1", "light.turn_on", kplan.DONE),
            kplan.StepOutcome("s2", "lock.lock", kplan.FAILED),
        ),
    )

    assert kplan.classify_verification(ok_rep, p) == kplan.VERIFY_SUCCESS
    assert kplan.classify_verification(ok_rep, p, unverified_steps=["s1"]) == kplan.VERIFY_SUCCEEDED_UNVERIFIED
    assert kplan.classify_verification(fail_rep, p) == kplan.VERIFY_FAILURE
    assert kplan.classify_verification(part_rep, p) == kplan.VERIFY_PARTIAL
    assert kplan.classify_verification(fail_rep, p, timed_out=True) == kplan.VERIFY_TIMEOUT
    assert kplan.classify_verification(fail_rep, p, unknown_steps=["s1"]) == kplan.VERIFY_UNKNOWN


def test_controlled_saga_authorized_compensation_and_honest_non_reversible(kplan, kjournal, tmp_path):
    ej = kjournal.ExecutionJournal(tmp_path / "saga.db")
    log = []

    s1 = kplan.Step(
        "light.turn_on",
        id="s1",
        idempotency_key="k1",
        postconditions=("light_on",),
        compensation=kplan.Step("light.turn_off", id="c1", postconditions=("light_off",)),
    )
    s2 = kplan.Step(
        "notify.mobile_app",
        id="s2",
        idempotency_key="k2",
        postconditions=("notified",),
        compensation=kplan.Step("notify.undo", id="c2"),  # non-reversible action!
    )
    s3 = kplan.Step(
        "cover.close_cover",
        id="s3",
        idempotency_key="k3",
        postconditions=("garage_closed",),
    )
    plan = kplan.Plan(goal="Night shutdown", steps=(s1, s2, s3), correlation_id="corr-saga-1")

    def _run(step):
        log.append(step.action)
        if step.action == "cover.close_cover":
            return False  # inject failure on step 3
        return True

    res = kplan.execute_saga(
        plan,
        run_step=_run,
        check=lambda cond, step: True,
        authorize=lambda step: True,
        journal=ej,
    )
    assert res.forward_report.ok is False
    assert res.verification_state == kplan.VERIFY_PARTIAL
    # Reversible s1 compensated; non-reversible s2 NOT auto-inverted and reported honestly!
    assert res.compensated_steps == ("light.turn_off",)
    assert "notify.undo" not in log
    assert "s2:notify.mobile_app" in res.uncompensated_non_reversible
    assert res.unauthorized_compensations == ()
    # Compensation recorded in journal revisions.
    revs = ej.revisions(plan.id)
    assert len(revs) == 1
    assert revs[0]["trigger"] == "compensation"


def test_unauthorized_compensation_blocked_and_reported(kplan):
    log = []
    s1 = kplan.Step(
        "lock.lock",
        id="s1",
        postconditions=("locked",),
        compensation=kplan.Step("lock.unlock", id="c1"),
    )
    s2 = kplan.Step("cover.close_cover", id="s2")
    plan = kplan.Plan(goal="Lockup", steps=(s1, s2))

    res = kplan.execute_saga(
        plan,
        run_step=lambda s: (log.append(s.action) or (s.action != "cover.close_cover")),
        check=lambda cond, step: True,
        authorize=lambda step: step.action != "lock.unlock",  # deny unlock compensation
    )
    assert "lock.unlock" not in log
    assert "s1:lock.unlock" in res.unauthorized_compensations


def test_journal_dedup_on_restart_and_traceable_replanning(kplan, kjournal, tmp_path):
    ej = kjournal.ExecutionJournal(tmp_path / "resume.db")
    calls = []
    s1 = kplan.Step("light.turn_on", id="s1", idempotency_key="idem-1", postconditions=("on",))
    s2 = kplan.Step("fan.turn_on", id="s2", idempotency_key="idem-2", postconditions=("on",))
    plan = kplan.Plan(goal="Comfort", steps=(s1, s2), id="plan-resume-1")

    # First run: s1 succeeds, s2 fails (compensation disabled to simulate mid-plan crash/restart).
    res1 = kplan.execute_saga(
        plan,
        run_step=lambda s: (calls.append(s.action) or (s.action != "fan.turn_on")),
        check=lambda cond, step: True,
        journal=ej,
        compensate_on_failure=False,
    )
    assert res1.forward_report.ok is False
    assert calls == ["light.turn_on", "fan.turn_on"]

    # Second run after restart: s1 is skipped from journal without repeating actuation; s2 completes!
    calls.clear()
    res2 = kplan.execute_saga(
        plan,
        run_step=lambda s: (calls.append(s.action) or True),
        check=lambda cond, step: True,
        journal=ej,
    )
    assert res2.forward_report.ok is True
    assert calls == ["fan.turn_on"]

    # Traceable replanning on changed state is durably journaled.
    rev = kplan.replan_on_change(
        plan,
        trigger="state_change",
        reason="window opened; switching from AC to fan",
        remaining_steps=(s2,),
        journal=ej,
    )
    revs = ej.revisions(plan.id)
    assert any(r["revision_id"] == rev.revision_id and r["trigger"] == "state_change" for r in revs)

    # Duplicate request with a BRAND-NEW plan_id reusing same idempotency_key does NOT duplicate actuation.
    calls.clear()
    dup_plan = kplan.Plan(goal="Comfort duplicate", steps=(s1, s2), id="plan-fresh-dup-2")
    res_dup = kplan.execute_saga(
        dup_plan,
        run_step=lambda s: (calls.append(s.action) or True),
        check=lambda cond, step: True,
        journal=ej,
    )
    assert res_dup.forward_report.ok is True
    assert calls == []  # both already confirmed DONE in journal!


def test_saga_timeout_and_succeeded_but_unverified(kplan):
    # No verifier supplied (check=None) → succeeded_but_unverified.
    p1 = kplan.Plan(goal="No check", steps=(kplan.Step("light.turn_on", postconditions=("on",)),))
    res_unv = kplan.execute_saga(p1, run_step=lambda s: True, check=None)
    assert res_unv.verification_state == kplan.VERIFY_SUCCEEDED_UNVERIFIED

    # TimeoutError raised during step → VERIFY_TIMEOUT.
    def _timeout(_step):
        raise TimeoutError("service timed out")

    res_to = kplan.execute_saga(p1, run_step=_timeout, check=lambda c, s: True, compensate_on_failure=False)
    assert res_to.verification_state == kplan.VERIFY_TIMEOUT

