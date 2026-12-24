"""The user's own yes, decided in code. The model may propose a home-setup change
or a call to an unsaved number; only the user's next message can approve it, and
only after they've been told what it is."""
import json
import types

import pytest

from fakes import FakeHass


@pytest.fixture
def oc(load):
    mod = load("owner_confirm")
    mod._PENDING.clear()
    mod._TURN.set(None)
    yield mod
    mod._PENDING.clear()
    mod._TURN.set(None)


def _who(name):
    return types.SimpleNamespace(effective_subject=name)


def _propose(oc, ran, details=("Studio",)):
    async def run():
        ran.append(1)
        return "Done."
    return oc.propose("Rename it to 'Studio'. Shall I go ahead?", details, run)


async def test_yes_on_the_next_turn_runs_it_once(oc):
    ran = []
    live = oc.begin_turn("c1")
    assert _propose(oc, ran)
    assert oc.arm(live, "Rename it to Studio?") == "Rename it to Studio?"
    assert ran == []
    held = oc.take_reply("c1", "Yes, please.")
    assert await held.run() == "Done." and ran == [1]
    assert oc.take_reply("c1", "yes") is None


def test_no_user_in_the_conversation_cannot_propose(oc):
    assert _propose(oc, []) is False


def test_a_proposal_the_user_never_heard_cannot_be_approved(oc):
    oc.begin_turn("c1")
    _propose(oc, [])
    assert oc.take_reply("c1", "yes") is None


def test_missing_details_are_added_to_the_reply(oc):
    live = oc.begin_turn("c1")
    _propose(oc, [])
    said = oc.arm(live, "All sorted, sir.")
    assert said == "All sorted, sir. Rename it to 'Studio'. Shall I go ahead?"
    assert oc.take_reply("c1", "go ahead")


def test_missing_details_already_spoken_drops_it(oc):
    live = oc.begin_turn("c1")
    _propose(oc, [])
    oc.arm(live, "All sorted, sir.", already_spoken=True)
    assert oc.take_reply("c1", "yes") is None


def test_phone_number_is_matched_however_it_is_written(oc):
    live = oc.begin_turn("c1")
    _propose(oc, [], details=("+15555550142",))
    assert oc.arm(live, "Call 555-555-0142?") == "Call 555-555-0142?"
    live = oc.begin_turn("c1")
    _propose(oc, [], details=("+15555550142",))
    assert "Shall I" in oc.arm(live, "Call the number ending 0142?")


def test_an_entity_may_be_called_by_either_name(oc):
    live = oc.begin_turn("c1")
    _propose(oc, [], details=[("sensor.x1", "Attic Sensor")])
    assert oc.arm(live, "Hide the attic sensor?") == "Hide the attic sensor?"


@pytest.mark.parametrize("said", ["no", "yes but call it Den", "turn on the lights",
                                  "yesterday", ""])
def test_anything_but_a_plain_yes_drops_it(oc, said):
    live = oc.begin_turn("c1")
    _propose(oc, [])
    oc.arm(live, "Rename it to Studio?")
    assert oc.take_reply("c1", said) is None
    assert oc.take_reply("c1", "yes") is None


@pytest.mark.parametrize("said", ["Ja", "Oui!", "sí", "да", "好的", "yes, Jarvis"])
def test_yes_in_other_languages(oc, said):
    assert oc.is_yes(said)


def test_other_conversation_other_person_or_too_late(oc, monkeypatch):
    def ask():
        live = oc.begin_turn("c1", _who("sam"))
        _propose(oc, [])
        oc.arm(live, "Rename it to Studio?")
    ask()
    assert oc.take_reply("c2", "yes") is None
    assert oc.take_reply("c1", "yes", _who("guest")) is None
    ask()
    now = oc.time.monotonic()
    monkeypatch.setattr(oc.time, "monotonic", lambda: now + oc.TTL_S + 1)
    assert oc.take_reply("c1", "yes", _who("sam")) is None


def test_an_older_turn_cannot_arm_a_newer_proposal(oc):
    old = oc.begin_turn("c1")
    oc.begin_turn("c1")
    _propose(oc, [])
    oc.arm(old, "Studio")
    assert oc.take_reply("c1", "yes") is None


# ── the two tools ─────────────────────────────────────────────────────────────

@pytest.fixture
def agent(load, oc):
    return load("agent")


def _params(agent, tool):
    return next(t["function"]["parameters"]["properties"]
                for t in agent._scoped_tool_list(None)
                if t.get("function", {}).get("name") == tool)


@pytest.mark.parametrize("tool", ["administer_home", "place_call"])
def test_the_model_has_no_confirm_flag(agent, tool):
    assert "confirm" not in _params(agent, tool)


async def test_setup_change_ignores_a_model_supplied_confirm(agent, oc, load, monkeypatch):
    admin = load("home_admin")
    monkeypatch.setattr(admin, "write_enabled", lambda hass: True)
    applied = []

    async def apply(hass, op, params, **kw):
        applied.append((op, params["target"], params["new_name"]))
        return True, "Renamed the area to 'Studio'."
    monkeypatch.setattr(admin, "apply_write", apply)
    args = {"op": "rename_area", "target": "Playroom", "new_name": "Studio",
            "confirm": True}

    # Nobody there to ask: refused outright.
    out = json.loads(await agent._exec_administer_home(FakeHass(), args))
    assert out["refused"] and applied == []

    live = oc.begin_turn("c1")
    out = json.loads(await agent._exec_administer_home(FakeHass(), args))
    assert out["needs_confirmation"] and applied == []
    oc.arm(live, out["ask_user"])
    said = await oc.take_reply("c1", "yes").run()
    assert applied == [("rename_area", "Playroom", "Studio")]
    assert said == "Done. Renamed the area to 'Studio'."


async def test_setup_change_rechecks_the_switch_when_approved(agent, oc, load, monkeypatch):
    admin = load("home_admin")
    monkeypatch.setattr(admin, "write_enabled", lambda hass: True)
    live = oc.begin_turn("c1")
    out = json.loads(await agent._exec_administer_home(
        FakeHass(), {"op": "create_area", "name": "Den"}))
    oc.arm(live, out["ask_user"])
    monkeypatch.setattr(admin, "write_enabled", lambda hass: False)
    assert (await oc.take_reply("c1", "yes").run()).startswith("I couldn't do that")


async def test_unsaved_number_is_only_dialled_after_yes(agent, oc, load, monkeypatch):
    sip = load("sip_call")
    sip.reset_for_tests()
    cfg = {"sip_enabled": True, "sip_call_service": "voip.call"}
    monkeypatch.setattr(sip, "_opt", lambda h, k, d=None: cfg.get(k, d))
    hass = FakeHass()
    hass.services.register("voip", "call")
    args = {"to": "555-111-2222", "message": "Running late", "confirm": True}

    assert "error" in json.loads(await agent._exec_place_call(hass, args))
    assert hass.service_calls == []

    live = oc.begin_turn("c1")
    out = json.loads(await agent._exec_place_call(hass, args))
    assert hass.service_calls == []
    # Naming only the number isn't enough: the spoken message is part of it.
    assert "Running late" in oc.arm(live, "Shall I call 555-111-2222?")
    assert (await oc.take_reply("c1", "yes").run()).startswith("Calling")
    assert len(hass.service_calls) == 1
    sip.reset_for_tests()
