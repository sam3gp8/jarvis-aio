# Antigravity Integration — Project Plan

**Repository:** `crashoveride720/jarvis-aio`  
**Working branch:** `develop`  
**Status:** Implemented and functionally validated in the HAOS sandbox. Full SDK built-in tool access is the owner-approved design. Promotion readiness is tracked in [ANTIGRAVITY_ADAPTER_VALIDATION.md](ANTIGRAVITY_ADAPTER_VALIDATION.md).

## 1. Objective

Add an optional Antigravity delegated-agent backend to JARVIS. Antigravity complements existing LLM providers; it does not replace them or change the default JARVIS delegation path.

## 2. Integration architecture

The implementation uses the official `google-antigravity` Python SDK behind a dedicated adapter rather than pretending the agent runtime is a conventional synchronous chat-completion provider.

```text
JARVIS
  ├─ Existing LLM providers (unchanged)
  └─ Antigravity delegated-agent adapter
       └─ Official google-antigravity SDK
            └─ SDK Agent runtime and built-in tools
```

The adapter owns SDK initialization, model selection, supported credentials, task execution, result normalization, timeout, cancellation, cleanup, and sanitized errors.

## 3. Full-capability design

The owner has explicitly selected **full SDK built-in tool access**.

The adapter configures:

- `sdk.BuiltinTools.all_tools()`
- `policy.allow_all()`
- `sdk.AgentBehavior.INTERACTIVE`

This is not read-only mode. Depending on the pinned SDK's tool inventory and environment, delegated tasks may inspect or modify files, execute commands, and perform external interactions.

The configured workspace is passed to the SDK and must exist, but it is not a guarantee that every built-in tool is technically confined to that directory. The SDK tool inventory must be reviewed whenever the dependency is upgraded.

Full SDK tool access does **not** automatically inject JARVIS's Home Assistant entity/service tools, HA state, or authority bridge. Direct HA control requires a separate explicit integration. JARVIS remains responsible for its own permission and approval model; delegate output must never grant itself authority.

Operational expectations:
- Use a dedicated workspace; do not place unrelated secrets or production credentials within its reach.
- Treat prompts, workspace content, tool output, and delegate results as untrusted.
- Require JARVIS-side authorization before delegating production-impacting or physical-device tasks.
- Preserve task attribution, timeouts, cancellation, response bounds, cleanup, and credential redaction.

## 4. Implementation delivered

- `custom_components/jarvis/antigravity_adapter.py`: official SDK wrapper, one explicit existing workspace, fresh agent session per task, full built-in tools, allow-all policy, model selection, timeout, response-size bound, sanitized errors, and normalized result.
- `agent.py` / `__init__.py`: backend selection and delegation wiring.
- `websocket.py`: Antigravity model discovery and dedicated secret lookup.
- `ha_secrets.py`: API key storage/read path.
- `config_flow.py` and frontend panel: enablement, workspace, model, key, and connection-test controls.
- `websocket.py`: installs pinned `google-antigravity==0.1.24` only when an administrator enables Antigravity; the SDK is not an unconditional manifest dependency.
- `tests/unit/test_antigravity_adapter.py`: deterministic fake-SDK tests.
- `scripts/check_antigravity_sdk.py`: real-SDK API/config and native runtime startup contract check.
- `.github/workflows/validate.yml`: SDK contract job plus repository, Home Assistant, and frontend validation.

The API key is stored in Home Assistant `secrets.yaml` under `jarvis_antigravity_api_key`; it is not returned to the panel or written through generic config updates. Antigravity remains disabled until explicitly enabled and configured.

The model selector is a dropdown backed by `jarvis/list_models` with provider `antigravity`. It preserves the configured model when absent from the catalog and offers a Custom option.

## 5. Authentication and packaging notes

The current implementation uses the Gemini Developer API key path. Do not assume a personal Antigravity application subscription or its quota is supported by the SDK unless official documentation explicitly confirms it. Do not extract private IDE credentials or rely on undocumented endpoints.

The optional SDK is pinned at `google-antigravity==0.1.24` and installed on demand when Antigravity is explicitly enabled. CI installs that pinned version in its isolated contract job, validates its public API, and launches the SDK Agent context/native localharness startup without making a model request. Compatibility with every Home Assistant OS architecture/base image must not be claimed until tested there.

## 6. Validation status

The code passed the six-job GitHub Actions validation run 51472268158 at commit `703d9de9621fc2411632f7a37132527cc6f13b05`. The HAOS sandbox tests confirmed the panel, populated model dropdown, successful Antigravity delegation, and workspace reading.

The current manual sandbox tests did not individually exercise file-write, terminal, or external-action tools. Full access is the selected design, but those individual capabilities should be exercised only in a disposable workspace without production credentials.

See [ANTIGRAVITY_ADAPTER_VALIDATION.md](ANTIGRAVITY_ADAPTER_VALIDATION.md) for test methods, results, and remaining release gates.

## 7. Promotion principles

- Continue integration work and validation on `develop`; keep `main` unchanged until an explicitly approved promotion.
- Do not change `main` as part of validation.
- Run full CI on the final candidate head.
- Confirm the SDK tool inventory and sandbox lifecycle behavior.
- Review the final branch diff and preserve JARVIS authority/approval boundaries.
- Do not claim direct Home Assistant control unless a separate HA tool integration is implemented and tested.
