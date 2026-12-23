"""M18 gap 21 (slice C2) — camera-event perception in the observer.

Modern cameras expose their on-device detections (person, vehicle, line-crossing,
doorbell) as Home Assistant ``event.*`` entities. This slice reads them as a
LOW-COST perception signal into the observer's awareness buffer — no model call,
no service call — de-duplicated against the vision narration so JARVIS never
reports the same thing twice.

All logic lives in deterministic helpers (classification, discovery, the observe
step with injectable record / vision-dedup seams), so these tests need no live
model or real Home Assistant.
"""
from __future__ import annotations

import sys

import pytest


@pytest.fixture
def ce(load):
    module = load("camera_events")
    sys.modules["jc"].__dict__["camera_events"] = module
    module.reset()
    yield module
    module.reset()


class _State:
    def __init__(self, eid, fn=None, state="2026-12-23T00:00:00+00:00", **attrs):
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


# ── classification ─────────────────────────────────────────────────────────────

def test_classify_maps_the_common_detection_classes(ce):
    cases = {
        "PersonDetected": "person", "person": "person", "pedestrian": "person",
        "vehicle": "vehicle", "car": "vehicle", "Truck": "vehicle",
        "dog": "animal", "pet": "animal",
        "LineCrossing": "line crossing", "tripwire": "line crossing",
        "doorbell": "doorbell", "ring": "doorbell", "button_press": "doorbell",
        "motion": "motion", "movement": "motion",
        "glass_break": "sound", "scream": "sound",
        "face": "face", "package": "package",
    }
    for raw, expect in cases.items():
        assert ce.classify_event_type(raw) == expect, raw


def test_classify_ignores_idle_and_startup_values(ce):
    for v in ("", None, "none", "initial", "idle", "clear", "off", "unknown"):
        assert ce.classify_event_type(v) is None, v


def test_classify_keeps_an_unmapped_real_detection(ce):
    # a detection class we don't have a canonical label for is surfaced as itself,
    # tidied — never silently swallowed.
    assert ce.classify_event_type("loitering") == "loitering"
    assert ce.classify_event_type("abandoned_object") == "abandoned object"


# ── camera-event recognition + token ────────────────────────────────────────────

def test_looks_like_camera_event_by_device_class(ce):
    assert ce.looks_like_camera_event("motion", None) is True
    assert ce.looks_like_camera_event("doorbell", []) is True
    assert ce.looks_like_camera_event("battery", []) is False


def test_looks_like_camera_event_by_event_types(ce):
    assert ce.looks_like_camera_event(None, ["person", "vehicle"]) is True
    assert ce.looks_like_camera_event("", ["pressed", "released"]) is True  # doorbell
    assert ce.looks_like_camera_event("", ["startup", "config"]) is False


def test_camera_token_strips_the_detection_suffix(ce):
    assert ce.camera_token("event.front_door_person", "Front Door Person") == "front door"
    assert ce.camera_token("event.driveway_motion") == "driveway"
    # no detection suffix -> whole name
    assert ce.camera_token("event.garage", "Garage") == "garage"


def test_summary_line_reads_naturally(ce):
    s = ce.summary_line("person", "Front Door Camera", area="porch")
    assert "person detected" in s and "Front Door Camera" in s and "porch" in s


# ── config ──────────────────────────────────────────────────────────────────────

def test_enabled_is_off_by_default(ce):
    assert ce.camera_events_enabled(_Hass()) is False


def test_dedup_seconds_default_and_clamp(ce, monkeypatch):
    assert ce.dedup_seconds(_Hass()) == 120
    monkeypatch.setattr(ce, "_opt", lambda h, k, d=None: 2)
    assert ce.dedup_seconds(_Hass()) == 5      # clamped up
    monkeypatch.setattr(ce, "_opt", lambda h, k, d=None: 99999)
    assert ce.dedup_seconds(_Hass()) == 3600   # clamped down


# ── discovery ────────────────────────────────────────────────────────────────────

def test_event_entities_discovers_camera_events_and_honours_explicit(ce, monkeypatch):
    hass = _Hass([
        _State("event.front_door", "Front Door", device_class="doorbell",
               event_types=["ring"]),
        _State("event.driveway_cam", "Driveway", event_types=["person", "vehicle"]),
        _State("event.remote_button", "Remote", device_class="button",
               event_types=["single", "double"]),           # not a camera event
        _State("event.config_reload", "Reload", event_types=["startup"]),  # ignored
    ])
    monkeypatch.setattr(ce, "_opt",
                        lambda h, k, d=None: ["event.remote_button"] if k == "camera_event_entities" else d)
    found = ce.event_entities(hass)
    assert "event.front_door" in found           # device_class doorbell
    assert "event.driveway_cam" in found         # person/vehicle event_types
    assert "event.remote_button" in found        # explicit opt-in overrides
    assert "event.config_reload" not in found    # no camera signal


# ── observe: the cheap perception step ──────────────────────────────────────────

def _enable(ce, monkeypatch, window=120):
    monkeypatch.setattr(ce, "camera_events_enabled", lambda h: True)
    monkeypatch.setattr(ce, "dedup_seconds", lambda h: window)


def test_observe_skips_when_disabled(ce):
    rec = []
    out = ce.observe(_Hass(), "event.cam_person", "person",
                     record=lambda **k: rec.append(k),
                     is_vision_recent=lambda **k: False)
    assert out["skip"] == "disabled" and rec == []


def test_observe_skips_idle_event_type(ce, monkeypatch):
    _enable(ce, monkeypatch)
    rec = []
    out = ce.observe(_Hass(), "event.cam", "initial",
                     record=lambda **k: rec.append(k),
                     is_vision_recent=lambda **k: False)
    assert out["skip"] == "idle" and rec == []


def test_observe_records_a_detection(ce, monkeypatch):
    _enable(ce, monkeypatch)
    rec = []
    out = ce.observe(_Hass(), "event.front_door_person", "PersonDetected",
                     friendly_name="Front Door", area="porch", now=1000.0,
                     record=lambda **k: rec.append(k),
                     is_vision_recent=lambda **k: False)
    assert out["recorded"] is True and out["label"] == "person"
    assert len(rec) == 1
    assert rec[0]["camera"] == "front door"
    assert "person detected" in rec[0]["summary"] and rec[0]["area"] == "porch"


def test_observe_debounces_a_repeat_then_fires_after_window(ce, monkeypatch):
    _enable(ce, monkeypatch, window=120)
    rec = []
    kw = dict(record=lambda **k: rec.append(k), is_vision_recent=lambda **k: False)
    assert ce.observe(_Hass(), "event.cam_person", "person", now=1000.0, **kw)["recorded"]
    # same detection 60s later -> debounced, not recorded again
    assert ce.observe(_Hass(), "event.cam_person", "person", now=1060.0, **kw)["skip"] == "debounced"
    # past the window -> recorded again
    assert ce.observe(_Hass(), "event.cam_person", "person", now=1200.0, **kw)["recorded"]
    assert len(rec) == 2


def test_observe_defers_to_recent_vision_narration(ce, monkeypatch):
    _enable(ce, monkeypatch)
    rec = []
    out = ce.observe(_Hass(), "event.front_door_person", "person",
                     friendly_name="Front Door", area="porch", now=1000.0,
                     record=lambda **k: rec.append(k),
                     is_vision_recent=lambda **k: True)   # vision already narrated it
    assert out["skip"] == "vision_covered"
    assert rec == []


def test_observe_passes_area_and_token_to_the_dedup_seam(ce, monkeypatch):
    _enable(ce, monkeypatch)
    seen = {}

    def _vision(**kw):
        seen.update(kw)
        return False

    ce.observe(_Hass(), "event.back_yard_vehicle", "vehicle",
               friendly_name="Back Yard", area="yard", now=1000.0,
               record=lambda **k: None, is_vision_recent=_vision)
    assert seen["area"] == "yard" and seen["token"] == "back yard"
    assert seen["within_s"] == 120


def test_observe_never_raises(ce, monkeypatch):
    _enable(ce, monkeypatch)

    def _boom(**k):
        raise RuntimeError("x")

    out = ce.observe(_Hass(), "event.cam", "person", now=1.0,
                     record=_boom, is_vision_recent=lambda **k: False)
    assert out["skip"] == "error"
