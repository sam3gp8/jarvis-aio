"""Step-up authentication — the AUTHENTICATION tier of the assertion ladder.

Passive face/voiceprint recognition tops out at RECOGNITION (see
``kernel.authority``): it answers *who, weakly*, never a deliberate proof. A
SECURITY action (unlock, disarm) may one day require that deliberate proof —
AUTHENTICATION. This module is the mechanism that produces it: a resident enters
their PIN in the panel and, for a bounded window, counts as authenticated, so
:func:`effective_tier` lifts them from RECOGNITION to AUTHENTICATION.

SHADOW-first (9.230.0): nothing is enforced here. The only consumer is the
assertion-tier SHADOW in :mod:`authority_bridge`, which now shows AUTHENTICATION
-tier actions once someone has stepped up — the evidence a later owner-gated
"SECURITY requires authentication" rule (Increment 2) would be earned against.
Every read and write is best-effort and never raises into its caller.
"""
from __future__ import annotations

import hmac
import logging
import time
from typing import Optional

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# hass.data[DOMAIN] sub-keys.
_AUTH_KEY = "_step_up_auth"          # {person_subject: expiry_ts}
_FAIL_KEY = "_step_up_auth_fail"     # {person_subject: [fail_ts, ...]}

DEFAULT_TTL = 300.0                  # seconds a step-up proof stays valid (5 min)
_MAX_FAILS = 5                       # failed PINs within the window → lockout
_FAIL_WINDOW = 300.0                 # seconds the failure count is measured over
_LOCKOUT = 300.0                     # seconds a person is locked out after _MAX_FAILS


def _store(hass) -> dict:
    """The authenticated-principals map in hass.data (created on first use). Never
    raises — returns a throwaway dict if hass.data is unavailable."""
    try:
        return hass.data.setdefault(DOMAIN, {}).setdefault(_AUTH_KEY, {})
    except Exception:   # pragma: no cover - defensive
        return {}


def _fail_store(hass) -> dict:
    try:
        return hass.data.setdefault(DOMAIN, {}).setdefault(_FAIL_KEY, {})
    except Exception:   # pragma: no cover - defensive
        return {}


def _ttl() -> float:
    try:
        from . import jarvis_config
        v = float(jarvis_config.get("step_up_ttl", DEFAULT_TTL) or DEFAULT_TTL)
        return v if v > 0 else DEFAULT_TTL
    except Exception:
        return DEFAULT_TTL


def _subject(person: str) -> str:
    from . import identity as _id
    return _id.normalize(person)


# ── the authenticated state ──────────────────────────────────────────────────

def _issued_store(hass) -> dict:
    try:
        return hass.data.setdefault(DOMAIN, {}).setdefault("_step_up_auth_issued", {})
    except Exception:
        return {}


def authenticate(hass, person: str, *, ttl: Optional[float] = None) -> float:
    """Record ``person`` as authenticated until now + ttl (config ``step_up_ttl``,
    else :data:`DEFAULT_TTL`). Returns the expiry timestamp, or ``0.0`` on failure.
    Never raises."""
    key = _subject(person)
    if not key:
        return 0.0
    now = time.time()
    exp = now + float(ttl if ttl is not None else _ttl())
    try:
        _store(hass)[key] = exp
        _issued_store(hass)[key] = now
        _LOGGER.info("step-up: %s authenticated for %.0fs", key, exp - now)
        return exp
    except Exception:   # pragma: no cover - defensive
        return 0.0


def is_authenticated(hass, person: str) -> bool:
    """Whether ``person`` currently holds a live step-up proof. Prunes an expired
    entry as a side effect. Never raises."""
    key = _subject(person)
    if not key:
        return False
    try:
        store = _store(hass)
        exp = store.get(key)
        if exp and float(exp) > time.time():
            return True
        if exp is not None:
            store.pop(key, None)        # expired — prune
            _issued_store(hass).pop(key, None)
    except Exception:   # pragma: no cover - defensive
        pass
    return False


def clear(hass, person: Optional[str] = None) -> None:
    """Drop ``person``'s proof (or all proofs when ``person`` is None). Never raises."""
    try:
        store = _store(hass)
        issued = _issued_store(hass)
        if person is None:
            store.clear()
            issued.clear()
        else:
            key = _subject(person)
            store.pop(key, None)
            issued.pop(key, None)
    except Exception:   # pragma: no cover - defensive
        pass


def authenticated_now(hass) -> dict:
    """``{person_subject: seconds_remaining}`` for everyone with a live proof — for
    the panel status readout. Prunes expired. Never raises."""
    out: dict = {}
    now = time.time()
    try:
        store = _store(hass)
        issued = _issued_store(hass)
        for k, exp in list(store.items()):
            rem = float(exp) - now
            if rem > 0:
                out[k] = int(rem)
            else:
                store.pop(k, None)
                issued.pop(k, None)
    except Exception:   # pragma: no cover - defensive
        pass
    return out


def emit_assertion(hass, person: str, *, scope=("sensitive",), now=None):
    """Return a standardized ``METHOD_PIN`` :class:`IdentityAssertion` if
    ``person`` holds a live step-up authentication proof, else None (#M2)."""
    key = _subject(person)
    if not key:
        return None
    try:
        clock = float(now) if now is not None else time.time()
        store = _store(hass)
        exp = store.get(key)
        if not exp or float(exp) <= clock:
            if exp is not None:
                store.pop(key, None)
                _issued_store(hass).pop(key, None)
            return None
        issued_ts = float(_issued_store(hass).get(key, clock))
        from .kernel import identity_fabric as F
        return F.IdentityAssertion(
            subject=key,
            source=F.SOURCE_MANUAL,
            authentication_method=F.METHOD_PIN,
            confidence=1.0,
            asserted_ts=issued_ts,
            expires_ts=float(exp),
            evidence=("step_up_pin",),
            scope=tuple(scope or ()),
            assertion_id=f"pin:{key}:{int(float(exp))}",
        )
    except Exception:   # pragma: no cover - defensive
        return None


def revoke(hass, person: Optional[str] = None, *, now=None) -> None:
    """Drop live step-up proof(s) AND persist identity revocation so prior
    assertions stay invalid across restart (#M2)."""
    clear(hass, person)
    try:
        from . import identity as _identity
        _identity.revoke_identity(person if person is not None else "*", now=now, hass=hass)
    except Exception:   # pragma: no cover - defensive
        pass


# ── the assertion tier, with the proof folded in ─────────────────────────────

def effective_tier(hass, person: str, method: Optional[str]) -> str:
    """The assertion tier for ``person`` given their recognition ``method`` AND any
    live step-up proof: a live proof lifts a RECOGNITION/PRESENCE principal to
    AUTHENTICATION. Falls back to the passive tier (:func:`authority.assertion_tier`)
    when there is no proof or on any error. Never raises."""
    from .kernel import authority as A
    try:
        base = A.assertion_tier(method)
    except Exception:   # pragma: no cover - defensive
        return "none"
    try:
        if is_authenticated(hass, person) and \
                A.assertion_rank(base) < A.assertion_rank(A.ASSERTION_AUTHENTICATION):
            return A.ASSERTION_AUTHENTICATION
    except Exception:   # pragma: no cover - defensive
        pass
    return base


# ── PIN verification (the panel step-up challenge) ───────────────────────────

def _pin_for(person: str) -> Optional[str]:
    """The configured PIN for ``person``: the per-person ``step_up_pins`` entry if
    set, else the household ``step_up_pin``. ``None`` when neither is configured."""
    from . import jarvis_config
    key = _subject(person)
    try:
        pins = jarvis_config.get("step_up_pins", None)
        if isinstance(pins, dict):
            for k, v in pins.items():
                if _subject(k) == key and v not in (None, ""):
                    return str(v)
        house = jarvis_config.get("step_up_pin", None)
        return str(house) if house not in (None, "") else None
    except Exception:   # pragma: no cover - defensive
        return None


def can_authenticate(person: str) -> bool:
    """Whether ``person`` has a way to step up — a per-person or household PIN is
    configured. The SECURITY⇒authentication enforce rule only bites when this is true
    (you can't require a proof no one can provide). Never raises."""
    try:
        return _pin_for(person) is not None
    except Exception:   # pragma: no cover - defensive
        return False


def _locked_out(hass, key: str) -> bool:
    """Whether ``key`` has had :data:`_MAX_FAILS` failures within the window (prunes
    old failures). Never raises."""
    try:
        fails = _fail_store(hass).get(key) or []
        cutoff = time.time() - _FAIL_WINDOW
        recent = [t for t in fails if t > cutoff]
        _fail_store(hass)[key] = recent
        return len(recent) >= _MAX_FAILS
    except Exception:   # pragma: no cover - defensive
        return False


def _record_fail(hass, key: str) -> None:
    try:
        _fail_store(hass).setdefault(key, []).append(time.time())
    except Exception:   # pragma: no cover - defensive
        pass


def verify_pin(hass, person: str, pin: str) -> tuple[bool, str]:
    """Verify ``pin`` for ``person`` and, on success, authenticate them. Returns
    ``(ok, reason)`` — reason is ``"ok"``, ``"locked_out"``, ``"no_pin_set"``,
    ``"no_person"`` or ``"bad_pin"``. Constant-time compare; repeated failures lock
    the person out for a cooldown. Never raises."""
    key = _subject(person)
    if not key:
        return (False, "no_person")
    try:
        if _locked_out(hass, key):
            _LOGGER.warning("step-up: %s locked out (too many failed PINs)", key)
            return (False, "locked_out")
        configured = _pin_for(person)
        if not configured:
            return (False, "no_pin_set")
        if hmac.compare_digest(str(pin or ""), str(configured)):
            authenticate(hass, person)
            _fail_store(hass).pop(key, None)        # reset on success
            return (True, "ok")
        _record_fail(hass, key)
        _LOGGER.warning("step-up: failed PIN for %s", key)
        return (False, "bad_pin")
    except Exception:   # pragma: no cover - defensive
        return (False, "error")


def status(hass) -> dict:
    """Panel/diagnostics summary: whether step-up is configured, the TTL, and who is
    currently authenticated (subject → seconds remaining). No PINs. Never raises."""
    configured = False
    try:
        from . import jarvis_config
        configured = bool(jarvis_config.get("step_up_pin", None)) or \
            bool(jarvis_config.get("step_up_pins", None))
    except Exception:
        pass
    return {"configured": configured, "ttl": _ttl(),
            "authenticated": authenticated_now(hass)}
