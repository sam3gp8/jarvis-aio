"""Asleep / awake binding to user-chosen entities (panel: Presence & Sleep).

An optional, UI-exposed owner override (Sam, 2027-01-02; discussion #925): bind
the sleep state to entities of the user's own choosing — a bed/sleep sensor, an
"I'm up" input_boolean — so JARVIS stops mis-reading the state from the
bedroom-occupancy-during-quiet-hours heuristic (the "it thinks I'm asleep while
I'm up" complaint, and the reverse).

Contract (what these tests pin):
  * Explicit binding beats the occupancy/quiet-hours guess AND the wearable.
  * FAIL-SAFE — only a DEFINITE on state counts; unknown / unavailable / missing
    entities never count, so a dead sensor can't pin you asleep or awake.
  * NO-OP WHEN UNCONFIGURED — empty lists (the default) leave the guess intact.
  * TIE-BREAK — if an asleep and an awake entity are both on, asleep wins.
"""
import sys
import types

import pytest


@pytest.fixture
def sd(load):
    return load("sleep_detection")


def _set_cfg(monkeypatch, load, cfg):
    import jc
    load("sleep_detection")
    fcfg = types.ModuleType("jc.jarvis_config")
    fcfg.get = lambda k, d=None: cfg.get(k, d)
    monkeypatch.setitem(sys.modules, "jc.jarvis_config", fcfg)
    monkeypatch.setattr(jc, "jarvis_config", fcfg, raising=False)


@pytest.fixture(autouse=True)
def _clear_nap(sd):
    sd.clear_nap()
    yield
    sd.clear_nap()


# ── asleep binding ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["on", "asleep", "in_bed", "true", "1",
                                   "deep", "rem", "light_sleep", "ON"])
def test_bound_asleep_entity_sleeps(sd, fake_hass, monkeypatch, load, state):
    _set_cfg(monkeypatch, load, {"sleep_asleep_entities": ["binary_sensor.bed"]})
    fake_hass.states.set("binary_sensor.bed", state)
    sleeping, reason = sd.is_sleeping(fake_hass)
    assert sleeping is True
    assert "bound asleep" in reason


@pytest.mark.parametrize("bad", ["off", "unknown", "unavailable", "none", ""])
def test_asleep_entity_unknown_does_not_sleep(sd, fake_hass, monkeypatch, load, bad):
    _set_cfg(monkeypatch, load, {"sleep_asleep_entities": ["binary_sensor.bed"]})
    fake_hass.states.set("binary_sensor.bed", bad)
    # No other sleep signal + no bedrooms => awake. A dead bed sensor must not pin
    # us asleep (which would over-suppress everything).
    sleeping, _ = sd.is_sleeping(fake_hass)
    assert sleeping is False


def test_missing_asleep_entity_is_noop(sd, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {"sleep_asleep_entities": ["binary_sensor.ghost"]})
    sleeping, _ = sd.is_sleeping(fake_hass)
    assert sleeping is False


# ── awake binding overrides the occupancy/quiet-hours guess ──────────────────

def test_bound_awake_entity_overrides_bedroom_occupancy(sd, fake_hass, monkeypatch, load):
    # Force the heuristic "asleep" condition: quiet hours + a bedroom occupied.
    monkeypatch.setattr(sd, "_in_quiet_hours", lambda *a, **k: True)
    monkeypatch.setattr(sd, "is_any_bedroom_occupied",
                        lambda hass, ids: (True, "bedroom"))

    # Baseline (no awake binding) => the heuristic says asleep.
    _set_cfg(monkeypatch, load, {})
    assert sd.is_sleeping(fake_hass, bedroom_area_ids=("bedroom",))[0] is True

    # With an "I'm up" entity on, the owner's explicit awake binding wins.
    _set_cfg(monkeypatch, load, {"sleep_awake_entities": ["input_boolean.im_up"]})
    fake_hass.states.set("input_boolean.im_up", "on")
    sleeping, reason = sd.is_sleeping(fake_hass, bedroom_area_ids=("bedroom",))
    assert sleeping is False
    assert "bound awake" in reason


def test_awake_entity_unknown_does_not_override(sd, fake_hass, monkeypatch, load):
    # An unavailable awake entity must NOT force awake — the heuristic stands.
    monkeypatch.setattr(sd, "_in_quiet_hours", lambda *a, **k: True)
    monkeypatch.setattr(sd, "is_any_bedroom_occupied",
                        lambda hass, ids: (True, "bedroom"))
    _set_cfg(monkeypatch, load, {"sleep_awake_entities": ["input_boolean.im_up"]})
    fake_hass.states.set("input_boolean.im_up", "unavailable")
    assert sd.is_sleeping(fake_hass, bedroom_area_ids=("bedroom",))[0] is True


# ── tie-break + no-op ────────────────────────────────────────────────────────

def test_asleep_wins_over_awake_on_simultaneous_hit(sd, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {
        "sleep_asleep_entities": ["binary_sensor.bed"],
        "sleep_awake_entities": ["input_boolean.im_up"],
    })
    fake_hass.states.set("binary_sensor.bed", "on")
    fake_hass.states.set("input_boolean.im_up", "on")
    sleeping, reason = sd.is_sleeping(fake_hass)
    assert sleeping is True
    assert "bound asleep" in reason


def test_no_binding_is_noop(sd, fake_hass, monkeypatch, load):
    _set_cfg(monkeypatch, load, {})
    # No manual nap, no bindings, no bedrooms => the plain "awake" default.
    sleeping, reason = sd.is_sleeping(fake_hass)
    assert sleeping is False
    assert reason == "awake"


def test_manual_nap_still_wins_over_bindings(sd, fake_hass, monkeypatch, load):
    # The explicit nap service is the highest-priority signal and is checked
    # before the entity bindings.
    _set_cfg(monkeypatch, load, {"sleep_awake_entities": ["input_boolean.im_up"]})
    fake_hass.states.set("input_boolean.im_up", "on")
    sd.set_nap(30)
    sleeping, reason = sd.is_sleeping(fake_hass)
    assert sleeping is True
    assert "nap" in reason
