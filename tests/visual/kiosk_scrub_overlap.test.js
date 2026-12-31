/**
 * Visual regression: the kiosk forecast scrubber must not sit on top of the
 * orbit-angle readout (real browser layout).
 *
 * Both the orbit-angle readout (".res-angle-readout", e.g. "180° · 30°") and the
 * 3D-weather forecast scrubber (".res-scrub", shown when Wx is on and a forecast
 * loads) anchor to the bottom-left of the residence stage. Before the fix they
 * overlapped: the scrubber's "Now" button landed on top of the readout, so the
 * kiosk showed something like "1[Now]…30°" (Sam's screenshot). jsdom computes no
 * layout, so only a real browser catches this. The host adds ".scrub-on" to the
 * stage while the scrubber is visible, which lifts the readout clear of it.
 *
 * This renders the kiosk's REAL stylesheet (KIOSK_CSS, extracted from
 * jarvis-kiosk.js) with just the stage + the two colliding elements, and asserts
 * the geometric invariant. It also asserts the opposite without ".scrub-on" (the
 * boxes DO overlap), so the test can't silently pass if the fix is removed.
 *
 * Run: node tests/visual/kiosk_scrub_overlap.test.js
 */
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..", "..");
const KIOSK = path.join(ROOT, "custom_components", "jarvis", "frontend", "jarvis-kiosk.js");

// Pull KIOSK_CSS (a plain template literal, no interpolation) out of the source.
function extractKioskCss() {
  const src = fs.readFileSync(KIOSK, "utf8");
  const start = src.indexOf("const KIOSK_CSS = `");
  if (start < 0) throw new Error("KIOSK_CSS not found");
  const open = src.indexOf("`", start);
  const close = src.indexOf("`", open + 1);
  if (close < 0) throw new Error("KIOSK_CSS end not found");
  return src.slice(open + 1, close);
}

let failures = 0;
function check(cond, msg) {
  if (cond) { console.log(`  PASS  ${msg}`); }
  else { console.log(`  FAIL  ${msg}`); failures++; }
}

const overlaps = (a, b) =>
  a.left < b.right - 0.5 && a.right > b.left + 0.5 &&
  a.top < b.bottom - 0.5 && a.bottom > b.top + 0.5;

async function measure(page, scrubOn) {
  return page.evaluate((on) => {
    const stage = document.getElementById("res-stage");
    stage.classList.toggle("scrub-on", on);
    // force layout
    void stage.offsetWidth;
    const rect = (id) => {
      const b = document.getElementById(id).getBoundingClientRect();
      return { left: b.left, right: b.right, top: b.top, bottom: b.bottom, w: b.width, h: b.height };
    };
    return { now: rect("res-scrub-now"), readout: rect("angle-readout") };
  }, scrubOn);
}

(async () => {
  const css = extractKioskCss();
  const browser = await chromium.launch({ args: ["--no-sandbox"] });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1 });
    const page = await context.newPage();
    // A fixed-size stage. .res-stage is position:absolute in the kiosk; override
    // to a sized relative box so its absolutely-positioned HUD children anchor to
    // it exactly as they do inside the real 3D view.
    await page.setContent(`<!DOCTYPE html><html><head><meta charset="utf-8"><style>${css}</style>
      <style>#res-stage{position:relative!important;width:940px;height:520px;inset:auto;overflow:hidden;background:#06101c;}</style>
      </head><body>
      <div class="res-stage" id="res-stage">
        <div class="res-angle-readout" id="angle-readout">180° · 30°</div>
        <div class="res-scrub" id="res-scrub">
          <button class="res-scrub-now" id="res-scrub-now" title="Back to now">Now</button>
          <input class="res-scrub-range" id="res-scrub-range" type="range" min="0" max="30" value="0" step="1">
          <span class="res-scrub-label" id="res-scrub-label">Now</span>
        </div>
      </div></body></html>`);

    // With .scrub-on (the real state while the scrubber is visible): no overlap.
    const on = await measure(page, true);
    check(on.now.w > 0 && on.now.h > 0, `"Now" button renders (w ${on.now.w.toFixed(0)}, h ${on.now.h.toFixed(0)})`);
    check(on.readout.w > 0 && on.readout.h > 0, `angle readout renders (w ${on.readout.w.toFixed(0)}, h ${on.readout.h.toFixed(0)})`);
    check(!overlaps(on.now, on.readout),
      `scrubber "Now" button does NOT cover the angle readout (now bottom ${on.now.bottom.toFixed(0)}, readout bottom ${on.readout.bottom.toFixed(0)})`);

    // Guard against a vacuous test: without the lift, the boxes DO overlap — i.e.
    // the collision is real and .scrub-on is what prevents it.
    const off = await measure(page, false);
    check(overlaps(off.now, off.readout),
      `without .scrub-on the "Now" button overlaps the readout (proves the fix is load-bearing)`);

    await context.close();
  } finally {
    await browser.close();
  }
  if (failures) { console.error(`\nKIOSK SCRUB OVERLAP: ${failures} check(s) failed`); process.exit(1); }
  console.log("\nKIOSK SCRUB OVERLAP CLEAN");
})().catch((e) => { console.error(e); process.exit(1); });
