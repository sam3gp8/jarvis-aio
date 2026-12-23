"""M17 acceptance scenario — wellness, reconstructable from the records the ladder
leaves (roadmap M23 DoD, the "Wellness" class).

The acceptance condition: a rule fires → a GENTLE in-home check-in is spoken first
→ only on no answer does it reach the OUTSIDE escalation ladder, and the owner's
"I'm fine" stops it. A second condition: when the room sensor is unavailable the
check-in says so honestly (it never fabricates a reading). This drives the real
wellness.async_tick end to end with injected announce/arm seams and a fake state
machine; it never actuates. The formal certification suite stays the 14 M12
systems classes — this proves the M17 wellness ability's closed loop.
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
    def __init__(self, states, cfg):
        self.states = _States(states)
        self.data = {"jarvis": {"e": {"runtime_config": dict(cfg)}}}
        self.service_calls = []

    class _Services:
        def __init__(self, sink):
            self._sink = sink

        async def async_call(self, domain, service, data=None, **kwargs):
            self._sink.append((domain, service, data))

    @property
    def services(self):
        return _Hass._Services(self.service_calls)


# A rule that fires when a room is occupied too long. Suppression is turned OFF so
# the tick does not consult presence (deterministic, no cross-module dependency).
_BASE_CFG = {
    "wellness_enabled": True,
    "wellness_suppress_when_away": False,
    "wellness_suppress_with_guests": False,
    "wellness_response_seconds": 300,
    "wellness_room_limits": {"bathroom": 30},
}


@pytest.fixture
def wellness(load):
    w = load("wellness")
    w.reset()
    return w


async def _run(tick, hass, now, *, spoken, armed):
    return await tick(hass, now=now,
                      announce=lambda text: spoken.append(text),
                      arm=lambda h, alert_key, kind, message: armed.append(
                          (alert_key, kind, message)))


@pytest.mark.asyncio
async def test_gentle_checkin_then_escalate_then_answer_stops_ladder(wellness):
    now = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
    # Someone has been in the bathroom for 40 minutes (limit is 30).
    hass = _Hass([
        _State("binary_sensor.bathroom_occupancy", "on", device_class="occupancy",
               friendly_name="Bathroom Occupancy",
               last_changed=now - timedelta(minutes=40)),
    ], _BASE_CFG)
    journal, spoken, armed = [], [], []

    # ── 1. The rule fires → a GENTLE in-home check-in is spoken, nothing outside ─
    s1 = await _run(wellness.async_tick, hass, now, spoken=spoken, armed=armed)
    assert s1["spoke"] == 1 and s1["escalated"] == 0 and not armed
    assert "bathroom" in spoken[-1].lower() and "are you all right" in spoken[-1].lower()
    journal.append(("gentle_checkin", spoken[-1]))

    # ── 2. Still no answer after the grace window → reach the OUTSIDE ladder ─────
    later = now + timedelta(seconds=301)
    s2 = await _run(wellness.async_tick, hass, later, spoken=spoken, armed=armed)
    assert s2["escalated"] == 1 and len(armed) == 1
    alert_key, kind, msg = armed[0]
    assert kind == "wellness" and "bathroom" in msg.lower()
    # While the check-in is pending, the ladder's ack check keeps it open.
    assert wellness.is_answered(hass, alert_key) is False
    journal.append(("escalated", alert_key))

    # ── 3. The owner answers ("I'm fine") → the check-in clears, ladder stops ────
    assert wellness.answer(hass) == 1
    assert wellness.is_answered(hass, alert_key) is True
    assert wellness.active_checkins() == []
    journal.append(("answered", True))

    # ── Read-only throughout: a care path never actuates a device ───────────────
    assert hass.service_calls == []
    assert [e[0] for e in journal] == ["gentle_checkin", "escalated", "answered"]


@pytest.mark.asyncio
async def test_unavailable_sensor_is_reported_honestly_not_fabricated(wellness):
    now = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
    hass = _Hass([
        _State("binary_sensor.bathroom_occupancy", "unavailable",
               device_class="occupancy", friendly_name="Bathroom Occupancy"),
    ], _BASE_CFG)

    ev = wellness.evaluate_rule(
        hass, {"id": "room:bathroom", "type": "occupied_too_long",
               "area": "bathroom", "minutes": 30}, now=now)
    assert ev["state"] == "dead_sensor"
    assert ev["detail"] == "the bathroom sensor is unavailable"
    assert "can't read the bathroom sensor" in ev["message"]

    spoken, armed = [], []
    s = await _run(wellness.async_tick, hass, now, spoken=spoken, armed=armed)
    # It speaks the honest "I can't tell" check-in; it does NOT claim a reading.
    assert s["spoke"] == 1 and "can't read" in spoken[-1]
    assert hass.service_calls == []
