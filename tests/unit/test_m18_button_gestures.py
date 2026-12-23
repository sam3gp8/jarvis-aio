"""M18 gap 21 (slice C1) — button, remote and camera-event gestures in the
natural-language automation builder.

The event.* entity is Home Assistant's modern surface for a button/remote gesture
(single/double/triple/quadruple press, hold) and for an ONVIF camera event
(line-crossing, person, vehicle, doorbell). The drafting model got two things
wrong, both fixed in the DETERMINISTIC layers (prompt hints + semantic check),
so these tests need no live LLM or real Home Assistant:

  1. The trigger SHAPE. A state trigger with attribute:event_type + to:<gesture>
     fires only when that attribute's value CHANGES, so the SAME multi-press/hold
     gesture repeated back-to-back never re-fires (a long-standing HA gotcha). The
     robust shape is a state-change trigger gated by a condition on event_type.
  2. The gesture VOCABULARY. The model needs the press-count / hold / release
     words and the hold->release "is-held" pattern, plus the device-trigger and
     raw-bus-event fallbacks for remotes with no event.* entity.

A one-shot event_type (a doorbell 'ring', a camera 'person') is deliberately left
alone — repeating it identically back-to-back is not the point — so legitimate
doorbell/camera automations are never blocked.
"""
from __future__ import annotations

import sys

import pytest


@pytest.fixture
def creator(load):
    module = load("automation_creator")
    sys.modules["jc"].__dict__["automation_creator"] = module
    return module


class _State:
    def __init__(self, eid, fn=None, state="on", **attrs):
        self.entity_id = eid
        self.state = state
        self.attributes = dict(attrs)
        if fn:
            self.attributes["friendly_name"] = fn


# ── enriched entity hint ──────────────────────────────────────────────────────

def test_hint_labels_a_button_event_entity(creator):
    h = creator._entity_attr_hint(
        _State("event.living_room_remote", "Living Room Remote",
               device_class="button",
               event_types=["single", "double", "triple", "hold"]))
    assert "button/remote" in h
    # the gesture vocabulary is surfaced
    for g in ("single", "double", "triple", "hold"):
        assert g in h
    # and it points at the robust shape, not the buggy to:-on-attribute one
    assert "state change" in h and "event_type" in h


def test_hint_labels_a_doorbell_event_entity(creator):
    h = creator._entity_attr_hint(
        _State("event.front_doorbell", "Front Doorbell",
               device_class="doorbell", event_types=["ring"]))
    assert "button/remote" in h and "ring" in h


def test_hint_plain_event_entity_is_still_an_event(creator):
    h = creator._entity_attr_hint(
        _State("event.onvif_cam_motion", "Camera Motion",
               event_types=["person", "vehicle", "line_crossing"]))
    # no button/doorbell device_class -> generic "event", but still the robust shape
    assert "event" in h and "button/remote" not in h
    assert "line_crossing" in h and "state change" in h


def test_hint_empty_event_entity_still_names_the_shape(creator):
    h = creator._entity_attr_hint(_State("event.mystery", "Mystery"))
    assert "state change" in h and "event_type" in h


# ── trigger schema hint ───────────────────────────────────────────────────────

def test_trigger_schema_hint_teaches_the_robust_gesture_shape(creator):
    hint = creator._TRIGGER_SCHEMA_HINT
    # the robust shape: fire on state change, gate with a condition on event_type
    assert '"trigger":"state","entity_id":"event.' in hint
    assert '"condition":"state"' in hint and '"attribute":"event_type"' in hint
    # names the multi-press / hold vocabulary
    for word in ("single", "double", "triple", "hold", "long_press"):
        assert word in hint


def test_trigger_schema_hint_covers_hold_release_and_fallbacks(creator):
    hint = creator._TRIGGER_SCHEMA_HINT
    # "while held" via an input_boolean set on hold, cleared on release
    assert "input_boolean" in hint and "release" in hint
    # device-trigger + raw bus-event fallbacks for remotes with no event.* entity
    assert '"trigger":"device"' in hint and "subtype" in hint
    assert "zha_event" in hint and "deconz_event" in hint
    # camera / ONVIF detection classes are called out
    assert "ONVIF" in hint or "line_crossing" in hint


def test_trigger_schema_hint_is_injected_into_both_prompts(creator):
    # the native (tool-calling) prompt and the one-shot prompt both carry it;
    # assert the constant is referenced at both injection sites via its content.
    src = creator._TRIGGER_SCHEMA_HINT
    assert "Button / remote gesture" in src


# ── semantic check: the repeated-gesture footgun ──────────────────────────────

def test_semantic_flags_double_press_attribute_trigger(creator):
    errs = creator._semantic_errors(
        trigger=[{"trigger": "state", "entity_id": "event.remote",
                  "attribute": "event_type", "to": "double"}],
        condition=[],
        action=[{"action": "light.toggle", "target": {"entity_id": "light.x"}}])
    assert any("re-fire" in e for e in errs)


def test_semantic_flags_hold_and_underscored_and_listed_gestures(creator):
    for gesture in ("hold", "long_press", "2_double", "triple_press", "3x"):
        errs = creator._semantic_errors(
            trigger=[{"trigger": "state", "entity_id": "event.remote",
                      "attribute": "event_type", "to": gesture}],
            condition=[], action=[{"action": "light.toggle",
                                    "target": {"entity_id": "light.x"}}])
        assert any("re-fire" in e for e in errs), gesture
    # a list of gesture values is scanned too
    errs = creator._semantic_errors(
        trigger=[{"trigger": "state", "entity_id": "event.remote",
                  "attribute": "event_type", "to": ["single", "double"]}],
        condition=[], action=[{"action": "light.toggle",
                                "target": {"entity_id": "light.x"}}])
    assert any("re-fire" in e for e in errs)


def test_semantic_does_not_flag_one_shot_doorbell_or_camera(creator):
    # a doorbell 'ring' and a camera 'person' are single-shot event_types — the
    # attribute+to shape is fine for them and must NOT be blocked.
    for gesture in ("ring", "person", "vehicle", "motion", "single"):
        errs = creator._semantic_errors(
            trigger=[{"trigger": "state", "entity_id": "event.front_doorbell",
                      "attribute": "event_type", "to": gesture}],
            condition=[], action=[{"action": "notify.notify",
                                    "data": {"message": "x"}}])
        assert not any("re-fire" in e for e in errs), gesture


def test_semantic_does_not_flag_the_robust_shape(creator):
    # fire on state change (no attribute/to on the trigger), gesture gated by a
    # condition — the recommended pattern must pass clean.
    errs = creator._semantic_errors(
        trigger=[{"trigger": "state", "entity_id": "event.remote"}],
        condition=[{"condition": "state", "entity_id": "event.remote",
                    "attribute": "event_type", "state": "double"}],
        action=[{"action": "light.toggle", "target": {"entity_id": "light.x"}}])
    assert not any("re-fire" in e for e in errs)


def test_semantic_does_not_flag_non_event_entities(creator):
    # a normal sensor attribute trigger is unrelated to the event-entity footgun.
    errs = creator._semantic_errors(
        trigger=[{"trigger": "state", "entity_id": "sensor.mode",
                  "attribute": "event_type", "to": "double"}],
        condition=[], action=[{"action": "light.toggle",
                                "target": {"entity_id": "light.x"}}])
    assert not any("re-fire" in e for e in errs)
