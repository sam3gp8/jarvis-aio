// Satellite imagery-source tests against the REAL methods in jarvis-panel.js
// (extracted by name, so a refactor that breaks them fails here). Covers the
// open-imagery source switch added on top of the existing Esri-less layer:
//   - backward compatibility: a floor_plan_sat blob saved BEFORE the source
//     field still loads and keeps every alignment field (regression: existing
//     floor plans line up exactly as before — the geo math is untouched);
//   - _satActiveSource picks the resolved layer / validated custom URL, or null;
//   - _satFillTileUrl substitutes {z}/{x}/{y} and flips the row for TMS.
// Run: node tests/unit/sat-source.test.js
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
const ctx = {};
for (const k of ['_satSettings', '_satActiveSource', '_satFillTileUrl', '_satTilesInner', '_esc', '_satWmsPresets', '_satWmsPresetFor', '_satWmsTemplate', '_satGermanPresetFor', '_satLayerAct', '_satWmsChoice', '_satWmsEliLayers']) {
  ctx[k] = eval('(' + grab(k).replace(/^  (\w+)\(/, 'function $1(') + ')');
}
// _satPickWorkingLayer is an async method — extract it handling the `async ` prefix.
{
  const a = src.indexOf('  async _satPickWorkingLayer(');
  const b = src.indexOf('\n  }', a);
  ctx._satPickWorkingLayer = eval('(' + src.slice(a, b + 4).replace(/^  async (\w+)\(/, 'async function $1(') + ')');
}
// Controllable state the extracted methods read via `this`.
ctx._cfg = {};
ctx._data = function () { return { config: { floor_plan_sat: ctx._cfg } }; };
ctx._satResolved = null;

let fails = 0;
function check(label, ok, extra) {
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (extra !== undefined ? '  [' + extra + ']' : ''));
  if (!ok) fails++;
}

// 1) Legacy blob (no source field) loads, defaults to auto, and preserves every
//    geo/alignment value byte-for-byte — existing plans align exactly as before.
ctx._cfg = { enabled: true, lat: 40.1, lon: -75.2, rot: 137, mpu: 0.06096, zoom: 18, opacity: 0.7, ox: 12, oy: 34 };
let s = ctx._satSettings();
check('legacy blob -> src auto', s.src === 'auto');
check('legacy blob preserves lat/lon', s.lat === 40.1 && s.lon === -75.2);
check('legacy blob preserves rot/mpu/zoom/opacity', s.rot === 137 && s.mpu === 0.06096 && s.zoom === 18 && s.opacity === 0.7);
check('legacy blob preserves origin', s.ox === 12 && s.oy === 34);
check('legacy blob custom defaults', s.custom_url === '' && s.custom_maxzoom === 19);

// 2) The panel persists floor_plan_sat as a JSON string; that must parse too.
ctx._cfg = JSON.stringify({ enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: 'https://x/{z}/{x}/{y}.png', custom_maxzoom: 21 });
s = ctx._satSettings();
check('string blob parses', s.enabled === true && s.lat === 1 && s.lon === 2);
check('string blob src/custom carried', s.src === 'custom' && s.custom_maxzoom === 21);

// 3) auto + nothing resolved yet -> null source (no tiles render, no crash).
ctx._cfg = { enabled: true, lat: 1, lon: 2 };
ctx._satResolved = null;
check('auto + unresolved -> null', ctx._satActiveSource() === null);

// 4) auto + resolved -> template/scheme/maxzoom from the resolved layer.
ctx._satResolved = { url: 'https://usgs/{z}/{y}/{x}', tile_scheme: 'xyz', max_zoom: 19 };
let act = ctx._satActiveSource();
check('auto + resolved -> layer template', !!act && act.template === 'https://usgs/{z}/{y}/{x}' && act.scheme === 'xyz' && act.maxzoom === 19);

// 5) custom XYZ accepted; custom {-y} => TMS scheme.
ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: 'https://t/{z}/{x}/{y}.jpg', custom_maxzoom: 20 };
act = ctx._satActiveSource();
check('custom xyz accepted', !!act && act.scheme === 'xyz' && act.maxzoom === 20);
ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: 'https://t/{z}/{x}/{-y}.jpg' };
act = ctx._satActiveSource();
check('custom {-y} -> tms', !!act && act.scheme === 'tms');

// 6) custom rejects non-http schemes and token-less templates -> null.
for (const bad of ['javascript:alert(1)//{z}/{x}/{y}', 'ftp://h/{z}/{x}/{y}', 'https://h/no/tokens', 'https://h/{z}/{x}']) {
  ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: bad };
  check('custom rejects ' + bad, ctx._satActiveSource() === null);
}

// 7) _satFillTileUrl: XYZ keeps the row; TMS (and {-y}) flip it (y = 2^z-1-y).
check('xyz fill keeps row', ctx._satFillTileUrl({ template: 'a/{z}/{x}/{y}', scheme: 'xyz' }, 3, 2, 1) === 'a/3/2/1');
check('tms fill flips row', ctx._satFillTileUrl({ template: 'a/{z}/{x}/{y}', scheme: 'tms' }, 3, 2, 1) === 'a/3/2/6');
check('{-y} always flips', ctx._satFillTileUrl({ template: 'a/{z}/{x}/{-y}', scheme: 'xyz' }, 3, 2, 1) === 'a/3/2/6');

// 8) WMS/ArcGIS-export source (regression for "no image on auto"): a resolved
//    layer whose tiles 404 as XYZ must still render as per-tile bbox requests.
//    8a) auto resolve of a wms layer -> scheme 'wms'.
ctx._cfg = { enabled: true, lat: 40.77, lon: -75.57 };
ctx._satResolved = { url: 'https://g/export?bbox={bbox}&bboxSR={wkid}&imageSR={wkid}&size={width},{height}&f=image', tile_scheme: 'wms', max_zoom: 18 };
act = ctx._satActiveSource();
check('auto wms -> scheme wms', !!act && act.scheme === 'wms' && act.maxzoom === 18);
//    8b) _eff_maxzoom (proven ceiling) overrides ELI's over-promised max_zoom.
ctx._satResolved = { url: 'https://usgs/{z}/{y}/{x}', tile_scheme: 'xyz', max_zoom: 20, _eff_maxzoom: 16 };
act = ctx._satActiveSource();
check('eff_maxzoom overrides advertised', !!act && act.maxzoom === 16);
//    8c) custom {bbox} URL is accepted as a wms source.
ctx._satResolved = null;
ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'custom', custom_url: 'https://h/export?bbox={bbox}&bboxSR={wkid}&size={width},{height}&f=image', custom_maxzoom: 20 };
act = ctx._satActiveSource();
check('custom {bbox} -> wms', !!act && act.scheme === 'wms' && act.maxzoom === 20);
//    8d) wms fill substitutes every token with a valid EPSG:3857 tile bbox.
const wmsUrl = ctx._satFillTileUrl({ template: 'E?bbox={bbox}&bboxSR={wkid}&imageSR={wkid}&size={width},{height}&f=image', scheme: 'wms' }, 15, 9602, 12221);
check('wms fill leaves no tokens', !/\{[^}]+\}/.test(wmsUrl), wmsUrl);
check('wms fill sets SR/size', /bboxSR=3857/.test(wmsUrl) && /imageSR=3857/.test(wmsUrl) && /size=256,256/.test(wmsUrl));
const bm = wmsUrl.match(/bbox=([^&]+)/);
const bb = bm ? bm[1].split(',').map(Number) : [];
check('wms bbox is 4 ordered mercator metres', bb.length === 4 && bb.every(Number.isFinite) && bb[0] < bb[2] && bb[1] < bb[3], bm && bm[1]);

// 9) The tile URL is escaped at the SVG href sink: a WMS URL's &-separated query
//    must become &amp; (raw & would mangle SVG parsing), and a hostile custom
//    URL must not break out of the href attribute (XSS).
const tile = { x: 1, y: 2, w: 3, h: 4, url: 'https://h/export?bbox=1,2,3,4&f=image&layers=show:3' };
let inner = ctx._satTilesInner([tile], { rot: 0, opacity: 1 });
check('wms href keeps query, & escaped', inner.includes('bbox=1,2,3,4&amp;f=image&amp;layers=show:3') && !/&(?!amp;)/.test(inner.split('href="')[1].split('"')[0] || ''));
const evil = { x: 0, y: 0, w: 1, h: 1, url: 'https://h/{z}"/><script>alert(1)</script>' };
inner = ctx._satTilesInner([evil], { rot: 0, opacity: 1 });
check('custom href cannot break out of the attribute', !inner.includes('"/><script>') && inner.includes('&quot;/&gt;&lt;script&gt;'));
// 9a) Attribute-breakout via an event handler is also neutralized (kept from
//     9.372.0's hardening): a .png"onload= URL must escape the quote.
const breakout = ctx._satFillTileUrl({ template: 'https://evil/{z}/{x}/{y}.png"onload="alert(1)', scheme: 'xyz' }, 3, 2, 1);
const bInner = ctx._satTilesInner([{ x: 0, y: 0, w: 10, h: 10, url: breakout }], { rot: 0, opacity: 0.8 });
check('tile href escapes an attribute-breakout payload', bInner.includes('&quot;onload=') && !/\.png"onload=/.test(bInner), breakout);

// 9b) No built-in proprietary provider: 'esri' (and any unknown src)
//     falls back to auto — open data only. German WMS presets next.
ctx._cfg = { enabled: true, lat: 52.34539, lon: 10.39986, src: 'esri' };
check('esri src falls back to auto (removed)', ctx._satSettings().src === 'auto');
ctx._cfg = { enabled: true, lat: 1, lon: 2, src: 'nonsense' };
check('unknown src falls back to auto', ctx._satSettings().src === 'auto');

// 9c) WMS presets: auto-pick by coordinates (smallest containing bbox),
//     a stored manual pick wins, outside Germany -> null.
ctx._cfg = { enabled: true, lat: 52.34539, lon: 10.39986, src: 'wms' };
check('wms auto-pick -> Niedersachsen', ctx._satWmsPresetFor(52.34539, 10.39986) && ctx._satWmsPresetFor(52.34539, 10.39986).key === 'ni');
ctx._cfg = { enabled: true, lat: 52.34539, lon: 10.39986, src: 'wms', wms_preset: 'bw' };
check('stored wms_preset wins over coordinates', ctx._satWmsPresetFor(52.34539, 10.39986).key === 'bw');
ctx._cfg = { enabled: true, lat: 40.1, lon: -75.2, src: 'wms' };
check('wms outside Germany -> null', ctx._satWmsPresetFor(40.1, -75.2) === null);
ctx._cfg = { enabled: true, lat: 52.34539, lon: 10.39986, src: 'wms' };
let wmsAct = ctx._satActiveSource();
check('wms -> ni GetMap template, scheme wms', !!wmsAct && wmsAct.scheme === 'wms' && wmsAct.template.includes('opendata.lgln.niedersachsen.de/doorman/noauth/dop_wms') && wmsAct.template.includes('LAYERS=ni_dop20') && wmsAct.template.includes('{bbox}'));
let wmsFill = ctx._satFillTileUrl(wmsAct, 18, 136000, 88000);
check('wms preset fill leaves no tokens', !/\{(bbox|proj|width|height)\}/.test(wmsFill) && wmsFill.includes('CRS=EPSG:3857') && wmsFill.includes('WIDTH=256') && wmsFill.includes('BBOX='), wmsFill.slice(0, 120));
check('preset table has 12 states', ctx._satWmsPresets().length === 12);

// 9d) Worldwide WMS choice: German auto-pick, ELI manual pick ('eli:<id>'),
//     ELI auto-pick outside Germany (WMS layer preferred), unresolved -> null.
ctx._satWmsLayers = [
  { id: 'usgs', name: 'USGS Imagery', url: 'https://usgs/{z}/{x}/{y}', tile_scheme: 'xyz', max_zoom: 20, country_code: 'US', attribution_text: 'USGS' },
  { id: 'naip', name: 'NAIP', url: 'https://naip/?BBOX={bbox}', tile_scheme: 'wms', max_zoom: 18, country_code: 'US', attribution_text: 'USDA' },
];
ctx._cfg = { enabled: true, lat: 52.34539, lon: 10.39986, src: 'wms' };
let wc = ctx._satWmsChoice();
check('wms choice: German coords auto-pick Niedersachsen', wc && wc.name === 'Niedersachsen (DOP20)' && wc.scheme === 'wms');
ctx._cfg = { enabled: true, lat: 38.9, lon: -77.0, src: 'wms', wms_preset: 'eli:naip' };
wc = ctx._satWmsChoice();
check('wms choice: eli: pick wins', wc && wc.name === 'NAIP' && wc.scheme === 'wms' && wc.maxzoom === 18);
ctx._cfg = { enabled: true, lat: 38.9, lon: -77.0, src: 'wms', wms_preset: 'eli:missing' };
check('wms choice: eli pick not resolved -> auto-picks WMS layer', ctx._satWmsChoice() && ctx._satWmsChoice().name === 'NAIP');
ctx._cfg = { enabled: true, lat: 52.34539, lon: 10.39986, src: 'wms', wms_preset: 'bw' };
check('wms choice: stored German preset outside its bbox ignored', ctx._satWmsChoice() && ctx._satWmsChoice().name === 'Niedersachsen (DOP20)');
ctx._cfg = { enabled: true, lat: 38.9, lon: -77.0, src: 'wms' };
wc = ctx._satWmsChoice();
check('wms choice: outside Germany auto-picks WMS layer first', wc && wc.name === 'NAIP');
ctx._satWmsLayers = [{ id: 'bd', name: 'BD Ortho', url: 'https://ign/{z}/{x}/{y}', tile_scheme: 'xyz', max_zoom: 19, country_code: 'FR' }];
check('wms choice: only XYZ layers -> null (strict WMS, Auto territory)', ctx._satWmsChoice() === null);
ctx._satWmsLayers = [];
check('wms choice: no layers, outside Germany -> null', ctx._satWmsChoice() === null);
check('wms choice via _satActiveSource (German)', (ctx._cfg = { enabled: true, lat: 52.34539, lon: 10.39986, src: 'wms' }, ctx._satActiveSource()).name === 'Niedersachsen (DOP20)');

// 9f) Defense-in-depth: _satLayerAct refuses a non-http(s) resolver URL
//     (mirrors the Custom-URL guard). A sole bad WMS layer fails closed to
//     null; a bad manual 'eli:' pick falls through to a valid WMS layer.
check('layer act: http(s) url -> act', (() => { const a = ctx._satLayerAct({ url: 'https://ok/?BBOX={bbox}', tile_scheme: 'wms', max_zoom: 18, name: 'OK' }); return a && a.template === 'https://ok/?BBOX={bbox}' && a.scheme === 'wms'; })());
check('layer act: javascript: url -> null', ctx._satLayerAct({ url: 'javascript:alert(1)//{bbox}', tile_scheme: 'wms', max_zoom: 18 }) === null);
check('layer act: protocol-relative url -> null', ctx._satLayerAct({ url: '//evil/?BBOX={bbox}', tile_scheme: 'wms' }) === null);
ctx._satWmsLayers = [{ id: 'bad', name: 'Bad', url: 'javascript:evil//{bbox}', tile_scheme: 'wms', max_zoom: 18, country_code: 'US' }];
ctx._cfg = { enabled: true, lat: 38.9, lon: -77.0, src: 'wms' };
check('wms choice: a non-http(s) WMS layer fails closed to null', ctx._satWmsChoice() === null);
ctx._satWmsLayers = [
  { id: 'naip', name: 'NAIP', url: 'https://naip/?BBOX={bbox}', tile_scheme: 'wms', max_zoom: 18, country_code: 'US' },
  { id: 'bad', name: 'Bad', url: 'javascript:evil//{bbox}', tile_scheme: 'wms', max_zoom: 18, country_code: 'US' },
];
ctx._cfg = { enabled: true, lat: 38.9, lon: -77.0, src: 'wms', wms_preset: 'eli:bad' };
check('wms choice: a bad eli: pick falls through to a valid WMS layer', ctx._satWmsChoice() && ctx._satWmsChoice().name === 'NAIP');

// 9e) ELI picker list drops duplicates of the German presets (same service
//     hostname, e.g. the ELI Niedersachsen DOP20 vs the Autogarden preset).
ctx._satWmsLayers = [
  { id: 'ni-eli', name: 'Niedersachsen DOP20', url: 'https://opendata.lgln.niedersachsen.de/doorman/noauth/dop_wms?FORMAT=image/png&BBOX={bbox}', tile_scheme: 'wms', max_zoom: 18, country_code: 'DE' },
  { id: 'naip', name: 'NAIP', url: 'https://naip.example/?BBOX={bbox}', tile_scheme: 'wms', max_zoom: 18, country_code: 'US' },
];
check('ELI list drops German-preset duplicate', ctx._satWmsEliLayers().length === 1 && ctx._satWmsEliLayers()[0].id === 'naip');

// 10) _satPickWorkingLayer selection (async; _probeTile + tile math stubbed so
//     the choice is tested without a network). Locks in: pick the earliest layer
//     that loads at the detail zoom; a WMS layer beats a tms that 404s at the
//     detail zoom (the actual bug); the degenerate path falls to the deepest
//     lower zoom a tiled layer serves; a total outage yields null.
(async () => {
  ctx._satTileXY = () => ({ x: 1, y: 1 });
  let loadSet = new Set();
  ctx._satFillTileUrl = function (act, z) { return act.scheme + '|' + act.template + '@' + z; };
  ctx._probeTile = (url) => Promise.resolve(loadSet.has(url));
  const pick = (ls, s) => ctx._satPickWorkingLayer.call(ctx, ls, s);

  loadSet = new Set(['wms|B@17', 'xyz|C@17']);
  let got = await pick([
    { id: 'A', url: 'A', tile_scheme: 'xyz', max_zoom: 20 },
    { id: 'B', url: 'B', tile_scheme: 'wms', max_zoom: 18 },
    { id: 'C', url: 'C', tile_scheme: 'xyz', max_zoom: 20 },
  ], { lat: 1, lon: 2, zoom: 17 });
  check('picker: earliest layer that loads at detail zoom wins', got && got.id === 'B');

  loadSet = new Set(['wms|N@17']);
  got = await pick([
    { id: 'USGS', url: 'U', tile_scheme: 'xyz', max_zoom: 20 },
    { id: 'NAIP', url: 'N', tile_scheme: 'wms', max_zoom: 18 },
  ], { lat: 1, lon: 2, zoom: 17 });
  check('picker: wms beats a tms that 404s at detail zoom', got && got.id === 'NAIP');

  loadSet = new Set(['xyz|U@16', 'xyz|U@15']);
  got = await pick([{ id: 'USGS', url: 'U', tile_scheme: 'xyz', max_zoom: 20 }], { lat: 1, lon: 2, zoom: 17 });
  check('picker: degenerate path picks the deepest served zoom', got && got.id === 'USGS' && got._eff_maxzoom === 16);

  loadSet = new Set();
  got = await pick([{ id: 'X', url: 'X', tile_scheme: 'xyz', max_zoom: 18 }], { lat: 1, lon: 2, zoom: 17 });
  check('picker: total outage -> null (degrades to Custom message)', got === null);

  console.log(fails ? ('\n' + fails + ' FAIL') : '\nALL PASS');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error('picker test error', e); process.exit(1); });
