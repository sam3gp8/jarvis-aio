"""Google Voice texting (sms_link): a firing reminder is also texted to the
owner when the switch is on, and when nobody is home the text replaces waiting
for someone to come home. With texts off, reminders behave exactly as before."""
import sys
import types
from unittest.mock import MagicMock

import pytest

from fakes import FakeHass

if "homeassistant.helpers.event" not in sys.modules:
    event_module = types.ModuleType("homeassistant.helpers.event")
    event_module.async_track_time_interval = MagicMock()
    sys.modules["homeassistant.helpers.event"] = event_module
elif not hasattr(sys.modules["homeassistant.helpers.event"], "async_track_time_interval"):
    sys.modules["homeassistant.helpers.event"].async_track_time_interval = MagicMock()

OWNER = "+15551230000"


@pytest.fixture
def sms(load):
    mod = load("sms_link")
    mod.reset_for_tests()
    yield mod
    mod.reset_for_tests()


def _hass(sms, monkeypatch, cfg=None):
    cfg = {"sms_owner_number": OWNER, **(cfg or {})}
    monkeypatch.setattr(sms, "_opt", lambda h, k, d=None: cfg.get(k, d))
    h = FakeHass()
    h.services.has_service = lambda d, s: (d, s) == ("google_voice", "send_sms")
    return h


def _texts(h):
    return [c for c in h.service_calls if c[0] == "google_voice"]


async def _run_reminder(load, sms, monkeypatch, *, home, require_home=True, cfg=None):
    rem = load("reminders")
    due = [{"id": 7, "label": "take out the bins", "require_home": require_home,
            "respect_quiet": False, "repeat": None}]
    monkeypatch.setattr(rem, "get_due_reminders", lambda now=None: due)
    monkeypatch.setattr(rem, "get_presence_summary", lambda h: {"anyone_home": home})
    fired, spoken = [], []
    monkeypatch.setattr(rem, "mark_fired", lambda rid: fired.append(rid))
    monkeypatch.setattr(rem, "_advance_repeating", lambda r: None)

    async def _announce(h, text, tts, speakers, **kw):
        spoken.append(text)
    monkeypatch.setattr(rem, "async_announce", _announce)
    h = _hass(sms, monkeypatch, cfg)
    w = rem.ReminderWatcher(h, lambda: "sir", lambda: "tts.x", lambda: ["media_player.a"])
    await w._check_async()
    return h, fired, spoken


async def test_reminder_texted_and_spoken_when_home(load, sms, monkeypatch):
    h, fired, spoken = await _run_reminder(load, sms, monkeypatch, home=True,
                                           cfg={"sms_owner_enabled": True})
    assert fired == [7] and spoken == ["sir, reminder: take out the bins."]
    assert _texts(h)[0][2]["message"] == "sir, reminder: take out the bins."


async def test_reminder_texted_when_away_instead_of_waiting(load, sms, monkeypatch):
    h, fired, spoken = await _run_reminder(load, sms, monkeypatch, home=False,
                                           cfg={"sms_owner_enabled": True})
    assert fired == [7] and spoken == [] and len(_texts(h)) == 1


async def test_reminder_unchanged_when_texts_off(load, sms, monkeypatch):
    h, fired, spoken = await _run_reminder(load, sms, monkeypatch, home=False)
    assert fired == [] and spoken == [] and _texts(h) == []
    h, fired, spoken = await _run_reminder(load, sms, monkeypatch, home=True)
    assert fired == [7] and len(spoken) == 1 and _texts(h) == []
