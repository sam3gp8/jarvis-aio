"""M17 gap 8 — wellness check (wellness.py).

Owner-defined gentle-care rules. A fresh concern speaks a quiet in-home check-in
first; only an *unanswered* check-in escalates via the ladder. Missing/dead
sensors are reported, never read as "all fine". Deterministic and offline; the
announce and arm seams are injected, so no speakers, no ladder DB and no real
Home Assistant are needed.
"""
from datetime import datetime, time as dtime, timedelta

import pytest

from fakes import FakeHass


@pytest.fixture
def w(load):
    return load("wellness")


@pytest.fixture(autouse=True)
def _clean(w):
    """Each test starts with no pending check-ins and no fired windows."""
    w.reset()
    w._done.clear()
    yield
    w.reset()
    w._done.clear()


def _hass(**cfg):
    h = FakeHass()
    h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


def _set_sensor(h, eid, state, *, device_class, friendly_name=None, last_changed=None):
    h.states.set(eid, state, device_class=device_class,
                 friendly_name=friendly_name or eid, last_changed=last_changed)


NOON = datetime(2026, 12, 22, 12, 0, 0)
MORNING_RULE = {"id": "morning", "type": "no_activity_by",
                "time": dtime(hour=10), "since": dtime(hour=0)}


# ── config & rules ────────────────────────────────────────────────────────────

def test_disabled_by_default(w):
    assert w.wellness_enabled(_hass()) is False


def test_enabled_reads_config(w):
    assert w.wellness_enabled(_hass(wellness_enabled=True)) is True


def test_response_seconds_bounded(w):
    assert w.response_seconds(_hass(wellness_response_seconds=5)) == w.MIN_RESPONSE_SECONDS
    assert w.response_seconds(_hass(wellness_response_seconds=99999)) == w.MAX_RESPONSE_SECONDS
    assert w.response_seconds(_hass()) == w.DEFAULT_RESPONSE_SECONDS


def test_suppress_defaults_on(w):
    assert w.suppress_when_away(_hass()) is True
    assert w.suppress_with_guests(_hass()) is True
    assert w.suppress_when_away(_hass(wellness_suppress_when_away=False)) is False


def test_rules_builds_morning_and_room(w):
    h = _hass(wellness_morning_check=True, wellness_morning_time="09:30",
              wellness_room_limits={"bathroom": 90, "garage": 0})
    rules = w.rules(h)
    ids = {r["id"] for r in rules}
    assert "morning" in ids and "room:bathroom" in ids
    assert "room:garage" not in ids          # 0 minutes → dropped
    morning = next(r for r in rules if r["id"] == "morning")
    assert morning["time"] == dtime(hour=9, minute=30)
    bath = next(r for r in rules if r["id"] == "room:bathroom")
    assert bath["minutes"] == 90 and bath["area"] == "bathroom"


def test_rules_empty_when_nothing_configured(w):
    assert w.rules(_hass()) == []


# ── no_activity_by evaluation ──────────────────────────────────────────────────

def test_no_activity_inert_without_sensors(w):
    assert w.evaluate_rule(_hass(), MORNING_RULE, now=NOON)["state"] == "inert"


def test_no_activity_ok_before_time(w):
    h = _hass()
    _set_sensor(h, "binary_sensor.hall", "off", device_class="motion",
                last_changed=datetime(2026, 12, 21, 23, 0))
    early = datetime(2026, 12, 22, 8, 0)
    assert w.evaluate_rule(h, MORNING_RULE, now=early)["state"] == "ok"


def test_no_activity_ok_when_moving_now(w):
    h = _hass()
    _set_sensor(h, "binary_sensor.hall", "on", device_class="motion",
                last_changed=NOON)
    assert w.evaluate_rule(h, MORNING_RULE, now=NOON)["state"] == "ok"


def test_no_activity_ok_when_stirred_in_window(w):
    h = _hass()
    _set_sensor(h, "binary_sensor.hall", "off", device_class="motion",
                last_changed=datetime(2026, 12, 22, 7, 30))  # moved this morning
    assert w.evaluate_rule(h, MORNING_RULE, now=NOON)["state"] == "ok"


def test_no_activity_concern_when_still(w):
    h = _hass()
    _set_sensor(h, "binary_sensor.hall", "off", device_class="motion",
                last_changed=datetime(2026, 12, 21, 22, 0))  # last stirred last night
    ev = w.evaluate_rule(h, MORNING_RULE, now=NOON)
    assert ev["state"] == "concern"
    assert "movement" in ev["message"].lower()


def test_no_activity_cant_tell_when_all_unavailable(w):
    h = _hass()
    _set_sensor(h, "binary_sensor.hall", "unavailable", device_class="motion")
    ev = w.evaluate_rule(h, MORNING_RULE, now=NOON)
    assert ev["state"] == "cant_tell"
    assert "can't tell" in ev["message"].lower()


# ── occupied_too_long evaluation ───────────────────────────────────────────────

def _room_rule(area="bathroom", minutes=90):
    return {"id": f"room:{area}", "type": "occupied_too_long",
            "area": area, "minutes": minutes}


def test_occupied_inert_without_area_sensor(w):
    assert w.evaluate_rule(_hass(), _room_rule(), now=NOON)["state"] == "inert"


def test_occupied_ok_when_recent(w):
    h = _hass()
    _set_sensor(h, "binary_sensor.bath", "on", device_class="occupancy",
                friendly_name="Bathroom Occupancy",
                last_changed=NOON - timedelta(minutes=10))
    assert w.evaluate_rule(h, _room_rule(minutes=90), now=NOON)["state"] == "ok"


def test_occupied_concern_when_too_long(w):
    h = _hass()
    start = NOON - timedelta(minutes=120)
    _set_sensor(h, "binary_sensor.bath", "on", device_class="occupancy",
                friendly_name="Bathroom Occupancy", last_changed=start)
    ev = w.evaluate_rule(h, _room_rule(minutes=90), now=NOON)
    assert ev["state"] == "concern"
    assert ev["episode"] == start.isoformat()
    assert "bathroom" in ev["message"].lower()


def test_occupied_dead_sensor_reported(w):
    h = _hass()
    _set_sensor(h, "binary_sensor.bath", "unavailable", device_class="occupancy",
                friendly_name="Bathroom Occupancy")
    ev = w.evaluate_rule(h, _room_rule(), now=NOON)
    assert ev["state"] == "dead_sensor"
    assert "can't read" in ev["message"].lower()


# ── suppression ────────────────────────────────────────────────────────────────

def test_suppressed_when_away(w, monkeypatch):
    import jc.presence as presence
    monkeypatch.setattr(presence, "everyone_confidently_away", lambda h: True)
    supp, reason = w.suppressed(_hass())
    assert supp is True and reason == "away"


def test_suppressed_with_guest(w, monkeypatch):
    import jc.presence as presence
    monkeypatch.setattr(presence, "everyone_confidently_away", lambda h: False)
    monkeypatch.setattr(presence, "per_person_locations",
                        lambda h: {"unidentified_rooms": ["living room"]})
    supp, reason = w.suppressed(_hass())
    assert supp is True and reason == "guest"


def test_not_suppressed_when_home_alone(w, monkeypatch):
    import jc.presence as presence
    monkeypatch.setattr(presence, "everyone_confidently_away", lambda h: False)
    monkeypatch.setattr(presence, "per_person_locations",
                        lambda h: {"unidentified_rooms": []})
    assert w.suppressed(_hass()) == (False, "")


# ── the tick: gentle first, escalate only on no answer ─────────────────────────

def _seams():
    calls = {"announce": [], "arm": []}

    async def announce(text):
        calls["announce"].append(text)

    def arm(hass, alert_key, kind, message):
        calls["arm"].append({"alert_key": alert_key, "kind": kind, "message": message})

    return calls, announce, arm


def _concern_hass(monkeypatch, w):
    """A home that trips the morning rule, with suppression stubbed off."""
    import jc.presence as presence
    monkeypatch.setattr(presence, "everyone_confidently_away", lambda h: False)
    monkeypatch.setattr(presence, "per_person_locations",
                        lambda h: {"unidentified_rooms": []})
    h = _hass(wellness_enabled=True, wellness_morning_check=True,
              wellness_morning_time="10:00")
    _set_sensor(h, "binary_sensor.hall", "off", device_class="motion",
                last_changed=datetime(2026, 12, 21, 22, 0))
    return h


async def test_tick_noop_when_disabled(w):
    calls, announce, arm = _seams()
    h = _hass(wellness_enabled=False, wellness_morning_check=True)
    out = await w.async_tick(h, now=NOON, announce=announce, arm=arm)
    assert out["spoke"] == 0 and not calls["announce"]


async def test_tick_speaks_on_fresh_concern(w, monkeypatch):
    calls, announce, arm = _seams()
    h = _concern_hass(monkeypatch, w)
    out = await w.async_tick(h, now=NOON, announce=announce, arm=arm)
    assert out["spoke"] == 1
    assert len(calls["announce"]) == 1 and not calls["arm"]
    assert w.active_checkins() and w.active_checkins()[0]["id"] == "morning"


async def test_tick_fires_once_per_window(w, monkeypatch):
    calls, announce, arm = _seams()
    h = _concern_hass(monkeypatch, w)
    await w.async_tick(h, now=NOON, announce=announce, arm=arm)
    # A second tick a minute later (still before the grace deadline) must not
    # re-announce the same morning concern.
    await w.async_tick(h, now=NOON + timedelta(minutes=1), announce=announce, arm=arm)
    assert len(calls["announce"]) == 1


async def test_tick_escalates_when_unanswered(w, monkeypatch):
    calls, announce, arm = _seams()
    h = _concern_hass(monkeypatch, w)  # default grace 300s
    await w.async_tick(h, now=NOON, announce=announce, arm=arm)
    # Past the grace window with no answer → reach the outside ladder, once.
    out = await w.async_tick(h, now=NOON + timedelta(seconds=301),
                             announce=announce, arm=arm)
    assert out["escalated"] == 1
    assert len(calls["arm"]) == 1
    armed = calls["arm"][0]
    assert armed["kind"] == "wellness" and armed["alert_key"] == "wellness:morning"
    # Escalation must not re-arm on the next tick.
    await w.async_tick(h, now=NOON + timedelta(seconds=360),
                       announce=announce, arm=arm)
    assert len(calls["arm"]) == 1


async def test_tick_cleared_by_movement(w, monkeypatch):
    calls, announce, arm = _seams()
    h = _concern_hass(monkeypatch, w)
    await w.async_tick(h, now=NOON, announce=announce, arm=arm)
    assert w.active_checkins()
    # Someone starts moving → the pending check-in clears (answered).
    h.states.set("binary_sensor.hall", "on", device_class="motion",
                 friendly_name="binary_sensor.hall",
                 last_changed=NOON + timedelta(minutes=2))
    out = await w.async_tick(h, now=NOON + timedelta(minutes=2),
                             announce=announce, arm=arm)
    assert out["cleared"] == 1 and not w.active_checkins()


async def test_tick_suppressed_clears_pending(w, monkeypatch):
    calls, announce, arm = _seams()
    h = _concern_hass(monkeypatch, w)
    await w.async_tick(h, now=NOON, announce=announce, arm=arm)
    assert w.active_checkins()
    # Everyone leaves → wellness holds and lets go of the pending concern.
    import jc.presence as presence
    monkeypatch.setattr(presence, "everyone_confidently_away", lambda h: True)
    out = await w.async_tick(h, now=NOON + timedelta(minutes=1),
                             announce=announce, arm=arm)
    assert out["suppressed"] is True and not w.active_checkins()


# ── answering / ladder ack contract ────────────────────────────────────────────

def test_is_answered_contract(w):
    # No pending → answered (nothing of ours holds the ladder open).
    assert w.is_answered(_hass(), "wellness:morning") is True
    w._CHECKINS["morning"] = {"alert_key": "wellness:morning", "escalated": True}
    assert w.is_answered(_hass(), "wellness:morning") is False
    assert w.is_answered(_hass(), "wellness:other") is True


def test_answer_disarms_escalation(w, load, monkeypatch):
    esc = load("escalation")
    resolved = []
    monkeypatch.setattr(esc, "store_resolve",
                        lambda key, reason: resolved.append((key, reason)) or 1)
    w._CHECKINS["morning"] = {"alert_key": "wellness:morning", "escalated": True}
    n = w.answer(_hass())
    assert n == 1 and resolved == [("wellness:morning", "answered")]
    assert not w.active_checkins()


def test_answer_specific_rule(w):
    w._CHECKINS["morning"] = {"alert_key": "wellness:morning", "escalated": False}
    w._CHECKINS["room:bathroom"] = {"alert_key": "wellness:room:bathroom",
                                    "escalated": False}
    assert w.answer(_hass(), "morning") == 1
    ids = {c["id"] for c in w.active_checkins()}
    assert ids == {"room:bathroom"}


def test_escalation_ack_check_delegates_to_wellness(w, load):
    esc = load("escalation")
    # kind "wellness" routes the ladder's ack check back to wellness.is_answered.
    assert esc.default_ack_check(_hass(), "wellness", "wellness:morning") is True
    w._CHECKINS["morning"] = {"alert_key": "wellness:morning", "escalated": True}
    assert esc.default_ack_check(_hass(), "wellness", "wellness:morning") is False
