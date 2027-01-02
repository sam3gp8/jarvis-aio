/**
 * Visual-width regression test for jarvis-panel.js (real browser layout).
 *
 * jsdom computes no layout, so the smoke suite can't catch a CSS regression that
 * clips or overflows at a given screen width — exactly the class of bug that
 * shipped the cut-off version number in the masthead at phone width. This renders
 * the real custom element under headless Chromium at phone, tablet and desktop
 * widths and asserts layout invariants that a clipped/overflowing header breaks:
 *
 *   - the page never scrolls sideways (no horizontal overflow);
 *   - the masthead's own content fits inside it (no inner overflow);
 *   - the brand block ("J·A·R·V·I·S // v… [ STATUS ]") is fully on-screen; and
 *   - the version span is visible (non-zero box) and its right edge is on-screen.
 *
 * It also guards the portrait-tablet overflow clip (#906): at a 601–900px width a
 * stray unbreakable child (long log line, wide settings row) inside .app must be
 * clipped by `.app { overflow-x: hidden }` rather than pushing the whole page
 * sideways. Without that rule in the ≤900px media query this scrolls the page.
 *
 * Invariants are geometric, not pixel screenshots, so they're stable across
 * fonts and engines. Run: node tests/visual/panel_widths.test.js
 */
const path = require("path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..", "..");
const PANEL = path.join(ROOT, "custom_components", "jarvis", "frontend", "jarvis-panel.js");
const FIXTURE = path.join(ROOT, "tests", "fixtures", "panel_fixture.js");

// width label → viewport width in CSS px (height generous so nothing is cut
// vertically; we only assert horizontal invariants).
const WIDTHS = [
  { label: "phone", w: 360 },
  { label: "tablet", w: 768 },
  { label: "desktop", w: 1280 },
];

let failures = 0;
function check(cond, msg) {
  if (cond) { console.log(`  PASS  ${msg}`); }
  else { console.log(`  FAIL  ${msg}`); failures++; }
}

async function measureAt(browser, w) {
  const context = await browser.newContext({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(String(e)));
  await page.setContent("<!DOCTYPE html><html><head><meta charset='utf-8'></head><body></body></html>");
  await page.addScriptTag({ path: FIXTURE });
  await page.addScriptTag({ path: PANEL });

  await page.evaluate(async () => {
    const el = document.createElement("jarvis-panel");
    document.body.appendChild(el);
    el.hass = window.__JARVIS_PANEL_FIXTURE__.makeHass();
    // Wait for the async get_panel_data fetch + render to produce the masthead.
    const t0 = Date.now();
    while (Date.now() - t0 < 5000) {
      const sr = el.shadowRoot;
      if (sr && sr.querySelector(".masthead") && sr.querySelector(".brand")) return;
      await new Promise((r) => setTimeout(r, 50));
    }
    throw new Error("panel did not render a masthead within 5s");
  });

  const m = await page.evaluate(() => {
    const el = document.querySelector("jarvis-panel");
    const sr = el.shadowRoot;
    const r = (sel) => {
      const n = sr.querySelector(sel);
      if (!n) return null;
      const b = n.getBoundingClientRect();
      return { x: b.x, right: b.right, w: b.width, h: b.height };
    };
    return {
      innerWidth: window.innerWidth,
      docScroll: document.documentElement.scrollWidth,
      docClient: document.documentElement.clientWidth,
      masthead: (() => { const n = sr.querySelector(".masthead"); return n ? { scrollW: n.scrollWidth, clientW: n.clientWidth } : null; })(),
      brand: r(".brand"),
      version: r(".brand > span:not(.status-badge)"),
    };
  });

  await context.close();
  return { m, errs };
}

// #906 regression: render at a portrait-tablet width, inject a stray child far
// wider than the panel into .app, and assert it is clipped (no sideways page
// scroll). Without `.app { overflow-x: hidden }` in the ≤900px media query the
// stray child overflows up to the document and the whole page scrolls sideways.
async function measureOverflowClip(browser, w) {
  const context = await browser.newContext({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(String(e)));
  await page.setContent("<!DOCTYPE html><html><head><meta charset='utf-8'></head><body></body></html>");
  await page.addScriptTag({ path: FIXTURE });
  await page.addScriptTag({ path: PANEL });

  await page.evaluate(async () => {
    const el = document.createElement("jarvis-panel");
    document.body.appendChild(el);
    el.hass = window.__JARVIS_PANEL_FIXTURE__.makeHass();
    const t0 = Date.now();
    while (Date.now() - t0 < 5000) {
      const sr = el.shadowRoot;
      if (sr && sr.querySelector(".app")) return;
      await new Promise((r) => setTimeout(r, 50));
    }
    throw new Error("panel did not render .app within 5s");
  });

  const m = await page.evaluate(() => {
    const el = document.querySelector("jarvis-panel");
    const sr = el.shadowRoot;
    const app = sr.querySelector(".app");
    const stray = document.createElement("div");
    // Far wider than any 601–900px viewport and unbreakable, like a long log line.
    stray.style.cssText = "width: 3000px; height: 4px; flex: none;";
    app.appendChild(stray);
    void document.documentElement.scrollWidth; // force layout
    const out = {
      appOverflowX: getComputedStyle(app).overflowX,
      docScroll: document.documentElement.scrollWidth,
      docClient: document.documentElement.clientWidth,
    };
    stray.remove();
    return out;
  });

  await context.close();
  return { m, errs };
}

// Follow-you light pickers (9.382.0): the Settings follow-you section gained three
// entity multi-pickers (lights that follow you / speakers / lights to EXCLUDE from
// follow). An entity multi-picker is full-width and must stack (label above the
// picker) at phone width rather than spill past the viewport. Render the real
// Settings page at 360px and assert the exclude picker is on-screen and the page
// does not scroll sideways.
async function measureSettingsPicker(browser, w, mkey = "follow_exclude_lights") {
  const context = await browser.newContext({ viewport: { width: w, height: 1400 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(String(e)));
  await page.setContent("<!DOCTYPE html><html><head><meta charset='utf-8'></head><body></body></html>");
  await page.addScriptTag({ path: FIXTURE });
  await page.addScriptTag({ path: PANEL });

  await page.evaluate(async (mkey) => {
    const el = document.createElement("jarvis-panel");
    document.body.appendChild(el);
    el.hass = window.__JARVIS_PANEL_FIXTURE__.makeHass();
    const t0 = Date.now();
    while (Date.now() - t0 < 5000) {
      const sr = el.shadowRoot;
      if (sr && sr.querySelector(".masthead")) break;
      await new Promise((r) => setTimeout(r, 50));
    }
    el._currentTab = "settings";   // switch to Settings and re-render into the shadow DOM
    el._render();
    const t1 = Date.now();
    while (Date.now() - t1 < 5000) {
      if (el.shadowRoot && el.shadowRoot.querySelector('.jx-emulti[data-mkey="' + mkey + '"]')) return;
      await new Promise((r) => setTimeout(r, 50));
    }
    throw new Error("settings picker did not render within 5s: " + mkey);
  }, mkey);

  const m = await page.evaluate((mkey) => {
    const el = document.querySelector("jarvis-panel");
    const sr = el.shadowRoot;
    const pick = sr.querySelector('.jx-emulti[data-mkey="' + mkey + '"]');
    // The follow-you panel lives in a settings sub-section that is display:none
    // unless it's the active sub-tab. Unhide the picker's ancestors so we measure
    // its real layout (the horizontal invariants are what matter, whatever the tab).
    for (let n = pick; n && n !== sr; n = n.parentElement) {
      if (n.style && n.style.display === "none") n.style.display = "";
    }
    void document.documentElement.scrollWidth; // force layout
    const row = pick ? pick.closest(".cfg-row") : null;
    const b = pick ? pick.getBoundingClientRect() : null;
    const rb = row ? row.getBoundingClientRect() : null;
    return {
      innerWidth: window.innerWidth,
      docScroll: document.documentElement.scrollWidth,
      docClient: document.documentElement.clientWidth,
      hasFollowLights: !!sr.querySelector('.jx-emulti[data-mkey="follow_lights"]'),
      hasFollowSpeakers: !!sr.querySelector('.jx-emulti[data-mkey="follow_speakers"]'),
      pick: b ? { x: b.x, right: b.right, w: b.width, h: b.height } : null,
      // stacked full-width: the picker occupies most of its row's width
      rowW: rb ? rb.width : 0,
    };
  }, mkey);

  await context.close();
  return { m, errs };
}

// 9.386.0 — the "Never Control" card (block-control denylist + read-only mode).
// A new full-width settings card with a read-only toggle and three chip pickers.
// Render the real Settings page at phone width and assert the read-only toggle
// and the denylist pickers render on-screen and the page does not scroll
// sideways (the card must lay out like the Excluded Entities card it mirrors).
async function measureControlRestrictions(browser, w) {
  const context = await browser.newContext({ viewport: { width: w, height: 1400 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errs = [];
  page.on("pageerror", (e) => errs.push(String(e)));
  await page.setContent("<!DOCTYPE html><html><head><meta charset='utf-8'></head><body></body></html>");
  await page.addScriptTag({ path: FIXTURE });
  await page.addScriptTag({ path: PANEL });

  await page.evaluate(async () => {
    const el = document.createElement("jarvis-panel");
    document.body.appendChild(el);
    el.hass = window.__JARVIS_PANEL_FIXTURE__.makeHass();
    const t0 = Date.now();
    while (Date.now() - t0 < 5000) {
      const sr = el.shadowRoot;
      if (sr && sr.querySelector(".masthead")) break;
      await new Promise((r) => setTimeout(r, 50));
    }
    el._currentTab = "settings";
    el._render();
    const t1 = Date.now();
    while (Date.now() - t1 < 5000) {
      if (el.shadowRoot && el.shadowRoot.querySelector('[data-cfg-key="control_read_only"]')) return;
      await new Promise((r) => setTimeout(r, 50));
    }
    throw new Error("Never Control card did not render within 5s");
  });

  const m = await page.evaluate(() => {
    const el = document.querySelector("jarvis-panel");
    const sr = el.shadowRoot;
    const toggle = sr.querySelector('[data-cfg-key="control_read_only"]');
    for (let n = toggle; n && n !== sr; n = n.parentElement) {
      if (n.style && n.style.display === "none") n.style.display = "";
    }
    void document.documentElement.scrollWidth; // force layout
    const b = toggle ? toggle.getBoundingClientRect() : null;
    return {
      innerWidth: window.innerWidth,
      docScroll: document.documentElement.scrollWidth,
      docClient: document.documentElement.clientWidth,
      hasEnt: !!sr.querySelector('#bc-ent-input'),
      hasDom: !!sr.querySelector('#bc-dom-input'),
      hasLab: !!sr.querySelector('#bc-lab-input'),
      toggle: b ? { x: b.x, right: b.right, w: b.width, h: b.height } : null,
    };
  });

  await context.close();
  return { m, errs };
}

(async () => {
  const browser = await chromium.launch({ args: ["--no-sandbox"] });
  try {
    for (const { label, w } of WIDTHS) {
      console.log(`\n[${label} — ${w}px]`);
      const { m, errs } = await measureAt(browser, w);
      check(errs.length === 0, `no uncaught page errors (${errs.join("; ") || "none"})`);
      // 1. No sideways scroll (allow 1px rounding).
      check(m.docScroll <= m.docClient + 1,
        `page does not overflow sideways (scrollWidth ${m.docScroll} ≤ clientWidth ${m.docClient} + 1)`);
      // 2. Masthead content fits its own box.
      check(m.masthead && m.masthead.scrollW <= m.masthead.clientW + 2,
        `masthead content fits (scrollWidth ${m.masthead?.scrollW} ≤ clientWidth ${m.masthead?.clientW} + 2)`);
      // 3. Brand block fully on-screen and non-zero (the phone bug collapsed it to w:0 and pushed it off-screen).
      check(m.brand && m.brand.w > 0 && m.brand.x >= -1 && m.brand.right <= m.innerWidth + 1,
        `brand block on-screen (x ${m.brand?.x?.toFixed(0)}, w ${m.brand?.w?.toFixed(0)}, right ${m.brand?.right?.toFixed(0)} ≤ ${m.innerWidth})`);
      // 4. Version span visible and its right edge on-screen (the cut-off number).
      check(m.version && m.version.w > 0 && m.version.h > 0 && m.version.right <= m.innerWidth + 1,
        `version number visible & not cut off (w ${m.version?.w?.toFixed(0)}, right ${m.version?.right?.toFixed(0)} ≤ ${m.innerWidth})`);
    }

    // #906 — portrait-tablet stray-overflow clip (601–900px range).
    console.log(`\n[portrait-tablet stray-overflow — 800px]`);
    const { m: c, errs: cerrs } = await measureOverflowClip(browser, 800);
    check(cerrs.length === 0, `no uncaught page errors (${cerrs.join("; ") || "none"})`);
    check(c.appOverflowX === "hidden",
      `.app clips horizontal overflow at 800px (overflow-x: ${c.appOverflowX})`);
    check(c.docScroll <= c.docClient + 1,
      `stray wide child does not push the page sideways (scrollWidth ${c.docScroll} ≤ clientWidth ${c.docClient} + 1)`);

    // 9.382.0 — follow-you light/speaker/exclude pickers fit at phone width.
    console.log(`\n[settings follow-you pickers — 360px]`);
    const { m: s, errs: serrs } = await measureSettingsPicker(browser, 360);
    check(serrs.length === 0, `no uncaught page errors (${serrs.join("; ") || "none"})`);
    check(s.hasFollowLights && s.hasFollowSpeakers,
      `follow_lights + follow_speakers pickers present in the panel (${s.hasFollowLights}, ${s.hasFollowSpeakers})`);
    check(!!s.pick && s.pick.w > 0 && s.pick.h > 0,
      `follow_exclude_lights picker rendered with a non-zero box (w ${s.pick?.w?.toFixed(0)}, h ${s.pick?.h?.toFixed(0)})`);
    check(!!s.pick && s.pick.x >= -1 && s.pick.right <= s.innerWidth + 1,
      `exclude picker on-screen, not clipped (x ${s.pick?.x?.toFixed(0)}, right ${s.pick?.right?.toFixed(0)} ≤ ${s.innerWidth})`);
    check(!!s.pick && s.pick.w >= s.rowW * 0.6,
      `exclude picker stacks full-width in its row (picker w ${s.pick?.w?.toFixed(0)} ≥ 60% of row ${s.rowW?.toFixed(0)})`);
    check(s.docScroll <= s.docClient + 1,
      `settings page does not overflow sideways at 360px (scrollWidth ${s.docScroll} ≤ clientWidth ${s.docClient} + 1)`);

    // 9.387.0 — "Never Control" card (denylist + read-only) fits at phone width.
    console.log(`\n[settings Never Control card — 360px]`);
    const { m: nc, errs: ncerrs } = await measureControlRestrictions(browser, 360);
    check(ncerrs.length === 0, `no uncaught page errors (${ncerrs.join("; ") || "none"})`);
    check(nc.hasEnt && nc.hasDom && nc.hasLab,
      `block-control entity/domain/label pickers present (${nc.hasEnt}, ${nc.hasDom}, ${nc.hasLab})`);
    check(!!nc.toggle && nc.toggle.w > 0 && nc.toggle.h > 0,
      `read-only toggle rendered with a non-zero box (w ${nc.toggle?.w?.toFixed(0)}, h ${nc.toggle?.h?.toFixed(0)})`);
    check(!!nc.toggle && nc.toggle.x >= -1 && nc.toggle.right <= nc.innerWidth + 1,
      `read-only toggle on-screen, not clipped (right ${nc.toggle?.right?.toFixed(0)} ≤ ${nc.innerWidth})`);
    check(nc.docScroll <= nc.docClient + 1,
      `settings page does not overflow sideways with the card at 360px (scrollWidth ${nc.docScroll} ≤ clientWidth ${nc.docClient} + 1)`);

    // 9.386.0 — Presence & Sleep state-binding pickers fit at phone width.
    console.log(`\n[settings Presence & Sleep pickers — 360px]`);
    const { m: p, errs: perrs } = await measureSettingsPicker(browser, 360, "presence_home_entities");
    check(perrs.length === 0, `no uncaught page errors (${perrs.join("; ") || "none"})`);
    check(!!p.pick && p.pick.w > 0 && p.pick.h > 0,
      `presence_home_entities picker rendered with a non-zero box (w ${p.pick?.w?.toFixed(0)}, h ${p.pick?.h?.toFixed(0)})`);
    check(!!p.pick && p.pick.x >= -1 && p.pick.right <= p.innerWidth + 1,
      `home picker on-screen, not clipped (x ${p.pick?.x?.toFixed(0)}, right ${p.pick?.right?.toFixed(0)} ≤ ${p.innerWidth})`);
    check(!!p.pick && p.pick.w >= p.rowW * 0.6,
      `home picker stacks full-width in its row (picker w ${p.pick?.w?.toFixed(0)} ≥ 60% of row ${p.rowW?.toFixed(0)})`);
    check(p.docScroll <= p.docClient + 1,
      `settings page does not overflow sideways at 360px (scrollWidth ${p.docScroll} ≤ clientWidth ${p.docClient} + 1)`);
  } finally {
    await browser.close();
  }
  if (failures) { console.error(`\nVISUAL REGRESSION: ${failures} check(s) failed`); process.exit(1); }
  console.log("\nVISUAL REGRESSION CLEAN");
})().catch((e) => { console.error(e); process.exit(1); });
