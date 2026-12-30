// End-to-end garage-door render check with the REAL saved plan (editor
// units x0.2 = feet, outdoor rooms filtered exactly like _planToFeet).
// Asserts the bay doors (cls 'gdoor') land on the SOUTH edge of the garage
// (y+d = 30.0 ft, facing the Einfahrt driveway), not the north edge.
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

// Real plan, editor units (from HA config floor_plan_rooms), converted
// exactly like _planToFeet: outdoor rooms dropped, d = h * 0.2.
const FT = 0.2;
function toFeet(rooms) {
  return rooms.filter(r => r.type !== 'outdoor').map(r => ({
    name: (r.name || '').toLowerCase(), label: (r.name || '').toUpperCase(),
    x: r.x * FT, y: r.y * FT, w: r.w * FT, d: r.h * FT,
    type: r.type, roof: r.roof, ridge_axis: r.ridge_axis,
  }));
}
const plan = {
  '1f': toFeet([
    { name: 'Garage', x: 67, y: 37, w: 48, h: 113, type: 'room' },
    { name: 'Küche', x: 238, y: 0, w: 62, h: 86, type: 'room' },
    { name: 'Wohnzimmer', x: 213, y: 86, w: 87, h: 64, type: 'room' },
    { name: 'Mamas Zimmer', x: 115, y: 86, w: 98, h: 64, type: 'room' },
    { name: 'Flur', x: 115, y: 0, w: 123, h: 86, type: 'room' },
    { name: 'Bad', x: 115, y: 0, w: 100, h: 37, type: 'bath' },
    { name: 'Kladovka', x: 115, y: 37, w: 43, h: 26, type: 'room' },
    { name: 'Haupteingang', x: 201, y: -31, w: 60, h: 31, type: 'room' },
    { name: 'Werkstadt', x: 0, y: -32, w: 67, h: 182, type: 'room' },
  ]),
  '2f': toFeet([
    { name: 'Saschas Zimmer', x: 238, y: 0, w: 62, h: 86, type: 'room' },
    { name: 'Edis Zimmer', x: 257, y: 86, w: 43, h: 64, type: 'room' },
    { name: 'Mitte', x: 202, y: 86, w: 55, h: 64, type: 'room' },
    { name: 'Sascha Alt', x: 115, y: 86, w: 87, h: 64, type: 'room' },
    { name: 'Putins Zimmer', x: 115, y: 0, w: 87, h: 86, type: 'room' },
    { name: 'Bad Oben', x: 201, y: -32, w: 60, h: 32, type: 'bath' },
    { name: 'Flur Oben', x: 202, y: 0, w: 36, h: 86, type: 'room' },
    { name: 'Treppe', x: 202, y: 13, w: 19, h: 73, type: 'stairs' },
    { name: 'Werkstadt Dachboden', x: -1, y: -32, w: 68, h: 182, type: 'room' },
  ]),
  bsmt: toFeet([
    { name: 'Basement', x: 172, y: 0, w: 128, h: 151, type: 'room' },
    { name: 'Stairs', x: 175, y: 2, w: 29, h: 49, type: 'stairs' },
    { name: 'Keller Küche', x: 231, y: 2, w: 66, h: 83, type: 'room' },
    { name: 'Weinkeller', x: 267, y: 87, w: 31, h: 62, type: 'room' },
  ]),
};
const built = JARVIS3D.build({ floor: 'all', plan, elements: { '1f': [] }, garage: {} });
const doors = built.faces.filter(f => f.cls && f.cls.indexOf('gdoor') >= 0);
let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
check('garage bay doors are drawn', doors.length > 0, doors.length + ' faces');
const ys = doors.map(f => f.p[0][1]);
check('all bay doors on the SOUTH edge (y ~ 30.2, not north y ~ 7.4)',
  ys.length > 0 && ys.every(y => Math.abs(y - 30.2) < 0.5), 'ys=' + [...new Set(ys.map(y => +y.toFixed(2)))].join(','));
console.log(fails ? fails + ' FAILURES' : 'ALL PASS');
process.exit(fails ? 1 : 0);
