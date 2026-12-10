"""Deepen ambient presence #1 — "speak to where you are" (9.225.0).

A person-directed proactive line (the arrival greeting is the first caller) can be
routed to the speakers in the room the whereabouts model places that person in,
instead of house-wide. Two reusable helpers back it:

* ``speakers_in_room`` bridges a whereabouts room (a lowercased HA area name) to
  the routable speakers in that area;
* ``speakers_for_person`` resolves an identified person → their current room →
  those speakers, gated by the ``person_whereabouts`` master switch, and returns
  ``[]`` whenever it can't place them so the caller falls back to broadcast.
"""
import sys
import types

import pytest


class _Area:
    def __init__(self, id, name):
        self.id = id
        self.name = name


class _AreaReg:
    def __init__(self, areas):
        self._areas = areas

    def async_list_areas(self):
        return list(self._areas)

    def async_get_area(self, area_id):
        return next((a for a in self._areas if a.id == area_id), None)


@pytest.fixture
def ar(load):
    return load("audio_routing")


@pytest.fixture
def pres(load):
    return load("presence")


def _stub_areas(monkeypatch, areas):
    helpers = sys.modules.setdefault(
        "homeassistant.helpers", types.ModuleType("homeassistant.helpers"))
    reg = types.ModuleType("homeassistant.helpers.area_registry")
    reg.async_get = lambda hass: _AreaReg(areas)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.area_registry", reg)
    monkeypatch.setattr(helpers, "area_registry", reg, raising=False)


# ── speakers_in_room: whereabouts room (lc area name) → speakers ─────────────

def test_speakers_in_room_resolves_area_case_insensitively(ar, monkeypatch):
    _stub_areas(monkeypatch, [_Area("off_id", "Office"), _Area("lr", "Living Room")])
    # speakers_in_area is exercised elsewhere; here stub it to a per-area sentinel
    # so this test is just the name→area_id resolution.
    monkeypatch.setattr(ar, "speakers_in_area",
                        lambda hass, aid: {"off_id": ["media_player.office"]}.get(aid, []))
    # per_person_locations yields lowercased area names — must still match.
    assert ar.speakers_in_room(None, "office") == ["media_player.office"]
    assert ar.speakers_in_room(None, "LIVING ROOM") == []   # area exists, no speakers
    assert ar.speakers_in_room(None, "garage") == []         # no such area
    assert ar.speakers_in_room(None, "") == []
    assert ar.speakers_in_room(None, None) == []


# ── speakers_for_person: person → their room → speakers, gated ───────────────

def test_speakers_for_person_routes_to_their_room(ar, pres, monkeypatch):
    monkeypatch.setattr(pres, "_whereabouts_enabled", lambda: True)
    monkeypatch.setattr(pres, "per_person_locations", lambda hass: {
        "people": [{"name": "Sam", "room": "office"}, {"name": "Dana", "room": None}],
        "unidentified_rooms": []})
    monkeypatch.setattr(ar, "speakers_in_room",
                        lambda hass, room: {"office": ["media_player.office"]}.get(room, []))
    assert ar.speakers_for_person(None, "sam") == ["media_player.office"]   # ci name
    assert ar.speakers_for_person(None, "Dana") == []      # home but room unknown
    assert ar.speakers_for_person(None, "nobody") == []    # not in the model
    assert ar.speakers_for_person(None, "") == []


def test_speakers_for_person_gated_by_whereabouts(ar, pres, monkeypatch):
    # Master kill-switch off → return [] so the caller keeps its broadcast target,
    # even though the person is placed in a room with speakers.
    monkeypatch.setattr(pres, "_whereabouts_enabled", lambda: False)
    monkeypatch.setattr(pres, "per_person_locations", lambda hass: {
        "people": [{"name": "Sam", "room": "office"}], "unidentified_rooms": []})
    monkeypatch.setattr(ar, "speakers_in_room", lambda hass, room: ["media_player.office"])
    assert ar.speakers_for_person(None, "sam") == []
