"""Bridge: live authorization gate ↔ kernel.authority (hardening H1 → Phase G/G4).

The actuator path runs every protected action through `policy.confirm_gate` (the
live, authoritative gate). This module layers two things over that gate:

1. **Parity recording (log-only).** `record_control_parity` computes what the
   kernel authority **engine** would decide for the same action and records
   whether the two agree — never changing behaviour. This is the evidence the
   enforce flip below was earned against.

2. **Authority ENFORCE (live — MCU Phase G/G4/G4b).** `enforced_decision` returns
   ``legacy_ok AND engine == ALLOW`` behind a **max-restriction belt**: the engine
   can only *tighten* the legacy gate (turn an allow into a hold-for-confirmation),
   never loosen it, and a kernel fault leaves the legacy outcome unchanged
   (fail-safe). It is **ON by default** (`AUTHORITY_ENFORCE` + `AUTHORITY_ENFORCE_ALL`);
   set `AUTHORITY_ENFORCE_ALL=False` to revert to the bounded capability allowlist,
   or `AUTHORITY_ENFORCE=False` to revert to pure parity — either on the next load.

3. **identity → authz parity (log-only — MCU Tranche 1).** The live gate builds its
   request with ``identity=None``, so the policy's identity/confidence rules never
   bite. `_emit_identity_authz_parity` resolves the live principal
   (`identity.quick_identify`) and logs what the decision WOULD be with that
   identity + confidence — a divergence from the identity-blind baseline is a real
   finding the enforce rung acts on. Observe-only; the recorded decision is
   unchanged. Kill-switch: ``IDENTITY_AUTHZ_PARITY``.

4. **identity → authz ENFORCE (live — MCU Tranche 1).** When authority enforce is
   on and the caller resolved no requester, `enforced_decision` resolves the live
   principal and, only for a KNOWN requester, re-runs the policy with that identity
   + confidence and folds the verdict into the SAME max-restriction belt: a
   known-but-low-confidence requester can turn a sensitive ALLOW into a
   hold-for-confirmation. It can only ever *tighten* — an unidentified requester
   (identity stays ``None``) or any identity/kernel fault leaves the identity-blind
   outcome unchanged (tighten-only / fail-safe). Kill-switch:
   ``IDENTITY_AUTHZ_ENFORCE`` (reverts to parity-only on the next load).

The running tally lives in `hass.data[DOMAIN]["_authority_parity"]` and is exposed
via `parity_summary()` for diagnostics. Best-effort: a parity/record failure is
swallowed and the actuator path is untouched.
"""
from __future__ import annotations

from collections import deque
import json
import logging
import os
import threading
from typing import Optional

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

_PARITY_KEY = "_authority_parity"
# The tally lives in hass.data (in-memory) and so resets on every restart, which
# wipes the engine-vs-gate agreement evidence the enforce-allowlist widening
# depends on. Persist it to a small JSON file so it accrues across restarts and
# updates (Step A.5). All of this is best-effort and off the authoritative path.
_PARITY_FILE_PARTS = ("jarvis", "authority_parity.json")


def _parity_path(hass):
    try:
        from .paths import config_path_str
        return config_path_str(*_PARITY_FILE_PARTS, hass=hass)
    except Exception:
        return None


def load_parity(hass) -> bool:
    """Load the persisted parity tally into hass.data (Step A.5). Sync — call from
    an executor at setup. Best-effort: a missing or corrupt file just leaves the
    tally empty. Returns True if a tally was restored."""
    path = _parity_path(hass)
    if not path or not os.path.exists(path):
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        from .kernel import AuthorityParity
        hass.data.setdefault(DOMAIN, {})[_PARITY_KEY] = AuthorityParity.from_dict(data)
        return True
    except Exception as exc:  # never raises into setup
        _LOGGER.debug("authority parity load failed: %s", exc)
        return False


def save_parity(hass) -> bool:
    """Persist the current parity tally to disk (Step A.5). Sync — call from an
    executor (a periodic scheduler tick and on unload). Best-effort; writes
    atomically via a temp file so a crash mid-write can't corrupt the store.
    Returns True on a successful write."""
    path = _parity_path(hass)
    if not path:
        return False
    try:
        p = (hass.data.get(DOMAIN) or {}).get(_PARITY_KEY)
        if p is None:
            return False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(p.to_dict(), f)
        os.replace(tmp, path)
        return True
    except Exception as exc:  # never raises into a scheduler tick / unload
        _LOGGER.debug("authority parity save failed: %s", exc)
        return False

# ── authority ENFORCE (MCU Phase G/G4) ──────────────────────────────────────────
# Owner-approved flip of the kernel capability engine from parity to enforce, built
# with a MAX-RESTRICTION belt: for an allowlisted capability the action proceeds
# only if the legacy confirm-gate allows it AND the kernel engine returns ALLOW.
# This can only ever ADD a confirmation (when the engine is stricter than the
# gate); it can NEVER remove the legacy gate or let through something the gate
# would hold. FAIL-SAFE: on any engine error the legacy outcome stands unchanged
# (a kernel fault can never block a legitimate action). KILL-SWITCH: flip
# AUTHORITY_ENFORCE to False to revert to pure parity (log-only) on the next load.
AUTHORITY_ENFORCE = True

# GENERAL ENFORCE (owner-approved, MCU Phase G4b): the kernel engine's verdict now
# gates EVERY actuation, not just the bounded allowlist below. The max-restriction
# belt still holds (the engine can only ADD a confirmation, never loosen the gate),
# and default_policy returns ALLOW for safe + in-policy sensitive actions at the
# default confidence, so ordinary actions are unaffected: only SECURITY-tier or
# low-confidence sensitive capabilities are held. Reversible in two steps:
# AUTHORITY_ENFORCE_ALL=False reverts to the bounded allowlist (previous
# behaviour); AUTHORITY_ENFORCE=False reverts to pure parity. Both on next load.
AUTHORITY_ENFORCE_ALL = True

# Per-capability allowlist — enforcement applies ONLY to these, so the blast
# radius is bounded. Seeded with exactly the security-relevant capabilities the
# live policy.confirm_gate already protects (policy._CRITICAL/_HIGH/_MEDIUM), where
# an extra confirmation is the safe direction. Widen deliberately, never blindly.
AUTHORITY_ENFORCE_CAPABILITIES = frozenset({
    "alarm_control_panel.alarm_disarm",
    "lock.unlock",
    "lock.open",
    "cover.open_cover",
    "cover.open",
    "alarm_control_panel.alarm_arm_away",
    "alarm_control_panel.alarm_arm_home",
    "alarm_control_panel.alarm_arm_night",
})


def _parity(hass):
    from .kernel import AuthorityParity
    store = hass.data.setdefault(DOMAIN, {})
    p = store.get(_PARITY_KEY)
    if p is None:
        p = AuthorityParity()
        store[_PARITY_KEY] = p
    return p


# identity -> authz PARITY (MCU Tranche 1 — foundation trust). The live authority
# gate builds its AuthorityRequest with identity=None (callers don't resolve who
# is asking), so the policy's identity/confidence rules never bite: a SECURITY
# capability is held purely by the legacy gate, and a sensitive action never
# confirms just because WHO is present is a shaky guess. This consult resolves the
# live principal (identity.quick_identify) and recomputes the decision WITH that
# identity + its confidence, logging any divergence from the identity-blind
# baseline. Observe-only: the enforced outcome is unchanged; making the
# identity-aware decision authoritative is a later, owner-gated enforce rung.
# Kill-switch: IDENTITY_AUTHZ_PARITY.
IDENTITY_AUTHZ_PARITY = True


def _emit_identity_authz_parity(hass, cap, baseline, *, area_id=None):
    """Log what the authority decision WOULD be if it knew who is asking.

    Resolves the live principal and recomputes ``cap``'s decision with that
    identity + confidence, comparing to the identity-blind ``baseline`` the live
    gate actually used. A divergence (e.g. a SECURITY cap moving from "denied — no
    identified requester" to "confirm — identified", or a sensitive action moving
    to CONFIRM because who is present is a low-confidence guess) is a real finding
    the enforce rung would act on. Observe-only; never raises into the actuator
    path. Kill-switch: :data:`IDENTITY_AUTHZ_PARITY`."""
    if not IDENTITY_AUTHZ_PARITY or baseline is None:
        return
    try:
        from . import identity as _identity
        from .kernel import AuthorityRequest, authorize
        ident = _identity.quick_identify(hass, area_id=area_id)
        who = _identity.normalize(ident.person) if (ident and ident.known) else None
        conf = float(getattr(ident, "confidence", 0.0) or 0.0) if who else 1.0
        aware = authorize(AuthorityRequest(
            capability=cap, identity=who, confidence=conf))
        if aware.decision != baseline.decision:
            _LOGGER.warning(
                "identity->authz(parity): %s — identity-blind=%s, but with the "
                "resolved requester %s (conf %.2f) the engine would be %s: %s "
                "(observe-only)",
                cap, baseline.decision, who or "<unidentified>", conf,
                aware.decision, aware.reason)
        else:
            _LOGGER.debug(
                "identity->authz(parity): %s — %s with or without the resolved "
                "requester %s (conf %.2f) (observe-only)",
                cap, baseline.decision, who or "<unidentified>", conf)
    except Exception:   # pragma: no cover - observe-only, never disrupts actuation
        pass


# ── assertion-tier shadow (MCU Tranche 1 — "never recognition alone") ──────────
# The identity->authz rungs act on WHO is asking + their confidence, but not on HOW
# that identity was established. A SECURITY action (unlock/disarm/garage) currently
# clears the gate on a passively-recognised face just as it would on an explicit
# authentication. This shadow measures that gap: for each SECURITY action it resolves
# the live principal, derives the assertion tier from the identity method, and
# logs + counts the cases where that tier is BELOW authentication — i.e. where a
# future "SECURITY requires authentication" rule WOULD change the outcome. Pure
# observe-only; changes nothing (default_policy still ignores req.assertion). The
# tally is in-memory (resets on restart); the WARNING log is the durable evidence a
# later owner-gated enforce flip would be earned against. Kill-switch below.
ASSERTION_TIER_SHADOW = True
_ASSERTION_SHADOW_KEY = "_assertion_tier_shadow"


def _assertion_shadow_store(hass):
    return hass.data.setdefault(DOMAIN, {}).setdefault(
        _ASSERTION_SHADOW_KEY,
        {"security_total": 0, "security_under_authentication": 0,
         "by_tier": {}, "by_capability": {}})


def _emit_assertion_tier_parity(hass, cap, baseline, *, area_id=None):
    """For a SECURITY capability backed by a KNOWN requester, derive the assertion
    tier of the live principal and log + count when it is below AUTHENTICATION —
    where a "SECURITY requires authentication" rule would hold an action the current
    identity-blind gate lets through on a recognised face. Observe-only; never raises
    into the actuator path. Kill-switch: :data:`ASSERTION_TIER_SHADOW`."""
    if not ASSERTION_TIER_SHADOW or baseline is None:
        return
    try:
        from . import identity as _identity
        from .kernel import authority as A
        if A.sensitivity(cap) != A.SECURITY:
            return
        ident = _identity.quick_identify(hass, area_id=area_id)
        if not (ident and ident.known):
            return    # unidentified — the identity-blind gate already handles it
        who = _identity.normalize(ident.person)
        method = getattr(ident, "method", "") or ""
        # Fold in any live step-up proof: a deliberate PIN lifts a recognised
        # principal from RECOGNITION to AUTHENTICATION (step_up_auth, 9.230.0).
        try:
            from . import step_up_auth
            tier = step_up_auth.effective_tier(hass, who, method)
        except Exception:
            tier = A.assertion_tier(method)
        store = _assertion_shadow_store(hass)
        store["security_total"] += 1
        store["by_tier"][tier] = store["by_tier"].get(tier, 0) + 1
        if A.assertion_rank(tier) < A.assertion_rank(A.ASSERTION_AUTHENTICATION):
            store["security_under_authentication"] += 1
            store["by_capability"][cap] = store["by_capability"].get(cap, 0) + 1
            _LOGGER.warning(
                "assertion-tier(shadow): SECURITY %s is backed only by '%s' of %s "
                "— requiring authentication would hold it (observe-only)",
                cap, tier, who or "<unknown>")
        else:
            _LOGGER.debug(
                "assertion-tier(shadow): SECURITY %s backed by '%s' of %s — meets "
                "authentication (observe-only)", cap, tier, who or "<unknown>")
    except Exception:   # pragma: no cover - observe-only, never disrupts actuation
        pass


# identity -> authz ENFORCE (MCU Tranche 1 — foundation trust). The parity rung
# above proved, log-only, that resolving WHO is asking changes the engine's verdict
# on real traffic. This rung makes that resolution bite — but only ever to TIGHTEN.
# When authority enforce is on and the caller passed no identity (the common case),
# enforced_decision resolves the live principal and, for a KNOWN requester, re-runs
# the policy with that identity + its confidence and ANDs the result into the same
# max-restriction belt. The only effect on an action the identity-blind gate would
# ALLOW is to hold a SENSITIVE one for confirmation when the requester is a
# low-confidence guess; an unidentified requester (identity stays None) or any
# fault leaves the identity-blind outcome unchanged. Reversible: flip
# IDENTITY_AUTHZ_ENFORCE to False to revert to parity-only (log-only) on next load.
IDENTITY_AUTHZ_ENFORCE = True


def _identity_aware_decision(hass, cap, *, situation=None, scope=None,
                             intent=None, token=None, context=None):
    """The policy's verdict on ``cap`` WITH the live principal resolved, for the
    enforce belt — or ``None`` to leave the identity-blind outcome untouched.

    Returns ``None`` (no tightening) when the rung is off, when no requester is
    identified (``ident.known`` is false — an unidentified requester must never
    change the decision), or on any fault (fail-safe: an identity/kernel error can
    never block a legitimate action). Otherwise re-runs :func:`authorize` with the
    SAME request the identity-blind baseline used, differing only in identity +
    confidence, so the belt compares like with like and can only tighten (a
    known-but-low-confidence requester turns a sensitive ALLOW into CONFIRM).
    Kill-switch: :data:`IDENTITY_AUTHZ_ENFORCE`."""
    if not IDENTITY_AUTHZ_ENFORCE:
        return None
    try:
        from . import identity as _identity
        from .kernel import AuthorityRequest, authorize
        ident = _identity.quick_identify(hass)
        if not (ident and ident.known):
            return None                      # unidentified → identity-blind stands
        who = _identity.normalize(ident.person)
        if not who:
            return None
        conf = float(getattr(ident, "confidence", 0.0) or 0.0)
        return authorize(AuthorityRequest(
            capability=cap, identity=who, confidence=conf, situation=situation,
            scope=scope, intent=intent, token=token, context=dict(context or {})))
    except Exception:   # pragma: no cover - fail-safe, never disrupts actuation
        return None


def record_control_parity(hass, domain: str, service: str, *, allowed: bool,
                          identity=None, confidence: float = 1.0,
                          situation=None, scope=None, intent=None,
                          token=None, context=None):
    """Record the authority engine's decision for ``domain.service`` against the
    live gate's ``allowed`` outcome. LOG-ONLY. Returns the engine decision (or
    None on failure).

    The engine request is built with the *full* set of authoritative inputs the
    caller can supply — ``situation`` (the active home situation), ``scope`` (the
    target area/entity), ``intent`` (why), ``token`` (a capability token, which
    drives delegation/expiry/revocation), and free-form ``context`` — not just
    capability/identity/confidence (MCU audit A4). Feeding the real request now,
    while still log-only, is what makes the eventual enforce-flip trustworthy:
    parity is measured against the decision the engine would *actually* make.
    """
    try:
        from .kernel import AuthorityRequest, authority as A, authorize
        cap = f"{domain}.{service}"
        decision = authorize(AuthorityRequest(
            capability=cap, identity=identity, confidence=confidence,
            situation=situation, scope=scope, intent=intent, token=token,
            context=dict(context or {})))
        # Map the gate result into the engine's vocabulary: the gate either lets
        # the action proceed (ALLOW) or holds it for confirmation (CONFIRM).
        actual = A.ALLOW if allowed else A.CONFIRM
        if not _parity(hass).record(decision, actual):
            _LOGGER.debug(
                "authority parity mismatch: %s engine=%s actual=%s (%s)",
                cap, decision.decision, actual, decision.reason)
        # identity -> authz parity (Tranche 1): when the caller resolved no
        # requester (the common case today), log what the decision would be if it
        # knew who is asking. Observe-only; the recorded/enforced decision above is
        # unchanged.
        if identity is None:
            _emit_identity_authz_parity(hass, cap, decision)
            _emit_assertion_tier_parity(hass, cap, decision)
        return decision
    except Exception as exc:  # never affect the actuator path
        _LOGGER.debug("authority parity record failed: %s", exc)
        return None


# SECURITY ⇒ authentication ENFORCE (step-up Increment 2). The assertion-tier SHADOW
# has shown, log-only, which SECURITY actions clear the gate on passive recognition
# alone. This rung makes that bite — but only ever to TIGHTEN, only for SECURITY
# capabilities, only on the identity-blind path the shadow measured, and only when the
# live principal COULD have stepped up (a PIN is configured) and hasn't. DEFAULT OFF:
# ships behaviour-identical to the shadow; the owner flips it from the panel Governance
# tab when they want it. Fail-safe everywhere — a fault never blocks a legitimate action.
ASSERTION_AUTHENTICATION_ENFORCE = False


def _extract_requester(identity, fallback_confidence: float = 1.0):
    """Extract ``(subject_str_or_None, confidence, method_or_None)`` from a
    caller-supplied requester (``None``, ``str``, ``Identification``, or
    ``IdentityResolution``) (#M2). Never raises."""
    if identity is None:
        return None, fallback_confidence, None
    if isinstance(identity, str):
        return identity, fallback_confidence, None
    try:
        from . import identity as _identity
        from .kernel import authority as A
        if hasattr(identity, "effective_subject") and hasattr(identity, "supporting"):
            who = identity.effective_subject
            if not who:
                return None, fallback_confidence, ""
            conf = float(getattr(identity, "confidence", 0.0) or 0.0)
            best_method = ""
            best_rank = -1
            for a in (getattr(identity, "supporting", None) or ()):
                m = getattr(a, "authentication_method", "") or ""
                tier = A.ASSERTION_AUTHENTICATION if m == "pin" else A.assertion_tier(m)
                r = A.assertion_rank(tier)
                if r > best_rank:
                    best_rank = r
                    best_method = m
            return who, conf, best_method
        if hasattr(identity, "person") and hasattr(identity, "method"):
            who = _identity.requester_subject(identity)
            if not who:
                return None, fallback_confidence, ""
            conf = float(getattr(identity, "confidence", 0.0) or 0.0)
            method = getattr(identity, "method", "") or ""
            return who, conf, method
    except Exception:  # pragma: no cover - fail-safe
        pass
    return None, fallback_confidence, None


_DECISION_PROVENANCE_KEY = "_decision_provenance"
_DECISION_PROVENANCE_MAX = 200
_DECISION_PROVENANCE_LOCK = threading.Lock()


def _record_decision_provenance(
    hass,
    cap: str,
    outcome: str,
    *,
    who: Optional[str] = None,
    method: Optional[str] = None,
    confidence: float = 1.0,
    reason: str = "",
) -> None:
    """Record a bounded ``kernel.provenance.Provenance`` entry for identity and
    authority enforcement decisions (#M3). Observe-only, never raises."""
    try:
        from .kernel import provenance as P
        prov = P.record(
            {
                "capability": cap,
                "outcome": outcome,
                "requester": who or "unknown",
                "method": method or "none",
                "reason": reason,
            },
            source="authority_bridge",
            confidence=float(confidence or 0.0),
            model="authority_bridge.enforced_decision",
            corroboration=(method,) if method else (),
        )
        with _DECISION_PROVENANCE_LOCK:
            store = hass.data.setdefault(DOMAIN, {})
            ring = store.get(_DECISION_PROVENANCE_KEY)
            if not isinstance(ring, deque):
                ring = deque(ring or (), maxlen=_DECISION_PROVENANCE_MAX)
                store[_DECISION_PROVENANCE_KEY] = ring
            ring.append(prov)
    except Exception:  # pragma: no cover - defensive
        pass


def recent_decision_provenance(hass, limit: int = 50) -> list[dict]:
    """Return recent identity/authority decision provenance dicts (#M3)."""
    try:
        with _DECISION_PROVENANCE_LOCK:
            ring = (hass.data.get(DOMAIN) or {}).get(_DECISION_PROVENANCE_KEY) or ()
            items = list(ring)[-max(1, int(limit)):]
        return [p.to_dict() for p in items]
    except Exception:
        return []


def _require_authentication(hass, cap, ok, identity=None):
    """Tighten a SECURITY capability's outcome to a hold when the live principal is
    below the AUTHENTICATION tier and a step-up PIN is configured for them. Returns the
    (possibly tightened) ``ok`` — only ever True→False, never loosens, never raises.
    No-op unless :data:`ASSERTION_AUTHENTICATION_ENFORCE` is on. Supports both the
    identity-blind path (``identity is None``) and caller-supplied
    ``Identification`` / ``IdentityResolution`` objects (#M2/#M3). Fails OPEN on the
    legacy identity-blind path when no PIN is configured, while always holding an
    explicitly unestablished or contested ``IdentityResolution``."""
    if not ASSERTION_AUTHENTICATION_ENFORCE or not ok:
        return ok
    try:
        from .kernel import authority as A
        if A.required_assertion_tier(cap) != A.ASSERTION_AUTHENTICATION:
            return ok
        from . import identity as _identity, step_up_auth
        is_resolution = hasattr(identity, "effective_subject") and hasattr(identity, "supporting")
        if identity is None:
            ident = _identity.quick_identify(hass)
            if not (ident and ident.known):
                return ok                       # unidentified — identity-blind gate stands
            who = _identity.normalize(ident.person)
            method = getattr(ident, "method", "") or ""
        else:
            if getattr(identity, "contested", False):
                _LOGGER.warning(
                    "assertion-auth ENFORCE: %s held — requester identity is contested; "
                    "explicit confirmation required", cap)
                _record_decision_provenance(
                    hass, cap, "hold", who=None, method="contested",
                    confidence=float(getattr(identity, "confidence", 0.0) or 0.0),
                    reason="contested_identity",
                )
                return False
            who, _conf, method = _extract_requester(identity)
            if method is None:
                # Plain string identity passed by legacy callers/tests (no method tier).
                return ok
            if not who:
                if is_resolution:
                    # Explicit unestablished IdentityResolution (presence-only / expired / weak):
                    # never authorize SECURITY actions without established identity (#M3).
                    _LOGGER.warning(
                        "assertion-auth ENFORCE: %s held — requester identity not established",
                        cap)
                    _record_decision_provenance(
                        hass, cap, "hold", who=None, method="unestablished",
                        confidence=float(getattr(identity, "confidence", 0.0) or 0.0),
                        reason="unestablished_identity",
                    )
                    return False
                return ok
        if method == "pin":
            # Verify mid-turn revocation has not invalidated this PIN assertion (#M2).
            pin_ts = None
            for a in (getattr(identity, "supporting", None) or ()):
                if getattr(a, "authentication_method", "") == "pin":
                    pin_ts = max(pin_ts or 0.0, float(getattr(a, "asserted_ts", 0.0) or 0.0))
            rev_cut = _identity.revocation_cutoff(who, hass=hass)
            if rev_cut > 0.0 and (pin_ts is None or pin_ts <= rev_cut):
                _LOGGER.warning(
                    "assertion-auth ENFORCE: %s held — step-up PIN for %s was revoked",
                    cap, who)
                _record_decision_provenance(
                    hass, cap, "hold", who=who, method="pin",
                    confidence=1.0, reason="pin_revoked",
                )
                return False
            _record_decision_provenance(
                hass, cap, "allow", who=who, method="pin",
                confidence=1.0, reason="step_up_pin_verified",
            )
            return ok                           # explicit step-up PIN assertion (#M2)
        if A.assertion_rank(step_up_auth.effective_tier(hass, who, method)) >= \
                A.assertion_rank(A.ASSERTION_AUTHENTICATION):
            _record_decision_provenance(
                hass, cap, "allow", who=who, method=method,
                confidence=1.0, reason="step_up_authenticated",
            )
            return ok                       # already authenticated — passes
        if not step_up_auth.can_authenticate(who):
            return ok                       # no PIN to require — fail open
        _LOGGER.warning(
            "assertion-auth ENFORCE: %s held — %s is backed only by passive "
            "recognition; a step-up PIN is required", cap, who or "<unknown>")
        _record_decision_provenance(
            hass, cap, "hold", who=who, method=method,
            confidence=float(getattr(identity, "confidence", 0.0) or 0.0),
            reason="step_up_pin_required",
        )
        return False
    except Exception:   # pragma: no cover - fail-safe, never blocks on a fault
        return ok


def enforced_decision(hass, domain: str, service: str, *, legacy_ok: bool,
                      identity=None, confidence: float = 1.0, situation=None,
                      scope=None, intent=None, token=None, context=None):
    """MCU Phase G/G4 — authority ENFORCE with a max-restriction belt.

    Records the engine-vs-gate parity (as ``record_control_parity`` does) and,
    when enforcement is on — generally (G4b), or for an allowlisted capability when
    general enforce is off — returns the effective outcome: ``legacy_ok AND engine
    == ALLOW``. So the engine can only *tighten* the gate (turn an allow into a
    held-for-confirmation), never loosen it. Returns ``(effective_ok, decision)``.

    FAIL-SAFE: a kernel fault (decision is None) leaves ``legacy_ok`` unchanged —
    an engine error can never block a legitimate action. KILL-SWITCH: outside
    enforcement the legacy outcome is returned verbatim (pure parity)."""
    is_resolution = hasattr(identity, "effective_subject") and hasattr(identity, "supporting")
    who, eff_conf, _method = _extract_requester(identity, confidence)
    decision = record_control_parity(
        hass, domain, service, allowed=legacy_ok, identity=who,
        confidence=eff_conf, situation=situation, scope=scope, intent=intent,
        token=token, context=context)
    cap = f"{domain}.{service}"
    # General enforce (G4b): every capability is enforced; with AUTHORITY_ENFORCE_ALL
    # off, only the bounded allowlist is (the previous behaviour). Either way the
    # max-restriction belt below only ever tightens the legacy gate.
    enforce_this = AUTHORITY_ENFORCE and (
        AUTHORITY_ENFORCE_ALL or cap in AUTHORITY_ENFORCE_CAPABILITIES)
    if not enforce_this:
        final_ok = _require_authentication(hass, cap, legacy_ok, identity)
        _record_decision_provenance(
            hass, cap, "allow" if final_ok else "hold",
            who=who, method=_method, confidence=eff_conf,
            reason="legacy_gate" if final_ok else "held_by_auth_or_legacy",
        )
        return final_ok, decision
    if decision is None:
        final_ok = _require_authentication(hass, cap, legacy_ok, identity)
        return final_ok, decision   # fail-safe
    try:
        from .kernel import authority as A
        engine_allows = (decision.decision == A.ALLOW)
    except Exception:   # pragma: no cover - defensive, fail-safe
        return _require_authentication(hass, cap, legacy_ok, identity), decision
    effective_ok = bool(legacy_ok) and engine_allows
    # Contested or unestablished identity resolution (#M2/#M3): never allow a
    # sensitive/security action on contested identity, and never allow a
    # SECURITY action on unestablished (presence-only / expired) identity.
    if effective_ok and is_resolution:
        if getattr(identity, "contested", False) and A.sensitivity(cap) in (A.SENSITIVE, A.SECURITY):
            effective_ok = False
            _LOGGER.warning(
                "identity->authz ENFORCE: %s held for confirmation — requester "
                "identity is contested", cap)
        elif not getattr(identity, "established", False) and A.sensitivity(cap) == A.SECURITY:
            effective_ok = False
            _LOGGER.warning(
                "identity->authz ENFORCE: %s held for confirmation — requester "
                "identity is not established", cap)
    # identity -> authz ENFORCE (Tranche 1): when the caller resolved no requester
    # (identity-blind path), also tighten by the live principal. Do not fall back
    # to legacy quick_identify when an explicit IdentityResolution was supplied (#M2).
    held_by_identity = False
    if effective_ok and identity is None:
        aware = _identity_aware_decision(
            hass, cap, situation=situation, scope=scope, intent=intent,
            token=token, context=context)
        if aware is not None and aware.decision != A.ALLOW:
            effective_ok = False
            held_by_identity = True
            _LOGGER.warning(
                "identity->authz ENFORCE: %s held for confirmation — the resolved "
                "requester makes the engine %s: %s (the identity-blind gate would "
                "have allowed it)", cap, aware.decision,
                getattr(aware, "reason", ""))
    if legacy_ok and not effective_ok and not held_by_identity:
        _LOGGER.warning(
            "authority ENFORCE: %s held for confirmation by the kernel engine "
            "(decision=%s, reason=%s) — the legacy gate would have allowed it",
            cap, decision.decision, getattr(decision, "reason", ""))
    final_ok = _require_authentication(hass, cap, effective_ok, identity)
    _record_decision_provenance(
        hass, cap, "allow" if final_ok else "hold",
        who=who, method=_method, confidence=eff_conf,
        reason=getattr(decision, "reason", "") or ("allowed" if final_ok else "held"),
    )
    return final_ok, decision


def parity_summary(hass) -> dict:
    """The current engine-vs-gate agreement tally (for diagnostics/panel), plus the
    assertion-tier shadow counts when any have accrued (MCU Tranche 1)."""
    try:
        out = _parity(hass).summary()
    except Exception:
        out = {}
    try:
        shadow = (hass.data.get(DOMAIN) or {}).get(_ASSERTION_SHADOW_KEY)
        if shadow:
            out["assertion_tier_shadow"] = {
                "security_total": shadow.get("security_total", 0),
                "security_under_authentication": shadow.get("security_under_authentication", 0),
                "by_tier": dict(shadow.get("by_tier", {})),
                "by_capability": dict(shadow.get("by_capability", {})),
            }
    except Exception:
        pass
    return out
