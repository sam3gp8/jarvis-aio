"""NL automation builder hardening (spec: Audit, Improvements & Test Suite).

Covers the seven prioritized improvements to the natural-language → YAML
automation generator in ``automation_creator``:

  P1  entity context carries person.*, event.* (+ valid event_type values) and
      marks speaker groups so the model stops confessing "they don't exist" and
      hallucinating/proxying them.
  P2  live notify.* / tts.* discovery + the configured TTS engine and JARVIS
      voice id injected into the drafting prompt.
  P3  concise, correct tts.speak / companion-push action schemas in the prompt.
  P4  state triggers default to not_from:[unavailable,unknown]; single mode gets
      max_exceeded: silent.
  P5  idiomatic HA key order + allow_unicode on every yaml.dump.
  P6  Home Assistant's own automation schema runs before a write; a different
      automation's id is never silently overwritten.
  P7  a lamp exposed as both light.* and switch.* resolves to the light.*.

These target the DETERMINISTIC layers (context, prompt, post-processing,
validation, serialization) — not the model's own reasoning — so they are
reproducible without a live LLM or a real Home Assistant.
"""
from __future__ import annotations

import json
import sys
import types

import pytest
import yaml


@pytest.fixture
def creator(load):
    module = load("automation_creator")
    sys.modules["jc"].__dict__["automation_creator"] = module
    return module


# ── minimal live-home stand-ins (a State here carries .state + .attributes) ───
class _State:
    def __init__(self, eid, fn=None, state="on", **attrs):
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


class _Services:
    def __init__(self, services):
        self._services = services
        self.calls = []

    def async_services(self):
        return self._services

    async def async_call(self, domain, service, **kw):
        self.calls.append((domain, service, kw))


class _Hass:
    def __init__(self, states, services=None, path=None):
        self.states = _States(states)
        self.services = _Services(services or {})
        self.config = types.SimpleNamespace(path=lambda f: str(path))

    async def async_add_executor_job(self, func, *a):
        return func(*a)


class _Client:
    def __init__(self, result, *, supports=False, oneshot=False):
        self._result = result
        self._supports = supports
        self._oneshot = oneshot
        self.seen = None

    def supports_tools(self):
        return self._supports

    def prefers_oneshot_compose(self):
        return self._oneshot

    def chat(self, **kw):
        self.seen = kw
        return self._result


# ── P1: entity-context enrichment ─────────────────────────────────────────────

def test_attr_hint_person_carries_state(creator):
    h = creator._entity_attr_hint(_State("person.1111_myrtle_rd", "Sam", state="home"))
    assert "person" in h and "home" in h


def test_attr_hint_event_lists_valid_trigger_values(creator):
    h = creator._entity_attr_hint(
        _State("event.front_doorbell_chime", "Front Doorbell", event_types=["ring", "motion"]))
    assert "event_type" in h and "ring" in h and "motion" in h


def test_attr_hint_marks_speaker_group(creator):
    by_members = creator._entity_attr_hint(
        _State("media_player.home_home_group", "Home",
               group_members=["media_player.a", "media_player.b"]))
    by_id = creator._entity_attr_hint(_State("media_player.kitchen_group", "Kitchen"))
    assert "speaker group" in by_members and "speaker group" in by_id


def test_attr_hint_is_empty_for_a_plain_entity(creator):
    assert creator._entity_attr_hint(_State("light.porch", "Porch")) == ""


def test_event_domain_is_scanned_into_candidates(creator):
    """event.* was invisible before (not in the scan lists); the chime must now
    rank for a doorbell request so the model stops proxying it with a sensor."""
    hass = _Hass([_State("event.front_doorbell_chime", "Front Doorbell chime",
                         event_types=["ring"]),
                  _State("light.porch", "Porch")])
    cands = {c["entity_id"] for c in creator._relevant_entities(hass, "when the doorbell chime rings")}
    assert "event.front_doorbell_chime" in cands


# ── P2: live service / TTS discovery ──────────────────────────────────────────

def test_capability_context_lists_exact_notify_services(creator):
    hass = _Hass([], {"notify": {"mobile_app_pixel_9_pro": None, "pixel_watch_3": None,
                                 "notify": None}})
    caps = creator._capability_context(hass)
    assert "notify.mobile_app_pixel_9_pro" in caps
    assert "notify.pixel_watch_3" in caps


def test_capability_context_names_tts_engine_and_voice(creator):
    """With a Piper engine present, the builder tells the model the real tts.*
    engine and the JARVIS voice id instead of leaving it to guess voice:jarvis."""
    hass = _Hass([_State("tts.piper", "Piper")], {"tts": {"speak": None}})
    caps = creator._capability_context(hass)
    assert "tts.piper" in caps
    assert "en_GB-jarvis-medium" in caps


# ── P3: action schema rules in the prompt ─────────────────────────────────────

def test_action_schema_hint_teaches_tts_and_push_shapes(creator):
    hint = creator._ACTION_SCHEMA_HINT
    assert "tts.speak" in hint and "media_player_entity_id" in hint
    # android push options nested under data.data, not flattened
    assert "data.data" in hint
    for k in ("ttl", "priority", "channel", "importance", "tag"):
        assert k in hint


@pytest.mark.asyncio
async def test_oneshot_prompt_carries_schema_capabilities_and_enriched_entities(creator, tmp_path):
    states = [_State("light.reading_lamp", "End table lamp"),
              _State("person.1111_myrtle_rd", "Sam", state="home"),
              _State("event.front_doorbell_chime", "Front Doorbell chime", event_types=["ring"]),
              _State("media_player.home_home_group", "Home",
                     group_members=["media_player.a"])]
    services = {"light": {"turn_off": None},
                "notify": {"mobile_app_pixel_9_pro": None, "notify": None},
                "tts": {"speak": None}}
    hass = _Hass(states, services, tmp_path / "automations.yaml")
    jdoc = json.dumps({
        "alias": "Doorbell notify",
        "trigger": [{"trigger": "state", "entity_id": "event.front_doorbell_chime",
                     "attribute": "event_type", "to": "ring"}],
        "action": [{"action": "notify.mobile_app_pixel_9_pro", "data": {"message": "x"}}]})
    client = _Client({"text": jdoc, "tool_calls": []}, supports=False)
    res = await creator.draft_automation(
        hass, "when the front doorbell chime rings and Sam is away notify my pixel",
        client=client)
    assert res["ok"] is True
    sysmsg = client.seen["messages"][0]["content"]
    assert "event.front_doorbell_chime" in sysmsg and "ring" in sysmsg   # P1
    assert "person.1111_myrtle_rd" in sysmsg                              # P1
    assert "notify.mobile_app_pixel_9_pro" in sysmsg                      # P2
    assert "media_player_entity_id" in sysmsg                             # P3
    # an event trigger (attribute: event_type) is NOT given a reconnect guard
    assert res["draft"]["yaml"].count("not_from") == 0


# ── P4: reconnect guard + execution hygiene ───────────────────────────────────

@pytest.mark.asyncio
async def test_state_trigger_gets_reconnect_guard_and_single_is_silent(creator, tmp_path):
    hass = _Hass([_State("light.reading_lamp", "End table lamp")],
                 {"light": {"turn_off": None}}, tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="Lamp watch",
        trigger=[{"trigger": "state", "entity_id": "light.reading_lamp", "to": "on",
                  "for": {"minutes": 3}}],
        action=[{"action": "light.turn_off", "target": {"entity_id": "light.reading_lamp"}}],
        mode="single", install=False)
    trig = res["config"]["triggers"][0]
    assert trig["not_from"] == ["unavailable", "unknown"]
    assert res["config"]["max_exceeded"] == "silent"


@pytest.mark.asyncio
async def test_attribute_and_already_constrained_triggers_are_untouched(creator, tmp_path):
    hass = _Hass([], {"light": {"turn_on": None}}, tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="x",
        trigger=[{"trigger": "state", "entity_id": "event.front_doorbell_chime",
                  "attribute": "event_type", "to": "ring"},
                 {"trigger": "state", "entity_id": "binary_sensor.door", "to": "on",
                  "from": "off"}],
        action=[{"action": "light.turn_on"}], install=False)
    trigs = res["config"]["triggers"]
    assert "not_from" not in trigs[0]      # attribute trigger: leave it alone
    assert "not_from" not in trigs[1]      # author already constrained from:


@pytest.mark.asyncio
async def test_non_single_mode_has_no_max_exceeded(creator, tmp_path):
    hass = _Hass([], {"light": {"turn_off": None}}, tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="x", trigger={"trigger": "time", "at": "00:00:00"},
        action={"action": "light.turn_off"}, mode="restart", install=False)
    assert "max_exceeded" not in res["config"]


@pytest.mark.asyncio
async def test_explicit_empty_max_exceeded_clears_the_default(creator, tmp_path):
    hass = _Hass([], {"light": {"turn_off": None}}, tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="x", trigger={"trigger": "time", "at": "00:00:00"},
        action={"action": "light.turn_off"}, mode="single", max_exceeded="",
        install=False)
    assert "max_exceeded" not in res["config"]


# ── P5: serialization order + unicode ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_preview_yaml_is_ordered_and_keeps_unicode(creator, tmp_path):
    hass = _Hass([_State("light.reading_lamp", "End table lamp")],
                 {"light": {"turn_off": None}}, tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="TEST - NL Automation Check",
        trigger=[{"trigger": "state", "entity_id": "light.reading_lamp", "to": "on"}],
        action=[{"action": "light.turn_off", "target": {"entity_id": "light.reading_lamp"}}],
        mode="single", install=False)
    y = res["yaml"]
    assert y.index("id:") < y.index("alias:") < y.index("triggers:") \
        < y.index("actions:") < y.index("mode:")
    assert "JARVIS · TEST - NL Automation Check" in y   # middot kept as unicode
    assert "\\xB7" not in y and "\\u00b7" not in y.lower()


@pytest.mark.asyncio
async def test_installed_file_keeps_unicode_middot(creator, tmp_path):
    path = tmp_path / "automations.yaml"
    hass = _Hass([_State("light.x", "X")], {"light": {"turn_off": None},
                                            "automation": {"reload": None}}, path)
    res = await creator.create_automation(
        hass, alias="Night off", trigger={"trigger": "time", "at": "00:00:00"},
        action={"action": "light.turn_off", "target": {"entity_id": "light.x"}},
        install=True)
    assert res["success"] is True
    raw = path.read_text()
    assert "JARVIS · Night off" in raw and "\\xB7" not in raw
    # round-trips to the same structure
    assert yaml.safe_load(raw)[0]["alias"] == "JARVIS · Night off"


# ── P6: native HA validation + id-collision guard ─────────────────────────────

@pytest.mark.asyncio
async def test_native_schema_rejection_blocks_the_write(creator, tmp_path, monkeypatch):
    class _Invalid(Exception):
        pass
    _Invalid.__name__ = "Invalid"

    def _bad_validator():
        def _v(hass, item):
            raise _Invalid("Service tts.speak called with a media_player target")
        return _v

    monkeypatch.setattr(creator, "_native_config_validator", _bad_validator)
    hass = _Hass([_State("light.porch", "Porch")], {"light": {"turn_on": None}},
                 tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="x",
        trigger=[{"trigger": "state", "entity_id": "light.porch", "to": "on"}],
        action=[{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}],
        validate=True, install=False)
    assert res["success"] is False
    assert "Home Assistant rejected" in res["error"]


@pytest.mark.asyncio
async def test_native_validator_absent_is_fail_open(creator, tmp_path, monkeypatch):
    monkeypatch.setattr(creator, "_native_config_validator", lambda: None)
    hass = _Hass([_State("light.porch", "Porch")], {"light": {"turn_on": None}},
                 tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="x",
        trigger=[{"trigger": "state", "entity_id": "light.porch", "to": "on"}],
        action=[{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}],
        validate=True, install=False)
    assert res["success"] is True


@pytest.mark.asyncio
async def test_id_collision_with_a_different_automation_suffixes(creator, tmp_path):
    existing = _State("automation.someone_else", "Someone else's thing",
                      id="jarvis_auto_check")
    hass = _Hass([existing, _State("light.x", "X")], {"light": {"turn_on": None}},
                 tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="Check", trigger={"trigger": "state", "entity_id": "light.x"},
        action={"action": "light.turn_on"}, install=False)
    assert res["config"]["id"] == "jarvis_auto_check_2"


@pytest.mark.asyncio
async def test_updating_our_own_automation_keeps_the_id(creator, tmp_path):
    mine = _State("automation.jarvis_check", "JARVIS · Check", id="jarvis_auto_check")
    hass = _Hass([mine, _State("light.x", "X")], {"light": {"turn_on": None}},
                 tmp_path / "a.yaml")
    res = await creator.create_automation(
        hass, alias="Check", trigger={"trigger": "state", "entity_id": "light.x"},
        action={"action": "light.turn_on"}, install=False)
    assert res["config"]["id"] == "jarvis_auto_check"


# ── P7: light.* over switch.* for a lamp request ──────────────────────────────

def test_lamp_request_drops_the_switch_duplicate(creator):
    hass = _Hass([_State("light.guest_room_night_stand", "Guest room night stand"),
                  _State("switch.guest_room_night_stand", "Guest room night stand")])
    ids = {c["entity_id"]
           for c in creator._relevant_entities(hass, "turn off the guest room night stand lamp")}
    assert "light.guest_room_night_stand" in ids
    assert "switch.guest_room_night_stand" not in ids


def test_standalone_switch_is_kept_when_no_light_twin(creator):
    hass = _Hass([_State("switch.coffee_maker", "Coffee maker")])
    ids = {c["entity_id"]
           for c in creator._relevant_entities(hass, "turn on the coffee maker light")}
    assert "switch.coffee_maker" in ids


def test_non_light_request_keeps_both_entities(creator):
    hass = _Hass([_State("light.guest_room_night_stand", "Guest room night stand"),
                  _State("switch.guest_room_night_stand", "Guest room night stand")])
    ids = {c["entity_id"]
           for c in creator._relevant_entities(hass, "guest room night stand")}
    assert {"light.guest_room_night_stand", "switch.guest_room_night_stand"} <= ids
