"""Goodnight fallback (local_engine.try_local) must not falsely claim the house
is locked. When no goodnight scene/script is configured it turns off lights and
locks unlocked locks directly; a lock that fails to engage must be reported, not
papered over with "all locks secured" (a security-relevant false assurance).
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def le(load):
    return load("local_engine")


@pytest.fixture(autouse=True)
def _no_confirm(le, monkeypatch):
    monkeypatch.setattr(le, "_needs_confirmation", lambda *a, **k: False)


@pytest.fixture(autouse=True)
def _no_scene(le, monkeypatch):
    # Force the fallback path (no goodnight scene/script configured).
    monkeypatch.setattr(le, "_find_scene_or_script", lambda hass, name: None)


def _seam_spy(le, monkeypatch, *, lock_ok):
    acted = []

    async def _fake_seam(hass, domain, service, data, *, blocking=True, action=""):
        acted.append((domain, service, blocking))
        if domain == "lock":
            return lock_ok
        return True

    monkeypatch.setattr(le, "_seam_execute", _fake_seam)
    return acted


async def test_goodnight_reports_all_secured_when_locks_succeed(le, monkeypatch):
    acted = _seam_spy(le, monkeypatch, lock_ok=True)
    h = FakeHass()
    h.states.set("light.lr", "on")
    h.states.set("lock.front", "unlocked")
    res = await le.try_local(h, "goodnight", "sir")
    assert res is not None
    assert "all locks secured" in res.text.lower()
    # Locks are confirmed (blocking=True), not fire-and-forget.
    assert ("lock", "lock", True) in acted


async def test_goodnight_warns_when_a_lock_fails(le, monkeypatch):
    acted = _seam_spy(le, monkeypatch, lock_ok=False)
    h = FakeHass()
    h.states.set("light.lr", "on")
    h.states.set("lock.front", "unlocked")
    res = await le.try_local(h, "goodnight", "sir")
    assert res is not None
    # Must NOT claim the house is secured when a lock did not confirm.
    assert "all locks secured" not in res.text.lower()
    assert "lock" in res.text.lower()  # an honest caution about the lock(s)
