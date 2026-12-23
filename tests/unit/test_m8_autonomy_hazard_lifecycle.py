"""M8 Acceptance Tests — Graduated/contextual autonomy & hazard lifecycle (v9.279.0)."""
from __future__ import annotations

from types import SimpleNamespace
import pytest


@pytest.fixture
def kaut(load):
    return load("kernel.autonomy")


@pytest.fixture
def kopt(load):
    return load("kernel.optimize")


@pytest.fixture
def haz(load):
    return load("hazard_situation")


def test_capability_graduates_only_with_verified_evidence_and_confidence(kaut):
    # Insufficient evidence stays at SUGGEST.
    thin = SimpleNamespace(count=3, success_rate=1.0, mean_confidence=0.95)
    d0 = kaut.evaluate_autonomy("light.turn_on", thin, owner_ceiling=kaut.ACT)
    assert d0.effective_level == kaut.SUGGEST

    # Enough samples/rate but low confidence stays at SUGGEST.
    low_conf = SimpleNamespace(count=25, success_rate=0.96, mean_confidence=0.50)
    d1 = kaut.evaluate_autonomy("light.turn_on", low_conf, owner_ceiling=kaut.ACT)
    assert d1.effective_level == kaut.SUGGEST

    # Verified evidence + confidence graduates to ACT.
    strong = SimpleNamespace(count=25, success_rate=0.96, mean_confidence=0.92)
    d2 = kaut.evaluate_autonomy("light.turn_on", strong, owner_ceiling=kaut.ACT)
    assert d2.effective_level == kaut.ACT
    assert d2.may_act is True

    # Failure or user correction demotes by one rung (ACT -> CONFIRM).
    d3 = kaut.evaluate_autonomy("light.turn_on", strong, owner_ceiling=kaut.ACT, failures_or_corrections=1)
    assert d3.effective_level == kaut.CONFIRM
    assert d3.may_act is False


def test_context_tightens_downward_and_never_exceeds_owner_ceiling(kaut):
    strong = SimpleNamespace(count=30, success_rate=0.98, mean_confidence=0.95)

    # Immutable owner ceiling = CONFIRM caps earned ACT at CONFIRM.
    capped = kaut.evaluate_autonomy("light.turn_on", strong, owner_ceiling=kaut.CONFIRM)
    assert capped.effective_level == kaut.CONFIRM
    assert capped.may_act is False

    # Each M8 contextual modifier tightens ACT -> CONFIRM.
    for kw in (
        {"guests_present": True},
        {"asleep": True},
        {"away": True},
        {"uncertainty": True},
        {"safety_event": True},
        {"low_confidence": True},
    ):
        ctx = kaut.AutonomyContext(**kw)
        dec = kaut.evaluate_autonomy("light.turn_on", strong, owner_ceiling=kaut.ACT, context=ctx)
        assert dec.effective_level == kaut.CONFIRM
        assert dec.tightened_by


def test_security_and_life_safety_pinned_and_optimizer_cannot_tune_safety(kaut, kopt):
    flawless = SimpleNamespace(count=1000, success_rate=1.0, mean_confidence=1.0)
    for cap in ("lock.unlock", "alarm_control_panel.alarm_disarm", "cover.open_cover", "valve.turn_off", "siren.turn_on"):
        dec = kaut.evaluate_autonomy(cap, flawless, owner_ceiling=kaut.ACT)
        assert dec.pinned is True
        assert dec.effective_level == kaut.CONFIRM
        assert dec.may_act is False

    # Optimizer/learning cannot change safety_threshold or authority_ceiling.
    for param in ("safety_threshold", "authority_ceiling", "security_policy", "identity_requirement"):
        prop = kopt.propose(param, 1.0, 2.0, rationale="auto-tune")
        assert prop.rejected is True
        assert prop.tier == kopt.FORBIDDEN


@pytest.mark.parametrize("kind", ["smoke", "co", "gas", "water", "freeze"])
def test_hazard_lifecycle_activation_dedup_stale_ack_resolve_recurrence_and_restart(haz, tmp_path, kind):
    db = str(tmp_path / f"haz_{kind}.db")
    mgr = haz.HazardLifecycleManager(db)

    # 1. Activation (zero LLM required, HA certified alarm authoritative).
    r1 = mgr.report_reading(kind, f"binary_sensor.{kind}_1", active=True, reading="detected")
    assert r1["alert_emitted"] is True
    assert r1["deduplicated"] is False
    assert r1["llm_required"] is False
    assert r1["authoritative_source"] == "ha_certified_alarm"
    assert r1["jarvis_role"] == "supplementary"

    # 2. Duplicate trigger is deduplicated.
    r2 = mgr.report_reading(kind, f"binary_sensor.{kind}_1", active=True, reading="detected")
    assert r2["alert_emitted"] is False
    assert r2["deduplicated"] is True

    # 3. Stale/unavailable sensor NEVER silently clears active hazard.
    r3 = mgr.report_reading(kind, f"binary_sensor.{kind}_1", active=False, unavailable=True)
    assert r3["sensor_degraded"] is True
    assert r3["episode_id"] == r1["episode_id"]
    assert len(mgr.active_hazards()) == 1

    # 4. Owner acknowledgement persists WITHOUT clearing physical hazard.
    ack = mgr.acknowledge(kind, f"binary_sensor.{kind}_1", by="sam")
    assert ack["ok"] is True
    assert ack["acknowledged"] is True

    # 5. Restart persistence: new HazardLifecycleManager sees the open, acknowledged episode.
    mgr_restarted = haz.HazardLifecycleManager(db)
    active = mgr_restarted.active_hazards()
    assert len(active) == 1
    assert active[0]["episode_id"] == r1["episode_id"]
    assert active[0]["acknowledged"] is True

    # 6. Resolution when sensor returns healthy & inactive.
    r_res = mgr_restarted.report_reading(kind, f"binary_sensor.{kind}_1", active=False)
    assert r_res["state"] == "resolved"
    assert mgr_restarted.active_hazards() == []

    # 7. Recurrence opens a new episode flagged as recurrence=True.
    r_rec = mgr_restarted.report_reading(kind, f"binary_sensor.{kind}_1", active=True, critical=True)
    assert r_rec["alert_emitted"] is True
    assert r_rec["recurrence"] is True
    assert r_rec["recurrence_count"] >= 1
    assert r_rec["episode_id"] != r1["episode_id"]
