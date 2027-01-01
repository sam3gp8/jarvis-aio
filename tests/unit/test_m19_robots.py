"""M19 gap 12 (slice 1) — robot fleet: the #774 segment-unwrap fix and the two
dispatch guards (occupancy + no-overlap).

All logic under test is deterministic and offline: the segment-response parser,
the robot discovery/classification helpers, and the occupancy / no-overlap
guards. No live robot, model, or real Home Assistant is required.
"""
from __future__ import annotations

import sys

import pytest


@pytest.fixture
def robots(load):
    module = load("robots")
    sys.modules["jc"].__dict__["robots"] = module
    module.reset()
    yield module
    module.reset()


class _State:
    def __init__(self, eid, fn=None, state="docked", **attrs):
        self.entity_id = eid
        self.state = state
        self.attributes = dict(attrs)
        if fn:
            self.attributes["friendly_name"] = fn


class _States:
    def __init__(self, states):
        self._states = states

    def async_all(self, domain=None):
        if domain is None:
            return list(self._states)
        return [s for s in self._states if s.entity_id.split(".")[0] == domain]


class _Hass:
    def __init__(self, states=None):
        self.states = _States(states or [])
        self.data = {}


# ── #774: segment-response unwrap ────────────────────────────────────────────

def test_parse_segments_unwraps_entity_keyed_response(robots):
    # the bug: a get_segments response keyed by the entity_id was not unwrapped,
    # so no segment was ever found.
    resp = {"vacuum.roborock": {"segments": [
        {"name": "Kitchen", "segment_id": 16},
        {"name": "Hallway", "segment_id": 17}]}}
    pairs = robots.parse_segments(resp, "vacuum.roborock")
    assert ("Kitchen", 16) in pairs and ("Hallway", 17) in pairs


def test_parse_segments_handles_the_unwrapped_shapes(robots):
    # plain envelope
    assert ("Kitchen", 16) in robots.parse_segments(
        {"segments": [{"name": "Kitchen", "segment_id": 16}]}, "vacuum.x")
    # bare list of pairs
    assert ("Den", 3) in robots.parse_segments([["Den", 3]], "vacuum.x")
    # name -> id mapping
    assert ("kitchen", 16) in robots.parse_segments({"kitchen": 16}, "vacuum.x")
    # entity-keyed bare list
    assert ("Den", 3) in robots.parse_segments({"vacuum.x": [["Den", 3]]}, "vacuum.x")


def test_parse_segments_empty_and_bad(robots):
    assert robots.parse_segments({}, "vacuum.x") == []
    assert robots.parse_segments(None, "vacuum.x") == []
    assert robots.parse_segments({"vacuum.x": {}}, "vacuum.x") == []


def test_match_segment(robots):
    pairs = [("Kitchen", 16), ("Living Room", 2)]
    assert robots.match_segment(pairs, "kitchen") == ("Kitchen", 16)
    assert robots.match_segment(pairs, "living") == ("Living Room", 2)  # substring
    assert robots.match_segment(pairs, "garage") is None
    assert robots.match_segment(pairs, "") is None


# ── class helpers ────────────────────────────────────────────────────────────

def test_robot_kind(robots):
    assert robots.robot_kind("vacuum.roborock") == "vacuum"
    assert robots.robot_kind("lawn_mower.landroid") == "mower"
    assert robots.robot_kind("light.kitchen") is None


def test_classify_state_and_busy(robots):
    assert robots.classify_state("cleaning") == "working"
    assert robots.classify_state("mowing") == "working"
    assert robots.classify_state("returning") == "returning"
    assert robots.classify_state("error") == "error"
    assert robots.classify_state("unavailable") == "unavailable"
    assert robots.is_busy_state("cleaning") and robots.is_busy_state("mowing")
    assert robots.is_busy_state("returning")
    assert not robots.is_busy_state("docked")


def test_robots_discovers_vacuums_and_mowers(robots, monkeypatch):
    hass = _Hass([
        _State("vacuum.roborock", "Roborock", state="cleaning"),
        _State("lawn_mower.landroid", "Landroid", state="mowing"),
        _State("light.kitchen", "Kitchen"),
    ])
    monkeypatch.setattr("jc.presence._area_room_name", lambda h, a: None, raising=False)
    found = {r["entity_id"]: r for r in robots.robots(hass)}
    assert set(found) == {"vacuum.roborock", "lawn_mower.landroid"}
    assert found["vacuum.roborock"]["kind"] == "vacuum"
    assert found["lawn_mower.landroid"]["kind"] == "mower"


# ── occupancy guard ──────────────────────────────────────────────────────────

def test_area_is_occupied_by_a_person(robots):
    loc = {"people": [{"name": "Sam", "room": "kitchen"}]}
    assert robots.area_is_occupied(_Hass(), "Kitchen", locations=loc) is True
    assert robots.area_is_occupied(_Hass(), "garage", locations=loc) is False


def test_area_is_occupied_by_a_motion_sensor(robots, monkeypatch):
    hass = _Hass([
        _State("binary_sensor.kitchen_motion", state="on", device_class="motion"),
    ])
    monkeypatch.setattr("jc.audio_routing.entity_area",
                        lambda h, e: "area_kitchen", raising=False)
    monkeypatch.setattr("jc.presence._area_room_name",
                        lambda h, a: "kitchen" if a == "area_kitchen" else None,
                        raising=False)
    assert robots.area_is_occupied(hass, "Kitchen", locations={"people": []}) is True
    assert robots.area_is_occupied(hass, "Bedroom", locations={"people": []}) is False


def test_area_is_occupied_empty_room(robots):
    assert robots.area_is_occupied(_Hass(), "", locations={"people": []}) is False


# ── no-overlap guard ─────────────────────────────────────────────────────────

def test_no_overlap_flags_a_second_robot_to_the_same_room(robots):
    robots.record_dispatch("Kitchen", "vacuum.roborock", now=1000.0)
    # a DIFFERENT robot to the same room within the window -> flagged
    assert robots.another_robot_recently_sent(
        "kitchen", "vacuum.eufy", now=1100.0) == "vacuum.roborock"
    # the SAME robot is fine (re-send)
    assert robots.another_robot_recently_sent(
        "kitchen", "vacuum.roborock", now=1100.0) is None
    # a different room is fine
    assert robots.another_robot_recently_sent(
        "den", "vacuum.eufy", now=1100.0) is None


def test_no_overlap_expires_after_the_window(robots):
    robots.record_dispatch("Kitchen", "vacuum.roborock", now=1000.0)
    assert robots.another_robot_recently_sent(
        "kitchen", "vacuum.eufy", now=1000.0 + 99999) is None


def test_area_guard_enabled_default_on(robots):
    assert robots.area_guard_enabled(_Hass()) is True
