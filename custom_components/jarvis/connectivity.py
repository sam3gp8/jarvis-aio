"""
JARVIS Connectivity Circuit Breaker (v5.9.06).

Tracks whether a configured cloud LLM provider is reachable so JARVIS can:
  1. Avoid wasting 5-10s on doomed network calls when already known-offline.
  2. Degrade gracefully to local-only handling during outages.
  3. Recover automatically once connectivity returns.

Classic circuit-breaker semantics:
  - CLOSED   → LLM believed healthy; calls allowed.
  - OPEN     → recent failures; calls skipped, straight to local fallback.
  - HALF_OPEN→ cooldown elapsed; allow ONE probe call to test recovery.

State is process-local (resets on HA restart), which is the correct scope:
connectivity is a runtime condition, not persistent config.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from threading import Lock

_LOGGER = logging.getLogger(__name__)

# Tuning
_FAILURE_THRESHOLD = 2       # consecutive failures before opening the breaker
_OPEN_COOLDOWN = 60.0        # seconds to stay OPEN before allowing a probe
_HALF_OPEN_MAX_PROBES = 1    # probe calls allowed in HALF_OPEN

# States
_CLOSED = "closed"
_OPEN = "open"
_HALF_OPEN = "half_open"


@dataclass
class _BreakerState:
    state: str = _CLOSED
    consecutive_failures: int = 0
    opened_at: float = 0.0
    half_open_probes: int = 0
    last_success: float = 0.0
    last_failure: float = 0.0
    total_failures: int = 0
    total_successes: int = 0
    lock: Lock = field(default_factory=Lock)


_BREAKER = _BreakerState()


# ── Phase Z shadow: resilient compute federation (observe-only) ────────────────
# At each breaker transition (cloud reachable ↔ not) fold the real breaker health
# into the kernel resilience model and log the would-be compute-tier policy: which
# tier it would run on (always LOCAL — local-first), whether JARVIS stays
# offline-safe (always yes — the canonical brain is home under the HA integration),
# and whether CLOUD is available as a *disposable* offload target. This makes the
# HAOS boundary observable against the live breaker: the canonical tier is never an
# offload target, and an all-down fleet falls back home rather than failing.
# Observe-only: the model carries no actuator and the breaker's own CLOSED/OPEN
# decision is unchanged — this only adds a log line and never raises. Kill-switched
# (RESILIENCE_SHADOW / the `resilience_shadow` config key). Pure→shadow rung for
# the `resilience` primitive (roadmap Phase Z).
RESILIENCE_SHADOW = True


def _resilience_enabled() -> bool:
    if not RESILIENCE_SHADOW:
        return False
    try:
        from . import jarvis_config
        if jarvis_config.get("resilience_shadow", True) is False:
            return False
    except Exception:  # noqa: BLE001
        pass
    return True


def _emit_resilience_shadow(*, cloud_online: bool) -> None:
    """Log what the kernel resilience policy WOULD choose given the real breaker
    health (local canonical tier + a cloud tier healthy iff the breaker is closed).

    Observe-only — the model drives nothing and the breaker's verdict is unchanged;
    any failure is swallowed, never propagated into the caller. Phase Z shadow."""
    if not _resilience_enabled():
        return
    try:
        from .kernel import resilience

        tiers = [
            resilience.Tier(name="haos-local", kind=resilience.LOCAL,
                            health=resilience.HEALTHY, canonical=True),
            resilience.Tier(
                name="cloud-llm", kind=resilience.CLOUD,
                health=resilience.HEALTHY if cloud_online else resilience.DOWN),
        ]
        _LOGGER.info("resilience(shadow): %s", resilience.summarize(tiers))
        # M10 observe-only: fold the real breaker health into the task-class
        # capability matrix and log the honest offline envelope — which classes of
        # work are still served (and by which mode) with the cloud down. The on-box
        # deterministic floor and local model stay up; only the cloud mode drops.
        mode_health = {
            resilience.DETERMINISTIC: resilience.HEALTHY,
            resilience.LOCAL_MODEL: resilience.HEALTHY,
            resilience.CLOUD_MODEL: (
                resilience.HEALTHY if cloud_online else resilience.DOWN),
        }
        env = resilience.offline_envelope(mode_health)
        _LOGGER.info("resilience(shadow) envelope: available=%s unavailable=%s",
                     env.get("available"), env.get("unavailable"))
    except Exception:  # noqa: BLE001
        _LOGGER.debug("resilience shadow skipped", exc_info=True)


def allow_request() -> bool:
    """
    Return True if an LLM call should be attempted.

    - CLOSED    → always allow.
    - OPEN      → allow only if cooldown elapsed (transitions to HALF_OPEN).
    - HALF_OPEN → allow up to _HALF_OPEN_MAX_PROBES probe(s).
    """
    with _BREAKER.lock:
        now = time.time()
        st = _BREAKER.state

        if st == _CLOSED:
            return True

        if st == _OPEN:
            if (now - _BREAKER.opened_at) >= _OPEN_COOLDOWN:
                _BREAKER.state = _HALF_OPEN
                _BREAKER.half_open_probes = 0
                _LOGGER.info("Connectivity: cooldown elapsed, probing LLM (half-open)")
                # fall through to half-open handling
            else:
                return False

        # HALF_OPEN (either just transitioned or already there)
        if _BREAKER.half_open_probes < _HALF_OPEN_MAX_PROBES:
            _BREAKER.half_open_probes += 1
            return True
        return False


def record_success() -> None:
    """Call after a successful LLM response. Closes the breaker."""
    with _BREAKER.lock:
        now = time.time()
        was_down = _BREAKER.state != _CLOSED
        _BREAKER.state = _CLOSED
        _BREAKER.consecutive_failures = 0
        _BREAKER.half_open_probes = 0
        _BREAKER.last_success = now
        _BREAKER.total_successes += 1
        if was_down:
            _LOGGER.info("Connectivity: LLM reachable again — breaker closed")
    # Phase Z shadow: on a real recovery transition, observe the resilience policy
    # with cloud healthy again (outside the lock — it only logs). Observe-only.
    if was_down:
        _emit_resilience_shadow(cloud_online=True)


def record_failure() -> None:
    """Call after a failed LLM call. May open the breaker."""
    with _BREAKER.lock:
        now = time.time()
        prev_state = _BREAKER.state
        _BREAKER.consecutive_failures += 1
        _BREAKER.last_failure = now
        _BREAKER.total_failures += 1

        if _BREAKER.state == _HALF_OPEN:
            # Probe failed — re-open immediately
            _BREAKER.state = _OPEN
            _BREAKER.opened_at = now
            _BREAKER.half_open_probes = 0
            _LOGGER.warning("Connectivity: probe failed — breaker re-opened")
        elif _BREAKER.consecutive_failures >= _FAILURE_THRESHOLD:
            if _BREAKER.state != _OPEN:
                _LOGGER.warning(
                    "Connectivity: %d consecutive LLM failures — breaker OPEN "
                    "(local-only mode for %ds)",
                    _BREAKER.consecutive_failures, int(_OPEN_COOLDOWN),
                )
            _BREAKER.state = _OPEN
            _BREAKER.opened_at = now
        opened = prev_state != _OPEN and _BREAKER.state == _OPEN
    # Phase Z shadow: on a real transition INTO the open state (cloud now down),
    # observe the resilience policy — JARVIS stays offline-safe on the local
    # canonical tier and cloud drops out as an offload target. Observe-only.
    if opened:
        _emit_resilience_shadow(cloud_online=False)


def is_online() -> bool:
    """Best-effort: True if the LLM is believed reachable (breaker closed)."""
    with _BREAKER.lock:
        return _BREAKER.state == _CLOSED


def is_offline() -> bool:
    """True if the breaker is OPEN (known degraded)."""
    with _BREAKER.lock:
        return _BREAKER.state == _OPEN


def status() -> dict:
    """Snapshot for diagnostics / agent introspection."""
    with _BREAKER.lock:
        now = time.time()
        cooldown_remaining = 0
        if _BREAKER.state == _OPEN:
            cooldown_remaining = max(0, int(_OPEN_COOLDOWN - (now - _BREAKER.opened_at)))
        return {
            "state": _BREAKER.state,
            "online": _BREAKER.state == _CLOSED,
            "consecutive_failures": _BREAKER.consecutive_failures,
            "cooldown_remaining_s": cooldown_remaining,
            "total_failures": _BREAKER.total_failures,
            "total_successes": _BREAKER.total_successes,
            "last_success_ago_s": int(now - _BREAKER.last_success) if _BREAKER.last_success else None,
            "last_failure_ago_s": int(now - _BREAKER.last_failure) if _BREAKER.last_failure else None,
        }


def reset() -> None:
    """Force-close the breaker (e.g. manual override or test)."""
    with _BREAKER.lock:
        _BREAKER.state = _CLOSED
        _BREAKER.consecutive_failures = 0
        _BREAKER.half_open_probes = 0
        _LOGGER.info("Connectivity: breaker manually reset to closed")
