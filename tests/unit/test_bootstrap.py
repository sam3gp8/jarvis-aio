"""Tests for the in-process bootstrap (v6.28.0).

The live Supervisor/voice/pipeline effects can't run in this sandbox (no
Supervisor, no aiohttp), so these cover the orchestration *guards* (the safety
gates that protect a real HA), the run-once marker, the voice short-circuit, and
the in-process Wyoming/engine logic. Module-level aiohttp imports are stubbed.
"""
import sys
import types
from types import SimpleNamespace

import pytest

# Stub aiohttp + the HA aiohttp client helper before bootstrap is imported.
if "aiohttp" not in sys.modules:
    _aiohttp = types.ModuleType("aiohttp")
    _aiohttp.ClientTimeout = lambda **kw: None
    _aiohttp.ClientSession = object
    _aiohttp.UnixConnector = object      # #652/#658: socket transport in _sup()
    sys.modules["aiohttp"] = _aiohttp
if "homeassistant.helpers.aiohttp_client" not in sys.modules:
    _ac = types.ModuleType("homeassistant.helpers.aiohttp_client")
    _ac.async_get_clientsession = lambda hass: None
    sys.modules["homeassistant.helpers.aiohttp_client"] = _ac


@pytest.fixture
def bootstrap(load):
    return load("bootstrap")


@pytest.fixture
def jarvis_config(load):
    return load("jarvis_config")


@pytest.fixture(autouse=True)
def _isolate_fs(tmp_path, monkeypatch, bootstrap):
    from pathlib import Path
    monkeypatch.setattr(bootstrap, "MARKER_PATH", Path(tmp_path / ".bootstrap_done"))
    monkeypatch.setattr(bootstrap, "PIPER_DIR", Path(tmp_path / "piper"))
    yield


# ── Supervisor transport fakes (#652/#658: socket-preferred, token fallback) ──

class _FakeResp:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False
    async def json(self):
        return self._payload


class _RecordingSession:
    """Stands in for both aiohttp.ClientSession(...) (socket path) and the shared
    session from async_get_clientsession (TCP path). Records every request()."""
    def __init__(self, sink, *, status=200, payload=None):
        self._sink = sink
        self._status = status
        self._payload = payload if payload is not None else {"data": {"ok": True}}
    async def __aenter__(self):          # socket path: `async with ClientSession(...)`
        return self
    async def __aexit__(self, *a):
        return False
    def request(self, method, url, *, headers=None, timeout=None):
        self._sink.append({"method": method, "url": url,
                           "headers": dict(headers or {})})
        return _FakeResp(self._status, self._payload)


class _FakeUnixConnector:
    def __init__(self, path=None):
        self.path = path


# ── supervisor detection ─────────────────────────────────────────────────────

def test_is_supervised_reflects_socket_or_token(bootstrap, monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("SUPERVISOR_SOCKET", raising=False)
    assert bootstrap.is_supervised() is False
    # legacy: token alone still counts (older supported installs)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    assert bootstrap.is_supervised() is True
    assert bootstrap.supervisor_token() == "tok"
    # modern (HA 2026.12+): the Unix socket alone counts, no token needed
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.setenv("SUPERVISOR_SOCKET", "/run/os/sv.sock")
    assert bootstrap.is_supervised() is True
    assert bootstrap.supervisor_socket() == "/run/os/sv.sock"


# ── Supervisor transport selection (#652/#658) ───────────────────────────────

@pytest.mark.asyncio
async def test_sup_prefers_unix_socket_no_token(bootstrap, fake_hass, monkeypatch):
    # Socket AND token both present → the socket wins and NO bearer token is sent
    # (sending the token over TCP is exactly what HA 2026.12 deprecates).
    monkeypatch.setenv("SUPERVISOR_SOCKET", "/run/os/sv.sock")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    sink, made = [], {}

    def _factory(*a, **kw):
        made["connector"] = kw.get("connector")
        return _RecordingSession(sink)

    monkeypatch.setattr(bootstrap.aiohttp, "UnixConnector", _FakeUnixConnector)
    monkeypatch.setattr(bootstrap.aiohttp, "ClientSession", _factory)

    def _boom(hass):
        raise AssertionError("TCP session used though the socket is available")
    monkeypatch.setattr(bootstrap, "async_get_clientsession", _boom)

    status, body = await bootstrap._sup(fake_hass, "GET", "/addons/core_piper/info")
    assert status == 200 and body == {"data": {"ok": True}}
    assert isinstance(made["connector"], _FakeUnixConnector)
    assert made["connector"].path == "/run/os/sv.sock"       # routed to the socket
    assert sink[0]["url"] == "http://supervisor/addons/core_piper/info"
    assert "Authorization" not in sink[0]["headers"]         # no token over socket


@pytest.mark.asyncio
async def test_sup_falls_back_to_tcp_token(bootstrap, fake_hass, monkeypatch):
    # No socket, token present → legacy TCP path with the bearer token.
    monkeypatch.delenv("SUPERVISOR_SOCKET", raising=False)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sekret")
    sink = []
    monkeypatch.setattr(bootstrap, "async_get_clientsession",
                        lambda hass: _RecordingSession(sink))

    def _no_socket(*a, **kw):
        raise AssertionError("socket session used though only a token is set")
    monkeypatch.setattr(bootstrap.aiohttp, "ClientSession", _no_socket)

    status, body = await bootstrap._sup(fake_hass, "GET", "/addons/core_piper/info")
    assert status == 200
    assert sink[0]["headers"].get("Authorization") == "Bearer sekret"
    assert sink[0]["url"] == "http://supervisor/addons/core_piper/info"


@pytest.mark.asyncio
async def test_sup_no_access_returns_zero(bootstrap, fake_hass, monkeypatch):
    # Neither variable → a clear (0, None), and neither transport is touched.
    monkeypatch.delenv("SUPERVISOR_SOCKET", raising=False)
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)

    def _boom_socket(*a, **k):
        raise AssertionError("socket attempted with no SUPERVISOR_SOCKET")

    def _boom_tcp(hass):
        raise AssertionError("TCP attempted with no SUPERVISOR_TOKEN")
    monkeypatch.setattr(bootstrap.aiohttp, "ClientSession", _boom_socket)
    monkeypatch.setattr(bootstrap, "async_get_clientsession", _boom_tcp)

    status, body = await bootstrap._sup(fake_hass, "GET", "/addons/core_piper/info")
    assert (status, body) == (0, None)


@pytest.mark.asyncio
async def test_addon_info_over_socket_preserves_structure(bootstrap, fake_hass, monkeypatch):
    # The {"data": {...}} unwrap in _addon_info is unchanged by the transport swap.
    monkeypatch.setenv("SUPERVISOR_SOCKET", "/run/os/sv.sock")
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    sink = []
    payload = {"result": "ok", "data": {"version": "1.2.3", "state": "started"}}
    monkeypatch.setattr(bootstrap.aiohttp, "UnixConnector", _FakeUnixConnector)
    monkeypatch.setattr(bootstrap.aiohttp, "ClientSession",
                        lambda *a, **k: _RecordingSession(sink, payload=payload))
    info = await bootstrap._addon_info(fake_hass, "core_piper")
    assert info == {"version": "1.2.3", "state": "started"}
    assert sink[0]["url"].endswith("/addons/core_piper/info")


# ── run-once marker ──────────────────────────────────────────────────────────

def test_marker_roundtrip(bootstrap):
    assert bootstrap._read_marker() == {}
    bootstrap._write_marker("6.28.0", {"addons_ok": True, "voice_ok": True})
    m = bootstrap._read_marker()
    assert m["version"] == "6.28.0" and m["addons_ok"] is True


# ── voice short-circuit (no network) ─────────────────────────────────────────

def test_voice_present_detects_existing(bootstrap):
    q = "medium"
    bootstrap.PIPER_DIR.mkdir(parents=True, exist_ok=True)
    onnx = bootstrap.PIPER_DIR / f"en_GB-jarvis-{q}.onnx"
    js = bootstrap.PIPER_DIR / f"en_GB-jarvis-{q}.onnx.json"
    onnx.write_bytes(b"x" * (bootstrap.MIN_ONNX_SIZE + 10))
    js.write_text("{}")
    assert bootstrap._voice_present(q) is True
    assert bootstrap._voice_present("high") is False  # only medium present


# ── async_run_bootstrap guards (the safety gates) ────────────────────────────

@pytest.mark.asyncio
async def test_skips_when_flag_disabled(bootstrap, jarvis_config, fake_hass, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    monkeypatch.setattr(jarvis_config, "get",
                        lambda k, d=None: False if k == "auto_bootstrap" else d)
    status = await bootstrap.async_run_bootstrap(fake_hass)
    assert status["skipped"] == "auto_bootstrap disabled"
    assert status["addons_ok"] is False


@pytest.mark.asyncio
async def test_skips_without_supervisor(bootstrap, jarvis_config, fake_hass, monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("SUPERVISOR_SOCKET", raising=False)
    monkeypatch.setattr(jarvis_config, "get", lambda k, d=None: d)
    status = await bootstrap.async_run_bootstrap(fake_hass)
    assert status["supervised"] is False
    assert "Supervisor" in status["skipped"]


@pytest.mark.asyncio
async def test_skips_when_already_bootstrapped(bootstrap, jarvis_config, fake_hass, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    monkeypatch.setattr(jarvis_config, "get", lambda k, d=None: d)
    version = bootstrap._current_version()
    bootstrap._write_marker(version, {"addons_ok": True, "voice_ok": True})
    status = await bootstrap.async_run_bootstrap(fake_hass)
    assert status["skipped"] == "already bootstrapped this version"


@pytest.mark.asyncio
async def test_force_overrides_marker(bootstrap, jarvis_config, fake_hass, monkeypatch):
    # force=True must NOT early-return on the marker; it should proceed past the
    # marker gate (and then do real work, which we cut short by failing addons).
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    monkeypatch.setattr(jarvis_config, "get", lambda k, d=None: d)
    bootstrap._write_marker(bootstrap._current_version(), {"addons_ok": True, "voice_ok": True})

    async def _no_addon(hass, slug, friendly):
        return False
    monkeypatch.setattr(bootstrap, "_ensure_addon", _no_addon)

    async def _no_voice(hass, quality):
        return False
    monkeypatch.setattr(bootstrap, "_download_voice", _no_voice)
    monkeypatch.setattr(bootstrap, "_reload_wyoming",
                        lambda hass: _async_return(0))
    monkeypatch.setattr(bootstrap, "_wait_for_agent",
                        lambda hass, **kw: _async_return(None))

    status = await bootstrap.async_run_bootstrap(fake_hass, force=True)
    assert status["skipped"] is None          # did not skip on marker
    assert status["addons_ok"] is False        # ran phase 1


# ── in-process Wyoming reload ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_reload_wyoming_reloads_each_entry(bootstrap):
    reloaded = []

    class _Entries:
        def async_entries(self, domain):
            assert domain == "wyoming"
            return [SimpleNamespace(entry_id="w1"), SimpleNamespace(entry_id="w2")]

        async def async_reload(self, eid):
            reloaded.append(eid)

    hass = SimpleNamespace(config_entries=_Entries())
    n = await bootstrap._reload_wyoming(hass)
    assert n == 2 and reloaded == ["w1", "w2"]


# ── engine / agent discovery ─────────────────────────────────────────────────

def test_find_engine_prefers_hint(bootstrap, fake_hass):
    fake_hass.states.set("stt.faster_whisper", "idle")
    fake_hass.states.set("stt.something_else", "idle")
    assert bootstrap._find_engine(fake_hass, "stt", "whisper") == "stt.faster_whisper"


def test_find_engine_falls_back_to_first(bootstrap, fake_hass):
    fake_hass.states.set("tts.piper", "idle")
    assert bootstrap._find_engine(fake_hass, "tts", "piper") == "tts.piper"
    # no match for hint → first available
    assert bootstrap._find_engine(fake_hass, "tts", "nope") == "tts.piper"


def _async_return(value):
    async def _coro():
        return value
    return _coro()


def test_create_pipeline_points_agent_at_jarvis(bootstrap):
    """The JARVIS pipeline must run JARVIS's own conversation entity.
    async_create_default_pipeline leaves the agent on HA's default (an LLM
    integration), and then JARVIS's reply routing never runs — so the bootstrap
    must set conversation_engine=agent on both a new pipeline and an existing one
    (repair in place, not "leave as-is")."""
    import inspect
    src = inspect.getsource(bootstrap._create_pipeline)
    assert "async_update_pipeline" in src
    assert "conversation_engine=agent" in src
    assert "leaving as-is" not in src
    # existing pipeline matched case-insensitively so "Jarvis (English)" is caught
    assert '.lower()' in src


def test_ensure_pipeline_agent_repairs_by_name_or_voice(bootstrap):
    """The every-startup repair must catch a JARVIS pipeline by name OR its JARVIS
    voice, skip when already correct, set the agent via async_update_pipeline, and
    run outside the Supervisor/marker gate (so it can't be raced or skipped)."""
    import inspect
    src = inspect.getsource(bootstrap.async_ensure_pipeline_agent)
    assert "async_update_pipeline" in src
    assert "conversation_engine=agent" in src
    assert "tts_voice" in src               # matches by JARVIS voice too
    assert "== agent" in src                # idempotent: skip when already right
    sched = inspect.getsource(bootstrap.schedule_bootstrap)
    assert "async_ensure_pipeline_agent" in sched   # wired to run every start
