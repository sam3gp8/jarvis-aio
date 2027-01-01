# JARVIS AIO — Privacy, Data Inventory, Retention & Security Verification (M1)

**Roadmap:** `MCU-GCR-001` ([`docs/MCU_GAP_CLOSURE_ROADMAP.md`](MCU_GAP_CLOSURE_ROADMAP.md)) · **Milestone:** M1 (`v9.272.x`)  
**Verified against:** `v9.270.0` (#751 remediation) and `v9.272.0` (M1 hardening)

---

## 1. #751 Private-Snapshot Remediation Verification

| Control | Storage / Endpoint | Auth / Containment | Status |
| --- | --- | --- | --- |
| Recognized & unknown face snapshots | `<config>/jarvis/faces_snap/<key>.jpg` | Outside `www/`; served only via HA-authenticated WS `jarvis/face_snapshot` as inline base64 data URLs; `_is_within_dir()` + atomic `os.replace()` writes | **Verified** |
| Enrolled face reference photos | `<config>/jarvis/faces_ref/<norm>.jpg` | Outside `www/`; served only via HA-authenticated WS `jarvis/face_reference`; `_is_within_dir()` symlink containment + dynamic `_face_ref_dir()` | **Verified** |
| Intrusion snapshots (panel) | `<config>/jarvis/intrusion_snaps/<fname>.jpg` | Outside `www/`; served via HA-authenticated WS `jarvis/intrusion_snapshot` as inline base64 data URLs | **Verified** |
| Intrusion snapshots (mobile push) | `GET /api/jarvis/intrusion_snapshot/{filename}` | `JarvisIntrusionSnapshotView` (`requires_auth = True`), strict `^[a-zA-Z0-9_-]+\.jpg$` + realpath containment, executor-offloaded read, signed via `async_sign_path(..., use_content_user=True)` in `_notification_image_data()` | **Verified** |
| Legacy `www/jarvis/{faces,intrusion}` cleanup | Startup executor jobs (`recognition.warm_start`, `intrusion.migrate_legacy_www_snapshots`) | Rejects symlinks (`os.path.islink`), handles `EXDEV`, idempotent on interrupted migration/restart, prunes empty `www/jarvis/` dirs so Spook's `/local/jarvis/` repair clears | **Verified** |
| Signed URL (`authSig=`) hygiene | `cognitive_core.py`, `intrusion.py`, `diagnostics/__init__.py` | Only unsigned `/api/jarvis/intrusion_snapshot/{fname}` paths are stored in `intrusion_log.json` and `_last_snapshot`; `diagnostics._redact()` scrubs `authSig=`, `Bearer`, `scheme://user:pass@`, and raw API keys from all exported strings and logs | **Verified** |

No known unauthenticated sensitive-image path remains in `custom_components/jarvis/`.

---

## 2. Complete On-Disk Personal-Data Inventory & Retention Policy

All paths resolve relative to `<config>` via `paths.config_path()` (when `db_storage_path` is set, only `<config>/jarvis/*.db` files relocate; JSON, media, and log files remain under `<config>/jarvis/`).

| Category | On-Disk Path(s) | Personal / Sensitive Content | Retention / Pruning | Deletion / Purge Mechanism | Audience Rule (Target M3) |
| --- | --- | --- | --- | --- | --- |
| **Face snapshots** | `<config>/jarvis/faces_snap/*.jpg` | Captured resident/guest/unknown camera frames | Count cap (`60`) + daily TTL sweep (`snapshot_retention_days`, default `min(db_retention_days, 30)` = **30 days**) | `jarvis.database_purge` service (`days`) & daily `_db_retention_tick` | Authenticated HA users (panel); admin-only mutations |
| **Face references & roster** | `<config>/jarvis/faces_ref/`, `face_roster.json`, `guest_roster.json` | Enrolled resident/guest photos, calibration, names, guest notes | Retained until user removes resident/guest or photo | Panel Faces tab (`remove_reference`, `remove_resident`, `remove_guest`) | Household / admin |
| **Voiceprints** | `<config>/jarvis/voices_ref/*.json` | Speaker embeddings (no raw audio clips stored) | Retained until user forgets voiceprint | Panel Voices tab (`jarvis/voices` `action: forget`) | Household / admin |
| **Camera audio** | *(none persisted)* | `camera_audio.py` / `camera_listen.py` process audio transiently in memory | Ephemeral (0 days) | N/A | N/A |
| **Intrusion snapshots & log** | `<config>/jarvis/intrusion_snaps/*.jpg`, `intrusion_log.json` | Intrusion frames, timestamps, camera/area, user labels | Count cap (`40` files / `200` log entries) + daily TTL sweep (`snapshot_retention_days`, default **30 days**) | `jarvis.database_purge` service & daily `_db_retention_tick` | Authenticated HA users (panel) + signed push to household devices |
| **Delivery / package images** | *(none persisted; state in `<config>/jarvis/situations.db`)* | `package_monitor.py` inspects camera frames transiently in memory for VLM classification; no separate delivery JPEG store exists | Ephemeral frames (0 days); situation state in `situations.db` | N/A | N/A |
| **Recognition & doorbell logs** | `<config>/jarvis/recognition_cache.json`, `doorbell_log.jsonl`, `scene_memory.db`, `situations.db` | Recent sightings, visitor summaries, delivery/hazard/intrusion situations | `recognition_cache.json` age-filtered (`CACHE_MAX_AGE = 2h`); `doorbell_log.jsonl` ring-capped (`5000`) | Manual file removal / DB purge | Household |
| **Transcripts & conversation memory** | `<config>/jarvis/conversations.db`, `<config>/jarvis.db`, `<config>/jarvis_memory/` (ChromaDB), optional `pgvector` | Spoken/typed utterances, assistant replies, embeddings, and secret-redacted briefing `announcement_provenance` records (context hash/lines, raw/final text, delivery channel/targets) | `conversations.db` (including `announcement_provenance`) / `jarvis.db`: `db_retention_days` (default **90 days**, `0` disables) | `jarvis.database_purge` & daily `_db_retention_tick` | Requester-scoped (`MEMORY_REQUESTER_SCOPE_ENFORCE=True`; M3 hardens blank requester) |
| **Personal knowledge & documents** | `<config>/jarvis/knowledge.db`, `<config>/jarvis/documents/`, `reminders.db` | Per-person & household facts, uploaded PDFs/notes, reminders | Until forgotten or expired (`expires_at`) | `jarvis.forget`, panel Knowledge/Documents tabs, `knowledge.purge_expired` via `jarvis.database_purge` | Subject-scoped via `kernel/privacy.py` (single caller in M0/M1; universal in M3) |
| **Behavioral patterns & kernel DBs** | `<config>/jarvis/patterns.db`, `decisions.db`, `events.db`, `agency.db`, `journal.db`, `state_ledger.jsonl`, `*.json` | Device/command history, person routines, goals, autonomy grants, telemetry | `patterns.db`: `db_source_retention_days` or `db_retention_days` (**90 days**) | `jarvis.database_purge` & daily `_db_retention_tick` | Household / admin |
| **Runtime config & secrets** | `<config>/jarvis/config.json`, `<config>/secrets.yaml` | API keys (`secrets.yaml`), step-up PINs (`ws_step_up_set_pin` admin-gated), optional DSNs/RTSP URLs | Retained until cleared/changed | Panel Settings (admin-only); redacted in all diagnostics exports | Admin only |
| **Logs & diagnostics** | `<config>/jarvis/jarvis.log`, `fault_history.json`, HA Diagnostics download | Activity/debug/conversation logs, service health | `jarvis.log` rotates at 2 MB (keeps last 2000 lines); `fault_history.json` keeps last 1000 entries | Redacted on export via `diagnostics._redact()` (keys + inline `authSig=`, `Bearer`, `user:pass@`, API keys) | Admin only (`Download diagnostics`) |
| **Backups** | `<config>/jarvis_backups/jarvis-state-*.tar.gz` | Unencrypted archive of `<config>/jarvis/`, `jarvis.db`, `jarvis_memory/` | Manual retention (no auto-prune yet) | Delete old archives from `<config>/jarvis_backups/` | Admin / host OS access only |

---

## 3. Deployment & Upgrade Migration Notes (HAOS / Home Assistant Core)

1. **Upgrading from `< v9.270.0` to `v9.270.0+` / `v9.272.0`:**
   - Restart Home Assistant after updating JARVIS via HACS.
   - On startup, JARVIS automatically runs `recognition.migrate_legacy_www_snapshots()` and `intrusion.migrate_legacy_www_snapshots()` on the executor:
     - Valid `.jpg` files in `<config>/www/jarvis/faces/` move to `<config>/jarvis/faces_snap/`.
     - Valid `.jpg` files in `<config>/www/jarvis/intrusion/` move to `<config>/jarvis/intrusion_snaps/`.
     - Symlinks are never migrated into private storage.
     - Empty `<config>/www/jarvis/{faces,intrusion}` and `<config>/www/jarvis` directories are removed automatically.
   - If you previously placed non-JARVIS files inside `<config>/www/jarvis/`, remove them manually so `<config>/www/jarvis/` is empty and Spook's `/local/jarvis/` repair clears.
2. **Verifying on live HAOS:**
   - Confirm `curl -I https://<your-ha>/local/jarvis/faces/<name>.jpg` returns `404`.
   - Confirm `curl -I https://<your-ha>/api/jarvis/intrusion_snapshot/<fname>.jpg` (without an `Authorization` header or `authSig`) returns `401 Unauthorized`.
   - Open the JARVIS **Faces** and **Intrusion** tabs to verify thumbnails load over WebSocket.
   - Trigger a test intrusion notification and confirm the companion app renders the signed snapshot image.
3. **Retention configuration:**
   - Snapshot retention defaults to `min(db_retention_days, 30)` days (30 days by default) and can be customized via `snapshot_retention_days` in JARVIS config (`0` disables automatic snapshot pruning).
   - Running service `jarvis.database_purge` with `days: N` immediately purges expired private face and intrusion snapshots alongside old DB records and expired knowledge facts.

## M2/M3 Identity & Privacy Enforcement Stores, Defaults & Kill-Switches

- **Persisted stores (atomic writes via `paths.atomic_write_bytes()`):**
  - `<config>/jarvis/identity_revocations.json` — subject-level revocation timestamps (`identity.py`), surviving HA restarts.
  - `<config>/jarvis/privacy_consents.json` — purpose-specific cross-resident consent grants and revocations (`privacy_guard.py`), surviving HA restarts; revocations bump the in-process consent epoch to invalidate cached/delegated scopes immediately.
- **Owner-approved defaults & kill-switches:**
  - `knowledge.PRIVACY_ENFORCE = True` — fail-closed cross-subject & restricted-unknown filtering for knowledge recall and `ws_get_knowledge`.
  - `memory.MEMORY_REQUESTER_SCOPE_ENFORCE = True` (registered in `enforcement.py` as `memory_requester_scope`) — fail-closed requester scoping for memory recall and `ws_search_memory` (unknown requester restricted to shared/unattributed memories).
  - `authority_bridge.AUTHORITY_ENFORCE = True` / `AUTHORITY_ENFORCE_ALL = True` — kernel authority max-restriction belt (checks authority separately from identity).
  - `authority_bridge.ASSERTION_AUTHENTICATION_ENFORCE = False` (owner opt-in via `enforcement.py` `assertion_authentication`, `bulk_safe=False`) — step-up PIN requirement for `SECURITY` actions (`lock.unlock`, `lock.open`, `cover.open_cover`, `cover.open`, `alarm_control_panel.alarm_disarm`, `alarm.disarm`, `lockdown.clear`, `intrusion.dismiss`, `delete`).
  - `identity.IDENTITY_FABRIC_ENFORCE = False` (owner opt-in via `jarvis_config["identity_fabric_enforce"]`) — presence-only rejection in legacy `identity.resolve()`; M2/M3 `identity.resolve_assertions()` enforces presence != identity by design.
- **Decision provenance:** Both `authority_bridge` (`recent_decision_provenance`) and `privacy_guard` (`recent_privacy_provenance`) record bounded `kernel.provenance.Provenance` rings (200 entries each) in `hass.data["jarvis"]`.

