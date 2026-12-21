"""Planner → Executor → Verifier (kernel Phase 5, docs/KERNEL_PLAN.md).

Formalises what `goals.py` + the agent's execution do ad hoc into explicit plan
objects: each step carries **preconditions**, **postconditions** (verify-after-act
as a first-class step, not a bolt-on), and an **idempotency_key** so a retried or
replayed plan never double-acts. The executor checks preconditions, runs the step,
then verifies postconditions (with a single retry, mirroring the existing
verify-after-act), and stops on the first unmet gate.

Pure: no Home Assistant import and no I/O. The side-effecting parts — actually
performing a step, evaluating a condition against live state, knowing which
idempotency keys already ran — are **injected** callables, so the orchestration is
deterministic and unit-testable, and real callers wire it to HA. Phase 5 ships
this additively; `goals`/agent adoption follows.

Phase U — Advanced Reasoning & Planning (constraint-aware plans).
Two additive, behaviour-preserving extensions over the linear executor:

- **alternatives** — a step may carry ordered fallback `Step`s. If the primary
  attempt fails (its precondition is unmet, the action fails, or postconditions
  never verify), the executor tries each alternative in order; the first that
  reaches DONE satisfies the step. A step with no alternatives behaves exactly as
  before, so this is a pure addition.
- **compensation** — a step may declare an undo `Step`. The executor never runs
  it (a saga/rollback *engine* is deliberately out of scope for this deployment,
  docs/KERNEL_PLAN.md). Instead :func:`plan_compensation` *derives* the rollback
  plan — the compensations of the steps that actually took hold, newest-first — so
  a caller that chooses to unwind a partially-applied plan routes that plan back
  through :func:`execute_plan` / :func:`aexecute_plan`, i.e. through the same
  authority + verify gates as any other actuation. Pure representation and
  derivation, opt-in execution.
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

_LOGGER = logging.getLogger(__name__)

# ── step outcomes ───────────────────────────────────────────────────────────────
PENDING = "pending"
SKIPPED = "skipped"              # idempotency_key already completed
BLOCKED = "blocked"             # a precondition was not met
DONE = "done"                  # ran and postconditions verified
FAILED = "failed"              # the action itself failed
VERIFY_FAILED = "verify_failed"  # ran, but postconditions never held


@dataclass(frozen=True)
class Step:
    """One unit of a plan.

    ``action`` is a capability string (e.g. ``"light.turn_on"``); ``params`` its
    arguments. ``preconditions`` / ``postconditions`` are opaque condition
    descriptors evaluated by the injected ``check`` callable, so they stay
    serialisable. ``idempotency_key`` makes re-execution safe.

    ``alternatives`` are ordered fallback steps tried (full act+verify) when the
    primary attempt fails; the first that reaches DONE satisfies this step.
    ``compensation`` is this step's undo action — never run automatically, only
    surfaced by :func:`plan_compensation` for an opt-in rollback. Both default to
    empty/None, so a step that declares neither behaves as it always has.
    """

    action: str
    params: dict = field(default_factory=dict)
    preconditions: Tuple[Any, ...] = ()
    postconditions: Tuple[Any, ...] = ()
    idempotency_key: Optional[str] = None
    alternatives: Tuple["Step", ...] = ()
    compensation: Optional["Step"] = None
    id: str = field(default_factory=lambda: "step_" + uuid.uuid4().hex)


@dataclass(frozen=True)
class Plan:
    goal: str
    steps: Tuple[Step, ...] = ()
    correlation_id: Optional[str] = None
    id: str = field(default_factory=lambda: "plan_" + uuid.uuid4().hex)
    created_ts: float = field(default_factory=time.time)


@dataclass(frozen=True)
class StepOutcome:
    step_id: str
    action: str
    status: str
    detail: str = ""


@dataclass(frozen=True)
class PlanReport:
    plan_id: str
    ok: bool
    outcomes: Tuple[StepOutcome, ...]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["outcomes"] = [asdict(o) for o in self.outcomes]
        return d


# Injected callables:
#   run_step(step)       -> truthy on success (performs the action)
#   check(condition, step) -> bool (evaluates one pre/postcondition against state)
RunStep = Callable[[Step], Any]
Check = Callable[[Any, Step], bool]


def _always_true(_condition: Any, _step: Step) -> bool:
    return True


def execute_plan(
    plan: Plan,
    *,
    run_step: RunStep,
    check: Optional[Check] = None,
    completed: Optional[Set[str]] = None,
    verify_retries: int = 1,
) -> PlanReport:
    """Run a plan step-by-step: skip already-done steps, gate on preconditions,
    act, then verify postconditions (retrying the action ``verify_retries`` times).

    Stops at the first step that is BLOCKED, FAILED or VERIFY_FAILED and reports
    ``ok=False``. ``completed`` (a set of idempotency keys) is consulted for skips
    and updated in place as steps succeed, so a re-run of the same plan no-ops the
    parts that already took hold.
    """
    check = check or _always_true
    done_keys: Set[str] = completed if completed is not None else set()
    outcomes: List[StepOutcome] = []
    ok = True

    for step in plan.steps:
        # 1. Idempotency: skip a step whose effect is already recorded.
        if step.idempotency_key and step.idempotency_key in done_keys:
            outcomes.append(StepOutcome(step.id, step.action, SKIPPED,
                                        "idempotency_key already completed"))
            continue

        # 2. Attempt the step (precondition-gate → act → verify); on failure fall
        #    back through its declared alternatives in order (Phase U). A step with
        #    no alternatives collapses to exactly the old act/verify behaviour.
        status, detail = _attempt(step, run_step, check, verify_retries)
        if status != DONE and step.alternatives:
            status, detail = _with_alternatives(
                step, status, detail, run_step, check, verify_retries)

        outcomes.append(StepOutcome(step.id, step.action, status, detail))
        if status != DONE:
            ok = False
            break
        if step.idempotency_key:
            done_keys.add(step.idempotency_key)

    return PlanReport(plan_id=plan.id, ok=ok, outcomes=tuple(outcomes))


def _attempt(step: Step, run_step: RunStep, check: Check,
             verify_retries: int) -> Tuple[str, str]:
    """Precondition-gate, act, then verify one step. Returns (status, detail).

    Folds the precondition check and the act/verify into one attempt so the
    primary step and each alternative go through identical gating.
    """
    if not _all_hold(check, step, step.preconditions):
        return BLOCKED, "precondition not met"
    return _run_and_verify(step, run_step, check, verify_retries)


def _with_alternatives(step: Step, primary_status: str, primary_detail: str,
                       run_step: RunStep, check: Check,
                       verify_retries: int) -> Tuple[str, str]:
    """Try each declared alternative after a failed primary attempt.

    The first alternative that reaches DONE satisfies the step (noting which
    one). If every alternative also fails, the *primary's* own (status, detail)
    is returned unchanged — so a step whose alternatives are exhausted reports
    the same failure it would have had without any.
    """
    for i, alt in enumerate(step.alternatives):
        status, detail = _attempt(alt, run_step, check, verify_retries)
        if status == DONE:
            note = f"via alternative {i + 1} ({alt.action})"
            return DONE, f"{note}; {detail}" if detail else note
    return primary_status, primary_detail


def _all_hold(check: Check, step: Step, conditions: Sequence[Any]) -> bool:
    for cond in conditions:
        try:
            if not check(cond, step):
                return False
        except Exception as exc:
            _LOGGER.debug("plan: condition check raised (treated as unmet): %s", exc)
            return False
    return True


def _run_and_verify(step: Step, run_step: RunStep, check: Check,
                    verify_retries: int) -> Tuple[str, str]:
    attempts = max(1, verify_retries + 1)
    for attempt in range(1, attempts + 1):
        try:
            if not run_step(step):
                return FAILED, f"action returned falsy (attempt {attempt})"
        except Exception as exc:
            return FAILED, f"action raised: {exc}"
        if _all_hold(check, step, step.postconditions):
            return DONE, "" if attempt == 1 else f"verified after {attempt} attempts"
    return VERIFY_FAILED, f"postconditions unmet after {attempts} attempt(s)"


# ── async sibling (MCU Phase B / B-async) ────────────────────────────────────
# Real HA actuators ``await`` their service calls, but ``execute_plan`` is
# synchronous, so a path could not route an awaited action *through* the plan
# contract. ``aexecute_plan`` mirrors ``execute_plan`` exactly — same stages,
# statuses and semantics — with **awaitable** ``run_step`` / ``check`` callables.
# Still pure: no Home Assistant import and no I/O of its own; the side effects
# are the injected awaitables, so it stays deterministic and unit-testable.

ARunStep = Callable[[Step], Any]        # returns an awaitable → truthy on success
ACheck = Callable[[Any, Step], Any]      # returns an awaitable → bool


async def _aalways_true(_condition: Any, _step: Step) -> bool:
    return True


async def aexecute_plan(
    plan: Plan,
    *,
    run_step: ARunStep,
    check: Optional[ACheck] = None,
    completed: Optional[Set[str]] = None,
    verify_retries: int = 1,
) -> PlanReport:
    """Async form of :func:`execute_plan`: ``run_step`` and ``check`` are awaited.

    Same contract — skip already-done steps (by idempotency key), gate on
    preconditions, act, then verify postconditions (retrying the action
    ``verify_retries`` times), stopping at the first BLOCKED / FAILED /
    VERIFY_FAILED. ``completed`` is consulted and updated in place.
    """
    check = check or _aalways_true
    done_keys: Set[str] = completed if completed is not None else set()
    outcomes: List[StepOutcome] = []
    ok = True

    for step in plan.steps:
        if step.idempotency_key and step.idempotency_key in done_keys:
            outcomes.append(StepOutcome(step.id, step.action, SKIPPED,
                                        "idempotency_key already completed"))
            continue
        # Attempt the step, falling back through its alternatives (Phase U). A
        # step with no alternatives collapses to the old precondition→act→verify.
        status, detail = await _aattempt(step, run_step, check, verify_retries)
        if status != DONE and step.alternatives:
            status, detail = await _awith_alternatives(
                step, status, detail, run_step, check, verify_retries)
        outcomes.append(StepOutcome(step.id, step.action, status, detail))
        if status != DONE:
            ok = False
            break
        if step.idempotency_key:
            done_keys.add(step.idempotency_key)

    return PlanReport(plan_id=plan.id, ok=ok, outcomes=tuple(outcomes))


async def _aattempt(step: Step, run_step: ARunStep, check: ACheck,
                    verify_retries: int) -> Tuple[str, str]:
    """Async form of :func:`_attempt`: precondition-gate, act, then verify."""
    if not await _aall_hold(check, step, step.preconditions):
        return BLOCKED, "precondition not met"
    return await _arun_and_verify(step, run_step, check, verify_retries)


async def _awith_alternatives(step: Step, primary_status: str, primary_detail: str,
                              run_step: ARunStep, check: ACheck,
                              verify_retries: int) -> Tuple[str, str]:
    """Async form of :func:`_with_alternatives`."""
    for i, alt in enumerate(step.alternatives):
        status, detail = await _aattempt(alt, run_step, check, verify_retries)
        if status == DONE:
            note = f"via alternative {i + 1} ({alt.action})"
            return DONE, f"{note}; {detail}" if detail else note
    return primary_status, primary_detail


async def _aall_hold(check: ACheck, step: Step, conditions: Sequence[Any]) -> bool:
    for cond in conditions:
        try:
            if not await check(cond, step):
                return False
        except Exception as exc:
            _LOGGER.debug("plan: async condition check raised (treated as unmet): %s", exc)
            return False
    return True


async def _arun_and_verify(step: Step, run_step: ARunStep, check: ACheck,
                           verify_retries: int) -> Tuple[str, str]:
    attempts = max(1, verify_retries + 1)
    for attempt in range(1, attempts + 1):
        try:
            if not await run_step(step):
                return FAILED, f"action returned falsy (attempt {attempt})"
        except Exception as exc:
            return FAILED, f"action raised: {exc}"
        if await _aall_hold(check, step, step.postconditions):
            return DONE, "" if attempt == 1 else f"verified after {attempt} attempts"
    return VERIFY_FAILED, f"postconditions unmet after {attempts} attempt(s)"


# ── compensation (Phase U) ────────────────────────────────────────────────────
# A pure derivation, not an engine: the executor never auto-rolls-back. Given a
# report, this builds the undo plan from the compensations of the steps that
# actually took hold (DONE), newest-first, for a caller to run — or not — through
# the same authority + verify gates. A step DONE via one of its *alternatives*
# still compensates with its declared ``compensation`` (the step's effect took
# hold however it was achieved); a DONE step with no ``compensation`` is skipped.


def plan_compensation(report: PlanReport, plan: Plan, *,
                      correlation_id: Optional[str] = None) -> Plan:
    """Derive the rollback plan for the steps of ``plan`` that completed.

    Returns a new :class:`Plan` whose steps are the ``compensation`` of each
    step that reached DONE in ``report``, in reverse order of completion. Pure
    and **opt-in** — it builds the undo plan but never runs it; a caller that
    wants to unwind a partially-applied plan routes the result back through
    :func:`execute_plan` / :func:`aexecute_plan`. Steps without a declared
    ``compensation`` (or that never completed) contribute nothing.
    """
    by_id: Dict[str, Step] = {s.id: s for s in plan.steps}
    undo: List[Step] = []
    for outcome in report.outcomes:
        if outcome.status != DONE:
            continue
        step = by_id.get(outcome.step_id)
        if step is not None and step.compensation is not None:
            undo.append(step.compensation)
    undo.reverse()
    return Plan(
        goal=f"compensate: {plan.goal}",
        steps=tuple(undo),
        correlation_id=correlation_id if correlation_id is not None
        else plan.correlation_id,
    )


# ── M7 Advanced Planning, 6-State Verification, Constraints, Saga & Replanning ─

VERIFY_SUCCESS = "success"
VERIFY_FAILURE = "failure"
VERIFY_PARTIAL = "partial"
VERIFY_TIMEOUT = "timeout"
VERIFY_UNKNOWN = "unknown"
VERIFY_SUCCEEDED_UNVERIFIED = "succeeded_but_unverified"

VERIFICATION_STATES = frozenset({
    VERIFY_SUCCESS,
    VERIFY_FAILURE,
    VERIFY_PARTIAL,
    VERIFY_TIMEOUT,
    VERIFY_UNKNOWN,
    VERIFY_SUCCEEDED_UNVERIFIED,
})

CONSTRAINT_CATEGORIES = frozenset({"user", "household", "safety", "time", "resource"})

REVERSIBLE_ACTIONS = frozenset({
    "light.turn_on",
    "light.turn_off",
    "switch.turn_on",
    "switch.turn_off",
    "cover.open_cover",
    "cover.close_cover",
    "climate.set_temperature",
    "fan.turn_on",
    "fan.turn_off",
    "lock.lock",
    "lock.unlock",
})


def is_reversible_action(action: str) -> bool:
    """True when ``action`` belongs to the documented reversible subset (#M7)."""
    return str(action or "").strip().lower() in REVERSIBLE_ACTIONS


@dataclass(frozen=True)
class PlanConstraint:
    """A mandatory or soft constraint on a plan (user, household, safety, time,
    or resource, #M7)."""

    name: str
    category: str
    predicate: Callable[[Dict[str, Any]], bool]
    mandatory: bool = True
    description: str = ""


@dataclass(frozen=True)
class ConstraintReport:
    ok: bool
    satisfied: Tuple[str, ...] = ()
    violated_mandatory: Tuple[str, ...] = ()
    violated_soft: Tuple[str, ...] = ()


def evaluate_constraints(
    constraints: Sequence[PlanConstraint],
    context: Optional[Dict[str, Any]] = None,
) -> ConstraintReport:
    """Evaluate all constraints against ``context``; mandatory failures fail
    closed (raising predicates are treated as violated)."""
    ctx = dict(context or {})
    sat: List[str] = []
    viol_m: List[str] = []
    viol_s: List[str] = []
    for c in constraints or ():
        try:
            holds = bool(c.predicate(ctx))
        except Exception:
            holds = False
        if holds:
            sat.append(c.name)
        elif c.mandatory:
            viol_m.append(c.name)
        else:
            viol_s.append(c.name)
    return ConstraintReport(
        ok=(len(viol_m) == 0),
        satisfied=tuple(sat),
        violated_mandatory=tuple(viol_m),
        violated_soft=tuple(viol_s),
    )


@dataclass(frozen=True)
class AlternativeSelection:
    """Chosen candidate step/plan plus human-readable explanation of why it was
    selected over rejected alternatives (#M7)."""

    selected: Optional[Step]
    explanation: str
    rejected: Tuple[Tuple[str, str], ...] = ()


def select_plan_alternative(
    candidates: Sequence[Step],
    *,
    constraints: Sequence[PlanConstraint] = (),
    context: Optional[Dict[str, Any]] = None,
    check: Optional[Check] = None,
) -> AlternativeSelection:
    """Select the first candidate step satisfying mandatory constraints and all
    preconditions, returning an explicit selection explanation (#M7)."""
    chk = check or _always_true
    c_rep = evaluate_constraints(constraints, context)
    if not c_rep.ok:
        return AlternativeSelection(
            selected=None,
            explanation=f"no alternative selected: mandatory constraint(s) violated ({', '.join(c_rep.violated_mandatory)})",
            rejected=tuple((s.action, "mandatory_constraint_violated") for s in (candidates or ())),
        )
    rejected: List[Tuple[str, str]] = []
    for idx, cand in enumerate(candidates or ()):
        if _all_hold(chk, cand, cand.preconditions):
            rej_note = (
                f"; skipped {len(rejected)} earlier candidate(s) with unmet preconditions"
                if rejected else ""
            )
            return AlternativeSelection(
                selected=cand,
                explanation=f"selected candidate #{idx + 1} ({cand.action}): preconditions and {len(c_rep.satisfied)} constraint(s) satisfied{rej_note}",
                rejected=tuple(rejected),
            )
        rejected.append((cand.action, "precondition_unmet"))
    return AlternativeSelection(
        selected=None,
        explanation=f"no candidate satisfied preconditions ({len(rejected)} rejected)",
        rejected=tuple(rejected),
    )


def classify_verification(
    report: PlanReport,
    plan: Plan,
    *,
    timed_out: bool = False,
    unverified_steps: Sequence[str] = (),
    unknown_steps: Sequence[str] = (),
) -> str:
    """Classify a plan execution into the 6 canonical M7 verification states:
    ``success``, ``failure``, ``partial``, ``timeout``, ``unknown``, or
    ``succeeded_but_unverified``."""
    if timed_out:
        return VERIFY_TIMEOUT
    if unknown_steps:
        return VERIFY_UNKNOWN
    if report.ok:
        if unverified_steps:
            return VERIFY_SUCCEEDED_UNVERIFIED
        return VERIFY_SUCCESS
    done_count = sum(1 for o in report.outcomes if o.status in (DONE, SKIPPED))
    if done_count > 0:
        return VERIFY_PARTIAL
    return VERIFY_FAILURE


@dataclass(frozen=True)
class PlanRevision:
    """Traceable revision of a plan triggered by changed state, service
    unavailability, or user instruction (#M7)."""

    plan_id: str
    revision_id: str
    trigger: str
    reason: str
    new_plan: Plan
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "revision_id": self.revision_id,
            "trigger": self.trigger,
            "reason": self.reason,
            "new_plan_id": self.new_plan.id,
            "step_count": len(self.new_plan.steps),
            "ts": self.ts,
        }


def replan_on_change(
    plan: Plan,
    *,
    trigger: str,
    reason: str,
    remaining_steps: Sequence[Step],
    correlation_id: Optional[str] = None,
    journal: Optional[Any] = None,
) -> PlanRevision:
    """Produce a traceable :class:`PlanRevision` when live state, service
    availability, or user instruction changes mid-plan, optionally journaling
    the revision (#M7)."""
    new_plan = Plan(
        goal=plan.goal,
        steps=tuple(remaining_steps),
        correlation_id=correlation_id or plan.correlation_id,
    )
    rev = PlanRevision(
        plan_id=plan.id,
        revision_id="rev_" + uuid.uuid4().hex[:12],
        trigger=str(trigger or "state_change"),
        reason=str(reason or ""),
        new_plan=new_plan,
    )
    if journal is not None and hasattr(journal, "record_revision"):
        try:
            journal.record_revision(
                plan.id, rev.revision_id, rev.trigger, rev.reason, rev.to_dict()
            )
        except Exception as exc:
            _LOGGER.debug("plan revision journal failed: %s", exc)
    return rev


@dataclass(frozen=True)
class SagaResult:
    """Result of controlled saga execution with constraints, durable journal
    dedup, 6-state verification, authorized compensation, and honest
    non-reversible/uncertain reporting (#M7)."""

    forward_report: PlanReport
    verification_state: str
    compensated_steps: Tuple[str, ...] = ()
    compensation_report: Optional[PlanReport] = None
    uncompensated_non_reversible: Tuple[str, ...] = ()
    unauthorized_compensations: Tuple[str, ...] = ()
    uncertain_effects: Tuple[str, ...] = ()
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "forward_report": self.forward_report.to_dict(),
            "verification_state": self.verification_state,
            "compensated_steps": list(self.compensated_steps),
            "compensation_report": self.compensation_report.to_dict() if self.compensation_report else None,
            "uncompensated_non_reversible": list(self.uncompensated_non_reversible),
            "unauthorized_compensations": list(self.unauthorized_compensations),
            "uncertain_effects": list(self.uncertain_effects),
            "detail": self.detail,
        }


def execute_saga(
    plan: Plan,
    *,
    run_step: RunStep,
    check: Optional[Check] = None,
    authorize: Optional[Callable[[Step], bool]] = None,
    completed: Optional[Set[str]] = None,
    constraints: Sequence[PlanConstraint] = (),
    context: Optional[Dict[str, Any]] = None,
    journal: Optional[Any] = None,
    verify_retries: int = 1,
    compensate_on_failure: bool = True,
) -> SagaResult:
    """Controlled multi-step saga executor (#M7):

    1. Evaluates mandatory constraints (blocks before acting if violated).
    2. Loads already-confirmed ``DONE`` idempotency keys across ALL plans from
       ``journal`` so restarts and duplicate requests never double-act.
    3. Executes forward steps with precondition/postcondition verification and
       journals step transitions.
    4. Classifies execution into the 6 verification states (including
       ``timeout``, ``succeeded_but_unverified``, ``partial``) and surfaces
       ``uncertain_effects``.
    5. On failure with ``compensate_on_failure=True``, unwinds completed steps
       in reverse order ONLY for reversible actions with declared compensation,
       routing every compensation (and its alternatives) through ``authorize``
       and journaling compensation/non-reversible/unauthorized results.
    """
    c_rep = evaluate_constraints(constraints, context)
    if not c_rep.ok:
        blocked = PlanReport(
            plan_id=plan.id,
            ok=False,
            outcomes=(StepOutcome(
                plan.steps[0].id if plan.steps else "plan",
                plan.steps[0].action if plan.steps else "plan",
                BLOCKED,
                f"mandatory constraint(s) violated: {', '.join(c_rep.violated_mandatory)}",
            ),),
        )
        return SagaResult(
            forward_report=blocked,
            verification_state=VERIFY_FAILURE,
            detail=f"blocked by mandatory constraints: {', '.join(c_rep.violated_mandatory)}",
        )

    done_keys: Set[str] = completed if completed is not None else set()
    if journal is not None:
        try:
            journal.record_plan(plan)
            req_keys = [s.idempotency_key for s in plan.steps if s.idempotency_key]
            if hasattr(journal, "completed_idempotency_keys") and req_keys:
                done_keys.update(journal.completed_idempotency_keys(req_keys))
            for js in journal.steps(plan.id):
                if js.status == DONE and js.idempotency_key:
                    done_keys.add(js.idempotency_key)
        except Exception as exc:
            _LOGGER.debug("saga journal init failed: %s", exc)

    auth_fn = authorize or (lambda _step: True)
    timed_out = False

    def _wrapped_run(step: Step) -> Any:
        nonlocal timed_out
        if not auth_fn(step):
            raise PermissionError(f"step {step.action} not authorized")
        if journal is not None:
            try:
                journal.start_step(plan.id, step.id)
            except Exception:
                pass
        try:
            return run_step(step)
        except TimeoutError:
            timed_out = True
            raise

    report = execute_plan(
        plan,
        run_step=_wrapped_run,
        check=check,
        completed=done_keys,
        verify_retries=verify_retries,
    )

    if journal is not None:
        for out in report.outcomes:
            if out.status == SKIPPED:
                continue
            try:
                journal.finish_step(plan.id, out.step_id, out.status, out.detail)
            except Exception:
                pass

    uncertain = tuple(
        f"{o.step_id}:{o.action}" for o in report.outcomes if o.status == VERIFY_FAILED
    )
    unverified = [
        o.step_id for o in report.outcomes
        if o.status == DONE and (
            check is None
            or not next((s.postconditions for s in plan.steps if s.id == o.step_id), ())
        )
    ]
    v_state = classify_verification(
        report, plan, timed_out=timed_out, unverified_steps=unverified
    )
    if report.ok or not compensate_on_failure:
        return SagaResult(
            forward_report=report,
            verification_state=v_state,
            uncertain_effects=uncertain,
            detail="completed" if report.ok else "failed (compensation disabled)",
        )

    # Controlled reverse-order compensation for completed steps.
    by_id: Dict[str, Step] = {s.id: s for s in plan.steps}
    comp_steps: List[Step] = []
    non_rev: List[str] = []
    unauth: List[str] = []

    for out in reversed(report.outcomes):
        if out.status != DONE:
            continue
        orig = by_id.get(out.step_id)
        if orig is None:
            continue
        if orig.compensation is None or not is_reversible_action(orig.action):
            non_rev.append(f"{orig.id}:{orig.action}")
            continue
        if not auth_fn(orig.compensation):
            unauth.append(f"{orig.id}:{orig.compensation.action}")
            continue
        comp_steps.append(orig.compensation)

    def _comp_run(step: Step) -> Any:
        if not auth_fn(step):
            raise PermissionError(f"compensation {step.action} not authorized")
        return run_step(step)

    comp_report: Optional[PlanReport] = None
    compensated: List[str] = []
    if comp_steps:
        comp_plan = Plan(
            goal=f"compensate: {plan.goal}",
            steps=tuple(comp_steps),
            correlation_id=plan.correlation_id,
        )
        comp_report = execute_plan(
            comp_plan,
            run_step=_comp_run,
            check=check,
            verify_retries=verify_retries,
        )
        compensated = [o.action for o in comp_report.outcomes if o.status == DONE]

    if journal is not None and hasattr(journal, "record_revision") and (comp_steps or non_rev or unauth):
        try:
            journal.record_revision(
                plan.id,
                "comp_" + uuid.uuid4().hex[:12],
                "compensation",
                f"compensated {len(compensated)} step(s); non_reversible={len(non_rev)}; unauthorized={len(unauth)}",
                {
                    "compensated": compensated,
                    "non_reversible": non_rev,
                    "unauthorized": unauth,
                    "uncertain": list(uncertain),
                },
            )
        except Exception:
            pass

    return SagaResult(
        forward_report=report,
        verification_state=v_state,
        compensated_steps=tuple(compensated),
        compensation_report=comp_report,
        uncompensated_non_reversible=tuple(non_rev),
        unauthorized_compensations=tuple(unauth),
        uncertain_effects=uncertain,
        detail=(
            f"partial failure; compensated={len(compensated)}, "
            f"non_reversible={len(non_rev)}, unauthorized={len(unauth)}"
        ),
    )

