"""Opt-in, experimental: FOV extraction from a camera manual.

PROPOSAL — maintainer decides. The model preset table (_cameraModels in
jarvis-panel.js) and the FOV help panel already cover the common cases;
this module only helps when a camera is not in the table and the user has
the manual handy (typically a no-name camera). It is pure geometry/text:
no I/O, no LLM, never raises on messy input.

Same formulas as the frontend (_camFovFromLens / _camFovDiagToHorizontal),
so a value extracted here agrees with the one the FOV help panel computes.
The maintainer's sample manual (docs/samples/camera-manual-vigilantcam-
vc-4k2.md) is the reference fixture.
"""
from __future__ import annotations

import math
import re
from typing import Dict, Optional

# Sensor widths (mm) for the common inch sizes — identical to the sensor
# select in the FOV help panel.
SENSOR_WIDTHS = {
    '1/2.8"': 5.6, '1/3"': 4.8, '1/2.7"': 5.3,
    '1/2.5"': 6.4, '1/1.8"': 7.7,
}
_M_PER_FT = 0.3048


def fov_from_lens(focal_mm, sensor_width_mm) -> Optional[float]:
    """Horizontal FOV from focal length + sensor width:
    2 * atan(sensor_width / (2 * focal)). None on invalid input."""
    try:
        f, w = float(focal_mm), float(sensor_width_mm)
    except (TypeError, ValueError):
        return None
    if not (f > 0 and w > 0 and math.isfinite(f) and math.isfinite(w)):
        return None
    return 2.0 * math.degrees(math.atan(w / (2.0 * f)))


def diag_to_horizontal(diag_deg, aspect_w, aspect_h) -> Optional[float]:
    """Horizontal FOV from a diagonal FOV + sensor aspect ratio.
    The diagonal is the hypotenuse of the horizontal/vertical half-angles,
    so h = 2 * atan(tan(D/2) / hypot(aw, ah) * aw). None on invalid input."""
    try:
        d, aw, ah = float(diag_deg), float(aspect_w), float(aspect_h)
    except (TypeError, ValueError):
        return None
    if not (0 < d < 180 and aw > 0 and ah > 0):
        return None
    return 2.0 * math.degrees(math.atan(math.tan(math.radians(d) / 2.0) * aw / math.hypot(aw, ah)))


def _num(pattern: str, text: str, *, flags=0) -> Optional[float]:
    m = re.search(pattern, text, flags)
    if not m:
        return None
    try:
        return float(m.group(1))
    except (TypeError, ValueError):
        return None


def extract_fov_specs(text: str) -> Dict:
    """Extract camera specs from manual text. Returns a dict of what was
    found (missing fields are None) plus derived horizontal FOV and ranges:

    - hfov_deg: stated horizontal angle, else diagonal via aspect, else
      lens+sensor. ``hfov_source`` says which path produced it.
    - focal_mm / focal_max_mm: single focal length, or the varifocal range.
    - range_ft / ir_range_ft: detection / night ranges converted from m.

    Pure and total: garbage in yields an empty-ish dict, never a raise.
    """
    out: Dict = {
        "focal_mm": None, "focal_max_mm": None, "varifocal": False,
        "sensor_width_mm": None, "sensor_height_mm": None, "aspect": None,
        "diag_deg": None, "hfov_deg": None, "vfov_deg": None,
        "hfov_source": None, "range_ft": None, "ir_range_ft": None,
        "found": False,
    }
    if not isinstance(text, str) or not text.strip():
        return out

    # ── focal length: first line mentioning focal (then lens) that
    # actually carries an mm value — prose lines like "keep the lens dry"
    # must not shadow the spec table. ─────────────────────────────────────
    for keyword in ("focal", "lens"):
        for line in text.splitlines():
            if keyword not in line.lower():
                continue
            m = re.search(r"(\d+(?:\.\d+)?)\s*[\u2013\u2014-]\s*(\d+(?:\.\d+)?)\s*mm", line, re.I)
            if m:
                out["focal_mm"], out["focal_max_mm"] = float(m.group(1)), float(m.group(2))
                out["varifocal"] = out["focal_max_mm"] > out["focal_mm"]
                break
            m = re.search(r"(\d+(?:\.\d+)?)\s*mm", line, re.I)
            if m:
                out["focal_mm"] = float(m.group(1))
                break
        if out["focal_mm"] is not None:
            break

    # ── sensor size: explicit mm × mm, else an inch size ───────────────────
    m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*[\u00d7x*]\s*(\d+(?:\.\d+)?)\s*mm", text, re.I)
    if m:
        out["sensor_width_mm"], out["sensor_height_mm"] = float(m.group(1)), float(m.group(2))
    else:
        m = re.search(r"1\s*/\s*(\d+(?:\.\d+)?)\s*(?:-\s*)?inch", text, re.I)
        if m:
            out["sensor_width_mm"] = SENSOR_WIDTHS.get(f'1/{m.group(1)}"')
        else:
            m = re.search(r'(1/\d+(?:\.\d+)?\")', text)
            if m:
                out["sensor_width_mm"] = SENSOR_WIDTHS.get(m.group(1))

    # ── aspect ratio ───────────────────────────────────────────────────────
    m = re.search(r"(\d+)\s*:\s*(\d+)", text)
    if m:
        out["aspect"] = f"{m.group(1)}:{m.group(2)}"

    # ── viewing angles: first labelled line that carries a degree value ──
    for keyword, field in (("horizontal", "hfov_deg"), ("diagonal", "diag_deg"),
                            ("vertical", "vfov_deg")):
        for line in text.splitlines():
            if keyword not in line.lower():
                continue
            v = _num(r"(\d+(?:\.\d+)?)\s*\u00b0", line)
            if v is not None:
                out[field] = v
                break

    # ── ranges (metres → feet): first keyword line carrying a value ───────
    for keywords, field in ((("detection range", "detection"), "range_ft"),
                           (("night vision", "infrared", "ir led", "ir range"), "ir_range_ft")):
        for line in text.splitlines():
            if not any(k in line.lower() for k in keywords):
                continue
            v = _num(r"(\d+(?:\.\d+)?)\s*m\b", line)
            if v is not None:
                out[field] = round(v / _M_PER_FT, 1)
                break

    # ── derive horizontal FOV: stated > diagonal > lens ────────────────────
    if out["hfov_deg"] is not None:
        out["hfov_source"] = "stated"
    elif out["diag_deg"] is not None and out["aspect"]:
        aw, ah = (int(p) for p in out["aspect"].split(":"))
        h = diag_to_horizontal(out["diag_deg"], aw, ah)
        if h is not None:
            out["hfov_deg"], out["hfov_source"] = h, "diagonal"
    elif out["focal_mm"] is not None and out["sensor_width_mm"]:
        h = fov_from_lens(out["focal_mm"], out["sensor_width_mm"])
        if h is not None:
            out["hfov_deg"], out["hfov_source"] = h, "lens"

    out["found"] = out["hfov_deg"] is not None or out["range_ft"] is not None
    return out
