"""Tests for the per-person identity resolver (v6.29.0)."""
import pytest


@pytest.fixture
def identity(load):
    return load("identity")


@pytest.fixture
def cfg(load, monkeypatch):
    """Controllable jarvis_config.get (defaults to passthrough)."""
    jc = load("jarvis_config")
    store = {}
    monkeypatch.setattr(jc, "get", lambda k, d=None: store.get(k, d))
    return store


@pytest.fixture
def sigs(load, monkeypatch):
    """Controllable presence + face-recognition signals."""
    presence = load("presence")
    recognition = load("recognition")
    state = {"home": [], "seen": {}, "last": {}}
    monkeypatch.setattr(
        presence, "get_presence_summary",
        lambda hass: {"people": [{"name": n, "state": "home"} for n in state["home"]]})
    monkeypatch.setattr(recognition, "who_is_where", lambda hass: dict(state["seen"]))
    monkeypatch.setattr(recognition, "last_seen_at",
                        lambda hass, cam: state["last"].get(cam))
    return state


def _face(state, camera, name, confidence=0.9, age_seconds=5):
    state["seen"][camera] = name
    state["last"][camera] = {"name": name, "confidence": confidence,
                             "age_seconds": age_seconds}


# ── tier 1: presence ─────────────────────────────────────────────────────────

def test_sole_occupant_resolves(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam"]
    ident = identity.resolve(fake_hass)
    assert ident.person == "Sam" and ident.known
    assert "sole_occupant" in ident.method


def test_nobody_home_no_signal_is_unknown(identity, cfg, sigs, fake_hass):
    ident = identity.resolve(fake_hass)
    assert ident.person == "unknown" and ident.method == "no_signal"


def test_two_home_alone_is_ambiguous_unknown(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam", "Alex"]   # a tie on weak priors → not confident
    ident = identity.resolve(fake_hass)
    assert ident.person == "unknown"


# ── tier 2: face ─────────────────────────────────────────────────────────────

def test_face_disambiguates_multi_home(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam", "Alex"]
    _face(sigs, "camera.office", "Alex", confidence=0.95, age_seconds=3)
    ident = identity.resolve(fake_hass)
    assert ident.person == "Alex" and ident.known
    assert "face" in ident.method


def test_resolve_fuses_name_casing_across_tiers(identity, cfg, sigs, fake_hass, monkeypatch):
    # Regression: the presence tier carries a DISPLAY-cased name ("Sam") while the
    # room and proximity tiers pre-normalize their keys ("sam"). These must fuse
    # into ONE candidate; the old code split them into rival "Sam"/"sam" entries,
    # which deflated the fused confidence/decisiveness and could return the
    # lowercased key (or UNKNOWN) for a well-supported resident.
    sigs["home"] = ["Sam", "Alex"]
    monkeypatch.setattr(identity, "_room_votes",
                        lambda hass, area, now: {"sam": 0.9})
    monkeypatch.setattr(identity, "_proximity_votes",
                        lambda hass, area: {"sam": 0.5})
    ident = identity.resolve(fake_hass, area_id="kitchen")
    assert ident.person == "Sam"            # display casing preserved, not "sam"
    assert ident.known
    assert "sam" not in ident.candidates    # no lowercase rival split out
    assert "Sam" in ident.candidates


def test_stale_face_carries_no_weight(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam", "Alex"]
    _face(sigs, "camera.office", "Alex", confidence=0.95, age_seconds=10_000)
    ident = identity.resolve(fake_hass)
    assert ident.person == "unknown"   # face too old → back to ambiguous


def test_presence_and_face_agree_high_confidence(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam"]
    _face(sigs, "camera.kitchen", "Sam", confidence=0.95, age_seconds=2)
    ident = identity.resolve(fake_hass)
    assert ident.person == "Sam"
    assert ident.confidence > 0.8


# ── tier 3: voice fingerprint (GPU, optional) ────────────────────────────────

def test_voice_provider_ignored_when_flag_off(identity, cfg, sigs, fake_hass):
    cfg["identity_voice_fingerprint"] = False
    identity.register_voice_provider(lambda hass, dev: {"Alex": 1.0})
    sigs["home"] = ["Sam", "Alex"]
    ident = identity.resolve(fake_hass)
    identity.register_voice_provider(None)
    assert ident.person == "unknown"   # flag off → voice not consulted


def test_voice_provider_used_when_enabled(identity, cfg, sigs, fake_hass):
    cfg["identity_voice_fingerprint"] = True
    identity.register_voice_provider(lambda hass, dev: {"Alex": 1.0})
    sigs["home"] = ["Sam", "Alex"]
    ident = identity.resolve(fake_hass)
    identity.register_voice_provider(None)
    assert ident.person == "Alex" and "voice" in ident.method


def test_no_voice_provider_is_safe(identity, cfg, sigs, fake_hass):
    cfg["identity_voice_fingerprint"] = True   # on, but nothing registered
    assert identity.has_voice_provider() is False
    sigs["home"] = ["Sam"]
    ident = identity.resolve(fake_hass)
    assert ident.person == "Sam"               # falls through to presence


# ── master switch + confidence gating ────────────────────────────────────────

def test_disabled_returns_unknown(identity, cfg, sigs, fake_hass):
    cfg["identity_enabled"] = False
    sigs["home"] = ["Sam"]
    ident = identity.resolve(fake_hass)
    assert ident.person == "unknown" and ident.method == "disabled"


def test_min_confidence_gate(identity, cfg, sigs, fake_hass):
    cfg["identity_min_confidence"] = 0.95      # very strict
    sigs["home"] = ["Sam"]                       # sole occupant ≈0.6 confidence
    ident = identity.resolve(fake_hass)
    assert ident.person == "unknown" and ident.method == "low_confidence"


# ── subject mapping ──────────────────────────────────────────────────────────

def test_subject_for_known_and_unknown(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam Smith"]
    ident = identity.resolve(fake_hass)
    assert identity.subject_for(ident) == "sam_smith"
    assert identity.subject_for(identity.Identification()) == "primary"


# ── quick_person: cheap sole-occupant lookup (v6.41.0) ───────────────────────

def test_quick_person_sole_occupant(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam"]
    assert identity.quick_person(fake_hass) == "Sam"


def test_quick_person_multiple_home_is_unknown(identity, cfg, sigs, fake_hass):
    sigs["home"] = ["Sam", "Alex"]
    assert identity.quick_person(fake_hass) == "unknown"


def test_quick_person_nobody_home_is_unknown(identity, cfg, sigs, fake_hass):
    assert identity.quick_person(fake_hass) == "unknown"


def test_quick_person_ignores_face_and_voice(identity, cfg, sigs, fake_hass):
    # quick_person is presence-only by design — a face vote for a second
    # person must not disambiguate the way the full resolve() would.
    sigs["home"] = ["Sam", "Alex"]
    _face(sigs, "camera.office", "Alex", confidence=0.95, age_seconds=3)
    assert identity.quick_person(fake_hass) == "unknown"


def test_quick_person_disabled_is_unknown(identity, cfg, sigs, fake_hass):
    cfg["identity_enabled"] = False
    sigs["home"] = ["Sam"]
    assert identity.quick_person(fake_hass) == "unknown"


# ── room-scoped + proximity attribution (v6.77.0) ────────────────────────────
# The point: in a multi-occupant house, sole-occupancy of the HOUSE is rare but
# sole-occupancy of a ROOM is common. These make per-person routines possible.

class _Rec:
    """Stub recognition module: who_is_where + last_seen_at."""
    def __init__(self, seen, meta=None):
        self._seen = seen
        self._meta = meta or {}
    def who_is_where(self, hass): return self._seen
    def last_seen_at(self, hass, cam):
        return self._meta.get(cam, {"confidence": 0.9, "age_seconds": 10.0})


def _stub_room(identity, monkeypatch, seen, cam_areas, meta=None):
    import sys, types
    rec = _Rec(seen, meta)
    rmod = types.SimpleNamespace(who_is_where=rec.who_is_where,
                                 last_seen_at=rec.last_seen_at)
    amod = types.SimpleNamespace(entity_area=lambda h, e: cam_areas.get(e))
    monkeypatch.setitem(sys.modules, "jc.recognition", rmod)
    monkeypatch.setitem(sys.modules, "jc.audio_routing", amod)
    monkeypatch.setattr(sys.modules["jc"], "recognition", rmod, raising=False)
    monkeypatch.setattr(sys.modules["jc"], "audio_routing", amod, raising=False)


def test_room_votes_sole_person_in_room(identity, monkeypatch):
    _stub_room(identity, monkeypatch, {"camera.elianas_room": "Eliana"},
               {"camera.elianas_room": "elianas_room"})
    votes = identity._room_votes(None, "elianas_room", __import__("time").time())
    assert "Eliana" in votes
    assert votes["Eliana"] >= identity._W_ROOM_SOLE * 0.25


def test_room_votes_ignore_other_rooms(identity, monkeypatch):
    _stub_room(identity, monkeypatch, {"camera.kitchen": "Sam"},
               {"camera.kitchen": "kitchen"})
    # event happened in the bedroom; the kitchen sighting must not count
    assert identity._room_votes(None, "bedroom", __import__("time").time()) == {}


def test_room_votes_expire(identity, monkeypatch):
    _stub_room(identity, monkeypatch, {"camera.kitchen": "Sam"},
               {"camera.kitchen": "kitchen"},
               meta={"camera.kitchen": {"confidence": 0.9,
                                        "age_seconds": identity._ROOM_FRESH_SECS + 60}})
    assert identity._room_votes(None, "kitchen", __import__("time").time()) == {}


def test_room_votes_multiple_people_weigh_less(identity, monkeypatch):
    _stub_room(identity, monkeypatch,
               {"camera.a": "Sam", "camera.b": "Eliana"},
               {"camera.a": "living", "camera.b": "living"})
    votes = identity._room_votes(None, "living", __import__("time").time())
    assert set(votes) == {"Sam", "Eliana"}
    assert max(votes.values()) < identity._W_ROOM_SOLE


def test_room_votes_no_area_is_empty(identity):
    assert identity._room_votes(None, None, 0.0) == {}


def test_quick_identify_carries_confidence(identity, monkeypatch):
    monkeypatch.setattr(identity, "_home_people", lambda h: ["Sam"])
    out = identity.quick_identify(None)
    assert out.person == "Sam"
    assert out.confidence > 0
    assert "Sam" in out.candidates


def test_quick_identify_ambiguous_returns_candidates(identity, monkeypatch):
    # several people home, no room signal → unknown, but candidates preserved
    monkeypatch.setattr(identity, "_home_people", lambda h: ["Sam", "Eliana"])
    out = identity.quick_identify(None)
    assert out.person == identity.UNKNOWN
    assert set(out.candidates) == {"Sam", "Eliana"}


def test_quick_person_still_returns_a_string(identity, monkeypatch):
    # back-compat: external callers of quick_person keep working
    monkeypatch.setattr(identity, "_home_people", lambda h: ["Sam"])
    assert identity.quick_person(None) == "Sam"


def test_voice_provider_failure_is_ignored(identity, cfg, sigs, fake_hass):
    cfg["identity_voice_fingerprint"] = True

    def _boom(hass, device_id):
        raise RuntimeError("voice backend offline")

    identity.register_voice_provider(_boom)
    try:
        sigs["home"] = ["Sam"]
        assert identity.resolve(fake_hass).person == "Sam"
    finally:
        identity.register_voice_provider(None)


def test_config_failure_uses_default(identity, load, monkeypatch):
    config = load("jarvis_config")
    monkeypatch.setattr(config, "get",
                        lambda key, default=None: (_ for _ in ()).throw(RuntimeError("bad config")))
    assert identity._cfg("anything", "fallback") == "fallback"


def test_presence_and_face_failures_are_safe(identity, load, monkeypatch, fake_hass):
    presence = load("presence")
    recognition = load("recognition")
    monkeypatch.setattr(presence, "get_presence_summary",
                        lambda hass: (_ for _ in ()).throw(RuntimeError("bad presence")))
    monkeypatch.setattr(recognition, "who_is_where",
                        lambda hass: (_ for _ in ()).throw(RuntimeError("bad face")))
    assert identity._home_people(fake_hass) == []
    assert identity._face_votes(fake_hass, 0) == {}


def test_room_and_proximity_votes_handle_missing_signals(identity, monkeypatch, fake_hass):
    class _States:
        def async_all(self, domain):
            raise RuntimeError("state read failed")

    fake_hass.states = _States()
    assert identity._room_votes(fake_hass, "office", 0) == {}
    assert identity._proximity_votes(fake_hass, "office") == {}


def test_proximity_uses_tracker_owner_and_area(identity, monkeypatch, fake_hass):
    import sys
    import types
    audio = types.ModuleType("jc.audio_routing")
    audio.entity_area = lambda hass, entity: "office"
    monkeypatch.setitem(sys.modules, "jc.audio_routing", audio)
    monkeypatch.setattr(sys.modules["jc"], "audio_routing", audio, raising=False)
    fake_hass.states.set("device_tracker.phone", "office", person="",
                         friendly_name="Phone")
    fake_hass.states.set("person.sam", "home", friendly_name="Sam",
                         device_trackers=["device_tracker.phone"])
    assert identity._proximity_votes(fake_hass, "office") == {"sam": identity._W_PROXIMITY}


def test_resolve_subject_and_quick_identify_fallbacks(identity, cfg, sigs, fake_hass, monkeypatch):
    sigs["home"] = ["Sam", "Alex"]
    assert identity.resolve_subject(fake_hass) == "primary"
    monkeypatch.setattr(identity, "resolve", lambda *args, **kwargs: identity.Identification(
        identity.UNKNOWN, 0.2, "low_confidence", {"Sam": 0.2}))
    out = identity.quick_identify(fake_hass, "office")
    assert out.person == identity.UNKNOWN and out.candidates == {"Sam": 0.2}


def test_quick_identify_disabled_and_exception(identity, cfg, fake_hass, monkeypatch):
    cfg["identity_enabled"] = False
    assert identity.quick_identify(fake_hass).method == "disabled"
    cfg["identity_enabled"] = True
    monkeypatch.setattr(identity, "_home_people",
                        lambda hass: (_ for _ in ()).throw(RuntimeError("boom")))
    assert identity.quick_identify(fake_hass).method == "no_signal"


# ── identity_fabric shadow (#237, I½2) ─────────────────────────────────────────

@pytest.fixture
def fabric_capture(load, monkeypatch):
    """Capture the IdentityAssertion that resolve() emits in shadow."""
    IF = load("kernel.identity_fabric")
    got = []
    real = IF.assert_identity
    monkeypatch.setattr(IF, "assert_identity",
                        lambda subject, **kw: got.append(real(subject, **kw)) or got[-1])
    return got


def test_fabric_shadow_face_is_identifying(identity, cfg, sigs, fake_hass, fabric_capture):
    sigs["home"] = ["Sam", "Alex"]
    _face(sigs, "camera.office", "Alex", confidence=0.95, age_seconds=3)
    identity.resolve(fake_hass)
    assert len(fabric_capture) == 1
    a = fabric_capture[0]
    assert a.subject == "alex"
    assert a.authentication_method == "face"
    assert a.establishes_identity(a.asserted_ts) is True


def test_fabric_shadow_presence_only_is_not_identity(identity, cfg, sigs, fake_hass, fabric_capture):
    sigs["home"] = ["Sam"]            # sole-occupant → presence, not "who"
    identity.resolve(fake_hass)
    assert len(fabric_capture) == 1
    a = fabric_capture[0]
    assert a.authentication_method == "presence"
    # Presence can never establish identity — the hard rule, in code.
    assert a.establishes_identity(a.asserted_ts) is False


def test_fabric_shadow_kill_switch_silences(identity, cfg, sigs, fake_hass, fabric_capture, monkeypatch):
    monkeypatch.setattr(identity, "IDENTITY_FABRIC_SHADOW", False)
    sigs["home"] = ["Sam"]
    identity.resolve(fake_hass)
    assert fabric_capture == []


def test_fabric_shadow_does_not_change_resolution(identity, cfg, sigs, fake_hass):
    # The verdict is identical whether the shadow emission runs or not.
    sigs["home"] = ["Sam", "Alex"]
    _face(sigs, "camera.office", "Alex", confidence=0.95, age_seconds=3)
    a = identity.resolve(fake_hass)
    identity.IDENTITY_FABRIC_SHADOW = False
    try:
        b = identity.resolve(fake_hass)
    finally:
        identity.IDENTITY_FABRIC_SHADOW = True
    assert (a.person, a.confidence, a.method) == (b.person, b.confidence, b.method)


# ── identity_fabric PARITY (#237, I½2): fabric verdict vs legacy "known" ───────

def test_fabric_parity_agrees_on_face(identity, cfg, sigs, fake_hass, caplog):
    import logging
    sigs["home"] = ["Sam", "Alex"]
    _face(sigs, "camera.office", "Alex", confidence=0.95, age_seconds=3)
    with caplog.at_level(logging.DEBUG):
        ident = identity.resolve(fake_hass)
    assert ident.person == "alex" or ident.person == "Alex"
    assert any("identity_fabric(parity): AGREEMENT" in r.message for r in caplog.records)


def test_fabric_parity_diverges_on_presence_only(identity, cfg, sigs, fake_hass, caplog):
    import logging
    sigs["home"] = ["Sam"]            # sole-occupant → legacy "known", presence only
    with caplog.at_level(logging.DEBUG):
        ident = identity.resolve(fake_hass)
    assert ident.known                # legacy still resolves Sam
    # Fabric withholds identity from presence → logged divergence (identity≠presence).
    assert any("identity_fabric(parity): DIVERGENCE" in r.message for r in caplog.records)
    assert any("presence as identity" in r.message for r in caplog.records)
