"""Regression: an LLM face *guess* must not soften a stranger call when the home
is armed away.

``recognition_context_string`` mixes trusted recognitions (MQTT cache + Frigate
face sensors) with a soft LLM-match / Frigate+LLM guess tier. The camera
scene-reasoning path feeds its output into the model; when the home is armed away
(declared empty) it now calls the function with ``include_guesses=False`` so a
best-effort guess cannot talk the reasoning step out of a stranger call. The
trusted tiers are unaffected, and the intrusion alarm never read the guess cache
to begin with. These tests pin the suppression mechanism and the camera wiring.
"""
import pathlib
from datetime import datetime, timedelta, timezone

import pytest


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest.fixture
def recog(load, tmp_path, monkeypatch):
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
    yield mod, fr
    for cache in (mod._RECOGNITION_CACHE, mod._LLM_GUESS_CACHE,
                  mod._UNKNOWN_FACE_CACHE, mod._RECENT_EVENTS):
        cache.clear()


def _corroborated_guess(mod, fr):
    """A Frigate+LLM corroborated guess that names resident Sam at the driveway."""
    fr.add_resident("Sam")
    mod._RECOGNITION_CACHE["camera.driveway"] = {
        "name": "Unknown", "confidence": 0.0,
        "ts": _now() - timedelta(seconds=5), "unknown_count": 1,
    }
    mod.remember_llm_guess("driveway", "Sam", 80.0)


def test_context_string_includes_guess_by_default(recog):
    mod, fr = recog
    _corroborated_guess(mod, fr)
    out = mod.recognition_context_string(None)            # include_guesses defaults True
    assert "Sam" in out


def test_context_string_omits_guess_when_disabled(recog):
    mod, fr = recog
    _corroborated_guess(mod, fr)
    out = mod.recognition_context_string(None, include_guesses=False)
    assert "Sam" not in out


def test_context_string_keeps_trusted_recognition_when_guesses_off(recog):
    # include_guesses=False must drop ONLY the guess tier — a trusted MQTT-cache
    # recognition still surfaces (so a resident who came home while armed away is
    # still named by the trusted path).
    mod, fr = recog
    fr.add_resident("Sam")
    mod._RECOGNITION_CACHE["camera.hall"] = {
        "name": "Sam", "confidence": 95.0, "ts": _now(),
    }
    out = mod.recognition_context_string(None, include_guesses=False)
    assert "Sam" in out


# ── camera wiring guards (source-level) ───────────────────────────────────────

def _camera_src() -> str:
    return (pathlib.Path(__file__).resolve().parents[2]
            / "custom_components" / "jarvis" / "camera.py").read_text()


def test_camera_recognition_hint_tier2_gated_on_armed_away():
    src = _camera_src()
    assert 'if _cfg_opt(hass, "llm_face_recognition", False) and not _armed_away(hass):' in src


def test_camera_reasoning_softidentity_gated_on_armed_away():
    src = _camera_src()
    assert "_armed = _armed_away(hass)" in src
    assert "if (not _armed) and _tier2_match" in src
    assert "if _soft is None and not _armed:" in src


def test_camera_reasoning_context_string_gated_on_armed_away():
    src = _camera_src()
    assert "include_guesses=not _armed_away(hass)" in src
