"""M10 Acceptance Tests — Resilient local and remote compute (v9.281.0, MCU-GCR-001).

Each test maps to one M10 acceptance criterion. The subject is the pure
`kernel/resilience.py` task-class layer (capability matrix, local-first fallback,
bounded budgets/queues, provider-handover correlation & idempotency) plus its live
observe-only binder in `connectivity`. Nothing here flips an enforce switch; the
load-bearing invariants are that safety never needs an LLM, a local/deterministic
fallback never bypasses the authority gate, and a recovered provider never
double-acts.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def R(load):
    return load("kernel.resilience")


# 1. Cloud outage leaves essential local safety and deterministic operations available.
def test_cloud_outage_keeps_safety_and_deterministic_available(R):
    # Cloud down, local model down too — only the on-box deterministic floor is up.
    mh = {R.DETERMINISTIC: R.HEALTHY, R.LOCAL_MODEL: R.DOWN, R.CLOUD_MODEL: R.DOWN}

    safety = R.resolve_task(R.SAFETY, mh)
    assert safety.available is True
    assert safety.mode == R.DETERMINISTIC          # safety never needs an LLM
    assert safety.offline_unavailable is False

    device = R.resolve_task(R.DEVICE_CONTROL, mh)
    assert device.available is True
    assert device.mode == R.DETERMINISTIC          # intent engine still actuates

    env = R.offline_envelope(mh)
    assert R.SAFETY in env["available"] and R.DEVICE_CONTROL in env["available"]
    assert R.CONVERSATION in env["available"]      # degraded deterministic reply
    assert R.RESEARCH in env["unavailable"]        # needs cloud grounding — honest


# 2. Local model failure falls back safely (or asks for assistance / goes quiet).
def test_local_model_failure_falls_back_safely(R):
    # Local model down, cloud up: conversation falls through to the cloud model.
    mh = {R.DETERMINISTIC: R.HEALTHY, R.LOCAL_MODEL: R.DOWN, R.CLOUD_MODEL: R.HEALTHY}
    conv = R.resolve_task(R.CONVERSATION, mh)
    assert conv.available is True
    assert conv.mode == R.CLOUD_MODEL
    assert conv.degraded is True                   # not the preferred local mode

    # Both models down: conversation still answers deterministically (degraded),
    # but proactive suggestions have no deterministic floor → honestly unavailable.
    mh2 = {R.DETERMINISTIC: R.HEALTHY, R.LOCAL_MODEL: R.DOWN, R.CLOUD_MODEL: R.DOWN}
    conv2 = R.resolve_task(R.CONVERSATION, mh2)
    assert conv2.available is True and conv2.mode == R.DETERMINISTIC and conv2.degraded is True
    proactive = R.resolve_task(R.PROACTIVE, mh2)
    assert proactive.available is False and proactive.offline_unavailable is True
    assert proactive.mode is None


# 3. Provider return does not duplicate actuation (idempotent recovery).
def test_provider_return_does_not_duplicate_actuation(R):
    t = R.start_handoff("cycle-1", "act:lock.front:disarm", R.DEVICE_CONTROL, R.LOCAL_MODEL)
    # A fallback mode completed the work and settled the ticket.
    done = R.settle(t)
    assert done.settled is True
    # The recovered provider must NOT run the same work again.
    assert R.should_execute_on_return(done, settled_keys=[]) is False
    # Even an un-settled ticket is skipped if its idempotency key already settled.
    fresh = R.start_handoff("cycle-1", "act:lock.front:disarm", R.DEVICE_CONTROL, R.CLOUD_MODEL)
    assert R.should_execute_on_return(fresh, settled_keys={"act:lock.front:disarm"}) is False
    # A genuinely new task key still executes.
    other = R.start_handoff("cycle-2", "act:light.kitchen:on", R.DEVICE_CONTROL, R.CLOUD_MODEL)
    assert R.should_execute_on_return(other, settled_keys={"act:lock.front:disarm"}) is True


# 4. Timeouts / retries remain bounded.
def test_timeouts_and_retries_remain_bounded(R):
    for tc in R.TASK_CLASSES:
        b = R.budget_for(tc)
        plan = b.plan()
        assert plan, f"{tc} must plan at least one attempt"
        assert len(plan) <= b.max_attempts
        # Cumulative time never exceeds the hard ceiling.
        assert plan[-1]["end_ms"] <= b.max_total_ms
        assert b.total_budget_ms() <= b.max_total_ms
    # Safety fails toward protection fast: exactly one attempt, no retry loop.
    assert R.budget_for(R.SAFETY).max_attempts == 1
    # A ceiling that cannot fit all retries truncates them (still bounded).
    tight = R.Budget(timeout_ms=1000.0, max_retries=5, max_total_ms=2500.0)
    tp = tight.plan()
    assert len(tp) < tight.max_attempts and tp[-1]["end_ms"] <= 2500.0


# 5. Task correlation survives provider handover.
def test_task_correlation_survives_provider_handover(R):
    t0 = R.start_handoff("corr-42", "idem-42", R.CONVERSATION, R.LOCAL_MODEL)
    t1 = R.next_attempt(t0, R.CLOUD_MODEL)         # local failed → hand off to cloud
    assert t1.correlation_id == "corr-42"          # correlation preserved
    assert t1.idempotency_key == "idem-42"         # idempotency preserved
    assert t1.attempt == 1 and t1.mode == R.CLOUD_MODEL
    # A settled ticket is never advanced.
    assert R.next_attempt(R.settle(t1), R.LOCAL_MODEL).settled is True


# 6. Local fallback cannot bypass authority / privacy.
def test_local_fallback_cannot_bypass_authority(R):
    # Fully offline: device control falls to deterministic, but still carries the gate.
    mh = {R.DETERMINISTIC: R.HEALTHY, R.LOCAL_MODEL: R.DOWN, R.CLOUD_MODEL: R.DOWN}
    device = R.resolve_task(R.DEVICE_CONTROL, mh)
    assert device.mode == R.DETERMINISTIC
    assert device.authority_required is True       # the authority gate still runs offline
    assert R.resolve_task(R.SAFETY, mh).authority_required is True
    # The module exposes NO "authorized" verdict — resolution cannot grant authority.
    assert not hasattr(R, "authorize")
    assert "authorized" not in device.to_dict()


# 7. Media / work queues remain bounded under overload.
def test_work_queues_remain_bounded_under_overload(R):
    # Within capacity: accept, no eviction.
    assert R.admit(2, 5).accept is True
    # At capacity, reject_new drops the arrival (depth stays ≤ capacity).
    full_reject = R.admit(5, 5, R.REJECT_NEW)
    assert full_reject.accept is False and full_reject.evict_oldest is False
    # At capacity, drop_oldest accepts but evicts one (depth stays ≤ capacity).
    full_drop = R.admit(5, 5, R.DROP_OLDEST)
    assert full_drop.accept is True and full_drop.evict_oldest is True
    # Over capacity behaves the same (never grows the live queue).
    assert R.admit(9, 5, R.REJECT_NEW).accept is False
    # Capacity 0 disables the queue safely.
    assert R.admit(0, 0).accept is False


# 8. External compute outage does not lose canonical goals / permissions / journal.
def test_external_compute_outage_preserves_canonical_state(R):
    tiers = [
        R.Tier(name="haos-local", kind=R.LOCAL, health=R.HEALTHY, canonical=True),
        R.Tier(name="cloud-llm", kind=R.CLOUD, health=R.DOWN),
    ]
    # Canonical state is home and was never offloadable → the cloud outage can't lose it.
    assert R.canonical_integrity(tiers) is True
    assert R.can_offload(tiers[0]) is False
    assert R.is_offline_safe(tiers) is True
    # No canonical tier at all → integrity cannot be asserted (fail-closed False).
    assert R.canonical_integrity([R.Tier(name="cloud", kind=R.CLOUD)]) is False


# 9. The offline envelope matches the documented behaviour (README/LOCAL_PARITY).
def test_offline_envelope_matches_documented_behavior(R):
    # Cloud-only down (local model up): everything but cloud-only research is served.
    cloud_down = {R.DETERMINISTIC: R.HEALTHY, R.LOCAL_MODEL: R.HEALTHY, R.CLOUD_MODEL: R.DOWN}
    env = R.offline_envelope(cloud_down)
    assert set(env["available"]) == {
        R.SAFETY, R.DEVICE_CONTROL, R.CONVERSATION, R.PROACTIVE, R.VISION}
    assert env["unavailable"] == [R.RESEARCH]

    # Full offline (only the deterministic floor): just the classes with a floor.
    full_offline = {R.DETERMINISTIC: R.HEALTHY, R.LOCAL_MODEL: R.DOWN, R.CLOUD_MODEL: R.DOWN}
    env2 = R.offline_envelope(full_offline)
    assert set(env2["available"]) == {R.SAFETY, R.DEVICE_CONTROL, R.CONVERSATION}
    assert set(env2["unavailable"]) == {R.PROACTIVE, R.VISION, R.RESEARCH}
