"""#910: self-scheduled follow-ups (and goals) must run with the same merged
HA LLM API — 'assist' plus any Extra HA LLM APIs such as the MCP Client — that a
live conversation turn gets. Before the fix, `_make_followup_runner` called
`run_agent()` with no `hass_api`, so a follow-up like "verify the robot arrived"
had none of the HA/MCP tools and reported the tool "was not available".
"""
import pytest


@pytest.fixture
def cc(load):
    return load("cognitive_core")


@pytest.mark.asyncio
async def test_followup_runner_passes_merged_hass_api(cc, load, monkeypatch, fake_hass):
    agent = load("agent")  # ensure jc.agent is importable by the closure

    captured = {}

    async def fake_run_agent(hass, **kwargs):
        captured.update(kwargs)
        return "done"

    monkeypatch.setattr(agent, "run_agent", fake_run_agent)

    sentinel = object()

    async def fake_api(hass, config):
        return sentinel

    monkeypatch.setattr(cc, "_followup_hass_api", fake_api)
    monkeypatch.setattr(cc, "_provider_api_key", lambda config, provider: "k")

    runner = cc._make_followup_runner(
        fake_hass, {"honorific": "sir", "llm_provider": "groq"})
    out = await runner("verify the robot arrived and take a photo", "")

    assert out == "done"
    # The HA/MCP tools must reach the headless run (#910) …
    assert captured.get("hass_api") is sentinel
    # … and it is still a long-form, non-interactive budget (#725).
    assert captured.get("interactive") is False
