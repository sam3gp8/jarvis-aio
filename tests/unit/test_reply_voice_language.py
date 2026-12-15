"""A voice reply speaks with the voice of the turn's language (issue #718).

Two pipelines both use JARVIS: English (Piper, Jarvis voice) and German (Piper,
a German voice). A German turn used to be spoken by the preferred (English)
pipeline's engine with ``en_GB-jarvis-*`` forced on top, so the English voice
read German text. Now a non-English turn on ``tts_engine: auto`` takes the
engine + voice of the pipeline for its language; English keeps the old path."""
import sys
import types

import pytest


class _State:
    def __init__(self, entity_id):
        self.entity_id, self.state, self.attributes = entity_id, "unknown", {}


class _Hass:
    def __init__(self, tts_entities):
        self._st = {e: _State(e) for e in tts_entities}
        self.data = {}
        self.calls = []
        self.services = self

    class _S:
        pass

    @property
    def states(self):
        s = _Hass._S()
        s.get = lambda eid: self._st.get(eid)
        s.async_all = lambda domain=None: list(self._st.values())
        return s

    async def async_call(self, domain, service, data, target=None, blocking=False):
        self.calls.append((domain, service, data, target))


def _pipe(name, lang, engine, voice, tts_lang, agent="conversation.jarvis"):
    return types.SimpleNamespace(name=name, language=lang, tts_engine=engine,
                                 tts_voice=voice, tts_language=tts_lang,
                                 conversation_engine=agent)


EN = _pipe("Assist English", "en", "tts.piper", "en_GB-Jarvis_Real-medium", "en_US")
DE = _pipe("Assist German", "de", "tts.piper_de", "de_DE-thorsten-medium", "de_DE")


@pytest.fixture
def tts(load, monkeypatch):
    ap = types.ModuleType("homeassistant.components.assist_pipeline")
    ap.async_get_pipelines = lambda hass: [EN, DE]
    ap.async_get_pipeline = lambda hass, pid=None: EN      # preferred = English
    comps = sys.modules.get("homeassistant.components") or types.ModuleType(
        "homeassistant.components")
    # monkeypatch.setattr, not a plain assignment: the fake pipeline module must
    # not outlive this test (it leaked into test_tts_voice_mode).
    monkeypatch.setattr(comps, "assist_pipeline", ap, raising=False)
    monkeypatch.setitem(sys.modules, "homeassistant.components", comps)
    monkeypatch.setitem(sys.modules, "homeassistant.components.assist_pipeline", ap)
    return load("tts_helper")


def test_german_turn_uses_german_pipeline_voice(tts):
    hass = _Hass(["tts.piper", "tts.piper_de"])
    assert tts.reply_tts_for_language(hass, "auto", "de", "conversation.jarvis") == (
        "tts.piper_de", "de_DE-thorsten-medium", "de_DE")


def test_region_code_matches(tts):
    hass = _Hass(["tts.piper", "tts.piper_de"])
    assert tts.reply_tts_for_language(hass, "auto", "de-DE")[0] == "tts.piper_de"


def test_english_turn_keeps_existing_behaviour(tts):
    hass = _Hass(["tts.piper", "tts.piper_de"])
    # preferred pipeline engine, no explicit voice → JARVIS voice in announce
    assert tts.reply_tts_for_language(hass, "auto", "en") == ("tts.piper", None, None)


def test_explicit_engine_is_respected(tts):
    hass = _Hass(["tts.piper", "tts.piper_de"])
    assert tts.reply_tts_for_language(hass, "tts.piper", "de") == ("tts.piper", None, None)


def test_no_pipeline_for_language_falls_back(tts):
    hass = _Hass(["tts.piper", "tts.piper_de"])
    assert tts.reply_tts_for_language(hass, "auto", "fr") == ("tts.piper", None, None)


def test_dead_engine_is_skipped(tts):
    hass = _Hass(["tts.piper"])            # German engine not loaded
    assert tts.reply_tts_for_language(hass, "auto", "de") == ("tts.piper", None, None)


def test_own_agent_pipeline_wins(tts, monkeypatch):
    other = _pipe("Other German", "de", "tts.other_de", "x", "de_DE",
                  agent="conversation.home_assistant")
    sys.modules["homeassistant.components.assist_pipeline"].async_get_pipelines = (
        lambda hass: [EN, other, DE])
    hass = _Hass(["tts.piper", "tts.piper_de", "tts.other_de"])
    assert tts.reply_tts_for_language(hass, "auto", "de", "conversation.jarvis")[0] == "tts.piper_de"


@pytest.mark.asyncio
async def test_announce_uses_explicit_voice(tts):
    hass = _Hass(["tts.piper_de"])
    ok = await tts.async_announce(hass, "Es ist bewölkt.", "tts.piper_de",
                                  ["media_player.workshop"], context="reply",
                                  voice="de_DE-thorsten-medium", language="de_DE")
    assert ok
    data = hass.calls[0][2]
    assert data["options"] == {"voice": "de_DE-thorsten-medium"}
    assert "language" not in data          # Piper: the voice name carries it


@pytest.mark.asyncio
async def test_announce_without_voice_keeps_jarvis_voice(tts):
    hass = _Hass(["tts.piper"])
    await tts.async_announce(hass, "Cloudy, sir.", "tts.piper",
                             ["media_player.workshop"], context="reply")
    assert hass.calls[0][2]["options"] == {"voice": "en_GB-jarvis-medium"}


def test_pipeline_without_voice_does_not_force_jarvis_voice(tts):
    nov = _pipe("Assist German", "de", "tts.piper_de", None, "de_DE")
    sys.modules["homeassistant.components.assist_pipeline"].async_get_pipelines = (
        lambda hass: [EN, nov])
    hass = _Hass(["tts.piper", "tts.piper_de"])
    assert tts.reply_tts_for_language(hass, "auto", "de") == ("tts.piper_de", "", "de_DE")


@pytest.mark.asyncio
async def test_announce_empty_voice_uses_engine_default(tts):
    hass = _Hass(["tts.piper_de"])
    await tts.async_announce(hass, "Hallo.", "tts.piper_de",
                             ["media_player.workshop"], context="reply", voice="")
    assert "options" not in hass.calls[0][2]
