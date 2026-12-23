// Repro harness: does changing a camera (FOV help Apply / FOV slider) stick
// after _rerenderFloorEditor, or does it snap back? Loads the real panel in
// jsdom with a mock hass and drives the real handlers.
'use strict';
const { JSDOM } = require('jsdom');
const fs = require('fs');
const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/', pretendToBeVisual: true });
global.window = dom.window;
global.document = dom.window.document;
global.HTMLElement = dom.window.HTMLElement;
global.customElements = dom.window.customElements;
global.localStorage = dom.window.localStorage;
global.requestAnimationFrame = (cb) => setTimeout(cb, 0);
global.setInterval = setInterval; global.clearInterval = clearInterval;
try { global.navigator = dom.window.navigator; } catch (_) { /* Node 26: read-only global, panel does not need it */ }
// Load the panel (registers the custom element).
eval(fs.readFileSync('custom_components/jarvis/frontend/jarvis-panel.js', 'utf8'));
const el = document.createElement('jarvis-panel');
// Mock hass: no liveData -> _data() falls back to _mockData(); default plan.
el.hass = { states: {}, config: { latitude: 52.52, longitude: 13.405 }, services: {}, callWS: async () => ({}) };
const host = document.createElement('div');
host.appendChild(el); document.body.appendChild(host);
// Seed one camera on the floor BEFORE the first render (the editing copy
// is what the editor renders from).
el._editorFloor = '1f';
el._camsFor('1f').length = 0;
el._camsFor('1f').push({ id: 'c1', x: 100, y: 80, angle: 270, fov: 90, range: 55, entity: '', indoor: true });
// Render just the floor-plan editor into the shadow root (as _rerenderFloorEditor does).
el.shadowRoot.innerHTML = '<div id="fp-editor-wrap">' + el._renderFloorPlanEditor(el._data()) + '</div>';
el._wireFloorPlanControls();
const $ = (sel) => el.shadowRoot.querySelector(sel);
const $$ = (sel) => Array.from(el.shadowRoot.querySelectorAll(sel));
let fails = 0;
function check(label, ok, extra) { console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : '')); if (!ok) fails++; }

check('camera row rendered', !!$('.cam-row'), 'rows=' + $$('.cam-row').length);

// --- Test A: FOV help Apply (lens 3.6mm, sensor 5.6) -> FOV should become 75.
$('.cam-fh-toggle').click();
const lensEl = $('.cam-fh-lens'), applyBtn = $('.cam-fh-apply-lens');
check('FOV help panel opens', !!lensEl && !lensEl.closest('.cam-fovhelp').hidden);
lensEl.value = '3.6';
// dispatch input so the live readout updates (not strictly needed for Apply)
lensEl.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
applyBtn.click();
const cam = el._camsFor('1f')[0];
check('Apply sets cam.fov to 75 (snapped from 75.7)', cam.fov === 75, 'fov=' + cam.fov);
check('Apply records fov_src=lens', cam.fov_src === 'lens', 'src=' + cam.fov_src);
const sliderAfter = $('input[data-cam="fov"]');
check('re-rendered FOV slider shows 75', sliderAfter && sliderAfter.value === '75', 'slider=' + (sliderAfter && sliderAfter.value));

// --- Test B: FOV slider change 90 -> 120 must stick after re-render.
const slider = $('input[data-cam="fov"]');
slider.value = '120';
slider.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
check('slider change sets cam.fov=120', el._camsFor('1f')[0].fov === 120, 'fov=' + el._camsFor('1f')[0].fov);
const slider2 = $('input[data-cam="fov"]');
check('re-rendered FOV slider still shows 120', slider2 && slider2.value === '120', 'slider=' + (slider2 && slider2.value));
check('manual slider edit clears ~est badge', el._camsFor('1f')[0].fov_src === 'manual', 'src=' + el._camsFor('1f')[0].fov_src);

// --- Test C: default button -> 100 + ~est badge.
$('.cam-fh-toggle').click(); // reopen help (it was open; toggle closes -> reopen)
$('.cam-fh-toggle').click();
$('.cam-fh-default').click();
check('default sets cam.fov=100', el._camsFor('1f')[0].fov === 100, 'fov=' + el._camsFor('1f')[0].fov);
check('default records fov_src=default', el._camsFor('1f')[0].fov_src === 'default');
check('~est badge rendered', !!$('.cam-fov-src'));

// --- Test D: drag the camera dot on the plan (edit mode), position must stick.
const svgEl = $('svg#fp-editor-svg');
// Stub SVG geometry: identity transform (plan coords == client coords).
svgEl.getScreenCTM = () => ({ inverse: () => ({}) });
svgEl.createSVGPoint = () => ({ x: 0, y: 0, matrixTransform: function () { return { x: this.x, y: this.y }; } });
el._fpEditMode = true;
const dot = $('.fp-cam-dot');
check('camera dot rendered', !!dot);
const mkMouse = (x, y) => ({ button: 0, clientX: x, clientY: y, preventDefault() {}, stopPropagation() {}, stopImmediatePropagation() {} });
dot.dispatchEvent(new dom.window.MouseEvent('mousedown', { bubbles: true, button: 0, clientX: 100, clientY: 80 }));
svgEl.dispatchEvent(new dom.window.MouseEvent('mousemove', { bubbles: true, clientX: 160, clientY: 130 }));
svgEl.dispatchEvent(new dom.window.MouseEvent('mouseup', { bubbles: true }));
const camD = el._camsFor('1f')[0];
check('drag moves cam to (160,130)', camD.x === 160 && camD.y === 130, 'x=' + camD.x + ' y=' + camD.y);
const dotAfter = $('.fp-cam-dot');
check('re-rendered dot at new position', dotAfter && dotAfter.getAttribute('cx') === '160' && dotAfter.getAttribute('cy') === '130', 'cx=' + (dotAfter && dotAfter.getAttribute('cx')));

// --- Test E2: presets apply immediately (no stale slider), invalid lens is a no-op.
$('.cam-fh-toggle').click(); // open help again
$('.cam-fh-preset[data-mm="6"]').click();
check('preset Tele 6mm applies FOV at once', el._camsFor('1f')[0].fov === 50, 'fov=' + el._camsFor('1f')[0].fov);
check('preset records fov_src=lens + fov_lens', el._camsFor('1f')[0].fov_src === 'lens' && el._camsFor('1f')[0].fov_lens === 6, 'src=' + el._camsFor('1f')[0].fov_src + ' lens=' + el._camsFor('1f')[0].fov_lens);
const lensBad = $('.cam-fh-lens'); lensBad.value = ''; $('.cam-fh-apply-lens').click();
check('invalid lens leaves FOV untouched', el._camsFor('1f')[0].fov === 50, 'fov=' + el._camsFor('1f')[0].fov);

// --- Test E: indoor/outdoor toggle must stick.
$('.cam-io').click();
check('toggle flips cam.indoor to false', el._camsFor('1f')[0].indoor === false, 'indoor=' + el._camsFor('1f')[0].indoor);

// --- Test F: range input change must stick.
const rangeEl = $('input[data-cam="range"]');
rangeEl.value = '30';
rangeEl.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
check('range change stored', el._camsFor('1f')[0].range != null && el._camsFor('1f')[0].range > 0, 'range=' + el._camsFor('1f')[0].range);
const rangeAfter = $('input[data-cam="range"]');
check('re-rendered range input reflects change', rangeAfter && rangeAfter.value !== '55', 'range input=' + (rangeAfter && rangeAfter.value));

console.log(fails ? '\n' + fails + ' FAILURE(S)' : '\nALL PASS');
process.exit(fails ? 1 : 0);