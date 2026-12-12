"""Issue #709 (part 2) — the LLM must treat button.* entities as buttons.

A button named like a media control (button.philips_tv_mute) was absent from the
home-context domain list, so the model never learned the button existed and
guessed a media_player ("media_player.philips_tv_mute not found"). And if the
model did call control_device on a button, the tool tried a bogus service call.
These pin the two fixes: buttons are now discoverable in the home context, and
control_device redirects a button.* target to the press_button tool.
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
    load("actuation")
    return load("agent")


def _calls(fake_hass, domain, service):
    return [c for c in fake_hass.service_calls if c[0] == domain and c[1] == service]


async def test_home_context_lists_buttons(agent, fake_hass):
    # Discovery: the model must see the button so it doesn't invent a
    # media_player with the same name (the #709 part-2 failure).
    fake_hass.states.set("button.philips_tv_mute", "unknown",
                         friendly_name="Philips TV Mute")
    ctx = agent._build_home_context(fake_hass, learned={})
    assert "Philips TV Mute" in ctx, ctx


async def test_control_device_redirects_button_to_press_button(agent, fake_hass):
    fake_hass.states.set("button.philips_tv_mute", "unknown",
                         friendly_name="Philips TV Mute")
    out = await agent._exec_control_device(
        fake_hass, {"entity_id": "button.philips_tv_mute", "action": "turn_on"})
    await fake_hass.drain()
    res = json.loads(out)
    assert res.get("use_tool") == "press_button", res
    assert "button" in res.get("error", "").lower()
    # No bogus service call was attempted for the button.
    assert fake_hass.service_calls == [], fake_hass.service_calls


async def test_control_device_button_mute_not_treated_as_media_player(agent, fake_hass):
    # Even a media-style action on a *_mute button is redirected, never run as a
    # media_player.volume_mute.
    fake_hass.states.set("button.philips_tv_mute", "unknown")
    out = await agent._exec_control_device(
        fake_hass, {"entity_id": "button.philips_tv_mute", "action": "volume_up"})
    res = json.loads(out)
    assert res.get("use_tool") == "press_button", res
    assert _calls(fake_hass, "media_player", "volume_up") == []


def test_press_button_description_mentions_media_named_buttons(agent):
    tool = next(t for t in agent.JARVIS_TOOLS
                if t.get("function", {}).get("name") == "press_button")
    desc = tool["function"]["description"].lower()
    assert "mute" in desc and "media_player" in desc
