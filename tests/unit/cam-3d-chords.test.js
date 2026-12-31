// Synthetic tests for chord splitting and window-sill gaps — household-
// agnostic, no fixtures. Extracts _segIntersect, _splitChord and
// _rayCast3d from the real jarvis-panel.js.
// Run: node tests/unit/cam-3d-chords.test.js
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
for (const k of ['_segIntersect', '_splitChord', '_rayCast3d']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const ctx = { _segIntersect: S._segIntersect };
const splitChord = (p, q, walls, gaps) => S._splitChord.call(ctx, p, q, walls, gaps);
const ray = (apex, theta, phi, walls, gaps, planeZ, rangeFt, ceilZ) =>
  S._rayCast3d.call(ctx, apex, theta, phi, walls, gaps, planeZ, rangeFt, ceilZ, true);

let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
const near = (a, b, tol) => Math.abs(a - b) <= tol;

// --- _splitChord: a chord through a wall splits at the crossing ---
const wallX = { x0: 10, y0: -20, x1: 10, y1: 20, z0: 0, z1: 9 };
let out = splitChord([0, 0, 5], [20, 0, 5], [wallX], []);
check('chord through wall splits into 2 segments', out.length === 3 && near(out[1][0], 10, 0.01) && near(out[1][2], 5, 0.01), JSON.stringify(out.map(p => p.map(v => +v.toFixed(2)))));
out = splitChord([0, 0, 5], [20, 0, 5], [], []);
check('no walls: chord unchanged', out.length === 2);
// Chord crossing above the wall top (z > z1): no split.
out = splitChord([0, 0, 12], [20, 0, 12], [wallX], []);
check('chord over wall top: no split', out.length === 2);
// Chord through a door gap (z 0..7) at z=5: passes, no split.
out = splitChord([0, 0, 5], [20, 0, 5], [wallX], [{ x0: 9, y0: -2, x1: 11, y1: 2, z0: 0, z1: 7 }]);
check('chord through door gap: no split', out.length === 2);
// Same chord at z=8.5 (above door head): splits.
out = splitChord([0, 0, 8.5], [20, 0, 8.5], [wallX], [{ x0: 9, y0: -2, x1: 11, y1: 2, z0: 0, z1: 7 }]);
check('chord above door head: splits', out.length === 3);

// --- Window sill band (3..7 ft): rays below the sill are blocked ---
const wWall = { x0: 6, y0: -20, x1: 6, y1: 20, z0: 0, z1: 9 };
const winGap = { x0: 5, y0: -2, x1: 7, y1: 2, z0: 3, z1: 7 };
// Ray from apex z=8.4 at phi=-20deg hits the wall at z ~ 6.2 (in band): passes.
let hit = ray([0, 0, 8.4], 0, -20 * Math.PI / 180, [wWall], [winGap], 0, 164, null);
check('ray through window band passes wall', hit[0] > 6.5, JSON.stringify(hit.map(v => +v.toFixed(2))));
// Ray from apex z=8.4 at phi=-45deg hits the wall at z ~ 2.4 (below sill): blocked.
hit = ray([0, 0, 8.4], 0, -45 * Math.PI / 180, [wWall], [winGap], 0, 164, null);
check('ray below window sill blocked at wall', near(hit[0], 6, 0.1) && near(hit[2], 2.4, 0.15), JSON.stringify(hit.map(v => +v.toFixed(2))));

console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);
