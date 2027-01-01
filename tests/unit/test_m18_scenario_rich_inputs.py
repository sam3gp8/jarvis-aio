"""M18 acceptance scenario — rich inputs (button/remote gestures + camera events),
reconstructable from the records the feature leaves (roadmap M23 DoD, the "Rich
inputs" class).

Two halves of the acceptance condition:
  * Button press/hold trigger emitted correctly — the automation authoring layer
    steers a repeatable gesture (double-press, hold) onto the robust trigger shape
    that actually re-fires, and flags the naive shape that silently won't.
  * A camera detection surfaces once — the observer records a line the first time
    and debounces an identical detection inside the dedup window.

This drives the real automation_creator._semantic_errors() and
camera_events.observe() functions and reconstructs the episode from their records.
The formal certification suite stays the 14 M12 systems classes; this proves the
M18 rich-input ability's closed loop end to end.
"""
import pytest


class _Hass:
    def __init__(self, cfg=None):
        self.data = {"jarvis": {"e": {"runtime_config": dict(cfg or {})}}}


@pytest.fixture
def ac(load):
    return load("automation_creator")


@pytest.fixture
def ce(load):
    mod = load("camera_events")
    mod.reset()
    return mod


def test_repeatable_gesture_is_steered_to_the_robust_trigger(ac):
    # The naive shape: a state trigger on an event.* entity keyed on
    # attribute:event_type + to: a repeatable gesture. It fires only when the
    # value CHANGES, so the same double-press twice never re-fires — flagged.
    fragile = {"trigger": "state", "entity_id": "event.hall_remote",
               "attribute": "event_type", "to": "double_press"}
    errs = ac._semantic_errors(fragile, None, [{"delay": "00:00:01"}])
    assert any("re-fire" in e for e in errs)

    # The robust shape: trigger on the entity's state CHANGE, gate the gesture
    # with a condition on attribute event_type — this re-fires every press.
    robust_trigger = {"trigger": "state", "entity_id": "event.hall_remote"}
    robust_condition = {"condition": "state", "entity_id": "event.hall_remote",
                        "attribute": "event_type", "state": "double_press"}
    ok_errs = ac._semantic_errors(robust_trigger, robust_condition,
                                  [{"delay": "00:00:01"}])
    assert ok_errs == []

    # A one-shot event_type (a doorbell 'ring') is left alone — not every event
    # is a repeatable gesture.
    doorbell = {"trigger": "state", "entity_id": "event.front_doorbell",
                "attribute": "event_type", "to": "ring"}
    assert ac._semantic_errors(doorbell, None, [{"delay": "00:00:01"}]) == []


def test_a_camera_detection_surfaces_once(ce):
    hass = _Hass({"camera_events_enabled": True})
    recorded = []
    journal = []

    def rec(**kw):
        recorded.append(kw)

    def never_vision(**kw):
        return False

    # ── 1. A person is detected on the drive camera → a line is recorded ──────
    first = ce.observe(hass, "event.drive_cam", "person", friendly_name="Drive",
                       area="Driveway", now=1000.0, record=rec,
                       is_vision_recent=never_vision)
    assert first.get("recorded") is True and first["label"] == "person"
    journal.append(("surfaced", first["label"]))

    # ── 2. The same detection a few seconds later is debounced — surfaces once
    again = ce.observe(hass, "event.drive_cam", "person", friendly_name="Drive",
                       area="Driveway", now=1005.0, record=rec,
                       is_vision_recent=never_vision)
    assert again.get("skip") == "debounced"
    journal.append(("debounced", again["label"]))

    # exactly one line reached the awareness buffer
    assert len(recorded) == 1
    assert [e[0] for e in journal] == ["surfaced", "debounced"]


def test_a_detection_already_told_by_vision_is_not_repeated(ce):
    # If the vision narration already covered this area/camera, the cheap event
    # observer stays silent — no double report.
    hass = _Hass({"camera_events_enabled": True})
    recorded = []
    res = ce.observe(hass, "event.porch_cam", "person", friendly_name="Porch",
                     area="Porch", now=2000.0, record=lambda **kw: recorded.append(kw),
                     is_vision_recent=lambda **kw: True)
    assert res.get("skip") == "vision_covered"
    assert recorded == []
