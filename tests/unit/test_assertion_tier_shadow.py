"""MCU Tranche 1 (foundation trust) — assertion-tier SHADOW ("never recognition alone").

The identity->authz rungs act on WHO is asking + their confidence, but not on HOW
that identity was established. A SECURITY action clears the gate on a passively
recognised face exactly as it would on an explicit authentication. This shadow
measures that gap: for a SECURITY capability backed by a KNOWN requester it derives
the assertion tier and logs + counts the cases below AUTHENTICATION — where a future
"SECURITY requires authentication" rule would change the outcome. Observe-only: the
recorded decision is unchanged and default_policy still ignores req.assertion.

These drive the real entry point (``record_control_parity`` + ``parity_summary``)
and deliberately do NOT ``load("kernel.authority")`` — loading the jc.kernel
subpackage here would perturb sibling authority tests (see test_identity_authz_parity).
The pure ladder helpers are covered in test_kernel_authority.py, which owns that load.
"""
import logging

import pytest

from fakes import FakeHass


@pytest.fixture
def ab(load):
    return load("authority_bridge")


@pytest.fixture
def idmod(load):
    return load("identity")


def _ident(idmod, person="alice", confidence=0.9, method="face"):
    return idmod.Identification(person=person, confidence=confidence, method=method)


def _shadow_warnings(caplog):
    return [r for r in caplog.records
            if r.levelno >= logging.WARNING and "assertion-tier(shadow)" in r.message]


def _shadow_lines(caplog):
    return [r for r in caplog.records if "assertion-tier(shadow)" in r.message]


# ── the shadow over the live entry point ─────────────────────────────────────

def test_security_recognition_only_is_flagged_and_counted(ab, idmod, monkeypatch, caplog):
    monkeypatch.setattr(idmod, "quick_identify",
                        lambda h, area_id=None: _ident(idmod, "alice", 0.95, method="face"))
    hass = FakeHass()
    with caplog.at_level(logging.DEBUG):
        d = ab.record_control_parity(hass, "lock", "unlock", allowed=False)
    assert d is not None and d.decision == "deny"           # recorded decision unchanged
    warns = _shadow_warnings(caplog)
    assert warns and "alice" in warns[0].message and "recognition" in warns[0].message
    ats = ab.parity_summary(hass)["assertion_tier_shadow"]
    assert ats["security_total"] == 1
    assert ats["security_under_authentication"] == 1
    assert ats["by_tier"].get("recognition") == 1
    assert ats["by_capability"].get("lock.unlock") == 1


def test_presence_only_security_is_flagged(ab, idmod, monkeypatch, caplog):
    monkeypatch.setattr(idmod, "quick_identify",
                        lambda h, area_id=None: _ident(idmod, "alice", 0.9, method="sole_occupant"))
    hass = FakeHass()
    with caplog.at_level(logging.DEBUG):
        ab.record_control_parity(hass, "alarm_control_panel", "alarm_disarm", allowed=False)
    ats = ab.parity_summary(hass)["assertion_tier_shadow"]
    assert ats["security_under_authentication"] == 1
    assert ats["by_tier"].get("presence") == 1


def test_sensitive_action_not_measured(ab, idmod, monkeypatch, caplog):
    # Only SECURITY capabilities are in scope for the "never recognition alone" rule.
    monkeypatch.setattr(idmod, "quick_identify",
                        lambda h, area_id=None: _ident(idmod, "alice", 0.95, method="face"))
    hass = FakeHass()
    with caplog.at_level(logging.DEBUG):
        ab.record_control_parity(hass, "light", "turn_on", allowed=True)
    assert not _shadow_lines(caplog)
    assert "assertion_tier_shadow" not in ab.parity_summary(hass)


def test_unidentified_requester_not_measured(ab, idmod, monkeypatch, caplog):
    monkeypatch.setattr(idmod, "quick_identify",
                        lambda h, area_id=None: idmod.Identification(person=idmod.UNKNOWN, confidence=0.0))
    hass = FakeHass()
    with caplog.at_level(logging.DEBUG):
        ab.record_control_parity(hass, "lock", "unlock", allowed=False)
    assert not _shadow_lines(caplog)


def test_kill_switch_silences(ab, idmod, monkeypatch, caplog):
    monkeypatch.setattr(ab, "ASSERTION_TIER_SHADOW", False)
    monkeypatch.setattr(idmod, "quick_identify",
                        lambda h, area_id=None: _ident(idmod, "alice", 0.95, method="face"))
    hass = FakeHass()
    with caplog.at_level(logging.DEBUG):
        ab.record_control_parity(hass, "lock", "unlock", allowed=False)
    assert not _shadow_lines(caplog)


def test_supplied_identity_skips_shadow(ab, idmod, monkeypatch, caplog):
    monkeypatch.setattr(idmod, "quick_identify",
                        lambda h, area_id=None: _ident(idmod, "alice", 0.95, method="face"))
    hass = FakeHass()
    with caplog.at_level(logging.DEBUG):
        ab.record_control_parity(hass, "lock", "unlock", allowed=False, identity="bob")
    assert not _shadow_lines(caplog)


def test_identify_failure_never_disrupts(ab, idmod, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("identity down")
    monkeypatch.setattr(idmod, "quick_identify", _boom)
    d = ab.record_control_parity(FakeHass(), "lock", "unlock", allowed=False)
    assert d is not None and d.decision == "deny"           # fail-safe


def test_none_baseline_is_noop(ab):
    ab._emit_assertion_tier_parity(FakeHass(), "lock.unlock", None)   # never raises
