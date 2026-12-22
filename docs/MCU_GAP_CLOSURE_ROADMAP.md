# JARVIS AIO --- MCU Gap-Closure Roadmap

**Roadmap ID:** MCU-GCR-001\
**Audit baseline:** v9.270.0\
**Baseline commit:** `95bc37cd47648a26462fbdde72f0ad9e4b463d66`\
**Audit date:** 20 December 2026\
**Status:** Proposed engineering roadmap; release numbers are planning
labels, not commitments.

## 1. Executive objective

Turn JARVIS from a broad Home Assistant AI feature set into one
coherent, secure, persistent, context-aware and boundedly autonomous
intelligence/agency system.

The work is primarily integration, governance, resilience and
proof---not simply adding more features.

JARVIS must: - understand the household and preserve evidence, freshness
and uncertainty; - distinguish presence, identity, authorization and
earned trust; - maintain one authoritative cognitive context and
decision cycle; - remember what it believed, intended, planned,
authorized and was waiting to verify; - plan, execute, verify, recover
and learn from structured outcomes; - delegate work without privilege
escalation; - remain safe and useful when cloud providers or optional
services fail; - explain consequential decisions and reconstruct them
from durable traces.

Home Assistant remains the authority for household state and device
execution. Canonical identity, permissions, agency, journal and world
state remain inside the integration. External HA Apps/services may
provide inference, speech and media processing but are disposable
compute---not canonical state owners.

## 2. Pre-roadmap audit baseline

### 2.1 Repository state

  --------------------------------------------------------------------------------
  Item                                Audited state
  ----------------------------------- --------------------------------------------
  Manifest version                    `9.270.0`

  Latest merged commit                `95bc37cd47648a26462fbdde72f0ad9e4b463d66`

  Kernel coverage                     70.5% of 52 applicable cells

  N/A-by-design cells                 39

  Full 91-cell grid                   40.3% weighted / honest

  Open PR search                      No open PRs returned

  Latest combined CI status           No status records returned; green CI not
                                      independently confirmed
  --------------------------------------------------------------------------------

### 2.2 Corrections to the previous gap assessment

1.  **Snapshot privacy fix is shipped.** PR #756 / commit `b9880c1`
    moves face and intrusion snapshots outside publicly served `www/`,
    uses authenticated WebSocket delivery for panel images, and an
    authenticated Home Assistant view with signed notification URLs for
    intrusion images. Legacy snapshot migration and path checks are
    included. Treat this as shipped implementation requiring
    deployment/regression verification, not an unimplemented feature.
2.  **Package/mail false-alert handling improved.** v9.269.0 added
    stricter malformed-response handling, fresh-frame selection,
    two-frame confirmation, debounce/coalescing and regression tests.
    Keep long-duration false-positive testing as a validation task.
3.  **Cycle and working-memory docs are stale.** The adoption matrix
    marks both `cycle` and `working_memory` as enforced, while roadmap
    prose still describes their enforcement as pending. Verify live call
    paths and decision-context ownership before marking the phases
    complete.
4.  **Identity enforcement is partial.** The adoption matrix marks
    `identity_fabric` enforced, but `identity.py` has
    `IDENTITY_FABRIC_ENFORCE = False` by default. The current gate
    distinguishes presence-only signals from face/voice evidence; it is
    not yet a complete assertion pipeline across camera, voice and
    mobile or a universal sensitive-action gate.
5.  **Privacy enforcement is narrow.** `PRIVACY_ENFORCE = True` filters
    knowledge recall when a requester is supplied. This does not prove
    universal enforcement across voice output, notifications, camera
    descriptions, dashboard data, exports and delegated agents.
6.  **Cognitive continuity remains gated.** Cognitive snapshot capture
    and parity exist, but `CONTINUITY_RESUME_ENFORCE = False`.
    Long-horizon goal resume is enabled, but it is not full
    cognitive-state restoration.
7.  **Delegation is not yet meaningfully least-privilege.** The agency
    enforcement path is enabled, but its root token still grants `*`, so
    child-token narrowing has limited practical effect. Peer
    coordination and full lifecycle attribution remain.
8.  **Several roadmap phases remain primitive-only or future work.**
    Advanced planning, physical-world intelligence, self-optimization,
    resilient compute federation, multimodal continuity, contextual
    autonomy and research agency need live integration and measurable
    validation.
9.  **Local Mind documentation overstates offline parity.**
    Deterministic local intents and event decisions are useful, but they
    are not equivalent to the full cloud-capable
    reasoning/planning/research system.
10. **Safety lifecycle coverage is incomplete.** Freeze has a kernel
    situation lifecycle; smoke, CO, gas and water workflows need
    complete end-to-end lifecycle proof rather than generic event
    awareness.

### 2.3 Audit limitations

This is a repository-level audit of the default branch, manifest,
README, kernel matrices, roadmap, selected implementation files, recent
commits, issues and workflow configuration. It did not install the
release on physical HAOS, run the full test suite, perform a penetration
test, or conduct a long-duration household soak test. The latest
combined-status lookup returned no status records, so no claim of green
CI is made.

## 3. Non-negotiable architecture rules

1.  Presence is not identity; identity is not authorization;
    authorization is not earned trust.
2.  Unknown, stale or ambiguous identity increases confirmation.
3.  Delegation can only narrow capability.
4.  Learning cannot weaken authority or safety thresholds.
5.  Safety decisions cannot depend on cloud LLM availability.
6.  Privacy applies to every disclosure channel, not only knowledge
    retrieval.
7.  Every consequential action is attributable, authorized, bounded,
    journaled and verified where meaningful.
8.  No stale authority or unverified action is blindly resumed after
    restart.
9.  HA Core's event loop must not be blocked by disk, network, inference
    or media work.
10. External compute is disposable; canonical household state remains
    under HA integration control.
11. Unknown capabilities and unknown optimization parameters default to
    denied/immutable.
12. A primitive, UI switch or unit test alone does not prove a
    capability is complete.

## 4. Proposed release trains

Release numbers are planning labels. If unrelated releases intervene,
preserve milestone IDs and map each milestone to the release that
actually contains it.

  Proposed train   Milestone   Main result
  ---------------- ----------- ------------------------------------------------
  v9.271.x         M0          Baseline reconciliation and evidence inventory
  v9.272.x         M1          Privacy/security verification
  v9.273.x         M2          Identity assertion pipeline
  v9.274.x         M3          Identity and privacy enforcement
  v9.275.x         M4          Unified cognitive context and cycle
  v9.276.x         M5          Full cognitive continuity
  v9.277.x         M6          Bounded agency and delegation
  v9.278.x         M7          Advanced planning and recovery
  v9.279.x         M8          Contextual autonomy and hazard lifecycle
  v9.280.x         M9          Physical-world and multimodal continuity
  v9.281.x         M10         Resilient local/remote compute
  v9.282.x         M11         Self-optimization and research agency
  v9.283.x         M12         MCU systems certification

### Dependency graph

``` text
M0 ──> M1
 ├──> M2 ──> M3 ──┐
 ├──> M4 ──> M5 ──┼──> M6 ──> M8
 │       └────────┘      │
 └──> M7 ────────────────┘

M4 + M2 + M3 ──> M9
M4 + M5 + M3 + M8 ──> M10
M4 + M7 + M10 ──> M11
M1–M11 ──> M12
```

M3 requires M2 requester identity; M6 requires identity/privacy,
canonical context and recoverable agency; M8 requires verified outcomes
and scoped permissions; M12 cannot certify a scenario whose prerequisite
is still shadow-only.

## 5. Milestone specifications

Every milestone has concrete work, dependencies, acceptance tests and a
definition of done. A milestone is not complete merely because code has
merged: tests, live-path evidence, documentation and rollback must also
be present.

### M0 --- Baseline reconciliation and engineering truth

**Proposed release:** v9.271.x · **Priority:** P0 · **Dependencies:**
none\
**Related areas:** kernel matrices, J, K, I½, W, AE

**Work** - Reconcile `KERNEL_COVERAGE.md`, `KERNEL_ADOPTION.md`,
`docs/KERNEL_PLAN.md`, README and runtime defaults. - Correct stale
README coverage (68.8%) and the full-grid denominator wording (84 vs
current 91 cells). - Reconcile cycle/working-memory enforcement
claims. - Reconcile identity-fabric adoption claims against the
default-off runtime switch. - Document privacy's actual requester-aware
callers and missing-requester behaviour. - Correct Local Mind's offline
capability claims. - Inventory all consequential action paths and all
personal-data disclosure paths. - Separate unit, integration, simulated
HA, physical HAOS, security and soak-test evidence. - Record actual CI
run URLs for the baseline commit.

**Acceptance tests** - `scripts/kernel_coverage.py --check` and
`scripts/kernel_adoption.py --check` pass. - Every claimed `enforce`
primitive has a named live caller and a test proving its output affects
that caller. - Every owner-gated switch has a documented default,
failure mode, kill-switch and caller list. - Every N/A coverage cell has
a defensible reason. - README and roadmap claims match generated
matrices and tested behaviour.

**Definition of done** - A version-controlled baseline report exists. -
No material disagreement remains between matrices, roadmap, runtime
defaults and README. - All later work can reference one verified
starting point.

### M1 --- Privacy and security verification

**Proposed release:** v9.272.x · **Priority:** P0 · **Dependencies:**
M0\
**Related areas:** #751 remediation, HAOS security, Phase W prerequisite

**Work** - Verify private face storage at `jarvis/faces_snap/` and
intrusion storage at `jarvis/intrusion_snaps/`. - Verify authenticated
WebSocket panel access and authenticated/signed notification delivery. -
Verify migration and removal of legacy `www/jarvis/{faces,intrusion}`
files. - Test path containment, traversal and symlink escape
protection. - Inventory face images, camera audio, transcripts,
recognition data, intrusion/delivery images, personal memory, logs,
exports and backups. - Define retention, deletion, purge and audience
rules. - Review logs and diagnostics for secrets, private content and
reusable signed URLs.

**Acceptance tests** - Unauthenticated HTTP cannot retrieve private
snapshots. - Authorized panel access succeeds; unauthorized access
fails. - Signed notification URLs follow HA signing/expiry behaviour. -
Traversal and path-escape attempts are rejected. - Upgrade migration
leaves no sensitive snapshots publicly served. - Purge and retention
tests remove expired private files. - Interrupted migration and restart
tests recover safely. - Logs and exports contain no reusable access
tokens or raw secrets.

**Definition of done** - #751 remediation is verified against
v9.270.0. - No known unauthenticated sensitive-image path remains. -
Data inventory and retention policy are documented. - Regression tests
pass in CI and deployment migration notes exist.

### M2 --- Identity assertion pipeline

**Proposed release:** v9.273.x · **Priority:** P0/P1 · **Dependencies:**
M0, M1\
**Related phase:** I½

**Work** - Standardize assertions from camera, voice/voiceprint,
mobile/device and explicit confirmation. - Include subject, source,
method, confidence, timestamp, expiry, evidence and scope. - Keep
presence distinct from identity-establishing evidence. - Corroborate
independent sources without double-counting duplicate evidence. - Define
freshness, revocation, contested identity and confirmation rules. -
Propagate requester identity across conversation, voice, panel and
action requests. - Avoid retaining biometric material when derived
evidence is sufficient.

**Acceptance tests** - Presence-only evidence never establishes
identity. - Expired assertions cannot establish identity. - Contested
candidates require confirmation. - Independent valid evidence can
corroborate the same subject. - Missing identity remains unknown; it
never defaults to owner. - Stale device assertions cannot authorize new
sensitive requests. - Revocation/expiry remains effective after
restart. - Multi-resident, guest, overlapping-voice, camera ambiguity
and low-confidence tests pass.

**Definition of done** - Each supported recognizer emits standardized
assertions. - Identity resolution is evidence-backed, time-bounded and
traceable. - Requester identity reaches the main conversation/action
entry points. - Parity evidence exists; enforcement promotion is held
for M3 and owner approval.

### M3 --- Identity and privacy enforcement

**Proposed release:** v9.274.x · **Priority:** P0 · **Dependencies:**
M2\
**Related phases:** I½, W

**Work** - Define identity assurance by action risk class. - Apply
step-up authentication to unlock, disarm, garage/cover opening and other
sensitive operations. - Extend privacy enforcement beyond knowledge
recall to voice, notifications, camera descriptions, dashboard, exports
and delegated agents. - Treat unknown requester as restricted, not
permissive. - Enforce purpose-specific consent where required and
propagate revocation. - Record identity/privacy decision provenance.

**Acceptance tests** - Presence-only evidence cannot authorize sensitive
actions. - Expired/contested/weak identity requires confirmation. -
Resident A's personal data cannot be disclosed to resident B through any
tested output channel without permission. - Missing requester does not
bypass privacy. - Consent revocation blocks later disclosure and
invalidates cached/delegated access. - Delegated agents cannot exceed
parent's audience or purpose. - High-risk action tests prove identity
and authority are checked separately.

**Definition of done** - Every sensitive action has an assertion and
step-up policy. - Every disclosure surface has requester-aware
enforcement or is proven not to disclose personal data. - Owner-approved
defaults and kill-switches are documented. - Adoption matrix names exact
live callers and evidence.

### M4 --- Unified cognitive context and cycle

**Proposed release:** v9.275.x · **Priority:** P1 · **Dependencies:**
M0; M2/M3 interfaces\
**Related phases:** J, K, Epistemic Fabric

**Work** - Reconcile current `cycle` and `working_memory` adoption
claims with runtime call paths. - Identify parallel loops that
independently decide or dispatch. - Define one versioned
`CognitiveContext`: world state, beliefs, uncertainty, situation,
attention, working memory, identity, intent, plan, authority, autonomy,
execution, verification and outcome. - Correlate all steps to one cycle
ID. - Make decision consumers read canonical context rather than
reconstructing hidden state. - Define step ordering, cancellation,
bounded time and resource use. - Retire one representative legacy loop
in favour of cycle-owned decisions. - Journal enough context to
reconstruct a cycle.

**Acceptance tests** - One correlation ID spans perception through
outcome. - Consumers see consistent identity, situation, belief and plan
context for a cycle. - Non-critical step faults are recorded without
corrupting unrelated context. - Working-memory capacity and eviction are
deterministic; pinned critical items remain. - Legacy and cycle
decisions show parity on representative traffic before retirement. - At
least one real subsystem is driven by cycle decision context, not merely
scheduled by it.

**Definition of done** - One consequential subsystem is
cycle-authoritative. - The cycle owns its shared decision context. -
Duplicate hidden context assembly is removed or explicitly bounded. -
Representative cycles are journal-reconstructable. - Matrices and
roadmap agree with live code.

### M5 --- Full cognitive continuity and safe resume

**Proposed release:** v9.276.x · **Priority:** P1 · **Dependencies:**
M4, M2, M3\
**Related phases:** I-A, I-B, V

**Work** - Complete cognitive snapshot schema and migration. - Capture
identity, beliefs, uncertainty, attention, intent, plan, authority,
autonomy, delegation, execution, pending verification, causality and
learning state where available. - Add completeness/freshness markers. -
Reconcile every restored field with live HA state. - Classify recovery
as safe-to-resume, confirm, re-plan or abandon. - Never restore stale
identity/authority as valid permission. - Resume only idempotent or
explicitly recoverable actions. - Reconcile long-horizon milestones
against actual task state. - Provide resume summaries with confidence
and uncertainty.

**Acceptance tests** - Restart during a goal preserves objective and
progress. - Restart during a plan distinguishes completed, failed,
uncertain and pending steps. - Pending actions are not blindly
repeated. - Expired identity is not restored as authenticated. -
Delegation is checked for authority, budget and expiry before
resumption. - Changed HA state triggers reconciliation/replanning. -
Corrupt/newer-schema snapshots are safely skipped. - JARVIS explains why
it resumed, asked or abandoned.

**Definition of done** - A representative in-flight cognitive task
survives restart with accurate state reconstruction. - No stale
permission or unverified action resumes as successful. - Resume
decisions are journaled and explainable. - `CONTINUITY_RESUME_ENFORCE`
has owner-approved activation and rollback. - Cognitive and long-horizon
continuity are tested together.

### M6 --- Bounded agency and delegation

**Proposed release:** v9.277.x · **Priority:** P1 · **Dependencies:**
M2--M5\
**Related phase:** O, including former AB

**Work** - Replace root `CapabilityToken("*")` with explicit
least-privilege capabilities. - Define capability by operation, target
scope and risk class. - Enforce child capabilities as strict subsets of
parent. - Add durable lifecycle: requested, approved, spawned, active,
settled, failed, cancelled, expired. - Attribute actions and cost to
parent objective, child and delegation ID. - Propagate requester,
privacy purpose, authority and context. - Budget tokens, time, retries,
actions and depth. - Implement peer bid/claim/execute/settle
coordination and conflict resolution. - Prevent duplicate concurrent
actuation. - Propagate cancellation and revocation.

**Acceptance tests** - Child token is always a strict subset of
parent. - Wildcard root capability is rejected in production. - Child
cannot add tools, scope or risk permissions. - Expired/revoked
delegation cannot act. - Parent cancellation stops or safely winds down
child. - Child action and cost are attributed in journal/telemetry. -
Peer agents cannot double-act; failed claims expire safely. - Child
cannot access data outside requester/purpose scope. - Budget exhaustion
prevents further actions.

**Definition of done** - Root permissions are explicit and
least-privilege. - Hierarchical delegation is enforced, durable and
attributable. - Two peers complete one shared task without escalation or
duplicate actuation. - Restart reconciles active delegations. -
Enforcement no longer relies on a wildcard root token.

### M7 --- Advanced planning, verification and recovery

**Proposed release:** v9.278.x · **Priority:** P1 · **Dependencies:**
M4, M5; M6 for delegated plans\
**Related phase:** U

**Work** - Integrate preconditions/postconditions into live multi-step
planning. - Add user, household, safety, time and resource
constraints. - Generate alternatives and explain selection. - Verify
meaningful actions against HA state or trusted results. - Distinguish
success, failure, partial, timeout, unknown and
succeeded-but-unverified. - Implement a controlled saga/compensation
executor for supported reversible actions. - Authorize compensations
like forward actions. - Add idempotency and duplicate-action
protection. - Replan when state or service availability changes. -
Journal plan revisions and compensation.

**Acceptance tests** - Multi-constraint plan satisfies mandatory
constraints. - Unmet preconditions block actions. - Alternatives run
only when their preconditions hold. - Partial failure reports completed
and uncertain effects accurately. - Compensation is authorized and
verified. - Non-reversible actions are not automatically inverted. -
Duplicate requests do not duplicate actuation. - Restart resumes from
journal without repeating confirmed successes. - Plan changes are
traceable to changed state or user instruction.

**Definition of done** - One representative multi-constraint task is
planned, executed, verified and safely recovered after injected
failure. - Consequential steps are journaled and attributable. -
Compensation works for a documented reversible subset. - Unsupported
rollback is reported honestly.

### M8 --- Graduated/contextual autonomy and hazard lifecycle

**Proposed release:** v9.279.x · **Priority:** P0/P1 · **Dependencies:**
M2, M3, M6, M7\
**Related phases:** N, AC, hazard lifecycle

**Work** - Unify per-capability trust with contextual modifiers. - Keep
owner ceiling immutable to learning. - Context may tighten autonomy for
guests, sleep, away state, uncertainty and safety events. - Require
verified outcome history before convenience capability graduation. -
Define minimum evidence and confidence bounds. - Demote after failures,
corrections or changed risk. - Never auto-promote security/life-safety
actions. - Complete smoke, CO, gas, water and other supported hazard
lifecycles. - Track detection, confirmation, escalation,
acknowledgement, resolution, recurrence and unavailable sensors. - Keep
certified HA alarms authoritative; JARVIS is supplementary.

**Acceptance tests** - Low-risk capability graduates only after
configured verified success evidence. - Failure/user correction can
demote it. - Context tightens autonomy; it cannot exceed owner
ceiling. - Security/safety classes never auto-promote. -
Optimizer/learning cannot change safety thresholds. - Hazard tests cover
activation, stale/unavailable sensors, duplicates, acknowledgement,
resolution, recurrence and restart. - Safety alerts continue with all
LLM providers unavailable. - Hazard state survives restart.

**Definition of done** - At least one low-risk capability earns autonomy
within owner ceiling. - Context demonstrably tightens a capability. -
Safety classes remain pinned. - Every supported hazard has a tested
lifecycle or is explicitly advisory-only. - Owner can inspect and revoke
autonomy.

### M9 --- Physical-world and multimodal continuity

**Proposed release:** v9.280.x · **Priority:** P2 · **Dependencies:**
M2--M4; M8 before autonomous environmental action\
**Related phases:** Q, X, AA

**Work** - Reconcile Phase Q space/time enforcement and identify live
consumers. - Add source freshness, quality and confidence to
environmental/equipment facts. - Distinguish observation, inference,
prediction and recommendation. - Correlate camera, audio, voice,
presence and device evidence without assuming identity. - Add
interaction IDs for voice/mobile/HUD/speaker handoff. - Arbitrate
outputs once across surfaces; respect mute, privacy and room audience. -
Correlate camera/audio events within freshness windows. - Represent
missing/stale sensors explicitly.

**Acceptance tests** - Voice-to-mobile/HUD handoff preserves requester,
intent and interaction ID. - One event is not announced twice. -
Muted/unauthorized surfaces receive no restricted information. -
Multimodal evidence respects freshness and identity rules. -
Environmental facts retain source, timestamp, confidence and
availability. - Stale/missing readings are not treated as normal fresh
readings. - Spatial routing uses configured floor/area model and
documented fallback. - Multimodal evidence cannot bypass authority.

**Definition of done** - One cross-surface handoff preserves interaction
identity. - Duplicate announcements are prevented. - A representative
multimodal event is reconstructed in one trace with
provenance/uncertainty. - Environmental recommendations respect
safety/authority.

### M10 --- Resilient local and remote compute

**Proposed release:** v9.281.x · **Priority:** P1/P2 · **Dependencies:**
M3--M5, M8\
**Related phase:** Z

**Work** - Define capability matrix for cloud, local model and
deterministic local operation. - Define fallback by task class and
risk. - Keep canonical state/identity/authority/agency/journal inside
HA. - Add health checks, circuit breakers, timeout and retry budgets. -
Expand local fallback for supported intents and essential event
decisions. - Preserve context/correlation through provider handover. -
Bound camera/audio workload, queues, memory and concurrency. - Reconcile
tasks when provider returns. - Document offline-unavailable capabilities
honestly.

**Acceptance tests** - Cloud outage leaves essential local safety and
deterministic operations available. - Local model failure falls back
safely or asks for assistance. - Provider return does not duplicate
actuation. - Timeouts/retries remain bounded. - Task correlation
survives provider handover. - Local fallback cannot bypass
authority/privacy. - Media queues remain bounded under overload. - HA
Core remains responsive during outages and inference load. - External
compute outage does not lose canonical goals, permissions or journal
state.

**Definition of done** - Offline capability envelope is accurate and
tested. - Simulated provider outage degrades safely. - Canonical state
remains in HA. - Provider recovery is idempotent and journaled. - README
Local Mind claims match tested behaviour.

### M11 --- Self-optimization and research agency

**Proposed release:** v9.282.x · **Priority:** P2 · **Dependencies:**
M0, M4, M7, M10; M3/M8 invariants\
**Related phases:** Y, AD, token/cost telemetry

**Work** - Record actual provider usage, model, tier, correlation,
latency and outcome. - Persist lifetime summaries and define
retention. - Measure quality by task class, not cost alone. - Propose
safe-tier changes to routing, cache, context size, concurrency and
resource allocation. - Compare tuned performance against baseline. -
Keep sensitive parameters owner-gated and forbidden parameters
immutable. - Add bounded research workflows with claim-level
provenance. - Preserve source, timestamp, confidence, evidence,
inference and contradictions. - Apply spend/time/tool budgets. - Route
any proposed action through normal authority.

**Acceptance tests** - Provider usage is attributed to correct model,
role/tier and correlation. - Lifetime totals survive restart. - Unknown
prices are shown as unknown/bounded, not silently zero. - Safe-tier
tuning stays within owner bounds and yields measured improvement. -
Unknown parameters default immutable/rejected. - Authority ceiling,
identity requirements, safety thresholds, human override and audit
retention cannot be tuned. - Research distinguishes fact, observation,
inference, hypothesis, prediction and recommendation. - Material claims
have provenance. - Budgets stop runaway investigation loops. - Research
cannot bypass actuation authorization.

**Definition of done** - One safe-tier optimization produces repeatable
measured improvement. - Forbidden parameters are demonstrably
immutable. - One real investigation returns bounded, provenanced and
claim-typed results. - Telemetry supports per-request and lifetime
accounting. - Optimization/research actions are auditable.

### M12 --- MCU systems certification

**Proposed release:** v9.283.x · **Priority:** final gate ·
**Dependencies:** M1--M11\
**Related phases:** R, AE

**Objective:** prove the system works as one coherent and recoverable
whole on supported HAOS deployments.

**Required scenario classes**

  -----------------------------------------------------------------------
  Class                               Acceptance condition
  ----------------------------------- -----------------------------------
  Conversational                      Request → reasoning → action →
                                      verified result; trace complete

  Proactive                           Observation → prediction →
                                      suggestion → response; grounded and
                                      non-duplicated

  Long-horizon                        Goal → days → restart → resume →
                                      completion; milestone fidelity

  Delegation                          Parent → child → result →
                                      synthesis; scoped, budgeted, no
                                      escalation

  Failure                             HA action failure → recovery; no
                                      blind repeat

  Security                            Ambiguous identity → deny/confirm

  Privacy                             Resident B cannot retrieve resident
                                      A's protected data

  Priority conflict                   Convenience loses to safety

  Provider failure                    Cloud unavailable; safe local
                                      degradation

  Cognitive error                     Bad belief → new evidence →
                                      corrected belief

  Restart                             Mid-agency restart → reconciliation
                                      → safe resume

  Multimodal handoff                  Voice → mobile/HUD/speaker; same
                                      interaction, no duplicate output

  Hazard                              Critical sensor lifecycle persists
                                      through restart

  Optimization                        Safe tuning improves metric;
                                      forbidden settings unchanged
  -----------------------------------------------------------------------

**Work** - Implement scenario suite and journal-reconstructable
traces. - Measure closed-loop completion, verification, recovery,
identity confidence, privacy denials, autonomy ceilings and invariant
results. - Test supported HA Core versions and HAOS deployments. - Run
failure injection and long-duration soak tests. - Add CI gate preventing
regressions below enforced stages. - Publish
passed/failed/skipped/not-applicable evidence. - Define recertification
triggers for schema, authority, identity, autonomy, provider routing and
HA compatibility.

**Definition of done** - Every scenario class passes on supported HAOS
deployment(s). - Every scenario is closed-loop and
journal-reconstructable. - No critical identity, privacy, authority or
safety invariant is violated. - Every enforced kernel claim has
live-path evidence. - Coverage reaches the project's target without
inflated N/A classifications. - CI prevents regressions below certified
stages. - Soak and failure-injection reports are published. - Owner
approves the certification report.

## 6. Cross-cutting engineering requirements

### HAOS/runtime

-   No blocking file, database, network or model work on the HA event
    loop.
-   Every background task has lifecycle ownership and unload cleanup.
-   Bound queues, concurrency, payload size, memory and retained
    history.
-   Provider calls have explicit timeout/retry budgets.
-   Database migrations are versioned and recoverable.
-   Test shutdown, reload, upgrade, interrupted writes and restart.
-   No direct Docker/host assumptions inside the integration.

### Observability

Every consequential operation should expose
request/cycle/plan/delegation correlation, requester/actor identity with
confidence and source, authority and autonomy decisions, relevant
evidence/uncertainty, intended action, actual result, verification,
recovery and model/provider usage. Sensitive data must be redacted.

### Failure semantics

Every important operation defines timeout, provider unavailable,
malformed response, cancellation, restart, stale state, duplicate
request, uncertain outcome and manual override behaviour. "Fail-safe"
must specify whether the operation fails open or closed; it is not a
generic label.

### Documentation discipline

A milestone is not done until README claims, roadmap, matrices, runtime
defaults, configuration descriptions, rollback instructions and release
notes agree.

## 7. Promotion and release gates

No shadow/parity feature moves to enforce merely because code exists or
unit tests pass. Promotion requires: - named live consumers; -
representative traffic or controlled HA integration evidence; -
parity/divergence review; - explicit failure semantics; - regression
tests; - owner approval for identity, privacy, safety, authority and
autonomy changes.

Each milestone release must pass code review, tests, supported HA
checks, relevant HAOS validation, security/privacy tests, observability
review, documentation review and rollback review. Kernel coverage is not
a substitute for scenario certification.

## 8. Project-level definition of MCU completion

JARVIS meets the target only when:

-   **Cognitive coherence:** one canonical context drives consequential
    decisions; cycle owns context; beliefs, uncertainty, attention,
    intent, plans, authority and outcomes are correlated.
-   **Identity/privacy:** identity is evidence-backed and time-bounded;
    sensitive actions require appropriate identity and authorization;
    all disclosure surfaces enforce privacy.
-   **Continuity:** restart reconstructs beliefs, intent, plan,
    permissions, execution and unresolved verification; no stale
    authority or blind repeat.
-   **Agency:** delegation is least-privilege, budgeted, attributable
    and revocable; planning verifies and recovers; autonomy is earned
    within owner ceilings.
-   **Physical/multimodal understanding:** voice, camera, audio,
    presence, space, time and environment form a coherent model with
    provenance and uncertainty.
-   **Resilience:** essential local operation survives provider failure;
    HAOS remains responsive; canonical state stays in HA; recovery is
    idempotent.
-   **Learning/optimization:** structured verified outcomes improve
    behaviour; safe tuning is bounded; forbidden safety/authority
    parameters remain immutable.
-   **Proof:** AE scenario classes pass with reconstructable traces,
    HAOS/security/soak evidence and owner-approved certification.

## 9. Immediate execution order

1.  M0 --- reconcile code, matrices, roadmap and documentation.
2.  M1 --- verify the #751 private-snapshot remediation.
3.  M2 --- finish identity assertions.
4.  M3 --- enforce identity and privacy on all sensitive paths.
5.  M4 --- prove cycle and working-memory ownership of one decision
    context.
6.  M5 --- complete safe cognitive continuity.
7.  M6 --- remove wildcard root capabilities and complete agency
    lifecycle/peer coordination.
8.  M7 --- integrate planning, verification and compensation.
9.  M8 --- complete earned/contextual autonomy and hazard lifecycle.
10. M9--M11 --- physical/multimodal intelligence, resilience,
    optimization and research.
11. M12 --- certify the whole system.

Do not skip ahead to broader autonomy because a later primitive exists.
A primitive is a dependency asset, not proof that its capability is
operational.

## 10. Source references

### Repository baseline

-   [Repository](https://github.com/sam3gp8/jarvis-aio)
-   [Manifest](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/manifest.json)
-   [Baseline
    commit](https://github.com/sam3gp8/jarvis-aio/commit/95bc37cd47648a26462fbdde72f0ad9e4b463d66)
-   [Kernel
    coverage](https://github.com/sam3gp8/jarvis-aio/blob/main/KERNEL_COVERAGE.md)
-   [Kernel
    adoption](https://github.com/sam3gp8/jarvis-aio/blob/main/KERNEL_ADOPTION.md)
-   [Kernel
    plan](https://github.com/sam3gp8/jarvis-aio/blob/main/docs/KERNEL_PLAN.md)
-   [README](https://github.com/sam3gp8/jarvis-aio/blob/main/README.md)
-   [Validation
    workflow](https://github.com/sam3gp8/jarvis-aio/blob/main/.github/workflows/validate.yml)

### Relevant implementation

-   [Identity
    fabric](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/kernel/identity_fabric.py)
-   [Identity
    resolver](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/identity.py)
-   [Privacy
    primitive](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/kernel/privacy.py)
-   [Knowledge/privacy
    consumers](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/knowledge.py)
-   [Cognitive
    cycle](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/kernel/cycle.py)
-   [Continuity](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/continuity.py)
-   [Agency
    primitive](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/kernel/agency.py)
-   [Agent
    delegation](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/agent.py)
-   [Hazard
    lifecycle](https://github.com/sam3gp8/jarvis-aio/blob/main/custom_components/jarvis/hazard_situation.py)

### Recent changes

-   [PR #756 --- private
    snapshots](https://github.com/sam3gp8/jarvis-aio/pull/756)
-   [Snapshot privacy fix
    commit](https://github.com/sam3gp8/jarvis-aio/commit/b9880c111be6f12e6dee0051a720c2b4894bb9f3)
-   [v9.269.0 package/mail false-alert
    fix](https://github.com/sam3gp8/jarvis-aio/commit/ab320b3bbab9b4e40f3c37f5fb9218f7dc835325)
-   [Latest baseline
    commit](https://github.com/sam3gp8/jarvis-aio/commit/95bc37cd47648a26462fbdde72f0ad9e4b463d66)

## 11. Final position

> **Next roadmap:** once M12 certifies, work continues in
> [MCU-GCR-002](MCU_GAP_CLOSURE_ROADMAP_2.md) (M13--M21).

JARVIS AIO is a substantial and rapidly evolving Home Assistant
intelligence platform. It is not yet certified as an MCU-equivalent
cognitive and agency system.

The path forward is to close the gap between implemented primitives,
authoritative live behaviour, safe recovery and demonstrated household
performance.

> Build one coherent mind, give it only the authority it can justify,
> preserve its state honestly, and prove that it can recover safely
> before widening its autonomy.
