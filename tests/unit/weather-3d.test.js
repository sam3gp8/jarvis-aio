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

console.log('\n' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);
