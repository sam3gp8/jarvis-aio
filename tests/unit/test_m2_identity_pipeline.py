"""M2 Identity Assertion Pipeline acceptance tests (MCU-GCR-001).

Covers every M2 acceptance criterion:
- Presence-only evidence never establishes identity.
- Expired assertions cannot establish identity.
- Independent sources corroborate without double-counting duplicate evidence.
- Contested candidates (multi-resident, overlapping voice, camera ambiguity)
  require confirmation.
- Missing identity remains unknown; never defaults to owner.
- Stale device assertions cannot establish identity or authorize sensitive requests.
- Revocation / expiry remains effective across restart.
- Standardized per-recognizer assertion emission (camera, voice, mobile/device,
  HA user session, explicit PIN confirmation) and requester propagation.
"""
from __future__ import annotations

import time
import types
from datetime import datetime, timedelta, timezone

import pytest


# ── 1. Pure kernel/identity_fabric: deduplication, revocation, confirmation ───

def test_presence_only_never_establishes_identity(load):
    f = load("kernel.identity_fabric")
    sig = f.presence_signal(source=f.SOURCE_MOBILE, evidence=("person.sam=home",), now=lambda: 1000.0)
    res = f.resolve([sig], now=1001.0)
    assert res.established is False
    assert res.effective_subject is None
    assert res.require_confirmation is True


def test_corroboration_combines_independent_sources_without_double_counting(load):
    f = load("kernel.identity_fabric")
    now = 1000.0
    # Two duplicate camera/face assertions of 0.45 each MUST NOT double-count
    # past 0.60 (max = 0.45 < 0.60 -> not established).
    dup1 = f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE,
                             confidence=0.45, now=lambda: now, ttl=300, evidence=("cam:front",))
    dup2 = f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE,
                             confidence=0.45, now=lambda: now, ttl=300, evidence=("cam:front",))
    res_dup = f.resolve([dup1, dup2], now=now + 1)
    assert res_dup.confidence == pytest.approx(0.45)
    assert res_dup.established is False
    assert res_dup.effective_subject is None

    # Independent camera/face (0.45) + voice/voiceprint (0.45) DO corroborate
    # via noisy-OR: 1 - (0.55 * 0.55) = 0.6975 >= 0.60 -> established!
    voice = f.assert_identity("sam", source=f.SOURCE_VOICE, method=f.METHOD_VOICEPRINT,
                              confidence=0.45, now=lambda: now, ttl=60, evidence=("voice:sat1",))
    res_ind = f.resolve([dup1, voice], now=now + 1)
    assert res_ind.confidence == pytest.approx(1.0 - 0.55 * 0.55)
    assert res_ind.established is True
    assert res_ind.effective_subject == "sam"
    assert res_ind.require_confirmation is False


def test_expired_and_revoked_assertions_cannot_establish_identity(load):
    f = load("kernel.identity_fabric")
    expired = f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE,
                                confidence=0.95, now=lambda: 100.0, ttl=60.0)
    assert f.resolve([expired], now=200.0).established is False

    fresh = f.assert_identity("sam", source=f.SOURCE_MANUAL, method=f.METHOD_PIN,
                              confidence=1.0, now=lambda: 150.0, ttl=300.0,
                              assertion_id="a-1")
    # Subject-level revocation at t=160 invalidates assertion asserted at t=150.
    res_rev = f.resolve([fresh], now=200.0, revoked_subjects={"sam": 160.0})
    assert res_rev.established is False
    assert res_rev.effective_subject is None

    # Assertion-ID revocation invalidates exact assertion.
    res_id = f.resolve([fresh], now=200.0, revoked_ids={"a-1"})
    assert res_id.established is False

    # A new assertion issued AFTER revocation (t=170 > 160) succeeds.
    post_rev = f.assert_identity("sam", source=f.SOURCE_MANUAL, method=f.METHOD_PIN,
                                 confidence=1.0, now=lambda: 170.0, ttl=300.0)
    res_ok = f.resolve([post_rev], now=200.0, revoked_subjects={"sam": 160.0})
    assert res_ok.established is True
    assert res_ok.effective_subject == "sam"


def test_contested_overlapping_voice_and_camera_ambiguity_require_confirmation(load):
    f = load("kernel.identity_fabric")
    now = 1000.0
    v_sam = f.assert_identity("sam", source=f.SOURCE_VOICE, method=f.METHOD_VOICEPRINT,
                              confidence=0.82, now=lambda: now, ttl=60)
    v_alex = f.assert_identity("alex", source=f.SOURCE_VOICE, method=f.METHOD_VOICEPRINT,
                               confidence=0.78, now=lambda: now, ttl=60)
    res = f.resolve([v_sam, v_alex], now=now + 1)
    assert res.contested is True
    assert res.established is False
    assert res.effective_subject is None
    assert res.require_confirmation is True
    assert res.runner_up == "alex"


# ── 2. Persisted revocation across restart ────────────────────────────────────

def test_revocation_persists_across_restart(load, tmp_path, monkeypatch):
    ident = load("identity")
    f = load("kernel.identity_fabric")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    ident.clear_revocations()

    t_assert = 1000.0
    t_revoke = 1010.0
    ident.revoke_identity("Sam", now=t_revoke)

    # Simulate restart by wiping in-memory revocation cache.
    ident._reset_revocation_cache_for_tests()
    assert ident.revocation_cutoff("sam") == pytest.approx(t_revoke)

    pre = f.assert_identity("sam", source=f.SOURCE_MANUAL, method=f.METHOD_PIN,
                            confidence=1.0, now=lambda: t_assert, ttl=600.0)
    res = f.resolve([pre], now=1050.0, revoked_subjects=ident.get_revocations())
    assert res.established is False


# ── 3. Standardized per-recognizer assertions & freshness/stale-device rules ──

def test_collect_and_resolve_assertions_normalizes_face_and_drops_stale_device(
    load, fake_hass, tmp_path, monkeypatch
):
    ident = load("identity")
    recog = load("recognition")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    ident.clear_revocations()

    now_dt = datetime.now(timezone.utc)
    stale_dt = now_dt - timedelta(minutes=30)

    # 1. Stale device_tracker (30 min old) MUST NOT emit a valid assertion.
    fake_hass.states._d["device_tracker.sam_phone"] = types.SimpleNamespace(
        entity_id="device_tracker.sam_phone",
        state="kitchen",
        attributes={"friendly_name": "Sam Phone"},
        last_updated=stale_dt,
        last_changed=stale_dt,
    )
    # 2. Presence-only person.sam=home MUST NOT establish identity.
    fake_hass.states.set("person.sam", "home", friendly_name="Sam", user_id="uid-sam")

    res_presence_only = ident.resolve_assertions(fake_hass, area_id="kitchen")
    assert res_presence_only.established is False
    assert res_presence_only.effective_subject is None

    # 3. Authenticated HA user_id maps to person.sam and establishes identity.
    res_user = ident.resolve_assertions(fake_hass, user_id="uid-sam")
    assert res_user.established is True
    assert res_user.effective_subject == "sam"
    assert any(a.authentication_method == "token" for a in res_user.supporting)

    # 4. Missing identity stays unknown — requester_subject NEVER defaults to owner.
    unk = ident.Identification(person=ident.UNKNOWN, confidence=0.0, method="none")
    assert ident.requester_subject(unk) is None

    # 5. Restored pre-restart face recognition cache MUST NOT emit fresh face assertion,
    #    while fresh 0..100 face confidence normalizes cleanly to 0..1.
    monkeypatch.setattr(recog, "_RECOGNITION_CACHE", {
        "camera.hall": {
            "name": "Guest Bob",
            "confidence": 85.0,
            "ts": datetime.now(timezone.utc).replace(tzinfo=None),
            "source": "frigate",
            "restored": True,
        }
    })
    res_restored = ident.resolve_assertions(fake_hass)
    assert res_restored.established is False

    recog._RECOGNITION_CACHE["camera.hall"]["restored"] = False
    res_guest = ident.resolve_assertions(fake_hass)
    assert res_guest.established is True
    assert res_guest.effective_subject == "guest_bob"
    assert 0.80 <= res_guest.confidence <= 0.90


def test_step_up_auth_emits_standardized_pin_assertion(load, fake_hass):
    step_up = load("step_up_auth")
    step_up.clear(fake_hass)
    step_up.authenticate(fake_hass, "Sam", ttl=120.0)
    assertion = step_up.emit_assertion(fake_hass, "Sam")
    assert assertion is not None
    assert assertion.subject == "sam"
    assert assertion.authentication_method == "pin"
    assert assertion.confidence == 1.0
    assert assertion.expires_ts is not None
    assert not assertion.is_expired()


# ── 4. authority_bridge honors caller-supplied identity for assertion-tier ────

def test_authority_bridge_evaluates_assertion_tier_when_identity_supplied(
    load, fake_hass, monkeypatch
):
    ab = load("authority_bridge")
    ident_mod = load("identity")
    monkeypatch.setattr(ab, "ASSERTION_AUTHENTICATION_ENFORCE", True)
    monkeypatch.setattr(ab, "AUTHORITY_ENFORCE", True)

    # Configure a household PIN so authentication enforcement is active.
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: "9999" if k == "step_up_pin" else d)

    # Caller supplies a presence-only identity for a high-risk unlock action.
    presence_ident = ident_mod.Identification(
        person="Sam", confidence=0.60, method="sole_occupant"
    )
    ok, _decision = ab.enforced_decision(
        fake_hass,
        "lock",
        "unlock",
        legacy_ok=True,
        identity=presence_ident,
    )
    assert ok is False


def test_authority_bridge_handles_identity_resolution_tiers(
    load, fake_hass, monkeypatch
):
    ab = load("authority_bridge")
    f = load("kernel.identity_fabric")
    jc = load("jarvis_config")
    monkeypatch.setattr(ab, "ASSERTION_AUTHENTICATION_ENFORCE", True)
    monkeypatch.setattr(ab, "AUTHORITY_ENFORCE", False)
    monkeypatch.setattr(jc, "get", lambda k, d=None: "9999" if k == "step_up_pin" else d)

    now = time.time()
    face_only = f.resolve(
        [f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE,
                           confidence=0.92, now=lambda: now, ttl=300)],
        now=now + 1,
    )
    ok_face, _ = ab.enforced_decision(
        fake_hass, "lock", "unlock", legacy_ok=True, identity=face_only
    )
    assert ok_face is False

    pin_auth = f.resolve(
        [f.assert_identity("sam", source=f.SOURCE_MANUAL, method=f.METHOD_PIN,
                           confidence=1.0, now=lambda: now, ttl=300)],
        now=now + 1,
    )
    ok_pin, _ = ab.enforced_decision(
        fake_hass, "lock", "unlock", legacy_ok=True, identity=pin_auth
    )
    assert ok_pin is True


# ── 5. Voice sensor freshness & requester propagation ─────────────────────────

def test_voice_recognition_drops_stale_binary_sensor(load, fake_hass, monkeypatch):
    vr = load("voice_recognition")
    jc = load("jarvis_config")
    monkeypatch.setattr(
        jc, "get",
        lambda k, d=None: "binary_sensor.*_voice" if k == "voice_recognition_source" else d,
    )
    now_dt = datetime.now(timezone.utc)
    stale_dt = now_dt - timedelta(minutes=10)

    st_voice = types.SimpleNamespace(
        entity_id="binary_sensor.sam_voice",
        state="on",
        attributes={"friendly_name": "Sam Voice"},
        last_changed=stale_dt,
        last_updated=stale_dt,
    )
    fake_hass.states._d["binary_sensor.sam_voice"] = st_voice
    assert vr.identify(fake_hass) == {}

    st_voice.last_changed = now_dt
    st_voice.last_updated = now_dt
    hit = vr.identify(fake_hass)
    assert "sam" in hit
    assert hit["sam"] > 0.5


def test_agent_requester_contextvar_and_delegation(load, fake_hass, monkeypatch):
    import asyncio

    agent = load("agent")
    f = load("kernel.identity_fabric")
    now = time.time()
    req = f.resolve(
        [f.assert_identity("sam", source=f.SOURCE_TOKEN, method=f.METHOD_TOKEN,
                           confidence=0.95, now=lambda: now, ttl=300)],
        now=now + 1,
    )

    seen_in_impl = []

    async def _fake_impl(hass, **kwargs):
        seen_in_impl.append((agent.current_requester(), kwargs.get("requester")))
        return "ok"

    monkeypatch.setattr(agent, "_run_agent_impl", _fake_impl)
    assert agent.current_requester() is None
    out = asyncio.run(
        agent.run_agent(
            fake_hass,
            messages=[{"role": "user", "content": "hello"}],
            persona="jarvis",
            provider_name="openai",
            api_key="test-key",
            model="gpt-4o-mini",
            requester=req,
        )
    )
    assert out == "ok"
    assert seen_in_impl == [(req, req)]
    assert agent.current_requester() is None


def test_websocket_connection_requester_maps_ha_user(load, fake_hass, tmp_path, monkeypatch):
    import sys

    ws_api = types.ModuleType("homeassistant.components.websocket_api")
    ws_api.ActiveConnection = object
    ws_api.require_admin = lambda fn: fn
    ws_api.websocket_command = lambda _schema: (lambda fn: fn)
    ws_api.async_response = lambda fn: fn
    ws_api.async_register_command = lambda hass, fn: None

    ha_comp = sys.modules.get("homeassistant.components")
    if ha_comp is None:
        ha_comp = types.ModuleType("homeassistant.components")
        monkeypatch.setitem(sys.modules, "homeassistant.components", ha_comp)
    monkeypatch.setitem(sys.modules, "homeassistant.components.websocket_api", ws_api)
    monkeypatch.setattr(ha_comp, "websocket_api", ws_api, raising=False)
    monkeypatch.delitem(sys.modules, "jc.websocket", raising=False)

    ws = load("websocket")
    ident = load("identity")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    ident.clear_revocations()

    fake_hass.states.set("person.sam", "home", friendly_name="Sam", user_id="uid-sam-ws")
    conn_sam = types.SimpleNamespace(user=types.SimpleNamespace(id="uid-sam-ws"))
    conn_anon = types.SimpleNamespace(user=types.SimpleNamespace(id="uid-unknown"))

    assert ws._connection_requester(fake_hass, conn_sam) == "sam"
    assert ws._connection_requester(fake_hass, conn_anon) is None


def test_m2_identity_fabric_enforce_held_for_m3(load):
    ident = load("identity")
    assert ident.IDENTITY_FABRIC_ENFORCE is False


def test_compare_pipeline_parity_reports_presence_divergence(load, fake_hass, tmp_path, monkeypatch):
    ident = load("identity")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    ident.clear_revocations()

    fake_hass.states.set("person.sam", "home", friendly_name="Sam", user_id="uid-sam")
    legacy = ident.Identification(person="Sam", confidence=0.70, method="sole_occupant")
    parity = ident.compare_pipeline_parity(fake_hass, legacy)
    assert parity["legacy_subject"] == "sam"
    assert parity["pipeline_subject"] is None
    assert parity["agree"] is False


# ── 6. Review-hardening regression tests ─────────────────────────────────────

def test_fresh_device_tracker_normalizes_subject_case_insensitively(
    load, fake_hass, tmp_path, monkeypatch
):
    ident = load("identity")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    ident.clear_revocations()

    now_dt = datetime.now(timezone.utc)
    fake_hass.states._d["device_tracker.sam_phone"] = types.SimpleNamespace(
        entity_id="device_tracker.sam_phone",
        state="kitchen",
        attributes={"friendly_name": "Sam Phone"},
        last_updated=now_dt,
        last_changed=now_dt,
    )
    assertions = ident.collect_assertions(fake_hass, area_id="kitchen")
    dev_assertions = [a for a in assertions if a.authentication_method == "device"]
    assert len(dev_assertions) == 1
    assert dev_assertions[0].subject == "sam"


def test_step_up_pin_never_impersonates_guest_or_other_resident(
    load, fake_hass, tmp_path, monkeypatch
):
    ident = load("identity")
    step_up = load("step_up_auth")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    ident.clear_revocations()
    step_up.clear(fake_hass)

    fake_hass.states.set("person.sam", "home", friendly_name="Sam", user_id="uid-sam")
    fake_hass.states.set("person.alex", "home", friendly_name="Alex", user_id="uid-alex")

    # Sam steps up with PIN on the dashboard.
    step_up.authenticate(fake_hass, "Sam", ttl=120.0)

    # An unidentified guest (no user_id, no face/voice) MUST NOT inherit Sam's PIN.
    res_guest = ident.resolve_assertions(fake_hass)
    assert res_guest.established is False
    assert res_guest.effective_subject is None

    # Alex on an authenticated WS session (include_ambient=False) resolves cleanly as Alex.
    res_alex = ident.resolve_assertions(fake_hass, user_id="uid-alex", include_ambient=False)
    assert res_alex.established is True
    assert res_alex.effective_subject == "alex"
    assert res_alex.contested is False


def test_step_up_pin_invalidated_by_identity_revocation(
    load, fake_hass, tmp_path, monkeypatch
):
    ident = load("identity")
    step_up = load("step_up_auth")
    f = load("kernel.identity_fabric")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    ident.clear_revocations()
    step_up.clear(fake_hass)

    step_up.authenticate(fake_hass, "Sam", ttl=120.0)
    pin_a = step_up.emit_assertion(fake_hass, "Sam")
    assert pin_a is not None
    # Revoke Sam slightly after PIN was issued.
    ident.revoke_identity("Sam", now=pin_a.asserted_ts + 1.0)
    res = f.resolve([pin_a], now=pin_a.asserted_ts + 2.0, revoked_subjects=ident.get_revocations())
    assert res.established is False
    assert res.effective_subject is None


def test_contested_camera_ambiguity_held_in_authority_bridge(
    load, fake_hass, monkeypatch
):
    ab = load("authority_bridge")
    f = load("kernel.identity_fabric")
    monkeypatch.setattr(ab, "ASSERTION_AUTHENTICATION_ENFORCE", True)
    monkeypatch.setattr(ab, "AUTHORITY_ENFORCE", False)

    now = time.time()
    contested = f.resolve(
        [
            f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE,
                              confidence=0.85, now=lambda: now, ttl=300),
            f.assert_identity("alex", source=f.SOURCE_CAMERA, method=f.METHOD_FACE,
                              confidence=0.82, now=lambda: now, ttl=300),
        ],
        now=now + 1,
    )
    assert contested.contested is True
    ok, _ = ab.enforced_decision(
        fake_hass, "lock", "unlock", legacy_ok=True, identity=contested
    )
    assert ok is False


def test_corroborate_deduplicates_same_source_and_method(load):
    f = load("kernel.identity_fabric")
    a = f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE, confidence=0.50)
    b = f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE, confidence=0.55)
    assert f.corroborate(a, b) == pytest.approx(0.55)


