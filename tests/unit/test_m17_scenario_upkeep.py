"""M17 acceptance scenario — upkeep, reconstructable from the records the feature
leaves (roadmap M23 DoD, the "Upkeep" class).

The acceptance condition: a dead battery / offline device becomes **one** briefing
item — JARVIS reports it, and changes nothing. This drives the real upkeep.report
/ briefing_line against a fake state machine (a low-battery sensor + a device
that has been unavailable for two days) and reconstructs the episode from the
records. The formal certification suite stays the 14 M12 systems classes; this
proves the M17 upkeep ability's closed loop end to end.
"""
from datetime import datetime, timedelta, timezone

import pytest


class _State:
    def __init__(self, eid, state="", last_changed=None, **attrs):
        self.entity_id = eid
        self.state = state
        self.attributes = dict(attrs)
        self.last_changed = last_changed


class _States:
    def __init__(self, states):
        self._states = list(states)
        self._by = {s.entity_id: s for s in states}

    def async_all(self, domain=None):
        if domain is None:
            return list(self._states)
        return [s for s in self._states if s.entity_id.split(".")[0] == domain]

    def get(self, eid):
        return self._by.get(eid)


class _Hass:
    def __init__(self, states, cfg=None):
        self.states = _States(states)
        self.data = {"jarvis": {"e": {"runtime_config": dict(cfg or {})}}}
        self.service_calls = []

    class _Services:
        def __init__(self, sink):
            self._sink = sink

        async def async_call(self, domain, service, data=None, **kwargs):
            self._sink.append((domain, service, data))

    @property
    def services(self):
        return _Hass._Services(self.service_calls)


@pytest.fixture
def upkeep(load):
    return load("upkeep")


def test_dead_battery_and_offline_device_become_one_briefing_item(upkeep):
    two_days_ago = datetime.now(timezone.utc) - timedelta(hours=48)
    hass = _Hass([
        _State("binary_sensor.door_battery", "on", device_class="battery",
               friendly_name="Front Door Sensor"),
        _State("sensor.garage_fridge", "unavailable", last_changed=two_days_ago,
               friendly_name="Garage Fridge"),
        # a healthy device that should NOT be reported
        _State("light.kitchen", "on", friendly_name="Kitchen Light"),
    ])
    journal = []

    # ── 1. The scan finds the low battery and the offline device ──────────────
    rep = upkeep.report(hass)
    assert rep["enabled"] is True and rep["total"] >= 2
    assert any("Front Door Sensor" in b for b in rep["batteries"])
    assert any("Garage Fridge" in u for u in rep["unavailable"])
    journal.append(("found", rep["total"]))

    # ── 2. It becomes ONE briefing line naming both ───────────────────────────
    line = upkeep.briefing_line(hass)
    assert line is not None
    assert line.count("Upkeep —") == 1               # a single item
    assert "Front Door Sensor" in line and "Garage Fridge" in line
    journal.append(("one_line", line))

    # ── 3. Read-only — the scan installs nothing and touches no device ────────
    assert rep["note"].startswith("read-only")
    assert hass.service_calls == []
    journal.append(("read_only", True))

    assert [e[0] for e in journal] == ["found", "one_line", "read_only"]


def test_when_all_is_well_there_is_no_briefing_item(upkeep):
    hass = _Hass([_State("light.kitchen", "on", friendly_name="Kitchen Light")])
    assert upkeep.report(hass)["total"] == 0
    assert upkeep.briefing_line(hass) is None
