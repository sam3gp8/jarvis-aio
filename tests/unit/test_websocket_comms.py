"""Chat-tab Call & Text WS commands (M16): ws_place_call and ws_send_text are
admin-only (they leave the house). The owner is operating the panel directly, so
ws_place_call sets confirm (sip_call may ring a typed number) and ws_send_text
sets allow_unapproved (an unlisted number is allowed) — distinct from the agent
tools, which never set either. Backend errors surface as send_error."""
from __future__ import annotations

import importlib
import importlib.util
import pathlib
import sys
import types


def _load_websocket_module():
    comp = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"
    sys.modules.pop("jc.websocket", None)

    ws_api = types.ModuleType("homeassistant.components.websocket_api")
    ws_api.websocket_command = lambda schema: (lambda func: func)
    ws_api.async_response = lambda func: func
    ws_api.require_admin = lambda func: func
    ws_api.async_register_command = lambda hass, func: None
    sys.modules["homeassistant.components.websocket_api"] = ws_api
    import homeassistant.components as ha_components
    ha_components.websocket_api = ws_api

    spec = importlib.util.spec_from_file_location("jc.websocket", comp / "websocket.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["jc.websocket"] = mod
    spec.loader.exec_module(mod)
    return mod


class _Conn:
    def __init__(self, is_admin=True):
        self.result = None
        self.error = None
        self.user = types.SimpleNamespace(is_admin=is_admin)

    def send_result(self, msg_id, payload):
        self.result = (msg_id, payload)

    def send_error(self, msg_id, code, message):
        self.error = (msg_id, code, message)


def _install(monkeypatch, name, module):
    monkeypatch.setitem(sys.modules, f"jc.{name}", module)
    monkeypatch.setattr(sys.modules["jc"], name, module, raising=False)
    return module


async def _ok(value):
    return value


# ── ws_place_call ─────────────────────────────────────────────────────────────

async def test_place_call_is_admin_only(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    calls = []
    _install(monkeypatch, "sip_call", types.SimpleNamespace(
        place_call=lambda hass, **kw: _ok(calls.append(kw) or {"success": True})))
    conn = _Conn(is_admin=False)
    await ws.ws_place_call(fake_hass, conn, {"id": 1, "to": "5551234"})
    assert conn.error[1] == "unauthorized"
    assert calls == []


async def test_place_call_confirms_so_a_typed_number_rings(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    seen = {}

    async def _place(hass, *, to, message=None, confirm=False):
        seen.update(to=to, message=message, confirm=confirm)
        return {"success": True, "to": "…1234"}
    _install(monkeypatch, "sip_call", types.SimpleNamespace(place_call=_place))
    conn = _Conn()
    await ws.ws_place_call(fake_hass, conn, {"id": 2, "to": "5551234", "message": "hi"})
    assert conn.error is None
    assert conn.result == (2, {"success": True, "to": "…1234"})
    assert seen == {"to": "5551234", "message": "hi", "confirm": True}


async def test_place_call_empty_to_errors(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    _install(monkeypatch, "sip_call", types.SimpleNamespace(
        place_call=lambda *a, **k: _ok({"success": True})))
    conn = _Conn()
    await ws.ws_place_call(fake_hass, conn, {"id": 3, "to": "   "})
    assert conn.error[1] == "empty_to" and conn.result is None


async def test_place_call_backend_error_surfaces(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    _install(monkeypatch, "sip_call", types.SimpleNamespace(
        place_call=lambda hass, **kw: _ok({"error": "no SIP transport"})))
    conn = _Conn()
    await ws.ws_place_call(fake_hass, conn, {"id": 4, "to": "5551234"})
    assert conn.result is None
    assert conn.error[0] == 4 and conn.error[1] == "call_failed"


# ── ws_send_text ──────────────────────────────────────────────────────────────

async def test_send_text_is_admin_only(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    calls = []
    _install(monkeypatch, "sms_link", types.SimpleNamespace(
        async_send_text=lambda hass, to, msg, **kw: _ok(calls.append(kw) or {"success": True})))
    conn = _Conn(is_admin=False)
    await ws.ws_send_text(fake_hass, conn, {"id": 5, "to": "5551234", "message": "hi"})
    assert conn.error[1] == "unauthorized"
    assert calls == []


async def test_send_text_allows_unapproved_for_the_owner_panel(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    seen = {}

    async def _send(hass, to, message, *, allow_unapproved=False, kind="send_text"):
        seen.update(to=to, message=message, allow_unapproved=allow_unapproved, kind=kind)
        return {"success": True, "to": "…1234"}
    _install(monkeypatch, "sms_link", types.SimpleNamespace(async_send_text=_send))
    conn = _Conn()
    await ws.ws_send_text(fake_hass, conn, {"id": 6, "to": "5551234", "message": "hi"})
    assert conn.error is None
    assert conn.result == (6, {"success": True, "to": "…1234"})
    assert seen == {"to": "5551234", "message": "hi",
                    "allow_unapproved": True, "kind": "panel"}


async def test_send_text_empty_args_error(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    calls = []
    _install(monkeypatch, "sms_link", types.SimpleNamespace(
        async_send_text=lambda *a, **k: _ok(calls.append(1) or {"success": True})))
    conn = _Conn()
    await ws.ws_send_text(fake_hass, conn, {"id": 7, "to": "", "message": "hi"})
    assert conn.error[1] == "empty_to"
    await ws.ws_send_text(fake_hass, conn, {"id": 8, "to": "5551234", "message": "  "})
    assert conn.error[1] == "empty_message"
    assert calls == []


async def test_send_text_backend_error_surfaces(fake_hass, monkeypatch):
    ws = _load_websocket_module()
    _install(monkeypatch, "sms_link", types.SimpleNamespace(
        async_send_text=lambda hass, to, msg, **kw: _ok({"error": "texting isn't available"})))
    conn = _Conn()
    await ws.ws_send_text(fake_hass, conn, {"id": 9, "to": "5551234", "message": "hi"})
    assert conn.result is None
    assert conn.error[0] == 9 and conn.error[1] == "text_failed"
