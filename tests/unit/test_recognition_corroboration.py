"""Tests for Frigate + LLM corroboration (false "unrecognised person" alerts).

Sam's setup runs Frigate face recognition AND the best-effort LLM matcher, yet
still got "unidentified person" alerts for a resident Frigate keeps *detecting*
but can't always *name* on a given frame. The fix lets the two sources confirm
identity TOGETHER for the narration/alert path — while the intrusion stand-down
stays strictly Tier-1 (``resident_present`` never reads the guess cache).

These drive the caches directly (naive-UTC timestamps) and isolate module state.
"""
from datetime import datetime, timedelta, timezone

import pytest


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest.fixture
def recog(load, tmp_path, monkeypatch):
    """recognition + an isolated roster + jarvis_config, all caches empty.

    The confidence floor is pinned by monkeypatching ``jarvis_config.get`` rather
    than ``set`` — ``set`` would persist ``identity_min_confidence`` to the shared
    on-disk config dir and leak into later tests (the per-test reset drops the
    module, not the file), tripping the authz-parity tests that assume the 0.45
    default.
    """
    fr = load("face_roster")
    monkeypatch.setattr(fr, "ROSTER_PATH", str(tmp_path / "face_roster.json"))
    fr._loaded = False
    fr._roster = {}

    jc = load("jarvis_config")
    _cfg = {"llm_face_recognition": True, "identity_min_confidence": 0.55}
    _real_get = jc.get
    monkeypatch.setattr(
        jc, "get", lambda key, default=None: _cfg.get(key, _real_get(key, default)))

    mod = load("recognition")
    monkeypatch.setattr(mod, "FACE_REF_DIR", str(tmp_path / "faces_ref"))
    for cache in (mod._RECOGNITION_CACHE, mod._LLM_GUESS_CACHE,
                  mod._UNKNOWN_FACE_CACHE, mod._RECENT_EVENTS):
        cache.clear()
    yield mod, fr, jc
    for cache in (mod._RECOGNITION_CACHE, mod._LLM_GUESS_CACHE,
                  mod._UNKNOWN_FACE_CACHE, mod._RECENT_EVENTS):
        cache.clear()


def _unknown_sighting(mod, cam_entity, age_seconds=10):
    """A Frigate person sighting with no name (the exact failure case)."""
    mod._RECOGNITION_CACHE[cam_entity] = {
        "name": "Unknown", "confidence": 0.0,
        "ts": _now() - timedelta(seconds=age_seconds), "unknown_count": 1,
    }


def _guess(mod, slug, name, conf):
    mod.remember_llm_guess(slug, name, conf)


# ── frigate_person_recent ───────────────────────────────────────────────────

def test_person_recent_from_unknown_sighting(recog):
    mod, _fr, _jc = recog
    _unknown_sighting(mod, "camera.driveway", age_seconds=5)
    assert mod.frigate_person_recent(None, "camera.driveway") is True


def test_person_recent_from_unknown_face_cache(recog):
    mod, _fr, _jc = recog
    mod._UNKNOWN_FACE_CACHE["camera.driveway"] = {"ts": _now(), "url": None,
                                                  "mono": 0.0}
    assert mod.frigate_person_recent(None, "camera.driveway") is True


def test_person_recent_live_hint_true(recog):
    mod, _fr, _jc = recog
    # Nothing cached, but Frigate's live occupancy says a person is present.
    assert mod.frigate_person_recent(None, "camera.driveway", live_hint=True) is True


def test_person_recent_false_when_nothing(recog):
    mod, _fr, _jc = recog
    assert mod.frigate_person_recent(None, "camera.driveway") is False
    # A falsey live hint must not suppress a cache hit…
    _unknown_sighting(mod, "camera.driveway")
    assert mod.frigate_person_recent(None, "camera.driveway", live_hint=False) is True


def test_person_recent_stale_is_false(recog):
    mod, _fr, _jc = recog
    _unknown_sighting(mod, "camera.driveway", age_seconds=10_000)
    assert mod.frigate_person_recent(None, "camera.driveway") is False


# ── corroborated_identity ───────────────────────────────────────────────────

def test_corroboration_confirms_resident(recog):
    mod, fr, _jc = recog
    fr.add_resident("Sam")
    _unknown_sighting(mod, "camera.driveway")        # Frigate saw a person
    _guess(mod, "driveway", "Sam", 80.0)             # LLM names the resident
    out = mod.corroborated_identity(None, "camera.driveway")
    assert out is not None
    assert out["name"] == "Sam"
    assert out["corroborated"] is True
    assert out["source"] == "frigate+llm"


def test_corroboration_needs_frigate_signal(recog):
    mod, fr, _jc = recog
    fr.add_resident("Sam")
    _guess(mod, "driveway", "Sam", 90.0)   # LLM guess only, no Frigate sighting
    assert mod.corroborated_identity(None, "camera.driveway") is None


def test_corroboration_live_hint_alone_is_enough(recog):
    mod, fr, _jc = recog
    fr.add_resident("Sam")
    _guess(mod, "driveway", "Sam", 70.0)
    out = mod.corroborated_identity(None, "camera.driveway", live_frigate_person=True)
    assert out and out["name"] == "Sam"


def test_corroboration_respects_min_confidence(recog):
    mod, fr, _jc = recog
    fr.add_resident("Sam")
    _unknown_sighting(mod, "camera.driveway")
    _guess(mod, "driveway", "Sam", 40.0)   # below identity_min_confidence (55%)
    assert mod.corroborated_identity(None, "camera.driveway") is None


def test_corroboration_only_for_residents(recog):
    mod, fr, _jc = recog
    fr.add_resident("Sam")                 # roster has Sam, not Quentin
    _unknown_sighting(mod, "camera.driveway")
    _guess(mod, "driveway", "Quentin", 95.0)
    assert mod.corroborated_identity(None, "camera.driveway") is None


def test_tier1_named_match_leads_over_corroboration(recog):
    mod, fr, _jc = recog
    fr.add_resident("Sam")
    # A fresh, confident, NAMED backend match on this camera → Tier 1 leads, so the
    # corroboration helper defers (returns None) even with a guess present.
    mod._RECOGNITION_CACHE["camera.driveway"] = {
        "name": "Sam", "confidence": 92.0, "ts": _now(), "unknown_count": 0,
    }
    _guess(mod, "driveway", "Sam", 80.0)
    assert mod.corroborated_identity(None, "camera.driveway") is None


# ── SAFETY: corroboration is NARRATION ONLY, never an intrusion signal ────────

def test_resident_present_ignores_corroboration(recog):
    mod, fr, _jc = recog
    fr.add_resident("Sam")
    # Frigate saw an UNNAMED person and the LLM guesses the resident — corroboration
    # confirms for narration, but resident_present (the intrusion stand-down) must
    # still return None: a guess can never disable an intrusion alert.
    _unknown_sighting(mod, "camera.driveway")
    _guess(mod, "driveway", "Sam", 99.0)
    assert mod.corroborated_identity(None, "camera.driveway") is not None
    assert mod.resident_present(None) is None
