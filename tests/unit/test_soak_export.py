"""Soak-evidence export — the certification soak file (M23).

``custom_components/jarvis/soak_export.py`` assembles the one JSON artifact the
owner exports from the panel during/after an MCU certification soak: the soak
window, the enriched 14-class certification dashboard, the scripted
failure-injection checklist, a curated metrics-only readiness snapshot, and an
honest sign-off gate. The builder is pure (no Home Assistant, no I/O, no clock),
so these tests pin its behaviour directly, plus the live-value scrubbers that keep
the shareable file free of entity ids / credentials / personal data.
"""
import pytest


@pytest.fixture
def soak(load):
    # Register the pure certification leaf first (bare jc.kernel package, no heavy
    # __init__), so soak_export's `from .kernel.certification import CLASSES`
    # resolves against it under the test harness.
    load("kernel.certification")
    return load("soak_export")


@pytest.fixture
def CERT(load):
    return load("kernel.certification")


# ── failure-injection checklist ──────────────────────────────────────────────

def test_failure_injections_cover_canonical_classes(soak):
    rows = soak.failure_injections()
    assert len(rows) == 6
    valid = set(soak.CLASSES)
    for r in rows:
        assert r["scenario_class"] in valid
        assert r["result"] == "pending"
        assert r["id"] and r["description"]
    # at least one injection for each of the audit's explicit targets
    classes = {r["scenario_class"] for r in rows}
    assert {"provider_failure", "failure", "restart", "security",
            "cognitive_error"} <= classes


def test_failure_injections_returns_fresh_copies(soak):
    a = soak.failure_injections()
    a[0]["result"] = "pass"
    b = soak.failure_injections()
    assert b[0]["result"] == "pending"  # not mutated by the earlier caller


# ── per-class status derivation ──────────────────────────────────────────────

def test_class_status_branches(soak):
    cs = soak.class_status
    assert cs(exercised=True, closed_loop=True, has_observer=True) == soak.STATUS_CLOSED
    assert cs(exercised=True, closed_loop=False, has_observer=True) == soak.STATUS_EXERCISED_OPEN
    assert cs(exercised=False, closed_loop=False, has_observer=True) == soak.STATUS_UNPROVEN
    assert cs(exercised=False, closed_loop=False, has_observer=False) == soak.STATUS_NEEDS_SOAK


# ── soak window ──────────────────────────────────────────────────────────────

def test_soak_window_unknown_start_is_honest(soak):
    w = soak.soak_window(now_ts=1000.0, started_ts=None)
    assert w["duration_s"] is None and w["duration_hours"] is None
    assert w["meets_hard_floor"] is False and w["meets_recommended"] is False
    assert w["hard_floor_hours"] == soak.HARD_FLOOR_HOURS
    assert w["recommended_hours"] == soak.RECOMMENDED_HOURS


def test_soak_window_duration_and_thresholds(soak):
    start = 1_000_000.0
    # just under the hard floor
    w = soak.soak_window(now_ts=start + 71 * 3600, started_ts=start)
    assert w["meets_hard_floor"] is False
    # just over the hard floor, under the recommended
    w = soak.soak_window(now_ts=start + 73 * 3600, started_ts=start)
    assert w["meets_hard_floor"] is True and w["meets_recommended"] is False
    assert abs(w["duration_hours"] - 73) < 0.01
    # over the recommended 7-day mark
    w = soak.soak_window(now_ts=start + 169 * 3600, started_ts=start)
    assert w["meets_recommended"] is True


def test_soak_window_future_start_yields_no_duration(soak):
    w = soak.soak_window(now_ts=100.0, started_ts=200.0)  # now before start
    assert w["duration_s"] is None


# ── restart-tolerant soak window (accrues qualifying uptime across restarts) ────

def _sess(boot_h, dur_h, build="9.359.0"):
    return {"boot_ts": boot_h * 3600.0, "last_seen_ts": (boot_h + dur_h) * 3600.0,
            "build": build}


def _churn(n, build="9.359.0"):
    return [{"boot_ts": i * 600.0, "last_seen_ts": i * 600.0 + 60.0, "build": build}
            for i in range(n)]


def test_accumulate_sessions_sums_across_restarts(soak):
    acc = soak.accumulate_sessions([_sess(0, 30), _sess(100, 30), _sess(200, 20)],
                                   "9.359.0")
    assert acc["session_count"] == 3 and acc["restart_count"] == 2
    assert abs(acc["cumulative_s"] - 80 * 3600) < 1
    assert abs(acc["continuous_s"] - 20 * 3600) < 1   # the latest session
    assert abs(acc["max_session_s"] - 30 * 3600) < 1
    assert acc["crash_loop"] is False


def test_accumulate_resets_on_build_change(soak):
    # An older build's hours never count toward the current build's soak.
    acc = soak.accumulate_sessions(
        [_sess(0, 50, "9.358.0"), _sess(100, 30), _sess(200, 30)], "9.359.0")
    assert acc["session_count"] == 2                  # only the 9.359.0 tail
    assert abs(acc["cumulative_s"] - 60 * 3600) < 1


def test_accumulate_flags_crash_loop(soak):
    # Three sub-5-minute sessions ⇒ instability; must not pass as a soak.
    assert soak.accumulate_sessions(_churn(3), "9.359.0")["crash_loop"] is True
    assert soak.accumulate_sessions(_churn(2), "9.359.0")["crash_loop"] is False


def test_isolated_short_sessions_are_not_a_crash_loop(soak):
    # Regression: a crash-loop is several short sessions BACK-TO-BACK, not a
    # running total across the whole window. On flaky power without a UPS, an
    # otherwise-stable build racks up isolated short sessions (a quick outage
    # here and there) between long healthy runs; those must NOT fail the soak.
    # Four isolated shorts, each bracketed by a long qualifying run:
    sessions = []
    short = lambda i: {"boot_ts": i * 1e5, "last_seen_ts": i * 1e5 + 60.0, "build": "9.359.0"}
    long = lambda i: {"boot_ts": i * 1e5 + 100.0, "last_seen_ts": i * 1e5 + 100.0 + 20 * 3600.0, "build": "9.359.0"}
    for i in range(4):
        sessions.append(short(i))
        sessions.append(long(i))
    acc = soak.accumulate_sessions(sessions, "9.359.0")
    assert acc["short_session_count"] == 4           # four short sessions in all
    assert acc["max_consecutive_short"] == 1         # but never two in a row
    assert acc["crash_loop"] is False                # so it is not a crash-loop

    # The moment two of those shorts land back-to-back, it IS a crash-loop again
    # only once a *run* reaches the threshold:
    back_to_back = [short(0), short(1), long(2), short(3), short(4), short(5)]
    assert soak.accumulate_sessions(back_to_back, "9.359.0")["crash_loop"] is True


def test_accumulate_extends_current_session_to_now(soak):
    # The live (last) session is credited up to now_ts, not just its last heartbeat.
    acc = soak.accumulate_sessions(
        [{"boot_ts": 0.0, "last_seen_ts": 3600.0, "build": "9.359.0"}],
        "9.359.0", now_ts=2 * 3600.0)
    assert abs(acc["continuous_s"] - 2 * 3600) < 1


def test_soak_window_restart_tolerant_meets_floor_across_reboots(soak):
    # 80h accrued over three same-build sessions clears the 72h floor even though
    # the current continuous run is only 20h.
    w = soak.soak_window(now_ts=220 * 3600.0, started_ts=200 * 3600.0,
                         sessions=[_sess(0, 30), _sess(100, 30), _sess(200, 20)],
                         current_build="9.359.0")
    assert w["restart_tolerant"] is True
    assert w["basis"] == "cumulative_across_restarts"
    assert w["meets_hard_floor"] is True and w["restart_count"] == 2
    assert abs(w["duration_hours"] - 20) < 0.1        # current continuous run
    assert abs(w["cumulative_hours"] - 80) < 0.1      # accrued total drives the floor


def test_soak_window_crash_loop_denies_floor(soak):
    # A long run spoiled by a crash-loop does not certify.
    w = soak.soak_window(now_ts=None, started_ts=None,
                         sessions=[_sess(0, 73)] + _churn(3),
                         current_build="9.359.0")
    assert w["crash_loop"] is True and w["meets_hard_floor"] is False


def test_soak_window_without_sessions_is_continuous(soak):
    # Unchanged legacy behaviour when no ledger is supplied.
    w = soak.soak_window(now_ts=100 * 3600.0, started_ts=0.0)
    assert w["restart_tolerant"] is False and w["basis"] == "continuous_since_boot"
    assert "cumulative_hours" not in w


def test_sign_off_gate_reports_crash_loop(soak):
    w = soak.soak_window(now_ts=None, started_ts=None, sessions=_churn(3),
                         current_build="9.359.0")
    gate = soak.sign_off_gate({}, w)
    assert gate["meets_hard_floor"] is False
    assert any("crash-loop" in b for b in gate["blocking"])


def test_build_threads_sessions_into_restart_tolerant_window(soak):
    art = soak.build(
        generated_at="t", integration_version="9.359.0", ha_version="2026.12.4",
        now_ts=220 * 3600.0, window_started_ts=200 * 3600.0, observations=1,
        certification={}, readiness={},
        sessions=[_sess(0, 30), _sess(100, 30), _sess(200, 20)])
    assert art["soak_window"]["restart_tolerant"] is True
    assert art["soak_window"]["meets_hard_floor"] is True


# ── enriched classes ─────────────────────────────────────────────────────────

def test_enrich_classes_is_full_canonical_and_annotated(soak):
    classes = soak.enrich_classes({})
    assert [c["scenario"] for c in classes] == list(soak.CLASSES)
    assert len(classes) == 14
    for c in classes:
        assert c["required"] is True
        assert c["physical_soak_step"]              # every class has its soak step
    # first ten have an automated observer; last four are soak-only
    assert all(c["has_automated_observer"] for c in classes[:10])
    assert all(not c["has_automated_observer"] for c in classes[10:])
    # nothing exercised in an empty report
    assert all(c["status"] in (soak.STATUS_UNPROVEN, soak.STATUS_NEEDS_SOAK)
               for c in classes)
    # the four open classes read needs_soak (no observer, unobserved)
    assert all(c["status"] == soak.STATUS_NEEDS_SOAK for c in classes[10:])


def test_enrich_classes_reads_results_list_shape(soak):
    cert = {"results": [
        {"scenario": "conversational", "exercised": True, "closed_loop": True, "note": "ok"},
        {"scenario": "failure", "exercised": True, "closed_loop": False, "note": "open"},
    ]}
    by = {c["scenario"]: c for c in soak.enrich_classes(cert)}
    assert by["conversational"]["status"] == soak.STATUS_CLOSED
    assert by["conversational"]["note"] == "ok"
    assert by["failure"]["status"] == soak.STATUS_EXERCISED_OPEN


def test_enrich_classes_reads_exercised_closed_lists_shape(soak):
    cert = {"exercised": ["proactive"], "closed": ["security"]}
    by = {c["scenario"]: c for c in soak.enrich_classes(cert)}
    assert by["security"]["status"] == soak.STATUS_CLOSED       # closed implies exercised
    assert by["proactive"]["status"] == soak.STATUS_EXERCISED_OPEN


# ── sign-off gate ────────────────────────────────────────────────────────────

def test_sign_off_gate_blocks_on_subset_and_duration(soak):
    gate = soak.sign_off_gate({}, soak.soak_window(now_ts=1000.0, started_ts=None))
    assert gate["is_certified"] is False
    assert gate["all_classes_closed"] is False
    assert gate["closed_count"] == 0 and gate["required_count"] == 14
    assert gate["ready_for_owner_review"] is False
    # both bars appear as blocking reasons
    assert any("scenario class" in b for b in gate["blocking"])
    assert any("hard-floor" in b for b in gate["blocking"])


def test_sign_off_gate_ready_only_when_all_closed_and_soaked(soak, CERT):
    cert = CERT.from_map({c: True for c in CERT.CLASSES}).to_dict()
    start = 1_000_000.0
    window = soak.soak_window(now_ts=start + 73 * 3600, started_ts=start)
    gate = soak.sign_off_gate(cert, window)
    assert gate["is_certified"] is True
    assert gate["all_classes_closed"] is True
    assert gate["closed_count"] == 14
    assert gate["meets_hard_floor"] is True
    assert gate["ready_for_owner_review"] is True
    assert gate["blocking"] == []


def test_sign_off_gate_all_closed_but_under_soak_not_ready(soak, CERT):
    cert = CERT.from_map({c: True for c in CERT.CLASSES}).to_dict()
    window = soak.soak_window(now_ts=1000.0, started_ts=None)  # duration unknown
    gate = soak.sign_off_gate(cert, window)
    assert gate["all_classes_closed"] is True
    assert gate["ready_for_owner_review"] is False
    assert any("hard-floor" in b for b in gate["blocking"])


# ── full build envelope ──────────────────────────────────────────────────────

def test_build_envelope_is_complete_and_deterministic(soak):
    art = soak.build(
        generated_at="2026-12-22T18:30:00+00:00",
        integration_version="9.300.0",
        ha_version="2026.12.1",
        now_ts=1_000_000.0 + 73 * 3600,
        window_started_ts=1_000_000.0,
        observations=42,
        certification={"is_certified": False, "coverage": 0.5,
                       "closed_loop_rate": 0.4, "exercised": ["conversational"],
                       "closed": [], "missing": list(soak.CLASSES)},
        readiness={"platform": {"entity_total": 123}},
    )
    assert art["artifact"] == "jarvis-soak-evidence"
    assert art["schema_version"] == soak.SCHEMA_VERSION
    assert art["generated_at"] == "2026-12-22T18:30:00+00:00"
    assert art["integration_version"] == "9.300.0"
    assert art["ha_version"] == "2026.12.1"
    assert art["observations"] == 42
    assert art["soak_window"]["meets_hard_floor"] is True
    assert art["certification"]["required_classes"] == 14
    assert len(art["certification"]["classes"]) == 14
    assert art["readiness"] == {"platform": {"entity_total": 123}}
    assert len(art["failure_injection"]) == 6
    # sign-off block carries the gate and blank owner fields
    assert art["sign_off"]["decision"] is None
    assert art["sign_off"]["approved_by"] is None
    assert "gate" in art["sign_off"]
    # the privacy contract is asserted in the file itself
    assert art["privacy"]["scrubbed"] is True
    assert art["privacy"]["contains_entity_ids"] is False


def test_build_observations_coerced_and_defaults(soak):
    art = soak.build(
        generated_at="t", integration_version=None, ha_version=None,
        now_ts=None, window_started_ts=None, observations=None,
        certification=None, readiness=None)
    assert art["observations"] == 0
    assert art["certification"]["missing"] == list(soak.CLASSES)
    assert art["readiness"] == {}
    assert art["sign_off"]["gate"]["ready_for_owner_review"] is False


def test_build_json_serialisable(soak):
    import json
    art = soak.build(
        generated_at="t", integration_version="9.300.0", ha_version="x",
        now_ts=1.0, window_started_ts=None, observations=1,
        certification={}, readiness={"a": [1, 2, {"b": True}]})
    json.dumps(art)  # must not raise


# ── live-value scrubbers (PII / credential defense-in-depth) ─────────────────

def test_strip_identifiers_redacts_pii_but_spares_prose(soak):
    s = soak._strip_identifiers
    assert s("light.kitchen is on") == "**ENTITY** is on"
    assert "**ENTITY**" in s("media_player.living_room_tv")
    assert s("ping 192.168.1.50 now") == "ping **IP** now"
    assert "**EMAIL**" in s("mail me at sam@example.com please")
    assert "**NUMBER**" in s("call +1 (555) 123-4567")
    # ordinary dotted prose and version strings are NOT entity ids
    assert s("read the sign_off.gate block") == "read the sign_off.gate block"
    assert s("version 9.300.0 shipped") == "version 9.300.0 shipped"


def test_scrub_live_recurses(soak):
    out = soak._scrub_live({
        "note": "see light.porch",
        "list": ["switch.fan", "fine text"],
        "n": 5, "ok": True, "none": None,
    })
    assert out["note"] == "see **ENTITY**"
    assert out["list"][0] == "**ENTITY**" and out["list"][1] == "fine text"
    assert out["n"] == 5 and out["ok"] is True and out["none"] is None


# ── curated-readiness reducers ───────────────────────────────────────────────

def test_locality_split_classifies_without_keeping_names(soak):
    by_model = {
        "qwen4-ha-vision:latest": {"calls": 10},   # colon tag → local
        "gemma4:e4b": {"calls": 5},                  # colon tag → local
        "gemini-2.5-flash": {"calls": 3},            # cloud family → cloud
        "gpt-4o": {"calls": 2},                      # cloud family → cloud
        "some-unknown-model": {"calls": 1},          # unknown → local (local-first)
    }
    out = soak._locality_split(by_model)
    assert out == {"local_calls": 16, "cloud_calls": 5}


def test_curate_parity_keeps_counts_drops_entity_lists(soak):
    summary = {
        "rate": 0.96, "agree": 100, "disagree": 4,
        "by_capability": {"lock": 10, "set_temperature": 3},
        "recent_mismatches": [{"entity_id": "lock.front"}],   # dropped (recent/mismatch)
        "by_entity": {"light.x": 1},                           # dropped (entity)
        "assertion_tier_shadow": {"security_total": 7, "by_tier": {"t1": 2}},
    }
    out = soak._curate_parity(summary)
    assert out["rate"] == 0.96 and out["agree"] == 100
    assert out["by_capability"] == {"lock": 10, "set_temperature": 3}
    assert "recent_mismatches" not in out and "by_entity" not in out
    assert out["assertion_tier_shadow"]["security_total"] == 7


def test_turn_aggregate_stats_and_empty(soak):
    recs = [
        {"total_s": 2.0, "mode": "voice", "deadline_hit": False},
        {"total_s": 4.0, "mode": "voice", "deadline_hit": True},
        {"total_s": 1.0, "mode": "longform", "deadline_hit": False},
    ]
    agg = soak._turn_aggregate(recs)
    assert agg["count"] == 3
    assert agg["max_s"] == 4.0
    assert agg["deadline_hits"] == 1
    assert agg["by_mode"] == {"voice": 2, "longform": 1}
    empty = soak._turn_aggregate([])
    assert empty["count"] == 0 and empty["median_s"] is None and empty["max_s"] is None


# ── panel + websocket wiring (static source, so the download path can't break) ─

def _repo_root():
    import pathlib
    return pathlib.Path(__file__).resolve().parents[2]


def test_websocket_registers_and_defines_soak_export():
    ws = (_repo_root() / "custom_components" / "jarvis" / "websocket.py").read_text(encoding="utf-8")
    assert "async_register_command(hass, ws_soak_export)" in ws
    assert 'vol.Required("type"): "jarvis/soak_export"' in ws
    assert "async def ws_soak_export(" in ws
    body = ws.split("async def ws_soak_export(", 1)[1][:900]
    assert "_deny_non_admin" in body                      # admin-gated
    assert "async_build_soak_evidence" in body            # builds the artifact


def test_panel_has_wired_soak_export_button():
    js = (_repo_root() / "custom_components" / "jarvis" / "frontend"
          / "jarvis-panel.js").read_text(encoding="utf-8")
    assert 'id="soak-export"' in js                       # the control exists
    assert 'type: "jarvis/soak_export"' in js             # calls the ws command
    assert "jarvis-soak-evidence-" in js                  # names the download file
