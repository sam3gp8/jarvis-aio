"""Presence = home binding to user-chosen entities (panel: Presence & Sleep).

An optional, UI-exposed owner override (Sam, 2027-01-02; discussion #925): bind
"someone is home" to entities of the user's own choosing so JARVIS stops
treating a door/window opening as an intruder — and stops the empty-house
lights-off sweep — while they are actually home, regardless of how their phones
are tracked.

Contract (what these tests pin):
  * ADDITIVE — the binding only ever ADDS a "someone is home" signal (OR-ed with
    person.*); it never forces "away", so a wrong/dead bound entity can never
    fabricate an empty house.
  * FAIL-SAFE — only a DEFINITE home/on state counts; unknown / unavailable /
    missing entities never count.
  * NO-OP WHEN UNCONFIGURED — an empty binding (the default) changes nothing.
"""
import sys
import types

import pytest


@pytest.fixture
def pres(load):
    return load("presence")


def _set_cfg(monkeypatch, load, cfg):
    """Point jc.jarvis_config.get at an in-test config dict."""
    import jc
    load("presence")  # ensure the jc package + submodule graph exist
    fcfg = types.ModuleType("jc.jarvis_config")
    fcfg.get = lambda k, d=None: cfg.get(k, d)
    monkeypatch.setitem(sys.modules, "jc.jarvis_config", fcfg)
    monkeypatch.setattr(jc, "jarvis_config", fcfg, raising=False)


# ── home_binding_on primitive ────────────────────────────────────────────────

def test_empty_binding_is_off(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {})
    assert pres.home_binding_entities() == []
    assert pres.home_binding_on(fake_hass) is False


@pytest.mark.parametrize("state", ["on", "home", "true", "1", "occupied",
                                    "present", "detected", "ON", "Home"])
def test_definite_on_counts_as_home(pres, fake_hass, monkeypatch, load, state):
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["input_boolean.home"]})
    fake_hass.states.set("input_boolean.home", state)
    assert pres.home_binding_on(fake_hass) is True


@pytest.mark.parametrize("bad", ["off", "not_home", "away", "closed", "unknown",
                                 "unavailable", "none", ""])
def test_non_home_and_unknown_never_count(pres, fake_hass, monkeypatch, load, bad):
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["binary_sensor.occ"]})
    fake_hass.states.set("binary_sensor.occ", bad)
    assert pres.home_binding_on(fake_hass) is False


def test_missing_entity_never_counts(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["binary_sensor.ghost"]})
    # entity never set in states at all
    assert pres.home_binding_on(fake_hass) is False


def test_any_of_several_counts(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load,
             {"presence_home_entities": ["binary_sensor.a", "binary_sensor.b"]})
    fake_hass.states.set("binary_sensor.a", "off")
    fake_hass.states.set("binary_sensor.b", "on")
    assert pres.home_binding_on(fake_hass) is True


def test_comma_string_config_is_tolerated(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load,
             {"presence_home_entities": "binary_sensor.occ, input_boolean.home"})
    fake_hass.states.set("input_boolean.home", "on")
    assert pres.home_binding_entities() == ["binary_sensor.occ", "input_boolean.home"]
    assert pres.home_binding_on(fake_hass) is True


# ── everyone_confidently_away ────────────────────────────────────────────────

def test_away_short_circuits_to_false_when_bound_home(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["input_boolean.home"]})
    fake_hass.states.set("person.sam", "not_home")        # phones all away
    fake_hass.states.set("input_boolean.home", "on")       # but owner bound home
    assert pres.everyone_confidently_away(fake_hass) is False


def test_away_unchanged_when_binding_off(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {})                        # no binding
    fake_hass.states.set("person.sam", "not_home")
    assert pres.everyone_confidently_away(fake_hass) is True


def test_dead_bound_entity_cannot_fabricate_away(pres, fake_hass, monkeypatch, load):
    # A bound entity that is unavailable must neither add "home" NOR flip anything
    # to "away": a real person home still wins.
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["binary_sensor.occ"]})
    fake_hass.states.set("binary_sensor.occ", "unavailable")
    fake_hass.states.set("person.sam", "home")
    assert pres.everyone_confidently_away(fake_hass) is False
    assert pres.get_presence_summary(fake_hass)["anyone_home"] is True


# ── get_presence_summary.anyone_home ─────────────────────────────────────────

def test_anyone_home_lifted_by_binding_only(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["binary_sensor.occ"]})
    fake_hass.states.set("person.sam", "not_home")
    fake_hass.states.set("binary_sensor.occ", "on")
    summ = pres.get_presence_summary(fake_hass)
    assert summ["anyone_home"] is True
    assert summ["home_count"] == 0   # the real person count is untouched


def test_anyone_home_not_lifted_when_binding_off(pres, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {})
    fake_hass.states.set("person.sam", "not_home")
    assert pres.get_presence_summary(fake_hass)["anyone_home"] is False


# ── intrusion-safety _residents_away honours the binding ─────────────────────

def test_residents_away_false_when_bound_home(cognitive_core, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["input_boolean.home"]})
    safety = cognitive_core.SafetyManager(fake_hass, {"honorific": "sir"})
    fake_hass.states.set("person.sam", "not_home")
    fake_hass.states.set("device_tracker.sam_phone", "not_home")
    fake_hass.states.set("input_boolean.home", "on")
    # Without the binding this is a tracked-away house (would be True); the bound
    # "I'm home" entity wins, so a door opening is never treated as an intruder.
    assert safety._residents_away() is False


def test_residents_away_unchanged_when_binding_off(cognitive_core, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {})
    safety = cognitive_core.SafetyManager(fake_hass, {"honorific": "sir"})
    fake_hass.states.set("person.sam", "not_home")
    fake_hass.states.set("device_tracker.sam_phone", "not_home")
    assert safety._residents_away() is True


def test_residents_away_dead_binding_does_not_suppress(cognitive_core, fake_hass, monkeypatch, load):
    # A bound entity at unavailable must NOT suppress a genuine away posture.
    _set_cfg(monkeypatch, load, {"presence_home_entities": ["binary_sensor.occ"]})
    safety = cognitive_core.SafetyManager(fake_hass, {"honorific": "sir"})
    fake_hass.states.set("binary_sensor.occ", "unavailable")
    fake_hass.states.set("person.sam", "not_home")
    fake_hass.states.set("device_tracker.sam_phone", "not_home")
    assert safety._residents_away() is True
