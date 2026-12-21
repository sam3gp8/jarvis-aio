"""Graduated autonomy — per-capability trust (kernel Phase N, docs/KERNEL_PLAN.md).

Replaces the single autonomy flag with a per-capability autonomy *level* that is
EARNED on a verified track record. A capability's level is a **pure function** of
its success history (the Outcome Model's verified record) and its risk class
(``authority.sensitivity``): trust is evidence × risk, nothing more.

Ladder (least → most autonomous):
    SUGGEST  — may only propose; a human acts.
    CONFIRM  — may act only with explicit confirmation.
    ACT      — may act autonomously.

Governance invariants (from the kernel plan):
  * **Safety classes never auto-promote.** A SECURITY-class capability is pinned
    at CONFIRM no matter how clean its record — security actuation always asks, so
    a flawless streak can never earn it the right to act unattended.
  * **Earned, not granted.** A level above a class's floor requires a minimum
    *verified* sample at a minimum success rate; thin or poor evidence stays at
    the floor. SAFE reads need no evidence (pinned at ACT); SENSITIVE actuation
    earns up from SUGGEST.
  * **Bounded, reversible.** From a known current level a single evaluation moves
    at most one rung (``step_toward``) — trust climbs one step at a time and a
    lapse in the record demotes it the same way.
  * **Fail-safe = the current single setting.** This module is pure and advisory;
    nothing consumes it until the owner-gated **enforce** rung, whose fail-safe is
    the existing global autonomy flag. The enforce promotion is **owner-gated**.

Pure: no Home Assistant import, no I/O — reuses the kernel's own
``authority.sensitivity`` risk taxonomy so there is a single source of truth for a
capability's risk class.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from .authority import SAFE, SECURITY, SENSITIVE, sensitivity

_LOGGER = logging.getLogger(__name__)

# ── the ladder (least → most autonomous) ──────────────────────────────────────
SUGGEST = "suggest"  # propose only; a human acts
CONFIRM = "confirm"  # act only with explicit confirmation
ACT = "act"          # act autonomously

_LADDER = (SUGGEST, CONFIRM, ACT)
_RANK = {level: i for i, level in enumerate(_LADDER)}

# ── per risk-class floor / ceiling ────────────────────────────────────────────
# A class's level is confined to [floor, ceiling]. SAFE and SECURITY are pinned
# (floor == ceiling): safe reads always ACT; security actuation always CONFIRMs
# and can NEVER auto-promote to ACT. Only SENSITIVE actuation earns up.
_FLOOR = {SAFE: ACT, SENSITIVE: SUGGEST, SECURITY: CONFIRM}
_CEILING = {SAFE: ACT, SENSITIVE: ACT, SECURITY: CONFIRM}

# ── earning thresholds (verified track record needed to climb a rung) ─────────
# Conservative defaults; observe-only at this rung, so they are a starting point
# to be reviewed before the owner-gated enforce flip, not a committed contract.
MIN_SAMPLES_CONFIRM = 5
RATE_CONFIRM = 0.6
MIN_SAMPLES_ACT = 20
RATE_ACT = 0.9


@dataclass(frozen=True)
class AutonomyGrant:
    """The autonomy a capability has earned, with the evidence behind it."""

    capability: str
    risk: str            # SAFE / SENSITIVE / SECURITY
    level: str           # SUGGEST / CONFIRM / ACT
    floor: str
    ceiling: str
    samples: int
    success_rate: float
    reason: str

    @property
    def may_act(self) -> bool:
        return self.level == ACT

    @property
    def needs_confirmation(self) -> bool:
        return self.level == CONFIRM

    @property
    def suggest_only(self) -> bool:
        return self.level == SUGGEST

    @property
    def pinned(self) -> bool:
        """True when this capability's risk class cannot earn up or down."""
        return self.floor == self.ceiling

    def to_dict(self) -> dict:
        return {
            "capability": self.capability,
            "risk": self.risk,
            "level": self.level,
            "floor": self.floor,
            "ceiling": self.ceiling,
            "samples": self.samples,
            "success_rate": round(self.success_rate, 6),
            "reason": self.reason,
        }


def _clamp(level: str, floor: str, ceiling: str) -> str:
    """Confine ``level`` to the ``[floor, ceiling]`` band on the ladder."""
    r = _RANK.get(level, 0)
    r = max(r, _RANK[floor])
    r = min(r, _RANK[ceiling])
    return _LADDER[r]


def step_toward(current: str, target: str) -> str:
    """Move ``current`` at most one rung toward ``target`` (bounded, reversible).

    Trust is earned one step at a time: a clean record promotes a single rung per
    evaluation, and a lapse demotes a single rung — never a jump."""
    c = _RANK.get(current, 0)
    t = _RANK.get(target, 0)
    if t > c:
        return _LADDER[c + 1]
    if t < c:
        return _LADDER[c - 1]
    return _LADDER[c]


def earned_level(stats, risk: str) -> str:
    """The autonomy level a capability's verified track record supports, clamped
    to its risk class's floor and ceiling. Pure and total.

    ``stats`` is any object exposing ``count`` and ``success_rate`` (an
    :class:`kernel.outcome.OutcomeStats`); ``None`` or an empty record yields the
    floor. SAFE and SECURITY classes are pinned (floor == ceiling) and ignore the
    record — only SENSITIVE actuation earns up."""
    floor = _FLOOR.get(risk, SUGGEST)
    ceiling = _CEILING.get(risk, CONFIRM)
    if floor == ceiling:  # pinned class — no earning
        return floor
    n = int(getattr(stats, "count", 0) or 0)
    rate = float(getattr(stats, "success_rate", 0.0) or 0.0)
    level = floor
    if n >= MIN_SAMPLES_CONFIRM and rate >= RATE_CONFIRM:
        level = CONFIRM
    if n >= MIN_SAMPLES_ACT and rate >= RATE_ACT:
        level = ACT
    return _clamp(level, floor, ceiling)


def grant(capability: str, stats=None, *, current: Optional[str] = None) -> AutonomyGrant:
    """The autonomy grant for ``capability`` given its track record ``stats``.

    With no ``current`` level the grant is the full earned target. With a
    ``current`` level the grant moves at most one rung toward that target
    (bounded, reversible) and is re-clamped to the risk band, so repeated
    evaluation walks the ladder one step at a time. Pure."""
    risk = sensitivity(capability)
    floor = _FLOOR.get(risk, SUGGEST)
    ceiling = _CEILING.get(risk, CONFIRM)
    target = earned_level(stats, risk)
    if current is None:
        level = target
    else:
        level = _clamp(step_toward(_clamp(current, floor, ceiling), target), floor, ceiling)
    n = int(getattr(stats, "count", 0) or 0)
    rate = float(getattr(stats, "success_rate", 0.0) or 0.0)
    if floor == ceiling:
        reason = f"{risk} capability pinned at {level} (never auto-promotes)"
    elif n == 0:
        reason = f"no verified record — holds at floor {level}"
    else:
        reason = f"{n} outcome(s) at {rate:.2f} success → earns {target} (now {level})"
    return AutonomyGrant(
        capability=capability,
        risk=risk,
        level=level,
        floor=floor,
        ceiling=ceiling,
        samples=n,
        success_rate=rate,
        reason=reason,
    )


# ── contextual autonomy (Phase AC) ─────────────────────────────────────────────
# Dynamic, contextual autonomy LAYERED ON TOP of the earned per-capability level.
# The earned level (above) is trust from evidence × risk; the context is a reason
# to be *more* cautious right now — and only ever more. A capability's autonomy at
# any instant is therefore min(earned_level, contextual_cap): the N ceiling still
# runs first and is never exceeded, so contextual autonomy can tighten JARVIS's
# hand but never free it. All pure.
@dataclass(frozen=True)
class AutonomyContext:
    """Live context that may TIGHTEN an earned autonomy level downward.

    Each flag is a standing reason for extra caution: a non-resident in the home
    (``guests_present``), the household asleep / in quiet hours (``asleep``),
    weak/low-confidence perception (``low_confidence``), household away
    (``away``), epistemic uncertainty (``uncertainty``), or an active safety
    event (``safety_event``). Flags only ever lower autonomy."""

    guests_present: bool = False
    asleep: bool = False
    low_confidence: bool = False
    away: bool = False
    uncertainty: bool = False
    safety_event: bool = False

    @property
    def restrictive_reasons(self) -> tuple:
        reasons = []
        if self.guests_present:
            reasons.append("guests_present")
        if self.asleep:
            reasons.append("asleep")
        if self.low_confidence:
            reasons.append("low_confidence")
        if self.away:
            reasons.append("away")
        if self.uncertainty:
            reasons.append("uncertainty")
        if self.safety_event:
            reasons.append("safety_event")
        return tuple(reasons)

    @property
    def restrictive(self) -> bool:
        """Whether anything about the current context calls for extra caution."""
        return bool(self.restrictive_reasons)


def contextual_cap(level: str, context: AutonomyContext) -> str:
    """Confine an earned autonomy ``level`` to what the current context permits.

    DOWNWARD-ONLY: a restrictive context caps a convenience action at ``CONFIRM``
    (it must ask first); an unrestricted context leaves the level untouched. The
    result is always ``min(level, cap)`` on the ladder, so contextual autonomy can
    only ever make JARVIS *more* cautious — never less — and can never raise a
    level past the capability's earned N-ceiling (that gate runs first and is
    unchanged). Pure and total: an unknown level clamps into the band."""
    cap = CONFIRM if getattr(context, "restrictive", False) else ACT
    return _clamp(level, SUGGEST, cap)


def context_blocks_autonomy(context: AutonomyContext) -> bool:
    """Whether the context tightens an otherwise-autonomous (``ACT``) convenience
    action below ``ACT`` — i.e. it must now ask first rather than act silently.

    The boolean adapter the live auto-act gate consults atop the earned-level and
    N-ceiling checks. Pure; a malformed/None context never blocks (fail-safe =
    the incumbent autonomy decision stands)."""
    try:
        return contextual_cap(ACT, context) != ACT
    except Exception:  # pragma: no cover - defensive
        return False


# ── M8 Unified Per-Capability Trust + Contextual Tightening + Owner Ceiling ──

_LIFE_SAFETY_PREFIXES = ("valve.", "siren.", "alarm.", "alarm_control_panel.", "safety.")


def is_life_safety_capability(capability: str) -> bool:
    cap = str(capability or "").strip().lower()
    return cap.startswith(_LIFE_SAFETY_PREFIXES)


@dataclass(frozen=True)
class AutonomyPolicy:
    """Configurable verified-outcome evidence & confidence bounds (#M8)."""

    min_samples_confirm: int = MIN_SAMPLES_CONFIRM
    rate_confirm: float = RATE_CONFIRM
    min_samples_act: int = MIN_SAMPLES_ACT
    rate_act: float = RATE_ACT
    min_confidence: float = 0.75


@dataclass(frozen=True)
class UnifiedAutonomyDecision:
    """Unified autonomy verdict combining verified evidence, immutable owner
    ceiling, failure/correction demotion, and downward-only contextual
    tightening (#M8)."""

    capability: str
    risk: str
    earned: str
    owner_ceiling: str
    effective_level: str
    tightened_by: tuple = ()
    samples: int = 0
    success_rate: float = 0.0
    confidence: float = 1.0
    pinned: bool = False
    reason: str = ""

    @property
    def may_act(self) -> bool:
        return self.effective_level == ACT

    def to_dict(self) -> dict:
        return {
            "capability": self.capability,
            "risk": self.risk,
            "earned": self.earned,
            "owner_ceiling": self.owner_ceiling,
            "effective_level": self.effective_level,
            "tightened_by": list(self.tightened_by),
            "samples": self.samples,
            "success_rate": round(self.success_rate, 6),
            "confidence": round(self.confidence, 4),
            "pinned": self.pinned,
            "reason": self.reason,
        }


def evaluate_autonomy(
    capability: str,
    stats=None,
    *,
    owner_ceiling: str = ACT,
    context: Optional[AutonomyContext] = None,
    current: Optional[str] = None,
    policy: Optional[AutonomyPolicy] = None,
    failures_or_corrections: int = 0,
) -> UnifiedAutonomyDecision:
    """Unified per-capability autonomy evaluation (#M8).

    Invariants:
    - Security & life-safety capabilities are pinned at ``CONFIRM`` and never
      auto-promote.
    - ``owner_ceiling`` is immutable to learning/graduation: earned level can
      never exceed ``min(risk_ceiling, owner_ceiling)``.
    - Graduation requires verified outcome count, success rate, AND minimum
      confidence bound.
    - Recent failures or user corrections demote by one rung.
    - Restrictive context tightens downward-only (never widens).
    """
    pol = policy or AutonomyPolicy()
    risk = sensitivity(capability)
    if is_life_safety_capability(capability):
        risk = SECURITY
    floor = _FLOOR.get(risk, SUGGEST)
    risk_ceiling = _CEILING.get(risk, CONFIRM)
    own_cap = owner_ceiling if owner_ceiling in _RANK else CONFIRM
    # Effective ceiling never exceeds risk_ceiling OR immutable owner_ceiling.
    eff_ceiling = _LADDER[min(_RANK[risk_ceiling], _RANK[own_cap])]
    if _RANK[floor] > _RANK[eff_ceiling]:
        floor = eff_ceiling

    import math
    n = int(getattr(stats, "count", 0) or 0)
    rate = float(getattr(stats, "success_rate", 0.0) or 0.0)
    conf_raw = getattr(stats, "mean_confidence", None)
    if conf_raw is None:
        conf = 1.0
    else:
        cf = float(conf_raw)
        conf = 0.0 if math.isnan(cf) else max(0.0, min(1.0, cf))

    if risk == SECURITY:
        earned = _clamp(CONFIRM, SUGGEST, eff_ceiling)
    elif risk == SAFE:
        earned = _clamp(ACT, floor, eff_ceiling)
    else:
        target = floor
        if n >= pol.min_samples_confirm and rate >= pol.rate_confirm and conf >= pol.min_confidence:
            target = CONFIRM
        if n >= pol.min_samples_act and rate >= pol.rate_act and conf >= pol.min_confidence:
            target = ACT
        target = _clamp(target, floor, eff_ceiling)
        earned = target if current is None else _clamp(step_toward(current, target), floor, eff_ceiling)

    # Demote after failures or user corrections (bounded to [SUGGEST, eff_ceiling]).
    demoted_level = earned
    demoted = False
    if failures_or_corrections and int(failures_or_corrections) > 0 and risk != SAFE:
        r = max(0, _RANK[demoted_level] - 1)
        demoted_level = _LADDER[r]
        demoted = (demoted_level != earned)

    # Contextual tightening (downward-only).
    raw_reasons = getattr(context, "restrictive_reasons", ()) if context is not None else ()
    effective = contextual_cap(demoted_level, context) if context is not None else demoted_level
    effective = _clamp(effective, SUGGEST, eff_ceiling)
    tightened_by = tuple(raw_reasons) if (raw_reasons and effective != demoted_level) else ()

    parts = [f"risk={risk}", f"earned={earned}", f"owner_ceiling={own_cap}"]
    if demoted:
        parts.append(f"demoted_by_corrections={int(failures_or_corrections)}")
    if tightened_by:
        parts.append(f"tightened_by={','.join(tightened_by)}")
    return UnifiedAutonomyDecision(
        capability=capability,
        risk=risk,
        earned=earned,
        owner_ceiling=own_cap,
        effective_level=effective,
        tightened_by=tightened_by,
        samples=n,
        success_rate=rate,
        confidence=conf,
        pinned=(risk == SECURITY),
        reason="; ".join(parts),
    )

