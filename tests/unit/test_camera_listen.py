"""#552 (listen half): JARVIS hears a camera — on-demand capture + transcribe.

The two I/O seams (ffmpeg capture, STT) are mocked; these cover the gate,
camera/source/engine resolution, the happy path, and every failure mode.
"""
import asyncio
import sys
import types

import pytest

from fakes import FakeHass


def _inject_config(monkeypatch, cfg):
    mod = types.ModuleType("jc.jarvis_config")
    mod.get = lambda key, default=None: cfg.get(key, default)
    mod.runtime_get = lambda hass, entry, key, default=None: cfg.get(key, default)
    monkeypatch.setitem(sys.modules, "jc.jarvis_config", mod)


def _inject_camera(monkeypatch, resolver):
    mod = types.ModuleType("jc.camera")
    mod.resolve_camera_entity = resolver
    monkeypatch.setitem(sys.modules, "jc.camera", mod)


def _resolver_ok(entity="camera.garage"):
    return lambda hass, ref: (entity, None)


def _resolver_miss(available=("Garage", "Front Door")):
    return lambda hass, ref: (None, list(available))


@pytest.fixture
def cl(load):
    return load("camera_listen")


def _run(coro):
    return asyncio.run(coro)


# ── gate + resolution guards ──────────────────────────────────────────────────

def test_gate_off_by_default(cl, monkeypatch):
    _inject_config(monkeypatch, {})  # camera_listen_enabled unset → False
    res = _run(cl.listen(FakeHass(), "garage"))
    assert "error" in res and "off" in res["error"].lower()


def test_unknown_camera(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True})
    _inject_camera(monkeypatch, _resolver_miss())
    res = _run(cl.listen(FakeHass(), "spaceship"))
    assert "error" in res and res["available_cameras"] == ["Garage", "Front Door"]


# ── happy path + seconds clamp ────────────────────────────────────────────────

def test_happy_path(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True,
                                 "camera_listen_stt": "stt.whisper"})
    _inject_camera(monkeypatch, _resolver_ok("camera.garage"))

    async def _src(hass, entry, cam):
        return "rtsp://cam/stream"
    seen = {}

    async def _cap(hass, source, seconds):
        seen["source"] = source
        seen["seconds"] = seconds
        return b"PCMDATA" * 100

    async def _tx(hass, pcm, language, engine):
        seen["engine"] = engine
        seen["pcm_len"] = len(pcm)
        return "someone is talking in the garage"

    monkeypatch.setattr(cl, "_audio_source", _src)
    monkeypatch.setattr(cl, "_capture_pcm", _cap)
    monkeypatch.setattr(cl, "_transcribe", _tx)
    res = _run(cl.listen(FakeHass(), "garage", seconds=12))
    assert res["camera"] == "camera.garage"
    assert res["seconds"] == 12
    assert res["heard"] == "someone is talking in the garage"
    assert "note" not in res
    assert seen["source"] == "rtsp://cam/stream"
    assert seen["engine"] == "stt.whisper"
    assert seen["pcm_len"] > 0


def test_seconds_clamped(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True,
                                 "camera_listen_stt": "stt.whisper"})
    _inject_camera(monkeypatch, _resolver_ok())
    caps = []

    async def _src(hass, entry, cam):
        return "rtsp://cam/stream"

    async def _cap(hass, source, seconds):
        caps.append(seconds)
        return b"x"

    async def _tx(hass, pcm, language, engine):
        return "ok"
    monkeypatch.setattr(cl, "_audio_source", _src)
    monkeypatch.setattr(cl, "_capture_pcm", _cap)
    monkeypatch.setattr(cl, "_transcribe", _tx)
    _run(cl.listen(FakeHass(), "garage", seconds=999))   # > MAX
    _run(cl.listen(FakeHass(), "garage", seconds=0))     # falsy → default
    assert caps == [cl.MAX_SECONDS, cl.DEFAULT_SECONDS]


# ── failure modes ─────────────────────────────────────────────────────────────

def test_no_audio_source(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True,
                                 "camera_listen_stt": "stt.whisper"})
    _inject_camera(monkeypatch, _resolver_ok())

    async def _src(hass, entry, cam):
        return None
    monkeypatch.setattr(cl, "_audio_source", _src)
    res = _run(cl.listen(FakeHass(), "garage"))
    assert "error" in res and "audio source" in res["error"]


def test_no_stt_engine(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True})  # no engine cfg
    _inject_camera(monkeypatch, _resolver_ok())

    async def _src(hass, entry, cam):
        return "rtsp://cam/stream"
    monkeypatch.setattr(cl, "_audio_source", _src)
    res = _run(cl.listen(FakeHass(), "garage"))  # no stt.* state, no cfg
    assert "error" in res and "speech-to-text" in res["error"]


def test_no_audio_track_reports_actionable_error(cl, monkeypatch):
    # A stream with no audio track → an actionable error that points the user at
    # camera_listen_source (not a silent "heard nothing").
    _inject_config(monkeypatch, {"camera_listen_enabled": True,
                                 "camera_listen_stt": "stt.whisper"})
    _inject_camera(monkeypatch, _resolver_ok())

    async def _src(hass, entry, cam):
        return "rtsp://cam/stream"

    async def _cap(hass, source, seconds):
        return b""   # stream carries no audio track
    monkeypatch.setattr(cl, "_audio_source", _src)
    monkeypatch.setattr(cl, "_capture_pcm", _cap)
    res = _run(cl.listen(FakeHass(), "garage"))
    assert "error" in res and "carries audio" in res["error"]


def test_go2rtc_audio_source_builds_rtsp_url(cl, monkeypatch):
    _inject_config(monkeypatch, {
        "go2rtc_base_url": "http://frigate-host:1984",
        "camera_backchannel_map": {"camera.front_yard": "Front_Yard_2"}})
    assert cl._go2rtc_audio_source(FakeHass(), None, "camera.front_yard") \
        == "rtsp://frigate-host:8554/Front_Yard_2"
    _inject_config(monkeypatch, {})   # no config → None
    assert cl._go2rtc_audio_source(FakeHass(), None, "camera.front_yard") is None


def test_audio_source_prefers_go2rtc_over_ha_restream(cl, monkeypatch):
    # No explicit listen_source, but go2rtc + backchannel map → the '_2' stream
    # (which carries audio) is chosen over HA's audio-less restream.
    _inject_config(monkeypatch, {
        "go2rtc_base_url": "http://frigate-host:1984",
        "camera_backchannel_map": {"garage": "Garage_2"}})
    called = {"ha": False}
    ha_cam = sys.modules["homeassistant.components.camera"]

    async def _stream_source(hass, eid):
        called["ha"] = True
        return "rtsp://ha/restream"
    monkeypatch.setattr(ha_cam, "async_get_stream_source", _stream_source,
                        raising=False)
    src = _run(cl._audio_source(FakeHass(), None, "camera.garage"))
    assert src == "rtsp://frigate-host:8554/Garage_2"
    assert called["ha"] is False   # didn't fall through to the HA restream


def test_listen_falls_back_to_go2rtc_when_primary_has_no_audio(cl, monkeypatch):
    # The reporter's case: camera_listen_source points at the audio-less base
    # stream; listen falls back to the go2rtc '_2' stream and succeeds (#552).
    _inject_config(monkeypatch, {
        "camera_listen_enabled": True, "camera_listen_stt": "stt.whisper",
        "go2rtc_base_url": "http://frigate-host:1984",
        "camera_listen_source":
            {"camera.front_yard": "rtsp://frigate-host:8554/Front_Yard"},
        "camera_backchannel_map": {"camera.front_yard": "Front_Yard_2"}})
    _inject_camera(monkeypatch, _resolver_ok("camera.front_yard"))
    seen = []

    async def _cap(hass, src, secs):
        seen.append(src)
        return b"PCM" if src.endswith("Front_Yard_2") else b""  # base has no audio

    async def _tx(hass, pcm, language, engine):
        return "a voice at the door"
    monkeypatch.setattr(cl, "_capture_pcm", _cap)
    monkeypatch.setattr(cl, "_transcribe", _tx)
    res = _run(cl.listen(FakeHass(), "front yard"))
    assert res["heard"] == "a voice at the door"
    assert seen == ["rtsp://frigate-host:8554/Front_Yard",
                    "rtsp://frigate-host:8554/Front_Yard_2"]  # base first, then _2


def test_empty_transcript_notes_silence(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True,
                                 "camera_listen_stt": "stt.whisper"})
    _inject_camera(monkeypatch, _resolver_ok())

    async def _src(hass, entry, cam):
        return "rtsp://cam/stream"

    async def _cap(hass, source, seconds):
        return b"PCM"

    async def _tx(hass, pcm, language, engine):
        return ""
    monkeypatch.setattr(cl, "_audio_source", _src)
    monkeypatch.setattr(cl, "_capture_pcm", _cap)
    monkeypatch.setattr(cl, "_transcribe", _tx)
    res = _run(cl.listen(FakeHass(), "garage"))
    assert res["heard"] == "" and "audible" in res["note"]


def test_capture_failure_reported(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True,
                                 "camera_listen_stt": "stt.whisper"})
    _inject_camera(monkeypatch, _resolver_ok())

    async def _src(hass, entry, cam):
        return "rtsp://cam/stream"

    async def _cap(hass, source, seconds):
        raise RuntimeError("connection refused")
    monkeypatch.setattr(cl, "_audio_source", _src)
    monkeypatch.setattr(cl, "_capture_pcm", _cap)
    res = _run(cl.listen(FakeHass(), "garage"))
    assert "error" in res and "connection refused" in res["error"]


def test_transcribe_failure_reported(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_enabled": True,
                                 "camera_listen_stt": "stt.whisper"})
    _inject_camera(monkeypatch, _resolver_ok())

    async def _src(hass, entry, cam):
        return "rtsp://cam/stream"

    async def _cap(hass, source, seconds):
        return b"PCM"

    async def _tx(hass, pcm, language, engine):
        raise RuntimeError("engine offline")
    monkeypatch.setattr(cl, "_audio_source", _src)
    monkeypatch.setattr(cl, "_capture_pcm", _cap)
    monkeypatch.setattr(cl, "_transcribe", _tx)
    res = _run(cl.listen(FakeHass(), "garage"))
    assert "error" in res and "Transcription failed" in res["error"]


# ── source resolution ─────────────────────────────────────────────────────────

def test_source_explicit_map_wins(cl, monkeypatch):
    _inject_config(monkeypatch, {
        "camera_listen_source": {"camera.garage": "rtsp://override/audio"}})
    src = _run(cl._audio_source(FakeHass(), None, "camera.garage"))
    assert src == "rtsp://override/audio"


def test_source_map_keyed_by_short_name(cl, monkeypatch):
    _inject_config(monkeypatch, {
        "camera_listen_source": {"garage": "rtsp://short/audio"}})
    src = _run(cl._audio_source(FakeHass(), None, "camera.garage"))
    assert src == "rtsp://short/audio"


def test_source_falls_back_to_stream_source(cl, monkeypatch):
    _inject_config(monkeypatch, {})  # no override map

    async def _stream_source(hass, entity_id):
        return "rtsp://camera-native/stream"
    ha_cam = sys.modules["homeassistant.components.camera"]
    monkeypatch.setattr(ha_cam, "async_get_stream_source", _stream_source,
                        raising=False)
    src = _run(cl._audio_source(FakeHass(), None, "camera.garage"))
    assert src == "rtsp://camera-native/stream"


# ── STT engine selection ──────────────────────────────────────────────────────

def test_engine_prefers_explicit_override(cl, monkeypatch):
    _inject_config(monkeypatch, {"camera_listen_stt": "stt.explicit",
                                 "voice_recognition_delegate_stt": "stt.delegate"})
    assert cl._stt_engine_id(FakeHass(), None) == "stt.explicit"


def test_engine_falls_back_to_delegate(cl, monkeypatch):
    _inject_config(monkeypatch,
                   {"voice_recognition_delegate_stt": "stt.delegate"})
    assert cl._stt_engine_id(FakeHass(), None) == "stt.delegate"


def test_engine_falls_back_to_any_stt_entity(cl, monkeypatch):
    _inject_config(monkeypatch, {})
    hass = FakeHass()
    hass.states.set("stt.whisper", "idle")
    assert cl._stt_engine_id(hass, None) == "stt.whisper"


# ── agent dispatch: tool wiring + language forwarding (#552) ──────────────────

def test_dispatch_forwards_language_to_listen(cl, load, monkeypatch):
    agent = load("agent")
    assert "listen_to_camera" in agent._TOOL_MAP
    assert agent._tool_wants_user_input(agent._exec_listen_to_camera) is True

    seen = {}

    async def _listen(hass, camera_ref, *, entry=None, seconds=None, language=None):
        seen.update(camera=camera_ref, seconds=seconds, language=language)
        return {"camera": "camera.garage", "heard": "ok"}

    monkeypatch.setattr(cl, "listen", _listen)
    ui = types.SimpleNamespace(device_id="d", language="de", text="hör mal")
    out = _run(agent._execute_tool(
        None, "listen_to_camera", {"entity_id": "garage", "seconds": 5}, None, ui))
    assert '"heard"' in out
    assert seen == {"camera": "garage", "seconds": 5, "language": "de"}
