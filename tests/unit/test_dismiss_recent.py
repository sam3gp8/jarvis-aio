"""Recently-Seen dismiss: dropping one sighting from the panel caches.

The caches hold at most one entry per camera, so dismiss removes the
camera's entry only when it actually names the requested person."""
import pytest


@pytest.fixture
def rec(load):
    mod = load("recognition")
    mod._RECOGNITION_CACHE.clear()
    mod._LLM_GUESS_CACHE.clear()
    mod._UNKNOWN_FACE_CACHE.clear()
    return mod


def test_dismiss_removes_matching_recognition(rec):
    rec._RECOGNITION_CACHE["camera.front"] = {"name": "Quentin", "confidence": 88.0}
    assert rec.dismiss_recent_sighting("camera.front", "Quentin") is True
    assert "camera.front" not in rec._RECOGNITION_CACHE


def test_dismiss_keeps_different_person_on_same_camera(rec):
    rec._RECOGNITION_CACHE["camera.front"] = {"name": "Quentin", "confidence": 88.0}
    assert rec.dismiss_recent_sighting("camera.front", "Sam") is False
    assert "camera.front" in rec._RECOGNITION_CACHE


def test_dismiss_unknown_face_only_for_unknown(rec):
    rec._UNKNOWN_FACE_CACHE["camera.back"] = {"ts": None}
    assert rec.dismiss_recent_sighting("camera.back", "Quentin") is False
    assert "camera.back" in rec._UNKNOWN_FACE_CACHE
    assert rec.dismiss_recent_sighting("camera.back", "Unknown") is True
    assert "camera.back" not in rec._UNKNOWN_FACE_CACHE


def test_dismiss_guess_cache_and_empty_camera(rec):
    rec._LLM_GUESS_CACHE["camera.back"] = {"name": "Lee", "confidence": 55.0}
    assert rec.dismiss_recent_sighting("camera.back", "lee") is True
    assert "camera.back" not in rec._LLM_GUESS_CACHE
    assert rec.dismiss_recent_sighting("", "Lee") is False
    assert rec.dismiss_recent_sighting("camera.nowhere", "Lee") is False
