"""Per-person room fusion (ambient presence) — who is in which room.

Fuses HA person.state + face recognition (who → camera → room) + mmWave room
occupancy into a best-known room per identified person. Conservative: a face
sighting pins the room; a room is otherwise attributed only in the unambiguous
sole-occupant case; an occupied room with no safe attribution stays unidentified;
identity is never fabricated.
"""
import sys
import types

import pytest

from fakes import FakeHass


@pytest.fixture
def p(load):
    return load("presence")


def _stub(monkeypatch, p, *, seen=None, area_for=None, room_for=None,
          residents=None, ages=None, coverage=None):
    """Stub the external signals per_person_locations fuses: face sightings
    (who_is_where), freshness (last_seen_at), camera→area (entity_area),
    area→room (_area_room_name), resident/guest roster (is_resident), and the
    floor-plan camera coverage (covered_rooms_for_camera: cam → [rooms])."""
    rec = types.ModuleType("jc.recognition")
    rec.who_is_where = lambda hass: dict(seen or {})
    rec.last_seen_at = lambda hass, cam: (
        {"age_seconds": (ages or {}).get(cam)} if cam in (ages or {}) else None)
    monkeypatch.setitem(sys.modules, "jc.recognition", rec)

    ar = types.ModuleType("jc.audio_routing")
    ar.entity_area = lambda hass, cam: (area_for or {}).get(cam)
    monkeypatch.setitem(sys.modules, "jc.audio_routing", ar)

    fr = types.ModuleType("jc.face_roster")
    fr.is_resident = lambda n: n in (residents or set())
    monkeypatch.setitem(sys.modules, "jc.face_roster", fr)

    cc = types.ModuleType("jc.camera_coverage")
    cc.covered_rooms_for_camera = lambda hass, cam: list((coverage or {}).get(cam, []))
    monkeypatch.setitem(sys.modules, "jc.camera_coverage", cc)

    monkeypatch.setattr(p, "_area_room_name", lambda hass, aid: (room_for or {}).get(aid))


def test_face_sighting_pins_room(p, monkeypatch):
    _stub(monkeypatch, p,
          seen={"camera.office": "Sam"}, area_for={"camera.office": "a_office"},
          room_for={"a_office": "Office"}, residents={"Sam"}, ages={"camera.office": 120})
    summary = {"people": [{"name": "Sam", "state": "home"}], "rooms": {}, "room_details": {}}
    loc = p.per_person_locations(None, summary=summary)
    sam = loc["people"][0]
    assert sam["room"] == "Office" and sam["basis"] == "face" and sam["age_s"] == 120
    assert loc["unidentified_rooms"] == []
    assert "Sam in the Office (2m ago)" in p.whereabouts_clause(None, summary=summary)


def test_face_single_room_camera_is_unambiguous(p, monkeypatch):
    # A camera the floor plan says frames one room pins that room, not ambiguous.
    _stub(monkeypatch, p,
          seen={"camera.kitchen": "Sam"}, area_for={"camera.kitchen": "a_kitchen"},
          room_for={"a_kitchen": "kitchen"}, residents={"Sam"},
          ages={"camera.kitchen": 10}, coverage={"camera.kitchen": ["kitchen"]})
    summary = {"people": [{"name": "Sam", "state": "home"}], "rooms": {}, "room_details": {}}
    sam = p.per_person_locations(None, summary=summary)["people"][0]
    assert sam["room"] == "kitchen" and sam["basis"] == "face"
    assert sam["ambiguous"] is False


def test_face_multiroom_camera_unresolved_is_ambiguous(p, monkeypatch):
    """Sam's dining-room camera's FOV covers the dining AND living rooms (floor
    plan). With neither room's occupancy sensor on, the sighting can't be pinned to
    one: it stays on the camera's home room but is flagged ambiguous so the lights
    sweep won't hold the dining room on a person who may be next door."""
    _stub(monkeypatch, p,
          seen={"camera.dining_room": "Sam"}, area_for={"camera.dining_room": "a_dining"},
          room_for={"a_dining": "dining room"}, residents={"Sam"},
          ages={"camera.dining_room": 10},
          coverage={"camera.dining_room": ["dining room", "living room"]})
    summary = {"people": [{"name": "Sam", "state": "home"}], "rooms": {}, "room_details": {}}
    sam = p.per_person_locations(None, summary=summary)["people"][0]
    assert sam["room"] == "dining room" and sam["basis"] == "face"
    assert sam["ambiguous"] is True


def test_face_multiroom_camera_resolved_by_occupied_sensor(p, monkeypatch):
    """When one of the ambiguous camera's covered rooms has its occupancy/zone
    sensor ON, that resolves the sighting to that room (zones/sensors as the
    supporting detail) — and it is no longer ambiguous."""
    _stub(monkeypatch, p,
          seen={"camera.dining_room": "Sam"}, area_for={"camera.dining_room": "a_dining"},
          room_for={"a_dining": "dining room"}, residents={"Sam"},
          ages={"camera.dining_room": 10},
          coverage={"camera.dining_room": ["dining room", "living room"]})
    summary = {"people": [{"name": "Sam", "state": "home"}],
               "rooms": {"living room": []}, "room_details": {}}
    sam = p.per_person_locations(None, summary=summary)["people"][0]
    assert sam["room"] == "living room" and sam["basis"] == "face"
    assert sam["ambiguous"] is False


def test_sole_occupant_inference(p, monkeypatch):
    _stub(monkeypatch, p, seen={})   # no faces
    summary = {"people": [{"name": "Alex", "state": "home"}],
               "rooms": {"Kitchen": []}, "room_details": {}}
    loc = p.per_person_locations(None, summary=summary)
    alex = loc["people"][0]
    assert alex["room"] == "Kitchen" and alex["basis"] == "inferred"
    assert loc["unidentified_rooms"] == []
    assert "Alex in the Kitchen (inferred)" in p.whereabouts_clause(None, summary=summary)


def test_two_home_one_room_is_not_inferred(p, monkeypatch):
    _stub(monkeypatch, p, seen={})
    summary = {"people": [{"name": "Sam", "state": "home"}, {"name": "Alex", "state": "home"}],
               "rooms": {"Kitchen": []}, "room_details": {}}
    loc = p.per_person_locations(None, summary=summary)
    assert all(e["room"] is None for e in loc["people"])        # ambiguous → no guess
    assert loc["unidentified_rooms"] == ["Kitchen"]
    assert "Kitchen occupied (unidentified)" in p.whereabouts_clause(None, summary=summary)


def test_guest_seen_blocks_inference(p, monkeypatch):
    # A non-resident face is around → don't attribute the free room to the resident.
    _stub(monkeypatch, p,
          seen={"camera.porch": "Stranger"}, area_for={"camera.porch": "a_porch"},
          room_for={"a_porch": "Porch"}, residents=set())   # Stranger is NOT a resident
    summary = {"people": [{"name": "Sam", "state": "home"}],
               "rooms": {"Kitchen": []}, "room_details": {}}
    loc = p.per_person_locations(None, summary=summary)
    assert loc["people"][0]["room"] is None
    assert "Kitchen" in loc["unidentified_rooms"]


def test_multi_occupant_room_not_attributed_to_one(p, monkeypatch):
    _stub(monkeypatch, p, seen={})
    summary = {"people": [{"name": "Sam", "state": "home"}],
               "rooms": {"Living Room": []}, "room_details": {"Living Room": {"occupants": 2}}}
    loc = p.per_person_locations(None, summary=summary)
    assert loc["people"][0]["room"] is None
    assert loc["unidentified_rooms"] == ["Living Room"]


def test_face_claims_room_other_person_inferred(p, monkeypatch):
    # Sam's face claims the Office; Alex is the only one left for the only free room.
    _stub(monkeypatch, p,
          seen={"camera.office": "Sam"}, area_for={"camera.office": "a_office"},
          room_for={"a_office": "Office"}, residents={"Sam", "Alex"})
    summary = {"people": [{"name": "Sam", "state": "home"}, {"name": "Alex", "state": "home"}],
               "rooms": {"Office": [], "Kitchen": []}, "room_details": {}}
    loc = p.per_person_locations(None, summary=summary)
    by = {e["name"]: e for e in loc["people"]}
    assert by["Sam"]["room"] == "Office" and by["Sam"]["basis"] == "face"
    assert by["Alex"]["room"] == "Kitchen" and by["Alex"]["basis"] == "inferred"
    assert loc["unidentified_rooms"] == []


def test_away_person_gets_no_room(p, monkeypatch):
    _stub(monkeypatch, p, seen={})
    summary = {"people": [{"name": "Sam", "state": "not_home"}],
               "rooms": {"Kitchen": []}, "room_details": {}}
    loc = p.per_person_locations(None, summary=summary)
    assert loc["people"][0]["room"] is None                     # away → never in a room
    assert loc["unidentified_rooms"] == ["Kitchen"]


def test_whereabouts_clause_empty_when_nothing_to_add(p, monkeypatch):
    _stub(monkeypatch, p, seen={})
    summary = {"people": [{"name": "Sam", "state": "not_home"}], "rooms": {}, "room_details": {}}
    assert p.whereabouts_clause(None, summary=summary) == ""


# ── gate + presence-context wiring ────────────────────────────────────────────

def test_whereabouts_enabled_default_on(p, monkeypatch, load):
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: d)          # unset → default
    assert p._whereabouts_enabled() is True


def test_whereabouts_killswitch_off(p, monkeypatch, load):
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: False if k == "person_whereabouts" else d)
    assert p._whereabouts_enabled() is False


def test_presence_context_appends_whereabouts(p, monkeypatch):
    h = FakeHass()
    h.states.set("person.sam", "home", friendly_name="Sam")
    # Narration is opt-in (default off, 9.256.0) — turn it on for this test.
    monkeypatch.setattr(p, "narrate_whereabouts_enabled", lambda: True)
    monkeypatch.setattr(p, "whereabouts_clause",
                        lambda hass, summary=None: "Who's where: Sam in the Office.")
    out = p.presence_context_string(h)
    assert "Who's where: Sam in the Office." in out


def test_narrate_whereabouts_default_off(p, monkeypatch, load):
    """The narration switch is SEPARATE from the person_whereabouts model master
    and defaults OFF (9.256.0): residents heard the room-level clause as constant,
    often-wrong location announcements."""
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: d)          # unset → default
    assert p.narrate_whereabouts_enabled() is False


def test_narrate_whereabouts_opt_in(p, monkeypatch, load):
    jc = load("jarvis_config")
    for truthy in (True, "true", "On", "1", "yes"):
        monkeypatch.setattr(
            jc, "get",
            lambda k, d=None, _v=truthy: _v if k == "narrate_whereabouts" else d)
        assert p.narrate_whereabouts_enabled() is True


def test_presence_context_narration_off_suppresses_clause(p, monkeypatch):
    """With the model ON but narration OFF (the default), the per-person room
    clause is NOT appended to the ambient context string — so nothing feeds the
    model a ready-made "you're in the <room>" line to speak — while the generic
    occupied-areas summary and home/away states still render."""
    h = FakeHass()
    h.states.set("person.sam", "home", friendly_name="Sam")
    monkeypatch.setattr(p, "_whereabouts_enabled", lambda: True)       # model on
    monkeypatch.setattr(p, "narrate_whereabouts_enabled", lambda: False)  # narration off
    called = {"n": 0}
    def _clause(hass, summary=None):
        called["n"] += 1
        return "Who's where: Sam in the Office."
    monkeypatch.setattr(p, "whereabouts_clause", _clause)
    out = p.presence_context_string(h)
    assert "Who's where" not in out
    assert "Sam is home" in out            # presence state still surfaces
    assert called["n"] == 0                # clause never even computed


def test_presence_context_killswitch_suppresses(p, monkeypatch, load):
    h = FakeHass()
    h.states.set("person.sam", "home", friendly_name="Sam")
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: False if k == "person_whereabouts" else d)
    monkeypatch.setattr(p, "whereabouts_clause", lambda hass, summary=None: "Who's where: X.")
    out = p.presence_context_string(h)
    assert "Who's where" not in out
