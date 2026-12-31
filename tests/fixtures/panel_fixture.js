/**
 * Shared render fixture for jarvis-panel.js tests.
 *
 * Exposes a realistic jarvis/get_panel_data payload and a minimal `hass` stub
 * (callWS dispatcher + states + connection) good enough to make the panel render
 * its real layout. Used by the Playwright visual-width regression test; kept
 * here so the fixture is defined once and both jsdom and browser harnesses can
 * share it.  Pure data + closures — no DOM, no Node-only APIs — so it can be
 * injected verbatim into a browser page via page.addScriptTag.
 */
(function (root) {
  // A deliberately long-ish version so the masthead width test exercises the
  // real "J·A·R·V·I·S // v9.372.0 [ STATUS: … ]" row, not a short placeholder.
  const PANEL = {
    version: "9.372.0",
    lockdown: { active: true },      // LOCKDOWN badge is the widest status text
    status: {
      observer: { state: "RUNNING", level: "live" },
      sleep: { state: "ASLEEP", level: "warn" },
      llm_providers: { state: "1 READY", level: "live" },
      broadcast: { state: "ONLINE", level: "live" },
      notify: { state: "READY", level: "live" },
      satellites: { state: "8 / 8", level: "live" },
    },
    meta: { bedrooms: 3, areas_monitored: 14, announcements_today: 0, est_cost: "—", uptime: "6m" },
    dominant: {
      area_id: "garage", name: "Garage", subtitle: "Occupied · 26s", coord: "#09",
      temp: "66°", humidity: "52%", lights: "ON", satellite: "—", last_motion: "00:26",
    },
    areas: [
      { id: "garage", name: "Garage", caps: ["cam", "light"], active: true, bedroom: false,
        lights_on: 1, lights_total: 1, temp: "68°F", humidity: "51%",
        temp_entity: "sensor.garage_temp", humidity_entity: "sensor.garage_humidity", last_motion: "26s" },
      { id: "kitchen", name: "Kitchen", caps: ["sat", "spkr"], active: false, bedroom: false,
        lights_on: 0, lights_total: 0, temp: "71°F", humidity: null,
        temp_entity: "sensor.kitchen_temp", humidity_entity: null, last_motion: "12m" },
    ],
    onboarding: { dismissed: true, show: false, done_count: 1, total: 5, steps: [] },
    config: {
      floor_plan_address: "123 Example St, Springfield IL",
      banter_level: 2, recognition_source: "frigate", llm_face_recognition: true,
      cameras: [
        { entity_id: "camera.front", name: "Front Door", raw_name: "Front Door", outdoor: false, location_mode: "auto" },
        { entity_id: "camera.back", name: "Backyard", raw_name: "Backyard", outdoor: true, location_mode: "auto" },
      ],
      camera_names: {}, lockdown: { active: true },
    },
    suggestions: [],
    goals: [],
  };

  const FACES = {
    residents: ["Sam"], guests: [], guest_notes_in_context: true,
    references: ["sam"], reference_counts: { Sam: 2 }, llm_face_recognition: true,
    recent: [], recognition_source: "frigate",
  };

  function makeHass() {
    return {
      states: {},
      async callWS(m) {
        switch (m && m.type) {
          case "jarvis/get_panel_data": return JSON.parse(JSON.stringify(PANEL));
          case "jarvis/faces": return JSON.parse(JSON.stringify(FACES));
          case "jarvis/mutes": return { entities: [], categories: [], all: false };
          case "jarvis/update_config": return { ok: true };
          case "jarvis/activity_log": return { entries: [] };
          default: return {};
        }
      },
      connection: {
        subscribeEvents: async () => () => {},
        subscribeMessage: async () => () => {},
      },
      callService: async () => {},
    };
  }

  const api = { PANEL, FACES, makeHass };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.__JARVIS_PANEL_FIXTURE__ = api;
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this));
