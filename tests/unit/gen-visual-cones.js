// Generate a standalone HTML page rendering the real JARVIS3D house model
// with the real camera cones (live plan), for visual inspection in a browser.
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
const start = src.indexOf('const JARVIS3D = (function () {');
const end = src.indexOf('})();', start);
const jarvis3dSrc = src.slice(start, end + 5);
global.JARVIS3D = eval(jarvis3dSrc + '\n;JARVIS3D;');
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
for (const k of ['_segIntersect', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall', '_anchorPts', '_openingAnchorRooms', '_planGeometrySaved', '_rayCast3d', '_splitChord', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const FIX = JSON.parse(fs.readFileSync('../real-plan.json', 'utf8'));
const LIVE_PLAN = FIX.rooms;
const CAMS = FIX.cameras;
const ctx = {};
for (const k of Object.keys(S)) ctx[k] = S[k];
ctx._getFloorCameras = () => CAMS;
ctx._getFloorPlan = () => LIVE_PLAN;
ctx._getFloorElements = () => FIX.elements;
const cones = S._house3dCameraCones.call(ctx, 'all');
const FT = 0.2;
const feetPlan = {};
Object.keys(LIVE_PLAN).forEach(fk => {
  feetPlan[fk] = LIVE_PLAN[fk].rooms.filter(r => r.type !== 'outdoor').map(r => ({
    name: r.name.toLowerCase(), label: r.name.toUpperCase(),
    x: r.x * FT, y: r.y * FT, w: r.w * FT, d: r.h * FT, type: r.type,
  }));
});
const svg = global.JARVIS3D.renderSVG({ theta: Number(process.argv[2] || 35), pitch: Number(process.argv[3] || 30), floor: 'all', lit: {}, spec: {}, plan: feetPlan, elements: {}, garage: [], openings: {}, hideRoof: false, lights: {}, cameraCones: cones });
const html = '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Camera cones visual check</title>' +
  '<style>body{margin:0;background:#04080c;display:flex;align-items:center;justify-content:center;height:100vh}svg{width:98vw;height:auto}</style></head>' +
  '<body>' + svg + '</body></html>';
fs.writeFileSync('tests/unit/cones-visual.html', html);
console.log('wrote tests/unit/cones-visual.html, cones:', cones && cones.length);
