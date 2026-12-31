// Garage bay-door wall selection — extracted from the real jarvis-panel.js.
// Regression (live plan from jarvis/config.json, editor units x0.2 = feet):
// the garage's south edge is y+d=26.8 ft, but detached buildings
// (Holz Schuppen/Gartenhaus) push the global maxy to 53.2 ft, so the old
// miny/maxy heuristic never fired and every bay landed on the north edge.
// The driveway (Einfahrt) starts exactly at the garage's south edge —
// adjacency is checked against caller-supplied outdoor rects (feet), since
// _planToFeet drops outdoor rooms from the model plan.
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

// Live plan (feet): Garage x=-4.6 y=4.2 w=9.0 d=22.6 (south edge 26.8);
// Einfahrt (outdoor) x=-26.6 y=26.8 w=86.6 d=28.6 — its north edge IS the
// garage's south edge. Global extents incl. detached buildings: miny=-12.8,
// maxy=53.2.
const plan = { '1f': [
  { name: 'Garage', x: -4.6, y: 4.2, w: 9.0, d: 22.6, type: 'garage' },
  { name: 'Werkstatt', x: -26.6, y: -12.8, w: 22, d: 39.6, type: 'room' },
] };
// _outdoorRects1f now emits each rect's name, and _garageDoorWall uses it to
// tell a DRIVEWAY (Einfahrt) — which the bays face — from a mere garden/street.
// A rect with a rear-adjacent driveway name steers the door to the rear; a
// nameless or non-driveway rear rect (e.g. a back garden) must NOT, which is the
// garage-doors-on-rear regression this guards.
const OUTS = [
  { name: 'Einfahrt', x: -26.6, y: 26.8, w: 86.6, d: 28.6 },   // driveway (rear-adjacent)
  { name: 'Garten', x: -174.8, y: -26.8, w: 148.2, d: 82.4 },  // garden
  { name: 'Strasse', x: 60, y: -97.6, w: 94, d: 160 },         // street
];
const MINY = -12.8, MAXY = 53.2;

let r = _garageDoorWall(plan, { '1f': [] }, MINY, MAXY, OUTS);
check('no door element: bays on the south (driveway) edge', r && near(r.gy, 26.8, 0.01) && r.side === 'back', JSON.stringify(r));

r = _garageDoorWall(plan, { '1f': [{ type: 'door', kind: 'exterior', wall: 'front', room: 'Garage', w: 10 }] }, MINY, MAXY, OUTS);
check('placed bay door on front wins over driveway rule', r && near(r.gy, 4.2, 0.01) && r.side === 'front', JSON.stringify(r));

r = _garageDoorWall(plan, { '1f': [{ type: 'door', kind: 'exterior', wall: 'back', room: 'Garage', w: 10 }] }, MINY, MAXY, OUTS);
check('placed bay door on back wins', r && near(r.gy, 26.8, 0.01) && r.side === 'back', JSON.stringify(r));

r = _garageDoorWall(plan, { '1f': [{ type: 'door', kind: 'exterior', wall: 'back', room: 'Garage', w: 4 }] }, MINY, MAXY, OUTS);
check('pedestrian-width door (<=5 ft) does not steer; driveway rule applies', r && near(r.gy, 26.8, 0.01) && r.side === 'back', JSON.stringify(r));

r = _garageDoorWall(plan, { '1f': [] }, MINY, MAXY, []);
check('no outdoor rects: falls back to north edge (old behaviour, kept as last resort)', r && near(r.gy, 4.2, 0.01) && r.side === 'front', JSON.stringify(r));

// Sam's reported regression: a BACK YARD bordering the garage's rear wall (not a
// driveway) must NOT drag the bay doors to the rear — they stay on the front.
r = _garageDoorWall(plan, { '1f': [] }, MINY, MAXY, [{ name: 'Garten', x: -26.6, y: 26.8, w: 86.6, d: 28.6 }]);
check('rear garden (not a driveway) does NOT pull doors to the rear', r && near(r.gy, 4.2, 0.01) && r.side === 'front', JSON.stringify(r));

// ---------------------------------------------------------------------------
// Sam's house: garage wing, driveway at the FRONT (the engine's min-y edge),
// backyard at the REAR. Sam reported the main panel drew the doors on the rear
// while the kiosk (which uses the front-first fallback) drew them on the FRONT —
// and the kiosk's front placement is the correct one. These cases prove the
// name-based rule the panel uses ALSO lands on the front for a front-driveway
// house, so both views agree, and that no plausible placement of a front
// driveway (including one large enough to touch more than one wall) drags the
// doors rearward. front = min-y edge (g.y); back = max-y edge (g.y + g.d).
const samPlan = { '1f': [
  { name: 'Garage', x: 0, y: 0, w: 20, d: 22, type: 'garage' },
  { name: 'Living Room', x: 20, y: 0, w: 30, d: 40, type: 'room' },
] };
const SAM_MINY = 0, SAM_MAXY = 40;  // garage front edge (y=0) is the house's front extreme

// Driveway in front of the garage (its far edge meets the garage's front wall);
// backyard behind the garage. Must land on the front.
const samOuts = [
  { name: 'Driveway', x: 0, y: -25, w: 20, d: 25 },   // front: north edge at garage y=0
  { name: 'Backyard', x: 0, y: 22, w: 20, d: 30 },    // rear: north edge at garage y+d=22
];
r = _garageDoorWall(samPlan, { '1f': [] }, SAM_MINY, SAM_MAXY, samOuts);
check("Sam: front driveway + rear backyard -> doors on the FRONT", r && near(r.gy, 0, 0.01) && r.side === 'front', JSON.stringify(r));

// The kiosk path (no outdoor rects -> front-first fallback) must give the SAME
// front wall, so the two views agree for Sam's plan.
r = _garageDoorWall(samPlan, { '1f': [] }, SAM_MINY, SAM_MAXY, []);
check("Sam: kiosk fallback (no outdoor rects) also lands on the FRONT (both views agree)", r && near(r.gy, 0, 0.01) && r.side === 'front', JSON.stringify(r));

// A driveway large enough to border more than one garage wall (its footprint
// touches both the front AND the back edge): the front edge is checked first, so
// it can never be dragged to the rear.
r = _garageDoorWall(samPlan, { '1f': [] }, SAM_MINY, SAM_MAXY, [{ name: 'Driveway', x: 0, y: 0, w: 20, d: 22 }]);
check("Sam: a driveway touching front AND back edges -> FRONT (front wins)", r && near(r.gy, 0, 0.01) && r.side === 'front', JSON.stringify(r));

// Even a rear parking pad that is itself driveway-named cannot win when a front
// driveway is present — the front edge is resolved first.
r = _garageDoorWall(samPlan, { '1f': [] }, SAM_MINY, SAM_MAXY, [
  { name: 'Driveway', x: 0, y: -25, w: 20, d: 25 },
  { name: 'Parking', x: 0, y: 22, w: 20, d: 20 },
]);
check("Sam: front driveway beats a rear parking pad -> FRONT", r && near(r.gy, 0, 0.01) && r.side === 'front', JSON.stringify(r));

// An explicitly placed bay door on the plan is authoritative and wins over any
// adjacency guess, whichever wall the owner drew it on.
r = _garageDoorWall(samPlan, { '1f': [{ type: 'door', kind: 'exterior', wall: 'front', room: 'Garage', w: 10 }] }, SAM_MINY, SAM_MAXY, samOuts);
check("Sam: an explicitly placed front bay door wins over any guess", r && near(r.gy, 0, 0.01) && r.side === 'front', JSON.stringify(r));

console.log(fails ? fails + ' FAILURES' : 'ALL PASS');
process.exit(fails ? 1 : 0);
