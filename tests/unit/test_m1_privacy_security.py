"""M1 Privacy & Security Verification acceptance tests (MCU-GCR-001).

Covers:
- Symlink escape rejection in face_snapshot_path, face_reference_path,
  intrusion.snapshot_path, and legacy www/jarvis/{faces,intrusion} migrations.
- Atomic snapshot writes preventing symlink overwrite outside private dirs.
- Interrupted migration & restart recovery (idempotent completion).
- Time-based retention & purge for private face and intrusion snapshots.
- Admin gating on ws_step_up_set_pin.
- Diagnostics & log redaction of credentials, DSNs, RTSP passwords, Bearer
  tokens, API keys, and reusable signed URLs (authSig=).
"""
from __future__ import annotations

import os
import time
import types

import pytest


# ── 1. Symlink escape protection ──────────────────────────────────────────────

def test_face_snapshot_and_reference_reject_symlinks_outside_dir(load, tmp_path, monkeypatch):
    recog = load("recognition")
    secret = tmp_path / "secrets.yaml"
    secret.write_text("api_key: supersecret\n", encoding="utf-8")

    snap_dir = tmp_path / "jarvis" / "faces_snap"
    ref_dir = tmp_path / "jarvis" / "faces_ref"
    snap_dir.mkdir(parents=True, exist_ok=True)
    ref_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(recog, "FACE_SNAP_DIR", str(snap_dir))
    monkeypatch.setattr(recog, "FACE_REF_DIR", str(ref_dir))
    recog._FACE_SNAPSHOTS.clear()
    recog._UNKNOWN_FACE_CACHE.clear()

    (snap_dir / "evil.jpg").symlink_to(secret)
    (ref_dir / "evil.jpg").symlink_to(secret)

    assert recog.face_snapshot_path("evil") is None
    assert recog.face_reference_path("evil") is None


def test_intrusion_snapshot_rejects_symlink_outside_dir(load, tmp_path, monkeypatch):
    intr = load("intrusion")
    secret = tmp_path / "secrets.yaml"
    secret.write_text("api_key: supersecret\n", encoding="utf-8")

    snap_dir = tmp_path / "jarvis" / "intrusion_snaps"
    snap_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(intr, "SNAPSHOT_DIR", str(snap_dir))

    (snap_dir / "intrusion_front_1.jpg").symlink_to(secret)
    assert intr.snapshot_path("intrusion_front_1.jpg") is None


def test_legacy_migration_rejects_symlinked_files_and_dirs(load, tmp_path, monkeypatch):
    recog = load("recognition")
    intr = load("intrusion")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))

    secret = tmp_path / "secrets.yaml"
    secret.write_text("secret: top\n", encoding="utf-8")

    legacy_faces = tmp_path / "www" / "jarvis" / "faces"
    legacy_faces.mkdir(parents=True, exist_ok=True)
    (legacy_faces / "evil.jpg").symlink_to(secret)
    (legacy_faces / "sam.jpg").write_bytes(b"\xff\xd8\xffSAM")

    legacy_intr = tmp_path / "www" / "jarvis" / "intrusion"
    legacy_intr.mkdir(parents=True, exist_ok=True)
    (legacy_intr / "intrusion_evil_1.jpg").symlink_to(secret)
    (legacy_intr / "intrusion_hall_2.jpg").write_bytes(b"\xff\xd8\xffINTR")

    assert recog.migrate_legacy_www_snapshots() == 1
    assert intr.migrate_legacy_www_snapshots() == 1

    # Legitimate files moved privately; symlinks were NOT moved into private storage.
    assert (tmp_path / "jarvis" / "faces_snap" / "sam.jpg").read_bytes() == b"\xff\xd8\xffSAM"
    assert not (tmp_path / "jarvis" / "faces_snap" / "evil.jpg").exists()
    assert (tmp_path / "jarvis" / "intrusion_snaps" / "intrusion_hall_2.jpg").read_bytes() == b"\xff\xd8\xffINTR"
    assert not (tmp_path / "jarvis" / "intrusion_snaps" / "intrusion_evil_1.jpg").exists()
    # Original secret untouched.
    assert secret.read_text(encoding="utf-8") == "secret: top\n"


def test_atomic_snapshot_writes_do_not_overwrite_symlink_target(load, tmp_path, monkeypatch):
    recog = load("recognition")
    intr = load("intrusion")
    secret = tmp_path / "secrets.yaml"
    secret.write_text("keep-me\n", encoding="utf-8")

    face_dir = tmp_path / "jarvis" / "faces_snap"
    face_dir.mkdir(parents=True, exist_ok=True)
    face_link = face_dir / "sam.jpg"
    face_link.symlink_to(secret)
    recog._store_face_snapshot(str(face_link), b"\xff\xd8\xffNEWFACE")
    assert secret.read_text(encoding="utf-8") == "keep-me\n"
    assert not face_link.is_symlink()
    assert face_link.read_bytes() == b"\xff\xd8\xffNEWFACE"

    intr_dir = tmp_path / "jarvis" / "intrusion_snaps"
    intr_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(intr, "SNAPSHOT_DIR", str(intr_dir))
    intr_link = intr_dir / "intrusion_hall_9.jpg"
    intr_link.symlink_to(secret)
    intr._store_snapshot(str(intr_link), b"\xff\xd8\xffNEWINTR")
    assert secret.read_text(encoding="utf-8") == "keep-me\n"
    assert not intr_link.is_symlink()
    assert intr_link.read_bytes() == b"\xff\xd8\xffNEWINTR"


# ── 2. Interrupted migration & restart recovery ───────────────────────────────

def test_interrupted_migration_recovers_idempotently_on_restart(load, tmp_path, monkeypatch):
    recog = load("recognition")
    intr = load("intrusion")
    paths = load("paths")
    monkeypatch.setattr(paths, "config_path_str", lambda *parts, **k: str(tmp_path.joinpath(*parts)))

    # Simulate partial migration: sam.jpg already in private dir AND still in www,
    # while alex.jpg is only in www.
    legacy_faces = tmp_path / "www" / "jarvis" / "faces"
    private_faces = tmp_path / "jarvis" / "faces_snap"
    legacy_faces.mkdir(parents=True, exist_ok=True)
    private_faces.mkdir(parents=True, exist_ok=True)
    (private_faces / "sam.jpg").write_bytes(b"\xff\xd8\xffSAM_NEW")
    (legacy_faces / "sam.jpg").write_bytes(b"\xff\xd8\xffSAM_OLD")
    (legacy_faces / "alex.jpg").write_bytes(b"\xff\xd8\xffALEX")

    legacy_intr = tmp_path / "www" / "jarvis" / "intrusion"
    private_intr = tmp_path / "jarvis" / "intrusion_snaps"
    legacy_intr.mkdir(parents=True, exist_ok=True)
    private_intr.mkdir(parents=True, exist_ok=True)
    (private_intr / "intrusion_a_1.jpg").write_bytes(b"\xff\xd8\xffA_NEW")
    (legacy_intr / "intrusion_a_1.jpg").write_bytes(b"\xff\xd8\xffA_OLD")
    (legacy_intr / "intrusion_b_2.jpg").write_bytes(b"\xff\xd8\xffB")

    assert recog.migrate_legacy_www_snapshots() == 2
    assert intr.migrate_legacy_www_snapshots() == 2

    # Existing private files preserved; remaining files moved; www/jarvis cleaned.
    assert (private_faces / "sam.jpg").read_bytes() == b"\xff\xd8\xffSAM_NEW"
    assert (private_faces / "alex.jpg").read_bytes() == b"\xff\xd8\xffALEX"
    assert (private_intr / "intrusion_a_1.jpg").read_bytes() == b"\xff\xd8\xffA_NEW"
    assert (private_intr / "intrusion_b_2.jpg").read_bytes() == b"\xff\xd8\xffB"
    assert not (tmp_path / "www" / "jarvis").exists()

    # Re-running on restart is a clean no-op.
    assert recog.migrate_legacy_www_snapshots() == 0
    assert intr.migrate_legacy_www_snapshots() == 0


# ── 3. Time-based retention & purge ───────────────────────────────────────────

def test_purge_old_snapshots_removes_expired_and_keeps_fresh(load, tmp_path, monkeypatch):
    recog = load("recognition")
    intr = load("intrusion")

    face_dir = tmp_path / "jarvis" / "faces_snap"
    face_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(recog, "FACE_SNAP_DIR", str(face_dir))
    recog._FACE_SNAPSHOTS.clear()
    recog._UNKNOWN_FACE_CACHE.clear()

    old_face = face_dir / "old_guest.jpg"
    fresh_face = face_dir / "sam.jpg"
    old_face.write_bytes(b"\xff\xd8\xffOLD")
    fresh_face.write_bytes(b"\xff\xd8\xffFRESH")
    old_ts = time.time() - (45 * 86400)
    os.utime(old_face, (old_ts, old_ts))
    recog._FACE_SNAPSHOTS["old_guest"] = {"key": "old_guest", "path": str(old_face), "ts": old_ts}
    recog._FACE_SNAPSHOTS["sam"] = {"key": "sam", "path": str(fresh_face), "ts": time.time()}

    assert recog.purge_old_snapshots(0) == 0   # disabled / no-op
    assert recog.purge_old_snapshots(30) == 1
    assert not old_face.exists()
    assert fresh_face.exists()
    assert "old_guest" not in recog._FACE_SNAPSHOTS
    assert "sam" in recog._FACE_SNAPSHOTS

    intr_dir = tmp_path / "jarvis" / "intrusion_snaps"
    intr_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(intr, "SNAPSHOT_DIR", str(intr_dir))
    old_intr = intr_dir / "intrusion_front_1.jpg"
    fresh_intr = intr_dir / "intrusion_front_2.jpg"
    old_intr.write_bytes(b"\xff\xd8\xffOLD")
    fresh_intr.write_bytes(b"\xff\xd8\xffFRESH")
    os.utime(old_intr, (old_ts, old_ts))
    intr._last_snapshot = {"path": str(old_intr), "filename": old_intr.name}

    assert intr.purge_old_snapshots(0) == 0
    assert intr.purge_old_snapshots(30) == 1
    assert not old_intr.exists()
    assert fresh_intr.exists()
    assert intr._last_snapshot == {}


# ── 4. Admin gating on ws_step_up_set_pin ─────────────────────────────────────

def _load_ws(monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path

    ha_comp = types.ModuleType("homeassistant.components")
    ws_api = types.ModuleType("homeassistant.components.websocket_api")
    ws_api.websocket_command = lambda schema: (lambda fn: fn)
    ws_api.async_response = lambda fn: fn
    ws_api.require_admin = lambda fn: fn
    ws_api.ActiveConnection = object
    ws_api.async_register_command = lambda hass, cmd: None
    ha_comp.websocket_api = ws_api
    monkeypatch.setitem(sys.modules, "homeassistant.components", ha_comp)
    monkeypatch.setitem(sys.modules, "homeassistant.components.websocket_api", ws_api)

    pkg = Path(__file__).resolve().parents[2] / "custom_components" / "jarvis" / "websocket.py"
    spec = importlib.util.spec_from_file_location("jc.websocket", pkg)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    monkeypatch.setitem(sys.modules, "jc.websocket", mod)
    spec.loader.exec_module(mod)
    return mod


async def test_ws_step_up_set_pin_requires_admin(fake_hass, monkeypatch):
    ws = _load_ws(monkeypatch)

    class _Conn:
        def __init__(self, is_admin: bool):
            self.user = types.SimpleNamespace(is_admin=is_admin)
            self.error = None
            self.result = None

        def send_error(self, mid, code, msg):
            self.error = (mid, code, msg)

        def send_result(self, mid, payload):
            self.result = (mid, payload)

    non_admin = _Conn(is_admin=False)
    await ws.ws_step_up_set_pin(fake_hass, non_admin, {"id": 1, "pin": "1234"})
    assert non_admin.error is not None
    assert non_admin.error[1] == "unauthorized"
    assert non_admin.result is None


# ── 5. Diagnostics & log redaction (secrets, DSNs, RTSP creds, authSig) ───────

def test_diagnostics_redact_strips_keys_credentials_and_signed_urls():
    import importlib.util
    from pathlib import Path

    diag_init = Path(__file__).resolve().parents[2] / "custom_components" / "jarvis" / "diagnostics" / "__init__.py"
    spec = importlib.util.spec_from_file_location("jc.diagnostics", diag_init)
    diag = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(diag)

    sample = {
        "memory_pgvector_dsn": "postgresql://jarvis:s3cr3t@db.local:5432/jarvis",
        "camera_listen_source": "rtsp://admin:hunter2@192.168.1.50:554/stream1",
        "camera_streams": {"camera.front": "rtsp://cam:pw@10.0.0.2/live"},
        "hazard_lat": 37.7749,
        "hazard_lon": -122.4194,
        "imap_host": "imap.private.example",
        "recent_log": [
            "GET https://home.example.com/api/jarvis/intrusion_snapshot/x.jpg?authSig=eyJhbGciOiJIUzI1NiJ9.payload.sig",
            "Authorization: Bearer sk-live-secret-token-1234567890",
            "Failed connecting to rtsp://user:pass123@192.168.1.9/h264",
            "Query https://api.example.com/v1?api_key=MY_SECRET_KEY&ok=1",
        ],
    }
    redacted = diag._redact(sample)
    assert redacted["memory_pgvector_dsn"] == "**REDACTED**"
    assert redacted["camera_listen_source"] == "**REDACTED**"
    assert redacted["camera_streams"] == "**REDACTED**"
    assert redacted["hazard_lat"] == "**REDACTED**"
    assert redacted["hazard_lon"] == "**REDACTED**"
    assert redacted["imap_host"] == "**REDACTED**"

    joined = "\n".join(redacted["recent_log"])
    assert "eyJhbGciOiJIUzI1NiJ9" not in joined
    assert "authSig=**REDACTED**" in joined
    assert "sk-live-secret-token-1234567890" not in joined
    assert "pass123" not in joined
    assert "MY_SECRET_KEY" not in joined
