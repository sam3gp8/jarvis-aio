// 3D camera frustum math — extracted from the real jarvis-panel.js.
// Verifies the unit conversions the 2D editor relies on and the 3D raycast
// fixes: footprint passes OVER a low wall (garage) with the z-check on, and
// the far-face / ceiling clip bounds the upper boundary ray.
// Run: node tests/unit/cam-3d-cone.test.js
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
function grab(name) {
  const m = new RegExp('^  ' + name + '\\(.*$', 'm').exec(src);
  if (!m) throw new Error('method not found: ' + name);
  const rest = src.slice(m.index);
  const nl = rest.indexOf('\n');
  const firstLine = rest.slice(0, nl === -1 ? undefined : nl);
  if (firstLine.trimEnd().endsWith('}')) return firstLine;
  const j = rest.indexOf('\n  }');
  if (j < 0) throw new Error('method end not found: ' + name);
  return rest.slice(0, j + 4);
}
const S = {};
for (const k of ['_camVfov', '_camFovFromLens', '_segIntersect', '_rayCast3d']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
// _rayCast3d calls this._segIntersect — bind via a tiny context.
const ctx = { _segIntersect: S._segIntersect };
const ray = (apex, theta, phi, walls, gaps, planeZ, rangeFt, ceilZ, wallZCheck) =>
  S._rayCast3d.call(ctx, apex, theta, phi, walls, gaps, planeZ, rangeFt, ceilZ, wallZCheck);

let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
const near = (a, b, tol) => Math.abs(a - b) <= tol;
const dist2 = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);

// --- vfov from hfov: 16:9 default, 4:3 when a manual says so ---
check('vfov(85 deg, 16:9) ~ 54.6 deg', near(S._camVfov(85), 54.6, 0.1), S._camVfov(85).toFixed(2));
check('vfov(85 deg, 4:3) ~ 69.0 deg', near(S._camVfov(85, 4, 3), 69.0, 0.1), S._camVfov(85, 4, 3).toFixed(2));
check('vfov(90 deg, 16:9) ~ 58.7 deg', near(S._camVfov(90), 58.72, 0.1), S._camVfov(90).toFixed(2));
check('vfov invalid aspect -> 16:9 default', near(S._camVfov(85, 0, 0), 54.6, 0.1));
check('lens 2.8mm on 5.6mm -> 90 deg (hfov)', near(S._camFovFromLens(2.8, 5.6), 90, 0.01));
check('lens 3.6mm on 5.6mm -> ~75.7 deg (hfov)', near(S._camFovFromLens(3.6, 5.6), 75.74, 0.05));

// --- raycast: garage wall (z 0..8.6) at 15 ft east of the apex ---
const apex = [0, 0, 8.4];           // ceiling-mounted, 8.4 ft above floor
const wall = { x0: 15, y0: -20, x1: 15, y1: 20, z0: 0, z1: 8.6 };
const phiUp = 27.3 * Math.PI / 180, phiDown = -27.3 * Math.PI / 180;
// Up ray with z-check ON passes OVER the garage wall (z at wall = 8.4+15*tan(27.3) = 16.1 > 8.6)
// and hits the ceiling plane (19.0) at ~20.7 ft.
let hit = ray(apex, 0, phiUp, [wall], [], 0, 164, 19.0, true);
check('up ray, z-check ON: passes over garage wall', near(hit[2], 19.0, 0.01) && near(dist2(hit, apex), 20.7, 0.3), JSON.stringify(hit.map(v => +v.toFixed(2))));
// Up ray with z-check OFF (old behaviour) stops AT the garage wall.
hit = ray(apex, 0, phiUp, [wall], [], 0, 164, 19.0, false);
check('up ray, z-check OFF: stops at garage wall (old bug)', near(hit[0], 15, 0.1) && near(hit[2], 16.1, 0.1), JSON.stringify(hit.map(v => +v.toFixed(2))));
// Down ray hits the ground plane (planeZ=0) at 8.4/tan(27.3) = 16.3 ft.
hit = ray(apex, 0, phiDown, [], [], 0, 164, 19.0, true);
check('down ray: hits ground plane at ~16.3 ft', near(dist2(hit, apex), 16.3, 0.3) && near(hit[2], 0, 0.01), JSON.stringify(hit.map(v => +v.toFixed(2))));
// Down ray blocked by a tall wall at 10 ft (z at wall 3.3 < 8.6).
hit = ray(apex, 0, phiDown, [{ x0: 10, y0: -20, x1: 10, y1: 20, z0: 0, z1: 8.6 }], [], 0, 164, 19.0, true);
check('down ray: blocked by house wall at 10 ft', near(hit[0], 10, 0.1) && near(hit[2], 3.3, 0.1), JSON.stringify(hit.map(v => +v.toFixed(2))));
// No wall, no ceiling clip: range cap wins (164 ft horizontal).
hit = ray(apex, 0, phiUp, [], [], 0, 164, null, true);
check('up ray, no clip: range cap at 164 ft', near(dist2(hit, apex), 164, 0.3) && near(hit[2], 8.4 + 164 * Math.tan(phiUp), 0.3), JSON.stringify(hit.map(v => +v.toFixed(2))));
// Opening gap: wall at 6 ft, ray crosses it at z=5.3 (inside window 3.4..8.4).
const gapWall = { x0: 6, y0: -20, x1: 6, y1: 20, z0: 0, z1: 8.6 };
const gap = { x0: 5, y0: -2, x1: 7, y1: 2, z0: 3.4, z1: 8.4 };
hit = ray(apex, 0, phiDown, [gapWall], [gap], 0, 164, 19.0, true);
check('down ray through window gap: passes wall, hits ground', near(hit[2], 0, 0.01) && near(dist2(hit, apex), 16.3, 0.3), JSON.stringify(hit.map(v => +v.toFixed(2))));

console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);
