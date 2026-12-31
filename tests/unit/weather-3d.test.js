#!/usr/bin/env node
/**
 * Unit & DOM lifecycle tests for JARVISWeather3D (clean-room Tier 1 3D weather overlay).
 *
 * Run:
 *   NODE_PATH=/tmp/jsdomtest/node_modules node tests/unit/weather-3d.test.js
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const repoRoot = path.resolve(__dirname, '..', '..');
const panelPath = path.join(repoRoot, 'custom_components', 'jarvis', 'frontend', 'jarvis-panel.js');
const panelSrc = fs.readFileSync(panelPath, 'utf8');

const dom = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://homeassistant.local:8123/jarvis',
  pretendToBeVisual: true,
});
const { window } = dom;
global.window = window;
global.document = window.document;
global.HTMLElement = window.HTMLElement;
global.customElements = window.customElements;
global.CustomEvent = window.CustomEvent;
global.Event = window.Event;
global.Node = window.Node;

window.eval(panelSrc);

let passed = 0;
let failed = 0;

function check(label, cond, detail) {
  if (cond) {
    passed++;
    console.log('PASS  ' + label);
  } else {
    failed++;
    console.error('FAIL  ' + label + (detail !== undefined ? '  [' + JSON.stringify(detail) + ']' : ''));
  }
}

const near = (a, b, tol) => typeof a === 'number' && Math.abs(a - b) <= tol;

const WX = window.JARVISWeather3D;
check('window.JARVISWeather3D is exposed', !!(WX && typeof WX === 'object'), typeof WX);
if (!WX) {
  console.error('\nABORT: JARVISWeather3D missing');
  process.exit(1);
}

// ── Slice 1: extractWeatherSample ───────────────────────────────────────────
check('exposes extractWeatherSample', typeof WX.extractWeatherSample === 'function');

{
  // Empty states -> unavailable, quiet defaults
  const empty = WX.extractWeatherSample({});
  check('empty states -> available=false', empty.available === false, empty);
  check('empty states -> condition=none, precipKind=none, zero intensities',
    empty.condition === 'none' && empty.precipKind === 'none' && empty.precipIntensity === 0 &&
    empty.lightningIntensity === 0 && empty.fogDensity === 0, empty);

  // Entity discovery priority: weather.home > weather.forecast_home > first weather.*
  const pri1 = WX.extractWeatherSample({
    'weather.alpha': { state: 'cloudy', attributes: {} },
    'weather.forecast_home': { state: 'rainy', attributes: {} },
    'weather.home': { state: 'sunny', attributes: {} },
  });
  check('prefers weather.home over forecast_home and others', pri1.entityId === 'weather.home' && pri1.condition === 'sunny', pri1);

  const pri2 = WX.extractWeatherSample({
    'weather.alpha': { state: 'cloudy', attributes: {} },
    'weather.forecast_home': { state: 'rainy', attributes: {} },
  });
  check('falls back to weather.forecast_home when weather.home absent', pri2.entityId === 'weather.forecast_home' && pri2.condition === 'rainy', pri2);

  const pri3 = WX.extractWeatherSample({
    'weather.home': { state: 'unavailable', attributes: {} },
    'weather.local_station': { state: 'snowy', attributes: {} },
  });
  check('skips unavailable weather.home and uses available weather.*', pri3.entityId === 'weather.local_station' && pri3.condition === 'snowy', pri3);

  const override = WX.extractWeatherSample({
    'weather.home': { state: 'sunny', attributes: {} },
    'weather.roof_station': { state: 'pouring', attributes: {} },
  }, { weatherEntity: 'weather.roof_station' });
  check('honors opts.weatherEntity override', override.entityId === 'weather.roof_station' && override.condition === 'pouring', override);

  // Wind unit conversions
  const wMph = WX.extractWeatherSample({
    'weather.home': { state: 'windy', attributes: { wind_speed: 20, wind_speed_unit: 'mph', wind_bearing: 245 } },
  });
  check('converts mph wind_speed to km/h', near(wMph.windSpeedKmh, 32.19, 0.2) && wMph.windBearingDeg === 245, wMph);

  const wMs = WX.extractWeatherSample({
    'weather.home': { state: 'windy', attributes: { wind_speed: 10, wind_speed_unit: 'm/s' } },
  });
  check('converts m/s wind_speed to km/h', near(wMs.windSpeedKmh, 36, 0.1), wMs);

  const wKn = WX.extractWeatherSample({
    'weather.home': { state: 'windy', attributes: { wind_speed: 10, wind_speed_unit: 'kn' } },
  });
  check('converts knots wind_speed to km/h', near(wKn.windSpeedKmh, 18.52, 0.1), wKn);

  // Numeric cloud_coverage & precipitation vs condition fallbacks
  const pcFallback = WX.extractWeatherSample({
    'weather.home': { state: 'partlycloudy', attributes: {} },
  });
  check('partlycloudy fallback cloudPct in 30..65', pcFallback.cloudPct >= 30 && pcFallback.cloudPct <= 65, pcFallback.cloudPct);

  const pcNumeric = WX.extractWeatherSample({
    'weather.home': { state: 'partlycloudy', attributes: { cloud_coverage: 82 } },
  });
  check('numeric cloud_coverage overrides fallback', pcNumeric.cloudPct === 82, pcNumeric.cloudPct);

  const rainLight = WX.extractWeatherSample({
    'weather.home': { state: 'rainy', attributes: { precipitation: 1.0, precipitation_unit: 'mm' } },
  });
  const rainHeavy = WX.extractWeatherSample({
    'weather.home': { state: 'rainy', attributes: { precipitation: 0.4, precipitation_unit: 'in' } },
  });
  const rainZeroAttr = WX.extractWeatherSample({
    'weather.home': { state: 'rainy', attributes: { precipitation: 0, precipitation_unit: 'mm' } },
  });
  const pouring = WX.extractWeatherSample({
    'weather.home': { state: 'pouring', attributes: {} },
  });
  check('precipitation converts in -> mm and scales monotonically', rainHeavy.precipIntensity > rainLight.precipIntensity, { light: rainLight.precipIntensity, heavy: rainHeavy.precipIntensity });
  check('explicit rainy state keeps non-zero rain floor even if precip attr is 0', rainZeroAttr.precipKind === 'rain' && rainZeroAttr.precipIntensity > 0, rainZeroAttr);
  check('pouring has heavier intensity than default rainy', pouring.precipIntensity > rainLight.precipIntensity, { pouring: pouring.precipIntensity, light: rainLight.precipIntensity });

  // Sleet, snow, hail, fog, lightning
  const snow = WX.extractWeatherSample({ 'weather.home': { state: 'snowy', attributes: {} } });
  const sleet = WX.extractWeatherSample({ 'weather.home': { state: 'snowy-rainy', attributes: {} } });
  const hail = WX.extractWeatherSample({ 'weather.home': { state: 'hail', attributes: {} } });
  const storm = WX.extractWeatherSample({ 'weather.home': { state: 'lightning-rainy', attributes: {} } });
  const dryStorm = WX.extractWeatherSample({ 'weather.home': { state: 'lightning', attributes: {} } });
  const fog = WX.extractWeatherSample({ 'weather.home': { state: 'fog', attributes: {} } });
  check('snowy -> precipKind=snow', snow.precipKind === 'snow' && snow.precipIntensity > 0, snow);
  check('snowy-rainy -> precipKind=sleet', sleet.precipKind === 'sleet' && sleet.precipIntensity > 0, sleet);
  check('hail -> precipKind=hail', hail.precipKind === 'hail' && hail.precipIntensity > 0, hail);
  check('lightning-rainy -> rain + high lightning', storm.precipKind === 'rain' && storm.lightningIntensity >= 0.8, storm);
  check('lightning -> dry storm (no rain) + lightning', dryStorm.precipKind === 'none' && dryStorm.lightningIntensity >= 0.5, dryStorm);
  check('fog -> high fogDensity', fog.fogDensity >= 0.7, fog);

  // sun.sun integration
  const daySun = WX.extractWeatherSample({
    'weather.home': { state: 'sunny', attributes: {} },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 42.5, azimuth: 185 } },
  });
  check('reads sun.sun elevation and azimuth (day)', !daySun.isNight && near(daySun.sunElevationDeg, 42.5, 0.01) && near(daySun.sunAzimuthDeg, 185, 0.01), daySun);

  const nightSun = WX.extractWeatherSample({
    'weather.home': { state: 'cloudy', attributes: {} },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -11, azimuth: 310 } },
  });
  check('reads sun.sun below_horizon -> isNight=true', nightSun.isNight === true && near(nightSun.sunElevationDeg, -11, 0.01), nightSun);

  const clearNightNoSun = WX.extractWeatherSample({
    'weather.home': { state: 'clear-night', attributes: {} },
  });
  check('clear-night without sun.sun -> isNight=true, negative elevation', clearNightNoSun.isNight === true && clearNightNoSun.sunElevationDeg < 0, clearNightNoSun);

  // Signature stability
  const sA = WX.extractWeatherSample({
    'weather.home': { state: 'rainy', attributes: { cloud_coverage: 70, wind_speed: 12 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 25, azimuth: 140 } },
  });
  const sB = WX.extractWeatherSample({
    'weather.home': { state: 'rainy', attributes: { cloud_coverage: 70, wind_speed: 12 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 25, azimuth: 140 } },
  });
  const sC = WX.extractWeatherSample({
    'weather.home': { state: 'snowy', attributes: { cloud_coverage: 70, wind_speed: 12 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 25, azimuth: 140 } },
  });
  check('sig is deterministic and changes on weather change', typeof sA.sig === 'string' && sA.sig.length > 0 && sA.sig === sB.sig && sA.sig !== sC.sig, { sA: sA.sig, sC: sC.sig });
}

// ── Slice 2: computeAtmosphere ──────────────────────────────────────────────
check('exposes computeAtmosphere', typeof WX.computeAtmosphere === 'function');
if (typeof WX.computeAtmosphere === 'function') {
  const unavail = WX.computeAtmosphere(WX.extractWeatherSample({}));
  check('unavailable sample yields zeroed atmosphere and inactive animation',
    unavail.sunGlow === 0 && unavail.cloudCover === 0 && unavail.rain === 0 &&
    unavail.snow === 0 && unavail.hail === 0 && unavail.lightning === 0 &&
    unavail.fogVeil === 0 && unavail.starField === 0 && unavail.hasActiveAnimation === false, unavail);

  const midday = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 48, azimuth: 165 } },
  }), { thetaDeg: 35 });
  check('sunny midday -> strong sunGlow, sunShafts, zero precip, inactive rAF',
    midday.sunGlow >= 0.75 && midday.sunShafts >= 0.4 && midday.cloudCover === 0 &&
    midday.rain === 0 && midday.snow === 0 && midday.starField === 0 && midday.hasActiveAnimation === false, midday);

  const golden = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 5, azimuth: 255 } },
  }), { thetaDeg: 35 });
  check('low sun attenuates sunGlow and drops closer to horizon (larger sunYNorm)',
    golden.sunGlow > 0 && golden.sunGlow < midday.sunGlow && golden.sunYNorm > midday.sunYNorm, { golden, midday });

  const clearNight = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'clear-night', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -15, azimuth: 320 } },
  }));
  check('clear night -> zero sunGlow, bright starField, inactive rAF',
    clearNight.sunGlow === 0 && clearNight.sunShafts === 0 && clearNight.starField >= 0.7 && clearNight.hasActiveAnimation === false, clearNight);

  const cloudyNight = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'cloudy', attributes: { cloud_coverage: 92 } },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -18, azimuth: 10 } },
  }));
  check('overcast night hides stars and raises cloudCover',
    cloudyNight.starField < 0.15 && cloudyNight.cloudCover > 0.6, cloudyNight);

  const overcastDay = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'cloudy', attributes: { cloud_coverage: 90 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 35, azimuth: 180 } },
  }));
  check('overcast day dims sunGlow and enables cloudCover + cloudDrift',
    overcastDay.sunGlow < 0.1 && overcastDay.cloudCover > 0.6 && overcastDay.cloudDrift > 0.5 && overcastDay.hasActiveAnimation === false, overcastDay);

  const rainy = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'rainy', attributes: {} },
  }));
  const pouring = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'pouring', attributes: {} },
  }));
  check('rainy/pouring enable rain, wetSheen, stormVeil, active rAF, and pouring > rainy',
    rainy.rain > 0 && pouring.rain > rainy.rain && rainy.wetSheen > 0 &&
    rainy.stormVeil > 0 && rainy.hasActiveAnimation === true, { rainy, pouring });

  const snowy = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'snowy', attributes: {} },
  }));
  check('snowy enables snow only + active rAF',
    snowy.snow > 0 && snowy.rain === 0 && snowy.hail === 0 && snowy.hasActiveAnimation === true, snowy);

  const sleet = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'snowy-rainy', attributes: {} },
  }));
  check('sleet enables both rain and snow simultaneously',
    sleet.rain > 0 && sleet.snow > 0 && sleet.hasActiveAnimation === true, sleet);

  const hail = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'hail', attributes: {} },
  }));
  check('hail enables hail pellets + lightning + active rAF',
    hail.hail > 0 && hail.lightning > 0 && hail.hasActiveAnimation === true, hail);

  const storm = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'lightning-rainy', attributes: {} },
  }));
  check('lightning-rainy enables rain + lightning + stormVeil + active rAF',
    storm.lightning >= 0.8 && storm.rain > 0.5 && storm.stormVeil > 0.5 && storm.hasActiveAnimation === true, storm);

  const fog = WX.computeAtmosphere(WX.extractWeatherSample({
    'weather.home': { state: 'fog', attributes: {} },
  }));
  check('fog enables dense fogVeil and suppresses sunGlow',
    fog.fogVeil >= 0.7 && fog.sunGlow < 0.25, fog);

  // Camera-relative sun & wind rotation
  const sunSmp = WX.extractWeatherSample({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 0, wind_speed: 30, wind_bearing: 90 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 30, azimuth: 120 } },
  });
  const at0 = WX.computeAtmosphere(sunSmp, { thetaDeg: 0 });
  const at90 = WX.computeAtmosphere(sunSmp, { thetaDeg: 90 });
  const at180 = WX.computeAtmosphere(sunSmp, { thetaDeg: 180 });
  check('camera theta shifts sunXNorm within [0.12, 0.88]',
    at0.sunXNorm >= 0.12 && at0.sunXNorm <= 0.88 && at90.sunXNorm >= 0.12 && at90.sunXNorm <= 0.88 &&
    Math.abs(at0.sunXNorm - at90.sunXNorm) > 0.05, { at0: at0.sunXNorm, at90: at90.sunXNorm });
  check('camera theta rotates windPxPerSec horizontally when wind_bearing is known',
    Math.sign(at0.windPxPerSec) !== 0 && Math.sign(at0.windPxPerSec) === -Math.sign(at180.windPxPerSec),
    { at0: at0.windPxPerSec, at180: at180.windPxPerSec });
}

// ── Slice 3: styles + createStageController lifecycle ───────────────────────
check('exposes styles and createStageController',
  typeof WX.styles === 'function' && typeof WX.createStageController === 'function');

if (typeof WX.styles === 'function' && typeof WX.createStageController === 'function') {
  const css = WX.styles();
  check('styles() returns layered CSS with pointer-events:none and reduced-motion rule',
    typeof css === 'string' && css.includes('.jwx3d-back') && css.includes('.jwx3d-front') &&
    css.includes('pointer-events: none') && css.includes('prefers-reduced-motion: reduce'), css.length);

  // Bare jsdom test (getContext returns null)
  const stageBare = document.createElement('div');
  const mountChild = document.createElement('div');
  mountChild.id = 'house3d-mount';
  stageBare.appendChild(mountChild);
  document.body.appendChild(stageBare);

  const ctlBare = WX.createStageController(stageBare, { enabled: true });
  const backEl = stageBare.querySelector('.jwx3d-back');
  const frontEl = stageBare.querySelector('.jwx3d-front');
  check('mounts .jwx3d-back before house mount and .jwx3d-front after without clobbering mount',
    !!(backEl && frontEl && stageBare.firstElementChild === backEl &&
       stageBare.contains(mountChild) && backEl.nextElementSibling === mountChild &&
       mountChild.nextElementSibling === frontEl));

  let bareThrew = false;
  try {
    ctlBare.update({
      'weather.home': { state: 'rainy', attributes: { cloud_coverage: 85, wind_speed: 20 } },
      'sun.sun': { state: 'above_horizon', attributes: { elevation: 30, azimuth: 150 } },
    }, { thetaDeg: 35 });
  } catch (err) {
    bareThrew = String(err);
  }
  check('bare jsdom update with null canvas context never throws', bareThrew === false, bareThrew);
  check('sets data-jwx-on, data-jwx-cond, and --jwx-* CSS variables',
    stageBare.hasAttribute('data-jwx-on') &&
    stageBare.getAttribute('data-jwx-cond') === 'rainy' &&
    parseFloat(stageBare.style.getPropertyValue('--jwx-wet')) > 0.3 &&
    parseFloat(stageBare.style.getPropertyValue('--jwx-storm')) > 0.2,
    { cond: stageBare.getAttribute('data-jwx-cond'), wet: stageBare.style.getPropertyValue('--jwx-wet') });

  // Bug #1 regression: update() with unchanged weather but new thetaDeg must update --jwx-sun-x
  const sunnyAt0 = {
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 0 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 40, azimuth: 150 } },
  };
  ctlBare.update(sunnyAt0, { thetaDeg: 0 });
  const sunXUpd0 = stageBare.style.getPropertyValue('--jwx-sun-x');
  ctlBare.update(sunnyAt0, { thetaDeg: 90 });
  const sunXUpd90 = stageBare.style.getPropertyValue('--jwx-sun-x');
  check('update() with unchanged weather + new thetaDeg updates --jwx-sun-x',
    sunXUpd0 !== sunXUpd90, { sunXUpd0, sunXUpd90 });
  check('sunny clear sky does NOT set data-jwx-drift (zero idle cloud CSS animation)',
    !stageBare.hasAttribute('data-jwx-drift'));
  ctlBare.update({ 'weather.home': { state: 'cloudy', attributes: { cloud_coverage: 85 } } }, { thetaDeg: 90 });
  check('overcast sky sets data-jwx-drift for cloud animation',
    stageBare.hasAttribute('data-jwx-drift'));

  ctlBare.setEnabled(false);
  check('setEnabled(false) clears data-jwx-on and data-jwx-drift',
    !stageBare.hasAttribute('data-jwx-on') && !stageBare.hasAttribute('data-jwx-drift'));
  ctlBare.destroy();
  // Bug #5 regression: destroy() removes all --jwx-* inline styles and ignores later calls
  ctlBare.setEnabled(true);
  ctlBare.setPaused(true);
  check('destroy() removes injected layers, attributes, and inline --jwx-* vars',
    !stageBare.querySelector('.jwx3d-back') && !stageBare.querySelector('.jwx3d-front') &&
    stageBare.contains(mountChild) &&
    !stageBare.hasAttribute('data-jwx-on') &&
    !stageBare.hasAttribute('data-jwx-paused') &&
    stageBare.style.getPropertyValue('--jwx-sun') === '' &&
    stageBare.style.getPropertyValue('--jwx-flash') === '');
  stageBare.remove();

  // Edge cases: strict finiteNum (rejects booleans/blank strings) & prototype-safe condition lookup
  const weirdAttrs = WX.extractWeatherSample({
    'weather.home': { state: 'sunny', attributes: { visibility: false, cloud_coverage: '   ', wind_speed: true } },
  });
  check('strict finiteNum rejects boolean/blank attributes (no phantom fog)',
    weirdAttrs.fogDensity === 0 && weirdAttrs.cloudPct === 5 && weirdAttrs.windSpeedKmh === 8, weirdAttrs);

  const protoCond = WX.extractWeatherSample({
    'weather.home': { state: 'constructor', attributes: {} },
  });
  check('null-prototype COND_DEFAULTS/UNAVAIL safely handles Object.prototype keys',
    protoCond.available === true && Number.isFinite(protoCond.cloudPct) && protoCond.precipKind === 'none', protoCond);

  // Controlled rAF + mock Canvas 2D context lifecycle tests
  let nextRafId = 1;
  const rafQueue = new Map();
  const origRaf = window.requestAnimationFrame;
  const origCancelRaf = window.cancelAnimationFrame;
  const origMatchMedia = window.matchMedia;
  const origDpr = window.devicePixelRatio;
  let reducedMotion = false;
  let matchMediaCalls = 0;

  window.requestAnimationFrame = (cb) => {
    const id = nextRafId++;
    rafQueue.set(id, cb);
    return id;
  };
  window.cancelAnimationFrame = (id) => { rafQueue.delete(id); };
  window.matchMedia = (q) => {
    matchMediaCalls++;
    return { matches: q.includes('prefers-reduced-motion') ? reducedMotion : false };
  };

  function stepRaf(ts) {
    const entries = Array.from(rafQueue.entries());
    rafQueue.clear();
    for (const [, cb] of entries) cb(ts);
  }

  const drawLog = { clear: 0, lastClearW: 0, lastClearH: 0, stroke: 0, fill: 0, moveTo: 0, lineTo: 0, arc: 0, ellipse: 0 };
  const mockCtx = {
    setTransform() {},
    clearRect(x, y, cw, ch) { drawLog.clear++; drawLog.lastClearW = cw; drawLog.lastClearH = ch; },
    beginPath() {},
    moveTo() { drawLog.moveTo++; },
    lineTo() { drawLog.lineTo++; },
    stroke() { drawLog.stroke++; },
    fill() { drawLog.fill++; },
    arc() { drawLog.arc++; },
    ellipse() { drawLog.ellipse++; },
    strokeStyle: '', fillStyle: '', lineWidth: 1, lineCap: 'butt', globalAlpha: 1,
  };

  const stageMock = document.createElement('div');
  const mount2 = document.createElement('div');
  stageMock.appendChild(mount2);
  document.body.appendChild(stageMock);

  // Test DPR cap <= 1.5 when devicePixelRatio=3
  Object.defineProperty(window, 'devicePixelRatio', { value: 3, configurable: true });
  const ctl = WX.createStageController(stageMock, { enabled: true });
  const canvas = stageMock.querySelector('.jwx3d-canvas');
  canvas.getBoundingClientRect = () => ({ width: 480, height: 320 });
  canvas.getContext = (kind) => (kind === '2d' ? mockCtx : null);

  // Sunny -> 0 rAF frames
  ctl.update({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 0 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 45, azimuth: 170 } },
  }, { thetaDeg: 20 });
  check('sunny weather schedules 0 rAF loops (zero idle CPU)', rafQueue.size === 0, rafQueue.size);
  const sunXBefore = stageMock.style.getPropertyValue('--jwx-sun-x');
  ctl.setView({ thetaDeg: 110 });
  const sunXAfter = stageMock.style.getPropertyValue('--jwx-sun-x');
  check('setView({thetaDeg}) updates --jwx-sun-x without restarting DOM',
    sunXBefore !== sunXAfter && stageMock.querySelector('.jwx3d-canvas') === canvas, { sunXBefore, sunXAfter });

  // Rainy -> starts rAF, caps DPR at 1.5 (480*1.5=720, 320*1.5=480), draws batched strokes, does NOT call matchMedia inside tick
  ctl.update({
    'weather.home': { state: 'rainy', attributes: { wind_speed: 18 } },
  }, { thetaDeg: 35 });
  check('rainy weather starts exactly 1 rAF loop and caps DPR at 1.5',
    rafQueue.size === 1 && canvas.width === 720 && canvas.height === 480,
    { raf: rafQueue.size, cw: canvas.width, ch: canvas.height });
  const mmBeforeTick = matchMediaCalls;
  stepRaf(1000);
  stepRaf(1033);
  check('rain rAF draws batched streaks without calling matchMedia per frame',
    drawLog.clear >= 2 && drawLog.stroke >= 2 && drawLog.lineTo > 10 && matchMediaCalls === mmBeforeTick,
    { drawLog, mmDelta: matchMediaCalls - mmBeforeTick });

  // Snowy -> draws batched snow arcs/fill
  ctl.update({ 'weather.home': { state: 'snowy', attributes: {} } }, { thetaDeg: 35 });
  stepRaf(1066);
  stepRaf(1100);
  check('snow rAF draws batched flakes with arc + fill', drawLog.arc > 10 && drawLog.fill >= 2, drawLog);

  // Lightning storm -> triggers flash CSS var during simulated strike window
  ctl.update({ 'weather.home': { state: 'lightning-rainy', attributes: {} } }, { thetaDeg: 35 });
  let peakFlash = 0;
  for (let t = 1200; t <= 18000; t += 40) {
    stepRaf(t);
    const f = parseFloat(stageMock.style.getPropertyValue('--jwx-flash') || '0');
    if (f > peakFlash) peakFlash = f;
  }
  check('lightning-rainy drives --jwx-flash > 0 during simulated window', peakFlash > 0.3, peakFlash);

  // setPaused(true) halts rAF and sets data-jwx-paused (pauses CSS cloud drift too)
  ctl.setPaused(true);
  check('setPaused(true) cancels active rAF and sets data-jwx-paused',
    rafQueue.size === 0 && stageMock.hasAttribute('data-jwx-paused'), rafQueue.size);
  ctl.setPaused(false);
  check('setPaused(false) resumes active rAF and clears data-jwx-paused',
    rafQueue.size === 1 && !stageMock.hasAttribute('data-jwx-paused'), rafQueue.size);

  // visibilitychange pauses when document.hidden=true and resumes when false
  Object.defineProperty(document, 'hidden', { value: true, configurable: true });
  document.dispatchEvent(new window.Event('visibilitychange'));
  check('document.hidden=true pauses rAF and sets data-jwx-paused',
    rafQueue.size === 0 && stageMock.hasAttribute('data-jwx-paused'), rafQueue.size);
  Object.defineProperty(document, 'hidden', { value: false, configurable: true });
  document.dispatchEvent(new window.Event('visibilitychange'));
  check('document.hidden=false resumes rAF and clears data-jwx-paused',
    rafQueue.size === 1 && !stageMock.hasAttribute('data-jwx-paused'), rafQueue.size);

  // Low DPR (< 1) stopLoop clears full CSS viewport (480x320, not 240x160)
  Object.defineProperty(window, 'devicePixelRatio', { value: 0.5, configurable: true });
  ctl.setPaused(true);
  ctl.setPaused(false);
  stepRaf(18100);
  ctl.update({ 'weather.home': { state: 'sunny', attributes: { cloud_coverage: 0 } } }, { thetaDeg: 35 });
  check('returning to sunny cancels rAF and clears full CSS viewport even at DPR < 1',
    rafQueue.size === 0 && drawLog.lastClearW === 480 && drawLog.lastClearH === 320,
    { raf: rafQueue.size, cw: drawLog.lastClearW, ch: drawLog.lastClearH });

  // prefers-reduced-motion blocks rAF even under heavy rain
  reducedMotion = true;
  ctl.update({ 'weather.home': { state: 'pouring', attributes: {} } }, { thetaDeg: 35 });
  check('prefers-reduced-motion:reduce prevents rAF loop under pouring rain', rafQueue.size === 0, rafQueue.size);
  reducedMotion = false;

  ctl.destroy();
  stageMock.remove();
  window.requestAnimationFrame = origRaf;
  window.cancelAnimationFrame = origCancelRaf;
  window.matchMedia = origMatchMedia;
  Object.defineProperty(window, 'devicePixelRatio', { value: origDpr, configurable: true });
}

// ── Tier 2: Celestial math, Scene Grading, & Sky Backdrop ───────────────────
check('Tier 2 exports moonPhaseFromDate, computeCelestial, computeSceneGrade, gradeRgba',
  typeof WX.moonPhaseFromDate === 'function' &&
  typeof WX.computeCelestial === 'function' &&
  typeof WX.computeSceneGrade === 'function' &&
  typeof WX.gradeRgba === 'function');

if (typeof WX.moonPhaseFromDate === 'function' && typeof WX.computeCelestial === 'function') {
  // Known J2000 astronomical reference epochs
  const newMoon = WX.moonPhaseFromDate(new Date(Date.UTC(2000, 0, 6, 18, 14, 0)));
  const fullMoon = WX.moonPhaseFromDate(new Date(Date.UTC(2000, 0, 21, 4, 40, 0)));
  const firstQ = WX.moonPhaseFromDate(new Date(Date.UTC(2000, 0, 14, 13, 34, 0)));
  check('moonPhaseFromDate: J2000 new moon epoch -> illumination < 0.02 & name=new_moon',
    newMoon.illumination < 0.02 && newMoon.name === 'new_moon', newMoon);
  check('moonPhaseFromDate: J2000 full moon -> illumination > 0.97 & name=full_moon',
    fullMoon.illumination > 0.97 && fullMoon.name === 'full_moon', fullMoon);
  check('moonPhaseFromDate: first quarter -> waxing=true, illumination ~0.5',
    firstQ.waxing === true && near(firstQ.illumination, 0.5, 0.12), firstQ);

  // computeCelestial honors sensor.moon_phase when present
  const nightStates = {
    'weather.home': { state: 'clear-night', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -18, azimuth: 330 } },
    'sensor.moon_phase': { state: 'waxing_crescent', attributes: {} },
  };
  const celNight = WX.computeCelestial(WX.extractWeatherSample(nightStates), nightStates, { thetaDeg: 35 });
  check('computeCelestial: clear night -> skyMood=night, showMoon=true, showSun=false, honors sensor.moon_phase',
    celNight.skyMood === 'night' && celNight.showMoon === true && celNight.showSun === false &&
    celNight.moonOpacity > 0.6 && celNight.moon.name === 'waxing_crescent' && celNight.moon.waxing === true, celNight);

  const goldenStates = {
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 10 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 7, azimuth: 255 } },
  };
  const celGolden = WX.computeCelestial(WX.extractWeatherSample(goldenStates), goldenStates, { thetaDeg: 35 });
  check('computeCelestial: elev=7 -> skyMood=golden, showSun=true, warm sunColor',
    celGolden.skyMood === 'golden' && celGolden.showSun === true && celGolden.sunOpacity > 0.4, celGolden);

  const twilightStates = {
    'weather.home': { state: 'partlycloudy', attributes: { cloud_coverage: 25 } },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -3, azimuth: 270 } },
  };
  const celTwi = WX.computeCelestial(WX.extractWeatherSample(twilightStates), twilightStates, { thetaDeg: 35 });
  check('computeCelestial: elev=-3 -> skyMood=twilight', celTwi.skyMood === 'twilight', celTwi);

  const overcastDayStates = {
    'weather.home': { state: 'cloudy', attributes: { cloud_coverage: 95 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 45, azimuth: 180 } },
  };
  const celCloudy = WX.computeCelestial(WX.extractWeatherSample(overcastDayStates), overcastDayStates, { thetaDeg: 35 });
  check('computeCelestial: heavy cloud dims sunOpacity and arcOpacity',
    celCloudy.skyMood === 'day' && celCloudy.sunOpacity < celGolden.sunOpacity && celCloudy.arcOpacity < 0.35, celCloudy);
}

if (typeof WX.computeSceneGrade === 'function' && typeof WX.gradeRgba === 'function') {
  check('computeSceneGrade returns null when weather unavailable',
    WX.computeSceneGrade(WX.extractWeatherSample({}), WX.computeAtmosphere(WX.extractWeatherSample({}))) === null);

  const mkGrade = (states) => {
    const s = WX.extractWeatherSample(states);
    return WX.computeSceneGrade(s, WX.computeAtmosphere(s));
  };
  const gDay = mkGrade({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 45, azimuth: 180 } },
  });
  const gGolden = mkGrade({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 6, azimuth: 255 } },
  });
  const gNight = mkGrade({
    'weather.home': { state: 'clear-night', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -15, azimuth: 320 } },
  });
  const gStorm = mkGrade({
    'weather.home': { state: 'lightning-rainy', attributes: { cloud_coverage: 98 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 35, azimuth: 180 } },
  });
  const gSnow = mkGrade({
    'weather.home': { state: 'snowy', attributes: { cloud_coverage: 85 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 25, azimuth: 180 } },
  });

  check('scene grades distinguish day, golden, night, storm, and snow moods',
    gDay.mood === 'day' && gGolden.mood === 'golden' && gNight.mood === 'night' &&
    gStorm.sat < gDay.sat && gStorm.bright < gDay.bright &&
    gNight.bright < gDay.bright && gSnow.bright > gStorm.bright,
    { gDay, gGolden, gNight, gStorm, gSnow });

  // gradeRgba preserves alpha and is identity for null grade
  const baseWall = 'rgba(22,46,66,0.34)';
  check('gradeRgba(null) is exact identity', WX.gradeRgba(baseWall, null) === baseWall);
  const gradedGold = WX.gradeRgba(baseWall, gGolden);
  check('gradeRgba warms architectural rgba while preserving alpha 0.34',
    gradedGold !== baseWall && gradedGold.endsWith(',0.34)') && gradedGold.startsWith('rgba('), gradedGold);

  // JARVIS3D.build honors opts.weatherGrade on walls/roofs, preserves semantic lit windows/open doors, and resets cleanly when omitted
  const J = window.JARVIS3D;
  const bBase = J.build({ floor: 'all', lit: { 'living room': 'dom' }, doors: { front: 'open' } });
  const bGold = J.build({ floor: 'all', lit: { 'living room': 'dom' }, doors: { front: 'open' }, weatherGrade: gGolden });
  const bReset = J.build({ floor: 'all', lit: { 'living room': 'dom' }, doors: { front: 'open' } });
  const wallBase = bBase.faces.find(f => f.f === 'rgba(22,46,66,0.34)');
  const wallGold = bGold.faces[bBase.faces.indexOf(wallBase)];
  const wallReset = bReset.faces[bBase.faces.indexOf(wallBase)];
  const domWinIdx = bBase.faces.findIndex(f => f.f === 'rgba(0,245,160,0.82)');
  const openDoorIdx = bBase.faces.findIndex(f => f.f === 'rgba(255,170,40,0.32)');
  check('JARVIS3D grades architectural faces with opts.weatherGrade and resets cleanly when omitted',
    !!(wallBase && wallGold && wallGold.f !== wallBase.f && wallReset && wallReset.f === wallBase.f),
    { base: wallBase?.f, gold: wallGold?.f, reset: wallReset?.f });
  check('JARVIS3D weatherGrade preserves semantic occupancy (dom green) and open-door amber verbatim',
    domWinIdx >= 0 && bGold.faces[domWinIdx].f === 'rgba(0,245,160,0.82)' &&
    openDoorIdx >= 0 && bGold.faces[openDoorIdx].f === 'rgba(255,170,40,0.32)',
    { domWin: bGold.faces[domWinIdx]?.f, openDoor: bGold.faces[openDoorIdx]?.f });

  // Stage controller mounts sky-mood + celestial SVG, exposes getGrade(), and fires onGradeChange on mood shifts
  const st2 = document.createElement('div');
  const m2 = document.createElement('div');
  st2.appendChild(m2);
  document.body.appendChild(st2);
  let gradeEvents = 0;
  const ctl2 = WX.createStageController(st2, {
    enabled: true,
    onGradeChange: () => { gradeEvents++; },
  });
  check('stage mounts .jwx3d-sky-mood and .jwx3d-celestial inside .jwx3d-back',
    !!(st2.querySelector('.jwx3d-back .jwx3d-sky-mood') && st2.querySelector('.jwx3d-back .jwx3d-celestial')));
  ctl2.update({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 45, azimuth: 170 } },
  }, { thetaDeg: 35 });
  const daySvg = st2.querySelector('.jwx3d-celestial').innerHTML;
  const grade1 = ctl2.getGrade();
  check('daylight updates celestial SVG with sun disc and sets data-jwx-mood=day',
    st2.getAttribute('data-jwx-mood') === 'day' && /jwx3d-sun-disc/.test(daySvg) &&
    grade1 && grade1.mood === 'day' && gradeEvents === 1, { mood: st2.getAttribute('data-jwx-mood'), gradeEvents });

  ctl2.update({
    'weather.home': { state: 'clear-night', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -15, azimuth: 320 } },
  }, { thetaDeg: 35 });
  const nightSvg = st2.querySelector('.jwx3d-celestial').innerHTML;
  const grade2 = ctl2.getGrade();
  check('night updates celestial SVG with moon crescent, sets data-jwx-mood=night, and fires onGradeChange',
    st2.getAttribute('data-jwx-mood') === 'night' && /jwx3d-moon-disc/.test(nightSvg) &&
    grade2 && grade2.mood === 'night' && gradeEvents === 2, { mood: st2.getAttribute('data-jwx-mood'), gradeEvents });

  ctl2.setEnabled(false);
  check('disabling weather clears getGrade() -> null and removes data-jwx-mood',
    ctl2.getGrade() === null && !st2.hasAttribute('data-jwx-mood') && gradeEvents === 3, { gradeEvents });
  ctl2.destroy();
  st2.remove();

  // ── Tier 2 review regressions ────────────────────────────────────────────
  // 1. Plan-based stacked whole-house roof + chimney grading (not clobbered by hardcoded rgba)
  const samplePlan = {
    '1f': [
      { name: 'Living Room', x: 0, y: 0, w: 80, d: 60 },
      { name: 'Kitchen', x: 80, y: 0, w: 60, d: 60 },
    ],
  };
  const pBase = J.build({ floor: 'all', plan: samplePlan });
  const pGold = J.build({ floor: 'all', plan: samplePlan, weatherGrade: gGolden });
  const pReset = J.build({ floor: 'all', plan: samplePlan });
  const baseRoofFaces = pBase.faces.filter(f => f.roof && f.f === 'rgba(10,24,36,0.28)');
  const goldRoofFaces = pGold.faces.filter(f => f.roof && f.f !== 'rgba(10,24,36,0.28)' && f.f.endsWith(',0.28)'));
  const resetRoofFaces = pReset.faces.filter(f => f.roof && f.f === 'rgba(10,24,36,0.28)');
  check('plan-based stacked whole-house grades translucent roof fills and resets cleanly',
    baseRoofFaces.length > 0 && goldRoofFaces.length === baseRoofFaces.length && resetRoofFaces.length === baseRoofFaces.length,
    { base: baseRoofFaces.length, gold: goldRoofFaces.length, reset: resetRoofFaces.length });

  const chimBaseDk = bBase.faces.filter(f => f.f === 'rgba(8,19,29,0.97)');
  const chimGoldUnc = bGold.faces.filter(f => f.f === 'rgba(8,19,29,0.97)');
  check('chimney dark faces are graded (no hardcoded ungraded rgba(8,19,29,0.97) left)',
    chimBaseDk.length >= 2 && chimGoldUnc.length === 0,
    { baseDk: chimBaseDk.length, goldUngraded: chimGoldUnc.length });

  // 2. sensor.moon_phase change updates celestial SVG even when weather/sun/theta are unchanged
  const st3 = document.createElement('div');
  st3.appendChild(document.createElement('div'));
  document.body.appendChild(st3);
  const ctl3 = WX.createStageController(st3, { enabled: true });
  check('.jwx3d-celestial uses preserveAspectRatio="xMidYMin meet" (no narrow-stage clipping)',
    st3.querySelector('.jwx3d-celestial').getAttribute('preserveAspectRatio') === 'xMidYMin meet');
  const nightBase = {
    'weather.home': { state: 'clear-night', attributes: { cloud_coverage: 5 } },
    'sun.sun': { state: 'below_horizon', attributes: { elevation: -18, azimuth: 320 } },
    'sensor.moon_phase': { state: 'waxing_crescent', attributes: {} },
  };
  ctl3.update(nightBase, { thetaDeg: 35 });
  const svgWax = st3.querySelector('.jwx3d-celestial').innerHTML;
  ctl3.update(Object.assign({}, nightBase, {
    'sensor.moon_phase': { state: 'full_moon', attributes: {} },
  }), { thetaDeg: 35 });
  const svgFull = st3.querySelector('.jwx3d-celestial').innerHTML;
  check('sensor.moon_phase change alone updates celestial moon & SVG path',
    ctl3.getCelestial().moon.name === 'full_moon' && svgFull !== svgWax,
    { name: ctl3.getCelestial().moon.name });

  // 3. setView updates sun disc transform in-place (preserving DOM node identity, zero innerHTML churn)
  let orbitGradeEvents = 0;
  const st4 = document.createElement('div');
  st4.appendChild(document.createElement('div'));
  document.body.appendChild(st4);
  const ctl4 = WX.createStageController(st4, { enabled: true, onGradeChange: () => { orbitGradeEvents++; } });
  ctl4.update({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 0 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 40, azimuth: 160 } },
  }, { thetaDeg: 20 });
  const sunNodeBefore = st4.querySelector('.jwx3d-sun-disc');
  const xformBefore = sunNodeBefore && sunNodeBefore.getAttribute('transform');
  ctl4.setView({ thetaDeg: 110 });
  const sunNodeAfter = st4.querySelector('.jwx3d-sun-disc');
  const xformAfter = sunNodeAfter && sunNodeAfter.getAttribute('transform');
  check('setView({thetaDeg}) updates sun transform in-place without re-creating node or firing onGradeChange',
    sunNodeBefore !== null && sunNodeBefore === sunNodeAfter && xformBefore !== xformAfter && orbitGradeEvents === 1,
    { sameNode: sunNodeBefore === sunNodeAfter, xformBefore, xformAfter, orbitGradeEvents });

  // 4. destroy() clears getGrade() / getState() and does not leave stale state
  ctl3.destroy();
  ctl4.destroy();
  check('destroy() resets getGrade() -> null and getState() -> off/null',
    ctl3.getGrade() === null && ctl3.getState().sample === null && ctl3.getCelestial().sig === 'off',
    ctl3.getState());
  st3.remove();
  st4.remove();

  // 5. Horizon continuity at elev = +0.1 / 0 / -0.1 and below_horizon without elevation under rainy
  const mkCelAt = (elev) => {
    const s = WX.extractWeatherSample({
      'weather.home': { state: 'partlycloudy', attributes: { cloud_coverage: 10 } },
      'sun.sun': { state: elev <= 0 ? 'below_horizon' : 'above_horizon', attributes: { elevation: elev, azimuth: 270 } },
    });
    return WX.computeCelestial(s, null, { thetaDeg: 35 });
  };
  const cPos = mkCelAt(0.1), cZero = mkCelAt(0), cNeg = mkCelAt(-0.1);
  check('horizon crossfade across elev=+0.1/0/-0.1 is continuous (delta < 0.05)',
    Math.abs(cPos.sunOpacity - cZero.sunOpacity) < 0.05 &&
    Math.abs(cZero.sunOpacity - cNeg.sunOpacity) < 0.05 &&
    Math.abs(cPos.moonOpacity - cZero.moonOpacity) < 0.05 &&
    Math.abs(cZero.moonOpacity - cNeg.moonOpacity) < 0.05,
    { cPos, cZero, cNeg });

  const sNightNoElev = WX.extractWeatherSample({
    'weather.home': { state: 'rainy', attributes: {} },
    'sun.sun': { state: 'below_horizon', attributes: {} },
  });
  const celNightNoElev = WX.computeCelestial(sNightNoElev, null, { thetaDeg: 35 });
  check('sun.sun below_horizon without elevation under rainy yields skyMood=night',
    sNightNoElev.isNight === true && sNightNoElev.sunElevationDeg < -6 && celNightNoElev.skyMood === 'night',
    { elev: sNightNoElev.sunElevationDeg, mood: celNightNoElev.skyMood });

  // 6. Shared solar projection aligns computeAtmosphere().sunXNorm with computeCelestial().sunX / 400
  const sAlign = WX.extractWeatherSample({
    'weather.home': { state: 'sunny', attributes: { cloud_coverage: 0 } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 35, azimuth: 145 } },
  });
  const aAlign = WX.computeAtmosphere(sAlign, { thetaDeg: 40 });
  const cAlign = WX.computeCelestial(sAlign, null, { thetaDeg: 40 });
  check('sun glow sunXNorm aligns with celestial SVG sunX / 400',
    near(aAlign.sunXNorm, cAlign.sunX / 400, 0.005),
    { sunXNorm: aAlign.sunXNorm, celNorm: cAlign.sunX / 400 });

  // 7. moonPhaseFromDate handles null, '', and ISO strings cleanly
  const mIso = WX.moonPhaseFromDate('2000-01-06T18:14:00Z');
  const mNull = WX.moonPhaseFromDate(null);
  const mEmpty = WX.moonPhaseFromDate('');
  const mNow = WX.moonPhaseFromDate(new Date());
  check('moonPhaseFromDate parses ISO strings and treats null/empty as now (not 1970)',
    mIso.name === 'new_moon' && mIso.illumination < 0.02 &&
    near(mNull.phase, mNow.phase, 0.001) && near(mEmpty.phase, mNow.phase, 0.001),
    { mIso, mNull, mEmpty, mNow });

  // 8. gradeRgba rejects malformed strings / NaN grade values without emitting NaN
  check('gradeRgba guards malformed rgba & NaN grade inputs (never emits NaN)',
    WX.gradeRgba('rgba(1.2.3, 40, 60, 0.5)', gGolden) === 'rgba(1.2.3, 40, 60, 0.5)' &&
    !/NaN/.test(WX.gradeRgba('rgba(22,46,66,0.34)', { sat: NaN, bright: NaN, tintRgb: [NaN], tintMix: 0.5 })) &&
    gDay.sig.split('|').length >= 6);
}

// ── Tier 4: local sensor overrides ──────────────────────────────────────────
check('exposes applyLocalOverrides', typeof WX.applyLocalOverrides === 'function');
check('exposes normalizeForecastList', typeof WX.normalizeForecastList === 'function');

{
  const baseStates = {
    'weather.home': {
      state: 'partlycloudy',
      attributes: { cloud_coverage: 40, wind_speed: 10, wind_speed_unit: 'km/h' },
    },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 30, azimuth: 180 } },
  };
  const live = WX.extractWeatherSample(baseStates);

  // No cfg / empty cfg -> untouched (same reference)
  check('applyLocalOverrides no cfg -> unchanged', WX.applyLocalOverrides(live, baseStates, null) === live);
  check('applyLocalOverrides empty cfg -> unchanged (no configured sensors)',
    WX.applyLocalOverrides(live, baseStates, {}) === live);

  // Cloud override from a local % sensor
  const states1 = Object.assign({}, baseStates, {
    'sensor.local_cloud': { state: '92', attributes: { unit_of_measurement: '%' } },
  });
  const ov1 = WX.applyLocalOverrides(live, states1, { weather3d_cloud_sensor: 'sensor.local_cloud' });
  check('cloud override applies and does not mutate the input',
    ov1 !== live && ov1.cloudPct === 92 && live.cloudPct === 40, { ov: ov1.cloudPct, live: live.cloudPct });
  check('cloud override changes the signature (re-bake) with ov marker',
    ov1.sig !== live.sig && /\|ovc$/.test(ov1.sig), ov1.sig);

  // Wind override honoring the sensor's unit (mph -> km/h)
  const states2 = Object.assign({}, baseStates, {
    'sensor.local_wind': { state: '20', attributes: { unit_of_measurement: 'mph' } },
  });
  const ov2 = WX.applyLocalOverrides(live, states2, { weather3d_wind_sensor: 'sensor.local_wind' });
  check('wind override converts mph -> km/h', near(ov2.windSpeedKmh, 20 * 1.60934, 0.01), ov2.windSpeedKmh);

  // Precipitation-rate override promotes a dry condition to rain
  const states3 = Object.assign({}, baseStates, {
    'sensor.local_rain': { state: '4', attributes: { unit_of_measurement: 'mm/h' } },
  });
  const ov3 = WX.applyLocalOverrides(live, states3, { weather3d_precip_sensor: 'sensor.local_rain' });
  check('precip override promotes dry -> rain with a positive intensity',
    ov3.precipKind === 'rain' && ov3.precipIntensity > 0 && ov3.precipIntensity <= 1, ov3);

  // A trace precip reading zeroes intensity (but keeps the sample available)
  const states3b = Object.assign({}, baseStates, {
    'sensor.local_rain': { state: '0.0', attributes: { unit_of_measurement: 'mm/h' } },
  });
  const ov3b = WX.applyLocalOverrides(live, states3b, { weather3d_precip_sensor: 'sensor.local_rain' });
  check('trace precip override -> intensity 0', ov3b.precipIntensity === 0, ov3b.precipIntensity);

  // Unavailable / non-numeric sensors are ignored (no override)
  const states4 = Object.assign({}, baseStates, {
    'sensor.local_cloud': { state: 'unavailable', attributes: { unit_of_measurement: '%' } },
  });
  check('unavailable override sensor is ignored (unchanged)',
    WX.applyLocalOverrides(live, states4, { weather3d_cloud_sensor: 'sensor.local_cloud' }) === live);

  // The owner's entity picker saves a list — the first id is used
  const ovList = WX.applyLocalOverrides(live, states1, { weather3d_cloud_sensor: ['sensor.local_cloud'] });
  check('override accepts a list-valued sensor id (panel picker form)', ovList.cloudPct === 92, ovList.cloudPct);

  // An unavailable live sample is never overridden
  const none = WX.extractWeatherSample({});
  check('override is a no-op on an unavailable sample',
    WX.applyLocalOverrides(none, states1, { weather3d_cloud_sensor: 'sensor.local_cloud' }) === none);

  // ── Tier 4: outdoor illuminance (lux) grades scene brightness ──────────────
  const statesLuxDim = Object.assign({}, baseStates, {
    'sensor.local_lux': { state: '800', attributes: { unit_of_measurement: 'lx' } },
  });
  const ovLux = WX.applyLocalOverrides(live, statesLuxDim, { weather3d_illuminance_sensor: 'sensor.local_lux' });
  check('illuminance override sets a brightness scale + does not mutate input',
    ovLux !== live && typeof ovLux.illumScale === 'number' && live.illumScale === undefined, ovLux.illumScale);
  check('illuminance override tags the signature with i + lux value (re-bake on a lux change)',
    ovLux.sig !== live.sig && /\|ovi:/.test(ovLux.sig), ovLux.sig);
  check('overcast-daylight lux (~800) grades a touch dim (0.85..0.95)',
    ovLux.illumScale > 0.85 && ovLux.illumScale < 0.95, ovLux.illumScale);

  const luxAt = (v) => WX.applyLocalOverrides(live, Object.assign({}, baseStates, {
    'sensor.local_lux': { state: String(v), attributes: { unit_of_measurement: 'lx' } },
  }), { weather3d_illuminance_sensor: 'sensor.local_lux' }).illumScale;
  check('night lux (5) grades dim (<=0.75)', luxAt(5) <= 0.75, luxAt(5));
  check('full-sun lux (60000) grades neutral-to-bright (>=1.0)', luxAt(60000) >= 1.0, luxAt(60000));
  check('illuminance scale is monotonic in lux', luxAt(5) < luxAt(800) && luxAt(800) < luxAt(60000),
    { dusk: luxAt(5), overcast: luxAt(800), sun: luxAt(60000) });

  if (typeof WX.computeSceneGrade === 'function') {
    const gBase = WX.computeSceneGrade(live, WX.computeAtmosphere(live));
    const gDim = WX.computeSceneGrade(ovLux, WX.computeAtmosphere(ovLux));
    check('dim illuminance lowers the grade brightness vs no override',
      !!gDim && !!gBase && gDim.bright < gBase.bright, { base: gBase && gBase.bright, dim: gDim && gDim.bright });
  }

  check('illuminance accepts a list-valued id (panel picker form)',
    typeof WX.applyLocalOverrides(live, statesLuxDim, { weather3d_illuminance_sensor: ['sensor.local_lux'] }).illumScale === 'number');
  const statesLuxBad = Object.assign({}, baseStates, {
    'sensor.local_lux': { state: 'unknown', attributes: { unit_of_measurement: 'lx' } },
  });
  check('non-numeric illuminance sensor is ignored (unchanged)',
    WX.applyLocalOverrides(live, statesLuxBad, { weather3d_illuminance_sensor: 'sensor.local_lux' }) === live);
}

// ── Tier 4: forecast scrubbing frames ───────────────────────────────────────
{
  const liveStates = {
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 25, azimuth: 150 } },
  };
  const forecast = [
    { datetime: '2026-12-30T19:00:00+00:00', condition: 'partlycloudy', temperature: 4, cloud_coverage: 40, wind_speed: 12, wind_speed_unit: 'km/h' },
    { datetime: '2026-12-30T20:00:00+00:00', condition: 'rainy', temperature: 3, precipitation: 1.2, precipitation_unit: 'mm', wind_speed: 20, wind_speed_unit: 'km/h' },
    { datetime: '2026-12-30T21:00:00+00:00', condition: 'snowy', temperature: 0, precipitation: 0.8, precipitation_unit: 'mm' },
    { condition: '' }, // skipped: no condition
    null,              // skipped: malformed
  ];
  const frames = WX.normalizeForecastList(forecast, liveStates, { entityId: 'weather.home', maxFrames: 10 });
  check('normalizeForecastList drops malformed/condition-less entries', frames.length === 3, frames.length);
  check('forecast frames carry datetime + a graded sample', !!(frames[0].datetime && frames[0].sample && frames[0].sample.available), frames[0]);
  check('rainy forecast frame grades as rain with intensity', frames[1].sample.precipKind === 'rain' && frames[1].sample.precipIntensity > 0, frames[1].sample);
  check('snowy forecast frame grades as snow', frames[2].sample.precipKind === 'snow', frames[2].sample);
  check('forecast frames hold the resolved display entityId', frames[0].sample.entityId === 'weather.home', frames[0].sample.entityId);
  check('each forecast frame has a distinct scrub signature',
    frames[0].sample.sig !== frames[1].sample.sig && /\|fc0$/.test(frames[0].sample.sig) && /\|fc1$/.test(frames[1].sample.sig),
    [frames[0].sample.sig, frames[1].sample.sig]);
  check('maxFrames caps the series', WX.normalizeForecastList(forecast, liveStates, { maxFrames: 2 }).length === 2);
  check('empty/invalid forecast -> empty list', WX.normalizeForecastList([], liveStates).length === 0 && WX.normalizeForecastList(null, liveStates).length === 0);
}

// ── Tier 4: stage-controller scrub + override wiring ────────────────────────
{
  const stage = document.createElement('div');
  document.body.appendChild(stage);
  const ctl = WX.createStageController(stage, { enabled: true });
  check('controller exposes Tier 4 methods',
    typeof ctl.setForecast === 'function' && typeof ctl.setScrubIndex === 'function' && typeof ctl.getScrubState === 'function');

  const states = {
    'weather.home': { state: 'partlycloudy', attributes: { cloud_coverage: 30, wind_speed: 8, wind_speed_unit: 'km/h' } },
    'sun.sun': { state: 'above_horizon', attributes: { elevation: 28, azimuth: 160 } },
    'sensor.local_cloud': { state: '95', attributes: { unit_of_measurement: '%' } },
  };
  ctl.update(states, { enabled: true, cfg: { weather3d_cloud_sensor: 'sensor.local_cloud' } });
  check('controller.update applies the live cloud override', ctl.getState().sample.cloudPct === 95, ctl.getState().sample.cloudPct);

  const frames = WX.normalizeForecastList([
    { datetime: '2026-12-30T20:00:00Z', condition: 'pouring', precipitation: 3, precipitation_unit: 'mm' },
    { datetime: '2026-12-30T21:00:00Z', condition: 'snowy', precipitation: 1, precipitation_unit: 'mm' },
  ], states, { entityId: 'weather.home' });
  ctl.setForecast(frames);
  check('setForecast records the frame count', ctl.getScrubState().count === 2, ctl.getScrubState());

  ctl.setScrubIndex(1);
  check('scrub to hour 1 grades the forecast frame (pouring rain)',
    ctl.getState().sample.condition === 'pouring' && ctl.getScrubState().index === 1, ctl.getState().sample.condition);

  ctl.setScrubIndex(2);
  check('scrub to hour 2 grades snow', ctl.getState().sample.precipKind === 'snow', ctl.getState().sample.precipKind);

  ctl.setScrubIndex(0);
  check('scrub back to now restores the overridden live sample',
    ctl.getState().sample.cloudPct === 95 && ctl.getScrubState().index === 0 && ctl.getScrubState().frame === null,
    { cloud: ctl.getState().sample.cloudPct, scrub: ctl.getScrubState() });

  ctl.setScrubIndex(99);
  check('scrub index clamps to the frame count', ctl.getScrubState().index === 2, ctl.getScrubState().index);

  ctl.destroy();
  check('controller.destroy after scrub does not throw', true);
}

// ── Tier 3: sun-position directional ground shadow ──────────────────────────
if (typeof WX.computeSunShadow === 'function') {
  check('Tier 3 exports computeSunShadow', typeof WX.computeSunShadow === 'function');

  const mk = (elev, az, cond, extra) => WX.extractWeatherSample({
    'weather.home': { state: cond || 'sunny', attributes: Object.assign({ cloud_coverage: 0 }, extra || {}) },
    'sun.sun': { state: elev > 0 ? 'above_horizon' : 'below_horizon', attributes: { elevation: elev, azimuth: az } },
  });

  // no meaningful cast: night, sun at/under the horizon, unavailable, or no azimuth
  check('no shadow at night (sun below horizon)', WX.computeSunShadow(mk(-10, 180, 'clear-night'), 0) === null);
  check('no shadow when the sun is at/under the horizon (<=3 deg)', WX.computeSunShadow(mk(2, 180, 'sunny'), 0) === null);
  check('no shadow when the sample is unavailable', WX.computeSunShadow(WX.extractWeatherSample({}), 0) === null);
  check('no shadow without a sun azimuth', WX.computeSunShadow(mk(40, null, 'sunny'), 0) === null);

  // direction: the sun to the right of the view casts the shadow left (ox<0), and vice versa
  const sRight = WX.computeSunShadow(mk(35, 90, 'sunny'), 0);   // az-theta=90  -> su=+1
  const sLeft  = WX.computeSunShadow(mk(35, 270, 'sunny'), 0);  // az-theta=-90 -> su=-1
  check('sun on the right casts the shadow left (ox<0)', !!sRight && sRight.ox < 0, sRight);
  check('sun on the left casts the shadow right (ox>0)', !!sLeft && sLeft.ox > 0, sLeft);
  check('shadow direction tracks the view angle (theta)',
    (() => { const a = WX.computeSunShadow(mk(35, 90, 'sunny'), 0); const b = WX.computeSunShadow(mk(35, 90, 'sunny'), 90); return !!a && !!b && Math.abs(a.ox) > Math.abs(b.ox); })());

  // elevation: a low sun casts a longer, farther-offset shadow than a high sun
  const sLow = WX.computeSunShadow(mk(8, 90, 'sunny'), 0);
  const sHigh = WX.computeSunShadow(mk(65, 90, 'sunny'), 0);
  check('low sun casts a longer shadow than a high sun', sLow.elong > sHigh.elong, { low: sLow.elong, high: sHigh.elong });
  check('low sun offsets the shadow farther than a high sun', Math.abs(sLow.ox) > Math.abs(sHigh.ox), { low: sLow.ox, high: sHigh.ox });

  // clarity: heavy overcast washes the shadow out relative to a clear sky
  const sClear = WX.computeSunShadow(mk(40, 120, 'sunny', { cloud_coverage: 0 }), 0);
  const sCloud = WX.computeSunShadow(mk(40, 120, 'cloudy', { cloud_coverage: 100 }), 0);
  check('a clear sky casts a stronger shadow than heavy overcast',
    !!sClear && (sCloud === null || sClear.opacity > sCloud.opacity), { clear: sClear && sClear.opacity, cloud: sCloud && sCloud.opacity });

  // bounds + a stable signature for cheap re-render gating
  check('shadow opacity stays within 0..0.5', sClear.opacity >= 0 && sClear.opacity <= 0.5, sClear.opacity);
  check('shadow spec carries a stable signature string', typeof sClear.sig === 'string' && sClear.sig.length > 0, sClear.sig);

  // renderSVG honours the spec: a rotated, opacity-scaled ground-shadow ellipse
  if (typeof window.JARVIS3D !== 'undefined' && typeof window.JARVIS3D.renderSVG === 'function') {
    const svgSun = window.JARVIS3D.renderSVG({ theta: 35, sunShadow: sRight });
    const svgNone = window.JARVIS3D.renderSVG({ theta: 35 });
    check('renderSVG applies a rotated, faded shadow when a sun spec is given',
      /url\(#sh3\)/.test(svgSun) && /opacity=/.test(svgSun) && /rotate\(/.test(svgSun));
    check('renderSVG keeps a plain centered shadow when no sun spec is given',
      /url\(#sh3\)/.test(svgNone), true);
  }
}

console.log('\n' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);
