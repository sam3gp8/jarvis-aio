// End-to-end garage-door render check with the LIVE saved plan
// (jarvis/config.json, editor units x0.2 = feet, outdoor rooms filtered
// exactly like _planToFeet; outdoor rects passed via opts.outdoorRects).
// Asserts the bay doors (cls 'gdoor') land on the SOUTH edge of the garage
// (y+d = 26.8 ft, facing the Einfahrt driveway), not the north edge.
// Run: node tests/unit/cam-3d-garage-render.test.js
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
const start = src.indexOf('const JARVIS3D = (function () {');
const end = src.indexOf('return { build: build, renderSVG: renderSVG, fixedBox: fixedBox, project: project, planZ: _planZ', start);
if (start < 0 || end < 0) throw new Error('JARVIS3D IIFE not found');
const closeIdx = src.indexOf('\n})();', end);
if (closeIdx < 0) throw new Error('JARVIS3D IIFE close not found');
const iife = src.slice(start + 'const JARVIS3D = '.length, closeIdx + 2); // include the closing '}'
const JARVIS3D = eval(iife + ')()'); // iife starts with '(function ...' — close the paren, then call

// Live plan, editor units (from jarvis/config.json), converted exactly like
// _planToFeet: outdoor rooms dropped, d = h * 0.2.
const FT = 0.2;
function toFeet(rooms) {
  return rooms.filter(r => r.type !== 'outdoor').map(r => ({
    name: (r.name || '').toLowerCase(), label: (r.name || '').toUpperCase(),
    x: r.x * FT, y: r.y * FT, w: r.w * FT, d: r.h * FT,
    type: r.type, roof: r.roof, ridge_axis: r.ridge_axis,
  }));
}
function outdoorRects(rooms) {
  // Mirror _outdoorRects1f exactly: it emits each rect's `name`, which
  // _garageDoorWall needs to tell the Einfahrt driveway from a mere garden.
  return rooms.filter(r => r.type === 'outdoor')
    .map(r => ({ x: r.x * FT, y: r.y * FT, w: r.w * FT, d: r.h * FT, name: r.name || '' }));
}
const raw1f = [
  { name: 'Küche', x: 145, y: -16, w: 83, h: 86, type: 'room' },
  { name: 'Wohnzimmer', x: 120, y: 70, w: 108, h: 64, type: 'room' },
  { name: 'Mamas Zimmer', x: 22, y: 70, w: 98, h: 64, type: 'room' },
  { name: 'Flur', x: 22, y: -16, w: 123, h: 86, type: 'room' },
  { name: 'Bad', x: 22, y: -16, w: 100, h: 37, type: 'bath' },
  { name: 'Kladovka', x: 22, y: 21, w: 50, h: 26, type: 'room' },
  { name: 'Haupteingang', x: 90, y: -52, w: 79, h: 36, type: 'room' },
  { name: 'Garten', x: -874, y: -134, w: 741, h: 412, type: 'outdoor' },
  { name: 'Einfahrt', x: -133, y: 134, w: 433, h: 143, type: 'outdoor' },
  { name: 'Vorgarten', x: -133, y: -139, w: 434, h: 273, type: 'outdoor' },
  { name: 'Strasse', x: 300, y: -488, w: 470, h: 800, type: 'outdoor' },
  { name: 'Werkstatt', x: -133, y: -64, w: 110, h: 198, type: 'room' },
  { name: 'Kellertreppe', x: 94, y: 21, w: 28, h: 49, type: 'room' },
  { name: 'Gewächshaus', x: -685, y: -44, w: 83, h: 130, type: 'room' },
  { name: 'Holz Schuppen', x: -631, y: 168, w: 326, h: 98, type: 'room' },
  { name: 'Gartenhaus', x: -834, y: 182, w: 164, h: 84, type: 'room' },
  { name: 'Garage', x: -23, y: 21, w: 45, h: 113, type: 'garage' },
];
const plan = {
  '1f': toFeet(raw1f),
  '2f': toFeet([
    { name: 'Saschas Zimmer', x: 145, y: -16, w: 83, h: 86, type: 'room' },
    { name: 'Edis Zimmer', x: 175, y: 70, w: 53, h: 64, type: 'room' },
    { name: 'Mitte', x: 120, y: 70, w: 55, h: 64, type: 'room' },
    { name: 'Sascha Alt', x: 22, y: 70, w: 98, h: 64, type: 'room' },
    { name: 'Putins Zimmer', x: 22, y: -16, w: 87, h: 86, type: 'room' },
    { name: 'Bad Oben', x: 90, y: -52, w: 79, h: 36, type: 'bath' },
    { name: 'Flur Oben', x: 109, y: -16, w: 36, h: 86, type: 'room' },
    { name: 'Treppe', x: 109, y: -3, w: 19, h: 73, type: 'stairs' },
    { name: 'Werkstadt Dachboden', x: -133, y: -64, w: 110, h: 198, type: 'room' },
  ]),
  bsmt: toFeet([
    { name: 'Basement', x: 100, y: -16, w: 128, h: 150, type: 'room' },
    { name: 'Stairs', x: 101, y: -16, w: 28, h: 76, type: 'stairs' },
    { name: 'Keller Küche', x: 162, y: -16, w: 66, h: 83, type: 'room' },
    { name: 'Weinkeller', x: 197, y: 67, w: 31, h: 67, type: 'room' },
  ]),
};
const built = JARVIS3D.build({ floor: 'all', plan, elements: { '1f': [] }, garage: {}, outdoorRects: outdoorRects(raw1f) });
const doors = built.faces.filter(f => f.cls && f.cls.indexOf('gdoor') >= 0);
let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
check('garage bay doors are drawn', doors.length > 0, doors.length + ' faces');
const ys = doors.map(f => f.p[0][1]);
check('all bay doors on the SOUTH edge (y ~ 26.86, not north y ~ 4.14)',
  ys.length > 0 && ys.every(y => Math.abs(y - 26.86) < 0.5), 'ys=' + [...new Set(ys.map(y => +y.toFixed(2)))].join(','));
console.log(fails ? fails + ' FAILURES' : 'ALL PASS');
process.exit(fails ? 1 : 0);
