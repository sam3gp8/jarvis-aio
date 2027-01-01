"""Routine commute ETA (v9.307.0).

async_predict_commute estimates the drive HOME from a resident's live GPS as
their learned usual-return time approaches — the "leaving work, going home"
case. Home is a lat,lon literal, so NO geocoder is needed; routing goes through
the open-source pipeline (travel.py), with no Google/Waze/HERE. Opt-in, one
alert per person per day, and SILENT when routing is unavailable (never a
fabricated time).
"""
import time

import pytest


@pytest.fixture
def cog(load):
    c = load("cognition")
    c._MODEL.clear()
    c._RECUR_ALERTED.clear()
    yield c
    c._MODEL.clear()
    c._RECUR_ALERTED.clear()


@pytest.fixture
def cfg(cog, load, monkeypatch):
    """commute_travel_enabled ON; every other key falls through to its default."""
    jc = load("jarvis_config")
    conf = {"commute_travel_enabled": True}
    monkeypatch.setattr(jc, "get", lambda k, d=None: conf.get(k, d))
    return conf


def _route(travel, monkeypatch, minutes):
    async def _tm(hass, origin, dest, osrm_url=None, nominatim_url=None,
                  local_only=False):
        return minutes
    monkeypatch.setattr(travel, "travel_minutes", _tm)


def _seed(cog, hass, *, state="not_home", lat=41.0, lon=-74.0, mins_before=30,
          days=10, back_today=False):
    """Seed a resident OUT with a consistent learned usual-return routine
    ``mins_before`` minutes from now. Home is at (40, -75); the person sits far
    from it unless overridden. Returns (now, usual_return_secs)."""
    now = time.time()
    m = cog._secs_since_midnight(now) + mins_before * 60
    e = cog._Entry(now)
    for d in range(days):
        e.return_first.append((d, m))     # zero spread → a rock-solid routine
    if back_today:
        e.pres_return_day = cog._local_day(now)
    cog._MODEL["person.sam"] = e
    hass.states.set("zone.home", "0", latitude=40.0, longitude=-75.0)
    attrs = {"latitude": lat, "longitude": lon} if lat is not None else {}
    hass.states.set("person.sam", state, friendly_name="Sam", **attrs)
    return now, m


async def test_eta_when_out_near_usual_return(cog, cfg, fake_hass, load, monkeypatch):
    now, m = _seed(cog, fake_hass)
    _route(load("travel"), monkeypatch, 25.0)
    preds = await cog.async_predict_commute(fake_hass, now)
    assert len(preds) == 1
    p = preds[0]
    assert p["type"] == "anticipation_commute"
    assert "25" in p["message"]                 # the estimated drive time
    assert cog._hhmm(m) in p["message"]          # the usual arrival time
    assert "Sam" in p["message"]


async def test_silent_when_home(cog, cfg, fake_hass, load, monkeypatch):
    now, _m = _seed(cog, fake_hass, state="home")
    _route(load("travel"), monkeypatch, 25.0)
    assert await cog.async_predict_commute(fake_hass, now) == []


async def test_silent_without_gps(cog, cfg, fake_hass, load, monkeypatch):
    now, _m = _seed(cog, fake_hass, lat=None)    # away, but no coordinates
    travel = load("travel")
    called = {"n": 0}

    async def _tm(*a, **k):
        called["n"] += 1
        return 25.0
    monkeypatch.setattr(travel, "travel_minutes", _tm)
    assert await cog.async_predict_commute(fake_hass, now) == []
    assert called["n"] == 0                       # no routing without a live location


async def test_silent_when_routing_unavailable(cog, cfg, fake_hass, load, monkeypatch):
    now, _m = _seed(cog, fake_hass)
    _route(load("travel"), monkeypatch, None)     # no local route → no fabricated time
    assert await cog.async_predict_commute(fake_hass, now) == []


async def test_disabled_by_default(cog, fake_hass, load, monkeypatch):
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "get", lambda k, d=None: d)   # nothing set → all defaults
    now, _m = _seed(cog, fake_hass)
    _route(load("travel"), monkeypatch, 25.0)
    assert await cog.async_predict_commute(fake_hass, now) == []


async def test_dedup_same_day(cog, cfg, fake_hass, load, monkeypatch):
    now, _m = _seed(cog, fake_hass)
    _route(load("travel"), monkeypatch, 25.0)
    assert len(await cog.async_predict_commute(fake_hass, now)) == 1
    assert await cog.async_predict_commute(fake_hass, now) == []


async def test_silent_outside_window(cog, cfg, fake_hass, load, monkeypatch):
    now, _m = _seed(cog, fake_hass, mins_before=180)   # usual return 3h away
    _route(load("travel"), monkeypatch, 25.0)
    assert await cog.async_predict_commute(fake_hass, now) == []


async def test_already_home_today_skipped(cog, cfg, fake_hass, load, monkeypatch):
    now, _m = _seed(cog, fake_hass, back_today=True)
    _route(load("travel"), monkeypatch, 25.0)
    assert await cog.async_predict_commute(fake_hass, now) == []


async def test_silent_when_basically_home(cog, cfg, fake_hass, load, monkeypatch):
    now, _m = _seed(cog, fake_hass, lat=40.0001, lon=-75.0001)  # ~15 m from home
    _route(load("travel"), monkeypatch, 25.0)
    assert await cog.async_predict_commute(fake_hass, now) == []


async def test_no_routine_no_eta(cog, cfg, fake_hass, load, monkeypatch):
    # Away with GPS but only 3 days of data → no learned routine → nothing.
    now, _m = _seed(cog, fake_hass, days=3)
    _route(load("travel"), monkeypatch, 25.0)
    assert await cog.async_predict_commute(fake_hass, now) == []
