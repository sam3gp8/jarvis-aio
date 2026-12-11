"""Room-aware command resolution (#675) — the first Ambient Presence increment.

A locationless command ("turn on the lights") should resolve to the room the
voice satellite is in; when that room is unknown (a chat turn, or a satellite with
no HA area), JARVIS confirms rather than acting house-wide. The per-turn context
now carries that room signal and guidance. These pin the pure guidance, the
device→area resolution, the kill-switch, and the turn-assembly wiring.
"""
import sys
import types

import pytest

# Reuse the conversation-module loader the dispatch tests already use (the module
# needs a richer HA stub stack than the generic `load` fixture provides).
from test_conversation_dispatch import _load_conversation_module


@pytest.fixture
def conv(monkeypatch):
    return _load_conversation_module(monkeypatch)


def _agent(conv):
    a = object.__new__(conv.JarvisAgent)
    a.hass = types.SimpleNamespace()
    return a


# ── pure guidance ─────────────────────────────────────────────────────────────

def test_room_aware_context_known_room(conv):
    s = conv._room_aware_context("Office")
    assert "Office" in s
    assert "act there" in s.lower()
    assert "house-wide" in s.lower()               # the 'not house-wide by default' guard


def test_room_aware_context_unknown_room(conv):
    s = conv._room_aware_context("")
    assert "unknown" in s.lower()
    assert "ask which room" in s.lower()
    assert "do not act house-wide" in s.lower()


def test_room_aware_context_blank_variants_are_unknown(conv):
    unknown = conv._room_aware_context("")
    assert conv._room_aware_context(None) == unknown
    assert conv._room_aware_context("   ") == unknown


# ── device → area resolution ──────────────────────────────────────────────────

def _install_registries(monkeypatch, *, device=None, area=None, area_for=None):
    """Stub homeassistant.helpers device_registry.async_get + area_registry so
    `from homeassistant.helpers import device_registry, area_registry` resolves."""
    helpers = sys.modules["homeassistant.helpers"]
    drmod = sys.modules["homeassistant.helpers.device_registry"]
    monkeypatch.setattr(drmod, "async_get",
                        lambda hass: types.SimpleNamespace(async_get=lambda did: device),
                        raising=False)
    armod = types.ModuleType("homeassistant.helpers.area_registry")
    armod.async_get = lambda hass: types.SimpleNamespace(
        async_get_area=lambda aid: (area_for or {}).get(aid))
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.area_registry", armod)
    monkeypatch.setattr(helpers, "area_registry", armod, raising=False)


def test_caller_area_name_from_device(conv, monkeypatch):
    agent = _agent(conv)
    _install_registries(
        monkeypatch,
        device=types.SimpleNamespace(area_id="area_office"),
        area_for={"area_office": types.SimpleNamespace(name="Office")})
    ui = types.SimpleNamespace(device_id="dev1", satellite_id=None)
    assert agent._caller_area_name(ui) == "Office"


def test_caller_area_name_no_device_no_satellite(conv, monkeypatch):
    agent = _agent(conv)
    _install_registries(monkeypatch, device=None, area_for={})
    ui = types.SimpleNamespace(device_id=None, satellite_id=None)
    assert agent._caller_area_name(ui) == ""


def test_caller_area_name_device_without_area(conv, monkeypatch):
    agent = _agent(conv)
    _install_registries(monkeypatch, device=types.SimpleNamespace(area_id=None), area_for={})
    ui = types.SimpleNamespace(device_id="dev1", satellite_id=None)
    assert agent._caller_area_name(ui) == ""


def test_caller_area_name_satellite_fallback(conv, monkeypatch):
    # No device area, but a satellite entity resolves to a room (the music path).
    agent = _agent(conv)
    _install_registries(monkeypatch, device=None, area_for={})
    music = types.ModuleType("jarvis_cov_stub.music")
    music._area_of = lambda hass, eid: "area_den"
    music._area_name = lambda hass, aid: "Den" if aid == "area_den" else None
    monkeypatch.setitem(sys.modules, "jarvis_cov_stub.music", music)
    ui = types.SimpleNamespace(device_id=None, satellite_id="assist_satellite.den")
    assert agent._caller_area_name(ui) == "Den"


# ── _caller_area_context: kill-switch + wiring ────────────────────────────────

def test_caller_area_context_known(conv, monkeypatch):
    agent = _agent(conv)
    monkeypatch.setattr(agent, "_caller_area_name", lambda ui: "Kitchen")
    out = agent._caller_area_context(types.SimpleNamespace())
    assert "Kitchen" in out and "act there" in out.lower()


def test_caller_area_context_unknown(conv, monkeypatch):
    agent = _agent(conv)
    monkeypatch.setattr(agent, "_caller_area_name", lambda ui: "")
    out = agent._caller_area_context(types.SimpleNamespace())
    assert "ask which room" in out.lower()


def test_caller_area_context_killswitch_off(conv, monkeypatch):
    agent = _agent(conv)
    jc = sys.modules["jarvis_cov_stub.jarvis_config"]
    monkeypatch.setattr(jc, "get",
                        lambda k, d=None: False if k == "room_aware_commands" else d,
                        raising=False)
    # even though a room resolves, the switch off suppresses the whole block
    monkeypatch.setattr(agent, "_caller_area_name", lambda ui: "Kitchen")
    assert agent._caller_area_context(types.SimpleNamespace()) == ""


# ── diagnostic logging (#675 follow-up): make the resolved room visible ───────

def test_caller_area_context_logs_resolved_room(conv, monkeypatch, caplog):
    import logging
    agent = _agent(conv)
    monkeypatch.setattr(agent, "_caller_area_name", lambda ui: "Living Room")
    ui = types.SimpleNamespace(device_id="dev9", satellite_id="assist_satellite.lr")
    with caplog.at_level(logging.DEBUG):
        agent._caller_area_context(ui)
    msgs = [r.getMessage() for r in caplog.records if "room-aware: addressed from" in r.getMessage()]
    assert msgs, "no room-aware diagnostic log emitted"
    assert "Living Room" in msgs[0] and "dev9" in msgs[0]   # resolved room + the device_id it saw


def test_caller_area_context_logs_unknown_room(conv, monkeypatch, caplog):
    import logging
    agent = _agent(conv)
    monkeypatch.setattr(agent, "_caller_area_name", lambda ui: "")
    ui = types.SimpleNamespace(device_id=None, satellite_id=None)
    with caplog.at_level(logging.DEBUG):
        agent._caller_area_context(ui)
    msgs = [r.getMessage() for r in caplog.records if "room-aware: addressed from" in r.getMessage()]
    assert msgs and "<unknown room>" in msgs[0]             # so an empty resolution is visible, not silent


# ── turn assembly actually consults the room block ────────────────────────────

def test_turn_assembly_wires_caller_area(conv):
    import inspect
    src = inspect.getsource(conv.JarvisAgent._handle_message_impl)
    assert "_caller_area_context(user_input)" in src
    assert "turn_extra.append(_room_ctx)" in src
