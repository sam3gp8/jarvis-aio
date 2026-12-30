"""Config schema migrations (v1 → CURRENT).

Migration bugs bite on upgrade — the worst time — so this pins the full chain,
partial starts, idempotency, legacy promotions, value preservation, and graceful
failure. Previously the migration runner had no tests at all.
"""
import pytest


@pytest.fixture
def m(load):
    return load("migrations")


def test_full_chain_v1_to_current(m):
    data, options, ver = m.migrate_config({}, {}, current_version=1)
    assert ver == m.CURRENT_SCHEMA_VERSION == 9
    assert "tts_premium_engine" in options                         # v2
    assert options["tts_premium_contexts"] == [
        "briefing", "camera", "doorbell", "recognition"]
    assert options["directive_preset"] == "guardian_steward"      # v3
    assert options["llm_provider"] == "groq"                       # v4
    assert options["room_routing"] is True                        # v5
    assert options["voice_satellites"] == []
    assert options["observer_enabled"] is False                   # v6
    assert options["classifier_model"] == "gemini-2.5-flash-lite"
    assert options["bedroom_areas"] == []                         # v7
    # v9: a config with no explicit arrival_greeting_enabled had the proactive
    # arrival briefing ON by default, so the split key is seeded True.
    assert options["proactive_arrival_briefing_enabled"] is True


def test_already_current_is_noop(m):
    data, options, ver = m.migrate_config(
        {"x": 1}, {"y": 2}, current_version=m.CURRENT_SCHEMA_VERSION)
    assert ver == m.CURRENT_SCHEMA_VERSION and data == {"x": 1} and options == {"y": 2}


def test_future_version_is_noop(m):
    _, options, ver = m.migrate_config({}, {"keep": 1}, current_version=99)
    assert ver == 99 and options == {"keep": 1}


def test_partial_start_v5_skips_earlier_steps(m):
    _, options, ver = m.migrate_config({}, {}, current_version=5)
    assert ver == m.CURRENT_SCHEMA_VERSION
    assert "observer_enabled" in options        # 5→6 ran
    assert "bedroom_areas" in options           # 6→7 ran
    assert "tts_premium_engine" not in options  # 1→2 did NOT (started at v5)
    assert "llm_provider" not in options        # 3→4 did NOT


def test_v7_to_8_clears_whitespace_directive(m):
    # A lone space saved into the custom directive couldn't be erased (#542);
    # the migration strips a whitespace-only value back to "".
    _, options, ver = m.migrate_config({}, {"directive": "   "}, current_version=7)
    assert ver == m.CURRENT_SCHEMA_VERSION
    assert options["directive"] == ""


def test_v7_to_8_preserves_a_real_directive(m):
    _, options, _ = m.migrate_config(
        {}, {"directive": "  Always double-check the garage.  "}, current_version=7)
    # Real text is left exactly as the user wrote it (not trimmed).
    assert options["directive"] == "  Always double-check the garage.  "


def test_v7_to_8_leaves_empty_and_missing_alone(m):
    # Already-empty stays empty; a missing key is not invented.
    _, o1, _ = m.migrate_config({}, {"directive": ""}, current_version=7)
    assert o1["directive"] == ""
    _, o2, _ = m.migrate_config({}, {}, current_version=7)
    assert "directive" not in o2


def test_legacy_cast_speakers_promoted_to_broadcast_group(m):
    # v4 install with cast_speakers → v5 promotes to broadcast_speakers → v7 to group
    _, options, ver = m.migrate_config(
        {}, {"cast_speakers": ["media_player.kitchen", "media_player.den"]},
        current_version=4)
    assert ver == m.CURRENT_SCHEMA_VERSION
    assert options["broadcast_speakers"] == ["media_player.kitchen", "media_player.den"]
    assert options["broadcast_group"] == "media_player.kitchen"


def test_existing_values_are_preserved(m):
    # setdefault must not clobber a value the user already chose
    _, options, _ = m.migrate_config({}, {"llm_provider": "openai"}, current_version=3)
    assert options["llm_provider"] == "openai"


# ── v8 → v9: split arrival_greeting_enabled (#885) ───────────────────────────

def test_v8_to_9_seeds_proactive_key_on_default_install(m):
    # No explicit arrival_greeting_enabled → the proactive arrival briefing was
    # ON by default, so the split key is preserved as True (zero regression).
    _, options, ver = m.migrate_config({}, {}, current_version=8)
    assert ver == 9
    assert options["proactive_arrival_briefing_enabled"] is True


def test_v8_to_9_preserves_explicit_enabled(m):
    _, options, _ = m.migrate_config(
        {}, {"arrival_greeting_enabled": True}, current_version=8)
    assert options["proactive_arrival_briefing_enabled"] is True
    assert options["arrival_greeting_enabled"] is True      # short greeting untouched


def test_v8_to_9_preserves_explicit_disabled(m):
    # A home that explicitly turned the shared key OFF had no proactive arrival
    # briefing; the split key must stay OFF so nothing silently turns on.
    _, options, _ = m.migrate_config(
        {}, {"arrival_greeting_enabled": False}, current_version=8)
    assert options["proactive_arrival_briefing_enabled"] is False
    assert options["arrival_greeting_enabled"] is False


def test_v8_to_9_is_idempotent(m):
    # An already-set split key is never clobbered.
    _, options, _ = m.migrate_config(
        {}, {"arrival_greeting_enabled": False,
             "proactive_arrival_briefing_enabled": True}, current_version=8)
    assert options["proactive_arrival_briefing_enabled"] is True


def test_v8_to_9_fresh_install_skips_migration(m):
    # A fresh install is created at CURRENT_SCHEMA_VERSION, so the migration never
    # runs and the split key stays absent → it reads its new default (OFF).
    _, options, ver = m.migrate_config({}, {}, current_version=m.CURRENT_SCHEMA_VERSION)
    assert ver == m.CURRENT_SCHEMA_VERSION
    assert "proactive_arrival_briefing_enabled" not in options


def test_current_schema_version_matches_migration_chain(m):
    # the last migration's target must equal CURRENT_SCHEMA_VERSION, or an
    # install one-below-current would silently never reach current
    assert max(src + 1 for src, _ in m.MIGRATIONS) == m.CURRENT_SCHEMA_VERSION


def test_step_failure_stops_at_last_good_version(m, monkeypatch):
    def boom(data, options):
        raise RuntimeError("bad step")
    monkeypatch.setattr(m, "MIGRATIONS",
                        [(1, m.migrate_1_to_2), (2, m.migrate_2_to_3), (3, boom)])
    _, options, ver = m.migrate_config({}, {}, current_version=1)
    assert ver == 3                            # 1→2, 2→3 ok; 3→boom failed → stuck
    assert "directive_preset" in options       # 2→3 applied before the failure
