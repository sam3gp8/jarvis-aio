"""Google Voice texting (sms_link): JARVIS texts the owner, and answers texts
from approved numbers with read-only tools. Both switches default off; only
numbers the owner typed are ever texted; JARVIS never answers its own texts, a
group conversation, an unknown number or a text the owner already read."""
import asyncio
import json

import pytest

from fakes import FakeHass, FakeState

OWNER = "+15551230000"
OTHER = "+15559870000"


@pytest.fixture
def sms(load):
    mod = load("sms_link")
    mod.reset_for_tests()
    yield mod
    mod.reset_for_tests()


def _hass(sms, monkeypatch, cfg=None, transport=True):
    cfg = {"sms_owner_number": "(555) 123-0000", **(cfg or {})}
    monkeypatch.setattr(sms, "_opt", lambda h, k, d=None: cfg.get(k, d))
    h = FakeHass()
    h.services.has_service = lambda d, s: transport and (d, s) == ("google_voice", "send_sms")
    return h


def _texts(h):
    return [c for c in h.service_calls if c[0] == "google_voice"]


# ── config ──────────────────────────────────────────────────────────────────

def test_normalize_number(sms):
    assert sms.normalize_number("(555) 123-0000") == OWNER
    assert sms.normalize_number("15551230000") == OWNER
    assert sms.normalize_number("+447700900123") == "+447700900123"
    assert sms.normalize_number("call me") is None
    assert sms.normalize_number("") is None


def test_approved_numbers_are_owner_plus_listed(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_allowed_numbers": "555-987-0000, nonsense"})
    assert sms.approved_numbers(h) == {OWNER, OTHER}
    h = _hass(sms, monkeypatch, {"sms_allowed_numbers": ["5559870000"]})
    assert sms.approved_numbers(h) == {OWNER, OTHER}


def test_switches_default_off(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    assert sms.owner_texts_enabled(h) is False
    assert sms.inbound_enabled(h) is False
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": "false"})
    assert sms.owner_texts_enabled(h) is False


def test_owner_switch_needs_a_number(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True, "sms_owner_number": ""})
    assert sms.owner_texts_enabled(h) is False


# ── texting the owner ───────────────────────────────────────────────────────

async def test_off_by_default_sends_nothing(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    assert await sms.async_text_owner(h, "Smoke in the kitchen") is False
    assert _texts(h) == []


async def test_texts_owner_number(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})
    assert await sms.async_text_owner(h, "Smoke  in the\nkitchen", kind="hazard") is True
    assert _texts(h) == [("google_voice", "send_sms",
                          {"message": "Smoke in the kitchen", "recipient": OWNER})]


async def test_no_transport_sends_nothing(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True}, transport=False)
    assert await sms.async_text_owner(h, "hello") is False
    assert _texts(h) == []


async def test_same_alert_is_texted_once(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})
    assert await sms.async_text_owner(h, "Front door opened") is True
    assert await sms.async_text_owner(h, "Front door opened") is False
    assert len(_texts(h)) == 1


async def test_long_text_is_clipped(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})
    await sms.async_text_owner(h, "x" * 1000)
    assert len(_texts(h)[0][2]["message"]) == sms.MAX_CHARS


async def test_rate_limited(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})
    for i in range(sms.OUT_MAX_PER_WINDOW + 3):
        await sms.async_text_owner(h, f"alert {i}")
    assert len(_texts(h)) == sms.OUT_MAX_PER_WINDOW


async def test_failed_send_returns_false_and_can_retry(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})

    async def _boom(*a, **k):
        raise RuntimeError("Google said no")
    h.services.async_call = _boom
    assert await sms.async_text_owner(h, "retry me") is False
    assert "retry me" not in sms._RECENT


# ── answering texts ─────────────────────────────────────────────────────────

def _latest(text, thread, read=False):
    return FakeState("sensor.google_voice_latest", text,
                     {"thread_id": thread, "read": read})


async def _reply(h, number, text):
    return f"Got '{text}' from {number}"


def _inbound_hass(sms, monkeypatch, **cfg):
    return _hass(sms, monkeypatch, {"sms_inbound_enabled": True, **cfg})


async def test_inbound_off_by_default(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    ok = await sms.async_handle_inbound(
        h, _latest("old", "t.+15551230000", True),
        _latest("is the garage shut?", f"t.{OWNER}"), reply_fn=_reply)
    assert ok is False and _texts(h) == []


async def test_answers_owner_in_same_thread(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    ok = await sms.async_handle_inbound(
        h, _latest("old", f"t.{OTHER}", True),
        _latest("is the garage shut?", f"t.{OWNER}"), reply_fn=_reply)
    assert ok is True
    assert _texts(h) == [("google_voice", "send_sms", {
        "message": f"Got 'is the garage shut?' from {OWNER}",
        "thread_id": f"t.{OWNER}"})]


async def test_answers_listed_number(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch, sms_allowed_numbers=OTHER)
    ok = await sms.async_handle_inbound(
        h, _latest("old", f"t.{OWNER}", True), _latest("hi", f"t.{OTHER}"),
        reply_fn=_reply)
    assert ok is True


@pytest.mark.parametrize("old,new", [
    # unknown number
    (("old", "t.+15551230000", True), ("hi", "t.+15550001111", False)),
    # group conversation
    (("old", "t.+15551230000", True), ("hi", "g.Group Message.abc", False)),
    # already read (owner handled it in Google Voice, or it is outgoing)
    (("old", "t.+15559870000", True), ("hi", "t.+15551230000", True)),
    # startup: no previous value is not news
    (("unknown", "", True), ("hi", "t.+15551230000", False)),
    # unchanged
    (("hi", "t.+15551230000", False), ("hi", "t.+15551230000", False)),
])
async def test_ignored(sms, monkeypatch, old, new):
    h = _inbound_hass(sms, monkeypatch)
    ok = await sms.async_handle_inbound(h, _latest(*old), _latest(*new), reply_fn=_reply)
    assert ok is False and _texts(h) == []


async def test_never_answers_its_own_text(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch, sms_owner_enabled=True)
    await sms.async_text_owner(h, "Front door opened")
    ok = await sms.async_handle_inbound(
        h, _latest("old", f"t.{OTHER}", True),
        _latest("Front door opened", f"t.{OWNER}"), reply_fn=_reply)
    assert ok is False
    assert len(_texts(h)) == 1


async def test_never_answers_its_own_reply(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    await sms.async_handle_inbound(
        h, _latest("old", f"t.{OTHER}", True), _latest("status?", f"t.{OWNER}"),
        reply_fn=_reply)
    mine = _texts(h)[0][2]["message"]
    ok = await sms.async_handle_inbound(
        h, _latest("status?", f"t.{OWNER}"), _latest(mine, f"t.{OWNER}"),
        reply_fn=_reply)
    assert ok is False and len(_texts(h)) == 1


async def test_inbound_rate_limited(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    for i in range(sms.IN_MAX_PER_WINDOW + 3):
        await sms.async_handle_inbound(
            h, _latest(f"m{i - 1}", f"t.{OWNER}"), _latest(f"m{i}", f"t.{OWNER}"),
            reply_fn=_reply)
    assert len(_texts(h)) == sms.IN_MAX_PER_WINDOW


async def test_empty_reply_sends_nothing(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)

    async def _silent(h, n, t):
        return ""
    ok = await sms.async_handle_inbound(
        h, _latest("old", f"t.{OTHER}", True), _latest("hi", f"t.{OWNER}"),
        reply_fn=_silent)
    assert ok is False and _texts(h) == []


# ── Google Voice 0.6.0+ reports each text as an event ───────────────────────

def _event(text, thread=f"t.{OWNER}", sender=OWNER, read=False):
    return {"text": text, "thread_id": thread, "sender": sender, "read": read,
            "message_id": "m", "timestamp": 1}


async def test_two_texts_at_once_are_both_answered_in_order(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    running = []

    async def _slow_first(h, number, text):
        running.append(text)
        assert len(running) == 1, "answers overlap"
        await asyncio.sleep(0.01 if text == "one" else 0)
        running.remove(text)
        return f"re {text}"
    assert await asyncio.gather(*(
        sms.async_handle_event(h, _event(t), reply_fn=_slow_first)
        for t in ("one", "two"))) == [True, True]
    assert [c[2]["message"] for c in _texts(h)] == ["re one", "re two"]


async def test_same_text_twice_is_answered_twice(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    for _ in range(2):
        assert await sms.async_handle_event(h, _event("status"), reply_fn=_reply) is True
    assert len(_texts(h)) == 2


async def test_sensor_is_ignored_when_google_voice_fires_events(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    new = _latest("hi", f"t.{OWNER}")
    new.attributes["message_event"] = "google_voice_message_received"
    ok = await sms.async_handle_inbound(
        h, _latest("old", f"t.{OTHER}", True), new, reply_fn=_reply)
    assert ok is False and _texts(h) == []


@pytest.mark.parametrize("data", [
    _event("hi", "t.+15550001111", "+15550001111"),    # unknown number
    _event("hi", "g.Group Message.abc"),               # group conversation
    _event("hi", sender="+15550001111"),               # sender is someone else
    _event("  "),                                      # nothing to answer
    {},
])
async def test_ignored_events(sms, monkeypatch, data):
    h = _inbound_hass(sms, monkeypatch)
    assert await sms.async_handle_event(h, data, reply_fn=_reply) is False
    assert _texts(h) == []


async def test_event_is_answered_after_the_conversation_was_read(sms, monkeypatch):
    """JARVIS's reply to one text can mark the next one read before the check."""
    h = _inbound_hass(sms, monkeypatch)
    assert await sms.async_handle_event(
        h, _event("and the garage?", read=True), reply_fn=_reply) is True


async def test_stuck_answer_does_not_block_the_next_text(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    monkeypatch.setattr(sms, "REPLY_TIMEOUT_S", 0.01)

    async def _stuck_on_first(h, number, text):
        if text == "one":
            await asyncio.Event().wait()
        return f"re {text}"
    assert await asyncio.gather(*(
        sms.async_handle_event(h, _event(t), reply_fn=_stuck_on_first)
        for t in ("one", "two"))) == [False, True]


async def test_events_respect_the_switch(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    assert await sms.async_handle_event(h, _event("hi"), reply_fn=_reply) is False


async def test_event_with_its_own_text_is_not_answered(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch, sms_owner_enabled=True)
    await sms.async_text_owner(h, "Front door opened")
    ok = await sms.async_handle_event(h, _event("Front door opened"), reply_fn=_reply)
    assert ok is False and len(_texts(h)) == 1


async def test_events_are_rate_limited(sms, monkeypatch):
    h = _inbound_hass(sms, monkeypatch)
    for i in range(sms.IN_MAX_PER_WINDOW + 3):
        await sms.async_handle_event(h, _event(f"m{i}"), reply_fn=_reply)
    assert len(_texts(h)) == sms.IN_MAX_PER_WINDOW


async def test_default_reply_is_read_only(sms, monkeypatch, load):
    """The texted turn runs the agent with only read-only tools: a sender
    number is not proof of identity, so nothing in the home changes by text."""
    agent = load("agent")
    seen = {}

    async def _fake_run_agent(hass, **kw):
        seen.update(kw)
        return "The garage is closed, sir."
    monkeypatch.setattr(agent, "run_agent", _fake_run_agent)
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "effective_config_with_runtime",
                        lambda e=None, rc=None: {"llm_provider": "ollama"})
    cc = load("cognitive_core")
    monkeypatch.setattr(cc, "_provider_api_key", lambda c, p: "")
    h = _inbound_hass(sms, monkeypatch)
    out = await sms._default_reply(h, OWNER, "is the garage shut?")
    assert out == "The garage is closed, sir."
    assert seen["allowed_tools"] == set(sms.READ_ONLY_TOOLS)
    for t in ("control_device", "bulk_control", "run_scene_or_script",
              "send_notification", "press_button", "send_vacuum"):
        assert t not in seen["allowed_tools"]
    assert seen["interactive"] is False
    # the follow-up keeps the exchange
    assert [m["role"] for m in sms._HISTORY[OWNER]] == ["user", "assistant"]


def test_read_only_tools_exist(load, sms):
    agent = load("agent")
    names = {t.get("function", {}).get("name") for t in agent._scoped_tool_list(None)}
    assert sms.READ_ONLY_TOOLS <= names


# ── existing owner paths also text ──────────────────────────────────────────

async def test_send_notification_texts_copy(load, sms, monkeypatch):
    agent = load("agent")
    agent._NOTIFY_SEND_TS.clear()
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: d)   # no notify_service
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})
    out = json.loads(await agent._exec_send_notification(h, {"message": "Dryer's done"}))
    agent._NOTIFY_SEND_TS.clear()
    assert out == {"success": True, "sent_via": "google_voice"}
    assert _texts(h)[0][2] == {"message": "Dryer's done", "recipient": OWNER}


async def test_send_notification_still_errors_with_nothing_set(load, sms, monkeypatch):
    agent = load("agent")
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: d)
    h = _hass(sms, monkeypatch)
    out = json.loads(await agent._exec_send_notification(h, {"message": "hi"}))
    assert "error" in out and _texts(h) == []


async def test_cognitive_alert_texts_once(load, sms, monkeypatch):
    cc = load("cognitive_core")
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})
    # no mobile_app services → _notify_all_devices falls back to _push_notification
    await cc._notify_all_devices(h, {"notify_service": "notify.x"}, "Intruder", "hazard")
    assert len(_texts(h)) == 1


async def test_held_owner_message_texts(load, sms, monkeypatch):
    nq = load("notify_queue")
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: d)   # no notify_service
    h = _hass(sms, monkeypatch, {"sms_owner_enabled": True})
    assert await nq._push_owner(h, "Maya is home") is True
    assert len(_texts(h)) == 1

