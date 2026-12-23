"""M19 gap 12 (slice 2) — workshop watch: 3D-printer finish / failure / pause
alerts, the failure camera-check seam, progress normalisation and finish-at-100,
printer/camera discovery, and the briefing progress line.

Every decision under test is deterministic and offline. The one model call (the
look at the print-bed camera on a failure) is reached through an injectable seam,
so no camera, vision provider, or real Home Assistant is required.
"""
from __future__ import annotations

import sys

import pytest


@pytest.fixture
def ws(load):
    module = load("workshop")
    sys.modules["jc"].__dict__["workshop"] = module
    module.reset()
    yield module
    module.reset()


class _State:
    def __init__(self, eid, fn=None, state="idle", **attrs):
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


class _Hass:
    def __init__(self, states=None, config=None):
        self.states = _States(states or [])
        # DOMAIN resolves to "jarvis" from jc.const under the test harness, so the
        # module's real _opt reads this runtime_config.
        self.data = {"jarvis": {"e": {"runtime_config": dict(config or {})}}}


def _enabled(**extra):
    cfg = {"workshop_alerts_enabled": True}
    cfg.update(extra)
    return cfg


# ── state classification ───────────────────────────────────────────────────────

def test_classify_state_across_vendor_vocabularies(ws):
    assert ws.classify_state("Printing") == "printing"
    assert ws.classify_state("running") == "printing"
    assert ws.classify_state("Operational") == "idle"
    assert ws.classify_state("Paused") == "paused"
    assert ws.classify_state("finished") == "done"
    assert ws.classify_state("Complete") == "done"
    assert ws.classify_state("Error") == "failed"
    assert ws.classify_state("cancelled") == "failed"
    assert ws.classify_state("PrintFinished") == "done"      # camelCase split
    assert ws.classify_state("unavailable") == "offline"
    assert ws.classify_state("") == "offline"


def test_classify_state_none_for_unrecognised(ws):
    assert ws.classify_state("banana") is None
    assert ws.classify_state("42") is None


# ── entity recognition ──────────────────────────────────────────────────────────

def test_is_printer_state_entity(ws):
    # OctoPrint: vendor hint + a state word
    assert ws.is_printer_state_entity("sensor.octoprint_current_state", "OctoPrint Current State", "Operational")
    # Bambu: vendor hint + "status"
    assert ws.is_printer_state_entity("sensor.x1c_print_status", "X1C Print Status", "idle")
    # vendor hint + no state word but the value names a phase
    assert ws.is_printer_state_entity("sensor.prusa", "Prusa", "Printing")
    # a printer temperature sensor is NOT a state entity (no state word, value not a phase)
    assert not ws.is_printer_state_entity("sensor.bambu_nozzle_temperature", "Bambu Nozzle Temperature", "210")
    # a non-printer sensor is never a state entity
    assert not ws.is_printer_state_entity("sensor.living_room_temperature", "Living Room Temperature", "Printing")


def test_is_printer_progress_entity(ws):
    assert ws.is_printer_progress_entity("sensor.octoprint_job_percentage", "OctoPrint Job Percentage")
    assert ws.is_printer_progress_entity("sensor.x1c_print_progress", "X1C Print Progress")
    assert not ws.is_printer_progress_entity("sensor.x1c_print_status", "X1C Print Status")
    assert not ws.is_printer_progress_entity("sensor.kitchen_humidity", "Kitchen Humidity")


# ── progress normalisation ──────────────────────────────────────────────────────

def test_progress_pct(ws):
    assert ws.progress_pct("100") == 100.0
    assert ws.progress_pct("55.5") == 55.5
    assert ws.progress_pct("73%") == 73.0
    assert ws.progress_pct("0.6") == 60.0                 # 0–1 fraction scaled up
    assert ws.progress_pct("0.6", unit="%") == 0.6        # explicit % stays
    assert ws.progress_pct("150") == 100.0                # clamped
    assert ws.progress_pct("-3") == 0.0                   # clamped
    assert ws.progress_pct("n/a") is None


def test_printer_name_strips_trailing_hint(ws):
    assert ws.printer_name("sensor.x1c_print_status", "X1C Print Status") == "X1C Print"
    assert ws.printer_name("sensor.x1c_print_progress", "X1C Print Progress") == "X1C Print"
    assert ws.printer_name("sensor.prusa", "Prusa") == "Prusa"


# ── observe_state: finish / failure / pause edges ───────────────────────────────

async def test_observe_state_failure_runs_camera_check(ws):
    spoken = []
    hass = _Hass(config=_enabled(workshop_printer_camera="camera.bed"))
    res = await ws.observe_state(
        hass, "sensor.x1c_print_status", "Error", "printing",
        friendly_name="X1C Print Status", now=1000.0,
        announce=lambda t: spoken.append(t),
        camera_check=lambda cam: f"[{cam}] a tangle of filament on the bed.")
    assert res["alert"] == "failure"
    assert "reports a print failure" in res["message"]
    assert "[camera.bed]" in res["message"]          # the visual was appended
    assert spoken and "[camera.bed]" in spoken[0]


async def test_observe_state_failure_without_camera_check(ws, monkeypatch):
    spoken = []
    monkeypatch.setattr(ws, "camera_check_enabled", lambda h: False)
    hass = _Hass(config=_enabled())
    res = await ws.observe_state(
        hass, "sensor.prusa", "fault", "printing", friendly_name="Prusa",
        now=1000.0, announce=lambda t: spoken.append(t),
        camera_check=lambda cam: "should not be called")
    assert res["alert"] == "failure"
    assert res["visual"] is None
    assert spoken == ["Prusa reports a print failure."]


async def test_observe_state_finish_edge(ws):
    spoken = []
    hass = _Hass(config=_enabled())
    res = await ws.observe_state(
        hass, "sensor.x1c_print_status", "finished", "printing",
        friendly_name="X1C Print Status", now=1000.0,
        announce=lambda t: spoken.append(t))
    assert res["alert"] == "finish"
    assert spoken == ["X1C Print has finished its print."]


async def test_observe_state_pause_edge(ws):
    spoken = []
    hass = _Hass(config=_enabled())
    res = await ws.observe_state(
        hass, "sensor.prusa", "Paused", "printing", friendly_name="Prusa",
        now=1000.0, announce=lambda t: spoken.append(t))
    assert res["alert"] == "pause"
    assert spoken == ["Prusa has paused its print."]


async def test_observe_state_no_alert_on_benign_edges(ws):
    spoken = []
    hass = _Hass(config=_enabled())
    # printing → printing: no change
    r1 = await ws.observe_state(hass, "sensor.prusa_a", "Printing", "printing",
                                friendly_name="Prusa A", now=1.0,
                                announce=lambda t: spoken.append(t))
    assert "alert" not in r1
    # idle → printing: a start is not an alert
    r2 = await ws.observe_state(hass, "sensor.prusa_b", "Printing", "idle",
                                friendly_name="Prusa B", now=2.0,
                                announce=lambda t: spoken.append(t))
    assert "alert" not in r2 and r2.get("skip") == "no_alert"
    assert spoken == []


async def test_observe_state_dedupes_repeat_failure(ws):
    spoken = []
    hass = _Hass(config=_enabled())
    a = await ws.observe_state(hass, "sensor.prusa", "Error", "printing",
                               friendly_name="Prusa", now=1000.0,
                               announce=lambda t: spoken.append(t))
    # the state goes back to printing then errors again within the dedupe window
    await ws.observe_state(hass, "sensor.prusa", "Printing", "error",
                           friendly_name="Prusa", now=1010.0,
                           announce=lambda t: spoken.append(t))
    b = await ws.observe_state(hass, "sensor.prusa", "Error", "printing",
                               friendly_name="Prusa", now=1020.0,
                               announce=lambda t: spoken.append(t))
    assert a["alert"] == "failure"
    assert b.get("skip") == "deduped"
    assert len(spoken) == 1


async def test_observe_state_disabled_is_silent(ws):
    spoken = []
    hass = _Hass()                       # alerts off by default
    res = await ws.observe_state(hass, "sensor.prusa", "Error", "printing",
                                 friendly_name="Prusa",
                                 announce=lambda t: spoken.append(t))
    assert res == {"skip": "disabled"}
    assert spoken == []


async def test_observe_state_finish_via_idle_with_high_progress(ws):
    # OctoPrint returns to "Operational" at ~100 % instead of a "finished" state.
    spoken = []
    states = [
        _State("sensor.octoprint_state", "OctoPrint State", state="Operational"),
        _State("sensor.octoprint_job_percentage", "OctoPrint Job Percentage",
               state="100", unit_of_measurement="%"),
    ]
    hass = _Hass(states=states, config=_enabled())
    res = await ws.observe_state(
        hass, "sensor.octoprint_state", "Operational", "printing",
        friendly_name="OctoPrint State", now=1000.0,
        announce=lambda t: spoken.append(t))
    assert res["alert"] == "finish"
    assert spoken == ["OctoPrint has finished its print."]


# ── observe_progress: finish-at-100, once per job ───────────────────────────────

async def test_observe_progress_finish_once_then_rearm(ws):
    spoken = []
    hass = _Hass(config=_enabled())
    eid = "sensor.x1c_print_progress"
    # running: no alert
    r0 = await ws.observe_progress(hass, eid, "40", unit="%",
                                   friendly_name="X1C Print Progress", now=1.0,
                                   announce=lambda t: spoken.append(t))
    assert r0.get("skip") == "running"
    # reaches 100: finish once
    r1 = await ws.observe_progress(hass, eid, "100", unit="%",
                                   friendly_name="X1C Print Progress", now=2.0,
                                   announce=lambda t: spoken.append(t))
    assert r1["alert"] == "finish"
    # still 100: already announced
    r2 = await ws.observe_progress(hass, eid, "100", unit="%",
                                   friendly_name="X1C Print Progress", now=3.0,
                                   announce=lambda t: spoken.append(t))
    assert r2.get("skip") == "already_announced"
    # a new print resets progress, then reaches 100 again → announces again
    await ws.observe_progress(hass, eid, "2", unit="%",
                              friendly_name="X1C Print Progress", now=4.0,
                              announce=lambda t: spoken.append(t))
    r3 = await ws.observe_progress(hass, eid, "100", unit="%",
                                   friendly_name="X1C Print Progress", now=1000.0,
                                   announce=lambda t: spoken.append(t))
    assert r3["alert"] == "finish"
    assert spoken == ["X1C Print has finished its print."] * 2


async def test_observe_progress_not_numeric(ws):
    hass = _Hass(config=_enabled())
    res = await ws.observe_progress(hass, "sensor.x1c_print_progress", "unknown",
                                    friendly_name="X1C Print Progress")
    assert res.get("skip") == "not_numeric"


# ── camera resolution ───────────────────────────────────────────────────────────

def test_printer_camera_explicit_and_auto(ws):
    # explicit single camera id
    hass = _Hass(config={"workshop_printer_camera": "camera.bed"})
    assert ws.printer_camera(hass, "sensor.x1c_print_status", "X1C Print Status") == "camera.bed"
    # auto-match by a shared token (x1c)
    states = [_State("camera.x1c", "X1C")]
    hass2 = _Hass(states=states)
    assert ws.printer_camera(hass2, "sensor.x1c_print_status", "X1C Print Status") == "camera.x1c"
    # nothing matches → None (the generic 'printer' token alone must not match every camera)
    states3 = [_State("camera.front_door", "Front Door")]
    hass3 = _Hass(states=states3)
    assert ws.printer_camera(hass3, "sensor.printer_state", "Printer State") is None


# ── discovery ───────────────────────────────────────────────────────────────────

def test_discovery_and_watched_entities(ws):
    states = [
        _State("sensor.octoprint_current_state", "OctoPrint Current State", state="Printing"),
        _State("sensor.octoprint_job_percentage", "OctoPrint Job Percentage", state="60", unit_of_measurement="%"),
        _State("sensor.bambu_nozzle_temperature", "Bambu Nozzle Temperature", state="210"),
        _State("sensor.living_room_temperature", "Living Room Temperature", state="21"),
    ]
    hass = _Hass(states=states)
    state_ids = {s.entity_id for s in ws.state_entities(hass)}
    prog_ids = {s.entity_id for s in ws.progress_entities(hass)}
    assert "sensor.octoprint_current_state" in state_ids
    assert "sensor.octoprint_job_percentage" in prog_ids
    assert "sensor.bambu_nozzle_temperature" not in state_ids
    assert "sensor.living_room_temperature" not in state_ids
    watched = ws.watched_entities(hass)
    assert "sensor.octoprint_current_state" in watched
    assert "sensor.octoprint_job_percentage" in watched


# ── briefing progress line (the pull) ───────────────────────────────────────────

def test_briefing_line_reports_active_print(ws):
    states = [
        _State("sensor.x1c_print_status", "X1C Print Status", state="Printing"),
        _State("sensor.x1c_print_progress", "X1C Print Progress", state="60", unit_of_measurement="%"),
    ]
    hass = _Hass(states=states, config=_enabled())
    line = ws.briefing_line(hass)
    assert line == "X1C Print is 60% through a print."


def test_status_report_payload(ws):
    states = [
        _State("sensor.x1c_print_status", "X1C Print Status", state="Printing"),
        _State("sensor.x1c_print_progress", "X1C Print Progress", state="60", unit_of_measurement="%"),
    ]
    rep = ws.status_report(_Hass(states=states, config=_enabled()))
    assert rep["count"] == 1
    p = rep["printers"][0]
    assert p["printer"] == "X1C Print"
    assert p["phase"] == "printing"
    assert p["pct"] == 60.0


def test_briefing_line_none_when_idle_or_disabled(ws):
    states = [_State("sensor.x1c_print_status", "X1C Print Status", state="Operational")]
    # idle → no line even when enabled
    assert ws.briefing_line(_Hass(states=states, config=_enabled())) is None
    # printing but disabled → no line
    states2 = [_State("sensor.x1c_print_status", "X1C Print Status", state="Printing")]
    assert ws.briefing_line(_Hass(states=states2)) is None
