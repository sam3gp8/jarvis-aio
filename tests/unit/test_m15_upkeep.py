"""M15 — home upkeep watch (upkeep.py + the briefing line + upkeep_report tool).

A read-only scan of the home: low batteries, devices offline too long, pending
updates, stale backup. It only reports — it never installs or changes anything.
Surfaced as a briefing line (a pull, so a finding shows once per briefing) and
via the upkeep_report agent tool.
"""
from datetime import datetime, timedelta, timezone

import pytest

from fakes import FakeHass


@pytest.fixture
def upkeep(load):
    return load("upkeep")


def _hass(cfg=None):
    h = FakeHass()
    if cfg is not None:
        h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


def _ago(hours):
    return datetime.now(timezone.utc) - timedelta(hours=hours)


# ── enable switch ──────────────────────────────────────────────────────────────

def test_enabled_by_default(upkeep):
    assert upkeep.upkeep_watch_enabled(_hass()) is True


def test_can_be_turned_off(upkeep):
    assert upkeep.upkeep_watch_enabled(_hass({"upkeep_watch": False})) is False


def test_off_report_is_empty(upkeep):
    h = _hass({"upkeep_watch": False})
    h.states.set("sensor.x_battery", "5", device_class="battery")
    rep = upkeep.report(h)
    assert rep["enabled"] is False and rep["total"] == 0 and rep["batteries"] == []


# ── low batteries ───────────────────────────────────────────────────────────────

def test_low_battery_reported(upkeep):
    h = _hass()
    h.states.set("sensor.door_battery", "12", device_class="battery",
                 friendly_name="Front Door")
    out = upkeep.low_batteries(h)
    assert len(out) == 1 and "Front Door" in out[0] and "12%" in out[0]


def test_healthy_battery_not_reported(upkeep):
    h = _hass()
    h.states.set("sensor.door_battery", "80", device_class="battery")
    assert upkeep.low_batteries(h) == []


def test_binary_low_battery_reported(upkeep):
    h = _hass()
    h.states.set("binary_sensor.lock_battery", "on", device_class="battery",
                 friendly_name="Lock")
    out = upkeep.low_batteries(h)
    assert len(out) == 1 and "Lock" in out[0]


def test_battery_threshold_configurable(upkeep):
    h = _hass({"upkeep_battery_threshold": 50})
    h.states.set("sensor.a_battery", "40", device_class="battery")
    assert len(upkeep.low_batteries(h)) == 1          # 40 < 50
    assert upkeep.low_batteries(h, threshold=30) == []  # 40 >= 30


def test_unavailable_battery_skipped(upkeep):
    h = _hass()
    h.states.set("sensor.x_battery", "unavailable", device_class="battery")
    assert upkeep.low_batteries(h) == []


# ── unavailable devices ──────────────────────────────────────────────────────

def test_long_unavailable_reported(upkeep):
    h = _hass()
    h.states.set("sensor.garage", "unavailable", friendly_name="Garage Sensor",
                 last_changed=_ago(30))
    out = upkeep.unavailable_devices(h)   # default 24h threshold
    assert len(out) == 1 and "Garage Sensor" in out[0]


def test_recently_unavailable_not_reported(upkeep):
    h = _hass()
    h.states.set("sensor.garage", "unavailable", last_changed=_ago(2))
    assert upkeep.unavailable_devices(h) == []


def test_available_device_ignored(upkeep):
    h = _hass()
    h.states.set("sensor.garage", "22.5", last_changed=_ago(100))
    assert upkeep.unavailable_devices(h) == []


def test_unavailable_hours_threshold(upkeep):
    h = _hass()
    h.states.set("light.hall", "unavailable", last_changed=_ago(5))
    assert upkeep.unavailable_devices(h, min_hours=3) != []
    assert upkeep.unavailable_devices(h, min_hours=12) == []


# ── pending updates ──────────────────────────────────────────────────────────

def test_pending_update_reported(upkeep):
    h = _hass()
    h.states.set("update.core", "on", friendly_name="Home Assistant Core",
                 installed_version="2026.11.1", latest_version="2026.12.0")
    out = upkeep.pending_updates(h)
    assert len(out) == 1 and "2026.12.0" in out[0]


def test_no_update_not_reported(upkeep):
    h = _hass()
    h.states.set("update.core", "off", latest_version="2026.12.0")
    assert upkeep.pending_updates(h) == []


# ── stale backup ────────────────────────────────────────────────────────────

def test_stale_backup_reported(upkeep):
    h = _hass()
    h.states.set("sensor.backup_last", _ago(24 * 10).isoformat(),
                 device_class="timestamp", friendly_name="Last backup")
    out = upkeep.stale_backups(h)   # default 7 days
    assert len(out) == 1 and "days ago" in out[0]


def test_fresh_backup_not_reported(upkeep):
    h = _hass()
    h.states.set("sensor.backup_last", _ago(24).isoformat(),
                 device_class="timestamp", friendly_name="Last backup")
    assert upkeep.stale_backups(h) == []


def test_non_backup_timestamp_ignored(upkeep):
    h = _hass()
    h.states.set("sensor.sunrise", _ago(24 * 30).isoformat(),
                 device_class="timestamp", friendly_name="Sunrise")
    assert upkeep.stale_backups(h) == []


# ── report + briefing ──────────────────────────────────────────────────────────

def test_report_aggregates(upkeep):
    h = _hass()
    h.states.set("sensor.a_battery", "5", device_class="battery")
    h.states.set("update.core", "on", latest_version="x")
    rep = upkeep.report(h)
    assert rep["enabled"] and rep["total"] == 2
    assert rep["batteries"] and rep["updates"]
    assert "read-only" in rep["note"]


def test_briefing_line_none_when_well(upkeep):
    assert upkeep.briefing_line(_hass()) is None


def test_briefing_line_summarizes(upkeep):
    h = _hass()
    h.states.set("sensor.a_battery", "5", device_class="battery", friendly_name="A")
    line = upkeep.briefing_line(h)
    assert line and line.startswith("Upkeep —") and "Low batteries" in line


def test_briefing_line_is_idempotent(upkeep):
    # A pull: reading twice gives the same single line (shows once per briefing,
    # not once per state change).
    h = _hass()
    h.states.set("sensor.a_battery", "5", device_class="battery")
    assert upkeep.briefing_line(h) == upkeep.briefing_line(h)


def test_spoken_report(upkeep):
    assert "Nothing needs attention" in upkeep.spoken_report(_hass(), "sir")
    h = _hass()
    h.states.set("update.core", "on", latest_version="x")
    assert "Updates pending" in upkeep.spoken_report(h, "sir")


# ── agent tool path ────────────────────────────────────────────────────────────

def test_report_is_json_safe(upkeep):
    import json
    h = _hass()
    h.states.set("sensor.a_battery", "9", device_class="battery")
    json.dumps(upkeep.report(h))   # must not raise
