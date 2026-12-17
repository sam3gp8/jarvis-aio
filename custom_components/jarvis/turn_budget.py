"""End-to-end turn latency budget for the agent loop (#725).

A per-request HTTP timeout bounds a single provider call; it does NOT bound a
whole JARVIS turn, which can span a provider retry, a Gemini incomplete-response
retry, and several agent/tool iterations. On a slow cloud turn those stack into a
multi-minute wait for an interactive voice reply.

This module gives the agent loop a configurable OVERALL deadline and records
where a turn's wall-clock went, so a slow turn is both BOUNDED and ATTRIBUTABLE:

  * ``resolve_deadline_s(config, interactive)`` picks the voice vs. long-form
    budget from config (0 = unbounded).
  * ``TurnBudget`` tracks elapsed/remaining time, gates whether a NEW provider
    attempt / retry / iteration may begin, and accumulates per-phase timings.
  * The agent loop and the Gemini provider share the deadline + a phase-timings
    dict through the chat() ``run_state`` — ``attach``/``absorb`` move them
    across the layer boundary without a new parameter on every call site.
  * ``record_turn`` keeps a short ring of recent turns for diagnostics.

The deadline NEVER interrupts an in-flight call — an executor-thread HTTP call
can't be killed safely — so realized wall-clock can exceed the deadline by at
most one in-flight call (itself bounded by the provider HTTP timeout). The
deadline's job is to stop ANOTHER call/retry/iteration from starting.

Pure and HA-free so it is unit-testable in isolation; nothing here imports the
agent, the providers, or Home Assistant. Tests drive time by monkeypatching
``turn_budget.monotonic``.
"""
from __future__ import annotations

import time
from collections import deque
from typing import Any, Optional

# ── Defaults & clamps ────────────────────────────────────────────────────────
# Interactive/voice turns get a shorter default so a runaway cloud turn can't
# leave someone waiting; long-form/background work (proactive follow-ups,
# delegated sub-agents) gets a larger budget. Both are generous enough that a
# normal multi-tool turn is unaffected — they cap the pathological case, not the
# common one. A positive value below MIN is raised to MIN; a value <= 0 means
# "unbounded" (an explicit opt-out), and anything above MAX is clamped down.
CONF_TURN_DEADLINE_VOICE = "llm_turn_deadline_s"
CONF_TURN_DEADLINE_LONGFORM = "llm_turn_deadline_longform_s"

DEFAULT_VOICE_DEADLINE_S = 45.0
DEFAULT_LONGFORM_DEADLINE_S = 180.0
MIN_DEADLINE_S = 5.0
MAX_DEADLINE_S = 900.0

# run_state keys — the shared contract between the agent loop and the providers.
RS_DEADLINE = "turn_deadline_monotonic"   # float | None (None/absent = unbounded)
RS_TIMINGS = "phase_timings"              # dict accumulated by the provider layer

# Recent-turn ring for diagnostics (no entity_ids, no prompts — timings only).
_RECENT: "deque[dict]" = deque(maxlen=20)


def monotonic() -> float:
    """Indirection so tests can drive the clock (monkeypatch this name)."""
    return time.monotonic()


def resolve_deadline_s(config: Optional[dict], interactive: bool) -> float:
    """Overall turn deadline in seconds; ``0.0`` means unbounded.

    ``interactive`` selects the voice key, otherwise the long-form key. Junk or
    a blank value falls back to the default. A positive value below
    ``MIN_DEADLINE_S`` is raised to the floor; ``<= 0`` is unbounded; above
    ``MAX_DEADLINE_S`` is clamped to the ceiling.
    """
    key = CONF_TURN_DEADLINE_VOICE if interactive else CONF_TURN_DEADLINE_LONGFORM
    default = DEFAULT_VOICE_DEADLINE_S if interactive else DEFAULT_LONGFORM_DEADLINE_S
    raw = (config or {}).get(key, default)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raw = default
    try:
        val = float(raw)
    except (TypeError, ValueError):
        val = default
    if val <= 0:
        return 0.0
    return max(MIN_DEADLINE_S, min(val, MAX_DEADLINE_S))


class TurnBudget:
    """One turn's time budget + phase accounting.

    ``total_s <= 0`` means unbounded. All times are monotonic seconds. Create it
    at the top of a turn; call :meth:`attach` before each provider call to expose
    the deadline, :meth:`absorb` after to pull back the provider's phase timings,
    and :meth:`summary` at the end for the log/diagnostic line.
    """

    def __init__(self, total_s: float, *, started: Optional[float] = None) -> None:
        self.total_s = float(total_s) if total_s and total_s > 0 else 0.0
        self._start = started if started is not None else monotonic()
        self.iterations = 0
        self.attempts = 0
        self.timings: dict[str, float] = {}
        self.deadline_hit = False
        self.reason = ""

    # ── time ──────────────────────────────────────────────────────────────
    @property
    def deadline_monotonic(self) -> Optional[float]:
        """Absolute monotonic instant the turn must not start new work past, or
        ``None`` when unbounded."""
        return (self._start + self.total_s) if self.total_s else None

    def elapsed_s(self) -> float:
        return monotonic() - self._start

    def remaining_s(self) -> float:
        if not self.total_s:
            return float("inf")
        return self.total_s - self.elapsed_s()

    def expired(self) -> bool:
        return self.remaining_s() <= 0

    def can_start_attempt(self, reserve_s: float = 0.0) -> bool:
        """Whether a NEW provider attempt / retry / iteration may begin. Unbounded
        budgets always may; otherwise the budget must have more than ``reserve_s``
        left. The first attempt of a turn is made before any time has elapsed, so
        it is never blocked."""
        if not self.total_s:
            return True
        return self.remaining_s() > max(0.0, reserve_s)

    # ── accounting ────────────────────────────────────────────────────────
    def add(self, phase: str, secs: float) -> None:
        self.timings[phase] = self.timings.get(phase, 0.0) + max(0.0, float(secs))

    def note_deadline(self, reason: str) -> None:
        self.deadline_hit = True
        if not self.reason:
            self.reason = reason

    def attach(self, run_state: Optional[dict]) -> None:
        """Expose the deadline + a shared timings dict to the provider layer."""
        if run_state is None:
            return
        run_state[RS_DEADLINE] = self.deadline_monotonic
        run_state.setdefault(RS_TIMINGS, {})

    def absorb(self, run_state: Optional[dict]) -> None:
        """Pull provider-recorded phase timings/attempts out of ``run_state`` and
        reset them, so the next iteration's provider work isn't double-counted."""
        if not run_state:
            return
        t = run_state.get(RS_TIMINGS) or {}
        for key, value in t.items():
            if key == "attempts":
                try:
                    self.attempts += int(value)
                except (TypeError, ValueError):
                    pass
            else:
                try:
                    self.add(key, float(value))
                except (TypeError, ValueError):
                    pass
        run_state[RS_TIMINGS] = {}

    def summary(self) -> dict:
        out: dict[str, Any] = {
            "total_s": round(self.elapsed_s(), 3),
            "deadline_s": self.total_s or 0.0,
            "deadline_hit": self.deadline_hit,
            "iterations": self.iterations,
            "attempts": self.attempts,
            "phases": {k: round(v, 3) for k, v in self.timings.items()},
        }
        if self.reason:
            out["reason"] = self.reason
        return out


# ── provider-side helpers (called from llm_provider.py) ──────────────────────
def deadline_passed(run_state: Optional[dict], now: Optional[float] = None) -> bool:
    """Whether the turn's deadline (if any) has already elapsed. Used by a
    provider to decide whether to start its own in-call retry (e.g. Gemini's
    incomplete-response retry)."""
    if not run_state:
        return False
    deadline = run_state.get(RS_DEADLINE)
    if not deadline:
        return False
    return (now if now is not None else monotonic()) >= deadline


def record_provider_timing(
    run_state: Optional[dict],
    *,
    provider_s: float = 0.0,
    incomplete_retry_s: float = 0.0,
    attempts: int = 0,
) -> None:
    """Accumulate a provider call's timings into ``run_state`` for the agent loop
    to absorb. Best-effort — never raises into the call path."""
    if run_state is None:
        return
    try:
        timings = run_state.setdefault(RS_TIMINGS, {})
        if provider_s:
            timings["provider_s"] = timings.get("provider_s", 0.0) + float(provider_s)
        if incomplete_retry_s:
            timings["incomplete_retry_s"] = (
                timings.get("incomplete_retry_s", 0.0) + float(incomplete_retry_s)
            )
        if attempts:
            timings["attempts"] = timings.get("attempts", 0) + int(attempts)
    except Exception:
        pass


# ── diagnostics ring ─────────────────────────────────────────────────────────
def record_turn(served_by: str, interactive: bool, budget: TurnBudget) -> dict:
    """Append one finished turn's timing record to the recent ring and return it.
    Contains timings only — no prompts, no entity_ids, no credentials."""
    rec: dict[str, Any] = {
        "at": round(time.time(), 1),
        "served_by": served_by,
        "mode": "voice" if interactive else "longform",
    }
    rec.update(budget.summary())
    _RECENT.append(rec)
    return rec


def recent(limit: int = 10) -> list[dict]:
    """The most recent turn-timing records, newest first (for diagnostics)."""
    items = list(_RECENT)
    if limit and limit > 0:
        items = items[-limit:]
    return list(reversed(items))


def reset_recent() -> None:
    """Clear the ring (tests)."""
    _RECENT.clear()
