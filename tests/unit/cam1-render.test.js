// Render the residence 3D view with the real live plan + all cameras and
// assert camera 1's far face is a clean rectangle at range (no zigzag).
// Regression: previously each far-perimeter ray was clipped against the
// ground/ceiling planes, so camera 1's side edge zigzagged 28 ft -> 222 ft
// -> 22 ft and the cone looked like a wild sheet past the garage.
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
const start = src.indexOf('const JARVIS3D = (function () {');
const end = src.indexOf('})();', start);
const JARVIS3D = eval(src.slice(start, end + 5) + '\n;JARVIS3D;');
global.JARVIS3D = JARVIS3D;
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
for (const k of ['_segIntersect', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov']) {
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
  _house3dCameraCones: S._house3dCameraCones, _camVfov: S._camVfov,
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
// Far face edges for every cone: first/mid/last + horizontal radius drift.
cones.forEach((c, ci) => {
  console.log('cone', ci, c.color, 'apex', c.apex.map(v => v.toFixed(1)).join(','));
  c.edges.forEach((e, i) => {
    const fmt = p => p.map(v => v.toFixed(1)).join(',');
    const rs = e.map(p => Math.hypot(p[0] - c.apex[0], p[1] - c.apex[1]));
    console.log('  edge', i, 'n=', e.length, 'first', fmt(e[0]), '| mid', fmt(e[Math.floor(e.length / 2)]), '| last', fmt(e[e.length - 1]), '| R', Math.min(...rs).toFixed(0), '..', Math.max(...rs).toFixed(0));
  });
});
console.log('cones:', cones ? cones.length : 0);
cones.forEach((c, i) => {
  console.log('cone', i, c.color, 'apex', c.apex.map(v => +v.toFixed(1)).join(','),
    'fp pts', c.fp.length, 'base pts', c.base.length,
    'fp maxR', +Math.max(...c.fp.map(p => Math.hypot(p[0] - c.apex[0], p[1] - c.apex[1]))).toFixed(1),
    'base maxR', +Math.max(...c.base.map(p => Math.hypot(p[0] - c.apex[0], p[1] - c.apex[1]))).toFixed(1),
    'base z', Math.min(...c.base.map(p => p[2])).toFixed(1), '..', Math.max(...c.base.map(p => p[2])).toFixed(1));
});
// Render the residence view (plan in feet, as _planToFeet does) and dump
// only the cone elements.
const FT = 0.2;
const feetPlan = {};
Object.keys(LIVE_PLAN).forEach(fk => {
  feetPlan[fk] = LIVE_PLAN[fk].rooms.filter(r => r.type !== 'outdoor').map(r => ({
    name: r.name.toLowerCase(), label: r.name.toUpperCase(),
    x: r.x * FT, y: r.y * FT, w: r.w * FT, d: r.h * FT, type: r.type,
  }));
});
const svg = JARVIS3D.renderSVG({ theta: 35, pitch: 30, floor: 'all', lit: {}, spec: {}, plan: feetPlan, elements: {}, garage: [], openings: {}, hideRoof: false, lights: {}, cameraCones: cones });
const coneEls = svg.split(/(?=<[a-z]+ class="iso-cam-cone")/);
console.log('cone SVG elements:', coneEls.length);
// Regression assertion: no far-face point may be pulled in by a ground/
// ceiling plane hit near the apex (the old bug: top edge at z=19, R 21-28).
// Legit points on a plane are the clipped rectangle corners (R ~ range),
// and wall hits have z strictly inside a storey band.
let ok = true;
for (const c of cones) {
  for (const e of c.edges) {
    for (const p of e) {
      const R = Math.hypot(p[0] - c.apex[0], p[1] - c.apex[1]);
      const onPlane = Math.abs(p[2]) < 0.05 || Math.abs(p[2] - 19) < 0.05;
      if (onPlane && R < 100) { ok = false; console.log('FAIL: plane-pulled point', p.map(v => v.toFixed(1)).join(','), 'R', R.toFixed(1)); }
    }
  }
}
console.log(ok ? 'ALL PASS' : 'FAIL');
process.exit(ok ? 0 : 1);
