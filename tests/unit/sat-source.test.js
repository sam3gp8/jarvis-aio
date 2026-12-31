// Satellite imagery-source tests against the REAL methods in jarvis-panel.js
// (extracted by name, so a refactor that breaks them fails here). Covers the
// open-imagery source switch added on top of the existing Esri-less layer:
//   - backward compatibility: a floor_plan_sat blob saved BEFORE the source
//     field still loads and keeps every alignment field (regression: existing
//     floor plans line up exactly as before — the geo math is untouched);
//   - _satActiveSource picks the resolved layer / validated custom URL, or null;
//   - _satFillTileUrl substitutes {z}/{x}/{y} and flips the row for TMS.
// Run: node tests/unit/sat-source.test.js
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
function grab(name) {
  const i = src.indexOf('  ' + name + '(');
  if (i < 0) throw new Error('method not found: ' + name);
  const j = src.indexOf('\n  }', i);
  if (j < 0) throw new Error('method end not found: ' + name);
  return src.slice(i, j + 4);
}
const ctx = {};
for (const k of ['_satSettings', '_satActiveSource', '_satFillTileUrl', '_satTilesInner', '_esc']) {
  ctx[k] = eval('(' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ')');
}
// Controllable state the extracted methods read via `this`.
ctx._cfg = {};
ctx._data = function () { return { config: { floor_plan_sat: ctx._cfg } }; };
ctx._satResolved = null;

let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}

// 1) Legacy blob (no source field) loads, defaults to auto, and preserves every
//    geo/alignment value byte-for-byte — existing plans align exactly as before.
ctx._cfg = { enabled: true, lat: 40.1, lon: -75.2, rot: 137, mpu: 0.06096, zoom: 18, opacity: 0.7, ox: 12, oy: 34 };
let s = ctx._satSettings();
check('legacy blob -> src auto', s.src === 'auto');
check('legacy blob preserves lat/lon', s.lat === 40.1 && s.lon === -75.2);
check('legacy blob preserves rot/mpu/zoom/opacity', s.rot === 137 && s.mpu === 0.06096 && s.zoom === 18 && s.opacity === 0.7);
check('legacy blob preserves origin', s.ox === 12 && s.oy === 34);
check('legacy blob custom defaults', s.custom_url === '' && s.custom_maxzoom === 19);

// 2) The panel persists floor_plan_sat as a JSON string; that must parse too.
ctx._cfg = JSON.stringify({ enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: 'https://x/{z}/{x}/{y}.png', custom_maxzoom: 21 });
s = ctx._satSettings();
check('string blob parses', s.enabled === true && s.lat === 1 && s.lon === 2);
check('string blob src/custom carried', s.src === 'custom' && s.custom_maxzoom === 21);

// 3) auto + nothing resolved yet -> null source (no tiles render, no crash).
ctx._cfg = { enabled: true, lat: 1, lon: 2 };
ctx._satResolved = null;
check('auto + unresolved -> null', ctx._satActiveSource() === null);

// 4) auto + resolved -> template/scheme/maxzoom from the resolved layer.
ctx._satResolved = { url: 'https://usgs/{z}/{y}/{x}', tile_scheme: 'xyz', max_zoom: 19 };
let act = ctx._satActiveSource();
check('auto + resolved -> layer template', !!act && act.template === 'https://usgs/{z}/{y}/{x}' && act.scheme === 'xyz' && act.maxzoom === 19);

// 5) custom XYZ accepted; custom {-y} => TMS scheme.
ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: 'https://t/{z}/{x}/{y}.jpg', custom_maxzoom: 20 };
act = ctx._satActiveSource();
check('custom xyz accepted', !!act && act.scheme === 'xyz' && act.maxzoom === 20);
ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: 'https://t/{z}/{x}/{-y}.jpg' };
act = ctx._satActiveSource();
check('custom {-y} -> tms', !!act && act.scheme === 'tms');

// 6) custom rejects non-http schemes and token-less templates -> null.
for (const bad of ['javascript:alert(1)//{z}/{x}/{y}', 'ftp://h/{z}/{x}/{y}', 'https://h/no/tokens', 'https://h/{z}/{x}']) {
  ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: bad };
  check('custom rejects ' + bad, ctx._satActiveSource() === null);
}

// 7) _satFillTileUrl: XYZ keeps the row; TMS (and {-y}) flip it (y = 2^z-1-y).
check('xyz fill keeps row', ctx._satFillTileUrl({ template: 'a/{z}/{x}/{y}', scheme: 'xyz' }, 3, 2, 1) === 'a/3/2/1');
check('tms fill flips row', ctx._satFillTileUrl({ template: 'a/{z}/{x}/{y}', scheme: 'tms' }, 3, 2, 1) === 'a/3/2/6');
check('{-y} always flips', ctx._satFillTileUrl({ template: 'a/{z}/{x}/{-y}', scheme: 'xyz' }, 3, 2, 1) === 'a/3/2/6');

// 8) Tile-URL XSS hardening: a custom tile URL that passes the scheme+token guard
//    can still carry an attribute-breakout payload (the guard only checks the
//    scheme and the {z}/{x}/{y} tokens). The filled URL must be HTML-escaped where
//    it lands in the SVG <image href="..."> so it cannot inject an event handler.
const evilTpl = 'https://evil/{z}/{x}/{y}.png"onload="alert(1)';
const filled = ctx._satFillTileUrl({ template: evilTpl, scheme: 'xyz' }, 3, 2, 1);
const inner = ctx._satTilesInner([{ x: 0, y: 0, w: 10, h: 10, url: filled }], { rot: 0, opacity: 0.8 });
check('tile href escapes an attribute-breakout payload',
  inner.includes('&quot;onload=') && !/\.png"onload=/.test(inner), filled);

console.log(fails ? ('\n' + fails + ' FAIL') : '\nALL PASS');
process.exit(fails ? 1 : 0);
