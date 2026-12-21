"""M9 Acceptance Tests — Physical-world and multimodal continuity (v9.280.0)."""
from __future__ import annotations

import pytest


@pytest.fixture
def ksurf(load):
    return load("kernel.surfaces")


@pytest.fixture
def kenv(load):
    return load("kernel.environment")


@pytest.fixture
def kst(load):
    return load("kernel.space_time")


def test_voice_to_mobile_to_hud_handoff_preserves_requester_intent_and_id(ksurf):
    ix0 = ksurf.start_interaction(
        "ix-42", "media_player.kitchen", requester="alice", intent="check_calendar"
    )
    ix1 = ksurf.handoff(ix0, "mobile_app.alice_phone")
    ix2 = ksurf.handoff(ix1, "hud.office_wall")

    assert ksurf.is_same_interaction(ix0, ix2) is True
    assert ix2.interaction_id == "ix-42"
    assert ix2.requester == "alice"
    assert ix2.intent == "check_calendar"
    assert ix2.handoffs == 2
    assert ix2.previous_surface_id == "mobile_app.alice_phone"


def test_single_announcement_and_muted_or_unauthorized_surface_blocked(ksurf):
    arb = ksurf.DeliveryArbiter()
    s_muted = ksurf.Surface("media_player.den", kind=ksurf.VOICE, present=True, muted=True, authorized_users=("alice",))
    s_shared = ksurf.Surface(
        "media_player.kitchen",
        kind=ksurf.VOICE,
        present=True,
        muted=False,
        audience=("alice", "guest"),
        authorized_users=("alice",),
    )
    s_private = ksurf.Surface(
        "mobile_app.alice",
        kind=ksurf.MOBILE,
        present=True,
        muted=False,
        audience=("alice",),
        authorized_users=("alice",),
    )

    # Restricted info skips muted and shared-with-guest surfaces, delivering only to alice's private mobile.
    winner = arb.arbitrate_delivery(
        "evt-priv-1", [s_muted, s_shared, s_private], restricted=True, subject="alice"
    )
    assert winner is not None
    assert winner.surface_id == "mobile_app.alice"

    # Same event is NEVER announced twice.
    dup = arb.arbitrate_delivery(
        "evt-priv-1", [s_muted, s_shared, s_private], restricted=True, subject="alice"
    )
    assert dup is None

    # If only muted/unauthorized surfaces exist, restricted info is withheld (fail-closed None).
    none_winner = arb.arbitrate_delivery(
        "evt-priv-2", [s_muted, s_shared], restricted=True, subject="alice"
    )
    assert none_winner is None


def test_environmental_facts_provenance_freshness_and_stale_or_missing_excluded(kenv):
    bands = {kenv.TEMPERATURE: kenv.ComfortBand(68.0, 74.0, ideal=71.0)}
    fresh_r = kenv.Reading(
        kenv.TEMPERATURE, 71.0, area="living_room", entity_id="sensor.lr_temp",
        source="ha:zwave", observed_ts=1000.0, max_age_s=120.0, confidence=0.95,
        quality="good", availability=kenv.AVAIL_AVAILABLE, fact_kind=kenv.FACT_OBSERVATION,
    )
    stale_r = kenv.Reading(
        kenv.TEMPERATURE, 99.0, area="attic", entity_id="sensor.attic_temp",
        source="ha:ble", observed_ts=500.0, max_age_s=120.0, confidence=0.8,
        availability=kenv.AVAIL_AVAILABLE,
    )
    missing_r = kenv.Reading(
        kenv.TEMPERATURE, None, area="garage", entity_id="sensor.garage_temp",
        source="ha:zigbee", observed_ts=1000.0, availability=kenv.AVAIL_UNAVAILABLE,
    )

    res = kenv.assess_with_freshness(
        kenv.EnvironmentState((fresh_r, stale_r, missing_r)),
        bands=bands,
        now=1050.0,
    )
    assert res["fresh_count"] == 1
    assert res["has_degraded"] is True
    assert len(res["degraded_readings"]) == 2
    # Stale 99°F reading was NOT scored as normal fresh comfort!
    assert res["assessment"].comfort.overall == 1.0
    assert fresh_r.fact_kind == kenv.FACT_OBSERVATION
    assert set(kenv.FACT_KINDS) == {"observation", "inference", "prediction", "recommendation"}


def test_multimodal_correlation_freshness_identity_and_authority_boundary(kenv):
    ev_presence = kenv.MultimodalEvidence(
        modality="camera", source="cam.hall", observed_ts=1000.0, area="hall",
        confidence=0.85, identity_method="presence", subject="alice", max_age_s=60.0,
    )
    ev_stale_voice = kenv.MultimodalEvidence(
        modality="voice", source="sat.hall", observed_ts=800.0, area="hall",
        confidence=0.95, identity_method="voiceprint", subject="alice", max_age_s=60.0,
    )

    # Presence alone does NOT establish identity; stale voice is excluded; cannot bypass authority.
    tr = kenv.correlate_multimodal([ev_presence, ev_stale_voice], now=1020.0, area="hall", authority_granted=False)
    assert len(tr.fresh_evidence) == 1
    assert len(tr.stale_evidence) == 1
    assert tr.identity_established is False
    assert tr.can_act is False

    # Fresh identifying voiceprint establishes identity, still cannot act without authority_granted=True.
    ev_fresh_voice = kenv.MultimodalEvidence(
        modality="voice", source="sat.hall", observed_ts=1015.0, area="hall",
        confidence=0.92, identity_method="voiceprint", subject="alice", max_age_s=60.0,
    )
    tr2 = kenv.correlate_multimodal([ev_presence, ev_fresh_voice], now=1020.0, area="hall", authority_granted=False)
    assert tr2.identity_established is True
    assert tr2.inferred_subject == "alice"
    assert tr2.can_act is False


def test_spatial_routing_configured_graph_and_documented_fallback(kst):
    g = kst.SpatialGraph.from_adjacency(
        {"Kitchen": ["Hall"], "Hall": ["Living Room"], "Bedroom": []},
        floors={"Kitchen": "1", "Hall": "1", "Living Room": "1", "Bedroom": "2", "Office": "2"},
    )
    # Exact match
    assert g.route_area("Kitchen", ["Kitchen", "Hall"]) == ("Kitchen", "exact")
    # Nearest reachable graph hop
    assert g.route_area("Kitchen", ["Living Room", "Hall"]) == ("Hall", "graph_hop")
    # Same-floor fallback when disconnected
    assert g.route_area("Bedroom", ["Office"]) == ("Office", "same_floor")
    # Documented fallback when unknown/disconnected
    assert g.route_area("Garage", ["Office"], fallback_area="Hall") == ("Hall", "fallback")


def test_environmental_recommendations_respect_safety_and_authority(kenv):
    bands = {kenv.TEMPERATURE: kenv.ComfortBand(68.0, 74.0, ideal=71.0)}
    hot_r = kenv.Reading(
        kenv.TEMPERATURE, 82.0, area="living_room", entity_id="sensor.lr_temp",
        source="ha:zwave", observed_ts=1000.0, max_age_s=120.0,
    )
    # Safety active blocks recommendation
    res_safety = kenv.assess_with_freshness(
        kenv.EnvironmentState((hot_r,)), bands=bands, now=1010.0,
        safety_active=True, authority_granted=True,
    )
    recs_s = res_safety["assessment"].recommendations
    assert len(recs_s) == 1
    assert recs_s[0].fact_kind == kenv.FACT_RECOMMENDATION
    assert recs_s[0].blocked_by_safety is True
    assert recs_s[0].actionable is False
    assert res_safety["assessment"].actionable == ()

    # Missing authority blocks recommendation even when safety is clear
    res_auth = kenv.assess_with_freshness(
        kenv.EnvironmentState((hot_r,)), bands=bands, now=1010.0,
        safety_active=False, authority_granted=False,
    )
    recs_a = res_auth["assessment"].recommendations
    assert len(recs_a) == 1
    assert recs_a[0].blocked_by_authority is True
    assert recs_a[0].actionable is False
    assert res_auth["assessment"].actionable == ()


def test_fail_closed_unconfigured_surface_and_trace_provenance(ksurf, kenv):
    # Unconfigured surface (empty authorized_users) must fail closed for restricted delivery.
    unconfigured = ksurf.Surface("media_player.lobby", kind=ksurf.VOICE, present=True, muted=False)
    assert unconfigured.allows_restricted("alice") is False

    # Whitespace-only subject must not establish identity; trace serializes evidence provenance.
    ev_blank = kenv.MultimodalEvidence(
        modality="voice", source="sat.hall", observed_ts=1000.0, area="hall",
        confidence=0.9, identity_method="VOICEPRINT", subject="   ", max_age_s=60.0,
    )
    tr = kenv.correlate_multimodal([ev_blank], now=1010.0, area="hall", authority_granted=False)
    assert tr.identity_established is False
    d = tr.to_dict()
    assert len(d["fresh_evidence"]) == 1
    assert d["fresh_evidence"][0]["source"] == "sat.hall"
    assert d["fresh_evidence"][0]["modality"] == "voice"

