"""Presence-follow — "the house follows you" (Deepen Ambient Presence #3, 9.227.0).

Shadow-first: a resident's room move logs the would-be media follow via the kernel
actuator seam (plan_shadow) and executes NOTHING unless the owner-gated
PRESENCE_FOLLOW_ENFORCE flip is on, in which case a one-step play_media goes
through execute_actuator. These tests cover the follow-plan logic and the run
orchestration (gating, resident filter, shadow vs enforce) with a faked actuation
seam so the kernel isn't loaded.
"""
import sys
import types

import pytest


class _St:
    def __init__(self, state, attrs=None):
        self.state = state
        self.attributes = attrs or {}


class _St2:
    """A state carrying its own entity_id — for enumerations over async_all()."""
    def __init__(self, entity_id, state, attrs=None):
        self.entity_id = entity_id
        self.state = state
        self.attributes = attrs or {}


class _States:
    def __init__(self, d):
        self._d = d

    def get(self, e):
        return self._d.get(e)


class _Hass:
    def __init__(self, d=None):
        self.states = _States(d or {})
        self.data = {}


class _HassX(_Hass):
    """A hass whose executor runs the job synchronously — so the follow_lit
    persist/restore path (which only runs when the host can offload blocking I/O)
    is exercised in tests."""
    async def async_add_executor_job(self, func, *args):
        return func(*args)


@pytest.fixture(autouse=True)
def _clean_cfg(load, monkeypatch):
    """Isolate jc.jarvis_config per test — a bare store whose get() returns the
    caller's default (so no follow_lights/follow_speakers allowlist by default).
    Keeps presence-follow tests independent of global config state another test
    file may have written. Tests needing an allowlist override via _set_cfg."""
    mod = load("presence_follow")               # ensure the jc package is set up
    # The pending-vacate tracker is a module global that persists across tests
    # (the loader caches modules); clear it so one test's left-behind rooms never
    # leak into another's vacate sweep.
    try:
        mod._PENDING_VACATE.clear()
        mod._OCCUPIED_ROOMS_PREV.clear()
        mod._HOME_OFF_DONE.clear()
        mod._FOLLOW_LIT.clear()
        mod._FOLLOW_LIT_SAVED.clear()
        mod._FOLLOW_LIT_LOADED = False
        mod._HOME_OFF_LAST["ts"] = 0.0
        mod._HOME_OCCUPIED["v"] = None
    except Exception:
        pass
    import jc
    fcfg = types.ModuleType("jc.jarvis_config")
    fcfg.get = lambda k, d=None: d
    monkeypatch.setitem(sys.modules, "jc.jarvis_config", fcfg)
    monkeypatch.setattr(jc, "jarvis_config", fcfg, raising=False)


@pytest.fixture
def pf(load):
    return load("presence_follow")


@pytest.fixture
def ar(load):
    return load("audio_routing")


@pytest.fixture
def pres(load):
    return load("presence")


# ── follow_plan: move what's playing in the old room to the new room ─────────

def test_follow_plan_moves_playing_media(pf, ar, monkeypatch):
    monkeypatch.setattr(ar, "speakers_in_room", lambda hass, room: {
        "kitchen": ["media_player.kitchen"], "office": ["media_player.office"]}.get(room, []))
    hass = _Hass({"media_player.kitchen": _St(
        "playing", {"media_content_id": "song1", "media_content_type": "music"})})
    assert pf.follow_plan(hass, "Sam", "kitchen", "office") == {
        "person": "Sam", "source": "media_player.kitchen",
        "target": "media_player.office",
        "media_content_id": "song1", "media_content_type": "music"}


def test_follow_plan_none_cases(pf, ar, monkeypatch):
    monkeypatch.setattr(ar, "speakers_in_room", lambda hass, room: {
        "kitchen": ["media_player.kitchen"], "office": ["media_player.office"]}.get(room, []))
    playing = _Hass({"media_player.kitchen": _St(
        "playing", {"media_content_id": "s", "media_content_type": "music"})})
    assert pf.follow_plan(playing, "Sam", None, "office") is None      # no from-room
    idle = _Hass({"media_player.kitchen": _St("idle", {})})
    assert pf.follow_plan(idle, "Sam", "kitchen", "office") is None    # nothing playing
    noattr = _Hass({"media_player.kitchen": _St("playing", {})})
    assert pf.follow_plan(noattr, "Sam", "kitchen", "office") is None  # no content id
    monkeypatch.setattr(ar, "speakers_in_room",
                        lambda hass, room: ["media_player.kitchen"] if room == "kitchen" else [])
    assert pf.follow_plan(playing, "Sam", "kitchen", "den") is None    # no target speaker


# ── run: gating, resident filter, shadow vs enforce ──────────────────────────

def _fakes(monkeypatch, pres, *, enabled=True, txns=None, residents=None):
    import jc
    monkeypatch.setattr(pres, "_whereabouts_enabled", lambda: enabled)
    monkeypatch.setattr(pres, "per_person_locations",
                        lambda hass: {"people": [], "unidentified_rooms": []})
    monkeypatch.setattr(pres, "room_transitions", lambda loc, store=None: list(txns or []))
    monkeypatch.setattr(pres, "_is_resident", lambda n: n in (residents or set()))
    fcfg = types.ModuleType("jc.jarvis_config")
    fcfg.get = lambda k, d=None: d                       # presence_follow → default True
    monkeypatch.setitem(sys.modules, "jc.jarvis_config", fcfg)
    monkeypatch.setattr(jc, "jarvis_config", fcfg, raising=False)
    calls = {"shadow": [], "exec": []}
    fact = types.ModuleType("jc.actuation")
    fact.plan_shadow = lambda *a, **k: calls["shadow"].append((a, k))

    async def _ex(hass, **k):
        calls["exec"].append(k)
        return (True, "ok")

    fact.execute_actuator = _ex
    monkeypatch.setitem(sys.modules, "jc.actuation", fact)
    monkeypatch.setattr(jc, "actuation", fact, raising=False)
    return calls


_PLAN = {"person": "Sam", "source": "media_player.kitchen",
         "target": "media_player.office",
         "media_content_id": "s", "media_content_type": "music"}


async def test_run_shadow_logs_but_does_not_execute(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres,
                   txns=[{"person": "Sam", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda hass, p, f, t: dict(_PLAN, person=p))
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", False)
    assert await pf.run(_Hass()) == 1
    assert len(calls["shadow"]) == 1 and calls["exec"] == []     # shadow only, no actuation


async def test_run_enforce_executes_via_seam(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres,
                   txns=[{"person": "Sam", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda hass, p, f, t: dict(_PLAN, person=p))
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    assert await pf.run(_Hass()) == 1
    assert len(calls["exec"]) == 1
    assert calls["exec"][0]["entity_id"] == "media_player.office"
    assert calls["exec"][0]["service"] == "play_media"
    assert calls["exec"][0]["data"]["media_content_id"] == "s"


async def test_run_skips_non_residents(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres,
                   txns=[{"person": "Guest", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda hass, p, f, t: dict(_PLAN, person=p))
    assert await pf.run(_Hass()) == 0 and calls["shadow"] == []  # only residents are followed


async def test_run_gated_off(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres, enabled=False,
                   txns=[{"person": "Sam", "from": "k", "to": "o"}], residents={"Sam"})
    assert await pf.run(_Hass()) == 0 and calls["shadow"] == []  # whereabouts master off


# ── light-follow: turn on the dark room a resident just entered (9.228.0) ─────

def test_light_follow_plan_targets_off_lights(pf, ar, monkeypatch):
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.office", "light.desk"] if room == "office" else [])
    hass = _Hass({"light.office": _St("off"), "light.desk": _St("on")})
    plan = pf.light_follow_plan(hass, "office")
    assert plan == {"room": "office", "targets": ["light.office"]}   # only the off one


def test_light_follow_plan_none_cases(pf, ar, monkeypatch):
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.office"] if room == "office" else [])
    assert pf.light_follow_plan(_Hass(), None) is None                       # no room
    assert pf.light_follow_plan(_Hass(), "den") is None                      # no lights there
    all_on = _Hass({"light.office": _St("on")})
    assert pf.light_follow_plan(all_on, "office") is None                    # all already on


async def test_run_light_follow_shadow_and_enforce(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres,
                   txns=[{"person": "Sam", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)                   # no media
    monkeypatch.setattr(pf, "light_follow_plan",
                        lambda hass, room: {"room": room, "targets": ["light.office"]})
    # shadow: logs the light step, executes nothing
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", False)
    assert await pf.run(_Hass()) == 1
    assert len(calls["shadow"]) == 1 and calls["exec"] == []
    assert calls["shadow"][0][0][0] == "light.turn_on"                       # capability
    # enforce: executes light.turn_on through the seam
    calls["shadow"].clear()
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    assert await pf.run(_Hass()) == 1
    assert len(calls["exec"]) == 1
    assert calls["exec"][0]["service"] == "turn_on"
    assert calls["exec"][0]["data"]["entity_id"] == ["light.office"]


# ── shadow tally + follow_summary: the flip-readiness evidence (9.229.0) ──────

async def test_run_tally_counts_media_and_light(pf, pres, monkeypatch):
    _fakes(monkeypatch, pres,
           txns=[{"person": "Sam", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda hass, p, f, t: dict(_PLAN, person=p))
    monkeypatch.setattr(pf, "light_follow_plan",
                        lambda hass, room: {"room": room, "targets": ["light.office", "light.desk"]})
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", False)
    hass = _Hass()
    assert await pf.run(hass) == 2                     # one media + one light step
    s = pf.follow_summary(hass)
    assert s["ticks"] == 1 and s["transitions"] == 1
    assert s["media_follows"] == 1 and s["light_follows"] == 1
    assert s["by_person"]["Sam"] == {"media": 1, "light": 1}
    assert s["by_room"]["office"] == {"media": 1, "light": 1}
    assert s["last"]["person"] == "Sam" and s["last"]["to"] == "office"
    assert s["enforce"] is False and s["shadow"] is True


async def test_run_tally_accumulates_over_ticks(pf, pres, monkeypatch):
    _fakes(monkeypatch, pres,
           txns=[{"person": "Sam", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda hass, p, f, t: dict(_PLAN, person=p))
    monkeypatch.setattr(pf, "light_follow_plan", lambda hass, room: None)     # media only
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", False)
    hass = _Hass()
    await pf.run(hass)
    await pf.run(hass)
    s = pf.follow_summary(hass)
    assert s["ticks"] == 2 and s["media_follows"] == 2
    assert s["by_person"]["Sam"]["media"] == 2 and s["light_follows"] == 0


async def test_run_tally_skips_non_residents(pf, pres, monkeypatch):
    # A non-resident move advances nothing in the tally (not even transitions).
    _fakes(monkeypatch, pres,
           txns=[{"person": "Guest", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda hass, p, f, t: dict(_PLAN, person=p))
    hass = _Hass()
    await pf.run(hass)
    s = pf.follow_summary(hass)
    assert s["ticks"] == 1 and s["transitions"] == 0
    assert s["media_follows"] == 0 and s["by_person"] == {}


def test_follow_summary_empty_is_safe(pf):
    # No run yet → state flags present, no counts, no crash.
    s = pf.follow_summary(_Hass())
    assert "enforce" in s and "shadow" in s and "enabled" in s
    assert s.get("media_follows", 0) == 0 and s.get("light_follows", 0) == 0


def test_explain_on_lights_classifies_why_each_is_on(pf, pres, ar, monkeypatch):
    """The diagnostic that settles a "light still on" report: each on-light gets the
    one reason it was not swept off, so the next report distinguishes a failing
    turn-off (sweep_should_darken, still on) from every other cause."""
    monkeypatch.setattr(pf, "_all_lights_on",
                        lambda hass: ["light.kitchen", "light.den", "light.porch",
                                      "light.hall", "light.office"])
    monkeypatch.setattr(ar, "entity_area", lambda hass, e: e.split(".")[1])
    monkeypatch.setattr(pres, "_area_room_name", lambda hass, a: a)
    monkeypatch.setattr(pres, "per_person_locations",
                        lambda hass: {"people": [], "unidentified_rooms": []})
    # kitchen+den read clear, office occupied; hall+porch have no sensor (absent).
    monkeypatch.setattr(pres, "presence_room_status",
                        lambda hass: {"kitchen": "clear", "den": "clear", "office": "occupied"})
    # den reads clear but the fused model/camera still sees someone → not vacant.
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: room != "den")
    # porch was switched on by someone else; the rest JARVIS lit.
    pf._FOLLOW_LIT.update({"light.kitchen", "light.den", "light.office", "light.hall"})
    rows = {r["entity_id"]: r for r in pf._explain_on_lights(_Hass())}
    assert rows["light.porch"]["reason"] == "not_jarvis_lit"
    assert rows["light.hall"]["reason"] == "no_occupancy_sensor"
    assert rows["light.office"]["reason"] == "room_occupied"
    assert rows["light.den"]["reason"] == "seen_present"
    assert rows["light.kitchen"]["reason"] == "sweep_should_darken"
    assert rows["light.kitchen"]["jarvis_lit"] is True
    assert rows["light.kitchen"]["room_status"] == "clear"


async def test_follow_summary_json_serializable(pf, pres, monkeypatch):
    # Diagnostics + the panel transport the summary as JSON — the `last` sample
    # (with a float timestamp) must round-trip.
    import json
    _fakes(monkeypatch, pres,
           txns=[{"person": "Sam", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda hass, p, f, t: dict(_PLAN, person=p))
    monkeypatch.setattr(pf, "light_follow_plan", lambda hass, room: None)
    hass = _Hass()
    await pf.run(hass)
    json.dumps(pf.follow_summary(hass))              # must not raise


# ── depart half: darken the room a resident just LEFT, once empty ─────────────

def test_room_is_vacant(pf, pres, monkeypatch):
    # Empty: nobody identified there AND no presence sensor sees the room.
    monkeypatch.setattr(pres, "people_in_room", lambda loc, room: [])
    monkeypatch.setattr(pres, "get_presence_summary",
                        lambda hass: {"rooms": {"office": []}})
    assert pf._room_is_vacant(_Hass(), {}, "kitchen") is True     # not in occupied rooms
    assert pf._room_is_vacant(_Hass(), {}, "office") is False     # sensor still sees it
    # A housemate still placed in the room keeps it occupied.
    monkeypatch.setattr(pres, "people_in_room", lambda loc, room: ["Alex"])
    assert pf._room_is_vacant(_Hass(), {}, "kitchen") is False
    assert pf._room_is_vacant(_Hass(), {}, None) is False         # no room


def test_room_is_vacant_clear_sensor_overrides_stale_placement(pf, pres, monkeypatch):
    """Sam's dining room: the occupancy sensor reads CLEAR but a camera face seen
    minutes ago still pins a person there. The live clear sensor (mmWave detects a
    seated person) wins over the stale sighting, so the room is vacant and its lights
    can be swept. A FRESH sighting still holds it, so nobody present is left dark."""
    monkeypatch.setattr(pres, "get_presence_summary", lambda hass: {"rooms": {}})
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"dining room": "clear"})
    monkeypatch.setattr(pres, "people_in_room", lambda loc, room: ["Sam"])
    stale = {"people": [{"name": "Sam", "room": "dining room", "basis": "face", "age_s": 240}]}
    assert pf._room_is_vacant(_Hass(), stale, "dining room") is True
    fresh = {"people": [{"name": "Sam", "room": "dining room", "basis": "face", "age_s": 20}]}
    assert pf._room_is_vacant(_Hass(), fresh, "dining room") is False
    # Unknown-age placement is stale → the live clear sensor still wins.
    noage = {"people": [{"name": "Sam", "room": "dining room", "basis": "face", "age_s": None}]}
    assert pf._room_is_vacant(_Hass(), noage, "dining room") is True


def test_room_is_vacant_ambiguous_camera_does_not_hold_clear_room(pf, pres, monkeypatch):
    """Sam's dining-room camera's FOV also covers the living room (shown on the floor
    plan), so presence flags its sightings `ambiguous`. A FRESH ambiguous face no
    longer holds the dining room while its own radar reads clear — the person it saw
    may be sitting next door — so the dining lights can finally sweep off. An
    UNAMBIGUOUS fresh sighting (a single-room camera) still holds, so nobody the
    camera genuinely frames here is left in the dark."""
    monkeypatch.setattr(pres, "get_presence_summary", lambda hass: {"rooms": {}})
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"dining room": "clear"})
    monkeypatch.setattr(pres, "people_in_room", lambda loc, room: ["Sam"])
    ambiguous = {"people": [{"name": "Sam", "room": "dining room", "basis": "face",
                             "age_s": 20, "ambiguous": True}]}
    assert pf._room_is_vacant(_Hass(), ambiguous, "dining room") is True
    unambiguous = {"people": [{"name": "Sam", "room": "dining room", "basis": "face",
                               "age_s": 20, "ambiguous": False}]}
    assert pf._room_is_vacant(_Hass(), unambiguous, "dining room") is False
    # A person who SPOKE in the room holds it even if also ambiguously seen.
    spoke = {"people": [{"name": "Sam", "room": "dining room", "basis": "spoke",
                         "age_s": 20, "ambiguous": True}]}
    assert pf._room_is_vacant(_Hass(), spoke, "dining room") is False


def test_fresh_fix_skips_ambiguous_face(pf):
    """_fresh_fix_in_room ignores an ambiguous camera sighting but still counts a
    fresh spoke/unambiguous-face fix in the same room."""
    amb = {"people": [{"room": "dining room", "basis": "face", "age_s": 5,
                       "ambiguous": True}]}
    assert pf._fresh_fix_in_room(amb, "dining room", 60.0) is False
    ok = {"people": [{"room": "dining room", "basis": "face", "age_s": 5,
                      "ambiguous": False}]}
    assert pf._fresh_fix_in_room(ok, "dining room", 60.0) is True
    # Ambiguous camera + a separate fresh spoke fix in the room → holds.
    both = {"people": [{"room": "dining room", "basis": "face", "age_s": 5, "ambiguous": True},
                       {"room": "dining room", "basis": "spoke", "age_s": 5}]}
    assert pf._fresh_fix_in_room(both, "dining room", 60.0) is True


def test_room_is_vacant_sensorless_room_still_holds_on_placement(pf, pres, monkeypatch):
    """A room with NO working occupancy sensor (absent from presence_room_status)
    keeps the fail-closed behaviour: any placement, even a stale one, holds it —
    there is no live 'clear' to trust, so the override must not fire."""
    monkeypatch.setattr(pres, "get_presence_summary", lambda hass: {"rooms": {}})
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {})      # no sensor
    monkeypatch.setattr(pres, "people_in_room", lambda loc, room: ["Sam"])
    stale = {"people": [{"name": "Sam", "room": "den", "basis": "face", "age_s": 999}]}
    assert pf._room_is_vacant(_Hass(), stale, "den") is False


def test_is_satellite_status_light_excludes_voice_puck_ring(ar, monkeypatch):
    """A light on the same device as an assist_satellite is the voice puck's status
    LED ring, not room lighting — follow-you must skip it (Sam's Dining Room Jarvis
    status ring was being driven as a room light). Portable: keyed off the device,
    not a hardcoded name."""
    devmap = {
        "light.dr_jarvis_status_ring": "dev_puck",
        "assist_satellite.dining_room_jarvis": "dev_puck",
        "light.dining_room_light": "dev_bulb",
    }

    class _Ent:
        def __init__(self, dev):
            self.device_id = dev

    class _Reg:
        def async_get(self, eid):
            return _Ent(devmap[eid]) if eid in devmap else None

    monkeypatch.setattr(ar, "er", types.SimpleNamespace(async_get=lambda hass: _Reg()))
    monkeypatch.setattr(ar, "_entities_by_domain",
                        lambda hass, dom: (["assist_satellite.dining_room_jarvis"]
                                           if dom == "assist_satellite" else []))
    assert ar.is_satellite_status_light(_Hass(), "light.dr_jarvis_status_ring") is True
    assert ar.is_satellite_status_light(_Hass(), "light.dining_room_light") is False
    assert ar.is_satellite_status_light(_Hass(), "switch.foo") is False       # not a light


def test_vacate_plan_targets_on_lights(pf, ar, monkeypatch):
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: True)
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.kitchen", "light.counter"] if room == "kitchen" else [])
    hass = _Hass({"light.kitchen": _St("on"), "light.counter": _St("off")})
    assert pf.vacate_plan(hass, {}, "kitchen") == {
        "room": "kitchen", "targets": ["light.kitchen"]}          # only the on one


def test_vacate_plan_none_cases(pf, ar, monkeypatch):
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.kitchen"] if room == "kitchen" else [])
    assert pf.vacate_plan(_Hass(), {}, None) is None              # no from-room
    # Room still occupied → never darken.
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: False)
    assert pf.vacate_plan(_Hass({"light.kitchen": _St("on")}), {}, "kitchen") is None
    # Vacant, but the lights are already off.
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: True)
    assert pf.vacate_plan(_Hass({"light.kitchen": _St("off")}), {}, "kitchen") is None


# ── leave the residence: all lights off when the house goes empty ─────────────

def test_home_off_plan_edge_triggered(pf, pres, monkeypatch):
    monkeypatch.setattr(pf, "_all_lights_on", lambda hass: ["light.a", "light.b"])
    # Was occupied last tick, now everyone away → fire once.
    monkeypatch.setattr(pf, "_HOME_OCCUPIED", {"v": True})
    monkeypatch.setattr(pres, "everyone_confidently_away", lambda hass: True)
    assert pf.home_off_plan(_Hass()) == {"targets": ["light.a", "light.b"]}
    # Still empty on the very next tick → no re-fire yet (within the re-sweep cadence).
    assert pf.home_off_plan(_Hass()) is None
    # Someone home → never fire, and the edge resets for next departure.
    monkeypatch.setattr(pres, "everyone_confidently_away", lambda hass: False)
    assert pf.home_off_plan(_Hass()) is None
    monkeypatch.setattr(pres, "everyone_confidently_away", lambda hass: True)
    assert pf.home_off_plan(_Hass()) == {"targets": ["light.a", "light.b"]}


def test_home_off_plan_resweeps_lights_that_come_on_while_empty(pf, pres, monkeypatch):
    """With the opt-in away-sweep ON, a light that turns ON after the house has gone
    empty is still darkened — the all-off re-sweeps on a bounded cadence, it does
    not fire only once. The only off-path for a motion-only/sensorless room."""
    monkeypatch.setattr(pres, "everyone_confidently_away", lambda hass: True)
    _set_cfg(monkeypatch, {"presence_follow_away_sweep": True})
    monkeypatch.setattr(pf, "_home_off_targets", lambda hass: list(pf._all_lights_on(hass)))
    pf._HOME_OCCUPIED["v"] = True
    pf._HOME_OFF_LAST["ts"] = 0.0
    clock = {"t": 1000.0}
    monkeypatch.setattr(pf.time, "time", lambda: clock["t"])

    # Edge: house just went empty, one light on → darkened.
    monkeypatch.setattr(pf, "_all_lights_on", lambda hass: ["light.den"])
    assert pf.home_off_plan(_Hass()) == {"targets": ["light.den"]}
    # 30s later a DIFFERENT light comes on, but we're inside the re-sweep window → hold.
    clock["t"] = 1030.0
    monkeypatch.setattr(pf, "_all_lights_on", lambda hass: ["light.kitchen"])
    assert pf.home_off_plan(_Hass()) is None
    # Past the cadence → the later light is turned off too, house still empty.
    clock["t"] = 1065.0
    assert pf.home_off_plan(_Hass()) == {"targets": ["light.kitchen"]}


def test_home_off_resweep_gated_by_toggle(pf, pres, monkeypatch):
    """The repeat sweep is opt-in. With the toggle OFF (default), the all-off fires
    once on the edge and never re-sweeps, even when a new light comes on."""
    monkeypatch.setattr(pres, "everyone_confidently_away", lambda hass: True)
    _set_cfg(monkeypatch, {})                       # presence_follow_away_sweep → default False
    monkeypatch.setattr(pf, "_home_off_targets", lambda hass: list(pf._all_lights_on(hass)))
    pf._HOME_OCCUPIED["v"] = True
    pf._HOME_OFF_LAST["ts"] = 0.0
    clock = {"t": 2000.0}
    monkeypatch.setattr(pf.time, "time", lambda: clock["t"])
    monkeypatch.setattr(pf, "_all_lights_on", lambda hass: ["light.den"])
    assert pf.home_off_plan(_Hass()) == {"targets": ["light.den"]}   # edge fires once
    clock["t"] = 2200.0                                              # well past cadence
    monkeypatch.setattr(pf, "_all_lights_on", lambda hass: ["light.kitchen"])
    assert pf.home_off_plan(_Hass()) is None                        # no repeat sweep


def test_home_off_resweep_yields_to_reenabled_light(pf, pres, monkeypatch):
    """Anti-fight: a light the all-off already darkened that something turns back on
    (an away-mode/holiday schedule, an alert) is NOT re-targeted — the sweep yields
    rather than overriding it every minute."""
    monkeypatch.setattr(pres, "everyone_confidently_away", lambda hass: True)
    _set_cfg(monkeypatch, {"presence_follow_away_sweep": True})
    monkeypatch.setattr(pf, "_home_off_targets", lambda hass: list(pf._all_lights_on(hass)))
    pf._HOME_OCCUPIED["v"] = True
    pf._HOME_OFF_LAST["ts"] = 0.0
    clock = {"t": 3000.0}
    monkeypatch.setattr(pf.time, "time", lambda: clock["t"])
    monkeypatch.setattr(pf, "_all_lights_on", lambda hass: ["light.away_lamp"])
    assert pf.home_off_plan(_Hass()) == {"targets": ["light.away_lamp"]}   # darkened once
    clock["t"] = 3100.0                                                    # it's back on
    assert pf.home_off_plan(_Hass()) is None                              # yield, don't fight


def test_home_off_targets_leaves_outdoor_and_occupied_rooms(pf, pres, ar, monkeypatch):
    """_home_off_targets drops exterior lights and lights in a room a sensor still
    reads occupied, keeping only the empty interior lights."""
    monkeypatch.setattr(pf, "_all_lights_on",
                        lambda hass: ["light.porch", "light.guest", "light.kitchen"])
    monkeypatch.setattr(pres, "get_presence_summary", lambda hass: {"rooms": {"guest room": []}})
    monkeypatch.setattr(ar, "entity_area",
                        lambda hass, e: {"light.guest": "a_guest", "light.kitchen": "a_kit"}.get(e))
    monkeypatch.setattr(pres, "_area_room_name",
                        lambda hass, aid: {"a_guest": "guest room", "a_kit": "kitchen"}.get(aid))

    import jc
    outmod = types.ModuleType("jc.outdoor")
    outmod.is_outdoor = lambda hass, e, n=None: e == "light.porch"
    monkeypatch.setitem(sys.modules, "jc.outdoor", outmod)
    monkeypatch.setattr(jc, "outdoor", outmod, raising=False)

    # porch → outdoor (kept on); guest → occupied room (kept on); kitchen → off.
    assert pf._home_off_targets(_Hass()) == ["light.kitchen"]


def test_home_off_plan_none_when_no_lights(pf, pres, monkeypatch):
    monkeypatch.setattr(pf, "_HOME_OCCUPIED", {"v": True})
    monkeypatch.setattr(pres, "everyone_confidently_away", lambda hass: True)
    monkeypatch.setattr(pf, "_all_lights_on", lambda hass: [])
    assert pf.home_off_plan(_Hass()) is None


def test_all_lights_on_skips_off_and_excluded(pf, monkeypatch):
    import jc
    ef = types.ModuleType("jc.entity_filter")
    ef.is_excluded = lambda hass, e: e == "light.hidden"
    monkeypatch.setitem(sys.modules, "jc.entity_filter", ef)
    monkeypatch.setattr(jc, "entity_filter", ef, raising=False)

    class _AllStates:
        def __init__(self, items):
            self._items = items

        def async_all(self, domain):
            return self._items

    hass = _Hass()
    hass.states = _AllStates([
        _St2("light.on1", "on"), _St2("light.off1", "off"),
        _St2("light.hidden", "on"), _St2("light.on2", "on")])
    assert pf._all_lights_on(hass) == ["light.on1", "light.on2"]


async def test_run_vacate_shadow_and_enforce(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres,
                   txns=[{"person": "Sam", "from": "kitchen", "to": "office"}], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)                   # no media
    monkeypatch.setattr(pf, "light_follow_plan", lambda hass, room: None)     # no light-on
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)               # no leave-home
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.kitchen"]})
    # shadow: logs the off step, executes nothing
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", False)
    hass = _Hass()
    assert await pf.run(hass) == 1
    assert len(calls["shadow"]) == 1 and calls["exec"] == []
    assert calls["shadow"][0][0][0] == "light.turn_off"                       # capability
    s = pf.follow_summary(hass)
    assert s["light_offs"] == 1 and s["by_person"]["Sam"]["light_off"] == 1
    assert s["last"]["kind"] == "light_off"
    # enforce: turns the lights off through the seam
    calls["shadow"].clear()
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    assert await pf.run(_Hass()) == 1
    assert len(calls["exec"]) == 1
    assert calls["exec"][0]["service"] == "turn_off"
    assert calls["exec"][0]["data"]["entity_id"] == ["light.kitchen"]


# ── follow-you entity pickers: scope lights/speakers to the owner's allowlist ─

def _set_cfg(monkeypatch, mapping):
    """Fake jc.jarvis_config.get so _follow_allowlist reads `mapping`."""
    import jc
    fcfg = types.ModuleType("jc.jarvis_config")
    fcfg.get = lambda k, d=None: mapping.get(k, d)
    monkeypatch.setitem(sys.modules, "jc.jarvis_config", fcfg)
    monkeypatch.setattr(jc, "jarvis_config", fcfg, raising=False)


def test_tick_interval_default(pf):
    assert pf.tick_interval() == pf.DEFAULT_INTERVAL_S      # no config → fast default


def test_tick_interval_user_set(pf, monkeypatch):
    _set_cfg(monkeypatch, {"presence_follow_interval": 2})
    assert pf.tick_interval() == 2
    _set_cfg(monkeypatch, {"presence_follow_interval": "5"})   # string coerces
    assert pf.tick_interval() == 5


def test_tick_interval_clamps_and_falls_back(pf, monkeypatch):
    _set_cfg(monkeypatch, {"presence_follow_interval": 1})         # below floor
    assert pf.tick_interval() == pf.MIN_INTERVAL_S
    _set_cfg(monkeypatch, {"presence_follow_interval": 99999})     # above ceiling
    assert pf.tick_interval() == pf.MAX_INTERVAL_S
    _set_cfg(monkeypatch, {"presence_follow_interval": "nonsense"})  # junk → default
    assert pf.tick_interval() == pf.DEFAULT_INTERVAL_S


def test_follow_allowlist_and_restrict(pf, monkeypatch):
    _set_cfg(monkeypatch, {"follow_lights": ["light.a", "light.b"],
                           "follow_speakers": "media_player.one"})
    assert pf._follow_allowlist("follow_lights") == {"light.a", "light.b"}
    assert pf._follow_allowlist("follow_speakers") == {"media_player.one"}   # bare str
    assert pf._follow_allowlist("missing") == set()                          # empty = all
    # _restrict: empty allowlist passes everything; a set keeps only members, in order.
    assert pf._restrict(["x", "y"], set()) == ["x", "y"]
    assert pf._restrict(["light.a", "light.z", "light.b"], {"light.b", "light.a"}) \
        == ["light.a", "light.b"]


def test_light_follow_plan_respects_light_allowlist(pf, ar, monkeypatch):
    _set_cfg(monkeypatch, {"follow_lights": ["light.office"]})
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.office", "light.desk"] if room == "office" else [])
    hass = _Hass({"light.office": _St("off"), "light.desk": _St("off")})
    # Only the allowed light is a target, even though both are off.
    assert pf.light_follow_plan(hass, "office") == {"room": "office", "targets": ["light.office"]}


def test_vacate_plan_respects_light_allowlist(pf, ar, monkeypatch):
    _set_cfg(monkeypatch, {"follow_lights": ["light.office"]})
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: True)
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.office", "light.desk"])
    hass = _Hass({"light.office": _St("on"), "light.desk": _St("on")})
    assert pf.vacate_plan(hass, {}, "office") == {"room": "office", "targets": ["light.office"]}


def test_follow_plan_respects_speaker_allowlist(pf, ar, monkeypatch):
    # The target room's only allowed speaker is media_player.office; the disallowed
    # one in the same room must not be chosen.
    _set_cfg(monkeypatch, {"follow_speakers": ["media_player.kitchen", "media_player.office"]})
    monkeypatch.setattr(ar, "speakers_in_room", lambda hass, room: {
        "kitchen": ["media_player.kitchen"],
        "office": ["media_player.other", "media_player.office"]}.get(room, []))
    hass = _Hass({"media_player.kitchen": _St(
        "playing", {"media_content_id": "s", "media_content_type": "music"})})
    plan = pf.follow_plan(hass, "Sam", "kitchen", "office")
    assert plan["target"] == "media_player.office"           # the allowed one, not .other


def test_all_lights_on_respects_light_allowlist(pf, monkeypatch):
    import jc
    _set_cfg(monkeypatch, {"follow_lights": ["light.a"]})
    ef = types.ModuleType("jc.entity_filter")
    ef.is_excluded = lambda hass, e: False
    monkeypatch.setitem(sys.modules, "jc.entity_filter", ef)
    monkeypatch.setattr(jc, "entity_filter", ef, raising=False)

    class _AllStates:
        def async_all(self, domain):
            return [_St2("light.a", "on"), _St2("light.b", "on")]

    hass = _Hass()
    hass.states = _AllStates()
    assert pf._all_lights_on(hass) == ["light.a"]             # .b excluded by allowlist


# ── follow-you exclude list: lights the room-to-room follow leaves alone ──────
# (never auto-on as you enter, never auto-off as you leave) while still being
# controllable on command and still caught by the leave-home all-off.

def test_follow_exclude_lights_reads_config(pf, monkeypatch):
    _set_cfg(monkeypatch, {"follow_exclude_lights": ["light.ceiling", "light.lamp"]})
    assert pf._follow_exclude_lights() == {"light.ceiling", "light.lamp"}
    _set_cfg(monkeypatch, {"follow_exclude_lights": "light.ceiling"})   # bare str
    assert pf._follow_exclude_lights() == {"light.ceiling"}
    _set_cfg(monkeypatch, {})                                           # absent = none
    assert pf._follow_exclude_lights() == set()


def test_follow_lights_in_room_drops_excluded(pf, ar, monkeypatch):
    _set_cfg(monkeypatch, {"follow_exclude_lights": ["light.ceiling"]})
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.ceiling", "light.lamp"])
    hass = _Hass()
    # The excluded ceiling light is dropped; the other light still follows.
    assert pf._follow_lights_in_room(hass, "living room") == ["light.lamp"]


def test_light_follow_plan_never_turns_on_excluded_light(pf, ar, monkeypatch):
    # Sam's bug: enter the living room while the TV is on and the ceiling light,
    # which is OFF, gets switched on. Excluding it means the arrive half never
    # targets it, so re-entering never re-lights it.
    _set_cfg(monkeypatch, {"follow_exclude_lights": ["light.ceiling"]})
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.ceiling", "light.lamp"])
    hass = _Hass({"light.ceiling": _St("off"), "light.lamp": _St("off")})
    assert pf.light_follow_plan(hass, "living room") == {
        "room": "living room", "targets": ["light.lamp"]}
    # With nothing else to light, an all-excluded room produces no plan at all.
    monkeypatch.setattr(ar, "lights_in_room", lambda hass, room: ["light.ceiling"])
    assert pf.light_follow_plan(hass, "living room") is None


def test_vacate_plan_leaves_excluded_light_alone(pf, ar, monkeypatch):
    # The depart half must not touch an excluded light either — follow-you is
    # hands-off room-to-room, so a ceiling light the owner turned on by command
    # is not darkened as they leave the room.
    _set_cfg(monkeypatch, {"follow_exclude_lights": ["light.ceiling"]})
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: True)
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.ceiling", "light.lamp"])
    hass = _Hass({"light.ceiling": _St("on"), "light.lamp": _St("on")})
    assert pf.vacate_plan(hass, {}, "living room") == {
        "room": "living room", "targets": ["light.lamp"]}


def test_exclude_combines_with_allowlist(pf, ar, monkeypatch):
    # An allowlist narrows to chosen lights; the exclude list then removes any of
    # those — the two compose (exclude wins).
    _set_cfg(monkeypatch, {"follow_lights": ["light.ceiling", "light.lamp"],
                           "follow_exclude_lights": ["light.ceiling"]})
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.ceiling", "light.lamp", "light.desk"])
    hass = _Hass()
    assert pf._follow_lights_in_room(hass, "office") == ["light.lamp"]


def test_all_lights_on_ignores_follow_exclude(pf, monkeypatch):
    # Deliberate asymmetry: the leave-home all-off is a separate safety behaviour,
    # so leaving the house STILL turns an excluded light off. _all_lights_on must
    # not consult follow_exclude_lights.
    import jc
    _set_cfg(monkeypatch, {"follow_exclude_lights": ["light.ceiling"]})
    ef = types.ModuleType("jc.entity_filter")
    ef.is_excluded = lambda hass, e: False
    monkeypatch.setitem(sys.modules, "jc.entity_filter", ef)
    monkeypatch.setattr(jc, "entity_filter", ef, raising=False)

    class _AllStates:
        def async_all(self, domain):
            return [_St2("light.ceiling", "on"), _St2("light.lamp", "on")]

    hass = _Hass()
    hass.states = _AllStates()
    assert pf._all_lights_on(hass) == ["light.ceiling", "light.lamp"]


async def test_run_home_off_shadow_and_enforce(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})             # no transitions
    monkeypatch.setattr(pf, "home_off_plan",
                        lambda hass: {"targets": ["light.a", "light.b", "light.c"]})
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", False)
    hass = _Hass()
    assert await pf.run(hass) == 1
    assert len(calls["shadow"]) == 1 and calls["exec"] == []
    assert calls["shadow"][0][0][0] == "light.turn_off"
    s = pf.follow_summary(hass)
    assert s["home_offs"] == 1 and s["last"]["kind"] == "home_off"
    assert s["last"]["from"] == "home"
    # enforce: house-wide turn_off through the seam
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    assert await pf.run(_Hass()) == 1
    assert calls["exec"][0]["service"] == "turn_off"
    assert calls["exec"][0]["data"]["entity_id"] == ["light.a", "light.b", "light.c"]


# ── depart half: darken a left room once it empties, not only at the move ──────

def test_note_departure_tracks_and_cancels(pf):
    pf._PENDING_VACATE.clear()
    pf._note_departure("Sam", "kitchen", "office")
    assert "kitchen" in pf._PENDING_VACATE and "office" not in pf._PENDING_VACATE
    assert pf._PENDING_VACATE["kitchen"]["person"] == "Sam"
    # Entering kitchen later cancels its pending vacate; leaving hallway queues it.
    pf._note_departure("Sam", "hallway", "kitchen")
    assert "kitchen" not in pf._PENDING_VACATE and "hallway" in pf._PENDING_VACATE


async def test_vacate_retries_until_room_empties(pf, pres, monkeypatch):
    """The fix: the room a resident leaves is darkened on a LATER tick once its
    sensors clear — not dropped because it still read occupied at the move."""
    calls = _fakes(monkeypatch, pres, residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)
    monkeypatch.setattr(pf, "light_follow_plan", lambda hass, room: None)
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)

    txn_state = {"n": 0}
    def _txns(loc, store=None):
        txn_state["n"] += 1   # move only on the first tick, nothing after
        return [{"person": "Sam", "from": "kitchen", "to": "office"}] if txn_state["n"] == 1 else []
    monkeypatch.setattr(pres, "room_transitions", _txns)

    empty = {"v": False}
    def _vac(hass, loc, room):
        return {"room": room, "targets": ["light.kitchen"]} if (room == "kitchen" and empty["v"]) else None
    monkeypatch.setattr(pf, "vacate_plan", _vac)

    hass = _Hass()
    # Tick 1: the room still reads occupied — nothing darkened, kitchen pending.
    assert await pf.run(hass) == 0
    assert calls["exec"] == [] and "kitchen" in pf._PENDING_VACATE
    # Tick 2: no new move, but the sweep darkens the kitchen now that it's empty.
    empty["v"] = True
    assert await pf.run(hass) == 1
    assert len(calls["exec"]) == 1 and calls["exec"][0]["service"] == "turn_off"
    assert "kitchen" not in pf._PENDING_VACATE


async def test_reentry_cancels_pending_vacate(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres, residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)
    monkeypatch.setattr(pf, "light_follow_plan", lambda hass, room: None)
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)
    monkeypatch.setattr(pf, "vacate_plan", lambda hass, loc, room: None)   # never clears on its own
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)

    txn_state = {"n": 0}
    def _txns(loc, store=None):
        txn_state["n"] += 1
        return ([{"person": "Sam", "from": "kitchen", "to": "hallway"}] if txn_state["n"] == 1
                else [{"person": "Sam", "from": "hallway", "to": "kitchen"}])
    monkeypatch.setattr(pres, "room_transitions", _txns)

    hass = _Hass()
    await pf.run(hass)
    assert "kitchen" in pf._PENDING_VACATE
    await pf.run(hass)                       # Sam walks back into the kitchen
    assert "kitchen" not in pf._PENDING_VACATE and calls["exec"] == []


async def test_pending_vacate_ages_out(pf, pres, monkeypatch):
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)
    monkeypatch.setattr(pf, "vacate_plan", lambda hass, loc, room: None)   # room never clears
    pf._PENDING_VACATE["garage"] = {"person": "Sam", "room": "garage", "ts": 0.0}  # stale
    assert await pf.run(_Hass()) == 0
    assert "garage" not in pf._PENDING_VACATE   # gave up after the TTL
    assert calls["exec"] == []


# ── Reboot / first placement: do NOT light a room on the first sighting ──────

async def test_run_light_follow_skips_first_placement(pf, pres, monkeypatch):
    """The arrive-half turns a room's dark lights on only for a genuine room→room
    MOVE. A first placement after a restart reports from=None (an 'arrival from
    nowhere') — treating it as an arrival is what lit the room at every reboot."""
    calls = _fakes(monkeypatch, pres, residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)                 # no media
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)
    monkeypatch.setattr(pf, "vacate_plan", lambda hass, loc, room: None)
    monkeypatch.setattr(pf, "_seed_vacancy_from_sensors", lambda hass: None)
    monkeypatch.setattr(pf, "light_follow_plan",
                        lambda hass, room: {"room": room, "targets": ["light.kitchen"]})
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)

    # First placement: from is None (reboot) → NO light-on actuation.
    monkeypatch.setattr(pres, "room_transitions",
                        lambda loc, store=None: [{"person": "Sam", "from": None, "to": "kitchen"}])
    assert await pf.run(_Hass()) == 0
    assert calls["exec"] == []

    # Genuine move with a known from-room → lights the room just entered.
    monkeypatch.setattr(pres, "room_transitions",
                        lambda loc, store=None: [{"person": "Sam", "from": "office", "to": "kitchen"}])
    assert await pf.run(_Hass()) == 1
    assert len(calls["exec"]) == 1 and calls["exec"][0]["service"] == "turn_on"


# ── Whole-home vacancy sweep: seed on a confirmed occupied→clear transition ───

def test_seed_vacancy_occupied_then_clear(pf, pres, monkeypatch):
    pf._PENDING_VACATE.clear()
    pf._OCCUPIED_ROOMS_PREV.clear()
    status = {"v": {}}
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: dict(status["v"]))

    # Tick 1: kitchen + office occupied — nothing seeded (no prior tick to diff).
    status["v"] = {"kitchen": "occupied", "office": "occupied"}
    pf._seed_vacancy_from_sensors(_Hass())
    assert pf._PENDING_VACATE == {}

    # Tick 2: kitchen now reads affirmatively CLEAR → seeded; office still occupied.
    status["v"] = {"kitchen": "clear", "office": "occupied"}
    pf._seed_vacancy_from_sensors(_Hass())
    assert "kitchen" in pf._PENDING_VACATE and "office" not in pf._PENDING_VACATE


def test_seed_vacancy_ignores_lost_sensor(pf, pres, monkeypatch):
    """A room that drops out because its sensor went unavailable / just restarted
    (presence_room_status omits it, it is neither occupied nor clear) is NOT proof
    the room is empty — it must not be seeded for darkening."""
    pf._PENDING_VACATE.clear()
    pf._OCCUPIED_ROOMS_PREV.clear()
    status = {"v": {}}
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: dict(status["v"]))

    status["v"] = {"kitchen": "occupied"}
    pf._seed_vacancy_from_sensors(_Hass())
    status["v"] = {}                     # sensor unavailable → room omitted entirely
    pf._seed_vacancy_from_sensors(_Hass())
    assert "kitchen" not in pf._PENDING_VACATE


async def test_run_whole_home_vacancy_darkens_emptied_room(pf, pres, monkeypatch):
    """A room no resident was identified leaving still darkens once its occupancy
    sensor clears — the widen-to-all-of-HA behaviour, driven through run()."""
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)
    monkeypatch.setattr(pf, "light_follow_plan", lambda hass, room: None)
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.den"]})
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    pf._OCCUPIED_ROOMS_PREV.clear()
    status = {"v": {"den": "occupied"}}
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: dict(status["v"]))

    # Tick 1: den occupied, no transitions → nothing darkened.
    assert await pf.run(_Hass()) == 0 and calls["exec"] == []
    # Tick 2: den's sensor clears → seeded and darkened by the sweep in one tick.
    status["v"] = {"den": "clear"}
    assert await pf.run(_Hass()) == 1
    assert len(calls["exec"]) == 1
    assert calls["exec"][0]["service"] == "turn_off"
    assert calls["exec"][0]["data"]["entity_id"] == ["light.den"]


# ── continuous self-healing sweep: re-darken JARVIS-lit lights in an empty room ─

async def test_sweep_clear_rooms_darkens_jarvis_lit_room(pf, pres, monkeypatch):
    """A room an occupancy sensor AFFIRMATIVELY reads clear whose lights JARVIS's
    follow-you turned on is darkened even with NO occupied→clear edge and nothing
    queued — Sam's kitchen (occupancy Clear, lights JARVIS lit still on)."""
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"kitchen": "clear"})
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.kitchen"]}
                        if room == "kitchen" else None)
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    pf._FOLLOW_LIT.add("light.kitchen")                       # JARVIS lit it
    hass = _Hass({"light.kitchen": _St("on")})
    store = pf._fresh_tally()
    assert await pf._sweep_clear_rooms(hass, {}, store, "ENFORCE") == 1
    assert len(calls["exec"]) == 1
    assert calls["exec"][0]["service"] == "turn_off"
    assert calls["exec"][0]["data"]["entity_id"] == ["light.kitchen"]
    assert store["light_offs"] == 1
    assert "light.kitchen" not in pf._FOLLOW_LIT              # dropped once darkened


async def test_sweep_clear_rooms_leaves_external_light(pf, pres, monkeypatch):
    """A light a PERSON or another automation switched on in an empty room (never
    in _FOLLOW_LIT) is NOT re-darkened by the continuous sweep — it does not fight
    deliberate control. (The depart sweep still turns it off once on a real exit.)"""
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"kitchen": "clear"})
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.kitchen"]})
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    # _FOLLOW_LIT empty → this on-light was not lit by JARVIS.
    hass = _Hass({"light.kitchen": _St("on")})
    store = pf._fresh_tally()
    assert await pf._sweep_clear_rooms(hass, {}, store, "ENFORCE") == 0
    assert calls["exec"] == []


async def test_sweep_clear_rooms_skips_occupied_and_camera_present(pf, pres, monkeypatch):
    """Never darken an occupied room; and never darken while the fused model sees a
    person the occupancy sensor missed — vacate_plan is None then, so a camera-seen
    occupant is not left in the dark and the lights can't flicker."""
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    status = {"v": {"kitchen": "occupied"}}
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: dict(status["v"]))
    vacant = {"v": True}
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.kitchen"]}
                        if vacant["v"] else None)   # None models _room_is_vacant False
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    pf._FOLLOW_LIT.add("light.kitchen")
    hass = _Hass({"light.kitchen": _St("on")})
    store = pf._fresh_tally()
    assert await pf._sweep_clear_rooms(hass, {}, store, "ENFORCE") == 0   # occupied → skip
    # Sensor clears but the camera still sees someone → vacate_plan None → still hold.
    status["v"] = {"kitchen": "clear"}
    vacant["v"] = False
    assert await pf._sweep_clear_rooms(hass, {}, store, "ENFORCE") == 0
    assert calls["exec"] == [] and "light.kitchen" in pf._FOLLOW_LIT


async def test_sweep_prunes_owner_toggled_light(pf, pres, monkeypatch):
    """A JARVIS-lit light the owner switched OFF (now off) drops out of scope, so
    if they switch it back ON in an empty room the sweep leaves it alone."""
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"kitchen": "clear"})
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.kitchen"]})
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    pf._FOLLOW_LIT.add("light.kitchen")
    # Owner has turned it off → pruned; a later on is theirs, not JARVIS's.
    off = _Hass({"light.kitchen": _St("off")})
    assert await pf._sweep_clear_rooms(off, {}, pf._fresh_tally(), "ENFORCE") == 0
    assert "light.kitchen" not in pf._FOLLOW_LIT
    on = _Hass({"light.kitchen": _St("on")})
    assert await pf._sweep_clear_rooms(on, {}, pf._fresh_tally(), "ENFORCE") == 0
    assert calls["exec"] == []


async def test_sweep_keeps_jarvis_lit_light_when_turn_off_fails(pf, pres, monkeypatch):
    """A turn-off the actuator reports FAILED/blocked must NOT drop the light from
    _FOLLOW_LIT — otherwise it is stranded ON and out of scope, never retried (Sam:
    lights still on under enforce). It stays in scope and is darkened on a later tick
    once the actuator confirms the off."""
    import jc
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    result = {"ok": False}

    async def _ex(hass, **k):
        calls["exec"].append(k)
        return (result["ok"], "ok" if result["ok"] else "blocked")

    monkeypatch.setattr(jc.actuation, "execute_actuator", _ex)
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"kitchen": "clear"})
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.kitchen"]}
                        if room == "kitchen" else None)
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    pf._FOLLOW_LIT.add("light.kitchen")                      # JARVIS lit it
    hass = _Hass({"light.kitchen": _St("on")})
    store = pf._fresh_tally()
    # Turn-off fails → nothing counted, light kept in scope, but it DID try.
    assert await pf._sweep_clear_rooms(hass, {}, store, "ENFORCE") == 0
    assert store["light_offs"] == 0
    assert "light.kitchen" in pf._FOLLOW_LIT
    assert len(calls["exec"]) == 1
    # Next tick the actuator confirms the off → darkened and dropped from scope.
    result["ok"] = True
    assert await pf._sweep_clear_rooms(hass, {}, store, "ENFORCE") == 1
    assert store["light_offs"] == 1
    assert "light.kitchen" not in pf._FOLLOW_LIT


async def test_vacate_sweep_keeps_room_queued_when_turn_off_fails(pf, pres, monkeypatch):
    """The edge/departure sweep must keep a room queued in _PENDING_VACATE when the
    turn-off fails (retry), not pop it on an unconfirmed call."""
    import jc
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    result = {"ok": False}

    async def _ex(hass, **k):
        calls["exec"].append(k)
        return (result["ok"], "ok" if result["ok"] else "blocked")

    monkeypatch.setattr(jc.actuation, "execute_actuator", _ex)
    monkeypatch.setattr(pf, "vacate_plan",
                        lambda hass, loc, room: {"room": room, "targets": ["light.den"]}
                        if room == "den" else None)
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    pf._PENDING_VACATE["den"] = {"room": "den", "person": "Sam", "ts": 1e12}
    hass = _Hass({"light.den": _St("on")})
    store = pf._fresh_tally()
    assert await pf._run_vacate_sweep(hass, {}, store, "ENFORCE") == 0
    assert store["light_offs"] == 0
    assert "den" in pf._PENDING_VACATE                      # still queued → will retry
    result["ok"] = True
    assert await pf._run_vacate_sweep(hass, {}, store, "ENFORCE") == 1
    assert "den" not in pf._PENDING_VACATE


async def test_run_redarkens_room_jarvis_keeps_relighting(pf, pres, ar, monkeypatch):
    """The coordinator's concern: when JARVIS itself re-lights a room (its light
    was never swept once-and-left-on), the sweep turns it off AGAIN every time the
    room empties. Light-follow lights the kitchen, it empties → darkened; JARVIS
    re-lights it, it empties again → darkened again (not left on)."""
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"kitchen": "clear"})
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: True)
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.kitchen"] if room == "kitchen" else [])
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)

    # JARVIS lights the kitchen (a move INTO it), then the room reads clear+vacant.
    lit = {"v": True}
    monkeypatch.setattr(pf, "light_follow_plan",
                        lambda hass, room: {"room": "kitchen", "targets": ["light.kitchen"]}
                        if lit["v"] else None)
    monkeypatch.setattr(pres, "room_transitions",
                        lambda loc, store=None: [{"person": "Sam", "from": "den", "to": "kitchen"}]
                        if lit["v"] else [])
    hass = _Hass({"light.kitchen": _St("on")})
    assert await pf.run(hass) == 2            # light-follow on + sweep off
    offs = [c for c in calls["exec"] if c["service"] == "turn_off"]
    assert len(offs) == 1 and offs[0]["data"]["entity_id"] == ["light.kitchen"]

    # JARVIS re-lights it on a fresh entry; it empties again → darkened AGAIN.
    calls["exec"].clear()
    assert await pf.run(hass) == 2
    offs = [c for c in calls["exec"] if c["service"] == "turn_off"]
    assert len(offs) == 1                     # not left on the second time either


# ── the JARVIS-lit set survives a restart (Sam: "doesn't remember after reboot") ─

def test_follow_lit_persist_load_roundtrip(pf, monkeypatch, tmp_path):
    path = str(tmp_path / "follow_lit.json")
    monkeypatch.setattr(pf, "_follow_lit_path", lambda hass=None: path)
    assert pf._follow_lit_load(None) is None             # no file yet → bootstrap signal
    pf._FOLLOW_LIT.update({"light.a", "light.b"})
    pf._follow_lit_persist(None)
    pf._FOLLOW_LIT.clear()
    assert pf._follow_lit_load(None) == {"light.a", "light.b"}


async def test_run_darkens_jarvis_lit_light_after_restart(pf, pres, ar, monkeypatch, tmp_path):
    """Sam's report: a light JARVIS lit BEFORE a restart is darkened in a now-empty
    room, because the JARVIS-lit set is persisted and restored on the next boot —
    there is no transition and no occupied→clear edge to rely on."""
    path = str(tmp_path / "follow_lit.json")
    monkeypatch.setattr(pf, "_follow_lit_path", lambda hass=None: path)
    calls = _fakes(monkeypatch, pres, txns=[], residents={"Sam"})
    # Before the restart: JARVIS lit the kitchen, and it was persisted.
    pf._FOLLOW_LIT.add("light.kitchen")
    pf._follow_lit_persist(None)
    # The restart: a fresh process — the in-memory set is empty and unloaded.
    pf._FOLLOW_LIT.clear()
    pf._FOLLOW_LIT_SAVED.clear()
    pf._FOLLOW_LIT_LOADED = False

    monkeypatch.setattr(pf, "follow_plan", lambda *a: None)
    monkeypatch.setattr(pf, "light_follow_plan", lambda hass, room: None)
    monkeypatch.setattr(pf, "home_off_plan", lambda hass: None)
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"kitchen": "clear"})
    monkeypatch.setattr(pf, "_room_is_vacant", lambda hass, loc, room: True)
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.kitchen"] if room == "kitchen" else [])
    monkeypatch.setattr(pf, "PRESENCE_FOLLOW_ENFORCE", True)
    hass = _HassX({"light.kitchen": _St("on")})
    assert await pf.run(hass) == 1                        # restored set → sweep darkens it
    offs = [c for c in calls["exec"] if c["service"] == "turn_off"]
    assert len(offs) == 1 and offs[0]["data"]["entity_id"] == ["light.kitchen"]


async def test_restore_bootstraps_lit_empty_rooms_when_no_record(pf, pres, ar, monkeypatch, tmp_path):
    """First boot after updating from a version without the record (no file yet):
    adopt the follow-lights that are ON in an affirmatively-clear room so they are
    darkened too, not left on forever. An occupied room is not adopted."""
    path = str(tmp_path / "follow_lit.json")
    monkeypatch.setattr(pf, "_follow_lit_path", lambda hass=None: path)
    monkeypatch.setattr(pres, "presence_room_status",
                        lambda hass: {"kitchen": "clear", "den": "occupied"})
    monkeypatch.setattr(ar, "lights_in_room", lambda hass, room:
                        {"kitchen": ["light.kitchen"], "den": ["light.den"]}.get(room, []))
    hass = _HassX({"light.kitchen": _St("on"), "light.den": _St("on")})
    await pf._restore_follow_lit(hass)
    assert pf._FOLLOW_LIT == {"light.kitchen"}            # clear+lit adopted; occupied not
    assert pf._follow_lit_load(None) == {"light.kitchen"}  # and persisted from now on


async def test_restore_prefers_saved_record_over_bootstrap(pf, pres, ar, monkeypatch, tmp_path):
    """When a record already exists it is restored verbatim — NOT re-bootstrapped —
    so a light a person left on in an empty room after a normal restart is left
    alone (only what JARVIS actually lit is remembered)."""
    path = str(tmp_path / "follow_lit.json")
    monkeypatch.setattr(pf, "_follow_lit_path", lambda hass=None: path)
    pf._FOLLOW_LIT.add("light.hall")           # JARVIS lit the hall, persisted
    pf._follow_lit_persist(None)
    pf._FOLLOW_LIT.clear()
    pf._FOLLOW_LIT_LOADED = False
    # The owner's lamp is on in a clear room, but there is a record → no bootstrap.
    monkeypatch.setattr(pres, "presence_room_status", lambda hass: {"study": "clear"})
    monkeypatch.setattr(ar, "lights_in_room",
                        lambda hass, room: ["light.owner_lamp"] if room == "study" else [])
    hass = _HassX({"light.owner_lamp": _St("on")})
    await pf._restore_follow_lit(hass)
    assert pf._FOLLOW_LIT == {"light.hall"}    # restored; owner lamp NOT adopted
