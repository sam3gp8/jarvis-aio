"""Presence-driven proactivity (Ambient Presence track, 9.222.0).

The per-person room model built in 9.219.0–9.220.0 was consumed only by the
conversation path. This threads it into the proactive Observer's reasoning
context: the brain now sees WHO is where — and who is in the room an event
happened in — so it can weigh an event against who is actually present.

Covers the two reusable presence primitives (people_in_room, the whereabouts
clause's precomputed-loc reuse) and the Observer composition helper (house-wide
clause + "who's in this room", gated by the person_whereabouts kill-switch).
"""
import sys

import pytest


@pytest.fixture
def p(load):
    return load("presence")


# ── presence primitives ──────────────────────────────────────────────────────

def test_people_in_room(p):
    loc = {"people": [
        {"name": "Sam", "room": "Office"},
        {"name": "Dana", "room": "Office"},
        {"name": "Alex", "room": None},
        {"name": "", "room": "Office"},        # no name → never listed
    ], "unidentified_rooms": []}
    assert p.people_in_room(loc, "Office") == ["Sam", "Dana"]
    assert p.people_in_room(loc, "Kitchen") == []
    assert p.people_in_room(loc, None) == []    # no room → empty, never raises
    assert p.people_in_room({}, "Office") == []


def test_whereabouts_clause_reuses_precomputed_loc(p, monkeypatch):
    """When a caller passes a precomputed loc, whereabouts_clause must render
    from it and NOT recompute per_person_locations (the Observer relies on this
    to fuse the model exactly once per event)."""
    called = {"n": 0}

    def _boom(hass, summary=None):
        called["n"] += 1
        return {"people": [], "unidentified_rooms": []}

    monkeypatch.setattr(p, "per_person_locations", _boom)
    loc = {"people": [{"name": "Sam", "room": "Office", "basis": "face", "age_s": 30}],
           "unidentified_rooms": ["Kitchen"]}
    out = p.whereabouts_clause(None, loc=loc)
    assert "Sam in the Office (just now)" in out
    assert "Kitchen occupied (unidentified)" in out
    assert called["n"] == 0                      # reused, never recomputed


# ── Observer composition helper ──────────────────────────────────────────────

def _patch_presence(load, monkeypatch, *, enabled=True, narrate=True, loc=None,
                    room_for=None, clause="Who's where: Sam in the Office."):
    """Patch the REAL jc.presence in place so the Observer's lazy ``from . import
    presence`` resolves to the same patched module. (Swapping sys.modules alone
    leaks across tests — the jc package's `presence` attribute shadows it once
    another test has loaded the real module, so observer gets the unpatched one.)
    ``people_in_room`` is left real — it's a pure helper exercised for real here."""
    import jc
    pres = load("presence")
    monkeypatch.setitem(sys.modules, "jc.presence", pres)
    monkeypatch.setattr(jc, "presence", pres, raising=False)
    monkeypatch.setattr(pres, "_whereabouts_enabled", lambda: enabled)
    # Narration gate (9.256.0): separate from the model master above. Default True
    # here so the existing "folds in whereabouts" tests exercise the on-behavior.
    monkeypatch.setattr(pres, "narrate_whereabouts_enabled", lambda: narrate)
    monkeypatch.setattr(pres, "per_person_locations",
                        lambda hass: (loc if loc is not None else {"people": [], "unidentified_rooms": []}))
    monkeypatch.setattr(pres, "_area_room_name", lambda hass, aid: (room_for or {}).get(aid))
    monkeypatch.setattr(pres, "whereabouts_clause",
                        lambda hass, loc=None: (clause if (loc and loc.get("people")) else ""))
    # Default: no room transitions (isolate the 9.222.0 tests from the 9.226.0
    # global tracker); a dedicated test below patches this to a real transition.
    monkeypatch.setattr(pres, "room_transitions", lambda loc=None: [])
    return pres


def test_observer_folds_in_whereabouts(load, monkeypatch):
    obs = load("observer")
    loc = {"people": [{"name": "Sam", "room": "Office"}], "unidentified_rooms": []}
    _patch_presence(load, monkeypatch, enabled=True, loc=loc, room_for={"a_office": "Office"})
    ctx = obs._presence_whereabouts_context(None, "a_office")
    assert "in this room (Office): Sam" in ctx     # who is in the event's room
    assert "Who's where" in ctx                     # plus the house-wide clause


def test_observer_whereabouts_kill_switch_off(load, monkeypatch):
    obs = load("observer")
    loc = {"people": [{"name": "Sam", "room": "Office"}], "unidentified_rooms": []}
    _patch_presence(load, monkeypatch, enabled=False, loc=loc, room_for={"a_office": "Office"})
    assert obs._presence_whereabouts_context(None, "a_office") == ""   # fully gated


def test_observer_whereabouts_narration_gated_off(load, monkeypatch):
    """Model ON, narration OFF (the 9.256.0 default): the Observer gets NO
    whereabouts/movement context, so the reasoning tier is never handed a
    ready-made location announcement to speak — while follow-you/routing, which
    read the model directly, are unaffected."""
    obs = load("observer")
    loc = {"people": [{"name": "Sam", "room": "Office"}], "unidentified_rooms": []}
    pres = _patch_presence(load, monkeypatch, enabled=True, narrate=False, loc=loc,
                           room_for={"a_office": "Office"})
    # Even with real room transitions pending, nothing is surfaced.
    monkeypatch.setattr(pres, "room_transitions", lambda loc=None: [
        {"person": "Sam", "from": "Kitchen", "to": "Office"}])
    assert obs._presence_whereabouts_context(None, "a_office") == ""


def test_observer_whereabouts_event_room_unknown(load, monkeypatch):
    """Event area that maps to no known room → no 'this room' note, but the
    house-wide clause still enriches the context."""
    obs = load("observer")
    loc = {"people": [{"name": "Sam", "room": "Office"}], "unidentified_rooms": []}
    _patch_presence(load, monkeypatch, enabled=True, loc=loc, room_for={})   # area → no room
    ctx = obs._presence_whereabouts_context(None, "a_unmapped")
    assert "in this room" not in ctx
    assert "Who's where" in ctx


def test_observer_whereabouts_empty_when_nothing_known(load, monkeypatch):
    obs = load("observer")
    _patch_presence(load, monkeypatch, enabled=True, loc={"people": [], "unidentified_rooms": []},
                    room_for={}, clause="")
    assert obs._presence_whereabouts_context(None, None) == ""


def test_observer_surfaces_room_transitions(load, monkeypatch):
    # Movement (arrive / move-between) is surfaced into the reasoning context so
    # the brain can anticipate someone who just walked in (9.226.0).
    obs = load("observer")
    loc = {"people": [{"name": "Sam", "room": "Office"}], "unidentified_rooms": []}
    pres = _patch_presence(load, monkeypatch, enabled=True, loc=loc, room_for={"a_office": "Office"})
    monkeypatch.setattr(pres, "room_transitions", lambda loc=None: [
        {"person": "Sam", "from": "Kitchen", "to": "Office"},
        {"person": "Dana", "from": None, "to": "Den"}])
    ctx = obs._presence_whereabouts_context(None, "a_office")
    assert "Sam just moved from the Kitchen to the Office" in ctx
    assert "Dana just arrived in the Den" in ctx


# ── room_transitions: pure diff over successive snapshots ─────────────────────

def _loc(**people):
    return {"people": [{"name": n, "room": r} for n, r in people.items()],
            "unidentified_rooms": []}


def test_room_transitions_detects_arrival_then_move(p):
    p._LAST_ROOM.clear()
    # First placement → "arrived" (from is None).
    t1 = p.room_transitions(_loc(Sam="office"))
    assert t1 == [{"person": "Sam", "from": None, "to": "office"}]
    # Same room again → no transition.
    assert p.room_transitions(_loc(Sam="office")) == []
    # Moved rooms → from/to transition.
    t3 = p.room_transitions(_loc(Sam="kitchen"))
    assert t3 == [{"person": "Sam", "from": "office", "to": "kitchen"}]


def test_room_transitions_unknown_room_preserves_last(p):
    p._LAST_ROOM.clear()
    p.room_transitions(_loc(Sam="office"))
    # Room goes unknown (None) → not a transition, last placement kept.
    assert p.room_transitions({"people": [{"name": "Sam", "room": None}], "unidentified_rooms": []}) == []
    # Re-appears elsewhere → a real move from the preserved last room.
    assert p.room_transitions(_loc(Sam="den")) == [{"person": "Sam", "from": "office", "to": "den"}]


def test_room_transitions_defensive(p):
    p._LAST_ROOM.clear()
    assert p.room_transitions(None) == []
    assert p.room_transitions({}) == []
    assert p.room_transitions({"people": [{"name": "", "room": "office"}]}) == []   # no name → skipped
