"""
JARVIS — speaker-model provisioning (vocal biometrics, Path B; #397).

The in-process speaker engine (``speaker_nn``) needs a frozen model on disk: a
small graph ``speaker_graph.json`` plus a weights ``speaker_weights.npz``,
exported from an Apache-2.0 WeSpeaker VoxCeleb model. This module fetches that
pair into ``<config>/jarvis/models/`` the first time local voice recognition is
turned on — the voice analog of the Piper-voice download in ``bootstrap.py`` —
so the user never has to install a runtime or hand-drop a model.

Best-effort and offline-safe: if the download can't complete, the engine simply
stays inert (``backend_available() → False``) and voice control is unaffected.
"""
from __future__ import annotations

import hashlib
import logging
import os

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

# The converted model (WeSpeaker Apache-2.0 / VoxCeleb CC-BY-4.0 — see
# docs/voice-recognition.md) is fetched at runtime from a PINNED COMMIT in this
# repo via raw.githubusercontent.com. The two files live at that historical
# commit only — they are deliberately NOT kept in the integration's own tree, so
# HACS never ships them in the download or offers them as an update. The commit
# ref is immutable, so the URL keeps resolving even after the blobs are removed
# from the branch HEAD. Each file is verified against a pinned SHA-256 after
# download, so a corrupt/tampered copy is rejected rather than loaded. To swap
# the model: commit the new pair, then bump MODEL_REF and these hashes together.
MODEL_REF = "83aa0a8ef3c3cc2476b1e707701a42dcfaf0267c"
_BASE = f"https://raw.githubusercontent.com/sam3gp8/jarvis-aio/{MODEL_REF}"
# name -> (sha256, min_bytes)
_ASSETS = {
    "speaker_graph.json": (
        "935dbfaaedc6fb21e221ee2642d8ed39ed6e04d5014af71c9da9b2840f8b867f", 100),
    "speaker_weights.npz": (
        "22d738f6cfed438d34ec660b3fa4caaee0c9f0cee7bd37894ce8bf8c4d965f9e", 1_000_000),
}
_TIMEOUT = aiohttp.ClientTimeout(total=300)


def _as_bool(v, default=False):
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _cfg(key, default):
    try:
        from . import jarvis_config
        return jarvis_config.get(key, default)
    except Exception:
        return default


async def _download_one(hass: HomeAssistant, url: str, dest: str,
                        sha256: str, min_bytes: int) -> bool:
    session = async_get_clientsession(hass)
    tmp = dest + ".part"
    try:
        async with session.get(url, timeout=_TIMEOUT) as resp:
            if resp.status != 200:
                _LOGGER.warning("speaker model: %s -> HTTP %s", url, resp.status)
                return False
            data = await resp.read()
        if len(data) < min_bytes:
            _LOGGER.warning("speaker model: %s too small (%d bytes)", url, len(data))
            return False
        got = hashlib.sha256(data).hexdigest()
        if got != sha256:
            _LOGGER.warning("speaker model: %s checksum mismatch (got %s) — rejected",
                            url, got)
            return False
        await hass.async_add_executor_job(_write_atomic, tmp, dest, data)
        return True
    except Exception as exc:
        _LOGGER.warning("speaker model: download %s failed: %s", url, exc)
        await hass.async_add_executor_job(_unlink, tmp)
        return False


def _write_atomic(tmp: str, dest: str, data: bytes) -> None:
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, dest)


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except Exception:
        pass


async def async_ensure_model(hass: HomeAssistant, *, force: bool = False) -> dict:
    """Ensure the frozen speaker model is on disk. Downloads it when local voice
    recognition is enabled (or ``force``) and it is missing. Returns a status
    dict; never raises. Sets ``downloaded`` True only when files were just
    fetched (so the caller can reload the entry to register the STT tee)."""
    from . import speaker_id, speaker_nn
    md = speaker_id.model_dir()
    status = {"dir": md, "present": False, "downloaded": False, "error": None}
    if not md:
        status["error"] = "no_model_dir"
        return status
    status["present"] = speaker_nn.model_present(md)
    if status["present"] and not force:
        return status
    if not force and not _as_bool(_cfg("voice_recognition_local", False)):
        status["error"] = "disabled"
        return status
    try:
        await hass.async_add_executor_job(lambda: os.makedirs(md, exist_ok=True))
    except Exception as exc:
        status["error"] = f"mkdir_failed: {exc}"
        return status
    ok = True
    for name, (sha256, min_bytes) in _ASSETS.items():
        if not await _download_one(hass, f"{_BASE}/{name}",
                                   os.path.join(md, name), sha256, min_bytes):
            ok = False
            break
    if ok:
        speaker_nn.reset_cache()
        status["downloaded"] = True
        status["present"] = speaker_nn.model_present(md)
        _LOGGER.info("speaker model provisioned into %s", md)
    else:
        status["error"] = (
            "download_failed — the in-process voice engine stays inert. Manual: "
            f"download {_BASE}/speaker_graph.json and {_BASE}/speaker_weights.npz "
            f"into {md}/")
        _LOGGER.warning(status["error"])
    return status
