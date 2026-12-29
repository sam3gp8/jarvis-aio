'use strict';
// Garage bay doors must land on the wall of the PLACED garage door element,
// not the footprint-extremes heuristic (which always fell back to g.y when
// the garage didn't touch miny/maxy — opposite side from the 2D placement).
const fs = require('fs'), path = require('path');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'custom_components', 'jarvis', 'frontend', 'jarvis-panel.js'), 'utf8');
const _s = src.indexOf('const JARVIS3D = (function () {');
const _e = src.indexOf('})();', _s);
const _fz = "{ '1f': [0, 9.0], '2f': [10.0, 19.0], 'attic': [20.0, 27.0], 'b': [-8.2, -0.4] }";
const _src = src.slice(_s, _e + 5).replace(/var DEFAULT_FLOOR_Z = \{[^}]*\};/, 'var DEFAULT_FLOOR_Z = ' + _fz + ';');
global.JARVIS3D = eval(_src + '\n;JARVIS3D;');
function grab(name) {
  const m = new RegExp('^  ' + name + '\\(.*$', 'm').exec(src);
  if (!m) throw new Error('not found: ' + name);
  const rest = src.slice(m.index);
  return rest.slice(0, rest.indexOf('\n  }') + 4);
}
const ctx = {};
for (const k of ['_planToFeet', '_snapMap', '_snapFeet', '_elementsToFeet', '_openingAnchorRooms', '_anchorPts', '_zonePoints', '_polyWinding', '_edgeNormal', '_wallFromNormal', '_edgeForWall']) {
  eval('ctx.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
const LIVE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'fresh-plan.json'), 'utf8'));
const plan = ctx._planToFeet(LIVE.floor_plan_rooms);
const els = ctx._elementsToFeet(LIVE.floor_plan_elements, LIVE.floor_plan_rooms);
const g = (plan['1f'] || []).find(r => /garage/i.test(r.name));
const built = JARVIS3D.build({ floor: 'all', spec: {}, plan, elements: els, garage: [] });
const gdoors = built.faces.filter(f => (f.cls || '').includes('gdoor'));
let fails = 0;
console.log('garage feet:', JSON.stringify(g));
console.log('gdoor faces:', JSON.stringify(gdoors.map(f => f.p)));
// Placed element is wall "back" / edge 2 -> bays must sit on y + d (26.8), NOT g.y (4.2).
if (!gdoors.length) { console.log('FAIL: no gdoor faces'); fails++; }
else if (!gdoors.every(f => Math.abs(f.p[0][1] - (g.y + g.d)) < 0.2)) { console.log('FAIL: bay doors not on the placed edge (y+d)'); fails++; }
console.log(fails ? 'GARAGE-DOOR FAIL' : 'GARAGE-DOOR OK');
process.exit(fails ? 1 : 0);
