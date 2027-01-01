"""M19 gap 12 (slice 3) — car watch: the read-only status (charge/fuel, lock,
range, charging, open doors/windows, location) and the suggestion-first
pre-conditioning producer.

The status read is deterministic and offline. The pre-conditioning producer is
exercised with the departure origin forced to None (so no routing network call)
and the calendar + helper seams monkeypatched — no real Home Assistant, vehicle,
or model is required.
"""
from __future__ import annotations

import datetime
import sys

import pytest


@pytest.fixture
def car(load):
    module = load("car")
    sys.modules["jc"].__dict__["car"] = module
    module.reset()
    yield module
    module.reset()


class _State:
    def __init__(self, eid, fn=None, state="on", **attrs):
        self.entity_id = eid
        self.state = state
        self.attributes = dict(attrs)
        if fn:
            self.attributes["friendly_name"] = fn


class _States:
    def __init__(self, states):
        self._states = states

    def async_all(self, domain=None):
        if domain is None:
            return list(self._states)
        return [s for s in self._states if s.entity_id.split(".")[0] == domain]

    def get(self, eid):
        for s in self._states:
            if s.entity_id == eid:
                return s
        return None


class _Hass:
    def __init__(self, states=None, config=None):
        self.states = _States(states or [])
        self.data = {"jarvis": {"e": {"runtime_config": dict(config or {})}}}


# ── entity recognition ──────────────────────────────────────────────────────────

def test_is_car_entity(car):
    assert car.is_car_entity("device_tracker.tesla_model_3", "Tesla Model 3")
    assert car.is_car_entity("sensor.my_leaf_battery", "My Leaf Battery")   # brand "leaf"
    assert car.is_car_entity("lock.vehicle_doors", "Vehicle Doors")          # whole word "vehicle"
    # a non-car entity is never a car — and a dangerous prefix ('cargo') must not match
    assert not car.is_car_entity("sensor.living_room_temperature", "Living Room Temperature")
    assert not car.is_car_entity("sensor.cargo_bay_humidity", "Cargo Bay Humidity")


def test_classify_car_field(car):
    assert car.classify_car_field("device_tracker.tesla", "Tesla", "") == "location"
    assert car.classify_car_field("lock.tesla_doors", "Tesla Doors", "lock") == "lock"
    assert car.classify_car_field("climate.tesla", "Tesla", "") == "climate"
    assert car.classify_car_field("sensor.tesla_battery", "Tesla Battery", "battery") == "charge"
    assert car.classify_car_field("sensor.car_fuel_level", "Car Fuel Level", "") == "fuel"
    assert car.classify_car_field("sensor.tesla_range", "Tesla Range", "distance") == "range"
    assert car.classify_car_field("binary_sensor.tesla_charging", "Tesla Charging", "battery_charging") == "charging"
    assert car.classify_car_field("binary_sensor.tesla_door", "Tesla Door", "door") == "door"
    assert car.classify_car_field("binary_sensor.tesla_window", "Tesla Window", "window") == "window"
    assert car.classify_car_field("sensor.tesla_odometer", "Tesla Odometer", "") == "odometer"
    assert car.classify_car_field("switch.tesla_climate", "Tesla Climate", "") == "climate_control"
    assert car.classify_car_field("sensor.tesla_nowt", "Tesla Nowt", "") is None


# ── grouping + status ───────────────────────────────────────────────────────────

def _one_car_states():
    return [
        _State("device_tracker.my_model_3", "My Model 3", state="home"),
        _State("sensor.my_model_3_battery", "My Model 3 Battery", state="82",
               device_class="battery", unit_of_measurement="%"),
        _State("binary_sensor.my_model_3_charging", "My Model 3 Charging",
               state="on", device_class="battery_charging"),
        _State("lock.my_model_3_doors", "My Model 3 Doors", state="locked"),
        _State("binary_sensor.my_model_3_door", "My Model 3 Door", state="off", device_class="door"),
        _State("sensor.my_model_3_range", "My Model 3 Range", state="240",
               device_class="distance", unit_of_measurement="mi"),
        _State("climate.my_model_3", "My Model 3", state="off"),
    ]


def test_cars_groups_one_vehicle_and_reads_status(car):
    hass = _Hass(states=_one_car_states())
    found = car.cars(hass)
    assert len(found) == 1
    c = found[0]
    assert c["name"] == "My Model 3"
    assert c["charge_pct"] == 82.0
    assert c["charging"] is True
    assert c["locked"] is True
    assert c["doors_open"] is False
    assert c["range"] == 240.0
    assert c["location"] == "home"
    assert c["climate"] == "off"


def test_cars_separates_two_vehicles(car):
    states = _one_car_states() + [
        _State("device_tracker.leaf", "Leaf", state="not_home"),
        _State("sensor.leaf_battery", "Leaf Battery", state="55", device_class="battery"),
    ]
    found = car.cars(hass=_Hass(states=states))
    names = {c["name"] for c in found}
    assert "My Model 3" in names
    assert "Leaf" in names
    assert len(found) == 2


def test_home_entities_are_not_mistaken_for_a_car(car):
    # a person's phone tracker, a room lock and a room climate must NOT cluster
    # into a "car": no brand token, and no tracker-plus-two-fields vehicle signature.
    states = [
        _State("device_tracker.sams_phone", "Sam's Phone", state="home"),
        _State("lock.front_door", "Front Door", state="locked"),
        _State("climate.living_room", "Living Room", state="heat"),
    ]
    assert car.cars(_Hass(states=states)) == []


def test_spoken_status(car):
    hass = _Hass(states=_one_car_states())
    c = car.cars(hass)[0]
    line = car.spoken_status(c)
    assert "My Model 3 is" in line
    assert "charged to 82%" in line and "charging" in line
    assert "locked" in line
    assert "at home" in line


def test_climate_is_off(car):
    assert car.climate_is_off({"climate": "off"})
    assert car.climate_is_off({"climate": "unavailable"})
    assert car.climate_is_off({})                     # no climate entity → treat as off
    assert not car.climate_is_off({"climate": "heat"})
    assert not car.climate_is_off({"climate": "cool"})


def test_status_report_filters_by_name(car):
    states = _one_car_states() + [
        _State("device_tracker.leaf", "Leaf", state="not_home"),
        _State("sensor.leaf_battery", "Leaf Battery", state="55", device_class="battery"),
    ]
    rep = car.status_report(_Hass(states=states), name="leaf")
    assert rep["count"] == 1
    assert rep["cars"][0]["name"] == "Leaf"


# ── pre-conditioning suggestion ─────────────────────────────────────────────────

def _events(*, event_in_min=35, location="123 Main St", title="Dentist"):
    """One timed, physically-located calendar event starting event_in_min from now.
    Injected via the producer's seam, so no jc.cognition/comms monkeypatch is
    needed (the test harness rebuilds the jc package per test)."""
    start = datetime.datetime.now() + datetime.timedelta(minutes=event_in_min)
    return [{"start": start, "all_day": False, "location": location, "title": title}]


async def test_precondition_disabled_is_silent(car):
    hass = _Hass(states=[_State("climate.tesla", "Tesla", state="off"),
                         _State("device_tracker.tesla", "Tesla", state="home")])
    # off by default
    out = await car.precondition_suggestion(hass, origin=None, events=_events())
    assert out == []


async def test_precondition_offers_once_in_window(car):
    # origin None → no routing, lead_default (30) used; event in 35 min →
    # leave ~now+5, precondition window opens ~now-5 → fires now.
    hass = _Hass(
        states=[_State("device_tracker.tesla", "Tesla", state="home"),
                _State("climate.tesla", "Tesla", state="off")],
        config={"car_preconditioning_enabled": True})
    out = await car.precondition_suggestion(hass, origin=None, events=_events(event_in_min=35))
    assert len(out) == 1
    o = out[0]
    assert o["type"] == "anticipation_precondition"
    assert o["offer"] is True
    assert "Tesla" in o["message"]
    # once per event per day
    out2 = await car.precondition_suggestion(hass, origin=None, events=_events(event_in_min=35))
    assert out2 == []


async def test_precondition_silent_when_climate_running(car):
    hass = _Hass(
        states=[_State("device_tracker.tesla", "Tesla", state="home"),
                _State("climate.tesla", "Tesla", state="heat")],
        config={"car_preconditioning_enabled": True})
    out = await car.precondition_suggestion(hass, origin=None, events=_events(event_in_min=35))
    assert out == []


async def test_precondition_silent_with_no_car(car):
    hass = _Hass(states=[], config={"car_preconditioning_enabled": True})
    out = await car.precondition_suggestion(hass, origin=None, events=_events(event_in_min=35))
    assert out == []


async def test_precondition_outside_window_is_silent(car):
    # event in 5 hours → well before the pre-departure window → no offer
    hass = _Hass(
        states=[_State("device_tracker.tesla", "Tesla", state="home"),
                _State("climate.tesla", "Tesla", state="off")],
        config={"car_preconditioning_enabled": True})
    out = await car.precondition_suggestion(hass, origin=None, events=_events(event_in_min=300))
    assert out == []
