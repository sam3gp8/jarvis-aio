# Geo anchor & geo context

How the floor plan's geographic calibration is stored, how the backend
recomputes the same coordinate system the frontend calibrates, and how
the global geo-context switch turns geo features off cleanly. Related:
[`FLOOR_PLAN_SATELLITE_IMAGERY.md`](FLOOR_PLAN_SATELLITE_IMAGERY.md) covers
the imagery sources themselves (open-data WMS / tile layers, ESRI is not
used).

## Why this exists

The editor could already calibrate the satellite overlay with a two-point
calibration, but the backend kernel model knew nothing about it. Every
geometric question that needs real metres — "how far is this point from
the property line", "8 m inside the north boundary" — needs one shared
coordinate system on both sides. This document is the contract for that
system: one formula set, mirrored exactly between frontend and backend.

## The coordinate system

The plan is drawn in plan units (default scale: 0.2 ft = `0.06096` m per
unit). The geo anchor maps a plan point to the earth via a local
tangent-plane approximation:

- Origin: `lat`, `lon` — the geo position of plan point `(ox, oy)`.
- `rot` — plan rotation in degrees, clockwise from north-up (`rot 0`: plan
  `+x` is east, `+y` is south).
- `mpu` — metres per plan unit.

Conversions (identical in `kernel/space_time.py` `GeoAnchor` and in
`frontend/jarvis-panel.js` `_satPlanToLatLon` / `_satLatLonToPlan`):

```
r = radians(rot)
east  = mpu * (dx*cos r - dy*sin r)
north = mpu * (-dx*sin r - dy*cos r)      # dx = x - ox, dy = y - oy
lat = anchor.lat + north / 111320
lon = anchor.lon + east / (111320 * cos(radians(anchor.lat)))
```

The inverse uses the same constants, so plan → lat/lon → plan round-trips
without drift (pinned by tests, including rotated anchors). The 15% mpu
deviation bound vs. the plan scale `0.06096` is the sanity check both
sides use to flag an off-scale drawing.

## Storage

The anchor lives inside the existing `floor_plan_sat` JSON config
(`lat`, `lon`, `rot`, `mpu`, `ox`, `oy`, plus display-only fields like
`zoom` / `opacity` / `src`). Two-point calibration in the editor solves
`lat`, `lon`, `rot`, `mpu` and stores them there. The backend rebuilds the
anchor from the same JSON with `GeoAnchor.from_settings()` — same defaults
(mpu falls back to the plan scale when missing/non-positive, `rot`
normalized to [0, 360)) — and `to_settings()` writes the anchor fields
back. `SpatialGraph` carries the anchor as an additive, optional field
(`geo_anchor`, default `None`); un-anchored plans work exactly as before.

## Global geo-context switch

`geo_context` (config key, default **on**, opt-out) is the single global
kill-switch for geo features:

- **On**: satellite layer renders, property-line cone splits apply, the
  backend anchor is `enabled`.
- **Off**: the satellite layer is hidden, geo-derived hints revert to
  the relative grid, and the backend anchor reports `enabled=False`.
  The stored calibration is untouched — re-enabling restores exactly
  what was there before.

The switch is stored via `jarvis/update_config` (allow-listed in
`PANEL_WRITABLE_KEYS`, exposed in the config payload), and the editor
checkbox in the Satellite section is its UI. The backend consumes it as
`GeoAnchor.from_settings(raw, geo_context=...)`.

## Tile request cap

`JarvisPanel.SAT_TILE_GRID_CAP = 9` bounds a render to at most
9 × 9 = 81 tiles. `_satTilesForVB` lowers the zoom until the visible
tile grid fits the cap and bails out below z12 instead of flooding the
provider. There is deliberately **no JS tile cache**: tiles are fetched
directly by the browser from the provider, so nothing is proxied through
JARVIS and the provider sees only the browser's request.

## Tests

`tests/unit/test_space_time_geo_anchor.py` pins: plan ↔ lat/lon and
plan ↔ metres round-trips across rotations and origin offsets, the
formula against an independent hand computation, settings round-trips
(dict and JSON), bad-input handling (`from_settings` returns `None`),
the geo-context switch, the 15% mpu plausibility bound, and the graph
carrying the anchor. Run it together with the other `space_time` tests:

```
python -m pytest tests/unit/test_space_time_geo_anchor.py \
    tests/unit/test_kernel_space_time.py \
    tests/unit/test_space_time_enforce.py \
    tests/unit/test_space_time_shadow.py -q
```

## What it enables next

With one shared coordinate system, the backend can now express real
metre distances from plan geometry — e.g. distance-to-property-line as a
derived, advisory-only string for the cognitive core (never a gate:
"outside the line" must never suppress an intrusion alert). The anchor
itself is pure geometry; policy about what to do with it lives elsewhere.
