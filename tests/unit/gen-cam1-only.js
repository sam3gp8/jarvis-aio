'use strict';
const fs = require('fs');
const panelFile = process.argv[2] || 'custom_components/jarvis/frontend/jarvis-panel.js';
const outFile = process.argv[3] || '/d/kiprojekte/jarvis-aio-f88cc214/sandbox/cam1-only.html';
const theta = Number(process.argv[4] || 35), pitch = Number(process.argv[5] || 30);
const FIX = JSON.parse(fs.readFileSync('../../../real-plan.json', 'utf8'));
const src = fs.readFileSync(panelFile, 'utf8');
const start = src.indexOf('const JARVIS3D = (function () {');
const end = src.indexOf('})();', start);
global.JARVIS3D = eval(src.slice(start, end + 5) + '\n;JARVIS3D;');
function grab(name) {
  const m = new RegExp('^  ' + name + '\\(.*$', 'm').exec(src);
  if (!m) return null;
  const rest = src.slice(m.index);
  const nl = rest.indexOf('\n');
  if (rest.slice(0, nl).trimEnd().endsWith('}')) return rest.slice(0, nl);
  const j = rest.indexOf('\n  }');
  return j < 0 ? null : rest.slice(0, j + 4);
}
const S = {};
for (const k of ['_segIntersect', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall', '_anchorPts', '_openingAnchorRooms', '_planGeometrySaved', '_rayCast3d', '_house3dWalls3d', '_house3dCameraCones', '_camVfov', '_camNearDistFt', '_splitChord']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
if (grab('_splitChord')) eval('S._splitChord = ' + grab('_splitChord').replace(/^  (\w+)\(/, 'function $1(') + ';');
const ctx = {};
for (const k of Object.keys(S)) ctx[k] = S[k];
ctx._getFloorPlan = () => FIX.rooms;
ctx._getFloorElements = () => FIX.elements;
const cam = FIX.cameras['1f'].find(c => c.entity === 'camera.kamera_1');
ctx._getFloorCameras = () => ({ '1f': [cam] });
const cones = S._house3dCameraCones.call(ctx, 'all');
console.log('cam1 apex', cones[0].apex, 'edges', cones[0].edges.map(e => e.length).join('/'), 'fp', cones[0].fp.length, 'base', cones[0].base.length);
const FT = 0.2;
const feetPlan = {};
Object.keys(FIX.rooms).forEach(fk => {
  feetPlan[fk] = (FIX.rooms[fk].rooms || []).filter(r => r.type !== 'outdoor').map(r => ({
    name: (r.name || '').toLowerCase(), label: (r.name || '').toUpperCase(),
    x: r.x * FT, y: r.y * FT, w: r.w * FT, d: r.h * FT, type: r.type,
  }));
});
const svg = global.JARVIS3D.renderSVG({ theta, pitch, floor: 'all', lit: {}, spec: {}, plan: feetPlan, elements: {}, garage: [], openings: {}, hideRoof: false, lights: {}, cameraCones: cones });
fs.writeFileSync(outFile, '<!DOCTYPE html><html><head><meta charset="utf-8"><title>cam1 only</title>' +
  '<style>body{margin:0;background:#04080c;display:flex;align-items:center;justify-content:center;height:100vh}svg{width:98vw;height:auto}</style></head><body>' + svg + '</body></html>');
console.log('wrote', outFile);
