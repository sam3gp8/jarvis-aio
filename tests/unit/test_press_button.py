"""press_button tool — press button.* entities (issue #678).

Button entities are momentary one-shot actuators that support only button.press,
so control_device (turn_on/off) can't trigger them. These pin that press_button
routes through the actuation seam (service call + area-tagged event), is wired
into the tool map / slim set / schema, rejects a non-button target, and honours
an authority hold — the same shape as run_scene_or_script.
"""
import json
import sys
import types

import pytest

if "homeassistant.helpers.llm" not in sys.modules:
    _llm = types.ModuleType("homeassistant.helpers.llm")
    _llm.async_get_api = lambda *a, **k: None
    sys.modules["homeassistant.helpers.llm"] = _llm


@pytest.fixture
def agent(load):
    return load("agent")


@pytest.fixture
def published(load, monkeypatch):
    events = load("events")
    sink = []
    monkeypatch.setattr(events, "publish", lambda hass, ev: sink.append(ev))
    return sink


async def test_press_calls_service_and_publishes_event(agent, fake_hass, published):
    fake_hass.states.set("button.philips_sascha_ambilight", "unknown", area="lounge")
    out = await agent._exec_press_button(
        fake_hass, {"entity_id": "button.philips_sascha_ambilight"})
    res = json.loads(out)
    assert res["success"] is True
    assert res["action"] == "pressed"
    assert res["area"] == "lounge"
    # the real HA service is button.press
    assert ("button", "press") in [(c[0], c[1]) for c in fake_hass.service_calls]
    # routed through the actuation seam → one area-tagged actuation event
    assert len(published) == 1
    ev = published[0]
    assert ev.type == "control.actuation"
    assert ev.data["capability"] == "button.press"
    assert ev.subject == "button.philips_sascha_ambilight"
    assert ev.location == "lounge"


async def test_non_button_rejected_without_envelope(agent, fake_hass, published):
    fake_hass.states.set("light.den", "on")
    out = await agent._exec_press_button(fake_hass, {"entity_id": "light.den"})
    res = json.loads(out)
    assert "not a button" in res["error"].lower()
    assert published == []
    assert fake_hass.service_calls == []


async def test_missing_entity_id(agent, fake_hass):
    res = json.loads(await agent._exec_press_button(fake_hass, {}))
    assert "Missing entity_id" in res["error"]


async def test_unknown_button_entity(agent, fake_hass, published):
    out = await agent._exec_press_button(
        fake_hass, {"entity_id": "button.does_not_exist"})
    res = json.loads(out)
    assert "not found" in res["error"]
    assert published == []


async def test_authority_hold_blocks_press(agent, fake_hass, published, load, monkeypatch):
    fake_hass.states.set("button.reset_filter", "unknown", area="utility")
    ab = load("authority_bridge")
    monkeypatch.setattr(ab, "enforced_decision",
                        lambda *a, **k: (False, {"held": True}))
    out = await agent._exec_press_button(
        fake_hass, {"entity_id": "button.reset_filter"})
    res = json.loads(out)
    assert res.get("needs_confirmation") is True
    # held before the seam — no service call, no event
    assert fake_hass.service_calls == []
    assert published == []


def test_press_button_registered(agent):
    assert agent._TOOL_MAP.get("press_button") is agent._exec_press_button
    assert "press_button" in agent._SLIM_TOOLS
    names = {t["function"]["name"] for t in agent.JARVIS_TOOLS
             if t.get("type") == "function"}
    assert "press_button" in names


def test_press_button_schema_requires_entity_id(agent):
    tool = next(t for t in agent.JARVIS_TOOLS
                if t.get("function", {}).get("name") == "press_button")
    params = tool["function"]["parameters"]
    assert params["required"] == ["entity_id"]
    assert "entity_id" in params["properties"]
