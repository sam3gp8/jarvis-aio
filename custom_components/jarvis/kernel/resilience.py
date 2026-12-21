"""Resilient compute federation (roadmap Phase Z) — pure policy primitive.

Graceful degradation and optional *federation* of compute: local-first,
cloud-optional, offline-safe. This is explicitly **NOT "distributed JARVIS."**
The canonical identity, state, authority, agency, world-model and journal MUST
remain under the Home Assistant integration's control; external compute is
disposable. The primitive encodes that boundary **structurally**: a tier that
holds canonical state can never be an *offload* target (the brain stays home),
and the chooser is local-first and fail-safe — an all-unhealthy fleet falls back
to the local/canonical tier rather than raising.

Pure: no Home Assistant import, no I/O, no clock — the tiers and their health are
injected, and every function is a total, deterministic derivation. The live binder
is ``connectivity`` (Phase Z shadow): at each breaker transition (cloud reachable
↔ not) it folds the real breaker health into this model and logs the would-be tier
policy, observe-only — the breaker's own CLOSED/OPEN verdict is unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

# Compute tiers, in local-first preference order.
LOCAL = "local"     # on-box / HAOS-local compute (the canonical home of the brain)
EDGE = "edge"       # same-LAN helper — disposable
CLOUD = "cloud"     # off-site — disposable
KINDS = (LOCAL, EDGE, CLOUD)
_RANK = {LOCAL: 0, EDGE: 1, CLOUD: 2}

# Health of a tier.
HEALTHY = "healthy"
DEGRADED = "degraded"   # reachable but slow/impaired
DOWN = "down"
_HEALTH = (HEALTHY, DEGRADED, DOWN)


def _norm(value, allowed, default):
    v = str(value or "").strip().lower()
    return v if v in allowed else default


def _nonneg(x) -> float:
    try:
        f = float(x)
        return f if f >= 0.0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _clamp01(x) -> float:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if f < 0.0 else 1.0 if f > 1.0 else f


@dataclass(frozen=True)
class Tier:
    """One compute tier, with its health. ``canonical`` marks a tier that holds
    JARVIS's canonical state — it must stay under the HA integration and can never
    be an offload target. Values are coerced so a malformed tier is still total."""

    name: str
    kind: str = LOCAL
    health: str = HEALTHY
    latency_ms: float = 0.0
    quality: float = 1.0       # 0..1 capability of this tier
    canonical: bool = False

    def __post_init__(self):
        object.__setattr__(self, "name", str(self.name or "").strip())
        object.__setattr__(self, "kind", _norm(self.kind, KINDS, LOCAL))
        object.__setattr__(self, "health", _norm(self.health, _HEALTH, HEALTHY))
        object.__setattr__(self, "latency_ms", _nonneg(self.latency_ms))
        object.__setattr__(self, "quality", _clamp01(self.quality))
        object.__setattr__(self, "canonical", bool(self.canonical))

    @property
    def usable(self) -> bool:
        """Reachable enough to run work (healthy or merely degraded)."""
        return self.health in (HEALTHY, DEGRADED)

    @property
    def is_local(self) -> bool:
        return self.kind == LOCAL

    def to_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "health": self.health,
                "latency_ms": self.latency_ms, "quality": self.quality,
                "canonical": self.canonical}


def can_offload(tier: Optional[Tier]) -> bool:
    """Whether work may be offloaded TO this tier. A canonical-state tier never
    can — the canonical brain stays under the HA integration (the HAOS boundary);
    only a disposable EDGE/CLOUD tier is an offload target. Total; never raises."""
    return bool(tier) and (not tier.canonical) and tier.kind in (EDGE, CLOUD)


def _sort_key(t: Tier):
    # Local-first (lower _RANK), then healthy before degraded, then lower latency,
    # then higher quality — deterministic and total.
    return (_RANK.get(t.kind, 99),
            0 if t.health == HEALTHY else 1,
            t.latency_ms,
            -t.quality)


def choose(tiers, *, need_quality: float = 0.0,
           prefer_local: bool = True) -> Optional[Tier]:
    """Pick the tier to run on. Among usable tiers meeting ``need_quality``,
    prefer LOCAL then EDGE then CLOUD (tie-broken by health, then latency, then
    quality). **Fail-safe:** if none is usable, fall back to a canonical or local
    tier if one exists (so the brain keeps running at home even unhealthy), else
    the first tier given, else None. ``prefer_local=False`` ranks purely by
    health/latency/quality (still fail-safe to local). Never raises."""
    ts = [t for t in (tiers or []) if isinstance(t, Tier)]
    if not ts:
        return None
    need = _clamp01(need_quality)
    eligible = [t for t in ts if t.usable and t.quality >= need]
    if eligible:
        if prefer_local:
            return sorted(eligible, key=_sort_key)[0]
        return sorted(eligible, key=lambda t: (0 if t.health == HEALTHY else 1,
                                               t.latency_ms, -t.quality))[0]
    # Fail-safe: keep the brain home even when nothing is "usable".
    for t in ts:
        if t.canonical:
            return t
    for t in ts:
        if t.is_local:
            return t
    return ts[0]


def degrade_order(tiers) -> List[Tier]:
    """The order to try when the current tier goes down: every usable tier,
    local-first then by latency. A canonical/local tier is always included so a
    degradation path always terminates at home. Never raises."""
    ts = [t for t in (tiers or []) if isinstance(t, Tier) and t.usable]
    return sorted(ts, key=_sort_key)


def offload_candidates(tiers, *, min_quality: float = 0.0) -> List[Tier]:
    """Usable, offloadable (disposable EDGE/CLOUD) tiers meeting ``min_quality``,
    best first. Canonical tiers are never candidates. Never raises."""
    need = _clamp01(min_quality)
    ts = [t for t in (tiers or [])
          if isinstance(t, Tier) and t.usable and can_offload(t) and t.quality >= need]
    return sorted(ts, key=_sort_key)


def is_offline_safe(tiers) -> bool:
    """True when JARVIS can keep operating with the network down — i.e. at least
    one usable LOCAL or canonical tier exists. Never raises."""
    return any(isinstance(t, Tier) and t.usable and (t.is_local or t.canonical)
               for t in (tiers or []))


def summarize(tiers) -> dict:
    """A compact roll-up for logging/diagnostics. Never raises."""
    ts = [t for t in (tiers or []) if isinstance(t, Tier)]
    chosen = choose(ts)
    return {
        "tiers": len(ts),
        "usable": sum(1 for t in ts if t.usable),
        "down": sum(1 for t in ts if t.health == DOWN),
        "offline_safe": is_offline_safe(ts),
        "chosen": chosen.name if chosen else None,
        "offload_targets": [t.name for t in offload_candidates(ts)],
    }


def canonical_integrity(tiers) -> bool:
    """True when JARVIS's canonical state is safely home: at least one canonical
    tier exists and NO canonical tier is an offload target. This is why an external
    compute outage can never lose canonical goals, permissions or journal state —
    the canonical tier never held disposable-only, and nothing offloads to it.
    Never raises."""
    ts = [t for t in (tiers or []) if isinstance(t, Tier)]
    canonicals = [t for t in ts if t.canonical]
    if not canonicals:
        return False
    return all(not can_offload(t) for t in canonicals)


# ── M10 — Resilient local/remote compute (roadmap MCU-GCR-001) ─────────────────
# The tier layer above picks WHERE to run. M10 adds the TASK-CLASS layer: which
# compute MODE serves each class of work, a local-first fallback chain per class,
# bounded timeout/retry budgets, bounded work-queue admission, and a correlation/
# idempotency ticket that survives a provider handover so a recovered provider
# never double-acts. Every function below is pure, total, deterministic and
# never-raising — the live binders are `connectivity` (breaker health → mode
# health, observe-only shadow) and `llm_provider` (the Ollama concurrency gate and
# bounded 503 backoff). Nothing here authorizes anything: an actuating task's
# resolution always carries ``authority_required=True`` and this module exposes no
# "authorized" verdict — the caller's authority/privacy gate still runs, in every
# mode, including a fully-offline deterministic fallback.

# Compute modes, local-first. DETERMINISTIC is model-free on-box operation (the
# intent/rule engine, cached world-state) — the floor that must survive every
# outage. LOCAL_MODEL is on-box inference (Ollama); CLOUD_MODEL is off-site.
DETERMINISTIC = "deterministic"
LOCAL_MODEL = "local_model"
CLOUD_MODEL = "cloud_model"
MODES = (DETERMINISTIC, LOCAL_MODEL, CLOUD_MODEL)

# Risk classes (graver → fewer retries, never auto-skip the gate). Mirrors
# authority's SAFE / SENSITIVE / SECURITY spirit.
RISK_SAFE = "safe"
RISK_SENSITIVE = "sensitive"
RISK_SECURITY = "security"
_RISKS = (RISK_SAFE, RISK_SENSITIVE, RISK_SECURITY)

# Task classes, most-critical first.
SAFETY = "safety"                   # hazard/intrusion alerting — must never need an LLM
DEVICE_CONTROL = "device_control"   # actuate an entity
CONVERSATION = "conversation"       # answer a turn
PROACTIVE = "proactive"             # unprompted suggestion
VISION = "vision"                   # camera scene understanding
RESEARCH = "research"               # web-grounded investigation
TASK_CLASSES = (SAFETY, DEVICE_CONTROL, CONVERSATION, PROACTIVE, VISION, RESEARCH)


@dataclass(frozen=True)
class TaskClassSpec:
    """Policy for one task class: its risk, its local-first fallback chain of
    compute modes (most-preferred first), whether serving it actuates and so
    requires the authority/privacy gate, and whether it has a deterministic floor
    that survives a full offline. Values are coerced so a malformed spec is total."""

    name: str
    risk: str = RISK_SAFE
    fallback: tuple = (DETERMINISTIC,)
    authority_required: bool = False

    def __post_init__(self):
        object.__setattr__(self, "name", str(self.name or "").strip())
        object.__setattr__(self, "risk", _norm(self.risk, _RISKS, RISK_SAFE))
        chain = tuple(m for m in (self.fallback or ()) if m in MODES)
        object.__setattr__(self, "fallback", chain or (DETERMINISTIC,))
        object.__setattr__(self, "authority_required", bool(self.authority_required))

    @property
    def offline_floor(self) -> bool:
        """True when a full offline (only DETERMINISTIC up) still serves this class."""
        return DETERMINISTIC in self.fallback


# The capability matrix. SAFETY never depends on an LLM (architecture rule 5):
# its only mode is DETERMINISTIC, so a hazard/intrusion alert fires with every
# provider down. Device control falls local-first deterministic → local model →
# cloud. Conversation prefers a model but still answers (degraded) deterministically
# offline. Proactive/vision need a model and go honestly quiet offline. Research
# needs the cloud (web grounding) and is honestly offline-unavailable.
CAPABILITY_MATRIX = {
    SAFETY: TaskClassSpec(SAFETY, RISK_SECURITY, (DETERMINISTIC,), authority_required=True),
    DEVICE_CONTROL: TaskClassSpec(
        DEVICE_CONTROL, RISK_SENSITIVE,
        (DETERMINISTIC, LOCAL_MODEL, CLOUD_MODEL), authority_required=True),
    CONVERSATION: TaskClassSpec(
        CONVERSATION, RISK_SAFE,
        (LOCAL_MODEL, CLOUD_MODEL, DETERMINISTIC), authority_required=False),
    PROACTIVE: TaskClassSpec(
        PROACTIVE, RISK_SAFE, (LOCAL_MODEL, CLOUD_MODEL), authority_required=False),
    VISION: TaskClassSpec(
        VISION, RISK_SAFE, (LOCAL_MODEL, CLOUD_MODEL), authority_required=False),
    RESEARCH: TaskClassSpec(
        RESEARCH, RISK_SAFE, (CLOUD_MODEL,), authority_required=False),
}


def spec_for(task_class) -> TaskClassSpec:
    """The spec for a task class; an unknown class is treated as CONVERSATION
    (served best-effort, no actuation). Never raises."""
    return CAPABILITY_MATRIX.get(
        _norm(task_class, TASK_CLASSES, CONVERSATION), CAPABILITY_MATRIX[CONVERSATION])


def _mode_up(mode: str, mode_health) -> bool:
    """Whether a compute mode is usable (healthy or degraded). DETERMINISTIC is the
    on-box floor: usable unless the caller explicitly marks it DOWN (i.e. HA itself
    is down). Any other mode defaults DOWN when unspecified — fail-safe. Total."""
    mh = mode_health if isinstance(mode_health, dict) else {}
    default = HEALTHY if mode == DETERMINISTIC else DOWN
    return _norm(mh.get(mode), _HEALTH, default) in (HEALTHY, DEGRADED)


@dataclass(frozen=True)
class ComputeResolution:
    """How a task class is served given the live mode health. ``mode`` is None only
    when the class is offline-unavailable. ``degraded`` means served, but not by the
    most-preferred mode (or the chosen mode is itself degraded). ``authority_required``
    always reflects the class policy — the caller's gate runs regardless of mode."""

    task_class: str
    mode: Optional[str]
    available: bool
    degraded: bool
    offline_unavailable: bool
    authority_required: bool
    reason: str
    considered: tuple = ()

    def to_dict(self) -> dict:
        return {"task_class": self.task_class, "mode": self.mode,
                "available": self.available, "degraded": self.degraded,
                "offline_unavailable": self.offline_unavailable,
                "authority_required": self.authority_required, "reason": self.reason}


def resolve_task(task_class, mode_health=None) -> ComputeResolution:
    """Pick the compute mode to serve ``task_class`` given which modes are up, by
    walking the class's local-first fallback chain. If no mode in the chain is up,
    the class is offline-unavailable (``available=False``, ``mode=None``) — stated
    honestly, never silently degraded. ``authority_required`` is carried through so
    a local/deterministic fallback can never bypass the authority/privacy gate.
    Never raises."""
    spec = spec_for(task_class)
    mh = mode_health if isinstance(mode_health, dict) else {}
    for i, mode in enumerate(spec.fallback):
        if _mode_up(mode, mh):
            degraded = i > 0 or _norm(mh.get(mode), _HEALTH,
                                      HEALTHY if mode == DETERMINISTIC else DOWN) == DEGRADED
            why = ("preferred mode available" if not degraded
                   else f"fell back to {mode} (preferred mode(s) unavailable/degraded)")
            return ComputeResolution(
                spec.name, mode, available=True, degraded=degraded,
                offline_unavailable=False, authority_required=spec.authority_required,
                reason=why, considered=spec.fallback)
    return ComputeResolution(
        spec.name, None, available=False, degraded=False, offline_unavailable=True,
        authority_required=spec.authority_required,
        reason="no compute mode in the fallback chain is available",
        considered=spec.fallback)


def offline_envelope(mode_health=None) -> dict:
    """Which task classes are served, and by which mode, given the live mode health
    — the honest offline-capability envelope. Keyed by task class, each value is the
    class's ``ComputeResolution.to_dict()``. Used by the connectivity shadow and the
    docs so README/LOCAL_PARITY claims match tested behaviour. Never raises."""
    env = {tc: resolve_task(tc, mode_health).to_dict() for tc in TASK_CLASSES}
    env["available"] = [tc for tc in TASK_CLASSES if env[tc]["available"]]
    env["unavailable"] = [tc for tc in TASK_CLASSES if not env[tc]["available"]]
    return env


def _nonneg_int(x) -> int:
    try:
        n = int(x)
        return n if n >= 0 else 0
    except (TypeError, ValueError):
        return 0


@dataclass(frozen=True)
class Budget:
    """A bounded timeout/retry budget for one attempt-with-retries. ``timeout_ms`` is
    per attempt; ``max_retries`` additional tries after the first; ``max_total_ms`` a
    hard ceiling across all attempts and the (constant, = timeout) backoff between
    them. ``plan()`` is finite and its cumulative time never exceeds ``max_total_ms``
    — attempts that would overrun the ceiling are dropped, so retries are always
    bounded. Values are coerced so a malformed budget is total."""

    timeout_ms: float = 0.0
    max_retries: int = 0
    max_total_ms: float = 0.0

    def __post_init__(self):
        object.__setattr__(self, "timeout_ms", _nonneg(self.timeout_ms))
        object.__setattr__(self, "max_retries", _nonneg_int(self.max_retries))
        object.__setattr__(self, "max_total_ms", _nonneg(self.max_total_ms))

    @property
    def max_attempts(self) -> int:
        return self.max_retries + 1

    def plan(self) -> List[dict]:
        """The bounded attempt schedule: a list of ``{attempt, start_ms, end_ms}``
        with a constant backoff equal to the per-attempt timeout, truncated at
        ``max_total_ms`` (when set > 0). Deterministic; cumulative end never exceeds
        the ceiling. Never raises."""
        out: List[dict] = []
        cursor = 0.0
        for i in range(self.max_attempts):
            start = cursor if i == 0 else cursor + self.timeout_ms  # constant backoff
            end = start + self.timeout_ms
            if self.max_total_ms and end > self.max_total_ms and out:
                break  # this retry would overrun the ceiling — drop it (bounded)
            out.append({"attempt": i, "start_ms": start, "end_ms": end})
            cursor = end
        return out

    def total_budget_ms(self) -> float:
        p = self.plan()
        return p[-1]["end_ms"] if p else 0.0


# Per-class budgets. SAFETY never retries (fail toward protection fast); research
# gets the most patience. Each ceiling is wide enough for every planned attempt.
BUDGETS = {
    SAFETY: Budget(1500.0, 0, 1500.0),
    DEVICE_CONTROL: Budget(4000.0, 1, 12000.0),
    CONVERSATION: Budget(8000.0, 1, 24000.0),
    PROACTIVE: Budget(6000.0, 1, 18000.0),
    VISION: Budget(10000.0, 1, 30000.0),
    RESEARCH: Budget(15000.0, 2, 90000.0),
}


def budget_for(task_class) -> Budget:
    """The bounded budget for a task class; unknown → the CONVERSATION budget."""
    return BUDGETS.get(_norm(task_class, TASK_CLASSES, CONVERSATION), BUDGETS[CONVERSATION])


# Bounded work-queue admission (camera/audio workload must not grow unbounded).
REJECT_NEW = "reject_new"       # overflow drops the arriving item
DROP_OLDEST = "drop_oldest"     # overflow evicts the oldest queued item
_QUEUE_POLICIES = (REJECT_NEW, DROP_OLDEST)


@dataclass(frozen=True)
class QueueAdmission:
    accept: bool
    evict_oldest: bool
    reason: str


def admit(depth, capacity, policy: str = REJECT_NEW) -> QueueAdmission:
    """Admission control for a bounded work queue. With ``depth`` items already
    queued and a ``capacity`` bound, decide whether to accept an arriving item.
    Under overload, ``reject_new`` drops the arrival and ``drop_oldest`` accepts it
    while evicting one older item — either way the live depth never exceeds
    ``capacity``. Total; never raises."""
    d = _nonneg_int(depth)
    cap = _nonneg_int(capacity)
    pol = policy if policy in _QUEUE_POLICIES else REJECT_NEW
    if cap <= 0:
        return QueueAdmission(False, False, "queue disabled (capacity 0)")
    if d < cap:
        return QueueAdmission(True, False, "within capacity")
    if pol == DROP_OLDEST:
        return QueueAdmission(True, True, "overload: accepted, evicting oldest")
    return QueueAdmission(False, False, "overload: rejected (queue full)")


@dataclass(frozen=True)
class HandoffTicket:
    """Carries one task across a provider handover. ``correlation_id`` ties every
    attempt to one cycle; ``idempotency_key`` makes a recovered provider's late
    result a no-op once the task is settled. Immutable — transitions return a new
    ticket. Values coerced so a malformed ticket is total."""

    correlation_id: str
    idempotency_key: str
    task_class: str = CONVERSATION
    mode: Optional[str] = None
    attempt: int = 0
    settled: bool = False

    def __post_init__(self):
        object.__setattr__(self, "correlation_id", str(self.correlation_id or "").strip())
        object.__setattr__(self, "idempotency_key", str(self.idempotency_key or "").strip())
        object.__setattr__(self, "task_class",
                           _norm(self.task_class, TASK_CLASSES, CONVERSATION))
        m = self.mode if self.mode in MODES else None
        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "attempt", _nonneg_int(self.attempt))
        object.__setattr__(self, "settled", bool(self.settled))

    def to_dict(self) -> dict:
        return {"correlation_id": self.correlation_id,
                "idempotency_key": self.idempotency_key,
                "task_class": self.task_class, "mode": self.mode,
                "attempt": self.attempt, "settled": self.settled}


def start_handoff(correlation_id, idempotency_key, task_class=CONVERSATION,
                  mode=None) -> HandoffTicket:
    """Open a handoff ticket for a task's first attempt. Never raises."""
    return HandoffTicket(correlation_id, idempotency_key, task_class, mode, attempt=0)


def next_attempt(ticket: HandoffTicket, next_mode=None) -> HandoffTicket:
    """Advance a ticket to the next attempt on another mode, preserving the
    correlation and idempotency keys (so task context survives the handover) and
    incrementing the attempt. A settled ticket is returned unchanged — it must not
    be retried. Never raises."""
    if not isinstance(ticket, HandoffTicket) or ticket.settled:
        return ticket
    return HandoffTicket(ticket.correlation_id, ticket.idempotency_key,
                         ticket.task_class,
                         next_mode if next_mode in MODES else ticket.mode,
                         attempt=ticket.attempt + 1)


def settle(ticket: HandoffTicket) -> HandoffTicket:
    """Mark a ticket settled (its work is done). Never raises."""
    if not isinstance(ticket, HandoffTicket):
        return ticket
    return HandoffTicket(ticket.correlation_id, ticket.idempotency_key,
                         ticket.task_class, ticket.mode, ticket.attempt, settled=True)


def should_execute_on_return(ticket: HandoffTicket, settled_keys=None) -> bool:
    """Whether a provider that has just recovered should run ``ticket``'s work.
    False when the ticket is already settled or its idempotency key is in the set of
    already-settled keys — so a recovered provider never duplicates an actuation that
    a fallback already completed. Total; never raises."""
    if not isinstance(ticket, HandoffTicket) or ticket.settled:
        return False
    keys = settled_keys if settled_keys is not None else ()
    try:
        return ticket.idempotency_key not in set(keys)
    except TypeError:
        return True
