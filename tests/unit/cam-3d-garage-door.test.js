// Garage bay-door wall selection — extracted from the real jarvis-panel.js.
// Regression: with no door element on the garage room, the old global
// miny/maxy heuristic put every bay on the north edge (outdoor rooms like
// Strasse/Garten/Einfahrt made miny=-90/maxy=60, so the garage never
// "touched" either). The opening belongs on the edge bordering the outdoor
// driveway (Einfahrt starts exactly at the garage's south edge).
// Values below are the real saved plan, converted editor units x0.2 (feet).
// Run: node tests/unit/cam-3d-garage-door.test.js
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
function grab(name) {
  const m = new RegExp('^  function ' + name + '\\(', 'm').exec(src);
  if (!m) throw new Error('method not found: ' + name);
  const rest = src.slice(m.index);
  const j = rest.indexOf('\n  }');
  if (j < 0) throw new Error('method end not found: ' + name);
  return rest.slice(0, j + 4);
}
const _garageDoorWall = eval('(' + grab('_garageDoorWall').trim() + ')');

let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
const near = (a, b, tol) => Math.abs(a - b) <= tol;

// Real plan (feet): Garage x=13.4 y=7.4 w=9.6 d=22.6; Einfahrt (outdoor)
// x=0 y=30 w=76 d=30 — its north edge IS the garage's south edge (y=30).
const plan = { '1f': [
  { name: 'Garage', x: 13.4, y: 7.4, w: 9.6, d: 22.6, type: 'room' },
  { name: 'Einfahrt', x: 0, y: 30, w: 76, d: 30, type: 'outdoor' },
  { name: 'Strasse', x: 76, y: -90, w: 94, d: 160, type: 'outdoor' },
] };
const MINY = -90, MAXY = 60; // global extents incl. outdoor rooms

let r = _garageDoorWall(plan, { '1f': [] }, MINY, MAXY);
check('no door element: bays on the south (driveway) edge', r && near(r.gy, 30, 0.01) && r.side === 'back', JSON.stringify(r));

r = _garageDoorWall(plan, { '1f': [{ type: 'door', kind: 'exterior', wall: 'front', room: 'Garage', w: 10 }] }, MINY, MAXY);
check('placed bay door on front wins over driveway rule', r && near(r.gy, 7.4, 0.01) && r.side === 'front', JSON.stringify(r));

r = _garageDoorWall(plan, { '1f': [{ type: 'door', kind: 'exterior', wall: 'back', room: 'Garage', w: 10 }] }, MINY, MAXY);
check('placed bay door on back wins', r && near(r.gy, 30, 0.01) && r.side === 'back', JSON.stringify(r));

r = _garageDoorWall(plan, { '1f': [{ type: 'door', kind: 'exterior', wall: 'back', room: 'Garage', w: 4 }] }, MINY, MAXY);
check('pedestrian-width door (<=5 ft) does not steer; driveway rule applies', r && near(r.gy, 30, 0.01) && r.side === 'back', JSON.stringify(r));

r = _garageDoorWall({ '1f': [{ name: 'Garage', x: 10, y: -90, w: 9.6, d: 22.6, type: 'room' }] }, { '1f': [] }, MINY, MAXY);
check('no outdoor adjacency: falls back to global miny edge', r && near(r.gy, -90, 0.01) && r.side === 'front', JSON.stringify(r));

r = _garageDoorWall({ '1f': [{ name: 'Garage', x: 10, y: 37.4, w: 9.6, d: 22.6, type: 'room' }] }, { '1f': [] }, MINY, MAXY);
check('no outdoor adjacency: falls back to global maxy edge', r && near(r.gy, 60, 0.01) && r.side === 'back', JSON.stringify(r));

console.log(fails ? fails + ' FAILURES' : 'ALL PASS');
process.exit(fails ? 1 : 0);
