"""Regression tests for contributor-reported briefing bugs #884 and #885.

#884 — all-day calendar events were rendered "at 00:00" (spoken "midnight" after
       the #789 TTS humanization), and scheduled briefings never received the
       owner's curated household knowledge.
#885 — proactive arrival briefings reused the generic time-of-day opener, greeted
       non-resident person entities (e.g. a system/administrator account sharing
       a device_tracker with a real person), and let the LLM drop/alter weather
       units inconsistently between briefing paths.
"""
from types import SimpleNamespace
from types import MappingProxyType

import pytest


@pytest.fixture
def b(load):
    return load("briefing")


@pytest.fixture
def pb(load):
    module = load("proactive_briefing")
    module._SNAPSHOTS.clear()
    module._STATE = module._ProactiveState()
    yield module
    module._SNAPSHOTS.clear()
    module._STATE = module._ProactiveState()


def _event(entity_id, new_state, old_state=None):
    from homeassistant.core import Event
    return Event(data={
        "entity_id": entity_id, "new_state": new_state, "old_state": old_state,
    })


# ── #884 A: all-day calendar rendering ───────────────────────────────────────

def test_gather_calendar_all_day_not_midnight(b, fake_hass):
    # all_day flag set → "(all day)", never "at 00:00"
    fake_hass.states.set(
        "calendar.bins", "on",
        message="Garbage", start_time="2026-12-29 00:00:00", all_day=True)
    out = b._gather_calendar(fake_hass)
    assert out == ["Garbage (all day)"]
    assert all("00:00" not in line for line in out)


def test_gather_calendar_midnight_span_inferred_all_day(b, fake_hass):
    # some calendars omit all_day but emit a midnight→midnight span
    fake_hass.states.set(
        "calendar.recycle", "on",
        message="Recycling",
        start_time="2026-12-29 00:00:00", end_time="2026-12-30 00:00:00")
    assert b._gather_calendar(fake_hass) == ["Recycling (all day)"]


def test_gather_calendar_timed_event_keeps_clock_time(b, fake_hass):
    # a genuine timed event still reads its clock time
    fake_hass.states.set(
        "calendar.dentist", "on",
        message="Dentist",
        start_time="2026-12-29 09:30:00", end_time="2026-12-29 10:00:00")
    assert b._gather_calendar(fake_hass) == ["Dentist at 09:30"]


def test_gather_calendar_skips_off_and_incomplete(b, fake_hass):
    fake_hass.states.set("calendar.off", "off", message="Ignored",
                         start_time="2026-12-29 09:30:00")
    fake_hass.states.set("calendar.nomsg", "on", start_time="2026-12-29 09:30:00")
    assert b._gather_calendar(fake_hass) == []


# ── #885 C: forecast precipitation carries its unit ──────────────────────────

def test_fmt_forecast_day_precip_has_unit(b):
    s = b._fmt_forecast_day(
        {"condition": "rainy", "temperature": 19, "templow": 14,
         "precipitation": 1.6}, "tomorrow:", "°C", "mm")
    assert "precipitation 1.6mm" in s
    # a non-default precip unit flows through
    s2 = b._fmt_forecast_day({"temperature": 60, "precipitation": 0.2},
                             "today:", "°F", "in")
    assert "precipitation 0.2in" in s2


def test_unit_fidelity_instruction_mentions_units(b):
    assert "°C" in b.UNIT_FIDELITY_INSTRUCTION or "\u00b0C" in b.UNIT_FIDELITY_INSTRUCTION
    assert "mm" in b.UNIT_FIDELITY_INSTRUCTION


# ── #885 B: arrival/welcome greeting instruction ─────────────────────────────

def test_arrival_greeting_instruction_welcomes_by_name(b, fake_hass):
    out = b._arrival_greeting_instruction(fake_hass, "sir", "Joseph")
    assert "Welcome home" in out
    assert "Joseph" in out
    # a bare greeting is still a welcome, not a generic time-of-day opener
    bare = b._arrival_greeting_instruction(fake_hass, "sir", "")
    assert "Welcome home" in bare
    assert "Good evening" not in bare and "Good morning" not in bare


# ── #885 A: non-resident person entities excluded from arrival briefings ──────

def test_arrival_eligibility_gates_on_roster(pb, load, monkeypatch):
    fr = load("face_roster")
    # no residents flagged → any person arrival is eligible (zero regression)
    monkeypatch.setattr(fr, "residents", lambda: [])
    assert pb._arrival_person_is_eligible("My Home Administrator") is True
    # residents flagged → only a resident is eligible
    monkeypatch.setattr(fr, "residents", lambda: ["Joseph"])
    monkeypatch.setattr(fr, "is_resident", lambda n: n == "Joseph")
    assert pb._arrival_person_is_eligible("Joseph") is True
    assert pb._arrival_person_is_eligible("My Home Administrator") is False


@pytest.mark.asyncio
async def test_non_resident_arrival_skipped_without_consuming_cooldown(
        pb, load, fake_hass, monkeypatch):
    """The admin account flips to home a moment before the real resident; it must
    be skipped AND must not consume the arrival cooldown, so the resident whose
    entity flips right after still gets a welcome (#885)."""
    calls = []

    async def trigger(*args, **kwargs):
        calls.append((args, kwargs))

    fr = load("face_roster")
    monkeypatch.setattr(fr, "residents", lambda: ["Joseph"])
    monkeypatch.setattr(fr, "is_resident", lambda n: n == "Joseph")
    monkeypatch.setattr(pb, "_trigger_briefing", trigger)
    monkeypatch.setattr(pb, "_arrival_greeting_allowed", lambda *a, **k: True)
    pb._STATE.hass = fake_hass
    pb._STATE.running = True

    pb._on_state_changed(_event(
        "person.my_home",
        SimpleNamespace(state="home", attributes={"friendly_name": "My Home Administrator"}),
        SimpleNamespace(state="not_home")))
    pb._on_state_changed(_event(
        "person.joseph",
        SimpleNamespace(state="home", attributes={"friendly_name": "Joseph"}),
        SimpleNamespace(state="not_home")))
    await fake_hass.drain()
    assert calls == [(("arrival",), {"person_name": "Joseph"})]


# ── #885 A: proactive arrival briefing reads its own dedicated key ───────────

def test_arrival_greeting_allowed_reads_dedicated_key(pb, load, monkeypatch):
    # After the v8→v9 split, the proactive arrival briefing reads its own
    # proactive_arrival_briefing_enabled key — OFF by default for fresh installs;
    # existing installs are seeded True by the migration (see test_migrations.py).
    # Quiet-hours uses the real wall clock; pin it open so this is deterministic.
    sleep = load("sleep_detection")
    monkeypatch.setattr(sleep, "_in_quiet_hours", lambda *a, **k: False)
    # fresh install (key absent) → not allowed
    assert pb._arrival_greeting_allowed(
        None, {}, None, SimpleNamespace(state="home")) is False
    # explicitly enabled → allowed
    assert pb._arrival_greeting_allowed(
        None, {"proactive_arrival_briefing_enabled": True}, None,
        SimpleNamespace(state="home")) is True


# ── #885 B: the arrival composer opens with a welcome, scheduled does not ─────

@pytest.mark.asyncio
async def test_trigger_briefing_arrival_task_is_a_welcome(pb, load, fake_hass, monkeypatch):
    captured = {}

    def _capture_prompt(hass, honorific, task):
        captured["task"] = task
        return "sys"

    class _EmptyProvider:
        def chat(self, messages, *a, **k):
            return {"text": ""}   # early-return after the task is built

    dh = load("directive_helper")
    honor = load("honorific")
    lp = load("llm_provider")
    monkeypatch.setattr(dh, "build_system_prompt", _capture_prompt)
    monkeypatch.setattr(honor, "resolve", lambda *a, **k: "sir")
    monkeypatch.setattr(lp, "create_tier_provider", lambda *a, **k: _EmptyProvider())
    pb._STATE.hass = fake_hass
    pb._STATE.config = {}

    await pb._trigger_briefing("arrival", person_name="Joseph")
    assert "Welcome home" in captured["task"]
    assert "Joseph" in captured["task"]

    captured.clear()
    pb._STATE.last_briefing_time = 0.0   # clear cooldown for the second call
    await pb._trigger_briefing("scheduled")
    assert "Welcome home" not in captured["task"]


# ── #884: scheduled briefing injects all-day calendar + household knowledge ───

@pytest.mark.asyncio
async def test_async_briefing_injects_knowledge_and_all_day(b, load, fake_hass, monkeypatch):
    kn = load("knowledge")

    async def _fake_block(hass, query="", **kw):
        assert kw.get("subjects") == ["household"]
        return "What I know:\n- The bins go out Monday night for Tuesday collection."

    monkeypatch.setattr(kn, "prompt_block_async", _fake_block)
    monkeypatch.setattr(b, "build_system_prompt", lambda *a, **k: "sys")
    monkeypatch.setattr(b, "save_message", lambda *a, **k: None)

    fake_hass.states.set(
        "calendar.bins", "on",
        message="Recycling", start_time="2026-12-29 00:00:00", all_day=True)

    class _Client:
        def chat(self, messages, max_tokens=1500, temperature=0.6):
            return {"text": "ok", "finish_reason": "stop"}

    call = SimpleNamespace(data=MappingProxyType({
        "announce": False, "include_weather": False, "include_presence": False,
        "include_events": False, "include_energy": False, "include_calendar": True,
        "include_knowledge": True, "include_upkeep": False, "include_network": False,
        "include_workshop": False, "include_hazards": False,
    }))
    res = await b.async_briefing(fake_hass, call, _Client(), "sir", "tts.piper", ["media_player.kitchen"])
    ctx = res["context"]
    assert "Recycling (all day)" in ctx
    assert "00:00" not in ctx
    assert "bins go out Monday night" in ctx
