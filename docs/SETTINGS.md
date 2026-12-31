# JARVIS — Settings guide & FAQ

Everything JARVIS can be configured with, what each setting does, and how to set
it up. JARVIS ships with sensible defaults — a fresh install needs only **one
LLM provider** to be useful — so treat this as a reference, not a checklist.

**Where settings live**

- **First‑time setup** and **provider API keys** are in Home Assistant's config
  flow: **Settings → Devices & Services → JARVIS → Configure** (and the initial
  "Add integration" wizard).
- **Everything else** is in the **JARVIS panel → Settings** tab (the sidebar
  "JARVIS" item). The panel writes live, without reloading the integration, so
  changes take effect immediately. Every non‑secret option in the config flow is
  also available in the panel.
- **Secrets** (provider API keys, the IMAP password) live in the config flow or
  Home Assistant's `secrets.yaml` — never in the panel — so they're never sent to
  the browser.

> A setting you change in the panel is stored under `/config/jarvis/` and
> survives restarts. Nothing in here sends your data anywhere except the LLM
> provider(s) **you** configure.

---

## 1. First‑time setup (the quickest path)

1. **Add a provider.** In the setup wizard pick a provider and enter its key:
   - **Groq**, **OpenAI**, **Anthropic**, **Gemini** → paste the API key.
   - **Custom (OpenAI‑compatible)** → enter the base URL (e.g. your own gateway).
   - **Ollama (local)** → enter the base URL, or leave blank for the default
     local endpoint (`http://localhost:11434`). Pull a model first
     (`ollama pull llama3.2`).
   You can add more providers later and mix them per role.
2. **Pick the Main Agent provider and conversation model.** The model list is
   fetched live from the provider you chose.
3. **Choose how JARVIS addresses you** (the *honorific*, e.g. "sir" — leave blank
   for none).

That's it — JARVIS is now your conversation agent and voice‑pipeline brain. Open
the **JARVIS panel** to tune the rest.

---

## 2. FAQ — "How do I set up…?"

### …notifications to my phone?
Set **`notify_service`** to your Home Assistant companion‑app service, e.g.
`notify.mobile_app_yourphone` (**Settings → Routing**, or the panel). JARVIS uses
it when you're away or asleep, and for the `send_notification` tool.

### …texts to my phone, and texting JARVIS back?
Install and sign in to the **Google Voice** integration
([sam3gp8/google-voice-ha](https://github.com/sam3gp8/google-voice-ha), 0.3.2 or
later). Then in the panel (**Settings → Notifications**) enter **`sms_owner_number`**
and turn on **`sms_owner_enabled`**: alerts and reminders also arrive as texts.
To ask JARVIS things by text, turn on **`sms_inbound_enabled`**. JARVIS answers
texts from your number and any **`sms_allowed_numbers`**, about once a minute, and
only looks things up: nothing in the home changes by text. Google Voice 0.6.0 or
later is needed for JARVIS to answer every text when several arrive close
together or the same text is sent twice; with an older version, also restart Home
Assistant once if Google Voice was installed after JARVIS.

### …JARVIS to place phone calls (SIP)?
Optional and off by default. JARVIS places a call through whatever Home Assistant
service your own SIP/VoIP setup exposes — point **`sip_call_service`** at it (a
`voip.*` service, a `notify.*` SIP bridge, or a `script`/`rest_command` that tells
your PBX to originate a call; it should accept a `number` field). Then in the panel
(**Settings → Notifications → Place calls (SIP)**) turn on **`sip_enabled`** and add
your people under **SIP contacts** (name → number). JARVIS will ring a saved contact
or your own number directly; any other number must be confirmed on the turn —
learning never adds a contact. Say "call Mum" or "call 555‑0142". The SIP
**password** is write‑only: it is stored in Home Assistant's `secrets.yaml` as
`jarvis_sip_password` (shown back only as "set ✓", never echoed), so you can
reference it from your SIP config as `!secret jarvis_sip_password`. **Check calling**
runs your integration's calling‑readiness probe without placing a call. Every other
channel (notifications, texts, announcements) works with no SIP configured.

A spoken call sounds like JARVIS, not the call engine's default voice: JARVIS sends its
configured speech engine, voice and language with the call. This is **on by default for
Google Voice** (`google_voice.place_call`, the service known to accept these fields) and
**off for any other call service**, which may not have them. Use **`sip_call_send_voice`**
to override: turn it off to use the engine's default voice, or on for another service you
know accepts these fields. JARVIS's voice needs Google Voice integration **0.8.0 or
later**; on 0.7.0 the voice is refused and the call is retried once without it (it still
connects in the engine's default voice), so a voice setting never loses a call. The
payload field names are configurable
(`sip_call_tts_entity_field` / `sip_call_voice_field` / `sip_call_language_field`) if
your service names them differently; the defaults match `google_voice.place_call`.

### …JARVIS to reach someone if an emergency isn't acknowledged?
Off by default. Turn on **Emergency escalation** (**`escalation_enabled`**) and add
**Emergency contacts** — a phone number (for a call or SMS) or a `notify.*` service,
each with how to reach it. When a **confirmed intrusion** or a **smoke, CO, gas or
water** alert goes unacknowledged for the **grace & repeat interval**
(**`escalation_step_seconds`**, default 120), JARVIS reaches every contact, waits, and
repeats up to **maximum rounds** (**`escalation_max_rounds`**, default 3). It stops the
moment you acknowledge ("acknowledge the alert") or the sensor clears — a placed call
is *not* an acknowledgement, because voicemail looks the same as an answer.
Acknowledging holds the alert without pretending the physical hazard is gone, and a
dead or unavailable safety sensor is reported rather than read as "all clear". The one
switch covers both intrusion and hazard escalation. It never dials 911/988 or any
emergency service: this is a
supplementary heads-up, not a monitored alarm. It works with the cloud and every model
down, and a ladder running before a restart keeps running after it. Calls need SIP
calling set up, and SMS needs the Google Voice transport; a contact set to a transport
you haven't configured is simply skipped.

### …JARVIS to check in gently if a daily routine quietly breaks?
Off by default. Turn on **Wellness check** (**`wellness_enabled`**) and define a rule or
two for your own home. A **morning-movement** rule (**`wellness_morning_check`**) checks
in if no movement has been detected anywhere by **check-by time**
(**`wellness_morning_time`**, default 10:00), counting from the **day-starts-at** time
(**`wellness_morning_since`**, default 00:00). **Room-limit** rules
(**`wellness_room_limits`**, a map of room name → minutes) check in if a room you name
has been occupied longer than that (e.g. a bathroom beyond 90 minutes). When a rule is
met, JARVIS speaks a quiet in-home check-in first ("are you all right? just say you're
fine"); movement or your answer clears it. Only if no one answers within the **wait for
an answer** window (**`wellness_response_seconds`**, default 300) does it arm the same
emergency ladder above to reach your contacts. If the sensors can't tell what's
happening — unavailable, dead, or absent — the check-in says exactly that; missing data
is never read as "all fine". A morning rule fires once a day, a room rule once per
occupancy episode. Wellness checks pause while the house is confidently empty
(**`wellness_suppress_when_away`**, default on) and while an unrecognised guest is
present (**`wellness_suppress_with_guests`**, default on). It is deterministic and
offline, and it is supplementary — not a medical or monitored alarm.

### …JARVIS to interpret between two languages?
Off by default. Turn on **Interpreter mode** (**`interpreter_enabled`**), then say
"interpret between English and Spanish" (for a visitor or a call). While it's on,
each spoken turn is translated into the other language and read back. It ends when
you say "stop interpreting", when the stop runs, or after an inactivity timeout
(**`interpreter_timeout_s`**, default 180 seconds). Translation uses your
configured reasoning model; with no model reachable it says so and stays on rather
than failing. It takes over the normal chat while active, which is why it's
opt-in.

### …JARVIS to answer questions about a photo?
On by default. In the **Chat** tab a 📷 button sits next to the message box: pick
an image, type a question about it, and JARVIS answers using your configured Vision
model (`vision_provider` / `vision_model` — the same one camera analysis uses). The
image is held only for that one answer — never stored, cached, written to disk or
logged — so there is nothing for anyone else to retrieve afterwards. Turn it off with
**Photo input** (**`photo_chat_enabled`**) in Settings → Fast chat if you'd rather no
picture ever leave the box (your vision model may be a cloud one). There is an 8 MB
size cap and only standard image types (JPEG, PNG, WebP, GIF) are accepted; if your
vision model can't take images, JARVIS tells you plainly.

### …JARVIS to tell me what my network monitor found?
Off by default. If you run a network monitor that surfaces findings as Home Assistant
entities — a Sentinel/AdGuard add-on, a router integration, Pi-hole, an IDS — turn on
**Network awareness** (**`network_awareness_enabled`**) and point JARVIS at those
sensors (**`network_finding_entities`**), and/or let it auto-detect any sensor whose
name contains your monitor's name (**`network_finding_prefix`**, default `sentinel`).
A new device, an unusual destination or a blocked host then appears in your next
briefing once, and you can ask "anything new on the network?" (the `network_status`
tool). JARVIS only **reports** what the monitor found — it never blocks, isolates or
changes anything on the network; that stays your monitor's job. With no monitor
connected, it says so plainly rather than implying all is clear. Nothing is sent to a
cloud model, and no vendor or entity is baked in.

### …JARVIS to talk to someone at the door?
Off by default. Turn on **Talk to visitors at the door**
(**`visitor_dialogue_enabled`**) — it also needs camera audio on (Settings →
Cameras; it ships muted). Then the owner can say "ask who's at the front door" or
"tell the visitor I'll be right there", and JARVIS greets, listens, replies, and
can take a message over the camera's backchannel. A visitor is treated as a
**stranger**: JARVIS never reveals who is home, whether anyone is home, names, or
schedules — "is anyone home?" gets a polite deflection, not an answer. It can take
a message ("tell them the quote is ready"), which is delivered to you through your
owner-text channel. It cannot open a door. You can also dictate exact words for
JARVIS to say to the visitor.

### …JARVIS to announce incoming calls?
Off by default. Turn on **Announce incoming calls** (**`call_announcer_enabled`**).
JARVIS watches a phone-state sensor and, when it rings, announces "&lt;caller&gt; is
calling" on your announcement speakers. Point it at your sensors with
**`call_announce_sensors`**, or leave it empty and it auto-detects
`sensor.*_phone_state` (the Home Assistant **Android companion app**'s call-state
sensor). If your setup exposes the caller's name/number in a sensor attribute,
name it in **`call_announce_caller_attribute`**; otherwise the announcement is a
generic "There's an incoming call." During sleep / quiet hours JARVIS stays
**silent** unless the caller matches your **`call_announce_urgent`** list (names or
numbers). It only announces — it never places or answers the call.

### …spoken announcements on my speakers?
Set **`broadcast_group`** to a media_player group (typically your Chromecast/Nest
home group) — used for critical and high‑urgency announcements. For a curated
list of specific speakers use **`announcement_speakers`** (panel → Home/▶ list).
To mute speakers and send proactive announcements to notifications only, turn on
**`announce_notify_only`**.

### …JARVIS speaking a particular language?
JARVIS follows your Home Assistant language automatically. To force a specific
one, set **`output_language`** to an ISO code (e.g. `de`) — or `auto` to follow
HA. The panel UI language is **`ui_language`**. Spoken voice requests are always
answered in the language you spoke.

### …faster replies for simple chat (Fast Chat)?
Fast Chat is an **optional** tier that sends simple conversational turns to a
small, fast model, leaving the big Main Agent for genuinely complex ones. It is
**off by default** and routes a turn only when **all** hold: it's enabled, a fast
model is set, and the turn's complexity score is **below** the threshold.

Panel → **AI Models → Fast Chat**:
- **`fast_chat_enabled`** — turn the tier on.
- **`fast_model`** (and optional **`fast_provider`**, blank = same provider as the
  Main Agent — the usual case: two Ollama tags on one server) — the small model.
  Routing stays inactive until this is set.
- **`fast_chat_max_complexity`** (default `70`, 0–100) — turns scoring below this
  use the fast model; at or above it the Main Agent handles them.

The panel shows a live **status line** — **ACTIVE** / **BYPASSED** / **INACTIVE**
— so you can tell whether a simple turn will actually take the fast lane, and
*why not* when it won't (off, no model set, or **direct‑reasoning mode** on, which
forces every turn to the Main Agent). A small **routing preview** shows which lane
sample complexity scores take. The **Test fast model** button lists the provider's
models and confirms your fast model is present and reachable — it never downloads
a model. Existing defaults are unchanged unless you enable the tier.

### …bound how long a reply can take (turn deadline)?
A single provider call is capped by an HTTP timeout, but one JARVIS *turn* can
span a provider retry, a Gemini incomplete‑response retry, and several tool
iterations — which can stack into a long wait, especially on a slow cloud model.
An **overall turn deadline** bounds the whole turn: once it's reached, JARVIS
won't start another provider call, retry, or tool iteration (it never interrupts a
call already in flight), and it answers honestly rather than making you wait.

Two budgets (seconds; **`0` = unbounded**), set as config keys:
- **`llm_turn_deadline_s`** (default `45`) — interactive **voice** turns.
- **`llm_turn_deadline_longform_s`** (default `180`) — background work (scheduled
  follow‑ups, delegated sub‑agents), which is allowed to take longer.

Values are clamped to 5–900s; a blank or junk value uses the default. The defaults
are generous — a normal multi‑tool turn is unaffected; the deadline only caps the
pathological runaway. Where the time went on each recent turn (provider vs.
incomplete‑retry vs. tool‑execution vs. total, with iteration/attempt counts and
whether the deadline fired) is in **Download Diagnostics** under `turn_latency`,
and a slow turn logs a `turn latency:` line — no prompts or entity IDs, just
timings.

### …camera / vision checks?
Cameras are read on demand ("look at the garage camera") and for auto event
reviews. Key settings (panel → **AI Models → Vision**, and **Cameras**):
- **`vision_provider` / `vision_model`** — which model sees images.
- **`vision_min_interval`** — minimum seconds between *automatic* analyses, to
  protect your provider's daily token budget (`0` = off). Explicit "look at the
  camera" requests and doorbell presses are never throttled.
- **`camera_alert_level`** — `off | urgent | important | all`: how notable an
  auto‑review must be before it's announced.
- **`camera_property_scope_only`** — auto reviews consider only on‑property
  activity (draw the property line in the floor‑plan editor first).
- **`disabled_cameras`** — cameras JARVIS must never use.
- **`package_detection`** — watch porch cameras for packages and mail.

### …switch a camera between HD and SD in the live view?
Many cameras publish more than one stream — a full‑resolution main feed and a
lighter sub‑stream. Give a camera a **`camera_streams`** entry (panel →
**Cameras → HD/SD stream sources**) and the live Camera Watch tile grows a small
quality‑chip row so you can switch on the fly — handy on a slow phone connection.
It's a JSON map of camera → ordered list of `{label, src}`, where `src` is the
camera entity that backs that quality:
```json
{
  "camera.front": [
    {"label": "HD", "src": "camera.front"},
    {"label": "SD", "src": "camera.front_sub"}
  ]
}
```
The **first entry is the default** (make it your HD/primary), your pick is
remembered per browser, and the chips only appear when a camera lists two or
more streams. This is purely a viewer preference — JARVIS's own vision keeps
using the camera (or its `camera_overrides` source), so switching to SD never
degrades what JARVIS sees.

### …who's‑speaking / face recognition?
- **`identity_enabled`** — recognise who's home + recent camera face recognition.
  No special hardware.
- **`recognition_source`** — `frigate | doubletake | both` for face recognition.
- **`llm_face_recognition`** — best‑effort recognition of residents and known
  guests via your vision provider, which receives their photos (opt‑in); **`llm_face_autotrain`** auto‑enrols reference photos
  from confident recognitions.
- **Managing the roster (Faces tab).** Residents *and* curated **guests** can be
  added, removed, and given a **training photos** (upload, or grab from a
  camera; each one adds to the set); each person shows **how many photos are stored** for them. When a
  camera mislabels a face — e.g. mixed‑up siblings, or a wrong name auto‑inserted
  — use **Fix a false match** to move one person's stored photos onto the correct
  identity; the source is left clean and its best‑effort training is reset.
- **`identity_voice_fingerprint`** — voice‑ID tier; needs a **local GPU** running
  a speaker‑ID model, so it's off by default.
- Local in‑process speaker ID (**Voices** tab, "Identify speakers in‑process",
  key `voice_recognition_local`) needs a backend + ONNX model installed; leave it
  off if you haven't set that up. See [voice‑recognition.md](voice-recognition.md).
- **`person_whereabouts`** (on by default) — fuse `person.state`, recent face
  recognition, mmWave room occupancy, and **who just spoke from which room** into
  *who is in which room*, surfaced in JARVIS's context so it can answer "where's
  Dana?". When a turn is face/voice‑identified, the speaker is placed in the room
  they spoke from (the satellite's area) — the freshest fix. Conservative: a face
  sighting pins the room, a room is otherwise attributed only when one person is the
  unambiguous sole occupant, and anything unclear stays "occupied (unidentified)" —
  it never guesses a name onto an anonymous room. Set `false` to drop the clause.
- **`greeting_follow_presence`** (on by default) — when the welcome‑home greeting
  fires and `person_whereabouts` knows which room the arriver walked into, speak it
  on *that room's* speakers instead of house‑wide. Falls back to your usual
  broadcast target whenever their room isn't known. Set `false` to always greet
  house‑wide. (Needs `person_whereabouts` on.)
- **`presence_follow`** (shadow on by default) — "the house follows you": as an
  identified resident moves between rooms, JARVIS considers moving the media they
  were playing onto a speaker in the room they entered **and turning on that room's
  lights if they're off**. It only **logs** what it would do until you turn on the
  **"The house follows you"** switch in the panel Governance tab
  (`PRESENCE_FOLLOW_ENFORCE`, ships OFF); with that on, it performs the move and the
  light‑on through the actuator seam. Set `presence_follow` to `false` to disable
  the shadow logging too. (Needs `person_whereabouts` on.) The Governance tab shows a
  read‑only **shadow‑evidence** readout beside the switch — how often a follow would
  have fired (media / lights, by person and room) — so you can judge it before
  flipping; the same tally is in **Download Diagnostics** under `presence_follow`.

### …what JARVIS remembers about people?
Teach durable facts on the **Memory** tab (a *what* and an *is*), choosing a topic:
**Household** (shared), **About me** (the primary resident), or **People** — a
directory of the people in the home's life: residents, guests, neighbours, family.
- **`people_topic_shared`** (toggle on the Memory tab, **on** by default) decides
  how the **People** topic is scoped. **On** — one shared household directory every
  resident recalls (who comes and goes, who's a friend/neighbour/relative). **Off**
  — each resident keeps their own people notes, private to them (one resident's
  notes never enter another's context). Changing it takes effect without a reload.

### …proactive awareness (Observer)?
Turn on **`observer_enabled`** and set the three model tiers (**Classifier**,
**Reasoning**, optional **Review**) under **Settings → Observer**. Set **quiet
hours** (`observer_quiet_start` / `observer_quiet_end`) so JARVIS backs off
overnight. See `rich_reasoning` for cloud‑first judgment on medium+ events.

### …a morning / evening briefing?
Enable **`briefing_morning_enabled`** / **`briefing_evening_enabled`** and set the
times (`briefing_morning_time` / `briefing_evening_time`). Toggle the sections
with the `briefing_include_*` flags; **`briefing_require_home`** skips it when
nobody's home.

### …the floor plan (rooms, cameras, property line)?
Open **Residence → floor‑plan editor**. Place rooms, pin entities, place cameras
(position/angle/field‑of‑view), and draw the **property boundary** polygon. You
can **Import Map** from a robot‑vacuum/dashboard image and **Detect Rooms** to
auto‑segment it. This powers room‑aware announcements, camera coverage, and the
property‑line camera scope.

### …a wall‑mounted kiosk tablet (`/jarvis-kiosk`)?
Open **`/jarvis-kiosk`** directly in Fully Kiosk Browser, the Home Assistant
Companion App, or any tablet browser — or tap the **KIOSK** pill in the main
JARVIS panel masthead. The route is intentionally hidden from the Home Assistant
sidebar so wall tablets stay uncluttered (tap the **JARVIS** wordmark to jump
back to the full Command Center).

- **Room scoping (`?area=<room>`).** Append `?area=kitchen` (matching your HA
  area name) to scope incoming M14 visual pushes (`jarvis_show_on_screen`) to
  that tablet. Leave `?area=` off to accept all panel pushes.
- **Rotatable 3D Residence.** Uses the same saved floor plan, storey tabs, roof
  toggle, camera cones, live room lights, and a live atmospheric weather overlay
  (**Wx** in kiosk / **☁ Weather** on `/jarvis` Residence, persisted locally in
  the browser) as the main panel — drag to orbit, pinch/wheel to zoom, and tap
  lit lamp dots to toggle room lights.
- **Live weather & cameras.** Picks up your Home Assistant `weather.*`,
  `sun.sun`, and optional `sensor.moon_phase` entities for live atmospheric
  animations across both the Weather tile and the 3D Residence stage — including
  time-of-day sky gradients, sun/moon horizon arc with accurate lunar phase, and
  baked architectural scene grading that preserves semantic room/door/light
  indicators (100% local, zero external APIs, honouring `prefers-reduced-motion`
  and pausing when hidden) — and uses your configured `camera_streams` /
  `camera_overrides` with automatic MJPEG → still → snapshot fallback.
- **Tap to Talk.** Uses the browser microphone via Web Speech when served over
  **HTTPS**, and automatically switches to tap‑a‑chip / text input on plain HTTP
  LAN connections — both routed through JARVIS's HA `conversation/process` agent.
- **Safe quick actions.** **Lockdown** and **All lights off** require a 2‑tap
  confirmation within 4 seconds. Lockdown and **Away mode** require a Home
  Assistant admin user; non‑admin wall‑tablet accounts see a clean notice
  instead of failing silently.

### …departure / "leave now" alerts?
Enable **`departure_alerts_enabled`**, set **`departure_origin_entity`** (home
location) and a travel‑time source (**`departure_travel_sensor`** or an OSRM URL
in **`departure_osrm_url`**), and a lead time (**`departure_lead_minutes`**).
**`departure_require_location`** skips online‑only meetings.

Travel time is computed from your live GPS to the event's address with
**keyless open‑source services only** — OpenStreetMap/Nominatim to geocode the
address, OSRM to route — so no Google/Waze/HERE and no fixed per‑route setup.
The defaults use the public OSM/OSRM demo servers; point them at your own with
**`departure_osrm_url`** (router) and **`departure_nominatim_url`** (geocoder),
and set **`departure_local_only`** to never contact a public server (it falls
back to the fixed lead when a self‑hosted leg is missing). Without live‑traffic
data these are estimates.

### …a travel estimate for my usual commute home?
Turn on **`commute_travel_enabled`**. When a resident is out near the time they
usually get home (a learned arrival routine) and has a GPS tracker, JARVIS
estimates the drive home from where they are now and when to set off — the
"leaving work, going home" case. Home is the destination, so no geocoder is
needed; it honours the same OSRM URL and `departure_local_only` switch. Opt‑in;
one heads‑up per person per day; stays quiet if routing isn't available.

### …alerts while driving (Android Auto / iPhone CarPlay)?
Turn on **`driving_mode_enabled`** and pick the car/driving sensor
(**`driving_car_sensor`**, blank = auto‑detect `*_android_auto` / `*carplay*`,
or pick a custom `binary_sensor`/`input_boolean` driving sensor for iPhone
Shortcuts/webhooks). Choose what routes while driving
(`driving_notify_briefings/travel/security`) and whether to mute the home audio
for routed alerts (`driving_suppress_home_audio`). Android Auto receives
`car_ui` head‑unit cards; iOS receives `push.interruption-level: time-sensitive`
delivery hints.

### …read‑only email?
**Settings → Email**: enable **`imap_enabled`**, set host/port/user/folder/SSL.
The password is **not** stored in the panel — put it in `secrets.yaml` under the
key named by **`imap_secret_key`** (default `jarvis_imap_password`).

### …JARVIS to keep my to-do / shopping lists?
On by default. JARVIS reads and edits your Home Assistant to-do lists (`todo.*`
entities — Local To-do, Shopping List, Google/Microsoft Tasks, whatever you have):
"add milk to the shopping list", "what's on the shopping list", "tick milk off",
"take eggs off the list". With one list, you can leave the name out; with several,
name the one you mean. Add and read also work with the cloud down. Turn it off with
the **To-do lists** switch (**`lists_enabled`**) in the panel. JARVIS never creates a
list — it uses the ones Home Assistant already has.

### …JARVIS to set countdown timers?
On by default. Set kitchen-style timers by voice: "set a ten minute timer", "set
a pasta timer for fifteen minutes", "how long is left on the pasta timer", "cancel
the pasta timer". Durations are spoken plainly ("ten minutes", "1 hour 30
minutes", "90 seconds"). Name a timer so you can ask after it or cancel it by
name; with only one running you can leave the name out. A named timer is kept in
JARVIS's own store, so it **survives a Home Assistant restart** and still rings
once on your announcement speakers when it's up. Setting, checking and cancelling
all work with the cloud down. Turn it off with the **Timers** switch
(**`timers_enabled`**) in the panel.

### …JARVIS to keep an eye on home upkeep?
On by default. JARVIS runs a **read-only** health check of your home and surfaces
what needs attention — in your briefing, and when you ask ("what needs attention
around the house?", "anything running low?", "is anything offline?"). It watches:

- **Low batteries** — battery sensors at or below a threshold (default 20%), and
  "battery low" binary sensors.
- **Offline devices** — anything that has been `unavailable` longer than a
  threshold (default 24 hours).
- **Pending updates** — Home Assistant / add-on / device updates that are
  available. JARVIS **only reports** them; it never installs anything.
- **Stale backup** — when your last successful backup is older than a threshold
  (default 7 days), read from a backup timestamp sensor.

Turn it off with the **Home upkeep watch** switch (**`upkeep_watch`**), and tune
the thresholds (**`upkeep_battery_threshold`**, **`upkeep_unavailable_hours`**,
**`upkeep_backup_max_days`**) in the panel. Upkeep appears once per briefing, not
on every state change.

### …let JARVIS act on its own (FRIDAY / autonomy)?
This is deliberately gated:
- **`friday_automator`** enables the FRIDAY sub‑agent, which **can control
  devices, scenes and scripts on its own** — every other sub‑agent is read‑only.
  You must also tick the acknowledgement (**`friday_confirm`**).
- **`autonomy_enforce`** turns on kernel‑governed graduated autonomy (security
  never auto‑acts); it's opt‑in and confirmed in‑panel.
- Fine‑grained kernel **enforce kill‑switches** live under **Settings →
  Governance** — each can be turned off if you want a capability to observe‑only.

### …home control (lights, locks, climate)?
**`use_hass_api`** lets JARVIS use Home Assistant's own LLM tools to control
devices. For sensitive actions, **`voice_confirm_enabled`** asks for spoken
confirmation (`voice_confirm_mode`: native | gated | auto).

**Room‑aware commands** (`room_aware_commands`, on by default): when you speak to
a voice satellite and leave out the place — "turn on the lights", "is it warm in
here", "play music" — JARVIS resolves it to *that satellite's room* (its Home
Assistant area) instead of guessing or sweeping the whole house. If the room can't
be determined (a chat/text turn, or a satellite with no area assigned) and the
command would otherwise go house‑wide, JARVIS asks which room rather than acting
on everything. Set `room_aware_commands: false` to go back to location‑agnostic
resolution. (This is about *what a command targets*; `room_routing` is the separate
setting for *which speaker replies*.)

---

## 3. Settings reference

Grouped by area. Unless noted, set these in the **JARVIS panel → Settings**.
Booleans are on/off toggles; defaults are JARVIS's out‑of‑the‑box behaviour.

### Providers & models
| Setting | What it does |
| --- | --- |
| `llm_provider`, `model` | Main Agent provider + conversation model. |
| `llm_base_url`, `custom_base_url`, `ollama_base_url` | Endpoint for Ollama / custom (OpenAI‑compatible) providers — point at your local GPU server. |
| `classifier_provider` / `classifier_model` | Observer Tier 1 (cheap triage). |
| `reasoning_provider` / `reasoning_model` | Observer Tier 2 (main judgment). |
| `review_enabled`, `review_provider` / `review_model` | Optional Tier 3 second‑opinion pass. |
| `vision_provider` / `vision_model` | Model that describes camera images. |
| `camera_reasoning_provider` / `camera_reasoning_model` | Model that interprets the described scene. |
| `vision_thinking_enabled`, `vision_thinking_max_tokens` | Let the vision model "think" (off by default) + its token budget. |
| `fast_chat_enabled`, `fast_provider` / `fast_model`, `fast_chat_max_complexity` | Route simple chat turns to a small/fast model for latency. |
| `ollama_num_ctx` | Ollama context‑window size for local models. |
| `classifier_rate_limit` | Cap on classifier calls. |

### Persona & language
| Setting | What it does |
| --- | --- |
| `honorific` | How JARVIS addresses you (blank = none). |
| `directive_preset` | Persona directive preset. |
| `directive` | Custom standing directive; overrides the preset when set. |
| `banter_level` | 0 plain · 1 dry (default) · 2 full MCU wit. |
| `output_language` | ISO code (e.g. `de`) or `auto` — steers spoken/written output. |
| `ui_language` | Panel UI language. |
| `use_hass_api` | Allow home control via Home Assistant's LLM tools. |

### Audio, announcements & satellites
| Setting | What it does |
| --- | --- |
| `announcements_enabled` | Master on/off for spoken announcements. |
| `announce_notify_only` | Mute speakers; proactive announcements go to notifications only. |
| `broadcast_group` | Media_player group for critical/high‑urgency announcements. |
| `announcement_speakers` | Curated list of cast speakers for announcements. |
| `satellite_pairings` | Map `{satellite → cast speaker}` for reply routing. |
| `satellite_audio_out`, `satellite_start_action` | Satellites whose audio routes out; per‑satellite ESPHome start action. |
| `proximity_volume` | Dampen TTS volume when you're close to the speaker (needs mmWave distance sensors). |
| `continued_conversation_enabled` | Keep the mic open for a natural follow‑up. |
| `continued_conversation_speaker_reopen` | Time the follow‑up reopen to the reply finishing. |
| `continued_conversation_multi_satellite` | Follow‑up follows you to another room's satellite. |
| `proactive_questions_interactive` | Open the mic for proactive questions. |

### Notifications, away & driving
| Setting | What it does |
| --- | --- |
| `notify_service` | Phone notify service (e.g. `notify.mobile_app_*`). |
| `sms_owner_enabled` | Also text alerts, reminders and held messages to `sms_owner_number` through the Google Voice integration. Off by default. |
| `sms_owner_number` | Your phone number for those texts, e.g. `+15551234567`. |
| `sms_inbound_enabled` | Answer texts from your number and `sms_allowed_numbers` (read‑only: questions, not actions). Off by default. |
| `sms_allowed_numbers` | Extra numbers allowed to text JARVIS. Nobody else gets a reply. |
| `sip_enabled` | Let JARVIS place phone calls over SIP via `sip_call_service`. Off by default. |
| `sip_call_service` | The HA service (`domain.service`) that places a call; it should accept a `number` field. |
| `sip_contacts` | Name → number the model may call directly ("call Mum"). Learning never adds one. |
| `sip_from` | Caller ID / from‑number passed to the call service. |
| `sip_server` / `sip_username` | Your SIP account host and username (informational). The password is write‑only in `secrets.yaml` as `jarvis_sip_password`. |
| `sip_call_send_voice` | Speak calls in JARVIS's own voice (`tts_entity` + voice + language). On by default for Google Voice, off for other call services; override with this switch. A rejected voice is retried once without it. |
| `sip_call_tts_entity_field` / `sip_call_voice_field` / `sip_call_language_field` | Payload field names for the voice, when sent. Defaults `tts_entity` / `voice` / `language` (match `google_voice.place_call`). |
| `quiet_hours_push_critical_only` | During quiet hours, push only critical items. |
| `departure_alerts_enabled` | "Leave now" / travel‑time heads‑ups for calendar events. |
| `departure_require_location` | Only alert for events with a physical location. |
| `departure_lead_minutes` | How far ahead to warn. |
| `departure_origin_entity`, `departure_travel_sensor`, `departure_osrm_url` | Origin location + travel‑time source (OSRM router). |
| `departure_nominatim_url` | Self‑hosted Nominatim geocoder base URL; blank uses the public OpenStreetMap geocoder. |
| `departure_local_only` | Never contact the public OSM/OSRM servers — self‑hosted URLs only, else fall back to the fixed lead. |
| `commute_travel_enabled` | Routine commute ETA: estimate the drive home from your current location near your usual return time (opt‑in). |
| `arrival_greeting_enabled`, `arrival_min_away_minutes`, `arrival_greeting_start/end` | Welcome‑home greeting on arrival + its window. |
| `greeting_follow_presence` | Greet the arriver on the speakers in the room they walked into (via `person_whereabouts`), not house‑wide; falls back to broadcast when their room is unknown. On by default. |
| `arrival_push_enabled` | Also push the "heading home" anticipation alert to phones. |
| `driving_mode_enabled`, `driving_car_sensor` | Route proactive alerts while driving (Android Auto / iPhone CarPlay / custom driving sensor). |
| `driving_notify_briefings/travel/security`, `driving_suppress_home_audio` | What routes while driving, and whether to mute home audio for it. |

### Observer, proactive & briefings
| Setting | What it does |
| --- | --- |
| `observer_enabled` | Watch the event stream and surface what matters. |
| `observer_quiet_start` / `observer_quiet_end` | Quiet hours (HH:MM). |
| `rich_reasoning` | Cloud‑first judgment for medium/high‑urgency events. |
| `cognition_enabled` | The cognition/salience loop. |
| `briefing_morning_enabled` / `briefing_evening_enabled` | Scheduled briefings. |
| `briefing_morning_time` / `briefing_evening_time` | Their times. |
| `briefing_require_home` | Skip when nobody's home. |
| `briefing_include_weather/calendar/presence/events/energy/hazards` | Which sections to include. |

### Identity, faces & voices
| Setting | What it does |
| --- | --- |
| `identity_enabled` | Recognise who's home + recent camera faces (no GPU). |
| `identity_min_confidence` | How sure before committing to a person. |
| `recognition_source` | Face source: `frigate | doubletake | both`. |
| `llm_face_recognition`, `llm_face_autotrain` | Local vision‑model recognition (opt‑in) + auto‑enrol reference photos. |
| `identity_voice_fingerprint` | Voice‑ID tier (needs a local GPU). |
| `voice_recognition_source` | Speaker‑recognition entity (e.g. `binary_sensor.*_voice`). |
| `voice_recognition_auto_enroll` | Auto‑flag voices to enrol as people speak. |
| `voice_recognition_local` + `voice_recognition_delegate_stt`, `voice_embedding_model_path`, `voice_local_*` | In‑process speaker ID (Path B) — needs a backend + ONNX model. |

### Cameras & vision
| Setting | What it does |
| --- | --- |
| `disabled_cameras` | Cameras JARVIS must never use. |
| `camera_alert_level` | `off | urgent | important | all` — auto‑review announce threshold. |
| `camera_auto_analyze_motion`, `camera_motion_vision` | Auto‑inspect motion events / generic motion → silent vision. |
| `camera_property_scope_only` | Auto reviews consider only on‑property activity. |
| `vision_min_interval` | Min seconds between automatic analyses (token‑budget guard; `0` = off). |
| `package_detection` | Watch porch cameras for packages/mail. |
| `camera_streams` | JSON map camera → `[{label, src}]`; adds a live HD/SD quality switch to the camera tile (first entry = default; viewer‑side only). |
| `visitor_learning` | Silent vision learning from person events. |
| `opening_watch_enabled`, `opening_watch_interval_min` | Vision‑check sensor‑less doors/windows in camera sightlines (owner‑gated, off by default). |

### Floor plan & residence
| Setting | What it does |
| --- | --- |
| `floor_plan_rooms`, `floor_plan_entities`, `floor_plan_cameras`, `floor_plan_property` | Room polygons, pinned entities, placed cameras, property boundary (set via the editor). |
| `floor_plan_bg`, `floor_plan_bg_opacity` | Imported background image(s) + opacity. |
| `floor_plan_units`, `floor_plan_sqft`, `floor_plan_elements` | Units, square footage, placed windows/doors (+ sensor map). |
| `residence_style`, `home_stories`, `has_basement`, `home_roof`, `garage_bays`, `home_bedrooms`, `home_bathrooms`, `chimney_*`, `dormers_*`, `home_attached`, `basement_entrance`, `door_mapping` | The 3D Residence model's shape and stats. |
| `weather3d_forecast_scrubber`, `weather3d_sun_shadows`, `weather3d_weather_entity`, `weather3d_cloud_sensor`, `weather3d_precip_sensor`, `weather3d_wind_sensor`, `weather3d_illuminance_sensor` | 3D Residence weather (Tiers 3 & 4), all under **Settings → 3D Weather**: the hourly forecast time‑scrubber on the `/jarvis` and `/jarvis-kiosk` overlays (on by default); sun‑position directional ground shadows cast from `sun.sun`'s azimuth/elevation (on by default, display‑only); an explicit weather entity (blank = auto‑pick); and optional local sensor overrides (cloud %, precipitation rate, wind speed, and an outdoor illuminance/lux sensor that grades overall scene brightness) that refine the live picture. Display‑only, 100% local, no external services. |

### Security, intrusion & hazards
| Setting | What it does |
| --- | --- |
| `sentinel_enabled` | The security watch (door/window/lock sentinel). |
| `door_window_alerts_enabled` | Announce open‑at‑unusual‑time (awareness kept either way). |
| `nighttime_lockdown_enabled` | Master switch for the autonomous nighttime sweep (locks **and** covers); default on. Turn off to keep JARVIS strictly advisory overnight — it then locks nothing and closes nothing while residents sleep. Independent of the alarm‑triggered lockdown, which still responds to a real threat. |
| `nighttime_lockdown_covers` | Bound autonomous nighttime cover‑closing: `secure` (default) / `all` / `off`. Only applies while `nighttime_lockdown_enabled` is on. |
| `intrusion_breach_only` | Interior motion never alarms; only a breach or camera‑confirmed person (default on). |
| `intrusion_vision_confirm`, `intrusion_vision_veto` | Verify person detection with vision before escalating; a clear "no person" vetoes low‑confidence alerts. |
| `intrusion_inward_depth`, `intrusion_requires_confinement`, `intrusion_response_timeout` | Intrusion‑confirmation tuning + escalation timeout. |
| `outdoor_areas`, `outdoor_entities`, `indoor_entities` | Indoor/outdoor classification for the false‑alarm guards. |
| `hazard_monitor_enabled` + `hazard_quakes_on` / `hazard_weather_on` / `hazard_disasters_on` | Earthquake / severe‑weather / disaster feeds + radii/thresholds (`hazard_*`). |

### Patterns, memory & storage
| Setting | What it does |
| --- | --- |
| `pattern_learn_doors/presence/buttons` | Which activity to learn for routines. |
| `pattern_include_entities`, `pattern_min_occurrences`, `pattern_confidence` | Always‑learn list + thresholds. |
| `excluded_entities`, `excluded_domains`, `excluded_labels` | Remove entities/domains/labels from JARVIS's awareness. |
| `memory_threading_enabled`, `memory_threading_hours`, `memory_threading_max` | Thread related memories together. |
| `db_retention_days`, `db_source_retention_days`, `db_storage_path` | Cap DB growth, flush raw learning sooner, host the DB on another volume. |
| `home_context_max_entities` | Entity names per domain in the system prompt (`0` = counts only). |

### Energy, documents, web & wellbeing
| Setting | What it does |
| --- | --- |
| `energy_agency` | `advisory | opt_in | autonomous` energy behaviour. |
| `energy_peak_watts`, `energy_power_sensor`, `energy_mode_bump` | Peak threshold, explicit whole‑home power sensor, modes that raise agency. |
| `document_watch_folders`, `semantic_search`, `embed_model`, `embed_base_url` | Auto‑ingest doc folders + optional Ollama‑embedding semantic search. |
| `search_backend`, `searxng_url`, `web_research_llm_fallback` | Web‑research backend (`duckduckgo`/`searxng`) + LLM web‑search fallback. |
| `biometrics_enabled`, `biometric_entities` | Read non‑medical wearable context (opt‑in). |
| `host_telemetry` | Monitor host CPU temp / memory / NVMe I/O. |

### Modes & agents
| Setting | What it does |
| --- | --- |
| `operational_mode_auto`, `custom_modes` | Auto away/normal by occupancy; user‑defined modes. |
| `lab_areas`, `movie_area`, `movie_media_player`, `movie_dim_pct` | Lab/Movie mode bindings. |
| `friday_automator` + `friday_confirm` | Enable the FRIDAY actuator sub‑agent (controls devices) — requires the acknowledgement. |
| `autonomy_enforce` | Kernel‑governed graduated autonomy (opt‑in; security never auto‑acts). |
| `voice_confirm_enabled`, `voice_confirm_mode`, `voice_confirm_entities` | Spoken confirmation for sensitive actions. |
| `goals_kernel_authoritative` | Kernel journal is authoritative for goal step state (default on). |

### Email (read‑only)
| Setting | What it does |
| --- | --- |
| `imap_enabled`, `imap_host`, `imap_port`, `imap_user`, `imap_folder`, `imap_ssl` | Read‑only inbox access. |
| `imap_secret_key` | `secrets.yaml` key holding the password (never stored in the panel). |

---

## 4. Governance & kill‑switches

JARVIS's kernel runs a set of capabilities (world model, authority, agency,
anticipation, …) that can each be in *observe‑only* or *enforce*. The
**Settings → Governance** panel lists every enforce switch with a plain‑language
explanation, so you can turn any one off if you'd rather it only observe.
Safety‑critical paths never auto‑act regardless.

Below the switches, the tab also shows a read‑only **shadow‑evidence** readout — what
the observe‑only guards have seen (the presence‑follow tally and the assertion‑tier
tally) — and a **step‑up authentication** card.

### Step‑up authentication

Passive face/voice recognition answers *who, weakly* (the RECOGNITION tier); a
SECURITY action (unlock, disarm) may one day warrant a *deliberate* proof — the
**AUTHENTICATION** tier. A resident provides that proof by entering a **PIN** in the
Governance tab; for a bounded window they then count as authenticated, which the
assertion‑tier evidence readout reflects. **Shadow‑only today — it gates nothing yet;**
it proves the mechanism and feeds the readout, ahead of a future owner‑gated
"SECURITY requires authentication" rule.

- **`step_up_pin`** — a household PIN any resident can use. Set it (write‑only) from
  the Governance tab's step‑up card; it is never shown back or logged, and it is
  redacted from diagnostics.
- **`step_up_pins`** — optional per‑person PINs, a `{person: pin}` map (a person's own
  PIN takes precedence over the household one). Settable per‑person from the same card.
- **`step_up_ttl`** — how long a successful step‑up stays valid, in seconds
  (default `300`). Also redaction‑safe.

Repeated wrong PINs lock that person out briefly. PINs travel only over Home
Assistant's already‑authenticated websocket and are never returned to the panel.

Turning the **"SECURITY needs step‑up authentication"** switch on in the Governance tab
(`ASSERTION_AUTHENTICATION_ENFORCE`, ships **OFF**) makes this bite: a SECURITY action
(unlock, disarm) by a resident who is only passively recognised is then **held** until
they step up. It only ever *tightens*, only for SECURITY capabilities, and only when a
PIN is actually configured for that person — so it can never lock anyone out of a home
that never set one up. Left OFF, the assertion‑tier shadow simply keeps logging which
actions it *would* have held.

### Autonomy rungs

The kernel's graduated‑autonomy ladder lets JARVIS carry out automations you've
already approved often enough *without* asking each time — always keeping SECURITY
actions (unlock, disarm, lockdown off) ask‑first. Its three rungs are now owner
opt‑ins in the Governance tab (all ship **OFF**, behaviour‑preserving). Each is a
*safety‑directional* tightening — it can only make JARVIS **more** cautious:

- **`autonomy_enforce`** — *Graduated autonomy*: enables kernel‑governed auto‑execute
  with the hard SECURITY ceiling (security never auto‑acts). Same opt‑in as the
  autonomy toggle in the main settings — the two stay in sync.
- **`contextual_autonomy_enforce`** — *Contextual autonomy*: a restrictive context
  (e.g. a non‑resident present) tightens an otherwise‑autonomous convenience action
  back to ask‑first. Downward‑only; never loosens the ceiling.
- **`autonomy_earned_enforce`** — *Earned autonomy*: each capability must earn the
  top rung from its verified track record; an unproven one falls back to asking until
  it does. Recovery is automatic as clean outcomes accrue.

All three are fail‑safe (any error acts as today) and reversible at any time.

### Spatial model (space/time)

- **`space_time_enforce`** (Governance switch, ships **OFF**) — let the kernel's
  spatial model (areas, adjacency, floor plan) be the authoritative source of the
  intrusion investigation's **breach‑depth** map (how far inward a motion is from the
  entry point), instead of the legacy residence graph. It only takes over when the
  kernel map **exactly reproduces** the legacy one, so the safety behaviour is
  unchanged; any divergence or error falls back to the legacy map. The first live path
  to read the space/time model authoritatively; fail‑safe and reversible.

## 5. Secrets & privacy

- Provider **API keys** are entered in the config flow and stored by Home
  Assistant, never shown in the panel.
- The **IMAP password** is read from `secrets.yaml` (`imap_secret_key`).
- Everything JARVIS learns persists locally under `/config/jarvis/`. Nothing
  leaves your home except requests to the LLM provider(s) you configure.

---

*See also: [voice-recognition.md](voice-recognition.md),
[floor-plan-import.md](floor-plan-import.md), and the README's
"Configuration highlights" and "Languages" sections.*
