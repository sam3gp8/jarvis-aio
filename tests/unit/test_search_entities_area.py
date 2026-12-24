"""search_entities must surface each entity's HA AREA (resolved via the entity
OR its device) and rank by the area the query names — so "turn off the kitchen
lights" reliably finds a recessed can light whose area is set on the device and
whose friendly name carries no room word, instead of the model guessing and
saying it is "unsure they belong to that area" (Sam's kitchen report)."""
import json
import sys
import types

import pytest

if "homeassistant.helpers.llm" not in sys.modules:
    _llm = types.ModuleType("homeassistant.helpers.llm")
    _llm.async_get_api = lambda *a, **k: None
    sys.modules["homeassistant.helpers.llm"] = _llm


@pytest.fixture
def agent(load):
    return load("agent")


@pytest.fixture
def ar(load):
    return load("audio_routing")


def _areas(monkeypatch, areas):
    """Stub the HA area registry to list the given SimpleNamespace(id, name)."""
    mod = sys.modules["homeassistant.helpers.area_registry"]
    monkeypatch.setattr(mod, "async_get",
                        lambda hass: types.SimpleNamespace(
                            async_list_areas=lambda: areas,
                            async_get_area=lambda aid: next(
                                (a for a in areas if a.id == aid), None)),
                        raising=False)


async def test_search_returns_area_via_device(agent, ar, fake_hass, monkeypatch):
    kitchen = types.SimpleNamespace(id="kitchen_area", name="Kitchen")
    _areas(monkeypatch, [kitchen])
    # entity_area resolves the recessed light to the kitchen area (device-level).
    monkeypatch.setattr(ar, "entity_area",
                        lambda h, e: "kitchen_area" if e == "light.recessed_cans" else None)
    fake_hass.states.set("light.recessed_cans", "on", friendly_name="Recessed Cans")

    hits = json.loads(await agent._exec_search_entities(
        fake_hass, {"query": "kitchen lights", "domain": "light"}))
    by_id = {h["entity_id"]: h for h in hits}
    assert "light.recessed_cans" in by_id, hits
    assert by_id["light.recessed_cans"]["area"] == "Kitchen"


async def test_area_match_surfaces_generic_name(agent, ar, fake_hass, monkeypatch):
    kitchen = types.SimpleNamespace(id="kitchen_area", name="Kitchen")
    bedroom = types.SimpleNamespace(id="bedroom_area", name="Bedroom")
    _areas(monkeypatch, [kitchen, bedroom])
    area_of = {"light.recessed_cans": "kitchen_area",
               "light.bedroom_lamp": "bedroom_area"}
    monkeypatch.setattr(ar, "entity_area", lambda h, e: area_of.get(e))
    fake_hass.states.set("light.recessed_cans", "on", friendly_name="Recessed Cans")
    fake_hass.states.set("light.bedroom_lamp", "on", friendly_name="Bedroom Lamp")

    ids = [h["entity_id"] for h in json.loads(await agent._exec_search_entities(
        fake_hass, {"query": "kitchen lights", "domain": "light"}))]
    # The kitchen recessed light surfaces on the AREA name alone; the bedroom lamp
    # (another area, no "kitchen"/"lights" name overlap) does not.
    assert "light.recessed_cans" in ids
    assert "light.bedroom_lamp" not in ids


async def test_search_area_none_without_registry(agent, fake_hass):
    # No areas configured (default fake registry) → area is reported as None and
    # the search still works (backward compatible).
    fake_hass.states.set("light.kitchen_main", "on", friendly_name="Kitchen Main")
    hits = json.loads(await agent._exec_search_entities(
        fake_hass, {"query": "kitchen main", "domain": "light"}))
    assert hits and hits[0]["entity_id"] == "light.kitchen_main"
    assert hits[0]["area"] is None
