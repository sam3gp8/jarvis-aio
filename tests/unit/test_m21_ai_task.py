"""M21 gap 19 — AI Task provider: the pure core.

The HA-facing entity (``ai_task.py``) subclasses HA's ``AITaskEntity`` and needs a
live HA stack, so it isn't imported here. Everything reasoned about without HA —
the governance gate, the restricted-audience attachment rule, the private-room
decision, the structured-output prompt/parse, the M11 claim typing and the
cloud-only image gate — lives in ``ai_task_core`` and is exercised here.
"""
from __future__ import annotations

import sys

import pytest


@pytest.fixture
def core(load):
    module = load("ai_task_core")
    sys.modules["jc"].__dict__["ai_task_core"] = module
    return module


class _Hass:
    def __init__(self, cfg):
        self.data = {"jarvis": {"e": {"runtime_config": dict(cfg)}}}


# ── governance gate (default OFF) ─────────────────────────────────────────────

def test_enabled_defaults_off(core):
    assert core.enabled(_Hass({})) is False
    assert core.enabled(None) is False


def test_enabled_reads_config(core):
    assert core.enabled(_Hass({"ai_task_enabled": True})) is True
    assert core.enabled(_Hass({"ai_task_enabled": "false"})) is False


# ── restricted-audience attachment rule ───────────────────────────────────────

def test_private_room_camera_snapshot_refused(core):
    allow, reason = core.attachment_decision(
        "media-source://camera/camera.bedroom", is_private_room=True)
    assert allow is False and reason


def test_non_private_camera_snapshot_allowed(core):
    allow, _ = core.attachment_decision(
        "media-source://camera/camera.front_door", is_private_room=False)
    assert allow is True


def test_non_camera_attachment_allowed(core):
    allow, _ = core.attachment_decision(
        "media-source://media_source/local/photo.jpg", is_private_room=True)
    assert allow is True


def test_ai_task_audience_always_restricted(core):
    assert core.restricted_by_default() is True


# ── private-room decision (fails closed) ──────────────────────────────────────

def test_looks_private_room(core):
    assert core.looks_private_room("Primary Bedroom") is True
    assert core.looks_private_room("Guest Bathroom") is True
    assert core.looks_private_room("Living Room") is False
    assert core.looks_private_room("Kitchen", area_id="area_kitchen") is False
    # a configured bedroom area id, even with a neutral name
    assert core.looks_private_room("Room 2", area_id="a1",
                                   bedroom_area_ids=["a1"]) is True
    # unknown area → private (fail closed)
    assert core.looks_private_room("", area_id=None) is True


# ── structured output: field names, prompt, parse ─────────────────────────────

def test_structure_field_names(core):
    assert core.structure_field_names({"high": {}, "low": {}}) == ["high", "low"]
    assert core.structure_field_names(None) == []

    class _Schema:
        schema = {"a": 1, "b": 2}
    assert core.structure_field_names(_Schema()) == ["a", "b"]


def test_build_messages_plain_and_structured(core):
    plain = core.build_data_messages("Is it going to rain?", None)
    assert plain[0]["role"] == "system" and "cannot control" in plain[0]["content"].lower()
    assert plain[1]["role"] == "user" and "rain" in plain[1]["content"]

    structured = core.build_data_messages("tomorrow's temps", {"high": {}, "low": {}})
    u = structured[1]["content"]
    assert "high" in u and "low" in u and "json" in u.lower()


def test_parse_structured_json(core):
    data, ok, note = core.parse_data_response(
        '{"high": 12, "low": 3}', {"high": {}, "low": {}})
    assert ok is True and data == {"high": 12, "low": 3} and note == ""


def test_parse_strips_think_and_fence_and_prose(core):
    text = '<think>reasoning</think>\nHere you go:\n```json\n{"high": 9, "low": 1}\n```'
    data, ok, _ = core.parse_data_response(text, {"high": {}, "low": {}})
    assert ok is True and data == {"high": 9, "low": 1}


def test_parse_invalid_json_with_structure_is_not_ok(core):
    data, ok, note = core.parse_data_response("it will be mild", {"high": {}, "low": {}})
    assert ok is False and data == {} and "json" in note.lower()


def test_parse_missing_key_noted_but_ok(core):
    data, ok, note = core.parse_data_response('{"high": 10}', {"high": {}, "low": {}})
    assert ok is True and data == {"high": 10, "low": None}
    assert "low" in note


def test_parse_freeform_evaluate_answer(core):
    data, ok, _ = core.parse_data_response("<think>hmm</think> Yes.", None)
    assert ok is True and data == {"text": "Yes."}


def test_provenance_is_m11_inference(core):
    p = core.provenance("ollama", "gemma4:26b")
    assert p["claim_type"] == "inference"
    assert p["generated_by"] == "ollama:gemma4:26b"


# ── cloud-only image gate ─────────────────────────────────────────────────────

def test_image_generation_unavailable_without_provider(core):
    available, reason = core.image_generation_available(_Hass({}))
    assert available is False and reason


def test_image_generation_available_with_provider(core):
    available, _ = core.image_generation_available(
        _Hass({"ai_task_image_provider": "openai"}))
    assert available is True


def test_supported_features(core):
    base = core.supported_feature_names(_Hass({}))
    assert "GENERATE_DATA" in base and "SUPPORT_ATTACHMENTS" in base
    assert "GENERATE_IMAGE" not in base
    withimg = core.supported_feature_names(_Hass({"ai_task_image_provider": "openai"}))
    assert "GENERATE_IMAGE" in withimg
