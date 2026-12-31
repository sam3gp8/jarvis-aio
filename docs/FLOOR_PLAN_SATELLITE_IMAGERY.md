# Floor-plan satellite imagery

How the floor-plan editor's satellite background works, which sources it
uses, and why no proprietary provider is built in.

## Sources

The **Imagery source** picker in the satellite section offers three
sources. All of them are open data; the browser fetches tiles directly
from the provider (see [Privacy](#privacy)).

| Source | What it is | Selection |
| --- | --- | --- |
| **Auto — open data** (default) | Open-licensed orthophotos resolved for the home coordinates from the OSM Editor Layer Index (ELI) | Probed in the browser; the sharpest layer whose tiles actually load wins |
| **WMS — open data (all countries)** | Strictly GetMap (WMS) layers: the 12 German state DOP20 presets (Autogarden's preset list) plus ELI WMS layers | Auto-pick, or a manual pick from the contextual dropdown |
| **Custom tile URL** | A user-supplied tile template | `{z}/{x}/{y}` (XYZ), `{-y}` (TMS row order), or `{bbox}` (WMS/ArcGIS export) |

## Auto — open data

`custom_components/jarvis/eli_imagery_resolver.py` downloads
`imagery.geojson` from the OSM Editor Layer Index
(`osmlab.github.io/editor-layer-index`) and caches it for 7 days under
`jarvis/cache/eli_imagery.geojson`. `filter_eli_geojson()` keeps only
layers whose polygon contains the home coordinates and whose licence is
open (CC-BY, Datenlizenz Deutschland, OGL, public domain, …).
Proprietary or OSM-editor-only sources (Esri, Bing, Google, Maxar,
Nearmap, …) are filtered out. The WebSocket command
`jarvis/floorplan/resolve_imagery` (`websocket.py`) returns the ranked
candidates; `_satPickWorkingLayer()` in `jarvis-panel.js` probes them in
the browser and keeps the sharpest one whose tiles actually load at the
detail zoom, recording a proven effective max zoom (ELI's advertised
`max_zoom` often over-promises — e.g. USGS advertises z20 but 404s
above z16 in rural areas).

## WMS — open data (all countries)

WMS is strictly GetMap: every tile is an EPSG:3857 `GetMap` request
(256 px) built by `_satFillTileUrl()`, exactly like Auto's WMS path
(PR #902). No XYZ/TMS fallback — if no WMS layer covers the location,
the UI says so and Auto is the right source.

The preset dropdown is **contextual** — it shows only the areas the
coordinates detect:

- **Inside a German state bbox:** the 12 German DOP20 presets
  (Autogarden's preset list, verbatim URL/layers/attribution) plus
  ELI WMS extras for the location, grouped by country.
- **Outside Germany:** only ELI WMS layers for the location, grouped by
  country (e.g. `NAIP` / `USGS` in the US, `SWISSIMAGE` in Switzerland).

Auto-pick: German preset inside a state bbox, else the best ELI WMS
layer. A manual pick only counts while it still fits the coordinates
(a German preset whose bbox no longer contains the point, or an ELI
layer no longer resolved, falls back to the auto-pick). ELI layers
that duplicate a German preset (same service hostname, e.g. the ELI
Niedersachsen DOP20 vs the Autogarden preset) are not shown twice.

Coordinate changes (Lat/Lon edits, "Use HA home coordinates", calibration
apply) force a re-resolve of both Auto and WMS lists, so a stale
location never survives a move.

Why keep the German presets at all, when ELI covers most of Germany?
ELI has gaps: at sample coordinates for **Bayern, Nordrhein-Westfalen
and Schleswig-Holstein** the resolver returns **0 open layers**, and
for **Bremen** it returns the *Niedersachsen* layer (bbox overlap).
The Autogarden presets fill those gaps and give an explicit state
choice. Elsewhere (e.g. Niedersachsen, the US) Auto already finds
the same layer — WMS there mainly offers the manual choice.

## Custom tile URL

A user-supplied template. `{z}/{x}/{y}` for standard XYZ, `{-y}` for
TMS row order, or a WMS/ArcGIS export URL with a `{bbox}` token (each
tile is requested in EPSG:3857). Only `http(s)` templates with the
required tokens are accepted.

## Privacy

Tiles are loaded **directly by the browser from the imagery provider**
— nothing goes to JARVIS or Home Assistant. The provider sees the
browser's IP address and can work out the approximate location from the
tiles requested. The ⓘ next to the source picker says this on hover.
On Auto, a quick check of a few open sources picks the sharpest that
works, so the coordinates briefly reach those sources too.

## Why ESRI is not built in

Esri World Imagery tiles can be fetched without an account, but that is
not an open licence. Esri's terms (and the underlying Maxar/Vantor
data) reserve reuse, caching and embedding in third-party products;
attribution is required. A built-in Esri layer in a distributed
integration such as jarvis-aio is exactly the reuse those terms do
not grant.

The original request for this feature asked for ESRI back in the
picker; the requester overlooked the licence conditions at the time
and corrected the decision once the terms were reviewed. ESRI was
therefore implemented only as an explicit opt-in, then removed
entirely (picker option, World Imagery template, settings whitelist)
so the panel ships open data only. A saved `src: 'esri'` falls back to
Auto. Users who genuinely want Esri can still use it via **Custom**
tile URL, at their own responsibility.

## Storage

Everything lives in the existing `floor_plan_sat` JSON blob (display
only; alignment math lat/lon/rot/mpu and two-point calibration are
untouched). New fields: `src` (`auto` | `wms` | `custom`) and
`wms_preset` (German preset key or `eli:<id>`). Legacy blobs without
these fields default to `auto` and keep every alignment value.

## Tests

`tests/unit/sat-source.test.js` — source selection, ESRI fallback,
WMS preset auto-pick, manual-pick validity, strict-GetMap choice,
WMS probe/picker regression. `tests/unit/sat-calib.test.js` —
alignment regression.

## Acknowledgements

The floor-plan satellite background was started by
[@illuminaticaxt-glitch](https://github.com/illuminaticaxt-glitch), who
also contributed the worldwide **WMS — open data** source: the 12 German
state DOP20 presets and the contextual picker (#903).
