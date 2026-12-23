"""M5 Acceptance Tests — Full cognitive continuity and safe resume (v9.276.0)."""
from __future__ import annotations

import json
import sqlite3
import pytest


@pytest.fixture
def kstate(load):
    return load("kernel.agency_state")


@pytest.fixture
def kjournal(load):
    return load("kernel.journal")


@pytest.fixture
def klh(load):
    return load("kernel.long_horizon")


@pytest.fixture
def cont(load):
    return load("continuity")


def test_v1_migration_and_corrupt_or_newer_schema_skipped(kstate, tmp_path):
    db = tmp_path / "agency.db"
    store = kstate.AgencyStore(db)
    # Valid v1 payload (no meta, schema_version=1)
    v1_payload = json.dumps({
        "schema_version": 1,
        "captured_ts": 1000.0,
        "mode": "normal",
        "commitments": [{"kind": "goal", "id": "g1", "label": "Keep house warm", "status": "active", "detail": ""}],
    })
    with sqlite3.connect(str(db)) as conn:
        conn.execute(
            "INSERT INTO agency_snapshots (captured_ts, schema_version, payload) VALUES (?,?,?)",
            (1000.0, 1, v1_payload),
        )
        # Corrupt JSON newer row
        conn.execute(
            "INSERT INTO agency_snapshots (captured_ts, schema_version, payload) VALUES (?,?,?)",
            (1100.0, 2, "{not-valid-json"),
        )
        # Future schema_version=99 row
        conn.execute(
            "INSERT INTO agency_snapshots (captured_ts, schema_version, payload) VALUES (?,?,?)",
            (1200.0, 99, json.dumps({"schema_version": 99, "captured_ts": 1200.0})),
        )
    loaded = store.load_latest()
    assert loaded is not None
    assert loaded.schema_version == 1
    assert loaded.goals[0].id == "g1"


def test_plan_step_classification_and_idempotent_only_recovery(kjournal, tmp_path):
    from types import SimpleNamespace
    ej = kjournal.ExecutionJournal(tmp_path / "journal.db")
    plan = SimpleNamespace(
        id="p1",
        correlation_id="corr-p1",
        steps=[
            SimpleNamespace(id="s_done", action="light.turn_on", idempotency_key=None),
            SimpleNamespace(id="s_fail", action="lock.lock", idempotency_key=None),
            SimpleNamespace(id="s_idem", action="light.turn_off", idempotency_key="k-1"),
            SimpleNamespace(id="s_non_idem", action="notify.mobile_app", idempotency_key=None),
            SimpleNamespace(id="s_pend", action="climate.set_temperature", idempotency_key=None),
        ],
    )
    ej.record_plan(plan)
    ej.start_step("p1", "s_done")
    ej.finish_step("p1", "s_done", kjournal.DONE)
    ej.start_step("p1", "s_fail")
    ej.finish_step("p1", "s_fail", kjournal.FAILED)
    ej.start_step("p1", "s_idem")
    ej.start_step("p1", "s_non_idem")

    bd = kjournal.classify_plan_steps(ej.steps("p1"))
    assert [s.step_id for s in bd.completed] == ["s_done"]
    assert [s.step_id for s in bd.failed] == ["s_fail"]
    assert {s.step_id for s in bd.uncertain} == {"s_idem", "s_non_idem"}
    assert [s.step_id for s in bd.pending] == ["s_pend"]

    # Idempotent-only recovery must replay s_idem but NOT blindly repeat s_non_idem.
    replayed_ids = []
    rep = kjournal.recover(
        ej,
        verify=lambda step: False,
        act=lambda step: (replayed_ids.append(step.step_id) or True),
        require_idempotent=True,
    )
    assert replayed_ids == ["s_idem"]
    assert rep.replayed == 1
    assert rep.needs_replay == 1
    by_id = {s.step_id: s for s in ej.steps("p1")}
    assert by_id["s_idem"].status == kjournal.DONE
    assert by_id["s_non_idem"].status == kjournal.NEEDS_REPLAY


def test_expired_identity_and_authority_never_restored_as_valid(kstate):
    snap = kstate.capture(
        mode="normal",
        goals=[{"id": "g1", "label": "Lock up", "status": "active"}],
        cognitive=kstate.CognitiveContext(identity="Sam (resident)", intent="Lock up"),
        now=lambda: 1000.0,
    )
    decision = kstate.evaluate_resume(
        snap,
        identity_meta={"subject": "sam", "authenticated": True, "expires_at": 900.0},
        authority_meta={"grant_id": "a1", "expires_at": 950.0},
        now=1050.0,
    )
    assert decision.stale_identity_stripped is True
    assert decision.stale_authority_stripped is True
    assert decision.classification == kstate.RESUME_CONFIRM
    assert "confirmation" in decision.explanation.lower()
    assert decision.confidence < 1.0
    assert decision.uncertainty


def test_delegation_authority_budget_and_expiry_checked(kstate):
    snap = kstate.capture(mode="normal", goals=[{"id": "g1", "label": "Audit", "status": "active"}], now=lambda: 1000.0)
    decision = kstate.evaluate_resume(
        snap,
        delegations=[
            {"id": "d_exp", "expires_at": 900.0, "authority_valid": True, "budget_remaining": 5},
            {"id": "d_bud", "expires_at": 2000.0, "authority_valid": True, "budget_remaining": 0},
            {"id": "d_auth", "expires_at": 2000.0, "authority_valid": False, "budget_remaining": 5},
            {"id": "d_rev", "expires_at": 2000.0, "revoked": True, "budget_remaining": 5},
        ],
        now=1050.0,
    )
    assert decision.classification == kstate.RESUME_CONFIRM
    assert len(decision.delegation_issues) == 4
    assert any("d_exp: expired" in x for x in decision.delegation_issues)
    assert any("d_bud: budget exhausted" in x for x in decision.delegation_issues)
    assert any("d_auth: invalid authority" in x for x in decision.delegation_issues)
    assert any("d_rev: revoked" in x for x in decision.delegation_issues)


def test_changed_ha_state_triggers_replan(kstate):
    snap = kstate.capture(mode="normal", goals=[{"id": "g1", "label": "Close garage", "status": "active"}], now=lambda: 1000.0)
    decision = kstate.evaluate_resume(
        snap,
        expected_ha_state={"cover.garage": "open", "lock.front": "locked"},
        live_ha_state={"cover.garage": "closed", "lock.front": "locked"},
        now=1050.0,
    )
    assert decision.classification == kstate.RESUME_REPLAN
    assert decision.changed_ha_entities == ("cover.garage: open->closed",)
    assert "re-planning" in decision.explanation.lower()


def test_long_horizon_and_cognitive_continuity_together(kstate, klh, cont, fake_hass, tmp_path):
    fake_hass.config.config_dir = str(tmp_path)
    fake_hass.states.set("cover.garage", "open")

    # Persist a snapshot + resume decision through continuity.boot_resume_decision.
    store = cont._store(fake_hass)
    snap = kstate.capture(
        mode="normal",
        goals=[{"id": "lh-1", "label": "Winterize pipes", "status": "active"}],
        cognitive=kstate.CognitiveContext(intent="Winterize pipes", plan="Check valves then insulate"),
        meta={"completeness": 0.8, "freshness_ts": 1000.0},
        now=lambda: 1000.0,
    )
    store.save(snap)

    # Reconcile long-horizon goal where m1 finished while down.
    persisted = klh.plan_goal("Winterize pipes", [
        klh.milestone("Close exterior valve", id="m1", status=klh.ACTIVE, now=900.0),
        klh.milestone("Insulate spigots", id="m2", status=klh.PENDING, now=900.0),
    ], id="lh-1", now=900.0)
    live = klh.plan_goal("Winterize pipes", [
        klh.milestone("Close exterior valve", id="m1", status=klh.DONE, now=1020.0),
        klh.milestone("Insulate spigots", id="m2", status=klh.PENDING, now=900.0),
    ], id="lh-1", now=1020.0)
    lh_rep = klh.reconcile_goal(persisted, live, now=1050.0)
    assert lh_rep.completed_while_down == ("m1",)
    assert lh_rep.live_progress == 0.5
    assert lh_rep.needs_replan is False

    # Safe resume when HA state matches and no stale auth/delegations.
    decision = cont.boot_resume_decision(
        fake_hass,
        expected_ha_state={"cover.garage": "open"},
        now=1050.0,
    )
    assert decision.classification == kstate.RESUME_SAFE
    assert "resuming" in decision.explanation.lower()

    # Decision was durably journaled in AgencyStore.
    journaled = cont.recent_resume_decisions(fake_hass, limit=5)
    assert len(journaled) >= 1
    assert journaled[0]["classification"] == kstate.RESUME_SAFE
    assert journaled[0]["explanation"] == decision.explanation


def test_boot_resume_decision_reads_live_journal_db(kstate, kjournal, cont, fake_hass, tmp_path):
    from types import SimpleNamespace
    import os
    jpath = cont.config_path_str("jarvis", "journal.db", hass=fake_hass)
    os.makedirs(os.path.dirname(jpath), exist_ok=True)
    # Seed a snapshot and a real journal.db with a non-idempotent RUNNING step
    cont._store(fake_hass).save(
        kstate.capture(mode="normal", goals=[{"id": "g1", "label": "Notify", "status": "active"}], now=lambda: 1000.0)
    )
    ej = kjournal.ExecutionJournal(jpath)
    ej.forget_plan("p-live")
    ej.record_plan(SimpleNamespace(
        id="p-live",
        correlation_id="c-live",
        steps=[SimpleNamespace(id="s1", action="notify.mobile_app", idempotency_key=None)],
    ))
    ej.start_step("p-live", "s1")

    decision = cont.boot_resume_decision(fake_hass, now=1050.0)
    ej.forget_plan("p-live")
    assert decision.classification == kstate.RESUME_CONFIRM
    assert decision.plan_breakdown is not None
    assert "s1" in decision.plan_breakdown["uncertain"]

    # Abandon classification & explanation when no snapshot exists.
    abandon_dec = kstate.evaluate_resume(None, now=1050.0)
    assert abandon_dec.classification == kstate.RESUME_ABANDON
    assert "abandoning" in abandon_dec.explanation.lower()
    assert abandon_dec.uncertainty


