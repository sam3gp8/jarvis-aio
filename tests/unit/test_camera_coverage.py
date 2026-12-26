"""Tests for camera coverage inference (v7.19.0, Phase 2b). Covers JSON parsing
(valid, code-fenced, invented-room rejection, garbage) and the geometry-only
fallback thresholds. The LLM call itself is not exercised (needs a provider)."""
import pytest


@pytest.fixture
def cc(load):
    return load("camera_coverage")


def test_geometry_fallback_thresholds(cc):
    r = cc._geometry_result({"Dining": 1.0, "Living": 0.65, "Kitchen": 0.4})
    assert r["covered"] == ["Dining"]           # only >= 0.7 is "covered"
    assert r["source"] == "geometry"
    assert "Dining" in r["reason"]


def test_parse_valid_json(cc):
    r = cc._parse('{"covered":["Dining","Living"],"reason":"the whole room"}',
                  {"Dining": 1.0, "Living": 0.65})
    assert r["covered"] == ["Dining", "Living"]
    assert r["source"] == "llm"


def test_parse_strips_code_fences(cc):
    r = cc._parse('```json\n{"covered":["Dining"],"reason":"x"}\n```', {"Dining": 1.0})
    assert r and r["covered"] == ["Dining"]


def test_parse_rejects_invented_rooms(cc):
    r = cc._parse('{"covered":["Dining","Garage"],"reason":"x"}', {"Dining": 1.0})
    assert r["covered"] == ["Dining"]           # Garage is not a candidate — dropped


def test_parse_garbage_returns_none(cc):
    assert cc._parse("the camera sees stuff", {"Dining": 1.0}) is None
    assert cc._parse("", {"Dining": 1.0}) is None


# ── coverage → camera for area (Phase 3) ─────────────────────────────────────

def test_camera_for_area_matches_covered_room(cc):
    by_floor = {"1f": [
        {"entity": "camera.dining", "coverage": {"covered": ["Dining Room", "Living Room"]}},
        {"entity": "camera.garage", "coverage": {"covered": ["Garage"]}},
    ]}
    assert cc._match_camera(by_floor, "living room") == "camera.dining"   # via sightline
    assert cc._match_camera(by_floor, "Garage") == "camera.garage"
    assert cc._match_camera(by_floor, "living") == "camera.dining"        # substring
    assert cc._match_camera(by_floor, "Basement") is None                 # uncovered
    assert cc._match_camera({}, "anywhere") is None
    assert cc._match_camera(by_floor, "") is None


# ── covered rooms FOR a camera (floor-plan room attribution) ──────────────────

def test_covered_rooms_for_camera_lowercased(cc):
    """The inverse of camera_for_area: the rooms a given camera's FOV covers,
    lowercased so presence attribution can compare them to room names. A
    multi-room list is how presence tells an ambiguous (FOV spans rooms) camera
    from a single-room one; an unknown camera yields []."""
    _covered_rooms = cc._covered_rooms
    by_floor = {"1f": [
        {"entity": "camera.dining_room",
         "coverage": {"covered": ["Dining Room", "Living Room"]}},
        {"entity": "camera.kitchen", "coverage": {"covered": ["Kitchen"]}},
        {"entity": "camera.well", "coverage": {"covered": []}},
    ]}
    assert _covered_rooms(by_floor, "camera.dining_room") == ["dining room", "living room"]
    assert _covered_rooms(by_floor, "camera.KITCHEN") == ["kitchen"]   # case-insensitive
    assert _covered_rooms(by_floor, "camera.well") == []
    assert _covered_rooms(by_floor, "camera.unknown") == []
    assert _covered_rooms({}, "camera.dining_room") == []
    assert _covered_rooms(by_floor, "") == []
