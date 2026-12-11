"""#675: an unqualified room-scoped bulk command ("turn on the lights") from a
voice satellite in a known room scopes to THAT room, not the whole house —
unless the speaker said "all / every / the whole house". Security domains
(lock / cover) always stay house-wide, and the scoping follows the
``room_aware_commands`` gate (default on).
"""
import json
import sys
import types

import pytest

if "homeassistant.helpers.llm" not in sys.modules:
    _llm = types.ModuleType("homeassistant.helpers.llm")
    _llm.async_get_api = lambda *a, **k: None
    sys.modules["homeassistant.helpers.llm"] = _llm


class _UI:
    """Minimal stand-in for a conversation ConversationInput."""
    def __init__(self, text="", device_id=None, satellite_id=None):
        self.text = text
        self.device_id = device_id
        self.satellite_id = satellite_id


@pytest.fixture
def agent(load):
    return load("agent")


@pytest.fixture
def known_room(load, monkeypatch):
    """Resolve the caller to the Living Room."""
    music = load("music")
    monkeypatch.setattr(music, "caller_area_name", lambda hass, **k: "Living Room")
    return music


@pytest.fixture
def no_confirm(load, monkeypatch):
    policy = load("policy")
    monkeypatch.setattr(policy, "requires_confirmation", lambda *a, **k: False)
    return policy


@pytest.fixture
def published(load, monkeypatch):
    events = load("events")
    sink = []
    monkeypatch.setattr(events, "publish", lambda hass, ev: sink.append(ev))
    return sink


# ── _bulk_default_area: the scoping decision ──────────────────────────────────

def test_unqualified_light_scopes_to_caller_room(agent, known_room):
    ui = _UI(text="turn on the lights", device_id="dev1")
    assert agent._bulk_default_area(None, "light", ui) == "Living Room"


def test_housewide_phrasing_stays_house_wide(agent, known_room):
    for phrase in ("turn on all the lights", "every light on",
                   "light up the whole house", "turn the lights on everywhere",
                   "turn on all lights throughout the house"):
        ui = _UI(text=phrase, device_id="dev1")
        assert agent._bulk_default_area(None, "light", ui) is None, phrase


def test_security_domains_never_scoped(agent, known_room):
    assert agent._bulk_default_area(None, "lock", _UI("lock the doors", "dev1")) is None
    assert agent._bulk_default_area(None, "cover", _UI("close the covers", "dev1")) is None


def test_no_user_input_is_house_wide(agent, known_room):
    assert agent._bulk_default_area(None, "light", None) is None


def test_unknown_room_is_house_wide(agent, load, monkeypatch):
    music = load("music")
    monkeypatch.setattr(music, "caller_area_name", lambda hass, **k: None)
    assert agent._bulk_default_area(None, "light", _UI("turn on the lights", "devX")) is None


def test_room_aware_off_disables_scoping(agent, known_room, load, monkeypatch):
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get",
                        lambda k, d=None: False if k == "room_aware_commands" else d)
    assert agent._bulk_default_area(None, "light", _UI("turn on the lights", "dev1")) is None


# ── music.caller_area_name: device-first resolver ─────────────────────────────

def test_caller_area_name_resolves_device_area(load, monkeypatch):
    music = load("music")
    monkeypatch.setattr(music, "_device_registry",
                        lambda hass: types.SimpleNamespace(
                            async_get=lambda did: types.SimpleNamespace(area_id="living_room")))
    monkeypatch.setattr(music, "_area_name",
                        lambda hass, aid: "Living Room" if aid == "living_room" else None)
    assert music.caller_area_name(None, device_id="dev1") == "Living Room"


def test_caller_area_name_none_when_unassigned(load, monkeypatch):
    music = load("music")
    monkeypatch.setattr(music, "_device_registry",
                        lambda hass: types.SimpleNamespace(async_get=lambda did: None))
    monkeypatch.setattr(music, "_area_of", lambda hass, sid: None)
    monkeypatch.setattr(music, "_area_name", lambda hass, aid: None)
    assert music.caller_area_name(None, device_id="d", satellite_id="s") is None


# ── end-to-end through _exec_bulk_control ─────────────────────────────────────

async def test_exec_bulk_scopes_unqualified_to_caller_room(
        agent, fake_hass, known_room, no_confirm, published, monkeypatch):
    async def _fake_area_devices(hass, args):
        assert args.get("area_name") == "Living Room"       # scoped, not house-wide
        return json.dumps({"devices": [{"entity_id": "light.lr", "domain": "light"}]})
    monkeypatch.setattr(agent, "_exec_get_area_devices", _fake_area_devices)
    fake_hass.states.set("light.lr", "off")
    fake_hass.states.set("light.kitchen", "off")            # must NOT be touched
    ui = _UI(text="turn on the lights", device_id="dev1")
    out = await agent._exec_bulk_control(
        fake_hass, {"domain": "light", "action": "turn_on"}, ui)
    json.loads(out)
    subjects = {e.subject for e in published}
    assert subjects == {"light.lr"}                         # only the caller's room


async def test_exec_bulk_all_lights_stays_house_wide(
        agent, fake_hass, known_room, no_confirm, published):
    fake_hass.states.set("light.lr", "off")
    fake_hass.states.set("light.kitchen", "off")
    ui = _UI(text="turn on all the lights", device_id="dev1")
    out = await agent._exec_bulk_control(
        fake_hass, {"domain": "light", "action": "turn_on"}, ui)
    json.loads(out)
    subjects = {e.subject for e in published}
    assert subjects == {"light.lr", "light.kitchen"}        # house-wide, as asked


async def test_exec_bulk_no_user_input_unchanged(
        agent, fake_hass, known_room, no_confirm, published):
    # Back-compat: no caller context → prior house-wide behaviour.
    fake_hass.states.set("light.lr", "off")
    fake_hass.states.set("light.kitchen", "off")
    out = await agent._exec_bulk_control(
        fake_hass, {"domain": "light", "action": "turn_on"})
    json.loads(out)
    assert {e.subject for e in published} == {"light.lr", "light.kitchen"}
