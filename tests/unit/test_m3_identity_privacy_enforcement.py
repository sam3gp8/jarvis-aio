"""M3 Identity & Privacy Enforcement acceptance tests (MCU-GCR-001).

Covers every M3 acceptance criterion:
- Presence-only evidence cannot authorize sensitive / SECURITY actions.
- Expired, contested, or weak identity requires confirmation.
- Step-up authentication applies to unlock, disarm, and garage/cover opening.
- Resident A's personal data cannot be disclosed to Resident B through any
  tested output channel (knowledge, memory, voice/output_gate, WebSocket panel,
  delegated sub-agents) without explicit purpose-matching consent.
- Missing / unknown requester does not bypass privacy (treated as restricted).
- Consent revocation blocks later disclosure and invalidates cached/delegated
  access (and persists across restart).
- Delegated agents cannot exceed parent's audience, purpose, or classification.
- High-risk action tests prove identity and authority are checked separately
  and decision provenance is recorded.
"""
from __future__ import annotations

import asyncio
import time
import types

import pytest


# ── 1. Risk-class assurance & step-up authentication (unlock, disarm, cover) ──

def test_risk_class_covers_unlock_disarm_and_garage_cover_opening(load):
    load("authority_bridge")
    from jc.kernel import authority as auth
    for cap in (
        "lock.unlock",
        "lock.open",
        "alarm_control_panel.alarm_disarm",
        "cover.open_cover",
        "cover.open",
    ):
        assert auth.sensitivity(cap) == auth.SECURITY
        assert auth.required_assertion_tier(cap) == auth.ASSERTION_AUTHENTICATION

    assert auth.required_assertion_tier("light.turn_on") == auth.ASSERTION_RECOGNITION
    assert auth.required_assertion_tier("media_player.play_media") == auth.ASSERTION_NONE


def test_presence_only_and_expired_or_contested_cannot_authorize_security_actions(
    load, fake_hass, monkeypatch
):
    ab = load("authority_bridge")
    from jc.kernel import identity_fabric as f
    jc = load("jarvis_config")
    monkeypatch.setattr(ab, "ASSERTION_AUTHENTICATION_ENFORCE", True)
    monkeypatch.setattr(ab, "AUTHORITY_ENFORCE", False)
    monkeypatch.setattr(jc, "get", lambda k, d=None: "9999" if k == "step_up_pin" else d)

    now = time.time()

    # 1. Presence-only resolution -> unestablished -> held for cover.open_cover & lock.unlock.
    pres_res = f.resolve(
        [f.presence_signal(source=f.SOURCE_MOBILE, now=lambda: now)],
        now=now + 1,
    )
    assert pres_res.established is False
    ok_cover, _ = ab.enforced_decision(
        fake_hass, "cover", "open_cover", legacy_ok=True, identity=pres_res
    )
    assert ok_cover is False

    # 2. Expired face assertion -> unestablished -> held for alarm_disarm.
    exp_res = f.resolve(
        [f.assert_identity("sam", source=f.SOURCE_CAMERA, method=f.METHOD_FACE,
                           confidence=0.95, now=lambda: now - 500, ttl=60)],
        now=now,
    )
    assert exp_res.established is False
    ok_disarm, _ = ab.enforced_decision(
        fake_hass, "alarm_control_panel", "alarm_disarm", legacy_ok=True, identity=exp_res
    )
    assert ok_disarm is False

    # 3. Contested identity -> held for lock.unlock.
    contested = f.resolve(
        [
            f.assert_identity("sam", source=f.SOURCE_VOICE, method=f.METHOD_VOICEPRINT,
                              confidence=0.82, now=lambda: now, ttl=60),
            f.assert_identity("alex", source=f.SOURCE_VOICE, method=f.METHOD_VOICEPRINT,
                              confidence=0.79, now=lambda: now, ttl=60),
        ],
        now=now + 1,
    )
    assert contested.contested is True
    ok_unlock, _ = ab.enforced_decision(
        fake_hass, "lock", "unlock", legacy_ok=True, identity=contested
    )
    assert ok_unlock is False

    # 4. Step-up PIN proof passes authentication for cover.open_cover.
    pin_res = f.resolve(
        [f.assert_identity("sam", source=f.SOURCE_MANUAL, method=f.METHOD_PIN,
                           confidence=1.0, now=lambda: now, ttl=300)],
        now=now + 1,
    )
    ok_pin, _ = ab.enforced_decision(
        fake_hass, "cover", "open_cover", legacy_ok=True, identity=pin_res
    )
    assert ok_pin is True

    # Decision provenance was recorded for these outcomes.
    prov = ab.recent_decision_provenance(fake_hass, limit=10)
    assert len(prov) >= 4
    assert any(p["value"]["capability"] == "cover.open_cover" for p in prov)


def test_high_risk_action_checks_identity_and_authority_separately(
    load, fake_hass, monkeypatch
):
    import importlib
    import sys
    if not hasattr(sys.modules.get("jc.kernel"), "AuthorityRequest"):
        sys.modules.pop("jc.kernel", None)
        importlib.import_module("jc.kernel")
    ab = load("authority_bridge")
    from jc.kernel import identity_fabric as f
    jc = load("jarvis_config")
    monkeypatch.setattr(ab, "ASSERTION_AUTHENTICATION_ENFORCE", True)
    monkeypatch.setattr(ab, "AUTHORITY_ENFORCE", True)
    monkeypatch.setattr(jc, "get", lambda k, d=None: "9999" if k == "step_up_pin" else d)

    now = time.time()
    # Even with a verified PIN identity, authority engine independently holds
    # SECURITY lock.unlock for explicit confirmation.
    pin_res = f.resolve(
        [f.assert_identity("sam", source=f.SOURCE_MANUAL, method=f.METHOD_PIN,
                           confidence=1.0, now=lambda: now, ttl=300)],
        now=now + 1,
    )
    ok_authz, decision = ab.enforced_decision(
        fake_hass, "lock", "unlock", legacy_ok=True, identity=pin_res
    )
    assert ok_authz is False
    assert decision is not None
    assert decision.decision == "confirm"


# ── 2. Cross-resident privacy, unknown requester restriction & consent ────────

def test_missing_requester_does_not_bypass_knowledge_or_memory_privacy(
    load, fake_hass, tmp_path, monkeypatch
):
    kn = load("knowledge")
    mem = load("memory")
    pg = load("privacy_guard")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)

    facts = [
        {"key": "wifi", "value": "guest123", "subject": "household"},
        {"key": "pin_hint", "value": "birthday", "subject": "sam"},
    ]
    # Unknown / blank requester is restricted to household facts only.
    filtered_none = kn._privacy_enforce_filter(facts, None, hass=fake_hass)
    assert [f["key"] for f in filtered_none] == ["wifi"]
    filtered_blank = kn._privacy_enforce_filter(facts, "", hass=fake_hass)
    assert [f["key"] for f in filtered_blank] == ["wifi"]

    # Resident B cannot read Resident A's personal facts.
    filtered_alex = kn._privacy_enforce_filter(facts, "alex", hass=fake_hass)
    assert [f["key"] for f in filtered_alex] == ["wifi"]

    # Resident A can read their own personal facts + household.
    filtered_sam = kn._privacy_enforce_filter(facts, "sam", hass=fake_hass)
    assert {f["key"] for f in filtered_sam} == {"wifi", "pin_hint"}

    # Memory scoping: blank requester is restricted to unattributed/household only.
    assert mem._visible_to("sam", "", hass=fake_hass) is False
    assert mem._visible_to("sam", "alex", hass=fake_hass) is False
    assert mem._visible_to("sam", "sam", hass=fake_hass) is True
    assert mem._visible_to("", "", hass=fake_hass) is True
    assert mem._visible_to("household", "", hass=fake_hass) is True


def test_purpose_specific_consent_and_revocation_persist_across_restart(
    load, fake_hass, tmp_path, monkeypatch
):
    pg = load("privacy_guard")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)

    # Without consent, Resident B cannot read Resident A's SENSITIVE health data.
    assert pg.can_disclose(
        fake_hass, subject="sam", audience="alex",
        classification=pg.SENSITIVE, purpose="medical_alert", surface="wellbeing",
    ) is False

    # Grant purpose-specific consent for medical_alert only.
    pg.grant_consent("sam", "alex", purpose="medical_alert", hass=fake_hass)

    # Simulate restart by clearing in-memory cache.
    pg._reset_consent_cache_for_tests()
    assert pg.can_disclose(
        fake_hass, subject="sam", audience="alex",
        classification=pg.SENSITIVE, purpose="medical_alert", surface="wellbeing",
    ) is True
    # Wrong purpose is still denied.
    assert pg.can_disclose(
        fake_hass, subject="sam", audience="alex",
        classification=pg.SENSITIVE, purpose="casual_chat", surface="wellbeing",
    ) is False

    # Revoking consent blocks subsequent disclosure and persists across restart.
    removed = pg.revoke_consent("sam", "alex", purpose="medical_alert", hass=fake_hass)
    assert removed == 1
    pg._reset_consent_cache_for_tests()
    assert pg.can_disclose(
        fake_hass, subject="sam", audience="alex",
        classification=pg.SENSITIVE, purpose="medical_alert", surface="wellbeing",
    ) is False

    # Privacy decision provenance was recorded.
    prov = pg.recent_privacy_provenance(fake_hass, limit=10)
    assert len(prov) >= 4
    assert prov[-1]["value"]["allowed"] is False


def test_consent_grant_aborts_on_unreadable_store_without_wiping_others(
    load, fake_hass, tmp_path, monkeypatch
):
    # Regression: a TRANSIENT read error while granting/revoking must not persist a
    # near-empty set over other subjects' grants. The loader returns {} on a
    # transient error (read callers fail closed, which is safe); the write callers
    # pass strict=True and abort rather than overwrite good data.
    import builtins
    pg = load("privacy_guard")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)

    # Subject A has a real grant persisted on disk.
    pg.grant_consent("sam", "alex", purpose="medical_alert", hass=fake_hass)
    pg._reset_consent_cache_for_tests()   # force a disk read on the next grant

    # Simulate a transient read failure: the file is intact, but open() fails once.
    state = {"fail": True}
    real_open = builtins.open

    def _flaky_open(path, *a, **k):
        if state["fail"] and "privacy_consents" in str(path):
            raise OSError("transient I/O error")
        return real_open(path, *a, **k)

    monkeypatch.setattr(builtins, "open", _flaky_open)

    # Granting a DIFFERENT subject must abort (store unreadable) rather than
    # persist {bob-only} over sam's grant.
    res = pg.grant_consent("sam", "bob", purpose="briefing", hass=fake_hass)
    assert res == {}

    # Transient error clears; the file was never overwritten, so A's grant stands.
    state["fail"] = False
    pg._reset_consent_cache_for_tests()
    assert pg.can_disclose(
        fake_hass, subject="sam", audience="alex",
        classification=pg.SENSITIVE, purpose="medical_alert", surface="wellbeing",
    ) is True


# ── 3. Delegated agent scope narrowing & revocation invalidation ─────────────

def test_delegated_agent_cannot_exceed_parent_audience_or_purpose_and_invalidates_on_revoke(
    load, fake_hass, tmp_path, monkeypatch
):
    pg = load("privacy_guard")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)

    pg.grant_consent("sam", "alex", purpose="briefing", hass=fake_hass)

    scope = pg.narrow_delegated_scope(
        "alex", allowed_purposes={"briefing"}, max_classification=pg.PERSONAL
    )
    tok = pg.push_delegated_scope(scope)
    try:
        # Allowed: within parent audience ("alex"), purpose ("briefing"), PERSONAL.
        assert pg.can_disclose(
            fake_hass, subject="sam", audience="alex",
            classification=pg.PERSONAL, purpose="briefing", surface="delegated",
        ) is True

        # Denied: trying to widen audience to "sam" directly.
        assert pg.can_disclose(
            fake_hass, subject="sam", audience="sam",
            classification=pg.PERSONAL, purpose="briefing", surface="delegated",
        ) is False

        # Denied: trying to exceed allowed purpose.
        assert pg.can_disclose(
            fake_hass, subject="sam", audience="alex",
            classification=pg.PERSONAL, purpose="export", surface="delegated",
        ) is False

        # Denied: trying to exceed max_classification (SENSITIVE > PERSONAL).
        assert pg.can_disclose(
            fake_hass, subject="sam", audience="alex",
            classification=pg.SENSITIVE, purpose="briefing", surface="delegated",
        ) is False

        # Revoking consent bumps epoch and immediately invalidates this delegated scope.
        pg.revoke_consent("sam", "alex", purpose="briefing", hass=fake_hass)
        assert pg.can_disclose(
            fake_hass, subject="sam", audience="alex",
            classification=pg.PERSONAL, purpose="briefing", surface="delegated",
        ) is False
    finally:
        pg.reset_delegated_scope(tok)


# ── 4. Voice / shared speaker output_gate & WebSocket panel disclosure ───────

def test_output_gate_withholds_personal_voice_announcement_when_other_resident_home(
    load, fake_hass, tmp_path, monkeypatch
):
    og = load("output_gate")
    pg = load("privacy_guard")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)
    og._STATE = og.GateState()

    # Both Sam and Alex are home -> Sam's personal announcement must be withheld.
    fake_hass.states.set("person.sam", "home", friendly_name="Sam")
    fake_hass.states.set("person.alex", "home", friendly_name="Alex")

    allowed, reason = og._gate_decision(
        1.0,
        entity_id="media_player.kitchen",
        category="briefing",
        urgency="normal",
        message="Sam, your lab results arrived.",
        hass=fake_hass,
        subject="sam",
        classification="personal",
        purpose="voice_announcement",
    )
    assert allowed is False
    assert "privacy" in reason

    # Once Sam grants voice_announcement consent to Alex, it is allowed.
    pg.grant_consent("sam", "alex", purpose="voice_announcement", hass=fake_hass)
    allowed2, _ = og._gate_decision(
        1.0,
        entity_id="media_player.kitchen",
        category="briefing",
        urgency="normal",
        message="Sam, your package arrived.",
        hass=fake_hass,
        subject="sam",
        classification="personal",
        purpose="voice_announcement",
    )
    assert allowed2 is True


def test_websocket_get_knowledge_filters_cross_resident_facts(
    load, fake_hass, tmp_path, monkeypatch
):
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
    kn = load("knowledge")
    pg = load("privacy_guard")
    ident = load("identity")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)
    ident.clear_revocations()

    fake_hass.states.set("person.sam", "home", friendly_name="Sam", user_id="uid-sam")
    fake_hass.states.set("person.alex", "home", friendly_name="Alex", user_id="uid-alex")

    sample_facts = [
        {"key": "wifi", "value": "net", "subject": "household"},
        {"key": "sam_secret", "value": "42", "subject": "sam"},
        {"key": "alex_note", "value": "gym", "subject": "alex"},
    ]
    monkeypatch.setattr(kn, "all_facts", lambda subject=None: list(sample_facts))
    monkeypatch.setattr(kn, "stats", lambda: {"total": 3})

    sent = {}

    class _Conn:
        def __init__(self, uid):
            self.user = types.SimpleNamespace(id=uid)

        def send_result(self, mid, payload):
            sent[mid] = payload

        def send_error(self, mid, code, msg):
            sent[mid] = {"error": code, "msg": msg}

    # Resident B (Alex) only receives household + alex facts — never sam_secret.
    asyncio.run(ws.ws_get_knowledge(fake_hass, _Conn("uid-alex"), {"id": 1}))
    assert {f["key"] for f in sent[1]["facts"]} == {"wifi", "alex_note"}

    # Unmapped / unknown WS user only receives household facts.
    asyncio.run(ws.ws_get_knowledge(fake_hass, _Conn("uid-guest"), {"id": 2}))
    assert {f["key"] for f in sent[2]["facts"]} == {"wifi"}


def test_websocket_get_knowledge_unmapped_admin_sees_primary_about_me(
    load, fake_hass, tmp_path, monkeypatch
):
    """Issue #775: an unmapped HA admin teaching 'About me' facts via the
    Memory panel saw them after TEACH but they vanished on refresh — the
    fresh-read privacy filter hid the `primary` facts from the unmapped
    requester. The panel is the owner's management UI, so an unmapped
    *admin* falls back to the owner subject and sees their own `primary`
    facts, while other residents' facts stay withheld. Non-admin unmapped
    callers remain restricted (household only)."""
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
    kn = load("knowledge")
    pg = load("privacy_guard")
    ident = load("identity")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)
    ident.clear_revocations()

    sample_facts = [
        {"key": "wifi", "value": "net", "subject": "household"},
        {"key": "coffee", "value": "oat milk", "subject": "primary"},
        {"key": "sam_secret", "value": "42", "subject": "sam"},
        {"key": "sascha_note", "value": "gym", "subject": "sascha"},
    ]
    monkeypatch.setattr(kn, "all_facts", lambda subject=None: list(sample_facts))
    monkeypatch.setattr(kn, "stats", lambda: {"total": 4})

    # Map uid-sascha -> person.sascha so the resolved requester is "sascha"
    # (the mapped-admin case — the fallback must not depend on being unmapped).
    fake_hass.states.set("person.sascha", "home", friendly_name="Sascha", user_id="uid-sascha")

    sent = {}

    class _Conn:
        def __init__(self, uid, admin=False):
            self.user = types.SimpleNamespace(id=uid, is_admin=admin)

        def send_result(self, mid, payload):
            sent[mid] = payload

        def send_error(self, mid, code, msg):
            sent[mid] = {"error": code, "msg": msg}

    # Unmapped admin: owner view — household + own `primary` facts, never sam's.
    asyncio.run(ws.ws_get_knowledge(fake_hass, _Conn("uid-admin", admin=True), {"id": 1}))
    assert {f["key"] for f in sent[1]["facts"]} == {"wifi", "coffee"}

    # Mapped admin (sascha): union of resolved subject AND `primary` — own
    # facts plus About me, never sam's.
    asyncio.run(ws.ws_get_knowledge(fake_hass, _Conn("uid-sascha", admin=True), {"id": 2}))
    assert {f["key"] for f in sent[2]["facts"]} == {"wifi", "coffee", "sascha_note"}

    # Unmapped non-admin stays restricted: household only (no `primary` fallback).
    asyncio.run(ws.ws_get_knowledge(fake_hass, _Conn("uid-guest"), {"id": 3}))
    assert {f["key"] for f in sent[3]["facts"]} == {"wifi"}


# ── 5. Review-hardening regression tests ─────────────────────────────────────

def test_nested_delegated_scope_strictly_narrows_and_never_unrevokes(
    load, fake_hass, tmp_path, monkeypatch
):
    pg = load("privacy_guard")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)
    pg.grant_consent("sam", "alex", purpose="briefing", hass=fake_hass)

    parent = pg.narrow_delegated_scope(
        "alex", allowed_purposes={"briefing"}, max_classification=pg.PERSONAL
    )
    tok1 = pg.push_delegated_scope(parent)
    try:
        # Disjoint child purposes must produce empty frozenset (deny all), NEVER allow-all.
        child_disjoint = pg.narrow_delegated_scope("alex", allowed_purposes={"export"})
        assert child_disjoint.allowed_purposes == frozenset()
        tok2 = pg.push_delegated_scope(child_disjoint)
        try:
            assert pg.can_disclose(
                fake_hass, subject="sam", audience="alex",
                classification=pg.PERSONAL, purpose="briefing", surface="delegated",
            ) is False
        finally:
            pg.reset_delegated_scope(tok2)

        # Child passing None audience stays None (cannot widen to parent's audience).
        child_none = pg.narrow_delegated_scope(None, allowed_purposes={"briefing"})
        assert child_none.parent_audience is None

        # Revoking consent invalidates parent; spawning a nested child MUST NOT refresh epoch.
        pg.revoke_consent("sam", "alex", purpose="briefing", hass=fake_hass)
        child_after_revoke = pg.narrow_delegated_scope("alex", allowed_purposes={"briefing"})
        assert child_after_revoke.consent_epoch == parent.consent_epoch
        tok3 = pg.push_delegated_scope(child_after_revoke)
        try:
            assert pg.can_disclose(
                fake_hass, subject="sam", audience="alex",
                classification=pg.PERSONAL, purpose="briefing", surface="delegated",
            ) is False
        finally:
            pg.reset_delegated_scope(tok3)
    finally:
        pg.reset_delegated_scope(tok1)


def test_output_gate_public_can_announce_and_reserve_enforce_privacy(
    load, fake_hass, tmp_path, monkeypatch
):
    og = load("output_gate")
    pg = load("privacy_guard")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))
    pg.clear_consents(hass=fake_hass)
    og._STATE = og.GateState()

    fake_hass.states.set("person.sam", "home", friendly_name="Sam")
    fake_hass.states.set("person.alex", "home", friendly_name="Alex")

    ok_sync, reason_sync = og.can_announce(
        entity_id="media_player.kitchen",
        category="briefing",
        urgency="normal",
        message="Sam, private update.",
        hass=fake_hass,
        subject="sam",
        classification="personal",
        purpose="voice_announcement",
    )
    assert ok_sync is False
    assert "privacy" in reason_sync

    ok_res, reason_res, token = asyncio.run(
        og.async_reserve_announcement(
            fake_hass,
            entity_id="media_player.kitchen",
            category="briefing",
            urgency="normal",
            message="Sam, private update.",
            subject="sam",
            classification="personal",
            purpose="voice_announcement",
        )
    )
    assert ok_res is False
    assert token is None
    assert "privacy" in reason_res


def test_memory_pgvector_blank_requester_restricts_to_shared_rows(load, monkeypatch):
    mem = load("memory")
    pgv = load("memory_pgvector")

    monkeypatch.setattr(mem, "_pgvector_available", True)
    monkeypatch.setattr(mem, "_ensure_initialized", lambda: None)
    monkeypatch.setattr(mem, "MEMORY_REQUESTER_SCOPE_ENFORCE", True)

    # Simulate pgvector returning a mix of private and shared rows with person populated.
    monkeypatch.setattr(
        pgv,
        "search",
        lambda query, k=5, hours=None, requester=None: [
            {"text": "sam private note", "role": "user", "timestamp": "", "score": 0.9, "person": "sam"},
            {"text": "household wifi", "role": "user", "timestamp": "", "score": 0.8, "person": "household"},
        ],
    )
    hits = mem.search_memory("note wifi", k=5, requester="")
    assert [h["text"] for h in hits] == ["household wifi"]
    assert all("person" not in h for h in hits)

