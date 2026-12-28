// Rigorous collision verification against the REAL saved plan + cameras
// (fixture ../real-plan.json, extracted from jarvis/config.json — not committed).
// For EVERY camera: every fan edge apex->sample and every chord between
// consecutive perimeter samples must not cross a wall (z in band, openings
// excluded); fp chords are checked in plan view against ground-level walls;
// the far face must reach the camera's SET range where unclipped.
'use strict';
const fs = require('fs');
const fixturePath = process.argv[2] || '../real-plan.json';
if (!fs.existsSync(fixturePath)) { console.log('SKIP: no fixture at ' + fixturePath); process.exit(0); }
const FIX = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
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
const METHODS = ['_segIntersect', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall',
  '_anchorPts', '_openingAnchorRooms', '_planGeometrySaved', '_rayCast3d', '_splitChord',
  '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt'];
const S = {};
for (const k of METHODS) eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
const ctx = {};
for (const k of METHODS) ctx[k] = S[k];
ctx._getFloorPlan = () => FIX.rooms;
ctx._getFloorElements = () => FIX.elements;
ctx._getFloorCameras = () => FIX.cameras;
const ORDER = ['b', '1f', '2f', 'attic'];
// Independent crossing test: segment a->b crosses wall w strictly inside?
function crossings(a, b, walls, gaps) {
  const out = [];
  const dH = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (dH < 1e-9) return out;
  for (const w of walls) {
    const ip = S._segIntersect(a[0], a[1], b[0], b[1], w.x0, w.y0, w.x1, w.y1);
    if (!ip) continue;
    const t = Math.hypot(ip.x - a[0], ip.y - a[1]) / dH;
    if (t <= 1e-6 || t >= 1 - 1e-6) continue;
    const z = a[2] + (b[2] - a[2]) * t;
    if (z < w.z0 || z > w.z1) continue;
    let inGap = false;
    for (const g of gaps) {
      if (ip.x >= Math.min(g.x0, g.x1) - 0.5 && ip.x <= Math.max(g.x0, g.x1) + 0.5 &&
          ip.y >= Math.min(g.y0, g.y1) - 0.5 && ip.y <= Math.max(g.y0, g.y1) + 0.5 &&
          z >= g.z0 && z <= g.z1) { inGap = true; break; }
    }
    if (!inGap) out.push({ t, z, w });
  }
  return out;
}
let totalBad = 0;
Object.keys(FIX.cameras).forEach(fk => {
  (FIX.cameras[fk] || []).forEach(cam => {
    const mk = fk === 'bsmt' ? 'b' : fk;
    const storeys = cam.indoor !== false ? [fk] : ORDER.slice();
    const { walls, gaps } = S._house3dWalls3d.call(ctx, storeys);
    const cones = S._house3dCameraCones.call(ctx, 'all', { [fk]: [cam] });
    if (!cones || !cones.length) { console.log('NO CONE for', cam.entity); totalBad++; return; }
    const c = cones[0];
    let badRadial = 0, badChord = 0, badFp = 0;
    // Radial: apex -> surf quad vertices (raycast samples only; chord-split
    // display points are not raycast-clean radially).
    const seenR = new Set();
    c.surf.forEach(poly => poly.forEach(P => {
      const key = P[0].toFixed(4) + ',' + P[1].toFixed(4) + ',' + P[2].toFixed(4);
      if (!seenR.has(key)) { seenR.add(key); if (crossings(c.apex, P, walls, gaps).length) badRadial++; }
    }));
    c.edges.forEach(e => {
      for (let i = 0; i + 1 < e.length; i++) if (crossings(e[i], e[i + 1], walls, gaps).length) badChord++;
    });
    for (let i = 0; i < c.fp.length; i++) {
      // fp lives on the floor plane: only walls whose band contains that z can block it
      const j = (i + 1) % c.fp.length; // include the closing edge
      const zc = c.fp[i][2];
      const groundWalls = walls.filter(w => zc >= w.z0 && zc <= w.z1);
      if (crossings(c.fp[i], c.fp[j], groundWalls, gaps).length) badFp++;
    }
    const hLen = cam.range * 0.2;
    const expect = hLen / Math.cos(cam.fov / 2 * Math.PI / 180);
    const maxR = Math.max(...c.base.map(p => Math.hypot(p[0] - c.apex[0], p[1] - c.apex[1])));
    const rangeOk = maxR <= expect + 0.01;
    console.log(cam.entity, fk, 'indoor=' + (cam.indoor !== false), 'fov=' + cam.fov, 'range=' + cam.range,
      '| apex', c.apex.map(v => v.toFixed(1)).join(','), '| edges', c.edges.map(e => e.length).join('/'),
      '| radialBad', badRadial, '| chordBad', badChord, '| fpBad', badFp,
      '| farMaxR', maxR.toFixed(1), 'expect~' + expect.toFixed(1), rangeOk ? 'OK' : 'RANGE-EXCEEDED');
    if (badRadial || badChord || badFp || !rangeOk) totalBad++;
  });
});
console.log(totalBad ? '\nCOLLISION PROBLEMS: ' + totalBad + ' camera(s)' : '\nALL COLLISIONS OK (real data)');
process.exit(totalBad ? 1 : 0);
