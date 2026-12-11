"""Step-up authentication (9.230.0) — the AUTHENTICATION tier mechanism.

Passive face/voice recognition tops out at RECOGNITION; a deliberate PIN is what
produces an AUTHENTICATION-tier proof. These cover the proof store (TTL + prune),
PIN verification with per-person/household fallback and failed-attempt lockout, and
the status readout. The effective_tier LIFT through the live assertion-tier shadow
is covered end-to-end in test_assertion_tier_shadow.py (which owns the authority
machinery), so this file stays kernel-free.
"""
import time

import pytest

from fakes import FakeHass


@pytest.fixture
def su(load):
    return load("step_up_auth")


@pytest.fixture
def idmod(load):
    return load("identity")


@pytest.fixture
def cfg(load):
    return load("jarvis_config")


def _set_cfg(monkeypatch, cfg, *, household=None, pins=None, ttl=None):
    data = {}
    if household is not None:
        data["step_up_pin"] = household
    if pins is not None:
        data["step_up_pins"] = pins
    if ttl is not None:
        data["step_up_ttl"] = ttl
    monkeypatch.setattr(cfg, "get", lambda k, d=None: data.get(k, d))


def test_authenticate_and_expiry(su, idmod):
    hass = FakeHass()
    assert su.is_authenticated(hass, "Alice") is False
    su.authenticate(hass, "Alice", ttl=100)
    assert su.is_authenticated(hass, "Alice") is True
    assert su.is_authenticated(hass, "alice") is True          # normalized key
    # force-expire → is_authenticated prunes and reports False
    hass.data["jarvis"]["_step_up_auth"]["alice"] = time.time() - 1
    assert su.is_authenticated(hass, "Alice") is False
    assert "alice" not in hass.data["jarvis"]["_step_up_auth"]  # pruned


def test_blank_person_never_authenticates(su):
    hass = FakeHass()
    assert su.authenticate(hass, "") == 0.0
    assert su.is_authenticated(hass, "") is False


def test_clear_and_authenticated_now(su):
    hass = FakeHass()
    su.authenticate(hass, "Alice", ttl=100)
    su.authenticate(hass, "Bob", ttl=100)
    now = su.authenticated_now(hass)
    assert set(now) == {"alice", "bob"} and all(v > 0 for v in now.values())
    su.clear(hass, "Alice")
    assert "alice" not in su.authenticated_now(hass)
    su.clear(hass)                                             # clear all
    assert su.authenticated_now(hass) == {}


def test_verify_pin_household(su, idmod, cfg, monkeypatch):
    _set_cfg(monkeypatch, cfg, household="2468")
    hass = FakeHass()
    assert su.verify_pin(hass, "Alice", "0000") == (False, "bad_pin")
    assert su.is_authenticated(hass, "Alice") is False
    assert su.verify_pin(hass, "Alice", "2468") == (True, "ok")
    assert su.is_authenticated(hass, "Alice") is True          # success authenticates


def test_verify_pin_per_person_and_household_fallback(su, cfg, monkeypatch):
    _set_cfg(monkeypatch, cfg, household="2468", pins={"alice": "1111"})
    hass = FakeHass()
    assert su.verify_pin(hass, "Alice", "1111")[0] is True     # her own PIN
    assert su.verify_pin(hass, "Alice", "2468")[0] is False    # household PIN is NOT hers
    assert su.verify_pin(hass, "Bob", "2468")[0] is True       # bob falls back to household


def test_verify_pin_none_configured(su, cfg, monkeypatch):
    _set_cfg(monkeypatch, cfg)                                 # nothing set
    assert su.verify_pin(FakeHass(), "Alice", "1234") == (False, "no_pin_set")


def test_verify_pin_no_person(su, cfg, monkeypatch):
    _set_cfg(monkeypatch, cfg, household="2468")
    assert su.verify_pin(FakeHass(), "", "2468") == (False, "no_person")


def test_verify_pin_lockout_after_repeated_failures(su, cfg, monkeypatch):
    _set_cfg(monkeypatch, cfg, household="2468")
    hass = FakeHass()
    for _ in range(5):
        assert su.verify_pin(hass, "Alice", "0000")[0] is False   # 5 failures
    ok, reason = su.verify_pin(hass, "Alice", "2468")             # correct, but locked
    assert ok is False and reason == "locked_out"


def test_status_reports_configured_and_ttl(su, cfg, monkeypatch):
    _set_cfg(monkeypatch, cfg, household="2468", ttl=120)
    hass = FakeHass()
    su.authenticate(hass, "Alice", ttl=120)
    st = su.status(hass)
    assert st["configured"] is True and st["ttl"] == 120
    assert "alice" in st["authenticated"]


def test_status_unconfigured(su, cfg, monkeypatch):
    _set_cfg(monkeypatch, cfg)
    st = su.status(FakeHass())
    assert st["configured"] is False and st["authenticated"] == {}
