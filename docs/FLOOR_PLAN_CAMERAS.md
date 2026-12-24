# Floor-Plan Cameras & FOV Help

Short manual for the camera editor in the floor-plan (Grundriss) panel.

## Placing a camera

1. Open the floor-plan editor and pick a floor.
2. **+ Camera** adds a camera at the plan centre. Bind its entity (dropdown),
   then drag the dot on the plan to move it. Right-click a dot to delete it.
3. **Save Layout** (bottom left) persists everything. Changes are only kept
   after you save — including FOV-help values (see below).

## Camera fields

| Field | Meaning |
|---|---|
| **aim** | Facing direction (0–359°). |
| **FOV** | Horizontal field of view in degrees (5–170°). |
| **range** | How far the camera sees (outdoor cameras). |
| **height** | Mounting height above this floor (used by the 3D cone). |
| **tilt** | Down-tilt in degrees (−60° … +30°, negative = looking down). |
| **INDOOR / OUTDOOR** | Indoor cones stop at walls; outdoor cones use the range. |

Height and tilt are stored with the camera. The 3D view renders cones from
height/tilt in the next step; until then the 2D cone is unaffected.

## FOV help (no manual needed)

The **FOV HELP** panel estimates the horizontal FOV from the lens printed on
the camera, so you don't need a datasheet:

- **Lens + Sensor** — enter the focal length (e.g. `2.8mm`) and pick the
  sensor size. The horizontal FOV is computed with the pinhole formula
  `2 · atan(sensorWidth / (2 · focalLength))`. The cone updates live as you
  type; **APPLY** confirms it.
- **Presets** — Wide 2.8 mm, Standard 3.6 mm, Tele 6 mm (keep the selected
  sensor).
- **Manual says diagonal** — if a datasheet only quotes a diagonal FOV,
  convert it with the aspect ratio (16:9 or 4:3):
  `tan(h/2) = tan(diag/2) · (W / √(W²+H²))`.
- **No idea? Use default 100° (estimated)** — a rough starting point.

Cones are **advisory approximations** — real lenses deviate a few degrees
from the pinhole model, so "close is fine". The `~est` badge marks FOVs that
came from the calculator instead of a manual setting.

Default sensor is 1/1.8″ (7.7 mm); pick the sensor that matches your camera
— it is stored per camera.

## Coverage readout

Under each camera, the editor shows what the cone covers, e.g.
`sees: Einfahrt 72% · Strasse 36%` (green = ≥ 70% of a room/zone).
After **Compute coverage**, a confirmation line appears:
`✓ confirms Einfahrt — The camera covers over 70% of the Einfahrt.`

## Power users: per-room ceiling height

Select a room and set **ceiling** (height above this floor) to override the
storey default for that room only. Leave it empty for the storey default.
The house is built from averages unless you measure it — nothing breaks if
you don't.
