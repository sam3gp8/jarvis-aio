"""
JARVIS — pure-numpy speaker-embedding engine (vocal biometrics, Path B; #397).

The whole point of this module: run a real speaker-embedding neural network
**inside Home Assistant's own Python, with numpy alone** — no ``onnxruntime``,
no ``sherpa-onnx``, no native wheel. Home Assistant's container is Alpine/musl
on Python 3.14 and installs wheels binary-only against its own musl index, which
carries *no* ONNX runtime, so an in-process ONNX engine cannot be installed on a
normal HA install at all. numpy, however, is always present. So JARVIS ships the
model as a **frozen graph** (a small JSON op-list plus a weights ``.npz``,
exported from an Apache-2.0 WeSpeaker VoxCeleb model) and executes it here.

This engine is validated bit-for-bit against the reference ``sherpa-onnx``
extractor (cosine 1.000000 on the same audio): the front-end is Kaldi ``povey``
log-mel fbank (80 bins, 20-7600 Hz, pre-emphasis 0.97, DC removal, no dither,
``snip_edges=False``) with global cepstral-mean normalization, and the graph
runner reproduces onnxruntime's output exactly. Recognition quality is therefore
identical to that production engine; only the runtime differs.

Everything is best-effort and never raises to the caller. If numpy is somehow
absent, or the model files are not present, the engine is simply inert.
"""
from __future__ import annotations

import json
import logging
import math
import os
from typing import Optional

_LOGGER = logging.getLogger(__name__)

try:
    import numpy as np
    try:
        from numpy.lib.stride_tricks import sliding_window_view as _swv
    except Exception:  # pragma: no cover
        _swv = None
except Exception:  # pragma: no cover - numpy is present on any real HA install
    np = None
    _swv = None

# ── Kaldi 'povey' fbank front-end (matches kaldi-native-fbank / WeSpeaker) ─────
SR = 16000
FRAME_LEN = 400          # 25 ms
FRAME_SHIFT = 160        # 10 ms
NFFT = 512               # next pow2 >= FRAME_LEN
NBINS = 80
LOW_FREQ = 20.0
HIGH_FREQ = 7600.0       # nyquist - 400
PREEMPH = 0.97

_FB = None               # cached mel filterbank [NBINS, NFFT//2+1]
_POVEY = None            # cached povey window [FRAME_LEN]
_EPS = 1.1920929e-7      # FLT_EPSILON, kaldi's log floor


def _mel(f):
    return 1127.0 * np.log(1.0 + f / 700.0)


def _ensure_frontend() -> bool:
    """Build (once) the mel filterbank and window. False if numpy is absent."""
    global _FB, _POVEY
    if np is None:
        return False
    if _FB is not None:
        return True
    nb = NFFT // 2 + 1
    fftfreqs = np.arange(nb) * (SR / NFFT)
    melf = _mel(fftfreqs)
    mel_low, mel_high = _mel(LOW_FREQ), _mel(HIGH_FREQ)
    delta = (mel_high - mel_low) / (NBINS + 1)
    fb = np.zeros((NBINS, nb), dtype=np.float64)
    for m in range(NBINS):
        left = mel_low + m * delta
        center = left + delta
        right = left + 2 * delta
        up = (melf - left) / (center - left)
        down = (right - melf) / (right - center)
        w = np.maximum(0.0, np.minimum(up, down))
        w[(melf <= left) | (melf >= right)] = 0.0
        fb[m] = w
    _FB = fb.astype(np.float32)
    _POVEY = np.power(
        0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(FRAME_LEN) / (FRAME_LEN - 1)),
        0.85).astype(np.float32)
    return True


def _num_frames(n: int) -> int:
    return int((n + FRAME_SHIFT // 2) // FRAME_SHIFT)   # snip_edges = False


def fbank(samples) -> Optional["np.ndarray"]:
    """16 kHz mono float samples -> [T, 80] log-mel with global CMN, or None."""
    if not _ensure_frontend():
        return None
    try:
        sig = np.asarray(samples, dtype=np.float32)
        n = len(sig)
        nf = _num_frames(n)
        if nf <= 0:
            return None
        base = (np.arange(nf) * FRAME_SHIFT + FRAME_SHIFT // 2 - FRAME_LEN // 2)
        idx = base[:, None] + np.arange(FRAME_LEN)[None, :]
        idx = np.where(idx < 0, -idx - 1, idx)                 # kaldi mirror pad
        idx = np.where(idx >= n, 2 * n - idx - 1, idx)
        idx = np.clip(idx, 0, n - 1)
        frames = sig[idx]
        frames = frames - frames.mean(axis=1, keepdims=True)   # remove_dc
        pe = frames.copy()
        pe[:, 1:] = frames[:, 1:] - PREEMPH * frames[:, :-1]
        pe[:, 0] = frames[:, 0] - PREEMPH * frames[:, 0]
        pe *= _POVEY
        spec = np.fft.rfft(pe, n=NFFT, axis=1)
        power = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)
        mel = power @ _FB.T
        logmel = np.log(np.maximum(mel, _EPS))
        logmel = logmel - logmel.mean(axis=0, keepdims=True)   # global CMN
        return logmel.astype(np.float32)
    except Exception as exc:
        _LOGGER.debug("fbank failed: %s", exc)
        return None


# ── frozen-graph executor (the ~18 ONNX ops the WeSpeaker model uses) ──────────
def _conv2d(x, w, b, pads, strides, dils, group):
    N, C, H, W = x.shape
    M, Cg, kh, kw = w.shape
    pt, pl, pb, pr = pads
    xp = np.pad(x, ((0, 0), (0, 0), (pt, pb), (pl, pr)))
    sh, sw = strides
    dh, dw = dils
    if dh == 1 and dw == 1 and _swv is not None:
        win = _swv(xp, (kh, kw), axis=(2, 3))[:, :, ::sh, ::sw, :, :]
    else:
        oH = (xp.shape[2] - (dh * (kh - 1) + 1)) // sh + 1
        oW = (xp.shape[3] - (dw * (kw - 1) + 1)) // sw + 1
        win = np.empty((N, C, oH, oW, kh, kw), dtype=xp.dtype)
        for i in range(kh):
            for j in range(kw):
                win[:, :, :, :, i, j] = xp[:, :, i*dh:i*dh+sh*oH:sh, j*dw:j*dw+sw*oW:sw]
    oH, oW = win.shape[2], win.shape[3]
    if group == 1:
        cols = win.transpose(0, 2, 3, 1, 4, 5).reshape(N, oH * oW, C * kh * kw)
        out = cols @ w.reshape(M, C * kh * kw).T
        out = out.transpose(0, 2, 1).reshape(N, M, oH, oW)
    else:
        Mg = M // group
        parts = []
        for g in range(group):
            wc = win[:, g*Cg:(g+1)*Cg].transpose(0, 2, 3, 1, 4, 5).reshape(N, oH*oW, Cg*kh*kw)
            og = wc @ w[g*Mg:(g+1)*Mg].reshape(Mg, Cg*kh*kw).T
            parts.append(og.transpose(0, 2, 1).reshape(N, Mg, oH, oW))
        out = np.concatenate(parts, axis=1)
    if b is not None:
        out = out + b.reshape(1, M, 1, 1)
    return out.astype(np.float32)


def _axes(env, node, key, inp_idx):
    a = node["attrs"].get(key)
    if a is not None:
        return a if isinstance(a, list) else [a]
    if len(node["in"]) > inp_idx and env.get(node["in"][inp_idx]) is not None:
        return [int(v) for v in np.asarray(env[node["in"][inp_idx]]).reshape(-1)]
    return None


class NpGraph:
    """Executes a frozen ONNX graph (JSON node list + npz weights) with numpy."""

    def __init__(self, spec: dict, weights: dict):
        self.spec = spec
        self.w = {k: np.asarray(v) for k, v in weights.items()}

    @classmethod
    def load(cls, json_path: str, npz_path: str) -> "NpGraph":
        spec = json.load(open(json_path))
        npz = np.load(npz_path)
        return cls(spec, {k: npz[k] for k in npz.files})

    def run(self, feed: dict) -> dict:
        env = dict(self.w)
        env.update({k: np.asarray(v) for k, v in feed.items()})
        for nd in self.spec["nodes"]:
            op, ins, outs, at = nd["op"], nd["in"], nd["out"], nd["attrs"]
            x = [env.get(n) for n in ins]
            if op == "Conv":
                y = _conv2d(x[0], x[1], x[2] if len(x) > 2 else None,
                            at.get("pads", [0, 0, 0, 0]), at.get("strides", [1, 1]),
                            at.get("dilations", [1, 1]), at.get("group", 1))
            elif op == "Relu":
                y = np.maximum(x[0], 0)
            elif op == "Add":
                y = x[0] + x[1]
            elif op == "Sub":
                y = x[0] - x[1]
            elif op == "Mul":
                y = x[0] * x[1]
            elif op == "Div":
                y = x[0] / x[1]
            elif op == "Sqrt":
                y = np.sqrt(x[0])
            elif op == "Transpose":
                y = np.transpose(x[0], at["perm"])
            elif op == "Unsqueeze":
                y = x[0]
                for a in sorted(_axes(env, nd, "axes", 1) or []):
                    y = np.expand_dims(y, a)
            elif op == "ReduceMean":
                ax = at.get("axes")
                y = np.mean(x[0], axis=tuple(ax) if ax else None,
                            keepdims=bool(at.get("keepdims", 1)))
            elif op == "ReduceProd":
                ax = at.get("axes")
                y = np.prod(x[0], axis=tuple(ax) if ax else None,
                            keepdims=bool(at.get("keepdims", 1)))
            elif op == "Cast":
                m = {1: np.float32, 6: np.int32, 7: np.int64, 11: np.float64}
                y = x[0].astype(m.get(at.get("to"), np.float32))
            elif op == "Shape":
                y = np.array(x[0].shape, dtype=np.int64)
            elif op == "Gather":
                y = np.take(x[0], x[1].astype(np.int64), axis=at.get("axis", 0))
            elif op == "Concat":
                y = np.concatenate(x, axis=at["axis"])
            elif op == "Flatten":
                ax = at.get("axis", 1)
                r = int(math.prod(x[0].shape[:ax])) if ax > 0 else 1
                y = x[0].reshape(r, -1)
            elif op == "Gemm":
                A, B = x[0], x[1]
                if at.get("transA"):
                    A = A.T
                if at.get("transB"):
                    B = B.T
                y = at.get("alpha", 1.0) * (A @ B)
                if len(x) > 2:
                    y = y + at.get("beta", 1.0) * x[2]
            else:
                raise NotImplementedError(op)
            env[outs[0]] = y
        return {o: env[o] for o in self.spec["outputs"]}


# ── module-level cached model ─────────────────────────────────────────────────
GRAPH_NAME = "speaker_graph.json"
WEIGHTS_NAME = "speaker_weights.npz"

_graph = None
_graph_tried_path = None


def model_files(model_dir: str):
    """(graph_json, weights_npz) paths for a model directory."""
    return os.path.join(model_dir, GRAPH_NAME), os.path.join(model_dir, WEIGHTS_NAME)


def model_present(model_dir: str) -> bool:
    g, w = model_files(model_dir)
    try:
        return os.path.exists(g) and os.path.exists(w) and os.path.getsize(w) > 1_000_000
    except Exception:
        return False


def _get_graph(model_dir: str):
    """Lazily load + cache the graph for ``model_dir``. None if unavailable."""
    global _graph, _graph_tried_path
    if np is None:
        return None
    if _graph is not None and _graph_tried_path == model_dir:
        return _graph
    _graph_tried_path = model_dir
    g, w = model_files(model_dir)
    if not (os.path.exists(g) and os.path.exists(w)):
        _graph = None
        return None
    try:
        _graph = NpGraph.load(g, w)
        if not _ensure_frontend():
            _graph = None
            return None
        _LOGGER.info("speaker-embedding numpy engine loaded from %s", model_dir)
    except Exception as exc:
        _LOGGER.warning("speaker-embedding engine load failed: %s", exc)
        _graph = None
    return _graph


def reset_cache() -> None:
    """Drop the cached graph (after a (re)download or path change, and in tests)."""
    global _graph, _graph_tried_path
    _graph = None
    _graph_tried_path = None


def available(model_dir: str) -> bool:
    return _get_graph(model_dir) is not None


def embed(samples, model_dir: str) -> Optional[list]:
    """16 kHz mono float samples -> L2-normalized embedding (list), or None."""
    g = _get_graph(model_dir)
    if g is None:
        return None
    feats = fbank(samples)
    if feats is None:
        return None
    try:
        out = g.run({"feats": feats[None].astype(np.float32)})
        key = g.spec["outputs"][0]
        vec = np.asarray(out[key]).reshape(-1).astype(np.float64)
        norm = float(np.linalg.norm(vec))
        if norm <= 0.0:
            return None
        return [float(v) for v in (vec / norm)]
    except Exception as exc:
        _LOGGER.debug("speaker embed failed: %s", exc)
        return None
