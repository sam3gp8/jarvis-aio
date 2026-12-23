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
