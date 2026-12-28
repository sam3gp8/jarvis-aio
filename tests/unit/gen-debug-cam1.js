'use strict';
const fs = require('fs');
const panelFile = process.argv[2] || 'custom_components/jarvis/frontend/jarvis-panel.js';
const FIX = JSON.parse(fs.readFileSync('../../../real-plan.json', 'utf8'));
const src = fs.readFileSync(panelFile, 'utf8');
const start = src.indexOf('const JARVIS3D = (function () {');
const end = src.indexOf('})();', start);
global.JARVIS3D = eval(src.slice(start, end + 5) + '\n;JARVIS3D;');
function grab(name) {
  const m = new RegExp('^  ' + name + '\\(.*$', 'm').exec(src);
  if (!m) return null;
  const rest = src.slice(m.index);
  const nl = rest.indexOf('\n');
  if (rest.slice(0, nl).trimEnd().endsWith('}')) return rest.slice(0, nl);
  const j = rest.indexOf('\n  }');
  return j < 0 ? null : rest.slice(0, j + 4);
}
const S = {};
for (const k of ['_segIntersect', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall', '_anchorPts', '_openingAnchorRooms', '_planGeometrySaved', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_splitChord', '_camNearDistFt']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const ctx = {};
for (const k of Object.keys(S)) ctx[k] = S[k];
ctx._getFloorPlan = () => FIX.rooms;
ctx._getFloorElements = () => FIX.elements;
const cam = FIX.cameras['1f'].find(c => c.entity === 'camera.kamera_1');
ctx._getFloorCameras = () => ({ '1f': [cam] });
const cones = S._house3dCameraCones.call(ctx, 'all');
const c = cones[0];
console.log('keys', Object.keys(c), 'surf polys', c.surf.length, 'near pts', c.near && c.near.length);
console.log('apex', c.apex);
console.log('fp first 6:', JSON.stringify(c.fp.slice(0, 6)));
console.log('fp last 4:', JSON.stringify(c.fp.slice(-4)));
console.log('base first 3:', JSON.stringify(c.base.slice(0, 3)));
console.log('base last 3:', JSON.stringify(c.base.slice(-3)));
console.log('edges[0] first 3:', JSON.stringify(c.edges[0].slice(0, 3)));
console.log('edges[1] first 3:', JSON.stringify(c.edges[1].slice(0, 3)));
const { walls } = S._house3dWalls3d.call(ctx, ['b', '1f', '2f', 'attic']);
function segCross2D(a, b, w) {
  return S._segIntersect(a[0], a[1], b[0], b[1], w.x0, w.y0, w.x1, w.y1) !== null;
}
let bad = 0;
for (let i = 0; i < c.fp.length; i++) {
  const a = c.fp[i], b = c.fp[(i + 1) % c.fp.length];
  for (const w of walls) {
    if (segCross2D(a, b, w)) { bad++; console.log('FP chord crosses wall', w.x0, w.y0, '->', w.x1, w.y1, 'z', w.z0, w.z1, 'at', a, '->', b); break; }
  }
}
console.log('fp 2D crossings:', bad);
let badE = 0;
c.edges.forEach((pts, ei) => {
  for (let i = 0; i + 1 < pts.length; i++) {
    for (const w of walls) {
      if (segCross2D(pts[i], pts[i + 1], w)) { badE++; console.log('EDGE', ei, 'crosses', w.x0, w.y0, '->', w.x1, w.y1, 'z', w.z0, w.z1, 'at', pts[i], '->', pts[i + 1]); break; }
    }
  }
});
console.log('edge 2D crossings:', badE);
let badB = 0;
for (let i = 0; i < c.base.length; i++) {
  const a = c.base[i], b = c.base[(i + 1) % c.base.length];
  for (const w of walls) {
    if (segCross2D(a, b, w)) { badB++; console.log('BASE chord crosses wall', w.x0, w.y0, '->', w.x1, w.y1, 'z', w.z0, w.z1, 'at', a, '->', b); break; }
  }
}
console.log('base 2D crossings:', badB);
