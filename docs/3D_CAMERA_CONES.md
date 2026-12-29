# 3D Camera Cones & Residence View

Manual for the 3D house view and how camera field-of-view cones are computed
and rendered. The authoritative code is in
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
- Storey heights come from `_houseSpec().floorZ` (European-style houses
  override the defaults), read directly by the cone/wall builders.
- Garage bay doors honour the **placed garage door element's wall**
  (`front` → g.y, `back` → g.y+d) instead of a footprint-extremes heuristic
  that ignored the editor placement.

## Pan & floor display

- **Pan**: drag in the 3D view (and the editor preview) to shift the model;
  "home"/"fit" reset the pan offset. Zoom, rotate and pitch work as before.
  Right-drag or Shift-drag always pans; the pan toggle is guarded by the view
  lock.
- **Floor filter**: ALL / ground floor / upper floor / basement chips select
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

Synthetic, household-agnostic unit tests extract the real geometry methods
from `jarvis-panel.js` and assert behaviour on generic fixtures (no personal
plan data). They run in CI in the `frontend` job of
`.github/workflows/validate.yml`:

| Test | Covers |
|---|---|
| `tests/unit/cam-3d-cone.test.js` | FOV/aspect math, `_rayCast3d` wall clipping, ceiling/ground planes, opening gaps |
| `tests/unit/cam-3d-chords.test.js` | `_splitChord` wall/gap handling, window sill band (3–7 ft) |

`scripts/smoke_panel.js` additionally checks the frustum shape (`base`/`surf`/
`apex`) end-to-end in jsdom.
