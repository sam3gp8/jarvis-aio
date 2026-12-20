# JARVIS AIO — M0 Baseline Report & Engineering Truth

**Roadmap:** `MCU-GCR-001` ([`docs/MCU_GAP_CLOSURE_ROADMAP.md`](MCU_GAP_CLOSURE_ROADMAP.md)) · **Milestone:** M0 (`v9.271.x`)  
**Audited baseline:** `v9.270.0` · **Baseline commit:** [`95bc37cd47648a26462fbdde72f0ad9e4b463d66`](https://github.com/sam3gp8/jarvis-aio/commit/95bc37cd47648a26462fbdde72f0ad9e4b463d66)  
**Audit date:** 20 December 2026

This document is the version-controlled baseline report required by M0. Every number, switch default, caller, and gap below was verified directly against `custom_components/jarvis/`, `scripts/kernel_*.py`, and GitHub Actions CI.

---

## 1. Baseline CI Evidence (`95bc37cd47648a26462fbdde72f0ad9e4b463d66`)

| Workflow / Job | Status | Conclusion | Run / Job URL |
| --- | --- | --- | --- |
| **Validate** (overall) | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016 |
| — HACS validation | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016/job/156190673772 |
| — Hassfest (integration manifest) | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016/job/156190673923 |
| — Integration (real HA lifecycle) | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016/job/156190674022 |
| — Frontend (syntax + smoke) | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016/job/156190674103 |
| — Audit + tests (py 3.13) | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016/job/156190674037 |
| — Audit + tests (py 3.14) | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016/job/156190674205 |
| **Release** (`9.270.0`) | completed | **success** | https://github.com/sam3gp8/jarvis-aio/actions/runs/50618531987 |

---

## 2. Reconciled Kernel Coverage & Adoption Metrics

Verified directly from `python3 scripts/kernel_coverage.py --check`, `python3 scripts/kernel_adoption.py --check`, and `python3 scripts/kernel_docs_sync.py --check`:

- **Behavioral kernel coverage (`KERNEL_COVERAGE.md`):**
  - Grid size: **13 paths × 7 contracts = 91 total cells** (**52 applicable**, **39 N/A-by-design**).
  - Applicable cell breakdown: **30 full (57.7%)**, **10 parity (19.2%)**, **0 shadow (0.0%)**, **12 none (23.1%)**.
  - Headline applicable coverage: **70.5% honest** (full = 1, parity = 2/3, shadow = 0).
  - Full 91-cell coverage: **40.3% weighted / 40.3% honest**.
  - **N/A audit:** All **39** N/A cells have explicit, non-empty justifications in `scripts/kernel_coverage.py` (`_PATHS[*]["na"]`) enforced by `drift()` and rendered in `KERNEL_COVERAGE.md`. Zero undocumented N/A cells exist.
- **Kernel adoption (`KERNEL_ADOPTION.md`):**
  - **48** kernel primitives on disk in `custom_components/jarvis/kernel/` (excluding `__init__.py`).
  - **Important semantic caveat for `● enforce`:** `scripts/kernel_adoption.py` marks a primitive `● enforce` once an enforce seam is wired to a live caller — **even when its runtime switch defaults to `False` (opt-in)**. Six `● enforce` primitives currently default **OFF** at runtime (`cycle`, `working_memory`, `identity_fabric`, `environment`, `space_time`, and `autonomy`'s graduated/contextual/earned switches; plus 3 additional default-OFF switches — `CONTINUITY_RESUME_ENFORCE`, `PRESENCE_FOLLOW_ENFORCE`, `ASSERTION_AUTHENTICATION_ENFORCE` — under other primitives). See §3 and §4 below.

---

## 3. Complete Runtime Switch & Kill-Switch Ledger (39 Flags)

All 39 `*_ENFORCE` / owner-gated switches in `custom_components/jarvis/`. Zero flags use environment variables.

### 3.1 Registered in `enforcement.py` (21 switches — boot-applied via `__init__.py`, WS `jarvis/set_enforcement`, config `enforce_override__<key>`)

| Flag | Location | Default | Toggle / Kill-Switch | Failure Mode | Live Callers | Live-Caller Tests |
| --- | --- | --- | --- | --- | --- | --- |
| `CONTINUITY_RESUME_ENFORCE` | `continuity.py:44` | `False` | `enforcement` (`continuity_resume`) + constant | Fail-open (commitment-only fallback) | `continuity.resume_spoken_line()` ← `announce_resume()` ← `__init__.py:340` | `test_continuity.py`, `test_continuity_announce.py`, `test_enforcement.py` |
| `CONTINUITY_RESUME_ANNOUNCE` | `continuity.py:55` | `False` | `enforcement` (`cognitive_resume_announce`) + constant | Fail-silent (returns `False`) | `continuity.announce_resume()` ← `__init__.py:340` | `test_continuity_announce.py` |
| `PRESENCE_FOLLOW_ENFORCE` | `presence_follow.py:29` | `False` | `enforcement` (`presence_follow`) + constant | Fail-silent (shadow log only) | `presence_follow._shadow_or_execute()` | `test_presence_follow.py` |
| `ASSERTION_AUTHENTICATION_ENFORCE` | `authority_bridge.py:364` | `False` | `enforcement` (`assertion_authentication`) + constant | Fail-open (error or no PIN → `ok`) | `authority_bridge._require_authentication()` ← `enforced_decision()` | `test_assertion_tier_shadow.py` |
| `GRADUATED_AUTONOMY_ENFORCE` | `cognitive_core.py:2525` | `False` | `enforcement` (`graduated_autonomy`) + `jarvis_config` | Fail-open (legacy grant stands) | `PatternStore.is_autonomous()` | `test_autonomy_enforce.py`, `test_enforcement.py` |
| `CONTEXTUAL_AUTONOMY_ENFORCE` | `cognitive_core.py:2556` | `False` | `enforcement` (`contextual_autonomy`) + `jarvis_config` | Fail-open (legacy/N ceiling stands) | `PatternStore.is_autonomous()`, `cognitive_core._tick()` | `test_contextual_autonomy_enforce.py` |
| `AUTONOMY_EARNED_ENFORCE` | `cognitive_core.py:2643` | `False` | `enforcement` (`autonomy_earned`) + `jarvis_config` | Fail-open (grant alone decides) | `PatternStore.is_autonomous()` | `test_autonomy_earned_enforce.py`, `test_enforcement.py` |
| `SPACE_TIME_ENFORCE` | `cognitive_core.py:3537` | `False` | `enforcement` (`space_time`) + `jarvis_config` | Fail-open (legacy residence graph fallback) | `cognitive_core._kernel_breach_depths()` | `test_space_time_enforce.py` |
| `AGENCY_ORCHESTRATION_ENFORCE` | `agent.py:4979` | `True` | `enforcement` (`agency_orchestration`) + constant | Fail-open (`"kernel-unavailable"`) | `agent._run_delegated()` | `test_agency_delegation_shadow.py`, `test_enforcement.py` |
| `KNOWLEDGE_GRAPH_ENFORCE` | `knowledge.py:112` | `True` | `enforcement` (`knowledge_graph`) + constant | Fail-open (flat recall fallback) | `knowledge.prompt_block_async()` ← `conversation.py:1281` | `test_knowledge.py` |
| `SURFACES_ENFORCE` | `proactive_audio.py:604` | `True` | `enforcement` (`surfaces_consolidation`) + `jarvis_config` | Fail-open (returns targets unchanged) | `proactive_audio._consolidate_announce_targets()` | `test_surfaces_enforce.py` |
| `AUTHORITY_ENFORCE` | `authority_bridge.py:116` | `True` | `enforcement` (`authority`) + constant | Fail-open (`decision is None` / error → `legacy_ok`) | `agent.py` (6 exec paths), `cognitive_core.py:5027` | `test_authority_enforce.py`, `test_authority_breadth.py`, `test_enforcement.py` |
| `AGENCY_BUDGET_ENFORCE` | `actuation.py:80` | `True` | `enforcement` (`agency_budget`) + constant | Fail-open (allows action on error) | `actuation.agency_budget_check()` ← `cognitive_core.py:4967` | `test_budget_enforce.py` |
| `LOOP_DETECT_ENFORCE` | `actuation.py:95` | `True` | `enforcement` (`loop_detect`) + constant | Fail-open (allows action on error) | `actuation.loop_detect_check()` ← `cognitive_core.py:4959` | `test_loop_detect_enforce.py` |
| `SAFETY_SEAM_ENFORCE` | `actuation.py:956` | `True` | `enforcement` (`safety_seam`) + constant | Fail-toward-protection (direct `hass.services.async_call`) | `actuation.execute_safety_actuator()` ← `cognitive_core.py` | `test_safety_seam.py` |
| `SITUATION_AUTONOMY_SUPPRESS_ENFORCE` | `actuation.py:118` | `True` | `enforcement` (`situation_autonomy_suppress`) + constant | Fail-open (leaves autonomy running on error) | `actuation.safety_situation_active()` ← `cognitive_core.py:4980` | `test_situation_reactor.py` |
| `HAZARD_SITUATION_ENFORCE` | `cognitive_core.py:91` | `True` | `enforcement` (`hazard_situation`) + constant | Fail-toward-alerting (legacy path fallback) | `cognitive_core.py:499,522` (freeze monitor) | `test_freeze_enforce.py` |
| `INTRUSION_GATE_ENFORCE` | `cognitive_core.py:101` | `True` | `enforcement` (`intrusion_gate`) + constant | Fail-open to legacy intrusion gate on error | `cognitive_core.py:855` | `test_intrusion_enforce.py` |
| `INTRUSION_SITUATION_ENFORCE` | `cognitive_core.py:111` | `True` | `enforcement` (`intrusion_situation`) + constant | Fail-safe (in-memory call-off window fallback) | `cognitive_core.py:914` | `test_situation_enforce.py` |
| `DELIVERY_SITUATION_ENFORCE` | `package_monitor.py:551` | `True` | `enforcement` (`delivery_situation`) + constant | Fail-open (legacy in-memory `_STATE` fallback) | `package_monitor._evaluate_locked()` | `test_delivery_enforce.py` |
| `MEMORY_REQUESTER_SCOPE_ENFORCE` | `memory.py:123` | `True` | `enforcement` (`memory_requester_scope`) + constant | Permissive on blank `requester` / untagged rows | `memory.recall_memory()`, `get_conversation_context()` ← `conversation.py:1245` | `test_memory_requester_scope.py` |

### 3.2 Not Registered in `enforcement.py` (18 switches — not exposed in Governance UI)

| Flag | Location | Default | Toggle / Kill-Switch | Failure Mode | Live Callers | Live-Caller Tests |
| --- | --- | --- | --- | --- | --- | --- |
| `COGNITIVE_CYCLE_ENFORCE` | `cognitive_core.py:3996` | `False` | Constant or `_CORE.config["cognitive_cycle_enforce"]` | Fail-open (legacy `actions`) | `cognitive_core._tick()` | `test_cognitive_cycle_enforce.py` |
| `WORKING_MEMORY_ENFORCE` | `output_gate.py:261` | `False` | Constant or `jarvis_config["working_memory_enforce"]` | Fail-open (legacy `(allowed, reason)`) | `output_gate._can_announce_with_multiplier()` | `test_working_memory_enforce.py` |
| `IDENTITY_FABRIC_ENFORCE` | `identity.py:380` | `False` | Constant or `jarvis_config["identity_fabric_enforce"]` | Fail-open (returns `True` on error) | `identity.resolve()` | `test_identity_fabric_enforce.py` |
| `ENVIRONMENT_ENFORCE` | `energy.py:143` | `False` | Constant or `jarvis_config["environment_enforce"]` | Fail-open (legacy `st["over_peak"]`) | `energy._environment_over_peak()` | `test_energy_environment_enforce.py` |
| `UNCERTAINTY_ENFORCE` | `identity.py:81` | `True` | Constant or `jarvis_config["uncertainty_enforce"]` | Fail-open (legacy decision stands) | `identity.resolve()` | `test_identity_uncertainty_enforce.py` |
| `PRIVACY_ENFORCE` | `knowledge.py:101` | `True` | Constant only | Fail-open & permissive on blank `requester` | `knowledge.prompt_block_async()` ← `conversation.py:1281` | `test_privacy_parity.py` |
| `TEMPORAL_ENFORCE` | `knowledge.py:237` | `True` | Constant only | Fail-open (`""` suffix) | `knowledge._temporal_fact_marker()` | `test_knowledge_temporal_enforce.py` |
| `STREAM_THRASH_ENFORCE` | `actuation.py:109` | `True` | Constant only | Fail-open (`(True, None)`) | `actuation.stream_thrash_check()` ← `cognitive_core.py:5042` | `test_stream_thrash_reactor.py` |
| `LEARNING_ENFORCE` | `actuation.py:617` | `True` | Constant or `jarvis_config["learning_enforce"]` | Fail-open (neutral `0.5` prior) | `actuation.capability_reliability()` ← `cognitive_core.py:2615` | `test_actuation_learning_enforce.py` |
| `SELF_MODEL_ENFORCE` | `agent.py:2529` | `True` | Constant or `jarvis_config["self_model_enforce"]` | Fail-open (unfiltered self-model) | `agent._self_model_enforce_enabled()` | `test_self_model_enforce.py` |
| `WHERE_LAST_SEEN_TEMPORAL_ENFORCE` | `agent.py:3741` | `True` | Constant only | Fail-open (flat result untouched) | `agent._exec_where_last_seen()` | `test_where_last_seen_temporal_enforce.py` |
| `AUTHORITY_ENFORCE_ALL` | `authority_bridge.py:126` | `True` | Constant only | Fallback to `AUTHORITY_ENFORCE_CAPABILITIES` | `authority_bridge.enforced_decision()` | `test_authority_enforce.py` |
| `AUTHORITY_ENFORCE_CAPABILITIES` | `authority_bridge.py:132` | 8 security caps | Constant only | Used only when `AUTHORITY_ENFORCE_ALL=False` | `authority_bridge.enforced_decision()` | `test_authority_enforce.py` |
| `IDENTITY_AUTHZ_ENFORCE` | `authority_bridge.py:279` | `True` | Constant only | Fail-open (`None` → identity-blind verdict) | `authority_bridge._identity_aware_decision()` | `test_identity_authz_enforce.py` |
| `LONG_HORIZON_ENFORCE` | `continuity.py:442` | `True` | Constant or `jarvis_config["long_horizon_enforce"]` | Fail-silent (`""` line) | `continuity._long_horizon_resume_line()` ← `boot_summary()` | `test_long_horizon_enforce.py` |
| `TOKEN_TELEMETRY_ENFORCE` | `llm_provider.py:89` | `True` | Constant or `jarvis_config["token_telemetry_enforce"]` | Fail-open (fallback estimate) | `llm_provider.telemetry_enforce_enabled()` ← `websocket.py:1203` | `test_token_telemetry_enforce.py` |
| `CAUSAL_PREDICT_ENFORCE` | `pattern_analyzer.py:231` | `True` | `jarvis_config["causal_predict_enforce"]` or constant | Fail-open (pattern not gated) | `pattern_analyzer._causal_gates_out()` | `test_causal_enforce.py` |
| `HOUSEHOLD_PROACTIVE_ENFORCE` | `proactive_audio.py:116` | `True` | Constant or `jarvis_config["household_proactive_enforce"]` | Fail-open (legacy heuristic floor) | `proactive_audio._household_proactive_enforce_enabled()` | `test_household_shadow.py` |

### 3.3 Switchless `● enforce` Primitives (5 primitives — always active on wired paths, no `*_ENFORCE` toggle)

| Primitive | Live Callers | Output-Effect Proof / Tests |
| --- | --- | --- |
| `actuator` | `actuation.execute_actuator()`, `agent.py` (device/scene/button/bulk tools), `cognitive_core._execute_action_data()` | `test_actuation.py`, `test_coverage_doc_sync.py` (canonical `ActuatorRequest` → `aexecute_plan` → `ActuatorOutcome`) |
| `certification` | `scripts/kernel_certification_check.py`, `actuation.py`, `agent.py`, `cognitive_core.py`, `continuity.py`, `identity.py`, `intrusion.py` | `test_kernel_certification.py` (20 invariants across 10 scenario classes) |
| `integration` | `scripts/kernel_integration_check.py`, `cognitive_core.py` | `test_cognitive_loop_closure.py`, `test_kernel_integration.py` (9 closed-loop invariants) |
| `outcome` | `actuation.execute_actuator()` / `record_outcome()` | `test_actuation.py`, `test_actuation_learning_enforce.py` (records verified/mismatch/failed outcomes feeding learning) |
| `world_model` | `actuation.py`, `agent._exec_home_summary()`, `home_state._build_summary()`, `cognitive_core.py`, `continuity.py`, `presence.py`, `proactive_briefing.py` | `test_c4_worldmodel_authoritative.py` (proves facade value wins over raw HA state on migrated reads) |

---

## 4. Live Call-Path Truth for Core Subsystems (Pre-M1..M6 Gaps)

1. **`cycle` (`cognitive_core.py:3911,3996-4049`):** `COGNITIVE_CYCLE_ENFORCE = False` by default. Even when enabled, `_cognitive_cycle_plan()` is a structural passthrough (`ctx["plan"] = list(actions)`), returning legacy `actions` unmodified (**documented M0 exception**: declared `● enforce` in `KERNEL_ADOPTION.md` for wiring continuity, but does not yet affect dispatch decisions). True decision-context ownership belongs to **M4**.
2. **`working_memory` (`output_gate.py:261-338`):** `WORKING_MEMORY_ENFORCE = False` by default, unregistered in `enforcement.py`. Only consults working memory to withhold non-critical announcements when the household is asleep.
3. **`identity_fabric` (`identity.py:380-589`):** `IDENTITY_FABRIC_ENFORCE = False` by default. Furthermore, `identity.quick_identify()` (called by `authority_bridge.py` with `area_id=None`) bypasses `resolve()` and directly returns `sole_occupant`, and falls back to `sole_occupant` when `resolve()` returns `UNKNOWN`. Addressed in **M2 / M3**.
4. **`privacy` (`knowledge.py:101,356-396,1017`):** `PRIVACY_ENFORCE = True`, but only called from `knowledge.prompt_block_async()` (single live caller: `conversation.py:1281`). While `kernel/privacy.py:can_disclose()` is fail-closed on empty audience, `knowledge._privacy_enforce_filter()` is **permissive (fail-open)** when `requester` is `None`/blank — and `conversation.py` maps unresolved `UNKNOWN` speakers to `DEFAULT_PERSONAL_SUBJECT = "primary"`. Addressed in **M3**.
5. **`continuity` (`continuity.py:44-55,442`):** `LONG_HORIZON_ENFORCE = True` logs resumed multi-day goals, but `CONTINUITY_RESUME_ENFORCE = False` and `CONTINUITY_RESUME_ANNOUNCE = False`. Full state reconstruction belongs to **M5**.
6. **`agency` (`agent.py:4979-5074`):** `AGENCY_ORCHESTRATION_ENFORCE = True`, but `_agency_enforce()` builds a root `CapabilityToken("*")` parent, making child narrowing a runtime no-op. Addressed in **M6**.

---

## 5. Inventory A — Consequential Action Paths

`actuation.execute_actuator()` does **not** call `authority_bridge.enforced_decision()`; authority checks run only where callers invoke `authority_bridge` explicitly.

- **Both `authority_bridge` + `actuation`:** `agent.py` (`_exec_control_device`, `_exec_run_scene_script`, `_exec_press_button`, `_exec_bulk_control`), `cognitive_core.py` (`_execute_action_data`).
- **`actuation.py` only (bypass `authority_bridge`):** `local_engine.py` (`_seam_execute`), `intent/intent_router.py` (`_call_domain_in_area`, `execute`), `scenes.py` (`async_activate_by_intent`), `mode_scene.py` (`apply_mode_entry`), `presence_follow.py` (`_shadow_or_execute`, default OFF), `cognitive_core.py` (`_nighttime_lockdown`, `_secure_entity`, `_lock_all` via `execute_safety_actuator` — intentional fail-toward-protection).
- **`authority_bridge` only (bypass `actuation.py`):** `agent.py` (`_exec_execute_plan`, `_exec_set_mode`).
- **Direct HA actuation / external side effects (bypass both):**
  - HA service calls: `routines.py:async_run_routine`, `agent.py:_verify_control` retry, `music.py:_play_on`, `proactive_audio.py:_set_volume`, `comms.py:create_event`, `automation_creator.py:create_automation`, `voice_confirm.py`, `continued_conversation.py`.
  - External notifications / TTS / camera talkback: `agent.py:_exec_send_notification`, `notify_queue.py:_push_owner`, `cognitive_core.py:_push_notification`/`_notify_all_devices`, `observer.py`, `appliance_monitor.py`, `proactive_briefing.py`, `sentinel.py`, `tts_helper.py`, `proactive_audio.py`, `__init__.py` (`camera_speak`, `persistent_notification`, `_test_notify`).
  - Sub-agent delegation: `agent.py:_run_delegated` (wildcard root token).
  - Durable config/memory/security mutations: `agent.py` mutation tools (`_exec_remember`, `_exec_manage_autonomy`, `_exec_create_automation`, `_exec_create_goal`, `_exec_dismiss_intrusion`, etc.), HA services in `__init__.py` (`JARVIS_SERVICE_NAMES`), and panel WS commands in `websocket.py` (18 `@websocket_api.require_admin`-decorated handlers; 8 mutating commands — `ws_step_up_set_pin`, `ws_enable_ready_shadows`, `ws_mode`, `ws_intrusion`, `ws_faces`, `ws_voices`, `ws_mutes`, `ws_announce` — lack `@require_admin`, though several use inline `_deny_non_admin` checks).

---

## 6. Inventory B — Personal-Data Disclosure Paths

| Disclosure Surface | Entry Points | Current `kernel/privacy.py` Enforcement |
| --- | --- | --- |
| Conversation prompt — curated facts | `conversation.py:1281` → `knowledge.prompt_block_async` | **Partial** (`PRIVACY_ENFORCE=True`, fail-open on blank `requester`, `UNKNOWN` → `"primary"`) |
| Conversation prompt — transcripts | `conversation.py:1245` → `memory.get_conversation_context` | **Custom (non-kernel)** (`MEMORY_REQUESTER_SCOPE_ENFORCE=True`, permissive on blank `requester`) |
| Conversation prompt — live context & guests | `conversation.py`, `recognition.py` (`guest_notes_in_context`) | **None** (boolean opt-out only) |
| Agent read tools (chat/voice replies) | `agent.py` (`who_do_you_see`, `where_last_seen`, `usual_times`, `activity_history`, `read_email`, `calendar_*`, `wellbeing_context`, `search_documents`, `look_at_camera`, `listen_to_camera`, `home_summary`) | **None** |
| Voice / TTS announcements | `tts_helper.py`, `proactive_audio.py`, `observer.py`, `arrival_greeting.py`, `proactive_briefing.py`, `briefing.py`, `package_monitor.py`, `continuity.py`, `sentinel.py` | **None** |
| Mobile / persistent notifications | `notify_queue.py`, `cognitive_core.py`, `observer.py`, `proactive_briefing.py`, `agent.py`, `sentinel.py`, `appliance_monitor.py` | **None** |
| Camera descriptions & scene memory | `camera.py`, `vision/scene_memory.py`, `camera_view.py`, `recognition.py` | **None** |
| WebSocket / Panel endpoints | `websocket.py` (`ws_get_knowledge`, `ws_search_memory`, `ws_semantic_search`, `ws_documents`, `ws_faces`, `ws_face_reference`, `ws_face_snapshot`, `ws_intrusion_snapshot`, `ws_voices`, `ws_biometrics`, `ws_briefings`, `ws_get_person_routines`, `ws_get_activity_log`, `ws_get_panel_data`) | **None** (behind HA auth only; not requester-scoped) |
| Diagnostics / Exports / Backups | `websocket.py` (`ws_diagnostics`, `ws_download_diagnostics`), `diagnostics/*`, `backup.py`, `replay.py`, `security_audit.py` | **None** |
| Delegated sub-agents | `agent.py:_run_delegated` | **None** |

---

## 7. Evidence Tier Separation

| Evidence Tier | Current Baseline (`v9.270.0`) | What It Proves / Does Not Prove |
| --- | --- | --- |
| **Static audit & kernel gates** | **Green in CI** (`scripts/audit.py` + 7 `scripts/kernel_*.py --check` gates) | Proves imports, names, generated matrix sync, bypass classification, and wiring invariants; does **not** prove runtime default-ON enforcement or live HAOS behavior. |
| **Unit tests** | **Green in CI** (py 3.13 & py 3.14, 5,444 tests) | Proves module contracts and switch behavior under fakes/stubs (`FakeHass`). |
| **Simulated HA (in-process HA Core harness)** | **Green in CI** (`Integration (real HA lifecycle)` using `pytest-homeassistant-custom-component` in-process HA Core) | Proves config entry setup/unload, real HA service/event loop lifecycle in simulated HA Core; does not exercise external cameras, Ollama, Supervisor, or mobile push delivery. |
| **Integration (external services / E2E)** | **Partial** (`Frontend (syntax + smoke)` green; live Frigate/Ollama/mobile E2E not automated in CI) | Proves JS syntax and basic panel checks; full multi-service integration remains manual/HAOS-bound. |
| **Physical HAOS deployment** | **Not yet run for M0–M12** | Required in **M1** (Spook `/local/jarvis/` check, live mobile push fetch) and **M12** certification. |
| **Security / penetration verification** | **Unit-tested only** (#751 path traversal & auth view) | Full unauthenticated HTTP probe, symlink/restart migration, and log/export secret scan scheduled for **M1**. |
| **Long-duration household soak test** | **Not yet run** | Required for v9.269.0 false-alert validation and **M12** certification. |
