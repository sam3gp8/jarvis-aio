"""An automation that calls, written by the model, against real Home Assistant."""
import json

import yaml
from homeassistant.setup import async_setup_component

from custom_components.jarvis import agent, owner_confirm, sip_call

NUMBER = "+15551112222"


async def test_a_call_passed_through_the_owners_script_needs_a_yes(
        hass, tmp_path, monkeypatch):
    # What the reload after writing reads back.
    (tmp_path / "configuration.yaml").write_text("automation: !include automations.yaml\n")
    monkeypatch.setattr(hass.config, "path", lambda *p: str(tmp_path.joinpath(*p)))
    cfg = {"sip_enabled": True, "sip_call_service": "voip.call"}
    monkeypatch.setattr(sip_call, "_opt", lambda h, k, d=None: cfg.get(k, d))
    dialled = []

    async def _dial(call):
        dialled.append(call.data)
    hass.services.async_register("voip", "call", _dial)
    assert await async_setup_component(hass, "script", {"script": {
        "ring": {"sequence": [{"action": "voip.call", "data": {"number": "{{ who }}"}}]},
        "quiet": {"sequence": [{"delay": 1}]}}})
    assert await async_setup_component(hass, "automation", {})

    async def author(alias, script):
        return json.loads(await agent._exec_create_automation(hass, {
            "alias": alias, "trigger": [{"trigger": "time", "at": "08:00"}],
            "action": [{"action": script, "data": {"who": NUMBER}}]}))

    def written():
        path = tmp_path / "automations.yaml"
        return yaml.safe_load(path.read_text()) if path.exists() else []

    me = owner_confirm.Speaker("c", "u")
    turn = owner_confirm.begin_turn(me)
    res = await author("Morning", "script.ring")
    assert NUMBER in res["ask_user"] and "08:00" in res["ask_user"], res
    assert written() == []

    owner_confirm.ask(turn, "")
    ok, text = await owner_confirm.take_reply(me, "yes").run()
    assert ok, text
    assert [a["alias"] for a in written()] == ["JARVIS · Morning"]

    # A script that doesn't call anyone needs no question.
    assert (await author("Calm", "script.quiet"))["success"]
    assert dialled == []
