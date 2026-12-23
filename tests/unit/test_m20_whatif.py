"""M20 gap 15 — household what-if: estimate a thermostat change's energy/comfort
effect from recorded outdoor temperature, as a range with its data window, typed
with M11 claim typing, and never applied.

The estimator core is pure (no Home Assistant, no clock, no recorder): the numeric
series and the numbers are passed in. The HA-facing entry point is exercised with
a fake hass and an injected recorder seam.
"""
from __future__ import annotations

import sys
import time

import pytest


@pytest.fixture
def whatif(load):
    module = load("whatif")
    sys.modules["jc"].__dict__["whatif"] = module
    return module


def _series(n, hours_span, value, *, start=None):
    """n evenly spaced (ts, value) samples spanning `hours_span` hours."""
    start = start if start is not None else (time.time() - hours_span * 3600.0)
    if n == 1:
        return [(start, value)]
    step = (hours_span * 3600.0) / (n - 1)
    return [(start + i * step, value) for i in range(n)]


# ── parse_setback ────────────────────────────────────────────────────────────

def test_parse_setback_phrasings(whatif):
    p = whatif.parse_setback("drop the heat 3 degrees tonight")
    assert p["delta"] == 3 and p["hours"] == 8 and p["direction"] == "lower"

    p = whatif.parse_setback("raise the thermostat by 2 for 4 hours")
    assert p["delta"] == 2 and p["hours"] == 4 and p["direction"] == "raise"

    p = whatif.parse_setback("lower it 1.5°C overnight")
    assert p["delta"] == 1.5 and p["hours"] == 8 and p["direction"] == "lower"

    p = whatif.parse_setback("what about the thermostat?")
    assert p["delta"] is None and p["hours"] is None and p["direction"] == "lower"


# ── estimator core: data gating ───────────────────────────────────────────────

def test_thin_history_is_not_enough_data(whatif):
    res = whatif.estimate_setback(
        outdoor_series=_series(3, 2.0, 5.0), setpoint=21.0, delta=3.0,
        window_hours=8.0, min_history_hours=48)
    assert res["enough_data"] is False
    assert res["reason"] == "thin_history"
    assert "not enough data" in res["message"].lower()


def test_no_history_is_not_enough_data(whatif):
    res = whatif.estimate_setback(
        outdoor_series=[], setpoint=21.0, delta=3.0, window_hours=8.0)
    assert res["enough_data"] is False


# ── estimator core: the estimate ──────────────────────────────────────────────

def test_setback_gives_range_window_and_claim_typing(whatif):
    res = whatif.estimate_setback(
        outdoor_series=_series(50, 49.0, 5.0), setpoint=21.0, delta=3.0,
        window_hours=8.0, min_history_hours=48, unit="°C")
    assert res["enough_data"] is True
    e = res["energy"]
    # a range, ordered, within [0,100], and "less" heating for a setback
    assert 0 <= e["low_pct"] <= e["high_pct"] <= 100
    assert e["low_pct"] < e["high_pct"]            # reheat discount widens it
    assert e["more_or_less"] == "less"
    # comfort: the house settles at the lowered target and returns to the setpoint
    assert res["comfort"]["settles_at"] == 18.0
    assert res["comfort"]["back_to"] == 21.0
    # the data window travels with the answer
    dw = res["data_window"]
    assert dw["samples"] == 50 and dw["hours"] >= 48 and dw["mean_outdoor"] == 5.0
    # M11 claim typing: observation, inference AND prediction all present
    types = {c["claim_type"] for c in res["claims"]}
    assert {"observation", "inference", "prediction"} <= types
    # it NEVER applies — only offers
    assert res["offer"]["apply"] is False


def test_warm_outside_saves_almost_nothing(whatif):
    res = whatif.estimate_setback(
        outdoor_series=_series(50, 49.0, 24.0), setpoint=21.0, delta=3.0,
        window_hours=8.0, min_history_hours=48, unit="°C")
    assert res["enough_data"] is True
    assert res["energy"]["low_pct"] == 0 and res["energy"]["high_pct"] == 0
    assert "setpoint" in res["message"].lower()


def test_raising_the_heat_costs_more(whatif):
    res = whatif.estimate_setback(
        outdoor_series=_series(50, 49.0, 5.0), setpoint=21.0, delta=2.0,
        window_hours=8.0, direction="raise", min_history_hours=48, unit="°C")
    assert res["enough_data"] is True
    assert res["energy"]["more_or_less"] == "more"
    assert res["comfort"]["settles_at"] == 23.0


def test_bad_input_is_rejected(whatif):
    res = whatif.estimate_setback(
        outdoor_series=_series(50, 49.0, 5.0), setpoint=21.0, delta=0.0,
        window_hours=8.0)
    assert res["enough_data"] is False
    assert res["reason"] == "bad_input"


# ── HA-facing entry point (fake hass + injected recorder seam) ─────────────────

class _State:
    def __init__(self, eid, state="", **attrs):
        self.entity_id = eid
        self.state = state
        self.attributes = dict(attrs)


class _States:
    def __init__(self, states):
        self._states = states
        self._by_id = {s.entity_id: s for s in states}

    def async_all(self, domain=None):
        if domain is None:
            return list(self._states)
        return [s for s in self._states if s.entity_id.split(".")[0] == domain]

    def get(self, eid):
        return self._by_id.get(eid)


class _Hass:
    def __init__(self, states, config):
        self.states = _States(states)
        self.data = {"jarvis": {"e": {"runtime_config": dict(config)}}}


def _thermostat_hass(extra_cfg=None):
    cfg = {"whatif_outdoor_entity": ["sensor.outdoor_temp"]}
    cfg.update(extra_cfg or {})
    states = [
        _State("climate.house", "heat", temperature=21.0, current_temperature=20.0,
               temperature_unit="°C", friendly_name="House"),
        _State("sensor.outdoor_temp", "5.0", device_class="temperature",
               friendly_name="Outdoor Temperature"),
    ]
    return _Hass(states, cfg)


async def test_estimate_disabled_returns_off(whatif):
    hass = _thermostat_hass({"whatif_enabled": False})
    res = await whatif.estimate(hass, change="drop the heat 3 tonight")
    assert res.get("enabled") is False


async def test_estimate_happy_path_offers_never_applies(whatif):
    hass = _thermostat_hass()

    async def fake_read(h, eid, hours, *, attr=None):
        assert eid == "sensor.outdoor_temp"
        return _series(50, 49.0, 5.0)

    res = await whatif.estimate(hass, change="drop the heat 3 degrees tonight",
                                read=fake_read)
    assert res["enough_data"] is True
    assert res["thermostat"] == "climate.house"
    assert res["setpoint"] == 21.0
    assert res["unit"] == "°C"
    assert res["offer"]["apply"] is False
    assert res["energy"]["more_or_less"] == "less"


async def test_estimate_needs_delta_when_unparseable(whatif):
    hass = _thermostat_hass()

    async def fake_read(h, eid, hours, *, attr=None):
        return _series(50, 49.0, 5.0)

    res = await whatif.estimate(hass, change="what about the heating?", read=fake_read)
    assert res.get("error") == "need_delta"


async def test_estimate_without_thermostat(whatif):
    hass = _Hass([_State("sensor.outdoor_temp", "5.0", device_class="temperature")],
                 {"whatif_outdoor_entity": ["sensor.outdoor_temp"]})
    res = await whatif.estimate(hass, change="drop the heat 3 tonight", delta_degrees=3)
    assert res.get("error") == "no_thermostat"


async def test_estimate_thin_history_says_not_enough(whatif):
    hass = _thermostat_hass()

    async def fake_read(h, eid, hours, *, attr=None):
        return _series(3, 2.0, 5.0)        # only 2 hours of history

    res = await whatif.estimate(hass, change="drop the heat 3 tonight",
                                delta_degrees=3, read=fake_read)
    assert res["enough_data"] is False
    assert "not enough data" in res["message"].lower()


# ── load-shift: hour parsing ──────────────────────────────────────────────────

def test_parse_hour(whatif):
    assert whatif.parse_hour("2am") == 2
    assert whatif.parse_hour("14:00") == 14
    assert whatif.parse_hour("6 pm") == 18
    assert whatif.parse_hour("midnight") == 0
    assert whatif.parse_hour("noon") == 12
    assert whatif.parse_hour(18) == 18
    assert whatif.parse_hour("") is None
    assert whatif.parse_hour("whenever") is None


# ── load-shift: pure estimator ────────────────────────────────────────────────

def _hourly(busy_hour, busy, quiet_hour, quiet, other=1200.0, n=7, spread=400.0):
    out = {}
    for h in range(24):
        if h == busy_hour:
            m = busy
        elif h == quiet_hour:
            m = quiet
        else:
            m = other
        out[h] = {"mean": m, "n": n, "lo": m - spread, "hi": m + spread}
    return out


def test_load_shift_thin_history_not_enough(whatif):
    res = whatif.estimate_load_shift(
        hourly=_hourly(18, 3000, 2, 500), appliance_watts=1500, from_hour=18,
        to_hour=2, peak_watts=4000, total_span_hours=10.0, total_samples=4,
        min_history_hours=48)
    assert res["enough_data"] is False
    assert res["reason"] == "thin_history"


def test_load_shift_needs_appliance_power(whatif):
    res = whatif.estimate_load_shift(
        hourly=_hourly(18, 3000, 2, 500), appliance_watts=None, from_hour=18,
        to_hour=2, peak_watts=4000, total_span_hours=168.0, total_samples=168)
    assert res["enough_data"] is False
    assert res["reason"] == "no_appliance_power"


def test_load_shift_avoids_peak_with_range_and_claims(whatif):
    res = whatif.estimate_load_shift(
        hourly=_hourly(18, 3000, 2, 500), appliance_watts=1500, from_hour=18,
        to_hour=2, peak_watts=4000, total_span_hours=168.0, total_samples=168,
        min_history_hours=48, appliance_name="the dishwasher")
    assert res["enough_data"] is True
    e = res["energy"]
    # moving into the quiet hour avoids the peak the busy hour would cross
    assert e["over_peak_now"] is True and e["over_peak_shifted"] is False
    # a genuine range on the background-draw drop, ordered
    assert e["draw_drop_w"]["low"] <= e["draw_drop_w"]["high"]
    assert res["data_window"]["samples"] == 168 and res["data_window"]["hours"] >= 48
    assert 2 in res["quietest_hours"]
    types = {c["claim_type"] for c in res["claims"]}
    assert {"observation", "inference", "prediction"} <= types
    assert res["offer"]["apply"] is False


# ── load-shift: HA entry point ────────────────────────────────────────────────

def _week_meter_series(busy_hour=18, busy=3000.0, quiet_hour=2, quiet=500.0,
                       other=1200.0, days=7):
    base = 1_700_000_000  # a fixed epoch; bucketed by UTC hour in the test
    base -= base % 86400  # align to a UTC midnight
    out = []
    for d in range(days):
        for h in range(24):
            w = busy if h == busy_hour else quiet if h == quiet_hour else other
            out.append((base + d * 86400 + h * 3600, w))
    return out


async def test_estimate_shift_happy_path(whatif):
    hass = _thermostat_hass()      # whatif_enabled on; tz falls back to UTC

    async def fake_read(h, eid, hours, *, attr=None):
        assert eid == "sensor.home_power"
        return _week_meter_series()

    res = await whatif.estimate_shift(
        hass, appliance="the dishwasher", from_time="6pm", to_time="2am",
        read=fake_read, meter="sensor.home_power", peak=4000, appliance_power=1500)
    assert res["enough_data"] is True
    assert res["from_hour"] == 18 and res["to_hour"] == 2
    assert res["meter_entity"] == "sensor.home_power"
    assert res["energy"]["over_peak_now"] is True
    assert res["energy"]["over_peak_shifted"] is False
    assert res["offer"]["apply"] is False


async def test_estimate_shift_needs_to_time(whatif):
    hass = _thermostat_hass()

    async def fake_read(h, eid, hours, *, attr=None):
        return _week_meter_series()

    res = await whatif.estimate_shift(
        hass, appliance="the dishwasher", from_time="6pm", to_time=None,
        read=fake_read, meter="sensor.home_power", peak=4000, appliance_power=1500)
    assert res.get("error") == "need_to_time"


async def test_estimate_shift_needs_appliance(whatif):
    hass = _thermostat_hass()
    res = await whatif.estimate_shift(hass, appliance="", to_time="2am")
    assert res.get("error") == "need_appliance"


async def test_estimate_shift_disabled(whatif):
    hass = _thermostat_hass({"whatif_enabled": False})
    res = await whatif.estimate_shift(hass, appliance="dishwasher", to_time="2am",
                                      appliance_power=1500, meter="sensor.home_power")
    assert res.get("enabled") is False


# ── Slice 3: back-tested error bounds (the M20 DoD) ───────────────────────────

def _ramp_series(n, hours_span, lo_val, hi_val):
    """n evenly spaced (ts, value) samples whose value ramps lo_val → hi_val."""
    start = time.time() - hours_span * 3600.0
    step = (hours_span * 3600.0) / (n - 1)
    vstep = (hi_val - lo_val) / (n - 1)
    return [(start + i * step, lo_val + i * vstep) for i in range(n)]


def test_backtest_setback_stable_climate_has_zero_band(whatif):
    # A constant outdoor history: every replayed window matches its own baseline,
    # so the model's error is nil.
    bt = whatif.backtest_setback(outdoor_series=_series(80, 79.0, 5.0), setpoint=21.0,
                                 delta=3.0, window_hours=8.0, direction="lower")
    assert bt["backtested"] is True
    assert bt["windows"] >= 3
    assert bt["band_pct"] == 0 and bt["mae_pct"] == 0


def test_backtest_setback_variable_climate_widens_band(whatif):
    # A ramping outdoor history: the mean before each window differs from the
    # window's own mean, so the replay turns up a real, non-zero error bound.
    bt = whatif.backtest_setback(outdoor_series=_ramp_series(80, 79.0, -5.0, 15.0),
                                 setpoint=21.0, delta=3.0, window_hours=8.0,
                                 direction="lower")
    assert bt["backtested"] is True
    assert bt["windows"] >= 3
    assert bt["band_pct"] > 0
    assert bt["mae_pct"] <= bt["band_pct"]
    assert -bt["band_pct"] <= bt["bias_pct"] <= bt["band_pct"]


def test_backtest_setback_insufficient_history(whatif):
    bt = whatif.backtest_setback(outdoor_series=_series(5, 4.0, 5.0), setpoint=21.0,
                                 delta=3.0, window_hours=8.0, direction="lower")
    assert bt["backtested"] is False
    assert bt["reason"] in ("insufficient_windows", "no_history")


def test_backtest_load_shift_leave_one_out(whatif):
    # Stable days → zero error; a jittered day → a measurable watt band.
    stable = {(2026, 12, d): {18: 3000.0, 2: 500.0} for d in range(1, 6)}
    bt = whatif.backtest_load_shift(daily=stable, from_hour=18, to_hour=2)
    assert bt["backtested"] is True and bt["days"] == 5
    assert bt["band_w"] == 0

    jittered = dict(stable)
    jittered[(2026, 12, 3)] = {18: 2000.0, 2: 900.0}   # a quieter-evening day
    bt2 = whatif.backtest_load_shift(daily=jittered, from_hour=18, to_hour=2)
    assert bt2["backtested"] is True and bt2["band_w"] > 0


def test_backtest_load_shift_insufficient_days(whatif):
    bt = whatif.backtest_load_shift(
        daily={(2026, 12, 1): {18: 3000.0, 2: 500.0}}, from_hour=18, to_hour=2)
    assert bt["backtested"] is False and bt["reason"] == "insufficient_days"


async def test_estimate_attaches_backtest_band(whatif):
    hass = _thermostat_hass()

    async def fake_read(h, eid, hours, *, attr=None):
        return _ramp_series(80, 79.0, -5.0, 15.0)

    res = await whatif.estimate(hass, change="drop the heat 3 degrees tonight",
                                read=fake_read)
    assert res["enough_data"] is True
    bt = res["backtest"]
    assert bt["backtested"] is True and bt["windows"] >= 3
    e = res["energy"]
    # the back-tested band brackets the model band and stays in [0, 100]
    assert e["backtested_low_pct"] <= e["low_pct"]
    assert e["backtested_high_pct"] >= e["high_pct"]
    assert 0 <= e["backtested_low_pct"] <= e["backtested_high_pct"] <= 100
    assert "back-tested" in res["message"].lower()


async def test_estimate_shift_attaches_backtest_band(whatif):
    hass = _thermostat_hass()

    async def fake_read(h, eid, hours, *, attr=None):
        return _week_meter_series()

    res = await whatif.estimate_shift(
        hass, appliance="the dishwasher", from_time="6pm", to_time="2am",
        read=fake_read, meter="sensor.home_power", peak=4000, appliance_power=1500)
    assert res["enough_data"] is True
    bt = res["backtest"]
    assert bt["backtested"] is True and bt["days"] >= 3
    dd = res["energy"]["draw_drop_w"]
    assert dd["backtested_low"] <= dd["low"] and dd["backtested_high"] >= dd["high"]
