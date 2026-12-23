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
        assert set(config.capabilities.enabled_tools) == set(
            antigravity.BuiltinTools.all_tools()
        )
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
    print("Antigravity SDK 0.1.24 API and native runtime startup check passed (no model request).")


if __name__ == "__main__":
    asyncio.run(main())
