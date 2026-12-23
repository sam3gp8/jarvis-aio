// Camera FOV fallback math — tested against the REAL functions in
// custom_components/jarvis/frontend/jarvis-panel.js (extracted by name).
// Run: node tests/unit/cam-fov.test.js
'use strict';
const fs = require('fs');
const src = fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8');
function grab(name) {
  const i = src.indexOf('  ' + name + '(');
  if (i < 0) throw new Error('method not found: ' + name);
  const j = src.indexOf('\n  }', i);
  if (j < 0) throw new Error('method end not found: ' + name);
  return src.slice(i, j + 4);
}
const S = {};
for (const k of ['_camFovFromLens', '_camFovDiagToHorizontal']) {
  eval('S.' + k + ' = ' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ';');
}
let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}
const near = (a, b, tol) => Math.abs(a - b) <= tol;

// Lens -> horizontal FOV (hfov = 2*atan(sensorWidth / (2*focal)))
check('2.8mm on 1/2.8" (5.6mm) = 90 deg', near(S._camFovFromLens(2.8, 5.6), 90, 0.01), S._camFovFromLens(2.8, 5.6));
check('3.6mm on 5.6mm ~ 75.7 deg', near(S._camFovFromLens(3.6, 5.6), 75.74, 0.05), S._camFovFromLens(3.6, 5.6));
check('6mm on 5.6mm ~ 50.1 deg', near(S._camFovFromLens(6, 5.6), 50.06, 0.05), S._camFovFromLens(6, 5.6));
check('2.8mm on 1/3" (4.8mm) ~ 81.2 deg', near(S._camFovFromLens(2.8, 4.8), 81.20, 0.05), S._camFovFromLens(2.8, 4.8));
check('shorter focal = wider FOV', S._camFovFromLens(2.8, 5.6) > S._camFovFromLens(3.6, 5.6) && S._camFovFromLens(3.6, 5.6) > S._camFovFromLens(6, 5.6));
check('wider sensor = wider FOV', S._camFovFromLens(3.6, 5.6) > S._camFovFromLens(3.6, 4.8));
check('invalid lens -> null', S._camFovFromLens(0, 5.6) === null && S._camFovFromLens(2.8, 0) === null && S._camFovFromLens(NaN, 5.6) === null);

// Diagonal -> horizontal (manuals often quote diagonal; cone needs horizontal)
check('110 deg diag 16:9 -> ~102.5 deg horizontal', near(S._camFovDiagToHorizontal(110, 16, 9), 102.5, 0.1), S._camFovDiagToHorizontal(110, 16, 9));
check('110 deg diag 4:3 -> ~97.6 deg horizontal', near(S._camFovDiagToHorizontal(110, 4, 3), 97.6, 0.1), S._camFovDiagToHorizontal(110, 4, 3));
check('90 deg diag 16:9 -> ~82.1 deg horizontal', near(S._camFovDiagToHorizontal(90, 16, 9), 82.15, 0.1), S._camFovDiagToHorizontal(90, 16, 9));
check('horizontal < diagonal always', S._camFovDiagToHorizontal(110, 16, 9) < 110 && S._camFovDiagToHorizontal(110, 4, 3) < 110);
check('16:9 horizontal > 4:3 horizontal (same diagonal)', S._camFovDiagToHorizontal(110, 16, 9) > S._camFovDiagToHorizontal(110, 4, 3));
check('invalid diagonal -> null', S._camFovDiagToHorizontal(0, 16, 9) === null && S._camFovDiagToHorizontal(180, 16, 9) === null && S._camFovDiagToHorizontal(110, 0, 9) === null);

// Square sensor: the diagonal is still wider than the horizontal
// (h = 2*atan(tan(D/2)/sqrt(2)) for aspect 1:1).
check('square sensor: 100 deg diag -> ~80.3 deg horizontal', near(S._camFovDiagToHorizontal(100, 1, 1), 80.26, 0.05), S._camFovDiagToHorizontal(100, 1, 1));
check('square sensor: horizontal < diagonal', S._camFovDiagToHorizontal(100, 1, 1) < 100);

console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);