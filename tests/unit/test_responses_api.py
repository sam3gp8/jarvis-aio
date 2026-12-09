"""OpenAI Responses-API tool calling (#680).

A newer OpenAI model (the gpt-5 / gpt-6 generation, e.g. gpt-6-luna) is served
through the Responses API and REJECTS the Chat Completions ``tools`` parameter.
Before the fix, JARVIS read that 400 as "this model can't call tools", silently
dropped every tool, and answered in prose ("0 tool(s) available") — so it could
no longer control the home. Now the provider re-issues the SAME tools-bearing
turn on the Responses API (which the model DOES support), translating the request
and reply back into the Chat-Completions shapes the agent loop already speaks.
"""
import types

import pytest

from fakes import FakeHass


@pytest.fixture
def llm(load):
    return load("llm_provider")


@pytest.fixture
def agent(load):
    return load("agent")


_CC_TOOL = {
    "type": "function",
    "function": {
        "name": "control_device",
        "description": "Control a device",
        "parameters": {
            "type": "object",
            "properties": {"action": {"type": "string"},
                           "entity_id": {"type": "string"}},
            "required": ["action"],
        },
    },
}


# ── fake Responses-API objects (attribute-style, like the real SDK) ──────────
class _RespText:
    def __init__(self, text):
        self.type = "output_text"
        self.text = text


class _RespMessage:
    def __init__(self, text):
        self.type = "message"
        self.role = "assistant"
        self.content = [_RespText(text)]


class _RespFunctionCall:
    def __init__(self, name, arguments, call_id):
        self.type = "function_call"
        self.name = name
        self.arguments = arguments
        self.call_id = call_id


class _RespResult:
    def __init__(self, output, status="completed", usage=None):
        self.output = list(output)
        self.status = status
        self.usage = usage
        self.output_text = "".join(
            c.text for it in self.output
            for c in (getattr(it, "content", None) or [])
            if getattr(c, "text", None))


class _FakeResponses:
    """Fake ``client.responses``. Each queued item is returned, or raised if it is
    an Exception (to exercise the parameter-adaptation retry)."""
    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self._results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeCompletions:
    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self._results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeClient:
    def __init__(self, cc=None, responses=None, with_responses=True):
        self.chat = types.SimpleNamespace(completions=_FakeCompletions(cc or []))
        if with_responses:
            self.responses = _FakeResponses(responses or [])


# ── _openai_wants_responses_api (routing detector) ───────────────────────────

_WANTS = [
    "400 - This model is only supported in the Responses API. Use the Responses API.",
    "Error: this model is not supported in chat completions; use the responses endpoint",
    "Unsupported parameter: 'tools' is not supported with this model",
    "400 unsupported_parameter: 'tool_choice' is not supported with this model",
]

_DOES_NOT_WANT = [
    # a genuinely tool-less model — must answer in prose, NOT route to Responses
    "`tool calling` is not supported with this model",
    "This model does not support tools.",
    # connectivity / unrelated
    "Connection timed out",
    "429 rate limit exceeded",
    "400 invalid_request_error: missing required parameter 'model'",
    "",
]


@pytest.mark.parametrize("msg", _WANTS)
def test_wants_responses_api_true(llm, msg):
    assert llm._openai_wants_responses_api(RuntimeError(msg)) is True


@pytest.mark.parametrize("msg", _DOES_NOT_WANT)
def test_wants_responses_api_false(llm, msg):
    assert llm._openai_wants_responses_api(RuntimeError(msg)) is False


# ── request translation ──────────────────────────────────────────────────────

def test_tools_translated_to_flat_responses_shape(llm):
    out = llm._responses_tools_from_chat([_CC_TOOL])
    assert out == [{
        "type": "function",
        "name": "control_device",
        "description": "Control a device",
        "parameters": _CC_TOOL["function"]["parameters"],
    }]


def test_already_flat_tool_passes_through(llm):
    flat = {"type": "function", "name": "x", "parameters": {}}
    assert llm._responses_tools_from_chat([flat]) == [flat]


def test_messages_translated_with_toolcall_roundtrip(llm):
    messages = [
        {"role": "system", "content": "You are JARVIS."},
        {"role": "user", "content": "turn on the den light"},
        {"role": "assistant", "content": "",
         "tool_calls": [{"id": "call_1", "type": "function",
                         "function": {"name": "control_device",
                                      "arguments": '{"action":"turn_on"}'}}]},
        {"role": "tool", "tool_call_id": "call_1", "content": "done"},
    ]
    out = llm._responses_input_from_messages(messages)
    assert out[0] == {"role": "system", "content": "You are JARVIS."}
    assert out[1] == {"role": "user", "content": "turn on the den light"}
    # the assistant tool call becomes a function_call item keyed by call_id
    fc = out[2]
    assert fc["type"] == "function_call"
    assert fc["call_id"] == "call_1"
    assert fc["name"] == "control_device"
    assert fc["arguments"] == '{"action":"turn_on"}'
    # the tool result becomes a function_call_output with the SAME call_id, so the
    # Responses API can match it to the call on the next turn
    out_item = out[3]
    assert out_item["type"] == "function_call_output"
    assert out_item["call_id"] == "call_1"
    assert out_item["output"] == "done"


def test_list_content_is_flattened_to_text(llm):
    msg = [{"role": "user",
            "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}]
    out = llm._responses_input_from_messages(msg)
    assert out[0]["content"] == "a\nb"


# ── response parsing ──────────────────────────────────────────────────────────

def test_parse_responses_result_object_style(llm):
    resp = _RespResult([
        _RespFunctionCall("control_device", '{"action":"turn_on","entity_id":"light.den"}', "call_9"),
    ])
    r = llm._parse_responses_result(resp)
    assert r["tool_calls"] == [{"id": "call_9", "name": "control_device",
                                "args": {"action": "turn_on", "entity_id": "light.den"}}]
    assert r["text"] == ""
    assert r["finish_reason"] == "stop"


def test_parse_responses_result_dict_style(llm):
    resp = {"status": "completed", "output": [
        {"type": "function_call", "name": "foo", "arguments": '{"a": 1}', "call_id": "c1"},
        {"type": "message", "content": [{"type": "output_text", "text": "Done, sir."}]},
    ]}
    r = llm._parse_responses_result(resp)
    assert r["tool_calls"] == [{"id": "c1", "name": "foo", "args": {"a": 1}}]
    assert r["text"] == "Done, sir."


def test_parse_responses_result_output_text_fallback(llm):
    class _R:
        output = []
        status = "completed"
        output_text = "fallback text"
        usage = None
    assert llm._parse_responses_result(_R())["text"] == "fallback text"


# ── OpenAIProvider.chat: route to Responses on the rejection, then cache ──────

def test_chat_routes_to_responses_on_rejection_and_caches(llm, monkeypatch):
    monkeypatch.setattr(llm, "_RESPONSES_API_MODELS", set())
    monkeypatch.setattr(llm, "_record_usage_shadow", lambda *a, **k: None)
    prov = object.__new__(llm.OpenAIProvider)
    prov.name, prov.model = "openai", "gpt-6-luna"

    reject = RuntimeError("400 - Use the Responses API. 'tools' is not supported "
                          "with this model in chat completions.")
    call = _RespResult([
        _RespFunctionCall("control_device", '{"action":"turn_on","entity_id":"light.den"}', "call_1"),
    ])
    prov._client = _FakeClient(cc=[reject], responses=[call])

    out = prov.chat([{"role": "user", "content": "turn on den"}], tools=[_CC_TOOL],
                    max_tokens=1024, temperature=0.7)
    assert out["tool_calls"][0]["name"] == "control_device"
    assert out["tool_calls"][0]["args"] == {"action": "turn_on", "entity_id": "light.den"}
    assert "gpt-6-luna" in llm._RESPONSES_API_MODELS
    # the Responses request carried the FLAT tool schema
    assert prov._client.responses.calls[0]["tools"][0]["name"] == "control_device"

    # second turn: the model is cached, so Chat Completions is NOT attempted again
    prov._client.responses._results.append(_RespResult([_RespMessage("Done, sir.")]))
    out2 = prov.chat([{"role": "user", "content": "thanks"}], tools=[_CC_TOOL])
    assert out2["text"] == "Done, sir."
    assert len(prov._client.chat.completions.calls) == 1   # only the first turn


def test_chat_via_responses_raises_actionable_when_sdk_too_old(llm):
    prov = object.__new__(llm.OpenAIProvider)
    prov.name, prov.model = "openai", "gpt-6-luna"
    prov._client = _FakeClient(with_responses=False)   # no .responses attribute
    with pytest.raises(RuntimeError) as ei:
        prov._chat_via_responses([{"role": "user", "content": "hi"}], [_CC_TOOL],
                                 1024, 0.7, "gpt-6-luna")
    assert "responses api" in str(ei.value).lower()


def test_chat_via_responses_adapts_temperature(llm, monkeypatch):
    monkeypatch.setattr(llm, "_record_usage_shadow", lambda *a, **k: None)
    prov = object.__new__(llm.OpenAIProvider)
    prov.name, prov.model = "openai", "gpt-6-luna"
    temp_err = RuntimeError("Unsupported value: 'temperature' does not support 0.7")
    prov._client = _FakeClient(responses=[temp_err, _RespResult([_RespMessage("ok")])])
    out = prov._chat_via_responses([{"role": "user", "content": "hi"}], [_CC_TOOL],
                                   1024, 0.7, "gpt-6-luna")
    assert out["text"] == "ok"
    calls = prov._client.responses.calls
    assert len(calls) == 2                      # retried once
    assert "temperature" not in calls[1]        # the rejected param was dropped


def test_groq_provider_does_not_route_to_responses(llm):
    # Groq is a separate provider; the Responses routing lives only on OpenAIProvider.
    assert not hasattr(llm.GroqProvider, "_chat_via_responses")


# ── agent: correct classification + honest reply ─────────────────────────────

_PARAM_OR_RESPONSES = [
    "This model is only supported in the Responses API.",
    "400 unsupported parameter: 'tools' is not supported with this model",
    "Unsupported parameter: 'tool_choice'",
]


@pytest.mark.parametrize("msg", _PARAM_OR_RESPONSES)
def test_is_tool_unsupported_excludes_responses_and_param(agent, msg):
    # a request-shape rejection must NOT be read as "no tool-calling capability"
    # (which would silently drop every tool)
    assert agent._is_tool_unsupported_error(RuntimeError(msg)) is False


def test_is_tool_unsupported_still_true_for_genuine_toolless(agent):
    assert agent._is_tool_unsupported_error(
        RuntimeError("tool use is not supported with this model")) is True
    assert agent._is_tool_unsupported_error(
        RuntimeError("`tool calling` is not supported with this model")) is True


def test_is_responses_api_required(agent):
    assert agent._is_responses_api_required(RuntimeError(
        "model 'gpt-6-luna' requires the OpenAI Responses API for tool calling, "
        "but the installed openai package is too old")) is True
    assert agent._is_responses_api_required(RuntimeError("Connection timed out")) is False


def test_responses_api_required_reply_names_cause_and_honorific(agent):
    r = agent._responses_api_required_reply({"honorific": "sir"})
    assert "Responses API" in r
    assert "sir" in r


class _ResponsesOnlyModel:
    """Raises the actionable 'needs the Responses API' error whenever tools are
    passed (the old-SDK case the provider surfaces). Records tools-present flags."""
    name = "openai"
    model = "gpt-6-luna"

    def __init__(self):
        self.tools_seen = []

    def supports_tools(self):
        return True

    def supports_vision(self):
        return False

    def chat(self, messages=None, tools=None, max_tokens=512, temperature=0.7, **kw):
        self.tools_seen.append(bool(tools))
        if tools:
            raise RuntimeError(
                "model 'gpt-6-luna' requires the OpenAI Responses API for tool "
                "calling, but the installed openai package is too old (needs >= 1.66).")
        return {"text": "SHOULD NOT BE SPOKEN", "tool_calls": [], "raw": None}


@pytest.mark.asyncio
async def test_run_agent_honest_reply_when_responses_unavailable(agent, monkeypatch):
    h = FakeHass()
    model = _ResponsesOnlyModel()

    async def _fake(*a, **k):
        return model

    monkeypatch.setattr(agent, "_create_provider_with_fallback", _fake)

    out = await agent.run_agent(
        h, messages=[{"role": "user", "content": "turn on the den light"}],
        persona="PERSONA", provider_name="openai", api_key="k",
        model="gpt-6-luna", hass_api=None, config={},
        turn_context="Current time: now.")

    # honest, specific reply — not the connectivity sentinel, not a silent prose
    # answer that pretends the (dropped) tool-less reply is fine
    assert "Responses API" in out
    assert "connectivity issues" not in out
    assert "SHOULD NOT BE SPOKEN" not in out
    # tools were offered exactly once (and raised); we did NOT silently retry tool-less
    assert model.tools_seen == [True]
