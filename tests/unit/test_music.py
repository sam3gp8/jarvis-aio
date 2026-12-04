"""#593: native Music Assistant playback + deterministic speaker routing.

Covers the engine behind the ``play_music`` tool — the model supplies only the
query (and optionally a room/speaker *name*); ``music.play`` resolves the target
Music Assistant player and never lets the model guess entity ids.
"""
import asyncio
import sys
import types

import pytest

from fakes import FakeStates


# ── fakes for the HA registries music.py reads ────────────────────────────────

class _Ent:
    def __init__(self, entity_id, platform="music_assistant", area_id=None,
                 device_id=None, disabled=False, config_entry_id="cfg1"):
        self.entity_id = entity_id
        self.domain = entity_id.split(".", 1)[0]
        self.platform = platform
        self.area_id = area_id
        self.device_id = device_id
        self.disabled = disabled
        self.config_entry_id = config_entry_id


class _EntReg:
    def __init__(self, ents):
        self.entities = {e.entity_id: e for e in ents}

    def async_get(self, entity_id):
        return self.entities.get(entity_id)


class _Area:
    def __init__(self, id, name):
        self.id = id
        self.name = name


class _AreaReg:
    def __init__(self, areas):
        self._areas = areas
        self.areas = {a.id: a for a in areas}

    def async_get_area(self, area_id):
        return self.areas.get(area_id)


class _Dev:
    def __init__(self, area_id=None):
        self.area_id = area_id


class _DevReg:
    def __init__(self, devices):
        self._d = devices  # device_id -> _Dev

    def async_get(self, device_id):
        return self._d.get(device_id)


class _Services:
    """Records calls; models has_service, a play_media that fails on a plain
    (unresolved) name, and a scriptable search response."""

    def __init__(self):
        self.calls = []
        self._has = set()
        self.fail_plain_name = False
        self.search_response = None

    def register(self, domain, service):
        self._has.add((domain, service))

    def has_service(self, domain, service):
        return (domain, service) in self._has

    async def async_call(self, domain, service, data=None, blocking=False,
                         return_response=False):
        d = dict(data or {})
        self.calls.append((domain, service, d))
        if (domain, service) == ("music_assistant", "play_media"):
            if self.fail_plain_name and "://" not in str(d.get("media_id", "")):
                raise RuntimeError("MediaNotFoundError")
            return None
        if (domain, service) == ("music_assistant", "search"):
            return self.search_response if return_response else None
        return None


class _Hass:
    def __init__(self):
        self.states = FakeStates()
        self.services = _Services()


def _setup(monkeypatch, *, ents=(), areas=(), devices=None):
    """Install registry fakes and return a hass whose registries resolve to
    them. music.py reads a registry via ``from homeassistant.helpers import
    <reg>``, i.e. the ``helpers`` package *attribute* — which, after other
    tests run, can be a different object than the ``sys.modules`` entry. Patch
    async_get on the exact object the import resolves to (and keep sys.modules
    aligned), so the stub applies no matter the suite order."""
    helpers = sys.modules["homeassistant.helpers"]
    regs = {
        "entity_registry": _EntReg(list(ents)),
        "area_registry": _AreaReg(list(areas)),
        "device_registry": _DevReg(dict(devices or {})),
    }
    for attr, reg in regs.items():
        mod = getattr(helpers, attr)
        monkeypatch.setattr(mod, "async_get", lambda hass, _r=reg: _r,
                            raising=False)
        monkeypatch.setitem(sys.modules, "homeassistant.helpers." + attr, mod)
    hass = _Hass()
    hass.services.register("music_assistant", "play_media")
    return hass


@pytest.fixture
def music(load):
    return load("music")


def _run(coro):
    return asyncio.run(coro)


def _last_play(hass):
    """The data dict of the last music_assistant.play_media call."""
    plays = [d for (dom, svc, d) in hass.services.calls
             if (dom, svc) == ("music_assistant", "play_media")]
    return plays[-1] if plays else None


# ── guards ────────────────────────────────────────────────────────────────────

def test_no_integration(music, monkeypatch):
    hass = _setup(monkeypatch, ents=[])
    hass.services._has.clear()  # play_media not registered
    res = _run(music.play(hass, "Thriller"))
    assert "error" in res and "Music Assistant" in res["error"]


def test_blank_query(music, monkeypatch):
    hass = _setup(monkeypatch, ents=[])
    assert "error" in _run(music.play(hass, "   "))


def test_no_players(music, monkeypatch):
    hass = _setup(monkeypatch, ents=[])  # service present, zero MA players
    res = _run(music.play(hass, "Thriller", caller_device_id="dev.kitchen"))
    assert res == {"error": "No Music Assistant speakers are set up."}


# ── follow-me (the command's own room) ────────────────────────────────────────

def test_follow_me_plays_in_callers_room(music, monkeypatch):
    ents = [
        _Ent("media_player.kitchen_ma", area_id="kitchen"),
        _Ent("media_player.bedroom_ma", area_id="bedroom"),
    ]
    areas = [_Area("kitchen", "Kitchen"), _Area("bedroom", "Bedroom")]
    hass = _setup(monkeypatch, ents=ents, areas=areas,
                  devices={"dev1": _Dev(area_id="kitchen")})
    hass.states.set("media_player.kitchen_ma", "idle", device_class="speaker")
    hass.states.set("media_player.bedroom_ma", "idle", device_class="speaker")
    res = _run(music.play(hass, "Thriller", caller_device_id="dev1"))
    assert res["status"] == "playing"
    assert res["player"] == "media_player.kitchen_ma"
    assert res["room"] == "Kitchen"
    data = _last_play(hass)
    assert data["media_id"] == "Thriller" and data["enqueue"] == "replace"


def test_follow_me_via_satellite_entity(music, monkeypatch):
    ents = [
        _Ent("assist_satellite.kitchen", platform="esphome", area_id="kitchen"),
        _Ent("media_player.kitchen_ma", area_id="kitchen"),
    ]
    areas = [_Area("kitchen", "Kitchen")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.kitchen_ma", "idle", device_class="speaker")
    res = _run(music.play(hass, "Radio 1",
                          caller_satellite_id="assist_satellite.kitchen"))
    assert res["player"] == "media_player.kitchen_ma"


def test_follow_me_room_without_speaker_errors(music, monkeypatch):
    # The caller's room has no MA player; don't blast music elsewhere.
    ents = [_Ent("media_player.bedroom_ma", area_id="bedroom")]
    areas = [_Area("kitchen", "Kitchen"), _Area("bedroom", "Bedroom")]
    hass = _setup(monkeypatch, ents=ents, areas=areas,
                  devices={"dev1": _Dev(area_id="kitchen")})
    hass.states.set("media_player.bedroom_ma", "idle", device_class="speaker")
    res = _run(music.play(hass, "Thriller", caller_device_id="dev1"))
    assert "error" in res and "Kitchen" in res["error"]
    assert _last_play(hass) is None  # nothing played


# ── explicit target: room or speaker name ─────────────────────────────────────

def test_target_room_cross_room(music, monkeypatch):
    ents = [
        _Ent("media_player.kitchen_ma", area_id="kitchen"),
        _Ent("media_player.living_ma", area_id="living"),
    ]
    areas = [_Area("kitchen", "Kitchen"), _Area("living", "Living Room")]
    hass = _setup(monkeypatch, ents=ents, areas=areas,
                  devices={"dev1": _Dev(area_id="kitchen")})
    hass.states.set("media_player.kitchen_ma", "idle", device_class="speaker")
    hass.states.set("media_player.living_ma", "idle", device_class="speaker")
    # Spoken in the kitchen, but asked for the living room.
    res = _run(music.play(hass, "Thriller", target="living room",
                          caller_device_id="dev1"))
    assert res["player"] == "media_player.living_ma"
    assert res["room"] == "Living Room"


def test_target_player_by_name(music, monkeypatch):
    ents = [
        _Ent("media_player.kitchen_ma", area_id="kitchen"),
        _Ent("media_player.patio_box", area_id="patio"),
    ]
    areas = [_Area("kitchen", "Kitchen"), _Area("patio", "Patio")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.kitchen_ma", "idle",
                    friendly_name="Kitchen Speaker", device_class="speaker")
    hass.states.set("media_player.patio_box", "idle",
                    friendly_name="Patio Box", device_class="speaker")
    res = _run(music.play(hass, "Jazz", target="Patio Box"))
    assert res["player"] == "media_player.patio_box"


def test_target_unknown_errors(music, monkeypatch):
    ents = [_Ent("media_player.kitchen_ma", area_id="kitchen")]
    areas = [_Area("kitchen", "Kitchen")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.kitchen_ma", "idle", device_class="speaker")
    res = _run(music.play(hass, "Thriller", target="garage"))
    assert "error" in res and "garage" in res["error"]
    assert _last_play(hass) is None


def test_target_room_without_speaker_errors(music, monkeypatch):
    ents = [_Ent("media_player.kitchen_ma", area_id="kitchen")]
    areas = [_Area("kitchen", "Kitchen"), _Area("garage", "Garage")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.kitchen_ma", "idle", device_class="speaker")
    res = _run(music.play(hass, "Thriller", target="Garage"))
    assert "error" in res and "Garage" in res["error"]


# ── no room context (chat / panel) ────────────────────────────────────────────

def test_chat_single_player_is_unambiguous(music, monkeypatch):
    ents = [_Ent("media_player.house_ma", area_id="living")]
    areas = [_Area("living", "Living Room")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.house_ma", "idle", device_class="speaker")
    res = _run(music.play(hass, "Thriller"))  # no caller context at all
    assert res["player"] == "media_player.house_ma"


def test_chat_multiple_players_ask_which_room(music, monkeypatch):
    ents = [
        _Ent("media_player.kitchen_ma", area_id="kitchen"),
        _Ent("media_player.bedroom_ma", area_id="bedroom"),
    ]
    areas = [_Area("kitchen", "Kitchen"), _Area("bedroom", "Bedroom")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.kitchen_ma", "idle", device_class="speaker")
    hass.states.set("media_player.bedroom_ma", "idle", device_class="speaker")
    res = _run(music.play(hass, "Thriller"))
    assert "error" in res and "Which room" in res["error"]
    assert "Kitchen" in res["error"] and "Bedroom" in res["error"]


# ── player quality: speaker over TV ───────────────────────────────────────────

def test_speaker_preferred_over_tv_in_same_room(music, monkeypatch):
    ents = [
        _Ent("media_player.living_tv", area_id="living"),
        _Ent("media_player.living_sonos", area_id="living"),
    ]
    areas = [_Area("living", "Living Room")]
    hass = _setup(monkeypatch, ents=ents, areas=areas,
                  devices={"dev1": _Dev(area_id="living")})
    hass.states.set("media_player.living_tv", "idle", device_class="tv")
    hass.states.set("media_player.living_sonos", "idle", device_class="speaker")
    res = _run(music.play(hass, "Thriller", caller_device_id="dev1"))
    assert res["player"] == "media_player.living_sonos"


def test_disabled_player_ignored(music, monkeypatch):
    ents = [
        _Ent("media_player.kitchen_ma", area_id="kitchen", disabled=True),
        _Ent("media_player.bedroom_ma", area_id="bedroom"),
    ]
    areas = [_Area("kitchen", "Kitchen"), _Area("bedroom", "Bedroom")]
    hass = _setup(monkeypatch, ents=ents, areas=areas,
                  devices={"dev1": _Dev(area_id="kitchen")})
    hass.states.set("media_player.bedroom_ma", "idle", device_class="speaker")
    # Only the disabled kitchen player is in the caller's room → error, not play.
    res = _run(music.play(hass, "Thriller", caller_device_id="dev1"))
    assert "error" in res


# ── media_type passthrough + search fallback ──────────────────────────────────

def test_media_type_passed_through(music, monkeypatch):
    ents = [_Ent("media_player.house_ma", area_id="living")]
    areas = [_Area("living", "Living Room")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.house_ma", "idle", device_class="speaker")
    _run(music.play(hass, "My Mix", media_type="playlist"))
    assert _last_play(hass)["media_type"] == "playlist"


def test_bad_media_type_dropped(music, monkeypatch):
    ents = [_Ent("media_player.house_ma", area_id="living")]
    areas = [_Area("living", "Living Room")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.house_ma", "idle", device_class="speaker")
    _run(music.play(hass, "X", media_type="song"))  # not a valid enum
    assert "media_type" not in _last_play(hass)


def test_search_fallback_resolves_uri(music, monkeypatch):
    ents = [_Ent("media_player.house_ma", area_id="living",
                 config_entry_id="ma_cfg_7")]
    areas = [_Area("living", "Living Room")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.house_ma", "idle", device_class="speaker")
    hass.services.register("music_assistant", "search")
    hass.services.fail_plain_name = True  # plain name fails, URI succeeds
    hass.services.search_response = {"tracks": [{"uri": "library://track/42"}]}
    res = _run(music.play(hass, "Obscure Local Song"))
    assert res["status"] == "playing"
    assert res["resolved"] == "library://track/42"
    # The search call used the current contract: config_entry_id + name.
    search = [d for (dom, svc, d) in hass.services.calls if svc == "search"][0]
    assert search["config_entry_id"] == "ma_cfg_7"
    assert search["name"] == "Obscure Local Song"
    assert "search_query" not in search
    # Final play_media used the resolved URI.
    assert _last_play(hass)["media_id"] == "library://track/42"


def test_search_fallback_failure_reports_cleanly(music, monkeypatch):
    ents = [_Ent("media_player.house_ma", area_id="living")]
    areas = [_Area("living", "Living Room")]
    hass = _setup(monkeypatch, ents=ents, areas=areas)
    hass.states.set("media_player.house_ma", "idle", device_class="speaker")
    hass.services.register("music_assistant", "search")
    hass.services.fail_plain_name = True
    hass.services.search_response = {"tracks": []}  # nothing found
    res = _run(music.play(hass, "Nonexistent"))
    assert "error" in res and "Nonexistent" in res["error"]


# ── agent dispatch: user_input forwarding (regression guard, #593) ────────────

def test_dispatch_forwards_user_input_to_play_music(load, monkeypatch):
    """_execute_tool must pass user_input to play_music (so follow-me works)
    without breaking the (hass, args) signature other tools use."""
    music_mod = load("music")
    agent = load("agent")
    # Signature-aware: play_music wants user_input; a plain tool doesn't.
    assert agent._tool_wants_user_input(agent._exec_play_music) is True
    assert agent._tool_wants_user_input(agent._exec_calendar_lookup) is False

    seen = {}

    async def _rec(hass, query, *, media_type=None, target=None,
                   caller_satellite_id=None, caller_device_id=None):
        seen.update(query=query, media_type=media_type, target=target,
                    sat=caller_satellite_id, dev=caller_device_id)
        return {"status": "playing", "player": "media_player.x"}

    monkeypatch.setattr(music_mod, "play", _rec)
    ui = types.SimpleNamespace(device_id="dev9", satellite_id="sat9",
                               text="play jazz on the patio")
    out = _run(agent._execute_tool(
        None, "play_music",
        {"query": "Jazz", "media_type": "track", "target": "patio"}, None, ui))
    assert '"playing"' in out
    assert seen == {"query": "Jazz", "media_type": "track", "target": "patio",
                    "sat": "sat9", "dev": "dev9"}


def test_dispatch_two_arg_tool_still_works(load, monkeypatch):
    """A tool without a user_input parameter is still called with (hass, args)."""
    agent = load("agent")

    async def _plain(hass, args):
        return '{"ok": true}'

    monkeypatch.setitem(agent._TOOL_MAP, "_plain_probe", _plain)
    agent._TOOL_WANTS_USER_INPUT.pop("_plain", None)
    out = _run(agent._execute_tool(None, "_plain_probe", {}, None,
                                   types.SimpleNamespace(device_id="d")))
    assert out == '{"ok": true}'
