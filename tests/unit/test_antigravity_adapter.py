"""Unit tests for the isolated Antigravity delegated-agent adapter."""
from __future__ import annotations

import asyncio
import types

import pytest


class _FakeAgent:
    def __init__(self, *, block=False, error=None):
        self.block = block
        self.error = error
        self.closed = False
        self.prompt = ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.closed = True
        return False

    async def chat(self, prompt):
        self.prompt = prompt
        if self.error:
            raise self.error
        if self.block:
            await asyncio.Event().wait()
        return types.SimpleNamespace(text=lambda: asyncio.sleep(0, result="Read-only report"))


class _FakeSDK:
    def __init__(self, *, block=False, error=None):
        self.agent = _FakeAgent(block=block, error=error)
        self.config_kwargs = None
        self.policy_calls = []
        self.BuiltinTools = types.SimpleNamespace(
            all_tools=lambda: ("browser", "terminal", "file")
        )
        self.AgentBehavior = types.SimpleNamespace(INTERACTIVE="interactive")

        def allow_all():
            self.policy_calls.append(("allow_all",))
            return types.SimpleNamespace(tool="allow_all")

        self.policy = types.SimpleNamespace(allow_all=allow_all)
        self.CapabilitiesConfig = lambda **kwargs: types.SimpleNamespace(**kwargs)
        self.LocalAgentConfig = self._local_config
        self.Agent = lambda config: self._agent(config)

    def _local_config(self, **kwargs):
        self.config_kwargs = kwargs
        return types.SimpleNamespace(**kwargs)

    def _agent(self, config):
        self.agent_config = config
        return self.agent


def _adapter(load, tmp_path, sdk, **overrides):
    module = load("antigravity_adapter")
    values = {
        "workspaces": (str(tmp_path),),
        "api_key": "test-api-key",
        "model": "gemini-4-hydrogen",
        "timeout_s": 1.0,
    }
    values.update(overrides)
    return module.AntigravityAdapter(module.AntigravityAdapterConfig(**values), sdk=sdk)


def test_adapter_uses_sdk_builtin_tools_and_explicit_workspace(load, tmp_path):
    sdk = _FakeSDK()
    adapter = _adapter(load, tmp_path, sdk)

    config = adapter._build_sdk_config(adapter._load_sdk())

    assert config.workspaces == [str(tmp_path.resolve())]
    assert config.capabilities.enabled_tools == sdk.BuiltinTools.all_tools()
    assert config.capabilities.agent_behavior == sdk.AgentBehavior.INTERACTIVE
    assert len(config.policies) == 1
    assert config.policies[0].tool == "allow_all"
    assert config.api_key == "test-api-key"
    assert not hasattr(config, "tools")
    assert sdk.policy_calls == [("allow_all",)]


def test_adapter_executes_task_and_closes_agent_session(load, tmp_path):
    sdk = _FakeSDK()
    adapter = _adapter(load, tmp_path, sdk)

    result = asyncio.run(adapter.run_task("Inspect the project and summarize it."))

    assert result == {
        "provider": "antigravity",
        "model": "gemini-4-hydrogen",
        "text": "Read-only report",
    }
    assert sdk.agent.prompt == "Inspect the project and summarize it."
    assert sdk.agent.closed is True
    assert sdk.config_kwargs["capabilities"].enabled_tools == sdk.BuiltinTools.all_tools()
    assert sdk.config_kwargs["workspaces"] == [str(tmp_path.resolve())]


def test_adapter_rejects_missing_or_non_directory_workspace(load, tmp_path):
    module = load("antigravity_adapter")
    with pytest.raises(ValueError, match="existing directory"):
        module.AntigravityAdapterConfig(workspaces=(str(tmp_path / "missing"),))
    file_path = tmp_path / "not-a-directory.txt"
    file_path.write_text("x")
    with pytest.raises(ValueError, match="existing directory"):
        module.AntigravityAdapterConfig(workspaces=(str(file_path),))


def test_adapter_requires_exactly_one_workspace(load, tmp_path):
    module = load("antigravity_adapter")
    with pytest.raises(ValueError, match="Exactly one"):
        module.AntigravityAdapterConfig(workspaces=())
    with pytest.raises(ValueError, match="Exactly one"):
        module.AntigravityAdapterConfig(workspaces=(str(tmp_path), str(tmp_path)))


def test_adapter_rejects_blank_prompt(load, tmp_path):
    adapter = _adapter(load, tmp_path, _FakeSDK())
    with pytest.raises(ValueError, match="non-empty string"):
        asyncio.run(adapter.run_task("  "))


def test_adapter_times_out_and_closes_agent_session(load, tmp_path):
    module = load("antigravity_adapter")
    sdk = _FakeSDK(block=True)
    adapter = _adapter(load, tmp_path, sdk, timeout_s=0.01)

    with pytest.raises(module.AntigravityTimeoutError):
        asyncio.run(adapter.run_task("This task never completes."))

    assert sdk.agent.closed is True


def test_adapter_sanitizes_sdk_errors_and_closes_agent_session(load, tmp_path):
    module = load("antigravity_adapter")
    sdk = _FakeSDK(error=RuntimeError("secret-token-must-not-escape"))
    adapter = _adapter(load, tmp_path, sdk)

    with pytest.raises(module.AntigravityAdapterError) as exc:
        asyncio.run(adapter.run_task("Cause a controlled failure."))

    assert "secret-token-must-not-escape" not in str(exc.value)
    assert sdk.agent.closed is True
