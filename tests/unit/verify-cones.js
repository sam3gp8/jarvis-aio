'use strict';
// Verify cone geometry against the saved plan: every rendered chord (far
// face, near face, footprint, edge polylines, surf quads) must not cross a
// wall segment whose z-band contains the chord. Exit 1 on any violation.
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
ctx._getFloorCameras = () => FIX.cameras;
const ORDER = ['b', '1f', '2f', 'attic'];
function chordCrossesWall(a, b, walls, gaps) {
  const dH = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (dH < 1e-9) return null;
  for (const w of walls) {
    const ip = S._segIntersect(a[0], a[1], b[0], b[1], w.x0, w.y0, w.x1, w.y1);
    if (!ip) continue;
    const t = Math.hypot(ip.x - a[0], ip.y - a[1]) / dH;
    if (t <= 1e-6 || t >= 1 - 1e-6) continue;
    const z = a[2] + (b[2] - a[2]) * t;
    if (z < w.z0 - 1e-6 || z > w.z1 + 1e-6) continue;
    // Same opening tolerance as _splitChord/_rayCast3d: pass near doors/windows.
    let inGap = false;
    for (const g of gaps) {
      if (ip.x >= Math.min(g.x0, g.x1) - 0.5 && ip.x <= Math.max(g.x0, g.x1) + 0.5 &&
          ip.y >= Math.min(g.y0, g.y1) - 0.5 && ip.y <= Math.max(g.y0, g.y1) + 0.5 &&
          z >= g.z0 && z <= g.z1) { inGap = true; break; }
    }
    if (!inGap) return w;
  }
  return null;
}
let violations = 0;
const cones = S._house3dCameraCones.call(ctx, 'all');
cones.forEach(function (c) {
  const camFk = Object.keys(FIX.cameras).find(fk => FIX.cameras[fk].some(cm => cm.x * 0.2 === c.apex[0] && cm.y * 0.2 === c.apex[1]));
  const indoor = (FIX.cameras[camFk] || []).find(cm => cm.x * 0.2 === c.apex[0]) && (FIX.cameras[camFk].find(cm => cm.x * 0.2 === c.apex[0]).indoor !== false);
  const { walls, gaps } = S._house3dWalls3d.call(ctx, indoor ? [camFk] : ORDER);
  const check = function (label, a, b) {
    const w = chordCrossesWall(a, b, walls, gaps);
    if (w) { violations++; console.log('VIOLATION', label, 'crosses wall', w.x0, w.y0, '->', w.x1, w.y1, 'z', w.z0, w.z1, 'at', a, '->', b); }
  };
  const loop = function (label, pts) { for (let i = 0; i < pts.length; i++) check(label, pts[i], pts[(i + 1) % pts.length]); };
  loop('base', c.base);
  if (c.near) loop('near', c.near);
  loop('fp', c.fp);
  c.edges.forEach(function (pts, ei) { for (let i = 0; i + 1 < pts.length; i++) check('edge' + ei, pts[i], pts[i + 1]); });
  c.surf.forEach(function (poly) { for (let i = 0; i < poly.length; i++) check('surf', poly[i], poly[(i + 1) % poly.length]); });
  console.log('cam apex', c.apex, 'base', c.base.length, 'near', c.near && c.near.length, 'fp', c.fp.length, 'surf', c.surf.length);
});
console.log(violations === 0 ? 'ALL CONE CHORDS OK' : violations + ' VIOLATIONS');
process.exit(violations === 0 ? 0 : 1);
