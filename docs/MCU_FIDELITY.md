# How close can JARVIS-AIO get to the MCU JARVIS?

> Status: **advisory / design.** A grounded capability-gap analysis, not a
> promise and not a release. It maps what the JARVIS of the films *does* onto what
> this codebase actually does today, says honestly what is close, what is reachable
> with real work, and what is out of reach inside Home Assistant — and ends with a
> value-first shortlist of what to build next. It changes no behaviour and flips no
> matrix cell. Every "we already have X" below names the module that backs it.
>
> **Refreshed 2026-12 (post-9.233.0).** The first cut of this document was written
> while the reflex-fluency levers were still climbing the ladder. They have since
> largely landed: prediction (L), learning (M), autonomy (N/AC/Earned) and
> household proactivity (P) are all at **enforce**, the identity→authentication
> ladder shipped, ambient presence was deepened across a dozen releases, and every
> owner-gated rung now has a switch in the panel's Governance tab. This refresh
> moves those items from "reachable" to "shipped" and re-points the shortlist at
> what is *actually* left. The honest shape of the gap did not change — only how
> much of the reachable half is now behind us.

The companion documents look **inward** at the architecture: `KERNEL_PLAN.md` is
the migration spine (shadow → parity → enforce, phases H→Ω) and `AUDIT_2026-10.md`
grades that spine against itself. This document looks **outward** at the
*experience* — the thing a person means when they say "I want JARVIS." The two are
complementary: the kernel plan answers *"is the architecture coherent?"*; this
answers *"does it feel like JARVIS, and how much closer can it honestly get?"*

The one-line answer, stated up front so the rest can be read as evidence for it:

> **The gap to MCU JARVIS is not intelligence and not architecture. It is
> embodiment (a body, fabrication, holograms — out of reach, and correctly so).
> Reflex fluency — ambient presence, anticipation, earned autonomy — was the
> reachable half, and most of it is now shipped and owner-gated; what remains there
> is local reflex *speed* and open-ended polish, not new capability. Within Home
> Assistant, "as close as possible" is a fluent, anticipating, always-present
> butler that controls the whole home, delegates safely, remembers across restarts,
> and has real character — most of the *experience* of JARVIS minus the sci-fi
> hardware. In one dimension JARVIS-AIO is already ahead of the films: principled,
> auditable governance, now surfaced as a single owner control panel.**

---

## 1. What the MCU JARVIS actually is

Stripping the spectacle, the JARVIS of the films is eight things at once:

1. **Ambient conversational presence.** No wake word, no turn-taking friction. He
   is simply *there*, in the room, and Tony talks to him like a person. Dry
   British wit, unfailingly deferential ("sir"), but willing to push back.
2. **Whole-environment control.** The workshop, the mansion, lights, security,
   media — and, famously, the fabrication bays and the suits (the Iron Legion, the
   "House Party Protocol").
3. **Deep real-time perception.** Sees everything through cameras and sensors,
   reads blueprints at a glance, analyses materials, renders and manipulates
   holographic models.
4. **Proactive anticipation.** Surfaces what Tony needs *before* he asks — runs
   diagnostics unprompted, flags the anomaly, has the simulation ready.
5. **Autonomous multi-step execution and delegation.** Given an objective he plans,
   acts, verifies, and spins up sub-agents (pilots a legion of suits) to do it.
6. **Persistent memory and learning.** Remembers everything, learns Tony's
   preferences and patterns, and gets better over time.
7. **Judgment and personality.** Moral reasoning, loyalty, humour, genuine
   character — not a command parser with a voice skin.
8. **(Eventually) embodiment** — JARVIS becomes Vision. This is sci-fi and sits
   outside any honest scope discussion; it is named here only to retire it.

Those are the eight axes the rest of this document grades against.

---

## 2. What JARVIS-AIO already has (grounded in the code)

Each MCU axis, mapped to the module(s) that actually implement it. This is the
"so we wrap, don't rebuild" census from `KERNEL_PLAN.md`, re-cut by *felt
capability* instead of by kernel primitive. Stages below reflect the code as of
9.233.0.

| MCU axis | Backing code today | Honest stage |
| --- | --- | --- |
| Conversational presence | `conversation.py` (HA Assist agent; provider-agnostic agentic tool loop; multi-wake dedup across satellites; presence-, recognition- and **room-aware** context — an unqualified command resolves to the satellite's room); `continued_conversation.py` (follow-up mic **follows you to another room's satellite**) | Real, per-turn; now room-aware + cross-surface |
| Personality | `persona.py` (registers `light/neutral/urgent/grave`; banter levels `0/1/2` where 2 = "Stark's JARVIS"; per-person presence-aware honorific; *"does not quip during a smoke alarm"*) | **Genuinely close** |
| Whole-environment control | the agent tools in `agent.py` (`control_device`, `bulk_control`, `run_scene_script`, `create_automation`, `press_button`, `set_mode`, …), all converging on the authority-gated actuator seam | Close, within HA's entity graph |
| Perception | `vision/` (scene memory, camera analysis, HD/SD stream selection), `recognition.py` + `llm_recognition.py` (who-is-where / faces / voice-id), `presence.py` (**per-person** multi-source room fusion + movement/transitions), `cognition.py` (sees every state change) | Partial, HA-sensor bound; per-person + movement-aware |
| Proactive anticipation | `cognition.py` (salience + anomaly), `pattern_analyzer.py`, `proactive_audio.py`, `proactive_briefing.py`; `kernel/causal.py` prediction (**enforce** — gates learned-sequence suggestions on the ΔP verdict); `kernel/household.py` (**enforce** — occupancy rhythm + routine graph drive advisory suggestions) | **Model-driven, enforce (advisory)** |
| Autonomous multi-step + delegation | `goals.py` + `execute_plan` (planner → executor → verifier), `agent.py` FRIDAY/HOMER delegation via `kernel/agency.py` (children can only *narrow* capability — **enforce**), `kernel/budget.py` | **Real, governed** |
| Memory | `knowledge.py` (facts + typed relations graph — **enforce**), `continuity.py` + `kernel/agency_state.py` (resume-after-restart; speaks a natural resume line), reasoning cache | Memory close |
| Learning | `kernel/learning.py` (structured `Outcome` → bounded, reversible belief updates — **enforce**, owner-gated, may never relax a safety threshold) | **Closed loop, enforce** |
| Identity → authorization | `kernel/authority.py` assertion ladder (presence → recognition → **authentication** → trust); `authority_bridge.py` (identity→authz **enforce**; assertion-tier shadow); `step_up_auth.py` (a PIN lifts a resident to AUTHENTICATION; `SECURITY ⇒ authentication` enforce, owner-gated) | **Real, laddered, owner-gated** |
| Judgment / governance | `docs/JARVIS_CONSTITUTION.md` precedence ladder, `kernel/authority.py` (**enforce**), the *"more capability never means less governance"* invariant, and a single **Governance tab** surfacing every enforce rung + the observe-only shadows' evidence | **Ahead of the films** |
| Resilience (offline) | `local_mind.py` (offline reasoning brain), `local_engine.py`, connectivity breaker; local models first-class via `tool_driver` | A story the films never needed |

Two things stand out from this census:

- The **cognitive spine is here, coherent, and now largely at enforce.** Prediction,
  learning, autonomy and household proactivity have each walked shadow → parity →
  enforce behind their own kill-switch; the architecture is not a sketch, it runs,
  and the owner can see and reverse every rung from one tab.
- The **character is real, not a skin.** `persona.py` is a register machine with a
  moral rule baked in (plainer speech as the situation grows graver; no wit during
  an alarm), and the honorific is now per-person and presence-aware. That is closer
  to the films' JARVIS than most assistants ever get.

---

## 3. The honest gap — three buckets

### Bucket A — Already close (the butler is real)

These need polish and fluency, not invention.

- **Conversational voice presence with genuine character.** `conversation.py` +
  `persona.py` deliver a deferential, dry, context-aware JARVIS today — now
  room-aware (an unqualified command means *this* room) and cross-surface (the
  follow-up follows you). The remaining inches are *fluency* and *latency*, not
  capability.
- **Whole-home control within the HA entity graph.** A broad tool surface,
  authority-gated, verify-after-act. Everything HA can represent, JARVIS can drive.
- **Multi-agent delegation that provably cannot self-escalate.** `kernel/agency.py`
  derives a strictly *narrower* child token; the no-escalation rule is the same one
  `authority.py` enforces.
- **Durable memory and continuity-of-self across restarts.** `knowledge.py`
  (graph, enforce) + `continuity.py` / `agency_state.py` mean JARVIS resumes — and
  now *says* what it was in the middle of, when the owner enables the spoken line.
- **Ambient presence and model-driven proactivity.** Per-person room fusion,
  movement awareness, speak-to-where-you-are, and "the house follows you" (media +
  lights, owner-gated) are shipped; anticipation is now sourced from the kernel
  household and causal models at enforce, not raw heuristics. *(Moved up from
  Bucket B — this was the reachable half, and it landed.)*
- **Executable, visible governance — arguably *beyond* the films.** A written
  precedence ladder, an authority engine, CI gates that forbid an actuator from
  bypassing authority, **and** a single Governance tab where the owner sees every
  enforce rung, flips the opt-ins, and reads the observe-only shadows' accrued
  evidence before deciding. For a system that lives in a real house, that is the
  feature that makes the rest *trustworthy*.

### Bucket B — Reachable with real work (what's genuinely left)

Most of what this bucket used to list has shipped (see Bucket A). What honestly
remains:

- **Faster local reflex — the real open frontier.** The README names this as *the*
  frontier: "where the frontier is reflex speed, not intelligence." `cognition.py`
  and `local_mind.py` are explicitly built to swap a local GPU/Ollama model behind
  `decide()` with no pipeline change, and local models are first-class (function
  calling supplied over a tools-free JSON protocol via `tool_driver`; see
  `LOCAL_PARITY.md`). This is less a *build* than a deployment choice — a user plugs
  in a capable local model — plus latency polish on an existing seam. It is the
  clearest "same JARVIS, feels faster" win left.
- **Deeper world/space-time authority.** Knowledge graph is **enforce** (T); space/
  time (Q) is at parity with its enforce path wired and **owner-gated in the
  Governance tab** as of 9.233.0 (`space_time_enforce` — the kernel spatial model
  owns the intrusion breach-depth map when it reproduces the legacy map exactly).
  Widening which presence/coverage/routing paths read the model is incremental work
  on shipped substrate.
- **Open-ended fluency polish.** Richer household suggestions, better anticipation
  copy, more occupancy/routine signal — quality improvements on enforced systems,
  not discrete capability flips. These are judged by *felt* relevance, not matrix
  coverage, and are owner-steered.

### Bucket C — Genuinely out of reach inside Home Assistant (and why)

Named plainly so the roadmap stays honest. None of these is a failure; most are
correct scope decisions. This bucket has not moved.

- **A physical body / robotics / fabrication.** The MCU JARVIS builds suits, pilots
  the Iron Legion, and becomes Vision. Home Assistant controls *entities*, not
  actuated robotics at that fidelity. This is the hard ceiling.
- **Holographic / AR workshop UI.** No equivalent surface exists; HA offers
  dashboards, voice, and a panel. The *interaction* can be excellent; the
  *hologram* cannot.
- **Stark-grade compute and open-ended AGI judgment.** The films' JARVIS reasons
  about novel physics and invents. JARVIS-AIO's judgment is frontier-LLM-bounded
  online and, by its own honest admission (`local_mind.py`), heuristic offline.
- **Film-fidelity perception.** Reading a blueprint or analysing an alloy from a
  glance is beyond HA's camera/sensor reality. Perception is real but bounded.
- **World-affecting agency beyond the home.** Piloting vehicles, commandeering
  satellites. The governance model refuses this *by design* — and should. A JARVIS
  you trust in your house is one that cannot reach past it.

---

## 4. The reframe

Put the three buckets together and the shape is clearer than ever. Popular
intuition says the distance to JARVIS is *intelligence* — a smarter brain. The code
says otherwise. The brain (a coherent kernel, a real character, governed autonomy,
durable memory, model-driven anticipation) is substantially here *and now largely
enforced*. What separates JARVIS-AIO from the *felt* experience of the films is two
different things:

1. **Embodiment** — the body, the fabrication, the holograms. Out of reach inside
   HA, and the system is honest and correct about that.
2. **Reflex fluency** — which was the reachable half. Ambient always-there presence,
   anticipation that arrives before the question, and autonomy that acts on the
   proven-safe without asking have now walked the shadow → parity → enforce ladder
   and sit behind owner switches. What's left here is *reflex speed* (a local model
   behind `decide()`) and *polish*, not new capability.

So "as close as possible within Home Assistant" is not a smaller JARVIS. It is a
butler who happens not to have a body: present, anticipating, controlling the whole
home, delegating safely, remembering, genuinely characterful — and governed by an
auditable constitution the films never bothered to write, now surfaced as one
owner-facing control panel.

---

## 5. Value-first shortlist (what to actually do next)

Ranked by *felt MCU-ness per unit of honest work*, not by matrix coverage. Status
reflects the code as of 9.233.0.

| # | Move | Status | Seam it rides |
| --- | --- | --- | --- |
| 1 | **Ambient presence** — cut wake-word/turn-taking friction; carry one conversation across surfaces | **Largely shipped** — room-aware resolution, per-person rooms, movement, speak-to-where-you-are, house-follows-you (media+lights), cross-surface follow-up mic | `conversation.py` + `continued_conversation.py` + `kernel/surfaces.py` |
| 2 | **Graduated autonomy** — per-capability earned trust, owner-gated, safety pinned | **Shipped & surfaced** — graduated / contextual / earned rungs enforce-*ready* and now owner opt-ins in Governance (ship **off**, safety-directional); identity→authentication ladder shipped | `kernel/autonomy.py`, `enforcement.py`, `step_up_auth.py` |
| 3 | **Proactive fluency** — model-driven anticipation, answer-ready | **Shipped** — causal prediction (L) and household model (P) both at enforce, advisory; polish is open-ended | `kernel/causal.py` + `kernel/household.py` |
| 4 | **Reflex speed** — local GPU/Ollama behind `decide()` | **Open — the main remaining lever** (deployment + latency, not new capability) | `cognition.py` / `local_mind.py` / `tool_driver.py` |
| 5 | **Keep governance ahead of capability** | **Held, and now visible** — every rung has a Governance switch; shadows surface their evidence | Constitution + CI gates + the Governance tab |

The honest read as of this refresh: of the five felt-capability levers, **four
(1, 2, 3, 5) are substantially done**, and **#4 reflex speed is the one genuinely
open frontier** — and it is more a matter of the owner deploying a capable local
model behind the existing `decide()` seam than of building a new subsystem. Beyond
that, the valuable work is *fluency polish* on already-enforced systems (judged by
felt relevance, owner-steered) — not another enforce-flip on the coverage matrix.
Nothing in this list should be forced just to "finish the roadmap"; capability
without a felt gap to close is the inflation the Constitution forbids.

---

## 6. What this document deliberately does *not* claim

- It does not claim a coverage number. Felt capability and matrix coverage are
  different axes; conflating them is exactly the inflation the Constitution forbids.
- It does not propose flipping any cell. Every shipped item above landed behind its
  own kill-switch and owner gate; this document only ranks them by experienced value.
- It does not promise the body. Bucket C is the ceiling, stated once, honestly.
