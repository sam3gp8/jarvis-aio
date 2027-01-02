"""#922: per-person training-photo gallery API — list newest-first, delete one
photo, move one photo to another person (per-frame reclassify), and rename a
whole collection. All file I/O runs against an isolated temp faces_ref dir."""
import os

import pytest


@pytest.fixture
def recog(load, tmp_path, monkeypatch):
    fr = load("face_roster")
    monkeypatch.setattr(fr, "ROSTER_PATH", str(tmp_path / "face_roster.json"))
    fr._loaded = False
    fr._roster = {}
    mod = load("recognition")
    ref_dir = str(tmp_path / "faces_ref")
    monkeypatch.setattr(mod, "FACE_REF_DIR", ref_dir)
    monkeypatch.setattr(mod, "CALIBRATION_PATH", os.path.join(ref_dir, "calibration.json"))
    mod._CALIBRATION = {}
    mod._calibration_loaded = False
    os.makedirs(ref_dir, exist_ok=True)
    return mod


def _gallery_frame(mod, name, ts, *, source="auto", bucket="day", cam="cam"):
    gdir = mod._gallery_dir(name)
    os.makedirs(gdir, exist_ok=True)
    path = os.path.join(gdir, f"{source}-{ts}-{bucket}-{cam}.jpg")
    with open(path, "wb") as f:
        f.write(f"{source}-{ts}".encode())
    return path


def test_list_gallery_frames_newest_first_with_primary(recog):
    mod = recog
    assert mod.set_face_reference("Sam", b"primary") is True
    _gallery_frame(mod, "Sam", 1000, source="auto")
    _gallery_frame(mod, "Sam", 2000, source="manual")
    frames = mod.list_gallery_frames("Sam")
    # The primary slot's mtime is "now", so it sorts first; gallery frames
    # follow in ts order. Exactly one entry is flagged is_latest.
    assert [f["frame_id"] for f in frames] == [
        "__primary__", "manual-2000-day-cam.jpg", "auto-1000-day-cam.jpg"]
    assert sum(1 for f in frames if f["is_latest"]) == 1
    assert frames[0]["is_latest"] is True
    assert frames[0]["is_primary"] is True
    assert frames[0]["source"] == "manual"  # no .auto marker
    assert frames[1]["source"] == "manual" and frames[2]["source"] == "auto"


def test_latest_gallery_frame_and_map(recog):
    mod = recog
    assert mod.latest_gallery_frame("Sam") is None
    _gallery_frame(mod, "Sam", 1000)
    _gallery_frame(mod, "Sam", 3000, bucket="night", cam="hall")
    assert mod.latest_gallery_frame("Sam")["frame_id"] == "auto-3000-night-hall.jpg"
    out = mod.latest_gallery_frames(["Sam", "Nobody"])
    assert set(out) == {"Sam"}
    assert out["Sam"]["bucket"] == "night"


def test_delete_gallery_frame_one_at_a_time(recog):
    mod = recog
    mod.set_face_reference("Sam", b"primary")
    _gallery_frame(mod, "Sam", 1000)
    _gallery_frame(mod, "Sam", 2000)
    assert mod.delete_gallery_frame("Sam", "auto-1000-day-cam.jpg") is True
    assert {f["frame_id"] for f in mod.list_gallery_frames("Sam")} == {
        "__primary__", "auto-2000-day-cam.jpg"}
    assert mod.delete_gallery_frame("Sam", "auto-1000-day-cam.jpg") is False  # gone
    assert mod.delete_gallery_frame("Sam", "__primary__") is True
    assert mod.has_face_reference("Sam") is False


def test_delete_gallery_frame_rejects_traversal(recog):
    mod = recog
    mod.set_face_reference("Sam", b"primary")
    assert mod.delete_gallery_frame("Sam", "../sam.jpg") is False
    assert mod.delete_gallery_frame("Sam", "../../etc/passwd") is False
    assert mod.delete_gallery_frame("Sam", "not-a-frame.jpg") is False
    assert mod.has_face_reference("Sam") is True


def test_move_gallery_frame_preserves_manual_nature(recog):
    mod = recog
    mod.set_face_reference("Sam", b"primary")
    _gallery_frame(mod, "Sam", 1000, source="manual", bucket="night", cam="hall")
    assert mod.move_gallery_frame("Sam", "Pat", "manual-1000-night-hall.jpg") == {"moved": True}
    src = mod.list_gallery_frames("Sam")
    dst = mod.list_gallery_frames("Pat")
    assert [f["frame_id"] for f in src] == ["__primary__"]
    assert len(dst) == 1
    assert dst[0]["source"] == "manual" and dst[0]["bucket"] == "night"
    assert dst[0]["camera"] == "hall"


def test_move_gallery_frame_primary_to_empty_target(recog):
    mod = recog
    mod.set_face_reference("Sam", b"primary")
    assert mod.move_gallery_frame("Sam", "Pat", "__primary__") == {"moved": True}
    assert mod.has_face_reference("Sam") is False
    assert len(mod.list_gallery_frames("Pat")) == 1
    assert mod.list_gallery_frames("Pat")[0]["source"] == "manual"


def test_move_gallery_frame_guards(recog):
    mod = recog
    _gallery_frame(mod, "Sam", 1000)
    assert mod.move_gallery_frame("Sam", "Sam", "auto-1000-day-cam.jpg") == {"moved": False}
    assert mod.move_gallery_frame("Sam", "Pat", "auto-9999-day-cam.jpg") == {"moved": False}
    assert len(mod.list_gallery_frames("Sam")) == 1


def test_rename_person_photos_moves_primary_gallery_and_marker(recog):
    mod = recog
    mod.set_face_reference("Sam", b"primary")
    mod._write_auto_marker("Sam")
    _gallery_frame(mod, "Sam", 1000)
    _gallery_frame(mod, "Sam", 2000, source="manual")
    assert mod.rename_person_photos("Sam", "Samantha") is True
    assert mod.list_gallery_frames("Sam") == []
    assert mod.has_face_reference("Sam") is False
    assert mod.is_auto_reference("Samantha") is True
    frames = mod.list_gallery_frames("Samantha")
    assert len(frames) == 3
    assert {f["frame_id"] for f in frames} == {
        "__primary__", "auto-1000-day-cam.jpg", "manual-2000-day-cam.jpg"}
    assert mod.rename_person_photos("Sam", "Sam") is False


def test_rename_person_photos_collision_bumps_timestamp(recog):
    mod = recog
    _gallery_frame(mod, "Sam", 1000)
    _gallery_frame(mod, "Pat", 1000)
    assert mod.rename_person_photos("Sam", "Pat") is True
    ids = {f["frame_id"] for f in mod.list_gallery_frames("Pat")}
    assert ids == {"auto-1000-day-cam.jpg", "auto-1001-day-cam.jpg"}

