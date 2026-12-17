"""Unit tests for the isolated Antigravity delegated-agent adapter."""
from __future__ import annotations

import asyncio
import enum
import types

import pytest


class _Tool(enum.Enum):
    VIEW_FILE = "view_file"
    LIST_DIR = "list_directory"
    SEARCH_DIR = "search_directory"
    FIND_FILE = "find_file"
    CREATE_FILE = "create_file"
    EDIT_FILE = "edit_file"
    RUN_COMMAND = "run_command"
    SEARCH_WEB = "search_web"


class _FakeAgent:
    def __init__(self, sdk, *, block=False, error=None):
        self.sdk = sdk
        self.block = block
        self.error = error
        self.closed = False
        self.prompt = ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.closed = True

    async def chat(self, prompt):
        self.prompt = prompt
        if self.error:
            raise self.error
        if self.block:
            await asyncio.Event().wait()
        return types.SimpleNamespace(text=lambda: asyncio.sleep(0, result="Read-only report"))


class _FakeSDK:
    BuiltinTools = types.SimpleNamespace(
        VIEW_FILE=_Tool.VIEW_FILE,
        LIST_DIR=_Tool.LIST_DIR,
        SEARCH_DIR=_Tool.SEARCH_DIR,
        FIND_FILE=_Tool.FIND_FILE,
        CREATE_FILE=_Tool.CREATE_FILE,
        EDIT_FILE=_Tool.EDIT_FILE,
        RUN_COMMAND=_Tool.RUN_COMMAND,
        SEARCH_WEB=_Tool.SEARCH_WEB,
    )

    def __init__(self, *, block=False, error=None):
        self.agent = _FakeAgent(self, block=block, error=error)
        self.config_kwargs = None
        self.policy_calls = []

        def deny_all():
            self.policy_calls.append(("deny_all",))
            return ("deny_all",)

        def allow(tool):
            self.policy_calls.append(("allow", tool))
            return ("allow", tool)

        self.policy = types.SimpleNamespace(deny_all=deny_all, allow=allow)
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


def test_adapter_runs_task_with_explicit_read_only_tool_allowlist(load, tmp_path):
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
    assert sdk.config_kwargs["api_key"] == "test-api-key"
    assert sdk.config_kwargs["workspaces"] == [str(tmp_path.resolve())]
    assert sdk.config_kwargs["capabilities"].enabled_tools == [
        _Tool.VIEW_FILE,
        _Tool.LIST_DIR,
        _Tool.SEARCH_DIR,
        _Tool.FIND_FILE,
    ]
    assert sdk.policy_calls == [
        ("deny_all",),
        ("allow", "view_file"),
        ("allow", "list_directory"),
        ("allow", "search_directory"),
        ("allow", "find_file"),
    ]
    assert _Tool.CREATE_FILE not in sdk.config_kwargs["capabilities"].enabled_tools
    assert _Tool.EDIT_FILE not in sdk.config_kwargs["capabilities"].enabled_tools
    assert _Tool.RUN_COMMAND not in sdk.config_kwargs["capabilities"].enabled_tools
    assert _Tool.SEARCH_WEB not in sdk.config_kwargs["capabilities"].enabled_tools


def test_adapter_rejects_missing_or_non_directory_workspace(load, tmp_path):
    module = load("antigravity_adapter")

    with pytest.raises(ValueError, match="existing directory"):
        module.AntigravityAdapterConfig(workspaces=(str(tmp_path / "missing"),))

    file_path = tmp_path / "not-a-directory.txt"
    file_path.write_text("x")
    with pytest.raises(ValueError, match="existing directory"):
        module.AntigravityAdapterConfig(workspaces=(str(file_path),))


def test_adapter_requires_at_least_one_workspace(load):
    module = load("antigravity_adapter")
    with pytest.raises(ValueError, match="explicit Antigravity workspace"):
        module.AntigravityAdapterConfig(workspaces=())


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


def test_adapter_sanitizes_sdk_errors(load, tmp_path):
    module = load("antigravity_adapter")
    sdk = _FakeSDK(error=RuntimeError("secret-token-must-not-escape"))
    adapter = _adapter(load, tmp_path, sdk)

    with pytest.raises(module.AntigravityAdapterError) as exc:
        asyncio.run(adapter.run_task("Cause a controlled failure."))

    assert "secret-token-must-not-escape" not in str(exc.value)
    assert sdk.agent.closed is True


def test_adapter_supports_vertex_configuration(load, tmp_path):
    sdk = _FakeSDK()
    adapter = _adapter(
        load,
        tmp_path,
        sdk,
        api_key="",
        vertex=True,
        project="test-project",
        location="us-central1",
    )

    asyncio.run(adapter.run_task("Run with ADC."))

    assert "api_key" not in sdk.config_kwargs
    assert sdk.config_kwargs["vertex"] is True
    assert sdk.config_kwargs["project"] == "test-project"
    assert sdk.config_kwargs["location"] == "us-central1"
