"""Pure-numpy speaker engine (``speaker_nn``; issue #397).

These exercise the numpy-only frozen-graph executor and the Kaldi mel front-end
that let JARVIS run a speaker-embedding model inside Home Assistant with no ONNX
runtime. No HA stubs or optional deps needed beyond numpy.
"""
import json

import pytest

np = pytest.importorskip("numpy")


@pytest.fixture
def snn(load):
    mod = load("speaker_nn")
    mod.reset_cache()
    return mod


# ── mel front-end ─────────────────────────────────────────────────────────────

def test_fbank_shape_cmn_and_determinism(snn):
    sr = 16000
    t = np.arange(sr * 1) / sr
    sig = 0.3 * np.sin(2 * np.pi * 180 * t).astype(np.float32)
    f1 = snn.fbank(sig)
    f2 = snn.fbank(sig)
    assert f1 is not None and f1.shape[1] == 80
    assert f1.shape[0] == snn._num_frames(len(sig))
    # global CMN => each mel bin has ~zero mean over time
    assert np.abs(f1.mean(axis=0)).max() < 1e-4
    # deterministic
    assert np.allclose(f1, f2)


def test_fbank_rejects_empty(snn):
    assert snn.fbank(np.zeros(0, dtype=np.float32)) is None


# ── frozen-graph executor ─────────────────────────────────────────────────────

def test_executor_conv_relu_add_gemm(snn):
    rng = np.random.default_rng(0)
    x = rng.standard_normal((1, 2, 5, 5)).astype(np.float32)
    w = rng.standard_normal((3, 2, 3, 3)).astype(np.float32)
    b = rng.standard_normal(3).astype(np.float32)
    gw = rng.standard_normal((4, 3 * 5 * 5)).astype(np.float32)
    gb = rng.standard_normal(4).astype(np.float32)
    spec = {
        "inputs": ["x"], "outputs": ["out"],
        "nodes": [
            {"op": "Conv", "in": ["x", "w", "b"], "out": ["c"],
             "attrs": {"pads": [1, 1, 1, 1], "strides": [1, 1],
                       "dilations": [1, 1], "group": 1, "kernel_shape": [3, 3]}},
            {"op": "Relu", "in": ["c"], "out": ["r"], "attrs": {}},
            {"op": "Flatten", "in": ["r"], "out": ["f"], "attrs": {"axis": 1}},
            {"op": "Gemm", "in": ["f", "gw", "gb"], "out": ["out"],
             "attrs": {"transB": 1}},
        ],
    }
    g = snn.NpGraph(spec, {"w": w, "b": b, "gw": gw, "gb": gb})
    got = g.run({"x": x})["out"]

    # reference conv (3x3, pad1, stride1) by direct summation
    xp = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
    ref = np.zeros((1, 3, 5, 5), dtype=np.float32)
    for m in range(3):
        for i in range(5):
            for j in range(5):
                ref[0, m, i, j] = (xp[0, :, i:i+3, j:j+3] * w[m]).sum() + b[m]
    ref = np.maximum(ref, 0).reshape(1, -1) @ gw.T + gb
    assert np.allclose(got, ref, atol=1e-4)


def test_executor_strided_conv_matches_reference(snn):
    rng = np.random.default_rng(1)
    x = rng.standard_normal((1, 1, 6, 6)).astype(np.float32)
    w = rng.standard_normal((1, 1, 3, 3)).astype(np.float32)
    spec = {"inputs": ["x"], "outputs": ["c"], "nodes": [
        {"op": "Conv", "in": ["x", "w"], "out": ["c"],
         "attrs": {"pads": [0, 0, 0, 0], "strides": [2, 2],
                   "dilations": [1, 1], "group": 1}}]}
    got = snn.NpGraph(spec, {"w": w}).run({"x": x})["c"]
    assert got.shape == (1, 1, 2, 2)
    for i in range(2):
        for j in range(2):
            ref = (x[0, 0, i*2:i*2+3, j*2:j*2+3] * w[0, 0]).sum()
            assert abs(got[0, 0, i, j] - ref) < 1e-4


# ── model presence + embed path ───────────────────────────────────────────────

def _write_toy_model(d):
    """A toy frozen model whose embedding is the per-frame mean of the features
    (ReduceMean over time) — just enough to exercise the full embed() path."""
    spec = {"inputs": ["feats"], "outputs": ["embs"], "nodes": [
        {"op": "ReduceMean", "in": ["feats"], "out": ["embs"],
         "attrs": {"axes": [1], "keepdims": 0}}]}
    (d / "speaker_graph.json").write_text(json.dumps(spec))
    # weights.npz must exceed the 1 MB presence floor; pad with a filler array.
    np.savez(str(d / "speaker_weights.npz"),
             _filler=np.zeros(300_000, dtype=np.float32))


def test_model_absent_is_inert(snn, tmp_path):
    md = str(tmp_path / "models")
    assert snn.model_present(md) is False
    assert snn.available(md) is False
    assert snn.embed(np.zeros(16000, dtype=np.float32), md) is None


def test_embed_with_toy_model(snn, tmp_path):
    md = tmp_path / "models"
    md.mkdir()
    _write_toy_model(md)
    mds = str(md)
    assert snn.model_present(mds) is True
    assert snn.available(mds) is True
    sig = (0.3 * np.sin(2 * np.pi * 200 * np.arange(16000) / 16000)).astype(np.float32)
    emb = snn.embed(sig, mds)
    assert emb is not None and len(emb) == 80
    # embed L2-normalizes
    assert abs(float(np.linalg.norm(np.array(emb))) - 1.0) < 1e-5


def test_reset_cache_reloads(snn, tmp_path):
    md = tmp_path / "models"
    md.mkdir()
    assert snn.available(str(md)) is False      # nothing there yet
    _write_toy_model(md)
    # cache held a negative? available re-checks presence each call until loaded.
    assert snn.available(str(md)) is True
    snn.reset_cache()
    assert snn.available(str(md)) is True
