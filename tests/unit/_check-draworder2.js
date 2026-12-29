// Draw-order inversion count: for screen-overlapping pairs whose 3D depth
// ranges are DISJOINT (one polygon entirely in front of the other), the far
// one must be drawn first. Compare the production key mix (face centroid vs
// cone farthest-vertex) against a consistent nearest-vertex key.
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
// Feet plan for JARVIS3D.build (editor units x0.2, h->d), like _planToFeet.
const FT = 0.2;
const planFeet = {};
for (const fk of Object.keys(PLAN)) {
  planFeet[fk] = (PLAN[fk].rooms || []).map(r => {
    const o = { ...r, x: r.x * FT, y: r.y * FT, w: r.w * FT, d: (r.h || r.d || 0) * FT };
    if (Array.isArray(r.points)) o.points = r.points.map(p => [p[0] * FT, p[1] * FT]);
    return o;
  });
}
const built = JARVIS3D.build({ floor: 'all', spec: { roof: 'gable', stories: 2, pitch: 1 }, plan: planFeet });
const faces = built.faces;
const cones = ctx._house3dCameraCones('all');
console.log('faces:', faces.length, 'cones:', cones ? cones.length : 0, 'surf quads:', cones.reduce((a, c) => a + (c.surf || []).length, 0));
let minx = 1e9, miny = 1e9, maxx = -1e9, maxy = -1e9;
Object.keys(planFeet).forEach(fk => planFeet[fk].forEach(r => {
  if (r.x < minx) minx = r.x; if (r.y < miny) miny = r.y;
  if (r.x + r.w > maxx) maxx = r.x + r.w; if (r.y + r.d > maxy) maxy = r.y + r.d;
}));
const CENTER = [(minx + maxx) / 2, (miny + maxy) / 2, 4.5];
const PITCH = 30 * Math.PI / 180, SCALE = 8.6;
function rot(p, t) {
  const x = p[0] - CENTER[0], y = p[1] - CENTER[1], z = p[2] - CENTER[2];
  const c = Math.cos(t), s = Math.sin(t);
  return [x * c - y * s, x * s + y * c, z];
}
function depth(p, theta) { const r = rot(p, theta * Math.PI / 180); return r[1] * Math.cos(PITCH) - r[2] * Math.sin(PITCH); }
function proj(p, theta) { const r = rot(p, theta * Math.PI / 180); return [-r[0] * SCALE, -(r[1] * Math.sin(PITCH) + r[2] * Math.cos(PITCH)) * SCALE]; }
function bbox(pts, theta) {
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
  for (const p of pts) { const q = proj(p, theta); x0 = Math.min(x0, q[0]); y0 = Math.min(y0, q[1]); x1 = Math.max(x1, q[0]); y1 = Math.max(y1, q[1]); }
  return [x0, y0, x1, y1];
}
function overlap(a, b) { return a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]; }
let oldBad = 0, newBad = 0, pairs = 0, interOld = 0, interNew = 0, interTot = 0;
let mixBad = 0, mixInter = 0;
for (let theta = 0; theta < 360; theta += 30) {
  const items = [];
  faces.forEach(f => {
    const ds = f.p.map(p => depth(p, theta));
    items.push({ kind: 'face', pts: f.p, dmin: Math.min(...ds), dmax: Math.max(...ds), dc: ds.reduce((a, b) => a + b, 0) / ds.length, bb: bbox(f.p, theta) });
  });
  (cones || []).forEach(cv => (cv.surf || []).forEach(q => {
    const ds = q.map(p => depth(p, theta));
    items.push({ kind: 'cone', pts: q, dmin: Math.min(...ds), dmax: Math.max(...ds), dc: ds.reduce((a, b) => a + b, 0) / ds.length, bb: bbox(q, theta) });
  }));
  const oldOrder = [...items].sort((a, b) => (a.kind === 'cone' ? a.dmax : a.dc) - (b.kind === 'cone' ? b.dmax : b.dc)).reverse();
  // production: sort descending by key (far first), cone key=dmax, face key=centroid
  const oldPos = new Map(oldOrder.map((it, i) => [it, i]));
  const newOrder = [...items].sort((a, b) => b.dmin - a.dmin);
  const newPos = new Map(newOrder.map((it, i) => [it, i]));
  // Mixed: face centroid (current), cone nearest-vertex only.
  const mixOrder = [...items].sort((a, b) => (b.kind === 'cone' ? b.dmin : b.dc) - (a.kind === 'cone' ? a.dmin : a.dc));
  const mixPos = new Map(mixOrder.map((it, i) => [it, i]));
  for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
    const A = items[i], B = items[j];
    if (!overlap(A.bb, B.bb)) continue;
    let front, back;
    if (A.dmax < B.dmin - 0.05) { front = A; back = B; }
    else if (B.dmax < A.dmin - 0.05) { front = B; back = A; }
    else continue; // depth ranges interleave: no definite correct order
    pairs++;
    if (oldPos.get(front) < oldPos.get(back)) oldBad++; // front drawn first -> wrong (should be last)
    if (newPos.get(front) < newPos.get(back)) newBad++;
    if (mixPos.get(front) < mixPos.get(back)) mixBad++;
  }
  // Interleaved depth ranges: no definite order, but count how often a cone
  // paints over a house face (the visible 'through the building' symptom).
  for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
    const A = items[i], B = items[j];
    if (A.kind === B.kind || !overlap(A.bb, B.bb)) continue;
    const cone = A.kind === 'cone' ? A : B, face = A.kind === 'cone' ? B : A;
    if (cone.dmax < face.dmin - 0.05 || face.dmax < cone.dmin - 0.05) continue; // disjoint: handled above
    interTot++;
    if (oldPos.get(cone) > oldPos.get(face)) interOld++;
    if (newPos.get(cone) > newPos.get(face)) interNew++;
    if (mixPos.get(cone) > mixPos.get(face)) mixInter++;
  }
}
console.log('disjoint-depth overlapping pairs:', pairs);
console.log('OLD key mix (face centroid / cone farthest): inversions =', oldBad);
console.log('NEW key (nearest vertex for both): inversions =', newBad, '| cone over face:', interNew);
console.log('MIXED (face centroid / cone nearest): inversions =', mixBad, '| cone over face:', mixInter);
console.log('interleaved cone/face overlaps:', interTot, '| cone painted OVER face: OLD', interOld);
