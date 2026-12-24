# Antigravity Integration — Project Plan

**Working branch:** `antigravity-adapter`  
**Repository:** `crashoveride720/jarvis-aio`  
**Status:** Delegated backend wiring, panel controls, and the pinned SDK manifest requirement are implemented on the working branch. Full SDK built-in tool access is implemented and exercised in the HAOS sandbox. CI and sandbox functional checks are green; remaining release validation is documented below.

## 1. Objective

Investigate and build a supported integration between JARVIS and Google's Antigravity agent environment.

The goal is not merely to add another model name to JARVIS. The goal is to give JARVIS an optional way to delegate suitable, multi-step work to an external AI agent, receive its results, and remain the system that governs what happens next.

The first deliverable is a small, isolated adapter/prototype. We will validate the official integration surface before deciding whether the final component belongs in JARVIS's ordinary LLM-provider abstraction or in a separate delegated-agent interface.

## 2. What Antigravity is — and is not

Antigravity is an agentic development environment. It combines model reasoning with an agent runtime that can plan work, interact with supported tools, inspect and modify authorized workspace files, and iterate over a task.

That makes it materially different from a conventional chat-completion endpoint:

- A conventional provider generally accepts a request and returns a model response.
- An agent runtime may own a longer-lived session, perform multiple reasoning steps, invoke tools, and return a completed result or progress events.

Antigravity should therefore not be treated as a Gemini model identifier or assumed to expose a drop-in OpenAI-compatible API.

**Authentication and subscription caveat:** The current official Python SDK documentation lists Gemini Developer API keys, Gemini Enterprise Agent Platform credentials (Express Mode or ADC), and local model inference. It does not document logging in with a personal Antigravity App subscription to consume that subscription's model quota through the SDK. Do not assume subscription quota access. Do not extract private IDE credentials or reverse-engineer internal endpoints to imitate an API.

## 3. Why JARVIS should integrate it

A governed external agent could extend JARVIS beyond answering an individual prompt. Potential uses include:

- Investigating a software defect across an authorized repository.
- Reviewing logs and test output to produce a diagnostic report.
- Researching a complex technical issue and returning sourced findings.
- Preparing a proposed patch and running approved tests in an isolated workspace.
- Performing other bounded, multi-step tasks that are better delegated than handled in a single model turn.

This is an optional specialist capability. It should complement JARVIS's existing providers, not replace them or make normal conversations dependent on Antigravity.

## 4. Existing JARVIS architecture and integration boundary

The current codebase has an LLM provider abstraction in `custom_components/jarvis/llm_provider.py`. Its documented pattern is to implement a provider and register it, allowing the rest of JARVIS to use a common interface. The setup provider menu is defined in `custom_components/jarvis/config_flow.py`.

That is a useful starting point, but it does not prove that an agent runtime fits the existing provider contract.

We will preserve this distinction:

1. **Provider adapter:** appropriate only if the official Antigravity interface can reliably behave like a request/response model backend under JARVIS's existing contract.
2. **Delegated-agent adapter:** appropriate if the integration owns agent sessions, multi-step execution, streaming/progress, and tool orchestration.

The current prototype follows the delegated-agent approach. It does not subclass `LLMProvider`, does not register a new LLM provider, and does not change the agent loop.

### Intended logical boundary

```text
JARVIS
  ├─ Existing LLM providers (unchanged)
  └─ Antigravity delegated-agent adapter
       └─ Official google-antigravity Python SDK
            └─ Agent runtime and explicitly permitted tools
```

The adapter owns Antigravity-specific concerns: initialization, supported authentication, task submission, result normalization, cancellation, timeouts, and error reporting.

JARVIS should receive a predictable result from the adapter without needing to know Antigravity's internal protocol.

## 5. Governance and safety requirements

JARVIS remains the controlling system. Antigravity is a subordinate execution capability, not an authority source.

The integration must preserve the existing JARVIS authority model:

- No ability for external agent output or tool results to grant itself permissions.
- No bypass of the authority bridge, action kernel, owner gates, capability tokens, or existing approval requirements.
- Antigravity is intentionally configured with all SDK built-in tools and an allow-all SDK policy. This is an explicit full-capability delegation mode, not a read-only mode. The owner must understand that delegated tasks may inspect and modify workspace files and invoke other built-in capabilities exposed by the pinned SDK.
- Explicitly scope each delegated task and its allowed resources.
- Keep actions attributable to the delegated agent and originating JARVIS request.
- Support cancellation, timeout, revocation, and safe failure.
- Treat agent output, inspected files, tool output, and retrieved content as untrusted input.
- Do not let a proposed code change deploy itself or let a diagnostic task actuate physical devices.
- Keep credentials out of logs, prompts, diagnostics exports, and repository files.

The initial product design is full-capability within the Antigravity SDK: it enables all tools returned by `sdk.BuiltinTools.all_tools()` and applies `policy.allow_all()`. The configured workspace is required to exist and is passed to the SDK, but it must not be described as a security sandbox or as a guarantee that every SDK capability is confined to that directory. The actual tool surface is defined by the pinned SDK version. JARVIS does not inject its own HA tools, HA state, or authority bridge into the Antigravity session. Any HA/device action available through SDK tools or external credentials must be treated as a high-impact delegated operation.

## 6. Proposed implementation method

Work in small, reviewable stages. Do not modify `main`; all work belongs on `antigravity-adapter`.

### Stage 1 — Discovery and compatibility assessment

1. Read the current provider interface, provider registration, model discovery, configuration flow, runtime configuration/secrets handling, and relevant tests.
2. Review Google's current official Antigravity SDK/CLI documentation and supported authentication methods.
3. Confirm SDK maturity, Python/runtime compatibility with the JARVIS/Home Assistant environment, packaging/dependency impact, session behavior, streaming, cancellation, tool permissions, and headless operation.
4. Establish whether the intended authentication path is supported and whether subscription quota use is actually documented.
5. Write down any blockers before introducing a runtime dependency.

**Findings:**

- The official package is `google-antigravity`; the documented Python import is `google.antigravity`.
- The SDK is currently alpha (0.1.x); the official docs surfaced version 0.1.24 during this discovery.
- It requires Python 3.10+ and publishes platform wheels for Linux x86_64 and aarch64, among other platforms. The wheel bundles a compiled `localharness` runtime binary; cloning the SDK source alone is not sufficient.
- The SDK exposes an asynchronous `Agent` context manager, stateful conversations, `agent.chat()`, and `await response.text()`.
- The SDK supports Gemini Developer API key authentication, Gemini Enterprise Agent Platform (Vertex) Express Mode or ADC, and local model backends.
- No supported personal Antigravity subscription authentication path is documented for the SDK.
- JARVIS's current LLM provider contract is synchronous. The SDK is asynchronous and manages its own agent/tool loop. A delegated-agent boundary is the better initial fit.
- JARVIS's integration manifest installs dependencies through its `requirements` list. The pinned `google-antigravity==0.1.24` package is now listed there because the adapter imports and executes that SDK; without this requirement, a clean Home Assistant install cannot run delegated tasks. This means the SDK package is installed for every JARVIS installation even when the Antigravity feature remains disabled. The SDK's bundled native runtime and Home Assistant OS deployment compatibility still require a real sandbox launch test.

**Exit condition:** A documented integration contract and a justified decision: ordinary provider adapter, delegated-agent adapter, or stop if no supported interface meets requirements.

### Stage 2 — Isolated adapter prototype

1. Implement the Antigravity-specific wrapper in a separate module.
2. Keep SDK-specific types and exceptions inside that module.
3. Define a narrow JARVIS-facing interface for configuration, task submission, result events, cancellation, and shutdown.
4. Normalize results into plain, bounded data structures.
5. Add defensive timeout and error handling.
6. Do not change the existing agent loop or authority architecture merely to accommodate the prototype.

**Prototype added:**

- `custom_components/jarvis/antigravity_adapter.py`
  - Lazy SDK import; the package is a pinned JARVIS manifest requirement, while the Antigravity feature itself remains disabled until explicitly configured.
  - Explicit, existing workspace roots are required and canonicalized.
  - A fresh agent session is created per task to prevent cross-task conversation leakage.
  - All SDK built-in tools are exposed through `sdk.BuiltinTools.all_tools()` under `policy.allow_all()`; this is intentional full-capability mode.
  - File writes, shell execution, web tools, scheduling, subagents, and MCP are not enabled.
  - Supports explicit Gemini API key configuration or Vertex/ADC configuration.
  - Applies an end-to-end timeout, response-size bound, and sanitized errors.
  - Returns a plain JARVIS-neutral result dictionary.
- `tests/unit/test_antigravity_adapter.py`
  - Uses a fake SDK; no live credentials or network required.
  - Covers successful execution, tool allowlist, workspace validation, blank prompts, timeout/cleanup, sanitized errors, and Vertex configuration.

The prototype is intentionally not wired into config flow, the provider registry, the agent loop, or the integration manifest yet.

**Exit condition:** A minimal, independently testable adapter can establish a supported session, submit a harmless task, return a result, and shut down cleanly.

### Stage 3 — Tests and failure behavior

Add unit tests using a fake/mock Antigravity client so the normal test suite does not require live Google credentials or network access. Cover:

- Successful initialization and task completion.
- Missing or invalid configuration and authentication failures.
- SDK unavailable or incompatible.
- Timeouts and cancellation.
- Session cleanup and repeated calls.
- Malformed, oversized, or unexpected agent output.
- Tool request/result normalization.
- Credential redaction and safe diagnostic logging.
- SDK policy construction and explicit full-capability configuration are covered; errors must still fail safely when the SDK cannot initialize.

Live integration tests, if needed, must be opt-in and must never be required for the ordinary CI suite.

**Exit condition:** Deterministic tests demonstrate correct behavior and safe failure without a live Antigravity account.

### Stage 4 — Controlled JARVIS integration

Only after the prototype and tests pass:

1. Connect the adapter at the narrowest suitable JARVIS integration point.
2. Add configuration only for settings that the supported interface actually requires.
3. Keep the feature disabled unless explicitly configured and enabled by the owner.
4. Expose clear diagnostics for availability, session state, latency, and errors without exposing secrets.
5. Preserve existing providers and default behavior.

If the runtime is fundamentally an agent rather than a model backend, expose it as a delegated capability rather than mislabeling it as a conventional LLM provider.

**Exit condition:** Existing JARVIS behavior and providers remain unchanged when Antigravity is absent, disabled, or unavailable.

### Stage 5 — Shadow validation and limited rollout

1. Test in development against harmless, bounded tasks.
2. Compare outputs and reliability with existing JARVIS workflows.
3. Validate permissions, auditability, resource use, timeouts, and cleanup.
4. Begin with read-only or isolated-workspace tasks.
5. Expand capabilities only through explicit owner authorization and separate tests.

No autonomous production actions are part of the initial scope.

## 7. Explicit non-goals for the initial work

- Replacing Gemini or any existing JARVIS provider.
- Rewriting the JARVIS agent loop.
- Changing the authority bridge, action kernel, or safety constitution.
- Claiming that the configured workspace path alone confines all SDK tools to that directory.\n- Giving Antigravity implicit access to JARVIS's internal authority bridge or HA entity/action APIs; those are not injected into the delegate by this adapter.
- Treating an Antigravity agent identifier as a Gemini model name.
- Using undocumented endpoints, private token extraction, browser automation of the IDE as a production API, or other unsupported authentication workarounds.
- Promising use of Antigravity subscription quota until an official supported route is verified.
- Enabling autonomous changes to live systems.

## 8. Initial acceptance criteria

The initial integration is acceptable when:

- It uses a documented, supported Google interface.
- Its authentication requirements and billing/quota implications are understood and documented.
- Antigravity-specific implementation details are isolated behind one adapter boundary.
- The adapter has deterministic tests and safe failure behavior.
- JARVIS remains functional with the integration missing, disabled, or failing.
- The integration cannot bypass JARVIS authority and approval controls.
- No existing provider behavior or default configuration is regressed.
- The implementation and its limitations are documented for maintainers.

## 9. Working agreement

- `antigravity-adapter` is the working branch for this effort.
- Keep commits focused and reviewable.
- Inspect the current code before editing; do not assume line numbers or interfaces from older versions.
- Prefer additive changes and tests before wiring into live execution paths.
- Run the relevant unit tests and repository validation before proposing a merge.
- Do not merge to `main` until the integration has been reviewed and its acceptance criteria are met.

---

**Guiding principle:** JARVIS may delegate work to Antigravity, but JARVIS retains responsibility for authorization, policy, and the final decision about what happens with the result.


## 10. JARVIS integration implementation (current branch)

The integration boundary is implemented inside the existing JARVIS integration; no second Home Assistant integration or companion service is introduced.

### User configuration

- Antigravity settings are configured in the JARVIS panel under **Settings → Sub-Agents & Automation**, alongside other delegated-agent controls.
- The owner can enable/disable the backend and set its model and workspace in the panel. A dedicated admin-only WebSocket command writes the Gemini Developer API key directly to `secrets.yaml`; it is never returned by panel readback or accepted by generic config writes.
- The API key is stored under `jarvis_antigravity_api_key` in Home Assistant `secrets.yaml`; it is never written to `config.json` or config-entry options.
- Antigravity remains disabled unless the owner explicitly enables it.
- Enabling is rejected unless the workspace is an existing directory and a key is already stored.

### Delegation

- The existing `delegate_task` tool accepts an optional `backend` field: `jarvis` (default) or `antigravity`.
- The built-in JARVIS delegation path is unchanged when `backend` is omitted or set to `jarvis`.
- Antigravity receives only the standalone objective and the explicitly configured workspace. It does not receive JARVIS tools, HA state, or the authority bridge.
- The adapter exposes all SDK built-in tools via `sdk.BuiltinTools.all_tools()` and applies `policy.allow_all()`; this is intentional full-capability mode.
- Timeouts, response bounds, workspace validation, sanitized errors, and SDK lazy loading remain enforced.

### Deliberate packaging gate

The SDK is **not yet added** to `manifest.json`. The pinned SDK v0.1.24 declares classifiers only through Python 3.13, while current Home Assistant Core releases use Python 3.14. Its native `localharness` binary has also not been launched inside the supported Home Assistant Core images, including aarch64 and Alpine/musl variants. Adding the SDK to the manifest before those checks would make an alpha dependency mandatory for every JARVIS user.

The SDK is now installed through the JARVIS manifest requirement. If Home Assistant cannot install the platform wheel, integration setup will fail visibly rather than silently leaving a nonfunctional Antigravity adapter. CI now enters the real SDK Agent context and verifies that the bundled `localharness` process starts and completes its local handshake; it does not send a Gemini request. HAOS/musl behavior and a live authenticated task still require sandbox validation.

### Remaining validation

1. Verify the exact public SDK API and tool-policy behavior against the pinned package version.
2. Exercise startup, authentication, cancellation, timeout, and shutdown in HA Core on amd64 and aarch64.
3. Confirm Python 3.14 and Alpine/musl native runtime compatibility in the HAOS sandbox.
4. Complete a live authenticated harmless task, then verify cancellation, timeout, and shutdown.
5. Add integration tests for config persistence, credential redaction, backend selection, and disabled/unavailable fallback.

All SDK built-in capabilities are enabled through the SDK's allow-all policy. This does not itself inject Home Assistant entity/action tools or the JARVIS authority bridge. Validate the actual SDK tool inventory whenever the pinned SDK version changes.
