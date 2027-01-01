"""Driving Mode (v7.89.0) — routing decisions + car_ui payload augmentation.

Pure logic, so it runs without a Home Assistant runtime: the module reads only
the resolved config dict and hass.states, both faked. Loaded under the synthetic
`jc` package (conftest) so its `from .const import ...` resolves.
"""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fakes import FakeHass

COMP = Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"


@pytest.fixture
def dm():
    key = "jc.driving_mode"
    if key in sys.modules:
        del sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, COMP / "driving_mode.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def _hass_with_car(state="on", eid="binary_sensor.pixel_9_pro_android_auto"):
    h = FakeHass()
    h.states.set(eid, state, friendly_name="Pixel 9 Pro Android Auto")
    return h


# ── category mapping ─────────────────────────────────────────────────────────
def test_category_for_maps_known_kinds(dm):
    assert dm.category_for("anticipation_departure") == dm.CAT_TRAVEL
    assert dm.category_for("anticipation_commute") == dm.CAT_TRAVEL
    assert dm.category_for("intrusion_confirmed") == dm.CAT_SECURITY
    assert dm.category_for("freeze_critical") == dm.CAT_SECURITY
    assert dm.category_for("scheduled") == dm.CAT_BRIEFING
    assert dm.category_for("camera") == dm.CAT_SECURITY
    # prefix fallback for un-enumerated members of a family
    assert dm.category_for("hazard_wildfire") == dm.CAT_SECURITY
    assert dm.category_for("departure_soon") == dm.CAT_TRAVEL
    # unknown → the catch-all, which never routes
    assert dm.category_for("some_new_thing") == dm.CAT_GENERAL
    assert dm.category_for("") == dm.CAT_GENERAL


# ── gating ───────────────────────────────────────────────────────────────────
def test_no_route_when_disabled(dm):
    hass = _hass_with_car()
    cfg = {"driving_mode_enabled": False, "driving_notify_travel": True}
    assert dm.should_route(hass, cfg, dm.CAT_TRAVEL) is False


def test_no_route_when_car_not_connected(dm):
    hass = _hass_with_car(state="off")
    cfg = {"driving_mode_enabled": True, "driving_notify_travel": True}
    assert dm.should_route(hass, cfg, dm.CAT_TRAVEL) is False


def test_no_route_when_category_off(dm):
    hass = _hass_with_car()
    cfg = {"driving_mode_enabled": True, "driving_notify_travel": False}
    assert dm.should_route(hass, cfg, dm.CAT_TRAVEL) is False


def test_general_category_never_routes(dm):
    hass = _hass_with_car()
    cfg = {"driving_mode_enabled": True}  # categories default on
    assert dm.should_route(hass, cfg, dm.CAT_GENERAL) is False


def test_route_when_enabled_connected_and_category_on(dm):
    hass = _hass_with_car()
    cfg = {"driving_mode_enabled": True}  # travel defaults on
    assert dm.should_route(hass, cfg, dm.CAT_TRAVEL) is True


# ── car-connection detection ─────────────────────────────────────────────────
def test_auto_discovers_android_auto_sensor(dm):
    hass = _hass_with_car()  # no sensor configured
    cfg = {"driving_mode_enabled": True}
    assert dm.is_car_connected(hass, cfg) is True
    assert any(e.endswith("_android_auto") for e in dm.car_sensors(hass, cfg))


def test_configured_sensor_wins_over_autodetect(dm):
    hass = FakeHass()
    hass.states.set("binary_sensor.car_link", "on", friendly_name="Car Link")
    cfg = {"driving_mode_enabled": True, "driving_car_sensor": "binary_sensor.car_link"}
    assert dm.car_sensors(hass, cfg) == ["binary_sensor.car_link"]
    assert dm.is_car_connected(hass, cfg) is True


def test_various_connected_state_strings(dm):
    for on_state in ("on", "connected", "home", "true"):
        hass = _hass_with_car(state=on_state)
        assert dm.is_car_connected(hass, {"driving_mode_enabled": True}) is True


# ── payload augmentation ─────────────────────────────────────────────────────
def test_augment_adds_car_ui_and_keeps_image(dm):
    hass = _hass_with_car()
    cfg = {"driving_mode_enabled": True}
    base = {"image": "/local/x.jpg", "attachment": {"url": "/local/x.jpg"}}
    out = dm.augment_data(hass, cfg, "anticipation_departure", base)
    assert out["car_ui"] is True
    assert out["importance"] == "high"
    assert out["channel"] == dm.DRIVING_CHANNEL
    # existing image keys preserved, input not mutated
    assert out["image"] == "/local/x.jpg"
    assert "car_ui" not in base


def test_augment_noop_when_not_routing(dm):
    hass = _hass_with_car(state="off")  # not connected
    cfg = {"driving_mode_enabled": True}
    base = {"image": "/local/x.jpg"}
    out = dm.augment_data(hass, cfg, "anticipation_departure", base)
    assert "car_ui" not in out
    assert out == base


def test_augment_general_kind_never_routes(dm):
    hass = _hass_with_car()
    cfg = {"driving_mode_enabled": True}
    out = dm.augment_data(hass, cfg, "some_unmapped_kind", None)
    assert out == {}


# ── suppress-home default ────────────────────────────────────────────────────
def test_suppress_home_audio_default_on(dm):
    assert dm.suppress_home_audio({}) is True
    assert dm.suppress_home_audio({"driving_suppress_home_audio": False}) is False


# ── Issue #872: iPhone / CarPlay support ─────────────────────────────────────
def test_auto_discovers_carplay_sensors_without_false_positives(dm):
    hass = FakeHass()
    hass.states.set("binary_sensor.pixel_9_android_auto", "off")
    hass.states.set("binary_sensor.sam_iphone_carplay", "on")
    hass.states.set("binary_sensor.guest_phone_car_play_connected", "off")
    hass.states.set("input_boolean.carplay_shortcut", "off")
    # Unrelated "car" / "driving" entities MUST NOT auto-detect (false positives)
    hass.states.set("binary_sensor.ev_car_charger", "on")
    hass.states.set("binary_sensor.car_in_garage", "on")
    hass.states.set("binary_sensor.phone_driving", "on")
    hass.states.set("input_boolean.phone_driving", "on")

    found = dm.discover_car_sensors(hass)
    assert found == [
        "binary_sensor.pixel_9_android_auto",
        "binary_sensor.sam_iphone_carplay",
        "binary_sensor.guest_phone_car_play_connected",
        "input_boolean.carplay_shortcut",
    ]
    cfg = {"driving_mode_enabled": True}
    assert dm.is_car_connected(hass, cfg) is True
    assert dm.should_route(hass, cfg, dm.CAT_TRAVEL) is True


def test_discover_car_sensors_deduplicates_preserving_first_seen_order(dm):
    dup_states = {
        "binary_sensor": [
            SimpleNamespace(entity_id="binary_sensor.iphone_carplay", state="on"),
            SimpleNamespace(entity_id="binary_sensor.pixel_android_auto", state="off"),
            SimpleNamespace(entity_id="binary_sensor.IPHONE_CARPLAY", state="on"),
        ],
        "input_boolean": [
            SimpleNamespace(entity_id="input_boolean.carplay_active", state="off"),
            SimpleNamespace(entity_id="input_boolean.carplay_active", state="off"),
        ],
    }
    hass = SimpleNamespace(
        states=SimpleNamespace(async_all=lambda domain=None: dup_states.get(domain, []))
    )
    assert dm.discover_car_sensors(hass) == [
        "binary_sensor.iphone_carplay",
        "binary_sensor.pixel_android_auto",
        "input_boolean.carplay_active",
    ]


def test_manual_input_boolean_driving_sensor_routes_when_configured(dm):
    hass = FakeHass()
    hass.states.set("input_boolean.phone_driving", "on", friendly_name="Phone Driving")
    cfg = {
        "driving_mode_enabled": True,
        "driving_car_sensor": "input_boolean.phone_driving",
    }
    assert dm.car_sensors(hass, cfg) == ["input_boolean.phone_driving"]
    assert dm.is_car_connected(hass, cfg) is True
    assert dm.should_route(hass, cfg, dm.CAT_BRIEFING) is True


def test_car_ui_fields_includes_ios_time_sensitive_push_and_fresh_dict(dm):
    a = dm.car_ui_fields()
    b = dm.car_ui_fields()
    # Android Auto keys preserved
    assert a["car_ui"] is True
    assert a["channel"] == dm.DRIVING_CHANNEL
    assert a["importance"] == "high"
    assert a["ttl"] == 0
    assert a["priority"] == "high"
    # Canonical HA mobile_app iOS interruption-level nested under data.push
    assert a["push"] == {"interruption-level": "time-sensitive"}
    assert "interruption-level" not in a
    # Fresh nested dict per call (no shared mutable state)
    a["push"]["badge"] = 99
    assert b["push"] == {"interruption-level": "time-sensitive"}


def test_augment_merges_existing_push_without_mutating_or_downgrading_critical(dm):
    hass = _hass_with_car(eid="binary_sensor.sam_iphone_carplay", state="on")
    cfg = {"driving_mode_enabled": True}

    # 1. Existing push keys (sound/badge) preserved alongside time-sensitive hint,
    #    without mutating caller's base_data["push"] dict.
    base_push = {"sound": "default", "badge": 1}
    base = {"image": "/api/jarvis/snap.jpg", "push": base_push}
    out = dm.augment_data(hass, cfg, "anticipation_departure", base)
    assert out["car_ui"] is True
    assert out["image"] == "/api/jarvis/snap.jpg"
    assert out["push"] == {
        "sound": "default",
        "badge": 1,
        "interruption-level": "time-sensitive",
    }
    assert base_push == {"sound": "default", "badge": 1}

    # 2. Explicit caller interruption-level (e.g. "critical" on an intrusion alert)
    #    MUST NOT be downgraded to "time-sensitive".
    crit_base = {"push": {"interruption-level": "critical", "sound": {"critical": 1, "volume": 1.0}}}
    crit_out = dm.augment_data(hass, cfg, "intrusion_confirmed", crit_base)
    assert crit_out["push"]["interruption-level"] == "critical"
    assert crit_out["push"]["sound"] == {"critical": 1, "volume": 1.0}
    assert crit_out["car_ui"] is True

    # 3. Malformed / non-dict push and empty/None interruption-level placeholders
    #    still receive the default "time-sensitive" hint.
    assert dm.augment_data(hass, cfg, "scheduled", {"push": None})["push"] == {
        "interruption-level": "time-sensitive",
    }
    assert dm.augment_data(hass, cfg, "scheduled", {"push": {"interruption-level": ""}})["push"] == {
        "interruption-level": "time-sensitive",
    }
    assert dm.augment_data(hass, cfg, "scheduled", {"push": {"interruption-level": None}})["push"] == {
        "interruption-level": "time-sensitive",
    }


async def test_cognitive_core_push_notification_augments_carplay_payload(dm, load):
    cc = load("cognitive_core")
    hass = _hass_with_car(eid="binary_sensor.sam_iphone_carplay", state="on")
    cfg = {
        "driving_mode_enabled": True,
        "driving_notify_travel": True,
        "notify_service": "notify.mobile_app_sam_iphone",
    }
    await cc._push_notification(
        hass, cfg, "Leave in 10 minutes for airport.", "anticipation_departure",
        sms=False,
    )
    assert len(hass.service_calls) == 1
    domain, service, payload = hass.service_calls[0]
    assert (domain, service) == ("notify", "mobile_app_sam_iphone")
    assert payload["data"]["car_ui"] is True
    assert payload["data"]["push"] == {"interruption-level": "time-sensitive"}


async def test_cognitive_core_notify_all_devices_uses_distinct_push_dicts(dm, load, monkeypatch):
    cc = load("cognitive_core")
    hass = _hass_with_car(eid="binary_sensor.sam_iphone_carplay", state="on")
    monkeypatch.setattr(
        hass.services,
        "async_services",
        lambda: {
            "notify": {
                "mobile_app_sam_iphone": object(),
                "mobile_app_pixel_9": object(),
            }
        },
        raising=False,
    )

    async def _noop_sms(*a, **k):
        return None

    monkeypatch.setattr(cc, "_text_owner_copy", _noop_sms)
    cfg = {"driving_mode_enabled": True, "driving_notify_security": True}
    await cc._notify_all_devices(
        hass, cfg, "Front door opened.", "intrusion_confirmed",
    )
    notify_calls = [c for c in hass.service_calls if c[0] == "notify"]
    assert len(notify_calls) == 2
    p0 = notify_calls[0][2]["data"]["push"]
    p1 = notify_calls[1][2]["data"]["push"]
    assert p0 == {"interruption-level": "time-sensitive"}
    assert p1 == {"interruption-level": "time-sensitive"}
    assert p0 is not p1


async def test_cognitive_core_emit_action_suppresses_home_audio_on_carplay(dm, load, monkeypatch):
    cc = load("cognitive_core")
    hass = _hass_with_car(eid="binary_sensor.sam_iphone_carplay", state="on")
    spoken = []
    pushed = []

    async def fake_announce(*args, **kwargs):
        spoken.append((args, kwargs))
        return True

    async def fake_push(*args, **kwargs):
        pushed.append((args, kwargs))

    monkeypatch.setattr(cc, "_push_notification", fake_push)
    tts_stub = SimpleNamespace(
        resolve_tts_for_context=lambda *a, **k: "tts.piper",
        async_announce=fake_announce,
    )
    audio_stub = SimpleNamespace(
        observer_speak_target=lambda *a, **k: (["media_player.kitchen"], "room"),
    )
    sleep_stub = SimpleNamespace(_in_quiet_hours=lambda *a, **k: False)
    monkeypatch.setitem(sys.modules, "jc.tts_helper", tts_stub)
    monkeypatch.setitem(sys.modules, "jc.audio_routing", audio_stub)
    monkeypatch.setitem(sys.modules, "jc.sleep_detection", sleep_stub)

    action = {
        "type": "anticipation_departure",
        "message": "Leave in 10 minutes.",
        "urgency": "medium",
    }

    # 1. Suppress home TTS ON (default) while CarPlay is connected -> push only
    cfg_suppress = {
        "driving_mode_enabled": True,
        "driving_notify_travel": True,
        "driving_suppress_home_audio": True,
        "notify_service": "notify.mobile_app_sam_iphone",
    }
    await cc._emit_action(hass, cfg_suppress, dict(action), sleeping=False)
    assert len(pushed) == 1
    assert spoken == []

    # 2. Suppress home TTS OFF while CarPlay is connected -> push AND speak
    cfg_speak = {**cfg_suppress, "driving_suppress_home_audio": False}
    await cc._emit_action(hass, cfg_speak, dict(action), sleeping=False)
    assert len(pushed) == 2
    assert len(spoken) == 1


async def test_proactive_briefing_push_to_phone_uses_real_driving_mode_for_carplay(dm, load):
    pb = load("proactive_briefing")
    hass = _hass_with_car(eid="binary_sensor.sam_iphone_carplay", state="on")
    cfg = {
        "driving_mode_enabled": True,
        "driving_notify_briefings": True,
        "notify_service": "notify.mobile_app_sam_iphone",
    }
    await pb._push_to_phone(hass, cfg, "Good morning, sir. Traffic is light.", "scheduled")
    assert len(hass.service_calls) == 1
    domain, service, payload = hass.service_calls[0]
    assert (domain, service) == ("notify", "mobile_app_sam_iphone")
    assert payload["data"]["car_ui"] is True
    assert payload["data"]["push"] == {"interruption-level": "time-sensitive"}


def test_driving_car_sensor_is_clearable_in_jarvis_config(load, tmp_path, monkeypatch):
    jc = load("jarvis_config")
    monkeypatch.setattr(jc, "CONFIG_PATH", tmp_path / "config.json")
    assert "driving_car_sensor" in jc.CLEARABLE_KEYS
    entry = SimpleNamespace(
        data={},
        options={"driving_car_sensor": "binary_sensor.phone_driving"},
    )
    jc.set_many({"driving_car_sensor": ""})
    eff = jc.effective_config(entry)
    assert eff["driving_car_sensor"] == ""
