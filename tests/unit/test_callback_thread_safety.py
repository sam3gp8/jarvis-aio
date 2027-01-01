"""Regression: state-change listeners that only schedule loop work must be
marked ``@callback`` so Home Assistant runs them on the event loop.

A plain ``def`` registered on ``async_track_state_change_event`` is dispatched by
HA to an executor thread; the ``hass.async_create_task`` /
``hass.async_add_executor_job`` inside then runs off-loop and trips HA's
thread-safety guard (HA 2026.x), so the alert/announcement silently never fires.
This is the class of bug PR #841 fixed for the timer/escalation ticks — these
siblings (robot & workshop alerts, hazard watch, camera events, the call
announcer, and the arrival-greeting presence listener) were missed.
"""
import pathlib

from fakes import FakeHass


def _capturing_tracker():
    captured = {}

    def tracker(entities, cb):
        captured["cb"] = cb
        return lambda: None

    return captured, tracker


def _repo_src(relpath: str) -> str:
    return (pathlib.Path(__file__).resolve().parents[2]
            / "custom_components" / "jarvis" / relpath).read_text()


async def test_robot_alert_watcher_cb_is_ha_callback(load):
    robots = load("robots")
    h = FakeHass()
    h.states.set("vacuum.roomba", "docked")
    captured, tracker = _capturing_tracker()
    await robots.RobotAlertWatcher(h, tracker=tracker).async_start()
    assert getattr(captured["cb"], "_hass_callback", False) is True
    h.close_pending()


async def test_workshop_watcher_cb_is_ha_callback(load, monkeypatch):
    workshop = load("workshop")
    monkeypatch.setattr(workshop, "watched_entities", lambda hass: ["sensor.printer_status"])
    h = FakeHass()
    captured, tracker = _capturing_tracker()
    await workshop.WorkshopWatcher(h, tracker=tracker).async_start()
    assert getattr(captured["cb"], "_hass_callback", False) is True
    h.close_pending()


async def test_hazard_watcher_cb_is_ha_callback(load, monkeypatch):
    hazard_watch = load("hazard_watch")
    monkeypatch.setattr(hazard_watch, "discover_sensors", lambda hass: ["binary_sensor.smoke"])
    h = FakeHass()
    captured, tracker = _capturing_tracker()
    await hazard_watch.HazardWatcher(h, tracker=tracker).async_start()
    assert getattr(captured["cb"], "_hass_callback", False) is True
    h.close_pending()


async def test_camera_events_watcher_cb_is_ha_callback(load, monkeypatch):
    camera_events = load("camera_events")
    monkeypatch.setattr(camera_events, "event_entities", lambda hass: ["event.doorbell"])
    h = FakeHass()
    captured, tracker = _capturing_tracker()
    await camera_events.CameraEventsWatcher(h, tracker=tracker).async_start()
    assert getattr(captured["cb"], "_hass_callback", False) is True
    h.close_pending()


def test_call_announcer_listener_is_ha_callback_in_source():
    # The call announcer registers its listener directly via
    # async_track_state_change_event (no tracker seam), so guard the decorator at
    # source: a ringing phone-state sensor must schedule the announcement on the
    # loop, not from an executor thread.
    src = _repo_src("call_announcer.py")
    assert "@callback\n    def _cb(event):" in src
    assert "from homeassistant.core import callback" in src


def test_presence_departed_listener_is_ha_callback_in_source():
    # _presence_departed is a nested listener inside async_setup_entry; guard its
    # decorator at source. Without @callback it runs in an executor thread and
    # notify_queue.schedule_delivery's async_create_task trips the guard.
    src = _repo_src("__init__.py")
    assert "@callback\n    def _presence_departed(event) -> None:" in src


def test_authority_observer_listener_is_ha_callback_in_source():
    # authority_observer registers its state-change listener directly via
    # async_track_state_change_event (no tracker seam), so guard the decorator at
    # source. Without @callback the listener runs in an executor thread and races
    # the loop-thread agent path on the unlocked parity tally, corrupting the
    # certification metric. (Missed in the #862 sweep; same class.)
    src = _repo_src("authority_observer.py")
    assert "@callback\n        def _on_state_change(event) -> None:" in src
    assert "from homeassistant.core import callback" in src


def test_face_roster_is_prewarmed_off_loop():
    # The now-@callback presence listener calls arrival_greeting._is_resident ->
    # face_roster.is_resident -> _load() (a blocking open()+json.load() on first
    # use). Setup must warm it off-loop so that first read never lands on the
    # event loop.
    src = _repo_src("__init__.py")
    assert "face_roster._load()" in src
