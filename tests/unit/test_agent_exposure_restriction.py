"""Regression tests for the opt-in "Restrict control to exposed entities"
hardening (``restrict_agent_to_exposed_entities``, default off).

The shipped feature routes every actuating tool through one gate
(``agent._exposure_block`` / ``_restrict_to_exposed`` / ``_agent_entity_exposed``)
so that, when the owner turns it on, JARVIS may only actuate entities exposed to
Home Assistant's Assist. Before this suite the feature had NO tests, so a path
could silently stop honouring it.

v9.385.0 security fix: ``execute_plan`` (multi-step plans) was NOT consulting the
gate, so a plan could actuate an un-exposed entity while the restriction was on —
a bypass of the feature. The ``execute_plan`` cases below pin that closed; the
other four paths lock in the existing behaviour so it can't regress silently.

The restriction is *defense-in-depth* on top of the confirm-gate/step-up tiers,
and is deliberately default-off, so each path's default (unrestricted) behaviour
is asserted too — existing setups must be unchanged.
"""
import json

import pytest


@pytest.fixture
def agent(load):
    return load("agent")


@pytest.fixture
def restrict(agent, monkeypatch):
    """Turn the restriction on and expose only the named entities.

    Patches the two module-level helpers ``_exposure_block`` consults, so the
    tests never depend on jarvis_config or HA's exposure internals.
    """
    def _apply(*exposed, on=True):
        exposed_set = set(exposed)
        monkeypatch.setattr(agent, "_restrict_to_exposed", lambda hass: on)
        monkeypatch.setattr(agent, "_agent_entity_exposed",
                            lambda hass, eid: eid in exposed_set)
    return _apply


def _called(fake_hass, domain, service, entity_id):
    """Was a service call recorded for this (domain, service, entity_id)?"""
    return any(d == domain and s == service and data.get("entity_id") == entity_id
               for d, s, data in fake_hass.service_calls)


# ── execute_plan — the v9.385.0 fix ──────────────────────────────────────────

async def test_execute_plan_blocks_unexposed_entity_when_restricted(
        agent, fake_hass, restrict):
    """A plan step targeting an un-exposed entity is refused and actuates
    nothing while the restriction is on (the bypass this fix closes)."""
    fake_hass.states.set("light.exposed", "off")
    fake_hass.states.set("light.blocked", "off")
    restrict("light.exposed")
    out = await agent._exec_execute_plan(fake_hass, {"goal": "mixed plan", "steps": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.blocked"},
    ]})
    await fake_hass.drain()
    res = json.loads(out)
    assert res["succeeded"] == 0
    assert res["failed"] == 1
    step = res["results"][0]
    assert step["ok"] is False
    assert step["blocked_by"] == "exposure_restriction"
    # And — the point of the fix — nothing was actually actuated.
    assert not _called(fake_hass, "light", "turn_on", "light.blocked")


async def test_execute_plan_runs_exposed_step_when_restricted(
        agent, fake_hass, restrict):
    """An exposed entity still runs normally under the restriction."""
    fake_hass.states.set("light.exposed", "off")
    restrict("light.exposed")
    out = await agent._exec_execute_plan(fake_hass, {"goal": "ok plan", "steps": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.exposed"},
    ]})
    await fake_hass.drain()
    res = json.loads(out)
    assert res["succeeded"] == 1
    assert _called(fake_hass, "light", "turn_on", "light.exposed")


async def test_execute_plan_unrestricted_runs_unexposed_step(
        agent, fake_hass, restrict):
    """Default off: an un-exposed entity still runs — no behaviour change for
    setups that never turn the restriction on."""
    fake_hass.states.set("light.anything", "off")
    restrict("light.exposed", on=False)   # restriction OFF
    out = await agent._exec_execute_plan(fake_hass, {"goal": "plan", "steps": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.anything"},
    ]})
    await fake_hass.drain()
    res = json.loads(out)
    assert res["succeeded"] == 1
    assert _called(fake_hass, "light", "turn_on", "light.anything")


# ── control_device ───────────────────────────────────────────────────────────

async def test_control_device_blocks_unexposed_when_restricted(
        agent, fake_hass, restrict):
    fake_hass.states.set("light.blocked", "off")
    restrict()   # nothing exposed
    out = await agent._exec_control_device(
        fake_hass, {"entity_id": "light.blocked", "action": "turn_on"})
    await fake_hass.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "exposure_restriction"
    assert not _called(fake_hass, "light", "turn_on", "light.blocked")


async def test_control_device_unrestricted_actuates_unexposed(
        agent, fake_hass, restrict):
    fake_hass.states.set("light.blocked", "off")
    restrict(on=False)
    out = await agent._exec_control_device(
        fake_hass, {"entity_id": "light.blocked", "action": "turn_on"})
    await fake_hass.drain()
    res = json.loads(out)
    assert res.get("success") is True
    assert _called(fake_hass, "light", "turn_on", "light.blocked")


# ── bulk_control ───────────────────────────────────────────────────────────

async def test_bulk_control_skips_unexposed_targets_when_restricted(
        agent, fake_hass, restrict):
    """Bulk drops un-exposed targets, actuates the exposed one, and reports the
    skip count rather than silently 'succeeding' over a filtered target."""
    fake_hass.states.set("light.ok", "off")
    fake_hass.states.set("light.no", "off")
    restrict("light.ok")
    out = await agent._exec_bulk_control(
        fake_hass, {"domain": "light", "action": "turn_on"})
    await fake_hass.drain()
    res = json.loads(out)
    assert res["exposure_skipped"] == 1
    assert _called(fake_hass, "light", "turn_on", "light.ok")
    assert not _called(fake_hass, "light", "turn_on", "light.no")


# ── run_scene_or_script ──────────────────────────────────────────────────────

async def test_run_scene_blocked_when_restricted(agent, fake_hass, restrict):
    fake_hass.states.set("scene.blocked", "off")
    restrict()   # nothing exposed
    out = await agent._exec_run_scene_script(
        fake_hass, {"entity_id": "scene.blocked"})
    await fake_hass.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "exposure_restriction"
    assert not _called(fake_hass, "scene", "turn_on", "scene.blocked")


# ── press_button ───────────────────────────────────────────────────────────

async def test_press_button_blocked_when_restricted(agent, fake_hass, restrict):
    fake_hass.states.set("button.blocked", "off")
    restrict()   # nothing exposed
    out = await agent._exec_press_button(
        fake_hass, {"entity_id": "button.blocked"})
    await fake_hass.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "exposure_restriction"
    assert not _called(fake_hass, "button", "press", "button.blocked")
