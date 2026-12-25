"""M16 — call announcer (call_announcer.py).

When a phone-state sensor rings, JARVIS announces "<caller> is calling" — but
stays silent in sleep / quiet hours unless the caller is flagged urgent. It reads
a sensor; it never places or answers a call. Off by default.
"""
import pytest

from fakes import FakeHass, FakeState


@pytest.fixture
def ca(load):
    return load("call_announcer")


def _hass(cfg=None):
    h = FakeHass()
    if cfg is not None:
        h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


# ── enable switch (off by default) ──────────────────────────────────────────────

def test_disabled_by_default(ca):
    assert ca.enabled(_hass()) is False


def test_can_be_enabled(ca):
    assert ca.enabled(_hass({"call_announcer_enabled": True})) is True


# ── the core rule (acceptance test) ────────────────────────────────────────────

def test_decide_off(ca):
    ok, _ = ca.decide(enabled=False, sleeping=False, urgent=False)
    assert ok is False


def test_decide_awake_announces(ca):
    ok, _ = ca.decide(enabled=True, sleeping=False, urgent=False)
    assert ok is True


def test_decide_asleep_silent_unless_urgent(ca):
    assert ca.decide(enabled=True, sleeping=True, urgent=False)[0] is False
    assert ca.decide(enabled=True, sleeping=True, urgent=True)[0] is True


# ── urgent-caller matching ──────────────────────────────────────────────────────

def test_urgent_caller_match(ca):
    h = _hass({"call_announce_urgent": ["Mum", "Work"]})
    assert ca.is_urgent_caller(h, "Mum") is True
    assert ca.is_urgent_caller(h, "Mum (mobile)") is True      # substring
    assert ca.is_urgent_caller(h, "Spam Likely") is False
    assert ca.is_urgent_caller(h, "") is False


def test_urgent_caller_csv_config(ca):
    h = _hass({"call_announce_urgent": "Mum, 555-0100"})
    assert ca.is_urgent_caller(h, "555-0100") is True


def test_no_urgent_list(ca):
    assert ca.is_urgent_caller(_hass(), "Anyone") is False


# ── caller id extraction ────────────────────────────────────────────────────────

def test_caller_name_from_configured_attr(ca):
    st = FakeState("sensor.pixel_phone_state", "ringing", {"contact": "Alice"})
    assert ca.caller_name(st, "contact") == "Alice"


def test_caller_name_fallback_attr(ca):
    st = FakeState("sensor.pixel_phone_state", "ringing", {"caller": "Bob"})
    assert ca.caller_name(st) == "Bob"


def test_caller_name_absent(ca):
    st = FakeState("sensor.pixel_phone_state", "ringing", {})
    assert ca.caller_name(st) == ""


def test_announce_text(ca):
    assert ca.announce_text("Alice") == "Alice is calling."
    assert ca.announce_text("") == "There's an incoming call."


def test_is_ringing(ca):
    assert ca.is_ringing("ringing") and ca.is_ringing("RINGING")
    assert not ca.is_ringing("idle") and not ca.is_ringing(None)


# ── discovery ──────────────────────────────────────────────────────────────────

def test_discover_configured(ca):
    h = _hass({"call_announce_sensors": ["sensor.my_phone_state"]})
    assert ca._discover_sensors(h) == ["sensor.my_phone_state"]


def test_discover_auto(ca):
    h = _hass()
    h.states.set("sensor.pixel_phone_state", "idle")
    h.states.set("sensor.temperature", "21")
    assert ca._discover_sensors(h) == ["sensor.pixel_phone_state"]


# ── handle_ringing (decision + announce, injected sleep + announce) ─────────────

async def _run(ca, h, *, caller, sleeping):
    spoken = []

    async def _announce(hass, text, tts, speakers):
        spoken.append(text)
        return True   # async_announce returns a delivery bool; True = played

    res = await ca.handle_ringing(
        h, caller=caller, honorific="sir", tts_entity=None, speakers=[],
        sleeping=sleeping, announce=_announce)
    return res, spoken


async def test_handle_announce_failure_not_claimed_success(ca):
    # Regression: a silent non-delivery (announce returns False — no speaker /
    # engine) must NOT be reported as announced:True.
    h = _hass({"call_announcer_enabled": True})

    async def _announce(hass, text, tts, speakers):
        return False

    res = await ca.handle_ringing(
        h, caller="Bob", honorific="sir", tts_entity=None, speakers=[],
        sleeping=False, announce=_announce)
    assert res["announced"] is False and res["reason"] == "not_delivered"


async def test_handle_off(ca):
    res, spoken = await _run(ca, _hass(), caller="Bob", sleeping=False)
    assert res["announced"] is False and res["reason"] == "off" and spoken == []


async def test_handle_awake_announces(ca):
    h = _hass({"call_announcer_enabled": True})
    res, spoken = await _run(ca, h, caller="Bob", sleeping=False)
    assert res["announced"] is True and spoken == ["Bob is calling."]


async def test_handle_asleep_silent(ca):
    h = _hass({"call_announcer_enabled": True})
    res, spoken = await _run(ca, h, caller="Carol Jones", sleeping=True)
    assert res["announced"] is False and "sleep" in res["reason"] and spoken == []


async def test_handle_asleep_urgent_announces(ca):
    h = _hass({"call_announcer_enabled": True, "call_announce_urgent": ["Dave"]})
    res, spoken = await _run(ca, h, caller="Dave", sleeping=True)
    assert res["announced"] is True and res["urgent"] is True
    assert spoken == ["Dave is calling."]
