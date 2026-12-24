"""Validate the pinned SDK API and launch its native runtime without a model call."""
from __future__ import annotations

import asyncio
import importlib
import importlib.util
import sys
import tempfile
from pathlib import Path

from google import antigravity

policy = importlib.import_module("google.antigravity.hooks.policy")

# Load the standalone adapter module directly. Importing it through
# custom_components.jarvis would execute the integration __init__.py and pull
# in Home Assistant dependencies that this isolated SDK contract job does not
# install or need.
ADAPTER_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "jarvis" / "antigravity_adapter.py"
SPEC = importlib.util.spec_from_file_location("jarvis_antigravity_adapter_contract", ADAPTER_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Unable to load the JARVIS Antigravity adapter module.")
ADAPTER_MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ADAPTER_MODULE
SPEC.loader.exec_module(ADAPTER_MODULE)
AntigravityAdapter = ADAPTER_MODULE.AntigravityAdapter
AntigravityAdapterConfig = ADAPTER_MODULE.AntigravityAdapterConfig


async def main() -> None:
    with tempfile.TemporaryDirectory(prefix="jarvis-antigravity-contract-") as root:
        adapter = AntigravityAdapter(AntigravityAdapterConfig(
            workspaces=(root,),
            api_key="contract-test-key",
            model="gemini-4-hydrogen",
        ))
        config = adapter._build_sdk_config(antigravity)
        inventory = sorted(antigravity.BuiltinTools.all_tools(), key=str)
        assert set(config.capabilities.enabled_tools) == set(inventory)
        assert config.capabilities.agent_behavior == antigravity.AgentBehavior.INTERACTIVE
        assert len(config.policies) == 1
        assert config.policies[0].tool == policy.allow_all().tool
        assert not getattr(config, "tools", None)
        assert config.workspaces == [str(Path(root).resolve())]
        # Entering the real Agent context starts localharness and completes its
        # local startup handshake. No chat turn is sent, so this validates the
        # packaged native runtime without consuming API quota.
        async with antigravity.Agent(config):
            pass

        # Exercise the adapter's real execution path with the real SDK config
        # and a deterministic fake Agent response. This catches regressions
        # where the adapter assumes the removed custom config.tools exists.
        class FakeResponse:
            async def text(self) -> str:
                return "adapter execution path passed"

        class FakeAgent:
            def __init__(self, sdk_config):
                self.config = sdk_config

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def chat(self, prompt: str):
                assert prompt == "contract execution probe"
                return FakeResponse()

        class ExecutionSDK:
            CapabilitiesConfig = antigravity.CapabilitiesConfig
            BuiltinTools = antigravity.BuiltinTools
            AgentBehavior = antigravity.AgentBehavior
            LocalAgentConfig = antigravity.LocalAgentConfig
            Agent = FakeAgent
            policy = policy

        result = await adapter._execute(ExecutionSDK, "contract execution probe")
        assert result == "adapter execution path passed"
    print(f"Antigravity SDK 0.1.24 API, native runtime startup, and adapter execution checks passed (no model request; {len(inventory)} built-in tools enabled).")
    print("Built-in tool inventory:")
    for tool in inventory:
        print(f"  - {tool}")


if __name__ == "__main__":
    asyncio.run(main())
