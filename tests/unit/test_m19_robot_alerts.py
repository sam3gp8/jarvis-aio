"""M19 gap 12 (slice 4) — robot alerts (stuck / bin-full / error), the
suggestion-first "clean when everyone leaves" offer, and the workshop status read.

All deterministic and offline: no live robot/printer, model, or real Home
Assistant. The announce and everyone-away seams are injected.
"""
from __future__ import annotations

import sys

import pytest


@pytest.fixture
def robots(load):
    module = load("robots")
    sys.modules["jc"].__dict__["robots"] = module
    module.reset()
    yield module
    module.reset()


class _State:
    def __init__(self, eid, fn=None, state="docked", **attrs):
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
        self.data = {"jarvis": {"e": {"runtime_config": dict(config or {})}}}


def _on(**extra):
    cfg = {"robot_alerts_enabled": True}
    cfg.update(extra)
    return cfg


# ── problem-reason parsing ──────────────────────────────────────────────────────

def test_problem_reason_reads_error_and_bin(robots):
    assert robots._problem_reason({"error": "Dustbin full"}) == "Dustbin full"
    assert robots._problem_reason({"status": "Robot is stuck"}) == "Robot is stuck"
    assert robots._problem_reason({"bin_full": True}) == "the bin is full"
    # a healthy status is not a problem
    assert robots._problem_reason({"status": "Cleaning"}) is None
    assert robots._problem_reason({"error": "none"}) is None


# ── observe_robot (alerts) ──────────────────────────────────────────────────────

async def test_robot_alert_disabled_is_silent(robots):
    spoken = []
    hass = _Hass()                       # alerts off by default
    res = await robots.observe_robot(hass, "vacuum.rosie", "error", "cleaning",
                                     attrs={"error": "stuck"},
                                     announce=lambda t: spoken.append(t))
    assert res == {"skip": "disabled"}
    assert spoken == []


async def test_robot_alert_error_edge_speaks_once(robots):
    spoken = []
    hass = _Hass(config=_on())
    res = await robots.observe_robot(
        hass, "vacuum.rosie", "error", "cleaning",
        attrs={"error": "Main brush tangled", "friendly_name": "Rosie"},
        now=1000.0, announce=lambda t: spoken.append(t))
    assert res["alert"] == "robot_problem"
    assert spoken == ["Rosie needs you: Main brush tangled."]
    # same problem again within the window → deduped (no second announce)
    res2 = await robots.observe_robot(
        hass, "vacuum.rosie", "error", "error",
        attrs={"error": "Main brush tangled", "friendly_name": "Rosie"},
        now=1100.0, announce=lambda t: spoken.append(t))
    assert res2.get("skip") in ("deduped", "no_edge")
    assert len(spoken) == 1


async def test_robot_alert_bin_full_attribute(robots):
    spoken = []
    hass = _Hass(config=_on())
    # state is a benign "docked" but the bin-full flag is set
    res = await robots.observe_robot(
        hass, "vacuum.rosie", "docked", "cleaning",
        attrs={"bin_full": True, "friendly_name": "Rosie"},
        now=1000.0, announce=lambda t: spoken.append(t))
    assert res["alert"] == "robot_problem"
    assert spoken == ["Rosie needs you: the bin is full."]


async def test_robot_alert_ok_state_is_silent(robots):
    spoken = []
    hass = _Hass(config=_on())
    res = await robots.observe_robot(hass, "vacuum.rosie", "cleaning", "docked",
                                     attrs={"friendly_name": "Rosie"},
                                     announce=lambda t: spoken.append(t))
    assert res.get("skip") == "ok"
    assert spoken == []


# ── clean-when-away (suggestion-first) ──────────────────────────────────────────

def test_clean_away_disabled_is_silent(robots):
    hass = _Hass(states=[_State("vacuum.rosie", "Rosie", state="docked")])
    assert robots.clean_when_away_suggestion(hass, everyone_away=True) == []


def test_clean_away_offers_once_then_rearms(robots):
    hass = _Hass(states=[_State("vacuum.rosie", "Rosie", state="docked")],
                 config={"robot_clean_when_away": True})
    out = robots.clean_when_away_suggestion(hass, everyone_away=True)
    assert len(out) == 1
    assert out[0]["type"] == "anticipation_clean_away"
    assert out[0]["offer"] is True
    assert "Rosie" in out[0]["message"]
    # still away → no second offer this episode
    assert robots.clean_when_away_suggestion(hass, everyone_away=True) == []
    # someone comes home → re-arm; next time out offers again
    assert robots.clean_when_away_suggestion(hass, everyone_away=False) == []
    out2 = robots.clean_when_away_suggestion(hass, everyone_away=True)
    assert len(out2) == 1


def test_clean_away_silent_without_idle_vacuum(robots):
    # vacuum is already cleaning → nothing to offer
    hass = _Hass(states=[_State("vacuum.rosie", "Rosie", state="cleaning")],
                 config={"robot_clean_when_away": True})
    assert robots.clean_when_away_suggestion(hass, everyone_away=True) == []
