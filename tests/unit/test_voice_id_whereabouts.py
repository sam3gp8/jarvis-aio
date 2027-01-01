"""Voice-ID the speaker → whereabouts (ambient presence).

When face/voice identifies who is speaking, record that they are in the room they
spoke from (the satellite's area) — the strongest, freshest per-person location
fix, which wins over a camera sighting and feeds the whereabouts fusion. The
conversation hook fires only when identity is actually established (face/voice),
never on presence alone, and honours the whereabouts kill-switch.
"""
import sys
import types

import pytest

from test_presence_whereabouts import _stub   # recognition/area/roster stubbing


@pytest.fixture
def p(load):
    return load("presence")


def _clear(p):
    p._SPEAKER_LOC.clear()


# ── the spoken-from-room signal ───────────────────────────────────────────────

def test_note_and_recent_speaker_rooms(p):
    _clear(p)
    p.note_speaker_location("Sam", "Office")
    # The satellite's area name arrives capitalised; it is canonicalised to lower
    # case so it keys the same as every other room name in the system.
    assert p._recent_speaker_rooms().get("sam", {}).get("room") == "office"


def test_stale_speaker_is_dropped(p):
    _clear(p)
    p.note_speaker_location("Sam", "Office")
    p._SPEAKER_LOC["sam"]["ts"] -= (p._SPEAKER_LOC_WINDOW + 5)   # age past the window
    assert "sam" not in p._recent_speaker_rooms()


def test_note_ignores_blank(p):
    _clear(p)
    p.note_speaker_location("", "Office")
    p.note_speaker_location("Sam", "")
    assert p._recent_speaker_rooms() == {}


def test_store_is_bounded(p):
    _clear(p)
    for i in range(p._SPEAKER_LOC_MAX + 10):
        p.note_speaker_location(f"P{i}", "Room")
    assert len(p._SPEAKER_LOC) <= p._SPEAKER_LOC_MAX


# ── fusion: a spoken fix wins and claims the room ─────────────────────────────

def test_speaker_room_wins_over_face(p, monkeypatch):
    _clear(p)
    _stub(monkeypatch, p, seen={"camera.kitchen": "Sam"},
          area_for={"camera.kitchen": "a_kit"}, room_for={"a_kit": "kitchen"},
          residents={"Sam"})
    p.note_speaker_location("Sam", "Office")        # just spoke from the office
    summary = {"people": [{"name": "Sam", "state": "home"}],
               "rooms": {"kitchen": []}, "room_details": {}}
    sam = p.per_person_locations(None, summary=summary)["people"][0]
    assert sam["room"] == "office" and sam["basis"] == "spoke"


def test_speaker_room_claims_and_frees_inference_for_others(p, monkeypatch):
    _clear(p)
    _stub(monkeypatch, p, seen={})
    p.note_speaker_location("Sam", "Office")
    summary = {"people": [{"name": "Sam", "state": "home"}, {"name": "Alex", "state": "home"}],
               "rooms": {"office": [], "kitchen": []}, "room_details": {}}
    by = {e["name"]: e for e in p.per_person_locations(None, summary=summary)["people"]}
    assert by["Sam"]["room"] == "office" and by["Sam"]["basis"] == "spoke"
    assert by["Alex"]["room"] == "kitchen" and by["Alex"]["basis"] == "inferred"


def test_whereabouts_clause_renders_spoke(p, monkeypatch):
    _clear(p)
    _stub(monkeypatch, p, seen={})
    p.note_speaker_location("Sam", "Office")
    summary = {"people": [{"name": "Sam", "state": "home"}], "rooms": {}, "room_details": {}}
    assert "Sam in the office (just now)" in p.whereabouts_clause(None, summary=summary)


# ── the conversation hook ─────────────────────────────────────────────────────

def _agent_with_stubs(monkeypatch, *, method="voice", room="Office", enabled=True):
    from test_conversation_dispatch import _load_conversation_module
    conv = _load_conversation_module(monkeypatch)
    agent = object.__new__(conv.JarvisAgent)
    agent.hass = types.SimpleNamespace()
    monkeypatch.setattr(agent, "_caller_area_name", lambda ui: room)

    calls = []
    pres = types.ModuleType("jarvis_cov_stub.presence")
    pres._whereabouts_enabled = lambda: enabled
    pres.note_speaker_location = lambda person, rm: calls.append((person, rm))
    monkeypatch.setitem(sys.modules, "jarvis_cov_stub.presence", pres)

    idn = types.ModuleType("jarvis_cov_stub.identity")
    idn.resolve = lambda hass, device_id=None: types.SimpleNamespace(
        person="Sam", method=method, known=True)
    monkeypatch.setitem(sys.modules, "jarvis_cov_stub.identity", idn)
    return agent, calls


def test_hook_records_on_voice_id(monkeypatch):
    agent, calls = _agent_with_stubs(monkeypatch, method="voice")
    agent._note_speaker_whereabouts(types.SimpleNamespace(device_id="dev1"))
    assert calls == [("Sam", "Office")]


def test_hook_records_on_face_id(monkeypatch):
    agent, calls = _agent_with_stubs(monkeypatch, method="face")
    agent._note_speaker_whereabouts(types.SimpleNamespace(device_id="dev1"))
    assert calls == [("Sam", "Office")]


def test_hook_skips_presence_only_identity(monkeypatch):
    # presence-class identity (sole occupant) is not "who" — don't record (circular).
    agent, calls = _agent_with_stubs(monkeypatch, method="sole_occupant+home_prior")
    agent._note_speaker_whereabouts(types.SimpleNamespace(device_id="dev1"))
    assert calls == []


def test_hook_skips_when_room_unknown(monkeypatch):
    agent, calls = _agent_with_stubs(monkeypatch, method="voice", room="")
    agent._note_speaker_whereabouts(types.SimpleNamespace(device_id="dev1"))
    assert calls == []


def test_hook_killswitch_off(monkeypatch):
    agent, calls = _agent_with_stubs(monkeypatch, method="voice", enabled=False)
    agent._note_speaker_whereabouts(types.SimpleNamespace(device_id="dev1"))
    assert calls == []
