"""Recently-Seen dismiss: dropping one sighting from the panel caches.

The caches hold at most one entry per camera, so dismiss removes the
camera's entry only when it actually names the requested person.

Also: moving/deleting an enrolled photo must drop the person's pinned
recognition-time snapshot (faces_snap), otherwise the card keeps showing
the corrected false-positive frame forever."""
import os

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


def test_move_gallery_frame_drops_source_pinned_snapshot(load, tmp_path, monkeypatch):
    mod = load("recognition")
    monkeypatch.setattr(mod, "FACE_REF_DIR", str(tmp_path / "faces_ref"))
    monkeypatch.setattr(mod, "FACE_SNAP_DIR", str(tmp_path / "faces_snap"))
    monkeypatch.setattr(mod, "CALIBRATION_PATH", str(tmp_path / "cal.json"))
    mod._CALIBRATION = {}
    mod._calibration_loaded = False
    snap_dir = str(tmp_path / "faces_snap")
    os.makedirs(snap_dir, exist_ok=True)
    pin = os.path.join(snap_dir, "sascha.jpg")
    with open(pin, "wb") as fh:
        fh.write(b"pin")
    mod._FACE_SNAPSHOTS["sascha"] = {"key": "sascha", "path": pin, "ts": 1.0}
    assert mod.set_face_reference("Sascha", b"sascha-primary") is True
    assert mod.move_gallery_frame("Sascha", "Edi", "__primary__")["moved"] is True
    assert "sascha" not in mod._FACE_SNAPSHOTS
    assert not os.path.exists(pin)


def test_drop_face_snapshot_removes_file_and_index(load, tmp_path, monkeypatch):
    mod = load("recognition")
    monkeypatch.setattr(mod, "FACE_SNAP_DIR", str(tmp_path / "faces_snap"))
    snap_dir = str(tmp_path / "faces_snap")
    os.makedirs(snap_dir, exist_ok=True)
    pin = os.path.join(snap_dir, "putin.jpg")
    with open(pin, "wb") as fh:
        fh.write(b"pin")
    mod._FACE_SNAPSHOTS["putin"] = {"key": "putin", "path": pin, "ts": 1.0}
    assert mod.drop_face_snapshot("Putin") is True
    assert "putin" not in mod._FACE_SNAPSHOTS
    assert not os.path.exists(pin)
    assert mod.drop_face_snapshot("Putin") is False


def test_dismiss_guess_cache_and_empty_camera(rec):
    rec._LLM_GUESS_CACHE["camera.back"] = {"name": "Lee", "confidence": 55.0}
    assert rec.dismiss_recent_sighting("camera.back", "lee") is True
    assert "camera.back" not in rec._LLM_GUESS_CACHE
    assert rec.dismiss_recent_sighting("", "Lee") is False
    assert rec.dismiss_recent_sighting("camera.nowhere", "Lee") is False
