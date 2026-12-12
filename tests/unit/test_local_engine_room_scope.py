"""#675: the deterministic local path (local_engine.try_local) scopes an
unqualified bulk command ("turn on the lights") to the caller's room when the
satellite's device_id is passed and resolves to an area — unless the speaker
said "all / every / the whole house". Security domains (lock/cover) stay
house-wide, and it follows the room_aware_commands gate.

This is the path most "turn on the lights" commands take (local_engine handles
~95% before any model), so it is where the fix actually matters for #675.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def le(load):
    return load("local_engine")


@pytest.fixture(autouse=True)
def _no_confirm(le, monkeypatch):
    monkeypatch.setattr(le, "_needs_confirmation", lambda *a, **k: False)


@pytest.fixture
def known_room(load, monkeypatch):
    music = load("music")
    monkeypatch.setattr(music, "caller_area_name", lambda hass, **k: "Living Room")
    return music


@pytest.fixture
def spies(le, monkeypatch):
    """Intercept area resolution + actuation so we can see what got scoped."""
    area_calls = []

    def _fake_area(hass, area_name, domain):
        area_calls.append((area_name, domain))
        return [("light.lr", "Living Room Light")]
    monkeypatch.setattr(le, "_find_entities_in_area", _fake_area)

    acted = []

    async def _fake_exec(hass, action, eid, attrs):
        acted.append((action, eid))
        return True
    monkeypatch.setattr(le, "_execute_action", _fake_exec)
    return {"area_calls": area_calls, "acted": acted}


async def test_unqualified_lights_scope_to_caller_room(le, known_room, spies):
    h = FakeHass()
    h.states.set("light.lr", "off")
    h.states.set("light.kitchen", "off")           # must NOT be touched
    res = await le.try_local(h, "turn on the lights", "sir", device_id="dev1")
    assert res and res.handled
    assert spies["area_calls"] == [("Living Room", "light")]   # scoped to the room
    assert {eid for _, eid in spies["acted"]} == {"light.lr"}


async def test_all_the_lights_stays_house_wide(le, known_room, spies):
    h = FakeHass()
    h.states.set("light.lr", "off")
    h.states.set("light.kitchen", "off")
    res = await le.try_local(h, "turn on all the lights", "sir", device_id="dev1")
    assert res and res.handled
    assert spies["area_calls"] == []                           # not scoped
    assert {eid for _, eid in spies["acted"]} == {"light.lr", "light.kitchen"}


async def test_no_device_id_is_house_wide(le, known_room, spies):
    # Back-compat: a caller that passes no device_id keeps the prior behaviour.
    h = FakeHass()
    h.states.set("light.lr", "off")
    h.states.set("light.kitchen", "off")
    res = await le.try_local(h, "turn on the lights", "sir")
    assert res and res.handled
    assert spies["area_calls"] == []
    assert {eid for _, eid in spies["acted"]} == {"light.lr", "light.kitchen"}


async def test_locks_never_scoped(le, known_room, spies):
    h = FakeHass()
    h.states.set("lock.front", "unlocked")
    h.states.set("lock.back", "unlocked")
    res = await le.try_local(h, "lock the doors", "sir", device_id="dev1")
    assert res and res.handled
    assert spies["area_calls"] == []                           # security → house-wide
    assert {eid for _, eid in spies["acted"]} == {"lock.front", "lock.back"}


async def test_unknown_room_is_house_wide(le, load, monkeypatch, spies):
    music = load("music")
    monkeypatch.setattr(music, "caller_area_name", lambda hass, **k: None)
    h = FakeHass()
    h.states.set("light.lr", "off")
    h.states.set("light.kitchen", "off")
    res = await le.try_local(h, "turn on the lights", "sir", device_id="devX")
    assert res and res.handled
    assert spies["area_calls"] == []
    assert {eid for _, eid in spies["acted"]} == {"light.lr", "light.kitchen"}


async def test_room_aware_off_disables_scoping(le, known_room, spies, load, monkeypatch):
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get",
                        lambda k, d=None: False if k == "room_aware_commands" else d)
    h = FakeHass()
    h.states.set("light.lr", "off")
    h.states.set("light.kitchen", "off")
    res = await le.try_local(h, "turn on the lights", "sir", device_id="dev1")
    assert res and res.handled
    assert spies["area_calls"] == []
    assert {eid for _, eid in spies["acted"]} == {"light.lr", "light.kitchen"}
