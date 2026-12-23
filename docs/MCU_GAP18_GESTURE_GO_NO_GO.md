# Gap 18 — Gesture control: research spike & go/no-go

**Milestone:** M18 (new perception inputs), stretch item.
**Question the spike had to answer:** should JARVIS ship gesture control built on *a
local pose model over one camera stream*, given the roadmap bar "ship only if false
triggers are near zero"?

**Verdict: NO-GO** for a camera-pose gesture engine inside JARVIS. **GO (already
shipped)** for the only gesture surface that meets the bar — near-field touchless
gesture sensors — which need **no new JARVIS code** because the M18 button/camera-
event work (v9.308.0 authoring + v9.310.0 perception) already consumes them.

---

## 1. The three ways to do air gestures in Home Assistant today

| Tier | Examples | Vocabulary | False-trigger profile | Cost / locality | Meets "near zero"? |
|---|---|---|---|---|---|
| **A. Near-field touchless sensor** | APDS-9960 via ESPHome; DFRobot Gravity edge-AI gesture sensor | swipe up/down/left/right; small on-device set | **Low** — interaction is deliberate and close-range (a few cm to tens of cm); effectively a touchless button | Local, ~$5–30 of hardware, zero runtime cost | **Yes** |
| **B. mmWave radar** | LD2410/2450, Aqara FP2, Seeed | presence/zones; gesture only on a few modules, vendor-specific | Medium — tuned for presence, not a reliable general gesture surface | Local, cheap | No (gesture is incidental) |
| **C. Camera pose model** | Frigate + a pose/hand model, or a cloud vision model | rich, whole-room, no hardware on the person | **High and ongoing** — whole-room pose/hand recognition is a well-documented false-positive tuning problem; a raised arm, a reach, a passer-by all read as "gesture" | A model call per evaluation (contra local-first/low-cost) or a dedicated GPU | **No** |

Sources consulted: ESPHome APDS-9960 gesture component and its proximity/gesture
reliability caveat (esphome/issues#1587); community touchless-control write-ups;
Frigate false-positive tuning discussions (frigate#15536, #16697, #22079); DFRobot
Gravity offline edge-AI gesture sensor; Samsung on-device hand-model research on the
difficulty of robust gesture detection. All current as of 2026-12.

## 2. Why the camera pose model (the roadmap's named approach) is a NO-GO

1. **It cannot hit "near zero false triggers."** Robust whole-view gesture recognition
   is an unsolved-in-the-general-case problem even for vendors with dedicated hardware
   and depth cameras. Over a single ordinary RGB camera stream it is strictly harder:
   ordinary motion (reaching for a cup, waving at someone, a child playing) is
   indistinguishable from a command gesture without a deliberate, trained protocol.
2. **It fights local-first + low-cost.** A pose model either runs per-frame on a GPU the
   median install does not have, or costs a model call per evaluation — the exact cost
   the M18 camera-event slice (gap 21) was designed to *avoid*. Running it continuously
   to catch a gesture would dominate the inference budget.
3. **A false trigger here is not harmless.** A gesture that actuates the home (lights,
   locks, scenes) on a misread is a worse failure than a missed command. The roadmap's
   own acceptance note — "gesture, if shipped, needs a confirm for anything
   consequential" — concedes this, and a touchless control that requires a spoken
   confirm for every action is not a gesture control; it is a slower voice command.
4. **Blast radius / portability.** A bespoke pose pipeline is a large, camera- and
   model-specific surface to maintain across diverse installs, for a feature a small
   minority would use, with the reliability caveats above.

## 3. What is already true (and why that closes the gap)

The only tier that clears the "near zero" bar — **near-field touchless sensors (A)** —
already presents to Home Assistant as `event.*` or `sensor.*` entities (an APDS-9960
gesture arrives as an ESPHome-exposed value; edge-AI sensors expose discrete classes).
As of this milestone JARVIS already handles exactly those:

- **v9.308.0 (gap 21, authoring):** the automation builder now drafts the correct
  `event.*` gesture trigger shape (press/hold/gesture), so "when I swipe up on the
  hallway sensor, …" builds a working automation.
- **v9.310.0 (gap 21, perception):** camera/`event.*` detections feed the observer's
  awareness at zero model cost, de-duplicated against vision.

So an owner who wants gestures wires a near-field gesture sensor and points the
automation builder at it. **No net-new JARVIS feature is required**, and the result is
local, cheap, and low-false-trigger by construction.

## 4. Recommendation

- **Do not build** a camera-pose gesture engine in JARVIS. It cannot meet the bar and
  conflicts with local-first/low-cost.
- **Document the supported path** (this file): near-field touchless gesture sensors via
  ESPHome/edge-AI, surfaced as entities and driven through the existing automation
  builder and the camera-event awareness plumbing. Nothing to ship.
- **Keep `event.*` support broad** (already done): any sensor a gesture device exposes
  is a first-class trigger/perception source, vendor-neutral.
- **Re-visit only if** an on-device, near-zero-false-trigger whole-room gesture
  technology becomes Home Assistant-native (e.g. a certified radar or depth sensor that
  emits discrete, deliberate gesture events) — at which point it would arrive as an
  `event.*` entity and again need no bespoke JARVIS engine.

## 5. Definition of done (M18)

This document is the written go/no-go the M18 definition-of-done requires for the
gesture stretch item. Gap 18 is **closed as NO-GO (build)** / **covered (use)**; M18's
shipped slices (gaps 10, 11, 21) stand. Next: M19.
