// Diagnostic: does any cone edge / footprint point sit BEHIND a wall?
// Independent check (not _rayCast3d): for every output point P, scan all
// walls; if the segment apex->P crosses a wall at horizontal distance
// < |P-apex| with z inside the wall band and not through an opening,
// the ray went through a wall.
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
const start = src.indexOf('const JARVIS3D = (function () {');
const end = src.indexOf('})();', start);
global.JARVIS3D = eval(src.slice(start, end + 5) + '\n;JARVIS3D;');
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
for (const k of ['_segIntersect', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt', '_splitChord']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const LIVE_PLAN = {
  '1f': { rooms: [
    { name: 'Garage', x: 67, y: 37, w: 48, h: 113, type: 'room' },
    { name: 'Werkstadt', x: 0, y: -32, w: 67, h: 182, type: 'room' },
    { name: 'Kueche', x: 238, y: 0, w: 62, h: 86, type: 'room' },
    { name: 'Wohnzimmer', x: 213, y: 86, w: 87, h: 64, type: 'room' },
    { name: 'Flur', x: 115, y: 0, w: 123, h: 86, type: 'room' },
    { name: 'Bad', x: 115, y: 0, w: 100, h: 37, type: 'bath' },
  ] },
  '2f': { rooms: [
    { name: 'Saschas Zimmer', x: 238, y: 0, w: 62, h: 86, type: 'room' },
    { name: 'Werkstadt Dachboden', x: -1, y: -32, w: 68, h: 182, type: 'room' },
  ] },
  bsmt: { rooms: [{ name: 'Basement', x: 172, y: 0, w: 128, h: 151, type: 'room' }] },
};
const CAMS = {
  '1f': [
    { id: 'c1', x: -40, y: 210, angle: 359, fov: 85, range: 820, entity: 'camera.kamera_1', indoor: false },
    { id: 'c2', x: 304, y: 154, angle: 29, fov: 105, range: 410, entity: 'camera.kamera_2', indoor: false },
    { id: 'c7', x: -72, y: 117, angle: 73, fov: 90, range: 492, entity: 'camera.kamera_7', indoor: false },
  ],
};
const ctx = {
  _segIntersect: S._segIntersect, _rayCast3d: S._rayCast3d, _house3dWalls3d: S._house3dWalls3d,
  _house3dCameraCones: S._house3dCameraCones, _camVfov: S._camVfov, _camNearDistFt: S._camNearDistFt, _splitChord: S._splitChord,
  _getFloorCameras: () => CAMS, _getFloorPlan: () => LIVE_PLAN, _getFloorElements: () => ({}),
  _planGeometrySaved(floor) {
    const rooms = (LIVE_PLAN[floor] || {}).rooms || [];
    const walls = [], gaps = [];
    rooms.forEach(r => {
      if (r.type === 'stairs' || r.type === 'door' || r.type === 'outdoor') return;
      const pts = [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.h], [r.x, r.y + r.h]];
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i], b = pts[(i + 1) % pts.length];
        walls.push({ x0: a[0], y0: a[1], x1: b[0], y1: b[1] });
      }
    });
    return { walls, gaps };
  },
};
const cones = S._house3dCameraCones.call(ctx, 'all');
// Rebuild the wall set exactly like _house3dCameraCones does for outdoor cams.
const ORDER = ['b', '1f', '2f', 'attic'];
const walls3d = S._house3dWalls3d.call(ctx, ORDER);
function firstWallBefore(apex, P) {
  const dH = Math.hypot(P[0] - apex[0], P[1] - apex[1]);
  let worst = null;
  for (const w of walls3d.walls) {
    const ip = S._segIntersect(apex[0], apex[1], P[0], P[1], w.x0, w.y0, w.x1, w.y1);
    if (!ip) continue;
    const dh = Math.hypot(ip.x - apex[0], ip.y - apex[1]);
    if (dh >= dH - 0.05 || dh < 0.05) continue; // crossing at/behind P, or at apex
    const s = dh / dH;
    const z = apex[2] + (P[2] - apex[2]) * s;
    if (z < w.z0 || z > w.z1) continue; // above/below the wall band
    let inGap = false;
    for (const g of walls3d.gaps) {
      if (ip.x >= Math.min(g.x0, g.x1) - 0.5 && ip.x <= Math.max(g.x0, g.x1) + 0.5 &&
          ip.y >= Math.min(g.y0, g.y1) - 0.5 && ip.y <= Math.max(g.y0, g.y1) + 0.5 &&
          z >= g.z0 && z <= g.z1) { inGap = true; break; }
    }
    if (inGap) continue;
    if (!worst || dh < worst.dh) worst = { dh, z, w };
  }
  return worst;
}
let bad = 0;
cones.forEach((c, ci) => {
  // Filled-surface quad edges (left/right/bottom planes), z interpolated
  // along the edge, openings pass; 0.05 ft endpoint tolerance = grazing
  // contact with a wall corner (same rule as _splitChord).
  let nBad = 0;
  (c.surf || []).forEach(q => {
    for (let e = 0; e < 4; e++) {
      const a = q[e], b = q[(e + 1) % 4];
      const dH = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (dH < 1e-9) continue;
      for (const w of walls3d.walls) {
        const ip = S._segIntersect(a[0], a[1], b[0], b[1], w.x0, w.y0, w.x1, w.y1);
        if (!ip) continue;
        const t = Math.hypot(ip.x - a[0], ip.y - a[1]) / dH;
        if (t <= 1e-6 || t >= 1 - 1e-6 || t * dH < 0.05 || (1 - t) * dH < 0.05) continue;
        const z = a[2] + (b[2] - a[2]) * t;
        if (z < w.z0 - 1e-6 || z > w.z1 + 1e-6) continue;
        let inGap = false;
        for (const g of walls3d.gaps) {
          if (ip.x >= Math.min(g.x0, g.x1) - 0.5 && ip.x <= Math.max(g.x0, g.x1) + 0.5 &&
              ip.y >= Math.min(g.y0, g.y1) - 0.5 && ip.y <= Math.max(g.y0, g.y1) + 0.5 &&
              z >= g.z0 && z <= g.z1) { inGap = true; break; }
        }
        if (!inGap) { nBad++; break; }
      }
    }
  });
  console.log('cone', ci, c.color, 'apex', c.apex.map(v => v.toFixed(1)).join(','), '| surf quads', (c.surf || []).length, '| wall-crossing edges:', nBad);
  bad += nBad;
});
console.log(bad ? 'BUG: ' + bad + ' filled-surface edge(s) cross a wall' : 'ALL OCCLUSION OK');
process.exit(bad ? 1 : 0);
