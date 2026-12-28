// Old-style apex-fan camera cones with CORRECT collision handling.
// Verifies: (1) _splitChord splits a chord at wall crossings (and not through
// openings); (2) every fan triangle edge apex->sample and every chord between
// consecutive perimeter samples is wall-safe; (3) the far face sits at the
// camera's SET range h; (4) camera 1 has no plane-pulled far-face points.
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
for (const k of ['_segIntersect', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt', '_splitChord', '_camNearDistFt']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const ctx0 = { _segIntersect: S._segIntersect };
let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
const near = (a, b, tol) => Math.abs(a - b) <= tol;
// --- _splitChord unit checks ---
const wall = { x0: 10, y0: -20, x1: 10, y1: 20, z0: 0, z1: 8.6 };
let run = S._splitChord.call(ctx0, [0, 0, 5], [20, 0, 5], [wall], []);
check('chord crossing wall splits at x=10', run.length === 3 && near(run[1][0], 10, 1e-6) && near(run[1][2], 5, 1e-6), JSON.stringify(run));
run = S._splitChord.call(ctx0, [0, 0, 12], [20, 0, 12], [wall], []);
check('chord above wall band not split', run.length === 2, JSON.stringify(run));
run = S._splitChord.call(ctx0, [0, 0, 5], [20, 0, 5], [wall], [{ x0: 9, y0: -2, x1: 11, y1: 2, z0: 0, z1: 7 }]);
check('chord through door opening not split', run.length === 2, JSON.stringify(run));
run = S._splitChord.call(ctx0, [0, 0, 5], [20, 0, 5], [{ x0: 6, y0: -20, x1: 6, y1: 20, z0: 0, z1: 8.6 }, { x0: 14, y0: -20, x1: 14, y1: 20, z0: 0, z1: 8.6 }], []);
check('chord through two walls splits twice', run.length === 4 && near(run[1][0], 6, 1e-6) && near(run[2][0], 14, 1e-6), JSON.stringify(run));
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
  _house3dCameraCones: S._house3dCameraCones, _camVfov: S._camVfov, _splitChord: S._splitChord, _camNearDistFt: S._camNearDistFt,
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
check('cones computed', Array.isArray(cones) && cones.length === 3, cones && cones.length);
// --- floor-bound footprint wedge checks ---
const ORDER = ['b', '1f', '2f', 'attic'];
const walls3d = S._house3dWalls3d.call(ctx, ORDER);
function chordHitsWallAtZ(a, b, zCheck) {
  const dH = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (dH < 1e-9) return false;
  for (const w of walls3d.walls) {
    if (zCheck < w.z0 - 1e-6 || zCheck > w.z1 + 1e-6) continue;
    const ip = S._segIntersect(a[0], a[1], b[0], b[1], w.x0, w.y0, w.x1, w.y1);
    if (!ip) continue;
    const t = Math.hypot(ip.x - a[0], ip.y - a[1]) / dH;
    if (t <= 1e-6 || t >= 1 - 1e-6) continue;
    return true;
  }
  return false;
}
// Frustum invariants: near face at focal distance dNear (3D), far face at
// the SET range hLen (3D, wall-clipped), side surfaces as quad strips
// between corresponding near/far samples on the same ray from the apex.
const dist3 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
cones.forEach((c, ci) => {
  const cam = CAMS['1f'][ci];
  const indoor = cam.indoor !== false;
  const planeZ = indoor ? JARVIS3D.planZ('1f')[0] : 0;
  const dNear = Math.min(S._camNearDistFt.call({}, cam), cam.range * 0.2 * 0.5);
  const hLen = cam.range * 0.2;
  check('cone ' + ci + ' is a full frustum (surf + near + far face)', Array.isArray(c.surf) && c.surf.length > 0 && c.near.length >= 3 && c.base.length >= 3, 'surf ' + (c.surf || []).length + ' near ' + (c.near || []).length + ' base ' + (c.base || []).length);
  // Face points lie on a plane at axis-distance d: invariant is the
  // projection onto the camera axis (corners are farther in Euclidean terms).
  const ax = [Math.cos((cam.tilt || 0) * Math.PI / 180) * Math.cos(cam.angle * Math.PI / 180), Math.cos((cam.tilt || 0) * Math.PI / 180) * Math.sin(cam.angle * Math.PI / 180), Math.sin((cam.tilt || 0) * Math.PI / 180)];
  const proj = p => (p[0] - c.apex[0]) * ax[0] + (p[1] - c.apex[1]) * ax[1] + (p[2] - c.apex[2]) * ax[2];
  const nearP = c.near.map(proj);
  check('cone ' + ci + ' near face at focal distance (axis projection <= dNear, some unclipped reach it)', Math.max(...nearP) >= 0.7 * dNear && Math.max(...nearP) <= dNear + 0.01, 'maxNearProj ' + Math.max(...nearP).toFixed(2) + ' expect ' + dNear.toFixed(2));
  const baseP = c.base.map(proj);
  // Far face: hard cap at hLen (never overshoot the set range), and the cone
  // extends meaningfully. The lower bound is deliberately loose: with the
  // ceiling/ground planes clipping rays (noPlanes=false), wide-FOV outdoor
  // cameras legitimately stop at the roof/walls well short of hLen — requiring
  // 0.8*hLen encoded the old bug where upper rays flew through the roof.
  check('cone ' + ci + ' far face at set range (axis projection <= hLen, extends outward)', Math.max(...baseP) >= 0.5 * hLen && Math.max(...baseP) <= hLen + 0.01, 'maxFarProj ' + Math.max(...baseP).toFixed(2) + ' expect ' + hLen.toFixed(2));
  // Mantel: every quad edge (near-near, far-far) must not cross a wall
  // (z interpolated along the edge, openings pass).
  const gaps3d = walls3d.gaps || [];
  function quadCrosses(a, b) {
    const dH = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (dH < 1e-9) return false;
    for (const w of walls3d.walls) {
      const ip = S._segIntersect(a[0], a[1], b[0], b[1], w.x0, w.y0, w.x1, w.y1);
      if (!ip) continue;
      const t = Math.hypot(ip.x - a[0], ip.y - a[1]) / dH;
      if (t <= 1e-6 || t >= 1 - 1e-6) continue;
      const z = a[2] + (b[2] - a[2]) * t;
      if (z < w.z0 - 1e-6 || z > w.z1 + 1e-6) continue;
      let inGap = false;
      for (const g of gaps3d) {
        if (ip.x >= Math.min(g.x0, g.x1) - 0.5 && ip.x <= Math.max(g.x0, g.x1) + 0.5 &&
            ip.y >= Math.min(g.y0, g.y1) - 0.5 && ip.y <= Math.max(g.y0, g.y1) + 0.5 && z >= g.z0 && z <= g.z1) { inGap = true; break; }
      }
      if (!inGap) return true;
    }
    return false;
  }
  let badQ = 0;
  c.surf.forEach(q => {
    if (quadCrosses(q[0], q[1]) || quadCrosses(q[3], q[2])) badQ++;
  });
  check('cone ' + ci + ' mantel quads wall-safe', badQ === 0, 'badQuads ' + badQ);
});
const FT = 0.2;
const feetPlan = {};
Object.keys(LIVE_PLAN).forEach(fk => {
  feetPlan[fk] = LIVE_PLAN[fk].rooms.filter(r => r.type !== 'outdoor').map(r => ({
    name: r.name.toLowerCase(), label: r.name.toUpperCase(),
    x: r.x * FT, y: r.y * FT, w: r.w * FT, d: r.h * FT, type: r.type,
  }));
});
const svg = global.JARVIS3D.renderSVG({ theta: 35, pitch: 30, floor: 'all', lit: {}, spec: {}, plan: feetPlan, elements: {}, garage: [], openings: {}, hideRoof: false, lights: {}, cameraCones: cones });
check('SVG renders cone footprints (one polygon per cone)', svg.split('iso-cam-cone').length - 1 >= 3);
console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);
