"""Agency orchestration — hierarchical delegation (kernel Phase O, docs/KERNEL_PLAN.md).

A parent agency may spawn a CHILD agency carrying a strictly NARROWER capability
set, a bounded scope, and a delegation depth, then drive it through a small
lifecycle (pending → active → settled, or failed). The governing invariant —
**no escalation by delegation** — is the authority ``CapabilityToken``'s own rule
(a derived token only ever *intersects* its parent's capabilities), lifted here to
a named, depth-tracked, lifecycle-bearing sub-agent so FRIDAY/HOMER-style
delegation can be reasoned about and bounded.

Pure: no Home Assistant import, no I/O. Reuses ``authority.CapabilityToken`` for
the capability substrate — one source of truth for "what a sub-agent may do" and
its narrowing — and mirrors ``budget.max_delegation_depth`` for chain depth, so
there is no second, drifting notion of either. Observe-only until the owner-gated
``AGENCY_ORCHESTRATION_ENFORCE`` rung, whose fail-safe is the parent acting
directly.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Tuple

from .authority import CapabilityToken

_LOGGER = logging.getLogger(__name__)

# ── lifecycle states (#M6 durable 8-state lifecycle + legacy PENDING alias) ───
REQUESTED = "requested"
APPROVED = "approved"
SPAWNED = "spawned"
PENDING = "pending"       # spawned, not yet started (legacy alias)
ACTIVE = "active"         # running
SETTLED = "settled"       # completed and reconciled
FAILED = "failed"         # abandoned / errored
CANCELLED = "cancelled"   # cancelled directly or via parent cascade
EXPIRED = "expired"       # lease/TTL elapsed

_TERMINAL: FrozenSet[str] = frozenset({SETTLED, FAILED, CANCELLED, EXPIRED})
# legal forward transitions; a terminal state goes nowhere.
_NEXT = {
    REQUESTED: frozenset({APPROVED, FAILED, CANCELLED, EXPIRED}),
    APPROVED: frozenset({SPAWNED, PENDING, ACTIVE, FAILED, CANCELLED, EXPIRED}),
    SPAWNED: frozenset({ACTIVE, FAILED, CANCELLED, EXPIRED}),
    PENDING: frozenset({ACTIVE, FAILED, CANCELLED, EXPIRED}),
    ACTIVE: frozenset({SETTLED, FAILED, CANCELLED, EXPIRED}),
    SETTLED: frozenset(),
    FAILED: frozenset(),
    CANCELLED: frozenset(),
    EXPIRED: frozenset(),
}

RISK_ORDER: Dict[str, int] = {"safe": 0, "sensitive": 1, "security": 2}
DEFAULT_MAX_DEPTH = 3   # mirrors budget.BudgetLimits.max_delegation_depth


@dataclass(frozen=True)
class Agency:
    """A (sub-)agency: who it is, the capability token bounding what it may do, how
    deep in the delegation chain it sits, its scope/objective, and its lifecycle
    state. Immutable — transitions return a new instance."""

    holder: str
    token: CapabilityToken
    depth: int = 0
    parent: Optional[str] = None
    scope: Optional[str] = None
    objective: Optional[str] = None
    state: str = PENDING
    agency_id: str = field(default_factory=lambda: "agy_" + uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)

    @property
    def capabilities(self) -> FrozenSet[str]:
        return self.token.capabilities

    @property
    def terminal(self) -> bool:
        return self.state in _TERMINAL

    def permits(self, capability: str) -> bool:
        """Whether this agency's token grants ``capability`` — the no-escalation
        check: a child only ever holds capabilities it was delegated."""
        return self.token.grants(capability)


@dataclass(frozen=True)
class SpawnCheck:
    """The pure verdict of whether (and how narrowed) a child spawn is legal."""

    ok: bool
    reason: str
    granted: FrozenSet[str]   # capabilities the child would actually hold
    dropped: FrozenSet[str]   # requested but NOT held by the parent (narrowed away)
    depth: int

    def __bool__(self) -> bool:
        return self.ok


def root(holder: str, capabilities: Iterable[str], *,
         scope: Optional[str] = None, depth: int = 0,
         now: Optional[float] = None) -> Agency:
    """A top-level agency (e.g. JARVIS itself, holding ``{"*"}``). Starts ACTIVE.
    ``depth`` defaults to 0; pass the current chain depth to model an agency that
    already sits ``depth`` levels down when reasoning about its next spawn."""
    tok = CapabilityToken(holder=holder, capabilities=frozenset(capabilities),
                          scope=scope)
    kw = {} if now is None else {"created_at": now}
    return Agency(holder=holder, token=tok, depth=int(depth), parent=None,
                  scope=scope, state=ACTIVE, **kw)


def can_spawn(parent: Agency, capabilities: Iterable[str], *,
              max_depth: int = DEFAULT_MAX_DEPTH) -> SpawnCheck:
    """Whether ``parent`` may delegate ``capabilities`` to a child, and how the
    request narrows against what the parent holds. Pure and total.

    A spawn is refused if the parent is terminal, if the resulting depth would
    exceed ``max_depth`` (0/negative = unlimited), or if none of the requested
    capabilities are held by the parent. Capabilities the parent lacks are
    reported in ``dropped`` — they are silently narrowed away, never granted."""
    requested = frozenset(capabilities)
    depth = parent.depth + 1
    held = parent.token.capabilities
    if "*" in held:
        granted, dropped = requested, frozenset()
    else:
        granted, dropped = (requested & held), (requested - held)
    if parent.terminal:
        return SpawnCheck(False, f"parent agency is {parent.state}",
                          granted, dropped, depth)
    if max_depth and max_depth > 0 and depth > max_depth:
        return SpawnCheck(False, f"delegation depth {depth} exceeds {max_depth}",
                          granted, dropped, depth)
    if not granted:
        return SpawnCheck(False, "no requested capability is held by the parent",
                          granted, dropped, depth)
    return SpawnCheck(True, "ok", granted, dropped, depth)


def spawn(parent: Agency, holder: str, capabilities: Iterable[str], *,
          scope: Optional[str] = None, objective: Optional[str] = None,
          ttl: Optional[float] = None, now: Optional[float] = None) -> Agency:
    """Derive a PENDING child agency from ``parent``. Its token is the parent's
    ``derive``d token (capabilities intersected with the parent's — delegation
    narrows, never widens), its depth is ``parent.depth + 1``, and its scope falls
    back to the parent's. Pure; does not itself enforce depth — call
    :func:`can_spawn` first for the legality verdict."""
    child_token = parent.token.derive(holder, capabilities, scope=scope,
                                      ttl=ttl, now=now)
    kw = {} if now is None else {"created_at": now}
    return Agency(holder=holder, token=child_token, depth=parent.depth + 1,
                  parent=parent.holder, scope=scope or parent.scope,
                  objective=objective, state=PENDING, **kw)


def can_transition(state: str, target: str) -> bool:
    """Whether ``state`` → ``target`` is a legal lifecycle move."""
    return target in _NEXT.get(state, frozenset())


def transition(agency: Agency, target: str) -> Agency:
    """A new Agency in ``target`` state. Raises ValueError on an illegal move
    (e.g. reviving a settled agency), so a caller can't fabricate a lifecycle."""
    if not can_transition(agency.state, target):
        raise ValueError(f"illegal agency transition {agency.state} -> {target}")
    return replace_state(agency, target)


def replace_state(agency: Agency, state: str) -> Agency:
    """Internal: clone ``agency`` with a new ``state`` (keeps identity + token)."""
    return Agency(holder=agency.holder, token=agency.token, depth=agency.depth,
                  parent=agency.parent, scope=agency.scope,
                  objective=agency.objective, state=state,
                  agency_id=agency.agency_id, created_at=agency.created_at)


# ── M6 Bounded Agency, Strict Least-Privilege Root & Durable Registry ────────

@dataclass(frozen=True)
class CapabilityGrant:
    """Structured capability defined by operation, target scope, and risk class (#M6)."""

    operation: str
    target_scope: str = "*"
    risk_class: str = "safe"

    def __post_init__(self) -> None:
        op = str(self.operation or "").strip()
        sc = str(self.target_scope or "*").strip() or "*"
        rk = str(self.risk_class or "safe").strip().lower()
        if rk not in RISK_ORDER:
            rk = "security"  # fail-closed on unknown risk class
        object.__setattr__(self, "operation", op)
        object.__setattr__(self, "target_scope", sc)
        object.__setattr__(self, "risk_class", rk)

    def to_dict(self) -> Dict[str, str]:
        return {
            "operation": self.operation,
            "target_scope": self.target_scope,
            "risk_class": self.risk_class,
        }


def is_subset_grant(child: CapabilityGrant, parent: CapabilityGrant) -> bool:
    """True iff ``child`` is a subset of ``parent`` across operation, target
    scope, and risk class (a child may never widen operation, scope, or risk)."""
    if not child.operation or child.operation == "*":
        return False
    if parent.operation != child.operation:
        return False
    if RISK_ORDER[child.risk_class] > RISK_ORDER[parent.risk_class]:
        return False
    if parent.target_scope != "*":
        if child.target_scope == "*":
            return False
        if child.target_scope != parent.target_scope and not child.target_scope.startswith(parent.target_scope + "."):
            return False
    return True


def strict_root(
    holder: str,
    capabilities: Iterable[str],
    *,
    scope: Optional[str] = None,
    depth: int = 0,
    now: Optional[float] = None,
) -> Agency:
    """Production root agency constructor (#M6): **rejects wildcard ``'*'``**
    and requires an explicit least-privilege capability set."""
    caps = frozenset(str(c).strip() for c in (capabilities or ()) if str(c).strip())
    if not caps:
        raise ValueError("strict_root requires at least one explicit capability")
    if "*" in caps:
        raise ValueError("wildcard root capability '*' is forbidden in production")
    return root(holder, caps, scope=scope, depth=depth, now=now)


@dataclass(frozen=True)
class DelegationBudget:
    """Multi-dimensional resource budget for a delegated sub-agent (#M6)."""

    max_tokens: int = 16000
    max_seconds: float = 120.0
    max_retries: int = 3
    max_actions: int = 10
    max_depth: int = DEFAULT_MAX_DEPTH

    def to_dict(self) -> Dict[str, Any]:
        return {
            "max_tokens": self.max_tokens,
            "max_seconds": self.max_seconds,
            "max_retries": self.max_retries,
            "max_actions": self.max_actions,
            "max_depth": self.max_depth,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "DelegationBudget":
        if not isinstance(d, Mapping):
            return cls()
        return cls(
            max_tokens=int(d.get("max_tokens", 16000)),
            max_seconds=float(d.get("max_seconds", 120.0)),
            max_retries=int(d.get("max_retries", 3)),
            max_actions=int(d.get("max_actions", 10)),
            max_depth=int(d.get("max_depth", DEFAULT_MAX_DEPTH)),
        )


class DelegationRegistry:
    """Thread-safe, durable delegation lifecycle & attribution registry (#M6).

    Tracks every delegation across the full 8-state lifecycle (``requested``,
    ``approved``, ``spawned``, ``active``, ``settled``, ``failed``, ``cancelled``,
    ``expired``), enforces strict subset narrowing, budget exhaustion, expiry,
    cancellation/revocation cascade to descendants, action/cost attribution, and
    safe restart reconciliation.
    """

    def __init__(self, path: Optional[str] = None) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._records: Dict[str, Dict[str, Any]] = {}
        self._attributions: List[Dict[str, Any]] = []
        if path and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    recs = raw.get("records")
                    if isinstance(recs, dict):
                        self._records = dict(recs)
                    attrs = raw.get("attributions")
                    if isinstance(attrs, list):
                        self._attributions = list(attrs)[-500:]
            except Exception as exc:
                _LOGGER.debug("delegation registry load failed: %s", exc)

    def _persist_locked(self) -> None:
        if not self._path:
            return
        try:
            os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
            tmp = f"{self._path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(
                    {"records": self._records, "attributions": self._attributions[-500:]},
                    f,
                    default=str,
                )
            os.replace(tmp, self._path)
        except Exception as exc:
            _LOGGER.debug("delegation registry persist failed: %s", exc)

    def register(
        self,
        *,
        holder: str,
        capabilities: Iterable[str],
        parent_objective: str,
        parent_id: Optional[str] = None,
        scope: str = "*",
        risk_class: str = "safe",
        requester: str = "",
        privacy_purpose: str = "general",
        budget: Optional[DelegationBudget] = None,
        ttl: float = 300.0,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Register a new delegation, enforcing strict subset against ``parent_id``
        when nested and rejecting wildcard ``'*'`` capabilities."""
        ts = float(now if now is not None else time.time())
        caps = sorted({str(c).strip() for c in (capabilities or ()) if str(c).strip()})
        if not caps or "*" in caps:
            raise ValueError("delegation requires explicit non-wildcard capabilities")
        rk = str(risk_class or "safe").strip().lower()
        if rk not in RISK_ORDER:
            raise ValueError(f"unknown risk_class: {risk_class!r}")
        bud = budget or DelegationBudget()
        depth = 0
        expires_at = ts + max(0.0, float(ttl))

        with self._lock:
            if parent_id:
                parent = self._records.get(parent_id)
                if parent is None:
                    raise ValueError(f"unknown parent delegation: {parent_id}")
                if parent["state"] in _TERMINAL or parent.get("revoked"):
                    raise ValueError(f"parent delegation {parent_id} is {parent['state']}")
                parent_caps = set(parent.get("capabilities") or ())
                extra = set(caps) - parent_caps
                if extra:
                    raise ValueError(f"child cannot widen capabilities beyond parent: {sorted(extra)}")
                parent_rk = str(parent.get("risk_class") or "safe")
                if RISK_ORDER[rk] > RISK_ORDER[parent_rk]:
                    raise ValueError(f"child cannot widen risk_class {rk} > {parent_rk}")
                parent_scope = str(parent.get("scope") or "*")
                if parent_scope != "*" and (scope == "*" or (scope != parent_scope and not scope.startswith(parent_scope + "."))):
                    raise ValueError(f"child cannot widen scope {scope!r} beyond {parent_scope!r}")
                depth = int(parent.get("depth", 0)) + 1
                parent_bud = DelegationBudget.from_dict(parent.get("budget") or {})
                bud = DelegationBudget(
                    max_tokens=min(bud.max_tokens, parent_bud.max_tokens),
                    max_seconds=min(bud.max_seconds, parent_bud.max_seconds),
                    max_retries=min(bud.max_retries, parent_bud.max_retries),
                    max_actions=min(bud.max_actions, parent_bud.max_actions),
                    max_depth=min(bud.max_depth, parent_bud.max_depth),
                )
                if depth > bud.max_depth:
                    raise ValueError(f"delegation depth {depth} exceeds max_depth")
                parent_req = str(parent.get("requester") or "")
                if parent_req:
                    if requester and str(requester) != parent_req:
                        raise ValueError(f"child cannot change requester {requester!r} != {parent_req!r}")
                    requester = parent_req
                parent_purp = str(parent.get("privacy_purpose") or "general")
                if parent_purp != "general":
                    if privacy_purpose and privacy_purpose != "general" and privacy_purpose != parent_purp:
                        raise ValueError(
                            f"child cannot widen privacy_purpose {privacy_purpose!r} != {parent_purp!r}"
                        )
                    privacy_purpose = parent_purp
                parent_exp = float(parent.get("expires_at") or 0.0)
                if parent_exp > 0:
                    expires_at = min(expires_at, parent_exp)

            did = "dlg_" + uuid.uuid4().hex[:16]
            rec: Dict[str, Any] = {
                "delegation_id": did,
                "parent_id": parent_id,
                "parent_objective": str(parent_objective or ""),
                "holder": str(holder or "sub"),
                "capabilities": caps,
                "scope": str(scope or "*"),
                "risk_class": rk,
                "requester": str(requester or ""),
                "privacy_purpose": str(privacy_purpose or "general"),
                "depth": depth,
                "state": REQUESTED,
                "revoked": False,
                "created_at": ts,
                "updated_at": ts,
                "expires_at": expires_at,
                "budget": bud.to_dict(),
                "usage": {"tokens": 0, "actions": 0, "retries": 0, "cost_usd": 0.0},
            }
            self._records[did] = rec
            self._persist_locked()
            return dict(rec)

    def transition(self, delegation_id: str, target: str, *, now: Optional[float] = None) -> Dict[str, Any]:
        ts = float(now if now is not None else time.time())
        with self._lock:
            rec = self._records.get(delegation_id)
            if rec is None:
                raise KeyError(f"unknown delegation: {delegation_id}")
            if not can_transition(rec["state"], target):
                raise ValueError(f"illegal delegation transition {rec['state']} -> {target}")
            rec["state"] = target
            rec["updated_at"] = ts
            self._persist_locked()
            return dict(rec)

    def _descendants_locked(self, root_id: str) -> List[str]:
        out: List[str] = []
        queue = [root_id]
        while queue:
            cur = queue.pop(0)
            for did, rec in self._records.items():
                if rec.get("parent_id") == cur and did not in out:
                    out.append(did)
                    queue.append(did)
        return out

    def cancel(self, delegation_id: str, *, now: Optional[float] = None) -> List[str]:
        """Cancel ``delegation_id`` and propagate cancellation to all non-terminal
        descendants in the delegation tree (#M6). Returns all cancelled IDs."""
        ts = float(now if now is not None else time.time())
        cancelled: List[str] = []
        with self._lock:
            for did in [delegation_id] + self._descendants_locked(delegation_id):
                rec = self._records.get(did)
                if rec is not None and rec["state"] not in _TERMINAL:
                    rec["state"] = CANCELLED
                    rec["updated_at"] = ts
                    cancelled.append(did)
            if cancelled:
                self._persist_locked()
        return cancelled

    def revoke(self, delegation_id: str, *, now: Optional[float] = None) -> List[str]:
        """Revoke ``delegation_id`` and cascade revocation to all descendants."""
        ts = float(now if now is not None else time.time())
        revoked: List[str] = []
        with self._lock:
            for did in [delegation_id] + self._descendants_locked(delegation_id):
                rec = self._records.get(did)
                if rec is not None:
                    rec["revoked"] = True
                    if rec["state"] not in _TERMINAL:
                        rec["state"] = CANCELLED
                    rec["updated_at"] = ts
                    revoked.append(did)
            if revoked:
                self._persist_locked()
        return revoked

    def _can_act_locked(
        self,
        delegation_id: str,
        capability: str,
        ts: float,
    ) -> Tuple[bool, str]:
        rec = self._records.get(delegation_id)
        if rec is None:
            return False, "unknown delegation"
        if rec.get("revoked"):
            return False, "delegation revoked"
        if rec["state"] != ACTIVE:
            return False, f"delegation is {rec['state']} (must be active)"
        exp = float(rec.get("expires_at") or 0.0)
        if exp > 0 and ts >= exp:
            rec["state"] = EXPIRED
            rec["updated_at"] = ts
            self._persist_locked()
            return False, "delegation expired"
        if capability not in (rec.get("capabilities") or ()):
            return False, f"capability {capability!r} not granted"
        bud = DelegationBudget.from_dict(rec.get("budget") or {})
        usage = rec.get("usage") or {}
        if int(usage.get("actions", 0)) >= bud.max_actions:
            return False, "action budget exhausted"
        if int(usage.get("tokens", 0)) >= bud.max_tokens:
            return False, "token budget exhausted"
        if int(usage.get("retries", 0)) >= bud.max_retries:
            return False, "retry budget exhausted"
        if bud.max_seconds > 0 and (ts - float(rec.get("created_at") or ts)) > bud.max_seconds:
            rec["state"] = EXPIRED
            rec["updated_at"] = ts
            self._persist_locked()
            return False, "time budget exhausted"
        return True, "ok"

    def can_act(
        self,
        delegation_id: str,
        capability: str,
        *,
        now: Optional[float] = None,
    ) -> Tuple[bool, str]:
        """Check whether ``delegation_id`` is allowed to execute ``capability``
        right now (checks ACTIVE state, revocation, expiry, capability, and budget)."""
        ts = float(now if now is not None else time.time())
        with self._lock:
            return self._can_act_locked(delegation_id, capability, ts)

    def record_action(
        self,
        delegation_id: str,
        action: str,
        *,
        tokens: int = 0,
        cost_usd: float = 0.0,
        retry: bool = False,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Atomically verify & record an attributed child action & cost against
        ``delegation_id`` under a single lock."""
        ts = float(now if now is not None else time.time())
        with self._lock:
            ok, reason = self._can_act_locked(delegation_id, action, ts)
            if not ok:
                raise PermissionError(f"delegation {delegation_id} cannot act ({reason})")
            rec = self._records[delegation_id]
            usage = rec["usage"]
            usage["actions"] = int(usage.get("actions", 0)) + 1
            usage["tokens"] = int(usage.get("tokens", 0)) + max(0, int(tokens))
            usage["cost_usd"] = round(float(usage.get("cost_usd", 0.0)) + max(0.0, float(cost_usd)), 6)
            if retry:
                usage["retries"] = int(usage.get("retries", 0)) + 1
            rec["updated_at"] = ts
            entry = {
                "ts": ts,
                "delegation_id": delegation_id,
                "parent_objective": rec["parent_objective"],
                "child": rec["holder"],
                "requester": rec["requester"],
                "action": action,
                "tokens": max(0, int(tokens)),
                "cost_usd": round(max(0.0, float(cost_usd)), 6),
            }
            self._attributions.append(entry)
            if len(self._attributions) > 500:
                self._attributions = self._attributions[-500:]
            self._persist_locked()
            return dict(entry)

    def reconcile_on_restart(self, *, now: Optional[float] = None) -> Dict[str, List[str]]:
        """Reconcile persisted delegations after a restart (#M6): expire elapsed
        leases and mark orphaned in-flight delegations safely cancelled."""
        ts = float(now if now is not None else time.time())
        expired_ids: List[str] = []
        interrupted_ids: List[str] = []
        with self._lock:
            for did, rec in self._records.items():
                if rec["state"] in _TERMINAL:
                    continue
                exp = float(rec.get("expires_at") or 0.0)
                if exp > 0 and ts >= exp:
                    rec["state"] = EXPIRED
                    rec["updated_at"] = ts
                    expired_ids.append(did)
                elif rec["state"] in (ACTIVE, SPAWNED, PENDING):
                    rec["state"] = CANCELLED
                    rec["updated_at"] = ts
                    interrupted_ids.append(did)
            if expired_ids or interrupted_ids:
                self._persist_locked()
        return {"expired": expired_ids, "interrupted": interrupted_ids}

    def get(self, delegation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._records.get(delegation_id)
            return dict(rec) if rec is not None else None

    def attributions(self, delegation_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if delegation_id is None:
                return [dict(a) for a in self._attributions]
            return [dict(a) for a in self._attributions if a.get("delegation_id") == delegation_id]

