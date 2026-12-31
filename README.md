<div align="center">

# JARVIS AI Assistant

### *Just A Rather Very Intelligent System*

An autonomous AI butler for Home Assistant — voice, vision, and a reasoning core that learns your home and watches over it.

<img src="docs/media/residence-3d.png" alt="JARVIS HUD Residence view: a live 3D model of the house with occupied rooms glowing" width="100%">

[![HACS Integration](https://img.shields.io/badge/HACS-Integration-41BDF5?logo=home-assistant&logoColor=white)](https://github.com/sam3gp8/jarvis-aio)
[![Release](https://img.shields.io/github/v/release/sam3gp8/jarvis-aio?color=00d9ff)](https://github.com/sam3gp8/jarvis-aio/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-support-FFDD00?logo=buymeacoffee&logoColor=black)](https://www.buymeacoffee.com/sam3gp8)

</div>

---

It installs as a Home Assistant **custom integration** via HACS and runs entirely inside HA — no separate container, and no cloud account required to start. Its guiding principle is **suggest, don't act**: JARVIS starts conservative, surfaces what it notices, and widens its own autonomy only as you allow.

## Quick start (5 minutes, no cameras required)

JARVIS looks elaborate, but the floor is low — you can be talking to it in five minutes with nothing but Home Assistant and one configured LLM provider. Cameras, voice hardware, and local GPU inference are all **optional** upgrades you add later.

1. **Install via HACS** — search for "JARVIS AI Assistant" in HACS ([or use the badge below](#installation)), install it, restart Home Assistant.
2. **Add the integration** — *Settings → Devices & Services → Add Integration → JARVIS*. Choose one or more providers in the setup menu, enter and validate each provider's key or endpoint, then choose the Main Agent provider and model. You can use [Groq](https://console.groq.com) (free tier, generous), OpenAI, Anthropic, Gemini, a custom OpenAI-compatible endpoint, or local Ollama.
3. **That's it.** JARVIS registers its conversation agent and appears in your sidebar. Ask it about your home, your calendar, or the outside world.

Everything past this point — vision, doorbell analysis, the Iron Man HUD's live floor plan, proactive safety — layers on top as you connect cameras and voice. Nothing below is required to start. Jump to [Installation](#installation) for the full walkthrough.

## What it does

**Voice & conversation.** A pluggable LLM brain (Groq, OpenAI, Anthropic, Gemini, a custom OpenAI-compatible endpoint, or a local Ollama server) drives natural conversation through the Home Assistant voice pipeline, answered in a custom Piper TTS voice. Works with ESP32-S3 satellites, Wyoming, and Google speakers. JARVIS knows which room you're speaking from, so "turn on the lights" means *these* lights. Switch on **streaming replies** and it starts talking before the whole answer is written; switch on **barge-in** and you can cut it off mid-sentence to correct it.

**Web research & schedule awareness.** Ask about the outside world — current events, facts, "what's the latest on…" — and JARVIS looks it up (DuckDuckGo out of the box, no key; or a self-hosted SearXNG). It reads your `calendar.*` entities too, surfacing upcoming events and flagging conflicts — overlaps and tight back-to-back transitions.

**Answers from your own paperwork.** Drop appliance manuals and receipts (PDF, `.txt`, `.md`) into `/config/jarvis/documents`, then ask "what's the filter size for the furnace?" or "when did we buy the dishwasher?" — JARVIS answers from your documents and cites the source. Keyword retrieval out of the box; with Ollama, flip on **semantic search** for meaning-based matching, with nothing extra to install.

**Everyday help.** Add to your shopping and to-do lists, run named kitchen timers that survive a restart, and play music in the room you're in. JARVIS also keeps an eye on **home upkeep** (low batteries, devices gone quiet, pending updates, a stale backup) and brings it up in your briefing instead of nagging. Share a photo in the chat and ask about it: the picture is used for that one answer and never stored.

**Beyond the room.** JARVIS can push a live camera, your agenda, weather, or a dashboard onto a wall-mounted Kiosk tablet or TV (`show_on_screen`), announce who's calling, text you and answer your texts, place a phone call, take a message from a visitor at the door without revealing who is home, and interpret between two languages. These are **off until you turn them on**, except that texting someone on request works as soon as Google Voice is connected.

**Robots, workshop & car.** It won't send a robot vacuum into a room that looks occupied, speaks up when a 3D print finishes or fails, and can tell you whether the car is locked and charged. Flip on **Driving Mode** and JARVIS auto-detects **Android Auto** and **iPhone CarPlay** sensors, routing leave-now alerts, briefings, and security notices to the car/phone (with Android Auto cards and iOS `time-sensitive` hints) while optionally silencing home speakers for routed alerts.

**"What if?"** Ask "what if I drop the heat 3 degrees tonight?" or "what if I run the dishwasher at 2am?" and JARVIS estimates the effect from your home's own history. You get a range, or a plain "not enough data", and it changes nothing until you say so.

**Runs the house *and* its setup.** Ask how your home is organised or which integrations are failing. With a switch that's off until a Home Assistant administrator enables it, JARVIS can also reorganise it by conversation, reading each change back to you first. [How that's kept safe →](#home-administration-by-conversation)

**One AI for your automations too.** JARVIS can act as a Home Assistant **AI Task** entity, so an automation can ask it for structured data or a yes/no answer about a snapshot, using the same model as your voice assistant.

**The JARVIS voice.** Modelled on Stark's JARVIS: dry, precise, unflappable, quietly witty — and strictly situational about it. The wit is a scalpel, not a hammer, and it goes silent the instant something is wrong. JARVIS does not quip during a smoke alarm. A **banter level** setting (plain / dry / full) tunes how much character surfaces, and urgent and grave events always speak plainly regardless.

**Vision & cameras.** Automatic doorbell-press analysis with a two-pass live-clip / recorded-event approach, package and mail detection on porch cameras (announced within seconds of courier motion or a mailbox sensor opening), **HD / SD live stream switching** per camera (keep HD on desktop/tablet, drop to SD on mobile — remembered per browser without degrading JARVIS's own vision), and silent visitor learning that quietly builds a picture of who comes and goes — all powered by vision models reasoning over Nest and Frigate feeds.

**The Cognitive Core.** A reasoning loop that classifies every household event by urgency and decides whether it's worth your attention. It grounds decisions in your home's actual history ("the kitchen light at 7am is routine; the basement window has never opened before"), escalates security-relevant events when you're away, supports **one-tap Yes/No phone prompts** (opt-in) for confirmations and proactive offers (like stale lights or eco HVAC), and proposes automations from patterns it observes.

**The Local Mind.** When a cloud provider is unreachable, JARVIS falls back to a deterministic, heuristic event-triage and phrasing layer (`local_mind.py`) so routine alerts, safety monitoring, and basic event decisions keep working offline — without claiming parity with full cloud reasoning, multi-step planning, or open-ended research (see [Offline capability contract](#offline-capability-contract)).

**Safety & security.** Proactive monitoring for freezing pipes, smoke/CO/water, unauthorized entry, and nighttime lockdown — occupancy-gated so enforcement only happens when it should. Scheduled and proactive briefings pass through deterministic grounding guards that scrub invented actions and false "all secure" claims when a door is open. Two opt-in extras: **emergency escalation**, which contacts people you choose, repeatedly, when no one acknowledges an alert, and a gentle **wellness check** when a daily routine quietly breaks.

**An Iron Man HUD & Wall-Tablet Kiosk.** A dark-cyan glassmorphism control panel with a live isometric 3D house, per-room occupancy glow, radial telemetry gauges, an event feed, a doorbell-training view, and surfaced automation suggestions — plus a dedicated full-screen **Kiosk mode** (`/jarvis-kiosk`) built for wall-mounted tablets with a rotatable 3D home and animated weather. [Get your own house in 3D →](#your-house-in-3d) · [Wall-tablet Kiosk mode →](#wall-tablet-kiosk-mode)

<div align="center">
<table border="0">
<tr>
<td width="30%"><img src="docs/media/activity-feed.png" alt="Activity feed: each home event marked flagged for reasoning or not worth considering" width="100%"></td>
<td width="70%"><img src="docs/media/areas.png" alt="Areas grid: per-room sensors, occupancy, temperature and humidity" width="100%"></td>
</tr>
<tr>
<td align="center"><em>The Cognitive Core triages every event: routine ones stay silent, unusual ones get a closer look.</em></td>
<td align="center"><em>Every room at a glance: sensors, live occupancy, temperature and humidity.</em></td>
</tr>
</table>

<sub>Screenshots from a live install. The dashboard runs in your browser inside Home Assistant.</sub>
</div>

## Your house in 3D

The **Residence** tab draws a live 3D model of your home and lights up the rooms that are occupied, using the presence, motion and mmWave sensors JARVIS already watches. There are three ways to set it up, from quickest to most exact:

1. **Pick a home style.** On the Residence tab, choose the closest match: Cape Cod, Colonial, Dutch Colonial, Ranch, Two-Story, Craftsman, Modern, Townhouse, Apartment or Cabin.
2. **Draw your rooms.** In **Settings → Home → Floor Plan Editor**, use **+ Add Room** for each room. You can import a photo or scan of your floor plan as a background (**Import BG**) and trace over it, and add outdoor zones and your property line.
3. **Import from SweetHome3D.** If you already have your home drawn in [SweetHome3D](https://www.sweethome3d.com/), the converter in `scripts/` turns it into a JARVIS floor plan, keeping exact room shapes and floors. See [Importing a floor plan](docs/floor-plan-import.md).

To line your plan up with the real building, the editor has an optional **satellite background** (Esri imagery, off by default). It's a visual aid only.

Name each room after its Home Assistant **area** so occupancy lights up the right room. The plan isn't just for show: JARVIS uses which rooms connect to each other to follow a likely route inward when it investigates a possible intrusion.

## Wall-tablet Kiosk mode

Have a wall-mounted iPad, Fire HD, Galaxy Tab, or other browser-capable wall tablet? Point it at **`/jarvis-kiosk`** (or tap the **KIOSK** pill in the main panel masthead) for a dedicated, zero-scroll ambient screen designed to live on your wall 24/7. The route stays hidden from Home Assistant's sidebar so wall tablets stay uncluttered.

<div align="center">
<img src="docs/media/kiosk-ambient.png" alt="JARVIS Kiosk UI preview showing clock, animated snow weather, rotatable 3D residence hero, live camera tile, recent activity, and quick-action dock on a single screen" width="100%">

<em>Ambient single-screen preview: every tile fits at a glance with zero scrolling across landscape and portrait tablets.</em>
</div>

- **Fits any tablet or orientation on one screen.** Container-query layouts adapt automatically across landscape (`16:10`, `16:9`, `4:3`, `21:9`, `1024×600`) and portrait (`3:4`, `10:16`, `9:16`) wall mounts — no vertical scrolling, no cut-off cards.
- **Rotatable 3D Residence hero.** Reuses your saved 3D floor plan with drag-to-orbit rotation, two-finger pinch / wheel zoom, storey filter tabs (`All`, `2F`, `1F`, `Bsmt`, `Attic`), Roof / Camera-cones / Auto-Orbit / Reset controls, live presence chips, perimeter status, and tap-a-lamp room light popovers.
- **Live animated weather.** Maps your Home Assistant `weather.*` entity onto 8 subtle atmospheric animations (snow, rain, thunderstorm, clear night, sunny corona, drifting clouds, fog, wind ribbons) with an indoor climate chip and automatic `prefers-reduced-motion` support.
- **Live camera tile & room-scoped screen pushes.** Honors your `camera_streams` (first/default or saved pick) and `camera_overrides` with automatic MJPEG → still → snapshot fallback; tap the camera tile anytime to expand full-bleed. With **Show on screen** (`visual_output`, off by default) enabled, append **`?area=kitchen`** (matching your HA area name or ID) so when JARVIS sends a camera, agenda, or dashboard via `show_on_screen`, only that room's tablet takes over with a countdown, `+60s`, and `BACK TO HOME`.
- **Tap to Talk & safe quick actions.** Tap **TAP TO TALK** to speak directly via Web Speech on HTTPS — or use quick-prompt chips and text input on plain-HTTP LAN tablets — routed straight through JARVIS's conversation agent. **Lockdown** and **All lights off** carry a 2-tap 4-second confirmation guard alongside **Good night** and **Away mode** (Lockdown and Away mode require a Home Assistant admin account).

<div align="center">
<table border="0">
<tr>
<td width="50%"><img src="docs/media/kiosk-push.png" alt="JARVIS Kiosk full-bleed push takeover preview with camera feed, countdown, +60s, Unlock door, and BACK TO HOME" width="100%"></td>
<td width="50%"><img src="docs/media/kiosk-talk.png" alt="JARVIS Kiosk Tap to Talk overlay preview with glowing voice orb, JARVIS reply, quick prompt chips, and LAN text input" width="100%"></td>
</tr>
<tr>
<td align="center"><em>Full-bleed takeover: camera or dashboard views pushed via <code>show_on_screen</code> (or tapped from the camera tile) with auto-return countdown and quick controls.</em></td>
<td align="center"><em>Tap to Talk: live browser voice over HTTPS with instant quick-prompt chips and LAN text fallback.</em></td>
</tr>
</table>

<sub>UI previews of the Kiosk surface; live views adapt to your home's floor plan, cameras, and Home Assistant sensors. Works in Fully Kiosk Browser, the Home Assistant Companion App, or any modern tablet browser — tap the <strong>JARVIS</strong> wordmark anytime to return to the full Command Center.</sub>
</div>

## FAQ

**What is JARVIS, in one sentence?**
An AI assistant for Home Assistant that you can talk to, and that also watches your home on its own, decides what's worth telling you, and suggests automations from what it learns. It installs from HACS as a custom integration.

**How is it different from Home Assistant's built-in Assist or the OpenAI / Google Generative AI conversation integrations?**
Those answer when you speak to them. JARVIS does that too, since it plugs into the same Assist voice pipeline as its conversation agent. It also runs in the background:
- The Cognitive Core classifies every home event by urgency and speaks up only when something matters.
- It remembers facts and per-person routines, and proposes automations from patterns it sees.
- It analyzes doorbell and porch cameras.
- It ships its own HUD dashboard.
- It keeps making decisions offline through the Local Mind.

**Does it work with Ollama or other local models? Can it run fully offline?**
Yes. Choose Ollama (or any OpenAI-compatible endpoint) as the provider and point it at your server, for example `http://gpu-server:11434/v1`. No API key or cloud account is needed. With a local model for every role, none of your conversations or camera images go to an AI provider. (Features that look things up, such as web research or weather alerts, still need the internet.) If a cloud provider becomes unreachable, the offline Local Mind takes over event decisions, so alerts and judgment keep working.

**Which AI providers does it support? Is there a free option?**
Groq, OpenAI, Anthropic, Gemini, Ollama, and any custom OpenAI-compatible endpoint. You can use a different provider for each role (conversation, classifier, reasoning, vision). [Groq](https://console.groq.com)'s free tier is the recommended starting point, and Ollama costs nothing if you have the hardware.

**Do I need cameras, voice hardware, or a GPU?**
No. You need Home Assistant 2024.10+ with HACS and one LLM provider, and you can be talking to it in about five minutes. Cameras (Frigate recommended, Nest supported), ESP32-S3 voice satellites, and a local GPU are all optional upgrades.

**Will it take actions on its own?**
Not at first. By default JARVIS offers, and you decide. Only after you've accepted the same kind of offer three times does it start doing that one thing on its own. It still logs the action, and you can revoke that trust at any time. Sensitive actions such as unlocking can require voice confirmation, and changing your Home Assistant setup is off until an administrator enables it.

**How close is this to the JARVIS from the movies?**
An honest answer, by part:
- **The mind is the real work — but it isn't finished.** JARVIS isn't if-this-then-that; it runs an agentic loop over a decision kernel (world model → situations → authority → plan → verify). That architecture genuinely exists, but it isn't yet the whole operating system. By the project's own tracked metric, **73.0% of the 58 kernel cells that *can* be wired are** — the headline, measured only over the paths a contract can actually apply to (the ~80% goal). Of those 58 applicable cells, **60.3% (35) are fully authoritative**, **19.0% (11) are at parity**, and **0% are observe-only shadow** (shadow earns 0 credit in the honest headline); counted across the *full* **105-cell** grid (including the 47 cells that are N/A by design), it is **40.3%**. Note that *reference* adoption (a module importing a kernel primitive, tracked in [`KERNEL_ADOPTION.md`](KERNEL_ADOPTION.md)) reads higher than true behavioural coverage, and several `enforce`-declared seams still default OFF until owner-enabled — see [`KERNEL_COVERAGE.md`](KERNEL_COVERAGE.md) and [`docs/M0_BASELINE_REPORT.md`](docs/M0_BASELINE_REPORT.md) for the exact denominators, defaults, and live callers. And the ceiling is real — it's an LLM reasoning over *your home's* state, not something that invents new physics.
- **The body is deliberately bounded.** JARVIS senses and acts entirely through Home Assistant, by design. It has "eyes" (cameras), "senses" (sensors) and "hands" (anything HA can control, robot vacuums included) — but no body of its own and no ubiquity, and that's the point of being an integration rather than a platform.
- **The persona is there; the reflexes are arriving.** It has a voice, a personality, and banter. It can now stream a reply as it's written and be interrupted mid-sentence, though both are opt-in and how quick it feels still depends on your model and hardware. What remains is today's LLM latency, which the design chips at (tiered routing so the big model isn't in every loop, local-first, anticipating before you ask), plus a safety boundary kept on purpose (consequential actions hold for a human — see *"Will it take actions on its own?"* above).
- **It hasn't passed its own final exam yet.** The project defines 14 scenarios JARVIS must handle end to end before it's called finished (a project milestone, not a safety certification). That isn't signed off: that takes a multi-day run on real hardware, and automated tests can't stand in for it. See [`docs/M12_CERTIFICATION_READINESS.md`](docs/M12_CERTIFICATION_READINESS.md).

Short version: a sophisticated, layered autonomous kernel with a high-fidelity persona — **strong mind, real voice, deliberately HA-bounded body — where the frontier is reflex speed, not intelligence.**

**Where does my data go?**
It stays in your Home Assistant instance under `/config/jarvis/`. There is no JARVIS cloud and no telemetry. What goes out is what a feature needs to work: requests to the LLM and vision providers you configure (none if those are local), and lookups such as web search, weather alerts and travel times. See [Privacy & your data](#privacy--your-data).

**What languages does it speak?**
It follows your Home Assistant language, and it replies in the language you spoke to it in. The panel is translated into 22 language variants and the setup dialogs into 20; see [Languages](#languages).

**How do I install it?**
Open HACS, search for **JARVIS AI Assistant**, install it, and restart Home Assistant. Then add it under *Settings → Devices & Services*. Full steps are in [Installation](#installation).

## Full capability reference

Everything JARVIS can do today, by domain. In conversation these surface as
tools the agent invokes on its own; most also have a panel control.

**Conversation & delegation**
- Natural voice/text conversation through the Home Assistant pipeline, in the MCU-JARVIS persona with a tunable banter level.
- **Streaming replies** and **barge-in** (both off by default; streaming needs Home Assistant 2025.7+). Casual speech never cuts off a safety announcement.
- **Photo input** — attach a picture in the panel's chat and ask about it. Held only for that answer; never written to disk.
- **Interpreter mode** (`start_interpreter`, `stop_interpreter`) — translates each spoken turn between two languages until you stop it or it times out. Off by default.
- **Ephemeral sub-agents** (`delegate_task`) — for a complex, self-contained slice of a request, JARVIS spins up a focused in-process sub-agent with a minimal objective, a curated read-only tool subset, and a small turn budget, then folds the result back. Sub-agents can't actuate or recurse; depth is capped. On a single-GPU host they run serially, so the win is a tight focused context, not parallelism.

**Devices, scenes & home state**
- Control one device or many at once, run scenes and scripts, and execute multi-step plans (`control_device`, `bulk_control`, `press_button`, `run_scene_or_script`, `execute_plan`). "The lights" means the room you're in; "all the lights" means the house.
- Query live state, search entities, list a room's devices, and summarize the whole home (`get_entity_state`, `search_entities`, `get_area_devices`, `get_home_summary`).
- Read Home Assistant's recorded history and logbook — "what happened while I was out" (`activity_history`).
- Play a song, artist, playlist or station through Music Assistant, in the room you asked from (`play_music`).
- **Show it on a screen** (`show_on_screen`) — a camera, agenda, weather, energy or chart on a TV or tablet. A private-room camera, or a named person's agenda, is refused if someone JARVIS knows is in the room shouldn't see it. Off by default.

<a id="home-administration-by-conversation"></a>
**Home administration by conversation**
- **Ask about the setup** (`admin_report`) — areas with their floors, labels and device counts, and installed integrations with their state. Always read-only, and it never exposes a credential.
- **Change the setup** (`administer_home`) — create or rename an area or floor, create a label, hide or un-hide an entity. **Off by default, and only a Home Assistant administrator can enable it**; nothing JARVIS learns can switch it on or widen it. JARVIS asks before each change and only your own "yes" as the next message carries it out; the model can't approve it for you. Completed changes are logged.
- **Never, even when it's on:** delete an entity, device, area or floor; touch an integration's credentials; hide a lock, alarm panel, or smoke/CO/gas/leak sensor; or change JARVIS's own configuration.

**Household & upkeep**
- To-do and shopping lists on any `todo.*` entity (`manage_list`), and countdown timers that survive a restart (`manage_timer`). Adding to a list, reading one, and timers all work offline.
- Low batteries, long-offline devices, pending updates and a stale backup (`upkeep_report`) — in your briefing or on request. JARVIS never installs an update itself.
- **What-if estimates** (`what_if`) for a thermostat change or moving an appliance to another time, checked against your own history where there's enough of it.
- When people usually leave and get home (`usual_times`), and where a camera last saw something (`where_last_seen`).

**Robots, workshop, car & network**
- Send a robot vacuum to a room (`send_vacuum`), with a guard against occupied rooms and overlapping robots. Optional alerts when a robot is stuck, and an offer to clean once everyone has left.
- 3D-printer progress on request (`workshop_status`), with optional finish, failure and pause alerts and a camera look at the print bed.
- Car charge or fuel, range, locks and location (`car_status`) — read-only. Optionally offers to warm or cool the cabin before you leave.
- What your existing network monitor has found (`network_status`) — JARVIS reports, your monitor acts. Off by default.

**Schedule & communications**
- Read household `calendar.*` entities, look up and add events, and flag overlaps and tight back-to-back transitions (`calendar_agenda`, `calendar_lookup`, `calendar_create_event`).
- Pass a message on the speakers (`relay_message`), hold one until someone is next seen (`notify_when_seen`), or push to your phone (`send_notification`).
- **Texts and calls** (`send_text`, `place_call`) — by voice or from the **Call & Text** panel, through a service you connect (such as the [Google Voice integration](https://github.com/sam3gp8/google-voice-ha), or your own SIP/VoIP setup for calls). JARVIS only texts you, numbers you've entered, or a saved contact, and needs your own "yes" before it calls any other number or creates an automation that calls or texts. A calling script you expose to Home Assistant's voice assistants isn't covered by that, so expose one only if you trust it with any number. Common emergency numbers (such as 911, 999 and 112) are blocked for calls. Texts it answers get read-only tools, so nobody can control your home by SMS. Calling, alerts by text, answering texts, and reaching out **on its own initiative** are each off by default.
- **Incoming-call announcements** that stay quiet while the house sleeps, unless the caller is on your urgent list. Off by default.
- **Visitor dialogue** (`talk_to_visitor`) — greets someone at the door, takes a message, and in its own replies never says who is home or whether anyone is. (Words you dictate are spoken as given.) Off by default.
- **Read-only email** (`read_email`) — check the inbox over IMAP, read-only by construction (opens with EXAMINE, fetches with BODY.PEEK, never marks/moves/deletes); fetched mail is sanitized and treated as untrusted. The password lives in `secrets.yaml`.
- **Actionable Yes/No phone pushes** (`confirm_push_actions`) — approve or dismiss JARVIS confirmation requests and proactive offers (stale lights, dark-room lights, eco HVAC) with one tap on your phone's lock screen; revalidates live state before executing proactive offers. Off by default.
- Scheduled morning/evening **briefings** — weather, calendar, overnight events, energy, and active hazards, occupancy-gated and protected by deterministic grounding guards that scrub invented actions and false "all secure" claims when a door is open.

**Web & your documents**
- Look up the outside world (`web_research`) — DuckDuckGo out of the box, or a self-hosted SearXNG.
- Answer from your own manuals and receipts (`search_documents`, `ingest_documents`) — keyword out of the box, or Ollama-embedded semantic search.

**Cameras & vision**
- Look at a camera on demand and describe it (`look_at_camera`), or listen to one for a few seconds (`listen_to_camera`); report who's recognized at the door (`who_do_you_see`).
- **HD / SD live stream selector** (`camera_streams`) — declare main/sub-stream sources per camera in **Settings → Cameras → HD/SD stream sources** to get live quality chips in Camera Watch (and Kiosk mode automatically honors your chosen or default stream; remembered per browser; JARVIS's own vision always keeps using the primary/override feed).
- Optionally note what your cameras detect on their own (person, vehicle, doorbell) without spending a model call.
- Automatic doorbell-press analysis, package/mail detection, floor-plan sighting attribution, and silent visitor learning over Nest and Frigate feeds.

**Awareness, diagnostics & energy**
- Report the cognitive core's state, connectivity, and a full self-diagnostic (`cognitive_status`, `connectivity_status`, `system_diagnostics`); reason about the root cause of a fault (`root_cause`).
- Whole-home energy: current draw, peak awareness, and load advice with tunable agency (`energy_status`).

**Weather & hazards**
- Local forecast (`weather_forecast`) and a live multi-hazard report — nearby earthquakes (USGS), severe weather (NWS), and disasters (NASA EONET) (`hazard_report`).

**Safety & security**
- Proactive monitoring for freezing pipes, smoke/CO/water, unauthorized entry, and nighttime lockdown — occupancy-gated so enforcement only happens when it should.
- Confirm or dismiss intrusion events and acknowledge alerts by voice (`dismiss_intrusion`, `acknowledge_alert`); optional voice-confirmation before sensitive actions like unlocking.
- **Security-posture audit** (`security_audit`) — ask "is my setup secure?" and JARVIS reports what's exposed or unguarded: remote access served over plain `http://`, sensitive actions (unlock / disarm / open a garage/gate/door) that voice can trigger *without* confirmation, security entities reachable by the agent, and long-lived access tokens. Read-only — it scans nothing on the network and changes nothing; findings come back ordered most-serious first.
- **Driving mode** — when your phone is connected to the car (Android Auto, iPhone CarPlay, or a custom driving sensor), route selected proactive alerts (departure/leave-now reminders, briefings, security & hazard alerts) to the car/phone (Android Auto `car_ui` cards + iOS `time-sensitive` push hints) instead of speaking them to an empty house, and optionally silence home speakers while driving. Auto-detects Android Auto (`*android_auto*`) and CarPlay (`*carplay*` / `*car_play*`) sensors; off until enabled.
- **Emergency escalation** — when a confirmed intrusion, smoke, CO, gas or water alert goes unacknowledged, JARVIS calls, texts or pushes the contacts you choose, round after round, until someone acknowledges or your maximum is reached. No model needed, and it survives a restart. It isn't a way to reach emergency services, so don't add one as a contact. Off by default.
- **Wellness check** — if no one has moved by a time you set, or a room stays occupied too long, JARVIS asks gently whether you're all right and contacts others only if no one answers and emergency escalation is on. Off by default.

> **Safety boundary — please read.** JARVIS's intrusion, hazard, freeze and sensor handling is best-effort *awareness and notification* layered over Home Assistant. It is **not** a certified life-safety or monitored-alarm system and must not replace one: keep your certified smoke, CO and water-leak detectors, and a professionally monitored security/alarm system if you rely on one. JARVIS raises a *critical sensor-event notification* when a smoke/CO/leak sensor fires, and escalation and wellness checks are supplementary: they are not a medical device or a monitored alarm, and they are **not a way to reach emergency services**. In an emergency, call for help yourself. Any of this can be degraded by a sensor, network or provider failure.

**Modes, memory, goals & suggestions**
- Set operational modes, including custom ones (`set_mode`), and tune how much JARVIS acts on its own (`manage_autonomy`).
- Remember facts you tell it (`remember`); open and track standing goals (`create_goal`, `update_goal`, `manage_goals`) and schedule follow-ups (`schedule_followup`, `manage_followups`).
- Review, approve, or dismiss the automations it proposes from observed patterns (`review_suggestions`, `approve_suggestion`, `dismiss_suggestion`). Suggestions are only offered when they carry a real action (lights, locks, covers, climate, announcements), including occupancy-aware "if this, then that" rules such as lights that stay on until a room is empty or turn on/off as ambient lux crosses a level. Garage-door confirmation suggestions are opt-in under **Settings**.
- **Author an automation from plain language** (`create_automation`) — "turn the porch light on at sunset" becomes a real Home Assistant automation. Every entity and service it references is checked against your actual home *before* it's installed; a made-up or misspelled name is refused with the closest real one rather than quietly creating an automation that never fires. It understands button and remote gestures too (double-press, hold).
- Mute a noisy entity from awareness, or force it back in (`ignore_entity`, `unignore_entity`); read opt-in wearable/wellbeing context (`wellbeing_context`).

**For your own automations**
- **AI Task entity** — use JARVIS from `ai_task.generate_data` for structured output or a question about text or a camera snapshot. It can't control devices, and it refuses snapshots of private rooms. It can also generate images with an OpenAI or Gemini key, once you set an image provider. Off by default.

**Resilience & privacy**
- The **Local Mind** keeps JARVIS useful with no internet — common intents, home-state queries, device/scene/mode control, and event decisions + phrasing all run locally. It is **not** a full offline brain: complex conversation, general reasoning, multi-step planning, camera scene-analysis and web research still escalate to the providers you configure and are degraded or unavailable when those are down. See the [offline capability contract](#offline-capability-contract).
- All LLM credentials live in Home Assistant's `secrets.yaml`, never in plaintext panel config; any existing plaintext keys are relocated automatically and safely (verify-before-strip) on upgrade.
- A single config resolver makes the panel the one source of truth for which model every part of JARVIS runs; provider credentials remain exclusively in Home Assistant's `secrets.yaml`.

### Offline capability contract

What still works when your model/cloud providers are unreachable. The home itself
(Home Assistant) is local, so device control never depends on the cloud; JARVIS's
*reasoning* does, to the degree each feature escalates to a provider.

| Capability | Offline status |
| --- | --- |
| Device / scene / script / mode control, entity & area queries, home-state summary | **Local** — this is Home Assistant itself; no external model needed |
| Common voice/text intents (turn X on/off, set, query) | **Local** — the Local Mind's intent + entity resolution |
| Timers; adding to and reading lists | **Local** — handled by the offline engine |
| Upkeep, what-if, car, printer and setup reports | **Local data and calculation**, but asking in conversation needs a model (a local one is fine) |
| Emergency escalation decisions | **Local** — reaching someone still depends on your phone, SMS or push service |
| Event decisions & notification phrasing (what matters, how to say it) | **Local** — the Local Mind |
| Intrusion / hazard / freeze / lockdown monitoring | **Local** — runs on HA sensor state; camera *confirmation* of an event needs the vision provider |
| Face recognition | **Local** when Frigate / Double Take run on your network; the best-effort LLM face *guess* is external |
| Text-to-speech / speech-to-text | depends on the engine — Piper / Whisper and the HA voice pipeline are **local**; a cloud voice is external |
| Complex conversation, general reasoning, multi-step planning | **Degraded / unavailable** — escalates to the configured LLM provider |
| Camera scene analysis & narration | **External-dependent** — Frigate *detection* is local, the scene *reasoning* is not |
| Web research, weather, hazard feeds | **External** — require network access |

## Requirements

**To start, you need exactly two things:**

- **Home Assistant 2024.10 or newer** with [HACS](https://hacs.xyz) installed.
- **At least one LLM provider** — [Groq](https://console.groq.com) has a generous free tier and is the recommended starting point. You can add multiple providers; each provider keeps its own key so the Main Agent and Observer tiers can use different providers. Ollama needs no key, only a reachable endpoint.

**Optional add-ons** (each unlocks more, none required to begin):

- *Voice* — HA OS / Supervised recommended; JARVIS auto-installs the Piper / Whisper / openWakeWord voice stack via the Supervisor. On Container/Core you'd add those yourself.
- *Vision* — a key for the provider selected for the Vision or Camera Reasoning role, plus cameras. Any HA camera works; **Frigate** is the recommended backbone (detection + snapshots), and Nest cameras/doorbells are supported through it.
- *Voice hardware* — ESP32-S3 satellites and a Piper TTS voice.
- *Fully local inference* — a GPU box running Ollama; point `llm_base_url` at it and JARVIS runs entirely on your own hardware, no cloud account.

## Installation

**1. Find JARVIS in HACS.** It's listed in the HACS default store, so no custom repository is needed.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sam3gp8&repository=jarvis-aio&category=Integration)

Click the badge above, or open **HACS** in Home Assistant and search for **JARVIS AI Assistant**.

**2. Install "JARVIS AI Assistant"** from HACS, then restart Home Assistant.

**3. Add the integration.** Go to **Settings → Devices & Services → Add Integration → JARVIS**. The flow lets you add and validate multiple providers one at a time, then choose the Main Agent provider and model from that provider's available model list. For local Ollama, enter a URL such as `http://homeassistant.local:11434/v1` instead of an API key. JARVIS registers its conversation agent and appears in the sidebar.

**4. Set up voice (optional).** On Home Assistant OS / Supervised, JARVIS bootstraps the voice stack itself on first run — it installs and starts the **Piper**, **Whisper**, and **openWakeWord** add-ons, downloads the JARVIS voice, and creates an Assist pipeline with JARVIS as the conversation agent. On Container/Core installs (no Supervisor), install those pieces yourself and create the pipeline via Settings → Voice Assistants.

**5. Fine-tune (optional).** Advanced routing, observer mode, camera watching, and AI-model-per-role assignments are configured from the JARVIS panel → **Settings**. The **LLM** submenu manages provider keys. **Core** selects the Conversation provider and model. **Observer** lets you choose a provider and live model for each tier: Classifier (Tier 1 — cheap), Reasoning (Tier 2 — main), and Review (Tier 3 — periodic).

> **Hard-refresh after updates.** The dashboard JavaScript is cached aggressively — after upgrading, refresh with `Ctrl+Shift+R` so the new panel loads.

## Advanced setup — cameras & continuous streaming

*Everything in this section is optional.* You need it only for the vision features (doorbell analysis, package detection, the HUD's live camera tiles). Skip it entirely if you're starting with voice and reasoning — you can come back when you want cameras.

### How JARVIS uses cameras

JARVIS doesn't require any *specific* camera brand — it works with **any camera Home Assistant exposes** as a `camera.*` entity, pulling stills via the standard image API. But it's built to lean on **[Frigate](https://frigate.video)** as the backbone, and that's the recommended setup:

- **Frigate is the funnel.** Its on-camera object detection for people and packages (fired over MQTT) is far more reliable than a vision model guessing at a raw feed, and its event snapshots are high-resolution and cropped to the detection. JARVIS listens to `frigate/events`, consumes those snapshots directly, and its face recognition reads Frigate's `tracked_object_update` / `last_recognized_face` channels. If you run cameras at all, running them through Frigate is what makes the vision features sharp.
- **Nest is a supported source, not a requirement.** JARVIS can consume Nest cameras and doorbells too — but Google's cameras need extra plumbing (below) because of how their stream API behaves. If you have Nest gear, route it *into* Frigate via go2rtc and you get the best of both: Nest's doorbell events plus Frigate's detection and durable frames.
- **Any other camera** (generic RTSP, local ONVIF, etc.) works via the standard snapshot path with no special setup — add it to Frigate for detection, or let JARVIS pull stills directly.

The rest of this section is the **Nest-specific** setup. If you don't use Nest, you can skip it entirely — point Frigate at your cameras and you're done.

### Nest cameras (only if you use Nest)

JARVIS consumes Nest cameras and doorbells **through the official [Google Nest integration](https://www.home-assistant.io/integrations/nest/)** — it does not (and legally cannot) talk to Google's Smart Device Management API with its own credentials, because Google binds SDM access to *your* Google account and Device Access project. One-time setup:

1. **Google SDM API** — create a project in the [Device Access Console](https://console.nest.google.com/device-access) (US $5 one-time fee) and a Google Cloud project with the SDM API enabled and OAuth credentials.
2. **Credentials in HA** — add your OAuth Client ID + Secret under *Settings → Devices & Services → Application Credentials*, then add the **Google Nest** integration and authorize it. Your cameras and doorbell appear as `camera.*` entities.
3. **That's it for JARVIS** — it auto-detects Nest-platform cameras and uses the right frame source for each event (event media, stream-wake, or its own snapshot path). Battery/WebRTC-only Nest cameras can't produce ordinary still images while idle; the JARVIS panel handles this automatically by escalating to its own snapshot tier, so the tile shows frames instead of going blank.

### Continuous streaming for Nest cameras (recommended if you use Nest)

Google's SDM API hands out **WebRTC/RTSP stream URLs that expire every ~5 minutes** and won't reliably produce a still image while a camera is idle. That's fine for the occasional glance, but it means live tiles can stall and 24/7 NVR recording (Frigate) chokes. The durable fix — and the one JARVIS is built to lean on — is to **restream each Nest camera through [go2rtc](https://github.com/AlexxIT/go2rtc)**, which speaks Google's SDM protocol natively, transparently renews the expiring stream, and republishes a rock-solid RTSP/WebRTC feed that Home Assistant, Frigate, and JARVIS all consume like any local camera. **If you already run Frigate, you already have a go2rtc instance — it's bundled** — which is the other reason Frigate is the recommended backbone: it's doing double duty as both your detector and your Nest restreamer.

**1. Point go2rtc at your Nest account.** In your go2rtc (or Frigate) config, add a `nest:` source per camera. You need five values, all from the same Device Access setup you did above:

```yaml
go2rtc:
  streams:
    eliana_restream:
      - "nest:?client_id=CLIENT_ID&client_secret=CLIENT_SECRET&refresh_token=REFRESH_TOKEN&project_id=DEVICE_ACCESS_PROJECT_ID&device_id=DEVICE_ID"
    front_doorbell_restream:
      - "nest:?client_id=CLIENT_ID&client_secret=CLIENT_SECRET&refresh_token=REFRESH_TOKEN&project_id=DEVICE_ACCESS_PROJECT_ID&device_id=DOORBELL_DEVICE_ID"
```

- `client_id` / `client_secret` — the same OAuth pair you added under *Application Credentials*.
- `project_id` — the **Device Access Console** project UUID (not the Google Cloud project).
- `refresh_token` — from the Nest integration's stored config: in *Settings → Add-ons → File editor* (or SSH), open `.storage/core.config_entries`, find the `nest` entry, copy its `refresh_token`.
- `device_id` — easiest via the **go2rtc web UI** (Frigate exposes it on port `1984`): *Add → nest*, supply the other four values, and it lists your devices with their IDs. Copy the one you want.

**2. (Optional) add the restreams as Frigate cameras.** If you want continuous recording and object detection, add each `*_restream` as a Frigate camera and enable `detect`/`record`. Frigate's on-camera object detection for people and packages is more reliable than vision-LLM guessing, and JARVIS will happily consume Frigate's snapshots.

**3. Tell JARVIS to source frames from the twins.** Restart Home Assistant so the new `camera.*_restream` entities exist, then map each Nest camera to its restream in JARVIS's config (`camera_overrides`). The Nest entity keeps its identity — chips, names, doorbell **events** — while every *frame* comes from the durable restream:

```json
{
  "camera_overrides": {
    "camera.eliana_s_camera": "camera.eliana_restream",
    "camera.front_doorbell": "camera.front_doorbell_restream"
  }
}
```

This lives in `/config/jarvis/config.json` (merge it into the existing object — don't replace the file). JARVIS validates this on load, so a typo is sidelined with a notification rather than breaking the panel. Then open **Camera Watch → DIAG** on the camera: it should report `override → camera.eliana_restream` and a healthy full-size frame instead of a blank or black tile.

> **Note:** go2rtc's Nest source is a third-party bridge and Google occasionally changes its auth behavior. If a restream ever drops, JARVIS automatically falls back to the original Nest entity — worst case is the pre-restream behavior, never worse.

## Configuration highlights

> **Full settings reference & setup FAQ:** [`docs/SETTINGS.md`](docs/SETTINGS.md)
> — every setting, what it does, and how to set it up (phone notifications,
> speakers, cameras, face/voice recognition, Observer, briefings, the floor plan,
> FRIDAY, and more). The highlights below are the ones worth knowing first.

| Setting | What it does |
| --- | --- |
| `llm_provider` / per-role models | Choose Groq, Gemini, OpenAI, Anthropic, Ollama, or custom — independently for the Main Agent, Classifier, Reasoning, Review, Vision, and Camera Reasoning roles. The config flow offers live model dropdowns for each selected provider. |
| `llm_base_url` | Point the Ollama/custom providers at your local GPU server (e.g. `http://gpu-server:11434/v1`). |
| `observer_enabled` | Let JARVIS watch the event stream and decide what's worth surfacing. |
| `rich_reasoning` | Cloud-first judgment for medium/high-urgency events (cheap, sharper). |
| `visitor_learning` | Silently learn from person events at the door — never spoken. |
| `package_detection` | Watch porch cameras for packages and mail; courier motion and mailbox sensors trigger a prompt announcement. |
| `vision_min_interval` | **Throttle automatic camera analyses** to protect your vision provider's daily token budget (e.g. Groq's TPD cap). A minimum gap, in seconds, between *automatic* analyses (motion → silent vision, auto event reviews); `0` (default) is off. Set it in **Settings → AI Models → Vision**. Explicit requests (the `analyze_camera` service / "look at the camera" tool), doorbell presses, and person-confirmation are never throttled. |
| `camera_streams` | **HD / SD live stream selector.** Map any camera to multiple stream entities in **Settings → Cameras → HD/SD stream sources** (first entry is the default) to swap stream quality on the fly per browser without affecting JARVIS vision. |
| Wall-tablet Kiosk (`/jarvis-kiosk`) | Full-screen, zero-scroll ambient wall display with rotatable 3D Residence, animated weather, live camera, Tap-to-Talk, and room-scoped `show_on_screen` pushes (`/jarvis-kiosk?area=kitchen`). Launch via the panel's **KIOSK** pill or directly by URL. |
| `confirm_push_actions` | Adds one-tap **Yes / No** action buttons to Home Assistant mobile-app confirmation requests and proactive offers (stale lights, eco HVAC), revalidating live state before acting on proactive offers. **Off** by default. |
| `driving_mode_enabled` | Auto-detects **Android Auto** and **iPhone CarPlay** sensors (or a custom driving sensor), routing leave-now alerts, briefings, and security notices to the car/phone (Android Auto cards + iOS `time-sensitive` push hints) while optionally silencing home speakers for routed alerts. **Off** by default. |
| Floor plan from a vacuum map | In **Residence → floor-plan editor**: **Import Map** pulls a robot-vacuum / dashboard image entity in as the floor-plan background, and **Detect Rooms** segments that map's room colours into room polygons automatically — review, rename and position them, then Save. No OpenCV dependency (Pillow + numpy, already shipped with Home Assistant). |
| Changing the home's setup | Lets JARVIS create or rename areas and floors, add labels, and hide entities. **Off** until an administrator enables it. |
| Streaming replies / barge-in | Start speaking before the answer is finished, and let you interrupt. Both **off** by default. |
| Emergency escalation / wellness check | Who to contact, how long to wait and how many rounds; your own morning and room rules. Both **off** by default. |
| `cognition_threshold` | How salient an event must be before JARVIS escalates it. |
| `memory_backend` / `memory_pgvector_dsn` | **Advanced, opt-in.** Long-term memory stays on local SQLite/ChromaDB by default (no setup). Set `memory_backend: pgvector` and a `memory_pgvector_dsn` to move the semantic store to your own Postgres + pgvector for a large memory. Requires the `psycopg` driver and a reachable Postgres with the `vector` extension; if either is missing it falls back to the local default, so it can't break a working install. |

## Languages

JARVIS follows your Home Assistant language automatically, and you can override it in **Settings → General → Language** (or leave it on *Auto*). The setup and configuration dialogs are localized through Home Assistant's own translation system; the in-panel HUD is localized by JARVIS. Anything not yet translated falls back cleanly to English, so nothing ever breaks.

**Fully localized (panel + setup dialog):** French, German, Spanish, Italian, Portuguese, Brazilian Portuguese, Dutch, Simplified Chinese, Traditional Chinese, Czech, Danish, Finnish, Norwegian, Polish, Romanian, Russian, Slovak, Swedish, Turkish, Ukrainian — 20 languages, each covering both the in-panel HUD and the Home Assistant setup/configuration dialogs. The panel also has separate Hong Kong and Taiwan variants of Traditional Chinese.

### Help translate

Translations are plain JSON files — no code required:

- **Panel UI:** `custom_components/jarvis/frontend/i18n/<lang>.json`, keyed by the exact English string.
- **Setup dialog:** `custom_components/jarvis/translations/<lang>.json` (Home Assistant's format).

To add a language or refine an existing one, copy an existing file, translate the values, and keep the keys and technical tokens (entity IDs, model names, URLs) unchanged. **Corrections and new languages are very welcome** — especially native-speaker fixes to the machine-assisted translations, and languages not yet listed. Right-to-left languages (Arabic, Hebrew, …) also need panel layout support, so that's a great area to help with.

## Architecture

JARVIS is a **Home Assistant custom integration** (domain `jarvis`, roughly 160 top-level Python modules plus subpackages) installed via HACS into `custom_components/jarvis/`. It runs in-process: it registers the conversation agent and voice pipeline and serves the custom dashboard panel directly. State and learned behavior persist under `/config/jarvis/` (a SQLite `patterns.db`, the curated `knowledge.db`, the reasoning cache, the doorbell-training dataset, and lockdown state) so JARVIS keeps getting smarter across restarts.

The reasoning pipeline is layered for resilience and cost: local templates → learned cache → configured cloud or local (Ollama) model → the **Local Mind** heuristic event-triage fallback as the offline floor for routine alerts and safety. A connectivity breaker guards cloud calls, and every local decision logs its reasoning chain to the dashboard's log view.

### The kernel — one coherent operating core (MCU)

Under the features, JARVIS's subsystems converge on a single **kernel**: a set of
small, pure decision primitives (world model, situations, authority, agency,
beliefs, planning, the Epistemic Fabric, and more — 48 in all) that the live
modules consume instead of each re-deciding on its own. The kernel was introduced
as a **strangler-fig migration**, never a flag-day rewrite, so JARVIS stayed
shippable throughout. Each primitive climbs a disciplined **shadow → parity →
enforce** ladder — first observing what it *would* decide, then proving agreement
with the incumbent on real traffic, and only then (owner-gated) becoming
authoritative — and every enforce step is a kill-switched, fail-safe capability
that defaults to the legacy behaviour until the owner flips it on. The live stage
of every primitive is tracked in [`KERNEL_ADOPTION.md`](KERNEL_ADOPTION.md),
generated from the code and guarded by CI so it can never drift.

Three definition-of-done bars mark the architecture mature: the **Kernel
Foundation** (every consequential actuation converges on the kernel,
authority-gated and journal-reconstructable), the **Cognitive/Agency Architecture**
(cognition and agency run as one closed loop), and **MCU-system certification**
(the whole assistant behaves as one across the canonical scenario classes). A
governing [Constitution](docs/JARVIS_CONSTITUTION.md) fixes the invariants —
a precedence ladder (safety over convenience), owner-gated enforcement that may
only *tighten*, and capabilities that expire — and seven CI kernel gates plus a
static audit hold the line that **more capability never means less governance**.
The phased plan and its roadmap live in [`docs/KERNEL_PLAN.md`](docs/KERNEL_PLAN.md).

## Privacy & your data

JARVIS is **local-first**. Everything it learns and stores lives inside your Home Assistant instance under `/config/jarvis/` — there is no JARVIS cloud and no telemetry. What does leave your network is listed below.

What's stored, and where:

- **Learned behavior & patterns** — `patterns.db` (state changes and commands used to propose automations), `person_patterns` (per-person routines), and the reasoning cache. All local SQLite.
- **Knowledge & memory** — the curated `knowledge.db` and conversation memory (vectors or FTS), local SQLite. Editable and erasable from the dashboard.
- **Documents** — anything you drop in `/config/jarvis/documents` for the RAG agent, plus its index/vectors. Ingestion is path-guarded so it only ever reads inside that folder.
- **Camera & vision** — ordinary snapshots are analyzed and discarded, and recording is Frigate's job. The exceptions are stills JARVIS keeps so you can review them: recognized and unknown faces, intrusion snapshots, and the reference photos used for face recognition. The stills stay on your system and need a signed-in user to view, except that a phone notification carries a private link that works for 24 hours. Face and intrusion snapshots are deleted after 30 days at most by default (unless you've turned database cleanup off). Doorbell training keeps written descriptions, not pictures.
- **Per-person memory** — a resident's recalled conversations are limited to their own plus shared ones.
- **Photos you share in chat** — never written to disk.
- **Biometrics** — **off by default and opt-in.** When enabled, JARVIS *reads* wearable entities Home Assistant already exposes for comfort context (e.g. being quieter when a sleep sensor says you're resting). It does not copy, store, or transmit health data, and it is explicitly **not medical** — it never diagnoses, alarms on, or clinically interprets a reading; anything concerning is deferred to your own device or a medical professional.

What leaves your network depends on what you use:

- **Models** — requests to whichever LLM and vision provider you configure. Run everything through Ollama and these stay on-premises.
- **Lookups** — web research (DuckDuckGo, or your own SearXNG), severe-weather and earthquake feeds (NWS, USGS, NASA; off by default), and travel times (OpenStreetMap and OSRM; both can be self-hosted, with a local-only switch).
- **Things you turn on** — calls and texts through your phone service, email from your own mail server, and satellite tiles from Esri in the floor-plan editor.
- **Setup and display** — the JARVIS voice files (Hugging Face), and the panel's fonts (Google Fonts) when you open it.

Sensitive integration credentials are held by Home Assistant, not JARVIS.

## Support

If JARVIS makes your home a little smarter, you can support continued development:

<a href="https://www.buymeacoffee.com/sam3gp8"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" height="48" alt="Buy Me A Coffee"></a>

The other big help is word of mouth. If JARVIS has automated something useful for you, mention it the next time someone in a Home Assistant group asks "what do you automate?", or star the repo so others can find it.

Bugs and feature requests go to [GitHub Issues](https://github.com/sam3gp8/jarvis-aio/issues). Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © sam3gp8

<sub>Inspired by the JARVIS of the Marvel Cinematic Universe. This is an independent project, not affiliated with or endorsed by Marvel or Disney.</sub>
