// Regression test: _house3dCameraCones must not throw for OUTDOOR cameras
// (the occRooms / hit-edge pass uses point-in-polygon checks).
// Synthetic, household-agnostic. Extracts the real methods from
// jarvis-panel.js and drives them with stubbed accessors.
// Run: node tests/unit/cam-3d-outdoor-cones.test.js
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
for (const k of ['_segIntersect', '_rayCast3d', '_splitChord', '_planGeometrySaved',
  '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt', '_storeyZ']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
global.JARVIS3D = { planZ: function (fk) {
  const A = { b: [0, 9], bsmt: [0, 9] };
  return fk === '2f' ? [10, 19] : fk === 'attic' ? [20, 27] : fk === 'b' || fk === 'bsmt' ? [-8.2, -0.4] : [0, 9];
} };

const PLAN = {
  '1f': { rooms: [
    { name: 'Living', x: 0, y: 0, w: 100, h: 80, type: 'room' },
    { name: 'Garten', x: 100, y: 0, w: 60, h: 80, type: 'outdoor' },
  ] },
  '2f': { rooms: [{ name: 'Bedroom', x: 0, y: 0, w: 100, h: 80, type: 'room' }] },
};
const ctx = {
  _getFloorPlan: () => PLAN,
  _getFloorElements: () => ({}),
  _houseSpec: () => ({ floorZ: { b: [-8.2, -0.4], '1f': [0, 9], '2f': [10, 19], attic: [20, 27] }, roof: 'gable', pitch: 1 }),
  _zonePoints: (r) => (r.points && r.points.length >= 3) ? r.points : [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + (r.h || r.d || 0)], [r.x, r.y + (r.h || r.d || 0)]],
  _openingAnchorRooms: () => null,
};
for (const k of Object.keys(S)) ctx[k] = S[k];

let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}

let cones = null, threw = null;
try {
  cones = S._house3dCameraCones.call(ctx, 'all', {
    '1f': [{ x: 120, y: 40, angle: 270, fov: 90, range: 55, height: 43, indoor: false }],
  });
} catch (e) { threw = e; }
check('outdoor camera cones build without throwing', !threw && Array.isArray(cones) && cones.length === 1, threw ? threw.message : '');
if (cones && cones[0]) {
  check('cone has frustum shape (base/surf/apex)', Array.isArray(cones[0].base) && cones[0].base.length >= 3 && Array.isArray(cones[0].surf) && cones[0].surf.length && Array.isArray(cones[0].apex), '');
}
// Indoor camera still works too.
let cones2 = null;
try {
  cones2 = S._house3dCameraCones.call(ctx, 'all', {
    '1f': [{ x: 50, y: 40, angle: 90, fov: 85, range: 40, height: 43, indoor: true }],
  });
} catch (e) { threw = e; }
check('indoor camera cones build without throwing', !threw && Array.isArray(cones2) && cones2.length === 1, threw ? threw.message : '');

console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);
