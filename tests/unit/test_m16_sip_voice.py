"""M16 follow-up — SIP calls speak in JARVIS's own voice (tts_entity/voice/language)
with a retry-without-voice safety. Default-OFF and additive.

Covers the voice-payload assembly and the background dispatch/retry in sip_call.
JARVIS's actual voice resolution lives in tts_helper (its own tests); here the
tts_helper surface is stubbed so these tests exercise sip_call's logic.
"""
import sys
import types

import pytest

from fakes import FakeHass

MUM = "+15559870000"


@pytest.fixture
def sip(load):
    mod = load("sip_call")
    mod.reset_for_tests()
    yield mod
    mod.reset_for_tests()


def _opt_from(sip, monkeypatch, cfg):
    monkeypatch.setattr(sip, "_opt", lambda h, k, d=None: cfg.get(k, d))


def _stub_tts(monkeypatch, *, entity, voice, language):
    """Inject a jc.tts_helper stub so `from . import tts_helper` in _voice_fields
    resolves a known engine/voice/language."""
    stub = types.ModuleType("jc.tts_helper")
    stub.resolve_tts_entity = lambda hass, configured: entity
    stub.voice_options = lambda hass, te, runtime_configs=None: ({"voice": voice} if voice else {})
    stub.voice_language = lambda hass, te, runtime_configs=None: language
    monkeypatch.setitem(sys.modules, "jc.tts_helper", stub)
    jc = sys.modules.get("jc")
    if jc is not None:
        monkeypatch.setattr(jc, "tts_helper", stub, raising=False)


# ── _voice_fields assembly ────────────────────────────────────────────────────

def test_send_voice_off_adds_nothing(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": False})
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language="en")
    assert sip._voice_fields(FakeHass()) == {}


def test_send_voice_on_piper_sends_entity_and_voice_no_language(sip, monkeypatch):
    # voice_language() returns None for Piper, so no language field is added.
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": True})
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip._voice_fields(FakeHass()) == {
        "tts_entity": "tts.piper",
        "voice": "en_GB-jarvis-medium",
    }


def test_send_voice_on_non_piper_sends_language_too(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": True})
    _stub_tts(monkeypatch, entity="tts.cloud", voice="ryan", language="en-US")
    assert sip._voice_fields(FakeHass()) == {
        "tts_entity": "tts.cloud",
        "voice": "ryan",
        "language": "en-US",
    }


def test_voice_without_engine_sends_nothing(sip, monkeypatch):
    # The voice ID only exists inside its engine — no engine, no voice fields.
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": True})
    _stub_tts(monkeypatch, entity=None, voice="en_GB-jarvis-medium", language="en")
    assert sip._voice_fields(FakeHass()) == {}


def test_voice_field_names_are_configurable(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {
        "sip_call_send_voice": True,
        "sip_call_tts_entity_field": "engine",
        "sip_call_voice_field": "voice_id",
        "sip_call_language_field": "lang",
    })
    _stub_tts(monkeypatch, entity="tts.cloud", voice="ryan", language="en-US")
    assert sip._voice_fields(FakeHass()) == {
        "engine": "tts.cloud",
        "voice_id": "ryan",
        "lang": "en-US",
    }


# ── default: on for Google Voice, off for other services, switch overrides ──────

def test_default_on_for_google_voice(sip, monkeypatch):
    # No explicit switch, Google Voice call service → voice is sent by default.
    _opt_from(sip, monkeypatch, {"sip_call_service": "google_voice.place_call"})
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip.send_voice(FakeHass()) is True
    assert sip._voice_fields(FakeHass()) == {
        "tts_entity": "tts.piper", "voice": "en_GB-jarvis-medium"}


def test_default_off_for_other_service(sip, monkeypatch):
    # No explicit switch, an unknown service → the voice fields are NOT sent.
    _opt_from(sip, monkeypatch, {"sip_call_service": "voip.call"})
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip.send_voice(FakeHass()) is False
    assert sip._voice_fields(FakeHass()) == {}


def test_explicit_off_overrides_google_voice(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {"sip_call_service": "google_voice.place_call",
                                 "sip_call_send_voice": False})
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip.send_voice(FakeHass()) is False
    assert sip._voice_fields(FakeHass()) == {}


def test_explicit_on_overrides_other_service(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {"sip_call_service": "voip.call",
                                 "sip_call_send_voice": True})
    _stub_tts(monkeypatch, entity="tts.cloud", voice="ryan", language="en-US")
    assert sip.send_voice(FakeHass()) is True
    assert sip._voice_fields(FakeHass()) == {
        "tts_entity": "tts.cloud", "voice": "ryan", "language": "en-US"}


# ── dispatch + retry-without-voice ──────────────────────────────────────────────

class _RecServices:
    """Records (domain, service, data, blocking); optionally raises when a given
    field is present, to model a call service that rejects an unknown voice."""

    def __init__(self, *, reject_field=None, reject_error=None, registered=()):
        self.calls = []
        self._reject_field = reject_field
        self._reject_error = reject_error
        self._reg = {}
        for d, s in registered:
            self._reg.setdefault(d, {})[s] = None

    async def async_call(self, domain, service, data=None, blocking=False, **kwargs):
        self.calls.append((domain, service, dict(data or {}), blocking))
        if self._reject_field and self._reject_field in (data or {}):
            raise self._reject_error

    def has_service(self, domain, service):
        return service in self._reg.get(domain, {})


class _RecHass:
    def __init__(self, services):
        self._services = services
        self.data = {}

    @property
    def services(self):
        return self._services


async def test_dispatch_success_sends_everything_once_non_blocking(sip):
    svc = _RecServices()
    hass = _RecHass(svc)
    data = {"number": MUM, "voice": "en_GB-jarvis-medium", "tts_entity": "tts.piper"}
    res = await sip._dispatch(hass, "google_voice", "place_call", data,
                              ["voice", "caller_id"])
    assert res == {"ok": True, "dropped": []}
    assert len(svc.calls) == 1
    assert svc.calls[0][2].get("voice") == "en_GB-jarvis-medium"
    # blocking=False: HA validates synchronously but the call handler runs
    # detached, so a minutes-long call never holds up the voice turn.
    assert svc.calls[0][3] is False


async def test_dispatch_drops_rejected_voice_and_retries(sip):
    # A service that rejects the voice field: drop it and retry so the call isn't
    # lost over a voice setting. (With blocking=False the rejection is raised during
    # validation — before any dialing — so a retry can never ring twice.)
    svc = _RecServices(reject_field="voice", reject_error=ValueError("no such voice"))
    hass = _RecHass(svc)
    data = {"number": MUM, "voice": "bad-voice", "tts_entity": "tts.piper"}
    res = await sip._dispatch(hass, "google_voice", "place_call", data,
                              ["voice", "caller_id"])
    assert res["ok"] is True and res["dropped"] == ["voice"]
    assert len(svc.calls) == 2
    assert "voice" in svc.calls[0][2]       # first carried the voice (rejected)
    assert "voice" not in svc.calls[1][2]   # retry dropped it
    assert svc.calls[1][2].get("number") == MUM
    assert svc.calls[1][2].get("tts_entity") == "tts.piper"


async def test_dispatch_drops_rejected_caller_id_and_retries(sip):
    # The Google Voice gateway rejects a caller_id field; dropping it lets the call
    # through (Sam's "not a valid option at 'caller_id'" → call never placed).
    svc = _RecServices(reject_field="caller_id",
                       reject_error=ValueError("not a valid option at 'caller_id'"))
    hass = _RecHass(svc)
    data = {"number": MUM, "caller_id": "+15550000000"}
    res = await sip._dispatch(hass, "google_voice", "place_call", data,
                              ["voice", "caller_id"])
    assert res["ok"] is True and res["dropped"] == ["caller_id"]
    assert len(svc.calls) == 2
    assert "caller_id" not in svc.calls[1][2]
    assert svc.calls[1][2].get("number") == MUM


async def test_dispatch_surfaces_failure_when_no_extra_helps(sip):
    # A core field is wrong: dropping the optional extras can't save it, so the real
    # reason surfaces and nothing is reported as placed.
    svc = _RecServices(reject_field="number", reject_error=ValueError("bad number"))
    hass = _RecHass(svc)
    data = {"number": "garbage", "voice": "v", "caller_id": "+1555"}
    res = await sip._dispatch(hass, "google_voice", "place_call", data,
                              ["voice", "caller_id"])
    assert res["ok"] is False
    assert "bad number" in res["reason"]


# ── place_call wiring ────────────────────────────────────────────────────────

async def test_place_call_with_voice_dispatches_inline_and_reports_calling(sip, monkeypatch):
    """Google Voice (voice on by default): place_call carries JARVIS's voice,
    dispatches non-blocking (handler detached) and returns 'calling'."""
    _opt_from(sip, monkeypatch, {
        "sip_enabled": True,
        "sip_call_service": "google_voice.place_call",
        "sip_contacts": {"Mum": MUM},
        # no explicit sip_call_send_voice → on by default for Google Voice
    })
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    svc = _RecServices(registered=(("google_voice", "place_call"),))
    hass = _RecHass(svc)

    res = await sip.place_call(hass, to="Mum")
    assert res.get("success") is True and res.get("status") == "calling"
    assert len(svc.calls) == 1
    sent = svc.calls[0][2]
    assert sent.get("tts_entity") == "tts.piper"
    assert sent.get("voice") == "en_GB-jarvis-medium"
    assert sent.get("number") == MUM
    assert svc.calls[0][3] is False     # non-blocking: never holds the voice turn


async def test_place_call_reports_failure_and_starts_no_cooldown(sip, monkeypatch):
    """A call the service rejects outright reports the failure (not 'calling') and
    does NOT start the dedup cooldown, so the owner's next try isn't refused for a
    call that never went out."""
    _opt_from(sip, monkeypatch, {
        "sip_enabled": True,
        "sip_call_service": "google_voice.place_call",
        "sip_contacts": {"Mum": MUM},
    })
    _stub_tts(monkeypatch, entity=None, voice=None, language=None)  # no voice fields
    svc = _RecServices(reject_field="number", reject_error=ValueError("line down"),
                       registered=(("google_voice", "place_call"),))
    hass = _RecHass(svc)

    res = await sip.place_call(hass, to="Mum")
    assert "success" not in res
    assert "line down" in res.get("error", "")
    # dedup cooldown not started → an immediate retry is NOT refused as "just tried".
    res2 = await sip.place_call(hass, to="Mum")
    assert "just tried" not in (res2.get("error") or "")


async def test_place_call_without_voice_is_non_blocking(sip, monkeypatch):
    """send_voice OFF: no voice fields, dispatched non-blocking, returns success."""
    _opt_from(sip, monkeypatch, {
        "sip_enabled": True,
        "sip_call_service": "google_voice.place_call",
        "sip_contacts": {"Mum": MUM},
        "sip_call_send_voice": False,
    })
    svc = _RecServices(registered=(("google_voice", "place_call"),))
    hass = _RecHass(svc)

    res = await sip.place_call(hass, to="Mum")
    assert res.get("success") is True
    assert len(svc.calls) == 1
    sent = svc.calls[0][2]
    assert "tts_entity" not in sent and "voice" not in sent
    assert svc.calls[0][3] is False
    assert len(svc.calls) == 1
    assert svc.calls[0][3] is False      # blocking=False, inline
    assert "voice" not in svc.calls[0][2]
    assert "tts_entity" not in svc.calls[0][2]


# ── engine, language and voice picked from Home Assistant in the panel ─────────

def test_picked_engine_language_and_voice_are_sent(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {
        "sip_call_service": "google_voice.place_call",
        "sip_call_tts_engine": "tts.google_cloud",
        "sip_call_tts_language": "en-GB",
        "sip_call_tts_voice": "en-GB-Neural2-B",
    })
    # JARVIS's own reply voice must not leak into a picked engine.
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip._voice_fields(FakeHass()) == {
        "tts_entity": "tts.google_cloud",
        "language": "en-GB",
        "voice": "en-GB-Neural2-B",
    }


def test_picked_piper_voice_keeps_its_language(sip, monkeypatch):
    # The voice came from that language's list, so the language goes with it.
    _opt_from(sip, monkeypatch, {
        "sip_call_send_voice": True,
        "sip_call_tts_engine": "tts.piper",
        "sip_call_tts_language": "en_US",
        "sip_call_tts_voice": "en_US-lessac-medium",
    })
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip._voice_fields(FakeHass()) == {
        "tts_entity": "tts.piper", "language": "en_US", "voice": "en_US-lessac-medium"}


def test_picked_engine_alone_uses_engine_defaults(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": True,
                                 "sip_call_tts_engine": "tts.google_cloud"})
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip._voice_fields(FakeHass()) == {"tts_entity": "tts.google_cloud"}


def test_voice_without_language_is_not_sent(sip, monkeypatch):
    # A voice ID only means something inside its language's list.
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": True,
                                 "sip_call_tts_engine": "tts.google_cloud",
                                 "sip_call_tts_voice": "en-GB-Neural2-B"})
    _stub_tts(monkeypatch, entity="tts.piper", voice=None, language=None)
    assert sip._voice_fields(FakeHass()) == {"tts_entity": "tts.google_cloud"}


def test_blank_engine_keeps_jarvis_voice(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": True, "sip_call_tts_engine": "",
                                 "sip_call_tts_voice": "ignored"})
    _stub_tts(monkeypatch, entity="tts.piper", voice="en_GB-jarvis-medium", language=None)
    assert sip._voice_fields(FakeHass()) == {
        "tts_entity": "tts.piper", "voice": "en_GB-jarvis-medium"}


def test_picked_voice_off_switch_still_wins(sip, monkeypatch):
    _opt_from(sip, monkeypatch, {"sip_call_send_voice": False,
                                 "sip_call_tts_engine": "tts.google_cloud",
                                 "sip_call_tts_language": "en-GB"})
    _stub_tts(monkeypatch, entity="tts.piper", voice=None, language=None)
    assert sip._voice_fields(FakeHass()) == {}
