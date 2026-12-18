"""Validate the adapter against the pinned real Google Antigravity SDK API.

This is an offline contract check: it constructs the real SDK config and Agent
object but does not launch localharness or make a model/API request.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

# Executing this file sets sys.path[0] to scripts/, not the repository root.
# Add the checkout root so the Home Assistant custom_components package is importable.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from google import antigravity

from custom_components.jarvis.antigravity_adapter import (
    AntigravityAdapter,
    AntigravityAdapterConfig,
)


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
