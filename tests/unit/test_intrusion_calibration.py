"""Intrusion decision records now feed the Judgment-calibration chart.

Before this, the intrusion decision was logged with NO confidence, so the
calibration read (which needs both a confidence and an outcome) skipped it
entirely and the chart stayed empty. Now the initial ping carries a graded
confidence and the investigation's own signals judge it:

    user false-alarm call-off           → "wrong"       (existing _persist_dismissal)
    low-confidence ping, cleared to      → "unnecessary" (persist_benign)
      nothing with no escalation
    CONFIRMED intrusion, never called    → "good"        (settle-window deferred)
      off within the settle window

The "good" is deferred past the call-off window and every outcome write is
exactly-once / unjudged-only, so a user call-off always wins over a premature
"good" — the key honesty guarantee (a confirmed person who turns out to be an
unrecognised resident is a false alarm, not a win).
"""
import pytest


@pytest.fixture
def dr(load, tmp_path):
    return load("decision_record"), str(tmp_path / "dr.db")


@pytest.fixture
def intr(load):
    m = load("intrusion")
    m._pending_confirmations.clear()
    return m


@pytest.fixture
def cc(load):
    return load("cognitive_core")


def _ping(dr_mod, db, confidence=0.5):
    return dr_mod.record("intrusion", decision="raise", confidence=confidence,
                         db_path=db)


# ── stated confidence grading (testable pure helper) ─────────────────────────

def test_ping_confidence_graded_by_corroboration(cc):
    f = cc._intrusion_ping_confidence
    assert f(armed=True, open_entry=False) == 0.6     # armed panel = strongest
    assert f(armed=False, open_entry=True) == 0.5     # open entry = weaker
    assert f(armed=False, open_entry=False) == 0.35   # bare motion = weakest
    assert f(armed=True, open_entry=True) == 0.6      # armed dominates
    for v in (f(True, True), f(False, True), f(False, False)):
        assert 0.0 <= v <= 1.0


# ── deferred "good": settle window, and a call-off always wins ───────────────

def test_confirmed_good_only_after_settle_window(intr, dr):
    dr_mod, db = dr
    rid = _ping(dr_mod, db)
    intr.note_confirmed_decision(rid, now=1000.0)
    settle = intr.INTRUSION_CONFIRM_SETTLE_S
    # Before the window elapses: nothing written, still pending.
    assert intr.flush_confirmation_outcomes(now=1000.0 + settle - 1, db_path=db) == 0
    assert intr.has_pending_confirmations()
    assert dr_mod.get(rid, db_path=db)["outcome"] is None
    # After the window: marked "good", pending cleared.
    assert intr.flush_confirmation_outcomes(now=1000.0 + settle + 1, db_path=db) == 1
    assert dr_mod.get(rid, db_path=db)["outcome"] == "good"
    assert not intr.has_pending_confirmations()


def test_calloff_within_window_beats_deferred_good(intr, dr):
    dr_mod, db = dr
    rid = _ping(dr_mod, db)
    intr.note_confirmed_decision(rid, now=1000.0)
    # The user calls it off (false alarm) before the window closes → "wrong".
    assert dr_mod.set_outcome(rid, "wrong", "dismiss_intrusion", db_path=db) is True
    # The deferred "good" now no-ops; the record stays "wrong" (user wins).
    assert intr.flush_confirmation_outcomes(
        now=1000.0 + intr.INTRUSION_CONFIRM_SETTLE_S + 1, db_path=db) == 0
    assert dr_mod.get(rid, db_path=db)["outcome"] == "wrong"


def test_flush_is_a_noop_with_nothing_pending(intr, dr):
    dr_mod, db = dr
    assert intr.has_pending_confirmations() is False
    assert intr.flush_confirmation_outcomes(db_path=db) == 0


def test_note_confirmed_ignores_none(intr):
    intr.note_confirmed_decision(None)
    assert intr.has_pending_confirmations() is False


# ── benign clear → unnecessary (unjudged-only, score-stable) ─────────────────

def test_benign_clear_marks_unnecessary(intr, dr):
    dr_mod, db = dr
    rid = _ping(dr_mod, db)
    assert intr.persist_benign(rid, db_path=db) is True
    assert dr_mod.get(rid, db_path=db)["outcome"] == "unnecessary"


def test_benign_does_not_override_a_calloff(intr, dr):
    dr_mod, db = dr
    rid = _ping(dr_mod, db)
    dr_mod.set_outcome(rid, "wrong", "dismiss_intrusion", db_path=db)
    assert intr.persist_benign(rid, db_path=db) is False     # already judged
    assert dr_mod.get(rid, db_path=db)["outcome"] == "wrong"


def test_persist_benign_drops_pending_confirmation(intr, dr):
    dr_mod, db = dr
    rid = _ping(dr_mod, db)
    intr.note_confirmed_decision(rid, now=1000.0)
    intr.persist_benign(rid, db_path=db)
    assert not intr.has_pending_confirmations()


# ── end to end: calibration now has data instead of staying empty ────────────

def test_intrusion_outcomes_feed_calibration(intr, dr):
    dr_mod, db = dr
    # Before: an intrusion record with no outcome contributes nothing.
    assert dr_mod.calibration(db_path=db)["n"] == 0
    settle = intr.INTRUSION_CONFIRM_SETTLE_S
    good = _ping(dr_mod, db, confidence=0.6)
    intr.note_confirmed_decision(good, now=0.0)
    intr.flush_confirmation_outcomes(now=settle + 1, db_path=db)
    wrong = _ping(dr_mod, db, confidence=0.6)
    dr_mod.set_outcome(wrong, "wrong", db_path=db)
    cal = dr_mod.calibration(db_path=db)
    assert cal["n"] == 2
    assert cal["good_rate"] == 0.5     # one good, one wrong — a real, balanced signal
