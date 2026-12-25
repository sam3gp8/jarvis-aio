"""M17 — hazard watch (hazard_watch.py).

Smoke / CO / gas / water sensors drive the hazard lifecycle and arm the
emergency escalation ladder on a confirmed, unacknowledged hazard. Deterministic
and offline. The lifecycle (report) and ladder (arm/disarm) seams are injected,
so no hazard store, no ladder DB and no Home Assistant are needed.
"""
import pytest

from fakes import FakeHass, FakeState


@pytest.fixture
def hw(load):
    return load("hazard_watch")


def _hass(enabled=True):
    h = FakeHass()
    h.data["jarvis"] = {"e": {"runtime_config": {"escalation_enabled": enabled}}}
    return h


def _seams(report_ret=None):
    calls = {"report": [], "arm": [], "disarm": []}

    def report(**kw):
        calls["report"].append(kw)
        return report_ret if report_ret is not None else {}

    def arm(**kw):
        calls["arm"].append(kw)
        return {"armed": True, "id": 1}

    def disarm(**kw):
        calls["disarm"].append(kw)
        return {"disarmed": True}

    return calls, report, arm, disarm


# ── pure helpers ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("dc,hk", [
    ("smoke", "smoke"), ("carbon_monoxide", "co"), ("gas", "gas"),
    ("moisture", "water"), ("SMOKE", "smoke"), ("motion", None), ("", None),
])
def test_hazard_kind_for(hw, dc, hk):
    assert hw.hazard_kind_for(dc) == hk


@pytest.mark.parametrize("s,cls", [
    ("on", "active"), ("detected", "active"), ("wet", "active"),
    ("off", "clear"), ("dry", "clear"), ("normal", "clear"),
    ("unavailable", "unavailable"), ("unknown", "unavailable"),
    ("weird", None),
])
def test_classify_state(hw, s, cls):
    assert hw.classify_state(s) == cls


def test_hazard_message(hw):
    assert "Smoke detected by Kitchen" in hw.hazard_message("smoke", "Kitchen")
    assert "Carbon monoxide detected by Hall" in hw.hazard_message("co", "Hall")
    assert "Water leak detected by Basement" in hw.hazard_message("water", "Basement")


def test_discover_sensors(hw):
    h = FakeHass()
    h.states.set("binary_sensor.kitchen_smoke", "off", device_class="smoke")
    h.states.set("binary_sensor.hall_co", "off", device_class="carbon_monoxide")
    h.states.set("binary_sensor.front_door", "off", device_class="door")
    h.states.set("sensor.temp", "20", device_class="temperature")
    assert hw.discover_sensors(h) == [
        "binary_sensor.hall_co", "binary_sensor.kitchen_smoke"]


# ── observe ───────────────────────────────────────────────────────────────────────

def test_disabled_skips(hw):
    calls, report, arm, disarm = _seams()
    out = hw.observe(_hass(enabled=False), "binary_sensor.kitchen_smoke", "on",
                     "smoke", "Kitchen", report=report, arm=arm, disarm=disarm)
    assert out == {"skip": "disabled"} and calls["arm"] == []


def test_non_safety_skips(hw):
    calls, report, arm, disarm = _seams()
    out = hw.observe(_hass(), "binary_sensor.front_door", "on", "door", "Door",
                     report=report, arm=arm, disarm=disarm)
    assert out == {"skip": "not_safety"}


def test_active_confirmed_arms(hw):
    calls, report, arm, disarm = _seams({"alert_emitted": True, "acknowledged": False})
    out = hw.observe(_hass(), "binary_sensor.kitchen_smoke", "on", "smoke",
                     "Kitchen smoke", report=report, arm=arm, disarm=disarm)
    assert out["armed"] is True and out["hazard"] == "smoke"
    assert calls["report"][0]["active"] is True and calls["report"][0]["critical"] is True
    assert calls["arm"][0]["alert_key"] == "hazard:smoke:binary_sensor.kitchen_smoke"
    assert calls["arm"][0]["kind"] == "hazard"
    assert "Smoke detected" in calls["arm"][0]["message"]


def test_active_deduplicated_does_not_arm(hw):
    # report says no fresh alert (already-open episode) → no arm.
    calls, report, arm, disarm = _seams({"alert_emitted": False, "acknowledged": False})
    out = hw.observe(_hass(), "binary_sensor.kitchen_smoke", "on", "smoke", "K",
                     report=report, arm=arm, disarm=disarm)
    assert out["armed"] is False and calls["arm"] == []


def test_active_but_acknowledged_does_not_arm(hw):
    calls, report, arm, disarm = _seams({"alert_emitted": True, "acknowledged": True})
    out = hw.observe(_hass(), "binary_sensor.hall_co", "detected", "carbon_monoxide",
                     "Hall", report=report, arm=arm, disarm=disarm)
    assert out["armed"] is False and calls["arm"] == []


def test_clear_resolves_and_disarms(hw):
    calls, report, arm, disarm = _seams({"alert_emitted": True})
    out = hw.observe(_hass(), "binary_sensor.basement_leak", "off", "moisture",
                     "Basement", report=report, arm=arm, disarm=disarm)
    assert out["cleared"] is True
    assert calls["report"][0]["active"] is False
    assert calls["disarm"][0]["alert_key"] == "hazard:water:binary_sensor.basement_leak"
    assert calls["disarm"][0]["reason"] == "cleared"


def test_unavailable_reports_degraded_no_arm(hw):
    # A dead sensor is reported (unavailable=True), never escalated.
    calls, report, arm, disarm = _seams({})
    out = hw.observe(_hass(), "binary_sensor.kitchen_smoke", "unavailable", "smoke",
                     "Kitchen", report=report, arm=arm, disarm=disarm)
    assert out["degraded"] is True
    assert calls["report"][0]["unavailable"] is True
    assert calls["arm"] == [] and calls["disarm"] == []


def test_ignored_state_skips(hw):
    calls, report, arm, disarm = _seams()
    out = hw.observe(_hass(), "binary_sensor.kitchen_smoke", "weird", "smoke", "K",
                     report=report, arm=arm, disarm=disarm)
    assert out == {"skip": "ignored_state"} and calls["report"] == []


# ── regression: the real lifecycle wiring (not a fake) ───────────────────────────

def test_default_report_reaches_real_lifecycle_manager(hw, load, tmp_path, monkeypatch):
    """Regression for the dead-ladder bug: the default report seam must reach a
    manager that actually HAS report_reading. The old code called
    hazard_situation._get_manager → a bare SituationManager with no
    report_reading, so every reading raised AttributeError, was swallowed,
    returned {}, and the escalation ladder never armed (every other test faked the
    manager, hiding it). No manager is faked here on purpose; if the accessor ever
    regresses to the bare SituationManager, report_reading raises, _default_report
    returns {}, and these asserts fail."""
    hs = load("hazard_situation")
    monkeypatch.setattr(hs, "config_path_str",
                        lambda *a, **k: str(tmp_path / "situations.db"))
    hs._lifecycle_mgr = None  # force a real build against the temp db
    try:
        res = hw._default_report(_hass(), hk="smoke",
                                 sensor_id="binary_sensor.kitchen_smoke",
                                 active=True, critical=True)
        assert res.get("alert_emitted") is True   # a fresh critical reading emits
        assert res.get("state")                    # a real situation state ran
        assert res.get("episode_id")
    finally:
        hs._lifecycle_mgr = None  # don't leak the temp manager to other tests


async def test_startup_sweep_feeds_already_active_sensor(hw, monkeypatch):
    """Regression: a hazard sensor already 'on' at setup (e.g. after a restart or a
    JARVIS update while a hazard is live) fires no state-change edge, so the
    edge-only listener never sees it. async_start must sweep each sensor's current
    state through observe once."""
    h = _hass()
    h.states.set("binary_sensor.kitchen_smoke", "on", device_class="smoke")
    h.states.set("binary_sensor.hall_co", "off", device_class="carbon_monoxide")

    dispatched = []
    monkeypatch.setattr(h, "async_add_executor_job",
                        lambda func, *args: dispatched.append((func, args)))

    watcher = hw.HazardWatcher(h, tracker=lambda sensors, cb: (lambda: None))
    await watcher.async_start()

    swept = {(a[1], a[2]) for (f, a) in dispatched if f is hw.observe}
    assert ("binary_sensor.kitchen_smoke", "on") in swept
