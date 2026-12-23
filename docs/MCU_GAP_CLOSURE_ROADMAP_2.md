# JARVIS AIO --- MCU Gap-Closure Roadmap 2

**Roadmap ID:** MCU-GCR-002\
**Follows:** MCU-GCR-001 (M0--M12)\
**Audit baseline:** v9.284.1 · commit `7eb2586`\
**Audit date:** 22 December 2026\
**Status:** Draft engineering roadmap; starts only after M12 certifies.
Release numbers are planning labels, not commitments.

## 1. Executive objective

MCU-GCR-001 makes JARVIS one coherent, governed, recoverable mind and
M12 certifies it. It deliberately adds no new household abilities. This
roadmap closes the everyday gaps that remain between that certified
mind and the JARVIS of the films: how fast it answers, what it can show,
who it can reach, how it looks after the house and the people in it,
and which machines it can run.

The aim is felt fidelity, not more primitives. Every milestone here
rides the seams MCU-GCR-001 built (authority, privacy guard, surfaces,
agency, hazard lifecycle, resilience) and is certified the same way.

## 2. Gap audit (baseline v9.284.1)

The audit compared main against `docs/MCU_FIDELITY.md`, the README
capability reference and the 53 agent tools in `agent.py`. It kept only
abilities that no M0--M12 milestone takes on. Unfinished M1--M11 work is
excluded because M12's scenarios already catch it. The fidelity
document's out-of-reach bucket (a body, holograms, open-ended invention,
film-grade perception, agency beyond the home) is unchanged and out of
scope here.

**Addendum (22 December 2026).** Re-audited after this roadmap was
drafted, against Home Assistant's 2025.8--2026.12 releases. Three current
HA platform surfaces from HA's own AI push are added below (rows 19--21):
letting other automations use JARVIS as an AI (AI Task, HA 2025.8;
image generation 2025.10), changing the Home Assistant configuration by
conversation (HA's administrator tool set, 2026.x), and the richer
button and camera-event inputs HA now exposes (2026.12). These are
abilities Home Assistant has today that JARVIS does not yet use; none is
film-fidelity, so the original scope statement above still holds for
rows 1--18. Rows 19--20 become M21 and M22; row 21 folds into M18. The
certification gate moves from M21 to M23 so it still verifies everything.

  ----------------------------------------------------------------------------
  \#   Gap                                   State today          Milestone
  ---- ------------------------------------- -------------------- ------------
  1    Streaming replies                     Missing              M13

  2    Show it on a screen                   Missing              M14

  3    Lists and timers                      Missing / partial    M15

  4    Talking with a visitor at the door    Partial              M16

  5    Calls and messages outside the house  Missing              M16

  6    Home upkeep watch                     Missing              M15

  7    Emergency contacts beyond household   Missing              M17

  8    Wellness check for someone home alone Missing              M17

  9    Interrupting JARVIS mid-sentence      Partial              M13

  10   Showing JARVIS a photo                Missing              M18

  11   Network awareness                     Missing              M18

  12   Robot fleet coordination              Partial              M19

  13   Video on the TV                       Partial              M14

  14   Workshop and 3D printer watch         Missing              M19

  15   What-if answers (energy/climate)      Missing              M20

  16   Car status and prep                   Partial              M19

  17   Live translation                      Missing              M16

  18   Gesture control                       Missing              M18 (stretch)

  19   AI inside automations (AI Task)       Missing              M21

  20   Home setup changes by chat            Missing              M22

  21   Rich button/camera-event inputs       Partial              M18
  ----------------------------------------------------------------------------

Evidence for each row (file and behaviour) is in §5 under the milestone
that owns it.

## 3. Non-negotiable architecture rules

Every MCU-GCR-001 rule still holds. These add to them:

1.  A new ability ships behind its own switch, default off, visible in
    the Governance tab, unless it only reads and discloses nothing new.
2.  Every new action goes through the authority-gated actuator seam.
    No new tool may call a Home Assistant service directly.
3.  Every new output surface (screens, outside messages, door speaker,
    translation) is an M3 privacy-guard surface. Unknown audience is
    restricted.
4.  Anything that reaches a person outside the household (text, email,
    call, door speaker) needs confirmation unless the owner has granted
    that exact recipient and purpose. Learning can never grant it.
5.  Care and emergency features are supplementary. They never claim to
    be medical devices or monitored alarms, and they fail loud, not
    silent.
6.  Faster answers never skip authority. Streaming may start speaking
    before the turn ends, but no action runs until its tool call has
    cleared the normal gates.
7.  Outside services (telephony, mail, car clouds) are disposable
    transport. Contacts, consent, journal and state stay inside the
    integration.
8.  A new ability is done only when it has an M12-style scenario that
    passes closed-loop and journal-reconstructable.

## 4. Proposed release trains

  Train (label)   Milestone   Main result
  --------------- ----------- ---------------------------------------------
  after M12       M13         Conversational reflex
  next            M14         Visual output surfaces
  next            M15         Household utilities and upkeep
  next            M16         Communications beyond the room
  next            M17         Care and emergency reach
  next            M18         New perception inputs
  next            M19         Machines beyond the house core
  next            M20         Household what-if
  next            M21         AI Task provider (AI inside automations)
  next            M22         Home administration by conversation
  final           M23         MCU-GCR-002 certification

### Dependency graph

``` text
M12 ──> M13 ──> M14
  │       └───> M16 ──> M17
  ├──> M15 ─────────────┘
  ├──> M18
  ├──> M19
  ├──> M20
  ├──> M21
  └──> M22
M13–M22 ──> M23
```

M14 and M16 lean on M13's streaming and interruption so spoken output
on new surfaces stays responsive. M17 needs M16's outside channel and
M15's upkeep signals (a dead sensor must not hide a wellness check).
M21 (AI Task) and M22 (administration) depend only on M12, ride the
existing seams, and sit before the certification gate, which moves from
M21 to M23 so its true verification still covers them.

## 5. Milestone specifications

### M13 --- Conversational reflex

**Priority:** P0 · **Dependencies:** M12 · **Closes gaps:** 1, 9

**Evidence** - `conversation.py` and `llm_provider.py` return whole
answers; there is no `supports_streaming` or chat-log delta use, so
HA's streaming TTS (2025.7+) cannot start early. - Barge-in today is
short stop/quiet commands only (`conversation.py`, ~L173--242),
mainly for media.

**Work** - Stream tokens from every provider in `llm_provider.py`,
including the Ollama/OpenAI-compatible path and `tool_driver.py`'s
JSON tool protocol. - Feed deltas into the HA chat log so TTS speaks
the first sentence while the rest generates. - Hold any tool call
until it is complete and has cleared authority; speak only text. - Let
a new utterance during JARVIS's own speech stop the announcement
(`tts_helper.py`, `audio_routing.py`) and carry the turn's context into
the correction (`continued_conversation.py`). - Measure time-to-first-
audio per provider and tier; expose it in diagnostics.

**Acceptance tests** - First audio starts before the full answer
exists on a streaming-capable provider. - A tool call split across
deltas executes once, only after it is complete and authorized. - A
provider without streaming falls back to whole-answer mode. -
Interrupting mid-sentence stops playback within the configured bound
and the next turn sees the interrupted context. - Safety and grave
announcements cannot be cut off by casual speech. - Local Mind answers
are unaffected.

**Definition of done** - Median time-to-first-audio is measurably
lower than v9.284.1 on cloud and local providers. - Interruption works
on at least one supported satellite. - Scenario: conversational turn
with mid-sentence correction, journal-reconstructable.

### M14 --- Visual output surfaces

**Priority:** P1 · **Dependencies:** M13; M9 surfaces · **Closes gaps:**
2, 13

**Evidence** - No tool pushes visual content to a TV, tablet or the
HUD. - `kernel/surfaces.py` models HUD/panel/mobile surfaces with
single-output arbitration, but nothing feeds it visual content from a
conversation. - Video exists only as generic `media_player` control;
`play_music` covers Music Assistant audio.

**Work** - Add a `show_on_screen` tool: camera stream, agenda, weather,
energy, or a chart to a named screen or "here". - Back ends:
`media_player.play_media` for cameras, Browser Mod and Fully Kiosk when
present, a websocket event for the JARVIS panel/HUD. - Resolve "here"
from the requesting satellite's room. - Add video intents: pick content
and app on a TV (`media_player` source/app selection, Music Assistant
where it supports video). - Route every visual through the privacy
guard as a disclosure surface (camera feeds of private rooms, other
residents' agendas).

**Acceptance tests** - "Show the front door on the living room TV"
plays that stream on that device. - A restricted viewer cannot get
another resident's agenda or a private-room camera on a shared
screen. - Unknown or offline screens fail with a clear spoken reason. -
The same content is not pushed to two surfaces for one request.

**Definition of done** - Camera, agenda and one chart type display on
at least two back ends. - Scenario: voice request → screen output with
privacy check, journal-reconstructable.

### M15 --- Household utilities and upkeep

**Priority:** P1 · **Dependencies:** M12 · **Closes gaps:** 3, 6

**Evidence** - No `todo.*` support anywhere in the integration. -
Timers exist only as `schedule_followup` jobs; no satellite countdown,
no "how long is left". - `system_diagnostics` covers JARVIS's own
services; `observer.py` deliberately excludes battery sensors; nothing
reports pending `update.*` entities, long-unavailable devices or missed
backups.

**Work** - List tools over HA todo services: add, remove, read, check
off, per-list. - Timers: use HA's native satellite timers where the
device supports them, otherwise a small persistent timer store; named
timers, query, cancel. - Local Mind intents for both, so they work
offline. - Upkeep watch: low batteries (device class), devices
unavailable past a threshold, pending HA/add-on/device updates, last
backup age. - Surface upkeep in the briefing and through an
`upkeep_report` tool; never auto-install updates.

**Acceptance tests** - List and timer intents work with every LLM
provider down. - A named timer survives restart and fires once. - A
battery below threshold appears once in the briefing, not on every
state change. - Pending updates are reported, never applied. - A sensor
that goes unavailable is reported within the threshold.

**Definition of done** - Lists, timers and upkeep ship with tests and
Governance switches. - Scenario: offline timer through restart;
upkeep finding through briefing.

### M16 --- Communications beyond the room

**Priority:** P1 · **Dependencies:** M13; M3 privacy; M6 delegation ·
**Closes gaps:** 4, 5, 17

**Evidence** - `jarvis.camera_speak` sends one message to a camera
speaker (ships muted) and `listen_to_camera` transcribes a short
window, but there is no visitor dialogue and no agent tool for
either. - `read_email` is read-only by design; `send_notification`
reaches only the owner; nothing reads a phone-state sensor to announce
calls. - JARVIS replies in the speaker's language, but has no
interpreter mode. - An owner-configured SIP/VoIP transport is now
available on some installs (Home Assistant's VoIP integration or a SIP
trunk), giving a real two-way voice channel to place and answer calls;
JARVIS does not require it and must work fully without it.

**Work** - Visitor dialogue: a bounded listen-reply loop over the go2rtc
backchannel, started by the doorbell path or by the owner ("ask what
they need"). Owner can take over, dictate a reply, or have JARVIS take a
message. - Strangers get the restricted audience: no names, schedules
or presence disclosed. - Call announcer: companion-app phone-state
sensors announce "<caller> is calling" in the person's room, respecting
modes and sleep. - Outside messages: a `send_message` tool over owner-
configured notify services (SMS bridge, SMTP, Telegram, the Google Voice
integration). A contacts list with per-contact purpose grants. -
SIP/VoIP transport (optional, owner-configured): where a SIP trunk or
HA's VoIP integration is set up, JARVIS can place and answer real calls
--- outbound for the M17 escalation ladder and call-backs, inbound so a
caller reaches JARVIS when nobody answers --- and visitor dialogue and
interpreter mode can ride it. It is a disposable transport: optional,
default-off, with a **SIP settings section in the panel** (endpoint,
credentials, allowed callers and contacts, enable switch); JARVIS keeps
every other channel and works fully with no SIP configured. Contacts,
consent and journal stay inside the integration. - Interpreter mode for
a visitor or call, two languages, explicit start and stop.

**Acceptance tests** - A visitor asking "is anyone home?" learns
nothing about occupancy. - JARVIS never sends an outside message
without confirmation or a matching grant. - A grant for one contact and
purpose cannot be used for another. - Learning cannot create or widen a
grant. - Call announcements stay silent in sleep or quiet modes unless
the caller is flagged urgent by the owner. - Interpreter mode ends on
command and on timeout. - With no SIP transport configured, call and
outside-message features fall back to the other channels cleanly and
nothing errors.

**Definition of done** - Visitor dialogue, call announce, outside
messages and interpreter mode ship behind switches, with the SIP/VoIP
transport and its panel settings section optional and default-off. -
Scenarios: doorbell dialogue with privacy denial; confirmed outside
message.

### M17 --- Care and emergency reach

**Priority:** P1 · **Dependencies:** M16, M15, M8 hazard lifecycle ·
**Closes gaps:** 7, 8

**Evidence** - Unacknowledged smoke, CO, water or confirmed intrusion
alerts push only to household `notify.mobile_app_*` services
(`cognitive_core._notify_all_devices`); no outside contacts, no
repeat-until-answered. - `biometrics.py` is non-clinical by design and
raises no alarms; there is no inactivity-based check for someone home
alone.

**Work** - Escalation ladder in `hazard_situation.py` and
`intrusion.py`: household → named contacts → repeat, each step
time-bounded and journaled, delivered through M16's channel --- a real
SIP/VoIP call to the outside contact where the owner configured that
transport, otherwise notify or SMS. -
Optional wellness check: owner-defined rules such as "no movement
anywhere by 10 AM" or "bathroom occupied over 90 minutes", using
`presence.py` and `person_patterns.py` usual times. - Gentle spoken
check-in first; escalate to the ladder only if unanswered. - Clear
non-medical wording in settings and in every message. - A dead or
unavailable sensor is itself reported, so silence never reads as
safety.

**Acceptance tests** - An unacknowledged critical hazard reaches the
first outside contact within the configured time, with all LLM
providers down. - Acknowledgement at any step stops the ladder. - A
wellness rule fires once, checks in, and escalates only without an
answer. - Missing presence data reports "can't tell", never "all
fine". - Guests and away modes suppress wellness checks as
configured.

**Definition of done** - Ladder and wellness check ship off by default,
owner-enabled, with documentation that JARVIS is supplementary. -
Scenarios: hazard escalation through restart; wellness check with
unavailable sensor.

### M18 --- New perception inputs

**Priority:** P2 · **Dependencies:** M12 · **Closes gaps:** 10, 11, 21,
18 (stretch)

**Evidence** - Vision runs only on camera entities; there is no image
input in the panel chat or from the phone. - JARVIS has no network
view; its own `sentinel.py` is an entity monitor, not network
security. The owner's separate Sentinel add-on over AdGuard DNS logs
already produces network findings. - HA now exposes richer button and
remote triggers (button held, double/triple/quadruple press, a
*button-is-being-held* condition --- 2026.12) and camera `event.*`
entities (ONVIF line-crossing, person/vehicle --- 2026.12);
`automation_creator.py` emits plain `event` triggers but not these
button subtypes, and the observer never reads camera `event.*` as a
perception input. - No gesture input exists.

**Work** - Photo input: upload in the panel chat (`websocket.py`,
`frontend/jarvis-panel.js`) and a companion-app share path, routed to
the Vision role in `llm_provider.py`; images are private to the
requester and not retained past the turn unless saved. - Network
awareness: read Sentinel's findings (new device, unusual destination,
isolation actions) into awareness, briefing and a `network_status`
tool; JARVIS reports, Sentinel acts. - Rich inputs: teach
`automation_creator.py` the button-press/hold trigger subtypes and
device-trigger shapes, and let the observer read camera `event.*`
entities (line-crossing, person/vehicle) as a low-cost perception
signal alongside vision, de-duplicated against the vision narration. -
Gesture (stretch): research spike on a local pose model over one camera
stream; ship only if false triggers are near zero.

**Acceptance tests** - A photo question answers from the image and
the image is gone after the turn. - Another resident cannot retrieve a
photo someone else sent. - A new network device appears in the next
briefing once. - With Sentinel absent, the tool says so cleanly. - A
"double-press the bedside button" request emits the correct press
trigger, and a camera line-crossing event surfaces once in awareness
without duplicating the vision narration. - Gesture, if shipped, needs
a confirm for anything consequential.

**Definition of done** - Photo input, network awareness, and the rich
button/camera-event inputs ship. - Gesture has a written go/no-go from
the spike: see `docs/MCU_GAP18_GESTURE_GO_NO_GO.md` (verdict NO-GO on a
camera-pose engine; the only near-zero-false-trigger surface — near-field
touchless sensors — is already covered by the shipped `event.*` plumbing).

### M19 --- Machines beyond the house core

**Priority:** P2 · **Dependencies:** M12 · **Closes gaps:** 12, 14,
16

**Evidence** - `send_vacuum` is the only robot tool (and carries the
response-unwrap bug noted against #774); mowers run only through
generic control. - No printer awareness, though HA's OctoPrint and
Bambu integrations expose print state. - `driving_mode.py` routes
alerts to the car and `travel.py` computes drive times, but there is
no car status or prep tool.

**Work** - Robot fleet: vacuums and mowers as one capability class;
"when everyone leaves" runs, room targeting, stuck/bin-full/error
alerts, no overlap between robots in one area. - Workshop: print
progress, finish and failure alerts; on-demand camera check for a
failed print through `look_at_camera`. - Car: charge or fuel, lock
state, location, and pre-conditioning before a calendar departure
using `travel.py` lead time; pre-conditioning ships suggestion-first.

**Acceptance tests** - Robots never start while the target area is
occupied unless the owner says so. - Two robots are not sent to one
area at once. - A print failure flagged by camera reaches the owner
once. - Car pre-conditioning only runs inside owner bounds and is
journaled.

**Definition of done** - Each machine class has a tool, alerts and a
scenario.

### M20 --- Household what-if

**Priority:** P3 · **Dependencies:** M12; M11 research provenance ·
**Closes gap:** 15

**Evidence** - `energy_status` gives load advice; nothing estimates the
effect of a change ("drop the heat 3 degrees tonight") from the
house's own history.

**Work** - Estimate energy and comfort effects of thermostat, schedule
and load-shift changes from recorder history and weather. - Answer with
a range and the data behind it, using M11's claim typing (observation,
inference, prediction). - Offer to apply a change only through normal
authority.

**Acceptance tests** - Answers always carry a range and their data
window. - Too little history yields "not enough data", not a number. -
No change is applied from a what-if without a separate confirmed
action.

**Definition of done** - Thermostat and load-shift what-ifs ship with
back-tested error bounds.

### M21 --- AI Task provider (AI inside automations)

**Priority:** P2 · **Dependencies:** M12; M11 provenance · **Closes
gaps:** 19

**Evidence** - HA's AI Task platform (2025.8; `generate_image` 2025.10)
lets automations, scripts and the dashboard send one job to an AI
entity: `generate_data` (typed structured output), `ai_task.evaluate`
(a question about text or an attachment such as a camera snapshot), and
`generate_image`. - JARVIS registers no AI Task entity --- there is no
`ai_task` reference anywhere in the integration --- so a household that
wants AI inside an ordinary automation must add a second conversation
integration (OpenAI/Gemini/Ollama) beside JARVIS, splitting the house's
AI. That split is exactly what this project avoids.

**Work** - Register an `ai_task` entity backed by the existing provider
stack in `llm_provider.py`: `generate_data` and `evaluate` on the local
model first so they work offline; `generate_image` only when a cloud
image provider is configured. Local-first --- the data and evaluate
paths never require cloud. - Structured output: honour HA's `structure`
selector schema and return `.data`; reuse M11's claim typing so a
generated inference is labelled, not asserted as fact. - Attachments:
accept `media_content_id` attachments (camera snapshots via
`media-source://camera/...`) through the Vision role; an AI Task started
by an automation has no requester identity, so the M3 privacy guard
treats its audience as restricted (no private-room snapshot, no
resident disclosure). - The AI Task entity only generates data and
images; it holds no conversation and calls no actuator. Device changes
still go through the authority-gated agent tools --- no new direct
service calls. - Images follow HA's one-hour expiry and are not retained
in JARVIS beyond the task unless the owner saves them.

**Acceptance tests** - `generate_data` with a `structure` returns
schema-matching data with every cloud provider down. - `evaluate`
answers a yes/no about a camera snapshot; a private-room snapshot is
refused for a restricted or unknown audience. - `generate_image` works
only when an image provider is set and fails with a clear reason
otherwise, never blocking the offline data path. - An AI Task cannot
control a device even when its instructions ask it to.

**Definition of done** - AI Task entity ships with `generate_data`,
`evaluate` and cloud-optional `generate_image`, a Governance switch, and
tests. - Scenario in M23 (AI Task class).

### M22 --- Home administration by conversation

**Priority:** P3 · **Dependencies:** M12; M6 least-privilege root ·
**Closes gaps:** 20

**Evidence** - HA's administrator LLM tool set (2026.x) lets a
conversation agent change the Home Assistant configuration itself:
create and organise areas, floors and labels; rename, move, hide or
disable entities and devices; add integrations and helpers; change
energy and unit settings; read automations, scripts, scenes, blueprints
and traces; and read history via `recorder.get_history`. - JARVIS
operates the home but reads the area/device/entity registries only to
resolve targets (`agent.py`); it changes no configuration. This is the
highest-blast-radius gap here.

**Work** - Read tier, always available: report areas/labels/
integrations, read a trace, read `recorder.get_history`. Reads disclose
nothing beyond existing tools, so no new switch, but still
privacy-guarded per resident. - Write tier behind its own default-off
Governance switch that only the owner can enable (owner sign-off;
learning can never enable or widen it): create/rename areas, floors,
labels; move/rename/hide entities and devices; add a helper. Every
write goes through the authority-gated actuator seam as a new,
explicitly least-privilege root capability (M6), is confirmed before it
runs, and is journalled. - A dry-run summary is spoken or shown before
confirmation; a change is reversible or flagged irreversible first. -
Hard exclusions even with the switch on: no deleting entities, devices
or areas; no changing integration credentials; no disabling
safety-relevant entities (locks, alarm panels, hazard sensors); no
self-modifying JARVIS's own config entry or Governance switches.

**Acceptance tests** - With the write switch off, JARVIS reports the
configuration but refuses every change. - With it on, a rename runs only
after confirmation and is journalled; the same request without
confirmation does nothing. - A request to delete, to touch a safety
entity, or to change a credential is refused regardless of the switch. -
Learning cannot turn the write switch on or widen what it allows.

**Definition of done** - Read tier and owner-gated, confirmed write tier
ship with the exclusions above and tests. - Scenario in M23
(Administration class).

### M23 --- MCU-GCR-002 certification

*(Formerly M21, renumbered when M21 and M22 were added so this gate
still verifies every milestone before it.)*

**Priority:** final gate · **Dependencies:** M13--M22

**Work** - Extend `kernel/certification.py` with scenario classes for
every milestone above. - Re-run all M12 scenario classes to prove no
regression. - Soak test streaming, screens, outside messages and the
escalation ladder. - Publish passed/failed/skipped evidence.

**New scenario classes**

  -----------------------------------------------------------------------
  Class                  Acceptance condition
  ---------------------- ------------------------------------------------
  Reflex                 Streamed answer; interrupted and corrected; no
                         early action

  Visual output          Voice → screen; privacy-checked; single surface

  Utilities offline      List and timer with every provider down;
                         survives restart

  Upkeep                 Dead battery / offline device → one briefing item

  Visitor                Doorbell dialogue; no occupancy disclosed

  Outside message        Confirmed or granted only; wrong grant refused

  Emergency reach        Unacknowledged hazard → outside contact; ack stops
                         ladder

  Wellness               Rule → check-in → escalate; unavailable sensor
                         reported

  Photo input            Image answered, not retained, not cross-resident

  Machines               Robot, printer and car actions inside bounds;
                         journaled

  What-if                Range with data window; no silent apply

  AI Task                Structured data offline; evaluate privacy-checked;
                         no device control from a task

  Administration         Read allowed; write only owner-enabled, confirmed
                         and journalled; exclusions refused

  Rich inputs            Button press/hold trigger emitted; camera event
                         surfaces once
  -----------------------------------------------------------------------

**Definition of done** - Every new class and every M12 class passes on
supported HAOS deployment(s). - CI blocks regressions below certified
stages. - Owner approves the certification report.

## 6. Cross-cutting requirements

MCU-GCR-001 §6 applies unchanged (event-loop hygiene, observability,
failure semantics, documentation discipline). In addition:

-   **Latency budget:** every M13--M22 feature states its
    time-to-first-response and is measured in diagnostics.
-   **AI Task local-first:** the AI Task data and evaluate paths run on
    the local model and never hard-depend on cloud; image generation is
    a cloud-optional extra.
-   **Administration safety:** every configuration write is owner-gated,
    confirmed, journalled and reversible-or-flagged, with deletes,
    credentials and safety entities excluded; the owner's sign-off is
    required to enable the write switch.
-   **Contacts and consent:** one contacts store with per-contact,
    per-purpose grants, revocable from the panel and journaled.
-   **Outside transport:** every outbound channel has timeout, retry
    and "couldn't deliver" behaviour that is spoken back to the owner.
    SIP/VoIP is one such channel; it is optional and owner-configured
    (panel SIP settings section), and JARVIS never hard-depends on it.
-   **i18n:** new spoken and panel strings land in all 20 panel
    languages (issue #334 shows the cost of skipping this).

## 7. After M23 --- ongoing work (not milestones)

M13--M23 each have a definite end, and M23 certifies them. What follows
has no finish line and is **not a numbered milestone** --- M23 does not
gate or certify it. It is the standing work that keeps a certified
JARVIS good, over and above bug fixes and user requests. (Embodiment ---
a body, holograms, open-ended invention, agency far beyond the home ---
stays out of reach and out of scope, as §2 and `docs/MCU_FIDELITY.md`
state.) Three strands:

1.  **Track Home Assistant.** Each HA release adds abilities and retires
    others; M21 and M22 came straight from HA's 2025--2026 releases.
    Review every release against this roadmap and the integration: fold
    a genuinely new household ability in as work, port any breaking
    change, and record a one-line verdict per release --- no inflation
    PRs.

2.  **Harden daily use --- the focus.** Much of M8--M23 ships behind
    default-off switches and is unproven in a real home. The
    highest-leverage work after M23 is turning those on in the owner's
    house and tuning them: latency (time-to-first-audio, turn
    deadlines), false alerts (package, intrusion, unrecognized-person,
    wellness), and when JARVIS should speak versus stay quiet (ambient
    TV and quiet-hours gating, proactivity thresholds). Measured from
    diagnostics, changed one lever at a time, with the owner's sign-off
    for any enforce or safety switch. This lifts the felt product more
    than new capability does.

3.  **Adopt better local models.** A stronger local model (reasoning or
    vision) can raise quality at constant cost, but each is verified
    before it becomes a default --- turn latency, truncation, VRAM
    residency, false-alert rates, and the recognition and vision
    quality the safety-adjacent features depend on --- the way the
    `qwen4-ha-vision` switch was validated. Local-first stays the
    baseline; cloud remains an optional accelerator.

Strand 2 is the focus after M23; strands 1 and 3 run continuously
alongside it.

## 8. Final position

M0--M12 builds and certifies the mind. MCU-GCR-002 gives it the
everyday reach the films take for granted: it answers as you speak,
puts things on the right screen, runs the lists and timers, talks to
the door and the outside world on your terms, watches over the house
and the people in it, and runs the machines around it. It also lets the
rest of the house use it as its one AI (AI Task) instead of bolting on a
second, and --- only when the owner turns it on --- tidies the Home
Assistant setup itself by voice. The body and the holograms stay out of
scope, honestly.
