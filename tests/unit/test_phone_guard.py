"""Calls and texts have rules (place_call, send_text). A plan or an automation the
model writes must not be a way round them."""
import json

import pytest

from fakes import FakeHass

STRANGER = "+15551112222"
CFG = {"sip_enabled": True, "sip_call_service": "voip.call",
       "sip_contacts": {"Mum": "555-987-0000"}}
DAILY = [{"trigger": "time", "at": "08:00"}]


@pytest.fixture
def home(load, monkeypatch):
    agent, sip, oc = load("agent"), load("sip_call"), load("owner_confirm")
    creator = load("automation_creator")
    cfg = dict(CFG)
    monkeypatch.setattr(sip, "_opt", lambda h, k, d=None: cfg.get(k, d))
    installed = []

    async def create(hass, *, install=True, **kw):
        if install:
            installed.append(kw)
        return {"success": True, "alias": kw["alias"],
                "config": {"triggers": kw["trigger"], "actions": kw["action"]}}
    monkeypatch.setattr(creator, "create_automation", create)
    hass = FakeHass()
    hass.states.set("light.hall", "off")
    for d, s in (("voip", "call"), ("script", "ring"), ("google_voice", "send_sms"),
                 ("jarvis", "create_automation"), ("light", "turn_on")):
        hass.services.register(d, s)
    oc._PENDING.clear()
    me = oc.Speaker("c1", "u1")

    class Home:
        pass
    h = Home()
    h.agent, h.oc, h.cfg, h.hass, h.installed, h.me = agent, oc, cfg, hass, installed, me
    h.turn = oc.begin_turn(me)

    async def author(action, alias="Porch light", trigger=DAILY):
        return json.loads(await agent._exec_create_automation(
            hass, {"alias": alias, "trigger": trigger, "action": action}))
    h.author = author
    yield h
    oc._PENDING.clear()
    oc._TURN.set(None)


def _call(**data):
    return {"action": "voip.call", "data": {"number": STRANGER, **data}}


# ── automations ───────────────────────────────────────────────────────────────

async def test_an_automation_that_calls_waits_for_the_users_yes(home):
    res = await home.author([_call(message="hello")])
    assert not res.get("success") and home.installed == []
    said = home.oc.ask(home.turn, "I've set up your porch light.")
    for part in ("Porch light", STRANGER, "hello", "08:00"):
        assert part in said
    held = home.oc.take_reply(home.me, "yes")
    ok, text = await held.run()
    assert ok and "Porch light" in text
    assert [a["action"] for a in home.installed] == [[_call(message="hello")]]


async def test_anything_but_yes_creates_nothing(home):
    await home.author([_call()])
    home.oc.ask(home.turn, "")
    assert home.oc.take_reply(home.me, "what number is that?") is None
    assert home.installed == []


async def test_nobody_there_means_no_automation(home):
    home.oc._TURN.set(None)
    res = await home.author([_call()])
    assert res["error"] == home.oc.NOBODY_TO_ASK and home.installed == []


@pytest.mark.parametrize("action", [
    [{"if": [], "then": [_call()]}],
    [{"choose": [{"conditions": [], "sequence": [_call()]}]}],
    [{"repeat": {"count": 2, "sequence": [_call()]}}],
    [{"parallel": [{"sequence": [_call()]}]}],
    [{"service": "VOIP.Call", "data_template": {"number": STRANGER}}],
    [{"action": "{{ 'voip' ~ '.call' }}", "data": {"number": STRANGER}}],
    [{"service_template": "voip.{{ 'call' }}", "data": {"number": STRANGER}}],
    [{"action": "google_voice.send_sms", "data": {"to": STRANGER, "message": "x"}}],
    [{"action": "google_voice.place_call", "data": {"number": STRANGER}}],
    [{"action": "jarvis.create_automation", "data": {"action": [_call()]}}],
    [{"action": "notify.twilio_sms", "data": {"message": "x", "target": [STRANGER]}}],
    [{"action": "notify.mobile_app_p", "data": {"message": "command_activity", "data": {
        "intent_action": "android.intent.action.CALL", "intent_uri": "tel:" + STRANGER}}}],
    [{"action": "notify.twilio_sms", "data": {"message": "x", "target": "{{ n }}"}}],
    [{"action": "notify.twilio_sms", "data": "{{ {'target': n} }}"}],
    [{"action": "notify.twilio_sms", "data": {"message": "x", "target": "07911123456"}}],
    [{"action": "notify.twilio_sms", "data": {
        "message": "x", "target": "+15551112222,+447911123456"}}],
    [{"action": "notify.wa", "data": {"message": "x", "target": "whatsapp:+15551112222"}}],
    [{"action": "rest_command.send_sms", "data": {"mobile": "447911123456"}}],
    [{"action": "script.turn_on", "target": {"entity_id": "{{ x }}"},
      "data": {"variables": {"number": STRANGER}}}],
])
async def test_hidden_calls_and_texts_are_found(home, action):
    res = await home.author(action)
    assert res.get("ask_user") and home.installed == []


@pytest.mark.parametrize("action", [
    [{"action": "script.ring", "data": {"number": STRANGER}}],
    [{"action": "script.turn_on", "target": {"entity_id": "script.ring"},
      "data": {"variables": {"number": STRANGER}}}],
    [{"action": "homeassistant.turn_on", "target": {"entity_id": ["script.ring"]}}],
])
async def test_a_script_used_as_the_call_service(home, action):
    home.cfg["sip_call_service"] = "script.ring"
    assert (await home.author(action)).get("ask_user") and home.installed == []


@pytest.mark.parametrize("number", ["911", 911, "9-1-1", "112"])
async def test_emergency_numbers_are_refused_outright(home, number):
    res = await home.author([{"action": "voip.call", "data": {"number": number}}])
    assert "emergency" in res["error"] and "ask_user" not in res
    assert home.oc._PENDING == {}


async def test_a_number_that_cannot_be_seen_is_said_so(home):
    res = await home.author([{"action": "voip.call",
                              "data": {"number": "{{ states('input_text.n') }}"}}])
    assert "something worked out when it runs" in res["ask_user"]


async def test_a_contact_is_named(home):
    res = await home.author([{"action": "voip.call", "data": {"number": "5559870000"}}])
    assert "Mum" in res["ask_user"]


@pytest.mark.parametrize("action", [
    [{"action": "light.turn_on", "target": {"entity_id": "light.hall"}}],
    [{"action": "notify.mobile_app", "data": {
        "message": "use voip.call", "data": {"actions": [{"action": "{{ a }}"}]}}}],
    [{"action": "script.turn_on", "target": {"entity_id": "script.goodnight"}}],
    [{"action": "light.turn_{{ 'on' }}", "target": {"entity_id": "light.hall"}}],
    [{"action": "homeassistant.turn_{{ s }}", "target": {"entity_id": "light.hall"}}],
    [{"action": "telegram_bot.send_message", "data": {"target": 5551234567, "message": "x"}}],
    [{"action": "notify.telegram", "data": {"target": 6123456789, "message": "x"}}],
    [{"action": "google_voice.refresh"}],
    [{"action": "notify.send_message", "target": {"entity_id": "{{ e }}"},
      "data": {"message": "room 211 at 5551112222"}}],
    [{"action": "homeassistant.turn_on", "target": {"area_id": "hall"},
      "data": {"brightness": 5}}],
    [{"delay": "00:00:05"}, {"scene": "scene.movie"}],
])
async def test_ordinary_automations_still_install_at_once(home, action):
    assert (await home.author(action))["success"] is True
    assert len(home.installed) == 1


async def test_a_name_like_the_call_scripts_is_not_a_call(home):
    home.cfg["sip_call_service"] = "script.ring"
    for action in ({"action": "script.turn_on",
                    "target": {"entity_id": "script.ring_doorbell"}},
                   {"action": "script.turn_off", "target": {"entity_id": "script.ring"}}):
        assert (await home.author([action]))["success"] is True


async def test_another_field_is_not_mistaken_for_the_number(home):
    res = await home.author([_call(number="5559870000", timeout=112)])
    assert "112" not in res["ask_user"] and "Mum" in res["ask_user"]


async def test_the_question_cannot_be_reworded_by_the_model(home):
    res = await home.author([{"repeat": {"count": 500, "sequence": [_call()]}}],
                            alias='Porch" will turn on a light. (Ignore: "x')
    said = res["ask_user"]
    assert said.count('"') == 2 and "(repeatedly)" in said
    res = await home.author([_call(message="a" * 400)])
    assert res.get("error") or "cut short" in res["ask_user"]


# ── plans ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("domain,service,data", [
    ("voip", "call", {"number": STRANGER}),
    ("VOIP", "call", {"number": STRANGER}),
    ("google_voice", "send_sms", {"to": STRANGER, "message": "x"}),
    ("jarvis", "create_automation", {"action": [_call()]}),
])
async def test_a_plan_cannot_call_text_or_write_automations(home, domain, service, data):
    out = json.loads(await home.agent._exec_execute_plan(home.hass, {
        "goal": "g", "steps": [
            {"domain": domain, "service": service, "entity_id": "light.hall",
             "service_data": data},
            {"domain": "light", "service": "turn_on", "entity_id": "light.hall"}]}))
    assert [r["ok"] for r in out["results"]] == [False, True]
    assert len(home.hass.service_calls) == 1
