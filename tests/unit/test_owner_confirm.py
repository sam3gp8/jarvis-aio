"""The user's own yes, decided in code. The model may propose a home-setup change
or a call to an unsaved number; only the user's next message can approve it, and
only after JARVIS has asked them that exact question."""
import json
import types

import pytest

from fakes import FakeHass


Q = "Rename it to 'Studio'. Shall I go ahead?"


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


def _me(oc, conversation="c1", user="u1", device=""):
    return oc.Speaker(conversation, user, device)


def _propose(oc, ran=None, question=Q):
    async def run():
        ran.append(question)
        return True, "Done."
    return oc.propose(question, "rename", run)


def _asked(oc, me, who=None, ran=None):
    turn = oc.begin_turn(me, who)
    assert _propose(oc, ran if ran is not None else []) == ""
    return oc.ask(turn, "Certainly.")


async def test_yes_on_the_next_turn_runs_it_once(oc):
    ran, me = [], _me(oc)
    assert _asked(oc, me, ran=ran) == "Certainly. " + Q
    assert ran == []
    held = oc.take_reply(me, "Yes, please.")
    assert await held.run() == (True, "Done.") and ran == [Q]
    assert oc.take_reply(me, "yes") is None


@pytest.mark.parametrize("reply", [
    "I can't rename it to Studio. Want me to turn the lights off instead?",
    "Studio has been created. Anything else?",
    Q + " Or shall I dim the lights?",
])
def test_the_real_question_is_always_the_last_thing_asked(oc, reply):
    turn = oc.begin_turn(_me(oc))
    _propose(oc)
    assert oc.ask(turn, reply) == f"{reply} {Q}"


def test_a_question_already_asked_word_for_word_is_not_repeated(oc):
    turn = oc.begin_turn(_me(oc))
    _propose(oc)
    assert oc.ask(turn, "Sir: " + Q) == "Sir: " + Q


def test_nobody_to_ask(oc):
    assert _propose(oc) == oc.NOBODY_TO_ASK
    # An automation: a conversation, but no signed-in user and no voice device.
    assert oc.begin_turn(oc.Speaker("default")) is None
    assert _propose(oc) == oc.NOBODY_TO_ASK


def test_a_question_never_asked_cannot_be_approved(oc):
    oc.begin_turn(_me(oc))
    _propose(oc)
    assert oc.take_reply(_me(oc), "yes") is None


def test_only_one_action_can_wait(oc):
    turn = oc.begin_turn(_me(oc))
    assert _propose(oc) == ""
    assert _propose(oc, question="Create A1. Shall I?") == oc.ONE_AT_A_TIME
    assert oc.ask(turn, "").endswith(Q)
    assert oc.take_reply(_me(oc), "yes").question == Q


@pytest.mark.parametrize("said", ["no", "yes but call it Den", "turn on the lights",
                                  "yesterday", ""])
def test_anything_but_a_plain_yes_drops_it(oc, said):
    _asked(oc, _me(oc))
    assert oc.take_reply(_me(oc), said) is None
    assert oc.take_reply(_me(oc), "yes") is None


@pytest.mark.parametrize("said", ["Ja", "Oui!", "sí", "да", "好的", "yes, Jarvis"])
def test_yes_in_other_languages(oc, said):
    assert oc.is_yes(said)


@pytest.mark.parametrize("other", [("c2", "u1", ""), ("c1", "u2", ""), ("c1", "", "sat")])
def test_a_yes_from_elsewhere_does_not_count(oc, other):
    _asked(oc, _me(oc))
    assert oc.take_reply(oc.Speaker(*other), "yes") is None


@pytest.mark.parametrize("answerer", ["guest", ""])
def test_another_or_unrecognised_voice_does_not_count(oc, answerer):
    _asked(oc, _me(oc), _who("sam"))
    assert oc.take_reply(_me(oc), "yes", _who(answerer)) is None


def test_a_later_overlapping_reply_replaces_the_question(oc):
    first = oc.begin_turn(_me(oc))
    _propose(oc)
    second = oc.Turn(_me(oc))
    oc.ask(first, "")
    assert oc.ask(second, "Shall I turn on the lights?") == "Shall I turn on the lights?"
    assert oc.take_reply(_me(oc), "yes") is None


def test_too_late_or_moved_on(oc, monkeypatch):
    _asked(oc, _me(oc))
    oc.discard_user("u1")
    assert oc.take_reply(_me(oc), "yes") is None
    _asked(oc, _me(oc))
    now = oc.time.monotonic()
    monkeypatch.setattr(oc.time, "monotonic", lambda: now + oc.TTL_S + 1)
    assert oc.take_reply(_me(oc), "yes") is None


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

    live = oc.begin_turn(_me(oc))
    out = json.loads(await agent._exec_administer_home(FakeHass(), args))
    assert out["needs_confirmation"] and applied == []
    oc.ask(live, out["ask_user"])
    ok, said = await oc.take_reply(_me(oc), "yes").run()
    assert applied == [("rename_area", "Playroom", "Studio")]
    assert ok and said == "Done. Renamed the area to 'Studio'."


async def test_setup_change_rechecks_the_switch_when_approved(agent, oc, load, monkeypatch):
    admin = load("home_admin")
    monkeypatch.setattr(admin, "write_enabled", lambda hass: True)
    live = oc.begin_turn(_me(oc))
    out = json.loads(await agent._exec_administer_home(
        FakeHass(), {"op": "create_area", "name": "Den"}))
    oc.ask(live, out["ask_user"])
    monkeypatch.setattr(admin, "write_enabled", lambda hass: False)
    ok, said = await oc.take_reply(_me(oc), "yes").run()
    assert not ok and said.startswith("I couldn't do that")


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

    live = oc.begin_turn(_me(oc))
    out = json.loads(await agent._exec_place_call(hass, args))
    assert hass.service_calls == []
    assert "Running late" in oc.ask(live, "Shall I call 555-111-2222?")
    assert "5551112222" not in oc._PENDING[_me(oc)].label
    assert (await oc.take_reply(_me(oc), "yes").run())[1].startswith("Calling")
    assert len(hass.service_calls) == 1
    sip.reset_for_tests()
