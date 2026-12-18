"""Validate the adapter against the pinned real Google Antigravity SDK API.

This is an offline contract check: it constructs the real SDK config and Agent
object but does not launch localharness or make a model/API request.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

from google import antigravity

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


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="jarvis-antigravity-contract-") as root:
        adapter = AntigravityAdapter(AntigravityAdapterConfig(
            workspaces=(root,),
            api_key="contract-test-key",
            model="gemini-4-hydrogen",
        ))
        config = adapter._build_sdk_config(antigravity)
        assert config.capabilities.enabled_tools == []
        assert [tool.__name__ for tool in config.tools] == [
            "list_workspace", "read_workspace_file", "search_workspace"
        ]
        assert {policy.tool for policy in config.policies} == {
            "*", "list_workspace", "read_workspace_file", "search_workspace"
        }
        assert config.workspaces == [str(Path(root).resolve())]
        # Constructing the real Agent validates the SDK's public constructor
        # contract without starting its native subprocess or requiring API use.
        agent = antigravity.Agent(config)
        assert agent is not None
    print("Antigravity SDK 0.1.24 contract check passed (offline; no native launch).")


if __name__ == "__main__":
    main()
