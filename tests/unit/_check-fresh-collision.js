// Independent collision check against the REAL saved plan (fresh-plan.json).
// A: every rendered cone point must not sit BEHIND a wall along apex->P.
// B: _rayCast3d vs a from-scratch raycast on many random FOV directions.
'use strict';
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'custom_components', 'jarvis', 'frontend', 'jarvis-panel.js'), 'utf8');
const _s = src.indexOf('const JARVIS3D = (function () {');
const _e = src.indexOf('})();', _s);
global.JARVIS3D = eval(src.slice(_s, _e + 5) + '\n;JARVIS3D;');
function grab(name) {
  const m = new RegExp('^  ' + name + '\\(.*$', 'm').exec(src);
  if (!m) throw new Error('method not found: ' + name);
  const rest = src.slice(m.index);
  const j = rest.indexOf('\n  }');
  return rest.slice(0, j + 4);
}
const S = {};
for (const k of ['_segIntersect', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt', '_splitChord', '_planGeometrySaved', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall', '_anchorPts', '_openingAnchorRooms', '_footprintPts']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const LIVE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'fresh-plan.json'), 'utf8'));
const PLAN = LIVE.floor_plan_rooms, ELEMS = LIVE.floor_plan_elements, CAMS = LIVE.floor_plan_cameras;
const ctx = {
  _segIntersect: S._segIntersect, _rayCast3d: S._rayCast3d, _house3dWalls3d: S._house3dWalls3d,
  _house3dCameraCones: S._house3dCameraCones, _camVfov: S._camVfov, _camNearDistFt: S._camNearDistFt,
  _splitChord: S._splitChord, _planGeometrySaved: S._planGeometrySaved, _zonePoints: S._zonePoints,
  _polyWinding: S._polyWinding, _edgeNormal: S._edgeNormal, _wallFromNormal: S._wallFromNormal,
  _edgeForWall: S._edgeForWall, _anchorPts: S._anchorPts, _openingAnchorRooms: S._openingAnchorRooms,
  _footprintPts: S._footprintPts,
  _getFloorPlan: () => PLAN, _getFloorElements: () => ELEMS, _getFloorCameras: () => CAMS,
};
const { walls, gaps } = ctx._house3dWalls3d(['b', '1f', '2f', 'attic']);
console.log('walls:', walls.length, 'gaps:', gaps.length);
function segHit(apex, P) {
  const dx = P[0] - apex[0], dy = P[1] - apex[1], dz = P[2] - apex[2];
  const L = Math.hypot(dx, dy, dz);
  if (L < 1e-9) return null;
  let best = L;
  for (const w of walls) {
    const ip = ctx._segIntersect(apex[0], apex[1], P[0], P[1], w.x0, w.y0, w.x1, w.y1);
    if (!ip) continue;
    const t = Math.hypot(ip.x - apex[0], ip.y - apex[1]) / Math.max(Math.hypot(dx, dy) / L, 1e-9);
    const s = t * L;
    if (s <= 0.05 || s >= best - 1e-6) continue;
    const z = apex[2] + t * dz;
    if (z < w.z0 - 1e-6 || z > w.z1 + 1e-6) continue;
    let inGap = false;
    for (const g of gaps) {
      if (ip.x >= Math.min(g.x0, g.x1) - 0.5 && ip.x <= Math.max(g.x0, g.x1) + 0.5 &&
          ip.y >= Math.min(g.y0, g.y1) - 0.5 && ip.y <= Math.max(g.y0, g.y1) + 0.5 && z >= g.z0 && z <= g.z1) { inGap = true; break; }
    }
    if (!inGap) best = s;
  }
  return best < L - 0.05 ? { dist: best, len: L } : null;
}
// Independent brute-force raycast (own code): first wall hit along ray dir.
function brute(apex, dir, maxDist) {
  let best = maxDist;
  for (const w of walls) {
    const ip = ctx._segIntersect(apex[0], apex[1], apex[0] + dir[0] * maxDist, apex[1] + dir[1] * maxDist, w.x0, w.y0, w.x1, w.y1);
    if (!ip) continue;
    const t = Math.hypot(ip.x - apex[0], ip.y - apex[1]) / Math.max(Math.hypot(dir[0], dir[1]), 1e-9);
    if (t <= 0.05 || t >= best) continue;
    const z = apex[2] + dir[2] * t;
    if (z < w.z0 - 1e-6 || z > w.z1 + 1e-6) continue;
    let inGap = false;
    for (const g of gaps) {
      if (ip.x >= Math.min(g.x0, g.x1) - 0.5 && ip.x <= Math.max(g.x0, g.x1) + 0.5 &&
          ip.y >= Math.min(g.y0, g.y1) - 0.5 && ip.y <= Math.max(g.y0, g.y1) + 0.5 && z >= g.z0 && z <= g.z1) { inGap = true; break; }
    }
    if (!inGap) best = t;
  }
  return best;
}
const cones = ctx._house3dCameraCones('all');
console.log('cones:', cones ? cones.length : 0);
let totalBad = 0;
(cones || []).forEach(cv => {
  const pts = [];
  (cv.surf || []).forEach(q => q.forEach(p => pts.push(p)));
  (cv.base || []).forEach(p => pts.push(p));
  (cv.near || []).forEach(p => pts.push(p));
  (cv.edges || []).forEach(e => e.forEach(p => pts.push(p)));
  let bad = 0, worst = 0, ex = null;
  for (const p of pts) {
    const h = segHit(cv.apex, p);
    if (h) { bad++; worst = Math.max(worst, h.len - h.dist); if (!ex) ex = { p: p.map(v => +v.toFixed(2)), hitAt: +h.dist.toFixed(2), len: +h.len.toFixed(2) }; }
  }
  console.log('cone idx', cv.idx, 'apex', cv.apex.map(v => +v.toFixed(1)), 'pts', pts.length, 'BEHIND-WALL:', bad, worst ? ('worst overshoot ' + worst.toFixed(1) + ' ft ' + JSON.stringify(ex)) : '');
  totalBad += bad;
});
console.log(totalBad ? 'CHECK A FAILED: ' + totalBad + ' rendered points behind a wall' : 'CHECK A OK: no rendered point behind a wall');
// B: random directions inside each camera's FOV, production vs brute force.
let bBad = 0;
Object.keys(CAMS).forEach(fk => {
  (CAMS[fk] || []).forEach(cam => {
    const ang = cam.angle != null ? cam.angle : 270;
    const hfov = cam.fov != null ? cam.fov : 90;
    const rng = Math.max(cam.range != null ? cam.range : 55, 5);
    const tilt = Math.max(-60, Math.min(30, cam.tilt != null ? cam.tilt : 0));
    const apex = null; // recompute like production
    const zr = JARVIS3D.planZ(fk), floorZ = zr[0], ceilZ = zr[1];
    let apexTop = ceilZ;
    for (const r of (PLAN[fk === 'bsmt' ? 'bsmt' : fk] || {}).rooms || []) {
      if (r && r.type !== 'outdoor' && r.type !== 'stairs' && cam.x >= r.x && cam.x <= r.x + r.w && cam.y >= r.y && cam.y <= r.y + (r.h || r.d || 0)) {
        apexTop = r.z1_ft != null ? r.z1_ft : (r.height_ft != null ? floorZ + r.height_ft : ceilZ); break;
      }
    }
    const ap = [cam.x * 0.2, cam.y * 0.2, Math.max(floorZ + 0.2, Math.min(floorZ + (cam.height != null ? cam.height : 43) * 0.2, apexTop - 0.2))];
    const indoor = cam.indoor !== false;
    const ceilClip = indoor ? ceilZ : Math.max(...['b', '1f', '2f', 'attic'].map(k => JARVIS3D.planZ(k)[1]));
    const tanH = Math.tan(hfov / 2 * Math.PI / 180);
    const angRad = ang * Math.PI / 180, tiltRad = tilt * Math.PI / 180;
    const axis = [Math.cos(tiltRad) * Math.cos(angRad), Math.cos(tiltRad) * Math.sin(angRad), Math.sin(tiltRad)];
    const u = [-Math.sin(angRad), Math.cos(angRad), 0];
    const v = [axis[1] * u[2] - axis[2] * u[1], axis[2] * u[0] - axis[0] * u[2], axis[0] * u[1] - axis[1] * u[0]];
    const vfov = ctx._camVfov(hfov, 16, 9), tanV = Math.tan(vfov / 2 * Math.PI / 180);
    let seed = 12345 + cam.x * 7 + cam.y;
    const rnd = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; };
    let bad = 0, worst = 0;
    for (let i = 0; i < 400; i++) {
      const su = rnd() * 2 - 1, sv = rnd() * 2 - 1;
      const px = axis[0] + su * tanH * u[0] + sv * tanV * v[0];
      const py = axis[1] + su * tanH * u[1] + sv * tanV * v[1];
      const pz = axis[2] + su * tanH * u[2] + sv * tanV * v[2];
      const len = Math.hypot(px, py, pz), dir = [px / len, py / len, pz / len];
      const phi = Math.asin(Math.max(-1, Math.min(1, dir[2])));
      const prod = ctx._rayCast3d(ap, Math.atan2(dir[1], dir[0]), phi, walls, gaps, 0, rng * 0.2 * Math.cos(phi), ceilClip, undefined, false, []);
      const dProd = Math.hypot(prod[0] - ap[0], prod[1] - ap[1], prod[2] - ap[2]);
      const dBrute = brute(ap, dir, rng * 0.2);
      if (dProd > dBrute + 0.1) { bad++; worst = Math.max(worst, dProd - dBrute); }
    }
    console.log('B', fk, 'cam', cam.x + ',' + cam.y, 'overshoots:', bad, '/400', worst ? ('worst ' + worst.toFixed(2) + ' ft') : '');
    bBad += bad;
  });
});
console.log(bBad ? 'CHECK B FAILED: ' + bBad + ' production raycasts overshoot the first wall' : 'CHECK B OK (wall-only, planes ignored in brute)');
