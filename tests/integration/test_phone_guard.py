"""Calls hidden in automations and plans the model wrote, against real Home
Assistant, whose scripts, groups and renames decide what a step really runs."""
import json

import pytest
import yaml
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.jarvis import agent, owner_confirm, sip_call

NUMBER = "+15551112222"
WHO = {"variables": {"who": NUMBER}}


@pytest.fixture
async def home(hass, tmp_path, monkeypatch):
    # What the reload after writing reads back.
    (tmp_path / "configuration.yaml").write_text("automation: !include automations.yaml\n")
    monkeypatch.setattr(hass.config, "path", lambda *p: str(tmp_path.joinpath(*p)))
    cfg = {"sip_enabled": True, "sip_call_service": "voip.call",
           "sip_contacts": {"Mum": "555-987-0000"}}
    monkeypatch.setattr(sip_call, "_opt", lambda h, k, d=None: cfg.get(k, d))

    class Home:
        dialled: list = []
        me = owner_confirm.Speaker("c", "u")

        def written(self):
            path = tmp_path / "automations.yaml"
            return yaml.safe_load(path.read_text()) if path.exists() else []

        async def author(self, action, alias="Morning"):
            return json.loads(await agent._exec_create_automation(hass, {
                "alias": alias, "trigger": [{"trigger": "time", "at": "08:00"}],
                "action": [action]}))

        async def plan(self, domain, service, entity_id, data):
            out = json.loads(await agent._exec_execute_plan(hass, {
                "goal": "g", "steps": [{"domain": domain, "service": service,
                                        "entity_id": entity_id, "service_data": data}]}))
            await hass.async_block_till_done()
            return out["results"][0]
    home = Home()
    home.dialled = []

    async def _dial(call):
        home.dialled.append(call.data)
    hass.services.async_register("voip", "call", _dial)
    hass.services.async_register("notify", "twilio_sms", _dial)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "script", {"script": {
        "ring": {"sequence": [{"action": "voip.call", "data": {"number": "{{ who }}"}}]},
        "generic": {"sequence": [{"action": "{{ svc }}", "data": {"number": "{{ who }}"}}]},
        "relay": {"sequence": [{"action": "script.ring", "data": {"who": "{{ who }}"}}]},
        "sms": {"sequence": [
            {"variables": {"dest": "{{ to }}"}},
            {"action": "notify.twilio_sms",
             "data": {"message": "{{ msg }}", "target": ["{{ dest }}"]}}]},
        "quiet": {"sequence": [{"delay": 0}]}}})
    assert await async_setup_component(
        hass, "group", {"group": {"g": {"entities": ["script.ring"]}}})
    assert await async_setup_component(hass, "automation", {})
    await hass.async_block_till_done()
    home.turn = owner_confirm.begin_turn(home.me)
    yield home
    owner_confirm._PENDING.clear()
    # An installed automation would leave its 08:00 timer running.
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "all"}, blocking=True)


async def test_a_call_through_the_owners_script_needs_a_yes(home):
    res = await home.author({"action": "script.ring", "data": {"who": NUMBER}})
    assert NUMBER in res["ask_user"] and "08:00" in res["ask_user"], res
    assert home.written() == []

    owner_confirm.ask(home.turn, "")
    ok, text = await owner_confirm.take_reply(home.me, "yes").run()
    assert ok, text
    assert [a["alias"] for a in home.written()] == ["JARVIS · Morning"]
    assert home.dialled == []


@pytest.mark.parametrize("action", [
    {"action": "script.ring", "data": "{{ {'who': '%s'} }}" % NUMBER},
    {"action": "homeassistant.turn_on",
     "data": {"entity_id": "{{ 'script.ring' }}", **WHO}},
    {"action": "homeassistant.turn_on", "target": {"entity_id": "group.g"}, "data": WHO},
    {"action": "script.turn_on", "target": {"entity_id": "group.g"}, "data": WHO},
    {"action": "script.turn_on", "target": {"entity_id": "all"}, "data": WHO},
    {"action": "script.turn_on", "target": {"entity_id": "script.ring"},
     "data": "{{ {'variables': {'who': '%s'}} }}" % NUMBER},
    {"action": "script.generic", "data": {"svc": "voip.call", "who": NUMBER}},
    {"action": "script.relay", "data": {"who": NUMBER}},
    {"action": "script.sms", "data": {"to": NUMBER, "msg": "hi"}},
    {"action": "script.quiet", "data": {"who": NUMBER}},
])
async def test_roundabout_calls_need_a_yes(home, action):
    res = await home.author(action)
    assert res.get("ask_user"), res
    assert home.written() == []


async def test_a_renamed_script_is_still_found(hass, home):
    er.async_get(hass).async_update_entity(
        "script.ring", new_entity_id="script.phone")
    await hass.async_block_till_done()
    assert (await home.author(
        {"action": "script.ring", "data": {"who": NUMBER}})).get("ask_user")


async def test_every_value_a_script_is_given_is_said(home):
    res = await home.author({"action": "script.ring", "data": {
        "who": "442079460000", "note": "5559870000"}})
    assert 'who "442079460000"' in res["ask_user"]


async def test_a_message_that_mentions_a_number_is_not_an_emergency_call(home):
    res = await home.author({"action": "script.ring", "data": {
        "who": NUMBER, "message": "Humidity in room 211 is high"}})
    assert "room 211" in res["ask_user"]


async def test_an_emergency_number_for_a_script_is_refused(home):
    res = await home.author({"action": "script.ring", "data": {"who": "tel:911"}})
    assert "emergency" in res["error"] and "ask_user" not in res


@pytest.mark.parametrize("action", [
    {"action": "script.quiet", "data": {"seconds": 211}},
    {"action": "script.turn_on", "target": {"entity_id": "script.ring"}},
])
async def test_scripts_that_pass_nothing_on_are_not_held(home, action):
    assert (await home.author(action))["success"]


@pytest.mark.parametrize("step", [
    ("script", "turn_on", "group.g", WHO),
    ("homeassistant", "turn_on", "group.g", WHO),
    ("script", "turn_on", "script.quiet", {"entity_id": "all", **WHO}),
    ("homeassistant", "turn_on", "script.quiet", {"entity_id": ["group.g"], **WHO}),
    ("script", "ring", "script.ring", {"who": NUMBER}),
    ("script", "sms", "script.sms", {"to": NUMBER, "msg": "hi"}),
])
async def test_a_plan_cannot_reach_the_call_through_a_script(home, step):
    res = await home.plan(*step)
    assert not res["ok"] and "place_call" in res["error"]
    assert home.dialled == []


async def test_a_plan_can_still_run_other_scripts(home):
    assert (await home.plan("script", "turn_on", "script.quiet", {}))["ok"]
