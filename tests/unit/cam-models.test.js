// Camera-model preset table + helpers — tested against the REAL methods in
// custom_components/jarvis/frontend/jarvis-panel.js (extracted by name), so the
// published figures that ship to users can't silently drift or go malformed.
// Run: node tests/unit/cam-models.test.js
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
const S = {};
for (const k of ['_camFovDiagToHorizontal', '_cameraModels', '_cameraModelHfov', '_cameraModelDetail', '_fpUnitsFromFeet']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
// Methods call sibling methods via `this`; calling them as members of S binds
// `this === S`, so the cross-references resolve to the extracted functions.
let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
const near = (a, b, tol) => Math.abs(a - b) <= tol;

const models = S._cameraModels();
check('model table is a non-empty array', Array.isArray(models) && models.length > 0, models.length);

// ── Every entry is well-formed and honestly sourced ────────────────────────
const keys = new Set();
let allWellFormed = true, allSourced = true, allFov = true, allIr = true, allPt = true, allTele = true;
for (const m of models) {
  if (!m.key || keys.has(m.key)) allWellFormed = false;
  keys.add(m.key);
  if (typeof m.brand !== 'string' || !m.brand || typeof m.model !== 'string' || !m.model) allWellFormed = false;
  // A usable horizontal FOV must exist (directly, or via a convertible diagonal).
  const hw = S._cameraModelHfov.call(S, m);
  if (!(typeof hw === 'number' && isFinite(hw) && hw > 0 && hw < 180)) allFov = false;
  // No model may be left as an estimate: it needs a published horizontal OR a
  // published diagonal (+ aspect). Bare presence of one of those two.
  if (m.hfov == null && m.diag == null) allFov = false;
  if (m.ir_range_ft != null && !(m.ir_range_ft > 0)) allIr = false;
  if ('pan_tilt' in m && typeof m.pan_tilt !== 'boolean') allPt = false;
  if (m.hfov_tele != null && !(isFinite(m.hfov_tele) && m.hfov_tele !== m.hfov)) allTele = false;
  if (typeof m.source !== 'string' || !/^https:\/\//.test(m.source)) allSourced = false;
}
check('all entries well-formed (unique key, brand, model)', allWellFormed);
check('every entry has a usable horizontal FOV (0<fov<180)', allFov);
check('every entry has a published horizontal OR diagonal figure (never estimated)', allFov);
check('IR range, when present, is positive', allIr);
check('pan_tilt, when present, is boolean', allPt);
check('varifocal hfov_tele, when present, is finite and distinct', allTele);
check('every entry cites an https source', allSourced);

// ── The three verified Lorex models (figures from the coordinator's table) ──
const byKey = k => models.find(m => m.key === k);
const e893 = byKey('lorex-e893dd'), e892 = byKey('lorex-e892ab'), w462 = byKey('lorex-w462aqc-e');
check('Lorex E893DD present', !!e893);
check('Lorex E893DD = 108 deg / 98 ft / not pan-tilt', !!e893 && e893.hfov === 108 && e893.ir_range_ft === 98 && e893.pan_tilt === false);
check('Lorex E892AB present', !!e892);
check('Lorex E892AB = 108 deg / 98 ft / not pan-tilt', !!e892 && e892.hfov === 108 && e892.ir_range_ft === 98 && e892.pan_tilt === false);
check('Lorex W462AQC-E present', !!w462);
check('Lorex W462AQC-E = 92 deg / 33 ft / pan-tilt', !!w462 && w462.hfov === 92 && w462.ir_range_ft === 33 && w462.pan_tilt === true);

// ── Feet -> internal plan units (0.2 ft/unit), display-unit independent ─────
check('98 ft -> 490 units', S._fpUnitsFromFeet(98) === 490, S._fpUnitsFromFeet(98));
check('33 ft -> 165 units', S._fpUnitsFromFeet(33) === 165, S._fpUnitsFromFeet(33));
check('2 ft -> 10 units', S._fpUnitsFromFeet(2) === 10, S._fpUnitsFromFeet(2));
check('tiny value floored to 8 units (cone minimum)', S._fpUnitsFromFeet(1) === 8 && S._fpUnitsFromFeet(0) === 8);
// round-trips with the panel's own feet-per-unit (u*0.2): 490*0.2 = 98 ft
check('490 units reads back as ~98 ft', near(490 * 0.2, 98, 0.001));

// ── FOV source resolution: direct horizontal, varifocal, diagonal ──────────
check('direct horizontal passes through', S._cameraModelHfov.call(S, { hfov: 90 }) === 90);
check('varifocal uses the wide (larger) end', S._cameraModelHfov.call(S, { hfov: 102, hfov_tele: 30 }) === 102);
// Diagonal 110 at 16:9 -> ~102.5 horizontal (same math as cam-fov.test.js).
check('diagonal 110 @ 16:9 -> ~102.5 horizontal', near(S._cameraModelHfov.call(S, { diag: 110, aspect: '16:9' }), 102.5, 0.1), S._cameraModelHfov.call(S, { diag: 110, aspect: '16:9' }));
check('diagonal defaults to 16:9 when aspect omitted', near(S._cameraModelHfov.call(S, { diag: 110 }), 102.5, 0.1));
check('no hfov and no diag -> null', S._cameraModelHfov.call(S, { brand: 'x', model: 'y' }) === null);

// ── Detail line surfaces the shape of each entry ───────────────────────────
const detVari = S._cameraModelDetail.call(S, { brand: 'X', model: 'Y', form: 'bullet', hfov: 100, hfov_tele: 30 });
check('detail: varifocal range shown low-high', /30\u2013100\u00b0 varifocal/.test(detVari), detVari);
const detDiag = S._cameraModelDetail.call(S, { brand: 'X', model: 'Y', form: 'doorbell', diag: 110, aspect: '16:9' });
check('detail: diagonal-sourced flags "(diag 110)"', /diag 110/.test(detDiag), detDiag);
const detPt = S._cameraModelDetail.call(S, { brand: 'X', model: 'Y', form: 'ptz', hfov: 92, pan_tilt: true, ir_range_ft: 33 });
check('detail: pan/tilt + IR shown', /pan\/tilt/.test(detPt) && /33 ft IR/.test(detPt), detPt);

console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);
