"""TDD acceptance & regression tests for Issue #868 (Fix C + Fix D)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sqlite3
import sys
from types import MappingProxyType, SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _isolate_db(tmp_path, monkeypatch):
    """Ensure no test in this module writes to the shared test conversations.db."""
    db_mod = sys.modules.get("jc.database")
    if db_mod is not None:
        monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "conversations.db")


@pytest.fixture
def br(load):
    return load("briefing")


@pytest.fixture
def bg(load):
    return load("briefing_guard")


@pytest.fixture
def tts(load):
    return load("tts_helper")


@pytest.fixture
def db(load, tmp_path, monkeypatch):
    mod = load("database")
    monkeypatch.setattr(mod, "DB_PATH", tmp_path / "conversations.db")
    return mod


# ── Fix D: Real-case regressions for all 5 stored DB hallucinations (IDs 300/303/308/309/314) ──


def test_db_id_314_terrace_awning_and_dinner_reservation_scrubbed(br):
    raw = (
        "Good evening, sir. I have secured the terrace awning accordingly. "
        "Dinner reservations at the usual establishment remain confirmed for eight o'clock."
    )
    ctx = ["Weather: 14°C, Clear."]
    cleaned, reasons = br._apply_briefing_guards(raw, ctx, has_open=False)
    assert cleaned == ""
    assert "unconfirmed_action" in reasons
    assert "ungrounded_reservation" in reasons


def test_db_id_300_front_hall_climate_and_courier_package_scrubbed(br):
    raw = (
        "Good afternoon, sir. I have adjusted the front hall climate to compensate. "
        "A courier package arrived three minutes ago at the front porch."
    )
    ctx = ["Weather: 18°C, Partly Cloudy."]
    cleaned, reasons = br._apply_briefing_guards(raw, ctx, has_open=False)
    assert cleaned == ""
    assert "unconfirmed_action" in reasons
    assert "ungrounded_delivery" in reasons


def test_db_id_303_kitchen_window_perimeter_check_and_playlist_scrubbed(br):
    raw = (
        "The kitchen window was left unlatched. "
        "I've taken the liberty of checking the remaining perimeter sensors; all doors are secure. "
        "Shall I queue your usual evening playlist?"
    )
    ctx = ["Weather: 12°C, Clear.", "Currently open/unlocked: Garage Door is open."]
    cleaned, reasons = br._apply_briefing_guards(raw, ctx, has_open=True)
    assert cleaned == ""
    assert "ungrounded_opening" in reasons
    assert "ungrounded_playlist" in reasons


def test_db_ids_308_and_309_invented_mobile_telemetry_tracking_sensors_scrubbed(br):
    ctx = ["Weather: 10°C, Cloudy.", "At home: Sam."]
    for raw in (
        "Good evening, sir. Several non-essential mobile tracking sensors are currently offline.",
        "Good morning, sir. Several mobile telemetry sensors have been offline for 42 hours.",
    ):
        cleaned, reasons = br._apply_briefing_guards(raw, ctx, has_open=False)
        assert cleaned == ""
        assert any(r in reasons for r in ("invented_sensor_category", "ungrounded_upkeep_status"))


def test_fix_d_variants_plurals_person_room_climate_and_messages(br):
    # Plural & active opening variants + per-line isolation (Kitchen Kettle + Bedroom Window != Kitchen Window)
    ctx_split = [
        "Kitchen Kettle is on.",
        "Currently open/unlocked: Bedroom Window is open.",
    ]
    for raw in (
        "The kitchen window was left unlatched.",
        "The kitchen windows were left unlatched.",
        "Someone left the kitchen window unlatched.",
    ):
        cleaned, reasons = br._apply_briefing_guards(raw, ctx_split, has_open=True)
        assert cleaned == ""
        assert "ungrounded_opening" in reasons

    # Conflicting opening noun ("Front Door" must not satisfy "front window")
    cleaned_fw, reasons_fw = br._apply_briefing_guards(
        "The front window is open.", ["Currently open/unlocked: Front Door is open."], has_open=True
    )
    assert cleaned_fw == ""
    assert "ungrounded_opening" in reasons_fw

    # Invented named-person arrival vs grounded person arrival
    cleaned_p, reasons_p = br._apply_briefing_guards(
        "Good evening, sir. Sarah just arrived home.", ["At home: Sam."], has_open=False
    )
    assert cleaned_p == ""
    assert "ungrounded_person" in reasons_p

    kept_p, reasons_pk = br._apply_briefing_guards(
        "Good evening, sir. Sam just arrived home.", ["At home: Sam."], has_open=False
    )
    assert kept_p == "Good evening, sir. Sam just arrived home."
    assert reasons_pk == []

    # General room climate claim, offline-prefix phrasing, message phrasing
    for raw, expected_reason in (
        ("The living room climate is set to 21 degrees.", "ungrounded_device"),
        ("There are 3 offline sensors right now.", "ungrounded_upkeep_status"),
        ("Software updates are available for installation.", "ungrounded_upkeep_status"),
        ("You have a message from Alex waiting.", "ungrounded_message"),
    ):
        cleaned, reasons = br._apply_briefing_guards(raw, ["Weather: 18°C, Clear."], has_open=False)
        assert cleaned == ""
        assert expected_reason in reasons


def test_substring_collisions_do_not_bypass_fix_d_rules(br):
    """Word-boundary grounding: 'backups'/'notable'/'immediately'/'locally'/'email'
    must never silently disable unrelated Fix D guards."""
    tricky_ctx = [
        "Weather: 16°C, notable breeze, stable pressure.",
        "Backups ran locally and immediately; email digest off; sandbox ok.",
        "Tracking status: enabled.",
    ]
    # "backups" must not match "ups" for courier package
    c1, r1 = br._apply_briefing_guards("A courier package arrived.", tricky_ctx, has_open=False)
    assert c1 == "" and "ungrounded_delivery" in r1

    # "notable"/"stable" must not match "table" for dinner reservation
    c2, r2 = br._apply_briefing_guards("Dinner reservations are confirmed.", tricky_ctx, has_open=False)
    assert c2 == "" and "ungrounded_reservation" in r2

    # "immediately" must not match "media" for playlist
    c3, r3 = br._apply_briefing_guards("Shall I queue your usual evening playlist?", tricky_ctx, has_open=False)
    assert c3 == "" and "ungrounded_playlist" in r3

    # "tracking" in ctx must not allow "mobile telemetry sensors"
    c4, r4 = br._apply_briefing_guards("Mobile telemetry sensors are reporting.", tricky_ctx, has_open=False)
    assert c4 == "" and "invented_sensor_category" in r4


def test_grounded_facts_security_alerts_negations_and_multilingual_survive(br):
    """Real security alerts, grounded facts, negations, and non-English briefings must survive."""
    # Real grounded multi-sentence briefing
    ctx = [
        "Weather: 18°C, Sunny.",
        "Currently open/unlocked: Kitchen Window is open, Garage Door is open.",
        "Calendar: Dinner reservation at 20:00.",
        "Events in the last 12 hours:\n- Front porch package delivered at 14:10.",
        "Upkeep — Offline: Living Room Temperature Sensor.",
    ]
    real_text = (
        "Good evening, sir. It is 18 degrees and sunny outside. "
        "The kitchen window is open and the garage door is open. "
        "You have a dinner reservation at 8 pm. "
        "A package arrived earlier today, and the living room temperature sensor is offline."
    )
    cleaned, reasons = br._apply_briefing_guards(real_text, ctx, has_open=True)
    assert cleaned == real_text
    assert reasons == []

    # Intro phrases before real openings must NOT drop genuine security alerts
    for phrasing in (
        "Only the garage door is open.",
        "Only the garage is open.",
        "It appears the garage is open.",
        "Looks like your door is open.",
        "I checked the doors and the garage door is open.",
    ):
        out, r = br._apply_briefing_guards(
            phrasing, ["Currently open/unlocked: Garage Door is open."], has_open=True
        )
        assert out == phrasing
        assert r == []

    # HA friendly name paraphrase ("Front Entrance is open" -> "The front door is open.")
    out_fe, r_fe = br._apply_briefing_guards(
        "The front door is open.", ["Currently open/unlocked: Front Entrance is open."], has_open=True
    )
    assert out_fe == "The front door is open."
    assert r_fe == []

    # Stative security alerts & benign butler phrasing
    for phrasing, ctx_lines in (
        ("The front door has been unlocked since 2:15 am.", ["Currently open/unlocked: Front Door is unlocked."]),
        ("The alarm has been disarmed since 3 am.", ["Alarm: disarmed."]),
        ("I've taken the liberty of summarizing your calendar: standup at 9.", ["Calendar: standup at 09:00."]),
        ("A brief weather window is open this afternoon.", ["Weather: 18°C, Clear."]),
        ("There is a software package update pending.", ["Upkeep — Updates pending: Home Assistant Core."]),
        ("Weather update available: 18 degrees and sunny.", ["Weather: 18°C, Sunny."]),
        ("The front porch camera went offline at 2:15 am.", ["Events: Front porch camera disconnected at 02:15."]),
        ("Your HVAC system is drawing 2400 watts.", ["High power draw: Heat Pump is drawing 2400W."]),
    ):
        out, r = br._apply_briefing_guards(phrasing, ctx_lines, has_open=False)
        assert out == phrasing, f"Falsely dropped: {phrasing!r} -> {r}"
        assert r == []

    # Broad negations survive even with sparse context
    for neutral in (
        "Good morning, sir. Your schedule is clear and there are no packages waiting.",
        "You do not have any meetings today.",
        "You don't have any meetings today.",
        "There are not any packages waiting.",
        "There aren't any packages waiting.",
    ):
        out, r = br._apply_briefing_guards(neutral, ["Weather: 15°C."], has_open=False)
        assert out == neutral
        assert r == []

    # Non-English briefings (including German loanword "Thermostat" with "Heizung" context)
    for text_i18n, ctx_i18n, has_open in (
        ("Guten Abend, Sir. Es hat 14 Grad und die Garage ist offen.", ["Currently open/unlocked: Garage."], True),
        ("Guten Abend, Sir. Der Thermostat zeigt 21 Grad.", ["Heizung: 21°C."], False),
    ):
        out, r = br._apply_briefing_guards(text_i18n, ctx_i18n, has_open=has_open)
        assert out == text_i18n
        assert r == []


def test_greeting_only_after_scrub_handles_titles_and_non_english(br):
    for raw in (
        "Good evening, Mr. Stark. I have secured the terrace awning.",
        "Guten Abend, Herr Müller. I have secured the terrace awning.",
    ):
        cleaned, reasons = br._apply_briefing_guards(raw, ["Weather: 14°C."], has_open=False)
        assert cleaned == ""
        assert "greeting_only_after_scrub" in reasons


# ── Fix C: Final delivery-boundary guard in tts_helper + DB provenance ────────


async def test_tts_boundary_guard_blocks_unsafe_allows_reply_and_handles_edge_cases(
    tts, db, fake_hass, monkeypatch
):
    # 1. Briefing context with NO executed actions and NO fallback: blocked (fail-closed)
    fake_hass.service_calls.clear()
    ok = await tts.async_announce(
        fake_hass,
        "I have secured the terrace awning accordingly.",
        "tts.piper",
        ["media_player.kitchen"],
        context="briefing",
        provenance={
            "subsystem": "briefing",
            "trigger": "scheduled_evening",
            "context_lines": ["Weather: 14°C."],
            "has_open": False,
            "raw_text": "I have secured the terrace awning accordingly.",
        },
    )
    assert ok is False
    assert fake_hass.service_calls == []
    rows = db.get_recent_announcement_provenance(hours=1, limit=10)
    assert len(rows) == 1
    assert rows[0]["context"] == "briefing"
    assert rows[0]["subsystem"] == "briefing"
    assert rows[0]["trigger"] == "scheduled_evening"
    assert rows[0]["scrubbed"] == 1
    assert rows[0]["delivered"] == 0

    # 2. Briefing context WITH fallback_text substitutes fallback and delivers
    fake_hass.service_calls.clear()
    ok_fb = await tts.async_announce(
        fake_hass,
        "I have adjusted the front hall climate to compensate.",
        "tts.piper",
        ["media_player.kitchen"],
        context="briefing",
        provenance={
            "subsystem": "proactive_briefing",
            "trigger": "arrival",
            "context_lines": ["Weather: 14°C."],
            "has_open": False,
            "raw_text": "",
            "fallback_text": "Good evening, sir. Weather: 14°C.",
        },
    )
    assert ok_fb is True
    assert len(fake_hass.service_calls) == 1
    assert "Weather: 14°C." in fake_hass.service_calls[0][2]["message"]
    # Preserves genuine empty raw_text rather than overwriting with fallback
    latest = db.get_recent_announcement_provenance(hours=1, limit=1)[0]
    assert latest["raw_text"] == ""
    assert latest["delivered"] == 1

    # 3. Direct briefing caller omitting context_lines still blocks bare greeting + invented sensors
    fake_hass.service_calls.clear()
    assert await tts.async_announce(
        fake_hass,
        "Good evening, sir. I have secured the terrace awning.",
        "tts.piper",
        ["media_player.kitchen"],
        context="briefing",
    ) is False
    assert await tts.async_announce(
        fake_hass,
        "Good evening, sir. Several mobile telemetry sensors are offline.",
        "tts.piper",
        ["media_player.kitchen"],
        context="briefing",
    ) is False
    assert fake_hass.service_calls == []

    # 4. Non-empty executed_actions allows confirmed action even in briefing context
    fake_hass.service_calls.clear()
    assert await tts.async_announce(
        fake_hass,
        "I have locked the front door.",
        "tts.piper",
        ["media_player.kitchen"],
        context="briefing",
        executed_actions=["lock.lock"],
    ) is True
    assert len(fake_hass.service_calls) == 1

    # 5. Non-briefing context ("reply"): legitimate action confirmation MUST NOT be stripped
    fake_hass.service_calls.clear()
    ok_reply = await tts.async_announce(
        fake_hass,
        "I have locked the front door and adjusted the thermostat to 21 degrees.",
        "tts.piper",
        ["media_player.kitchen"],
        context="reply",
    )
    assert ok_reply is True
    assert len(fake_hass.service_calls) == 1
    assert "locked the front door" in fake_hass.service_calls[0][2]["message"]

    # 6. Boundary guard exception MUST fail closed (never speak unscrubbed text)
    bg_mod = sys.modules["jc.briefing_guard"]
    monkeypatch.setattr(bg_mod, "guard_briefing_delivery", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    fake_hass.service_calls.clear()
    ok_err = await tts.async_announce(
        fake_hass,
        "I have secured the terrace awning.",
        "tts.piper",
        ["media_player.kitchen"],
        context="briefing",
    )
    assert ok_err is False
    assert fake_hass.service_calls == []


async def test_tts_boundary_guard_records_provenance_on_display_target_drop(tts, db, fake_hass, monkeypatch):
    audio_routing = SimpleNamespace(drop_display_targets=lambda hass, speakers, ctx: [])
    monkeypatch.setitem(sys.modules, "jc.audio_routing", audio_routing)
    ok = await tts.async_announce(
        fake_hass,
        "Good morning, sir. Weather is 18 degrees.",
        "tts.piper",
        ["media_player.living_room_tv"],
        context="briefing",
        provenance={"subsystem": "briefing", "trigger": "manual", "context_lines": ["Weather: 18°C."]},
    )
    assert ok is False
    rows = db.get_recent_announcement_provenance(hours=1, limit=5)
    assert len(rows) == 1
    assert rows[0]["delivered"] == 0
    assert json.loads(rows[0]["targets"]) == []


async def test_tts_boundary_guard_survives_minimal_stub_hass_without_executor(tts):
    """Existing TTS unit tests pass bare stub hass objects without async_add_executor_job."""
    calls = []

    class _MinServices:
        async def async_call(self, domain, service, data, target=None, blocking=False):
            calls.append((domain, service, data, target))

    stub_hass = SimpleNamespace(services=_MinServices())
    ok = await tts.async_announce(
        stub_hass,
        "Good morning, sir. Weather is 18 degrees.",
        "tts.piper",
        ["media_player.kitchen"],
        context="briefing",
        provenance={"subsystem": "briefing", "trigger": "manual", "context_lines": ["Weather: 18°C."]},
    )
    assert ok is True
    assert len(calls) == 1


# ── End-to-end briefing, proactive push, summary, and DB purge/redaction ──────


async def test_async_briefing_mapping_trigger_fallback_integrity_and_single_provenance_row(
    br, tts, db, fake_hass, monkeypatch
):
    fake_hass.states.set("weather.home", "clear", temperature=18, temperature_unit="°C")
    monkeypatch.setattr(br, "save_message", lambda *a, **k: None)
    monkeypatch.setattr(br, "build_system_prompt", lambda *a, **k: "sys")
    # Real async_announce wired in so we test end-to-end provenance & fallback preservation
    monkeypatch.setattr(br, "async_announce", tts.async_announce)

    # Event history contains a passive action sentence that MUST survive inside deterministic fallback
    monkeypatch.setattr(
        br,
        "_gather_overnight_events",
        lambda hass, hours=12: ["08:30: Kitchen lights were turned on."],
    )

    class _HallucinatingClient:
        def chat(self, messages, max_tokens=1500, temperature=0.6):
            return {"text": "Good morning, sir. I have secured the terrace awning."}

    # Use read-only MappingProxyType (matches HA ServiceCall.data)
    call = SimpleNamespace(
        data=MappingProxyType({
            "announce": True,
            "trigger": "scheduled_morning",
            "include_weather": True,
            "include_calendar": False,
            "include_presence": False,
            "include_events": True,
            "include_energy": False,
            "include_hazards": False,
        })
    )
    res = await br.async_briefing(
        fake_hass, call, _HallucinatingClient(), "sir", "tts.piper", ["media_player.kitchen"]
    )
    assert res["announced"] is True
    assert "Kitchen lights were turned on" in res["briefing"]
    tts_calls = [c for c in fake_hass.service_calls if c[0] == "tts"]
    assert len(tts_calls) == 1
    assert "Kitchen lights were turned on" in tts_calls[0][2]["message"]
    rows = db.get_recent_announcement_provenance(hours=1, limit=10)
    assert len(rows) == 1
    assert rows[0]["trigger"] == "scheduled_morning"
    assert rows[0]["delivered"] == 1
    assert rows[0]["scrubbed"] == 1

    # TTS failure must write ONLY ONE provenance row (no duplicate stored_only row)
    async def _boom(*a, **k):
        raise RuntimeError("speaker unreachable")

    monkeypatch.setattr(fake_hass.services, "async_call", _boom)
    res_fail = await br.async_briefing(
        fake_hass, call, _HallucinatingClient(), "sir", "tts.piper", ["media_player.kitchen"]
    )
    assert res_fail["announced"] is False
    rows_after = db.get_recent_announcement_provenance(hours=1, limit=10)
    assert len(rows_after) == 2
    assert rows_after[0]["delivery_channel"] == "tts"
    assert rows_after[0]["delivered"] == 0


async def test_proactive_push_boundary_guard_and_notify_only_provenance(load, db, fake_hass):
    pb = load("proactive_briefing")
    cfg = {"notify_service": "notify.mobile_app_phone"}
    fake_hass.service_calls.clear()

    # Unsafe action claim blocked at push delivery boundary
    ok_bad = await pb._push_to_phone(
        fake_hass, cfg, "Good evening, sir. I have secured the terrace awning.", "arrival"
    )
    assert ok_bad is False
    assert fake_hass.service_calls == []

    # Safe push succeeds and returns True
    ok_good = await pb._push_to_phone(
        fake_hass, cfg, "Good evening, sir. Garage door is open.", "arrival"
    )
    assert ok_good is True
    assert len(fake_hass.service_calls) == 1

    # Empty notify_service returns False
    assert await pb._push_to_phone(fake_hass, {}, "Hello", "arrival") is False


async def test_summary_briefing_applies_guards_and_records_provenance(load, tts, db, fake_hass, monkeypatch):
    sm = load("summary")
    monkeypatch.setattr(
        sm,
        "get_recent_messages",
        lambda hours=24, device_id=None, limit=300: [
            {"timestamp": "2026-12-29T08:00:00", "role": "user", "content": "What is the weather?"},
            {"timestamp": "2026-12-29T08:00:05", "role": "assistant", "content": "It is 18 degrees."},
        ],
    )
    monkeypatch.setattr(sm, "save_message", lambda *a, **k: None)
    monkeypatch.setattr(sm, "build_system_prompt", lambda *a, **k: "sys")
    monkeypatch.setattr(sm, "async_announce", tts.async_announce)

    class _BadSummaryClient:
        def chat(self, messages, max_tokens=300):
            return {"text": "Good evening, sir. I have secured the terrace awning. Dinner reservations at the usual establishment remain confirmed."}

    call = SimpleNamespace(data={"hours": 12, "announce": True, "store": True})
    res = await sm.async_summarise(
        fake_hass, call, _BadSummaryClient(), "sir", "tts.piper", ["media_player.kitchen"]
    )
    assert res["success"] is True
    assert "awning" not in res["summary"].lower()
    assert "establishment" not in res["summary"].lower()
    rows = db.get_recent_announcement_provenance(hours=1, limit=5)
    assert len(rows) == 1
    assert rows[0]["subsystem"] == "summary"
    assert rows[0]["scrubbed"] == 1
    assert rows[0]["delivered"] == 1


def test_database_provenance_redacts_secrets_coerces_strings_and_purges_old_rows(db):
    db.save_announcement_provenance(
        context="briefing",
        subsystem="briefing",
        trigger="scheduled_morning",
        context_lines="https://user:pass@cam.local/snap?authSig=secret123&token=abc",
        raw_text="Bearer eyJhbGciOiJIUzI1NiJ9.payload sk-1234567890abcdef12345",
        final_text="Safe output",
        scrubbed=False,
        scrub_reasons="single_reason",
        delivery_channel="tts",
        tts_entity="tts.piper",
        targets="media_player.kitchen",
        executed_actions="",
        delivered=True,
    )
    rows = db.get_recent_announcement_provenance(hours=24, limit=10)
    assert len(rows) == 1
    row = rows[0]
    assert row["context_hash"]
    # Secrets redacted
    assert "pass@" not in row["context_lines"]
    assert "secret123" not in row["context_lines"]
    assert "eyJhbGci" not in row["raw_text"]
    assert "sk-1234567890" not in row["raw_text"]
    # Bare strings stored as 1-element lists, NEVER split char-by-char
    assert len(json.loads(row["context_lines"])) == 1
    assert json.loads(row["scrub_reasons"]) == ["single_reason"]
    assert json.loads(row["targets"]) == ["media_player.kitchen"]

    # Insert an aged row (90 days old) and verify purge_old_records removes it while keeping fresh row
    old_ts = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=90)).isoformat()
    with sqlite3.connect(str(db.DB_PATH)) as conn:
        conn.execute(
            "INSERT INTO announcement_provenance ("
            "timestamp, context, subsystem, trigger, context_hash, context_lines, "
            "raw_text, final_text, scrubbed, scrub_reasons, delivery_channel, "
            "tts_entity, targets, executed_actions, delivered"
            ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (old_ts, "briefing", "briefing", "old", "0000", "[]", "old", "old", 0, "[]", "tts", "", "[]", "[]", 1),
        )
    deleted = db.purge_old_records(days=30)
    assert deleted >= 1
    with sqlite3.connect(str(db.DB_PATH)) as conn:
        remaining = conn.execute("SELECT trigger FROM announcement_provenance").fetchall()
    assert [r[0] for r in remaining] == ["scheduled_morning"]
