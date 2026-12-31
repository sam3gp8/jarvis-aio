#!/usr/bin/env node
/**
 * Headless jsdom smoke test for <jarvis-kiosk> (custom_components/jarvis/frontend/jarvis-kiosk.js).
 * Mirrors scripts/smoke_panel.js: evaluates jarvis-panel.js (for JARVIS3D + JarvisPanel)
 * and jarvis-kiosk.js in jsdom, mounts <jarvis-kiosk> against realistic HA backend shapes,
 * and asserts live rendering, 3D residence controls, weather animations, camera stream
 * selection & escalation, 2-tap quick actions, real doors/mode contracts, M14 push
 * takeovers (?area= matching both area_id & display name, safeDashboardPath hardening,
 * safe lock matching), Tap-to-Talk, and clean teardown.
 */
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const repoRoot = path.resolve(__dirname, "..");
const panelSrc = fs.readFileSync(
  path.join(repoRoot, "custom_components/jarvis/frontend/jarvis-panel.js"),
  "utf8"
);
const kioskPath = path.join(
  repoRoot,
  "custom_components/jarvis/frontend/jarvis-kiosk.js"
);
const kioskSrc = fs.readFileSync(kioskPath, "utf8");

// Use a display-name ?area= parameter that differs from the HA area_id ("area_kitchen_01")
const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "http://homeassistant.local:8123/jarvis-kiosk?area=Main%20Kitchen",
  pretendToBeVisual: true,
});
const { window } = dom;
global.window = window;
global.document = window.document;
global.HTMLElement = window.HTMLElement;
global.customElements = window.customElements;
global.CustomEvent = window.CustomEvent;
global.Event = window.Event;
global.URL = window.URL;
global.requestAnimationFrame = (cb) => setTimeout(() => cb(Date.now()), 0);
global.cancelAnimationFrame = (id) => clearTimeout(id);
window.requestAnimationFrame = global.requestAnimationFrame;
window.cancelAnimationFrame = global.cancelAnimationFrame;

const errors = [];
window.addEventListener("error", (e) => errors.push(String(e.message || e.error)));

window.eval(panelSrc);
window.eval(kioskSrc);

function assert(cond, msg) {
  if (!cond) {
    console.error("FAIL:", msg);
    process.exit(1);
  }
}

async function flush(ms = 45) {
  await new Promise((r) => setTimeout(r, ms));
}

async function main() {
  assert(typeof window.JarvisPanel === "function", "window.JarvisPanel exposed");
  assert(customElements.get("jarvis-kiosk"), "<jarvis-kiosk> registered");

  const wsCalls = [];
  const svcCalls = [];
  const eventSubs = {};
  let unsubCount = 0;
  let lockdownActive = false;
  let currentMode = "away"; // Start in away to prove jarvis/mode { active } syncs from backend!

  const mockHass = {
    language: "en",
    user: { is_admin: true, name: "Sam" },
    areas: {
      area_kitchen_01: { area_id: "area_kitchen_01", name: "Main Kitchen" },
      study: { area_id: "study", name: "Study" },
      living: { area_id: "living", name: "Living Room" },
    },
    devices: {},
    entities: {
      "light.kitchen_pendant": { entity_id: "light.kitchen_pendant", area_id: "area_kitchen_01" },
      "light.study_lamp": { entity_id: "light.study_lamp", area_id: "study" },
      "light.router_led": { entity_id: "light.router_led", area_id: "study", entity_category: "diagnostic" },
      "light.excluded_accent": { entity_id: "light.excluded_accent", area_id: "study" },
    },
    states: {
      "weather.home": {
        entity_id: "weather.home",
        state: "snowy",
        attributes: {
          friendly_name: "Burlington",
          temperature: -3,
          temperature_unit: "°C",
          apparent_temperature: -6,
          humidity: 82,
          wind_speed: 14,
          wind_speed_unit: "km/h",
          forecast: [{ templow: -7, temperature: 1 }],
        },
      },
      "person.sam": {
        entity_id: "person.sam",
        state: "home",
        attributes: { friendly_name: "Sam" },
      },
      "person.alex": {
        entity_id: "person.alex",
        state: "not_home",
        attributes: { friendly_name: "Alex" },
      },
      "light.kitchen_pendant": {
        entity_id: "light.kitchen_pendant",
        state: "on",
        attributes: { friendly_name: "Kitchen Pendant", brightness: 200, supported_color_modes: ["brightness"] },
      },
      "light.router_led": {
        entity_id: "light.router_led",
        state: "on",
        attributes: { friendly_name: "Router Status LED" },
      },
      "light.excluded_accent": {
        entity_id: "light.excluded_accent",
        state: "on",
        attributes: { friendly_name: "Excluded Accent" },
      },
      "light.study_lamp": {
        entity_id: "light.study_lamp",
        state: "off",
        attributes: { friendly_name: "Study Lamp", supported_color_modes: ["onoff"] },
      },
      "camera.front": {
        entity_id: "camera.front",
        state: "idle",
        attributes: { friendly_name: "Front Door", access_token: "tok_front" },
      },
      "camera.front_hd": {
        entity_id: "camera.front_hd",
        state: "streaming",
        attributes: { friendly_name: "Front Door HD", access_token: "tok_front_hd" },
      },
      "camera.driveway": {
        entity_id: "camera.driveway",
        state: "idle",
        attributes: { friendly_name: "Driveway", access_token: "tok_drive" },
      },
      "calendar.personal": {
        entity_id: "calendar.personal",
        state: "off",
        attributes: {
          friendly_name: "Personal",
          message: "Team standup",
          // Always in the future so the "Next" tile (which now skips events
          // whose start has already passed) keeps finding it whenever this
          // smoke runs — a hardcoded date would silently age into the past.
          // Built from LOCAL components (the kiosk parses a Z-less string as
          // local) and pushed a day out so no timezone offset can land it
          // in the past.
          start_time: (() => {
            const d = new Date(Date.now() + 24 * 3600 * 1000);
            const p = (n) => String(n).padStart(2, "0");
            return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
          })(),
        },
      },
      // A stale all-day event that began at a past midnight. Its start_time is
      // earlier than the timed "Team standup" above, so before the past-event
      // filter it would wrongly win the "Next" tile and show an already-gone
      // time. The tile must keep showing "Team standup", not this.
      "calendar.work": {
        entity_id: "calendar.work",
        state: "on",
        attributes: {
          friendly_name: "Work",
          message: "Stale all-day",
          start_time: (() => {
            const d = new Date(Date.now() - 24 * 3600 * 1000);
            const p = (n) => String(n).padStart(2, "0");
            return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} 00:00:00`;
          })(),
        },
      },
      "lock.front_door": {
        entity_id: "lock.front_door",
        state: "locked",
        attributes: { friendly_name: "Front Door Lock" },
      },
      "conversation.jarvis": {
        entity_id: "conversation.jarvis",
        state: "unknown",
        attributes: { friendly_name: "JARVIS" },
      },
    },
    connection: {
      async subscribeEvents(cb, eventType) {
        if (!eventSubs[eventType]) eventSubs[eventType] = [];
        eventSubs[eventType].push(cb);
        return () => {
          unsubCount += 1;
          eventSubs[eventType] = (eventSubs[eventType] || []).filter((f) => f !== cb);
        };
      },
    },
    async callWS(msg) {
      wsCalls.push(msg);
      if (msg.type === "jarvis/get_panel_data") {
        return {
          version: "9.354.0",
          status: {
            observer: { state: "RUNNING", level: "live" },
            sleep: { state: "AWAKE", level: "live" },
            llm_providers: { state: "1 READY", level: "live" },
            broadcast: { state: "ONLINE", level: "live" },
            notify: { state: "READY", level: "live" },
            satellites: { state: "1 / 1", level: "live" },
          },
          meta: { bedrooms: 2, areas_monitored: 3, announcements_today: 2, est_cost: "$0.01", uptime: "2h" },
          dominant: {
            area_id: "area_kitchen_01",
            name: "Main Kitchen",
            subtitle: "active",
            coord: "—",
            temp: "21°C",
            humidity: "44%",
            lights: "1 / 1",
            satellite: "—",
            last_motion: "now",
          },
          areas: [
            { id: "area_kitchen_01", name: "Main Kitchen", active: true, lights_on: 1, lights_total: 1, temp: "21°C", humidity: "44%" },
            { id: "study", name: "Study", active: false, lights_on: 0, lights_total: 1, temp: "20°C", humidity: "42%" },
            { id: "living", name: "Living Room", active: false, lights_on: 0, lights_total: 0, temp: "21°C", humidity: "45%" },
          ],
          // Real door_state.get_door_states() returns { slot: "open" | "closed" } strings!
          doors: { front: "open", garage: "closed" },
          openings: { enabled: false, items: [] },
          lockdown: { active: lockdownActive },
          intrusion: { active: false },
          config: {
            honorific: "Sam",
            home_stories: "2",
            has_basement: true,
            excluded_entities: ["light.excluded_accent"],
            floor_plan_rooms: {
              "1f": {
                rooms: [
                  { name: "Main Kitchen", x: 10, y: 10, w: 60, h: 50, type: "room" },
                  { name: "Living Room", x: 75, y: 10, w: 70, h: 50, type: "room" },
                  // A rear-adjacent driveway. The main panel feeds this to the 3D
                  // engine so the garage doors face it; the kiosk must forward the
                  // same outdoor rects (see section 5c) or the two views disagree.
                  { name: "Driveway", x: 10, y: 65, w: 60, h: 25, type: "outdoor" },
                ],
              },
            },
            cameras: [
              { entity_id: "camera.front", name: "Front Door", enabled: true },
              { entity_id: "camera.driveway", name: "Driveway", enabled: true },
            ],
            camera_streams: {
              "camera.front": [
                { label: "HD", src: "camera.front_hd" },
                { label: "SD", src: "camera.front" },
              ],
            },
            camera_names: { "camera.front": "Front Door" },
          },
        };
      }
      if (msg.type === "jarvis/get_activity_log") {
        return {
          entries: [
            { ts: "21:41", urgency: "low", tag: "DOOR", msg: "Front door locked automatically", source: "observer" },
            { ts: "21:20", urgency: "medium", tag: "LIGHT", msg: "Kitchen lights dimmed for evening", source: "routine" },
          ],
        };
      }
      if (msg.type === "jarvis/mmwave_overview") {
        return {
          rooms: [{ area_id: "area_kitchen_01", name: "Main Kitchen", outdoor: false, state: "detecting" }],
          summary: { rooms_with_mmwave: 1, rooms_detecting: 1, total_sensors: 1 },
        };
      }
      if (msg.type === "jarvis/mode") {
        if (msg.action === "set") {
          currentMode = msg.mode;
          return { ok: true, mode: currentMode, active: currentMode };
        }
        // Real modes.mode_info() returns { active: ... } with NO `mode` key!
        return { active: currentMode, available: ["normal", "away", "party"] };
      }
      if (msg.type === "jarvis/set_lockdown") {
        lockdownActive = !!msg.on;
        return { ok: true, lockdown: { active: lockdownActive } };
      }
      if (msg.type === "jarvis/area_lights") {
        return {
          area_id: msg.area_id,
          name: "Main Kitchen",
          lights: [{ entity_id: "light.kitchen_pendant", name: "Kitchen Pendant", on: true }],
        };
      }
      if (msg.type === "jarvis/camera_snapshot") {
        return { image: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=" };
      }
      if (msg.type === "conversation/process") {
        return {
          conversation_id: "conv_kiosk_1",
          response: { speech: { plain: { speech: "Perimeter has 1 open door, Sam." } } },
        };
      }
      if (msg.type === "call_service" && msg.domain === "weather" && msg.service === "get_forecasts") {
        const eid = (msg.target && msg.target.entity_id) || "weather.home";
        return {
          response: {
            [eid]: {
              forecast: [
                { datetime: "2026-12-30T20:00:00+00:00", condition: "rainy", temperature: 3, precipitation: 1.4, precipitation_unit: "mm", wind_speed: 18, wind_speed_unit: "km/h" },
                { datetime: "2026-12-30T21:00:00+00:00", condition: "snowy", temperature: 0, precipitation: 0.6, precipitation_unit: "mm" },
                { datetime: "2026-12-30T22:00:00+00:00", condition: "partlycloudy", temperature: -1 },
              ],
            },
          },
        };
      }
      return {};
    },
    async callService(domain, service, data) {
      svcCalls.push({ domain, service, data });
      return {};
    },
  };

  // Mount <jarvis-kiosk> — intentionally set hass BEFORE panel to test microtask ordering
  const el = document.createElement("jarvis-kiosk");
  document.body.appendChild(el);
  el.hass = mockHass;
  el.panel = { config: { panel_module_url: "/jarvis_panel_static/jarvis-panel.js?v=test" } };
  await flush(90);

  const root = el.shadowRoot;
  assert(root, "kiosk attaches shadowRoot");

  // 1. Header, area tag, and real door_state perimeter check
  assert(root.querySelector(".k-wordmark")?.textContent.includes("JARVIS"), "wordmark rendered");
  assert(root.getElementById("k-area-tag")?.textContent.toLowerCase().includes("main kitchen"), "?area= reflected in header");
  assert(
    root.getElementById("perim-status")?.textContent === "1 open",
    "string doors:{front:'open'} renders '1 open', never false 'Secure'"
  );

  // 2. Real jarvis/mode { active: 'away' } syncs on boot
  assert(root.getElementById("act-away")?.classList.contains("active"), "Away button reflects backend active='away'");
  assert(root.getElementById("res-mode-lbl")?.textContent.startsWith("Away"), "Residence header reflects active='away'");

  // 3. Clock + colon preservation + Greeting + Next calendar event
  const colonBefore = root.querySelector(".clock-colon");
  assert(colonBefore, "clock colon span exists");
  el.hass = { ...mockHass };
  await flush(20);
  assert(root.querySelector(".clock-colon") === colonBefore, "clock colon span preserved across hass ticks (animation unbroken)");
  assert(root.getElementById("clock-greeting")?.textContent.includes("Sam"), "greeting includes honorific");
  assert(root.getElementById("clock-next-txt")?.textContent.includes("Team standup"), "next calendar event shown");
  assert(!root.getElementById("clock-next-txt")?.textContent.includes("Stale all-day"), "past event does not win the Next tile");

  // 3b. All-day event: when nothing timed is upcoming, a current all-day event
  // becomes the headline and shows "All day", never the stale "00:00" Sam saw on
  // "Next · New Year's Eve". An upcoming TIMED event still outranks an all-day one.
  const p2 = (n) => String(n).padStart(2, "0");
  const todayMidnight = (() => { const d = new Date(); return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} 00:00:00`; })();
  const tomorrowMidnight = (() => { const d = new Date(Date.now() + 24 * 3600 * 1000); return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} 00:00:00`; })();
  const allDayHass = { ...mockHass, states: { ...mockHass.states } };
  delete allDayHass.states["calendar.personal"];
  delete allDayHass.states["calendar.work"];
  allDayHass.states["calendar.holiday"] = {
    entity_id: "calendar.holiday",
    state: "on",
    attributes: { friendly_name: "Holidays", message: "New Year's Eve", all_day: true, start_time: todayMidnight, end_time: tomorrowMidnight },
  };
  el.hass = allDayHass;
  await flush(20);
  assert(root.getElementById("clock-next-txt")?.textContent.includes("New Year's Eve"), "all-day event becomes the Next tile when nothing timed is upcoming");
  assert(root.getElementById("clock-next-time")?.textContent === "All day", "all-day event shows 'All day', never a stale 00:00");
  // A timed event in the future must still beat the all-day one.
  allDayHass.states["calendar.standup"] = {
    entity_id: "calendar.standup",
    state: "off",
    attributes: {
      friendly_name: "Work", message: "Timed standup",
      start_time: (() => { const d = new Date(Date.now() + 3 * 3600 * 1000); return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}:${p2(d.getMinutes())}:00`; })(),
    },
  };
  el.hass = { ...allDayHass, states: { ...allDayHass.states } };
  await flush(20);
  assert(root.getElementById("clock-next-txt")?.textContent.includes("Timed standup"), "an upcoming timed event outranks a current all-day event");
  assert(root.getElementById("clock-next-time")?.textContent !== "All day", "a timed winner shows its time, not 'All day'");
  el.hass = { ...mockHass };
  await flush(20);

  // 4. Weather tile live atmosphere + NaN/non-numeric safety
  const wxTile = root.getElementById("tile-weather");
  assert(wxTile?.getAttribute("data-wx") === "snowy", "weather data-wx=snowy");
  assert(root.querySelectorAll(".wx-flake").length > 0, "snowy renders snowflake FX");
  assert(root.getElementById("wx-temp")?.textContent === "−3°", "negative temp formatted with minus sign");
  assert(root.getElementById("wx-indoor")?.textContent.includes("21"), "indoor climate chip shown");

  mockHass.states["weather.home"] = {
    ...mockHass.states["weather.home"],
    state: "lightning-rainy",
    attributes: { friendly_name: "Burlington", temperature: "unknown", humidity: 82, wind_speed: 18 },
  };
  el.hass = { ...mockHass };
  await flush(30);
  assert(wxTile.getAttribute("data-wx") === "lightning-rainy", "weather updates to lightning-rainy");
  assert(root.querySelector(".wx-storm-bolt"), "thunderstorm renders bolt FX");
  assert(root.getElementById("wx-temp")?.textContent === "--°", "non-numeric temp renders '--°', never NaN or '−-°'");
  assert(
    !(root.getElementById("wx-hi-lo")?.textContent.includes("82%") && root.getElementById("wx-note")?.textContent.includes("82%")),
    "humidity is not duplicated across hi-lo and note when forecast is absent"
  );

  // 5. 3D Residence hero + unconditional .lamp-hit popover assertion + presence
  const svg = root.querySelector("#house3d-mount svg");
  assert(svg, "3D residence renders real JARVIS3D SVG");

  // 3D weather forecast scrubber (Tier 4): fetched hourly forecast → scrub frames
  await flush(30);
  const scrub = root.getElementById("res-scrub");
  assert(scrub, "forecast scrubber markup present");
  assert(!scrub.hidden, "forecast scrubber shows once the hourly forecast loads");
  const scrubRange = root.getElementById("res-scrub-range");
  assert(scrubRange && Number(scrubRange.max) === 3, "scrubber range spans the fetched forecast hours");
  scrubRange.value = "1";
  scrubRange.dispatchEvent(new window.Event("input", { bubbles: true }));
  await flush(20);
  assert(el._wx3dCtl.getScrubState().index === 1, "scrubbing to hour 1 updates the controller scrub index");
  assert(el._wx3dCtl.getState().sample.condition === "rainy", "scrubbed frame grades the forecast condition (rainy)");
  root.getElementById("res-scrub-now").click();
  await flush(20);
  assert(el._wx3dCtl.getScrubState().index === 0, "the Now button returns the scrubber to live");
  const lampHit = root.querySelector("#house3d-mount .lamp-hit");
  assert(lampHit, ".lamp-hit rendered for lit Main Kitchen (no vacuous skip)");
  lampHit.dispatchEvent(new window.Event("pointerdown", { bubbles: true, cancelable: true }));
  await flush(30);
  assert(root.getElementById("room-pop")?.classList.contains("show"), "lamp-hit opens room popover");
  root.getElementById("pop-toggle").click();
  await flush(30);
  assert(
    svcCalls.some((c) => c.domain === "light" && c.service === "turn_off" && c.data.entity_id.includes("light.kitchen_pendant")),
    "room popover toggles room light"
  );

  const roofBtn = root.getElementById("tool-roof");
  assert(roofBtn?.classList.contains("on"), "Roof tool starts on");
  roofBtn.click();
  assert(!roofBtn.classList.contains("on"), "Roof tool toggles off");
  root.getElementById("tool-cams").click();
  assert(root.getElementById("tool-cams").classList.contains("on"), "Cams tool toggles on");

  // 5c. Garage-door parity with the main panel. The garage-door wall is computed
  // INSIDE the shared JARVIS3D engine from the outdoor rects (driveway/yard
  // adjacency) passed to renderSVG. The panel passes them; the kiosk used not to,
  // so it fell through to the always-front fallback — drawing the doors on the
  // front while the panel honoured a rear driveway and drew them on the rear.
  // (This is the kiosk-vs-panel divergence Sam reported.) Guard that the kiosk now
  // forwards the SAME rects, so the engine places the doors identically in both.
  let capturedOpts = null;
  const realRenderSVG = window.JARVIS3D.renderSVG;
  window.JARVIS3D.renderSVG = function (opts) { capturedOpts = opts; return realRenderSVG.call(this, opts); };
  try {
    el._renderResidence3d();
  } finally {
    window.JARVIS3D.renderSVG = realRenderSVG;
  }
  assert(capturedOpts && Array.isArray(capturedOpts.outdoorRects), "kiosk passes outdoorRects to the 3D engine (garage-door parity with the panel)");
  assert(
    (capturedOpts.outdoorRects || []).some((r) => r && r.name === "Driveway"),
    "kiosk forwards the rear driveway rect, so garage doors land on the same wall as the panel"
  );

  // 5b. Tier 1 & Tier 2 live 3D weather overlay + scene grading on Kiosk Residence stage (whole-house view)
  const resStage = root.getElementById("res-stage");
  assert(root.getElementById("jwx3d-styles"), "Kiosk injects shared JARVISWeather3D styles");
  assert(resStage?.querySelector(".jwx3d-back") && resStage?.querySelector(".jwx3d-front"), "3D stage mounts weather back/front layers");
  assert(resStage?.querySelector(".jwx3d-back .jwx3d-celestial"), "3D stage mounts Tier 2 celestial backdrop SVG");
  assert(resStage?.hasAttribute("data-jwx-on") && resStage?.getAttribute("data-jwx-cond") === "lightning-rainy" && resStage?.hasAttribute("data-jwx-mood"),
    "3D stage mirrors live lightning-rainy condition & sky mood");
  const svgGradedKiosk = root.querySelector("#house3d-mount svg")?.innerHTML || "";
  const wx3dBtn = root.getElementById("tool-wx");
  assert(wx3dBtn?.classList.contains("on"), "Wx 3D tool starts on");
  wx3dBtn.click();
  const svgPlainKiosk = root.querySelector("#house3d-mount svg")?.innerHTML || "";
  assert(!wx3dBtn.classList.contains("on") && !resStage.hasAttribute("data-jwx-on"), "Wx tool toggles 3D weather off");
  assert(svgGradedKiosk && svgPlainKiosk && svgGradedKiosk !== svgPlainKiosk, "Toggling Wx off removes Tier 2 baked palette grading");
  assert(window.localStorage.getItem("jarvis_house3d_wx") === "0", "Wx tool persists off state");
  wx3dBtn.click();
  assert(wx3dBtn.classList.contains("on") && resStage.hasAttribute("data-jwx-on"), "Wx tool toggles 3D weather back on");

  const flBtn = root.querySelector('.seg-btn[data-floor="1f"]');
  assert(flBtn, "1F storey button exists");
  flBtn.click();
  assert(flBtn.classList.contains("on"), "1F storey button activates");

  const chips = Array.from(root.querySelectorAll(".p-chip")).map((c) => c.textContent);
  assert(chips.some((t) => t.includes("Sam")), "home person rendered");
  assert(chips.some((t) => t.includes("Alex") && t.includes("Away")), "away person rendered");

  // 6. Camera tile (HD stream preference + dot switch + fallback escalation + safe lock matching)
  const camImg = root.querySelector("#cam-viewport img");
  assert(camImg, "camera image rendered");
  assert(
    camImg.getAttribute("src").includes("camera.front_hd") && camImg.getAttribute("src").includes("tok_front_hd"),
    "camera tile honors camera_streams HD default and src access token"
  );
  const camDots = root.querySelectorAll(".cam-dot-btn");
  assert(camDots.length === 2, "2 camera dots rendered");
  camDots[1].click();
  await flush(20);
  assert(root.getElementById("cam-name")?.textContent.includes("Driveway"), "dot click switches camera");

  // Tapping unrelated camera (camera.driveway) must NOT expose Unlock button for lock.front_door!
  root.getElementById("tile-camera").click();
  await flush(20);
  assert(root.getElementById("push-overlay")?.classList.contains("open"), "tapping camera opens live view");
  assert(el._wx3dCtl?.getState().paused === true, "3D weather pauses while takeover overlay is open");
  assert(root.getElementById("push-kind-lbl")?.textContent === "Live camera view", "manual camera tap says 'Live camera view', not M14 push");
  assert(root.getElementById("push-unlock")?.style.display === "none", "unrelated camera hides lock.front_door unlock button");
  root.getElementById("push-dismiss").click();
  await flush(10);
  assert(el._wx3dCtl?.getState().paused === false, "3D weather resumes after takeover overlay closes");

  // Camera fallback escalation: stream error -> proxy still -> WS snapshot
  const liveImg = root.querySelector("#cam-viewport img");
  liveImg.dispatchEvent(new window.Event("error"));
  await flush(20);
  assert(liveImg.getAttribute("src").includes("/api/camera_proxy/"), "1st camera error falls back to proxy still");
  liveImg.dispatchEvent(new window.Event("error"));
  await flush(40);
  assert(liveImg.getAttribute("src").startsWith("data:image/jpeg;base64,"), "2nd camera error falls back to jarvis/camera_snapshot WS");

  // 7. Activity tile
  assert(root.getElementById("act-list")?.textContent.includes("Front door locked automatically"), "activity log rendered");

  // 8. Quick actions dock (2-tap guards + exclusion-aware all-off + Away toggle back to normal)
  const lockBtn = root.getElementById("act-lockdown");
  lockBtn.click();
  await flush(20);
  assert(!wsCalls.some((m) => m.type === "jarvis/set_lockdown"), "1st lockdown tap must NOT fire WS");
  assert(lockBtn.classList.contains("confirming"), "1st lockdown tap enters confirming state");
  lockBtn.click();
  await flush(30);
  assert(wsCalls.some((m) => m.type === "jarvis/set_lockdown" && m.on === true), "2nd lockdown tap arms lockdown");
  assert(root.getElementById("kiosk-frame")?.classList.contains("lockdown-active"), "lockdown UI syncs");

  const prevLightOffCalls = svcCalls.filter((c) => c.domain === "light" && c.service === "turn_off").length;
  const allOffBtn = root.getElementById("act-alloff");
  allOffBtn.click();
  await flush(20);
  assert(svcCalls.filter((c) => c.domain === "light" && c.service === "turn_off").length === prevLightOffCalls, "1st all-lights-off tap does NOT fire");
  allOffBtn.click();
  await flush(30);
  const allOffCall = svcCalls.filter((c) => c.domain === "light" && c.service === "turn_off").pop();
  assert(
    allOffCall && allOffCall.data.entity_id.includes("light.kitchen_pendant")
      && !allOffCall.data.entity_id.includes("light.router_led")
      && !allOffCall.data.entity_id.includes("light.excluded_accent"),
    "All lights off excludes diagnostic and excluded_entities lights"
  );

  root.getElementById("act-goodnight").click();
  await flush(30);
  assert(svcCalls.some((c) => c.domain === "jarvis" && c.service === "routine" && c.data.name === "goodnight"), "Good night runs jarvis.routine goodnight");

  // Because backend started in away, tapping Away toggles back to normal!
  root.getElementById("act-away").click();
  await flush(30);
  assert(wsCalls.some((m) => m.type === "jarvis/mode" && m.action === "set" && m.mode === "normal"), "Away button toggles active away -> normal");

  // 9. M14 Push Takeover: ?area=Main Kitchen matches screen_area=area_kitchen_01 via hass.areas!
  assert((eventSubs["jarvis_show_on_screen"] || []).length === 1, "subscribed to jarvis_show_on_screen");
  const pushHandler = eventSubs["jarvis_show_on_screen"][0];
  const pushOverlay = root.getElementById("push-overlay");

  pushHandler({ data: { content: "camera", camera_entity: "camera.front", screen_area: "bedroom" } });
  await flush(20);
  assert(!pushOverlay.classList.contains("open"), "push for different area ignored");

  pushHandler({ data: { content: "camera", camera_entity: "camera.front", screen_area: "area_kitchen_01" } });
  await flush(20);
  assert(pushOverlay.classList.contains("open"), "area_id push matches display-name ?area=Main Kitchen via hass.areas");
  assert(root.getElementById("push-kind-lbl")?.textContent === "Showing now · M14 push", "M14 push label shown");
  assert(root.querySelector("#push-bg-mount img")?.getAttribute("src").includes("camera.front_hd"), "push renders live camera feed");
  assert(root.getElementById("push-unlock")?.textContent.includes("Front Door Lock"), "matched lock shows friendly name");
  const beforeTxt = root.getElementById("push-countdown")?.textContent;
  root.getElementById("push-extend").click();
  await flush(10);
  assert(root.getElementById("push-countdown")?.textContent !== beforeTxt, "+60s extends countdown");
  root.getElementById("push-dismiss").click();
  await flush(10);
  assert(!pushOverlay.classList.contains("open"), "BACK TO HOME closes push takeover");

  // Dashboard push -> iframe + strict URL/backslash/tab/self-frame rejection
  pushHandler({ data: { content: "agenda", path: "lovelace/agenda", screen_area: "area_kitchen_01" } });
  await flush(20);
  assert(pushOverlay.classList.contains("open"), "dashboard push opens takeover");
  assert(root.querySelector("#push-bg-mount iframe")?.getAttribute("src").includes("/lovelace/agenda"), "dashboard push renders iframe");
  root.getElementById("push-dismiss").click();

  for (const badPath of ["javascript:alert(1)", "https://evil.example/phish", "/\\evil.example", "\\\\evil.example", "/\t/evil.example", "/jarvis-kiosk"]) {
    pushHandler({ data: { content: "agenda", path: badPath, screen_area: "area_kitchen_01" } });
    await flush(10);
    assert(!pushOverlay.classList.contains("open"), `unsafe push path rejected: ${JSON.stringify(badPath)}`);
  }

  // 10. Tap to Talk overlay + conversation/process
  root.getElementById("btn-talk").click();
  await flush(20);
  assert(root.getElementById("talk-overlay")?.classList.contains("open"), "Tap to Talk opens overlay");
  root.getElementById("talk-input").value = "Status report";
  root.getElementById("talk-form").dispatchEvent(new window.Event("submit", { cancelable: true }));
  await flush(40);
  assert(
    wsCalls.some((m) => m.type === "conversation/process" && m.text === "Status report" && m.agent_id === "conversation.jarvis"),
    "Talk sends conversation/process to conversation.jarvis"
  );
  assert(root.getElementById("talk-reply")?.textContent.includes("Perimeter has 1 open door"), "Talk renders JARVIS reply");
  root.getElementById("talk-close").click();

  // 11. Non-admin lockdown rejection surfaces toast cleanly without crashing
  const origWS = mockHass.callWS;
  el.hass = {
    ...mockHass,
    callWS: async (m) => {
      if (m.type === "jarvis/set_lockdown") throw { code: "unauthorized", message: "Forbidden" };
      return origWS(m);
    },
  };
  lockBtn.click();
  lockBtn.click();
  await flush(30);
  assert(root.getElementById("k-toast")?.textContent.toLowerCase().includes("admin"), "non-admin lockdown error shows clear toast");
  el.hass = mockHass;

  // 12. Teardown & reconnect restoration
  el.remove();
  await flush(20);
  assert(unsubCount >= 1, "disconnectedCallback unsubscribes HA event listeners");
  assert(el._wx3dCtl === null && !resStage.hasAttribute("data-jwx-on"), "disconnectedCallback destroys 3D weather controller & inline state");
  document.body.appendChild(el);
  await flush(20);
  assert(el._wx3dCtl !== null && resStage.hasAttribute("data-jwx-on"), "connectedCallback re-mounts 3D weather controller on reconnect");
  el.remove();
  await flush(15);

  // 13. Open Kiosk launch button in main <jarvis-panel> masthead
  const panelEl = document.createElement("jarvis-panel");
  document.body.appendChild(panelEl);
  panelEl.hass = mockHass;
  await flush(60);
  let locChanged = false;
  window.addEventListener("location-changed", () => { locChanged = true; }, { once: true });
  const kBtn = panelEl.shadowRoot?.getElementById("kiosk-btn");
  assert(kBtn, "<jarvis-panel> masthead renders #kiosk-btn");
  kBtn.click();
  assert(window.location.pathname === "/jarvis-kiosk" && locChanged, "clicking #kiosk-btn navigates to /jarvis-kiosk");
  panelEl.remove();

  assert(errors.length === 0, "Zero runtime errors: " + errors.join("; "));

  console.log("PASS: jarvis-kiosk smoke test (13/13 regression suites green)");
  process.exit(0);
}

main().catch((err) => {
  console.error("FAIL:", err);
  process.exit(1);
});
