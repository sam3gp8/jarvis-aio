"""M3 Privacy Enforcement, Purpose-Specific Consent, and Delegated Scope Guard.

Centralizes fail-closed personal-data disclosure enforcement across every JARVIS
output surface (knowledge, memory, conversation, voice/proactive announcements,
notifications, camera descriptions, dashboard/WebSocket, exports, and delegated
sub-agents):

- Unknown / missing requester is **restricted** (PUBLIC / HOUSEHOLD only), never
  permissive and never defaulted to owner.
- Resident A's PERSONAL / SENSITIVE data cannot be disclosed to Resident B without
  an active, purpose-matching consent record.
- Consent revocation persists atomically across restart and immediately increments
  the consent epoch, invalidating cached and delegated access.
- Delegated sub-agents inherit a narrowed ``DelegatedScope`` and can never exceed
  their parent's audience, purpose set, or classification ceiling.
- Every enforcement decision records traceable ``kernel.provenance.Provenance``.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

from .const import DOMAIN
from .kernel import privacy as _kp
from .kernel import provenance as _prov

_LOGGER = logging.getLogger(__name__)

# Re-export kernel classification constants for callers.
PUBLIC = _kp.PUBLIC
HOUSEHOLD = _kp.HOUSEHOLD
PERSONAL = _kp.PERSONAL
SENSITIVE = _kp.SENSITIVE

_CLASSIFICATION_RANK = {
    PUBLIC: 0,
    HOUSEHOLD: 1,
    PERSONAL: 2,
    SENSITIVE: 3,
}

_SHARED_SUBJECTS = frozenset({"", "household", "home", "shared", "family", "public"})
_UNKNOWN_AUDIENCES = frozenset({"", "unknown", "none", "anonymous", "guest"})

_CONSENT_LOCK = threading.Lock()
_CONSENT_CACHE: Optional[dict[str, list[dict[str, Any]]]] = None
_CONSENT_CACHE_PATH: Optional[str] = None
_CONSENT_EPOCH: int = 0

_PROVENANCE_KEY = "_privacy_provenance"
_PROVENANCE_MAX = 200


from collections import deque as _deque

_PROVENANCE_LOCK = threading.Lock()


@dataclass(frozen=True)
class DelegatedScope:
    """Narrowed privacy scope bound to a delegated sub-agent turn (#M3).

    ``allowed_purposes=None`` means unconstrained; ``frozenset()`` means deny all."""

    parent_audience: Optional[str]
    allowed_purposes: Optional[frozenset[str]] = None
    max_classification: str = PERSONAL
    consent_epoch: int = 0


_CURRENT_DELEGATED_SCOPE: contextvars.ContextVar[Optional[DelegatedScope]] = (
    contextvars.ContextVar("jarvis_delegated_scope", default=None)
)


def current_consent_epoch() -> int:
    """Monotonic counter incremented on every consent revocation."""
    with _CONSENT_LOCK:
        return _CONSENT_EPOCH


def current_delegated_scope() -> Optional[DelegatedScope]:
    """Return the active :class:`DelegatedScope` for a delegated sub-agent, if any."""
    return _CURRENT_DELEGATED_SCOPE.get()


def narrow_delegated_scope(
    parent_audience: Optional[str],
    *,
    allowed_purposes: Optional[set[str] | frozenset[str] | tuple[str, ...]] = None,
    max_classification: str = PERSONAL,
) -> DelegatedScope:
    """Construct a :class:`DelegatedScope` that strictly narrows any enclosing
    parent delegated scope (can never widen audience, purposes, classification,
    or un-revoke a revoked parent epoch)."""
    norm_aud: Optional[str] = _norm(parent_audience)
    if norm_aud in _UNKNOWN_AUDIENCES:
        norm_aud = None
    purposes: Optional[frozenset[str]] = (
        frozenset(str(p).strip().lower() for p in allowed_purposes if str(p).strip())
        if allowed_purposes is not None else None
    )
    cls_norm = str(max_classification or "").strip().lower()
    ceiling = cls_norm if cls_norm in _CLASSIFICATION_RANK else PERSONAL
    epoch = current_consent_epoch()

    parent = _CURRENT_DELEGATED_SCOPE.get()
    if parent is not None:
        # Strict narrowing: child cannot widen audience (including None -> parent).
        if parent.parent_audience is None or norm_aud is None or norm_aud != parent.parent_audience:
            norm_aud = None
        # Intersect allowed_purposes: disjoint intersection -> frozenset() (deny all).
        if parent.allowed_purposes is not None and purposes is not None:
            purposes = purposes & parent.allowed_purposes
        elif parent.allowed_purposes is not None:
            purposes = parent.allowed_purposes
        if _CLASSIFICATION_RANK.get(ceiling, 2) > _CLASSIFICATION_RANK.get(parent.max_classification, 2):
            ceiling = parent.max_classification
        # Never un-revoke a parent whose consent_epoch was already invalidated.
        epoch = parent.consent_epoch

    return DelegatedScope(
        parent_audience=norm_aud,
        allowed_purposes=purposes,
        max_classification=ceiling,
        consent_epoch=epoch,
    )


def push_delegated_scope(scope: Optional[DelegatedScope]) -> contextvars.Token:
    return _CURRENT_DELEGATED_SCOPE.set(scope)


def reset_delegated_scope(token: contextvars.Token) -> None:
    _CURRENT_DELEGATED_SCOPE.reset(token)


def _norm(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        from . import identity as _id
        return _id.normalize(str(value))
    except Exception:
        return str(value).strip().lower().replace(" ", "_")


def _consent_file(hass=None) -> str:
    from . import paths as _paths
    return _paths.config_path_str("jarvis", "privacy_consents.json", hass=hass)


def _reset_consent_cache_for_tests() -> None:
    """Clear in-memory consent cache so tests can simulate a restart."""
    global _CONSENT_CACHE, _CONSENT_CACHE_PATH
    with _CONSENT_LOCK:
        _CONSENT_CACHE = None
        _CONSENT_CACHE_PATH = None


def _load_consents_unlocked(path: str, *, strict: bool = False) -> dict[str, list[dict[str, Any]]]:
    global _CONSENT_CACHE, _CONSENT_CACHE_PATH
    if _CONSENT_CACHE is not None and _CONSENT_CACHE_PATH == path:
        return {k: list(v) for k, v in _CONSENT_CACHE.items()}
    loaded: dict[str, list[dict[str, Any]]] = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for subj, entries in raw.items():
                if not isinstance(entries, list):
                    continue
                clean = []
                for e in entries:
                    if not isinstance(e, dict):
                        continue
                    aud = _norm(e.get("audience"))
                    if not aud:
                        continue
                    clean.append({
                        "audience": aud,
                        "purpose": str(e.get("purpose") or "").strip().lower(),
                        "granted_ts": float(e.get("granted_ts") or 0.0),
                    })
                if clean:
                    loaded[_norm(subj)] = clean
        _CONSENT_CACHE = loaded
        _CONSENT_CACHE_PATH = path
        return {k: list(v) for k, v in loaded.items()}
    except FileNotFoundError:
        _CONSENT_CACHE = {}
        _CONSENT_CACHE_PATH = path
        return {}
    except Exception as exc:
        # Transient I/O / parse error: do NOT poison cache with {}. Read callers
        # fail closed (deny access) on {}, which is safe; write callers pass
        # strict=True so they can abort rather than persist {} over other
        # subjects' grants (data loss).
        _LOGGER.debug("privacy_guard: consent load failed: %s", exc)
        if strict:
            raise
        return {}


def _persist_consents_unlocked(path: str, data: dict[str, list[dict[str, Any]]]) -> None:
    try:
        from . import paths as _paths
        _paths.atomic_write_bytes(
            path,
            json.dumps(data, sort_keys=True).encode("utf-8"),
        )
    except Exception as exc:
        _LOGGER.debug("privacy_guard: consent persist failed: %s", exc)


def grant_consent(
    subject: str,
    audience: str,
    *,
    purpose: str = "",
    now: Optional[float] = None,
    hass=None,
) -> dict[str, Any]:
    """Grant ``audience`` permission to access ``subject``'s personal/sensitive
    data for ``purpose`` (persisted atomically across restarts)."""
    global _CONSENT_CACHE, _CONSENT_CACHE_PATH
    s = _norm(subject)
    a = _norm(audience)
    p = str(purpose or "").strip().lower()
    ts = float(now) if now is not None else time.time()
    if not s or not a or a in _UNKNOWN_AUDIENCES:
        return {}
    path = _consent_file(hass=hass)
    with _CONSENT_LOCK:
        try:
            data = _load_consents_unlocked(path, strict=True)
        except Exception as exc:
            # The store exists but could not be read. Persisting now would write a
            # near-empty set over every other subject's grants. Refuse the write.
            _LOGGER.warning(
                "privacy_guard: consent grant for %r aborted; store unreadable (%s)",
                s, exc)
            return {}
        entries = [
            e for e in data.get(s, [])
            if not (e["audience"] == a and e["purpose"] == p)
        ]
        rec = {"audience": a, "purpose": p, "granted_ts": ts}
        entries.append(rec)
        data[s] = entries
        _CONSENT_CACHE = data
        _CONSENT_CACHE_PATH = path
        _persist_consents_unlocked(path, data)
        return dict(rec)


def revoke_consent(
    subject: str,
    audience: Optional[str] = None,
    *,
    purpose: Optional[str] = None,
    hass=None,
) -> int:
    """Revoke consent grants for ``subject`` (optionally scoped to ``audience``
    and/or ``purpose``), persist atomically, and increment the consent epoch so
    all cached/delegated access is immediately invalidated."""
    global _CONSENT_CACHE, _CONSENT_CACHE_PATH, _CONSENT_EPOCH
    s = _norm(subject)
    a = _norm(audience) if audience is not None else None
    p = str(purpose).strip().lower() if purpose is not None else None
    if not s:
        return 0
    path = _consent_file(hass=hass)
    with _CONSENT_LOCK:
        try:
            data = _load_consents_unlocked(path, strict=True)
        except Exception as exc:
            # Store unreadable: aborting keeps every subject's grants intact rather
            # than persisting a wrongly-empty set (a revoke that silently wipes
            # others, or no-ops while reporting a count).
            _LOGGER.warning(
                "privacy_guard: consent revoke for %r aborted; store unreadable (%s)",
                s, exc)
            return 0
        existing = data.get(s, [])
        kept = []
        removed = 0
        for e in existing:
            match_aud = (a is None) or (e["audience"] == a)
            match_purp = (p is None) or (e["purpose"] == p)
            if match_aud and match_purp:
                removed += 1
            else:
                kept.append(e)
        if kept:
            data[s] = kept
        else:
            data.pop(s, None)
        _CONSENT_EPOCH += 1
        _CONSENT_CACHE = data
        _CONSENT_CACHE_PATH = path
        _persist_consents_unlocked(path, data)
        return removed


def list_consents(subject: Optional[str] = None, *, hass=None) -> list[dict[str, Any]]:
    """List active persisted consent grants (optionally filtered by ``subject``)."""
    path = _consent_file(hass=hass)
    with _CONSENT_LOCK:
        data = _load_consents_unlocked(path)
    if subject is not None:
        s = _norm(subject)
        return [{"subject": s, **e} for e in data.get(s, [])]
    out: list[dict[str, Any]] = []
    for s, entries in sorted(data.items()):
        for e in entries:
            out.append({"subject": s, **e})
    return out


def clear_consents(hass=None) -> None:
    """Clear all persisted consents (for admin reset / tests) and bump epoch."""
    global _CONSENT_CACHE, _CONSENT_CACHE_PATH, _CONSENT_EPOCH
    path = _consent_file(hass=hass)
    with _CONSENT_LOCK:
        _CONSENT_EPOCH += 1
        _CONSENT_CACHE = {}
        _CONSENT_CACHE_PATH = path
        try:
            if os.path.isfile(path):
                os.remove(path)
        except Exception:
            pass


def consented_audiences(
    subject: str,
    *,
    purpose: str = "",
    classification: str = PERSONAL,
    hass=None,
) -> frozenset[str]:
    """Return the set of audiences currently consented to view ``subject``'s data
    for ``purpose``. For ``SENSITIVE`` data, an explicit non-empty matching
    ``purpose`` is required; for ``PERSONAL`` data, either an exact ``purpose``
    grant or a general (``""``) personal grant applies."""
    s = _norm(subject)
    if not s:
        return frozenset()
    p = str(purpose or "").strip().lower()
    path = _consent_file(hass=hass)
    with _CONSENT_LOCK:
        entries = list(_load_consents_unlocked(path).get(s, []))
    out: set[str] = set()
    for e in entries:
        ep = e.get("purpose", "")
        if classification == SENSITIVE:
            if p and ep == p:
                out.add(e["audience"])
        else:
            if ep == "" or (p and ep == p):
                out.add(e["audience"])
    return frozenset(out)


def _record_privacy_provenance(
    hass,
    *,
    allowed: bool,
    subject: str,
    audience: str,
    classification: str,
    purpose: str,
    surface: str,
    reason: str,
) -> None:
    """Record a bounded ``kernel.provenance.Provenance`` entry for a privacy
    disclosure decision (#M3). Observe-only, never raises."""
    if hass is None:
        return
    try:
        p = _prov.record(
            {
                "allowed": bool(allowed),
                "subject": subject or "household",
                "audience": audience or "unknown",
                "classification": classification,
                "purpose": purpose or "",
                "surface": surface or "unknown",
                "reason": reason,
            },
            source=f"privacy_guard:{surface or 'default'}",
            confidence=1.0,
            model="kernel.privacy.can_disclose",
            corroboration=(classification, "allow" if allowed else "deny"),
        )
        with _PROVENANCE_LOCK:
            store = hass.data.setdefault(DOMAIN, {})
            ring = store.get(_PROVENANCE_KEY)
            if not isinstance(ring, _deque):
                ring = _deque(ring or (), maxlen=_PROVENANCE_MAX)
                store[_PROVENANCE_KEY] = ring
            ring.append(p)
    except Exception:  # pragma: no cover - defensive
        pass


def recent_privacy_provenance(hass, limit: int = 50) -> list[dict[str, Any]]:
    """Return recent privacy disclosure provenance dicts (#M3)."""
    try:
        with _PROVENANCE_LOCK:
            ring = (hass.data.get(DOMAIN) or {}).get(_PROVENANCE_KEY) or ()
            items = list(ring)[-max(1, int(limit)):]
        return [p.to_dict() for p in items]
    except Exception:
        return []


def requester_audience(requester: Any) -> Optional[str]:
    """Extract normalized audience string from ``None``, ``str``,
    ``Identification``, or ``IdentityResolution``. Unknown/contested -> None."""
    if requester is None:
        return None
    if isinstance(requester, str):
        norm = _norm(requester)
        return None if norm in _UNKNOWN_AUDIENCES else norm
    if hasattr(requester, "effective_subject"):
        subj = requester.effective_subject
        norm = _norm(subj) if subj else ""
        return None if norm in _UNKNOWN_AUDIENCES else norm
    if hasattr(requester, "person") and hasattr(requester, "known"):
        if not getattr(requester, "known", False):
            return None
        norm = _norm(getattr(requester, "person", ""))
        return None if norm in _UNKNOWN_AUDIENCES else norm
    return None


def can_disclose(
    hass,
    *,
    subject: Optional[str],
    audience: Any,
    classification: str = PERSONAL,
    purpose: str = "",
    owner: Optional[str] = None,
    surface: str = "",
    record_prov: bool = True,
) -> bool:
    """Fail-closed M3 privacy disclosure gate.

    - PUBLIC / HOUSEHOLD data is always disclosable (even to unknown requesters).
    - PERSONAL / SENSITIVE data requires a known ``audience`` that is either the
      ``subject`` itself, explicitly consented for ``purpose`` (not revoked), or
      (for PERSONAL only) the explicit ``owner``.
    - Missing / unknown ``audience`` is **restricted** (denied for PERSONAL /
      SENSITIVE), never permissive.
    - Active ``DelegatedScope`` strictly caps audience, purpose, classification,
      and is immediately invalidated if ``revoke_consent()`` bumped the epoch.
    """
    cls_raw = str(classification or "").strip().lower()
    cls = cls_raw if cls_raw in _CLASSIFICATION_RANK else SENSITIVE
    subj = _norm(subject)
    if subj in _SHARED_SUBJECTS and cls in (PUBLIC, HOUSEHOLD):
        return True
    if cls in (PUBLIC, HOUSEHOLD):
        if record_prov:
            _record_privacy_provenance(
                hass, allowed=True, subject=subj, audience=requester_audience(audience) or "unknown",
                classification=cls, purpose=purpose, surface=surface, reason="shared_tier",
            )
        return True

    aud = requester_audience(audience)
    purp = str(purpose or "").strip().lower()

    # Enforce delegated sub-agent scope ceiling and consent-revocation invalidation.
    scope = _CURRENT_DELEGATED_SCOPE.get()
    if scope is not None:
        if scope.consent_epoch != current_consent_epoch():
            if record_prov:
                _record_privacy_provenance(
                    hass, allowed=False, subject=subj, audience=aud or "unknown",
                    classification=cls, purpose=purp, surface=surface, reason="delegated_consent_revoked",
                )
            return False
        if _CLASSIFICATION_RANK.get(cls, 3) > _CLASSIFICATION_RANK.get(scope.max_classification, 2):
            if record_prov:
                _record_privacy_provenance(
                    hass, allowed=False, subject=subj, audience=aud or "unknown",
                    classification=cls, purpose=purp, surface=surface, reason="delegated_classification_exceeded",
                )
            return False
        if scope.allowed_purposes is not None and purp not in scope.allowed_purposes:
            if record_prov:
                _record_privacy_provenance(
                    hass, allowed=False, subject=subj, audience=aud or "unknown",
                    classification=cls, purpose=purp, surface=surface, reason="delegated_purpose_exceeded",
                )
            return False
        if scope.parent_audience is None or aud != scope.parent_audience:
            if record_prov:
                _record_privacy_provenance(
                    hass, allowed=False, subject=subj, audience=aud or "unknown",
                    classification=cls, purpose=purp, surface=surface, reason="delegated_audience_exceeded",
                )
            return False

    # Missing / unknown requester is restricted, never permissive.
    if not aud:
        if record_prov:
            _record_privacy_provenance(
                hass, allowed=False, subject=subj, audience="unknown",
                classification=cls, purpose=purp, surface=surface, reason="unknown_requester_restricted",
            )
        return False

    consented = consented_audiences(subj, purpose=purp, classification=cls, hass=hass)
    item = _kp.DataItem(
        classification=cls,
        subject=subj,
        purpose=purp if cls == SENSITIVE else "",
        consented_audiences=consented,
        source=surface or "",
    )
    allowed = _kp.can_disclose(
        item,
        audience=aud,
        purpose=purp,
        owner=_norm(owner) if owner else "",
    )
    if record_prov:
        _record_privacy_provenance(
            hass,
            allowed=allowed,
            subject=subj,
            audience=aud,
            classification=cls,
            purpose=purp,
            surface=surface,
            reason="allowed" if allowed else "denied_by_privacy_policy",
        )
    return allowed


def can_announce_personal(
    hass,
    *,
    subject: Optional[str],
    classification: str = PERSONAL,
    purpose: str = "voice_announcement",
    surface: str = "voice",
) -> bool:
    """Check whether personal/sensitive data about ``subject`` may be spoken on
    a shared household speaker given who is currently home (#M3).

    Checks EVERY resident currently home (including ``subject`` so an active
    ``DelegatedScope`` is enforced even when alone). If any resident home does
    not have permission for ``subject`` + ``purpose``, returns ``False``."""
    cls_raw = str(classification or "").strip().lower()
    cls = cls_raw if cls_raw in _CLASSIFICATION_RANK else SENSITIVE
    if cls in (PUBLIC, HOUSEHOLD):
        return True
    subj = _norm(subject)
    if not subj or subj in _SHARED_SUBJECTS:
        return True
    try:
        from . import identity as _id
        home = [_norm(p) for p in _id._home_people(hass) if _norm(p)]
    except Exception:
        home = []
    if not home:
        # Nobody verified as the sole subject home -> restrict personal broadcast.
        _record_privacy_provenance(
            hass, allowed=False, subject=subj, audience="unknown",
            classification=cls, purpose=purpose, surface=surface,
            reason="no_verified_audience_for_personal_broadcast",
        )
        return False
    for person in home:
        if not can_disclose(
            hass,
            subject=subj,
            audience=person,
            classification=cls,
            purpose=purpose,
            surface=surface,
        ):
            return False
    return True
