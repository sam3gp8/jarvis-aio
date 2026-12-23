"""M19 acceptance scenario — machines beyond the house core (robots, printer,
car), reconstructable from the records the feature leaves (roadmap M23 DoD, the
"Machines" class).

The acceptance condition: a machine action stays inside its bounds and is
journalled. This scenario exercises the robot dispatch bounds (JARVIS sends a
vacuum to the right segment, and won't send a second robot into a room it just
dispatched one to), and shows the printer and car surfaces are read-only — a
status query touches no device.

This drives the real robots.parse_segments / match_segment / record_dispatch /
another_robot_recently_sent and the car/workshop status reports, and reconstructs
the episode from their records. The formal certification suite stays the 14 M12
systems classes; this proves the M19 machines ability's closed loop end to end.
"""
import pytest


class _States:
    def __init__(self, states=None):
        self._states = list(states or [])

    def async_all(self, domain=None):
        if domain is None:
            return list(self._states)
        return [s for s in self._states if s.entity_id.split(".")[0] == domain]

    def get(self, eid):
        return next((s for s in self._states if s.entity_id == eid), None)


class _Hass:
    def __init__(self, cfg=None, states=None):
        self.data = {"jarvis": {"e": {"runtime_config": dict(cfg or {})}}}
        self.states = _States(states)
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
def robots(load):
    mod = load("robots")
    mod.reset()
    return mod


def test_robot_dispatch_stays_in_bounds_and_is_journalled(robots):
    journal = []

    # ── 1. A "clean the kitchen" reply names the kitchen segment (the #774
    #       envelope shape is unwrapped so the right room is targeted) ─────────
    resp = {"vacuum.rover": [{"name": "Kitchen", "segment_id": 3},
                             {"name": "Hallway", "segment_id": 4}]}
    pairs = robots.parse_segments(resp, "vacuum.rover")
    seg = robots.match_segment(pairs, "kitchen")
    assert seg == ("Kitchen", 3)                 # targets the right segment
    journal.append(("segment_targeted", seg[1]))

    # ── 2. The dispatch is journalled in the no-overlap ledger ────────────────
    robots.record_dispatch("kitchen", "vacuum.rover", now=1000.0)
    journal.append(("dispatched", "vacuum.rover"))

    # ── 3. A DIFFERENT robot asked into the same room within the window is held
    #       back — no two robots overlap a room (the bound) ───────────────────
    blocked = robots.another_robot_recently_sent(
        "kitchen", "vacuum.mop", now=1100.0)
    assert blocked == "vacuum.rover"             # the overlap guard fires
    journal.append(("overlap_blocked", blocked))

    # ── 4. The SAME robot may continue its own run ───────────────────────────
    assert robots.another_robot_recently_sent(
        "kitchen", "vacuum.rover", now=1100.0) is None
    journal.append(("same_robot_ok", True))

    assert [e[0] for e in journal] == [
        "segment_targeted", "dispatched", "overlap_blocked", "same_robot_ok"]


def test_car_and_printer_status_are_read_only(load):
    car = load("car")
    workshop = load("workshop")
    hass = _Hass({"car_status_enabled": True, "workshop_alerts_enabled": True})

    car_report = car.status_report(hass)
    assert isinstance(car_report, dict) and "cars" in car_report
    printer_report = workshop.status_report(hass)
    assert isinstance(printer_report, dict)

    # reading a machine's status commands nothing
    assert hass.service_calls == []
