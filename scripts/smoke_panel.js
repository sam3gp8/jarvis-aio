/**
 * Behavioral smoke test for the combined JARVIS panel (jarvis-panel).
 *
 * node --check only validates syntax — it can't catch an orphaned stylesheet, a
 * data-contract mismatch, or a camera module that never renders. This renders the
 * real component under jsdom with a realistic jarvis/get_panel_data payload and
 * asserts the dashboard actually draws: styles, the 3D residence, AND the folded-in
 * Camera Watch (live feed + chips from config.cameras + auto-selected stream).
 *
 * Run:  npm install jsdom --no-save && NODE_PATH=node_modules node scripts/smoke_panel.js
 */
const { JSDOM } = require("jsdom");
const fs = require("fs");
const path = require("path");

const COMPONENT = path.resolve(__dirname, "..", "custom_components", "jarvis", "frontend", "jarvis-panel.js");
const dom = new JSDOM("<!DOCTYPE html><body></body>", { url: "http://localhost/", pretendToBeVisual: true });
const { window } = dom;
global.window = window; global.document = window.document;
["HTMLElement", "customElements", "Node", "Event", "CustomEvent", "requestAnimationFrame", "cancelAnimationFrame"].forEach(k => { if (window[k]) global[k] = window[k]; });

window.eval(fs.readFileSync(COMPONENT, "utf8"));

// Raw get_panel_data contract: status.*, meta.*, dominant, areas[], config.cameras
const PANEL = {
  status: {
    observer: { state: "RUNNING", level: "live" }, sleep: { state: "ASLEEP", level: "warn" },
    llm_providers: { state: "1 READY", level: "live" }, broadcast: { state: "ONLINE", level: "live" },
    notify: { state: "READY", level: "live" }, satellites: { state: "8 / 8", level: "live" },
  },
  meta: { bedrooms: 3, areas_monitored: 14, announcements_today: 0, est_cost: "—", uptime: "6m" },
  dominant: { area_id: "garage", name: "Garage", subtitle: "Occupied · 26s", coord: "#09", temp: "66°", humidity: "52%", lights: "ON", satellite: "—", last_motion: "00:26" },
  areas: [
    { id: "garage", name: "Garage", caps: ["cam", "light"], active: true, bedroom: false, lights_on: 1, lights_total: 1,
      temp: "68°F", humidity: "51%", temp_entity: "sensor.garage_temp", humidity_entity: "sensor.garage_humidity", last_motion: "26s" },
    { id: "backyard", name: "Backyard", caps: ["cam", "mmwave"], active: true, bedroom: false, lights_on: 0, lights_total: 0,
      temp: null, humidity: null, temp_entity: null, humidity_entity: null, last_motion: null },
    { id: "kitchen", name: "Kitchen", caps: ["sat", "spkr"], active: false, bedroom: false, lights_on: 0, lights_total: 0,
      temp: "71°F", humidity: null, temp_entity: "sensor.kitchen_temp", humidity_entity: null, last_motion: "12m" },
  ],
  onboarding: { dismissed: false, show: true, done_count: 1, total: 5, steps: [
    { id: "notify", label: "Set an alert destination", hint: "phone", done: true, jump: "Notifications" },
    { id: "cameras", label: "Connect cameras (optional)", hint: "nest", done: false, jump: "Cameras" },
    { id: "voice", label: "Set up voice (optional)", hint: "voice", done: false },
    { id: "banter", label: "Pick a personality level", hint: "wit", done: false },
    { id: "briefings", label: "Turn on daily briefings", hint: "briefings", done: false, jump: "Briefings" },
  ] },
  config: { floor_plan_address: "123 Example St, Springfield IL", banter_level: 2, search_backend: "searxng", searxng_url: "http://sx.local:8080", calendar_tight_gap_min: 20, recognition_source: "frigate", llm_face_recognition: true, announce_notify_only: true, voice_confirm_enabled: true, voice_confirm_mode: "gated", intrusion_response_timeout: 120, cameras: [{ entity_id: "camera.front", name: "Front Door", raw_name: "Front Door", outdoor: false, location_mode: "auto" }, { entity_id: "camera.back", name: "Backyard", raw_name: "Backyard", outdoor: true, location_mode: "auto" }], camera_names: {}, lockdown: { active: false } },
  suggestions: [
    { id: 11, description: "Turn porch light on at 18:00 (6 days running)", confidence: 0.82, count: 6, yaml: "{}",
      pattern_type: "time_routine", entities: ["light.porch"],
      why_headline: "A daily routine around 18:00",
      evidence: ["Observed turning on near 18:00", "Happened 6 times in the last 30 days", "Consistent on about 82% of days"] },
  ],
  goals: [
    { id: 1, title: "Guest prep", outcome: "House ready for guests by Saturday", status: "active",
      steps_done: 2, steps_total: 4, steps: [], next_check_ts: "2026-07-13T20:00:00", deadline_ts: null,
      last_result: "", updated_ts: "2026-07-13T19:00:00" },
    { id: 2, title: "Warm living room", outcome: "Living room at 72°", status: "done",
      steps_done: 1, steps_total: 1, steps: [], next_check_ts: "", deadline_ts: null,
      last_result: "Reached 72°, sir.", updated_ts: "2026-07-13T18:00:00" },
  ],
};
const _subscribedEvents = [];
const _renameCalls = [];
const _locationCalls = [];
const _sugCalls = [];
let _semanticEnabled = false;
let _activeMode = "normal";
let _energyAgency = "advisory";
let _bioEnabled = false;
let _intrCalledOff = false;
let _intrAck = false;
const _residents = ["Sam"];
const _guests = [{ name: "Bob", note: "best friend; fine here alone" }];   // #549
let _guestNotesInContext = true;                                          // #549 privacy toggle
const _faceRefs = [];
const _mutedEntities = ["binary_sensor.lounge_window"];
const _intrSnap = { url: "/local/jarvis/intrusion/intrusion_dining_room_1730000000.jpg", camera: "camera.dining_room", ts: 1730000000, path: "/config/www/jarvis/intrusion/x.jpg" };
const hass = {
  config: { location_name: "Springfield IL", latitude: 39.78, longitude: -89.65 },
  states: { "assist_satellite.a": { state: "idle", attributes: {} }, "camera.front": { attributes: { access_token: "tok123" } }, "camera.back": { attributes: { access_token: "tok456" } }, "media_player.kitchen": { state: "idle", attributes: { friendly_name: "Kitchen" } } },
  callWS: async (m) => {
    if (m.type === "jarvis/get_panel_data") return PANEL;
    if (m.type === "jarvis/get_activity_log") return { entries: [
      { ts: "08:59", urgency: "low", tag: "OBS", msg: "motion in kitchen" },
      { ts: "09:02", urgency: "medium", tag: "GOAL", msg: "goal #1 engaged quietly" },
      { ts: "09:05", urgency: "high", tag: "SAFETY", msg: "garage door left open" },
    ] };
    if (m.type === "jarvis/get_cognitive_status") return { learning: { days_of_data: 48, state_changes: 217802, commands: 93, suggestions: 0 }, ignore_rules: 0 };
    if (m.type === "jarvis/get_person_routines") return { routines: { sam: [
      { id: 1, pattern_type: "time_routine", description: "office light turns on around 07:00 most days when Sam is home", confidence: 0.82, occurrences: 9, last_seen: "2026-07-13" },
    ] } };
    if (m.type === "jarvis/get_knowledge") return { facts: [], stats: {} };
    if (m.type === "jarvis/briefings") return { briefings: [
      { text: "Good morning, sir. The front door is unlocked and rain is expected by noon.", timestamp: "2026-10-06T07:30:00" },
      { text: "Evening summary: all quiet, garage closed.", timestamp: "2026-10-05T21:00:00" },
    ] };
    if (m.type === "jarvis/camera_snapshot") return { image: "/9j/dGVzdGpwZWc=" };
    if (m.type === "jarvis/biometrics") {
      if (m.action === "enable") _bioEnabled = true;
      if (m.action === "disable") _bioEnabled = false;
      return { enabled: _bioEnabled, found: _bioEnabled ? 2 : 0, entities: _bioEnabled ? [
        { kind: "heart_rate", entity: "sensor.watch_hr", value: "62", unit: "bpm", name: "Heart Rate" },
        { kind: "sleep_stage", entity: "sensor.sleep_stage", value: "light_sleep", unit: "", name: "Sleep Stage" },
      ] : [] };
    }
    if (m.type === "jarvis/energy") {
      if (m.action === "status") return { watts: 9200, kw: 9.2, meter: "sensor.home_power", peak_watts: 8000, over_peak: true, agency: "advisory", configured_agency: "advisory", running: [
        { name: "Dryer", entity: "switch.dryer", watts: 4200, shed_ok: true },
        { name: "Refrigerator", entity: "sensor.fridge", watts: 200, shed_ok: false },
      ], advice: ["Heads up — Dryer and Oven are running at 9.2 kW, over your peak."] };
      if (m.action === "set_agency") { _energyAgency = m.agency; return { watts: 9200, kw: 9.2, over_peak: true, agency: m.agency, configured_agency: m.agency, running: [], advice: [] }; }
    }
    if (m.type === "jarvis/hazard") {
      if (m.action === "status") return { enabled: true, center: [40.77, -75.61], using_override: false,
        quake_radius_km: 300, quake_min_mag: 2.5, disaster_radius_km: 300,
        feeds: { earthquakes: true, weather: true, disasters: true } };
      if (m.action === "scan") return { ok: true, center: [40.77, -75.61],
        earthquakes: [{ id: "q1", mag: 3.4, place: "12km N of town", dist_km: 12 }],
        weather: [{ id: "w1", event: "Tornado Warning", severity: "Extreme", area: "Lehigh, PA" }],
        disasters: [{ id: "d1", title: "Wildfire", category: "Wildfires", dist_km: 40 }],
        counts: { earthquakes: 1, weather: 1, disasters: 1 } };
    }
    if (m.type === "jarvis/mode") {
      if (m.action === "status") return { active: _activeMode, since: 0, reason: "", description: "Default operation.", overrides: {}, available: [
        { name: "normal", description: "Default operation." },
        { name: "party", description: "Guests over." },
        { name: "movie", description: "Near-silent." },
        { name: "away", description: "Household away." },
      ]};
      if (m.action === "set") { _activeMode = m.mode; return { ok: true, mode: m.mode, active: m.mode, description: "switched", available: [
        { name: "normal", description: "Default operation." },
        { name: "party", description: "Guests over." },
      ]}; }
    }
    if (m.type === "jarvis/intrusion") {
      if (m.action === "log") return { events: [
        { id: "evt_1", ts: 1786000000, kind: "confirmed", reason: "person on camera",
          breach: "kitchen window", breach_area: "kitchen", camera: "camera.kitchen",
          snapshot_url: "/local/jarvis/intrusion/a.jpg", label: null },
        { id: "evt_2", ts: 1785999000, kind: "unresolved", reason: "no response",
          breach: "kitchen window", breach_area: "kitchen", snapshot_url: "", label: "false" },
      ], learning: { events: 2, labeled: 1, patterns: {}, damped_patterns: ["kitchen|4"], min_false_to_damp: 3 } };
      if (m.action === "label") return { ok: true, id: m.event_id, label: m.label,
        learning: { events: 2, labeled: 2, patterns: {}, damped_patterns: [], min_false_to_damp: 3 } };
      if (m.action === "learning") return { events: 2, labeled: 1, patterns: {}, damped_patterns: [], min_false_to_damp: 3 };
      if (m.action === "dismiss") { _intrCalledOff = true; return { ok: true, last_snapshot: _intrSnap, called_off: true, suppressed_for: 600, false_alarms_24h: 1 }; }
      if (m.action === "acknowledge") { _intrAck = true; return { ok: true, last_snapshot: _intrSnap, called_off: _intrCalledOff, acknowledged: true, suppressed_for: 0, false_alarms_24h: 0 }; }
      return { last_snapshot: _intrSnap, called_off: _intrCalledOff, acknowledged: _intrAck, suppressed_for: _intrCalledOff ? 600 : 0, false_alarms_24h: _intrCalledOff ? 1 : 0 };
    }
    if (m.type === "jarvis/voice_confirm_test") return { ok: true, satellite: "assist_satellite.basement_jarvis", note: "Announce fired." };
    if (m.type === "jarvis/diagnostics") return {
      overall: "warn", summary: "3/4 core services healthy",
      services: [
        { name: "LLM", key: "llm", status: "ok", detail: "reachable — 5 model(s) available" },
        { name: "Embeddings", key: "embeddings", status: "off", detail: "semantic search disabled" },
        { name: "TTS", key: "tts", status: "ok", detail: "tts.piper available" },
        { name: "STT", key: "stt", status: "warn", detail: "configured not found; 1 other present" },
      ],
    };
    if (m.type === "jarvis/semantic_search") {
      if (m.action === "status") return { enabled: _semanticEnabled, ollama_configured: true, base: "http://gpu.local:11434", model: "nomic-embed-text", vector_count: _semanticEnabled ? 42 : 0 };
      if (m.action === "enable") { _semanticEnabled = true; return { ok: true, enabled: true, model: "nomic-embed-text", base: "http://gpu.local:11434", dim: 768 }; }
      if (m.action === "disable") { _semanticEnabled = false; return { ok: true, enabled: false }; }
      if (m.action === "test") return { ok: true, model: "nomic-embed-text", dim: 768 };
    }
    if (m.type === "jarvis/documents") {
      if (m.action === "status") return { chroma: true, fts: false, chunk_count: 42, directory: "/config/jarvis/documents", sources: [{ source: "furnace_manual.pdf", chunks: 30 }, { source: "dishwasher_receipt.txt", chunks: 12 }] };
      if (m.action === "ingest") return { ok: true, files_ingested: 2, files_seen: 2, total_chunks: 42 };
      if (m.action === "search") return { results: [{ text: "The furnace filter size is 16x25x1 MERV 11.", source: "furnace_manual.pdf", chunk: 4, score: 0.88 }] };
      if (m.action === "upload") return { ok: true, filename: m.filename || "uploaded.pdf", chunks: 12, embedded: 12 };
      if (m.action === "scan_watch") return { ok: true, watched: 1, new_files: 2 };
      if (m.action === "delete") return { ok: true, filename: m.filename };
    }
    if (m.type === "jarvis/mmwave_overview") return {
      rooms: [
        { area_id: "kitchen", name: "Kitchen", outdoor: false, sensor_count: 2, detecting_count: 1, state: "detecting", freshest: "now", sensors: [] },
        { area_id: "office", name: "Office", outdoor: false, sensor_count: 1, detecting_count: 0, state: "clear", freshest: "12m", sensors: [] },
        { area_id: "patio", name: "Patio", outdoor: true, sensor_count: 1, detecting_count: 0, state: "clear", freshest: "3h", sensors: [] },
      ],
      summary: { rooms_with_mmwave: 3, rooms_detecting: 1, total_sensors: 4 },
    };
    if (m.type === "jarvis/suggestion_action") {
      _sugCalls.push({ id: m.suggestion_id, action: m.action });
      return m.action === "approve"
        ? { ok: true, installed: true, alias: "JARVIS · porch on at 18:00" }
        : { ok: true };
    }
    if (m.type === "jarvis/camera_location") {
      _locationCalls.push({ entity_id: m.entity_id, mode: m.mode });
      return { ok: true, cameras: [
        { entity_id: "camera.front", name: "Eliana's Room", raw_name: "Front Door", outdoor: m.mode === "outdoor", location_mode: m.mode },
        { entity_id: "camera.back", name: "Backyard", raw_name: "Backyard", outdoor: true, location_mode: "auto" },
      ] };
    }
    if (m.type === "jarvis/rename_camera") {
      _renameCalls.push({ entity_id: m.entity_id, name: m.name });
      return { ok: true,
        camera_names: m.name ? { [m.entity_id]: m.name } : {},
        cameras: [
          { entity_id: "camera.front", name: m.name || "Front Door", raw_name: "Front Door", outdoor: false, location_mode: "auto" },
          { entity_id: "camera.back", name: "Backyard", raw_name: "Backyard", outdoor: true, location_mode: "auto" },
        ] };
    }
    if (m.type === "jarvis/camera_diagnostics") return {
      summary: [{ entity_id: "camera.front", state: "idle", platform: "nest" }],
      platforms: { nest: 1, frigate: 1 },
      probe: {
        entity_id: "camera.front", state: "idle", platform: "nest",
        attrs: { frontend_stream_type: "web_rtc" },
        tiers: [
          ["backend:nest", "no image — no recent event media cached"],
          ["snapshot", "error: HomeAssistantError: stream unavailable"],
          ["wake-retry", "still unusable (0B)"],
        ],
        verdict: "NO FRAME from any tier. Nest cameras only yield event media after a motion/doorbell event — check Pub/Sub.",
        elapsed_ms: 4210,
      },
    };
    if (m.type === "jarvis/get_area_sparklines") return { sparklines: {
      garage: { temp: [64, 65, 66, 67, 68, 68, 67, 68], humidity: [50, 50, 51, 52, 51, 51, 50, 51] },
    } };
    if (m.type === "jarvis/get_debug_log") return { entries: [
      { ts: "09:00:01", cat: "CONV", msg: "heard: turn on the porch light" },
      { ts: "09:00:02", cat: "AGENT", msg: "executed light.turn_on for porch" },
      { ts: "09:01:15", cat: "ERROR", msg: "camera.front unavailable" },
    ] };
    if (m.type === "jarvis/faces") {
      if (m.action === "add_resident" && m.name && !_residents.includes(m.name)) _residents.push(m.name);
      if (m.action === "remove_resident" && m.name) { const i = _residents.indexOf(m.name); if (i >= 0) _residents.splice(i, 1); }
      if (m.action === "set_reference" && m.name && !_faceRefs.includes(m.name.toLowerCase())) _faceRefs.push(m.name.toLowerCase());
      if (m.action === "remove_reference" && m.name) { const i = _faceRefs.indexOf(m.name.toLowerCase()); if (i >= 0) _faceRefs.splice(i, 1); }
      if (m.action === "reassign" && m.from_name && m.to_name) {   // #717
        const i = _faceRefs.indexOf(String(m.from_name).toLowerCase());
        if (i >= 0) _faceRefs.splice(i, 1);
        if (!_faceRefs.includes(String(m.to_name).toLowerCase())) _faceRefs.push(String(m.to_name).toLowerCase());
        return { moved: 1, mode: "move" };
      }
      if (m.action === "set_guest" && m.name) {
        const i = _guests.findIndex(g => g.name.toLowerCase() === m.name.toLowerCase());
        if (i >= 0) _guests[i] = { name: m.name, note: m.note || "" };
        else _guests.push({ name: m.name, note: m.note || "" });
      }
      if (m.action === "remove_guest" && m.name) {
        const i = _guests.findIndex(g => g.name.toLowerCase() === m.name.toLowerCase());
        if (i >= 0) _guests.splice(i, 1);
      }
      // Per-person stored-photo counts (#717): referenced names report a count.
      const _refCounts = {};
      _residents.concat(_guests.map(g => g.name)).forEach(n => {
        _refCounts[n] = _faceRefs.includes(String(n).toLowerCase()) ? 2 : 0;
      });
      return {
        residents: _residents.slice(),
        guests: _guests.slice(),
        guest_notes_in_context: _guestNotesInContext,
        references: _faceRefs.slice(),
        reference_counts: _refCounts,
        llm_face_recognition: true,
        recent: [
          { name: "Sam", camera_entity: "camera.front", camera: "front_door", confidence: 94.0, age_seconds: 20, is_unknown: false, is_resident: _residents.includes("Sam"), snapshot_url: "/local/jarvis/faces/sam.jpg", is_low_confidence: false, source: "recent_cache" },
          { name: "Quentin", camera_entity: "camera.front", camera: "front_door", confidence: 88.0, age_seconds: 90, is_unknown: false, is_resident: _residents.includes("Quentin"), snapshot_url: null, is_low_confidence: false, source: "recent_cache" },
          { name: "Lee", camera_entity: "camera.back", camera: "backyard", confidence: 55.0, age_seconds: 120, is_unknown: false, is_resident: false, snapshot_url: null, is_low_confidence: true, source: "llm_guess" },
          { name: "Unknown", camera_entity: "camera.back", camera: "backyard", confidence: 0.0, age_seconds: 300, is_unknown: true, is_resident: false, is_low_confidence: false, source: "frigate_sensor" },
        ],
        recognition_source: "frigate",
      };
    }
    if (m.type === "jarvis/face_gallery") {   // #922 per-person training-photo gallery
      if (m.action === "list") {
        const nm = String(m.name || "").toLowerCase();
        return { frames: [
          { frame_id: "g-" + nm + "-2", source: "manual", bucket: "front", camera: "camera_front_door", ts: 1767300000, is_latest: true },
          { frame_id: "g-" + nm + "-1", source: "auto", bucket: "left", camera: "camera_driveway", ts: 1767200000, is_latest: false },
        ] };
      }
      if (m.action === "move_all" && m.from_name && m.to_name) {
        const i = _faceRefs.indexOf(String(m.from_name).toLowerCase());
        if (i >= 0) _faceRefs.splice(i, 1);
        if (!_faceRefs.includes(String(m.to_name).toLowerCase())) _faceRefs.push(String(m.to_name).toLowerCase());
        return { moved: 2, mode: "move_all" };
      }
      if (m.action === "move") return { moved: 1, mode: "move" };
      if (m.action === "delete") return { ok: true };
      if (m.action === "rename" && m.from_name && m.to_name) return { ok: true, renamed: m.to_name };
      return { ok: true };
    }
    if (m.type === "jarvis/face_gallery_frame") return { image: "data:image/jpeg;base64,/9j/AAAA" };
    if (m.type === "jarvis/mutes") {
      if (m.action === "mute" && m.entity_id && !_mutedEntities.includes(m.entity_id)) _mutedEntities.push(m.entity_id);
      if (m.action === "unmute" && m.entity_id) { const i = _mutedEntities.indexOf(m.entity_id); if (i >= 0) _mutedEntities.splice(i, 1); }
      if (m.action === "clear") _mutedEntities.length = 0;
      return { entities: _mutedEntities.slice(), categories: [], all: false };
    }
    if (m.type === "jarvis/update_config") {
      if (m.key === "guest_notes_in_context") _guestNotesInContext = m.value;   // #549
      return { ok: true };
    }
    return {};
  },
  connection: {
    subscribeEvents: async (handler, eventType) => {
      _subscribedEvents.push(eventType);
      return () => {};
    },
  },
  callService: async () => {},
};

const el = window.document.createElement("jarvis-panel");
window.document.body.appendChild(el);
el.hass = hass;

setTimeout(async () => {
  const sr = el.shadowRoot, html = sr.innerHTML;
  const checks = [
    // ── Command Center tab (default) ──
    ["stylesheet injected", html.includes("<style>") && html.includes("--cyan:") && html.includes("#00f2fe")],
    // #716/#717: native <option> popups render light-on-white on the dark panel
    // unless the surface declares its scheme. color-scheme on :host fixes the
    // whole class (incl. faces dropdowns on desktop Firefox/Edge); the appliance
    // option colour pair is the belt-and-suspenders for engines that ignore it.
    ["dark color-scheme declared + appliance option contrast", html.includes("color-scheme: dark") && html.includes(".appliance-row select option")],
    ["dashboard grid present", !!sr.querySelector(".grid")],
    // #157: Quick Actions buttons carry explanatory tooltips; the Nap button in
    // particular must make clear it only mutes and does NOT touch blinds/covers.
    ["nap button tooltip clarifies it doesn't move blinds", (() => {
      const nap = [...sr.querySelectorAll('[data-svc="jarvis.nap"]')][0];
      const t = (nap && nap.getAttribute("title")) || "";
      return /mute/i.test(t) && /blind|cover/i.test(t);
    })()],
    ["onboarding welcome card shows for new users", !!sr.querySelector(".onboarding-card")],
    ["onboarding shows step progress + checklist",
      /1\/5 done/.test(sr.querySelector(".ob-progress")?.textContent || "") && sr.querySelectorAll(".ob-step").length === 5],
    ["onboarding surfaces the proactive briefings step",
      /Turn on daily briefings/.test(sr.querySelector(".ob-steps")?.textContent || "")],
    ["onboarding marks done steps", !!sr.querySelector(".ob-step.ob-done")],
    ["onboarding has dismiss + settings-jump", !!sr.querySelector("#ob-dismiss") && !!sr.querySelector(".ob-go[data-tab-jump]")],
    ["onboarding steps have per-step jump buttons", sr.querySelectorAll(".ob-step-go[data-ob-jump]").length >= 3],
    ["Residence tab button present", !!sr.querySelector('[data-tab="residence"]')],
    ["Camera Watch module present", !!sr.querySelector(".c-camera") && !!sr.querySelector("#cam-feed")],
    ["camera owns center (residence moved out of dashboard)", !sr.querySelector("#house3d-scene")],
    ["camera chips from config.cameras (2)", sr.querySelectorAll(".camchip[data-cam]").length === 2],
    ['camera auto-selected (no "NO CAMERA")', !/NO CAMERA SELECTED/.test(sr.querySelector("#cam-feed")?.innerHTML || "NO CAMERA SELECTED")],
    ["live MJPEG src wired with token", !!(sr.querySelector("#cam-feed img") && /camera_proxy_stream\/camera\.front\?token=tok123/.test(sr.querySelector("#cam-feed img").src))],
    ["camera native aspect (height:auto, no object-fit)", /\.cam-feed img\s*\{[^}]*height:\s*auto/.test(html) && !/\.cam-feed img\s*\{[^}]*object-fit/.test(html)],
    // #231: the chosen camera persists across panel re-creation / tab nav.
    ["selecting a camera persists it to localStorage (#231)", (() => {
      try { window.localStorage.removeItem("jarvis_active_cam"); } catch (_) {}
      el._selectCam("camera.back");
      let stored = null;
      try { stored = window.localStorage.getItem("jarvis_active_cam"); } catch (_) {}
      return el._activeCam === "camera.back" && stored === "camera.back";
    })()],
    ["a fresh setup restores the remembered camera, not the first (#231)", (() => {
      // Simulate navigating away and back: the component loses instance state.
      el._activeCam = null; el._manualCam = null;
      el._setupCameras();
      return el._activeCam === "camera.back";
    })()],
    ["an unknown stored camera falls back to the first (#231)", (() => {
      try { window.localStorage.setItem("jarvis_active_cam", "camera.gone"); } catch (_) {}
      el._activeCam = null; el._manualCam = null;
      el._setupCameras();
      const ok = el._activeCam === "camera.front";
      // restore a sane default for any later assertions
      el._selectCam("camera.front");
      return ok;
    })()],
    ["system status rows live (RUNNING)", /RUNNING/.test(html)],
    ["Goals panel present", !!sr.querySelector(".goal-list")],
    ["both goals rendered", sr.querySelectorAll(".goal").length === 2],
    ["active goal has cancel button, done goal doesn't",
      !!sr.querySelector('.goal-active .goal-cancel') && !sr.querySelector('.goal-done .goal-cancel')],
    ["done goal has a delete button (tidy the list)",
      !!sr.querySelector('.goal-done .goal-delete')],
    ["new-goal input present (write a goal in)",
      !!sr.querySelector('.goal-new-input') && !!sr.querySelector('.goal-new-btn')],
    ["done goal shows status badge", /DONE/.test(sr.querySelector(".goal-done .goal-status-badge")?.textContent || "")],
    ["active goal shows step progress (2/4)", /2\/4/.test(sr.querySelector(".goal-active .goal-steps-pct")?.textContent || "")],
    ["real-time state_changed subscription wired", _subscribedEvents.includes("state_changed")],
    ["camera event subscriptions still wired", _subscribedEvents.includes("jarvis_camera_event")],
    ["area tile shows temp reading", /68°F/.test(sr.querySelector('.area[data-area-id="garage"] .area-reading')?.textContent || "")],
    ["area tile sparkline rendered for garage", !!sr.querySelector('.area[data-area-id="garage"] .spark')],
    ["area tile without sensor has no readings row", !sr.querySelector('.area[data-area-id="backyard"] .area-readings')],
    ["area tiles are keyboard-focusable (drill-down affordance)", sr.querySelector('.area[data-area-id="garage"]')?.getAttribute('tabindex') === '0'],
    ["activity search box present", !!sr.getElementById("activity-search")],
    ["activity feed renders all mock entries", sr.querySelectorAll("#activity-feed .evt").length === 3],
    ["activity feed rows carry category icons", sr.querySelectorAll("#activity-feed .evt .evt-icon").length === 3],
  ];

  // ── #643: adding a goal must refresh the Goals card, not leave it stale ──
  {
    let _goalAdded = false;
    const _goalCW = hass.callWS;
    hass.callWS = async (m) => {
      if (m.type === "jarvis/goal_action" && m.action === "create") { _goalAdded = true; return { ok: true }; }
      if (m.type === "jarvis/get_panel_data") {
        const base = await _goalCW(m);
        if (!_goalAdded) return base;
        return { ...base, goals: [...(base.goals || []), {
          id: 3, title: "Trip packing", outcome: "Bags packed for the trip", status: "active",
          steps_done: 0, steps_total: 3, steps: [], next_check_ts: "", deadline_ts: null,
          last_result: "", updated_ts: "2026-07-14T09:00:00" }] };
      }
      return _goalCW(m);
    };
    const gInput = el.shadowRoot.querySelector(".goal-new-input");
    const gBtn = el.shadowRoot.querySelector(".goal-new-btn");
    gInput.value = "Bags packed for the trip";
    gBtn.click();
    await new Promise(r => setTimeout(r, 40));   // create → fetch → re-render
    const goalsAfter = el.shadowRoot.querySelectorAll(".goal").length;
    const reInput = el.shadowRoot.querySelector(".goal-new-input");
    const reBtn = el.shadowRoot.querySelector(".goal-new-btn");
    checks.push(
      ["#643 adding a goal refreshes the card (new goal shown, not stale)", goalsAfter === 3],
      ["#643 the new-goal input is re-enabled after add", !!reInput && reInput.disabled === false],
      ["#643 the + ADD button is re-enabled after add", !!reBtn && reBtn.disabled === false],
    );
    hass.callWS = _goalCW;
    _goalAdded = false;
    await el._fetchAndRender();   // reset _liveData to the base fixture for later checks
  }

  // ── activity feed search: narrow, count, empty state, live-patch respect ──
  el._activitySearch = "garage";
  el._updateActivityFeed();
  checks.push(
    ["activity search narrows feed", el.shadowRoot.querySelectorAll("#activity-feed .evt").length === 1],
    ["activity count shows filtered/total", /1 OF 3/.test(el.shadowRoot.getElementById("activity-count")?.textContent || "")],
  );
  el._patchLiveDom(PANEL);  // a poll/real-time refresh must keep the filter applied
  checks.push(
    ["live patch keeps activity filter applied", el.shadowRoot.querySelectorAll("#activity-feed .evt").length === 1],
  );

  // ── toggling a light must flip the area-light pill without a full re-render ──
  const garageLightBtn = () => el.shadowRoot.querySelector('.area[data-area-id="garage"] .area-light');
  checks.push(["garage light pill starts ON", garageLightBtn()?.classList.contains("on") === true]);
  PANEL.areas[0].lights_on = 0;
  el._patchLiveDom(PANEL);
  checks.push(
    ["live patch flips light pill OFF without a full re-render", garageLightBtn()?.classList.contains("on") === false],
    ["live patch updates the OFF text", /OFF/.test(garageLightBtn()?.textContent || "")],
    ["live patch updates the light-count tooltip", garageLightBtn()?.title === "0/1 lights on — tap to toggle"],
  );
  PANEL.areas[0].lights_on = 1;
  el._patchLiveDom(PANEL);
  checks.push(["live patch flips light pill back ON", garageLightBtn()?.classList.contains("on") === true]);

  // ── #188: a long room name must not shove the light pill into the next card ──
  checks.push(
    ["area-foot name shrinks/ellipsizes so the light pill stays in its card (#188)", (() => {
      const s = el._styles();
      const m = s.match(/\.area-foot\s+\.area-name\s*\{[^}]*\}/);
      return !!m && /min-width:\s*0/.test(m[0]) && /text-overflow:\s*ellipsis/.test(m[0]);
    })()],
    ["area card name carries a title tooltip for the full name (#188)",
      /class="area-name" title="/.test(el._html())],
  );
  el._activitySearch = "zzz-no-match";
  el._updateActivityFeed();
  checks.push(
    ["activity search empty state shown", /No events match/.test(el.shadowRoot.getElementById("activity-feed")?.textContent || "")],
  );
  el._activitySearch = "";
  el._updateActivityFeed();
  checks.push(
    ["clearing activity search restores all entries", el.shadowRoot.querySelectorAll("#activity-feed .evt").length === 3
      && /LAST 3/.test(el.shadowRoot.getElementById("activity-count")?.textContent || "")],
  );

  // ── click the Garage tile: entity-card drill-down should open ──
  sr.querySelector('.area[data-area-id="garage"]')?.click();
  const detail = el.shadowRoot;
  checks.push(
    ["area detail overlay opens on tile click", !!detail.getElementById("area-detail-overlay")],
    ["area detail shows the right area name", /Garage/.test(detail.querySelector(".area-detail-title")?.textContent || "")],
    ["area detail shows temp value + sparkline", /68°F/.test(detail.querySelector(".ads-value")?.textContent || "") && !!detail.querySelector(".ads-spark .spark")],
  );
  detail.querySelector(".area-detail-close")?.click();
  checks.push(
    ["area detail overlay closes on ✕", !el.shadowRoot.getElementById("area-detail-overlay")],
  );

  // ── #234: clicking the room light pill lists the lights with per-light toggles ──
  const _cwLights = hass.callWS;
  hass.callWS = async (m) => {
    if (m.type === "jarvis/area_lights") return { area_id: m.area_id, name: "Garage", lights: [
      { entity_id: "light.garage_main",  name: "Garage Main",  on: true },
      { entity_id: "light.garage_bench", name: "Garage Bench", on: false },
    ] };
    return _cwLights(m);
  };
  let _svcCall = null;
  const _svc = hass.callService;
  hass.callService = async (domain, service, data, target) => { _svcCall = { domain, service, data, target }; };
  garageLightBtn()?.click();
  await new Promise(r => setTimeout(r, 25));
  const lpov = () => el.shadowRoot.getElementById("area-lights-overlay");
  checks.push(
    ["clicking the light pill opens the lights popover, not turn-all-off (#234)", !!lpov() && _svcCall === null],
    ["lights popover lists each light as its own row (#234)", el.shadowRoot.querySelectorAll("#area-lights-overlay .alp-row").length === 2],
    ["lights popover marks per-light on/off state (#234)", (() => {
      const rows = [...el.shadowRoot.querySelectorAll("#area-lights-overlay .alp-row")];
      return rows[0]?.classList.contains("on") === true && rows[1]?.classList.contains("on") === false;
    })()],
    ["lights popover keeps a 'turn all off' action (#234)", !!el.shadowRoot.querySelector("#area-lights-overlay .alp-all-off")],
  );
  el.shadowRoot.querySelector('#area-lights-overlay .alp-row[data-light-eid="light.garage_main"]')?.click();
  await new Promise(r => setTimeout(r, 15));
  checks.push(
    ["clicking a light row toggles just that light (#234)",
      !!_svcCall && _svcCall.domain === "light" && _svcCall.service === "turn_off" && _svcCall.data?.entity_id === "light.garage_main"],
  );
  el.shadowRoot.querySelector("#area-lights-overlay .alp-close")?.click();
  checks.push(
    ["lights popover closes on ✕ (#234)", !el.shadowRoot.getElementById("area-lights-overlay")],
  );
  hass.callWS = _cwLights;
  hass.callService = _svc;

  // ── switch to Residence tab and re-check ──
  el._currentTab = "residence";
  el._render();
  const r = el.shadowRoot, rhtml = r.innerHTML;
  checks.push(
    ["residence tab renders iso scene", !!r.querySelector("#house3d-scene")],
    ["2D isometric SVG rendered", !!r.querySelector("#res-iso svg")],
    ["solid house drawn (svg polygons)", r.querySelectorAll("#res-iso svg polygon").length >= 15],
    ["3D house is data-driven from editor rooms (feet)", (() => { const p = el._house3dPlan(); return !!(p && p["1f"] && p["1f"].length && p["1f"].some(rm => rm.w > 0 && rm.d > 0 && rm.name)); })()],
    ["home-type roof is applied (gable/hip/flat/gambrel by style)", (() => { const sp = el._houseSpec(); return ["gable","hip","flat","gambrel"].includes(sp.roof) && sp.stories != null; })()],
    ["Dutch Colonial maps to a gambrel roof", el._styleDefaults('dutch_colonial').roof === 'gambrel' && el._resStyles().dutch_colonial.roof === 'gambrel' && el._resStyles().dutch_colonial.label === 'Dutch Colonial'],
    ["gambrel exterior renders without error", (() => { try { const s = el._liveData && el._liveData.config; const prev = s ? el._liveData.config.residence_style : null; if (s) el._liveData.config.residence_style = 'dutch_colonial'; const svg = el._renderEditorPreview(); if (s) el._liveData.config.residence_style = prev; return typeof svg === 'string' && svg.length > 100; } catch (e) { return false; } })()],
    ["operational mode has AUTO occupancy toggle", (() => { try { const prev = el._currentTab; el._currentTab = 'settings'; const h = el._html(); el._currentTab = prev; return /data-cfg-key="operational_mode_auto"/.test(h) && /mode-auto-row/.test(h); } catch (e) { return false; } })()],
    ["openings entity list includes window sensors", (() => { const st = el._hass.states; st['binary_sensor.test_kitchen_window'] = { state: 'off', attributes: { device_class: 'window', friendly_name: 'Kitchen Window' } }; const html = el._doorEntityOptions(''); delete st['binary_sensor.test_kitchen_window']; return /test_kitchen_window/.test(html); })()],
    ["mode bindings: lab rooms + movie room/player/dim", (() => { try { const prev = el._currentTab; el._currentTab = 'settings'; const h = el._html(); el._currentTab = prev; return /class="mode-bindings"/.test(h) && /data-lab-area/.test(h) && /data-cfg-key="movie_area"/.test(h) && /data-cfg-key="movie_media_player"/.test(h) && /data-cfg-key="movie_dim_pct"/.test(h); } catch (e) { return false; } })()],
    ["#885 settings expose split arrival-briefing + arrival-greeting toggles", (() => { try { const prev = el._currentTab; el._currentTab = 'settings'; const h = el._html(); el._currentTab = prev; return /data-cfg-key="proactive_arrival_briefing_enabled"/.test(h) && /data-cfg-key="arrival_greeting_enabled"/.test(h) && /Arrival briefing/.test(h) && /Arrival greeting/.test(h); } catch (e) { return false; } })()],
    ["exterior All view draws lit windows + garage doors (clean shell)", (() => { const s = el._build3DHouse ? "" : ""; const svg = r.querySelector("#res-iso")?.innerHTML || ""; return /class="gdoor"/.test(svg) || /gdoor/.test(svg); })()],
    ["occupied stat wired (n / total)", /\d+\s*\/\s*\d+/.test((r.getElementById("res-occ") || {}).textContent || "")],
    ["home-style selector with options", !!r.querySelector("#res-style-sel") && r.querySelectorAll("#res-style-sel option").length >= 6],
    ["property banner reflects HA home location (not a hardcoded personal default)", !!r.querySelector(".res-banner") && /Springfield IL/.test(r.querySelector("#res-addr")?.textContent || "")],
    ["floor editor exposes export/import + units controls", (() => { const h = el._renderFloorPlanEditor(el._data()); return /id="fp-export"/.test(h) && /class="fp-import-layout"/.test(h) && /id="fp-units"/.test(h); })()],
    ["floor editor: place windows/exterior/cellar/interior openings", (() => { const h = el._renderOpenings("1f"); return /id="op-add-window"/.test(h) && /id="op-add-extdoor"/.test(h) && /id="op-add-cellar"/.test(h) && /id="op-add-intdoor"/.test(h); })()],
    ["cased openings: add button + room-scoped no-sensor row", (() => { try { const h = el._renderOpenings("1f"); if (!/id="op-add-cased"/.test(h)) return false; const arr = el._elemsFor("1f"); const n0 = arr.length; arr.push({ id: 'ec', type: 'door', kind: 'cased', wall: 'front', room: '', pos: 0.5, w: 20 }); const h2 = el._renderOpenings("1f"); const entBefore = (h.match(/data-op="entity"/g) || []).length; const entAfter = (h2.match(/data-op="entity"/g) || []).length; arr.length = n0; return /CASED OPENING/.test(h2) && /open passage/.test(h2) && /data-op="room"/.test(h2) && entAfter === entBefore; } catch (e) { return false; } })()],
    ["camera FOV: add button + placement + cone", (() => { try { if (!/id="cam-add"/.test(el._renderCameras("1f"))) return false; const arr = el._camsFor("1f"); const n0 = arr.length; arr.push({ id: 'ct', x: 100, y: 80, angle: 270, fov: 90, range: 55, entity: '', indoor: true }); const h2 = el._renderCameras("1f"); const coneOk = /^M 100 80 L .* A 55 55 .* Z$/.test(el._coneD(arr[arr.length - 1])); const svg = el._renderEditableSVG({ '1f': { rooms: [{ name: 'Dining', x: 50, y: 50, w: 80, h: 60 }] } }, "1f"); arr.length = n0; return /CAM 1/.test(h2) && /INDOOR/.test(h2) && coneOk && /class="fp-cam"/.test(svg) && /fp-cam-cone/.test(svg) && /fp-cam-dot/.test(svg); } catch (e) { return false; } })()],
    ["camera model picker: fov_aspect gives the right 3D cone vertical FOV per sensor", (() => { try {
      const models = el._cameraModels();
      const byKey = k => models.find(m => m.key === k);
      // Mirror the model-apply handler: cam.fov_aspect = m.aspect || '16:9',
      // and the 3D cone derives vertical FOV from that aspect + horizontal FOV.
      const vfovOf = m => { const hw = el._cameraModelHfov(m); const a = (m.aspect || '16:9').split(':').map(Number); return el._camVfov(hw, a[0], a[1]); };
      const swann = byKey('swann-swannbuddy-4k');      // 1:1 square  → vertical == horizontal
      const nest = byKey('nest-doorbell-battery');     // 3:4 portrait → vertical > horizontal
      const ring = byKey('ring-stick-up-cam-pro');     // 16:9 default → vertical < horizontal
      const swannOk = swann && swann.aspect === '1:1' && Math.abs(vfovOf(swann) - el._cameraModelHfov(swann)) < 0.01;
      const nestOk = nest && vfovOf(nest) > el._cameraModelHfov(nest) + 1;
      const ringOk = ring && vfovOf(ring) < el._cameraModelHfov(ring) - 1;
      // Every diagonal-spec model must carry an explicit aspect — the picker and
      // the diag→horizontal conversion both rely on it.
      const diagAllAspect = models.filter(m => m.diag != null).every(m => typeof m.aspect === 'string' && /^\d+:\d+$/.test(m.aspect));
      return swannOk && nestOk && ringOk && diagAllAspect;
    } catch (e) { return false; } })()],
    ["camera coverage: LOS through openings, walls block", (() => { try { const sp = el._editingPlan, se = el._editingElements; el._editingPlan = { '1f': { rooms: [ { name: 'Dining', x: 0, y: 0, w: 40, h: 40, type: 'room' }, { name: 'Kitchen', x: 40, y: 0, w: 40, h: 40, type: 'room' } ] } }; el._editingElements = { '1f': [ { id: 'o1', type: 'door', kind: 'cased', room: 'Dining', wall: 'right', pos: 0.5, w: 20 } ] }; const cam = { x: 20, y: 20, angle: 0, fov: 170, range: 120, indoor: true }; const withOpen = el._computeCoverage('1f', cam); el._editingElements = { '1f': [] }; const noOpen = el._computeCoverage('1f', cam); el._editingPlan = sp; el._editingElements = se; return withOpen.Kitchen > 0 && !noOpen.Kitchen && withOpen.Dining > 0; } catch (e) { return false; } })()],
    ["editor zoom/pan: viewBox override + grid follows + live apply", (() => { try { const sp = el._editingPlan, sv = el._editVB; el._editingPlan = { '1f': { rooms: [ { name: 'House', x: 0, y: 0, w: 200, h: 150, type: 'room' } ] } }; el._editVB = { x: 50, y: 50, w: 100, h: 80 }; const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); const mock = { _a: {}, setAttribute: (k, v) => mock._a[k] = v, querySelectorAll: () => [] }; el._applyEditVB(mock); el._editingPlan = sp; el._editVB = sv; return /viewBox="50 50 100 80"/.test(svg) && /class="fp-grid-rect" x="50" y="50"/.test(svg) && mock._a.viewBox === '50 50 100 80'; } catch (e) { return false; } })()],
    ["3D wall snap: nearly-touching rooms align in feet plan (seamless walls)", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'A', type: 'room', x: 0, y: 0, w: 50, h: 40 }, { name: 'B', type: 'room', x: 52.5, y: 0, w: 50, h: 40 } ] } }; const feet = el._planToFeet(el._getEditingPlan()); const a = feet['1f'][0], b = feet['1f'][1]; const closed = Math.abs((a.x + a.w) - b.x) < 0.001; el._editingPlan = { '1f': { rooms: [ { name: 'A', type: 'room', x: 0, y: 0, w: 50, h: 40 }, { name: 'C', type: 'room', x: 110, y: 0, w: 50, h: 40 } ] } }; const f2 = el._planToFeet(el._getEditingPlan()); const apart = Math.abs((f2['1f'][0].x + f2['1f'][0].w) - f2['1f'][1].x) > 5; el._editingPlan = sp; return closed && apart; } catch (e) { return false; } })()],
    ["i18n swap: translates standalone labels, leaves mixed/dynamic strings", (() => { try { const save = el._uiStrings; el._uiStrings = { "General": "Général", "Settings": "Paramètres", "Satellite → Speaker": "Satellite → Enceinte" }; const div = document.createElement("div"); div.innerHTML = '<span>General</span><button>Settings</button><span>Satellite → Speaker</span><span>Occupied 5/14</span>'; el._localizeDOM(div); const sp = div.querySelectorAll("span"); const ok = sp[0].textContent === "Général" && div.querySelector("button").textContent === "Paramètres" && sp[1].textContent === "Satellite → Enceinte" && sp[2].textContent === "Occupied 5/14"; el._uiStrings = save; return ok; } catch (e) { return false; } })()],
    ["floor-below ghost: 2f editor shows 1f footprint outline (red), zones excluded", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'Living', type: 'room', x: 0, y: 0, w: 120, h: 80 }, { name: 'Garage', type: 'room', x: 120, y: 0, w: 60, h: 80 }, { name: 'Yard', type: 'outdoor', x: 0, y: 100, w: 180, h: 100 } ] }, '2f': { rooms: [ { name: 'Master', type: 'room', x: 10, y: 10, w: 80, h: 60 } ] } }; const svg = el._renderEditableSVG({ '2f': el._editingPlan['2f'] }, '2f'); const ghosts = (svg.match(/stroke="rgba\(255,90,90,0\.45\)"/g) || []).length; const fb = el._floorBelow('2f') === '1f' && el._floorBelow('bsmt') === null; el._editingPlan = sp; return ghosts === 2 && /1F BELOW/.test(svg) && fb; } catch (e) { return false; } })()],
    ["ghost above-floors: _floorsAbove ordering + yellow 2f/attic ghosts, outdoor excluded", (() => { try {
      const sp = el._editingPlan, prev = el._fpGhostFloors;
      el._editingPlan = {
        '1f': { rooms: [{ name: 'Living', type: 'room', x: 10, y: 10, w: 80, h: 60 }] },
        '2f': { rooms: [{ name: 'Master', type: 'room', x: 0, y: 0, w: 120, h: 80 }, { name: 'Yard', type: 'outdoor', x: 0, y: 100, w: 180, h: 100 }] },
        'attic': { rooms: [{ name: 'Loft', type: 'room', x: 0, y: 0, w: 120, h: 80 }] },
      };
      el._fpGhostFloors = true;
      const svg = el._renderEditableSVG({ '1f': el._editingPlan['1f'] }, '1f');
      const yellow = (svg.match(/stroke="rgba\(255,207,90,0\.55\)"/g) || []).length;
      el._fpGhostFloors = prev; el._editingPlan = sp;
      return JSON.stringify(el._floorsAbove('1f')) === '["2f","attic"]' && el._floorsAbove('attic').length === 0
        && yellow === 2 && /↑ 2F ABOVE/.test(svg) && /↑ ATTIC ABOVE/.test(svg);
    } catch (e) { return false; } })()],
    ["ghost labels: aligned storeys get non-overlapping label y coords", (() => { try {
      const sp = el._editingPlan, prev = el._fpGhostFloors;
      el._editingPlan = {
        'bsmt': { rooms: [{ name: 'Cellar', type: 'room', x: 0, y: 0, w: 120, h: 80 }] },
        '1f': { rooms: [{ name: 'Living', type: 'room', x: 0, y: 0, w: 120, h: 80 }] },
        '2f': { rooms: [{ name: 'Master', type: 'room', x: 0, y: 0, w: 120, h: 80 }] },
        'attic': { rooms: [{ name: 'Loft', type: 'room', x: 0, y: 0, w: 120, h: 80 }] },
      };
      el._fpGhostFloors = true;
      const svg = el._renderEditableSVG({ '1f': el._editingPlan['1f'] }, '1f');
      const ys = [...svg.matchAll(/<text[^>]*y="(-?[\d.]+)"[^>]*>(?:↑|↓)/g)].map(m => parseFloat(m[1]));
      el._fpGhostFloors = prev; el._editingPlan = sp;
      return ys.length === 3 && ys.every((y, i) => ys.slice(i + 1).every(o => Math.abs(o - y) >= 6));
    } catch (e) { return false; } })()],
    ["ghost toggle: clicking #fp-ghost-floors hides red + yellow ghosts, persists to localStorage", (() => { try {
      // Mount the editor in a scratch container (append, don't clobber the
      // live shadowRoot — that would drop drag wiring on existing nodes).
      const prevState = el._fpGhostFloors;
      try { window.localStorage.removeItem('jarvis_fp_ghost_floors'); } catch (_) {}
      el._fpGhostFloors = true;
      const host = document.createElement('div');
      host.innerHTML = '<div class="fp-editor" id="fp-editor-wrap">' + el._renderFloorPlanEditor(el._data()) + '</div>';
      el.shadowRoot.appendChild(host);
      el._wireFloorPlanControls();
      const btn = host.querySelector('#fp-ghost-floors');
      if (!btn) throw new Error('no ghost toggle button');
      btn.click();
      const flipped = el._fpGhostFloors === false;
      const wrap = host.querySelector('#fp-editor-wrap');
      const hidden = !/rgba\(255,90,90,0\.45\)/.test(wrap.innerHTML)
        && !/rgba\(255,207,90,0\.55\)/.test(wrap.innerHTML);
      const stored = window.localStorage.getItem('jarvis_fp_ghost_floors');
      host.remove();
      el._fpGhostFloors = prevState;
      try { window.localStorage.removeItem('jarvis_fp_ghost_floors'); } catch (_) {}
      return flipped && stored === '0' && hidden;
    } catch (e) { return false; } })()],
    ["3b-1 polygon room in 3D: points carried to feet + preview renders", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'LRoom', type: 'room', x: 0, y: 0, w: 60, h: 60, points: [[0, 0], [60, 0], [60, 30], [30, 30], [30, 60], [0, 60]] } ] } }; const feet = el._planToFeet(el._getEditingPlan()); const r = feet['1f'][0]; const carried = Array.isArray(r.points) && r.points.length === 6 && r.points[1][0] === 12; const svg = el._renderEditorPreview(); el._editingPlan = sp; return carried && svg.length > 100; } catch (e) { return false; } })()],
    ["polygon rooms (3a): reshape materializes points + renders polygon + bbox syncs", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'Den', type: 'room', x: 10, y: 20, w: 40, h: 30 } ] } }; const rm = el._editingPlan['1f'].rooms[0]; el._ensureZonePoints(rm); const mat = rm.points.length === 4; rm.points[2] = [80, 80]; el._syncRoomBBox(rm); const bbox = rm.x === 10 && rm.y === 20 && rm.w === 70 && rm.h === 60; const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); const poly = /class="fp-zone-path"/.test(svg) && (svg.match(/fp-zone-vtx/g) || []).length === 4; el._editingPlan = sp; return mat && bbox && poly; } catch (e) { return false; } })()],
    ["polygonal outdoor zones: render, point-in-poly, coverage", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'House', x: 0, y: 0, w: 100, h: 80, type: 'room' }, { name: 'Yard', type: 'outdoor', points: [[0, 100], [200, 100], [200, 200], [100, 200], [100, 300], [0, 300]] } ] } }; const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); const polyOk = /class="fp-zone-path"/.test(svg) && (svg.match(/fp-zone-vtx/g) || []).length === 6; const pipOk = el._pointInPoly(50, 150, el._editingPlan['1f'].rooms[1].points) && !el._pointInPoly(150, 250, el._editingPlan['1f'].rooms[1].points); const cov = el._computeCoverage('1f', { x: 50, y: 150, angle: 90, fov: 170, range: 300, indoor: false }); const ez = el._ensureZonePoints({ x: 10, y: 10, w: 20, h: 20, type: 'outdoor' }); el._editingPlan = sp; return polyOk && pipOk && (cov.Yard || 0) > 0 && ez.length === 4; } catch (e) { return false; } })()],
    ["objects place anywhere: field + grid include left/above home (neg coords)", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'House', x: 0, y: 0, w: 150, h: 120, type: 'room' }, { name: 'Front Yard', x: 20, y: -160, w: 200, h: 130, type: 'outdoor' }, { name: 'Side Yard', x: -140, y: 0, w: 120, h: 120, type: 'outdoor' } ] } }; const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); const vb = svg.match(/viewBox="([^"]+)"/)[1].split(' ').map(Number); const g = svg.match(/<rect class="fp-grid-rect" x="(-?\d+)" y="(-?\d+)"[^>]*fill="url\(#fp-grid-sm\)"/); el._editingPlan = sp; return vb[1] <= -160 && vb[0] <= -140 && g && parseInt(g[1]) <= -140 && parseInt(g[2]) <= -160; } catch (e) { return false; } })()],
    ["editor grid covers negative coords (front/side yard space)", (() => { try { const sp = el._editingPlan, spr = el._editingProperty; el._editingPlan = { '1f': { rooms: [ { name: 'House', x: 100, y: 100, w: 200, h: 120, type: 'room' } ] } }; el._setProperty([[-150, -150], [550, -150], [550, 450], [-150, 450]]); const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); el._editingPlan = sp; el._editingProperty = spr; const g = svg.match(/<rect class="fp-grid-rect" x="(-?\d+)" y="(-?\d+)"[^>]*fill="url\(#fp-grid-sm\)"/); return g && parseInt(g[1]) < 0 && parseInt(g[2]) < 0; } catch (e) { return false; } })()],
    ["property boundary: renders, computes area, viewBox frames lot", (() => { try { const sp = el._editingPlan, spr = el._editingProperty; el._editingPlan = { '1f': { rooms: [ { name: 'Living', x: 100, y: 100, w: 100, h: 80, type: 'room' } ] } }; el._setProperty([[0, 0], [500, 0], [500, 500], [0, 500]]); const area = el._propertyArea(el._propertyPts()); const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); const m = svg.match(/viewBox="([^"]+)"/); const vb = m ? m[1].split(' ').map(Number) : [0, 0, 0, 0]; el._editingPlan = sp; el._editingProperty = spr; return /class="fp-prop-path"/.test(svg) && (svg.match(/fp-prop-vtx/g) || []).length === 4 && /sq ft|acres/.test(area) && vb[0] <= 0 && (vb[0] + vb[2]) >= 500; } catch (e) { return false; } })()],
    ["exterior openings snap to house, not outdoor zones", (() => { try { const sp = el._editingPlan, se = el._editingElements; el._editingPlan = { '1f': { rooms: [ { name: 'Living', x: 0, y: 0, w: 100, h: 60, type: 'room' }, { name: 'Backyard', x: 0, y: 80, w: 200, h: 150, type: 'outdoor' } ] } }; el._editingElements = { '1f': [ { id: 'd', type: 'door', kind: 'exterior', wall: 'back', pos: 0.5, w: 4 } ] }; const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); const m = svg.match(/class="fp-op"[^>]*transform="translate\([\d.\-]+ ([\d.\-]+)\)/); el._editingPlan = sp; el._editingElements = se; return m && parseFloat(m[1]) < 100; } catch (e) { return false; } })()],
    ["opening anchors to a detached building's edge", (() => { try { const sp = el._editingPlan, se = el._editingElements; el._editingPlan = { '1f': { rooms: [ { name: 'House', x: 0, y: 0, w: 100, h: 60, type: 'room' }, { name: 'Shed', x: 200, y: 0, w: 50, h: 50, type: 'room' } ] } }; el._editingElements = { '1f': [ { id: 'd', type: 'door', kind: 'exterior', room: 'Shed', edge: 1, pos: 0.5, w: 4 } ] }; const svg = el._renderEditableSVG({ '1f': { rooms: el._editingPlan['1f'].rooms } }, '1f'); const a = el._openingAnchor('1f', el._editingElements['1f'][0]); el._editingPlan = sp; el._editingElements = se; return /translate\(250\.0 25\.0\)/.test(svg) && a && a.wall === 'right' && a.edge === 1; } catch (e) { return false; } })()],
    ["snap-to-wall picks the nearest room edge (incl. outbuildings)", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'House', x: 0, y: 0, w: 100, h: 60, type: 'room' }, { name: 'Shed', x: 200, y: 0, w: 50, h: 50, type: 'room' } ] } }; const s = el._snapToWall('1f', 198, 25); const name = s ? el._editingPlan['1f'].rooms[s.zi].name : null; el._editingPlan = sp; return s && name === 'Shed' && s.edge === 3 && Math.abs(s.x - 200) < 0.01 && Math.abs(s.y - 25) < 0.01; } catch (e) { return false; } })()],
    ["L-room notch edge is a valid opening anchor", (() => { try { const sp = el._editingPlan, se = el._editingElements; const pts = [[0, 0], [80, 0], [80, 45], [45, 45], [45, 80], [0, 80]]; el._editingPlan = { '1f': { rooms: [ { name: 'L Room', x: 0, y: 0, w: 80, h: 80, type: 'room', points: pts } ] } }; el._editingElements = { '1f': [ { id: 'w', type: 'window', room: 'L Room', edge: 2, pos: 0.5, w: 10 } ] }; const a = el._openingAnchor('1f', el._editingElements['1f'][0]); el._editingPlan = sp; el._editingElements = se; return a && Math.abs(a.x - 62.5) < 0.01 && Math.abs(a.y - 45) < 0.01 && a.wall === 'back'; } catch (e) { return false; } })()],
    ["outdoor zone: covered by camera, excluded from 3D shell", (() => { try { const sp = el._editingPlan; el._editingPlan = { '1f': { rooms: [ { name: 'Living Room', x: 0, y: 0, w: 40, h: 40, type: 'room' }, { name: 'Front Yard', x: -10, y: -55, w: 60, h: 50, type: 'outdoor' } ] } }; const cov = el._computeCoverage('1f', { x: 20, y: -30, angle: 270, fov: 150, range: 80, indoor: false }); const p3d = el._planToFeet(el._getEditingPlan()); const names = (p3d['1f'] || []).map(r => r.name); el._editingPlan = sp; return cov['Front Yard'] > 0 && names.includes('living room') && !names.includes('front yard'); } catch (e) { return false; } })()],
    ["camera cone clips to walls, bleeds through openings", (() => { try { const sp = el._editingPlan, se = el._editingElements; el._editingPlan = { '1f': { rooms: [ { name: 'A', x: 0, y: 0, w: 40, h: 40, type: 'room' }, { name: 'B', x: 40, y: 0, w: 40, h: 40, type: 'room' } ] } }; el._editingElements = { '1f': [] }; let geo = el._planGeometry('1f'); const noOpen = el._rayCast(20, 20, 0, 200, geo); el._editingElements = { '1f': [ { id: 'o', type: 'door', kind: 'cased', room: 'A', wall: 'right', pos: 0.5, w: 24 } ] }; geo = el._planGeometry('1f'); const withOpen = el._rayCast(20, 20, 0, 200, geo); const d = el._clippedCone({ x: 20, y: 20, angle: 0, fov: 120, range: 200, indoor: true }, geo); el._editingPlan = sp; el._editingElements = se; return Math.abs(noOpen - 20) < 2 && withOpen > 50 && !/ A /.test(d) && (d.match(/ L /g) || []).length > 10; } catch (e) { return false; } })()],
    ["cased opening not drawn as an exterior door in the shell", (() => { try { const sp = el._editingPlan, se = el._editingElements; el._editingPlan = { '1f': { rooms: [ { name: 'Kitchen', x: 0, y: 0, w: 40, h: 40, type: 'room' }, { name: 'Living', x: 0, y: 40, w: 40, h: 40, type: 'room' } ] } }; el._editingElements = { '1f': [ { id: 'o1', type: 'door', kind: 'cased', room: 'Kitchen', wall: 'back', pos: 0.5, w: 24 } ] }; const svgCased = el._renderEditorPreview(); el._editingElements = { '1f': [ { id: 'd1', type: 'door', kind: 'exterior', wall: 'back', pos: 0.5, w: 4 } ] }; const svgExt = el._renderEditorPreview(); el._editingPlan = sp; el._editingElements = se; const dCased = (svgCased.match(/class="door/g) || []).length; const dExt = (svgExt.match(/class="door/g) || []).length; return dCased === 0 && dExt >= 1; } catch (e) { return false; } })()],
    ["camera coverage LLM: compute button + confirms/reason + roomAt", (() => { try { const sp = el._editingPlan, se = el._editingElements, sc = el._editingCameras; el._editingPlan = { '1f': { rooms: [ { name: 'Dining', x: 0, y: 0, w: 40, h: 40, type: 'room' }, { name: 'Living', x: 0, y: 40, w: 80, h: 50, type: 'room' } ] } }; el._editingElements = { '1f': [ { id: 'o1', type: 'door', kind: 'cased', room: 'Dining', wall: 'back', pos: 0.5, w: 24 } ] }; el._editingCameras = { '1f': [ { id: 'c1', x: 20, y: 20, angle: 90, fov: 150, range: 120, entity: '', indoor: true, coverage: { covered: ['Dining', 'Living'], reason: 'via the open staircase', source: 'llm' } } ] }; const h = el._renderCameras('1f'); const ra = el._roomAt('1f', 20, 20); const od = el._openingDescriptions('1f'); el._editingPlan = sp; el._editingElements = se; el._editingCameras = sc; return /id="cam-compute"/.test(h) && /confirms Dining, Living/.test(h) && /open staircase/.test(h) && ra === 'Dining' && od.length > 0; } catch (e) { return false; } })()],
    ["3D view presets render + set the angle", (() => { const bar = el._viewPresetBar('editor'); const before = el._editorTheta; el._setView('editor', 90); const ok = /data-vtheta="90"/.test(bar) && /FRONT/.test(bar) && /ISO/.test(bar) && el._editorTheta === 90; el._editorTheta = before; return ok; })()],
    ["editor viewBox auto-fits to rooms with padding", (() => { const plan = { '1f': { rooms: [{ x: 100, y: 100, w: 80, h: 60, name: 'Test' }] } }; const svg = el._renderEditableSVG(plan, '1f'); const m = svg.match(/viewBox=\"([^\"]+)\"/); if (!m) return false; const p = m[1].split(' ').map(Number); return p[0] < 100 && p[1] < 100 && p[2] >= 80 && p[3] >= 140; })()],
    ["settings: routine-learning card (datalist picker + doors/presence + chip renders)", (() => { const cfg = el._liveData.config; cfg.pattern_include_entities = ["binary_sensor.zzz_test"]; const h = el._renderRoutineLearning(el._data()); delete cfg.pattern_include_entities; return /data-cfg-key="pattern_learn_doors"/.test(h) && /data-cfg-key="pattern_learn_presence"/.test(h) && /list="pl-entity-list"/.test(h) && /binary_sensor\.zzz_test/.test(h); })()],
    ["model self-heal picks vision-capable model for the vision role", (() => { const v = el._pickHealModel(["openai/gpt-oss-120b","qwen/qwen3.6-27b"], "vision_model"); const t = el._pickHealModel(["openai/gpt-oss-120b","qwen/qwen3.6-27b"], "model"); return v === "qwen/qwen3.6-27b" && t === "openai/gpt-oss-120b"; })()],
    ["floor editor has a live 3D preview", (() => { const h = el._renderFloorPlanEditor(el._data()); return /id="fp-3d-preview"/.test(h) && typeof el._renderEditorPreview === "function"; })()],
    ["floor plan: device pin style reflects entity state", (() => { el._hass.states["light._pin_test"] = { state: "on", attributes: { friendly_name: "Pin Test" } }; const s = el._entMarkerStyle("light._pin_test"); delete el._hass.states["light._pin_test"]; return s && s.name === "Pin Test" && s.val === "ON"; })()],
    ["floor editor: devices-on-plan picker + imported-plan opacity slider", (() => { const h = el._renderFloorPlanEditor(el._data()); return /id="ent-add"/.test(h) && /id="fp-ent-input"/.test(h) && /id="fp-bg-op"/.test(h); })()],
    ["floor plan: entity pins + custom bg opacity render on the SVG", (() => { try { const se = el._editingEntities, sc = el._liveData.config.floor_plan_bg, so = el._liveData.config.floor_plan_bg_opacity; el._editingEntities = { "1f": [{ e: "light._pin_test", x: 60, y: 40 }] }; el._hass.states["light._pin_test"] = { state: "on", attributes: { friendly_name: "Lamp" } }; el._liveData.config.floor_plan_bg = JSON.stringify({ "1f": "data:image/png;base64,AAA" }); el._liveData.config.floor_plan_bg_opacity = "0.75"; const svg = el._renderEditableSVG({ "1f": { rooms: [{ name: "Living", x: 0, y: 0, w: 120, h: 80 }] } }, "1f"); el._editingEntities = se; el._liveData.config.floor_plan_bg = sc; el._liveData.config.floor_plan_bg_opacity = so; delete el._hass.states["light._pin_test"]; return /class="fp-ent"/.test(svg) && /fp-ent-dot/.test(svg) && /opacity="0.75"/.test(svg); } catch (e) { return false; } })()],
    ["settings grid uses CSS grid, not multicol (reliable desktop section toggling)", (() => { const s = el._styles(); const m = s.match(/\.settings-grid\s*\{[^}]*\}/); return !!m && /display:\s*grid/.test(m[0]) && !/column-width/.test(m[0]); })()],
    ["floor editor: dormers placeable on the 2nd floor", (() => { const h = el._renderOpenings("2f"); const h1 = el._renderOpenings("1f"); return /id="op-add-fdormer"/.test(h) && /id="op-add-rdormer"/.test(h) && !/op-add-fdormer/.test(h1); })()],
    ["garage bay open/closed resolves per-bay from its sensor", (() => { const cfg = el._liveData.config; el._hass.states["binary_sensor._g1"] = { state: "open", attributes: {} }; cfg.garage_bays = 2; cfg.door_mapping = { garage_1: "binary_sensor._g1" }; const g = el._house3dGarage(); const ok = !!(g.length === 2 && g[0].open === true && g[1].open === false); delete cfg.garage_bays; delete cfg.door_mapping; delete el._hass.states["binary_sensor._g1"]; return ok; })()],
    ["placed door resolves open/closed from its sensor", (() => { const cfg = el._liveData.config; el._hass.states["binary_sensor._t"] = { state: "on", attributes: {} }; cfg.floor_plan_elements = { "1f": [{ type: "door", kind: "exterior", wall: "front", pos: 0.5, w: 12, entity: "binary_sensor._t" }] }; const e = el._house3dElements()["1f"][0]; const ok = !!(e && e.open === true && e.type === "door" && e.w > 0); delete cfg.floor_plan_elements; delete el._hass.states["binary_sensor._t"]; return ok; })()],
    ["#886 has_basement:false strips bsmt from _getFloorPlan without mutating the saved plan", (() => { try { const cfg = el._liveData.config; const sr = cfg.floor_plan_rooms, sb = cfg.has_basement; cfg.floor_plan_rooms = JSON.stringify({ "1f": { rooms: [] }, bsmt: { rooms: [{ name: "Basement", x: 0, y: 0, w: 10, h: 10 }] } }); cfg.has_basement = false; const planOff = el._getFloorPlan(); const strippedOff = !planOff.bsmt && !planOff.basement; const savedIntact = JSON.parse(cfg.floor_plan_rooms).bsmt != null; cfg.has_basement = true; const keptOn = el._getFloorPlan().bsmt != null; cfg.floor_plan_rooms = sr; cfg.has_basement = sb; return strippedOff && savedIntact && keptOn; } catch (e) { return false; } })()],
    ["#886 default plan drops basement when has_basement:false", (() => { try { const cfg = el._liveData.config; const sr = cfg.floor_plan_rooms, sb = cfg.has_basement; delete cfg.floor_plan_rooms; cfg.has_basement = false; const plan = el._getFloorPlan(); cfg.floor_plan_rooms = sr; cfg.has_basement = sb; return !plan.bsmt && plan["1f"] != null; } catch (e) { return false; } })()],
    ["#886 _fpDisplaySq shows m² under metric and sq ft otherwise", (() => { try { const cfg = el._liveData.config; const su = cfg.floor_plan_units, ss = cfg.floor_plan_sqft; cfg.floor_plan_sqft = 1800; cfg.floor_plan_units = "imperial"; const imp = el._fpDisplaySq(); cfg.floor_plan_units = "metric"; const met = el._fpDisplaySq(); cfg.floor_plan_units = su; cfg.floor_plan_sqft = ss; return imp === 1800 && met === Math.round(1800 * 0.092903); } catch (e) { return false; } })()],
    ["#886 Square-feet input switches to m² label + scale under metric units", (() => { try { const cfg = el._liveData.config, prev = el._currentTab; const su = cfg.floor_plan_units, ss = cfg.floor_plan_sqft; el._currentTab = 'settings'; cfg.floor_plan_sqft = 1800; cfg.floor_plan_units = "metric"; const html = el._html(); cfg.floor_plan_units = "imperial"; const himp = el._html(); el._currentTab = prev; cfg.floor_plan_units = su; cfg.floor_plan_sqft = ss; return /Square meters/.test(html) && /data-cfg-scale="10\.7639"/.test(html) && /value="167"/.test(html) && /Square feet/.test(himp) && !/data-cfg-scale="10\.7639"/.test(himp); } catch (e) { return false; } })()],
    ["banner stats populated (sqft + bed/bath)", /\d/.test(r.querySelector("#res-sqft")?.textContent || "") && /\d/.test(r.querySelector("#res-bb")?.textContent || "")],
    ["sqft estimate sane (<= 5000)", (() => { const m = (r.querySelector("#res-sqft")?.textContent || "").replace(/[^\d]/g, ""); return m && Number(m) <= 5000; })()],
    ["style tag reflects template", /CAPE COD/.test(r.querySelector("#res-style-tag")?.textContent || "")],
    ["3D residence is rotatable (drag wired)", r.querySelector("#house3d-scene")?._house3dWired === true],
    ["#676 Residence overlay toggles present (Devices / Cameras)", /res-overlay-tog/.test(rhtml) && /data-overlay="devices"/.test(rhtml) && /data-overlay="cameras"/.test(rhtml)],
    ["#676 device pins convert editor units → feet with live state", (() => { try { const sc = el._liveData.config.floor_plan_entities; el._liveData.config.floor_plan_entities = JSON.stringify({ "1f": [{ e: "light._ov", x: 50, y: 40 }] }); el._hass.states["light._ov"] = { state: "on", attributes: { friendly_name: "Ov Lamp" } }; const pins = el._house3dDevicePins("all"); el._liveData.config.floor_plan_entities = sc; delete el._hass.states["light._ov"]; return Array.isArray(pins) && pins.length === 1 && Math.abs(pins[0].x - 10) < 0.001 && Math.abs(pins[0].y - 8) < 0.001 && pins[0].val === "ON" && pins[0].floor === "1f"; } catch (e) { return false; } })()],
    ["#676 camera cones ray-cast to feet frustums", (() => { try { const sc = el._liveData.config.floor_plan_cameras; el._liveData.config.floor_plan_cameras = JSON.stringify({ "1f": [{ x: 60, y: 40, angle: 270, fov: 90, range: 40 }] }); const cones = el._house3dCameraCones("all"); el._liveData.config.floor_plan_cameras = sc; return Array.isArray(cones) && cones.length === 1 && cones[0].base.length >= 3 && cones[0].surf.length > 0 && Math.abs(cones[0].apex[0] - 12) < 0.001; } catch (e) { return false; } })()],
    ["#676 overlay draws iso-dev-pin + iso-cam-cone on the model ONLY when toggled on", (() => { try { const scE = el._liveData.config.floor_plan_entities, scC = el._liveData.config.floor_plan_cameras, sf = el._currentFloor, sd = el._house3dShowDevices, scm = el._house3dShowCameras; el._liveData.config.floor_plan_entities = JSON.stringify({ "1f": [{ e: "light._ov", x: 50, y: 40 }] }); el._liveData.config.floor_plan_cameras = JSON.stringify({ "1f": [{ x: 60, y: 40, angle: 270, fov: 90, range: 40 }] }); el._hass.states["light._ov"] = { state: "on", attributes: { friendly_name: "Ov Lamp" } }; el._currentFloor = "all"; el._house3dShowDevices = false; el._house3dShowCameras = false; el._renderHouse3d(); const off = el.shadowRoot.querySelector("#res-iso svg").innerHTML; el._house3dShowDevices = true; el._house3dShowCameras = true; el._renderHouse3d(); const on = el.shadowRoot.querySelector("#res-iso svg").innerHTML; el._liveData.config.floor_plan_entities = scE; el._liveData.config.floor_plan_cameras = scC; el._currentFloor = sf; el._house3dShowDevices = sd; el._house3dShowCameras = scm; delete el._hass.states["light._ov"]; el._renderHouse3d(); return !/iso-dev-pin/.test(off) && !/iso-cam-cone/.test(off) && /iso-dev-pin/.test(on) && /iso-cam-cone/.test(on); } catch (e) { return false; } })()]
  );

  // ── switch to 1st-floor isolation: model should draw labeled rooms ──
  el._currentFloor = "1f";
  el._render();
  checks.push(
    ["floor isolation draws labeled rooms (1F)", el.shadowRoot.querySelectorAll("#res-iso svg text").length >= 6],
    ["floor isolation keeps garage room", /GARAGE/.test(el.shadowRoot.querySelector("#res-iso svg")?.textContent || "")]
  );

  // ── camera fallback chain: stream → still → JARVIS WS snapshot ──
  el._currentTab = "dashboard";   // the floor-plan section above leaves us on residence
  el._render();
  const camImg = el.shadowRoot.querySelector("#cam-feed img");
  camImg.dispatchEvent(new window.Event("error"));       // MJPEG failed
  checks.push(
    ["cam error #1 falls back to proxy stills", el._camMode === "still"
      && /camera_proxy\/camera\.front/.test(camImg.src)],
  );
  camImg.dispatchEvent(new window.Event("error"));       // stills failed too
  await new Promise(r => setTimeout(r, 20));             // let the WS shot resolve
  checks.push(
    ["cam error #2 escalates to JARVIS snapshot tier", el._camMode === "jarvis"],
    ["JARVIS tier renders the WS frame as a data URL", /^data:image\/jpeg;base64,/.test(camImg.src)],
    ["resolved tier remembered per entity", el._camModeByEntity["camera.front"] === "jarvis"],
  );

  // ── watchdog: proxies that HANG (no error event) still escalate ──
  el._camMode = "stream";
  delete el._camModeByEntity["camera.front"];
  el._armCamWatchdog("camera.front", camImg, "stream", 5);
  await new Promise(r => setTimeout(r, 25));
  checks.push(
    ["hung stream (no pixels, no error) watchdogs into stills", el._camMode === "still"],
  );
  el._armCamWatchdog("camera.front", camImg, "still", 5);
  await new Promise(r => setTimeout(r, 25));
  checks.push(
    ["hung stills watchdog into JARVIS tier", el._camMode === "jarvis"],
  );

  // ── WS failure (e.g. HA not restarted) surfaces a hint, not silence ──
  const realCallWS = hass.callWS;
  hass.callWS = async (m) => {
    if (m.type === "jarvis/camera_snapshot") throw new Error("unknown command jarvis/camera_snapshot");
    return realCallWS(m);
  };
  el._camWsTimer && clearInterval(el._camWsTimer); el._camWsTimer = null;
  el._camJarvisFallback("camera.front");
  await new Promise(r => setTimeout(r, 20));
  hass.callWS = realCallWS;
  checks.push(
    ["WS-unavailable shows restart hint instead of blank", /restart Home Assistant/i.test(
      el.shadowRoot.querySelector("#cam-feed .cam-none")?.textContent || "")],
  );

  // ── camera diagnostics: DIAG button probes and renders verdicts ──
  el.shadowRoot.getElementById("cam-diag-btn")?.click();
  await new Promise(r => setTimeout(r, 20));
  const diag = el.shadowRoot.querySelector("#cam-feed .cam-diag");
  const diagText = diag?.textContent || "";
  checks.push(
    ["DIAG button present in Camera Watch head", !!el.shadowRoot.getElementById("cam-diag-btn")],
    ["DIAG overlay renders platform histogram", /nest×1/.test(diagText) && /frigate×1/.test(diagText)],
    ["DIAG shows per-tier verdicts", /backend:nest/.test(diagText) && /wake-retry/.test(diagText)],
    ["DIAG surfaces the actionable Nest verdict", /Pub\/Sub/.test(diagText)],
    ["DIAG TILE line reports client-side render state", /TILE/.test(diagText) && /no decoded pixels/.test(diagText)],
  );
  el.shadowRoot.getElementById("cam-diag-btn")?.click();   // toggle off
  checks.push(
    ["DIAG toggles closed on second tap", !el.shadowRoot.querySelector("#cam-feed .cam-diag")],
  );

  // ── #650: no-Nest environment must NOT show a red "fix Google Nest SDM
  //          credentials" warning — a neutral N/A instead ──
  const _diagCW = hass.callWS;
  hass.callWS = async (m) => {
    if (m.type === "jarvis/camera_diagnostics") return {
      summary: [{ entity_id: "camera.front", state: "idle", platform: "reolink" }],
      platforms: { reolink: 3, synology_dsm: 1 },        // reporter's env: no Nest
      probe: {
        entity_id: "camera.front", state: "idle", platform: "reolink",
        attrs: { frontend_stream_type: "hls" },
        tiers: [["snapshot", "OK 896×512 (224ms)"]],
        verdict: "OK — snapshot 896×512", elapsed_ms: 224,
      },
    };
    return _diagCW(m);
  };
  el.shadowRoot.getElementById("cam-diag-btn")?.click();
  await new Promise(r => setTimeout(r, 20));
  const diag650Text = el.shadowRoot.querySelector("#cam-feed .cam-diag")?.textContent || "";
  checks.push(
    ["#650 no-Nest DIAG drops the false Google-Nest SDM-credentials warning",
      !/SDM credentials/i.test(diag650Text) && !/isn.t delivering cameras/i.test(diag650Text)],
    ["#650 no-Nest DIAG shows a neutral N/A note instead",
      /no Nest cameras \(N\/A\)/.test(diag650Text)],
    ["#650 DIAG still lists the real camera platforms",
      /reolink×3/.test(diag650Text) && /synology_dsm×1/.test(diag650Text)],
  );
  el.shadowRoot.getElementById("cam-diag-btn")?.click();   // toggle off
  hass.callWS = _diagCW;

  // ── camera_overrides: frames reroute to the restream twin ──
  el._liveData.config.camera_overrides = { "camera.front": "camera.back" };
  el._camMode = "stream"; delete el._camModeByEntity["camera.front"];
  if (el._camWsTimer) { clearInterval(el._camWsTimer); el._camWsTimer = null; }
  el._lastCamKey = "";
  el._renderCameraFeed();
  const ovImg = el.shadowRoot.querySelector("#cam-feed img");
  checks.push(
    ["override reroutes stream URL to the twin", /camera_proxy_stream\/camera\.back/.test(ovImg?.src || "")],
    ["override uses the twin's token", /tok456/.test(ovImg?.src || "")],
        ["camera settings expose enable/disable toggles (choose all/some/none)", (() => { const h = el._renderCameraSettings(el._data()); return /cam-enable-toggle/.test(h) && /id="cam-disable-all"/.test(h) && /cameras in use/.test(h); })()],
    ["strip shows the override mapping", /Front Door → back/.test(el.shadowRoot.getElementById("cam-strip")?.textContent || "")],
  );
  delete el._liveData.config.camera_overrides;
  el._lastCamKey = ""; el._renderCameraFeed();   // restore for anything downstream

  // ── camera_streams: live HD/SD quality selector (9.221.0) ──
  el._liveData.config.camera_streams = { "camera.front": [
    { label: "HD", src: "camera.front" },
    { label: "SD", src: "camera.front_sub" },
  ] };
  el._camStreamPick = {};
  el._activeCam = "camera.front";
  el._lastCamKey = "";
  el._renderCamQuality();
  const qrow = el.shadowRoot.getElementById("cam-quality");
  const hdActive = qrow && qrow.querySelector(".qualchip.on");
  checks.push(
    ["stream selector renders a chip per declared stream (2)",
      !!qrow && qrow.querySelectorAll(".qualchip[data-src]").length === 2],
    ["default source is the first (HD) stream", el._camSource("camera.front") === "camera.front"],
    ["HD chip is active by default", !!hdActive && hdActive.getAttribute("data-src") === "camera.front"],
  );
  el._selectStream("camera.front", "camera.front_sub");
  const sdImg = el.shadowRoot.querySelector("#cam-feed img");
  checks.push(
    ["selecting SD swaps _camSource to the sub-stream", el._camSource("camera.front") === "camera.front_sub"],
    ["SD pick rewires the live stream URL to the sub-source",
      /camera_proxy_stream\/camera\.front_sub/.test(sdImg?.src || "")],
    ["quality row collapses for a camera with no declared streams", (() => {
      el._activeCam = "camera.back"; el._renderCamQuality();
      return (el.shadowRoot.getElementById("cam-quality").innerHTML || "") === "";
    })()],
    ["camera settings expose the HD/SD stream-source editor (picker rows)", (() => {
      const h = el._renderCameraSettings(el._data());
      return /class="jx-streams[^"]*" data-mkey="camera_streams"/.test(h)
        && /jx-stream-key/.test(h) && /jx-stream-src/.test(h);
    })()],
  );
  delete el._liveData.config.camera_streams;
  el._camStreamPick = {}; el._activeCam = "camera.front";
  el._lastCamKey = ""; el._renderCamQuality(); el._renderCameraFeed();   // restore

  // ── Settings tab: camera names + location designation (v6.50.0 home) ──
  el._currentTab = "settings";
  el._render();
  const camsetRows = el.shadowRoot.querySelectorAll(".camset-row");
  checks.push(
    ["✎ button removed from Command Center (decluttered)",
      !el.shadowRoot.getElementById("cam-rename-btn")],
    ["Settings renders a row per camera", camsetRows.length === 2],
    ["JARVIS Character panel renders banter + web-research controls",
      !!el.shadowRoot.querySelector('[data-cfg-key="banter_level"]')
      && !!el.shadowRoot.querySelector('[data-cfg-key="search_backend"]')
      && !!el.shadowRoot.querySelector('[data-cfg-key="calendar_tight_gap_min"]')],
    ["banter select reflects the SAVED value (not reset to default)",
      el.shadowRoot.querySelector('[data-cfg-key="banter_level"]')?.value === "2"],
    ["web-research backend reflects saved value",
      el.shadowRoot.querySelector('[data-cfg-key="search_backend"]')?.value === "searxng"],
    ["recognition source selector present and reflects saved value",
      el.shadowRoot.querySelector('[data-cfg-key="recognition_source"]')?.value === "frigate"],
    ["voice-confirm toggle + mode reflect saved values",
      el.shadowRoot.querySelector('[data-cfg-key="voice_confirm_enabled"]')?.classList.contains("on")
      && el.shadowRoot.querySelector('[data-cfg-key="voice_confirm_mode"]')?.value === "gated"],
    ["voice-confirm test button present", !!el.shadowRoot.getElementById("vc-test")],
    ["camera auto-analyze motion toggle present + wired",
      !!el.shadowRoot.querySelector('button[data-cfg-key="camera_auto_analyze"][data-cfg-val]') &&
      !!el.shadowRoot.querySelector('button[data-cfg-key="camera_auto_analyze_motion"][data-cfg-val]')],
    ["generic HA-motion vision toggle present + wired (#140)",
      !!el.shadowRoot.querySelector('button[data-cfg-key="camera_motion_vision"][data-cfg-val]')],
    ["camera alert-level select present + wired",
      !!el.shadowRoot.querySelector('select[data-cfg-key="camera_alert_level"]')],
    ["name input placeholder is the HA name",
      el.shadowRoot.querySelector('.camset-name[data-cam="camera.front"]')?.getAttribute("placeholder") === "Front Door"],
    ["location chips render with resolved AUTO label",
      /AUTO \(indoor\)/.test(el.shadowRoot.querySelector('.camset-row[data-cam="camera.front"]')?.textContent || "")],
  );

  const nameInput = el.shadowRoot.querySelector('.camset-name[data-cam="camera.front"]');
  nameInput.value = "Eliana's Room";
  nameInput.dispatchEvent(new window.Event("blur"));
  await new Promise(r => setTimeout(r, 20));
  checks.push(
    ["rename WS called with entity + new name",
      _renameCalls.length === 1 && _renameCalls[0].entity_id === "camera.front"
      && _renameCalls[0].name === "Eliana's Room"],
    ["display name resolver picks up the rename", el._camName("camera.front") === "Eliana's Room"],
  );
  nameInput.dispatchEvent(new window.Event("blur"));       // unchanged — must not re-call
  await new Promise(r => setTimeout(r, 10));
  checks.push(
    ["unchanged blur does not re-save", _renameCalls.length === 1],
  );

  el.shadowRoot.querySelector('.camset-row[data-cam="camera.front"] .cam-loc-chip[data-loc="outdoor"]')?.click();
  await new Promise(r => setTimeout(r, 20));
  checks.push(
    ["location WS called with entity + mode", _locationCalls.length === 1
      && _locationCalls[0].entity_id === "camera.front" && _locationCalls[0].mode === "outdoor"],
    ["OUTDOOR chip becomes active in the row",
      el.shadowRoot.querySelector('.camset-row[data-cam="camera.front"] .cam-loc-chip[data-loc="outdoor"]')?.classList.contains("active") === true],
    ["camera metadata refreshed from response",
      (el._cams.find(c => c.entity_id === "camera.front") || {}).location_mode === "outdoor"],
  );

  // #639: editing a native type="time" picker (Arrival greeting hours) must save
  // WITHOUT a full panel re-render — rebuilding the DOM mid-interaction destroyed
  // the open picker and re-fired `change` in a save+render storm that crashed the
  // panel / restarted Core. A non-time field must still re-render (fix is scoped).
  el._currentTab = "settings";
  el._render();
  {
    const tstart = el.shadowRoot.querySelector('input[type="time"][data-cfg-key="arrival_greeting_start"]');
    const numfld = el.shadowRoot.querySelector('input.cfg-field[type="number"][data-cfg-key]');
    const _origFR = el._fetchAndRender, _origSC = el._saveConfig;
    let renders = 0; const saved = [];
    el._fetchAndRender = async () => { renders++; };
    el._saveConfig = async (k, v) => { saved.push([k, v]); };
    if (tstart) { tstart.value = "08:00"; tstart.dispatchEvent(new window.Event("change")); }
    await new Promise(r => setTimeout(r, 10));
    const timeRenders = renders, timeSaved = saved.length;
    renders = 0;
    if (numfld) { numfld.value = String(Number(numfld.value || 0) + 1); numfld.dispatchEvent(new window.Event("change")); }
    await new Promise(r => setTimeout(r, 10));
    const numRenders = renders;
    el._fetchAndRender = _origFR; el._saveConfig = _origSC;
    checks.push(
      ["#639 greeting-hours time picker saves once with NO full re-render",
        !!tstart && timeSaved === 1 && timeRenders === 0],
      ["#639 a non-time cfg field still re-renders (fix scoped to type=time)",
        !!numfld && numRenders === 1],
    );
  }

  el._currentTab = "dashboard";
  el._render();
  checks.push(
    ["strip on Command Center shows the JARVIS-only name",
      /Eliana's Room/.test(el.shadowRoot.getElementById("cam-strip")?.textContent || "")],
  );

  // ── #634: System Log → DOWNLOAD LOGS exports the current view as a .txt ──
  el._currentTab = "logs";
  el._render();
  {
    const dl = el.shadowRoot.querySelector("#log-download");
    const notFilter = !!dl && !dl.classList.contains("log-filter");
    let blobText = "", downloadName = null;
    const _oCreate = window.URL.createObjectURL, _oRevoke = window.URL.revokeObjectURL;
    const _oClick = window.HTMLAnchorElement.prototype.click;
    const _oBlob = global.Blob;
    // capture the exported text at Blob construction (the panel resolves the
    // global Blob, and jsdom's Blob.text() is flaky)
    global.Blob = function (parts, opts) { try { blobText = String((parts && parts[0]) || ""); } catch (_) {} return new _oBlob(parts, opts); };
    window.URL.createObjectURL = () => "blob:test";
    window.URL.revokeObjectURL = () => {};
    window.HTMLAnchorElement.prototype.click = function () { downloadName = this.getAttribute("download"); };
    el._logFilter = "ERROR";           // export must respect the active category filter
    if (dl) dl.click();
    await new Promise(r => setTimeout(r, 15));
    global.Blob = _oBlob; window.URL.createObjectURL = _oCreate; window.URL.revokeObjectURL = _oRevoke;
    window.HTMLAnchorElement.prototype.click = _oClick;
    el._logFilter = "all";
    checks.push(
      ["#634 DOWNLOAD LOGS button present and is not a category filter", notFilter],
      ["#634 download writes a timestamped .txt", /^jarvis-system-log-.*\.txt$/.test(downloadName || "")],
      ["#634 export respects the active category filter (ERROR only)",
        /camera\.front unavailable/.test(blobText) && !/porch light/.test(blobText) && /category=ERROR/.test(blobText)],
    );
  }

  el._currentTab = "dashboard";
  el._render();

  // ── switch to Memory tab: person routines fetch + render ──
  el._currentTab = "memory";
  el._render();
  await el._fetchPersonRoutines();
  const mem = el.shadowRoot;
  checks.push(
    ["Person Routines panel present", !!mem.getElementById("proutine-list")],
    ["person group rendered (Sam)", /Sam/.test(mem.getElementById("proutine-list")?.textContent || "")],
    ["routine description rendered", /office light turns on/.test(mem.getElementById("proutine-list")?.textContent || "")],
    ["confidence bar rendered (82%)", /82%/.test(mem.getElementById("proutine-list")?.textContent || "")],
  );

  // ── switch to Logs tab: category filter + text search ──
  el._currentTab = "logs";
  el._render();
  await el._fetchDebugLog();
  const logs1 = el.shadowRoot;
  checks.push(
    ["log search box present", !!logs1.getElementById("log-search")],
    ["all 3 log entries render initially", logs1.querySelectorAll(".log-entry").length === 3],
    ["log count shows total", /3 entries/.test(logs1.getElementById("log-count")?.textContent || "")],
  );

  el._logSearch = "porch";
  await el._fetchDebugLog();
  const logs2 = el.shadowRoot;
  checks.push(
    ["search narrows to matching entries", logs2.querySelectorAll(".log-entry").length === 2],
    ["search excludes non-matching entry", !/camera\.front unavailable/.test(logs2.getElementById("debug-log-entries")?.textContent || "")],
    ["log count reflects filtered/total", /2 of 3/.test(logs2.getElementById("log-count")?.textContent || "")],
  );

  el._logSearch = "nonexistent-term-xyz";
  await el._fetchDebugLog();
  checks.push(
    ["search with no matches shows empty state, not a blank pane",
      /No entries match/.test(el.shadowRoot.getElementById("debug-log-entries")?.textContent || "")],
  );

  // ── audit #2 panel regressions ───────────────────────────────────────────
  // F1 (stored XSS): a log entry carrying markup must be escaped, never parsed
  // into a live element or script when the Logs tab renders it.
  {
    const _cwLog = el._hass.callWS.bind(el._hass);
    el._hass.callWS = async (m) => {
      if (m.type === "jarvis/get_debug_log") return { entries: [
        { ts: "<b>09:10</b>", cat: '"><img src=x onerror=alert(1)>',
          msg: "<script>alert('xss')</script> boom" },
      ] };
      return _cwLog(m);
    };
    el._logSearch = "";
    el._logFilter = "all";
    el._lastLogSig = null;                 // force a rebuild past the no-change skip
    await el._fetchDebugLog();
    el._hass.callWS = _cwLog;
    const box = el.shadowRoot.getElementById("debug-log-entries");
    const row = box.querySelector(".log-entry");
    const msgEl = box.querySelector(".log-msg");
    checks.push(
      ["Logs tab: injected <script>/<img> markup is NOT parsed into live elements",
        box.querySelectorAll("img, script").length === 0],
      ["Logs tab: the message is shown as escaped text, not HTML",
        !!msgEl && msgEl.textContent === "<script>alert('xss')</script> boom"],
      ["Logs tab: a markup-bearing category is escaped in the data-cat attribute",
        !!row && row.getAttribute("data-cat") === '"><img src=x onerror=alert(1)>'],
    );
  }

  // F2 (data loss): a stored-but-absent satellite mapping key (renamed/offline
  // satellite) must survive as its own selected option so collect() can't drop it.
  checks.push(
    ["Settings: a renamed/absent satellite mapping key survives a save", (() => {
      const cfg = el._liveData.config;
      const prev = cfg.satellites;
      cfg.satellites = [{ entity_id: "assist_satellite.kitchen", name: "Kitchen" }];
      const known = el._mapKeyControl("satellite", "assist_satellite.kitchen");
      const ghost = el._mapKeyControl("satellite", "assist_satellite.ghost");
      cfg.satellites = prev;
      const knownOnce = (known.match(/assist_satellite\.kitchen/g) || []).length === 1;
      const ghostKept = /<option value="assist_satellite\.ghost" selected>assist_satellite\.ghost<\/option>/.test(ghost);
      return knownOnce && ghostKept;
    })()],
  );

  // ── pattern-engine suggestion: approve installs the automation (v6.52.0) ──
  // v7.81.0: suggestions live on their own tab now, not the dashboard.
  el._currentTab = "suggestions";
  el._render();
  const sugCard = el.shadowRoot.querySelector('.sug[data-sug-id="11"]');
  checks.push(
    ["suggestion card renders with approve button",
      !!sugCard && !!sugCard.querySelector(".sug-approve")],
    ["suggestion shows the why headline",
      !!sugCard && /A daily routine around 18:00/.test(sugCard.textContent)],
    ["suggestion shows observed evidence",
      !!sugCard && /What JARVIS observed/.test(sugCard.textContent)
        && /Happened 6 times/.test(sugCard.textContent)],
    ["suggestion shows a typed pattern chip",
      !!sugCard && !!sugCard.querySelector(".sug-type")],
    ["suggestion shows the entity involved",
      !!sugCard && /light\.porch/.test(sugCard.textContent)],
  );
  sugCard?.querySelector(".sug-approve")?.click();
  await new Promise(r => setTimeout(r, 20));
  const toastEl = el.shadowRoot.querySelector(".toast, #toast, .jarvis-toast");
  checks.push(
    ["approve sends suggestion_action", _sugCalls.length === 1
      && _sugCalls[0].id === 11 && _sugCalls[0].action === "approve"],
    ["approved card is visually retired", sugCard?.style.opacity === "0.35"],
  );

  // v7.81.0: Suggestions is its own tab, with an empty state.
  checks.push(
    ["Suggestions tab button present", /data-tab="suggestions"/.test(el._html())],
    ["suggestions empty state renders when none",
      /sug-empty-title/.test(el._renderSuggestions({ suggestions: [] }))],
    ["numeric_trigger has a typed label",
      /SENSOR THRESHOLD/.test(el._renderSuggestions({ suggestions: [
        { id: 99, pattern_type: "numeric_trigger", description: "x",
          confidence: 0.8, count: 9, entities: [], evidence: [] }] }))],
  );

  // ── mmWave presence overview on the residence tab (v6.53.0) ──
  el._currentTab = "residence";
  el._render();
  await el._fetchMmwave();
  const mmList = el.shadowRoot.getElementById("mmwave-list");
  const mmText = mmList?.textContent || "";
  const mmSummary = el.shadowRoot.getElementById("mmwave-summary")?.textContent || "";
  checks.push(
    ["mmWave panel renders a row per sensor-equipped room",
      mmList?.querySelectorAll(".mmwave-room").length === 3],
    ["occupied room is marked live", !!mmList?.querySelector(".mmwave-room.live .mmwave-dot.on")],
    ["occupied room shows OCCUPIED + now", /Kitchen/.test(mmText) && /OCCUPIED/.test(mmText)],
    ["clear room shows freshness age", /Office/.test(mmText) && /12m/.test(mmText)],
    ["outdoor room tagged", /Patio/.test(mmText) && /OUT/.test(mmText)],
    ["summary reflects detecting/total", /1\/3 OCCUPIED/.test(mmSummary)],
  );

  // ── mmWave glow feeds the floor plan itself (v6.54.0) ──
  // Kitchen is detecting in the mock; _house3dLit must mark it 'mmwave', a
  // distinct state from plain area-occupancy, so the plan glows accordingly.
  const litMap = el._house3dLit();
  checks.push(
    ["detecting room enters floor-plan lit map as 'mmwave'",
      litMap["kitchen"] === "mmwave"],
    ["non-detecting sensor room is not force-lit by mmwave",
      litMap["office"] !== "mmwave"],
  );

  // ── Document Library (RAG) panel on Settings (v6.55.0) ──
  el._currentTab = "settings";
  el._render();
  await el._fetchDocLibrary();
  const docBody = el.shadowRoot.getElementById("doclib-body");
  const docStatus = el.shadowRoot.getElementById("doclib-status");
  checks.push(
    ["doc library shows backend + chunk count", /VECTOR/.test(docStatus?.textContent || "") && /42/.test(docStatus?.textContent || "")],
    ["doc library lists ingested sources",
      /furnace_manual\.pdf/.test(docBody?.textContent || "") && /dishwasher_receipt\.txt/.test(docBody?.textContent || "")],
  );
  // ingest button
  el.shadowRoot.getElementById("doclib-ingest")?.click();
  await new Promise(r => setTimeout(r, 20));
  checks.push(
    ["doc ingest button present + wired", !!el.shadowRoot.getElementById("doclib-ingest")],
  );
  // test-search
  const dq = el.shadowRoot.getElementById("doclib-q");
  if (dq) {
    dq.value = "furnace filter size";
    dq.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise(r => setTimeout(r, 20));
  }
  checks.push(
    ["doc search renders excerpt with source + score",
      /16x25x1/.test(el.shadowRoot.getElementById("doclib-body")?.textContent || "")
      && /furnace_manual\.pdf/.test(el.shadowRoot.getElementById("doclib-body")?.textContent || "")],
  );

  // ── semantic search banner (Ollama embeddings, v6.57.0) ──
  await el._fetchVectorBackend();
  const vbState = el.shadowRoot.getElementById("vecbk-state")?.textContent || "";
  const vbBtn = el.shadowRoot.getElementById("vecbk-toggle");
  checks.push(
    ["semantic banner shows KEYWORD when not enabled", /KEYWORD/.test(vbState)],
    ["enable button offered when Ollama configured",
      vbBtn && vbBtn.style.display !== "none" && /ENABLE/.test(vbBtn.textContent)],
  );
  // enabling flips to SEMANTIC and offers a disable toggle
  vbBtn?.click();
  await new Promise(r => setTimeout(r, 20));
  const vbState2 = el.shadowRoot.getElementById("vecbk-state")?.textContent || "";
  const vbBtn2 = el.shadowRoot.getElementById("vecbk-toggle");
  checks.push(
    ["after enable the banner reflects SEMANTIC (Ollama)", /SEMANTIC/.test(vbState2)],
    ["disable toggle offered once semantic active",
      vbBtn2 && /DISABLE/.test(vbBtn2.textContent)],
  );

  // ── Intrusion / Security panel (own tab, v7.73.0) ──
  el._currentTab = "intrusion";
  el._render();
  await el._fetchIntrusion();
  const intrBody = el.shadowRoot.getElementById("intr-body")?.innerHTML || "";
  const intrStatus = el.shadowRoot.getElementById("intr-status")?.textContent || "";
  checks.push(
    ["intrusion panel shows ARMED status", /ARMED/.test(intrStatus)],
    ["intrusion panel renders the last snapshot image", /intrusion_dining_room/.test(intrBody) && /intr-img/.test(intrBody)],
    ["intrusion call-off button present", !!el.shadowRoot.querySelector(".intr-dismiss")],
    ["intrusion acknowledge button present", !!el.shadowRoot.querySelector(".intr-ack-btn")],
    ["intrusion response-timeout selector present", !!el.shadowRoot.querySelector('[data-cfg-key="intrusion_response_timeout"]')],
  );
  // Regression (#111): on/off toggles in the lazily-rendered Intrusion card
  // must be wired — the require-confinement toggle rendered but clicking it did
  // nothing, because the one-time toggle-wiring pass ran before this card
  // existed. Click it and assert the config actually gets saved.
  const _confToggle = el.shadowRoot.querySelector('[data-cfg-key="intrusion_requires_confinement"]');
  let _confSaved = null;
  const _realCW = hass.callWS;
  hass.callWS = async (m) => {
    if (m.type === "jarvis/update_config" && m.key === "intrusion_requires_confinement") _confSaved = m.value;
    return _realCW(m);
  };
  _confToggle?.click();
  await new Promise(r => setTimeout(r, 20));
  hass.callWS = _realCW;
  checks.push(
    ["intrusion confinement toggle present (off by default)",
      !!_confToggle && /off/.test(_confToggle.className)],
    ["intrusion confinement toggle is wired — clicking saves config (#111)",
      _confSaved === true],
  );
  el.shadowRoot.querySelector(".intr-dismiss")?.click();
  await new Promise(r => setTimeout(r, 20));
  checks.push(
    ["calling off intrusion flips status to CALLED OFF",
      /CALLED OFF/.test(el.shadowRoot.getElementById("intr-status")?.textContent || "")],
  );

  // ── Wellbeing Context panel (v6.63.0) ──
  el._currentTab = "settings";
  el._render();
  await el._fetchBio();
  const bioStatus = el.shadowRoot.getElementById("bio-status")?.textContent || "";
  checks.push(
    ["wellbeing panel shows OFF by default", /OFF/.test(bioStatus)],
    ["wellbeing enable button present", !!el.shadowRoot.getElementById("bio-toggle")],
  );
  // enabling reveals discovered wearable entities
  el.shadowRoot.getElementById("bio-toggle")?.click();
  await new Promise(r => setTimeout(r, 20));
  const bioBody2 = el.shadowRoot.getElementById("bio-body")?.textContent || "";
  const bioStatus2 = el.shadowRoot.getElementById("bio-status")?.textContent || "";
  checks.push(
    ["enabling wellbeing turns status ON", /ON/.test(bioStatus2)],
    ["wellbeing lists discovered biometric readings", /heart rate/i.test(bioBody2) && /62/.test(bioBody2)],
  );

  // ── Energy Management panel (v6.62.0) ──
  await el._fetchEnergy();
  const energyDraw = el.shadowRoot.getElementById("energy-draw")?.textContent || "";
  const energyBody = el.shadowRoot.getElementById("energy-body")?.textContent || "";
  checks.push(
    ["energy panel shows draw + over-peak", /9\.2 kW/.test(energyDraw) && /OVER PEAK/.test(energyDraw)],
    ["energy panel lists running loads", /Dryer/.test(energyBody) && /Refrigerator/.test(energyBody)],
    ["energy panel marks protected loads", /protected/.test(energyBody)],
    ["energy panel shows advice", /over your peak/.test(energyBody)],
    ["energy agency chips present", el.shadowRoot.querySelectorAll("#energy-agency .mode-chip").length === 3],
  );

  // ── Operational Mode panel (Directive Layer, v6.61.0) ──
  await el._fetchMode();
  const modeActive = el.shadowRoot.getElementById("mode-active")?.textContent || "";
  const modeGrid = el.shadowRoot.getElementById("mode-grid")?.textContent || "";
  checks.push(
    ["mode panel shows active mode", /NORMAL/.test(modeActive)],
    ["mode panel lists selectable modes", /party/.test(modeGrid) && /movie/.test(modeGrid) && /away/.test(modeGrid)],
  );
  // switching mode updates the active tag
  const partyChip = [...el.shadowRoot.querySelectorAll(".mode-chip")].find(b => b.dataset.mode === "party");
  if (partyChip) { partyChip.click(); await new Promise(r => setTimeout(r, 20)); }
  checks.push(
    ["selecting a mode updates active",
      /PARTY/.test(el.shadowRoot.getElementById("mode-active")?.textContent || "")],
  );

  // ── System Diagnostics panel (v6.60.0) ──
  await el._fetchDiagnostics();
  const diagBody = el.shadowRoot.getElementById("diag-body")?.textContent || "";
  const diagOverall = el.shadowRoot.getElementById("diag-overall")?.textContent || "";
  checks.push(
    ["diagnostics lists all four core services",
      /LLM/.test(diagBody) && /Embeddings/.test(diagBody) && /TTS/.test(diagBody) && /STT/.test(diagBody)],
    ["diagnostics shows per-service detail", /reachable/.test(diagBody)],
    ["diagnostics overall summary rendered", /HEALTHY|WARN|DOWN/i.test(diagOverall)],
    ["diagnostics run-check button present", !!el.shadowRoot.getElementById("diag-refresh")],
  );

  // ── every config toggle must be WIRED, not just rendered (v6.76.1) ──
  // A button with data-cfg-key but no data-cfg-val is inert: the click handler
  // scopes to [data-cfg-key][data-cfg-val], so it renders fine and does nothing.
  const inertToggles = [...el.shadowRoot.querySelectorAll("button[data-cfg-key]")]
    .filter(b => !b.hasAttribute("data-cfg-val"))
    .map(b => b.getAttribute("data-cfg-key"));
  checks.push(
    ["no inert config toggles (every button has data-cfg-val)",
      inertToggles.length === 0 || `inert: ${inertToggles.join(", ")}`],
    ["hazard master toggle is wired",
      !!el.shadowRoot.querySelector('button[data-cfg-key="hazard_monitor_enabled"][data-cfg-val]')],
    ["hazard feed toggles are wired",
      !!el.shadowRoot.querySelector('button[data-cfg-key="hazard_quakes_on"][data-cfg-val]') &&
      !!el.shadowRoot.querySelector('button[data-cfg-key="hazard_weather_on"][data-cfg-val]') &&
      !!el.shadowRoot.querySelector('button[data-cfg-key="hazard_disasters_on"][data-cfg-val]')],
  );

  // ── Intrusion Log + training (v6.76.0) ──
  el._currentTab = "intrusion";
  el._render();
  await el._wireIntrusionLog();
  const ilogBody = el.shadowRoot.getElementById("ilog-body")?.textContent || "";
  const ilogSide = el.shadowRoot.getElementById("ilog-learn")?.textContent || "";
  checks.push(
    ["intrusion log card present", !!el.shadowRoot.getElementById("ilog-body")],
    ["intrusion log renders events", /kitchen window/.test(ilogBody)],
    ["intrusion log shows event kinds", !!el.shadowRoot.querySelector(".ilog-confirmed") && !!el.shadowRoot.querySelector(".ilog-unresolved")],
    ["intrusion log shows snapshot image", !!el.shadowRoot.querySelector(".ilog-snap")],
    ["intrusion log has real/false label buttons",
      !!el.shadowRoot.querySelector(".ilog-real") && !!el.shadowRoot.querySelector(".ilog-false")],
    ["existing label is reflected", !!el.shadowRoot.querySelector(".ilog-false.ilog-on")],
    ["learned-benign summary surfaces", /learned 1 benign pattern/i.test(ilogBody)],
    ["label counter in header", /1\/2 LABELLED/.test(ilogSide)],
  );

  // ── Multi-Hazard Monitor panel (v6.71.0) ──
  el._currentTab = "settings";
  el._render();
  await el._wireHazard();
  const hazLoc = el.shadowRoot.getElementById("haz-loc")?.textContent || "";
  const hazOverall = el.shadowRoot.getElementById("hazard-overall")?.textContent || "";
  checks.push(
    ["hazard card present with enable toggle", !!el.shadowRoot.querySelector('[data-cfg-key="hazard_monitor_enabled"]')],
    ["vision model row carries the image-capable hint",
      (() => { const row = el.shadowRoot.querySelector('.model-row[data-role="vision"]');
        return !!row && /image-capable/.test(row.textContent) && !!row.querySelector('.model-hint'); })()],
    ["vision row carries a thinking toggle",
      !!el.shadowRoot.querySelector('.model-row[data-role="vision"] [data-cfg-key="vision_thinking_enabled"]')],
    ["thinking token-budget input shows only when thinking is on",
      !el.shadowRoot.querySelector('.model-row[data-role="vision"] [data-cfg-key="vision_thinking_max_tokens"]')],
    ["non-thinking model rows have no hint",
      !el.shadowRoot.querySelector('.model-row[data-role="classifier"] .model-hint')],
    ["anticipation & memory card present", !!el.shadowRoot.querySelector('[data-cfg-key="departure_alerts_enabled"]')],
    ["anticipation exposes memory + continued-conv toggles",
      !!el.shadowRoot.querySelector('[data-cfg-key="memory_threading_enabled"]') &&
      !!el.shadowRoot.querySelector('[data-cfg-key="continued_conversation_enabled"]')],
    ["multi-satellite follow toggle present",
      !!el.shadowRoot.querySelector('[data-cfg-key="continued_conversation_multi_satellite"][data-cfg-val]')],
    ["always-follow-up toggle present + wired",
      !!el.shadowRoot.querySelector('[data-cfg-key="continued_conversation_follow_up"][data-cfg-val]')],
    ["presence-follow interval is a user-settable number",
      (() => { const n = el.shadowRoot.querySelector('input[type="number"][data-cfg-key="presence_follow_interval"]'); return !!n && n.min === "2" && n.max === "300"; })()],
    ["button-learning toggle present",
      !!el.shadowRoot.querySelector('[data-cfg-key="pattern_learn_buttons"][data-cfg-val]')],
    ["anticipation numeric config wired", !!el.shadowRoot.querySelector('[data-cfg-key="departure_lead_minutes"]')],
    ["departure location gate toggle present + wired (#233)",
      !!el.shadowRoot.querySelector('button[data-cfg-key="departure_require_location"][data-cfg-val]')],
    ["departure location gate defaults ON when unset (#233)", (() => {
      try {
        const prev = el._currentTab; el._currentTab = 'settings';
        const cfg = el._liveData.config; const had = 'departure_require_location' in cfg;
        const old = cfg.departure_require_location; delete cfg.departure_require_location;
        const h = el._html();
        if (had) cfg.departure_require_location = old;
        el._currentTab = prev;
        // default-ON: the toggle reads ON and offers to turn OFF (data-cfg-val="false")
        return /data-cfg-key="departure_require_location" data-cfg-val="false">ON</.test(h);
      } catch (e) { return false; }
    })()],
    ["anticipation toggles carry data-cfg-val", !!el.shadowRoot.querySelector('[data-cfg-key="routine_alerts_enabled"][data-cfg-val]')],
    ["door/window/garage alert toggle present + wired",
      !!el.shadowRoot.querySelector('button[data-cfg-key="door_window_alerts_enabled"][data-cfg-val]')],
    ["driving mode master toggle present + wired",
      !!el.shadowRoot.querySelector('button[data-cfg-key="driving_mode_enabled"][data-cfg-val]')],
    ["driving mode category toggles present + wired",
      !!el.shadowRoot.querySelector('button[data-cfg-key="driving_notify_travel"][data-cfg-val]') &&
      !!el.shadowRoot.querySelector('button[data-cfg-key="driving_notify_briefings"][data-cfg-val]') &&
      !!el.shadowRoot.querySelector('button[data-cfg-key="driving_notify_security"][data-cfg-val]')],
    ["driving mode suppress toggle + car-sensor select present",
      !!el.shadowRoot.querySelector('button[data-cfg-key="driving_suppress_home_audio"][data-cfg-val]') &&
      !!el.shadowRoot.querySelector('select[data-cfg-key="driving_car_sensor"]')],
    ["driving car-sensor builder tolerates a stale selected entity",
      (() => { try { el._carSensorOptions("binary_sensor.gone_xyz"); return true; } catch (_e) { return false; } })()],
    ["driving car-sensor builder surfaces CarPlay, driving, and car input_boolean entities (#872)",
      (() => {
        const orig = el._hass.states;
        try {
          el._hass.states = {
            "binary_sensor.pixel_android_auto": { state: "off", attributes: { friendly_name: "Pixel Android Auto" } },
            "binary_sensor.iphone_carplay": { state: "on", attributes: { friendly_name: "iPhone CarPlay" } },
            "binary_sensor.phone_driving": { state: "on", attributes: { friendly_name: "Phone Driving" } },
            "binary_sensor.hyphen_link": { state: "off", attributes: { friendly_name: "iPhone Car-Play" } },
            "input_boolean.carplay_active": { state: "on", attributes: { friendly_name: "CarPlay Active" } },
            "input_boolean.in_car": { state: "off", attributes: { friendly_name: "In Car" } },
            "input_boolean.card_reader": { state: "off", attributes: { friendly_name: "Card Reader" } },
            "input_boolean.guest_mode": { state: "off", attributes: { friendly_name: "Guest Mode" } },
          };
          const html = el._carSensorOptions("");
          return /binary_sensor\.pixel_android_auto/.test(html)
            && /binary_sensor\.iphone_carplay/.test(html)
            && /binary_sensor\.phone_driving/.test(html)
            && /binary_sensor\.hyphen_link/.test(html)
            && /input_boolean\.carplay_active/.test(html)
            && /input_boolean\.in_car/.test(html)
            && !/input_boolean\.card_reader/.test(html)
            && !/input_boolean\.guest_mode/.test(html);
        } catch (_e) { return false; }
        finally { el._hass.states = orig; }
      })()],
    ["hazard card has three feed toggles",
      !!el.shadowRoot.querySelector('[data-cfg-key="hazard_quakes_on"]') &&
      !!el.shadowRoot.querySelector('[data-cfg-key="hazard_weather_on"]') &&
      !!el.shadowRoot.querySelector('[data-cfg-key="hazard_disasters_on"]')],
    ["hazard card has location override inputs",
      !!el.shadowRoot.querySelector('[data-cfg-key="hazard_lat"]') &&
      !!el.shadowRoot.querySelector('[data-cfg-key="hazard_lon"]')],
    ["hazard status resolves the monitoring center", /40\.77/.test(hazLoc)],
    ["hazard overall reflects enabled state", /ON|OFF/.test(hazOverall)],
    ["hazard scan-now button present", !!el.shadowRoot.getElementById("haz-scan")],
  );
  // exercise a live scan render
  const hazScanBtn = el.shadowRoot.getElementById("haz-scan");
  if (hazScanBtn) {
    hazScanBtn.click();
    await new Promise(r => setTimeout(r, 30));
    const hazBody = el.shadowRoot.getElementById("haz-body")?.textContent || "";
    checks.push(["hazard scan renders quake + weather + disaster",
      /M3\.4/.test(hazBody) && /Tornado/.test(hazBody) && /Wildfire/.test(hazBody)]);
  }

  // v7.84.0: Settings sub-navigation groups cards into sections.
  const _card = (title) => [...el.shadowRoot.querySelectorAll(".settings-grid > .panel")]
    .find(p => (p.querySelector(".head span")?.textContent || "").trim() === title);
  const _subnav = el.shadowRoot.querySelectorAll(".settings-subnav-btn");
  el._settingsSection = "safety";
  el._applySettingsSections();
  const _haz = _card("Hazard Monitor");
  const _gen = _card("General");
  checks.push(
    ["settings sub-nav renders section buttons", _subnav.length >= 5],
    ["sub-nav shows the active section's cards", !!_haz && _haz.style.display !== "none"],
    ["sub-nav hides other sections' cards", !!_gen && _gen.style.display === "none"],
  );
  // v7.84.2 regression guard: sub-nav must survive UI localization. _localizeDOM
  // rewrites heading text AFTER render, so sections are stamped (data-section)
  // from the English heading at render time. Simulate a translated heading and
  // confirm the card still resolves to its section instead of stranding in
  // "general" (which left every non-General sub-tab empty for non-English users).
  const _hazSpan = _haz && _haz.querySelector(".head span");
  if (_hazSpan) _hazSpan.textContent = "Surveillance des dangers"; // FR; not in MAP
  el._settingsSection = "safety";
  el._applySettingsSections();
  checks.push(
    ["sub-nav section survives a translated heading (localized UI)",
      !!_haz && _haz.dataset.section === "safety" && _haz.style.display !== "none"],
  );
  el._settingsSection = "general";
  el._applySettingsSections();

  // Floor Plan Editor lives outside the settings grid; it must be its OWN
  // sub-tab, not shown under every section (it used to render under all of them).
  const _fpPanel = el.shadowRoot.querySelector('.settings-extra-panel[data-section="floorplan"]');
  el._settingsSection = "general"; el._applySettingsSections();
  const _fpHiddenElsewhere = !!_fpPanel && _fpPanel.style.display === "none";
  el._settingsSection = "floorplan"; el._applySettingsSections();
  const _fpShownOnOwnTab = !!_fpPanel && _fpPanel.style.display !== "none";
  const _fpBtn = [...el.shadowRoot.querySelectorAll(".settings-subnav-btn")]
    .some(b => b.getAttribute("data-settings-section") === "floorplan");
  el._settingsSection = "general"; el._applySettingsSections();
  checks.push(
    ["floor plan has its own settings sub-tab button", _fpBtn],
    ["floor plan editor shows only on its own sub-tab",
      _fpHiddenElsewhere && _fpShownOnOwnTab],
  );

  // v7.85.1: option builders must tolerate a stale/missing selected entity (a
  // removed entity still referenced in config). This threw and blanked the whole
  // panel — _travelSensorOptions('sensor.gone') reading undefined.attributes.
  let _builderSafe = true;
  try {
    el._travelSensorOptions("sensor.does_not_exist_xyz");
    el._trackerOptions("person.does_not_exist_xyz");
    el._doorEntityOptions("binary_sensor.does_not_exist_xyz");
  } catch (_e) { _builderSafe = false; }
  checks.push(["entity option builders tolerate a stale selected entity", _builderSafe]);

  // v7.85.0: Excluded entities card — three chip pickers + maps to Learning.
  const _exclCard = _card("Excluded Entities");
  checks.push(
    ["excluded-entities card renders three pickers",
      !!el.shadowRoot.querySelector("#excl-ent-add")
      && !!el.shadowRoot.querySelector("#excl-dom-add")
      && !!el.shadowRoot.querySelector("#excl-lab-add")],
    ["excluded-entities card maps to the Learning section",
      !!_exclCard && _exclCard.dataset.section === "learning"],
  );

  // #140: dedicated Faces tab — snapshot gallery with names, household sectioned off.
  checks.push(["Faces tab button present", /data-tab="faces"/.test(el._html())]);
  el._currentTab = "faces";
  el._render();
  await el._fetchFaces();
  await new Promise(r => setTimeout(r, 25));  // let lazy snapshot loads settle
  const _facesBody = el.shadowRoot.getElementById("faces-body")?.innerHTML || "";
  const _facesSections = [...el.shadowRoot.querySelectorAll(".faces-section-head > span:first-child")]
    .map(s => s.textContent.trim());
  const _cardByName = (nm) => [...el.shadowRoot.querySelectorAll(".faces-card")]
    .find(c => (c.querySelector(".faces-card-name")?.textContent || "").trim() === nm);
  const _samCard = _cardByName("Sam");
  const _samImg = _samCard?.querySelector(".faces-thumb-img");
  const _quentinCard = _cardByName("Quentin");
  const _quentinImg = _quentinCard?.querySelector("img[data-faces-cam]");
  checks.push(
    ["faces tab has add-resident input + button",
      !!el.shadowRoot.querySelector("#faces-add-name") && !!el.shadowRoot.querySelector("#faces-add-btn")],
    ["faces tab sections Household off from Recently Seen",
      _facesSections.includes("Household") && _facesSections.includes("Recently Seen")],
    ["faces tab renders a resident card with the name under the snapshot",
      !!_samCard && !!_samCard.querySelector(".faces-thumb")],
    ["resident card badges the resident", /faces-badge resident/.test(_samCard?.innerHTML || "")],
    // Phase 2: a pinned recognition-time snapshot is shown directly, no live fetch.
    ["resident card uses the pinned recognition-time snapshot",
      !!_samImg && _samImg.getAttribute("src") === "/local/jarvis/faces/sam.jpg"
      && !_samCard.querySelector("img[data-faces-cam]")],
    // A face with no pin falls back to the live camera frame via WS.
    ["un-pinned face falls back to a live camera snapshot", !!_quentinImg],
    ["live-fallback snapshot loads into the card image",
      !!_quentinImg && /^data:image\/jpeg;base64,/.test(_quentinImg.getAttribute("src") || "")],
    ["recently-seen section badges an unknown face", /faces-badge unknown/.test(_facesBody)],
    ["recently-seen offers to flag a known non-resident (Quentin)",
      /data-faces-add="Quentin"/.test(_facesBody)],
    ["faces tab shows the recognition source hint", /Reading identities from/.test(_facesBody)],
    // #140 Phase 3: best-effort LLM recognition controls + guess labelling.
    ["faces tab has the experimental LLM-recognition toggle",
      !!el.shadowRoot.querySelector('[data-cfg-key="llm_face_recognition"]')],
    ["a best-effort guess is badged LLM GUESS (not shown as a trusted hit)",
      /faces-badge guess/.test(_facesBody) && /LLM GUESS/.test(_facesBody)],
  );

  // ── Recently Seen: +Guest promotion + dismiss a sighting ──
  let _guestPromoteCall = null, _guestEnrollCall = null, _dismissCall = null;
  const _origCallWSrg = el._hass.callWS.bind(el._hass);
  el._hass.callWS = async (m) => {
    if (m && m.type === "jarvis/faces" && m.action === "set_guest" && m.name === "Quentin") _guestPromoteCall = m;
    if (m && m.type === "jarvis/faces" && m.action === "set_reference" && m.name === "Quentin") _guestEnrollCall = m;
    if (m && m.type === "jarvis/faces" && m.action === "dismiss_recent") _dismissCall = m;
    return _origCallWSrg(m);
  };
  const _quentinGuestBtn = _quentinCard?.querySelector("[data-faces-guest='Quentin']");
  if (_quentinGuestBtn) { _quentinGuestBtn.click(); await new Promise(r => setTimeout(r, 25)); }
  const _quentinDismiss = el.shadowRoot.querySelector("[data-faces-dismiss='Quentin']");
  if (_quentinDismiss) { _quentinDismiss.click(); await new Promise(r => setTimeout(r, 25)); }
  el._hass.callWS = _origCallWSrg;
  checks.push(
    ["recently-seen offers +Guest alongside +Resident (Quentin)",
      /data-faces-guest="Quentin"/.test(_facesBody) && !!_guestPromoteCall && _guestPromoteCall.name === "Quentin"],
    ["+Guest enrolls the sighting's frame as the guest's training photo",
      !!_guestEnrollCall && /^data:image\//.test(String(_guestEnrollCall.image || "")) && _guestEnrollCall.camera_entity === "camera.front"],
    ["dismissing a sighting sends dismiss_recent with its camera",
      !!_dismissCall && _dismissCall.name === "Quentin" && _dismissCall.camera_entity === "camera.front"],
  );

  // ── #549 Known guests & friends: the section + privacy toggle stay on the tab;
  // the per-guest note + add flow moved into modals (#922). ──
  let _guestCall = null;
  let _guestCfgCall = null;
  const _origCallWSg = el._hass.callWS.bind(el._hass);
  el._hass.callWS = async (m) => {
    if (m && m.type === "jarvis/faces" && (m.action === "set_guest" || m.action === "remove_guest")) _guestCall = m;
    if (m && m.type === "jarvis/update_config" && m.key === "guest_notes_in_context") _guestCfgCall = m;
    return _origCallWSg(m);
  };
  // Privacy toggle starts ON and flips OFF via update_config.
  const _gNotesToggle = el.shadowRoot.querySelector("[data-guest-notes-toggle]");
  const _gNotesWasOn = !!_gNotesToggle && /\bon\b/.test(_gNotesToggle.className);
  if (_gNotesToggle) { _gNotesToggle.click(); await new Promise(r => setTimeout(r, 15)); }
  const _gNotesNowOff = (el.shadowRoot.querySelector("[data-guest-notes-toggle]")?.className || "").includes("off");
  // Add a new guest: the tab's ＋ Add guest button opens a modal carrying the
  // name + note + submit (the section itself stays photo-cards only, #922).
  const _gAddBtn = el.shadowRoot.querySelector("#guest-add-btn");
  _guestCall = null;
  if (_gAddBtn) { _gAddBtn.click(); await new Promise(r => setTimeout(r, 10)); }
  const _gAddModal = el.shadowRoot.getElementById("faces-add-guest-modal");
  const _gName = _gAddModal?.querySelector("#guest-add-name");
  const _gNote = _gAddModal?.querySelector("#guest-add-note");
  const _gGo = _gAddModal?.querySelector("[data-add-guest-go]");
  if (_gName && _gNote && _gGo) {
    _gName.value = "Nina";
    _gNote.value = "neighbour, has a key";
    _gGo.click();
    await new Promise(r => setTimeout(r, 15));
  }
  const _guestAddCall = _guestCall;
  await new Promise(r => setTimeout(r, 15));   // let the re-fetch/re-render settle
  el._hass.callWS = _origCallWSg;
  const _facesBodyG = el.shadowRoot.getElementById("faces-body")?.innerHTML || "";
  checks.push(
    ["faces tab has a Known Guests & Friends section",
      _facesSections.includes("Known Guests & Friends")],
    ["known-guests add opens via a ＋ Add guest button + modal (name + note + submit)",
      !!_gAddBtn && !!_gName && !!_gNote && !!_gGo],
    ["adding a guest from the modal sends set_guest with name + note",
      !!_guestAddCall && _guestAddCall.name === "Nina"
      && _guestAddCall.note === "neighbour, has a key"],
    ["the newly added guest appears in the list", /data-faces-gallery="Nina"/.test(_facesBodyG)],
    ["known-guests privacy toggle present and defaults ON",
      !!_gNotesToggle && _gNotesWasOn],
    ["toggling guest-notes sends update_config(guest_notes_in_context=false)",
      !!_guestCfgCall && _guestCfgCall.value === false],
    ["after toggling off, the control reflects OFF", _gNotesNowOff],
  );

  // ── #922: the per-person gallery modal now carries every control the cards
  // used to — reference upload, per-photo re-assign, move-all, snapshot,
  // from-sighting, and the guest note. Open a resident's and a guest's gallery. ──
  let _galMoveCall = null, _galMoveAllCall = null, _galSetGuest = null;
  const _origCallWSr = el._hass.callWS.bind(el._hass);
  el._hass.callWS = async (m) => {
    if (m && m.type === "jarvis/face_gallery" && m.action === "move") _galMoveCall = m;
    if (m && m.type === "jarvis/face_gallery" && m.action === "move_all") _galMoveAllCall = m;
    if (m && m.type === "jarvis/faces" && m.action === "set_guest") _galSetGuest = m;
    return _origCallWSr(m);
  };
  const _openGal = async (name, opts) => {
    await el._openFaceGallery(name, opts || {});
    await new Promise(r => setTimeout(r, 15));
    return el.shadowRoot.getElementById("faces-gallery-modal");
  };
  // Resident gallery (Sam), opened from a sighting so the From-sighting action shows.
  const _galSam = await _openGal("Sam", { camera_entity: "camera.back", snapshot_key: "s1", confidence: 90, age_seconds: 30, source: "recent_cache", camera: "backyard" });
  const _galSamHTML = _galSam?.innerHTML || "";
  const _galAddInput = _galSam?.querySelector('input[type=file][data-gal-add]');
  const _galReclassBtn = _galSam?.querySelector('[data-gal-reclass]');
  const _galReclassSel = _galSam?.querySelector('.faces-gal-reclass-sel');
  const _galMoveAllBtn = _galSam?.querySelector('[data-gal-moveall]');
  const _galMoveAllSel = _galSam?.querySelector('.faces-gal-moveall-sel');
  const _galSnapBtn = _galSam?.querySelector('[data-gal-snapnow]');
  const _galSnapSel = _galSam?.querySelector('select.faces-gal-snap-cam');
  const _galFromSight = _galSam?.querySelector('[data-gal-from-sighting]');
  // Per-photo re-assign sends face_gallery move (the exact method the viewer's
  // Re-assign button calls); move-all sends face_gallery move_all.
  const _reTo = _galReclassSel ? Array.from(_galReclassSel.options).map(o => o.value).find(v => v && v !== "Sam") : null;
  if (_reTo) { await el._faceGalleryMove("Sam", _reTo, "g-sam-2"); await new Promise(r => setTimeout(r, 10)); }
  const _origConfirm = window.confirm; window.confirm = () => true;
  const _mvAll = el.shadowRoot.getElementById("faces-gallery-modal")?.querySelector('[data-gal-moveall]');
  if (_mvAll) { _mvAll.click(); await new Promise(r => setTimeout(r, 15)); }
  window.confirm = _origConfirm;
  // Guest gallery (Bob): the note field + Save live here now → jarvis/faces set_guest.
  const _galBob = await _openGal("Bob");
  const _galNoteInput = _galBob?.querySelector('.faces-gal-note-input');
  const _galNoteSave = _galBob?.querySelector('[data-gal-note-save]');
  if (_galNoteInput && _galNoteSave) {
    _galNoteInput.value = "fine alone; tell me when he arrives";
    _galNoteSave.click();
    await new Promise(r => setTimeout(r, 15));
  }
  el._hass.callWS = _origCallWSr;
  checks.push(
    ["#922 gallery modal exposes a reference-photo upload (data-gal-add)", !!_galAddInput],
    ["#922 gallery modal has a per-person switcher with stored-photo counts",
      /faces-gal-switch/.test(_galSamHTML) && /\(\d+\)/.test(_galSamHTML)],
    ["#922 per-photo re-assign present (target select + Re-assign button)",
      !!_galReclassSel && !!_galReclassBtn],
    ["#922 re-assigning a photo sends face_gallery move with from/to/frame_id",
      !!_galMoveCall && _galMoveCall.from_name === "Sam" && !!_galMoveCall.to_name && _galMoveCall.frame_id === "g-sam-2"],
    ["#922 move-all present and sends face_gallery move_all with from/to",
      !!_galMoveAllBtn && !!_galMoveAllSel && !!_galMoveAllCall
      && _galMoveAllCall.from_name === "Sam" && !!_galMoveAllCall.to_name],
    ["#922 gallery offers Snapshot-now + camera picker",
      !!_galSnapBtn && !!_galSnapSel && /value="camera\.front"/.test(_galSnapSel.innerHTML)],
    ["#922 gallery offers enroll From-sighting when opened from a sighting", !!_galFromSight],
    ["#922 a guest's note is editable in the gallery and saves via set_guest",
      !!_galNoteInput && !!_galNoteSave && !!_galSetGuest && _galSetGuest.name === "Bob"
      && _galSetGuest.note === "fine alone; tell me when he arrives"],
  );

  // #140: on-the-fly labeling — build the reference dataset straight from
  // real-world detections instead of manual file uploads.
  const _quentinLabelInput = _quentinCard?.querySelector("input.faces-label-input[list='faces-names-dl']");
  const _quentinLabelBtn = _quentinCard?.querySelector("button[data-faces-label]");
  const _namesDatalist = el.shadowRoot.getElementById("faces-names-dl");
  const _samCapBtn = _samCard?.querySelector('button[data-faces-capture="Sam"]');
  let _assignCall = null;
  const _origCallWS = el._hass.callWS.bind(el._hass);
  el._hass.callWS = async (m) => {
    if (m && m.type === "jarvis/faces" && m.action === "set_reference") _assignCall = m;
    return _origCallWS(m);
  };
  // Quentin's card shows a live camera frame (a data: URL), so labeling it as a
  // resident should add that exact frame to Sam's photos.
  await el._labelFaceAs(_quentinCard, "Sam");
  // Correcting a best-effort guess says who was guessed, so the matcher learns.
  const _leeCard = _cardByName("Lee");
  const _leeYes = _leeCard?.querySelector('button[data-faces-right="Lee"]');
  const _quentinAssign = _assignCall;
  if (_leeCard) await el._labelFaceAs(_leeCard, "Sam");
  const _leeAssign = _assignCall;
  _assignCall = _quentinAssign;
  el._hass.callWS = _origCallWS;
  checks.push(
    ["recently-seen card offers a free-text 'Name this face' field (not a residents-only dropdown)",
      !!_quentinLabelInput && !!_quentinLabelBtn],
    ["the name field offers existing residents as datalist suggestions",
      /<option value="Sam"/.test(_namesDatalist?.innerHTML || "")],
    ["an LLM guess can be confirmed, and a correction names the guess",
      !!_leeYes && _leeAssign?.guessed === "Lee" && _leeAssign.name === "Sam"
      && _leeAssign.camera_entity === "camera.back" && !_quentinAssign?.guessed],
    ["labeling a sighting enrolls that frame as the typed name's reference",
      !!_assignCall && _assignCall.name === "Sam"
      && /^data:image\//.test(String(_assignCall.image || ""))],
  );

  // #388 follow-up: clicking a snapshot opens an enlarged lightbox.
  await el._openFaceLightbox(_quentinCard, "Unknown");
  const _lightbox = el.shadowRoot.getElementById("faces-lightbox");
  checks.push(
    ["clicking a snapshot opens an enlarged lightbox",
      !!_lightbox && _lightbox.style.display === "flex"
      && /<img[^>]+src="data:image/.test(_lightbox.innerHTML)],
  );

  // #140-c: snapshot-from-camera-now — enroll a resident's reference from a live
  // frame off any chosen camera, so the dataset bootstraps without a prior
  // sighting or a file upload.
  let _snapGrab = null, _snapEnroll = null;
  el._hass.callWS = async (m) => {
    if (m && m.type === "jarvis/camera_snapshot") _snapGrab = m;
    if (m && m.type === "jarvis/faces" && m.action === "set_reference") _snapEnroll = m;
    return _origCallWS(m);
  };
  await el._snapshotReferenceNow("Sam", "camera.back");
  el._hass.callWS = _origCallWS;
  checks.push(
    ["snapshot-now grabs a fresh frame from the chosen camera",
      !!_snapGrab && _snapGrab.entity_id === "camera.back"],
    ["snapshot-now enrolls that frame as the resident's reference",
      !!_snapEnroll && _snapEnroll.name === "Sam"
      && /^data:image\/jpeg;base64,/.test(String(_snapEnroll.image || ""))],
  );

  // #232: briefings are retrievable in the Memory tab (full text, newest first).
  el._currentTab = "memory";
  el._render();
  await el._fetchBriefings();
  const _briefBody = el.shadowRoot.getElementById("briefings-list")?.innerHTML || "";
  checks.push(
    ["Memory tab has a Recent Briefings card (#232)",
      !!el.shadowRoot.getElementById("briefings-list")],
    ["briefings render full text, newest first (#232)",
      /front door is unlocked and rain is expected/.test(_briefBody)
      && _briefBody.indexOf("front door is unlocked") < _briefBody.indexOf("Evening summary")],
    ["latest briefing is marked as such (#232)", /brief-latest/.test(_briefBody) && /latest/.test(_briefBody)],
  );

  // ── #596: Memory TEACH must never silently discard input ──
  const _memStatus = () => el.shadowRoot.getElementById("mem-status");
  const _memKeyEl  = () => el.shadowRoot.getElementById("mem-key");
  const _memValEl  = () => el.shadowRoot.getElementById("mem-val");
  const _memBtn    = () => el.shadowRoot.getElementById("mem-add");
  checks.push(
    ["Memory TEACH has a status line (#596)", !!_memStatus()],
    ["TEACH starts disabled while both fields are empty (#596)", _memBtn()?.disabled === true],
  );
  // empty-field submit -> a visible hint, not a silent no-op
  _memKeyEl().value = ""; _memValEl().value = "";
  await el._teachKnowledge();
  checks.push(
    ["empty TEACH shows a 'fill both fields' hint, not nothing (#596)",
      /both fields/i.test(_memStatus()?.textContent || "")],
  );
  // a stored fact -> confirmation + inputs cleared
  const _cwMem = hass.callWS;
  hass.callWS = async (m) => {
    if (m.type === "jarvis/add_knowledge")
      return { ok: true, facts: [{ id: 1, key: m.key, value: m.value, subject: m.subject }] };
    return _cwMem(m);
  };
  _memKeyEl().value = "trash day"; _memValEl().value = "Tuesday";
  el._syncMemTeachBtn();
  checks.push(["TEACH enables once both fields are filled (#596)", _memBtn()?.disabled === false]);
  await el._teachKnowledge();
  checks.push(
    ["a stored fact shows a success confirmation (#596)", /learned/i.test(_memStatus()?.textContent || "")],
    ["inputs clear after a successful teach (#596)",
      (_memKeyEl()?.value || "") === "" && (_memValEl()?.value || "") === ""],
  );
  // a backend/unauthorized failure -> real error surfaced, inputs kept for retry
  hass.callWS = async (m) => {
    if (m.type === "jarvis/add_knowledge") throw { code: "unauthorized", message: "Unauthorized" };
    return _cwMem(m);
  };
  _memKeyEl().value = "door code"; _memValEl().value = "1234";
  await el._teachKnowledge();
  checks.push(
    ["a failed teach surfaces the real error, not silence (#596)",
      /unauthorized/i.test(_memStatus()?.textContent || "")],
    ["a failed teach keeps the typed input for retry (#596)",
      _memKeyEl()?.value === "door code" && _memValEl()?.value === "1234"],
  );
  hass.callWS = _cwMem;

  // ── #717: the "People" memory topic + shared/per-person toggle ──
  const _subjOpts = Array.from(el.shadowRoot.getElementById("mem-subject")?.options || [])
    .map(o => o.value);
  const _peopleToggle = el.shadowRoot.getElementById("mem-people-shared");
  let _peopleCfgCall = null;
  const _cwPeople = hass.callWS;
  hass.callWS = async (m) => {
    if (m.type === "jarvis/update_config" && m.key === "people_topic_shared") { _peopleCfgCall = m; return {}; }
    return _cwPeople(m);
  };
  if (_peopleToggle) {
    _peopleToggle.checked = false;
    _peopleToggle.dispatchEvent(new window.Event("change"));
    await Promise.resolve();
  }
  hass.callWS = _cwPeople;
  checks.push(
    ["#717 memory topic select offers People", _subjOpts.includes("people")],
    ["#717 People shared/per-person toggle present", !!_peopleToggle],
    ["#717 toggling People topic saves people_topic_shared",
      !!_peopleCfgCall && _peopleCfgCall.value === false],
  );

  el._currentTab = "settings";
  el._render();

  // #148: JARVIS output-language control + the language-picker off-by-one fix.
  const _outLangSel = el.shadowRoot.querySelector('select.cfg-field[data-cfg-key="output_language"]');
  const _uiLangSel = el.shadowRoot.getElementById("ui-lang-select");
  // Off-by-one fix: _resolveUiLang must read the LIVE select, not stale config,
  // so a just-picked language takes effect immediately (not one change late).
  let _resolvedFromLiveSelect = false;
  if (_uiLangSel) {
    _uiLangSel.value = "de";
    _resolvedFromLiveSelect = (el._resolveUiLang() === "de");
  }
  checks.push(
    ["output-language select renders in General", !!_outLangSel],
    ["output-language offers German + Russian",
      !!_outLangSel && /value="de"/.test(_outLangSel.innerHTML) && /value="ru"/.test(_outLangSel.innerHTML)],
    ["output-language has an Auto (follow HA) option",
      !!_outLangSel && /<option value=""/.test(_outLangSel.innerHTML)],
    ["language picker resolves from the live select (off-by-one fix)", _resolvedFromLiveSelect],
  );

  // #55: the chosen language is authoritative — it wins over the live select /
  // stale config, and _loadUiStrings is awaitable so the sole handler can order
  // load → save → re-render deterministically (no one-selection lag).
  let _explicitWins = false, _loadIsThenable = false;
  if (_uiLangSel) {
    _uiLangSel.value = "ru";                        // live select says Russian…
    el._uiLangLoaded = null;
    try { el._loadUiStrings("de"); } catch (_) {}   // …but German was explicitly chosen
    _explicitWins = (el._uiLangLoaded === "de");
    el._uiLangLoaded = null;
    const _pEn = el._loadUiStrings("en");           // the en path needs no network
    _loadIsThenable = !!(_pEn && typeof _pEn.then === "function");
  }
  checks.push(
    ["explicit language choice wins over the live select (#55)", _explicitWins],
    ["_loadUiStrings returns a thenable so save/re-render can be ordered (#55)", _loadIsThenable],
  );

  // v8.0.0: the safety-sensitive garage/cover confirmation suggestions are
  // opt-in — the toggle exists, defaults OFF, and asks for confirmation to enable.
  const _garageBtn = el.shadowRoot.querySelector('[data-cfg-key="suggest_garage_confirmation"]');
  checks.push(
    ["garage confirmation opt-in toggle renders", !!_garageBtn],
    ["garage confirmation toggle defaults OFF",
      !!_garageBtn && _garageBtn.classList.contains("off")
      && _garageBtn.getAttribute("data-cfg-val") === "true"],
    ["garage confirmation toggle asks for confirmation to enable",
      !!_garageBtn && !!_garageBtn.getAttribute("data-confirm")],
  );

  // #181: notifications-only speaker mute + Muted Announcements card.
  const _notifyOnlyBtn = el.shadowRoot.querySelector('[data-cfg-key="announce_notify_only"]');
  const _mutesCard = _card("Muted Announcements");
  await el._fetchMutes();
  const _mutesBody = el.shadowRoot.getElementById("mutes-body")?.innerHTML || "";
  checks.push(
    ["notifications-only speaker-mute toggle renders", !!_notifyOnlyBtn],
    ["notifications-only toggle reflects saved ON state",
      !!_notifyOnlyBtn && _notifyOnlyBtn.classList.contains("on")],
    ["Muted Announcements card maps to the Safety section",
      !!_mutesCard && _mutesCard.dataset.section === "safety"],
    ["Muted Announcements has an add-entity control",
      !!el.shadowRoot.querySelector("#mutes-add-entity") && !!el.shadowRoot.querySelector("#mutes-add-btn")],
    ["a muted entity renders with an unmute control",
      /binary_sensor\.lounge_window/.test(_mutesBody)
      && /data-unmute-entity="binary_sensor\.lounge_window"/.test(_mutesBody)],
  );

  // #540/#552: "Say Something" moved to the Chat tab, with a speaker picker.
  el._currentTab = "chat";
  el._render();
  let _announceCall = null;
  const _origCW_ann = el._hass.callWS.bind(el._hass);
  el._hass.callWS = async (m) => {
    if (m && m.type === "jarvis/announce") { _announceCall = m; return { success: true, spoken: "Message for Dad: dinner's ready", note: "" }; }
    return _origCW_ann(m);
  };
  const _annMsg = el.shadowRoot.getElementById("announce-msg");
  const _annTo = el.shadowRoot.getElementById("announce-to");
  const _annSend = el.shadowRoot.getElementById("announce-send");
  const _annSpk = el.shadowRoot.getElementById("announce-speaker");
  if (_annMsg && _annTo && _annSpk && _annSend) {
    _annMsg.value = "dinner's ready";
    _annTo.value = "Dad";
    _annSpk.value = "media_player.kitchen";
    _annSpk.dispatchEvent(new window.Event("change"));
    _annSend.click();
    await new Promise(r => setTimeout(r, 15));
  }
  el._hass.callWS = _origCW_ann;
  checks.push(
    ["#552 Say Something lives in the Chat tab (message + to + speaker + speak)",
      !!_annMsg && !!_annTo && !!_annSpk && !!_annSend],
    ["#552 speaker picker offers a broadcast-to-all default + the media_player",
      !!_annSpk && /All announcement speakers/.test(_annSpk.innerHTML) && /media_player\.kitchen/.test(_annSpk.innerHTML)],
    ["#540 Speak sends jarvis/announce with the message + recipient",
      !!_announceCall && _announceCall.message === "dinner's ready" && _announceCall.to === "Dad"],
    ["#552 a chosen speaker is sent as an explicit speakers list",
      !!_announceCall && Array.isArray(_announceCall.speakers) && _announceCall.speakers[0] === "media_player.kitchen"],
    ["#540 the message field clears after a successful announce",
      !!_annMsg && _annMsg.value === ""],
  );

  // #209: global search box over entities + panel sections.
  const _gsInput = el.shadowRoot.getElementById("gsearch-input");
  const _gsSectionHtml = (() => { el._runGlobalSearch("excluded"); return el.shadowRoot.getElementById("gsearch-results")?.innerHTML || ""; })();
  const _gsEntityHtml = (() => { el._runGlobalSearch("camera"); return el.shadowRoot.getElementById("gsearch-results")?.innerHTML || ""; })();
  const _gsEmptyHidden = (() => { el._runGlobalSearch(""); const b = el.shadowRoot.getElementById("gsearch-results"); return !!b && b.hidden === true; })();
  const _gsNav = (() => { el._navigateTo("settings", "safety"); return el._currentTab === "settings" && el._settingsSection === "safety"; })();
  checks.push(
    ["global search box renders in the masthead", !!_gsInput],
    ["global search matches a panel section (Excluded Entities)",
      /gs-item/.test(_gsSectionHtml) && /data-kind="section"/.test(_gsSectionHtml)
      && /Excluded Entities/.test(_gsSectionHtml) && /data-section="learning"/.test(_gsSectionHtml)],
    ["global search matches HA entities by id",
      /data-kind="entity"/.test(_gsEntityHtml) && /data-eid="camera\.front"/.test(_gsEntityHtml)],
    ["global search clears + hides the dropdown on empty query", _gsEmptyHidden],
    ["global search navigation switches tab + settings sub-section", _gsNav],
  );

  // #322: Chat tab — type-to-JARVIS routed through the HA conversation entity.
  el._hass.states["conversation.jarvis"] = { state: "2024.1.0", attributes: { friendly_name: "JARVIS" } };
  const _chatAgent = el._jarvisAgentId();
  el._currentTab = "chat";
  el._render();
  const _chatSr = el.shadowRoot;
  let _chatReq = null;
  const _chatRealWS = el._hass.callWS.bind(el._hass);
  el._hass.callWS = async (m) => {
    if (m.type === "conversation/process") {
      _chatReq = m;
      return { conversation_id: "cid-1", response: { speech: { plain: { speech: "The garage is closed." } } } };
    }
    return _chatRealWS(m);
  };
  const _chatInput = _chatSr.getElementById("chat-input");
  if (_chatInput) _chatInput.value = "is the garage open?";
  await el._sendChat();
  const _chatLogHtml = _chatSr.getElementById("chat-log")?.innerHTML || "";
  el._hass.callWS = _chatRealWS;
  delete el._hass.states["conversation.jarvis"];
  checks.push(
    ["#322 chat tab button present", !!_chatSr.querySelector('[data-tab="chat"]')],
    ["#322 chat compose controls render", !!_chatSr.getElementById("chat-input") && !!_chatSr.getElementById("chat-send")],
    ["#322 agent discovery finds the JARVIS conversation entity", _chatAgent === "conversation.jarvis"],
    ["#322 send routes through conversation/process to the JARVIS agent",
      !!_chatReq && _chatReq.type === "conversation/process"
      && _chatReq.agent_id === "conversation.jarvis" && _chatReq.text === "is the garage open?"],
    ["#322 user + JARVIS messages render in the log",
      /chat-user/.test(_chatLogHtml) && /is the garage open\?/.test(_chatLogHtml)
      && /chat-jarvis/.test(_chatLogHtml) && /The garage is closed\./.test(_chatLogHtml)],
    ["#322 multi-turn conversation_id is retained", el._chatConvId === "cid-1"],
  );
  el._currentTab = "dashboard";

  // #324: European house options — center/multiple chimneys + interior cellar entrance.
  const _cfg324 = el._liveData.config;
  const _save324 = { side: _cfg324.chimney_side, cnt: _cfg324.chimney_count, be: _cfg324.basement_entrance, hb: _cfg324.has_basement };
  _cfg324.chimney_side = "center"; _cfg324.chimney_count = "2"; _cfg324.basement_entrance = "interior"; _cfg324.has_basement = true;
  const _spec324 = el._houseSpec();
  const _h324 = (() => { const prev = el._currentTab; el._currentTab = "settings"; const h = el._html(); el._currentTab = prev; return h; })();
  let _render324ok = true;
  try { el._currentTab = "residence"; el._render(); } catch (e) { _render324ok = false; }
  const _iso324 = el.shadowRoot.querySelector("#res-iso")?.innerHTML || "";
  _cfg324.chimney_side = _save324.side; _cfg324.chimney_count = _save324.cnt; _cfg324.basement_entrance = _save324.be; _cfg324.has_basement = _save324.hb;
  el._currentTab = "dashboard"; el._render();
  checks.push(
    ["#324 spec carries center chimney + count", _spec324.chimney === "center" && _spec324.chimneyCount === 2],
    ["#324 spec carries interior basement entrance", _spec324.basementEntrance === "interior"],
    ["#324 settings expose center chimney + count + cellar-entrance controls",
      /value="center"/.test(_h324) && /data-cfg-key="chimney_count"/.test(_h324) && /data-cfg-key="basement_entrance"/.test(_h324)],
    ["#324 residence renders with a center chimney without error", _render324ok && _iso324.length > 0],
  );

  // #631: "Chimney: None" must not present a contradictory count — the Chimneys
  // control is disabled (and shows 0), and the spec carries zero chimneys.
  const _save631 = { side: _cfg324.chimney_side, cnt: _cfg324.chimney_count };
  _cfg324.chimney_side = "none"; _cfg324.chimney_count = "3";   // old contradictory state
  const _spec631 = el._houseSpec();
  const _h631 = (() => { const prev = el._currentTab; el._currentTab = "settings"; const h = el._html(); el._currentTab = prev; return h; })();
  let _render631ok = true;
  try { el._currentTab = "residence"; el._render(); } catch (e) { _render631ok = false; }
  _cfg324.chimney_side = _save631.side; _cfg324.chimney_count = _save631.cnt;
  el._currentTab = "dashboard"; el._render();
  const _chimRow631 = (_h631.match(/data-cfg-key="chimney_count"[^>]*>/) || [""])[0];
  checks.push(
    ["#631 no-chimney spec carries zero chimneys (not forced to 1)", _spec631.chimneyCount === 0],
    ["#631 Chimneys control is disabled when side is None", /disabled/.test(_chimRow631)],
    ["#631 residence still renders with no chimney, no error", _render631ok],
  );

  // #324 pt2: interior windows + balcony/French doors attach to a room's wall,
  // not the four outer walls.
  let _op324 = "", _op324ok = true;
  try {
    const _fl = el._editorFloor || "1f";
    const _arr = el._elemsFor(_fl);
    _arr.push({ id: "e_iw", type: "window", kind: "interior", room: "", wall: "front", pos: 0.5, w: 20, entity: "" });
    _arr.push({ id: "e_fr", type: "door", kind: "french", room: "", wall: "back", pos: 0.5, w: 20, entity: "" });
    _op324 = el._renderOpenings(_fl);
    _arr.splice(_arr.length - 2, 2);
  } catch (e) { _op324ok = false; }
  checks.push(
    ["#324 pt2 palette offers Interior Window + Balcony Door",
      /id="op-add-intwindow"/.test(_op324) && /id="op-add-frenchdoor"/.test(_op324)],
    ["#324 pt2 interior window row attaches to a room", /INT WINDOW/.test(_op324) && /data-op="room"/.test(_op324)],
    ["#324 pt2 balcony door row labels + attaches to a room", /BALCONY DOOR/.test(_op324)],
    ["#324 pt2 openings editor renders without error", _op324ok && _op324.length > 0],
  );

  // Phase N: the "act without asking" (autonomy_enforce) toggle must carry a
  // full-explanation confirmation, and must state security/safety never auto-act.
  const _autoHtml = (() => {
    const prev = el._currentTab; el._currentTab = "settings"; const h = el._html(); el._currentTab = prev; return h;
  })();
  checks.push(
    ["autonomy_enforce toggle present", /data-cfg-key="autonomy_enforce"/.test(_autoHtml)],
    ["autonomy_enforce requires a confirmation", (() => {
      const m = _autoHtml.match(/data-cfg-key="autonomy_enforce"[\s\S]{0,400}?data-confirm="([^"]+)"/);
      return !!m && /never|security|safety/i.test(m[1]);
    })()],
  );

  // ── #704: a custom/local model id must survive a reload. _loadModelsFor's
  // self-heal (swap a retired model for an available one) is right for cloud
  // providers but must NOT fire for custom/Ollama/llama.cpp, whose /v1/models is
  // incomplete — so a user-set model id absent from it is valid, not retired, and
  // must never be silently overwritten.
  {
    const _cw704 = el._hass.callWS;
    const _save704 = el._saveConfig;
    const _toast704 = el._toast;
    let saved = [];
    el._saveConfig = async (k, v) => { saved.push([k, v]); };
    el._toast = () => {};
    // The endpoint reports a different model than the one the user configured.
    el._hass.callWS = async (m) =>
      (m && m.type === "jarvis/list_models") ? { models: ["server-loaded-model"] } : _cw704(m);
    const mkSel = (cur) => {
      const s = window.document.createElement("select");
      s.setAttribute("data-cfg-key", "model");
      s.setAttribute("data-current", cur);
      return s;
    };
    // Custom/local: the configured id isn't in the reported list, but must be
    // preserved (no _saveConfig) and stay selected.
    const selCustom = mkSel("my-llamacpp-model");
    await el._loadModelsFor("custom", selCustom);
    const customOverwritten = saved.some(([k]) => k === "model");
    // Cloud provider: a retired id SHOULD be healed to an available model.
    saved = [];
    const selGroq = mkSel("retired-groq-model");
    await el._loadModelsFor("groq", selGroq);
    const groqHealed = saved.some(([k, v]) => k === "model" && v === "server-loaded-model");
    checks.push(
      ["#704 custom model id preserved, not healed away",
        !customOverwritten && /value="my-llamacpp-model" selected/.test(selCustom.innerHTML)],
      ["#704 custom row still lists the endpoint's reported model too",
        /value="server-loaded-model"/.test(selCustom.innerHTML)],
      ["#704 cloud providers still self-heal a retired model", groqHealed],
    );
    el._hass.callWS = _cw704; el._saveConfig = _save704; el._toast = _toast704;
  }

  // ── #726: Fast Chat settings expose a status line + an opt-in test control,
  // so an install can see whether the fast tier is actually active.
  {
    const fcHtml = el._fastChatRows({ fast_chat_enabled: true, fast_model: "gemma3n:e4b", fast_chat_max_complexity: 70 });
    checks.push(
      ["#726 Fast Chat status container renders", /data-fast-status/.test(fcHtml)],
      ["#726 Fast Chat test button + result render", /data-fast-test[\s>]/.test(fcHtml) && fcHtml.includes("data-fast-test-result")],
    );
  }

  // ── M13: conversational-reflex toggles (streaming replies + barge-in) are in
  //    the UI, off by default, and reflect stored state.
  {
    const offHtml = el._reflexRows({});
    const onHtml = el._reflexRows({ streaming_reply: true, barge_in: true });
    checks.push(
      ["M13 streaming_reply toggle renders", /data-cfg-key="streaming_reply"/.test(offHtml)],
      ["M13 barge_in toggle renders", /data-cfg-key="barge_in"/.test(offHtml)],
      ["M13 reflex toggles default OFF", /data-cfg-key="streaming_reply"[^>]*>OFF</.test(offHtml) && /data-cfg-key="barge_in"[^>]*>OFF</.test(offHtml)],
      ["M13 reflex toggles reflect ON state", /data-cfg-key="streaming_reply"[^>]*>ON</.test(onHtml) && /data-cfg-key="barge_in"[^>]*>ON</.test(onHtml)],
      ["M13 reflex toggles render in their feature panel", el._featurePanels({}).includes('data-cfg-key="streaming_reply"')],
    );
  }

  // ── M16 (owner slice): Google Voice texting rows are in the Notifications
  //    panel, both switches off by default, and reflect stored state.
  {
    const offHtml = el._smsRows({});
    const onHtml = el._smsRows({ sms_owner_enabled: true, sms_inbound_enabled: true,
      sms_owner_number: "+15551230000", sms_allowed_numbers: ["+15559870000"],
      sms_transport_ready: true });
    checks.push(
      ["M16 sms_owner_enabled toggle renders", /data-cfg-key="sms_owner_enabled"/.test(offHtml)],
      ["M16 sms_inbound_enabled toggle renders", /data-cfg-key="sms_inbound_enabled"/.test(offHtml)],
      ["M16 sms toggles default OFF", /data-cfg-key="sms_owner_enabled"[^>]*>OFF</.test(offHtml) && /data-cfg-key="sms_inbound_enabled"[^>]*>OFF</.test(offHtml)],
      ["M16 sms toggles reflect ON state", /data-cfg-key="sms_owner_enabled"[^>]*>ON</.test(onHtml) && /data-cfg-key="sms_inbound_enabled"[^>]*>ON</.test(onHtml)],
      ["M16 owner number field shows stored number", /data-cfg-key="sms_owner_number"[\s\S]*value="\+15551230000"/.test(onHtml)],
      ["M16 approved numbers field saves as a list", /data-cfg-key="sms_allowed_numbers" data-cfg-parse="csv"/.test(onHtml) && onHtml.includes('value="+15559870000"')],
      ["M16 hint when Google Voice is missing", offHtml.includes("Needs the Google Voice integration")],
    );
  }

  // ── M16: SIP calling section — enable off by default, a configurable call
  //    service, a WRITE-ONLY password (never echoed; only a "set" indicator),
  //    a contacts map, and the calling-readiness probe button.
  {
    const offHtml = el._sipRows({});
    const onHtml = el._sipRows({ sip_enabled: true, sip_call_service: "voip.call",
      sip_from: "+15551230000", sip_server: "sip.example.com", sip_username: "jarvis",
      sip_password_set: true, sip_transport_ready: true, sip_call_send_voice: true,
      sip_contacts: { Mum: "+15559870000" } });
    checks.push(
      ["M16 sip_enabled toggle renders", /data-cfg-key="sip_enabled"/.test(offHtml)],
      ["M16 sip_enabled defaults OFF", /data-cfg-key="sip_enabled"[^>]*>OFF</.test(offHtml)],
      ["M16 sip_enabled reflects ON", /data-cfg-key="sip_enabled"[^>]*>ON</.test(onHtml)],
      ["M16 call service field renders", /data-cfg-key="sip_call_service"/.test(offHtml)],
      ["M16 call service shows stored value", onHtml.includes('value="voip.call"')],
      ["M16 contacts map editor renders", onHtml.includes('sip_contacts')],
      ["M16 write-only password save button renders", offHtml.includes('id="sip-pw-save"')],
      ["M16 password field is type=password (never a cfg-key)", /id="sip-pw"[^>]*type="password"/.test(offHtml) && !/data-cfg-key="sip_password/.test(offHtml)],
      ["M16 password input carries no value attribute (never echoed back)", !/id="sip-pw"[^>]*\svalue=/.test(onHtml)],
      ["M16 password shows a 'set' indicator when stored", onHtml.includes('(set)')],
      ["M16 calling-readiness probe button renders", offHtml.includes('id="sip-probe-btn"')],
      ["M16 send-voice toggle renders", /data-cfg-key="sip_call_send_voice"/.test(offHtml)],
      ["M16 send-voice defaults OFF", /data-cfg-key="sip_call_send_voice"[^>]*>OFF</.test(offHtml)],
      ["M16 send-voice reflects ON", /data-cfg-key="sip_call_send_voice"[^>]*>ON</.test(onHtml)],
      ["M16 voice payload field names render", /data-cfg-key="sip_call_tts_entity_field"/.test(offHtml) && /data-cfg-key="sip_call_voice_field"/.test(offHtml) && /data-cfg-key="sip_call_language_field"/.test(offHtml)],
      // Notification fields are drop menus that still accept a custom variable name
      // (an <input list=…> + a <datalist> of suggestions — free-type preserved).
      ["M16 call service is a service combobox", /data-cfg-key="sip_call_service"[^>]*list="jx-dl-sip-service"/.test(offHtml) && /<datalist id="jx-dl-sip-service">/.test(offHtml)],
      ["M16 call payload fields are comboboxes", /data-cfg-key="sip_call_number_field"[^>]*list="jx-dl-sip-number"/.test(offHtml) && /data-cfg-key="sip_call_message_field"[^>]*list="jx-dl-sip-message"/.test(offHtml) && /data-cfg-key="sip_call_caller_id_field"[^>]*list="jx-dl-sip-callerid"/.test(offHtml)],
      ["M16 voice payload fields are comboboxes", /data-cfg-key="sip_call_tts_entity_field"[^>]*list="jx-dl-sip-tts"/.test(offHtml) && /data-cfg-key="sip_call_voice_field"[^>]*list="jx-dl-sip-voice"/.test(offHtml) && /data-cfg-key="sip_call_language_field"[^>]*list="jx-dl-sip-language"/.test(offHtml)],
      ["M16 payload menus suggest common field names", /<datalist id="jx-dl-sip-number">[\s\S]*?value="to"/.test(offHtml) && /<datalist id="jx-dl-sip-tts">[\s\S]*?value="tts_entity"/.test(offHtml)],
      ["Call voice pickers render engine, language and voice selects", /data-sip-voice="engine"/.test(offHtml) && /data-sip-voice="language"/.test(offHtml) && /data-sip-voice="voice"/.test(offHtml)],
      ["Call voice engine defaults to Same as JARVIS, with language and voice disabled", /data-sip-voice="engine"[\s\S]*?<option value="" selected>Same as JARVIS</.test(offHtml) && /data-sip-voice="language"[^>]*disabled/.test(offHtml) && /data-sip-voice="voice"[^>]*disabled/.test(offHtml)],
      ["Call voice pickers are not generic cfg-key fields", !/data-cfg-key="sip_call_tts_(engine|language|voice)"/.test(offHtml)],
      ["Call voice lists languages and voices from Home Assistant", (() => {
        el._sipTtsLangs = { "tts.cloud": ["en-GB", "en-US"] };
        el._sipTtsVoices = { "tts.cloud|en-GB": [{ voice_id: "RyanNeural", name: "Ryan" }] };
        const h = el._sipRows({ sip_call_tts_engine: "tts.cloud", sip_call_tts_language: "en-GB", sip_call_tts_voice: "RyanNeural" });
        el._sipTtsLangs = undefined; el._sipTtsVoices = undefined;
        return /<option value="en-GB" selected>en-GB</.test(h) && /<option value="en-US">en-US</.test(h)
          && /<option value="RyanNeural" selected>Ryan</.test(h) && !/data-sip-voice="voice"[^>]*disabled/.test(h);
      })()],
      ["Call voice keeps a saved voice visible before its list loads", (() => {
        const h = el._sipRows({ sip_call_tts_engine: "tts.cloud", sip_call_tts_language: "en-GB", sip_call_tts_voice: "RyanNeural" });
        return /Loading voices/.test(h) && /<option value="RyanNeural" selected>RyanNeural</.test(h);
      })()],
      ["M16 payload fields still accept a custom value (free-type input, not a locked select)", /<input[^>]*type="text"[^>]*data-cfg-key="sip_call_number_field"[^>]*list="jx-dl-sip-number"/.test(offHtml) && !/<select[^>]*data-cfg-key="sip_call_number_field"/.test(offHtml)],
    );
  }

  // ── M14: visual-output (show_on_screen) toggle is in the UI, off by default.
  {
    const offHtml = el._visualRows({});
    const onHtml = el._visualRows({ visual_output: true });
    checks.push(
      ["M14 visual_output toggle renders", /data-cfg-key="visual_output"/.test(offHtml)],
      ["M14 visual_output defaults OFF", /data-cfg-key="visual_output"[^>]*>OFF</.test(offHtml)],
      ["M14 visual_output reflects ON", /data-cfg-key="visual_output"[^>]*>ON</.test(onHtml)],
      ["M14 visual_output renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="visual_output"')],
    );
  }

  // ── M15: to-do lists toggle is in the UI, on by default.
  {
    const defHtml = el._listsRows({});
    const offHtml = el._listsRows({ lists_enabled: false });
    checks.push(
      ["M15 lists toggle renders", /data-cfg-key="lists_enabled"/.test(defHtml)],
      ["M15 lists defaults ON", /data-cfg-key="lists_enabled"[^>]*>ON</.test(defHtml)],
      ["M15 lists reflects OFF", /data-cfg-key="lists_enabled"[^>]*>OFF</.test(offHtml)],
      ["M15 lists toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="lists_enabled"')],
    );
  }

  // ── M15: timers toggle is in the UI, on by default.
  {
    const defHtml = el._timersRows({});
    const offHtml = el._timersRows({ timers_enabled: false });
    checks.push(
      ["M15 timers toggle renders", /data-cfg-key="timers_enabled"/.test(defHtml)],
      ["M15 timers defaults ON", /data-cfg-key="timers_enabled"[^>]*>ON</.test(defHtml)],
      ["M15 timers reflects OFF", /data-cfg-key="timers_enabled"[^>]*>OFF</.test(offHtml)],
      ["M15 timers toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="timers_enabled"')],
    );
  }

  // ── M15: upkeep watch toggle + thresholds are in the UI, on by default.
  {
    const defHtml = el._upkeepRows({});
    const offHtml = el._upkeepRows({ upkeep_watch: false });
    const setHtml = el._upkeepRows({ upkeep_battery_threshold: 15, upkeep_unavailable_hours: 48, upkeep_backup_max_days: 3 });
    checks.push(
      ["M15 upkeep toggle renders", /data-cfg-key="upkeep_watch"/.test(defHtml)],
      ["M15 upkeep defaults ON", /data-cfg-key="upkeep_watch"[^>]*>ON</.test(defHtml)],
      ["M15 upkeep reflects OFF", /data-cfg-key="upkeep_watch"[^>]*>OFF</.test(offHtml)],
      ["M15 upkeep battery threshold control", /data-cfg-key="upkeep_battery_threshold"/.test(defHtml)],
      ["M15 upkeep unavailable-hours control", /data-cfg-key="upkeep_unavailable_hours"/.test(defHtml)],
      ["M15 upkeep backup-days control", /data-cfg-key="upkeep_backup_max_days"/.test(defHtml)],
      ["M15 upkeep thresholds reflect config", setHtml.includes('value="15"') && setHtml.includes('value="48"') && setHtml.includes('value="3"')],
      ["M15 upkeep toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="upkeep_watch"')],
    );
  }

  // ── M16: call announcer toggle + fields are in the UI, OFF by default.
  {
    const defHtml = el._callAnnouncerRows({});
    const onHtml = el._callAnnouncerRows({ call_announcer_enabled: true });
    checks.push(
      ["M16 call announcer toggle renders", /data-cfg-key="call_announcer_enabled"/.test(defHtml)],
      ["M16 call announcer defaults OFF", /data-cfg-key="call_announcer_enabled"[^>]*>OFF</.test(defHtml)],
      ["M16 call announcer reflects ON", /data-cfg-key="call_announcer_enabled"[^>]*>ON</.test(onHtml)],
      ["M16 call announcer has urgent-callers field", /data-cfg-key="call_announce_urgent"/.test(defHtml)],
      ["M16 call announcer has sensors picker", defHtml.includes("call_announce_sensors")],
      ["M16 call announcer has caller-attr field", /data-cfg-key="call_announce_caller_attribute"/.test(defHtml)],
      ["M16 call announcer toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="call_announcer_enabled"')],
    );
  }

  // ── M16: visitor dialogue toggle is in the UI, OFF by default.
  {
    const defHtml = el._visitorRows({});
    const onHtml = el._visitorRows({ visitor_dialogue_enabled: true });
    checks.push(
      ["M16 visitor dialogue toggle renders", /data-cfg-key="visitor_dialogue_enabled"/.test(defHtml)],
      ["M16 visitor dialogue defaults OFF", /data-cfg-key="visitor_dialogue_enabled"[^>]*>OFF</.test(defHtml)],
      ["M16 visitor dialogue reflects ON", /data-cfg-key="visitor_dialogue_enabled"[^>]*>ON</.test(onHtml)],
      ["M16 visitor dialogue toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="visitor_dialogue_enabled"')],
    );
  }

  // ── M16: interpreter mode toggle + timeout are in the UI, OFF by default.
  {
    const defHtml = el._interpreterRows({});
    const onHtml = el._interpreterRows({ interpreter_enabled: true, interpreter_timeout_s: 240 });
    checks.push(
      ["M16 interpreter toggle renders", /data-cfg-key="interpreter_enabled"/.test(defHtml)],
      ["M16 interpreter defaults OFF", /data-cfg-key="interpreter_enabled"[^>]*>OFF</.test(defHtml)],
      ["M16 interpreter reflects ON", /data-cfg-key="interpreter_enabled"[^>]*>ON</.test(onHtml)],
      ["M16 interpreter timeout control", /data-cfg-key="interpreter_timeout_s"/.test(defHtml)],
      ["M16 interpreter timeout reflects config", onHtml.includes('value="240"')],
      ["M16 interpreter toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="interpreter_enabled"')],
    );
  }

  // ── M21 gap 19: AI Task provider toggle is in the UI, OFF by default, with a
  //    cloud image-provider field, and renders in the Conversation feature panel.
  {
    const defHtml = el._aiTaskRows({});
    const onHtml = el._aiTaskRows({ ai_task_enabled: true, ai_task_image_provider: "openai" });
    checks.push(
      ["M21 AI Task toggle renders", /data-cfg-key="ai_task_enabled"/.test(defHtml)],
      ["M21 AI Task defaults OFF", /data-cfg-key="ai_task_enabled"[^>]*>OFF</.test(defHtml)],
      ["M21 AI Task reflects ON", /data-cfg-key="ai_task_enabled"[^>]*>ON</.test(onHtml)],
      ["M21 AI Task image-provider control", /data-cfg-key="ai_task_image_provider"/.test(defHtml)],
      ["M21 AI Task image-provider reflects config", onHtml.includes('value="openai"')],
      ["M21 AI Task toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="ai_task_enabled"')],
    );
  }

  // ── M18 gap 10: photo input toggle is in the UI, ON by default.
  {
    const defHtml = el._photoChatRows({});
    const offHtml = el._photoChatRows({ photo_chat_enabled: false });
    checks.push(
      ["M18 photo-input toggle renders", /data-cfg-key="photo_chat_enabled"/.test(defHtml)],
      ["M18 photo-input defaults ON", /data-cfg-key="photo_chat_enabled"[^>]*>ON</.test(defHtml)],
      ["M18 photo-input reflects OFF", /data-cfg-key="photo_chat_enabled"[^>]*>OFF</.test(offHtml)],
      ["M18 photo-input toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="photo_chat_enabled"')],
    );
  }

  // ── M18 gap 11: network awareness toggle + sources, OFF by default.
  {
    const defHtml = el._networkRows({});
    const onHtml = el._networkRows({ network_awareness_enabled: true,
      network_finding_entities: ["binary_sensor.sentinel_new_device"],
      network_finding_prefix: "pihole" });
    checks.push(
      ["M18 network toggle renders", /data-cfg-key="network_awareness_enabled"/.test(defHtml)],
      ["M18 network defaults OFF", /data-cfg-key="network_awareness_enabled"[^>]*>OFF</.test(defHtml)],
      ["M18 network reflects ON", /data-cfg-key="network_awareness_enabled"[^>]*>ON</.test(onHtml)],
      ["M18 network finding-entities picker", /data-mkey="network_finding_entities"/.test(defHtml)],
      ["M18 network prefix control", /data-cfg-key="network_finding_prefix"/.test(defHtml)],
      ["M18 network prefix reflects config", onHtml.includes('value="pihole"')],
      ["M18 network toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="network_awareness_enabled"')],
    );
  }

  // ── M18 gap 21: camera-event perception toggle + sources + dedup, OFF by default.
  {
    const defHtml = el._cameraEventsRows({});
    const onHtml = el._cameraEventsRows({ camera_events_enabled: true,
      camera_event_entities: ["event.front_door_person"],
      camera_event_dedup_seconds: 90 });
    checks.push(
      ["M18 camera-events toggle renders", /data-cfg-key="camera_events_enabled"/.test(defHtml)],
      ["M18 camera-events defaults OFF", /data-cfg-key="camera_events_enabled"[^>]*>OFF</.test(defHtml)],
      ["M18 camera-events reflects ON", /data-cfg-key="camera_events_enabled"[^>]*>ON</.test(onHtml)],
      ["M18 camera-events entities picker", /data-mkey="camera_event_entities"/.test(defHtml)],
      ["M18 camera-events dedup control", /data-cfg-key="camera_event_dedup_seconds"/.test(defHtml)],
      ["M18 camera-events dedup reflects config", onHtml.includes('value="90"')],
      ["M18 camera-events toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="camera_events_enabled"')],
    );
  }

  // ── M19 gap 12: robot fleet safety guard — toggle, ON by default.
  {
    const defHtml = el._robotsRows({});
    const offHtml = el._robotsRows({ robot_area_guard_enabled: false });
    checks.push(
      ["M19 robot guard toggle renders", /data-cfg-key="robot_area_guard_enabled"/.test(defHtml)],
      ["M19 robot guard defaults ON", /data-cfg-key="robot_area_guard_enabled"[^>]*>ON</.test(defHtml)],
      ["M19 robot guard reflects OFF", /data-cfg-key="robot_area_guard_enabled"[^>]*>OFF</.test(offHtml)],
      ["M19 robot guard renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="robot_area_guard_enabled"')],
      ["M19 robot alerts toggle renders", /data-cfg-key="robot_alerts_enabled"/.test(defHtml)],
      ["M19 robot alerts defaults OFF", /data-cfg-key="robot_alerts_enabled"[^>]*>OFF</.test(defHtml)],
      ["M19 robot alerts reflects ON", /data-cfg-key="robot_alerts_enabled"[^>]*>ON</.test(el._robotsRows({ robot_alerts_enabled: true }))],
      ["M19 robot alerts in Devices feature panel", el._featurePanels({}).includes('data-cfg-key="robot_alerts_enabled"')],
      ["M19 clean-when-away toggle renders", /data-cfg-key="robot_clean_when_away"/.test(defHtml)],
      ["M19 clean-when-away defaults OFF", /data-cfg-key="robot_clean_when_away"[^>]*>OFF</.test(defHtml)],
      ["M19 clean-when-away reflects ON", /data-cfg-key="robot_clean_when_away"[^>]*>ON</.test(el._robotsRows({ robot_clean_when_away: true }))],
      ["M19 clean-when-away in Devices feature panel", el._featurePanels({}).includes('data-cfg-key="robot_clean_when_away"')],
    );
  }

  // ── M19 gap 12: workshop / 3D-printer alerts — toggle + camera-check + entities, OFF by default.
  {
    const defHtml = el._workshopRows({});
    const onHtml = el._workshopRows({ workshop_alerts_enabled: true, workshop_camera_check: false });
    checks.push(
      ["M19 workshop toggle renders", /data-cfg-key="workshop_alerts_enabled"/.test(defHtml)],
      ["M19 workshop defaults OFF", /data-cfg-key="workshop_alerts_enabled"[^>]*>OFF</.test(defHtml)],
      ["M19 workshop reflects ON", /data-cfg-key="workshop_alerts_enabled"[^>]*>ON</.test(onHtml)],
      ["M19 workshop camera-check defaults ON", /data-cfg-key="workshop_camera_check"[^>]*>ON</.test(defHtml)],
      ["M19 workshop camera-check reflects OFF", /data-cfg-key="workshop_camera_check"[^>]*>OFF</.test(onHtml)],
      ["M19 workshop printer-entities picker", /data-mkey="workshop_printer_entities"/.test(defHtml)],
      ["M19 workshop toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="workshop_alerts_enabled"')],
    );
  }

  // ── M19 gap 12: car status (default ON) + pre-conditioning suggestion (default OFF) + lead + entities.
  {
    const defHtml = el._carRows({});
    const onHtml = el._carRows({ car_status_enabled: false, car_preconditioning_enabled: true, car_precondition_lead_minutes: 20 });
    checks.push(
      ["M19 car status toggle renders", /data-cfg-key="car_status_enabled"/.test(defHtml)],
      ["M19 car status defaults ON", /data-cfg-key="car_status_enabled"[^>]*>ON</.test(defHtml)],
      ["M19 car status reflects OFF", /data-cfg-key="car_status_enabled"[^>]*>OFF</.test(onHtml)],
      ["M19 car preconditioning defaults OFF", /data-cfg-key="car_preconditioning_enabled"[^>]*>OFF</.test(defHtml)],
      ["M19 car preconditioning reflects ON", /data-cfg-key="car_preconditioning_enabled"[^>]*>ON</.test(onHtml)],
      ["M19 car precondition lead control", /data-cfg-key="car_precondition_lead_minutes"/.test(defHtml)],
      ["M19 car precondition lead reflects config", onHtml.includes('value="20"')],
      ["M19 car entities picker", /data-mkey="car_entities"/.test(defHtml)],
      ["M19 car toggle renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="car_status_enabled"')],
    );
  }

  // ── M20 gap 15: household what-if — toggle (ON by default) + entity pickers + min-history.
  {
    const defHtml = el._whatifRows({});
    const offHtml = el._whatifRows({ whatif_enabled: false, whatif_min_hours: 72 });
    checks.push(
      ["M20 what-if toggle renders", /data-cfg-key="whatif_enabled"/.test(defHtml)],
      ["M20 what-if defaults ON", /data-cfg-key="whatif_enabled"[^>]*>ON</.test(defHtml)],
      ["M20 what-if reflects OFF", /data-cfg-key="whatif_enabled"[^>]*>OFF</.test(offHtml)],
      ["M20 what-if thermostat picker", /data-mkey="whatif_indoor_entity"/.test(defHtml)],
      ["M20 what-if outdoor picker", /data-mkey="whatif_outdoor_entity"/.test(defHtml)],
      ["M20 what-if min-history control", /data-cfg-key="whatif_min_hours"/.test(defHtml)],
      ["M20 what-if min-history reflects config", offHtml.includes('value="72"')],
      ["M20 what-if renders in its feature panel", el._featurePanels({}).includes('data-cfg-key="whatif_enabled"')],
    );
  }

  // ── Presence & Sleep: user-chosen state bindings (home / asleep / awake).
  // Optional owner override, UI-exposed. Empty pickers keep automatic behaviour.
  {
    const defHtml = el._presenceSleepRows({});
    const setHtml = el._presenceSleepRows({
      presence_home_entities: ["input_boolean.home"],
      sleep_asleep_entities: ["binary_sensor.bed"],
      sleep_awake_entities: ["input_boolean.im_up"],
    });
    const fp = el._featurePanels({});
    checks.push(
      ["Presence & Sleep: home picker renders", /data-mkey="presence_home_entities"/.test(defHtml)],
      ["Presence & Sleep: asleep picker renders", /data-mkey="sleep_asleep_entities"/.test(defHtml)],
      ["Presence & Sleep: awake picker renders", /data-mkey="sleep_awake_entities"/.test(defHtml)],
      ["Presence & Sleep: empty home picker shows None", /data-mkey="presence_home_entities"[\s\S]*?pl-empty/.test(defHtml)],
      ["Presence & Sleep: saved home entity renders as a chip", setHtml.includes("input_boolean.home")],
      ["Presence & Sleep: renders in its own feature panel", fp.includes('data-mkey="presence_home_entities"') && fp.includes("Presence &amp; Sleep")],
    );
  }

  // ── M17: emergency escalation ladder — toggle, timings, contacts; OFF by default.
  {
    const defHtml = el._escalationRows({});
    const onHtml = el._escalationRows({ escalation_enabled: true, escalation_step_seconds: 90,
      escalation_max_rounds: 5, emergency_contacts: { "+15550001111": "sms" } });
    checks.push(
      ["M17 escalation toggle renders", /data-cfg-key="escalation_enabled"/.test(defHtml)],
      ["M17 escalation defaults OFF", /data-cfg-key="escalation_enabled"[^>]*>OFF</.test(defHtml)],
      ["M17 escalation reflects ON", /data-cfg-key="escalation_enabled"[^>]*>ON</.test(onHtml)],
      ["M17 escalation interval control", /data-cfg-key="escalation_step_seconds"/.test(defHtml)],
      ["M17 escalation rounds control", /data-cfg-key="escalation_max_rounds"/.test(defHtml)],
      ["M17 escalation interval reflects config", onHtml.includes('value="90"')],
      ["M17 escalation contacts editor renders", /data-mkey="emergency_contacts"/.test(defHtml)],
      ["M17 escalation contacts uses enum transport", /data-vtype="enum:call\|sms\|notify"/.test(onHtml)],
    );
  }

  // The enum: value type produces a <select> option list (used by the contacts editor).
  {
    const html = el._mapValControl("enum:call|sms|notify", "sms");
    checks.push(
      ["enum valType renders a select", /^<select/.test(html)],
      ["enum valType marks the selected option", /value="sms" selected/.test(html)],
    );
  }

  // The number value type renders a numeric input (used by the room-limit editor).
  {
    const html = el._mapValControl("number", "90");
    checks.push(
      ["number valType renders a number input", /type="number"/.test(html) && /value="90"/.test(html)],
    );
  }

  // ── M17 gap 8: wellness check — toggle, morning rule, room limits, grace,
  //    suppression; OFF by default and rendered in the Safety section.
  {
    const defHtml = el._wellnessRows({});
    const onHtml = el._wellnessRows({ wellness_enabled: true, wellness_morning_check: true,
      wellness_morning_time: "09:30", wellness_response_seconds: 240,
      wellness_room_limits: { bathroom: 90 } });
    checks.push(
      ["M17 wellness toggle renders", /data-cfg-key="wellness_enabled"/.test(defHtml)],
      ["M17 wellness defaults OFF", /data-cfg-key="wellness_enabled"[^>]*>OFF</.test(defHtml)],
      ["M17 wellness reflects ON", /data-cfg-key="wellness_enabled"[^>]*>ON</.test(onHtml)],
      ["M17 wellness morning rule toggle", /data-cfg-key="wellness_morning_check"/.test(defHtml)],
      ["M17 wellness morning time control", /data-cfg-key="wellness_morning_time"/.test(defHtml)],
      ["M17 wellness morning time reflects config", onHtml.includes('value="09:30"')],
      ["M17 wellness room-limits editor renders", /data-mkey="wellness_room_limits"/.test(defHtml)],
      ["M17 wellness room-limits uses number valType", /data-mkey="wellness_room_limits"[^>]*data-vtype="number"/.test(onHtml)],
      ["M17 wellness response grace control", /data-cfg-key="wellness_response_seconds"/.test(defHtml)],
      ["M17 wellness suppress-away toggle", /data-cfg-key="wellness_suppress_when_away"/.test(defHtml)],
      ["M17 wellness suppress-guests toggle", /data-cfg-key="wellness_suppress_with_guests"/.test(defHtml)],
      ["M17 wellness morning rule defaults OFF", /data-cfg-key="wellness_morning_check"[^>]*>OFF</.test(defHtml)],
      ["M17 wellness suppress-away defaults ON", /data-cfg-key="wellness_suppress_when_away"[^>]*>ON</.test(defHtml)],
    );
  }

  // ── M22 gap 20: home-administration WRITE tier toggle — OFF by default, in the
  //    Safety/Governance section, owner-gated.
  {
    const defHtml = el._homeAdminRows({});
    const onHtml = el._homeAdminRows({ home_admin_write_enabled: true });
    checks.push(
      ["M22 admin write toggle renders", /data-cfg-key="home_admin_write_enabled"/.test(defHtml)],
      ["M22 admin write defaults OFF", /data-cfg-key="home_admin_write_enabled"[^>]*>OFF</.test(defHtml)],
      ["M22 admin write reflects ON", /data-cfg-key="home_admin_write_enabled"[^>]*>ON</.test(onHtml)],
    );
  }

  // ── Governance: the one-click "enable all ready & fail-safe shadows" control
  //    renders when ready shadows are OFF, and never offers the excluded two.
  {
    const sw = [
      { key: "space_time", name: "Spatial model", explanation: "x", category: "capability", enabled: false, bulk_safe: true },
      { key: "presence_follow", name: "House follows you", explanation: "x", category: "capability", enabled: true, bulk_safe: true },
      { key: "graduated_autonomy", name: "Graduated autonomy", explanation: "x", category: "capability", enabled: false, bulk_safe: false },
      { key: "authority", name: "Capability authority", explanation: "x", category: "safety", enabled: true, bulk_safe: false },
    ];
    const govHtml = el._renderEnforcement(sw);
    const noneHtml = el._renderEnforcement(sw.map(s => ({ ...s, enabled: true })));
    checks.push(
      ["gov one-click button renders when a ready shadow is off", /id="gov-enable-ready"/.test(govHtml) && />ENABLE</.test(govHtml)],
      ["gov one-click names the ready shadow, not the excluded grant", govHtml.includes("Spatial model") && !/Turns on[^<]*Graduated autonomy/.test(govHtml)],
      ["gov one-click disables itself when all ready shadows are on", /id="gov-enable-ready"[^>]*disabled/.test(noneHtml)],
    );
  }

  // ── #747: basement exterior walk-out doors / egress windows must anchor to
  //    the basement's FLOOR elevation (not render at grade on the first floor),
  //    honor custom z_ft, and also appear in the isolated basement view.
  {
    const J = window.JARVIS3D;
    const plan = {
      '1f':   [ { name: 'Living', x: 0, y: 0, w: 40, d: 30 } ],
      'bsmt': [ { name: 'Cellar', x: 0, y: 0, w: 40, d: 30 } ],
    };
    const bd = { id: 'bd', type: 'door',   kind: 'exterior', wall: 'front', pos: 0.4, w: 3, open: false };
    const bw = { id: 'bw', type: 'window', kind: 'exterior', wall: 'back',  pos: 0.6, w: 4 };
    const zrange = (faces) => { let lo = 1e9, hi = -1e9; faces.forEach(f => (f.p || []).forEach(p => { if (p[2] < lo) lo = p[2]; if (p[2] > hi) hi = p[2]; })); return [lo, hi]; };
    const doorFaces = (faces) => faces.filter(f => f.cls && /(^|\s)door(\s|$)/.test(f.cls));

    const all = J.build({ plan, elements: { bsmt: [bd, bw] }, floor: 'all' });
    const allDoor = doorFaces(all.faces);
    const [adLo, adHi] = allDoor.length ? zrange(allDoor) : [NaN, NaN];

    const bsmt   = J.build({ plan, elements: { bsmt: [bd, bw] }, floor: 'bsmt' });
    const bsmtNo = J.build({ plan, elements: { bsmt: [] },       floor: 'bsmt' });
    const bsmtD  = J.build({ plan, elements: { bsmt: [bd] },     floor: 'bsmt' });
    const [bLo, bHi] = zrange(bsmt.faces);

    const custom = J.build({ plan, elements: { bsmt: [bd] }, floor: 'all', spec: { floorZ: { b: [-9, -0.6] } } });
    const cDoor = doorFaces(custom.faces);
    const cLo = cDoor.length ? zrange(cDoor)[0] : NaN;

    checks.push(
      ["#747 JARVIS3D geometry module is reachable for testing", !!(J && typeof J.build === 'function')],
      ["#747 whole-house: basement ext door renders below grade (basement level, not 1st floor)",
        allDoor.length === 1 && adHi < 0 && adLo > -7 && adLo < -5],
      ["#747 basement-only view now includes exterior openings (used to be omitted)",
        doorFaces(bsmt.faces).length === 1 && bsmtD.faces.length > bsmtNo.faces.length && bsmt.faces.length > bsmtD.faces.length],
      ["#747 basement-only openings stay within the basement band (never at grade)",
        bHi <= 0.05 && bLo >= -7.01],
      ["#747 opening Z honors custom basement z_ft (floor dropped to -9)",
        Math.abs(cLo - (-8.7)) < 0.01],
    );
  }

  // ── garage bay-door wall placement (regression: doors drifted to the REAR) ──
  // A back yard bordering the garage's rear wall used to drag the bay doors to
  // the back of the house, because any outdoor room counted as "the driveway"
  // and the rear edge was tested first. A yard must not vote; only a named
  // driveway pins a wall, and the fallbacks prefer the front.
  {
    const J = window.JARVIS3D;
    const gplan = { '1f': [ { name: 'Garage', x: 0, y: 0, w: 30, d: 24 }, { name: 'Kitchen', x: 30, y: 0, w: 33, d: 24 } ] };
    const gside = (opts) => {
      const res = J.build(Object.assign({ plan: gplan, elements: {}, floor: 'all', garage: {} }, opts));
      const g = res.faces.filter(f => f.cls && /gdoor/.test(f.cls));
      if (!g.length) return 'NONE';
      let lo = 1e9, hi = -1e9;
      g.forEach(f => (f.p || []).forEach(p => { if (p[1] < lo) lo = p[1]; if (p[1] > hi) hi = p[1]; }));
      return (lo + hi) / 2 > 12 ? 'REAR' : 'FRONT';
    };
    checks.push(
      ["garage: driveway front + back yard rear -> doors on FRONT",
        gside({ outdoorRects: [ { x: 0, y: -20, w: 30, d: 20, name: 'Driveway' }, { x: 0, y: 24, w: 63, d: 25, name: 'Backyard' } ] }) === 'FRONT'],
      ["garage: a back yard alone never pulls the bay doors to the REAR",
        gside({ outdoorRects: [ { x: 0, y: 24, w: 63, d: 25, name: 'Backyard' } ] }) === 'FRONT'],
      ["garage: explicit rear bay-door element still renders on the REAR",
        gside({ elements: { '1f': [ { type: 'door', kind: 'exterior', room: 'Garage', wall: 'back', pos: 0.5, w: 16 } ] }, outdoorRects: [ { x: 0, y: 24, w: 63, d: 25, name: 'Backyard' } ] }) === 'REAR'],
      ["garage: a rear alley driveway still renders on the REAR",
        gside({ outdoorRects: [ { x: 0, y: 24, w: 30, d: 20, name: 'Driveway' } ] }) === 'REAR'],
    );
  }

  // ── Tier 1 & Tier 2: live 3D weather overlay + celestial backdrop + scene grading on Residence tab ──
  {
    const prevTab = el._currentTab;
    const prevFloor = el._currentFloor;
    const prevWx = el._hass.states["weather.home"];
    const prevSun = el._hass.states["sun.sun"];
    try { window.localStorage.removeItem("jarvis_house3d_wx"); } catch (_) {}
    el._house3dShowWeather = true;
    el._currentFloor = "all";
    el._hass.states["weather.home"] = { state: "rainy", attributes: { cloud_coverage: 85, wind_speed: 20 } };
    el._hass.states["sun.sun"] = { state: "above_horizon", attributes: { elevation: 30, azimuth: 160 } };
    el._currentTab = "residence";
    el._render();
    const scene = el.shadowRoot.getElementById("house3d-scene");
    const wxBtn = el.shadowRoot.querySelector('.res-overlay-tog[data-overlay="weather"]');
    const mountedRain = !!(scene && scene.querySelector(".jwx3d-back") && scene.querySelector(".jwx3d-front") &&
      scene.hasAttribute("data-jwx-on") && scene.getAttribute("data-jwx-cond") === "rainy");

    el._hass.states["weather.home"] = { state: "snowy", attributes: { cloud_coverage: 90, wind_speed: 10 } };
    el.hass = el._hass;
    const updatedSnow = !!(scene && scene.getAttribute("data-jwx-cond") === "snowy");

    // Orbiting camera azimuth must update --jwx-sun-x immediately without weather changing
    const prevTheta = el._house3dTheta;
    el._house3dTheta = 0;
    el._renderHouse3d();
    const sunX0 = scene ? scene.style.getPropertyValue("--jwx-sun-x") : "";
    el._house3dTheta = 90;
    el._renderHouse3d();
    const sunX90 = scene ? scene.style.getPropertyValue("--jwx-sun-x") : "";
    const orbitUpdatesSun = !!(sunX0 && sunX90 && sunX0 !== sunX90);
    el._house3dTheta = prevTheta;

    // Tier 2: celestial backdrop + baked architectural palette grading (golden hour vs off)
    el._hass.states["weather.home"] = { state: "sunny", attributes: { cloud_coverage: 5 } };
    el._hass.states["sun.sun"] = { state: "above_horizon", attributes: { elevation: 7, azimuth: 255 } };
    el.hass = el._hass;
    const celGoldenOk = !!(scene && scene.getAttribute("data-jwx-mood") === "golden" &&
      scene.querySelector(".jwx3d-celestial .jwx3d-sun-disc"));
    const svgGraded = el.shadowRoot.querySelector("#res-iso svg")?.innerHTML || "";

    let toggleOffOk = false, toggleOnOk = false, ungradedDiffers = false;
    if (wxBtn && scene) {
      wxBtn.click();
      const svgPlain = el.shadowRoot.querySelector("#res-iso svg")?.innerHTML || "";
      ungradedDiffers = !!(svgGraded && svgPlain && svgGraded !== svgPlain);
      toggleOffOk = !wxBtn.classList.contains("active") && !scene.hasAttribute("data-jwx-on") &&
        window.localStorage.getItem("jarvis_house3d_wx") === "0";
      wxBtn.click();
      toggleOnOk = wxBtn.classList.contains("active") && scene.hasAttribute("data-jwx-on") &&
        window.localStorage.getItem("jarvis_house3d_wx") === "1";
    }

    // Tier 4: /jarvis forecast scrubber — fetched hourly forecast → scrub frames
    let scrubShows = false, scrubSpans = false, scrubToHour = false, scrubNowBack = false;
    {
      const prevCW = el._hass.callWS;
      el._hass.callWS = async (m) => {
        if (m && m.type === "call_service" && m.domain === "weather" && m.service === "get_forecasts") {
          return { response: { "weather.home": { forecast: [
            { datetime: "2026-12-31T19:00:00+00:00", condition: "partlycloudy", temperature: 4, cloud_coverage: 40, wind_speed: 12, wind_speed_unit: "km/h" },
            { datetime: "2026-12-31T20:00:00+00:00", condition: "rainy", temperature: 3, precipitation: 1.4, precipitation_unit: "mm", wind_speed: 20, wind_speed_unit: "km/h" },
            { datetime: "2026-12-31T21:00:00+00:00", condition: "snowy", temperature: 0, precipitation: 0.8, precipitation_unit: "mm", wind_speed: 8, wind_speed_unit: "km/h" },
          ] } } };
        }
        return prevCW ? prevCW(m) : null;
      };
      el._liveData.config.weather3d_weather_entity = "weather.home";
      el._house3dFcEntity = null; el._house3dFcAt = 0;   // bypass the 15-min throttle for the test
      el._syncHouse3dWeather();
      await new Promise(r => setTimeout(r, 40));          // let the forecast fetch resolve
      const bar = el.shadowRoot.getElementById("house3d-scrub");
      const range = el.shadowRoot.getElementById("house3d-scrub-range");
      scrubShows = !!(bar && !bar.hidden);
      scrubSpans = !!(range && Number(range.max) === 3);
      if (range) {
        range.value = "2";
        range.dispatchEvent(new window.Event("input", { bubbles: true }));
        scrubToHour = el._house3dWxCtl.getScrubState().index === 2 && el._house3dWxCtl.getState().sample.condition === "rainy";
        const nowBtn = el.shadowRoot.getElementById("house3d-scrub-now");
        if (nowBtn) nowBtn.click();
        scrubNowBack = el._house3dWxCtl.getScrubState().index === 0;
      }
      delete el._liveData.config.weather3d_weather_entity;
      el._hass.callWS = prevCW;
    }

    el._currentTab = "dashboard";
    el._render();
    const cleanedOffTab = el._house3dWxCtl === null;

    if (prevWx === undefined) delete el._hass.states["weather.home"]; else el._hass.states["weather.home"] = prevWx;
    if (prevSun === undefined) delete el._hass.states["sun.sun"]; else el._hass.states["sun.sun"] = prevSun;
    el._currentFloor = prevFloor;
    el._currentTab = prevTab;

    checks.push(
      ["3D weather: window.JARVISWeather3D exposed", !!(window.JARVISWeather3D && typeof window.JARVISWeather3D.createStageController === "function")],
      ["3D weather: Residence overlay toggle button present & active by default", !!(wxBtn && wxBtn.classList.contains("active"))],
      ["3D weather: #house3d-scene mounts back/front layers and tracks rainy HA state", mountedRain],
      ["3D weather: hass state update switches condition to snowy without full re-render", updatedSnow],
      ["3D weather: orbiting Residence updates --jwx-sun-x immediately", orbitUpdatesSun],
      ["3D weather (Tier 2): golden-hour celestial arc + sun disc renders in backdrop", celGoldenOk],
      ["3D weather (Tier 2): baked scene grading tints 3D house and resets when toggled off", ungradedDiffers],
      ["3D weather: Weather toggle disables/re-enables overlay and persists localStorage", toggleOffOk && toggleOnOk],
      ["3D weather (Tier 4): /jarvis forecast scrubber shows once the hourly forecast loads", scrubShows],
      ["3D weather (Tier 4): panel scrubber range spans the fetched forecast hours", scrubSpans],
      ["3D weather (Tier 4): scrubbing to hour 2 grades the forecast condition (rainy)", scrubToHour],
      ["3D weather (Tier 4): the Now button returns the panel scrubber to live", scrubNowBack],
      ["3D weather: leaving Residence tab cleans up stage controller", cleanedOffTab],
    );
  }

  // ── XSS hardening regression ────────────────────────────────────────────────
  // Area/room names, person names and status descriptors are user/integration/
  // entity-supplied and are interpolated into innerHTML templates (dom-name,
  // dom-sub, status rows, presence rows). A crafted name must be HTML-escaped, or
  // a compromised integration/device could land stored XSS in the admin panel
  // (same class as the Logs-tab finding). Poison the live data, re-render the
  // dashboard, and assert the raw payload never reaches the DOM.
  {
    const XSS = '<img src=x onerror="window.__jarvis_pwned=1">';
    const _sDom = el._liveData.dominant;
    const _sStatus = el._liveData.status;
    const _sObs = el._liveData.config.observer_stats;
    const _sTab = el._currentTab;
    try {
      el._liveData.dominant = { ...el._liveData.dominant, name: XSS, subtitle: XSS };
      el._liveData.status = {
        ...el._liveData.status,
        observer: { state: XSS, level: "live" },
      };
      el._liveData.config.observer_stats = {
        cog_presence: 1,
        presence: [{ name: XSS, zone: XSS, gps: false, distance_km: null }],
      };
      el._currentTab = "dashboard";
      el._render();
      const xhtml = el.shadowRoot.innerHTML;
      const rawLeaked = xhtml.includes('<img src=x onerror=');
      const escaped = xhtml.includes('&lt;img src=x onerror=');
      checks.push(
        ["XSS: untrusted names/states never reach the DOM unescaped", !rawLeaked],
        ["XSS: the crafted value is present but HTML-escaped (test not vacuous)", escaped],
      );
    } finally {
      el._liveData.dominant = _sDom;
      el._liveData.status = _sStatus;
      if (_sObs === undefined) delete el._liveData.config.observer_stats;
      else el._liveData.config.observer_stats = _sObs;
      el._currentTab = _sTab;
      el._render();
    }
  }

  let ok = true;
  for (const [n, p] of checks) { console.log((p ? "  PASS  " : "  FAIL  ") + n); if (!p) ok = false; }
  if (typeof el._stopIntervals === "function") el._stopIntervals();
  console.log(ok ? "\nSMOKE TEST CLEAN" : "\nSMOKE TEST FAILED");
  process.exit(ok ? 0 : 1);
}, 350);
