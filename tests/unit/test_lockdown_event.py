"""Discussion #932 — JARVIS publishes its formal lockdown state to Home Assistant
so automations (and ``binary_sensor.jarvis_lockdown``) can react.

These guard the behaviour that matters regardless of Home Assistant:
  * a genuine engage/lift fires ``jarvis_lockdown_changed`` with the full status;
  * a silent startup adoption (``announce=False``) does NOT fire — so a reboot
    while the alarm is already armed doesn't re-trigger automations;
  * a no-op (engage while already active / lift while inactive) fires nothing;
  * ``lockdown_sensor_view`` maps a status snapshot to the entity's on/off + attrs.
"""
import pytest


@pytest.fixture
def cc(load):
    return load("cognitive_core")


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch, cc):
    monkeypatch.setattr(cc, "LOCKDOWN_STATE_PATH", str(tmp_path / "lockdown.json"))
    yield


def _mgr(cc, fake_hass):
    return cc.LockdownManager(fake_hass, {"honorific": "sir"})


def _changed(fake_hass):
    return [d for (t, d) in fake_hass.bus.fired if t == "jarvis_lockdown_changed"]


async def test_engage_fires_changed_event(cc, fake_hass):
    mgr = _mgr(cc, fake_hass)
    await mgr.engage("alarm armed", auto=True, arm_mode="armed_away")
    fake_hass.close_pending()
    events = _changed(fake_hass)
    assert len(events) == 1
    e = events[0]
    assert e["active"] is True
    assert e["reason"] == "alarm armed"
    assert e["auto"] is True
    assert e["arm_mode"] == "armed_away"


async def test_disengage_fires_changed_event(cc, fake_hass):
    mgr = _mgr(cc, fake_hass)
    await mgr.engage("requested")
    await mgr.disengage("lifted", manual=True)
    fake_hass.close_pending()
    events = _changed(fake_hass)
    assert len(events) == 2
    assert events[0]["active"] is True
    assert events[1]["active"] is False
    assert events[1]["reason"] == ""   # status is cleared on lift


async def test_silent_startup_adopt_does_not_fire(cc, fake_hass):
    """``announce=False`` is startup adoption of an already-armed panel — it must
    not re-fire the event on every reboot (the re-notification class of bug)."""
    mgr = _mgr(cc, fake_hass)
    await mgr.engage("startup", auto=True, announce=False)
    fake_hass.close_pending()
    assert mgr.active is True          # lockdown did engage
    assert _changed(fake_hass) == []   # but nothing was published


async def test_noop_engage_and_lift_fire_nothing(cc, fake_hass):
    mgr = _mgr(cc, fake_hass)
    # lift while inactive → not a transition
    assert await mgr.disengage("noop") is None
    assert _changed(fake_hass) == []
    # engage, then engage again → the second is a no-op
    await mgr.engage("requested")
    fired_once = len(_changed(fake_hass))
    assert fired_once == 1
    assert await mgr.engage("again") is None
    fake_hass.close_pending()
    assert len(_changed(fake_hass)) == fired_once   # no extra event


def test_sensor_view_active(cc):
    view = cc.lockdown_sensor_view({
        "active": True, "reason": "alarm armed", "auto": True,
        "arm_mode": "armed_night", "since": 12.5, "exempt_windows": 2,
    })
    assert view["is_on"] is True
    a = view["attributes"]
    assert a["reason"] == "alarm armed"
    assert a["auto"] is True
    assert a["arm_mode"] == "armed_night"
    assert a["since"] == 12.5
    assert a["exempt_windows"] == 2


def test_sensor_view_inactive_defaults(cc):
    view = cc.lockdown_sensor_view({"active": False})
    assert view["is_on"] is False
    assert view["attributes"]["reason"] == ""
    assert view["attributes"]["auto"] is False
    assert view["attributes"]["exempt_windows"] == 0


def test_sensor_view_reads_live_status_when_none(cc, fake_hass, monkeypatch):
    """With no argument it reads the live lockdown_status()."""
    monkeypatch.setattr(cc, "lockdown_status",
                        lambda: {"active": True, "reason": "live"})
    view = cc.lockdown_sensor_view()
    assert view["is_on"] is True
    assert view["attributes"]["reason"] == "live"
