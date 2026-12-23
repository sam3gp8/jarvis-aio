# M12 — MCU systems-certification readiness runbook

**Milestone:** M12 (MCU-GCR-001, final gate) · **Status: NOT CERTIFIED**
**Planning release:** v9.285.0 · **True verification + owner sign-off: deferred to M21**

> M12 asks one question: *does the complete JARVIS behave as one coherent,
> recoverable whole on supported HAOS deployments?* The honest answer today is
> **not yet proven**. This runbook splits, per required scenario class, what is
> already proven by automated evidence from what still needs the owner's physical
> soak + failure injection on real hardware. Certification is **withheld** until
> every class closes end-to-end live and the owner approves the report (M21).
> Deferring that verification is **not** a sign-off: M12 stays recorded as
> uncertified.

## Why this is a runbook and not a certificate

The roadmap's M12 Definition of Done requires *"coverage without inflated N/A
classifications"* and *"owner approves the certification report."* Two things make
a genuine certificate impossible from the build environment:

1. **No HAOS hardware.** The scenario classes must close *live* — real voice
   turns, real HA action failures, a real mid-agency restart, a real multi-day
   goal. The CI sandbox can prove the *primitives* are correct and wired; it
   cannot run the house.
2. **Four required classes have no automated closed-loop surface yet.** They are
   carried in the suite as required, held open, and demonstrated only under soak.

So M12's from-here half is: make the suite honest (it can never read "certified"
over a subset), prove every available primitive, and hand the owner a precise
checklist of what the M21 soak must still close.

## The suite: 14 required classes

The certification kernel (`custom_components/jarvis/kernel/certification.py`) now
carries all **fourteen** scenario classes the roadmap requires. Ten have honest
live observers folding into the shared ledger; four are **open** — required for
certification but with no automated surface, so `is_certified` can never read True
without them. The CI gate (`scripts/kernel_certification_check.py`) enforces this:
each wired class keeps its observer, each open class stays *unwired* (no hollow
emit), and **every** canonical class is accounted for.

| # | Scenario class | Live observer | Automated evidence (proven in build) | Physical-soak step still needed (M21) |
|---|---|---|---|---|
| 1 | conversational | `agent.py` | conversational shadow + routing tests; closed-loop trace fields | Real voice turn → reasoning → action → **verified** device result on HAOS |
| 2 | proactive | `cognitive_core.py` | proactive shadow tests (perceive→predict→decide→act→learn) | Real observation → grounded, non-duplicated suggestion → response |
| 3 | long_horizon | `continuity.py` | long-horizon resume shadow tests | A real multi-day goal surviving ≥1 restart to completion |
| 4 | delegation | `agent.py` | delegation shadow (scoped, budgeted, no escalation) | Live parent→child→result→synthesis under a real budget |
| 5 | failure | `actuation.py` | failure-recovery shadow (`CERT.FAILURE`, no blind repeat) | A real HA action failure → recovery, verified no blind retry |
| 6 | security | `identity.py` | security shadow; **live** authority-parity agreement tracked (see below) | Ambiguous identity → deny/confirm live; drive the residual shadow-vs-live disagreement to zero |
| 7 | conflicting_priorities | `cognitive_core.py` | suppression test: convenience withheld while a safety situation outranks it | Live convenience-loses-to-safety on a real situation |
| 8 | provider_failure | `agent.py` | M10 resilient-compute suite; breaker + offline envelope | Cloud/Ollama unavailable live → safe local degradation, measured |
| 9 | cognitive_error | `intrusion.py` | false-alarm correction test (belief → BENIGN) | Live bad belief → new evidence → corrected belief |
| 10 | restart | `continuity.py` | restart reconciliation shadow (`CERT.RESTART`) | Real mid-agency restart → reconciliation → safe resume |
| 11 | **privacy** | — *(open)* | `memory_requester_scope` safety guard exists (always-on) | Wire a cert observer to the scoped-denial path; prove resident B cannot retrieve resident A's protected data, live |
| 12 | **multimodal_handoff** | — *(open)* | `surfaces_consolidation` dedup exists (enforced) | Voice → mobile/HUD/speaker: same interaction, **no duplicate output**, observed live |
| 13 | **hazard** | — *(open)* | `hazard_situation` safety kill-switch exists (always-on) | Critical sensor lifecycle **persists through a restart**, observed live |
| 14 | **optimization** | — *(open)* | M11 `optimize.measure_improvement` + RSI primitives | Safe tuning improves a real metric while forbidden settings stay unchanged |

## Reading readiness from a live install (config-entry diagnostics)

An install's own config-entry **diagnostics export** is the first real-world
readiness signal — download it (Settings → Devices & Services → JARVIS →
three-dot menu → *Download diagnostics*) and read the fields below. For a
certification run, capture them from the deployment under soak; do **not**
transcribe any one install's private figures into this shared, public doc.

- **Platform & scale** (`manifest` version, HA version, entity total, local model
  count): confirms the suite is judged on a real multi-entity deployment.
- **`service_health`:** the local-first baseline must hold — LLM reachable with the
  **circuit breaker closed**, and embeddings / TTS / STT engines healthy.
- **`authority_parity` (security class):** `enforce_on` true, the enforced
  capability set, and the shadow-vs-live **agreement rate**. A high rate shows the
  kernel's authority model tracks the live path, but M12 demands a *no-violation*
  bar — any residual disagreement is what the soak must investigate and drive to
  zero.
- **`token_telemetry_persisted` (provider_failure / optimization):** lifetime call
  counts and locality. An all-local deployment with unpriced models is the exact
  *unknown-price → bounded-not-zero* case M11 made honest; the breaker's
  degradation path should show as exercised in the latency history.
- **`turn_latency`:** the voice / long-form deadlines the install runs under.
- **Certification dashboard (shadow):** the live `CERT certification(shadow): …`
  and `LOOP integration(parity): …` log lines report exercised / closed counts.
  The readiness gap to watch for is a kernel running in **shadow** with
  `emitted=0` — loops that do **not** yet close live. That gap is exactly what the
  soak closes.

**Reading of the evidence:** a healthy install shows sound primitives and a real
deployment, but — until the soak — closed-loop *live* evidence is typically near
zero. Closing that gap, on the hardware, is the whole point of M21.

## CI gate (regression floor) — in place now

- `scripts/kernel_certification_check.py` (Phase AE / M12 enforce): wired observers
  stay wired, open classes stay unwired, **every canonical class stays accounted
  for**, dashboard stays surfaced in `status()`, adoption stage stays `enforce`.
- The six other kernel gates (coverage, adoption, docs-sync, integration, bypass,
  closure) + `scripts/audit.py` remain the broader regression floor.
- `tests/unit/test_m12_certification_suite.py` pins the anti-inflation invariants:
  the suite is exactly the 14 required classes; automated evidence alone closes at
  most 10/14 and **cannot** certify; the open classes are never hollow-wired.

## The physical soak (owner, M21)

Recommended earlier and restated here: a **7-day** continuous soak (72 h hard
floor) on supported HAOS hardware, with **scripted failure injection** (kill
Ollama mid-turn; fail an HA service call; restart mid-agency; drop a provider;
feed an ambiguous identity; raise then dismiss a false hazard). Each scenario
class must be driven to a **closed, journal-reconstructable** loop. The run must
publish passed/failed/skipped/not-applicable evidence per class, and the owner
approves (or rejects) the resulting certification report. Only then does
`is_certified` earn the right to read True.

## Recertification triggers

Re-run the M12 suite before shipping any change to: **schema / config entries**,
**authority** (enforced capabilities or parity), **identity / recognition**,
**autonomy** (graduated-autonomy or guardrail enforce state), **provider routing**
(local/cloud roles), or **HA Core / HAOS compatibility**. Any of these can
invalidate a prior certification.

---

_Generated by [Claude Code](https://claude.ai/code)_
