"""Comms wiring in the agent prompt (M16): place_call and send_text are offered
and summarized, a rule tells JARVIS when to reach someone (and never to dial
emergency numbers), and proactive outreach is gated on the proactive_comms
config flag — off by default, so JARVIS only reaches out when asked unless the
owner has turned it on. Also guards that no private contact name leaks into the
public prompt."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"
AGENT_SRC = (ROOT / "agent.py").read_text()
WS_SRC = (ROOT / "websocket.py").read_text()


def test_place_call_and_send_text_tools_registered():
    for name in ("place_call", "send_text"):
        assert f'"name": "{name}"' in AGENT_SRC          # tool def
        assert f'"{name}":' in AGENT_SRC                 # _TOOL_MAP entry
    assert "_exec_place_call" in AGENT_SRC
    assert "_exec_send_text" in AGENT_SRC


def test_reach_someone_rule_present_and_blocks_emergency_numbers():
    assert "REACH SOMEONE" in AGENT_SRC
    assert "place_call" in AGENT_SRC and "send_text" in AGENT_SRC
    # must never dial emergency / short-code numbers itself
    assert "never emergency/short-code numbers" in AGENT_SRC
    assert "911" in AGENT_SRC


def test_proactive_outreach_is_gated_on_config_and_off_by_default():
    # the proactive affordance is injected only when the flag is set…
    assert 'config.get("proactive_comms")' in AGENT_SRC
    assert "## Reaching people on your own" in AGENT_SRC
    assert "Proactive calls & texts are ON" in AGENT_SRC
    # …and the readback defaults the flag to False, so it ships off
    assert '"proactive_comms", False' in WS_SRC
    # the flag must be panel-writable (standing rule: every switch has a UI control)
    assert '"proactive_comms"' in WS_SRC


def test_no_private_contact_name_leaks_into_the_prompt():
    # regression: an earlier draft used a real contact name from the owner's
    # diagnostics as a prompt example. This repo is public — keep it generic.
    for src in (AGENT_SRC, WS_SRC):
        assert "Rapther" not in src
