// Occluder ground rims: outdoor cones must outline the buildings whose
// walls/roofs their far samples actually stop at; indoor cones get none.
'use strict';
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'custom_components', 'jarvis', 'frontend', 'jarvis-panel.js'), 'utf8');
const _s = src.indexOf('const JARVIS3D = (function () {');
const _e = src.indexOf('})();', _s);
// The live plan is a European-style house: _houseSpec() overrides FLOOR_Z
// with the EZ heights (see the 'european' branch). Patch the IIFE default so
// the harness apexes / wall bands match the browser exactly.
const _fz = "{ '1f': [0, 9.0], '2f': [10.0, 19.0], 'attic': [20.0, 27.0], 'b': [-8.2, -0.4] }";
const _src = src.slice(_s, _e + 5).replace(/var DEFAULT_FLOOR_Z = \{[^}]*\};/, 'var DEFAULT_FLOOR_Z = ' + _fz + ';');
global.JARVIS3D = eval(_src + '\n;JARVIS3D;');
function grab(name) {
  const m = new RegExp('^  ' + name + '\\(.*$', 'm').exec(src);
  if (!m) throw new Error('method not found: ' + name);
  const rest = src.slice(m.index);
  return rest.slice(0, rest.indexOf('\n  }') + 4);
}
const S = {};
for (const k of ['_segIntersect', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt', '_splitChord', '_planGeometrySaved', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall', '_anchorPts', '_openingAnchorRooms', '_footprintPts']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const LIVE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'fresh-plan.json'), 'utf8'));
const ctx = { ...S, _getFloorPlan: () => LIVE.floor_plan_rooms, _getFloorElements: () => LIVE.floor_plan_elements, _getFloorCameras: () => LIVE.floor_plan_cameras };
const cones = ctx._house3dCameraCones('all');
let fails = 0;
cones.forEach(cv => {
  const cam = Object.values(LIVE.floor_plan_cameras).flat().find(c => Math.abs(c.x * 0.2 - cv.apex[0]) < 0.01 && Math.abs(c.y * 0.2 - cv.apex[1]) < 0.01);
  const indoor = cam ? cam.indoor !== false : true;
  const desc = (cv.occl || []).map(oc => {
    // Identify room by matching pts bbox
    const xs = oc.pts.map(p => p[0]), ys = oc.pts.map(p => p[1]);
    let name = '?';
    outer: for (const fk of Object.keys(LIVE.floor_plan_rooms)) {
      for (const r of LIVE.floor_plan_rooms[fk].rooms || []) {
        if (Math.abs(r.x * 0.2 - Math.min(...xs)) < 0.01 && Math.abs(r.y * 0.2 - Math.min(...ys)) < 0.01 &&
            Math.abs((r.x + r.w) * 0.2 - Math.max(...xs)) < 0.01 && Math.abs((r.y + (r.h || r.d || 0)) * 0.2 - Math.max(...ys)) < 0.01) { name = fk + ':' + r.name; break outer; }
      }
    }
    return name + '[' + oc.edges.join(',') + ']' + (oc.edges.length === oc.pts.length ? ' FULL-FOOTPRINT!' : '');
  });
  console.log('cone', cv.idx, 'indoor=' + indoor, 'occl edges:', desc.join(' '));
  if (indoor && (cv.occl || []).length) { console.log('FAIL: indoor cone has occluder edges'); fails++; }
  for (const oc of cv.occl || []) if (oc.edges.length === oc.pts.length) { console.log('FAIL: full footprint drawn for a room'); fails++; }
});
// Greenhouse (east wall x=-120.4, edge index 1 in _zonePoints order) must be hit by cone 5 (camera at -234,92 angle 171).
const c5 = cones[5];
const gh = (c5.occl || []).find(oc => Math.abs(Math.min(...oc.pts.map(p => p[0])) + 137) < 0.01);
console.log('cone5 greenhouse entry:', gh ? JSON.stringify(gh.edges) : 'MISSING');
if (!gh || !gh.edges.includes(1)) { console.log('FAIL: greenhouse east wall (edge 1) not marked for cone 5'); fails++; }
// Gartenhaus: only the south wall (edge 0) peeks out west of the Holz
// Schuppen; the east wall (edge 1) is plan-view-hidden behind it.
const garten = (c5.occl || []).find(oc => Math.abs(Math.min(...oc.pts.map(p => p[0])) + 166.8) < 0.01);
console.log('cone5 gartenhaus entry:', garten ? JSON.stringify(garten.edges) : 'MISSING');
if (!garten || !garten.edges.includes(0) || garten.edges.includes(1)) { console.log('FAIL: gartenhaus must be edge 0 only'); fails++; }
console.log(fails ? 'OCCL FAIL' : 'OCCL OK');
process.exit(fails ? 1 : 0);
