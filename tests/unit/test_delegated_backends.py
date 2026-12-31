"""Unit tests for the multi-provider delegated agent backends.

Exercises the shared runtime plus the Claude Agent SDK and OpenAI Agents SDK
adapters against fake SDKs (no external SDK or network needed), mirroring the
Antigravity adapter tests.
"""
from __future__ import annotations

import asyncio
import types

import pytest


# ── Shared runtime ────────────────────────────────────────────────────────────

def test_resolve_single_workspace_validates(load, tmp_path):
    rt = load("delegated_runtime")
    assert rt.resolve_single_workspace(str(tmp_path)) == str(tmp_path.resolve())
    with pytest.raises(ValueError, match="existing directory"):
        rt.resolve_single_workspace(str(tmp_path / "missing"))
    f = tmp_path / "file.txt"
    f.write_text("x")
    with pytest.raises(ValueError, match="existing directory"):
        rt.resolve_single_workspace(str(f))
    with pytest.raises(ValueError, match="required"):
        rt.resolve_single_workspace("  ")


def test_run_on_private_loop_runs_and_times_out(load):
    rt = load("delegated_runtime")

    async def ok():
        return "done"

    assert asyncio.run(rt.run_on_private_loop(ok, timeout_s=2.0)) == "done"

    async def never():
        await asyncio.Event().wait()

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(rt.run_on_private_loop(never, timeout_s=0.01))


# ── Claude Agent SDK adapter ───────────────────────────────────────────────────

class _TextBlock:
    def __init__(self, text):
        self.text = text


class _AssistantMessage:
    def __init__(self, content):
        self.content = content


class _ResultMessage:
    def __init__(self, result=None, is_error=False, subtype="success"):
        self.result = result
        self.is_error = is_error
        self.subtype = subtype


class _FakeClaudeSDK:
    def __init__(self, *, block=False, error=None, result="Claude report",
                 emit_result=True, assistant_text=None):
        self._block = block
        self._error = error
        self._result = result
        self._emit_result = emit_result
        self._assistant_text = assistant_text
        self.options_kwargs = None
        self.prompt = None
        self.AssistantMessage = _AssistantMessage
        self.TextBlock = _TextBlock
        self.ResultMessage = _ResultMessage

    def ClaudeAgentOptions(self, **kwargs):
        self.options_kwargs = kwargs
        return types.SimpleNamespace(**kwargs)

    def query(self, *, prompt, options):
        self.prompt = prompt
        self.options = options
        sdk = self

        async def gen():
            if sdk._error:
                raise sdk._error
            if sdk._block:
                await asyncio.Event().wait()
            if sdk._assistant_text is not None:
                yield _AssistantMessage([_TextBlock(sdk._assistant_text)])
            if sdk._emit_result:
                yield _ResultMessage(result=sdk._result)

        return gen()


def _claude(load, tmp_path, sdk, **overrides):
    module = load("claude_agent_adapter")
    values = {"workspaces": (str(tmp_path),), "api_key": "secret-key", "model": "sonnet", "timeout_s": 2.0}
    values.update(overrides)
    return module.ClaudeAgentAdapter(module.ClaudeAgentAdapterConfig(**values), sdk=sdk)


def test_claude_options_are_full_capability(load, tmp_path):
    sdk = _FakeClaudeSDK()
    adapter = _claude(load, tmp_path, sdk)
    adapter._build_options(sdk)
    assert sdk.options_kwargs["permission_mode"] == "bypassPermissions"
    assert sdk.options_kwargs["cwd"] == str(tmp_path.resolve())
    assert sdk.options_kwargs["model"] == "sonnet"
    assert sdk.options_kwargs["env"]["ANTHROPIC_API_KEY"] == "secret-key"


def test_claude_runs_task_and_returns_result_text(load, tmp_path):
    sdk = _FakeClaudeSDK(result="Delegated result")
    adapter = _claude(load, tmp_path, sdk)
    result = asyncio.run(adapter.run_task("Summarize the project."))
    assert result == {"provider": "claude", "model": "sonnet", "text": "Delegated result"}
    assert sdk.prompt == "Summarize the project."


def test_claude_falls_back_to_assistant_text(load, tmp_path):
    sdk = _FakeClaudeSDK(emit_result=False, assistant_text="assistant-only text")
    adapter = _claude(load, tmp_path, sdk)
    result = asyncio.run(adapter.run_task("Do it."))
    assert result["text"] == "assistant-only text"


def test_claude_error_result_raises(load, tmp_path):
    module = load("claude_agent_adapter")
    sdk = _FakeClaudeSDK(result="err", emit_result=True)
    sdk.ResultMessage = _ResultMessage  # ensure class
    adapter = _claude(load, tmp_path, sdk)
    # Make the result message an error.
    sdk._result = "ignored"

    def query(*, prompt, options):
        async def gen():
            yield _ResultMessage(result=None, is_error=True)
        return gen()

    sdk.query = query
    with pytest.raises(module.ClaudeAgentAdapterError):
        asyncio.run(adapter.run_task("x"))


def test_claude_empty_response_raises(load, tmp_path):
    module = load("claude_agent_adapter")
    sdk = _FakeClaudeSDK(emit_result=False, assistant_text=None)
    adapter = _claude(load, tmp_path, sdk)
    with pytest.raises(module.ClaudeAgentAdapterError, match="no text"):
        asyncio.run(adapter.run_task("x"))


def test_claude_times_out(load, tmp_path):
    rt = load("delegated_runtime")
    sdk = _FakeClaudeSDK(block=True)
    adapter = _claude(load, tmp_path, sdk, timeout_s=0.01)
    with pytest.raises(rt.DelegatedTimeoutError):
        asyncio.run(adapter.run_task("never ends"))


def test_claude_sanitizes_errors(load, tmp_path):
    rt = load("delegated_runtime")
    sdk = _FakeClaudeSDK(error=RuntimeError("secret-token-must-not-escape"))
    adapter = _claude(load, tmp_path, sdk)
    with pytest.raises(rt.DelegatedBackendError) as exc:
        asyncio.run(adapter.run_task("boom"))
    assert "secret-token-must-not-escape" not in str(exc.value)


def test_claude_rejects_bad_workspace_and_blank_prompt(load, tmp_path):
    module = load("claude_agent_adapter")
    with pytest.raises(ValueError, match="existing directory"):
        module.ClaudeAgentAdapterConfig(workspaces=(str(tmp_path / "nope"),))
    with pytest.raises(ValueError, match="Exactly one"):
        module.ClaudeAgentAdapterConfig(workspaces=())
    adapter = _claude(load, tmp_path, _FakeClaudeSDK())
    with pytest.raises(ValueError, match="non-empty string"):
        asyncio.run(adapter.run_task("   "))


# ── OpenAI Agents SDK adapter ───────────────────────────────────────────────────

class _FakeRunner:
    def __init__(self, *, result="OpenAI report", block=False, error=None):
        self._result = result
        self._block = block
        self._error = error
        self.calls = []

    async def run(self, agent, inp, **kwargs):
        self.calls.append((agent, inp, kwargs))
        if self._error:
            raise self._error
        if self._block:
            await asyncio.Event().wait()
        return types.SimpleNamespace(final_output=self._result)


class _FakeOpenAISDK:
    def __init__(self, *, result="OpenAI report", block=False, error=None):
        self.key = None
        self.agent_kwargs = None
        self.tools_built = 0
        self.Runner = _FakeRunner(result=result, block=block, error=error)

    def set_default_openai_key(self, k):
        self.key = k

    def function_tool(self, fn):
        self.tools_built += 1
        self._last_tool = fn
        return fn

    def Agent(self, **kwargs):
        self.agent_kwargs = kwargs
        return types.SimpleNamespace(**kwargs)


def _openai(load, tmp_path, sdk, **overrides):
    module = load("openai_agent_adapter")
    values = {"workspaces": (str(tmp_path),), "api_key": "secret-key", "model": "gpt-5.1", "timeout_s": 2.0}
    values.update(overrides)
    return module.OpenAIAgentAdapter(module.OpenAIAgentAdapterConfig(**values), sdk=sdk)


def test_openai_runs_task_sets_key_and_builds_tool(load, tmp_path):
    sdk = _FakeOpenAISDK(result="Delegated OpenAI result")
    adapter = _openai(load, tmp_path, sdk)
    result = asyncio.run(adapter.run_task("Summarize."))
    assert result == {"provider": "openai", "model": "gpt-5.1", "text": "Delegated OpenAI result"}
    assert sdk.key == "secret-key"
    assert sdk.agent_kwargs["model"] == "gpt-5.1"
    assert sdk.tools_built == 1
    assert len(sdk.agent_kwargs["tools"]) == 1


def test_openai_shell_tool_runs_in_workspace(load, tmp_path):
    sdk = _FakeOpenAISDK()
    adapter = _openai(load, tmp_path, sdk)
    tool = adapter._make_shell_tool(sdk)  # fake function_tool returns the fn
    out = tool("pwd")
    assert str(tmp_path.resolve()) in out
    assert "exit=0" in out


def test_openai_coerces_non_string_output(load, tmp_path):
    sdk = _FakeOpenAISDK(result={"answer": 1})
    adapter = _openai(load, tmp_path, sdk)
    result = asyncio.run(adapter.run_task("x"))
    assert "answer" in result["text"]


def test_openai_empty_output_raises(load, tmp_path):
    rt = load("delegated_runtime")
    sdk = _FakeOpenAISDK(result="   ")
    adapter = _openai(load, tmp_path, sdk)
    with pytest.raises(rt.DelegatedBackendError, match="no text"):
        asyncio.run(adapter.run_task("x"))


def test_openai_times_out_and_sanitizes(load, tmp_path):
    rt = load("delegated_runtime")
    adapter = _openai(load, tmp_path, _FakeOpenAISDK(block=True), timeout_s=0.01)
    with pytest.raises(rt.DelegatedTimeoutError):
        asyncio.run(adapter.run_task("never"))
    adapter2 = _openai(load, tmp_path, _FakeOpenAISDK(error=RuntimeError("secret-xyz")))
    with pytest.raises(rt.DelegatedBackendError) as exc:
        asyncio.run(adapter2.run_task("boom"))
    assert "secret-xyz" not in str(exc.value)


# ── agent dispatch (_run_sdk_delegated_backend) ─────────────────────────────────

def _install_fake_secrets(monkeypatch, value):
    import sys
    fake = types.ModuleType("jc.ha_secrets")

    async def _get(hass, name, default=None):
        return value

    fake.async_get_secret = _get
    monkeypatch.setitem(sys.modules, "jc.ha_secrets", fake)
    monkeypatch.setattr(sys.modules["jc"], "ha_secrets", fake, raising=False)


def test_dispatch_success_returns_result(load, monkeypatch, tmp_path):
    import json
    agent = load("agent")
    _install_fake_secrets(monkeypatch, "an-api-key")

    class _FakeAdapter:
        async def run_task(self, objective):
            return {"provider": "claude", "model": "sonnet", "text": "ok: " + objective}

    monkeypatch.setitem(agent._SDK_DELEGATED_SPECS["claude"], "make_adapter",
                        lambda w, k, m: _FakeAdapter())
    config = {"claude_backend_enabled": True, "claude_backend_workspace": str(tmp_path),
              "claude_backend_model": "sonnet"}
    raw = asyncio.run(agent._run_sdk_delegated_backend(None, "claude", "do it", "", config))
    r = json.loads(raw)
    assert r["text"] == "ok: do it" and r["backend"] == "claude" and r["objective"] == "do it"


def test_dispatch_disabled_no_workspace_no_key(load, monkeypatch, tmp_path):
    import json
    agent = load("agent")
    # Disabled
    raw = asyncio.run(agent._run_sdk_delegated_backend(None, "openai", "x", "", {}))
    assert "disabled or not configured" in json.loads(raw)["error"]
    # Enabled, no workspace
    raw = asyncio.run(agent._run_sdk_delegated_backend(None, "openai", "x", "", {"openai_backend_enabled": True}))
    assert "No OpenAI workspace" in json.loads(raw)["error"]
    # Enabled + workspace, but no key
    _install_fake_secrets(monkeypatch, "")
    cfg = {"openai_backend_enabled": True, "openai_backend_workspace": str(tmp_path)}
    raw = asyncio.run(agent._run_sdk_delegated_backend(None, "openai", "x", "", cfg))
    assert "OpenAI API key is not configured" in json.loads(raw)["error"]


def test_dispatch_rejects_profile(load, tmp_path):
    import json
    agent = load("agent")
    cfg = {"claude_backend_enabled": True, "claude_backend_workspace": str(tmp_path)}
    raw = asyncio.run(agent._run_sdk_delegated_backend(None, "claude", "x", "FRIDAY", cfg))
    assert "does not support JARVIS sub-agent profiles" in json.loads(raw)["error"]
