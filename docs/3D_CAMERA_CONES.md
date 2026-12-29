# 3D Camera Cones & Residence View

Manual for the 3D house view (Zuhause → Kameras) and how camera field-of-view
cones are computed and rendered. Everything described here landed on
`feat/camera-rays-old-style-fixed` (Dec 2026); the authoritative code is in
`custom_components/jarvis/frontend/jarvis-panel.js` (`_house3dCameraCones`,
`_rayCast3d`, `buildExteriorFromPlan`).

## What you see

- Each camera renders a **rectangular frustum** (not a wedge): near face at the
  lens plane, far face at the camera's set range.
- Only the **left, right and bottom** planes are filled; the top plane is
  outline-only and the far end stays open. Solid vs. dashed edges indicate
  whether a segment actually hit an object.
- Cones are depth-interleaved with the house faces by nearest-vertex depth, so
  they never bleed through walls.
- **Outdoor cameras only**: a ground footprint (visible ground, camera-coloured)
  and a shadow polygon (ground hidden behind buildings). Buildings whose
  walls/roofs the cone stops at get a solid camera-coloured ground rim on the
  *facing edge only* — see "Occluder rims" below.

## How a cone is computed

1. **Apex** — from the camera's `height` above its own floor, clamped to the
   containing room's ceiling (a camera taller than its room would sit above
   the slab and clip instantly).
2. **Axis** — from `angle` + `tilt`; vertical FOV is derived from horizontal
   FOV + sensor aspect (16:9 default).
3. **Sampling** — every sample is one ray from the apex through a
   perimeter point of the frustum rectangle; near and far points share the same
   ray, so mantle quads are radial by construction.
4. **Collision** — `_rayCast3d` stops at the first hit: walls (per room,
   see below), door/window gaps with height ranges (doors 0–7 ft, windows
   3–7 ft), storey floor/ceiling slabs of **all** storeys, sloped roofs, the
   ground plane (z=0) and the ceiling clip. If a chord between two samples
   would cut a wall, a midpoint ray is inserted into both lists until no
   chord crosses a wall.

## Storey / height calculation

- Walls use each room's **own top** (`z1_ft` / `height_ft`), not the storey
  default — a greenhouse (8.2 ft) or a shed (6.6 ft) is no longer rendered as
  tall as the main house.
- Detached single-storey buildings use their own eave instead of the global
  one.
- Storey slab planes apply to **all** storeys for every camera, so rays going
  up or down are blocked by floors above and below too.
- The European-style house overrides storey heights via `_houseSpec`
  (`floorZ`: b −8.2…−0.4, 1f 0…9, 2f 10…19, attic 20…27 ft); the test
  harness patches `DEFAULT_FLOOR_Z` to these EZ values so it matches the
  browser exactly.
- Garage bay doors honour the **placed garage door element's wall**
  (`front` → g.y, `back` → g.y+d) instead of a footprint-extremes heuristic
  that ignored the editor placement.

## Pan & floor display

- **Pan**: drag in the 3D view (and the editor preview) to shift the model;
  "home"/"fit" reset the pan offset. Zoom, rotate and pitch work as before.
- **Floor filter**: ALL / Erdgeschoss / Obergeschoss / Keller chips select
  which storey the cones and the model show; cameras on other floors are
  hidden. The residence view is built from the same plan data as the 2D
  editor, so edits there appear here after save.

## Occluder rims (which building blocks what)

- A grid of **interior** rays is cast per outdoor camera (perimeter-only
  detection missed walls hit only by interior rays, e.g. the greenhouse
  east wall).
- A mark requires a first-hit point on a polygon edge (wall band at or below
  camera height; roof slope strictly above the lid) **and** no other room's
  footprint entered before the hit point in plan view — so a ray flying over
  a lower intervening roof does not mark a hidden wall.
- Only the marked edges are drawn, as solid lines on z=0. Indoor cameras get
  none (they clip at their own walls constantly).

## Tests

All checks run against the real plan data (fetched from the live HA
`config.json`):

| Test | Covers |
|---|---|
| `tests/unit/cam-3d-cone.test.js` | frustum geometry, near/far faces, wall clipping |
| `tests/unit/cam-rays.test.js` | ray casting, gaps, footprints |
| `tests/unit/cam-occlusion-diag.test.js` | no wall-crossing edges |
| `tests/unit/_check-occl.js` | occluder edges (incl. greenhouse + gartenhaus regressions) |
| `tests/unit/_check-garage-door.js` | bay doors on the placed element's wall |
| `tests/unit/_check-roofpass.js`, `_check-fresh-collision.js`, `_check-draworder2.js` | roof pass-through, collision, draw order |

## History (this branch)

The branch iterates through several frustum shapes before settling on the
rectangular, ray-sampled frustum above: apex-fan cones → open wedges →
storey-plane-only clipping → radial ray sampling → ceiling/ground clipping
restored → per-room heights + ground footprints/shadows + pan → depth keys
→ occluder rims (perimeter detection → interior-ray edge detection → plan-view
first-building rule) → garage-door wall fix. Two 180°/vertical-flip attempts
were reverted (`4b593ab`) — the frustum orientation is now exactly the
stored aim, nothing else.
