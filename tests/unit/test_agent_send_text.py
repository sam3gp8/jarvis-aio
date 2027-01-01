"""The send_text agent tool: it is offered to the model, routes through
sms_link.async_send_text, and — critically — the model path never sets
allow_unapproved, so the model can only text the owner, a listed number, or a
saved contact. Empty args are rejected before any send."""
import json

import pytest

from fakes import FakeHass


@pytest.fixture
def agent(load):
    return load("agent")


def _tool(agent, name):
    for t in agent._scoped_tool_list(None):
        if t.get("function", {}).get("name") == name:
            return t["function"]
    return None


def test_send_text_tool_is_offered(agent):
    fn = _tool(agent, "send_text")
    assert fn is not None
    params = fn["parameters"]
    assert params["required"] == ["to", "message"] or set(params["required"]) == {"to", "message"}
    assert set(params["properties"]) >= {"to", "message"}
    # JSON-serializable (the schema sentinel guard)
    json.dumps(fn)


def test_send_text_in_tool_map(agent):
    assert "send_text" in agent._TOOL_MAP
    assert agent._TOOL_MAP["send_text"] is agent._exec_send_text


async def test_exec_send_text_never_allows_unapproved(agent, load, monkeypatch):
    sms = load("sms_link")
    seen = {}

    async def _capture(hass, to, message, **kw):
        seen["to"] = to
        seen["message"] = message
        seen["kw"] = kw
        return {"success": True, "to": "…4444"}
    monkeypatch.setattr(sms, "async_send_text", _capture)

    out = json.loads(await agent._exec_send_text(FakeHass(), {"to": "Alex", "message": "hi"}))
    assert out == {"success": True, "to": "…4444"}
    assert seen["to"] == "Alex" and seen["message"] == "hi"
    # the model path must NOT pass allow_unapproved=True (defaults to False)
    assert seen["kw"].get("allow_unapproved", False) is False


async def test_exec_send_text_rejects_empty_args(agent, load, monkeypatch):
    sms = load("sms_link")
    called = {"n": 0}

    async def _never(*a, **k):
        called["n"] += 1
        return {"success": True}
    monkeypatch.setattr(sms, "async_send_text", _never)

    assert "error" in json.loads(await agent._exec_send_text(FakeHass(), {"message": "hi"}))
    assert "error" in json.loads(await agent._exec_send_text(FakeHass(), {"to": "Alex"}))
    assert called["n"] == 0
