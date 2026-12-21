"""Execution journal + crash recovery (kernel hardening H4, docs/KERNEL_PLAN.md).

The planner (`kernel.plan`) runs a plan step-by-step in memory. If the process
dies mid-plan — a restart, a crash, a power blip — that in-memory progress is
lost, and on the next boot nobody knows whether the step that was *running* at the
time actually took effect. The audit flagged this: JARVIS can act, but it cannot
pick up where it left off.

This module is the durable record. Each step's lifecycle is written through
``kernel.persistence`` as it happens:

    record_plan → start_step(RUNNING) → finish_step(DONE / FAILED / …)

so after a restart ``in_flight()`` returns exactly the steps that were started but
never resolved. :func:`recover` then re-checks each against live state (via an
injected ``verify`` callable — "did this actually happen?") and settles it:
verified → DONE, otherwise flagged ``NEEDS_REPLAY`` for the caller to re-run,
honouring the plan's idempotency so recovery never double-acts.

Storage goes through the one persistence seam (its own DB file, its own tables —
no schema merge). No Home Assistant import; the live checks are injected, so the
journal and recovery are deterministic and unit-testable on a real temp DB.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from . import persistence

_LOGGER = logging.getLogger(__name__)

# ── step lifecycle states (superset of plan.py's outcomes) ───────────────────────
PENDING = "pending"
RUNNING = "running"          # started, not yet resolved — the crash-recovery set
DONE = "done"
FAILED = "failed"
VERIFY_FAILED = "verify_failed"
SKIPPED = "skipped"
BLOCKED = "blocked"
NEEDS_REPLAY = "needs_replay"  # was RUNNING at crash and could not be verified

# A step is "settled" once it reaches one of these — recovery leaves it alone.
_TERMINAL = frozenset({DONE, FAILED, VERIFY_FAILED, SKIPPED, BLOCKED})

_TABLE = "journal_steps"
_REV_TABLE = "plan_revisions"

_MIGRATIONS = [
    lambda conn: conn.execute(
        f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
        " plan_id TEXT NOT NULL,"
        " step_id TEXT NOT NULL,"
        " seq INTEGER NOT NULL,"
        " action TEXT NOT NULL,"
        " idempotency_key TEXT,"
        " status TEXT NOT NULL,"
        " detail TEXT NOT NULL DEFAULT '',"
        " correlation_id TEXT,"
        " created_ts REAL NOT NULL,"
        " updated_ts REAL NOT NULL,"
        " PRIMARY KEY (plan_id, step_id))"
    ),
    lambda conn: conn.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{_TABLE}_status ON {_TABLE} (status)"
    ),
    lambda conn: conn.execute(
        f"CREATE TABLE IF NOT EXISTS {_REV_TABLE} ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " plan_id TEXT NOT NULL,"
        " revision_id TEXT NOT NULL,"
        " trigger TEXT NOT NULL,"
        " reason TEXT NOT NULL DEFAULT '',"
        " payload TEXT NOT NULL DEFAULT '{}',"
        " ts REAL NOT NULL)"
    ),
]


@dataclass(frozen=True)
class JournaledStep:
    """One row of the journal, as read back."""

    plan_id: str
    step_id: str
    seq: int
    action: str
    idempotency_key: Optional[str]
    status: str
    detail: str
    correlation_id: Optional[str]
    created_ts: float
    updated_ts: float


@dataclass(frozen=True)
class RecoveryReport:
    """What :func:`recover` did on one pass."""

    verified: int = 0       # RUNNING steps confirmed complete → DONE
    needs_replay: int = 0   # RUNNING steps not confirmed → NEEDS_REPLAY
    replayed: int = 0       # of those, re-run via the injected ``act``
    checked: int = 0        # total in-flight steps examined

    def to_dict(self) -> dict:
        return {
            "checked": self.checked,
            "verified": self.verified,
            "needs_replay": self.needs_replay,
            "replayed": self.replayed,
        }


class ExecutionJournal:
    """Durable plan/step lifecycle journal backed by ``kernel.persistence``."""

    def __init__(self, db_path: str, *, now: Optional[Callable[[], float]] = None) -> None:
        self._db_path = str(db_path)
        self._now = now or time.time
        persistence.run_migrations(self._db_path, _MIGRATIONS)

    # ── writing the lifecycle ────────────────────────────────────────────────
    def record_plan(self, plan) -> None:
        """Insert every step of ``plan`` as PENDING (idempotent per step).

        ``plan`` is a ``kernel.plan.Plan`` (duck-typed: ``id``, ``steps``,
        optional ``correlation_id``); each step needs ``id``, ``action`` and
        optional ``idempotency_key``.
        """
        ts = self._now()
        corr = getattr(plan, "correlation_id", None)
        with persistence.transaction(self._db_path) as conn:
            for seq, step in enumerate(plan.steps):
                conn.execute(
                    f"INSERT OR IGNORE INTO {_TABLE} "
                    "(plan_id, step_id, seq, action, idempotency_key, status, "
                    " detail, correlation_id, created_ts, updated_ts) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (plan.id, step.id, seq, step.action,
                     getattr(step, "idempotency_key", None), PENDING, "",
                     corr, ts, ts),
                )

    def start_step(self, plan_id: str, step_id: str) -> None:
        """Mark a step RUNNING just before its action is attempted."""
        self._set_status(plan_id, step_id, RUNNING, "")

    def finish_step(self, plan_id: str, step_id: str, status: str,
                    detail: str = "") -> None:
        """Record a step's terminal (or any) outcome after it runs."""
        self._set_status(plan_id, step_id, status, detail)

    def _set_status(self, plan_id: str, step_id: str, status: str,
                    detail: str) -> None:
        ts = self._now()
        with persistence.transaction(self._db_path) as conn:
            cur = conn.execute(
                f"UPDATE {_TABLE} SET status = ?, detail = ?, updated_ts = ? "
                "WHERE plan_id = ? AND step_id = ?",
                (status, detail, ts, plan_id, step_id),
            )
            if cur.rowcount == 0:
                _LOGGER.debug("journal: no row for %s/%s to set %s",
                              plan_id, step_id, status)

    # ── reading state ────────────────────────────────────────────────────────
    def _rows(self, where: str = "", params: Sequence = ()) -> List[JournaledStep]:
        sql = (
            f"SELECT plan_id, step_id, seq, action, idempotency_key, status, "
            f"detail, correlation_id, created_ts, updated_ts FROM {_TABLE} "
            f"{where} ORDER BY plan_id, seq"
        )
        conn = persistence.connect(self._db_path)
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        return [JournaledStep(*r) for r in rows]

    def in_flight(self) -> List[JournaledStep]:
        """Steps left RUNNING — started but never resolved (the recovery set)."""
        return self._rows("WHERE status = ?", (RUNNING,))

    def pending(self, plan_id: str) -> List[JournaledStep]:
        """Steps of a plan not yet in a terminal state."""
        marks = ",".join("?" * len(_TERMINAL))
        return self._rows(
            f"WHERE plan_id = ? AND status NOT IN ({marks})",
            (plan_id, *sorted(_TERMINAL)),
        )

    def steps(self, plan_id: str) -> List[JournaledStep]:
        return self._rows("WHERE plan_id = ?", (plan_id,))

    def plan_complete(self, plan_id: str) -> bool:
        """True if every recorded step of the plan is terminal (and there is ≥1)."""
        rows = self.steps(plan_id)
        return bool(rows) and all(r.status in _TERMINAL for r in rows)

    def all_open(self) -> List[JournaledStep]:
        """All non-terminal steps across all plans (for restart recovery, #M5)."""
        marks = ",".join("?" * len(_TERMINAL))
        return self._rows(
            f"WHERE status NOT IN ({marks})",
            tuple(sorted(_TERMINAL)),
        )

    def forget_plan(self, plan_id: str) -> int:
        """Delete every recorded step of ``plan_id``. Returns rows removed.

        For a DETERMINISTIC plan_id that is (re)seeded — e.g. a goal id reused
        after its store was reset — this clears any prior run's rows first, so
        ``record_plan`` cannot leave a fresh plan inheriting stale step statuses
        (``record_plan`` is INSERT-OR-IGNORE and would otherwise keep them). A
        genuinely append-only caller never calls this."""
        with persistence.transaction(self._db_path) as conn:
            cur = conn.execute(
                f"DELETE FROM {_TABLE} WHERE plan_id = ?", (plan_id,))
            return cur.rowcount if cur.rowcount is not None else 0

    def completed_idempotency_keys(self, keys: Optional[Iterable[str]] = None) -> set:
        """Return idempotency keys already confirmed DONE across ALL plans so
        duplicate requests with fresh plan IDs never duplicate actuation (#M7)."""
        conn = persistence.connect(self._db_path)
        try:
            if keys is not None:
                key_list = [str(k) for k in keys if k]
                if not key_list:
                    return set()
                marks = ",".join("?" * len(key_list))
                rows = conn.execute(
                    f"SELECT DISTINCT idempotency_key FROM {_TABLE} "
                    f"WHERE status = ? AND idempotency_key IN ({marks})",
                    (DONE, *key_list),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT DISTINCT idempotency_key FROM {_TABLE} "
                    "WHERE status = ? AND idempotency_key IS NOT NULL AND idempotency_key != ''",
                    (DONE,),
                ).fetchall()
            return {r[0] for r in rows if r and r[0]}
        finally:
            conn.close()

    def record_revision(
        self,
        plan_id: str,
        revision_id: str,
        trigger: str,
        reason: str = "",
        payload: Optional[dict] = None,
    ) -> None:
        """Durably journal a plan revision or compensation record (#M7)."""
        import json
        ts = self._now()
        with persistence.transaction(self._db_path) as conn:
            conn.execute(
                f"INSERT INTO {_REV_TABLE} (plan_id, revision_id, trigger, reason, payload, ts) "
                "VALUES (?,?,?,?,?,?)",
                (
                    str(plan_id),
                    str(revision_id),
                    str(trigger),
                    str(reason or ""),
                    json.dumps(payload or {}, default=str),
                    float(ts),
                ),
            )

    def revisions(self, plan_id: str) -> List[dict]:
        """Return journaled plan revisions/compensations for ``plan_id`` in order."""
        import json
        conn = persistence.connect(self._db_path)
        try:
            rows = conn.execute(
                f"SELECT revision_id, trigger, reason, payload, ts FROM {_REV_TABLE} "
                "WHERE plan_id = ? ORDER BY id ASC",
                (plan_id,),
            ).fetchall()
        finally:
            conn.close()
        out = []
        for rev_id, trigger, reason, raw_payload, ts in rows:
            try:
                parsed = json.loads(raw_payload) if raw_payload else {}
            except Exception:
                parsed = {}
            out.append({
                "plan_id": plan_id,
                "revision_id": rev_id,
                "trigger": trigger,
                "reason": reason,
                "payload": parsed,
                "ts": ts,
            })
        return out


# Injected callables for recovery:
#   verify(step) -> bool   "has this step's effect actually taken hold?"
#   act(step)    -> truthy  optionally re-run a step whose effect is missing
Verify = Callable[[JournaledStep], bool]
Act = Callable[[JournaledStep], object]


@dataclass(frozen=True)
class PlanStepBreakdown:
    """Categorised restart view of a plan's steps (#M5): distinguishes
    completed, failed, uncertain (mid-flight / unverified), and pending steps."""

    completed: Tuple[JournaledStep, ...] = ()
    failed: Tuple[JournaledStep, ...] = ()
    uncertain: Tuple[JournaledStep, ...] = ()
    pending: Tuple[JournaledStep, ...] = ()

    @property
    def has_uncertain(self) -> bool:
        return bool(self.uncertain)

    @property
    def has_failed(self) -> bool:
        return bool(self.failed)

    def to_dict(self) -> dict:
        return {
            "completed": [s.step_id for s in self.completed],
            "failed": [s.step_id for s in self.failed],
            "uncertain": [s.step_id for s in self.uncertain],
            "pending": [s.step_id for s in self.pending],
        }


def classify_plan_steps(steps: Iterable[JournaledStep]) -> PlanStepBreakdown:
    """Partition journaled steps into completed, failed, uncertain, and pending (#M5)."""
    completed: List[JournaledStep] = []
    failed: List[JournaledStep] = []
    uncertain: List[JournaledStep] = []
    pending: List[JournaledStep] = []
    for s in steps or ():
        if s.status in (DONE, SKIPPED):
            completed.append(s)
        elif s.status in (FAILED, BLOCKED):
            failed.append(s)
        elif s.status in (RUNNING, NEEDS_REPLAY, VERIFY_FAILED):
            uncertain.append(s)
        else:
            pending.append(s)
    return PlanStepBreakdown(
        completed=tuple(completed),
        failed=tuple(failed),
        uncertain=tuple(uncertain),
        pending=tuple(pending),
    )


def is_step_recoverable(
    step: JournaledStep,
    *,
    recoverable_actions: Iterable[str] = (),
) -> bool:
    """True only when ``step`` has an explicit idempotency key or its action
    is explicitly declared recoverable (#M5). Prevents blind replay of
    non-idempotent actions after restart."""
    if step.idempotency_key and str(step.idempotency_key).strip():
        return True
    allowed = {str(a).strip() for a in (recoverable_actions or ()) if a}
    return bool(step.action and step.action in allowed)


def recover(
    journal: ExecutionJournal,
    *,
    verify: Verify,
    act: Optional[Act] = None,
    require_idempotent: bool = False,
    recoverable_actions: Iterable[str] = (),
) -> RecoveryReport:
    """Settle every in-flight step after a restart.

    For each step left RUNNING: ``verify(step)`` asks live state whether it
    actually completed. If so it is marked DONE. Otherwise, when ``act`` is
    given, the step is re-run (when ``require_idempotent=True``, only steps
    with an ``idempotency_key`` or listed in ``recoverable_actions`` are
    replayed — non-idempotent steps are settled to ``NEEDS_REPLAY`` instead of
    blindly repeated) and marked DONE/NEEDS_REPLAY by the result; without
    ``act`` it is left NEEDS_REPLAY for the caller to handle. A ``verify``/``act``
    that raises is treated as "not recovered" (NEEDS_REPLAY), never fatal.
    """
    verified = replayed = needs_replay = 0
    stuck = journal.in_flight()
    for step in stuck:
        try:
            done = bool(verify(step))
        except Exception as exc:
            _LOGGER.debug("journal.recover: verify raised for %s/%s: %s",
                          step.plan_id, step.step_id, exc)
            done = False

        if done:
            journal.finish_step(step.plan_id, step.step_id, DONE,
                                "verified on recovery")
            verified += 1
            continue

        if act is not None:
            if require_idempotent and not is_step_recoverable(
                step, recoverable_actions=recoverable_actions
            ):
                journal.finish_step(
                    step.plan_id, step.step_id, NEEDS_REPLAY,
                    "non-idempotent action not blindly replayed",
                )
                needs_replay += 1
                continue
            try:
                if act(step):
                    journal.finish_step(step.plan_id, step.step_id, DONE,
                                        "replayed on recovery")
                    replayed += 1
                    verified += 1
                    continue
            except Exception as exc:
                _LOGGER.debug("journal.recover: act raised for %s/%s: %s",
                              step.plan_id, step.step_id, exc)

        journal.finish_step(step.plan_id, step.step_id, NEEDS_REPLAY,
                            "unverified after restart")
        needs_replay += 1

    return RecoveryReport(
        verified=verified, needs_replay=needs_replay,
        replayed=replayed, checked=len(stuck),
    )
