// Roof-volume pass-through: a rendered point P whose segment apex->P spends
// length inside a room footprint rect at z between roomTop and
// roomTop+rise (gable rise formula) means the ray flew through the roof.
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
const FT = 0.2;
// Roof volumes: per room rect, top = roomTop, ridge = top + rise(min(w,d)*FT/2*0.9*pitch=1)
const roofs = [];
const higherOf = fk => fk === '1f' ? '2f' : null;
for (const fk of ['1f', '2f']) { // basement has no roof
  const sz = JARVIS3D.planZ(fk);
  for (const r of (PLAN[fk] || {}).rooms || []) {
    if (!r || r.type === 'outdoor' || r.type === 'stairs') continue;
    const top = r.z1_ft != null ? r.z1_ft : (r.height_ft != null ? sz[0] + r.height_ft : sz[1]);
    // Flat roofs: only the parapet band above the lid counts as roof volume.
    const rise = r.roof === 'flat' ? 1.0 : (Math.min(r.w, r.h || r.d || 0) * FT / 2) * 0.9;
    // Only topmost rooms get a roof volume: skip if a room on the next
    // storey overlaps >50% of this room's footprint.
    const hf = higherOf(fk);
    let covered = false;
    if (hf) {
      for (const hr of (PLAN[hf] || {}).rooms || []) {
        if (!hr) continue;
        const ox = Math.max(0, Math.min(r.x + r.w, hr.x + hr.w) - Math.max(r.x, hr.x));
        const oy = Math.max(0, Math.min(r.y + (r.h || r.d || 0), hr.y + (hr.h || hr.d || 0)) - Math.max(r.y, hr.y));
        if (ox * oy > 0.5 * r.w * (r.h || r.d || 0)) { covered = true; break; }
      }
    }
    if (!covered) roofs.push({ name: r.name, roof: r.roof, w: r.w, d: (r.h || r.d || 0), x0: r.x * FT, y0: r.y * FT, x1: (r.x + r.w) * FT, y1: (r.y + (r.h || r.d || 0)) * FT, top, ridge: top + rise });
  }
}
console.log('roof volumes:', roofs.map(r => r.name + ' top ' + r.top.toFixed(1) + ' ridge ' + r.ridge.toFixed(1)).join(' | '));
function surfZAt(rv, x, y) {
  if (rv.roof === 'flat') return rv.top; // lid
  const alongX = rv.w >= rv.d; // ridge along longer dim (w,d in editor units)
  const s0 = alongX ? rv.y0 : rv.x0, s1 = alongX ? rv.y1 : rv.x1;
  const v = ((alongX ? y : x) - s0) / (s1 - s0);
  return rv.top + (rv.ridge - rv.top) * (1 - Math.abs(2 * v - 1));
}
function inRoofVolume(a, p) {
  // PASS-THROUGH = the segment apex->P crosses the roof surface DOWNWARD
  // (z - surfZ goes + to -) while inside the footprint and keeps going.
  // Approaching/stopping at the surface, or starting below it (camera
  // under the roof), is fine.
  let worst = 0, worstName = '';
  for (const rv of roofs) {
    let prevSign = 0, crossed = false;
    const N = 200;
    for (let k = 1; k <= N; k++) {
      const t = k / N;
      const x = a[0] + (p[0] - a[0]) * t, y = a[1] + (p[1] - a[1]) * t, z = a[2] + (p[2] - a[2]) * t;
      if (!(x >= rv.x0 && x <= rv.x1 && y >= rv.y0 && y <= rv.y1)) { prevSign = 0; continue; }
      const sign = z - surfZAt(rv, x, y);
      if (prevSign > 0.1 && sign < -0.1) crossed = true;
      if (Math.abs(sign) > 0.1) prevSign = sign;
    }
    if (crossed) { const under = Math.max(0, surfZAt(rv, p[0], p[1]) - p[2]); if (under > worst) { worst = under; worstName = rv.name; } }
  }
  return { d: worst, name: worstName };
}
const cones = ctx._house3dCameraCones('all');
let totBad = 0;
(cones || []).forEach(cv => {
  const pts = [];
  (cv.surf || []).forEach(q => q.forEach(p => pts.push(p)));
  (cv.base || []).forEach(p => pts.push(p));
  let bad = 0, worst = 0; const byName = {};
  for (const p of pts) { const h = inRoofVolume(cv.apex, p); if (h.d > 0) { bad++; worst = Math.max(worst, h.d); byName[h.name] = (byName[h.name] || 0) + 1; } }
  console.log('cone', cv.idx, 'apex z', cv.apex[2].toFixed(1), 'roof-volume pass-through points:', bad, '/', pts.length, worst ? ('worst ' + worst.toFixed(1) + ' ft inside roof') : '', JSON.stringify(byName));
  totBad += bad;
});
console.log(totBad ? 'ROOF PASS-THROUGH CONFIRMED: ' + totBad + ' points' : 'no roof-volume pass-through');
