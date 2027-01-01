"""Regression tests for the #885 follow-up (reporter @epajfl00): v9.362.0 still
welcomed a non-resident Home Assistant *admin* account on a false GPS arrival.

Two independent gaps let the original bug recur after the 9.362.0 fix:
  1. ``_arrival_person_is_eligible`` was inert on installs without a face roster
     (returned True for every ``person.*``), so a system/admin account was never
     excluded — and it ignored curated household knowledge marking the account a
     non-person.
  2. ``_arrival_greeting_allowed`` measured the *person* entity's away duration,
     which stays long after its *source* ``device_tracker`` merely lost GPS lock
     for a few seconds, defeating the ``arrival_min_away_minutes`` gate.

Fix keeps briefings working for homes that configured neither (fail-open).
"""
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

from fakes import FakeHass


@pytest.fixture
def pb(load):
    module = load("proactive_briefing")
    module._STATE = module._ProactiveState()
    yield module
    module._STATE = module._ProactiveState()


def _event(entity_id, new_state, old_state=None):
    from homeassistant.core import Event
    return Event(data={
        "entity_id": entity_id, "new_state": new_state, "old_state": old_state,
    })


def _person(state, *, minutes_ago=0.0, source=None, name="My Home Administrator"):
    now = datetime.now(timezone.utc)
    attrs = {"friendly_name": name}
    if source is not None:
        attrs["source"] = source
    return types.SimpleNamespace(
        state=state,
        last_changed=now - timedelta(minutes=minutes_ago),
        attributes=attrs,
        entity_id="person.my_home",
    )


def _patch_quiet(load, monkeypatch, value):
    sd = load("sleep_detection")
    monkeypatch.setattr(sd, "_in_quiet_hours", lambda *a, **k: value)


# ── 1. knowledge → non-resident name extraction ──────────────────────────────

ADMIN_FACT = {
    "key": "My Home Administrator account",
    "value": "is a Home Assistant system account, not a household person",
}

# The proactive arrival briefing has its own enable key (v9.363.0 key-split).
# These source-tracker gate tests exercise the away-duration logic, so they must
# turn the briefing on; an empty config short-circuits on the (default-off) key.
_GATE_ON = {"proactive_arrival_briefing_enabled": True}


def test_facts_extract_admin_name(pb):
    names = pb._non_resident_names_from_facts([ADMIN_FACT])
    assert names == ("my home administrator",)


def test_facts_ignore_unrelated_and_short_name_substrings(pb):
    # An unrelated fact that happens to contain a short resident name as a
    # substring ("Al") must not exclude that resident.
    facts = [
        {"key": "General system account notes", "value": "about the network"},
        {"key": "Joseph", "value": "likes tea"},
        {"key": "Al", "value": "prefers the blue mug"},
    ]
    names = pb._non_resident_names_from_facts(facts)
    # "General system account notes" has no clean candidate name declared a
    # non-person ("notes" is the trailing word), so nothing is excluded.
    assert "joseph" not in names and "al" not in names


def test_facts_handle_empty_and_nondict(pb):
    assert pb._non_resident_names_from_facts(None) == ()
    assert pb._non_resident_names_from_facts(["not a dict", 5, None]) == ()


# ── 2. eligibility honours knowledge even without a face roster ───────────────

def test_admin_excluded_without_face_roster(pb, monkeypatch):
    # Empty roster (the reported install) + knowledge-declared non-resident.
    import importlib
    fake_roster = types.ModuleType("jc.face_roster")
    fake_roster.residents = lambda: ()
    fake_roster.is_resident = lambda n: False
    monkeypatch.setitem(sys.modules, "jc.face_roster", fake_roster)
    pb._STATE.non_resident_names = ("my home administrator",)
    assert pb._arrival_person_is_eligible("My Home Administrator") is False
    # A real resident is still welcomed (fail-open: empty roster, not flagged).
    assert pb._arrival_person_is_eligible("Joseph") is True


def test_empty_roster_no_facts_fails_open(pb, monkeypatch):
    fake_roster = types.ModuleType("jc.face_roster")
    fake_roster.residents = lambda: ()
    fake_roster.is_resident = lambda n: False
    monkeypatch.setitem(sys.modules, "jc.face_roster", fake_roster)
    pb._STATE.non_resident_names = ()
    assert pb._arrival_person_is_eligible("Anyone") is True


# ── 3. source-tracker away-duration gate ──────────────────────────────────────

def test_gps_wobble_suppressed_via_source_tracker(pb, load, monkeypatch):
    _patch_quiet(load, monkeypatch, False)
    new = _person("home", minutes_ago=0, source="device_tracker.tb330fu")
    old = _person("not_home", minutes_ago=16)  # person away 16 min (stale)
    # source tracker was away only 33.6 s, recorded ~now (fresh).
    pb._STATE.tracker_last_away["device_tracker.tb330fu"] = (
        33.6, new.last_changed.timestamp())
    assert pb._arrival_greeting_allowed(FakeHass(), _GATE_ON, old, new) is False


def test_genuine_trip_allowed_when_source_away_exceeds_min(pb, load, monkeypatch):
    _patch_quiet(load, monkeypatch, False)
    new = _person("home", minutes_ago=0, source="device_tracker.tb330fu")
    old = _person("not_home", minutes_ago=30)
    pb._STATE.tracker_last_away["device_tracker.tb330fu"] = (
        1800.0, new.last_changed.timestamp())  # 30 min away
    assert pb._arrival_greeting_allowed(FakeHass(), _GATE_ON, old, new) is True


def test_stale_source_record_ignored(pb, load, monkeypatch):
    _patch_quiet(load, monkeypatch, False)
    new = _person("home", minutes_ago=0, source="device_tracker.tb330fu")
    old = _person("not_home", minutes_ago=30)  # genuine 30-min person trip
    # A short wobble recorded 2 hours ago must NOT suppress this arrival.
    pb._STATE.tracker_last_away["device_tracker.tb330fu"] = (
        5.0, new.last_changed.timestamp() - 7200)
    assert pb._arrival_greeting_allowed(FakeHass(), _GATE_ON, old, new) is True


def test_no_source_record_falls_through_to_person_gate(pb, load, monkeypatch):
    _patch_quiet(load, monkeypatch, False)
    new = _person("home", minutes_ago=0, source="device_tracker.tb330fu")
    old = _person("not_home", minutes_ago=2)  # person away only 2 min
    # No tracker record → person-level min-away gate governs (2 min < 10).
    assert pb._arrival_greeting_allowed(FakeHass(), _GATE_ON, old, new) is False


# ── 4. _on_state_changed records source-tracker away durations ────────────────

def test_tracker_away_recorded_on_device_tracker_home(pb):
    pb._STATE.running = True
    now = datetime.now(timezone.utc)
    new = types.SimpleNamespace(state="home", last_changed=now, attributes={})
    old = types.SimpleNamespace(
        state="not_home", last_changed=now - timedelta(seconds=40))
    pb._on_state_changed(_event("device_tracker.tb330fu", new, old))
    rec = pb._STATE.tracker_last_away.get("device_tracker.tb330fu")
    assert rec is not None and abs(rec[0] - 40.0) < 0.5


# ── 5. off-loop cache refresh, fail-open ──────────────────────────────────────

@pytest.mark.asyncio
async def test_refresh_seeds_cache_off_loop(pb, load, fake_hass, monkeypatch):
    # Patch all_facts on the REAL knowledge module so the override survives
    # `from . import knowledge` regardless of whether an earlier test already
    # imported jc.knowledge (a sys.modules swap is ignored once the package has
    # cached the real submodule as an attribute).
    kn = load("knowledge")
    monkeypatch.setattr(kn, "all_facts", lambda **kw: [ADMIN_FACT])
    await pb._refresh_non_resident_names(fake_hass)
    assert pb._STATE.non_resident_names == ("my home administrator",)
    assert pb._STATE.non_resident_checked_at > 0


@pytest.mark.asyncio
async def test_refresh_fails_open_without_marking_fresh(pb, load, fake_hass, monkeypatch):
    def boom(**kw):
        raise RuntimeError("db locked")
    kn = load("knowledge")
    monkeypatch.setattr(kn, "all_facts", boom)
    pb._STATE.non_resident_names = ("prior",)
    await pb._refresh_non_resident_names(fake_hass)
    # On failure the cache is left as-is and NOT marked fresh (next arrival retries).
    assert pb._STATE.non_resident_names == ("prior",)
    assert pb._STATE.non_resident_checked_at == 0.0


# ── 6. a suppressed non-resident never consumes the arrival cooldown ──────────

@pytest.mark.asyncio
async def test_ineligible_arrival_does_not_consume_cooldown(pb, fake_hass, monkeypatch):
    pb._STATE.hass = fake_hass
    pb._STATE.config = {}
    pb._STATE.non_resident_names = ("my home administrator",)
    pb._STATE.non_resident_checked_at = pb.time.time()  # skip the refresh
    await pb._trigger_briefing("arrival", person_name="My Home Administrator")
    # Early return before touching the cooldowns.
    assert pb._STATE.last_arrival_briefing == 0.0
    assert pb._STATE.last_briefing_time == 0.0
