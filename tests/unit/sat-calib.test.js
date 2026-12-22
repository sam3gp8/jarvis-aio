// Two-point satellite calibration — math tests against the REAL functions
// in custom_components/jarvis/frontend/jarvis-panel.js (extracted by name,
// so a refactor that breaks the math fails here). Run: node tests/unit/sat-calib.test.js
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
for (const k of ['_satPlanToLatLon', '_satLatLonToPlan', '_satCalibSolve']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
const near = (a, b, tol) => Math.abs(a - b) <= tol;

// 1) Round-trip plan<->geo (regression for the existing mapping).
for (const [s, dx, dy] of [
  [{ lat: 52.52, lon: 13.405, rot: 0, mpu: 0.06096 }, 100, 50],
  [{ lat: 52.52, lon: 13.405, rot: 318, mpu: 0.06096 }, -200, 300],
  [{ lat: 52.52, lon: 13.405, rot: 137, mpu: 0.08 }, 500, -400],
  [{ lat: -33.86, lon: 151.21, rot: 269, mpu: 0.06096 }, 0, 0],
]) {
  const g = S._satPlanToLatLon(dx, dy, s);
  const back = S._satLatLonToPlan(g.lat, g.lon, s);
  check('roundtrip rot=' + s.rot + ' (' + dx + ',' + dy + ')', near(back.x, dx, 1e-6) && near(back.y, dy, 1e-6), 'err=' + (Math.abs(back.x - dx) + Math.abs(back.y - dy)).toExponential(2));
}

// 2) Solver recovers a known ground truth from two correspondences.
const truth = { lat: 52.5200, lon: 13.4050, rot: 318, mpu: 0.06096 };
const org = { x: 177, y: 58 };
const pA = { x: 120, y: 90 }, pB = { x: 420, y: 260 };  // two house corners (plan units)
const gA = S._satPlanToLatLon(pA.x - org.x, pA.y - org.y, truth);
const gB = S._satPlanToLatLon(pB.x - org.x, pB.y - org.y, truth);
const sol = S._satCalibSolve(pA, pB, gA, gB, org);
check('solver returns a solution', !!sol);
check('solver recovers lat', near(sol.lat, truth.lat, 1e-6), 'got ' + sol.lat + ' want ' + truth.lat);
check('solver recovers lon', near(sol.lon, truth.lon, 1e-6), 'got ' + sol.lon + ' want ' + truth.lon);
check('solver recovers rot', near(sol.rot, truth.rot, 0.01), 'got ' + sol.rot + ' want ' + truth.rot);
check('solver recovers mpu', near(sol.mpu, truth.mpu, 1e-6), 'got ' + sol.mpu + ' want ' + truth.mpu);
// After solving, rendering must place BOTH correspondences back on the map.
const sSol = { lat: sol.lat, lon: sol.lon, rot: sol.rot, mpu: sol.mpu };
const backA = S._satPlanToLatLon(pA.x - org.x, pA.y - org.y, sSol);
const backB = S._satPlanToLatLon(pB.x - org.x, pB.y - org.y, sSol);
check('solved transform reproduces A', near(backA.lat, gA.lat, 1e-6) && near(backA.lon, gA.lon, 1e-6));
check('solved transform reproduces B (within a few cm)', Math.abs(backB.lat - gB.lat) < 1e-6 && Math.abs(backB.lon - gB.lon) < 1e-6,
  'dLat=' + (backB.lat - gB.lat).toExponential(2) + ' dLon=' + (backB.lon - gB.lon).toExponential(2));

// 3) Click-simulation: current transform is WRONG (lat off 0.005 deg ~ 550 m,
// rot off 30 deg, mpu off 20%). Features still appear on the image; clicking
// them and inverting through the wrong transform must recover the true geo,
// and the solve must still recover the ground truth.
const wrong = { lat: truth.lat + 0.005, lon: truth.lon - 0.004, rot: (truth.rot + 30) % 360, mpu: truth.mpu * 1.2 };
function simulateClick(g) { // feature at geo g appears at plan position under `wrong`
  const rel = S._satLatLonToPlan(g.lat, g.lon, wrong);
  return { x: rel.x + org.x, y: rel.y + org.y };  // absolute plan position (fixed placement)
}
function recoverFromClick(c) { return S._satPlanToLatLon(c.x - org.x, c.y - org.y, wrong); }
const recA = recoverFromClick(simulateClick(gA));
const recB = recoverFromClick(simulateClick(gB));
check('wrong-transform click recovers true geo A', near(recA.lat, gA.lat, 1e-9) && near(recA.lon, gA.lon, 1e-9));
check('wrong-transform click recovers true geo B', near(recB.lat, gB.lat, 1e-9) && near(recB.lon, gB.lon, 1e-9));
const sol2 = S._satCalibSolve(pA, pB, recA, recB, org);
check('solve from wrong-transform clicks recovers truth',
  near(sol2.lat, truth.lat, 1e-6) && near(sol2.lon, truth.lon, 1e-6) && near(sol2.rot, truth.rot, 0.01) && near(sol2.mpu, truth.mpu, 1e-6),
  'rot=' + sol2.rot + ' mpu=' + sol2.mpu);

// 4) Degenerate input -> null (never a bogus transform).
check('same plan point twice -> null', S._satCalibSolve(pA, pA, gA, gB, org) === null);
check('same geo point twice -> null', S._satCalibSolve(pA, pB, gA, gA, org) === null);
check('missing input -> null', S._satCalibSolve(null, pB, gA, gB, org) === null);

// 5) Warnings: short baseline and off-scale drawing are flagged, not hidden.
const short = S._satCalibSolve({ x: 0, y: 0 }, { x: 10, y: 0 }, gA, S._satPlanToLatLon(10 - 0, 0, { lat: 52.52, lon: 13.405, rot: 0, mpu: 0.06096 }), { x: 0, y: 0 });
check('short baseline warns', !!short && short.warnings.some(w => /short baseline/.test(w)), JSON.stringify(short && short.warnings));
const offScale = S._satCalibSolve(pA, pB, gA, gB, org);
const offScaleTruth = { lat: 52.52, lon: 13.405, rot: 0, mpu: 0.09 };  // drawing drawn ~47% off-scale
const gA2 = S._satPlanToLatLon(pA.x - org.x, pA.y - org.y, offScaleTruth);
const gB2 = S._satPlanToLatLon(pB.x - org.x, pB.y - org.y, offScaleTruth);
const sol3 = S._satCalibSolve(pA, pB, gA2, gB2, org);
check('off-scale drawing warns', !!sol3 && sol3.warnings.some(w => /off-scale/.test(w)), JSON.stringify(sol3 && sol3.warnings));
check('off-scale solve still recovers the true mpu', near(sol3.mpu, 0.09, 1e-6), 'got ' + sol3.mpu);

console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);