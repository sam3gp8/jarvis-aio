"""Guard: HA LLM tools carry voluptuous schemas, which are NOT JSON serializable.

_ha_tools_to_openai_format must convert each tool's parameters to a JSON Schema
dict, or the whole LLM request dies with "Object of type Schema is not JSON
serializable" and JARVIS falls back to the connectivity line (regression seen
once the conversation handler was un-orphaned in 7.53.4).
"""
import json
import importlib.util
from pathlib import Path

import pytest

vol = pytest.importorskip("voluptuous")
pytest.importorskip("voluptuous_openapi")

AGENT = Path(__file__).resolve().parents[2] / "custom_components" / "jarvis" / "agent.py"


def _load_fn():
    # Load just the function's source region to avoid importing the whole agent
    # (which needs HA). Exec the module-level defs it depends on: the _DROP
    # sentinel, _json_safe_schema, and _ha_tools_to_openai_format itself.
    import types, ast, logging
    src = AGENT.read_text()
    tree = ast.parse(src)
    mod = types.ModuleType("agent_stub")
    mod.__dict__["_LOGGER"] = logging.getLogger("stub")
    mod.__dict__["Sequence"] = list
    wanted = {"_json_safe_schema", "_ha_tools_to_openai_format"}
    for n in tree.body:
        seg = None
        if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_DROP" for t in n.targets):
            seg = ast.get_source_segment(src, n)
        elif isinstance(n, ast.FunctionDef) and n.name in wanted:
            seg = ast.get_source_segment(src, n)
        if seg is not None:
            exec(compile(seg, "<agent_fn>", "exec"), mod.__dict__)
    return mod.__dict__["_ha_tools_to_openai_format"]


class _FakeTool:
    def __init__(self, name, params):
        self.name = name
        self.description = "does a thing"
        self.parameters = params


def test_voluptuous_schema_is_converted_and_serializable():
    fn = _load_fn()
    schema = vol.Schema({vol.Required("name"): str, vol.Optional("count"): int})
    out = fn([_FakeTool("do_thing", schema)])
    # Must be JSON serializable — this is the exact failure being fixed
    json.dumps(out)
    params = out[0]["function"]["parameters"]
    assert isinstance(params, dict)
    assert params.get("type") == "object"
    assert "name" in params.get("properties", {})


def test_bad_schema_falls_back_without_raising():
    fn = _load_fn()

    class Weird:  # not a real schema; convert should fail -> fallback
        pass

    out = fn([_FakeTool("weird", Weird())])
    json.dumps(out)  # still serializable
    assert out[0]["function"]["parameters"] == {"type": "object", "properties": {}}


# ── #910: HA 2026.12 uses probatio; one odd schema must not empty all tools ──

def _fake_probatio(monkeypatch, to_openapi):
    import sys, types
    mod = types.ModuleType("probatio")
    mod.to_openapi = to_openapi
    monkeypatch.setitem(sys.modules, "probatio", mod)


def test_probatio_schema_is_converted_not_emptied(monkeypatch):
    # HA 2026.12 tool params are probatio schemas; voluptuous_openapi raises on
    # them ("unhashable type: 'Schema'") and JARVIS used to fall back to {} so
    # the model called tools with no args. Prefer probatio.to_openapi.
    _fake_probatio(monkeypatch, lambda schema, custom_serializer=None: {
        "type": "object",
        "properties": {"locationName": {"type": "string"}},
        "required": ["locationName"],
    })
    fn = _load_fn()
    out = fn([_FakeTool("robot_navigate", object())])
    params = out[0]["function"]["parameters"]
    json.dumps(out)
    assert params.get("required") == ["locationName"]
    assert "locationName" in params.get("properties", {})


def test_voluptuous_used_when_probatio_raises(monkeypatch):
    # Older HA (voluptuous) still works: probatio raises, we fall back.
    def boom(schema, custom_serializer=None):
        raise TypeError("unhashable type: 'Schema'")
    _fake_probatio(monkeypatch, boom)
    fn = _load_fn()
    schema = vol.Schema({vol.Required("name"): str})
    out = fn([_FakeTool("do_thing", schema)])
    params = out[0]["function"]["parameters"]
    json.dumps(out)
    assert "name" in params.get("properties", {})


def test_top_level_combinator_is_sanitized(monkeypatch):
    # HA's HassStartTimer (voice-satellite only) converts to a top-level anyOf;
    # OpenAI 400s the whole request and every tool is dropped. Force a plain
    # object at the top instead.
    _fake_probatio(monkeypatch, lambda schema, custom_serializer=None: {
        "anyOf": [
            {"type": "object", "properties": {"minutes": {"type": "integer"}}},
            {"type": "object", "properties": {"name": {"type": "string"}}},
        ],
    })
    fn = _load_fn()
    out = fn([_FakeTool("HassStartTimer", object())])
    params = out[0]["function"]["parameters"]
    json.dumps(out)
    assert params["type"] == "object"
    for k in ("anyOf", "oneOf", "allOf", "enum", "const", "not"):
        assert k not in params
    assert "properties" in params
