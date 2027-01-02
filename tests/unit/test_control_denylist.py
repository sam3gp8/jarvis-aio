"""Regression tests for the block-control denylist + one-switch read-only mode
(discussion #873).

Two owner controls, both default-OFF, that refuse *discretionary* actuation:

  * ``control_read_only``    — JARVIS actuates nothing (observe/report only);
  * ``block_control_*``      — entities / domains / labels JARVIS must never
                               actuate, while staying fully visible to it.

They are the control-side mirror of the awareness exclusions (``is_excluded``)
and are deliberately distinct from them and from the exposure allowlist. They are
enforced at the universal actuator seam (``actuation.execute_actuator``) so every
discretionary path converges on them — the agent tools, the local fast-path,
follow-me, autonomy and routines — plus the agent tools themselves (for a typed
refusal) and ``execute_plan``. SAFETY/securing actions
(``actuation.execute_safety_actuator``) BYPASS both: a lock-up must never be held
by a discretionary setting.

The suite pins: the core predicate (entity/domain/label + default-off), the
read-only switch, the awareness/control separation, every agent actuating path,
the seam itself, and — the safety-critical case — that a securing action still
fires while read-only is on and the entity is on the denylist.
"""
import json
import types

import pytest

from fakes import FakeHass


def _hass(const, **rc):
    """A FakeHass whose single JARVIS entry carries ``rc`` as runtime_config."""
    h = FakeHass()
    h.data = {const.DOMAIN: {"e1": {"runtime_config": dict(rc)}}}
    return h


def _called(hass, domain, service, entity_id):
    return any(d == domain and s == service and data.get("entity_id") == entity_id
               for d, s, data in hass.service_calls)


# ── Core predicate: entity / domain / label + default-off ────────────────────

def test_default_off_allows_everything(load):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const)
    assert ef.is_control_blocked(h, "light.kitchen") is False
    assert ef.control_read_only(h) is False
    assert ef.control_block_reason(h, "light.kitchen") is None


def test_block_by_entity_id(load):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, block_control_entities=["lock.front"])
    assert ef.is_control_blocked(h, "lock.front") is True
    assert ef.is_control_blocked(h, "lock.back") is False


def test_block_by_domain(load):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, block_control_domains=["climate"])
    assert ef.is_control_blocked(h, "climate.bedroom") is True
    assert ef.is_control_blocked(h, "light.bedroom") is False


def test_block_accepts_json_string(load):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, block_control_entities='["switch.boiler"]')
    assert ef.is_control_blocked(h, "switch.boiler") is True


def test_block_by_label(load, monkeypatch):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, block_control_labels=["no_touch"])

    class _Ent:
        labels = {"no_touch"}

    class _Reg:
        def async_get(self, eid):
            return _Ent() if eid == "valve.main" else None

    monkeypatch.setattr(ef, "er",
                        types.SimpleNamespace(async_get=lambda _h: _Reg()))
    assert ef.is_control_blocked(h, "valve.main") is True
    assert ef.is_control_blocked(h, "valve.side") is False


def test_empty_entity_id_is_safe(load):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, block_control_domains=["light"])
    assert ef.is_control_blocked(h, "") is False
    assert ef.is_control_blocked(h, None) is False


# ── read-only mode + reason composition ──────────────────────────────────────

def test_read_only_flag_true(load):
    ef, const = load("entity_filter"), load("const")
    assert ef.control_read_only(_hass(const, control_read_only=True)) is True


def test_read_only_false_string_is_false(load):
    # A toggle that saved the STRING "false" must read back False (#542 class).
    ef, const = load("entity_filter"), load("const")
    assert ef.control_read_only(_hass(const, control_read_only="false")) is False


def test_reason_read_only_wins_over_denylist(load):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, control_read_only=True, block_control_entities=["light.x"])
    why = ef.control_block_reason(h, "light.anything")
    assert why and "read-only" in why.lower()


def test_reason_denylist_message(load):
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, control_read_only=False, block_control_entities=["light.x"])
    why = ef.control_block_reason(h, "light.x")
    assert why and "never-control" in why.lower()
    assert ef.control_block_reason(h, "light.other") is None


# ── Separation from awareness: a blocked device is still fully SEEN ───────────

def test_denylist_is_independent_of_awareness_exclusions(load):
    """A control-blocked entity is NOT excluded from awareness (JARVIS still sees
    and reports on it), and an excluded entity is NOT control-blocked — the two
    lists are orthogonal."""
    ef, const = load("entity_filter"), load("const")
    h = _hass(const, block_control_entities=["light.x"],
              excluded_entities=["sensor.noise"])
    # On the denylist → never controlled, but still in awareness.
    assert ef.is_control_blocked(h, "light.x") is True
    assert ef.is_excluded(h, "light.x") is False
    # Excluded from awareness → invisible, but still controllable if asked.
    assert ef.is_excluded(h, "sensor.noise") is True
    assert ef.is_control_blocked(h, "sensor.noise") is False


# ── Agent tools: control_device ──────────────────────────────────────────────

@pytest.fixture
def agent(load):
    return load("agent")


@pytest.fixture
def const_mod(load):
    return load("const")


async def test_control_device_denylist_refuses_and_does_not_actuate(
        agent, const_mod):
    h = _hass(const_mod, block_control_entities=["light.blocked"])
    h.states.set("light.blocked", "off")
    out = await agent._exec_control_device(
        h, {"entity_id": "light.blocked", "action": "turn_on"})
    await h.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "block_control"
    assert not _called(h, "light", "turn_on", "light.blocked")


async def test_control_device_read_only_refuses(agent, const_mod):
    h = _hass(const_mod, control_read_only=True)
    h.states.set("light.any", "off")
    out = await agent._exec_control_device(
        h, {"entity_id": "light.any", "action": "turn_on"})
    await h.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "read_only"
    assert not _called(h, "light", "turn_on", "light.any")


async def test_control_device_allows_unlisted(agent, const_mod):
    h = _hass(const_mod, block_control_domains=["lock"])   # lights not blocked
    h.states.set("light.allowed", "off")
    out = await agent._exec_control_device(
        h, {"entity_id": "light.allowed", "action": "turn_on"})
    await h.drain()
    res = json.loads(out)
    assert res.get("success") is True
    assert _called(h, "light", "turn_on", "light.allowed")


# ── Agent tools: press_button / run_scene ────────────────────────────────────

async def test_press_button_blocked_by_denylist(agent, const_mod):
    h = _hass(const_mod, block_control_domains=["button"])
    h.states.set("button.blocked", "off")
    out = await agent._exec_press_button(h, {"entity_id": "button.blocked"})
    await h.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "block_control"
    assert not _called(h, "button", "press", "button.blocked")


async def test_run_scene_blocked_by_read_only(agent, const_mod):
    h = _hass(const_mod, control_read_only=True)
    h.states.set("scene.movie", "off")
    out = await agent._exec_run_scene_script(h, {"entity_id": "scene.movie"})
    await h.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "read_only"
    assert not _called(h, "scene", "turn_on", "scene.movie")


# ── Scene targets: blocking a DEVICE stops a scene that sets it (#873) ────────

async def test_run_scene_refused_when_a_target_is_denied(agent, const_mod):
    """A scene enumerates the entities it sets, so a scene that would touch a
    never-control device is refused even though the scene entity itself is not on
    the list — this is what makes blocking the *device* enough for scenes."""
    h = _hass(const_mod, block_control_entities=["light.no"])
    st = h.states.set("scene.movie", "off")
    st.attributes["entity_id"] = ["light.ok", "light.no"]
    out = await agent._exec_run_scene_script(h, {"entity_id": "scene.movie"})
    await h.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "block_control"
    assert "light.no" in res.get("blocked_targets", [])
    assert not _called(h, "scene", "turn_on", "scene.movie")


async def test_run_scene_runs_when_all_targets_allowed(agent, const_mod):
    h = _hass(const_mod, block_control_entities=["light.no"])
    st = h.states.set("scene.ok", "off")
    st.attributes["entity_id"] = ["light.a", "light.b"]
    out = await agent._exec_run_scene_script(h, {"entity_id": "scene.ok"})
    await h.drain()
    res = json.loads(out)
    assert res.get("success") is True
    assert _called(h, "scene", "turn_on", "scene.ok")


async def test_run_scene_without_target_list_is_not_falsely_blocked(
        agent, const_mod):
    """A scene with no enumerated targets isn't over-blocked — we never claim a
    guarantee on what we can't resolve."""
    h = _hass(const_mod, block_control_entities=["light.no"])
    h.states.set("scene.bare", "off")   # no entity_id attribute
    out = await agent._exec_run_scene_script(h, {"entity_id": "scene.bare"})
    await h.drain()
    res = json.loads(out)
    assert res.get("success") is True
    assert _called(h, "scene", "turn_on", "scene.bare")


async def test_execute_plan_scene_step_refused_by_target(agent, const_mod):
    h = _hass(const_mod, block_control_entities=["light.no"])
    st = h.states.set("scene.movie", "off")
    st.attributes["entity_id"] = ["light.no"]
    out = await agent._exec_execute_plan(h, {"goal": "scene", "steps": [
        {"domain": "scene", "service": "turn_on", "entity_id": "scene.movie"},
    ]})
    await h.drain()
    res = json.loads(out)
    step = res["results"][0]
    assert step["ok"] is False
    assert step["blocked_by"] == "block_control"
    assert "light.no" in step.get("blocked_targets", [])
    assert not _called(h, "scene", "turn_on", "scene.movie")


# ── Agent tools: bulk_control ────────────────────────────────────────────────

async def test_bulk_control_skips_denied_targets(agent, const_mod):
    h = _hass(const_mod, block_control_entities=["light.no"])
    h.states.set("light.ok", "off")
    h.states.set("light.no", "off")
    out = await agent._exec_bulk_control(h, {"domain": "light", "action": "turn_on"})
    await h.drain()
    res = json.loads(out)
    assert res.get("denied_skipped") == 1
    assert _called(h, "light", "turn_on", "light.ok")
    assert not _called(h, "light", "turn_on", "light.no")


async def test_bulk_control_read_only_refuses_whole_op(agent, const_mod):
    h = _hass(const_mod, control_read_only=True)
    h.states.set("light.a", "off")
    h.states.set("light.b", "off")
    out = await agent._exec_bulk_control(h, {"domain": "light", "action": "turn_on"})
    await h.drain()
    res = json.loads(out)
    assert res.get("blocked_by") == "read_only"
    assert res.get("count") == 0
    assert not _called(h, "light", "turn_on", "light.a")
    assert not _called(h, "light", "turn_on", "light.b")


# ── Agent tools: execute_plan ────────────────────────────────────────────────

async def test_execute_plan_blocks_denied_step(agent, const_mod):
    h = _hass(const_mod, block_control_entities=["light.blocked"])
    h.states.set("light.ok", "off")
    h.states.set("light.blocked", "off")
    out = await agent._exec_execute_plan(h, {"goal": "mix", "steps": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.blocked"},
        {"domain": "light", "service": "turn_on", "entity_id": "light.ok"},
    ]})
    await h.drain()
    res = json.loads(out)
    blocked_step = res["results"][0]
    assert blocked_step["ok"] is False
    assert blocked_step["blocked_by"] == "block_control"
    assert not _called(h, "light", "turn_on", "light.blocked")
    # The allowed step still runs.
    assert _called(h, "light", "turn_on", "light.ok")


async def test_execute_plan_unrestricted_runs(agent, const_mod):
    h = _hass(const_mod)   # nothing blocked
    h.states.set("light.x", "off")
    out = await agent._exec_execute_plan(h, {"goal": "ok", "steps": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.x"},
    ]})
    await h.drain()
    res = json.loads(out)
    assert res["succeeded"] == 1
    assert _called(h, "light", "turn_on", "light.x")


# ── The universal seam + the SAFETY bypass ───────────────────────────────────

@pytest.fixture
def actuation(load):
    return load("actuation")


async def test_seam_refuses_denied_entity(actuation, const_mod):
    h = _hass(const_mod, block_control_entities=["switch.pump"])
    h.states.set("switch.pump", "off")
    ok, detail = await actuation.execute_actuator(
        h, capability="switch.turn_on", entity_id="switch.pump",
        domain="switch", service="turn_on", data={"entity_id": "switch.pump"},
        action="turn_on")
    await h.drain()
    assert ok is False
    assert "never-control" in detail.lower()
    assert not _called(h, "switch", "turn_on", "switch.pump")


async def test_seam_refuses_under_read_only(actuation, const_mod):
    h = _hass(const_mod, control_read_only=True)
    h.states.set("light.x", "off")
    ok, detail = await actuation.execute_actuator(
        h, capability="light.turn_on", entity_id="light.x",
        domain="light", service="turn_on", data={"entity_id": "light.x"},
        action="turn_on")
    await h.drain()
    assert ok is False
    assert not _called(h, "light", "turn_on", "light.x")


async def test_safety_actuator_bypasses_readonly_and_denylist(
        actuation, const_mod):
    """SAFETY-CRITICAL: a securing action (lock-up) still fires even though
    read-only is ON and the lock is on the never-control denylist. A
    discretionary setting must never hold a safety response."""
    h = _hass(const_mod, control_read_only=True,
              block_control_entities=["lock.front"])
    h.states.set("lock.front", "unlocked")
    ok = await actuation.execute_safety_actuator(
        h, capability="lock.lock", entity_id="lock.front",
        domain="lock", service="lock", action="lock")
    await h.drain()
    assert ok is True
    assert _called(h, "lock", "lock", "lock.front")


async def test_discretionary_lock_still_blocked_when_safety_is_not(
        actuation, const_mod):
    """The same lock that a safety action may secure is still refused for a
    discretionary actuation — the bypass is scoped to safety only."""
    h = _hass(const_mod, block_control_entities=["lock.front"])
    h.states.set("lock.front", "unlocked")
    ok, _ = await actuation.execute_actuator(
        h, capability="lock.lock", entity_id="lock.front",
        domain="lock", service="lock", data={"entity_id": "lock.front"},
        action="lock")
    await h.drain()
    assert ok is False
    assert not _called(h, "lock", "lock", "lock.front")
