"""#717: Faces-panel reference management — per-person photo counts and the
"this stored face is actually <to>" re-assignment (sibling / false-match cleanup).

Reference photos are name-keyed files under ``faces_ref`` (a manual/legacy single
file + a per-person gallery of auto frames), so these tests drive that store on a
temp dir and assert counts, the clean MOVE (target empty) and the capped MERGE
(target already enrolled), plus the no-op guards.
"""
import os

import pytest


@pytest.fixture
def recog(load, tmp_path, monkeypatch):
    """recognition module with an isolated, empty reference store + roster +
    calibration file, so nothing touches real config."""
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


def _gallery_frame(mod, name, ts, *, bucket="day", cam="cam"):
    """Write a parseable gallery auto-frame for ``name`` and return its path."""
    gdir = mod._gallery_dir(name)
    os.makedirs(gdir, exist_ok=True)
    path = os.path.join(gdir, f"auto-{ts}-{bucket}-{cam}.jpg")
    with open(path, "wb") as f:
        f.write(b"JPEGBYTES")
    return path


# ── counts ─────────────────────────────────────────────────────────────────────
def test_reference_count_manual_plus_gallery(recog):
    mod = recog
    assert mod.reference_count("Quentin") == 0
    mod.set_face_reference("Quentin", b"MANUAL")       # single file
    assert mod.reference_count("Quentin") == 1
    _gallery_frame(mod, "Quentin", 1000)
    _gallery_frame(mod, "Quentin", 2000)
    assert mod.reference_count("Quentin") == 3          # 1 manual + 2 gallery


def test_reference_counts_maps_names(recog):
    mod = recog
    mod.set_face_reference("Sam", b"S")
    mod.set_face_reference("Dana", b"D")
    _gallery_frame(mod, "Dana", 1000)
    counts = mod.reference_counts(["Sam", "Dana", "Nobody"])
    assert counts == {"Sam": 1, "Dana": 2, "Nobody": 0}


# ── re-assign: MOVE (target has nothing yet) ────────────────────────────────────
def test_reassign_move_to_empty_target(recog):
    mod = recog
    mod.set_face_reference("Twin A", b"MANUAL-A")
    _gallery_frame(mod, "Twin A", 1000)
    _gallery_frame(mod, "Twin A", 2000)
    assert mod.reference_count("Twin A") == 3
    assert mod.reference_count("Twin B") == 0

    res = mod.reassign_references("Twin A", "Twin B")
    assert res["mode"] == "move"
    assert res["moved"] == 3
    # Everything is now on the target; the source is clean.
    assert mod.reference_count("Twin B") == 3
    assert mod.reference_count("Twin A") == 0
    assert mod.face_reference_path("Twin A") is None
    gdir_a = mod._gallery_dir("Twin A")
    assert not (gdir_a and os.path.isdir(gdir_a) and os.listdir(gdir_a))


# ── re-assign: MERGE (target already enrolled) ──────────────────────────────────
def test_reassign_merge_keeps_target_manual_and_caps(recog):
    mod = recog
    # Target already has a sticky manual reference.
    mod.set_face_reference("Correct", b"TARGET-MANUAL")
    assert mod._has_manual_reference("Correct")
    # Source has a manual ref + gallery frames to fold in.
    mod.set_face_reference("Wrong", b"SRC-MANUAL")
    _gallery_frame(mod, "Wrong", 1000)
    _gallery_frame(mod, "Wrong", 2000)

    res = mod.reassign_references("Wrong", "Correct")
    assert res["mode"] == "merge"
    assert res["moved"] >= 1
    # The target keeps its own manual reference (unchanged bytes).
    with open(mod.face_reference_path("Correct"), "rb") as f:
        assert f.read() == b"TARGET-MANUAL"
    # Merged auto frames never exceed the gallery cap.
    assert len(mod._gallery_auto_frames("Correct")) <= mod._MAX_AUTO_REFS
    # The source is emptied.
    assert mod.reference_count("Wrong") == 0


# ── re-assign: no-ops ───────────────────────────────────────────────────────────
def test_reassign_same_name_is_noop(recog):
    mod = recog
    mod.set_face_reference("Sam", b"S")
    res = mod.reassign_references("Sam", "Sam")
    assert res == {"moved": 0, "mode": "none"}
    assert mod.reference_count("Sam") == 1


def test_reassign_no_source_photos_is_noop(recog):
    mod = recog
    res = mod.reassign_references("Ghost", "Sam")
    assert res == {"moved": 0, "mode": "none"}


def test_reassign_drops_source_calibration(recog):
    mod = recog
    mod.set_face_reference("Wrong", b"S")
    mod.record_llm_calibration("Wrong", "wrong_person", source="user_correction")
    assert mod._calibration_records("Wrong")            # has a window
    mod.reassign_references("Wrong", "Correct")
    assert mod._calibration_records("Wrong") == []      # reset on reassign
