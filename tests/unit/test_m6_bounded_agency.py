"""M6 Acceptance Tests — Bounded agency and delegation (v9.277.0)."""
from __future__ import annotations

import pytest


@pytest.fixture
def kagency(load):
    return load("kernel.agency")


@pytest.fixture
def kcoord(load):
    return load("kernel.coordination")


@pytest.fixture
def kprio(load):
    return load("kernel.priority")


@pytest.fixture
def agent(load):
    return load("agent")


def test_wildcard_root_rejected_in_production_and_agent_uses_explicit_root(kagency, agent):
    with pytest.raises(ValueError, match="wildcard"):
        kagency.strict_root("jarvis", ("*",))
    with pytest.raises(ValueError):
        kagency.strict_root("jarvis", ())

    root_caps = agent._explicit_root_capabilities()
    assert "*" not in root_caps
    assert "control_device" in root_caps
    assert not (root_caps & (agent._SUBAGENT_DENY - agent._FRIDAY_GRANTS))

    # _agency_enforce uses explicit least-privilege root and narrows unknown tools away.
    ok, eff, reason = agent._agency_enforce("FRIDAY", {"control_device", "super_secret_unlisted_tool"}, 0)
    assert ok is True
    assert reason == "ok"
    assert eff == {"control_device"}


def test_capability_grant_strict_subset_across_operation_scope_and_risk(kagency):
    parent = kagency.CapabilityGrant("light.turn_on", target_scope="area.kitchen", risk_class="sensitive")
    # Exact match or narrower scope/risk allowed.
    assert kagency.is_subset_grant(
        kagency.CapabilityGrant("light.turn_on", target_scope="area.kitchen.island", risk_class="safe"),
        parent,
    ) is True
    # Widening risk rejected.
    assert kagency.is_subset_grant(
        kagency.CapabilityGrant("light.turn_on", target_scope="area.kitchen", risk_class="security"),
        parent,
    ) is False
    # Widening scope rejected.
    assert kagency.is_subset_grant(
        kagency.CapabilityGrant("light.turn_on", target_scope="*", risk_class="safe"),
        parent,
    ) is False
    # Different or wildcard operation rejected.
    assert kagency.is_subset_grant(
        kagency.CapabilityGrant("*", target_scope="area.kitchen", risk_class="safe"),
        parent,
    ) is False


def test_durable_lifecycle_subset_enforcement_and_restart_reconciliation(kagency, tmp_path):
    reg_path = str(tmp_path / "delegations.json")
    reg = kagency.DelegationRegistry(path=reg_path)

    parent = reg.register(
        holder="friday",
        capabilities=["control_device", "bulk_control"],
        parent_objective="Evening shutdown",
        scope="area.downstairs",
        risk_class="sensitive",
        requester="sam",
        privacy_purpose="home_control",
        budget=kagency.DelegationBudget(max_tokens=1000, max_actions=2, max_depth=2),
        ttl=120.0,
        now=1000.0,
    )
    did = parent["delegation_id"]
    reg.transition(did, kagency.APPROVED, now=1001.0)
    reg.transition(did, kagency.SPAWNED, now=1002.0)
    reg.transition(did, kagency.ACTIVE, now=1003.0)

    # Child cannot add tools, widen scope, or widen risk.
    with pytest.raises(ValueError, match="widen capabilities"):
        reg.register(
            holder="sub",
            capabilities=["control_device", "lock.unlock"],
            parent_objective="Evening shutdown",
            parent_id=did,
            scope="area.downstairs",
            risk_class="safe",
            now=1004.0,
        )
    with pytest.raises(ValueError, match="widen risk_class"):
        reg.register(
            holder="sub",
            capabilities=["control_device"],
            parent_objective="Evening shutdown",
            parent_id=did,
            scope="area.downstairs",
            risk_class="security",
            now=1004.0,
        )
    with pytest.raises(ValueError, match="widen scope"):
        reg.register(
            holder="sub",
            capabilities=["control_device"],
            parent_objective="Evening shutdown",
            parent_id=did,
            scope="*",
            risk_class="safe",
            now=1004.0,
        )

    # Valid narrowed child succeeds.
    child = reg.register(
        holder="sub_lights",
        capabilities=["control_device"],
        parent_objective="Evening shutdown",
        parent_id=did,
        scope="area.downstairs.living_room",
        risk_class="safe",
        requester="sam",
        privacy_purpose="home_control",
        now=1005.0,
    )
    cid = child["delegation_id"]
    reg.transition(cid, kagency.APPROVED, now=1005.0)
    reg.transition(cid, kagency.ACTIVE, now=1005.0)

    # Reload from disk and reconcile on restart (active delegations safely reconciled).
    reg2 = kagency.DelegationRegistry(path=reg_path)
    rec = reg2.reconcile_on_restart(now=1200.0)
    assert did in rec["expired"]
    assert cid in rec["expired"]
    ok, reason = reg2.can_act(cid, "control_device", now=1200.0)
    assert ok is False
    assert "expired" in reason


def test_cancellation_revocation_cascade_budget_exhaustion_and_attribution(kagency):
    reg = kagency.DelegationRegistry()
    p = reg.register(
        holder="parent_agent",
        capabilities=["control_device"],
        parent_objective="Turn off lights",
        requester="alice",
        budget=kagency.DelegationBudget(max_tokens=500, max_actions=2, max_depth=2),
        ttl=60.0,
        now=1000.0,
    )
    pid = p["delegation_id"]
    reg.transition(pid, kagency.APPROVED, now=1000.0)
    reg.transition(pid, kagency.ACTIVE, now=1000.0)

    c = reg.register(
        holder="child_agent",
        capabilities=["control_device"],
        parent_objective="Turn off lights",
        parent_id=pid,
        requester="alice",
        budget=kagency.DelegationBudget(max_tokens=500, max_actions=2, max_depth=2),
        ttl=60.0,
        now=1001.0,
    )
    cid = c["delegation_id"]
    reg.transition(cid, kagency.APPROVED, now=1001.0)
    reg.transition(cid, kagency.ACTIVE, now=1001.0)

    # Action and cost attribution recorded cleanly.
    attr = reg.record_action(cid, "control_device", tokens=200, cost_usd=0.004, now=1002.0)
    assert attr["delegation_id"] == cid
    assert attr["parent_objective"] == "Turn off lights"
    assert attr["child"] == "child_agent"
    assert attr["cost_usd"] == 0.004

    reg.record_action(cid, "control_device", tokens=200, cost_usd=0.004, now=1003.0)
    # 3rd action blocked by action budget exhaustion (max_actions=2).
    with pytest.raises(PermissionError, match="action budget exhausted"):
        reg.record_action(cid, "control_device", tokens=50, now=1004.0)

    # Parent cancellation cascades to child.
    c2 = reg.register(
        holder="child_2",
        capabilities=["control_device"],
        parent_objective="Turn off lights",
        parent_id=pid,
        now=1005.0,
    )
    c2id = c2["delegation_id"]
    cancelled = reg.cancel(pid, now=1006.0)
    assert pid in cancelled
    assert c2id in cancelled
    assert reg.can_act(c2id, "control_device", now=1006.0)[0] is False


def test_peer_coordinator_prevents_double_actuation_and_expires_failed_claims(kcoord, kprio):
    coord = kcoord.PeerCoordinator()
    b1 = kcoord.Bid(agency_id="friday", objective="close_garage", cost=2.0, tier=kprio.LIFE_SAFETY, confidence=0.9)
    b2 = kcoord.Bid(agency_id="homer", objective="close_garage", cost=1.0, tier=kprio.CONVENIENCE, confidence=0.95)

    claim = coord.submit_bids("close_garage", [b1, b2], budget=5.0, lease_s=30.0, now=1000.0)
    assert claim.winner == "friday"
    assert claim.status == kcoord.CLAIMED

    # Non-winner cannot execute; winner acquires exclusive execution lock once.
    assert coord.begin_execute("close_garage", "homer", now=1001.0) is False
    assert coord.begin_execute("close_garage", "friday", now=1001.0) is True
    assert coord.begin_execute("close_garage", "friday", now=1002.0) is False  # no duplicate actuation

    # Submitting new bids while lease is active returns existing claim (no double-award).
    claim_again = coord.submit_bids("close_garage", [b2], budget=5.0, lease_s=30.0, now=1010.0)
    assert claim_again.winner == "friday"
    assert kcoord.would_double_actuate(coord.active_claims()) is False

    # After lease expires (1035.0 >= 1030.0), failed claim expires safely and homer can claim & settle.
    reclaim = coord.submit_bids("close_garage", [b2], budget=5.0, lease_s=30.0, now=1035.0)
    assert reclaim.winner == "homer"
    assert coord.begin_execute("close_garage", "homer", now=1036.0) is True
    settled = coord.settle_claim("close_garage", "homer", success=True)
    assert settled.status == kcoord.SETTLED
    assert coord.active_claims() == []


def test_revocation_non_active_budget_clamping_and_requester_purpose_propagation(kagency):
    reg = kagency.DelegationRegistry()
    p = reg.register(
        holder="friday",
        capabilities=["control_device"],
        parent_objective="Secure home",
        requester="alice",
        privacy_purpose="home_control",
        budget=kagency.DelegationBudget(max_tokens=400, max_actions=3, max_retries=1, max_depth=2),
        ttl=100.0,
        now=1000.0,
    )
    pid = p["delegation_id"]
    # Unapproved/non-active delegation cannot act.
    ok, reason = reg.can_act(pid, "control_device", now=1001.0)
    assert ok is False
    assert "must be active" in reason

    reg.transition(pid, kagency.APPROVED, now=1001.0)
    reg.transition(pid, kagency.ACTIVE, now=1002.0)

    # Child cannot change requester or privacy purpose.
    with pytest.raises(ValueError, match="requester"):
        reg.register(holder="c", capabilities=["control_device"], parent_objective="x", parent_id=pid, requester="bob", now=1003.0)
    with pytest.raises(ValueError, match="privacy_purpose"):
        reg.register(holder="c", capabilities=["control_device"], parent_objective="x", parent_id=pid, privacy_purpose="billing", now=1003.0)

    # Child budget is clamped to parent's budget even if child requests more.
    c = reg.register(
        holder="c",
        capabilities=["control_device"],
        parent_objective="x",
        parent_id=pid,
        budget=kagency.DelegationBudget(max_tokens=99999, max_actions=50, max_retries=10, max_depth=5),
        now=1003.0,
    )
    assert c["requester"] == "alice"
    assert c["privacy_purpose"] == "home_control"
    assert c["budget"]["max_tokens"] == 400
    assert c["budget"]["max_actions"] == 3
    assert c["budget"]["max_retries"] == 1

    cid = c["delegation_id"]
    reg.transition(cid, kagency.APPROVED, now=1004.0)
    reg.transition(cid, kagency.ACTIVE, now=1004.0)
    # Revoking parent cascades to child and blocks further action.
    rev = reg.revoke(pid, now=1005.0)
    assert pid in rev and cid in rev
    ok2, reason2 = reg.can_act(cid, "control_device", now=1005.0)
    assert ok2 is False
    assert "revoked" in reason2

