"""Real-HA integration tests for M1 private snapshot HTTP authentication (#751, M1).

Proves against Home Assistant's actual HTTP auth middleware (PHACC) that:
- Unauthenticated GET /api/jarvis/intrusion_snapshot/{filename} returns 401.
- A signed path from homeassistant.components.http.auth.async_sign_path returns 200.
- An authenticated client receives 200 for valid snapshots and 404 for
  missing files, traversal attempts, or symlinks pointing outside the dir.
"""
from __future__ import annotations

from datetime import timedelta

from homeassistant.components.http.auth import async_sign_path
from homeassistant.setup import async_setup_component


async def test_intrusion_snapshot_http_view_enforces_real_ha_auth(
    hass, hass_client_no_auth, hass_client, tmp_path, monkeypatch
):
    from custom_components.jarvis import intrusion

    assert await async_setup_component(hass, "http", {})

    snap_dir = tmp_path / "intrusion_snaps"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap = snap_dir / "intrusion_front_123.jpg"
    snap.write_bytes(b"\xff\xd8\xffREALHAJPEG")

    secret = tmp_path / "secrets.yaml"
    secret.write_text("secret: nope\n", encoding="utf-8")
    (snap_dir / "intrusion_link_1.jpg").symlink_to(secret)

    monkeypatch.setattr(intrusion, "SNAPSHOT_DIR", str(snap_dir))
    assert intrusion.register_snapshot_view(hass) is True

    path = "/api/jarvis/intrusion_snapshot/intrusion_front_123.jpg"

    # 1. Unauthenticated request MUST be rejected by HA HTTP auth middleware.
    anon_client = await hass_client_no_auth()
    resp_unauth = await anon_client.get(path)
    assert resp_unauth.status == 401

    # 2. Signed URL via HA's async_sign_path MUST succeed for mobile push fetch.
    signed = async_sign_path(hass, path, timedelta(hours=1), use_content_user=True)
    resp_signed = await anon_client.get(signed)
    assert resp_signed.status == 200
    assert resp_signed.content_type == "image/jpeg"
    assert await resp_signed.read() == b"\xff\xd8\xffREALHAJPEG"

    # 3. Expired signed URL MUST be rejected (401).
    expired = async_sign_path(hass, path, timedelta(seconds=-5), use_content_user=True)
    resp_expired = await anon_client.get(expired)
    assert resp_expired.status == 401

    # 4. Authenticated client gets 200 for valid file, 404/400 for symlink,
    #    traversal, and missing files.
    auth_client = await hass_client()
    resp_ok = await auth_client.get(path)
    assert resp_ok.status == 200
    assert await resp_ok.read() == b"\xff\xd8\xffREALHAJPEG"

    resp_link = await auth_client.get("/api/jarvis/intrusion_snapshot/intrusion_link_1.jpg")
    assert resp_link.status == 404

    resp_trav = await auth_client.get("/api/jarvis/intrusion_snapshot/%2e%2e%2fsecrets.yaml")
    assert resp_trav.status in (400, 404)

    resp_missing = await auth_client.get("/api/jarvis/intrusion_snapshot/does_not_exist.jpg")
    assert resp_missing.status == 404
