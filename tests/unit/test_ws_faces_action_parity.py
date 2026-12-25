"""Regression: every action the ws_faces handler dispatches must be allowed by
its own `vol.In` schema enum. "clear_references" was handled in the body but
missing from the enum, so voluptuous rejected the command before the handler
ran and the panel's "clear a resident's training set" button silently failed.
"""
import pathlib
import re


def _ws_src() -> str:
    return (pathlib.Path(__file__).resolve().parents[2]
            / "custom_components" / "jarvis" / "websocket.py").read_text()


def _faces_block(src: str) -> str:
    start = src.index('vol.Required("type"): "jarvis/faces"')
    rest = src[start:]
    # Up to the next websocket command (the faces schema + handler live between).
    end = rest.index("@websocket_api.websocket_command", 1)
    return rest[:end]


def test_ws_faces_handler_actions_are_all_in_schema_enum():
    block = _faces_block(_ws_src())

    enum_match = re.search(r"vol\.In\(\s*\[([^\]]*)\]", block)
    assert enum_match, "ws_faces action vol.In enum not found"
    enum_actions = set(re.findall(r'"([a-z_]+)"', enum_match.group(1)))

    handler_actions = set(re.findall(r'action == "([a-z_]+)"', block))
    for grp in re.findall(r'action in \(([^)]*)\)', block):
        handler_actions |= set(re.findall(r'"([a-z_]+)"', grp))

    missing = handler_actions - enum_actions
    assert not missing, f"ws_faces handler actions missing from schema enum: {missing}"
    assert "clear_references" in enum_actions
