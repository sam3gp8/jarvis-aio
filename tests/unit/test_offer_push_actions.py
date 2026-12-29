"""Tests for actionable Yes/No buttons on proactive offers (#867)."""
from __future__ import annotations

import ast
import asyncio
import pathlib
import textwrap
import time
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _isolated_jarvis_config(load, tmp_path, monkeypatch):
    """Isolate jarvis_config to a per-test temp file so tests never leak disk state."""
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "CONFIG_PATH", tmp_path / "config.json")
    jc._loaded = False
    jc._cache = {}
    yield jc
    jc._loaded = False
    jc._cache = {}


@pytest.fixture
def cc(load):
    mod = load("cognitive_core")
    mod._CORE.pending_offer = None
    mod._CORE.hass = None
    mod._CORE.config = {}
    mod._CORE.autonomy_mgr = None
    mod._CORE.actions_taken = 0
    return mod


def _make_offer(
    cc,
    *,
    otype="proactive_stale_light",
    entity_ids=("light.dining",),
    domain="light",
    service="turn_off",
    pattern_key="lights_off_when_empty:dining",
    offer_key="stale:light.dining",
    asked_at=None,
    token=None,
    pushed_with_actions=False,
):
    offer = {
        "type": otype,
        "urgency": "low",
        "message": "Dining light has been on for 300 minutes. Shall I turn it off?",
        "offer": True,
        "offer_key": offer_key,
        "offer_token": token if token is not None else cc._new_offer_token(),
        "asked_at": time.monotonic() if asked_at is None else asked_at,
        "pattern_key": pattern_key,
        "action_data": {
            "domain": domain,
            "service": service,
            "entity_ids": list(entity_ids),
        },
    }
    if pushed_with_actions:
        offer["_pushed_with_actions"] = True
    return offer


class _FakeAutonomy:
    def __init__(self):
        self.accepted = []
        self.rejected = []

    async def async_record_acceptance(self, hass, pkey, conf):
        self.accepted.append((pkey, conf))
        return {"approvals": len(self.accepted), "granted": False}

    async def async_record_rejection(self, hass, pkey):
        self.rejected.append(pkey)

    def record_rejection(self, pkey):
        self.rejected.append(pkey)


def test_parse_offer_action_and_token_format(cc):
    tok = cc._new_offer_token()
    assert len(tok) >= 16
    assert cc.parse_offer_action(cc.offer_action_name("yes", tok)) == ("yes", tok)
    assert cc.parse_offer_action(cc.offer_action_name("no", tok)) == ("no", tok)
    assert cc.parse_offer_action("JARVIS_OFFER_YES:") == ("", "")
    assert cc.parse_offer_action("JARVIS_CONFIRM_YES:abc") == ("", "")
    assert cc.parse_offer_action("") == ("", "")
    assert cc.parse_offer_action(None) == ("", "")


def test_offer_actions_respects_flag_and_fail_closed_string_coercion(cc, _isolated_jarvis_config, fake_hass):
    jc = _isolated_jarvis_config
    offer = _make_offer(cc)

    # Default off -> no actions attached
    assert cc._offer_actions(offer, hass=fake_hass) == []

    # String "false" / "0" / "off" must fail CLOSED (never raw bool("false") == True)
    for falsy in ("false", "False", "0", "off"):
        jc.set_many({"confirm_push_actions": falsy})
        assert cc._offer_actions(offer, hass=fake_hass) == []

    # Enabled via jarvis_config -> Yes/No actions with per-offer token
    jc.set_many({"confirm_push_actions": True})
    acts = cc._offer_actions(offer, hass=fake_hass)
    assert acts == [
        {"action": f"{cc.OFFER_YES}{offer['offer_token']}", "title": "Yes"},
        {"action": f"{cc.OFFER_NO}{offer['offer_token']}", "title": "No"},
    ]

    # Explicit False in live runtime_config overrides jarvis_config True; None/"" falls through
    fake_hass.data["jarvis"] = {"e1": {"runtime_config": {"confirm_push_actions": False}}}
    assert cc._offer_actions(offer, hass=fake_hass) == []
    fake_hass.data["jarvis"] = {"e1": {"runtime_config": {"confirm_push_actions": ""}}}
    assert len(cc._offer_actions(offer, hass=fake_hass)) == 2

    # Non-offer or untokenized offer -> no actions
    assert cc._offer_actions({"type": "alert", "offer": False}, hass=fake_hass) == []
    assert cc._offer_actions({"type": "proactive_stale_light", "offer": True}, hass=fake_hass) == []


def test_emit_action_and_notify_all_devices_attach_buttons_and_fallback(cc, _isolated_jarvis_config, fake_hass):
    _isolated_jarvis_config.set_many({"confirm_push_actions": True})
    offer = _make_offer(cc)
    cfg = {"notify_service": "notify.mobile_app_phone"}

    # Quiet-hours push path in _emit_action attaches actions + OFFER_TAG and marks _pushed_with_actions
    asyncio.run(cc._emit_action(fake_hass, cfg, offer, sleeping=True))
    assert offer.get("_pushed_with_actions") is True
    calls = [c for c in fake_hass.service_calls if c[0] == "notify" and c[1] == "mobile_app_phone"]
    assert len(calls) == 1
    assert calls[0][2]["data"]["tag"] == cc.OFFER_TAG
    assert calls[0][2]["data"]["actions"][0]["action"] == f"{cc.OFFER_YES}{offer['offer_token']}"

    # _notify_all_devices: multi-device copies payload cleanly, and sent==0 fallback forwards notify_actions
    fake_hass.service_calls.clear()
    acts = cc._offer_actions(offer, hass=fake_hass)
    asyncio.run(
        cc._notify_all_devices(fake_hass, cfg, "msg", "proactive_stale_light", notify_actions=acts)
    )
    assert len(fake_hass.service_calls) == 1
    assert fake_hass.service_calls[0][2]["data"]["actions"] == acts

    fake_hass.service_calls.clear()
    fake_hass.services.register("notify", "mobile_app_a")
    fake_hass.services.register("notify", "mobile_app_b")
    asyncio.run(
        cc._notify_all_devices(fake_hass, cfg, "msg", "proactive_stale_light", notify_actions=acts)
    )
    assert len(fake_hass.service_calls) == 2
    assert fake_hass.service_calls[0][2]["data"] is not fake_hass.service_calls[1][2]["data"]
    assert fake_hass.service_calls[0][2]["data"]["tag"] == cc.OFFER_TAG


def test_push_yes_all_offer_types_and_failure_ack(cc, _isolated_jarvis_config, fake_hass, monkeypatch):
    _isolated_jarvis_config.set_many({"confirm_push_actions": True})
    auto = _FakeAutonomy()
    cc._CORE.hass = fake_hass
    cc._CORE.config = {"notify_service": "notify.mobile_app_phone"}
    cc._CORE.autonomy_mgr = auto

    executed = []
    exec_result = [True]

    async def _fake_exec(hass, action_data):
        executed.append(action_data)
        return exec_result[0]

    monkeypatch.setattr(cc, "_execute_action_data", _fake_exec)

    # 1. proactive_stale_light
    fake_hass.states.set("light.dining", "on")
    o1 = _make_offer(cc, pushed_with_actions=True)
    cc._CORE.pending_offer = o1
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", o1["offer_token"]), user_id="u1")
    ) == "Done — I turned the light off."
    assert auto.accepted == []  # push tap does not earn graduated autonomy
    assert [c for c in fake_hass.service_calls if c[2].get("message") == "clear_notification"] == []

    # 2. proactive_lights (multi-light: all off -> valid; 1 already on -> stale_state)
    fake_hass.states.set("light.den_1", "off")
    fake_hass.states.set("light.den_2", "off")
    o2 = _make_offer(cc, otype="proactive_lights", entity_ids=("light.den_1", "light.den_2"), service="turn_on")
    cc._CORE.pending_offer = o2
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", o2["offer_token"]), user_id="u1")
    ) == "Done — I turned the lights on."

    fake_hass.states.set("light.den_1", "on")
    o2_stale = _make_offer(cc, otype="proactive_lights", entity_ids=("light.den_1", "light.den_2"), service="turn_on")
    cc._CORE.pending_offer = o2_stale
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", o2_stale["offer_token"]), user_id="u1")
    ) == "That's already taken care of."

    # 3. proactive_hvac (idle in heat mode -> valid; already eco -> stale_state)
    fake_hass.states.set("climate.main", "heat", hvac_action="idle", preset_mode="none")
    o3 = _make_offer(cc, otype="proactive_hvac", entity_ids=("climate.main",), domain="climate", service="set_preset_mode")
    cc._CORE.pending_offer = o3
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", o3["offer_token"]), user_id="u1")
    ) == "Done — I set it to eco."

    fake_hass.states.set("climate.main", "heat", hvac_action="heating", preset_mode="eco")
    o3_eco = _make_offer(cc, otype="proactive_hvac", entity_ids=("climate.main",), domain="climate", service="set_preset_mode")
    cc._CORE.pending_offer = o3_eco
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", o3_eco["offer_token"]), user_id="u1")
    ) == "That's already taken care of."

    # 4. Unknown offer type -> "Done.", execution failure -> "I couldn't do that."
    o4 = _make_offer(cc, otype="proactive_custom")
    cc._CORE.pending_offer = o4
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", o4["offer_token"]), user_id="u1")
    ) == "Done."

    exec_result[0] = False
    o5 = _make_offer(cc, otype="proactive_stale_light")
    cc._CORE.pending_offer = o5
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", o5["offer_token"]), user_id="u1")
    ) == "I couldn't do that."


def test_push_no_and_stale_or_empty_tokens_and_no_tag_clobber(cc, _isolated_jarvis_config, fake_hass):
    _isolated_jarvis_config.set_many({"confirm_push_actions": True})
    auto = _FakeAutonomy()
    cc._CORE.hass = fake_hass
    cc._CORE.autonomy_mgr = auto

    # No tap declines and records rejection
    o1 = _make_offer(cc)
    cc._CORE.pending_offer = o1
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("no", o1["offer_token"]), user_id="u1")
    ) == "Alright, I'll leave it as is."
    assert cc._CORE.pending_offer is None
    assert auto.rejected == [o1["pattern_key"]]

    # Stale token while NO live offer exists -> "That question has expired."
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", "old-token-1"), user_id="u1")
    ) == "That question has expired."

    # Stale token while a NEWER live offer exists -> returns None (does NOT clobber newer OFFER_TAG or wipe offer!)
    newer = _make_offer(cc, token="newer-token-123456")
    cc._CORE.pending_offer = newer
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", "old-token-2"), user_id="u1")
    ) is None
    assert cc._CORE.pending_offer is newer

    # Empty token NEVER matches an untokenized legacy offer
    legacy = {"type": "proactive_stale_light", "offer": True}
    cc._CORE.pending_offer = legacy
    assert asyncio.run(cc.accept_pending_offer(token=""))["ok"] is False
    assert asyncio.run(cc.async_decline_pending_offer(token=""))["ok"] is False
    assert cc._CORE.pending_offer is legacy

    # Missing user_id -> silently ignored without consuming offer
    cc._CORE.pending_offer = newer
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", newer["offer_token"]), user_id="")
    ) is None
    assert cc._CORE.pending_offer is newer


def test_expiry_clears_slot_and_zero_asked_at_and_mobile_app_only_clear(cc, _isolated_jarvis_config, fake_hass, monkeypatch):
    _isolated_jarvis_config.set_many({"confirm_push_actions": True})
    auto = _FakeAutonomy()
    cc._CORE.hass = fake_hass
    cc._CORE.config = {"notify_service": "notify.mobile_app_phone"}
    cc._CORE.autonomy_mgr = auto

    # Expired offer via push tap clears _CORE.pending_offer immediately (doesn't linger)
    exp = _make_offer(cc, asked_at=0.0, pushed_with_actions=True)
    cc._CORE.pending_offer = exp
    monkeypatch.setattr(cc.time, "monotonic", lambda: float(cc.PROACTIVE_OFFER_COOLDOWN) + 5.0)
    assert asyncio.run(
        cc.handle_offer_push_action(fake_hass, cc.offer_action_name("yes", exp["offer_token"]), user_id="u1")
    ) == "That question has expired."
    assert cc._CORE.pending_offer is None

    # Expired decline does NOT record a spurious autonomy rejection
    exp2 = _make_offer(cc, asked_at=0.0, pushed_with_actions=True)
    cc._CORE.pending_offer = exp2
    res_dec = asyncio.run(cc.async_decline_pending_offer())
    assert res_dec["ok"] is False and res_dec["reason"] == "expired"
    assert auto.rejected == []
    assert len([c for c in fake_hass.service_calls if c[2].get("message") == "clear_notification"]) == 1

    # Non-mobile_app notify service (e.g. Telegram) must NEVER receive literal "clear_notification"
    fake_hass.service_calls.clear()
    cc._CORE.config = {"notify_service": "notify.telegram_owner"}
    exp3 = _make_offer(cc, asked_at=0.0, pushed_with_actions=True)
    cc._CORE.pending_offer = exp3
    assert cc.get_pending_offer() is None
    asyncio.run(fake_hass.drain())
    assert fake_hass.service_calls == []

    # Spoken offer (never pushed with buttons) must NOT send clear_notification even on mobile_app
    cc._CORE.config = {"notify_service": "notify.mobile_app_phone"}
    spoken = _make_offer(cc, asked_at=0.0, pushed_with_actions=False)
    cc._CORE.pending_offer = spoken
    assert cc.get_pending_offer() is None
    asyncio.run(fake_hass.drain())
    assert fake_hass.service_calls == []


def test_post_await_clear_guard_does_not_wipe_replacement_offer_notification(cc, fake_hass, monkeypatch):
    fake_hass.states.set("light.dining", "on")
    cc._CORE.hass = fake_hass
    cc._CORE.config = {"notify_service": "notify.mobile_app_phone"}
    o1 = _make_offer(cc, pushed_with_actions=True)
    o2 = _make_offer(cc, token="replacement-token-999", pushed_with_actions=True)
    cc._CORE.pending_offer = o1

    async def _exec_and_install_newer(hass, action_data):
        cc._CORE.pending_offer = o2  # simulate cognitive tick installing newer offer during await
        return True

    monkeypatch.setattr(cc, "_execute_action_data", _exec_and_install_newer)
    res = asyncio.run(cc.accept_pending_offer())
    assert res["ok"] is True
    # Because o2 replaced the pending offer during await, OFFER_TAG must NOT be cleared!
    assert [c for c in fake_hass.service_calls if c[2].get("message") == "clear_notification"] == []


def test_init_handler_dispatches_both_owner_confirm_and_offer_events(cc, load, _isolated_jarvis_config, fake_hass, monkeypatch):
    """Behaviorally execute __init__.py's _handle_owner_confirm_action on both event kinds."""
    _isolated_jarvis_config.set_many({
        "confirm_push_actions": True,
        "notify_service": "notify.mobile_app_phone",
    })
    oc = load("owner_confirm")
    src = (ROOT / "custom_components" / "jarvis" / "__init__.py").read_text()
    tree = ast.parse(src)
    handler_node = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_handle_owner_confirm_action"
    )
    fn_src = textwrap.dedent(ast.get_source_segment(src, handler_node))
    # Build closure environment matching async_setup_entry
    pkg = cc.__package__
    ns = {
        "hass": fake_hass,
        "entry": SimpleNamespace(entry_id="e1", data={}, options={}),
        "_LOGGER": SimpleNamespace(debug=lambda *a, **k: None, exception=lambda *a, **k: None),
        "__package__": pkg,
    }
    exec(compile(fn_src, "<init_confirm_handler>", "exec"), ns)
    handler = ns["_handle_owner_confirm_action"]

    # 1. Proactive offer Yes tap falls through owner_confirm and executes offer + sends OFFER_TAG ack
    fake_hass.states.set("light.dining", "on")
    executed = []

    async def _fake_exec(hass, action_data):
        executed.append(action_data)
        return True

    monkeypatch.setattr(cc, "_execute_action_data", _fake_exec)
    offer = _make_offer(cc, pushed_with_actions=True)
    cc._CORE.hass = fake_hass
    cc._CORE.config = {"notify_service": "notify.mobile_app_phone"}
    cc._CORE.pending_offer = offer

    ev = SimpleNamespace(
        data={"action": cc.offer_action_name("yes", offer["offer_token"])},
        context=SimpleNamespace(user_id="owner-1"),
    )
    asyncio.run(handler(ev))
    assert len(executed) == 1
    assert len(fake_hass.service_calls) == 1
    dom, svc, payload = fake_hass.service_calls[0]
    assert (dom, svc) == ("notify", "mobile_app_phone")
    assert payload["message"] == "Done — I turned the light off."
    assert payload["data"]["tag"] == cc.OFFER_TAG

    # 2. Owner-confirm tap still works and sends CONFIRM_TAG ack
    fake_hass.service_calls.clear()
    ran = []

    async def _run_oc():
        ran.append(1)
        return True, "Renamed."

    speaker = oc.Speaker("conv-1", "owner-1")
    oc.discard(speaker)
    turn = oc.begin_turn(speaker)
    oc.propose("Rename room?", "rename", _run_oc)
    oc.ask(turn, "Sure.")
    prop = oc.pending(speaker)
    assert prop is not None
    ev_oc = SimpleNamespace(
        data={"action": oc.action_name("yes", prop.token)},
        context=SimpleNamespace(user_id="owner-1"),
    )
    asyncio.run(handler(ev_oc))
    assert ran == [1]
    assert fake_hass.service_calls[0][2]["data"]["tag"] == oc.CONFIRM_TAG
