"""
JARVIS — in-process speaker identification (vocal biometrics, Path B; issue #397).

The voice analog of ``llm_recognition.py``: turn an utterance into a voiceprint
and cosine-match it against the people enrolled in ``voice_roster``. Like the
LLM face matcher, a result here is a **guess** — it is panel/advisory by default
and only becomes a *trusted* identity signal above a conservative threshold with
enough enrolled samples, so a mis-match can never silence an intrusion alert.

This module owns the matching math (pure Python, no heavy deps) and the seam for
the embedding backend. **Step 1 ships the matcher only** — ``embed`` has no
backend yet, so ``backend_available()`` is False and ``identify`` is inert until
Step 2 wires an audio-capture path and a speaker-embedding model. Everything is
best-effort and never raises to the caller.
"""
from __future__ import annotations

import logging
import math
import os
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Decision thresholds (cosine over L2-normalized embeddings, so in [-1, 1]).
# A *trusted* match must clear TRUSTED_THRESHOLD and have at least
# MIN_SAMPLES_FOR_TRUST enrolled samples; a weaker match down to GUESS_THRESHOLD
# is returned as a non-trusted guess (panel only). Conservative on purpose.
TRUSTED_THRESHOLD = 0.75
GUESS_THRESHOLD = 0.55
MIN_SAMPLES_FOR_TRUST = 2


def _cfg(key: str, default):
    try:
        from . import jarvis_config
        return jarvis_config.get(key, default)
    except Exception:
        return default


def cosine(a, b) -> float:
    """Cosine similarity of two equal-length vectors, in [-1, 1]. Returns 0.0
    for mismatched lengths or a zero vector (never raises)."""
    try:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        if na <= 0.0 or nb <= 0.0:
            return 0.0
        return dot / (na * nb)
    except Exception:
        return 0.0


def match(embedding, profiles: list[dict], *,
          trusted_threshold: Optional[float] = None,
          guess_threshold: Optional[float] = None,
          min_samples: Optional[int] = None) -> Optional[dict]:
    """Best cosine match of ``embedding`` against enrolled ``profiles`` (each a
    ``voice_roster`` profile dict). Returns the richest result it can:

      ``{"name", "score" (0-100), "similarity" (-1..1), "count", "trusted": bool}``

    or None when nothing clears the guess floor. ``trusted`` is True only above
    the trusted threshold *and* with enough enrolled samples — that is the line
    a caller must require before letting voice stand an intrusion alert down."""
    t_thr = TRUSTED_THRESHOLD if trusted_threshold is None else trusted_threshold
    g_thr = GUESS_THRESHOLD if guess_threshold is None else guess_threshold
    min_n = MIN_SAMPLES_FOR_TRUST if min_samples is None else min_samples
    if not embedding or not profiles:
        return None

    best = None
    for prof in profiles:
        centroid = prof.get("centroid")
        if not centroid or len(centroid) != len(embedding):
            continue
        sim = cosine(embedding, centroid)
        if best is None or sim > best[0]:
            best = (sim, prof)
    if best is None:
        return None

    sim, prof = best
    if sim < g_thr:
        return None
    count = int(prof.get("count", 0) or 0)
    trusted = bool(sim >= t_thr and count >= min_n)
    return {
        "name": prof.get("name"),
        "score": round(max(0.0, min(1.0, sim)) * 100.0, 1),
        "similarity": round(sim, 4),
        "count": count,
        "trusted": trusted,
    }


def identify(embedding) -> Optional[dict]:
    """Match ``embedding`` against every enrolled voiceprint, using the
    configured thresholds. Returns the match dict (see :func:`match`) or None.
    Reads the roster from disk — call off the event loop. Never raises."""
    try:
        from . import voice_roster
        return match(
            embedding, voice_roster.all_profiles(),
            trusted_threshold=float(_cfg("voice_local_trust_threshold", TRUSTED_THRESHOLD)),
            guess_threshold=float(_cfg("voice_local_guess_threshold", GUESS_THRESHOLD)),
            min_samples=int(_cfg("voice_local_min_samples", MIN_SAMPLES_FOR_TRUST)),
        )
    except Exception as exc:
        _LOGGER.debug("speaker identify failed: %s", exc)
        return None


def enroll(name: str, embedding) -> bool:
    """Fold a voice sample into ``name``'s enrolled profile (delegates to
    ``voice_roster``). Does file I/O — call off the event loop."""
    try:
        from . import voice_roster
        return voice_roster.enroll(name, embedding)
    except Exception as exc:
        _LOGGER.debug("speaker enroll failed: %s", exc)
        return False


# ── embedding backend (pure numpy — no ONNX runtime) ──────────────────────────
# JARVIS runs the speaker-embedding model with numpy alone (``speaker_nn``).
# Home Assistant's container is Alpine/musl on Python 3.14 and installs wheels
# binary-only against its own musl index, which carries NO onnxruntime/sherpa
# wheel — so an in-process ONNX engine simply cannot be installed on a normal HA
# install. numpy, however, is always present. The model is a frozen graph +
# weights that auto-provision into ``<config>/jarvis/models/``; until they are
# present the whole path stays inert (``backend_available() → False``), so a
# default install is untouched.
_TARGET_SR = 16000
_MIN_VOICED_SAMPLES = _TARGET_SR  # ~1.0s of audio; shorter clips ID poorly
_MAX_SAMPLES = _TARGET_SR * 15    # cap so numpy inference cost stays bounded


def model_dir() -> str:
    """Directory holding the frozen speaker model (graph + weights). An explicit
    ``voice_embedding_model_path`` override wins (a directory, or a weights/graph
    file whose folder holds the pair); else ``<config>/jarvis/models``."""
    override = (_cfg("voice_embedding_model_path", "") or "").strip()
    if override:
        if override.endswith((".npz", ".json", ".onnx")):
            return os.path.dirname(override)
        return override
    try:
        from .paths import config_path_str
        return config_path_str("jarvis", "models")
    except Exception:
        return ""


def backend_available() -> bool:
    """Whether the numpy speaker engine is loaded and usable. False unless the
    model files are present, so the in-process path is a strict no-op otherwise."""
    try:
        from . import speaker_nn
        return speaker_nn.available(model_dir())
    except Exception:
        return False


def _decode_wav(wav: bytes):
    """(samples:list[float] in [-1,1], sample_rate) from WAV bytes, mono-downmixed.
    stdlib only. Returns (None, 0) on anything it can't read."""
    try:
        import io
        import wave
        with wave.open(io.BytesIO(wav), "rb") as w:
            ch, width, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(w.getnframes())
        return _pcm_to_float(raw, width, ch), sr
    except Exception as exc:
        _LOGGER.debug("wav decode failed: %s", exc)
        return None, 0


def _pcm_to_float(raw: bytes, width: int, channels: int) -> Optional[list[float]]:
    """16-bit (or 8/32-bit) little-endian PCM → mono float samples in [-1, 1]."""
    import struct
    if width == 2:
        fmt, scale = "<%dh" % (len(raw) // 2), 32768.0
    elif width == 1:
        fmt, scale = "%dB" % len(raw), 128.0   # unsigned 8-bit, centered below
    elif width == 4:
        fmt, scale = "<%di" % (len(raw) // 4), 2147483648.0
    else:
        return None
    try:
        vals = struct.unpack(fmt, raw[: struct.calcsize(fmt)])
    except Exception:
        return None
    if width == 1:
        vals = [v - 128 for v in vals]
    mono = [v / scale for v in vals]
    if channels > 1:
        mono = [sum(mono[i:i + channels]) / channels
                for i in range(0, len(mono) - channels + 1, channels)]
    return mono


def _resample_to_target(samples: list[float], sr: int) -> list[float]:
    """Linear-interpolation resample to _TARGET_SR. Good enough for a speaker
    embedding and keeps us dependency-free (no scipy/numpy)."""
    if sr == _TARGET_SR or sr <= 0 or not samples:
        return samples
    ratio = _TARGET_SR / float(sr)
    n_out = int(len(samples) * ratio)
    out = []
    for i in range(n_out):
        src = i / ratio
        lo = int(src)
        hi = min(lo + 1, len(samples) - 1)
        frac = src - lo
        out.append(samples[lo] * (1.0 - frac) + samples[hi] * frac)
    return out


def embed_pcm(pcm: bytes, sample_rate: int) -> Optional[list[float]]:
    """Turn raw 16-bit mono PCM into a speaker embedding (L2-normalized), or None
    if the backend is absent or the clip is too short. Runs the model — call on
    the executor. Never raises."""
    samples = _pcm_to_float(pcm, 2, 1)
    if samples is None:
        return None
    return _embed_samples(samples, sample_rate)


def embed_wav(wav: bytes) -> Optional[list[float]]:
    """Speaker embedding from a WAV clip (what the Voices panel / an automation
    hands us). Decodes, mono-downmixes, resamples, embeds. Never raises."""
    samples, sr = _decode_wav(wav)
    if samples is None:
        return None
    return _embed_samples(samples, sr)


def _embed_samples(samples: list[float], sr: int) -> Optional[list[float]]:
    try:
        from . import speaker_nn
    except Exception:
        return None
    samples = _resample_to_target(samples, sr)
    if len(samples) < _MIN_VOICED_SAMPLES:
        _LOGGER.debug("utterance too short for speaker ID (%d samples)", len(samples))
        return None
    if len(samples) > _MAX_SAMPLES:
        samples = samples[:_MAX_SAMPLES]
    return speaker_nn.embed(samples, model_dir())
