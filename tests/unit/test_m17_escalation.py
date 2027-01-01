"""M17 — emergency escalation ladder (escalation.py).

An unacknowledged critical hazard / confirmed intrusion reaches owner-defined
*outside* contacts, repeat-until-answered, through the M16 comms seams. Off by
default. Deterministic (no model), so every case here runs with the cloud down.

The reach seam (``send``) and the acknowledgement check (``ack_check``) are
injected, so no SIP/SMS transport or Home Assistant is needed.
"""
from datetime import datetime, timedelta

import pytest

from fakes import FakeHass


@pytest.fixture
def esc(load, tmp_path):
    mod = load("escalation")
    mod.DB_PATH = tmp_path / "escalation.db"
    return mod


def _hass(cfg=None):
    h = FakeHass()
    base = {
        "escalation_enabled": True,
        "escalation_step_seconds": 30,
        "escalation_max_rounds": 3,
        "emergency_contacts": [
            {"name": "Neighbour", "transport": "sms", "address": "+15550001111"},
            {"name": "Son", "transport": "call", "address": "+15550002222"},
        ],
    }
    if cfg is not None:
        base.update(cfg)
    h.data["jarvis"] = {"e": {"runtime_config": base}}
    return h


def _capturing_send():
    sent = []

    async def _send(hass, contact, message):
        sent.append({"contact": contact["name"], "transport": contact["transport"],
                     "message": message})
        return {"contact": contact["name"], "transport": contact["transport"], "ok": True}

    return sent, _send


# ── config / enable ──────────────────────────────────────────────────────────

def test_disabled_by_default(esc):
    assert esc.escalation_enabled(FakeHass()) is False


def test_can_enable(esc):
    assert esc.escalation_enabled(_hass()) is True


def test_step_and_rounds_bounded(esc):
    h = _hass({"escalation_step_seconds": 2, "escalation_max_rounds": 999})
    assert esc.step_seconds(h) == esc.MIN_STEP_SECONDS
    assert esc.max_rounds(h) == esc.MAX_ROUNDS_CAP


def test_contacts_normalise_and_drop_bad(esc):
    h = _hass({"emergency_contacts": [
        {"name": "Ok", "transport": "SMS", "address": " +1555 "},
        {"name": "NoAddr", "transport": "sms", "address": ""},
        {"name": "BadTransport", "transport": "carrier-pigeon", "address": "x"},
        {"transport": "notify", "address": "notify.x"},     # name defaults to address
    ]})
    got = esc.contacts(h)
    assert [c["name"] for c in got] == ["Ok", "notify.x"]
    assert got[0]["transport"] == "sms" and got[0]["address"] == "+1555"


def test_contacts_accept_panel_map_shape(esc):
    # The panel saves {address: transport}; name defaults to the address.
    h = _hass({"emergency_contacts": {"+15550001111": "sms",
                                      "notify.mobile_app_x": "notify"}})
    got = esc.contacts(h)
    assert {c["address"]: c["transport"] for c in got} == {
        "+15550001111": "sms", "notify.mobile_app_x": "notify"}
    assert got[0]["name"] == got[0]["address"]


# ── arming ───────────────────────────────────────────────────────────────────

def test_arm_noop_when_disabled(esc):
    h = _hass({"escalation_enabled": False})
    assert esc.arm(h, alert_key="intrusion", kind="intrusion", message="x")["armed"] is False


def test_arm_noop_without_contacts(esc):
    h = _hass({"emergency_contacts": []})
    assert esc.arm(h, alert_key="intrusion", kind="intrusion", message="x") == {
        "armed": False, "reason": "no_contacts"}


def test_arm_creates_ladder(esc):
    h = _hass()
    base = datetime(2026, 12, 22, 9, 0, 0)
    res = esc.arm(h, alert_key="intrusion", kind="intrusion",
                  message="Possible intrusion", now=base)
    assert res["armed"] is True
    active = esc.store_active()
    assert len(active) == 1 and active[0]["alert_key"] == "intrusion"
    # First outside reach is one grace window out, not immediate.
    assert res["first_reach_at"] == (base + timedelta(seconds=30)).isoformat()


def test_arm_is_idempotent_per_alert(esc):
    h = _hass()
    k = esc.hazard_alert_key("smoke", "sensor.kitchen")
    first = esc.arm(h, alert_key=k, kind="hazard", message="Smoke")
    second = esc.arm(h, alert_key=k, kind="hazard", message="Smoke again")
    assert first["id"] == second["id"]
    assert len(esc.store_active()) == 1


# ── the tick: reach, repeat, stop ──────────────────────────────────────────────

async def test_not_due_before_grace_window(esc):
    h = _hass()
    base = datetime(2026, 12, 22, 9, 0, 0)
    esc.arm(h, alert_key="intrusion", kind="intrusion", message="x", now=base)
    sent, send = _capturing_send()
    out = await esc.async_fire_due(h, now=base + timedelta(seconds=5),
                                   ack_check=lambda *_: False, send=send)
    assert out["due"] == 0 and sent == []


async def test_reaches_all_contacts_within_configured_time(esc):
    # Acceptance: an unacknowledged alert reaches the first outside contact
    # within the configured window, with all models down (send is deterministic).
    h = _hass()
    base = datetime(2026, 12, 22, 9, 0, 0)
    esc.arm(h, alert_key="hazard:smoke:sensor.k", kind="hazard",
            message="Smoke in the kitchen", now=base)
    sent, send = _capturing_send()
    out = await esc.async_fire_due(h, now=base + timedelta(seconds=31),
                                   ack_check=lambda *_: False, send=send)
    assert out["reached"] == 1
    assert {s["contact"] for s in sent} == {"Neighbour", "Son"}
    # The message carries the non-emergency-services disclaimer.
    assert "not an emergency service" in sent[0]["message"]


async def test_ack_stops_the_ladder(esc):
    # Acknowledgement at any step stops it — and nobody outside is reached.
    h = _hass()
    base = datetime(2026, 12, 22, 9, 0, 0)
    esc.arm(h, alert_key="intrusion", kind="intrusion", message="x", now=base)
    sent, send = _capturing_send()
    out = await esc.async_fire_due(h, now=base + timedelta(seconds=31),
                                   ack_check=lambda *_: True, send=send)
    assert out["resolved"] == 1 and sent == []
    assert esc.store_active() == []


async def test_placed_call_is_not_an_acknowledgement(esc):
    # send "succeeds" every round, but ack_check stays False → the ladder keeps
    # going and never treats a sent message as an ack.
    h = _hass()
    base = datetime(2026, 12, 22, 9, 0, 0)
    esc.arm(h, alert_key="intrusion", kind="intrusion", message="x", now=base)
    sent, send = _capturing_send()
    t = base
    for _ in range(2):
        t += timedelta(seconds=31)
        await esc.async_fire_due(h, now=t, ack_check=lambda *_: False, send=send)
    # Still active after two successful send rounds.
    assert len(esc.store_active()) == 1
    assert len(sent) == 4          # 2 contacts × 2 rounds


async def test_rounds_exhausted_resolves(esc):
    h = _hass({"escalation_max_rounds": 2})
    base = datetime(2026, 12, 22, 9, 0, 0)
    esc.arm(h, alert_key="intrusion", kind="intrusion", message="x", now=base)
    sent, send = _capturing_send()
    t = base
    for _ in range(3):             # round 1, round 2, then exhausted
        t += timedelta(seconds=31)
        await esc.async_fire_due(h, now=t, ack_check=lambda *_: False, send=send)
    active = esc.store_active()
    assert active == []
    assert len(sent) == 4          # reached on rounds 1 and 2 only, not the 3rd


async def test_disarm_resolves(esc):
    h = _hass()
    esc.arm(h, alert_key="intrusion", kind="intrusion", message="x")
    assert esc.disarm(h, "intrusion")["disarmed"] is True
    assert esc.store_active() == []


async def test_escalation_event_journaled(esc):
    h = _hass()
    base = datetime(2026, 12, 22, 9, 0, 0)
    esc.arm(h, alert_key="intrusion", kind="intrusion", message="x", now=base)
    _, send = _capturing_send()
    await esc.async_fire_due(h, now=base + timedelta(seconds=31),
                             ack_check=lambda *_: False, send=send)
    kinds = [e for (name, e) in h.bus.fired if name == "jarvis_escalation"]
    assert kinds and kinds[0]["action"] == "reached" and kinds[0]["round"] == 1


# ── restart survival ───────────────────────────────────────────────────────────

async def test_survives_restart(esc):
    # Arm, then simulate a restart by rereading the store from a fresh hass.
    h = _hass()
    base = datetime(2026, 12, 22, 9, 0, 0)
    esc.arm(h, alert_key="hazard:water:sensor.base", kind="hazard",
            message="Water leak", now=base)
    # A brand-new hass (as after a reload) still sees the due ladder and fires it.
    h2 = _hass()
    sent, send = _capturing_send()
    out = await esc.async_fire_due(h2, now=base + timedelta(seconds=31),
                                   ack_check=lambda *_: False, send=send)
    assert out["reached"] == 1 and len(sent) == 2


# ── default ack check wiring ────────────────────────────────────────────────────

def test_default_ack_check_intrusion(esc, monkeypatch):
    # default_ack_check(intrusion) delegates to intrusion.is_acknowledged().
    # Monkeypatch it so the check is independent of the global ack clock/state.
    from jc import intrusion
    monkeypatch.setattr(intrusion, "is_acknowledged", lambda: True)
    assert esc.default_ack_check(_hass(), "intrusion", "intrusion") is True
    monkeypatch.setattr(intrusion, "is_acknowledged", lambda: False)
    assert esc.default_ack_check(_hass(), "intrusion", "intrusion") is False


def test_default_ack_check_hazard_via_manager(esc, monkeypatch):
    from jc import hazard_situation

    class _Mgr:
        def __init__(self, acked):
            self._acked = acked
        def active_hazards(self):
            return [{"hazard_kind": "smoke", "sensor_id": "sensor.k",
                     "acknowledged": self._acked}]

    h = _hass()
    key = esc.hazard_alert_key("smoke", "sensor.k")
    monkeypatch.setattr(hazard_situation, "_get_lifecycle_manager", lambda _h: _Mgr(False))
    assert esc.default_ack_check(h, "hazard", key) is False
    monkeypatch.setattr(hazard_situation, "_get_lifecycle_manager", lambda _h: _Mgr(True))
    assert esc.default_ack_check(h, "hazard", key) is True


def test_default_ack_check_hazard_gone_is_resolved(esc, monkeypatch):
    from jc import hazard_situation

    class _Empty:
        def active_hazards(self):
            return []   # episode cleared → nothing to escalate

    h = _hass()
    key = esc.hazard_alert_key("smoke", "sensor.k")
    monkeypatch.setattr(hazard_situation, "_get_lifecycle_manager", lambda _h: _Empty())
    assert esc.default_ack_check(h, "hazard", key) is True


def test_parse_alert_key(esc):
    assert esc.parse_alert_key("hazard:smoke:sensor.kitchen_1") == (
        "hazard", "smoke", "sensor.kitchen_1")
    assert esc.parse_alert_key("intrusion") == ("intrusion", "", "")

# ── Home Assistant callback thread-safety ─────────────────────────────────────

async def test_escalation_watcher_tick_is_marked_as_ha_callback(esc):
    h = _hass()
    captured = {}

    def tracker(cb):
        captured["callback"] = cb
        return lambda: None

    watcher = esc.EscalationWatcher(h, tracker=tracker)
    await watcher.async_start()

    tick = captured["callback"]
    assert getattr(tick, "_hass_callback", False) is True

    tick(None)
    assert len(h._tasks) == 1
    h.close_pending()

