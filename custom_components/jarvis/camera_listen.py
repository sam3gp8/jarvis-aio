"""#552 (listen half): JARVIS hears a camera.

The talk half (``camera_audio.py`` / ``jarvis.camera_speak``, 9.167.0) let JARVIS
speak *through* a camera's speaker. This is the symmetric direction the reporter
asked for: JARVIS captures a few seconds of a camera's audio and transcribes it,
so it can answer "what's going on in the garage?" (and pair with a later
speaker-ID step).

Deliberate shape:
  * **On-demand only.** A ``listen_to_camera`` call grabs a *bounded* window —
    there is no always-on recording of a camera's audio.
  * **Gated OFF by default.** Camera audio is privacy-sensitive, so nothing is
    captured until the owner turns on *Listen to cameras* in Settings → Cameras,
    exactly like the talk half ships muted.

Pipeline: resolve the camera → resolve an audio source (the camera's own stream
source, or an explicit per-camera override) → ffmpeg pulls N seconds to 16 kHz
mono 16-bit PCM → the configured STT engine transcribes it. The two I/O seams
(``_capture_pcm`` for ffmpeg, ``_transcribe`` for STT) are small and isolated so
the orchestration is unit-tested with them mocked. Fail-soft: every path returns
a dict, never raises.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

_LOGGER = logging.getLogger(__name__)

DEFAULT_SECONDS = 8
MAX_SECONDS = 30
_SAMPLE_RATE = 16000
_PCM_CHUNK = 8192  # bytes per chunk fed to the STT stream


# ── config (same precedence the other camera modules use) ─────────────────────

def _cfg(hass, entry, key, default):
    try:
        from . import jarvis_config
        if entry is not None:
            return jarvis_config.runtime_get(hass, entry, key, default)
        return jarvis_config.get(key, default)
    except Exception:
        return default


def _cfg_json(hass, entry, key, default):
    raw = _cfg(hass, entry, key, default)
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return default
    return raw


def enabled(hass, entry=None) -> bool:
    """Master 'off until requested' gate. Ships OFF: JARVIS never captures a
    camera's audio until the owner turns it on in Settings → Cameras."""
    return bool(_cfg(hass, entry, "camera_listen_enabled", False))


# ── audio source resolution ───────────────────────────────────────────────────

def _go2rtc_rtsp_host(hass, entry) -> Optional[str]:
    """Host of the go2rtc server, from ``go2rtc_base_url``. go2rtc serves RTSP on
    :8554 (the port Frigate restreams on), so that's where we read streams."""
    raw = str(_cfg(hass, entry, "go2rtc_base_url", "") or "").strip()
    if not raw:
        return None
    try:
        from urllib.parse import urlparse
        return urlparse(raw if "://" in raw else "http://" + raw).hostname or None
    except Exception:
        return None


def _go2rtc_audio_source(hass, entry, camera_id: str) -> Optional[str]:
    """The go2rtc RTSP URL for this camera's richest stream — the one named in
    ``camera_backchannel_map`` (the Frigate ``_2`` live stream that carries the
    ``#audio=`` track). HA's plain camera restream is usually the detect/record
    stream with no audio, so this is what listening actually needs. None unless
    both go2rtc and an explicit backchannel-map entry are configured (#552)."""
    host = _go2rtc_rtsp_host(hass, entry)
    if not host:
        return None
    mapping = _cfg_json(hass, entry, "camera_backchannel_map", {}) or {}
    if not isinstance(mapping, dict):
        return None
    short = camera_id.split(".", 1)[-1]
    stream = mapping.get(camera_id) or mapping.get(short)
    if not stream:
        return None
    return "rtsp://%s:8554/%s" % (host, stream)


async def _audio_source(hass, entry, camera_id: str) -> Optional[str]:
    """Primary URL ffmpeg reads this camera's audio from. Order:
      1. an explicit ``camera_listen_source`` override (the user knows best),
      2. the camera's go2rtc ``_2``/backchannel stream, which carries audio where
         HA's plain restream does not (Frigate exposes the audio-less detect
         stream as the camera entity) — #552,
      3. the camera's own stream source as Home Assistant reports it.
    When the primary yields no audio, ``listen`` falls back to (2) via
    ``_go2rtc_audio_source``."""
    mapping = _cfg_json(hass, entry, "camera_listen_source", {}) or {}
    short = camera_id.split(".", 1)[-1]
    if isinstance(mapping, dict):
        val = mapping.get(camera_id) or mapping.get(short)
        if val:
            return str(val)
    alt = _go2rtc_audio_source(hass, entry, camera_id)
    if alt:
        return alt
    try:
        from homeassistant.components import camera as ha_camera
        getter = getattr(ha_camera, "async_get_stream_source", None)
        if getter is not None:
            src = await getter(hass, camera_id)
            if src:
                return str(src)
    except Exception as exc:
        _LOGGER.debug("stream source lookup failed for %s: %s", camera_id, exc)
    return None


# ── ffmpeg capture seam ────────────────────────────────────────────────────────

def _ffmpeg_binary(hass) -> str:
    try:
        from homeassistant.components.ffmpeg import get_ffmpeg_manager
        mgr = get_ffmpeg_manager(hass)
        binary = getattr(mgr, "binary", None)
        if binary:
            return str(binary)
    except Exception:
        pass
    return "ffmpeg"


async def _capture_pcm(hass, source: str, seconds: int) -> bytes:
    """Pull ``seconds`` of audio from ``source`` as 16 kHz mono signed-16-bit PCM
    via ffmpeg. Isolated I/O seam (mocked in tests)."""
    binary = _ffmpeg_binary(hass)
    args = ["-nostdin", "-loglevel", "error"]
    if str(source).lower().startswith("rtsp"):
        args += ["-rtsp_transport", "tcp"]
    args += ["-i", source, "-t", str(seconds),
             "-vn", "-ac", "1", "-ar", str(_SAMPLE_RATE), "-f", "s16le", "pipe:1"]
    proc = await asyncio.create_subprocess_exec(
        binary, *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=seconds + 15)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        raise RuntimeError("audio capture timed out")
    if not out:
        detail = (err or b"").decode("utf-8", "replace").strip()[:200]
        raise RuntimeError(detail or "no audio captured")
    return out


# ── STT seam ───────────────────────────────────────────────────────────────────

def _stt_engine_id(hass, entry) -> Optional[str]:
    """The STT entity to transcribe with: an explicit override, else the
    speaker-ID delegate the owner already configured, else any stt.* entity."""
    for key in ("camera_listen_stt", "voice_recognition_delegate_stt"):
        val = str(_cfg(hass, entry, key, "") or "").strip()
        if val:
            return val
    try:
        for state in hass.states.async_all("stt"):
            return state.entity_id
    except Exception:
        pass
    return None


def _stt_entity(hass, engine_id: str):
    """Resolve an STT entity object across HA versions (mirrors stt.py)."""
    try:
        from homeassistant.components import stt as ha_stt
        getter = getattr(ha_stt, "async_get_speech_to_text_entity", None)
        if getter is not None:
            return getter(hass, engine_id)
    except Exception:
        pass
    try:
        comp = hass.data.get("entity_components", {}).get("stt")
        if comp is not None:
            return comp.get_entity(engine_id)
    except Exception:
        pass
    return None


async def _transcribe(hass, pcm: bytes, language: str, engine_id: str) -> str:
    """Transcribe raw 16 kHz mono PCM through the STT entity. Isolated seam."""
    entity = _stt_entity(hass, engine_id)
    if entity is None:
        raise RuntimeError("STT engine '%s' is unavailable" % engine_id)
    from homeassistant.components import stt as ha_stt
    metadata = ha_stt.SpeechMetadata(
        language=language or "en-US",
        format=ha_stt.AudioFormats.WAV,
        codec=ha_stt.AudioCodecs.PCM,
        bit_rate=ha_stt.AudioBitRates.BITRATE_16,
        sample_rate=ha_stt.AudioSampleRates.SAMPLERATE_16000,
        channel=ha_stt.AudioChannels.CHANNEL_MONO,
    )

    async def _stream():
        for i in range(0, len(pcm), _PCM_CHUNK):
            yield pcm[i:i + _PCM_CHUNK]

    result = await entity.async_process_audio_stream(metadata, _stream())
    return str(getattr(result, "text", "") or "").strip()


# ── orchestration ──────────────────────────────────────────────────────────────

async def listen(hass, camera_ref: str, *, entry: Any = None,
                 seconds: Optional[int] = None,
                 language: Optional[str] = None) -> dict:
    """Capture a bounded window of a camera's audio and transcribe it. Returns a
    result dict (``{camera, seconds, heard[, note]}`` or ``{error}``); never
    raises."""
    if hass is None:
        return {"error": "no hass"}
    if not enabled(hass, entry):
        return {"error": "Camera listening is off. Turn on 'Listen to cameras' "
                         "in Settings → Cameras to let JARVIS hear a camera."}
    try:
        from .camera import resolve_camera_entity
        entity_id, available = resolve_camera_entity(hass, str(camera_ref or ""))
    except Exception as exc:
        return {"error": "camera lookup failed: %s" % exc}
    if entity_id is None:
        return {"error": "No camera matches '%s'." % camera_ref,
                "available_cameras": available or []}

    try:
        secs = int(seconds) if seconds else DEFAULT_SECONDS
    except Exception:
        secs = DEFAULT_SECONDS
    secs = max(1, min(secs, MAX_SECONDS))

    source = await _audio_source(hass, entry, entity_id)
    if not source:
        return {"camera": entity_id,
                "error": "No audio source for %s — set an RTSP URL (with audio) "
                         "for it under camera_listen_source, or check the camera "
                         "exposes audio." % entity_id}

    engine = _stt_engine_id(hass, entry)
    if not engine:
        return {"camera": entity_id,
                "error": "No speech-to-text engine is configured, so JARVIS "
                         "can't transcribe camera audio."}

    # Capture from the primary source; if it carries no audio (Frigate often
    # exposes the audio-less detect stream as the camera entity), fall back to
    # the go2rtc '_2'/backchannel stream, which carries the #audio= track (#552).
    candidates: list[str] = []
    for cand in (source, _go2rtc_audio_source(hass, entry, entity_id)):
        if cand and cand not in candidates:
            candidates.append(cand)
    pcm = b""
    cap_error = None
    for cand in candidates:
        try:
            pcm = await _capture_pcm(hass, cand, secs)
        except Exception as exc:
            from .diagnostics import _scrub_secrets_in_text
            cap_error = _scrub_secrets_in_text(str(exc))
            safe_cand = _scrub_secrets_in_text(str(cand))
            _LOGGER.debug("camera_listen: capture from %s failed: %s", safe_cand, cap_error)
            continue
        if pcm:
            break
    if not pcm:
        return {"camera": entity_id,
                "error": "Couldn't capture audio from %s (%s). If the camera has "
                         "a mic, point camera_listen_source at a stream that "
                         "carries audio — e.g. a Frigate restream with #audio=."
                         % (entity_id, cap_error or "no audio on the stream")}

    try:
        text = await _transcribe(hass, pcm, language or "en-US", engine)
    except Exception as exc:
        return {"camera": entity_id,
                "error": "Transcription failed: %s" % exc}

    out: dict = {"camera": entity_id, "seconds": secs, "heard": text}
    if not text:
        out["note"] = "nothing audible / no speech detected"
    return out
