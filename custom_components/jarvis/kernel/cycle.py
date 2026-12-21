"""Unified cognitive cycle (roadmap Phase J — Cognitive OS).

Today JARVIS runs several parallel, ad-hoc loops (observer, cognitive_core,
proactive, goals), each perceiving / deciding / acting on its own cadence. Phase
J introduces one explicit, instrumented cognitive cycle —
perceive → interpret → decide → act → reflect — that a subsystem ticks through,
so there is a single named sequence with one correlation id per pass and a
reconstructable trace of what each step did.

Phase J lands this primitive **pure**: a :class:`CognitiveCycle` sequences
injected, named steps over a shared mutable context and records a
:class:`CycleTrace` of each step's outcome. Nothing live runs through it yet
(a subsystem runs a cycle alongside its own loop in J2/shadow, parity in J3,
enforce in J4). No Home Assistant import — steps are injected callables — so it
is deterministic and unit-testable, and a failing step is recorded, never raised
into the caller.
"""
from __future__ import annotations

import asyncio
from collections import deque
import copy
import inspect
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from . import correlation as _correlation

_LOGGER = logging.getLogger(__name__)

# Versioned CognitiveContext schema (#M4).
CONTEXT_SCHEMA_VERSION = 1

# The canonical phases of one cognitive pass, in order.
PERCEIVE = "perceive"
INTERPRET = "interpret"
DECIDE = "decide"
ACT = "act"
REFLECT = "reflect"
PHASES: Tuple[str, ...] = (PERCEIVE, INTERPRET, DECIDE, ACT, REFLECT)

# What to do when a step raises: record it and keep going, or halt the pass.
ON_ERROR_CONTINUE = "continue"
ON_ERROR_STOP = "stop"

_CONTEXT_FIELDS: Tuple[str, ...] = (
    "world_state",
    "beliefs",
    "uncertainty",
    "situation",
    "attention",
    "working_memory",
    "identity",
    "intent",
    "plan",
    "authority",
    "autonomy",
    "execution",
    "verification",
    "outcome",
)


@dataclass
class CognitiveContext:
    """Single versioned canonical context shared across every phase of one
    cognitive cycle (#M4). Consumers read canonical fields rather than
    reconstructing hidden state independently."""

    cycle_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    schema_version: int = CONTEXT_SCHEMA_VERSION
    started_ts: float = 0.0
    world_state: Dict[str, Any] = field(default_factory=dict)
    beliefs: Dict[str, Any] = field(default_factory=dict)
    uncertainty: Dict[str, Any] = field(default_factory=dict)
    situation: Dict[str, Any] = field(default_factory=dict)
    attention: Dict[str, Any] = field(default_factory=dict)
    working_memory: Dict[str, Any] = field(default_factory=dict)
    identity: Dict[str, Any] = field(default_factory=dict)
    intent: Dict[str, Any] = field(default_factory=dict)
    plan: List[Dict[str, Any]] = field(default_factory=list)
    authority: Dict[str, Any] = field(default_factory=dict)
    autonomy: Dict[str, Any] = field(default_factory=dict)
    execution: Dict[str, Any] = field(default_factory=dict)
    verification: Dict[str, Any] = field(default_factory=dict)
    outcome: Dict[str, Any] = field(default_factory=dict)
    faults: List[Dict[str, Any]] = field(default_factory=list)
    cancelled: bool = False

    def snapshot_fields(self) -> Dict[str, Any]:
        """Deep-copy canonical domain fields so a failing non-critical step
        cannot leave partial mutations behind."""
        snap: Dict[str, Any] = {}
        for k in _CONTEXT_FIELDS:
            val = getattr(self, k)
            try:
                snap[k] = copy.deepcopy(val)
            except Exception:
                snap[k] = list(val) if isinstance(val, list) else (dict(val) if isinstance(val, dict) else val)
        return snap

    def restore_fields(self, snap: Mapping[str, Any]) -> None:
        for k in _CONTEXT_FIELDS:
            if k in snap:
                val = snap[k]
                try:
                    setattr(self, k, copy.deepcopy(val))
                except Exception:
                    setattr(self, k, list(val) if isinstance(val, list) else (dict(val) if isinstance(val, dict) else val))

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "cycle_id": self.cycle_id,
            "schema_version": self.schema_version,
            "started_ts": self.started_ts,
            "cancelled": self.cancelled,
            "faults": [dict(f) for f in self.faults],
        }
        for k in _CONTEXT_FIELDS:
            val = getattr(self, k)
            try:
                out[k] = copy.deepcopy(val)
            except Exception:
                out[k] = list(val) if isinstance(val, list) else (dict(val) if isinstance(val, dict) else val)
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "CognitiveContext":
        if not isinstance(data, Mapping):
            return cls()
        try:
            schema_version = int(data.get("schema_version") or CONTEXT_SCHEMA_VERSION)
        except (TypeError, ValueError):
            schema_version = CONTEXT_SCHEMA_VERSION
        try:
            started_ts = float(data.get("started_ts") or 0.0)
        except (TypeError, ValueError):
            started_ts = 0.0
        kwargs: Dict[str, Any] = {
            "cycle_id": str(data.get("cycle_id") or uuid.uuid4().hex),
            "schema_version": schema_version,
            "started_ts": started_ts,
            "cancelled": bool(data.get("cancelled", False)),
            "faults": [copy.deepcopy(dict(f)) for f in (data.get("faults") or []) if isinstance(f, Mapping)],
        }
        for k in _CONTEXT_FIELDS:
            val = data.get(k)
            if k == "plan":
                kwargs[k] = [copy.deepcopy(dict(p)) for p in val if isinstance(p, Mapping)] if isinstance(val, list) else []
            else:
                kwargs[k] = copy.deepcopy(dict(val)) if isinstance(val, Mapping) else {}
        return cls(**kwargs)


@dataclass(frozen=True)
class CycleBudget:
    """Bounded time and step budget for one cognitive cycle pass (#M4)."""

    max_total_ms: float = 5000.0
    max_step_ms: float = 2000.0
    max_steps: int = 32


@dataclass(frozen=True)
class StepResult:
    """Outcome of one step within a cycle pass."""

    name: str
    ok: bool
    detail: str = ""
    duration_ms: float = 0.0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "duration_ms": self.duration_ms,
        }


@dataclass(frozen=True)
class CycleTrace:
    """The reconstructable record of one cognitive pass."""

    cycle_id: str
    started_ts: float
    steps: Tuple[StepResult, ...] = ()

    @property
    def ok(self) -> bool:
        """True when every step that ran succeeded."""
        return all(s.ok for s in self.steps)

    @property
    def failed(self) -> List[StepResult]:
        return [s for s in self.steps if not s.ok]

    @property
    def names(self) -> List[str]:
        return [s.name for s in self.steps]

    def to_dict(self) -> dict:
        return {
            "cycle_id": self.cycle_id,
            "started_ts": self.started_ts,
            "ok": self.ok,
            "steps": [s.to_dict() for s in self.steps],
        }


@dataclass(frozen=True)
class CycleResult:
    """Paired trace + canonical context produced by a cycle pass (#M4)."""

    trace: CycleTrace
    context: CognitiveContext

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cycle_id": self.trace.cycle_id,
            "trace": self.trace.to_dict(),
            "context": self.context.to_dict(),
        }


class CycleJournal:
    """Bounded, thread-safe journal of completed cognitive cycles so any
    representative cycle can be reconstructed from trace + context (#M4)."""

    def __init__(self, *, capacity: int = 100, path: Optional[str] = None) -> None:
        self._capacity = max(1, int(capacity))
        self._path = path
        self._lock = threading.Lock()
        self._entries: deque = deque(maxlen=self._capacity)
        if path and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    for item in raw[-self._capacity:]:
                        if isinstance(item, dict) and item.get("cycle_id"):
                            self._entries.append(item)
            except Exception as exc:
                _LOGGER.debug("cycle journal load failed: %s", exc)

    def record(self, result: CycleResult) -> Dict[str, Any]:
        entry = result.to_dict()
        with self._lock:
            self._entries.append(entry)
            if self._path:
                try:
                    os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
                    tmp = f"{self._path}.tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(list(self._entries), f, default=str)
                    os.replace(tmp, self._path)
                except Exception as exc:
                    _LOGGER.debug("cycle journal persist failed: %s", exc)
        return entry

    def reconstruct(self, cycle_id: str) -> Optional[Dict[str, Any]]:
        """Reconstruct a journaled cycle entry by ``cycle_id`` (with parsed
        ``CognitiveContext`` attached under ``"parsed_context"``)."""
        with self._lock:
            for item in reversed(self._entries):
                if item.get("cycle_id") == cycle_id:
                    rebuilt = copy.deepcopy(item)
                    rebuilt["parsed_context"] = CognitiveContext.from_dict(item.get("context") or {})
                    return rebuilt
        return None

    def recent(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(x) for x in list(self._entries)[-max(1, int(limit)):]]


@dataclass(frozen=True)
class CycleStep:
    """A named step: ``fn(context)`` runs the step, may read/mutate the context."""

    name: str
    fn: Callable[[Any], Any]
    critical: bool = False


class CognitiveCycle:
    """An ordered sequence of named steps run as one instrumented pass.

    ``tick(context)`` runs each step in order over a shared mutable context dict,
    stamping a fresh ``cycle_id`` (the pass's correlation id) into it, and returns
    a :class:`CycleTrace`. ``run_context(ctx)`` / ``run_context_async(ctx)`` run
    over a typed, versioned :class:`CognitiveContext` under
    :func:`kernel.correlation.scope`, enforcing cancellation, time/step budgets,
    fault rollback for non-critical steps, and optional :class:`CycleJournal`
    persistence (#M4). Never raises.
    """

    def __init__(
        self,
        steps: Iterable[CycleStep],
        *,
        on_error: str = ON_ERROR_CONTINUE,
        now: Optional[Callable[[], float]] = None,
    ) -> None:
        self._steps: List[CycleStep] = [s for s in steps if isinstance(s, CycleStep)]
        self._on_error = on_error if on_error in (ON_ERROR_CONTINUE, ON_ERROR_STOP) else ON_ERROR_CONTINUE
        self._now = now or time.time

    @property
    def step_names(self) -> List[str]:
        return [s.name for s in self._steps]

    def tick(self, context: Optional[Mapping[str, Any]] = None, *, cycle_id: Optional[str] = None) -> CycleTrace:
        ctx: Dict[str, Any] = dict(context or {})
        cid = str(cycle_id or ctx.get("cycle_id") or uuid.uuid4().hex)
        ctx["cycle_id"] = cid
        started = float(self._now())
        results: List[StepResult] = []
        with _correlation.scope(cid):
            for step in self._steps:
                t0 = self._now()
                try:
                    step.fn(ctx)
                    ok, detail = True, ""
                except Exception as exc:
                    ok, detail = False, f"{type(exc).__name__}: {exc}"
                    _LOGGER.debug("cognitive cycle: step %r failed: %s", step.name, exc)
                duration_ms = round((float(self._now()) - float(t0)) * 1000.0, 3)
                results.append(StepResult(step.name, ok, detail, duration_ms))
                if not ok and (self._on_error == ON_ERROR_STOP or step.critical):
                    break
        return CycleTrace(cycle_id=cid, started_ts=started, steps=tuple(results))

    def _check_step_guards(
        self,
        idx: int,
        step: CycleStep,
        started: float,
        lim: CycleBudget,
        cancel_event: Optional[Any],
        context: CognitiveContext,
    ) -> Optional[StepResult]:
        if cancel_event is not None and callable(getattr(cancel_event, "is_set", None)) and cancel_event.is_set():
            context.cancelled = True
            return StepResult(step.name, False, "cancelled", 0.0)
        if idx >= lim.max_steps:
            context.faults.append({"step": step.name, "error": "step_budget_exceeded", "critical": False})
            return StepResult(step.name, False, "step_budget_exceeded", 0.0)
        elapsed_ms = (float(self._now()) - started) * 1000.0
        if elapsed_ms > lim.max_total_ms:
            context.faults.append({"step": step.name, "error": "time_budget_exceeded", "critical": False})
            return StepResult(step.name, False, "time_budget_exceeded", 0.0)
        return None

    def run_context(
        self,
        ctx: Optional[CognitiveContext] = None,
        *,
        budget: Optional[CycleBudget] = None,
        cancel_event: Optional[Any] = None,
        journal: Optional[CycleJournal] = None,
    ) -> CycleResult:
        """Run steps synchronously over a canonical :class:`CognitiveContext`."""
        context = ctx if isinstance(ctx, CognitiveContext) else CognitiveContext()
        started = float(self._now())
        if not context.started_ts:
            context.started_ts = started
        lim = budget or CycleBudget()
        results: List[StepResult] = []
        with _correlation.scope(context.cycle_id):
            for idx, step in enumerate(self._steps):
                guard_res = self._check_step_guards(idx, step, started, lim, cancel_event, context)
                if guard_res is not None:
                    results.append(guard_res)
                    break
                snap = context.snapshot_fields()
                t0 = self._now()
                try:
                    step.fn(context)
                    ok, detail = True, ""
                except Exception as exc:
                    context.restore_fields(snap)
                    ok, detail = False, f"{type(exc).__name__}: {exc}"
                    context.faults.append({"step": step.name, "error": detail, "critical": bool(step.critical)})
                    _LOGGER.debug("cognitive cycle: step %r failed (rolled back): %s", step.name, exc)
                duration_ms = round((float(self._now()) - float(t0)) * 1000.0, 3)
                if ok and lim.max_step_ms > 0 and duration_ms > lim.max_step_ms:
                    ok, detail = False, "step_time_budget_exceeded"
                    context.faults.append({"step": step.name, "error": detail, "critical": bool(step.critical)})
                results.append(StepResult(step.name, ok, detail, duration_ms))
                if not ok and (self._on_error == ON_ERROR_STOP or step.critical):
                    break
        trace = CycleTrace(cycle_id=context.cycle_id, started_ts=started, steps=tuple(results))
        res = CycleResult(trace=trace, context=context)
        if journal is not None:
            journal.record(res)
        return res

    async def run_context_async(
        self,
        ctx: Optional[CognitiveContext] = None,
        *,
        budget: Optional[CycleBudget] = None,
        cancel_event: Optional[Any] = None,
        journal: Optional[CycleJournal] = None,
    ) -> CycleResult:
        """Run sync or async steps over a canonical :class:`CognitiveContext`."""
        context = ctx if isinstance(ctx, CognitiveContext) else CognitiveContext()
        started = float(self._now())
        if not context.started_ts:
            context.started_ts = started
        lim = budget or CycleBudget()
        results: List[StepResult] = []
        with _correlation.scope(context.cycle_id):
            for idx, step in enumerate(self._steps):
                guard_res = self._check_step_guards(idx, step, started, lim, cancel_event, context)
                if guard_res is not None:
                    results.append(guard_res)
                    break
                snap = context.snapshot_fields()
                t0 = self._now()
                try:
                    rv = step.fn(context)
                    if inspect.isawaitable(rv):
                        if lim.max_step_ms > 0:
                            await asyncio.wait_for(rv, timeout=lim.max_step_ms / 1000.0)
                        else:
                            await rv
                    ok, detail = True, ""
                except asyncio.TimeoutError:
                    context.restore_fields(snap)
                    ok, detail = False, "step_time_budget_exceeded"
                    context.faults.append({"step": step.name, "error": detail, "critical": bool(step.critical)})
                    _LOGGER.debug("cognitive cycle: async step %r exceeded max_step_ms", step.name)
                except Exception as exc:
                    context.restore_fields(snap)
                    ok, detail = False, f"{type(exc).__name__}: {exc}"
                    context.faults.append({"step": step.name, "error": detail, "critical": bool(step.critical)})
                    _LOGGER.debug("cognitive cycle: async step %r failed (rolled back): %s", step.name, exc)
                duration_ms = round((float(self._now()) - float(t0)) * 1000.0, 3)
                if ok and lim.max_step_ms > 0 and duration_ms > lim.max_step_ms:
                    ok, detail = False, "step_time_budget_exceeded"
                    context.faults.append({"step": step.name, "error": detail, "critical": bool(step.critical)})
                results.append(StepResult(step.name, ok, detail, duration_ms))
                if not ok and (self._on_error == ON_ERROR_STOP or step.critical):
                    break
        trace = CycleTrace(cycle_id=context.cycle_id, started_ts=started, steps=tuple(results))
        res = CycleResult(trace=trace, context=context)
        if journal is not None:
            if getattr(journal, "_path", None):
                await asyncio.to_thread(journal.record, res)
            else:
                journal.record(res)
        return res


def standard_cycle(
    handlers: Mapping[str, Optional[Callable[[Any], Any]]],
    **kwargs: Any,
) -> CognitiveCycle:
    """Build a cycle over the canonical :data:`PHASES` from a ``{phase: fn}`` map.

    Phases absent from the map (or mapped to a falsy handler) are skipped, so a
    caller can provide only the stages it implements while keeping canonical
    order. Extra ``kwargs`` pass through to :class:`CognitiveCycle`.
    """
    steps = [CycleStep(p, handlers[p]) for p in PHASES if handlers.get(p)]
    return CognitiveCycle(steps, **kwargs)
