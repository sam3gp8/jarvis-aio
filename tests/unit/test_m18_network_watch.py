"""M18 gap 11 — network awareness (network_watch.py).

Read the owner's network monitor's findings (new device, unusual destination,
blocked host) into a briefing line and a network_status report. Read-only,
portable (owner points JARVIS at their entities), and clean when nothing is
connected.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def nw(load):
    return load("network_watch")


@pytest.fixture(autouse=True)
def _clean(nw):
    nw.reset()
    yield
    nw.reset()


def _hass(**cfg):
    h = FakeHass()
    h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


def _set(h, eid, state, *, friendly_name=None, **attrs):
    h.states.set(eid, state, friendly_name=friendly_name or eid, **attrs)


# ── config ────────────────────────────────────────────────────────────────────

def test_disabled_by_default(nw):
    assert nw.network_awareness_enabled(_hass()) is False


def test_prefix_default(nw):
    assert nw.finding_prefix(_hass()) == "sentinel"
    assert nw.finding_prefix(_hass(network_finding_prefix="PiHole")) == "pihole"


# ── classify ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state,status", [
    ("on", "active"), ("detected", "active"), ("new", "active"), ("blocked", "active"),
    ("off", "inactive"), ("clear", "inactive"), ("0", "inactive"), ("", "inactive"),
    ("3", "active"), ("unavailable", "unavailable"), ("unknown", "unavailable"),
    ("suspicious-host.example", "active"),  # unrecognised text → surface, not silence
])
def test_classify(nw, state, status):
    assert nw.classify(state) == status


# ── discovery ─────────────────────────────────────────────────────────────────

def test_discovers_by_prefix(nw):
    h = _hass()
    _set(h, "binary_sensor.sentinel_new_device", "on")
    _set(h, "sensor.living_room_temp", "21")        # unrelated
    ids = [s.entity_id for s in nw.finding_entities(h)]
    assert ids == ["binary_sensor.sentinel_new_device"]


def test_explicit_list_and_dedup(nw):
    h = _hass(network_finding_entities=["sensor.router_unusual"],
              network_finding_prefix="sentinel")
    _set(h, "sensor.router_unusual", "2")
    _set(h, "binary_sensor.sentinel_new_device", "on")
    ids = sorted(s.entity_id for s in nw.finding_entities(h))
    assert ids == ["binary_sensor.sentinel_new_device", "sensor.router_unusual"]
    # Explicit + prefix overlap de-dups.
    h2 = _hass(network_finding_entities=["binary_sensor.sentinel_new_device"])
    _set(h2, "binary_sensor.sentinel_new_device", "on")
    assert len(nw.finding_entities(h2)) == 1


def test_prefix_matches_friendly_name(nw):
    h = _hass(network_finding_prefix="pihole")
    _set(h, "binary_sensor.bs1", "on", friendly_name="PiHole blocked a domain")
    ids = [s.entity_id for s in nw.finding_entities(h)]
    assert ids == ["binary_sensor.bs1"]


# ── findings ──────────────────────────────────────────────────────────────────

def test_findings_active_only_and_summary(nw):
    h = _hass()
    _set(h, "binary_sensor.sentinel_new_device", "on", device="Unknown-iPhone")
    _set(h, "binary_sensor.sentinel_quiet", "off")
    out = nw.findings(h)
    assert len(out) == 1
    f = out[0]
    assert f["status"] == "active"
    assert "Unknown-iPhone" in f["summary"]


def test_findings_include_inactive_when_requested(nw):
    h = _hass()
    _set(h, "binary_sensor.sentinel_quiet", "off")
    assert nw.findings(h, active_only=True) == []
    assert len(nw.findings(h, active_only=False)) == 1


# ── report / tool ─────────────────────────────────────────────────────────────

def test_report_disabled(nw):
    r = nw.report(_hass())
    assert r["enabled"] is False and r["connected"] is False


def test_report_enabled_but_nothing_connected(nw):
    r = nw.report(_hass(network_awareness_enabled=True))
    assert r["enabled"] is True and r["connected"] is False
    assert "no network monitor" in r["note"].lower()


def test_report_with_findings(nw):
    h = _hass(network_awareness_enabled=True)
    _set(h, "binary_sensor.sentinel_new_device", "on", device="Unknown-iPhone")
    r = nw.report(h)
    assert r["connected"] is True and r["total"] == 1
    assert r["findings"][0]["entity_id"] == "binary_sensor.sentinel_new_device"


def test_report_connected_but_quiet(nw):
    h = _hass(network_awareness_enabled=True)
    _set(h, "binary_sensor.sentinel_new_device", "off")
    r = nw.report(h)
    assert r["connected"] is True and r["total"] == 0
    assert "nothing unusual" in r["note"].lower()


def test_spoken_report(nw):
    h = _hass(network_awareness_enabled=True)
    _set(h, "binary_sensor.sentinel_new_device", "on", device="Unknown-iPhone")
    assert "finding" in nw.spoken_report(h).lower()
    assert "off" in nw.spoken_report(_hass()).lower()


# ── briefing (once per finding) ─────────────────────────────────────────────

def test_briefing_line_once(nw):
    h = _hass(network_awareness_enabled=True)
    _set(h, "binary_sensor.sentinel_new_device", "on", device="Unknown-iPhone")
    first = nw.briefing_line(h)
    assert first and "Unknown-iPhone" in first
    # Same finding is not surfaced again on the next briefing.
    assert nw.briefing_line(h) is None


def test_briefing_line_none_when_absent_or_off(nw):
    assert nw.briefing_line(_hass()) is None                      # disabled
    assert nw.briefing_line(_hass(network_awareness_enabled=True)) is None  # no sources


def test_briefing_line_new_finding_after_change(nw):
    h = _hass(network_awareness_enabled=True)
    _set(h, "binary_sensor.sentinel_new_device", "on", device="iPhone")
    assert nw.briefing_line(h) is not None
    # A different device (new finding key) surfaces again.
    h.states.set("binary_sensor.sentinel_new_device", "on",
                 friendly_name="binary_sensor.sentinel_new_device", device="Laptop")
    line = nw.briefing_line(h)
    assert line and "Laptop" in line
