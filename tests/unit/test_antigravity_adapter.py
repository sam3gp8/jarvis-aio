"""Unit tests for the isolated Antigravity delegated-agent adapter."""
from __future__ import annotations

import asyncio
import os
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


def test_adapter_runs_with_only_custom_workspace_tools(load, tmp_path):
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
    assert sdk.config_kwargs["tools"].closed is True
    assert sdk.config_kwargs["api_key"] == "test-api-key"
    assert sdk.config_kwargs["workspaces"] == [str(tmp_path.resolve())]
    assert sdk.config_kwargs["capabilities"].enabled_tools == []
    assert [tool.__name__ for tool in sdk.config_kwargs["tools"]] == [
        "list_workspace", "read_workspace_file", "search_workspace"
    ]
    assert sdk.policy_calls == [
        ("deny_all",),
        ("allow", "list_workspace"),
        ("allow", "read_workspace_file"),
        ("allow", "search_workspace"),
    ]


def test_workspace_tools_read_only_and_return_expected_content(load, tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("answer = 42\nprint(answer)\n")
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    by_name = {tool.__name__: tool for tool in tools}

    assert "main.py" in by_name["list_workspace"]("src")
    assert "answer = 42" in by_name["read_workspace_file"]("src/main.py")
    assert "main.py:1" in by_name["search_workspace"]("answer")
    assert (tmp_path / "src" / "main.py").read_text().startswith("answer")
    assert not (tmp_path / "src" / "new.txt").exists()


def test_workspace_tools_reject_traversal_and_symlink_escape(load, tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.mkdir(exist_ok=True)
    (outside / "secret.txt").write_text("not for agent")
    (tmp_path / "escape").symlink_to(outside, target_is_directory=True)
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    by_name = {tool.__name__: tool for tool in tools}

    with pytest.raises(ValueError, match="outside"):
        by_name["read_workspace_file"]("../" + outside.name + "/secret.txt")
    with pytest.raises(ValueError, match="symlink boundary"):
        by_name["read_workspace_file"]("escape/secret.txt")


def test_workspace_tools_block_common_credential_paths(load, tmp_path):
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    read = next(tool for tool in tools if tool.__name__ == "read_workspace_file")
    (tmp_path / ".env").write_text("API_KEY=do-not-read")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[remote]")
    (tmp_path / "private.pem").write_text("private key")

    for path in (".env", ".git/config", "private.pem"):
        with pytest.raises(ValueError, match="excluded"):
            read(path)


def test_workspace_tools_block_dotenv_variants_and_secret_backups(load, tmp_path):
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    by_name = {tool.__name__: tool for tool in tools}
    read = by_name["read_workspace_file"]
    listing = by_name["list_workspace"]
    (tmp_path / ".env.local").write_text("TOKEN=hidden")
    (tmp_path / "secrets.yaml.jarvis.bak").write_text("token: hidden")
    (tmp_path / "secret.yaml.backup").write_text("token: hidden")
    (tmp_path / "secrets.yaml~").write_text("token: hidden")
    (tmp_path / "safe.txt").write_text("safe")
    for path in (".env.local", "secrets.yaml.jarvis.bak", "secret.yaml.backup", "secrets.yaml~"):
        with pytest.raises(ValueError, match="excluded"):
            read(path)
    visible = listing(".")
    assert ".env.local" not in visible
    assert "secrets.yaml.jarvis.bak" not in visible
    assert "secret.yaml.backup" not in visible
    assert "secrets.yaml~" not in visible
    assert "safe.txt" in visible


def test_workspace_tools_exclude_home_assistant_storage(load, tmp_path):
    storage = tmp_path / ".storage"
    storage.mkdir()
    (storage / "core.config_entries").write_text("private Home Assistant state")
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    by_name = {tool.__name__: tool for tool in tools}

    assert ".storage" not in by_name["list_workspace"](".")
    with pytest.raises(ValueError, match="excluded"):
        by_name["read_workspace_file"](".storage/core.config_entries")


def test_workspace_read_rejects_fifo_without_blocking(load, tmp_path):
    fifo = tmp_path / "named-pipe"
    os.mkfifo(fifo)
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    read = next(tool for tool in tools if tool.__name__ == "read_workspace_file")

    with pytest.raises(ValueError, match="not a regular file"):
        read("named-pipe")


def test_workspace_search_file_limit_is_global(load, tmp_path):
    for directory, count in (("a", 600), ("b", 600)):
        folder = tmp_path / directory
        folder.mkdir()
        for index in range(count):
            (folder / f"file-{index:04}.txt").write_text("ordinary text")
    last = tmp_path / "c"
    last.mkdir()
    (last / "after-limit.txt").write_text("needle")

    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    search = next(tool for tool in tools if tool.__name__ == "search_workspace")

    result = search("needle")
    assert result.count("Search truncated after 1,000 files.") == 1
    assert "after-limit.txt" not in result


def test_workspace_search_does_not_follow_symlink_directories(load, tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-search-outside")
    outside.mkdir(exist_ok=True)
    (outside / "secret.txt").write_text("needle-secret")
    (tmp_path / "escape").symlink_to(outside, target_is_directory=True)
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    search = next(tool for tool in tools if tool.__name__ == "search_workspace")
    assert "needle-secret" not in search("needle-secret")

def test_workspace_tools_enforce_file_size_and_utf8(load, tmp_path):
    adapter = _adapter(load, tmp_path, _FakeSDK())
    tools = adapter._build_sdk_config(adapter._load_sdk()).tools
    read = next(tool for tool in tools if tool.__name__ == "read_workspace_file")
    (tmp_path / "large.txt").write_bytes(b"x" * (256 * 1024 + 1))
    (tmp_path / "binary.txt").write_bytes(b"\xff\xfe")
    with pytest.raises(ValueError, match="256 KiB"):
        read("large.txt")
    with pytest.raises(ValueError, match="UTF-8"):
        read("binary.txt")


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
    assert sdk.config_kwargs["tools"].closed is True


def test_adapter_sanitizes_sdk_errors(load, tmp_path):
    module = load("antigravity_adapter")
    sdk = _FakeSDK(error=RuntimeError("secret-token-must-not-escape"))
    adapter = _adapter(load, tmp_path, sdk)
    with pytest.raises(module.AntigravityAdapterError) as exc:
        asyncio.run(adapter.run_task("Cause a controlled failure."))
    assert "secret-token-must-not-escape" not in str(exc.value)
    assert sdk.agent.closed is True
    assert sdk.config_kwargs["tools"].closed is True
