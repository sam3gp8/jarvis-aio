"""M22 gap 20 — home administration by conversation: the READ tier.

The read tier reports the HA configuration (areas/floors/labels, installed
integrations, automation/script traces) and changes nothing. The shaping/summary
helpers are pure; the integrations path and the guard paths need only a fake hass.
"""
from __future__ import annotations

import json
import sys

import pytest


@pytest.fixture
def ha(load):
    module = load("home_admin")
    sys.modules["jc"].__dict__["home_admin"] = module
    return module


# ── secrets never leak ────────────────────────────────────────────────────────

def test_is_secret_key(ha):
    for k in ("password", "api_key", "apiKey", "access_token", "client_secret",
              "PIN", "authorization"):
        assert ha.is_secret_key(k) is True
    assert ha.is_secret_key("name") is False
    assert ha.is_secret_key("title") is False


def test_redact_hides_secrets(ha):
    red = ha.redact({"host": "h", "password": "p", "api_key": "k", "port": 8123})
    assert red["host"] == "h" and red["port"] == 8123
    assert red["password"] == "<hidden>" and red["api_key"] == "<hidden>"
    assert ha.redact("not a dict") == {}


# ── shaping helpers ─────────────────────────────────────────────────────────

def test_area_line(ha):
    a = ha.area_line("Kitchen", floor="Ground", labels=["cooking", ""],
                     n_devices=4, n_entities=12)
    assert a == {"name": "Kitchen", "devices": 4, "entities": 12,
                 "floor": "Ground", "labels": ["cooking"]}
    bare = ha.area_line("Hall")
    assert bare == {"name": "Hall", "devices": 0, "entities": 0}
    assert "floor" not in bare and "labels" not in bare


def test_integration_line_is_secret_free(ha):
    line = ha.integration_line("hue", "Philips Hue", "loaded", "user")
    assert line == {"domain": "hue", "title": "Philips Hue",
                    "state": "loaded", "source": "user"}
    # no data/credential field is ever part of the shape
    assert not any(ha.is_secret_key(k) for k in line)


def test_trace_summary(ha):
    t = {"run_id": "r1", "state": "stopped", "script_execution": "finished",
         "timestamp": {"start": "t0", "finish": "t1"}, "error": "boom",
         "steps": {"...": "large tree omitted"}}
    s = ha.trace_summary(t)
    assert s["run_id"] == "r1" and s["result"] == "finished"
    assert s["started"] == "t0" and s["finished"] == "t1" and s["error"] == "boom"
    assert "steps" not in s
    assert ha.trace_summary("nope") == {}


def test_normalize_kind(ha):
    assert ha.normalize_kind("area") == "areas"
    assert ha.normalize_kind("floors") == "areas"
    assert ha.normalize_kind("Label") == "labels"
    assert ha.normalize_kind("config_entries") == "integrations"
    assert ha.normalize_kind("traces") == "trace"
    assert ha.normalize_kind("nonsense") is None


# ── async report with a fake hass ─────────────────────────────────────────────

class _State:
    def __init__(self, value):
        self.value = value


class _Entry:
    def __init__(self, domain, title, state, source, data=None):
        self.domain = domain
        self.title = title
        self.state = _State(state)
        self.source = source
        self.data = data or {"password": "hunter2"}  # must never be surfaced


class _ConfigEntries:
    def __init__(self, entries):
        self._entries = entries

    def async_entries(self):
        return list(self._entries)


class _Hass:
    def __init__(self, entries=None):
        self.config_entries = _ConfigEntries(entries or [])


async def test_report_integrations_lists_without_secrets(ha):
    hass = _Hass([
        _Entry("hue", "Philips Hue", "loaded", "user"),
        _Entry("mqtt", "MQTT", "loaded", "user", data={"api_key": "secret"}),
    ])
    res = await ha.report(hass, "integrations")
    assert res["kind"] == "integrations" and res["count"] == 2
    blob = json.dumps(res)
    assert "hue" in blob and "MQTT" in blob
    assert "hunter2" not in blob and "secret" not in blob  # no entry.data leaked


async def test_report_unknown_kind(ha):
    res = await ha.report(_Hass(), "quantum_flux")
    assert res.get("error") == "unknown_kind"


async def test_report_trace_needs_target(ha):
    res = await ha.report(_Hass(), "trace")
    assert res["kind"] == "trace" and "error" in res


async def test_report_never_raises_without_registries(ha):
    # No HA registry helpers under the harness → degrade to an error dict, not a raise.
    res = await ha.report(_Hass(), "areas")
    assert isinstance(res, dict)
