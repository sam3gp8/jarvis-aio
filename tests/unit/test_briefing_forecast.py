"""Briefings include a period-appropriate weather forecast (#679).

Before: _gather_weather reported only the current condition/temperature and (at
most) today's high/low from a legacy forecast attribute — so a taught "briefings
must include the forecast" preference had no forecast in context to state. Now it
fetches daily+hourly via weather.get_forecasts and selects by time of day:
morning/day → today's forecast; evening/night → overnight low + tomorrow.
"""
from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def b(load):
    return load("briefing")


# ── pure helpers ──────────────────────────────────────────────────────────────

def test_pick_briefing_period(b):
    assert b._pick_briefing_period(datetime(2026, 12, 9, 8)) == "morning"
    assert b._pick_briefing_period(datetime(2026, 12, 9, 14)) == "afternoon"
    assert b._pick_briefing_period(datetime(2026, 12, 9, 19)) == "evening"
    assert b._pick_briefing_period(datetime(2026, 12, 9, 23)) == "night"


def test_fmt_forecast_day(b):
    assert b._fmt_forecast_day(None, "today:", "°C") is None
    assert b._fmt_forecast_day({}, "today:", "°C") is None
    # an entry with no usable fields is just a bare label → nothing to say
    assert b._fmt_forecast_day({"foo": "bar"}, "today:", "°C") is None
    assert b._fmt_forecast_day(
        {"condition": "sunny", "temperature": 10, "templow": 2}, "today:", "°C"
    ) == "today: sunny high 10°C, low 2°C"
    assert b._fmt_forecast_day({"temperature": 10}, "today:", "°C") == "today: high 10°C"
    s = b._fmt_forecast_day(
        {"condition": "rain", "temperature": 9, "templow": 3, "precipitation": 4},
        "tomorrow:", "°")
    assert "precipitation 4" in s and "rain" in s


def test_overnight_low_from_hourly(b, monkeypatch):
    monkeypatch.setattr(b.dt_util, "parse_datetime",
                        lambda s: datetime.fromisoformat(s))
    now = datetime(2026, 12, 9, 23, 0, tzinfo=timezone.utc)
    hourly = [
        {"datetime": (now + timedelta(hours=2)).isoformat(), "temperature": 0.5},
        {"datetime": (now + timedelta(hours=6)).isoformat(), "temperature": 3},
        {"datetime": (now + timedelta(hours=20)).isoformat(), "temperature": -9},
    ]
    # -9 is 20h out — outside the 12h overnight window, so the low is 0.5
    assert b._overnight_low_from_hourly(hourly, now) == 0.5


def test_overnight_low_empty(b):
    now = datetime(2026, 12, 9, 23, tzinfo=timezone.utc)
    assert b._overnight_low_from_hourly([], now) is None


# ── the get_forecasts service call ────────────────────────────────────────────

class _Services:
    def __init__(self, by_type=None, raise_exc=None):
        self._by_type = by_type or {}
        self._raise = raise_exc
        self.calls = []

    async def async_call(self, domain, service, data=None, blocking=False, **kw):
        self.calls.append((domain, service, (data or {}).get("type"),
                           blocking, kw.get("return_response")))
        if self._raise:
            raise self._raise
        return self._by_type.get((data or {}).get("type"))


class _Hass:
    def __init__(self, services):
        self.services = services


async def test_async_weather_forecasts_parses_daily_and_hourly(b):
    svc = _Services(by_type={
        "daily": {"weather.home": {"forecast": [
            {"condition": "sunny", "temperature": 10, "templow": 2}]}},
        "hourly": {"weather.home": {"forecast": [
            {"datetime": "2026-12-09T23:00:00+00:00", "temperature": 1}]}},
    })
    daily, hourly = await b._async_weather_forecasts(_Hass(svc), "weather.home")
    assert daily == [{"condition": "sunny", "temperature": 10, "templow": 2}]
    assert hourly == [{"datetime": "2026-12-09T23:00:00+00:00", "temperature": 1}]
    # it asked for both forecast types via the read-only service, blocking + response
    assert ("weather", "get_forecasts", "daily", True, True) in svc.calls
    assert ("weather", "get_forecasts", "hourly", True, True) in svc.calls


async def test_async_weather_forecasts_safe_on_error(b):
    svc = _Services(raise_exc=RuntimeError("service does not support responses"))
    daily, hourly = await b._async_weather_forecasts(_Hass(svc), "weather.home")
    assert daily == [] and hourly == []


# ── _gather_weather period selection ──────────────────────────────────────────

async def test_gather_weather_morning_includes_today(b, fake_hass, monkeypatch):
    fake_hass.states.set("weather.home", "sunny", temperature=5, temperature_unit="°C")
    monkeypatch.setattr(b.dt_util, "now",
                        lambda: datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))

    async def _f(hass, eid):
        return ([{"condition": "sunny", "temperature": 10, "templow": 2}], [])

    monkeypatch.setattr(b, "_async_weather_forecasts", _f)
    out = await b._gather_weather(fake_hass)
    assert "sunny" in out and "currently 5°C" in out
    assert "today:" in out and "high 10°C" in out
    assert "tomorrow:" not in out            # morning doesn't look that far


async def test_gather_weather_night_includes_overnight_and_tomorrow(b, fake_hass, monkeypatch):
    fake_hass.states.set("weather.home", "clear", temperature=6, temperature_unit="°C")
    now = datetime(2026, 12, 9, 23, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(b.dt_util, "now", lambda: now)
    monkeypatch.setattr(b.dt_util, "parse_datetime",
                        lambda s: datetime.fromisoformat(s))
    daily = [{"condition": "clear", "temperature": 10, "templow": 2},
             {"condition": "rainy", "temperature": 8, "templow": 1}]
    hourly = [{"datetime": (now + timedelta(hours=2)).isoformat(), "temperature": 0.5},
              {"datetime": (now + timedelta(hours=20)).isoformat(), "temperature": -9}]

    async def _f(hass, eid):
        return (daily, hourly)

    monkeypatch.setattr(b, "_async_weather_forecasts", _f)
    out = await b._gather_weather(fake_hass)
    assert "overnight low about 0.5°C" in out
    assert "tomorrow:" in out and "rainy" in out


async def test_gather_weather_legacy_attribute_fallback(b, fake_hass, monkeypatch):
    # when get_forecasts yields nothing, fall back to the legacy forecast attribute
    fake_hass.states.set("weather.home", "cloudy", temperature=19, temperature_unit="°C",
                         forecast=[{"temperature": 23, "templow": 15}])
    monkeypatch.setattr(b.dt_util, "now",
                        lambda: datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))

    async def _f(hass, eid):
        return ([], [])            # service unavailable / empty

    monkeypatch.setattr(b, "_async_weather_forecasts", _f)
    out = await b._gather_weather(fake_hass)
    assert "cloudy" in out and "currently 19°C" in out
    assert "high 23°C, low 15°C" in out


async def test_gather_weather_no_entity_returns_empty(b, fake_hass):
    assert await b._gather_weather(fake_hass) == ""
