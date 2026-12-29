// Occluder ground rims: outdoor cones must outline the buildings whose
// walls/roofs their far samples actually stop at; indoor cones get none.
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
  return rest.slice(0, rest.indexOf('\n  }') + 4);
}
const S = {};
for (const k of ['_segIntersect', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt', '_splitChord', '_planGeometrySaved', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall', '_anchorPts', '_openingAnchorRooms', '_footprintPts']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const LIVE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'fresh-plan.json'), 'utf8'));
const ctx = { ...S, _getFloorPlan: () => LIVE.floor_plan_rooms, _getFloorElements: () => LIVE.floor_plan_elements, _getFloorCameras: () => LIVE.floor_plan_cameras };
const cones = ctx._house3dCameraCones('all');
let fails = 0, sawOutdoorHit = false;
cones.forEach(cv => {
  const cam = Object.values(LIVE.floor_plan_cameras).flat().find(c => Math.abs(c.x * 0.2 - cv.apex[0]) < 0.01 && Math.abs(c.y * 0.2 - cv.apex[1]) < 0.01);
  const indoor = cam ? cam.indoor !== false : true;
  console.log('cone', cv.idx, 'indoor=' + indoor, 'occl outlines:', (cv.occl || []).length);
  if (indoor && (cv.occl || []).length) { console.log('FAIL: indoor cone has occluder outlines'); fails++; }
  // Outdoor cones may legitimately have 0 (clear view); but at least one
  // outdoor cone in this plan must outline buildings it actually stops at.
  if (!indoor && (cv.occl || []).length) sawOutdoorHit = true;
});
if (!sawOutdoorHit) { console.log('FAIL: no outdoor cone outlined any occluder'); fails++; }
console.log(fails ? 'OCCL FAIL' : 'OCCL OK');
process.exit(fails ? 1 : 0);
