"""Answer-the-phone policy (call_policy).

An inbound VoIP/SIP call turn is a caller whose identity is NOT verified. These
tests pin the safety ladder: off by default; once answering is on the default is
converse-only (no household context, no tools); hearing home status and
controlling the home are each a separate, explicit opt-in. Control implies the
owner trusts the caller, so it wins over info.
"""
import pytest


@pytest.fixture
def cp(load):
    return load("call_policy")


def _resolve(cp, monkeypatch, **cfg):
    # _opt reads panel runtime_config then jarvis_config; stub it to a plain dict
    # so the policy is exercised without a live hass.
    monkeypatch.setattr(cp, "_opt", lambda h, k, d=None: cfg.get(k, d))
    return cp.resolve(None)


def test_off_by_default(cp, monkeypatch):
    p = _resolve(cp, monkeypatch)
    assert p.mode == "off"
    # Fails closed: no tools, no context, no local engine.
    assert p.allowed_tools == frozenset()
    assert p.minimal_context is True
    assert p.skip_local is True


def test_enabled_only_is_converse_only(cp, monkeypatch):
    p = _resolve(cp, monkeypatch, answer_calls_enabled=True)
    assert p.mode == "safe"
    # No tools at all, and the household context is withheld from the prompt.
    assert p.allowed_tools == frozenset()
    assert p.minimal_context is True
    assert p.skip_local is True
    assert p.persona_note  # the model is told not to disclose household info


def test_info_tier_is_read_only(cp, monkeypatch):
    p = _resolve(cp, monkeypatch,
                 answer_calls_enabled=True, answer_calls_allow_info=True)
    assert p.mode == "info"
    assert p.allowed_tools is not None
    # Read-only lookups are allowed; nothing that actuates is.
    assert "get_home_summary" in p.allowed_tools
    for actuator in ("control_device", "bulk_control", "run_scene_or_script",
                     "press_button", "execute_plan"):
        assert actuator not in p.allowed_tools
    # Info callers may hear household status, so context is NOT withheld, but the
    # local engine is still skipped so a deterministic command can't actuate.
    assert p.minimal_context is False
    assert p.skip_local is True


def test_control_tier_is_full(cp, monkeypatch):
    p = _resolve(cp, monkeypatch,
                 answer_calls_enabled=True, answer_calls_allow_control=True)
    assert p.mode == "control"
    assert p.allowed_tools is None          # unrestricted
    assert p.minimal_context is False
    assert p.skip_local is False


def test_control_wins_over_info(cp, monkeypatch):
    p = _resolve(cp, monkeypatch, answer_calls_enabled=True,
                 answer_calls_allow_info=True, answer_calls_allow_control=True)
    assert p.mode == "control"


def test_opt_ins_do_nothing_while_answering_is_off(cp, monkeypatch):
    # Flipping the capability switches without enabling answering is inert.
    p = _resolve(cp, monkeypatch,
                 answer_calls_allow_info=True, answer_calls_allow_control=True)
    assert p.mode == "off"


def test_bool_coercion_from_strings(cp, monkeypatch):
    p = _resolve(cp, monkeypatch, answer_calls_enabled="true")
    assert p.mode == "safe"


def test_decline_text_reveals_nothing(cp):
    assert isinstance(cp.DECLINE_TEXT, str) and cp.DECLINE_TEXT.strip()
    # No unresolved honorific placeholder (the caller is not assumed to be the owner).
    assert "{honorific}" not in cp.DECLINE_TEXT


def test_resolve_fails_closed_on_error(cp, monkeypatch):
    def _boom(hass):
        raise RuntimeError("config unreadable")
    monkeypatch.setattr(cp, "enabled", _boom)
    p = cp.resolve(None)
    assert p.mode == "off"
