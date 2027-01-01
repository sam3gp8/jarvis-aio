"""manual_fov (opt-in proposal): FOV extraction from a camera manual.

The VigilantCam sample manual is the reference fixture: its lens data is
physically consistent, so the extracted horizontal FOV must match the
stated 87.1 deg exactly. Pure module — no I/O beyond reading the fixture.
"""
import math
from pathlib import Path

import pytest


@pytest.fixture
def mf(load):
    return load("manual_fov")


@pytest.fixture
def sample_manual():
    p = Path(__file__).resolve().parents[2] / "docs" / "samples" / "camera-manual-vigilantcam-vc-4k2.md"
    return p.read_text(encoding="utf-8")


def test_sample_manual_full_extraction(mf, sample_manual):
    r = mf.extract_fov_specs(sample_manual)
    assert r["focal_mm"] == 2.8 and r["varifocal"] is False
    assert r["sensor_width_mm"] == 5.32 and r["sensor_height_mm"] == 3.00
    assert r["aspect"] == "16:9"
    assert r["diag_deg"] == 95.0 and r["vfov_deg"] == 56.4
    # Stated horizontal wins over every derivation.
    assert r["hfov_deg"] == 87.1 and r["hfov_source"] == "stated"
    assert r["range_ft"] == pytest.approx(49.2, abs=0.1)   # 15 m
    assert r["ir_range_ft"] == pytest.approx(98.4, abs=0.1)  # 30 m
    assert r["found"] is True


def test_varifocal_range_detected(mf):
    r = mf.extract_fov_specs("Lens: Focal length 2.8-12 mm, varifocal, 16:9.")
    assert r["varifocal"] is True
    assert r["focal_mm"] == 2.8 and r["focal_max_mm"] == 12.0


def test_diagonal_only_derives_horizontal(mf):
    r = mf.extract_fov_specs("Viewing angle (diagonal) 95 deg, aspect ratio 16:9.".replace("deg", "\u00b0"))
    assert r["diag_deg"] == 95.0
    assert math.isclose(r["hfov_deg"], mf.diag_to_horizontal(95.0, 16, 9), rel_tol=1e-9)
    assert r["hfov_source"] == "diagonal"


def test_lens_only_derives_horizontal(mf):
    r = mf.extract_fov_specs("Focal length 2.8 mm. Sensor size 5.32 mm x 3.00 mm.")
    assert math.isclose(r["hfov_deg"], 2 * math.degrees(math.atan(5.32 / 5.6)), rel_tol=1e-9)
    assert r["hfov_source"] == "lens"


def test_garbage_never_raises(mf):
    for junk in ("", None, "no specs here", 42):
        r = mf.extract_fov_specs(junk)
        assert r["hfov_deg"] is None and r["found"] is False


def test_math_matches_frontend(mf):
    # Same values as tests/unit/cam-fov.test.js pins.
    assert math.isclose(mf.fov_from_lens(2.8, 5.6), 90.0, abs_tol=0.01)
    assert math.isclose(mf.diag_to_horizontal(110, 16, 9), 102.5, abs_tol=0.1)
    assert math.isclose(mf.diag_to_horizontal(110, 4, 3), 97.6, abs_tol=0.1)
    assert mf.fov_from_lens(0, 5.6) is None and mf.diag_to_horizontal(180, 16, 9) is None


def test_inch_size_sensor(mf):
    r = mf.extract_fov_specs('Sensor: 1/2.8-inch CMOS, focal length 3.6 mm.')
    assert r["sensor_width_mm"] == 5.6 and r["focal_mm"] == 3.6
