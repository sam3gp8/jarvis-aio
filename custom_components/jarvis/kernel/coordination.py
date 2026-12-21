"""Peer agency coordination (roadmap Phase O — merged O + AB) — pure primitive.

Phase O covers both hierarchical delegation (``kernel.agency``, already enforce)
and **peer coordination**: peers bid / claim / settle over a shared objective so a
task is split across agencies without escalation or **double-actuation**. This is
the budgeted peer protocol, pure: given the bids for an objective, exactly one
claim is awarded, bids over budget are rejected, and conflicts resolve by the
canonical :mod:`kernel.priority` ladder (a safety-tier bid outranks a convenience
one) — never by recency or bid order alone.

Pure: no Home Assistant import, no I/O, no clock, no bus — bids are injected and
arbitration/settlement are total, deterministic derivations. A live binder (the
event-bus bid/claim/settle loop) wires it on at the shadow rung; nothing live
consumes it yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from . import priority

# Claim lifecycle.
OPEN = "open"
CLAIMED = "claimed"
SETTLED = "settled"
FAILED = "failed"


def _norm(value) -> str:
    return str(value or "").strip().lower()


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
class Bid:
    """One agency's offer to take on an objective. ``cost`` is charged against the
    objective ``budget``; ``tier`` is the priority tier it would act under (used
    for conflict resolution); ``confidence`` breaks ties. Total — values coerced."""

    agency_id: str
    objective: str
    cost: float = 0.0
    tier: str = priority.HOUSEHOLD
    confidence: float = 0.5

    def __post_init__(self):
        object.__setattr__(self, "agency_id", _norm(self.agency_id))
        object.__setattr__(self, "objective", _norm(self.objective))
        object.__setattr__(self, "cost", _nonneg(self.cost))
        t = _norm(self.tier)
        object.__setattr__(self, "tier", t if t in priority.ORDER else priority.HOUSEHOLD)
        object.__setattr__(self, "confidence", _clamp01(self.confidence))

    def to_dict(self) -> dict:
        return {"agency_id": self.agency_id, "objective": self.objective,
                "cost": self.cost, "tier": self.tier, "confidence": self.confidence}


@dataclass(frozen=True)
class Claim:
    """The single award for an objective (or an OPEN/empty result when no bid is
    eligible). ``winner`` is the awarded agency id; ``status`` tracks the
    lifecycle."""

    objective: str
    winner: str = ""
    status: str = OPEN
    cost: float = 0.0

    @property
    def awarded(self) -> bool:
        return bool(self.winner) and self.status in (CLAIMED, SETTLED)

    def to_dict(self) -> dict:
        return {"objective": self.objective, "winner": self.winner,
                "status": self.status, "cost": self.cost}


def eligible_bids(bids, *, budget: float) -> List[Bid]:
    """Bids for which ``cost`` fits within ``budget`` — a bid that would overrun is
    rejected (budgeted protocol). Total; never raises."""
    b = _nonneg(budget)
    return [x for x in (bids or []) if isinstance(x, Bid) and x.agency_id and x.cost <= b]


def _winner_key(bid: Bid):
    # Higher priority tier first, then lower cost, then higher confidence, then a
    # stable agency_id — fully deterministic, no reliance on bid order.
    return (-priority.rank(bid.tier), bid.cost, -bid.confidence, bid.agency_id)


def arbitrate(bids, *, budget: float = 0.0) -> Claim:
    """Award the objective to **exactly one** bid: among those within ``budget``,
    the highest-priority tier wins (conflicts resolve by the priority ladder, not
    by order), tie-broken by lower cost then higher confidence. Returns an OPEN,
    winner-less Claim when nothing is eligible — so there is never a double-award.
    Total; never raises."""
    elig = eligible_bids(bids, budget=budget)
    if not elig:
        obj = ""
        for x in (bids or []):
            if isinstance(x, Bid) and x.objective:
                obj = x.objective
                break
        return Claim(objective=obj, status=OPEN)
    best = sorted(elig, key=_winner_key)[0]
    return Claim(objective=best.objective, winner=best.agency_id,
                 status=CLAIMED, cost=best.cost)


def settle(claim: Claim, *, success: bool) -> Claim:
    """Close out an awarded claim: SETTLED on success, FAILED otherwise. An
    unawarded (OPEN) claim cannot be settled and is returned unchanged. Total."""
    if not isinstance(claim, Claim) or not claim.awarded:
        return claim if isinstance(claim, Claim) else Claim(objective="")
    return Claim(objective=claim.objective, winner=claim.winner,
                 status=SETTLED if success else FAILED, cost=claim.cost)


def would_double_actuate(claims) -> bool:
    """Guard: True if more than one awarded claim exists for the *same* objective —
    the exact failure the single-award protocol prevents. Total."""
    seen = set()
    for c in (claims or []):
        if isinstance(c, Claim) and c.awarded:
            if c.objective in seen:
                return True
            seen.add(c.objective)
    return False


class PeerCoordinator:
    """Thread-safe peer bid/claim/execute/settle coordinator with lease TTLs
    and exclusive execution locking to prevent duplicate concurrent actuation
    (#M6)."""

    def __init__(self) -> None:
        import threading
        self._lock = threading.Lock()
        # objective -> {"claim": Claim, "expires_at": float, "executing": bool}
        self._active: dict = {}
        self._history: list = []

    def _now(self, now: Optional[float]) -> float:
        import time
        return float(now if now is not None else time.time())

    def _expire_stale_locked(self, ts: float) -> List[Claim]:
        expired: List[Claim] = []
        for obj in list(self._active.keys()):
            rec = self._active[obj]
            claim = rec["claim"]
            if claim.status == CLAIMED and rec["expires_at"] > 0 and ts >= rec["expires_at"]:
                failed = settle(claim, success=False)
                self._history.append(failed)
                expired.append(failed)
                del self._active[obj]
        if len(self._history) > 500:
            self._history = self._history[-500:]
        return expired

    def expire_stale(self, *, now: Optional[float] = None) -> List[Claim]:
        """Expire any CLAIMED leases whose TTL has elapsed so another peer may
        safely re-claim without duplicate actuation."""
        ts = self._now(now)
        with self._lock:
            return self._expire_stale_locked(ts)

    def submit_bids(
        self,
        objective: str,
        bids,
        *,
        budget: float = 0.0,
        lease_s: float = 60.0,
        now: Optional[float] = None,
    ) -> Claim:
        """Arbitrate bids for ``objective`` and award at most one active lease.
        If an unexpired CLAIMED lease already exists for ``objective``, returns
        that existing claim rather than double-awarding."""
        ts = self._now(now)
        obj = _norm(objective)
        matching = [b for b in (bids or ()) if isinstance(b, Bid) and b.objective == obj]
        with self._lock:
            self._expire_stale_locked(ts)
            existing = self._active.get(obj)
            if existing is not None and existing["claim"].status == CLAIMED:
                return existing["claim"]
            if not matching:
                return Claim(objective=obj, status=OPEN)
            claim = arbitrate(matching, budget=budget)
            if claim.awarded:
                self._active[obj] = {
                    "claim": claim,
                    "expires_at": ts + max(0.0, float(lease_s)),
                    "executing": False,
                }
            return claim

    def begin_execute(
        self,
        objective: str,
        agency_id: str,
        *,
        now: Optional[float] = None,
    ) -> bool:
        """Acquire the exclusive execution lock for the winning peer. Returns
        False if the peer is not the winner, the lease expired, or another
        execution is already active."""
        ts = self._now(now)
        obj = _norm(objective)
        aid = _norm(agency_id)
        with self._lock:
            self._expire_stale_locked(ts)
            rec = self._active.get(obj)
            if rec is None:
                return False
            if rec["claim"].winner != aid or rec["claim"].status != CLAIMED:
                return False
            if rec["executing"]:
                return False
            rec["executing"] = True
            return True

    def settle_claim(
        self,
        objective: str,
        agency_id: str,
        *,
        success: bool,
    ) -> Claim:
        """Settle the active claim for ``objective`` owned by ``agency_id``."""
        obj = _norm(objective)
        aid = _norm(agency_id)
        with self._lock:
            rec = self._active.get(obj)
            if rec is None or rec["claim"].winner != aid:
                return Claim(objective=obj, status=OPEN)
            settled = settle(rec["claim"], success=success)
            self._history.append(settled)
            del self._active[obj]
            return settled

    def active_claims(self) -> List[Claim]:
        with self._lock:
            return [r["claim"] for r in self._active.values()]

    def history(self) -> List[Claim]:
        with self._lock:
            return list(self._history)

