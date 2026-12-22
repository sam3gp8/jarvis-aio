/**
 * JARVIS Command Center Panel
 * v7.94.0 (session 2 · audio routing fix, areas with icons+codes)
 *
 * Registered as a custom element via panel_custom. Home Assistant sets:
 *   - this.hass   — the hass object (live state, services, connection)
 *   - this.panel  — panel config from registration
 *   - this.narrow — true when viewport is narrow (mobile)
 *   - this.route  — route object
 *
 * This session: visual port of the HTML mockup. Live clock, mock data
 * elsewhere. Real HA data wiring comes in session 2.
 */

/* ===================================================================
 * JARVIS3D — rotatable axonometric 3D residence model (SVG).
 * Self-contained, no build/CDN. The DEFAULT HOUSE spec (dimensions,
 * room layout, garage doors, dormers) lives at the top of this IIFE;
 * edit it for a different home. Occupancy is data-driven from HA areas.
 * =================================================================== */
/* JARVIS Residence — 3D house core (v3 rebuild)
 * Real dimensions from the architect's ApexSketch; labels/layout from the JARVIS editor.
 * Pure-geometry axonometric projection rendered to SVG so it is (a) rotatable in the
 * browser and (b) rasterizable here via cairosvg for verification. Same math both places.
 * Works under Node (module.exports) and in the browser (window.JARVIS3D).
 */
/* JARVIS Residence — 3D house core (v3 rebuild)
 * Real dimensions from the architect's ApexSketch; labels/layout from the JARVIS editor.
 * Pure-geometry axonometric projection rendered to SVG so it is (a) rotatable in the
 * browser and (b) rasterizable here via cairosvg for verification. Same math both places.
 * Works under Node (module.exports) and in the browser (window.JARVIS3D).
 */
/* JARVIS Residence — 3D house core (v3 rebuild)
 * Real dimensions from the architect's ApexSketch; labels/layout from the JARVIS editor.
 * Pure-geometry axonometric projection rendered to SVG so it is (a) rotatable in the
 * browser and (b) rasterizable here via cairosvg for verification. Same math both places.
 * Works under Node (module.exports) and in the browser (window.JARVIS3D).
 */
/* JARVIS Residence — 3D house core (v3 rebuild)
 * Real dimensions from the architect's ApexSketch; labels/layout from the JARVIS editor.
 * Pure-geometry axonometric projection rendered to SVG so it is (a) rotatable in the
 * browser and (b) rasterizable here via cairosvg for verification. Same math both places.
 * Works under Node (module.exports) and in the browser (window.JARVIS3D).
 */
const JARVIS3D = (function () {
  'use strict';

  // ---------- real dimensions (feet) ----------
  var GW = 30, HW = 33, D = 24;                 // garage W, house W, depth
  var XG0 = 0, XGH = GW, XHE = GW + HW;         // garage 0..30, house 30..63
  var WALL = 9;                                 // 1st-floor wall height = main eave
  var BASE_RISE = 11, GBASE_RISE = 5;           // roof rises at pitch 1.0
  var RISE = BASE_RISE, RIDGE = WALL + RISE;    // main roof: eave 9 -> ridge 20
  var GWALL = 9, GRISE = GBASE_RISE, GRIDGE = GWALL + GRISE; // garage roof: eave 9 -> ridge 14
  var RY = D / 2;                               // ridge centerline (depth) = 12
  var OVH = 1.2;                                // roof overhang
  var SCALE = 8.6;                              // feet -> px
  var PITCH = 30 * Math.PI / 180;               // camera elevation
  var CENTER = [(XG0 + XHE) / 2, RY, WALL * 0.5]; // rotate about model center

  // ---------- per-render home spec (type/specs); fields left unset = approved default ----------
  // garageBays, dormersFront, dormersRear: counts · chimney: 'right'|'left'|'none' · pitch: roof-rise scale
  var SPEC = {};
  function applySpec(s) {
    SPEC = s || {};
    // Per-house storey heights (#attic-floor): spec.floorZ = { '1f': [z0, z1], ... } in feet.
    FLOOR_Z = {};
    Object.keys(DEFAULT_FLOOR_Z).forEach(function (k) { FLOOR_Z[k] = DEFAULT_FLOOR_Z[k]; });
    if (SPEC.floorZ) Object.keys(SPEC.floorZ).forEach(function (k) { var z = SPEC.floorZ[k]; if (Array.isArray(z) && z.length === 2) FLOOR_Z[k] = z; });
    var p = SPEC.pitch > 0 ? SPEC.pitch : 1;
    RISE = BASE_RISE * p; RIDGE = WALL + RISE;
    GRISE = GBASE_RISE * p; GRIDGE = GWALL + GRISE;
  }

  // ---------- palette (JARVIS dark-cyan HUD) ----------
  var C = {
    wallF: 'rgba(22,46,66,0.34)', wallS: 'rgba(0,242,254,0.5)',
    wallDk:'rgba(14,32,48,0.40)', wallSdk:'rgba(0,242,254,0.34)',
    roofF: 'rgba(10,24,36,0.94)', roofS: 'rgba(0,206,247,0.5)',
    roofDk:'rgba(6,17,27,0.96)',  roofSdk:'rgba(0,206,247,0.3)',
    gableF:'rgba(18,38,56,0.6)',  gableS:'rgba(0,242,254,0.46)',
    chimF: 'rgba(13,28,42,0.97)', chimS:'rgba(0,242,254,0.42)',
    doorOff:'rgba(0,242,254,0.10)', doorOn:'rgba(0,242,254,0.30)', doorS:'rgba(0,242,254,0.6)',
    doorOpen:'rgba(255,170,40,0.32)', doorOpenS:'rgba(255,190,72,0.95)', doorOpenGlow:'rgba(255,170,40,0.42)',
    winOff:'rgba(0,242,254,0.07)', winOn:'rgba(0,242,254,0.72)', winDom:'rgba(0,245,160,0.82)',
    glassOff:'rgba(0,242,254,0.32)', glassOn:'rgba(120,240,255,0.92)', glassDom:'rgba(150,255,210,0.95)',
    edge:'rgba(0,242,254,0.5)', dim:'rgba(0,242,254,0.26)', faint:'rgba(0,242,254,0.13)',
    glowOn:'rgba(0,242,254,0.5)', glowDom:'rgba(0,245,160,0.55)'
  };

  // ---------- projection (turntable axonometric, orthographic) ----------
  function rot(p, t) {
    var x = p[0] - CENTER[0], y = p[1] - CENTER[1], z = p[2] - CENTER[2];
    var c = Math.cos(t), s = Math.sin(t);
    return [x * c - y * s, x * s + y * c, z]; // rotated (rx, ry, z)
  }
  function project(p, thetaDeg) {
    var r = rot(p, thetaDeg * Math.PI / 180);
    return [-r[0] * SCALE, -(r[1] * Math.sin(PITCH) + r[2] * Math.cos(PITCH)) * SCALE];
  }
  function faceDepth(face, thetaDeg) {
    var t = thetaDeg * Math.PI / 180, cy = 0, cz = 0, n = face.p.length, i, r;
    for (i = 0; i < n; i++) { r = rot(face.p[i], t); cy += r[1]; cz += r[2]; }
    cy /= n; cz /= n;
    return cy * Math.cos(PITCH) - cz * Math.sin(PITCH); // larger = farther from camera
  }

  // ---------- face helpers ----------
  function F(list, pts, fill, stroke, sw, extra) {
    var o = { p: pts, f: fill, s: stroke || C.edge, w: (sw == null ? 0.9 : sw) };
    if (extra) for (var k in extra) o[k] = extra[k];
    list.push(o);
  }
  // quad on a vertical plane y=const (a wall facing front/back)
  function wallY(L, y, x0, x1, z0, z1, f, s, w) { F(L, [[x0,y,z0],[x1,y,z0],[x1,y,z1],[x0,y,z1]], f, s, w); }
  // gable end on plane x=const: wall rect + triangle to ridge
  function gableEnd(L, x, yA, yB, zWall, yPk, zPk, f, s, w) {
    F(L, [[x,yA,0],[x,yB,0],[x,yB,zWall],[x,yPk,zPk],[x,yA,zWall]], f, s, w);
  }

  // ---------- a lit window on the front/back plane (y=const) ----------
  function winY(L, GL, y, x0, x1, z0, z1, state, mull, faceOut, cols) {
    var f = state === 'dom' ? C.winDom : state === 'on' ? C.winOn : C.winOff;
    var st = state === 'dom' ? C.glassDom : state === 'on' ? C.glassOn : C.glassOff;
    var n = faceOut == null ? -0.06 : faceOut;
    var yy = y + n;
    F(L, [[x0,yy,z0],[x1,yy,z0],[x1,yy,z1],[x0,yy,z1]], f, st, 0.7);
    if (mull) {
      F(L, [[x0,yy,(z0+z1)/2],[x1,yy,(z0+z1)/2]], 'none', st, 0.4);
      var nc = cols || 2, k;
      for (k = 1; k < nc; k++) { var xm = x0 + (x1 - x0) * k / nc; F(L, [[xm,yy,z0],[xm,yy,z1]], 'none', st, 0.4); }
    }
    if (state !== 'off' && GL) {
      var g = state === 'dom' ? C.glowDom : C.glowOn;
      GL.push({ p: [[x0-1.4,yy,z0-1.4],[x1+1.4,yy,z0-1.4],[x1+1.4,yy,z1+1.4],[x0-1.4,yy,z1+1.4]], f: g });
    }
  }
  // window on the end plane (x=const)
  function winX(L, GL, x, y0, y1, z0, z1, state, mull, faceOut) {
    var f = state === 'dom' ? C.winDom : state === 'on' ? C.winOn : C.winOff;
    var st = state === 'dom' ? C.glassDom : state === 'on' ? C.glassOn : C.glassOff;
    var n = faceOut == null ? 0.06 : faceOut;
    var xx = x + n;
    F(L, [[xx,y0,z0],[xx,y1,z0],[xx,y1,z1],[xx,y0,z1]], f, st, 0.7);
    if (mull) {
      F(L, [[xx,y0,(z0+z1)/2],[xx,y1,(z0+z1)/2]], 'none', st, 0.4);
      F(L, [[xx,(y0+y1)/2,z0],[xx,(y0+y1)/2,z1]], 'none', st, 0.4);
    }
    if (state !== 'off' && GL) {
      var g = state === 'dom' ? C.glowDom : C.glowOn;
      GL.push({ p: [[xx,y0-1.4,z0-1.4],[xx,y1+1.4,z0-1.4],[xx,y1+1.4,z1+1.4],[xx,y0-1.4,z1+1.4]], f: g });
    }
  }

  // ---------- a door on a front/back plane (y=const). hinge 'left'|'right'; ----------
  // state 'open' → swings out (amber + glow), else flush cyan-dim. faceOut sets the side.
  function doorY(L, GL, y, x0, x1, z0, z1, faceOut, hinge, state) {
    var n = faceOut, yy = y + n;
    if (state !== 'open') {
      F(L, [[x0,yy,z0],[x1,yy,z0],[x1,yy,z1],[x0,yy,z1]], C.doorOff, C.doorS, 0.8, { cls: 'door' });
      return;
    }
    var w = x1 - x0, ang = 66 * Math.PI / 180, dir = n >= 0 ? 1 : -1;
    var dx = w * Math.cos(ang), dy = dir * w * Math.sin(ang);
    var hx = hinge === 'right' ? x1 : x0;
    var fx = hinge === 'right' ? x1 - dx : x0 + dx;
    var fy = yy + dy;
    if (GL) GL.push({ p: [[hx,yy,z0],[fx,fy,z0],[fx,fy,z1],[hx,yy,z1]], f: C.doorOpenGlow });
    F(L, [[x0,yy,z0],[x1,yy,z0],[x1,yy,z1],[x0,yy,z1]], 'rgba(2,8,14,0.92)', C.doorOpenS, 0.45);   // dark opening
    F(L, [[hx,yy,z0],[fx,fy,z0],[fx,fy,z1],[hx,yy,z1]], C.doorOpen, C.doorOpenS, 0.9, { cls: 'door door-open' }); // swung leaf
  }
  // ---------- a slanted cellar bulkhead at the base of the rear wall ----------
  function bulkhead(L, GL, x0, x1, state) {
    var open = state === 'open', yTop = D, zTop = 3.0, yBot = D + 2.6, xm = (x0 + x1) / 2;
    F(L, [[x0,yTop,0],[x0,yTop,zTop],[x0,yBot,0]], 'rgba(8,19,29,0.92)', C.dim, 0.5);   // left cheek
    F(L, [[x1,yTop,0],[x1,yTop,zTop],[x1,yBot,0]], 'rgba(8,19,29,0.92)', C.dim, 0.5);   // right cheek
    if (!open) {
      F(L, [[x0,yTop,zTop],[x1,yTop,zTop],[x1,yBot,0],[x0,yBot,0]], 'rgba(11,26,38,0.95)', C.doorS, 0.8, { cls: 'door' });
      F(L, [[xm,yTop,zTop],[xm,yBot,0]], 'none', C.doorS, 0.4);   // center seam
    } else {
      if (GL) GL.push({ p: [[x0,yTop,zTop],[x1,yTop,zTop],[x1,yTop,zTop+3.4],[x0,yTop,zTop+3.4]], f: C.doorOpenGlow });
      F(L, [[x0,yTop,zTop],[x1,yTop,zTop],[x1,yBot,0],[x0,yBot,0]], 'rgba(2,8,14,0.95)', C.doorOpenS, 0.5);  // hole into ground
      F(L, [[x0,yTop,zTop],[x1,yTop,zTop],[x1,yTop,zTop+3.4],[x0,yTop,zTop+3.4]], C.doorOpen, C.doorOpenS, 0.85, { cls: 'door door-open' }); // raised leaves
    }
  }

  function dormerFront(L, GL, cx, state) {
    var w = 6, yF = 1.6, zSill = WALL + 2.2, zHead = WALL + 6.2, zPk = WALL + 8.2, yBack = 6.2;
    var wf = 'rgba(14,30,44,0.96)', rf = 'rgba(8,19,29,0.97)', es = C.roofSdk;
    // side walls (triang│ following slope back into roof)
    F(L, [[cx-w/2,yF,zSill],[cx-w/2,yF,zHead],[cx-w/2,yBack,WALL+RISE*(1-(yBack)/RY)]], wf, es, 0.55);
    F(L, [[cx+w/2,yF,zSill],[cx+w/2,yF,zHead],[cx+w/2,yBack,WALL+RISE*(1-(yBack)/RY)]], wf, es, 0.55);
    // little gable roof (two slopes from the dormer peak back to the main slope)
    F(L, [[cx-w/2,yF,zHead],[cx,yF,zPk],[cx,yBack,WALL+RISE*(1-(yBack)/RY)+1.2],[cx-w/2,yBack,WALL+RISE*(1-(yBack)/RY)]], rf, es, 0.55);
    F(L, [[cx+w/2,yF,zHead],[cx,yF,zPk],[cx,yBack,WALL+RISE*(1-(yBack)/RY)+1.2],[cx+w/2,yBack,WALL+RISE*(1-(yBack)/RY)]], rf, es, 0.55);
    // front face (the bit that holds the window)
    F(L, [[cx-w/2,yF,zSill],[cx+w/2,yF,zSill],[cx+w/2,yF,zHead],[cx-w/2,yF,zHead]], wf, C.wallS, 0.7);
    F(L, [[cx-w/2,yF,zHead],[cx+w/2,yF,zHead],[cx,yF,zPk]], wf, C.wallS, 0.7);
    // window
    winY(L, GL, yF, cx-1.95, cx+1.95, zSill+0.4, zHead-0.4, state, true, -0.05);
  }
  // ---------- the rear dormer with a ROUND window (the upstairs bath) ----------
  function dormerRearRound(L, GL, cx, state) {
    var w = 7, yB = D - 1.6, zSill = WALL + 2.0, zHead = WALL + 6.6, zPk = WALL + 8.4, yFwd = D - 6.2;
    var wf = 'rgba(14,30,44,0.96)', rf = 'rgba(8,19,29,0.97)', es = C.roofSdk;
    var zSlope = function (yy) { return WALL + RISE * (1 - (D - yy) / RY); };
    F(L, [[cx-w/2,yB,zSill],[cx-w/2,yB,zHead],[cx-w/2,yFwd,zSlope(yFwd)]], wf, es, 0.55);
    F(L, [[cx+w/2,yB,zSill],[cx+w/2,yB,zHead],[cx+w/2,yFwd,zSlope(yFwd)]], wf, es, 0.55);
    F(L, [[cx-w/2,yB,zHead],[cx,yB,zPk],[cx,yFwd,zSlope(yFwd)+1.2],[cx-w/2,yFwd,zSlope(yFwd)]], rf, es, 0.55);
    F(L, [[cx+w/2,yB,zHead],[cx,yB,zPk],[cx,yFwd,zSlope(yFwd)+1.2],[cx+w/2,yFwd,zSlope(yFwd)]], rf, es, 0.55);
    F(L, [[cx-w/2,yB,zSill],[cx+w/2,yB,zSill],[cx+w/2,yB,zHead],[cx-w/2,yB,zHead]], wf, C.wallS, 0.7);
    F(L, [[cx-w/2,yB,zHead],[cx+w/2,yB,zHead],[cx,yB,zPk]], wf, C.wallS, 0.7);
    // round window approximated by an octagon on the y=yB plane
    var cz = (zSill + zHead) / 2 + 0.3, r = 1.7, pts = [], i, a;
    var f = state === 'dom' ? C.winDom : state === 'on' ? C.winOn : C.winOff;
    var stk = state === 'dom' ? C.glassDom : state === 'on' ? C.glassOn : C.glassOff;
    for (i = 0; i < 8; i++) { a = Math.PI / 8 + i * Math.PI / 4; pts.push([cx + r * Math.cos(a), yB - 0.05, cz + r * Math.sin(a)]); }
    F(L, pts, f, stk, 0.7);
    if (state !== 'off' && GL) GL.push({ p: [[cx-r-1.2,yB-0.05,cz-r-1.2],[cx+r+1.2,yB-0.05,cz-r-1.2],[cx+r+1.2,yB-0.05,cz+r+1.2],[cx-r-1.2,yB-0.05,cz+r+1.2]], f: state==='dom'?C.glowDom:C.glowOn });
  }

  // ---------- garage doors (count = SPEC.garageBays, default 3; fill the garage front) ----------
  function garageDoors(L, GL, state, openState) {
    var bays = SPEC.garageBays > 0 ? SPEC.garageBays : 3, gap = 1.8;
    var dw = (GW - gap * (bays + 1)) / bays, z0 = 0.4, z1 = 7.4, i, x0;
    var open = openState === 'open', lit = state === 'on' || state === 'dom';
    var f = open ? C.doorOpen : lit ? C.doorOn : C.doorOff;
    var s = open ? C.doorOpenS : lit ? C.glassOn : C.doorS;
    var cls = open ? 'gdoor door-open' : 'gdoor';
    for (i = 0; i < bays; i++) {
      x0 = gap + i * (dw + gap);
      F(L, [[x0,-0.06,z0],[x0+dw,-0.06,z0],[x0+dw,-0.06,z1],[x0,-0.06,z1]], f, s, 1.0, { cls: cls });
      for (var k = 1; k < 4; k++) { var zz = z0 + (z1 - z0) * k / 4; F(L, [[x0,-0.06,zz],[x0+dw,-0.06,zz]], 'none', s, 0.45); }
      if ((open || lit) && GL) GL.push({ p: [[x0-1.2,-0.06,z0],[x0+dw+1.2,-0.06,z0],[x0+dw+1.2,-0.06,z1+1.2],[x0-1.2,-0.06,z1+1.2]], f: open ? C.doorOpenGlow : C.glowOn });
    }
  }

  // ---------- BUILD: exterior shell + roof ----------
  // A roof slope drawn as fill strips (so a protruding dormer in front sorts correctly
  // per-strip instead of being swallowed by one big quad) plus a single crisp outline.
  function roofPlane(L, xL, xR, yE, zE, yR, zR, fill, stroke, sw) {
    var N = 12, i, xa, xb;
    for (i = 0; i < N; i++) {
      xa = xL + (xR - xL) * i / N; xb = xL + (xR - xL) * (i + 1) / N;
      F(L, [[xa,yE,zE],[xb,yE,zE],[xb,yR,zR],[xa,yR,zR]], fill, 'none', 0);
    }
    F(L, [[xL,yE,zE],[xR,yE,zE],[xR,yR,zR],[xL,yR,zR]], 'none', stroke, sw);
  }

  function buildShell(L, GL) {
    // garage walls
    wallY(L, 0, XG0, XGH, 0, GWALL, C.wallF, C.wallS, 0.85);            // garage front
    wallY(L, D, XG0, XGH, 0, GWALL, C.wallDk, C.wallSdk, 0.7);          // garage back
    gableEnd(L, XG0, 0, D, GWALL, RY, GRIDGE, C.gableF, C.gableS, 0.8); // garage left gable
    // house walls
    wallY(L, 0, XGH, XHE, 0, WALL, C.wallF, C.wallS, 0.85);             // house front
    wallY(L, D, XGH, XHE, 0, WALL, C.wallDk, C.wallSdk, 0.7);           // house back
    gableEnd(L, XHE, 0, D, WALL, RY, RIDGE, C.gableF, C.gableS, 0.85);  // house right gable (chimney end)
    gableEnd(L, XGH, 0, D, WALL, RY, RIDGE, C.gableF, C.gableSdk || C.gableS, 0.7); // house left gable (above garage)

    // garage roof (ridge ∥ house, lower)
    F(L, [[XG0-OVH,-OVH,GWALL],[XGH,-OVH,GWALL],[XGH,RY,GRIDGE],[XG0-OVH,RY,GRIDGE]], C.roofF, C.roofS, 0.85);  // front slope
    F(L, [[XG0-OVH,D+OVH,GWALL],[XGH,D+OVH,GWALL],[XGH,RY,GRIDGE],[XG0-OVH,RY,GRIDGE]], C.roofDk, C.roofSdk, 0.7); // back slope

    // main roof (strip-split so dormers in front sort correctly)
    roofPlane(L, XGH - OVH, XHE + OVH, -OVH, WALL, RY, RIDGE, C.roofF, C.roofS, 0.9);   // front slope
    roofPlane(L, XGH - OVH, XHE + OVH, D + OVH, WALL, RY, RIDGE, C.roofDk, C.roofSdk, 0.7); // back slope
  }

  function chimney(L, side) {
    if (side === 'none') return;
    var ya = 9.6, yb = 13.2, zt, x0, x1;
    if (side === 'left') { x0 = XG0; x1 = XG0 - 2.2; zt = GRIDGE + 4; }   // west gable (garage end)
    else { x0 = XHE; x1 = XHE + 2.2; zt = RIDGE + 4; }                    // default: east gable
    F(L, [[x1,ya,0],[x1,yb,0],[x1,yb,zt],[x1,ya,zt]], C.chimF, C.chimS, 0.7);      // outer
    F(L, [[x0,ya,0],[x1,ya,0],[x1,ya,zt],[x0,ya,zt]], 'rgba(8,19,29,0.97)', C.chimS, 0.6); // front side
    F(L, [[x0,yb,0],[x1,yb,0],[x1,yb,zt],[x0,yb,zt]], 'rgba(8,19,29,0.97)', C.dim, 0.5);    // back side
    F(L, [[x0,ya,zt],[x1,ya,zt],[x1,yb,zt],[x0,yb,zt]], 'rgba(0,242,254,0.08)', C.chimS, 0.5); // cap
  }

  // ---------- interior rooms (labels/layout from JARVIS editor; sizes from the plan) ----------
  // [x0, y0, w, d, label, occupancy-key]   (front y=0 .. rear y=24; garage 0..30, house 30..63)
  var ROOMS = {
    '1f': [
      [0, 0, 30, 24, 'GARAGE', 'garage'],
      [30, 0, 13, 11, 'DINING', 'dining room'],
      [43, 0, 20, 11, 'LIVING ROOM', 'living room'],
      [30, 13, 14, 11, 'KITCHEN', 'kitchen'],
      [49, 13, 14, 11, 'GUEST RM', 'guest room'],
      [44, 16.5, 5, 7.5, 'BATH', 'bath'],
      [43, 11, 20, 2, 'HALL', 'downstairs hallway'],
      [44, 3, 4, 8, 'STAIRS', 'stairs']
    ],
    '2f': [
      [31, 2, 15, 20, "ELIANA'S", "eliana's room"],
      [48, 2, 14, 20, 'MASTER', 'master bedroom'],
      [44, 16, 7, 8, 'BATH', 'bath'],
      [45, 11, 6, 5, 'U.HALL', 'upstairs hallway'],
      [45.5, 7, 4, 4, 'STAIRS', 'stairs']
    ],
    'b': [
      [30, 0, 33, 24, 'BASEMENT', 'basement']
    ]
  };
  var BSMT_ITEMS = [[34, 4, 'SUMP'], [34, 9.5, 'DEHUM'], [58, 9.5, 'ENERGY'], [58, 18, 'WASHER'], [46, 12, 'STAIRS']];
  var DEFAULT_FLOOR_Z = { '1f': [0.4, 8.6], '2f': [9.0, 13.8], 'attic': [14.2, 19.0], 'b': [-7, -0.6] };
  var FLOOR_Z = DEFAULT_FLOOR_Z;

  function roomBox(L, LBL, x0, y0, w, d, z0, z1, name, state) {
    var x1 = x0 + w, y1 = y0 + d, occ = state !== 'off';
    var mm = state === 'mmwave';
    // dom → mint; mmwave (active sensor) → punchy aqua-green, brighter than a
    // bare area flag so live detection reads at a glance; plain occ → cyan
    var ff = state === 'dom' ? 'rgba(0,245,160,0.15)' : mm ? 'rgba(30,255,180,0.22)' : occ ? 'rgba(0,242,254,0.13)' : 'rgba(0,242,254,0.035)';
    var ss = state === 'dom' ? 'rgba(130,255,205,0.9)' : mm ? 'rgba(70,255,195,1)' : occ ? 'rgba(0,242,254,0.62)' : 'rgba(0,242,254,0.24)';
    var sw = mm ? 1.3 : occ ? 1.0 : 0.6;
    var wf = state === 'dom' ? 'rgba(0,245,160,0.06)' : mm ? 'rgba(20,255,170,0.1)' : occ ? 'rgba(0,242,254,0.05)' : 'rgba(0,242,254,0.018)';
    F(L, [[x0,y0,z0],[x1,y0,z0],[x1,y1,z0],[x0,y1,z0]], ff, ss, sw * 0.7);            // floor
    F(L, [[x0,y0,z0],[x1,y0,z0],[x1,y0,z1],[x0,y0,z1]], wf, ss, sw * 0.5);
    F(L, [[x0,y1,z0],[x1,y1,z0],[x1,y1,z1],[x0,y1,z1]], wf, ss, sw * 0.5);
    F(L, [[x0,y0,z0],[x0,y1,z0],[x0,y1,z1],[x0,y0,z1]], wf, ss, sw * 0.5);
    F(L, [[x1,y0,z0],[x1,y1,z0],[x1,y1,z1],[x1,y0,z1]], wf, ss, sw * 0.5);
    LBL.push({ x: (x0 + x1) / 2, y: (y0 + y1) / 2, z: z0 + 0.2, t: name, st: state, big: w > 14 });
    if (occ) LBL.push({ x: (x0 + x1) / 2, y: (y0 + y1) / 2, z: z1 - 0.5, st: state, dot: true });
  }

  // Extrude a room from its actual polygon (3b-1): floor = the polygon, one wall
  // quad per edge. Same occupancy styling as roomBox.
  function roomPrism(L, LBL, pts, z0, z1, name, state) {
    var occ = state !== 'off', mm = state === 'mmwave';
    var ff = state === 'dom' ? 'rgba(0,245,160,0.15)' : mm ? 'rgba(30,255,180,0.22)' : occ ? 'rgba(0,242,254,0.13)' : 'rgba(0,242,254,0.035)';
    var ss = state === 'dom' ? 'rgba(130,255,205,0.9)' : mm ? 'rgba(70,255,195,1)' : occ ? 'rgba(0,242,254,0.62)' : 'rgba(0,242,254,0.24)';
    var sw = mm ? 1.3 : occ ? 1.0 : 0.6;
    var wf = state === 'dom' ? 'rgba(0,245,160,0.06)' : mm ? 'rgba(20,255,170,0.1)' : occ ? 'rgba(0,242,254,0.05)' : 'rgba(0,242,254,0.018)';
    F(L, pts.map(function (p) { return [p[0], p[1], z0]; }), ff, ss, sw * 0.7);   // floor polygon
    for (var i = 0; i < pts.length; i++) {                                        // walls: one quad per edge
      var a = pts[i], b = pts[(i + 1) % pts.length];
      F(L, [[a[0], a[1], z0], [b[0], b[1], z0], [b[0], b[1], z1], [a[0], a[1], z1]], wf, ss, sw * 0.5);
    }
    var cx = 0, cy = 0, mnx = 1e9, mxx = -1e9;
    pts.forEach(function (p) { cx += p[0]; cy += p[1]; mnx = Math.min(mnx, p[0]); mxx = Math.max(mxx, p[0]); });
    cx /= pts.length; cy /= pts.length;
    LBL.push({ x: cx, y: cy, z: z0 + 0.2, t: name, st: state, big: (mxx - mnx) > 14 });
    if (occ) LBL.push({ x: cx, y: cy, z: z1 - 0.5, st: state, dot: true });
  }


  // ---------- attic under explicit roofs (#attic-floor) ----------
  // Height of the roof surface at (x,y): linear from eave to ridge across the
  // roof's short span. Null when no explicit roof covers the point.
  function _roofZAt(roofs, x, y) {
    for (var i = 0; i < (roofs || []).length; i++) {
      var q = roofs[i];
      if (x < q.x - 0.01 || x > q.x + q.w + 0.01 || y < q.y - 0.01 || y > q.y + q.d + 0.01) continue;
      if (q.eave_ft == null || q.ridge_ft == null) continue;
      var ax = q.ridge_axis ? q.ridge_axis === 'x' : q.w >= q.d;
      var half = ax ? q.d / 2 : q.w / 2, off = ax ? Math.abs(y - (q.y + q.d / 2)) : Math.abs(x - (q.x + q.w / 2));
      return q.eave_ft + (q.ridge_ft - q.eave_ft) * Math.max(0, 1 - off / Math.max(half, 0.01));
    }
    return null;
  }
  // The ridge line of the roof over (x,y), plus where that roof crosses height `cap`:
  // { k: axis index (0=x, 1=y), v: ridge position, cuts: [positions] }.
  function _roofOver(roofs, x, y) {
    for (var i = 0; i < (roofs || []).length; i++) { var q = roofs[i]; if (x >= q.x - 0.01 && x <= q.x + q.w + 0.01 && y >= q.y - 0.01 && y <= q.y + q.d + 0.01) return q; }
    return null;
  }
  // Height of roof q's surface above (x,y), extended past its edges (no bounds test).
  function _roofZOf(q, x, y) {
    if (!q || q.eave_ft == null || q.ridge_ft == null) return null;
    var ax = q.ridge_axis ? q.ridge_axis === 'x' : q.w >= q.d;
    var half = ax ? q.d / 2 : q.w / 2, off = ax ? Math.abs(y - (q.y + q.d / 2)) : Math.abs(x - (q.x + q.w / 2));
    return q.eave_ft + (q.ridge_ft - q.eave_ft) * Math.max(0, 1 - off / Math.max(half, 0.01));
  }
  function _ridgeOf(roofs, x, y, cap) {
    for (var i = 0; i < (roofs || []).length; i++) {
      var q = roofs[i];
      if (x >= q.x - 0.01 && x <= q.x + q.w + 0.01 && y >= q.y - 0.01 && y <= q.y + q.d + 0.01) {
        var ax = q.ridge_axis ? q.ridge_axis === 'x' : q.w >= q.d;
        var v = ax ? q.y + q.d / 2 : q.x + q.w / 2, half = ax ? q.d / 2 : q.w / 2, cuts = [v];
        if (cap != null && q.eave_ft != null && q.ridge_ft != null && cap > q.eave_ft && cap < q.ridge_ft) {
          var off = half * (1 - (cap - q.eave_ft) / (q.ridge_ft - q.eave_ft));
          cuts.push(v - off, v + off);
        }
        return { k: ax ? 1 : 0, v: v, cuts: cuts.sort(function (a, b) { return a - b; }) };
      }
    }
    return null;
  }
  // Clip polygon pts to the half-plane p[k] <= v (keep=-1) or p[k] >= v (keep=1).
  function _clipHalf(pts, k, v, keep) {
    var out = [];
    for (var i = 0; i < pts.length; i++) {
      var a = pts[i], b = pts[(i + 1) % pts.length];
      var ina = keep * (a[k] - v) >= -1e-9, inb = keep * (b[k] - v) >= -1e-9;
      if (ina) out.push(a);
      if (ina !== inb) { var t = (v - a[k]) / (b[k] - a[k]); out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]); }
    }
    return out;
  }
  // An opening onto the floor below (e.g. above a room without a ceiling): amber
  // light translucent grey, so it reads as a void rather than a room (#attic-floor).
  function voidPrism(L, LBL, pts, z0, z1, name) {
    var st = 'rgba(205,215,225,0.42)', wf = 'rgba(205,215,225,0.05)';
    F(L, pts.map(function (p) { return [p[0], p[1], z0]; }), 'rgba(205,215,225,0.10)', st, 0.5);
    for (var i = 0; i < pts.length; i++) {
      var a = pts[i], b = pts[(i + 1) % pts.length];
      F(L, [[a[0], a[1], z0], [b[0], b[1], z0], [b[0], b[1], z1], [a[0], a[1], z1]], wf, st, 0.35);
    }
    var cx = 0, cy = 0; pts.forEach(function (p) { cx += p[0]; cy += p[1]; });
    LBL.push({ x: cx / pts.length, y: cy / pts.length, z: z0 + 0.2, t: name, st: 'off', big: true });
  }
  // Plain gable for explicit roofs: two smooth slopes + two gable ends, no
  // shingle strips (they read as hatching once the roof is see-through).
  function plainGable(L, x0, y0, x1, y1, zE, zR, axis) {
    var ov = OVH, ax = axis ? axis === 'x' : (x1 - x0) >= (y1 - y0);
    if (ax) {
      var yC = (y0 + y1) / 2;
      F(L, [[x0 - ov, y0 - ov, zE], [x1 + ov, y0 - ov, zE], [x1 + ov, yC, zR], [x0 - ov, yC, zR]], C.roofF, C.roofS, 0.85);
      F(L, [[x0 - ov, y1 + ov, zE], [x1 + ov, y1 + ov, zE], [x1 + ov, yC, zR], [x0 - ov, yC, zR]], C.roofDk, C.roofSdk, 0.7);
      F(L, [[x0, y0, zE], [x0, y1, zE], [x0, yC, zR]], C.gableF, C.gableS, 0.7);
      F(L, [[x1, y0, zE], [x1, y1, zE], [x1, yC, zR]], C.gableF, C.gableS, 0.7);
      return { axis: 'x', front: y0, back: y1, eave: zE, ridge: zR, mid: yC, a: x0, b: x1 };
    }
    var xC = (x0 + x1) / 2;
    F(L, [[x0 - ov, y0 - ov, zE], [x0 - ov, y1 + ov, zE], [xC, y1 + ov, zR], [xC, y0 - ov, zR]], C.roofF, C.roofS, 0.85);
    F(L, [[x1 + ov, y0 - ov, zE], [x1 + ov, y1 + ov, zE], [xC, y1 + ov, zR], [xC, y0 - ov, zR]], C.roofDk, C.roofSdk, 0.7);
    F(L, [[x0, y0, zE], [x1, y0, zE], [xC, y0, zR]], C.gableF, C.gableS, 0.7);
    F(L, [[x0, y1, zE], [x1, y1, zE], [xC, y1, zR]], C.gableF, C.gableS, 0.7);
    return { axis: 'y', front: y0, back: y1, eave: zE, ridge: zR, mid: xC, a: y0, b: y1 };
  }
  // A real door or window (from the plan's floor.openings): o = {kind, x, y, w, axis
  // ('x' = wall runs along x), out (-1/1 = outside side), z0_ft, z1_ft}, in feet.
  function drawOpening(L, GL, o, st) {
    var w = Math.max(o.w, 0.8), z0 = o.z0_ft, z1 = o.z1_ft, off = (o.out || -1) * 0.07;
    if (o.kind === 'door') {
      var wall = o.axis === 'x' ? (o.out < 0 ? 'front' : 'back') : (o.out < 0 ? 'left' : 'right');
      doorOnWall(L, GL, wall, o.x, o.y, w, z0, z1, !!o.open);
    } else if (o.axis === 'x') winY(L, GL, o.y, o.x - w / 2, o.x + w / 2, z0, z1, st, w > 2.5, off);
    else winX(L, GL, o.x, o.y - w / 2, o.y + w / 2, z0, z1, st, w > 2.5, off);
  }
  function _openingRoomState(rooms, o, stOf, lights) {
    var px = o.axis === 'x' ? o.x : o.x - (o.out || -1) * 1.5, py = o.axis === 'x' ? o.y - (o.out || -1) * 1.5 : o.y;
    for (var i = 0; i < (rooms || []).length; i++) if (_ptInPoly(px, py, _roomCorners(rooms[i]))) {
      var st = stOf(rooms[i].name);
      return st === 'off' && lights && lights[String(rooms[i].name).toLowerCase()] ? 'on' : st;   // lights on -> lit window
    }
    return 'off';
  }
  // Lights on in a room (#attic-floor): warm floor wash + a lamp glowing under the ceiling.
  var _LAMPS = [];   // hover targets for lamps, collected per render
  function lightMark(L, GL, pts, z0, z1, names, room) {
    var cx = 0, cy = 0; pts.forEach(function (p) { cx += p[0]; cy += p[1]; }); cx /= pts.length; cy /= pts.length;
    F(L, pts.map(function (p) { return [p[0], p[1], z0 + 0.05]; }), 'rgba(255,184,90,0.16)', 'rgba(255,200,120,0.5)', 0.6);
    var zl = Math.max(z0 + 1, z1 - 0.6), r = 0.9;
    F(L, [[cx - r, cy, zl], [cx, cy - r, zl], [cx + r, cy, zl], [cx, cy + r, zl]], 'rgba(255,214,140,0.95)', 'rgba(255,230,170,1)', 0.8);
    if (GL) GL.push({ p: [[cx - 3, cy, zl], [cx, cy - 3, zl], [cx + 3, cy, zl], [cx, cy + 3, zl]], f: 'rgba(255,190,90,0.45)' });
    _LAMPS.push({ x: cx, y: cy, z: zl, names: Array.isArray(names) ? names : [], room: room || '' });
  }
  function _underRoof(plan, fk, r, z) {
    if (!(plan.roof || []).length || fk === 'roof' || fk === 'b' || fk === 'bsmt') return false;
    if (fk === 'attic') return true;
    var pts = _roomCorners(r), cx = 0, cy = 0; pts.forEach(function (p) { cx += p[0]; cy += p[1]; }); cx /= pts.length; cy /= pts.length;
    var q = _roofOver(plan.roof, cx, cy);
    return !!q && pts.some(function (p) { var zr = _roofZOf(q, p[0], p[1]); return zr != null && zr < z[1]; });
  }
  // A room under the roof: floor at z0, ceiling at its storey top (z1) where the
  // roof is higher, on the roof slope where it is lower. Walls and ceiling are split
  // at the ridge and where the slope meets z1, so every face stays planar.
  function atticPrism(L, LBL, pts, z0, z1, roofs, name, state) {
    var cx0 = 0, cy0 = 0; pts.forEach(function (p) { cx0 += p[0]; cy0 += p[1]; }); cx0 /= pts.length; cy0 /= pts.length;
    var rg = _ridgeOf(roofs, cx0, cy0, z1);
    if (!rg) return roomPrism(L, LBL, pts, z0, z1, name, state);
    var rq = _roofOver(roofs, cx0, cy0);
    var zt = function (p) { var z = _roofZOf(rq, p[0], p[1]); z = z == null ? z1 : Math.min(z1, z - 0.15); return Math.max(z0 + 0.3, z); };
    var occ = state !== 'off', mm = state === 'mmwave';
    var ff = state === 'dom' ? 'rgba(0,245,160,0.15)' : mm ? 'rgba(30,255,180,0.22)' : occ ? 'rgba(0,242,254,0.13)' : 'rgba(0,242,254,0.035)';
    var ss = state === 'dom' ? 'rgba(130,255,205,0.9)' : mm ? 'rgba(70,255,195,1)' : occ ? 'rgba(0,242,254,0.62)' : 'rgba(0,242,254,0.24)';
    var sw = mm ? 1.3 : occ ? 1.0 : 0.6;
    var wf = state === 'dom' ? 'rgba(0,245,160,0.06)' : mm ? 'rgba(20,255,170,0.1)' : occ ? 'rgba(0,242,254,0.05)' : 'rgba(0,242,254,0.018)';
    var K = rg.k, cuts = rg.cuts;
    F(L, pts.map(function (p) { return [p[0], p[1], z0]; }), ff, ss, sw * 0.7);       // floor
    for (var i = 0; i < pts.length; i++) {                                            // walls, split at every cut
      var a = pts[i], b = pts[(i + 1) % pts.length], ts = [0, 1];
      cuts.forEach(function (c) { if ((a[K] - c) * (b[K] - c) < 0) ts.push((c - a[K]) / (b[K] - a[K])); });
      ts.sort(function (p, q) { return p - q; });
      for (var j = 0; j < ts.length - 1; j++) {
        var u = [a[0] + (b[0] - a[0]) * ts[j], a[1] + (b[1] - a[1]) * ts[j]], w = [a[0] + (b[0] - a[0]) * ts[j + 1], a[1] + (b[1] - a[1]) * ts[j + 1]];
        F(L, [[u[0], u[1], z0], [w[0], w[1], z0], [w[0], w[1], zt(w)], [u[0], u[1], zt(u)]], wf, ss, sw * 0.5);
      }
    }
    var edges = [-1e9].concat(cuts, [1e9]);                                           // ceiling, one planar piece per band
    for (var e = 0; e < edges.length - 1; e++) {
      var h = _clipHalf(_clipHalf(pts, K, edges[e], 1), K, edges[e + 1], -1);
      if (h.length >= 3) F(L, h.map(function (p) { return [p[0], p[1], zt(p)]; }), wf, ss, sw * 0.6);
    }
    LBL.push({ x: cx0, y: cy0, z: z0 + 0.2, t: name, st: state, big: true });
    if (occ) LBL.push({ x: cx0, y: cy0, z: z0 + 2, st: state, dot: true });
  }


  // interior door on an x=const wall (shown on the floor-plan views)
  function intDoorX(L, x, y0, y1, z0, z1, state) {
    if (state === 'open') {
      var w = y1 - y0, ang = 58 * Math.PI / 180;
      var fy = y0 + w * Math.cos(ang), fx = x + w * Math.sin(ang);   // swing into the kitchen (+x)
      F(L, [[x,y0,z0],[fx,fy,z0],[fx,fy,z1],[x,y0,z1]], C.doorOpen, C.doorOpenS, 0.8, { cls: 'door door-open' });
    } else {
      F(L, [[x,y0,z0],[x,y1,z0],[x,y1,z1],[x,y0,z1]], 'rgba(0,242,254,0.14)', C.doorS, 0.7, { cls: 'door' });
    }
  }
  // interior door on a y=const wall (e.g. the basement door in the rear foundation wall)
  function intDoorY(L, y, x0, x1, z0, z1, faceOut, hinge, state) {
    var n = faceOut == null ? -0.06 : faceOut, yy = y + n;
    if (state !== 'open') {
      F(L, [[x0,yy,z0],[x1,yy,z0],[x1,yy,z1],[x0,yy,z1]], 'rgba(0,242,254,0.14)', C.doorS, 0.7, { cls: 'door' });
      return;
    }
    var w = x1 - x0, ang = 58 * Math.PI / 180, dir = n >= 0 ? 1 : -1;
    var dx = w * Math.cos(ang), dy = dir * w * Math.sin(ang);
    var hx = hinge === 'right' ? x1 : x0, fx = hinge === 'right' ? x1 - dx : x0 + dx, fy = yy + dy;
    F(L, [[hx,yy,z0],[fx,fy,z0],[fx,fy,z1],[hx,yy,z1]], C.doorOpen, C.doorOpenS, 0.8, { cls: 'door door-open' });
  }

  function buildRooms(floor, lit, doors, L, LBL) {
    var stOf = function (n) { var s = lit[String(n).toLowerCase()]; return s === 'dom' ? 'dom' : s === 'mmwave' ? 'mmwave' : s ? 'on' : 'off'; };
    var dOf = function (k) { return doors && doors[k] === 'open' ? 'open' : 'closed'; };
    var z = FLOOR_Z[floor] || FLOOR_Z['1f'];
    (ROOMS[floor] || []).forEach(function (r) { roomBox(L, LBL, r[0], r[1], r[2], r[3], z[0], z[1], r[4], stOf(r[5])); });
    if (floor === '1f') intDoorX(L, XGH, 19.5, 22.5, z[0], z[0] + 6.5, dOf('kitchen_garage')); // kitchen ↔ garage
    if (floor === 'b') {
      intDoorY(L, D, 33.5, 38.5, z[0] + 0.3, z[1] - 0.1, -0.06, 'left', dOf('basement'));      // basement door (foot of the cellar stairs, inline w/ the bulkhead above)
      BSMT_ITEMS.forEach(function (it) { LBL.push({ x: it[0], y: it[1], z: z[1] - 0.3, t: it[2], st: 'off', small: true }); });
    }
  }

  function buildContext(L, floor) {
    var fe = 'rgba(0,242,254,0.13)';
    F(L, [[XG0,0,0],[XHE,0,0],[XHE,D,0],[XG0,D,0]], 'none', fe, 0.5);   // footprint
    F(L, [[XGH,0,0],[XGH,D,0]], 'none', fe, 0.4);                       // garage/house split
    if (floor === '2f') {
      var rw = 'rgba(0,242,254,0.10)';
      F(L, [[XGH,-OVH,WALL],[XHE,-OVH,WALL],[XHE,RY,RIDGE],[XGH,RY,RIDGE]], 'none', rw, 0.4);
      F(L, [[XGH,D+OVH,WALL],[XHE,D+OVH,WALL],[XHE,RY,RIDGE],[XGH,RY,RIDGE]], 'none', rw, 0.4);
      F(L, [[XGH,RY,RIDGE],[XHE,RY,RIDGE]], 'none', 'rgba(0,242,254,0.16)', 0.5);
    }
  }

  // ---------- data-driven build: geometry from the editor's rooms (feet) (v7.94.0) ----------
  var DEFAULT_CENTER = [(XG0 + XHE) / 2, RY, WALL * 0.5];
  function _planZ(fk) { var A = { bsmt: 'b', basement: 'b' }; return FLOOR_Z[fk] || FLOOR_Z[A[fk]] || FLOOR_Z['1f']; }
  function _planFloorKey(plan, floor) { if (plan[floor]) return floor; var A = { b: 'bsmt', bsmt: 'b' }; return plan[A[floor]] ? A[floor] : floor; }
  function extWalls(L, x0, y0, x1, y1, z0, z1) {
    F(L, [[x0,y0,z0],[x1,y0,z0],[x1,y0,z1],[x0,y0,z1]], C.wallF,  C.wallS,   0.7); // front  (y=y0)
    F(L, [[x0,y1,z0],[x1,y1,z0],[x1,y1,z1],[x0,y1,z1]], C.wallDk, C.wallSdk, 0.7); // back   (y=y1)
    F(L, [[x0,y0,z0],[x0,y1,z0],[x0,y1,z1],[x0,y0,z1]], C.wallDk, C.wallSdk, 0.7); // left   (x=x0)
    F(L, [[x1,y0,z0],[x1,y1,z0],[x1,y1,z1],[x1,y0,z1]], C.wallF,  C.wallS,   0.7); // right  (x=x1)
  }
  function _roomCorners(r) {
    if (r.points && r.points.length >= 3) return r.points;
    var x = r.x || 0, y = r.y || 0, w = r.w || 0, d = r.d || 0;
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
  }
  function _ptInPoly(px, py, pts) {
    var inside = false;
    for (var i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      var xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
      if (((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / (yj - yi) + xi)) inside = !inside;
    }
    return inside;
  }
  // Exterior walls from the real outline (3b-2a): an edge is an outside wall unless the
  // point just past it lands inside another enclosed room (i.e. it's a shared wall).
  // Decompose an orthogonal footprint (axis-aligned room bboxes) into rectangular masses.
  // One rectangle for a rectangular footprint; several for an L/T. (v7.94.0)
  // x-intervals of an orthogonal room polygon at scanline y (bay-aware decomposition, v7.94.0).
  function _polyScanX(pts, ym) {
    var xs = [];
    for (var i = 0; i < pts.length; i++) {
      var a = pts[i], b = pts[(i + 1) % pts.length];
      if ((a[1] <= ym && b[1] > ym) || (b[1] <= ym && a[1] > ym)) xs.push(a[0] + (ym - a[1]) / (b[1] - a[1]) * (b[0] - a[0]));
    }
    xs.sort(function (p, q) { return p - q; });
    var ivs = [];
    for (var k = 0; k + 1 < xs.length; k += 2) ivs.push([xs[k], xs[k + 1]]);
    return ivs;
  }
  function _footprintMasses(rooms) {
    var encl = (rooms || []).filter(function (r) { return r.type !== 'outdoor' && r.type !== 'stairs' && r.type !== 'door'; });
    if (!encl.length) return [];
    var ys = [];
    encl.forEach(function (r) { _roomCorners(r).forEach(function (p) { ys.push(p[1]); }); });
    ys = ys.sort(function (a, b) { return a - b; }).filter(function (v, i, a) { return i === 0 || Math.abs(v - a[i - 1]) > 0.01; });
    var rects = [];
    for (var i = 0; i < ys.length - 1; i++) {
      var y0 = ys[i], y1 = ys[i + 1], ym = (y0 + y1) / 2, ivs = [];
      encl.forEach(function (r) { _polyScanX(_roomCorners(r), ym).forEach(function (iv) { ivs.push(iv); }); });
      ivs.sort(function (a, b) { return a[0] - b[0]; });
      var merged = [];
      // Bridge small gaps (<=2.5 ft): rooms drawn a few units apart are the same
      // building sketched loosely — joining them yields ONE roof mass instead of
      // a gable per room. Detached buildings sit far enough away to stay split.
      ivs.forEach(function (iv) { var last = merged[merged.length - 1]; if (last && iv[0] <= last[1] + 2.5) last[1] = Math.max(last[1], iv[1]); else merged.push([iv[0], iv[1]]); });
      merged.forEach(function (iv) { rects.push({ x0: iv[0], y0: y0, x1: iv[1], y1: y1 }); });
    }
    var changed = true;
    while (changed) {
      changed = false;
      for (var a = 0; a < rects.length; a++) {
        if (!rects[a]) continue;
        for (var b = a + 1; b < rects.length; b++) {
          if (!rects[b]) continue;
          var A = rects[a], B = rects[b];
          if (Math.abs(A.x0 - B.x0) < 0.01 && Math.abs(A.x1 - B.x1) < 0.01 && (Math.abs(A.y1 - B.y0) < 2.5 || Math.abs(B.y1 - A.y0) < 2.5)) {
            A.y0 = Math.min(A.y0, B.y0); A.y1 = Math.max(A.y1, B.y1); rects[b] = null; changed = true;
          }
        }
      }
      rects = rects.filter(Boolean);
    }
    return rects;
  }
  function extWallsPoly(L, rooms, z0, z1) {
    var encl = (rooms || []).filter(function (r) { return r.type !== 'outdoor' && r.type !== 'stairs' && r.type !== 'door'; });
    var corners = [];
    encl.forEach(function (r) { _roomCorners(r).forEach(function (c) { corners.push(c); }); });
    function inAny(px, py, skip) { return encl.some(function (rr) { return rr !== skip && _ptInPoly(px, py, _roomCorners(rr)); }); }
    var segs = [];
    encl.forEach(function (r) {
      var pts = _roomCorners(r), cx = 0, cy = 0;
      pts.forEach(function (p) { cx += p[0]; cy += p[1]; }); cx /= pts.length; cy /= pts.length;
      for (var i = 0; i < pts.length; i++) {
        var a = pts[i], b = pts[(i + 1) % pts.length];
        var dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
        if (L2 < 1e-6) continue;
        var ts = [0, 1];
        corners.forEach(function (c) {
          var t = ((c[0] - a[0]) * dx + (c[1] - a[1]) * dy) / L2;
          if (t <= 0.001 || t >= 0.999) return;
          if (Math.hypot(c[0] - (a[0] + dx * t), c[1] - (a[1] + dy * t)) < 0.05) ts.push(t);
        });
        ts.sort(function (p, q) { return p - q; });
        var nx = -dy, ny = dx, len = Math.hypot(nx, ny) || 1; nx /= len; ny /= len;
        var mmx = (a[0] + b[0]) / 2, mmy = (a[1] + b[1]) / 2;
        if ((mmx + nx - cx) * (mmx + nx - cx) + (mmy + ny - cy) * (mmy + ny - cy) < (mmx - nx - cx) * (mmx - nx - cx) + (mmy - ny - cy) * (mmy - ny - cy)) { nx = -nx; ny = -ny; }
        var front = ny < -0.3;
        for (var k = 0; k < ts.length - 1; k++) {
          var t0 = ts[k], t1 = ts[k + 1]; if (t1 - t0 < 0.001) continue;
          var tm = (t0 + t1) / 2, smx = a[0] + dx * tm, smy = a[1] + dy * tm;
          if (inAny(smx + nx * 1.5, smy + ny * 1.5, r)) continue;
          segs.push({ a: [a[0] + dx * t0, a[1] + dy * t0], b: [a[0] + dx * t1, a[1] + dy * t1], front: front });
        }
      }
    });
    // Merge collinear + adjacent same-shade segments into continuous runs so each wall is
    // ONE stroked quad, not one per room edge (that seam was the "break") (v7.94.0).
    function nr(p, q) { return Math.abs(p[0] - q[0]) < 0.06 && Math.abs(p[1] - q[1]) < 0.06; }
    function coll(a, b, c) { var LL = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; return Math.abs(((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / LL) < 0.06; }
    var used = new Array(segs.length).fill(false);
    for (var s = 0; s < segs.length; s++) {
      if (used[s]) continue;
      used[s] = true;
      var A = segs[s].a, B = segs[s].b, fr = segs[s].front, grew = true;
      while (grew) {
        grew = false;
        for (var j = 0; j < segs.length; j++) {
          if (used[j] || segs[j].front !== fr) continue;
          var ta = segs[j].a, tb = segs[j].b;
          if (!coll(A, B, ta) || !coll(A, B, tb)) continue;
          if (nr(tb, A)) { A = ta; used[j] = true; grew = true; }
          else if (nr(ta, A)) { A = tb; used[j] = true; grew = true; }
          else if (nr(ta, B)) { B = tb; used[j] = true; grew = true; }
          else if (nr(tb, B)) { B = ta; used[j] = true; grew = true; }
        }
      }
      F(L, [[A[0], A[1], z0], [B[0], B[1], z0], [B[0], B[1], z1], [A[0], A[1], z1]], fr ? C.wallF : C.wallDk, fr ? C.wallS : C.wallSdk, 0.7);
    }
  }
  // ----- generalized roofs over the derived footprint (v7.94.0) -----
  function _oneFloorTop() { return FLOOR_Z['1f'][1]; }                                  // 1st-floor eave
  function _roofRise(spanShort) { var p = SPEC.pitch != null ? SPEC.pitch : 1; return (spanShort / 2) * 0.9 * Math.max(p, 0.08); }

  function gableRoofOver(L, GL, x0, y0, x1, y1, zE, minRise, pitchOv, axis) {
    var W = x1 - x0, Dd = y1 - y0, ov = OVH, alongX = axis ? axis === 'x' : W >= Dd, span = alongX ? Dd : W;
    var p = pitchOv != null ? pitchOv : (SPEC.pitch != null ? SPEC.pitch : 1);
    var rise = Math.max((span / 2) * 0.9 * Math.max(p, 0.08), minRise || 0), zR = zE + rise;
    if (alongX) {
      var yC = (y0 + y1) / 2;
      roofPlane(L, x0 - ov, x1 + ov, y0 - ov, zE, yC, zR, C.roofF, C.roofS, 0.85);                       // front
      F(L, [[x0-ov,y1+ov,zE],[x1+ov,y1+ov,zE],[x1+ov,yC,zR],[x0-ov,yC,zR]], C.roofDk, C.roofSdk, 0.7);   // back
      gableEnd(L, x0, y0, y1, zE, yC, zR, C.gableF, C.gableS, 0.8);
      gableEnd(L, x1, y0, y1, zE, yC, zR, C.gableF, C.gableS, 0.8);
      return { axis: 'x', front: y0, back: y1, eave: zE, ridge: zR, mid: yC, a: x0, b: x1 };
    }
    var xC = (x0 + x1) / 2;
    F(L, [[x0-ov,y0-ov,zE],[x0-ov,y1+ov,zE],[xC,y1+ov,zR],[xC,y0-ov,zR]], C.roofF, C.roofS, 0.85);
    F(L, [[x1+ov,y0-ov,zE],[x1+ov,y1+ov,zE],[xC,y1+ov,zR],[xC,y0-ov,zR]], C.roofDk, C.roofSdk, 0.7);
    F(L, [[x0,y0,zE],[x1,y0,zE],[xC,y0,zR]], C.gableF, C.gableS, 0.8);
    F(L, [[x0,y1,zE],[x1,y1,zE],[xC,y1,zR]], C.gableF, C.gableS, 0.8);
    return { axis: 'y', eave: zE, ridge: zR };
  }

  // ---------- gambrel (Dutch Colonial "barn") gable end: wall + steep lower + shallow upper ----------
  function gambrelEnd(L, x, yA, yB, zWall, yKa, yKb, zK, yPk, zPk, f, s) {
    F(L, [[x,yA,0],[x,yB,0],[x,yB,zWall],[x,yKb,zK],[x,yPk,zPk],[x,yKa,zK],[x,yA,zWall]], f, s, 0.8);
  }
  function gambrelEndY(L, y, xA, xB, zWall, xKa, xKb, zK, xPk, zPk, f, s) {
    F(L, [[xA,y,0],[xB,y,0],[xB,y,zWall],[xKb,y,zK],[xPk,y,zPk],[xKa,y,zK],[xA,y,zWall]], f, s, 0.8);
  }
  // gambrel roof: two slopes per face (steep lower ~60deg, shallow upper). Knuckle at KH of the
  // half-span in / KV of the rise up — 2nd-floor windows live in the steep lower slope, high off
  // the wall. Returns a gable-compatible object plus knuckle data so dormers ride the lower slope.
  function gambrelRoofOver(L, GL, x0, y0, x1, y1, zE, minRise, pitchOv) {
    var W = x1 - x0, Dd = y1 - y0, ov = OVH, alongX = W >= Dd, span = alongX ? Dd : W;
    var p = pitchOv != null ? pitchOv : (SPEC.pitch != null ? SPEC.pitch : 1);
    var rise = Math.max((span / 2) * 0.9 * Math.max(p, 0.08), minRise || 0), zR = zE + rise;
    var KH = 0.42, KV = 0.64, zK = zE + rise * KV;
    if (alongX) {
      var yC = (y0 + y1) / 2, yKa = y0 + (yC - y0) * KH, yKb = y1 - (y1 - yC) * KH;
      roofPlane(L, x0 - ov, x1 + ov, y0 - ov, zE, yKa, zK, C.roofF, C.roofS, 0.85);                 // front lower (steep)
      roofPlane(L, x0 - ov, x1 + ov, yKa, zK, yC, zR, C.roofF, C.roofS, 0.85);                       // front upper (shallow)
      F(L, [[x0-ov,y1+ov,zE],[x1+ov,y1+ov,zE],[x1+ov,yKb,zK],[x0-ov,yKb,zK]], C.roofDk, C.roofSdk, 0.7);   // back lower
      F(L, [[x0-ov,yKb,zK],[x1+ov,yKb,zK],[x1+ov,yC,zR],[x0-ov,yC,zR]], C.roofDk, C.roofSdk, 0.7);          // back upper
      gambrelEnd(L, x0, y0, y1, zE, yKa, yKb, zK, yC, zR, C.gableF, C.gableS);
      gambrelEnd(L, x1, y0, y1, zE, yKa, yKb, zK, yC, zR, C.gableF, C.gableS);
      return { axis: 'x', front: y0, back: y1, eave: zE, ridge: zR, mid: yC, a: x0, b: x1, knuckleZ: zK, knuckleFront: yKa, knuckleBack: yKb };
    }
    var xC = (x0 + x1) / 2, xKa = x0 + (xC - x0) * KH, xKb = x1 - (x1 - xC) * KH;
    F(L, [[x0-ov,y0-ov,zE],[x0-ov,y1+ov,zE],[xKa,y1+ov,zK],[xKa,y0-ov,zK]], C.roofF, C.roofS, 0.85);       // left lower
    F(L, [[xKa,y0-ov,zK],[xKa,y1+ov,zK],[xC,y1+ov,zR],[xC,y0-ov,zR]], C.roofF, C.roofS, 0.85);             // left upper
    F(L, [[x1+ov,y0-ov,zE],[x1+ov,y1+ov,zE],[xKb,y1+ov,zK],[xKb,y0-ov,zK]], C.roofDk, C.roofSdk, 0.7);     // right lower
    F(L, [[xKb,y0-ov,zK],[xKb,y1+ov,zK],[xC,y1+ov,zR],[xC,y0-ov,zR]], C.roofDk, C.roofSdk, 0.7);           // right upper
    gambrelEndY(L, y0, x0, x1, zE, xKa, xKb, zK, xC, zR, C.gableF, C.gableS);
    gambrelEndY(L, y1, x0, x1, zE, xKa, xKb, zK, xC, zR, C.gableF, C.gableS);
    return { axis: 'y', eave: zE, ridge: zR };
  }

  function hipRoofOver(L, GL, x0, y0, x1, y1, zE, minRise) {
    var W = x1 - x0, Dd = y1 - y0, ov = OVH, span = Math.min(W, Dd);
    var rise = Math.max(_roofRise(span), minRise || 0), zR = zE + rise, inset = span / 2;
    if (Dd > W) {   // deeper than wide → ridge runs along y, not a pyramid
      var xC = (x0 + x1) / 2, a = y0 + inset, b = y1 - inset;
      if (b < a) { a = b = (y0 + y1) / 2; }
      F(L, [[x0-ov,y0-ov,zE],[x0-ov,y1+ov,zE],[xC,b,zR],[xC,a,zR]], C.roofF, C.roofS, 0.85);   // left
      F(L, [[x1+ov,y0-ov,zE],[x1+ov,y1+ov,zE],[xC,b,zR],[xC,a,zR]], C.roofDk, C.roofSdk, 0.7); // right
      F(L, [[x0-ov,y0-ov,zE],[x1+ov,y0-ov,zE],[xC,a,zR]], C.roofF, C.roofS, 0.8);              // front hip
      F(L, [[x0-ov,y1+ov,zE],[x1+ov,y1+ov,zE],[xC,b,zR]], C.roofDk, C.roofSdk, 0.7);           // back hip
      return { axis: 'y', front: y0, eave: zE, ridge: zR, mid: xC, a: x0, b: x1 };
    }
    var yC = (y0 + y1) / 2;
    var a = x0 + inset, b = x1 - inset; if (b < a) { a = b = (x0 + x1) / 2; }
    F(L, [[x0-ov,y0-ov,zE],[x1+ov,y0-ov,zE],[b,yC,zR],[a,yC,zR]], C.roofF, C.roofS, 0.85);   // front
    F(L, [[x0-ov,y1+ov,zE],[x1+ov,y1+ov,zE],[b,yC,zR],[a,yC,zR]], C.roofDk, C.roofSdk, 0.7); // back
    F(L, [[x0-ov,y0-ov,zE],[x0-ov,y1+ov,zE],[a,yC,zR]], C.roofF, C.roofS, 0.8);              // left hip
    F(L, [[x1+ov,y0-ov,zE],[x1+ov,y1+ov,zE],[b,yC,zR]], C.roofDk, C.roofSdk, 0.7);           // right hip
    return { axis: 'x', front: y0, eave: zE, ridge: zR, mid: yC, a: a, b: b };
  }

  function flatRoofOver(L, GL, x0, y0, x1, y1, zTop) {
    var ov = OVH * 0.5;
    F(L, [[x0-ov,y0-ov,zTop],[x1+ov,y0-ov,zTop],[x1+ov,y1+ov,zTop],[x0-ov,y1+ov,zTop]], C.roofF, C.roofS, 0.85);
    extWalls(L, x0 - ov, y0 - ov, x1 + ov, y1 + ov, zTop, zTop + 1.0);   // parapet
    return { axis: 'flat', eave: zTop, ridge: zTop + 1.0 };
  }

  function dormersOn(L, GL, roof, count, wSt, rear, positions, states) {
    wSt = wSt || 'off';
    var nD = positions && positions.length ? positions.length : count;
    if (!nD || nD < 1 || !roof || roof.axis !== 'x') return;
    var a = roof.a, b = roof.b, eave = roof.eave, ridge = roof.ridge, mid = roof.mid;
    if (roof.knuckleZ != null) { ridge = roof.knuckleZ; mid = rear ? roof.knuckleBack : roof.knuckleFront; }  // gambrel: dormers ride the steep lower slope
    var edge = rear ? (roof.back != null ? roof.back : (2 * mid - roof.front)) : roof.front;
    var sgn = rear ? -1 : 1;
    var slope = (mid - edge) !== 0 ? (ridge - eave) / Math.abs(mid - edge) : 0;
    var dw = 5, proj = 5.5, i;
    for (i = 0; i < nD; i++) {
      var frac = positions && positions.length ? positions[i] : (i + 1) / (nD + 1);
      var cx = a + (b - a) * frac;
      var yFace = edge + sgn * 1.4, yBack = edge + sgn * proj;
      var zBack = eave + Math.abs(yBack - edge) * slope;
      var zSill = eave + 0.9, zHead = zSill + 3.4, zPk = zHead + 1.5, out = sgn * -0.06;
      F(L, [[cx-dw/2,yFace,zSill],[cx+dw/2,yFace,zSill],[cx+dw/2,yFace,zHead],[cx-dw/2,yFace,zHead]], 'rgba(14,30,44,0.97)', C.wallS, 0.7);
      F(L, [[cx-dw/2,yFace,zHead],[cx+dw/2,yFace,zHead],[cx,yFace,zPk]], 'rgba(14,30,44,0.97)', C.wallS, 0.7);
      F(L, [[cx-dw/2,yFace,zSill],[cx-dw/2,yFace,zHead],[cx-dw/2,yBack,zBack]], 'rgba(9,22,34,0.94)', C.roofSdk, 0.55);   // cheek L
      F(L, [[cx+dw/2,yFace,zSill],[cx+dw/2,yFace,zHead],[cx+dw/2,yBack,zBack]], 'rgba(9,22,34,0.94)', C.roofSdk, 0.55);   // cheek R
      F(L, [[cx-dw/2,yFace,zHead],[cx,yFace,zPk],[cx,yBack,zBack],[cx-dw/2,yBack,zBack]], C.roofF, C.roofS, 0.6);         // gable slope L
      F(L, [[cx+dw/2,yFace,zHead],[cx,yFace,zPk],[cx,yBack,zBack],[cx+dw/2,yBack,zBack]], C.roofF, C.roofS, 0.6);         // gable slope R
      var _dst = (states && states[i] != null) ? states[i] : wSt;
      winY(L, GL, yFace, cx - 1.7, cx + 1.7, zSill + 0.3, zHead - 0.3, _dst, true, out);
    }
  }

  function garageDoorsOn(L, GL, x0, x1, yF, state, baysState) {
    var bays = SPEC.garageBays > 0 ? SPEC.garageBays : 3, gap = 1.8;
    var W = x1 - x0, dw = (W - gap * (bays + 1)) / bays, z0 = 0.4, z1 = 7.2, n = -0.06, i, gx, k;
    if (dw <= 1) { gap = 0.6; dw = (W - gap * (bays + 1)) / bays; }
    if (dw <= 0) return;
    var litD = state === 'on' || state === 'dom';
    var f = litD ? C.doorOn : C.doorOff, s = litD ? C.glassOn : C.doorS;
    for (i = 0; i < bays; i++) {
      gx = x0 + gap + i * (dw + gap);
      var bayOpen = baysState && baysState[i] && baysState[i].open;
      if (bayOpen) {
        // door rolled up: amber opening + a raised panel at the top
        F(L, [[gx,yF+n-0.35,z0],[gx+dw,yF+n-0.35,z0],[gx+dw,yF+n-0.35,z1-1.4],[gx,yF+n-0.35,z1-1.4]], 'rgba(255,170,40,0.12)', C.doorOpenS, 0.6, { cls: 'door-open' });
        F(L, [[gx,yF+n,z1-1.4],[gx+dw,yF+n,z1-1.4],[gx+dw,yF+n,z1],[gx,yF+n,z1]], C.doorOpen, C.doorOpenS, 1.0, { cls: 'gdoor door-open' });
        if (GL) GL.push({ p: [[gx-1.2,yF+n,z0],[gx+dw+1.2,yF+n,z0],[gx+dw+1.2,yF+n,z1+1.2],[gx-1.2,yF+n,z1+1.2]], f: C.doorOpenGlow });
      } else {
        F(L, [[gx,yF+n,z0],[gx+dw,yF+n,z0],[gx+dw,yF+n,z1],[gx,yF+n,z1]], f, s, 1.0, { cls: 'gdoor' });
        for (k = 1; k < 4; k++) { var zz = z0 + (z1 - z0) * k / 4; F(L, [[gx,yF+n,zz],[gx+dw,yF+n,zz]], 'none', s, 0.45); }
        if (litD && GL) GL.push({ p: [[gx-1.2,yF+n,z0],[gx+dw+1.2,yF+n,z0],[gx+dw+1.2,yF+n,z1+1.2],[gx-1.2,yF+n,z1+1.2]], f: C.glowOn });
      }
    }
  }

  function chimneyAt(L, xEdge, yc, zTop, outward) {
    var ya = yc - 1.8, yb = yc + 1.8, x0 = xEdge, x1 = xEdge + outward * 2.2;
    F(L, [[x1,ya,0],[x1,yb,0],[x1,yb,zTop],[x1,ya,zTop]], C.chimF, C.chimS, 0.7);
    F(L, [[x0,ya,0],[x1,ya,0],[x1,ya,zTop],[x0,ya,zTop]], 'rgba(8,19,29,0.97)', C.chimS, 0.6);
    F(L, [[x0,yb,0],[x1,yb,0],[x1,yb,zTop],[x0,yb,zTop]], 'rgba(8,19,29,0.97)', C.dim, 0.5);
    F(L, [[x0,ya,zTop],[x1,ya,zTop],[x1,yb,zTop],[x0,yb,zTop]], 'rgba(0,242,254,0.08)', C.chimS, 0.5);
  }
  // #324: a free-standing chimney stack that rises through the roof at an
  // interior (x,y) — a European central chimney, vs chimneyAt's edge stack.
  function chimneyStack(L, cx, cy, zBase, zTop) {
    var r = 1.3, xa = cx - r, xb = cx + r, ya = cy - r, yb = cy + r;
    F(L, [[xb,ya,zBase],[xb,yb,zBase],[xb,yb,zTop],[xb,ya,zTop]], C.chimF, C.chimS, 0.7);               // east
    F(L, [[xa,ya,zBase],[xa,yb,zBase],[xa,yb,zTop],[xa,ya,zTop]], 'rgba(8,19,29,0.97)', C.dim, 0.5);    // west
    F(L, [[xa,ya,zBase],[xb,ya,zBase],[xb,ya,zTop],[xa,ya,zTop]], 'rgba(8,19,29,0.97)', C.chimS, 0.6);  // front
    F(L, [[xa,yb,zBase],[xb,yb,zBase],[xb,yb,zTop],[xa,yb,zTop]], 'rgba(8,19,29,0.97)', C.dim, 0.5);    // back
    F(L, [[xa,ya,zTop],[xb,ya,zTop],[xb,yb,zTop],[xa,yb,zTop]], 'rgba(0,242,254,0.08)', C.chimS, 0.5);  // cap
  }

  // A Bilco-style bulkhead cellar door: a sloped wedge against the wall, high at
  // the house and low at the outer edge, split into two door panels (v7.94.0).
  function bulkheadDoor(L, GL, wall, cx, cy, w, open) {
    var depth = Math.max(w, 5.5), zHigh = 3.2, zLow = 0.2;   // ~28\u00b0 slope, low enough to clear windows
    var f = open ? C.doorOpen : C.doorOff, s = open ? C.doorOpenS : C.doorS, cls = open ? 'cellar-door door-open' : 'cellar-door';
    var dk = 'rgba(9,22,34,0.94)';
    if (wall === 'front' || wall === 'back') {
      var sgn = wall === 'front' ? -1 : 1, yw = cy, yo = cy + sgn * depth;
      F(L, [[cx-w/2,yw,zHigh],[cx,yw,zHigh],[cx,yo,zLow],[cx-w/2,yo,zLow]], f, s, 0.9, { cls: cls });      // left panel
      F(L, [[cx,yw,zHigh],[cx+w/2,yw,zHigh],[cx+w/2,yo,zLow],[cx,yo,zLow]], f, s, 0.9, { cls: cls });      // right panel
      F(L, [[cx-w/2,yw,0],[cx-w/2,yw,zHigh],[cx-w/2,yo,zLow],[cx-w/2,yo,0]], dk, s, 0.6);                  // left side
      F(L, [[cx+w/2,yw,0],[cx+w/2,yw,zHigh],[cx+w/2,yo,zLow],[cx+w/2,yo,0]], dk, s, 0.6);                  // right side
      F(L, [[cx-w/2,yo,0],[cx+w/2,yo,0],[cx+w/2,yo,zLow],[cx-w/2,yo,zLow]], dk, s, 0.6);                   // outer end
    } else {
      var sgnx = wall === 'left' ? -1 : 1, xw = cx, xo = cx + sgnx * depth;
      F(L, [[xw,cy-w/2,zHigh],[xw,cy,zHigh],[xo,cy,zLow],[xo,cy-w/2,zLow]], f, s, 0.9, { cls: cls });
      F(L, [[xw,cy,zHigh],[xw,cy+w/2,zHigh],[xo,cy+w/2,zLow],[xo,cy,zLow]], f, s, 0.9, { cls: cls });
      F(L, [[xw,cy-w/2,0],[xw,cy-w/2,zHigh],[xo,cy-w/2,zLow],[xo,cy-w/2,0]], dk, s, 0.6);
      F(L, [[xw,cy+w/2,0],[xw,cy+w/2,zHigh],[xo,cy+w/2,zLow],[xo,cy+w/2,0]], dk, s, 0.6);
      F(L, [[xo,cy-w/2,0],[xo,cy+w/2,0],[xo,cy+w/2,zLow],[xo,cy-w/2,zLow]], dk, s, 0.6);
    }
    if (open && GL) GL.push({ p: [[cx-w/2,cy,zHigh],[cx+w/2,cy,zHigh],[cx+w/2,cy,zHigh+1.5],[cx-w/2,cy,zHigh+1.5]], f: C.doorOpenGlow });
  }

  // A door on a footprint wall, open (swung) or closed, for placed exterior/cellar doors (v7.94.0).
  // A cased opening (open doorway / pass-through): a doorway frame with no leaf —
  // you see straight through it. Always open; marks a visual + flow connection
  // between the two rooms the wall separates (v7.94.0).
  function casedOnWall(L, GL, wall, cx, cy, w, z0, z1) {
    var horiz = (wall === 'front' || wall === 'back');
    var f = 'rgba(70,120,150,0.12)', s = 'rgba(120,185,215,0.8)';
    if (horiz) {
      var yy = cy + (wall === 'front' ? -0.06 : 0.06);
      F(L, [[cx-w/2,yy,z0],[cx+w/2,yy,z0],[cx+w/2,yy,z1],[cx-w/2,yy,z1]], f, s, 0.7, { cls: 'cased' });
    } else {
      var xx = cx + (wall === 'left' ? -0.06 : 0.06);
      F(L, [[xx,cy-w/2,z0],[xx,cy+w/2,z0],[xx,cy+w/2,z1],[xx,cy-w/2,z1]], f, s, 0.7, { cls: 'cased' });
    }
  }
  function doorOnWall(L, GL, wall, cx, cy, w, z0, z1, open) {
    var horiz = (wall === 'front' || wall === 'back');
    var f = open ? C.doorOpen : C.doorOff, s = open ? C.doorOpenS : C.doorS, cls = open ? 'door door-open' : 'door';
    var ang = 55 * Math.PI / 180;
    if (horiz) {
      var n = wall === 'front' ? -0.06 : 0.06, yy = cy + n;
      if (!open) { F(L, [[cx-w/2,yy,z0],[cx+w/2,yy,z0],[cx+w/2,yy,z1],[cx-w/2,yy,z1]], f, s, 0.9, { cls: cls }); }
      else {
        var dir = wall === 'front' ? -1 : 1, dx = w * Math.cos(ang), dy = dir * w * Math.sin(ang);
        F(L, [[cx-w/2,yy,z0],[cx-w/2+dx,yy+dy,z0],[cx-w/2+dx,yy+dy,z1],[cx-w/2,yy,z1]], f, s, 0.9, { cls: cls });
        if (GL) GL.push({ p: [[cx-w/2-1,yy,z0],[cx+w/2+1,yy,z0],[cx+w/2+1,yy+dy,z1+1],[cx-w/2-1,yy+dy,z1+1]], f: C.doorOpenGlow });
      }
    } else {
      var nx = wall === 'left' ? -0.06 : 0.06, xx = cx + nx;
      if (!open) { F(L, [[xx,cy-w/2,z0],[xx,cy+w/2,z0],[xx,cy+w/2,z1],[xx,cy-w/2,z1]], f, s, 0.9, { cls: cls }); }
      else {
        var dir2 = wall === 'left' ? -1 : 1, dx2 = dir2 * w * Math.sin(ang), dy2 = w * Math.cos(ang);
        F(L, [[xx,cy-w/2,z0],[xx+dx2,cy-w/2+dy2,z0],[xx+dx2,cy-w/2+dy2,z1],[xx,cy-w/2,z1]], f, s, 0.9, { cls: cls });
        if (GL) GL.push({ p: [[xx,cy-w/2-1,z0],[xx+dx2,cy+w/2+1,z0],[xx+dx2,cy+w/2+1,z1+1],[xx,cy-w/2-1,z1+1]], f: C.doorOpenGlow });
      }
    }
  }

  // Exterior walk-out doors / egress windows placed on the BASEMENT floor.
  // They anchor to the basement's resolved floor elevation (_planZ('bsmt'))
  // so they render at the basement's vertical level rather than at grade, and
  // respect custom z_ft + the basement ceiling. Sloped cellar bulkheads keep
  // their at-grade slope by design. Live open/closed state rides on e.open
  // (the mapped contact sensor). Shared by the whole-house and basement-only
  // views so the two paths can never drift (#747).
  function basementExtOpenings(L, GL, placedB, hb, minx, miny, maxx, maxy) {
    if (!hb || !placedB.length) return;
    var bz = _planZ('bsmt'), bf = bz[0], bc = bz[1];
    var wz0 = bf + 0.6, wz1 = Math.min(bf + 3.4, bc - 0.1);   // egress window on the basement wall
    var dz0 = bf + 0.3, dz1 = Math.min(bf + 6.4, bc - 0.1);   // walk-out door, clamped under the basement ceiling
    placedB.forEach(function (e) {
      var p = e.pos != null ? e.pos : 0.5, w = e.w || 4, horiz = (e.wall === 'front' || e.wall === 'back'), cx, cy;
      if (e.x != null) { cx = e.x; cy = e.y; }
      else if (e.wall === 'front') { cx = hb.x0 + p * (hb.x1 - hb.x0); cy = miny; }
      else if (e.wall === 'back') { cx = hb.x0 + p * (hb.x1 - hb.x0); cy = maxy; }
      else if (e.wall === 'left') { cx = (hb.x0 - minx < 3) ? minx : hb.x0; cy = hb.y0 + p * (hb.y1 - hb.y0); }
      else { cx = (maxx - hb.x1 < 3) ? maxx : hb.x1; cy = hb.y0 + p * (hb.y1 - hb.y0); }
      if (e.type === 'window') {
        if (horiz) winY(L, GL, cy, cx - w / 2, cx + w / 2, wz0, wz1, 'off', true, e.wall === 'front' ? -0.06 : 0.06);
        else winX(L, GL, cx, cy - w / 2, cy + w / 2, wz0, wz1, 'off', true, e.wall === 'left' ? -0.06 : 0.06);
      } else if (e.kind === 'cellar') {
        bulkheadDoor(L, GL, e.wall, cx, cy, Math.max(w, 5), e.open);
      } else {
        doorOnWall(L, GL, e.wall, cx, cy, Math.max(w, 3), dz0, dz1, e.open);
      }
    });
  }

  // Clean exterior shell for the whole-house view — presence shows as lit
  // windows, exactly like the original approved model, but built from the
  // editor's footprint + rooms + home type (v7.94.0).
  function buildExteriorFromPlan(opts, plan, minx, miny, maxx, maxy, ztop) {
    var lit = opts.lit || {}, L = [], GL = [], LBL = [];
    var wOf = function (n) { var s = lit[String(n).toLowerCase()]; return s === 'dom' ? 'dom' : s ? 'on' : 'off'; };
    var stories = SPEC.stories != null ? SPEC.stories : 1.5;
    var has2f = !!(plan['2f'] && plan['2f'].length);
    var rt = SPEC.roof || 'gable';
    var eave = (rt !== 'flat' && stories < 2 && has2f) ? _oneFloorTop() : ztop;
    var minRise = (rt !== 'flat' && stories < 2 && has2f) ? (ztop - eave) + 2.5 : 0;

    // Explicit roofs (#attic-floor): plan.roof holds one rectangle per roof —
    // {roof:'gable', ridge_axis:'x'|'y', eave_ft, ridge_ft} — for houses whose
    // real roofs the footprint heuristics can't guess (e.g. an annex whose ridge
    // runs across its short side). Each 1f room belongs to the roof over its centre.
    var _xr = (plan.roof || []).slice().sort(function (a, b) { return b.w * b.d - a.w * a.d; });
    var _xrOf = function (r) { var cx = r.x + r.w / 2, cy = r.y + r.d / 2; for (var i = 0; i < _xr.length; i++) { var q = _xr[i]; if (cx >= q.x && cx <= q.x + q.w && cy >= q.y && cy <= q.y + q.d) return q; } return null; };
    if (_xr.length && (plan['1f'] || []).length) {
      _xr.forEach(function (q) {
        var grp = (plan['1f'] || []).filter(function (r) { return _xrOf(r) === q; });
        if (grp.length) extWallsPoly(L, grp, 0, q.eave_ft != null ? q.eave_ft : eave);
      });
      var _orph = (plan['1f'] || []).filter(function (r) { return !_xrOf(r); });
      if (_orph.length) extWallsPoly(L, _orph, 0, eave);
    }
    else if ((plan['1f'] || []).length) extWallsPoly(L, plan['1f'], 0, eave);
    else extWalls(L, minx, miny, maxx, maxy, 0, eave);

    var TOL = 1.5, EDGE = 3, z0 = 3, z1 = 7, garageRoom = null;
    (plan['1f'] || []).forEach(function (r) { if (String(r.name).toLowerCase().indexOf('garage') >= 0 && !garageRoom) garageRoom = r; });

    // Returns true when (cx,cy) is inside room r or within 1 unit of its boundary.
    // Uses bbox fast-path; for polygon rooms adds a pip + edge-proximity check so
    // the notch of an L-shaped room is not falsely matched.
    var _inRoom = function (r, cx, cy) {
      if (!(cx >= r.x - 1 && cx <= r.x + r.w + 1 && cy >= r.y - 1 && cy <= r.y + r.d + 1)) return false;
      if (!r.points || r.points.length < 3) return true;
      var pts = r.points, inside = false;
      for (var i = 0, j = pts.length - 1; i < pts.length; j = i++) {
        var xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
        if (((yi > cy) !== (yj > cy)) && (cx < (xj - xi) * (cy - yi) / (yj - yi) + xi)) inside = !inside;
        var dx = xj - xi, dy = yj - yi, L2 = dx * dx + dy * dy;
        if (L2 > 0) { var t = Math.max(0, Math.min(1, ((cx - xi) * dx + (cy - yi) * dy) / L2)); var ex = xi + t * dx - cx, ey = yi + t * dy - cy; if (ex * ex + ey * ey <= 1) return true; }
      }
      return inside;
    };
    var winOcc = function (cx, cy) {
      var best = 'off';
      (plan['1f'] || []).forEach(function (r) {
        if (_inRoom(r, cx, cy)) { var s = wOf(r.name); if (s === 'dom') best = 'dom'; else if (s === 'on' && best !== 'dom') best = 'on'; }
      });
      return best;
    };
    var winOcc2f = function (cx, cy) {
      var best = 'off';
      (plan['2f'] || []).forEach(function (r) {
        if (_inRoom(r, cx, cy)) { var s = wOf(r.name); if (s === 'dom') best = 'dom'; else if (s === 'on' && best !== 'dom') best = 'on'; }
      });
      return best;
    };
    var wallXY = function (wall, p) {
      if (wall === 'front') return [minx + p * (maxx - minx), miny];
      if (wall === 'back') return [minx + p * (maxx - minx), maxy];
      if (wall === 'left') return [minx, miny + p * (maxy - miny)];
      return [maxx, miny + p * (maxy - miny)];
    };
    var placed = ((opts.elements && opts.elements['1f']) || []).filter(function (e) { return e.type === 'window' || (e.type === 'door' && e.kind !== 'interior' && e.kind !== 'cased'); });

    if (placed.length) {
      // user-placed exterior openings — windows lit by the room they front, doors open/closed from their sensor
      placed.forEach(function (e) {
        var p = e.pos != null ? e.pos : 0.5, w = e.w || 4, horiz = (e.wall === 'front' || e.wall === 'back');
        var xy = (e.x != null) ? [e.x, e.y] : wallXY(e.wall, p), cx = xy[0], cy = xy[1];
        if (e.type === 'window') {
          var st = winOcc(cx, cy);
          if (horiz) winY(L, GL, cy, cx - w / 2, cx + w / 2, z0, z1, st, true, e.wall === 'front' ? -0.06 : 0.06);
          else winX(L, GL, cx, cy - w / 2, cy + w / 2, z0, z1, st, true, e.wall === 'left' ? -0.06 : 0.06);
        } else if (e.kind === 'cellar') {
          bulkheadDoor(L, GL, e.wall, cx, cy, Math.max(w, 5), e.open);
        } else {
          doorOnWall(L, GL, e.wall, cx, cy, Math.max(w, 3), 0.4, 6.8, e.open);
        }
      });
    } else if (!Object.keys(opts.openings || {}).some(function (k) { return (opts.openings[k] || []).length; })) {
      // auto: a window on each room's exterior-facing wall (fallback when nothing placed)
      (plan['1f'] || []).forEach(function (r) {
        if (String(r.name).toLowerCase().indexOf('garage') >= 0) return;
        if (r.type && r.type !== 'room' && r.type !== 'bath') return;
        var x0r = r.x, x1r = r.x + r.w, y0r = r.y, y1r = r.y + r.d, st = wOf(r.name);
        if (x1r - x0r < 6 || y1r - y0r < 6) return;
        if (Math.abs(y0r - miny) < TOL) winY(L, GL, miny, x0r + EDGE, x1r - EDGE, z0, z1, st, true, -0.06);
        if (Math.abs(y1r - maxy) < TOL) winY(L, GL, maxy, x0r + EDGE, x1r - EDGE, z0, z1, st, true, 0.06);
        if (Math.abs(x0r - minx) < TOL) winX(L, GL, minx, y0r + EDGE, y1r - EDGE, z0, z1, st, true, -0.06);
        if (Math.abs(x1r - maxx) < TOL) winX(L, GL, maxx, y0r + EDGE, y1r - EDGE, z0, z1, st, true, 0.06);
      });
    }

    Object.keys(opts.openings || {}).forEach(function (fk) {
      (opts.openings[fk] || []).forEach(function (o) { drawOpening(L, GL, o, _openingRoomState(plan[fk], o, wOf, opts.lights)); });
    });
    if (garageRoom) {
      var g = garageRoom;
      var gy = Math.abs(g.y - miny) < TOL ? miny : (Math.abs(g.y + g.d - maxy) < TOL ? maxy : g.y);
      // door_span = [x0, x1]: the real door, not the whole garage wall (#attic-floor)
      // garageDoorsOn keeps a 1.8 ft jamb gap each side: widen by it so the door itself spans door_span
      var gds = Array.isArray(g.door_span) && g.door_span.length === 2 ? [g.door_span[0] - 1.8, g.door_span[1] + 1.8] : [g.x + 0.5, g.x + g.w - 0.5];
      garageDoorsOn(L, GL, gds[0], gds[1], gy, wOf(g.name), opts.garage);
    }

    var roof, gLow = ((rt === 'gable' || rt === 'gambrel') && garageRoom && garageRoom.w > 8);
    // Shared-roof attachment (UK semi/terrace): the main mass's roofed span is
    // widened by one house-width across the party wall so the ridge lands above
    // it — one continuous roof for the pair, not two parallel gables.
    var attach = SPEC.attached || 'none';
    var _mCnt = _footprintMasses(plan['1f'] || []).length;
    var _roofExt = function (m, isMain) {
      var r = { x0: m.x0, y0: m.y0, x1: m.x1, y1: m.y1 };
      if (attach === 'none' || !isMain) return r;
      var w = r.x1 - r.x0, h = r.y1 - r.y0;
      if (attach === 'left' || attach === 'both') r.x0 -= w;
      if (attach === 'right' || attach === 'both') r.x1 += w;
      if (attach === 'top') r.y0 -= h;
      if (attach === 'bottom') r.y1 += h;
      return r;
    };
    // Per-building roof: a room may carry `roof` — the first override found
    // inside a mass wins (merged masses are one building, so they can't split).
    var _roomRoof = function (m) {
      var t = null;
      (plan['1f'] || []).forEach(function (r) {
        if (t || !r.roof) return;
        // Any corner (or polygon vertex) inside the mass counts as membership —
        // an L-room decomposes into several masses and must carry its override
        // to all of them, not just the one holding its centre.
        var pts = [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.d], [r.x, r.y + r.d], [r.x + r.w / 2, r.y + r.d / 2]];
        (r.points || []).forEach(function (p) { pts.push(p); });
        for (var i = 0; i < pts.length; i++) {
          var p = pts[i];
          if (p[0] >= m.x0 - 0.01 && p[0] <= m.x1 + 0.01 && p[1] >= m.y0 - 0.01 && p[1] <= m.y1 + 0.01) { t = r.roof; break; }
        }
      });
      return t || rt;
    };
    // Extra roof styles — each draws into L and returns {a,b} for dormer refs.
    function shedRoofOver(L, GL, x0, y0, x1, y1, eave, rise) {   // lean-to: one slope, high at front
      var z0 = eave + (rise || _roofRise(y1 - y0));
      F(L, [[x0,y0,z0],[x1,y0,z0],[x1,y1,eave],[x0,y1,eave]], C.roofF, C.roofS, 1);
      F(L, [[x0,y0,eave],[x1,y0,eave],[x1,y0,z0],[x0,y0,z0]], C.wallF, C.wallS, 1);          // raised front fascia
      F(L, [[x0,y0,eave],[x0,y0,z0],[x0,y1,eave]], C.roofF, C.roofS, 1);
      F(L, [[x1,y0,eave],[x1,y0,z0],[x1,y1,eave]], C.roofF, C.roofS, 1);
      return { a: x0, b: x1 };
    }
    function mansardOver(L, GL, x0, y0, x1, y1, eave, rise) {    // steep skirt ring + flat cap
      var rs = rise || _roofRise(Math.min(x1 - x0, y1 - y0)), z1 = eave + rs;
      var ix0 = x0 + (x1 - x0) * 0.2, ix1 = x1 - (x1 - x0) * 0.2, iy0 = y0 + (y1 - y0) * 0.2, iy1 = y1 - (y1 - y0) * 0.2;
      F(L, [[x0,y0,eave],[x1,y0,eave],[ix1,iy0,z1],[ix0,iy0,z1]], C.roofF, C.roofS, 1);
      F(L, [[x0,y1,eave],[x1,y1,eave],[ix1,iy1,z1],[ix0,iy1,z1]], C.roofF, C.roofS, 1);
      F(L, [[x0,y0,eave],[x0,y1,eave],[ix0,iy1,z1],[ix0,iy0,z1]], C.roofF, C.roofS, 1);
      F(L, [[x1,y0,eave],[x1,y1,eave],[ix1,iy1,z1],[ix1,iy0,z1]], C.roofF, C.roofS, 1);
      F(L, [[ix0,iy0,z1],[ix1,iy0,z1],[ix1,iy1,z1],[ix0,iy1,z1]], C.roofF, C.roofS, 1);
      return { a: x0, b: x1 };
    }
    function butterflyOver(L, GL, x0, y0, x1, y1, eave, rise) {  // inverted: valley at the centre
      var cx = (x0 + x1) / 2, zl = eave - Math.max(1.5, (rise || _roofRise(x1 - x0)) * 0.4);
      F(L, [[x0,y0,eave],[x0,y1,eave],[cx,y1,zl],[cx,y0,zl]], C.roofF, C.roofS, 1);
      F(L, [[x1,y0,eave],[x1,y1,eave],[cx,y1,zl],[cx,y0,zl]], C.roofF, C.roofS, 1);
      F(L, [[x0,y0,eave],[x1,y0,eave],[cx,y0,zl]], C.roofF, C.roofS, 1);
      F(L, [[x0,y1,eave],[x1,y1,eave],[cx,y1,zl]], C.roofF, C.roofS, 1);
      return { a: x0, b: x1 };
    }
    function mshapeOver(L, GL, x0, y0, x1, y1, eave, rise) {     // twin gables side by side
      var cx = (x0 + x1) / 2;
      gableRoofOver(L, GL, x0, y0, cx, y1, eave, rise);
      return gableRoofOver(L, GL, cx, y0, x1, y1, eave, rise);
    }
    function crossGableOver(L, GL, x0, y0, x1, y1, eave, rise) { // main gable + perpendicular wing
      var r = gableRoofOver(L, GL, x0, y0, x1, y1, eave, rise);
      var pk = eave + (rise || _roofRise(Math.min(x1 - x0, y1 - y0))) * 0.8;
      var wy0 = y0 + (y1 - y0) * 0.3, wy1 = y0 + (y1 - y0) * 0.7, wx0 = x0 + (x1 - x0) * 0.12, wx1 = x1 - (x1 - x0) * 0.12;
      if (r.axis === 'x') {   // main ridge along x → wing ridge along y
        var rcx = (wx0 + wx1) / 2;
        F(L, [[wx0,wy0,eave],[wx0,wy1,eave],[rcx,wy1,pk],[rcx,wy0,pk]], C.roofF, C.roofS, 1);
        F(L, [[wx1,wy0,eave],[wx1,wy1,eave],[rcx,wy1,pk],[rcx,wy0,pk]], C.roofDk, C.roofSdk, 0.7);
        F(L, [[wx0,wy0,eave],[wx1,wy0,eave],[rcx,wy0,pk]], C.roofF, C.roofS, 1);
        F(L, [[wx0,wy1,eave],[wx1,wy1,eave],[rcx,wy1,pk]], C.roofDk, C.roofSdk, 0.7);
      } else {                // main ridge along y → wing ridge along x
        var rc = (wy0 + wy1) / 2;
        F(L, [[wx0,wy0,eave],[wx1,wy0,eave],[wx1,rc,pk],[wx0,rc,pk]], C.roofF, C.roofS, 1);
        F(L, [[wx0,wy1,eave],[wx1,wy1,eave],[wx1,rc,pk],[wx0,rc,pk]], C.roofDk, C.roofSdk, 0.7);
        F(L, [[wx0,wy0,eave],[wx0,wy1,eave],[wx0,rc,pk]], C.roofF, C.roofS, 1);
        F(L, [[wx1,wy0,eave],[wx1,wy1,eave],[wx1,rc,pk]], C.roofDk, C.roofSdk, 0.7);
      }
      return r;
    }
    function jerkinheadOver(L, GL, x0, y0, x1, y1, eave, rise) { // clipped gable — shortened ridge + hip end caps
      var W = x1 - x0, Dd = y1 - y0, alongX = W >= Dd, span = alongX ? Dd : W;
      var p = SPEC.pitch != null ? SPEC.pitch : 1;
      var zR = eave + Math.max((span / 2) * 0.9 * Math.max(p, 0.08), rise || 0);
      if (alongX) {   // ridge along x at yC, clipped at both x ends
        var yC = (y0 + y1) / 2, clip = W * 0.15;
        F(L, [[x0,y0,eave],[x1,y0,eave],[x1 - clip,yC,zR],[x0 + clip,yC,zR]], C.roofF, C.roofS, 0.85);   // front slope
        F(L, [[x0,y1,eave],[x1,y1,eave],[x1 - clip,yC,zR],[x0 + clip,yC,zR]], C.roofDk, C.roofSdk, 0.7); // back slope
        F(L, [[x0,y0,eave],[x0,y1,eave],[x0 + clip,yC,zR]], C.roofF, C.roofS, 0.8);                      // left hip cap
        F(L, [[x1,y0,eave],[x1,y1,eave],[x1 - clip,yC,zR]], C.roofDk, C.roofSdk, 0.7);                   // right hip cap
      } else {        // ridge along y at xC, clipped at both y ends
        var xC = (x0 + x1) / 2, clip = Dd * 0.15;
        F(L, [[x0,y0,eave],[x0,y1,eave],[xC,y1 - clip,zR],[xC,y0 + clip,zR]], C.roofF, C.roofS, 0.85);
        F(L, [[x1,y0,eave],[x1,y1,eave],[xC,y1 - clip,zR],[xC,y0 + clip,zR]], C.roofDk, C.roofSdk, 0.7);
        F(L, [[x0,y0,eave],[x1,y0,eave],[xC,y0 + clip,zR]], C.roofF, C.roofS, 0.8);
        F(L, [[x0,y1,eave],[x1,y1,eave],[xC,y1 - clip,zR]], C.roofDk, C.roofSdk, 0.7);
      }
      return { a: x0, b: x1 };
    }
    function roofOver(L, GL, rt, x0, y0, x1, y1, eave, rise, ztop) {
      if (rt === 'flat')        return flatRoofOver(L, GL, x0, y0, x1, y1, ztop || eave);
      if (rt === 'hip')         return hipRoofOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'gambrel')     return gambrelRoofOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'shed')        return shedRoofOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'mansard')     return mansardOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'butterfly')   return butterflyOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'mshape')      return mshapeOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'crossgable')  return crossGableOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'jerkinhead')  return jerkinheadOver(L, GL, x0, y0, x1, y1, eave, rise);
      if (rt === 'hipvalley')   return hipRoofOver(L, GL, x0, y0, x1, y1, eave, rise);
      return gableRoofOver(L, GL, x0, y0, x1, y1, eave, rise);   // gable / dormer / unknown
    }
    var _roofK0 = L.length;
    if (_xr.length) {
      _xr.forEach(function (q, qi) {
        var qe = q.eave_ft != null ? q.eave_ft : eave, qt = q.roof || rt, _r;
        var qrise = q.ridge_ft != null ? Math.max(q.ridge_ft - qe, 0.5) : minRise;
        if (qt === 'gable') _r = plainGable(L, q.x, q.y, q.x + q.w, q.y + q.d, qe, qe + qrise, q.ridge_axis);
        else _r = roofOver(L, GL, qt, q.x, q.y, q.x + q.w, q.y + q.d, qe, qrise, ztop);
        if (qi === 0) roof = _r;
      });
    }
    else if (rt === 'flat' || rt === 'hip') {
      // Per-mass: a flat or hip roof belongs to EACH building — one slab must
      // never span from the main house across every detached outbuilding.
      var _fm = _footprintMasses(plan['1f'] || []);
      if (!_fm.length) _fm = [{ x0: minx, y0: miny, x1: maxx, y1: maxy }];
      _fm.sort(function (a, b) { return (b.x1 - b.x0) * (b.y1 - b.y0) - (a.x1 - a.x0) * (a.y1 - a.y0); });
      _fm.forEach(function (m, mi) {
        var _rs = _roofExt(m, mi === 0);
        var _r = roofOver(L, GL, _roomRoof(m), _rs.x0, _rs.y0, _rs.x1, _rs.y1, eave, minRise, ztop);
        if (mi === 0) roof = _r;
      });
    }
    else if (gLow) {
      // House = non-garage 1f rooms. If they nearly fill their bbox it's a rectangle -> one
      // gable (un-roomed interior gaps don't fragment it); a real notch (<85%) -> per mass.
      var houseRooms = (plan['1f'] || []).filter(function (r) { return r !== garageRoom && r.type !== 'outdoor' && r.type !== 'stairs' && r.type !== 'door'; });
      var hb = null, harea = 0;
      houseRooms.forEach(function (r) { harea += r.w * r.d; if (!hb) hb = { x0: r.x, y0: r.y, x1: r.x + r.w, y1: r.y + r.d }; else { hb.x0 = Math.min(hb.x0, r.x); hb.y0 = Math.min(hb.y0, r.y); hb.x1 = Math.max(hb.x1, r.x + r.w); hb.y1 = Math.max(hb.y1, r.y + r.d); } });
      var hbArea = hb ? (hb.x1 - hb.x0) * (hb.y1 - hb.y0) : 0;
      var houseRect = !hb || hbArea <= 0 || (harea / hbArea) >= 0.85;
      if (!houseRect) {
        var hmasses = _footprintMasses(houseRooms);
        hmasses.sort(function (a, b) { return (b.x1 - b.x0) * (b.y1 - b.y0) - (a.x1 - a.x0) * (a.y1 - a.y0); });
        hmasses.forEach(function (m, mi) { var _rs = _roofExt(m, mi === 0); var _r = roofOver(L, GL, _roomRoof(m), _rs.x0, _rs.y0, _rs.x1, _rs.y1, eave, minRise, ztop); if (mi === 0) roof = _r; });
      } else {
        var _rsh = _roofExt({ x0: hb.x0, y0: hb.y0, x1: hb.x1, y1: hb.y1 }, true);
        roof = roofOver(L, GL, _roomRoof({ x0: hb.x0, y0: hb.y0, x1: hb.x1, y1: hb.y1 }), _rsh.x0, _rsh.y0, _rsh.x1, _rsh.y1, eave, minRise, ztop);
      }
      // attached garage: low, shallow-pitch roof over its ACTUAL bbox (spans its real depth)
      // — honor a per-room roof override when the user set one.
      if (garageRoom.roof) roofOver(L, GL, garageRoom.roof, garageRoom.x, garageRoom.y, garageRoom.x + garageRoom.w, garageRoom.y + garageRoom.d, _oneFloorTop(), 0, ztop);
      else gableRoofOver(L, GL, garageRoom.x, garageRoom.y, garageRoom.x + garageRoom.w, garageRoom.y + garageRoom.d, _oneFloorTop(), 0, 0.20);
    } else {
      var _masses = _footprintMasses(plan['1f'] || []);
      if (_masses.length > 1) {   // irregular footprint (L/T) -> a gable per rectangular mass
        _masses.sort(function (a, b) { return (b.x1 - b.x0) * (b.y1 - b.y0) - (a.x1 - a.x0) * (a.y1 - a.y0); });
        _masses.forEach(function (m, mi) {
          var _rs = _roofExt(m, mi === 0);
          var _r = roofOver(L, GL, _roomRoof(m), _rs.x0, _rs.y0, _rs.x1, _rs.y1, eave, minRise, ztop);
          if (mi === 0) roof = _r;   // largest mass is the dormer reference
        });
      } else {
        var _rs2 = _roofExt({ x0: minx, y0: miny, x1: maxx, y1: maxy }, _mCnt <= 1);
        roof = roofOver(L, GL, _roomRoof({ x0: minx, y0: miny, x1: maxx, y1: maxy }), _rs2.x0, _rs2.y0, _rs2.x1, _rs2.y1, eave, minRise, ztop);
      }
    }

    var d2 = 'off';
    (plan['2f'] || []).forEach(function (r) { var s = wOf(r.name); if (s === 'dom') d2 = 'dom'; else if (s === 'on' && d2 !== 'dom') d2 = 'on'; });
    if (rt !== 'flat') {
      var dormF = ((opts.elements && opts.elements['2f']) || []).filter(function (e) { return e.type === 'dormer' && e.slope !== 'rear'; });
      var dormR = ((opts.elements && opts.elements['2f']) || []).filter(function (e) { return e.type === 'dormer' && e.slope === 'rear'; });
      // occupancy of the 2f room sitting under a dormer at fraction `frac` along the
      // roof — so each dormer lights for ITS room, not the whole floor (v7.94.0).
      var _dSt = function (frac) { var cx = roof.a + (roof.b - roof.a) * frac; var rm = (plan['2f'] || []).filter(function (r) { return cx >= r.x && cx <= r.x + r.w; })[0]; return rm ? wOf(rm.name) : 'off'; };
      var _autoPos = function (n) { var ps = []; for (var k = 0; k < n; k++) ps.push((k + 1) / (n + 1)); return ps; };
      if (dormF.length) { var _pf = dormF.map(function (e) { return e.pos != null ? e.pos : 0.5; }); dormersOn(L, GL, roof, 0, d2, false, _pf, _pf.map(_dSt)); }
      else if (SPEC.dormersFront) { var _pfa = _autoPos(SPEC.dormersFront); dormersOn(L, GL, roof, 0, d2, false, _pfa, _pfa.map(_dSt)); }
      if (dormR.length) { var _pr = dormR.map(function (e) { return e.pos != null ? e.pos : 0.5; }); dormersOn(L, GL, roof, 0, d2, true, _pr, _pr.map(_dSt)); }
      else if (SPEC.dormersRear) { var _pra = _autoPos(SPEC.dormersRear); dormersOn(L, GL, roof, 0, d2, true, _pra, _pra.map(_dSt)); }
    }

    // Attached housing (UK semi / terrace): the neighbour's mirrored mass as a
    // dim ghost — party wall + shared-roof read, without claiming lit windows.
    var attach = SPEC.attached || 'none';
    if (attach !== 'none') {
      // Only the MAIN mass gets a neighbour — mirroring every mass would drop a
      // ghost into the gap between the house and any detached outbuilding.
      var _gm = _footprintMasses(plan['1f'] || []);
      var _main = null;
      _gm.forEach(function (m) { if (!_main || (m.x1 - m.x0) * (m.y1 - m.y0) > (_main.x1 - _main.x0) * (_main.y1 - _main.y0)) _main = m; });
      if (!_main && (plan['1f'] || []).length) _main = { x0: minx, y0: miny, x1: maxx, y1: maxy };
      var gFill = 'rgba(10,20,30,0.55)', gStroke = 'rgba(90,130,160,0.3)', gRoof = 'rgba(8,17,26,0.88)', gRoofS = 'rgba(90,130,160,0.22)';
      if (_main) {
        var m = _main, mw = m.x1 - m.x0, mh = m.y1 - m.y0;
        [['left', m.x0 - mw, m.x0, m.y0, m.y1],
         ['right', m.x1, m.x1 + mw, m.y0, m.y1],
         ['top', m.x0, m.x1, m.y0 - mh, m.y0],
         ['bottom', m.x0, m.x1, m.y1, m.y1 + mh]].forEach(function (s) {
          // 'both' = terrace = left+right only; top/bottom ghosts would be unroofed
          if (attach === 'both' ? (s[0] !== 'left' && s[0] !== 'right') : attach !== s[0]) return;
          var gx0 = s[1], gx1 = s[2], gy0 = s[3], gy1 = s[4];
          // Walls only — the widened main roof already spans this ghost mass,
          // so the pair shares ONE roof instead of two parallel gables.
          F(L, [[gx0,gy0,0],[gx1,gy0,0],[gx1,gy0,eave],[gx0,gy0,eave]], gFill, gStroke, 0.4);
          F(L, [[gx0,gy1,0],[gx1,gy1,0],[gx1,gy1,eave],[gx0,gy1,eave]], gFill, gStroke, 0.4);
          F(L, [[gx0,gy0,0],[gx0,gy1,0],[gx0,gy1,eave],[gx0,gy0,eave]], gFill, gStroke, 0.4);
          F(L, [[gx1,gy0,0],[gx1,gy1,0],[gx1,gy1,eave],[gx1,gy0,eave]], gFill, gStroke, 0.4);
        });
      }
    }

    for (var _rk = _roofK0; _rk < L.length; _rk++) L[_rk].roof = true;
    // 2nd-floor placed windows: side walls land on the gable ends, front/back on the
    // roof slope (front-facing 2F windows are the dormers). Lit by upstairs occupancy.
    var h2 = null;
    (plan['2f'] || []).forEach(function (r) {
      if (!h2) h2 = { x0: r.x, y0: r.y, x1: r.x + r.w, y1: r.y + r.d };
      else { h2.x0 = Math.min(h2.x0, r.x); h2.y0 = Math.min(h2.y0, r.y); h2.x1 = Math.max(h2.x1, r.x + r.w); h2.y1 = Math.max(h2.y1, r.y + r.d); }
    });
    if (!h2) h2 = { x0: minx, y0: miny, x1: maxx, y1: maxy };
    // 2nd-floor gable-end windows ride high on the gable, but clamped under the actual
    // roofline at their position — so they clear the low garage roof yet never poke through
    // the slope (v7.94.0). Front/back 2F glazing stays lower: that face is roof, so it reads
    // as dormers. ridgeApprox = eave + minRise is the gable peak height (story-driven).
    var gyC = (h2.y0 + h2.y1) / 2, gHalf = Math.max((h2.y1 - h2.y0) / 2, 0.1), ridgeApprox = eave + (minRise || 0);
    ((opts.elements && opts.elements['2f']) || []).filter(function (e) { return e.type === 'window'; }).forEach(function (e) {
      var p = e.pos != null ? e.pos : 0.5, w = e.w || 4;
      if (e.x != null) {
        // edge-anchored: resolved centre + cardinal hint from the real wall
        if (e.wall === 'front' || e.wall === 'back') winY(L, GL, e.y, e.x - w / 2, e.x + w / 2, 10.8, 13.8, winOcc2f(e.x, e.y), true, e.wall === 'front' ? -0.3 : 0.3);
        else {
          var roofAtEx = eave + (1 - Math.min(1, Math.abs(e.y - gyC) / gHalf)) * (ridgeApprox - eave);
          var zHiE = Math.min(15.0, roofAtEx - 0.5), zLoE = Math.max(zHiE - 2.8, 10.2);
          winX(L, GL, e.x, e.y - w / 2, e.y + w / 2, zLoE, zHiE, winOcc2f(e.x, e.y), true, e.wall === 'left' ? -0.06 : 0.06);
        }
      } else if (e.wall === 'left' || e.wall === 'right') {
        var xg = e.wall === 'left' ? ((h2.x0 - minx < 3) ? minx : h2.x0) : ((maxx - h2.x1 < 3) ? maxx : h2.x1), yc = h2.y0 + p * (h2.y1 - h2.y0);
        var roofAtYc = eave + (1 - Math.min(1, Math.abs(yc - gyC) / gHalf)) * (ridgeApprox - eave);
        var zHi = Math.min(15.0, roofAtYc - 0.5), zLo = Math.max(zHi - 2.8, 10.2);
        winX(L, GL, xg, yc - w / 2, yc + w / 2, zLo, zHi, winOcc2f(xg, yc), true, e.wall === 'left' ? -0.06 : 0.06);
      } else {
        var cx2 = h2.x0 + p * (h2.x1 - h2.x0), yf = e.wall === 'front' ? h2.y0 + 3.5 : h2.y1 - 3.5;
        winY(L, GL, yf, cx2 - w / 2, cx2 + w / 2, 10.8, 13.8, winOcc2f(cx2, yf), true, e.wall === 'front' ? -0.3 : 0.3);
      }
    });

    // basement exterior openings — walkout doors / egress windows at grade (v7.94.0)
    var hb = null;
    (plan['bsmt'] || []).forEach(function (r) {
      if (!hb) hb = { x0: r.x, y0: r.y, x1: r.x + r.w, y1: r.y + r.d };
      else { hb.x0 = Math.min(hb.x0, r.x); hb.y0 = Math.min(hb.y0, r.y); hb.x1 = Math.max(hb.x1, r.x + r.w); hb.y1 = Math.max(hb.y1, r.y + r.d); }
    });
    var placedB = ((opts.elements && opts.elements['bsmt']) || []).filter(function (e) { return e.type === 'window' || (e.type === 'door' && e.kind !== 'interior' && e.kind !== 'cased'); });
    basementExtOpenings(L, GL, placedB, hb, minx, miny, maxx, maxy);
    // auto bulkhead only when nothing is placed on the 1st floor or basement —
    // and not when the household says the basement is entered from INSIDE (the
    // European norm: dig the hole, build on it, reach the cellar by interior
    // stairs), which would make an exterior bulkhead plain wrong (#324).
    if (SPEC.basementEntrance !== 'interior'
        && !placed.length && !placedB.length && plan['bsmt'] && plan['bsmt'].length) {
      bulkheadDoor(L, GL, 'back', (minx + maxx) / 2, maxy, 6, false);
    }

    var _chK0 = L.length;
    // Chimney: single edge stack (right/left) as before, or one-or-more central
    // stacks rising through the ridge (common on European houses) (#324).
    var side = SPEC.chimney, yc = (miny + maxy) / 2;
    var cn = Math.max(1, Math.min(4, Math.round(SPEC.chimneyCount || 1)));
    var ridgeZ = (roof && roof.ridge != null) ? roof.ridge : ztop;
    var _cfrac = function (i) { return (i + 1) / (cn + 1); };
    var ci;
    // Explicit roofs may pin chimneys where the flue really is: roof.chimneys =
    // [[x, y], ...] in plan units; each stack rises through the roof there (#attic-floor).
    var _xch = [];
    _xr.forEach(function (q) { (q.chimneys || []).forEach(function (c) { _xch.push(c); }); });
    if (_xch.length) {
      _xch.forEach(function (c) {
        var zr = _roofZAt(_xr, c[0], c[1]); if (zr == null) zr = ridgeZ;
        var top = Math.max(zr, ridgeZ - 2) + 3;
        chimneyStack(L, c[0], c[1], zr - 1.5, top);
      });
    } else if (side === 'center') {
      for (ci = 0; ci < cn; ci++) {
        var ccx, ccy;
        if (roof && roof.axis === 'x' && roof.a != null) { ccx = roof.a + (roof.b - roof.a) * _cfrac(ci); ccy = (roof.mid != null ? roof.mid : yc); }
        else if (roof && roof.axis === 'y') { ccx = (minx + maxx) / 2; ccy = miny + (maxy - miny) * _cfrac(ci); }
        else { ccx = minx + (maxx - minx) * _cfrac(ci); ccy = yc; }  // flat / unknown roof
        chimneyStack(L, ccx, ccy, ridgeZ - 1.5, ridgeZ + 4);
      }
    } else if (side === 'left' && roof.ridge) {
      for (ci = 0; ci < cn; ci++) chimneyAt(L, minx, cn === 1 ? yc : miny + (maxy - miny) * _cfrac(ci), roof.ridge + 4, -1);
    } else if (side === 'right' && roof.ridge) {
      for (ci = 0; ci < cn; ci++) chimneyAt(L, maxx, cn === 1 ? yc : miny + (maxy - miny) * _cfrac(ci), roof.ridge + 4, 1);
    }

    for (var _ck = _chK0; _ck < L.length; _ck++) L[_ck].roof = true;
    return { faces: L, glow: GL, labels: LBL };
  }

  function buildFromPlan(opts) {
    var plan = opts.plan || {}, lit = opts.lit || {}, floor = opts.floor || 'all';
    var L = [], GL = [], LBL = [];
    var stOf = function (n) { var s = lit[String(n).toLowerCase()]; return s === 'dom' ? 'dom' : s === 'mmwave' ? 'mmwave' : s ? 'on' : 'off'; };
    // footprint bbox across all floors -> center + exterior walls
    var minx = 1e9, miny = 1e9, maxx = -1e9, maxy = -1e9, ztop = -1e9;
    Object.keys(plan).forEach(function (fk) {
      var z = _planZ(fk);
      if (fk !== 'b' && fk !== 'bsmt' && fk !== 'attic' && fk !== 'roof' && z[1] > ztop) ztop = z[1];
      (plan[fk] || []).forEach(function (r) {
        if (r.x < minx) minx = r.x; if (r.y < miny) miny = r.y;
        if (r.x + r.w > maxx) maxx = r.x + r.w; if (r.y + r.d > maxy) maxy = r.y + r.d;
      });
    });
    if (minx > maxx) { minx = XG0; miny = 0; maxx = XHE; maxy = D; }
    if (ztop < 0) ztop = RIDGE;
    CENTER = [(minx + maxx) / 2, (miny + maxy) / 2, WALL * 0.5];
    var draw = function (fk) {
      var z = _planZ(fk);
      (plan[fk] || []).forEach(function (r) {
        if (r.type === 'void') voidPrism(L, LBL, _roomCorners(r), z[0], z[1], r.label || r.name);
        else if (_underRoof(plan, fk, r, z)) atticPrism(L, LBL, _roomCorners(r), z[0], z[1], plan.roof, r.label || r.name, stOf(r.name));
        else if (r.points && r.points.length >= 3) roomPrism(L, LBL, r.points, z[0], r.z1_ft != null ? r.z1_ft : z[1], r.label || r.name, stOf(r.name));
        else roomBox(L, LBL, r.x, r.y, r.w, r.d, z[0], r.z1_ft != null ? r.z1_ft : z[1], r.label || r.name, stOf(r.name));
        if (r.type !== 'void' && (opts.lights || {})[String(r.name).toLowerCase()]) lightMark(L, GL, _roomCorners(r), z[0], r.z1_ft != null ? r.z1_ft : z[1], opts.lights[String(r.name).toLowerCase()], String(r.name).toLowerCase());
      });
    };
    if (floor !== 'all') {
      var pf = _planFloorKey(plan, floor);
      draw(pf);
      // upper storeys: show the explicit roofs as a see-through ghost (#attic-floor)
      ((opts.openings || {})[pf] || []).forEach(function (o) { drawOpening(L, GL, o, _openingRoomState(plan[pf], o, stOf, opts.lights)); });
      if ((pf === '2f' || pf === 'attic') && (plan.roof || []).length && !opts.hideRoof) {
        // only roofs with no storey above this one under them (2f: the annex roof,
        // not the main roof, which sits over the attic)
        var _above = pf === '2f' ? (plan.attic || []) : [];
        plan.roof.forEach(function (q) {
          if (q.eave_ft == null || q.ridge_ft == null) return;
          if (_above.some(function (r) { var cx = r.x + r.w / 2, cy = r.y + r.d / 2; return cx >= q.x && cx <= q.x + q.w && cy >= q.y && cy <= q.y + q.d; })) return;
          var n0 = L.length;
          plainGable(L, q.x, q.y, q.x + q.w, q.y + q.d, q.eave_ft, q.ridge_ft, q.ridge_axis);
          for (var gi = n0; gi < L.length; gi++) { L[gi].f = 'rgba(150,190,210,0.05)'; L[gi].s = 'rgba(0,242,254,0.22)'; L[gi].w = 0.5; }
        });
      }
      // interior doors on this floor's rooms, open/closed from their sensor (v7.94.0)
      var zf = _planZ(pf);
      ((opts.elements && opts.elements[pf]) || []).filter(function (e) { return e.type === 'door' && e.kind === 'interior'; }).forEach(function (e) {
        var rname = String(e.room || '').toLowerCase();
        var rr = (plan[pf] || []).filter(function (r) { return String(r.name).toLowerCase() === rname; })[0];
        if (!rr && e.x == null) return;
        var p = e.pos != null ? e.pos : 0.5, w = Math.max(e.w || 3, 3);
        var rx0 = rr ? rr.x : 0, ry0 = rr ? rr.y : 0, rx1 = rr ? rr.x + rr.w : 0, ry1 = rr ? rr.y + rr.d : 0, cx, cy;
        if (e.x != null) { cx = e.x; cy = e.y; }
        else if (e.wall === 'front') { cx = rx0 + p * (rx1 - rx0); cy = ry0; }
        else if (e.wall === 'back') { cx = rx0 + p * (rx1 - rx0); cy = ry1; }
        else if (e.wall === 'left') { cx = rx0; cy = ry0 + p * (ry1 - ry0); }
        else { cx = rx1; cy = ry0 + p * (ry1 - ry0); }
        doorOnWall(L, GL, e.wall, cx, cy, w, zf[0] + 0.3, Math.min(zf[0] + 7, zf[1] - 0.2), e.open);
      });
      ((opts.elements && opts.elements[pf]) || []).filter(function (e) { return e.type === 'door' && e.kind === 'cased'; }).forEach(function (e) {
        var rname = String(e.room || '').toLowerCase();
        var rr = (plan[pf] || []).filter(function (r) { return String(r.name).toLowerCase() === rname; })[0];
        if (!rr && e.x == null) return;
        var p = e.pos != null ? e.pos : 0.5, w = Math.max(e.w || 3, 3);
        var rx0 = rr ? rr.x : 0, ry0 = rr ? rr.y : 0, rx1 = rr ? rr.x + rr.w : 0, ry1 = rr ? rr.y + rr.d : 0, cx, cy;
        if (e.x != null) { cx = e.x; cy = e.y; }
        else if (e.wall === 'front') { cx = rx0 + p * (rx1 - rx0); cy = ry0; }
        else if (e.wall === 'back') { cx = rx0 + p * (rx1 - rx0); cy = ry1; }
        else if (e.wall === 'left') { cx = rx0; cy = ry0 + p * (ry1 - ry0); }
        else { cx = rx1; cy = ry0 + p * (ry1 - ry0); }
        casedOnWall(L, GL, e.wall, cx, cy, w, zf[0] + 0.3, Math.min(zf[0] + 7, zf[1] - 0.2));
      });
      // interior windows — glazing on a chosen room's wall: between two rooms,
      // or facing an interior courtyard/balcony between two masses. Not bound to
      // the four outer walls like exterior windows (#324).
      ((opts.elements && opts.elements[pf]) || []).filter(function (e) { return e.type === 'window' && e.kind === 'interior'; }).forEach(function (e) {
        var rr = (plan[pf] || []).filter(function (r) { return String(r.name).toLowerCase() === String(e.room || '').toLowerCase(); })[0];
        if (!rr && e.x == null) return;
        var p = e.pos != null ? e.pos : 0.5, w = Math.max(e.w || 3, 2);
        var rx0 = rr ? rr.x : 0, ry0 = rr ? rr.y : 0, rx1 = rr ? rr.x + rr.w : 0, ry1 = rr ? rr.y + rr.d : 0;
        var zw0 = zf[0] + 2.5, zw1 = Math.min(zf[0] + 6.5, zf[1] - 0.4), cx, cy;
        if (e.x != null) { cx = e.x; cy = e.y; }
        else if (e.wall === 'front') { cx = rx0 + p * (rx1 - rx0); cy = ry0; }
        else if (e.wall === 'back')  { cx = rx0 + p * (rx1 - rx0); cy = ry1; }
        else if (e.wall === 'left')  { cx = rx0; cy = ry0 + p * (ry1 - ry0); }
        else                         { cx = rx1; cy = ry0 + p * (ry1 - ry0); }
        if (e.wall === 'front' || e.wall === 'back') winY(L, GL, cy, cx - w / 2, cx + w / 2, zw0, zw1, 'off', true, e.wall === 'front' ? -0.06 : 0.06);
        else winX(L, GL, cx, cy - w / 2, cy + w / 2, zw0, zw1, 'off', true, e.wall === 'left' ? -0.06 : 0.06);
      });
      // balcony / French doors — a full-height glazed door on a chosen room's
      // wall (floor-to-head glass), lit when its sensor says open (#324).
      ((opts.elements && opts.elements[pf]) || []).filter(function (e) { return e.type === 'door' && e.kind === 'french'; }).forEach(function (e) {
        var rr = (plan[pf] || []).filter(function (r) { return String(r.name).toLowerCase() === String(e.room || '').toLowerCase(); })[0];
        if (!rr && e.x == null) return;
        var p = e.pos != null ? e.pos : 0.5, w = Math.max(e.w || 4, 3), stt = e.open ? 'on' : 'off';
        var rx0 = rr ? rr.x : 0, ry0 = rr ? rr.y : 0, rx1 = rr ? rr.x + rr.w : 0, ry1 = rr ? rr.y + rr.d : 0;
        var zd0 = zf[0] + 0.3, zd1 = Math.min(zf[0] + 7, zf[1] - 0.2), cx, cy;
        if (e.x != null) { cx = e.x; cy = e.y; }
        else if (e.wall === 'front') { cx = rx0 + p * (rx1 - rx0); cy = ry0; }
        else if (e.wall === 'back')  { cx = rx0 + p * (rx1 - rx0); cy = ry1; }
        else if (e.wall === 'left')  { cx = rx0; cy = ry0 + p * (ry1 - ry0); }
        else                         { cx = rx1; cy = ry0 + p * (ry1 - ry0); }
        if (e.wall === 'front' || e.wall === 'back') winY(L, GL, cy, cx - w / 2, cx + w / 2, zd0, zd1, stt, true, e.wall === 'front' ? -0.07 : 0.07, 2);
        else winX(L, GL, cx, cy - w / 2, cy + w / 2, zd0, zd1, stt, true, e.wall === 'left' ? -0.07 : 0.07);
      });
      // Basement-only view: also show its exterior walk-out doors / egress
      // windows, anchored to the basement floor. The whole-house view draws
      // these, but the isolated basement view used to omit them (#747).
      if (pf === 'b' || pf === 'bsmt') {
        var _hbB = null;
        (plan[pf] || []).forEach(function (r) {
          if (!_hbB) _hbB = { x0: r.x, y0: r.y, x1: r.x + r.w, y1: r.y + r.d };
          else { _hbB.x0 = Math.min(_hbB.x0, r.x); _hbB.y0 = Math.min(_hbB.y0, r.y); _hbB.x1 = Math.max(_hbB.x1, r.x + r.w); _hbB.y1 = Math.max(_hbB.y1, r.y + r.d); }
        });
        var _placedB = ((opts.elements && opts.elements[pf]) || []).filter(function (e) { return e.type === 'window' || (e.type === 'door' && e.kind !== 'interior' && e.kind !== 'cased'); });
        if (_hbB) basementExtOpenings(L, GL, _placedB, _hbB, _hbB.x0, _hbB.y0, _hbB.x1, _hbB.y1);
      }
      return { faces: L, glow: GL, labels: LBL };
    }
    // Whole-house view: exterior shell with presence as lit windows ...
    var ext = buildExteriorFromPlan(opts, plan, minx, miny, maxx, maxy, ztop);
    if (opts.hideRoof) ext.faces = ext.faces.filter(function (f) { return !f.roof; });
    if (SPEC.stackAll === false) return ext;
    // ... and every storey stacked inside it, under a see-through roof, so the
    // levels read one above the other (#attic-floor).
    ext.faces.forEach(function (f) { if (f.f === C.roofF || f.f === C.roofDk || (f.roof && f.f === C.gableF)) f.f = 'rgba(10,24,36,0.28)'; });
    var _noLbl = [];
    // floor slabs: fill the gap between a storey's ceiling and the floor above
    var _BELOW = { '2f': '1f', attic: '2f', '1f': 'b' };
    var slab = function (pts, za, zb) {
      var sf = 'rgba(0,242,254,0.05)', ss = 'rgba(0,242,254,0.16)';
      F(ext.faces, pts.map(function (p) { return [p[0], p[1], zb]; }), sf, ss, 0.4);
      for (var i = 0; i < pts.length; i++) {
        var a = pts[i], b = pts[(i + 1) % pts.length];
        F(ext.faces, [[a[0], a[1], za], [b[0], b[1], za], [b[0], b[1], zb], [a[0], a[1], zb]], 'rgba(0,242,254,0.035)', ss, 0.3);
      }
    };
    Object.keys(plan).forEach(function (fk) {
      if (fk === 'roof') return;
      var z = _planZ(fk);
      var bk = _BELOW[fk === 'bsmt' ? 'b' : fk], zb = bk ? (FLOOR_Z[bk] || [0, 0])[1] : null;
      if (zb != null && z[0] - zb > 0.15) (plan[fk] || []).forEach(function (r) { if (r.type !== 'void') slab(_roomCorners(r), zb, z[0]); });
      (plan[fk] || []).forEach(function (r) {
        if (r.type === 'void') voidPrism(ext.faces, _noLbl, _roomCorners(r), z[0], z[1], r.label || r.name);
        else if (_underRoof(plan, fk, r, z)) atticPrism(ext.faces, _noLbl, _roomCorners(r), z[0], z[1], plan.roof, r.label || r.name, stOf(r.name));
        else if (r.points && r.points.length >= 3) roomPrism(ext.faces, _noLbl, r.points, z[0], r.z1_ft != null ? r.z1_ft : z[1], r.label || r.name, stOf(r.name));
        else roomBox(ext.faces, _noLbl, r.x, r.y, r.w, r.d, z[0], r.z1_ft != null ? r.z1_ft : z[1], r.label || r.name, stOf(r.name));
        if (r.type !== 'void' && (opts.lights || {})[String(r.name).toLowerCase()]) lightMark(ext.faces, ext.glow, _roomCorners(r), z[0], r.z1_ft != null ? r.z1_ft : z[1], opts.lights[String(r.name).toLowerCase()], String(r.name).toLowerCase());
      });
    });
    return ext;
  }

  // ---------- assemble a frame for given options ----------
  function build(opts) {
    opts = opts || {};
    applySpec(opts.spec);                           // home type/specs (empty = default)
    if (opts.plan) return buildFromPlan(opts);      // data-driven: geometry from the editor's rooms
    CENTER = DEFAULT_CENTER;                         // hardcoded path uses the fixed model center
    var lit = opts.lit || {};                       // { 'master bedroom':'on'|'mmwave'|'dom', ... }
    var doors = opts.doors || {};                   // { front:'open'|'closed', garage:..., cellar:..., ... }
    var floor = opts.floor || 'all';
    var stOf = function (name) { var s = lit[String(name).toLowerCase()]; return s === 'dom' ? 'dom' : s === 'mmwave' ? 'mmwave' : s ? 'on' : 'off'; };
    var dOf = function (k) { return doors[k] === 'open' ? 'open' : 'closed'; };
    var L = [], GL = [], LBL = [];

    if (floor !== 'all') {
      // floor isolation: faint shell context + translucent labeled rooms for this level
      buildContext(L, floor);
      buildRooms(floor, lit, doors, L, LBL);
      return { faces: L, glow: GL, labels: LBL };
    }

    buildShell(L, GL);
    chimney(L, SPEC.chimney);
    garageDoors(L, GL, stOf('garage'), dOf('garage'));

    // dormers — counts configurable; unset = the approved default layout
    if (SPEC.dormersFront == null) {
      dormerFront(L, GL, XGH + 9, stOf("eliana's room"));
      dormerFront(L, GL, XGH + 24, stOf('master bedroom'));
    } else {
      var fKeys = ["eliana's room", 'master bedroom'], df;
      for (df = 0; df < SPEC.dormersFront; df++)
        dormerFront(L, GL, XGH + HW * (df + 1) / (SPEC.dormersFront + 1), stOf(fKeys[df] || fKeys[fKeys.length - 1]));
    }
    if (SPEC.dormersRear == null) {
      dormerRearRound(L, GL, XGH + 16, stOf('bath'));
    } else {
      var dr;
      for (dr = 0; dr < SPEC.dormersRear; dr++)
        dormerRearRound(L, GL, XGH + HW * (dr + 1) / (SPEC.dormersRear + 1), stOf('bath'));
    }

    // front facade: Dining (one window, L) · front door (centered) · Living Room (one window, R) — matching pair
    winY(L, GL, 0, XGH + 4, XGH + 8.5, 3, 7, stOf('dining room'), true);              // dining window
    doorY(L, GL, 0, XGH + 14.5, XGH + 17.5, 0, 7, -0.06, 'left', dOf('front'));        // front entry (centered)
    winY(L, GL, 0, XGH + 23.5, XGH + 28, 3, 7, stOf('living room'), true);            // living-room window (matches dining)
    // right (east) gable corners: Living Rm front (SE), Guest Rm rear (NE) — flank the chimney
    winX(L, GL, XHE, 3.5, 7.5, 3, 7, stOf('living room'), true);
    winX(L, GL, XHE, 16.5, 20.5, 3, 7, stOf('guest room'), true);
    // rear (north) facade: Kitchen (NW) · Guest (NE) windows · garage man-door · cellar bulkhead
    winY(L, GL, D, XGH + 3, XGH + 9, 3, 7, stOf('kitchen'), true, 0.06);
    winY(L, GL, D, XGH + 22, XGH + 28, 3, 7, stOf('guest room'), true, 0.06);
    doorY(L, GL, D, 25.2, 28.2, 0, 6.8, 0.06, 'right', dOf('garage_rear'));            // garage rear man-door (~3ft W of junction)
    bulkhead(L, GL, 33.5, 38.5, dOf('cellar'));                                        // cellar door under the kitchen window

    return { faces: L, glow: GL, labels: LBL };
  }

  // ---------- render to SVG ----------
  function _setPitch(o) { var d = o && o.pitch != null ? Math.max(5, Math.min(89, +o.pitch)) : 30; PITCH = d * Math.PI / 180; }
  function renderSVG(opts) {
    opts = opts || {};
    _setPitch(opts);
    var theta = opts.theta == null ? 35 : opts.theta;
    _LAMPS = [];
    var built = build(opts);
    var faces = built.faces, glow = built.glow, labels = built.labels || [];
    // depth sort: farthest first
    faces.sort(function (a, b) { return faceDepth(b, theta) - faceDepth(a, theta); });

    // bounds
    var mnx = 1e9, mny = 1e9, mxx = -1e9, mxy = -1e9, all = faces.concat(glow), i, j, q;
    for (i = 0; i < all.length; i++) for (j = 0; j < all[i].p.length; j++) {
      q = project(all[i].p[j], theta);
      if (q[0] < mnx) mnx = q[0]; if (q[0] > mxx) mxx = q[0];
      if (q[1] < mny) mny = q[1]; if (q[1] > mxy) mxy = q[1];
    }
    var pad = 40, X0, Y0, W, H;
    if (opts.box) { X0 = opts.box[0]; Y0 = opts.box[1]; W = opts.box[2]; H = opts.box[3]; }
    else { X0 = mnx - pad; Y0 = mny - pad; W = (mxx - mnx) + 2 * pad; H = (mxy - mny) + 2 * pad; }
    var vb = X0.toFixed(1) + ' ' + Y0.toFixed(1) + ' ' + W.toFixed(1) + ' ' + H.toFixed(1);
    var pp = function (pts) { return pts.map(function (p) { var s = project(p, theta); return s[0].toFixed(1) + ',' + s[1].toFixed(1); }).join(' '); };

    var body = '';
    body += '<defs><filter id="g3" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3"/></filter>'
         + '<radialGradient id="bg3" cx="50%" cy="40%" r="65%"><stop offset="0%" stop-color="rgba(0,60,90,0.20)"/><stop offset="100%" stop-color="rgba(0,0,0,0)"/></radialGradient>'
         + '<radialGradient id="sh3" cx="50%" cy="50%" r="50%"><stop offset="0%" stop-color="rgba(0,0,0,0.55)"/><stop offset="100%" stop-color="rgba(0,0,0,0)"/></radialGradient></defs>';
    body += '<rect x="' + X0.toFixed(1) + '" y="' + Y0.toFixed(1) + '" width="' + W.toFixed(1) + '" height="' + H.toFixed(1) + '" fill="url(#bg3)"/>';
    // ground shadow
    var gc = project([CENTER[0], CENTER[1], 0], theta);
    body += '<ellipse cx="' + gc[0].toFixed(1) + '" cy="' + (mxy + pad * 0.2).toFixed(1) + '" rx="' + ((mxx - mnx) * 0.42).toFixed(1) + '" ry="20" fill="url(#sh3)"/>';
    // glow
    for (i = 0; i < glow.length; i++) body += '<polygon points="' + pp(glow[i].p) + '" fill="' + glow[i].f + '" filter="url(#g3)"/>';
    // faces
    for (i = 0; i < faces.length; i++) {
      var fc = faces[i], closed = fc.f !== 'none';
      body += '<poly' + (closed ? 'gon' : 'line') + ' points="' + pp(fc.p) + '"' + (fc.cls ? ' class="' + fc.cls + '"' : '')
            + ' fill="' + (closed ? fc.f : 'none') + '" stroke="' + fc.s + '" stroke-width="' + fc.w + '" stroke-linejoin="round" stroke-linecap="round"/>';
    }
    // room labels + occupancy pulses (upright, drawn on top)
    for (i = 0; i < labels.length; i++) {
      var lb = labels[i], sp = project([lb.x, lb.y, lb.z], theta);
      if (lb.dot) {
        var dc = lb.st === 'dom' ? '#7dffcd' : lb.st === 'mmwave' ? '#5affbe' : '#7af0ff';
        body += '<circle cx="' + sp[0].toFixed(1) + '" cy="' + sp[1].toFixed(1) + '" r="2.4" fill="' + dc + '">'
              + '<animate attributeName="opacity" values="0.35;1;0.35" dur="2s" repeatCount="indefinite"/></circle>';
      } else {
        var tc = lb.st === 'dom' ? '#9effd0' : lb.st === 'mmwave' ? '#8fffd4' : lb.st === 'on' ? '#7af0ff' : 'rgba(120,200,225,0.5)';
        var fs = lb.small ? 6 : (lb.big ? 9 : 7.5);
        body += '<text x="' + sp[0].toFixed(1) + '" y="' + sp[1].toFixed(1) + '" text-anchor="middle" dominant-baseline="middle"'
              + ' font-family="JetBrains Mono, ui-monospace, monospace" font-size="' + fs + '" font-weight="600" letter-spacing="0.8"'
              + ' paint-order="stroke" stroke="#04080c" stroke-width="0.8" stroke-linejoin="round" fill="' + tc + '">' + lb.t + '</text>';
      }
    }
    // lamp hover targets (last, so labels and occupancy dots never cover them): native tooltip listing the lights on
    var esc = function (t) { return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); };
    for (i = 0; i < _LAMPS.length; i++) {
      var lp = _LAMPS[i], lq = project([lp.x, lp.y, lp.z], theta);
      body += '<circle class="lamp-hit" data-room="' + esc(lp.room) + '" cx="' + lq[0].toFixed(1) + '" cy="' + lq[1].toFixed(1) + '" r="9" fill="transparent" pointer-events="all" style="cursor:help">'
            + '<title>' + esc((lp.names.length ? lp.names.length + (lp.names.length > 1 ? ' lights on' : ' light on') + ':\n• ' + lp.names.join('\n• ') : 'Lights on') + '\n(click for controls)') + '</title></circle>';
    }
    // #676: Residence overlay — floor-plan camera coverage cones and device pins
    // projected onto each item's storey floor plane, so they rotate WITH the model
    // (fixed leader lines were retired because they can't anchor on a rotatable
    // model). Coords arrive in feet; z comes from the storey's FLOOR_Z via _planZ.
    var ov, k2, oz, opoly;
    if (opts.cameraCones && opts.cameraCones.length) {
      for (k2 = 0; k2 < opts.cameraCones.length; k2++) {
        ov = opts.cameraCones[k2];
        if (!ov.pts || ov.pts.length < 2) continue;
        oz = _planZ(ov.floor)[0] + 0.4;
        opoly = ov.pts.map(function (p) { return [p[0], p[1], oz]; });
        body += '<polygon class="iso-cam-cone" points="' + pp(opoly) + '" fill="rgba(0,242,254,0.10)" stroke="rgba(0,242,254,0.55)" stroke-width="0.7" stroke-linejoin="round" pointer-events="none"/>';
      }
    }
    if (opts.devicePins && opts.devicePins.length) {
      for (k2 = 0; k2 < opts.devicePins.length; k2++) {
        ov = opts.devicePins[k2];
        if (ov.x == null || ov.y == null) continue;
        oz = _planZ(ov.floor)[0] + 0.6;
        var osp = project([ov.x, ov.y, oz], theta);
        var ocol = ov.color || '#7af0ff';
        var oval = (ov.val == null) ? '' : String(ov.val);
        body += '<circle class="iso-dev-pin" cx="' + osp[0].toFixed(1) + '" cy="' + osp[1].toFixed(1) + '" r="2.6" fill="' + ocol + '" stroke="#04080c" stroke-width="0.6" style="cursor:help"><title>' + esc(ov.name + (oval && oval !== '—' ? ' — ' + oval : '')) + '</title></circle>';
        if (oval && oval !== '—') {
          body += '<text x="' + osp[0].toFixed(1) + '" y="' + (osp[1] - 4.4).toFixed(1) + '" text-anchor="middle" dominant-baseline="middle"'
                + ' font-family="JetBrains Mono, ui-monospace, monospace" font-size="6" font-weight="600" letter-spacing="0.4"'
                + ' paint-order="stroke" stroke="#04080c" stroke-width="0.9" stroke-linejoin="round" fill="' + ocol + '" pointer-events="none">' + esc(oval) + '</text>';
        }
      }
    }
    return '<svg xmlns="http://www.w3.org/2000/svg" width="' + W.toFixed(0) + '" height="' + H.toFixed(0) + '" viewBox="' + vb + '">' + body + '</svg>';
  }

  // ---------- a stable viewBox covering the model across all rotations ----------
  function fixedBox(opts) {
    var b = build(opts || {}), all = b.faces.concat(b.glow);
    var mnx = 1e9, mny = 1e9, mxx = -1e9, mxy = -1e9, t, i, j, q;
    var pitches = opts && opts.tilt ? [10, 30, 50] : [30], pi;
    for (pi = 0; pi < pitches.length; pi++) { _setPitch({ pitch: pitches[pi] });
    for (t = 0; t < 360; t += 15)
      for (i = 0; i < all.length; i++) for (j = 0; j < all[i].p.length; j++) {
        q = project(all[i].p[j], t);
        if (q[0] < mnx) mnx = q[0]; if (q[0] > mxx) mxx = q[0];
        if (q[1] < mny) mny = q[1]; if (q[1] > mxy) mxy = q[1];
      } }
    _setPitch(null);
    var pad = 46;
    return [mnx - pad, mny - pad, (mxx - mnx) + 2 * pad, (mxy - mny) + 2 * pad];
  }

  return { build: build, renderSVG: renderSVG, fixedBox: fixedBox, project: project, dims: { GW: GW, HW: HW, D: D, WALL: WALL, RIDGE: RIDGE } };
})();

// Publish the geometry module as the header documents — window.JARVIS3D in the
// browser, module.exports under Node. The panel class below still uses the
// JARVIS3D binding directly; this only makes the same object reachable so test
// harnesses can drive buildFromPlan geometry without rendering the whole panel.
if (typeof window !== 'undefined') window.JARVIS3D = JARVIS3D;
if (typeof module !== 'undefined' && module.exports) module.exports = JARVIS3D;

class JarvisPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._narrow = false;
    this._roomRotationIdx = 0;
    this._clockInterval = null;
    this._rotationInterval = null;
    this._fetchInterval = null;
    this._renderedOnce = false;
    this._liveData = null;       // populated by _fetchLiveData()
    this._liveDataErr = null;    // last fetch error (for status display)
    this._activityData = null;   // populated by _fetchActivityLog()
    this._currentTab = "dashboard"; // "dashboard" or "settings"
    this._settingsSection = "general"; // active sub-section within Settings
    this._settingsFilterQuery = ""; // live "filter settings cards" search box
    // Chat tab (issue #322) — type-to-JARVIS, session-local history. Messages
    // are {role:'user'|'jarvis'|'error', text}. Not persisted across reloads.
    this._chatMessages = [];
    this._chatBusy = false;         // a request is in flight (disables send)
    this._chatConvId = null;        // HA conversation_id, for multi-turn context
    this._knowledge = { facts: [], stats: {} }; // curated memory tab state
    this._knowledgeLoaded = false;
    this._logFilter = "all";       // log category filter
    this._logSearch = "";          // log text search (v7.94.0)
    this._lastLogSearch = null;
    this._activitySearch = "";     // dashboard activity feed search (v6.43.x)
    this._currentFloor = "all";     // floor plan tab — 3D default shows all
    this._editorFloor = "1f";      // floor plan editor tab
    this._dragState = null;        // floor plan drag state
    this._editingPlan = null;      // working copy for editor
    this._editingElements = null; // working copy of placed windows/doors (v7.94.0)
    this._rot3dY = 22;             // 3D house rotation Y (near-front hero, like the approved view)
    this._house3dTheta = 35;       // JARVIS3D azimuth (deg) — approved hero angle
    this._editorTheta = 22;        // editor 3D-preview azimuth (deg), rotatable + presets
    this._house3dBox = null;       // cached fixed viewBox for the current floor+spec
    this._house3dBoxKey = null;    // cache key (floor + spec signature)
    this._house3dShowDevices = false; // #676: overlay floor-plan device pins on the 3D model
    this._house3dShowCameras = false; // #676: overlay camera coverage cones on the 3D model
    this._rot3dX = -18;            // 3D house rotation X (gentle, so the gable reads as a mass)
    this._zoom3d = 1;              // 3D house zoom level
    this._zoomAuto = true;         // auto-fit house to column until user zooms
    this._viewLock = { residence: false, editor: false, editor3d: false };  // #717 + r7: 3D preview lock is independent of the 2D editor lock
    this._fpEditMode = false;      // Grundriss r7: default = Pan (drag pans the map, click selects); orange button = edit (drag moves objects)
    try {
      const _vl = JSON.parse(window.localStorage.getItem('jarvis_view_lock') || '{}');
      this._viewLock.residence = !!(_vl && _vl.residence);
      this._viewLock.editor = !!(_vl && _vl.editor);
      this._viewLock.editor3d = !!(_vl && _vl.editor3d);
    } catch (_) {}
    try {
      const _em = window.localStorage.getItem('jarvis_fp_edit_mode');
      this._fpEditMode = _em === null ? window.localStorage.getItem('jarvis_fp_pan_mode') === '0' : _em === '1';  // default Pan; migrate legacy pan='0' -> edit active
    } catch (_) {}
    this._pendingRender = false;   // owed full render deferred during editing
    this._lastLogSig = null;       // signature of currently-rendered log
    this._lastLogFilter = null;    // filter the log was last rendered under
    // Camera Watch — live feed, selectable, event auto-focus
    this._cams = [];
    this._activeCam = null;        // entity currently shown
    this._manualCam = null;        // last user-picked entity (revert target)
    this._camFocus = null;         // {entity,label,conf} when an event grabs focus
    this._camFocusTimer = null;
    this._camStillTimer = null;
    this._camSubs = [];
    this._lastCamKey = "";         // entity|token of the attached stream
    this._camMode = "stream";      // stream → still → jarvis (v7.94.0 fallback chain)
    this._camModeByEntity = {};    // remembered resolved mode, skips re-escalation
    this._camStreamPick = {};      // entity → chosen stream src (HD/SD selector, 9.221.0)
    this._camWatchdog = null;      // no-frame watchdog: hangs don't fire error events
    this._camWsTimer = null;       // WS-snapshot poll for cams both proxies fail on
    // Real-time entity subscriptions (v7.94.0) — a native state_changed feed
    // that triggers a fast, throttled refresh instead of waiting on the poll.
    this._stateSubs = [];
    this._lastRealtimeFetch = 0;
    this._realtimeTrailing = null;
    // Sparklines (v7.94.0) — slow-polled separately from live data since
    // recorder history queries are heavier than the rest of the payload.
    this._sparklines = {};
    this._sparklineInterval = null;
    // Area drill-down (v7.94.0) — id of the area currently expanded, or null.
    this._expandedArea = null;
  }

  // ─── HA property setters ─────────────────────────────────────────────────

  set hass(hass) {
    const first = this._hass === null;
    this._hass = hass;
    if (first) {
      this._loadUiStrings();
      this._render();
      this._startIntervals();
    } else {
      this._updateLiveValues();
    }
  }
  get hass() { return this._hass; }

  set panel(panel) { this._config = panel?.config || {}; }
  set narrow(narrow) {
    if (narrow !== this._narrow) {
      this._narrow = narrow;
      if (this._renderedOnce) this._render();
    }
  }
  set route(route) { this._route = route; }

  connectedCallback() {
    // v6 aesthetic: load the panel's typefaces at document level (shadow DOM
    // can't reliably pull remote @font-face). Graceful: if offline, the
    // font-family fallbacks render and nothing breaks.
    if (!document.getElementById("jarvis-fonts-v6")) {
      const l = document.createElement("link");
      l.id = "jarvis-fonts-v6";
      l.rel = "stylesheet";
      l.href = "https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@300;400;500;700&family=JetBrains+Mono:wght@300;400;500&display=swap";
      document.head.appendChild(l);
    }
    if (this._hass) {
      this._render();
      this._startIntervals();
    }
  }

  disconnectedCallback() {
    this._stopIntervals();
  }

  // ─── Lifecycle ───────────────────────────────────────────────────────────

  _startIntervals() {
    if (!this._clockInterval) {
      this._clockInterval = setInterval(() => this._updateClock(), 1000);
    }
    // Demo rotation kept as fallback — stops once live data arrives
    if (!this._rotationInterval) {
      this._rotationInterval = setInterval(() => this._rotateDominantRoom(), 6000);
    }
    // Live data polling — a slower safety net now that state_changed
    // subscriptions (below) cover the common case within ~2s. Kept as a
    // backstop in case an event is dropped or the subscription fails.
    if (!this._fetchInterval) {
      this._fetchLiveData();  // immediate first call
      this._fetchInterval = setInterval(() => this._fetchLiveData(), 20000);
    }
    this._subscribeCameraEvents();
    this._subscribeStateEvents();
    if (!this._sparklineInterval) {
      this._fetchAreaSparklines();  // immediate first call
      this._sparklineInterval = setInterval(() => this._fetchAreaSparklines(), 300000);
    }
  }

  _stopIntervals() {
    if (this._clockInterval)    { clearInterval(this._clockInterval);    this._clockInterval = null; }
    if (this._rotationInterval) { clearInterval(this._rotationInterval); this._rotationInterval = null; }
    if (this._fetchInterval)    { clearInterval(this._fetchInterval);    this._fetchInterval = null; }
    if (this._camFocusTimer)    { clearTimeout(this._camFocusTimer);     this._camFocusTimer = null; }
    if (this._camStillTimer)    { clearInterval(this._camStillTimer);    this._camStillTimer = null; }
    if (this._camWsTimer)       { clearInterval(this._camWsTimer);       this._camWsTimer = null; }
    if (this._camWatchdog)      { clearTimeout(this._camWatchdog);       this._camWatchdog = null; }
    if (this._realtimeTrailing) { clearTimeout(this._realtimeTrailing);  this._realtimeTrailing = null; }
    if (this._sparklineInterval) { clearInterval(this._sparklineInterval); this._sparklineInterval = null; }
    this._camSubs.forEach(u => { try { u && u(); } catch (_) {} });
    this._camSubs = [];
    this._stateSubs.forEach(u => { try { u && u(); } catch (_) {} });
    this._stateSubs = [];
  }

  async _fetchAreaSparklines() {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/get_area_sparklines" });
      this._sparklines = res?.sparklines || {};
    } catch (err) {
      // Non-critical — tiles just render without a trend line this cycle.
      console.warn("JARVIS: sparkline fetch failed", err);
      return;
    }
    // Only the dashboard tab shows sparklines; avoid disrupting other tabs.
    if (this._currentTab === "dashboard" && this._renderedOnce) this._render();
  }

  async _fetchLiveData() {
    if (!this._hass) return;
    try {
      const result = await this._hass.callWS({ type: "jarvis/get_panel_data" });
      const prev = this._liveData;
      this._liveData = result;
      this._liveDataErr = null;
      if (this._rotationInterval) {
        clearInterval(this._rotationInterval);
        this._rotationInterval = null;
      }
      // Also fetch activity log from DB
      try {
        const logResult = await this._hass.callWS({
          type: "jarvis/get_activity_log", hours: 2, limit: 30
        });
        this._activityData = logResult?.entries || [];
      } catch (_) { /* no entries yet — fine */ }

      // Auto-refresh logs tab if active
      if (this._currentTab === 'logs') {
        this._fetchDebugLog();
      }

      // Fetch cognitive core stats for dashboard
      try {
        const cogEl = this.shadowRoot?.querySelector("#cognitive-stats .loading-cog");
        if (cogEl) {
          // We embed the status as a WebSocket call — the agent's
          // cognitive_status tool is for conversation, this is direct
          const cogData = await this._hass.callWS({ type: "jarvis/get_cognitive_status" });
          if (cogData) {
            const days = cogData.learning?.days_of_data || 0;
            const changes = cogData.learning?.state_changes || 0;
            const cmds = cogData.learning?.commands || 0;
            const pending = cogData.learning?.suggestions || 0;
            const ignores = cogData.ignore_rules || 0;
            const la = cogData.last_analysis || {};
            let laLine;
            if (la.ts) {
              const agoMin = Math.max(0, Math.round((Date.now() / 1000 - la.ts) / 60));
              const agoStr = agoMin < 60 ? this._t("{n}m ago", { n: agoMin })
                : agoMin < 1440 ? this._t("{n}h ago", { n: Math.round(agoMin / 60) })
                : this._t("{n}d ago", { n: Math.round(agoMin / 1440) });
              laLine = `${this._t("Last analysis:")} <span>${agoStr}</span> · ` +
                this._t("{found} found, {stored} stored",
                  { found: la.patterns_found ?? 0, stored: la.new_suggestions ?? 0 });
            } else {
              laLine = `${this._t("Last analysis:")} <span>${this._t("not yet this session")}</span>`;
            }
            cogEl.innerHTML =
              `${this._t("Data:")} <span>${this._t("{n}d", { n: days })}</span> · ` +
              `${this._t("States:")} <span>${changes}</span> · ` +
              `${this._t("Cmds:")} <span>${cmds}</span><br>` +
              `${this._t("Suggestions:")} <span>${pending}</span> · ` +
              `${this._t("Ignores:")} <span>${ignores}</span><br>` +
              laLine;
          }
        }
      } catch (_) {}

      // A full DOM rebuild is only warranted when the STRUCTURE changes —
      // i.e. the number of area tiles differs (an HA area was added/removed).
      // The dominant area changing is handled entirely in place by
      // _patchLiveDom (it updates #dom-name, the stats, the 3D house, etc.),
      // so it must NOT trigger a teardown. Previously a dominant-area change
      // rebuilt the whole shadow DOM — and since the dominant area flips with
      // every motion event, that rebuilt the panel every few seconds, wiping
      // in-progress settings edits and yanking the log scroll. Never rebuild
      // while the user is on the settings or logs tab; defer until they return.
      const structuralChange = !prev ||
        prev.areas?.length !== result.areas?.length;
      const interacting = this._currentTab === "settings" || this._currentTab === "logs"
        || this._currentTab === "memory" || this._currentTab === "suggestions";
      if (structuralChange && !interacting) {
        this._render();
      } else {
        if (structuralChange) this._pendingRender = true; // owed once they leave
        this._patchLiveDom(result);
      }
    } catch (err) {
      this._liveDataErr = err?.message || String(err);
      console.warn("JARVIS: live data fetch failed", err);
    }
  }

  async _fetchAndRender() {
    // Used by toggle/dropdown handlers: fetch fresh data then force
    // a full re-render so button states update immediately. Unlike
    // _fetchLiveData which skips re-render on the settings tab (to
    // keep dropdowns stable during auto-refresh), this always renders.
    await this._fetchLiveData();
    this._render();
  }

  // #634: export the System Log view — the SAME category + text filter the
  // screen is showing — as a timestamped .txt the user can attach to a bug
  // report, without leaving the panel. Pulls a FRESH snapshot from
  // jarvis/get_debug_log rather than scraping the rendered DOM.
  async _downloadLogs() {
    if (!this._hass) return;
    const btn = this.shadowRoot && this.shadowRoot.querySelector("#log-download");
    const orig = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "PREPARING…"; }
    try {
      const result = await this._hass.callWS({ type: "jarvis/get_debug_log" });
      const entries = Array.isArray(result && result.entries) ? result.entries : [];
      const activeFilter = this._logFilter || "all";
      const search = (this._logSearch || "").trim().toLowerCase();
      const filtered = entries.filter(e => {
        if (activeFilter !== "all" && e.cat !== activeFilter) return false;
        if (search && !((e.msg || "").toLowerCase().includes(search) ||
                        (e.cat || "").toLowerCase().includes(search))) return false;
        return true;
      });
      const lines = filtered.map(e =>
        `[${e.date || ""} ${e.ts || ""}] ${String(e.cat || "").padEnd(8)} ${e.msg || ""}`.replace(/\s+$/, ""));
      const now = new Date();
      const header = [
        `JARVIS system log — exported ${now.toISOString()}`,
        `category=${activeFilter}${search ? ` · search="${search}"` : ""}`,
        `${filtered.length} of ${entries.length} entries`,
      ].join("\n");
      const text = header + "\n\n" +
        (lines.join("\n") || "(no entries match the current filter)") + "\n";
      const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const stamp = now.toISOString().replace(/[:.]/g, "-").slice(0, 19);
      const a = document.createElement("a");
      a.href = url;
      a.download = `jarvis-system-log-${stamp}.txt`;
      (this.shadowRoot || document).appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => { try { URL.revokeObjectURL(url); } catch (_) {} }, 2000);
      this._toast(`✓ downloaded ${filtered.length} log ${filtered.length === 1 ? "entry" : "entries"}`, "ok");
    } catch (err) {
      this._toast(`✗ log download failed — ${(err && err.message) || err}`, "err");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = orig || "⬇ DOWNLOAD LOGS"; }
    }
  }

  async _fetchDebugLog() {
    if (!this._hass) return;
    try {
      const result = await this._hass.callWS({ type: "jarvis/get_debug_log" });
      const entries = result?.entries || [];
      const container = this.shadowRoot?.getElementById("debug-log-entries");
      if (!container) return;
      if (!entries.length) {
        container.innerHTML = '<div class="log-loading">No entries yet. Talk to JARVIS to generate log entries.</div>';
        return;
      }
      const cc = {
        CONV:     { color: '#0ff',    icon: '💬', label: 'Conversation' },
        LOCAL:    { color: '#00f5a0', icon: '⚡', label: 'Local Engine' },
        AGENT:    { color: '#ff9d2e', icon: '🤖', label: 'Agent LLM' },
        ROUTE:    { color: '#f80',    icon: '🔀', label: 'Audio Route' },
        CLASSIFY: { color: '#88f',    icon: '🏷️', label: 'Classifier' },
        REASON:   { color: '#b47aff', icon: '🧠', label: 'Reasoning' },
        TTS:      { color: '#0ff',    icon: '🔊', label: 'TTS' },
        ERROR:    { color: '#ff3b3b', icon: '❌', label: 'Error' },
        GATE:     { color: '#567685', icon: '🚧', label: 'Presence Gate' },
        DEDUP:    { color: '#567685', icon: '🔇', label: 'Dedup' },
        CAMERA:   { color: '#00f5a0', icon: '📷', label: 'Camera' },
      };
      // Get active filter
      const activeFilter = this._logFilter || 'all';
      const categoryFiltered = activeFilter === 'all'
        ? entries
        : entries.filter(e => e.cat === activeFilter);
      const search = (this._logSearch || '').trim().toLowerCase();
      const filtered = search
        ? categoryFiltered.filter(e =>
            (e.msg || '').toLowerCase().includes(search) ||
            (e.cat || '').toLowerCase().includes(search))
        : categoryFiltered;

      const countEl = this.shadowRoot?.getElementById("log-count");
      if (countEl) {
        countEl.textContent = search || activeFilter !== 'all'
          ? `${filtered.length} of ${entries.length}`
          : `${entries.length} entries`;
      }

      // Newest-first for display (deque is oldest→newest; reverse it).
      const ordered = filtered.slice().reverse();

      // Skip the DOM rebuild entirely when nothing changed — the common case
      // on the 5s poll. Rebuilding unconditionally is what made the log flicker
      // and jump every few seconds. Signature = count + first/last identity.
      const first = ordered[0];
      const last = ordered[ordered.length - 1];
      const sig = ordered.length + "|" +
        (first ? first.ts + first.msg : "") + "|" +
        (last ? last.ts + last.msg : "");
      if (sig === this._lastLogSig && activeFilter === this._lastLogFilter && search === this._lastLogSearch) {
        return; // unchanged — leave the DOM and the user's scroll position alone
      }
      const filterChanged = activeFilter !== this._lastLogFilter || search !== this._lastLogSearch;

      // Preserve scroll: capture where the user is BEFORE touching the DOM.
      // Newest entries are at the TOP, so "near top" means they're reading the
      // latest; keep them pinned there. Otherwise leave them where they were.
      const nearTop = container.scrollTop < 40;
      const prevTop = container.scrollTop;

      container.innerHTML = ordered.length ? ordered.map(e => {
        const cat = cc[e.cat] || { color: 'var(--text)', icon: '•', label: e.cat };
        const isError = e.cat === 'ERROR' || e.msg.toLowerCase().includes('error') || e.msg.toLowerCase().includes('failed');
        const bgClass = isError ? 'log-entry-error' : '';
        return `<div class="log-entry ${bgClass}" data-cat="${e.cat}">
          <span class="log-ts">${e.ts}</span>
          <span class="log-cat" title="${this._esc(e.cat)}" style="color:${cat.color}">${cat.icon} ${e.cat}</span>
          <span class="log-msg">${e.msg}</span>
        </div>`;
      }).join('') : `<div class="log-loading">No entries match${search ? ` "${this._esc(search)}"` : ''}${activeFilter !== 'all' ? ` in ${activeFilter}` : ''}.</div>`;

      this._lastLogSig = sig;
      this._lastLogFilter = activeFilter;
      this._lastLogSearch = search;

      // Restore scroll. On a deliberate filter change, or when the user was
      // already viewing the latest, show the newest (top). Otherwise keep
      // their position so reading older history isn't interrupted.
      if (filterChanged || nearTop) {
        container.scrollTop = 0;
      } else {
        container.scrollTop = prevTop;
      }
    } catch (err) {
      const c = this.shadowRoot?.getElementById("debug-log-entries");
      if (c) c.innerHTML = '<div class="log-entry-error" style="padding:12px;">Error loading logs: ' + err + '</div>';
    }
  }

  // ─── Data (mock for session 1; live HA hookup session 2) ────────────────

  async _fetchKnowledge() {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/get_knowledge" });
      this._knowledge = { facts: res?.facts || [], stats: res?.stats || {} };
    } catch (err) {
      this._knowledge = { facts: [], stats: {}, error: String(err) };
    }
    this._knowledgeLoaded = true;
    this._renderKnowledgeList();
  }

  async _fetchPersonRoutines() {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/get_person_routines" });
      this._personRoutines = { groups: res?.routines || {} };
    } catch (err) {
      this._personRoutines = { groups: {}, error: String(err) };
    }
    this._personRoutinesLoaded = true;
    this._renderPersonRoutines();
  }

  _renderPersonRoutines() {
    const root = this.shadowRoot;
    if (!root) return;
    const list = root.getElementById("proutine-list");
    if (!list) return;
    const esc = (s) => String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    const groups = this._personRoutines?.groups || {};
    const people = Object.keys(groups).sort();
    if (this._personRoutines?.error) {
      list.innerHTML = `<div class="mem-empty">Couldn't load routines — ${esc(this._personRoutines.error)}</div>`;
      return;
    }
    if (!people.length) {
      list.innerHTML = this._personRoutinesLoaded
        ? `<div class="mem-empty">Nothing person-specific learned yet — JARVIS needs a few weeks of sole-occupant data before routines are confidently individual.</div>`
        : `<div class="mem-empty">Loading…</div>`;
      return;
    }
    list.innerHTML = people.map(person => {
      const items = groups[person]
        .slice().sort((a, b) => (b.confidence || 0) - (a.confidence || 0))
        .map(r => {
          const pct = Math.round((r.confidence || 0) * 100);
          return `<div class="proutine-item">
            <div class="proutine-desc">${esc(r.description)}</div>
            <div class="proutine-meta">
              <span class="sug-conf"><i style="width:${pct}%"></i></span>
              <span class="sug-pct">${pct}% · ×${r.occurrences || '?'}</span>
              ${r.id != null ? `<button class="proutine-forget" data-rid="${esc(r.id)}" title="Forget this routine" style="background:none;border:none;color:var(--secondary-text-color,#888);cursor:pointer;font-size:0.9em;padding:0 2px;margin-left:6px;line-height:1;">✕</button>` : ""}
            </div>
          </div>`;
        }).join("");
      const label = esc(person.replace(/_/g, " ")).replace(/\b\w/g, c => c.toUpperCase());
      return `<div class="mem-group"><div class="mem-group-head">${label}</div>${items}</div>`;
    }).join("");
    list.querySelectorAll(".proutine-forget").forEach(btn => {
      btn.addEventListener("click", async () => {
        const rid = Number(btn.getAttribute("data-rid"));
        if (!Number.isFinite(rid)) return;
        btn.disabled = true;
        try {
          await this._hass.callWS({ type: "jarvis/forget_person_routine", routine_id: rid });
        } catch (err) { /* re-fetch below reflects the true state regardless */ }
        this._fetchPersonRoutines();
      });
    });
  }

  async _fetchBriefings() {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/briefings", limit: 10 });
      this._briefings = { items: res?.briefings || [] };
    } catch (err) {
      this._briefings = { items: [], error: String(err) };
    }
    this._briefingsLoaded = true;
    this._renderBriefings();
  }

  _renderBriefings() {
    const root = this.shadowRoot;
    if (!root) return;
    const list = root.getElementById("briefings-list");
    if (!list) return;
    const esc = (s) => String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    if (this._briefings?.error) {
      list.innerHTML = `<div class="mem-empty">Couldn't load briefings — ${esc(this._briefings.error)}</div>`;
      return;
    }
    const items = this._briefings?.items || [];
    if (!items.length) {
      list.innerHTML = this._briefingsLoaded
        ? `<div class="mem-empty">No briefings yet — they appear here once JARVIS has delivered one.</div>`
        : `<div class="mem-empty">Loading…</div>`;
      return;
    }
    const when = (ts) => {
      if (!ts) return "";
      const d = new Date(/Z|[+-]\d\d:?\d\d$/.test(ts) ? ts : ts + "Z");
      return isNaN(d) ? "" : d.toLocaleString();
    };
    list.innerHTML = items.map((b, i) => `
      <div class="brief-item ${i === 0 ? 'brief-latest' : ''}">
        <div class="brief-when">${esc(when(b.timestamp))}${i === 0 ? ' · latest' : ''}</div>
        <div class="brief-text">${esc(b.text)}</div>
      </div>`).join("");
  }

  _renderKnowledgeList() {
    const root = this.shadowRoot;
    if (!root) return;
    const list = root.getElementById("memory-list");
    if (!list) return;
    const esc = (s) => String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    const facts = this._knowledge?.facts || [];
    const count = root.getElementById("mem-count");
    if (count) count.textContent = facts.length + (facts.length === 1 ? " FACT" : " FACTS");
    if (this._knowledge?.error) {
      list.innerHTML = `<div class="mem-empty">Couldn't load memory — ${esc(this._knowledge.error)}</div>`;
      return;
    }
    if (!facts.length) {
      list.innerHTML = this._knowledgeLoaded
        ? `<div class="mem-empty">Nothing yet. Say "remember that…" to JARVIS, or teach it above.</div>`
        : `<div class="mem-empty">Loading…</div>`;
      return;
    }
    const groups = {};
    facts.forEach(f => { (groups[f.subject] = groups[f.subject] || []).push(f); });
    const labels = { household: "HOUSEHOLD", primary: "ABOUT ME" };
    const order = Object.keys(groups).sort(
      (a, b) => (a === "household" ? -1 : b === "household" ? 1 : a.localeCompare(b)));
    list.innerHTML = order.map(subj => {
      const items = groups[subj].map(f => {
        const soft = (f.source !== "stated" || (f.confidence ?? 1) < 0.9);
        const hedge = soft
          ? `<span class="mem-hedge" title="${esc(f.source)} · ${Math.round((f.confidence ?? 1) * 100)}% sure">~</span>`
          : "";
        const exp = f.expires_at ? `<span class="mem-exp" title="expires">⌛</span>` : "";
        return `<div class="mem-fact" data-id="${f.id}">
          <div class="mem-kv"><span class="mem-key">${esc(f.key)}</span><span class="mem-val">${esc(f.value)}${hedge}${exp}</span></div>
          <button class="mem-forget" data-id="${f.id}" title="Forget this" aria-label="Forget">✕</button>
        </div>`;
      }).join("");
      const label = labels[subj] || esc(subj.replace(/_/g, " ").toUpperCase());
      return `<div class="mem-group"><div class="mem-group-head">${label}</div>${items}</div>`;
    }).join("");
    list.querySelectorAll(".mem-forget").forEach(btn => {
      btn.addEventListener("click", (e) => {
        const id = parseInt(e.currentTarget.getAttribute("data-id"), 10);
        if (!isNaN(id)) this._forgetKnowledge(id);
      });
    });
  }

  _setMemStatus(text, kind) {
    const el = this.shadowRoot?.getElementById("mem-status");
    if (!el) return;
    el.textContent = text || "";
    el.className = "mem-status" + (text && kind ? " " + kind : "");
  }

  // #596: TEACH is live-disabled until both fields are filled, so the common
  // "typed a whole sentence into one box" mistake can't silently no-op.
  _syncMemTeachBtn() {
    const root = this.shadowRoot;
    if (!root) return;
    const key = (root.getElementById("mem-key")?.value || "").trim();
    const value = (root.getElementById("mem-val")?.value || "").trim();
    const btn = root.getElementById("mem-add");
    if (btn) btn.disabled = !(key && value);
  }

  async _teachKnowledge() {
    const root = this.shadowRoot;
    if (!root || !this._hass) return;
    const keyEl = root.getElementById("mem-key");
    const valEl = root.getElementById("mem-val");
    const subjEl = root.getElementById("mem-subject");
    const key = (keyEl?.value || "").trim();
    const value = (valEl?.value || "").trim();
    const subject = subjEl?.value || "household";
    // #596: never discard input silently — say what's missing and focus it.
    if (!key || !value) {
      this._setMemStatus("Enter both fields — a “what” and an “is” (e.g. “trash day” / “Tuesday”).", "warn");
      (!key ? keyEl : valEl)?.focus();
      return;
    }
    const btn = root.getElementById("mem-add");
    if (btn) btn.disabled = true;
    this._setMemStatus("Saving…", null);
    try {
      const res = await this._hass.callWS({
        type: "jarvis/add_knowledge", key, value, subject,
        kind: subject === "primary" ? "preference" : "fact",
      });
      if (res && res.ok === false) {
        // The call succeeded but nothing was stored (e.g. rejected input) —
        // keep what was typed so it can be reworded and retried.
        this._setMemStatus("Couldn’t save that — try rewording the fact.", "err");
      } else {
        this._knowledge = { facts: res?.facts || [], stats: this._knowledge?.stats };
        if (keyEl) keyEl.value = "";
        if (valEl) valEl.value = "";
        this._setMemStatus(`Learned: ${key} → ${value}`, "ok");
        if (keyEl) keyEl.focus();
      }
    } catch (err) {
      // #596: surface the real error (unauthorized, backend failure) instead of
      // swallowing it, and keep the inputs so nothing the user typed is lost.
      const detail = (err && (err.message || err.error || err.code)) || "";
      this._setMemStatus(detail ? `Couldn’t save: ${detail}` : "Couldn’t save — unknown error.", "err");
    }
    this._syncMemTeachBtn();
    this._knowledgeLoaded = true;
    this._renderKnowledgeList();
  }

  async _forgetKnowledge(id) {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/forget_knowledge", fact_id: id });
      this._knowledge = { facts: res?.facts || [], stats: this._knowledge.stats };
    } catch (err) { /* leave list as-is on error */ }
    this._renderKnowledgeList();
  }

  // ─── greeting/data helpers ──────────────────────────────────────────────

  _greeting() {
    const h = new Date().getHours();
    if (h < 5)  return "Good evening";
    if (h < 12) return "Good morning";
    if (h < 18) return "Good afternoon";
    return "Good evening";
  }

  // The configured form of address (Settings → honorific), e.g. a name instead
  // of "sir". Surfaced via panel_data config; falls back to "sir" (the default)
  // when unset or before live data arrives. (issue #210)
  _honorific() {
    let h;
    try { h = this._data()?.config?.honorific; } catch (_e) { h = null; }
    return (h && String(h).trim()) || "sir";
  }

  // ─── global search (issue #209) ─────────────────────────────────────────
  // A header search over BOTH Home Assistant entities and panel sections, so
  // the user can jump straight to a place (e.g. Excluded Entities) or find an
  // entity by name instead of hunting through tabs.
  _searchIndex() {
    return [
      { label: "Command Center", tab: "dashboard", kw: "dashboard home status overview" },
      { label: "Chat", tab: "chat", kw: "chat message talk type text assistant ask conversation" },
      { label: "Residence", tab: "residence", kw: "rooms areas floor plan" },
      { label: "Intrusion", tab: "intrusion", kw: "security alarm breach lockdown" },
      { label: "Faces", tab: "faces", kw: "face recognition household residents guests visitors" },
      { label: "Suggestions", tab: "suggestions", kw: "ideas recommendations" },
      { label: "Settings", tab: "settings", kw: "configuration options preferences" },
      { label: "Logs", tab: "logs", kw: "debug history events" },
      { label: "Memory", tab: "memory", kw: "knowledge facts routines" },
      { label: "Settings · General", tab: "settings", section: "general", kw: "residence sub-agents mode diagnostics" },
      { label: "Settings · Voice & Audio", tab: "settings", section: "voice", kw: "ai models briefings voice confirmation speakers tts" },
      { label: "Settings · Learning", tab: "settings", section: "learning", kw: "anticipation memory observer routine" },
      { label: "Settings · Safety & Energy", tab: "settings", section: "safety", kw: "notifications muted sentinel hazard energy appliances" },
      { label: "Settings · Cameras", tab: "settings", section: "cameras", kw: "camera doorbell diagnostics" },
      { label: "Settings · Home & Extras", tab: "settings", section: "home", kw: "wellbeing character documents extras" },
      { label: "Settings · Floor Plan", tab: "settings", section: "floorplan", kw: "floorplan map rooms floor plan editor" },
      { label: "Settings · Governance", tab: "settings", section: "governance", kw: "governance enforce enforcement kernel kill-switch autonomy safety continuity authority intrusion hazard" },
      { label: "Excluded Entities", tab: "settings", section: "learning", kw: "exclude ignore entity hide noise" },
      { label: "Floor Plan Editor", tab: "settings", section: "floorplan", kw: "floorplan map rooms floor plan" },
      { label: "Cameras", tab: "settings", section: "cameras", kw: "camera cameras feed" },
      { label: "Notifications", tab: "settings", section: "safety", kw: "notify phone push" },
      { label: "Muted Announcements", tab: "settings", section: "safety", kw: "mute shush silence" },
      { label: "AI Models", tab: "settings", section: "voice", kw: "model provider llm" },
      { label: "Sentinel Rules", tab: "settings", section: "safety", kw: "sentinel rule" },
    ];
  }

  // Switch tab (and, for Settings, the active sub-section) programmatically —
  // the same transitions the tab bar / sub-nav click handlers perform.
  _navigateTo(tab, section) {
    if (tab && tab !== this._currentTab) {
      this._currentTab = tab;
      this._render();
      if (tab === "logs") this._fetchDebugLog();
      if (tab === "memory") { this._fetchKnowledge(); this._fetchPersonRoutines(); this._fetchBriefings(); }
    }
    if (tab === "settings" && section) {
      this._settingsSection = section;
      this._applySettingsSections();
    }
  }

  _runGlobalSearch(q) {
    const box = this.shadowRoot && this.shadowRoot.getElementById("gsearch-results");
    if (!box) return;
    const query = String(q || "").trim().toLowerCase();
    if (!query) { box.hidden = true; box.innerHTML = ""; return; }
    // Match the translated label and keywords too, so a German (or any other)
    // UI finds its sections by the words it shows; English still matches.
    const hay = (s) => [s.label, this._t(s.label), s.kw || "", s.kw ? this._t(s.kw) : ""]
      .join(" ").toLowerCase();
    const secs = this._searchIndex().filter(s => hay(s).includes(query)).slice(0, 6);
    const states = this._hass?.states || {};
    const ents = [];
    for (const eid of Object.keys(states).sort()) {
      const name = String(this._entName(eid) || "");
      if (eid.toLowerCase().includes(query) || name.toLowerCase().includes(query)) {
        ents.push(eid);
        if (ents.length >= 8) break;
      }
    }
    let html = "";
    if (secs.length) {
      html += `<div class="gs-group">Sections</div>` + secs.map(s =>
        `<button class="gs-item" data-kind="section" data-tab="${this._esc(s.tab)}" data-section="${this._esc(s.section || '')}">${this._esc(this._t(s.label))}</button>`).join('');
    }
    if (ents.length) {
      html += `<div class="gs-group">Entities</div>` + ents.map(eid =>
        `<button class="gs-item" data-kind="entity" data-eid="${this._esc(eid)}"><span class="gs-ent-name">${this._esc(this._entName(eid))}</span><span class="gs-ent-id">${this._esc(eid)}</span></button>`).join('');
    }
    box.innerHTML = html || `<div class="gs-empty">No matches.</div>`;
    box.hidden = false;
  }

  _onGlobalSearchPick(el) {
    const kind = el.getAttribute("data-kind");
    if (kind === "section") {
      this._navigateTo(el.getAttribute("data-tab"), el.getAttribute("data-section") || null);
    } else if (kind === "entity") {
      const eid = el.getAttribute("data-eid");
      // Land on the Excluded-Entities card (Settings → Learning) and pre-fill the
      // entity picker — the task the reporter was doing when they hit the gap.
      this._navigateTo("settings", "learning");
      setTimeout(() => {
        const f = this.shadowRoot && this.shadowRoot.getElementById("excl-ent-input");
        if (f) { f.value = eid; f.focus(); }
      }, 0);
    }
    const box = this.shadowRoot && this.shadowRoot.getElementById("gsearch-results");
    if (box) { box.hidden = true; box.innerHTML = ""; }
    const input = this.shadowRoot && this.shadowRoot.getElementById("gsearch-input");
    if (input) input.value = "";
  }

  _mockData() {
    return {
      observer:   { state: "RUNNING", level: "live" },
      sleep:      { state: "AWAKE",   level: "live" },
      llm_providers: { state: "UNSET", level: "warn" },
      broadcast:  { state: "ONLINE",  level: "live" },
      notify:     { state: "UNSET",   level: "warn" },
      satellites: { state: "8 / 8",   level: "live" },
      bedrooms: 3,
      areas: 11,
      announcements_today: 14,
      est_cost: "$0.03",
      uptime: "2d 14h",
      dominantRoom: {
        name: "Kitchen",
        subtitle: "Occupied · 14m",
        coord: "#02 · Second Floor",
        temp: "72°",
        humidity: "44%",
        lights: "ON",
        satellite: "ES-E3E534",
        lastMotion: "00:08",
      },
      areasGrid: [
        { name: "Kitchen",         meta: "sat · spkr · mmwave", active: true,  bedroom: false },
        { name: "Office",          meta: "sat · spkr · mmwave", active: true,  bedroom: false },
        { name: "Great Room",      meta: "sat · spkr · mmwave", active: false, bedroom: false },
        { name: "Dining Room",     meta: "sat · spkr",           active: false, bedroom: false },
        { name: "Entry",           meta: "sat · spkr · mmwave", active: false, bedroom: false },
        { name: "Master Bedroom",  meta: "sat · spkr · mmwave", active: false, bedroom: true },
        { name: "Guest Room",      meta: "sat · spkr · mmwave", active: false, bedroom: true },
        { name: "Eliana's Room",   meta: "sat · spkr · mmwave", active: false, bedroom: true },
        { name: "Garage",          meta: "sat · mmwave · cam",  active: true,  bedroom: false },
        { name: "Basement",        meta: "moisture · smoke",    active: false, bedroom: false },
        { name: "Outdoor",         meta: "3 cameras",           active: false, bedroom: false },
      ],
      activity: [
        { ts:"14:31", urgency:"medium",   tag:"KITCHEN",        msg:"motion detected, routing reply here" },
        { ts:"14:18", urgency:"low",      tag:"WASHER",         msg:"cycle complete — announcement suppressed, existing automation handles this" },
        { ts:"14:03", urgency:"medium",   tag:"FRONT DOOR",     msg:"opened — Sam home" },
        { ts:"13:47", urgency:"high",     tag:"DOORBELL",       msg:"rang — no one recognized, broadcast sent" },
        { ts:"13:41", urgency:"muted",    tag:"shush",          msg:"laundry room muted until reset" },
        { ts:"13:22", urgency:"medium",   tag:"BRIEFING",       msg:"requested, delivered to home group" },
        { ts:"12:58", urgency:"low",      tag:"GARAGE",         msg:"door closed" },
        { ts:"12:14", urgency:"medium",   tag:"OFFICE",         msg:"Sam entered, switching observer context" },
        { ts:"11:30", urgency:"low",      tag:"OBSERVER",       msg:"quiet interval — 23 events classified, 0 spoken" },
        { ts:"09:12", urgency:"critical", tag:"LEAK",           msg:"moisture detected in basement — broadcast override fired" },
        { ts:"08:45", urgency:"medium",   tag:"GOOD MORNING",   msg:"briefing delivered on schedule" },
        { ts:"08:03", urgency:"low",      tag:"MASTER BEDROOM", msg:"motion, sleep mode cleared" },
      ],
      roomRotation: [
        { name: "Kitchen", subtitle: "Occupied · 14m", coord: "#02 · Second Floor", temp: "72°", humidity: "44%", lights: "ON"  },
        { name: "Office",  subtitle: "Occupied · 3m",  coord: "#05 · Second Floor", temp: "70°", humidity: "41%", lights: "ON"  },
        { name: "Garage",  subtitle: "Occupied · 1m",  coord: "#09 · Ground Floor", temp: "66°", humidity: "52%", lights: "OFF" },
      ],
    };
  }

  /**
   * Return the data used for rendering. Prefers live WS data; falls back to
   * mock if WS hasn't responded yet. Shapes returned to match _mockData().
   */
  _data() {
    if (!this._liveData) return this._mockData();
    const live = this._liveData;
    return {
      observer:   live.status.observer,
      sleep:      live.status.sleep,
      llm_providers: live.status.llm_providers,
      broadcast:  live.status.broadcast,
      notify:     live.status.notify,
      satellites: live.status.satellites,
      bedrooms:            live.meta.bedrooms,
      areas:               live.meta.areas_monitored,
      announcements_today: live.meta.announcements_today,
      est_cost:            live.meta.est_cost,
      uptime:              live.meta.uptime,
      dominantRoom: {
        name:       live.dominant.name,
        subtitle:   live.dominant.subtitle,
        coord:      live.dominant.coord,
        temp:       live.dominant.temp,
        humidity:   live.dominant.humidity,
        lights:     live.dominant.lights,
        satellite:  live.dominant.satellite,
        lastMotion: live.dominant.last_motion,
      },
      areasGrid: live.areas.map(a => ({
        id: a.id,
        name: a.name,
        caps: a.caps || [],
        active: a.active,
        bedroom: a.bedroom,
        lights_on: a.lights_on || 0,
        lights_total: a.lights_total || 0,
        temp: a.temp || null,
        humidity: a.humidity || null,
        temp_entity: a.temp_entity || null,
        humidity_entity: a.humidity_entity || null,
        last_motion: a.last_motion || null,
      })),
      activity: this._activityData && this._activityData.length > 0
        ? this._activityData
        : [{ ts: "--:--", urgency: "low", tag: "SYSTEM", msg: "No activity yet. Enable announcements or observer to see events here." }],
      config: live.config || {},
      onboarding: live.onboarding || null,
      doors: live.doors || {},
      openings: live.openings || { enabled: false, items: [] },
      // v7.94.0: goals card. Also fixes suggestions, which _data() never
      // carried through from the raw payload — _renderSuggestions(d) has
      // been reading undefined since it was added.
      suggestions: live.suggestions || [],
      goals: live.goals || [],
    };
  }

  /**
   * Patch only the fields that change frequently, without tearing down the
   * whole DOM. Called on every 5s WS refresh when shape is unchanged.
   */
  // Keep the masthead lockdown switch + status badge in sync with the real
  // backend state on every poll — whether engaged from the toggle or
  // auto-engaged by the alarm arming. Runs before the settings/logs early
  // returns below, since the masthead is shared across all tabs.
  _patchLockdown(live) {
    const root = this.shadowRoot;
    if (!root) return;
    const active = !!(live && live.lockdown && live.lockdown.active);
    const btn = root.getElementById("lockdown-btn");
    if (btn) {
      btn.classList.toggle("on", active);
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.setAttribute("title", active ? "Lockdown engaged — tap to lift" : "Tap to engage lockdown");
      const state = btn.querySelector(".ld-state");
      if (state) state.textContent = active ? "ARMED" : "OFF";
    }
    const badge = root.querySelector(".status-badge");
    if (badge) {
      badge.classList.toggle("alert", active);
      badge.textContent = `[ STATUS: ${active ? "LOCKDOWN" : "NOMINAL"} ]`;
    }
  }

  _patchLiveDom(live) {
    const root = this.shadowRoot;
    if (!root) return;
    this._patchLockdown(live);
    // On settings tab, DON'T re-render automatically — it destroys
    // open dropdown menus and resets user interaction state. Settings
    // data only updates when user clicks a toggle/dropdown (which
    // calls _fetchLiveData → _render explicitly after the WS call).
    if (this._currentTab === "settings") {
      return;
    }
    if (this._currentTab === "logs") {
      this._fetchDebugLog();
      return;
    }
    // Status rows — scoped to dashboard's .c-status panel only
    const statusPanel = root.querySelector(".c-status");
    if (statusPanel) {
      const rows = statusPanel.querySelectorAll(".status-row");
      const statusKeys = ["observer", "sleep", "llm_providers", "broadcast", "notify", "satellites"];
      rows.forEach((row, i) => {
        const key = statusKeys[i];
        const st = live.status[key];
        if (!st) return;
        row.className = `status-row ${st.level}`;
        const dot = row.querySelector(".dot");
        if (dot) dot.className = `dot ${st.level}`;
        const v = row.querySelector(".v");
        if (v) v.textContent = st.state;
      });
    }
    // Meta block — scoped to .meta inside .c-status
    const metaEl = statusPanel ? statusPanel.querySelector(".meta") : null;
    if (metaEl) {
      const metaSpans = metaEl.querySelectorAll("span");
      if (metaSpans.length >= 4) {
        metaSpans[0].textContent = live.meta.bedrooms;
        metaSpans[1].textContent = live.meta.areas_monitored;
        metaSpans[2].textContent = live.meta.announcements_today;
        metaSpans[3].textContent = live.meta.uptime;
      }
    }
    // Dominant room
    const nameEl  = root.querySelector("#dom-name");
    const subEl   = root.querySelector("#dom-sub");
    const coordEl = root.querySelector("#dom-coord");
    const footSpans = root.querySelectorAll(".anchor-foot span");
    if (nameEl)  nameEl.textContent  = live.dominant.name;
    if (subEl)   subEl.textContent   = live.dominant.subtitle;
    if (coordEl) coordEl.textContent = live.dominant.coord;
    this._updateDomGauges(live.dominant);
    if (footSpans.length >= 2) {
      footSpans[footSpans.length - 2].textContent = live.dominant.last_motion;
      footSpans[footSpans.length - 1].textContent = live.dominant.satellite;
    }
    const areaEls = root.querySelectorAll(".area");
    areaEls.forEach((el) => {
      const a = live.areas.find((area) => area.id === el.getAttribute("data-area-id"));
      if (a) el.classList.toggle("active", !!a.active);
    });
    const ctlOn = live.config?.light_control_enabled !== false;
    root.querySelectorAll(".area-light").forEach((lightBtn) => {
      const a = live.areas.find((area) => area.id === lightBtn.getAttribute("data-light-area"));
      if (!a) return;
      const lit = (a.lights_total || 0) > 0 && (a.lights_on || 0) > 0;
      lightBtn.classList.toggle("on", lit);
      lightBtn.title = `${a.lights_on}/${a.lights_total} lights on${ctlOn ? ' — tap to toggle' : ''}`;
      const dotLabel = lightBtn.lastChild;
      if (dotLabel && dotLabel.nodeType === Node.TEXT_NODE) {
dotLabel.textContent = lightBtn.classList.contains("adl")
        ? `${a.lights_on}/${a.lights_total} ${lit ? 'ON' : 'OFF'}`
        : (lit ? 'ON' : 'OFF');
      }
    });

    // Activity feed — rebuild rows in place (v6.43.x: previously the feed
    // only refreshed on a full structural re-render, so it silently went
    // stale). Respects the active search filter; the input keeps focus.
    this._updateActivityFeed();

    // Floor plan — rebuild with fresh presence. _fetchMmwave rebuilds the
    // house after mmWave data lands, so the plan reflects live detection.
    if (this._currentTab === 'residence') {
      this._fetchMmwave();
    }
  }

  // ─── Rendering ───────────────────────────────────────────────────────────

  // ── UI localization (v7.94.0) ── post-render text swap. The panel renders in
  // English, then any standalone label whose exact text matches a key in the loaded
  // language file is swapped. Strings fused with dynamic values (counts, entity/model
  // names) never exact-match, so technical values stay unchanged. Language files live
  // at /jarvis_panel_static/i18n/<lang>.json, keyed by the English string.
  _resolveUiLang() {
    try {
      // Prefer the live <select> value over the last-fetched config. On change,
      // the generic cfg-field handler saves ui_language and re-fetches
      // asynchronously; _loadUiStrings (fired by the select's own handler) used
      // to read the not-yet-updated config and so always loaded the PREVIOUS
      // language — the off-by-one the panel's language picker showed (#148). The
      // select already holds the newly chosen value, so read it directly.
      const sel = this.shadowRoot && this.shadowRoot.getElementById("ui-lang-select");
      const val = (sel && sel.value)
        || (this._data && this._data() && this._data().config && this._data().config.ui_language);
      if (val && val !== "auto") return String(val);
    } catch (_) {}
    return (this._hass && this._hass.language) || "en";
  }
  _loadUiStrings(explicit) {
    // `explicit` (the just-chosen language) wins over whatever the DOM/config
    // currently reports, so the language switch can't lag by one selection.
    // Returns a promise so the caller can order save/re-render after the load.
    const picked = (explicit && explicit !== "auto") ? explicit : this._resolveUiLang();
    const full = (picked || "en").toLowerCase();
    const base = full.split("-")[0];
    if (this._uiLangLoaded === full) return Promise.resolve();   // already handled this language
    this._uiLangLoaded = full;
    if (base === "en") { this._uiStrings = null; return Promise.resolve(); }
    // Try the full tag first (e.g. pt-br.json, zh-hans.json), then fall back to the base
    // language (pt.json, zh.json), so region variants can be added without code changes.
    const grab = (lang) => fetch("/jarvis_panel_static/i18n/" + lang + ".json").then((r) => (r.ok ? r.json() : null));
    return grab(full)
      .then((d) => (d || (full !== base ? grab(base) : null)))
      .then((dict) => { this._uiStrings = dict || null; if (this._hass && this.shadowRoot) this._render(); })
      .catch(() => { this._uiStrings = null; });
  }
  _localizeDOM(root) {
    const dict = this._uiStrings;
    if (!dict || !root) return;
    try {
      const walker = document.createTreeWalker(root, 4, null);   // 4 = NodeFilter.SHOW_TEXT (avoid global dep)
      const swaps = [];
      let n;
      while ((n = walker.nextNode())) {
        const raw = n.nodeValue;
        if (!raw) continue;
        const key = raw.trim();
        if (!key) continue;
        const hit = dict[key] || this._matchTemplate(key);
        if (hit) swaps.push([n, raw.replace(key, hit)]);
      }
      for (const s of swaps) s[0].nodeValue = s[1];
      root.querySelectorAll("[title],[placeholder]").forEach((el) => {
        ["title", "placeholder"].forEach((attr) => {
          const v = el.getAttribute(attr);
          if (v && dict[v.trim()]) el.setAttribute(attr, v.replace(v.trim(), dict[v.trim()]));
        });
      });
    } catch (_) {}
  }

  // Keys with {placeholders} ("{n} Occupied", "Occupied · {t}") also match text
  // that arrives already filled in — e.g. backend status strings like
  // "2 READY" — so they translate without touching every render site.
  // Numeric placeholders (n, count, found, stored) only match digits, so "{n}d"
  // can't swallow a word like "Bad"; {t} matches any text.
  _matchTemplate(text) {
    const dict = this._uiStrings;
    if (!dict) return null;
    if (this._tplDict !== dict) {
      this._tplDict = dict;
      this._tpls = Object.keys(dict).filter(k => k.includes("{")).map(k => {
        const names = [];
        const src = k.split(/(\{\w+\})/).map(part => {
          const m = /^\{(\w+)\}$/.exec(part);
          if (!m) return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
          names.push(m[1]);
          return m[1] === "t" ? "(.+?)" : "(\\d+(?:[.,]\\d+)?)";
        }).join("");
        return { re: new RegExp("^" + src + "$"), names, out: dict[k] };
      });
    }
    for (const t of this._tpls) {
      const m = t.re.exec(text);
      if (!m) continue;
      let out = t.out;
      t.names.forEach((nm, i) => { out = out.split("{" + nm + "}").join(m[i + 1]); });
      return out;
    }
    return null;
  }

  // Translate a string that has numbers fused into it. _localizeDOM only swaps
  // whole text nodes, so "Areas · 17 Registered" never matched a key; such
  // strings are keyed with {placeholders} ("Areas · {n} Registered") and filled
  // here. Falls back to the English template when there is no entry.
  _t(s, vars) {
    let out = (this._uiStrings && this._uiStrings[s]) || s;
    if (vars) for (const k of Object.keys(vars)) out = out.split("{" + k + "}").join(String(vars[k]));
    return out;
  }

  // Sections that load their data after the main render (Faces, mutes, briefings,
  // document library …) replace their own innerHTML and were never localized:
  // _localizeDOM only ran once per full render. Watch the shadow root and localize
  // whatever is added later. Swaps change nodeValue/attributes only (characterData,
  // not childList), so they don't re-trigger the observer.
  _watchLocalize() {
    if (this._i18nObserver || !this.shadowRoot || typeof MutationObserver === "undefined") return;
    this._i18nObserver = new MutationObserver((mutations) => {
      if (!this._uiStrings) return;
      const roots = new Set();   // one pass per changed container, not per node
      for (const m of mutations) {
        if (m.addedNodes.length && m.target && m.target.isConnected) roots.add(m.target);
      }
      roots.forEach((r) => this._localizeDOM(r));
    });
    this._i18nObserver.observe(this.shadowRoot, { childList: true, subtree: true });
  }

  // ── Chat tab (issue #322) ─────────────────────────────────────────────────
  // A type-to-JARVIS window so users who'd rather write than talk (or who are
  // up late with others asleep) don't have to leave the panel for HA's Assist
  // box. It routes through JARVIS's own HA conversation entity, so it's the
  // exact same brain as voice — questions and home control both work. Purely
  // additive and frontend-only: no new backend command, no kernel surface.

  /** The JARVIS conversation entity_id, or null to let HA pick its default
   *  agent. State-scan only (the panel is not admin-gated, so the entity
   *  registry WS isn't available to every user). Cached per hass object. */
  _jarvisAgentId() {
    const st = this._hass?.states || {};
    if (st["conversation.jarvis"]) return "conversation.jarvis";
    for (const id of Object.keys(st)) {
      if (!id.startsWith("conversation.")) continue;
      const fn = (st[id].attributes?.friendly_name || "").toLowerCase();
      if (id.includes("jarvis") || fn.includes("jarvis")) return id;
    }
    return null;  // fall back to HA's default conversation agent
  }

  _chatAgentLabel() {
    return this._jarvisAgentId() ? "JARVIS AGENT" : "HA DEFAULT AGENT";
  }

  _renderChatMessages() {
    if (!this._chatMessages.length) {
      return `<div class="chat-empty">Ask JARVIS anything — "is the garage open?", "turn off the lab lights", "what's on my calendar tomorrow?"</div>`;
    }
    const rows = this._chatMessages.map((m) => {
      const cls = m.role === "user" ? "chat-msg chat-user"
                : m.role === "error" ? "chat-msg chat-error"
                : "chat-msg chat-jarvis";
      const who = m.role === "user" ? "YOU" : m.role === "error" ? "ERROR" : "JARVIS";
      return `<div class="${cls}"><span class="chat-who">${who}</span><span class="chat-text">${this._esc(m.text)}</span></div>`;
    }).join("");
    const typing = this._chatBusy
      ? `<div class="chat-msg chat-jarvis chat-typing"><span class="chat-who">JARVIS</span><span class="chat-text">…</span></div>`
      : "";
    return rows + typing;
  }

  /** Repaint only the chat log + compose controls — never a full _render(), so
   *  the input keeps focus and the message history isn't torn down mid-type. */
  _refreshChat() {
    const log = this.shadowRoot?.getElementById("chat-log");
    if (log) {
      log.innerHTML = this._renderChatMessages();
      log.scrollTop = log.scrollHeight;
    }
    const input = this.shadowRoot?.getElementById("chat-input");
    const send  = this.shadowRoot?.getElementById("chat-send");
    if (input) input.disabled = this._chatBusy;
    if (send)  { send.disabled = this._chatBusy; send.textContent = this._chatBusy ? "…" : "SEND"; }
  }

  _clearChat() {
    this._chatMessages = [];
    this._chatConvId = null;
    this._refreshChat();
  }

  async _sendChat() {
    if (this._chatBusy) return;
    const input = this.shadowRoot?.getElementById("chat-input");
    const text = (input?.value || "").trim();
    if (!text) return;
    if (input) input.value = "";
    this._chatMessages.push({ role: "user", text });
    this._chatBusy = true;
    this._refreshChat();
    try {
      const payload = {
        type: "conversation/process",
        text,
        language: this._hass?.language || undefined,
      };
      const agent = this._jarvisAgentId();
      if (agent) payload.agent_id = agent;
      if (this._chatConvId) payload.conversation_id = this._chatConvId;
      const res = await this._hass.callWS(payload);
      this._chatConvId = res?.conversation_id || this._chatConvId;
      const reply = res?.response?.speech?.plain?.speech
        || "(JARVIS returned no text.)";
      this._chatMessages.push({ role: "jarvis", text: reply });
    } catch (err) {
      this._chatMessages.push({
        role: "error",
        text: "Couldn't reach JARVIS — " + (err?.message || String(err)),
      });
    } finally {
      this._chatBusy = false;
      this._refreshChat();
      this.shadowRoot?.getElementById("chat-input")?.focus();
    }
  }

  _render() {
    let body;
    try {
      body = this._html();
    } catch (err) {
      console.error("JARVIS panel: render failed", err);
      body = '<div class="panel"><div class="head"><span>Panel error</span></div>'
        + '<div class="appliance-intro">JARVIS hit an error while drawing this page \u2014 usually a stale entity still referenced in configuration. The details are in your browser console (F12). Reloading often clears it; if not, please report the console error.</div></div>';
    }
    this.shadowRoot.innerHTML = this._styles() + body;
    // Stamp each Settings card with its section BEFORE localization rewrites the
    // heading text — otherwise a translated UI can't be matched back to a section.
    try {
      this._stampSettingsSections();
      this._localizeDOM(this.shadowRoot);
      this._watchLocalize();
      this._wire();
    } catch (err) {
      console.error("JARVIS panel: post-render wiring failed", err);
    }
    this._renderedOnce = true;
    this._pendingRender = false;
  }

  _updateLiveValues() {
    this._updateClock();
  }

  _updateClock() {
    const timeEl = this.shadowRoot.querySelector("#clock-time");
    const dateEl = this.shadowRoot.querySelector("#clock-date");
    const greetEl = this.shadowRoot.querySelector("#greeting-text");
    if (!timeEl) return;
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    const ss = String(now.getSeconds()).padStart(2, "0");
    timeEl.textContent = `${hh}:${mm}:${ss}`;

    const days = ["SUN","MON","TUE","WED","THU","FRI","SAT"];
    const mons = ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"];
    dateEl.textContent = `${days[now.getDay()]} · ${String(now.getDate()).padStart(2,"0")} · ${mons[now.getMonth()]} · ${now.getFullYear()}`;

    if (greetEl) greetEl.textContent = this._greeting();
  }

  _rotateDominantRoom() {
    // Only runs as pre-live-data demo; stops once WS returns data
    if (this._liveData) return;
    const data = this._mockData();
    this._roomRotationIdx = (this._roomRotationIdx + 1) % data.roomRotation.length;
    const r = data.roomRotation[this._roomRotationIdx];
    const nameEl  = this.shadowRoot.querySelector("#dom-name");
    const subEl   = this.shadowRoot.querySelector("#dom-sub");
    const coordEl = this.shadowRoot.querySelector("#dom-coord");
    if (!nameEl) return;
    nameEl.style.opacity = 0;
    setTimeout(() => {
      nameEl.textContent = r.name;
      subEl.textContent  = r.subtitle;
      if (coordEl) coordEl.textContent = r.coord;
      this._updateDomGauges(r);
      nameEl.style.opacity = 1;
    }, 250);
  }

  // ─── HTML helpers (avoid nested template literals) ─────────────────────────

  // Radial (donut) gauge — used for the dominant-room environment readout.
  _radialGauge(id, frac, display, label, hue, dim) {
    const R = 26, C = 2 * Math.PI * R;
    const f = Math.max(0, Math.min(1, frac || 0));
    const off = C * (1 - f);
    return `<div class="rgauge${dim ? ' dim' : ''}">
      <svg viewBox="0 0 64 64" class="rgauge-svg" aria-hidden="true">
        <circle class="rgauge-track" cx="32" cy="32" r="${R}"></circle>
        <circle class="rgauge-fill" id="${id}-arc" cx="32" cy="32" r="${R}"
          style="stroke:hsl(${hue},90%,62%);stroke-dasharray:${C.toFixed(1)};stroke-dashoffset:${off.toFixed(1)};"></circle>
      </svg>
      <div class="rgauge-val" id="${id}-val">${display}</div>
      <div class="rgauge-lbl">${label}</div>
    </div>`;
  }

  _tempFrac(t) { return isFinite(t) ? (t - 50) / 40 : 0; }      // 50–90°F → 0–1
  _tempHue(t) {
    const f = Math.max(0, Math.min(1, this._tempFrac(t)));
    return Math.round(210 - f * 190);                          // cool blue → warm orange
  }

  _domGauges(dr) {
    const t = parseFloat(String(dr.temp));
    const h = parseFloat(String(dr.humidity));
    const lon = /on|^[1-9]/i.test(String(dr.lights || ""));
    return (
      this._radialGauge("g-temp", this._tempFrac(t), dr.temp ?? "—", "Temp", this._tempHue(t), false) +
      this._radialGauge("g-hum", (isFinite(h) ? h / 100 : 0), dr.humidity ?? "—", "Humidity", 190, false) +
      this._radialGauge("g-lite", lon ? 1 : 0.04, lon ? "ON" : "OFF", "Lights", lon ? 48 : 205, !lon)
    );
  }

  _setGauge(id, frac, display, hue, dim) {
    const arc = this.shadowRoot.querySelector(`#${id}-arc`);
    const val = this.shadowRoot.querySelector(`#${id}-val`);
    if (arc) {
      const R = 26, C = 2 * Math.PI * R;
      const f = Math.max(0, Math.min(1, frac || 0));
      arc.style.strokeDashoffset = (C * (1 - f)).toFixed(1);
      if (hue != null) arc.style.stroke = `hsl(${hue},90%,62%)`;
    }
    if (val) {
      val.textContent = display;
      const g = val.closest(".rgauge");
      if (g) g.classList.toggle("dim", !!dim);
    }
  }

  _updateDomGauges(dr) {
    const t = parseFloat(String(dr.temp));
    const h = parseFloat(String(dr.humidity));
    const lon = /on|^[1-9]/i.test(String(dr.lights || ""));
    this._setGauge("g-temp", this._tempFrac(t), dr.temp ?? "—", this._tempHue(t), false);
    this._setGauge("g-hum", (isFinite(h) ? h / 100 : 0), dr.humidity ?? "—", 190, false);
    this._setGauge("g-lite", lon ? 1 : 0.04, lon ? "ON" : "OFF", lon ? 48 : 205, !lon);
  }

  // ─── AI Models (Settings) ───────────────────────────────────────────────
  _modelRoles() {
    return [
      { role: 'llm',        label: 'Main Agent', provKey: 'llm_provider',        modelKey: 'model' },
      { role: 'fast',       label: 'Fast Chat',  provKey: 'fast_provider',        modelKey: 'fast_model' },
      { role: 'classifier', label: 'Classifier', provKey: 'classifier_provider', modelKey: 'classifier_model' },
      { role: 'reasoning',  label: 'Reasoning',  provKey: 'reasoning_provider',  modelKey: 'reasoning_model' },
      { role: 'review',     label: 'Review',     provKey: 'review_provider',     modelKey: 'review_model' },
      { role: 'vision',     label: 'Vision',     provKey: 'vision_provider',     modelKey: 'vision_model' },
      { role: 'camrsn',     label: 'Camera Rsn', provKey: 'camera_reasoning_provider', modelKey: 'camera_reasoning_model' },
    ];
  }

  // Roles whose provider can support extended "thinking" (Gemini/Gemma,
  // Ollama reasoning models). default/tokenDefault must match websocket.py's
  // snapshot defaults — the key has never been saved otherwise.
  _THINKING_ROLES = {
    vision: { key: 'vision_thinking_enabled', default: false, tokenKey: 'vision_thinking_max_tokens', tokenDefault: 1024 },
  };

  // Review enable/disable toggle (#400 #10): the Review role can now be turned
  // on/off straight from the panel instead of only through the options flow.
  _reviewToggleRow(cfg) {
    const on = !!(cfg && cfg.review_enabled);
    return `
      <div class="model-hint model-thinking-row">
        <span>Second-opinion review</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="review_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>`;
  }

  _thinkingToggleRow(cfg, role) {
    const spec = this._THINKING_ROLES[role];
    if (!spec) return '';
    const stored = cfg[spec.key];
    const on = (stored === undefined || stored === null || stored === '') ? spec.default : !!stored;
    const tokens = cfg[spec.tokenKey] ?? spec.tokenDefault;
    return `
      <div class="model-hint model-thinking-row">
        <span>Thinking</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="${spec.key}" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
        ${on ? `<span class="model-thinking-tokens">
          <label for="think-tok-${role}">token budget</label>
          <input id="think-tok-${role}" class="cfg-field cfg-num" type="number" min="256" max="65536" step="128"
                 data-cfg-key="${spec.tokenKey}" value="${tokens}" title="Higher budget so a thinking model has room to think AND answer.">
        </span>` : ''}
      </div>`;
  }

  // Throttle for AUTOMATIC camera analyses (#421): a minimum gap (seconds)
  // between motion/auto-event vision calls, so a frequent trigger doesn't burn
  // through a provider's daily token budget (e.g. Groq's TPD cap). 0 = off.
  // Explicit "analyze camera" requests and doorbell presses are never throttled.
  _visionThrottleRow(cfg) {
    const v = cfg.vision_min_interval ?? 0;
    return `
      <div class="model-hint model-thinking-row">
        <span>Auto-analysis min interval</span>
        <span class="model-thinking-tokens">
          <input id="vision-min-interval" class="cfg-field cfg-num" type="number" min="0" max="86400" step="30"
                 data-cfg-key="vision_min_interval" value="${v}"
                 title="Minimum seconds between automatic (motion / auto-event) camera analyses, to cap vision token use. 0 = off. Explicit requests and doorbell presses are never throttled.">
          <label for="vision-min-interval">sec (0 = off)</label>
        </span>
      </div>`;
  }

  // Fast-chat tier (latency): enable + the complexity threshold below which a
  // simple conversational turn uses this small model instead of the Main Agent.
  // The provider/model selectors come from the standard model-role row; these
  // are the fast-chat-specific extras. Off until a fast model is chosen above.
  _fastChatRows(cfg) {
    const on = !!(cfg && cfg.fast_chat_enabled);
    const thr = (cfg && cfg.fast_chat_max_complexity != null) ? cfg.fast_chat_max_complexity : 70;
    return `
      <div class="model-hint model-thinking-row">
        <span>Fast chat (simple turns)</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="fast_chat_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>
      <div class="model-hint model-thinking-row">
        <span>Use when complexity &lt;</span>
        <span class="model-thinking-tokens">
          <input class="cfg-field cfg-num" type="number" min="0" max="100" step="5"
                 data-cfg-key="fast_chat_max_complexity" value="${thr}"
                 title="Turns scoring below this (0–100) use the fast model; at or above it the Main Agent handles them. Direct-reasoning turns always use the Main Agent. Default 70.">
        </span>
      </div>
      <!-- #726: make it obvious whether Fast Chat will actually route, and let
           the model be verified without guessing. Filled by _loadFastChatStatus. -->
      <div class="fast-chat-status" data-fast-status>Loading Fast Chat status…</div>
      <div class="model-hint model-thinking-row">
        <button class="toggle-btn" type="button" data-fast-test
                title="List the fast provider's models and check the fast model is there. Never downloads anything.">Test fast model</button>
        <span class="fast-chat-test-result" data-fast-test-result></span>
      </div>
      ${this._reflexRows(cfg)}
      ${this._visualRows(cfg)}
      ${this._listsRows(cfg)}
      ${this._timersRows(cfg)}
      ${this._upkeepRows(cfg)}
      ${this._callAnnouncerRows(cfg)}
      ${this._visitorRows(cfg)}
      ${this._interpreterRows(cfg)}`;
  }

  // Interpreter mode (M16): two-language live interpreting for a visitor or call.
  // Explicit start/stop, and it also ends on an inactivity timeout. While on,
  // each spoken turn is translated into the other language and read back. Needs
  // a reachable language model. Off by default (it takes over the chat path).
  _interpreterRows(cfg) {
    const on = !!(cfg && cfg.interpreter_enabled);
    const to = (cfg && cfg.interpreter_timeout_s != null) ? cfg.interpreter_timeout_s : 180;
    return `
      <div class="model-hint model-thinking-row">
        <span title="Let JARVIS interpret live between two languages for a visitor or a call — 'interpret between English and Spanish'. While on, each turn is translated into the other language and read back, until you say 'stop interpreting' or it times out. Needs a reachable language model. Default off.">Interpreter mode</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="interpreter_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>
      <div class="model-hint model-thinking-row" ${on ? '' : 'style="opacity:.5"'}>
        <span title="End interpreting automatically after this many seconds with nothing said.">Interpreter timeout (seconds)</span>
        <input class="cfg-field cfg-num" type="number" min="30" max="3600" step="10"
               data-cfg-key="interpreter_timeout_s" value="${to}" placeholder="180">
      </div>`;
  }

  // Visitor dialogue (M16): a bounded listen-and-reply with someone at the door,
  // over the camera backchannel. A visitor is the restricted audience — JARVIS
  // never reveals who's home, whether anyone's home, names or schedules; it can
  // only take a message. Needs camera audio (muted by default). Off by default.
  _visitorRows(cfg) {
    const on = !!(cfg && cfg.visitor_dialogue_enabled);
    return `
      <div class="model-hint model-thinking-row">
        <span title="Let JARVIS talk with someone at a camera/doorbell — 'ask who's at the door', 'tell the visitor I'll be right there', 'take a message'. A visitor is treated as a stranger: JARVIS never reveals who is home, whether anyone is home, names or schedules; it can only take a message. Uses the camera backchannel (enable camera audio too). Default off.">Talk to visitors at the door</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="visitor_dialogue_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>`;
  }

  // Emergency escalation ladder (M17): when a confirmed intrusion goes
  // unacknowledged, reach owner-defined OUTSIDE contacts — a real call where
  // configured, otherwise an SMS or a push — repeat-until-answered, every round
  // journaled. A placed call is not an acknowledgement. Never dials emergency
  // services; JARVIS is supplementary. Off by default, and it only ever reaches
  // the contacts listed here.
  _escalationRows(cfg) {
    const on = !!(cfg && cfg.escalation_enabled);
    const step = (cfg && cfg.escalation_step_seconds != null) ? cfg.escalation_step_seconds : 120;
    const rounds = (cfg && cfg.escalation_max_rounds != null) ? cfg.escalation_max_rounds : 3;
    return `
      <div class="toggle-row">
        <span class="toggle-label">Emergency escalation</span>
        <span class="toggle-desc">If a confirmed intrusion or a smoke / CO / gas / water alert isn't acknowledged, reach the contacts below &mdash; a call where you set one, otherwise an SMS or a push &mdash; and keep trying until someone acknowledges. A placed call is not an acknowledgement. A dead or unavailable safety sensor is reported, never read as "all clear". Never dials 911/988 or any emergency service; this is a supplementary heads-up, not a monitored alarm. Off by default.</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="escalation_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>
      <div class="cfg-row" ${on ? '' : 'style="opacity:.5"'}>
        <label>Grace &amp; repeat interval <span class="cfg-sub">seconds to wait for an acknowledgement before reaching out, and between rounds</span></label>
        <input class="cfg-field cfg-num" type="number" min="15" max="3600" step="15" data-cfg-key="escalation_step_seconds" value="${step}" placeholder="120">
      </div>
      <div class="cfg-row" ${on ? '' : 'style="opacity:.5"'}>
        <label>Maximum rounds <span class="cfg-sub">how many times to cycle the contacts before giving up</span></label>
        <input class="cfg-field cfg-num" type="number" min="1" max="20" step="1" data-cfg-key="escalation_max_rounds" value="${rounds}" placeholder="3">
      </div>
      <div class="cfg-row" ${on ? '' : 'style="opacity:.5"'}>
        <label>Emergency contacts <span class="mode-bind-sub">a phone number (for call/SMS) or a notify.* service &rarr; how to reach it</span></label>
        ${this._renderKvMap('emergency_contacts', (cfg && cfg.emergency_contacts) || {}, { keyType: 'text', valType: 'enum:call|sms|notify', addLabel: '+ Contact', empty: 'None \u2014 add a number or a notify.* service and pick how to reach it.' })}
      </div>`;
  }

  // Wellness check (M17, gap 8): gentle, owner-defined care rules. JARVIS speaks a
  // quiet in-home check-in first ("are you all right?") and only escalates via the
  // emergency contacts above if no one answers. Missing/dead sensors are reported
  // honestly, never read as "all fine". Supplementary, non-medical, off by default.
  _wellnessRows(cfg) {
    const on = !!(cfg && cfg.wellness_enabled);
    const morning = !!(cfg && cfg.wellness_morning_check);
    const mtime = (cfg && cfg.wellness_morning_time) || '10:00';
    const since = (cfg && cfg.wellness_morning_since) || '00:00';
    const resp = (cfg && cfg.wellness_response_seconds != null) ? cfg.wellness_response_seconds : 300;
    const away = !(cfg && cfg.wellness_suppress_when_away === false);
    const guests = !(cfg && cfg.wellness_suppress_with_guests === false);
    return `
      <div class="toggle-row">
        <span class="toggle-label">Wellness check</span>
        <span class="toggle-desc">Gentle, owner-defined care rules. JARVIS speaks a quiet check-in first ("are you all right? just say you're fine") and only reaches the emergency contacts above if no one answers. A missing or dead sensor is reported honestly &mdash; silence is never read as "all fine". JARVIS is supplementary, not a medical or monitored alarm. Off by default.</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="wellness_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>
      <div class="toggle-row" ${on ? '' : 'style="opacity:.5"'}>
        <span class="toggle-label">Morning movement</span>
        <span class="toggle-desc">Check in if no movement has been detected anywhere in the house by the time below.</span>
        <button class="toggle-btn ${morning ? 'on' : 'off'}" data-cfg-key="wellness_morning_check" data-cfg-val="${morning ? 'false' : 'true'}">${morning ? 'ON' : 'OFF'}</button>
      </div>
      <div class="cfg-row" ${(on && morning) ? '' : 'style="opacity:.5"'}>
        <label>Check by <span class="cfg-sub">time of day (HH:MM) by which some movement is expected</span></label>
        <input class="cfg-field" type="text" data-cfg-key="wellness_morning_time" value="${this._esc(mtime)}" placeholder="10:00">
      </div>
      <div class="cfg-row" ${(on && morning) ? '' : 'style="opacity:.5"'}>
        <label>Day starts at <span class="cfg-sub">movement counts from this time (HH:MM) &mdash; usually midnight</span></label>
        <input class="cfg-field" type="text" data-cfg-key="wellness_morning_since" value="${this._esc(since)}" placeholder="00:00">
      </div>
      <div class="cfg-row" ${on ? '' : 'style="opacity:.5"'}>
        <label>Room occupied too long <span class="mode-bind-sub">name a room &rarr; minutes before a gentle check-in</span></label>
        ${this._renderKvMap('wellness_room_limits', (cfg && cfg.wellness_room_limits) || {}, { keyType: 'text', valType: 'number', addLabel: '+ Room', empty: 'None \u2014 name a room (e.g. bathroom) and set how many minutes is too long.' })}
      </div>
      <div class="cfg-row" ${on ? '' : 'style="opacity:.5"'}>
        <label>Wait for an answer <span class="cfg-sub">seconds to wait after the spoken check-in before reaching your contacts</span></label>
        <input class="cfg-field cfg-num" type="number" min="60" max="3600" step="30" data-cfg-key="wellness_response_seconds" value="${resp}" placeholder="300">
      </div>
      <div class="toggle-row" ${on ? '' : 'style="opacity:.5"'}>
        <span class="toggle-label">Pause when everyone's away</span>
        <span class="toggle-desc">Don't run wellness checks while the house is confidently empty.</span>
        <button class="toggle-btn ${away ? 'on' : 'off'}" data-cfg-key="wellness_suppress_when_away" data-cfg-val="${away ? 'false' : 'true'}">${away ? 'ON' : 'OFF'}</button>
      </div>
      <div class="toggle-row" ${on ? '' : 'style="opacity:.5"'}>
        <span class="toggle-label">Pause when a guest is present</span>
        <span class="toggle-desc">Don't run wellness checks while someone JARVIS doesn't recognise is in the home.</span>
        <button class="toggle-btn ${guests ? 'on' : 'off'}" data-cfg-key="wellness_suppress_with_guests" data-cfg-val="${guests ? 'false' : 'true'}">${guests ? 'ON' : 'OFF'}</button>
      </div>`;
  }

  // To-do / shopping lists (M15): read and edit the household's Home Assistant
  // todo.* lists by voice ("add milk to the shopping list"). Add and read also
  // work offline. On by default — a benign, always owner-initiated utility.
  _listsRows(cfg) {
    const on = !(cfg && cfg.lists_enabled === false);
    return `
      <div class="model-hint model-thinking-row">
        <span title="Let JARVIS read and edit your Home Assistant to-do / shopping lists — 'add milk to the shopping list', 'what's on the shopping list', 'tick milk off'. Add and read also work with the cloud down. Default on.">To-do lists</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="lists_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>`;
  }

  // Countdown timers (M15): kitchen-style timers by voice ("set a ten minute
  // timer", "how long on the pasta timer", "cancel it"). Named timers survive a
  // restart and ring on the speakers. Set/query/cancel all work offline. On by
  // default — a benign, always owner-initiated utility.
  _timersRows(cfg) {
    const on = !(cfg && cfg.timers_enabled === false);
    return `
      <div class="model-hint model-thinking-row">
        <span title="Let JARVIS set countdown timers by voice — 'set a ten minute timer', 'set a pasta timer for 15 minutes', 'how long is left on the pasta timer', 'cancel the pasta timer'. Named timers survive a restart and ring on your speakers when they're up. Setting, checking and cancelling all work with the cloud down. Default on.">Timers</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="timers_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>`;
  }

  // Home upkeep watch (M15): a read-only health scan — low batteries, devices
  // offline too long, pending updates, stale backup — surfaced in the briefing
  // and via "what needs attention?". It only reports; it never installs or
  // changes anything. On by default, with tunable thresholds.
  _upkeepRows(cfg) {
    const on = !(cfg && cfg.upkeep_watch === false);
    const batt = (cfg && cfg.upkeep_battery_threshold != null) ? cfg.upkeep_battery_threshold : 20;
    const hrs = (cfg && cfg.upkeep_unavailable_hours != null) ? cfg.upkeep_unavailable_hours : 24;
    const days = (cfg && cfg.upkeep_backup_max_days != null) ? cfg.upkeep_backup_max_days : 7;
    return `
      <div class="model-hint model-thinking-row">
        <span title="A read-only home health check: low batteries, devices that have been offline too long, pending Home Assistant / add-on / device updates, and a stale backup. Surfaced in your briefing and when you ask 'what needs attention?'. JARVIS only reports — it never installs an update or changes a device. Default on.">Home upkeep watch</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="upkeep_watch" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>
      <div class="model-hint model-thinking-row" ${on ? '' : 'style="opacity:.5"'}>
        <span title="Flag a battery at or below this percentage.">Battery low below (%)</span>
        <input class="cfg-field cfg-num" type="number" min="1" max="100" step="1"
               data-cfg-key="upkeep_battery_threshold" value="${batt}" placeholder="20">
      </div>
      <div class="model-hint model-thinking-row" ${on ? '' : 'style="opacity:.5"'}>
        <span title="Report a device that has been unavailable (offline) at least this many hours.">Offline for at least (hours)</span>
        <input class="cfg-field cfg-num" type="number" min="1" max="720" step="1"
               data-cfg-key="upkeep_unavailable_hours" value="${hrs}" placeholder="24">
      </div>
      <div class="model-hint model-thinking-row" ${on ? '' : 'style="opacity:.5"'}>
        <span title="Flag when the last successful backup is older than this many days.">Backup stale after (days)</span>
        <input class="cfg-field cfg-num" type="number" min="1" max="365" step="1"
               data-cfg-key="upkeep_backup_max_days" value="${days}" placeholder="7">
      </div>`;
  }

  // Call announcer (M16): announce "<caller> is calling" on a ringing phone-state
  // sensor, in the house's announcement speakers — silent in sleep / quiet hours
  // unless the caller is flagged urgent. Reads a phone sensor; never places or
  // answers a call. Off by default (a proactive interruption surface).
  _callAnnouncerRows(cfg) {
    const on = !!(cfg && cfg.call_announcer_enabled);
    return `
      <div class="model-hint model-thinking-row">
        <span title="Announce incoming calls ('Alice is calling') on your speakers when a phone-state sensor rings. Silent during sleep / quiet hours unless the caller is in your urgent list. JARVIS only announces — it never places or answers the call. Default off.">Announce incoming calls</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="call_announcer_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>
      <div class="model-hint model-thinking-row" ${on ? '' : 'style="opacity:.5"'}>
        <label style="flex:1">Phone-state sensors <span class="mode-bind-sub">which sensors ring (empty = auto-detect *_phone_state)</span></label>
        ${this._renderEntityMulti('call_announce_sensors', cfg && cfg.call_announce_sensors, { domain: 'sensor', placeholder: 'type to find a phone-state sensor…' })}
      </div>
      <div class="model-hint model-thinking-row" ${on ? '' : 'style="opacity:.5"'}>
        <span title="Comma-separated names or numbers that should be announced even during sleep / quiet hours.">Urgent callers (announce even when quiet)</span>
        <input class="cfg-field" type="text" data-cfg-key="call_announce_urgent" data-cfg-parse="csv"
               value="${this._cfgCsv ? this._cfgCsv(cfg && cfg.call_announce_urgent) : ((cfg && cfg.call_announce_urgent || []).join(', '))}" placeholder="e.g. Mum, Work, 555-0100">
      </div>
      <div class="model-hint model-thinking-row" ${on ? '' : 'style="opacity:.5"'}>
        <span title="Optional: the sensor attribute that holds the caller's name or number, if your setup exposes one.">Caller-id attribute (optional)</span>
        <input class="cfg-field" type="text" data-cfg-key="call_announce_caller_attribute"
               value="${(cfg && cfg.call_announce_caller_attribute) || ''}" placeholder="e.g. caller">
      </div>`;
  }

  // Visual output (M14): let JARVIS put a camera feed, agenda, weather, energy or
  // a chart on a screen via the show_on_screen tool. Off by default — it's a new
  // disclosure surface; every push is privacy-checked for who can see the screen.
  _visualRows(cfg) {
    const on = !!(cfg && cfg.visual_output);
    return `
      <div class="model-hint model-thinking-row">
        <span title="Let JARVIS show a camera, agenda, weather, energy or a chart on a display when you ask ('show the front door on the living room TV'). Every push is checked against who can see that screen — a private-room camera or someone else's agenda won't appear on a shared screen. Default off.">Show on screen (visual output)</span>
        <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="visual_output" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
      </div>`;
  }

  // Conversational reflex (M13): stream the reply so TTS starts on the first
  // sentence, and let a new utterance interrupt JARVIS mid-answer. Both ship off
  // — streaming uses HA's chat-log TTS pipeline (needs HA 2025.7+) instead of
  // Cast routing, and barge-in stops an in-flight announcement (grave/safety
  // alerts are never cut by casual speech). Turn on and measure first-audio in
  // the diagnostics download.
  _reflexRows(cfg) {
    const stream = !!(cfg && cfg.streaming_reply);
    const barge = !!(cfg && cfg.barge_in);
    return `
      <div class="model-hint model-thinking-row">
        <span title="Stream the reply into Home Assistant's chat log so text-to-speech starts on the first sentence while the rest generates. Uses HA's own voice pipeline (2025.7+) rather than Cast routing. Default off.">Streaming replies (first-sentence TTS)</span>
        <button class="toggle-btn ${stream ? 'on' : 'off'}" data-cfg-key="streaming_reply" data-cfg-val="${stream ? 'false' : 'true'}">${stream ? 'ON' : 'OFF'}</button>
      </div>
      <div class="model-hint model-thinking-row">
        <span title="Let a new utterance stop JARVIS while it is speaking, and answer the follow-up in context. Safety and emergency announcements are never cut off by casual speech. Default off.">Barge-in (interrupt mid-answer)</span>
        <button class="toggle-btn ${barge ? 'on' : 'off'}" data-cfg-key="barge_in" data-cfg-val="${barge ? 'false' : 'true'}">${barge ? 'ON' : 'OFF'}</button>
      </div>`;
  }

  _renderModelRoles(d) {
    const ALL_PROVIDERS = ['groq', 'openai', 'gemini', 'ollama', 'anthropic', 'custom'];
    const cfg = d.config || {};
    // Every provider JARVIS speaks is selectable. Ones without a stored key or
    // endpoint are marked "needs setup" — add a key in Settings → Devices &
    // Services → JARVIS → Configure and it starts fetching models. (Previously
    // the list was filtered to configured providers, which hid the fact that
    // OpenAI, Anthropic, and any OpenAI-compatible endpoint are supported too.)
    const configured = (Array.isArray(cfg.configured_providers) && cfg.configured_providers.length)
      ? cfg.configured_providers
      : ALL_PROVIDERS;
    const defaultProvider = configured[0] || 'groq';
    const cfgSet = new Set(configured);
    return this._modelRoles().map(r => {
      const storedProv = cfg[r.provKey];
      const curProv = storedProv || defaultProvider;
      const curModel = cfg[r.modelKey] || '';
      // Show all known providers (all entries are safe literals); the current
      // one stays selected. Unconfigured providers carry a "needs setup" hint.
      const provOpts = ALL_PROVIDERS.map(p => {
        const label = cfgSet.has(p) ? p : `${p} — needs setup`;
        return `<option value="${p}"${p === curProv ? ' selected' : ''}>${label}</option>`;
      }).join('');
      // Model select starts with the current value + a loading hint; it's
      // repopulated live from the provider via _loadModelsFor().
      const modelOpts =
        (curModel ? `<option value="${this._esc(curModel)}" selected>${this._esc(curModel)}</option>` : '') +
        `<option value="" disabled>loading…</option>` +
        `<option value="__custom__">✎ Custom…</option>`;
      return `
        <div class="model-row" data-role="${r.role}">
          <span class="model-label">${r.label}</span>
          <select class="notify-select prov-select" data-role="${r.role}" data-cfg-key="${r.provKey}">${provOpts}</select>
          <select class="notify-select model-select" data-role="${r.role}" data-cfg-key="${r.modelKey}" data-current="${this._esc(curModel)}">${modelOpts}</select>
          <input class="model-custom" data-role="${r.role}" data-cfg-key="${r.modelKey}"
                 type="text" placeholder="enter model id" value="${this._esc(curModel)}" />
          ${r.role === 'vision' ? `<div class="model-hint">Needs an image-capable model — e.g. moondream on Ollama, or a Groq vision model. Text-only models (like gpt-oss) will fail on camera analysis.</div>` : ''}
          ${r.role === 'review' ? this._reviewToggleRow(cfg) : ''}
          ${this._thinkingToggleRow(cfg, r.role)}
          ${r.role === 'vision' ? this._visionThrottleRow(cfg) : ''}
          ${r.role === 'fast' ? this._fastChatRows(cfg) : ''}
        </div>`;
    }).join('');
  }

  _customLlmUrl(config) {
    const cfg = config || {};
    return cfg.custom_base_url || cfg.llm_base_url || '';
  }

  _ollamaLlmUrl(config) {
    const cfg = config || {};
    return cfg.ollama_base_url || cfg.llm_base_url || '';
  }

  _esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  async _saveConfig(key, value) {
    if (!this._hass || !key) return;
    try {
      await this._hass.callWS({ type: 'jarvis/update_config', key, value });
      this._toast(`✓ ${key} → ${value}`, 'ok');
    } catch (err) {
      this._toast(`✗ ${key} — ${err?.message || err}`, 'err');
    }
  }

  // Parse a comma-separated settings field into a clean list — trimmed, blanks
  // dropped (settings-audit list overrides, 9.166.0). "a, b , ,c" -> ["a","b","c"].
  _cfgCsv(raw) {
    return String(raw == null ? '' : raw)
      .split(',')
      .map(s => s.trim())
      .filter(Boolean);
  }

  // Parse a settings field holding a JSON object/array (settings-audit map
  // overrides, 9.166.0). Empty = {} (an empty map, the usual default). Throws on
  // invalid JSON so the caller can abort the save and warn instead of storing junk.
  _cfgJson(raw) {
    const s = String(raw == null ? '' : raw).trim();
    if (!s) return {};
    return JSON.parse(s);
  }

  // Wire every config on/off toggle (a button carrying both data-cfg-key and
  // data-cfg-val) under `root`. Extracted from the main wiring pass so cards
  // rendered lazily — the Intrusion tab is populated after that pass runs —
  // can wire their own toggles; otherwise those buttons render but clicking
  // does nothing (issue #111). Idempotent: a button is wired at most once.
  _wireConfigToggles(root) {
    if (!root) return;
    root.querySelectorAll("[data-cfg-key][data-cfg-val]").forEach(btn => {
      if (btn._cfgWired) return;
      btn._cfgWired = true;
      btn.addEventListener("click", async (e) => {
        const key = e.currentTarget.getAttribute("data-cfg-key");
        const rawVal = e.currentTarget.getAttribute("data-cfg-val");
        const value = rawVal === "true" ? true : rawVal === "false" ? false : rawVal;
        if (!key || !this._hass) return;
        // Gate: a toggle carrying data-confirm must be explicitly acknowledged
        // before it can be switched ON (e.g. FRIDAY, which can actuate the home).
        // Only enabling (value === true) prompts; turning it back off never does.
        const confirmMsg = e.currentTarget.getAttribute("data-confirm");
        if (confirmMsg && value === true && !window.confirm(this._t(confirmMsg))) return;
        try {
          await this._hass.callWS({ type: "jarvis/update_config", key, value });
          this._toast(`✓ ${key} → ${value}`, "ok");
          await this._fetchAndRender();
        } catch (err) {
          this._toast(`✗ ${key} — ${err?.message || err}`, "err");
        }
      });
    });
  }

  // ── Governance tab: the kernel enforce kill-switches ──────────────────────
  // Fetches jarvis/get_enforcement and renders a toggle + explanation per
  // switch into #gov-body. Called when the Settings tab renders and when the
  // Governance sub-section is opened. Safe to call repeatedly.
  async _fetchEnforcement() {
    const body = this.shadowRoot && this.shadowRoot.getElementById("gov-body");
    if (!body || !this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/get_enforcement" });
      const switches = (res && res.switches) || [];
      body.innerHTML = this._renderEnforcement(switches);
      this._wireEnforcementToggles(body);
    } catch (err) {
      body.innerHTML = `<div class="mem-sub">Couldn't load governance switches — ${this._esc(err?.message || String(err))}</div>`;
    }
  }

  _renderEnforcement(switches) {
    const row = (s) => {
      const on = !!s.enabled;
      const phase = s.phase ? `<span style="opacity:.6;font-size:11px;margin-left:6px;">${this._esc(s.phase)}</span>` : "";
      const ovr = s.overridden ? `<span style="opacity:.7;font-size:11px;margin-left:6px;color:var(--warning,#e0a030);">overridden</span>` : "";
      return `
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;padding:10px 0;border-bottom:1px solid rgba(255,255,255,.07);">
        <div style="flex:1;min-width:0;">
          <div style="font-weight:600;">${this._esc(s.name)}${phase}${ovr}</div>
          <div class="mem-sub" style="margin-top:3px;">${this._esc(s.explanation)}</div>
        </div>
        <button class="toggle-btn ${on ? 'on' : 'off'} gov-toggle"
                data-gov-key="${this._esc(s.key)}" data-gov-enabled="${on ? '1' : '0'}"
                data-gov-cat="${this._esc(s.category)}" data-gov-name="${this._esc(s.name)}"
                style="flex:0 0 auto;">${on ? 'ON' : 'OFF'}</button>
      </div>`;
    };
    const caps = switches.filter(s => s.category === "capability");
    const safety = switches.filter(s => s.category === "safety");
    // Ready & fail-safe shadows still OFF — what the one-click control would turn ON.
    const readyOff = caps.filter(s => s.bulk_safe && !s.enabled);
    let html = "";
    if (caps.length) {
      html += `<div class="mem-sub" style="margin:4px 0 2px;font-weight:600;">Owner opt-in capabilities</div>`;
      html += `<div class="mem-sub" style="margin-bottom:6px;">These ship OFF. Turning one ON makes the kernel authoritative for that capability — your choice, behaviour-changing.</div>`;
      // One-click: enable every ready & fail-safe shadow at once. Excludes the
      // autonomy grant and the step-up-PIN security tier (they stay per-switch).
      const readyNames = readyOff.map(s => this._esc(s.name)).join(", ");
      html += `<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 10px;margin-bottom:8px;border:1px solid rgba(90,170,255,.3);border-radius:8px;background:rgba(90,170,255,.06);">
        <div style="flex:1;min-width:0;">
          <div style="font-weight:600;">Enable all ready &amp; fail-safe shadows</div>
          <div class="mem-sub" style="margin-top:3px;">${readyOff.length
            ? `Turns on ${readyOff.length} ready shadow${readyOff.length === 1 ? '' : 's'} at once: ${readyNames}. The autonomy grant and step-up authentication are left for you to decide per switch.`
            : `All ready &amp; fail-safe shadows are already on. The autonomy grant and step-up authentication stay a per-switch decision.`}</div>
        </div>
        <button class="toggle-btn ${readyOff.length ? 'off' : 'on'}" id="gov-enable-ready"
                ${readyOff.length ? '' : 'disabled'} style="flex:0 0 auto;">${readyOff.length ? 'ENABLE' : 'ALL ON'}</button>
      </div>`;
      html += caps.map(row).join("");
    }
    if (safety.length) {
      html += `<div class="mem-sub" style="margin:14px 0 2px;font-weight:600;">Safety &amp; governance — kill-switches (keep ON)</div>`;
      html += `<div class="mem-sub" style="margin-bottom:6px;">These ship ON and guard autonomous behaviour. Turning one OFF reverts that guard to observe-only (log-only) — only for debugging.</div>`;
      html += safety.map(row).join("");
    }
    return html || `<div class="mem-sub">No governance switches reported.</div>`;
  }

  _wireEnforcementToggles(root) {
    if (!root) return;
    const bulkBtn = root.querySelector("#gov-enable-ready");
    if (bulkBtn && !bulkBtn._govWired) {
      bulkBtn._govWired = true;
      bulkBtn.addEventListener("click", async () => {
        if (!this._hass || bulkBtn.disabled) return;
        if (!window.confirm(this._t("Enable all ready & fail-safe shadows?\n\nThis turns on every capability whose enforce path is fail-safe (it reverts to the old behaviour on any error). It does NOT touch graduated autonomy or step-up authentication — turn those on yourself when you're ready."))) return;
        bulkBtn.disabled = true;
        try {
          const res = await this._hass.callWS({ type: "jarvis/enable_ready_shadows" });
          const n = ((res && res.summary && res.summary.enabled) || []).length;
          this._toast(n ? `✓ Enabled ${n} ready shadow${n === 1 ? '' : 's'}` : `All ready shadows already on`, "ok");
          await this._fetchEnforcement();
          this._fetchShadowEvidence();
        } catch (err) {
          this._toast(`✗ ${err?.message || err}`, "err");
          bulkBtn.disabled = false;
        }
      });
    }
    root.querySelectorAll(".gov-toggle").forEach(btn => {
      if (btn._govWired) return;
      btn._govWired = true;
      btn.addEventListener("click", async (e) => {
        const t = e.currentTarget;
        const key = t.getAttribute("data-gov-key");
        const cur = t.getAttribute("data-gov-enabled") === "1";
        const next = !cur;
        const cat = t.getAttribute("data-gov-cat");
        const name = t.getAttribute("data-gov-name") || key;
        if (!key || !this._hass) return;
        // Turning OFF a safety kill-switch, or turning ON an opt-in capability,
        // both change autonomous behaviour — confirm before either.
        if (cat === "safety" && next === false &&
            !window.confirm(this._t("Turn OFF the safety enforcement “{t}”?\n\nThis reverts that guard to observe-only (log-only) until you turn it back on. Only do this for debugging.", { t: this._t(name) }))) return;
        if (cat === "capability" && next === true &&
            !window.confirm(this._t("Enable “{t}”?\n\nThis makes the kernel authoritative for that capability.", { t: this._t(name) }))) return;
        t.disabled = true;
        try {
          await this._hass.callWS({ type: "jarvis/set_enforcement", key, enabled: next });
          this._toast(`✓ ${name} → ${next ? 'ON' : 'OFF'}`, "ok");
          await this._fetchEnforcement();
          this._fetchShadowEvidence();   // the mode label tracks the switch
        } catch (err) {
          this._toast(`✗ ${name} — ${err?.message || err}`, "err");
          t.disabled = false;
        }
      });
    });
  }

  // ── Governance tab: accrued evidence from the observe-only shadows ──────────
  // Fetches jarvis/get_shadow_evidence and renders the assertion-tier and
  // presence-follow tallies into #gov-evidence, so the record a flip above would
  // be earned against sits next to the switches. Read-only; safe to call often.
  async _fetchShadowEvidence() {
    const box = this.shadowRoot && this.shadowRoot.getElementById("gov-evidence");
    if (!box || !this._hass) return;
    try {
      const ev = await this._hass.callWS({ type: "jarvis/get_shadow_evidence" });
      box.innerHTML = this._renderShadowEvidence(ev || {});
    } catch (err) {
      box.innerHTML = `<div class="mem-sub">Couldn't load shadow evidence — ${this._esc(err?.message || String(err))}</div>`;
    }
  }

  _renderShadowEvidence(ev) {
    const esc = (x) => this._esc(String(x));
    const ago = (ts) => {
      if (!ts) return "";
      const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
      if (s < 60) return s + "s ago";
      if (s < 3600) return Math.floor(s / 60) + "m ago";
      if (s < 86400) return Math.floor(s / 3600) + "h ago";
      return Math.floor(s / 86400) + "d ago";
    };
    const top = (obj, fmt, n = 4) => {
      const ks = Object.keys(obj || {});
      return ks.length ? ks.slice(0, n).map(k => fmt(k, obj[k])).join(" · ") : "";
    };
    let html = `<div class="mem-sub" style="margin:16px 0 4px;font-weight:600;">Shadow evidence — what the observe-only guards have seen</div>`;
    html += `<div class="mem-sub" style="margin-bottom:6px;">Read-only. This is the record a later flip above would be earned against; it resets when Home Assistant restarts.</div>`;

    // "The house follows you" (presence-follow)
    const pf = ev.presence_follow || {};
    const pfState = pf.enforce ? "Enforcing — actuating"
      : (pf.enabled ? "Shadow — observing only" : "Off");
    let pfBody = `<div style="font-size:12px;opacity:.85;">${esc(pf.transitions || 0)} resident room-changes · ${esc(pf.media_follows || 0)} media follows · ${esc(pf.light_follows || 0)} light follows <span style="opacity:.6;">(${esc(pf.ticks || 0)} checks)</span></div>`;
    const byP = top(pf.by_person, (k, v) => `${esc(k)}: ${esc(v.media || 0)}m/${esc(v.light || 0)}l`);
    if (byP) pfBody += `<div style="font-size:12px;opacity:.8;margin-top:3px;">By person — ${byP}</div>`;
    const byR = top(pf.by_room, (k, v) => `${esc(k)}: ${esc(v.media || 0)}m/${esc(v.light || 0)}l`);
    if (byR) pfBody += `<div style="font-size:12px;opacity:.8;margin-top:3px;">By room — ${byR}</div>`;
    if (pf.last) {
      const L = pf.last;
      const det = L.kind === "light" ? `lights ×${esc(L.detail)}` : `media (${esc(L.detail)})`;
      pfBody += `<div style="font-size:12px;opacity:.7;margin-top:3px;">Last — ${esc(L.person)} → ${esc(L.to)} · ${det} · ${esc(L.mode)} · ${esc(ago(L.ts))}</div>`;
    }
    if (!pf.transitions && !pf.media_follows && !pf.light_follows) {
      pfBody += `<div style="font-size:12px;opacity:.6;margin-top:3px;">No follows recorded yet${pf.enabled === false ? " — shadow is off (needs person whereabouts + presence_follow)" : ""}.</div>`;
    }
    html += `<div style="padding:8px 0;border-bottom:1px solid rgba(255,255,255,.07);">
      <div style="font-weight:600;">The house follows you <span style="opacity:.6;font-size:11px;margin-left:6px;">${esc(pfState)}</span></div>
      ${pfBody}
    </div>`;

    // Assertion tier (SECURITY ⇒ authentication)
    const at = ev.assertion_tier;
    let atBody;
    if (at && (at.security_total || at.security_under_authentication)) {
      atBody = `<div style="font-size:12px;opacity:.85;">${esc(at.security_total || 0)} SECURITY actions by a recognised person · <b>${esc(at.security_under_authentication || 0)}</b> backed below authentication</div>`;
      const byCap = top(at.by_capability, (k, v) => `${esc(k)}: ${esc(v)}`);
      if (byCap) atBody += `<div style="font-size:12px;opacity:.8;margin-top:3px;">Would hold — ${byCap}</div>`;
      const byTier = top(at.by_tier, (k, v) => `${esc(k)}: ${esc(v)}`);
      if (byTier) atBody += `<div style="font-size:12px;opacity:.8;margin-top:3px;">By assertion tier — ${byTier}</div>`;
    } else {
      atBody = `<div style="font-size:12px;opacity:.6;">No SECURITY actions by a recognised person recorded yet.</div>`;
    }
    html += `<div style="padding:8px 0;">
      <div style="font-weight:600;">Assertion tier <span style="opacity:.6;font-size:11px;margin-left:6px;">SECURITY ⇒ authentication (observe-only)</span></div>
      ${atBody}
    </div>`;

    return html;
  }

  // ── Governance tab: step-up authentication (the AUTHENTICATION tier) ─────────
  // Set a PIN (household or per-person), authenticate a recognised resident, and
  // see who currently holds a live proof. Shadow-only: it feeds the assertion-tier
  // readout above and gates nothing yet. PINs are write-only — never read back.
  async _fetchStepUp() {
    const box = this.shadowRoot && this.shadowRoot.getElementById("gov-stepup");
    if (!box || !this._hass) return;
    try {
      const st = await this._hass.callWS({ type: "jarvis/step_up_status" });
      box.innerHTML = this._renderStepUp(st || {});
      this._wireStepUp(box);
    } catch (err) {
      box.innerHTML = `<div class="mem-sub">Couldn't load step-up status — ${this._esc(err?.message || String(err))}</div>`;
    }
  }

  _renderStepUp(st) {
    const esc = (x) => this._esc(String(x));
    const authed = st.authenticated || {};
    const who = Object.keys(authed);
    const authLine = who.length
      ? `Authenticated now — ${who.map(k => `${esc(k)} (${esc(authed[k])}s)`).join(" · ")}`
      : "No one is currently authenticated.";
    const inp = "flex:1;min-width:90px;padding:6px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(255,255,255,.04);color:inherit;";
    return `
      <div class="mem-sub" style="margin:16px 0 4px;font-weight:600;">Step-up authentication</div>
      <div class="mem-sub" style="margin-bottom:6px;">A deliberate PIN lifts a recognised resident to the <b>AUTHENTICATION</b> tier (feeds the assertion-tier evidence above). Shadow-only today — it gates nothing yet.</div>
      <div style="font-size:12px;opacity:.85;margin-bottom:8px;">PIN configured: <b>${st.configured ? "yes" : "no"}</b> · proof lasts ${esc(st.ttl || 0)}s · ${authLine}</div>
      <div style="display:flex;gap:6px;margin:6px 0;flex-wrap:wrap;align-items:center;">
        <input id="su-set-person" type="text" autocomplete="off" placeholder="person (blank = household)" style="${inp}">
        <input id="su-set-pin" type="password" inputmode="numeric" autocomplete="new-password" placeholder="new PIN (blank clears)" style="${inp}">
        <button id="su-set-btn" class="toggle-btn off no-knob" style="flex:0 0 auto;">Set PIN</button>
      </div>
      <div style="display:flex;gap:6px;margin:6px 0;flex-wrap:wrap;align-items:center;">
        <input id="su-auth-person" type="text" autocomplete="off" placeholder="person" style="${inp}">
        <input id="su-auth-pin" type="password" inputmode="numeric" autocomplete="off" placeholder="PIN" style="${inp}">
        <button id="su-auth-btn" class="toggle-btn on no-knob" style="flex:0 0 auto;">Authenticate</button>
      </div>`;
  }

  _stepUpReason(r) {
    return ({ bad_pin: "Wrong PIN", locked_out: "Locked out — too many tries",
      no_pin_set: "No PIN configured", no_person: "No person given" }[r]) || "Not authenticated";
  }

  _wireStepUp(root) {
    if (!root || !this._hass) return;
    const setBtn = root.querySelector("#su-set-btn");
    if (setBtn && !setBtn._wired) {
      setBtn._wired = true;
      setBtn.addEventListener("click", async () => {
        const person = (root.querySelector("#su-set-person")?.value || "").trim();
        const pin = root.querySelector("#su-set-pin")?.value || "";
        try {
          await this._hass.callWS({ type: "jarvis/step_up_set_pin", person, pin });
          this._toast(pin ? "✓ Step-up PIN set" : "✓ Step-up PIN cleared", "ok");
          const p = root.querySelector("#su-set-pin"); if (p) p.value = "";
          this._fetchStepUp();
        } catch (err) {
          this._toast(`✗ ${err?.message || err}`, "err");
        }
      });
    }
    const authBtn = root.querySelector("#su-auth-btn");
    if (authBtn && !authBtn._wired) {
      authBtn._wired = true;
      authBtn.addEventListener("click", async () => {
        const person = (root.querySelector("#su-auth-person")?.value || "").trim();
        const pin = root.querySelector("#su-auth-pin")?.value || "";
        if (!person) { this._toast("Enter who's authenticating", "err"); return; }
        try {
          const res = await this._hass.callWS({ type: "jarvis/step_up_authenticate", person, pin });
          if (res && res.ok) this._toast(`✓ ${person} authenticated`, "ok");
          else this._toast(`✗ ${this._stepUpReason(res && res.reason)}`, "err");
          const p = root.querySelector("#su-auth-pin"); if (p) p.value = "";
          this._fetchStepUp();
          this._fetchShadowEvidence();   // the assertion-tier readout may now show AUTHENTICATION
        } catch (err) {
          this._toast(`✗ ${err?.message || err}`, "err");
        }
      });
    }
  }

  _applianceTypes() {
    return ['washer', 'dryer', 'dishwasher', 'oven', 'microwave', 'appliance'];
  }

  _renderApplianceEntityOptions(selected) {
    const states = this._hass?.states || {};
    const cands = [];
    Object.keys(states).forEach(eid => {
      const s = states[eid];
      const dom = eid.split('.')[0];
      const dc = (s.attributes && s.attributes.device_class) || '';
      const unit = ((s.attributes && s.attributes.unit_of_measurement) || '').toLowerCase();
      const isPower = dc === 'power' || dc === 'energy' || unit === 'w' || unit === 'kw';
      const isStatus = (dom === 'binary_sensor' || dom === 'sensor') &&
        /(washer|dryer|dishwash|laundry|appliance|run_complete|cycle_complete|job_state|machine_state)/i.test(eid);
      if (isPower || isStatus) cands.push(eid);
    });
    cands.sort();
    if (selected && !cands.includes(selected)) cands.unshift(selected);
    return cands.map(eid => {
      const fn = (states[eid] && states[eid].attributes && states[eid].attributes.friendly_name) || eid;
      return `<option value="${this._esc(eid)}"${eid === selected ? ' selected' : ''}>${this._esc(fn)}</option>`;
    }).join('');
  }

  _applianceRow(a, learnedW) {
    const types = this._applianceTypes();
    const t = a.type || 'appliance';
    const learnedTxt = (learnedW && a.watts && Math.abs(learnedW - a.watts) > 5)
      ? `learned ~${Math.round(learnedW)}W` : '';
    return `<div class="appliance-row">
      <div class="ar-line1">
        <input class="appliance-name" type="text" placeholder="Name (e.g. Washer)" value="${this._esc(a.name || '')}"/>
        <button class="appliance-remove" title="Remove appliance" aria-label="Remove appliance">✕</button>
      </div>
      <div class="ar-line2">
        <select class="appliance-type">
          ${types.map(x => `<option value="${x}"${x === t ? ' selected' : ''}>${x}</option>`).join('')}
        </select>
        <select class="appliance-entity">
          <option value="">— no entity (use watts) —</option>
          ${this._renderApplianceEntityOptions(a.entity || '')}
        </select>
        <input class="appliance-watts" type="number" min="0" step="10" placeholder="watts" value="${a.watts || ''}"/>
      </div>
      ${learnedTxt ? `<div class="appliance-learned">${learnedTxt}</div>` : ''}
    </div>`;
  }

  _renderAppliances(d) {
    const prof = (d.config && d.config.appliance_profile) || [];
    const learned = {};
    (((d.config && d.config.appliances) || {}).profile || []).forEach(p => { learned[p.name] = p.learned_w; });
    if (!prof.length) {
      return `<div class="appliance-empty">No appliances declared yet — JARVIS falls back to generic power guesses until you add some.</div>`;
    }
    return prof.map(a => this._applianceRow(a, learned[a.name])).join('');
  }

  // Pick a replacement when the saved model is no longer offered by the provider.
  // Vision roles must stay multimodal, so only heal them to a vision-capable id;
  // any model works for text roles, so take the first.
  _pickHealModel(models, cfgKey) {
    if (/vision/.test(cfgKey || '')) {
      return models.find(m => /vision|vl|scout|maverick|llama-4|gpt-4o|multimodal|qwen3\.\d|gemini/i.test(m)) || null;
    }
    return models[0] || null;
  }

  // #726: render the Fast Chat status line + routing preview from the read-only
  // jarvis/fast_chat_status command (no I/O, no conversation content).
  async _loadFastChatStatus() {
    const el = this.shadowRoot && this.shadowRoot.querySelector("[data-fast-status]");
    if (!el || !this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/fast_chat_status" });
      const s = (res && res.status) || {};
      const preview = (res && res.preview) || [];
      const badge = { active: "ACTIVE", configured: "BYPASSED", inactive: "INACTIVE" }[s.state] || "—";
      const cls = { active: "ok", configured: "warn", inactive: "warn" }[s.state] || "";
      const rows = preview.map(p => {
        const label = p.label ? p.label : ("complexity " + p.complexity);
        const fast = p.lane === "fast";
        return `<span class="fc-prev-row"><span>${this._esc(label)}</span>` +
               `<b class="${fast ? "ok" : ""}">${fast ? "Fast model" : "Main Agent"}</b></span>`;
      }).join("");
      el.innerHTML =
        `<div class="fc-state"><span class="fc-badge ${cls}">${badge}</span>` +
        `<span class="fc-reason">${this._esc(s.reason || "")}</span></div>` +
        (preview.length
          ? `<div class="fc-preview"><div class="fc-prev-head">Routing preview (sample scores)</div>${rows}</div>`
          : "");
    } catch (e) {
      el.textContent = "Fast Chat status unavailable.";
    }
  }

  async _loadModelsFor(provider, selectEl) {
    if (!this._hass || !selectEl) return;
    const cur = selectEl.getAttribute('data-current') || '';
    try {
      const res = await this._hass.callWS({ type: 'jarvis/list_models', provider });
      const models = (res && res.models) || [];
      let opts = '';
      if (models.length) {
        // Self-heal: if the saved model isn't in the provider's live list anymore
        // (e.g. Groq rotated it out), switch to an available one and persist it —
        // so a stale/deprecated default can't silently break the connection.
        if (cur && !models.includes(cur)) {
          const cfgKey = selectEl.getAttribute('data-cfg-key');
          // #704: only cloud providers publish an authoritative, complete catalog,
          // so "saved model not in the live list" reliably means it was retired —
          // heal it. Custom / Ollama / other OpenAI-compatible local endpoints do
          // NOT: a llama.cpp server reports only its one loaded model, and a routing
          // proxy in front of several reports only one backend's list, so a model
          // the user deliberately set can be absent yet perfectly valid. Healing it
          // there silently overwrote the saved model on every settings-tab load.
          const authoritativeCatalog =
            ["groq", "openai", "gemini", "anthropic"].includes(provider);
          const heal = authoritativeCatalog ? this._pickHealModel(models, cfgKey) : null;
          if (heal && cfgKey) {
            this._saveConfig(cfgKey, heal);
            selectEl.setAttribute('data-current', heal);
            this._toast(`Model set to ${heal} \u2014 the previous one is no longer offered by ${provider}`, 'ok');
            opts += models.map(m =>
              `<option value="${this._esc(m)}"${m === heal ? ' selected' : ''}>${this._esc(m)}</option>`).join('');
          } else if (authoritativeCatalog) {
            // no suitable replacement (e.g. no multimodal model available) — keep
            // the current value but flag it so the user picks one.
            opts += `<option value="${this._esc(cur)}" selected>${this._esc(cur)} \u2014 unavailable, pick one</option>`;
            opts += models.map(m =>
              `<option value="${this._esc(m)}">${this._esc(m)}</option>`).join('');
          } else {
            // #704: custom / local endpoint — preserve the configured model exactly
            // (never overwrite it) and still list the endpoint's reported models so
            // switching stays one click.
            opts += `<option value="${this._esc(cur)}" selected>${this._esc(cur)}</option>`;
            opts += models.filter(m => m !== cur).map(m =>
              `<option value="${this._esc(m)}">${this._esc(m)}</option>`).join('');
          }
        } else {
          opts += models.map(m =>
            `<option value="${this._esc(m)}"${m === cur ? ' selected' : ''}>${this._esc(m)}</option>`).join('');
        }
      } else {
        const err = res && res.error ? ` — ${String(res.error).slice(0, 48)}` : '';
        opts += (cur ? `<option value="${this._esc(cur)}" selected>${this._esc(cur)}</option>` : '');
        opts += `<option value="" disabled>no models found${this._esc(err)}</option>`;
      }
      opts += `<option value="__custom__">✎ Custom…</option>`;
      selectEl.innerHTML = opts;
    } catch (_) {
      /* leave current options in place on error */
    }
  }

  _renderCameraOptions(d) {
    const cams = ((d.config && d.config.cameras) || []).filter(c => c.enabled !== false);
    if (!cams.length) return '<option value="">— no cameras —</option>';
    return cams.map(c =>
      `<option value="${this._esc(c.entity_id)}">${this._esc(c.name)}</option>`).join('');
  }

  _sparklineSvg(values, colorVar) {
    if (!values || values.length < 2) return '';
    const w = 44, h = 14, pad = 1;
    const min = Math.min(...values), max = Math.max(...values);
    const range = (max - min) || 1;
    const step = (w - pad * 2) / (values.length - 1);
    const pts = values.map((v, i) => {
      const x = pad + i * step;
      const y = h - pad - ((v - min) / range) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
      <polyline points="${pts}" fill="none" stroke="${colorVar}" stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round"/>
    </svg>`;
  }

  _evtIcon(tag) {
    const t = (tag || "").toUpperCase();
    const S = (p) => `<svg class="evt-icon" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;
    if (/MOTION|OBSERV|PRESENCE|OCCUP/.test(t)) return S('<circle cx="12" cy="13" r="2.5"/><path d="M6.5 13a5.5 5.5 0 0 1 11 0"/><path d="M3 13a9 9 0 0 1 18 0"/>');
    if (/DOOR|GARAGE|WINDOW|COVER|GATE/.test(t)) return S('<rect x="6" y="3" width="12" height="18" rx="1"/><circle cx="14.5" cy="12" r="1"/>');
    if (/ALARM|INTRU|SECUR|LOCK|BREACH/.test(t)) return S('<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/>');
    if (/PACKAGE|MAIL|DELIV|PARCEL/.test(t)) return S('<path d="M21 8l-9-5-9 5 9 5 9-5z"/><path d="M3 8v8l9 5 9-5V8"/>');
    if (/ENERGY|POWER|WATT|LOAD/.test(t)) return S('<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>');
    if (/WEATHER|HAZARD|QUAKE|STORM|FIRE|FLOOD/.test(t)) return S('<path d="M12 2v3"/><path d="M4.2 10a5 5 0 0 1 9.6-1.5A4 4 0 1 1 15 18H7a4.5 4.5 0 0 1-2.8-8z"/>');
    if (/CAMERA|DOORBELL|VISION|FACE/.test(t)) return S('<path d="M3 7h4l2-2h6l2 2h4v12H3z"/><circle cx="12" cy="13" r="3.5"/>');
    if (/BRIEF|MORNING|EVENING|AGENDA|CALENDAR/.test(t)) return S('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2"/>');
    if (/LEAVE|DEPART|TRAVEL|ROUTINE/.test(t)) return S('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>');
    return S('<circle cx="12" cy="12" r="2.5"/>');
  }

  _evtRowHtml(e) {
    return `
      <div class="evt ${this._esc(e.urgency || '')}">
        <div class="ts">${this._esc(e.ts || '')}</div>
        ${this._evtIcon(e.tag)}
        <div class="msg"><b>${this._esc(e.tag || '')}</b> · ${this._esc(e.msg || '')}</div>
      </div>`;
  }

  _activityFiltered() {
    const entries = (this._activityData && this._activityData.length > 0)
      ? this._activityData
      : [{ ts: "--:--", urgency: "low", tag: "SYSTEM", msg: "No activity yet. Enable announcements or observer to see events here." }];
    const q = (this._activitySearch || '').trim().toLowerCase();
    if (!q) return { rows: entries, total: entries.length };
    return {
      rows: entries.filter(e =>
        (e.msg || '').toLowerCase().includes(q) ||
        (e.tag || '').toLowerCase().includes(q)),
      total: entries.length,
    };
  }

  _updateActivityFeed() {
    // Rebuilds ONLY the feed rows + count — the search input keeps focus.
    const feed = this.shadowRoot?.getElementById('activity-feed');
    if (!feed) return;
    const { rows, total } = this._activityFiltered();
    const q = (this._activitySearch || '').trim();
    feed.innerHTML = rows.length
      ? rows.map(e => this._evtRowHtml(e)).join('')
      : `<div class="evt low"><div class="msg" style="grid-column:1/-1;">No events match "${this._esc(q)}".</div></div>`;
    const count = this.shadowRoot?.getElementById('activity-count');
    if (count) count.textContent = q ? `${rows.length} OF ${total}` : `LAST ${total}`;
  }

  _relTime(iso) {
    if (!iso) return '';
    const t = new Date(String(iso).replace(' ', 'T')).getTime();
    if (isNaN(t)) return '';
    const diffMin = Math.round((t - Date.now()) / 60000);
    const abs = Math.abs(diffMin);
    const unit = abs < 60 ? `${abs}m` : abs < 1440 ? `${Math.round(abs / 60)}h` : `${Math.round(abs / 1440)}d`;
    return diffMin >= 0 ? `in ${unit}` : `${unit} ago`;
  }

  _renderAreaDetail(d) {
    if (!this._expandedArea) return '';
    const a = (d.areasGrid || []).find(x => x.id === this._expandedArea);
    if (!a) return '';
    const spark = this._sparklines?.[a.id] || {};
    const tempSpark = spark.temp ? this._sparklineSvg(spark.temp, 'var(--cyan-dim)') : '';
    const humSpark = spark.humidity ? this._sparklineSvg(spark.humidity, 'var(--green)') : '';
    const hasLights = (a.lights_total || 0) > 0;
    const lit = hasLights && (a.lights_on || 0) > 0;
    const ctlOn = (this._liveData && this._liveData.config && this._liveData.config.light_control_enabled) !== false;
    const caps = a.caps || [];
    return `
      <div class="area-detail-overlay" id="area-detail-overlay">
        <div class="area-detail-card">
          <div class="area-detail-head">
            <span class="area-detail-title">${this._esc(a.name)}</span>
            <span class="area-detail-status ${a.active ? 'active' : ''}">${a.active ? '◉ OCCUPIED' : '○ VACANT'}</span>
            <button class="area-detail-close" aria-label="Close">✕</button>
          </div>
          <div class="area-detail-grid">
            ${a.temp ? `<div class="area-detail-stat">
              <div class="ads-label">Temperature</div>
              <div class="ads-value">${this._esc(a.temp)}</div>
              <div class="ads-spark">${tempSpark}</div>
            </div>` : ''}
            ${a.humidity ? `<div class="area-detail-stat">
              <div class="ads-label">Humidity</div>
              <div class="ads-value">${this._esc(a.humidity)}</div>
              <div class="ads-spark">${humSpark}</div>
            </div>` : ''}
          </div>
          <div class="area-detail-meta">
            ${hasLights ? `<div class="adm-row"><span>Lights</span>
              <button class="area-light adl ${lit ? 'on' : ''} ${ctlOn ? '' : 'static'}" data-light-area="${this._esc(a.id)}" data-area-name="${this._esc(a.name)}">
                <span class="al-dot"></span>${a.lights_on}/${a.lights_total} ${lit ? 'ON' : 'OFF'}
              </button></div>` : ''}
            ${a.last_motion ? `<div class="adm-row"><span>Last motion</span><span>${this._esc(a.last_motion)}</span></div>` : ''}
            <div class="adm-row"><span>Capabilities</span><span>${caps.length ? caps.map(c => this._esc(c)).join(', ') : '—'}</span></div>
          </div>
        </div>
      </div>`;
  }

  _renderGoals(d) {
    const goals = d.goals || [];
    const STATUS_LABEL = { active: 'ACTIVE', done: 'DONE', failed: 'FAILED', cancelled: 'CANCELLED' };
    const rows = goals.map(g => {
      const pct = g.steps_total ? Math.round((g.steps_done / g.steps_total) * 100) : 0;
      const isActive = g.status === 'active';
      const when = isActive
        ? (g.deadline_ts
            ? `deadline ${this._relTime(g.deadline_ts)}`
            : `next check ${this._relTime(g.next_check_ts)}`)
        : this._esc(g.last_result || '');
      return `<div class="goal goal-${g.status}" data-goal-id="${g.id}">
        <div class="goal-top">
          <span class="goal-status-badge">${STATUS_LABEL[g.status] || g.status.toUpperCase()}</span>
          <span class="goal-title">${this._esc(g.title)}</span>
          ${isActive
            ? `<button class="goal-cancel" title="Cancel this goal">✕</button>`
            : `<button class="goal-delete" title="Delete this goal">🗑</button>`}
        </div>
        <div class="goal-outcome">${this._esc(g.outcome)}</div>
        ${g.steps_total ? `
        <div class="goal-meta">
          <span class="goal-steps-bar"><i style="width:${pct}%"></i></span>
          <span class="goal-steps-pct">${g.steps_done}/${g.steps_total} steps</span>
        </div>` : ''}
        ${when ? `<div class="goal-when">${when}</div>` : ''}
      </div>`;
    }).join('');
    const activeCount = goals.filter(g => g.status === 'active').length;
    return `
      <div class="panel">
        <div class="head">
          <span>Goals</span>
          <span class="side">${activeCount} ACTIVE</span>
        </div>
        <div class="goal-new">
          <input class="goal-new-input" type="text" placeholder="Give JARVIS a goal to work toward…" maxlength="240" />
          <button class="goal-new-btn" title="Add goal">+ ADD</button>
        </div>
        <div class="goal-list">${rows || '<div class="goal-empty">No goals yet. Add one above, or ask JARVIS to set one.</div>'}</div>
      </div>`;
  }

  _renderComposer() {
    // Natural-language automation composer: describe → draft (validated, not
    // installed) → review → install. Reuses the same validation the chat
    // create_automation path uses; nothing is written until you click Install.
    return `
      <div class="meta sug-wrap sug-composer">
        <div class="sug-header">
          <span class="sug-header-title">CREATE AN AUTOMATION</span>
        </div>
        <div class="composer-sub">Describe it in plain English — JARVIS drafts it
          against your real devices for you to review before anything is installed.</div>
        <textarea id="composer-input" class="composer-input" rows="2"
          placeholder="e.g. turn on the porch light at sunset and off at 11pm"></textarea>
        <div class="composer-actions">
          <button id="composer-draft" class="sug-btn composer-draft">✎ Draft automation</button>
        </div>
        <div id="composer-result" class="composer-result" hidden>
          <div id="composer-msg" class="composer-msg"></div>
          <pre id="composer-yaml" class="sug-yaml" hidden></pre>
          <div class="composer-actions">
            <button id="composer-install" class="sug-btn sug-approve" hidden>✓ Install</button>
            <button id="composer-discard" class="sug-btn sug-dismiss">✕ Discard</button>
          </div>
        </div>
      </div>`;
  }

  _renderSuggestions(d) {
    const sugs = d.suggestions || [];
    const composer = this._renderComposer();
    const TYPE_LABEL = {
      time_routine: 'DAILY ROUTINE', sequence: 'ACTION SEQUENCE',
      repeated_command: 'REPEATED COMMAND', temp_pref: 'TEMPERATURE',
      presence: 'PRESENCE', numeric_trigger: 'SENSOR THRESHOLD',
    };
    if (!sugs.length) {
      return composer + `
        <div class="meta sug-wrap sug-empty">
          <div class="sug-header">
            <span class="sug-header-title">WHAT JARVIS HAS LEARNED</span>
          </div>
          <div class="sug-empty-body">
            <div class="sug-empty-icon">◇</div>
            <div class="sug-empty-title">No suggestions right now</div>
            <div class="sug-empty-sub">JARVIS proposes automations as it notices
              routines repeat — a light you turn on each evening, a scene after a
              button press, the heat when it's cold. As patterns build up, they'll
              appear here for you to review and approve. Nothing is ever created
              without your say-so.</div>
          </div>
        </div>`;
    }
    const rows = sugs.map(s => {
      const pct = Math.round((s.confidence || 0) * 100);
      const conf = pct >= 80 ? 'sug-hi' : pct >= 55 ? 'sug-mid' : 'sug-lo';
      const label = TYPE_LABEL[s.pattern_type] || 'LEARNED PATTERN';
      const evidence = (s.evidence || []).map(e =>
        `<li>${this._esc(e)}</li>`).join('');
      const entities = (s.entities || []).length
        ? `<div class="sug-ents">${(s.entities || []).map(e =>
            `<span class="sug-ent">${this._esc(e)}</span>`).join('')}</div>`
        : '';
      return `<div class="sug" data-sug-id="${s.id}">
        <div class="sug-head">
          <span class="sug-type sug-type-${this._esc(s.pattern_type || 'x')}">${label}</span>
          <span class="sug-pct-txt ${conf}">${pct}% <span>confident</span></span>
        </div>
        ${s.why_headline ? `<div class="sug-why">${this._esc(s.why_headline)}</div>` : ''}
        <div class="sug-desc">${this._esc(s.description)}</div>
        ${evidence ? `<div class="sug-ev-label">What JARVIS observed</div>
          <ul class="sug-ev">${evidence}</ul>` : ''}
        ${entities}
        <div class="sug-conf-row">
          <span class="sug-conf ${conf}"><i style="width:${pct}%"></i></span>
          <span class="sug-seen"><span>seen</span> ${s.count || '?'}× <span>in 30 days</span></span>
        </div>
        <div class="sug-actions">
          <button class="sug-btn sug-approve">✓ Create automation</button>
          <button class="sug-btn sug-dismiss">✕ Dismiss</button>
          <button class="sug-btn sug-yaml-btn">⌄ See the automation</button>
        </div>
        <pre class="sug-yaml" hidden>${this._esc(s.yaml || '')}</pre>
      </div>`;
    }).join('');
    return composer + `
      <div class="meta sug-wrap" style="margin-top:8px;border-top:1px solid var(--line);padding-top:10px;">
        <div class="sug-header">
          <span class="sug-header-title">WHAT JARVIS HAS LEARNED</span>
          <span class="sug-header-sub">${sugs.length} <span>${sugs.length === 1 ? 'suggestion to review' : 'suggestions to review'}</span></span>
        </div>
        <div class="sug-list">${rows}</div>
      </div>`;
  }

  _renderDoorbellTraining(d) {
    const t = d.doorbell_training || {};
    const stats = t.stats || {};
    const events = t.recent || [];
    const total = stats.total || 0;
    const notable = stats.notable || 0;
    const bySource = stats.by_source || {};
    const srcLine = Object.keys(bySource).length
      ? Object.entries(bySource).map(([k, v]) => `${k} ${v}`).join(' · ')
      : 'none yet';
    const rows = events.length
      ? events.slice().reverse().map(e => this._dbTrainRow(e)).join('')
      : `<div class="dbt-empty">No analysed doorbell events yet. Run a backlog scan, or wait for the next doorbell press.</div>`;
    return `
      <div class="dbt-controls">
        <button class="btn dbt-scan">Scan backlog</button>
        <input class="dbt-limit" type="number" min="1" max="500" value="40" title="Max events to analyse"/>
        <span class="dbt-stat">${total} analysed · ${notable} notable · ${srcLine}</span>
      </div>
      <div class="dbt-list">${rows}</div>
    `;
  }

  _dbTrainRow(e) {
    const ts = String(e.ts || '').replace('T', ' ').replace('Z', '').slice(5, 16);
    const src = String(e.image_source || '?');
    const srcCls = src.replace(/[^a-z]/gi, '').toLowerCase();
    const cat = e.category || '';
    const desc = this._esc(e.summary || e.analysis || '');
    return `<div class="dbt-row${e.notable ? ' dbt-notable' : ''}">
      <span class="dbt-ts">${this._esc(ts)}</span>
      <span class="dbt-src dbt-src-${srcCls}">${this._esc(src)}</span>
      ${cat ? `<span class="dbt-cat">${this._esc(cat)}</span>` : ''}
      <span class="dbt-desc">${desc}</span>
    </div>`;
  }

  // Text messages through the Google Voice integration (sms_link.py). Both
  // switches ship off. JARVIS only ever texts the numbers typed here: the
  // owner's number, plus extra approved numbers that may text JARVIS. Texted
  // questions are answered read-only (nothing in the home changes by text).
  _smsRows(cfg) {
    const out = !!(cfg && cfg.sms_owner_enabled);
    const inb = !!(cfg && cfg.sms_inbound_enabled);
    const own = (cfg && cfg.sms_owner_number) || '';
    let extra = (cfg && cfg.sms_allowed_numbers) || '';
    if (Array.isArray(extra)) extra = extra.join(', ');
    const ready = !!(cfg && cfg.sms_transport_ready);
    return `
          <div class="toggle-row">
            <span class="toggle-label">Text me (Google Voice)</span>
            <span class="toggle-desc">${ready ? 'Also text alerts and reminders to my phone number below' : 'Needs the Google Voice integration installed and signed in'}</span>
            <button class="toggle-btn ${out ? 'on' : 'off'}" data-cfg-key="sms_owner_enabled" data-cfg-val="${out ? 'false' : 'true'}">${out ? 'ON' : 'OFF'}</button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">My phone number</span>
            <span class="toggle-desc">Where JARVIS texts you, e.g. +15551234567</span>
            <input class="cfg-field cfg-text" type="text" data-cfg-key="sms_owner_number"
              value="${this._esc(own)}" placeholder="+15551234567"/>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Answer my texts</span>
            <span class="toggle-desc">Reply to texts from my number and the approved numbers below. Answers only: nothing in the home changes by text. Checked about once a minute.</span>
            <button class="toggle-btn ${inb ? 'on' : 'off'}" data-cfg-key="sms_inbound_enabled" data-cfg-val="${inb ? 'false' : 'true'}">${inb ? 'ON' : 'OFF'}</button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Other approved numbers</span>
            <span class="toggle-desc">Comma-separated. Only these and my number get replies.</span>
            <input class="cfg-field cfg-text" type="text" data-cfg-key="sms_allowed_numbers" data-cfg-parse="csv"
              value="${this._esc(extra)}" placeholder="+15559876543"/>
          </div>`;
  }

  // Place phone calls over SIP (sip_call.py). Off by default. JARVIS calls
  // through whatever HA service you point it at (sip_call_service); it only
  // dials a saved contact, your own number, or a number you confirm on the turn.
  // The SIP password is write-only: it is stored in secrets.yaml as
  // jarvis_sip_password and only ever shown back as "set ✓".
  _sipRows(cfg) {
    const on = !!(cfg && cfg.sip_enabled);
    const svc = (cfg && cfg.sip_call_service) || '';
    const server = (cfg && cfg.sip_server) || '';
    const user = (cfg && cfg.sip_username) || '';
    const from = (cfg && cfg.sip_from) || '';
    const ready = !!(cfg && cfg.sip_transport_ready);
    const pwSet = !!(cfg && cfg.sip_password_set);
    const voiceOn = !!(cfg && cfg.sip_call_send_voice);
    const contacts = (cfg && cfg.sip_contacts) || {};
    return `
          <div class="toggle-row">
            <span class="toggle-label">Place calls (SIP)</span>
            <span class="toggle-desc">${svc ? (ready ? 'Let JARVIS ring a saved contact or a number you confirm' : 'The call service below isn\u2019t available right now') : 'Set a call service below, then turn this on'}</span>
            <button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="sip_enabled" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Call service</span>
            <span class="toggle-desc">The HA service that places a call, as domain.service (e.g. voip.call or script.place_call). Pick one from the menu or type your own. It should accept a <code>number</code> field.</span>
            <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_call_service" list="jx-dl-sip-service" autocomplete="off"
              value="${this._esc(svc)}" placeholder="domain.service"/>${this._serviceDatalist('jx-dl-sip-service')}
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Call payload fields</span>
            <span class="toggle-desc">Field names JARVIS sends to the call service, so it matches your gateway's convention or any SIP server. Pick a common name from the menu or type your own. Defaults in the boxes.</span>
            <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_call_number_field" list="jx-dl-sip-number" autocomplete="off" style="max-width:120px;"
                value="${this._esc((cfg && cfg.sip_call_number_field) || '')}" placeholder="number"/>${this._fieldNameDatalist('jx-dl-sip-number', ['number', 'to', 'target', 'phone', 'destination', 'called_number'])}
              <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_call_message_field" list="jx-dl-sip-message" autocomplete="off" style="max-width:120px;"
                value="${this._esc((cfg && cfg.sip_call_message_field) || '')}" placeholder="message"/>${this._fieldNameDatalist('jx-dl-sip-message', ['message', 'text', 'body', 'tts'])}
              <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_call_caller_id_field" list="jx-dl-sip-callerid" autocomplete="off" style="max-width:120px;"
                value="${this._esc((cfg && cfg.sip_call_caller_id_field) || '')}" placeholder="caller_id"/>${this._fieldNameDatalist('jx-dl-sip-callerid', ['caller_id', 'from', 'from_number', 'callerid'])}
            </span>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Extra call fields</span>
            <span class="toggle-desc">Fixed fields merged into every call (e.g. a trunk or from-extension your service needs).</span>
            ${this._renderKvMap('sip_call_extra', (cfg && cfg.sip_call_extra) || {}, { keyType: 'text', valType: 'text', addLabel: '+ Field', empty: 'None \u2014 just number, message and caller ID.' })}
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Speak calls in JARVIS's voice</span>
            <span class="toggle-desc">Send JARVIS's own voice with each call so it doesn't sound like the engine's default. On by default for Google Voice (which accepts it); off for other call services. A rejected voice is retried once without it, so a call isn't lost. Turn it off here to use the engine's default voice.</span>
            <button class="toggle-btn ${voiceOn ? 'on' : 'off'}" data-cfg-key="sip_call_send_voice" data-cfg-val="${voiceOn ? 'false' : 'true'}">${voiceOn ? 'ON' : 'OFF'}</button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Voice payload fields</span>
            <span class="toggle-desc">Field names for the TTS engine, voice ID and language, when the voice is sent. Pick a common name from the menu or type your own. Defaults in the boxes match Google Voice's place_call.</span>
            <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_call_tts_entity_field" list="jx-dl-sip-tts" autocomplete="off" style="max-width:120px;"
                value="${this._esc((cfg && cfg.sip_call_tts_entity_field) || '')}" placeholder="tts_entity"/>${this._fieldNameDatalist('jx-dl-sip-tts', ['tts_entity', 'entity_id', 'engine', 'tts'])}
              <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_call_voice_field" list="jx-dl-sip-voice" autocomplete="off" style="max-width:120px;"
                value="${this._esc((cfg && cfg.sip_call_voice_field) || '')}" placeholder="voice"/>${this._fieldNameDatalist('jx-dl-sip-voice', ['voice', 'voice_id', 'voice_name'])}
              <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_call_language_field" list="jx-dl-sip-language" autocomplete="off" style="max-width:120px;"
                value="${this._esc((cfg && cfg.sip_call_language_field) || '')}" placeholder="language"/>${this._fieldNameDatalist('jx-dl-sip-language', ['language', 'lang', 'language_code', 'locale'])}
            </span>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Caller ID</span>
            <span class="toggle-desc">Optional from-number shown to the person you call, e.g. +15551234567</span>
            <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_from"
              value="${this._esc(from)}" placeholder="+15551234567"/>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">SIP server</span>
            <span class="toggle-desc">Optional registrar/host for your SIP account (informational)</span>
            <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_server"
              value="${this._esc(server)}" placeholder="sip.example.com"/>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">SIP username</span>
            <span class="toggle-desc">Optional SIP account username</span>
            <input class="cfg-field cfg-text" type="text" data-cfg-key="sip_username"
              value="${this._esc(user)}" placeholder="username"/>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">SIP password</span>
            <span class="toggle-desc">${pwSet ? 'Stored (set \u2713). Enter a new value to replace it, or Clear to remove it. Never shown back. Reference it in your config as !secret jarvis_sip_password.' : 'Stored write-only in secrets.yaml as jarvis_sip_password. Reference it in your config as !secret jarvis_sip_password.'}</span>
            <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <input id="sip-pw" type="password" autocomplete="off" placeholder="${pwSet ? '•••••• (set)' : 'SIP password'}" class="cfg-field cfg-text"/>
              <button id="sip-pw-save" class="toggle-btn on no-knob" style="flex:0 0 auto;">Save</button>
              <button id="sip-pw-clear" class="toggle-btn off no-knob" style="flex:0 0 auto;">Clear</button>
            </span>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">SIP contacts</span>
            <span class="toggle-desc">Name a contact \u2192 their number. JARVIS may call these directly ("call Mum"); any other number must be confirmed. Only what you enter here is callable.</span>
            ${this._renderKvMap('sip_contacts', contacts, { keyType: 'text', valType: 'text', addLabel: '+ Contact', empty: 'None \u2014 no saved contacts.' })}
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Check calling</span>
            <span class="toggle-desc">Run the Google Voice calling-readiness probe (places no call).</span>
            <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <button id="sip-probe-btn" class="toggle-btn on no-knob" style="flex:0 0 auto;">Check calling</button>
              <span id="sip-probe-result" class="toggle-desc"></span>
            </span>
          </div>`;
  }

  _wireSip(root) {
    if (!root || !this._hass) return;
    const saveBtn = root.querySelector("#sip-pw-save");
    const clearBtn = root.querySelector("#sip-pw-clear");
    const setSecret = async (value) => {
      try {
        const res = await this._hass.callWS({ type: "jarvis/set_sip_secret", value });
        this._toast(res && res.set ? "✓ SIP password set" : "✓ SIP password cleared", "ok");
        const p = root.querySelector("#sip-pw"); if (p) p.value = "";
        this._fetchLiveData && this._fetchLiveData();
      } catch (err) {
        this._toast(`✗ ${err?.message || err}`, "err");
      }
    };
    if (saveBtn && !saveBtn._wired) {
      saveBtn._wired = true;
      saveBtn.addEventListener("click", () => {
        const v = root.querySelector("#sip-pw")?.value || "";
        if (!v) { this._toast("Enter a password to save", "err"); return; }
        setSecret(v);
      });
    }
    if (clearBtn && !clearBtn._wired) {
      clearBtn._wired = true;
      clearBtn.addEventListener("click", () => setSecret(""));
    }
    const probeBtn = root.querySelector("#sip-probe-btn");
    if (probeBtn && !probeBtn._wired) {
      probeBtn._wired = true;
      probeBtn.addEventListener("click", async () => {
        const out = root.querySelector("#sip-probe-result");
        if (out) out.textContent = "Checking…";
        try {
          const res = await this._hass.callWS({ type: "jarvis/sip_probe" });
          if (out) out.textContent = res && res.available
            ? (res.detail || "calling is available")
            : (res && res.detail) || "no calling service installed";
        } catch (err) {
          if (out) out.textContent = `✗ ${err?.message || err}`;
        }
      });
    }
  }

  _renderNotifyOptions(d) {
    const svcs = d.config?.notify_services_available || [];
    const current = d.config?.notify_service || '';
    let html = '<option value="">— none —</option>';
    for (const svc of svcs) {
      const sel = svc === current ? ' selected' : '';
      const label = svc.replace('notify.', '');
      html += '<option value="' + svc + '"' + sel + '>' + label + '</option>';
    }
    return html;
  }

  _renderSentinelRules(d) {
    const rules = d.config?.sentinel_rules || [];
    const disabled = d.config?.disabled_sentinel_rules || [];
    let html = '';
    for (const r of rules) {
      const isOff = disabled.includes(r.id);
      const cls = isOff ? 'off' : 'on';
      const label = isOff ? 'OFF' : 'ON';
      const name = r.id.replace(/_/g, ' ');
      const desc = (r.desc || '').slice(0, 60);
      html += '<div class="rule-row">'
        + '<span class="rule-name">' + name + '</span>'
        + '<span class="rule-desc">' + desc + '</span>'
        + '<button class="toggle-btn ' + cls + ' rule-toggle" data-rule-id="' + r.id + '">' + label + '</button>'
        + '</div>';
    }
    return html;
  }

  _renderSatellitePairings(d) {
    const satellites = d.config?.satellites || [];
    const castDevs = d.config?.cast_devices || [];
    const pairings = d.config?.satellite_pairings || {};
    if (!satellites.length) return '<div class="toggle-desc" style="padding:10px">No satellites found</div>';
    let html = '';
    for (const sat of satellites) {
      const paired = pairings[sat.entity_id] || '';
      const label = sat.area ? (sat.area) : sat.name;
      html += '<div class="pairing-row">'
        + '<span class="pairing-label">' + label + '</span>'
        + '<select class="notify-select sat-pair-select" data-sat-id="' + sat.entity_id + '">'
        + '<option value="">— none —</option>';
      for (const cd of castDevs) {
        const sel = cd.entity_id === paired ? ' selected' : '';
        html += '<option value="' + cd.entity_id + '"' + sel + '>' + cd.name + '</option>';
      }
      html += '</select></div>';
    }
    return html;
  }

  // Announcement speakers: a dropdown of ALL media_player entities + removable
  // chips, saved as the existing `announcement_speakers` JSON list — no fixed
  // limit, any media_player (Cast, Sonos, …), not just Cast devices (#528). The
  // same round-trip as arrival-greeting doors (#60).
  _annSpeakersList() {
    let ds = (this._data().config && this._data().config.announcement_speakers) || [];
    if (!Array.isArray(ds)) { try { ds = JSON.parse(ds) || []; } catch (_) { ds = []; } }
    return ds;
  }
  async _annSpeakersSave(ds) {
    await this._saveConfig('announcement_speakers', JSON.stringify(ds));
    if (this._liveData && this._liveData.config) this._liveData.config.announcement_speakers = ds;
    await this._fetchAndRender();
  }
  _annSpeakerChips() {
    const ds = this._annSpeakersList();
    return ds.length
      ? ds.map((e, i) => `<span class="pl-chip">${this._esc(this._entName(e))}<button class="ann-speaker-del" data-i="${i}" title="Remove">×</button></span>`).join('')
      : '<span class="pl-empty">No announcement speakers selected — proactive announcements fall back to the broadcast group, if set.</span>';
  }
  _renderAnnouncementSpeakers(d) {
    return ''
      + '<div class="greet-doors-field" style="flex:1;min-width:0;padding:10px;">'
      +   '<div class="pl-add">'
      +     '<select class="op-field pl-input" id="ann-speaker-select">' + this._mediaPlayerOptions('') + '</select>'
      +     '<button class="ctrl" id="ann-speaker-add">+ Add</button>'
      +   '</div>'
      +   '<div class="pl-chips" id="ann-speaker-chips">' + this._annSpeakerChips() + '</div>'
      + '</div>';
  }

  // ─── Floor plan: data-driven with config editor ────────────────────────

  _defaultFloorPlan() {
    return {
      "1f": {
        label: "1st Floor", viewBox: "0 0 320 150",
        rooms: [
          {name:"Garage",x:5,y:5,w:100,h:88,type:"room"},
          {name:"Kitchen",x:115,y:5,w:65,h:40,type:"room"},
          {name:"Bath",x:185,y:5,w:28,h:22,type:"bath"},
          {name:"Guest Room",x:218,y:5,w:95,h:40,type:"room"},
          {name:"Dining Room",x:115,y:50,w:65,h:38,type:"room"},
          {name:"Stairs",x:185,y:32,w:28,h:32,type:"stairs"},
          {name:"Living Room",x:218,y:50,w:95,h:38,type:"room"},
          {name:"Downstairs Hallway",x:115,y:93,w:198,h:20,type:"room"},
          {name:"Front Door",x:185,y:117,w:50,h:12,type:"door"},
        ],
      },
      "2f": {
        label: "2nd Floor", viewBox: "0 0 320 140",
        rooms: [
          {name:"Eliana's Room",x:50,y:25,w:95,h:80,type:"room"},
          {name:"Bath",x:150,y:25,w:30,h:40,type:"bath"},
          {name:"Master Bedroom",x:185,y:25,w:85,h:80,type:"room"},
          {name:"Upstairs Hallway",x:150,y:70,w:30,h:35,type:"room"},
          {name:"Stairs",x:150,y:108,w:25,h:20,type:"stairs"},
        ],
      },
      "bsmt": {
        label: "Basement", viewBox: "0 0 320 130",
        rooms: [
          {name:"Basement",x:50,y:10,w:220,h:90,type:"room"},
          {name:"Stairs",x:120,y:20,w:28,h:35,type:"stairs"},
        ],
        labels: [
          {text:"SUMP PUMP",x:95,y:55},{text:"DEHUMIDIFIER",x:95,y:75},
          {text:"HOME ENERGY",x:235,y:55},{text:"WASHER",x:235,y:75},
        ],
      },
    };
  }

  _getFloorPlan() {
    // Dashboard view: always reads from saved config (NOT _editingPlan)
    const d = this._data();
    try {
      const raw = d.config?.floor_plan_rooms;
      if (raw) {
        const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
        if (parsed && typeof parsed === 'object' && Object.keys(parsed).length) {
          return parsed;
        }
      }
    } catch (_) {}
    return this._defaultFloorPlan();
  }

  // Placed openings (windows/doors) — v7.94.0. Parallel to the room plan.
  _getFloorElements() {
    const raw = this._data().config?.floor_plan_elements;
    let el = {};
    try { el = typeof raw === 'string' ? (raw ? JSON.parse(raw) : {}) : (raw || {}); } catch (_) { el = {}; }
    return el || {};
  }
  _getEditingElements() {
    if (this._editingElements) return this._editingElements;
    this._editingElements = JSON.parse(JSON.stringify(this._getFloorElements()));
    return this._editingElements;
  }
  _elemsFor(floor) {
    const el = this._getEditingElements();
    if (!Array.isArray(el[floor])) el[floor] = [];
    return el[floor];
  }
  _getFloorCameras() {
    const raw = this._data().config?.floor_plan_cameras;
    let c = {};
    try { c = typeof raw === 'string' ? (raw ? JSON.parse(raw) : {}) : (raw || {}); } catch (_) { c = {}; }
    return c || {};
  }
  _getEditingCameras() {
    if (this._editingCameras) return this._editingCameras;
    this._editingCameras = JSON.parse(JSON.stringify(this._getFloorCameras()));
    return this._editingCameras;
  }
  _camsFor(floor) {
    const c = this._getEditingCameras();
    if (!Array.isArray(c[floor])) c[floor] = [];
    return c[floor];
  }
  _getFloorEntities() {
    const raw = this._data().config?.floor_plan_entities;
    let e = {};
    try { e = typeof raw === 'string' ? (raw ? JSON.parse(raw) : {}) : (raw || {}); } catch (_) { e = {}; }
    return e || {};
  }
  _getEditingEntities() {
    if (this._editingEntities) return this._editingEntities;
    this._editingEntities = JSON.parse(JSON.stringify(this._getFloorEntities()));
    return this._editingEntities;
  }
  _entsFor(floor) {
    const e = this._getEditingEntities();
    if (!Array.isArray(e[floor])) e[floor] = [];
    return e[floor];
  }
  _entMarkerStyle(eid) {
    // Live-state pin styling: colour + short value from the entity's current state.
    const st = this._hass && this._hass.states ? this._hass.states[eid] : null;
    const dom = (eid.split('.')[0] || '');
    const dim = '#567685';
    if (!st) return { color: dim, name: (eid.split('.')[1] || eid), val: '—' };
    const s = st.state, dc = (st.attributes && st.attributes.device_class) || '';
    const name = (st.attributes && st.attributes.friendly_name) || eid;
    let color = dim, val = s;
    const offish = ['off', 'unavailable', 'unknown', 'idle', 'standby', 'none'];
    if (dom === 'sensor') {
      const u = (st.attributes && st.attributes.unit_of_measurement) || '';
      val = (s === 'unknown' || s === 'unavailable') ? '—' : (s + u);
      color = '#00cfe8';
    } else if (dom === 'binary_sensor') {
      const on = s === 'on';
      if (['door', 'window', 'garage_door', 'opening'].indexOf(dc) >= 0) { color = on ? '#ff9d2e' : dim; val = on ? 'OPEN' : 'SHUT'; }
      else if (['motion', 'occupancy', 'presence'].indexOf(dc) >= 0) { color = on ? '#00f2fe' : dim; val = on ? 'DET' : '—'; }
      else { color = on ? '#00f2fe' : dim; val = on ? 'ON' : 'OFF'; }
    } else if (dom === 'lock') { const locked = s === 'locked'; color = locked ? dim : '#ff5a5a'; val = locked ? 'LOCK' : 'OPEN'; }
    else if (dom === 'cover') { const open = s === 'open' || s === 'opening'; color = open ? '#ff9d2e' : dim; val = open ? 'OPEN' : 'SHUT'; }
    else if (dom === 'person' || dom === 'device_tracker') { const home = s === 'home'; color = home ? '#00f2fe' : dim; val = home ? 'HOME' : 'AWAY'; }
    else if (dom === 'climate') { color = '#00cfe8'; const t = st.attributes && st.attributes.current_temperature; val = (t != null) ? (t + '\u00b0') : s; }
    else { const on = offish.indexOf(s) < 0; color = on ? '#00f2fe' : dim; val = on ? 'ON' : 'OFF'; }
    return { color, name, val };
  }
  _getProperty() {
    const raw = this._data().config?.floor_plan_property;
    let p = null;
    try { p = typeof raw === 'string' ? (raw ? JSON.parse(raw) : null) : (raw || null); } catch (_) { p = null; }
    return (p && Array.isArray(p.points)) ? p.points : [];
  }
  _propertyPts() {
    if (!this._editingProperty) this._editingProperty = JSON.parse(JSON.stringify(this._getProperty()));
    return this._editingProperty;
  }
  _setProperty(pts) { this._editingProperty = pts; }
  _propPathD(pts) { return pts.map((p, k) => (k ? 'L' : 'M') + p[0] + ' ' + p[1]).join(' ') + ' Z'; }
  _floorBelow(floor) { return ({ 'attic': '2f', '2f': '1f', '1f': 'bsmt' })[floor] || null; }

  // ---------- opening anchors: a window/door sits on a wall EDGE ----------
  // An opening anchors to an edge of a room's polygon — or, with no room
  // picked, to the whole-house footprint rectangle (legacy behaviour). `edge`
  // = index into the anchor's corner list, `pos` = 0..1 along it. `wall` stays
  // stored as a derived front/back/left/right hint for consumers that only
  // know cardinals (the 3D model). Works for L-shaped rooms and detached
  // buildings: any enclosed room's edge is a valid anchor.
  _footprintPts(rooms) {
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9, any = false;
    (rooms || []).forEach(r => {
      if (r.type === 'outdoor') return;
      any = true;
      this._zonePoints(r).forEach(p => { x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]); });
    });
    return any ? [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] : null;
  }
  _anchorPts(rooms, e) {
    if (e && e.room) {
      const rr = (rooms || []).filter(r => r.type !== 'outdoor' && r.name.toLowerCase() === (e.room || '').toLowerCase())[0];
      if (rr) return this._zonePoints(rr);
    }
    return this._footprintPts(rooms);
  }
  _polyWinding(pts) {   // >0 for the _zonePoints corner order → outward = right of edge dir
    let a = 0;
    for (let i = 0; i < pts.length; i++) { const p = pts[i], q = pts[(i + 1) % pts.length]; a += p[0] * q[1] - q[0] * p[1]; }
    return a;
  }
  _edgeNormal(pts, k, winding) {
    const a = pts[k], b = pts[(k + 1) % pts.length];
    const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy) || 1;
    const ux = dx / L, uy = dy / L;
    return (winding > 0) ? { ux, uy, nx: uy, ny: -ux } : { ux, uy, nx: -uy, ny: ux };
  }
  _wallFromNormal(nx, ny) {
    return Math.abs(nx) > Math.abs(ny) ? (nx < 0 ? 'left' : 'right') : (ny < 0 ? 'front' : 'back');
  }
  _edgeForWall(pts, wall) {   // edge whose outward normal best matches a cardinal
    const tgt = { front: [0, -1], back: [0, 1], left: [-1, 0], right: [1, 0] }[wall] || [0, -1];
    const w = this._polyWinding(pts);
    let best = 0, bd = -1e9;
    for (let k = 0; k < pts.length; k++) {
      const n = this._edgeNormal(pts, k, w), d = n.nx * tgt[0] + n.ny * tgt[1];
      if (d > bd) { bd = d; best = k; }
    }
    return best;
  }
  // Resolved placement of an opening, in editor units: {x, y, ux, uy, nx, ny,
  // wall, edge, pts} — edge direction (u), outward normal (n) — or null.
  _openingAnchorRooms(rooms, e) {
    const pts = this._anchorPts(rooms, e);
    if (!pts || pts.length < 2) return null;
    const winding = this._polyWinding(pts), p = e.pos != null ? e.pos : 0.5;
    if (Number.isInteger(e.edge) && e.edge >= 0 && e.edge < pts.length) {
      const a = pts[e.edge], b = pts[(e.edge + 1) % pts.length];
      const L = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (L < 0.001) return null;
      const n = this._edgeNormal(pts, e.edge, winding), t = Math.min(1, Math.max(0, p));
      return { x: a[0] + n.ux * L * t, y: a[1] + n.uy * L * t, ux: n.ux, uy: n.uy,
               nx: n.nx, ny: n.ny, wall: this._wallFromNormal(n.nx, n.ny), edge: e.edge, pts };
    }
    // legacy: wall + pos on the anchor's bounding box
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    pts.forEach(pt => { x0 = Math.min(x0, pt[0]); y0 = Math.min(y0, pt[1]); x1 = Math.max(x1, pt[0]); y1 = Math.max(y1, pt[1]); });
    const wall = e.wall || 'front';
    let x, y, ux, uy, nx, ny;
    if (wall === 'back') { x = x0 + p * (x1 - x0); y = y1; ux = 1; uy = 0; nx = 0; ny = 1; }
    else if (wall === 'left') { x = x0; y = y0 + p * (y1 - y0); ux = 0; uy = 1; nx = -1; ny = 0; }
    else if (wall === 'right') { x = x1; y = y0 + p * (y1 - y0); ux = 0; uy = 1; nx = 1; ny = 0; }
    else { x = x0 + p * (x1 - x0); y = y0; ux = 1; uy = 0; nx = 0; ny = -1; }
    return { x, y, ux, uy, nx, ny, wall, edge: this._edgeForWall(pts, wall), pts };
  }
  _openingAnchor(floor, e) {
    return this._openingAnchorRooms(((this._getEditingPlan()[floor] || {}).rooms) || [], e);
  }
  // Nearest wall edge across every snap-eligible room — for dragging an opening
  // onto a wall (incl. detached buildings, which are just rooms).
  _snapToWall(floor, px, py) {
    const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
    let best = null, bd = 1e18;
    for (let zi = 0; zi < rooms.length; zi++) {
      const r = rooms[zi];
      if (r.type === 'outdoor' || r.type === 'stairs' || r.type === 'door') continue;
      const pts = this._zonePoints(r), w = this._polyWinding(pts);
      for (let k = 0; k < pts.length; k++) {
        const a = pts[k], b = pts[(k + 1) % pts.length];
        const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
        if (L2 < 0.001) continue;
        const t = Math.min(1, Math.max(0, ((px - a[0]) * dx + (py - a[1]) * dy) / L2));
        const qx = a[0] + dx * t, qy = a[1] + dy * t, d = (px - qx) * (px - qx) + (py - qy) * (py - qy);
        if (d < bd) {
          const n = this._edgeNormal(pts, k, w);
          bd = d;
          best = { zi, edge: k, t, x: qx, y: qy, ux: n.ux, uy: n.uy, nx: n.nx, ny: n.ny, deg: Math.atan2(n.uy, n.ux) * 180 / Math.PI };
        }
      }
    }
    return best;
  }

  _applyEditVB(svgEl) {
    const v = this._editVB; if (!v || !svgEl) return;
    svgEl.setAttribute('viewBox', v.x + ' ' + v.y + ' ' + v.w + ' ' + v.h);
    svgEl.querySelectorAll('.fp-grid-rect').forEach(r => { r.setAttribute('x', v.x); r.setAttribute('y', v.y); r.setAttribute('width', v.w); r.setAttribute('height', v.h); });
    this._refreshSatTiles(svgEl);   // satellite tiles follow pan/zoom
    this._updateSatOverlay();      // scale bar follows pan/zoom
  }
  // Compass + scale-bar overlay for the satellite background. The rose is
  // drawn with N up and rotated by -rot (SVG rotate(-rot) maps up to the
  // true north direction in plan coords), so it always shows where north
  // is, whatever rotation the layer uses. The scale bar picks a "nice"
  // distance from the current viewBox zoom + mpu.
  _satOverlayHTML(s) {
    const rot = ((-s.rot % 360) + 360) % 360;
    return '<div class="fp-sat-overlay" id="fp-sat-overlay">'
      + '<div class="fp-sat-compass" title="North — plan rotation ' + Math.round(rot) + '° (0° = north up)">'
      + '<svg viewBox="0 0 64 64" width="64" height="64" aria-hidden="true">'
      + '<circle cx="32" cy="32" r="30" fill="rgba(0,20,30,0.55)" stroke="rgba(0,242,254,0.6)" stroke-width="1"/>'
      + '<g transform="rotate(' + (-rot).toFixed(1) + ' 32 32)">'
      + '<path d="M32 6 L37 33 L27 33 Z" fill="#ff6b6b"/>'
      + '<path d="M32 58 L37 31 L27 31 Z" fill="rgba(255,255,255,0.75)"/>'
      + '<text x="32" y="15" text-anchor="middle" font-size="11" font-weight="bold" fill="#ffd7d7">N</text>'
      + '<text x="52" y="36" text-anchor="middle" font-size="11" font-weight="bold" fill="#cfe">E</text>'
      + '<text x="32" y="54" text-anchor="middle" font-size="11" font-weight="bold" fill="#cfe">S</text>'
      + '<text x="12" y="36" text-anchor="middle" font-size="11" font-weight="bold" fill="#cfe">W</text>'
      + '</g><circle cx="32" cy="32" r="2.5" fill="var(--cyan)"/>'
      + '</svg><div class="fp-sat-compass-lbl">rot ' + Math.round(rot) + '°</div>'
      + '</div>'
      + '<div class="fp-sat-scale"><div class="fp-sat-scale-lbl" id="fp-sat-scale-lbl">—</div>'
      + '<div class="fp-sat-scale-bar" id="fp-sat-scale-bar"><span class="fp-sat-seg on"></span><span class="fp-sat-seg"></span><span class="fp-sat-seg on"></span><span class="fp-sat-seg"></span></div></div>'
      + '</div>';
  }
  _updateSatOverlay() {
    const bar = this.shadowRoot.querySelector('#fp-sat-scale-bar');
    const svgEl = this.shadowRoot.querySelector('#fp-editor-svg');
    if (!bar || !svgEl) return;
    const s = this._satSettings();
    if (!s.enabled || !Number.isFinite(s.mpu) || s.mpu <= 0) return;
    const p = (svgEl.getAttribute('viewBox') || '').split(/\s+/).map(Number);
    if (p.length < 4 || !p.every(isFinite) || !(p[2] > 0)) return;
    const pxPerUnit = svgEl.getBoundingClientRect().width / p[2];
    if (!(pxPerUnit > 0)) return;
    const nice = [0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];
    let meters = nice[0]; // fallback: even 0.5 m is wider than 170 px
    for (let i = nice.length - 1; i >= 0; i--) {
      if ((nice[i] / s.mpu) * pxPerUnit <= 170) { meters = nice[i]; break; }
    }
    const px = Math.max(24, Math.min(170, (meters / s.mpu) * pxPerUnit));
    bar.style.width = px.toFixed(1) + 'px';
    const lbl = this.shadowRoot.querySelector('#fp-sat-scale-lbl');
    if (lbl) lbl.textContent = meters + ' m';
  }
  _zonePoints(r) {
    if (r && Array.isArray(r.points) && r.points.length >= 3) return r.points;
    const x = r.x || 0, y = r.y || 0, w = r.w || 40, h = r.h || 40;   // legacy rect -> 4 corners
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
  }
  _ensureZonePoints(rm) {
    if (!Array.isArray(rm.points) || rm.points.length < 3) rm.points = this._zonePoints(rm).map(p => [p[0], p[1]]);
    return rm.points;
  }
  _syncRoomBBox(rm) {
    if (!rm || !Array.isArray(rm.points) || rm.points.length < 3) return;
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    rm.points.forEach(p => { x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]); });
    rm.x = Math.round(x0); rm.y = Math.round(y0); rm.w = Math.round(x1 - x0); rm.h = Math.round(y1 - y0);
  }
  _pointInPoly(x, y, pts) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
      if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi)) inside = !inside;
    }
    return inside;
  }
  _pointCovered(px, py, cx, cy, ang, half, rng, geo) {
    const dx = px - cx, dy = py - cy;
    if (Math.hypot(dx, dy) > rng) return false;
    const a = Math.atan2(dy, dx) * 180 / Math.PI;
    if (Math.abs(((a - ang + 540) % 360) - 180) > half) return false;
    return this._losClear(cx, cy, px, py, geo);
  }
  _propertyArea(pts) {
    if (!pts || pts.length < 3) return '';
    let a = 0;
    for (let i = 0; i < pts.length; i++) { const p = pts[i], q = pts[(i + 1) % pts.length]; a += p[0] * q[1] - q[0] * p[1]; }
    const sqFt = Math.abs(a) / 2 * 0.04;   // editor units^2 -> sq ft (1 unit = 0.2 ft)
    if (this._fpUnits() === 'metric') {
      const sqM = sqFt * 0.092903;
      return sqM >= 10000 ? (sqM / 10000).toFixed(2) + ' ha' : Math.round(sqM).toLocaleString() + ' m\u00b2';
    }
    return sqFt >= 43560 ? (sqFt / 43560).toFixed(2) + ' acres' : Math.round(sqFt).toLocaleString() + ' sq ft';
  }
  // ---- camera coverage geometry (Phase 2a) ----
  _segIntersect(x1, y1, x2, y2, x3, y3, x4, y4) {
    const den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4);
    if (Math.abs(den) < 1e-9) return null;
    const t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den;
    const u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / den;
    if (t < 0 || t > 1 || u < 0 || u > 1) return null;
    return { x: x1 + t * (x2 - x1), y: y1 + t * (y2 - y1) };
  }
  _planGeometry(floor) {
    const plan = this._getEditingPlan()[floor];
    const rooms = (plan && plan.rooms) || [];
    const walls = [], gaps = [];
    rooms.forEach(r => {
      if (r.type === 'stairs' || r.type === 'door' || r.type === 'outdoor') return;   // open — no blocking walls
      const _rp = this._zonePoints(r);   // polygon edges block LOS (= the 4 rect sides for a plain room)
      for (let _wi = 0; _wi < _rp.length; _wi++) { const _a = _rp[_wi], _b = _rp[(_wi + 1) % _rp.length]; walls.push({ x0: _a[0], y0: _a[1], x1: _b[0], y1: _b[1] }); }
    });
    (this._elemsFor(floor) || []).forEach(e => {
      if (e.type !== 'door' && e.type !== 'window') return;
      const a = this._openingAnchorRooms(rooms, e);
      if (!a) return;
      const ow = e.w || 20;
      gaps.push({ x0: a.x - a.ux * ow / 2, y0: a.y - a.uy * ow / 2, x1: a.x + a.ux * ow / 2, y1: a.y + a.uy * ow / 2 });
    });
    return { walls, gaps };
  }
  _inGap(x, y, gaps) {
    const tol = 2.5;
    for (let i = 0; i < gaps.length; i++) {
      const g = gaps[i];
      if (x >= Math.min(g.x0,g.x1)-tol && x <= Math.max(g.x0,g.x1)+tol &&
          y >= Math.min(g.y0,g.y1)-tol && y <= Math.max(g.y0,g.y1)+tol) return true;
    }
    return false;
  }
  _losClear(x1, y1, x2, y2, geo) {
    for (let i = 0; i < geo.walls.length; i++) {
      const w = geo.walls[i];
      const ip = this._segIntersect(x1, y1, x2, y2, w.x0, w.y0, w.x1, w.y1);
      if (ip && !this._inGap(ip.x, ip.y, geo.gaps)) return false;
    }
    return true;
  }
  _computeCoverage(floor, cam, geo) {
    const plan = this._getEditingPlan()[floor];
    if (!plan || !plan.rooms || !plan.rooms.length) return {};
    geo = geo || this._planGeometry(floor);
    const cx = cam.x, cy = cam.y, ang = cam.angle != null ? cam.angle : 270,
          fov = cam.fov != null ? cam.fov : 90, rng = Math.max(cam.range != null ? cam.range : 55, 5), half = fov/2;
    const cov = {};
    plan.rooms.forEach(r => {
      if (r.type === 'door' || r.type === 'stairs') return;
      let hit = 0, tot = 0;
      if (r.type === 'outdoor' || (r.points && r.points.length >= 3)) {
        const pts = this._zonePoints(r);
        let bx0 = 1e9, by0 = 1e9, bx1 = -1e9, by1 = -1e9;
        pts.forEach(p => { bx0 = Math.min(bx0, p[0]); by0 = Math.min(by0, p[1]); bx1 = Math.max(bx1, p[0]); by1 = Math.max(by1, p[1]); });
        const nx = 6, ny = 6;
        for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) {
          const px = bx0 + (i + 0.5) / nx * (bx1 - bx0), py = by0 + (j + 0.5) / ny * (by1 - by0);
          if (!this._pointInPoly(px, py, pts)) continue;
          tot++;
          if (this._pointCovered(px, py, cx, cy, ang, half, rng, geo)) hit++;
        }
      } else {
        const nx = 4, ny = 4;
        for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) {
          const px = r.x + (i + 0.5) / nx * r.w, py = r.y + (j + 0.5) / ny * r.h;
          tot++;
          if (this._pointCovered(px, py, cx, cy, ang, half, rng, geo)) hit++;
        }
      }
      if (hit > 0 && tot > 0) cov[r.name] = Math.round(hit / tot * 100) / 100;
    });
    return cov;
  }
  _coneD(cam) {
    const cx = cam.x, cy = cam.y, ang = cam.angle != null ? cam.angle : 270,
          fov = cam.fov != null ? cam.fov : 90, rng = Math.max(cam.range != null ? cam.range : 55, 5);
    const a1 = (ang - fov / 2) * Math.PI / 180, a2 = (ang + fov / 2) * Math.PI / 180;
    const x1 = cx + rng * Math.cos(a1), y1 = cy + rng * Math.sin(a1);
    const x2 = cx + rng * Math.cos(a2), y2 = cy + rng * Math.sin(a2);
    const large = fov > 180 ? 1 : 0;
    return 'M ' + cx + ' ' + cy + ' L ' + x1.toFixed(1) + ' ' + y1.toFixed(1) +
           ' A ' + rng + ' ' + rng + ' 0 ' + large + ' 1 ' + x2.toFixed(1) + ' ' + y2.toFixed(1) + ' Z';
  }
  _rayCast(cx, cy, ang, range, geo) {
    // distance from (cx,cy) along ang to the first blocking wall — passing through
    // openings (gaps) — else the full range.
    const ex = cx + range * Math.cos(ang), ey = cy + range * Math.sin(ang);
    let best = range;
    for (let i = 0; i < geo.walls.length; i++) {
      const w = geo.walls[i];
      const ip = this._segIntersect(cx, cy, ex, ey, w.x0, w.y0, w.x1, w.y1);
      if (!ip || this._inGap(ip.x, ip.y, geo.gaps)) continue;
      const d = Math.hypot(ip.x - cx, ip.y - cy);
      if (d < best) best = d;
    }
    return best;
  }
  _clippedCone(cam, geo) {
    if (!geo || !geo.walls || !geo.walls.length) return this._coneD(cam);   // no walls → raw cone
    const cx = cam.x, cy = cam.y, ang = cam.angle != null ? cam.angle : 270,
          fov = cam.fov != null ? cam.fov : 90, rng = Math.max(cam.range != null ? cam.range : 55, 5);
    const N = Math.max(24, Math.round(fov / 3)), a0 = (ang - fov / 2) * Math.PI / 180, step = (fov * Math.PI / 180) / N;
    let d = 'M ' + cx + ' ' + cy;
    for (let i = 0; i <= N; i++) {
      const a = a0 + i * step, dist = this._rayCast(cx, cy, a, rng, geo);
      d += ' L ' + (cx + dist * Math.cos(a)).toFixed(1) + ' ' + (cy + dist * Math.sin(a)).toFixed(1);
    }
    return d + ' Z';
  }
  _cameraEntityOptions(selected) {
    const states = this._hass?.states || {};
    const eids = Object.keys(states).filter(e => e.startsWith('camera.')).sort();
    if (selected && !eids.includes(selected)) eids.unshift(selected);
    const opts = eids.map(e => {
      const st = states[e];
      const fn = (st && st.attributes && st.attributes.friendly_name) || e;
      return '<option value="' + this._esc(e) + '"' + (e === selected ? ' selected' : '') + '>' + this._esc(fn) + '</option>';
    }).join('');
    return '<option value="">\u2014 camera \u2014</option>' + opts;
  }

  _getEditingPlan() {
    // Editor view: maintains a working copy for drag operations
    if (this._editingPlan) return this._editingPlan;
    // Initialize from saved config or defaults
    this._editingPlan = JSON.parse(JSON.stringify(this._getFloorPlan()));
    return this._editingPlan;
  }

  _renderFloorPlan(d, floor) {
    // Legacy — no longer used for dashboard, kept for editor
    const plan = this._getFloorPlan();
    const floorData = plan[floor];
    if (!floorData) return '<div style="color:var(--text-dim);padding:20px;text-align:center;">No floor data</div>';

    const areaMap = {};
    (d.areasGrid || []).forEach(a => { areaMap[a.name.toLowerCase()] = a.active; });
    const isOcc = (name) => !!areaMap[name.toLowerCase()];

    let svg = '<svg viewBox="' + (floorData.viewBox || '0 0 320 140') + '" class="fp-svg"><defs><filter id="glow-fp"><feGaussianBlur stdDeviation="3" result="g"/><feMerge><feMergeNode in="g"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>';

    for (const rm of (floorData.rooms || [])) {
      const {name, x, y, w, h, type} = rm;
      if (type === 'bath') { svg += '<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="2" fill="rgba(10,13,18,0.6)" stroke="#0f2029" stroke-width="0.5"/><text x="'+(x+w/2)+'" y="'+(y+h/2+2)+'" text-anchor="middle" fill="#2a3b47" font-size="5" font-family="JetBrains Mono, monospace">BATH</text>'; continue; }
      if (type === 'stairs') { svg += '<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="1" fill="rgba(10,20,30,0.4)" stroke="#0a7d94" stroke-width="0.5" stroke-dasharray="2,2"/>'; continue; }
      if (type === 'door') { const occ=isOcc(name); svg += '<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="2" fill="'+(occ?'rgba(255,157,46,0.1)':'rgba(10,13,18,0.4)')+'" stroke="'+(occ?'#ff9d2e':'#0f2029')+'" stroke-width="0.5"/><text x="'+(x+w/2)+'" y="'+(y+h/2+2)+'" text-anchor="middle" fill="'+(occ?'#ff9d2e':'#2a3b47')+'" font-size="4" font-family="JetBrains Mono, monospace">'+name.toUpperCase()+'</text>'; continue; }
      const occ = isOcc(name); const fill = occ ? 'rgba(0,242,254,0.12)' : 'rgba(10,13,18,0.6)'; const stroke = occ ? '#00f2fe' : '#0f2029';
      svg += '<g class="fp-room"><rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="2" fill="'+fill+'" stroke="'+stroke+'" stroke-width="'+(occ?1.5:0.8)+'"/><text x="'+(x+w/2)+'" y="'+(y+h/2)+'" text-anchor="middle" fill="'+(occ?'#00f2fe':'#567685')+'" font-size="'+(w>80?7:5)+'" font-family="Orbitron, monospace">'+name.toUpperCase()+'</text></g>';
    }
    svg += '</svg>';
    return svg;
  }

  async _toggleAreaLights(areaId, roomName, isOn) {
    if (!this._hass || !areaId) return;
    const turnOn = !isOn;
    try {
      await this._hass.callService('light', turnOn ? 'turn_on' : 'turn_off',
        {}, { area_id: areaId });
      this._toast((turnOn ? '◯ ' : '● ') + roomName + ' lights ' + (turnOn ? 'on' : 'off'), 'ok');
      // Reflect the new state quickly rather than waiting for the 5s poll.
      setTimeout(() => { try { this._fetchLiveData(); } catch (e) {} }, 500);
    } catch (err) {
      this._toast('✗ ' + roomName + ' lights — ' + (err && err.message || err), 'err');
    }
  }

  _build3DHouse() {
    const mount = this.shadowRoot?.querySelector('#res-iso');
    if (!mount) return;
    this._renderHouse3d();
    this._buildResidenceAnnotations();
    this._wire3DDrag();
    this._wireNav();
  }

  // Panel floor key -> model floor key ('bsmt' is 'b' in the model).
  // Convert the editor's rooms (SVG units) to the 3D model's real feet, so the
  // house geometry is built from the floor plan (FT_PER_UNIT = 0.2) (v7.94.0).
  _planToFeet(plan) {
    const FT = 0.2, out = {};
    Object.keys(plan || {}).forEach(fk => {
      out[fk] = (((plan[fk] || {}).rooms) || []).filter(r => r.type !== 'outdoor').map(r => ({
        name: (r.name || '').toLowerCase(),
        label: (r.name || '').toUpperCase(),
        x: (r.x || 0) * FT, y: (r.y || 0) * FT, w: (r.w || 0) * FT, d: (r.h || 0) * FT,
        type: r.type, roof: r.roof, ridge_axis: r.ridge_axis, eave_ft: r.eave_ft, ridge_ft: r.ridge_ft,
        chimneys: Array.isArray(r.chimneys) ? r.chimneys.map(c => [c[0] * FT, c[1] * FT]) : undefined,
        door_span: Array.isArray(r.door_span) ? r.door_span.map(v => v * FT) : undefined,
        z1_ft: r.z1_ft != null ? Number(r.z1_ft) : undefined,
        points: (Array.isArray(r.points) && r.points.length >= 3) ? r.points.map(p => [p[0] * FT, p[1] * FT]) : undefined,
      }));
    });
    return this._snapFeet(out);
  }
  // Map a coordinate to its cluster representative (groups values within `tol`).
  _snapMap(vals, tol) {
    const s = vals.slice().sort((a, b) => a - b), reps = [];
    let cur = null;
    s.forEach(v => { if (cur && v - cur.start <= tol) { cur.vals.push(v); } else { cur = { vals: [v], start: v }; reps.push(cur); } });
    const means = reps.map(g => g.vals.reduce((a, b) => a + b, 0) / g.vals.length);
    return v => { let best = v, bd = tol + 1e-6; means.forEach(m => { const d = Math.abs(v - m); if (d < bd) { bd = d; best = m; } }); return best; };
  }
  // Align nearly-touching room edges (3D only) so exterior walls render seamless (v7.94.0).
  _snapFeet(out) {
    const TOL = 1.0;   // feet
    Object.keys(out || {}).forEach(fk => {
      const rooms = out[fk] || [];
      if (rooms.length < 2) return;
      const xs = [], ys = [];
      rooms.forEach(r => { xs.push(r.x, r.x + r.w); ys.push(r.y, r.y + r.d); if (r.points) r.points.forEach(p => { xs.push(p[0]); ys.push(p[1]); }); });
      const sx = this._snapMap(xs, TOL), sy = this._snapMap(ys, TOL);
      rooms.forEach(r => {
        const x0 = sx(r.x), x1 = sx(r.x + r.w), y0 = sy(r.y), y1 = sy(r.y + r.d);
        r.x = x0; r.w = x1 - x0; r.y = y0; r.d = y1 - y0;
        if (r.points) r.points = r.points.map(p => [sx(p[0]), sy(p[1])]);
      });
    });
    return out;
  }
  _house3dPlan() { return this._planToFeet(this._getFloorPlan()); }

  // Placed openings -> feet, with open/closed resolved from each mapped sensor
  // (v7.94.0). When the opening anchors to a room-edge or the footprint, the
  // resolved centre is emitted too (x/y, feet) so the 3D model can draw it on
  // the REAL wall — incl. L-room notch walls and detached buildings.
  _elementsToFeet(raw, plan) {
    const FT = 0.2, states = this._hass?.states || {}, out = {};
    // Resolve anchors on the SNAPPED feet plan so openings sit exactly on the
    // walls the renderer draws (editor coords drift up to ~0.5 ft post-snap).
    const fp = this._planToFeet(plan);
    Object.keys(raw || {}).forEach(fk => {
      const rooms = (fp[fk] || []).map(r => ({ ...r, h: r.d }));
      out[fk] = (raw[fk] || []).map(e => {
        let open = false;
        if (e.entity && states[e.entity]) { const s = states[e.entity].state; open = (s === 'on' || s === 'open'); }
        const a = this._openingAnchorRooms(rooms, e);
        return { type: e.type, kind: e.kind, wall: a ? a.wall : e.wall, room: e.room, slope: e.slope,
                 pos: (e.pos != null ? e.pos : 0.5), w: (e.w || 20) * FT, open,
                 x: a ? a.x : undefined, y: a ? a.y : undefined };
      });
    });
    return out;
  }
  // Rooms with lights on (HA area name, lower-cased -> count) (#attic-floor).
  _house3dLights() {
    const out = {}, h = this._hass || {}, st = h.states || {}, ents = h.entities || {}, devs = h.devices || {}, areas = h.areas || {};
    Object.keys(st).forEach(eid => {
      if (!eid.startsWith('light.') || st[eid].state !== 'on') return;
      const en = ents[eid] || {}, aid = en.area_id || (devs[en.device_id] || {}).area_id, an = aid && areas[aid] && areas[aid].name;
      if (!an || en.entity_category || en.hidden) return;
      const k = String(an).toLowerCase(), b = st[eid].attributes || {};
      const nm = (b.friendly_name || eid) + (b.brightness != null ? ' (' + Math.round(b.brightness / 2.55) + '%)' : '');
      (out[k] = out[k] || []).push(nm);
    });
    // fall back to the panel's per-area counts when the registries aren't available
    if (!Object.keys(out).length) (this._data().areasGrid || []).forEach(a => { if (a.lights_on > 0) out[String(a.name).toLowerCase()] = []; });
    return out;
  }
  // Lights and switches of the HA area named `key` (lower-cased), for the lamp popover.
  _roomControls(key) {
    const h = this._hass || {}, st = h.states || {}, ents = h.entities || {}, devs = h.devices || {}, areas = h.areas || {};
    let title = key;
    const rows = Object.keys(st).filter(eid => eid.startsWith('light.') || eid.startsWith('switch.')).map(eid => {
      const en = ents[eid] || {}, aid = en.area_id || (devs[en.device_id] || {}).area_id, a = aid && areas[aid];
      if (!a || String(a.name).toLowerCase() !== key || en.entity_category || en.hidden) return null;
      title = a.name;
      const s = st[eid], b = s.attributes || {}, modes = b.supported_color_modes || [];
      const dim = eid.startsWith('light.') && modes.some(m => m !== 'onoff');
      return { eid, name: b.friendly_name || eid, on: s.state === 'on', dim, pct: b.brightness != null ? Math.round(b.brightness / 2.55) : null, unavailable: s.state === 'unavailable' };
    }).filter(Boolean).sort((a, b) => (b.on - a.on) || a.name.localeCompare(b.name));
    return { title, rows };
  }
  _showLampPopover(key, clientX, clientY) {
    const scene = this.shadowRoot && this.shadowRoot.querySelector('#house3d-scene');
    if (!scene) return;
    let pop = scene.querySelector('.lamp-pop');
    if (!pop) { pop = document.createElement('div'); pop.className = 'lamp-pop'; scene.appendChild(pop); this._wireLampPopover(pop); }
    const { title, rows } = this._roomControls(key), esc = (t) => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
    pop.dataset.room = key;
    pop.innerHTML = '<div class="lp-head"><span>' + esc(title) + '</span><button class="lp-x" title="Close">×</button></div>' +
      (rows.length ? rows.map(r => '<div class="lp-row' + (r.on ? ' on' : '') + '">' +
        '<span class="lp-dot"></span><span class="lp-name" title="' + esc(r.eid) + '">' + esc(r.name) + '</span>' +
        (r.dim && r.on ? '<input class="lp-dim" type="range" min="1" max="100" value="' + (r.pct || 100) + '" data-eid="' + esc(r.eid) + '">' : '') +
        '<button class="lp-tog" data-eid="' + esc(r.eid) + '"' + (r.unavailable ? ' disabled' : '') + '>' + (r.unavailable ? 'n/a' : r.on ? 'ON' : 'OFF') + '</button></div>').join('')
        : '<div class="lp-empty">No lights or switches in this area</div>');
    const rc = scene.getBoundingClientRect();
    pop.style.left = Math.max(8, Math.min(rc.width - 270, clientX - rc.left + 12)) + 'px';
    pop.style.top = Math.max(8, Math.min(rc.height - 40 - rows.length * 34, clientY - rc.top - 12)) + 'px';
    pop.hidden = false;
  }
  _wireLampPopover(pop) {
    ['mousedown', 'touchstart', 'pointerdown', 'wheel'].forEach(ev => pop.addEventListener(ev, e => e.stopPropagation(), { passive: true }));
    const refresh = () => setTimeout(() => { if (!pop.hidden && pop.dataset.room) { const r = pop.getBoundingClientRect(); this._showLampPopover(pop.dataset.room, r.left - 12, r.top + 12); } }, 700);
    pop.addEventListener('click', (e) => {
      e.stopPropagation();
      if (e.target.closest('.lp-x')) { pop.hidden = true; return; }
      const t = e.target.closest('.lp-tog');
      if (t && this._hass) { const eid = t.dataset.eid; this._hass.callService(eid.split('.')[0], 'toggle', { entity_id: eid }); refresh(); }
    });
    pop.addEventListener('change', (e) => {
      const d = e.target.closest('.lp-dim');
      if (d && this._hass) { this._hass.callService('light', 'turn_on', { entity_id: d.dataset.eid, brightness_pct: +d.value }); refresh(); }
    });
  }
  // Real doors/windows carried by the plan (floor.openings, plan units) -> feet (#attic-floor).
  _house3dOpenings() {
    const fp = this._getFloorPlan() || {}, FT = 0.2, out = {};
    Object.keys(fp).forEach(fk => { const o = (fp[fk] && fp[fk].openings) || []; if (o.length) out[fk] = o.map(e => ({ ...e, x: e.x * FT, y: e.y * FT, w: e.w * FT })); });
    return out;
  }
  _house3dElements() { return this._elementsToFeet(this._getFloorElements(), this._getFloorPlan()); }

  // Live 3D preview for the editor — built from the working copies so it updates
  // as you edit, before saving (v7.94.0).
  _viewPresetBar(scope) {
    const views = [['FRONT', 0], ['RIGHT', 90], ['REAR', 180], ['LEFT', 270], ['ISO', 35]];
    return '<div class="view-presets">' + views.map(v =>
      '<button class="view-btn" data-vscope="' + scope + '" data-vtheta="' + v[1] + '">' + v[0] + '</button>').join('') +
      '<button class="zoom-btn" data-zscope="' + scope + '" data-zoom="out" title="Zoom out">−</button>' +
      '<button class="zoom-btn" data-zscope="' + scope + '" data-zoom="in" title="Zoom in">+</button>' +
      '<button class="zoom-btn" data-zscope="' + scope + '" data-zoom="reset" title="Reset zoom">1:1</button>' +
      '<span class="view-hint">drag to rotate · wheel to zoom</span></div>';
  }

  // ---------- 3D navigation: view cube + toolbar (Fusion-style) (#attic-floor) ----------
  _navOverlay(scope, lockScope) {
    const ic = (d) => '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + d + '</svg>';
    const b = (act, title, d) => '<button class="nav-b" data-nav="' + act + '" title="' + title + '">' + ic(d) + '</button>';
    lockScope = lockScope || scope;  // r7: the 3D preview gets its own lock key (editor3d), decoupled from the 2D editor lock
    const locked = !!(this._viewLock && this._viewLock[lockScope]);
    return '<div class="nav3d" data-scope="' + scope + '">' +
      '<svg class="viewcube" data-scope="' + scope + '" viewBox="-52 -52 104 104"></svg>' +
      '<div class="navbar">' +
        // #717: lock toggle at the head of the toolbar — 🔒 freezes wheel/drag
        // on this view, 🔓 releases it; state persists in localStorage.
        '<button class="nav-b nav-lock' + (locked ? ' on' : '') + '" data-lock="1" data-zscope="' + lockScope + '"' +
          ' title="' + (locked ? 'View fixed — click to unlock (wheel/drag work again)' : 'Fix view — click to lock (wheel/drag zoom frozen)') + '">' +
          (locked ? '🔒' : '🔓') + '</button>' +
        b('orbl', 'Orbit left', '<path d="M4 12a8 8 0 1 0 2.3-5.6"/><path d="M4 4v4h4"/>') +
        b('home', 'Home view', '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/>') +
        '<span class="nav-sep"></span>' +
        b('zout', 'Zoom out', '<circle cx="11" cy="11" r="7"/><path d="M8 11h6M20 20l-4-4"/>') +
        b('zin', 'Zoom in', '<circle cx="11" cy="11" r="7"/><path d="M8 11h6M11 8v6M20 20l-4-4"/>') +
        b('fit', 'Fit', '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>') +
        '<span class="nav-sep"></span>' +
        b('roof', 'Show / hide roof', '<path d="M3 12l9-7 9 7"/><path d="M6 10.5V19h12v-8.5"/><path d="M15 6V4h2v3.5"/>') +
        '<span class="nav-sep"></span>' +
        b('orbr', 'Orbit right', '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v4h-4"/>') +
        b('tup', 'Tilt up (look from above)', '<path d="M6 15l6-6 6 6"/>') +
        b('tdn', 'Tilt down', '<path d="M6 9l6 6 6-6"/>') +
      '</div></div>';
  }
  _navTheta(scope) { return scope === 'editor' ? (this._editorTheta || 0) : (this._house3dTheta || 0); }
  _navPitch(scope) { const v = scope === 'editor' ? this._editorPitch : this._house3dPitch; return v == null ? 30 : v; }
  _setView3(scope, t, ph) {
    if (scope === 'editor') { this._editorTheta = t; this._editorPitch = ph; this._refreshEditorPreview(); }
    else { this._house3dTheta = t; this._house3dPitch = ph; this._renderHouse3d(); }
  }
  // Animate to a view: theta (turntable, shortest way round) and optional pitch (tilt).
  _animateTheta(scope, target, pitch) {
    const from = this._navTheta(scope), d = ((target - from) % 360 + 540) % 360 - 180, t0 = performance.now(), dur = 320;
    const p0 = this._navPitch(scope), p1 = pitch == null ? p0 : Math.max(5, Math.min(89, pitch));
    const step = (now) => {
      const k = Math.min(1, (now - t0) / dur), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      this._setView3(scope, from + d * e, p0 + (p1 - p0) * e);
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  // Draw the cube with the model's own projection (turntable angle + 30° pitch), so
  // its faces turn exactly like the house. Face labels follow the view presets.
  _drawViewCube(scope) {
    const svg = this.shadowRoot && this.shadowRoot.querySelector('.viewcube[data-scope="' + scope + '"]');
    if (!svg) return;
    const th = this._navTheta(scope) * Math.PI / 180, c = Math.cos(th), s = Math.sin(th), P = this._navPitch(scope) * Math.PI / 180, S = 25;
    const pr = (v) => { const rx = v[0] * c - v[1] * s, ry = v[0] * s + v[1] * c; return [-rx * S, -(ry * Math.sin(P) + v[2] * Math.cos(P)) * S]; };
    const pts = (a) => a.map(v => { const q = pr(v); return q[0].toFixed(1) + ',' + q[1].toFixed(1); }).join(' ');
    const lerp = (a, b, k) => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
    // point on a quad [p0, p1, p2, p3] at (u along p0->p1, v along p0->p3)
    const at = (q, u, v) => lerp(lerp(q[0], q[1], u), lerp(q[3], q[2], u), v);
    const rect = (q, u0, u1, v0, v1) => [at(q, u0, v0), at(q, u1, v0), at(q, u1, v1), at(q, u0, v1)];
    const CT = { '-1,-1': 45, '-1,1': 135, '1,1': 225, '1,-1': 315 };
    const ph = Math.round(this._navPitch(scope));
    const faces = [
      { n: [0, -1], t: 0, l: 'FRONT', p: [[-1, -1, -1], [1, -1, -1], [1, -1, 1], [-1, -1, 1]] },
      { n: [-1, 0], t: 90, l: 'RIGHT', p: [[-1, 1, -1], [-1, -1, -1], [-1, -1, 1], [-1, 1, 1]] },
      { n: [0, 1], t: 180, l: 'BACK', p: [[1, 1, -1], [-1, 1, -1], [-1, 1, 1], [1, 1, 1]] },
      { n: [1, 0], t: 270, l: 'LEFT', p: [[1, -1, -1], [1, 1, -1], [1, 1, 1], [1, -1, 1]] },
    ];
    let out = '';
    // Notches: thin trapezoids flush with the cube's edges (wide side on the edge),
    // rounded by a round-joined stroke in CSS. D = depth, T = taper (share of a face).
    const D = 0.14, T = 0.08, V0 = 0.2, V1 = 0.8;
    const poly = (q, uv) => uv.map(k => at(q, k[0], k[1]));
    // Rounded-corner path through projected points (the rounding stays inside the shape).
    const rpath = (P3, r) => {
      const P = P3.map(pr), n = P.length; let d = '';
      for (let i = 0; i < n; i++) {
        const a = P[(i + n - 1) % n], b = P[i], c = P[(i + 1) % n];
        const l1 = Math.hypot(a[0] - b[0], a[1] - b[1]), l2 = Math.hypot(c[0] - b[0], c[1] - b[1]);
        const k1 = Math.min(r, l1 / 2) / (l1 || 1), k2 = Math.min(r, l2 / 2) / (l2 || 1);
        const s1 = [b[0] + (a[0] - b[0]) * k1, b[1] + (a[1] - b[1]) * k1], s2 = [b[0] + (c[0] - b[0]) * k2, b[1] + (c[1] - b[1]) * k2];
        d += (i ? 'L' : 'M') + s1[0].toFixed(2) + ' ' + s1[1].toFixed(2) + 'Q' + b[0].toFixed(2) + ' ' + b[1].toFixed(2) + ' ' + s2[0].toFixed(2) + ' ' + s2[1].toFixed(2);
      }
      return d + 'Z';
    };
    faces.forEach(f => {
      const nry = f.n[0] * s + f.n[1] * c;
      if (nry >= -0.02) return;
      const q = [f.p[0], f.p[1], f.p[2], f.p[3]];                 // bottom-A, bottom-B, top-B, top-A
      const fc = q.reduce((a, v) => a.map((x, k) => x + v[k] / 4), [0, 0, 0]), cq = pr(fc), sk = Math.max(0.25, -nry);
      out += '<g class="vc-face" data-t="' + f.t + '" data-p="10"><polygon points="' + pts(q) + '"/>' +
             '<text x="' + cq[0].toFixed(1) + '" y="' + (cq[1] + 3).toFixed(1) + '" transform="translate(' + cq[0].toFixed(1) + ' 0) scale(' + (sk * 0.85).toFixed(2) + ' 1) translate(' + (-cq[0]).toFixed(1) + ' 0)">' + f.l + '</text></g>';
      // notches: one in each vertical edge (look along that edge), one in the top edge (from above that side)
      out += '<path class="vc-notch" data-t="' + CT[q[0][0] + ',' + q[0][1]] + '" d="' + rpath(poly(q, [[0, V0], [D, V0 + T], [D, V1 - T], [0, V1]]), 2.4) + '"/>';
      out += '<path class="vc-notch" data-t="' + CT[q[1][0] + ',' + q[1][1]] + '" d="' + rpath(poly(q, [[1, V0], [1, V1], [1 - D, V1 - T], [1 - D, V0 + T]]), 2.4) + '"/>';
      out += '<path class="vc-notch" data-t="' + f.t + '" data-p="55" d="' + rpath(poly(q, [[V0, 1], [V1, 1], [V1 - T, 1 - D], [V0 + T, 1 - D]]), 2.4) + '"/>';
    });
    const top = [[-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]];
    out += '<g class="vc-top" data-t="' + Math.round(this._navTheta(scope)) + '" data-p="89"><polygon points="' + pts(top) + '"/>' +
           (ph >= 50 ? '<text x="' + pr([0, 0, 1])[0].toFixed(1) + '" y="' + (pr([0, 0, 1])[1] + 3).toFixed(1) + '">TOP</text>' : '') + '</g>';
    // corner notches on the top face: three-quarter views from above
    // corner notches: a small chamfered tab tucked into each top corner
    const C2 = 0.21;
    [[0, 0, top[0]], [1, 0, top[1]], [1, 1, top[2]], [0, 1, top[3]]].forEach(k => {
      const su = k[0] ? -1 : 1, sv = k[1] ? -1 : 1, u = k[0], v = k[1];
      const uv = [[u, v], [u + su * C2, v], [u + su * C2, v + sv * C2 * 0.4], [u + su * C2 * 0.4, v + sv * C2], [u, v + sv * C2]];
      out += '<path class="vc-notch vc-cnotch" data-t="' + CT[k[2][0] + ',' + k[2][1]] + '" data-p="45" d="' + rpath(poly(top, uv), 2.4) + '"/>';
    });
    svg.innerHTML = out;
  }
  _wireNav() {
    (this.shadowRoot ? this.shadowRoot.querySelectorAll('.nav3d') : []).forEach(nav => {
      if (nav._navWired) return;
      nav._navWired = true;
      const scope = nav.getAttribute('data-scope');
      const stop = (e) => e.stopPropagation();
      ['mousedown', 'touchstart', 'pointerdown'].forEach(ev => nav.addEventListener(ev, stop));
      nav.addEventListener('click', (e) => {
        e.stopPropagation();
        const t = e.target.closest('[data-t]'), b = e.target.closest('[data-nav]');
        if (t) { const dp = t.getAttribute('data-p'); return this._animateTheta(scope, parseFloat(t.getAttribute('data-t')), dp == null ? null : parseFloat(dp)); }
        if (!b) return;
        const a = b.getAttribute('data-nav');
        const _lk = nav.querySelector('.nav-lock');
        if (this._viewLock && this._viewLock[_lk ? _lk.getAttribute('data-zscope') : scope] && a !== 'roof') return;   // #717/r7: nav governed by its own lock key
        if (a === 'orbl') this._animateTheta(scope, this._navTheta(scope) - 45);
        else if (a === 'orbr') this._animateTheta(scope, this._navTheta(scope) + 45);
        else if (a === 'home') { this._zoom = this._zoom || {}; this._zoom[scope === 'editor' ? 'editor' : 'residence'] = 1; this._animateTheta(scope, 35, 30); }
        else if (a === 'tup') this._animateTheta(scope, this._navTheta(scope), this._navPitch(scope) + 15);
        else if (a === 'tdn') this._animateTheta(scope, this._navTheta(scope), this._navPitch(scope) - 15);
        else if (a === 'zin') this._zoomBy(scope, 1.25);
        else if (a === 'zout') this._zoomBy(scope, 0.8);
        else if (a === 'fit') this._zoomBy(scope, 0);
        else if (a === 'roof') {
          this._hideRoof = !this._hideRoof;
          this.shadowRoot.querySelectorAll('.nav-b[data-nav="roof"]').forEach(x => x.classList.toggle('off', this._hideRoof));
          this._renderHouse3d(); this._refreshEditorPreview();
        }
      });
      this._drawViewCube(scope);
    });
  }
  // Zoom on the 3D views (#attic-floor): narrows the rendered SVG's viewBox
  // around its centre; re-applied after every render.
  _applyZoom(el, z) {
    const svg = el && el.querySelector('svg');
    if (!svg || !z || z === 1) return;
    const vb = (svg.getAttribute('viewBox') || '').split(/[\s,]+/).map(Number);
    if (vb.length !== 4 || vb.some(isNaN)) return;
    const w = vb[2] / z, h = vb[3] / z, cx = vb[0] + vb[2] / 2, cy = vb[1] + vb[3] / 2;
    svg.setAttribute('viewBox', (cx - w / 2) + ' ' + (cy - h / 2) + ' ' + w + ' ' + h);
  }
  _zoomBy(scope, f) {
    this._zoom = this._zoom || { editor: 1, residence: 1 };
    const k = scope === 'editor' ? 'editor' : 'residence';
    this._zoom[k] = f === 0 ? 1 : Math.max(0.5, Math.min(8, (this._zoom[k] || 1) * f));
    if (k === 'editor') this._refreshEditorPreview(); else this._renderHouse3d();
  }
  _setView(scope, theta) {
    if (scope === 'editor') { this._editorTheta = theta; this._refreshEditorPreview(); }
    else { this._house3dTheta = theta; this._renderHouse3d(); }
  }
  _wireEditorPreviewDrag() {
    this._wireNav();
    const el = this.shadowRoot && this.shadowRoot.querySelector('#fp-3d-preview');
    if (!el || el._dragWired) return;
    el._dragWired = true;
    el.addEventListener('wheel', (e) => { if (this._viewLock && this._viewLock.editor3d) return; e.preventDefault(); this._zoomBy('editor', e.deltaY < 0 ? 1.15 : 1 / 1.15); }, { passive: false });
    let dragging = false, lastX = 0, raf = null;
    const schedule = () => { if (!raf) raf = requestAnimationFrame(() => { raf = null; this._refreshEditorPreview(); }); };
    const move = (e) => { if (!dragging) return; const p = (e.touches && e.touches[0]) ? e.touches[0] : e; if (e.cancelable) e.preventDefault(); this._editorTheta -= (p.clientX - lastX) * 0.6; lastX = p.clientX; schedule(); };
    const up = () => { dragging = false; el.classList.remove('dragging'); window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); window.removeEventListener('touchmove', move); window.removeEventListener('touchend', up); };
    const down = (e) => { if (this._viewLock && this._viewLock.editor3d) return; dragging = true; lastX = ((e.touches && e.touches[0]) ? e.touches[0] : e).clientX; el.classList.add('dragging'); window.addEventListener('mousemove', move); window.addEventListener('mouseup', up); window.addEventListener('touchmove', move, { passive: false }); window.addEventListener('touchend', up); };
    el.addEventListener('mousedown', down); el.addEventListener('touchstart', down, { passive: true });
  }

  _renderEditorPreview() {
    try {
      const plan = this._planToFeet(this._getEditingPlan());
      const elements = this._elementsToFeet(this._getEditingElements(), this._getEditingPlan());
      const spec = this._houseSpec();
      const garage = this._house3dGarage();
      const box = JARVIS3D.fixedBox({ floor: 'all', spec, plan, elements, garage, tilt: true });
      return JARVIS3D.renderSVG({ theta: this._editorTheta, pitch: this._editorPitch == null ? 30 : this._editorPitch, floor: 'all', lit: this._house3dLit(), spec, plan, elements, garage, box, openings: this._house3dOpenings(), hideRoof: !!this._hideRoof, lights: this._house3dLights() });
    } catch (e) { return '<div class="fp-3d-empty">3D preview</div>'; }
  }
  _refreshEditorPreview() {
    const el = this.shadowRoot && this.shadowRoot.querySelector('#fp-3d-preview');
    if (el) { el.innerHTML = this._renderEditorPreview(); this._applyZoom(el, (this._zoom || {}).editor || 1); this._drawViewCube('editor'); }
  }

  // Per-bay garage door open/closed from the split door_mapping slots (v7.94.0).
  _house3dGarage() {
    const cfg = this._data().config || {};
    const map = cfg.door_mapping || {};
    const bays = Math.max(0, Math.min(Number(cfg.garage_bays) || 0, 8));
    const states = this._hass?.states || {};
    const out = [];
    for (let i = 1; i <= bays; i++) {
      const eid = map['garage_' + i] || (i === 1 ? (map['garage'] || '') : '');
      let open = false;
      if (eid && states[eid]) { const s = states[eid].state; open = (s === 'on' || s === 'open'); }
      out.push({ open });
    }
    return out;
  }

  _house3dFloor() {
    const f = this._currentFloor || 'all';
    return f === 'bsmt' ? 'b' : f;
  }

  // Live presence -> per-room lit state for the model.
  // States: 'on' (area occupied), 'mmwave' (a presence/mmWave sensor is
  // actively detecting — stronger signal than a bare area flag), 'dom'
  // (dominant room). mmWave overlays on top of plain occupancy (v7.94.0).
  _house3dLit() {
    const d = this._data();
    const lit = {};
    (d.areasGrid || []).forEach(a => { if (a.active) lit[String(a.name).toLowerCase()] = 'on'; });
    // Overlay genuine mmWave detection from the overview feed, when present.
    const mm = this._mmwave && this._mmwave.rooms;
    if (Array.isArray(mm)) {
      mm.forEach(r => {
        if (r.detecting_count > 0) lit[String(r.name).toLowerCase()] = 'mmwave';
      });
    }
    const dom = d.dominantRoom && d.dominantRoom.name;
    if (dom) lit[String(dom).toLowerCase()] = 'dom';   // dominant still wins
    return lit;
  }

  // mmWave presence overview (v7.94.0): live per-room sensor state, fetched
  // when the residence tab is shown and refreshed on the poll while it's open.
  async _fetchMmwave() {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/mmwave_overview" });
      this._mmwave = res || { rooms: [], summary: {} };
    } catch (_) {
      this._mmwave = { rooms: [], summary: {}, error: true };
    }
    this._renderMmwave();
    // Fresh mmWave state feeds the floor-plan glow too (v7.94.0) — rebuild it
    // so a room actively detected lights up on the house, not just the list.
    if (this._currentTab === 'residence') this._build3DHouse();
  }

  _renderMmwave() {
    const list = this.shadowRoot?.getElementById("mmwave-list");
    const sumEl = this.shadowRoot?.getElementById("mmwave-summary");
    if (!list) return;
    const data = this._mmwave || { rooms: [], summary: {} };
    const s = data.summary || {};
    if (sumEl) {
      sumEl.textContent = s.rooms_with_mmwave
        ? `◉ ${s.rooms_detecting || 0}/${s.rooms_with_mmwave} OCCUPIED`
        : "◉ NONE";
    }
    if (data.error) {
      list.innerHTML = `<div class="mmwave-empty">Couldn't read sensors — restart Home Assistant after updating, then reopen.</div>`;
      return;
    }
    const rooms = data.rooms || [];
    if (!rooms.length) {
      list.innerHTML = `<div class="mmwave-empty">No presence, motion, or mmWave sensors found. Assign occupancy sensors to areas in Home Assistant and they'll appear here.</div>`;
      return;
    }
    list.innerHTML = rooms.map(r => {
      const on = r.detecting_count > 0;
      const sensorLine = r.sensor_count > 1
        ? `${r.detecting_count}/${r.sensor_count} sensors`
        : `${r.sensor_count} sensor`;
      const tag = r.outdoor ? `<span class="mmwave-out">▲ OUT</span>` : "";
      return `<div class="mmwave-room ${on ? 'live' : ''}">
        <div class="mmwave-dot ${on ? 'on' : ''}"></div>
        <div class="mmwave-body">
          <div class="mmwave-name">${this._esc(r.name)} ${tag}</div>
          <div class="mmwave-meta">${on ? 'OCCUPIED' : 'clear'} · ${sensorLine} · ${on ? 'now' : this._esc(r.freshest)}</div>
        </div>
      </div>`;
    }).join("");
  }
  // Live door open/closed state, keyed to the model's doors (from the backend).
  _house3dDoors() {
    const d = this._data();
    return (d && d.doors) || {};
  }

  // Home spec from config (type/specs). Only fields the user configured are set, so the
  // model falls back to its approved default layout otherwise. Roof pitch + sensible dormer
  // counts come from the home type unless explicitly overridden.
  _styleDefaults(style) {
    const T = {
      cape_cod:  { roof: 'gable', pitch: 1.0,  dormersFront: 2, dormersRear: 1 },
      colonial:  { roof: 'gable', pitch: 0.7,  dormersFront: 0, dormersRear: 0 },
      dutch_colonial: { roof: 'gambrel', pitch: 0.6, dormersFront: 2, dormersRear: 1 },
      ranch:     { roof: 'hip',   pitch: 0.5,  dormersFront: 0, dormersRear: 0 },
      two_story: { roof: 'gable', pitch: 0.65, dormersFront: 0, dormersRear: 0 },
      craftsman: { roof: 'hip',   pitch: 0.6,  dormersFront: 1, dormersRear: 0 },
      modern:    { roof: 'flat',  pitch: 0.12, dormersFront: 0, dormersRear: 0 },
      townhouse: { roof: 'gable', pitch: 0.85, dormersFront: 0, dormersRear: 0 },
      apartment: { roof: 'flat',  pitch: 0.12, dormersFront: 0, dormersRear: 0 },
      cabin:     { roof: 'gable', pitch: 1.25, dormersFront: 2, dormersRear: 1 },
      semi_detached: { roof: 'gable', pitch: 0.9, dormersFront: 0, dormersRear: 0 },
      end_terrace:   { roof: 'gable', pitch: 0.9, dormersFront: 0, dormersRear: 0 },
      terrace:       { roof: 'gable', pitch: 0.85, dormersFront: 0, dormersRear: 0 },
      european:      { roof: 'gable', pitch: 1.0,  dormersFront: 0, dormersRear: 0 },
    };
    return T[style] || T.cape_cod;
  }
  _houseSpec() {
    const c = this._data().config || {};
    const style = c.residence_style || 'cape_cod';
    const sd = this._styleDefaults(style);
    const num = (v) => (v === '' || v == null ? null : Number(v));
    const fEx = num(c.dormers_front), rEx = num(c.dormers_rear);
    const spec = {};
    spec.roof = c.home_roof || sd.roof || 'gable';
    // Storey heights may come with the plan: floor_plan_rooms[floor].z_ft = [z0, z1] (#attic-floor).
    try {
      const fp = this._getFloorPlan() || {};
      Object.keys(fp).forEach(fk => { const z = fp[fk] && fp[fk].z_ft; if (Array.isArray(z) && z.length === 2) { spec.floorZ = spec.floorZ || {}; spec.floorZ[fk === 'bsmt' ? 'b' : fk] = z.map(Number); } });
    } catch (_) {}
    spec.stories = num(c.home_stories) != null ? num(c.home_stories) : 1.5;
    if (sd.pitch != null) spec.pitch = sd.pitch;
    // Cape Cod with default dormers => let the model render its exact approved layout.
    spec.dormersFront = fEx != null ? fEx : sd.dormersFront;
    spec.dormersRear = rEx != null ? rEx : sd.dormersRear;
    // A single-storey building gets no roof dormers — they're a 1.5+ storey
    // feature. Only the STYLE default is suppressed; an explicit pick wins.
    if (spec.stories <= 1) {
      // The backend injects dormers_front=2 / dormers_rear=1 when unset, so
      // "explicit" only counts when the value differs from those defaults.
      if (fEx == null || fEx === 2) spec.dormersFront = 0;
      if (rEx == null || rEx === 1) spec.dormersRear = 0;
    }
    // 'dormer' roof type = gable with front dormers baked in (explicit pick wins).
    if (spec.roof === 'dormer') spec.dormersFront = Math.max(spec.dormersFront || 0, 2);
    if (num(c.garage_bays) != null) spec.garageBays = num(c.garage_bays);
    if (c.chimney_side) spec.chimney = c.chimney_side;
    // #324: center / multiple chimneys (common on European houses) + where the
    // basement is entered. Defaults preserve the prior single-edge chimney and
    // the auto exterior bulkhead, so existing homes render byte-for-byte as before.
    // #631: "no chimney" means zero chimneys — the 3D draw already skips a
    // 'none' side, and this keeps the config from being self-contradictory
    // ("None" alongside a count of 1). A real side keeps the 1–4 clamp.
    spec.chimneyCount = (spec.chimney === 'none') ? 0 : Math.max(1, Math.min(4, num(c.chimney_count) || 1));
    spec.basementEntrance = c.basement_entrance || 'bulkhead';
    // European house (#attic-floor): full storeys over a cellar reached by inside
    // stairs, a habitable attic under a steep roof, and the chimney rising through
    // the roof from inside rather than up an outside wall. The backend injects
    // chimney_side=right / basement_entrance=bulkhead when unset, so the style
    // wins over those values; chimney_side=none is still honoured.
    if (style === 'european') {
      spec.basementEntrance = 'interior';
      if (c.chimney_side !== 'none') spec.chimney = 'center';
      if (spec.stories < 2) spec.stories = 2;
      const EZ = { b: [-8.2, -0.4], '1f': [0, 9.0], '2f': [10.0, 19.0], attic: [20.0, 27.0] };
      spec.floorZ = Object.assign({}, EZ, spec.floorZ || {});
    }
    // Attached housing (UK semi / terrace): which side(s) share a party wall —
    // 'none' | 'left' | 'right' | 'both'. Explicit setting beats style default.
    spec.attached = c.home_attached || sd.attached || 'none';
    return spec;
  }

  // Draw (or redraw) just the SVG — cheap enough to call on every drag frame.
  _renderHouse3d() {
    const mount = this.shadowRoot?.querySelector('#res-iso');
    if (!mount || typeof JARVIS3D === 'undefined') return;
    const floor = this._house3dFloor();
    const spec = this._houseSpec();
    const plan = this._house3dPlan();
    const elements = this._house3dElements();
    const garage = this._house3dGarage();
    const key = floor + '|' + JSON.stringify(spec) + '|' + JSON.stringify(plan) + '|' + JSON.stringify(elements) + '|' + JSON.stringify(garage);
    if (this._house3dBoxKey !== key) {
      this._house3dBox = JARVIS3D.fixedBox({ floor, spec, plan, elements, garage, tilt: true });
      this._house3dBoxKey = key;
    }
    mount.innerHTML = JARVIS3D.renderSVG({
      theta: this._house3dTheta, pitch: this._house3dPitch == null ? 30 : this._house3dPitch, floor, lit: this._house3dLit(), doors: this._house3dDoors(), box: this._house3dBox, spec, plan, elements, garage,
      openings: this._house3dOpenings(), hideRoof: !!this._hideRoof, lights: this._house3dLights(),
      devicePins: this._house3dShowDevices ? this._house3dDevicePins(floor) : null,
      cameraCones: this._house3dShowCameras ? this._house3dCameraCones(floor) : null
    });
    this._applyZoom(mount, (this._zoom || {}).residence || 1);
    this._drawViewCube('residence');
    const d = this._data();
    const occ = (d.areasGrid || []).filter(a => a.active).length;
    const tot = (d.areasGrid || []).length || 14;
    const occEl = this.shadowRoot.getElementById('res-occ');
    if (occEl) occEl.textContent = occ + ' / ' + tot;
  }

  // #676: device pins for the 3D overlay — floor_plan_entities converted to feet
  // (editor units × 0.2, the same transform _planToFeet uses for rooms) with live
  // colour + short value from _entMarkerStyle. `floor` is the model floor key
  // ('all' or a storey); filter to the selected storey (basement key 'bsmt'→'b').
  _house3dDevicePins(floor) {
    const FT = 0.2, ents = this._getFloorEntities(), out = [];
    Object.keys(ents || {}).forEach(fk => {
      const mk = fk === 'bsmt' ? 'b' : fk;
      if (floor && floor !== 'all' && mk !== floor) return;
      (ents[fk] || []).forEach(e => {
        if (!e || e.x == null || e.y == null || !e.e) return;
        const st = this._entMarkerStyle(e.e);
        out.push({ x: e.x * FT, y: e.y * FT, floor: fk, color: st.color, name: st.name, val: st.val });
      });
    });
    return out.length ? out : null;
  }

  // #676: camera coverage cones for the 3D overlay — each floor_plan_cameras entry
  // ray-cast against the SAVED floor geometry (so the cone is clipped by walls the
  // same way the 2D editor clips it), then converted to feet and placed on the
  // storey floor plane by renderSVG.
  _house3dCameraCones(floor) {
    const FT = 0.2, cams = this._getFloorCameras(), out = [];
    Object.keys(cams || {}).forEach(fk => {
      const mk = fk === 'bsmt' ? 'b' : fk;
      if (floor && floor !== 'all' && mk !== floor) return;
      const geo = this._planGeometrySaved(fk);
      (cams[fk] || []).forEach(cam => {
        if (!cam || cam.x == null || cam.y == null) return;
        const pts = this._conePointsEditor(cam, geo).map(p => [p[0] * FT, p[1] * FT]);
        if (pts.length >= 2) out.push({ pts, floor: fk });
      });
    });
    return out.length ? out : null;
  }

  // Cone as an explicit point fan (apex + arc), clipped by walls via _rayCast —
  // the point form of _clippedCone, so the 3D overlay can project each vertex.
  _conePointsEditor(cam, geo) {
    const cx = cam.x, cy = cam.y, ang = cam.angle != null ? cam.angle : 270,
          fov = cam.fov != null ? cam.fov : 90, rng = Math.max(cam.range != null ? cam.range : 55, 5);
    const N = Math.max(24, Math.round(fov / 3)), a0 = (ang - fov / 2) * Math.PI / 180, step = (fov * Math.PI / 180) / N;
    const hasWalls = geo && geo.walls && geo.walls.length;
    const pts = [[cx, cy]];
    for (let i = 0; i <= N; i++) {
      const a = a0 + i * step, dist = hasWalls ? this._rayCast(cx, cy, a, rng, geo) : rng;
      pts.push([cx + dist * Math.cos(a), cy + dist * Math.sin(a)]);
    }
    return pts;
  }

  // Line-of-sight geometry (walls + opening gaps) from the SAVED plan, mirroring
  // _planGeometry but without touching the editor working copy — so the dashboard
  // overlay clips against what's actually saved, matching the rendered model.
  _planGeometrySaved(floor) {
    const plan = (this._getFloorPlan() || {})[floor];
    const rooms = (plan && plan.rooms) || [];
    const walls = [], gaps = [];
    rooms.forEach(r => {
      if (r.type === 'stairs' || r.type === 'door' || r.type === 'outdoor') return;
      const rp = this._zonePoints(r);
      for (let i = 0; i < rp.length; i++) { const a = rp[i], b = rp[(i + 1) % rp.length]; walls.push({ x0: a[0], y0: a[1], x1: b[0], y1: b[1] }); }
    });
    ((this._getFloorElements() || {})[floor] || []).forEach(e => {
      if (e.type !== 'door' && e.type !== 'window') return;
      const a = this._openingAnchorRooms(rooms, e);
      if (!a) return;
      const ow = e.w || 20;
      gaps.push({ x0: a.x - a.ux * ow / 2, y0: a.y - a.uy * ow / 2, x1: a.x + a.ux * ow / 2, y1: a.y + a.uy * ow / 2 });
    });
    return { walls, gaps };
  }

  _buildResidenceAnnotations() {
    const d = this._data();
    const areas = d.areasGrid || [];
    const addrEl = this.shadowRoot.querySelector('#res-addr');
    if (addrEl) {
      const hc = this._hass && this._hass.config;
      addrEl.textContent = (hc && hc.location_name) ||
        (hc && hc.latitude != null ? (Number(hc.latitude).toFixed(4) + ', ' + Number(hc.longitude).toFixed(4)) : 'LOCATION NOT SET');
    }
    const cfgBeds = d.config && d.config.home_bedrooms, cfgBaths = d.config && d.config.home_bathrooms;
    const beds = (cfgBeds != null && cfgBeds !== '') ? Number(cfgBeds) : (areas.filter(a => a.bedroom).length || d.bedrooms || 0);
    const baths = (cfgBaths != null && cfgBaths !== '') ? Number(cfgBaths) : areas.filter(a => /bath/i.test(a.name || '')).length;
    const bbEl = this.shadowRoot.querySelector('#res-bb');
    if (bbEl) bbEl.textContent = beds + ' / ' + (baths || '—');
    const sqEl = this.shadowRoot.querySelector('#res-sqft');
    if (sqEl) {
      let sqft = d.config && d.config.floor_plan_sqft;
      if (!sqft) {
        const plan = this._getFloorPlan();
        let u = 0;
        Object.keys(plan).forEach(fk => (plan[fk] && plan[fk].rooms || []).forEach(r => {
          if (r.type === 'door' || r.type === 'stairs') return;
          u += (r.w || 0) * (r.h || 0);
        }));
        // Clamp so a mis-scaled editor plan can never print an absurd number.
        sqft = Math.min(5000, Math.max(600, Math.round(u * 0.032 / 50) * 50));
      }
      sqEl.textContent = sqft ? '~' + Number(sqft).toLocaleString() : '—';
    }
    const styleTag = this.shadowRoot.querySelector('#res-style-tag');
    if (styleTag) {
      const rs = this._resStyles()[this._residenceStyle()];
      styleTag.textContent = (rs && rs.label) ? rs.label.toUpperCase() : '—';
    }

    // Leader-line callouts retired: the rotatable 3D model can't anchor fixed leader
    // lines, and presence now reads directly off lit windows (all view) and labeled
    // rooms (floor views). Clear any stale callouts.
    const co = this.shadowRoot.querySelector('#res-callouts');
    if (co) co.innerHTML = '';
  }

  // Home-style templates: the massing/roof shell that floors + rooms populate.
  _resStyles() {
    return {
      cape_cod:  { label: 'Cape Cod',   roof: 'gable', pitch: 1.0 },
      colonial:  { label: 'Colonial',   roof: 'gable', pitch: 0.7 },
      dutch_colonial: { label: 'Dutch Colonial', roof: 'gambrel', pitch: 0.6 },
      ranch:     { label: 'Ranch',      roof: 'hip',   pitch: 0.5 },
      two_story: { label: 'Two-Story',  roof: 'gable', pitch: 0.65 },
      craftsman: { label: 'Craftsman',  roof: 'hip',   pitch: 0.6 },
      modern:    { label: 'Modern',     roof: 'flat',  pitch: 0 },
      townhouse: { label: 'Townhouse',  roof: 'gable', pitch: 0.85 },
      apartment: { label: 'Apartment',  roof: 'flat',  pitch: 0 },
      cabin:     { label: 'Cabin',      roof: 'gable', pitch: 1.25 },
      semi_detached: { label: 'Semi-Detached (UK)', roof: 'gable', pitch: 0.9 },
      end_terrace:   { label: 'End-of-Terrace (UK)', roof: 'gable', pitch: 0.9 },
      terrace:       { label: 'Mid Terrace (UK)',   roof: 'gable', pitch: 0.85 },
      european:      { label: 'European (cellar, attic, interior chimney)', roof: 'gable', pitch: 1.0 },
    };
  }

  _residenceStyle() {
    const d = this._data();
    const s = (d.config && d.config.residence_style) || 'cape_cod';
    return this._resStyles()[s] ? s : 'cape_cod';
  }

  _residenceStyleOptions(d) {
    const styles = this._resStyles();
    const cur = (d.config && d.config.residence_style) || 'cape_cod';
    return Object.keys(styles).map(k =>
      '<option value="' + k + '"' + (k === cur ? ' selected' : '') + '>' + styles[k].label + '</option>'
    ).join('');
  }

  _roofTypePairs() {
    return [['','Style default'],['gable','Gable'],['hip','Hip'],['gambrel','Gambrel / Dutch'],['mansard','Mansard'],['flat','Flat'],['shed','Shed (lean-to)'],['dormer','Gable + dormers'],['mshape','M-shaped'],['butterfly','Butterfly'],['jerkinhead','Jerkinhead (clipped gable)'],['crossgable','Cross gable'],['hipvalley','Hip & valley']];
  }

  // <option> builders for the Residence/Home config selects.
  _opts(values, current) {
    return values.map(v => '<option value="' + v + '"' + (String(v) === String(current) ? ' selected' : '') + '>' + this._esc(v) + '</option>').join('');
  }
  _optsLabeled(pairs, current) {
    return pairs.map(([v, label]) => '<option value="' + v + '"' + (String(v) === String(current) ? ' selected' : '') + '>' + this._esc(label) + '</option>').join('');
  }

  _wireResidenceControls() {
    // #676: Devices / Cameras overlay toggles — flip the flag and re-render the
    // 3D model so the projected pins/cones appear (and rotate with it).
    this.shadowRoot.querySelectorAll('.res-overlay-tog').forEach(btn => {
      if (btn._wired) return;
      btn._wired = true;
      btn.addEventListener('click', () => {
        const which = btn.getAttribute('data-overlay');
        if (which === 'devices') this._house3dShowDevices = !this._house3dShowDevices;
        else if (which === 'cameras') this._house3dShowCameras = !this._house3dShowCameras;
        else return;
        const on = which === 'devices' ? this._house3dShowDevices : this._house3dShowCameras;
        btn.classList.toggle('active', on);
        this._renderHouse3d();
      });
    });
    const sel = this.shadowRoot.getElementById('res-style-sel');
    if (sel && !sel._wired) {
      sel._wired = true;
      sel.addEventListener('change', async () => {
        const val = sel.value;
        this._zoomAuto = true;  // refit massing for the new style
        if (this._liveData && this._liveData.config) this._liveData.config.residence_style = val;
        this._build3DHouse();
        const rs = this._resStyles()[val];
        this._toast('◉ Home style → ' + (rs ? rs.label : val), 'ok');
        try { await this._saveConfig('residence_style', val); } catch (_) {}
      });
    }
    // Door slot → entity mapping selects (explicit overrides auto-detect).
    this._doorSlots().forEach(([slot]) => {
      const ds = this.shadowRoot.getElementById('door-map-' + slot);
      if (ds && !ds._wired) {
        ds._wired = true;
        ds.addEventListener('change', async () => {
          const cfg = (this._liveData && this._liveData.config) || {};
          const map = Object.assign({}, cfg.door_mapping || {});
          if (ds.value) map[slot] = ds.value; else delete map[slot];
          if (this._liveData && this._liveData.config) this._liveData.config.door_mapping = map;
          this._build3DHouse();
          this._toast('◉ Door mapping updated', 'ok');
          try { await this._saveConfig('door_mapping', JSON.stringify(map)); } catch (_) {}
        });
      }
    });
  }

  // Residence model door slots → friendly labels.
  _doorSlots() {
    const bays = Math.max(0, Math.min(Number((this._data().config || {}).garage_bays) || 0, 8));
    const garage = [];
    for (let i = 1; i <= bays; i++) garage.push(['garage_' + i, 'Garage Door ' + i]);
    if (!bays) garage.push(['garage', 'Garage Door']);   // no bay count set -> single slot
    return [
      ['front', 'Front Door'],
      ...garage,
      ['garage_rear', 'Garage Side / Rear'],
      ['kitchen_garage', 'Kitchen ↔ Garage'],
      ['cellar', 'Cellar / Bulkhead'],
      ['basement', 'Basement'],
    ];
  }

  // Door-like entities for the mapping dropdowns (covers, locks, door sensors).
  _entName(eid) {
    // Safe entity display name: never throws if the entity is missing from
    // hass.states (e.g. a stale entity_id still referenced in config).
    const st = (this._hass && this._hass.states) ? this._hass.states[eid] : null;
    return (st && st.attributes && st.attributes.friendly_name) || eid;
  }
  _trackerOptions(selected) {
    const states = this._hass?.states || {};
    const hasCoords = (st) => !!(st && st.attributes &&
      st.attributes.latitude != null && st.attributes.longitude != null);
    // Every entity JARVIS can read a live origin from: persons and device
    // trackers by domain, zones (a fixed origin like "Work"), plus any other
    // entity that actually exposes GPS lat/lon (e.g. a geocoded-location sensor)
    // \u2014 matching exactly what the backend accepts for an origin (_entity_coords),
    // so the picker no longer hides valid choices.
    const cands = Object.keys(states).filter(eid => {
      const dom = eid.split('.')[0];
      if (dom === 'person' || dom === 'device_tracker' || dom === 'zone') return true;
      return dom === 'sensor' && hasCoords(states[eid]);
    }).sort();
    if (selected && !cands.includes(selected)) cands.unshift(selected);
    const opts = cands.map(eid => `<option value="${this._esc(eid)}"${eid === selected ? ' selected' : ''}>${this._esc(this._entName(eid))}</option>`).join('');
    return `<option value=""${selected ? '' : ' selected'}>\u2014 none \u2014</option>` + opts;
  }
  _travelSensorOptions(selected) {
    const states = this._hass?.states || {};
    // The backend reads this sensor's state as minutes (float), so surface the
    // likely drive-time sensors: a duration device_class, a minutes/hours unit,
    // or a travel-ish name from the common HA travel-time integrations. Kept
    // curated (not every one of hundreds of sensors) but broadened so more real
    // candidates show; a currently-selected entity is always kept visible.
    const cands = Object.keys(states).filter(eid => {
      const dom = eid.split('.')[0]; if (dom !== 'sensor') return false;
      const a = states[eid].attributes || {}, dc = a.device_class || '', unit = a.unit_of_measurement || '';
      return dc === 'duration'
        || /^(min|mins|minute|minutes|h|hr|hrs|hour|hours)$/i.test(unit)
        || /travel|commute|duration|eta|arrival|route|waze|maps|mapbox|tomtom|here[_ ]?travel|traffic|drive[_ ]?time|driving|depart|time_to|to_work|to_home/i.test(eid);
    }).sort();
    if (selected && !cands.includes(selected)) cands.unshift(selected);
    const opts = cands.map(eid => `<option value="${this._esc(eid)}"${eid === selected ? ' selected' : ''}>${this._esc(this._entName(eid))}</option>`).join('');
    return `<option value=""${selected ? '' : ' selected'}>\u2014 none \u2014</option>` + opts;
  }

  _carSensorOptions(selected) {
    // Candidate "car / head-unit connected" binary sensors. The HA companion
    // app exposes an Android Auto sensor (binary_sensor.<phone>_android_auto);
    // also surface generic connectivity/car sensors so any setup can pick one.
    const states = this._hass?.states || {};
    const cands = Object.keys(states).filter(eid => {
      if (eid.split('.')[0] !== 'binary_sensor') return false;
      const a = states[eid].attributes || {}, dc = a.device_class || '', fn = a.friendly_name || '';
      return /android[_ ]?auto|head[_ ]?unit|\bcar\b/i.test(eid) || dc === 'connectivity' || /android auto|head unit|\bcar\b/i.test(fn);
    }).sort();
    if (selected && !cands.includes(selected)) cands.unshift(selected);
    const opts = cands.map(eid => `<option value="${this._esc(eid)}"${eid === selected ? ' selected' : ''}>${this._esc(this._entName(eid))}</option>`).join('');
    return `<option value=""${selected ? '' : ' selected'}>\u2014 auto-detect \u2014</option>` + opts;
  }

  _doorEntityOptions(selected, placeholder = '— auto-detect —') {
    const states = this._hass?.states || {};
    const cands = [];
    // Openings map to an open/closed source: any cover or lock, plus contact-type
    // binary_sensors. Match window sensors (device_class 'window') and loosely-named
    // contacts by name too, so the full set of a user's openings is assignable.
    const OPEN_DC = ['door', 'window', 'garage_door', 'opening'];
    const OPEN_RE = /door|garage|gate|cellar|bulkhead|hatch|window|contact|entry|slider|sash|casement|patio|french|skylight|opening|sliding/i;
    Object.keys(states).forEach(eid => {
      const dom = eid.split('.')[0];
      const at = states[eid].attributes || {};
      const dc = at.device_class || '';
      const fn = at.friendly_name || '';
      const ok = dom === 'cover' || dom === 'lock' ||
        (dom === 'binary_sensor' && (OPEN_DC.includes(dc) || OPEN_RE.test(eid) || OPEN_RE.test(fn)));
      if (ok) cands.push(eid);
    });
    cands.sort();
    if (selected && !cands.includes(selected)) cands.unshift(selected);
    const opts = cands.map(eid => {
      const fn = this._entName(eid);
      return `<option value="${this._esc(eid)}"${eid === selected ? ' selected' : ''}>${this._esc(fn)}</option>`;
    }).join('');
    return `<option value=""${selected ? '' : ' selected'}>${this._esc(placeholder)}</option>` + opts;
  }

  _renderDoorMapping(d) {
    const map = (d.config && d.config.door_mapping) || {};
    const rows = this._doorSlots().map(([slot, label]) =>
      `<div class="door-map-row"><label>${label}</label><select class="door-map-sel" id="door-map-${slot}" data-slot="${slot}">${this._doorEntityOptions(map[slot] || '')}</select></div>`
    ).join('');
    return `<div class="door-map"><div class="door-map-head">DOORS · map to your entities <span class="door-map-hint">(blank = auto-detect by name)</span></div><div class="door-map-grid">${rows}</div></div>`;
  }

  // #530 panel readout: the last vision-read open/closed state of each
  // sensor-less door/window the watch covers. Rows are inline-styled so this
  // drops in without touching the component's shared stylesheet.
  _renderOpeningWatch(d) {
    const ow = (d && d.openings) || { enabled: false, items: [] };
    const items = Array.isArray(ow.items) ? ow.items : [];
    const col = (s) => s === 'closed' ? '#28e07a' : (s === 'open' ? '#ffcf3f' : '#6b8294');
    const word = (s) => s === 'closed' ? 'CLOSED' : (s === 'open' ? 'OPEN' : 'UNKNOWN');
    let body;
    if (!items.length) {
      body = ow.enabled
        ? '<div class="mmwave-empty">No sensor-less openings seen yet — JARVIS reads each one on a throttle when a camera covers it.</div>'
        : '<div class="mmwave-empty">Opening watch is off. Turn on <b>opening_watch_enabled</b> to have JARVIS read sensor-less doors &amp; windows from the cameras that see them.</div>';
    } else {
      body = items.map((it) => `
        <div style="display:flex;align-items:center;gap:8px;padding:6px 8px;border-bottom:1px solid rgba(90,120,140,.12);">
          <span style="width:9px;height:9px;border-radius:50%;flex:0 0 auto;background:${col(it.state)}"></span>
          <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${this._esc(it.label || it.type || 'opening')}${it.room ? ` <span style="opacity:.55">· ${this._esc(it.room)}</span>` : ''}</span>
          <span style="font-weight:600;font-size:11px;letter-spacing:.5px;color:${col(it.state)}">${word(it.state)}</span>
          <span style="opacity:.5;font-size:11px;min-width:30px;text-align:right;" title="time since last checked">${this._esc(it.age || '—')}</span>
        </div>`).join('');
    }
    return `
      <div class="res-side panel ow-panel">
        <div class="head">
          <span>Openings</span>
          <span class="side">${ow.enabled ? '◉ WATCH' : '○ OFF'}</span>
        </div>
        <div class="mem-sub">Doors &amp; windows with no contact sensor, read open / closed from the camera that sees them (#530). <span style="color:#28e07a">●</span> closed · <span style="color:#ffcf3f">●</span> open · <span style="color:#6b8294">●</span> unknown.</div>
        <div class="ow-list">${body}</div>
      </div>`;
  }

  _update3DTransform() { /* 2D isometric — no transform to apply */ }


  _wire3DDrag() {
    const scene = this.shadowRoot?.querySelector('#house3d-scene');
    if (!scene || scene._house3dWired) return;
    scene._house3dWired = true;
    scene.addEventListener('wheel', (e) => { if (this._viewLock && this._viewLock.residence) return; e.preventDefault(); this._zoomBy('residence', e.deltaY < 0 ? 1.15 : 1 / 1.15); }, { passive: false });
    // Lamps react on mousedown (capture): the SVG is re-rendered often, which can
    // swallow the click between press and release; it also keeps the drag from starting.
    const lampDown = (e) => {
      const hit = e.target.closest && e.target.closest('.lamp-hit');
      const pop = scene.querySelector('.lamp-pop');
      if (hit) { e.stopPropagation(); e.preventDefault(); const p = e.touches ? e.touches[0] : e; this._showLampPopover(hit.getAttribute('data-room'), p.clientX, p.clientY); return; }
      if (pop && !pop.hidden && !(e.target.closest && e.target.closest('.lamp-pop'))) pop.hidden = true;
    };
    scene.addEventListener('mousedown', lampDown, true);
    scene.addEventListener('touchstart', lampDown, { capture: true, passive: false });
    window.addEventListener('keydown', (e) => { if (e.key === 'Escape') { const pop = scene.querySelector('.lamp-pop'); if (pop) pop.hidden = true; } });
    let dragging = false, lastX = 0, startX = 0, startY = 0, axis = null, raf = null;
    const schedule = () => { if (!raf) raf = requestAnimationFrame(() => { raf = null; this._renderHouse3d(); }); };
    const pt = (e) => (e.touches && e.touches[0] ? e.touches[0] : e);
    const move = (e) => {
      if (!dragging) return;
      const p = pt(e);
      // On touch, decide the gesture's axis once: horizontal rotates the model,
      // vertical is a page scroll — so dragging up/down the phone never fights
      // the model, and a sideways drag never scrolls the page mid-rotation.
      if (axis === null) {
        const dx = Math.abs(p.clientX - startX), dy = Math.abs(p.clientY - startY);
        if (dx < 6 && dy < 6) return;          // too small to classify yet
        axis = dx >= dy ? 'x' : 'y';
        if (axis === 'y' && e.touches) { dragging = false; return; }  // touch: release to the page scroller
      }
      if (e.cancelable) e.preventDefault();    // horizontal → keep the page from scrolling
      this._house3dTheta -= (p.clientX - lastX) * 0.5;
      lastX = p.clientX;
      if (!e.touches) {                         // mouse: up/down tilts the camera
        const b = this._house3dPitch == null ? 30 : this._house3dPitch;
        this._house3dPitch = Math.max(5, Math.min(89, b + (p.clientY - (this._lastDragY == null ? p.clientY : this._lastDragY)) * 0.35));
      }
      this._lastDragY = p.clientY;
      schedule();
    };
    const up = () => {
      dragging = false; axis = null; scene.classList.remove('dragging');
      window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up);
      window.removeEventListener('touchmove', move); window.removeEventListener('touchend', up);
    };
    const down = (e) => {
      if (this._viewLock && this._viewLock.residence) return;   // #717: locked view ignores drag-rotation
      const p = pt(e);
      dragging = true; axis = null; startX = lastX = p.clientX; startY = p.clientY; this._lastDragY = p.clientY;
      scene.classList.add('dragging');
      window.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
      window.addEventListener('touchmove', move, { passive: false });   // non-passive: rotation can block scroll
      window.addEventListener('touchend', up);
    };
    scene.addEventListener('mousedown', (e) => { down(e); e.preventDefault(); });
    scene.addEventListener('touchstart', (e) => down(e), { passive: true });
  }

  // ---- Floor-plan real dimensions (v7.94.0) ----
  // Editor grid: a 50-unit major gridline = 10 ft, so 0.2 ft per unit. These
  // real per-room dimensions are the source the 3D structure is built from.
  _fpUnits() { return (this._data().config?.floor_plan_units === 'metric') ? 'metric' : 'imperial'; }
  _fpUnitLabel() { return this._fpUnits() === 'metric' ? 'm' : 'ft'; }
  _fpToReal(u) {
    const ft = (u || 0) * 0.2;
    return this._fpUnits() === 'metric' ? Math.round(ft * 0.3048 * 10) / 10 : Math.round(ft * 10) / 10;
  }
  _fpFromReal(v) {
    const ft = this._fpUnits() === 'metric' ? (v / 0.3048) : v;
    return Math.max(8, Math.round(ft / 0.2));
  }
  _fpDim(u) { return this._fpToReal(u) + (this._fpUnits() === 'metric' ? 'm' : "'"); }

  _renderFloorPlanEditor(d) {
    const plan = this._getEditingPlan();
    const floor = this._editorFloor || '1f';
    const floorData = plan[floor];
    if (!floorData) return '';

    let html = '';

    // Floor selector + address
    html += '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:8px;">';
    html += '<div class="floor-tabs">';
    for (const fk of Object.keys(plan)) {
      html += '<button class="floor-tab fp-ed-floor ' + (fk === floor ? 'active' : '') + '" data-ed-floor="' + fk + '">' + plan[fk].label + '</button>';
    }
    html += '</div>';
    html += '<div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;row-gap:6px;">';
    html += '<label class="ctrl" style="padding:5px 10px;font-size:9px;cursor:pointer;">Import BG <input type="file" accept="image/*" class="fp-import-img" style="display:none"/></label>';
    // Import a floor plan straight from a vacuum-robot map / dashboard image
    // entity — no manual upload (#405). Populated from jarvis/floorplan_sources.
    html += '<select class="fp-import-entity ctrl" title="Import a floor plan from a vacuum map or image entity" style="padding:5px 8px;font-size:9px;max-width:100%;min-width:0;flex:0 1 170px;"><option value="">Map/vacuum…</option></select>';
    html += '<button class="ctrl" id="fp-import-entity-btn" style="padding:5px 10px;font-size:9px;">Import Map</button>';
    // Auto-detect room SHAPES from the selected vacuum/map entity (#405 follow-up)
    // — segments the map's room colours into polygons you review, then Save.
    html += '<button class="ctrl" id="fp-detect-rooms-btn" title="Auto-detect room shapes from the selected vacuum/map entity" style="padding:5px 10px;font-size:9px;">Detect Rooms</button>';
    html += '<button class="ctrl" id="fp-export" style="padding:5px 10px;font-size:9px;">Export</button>';
    html += '<label class="ctrl" style="padding:5px 10px;font-size:9px;cursor:pointer;">Import <input type="file" accept=".json,application/json" class="fp-import-layout" style="display:none"/></label>';
    html += '<button class="ctrl" id="fp-add-room" style="padding:5px 10px;font-size:9px;">+ Add Room</button>';
    html += '<button class="ctrl" id="fp-add-lroom" title="Add an L-shaped room you can reshape corner-by-corner" style="padding:5px 10px;font-size:9px;">+ L Room</button>';
    html += '<button class="ctrl" id="fp-add-zone" style="padding:5px 10px;font-size:9px;margin-left:6px;">+ Outdoor Zone</button>';
    { const _pp = this._propertyPts(); const _has = _pp.length >= 3;
      html += '<button class="ctrl" id="fp-add-property" style="padding:5px 10px;font-size:9px;margin-left:6px;">' + (_has ? 'Clear Property' : '+ Property Line') + '</button>';
      if (_has) html += '<span class="fp-land-size" style="margin-left:8px;font-family:var(--font-mono);font-size:9px;color:#ffb85a;">Lot: ' + this._propertyArea(_pp) + '</span>'; }
    html += '<button class="ctrl" id="fp-units" style="padding:5px 10px;font-size:9px;">Units: ' + (this._fpUnits() === 'metric' ? 'Metric' : 'Imperial') + '</button>';
    { const _cfg = (this._data().config || {});
      html += '<label style="margin-left:10px;font-family:var(--font-mono);font-size:9px;color:var(--text-dim);letter-spacing:0.08em;display:flex;align-items:center;gap:5px;">HOUSE'
        + '<select class="ctrl" id="fp-home-type" style="padding:3px 6px;font-size:9px;">' + this._residenceStyleOptions(this._data()) + '</select></label>';
      html += '<label style="margin-left:6px;font-family:var(--font-mono);font-size:9px;color:var(--text-dim);letter-spacing:0.08em;display:flex;align-items:center;gap:5px;">ATTACHED'
        + '<select class="ctrl" id="fp-home-attached" style="padding:3px 6px;font-size:9px;">' + this._optsLabeled([['none','Detached'],['left','Semi — party wall left'],['right','Semi — party wall right'],['top','Semi — party wall top'],['bottom','Semi — party wall bottom'],['both','Terrace — both sides']], _cfg.home_attached ?? 'none') + '</select></label>';
      html += '<label style="margin-left:6px;font-family:var(--font-mono);font-size:9px;color:var(--text-dim);letter-spacing:0.08em;display:flex;align-items:center;gap:5px;">ROOF'
        + '<select class="ctrl" id="fp-home-roof" style="padding:3px 6px;font-size:9px;">' + this._optsLabeled(this._roofTypePairs(), _cfg.home_roof ?? '') + '</select></label>'; }
    html += '</div>';
    html += '</div>';

    // Instructions
    html += '<div style="font-size:9px;color:var(--text-dim);font-family:var(--font-mono);letter-spacing:0.06em;margin-bottom:6px;">DRAG to move · Bottom-right handle to resize · Right-click to delete · Click to select · select a room → ◇ Reshape for L-shapes · drag door/window markers onto any wall</div>';

    // Grundriss r4: map on the left, settings in a collapsible side column on the
    // right (sticky, independently scrollable) instead of stacked below the map.
    html += '<div class="fp-workbench"><div class="fp-main">';
    html += '<div class="nav-host"><div class="fp-3d-preview" id="fp-3d-preview">' + this._renderEditorPreview() + '</div>' + this._navOverlay('editor', 'editor3d') + '</div>';
    const _fpLocked = !!(this._viewLock && this._viewLock.editor);
    html += '<div class="fp-zoom-bar" style="display:flex;align-items:center;gap:8px;margin:4px 0 6px;flex-wrap:wrap;">'
      + '<button class="zoom-btn nav-lock' + (_fpLocked ? ' on' : '') + '" id="fp-lock" data-lock="1" data-zscope="editor"' +
        ' title="' + (_fpLocked ? 'View fixed — click to unlock (wheel/drag work again)' : 'Fix view — click to lock (wheel/drag zoom frozen)') + '">' +
        (_fpLocked ? '🔒' : '🔓') + '</button>'
      + '<button class="ctrl" id="fp-zoom-fit" style="padding:4px 10px;font-size:9px;">\u2922 Fit</button>'
      + '<button class="ctrl' + (this._fpEditMode ? ' warn' : '') + '" id="fp-pan-mode" style="padding:4px 10px;font-size:9px;" title="Edit mode: ON (orange) = drag moves rooms/zones/cameras \u00b7 OFF = Pan mode (drag pans the map, click selects)">\u270d Edit</button>'
      + '<span style="font-size:9px;color:var(--text-faint);font-family:var(--font-mono);">scroll to zoom · drag empty space to pan · ✍ Edit (orange) = move objects</span></div>';
    html += '<div class="fp-editor-canvas" id="fp-editor-canvas">';
    html += this._renderEditableSVG(plan, floor);
    const _satOv = this._satSettings();
    if (_satOv.enabled && Number.isFinite(_satOv.lat) && Number.isFinite(_satOv.lon)) {
      html += this._satOverlayHTML(_satOv);
    }
    html += '</div></div>';  // close .fp-main
    html += '<aside class="fp-side">'
      + this._fpSideSection('bg', 'BACKGROUND · IMPORTED PLAN', this._renderBgSection(floor))
      + this._fpSideSection('sat', 'SATELLITE · Esri World Imagery', this._renderSatSection(floor))
      + this._fpSideSection('openings', 'OPENINGS · Windows, Doors & Dormers', this._renderOpenings(floor))
      + this._fpSideSection('cameras', 'CAMERAS · Field of View', this._renderCameras(floor))
      + this._fpSideSection('entities', 'DEVICES ON PLAN', this._renderPlanEntities(floor))
      + '</aside></div>';  // close .fp-side + .fp-workbench

    // Selected room info
    html += '<div id="fp-selected-info" style="font-family:var(--font-mono);font-size:11px;color:var(--cyan);padding:8px 0;min-height:22px;letter-spacing:0.08em;"></div>';

    // Actions
    html += '<div style="display:flex;gap:8px;">';
    html += '<button class="ctrl primary" id="fp-save">Save Layout</button>';
    html += '<button class="ctrl" id="fp-reset">Reset Default</button>';
    html += '</div>';
    return html;
  }

  _optInEntityDatalist() {
    const states = this._hass?.states || {};
    return Object.keys(states).filter(eid => {
      const dom = eid.split('.')[0];
      return dom === 'binary_sensor' || dom === 'device_tracker' || dom === 'person' || dom === 'sensor';
    }).sort().map(eid =>
      `<option value="${this._esc(eid)}">${this._esc(this._entName(eid))}</option>`).join('');
  }
  _plList() {
    let incl = (this._data().config && this._data().config.pattern_include_entities) || [];
    if (!Array.isArray(incl)) { try { incl = JSON.parse(incl) || []; } catch (_) { incl = []; } }
    return incl;
  }
  async _plSave(incl) {
    await this._saveConfig('pattern_include_entities', JSON.stringify(incl));
    if (this._liveData && this._liveData.config) this._liveData.config.pattern_include_entities = incl;
    await this._fetchAndRender();   // re-fetch from backend + full re-render (matches toggles)
  }

  // Arrival-greeting doors: a selected list of door entity IDs, saved as a JSON
  // list (same round-trip as pattern_include_entities). The panel offers these as
  // a dropdown of door/entry/lock/cover entities + removable chips (#60).
  _greetDoorsList() {
    let ds = (this._data().config && this._data().config.arrival_greeting_doors) || [];
    if (!Array.isArray(ds)) { try { ds = JSON.parse(ds) || []; } catch (_) { ds = []; } }
    return ds;
  }
  async _greetDoorsSave(ds) {
    await this._saveConfig('arrival_greeting_doors', JSON.stringify(ds));
    if (this._liveData && this._liveData.config) this._liveData.config.arrival_greeting_doors = ds;
    await this._fetchAndRender();
  }
  _greetDoorChips() {
    const ds = this._greetDoorsList();
    return ds.length
      ? ds.map((e, i) => `<span class="pl-chip">${this._esc(this._entName(e))}<button class="greet-door-del" data-i="${i}" title="Remove">×</button></span>`).join('')
      : '<span class="pl-empty">No doors selected — the greeting stays off until you add one.</span>';
  }
  _exclArr(v) {
    if (!v) return [];
    if (Array.isArray(v)) return v;
    try { const j = JSON.parse(v); return Array.isArray(j) ? j : []; } catch (_) { return []; }
  }
  _allEntityDatalist() {
    const states = this._hass?.states || {};
    return Object.keys(states).sort().map(eid =>
      `<option value="${this._esc(eid)}">${this._esc(this._entName(eid))}</option>`).join('');
  }
  _domainDatalist() {
    const states = this._hass?.states || {};
    const doms = [...new Set(Object.keys(states).map(e => e.split('.')[0]))].sort();
    return doms.map(dm => `<option value="${this._esc(dm)}">${this._esc(dm)}</option>`).join('');
  }
  _labelDatalist() {
    const labels = (this._data() && this._data().available_labels) || [];
    return labels.map(l => `<option value="${this._esc(l.name)}">${this._esc(l.name)}</option>`).join('');
  }
  async _exclSave(key, arr) {
    await this._saveConfig(key, JSON.stringify(arr));
    if (this._liveData && this._liveData.config) this._liveData.config[key] = arr;
    await this._fetchAndRender();
  }
  _renderExcludedEntities(d) {
    const cfg = d.config || {};
    const ents = this._exclArr(cfg.excluded_entities);
    const doms = this._exclArr(cfg.excluded_domains);
    const labs = this._exclArr(cfg.excluded_labels);
    const chipRow = (arr, cls) => arr.length
      ? arr.map((e, i) => `<span class="pl-chip">${this._esc(e)}<button class="${cls}" data-i="${i}" title="Remove">\u00d7</button></span>`).join('')
      : '<span class="pl-empty">None.</span>';
    return `
      <div class="panel">
        <div class="head"><span>Excluded Entities</span><span class="side">SCOPE</span></div>
        <div class="appliance-intro">Entities you exclude are removed from JARVIS's awareness \u2014 presence detection, room routing, the observer and routine learning all skip them. Home Assistant still has the entity, and JARVIS can still control it if you ask for it by name. Use this to silence noise such as a virtual occupancy sensor another integration exposes, or lights and switches you don't want JARVIS reacting to.</div>
        <div class="pl-entities">
          <div class="pl-ehead">Exclude specific entities</div>
          <div class="pl-add"><input id="excl-ent-input" list="excl-ent-list" class="op-field pl-input" placeholder="type to find an entity\u2026" autocomplete="off"><datalist id="excl-ent-list">${this._allEntityDatalist()}</datalist><button class="ctrl" id="excl-ent-add">+ Add</button></div>
          <div class="pl-chips" id="excl-ent-chips">${chipRow(ents, 'excl-ent-del')}</div>
        </div>
        <div class="pl-entities">
          <div class="pl-ehead">Exclude whole domains <span class="pl-hint">e.g. light, switch \u2014 every entity in the domain</span></div>
          <div class="pl-add"><input id="excl-dom-input" list="excl-dom-list" class="op-field pl-input" placeholder="type a domain\u2026" autocomplete="off"><datalist id="excl-dom-list">${this._domainDatalist()}</datalist><button class="ctrl" id="excl-dom-add">+ Add</button></div>
          <div class="pl-chips" id="excl-dom-chips">${chipRow(doms, 'excl-dom-del')}</div>
        </div>
        <div class="pl-entities">
          <div class="pl-ehead">Exclude by label <span class="pl-hint">every entity carrying a Home Assistant label</span></div>
          <div class="pl-add"><input id="excl-lab-input" list="excl-lab-list" class="op-field pl-input" placeholder="type a label\u2026" autocomplete="off"><datalist id="excl-lab-list">${this._labelDatalist()}</datalist><button class="ctrl" id="excl-lab-add">+ Add</button></div>
          <div class="pl-chips" id="excl-lab-chips">${chipRow(labs, 'excl-lab-del')}</div>
        </div>
        <div class="cfg-row" style="margin-top:10px;border-top:1px solid rgba(255,255,255,0.08);padding-top:12px;">
          <label>Data retention (days) <span class="cfg-hint">cap how long raw observations (state changes, commands, chat, activity) are kept so the DB can't grow without limit — 0 keeps everything. Default 90; learning only uses the last week or two.</span></label>
          <input class="cfg-field cfg-num" type="number" min="0" max="3650" step="1" data-cfg-key="db_retention_days" value="${cfg.db_retention_days ?? ''}" placeholder="90">
        </div>
        <div class="cfg-row">
          <label>Flush learned source after (days) <span class="cfg-hint">learned routines live on once learned, so the raw state-changes that fed them can go sooner than chat/activity. 0 = use the retention above. Keep ≥ 30 so the miner isn't starved.</span></label>
          <input class="cfg-field cfg-num" type="number" min="0" max="3650" step="1" data-cfg-key="db_source_retention_days" value="${cfg.db_source_retention_days ?? ''}" placeholder="0">
        </div>
        <div class="cfg-row">
          <label>Database location <span class="cfg-hint">host the JARVIS .db files on another volume or network share (absolute path). Blank = default &lt;config&gt;/jarvis. Existing DBs are copied over on first use; applies after a restart.</span></label>
          <input class="cfg-field" type="text" data-cfg-key="db_storage_path" value="${this._esc(cfg.db_storage_path || '')}" placeholder="/mnt/share/jarvis">
        </div>
      </div>
`;
  }
  _roomAt(floor, x, y) {
    const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
    for (let i = 0; i < rooms.length; i++) {
      const r = rooms[i];
      if (r.type === 'stairs' || r.type === 'door') continue;
      if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) return r.name;
    }
    let best = null, bd = 1e18;
    rooms.forEach(r => { const cx = r.x + r.w / 2, cy = r.y + r.h / 2, d = (cx - x) * (cx - x) + (cy - y) * (cy - y); if (d < bd) { bd = d; best = r.name; } });
    return best || 'the area';
  }
  _openingDescriptions(floor) {
    const out = [];
    (this._elemsFor(floor) || []).forEach(e => {
      if (e.type === 'door' && (e.kind === 'cased' || e.kind === 'interior') && e.room) {
        out.push((e.kind === 'cased' ? 'cased opening at ' : 'interior door at ') + e.room);
      }
    });
    const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
    if (rooms.some(r => r.type === 'stairs')) out.push('open staircase');
    return out;
  }
  // FOV fallback for cameras with no (usable) manual — "China junk" included.
  // The cone needs the HORIZONTAL angle; manuals often quote the diagonal,
  // so the diagonal -> horizontal conversion lives next to the lens formula.
  // Pure functions — unit-tested by extraction (tests/unit/cam-fov.test.js).
  _camFovFromLens(focalMm, sensorWmm) {
    if (!isFinite(focalMm) || !isFinite(sensorWmm) || focalMm <= 0 || sensorWmm <= 0) return null;
    return 2 * Math.atan(sensorWmm / (2 * focalMm)) * 180 / Math.PI;
  }
  _camFovDiagToHorizontal(diagDeg, aspectW, aspectH) {
    if (!isFinite(diagDeg) || !isFinite(aspectW) || !isFinite(aspectH) || diagDeg <= 0 || diagDeg >= 180 || aspectW <= 0 || aspectH <= 0) return null;
    // tan(h/2) = tan(diag/2) * (sensor width / sensor diagonal)
    return 2 * Math.atan(Math.tan(diagDeg * Math.PI / 360) * aspectW / Math.hypot(aspectW, aspectH)) * 180 / Math.PI;
  }
  _renderCameras(floor) {
    const cams = this._camsFor(floor), uL = this._fpUnitLabel();
    const geo = cams.length ? this._planGeometry(floor) : null;
    const zoneNames = new Set((((this._getEditingPlan()[floor] || {}).rooms) || []).filter(r => r.type === 'outdoor').map(r => r.name));
    const rows = cams.map((c, i) => {
      const cov = geo ? this._computeCoverage(floor, c, geo) : {};
      const order = Object.keys(cov).sort((a, b) => cov[b] - cov[a]);
      const covLine = order.length
        ? '<div class="cam-cov">sees: ' + order.map(rn => '<span class="cam-cov-room' + (cov[rn] >= 0.7 ? ' full' : '') + (zoneNames.has(rn) ? ' zone' : '') + '">' + this._esc(rn) + ' ' + Math.round(cov[rn] * 100) + '%</span>').join(' \u00b7 ') + '</div>'
        : '<div class="cam-cov cam-cov-none">nothing in view \u2014 aim it, widen the FOV, or extend the range</div>';
      const row = '<div class="cam-row" data-ci="' + i + '">'
        + '<span class="cam-tag ' + (c.indoor === false ? 'out' : 'in') + '">CAM ' + (i + 1) + '</span>'
        + ' <select class="cam-field" data-cam="entity" data-ci="' + i + '" title="camera entity">' + this._cameraEntityOptions(c.entity || '') + '</select>'
        + ' <label class="cam-lbl">aim <input class="cam-field" data-cam="angle" data-ci="' + i + '" type="range" min="0" max="359" step="1" value="' + (c.angle != null ? c.angle : 270) + '" title="facing direction"></label>'
        + ' <label class="cam-lbl">FOV <input class="cam-field" data-cam="fov" data-ci="' + i + '" type="range" min="20" max="170" step="5" value="' + (c.fov != null ? c.fov : 90) + '" title="field-of-view width"></label>'
        + (c.fov_src && c.fov_src !== 'manual' ? ' <span class="cam-fov-src" title="FOV estimated (from ' + c.fov_src + ') — cones are advisory approximations">~est</span>' : '')
        + ' <button class="ctrl cam-fh-toggle" data-ci="' + i + '" title="FOV without a manual: lens calculator + presets">\ud83d\udccc FOV help</button>'
        + ' <label class="cam-lbl">range <input class="cam-field cam-num" data-cam="range" data-ci="' + i + '" type="number" min="5" step="5" value="' + this._fpToReal(c.range != null ? c.range : 55) + '" title="how far it sees (outdoor)"> ' + uL + '</label>'
        + ' <button class="cam-io ' + (c.indoor === false ? 'out' : 'in') + '" data-ci="' + i + '" title="indoor = bounded by walls, outdoor = by range">' + (c.indoor === false ? 'OUTDOOR' : 'INDOOR') + '</button>'
        + ' <button class="op-del cam-del" data-ci="' + i + '" title="Remove">\u00d7</button>'
        + '</div>';
      const cvg = c.coverage;
      const llmLine = (cvg && cvg.reason)
        ? '<div class="cam-cov-llm">' + ((cvg.covered && cvg.covered.length) ? '<span class="cam-cov-conf">\u2713 confirms ' + cvg.covered.map(r => this._esc(r)).join(', ') + '</span> \u2014 ' : '') + '<span class="cam-cov-reason">' + this._esc(cvg.reason) + '</span></div>'
        : '';
      return '<div class="cam-item">' + row + this._renderCamFovHelp(c, i) + covLine + llmLine + '</div>';
    }).join('');
    return '<div class="fp-cameras">'
      + '<div class="op-hint" style="margin-bottom:8px;">drop a camera, bind its entity, aim it \u00b7 drag the dot on the plan to move \u00b7 indoor sees until walls, outdoor by range \u00b7 right-click a dot to delete</div>'
      + '<div class="op-add"><button class="ctrl" id="cam-add">+ Camera</button>' + (cams.length ? '<button class="ctrl" id="cam-compute" title="AI: judge what each camera can confirm + describe it">Compute coverage</button>' : '') + '</div>'
      + (rows || '<div class="op-empty">No cameras placed on this floor yet \u2014 add one above.</div>')
      + '</div>';
  }
  // FOV helper (no manual needed): lens calculator, presets, and a
  // diagonal->horizontal converter for manual quotes. Collapsed by default;
  // which camera's panel is open survives re-renders via _camFovHelpOpen.
  _renderCamFovHelp(c, i) {
    const sensors = [
      { k: '5.6', label: '1/2.8\u2033 \u00b7 5.6 mm' },
      { k: '4.8', label: '1/3\u2033 \u00b7 4.8 mm' },
      { k: '5.3', label: '1/2.7\u2033 \u00b7 5.3 mm' },
      { k: '6.4', label: '1/2.5\u2033 \u00b7 6.4 mm' },
      { k: '7.7', label: '1/1.8\u2033 \u00b7 7.7 mm' },
    ];
    const lens = (c.fov_lens != null && isFinite(c.fov_lens)) ? c.fov_lens : 2.8;
    const sensor = (c.fov_sensor != null && isFinite(c.fov_sensor)) ? String(c.fov_sensor) : '5.6';
    const hLens = this._camFovFromLens(lens, parseFloat(sensor));
    const hDiag = this._camFovDiagToHorizontal(110, 16, 9);
    return '<div class="cam-fovhelp" data-ci="' + i + '"' + (this._camFovHelpOpen === i ? '' : ' hidden') + '>'
      + '<div class="op-hint" style="margin-bottom:6px;">No manual? The lens focal length is printed on the lens (e.g. \u201c2.8mm\u201d). Cones are advisory approximations \u2014 close is fine.</div>'
      + '<div class="fp-bg-row"><label class="cam-lbl">Lens <input class="cam-fh-lens" data-ci="' + i + '" type="number" step="0.1" min="1" value="' + lens + '"> mm</label>'
      + '<label class="cam-lbl">Sensor <select class="cam-fh-sensor" data-ci="' + i + '">' + sensors.map(s => '<option value="' + s.k + '"' + (s.k === sensor ? ' selected' : '') + '>' + s.label + '</option>').join('') + '</select></label>'
      + '<span class="cam-fh-out">\u2192 <b>' + (hLens != null ? Math.round(hLens * 10) / 10 : '\u2014') + '\u00b0</b> horizontal</span>'
      + '<button class="ctrl cam-fh-apply-lens" data-ci="' + i + '">Apply</button></div>'
      + '<div class="fp-bg-row"><button class="ctrl cam-fh-preset" data-mm="2.8" data-ci="' + i + '">Wide 2.8mm</button>'
      + '<button class="ctrl cam-fh-preset" data-mm="3.6" data-ci="' + i + '">Standard 3.6mm</button>'
      + '<button class="ctrl cam-fh-preset" data-mm="6" data-ci="' + i + '">Tele 6mm</button></div>'
      + '<div class="fp-bg-row"><label class="cam-lbl">Manual says diagonal <input class="cam-fh-diag" data-ci="' + i + '" type="number" step="1" min="20" max="170" value="110">\u00b0</label>'
      + '<label class="cam-lbl">Aspect <select class="cam-fh-aspect" data-ci="' + i + '"><option value="16:9">16:9</option><option value="4:3">4:3</option></select></label>'
      + '<span class="cam-fh-diag-out">\u2192 <b>' + (hDiag != null ? Math.round(hDiag * 10) / 10 : '\u2014') + '\u00b0</b> horizontal</span>'
      + '<button class="ctrl cam-fh-apply-diag" data-ci="' + i + '">Apply</button></div>'
      + '<div class="fp-bg-row"><button class="ctrl cam-fh-default" data-ci="' + i + '">No idea? Use default 100\u00b0 (estimated)</button></div>'
      + '</div>';
  }
  // Grundriss r4: collapsible side-panel section. Open state persists per key
  // in localStorage so a long openings/camera list can be folded away.
  _fpSideSection(key, title, body) {
    let open = true;
    try { open = window.localStorage.getItem('jarvis_fp_side_' + key) !== '0'; } catch (_) {}
    return '<details class="fp-side-sec" data-sec="' + key + '"' + (open ? ' open' : '') + '><summary>' + title + '</summary><div class="fp-sec-body">' + body + '</div></details>';
  }
  _bgTransforms() {
    try {
      const raw = this._data().config?.floor_plan_bg_transform;
      const t = typeof raw === 'string' ? JSON.parse(raw || '{}') : (raw || {});
      return (t && typeof t === 'object') ? t : {};
    } catch (_) { return {}; }
  }
  // Default placement for an imported plan: the rooms' bounding box (padded), in
  // plan units — NOT the viewBox, so wheel-zoom/pan can never rescale or shift
  // the image relative to the rooms (the old 100%-of-viewBox bug).
  _bgDefaultTransform(floor) {
    const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
    if (rooms.length) {
      let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      rooms.forEach(r => { x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y); x1 = Math.max(x1, r.x + (r.w || 0)); y1 = Math.max(y1, r.y + (r.h || r.d || 0)); });
      if (isFinite(x0) && isFinite(x1)) {
        const pad = Math.max(10, Math.max(x1 - x0, y1 - y0) * 0.08);
        return { x: Math.round(x0 - pad), y: Math.round(y0 - pad), w: Math.round((x1 - x0) + 2 * pad), h: Math.round((y1 - y0) + 2 * pad), rot: 0 };
      }
    }
    return { x: 0, y: 0, w: 320, h: 140, rot: 0 };
  }
  _bgTransform(floor) {
    const saved = this._bgTransforms()[floor];
    if (saved && isFinite(saved.x) && isFinite(saved.y) && saved.w > 0 && saved.h > 0)
      return { x: saved.x, y: saved.y, w: saved.w, h: saved.h, rot: isFinite(saved.rot) ? ((saved.rot % 360) + 360) % 360 : 0 };
    return this._bgDefaultTransform(floor);
  }
  async _saveBgTransform(floor, t) {
    const map = this._bgTransforms();
    if (t) map[floor] = t; else delete map[floor];
    const val = JSON.stringify(map);
    await this._hass.callWS({ type: 'jarvis/update_config', key: 'floor_plan_bg_transform', value: val });
    if (this._liveData && this._liveData.config) this._liveData.config.floor_plan_bg_transform = map;
  }

  // ---- Satellite background (Esri World Imagery, XYZ tiles) ----
  // Additive and opt-in (default OFF). Tiles are <image> elements in plan
  // units, so pan/zoom moves them for free like the imported background.
  // Display only: room/lot m² still come from the fixed 0.2 ft/unit plan
  // scale — `mpu` here only calibrates the satellite overlay itself.
  _satSettings() {
    let raw = this._data().config?.floor_plan_sat;
    let s = {};
    try { s = (typeof raw === 'string') ? (JSON.parse(raw || '{}') || {}) : (raw || {}); } catch (_) { s = {}; }
    if (!s || typeof s !== 'object') s = {};
    const num = (v) => { const n = parseFloat(v); return isFinite(n) ? n : null; };
    const rot = num(s.rot), mpu = num(s.mpu), op = num(s.opacity);
    const zoom = parseInt(s.zoom, 10);
    return {
      enabled: s.enabled === true,
      lat: num(s.lat), lon: num(s.lon),
      rot: rot == null ? 0 : ((rot % 360) + 360) % 360,
      mpu: (mpu != null && mpu > 0) ? mpu : 0.06096,
      zoom: (zoom >= 12 && zoom <= 19) ? zoom : 17,
      opacity: (op != null && op >= 0.1 && op <= 1) ? op : 0.85,
      ox: num(s.ox), oy: num(s.oy),
    };
  }
  async _saveSatSettings(s) {
    this._satTileKeyCache = null;
    const val = JSON.stringify(s);
    await this._hass.callWS({ type: 'jarvis/update_config', key: 'floor_plan_sat', value: val });
    if (this._liveData && this._liveData.config) this._liveData.config.floor_plan_sat = s;
  }
  // Robust house centre: median of the room centres. A bounding-box centre
  // is dragged off the house by huge lot/outdoor rooms (Garten, Strasse,
  // Vorgarten…), which are common on the ground floor; the median is not.
  _satHouseCentre(floor) {
    const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
    const pts = rooms.filter(r => r && isFinite(r.x) && isFinite(r.y))
      .map(r => ({ x: r.x + (r.w || 0) / 2, y: r.y + (r.h || r.d || 0) / 2 }));
    if (!pts.length) return null;
    const med = arr => { const a = arr.slice().sort((p, q) => p - q); const m = Math.floor(a.length / 2); return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };
    return { x: med(pts.map(p => p.x)), y: med(pts.map(p => p.y)) };
  }
  // Plan-unit origin: stored ox/oy, else the current floor's house centre.
  _satOrigin(floor) {
    const s = this._satSettings();
    if (Number.isFinite(s.ox) && Number.isFinite(s.oy)) return { x: s.ox, y: s.oy };
    return this._satHouseCentre(floor) || { x: 0, y: 0 };
  }
  // rot = plan rotation, degrees clockwise from north-up (rot 0: +x east, +y south).
  _satPlanToLatLon(dx, dy, s) {
    const r = s.rot * Math.PI / 180, m = s.mpu;
    const east = m * (dx * Math.cos(r) - dy * Math.sin(r));
    const north = m * (-dx * Math.sin(r) - dy * Math.cos(r));
    return { lat: s.lat + north / 111320, lon: s.lon + east / (111320 * Math.cos(s.lat * Math.PI / 180)) };
  }
  _satLatLonToPlan(lat, lon, s) {
    const r = s.rot * Math.PI / 180;
    const east = (lon - s.lon) * 111320 * Math.cos(s.lat * Math.PI / 180);
    const north = (lat - s.lat) * 111320;
    return { x: (east * Math.cos(r) - north * Math.sin(r)) / s.mpu, y: (-east * Math.sin(r) - north * Math.cos(r)) / s.mpu };
  }
  // Two-point similarity calibration (GIS control points). Given two plan
  // points (absolute plan coords, exact) and the SAME two physical features
  // as lat/lon, solve the full transform the renderer uses: rotation, mpu
  // and the origin's lat/lon. Pure function — no `this` — so it can be
  // unit-tested by extraction. Uses the same 111320 / cos(lat) convention as
  // _satPlanToLatLon, so the solved values round-trip through the tile
  // renderer. Returns null for degenerate input (coincident points).
  _satCalibSolve(p1, p2, g1, g2, org) {
    if (!p1 || !p2 || !g1 || !g2 || !org) return null;
    if (!isFinite(p1.x) || !isFinite(p1.y) || !isFinite(p2.x) || !isFinite(p2.y)) return null;
    if (!isFinite(g1.lat) || !isFinite(g1.lon) || !isFinite(g2.lat) || !isFinite(g2.lon)) return null;
    const dPlanX = p2.x - p1.x, dPlanY = p2.y - p1.y;
    const planLen = Math.hypot(dPlanX, dPlanY);
    if (!(planLen > 0)) return null;
    // g2 in local tangent-plane metres relative to g1 (same convention as
    // _satPlanToLatLon: 111320 m/deg, cos(lat) for longitude).
    const east = (g2.lon - g1.lon) * 111320 * Math.cos(g1.lat * Math.PI / 180);
    const north = (g2.lat - g1.lat) * 111320;
    const geoLen = Math.hypot(east, north);
    if (!(geoLen > 0)) return null;
    const mpu = geoLen / planLen;
    // Angle of the geo vector clockwise from east toward south (plan +y is
    // southward) minus the same angle of the plan vector => plan rotation.
    const rot = ((Math.atan2(-north, east) - Math.atan2(dPlanY, dPlanX)) * 180 / Math.PI + 360) % 360;
    const r = rot * Math.PI / 180;
    // Origin's geo position: p1 sits at plan offset (p1 - org); its geo
    // offset from the origin follows the same rotation/scale as the renderer.
    const dx1 = p1.x - org.x, dy1 = p1.y - org.y;
    const eastOff = mpu * (dx1 * Math.cos(r) - dy1 * Math.sin(r));
    const northOff = mpu * (-dx1 * Math.sin(r) - dy1 * Math.cos(r));
    const lat = g1.lat - northOff / 111320;
    const lon = g1.lon - eastOff / (111320 * Math.cos(g1.lat * Math.PI / 180));
    const warnings = [];
    if (geoLen < 8) warnings.push('short baseline (' + geoLen.toFixed(1) + ' m) — rotation is unreliable; pick features far apart');
    if (Math.abs(mpu - 0.06096) / 0.06096 > 0.15) warnings.push('derived mpu ' + mpu.toFixed(5) + ' differs >15% from the plan scale 0.06096 — the drawing is off-scale; the calibration still aligns the map');
    return { lat, lon, rot, mpu, baselineM: geoLen, warnings };
  }
  _satTileXY(lat, lon, z) {
    const n = Math.pow(2, z), la = Math.max(-85.05112878, Math.min(85.05112878, lat)) * Math.PI / 180;
    return { x: Math.floor(n * (lon + 180) / 360), y: Math.floor(n * (1 - Math.log(Math.tan(la) + 1 / Math.cos(la)) / Math.PI) / 2) };
  }
  _satTileNW(tx, ty, z) {
    const n = Math.pow(2, z);
    return { lon: tx / n * 360 - 180, lat: Math.atan(Math.sinh(Math.PI * (1 - 2 * ty / n))) * 180 / Math.PI };
  }
  // Tiles covering `vb` (plan units), as plan-space rectangles. The grid is
  // capped at 9x9 by lowering the zoom — never above the user's detail pick.
  _satTilesForVB(vb, floor) {
    const s = this._satSettings();
    if (!s.enabled || !Number.isFinite(s.lat) || !Number.isFinite(s.lon) || !vb || !(vb.w > 0) || !(vb.h > 0)) return { tiles: [], key: '' };
    const org = this._satOrigin(floor);
    // All four viewBox corners in lat/lon: with rotation the extremes are
    // NOT at the NW/SE plan corners — using only two left black triangles
    // at the other two corners.
    const corners = [
      this._satPlanToLatLon(vb.x - org.x, vb.y - org.y, s),
      this._satPlanToLatLon(vb.x + vb.w - org.x, vb.y - org.y, s),
      this._satPlanToLatLon(vb.x + vb.w - org.x, vb.y + vb.h - org.y, s),
      this._satPlanToLatLon(vb.x - org.x, vb.y + vb.h - org.y, s)
    ];
    // Zoomed in (viewBox smaller than the plan's room extent) -> allow
    // sharper tiles up to z19; at the fit view / zoomed out, cap at the
    // user's Detail pick so the tile count stays sane.
    let zMax = s.zoom;
    const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
    if (rooms.length) {
      let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      rooms.forEach(r => { x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y); x1 = Math.max(x1, r.x + (r.w || 0)); y1 = Math.max(y1, r.y + (r.h || r.d || 0)); });
      if (isFinite(x0) && isFinite(x1) && vb.w * vb.h < (x1 - x0) * (y1 - y0)) zMax = 19;
    }
    let z = zMax, a, b;
    do {
      const xs = [], ys = [];
      corners.forEach(c => { const t = this._satTileXY(c.lat, c.lon, z); xs.push(t.x); ys.push(t.y); });
      const x0 = Math.min(...xs), x1 = Math.max(...xs);
      const y0 = Math.min(...ys), y1 = Math.max(...ys);
      if ((x1 - x0 + 1) <= 9 && (y1 - y0 + 1) <= 9) { a = { x: x0, y: y0 }; b = { x: x1, y: y1 }; break; }
      z--;
    } while (z > 12);
    // Final normalization (also covers the z-floor exit above).
    a = { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y) };
    b = { x: Math.max(a.x, b.x), y: Math.max(a.y, b.y) };
    const tiles = [];
    for (let ty = a.y; ty <= b.y; ty++) {
      for (let tx = a.x; tx <= b.x; tx++) {
        const c = this._satTileNW(tx, ty, z);
        const p = this._satLatLonToPlan(c.lat, c.lon, s);
        const pE = this._satLatLonToPlan(c.lat, c.lon + 360 / Math.pow(2, z), s);
        const cS = this._satTileNW(tx, ty + 1, z);
        const pS = this._satLatLonToPlan(cS.lat, c.lon, s);
        tiles.push({
          // p is origin-RELATIVE (_satLatLonToPlan inverts _satPlanToLatLon,
          // which takes dx/dy from the origin) — the SVG is in ABSOLUTE plan
          // coords, so the tile must be drawn at p + org. Without this the
          // whole layer sat shifted by -org (and the Move-satellite drag,
          // which only changes ox/oy, never moved the image at all).
          x: p.x + org.x, y: p.y + org.y,
          w: Math.hypot(pE.x - p.x, pE.y - p.y),
          h: Math.hypot(pS.x - p.x, pS.y - p.y),
          // Esri REST API tile order is level/row/column (z/ty/tx) — NOT the
          // OGC XYZ z/x/y order. z/x/y loads a tile near lat -10, lon -61
          // (Amazon rainforest) instead of the house.
          url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/' + z + '/' + ty + '/' + tx
        });
      }
    }
    return { tiles, key: z + ':' + a.x + ',' + a.y + ':' + b.x + ',' + b.y + ':' + s.rot + ':' + org.x + ',' + org.y + ':' + s.mpu };
  }
  _satTilesInner(tiles, s) {
    let h = '';
    tiles.forEach(t => {
      h += '<g transform="translate(' + t.x.toFixed(2) + ' ' + t.y.toFixed(2) + ') rotate(' + (-s.rot).toFixed(2) + ')">'
        + '<image class="fp-sat-tile" x="0" y="0" width="' + t.w.toFixed(2) + '" height="' + t.h.toFixed(2) + '" href="' + t.url + '" opacity="' + s.opacity + '" preserveAspectRatio="none"/></g>';
    });
    return h;
  }
  _satLayerHTML(vb, floor) {
    const r = this._satTilesForVB(vb, floor);
    if (!r.tiles.length) return '';
    return '<g id="fp-sat-layer" class="fp-sat-layer" pointer-events="none">' + this._satTilesInner(r.tiles, this._satSettings()) + '</g>';
  }
  // Crosshair markers for the two-point calibration plan points picked so
  // far (state in this._satCalib). Rebuilt with every editor render, so they
  // survive pan/zoom and _rerenderFloorEditor.
  _satCalibMarkersHTML() {
    const c = this._satCalib;
    if (!c) return '';
    let h = '<g id="fp-sat-calib-markers" pointer-events="none">';
    const mark = (p, label) => {
      if (!p) return '';
      return '<g stroke="#ffd166" stroke-width="1.2" fill="none">'
        + '<circle cx="' + p.x + '" cy="' + p.y + '" r="4"/>'
        + '<path d="M ' + (p.x - 7) + ' ' + p.y + ' L ' + (p.x + 7) + ' ' + p.y + ' M ' + p.x + ' ' + (p.y - 7) + ' L ' + p.x + ' ' + (p.y + 7) + '"/>'
        + '<text x="' + (p.x + 9) + '" y="' + (p.y - 6) + '" fill="#ffd166" stroke="none" font-size="4" font-family="JetBrains Mono">' + label + '</text></g>';
    };
    h += mark(c.pA, 'A');
    h += mark(c.pB, 'B');
    return h + '</g>';
  }
  // Pan/zoom only touches the viewBox — rebuild just the tile group, and
  // only when the visible tile range actually changed.
  _refreshSatTiles(svgEl) {
    if (!svgEl || typeof svgEl.querySelector !== 'function') return;
    const g = svgEl.querySelector('#fp-sat-layer');
    if (!g) return;
    const vbAttr = svgEl.getAttribute('viewBox');
    if (!vbAttr) return;
    const p = vbAttr.split(/\s+/).map(Number);
    if (p.length < 4 || !p.every(isFinite)) return;
    const floor = this._editorFloor || '1f';
    const r = this._satTilesForVB({ x: p[0], y: p[1], w: p[2], h: p[3] }, floor);
    if (!r.tiles.length) { if (g.innerHTML) g.innerHTML = ''; return; }
    if (r.key && r.key === this._satTileKeyCache) return;
    this._satTileKeyCache = r.key;
    g.innerHTML = this._satTilesInner(r.tiles, this._satSettings());
  }
  // Grundriss r4: imported-plan controls live in the side column (opacity,
  // position/size, fit, delete) instead of a buried footer under the devices.
  _renderBgSection(floor) {
    let _op = parseFloat(this._data().config?.floor_plan_bg_opacity);
    if (!(isFinite(_op) && _op >= 0 && _op <= 1)) _op = 0.2;
    let hasBg = false;
    try { const b = this._data().config?.floor_plan_bg; const bd = typeof b === 'string' ? JSON.parse(b || '{}') : (b || {}); hasBg = !!bd[floor]; } catch (_) {}
    if (!hasBg) return '<div class="op-empty">No imported plan on this floor yet \u2014 use <b>Import BG</b> or <b>Import Map</b> (vacuum map) above.</div>'
      + '<div class="fp-bg-row"><label class="cam-lbl">Opacity <input id="fp-bg-op" type="range" min="0" max="1" step="0.05" value="' + _op + '" disabled> <span id="fp-bg-op-val">' + Math.round(_op * 100) + '%</span></label></div>';
    const t = this._bgTransform(floor);
    const num = (k, label) => '<label class="cam-lbl">' + label + ' <input class="op-field fp-bg-coord" data-bg="' + k + '" type="number" step="1" value="' + t[k] + '"></label>';
    return '<div class="op-hint" style="margin-bottom:8px;">Drag the image on the plan to move it, drag its corner handle to resize \u2014 it stays fixed to the rooms when you zoom/pan.</div>'
      + '<div class="fp-bg-coord-grid">' + num('x', 'X') + num('y', 'Y') + num('w', 'W') + num('h', 'H') + '</div>'
      + '<div class="fp-bg-row"><label class="cam-lbl">Opacity <input id="fp-bg-op" type="range" min="0" max="1" step="0.05" value="' + _op + '"> <span id="fp-bg-op-val">' + Math.round(_op * 100) + '%</span></label></div>'
      + '<div class="fp-bg-row"><label class="cam-lbl">Rotation <input id="fp-bg-rot" type="range" min="0" max="360" step="5" value="' + (t.rot || 0) + '"> <span id="fp-bg-rot-val">' + Math.round(t.rot || 0) + '\u00b0</span></label>'
      + '<button class="ctrl" id="fp-bg-rot-r" style="padding:5px 10px;font-size:9px;" title="Rotate 90\u00b0 clockwise">+90\u00b0 \u27f3</button></div>'
      + '<div class="fp-bg-row"><button class="ctrl" id="fp-bg-fit" style="padding:5px 10px;font-size:9px;">Fit to rooms</button>'
      + '<button class="ctrl" id="fp-bg-del" style="padding:5px 10px;font-size:9px;color:#ff8a8a;">\u2715 Delete imported plan</button></div>';
  }
  _renderSatSection(floor) {
    const s = this._satSettings();
    const org = this._satOrigin(floor);
    const dis = s.enabled ? '' : ' disabled';
    const needGeo = s.enabled && (!Number.isFinite(s.lat) || !Number.isFinite(s.lon));
    return '<div class="op-hint" style="margin-bottom:8px;">Esri World Imagery satellite background under the plan — align lat/lon/rotation so the house matches the plan. Display only: room sizes stay exactly as drawn.</div>'
      + '<div class="fp-bg-row"><label class="cam-lbl"><input type="checkbox" id="fp-sat-on"' + (s.enabled ? ' checked' : '') + '> Show satellite background</label></div>'
      + '<div class="fp-bg-coord-grid">'
      + '<label class="cam-lbl">Lat <input id="fp-sat-lat" class="op-field" type="number" step="0.0001" value="' + (s.lat != null ? s.lat : '') + '"></label>'
      + '<label class="cam-lbl">Lon <input id="fp-sat-lon" class="op-field" type="number" step="0.0001" value="' + (s.lon != null ? s.lon : '') + '"></label>'
      + '</div>'
      + '<div class="fp-bg-row"><button class="ctrl" id="fp-sat-home" style="padding:5px 10px;font-size:9px;">Use HA home coordinates</button>'
      + '<button class="ctrl" id="fp-sat-center" style="padding:5px 10px;font-size:9px;"' + dis + '>Origin = house center</button>'
      + '<button class="ctrl' + (this._satShiftMode ? ' warn' : '') + '" id="fp-sat-shift" style="padding:5px 10px;font-size:9px;"' + dis + ' title="Drag on the plan to shift the satellite background until the house matches">\u270b Move satellite</button>'
      + '<button class="ctrl' + (this._satCalib ? ' warn' : '') + '" id="fp-sat-calib" style="padding:5px 10px;font-size:9px;"' + dis + ' title="Align the map exactly: click two plan points and the same two features on the satellite image — rotation, scale and position are solved automatically">\ud83c\udfaf Calibrate · 2 points</button></div>'
      + this._renderSatCalib(floor)
      + '<div class="fp-bg-row"><label class="cam-lbl">Rotation <input id="fp-sat-rot" type="range" min="0" max="360" step="1" value="' + s.rot + '"' + dis + '> <span id="fp-sat-rot-val">' + Math.round(s.rot) + '\u00b0</span></label>'
      + '<button class="ctrl" id="fp-sat-rot-m15" style="padding:5px 8px;font-size:9px;"' + dis + ' title="Rotate 15° counter-clockwise">\u221215\u00b0</button>'
      + '<button class="ctrl" id="fp-sat-rot-p15" style="padding:5px 8px;font-size:9px;"' + dis + ' title="Rotate 15° clockwise">+15\u00b0</button>'
      + '<button class="ctrl" id="fp-sat-rot-0" style="padding:5px 8px;font-size:9px;"' + dis + ' title="North up">0\u00b0</button></div>'
      + '<div class="fp-bg-row"><label class="cam-lbl">Detail <select id="fp-sat-zoom" class="op-field"' + dis + '>' + [15, 16, 17, 18, 19].map(z => '<option value="' + z + '"' + (z === s.zoom ? ' selected' : '') + '>z' + z + '</option>').join('') + '</select></label>'
      + '<label class="cam-lbl">Opacity <input id="fp-sat-op" type="range" min="0.3" max="1" step="0.05" value="' + s.opacity + '"' + dis + '> <span id="fp-sat-op-val">' + Math.round(s.opacity * 100) + '%</span></label></div>'
      + '<div class="fp-bg-row"><label class="cam-lbl">m / plan unit <input id="fp-sat-mpu" class="op-field" type="number" step="0.001" min="0.001" value="' + s.mpu + '"' + dis + '></label>'
      + '<button class="ctrl" id="fp-sat-mpu-reset" style="padding:5px 10px;font-size:9px;"' + dis + ' title="Reset to the plan scale (0.2 ft per unit)">Plan scale 0.06096</button></div>'
      + '<div class="fp-bg-row" style="font-size:9px;color:var(--text-dim);font-family:var(--font-mono);">The plan itself is drawn at 0.06096 m/unit (0.2 ft) — only change this if your plan was drawn off-scale. A value ~14× larger zooms the satellite layer way out (forest instead of house).</div>'
      + (needGeo ? '<div class="fp-bg-row" style="font-size:9px;color:#ffb85a;font-family:var(--font-mono);">Enter lat/lon — or use HA home coordinates — then the satellite layer appears.</div>' : '')
      + '<div class="fp-bg-row" style="font-size:9px;color:var(--text-dim);font-family:var(--font-mono);">Origin at plan (' + org.x.toFixed(0) + ', ' + org.y.toFixed(0) + ') · Tiles load directly in your browser from Esri — no data goes to JARVIS. Attribution: Esri, Maxar, Earthstar Geographics.</div>';
  }
  // Solved transform for the current calibration picks, or null while
  // incomplete / degenerate. Shared by the review UI and the APPLY handler.
  _satCalibReview() {
    const c = this._satCalib;
    if (!c || !c.pA || !c.gA || !c.pB || !c.gB) return null;
    return this._satCalibSolve(c.pA, c.pB, c.gA, c.gB, this._satOrigin(this._editorFloor || '1f'));
  }
  // Calibration status in the sidebar: step instructions while picking,
  // the solved values + APPLY/CANCEL once both pairs are in.
  _renderSatCalib(floor) {
    const c = this._satCalib;
    if (!c) return '';
    const steps = [
      '1/4 — Click <b>plan point A</b> on the drawing (e.g. a house corner).',
      '2/4 — Click the <b>same feature</b> on the satellite image (the roof corner).',
      '3/4 — Click <b>plan point B</b> — far from A (opposite corner).',
      '4/4 — Click the <b>same feature B</b> on the satellite image.',
    ];
    let h = '<div class="fp-bg-row" style="border:1px solid #ffd166;padding:8px;">'
      + '<div style="font-size:9px;color:#ffd166;font-family:var(--font-mono);">🎯 CALIBRATING — the map moves, the house stays the anchor.</div>'
      + '<div style="font-size:9px;color:var(--text-dim);font-family:var(--font-mono);">' + steps[c.step] + '</div>';
    if (c.step >= 4) {
      const r = this._satCalibReview();
      if (!r) {
        h += '<div style="font-size:9px;color:#ff8a8a;font-family:var(--font-mono);">Could not solve (points too close together?). Pick again.</div>';
      } else {
        h += '<div style="font-size:9px;color:var(--text-dim);font-family:var(--font-mono);">Baseline ' + r.baselineM.toFixed(1) + ' m · rotation ' + r.rot.toFixed(1) + '° · mpu ' + r.mpu.toFixed(5) + ' m/unit · origin ' + r.lat.toFixed(6) + ', ' + r.lon.toFixed(6) + '</div>';
        r.warnings.forEach(w => { h += '<div style="font-size:9px;color:#ffb85a;font-family:var(--font-mono);">⚠ ' + w + '</div>'; });
        h += '<div class="fp-bg-row"><button class="ctrl primary" id="fp-sat-calib-apply" style="padding:5px 10px;font-size:9px;">✓ Apply calibration</button>'
          + '<button class="ctrl" id="fp-sat-calib-cancel" style="padding:5px 10px;font-size:9px;">✕ Cancel</button></div>';
      }
    } else {
      h += '<div class="fp-bg-row"><button class="ctrl" id="fp-sat-calib-cancel" style="padding:5px 10px;font-size:9px;">✕ Cancel</button></div>';
    }
    return h + '</div>';
  }
  _renderPlanEntities(floor) {
    const ents = this._entsFor(floor);
    const chips = ents.length
      ? ents.map((e, i) => '<span class="pl-chip">' + this._esc(this._entMarkerStyle(e.e).name) + '<button class="ent-del" data-ei="' + i + '" title="Remove">\u00d7</button></span>').join('')
      : '<span class="pl-empty">No devices placed on this floor yet.</span>';
    return '<div class="fp-entities">'
      + '<div class="op-hint" style="margin-bottom:8px;">add a device, then drag its pin on the plan \u00b7 tap a pin to open its controls</div>'
      + '<div class="pl-add"><input id="fp-ent-input" list="fp-ent-list" class="op-field pl-input" placeholder="type to find an entity\u2026" autocomplete="off"><datalist id="fp-ent-list">' + this._allEntityDatalist() + '</datalist><button class="ctrl" id="ent-add">+ Add</button></div>'
      + '<div class="pl-chips">' + chips + '</div>'
      + '</div>';
  }
  _mediaPlayerOptions(selected) {
    const states = this._hass?.states || {};
    const eids = Object.keys(states).filter(e => e.startsWith('media_player.')).sort();
    if (selected && !eids.includes(selected)) eids.unshift(selected);
    const opts = eids.map(e => {
      const st = states[e];
      const fn = (st && st.attributes && st.attributes.friendly_name) || e;
      return '<option value="' + this._esc(e) + '"' + (e === selected ? ' selected' : '') + '>' + this._esc(fn) + '</option>';
    }).join('');
    return '<option value="">\u2014 none \u2014</option>' + opts;
  }

  // \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  // Config pickers (9.244.0): dropdowns / type-to-search in place of the
  // free-text entity-id, enum and JSON Settings fields. Storage is UNCHANGED \u2014
  //   \u2022 single <select>/<input list> fields ride the generic cfg-field handler
  //     (they save a string, exactly like the old text inputs);
  //   \u2022 multi-selects (_renderEntityMulti / _renderEnumMulti) save a list, the
  //     same shape data-cfg-parse="csv" already produced;
  //   \u2022 map editors (_renderKvMap / _renderStreamsMap) save an object, the same
  //     shape data-cfg-parse="json" already produced.
  // So existing configs load into the pickers and keep round-tripping both ways.
  // Wiring lives in _wirePickers(), called from _wire().
  // \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500

  _ttsEntityOptions(selected, { auto = false, placeholder = '\u2014 none \u2014' } = {}) {
    const states = this._hass?.states || {};
    const sel = String(selected || '');
    const eids = Object.keys(states).filter(e => e.startsWith('tts.')).sort();
    if (sel && sel !== 'auto' && !eids.includes(sel)) eids.unshift(sel);
    const head = auto
      ? '<option value="auto"' + ((!sel || sel === 'auto') ? ' selected' : '') + '>Auto (pick per install)</option>'
      : '<option value=""' + (!sel ? ' selected' : '') + '>' + this._esc(placeholder) + '</option>';
    const opts = eids.map(e => '<option value="' + this._esc(e) + '"' + (e === sel ? ' selected' : '') + '>' + this._esc(this._entName(e)) + '</option>').join('');
    return head + opts;
  }

  _sttEntityOptions(selected, placeholder = '\u2014 auto (voice delegate / any stt.*) \u2014') {
    const states = this._hass?.states || {};
    const sel = String(selected || '');
    const eids = Object.keys(states).filter(e => e.startsWith('stt.')).sort();
    if (sel && !eids.includes(sel)) eids.unshift(sel);
    const opts = eids.map(e => '<option value="' + this._esc(e) + '"' + (e === sel ? ' selected' : '') + '>' + this._esc(this._entName(e)) + '</option>').join('');
    return '<option value=""' + (!sel ? ' selected' : '') + '>' + this._esc(placeholder) + '</option>' + opts;
  }

  // Generic "every entity of a domain" <option> list (domain e.g. "person",
  // "sensor", "media_player"), with a leading placeholder and the current value
  // kept visible even if its entity is missing from hass.states.
  _domainEntityOptions(domain, selected, placeholder) {
    const states = this._hass?.states || {};
    const pre = String(domain).endsWith('.') ? String(domain) : String(domain) + '.';
    const sel = String(selected || '');
    const eids = Object.keys(states).filter(e => e.startsWith(pre)).sort();
    if (sel && !eids.includes(sel)) eids.unshift(sel);
    const ph = placeholder != null ? placeholder : ('\u2014 ' + String(domain) + ' \u2014');
    const opts = eids.map(e => '<option value="' + this._esc(e) + '"' + (e === sel ? ' selected' : '') + '>' + this._esc(this._entName(e)) + '</option>').join('');
    return '<option value=""' + (!sel ? ' selected' : '') + '>' + this._esc(ph) + '</option>' + opts;
  }

  // A type-to-search datalist for an honorific free-text field: common forms of
  // address as suggestions, but any custom value (incl. a name) is still allowed.
  _honorificDatalist(id) {
    const common = ['sir', 'ma\u2019am', 'madam', 'boss', 'chief', 'captain', 'commander', 'doctor', 'professor'];
    return '<datalist id="' + id + '">' + common.map(h => '<option value="' + this._esc(h) + '"></option>').join('') + '</datalist>';
  }

  // Service (domain.service) type-to-search datalist, for action-map value fields.
  _serviceDatalist(id) {
    const svcs = (this._hass && this._hass.services) || {};
    const out = [];
    Object.keys(svcs).sort().forEach(dom => {
      Object.keys(svcs[dom] || {}).sort().forEach(s => out.push(dom + '.' + s));
    });
    return '<datalist id="' + id + '">' + out.map(s => '<option value="' + this._esc(s) + '"></option>').join('') + '</datalist>';
  }

  // A type-to-search datalist of common field/variable names for a payload-field
  // box: the usual names appear in the drop menu, but any custom variable name a
  // gateway uses is still allowed (the <input list=…> stays free-type). `names`
  // is the suggestion list; render it right after the matching input.
  _fieldNameDatalist(id, names) {
    return '<datalist id="' + id + '">'
      + (names || []).map(n => '<option value="' + this._esc(n) + '"></option>').join('')
      + '</datalist>';
  }

  // Coerce a stored list value (list, JSON string, or CSV string) to an array.
  _asList(v) {
    if (Array.isArray(v)) return v.slice();
    if (v == null || v === '') return [];
    if (typeof v === 'string') {
      const s = v.trim();
      if (s.startsWith('[')) { try { const j = JSON.parse(s); if (Array.isArray(j)) return j; } catch (_) { /* fall through */ } }
      return s.split(',').map(x => x.trim()).filter(Boolean);
    }
    return [];
  }

  // Coerce a stored map value (object, or JSON string) to a plain object.
  _asMap(v) {
    if (v && typeof v === 'object' && !Array.isArray(v)) return v;
    if (typeof v === 'string' && v.trim()) {
      try { const j = JSON.parse(v); if (j && typeof j === 'object' && !Array.isArray(j)) return j; } catch (_) { /* ignore */ }
    }
    return {};
  }

  // \u2500\u2500 Entity multi-select: type-to-search add + removable chips (saves a list) \u2500\u2500
  _renderEntityMulti(key, value, { domain = '', placeholder = 'type to find an entity\u2026' } = {}) {
    const arr = this._asList(value);
    const dlId = 'jx-dl-' + key;
    const states = this._hass?.states || {};
    const pre = domain ? (String(domain).endsWith('.') ? String(domain) : String(domain) + '.') : '';
    const cands = Object.keys(states).filter(e => !pre || e.startsWith(pre)).sort();
    const dl = '<datalist id="' + dlId + '">' + cands.map(e => '<option value="' + this._esc(e) + '">' + this._esc(this._entName(e)) + '</option>').join('') + '</datalist>';
    const chips = arr.length
      ? arr.map(e => '<span class="pl-chip">' + this._esc(this._entName(e)) + '<button class="jx-emdel" data-val="' + this._esc(e) + '" title="Remove">\u00d7</button></span>').join('')
      : '<span class="pl-empty">None.</span>';
    return '<div class="jx-emulti cfg-text" data-mkey="' + this._esc(key) + '"' + (domain ? ' data-mdomain="' + this._esc(domain) + '"' : '') + '>'
      + '<div class="pl-add"><input class="op-field pl-input jx-emadd-input" list="' + dlId + '" placeholder="' + this._esc(placeholder) + '" autocomplete="off">' + dl + '<button class="ctrl jx-emadd-btn" type="button">+ Add</button></div>'
      + '<div class="pl-chips jx-emchips">' + chips + '</div>'
      + '</div>';
  }

  // \u2500\u2500 Fixed-enum / area multi-select: toggle chips (saves a list) \u2500\u2500
  // Any stored value that isn't one of the given options is appended as its own
  // chip so an existing config is never silently hidden (and so toggling other
  // options can't drop it).
  _renderEnumMulti(key, options, value) {
    const selArr = this._asList(value).map(String);
    const sel = new Set(selArr);
    const known = new Set(options.map(([v]) => String(v)));
    const full = options.concat(selArr.filter(v => !known.has(v)).map(v => [v, v]));
    const chips = full.map(([v, label]) =>
      '<button type="button" class="area-chip jx-enum-opt' + (sel.has(String(v)) ? ' on' : '') + '" data-val="' + this._esc(v) + '">' + this._esc(label) + '</button>'
    ).join('');
    return '<div class="jx-enum cfg-text" data-mkey="' + this._esc(key) + '"><div class="area-chips">' + chips + '</div></div>';
  }

  // \u2500\u2500 Key \u2192 value map editor: rows of pickers (saves an object) \u2500\u2500
  _mapKeyControl(keyType, selected) {
    const sel = String(selected || '');
    if (keyType === 'satellite') {
      const sats = (this._data()?.config?.satellites) || [];
      const opts = sats.map(s => {
        const id = (s && (s.entity_id || s.id)) || s;
        const name = (s && (s.name || s.area)) || id;
        return '<option value="' + this._esc(id) + '"' + (String(id) === sel ? ' selected' : '') + '>' + this._esc(name) + '</option>';
      }).join('');
      return '<select class="jx-mk">' + '<option value="">\u2014 satellite \u2014</option>' + opts + '</select>';
    }
    if (keyType === 'camera') return '<select class="jx-mk">' + this._cameraEntityOptions(sel) + '</select>';
    if (String(keyType).startsWith('entity:')) {
      const dom = String(keyType).slice('entity:'.length);
      return '<select class="jx-mk">' + this._domainEntityOptions(dom, sel) + '</select>';
    }
    return '<input class="jx-mk op-field" type="text" value="' + this._esc(sel) + '" placeholder="name\u2026">';
  }

  _mapValControl(valType, selected) {
    const sel = String(selected == null ? '' : selected);
    if (valType === 'media_player') return '<select class="jx-mv">' + this._mediaPlayerOptions(sel) + '</select>';
    if (valType === 'camera') return '<select class="jx-mv">' + this._cameraEntityOptions(sel) + '</select>';
    if (String(valType).startsWith('entity:')) {
      const dom = String(valType).slice('entity:'.length);
      return '<select class="jx-mv">' + this._domainEntityOptions(dom, sel) + '</select>';
    }
    if (String(valType).startsWith('enum:')) {
      const opts = String(valType).slice('enum:'.length).split('|').filter(Boolean);
      const body = opts.map(o => '<option value="' + this._esc(o) + '"' + (o === sel ? ' selected' : '') + '>' + this._esc(o) + '</option>').join('');
      return '<select class="jx-mv">' + body + '</select>';
    }
    if (valType === 'number') return '<input class="jx-mv op-field" type="number" value="' + this._esc(sel) + '" placeholder="minutes\u2026" min="1">';
    if (valType === 'service') return '<input class="jx-mv op-field" type="text" list="jx-dl-services" value="' + this._esc(sel) + '" placeholder="domain.service\u2026" autocomplete="off">';
    if (valType === 'honorific') return '<input class="jx-mv op-field" type="text" list="jx-dl-honorific" value="' + this._esc(sel) + '" placeholder="sir / ma\u2019am / a name\u2026" autocomplete="off">';
    return '<input class="jx-mv op-field" type="text" value="' + this._esc(sel) + '" placeholder="value\u2026">';
  }

  _renderKvMap(key, value, { keyType = 'text', valType = 'text', addLabel = '+ Add', empty = 'None configured.' } = {}) {
    const obj = this._asMap(value);
    const keys = Object.keys(obj);
    let rows = keys.map(k =>
      '<div class="jx-map-row">' + this._mapKeyControl(keyType, k) + '<span class="jx-arrow">\u2192</span>' + this._mapValControl(valType, obj[k]) + '<button class="ctrl jx-mdel" type="button" title="Remove">\u00d7</button></div>'
    ).join('');
    if (!keys.length) rows = '<div class="jx-map-empty pl-empty">' + this._esc(empty) + '</div>';
    let extraDl = '';
    if (valType === 'service') extraDl += this._serviceDatalist('jx-dl-services');
    if (valType === 'honorific') extraDl += this._honorificDatalist('jx-dl-honorific');
    return '<div class="jx-map cfg-text" data-mkey="' + this._esc(key) + '" data-ktype="' + this._esc(keyType) + '" data-vtype="' + this._esc(valType) + '">'
      + '<div class="jx-map-rows">' + rows + '</div>'
      + extraDl
      + '<button class="ctrl jx-madd" type="button">' + this._esc(addLabel) + '</button>'
      + '</div>';
  }

  // \u2500\u2500 HD/SD stream sources: camera \u2192 ordered [{label, src}] (saves an object) \u2500\u2500
  _streamSubRow(s) {
    const label = (s && s.label) || '';
    const src = (s && s.src) || '';
    return '<div class="jx-stream-sub"><input class="jx-stream-label op-field" type="text" value="' + this._esc(label) + '" placeholder="label (HD)"><span class="jx-arrow">\u2192</span><select class="jx-stream-src">' + this._cameraEntityOptions(src) + '</select><button class="ctrl jx-stream-del" type="button" title="Remove stream">\u00d7</button></div>';
  }
  _streamCamRow(cam, streams) {
    const subs = (Array.isArray(streams) ? streams : []).map(s => this._streamSubRow(s)).join('');
    return '<div class="jx-stream-cam">'
      + '<div class="jx-stream-head"><select class="jx-stream-key">' + this._cameraEntityOptions(cam) + '</select><button class="ctrl jx-cam-del" type="button" title="Remove camera">\u00d7</button></div>'
      + '<div class="jx-stream-subs">' + subs + '</div>'
      + '<button class="ctrl jx-stream-add" type="button">+ Stream</button>'
      + '</div>';
  }
  _renderStreamsMap(key, value) {
    const obj = this._asMap(value);
    const cams = Object.keys(obj);
    let body = cams.map(c => this._streamCamRow(c, obj[c])).join('');
    if (!cams.length) body = '<div class="pl-empty">None configured \u2014 the live tile shows a single feed.</div>';
    return '<div class="jx-streams cfg-text" data-mkey="' + this._esc(key) + '"><div class="jx-streams-rows">' + body + '</div><button class="ctrl jx-cam-add" type="button">+ Camera</button></div>';
  }

  _announceSpeakerOptions(selected) {
    // Options for the Chat-tab "Say Something" speaker picker (#552/panel):
    // every media_player, configured announcement speakers (★) first, then
    // A→Z by friendly name. Blank value = broadcast to all.
    const states = this._hass?.states || {};
    const configured = Array.isArray(this._data()?.config?.announcement_speakers)
      ? this._data().config.announcement_speakers
      : [];
    const eids = Object.keys(states).filter(e => e.startsWith('media_player.')).sort((a, b) => {
      const ac = configured.includes(a) ? 0 : 1;
      const bc = configured.includes(b) ? 0 : 1;
      if (ac !== bc) return ac - bc;
      const an = (states[a]?.attributes?.friendly_name || a).toLowerCase();
      const bn = (states[b]?.attributes?.friendly_name || b).toLowerCase();
      return an.localeCompare(bn);
    });
    if (selected && !eids.includes(selected)) eids.unshift(selected);
    const opts = eids.map(e => {
      const st = states[e];
      const fn = (st && st.attributes && st.attributes.friendly_name) || e;
      const tag = configured.includes(e) ? ' ★' : '';
      return '<option value="' + this._esc(e) + '"' + (e === selected ? ' selected' : '') + '>' + this._esc(fn + tag) + '</option>';
    }).join('');
    return '<option value="">All announcement speakers (broadcast)</option>' + opts;
  }
  _renderModeBindings(d) {
    const areas = d.areasGrid || [];
    const labAreas = Array.isArray(d.config?.lab_areas) ? d.config.lab_areas : [];
    const movieArea = d.config?.movie_area || '';
    const chips = areas.length
      ? areas.map(a => '<button class="area-chip ' + (labAreas.includes(a.id) ? 'on' : '') + '" data-lab-area="' + this._esc(a.id) + '">' + this._esc(a.name) + '</button>').join('')
      : '<span class="mode-bind-empty">No rooms detected yet.</span>';
    const areaOpts = '<option value="">\u2014 none \u2014</option>' +
      areas.map(a => '<option value="' + this._esc(a.id) + '"' + (a.id === movieArea ? ' selected' : '') + '>' + this._esc(a.name) + '</option>').join('');
    return '<div class="mode-bindings">' +
      '<div class="mode-bind-head">MODE BINDINGS \u00b7 scope Lab &amp; Movie to specific rooms</div>' +
      '<div class="mode-bind-row"><label>Lab rooms <span class="mode-bind-sub">quiet only here</span></label><div class="area-chips" id="lab-area-chips">' + chips + '</div></div>' +
      '<div class="mode-bind-row"><label>Movie room</label><select class="cfg-field" data-cfg-key="movie_area">' + areaOpts + '</select></div>' +
      '<div class="mode-bind-row"><label>Movie player <span class="mode-bind-sub">optional</span></label><select class="cfg-field" data-cfg-key="movie_media_player">' + this._mediaPlayerOptions(d.config?.movie_media_player || '') + '</select></div>' +
      '<div class="mode-bind-row"><label>Movie dim %</label><input class="cfg-field cfg-num" type="number" min="0" max="100" step="5" data-cfg-key="movie_dim_pct" value="' + (d.config?.movie_dim_pct ?? '') + '" placeholder="15"></div>' +
      '</div>';
  }

  _renderRoutineLearning(d) {
    const doorsOn = !!(d.config && d.config.pattern_learn_doors);
    const presOn = !!(d.config && d.config.pattern_learn_presence);
    const btnsOn = !!(d.config && d.config.pattern_learn_buttons);
    const garageOn = !!(d.config && d.config.suggest_garage_confirmation);
    let incl = (d.config && d.config.pattern_include_entities) || [];
    if (!Array.isArray(incl)) { try { incl = JSON.parse(incl) || []; } catch (_) { incl = []; } }
    const chips = incl.length
      ? incl.map((e, i) => `<span class="pl-chip">${this._esc(e)}<button class="pl-del" data-i="${i}" title="Remove">\u00d7</button></span>`).join('')
      : '<span class="pl-empty">No specific entities added.</span>';
    return `
      <div class="panel">
        <div class="head"><span>Routine Learning</span><span class="side">PATTERNS</span></div>
        <div class="appliance-intro">JARVIS learns routines from device activity (lights, locks, thermostats\u2026) and skips noisy door/window and presence signals by default. Opt them in to build routines from them \u2014 for example, closing a garage door once a car is parked in its bay.</div>
        <div class="toggle-list">
          <div class="toggle-row">
            <span class="toggle-label">Learn doors &amp; windows</span>
            <span class="toggle-desc">Door, window and garage contact sensors</span>
            <button class="toggle-btn ${doorsOn ? 'on' : 'off'}" data-cfg-key="pattern_learn_doors" data-cfg-val="${doorsOn ? 'false' : 'true'}">${doorsOn ? 'ON' : 'OFF'}</button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Learn presence &amp; arrivals</span>
            <span class="toggle-desc">People and device trackers (home / away)</span>
            <button class="toggle-btn ${presOn ? 'on' : 'off'}" data-cfg-key="pattern_learn_presence" data-cfg-val="${presOn ? 'false' : 'true'}">${presOn ? 'ON' : 'OFF'}</button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Learn button &amp; remote presses</span>
            <span class="toggle-desc">Suggest "press &rarr; scene / action" automations</span>
            <button class="toggle-btn ${btnsOn ? 'on' : 'off'}" data-cfg-key="pattern_learn_buttons" data-cfg-val="${btnsOn ? 'false' : 'true'}">${btnsOn ? 'ON' : 'OFF'}</button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">&#9888; Confirmed garage/cover sequences</span>
            <span class="toggle-desc">Safety-sensitive: suggest "arrive &rarr; open, confirm, then close a cover" routines. Off by default; you still approve each one.</span>
            <button class="toggle-btn ${garageOn ? 'on' : 'off'}" data-cfg-key="suggest_garage_confirmation" data-cfg-val="${garageOn ? 'false' : 'true'}" data-confirm="This lets JARVIS SUGGEST automations that close a garage door or cover automatically once a confirmation sensor fires. Nothing installs without your explicit approval, and each suggestion is flagged safety-sensitive. Enable these suggestions?">${garageOn ? 'ON' : 'OFF'}</button>
          </div>
        </div>
        <div class="pl-entities">
          <div class="pl-ehead">Also learn specific entities <span class="pl-hint">for a skipped-domain entity you want as a routine trigger \u2014 e.g. a bay occupancy sensor</span></div>
          <div class="pl-add"><input id="pl-entity-input" list="pl-entity-list" class="op-field pl-input" placeholder="type to find an entity\u2026" autocomplete="off"><datalist id="pl-entity-list">${this._optInEntityDatalist()}</datalist><button class="ctrl" id="pl-add-entity">+ Add</button></div>
          <div class="pl-chips" id="pl-chips">${chips}</div>
        </div>
      </div>
`;
  }

  _renderOpenings(floor) {
    const els = this._elemsFor(floor), uL = this._fpUnitLabel();
    const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
    const anchorRooms = rooms.filter(r => r.type !== 'outdoor' && r.type !== 'stairs' && r.type !== 'door');
    const rsel = (e, i) => '<select class="op-field op-room" data-op="room" data-i="' + i + '" title="building/room whose wall holds this opening"><option value="">\u2014 footprint \u2014</option>' + anchorRooms.map(r => '<option value="' + this._esc(r.name) + '"' + (e.room === r.name ? ' selected' : '') + '>' + this._esc(r.name) + '</option>').join('') + '</select>';
    // Wall-edge picker: one option per edge of the anchor (room polygon or the
    // footprint rectangle). Labels show the outward direction so notch walls of
    // an L-shape and detached buildings are distinguishable.
    const esel = (e, i) => {
      const pts = this._anchorPts(rooms, e);
      if (!pts || pts.length < 2) return '';
      const sel = (Number.isInteger(e.edge) && e.edge >= 0 && e.edge < pts.length) ? e.edge : this._edgeForWall(pts, e.wall || 'front');
      const winding = this._polyWinding(pts), rect = pts.length === 4;
      const AR = ['\u2192', '\u2198', '\u2193', '\u2199', '\u2190', '\u2196', '\u2191', '\u2197'];
      const nm = ['Front', 'Right', 'Back', 'Left'];
      let o = '';
      for (let k = 0; k < pts.length; k++) {
        const n = this._edgeNormal(pts, k, winding);
        const ar = AR[((Math.round(Math.atan2(n.ny, n.nx) / (Math.PI / 4))) % 8 + 8) % 8];
        o += '<option value="' + k + '"' + (k === sel ? ' selected' : '') + '>' + (rect ? nm[k] : 'Wall ' + (k + 1)) + ' ' + ar + '</option>';
      }
      return '<select class="op-field" data-op="edge" data-i="' + i + '" title="which wall edge (drag the marker on the plan to pick)">' + o + '</select>';
    };
    const rows = els.map((e, i) => {
      const isD = e.type === 'dormer';
      const t = isD ? (e.slope === 'rear' ? 'REAR DORMER' : 'FRONT DORMER')
        : (e.type === 'window' ? (e.kind === 'interior' ? 'INT WINDOW' : 'WINDOW')
        : (e.kind === 'interior' ? 'INT DOOR' : (e.kind === 'cellar' ? 'CELLAR'
        : (e.kind === 'cased' ? 'CASED OPENING' : (e.kind === 'french' ? 'BALCONY DOOR' : 'EXT DOOR')))));
      // Every opening can anchor to any building/room's wall — pick the room
      // (or leave it on the whole footprint), then the edge — or just drag the
      // marker on the plan and it snaps to the nearest wall.
      const place = isD
        ? ('<select class="op-field" data-op="slope" data-i="' + i + '" title="roof slope"><option value="front"' + (e.slope !== 'rear' ? ' selected' : '') + '>Front slope</option><option value="rear"' + (e.slope === 'rear' ? ' selected' : '') + '>Rear slope</option></select>')
        : (rsel(e, i) + ' ' + esel(e, i));
      const kc = isD ? ' op-dormer' : (e.kind === 'interior' ? ' op-int' : (e.kind === 'cellar' ? ' op-cellar' : (e.kind === 'cased' ? ' op-cased' : '')));
      return '<div class="op-row" data-i="' + i + '">'
        + '<span class="op-type op-' + (isD ? 'dormer' : e.type) + kc + '">' + t + '</span>'
        + place
        + ' <input class="op-field op-pos" data-op="pos" data-i="' + i + '" type="range" min="0" max="1" step="0.02" value="' + (e.pos != null ? e.pos : 0.5) + '" title="position along the wall">'
        + (isD ? '' : ' <input class="op-field" data-op="w" data-i="' + i + '" type="number" min="1" step="0.5" value="' + this._fpToReal(e.w || 20) + '" style="width:46px"> ' + uL)
        + (e.kind === 'cased' ? ' <span class="op-cased-tag">open passage \u00b7 no sensor</span>' : ' <select class="op-field op-ent" data-op="entity" data-i="' + i + '" title="open/closed sensor">' + this._doorEntityOptions(e.entity || '') + '</select>')
        + ' <button class="op-del" data-i="' + i + '" title="Remove">\u00d7</button>'
        + '</div>';
    }).join('');
    const dBtns = floor === '2f' ? '<button class="ctrl" id="op-add-fdormer">+ Front Dormer</button><button class="ctrl" id="op-add-rdormer">+ Rear Dormer</button>' : '';
    return '<div class="fp-openings">'
      + '<div class="op-hint" style="margin-bottom:8px;">drag a marker on the plan and it snaps onto the nearest wall \u2014 incl. L-room notch walls and detached buildings \u00b7 or pick the room + wall edge below \u00b7 a balcony door is full-height glass \u00b7 a cased opening is a doorway with no door \u00b7 dormers on the 2nd floor</div>'
      + '<div class="op-add"><button class="ctrl" id="op-add-window">+ Window</button><button class="ctrl" id="op-add-intwindow">+ Interior Window</button><button class="ctrl" id="op-add-extdoor">+ Exterior Door</button><button class="ctrl" id="op-add-frenchdoor">+ Balcony Door</button><button class="ctrl" id="op-add-cellar">+ Cellar Door</button><button class="ctrl" id="op-add-intdoor">+ Interior Door</button><button class="ctrl" id="op-add-cased">+ Cased Opening</button>' + dBtns + '</div>'
      + (rows || '<div class="op-empty">No openings placed on this floor yet \u2014 add one above.</div>')
      + '</div>';
  }

  _renderEditableSVG(plan, floor) {
    const floorData = plan[floor];
    if (!floorData) return '';
    // Auto-fit the viewBox to the actual rooms (+ padding for edge window markers
    // and protruding dormers) so larger properties and edge elements aren't
    // clipped (v7.94.0). Drag uses getScreenCTM so it adapts to any viewBox.
    let vb = floorData.viewBox || '0 0 320 140';
    const _rms = floorData.rooms || [];
    if (_rms.length) {
      let ax0 = Infinity, ay0 = Infinity, ax1 = -Infinity, ay1 = -Infinity;
      _rms.forEach(r => {
        ax0 = Math.min(ax0, r.x); ay0 = Math.min(ay0, r.y);
        ax1 = Math.max(ax1, r.x + (r.w || 0)); ay1 = Math.max(ay1, r.y + (r.h || r.d || 0));
      });
      let _pp = []; try { _pp = this._propertyPts() || []; } catch (_) { _pp = []; }
      _pp.forEach(p => { ax0 = Math.min(ax0, p[0]); ay0 = Math.min(ay0, p[1]); ax1 = Math.max(ax1, p[0]); ay1 = Math.max(ay1, p[1]); });
      if (isFinite(ax0) && isFinite(ax1)) {
        // With a property boundary, the lot IS the workspace — frame it tightly so the
        // whole property (front/back/sides) is visible and zones drop anywhere on it.
        // Without one, keep a generous margin around the house to place zones.
        const pad = Math.max(120, Math.max(ax1 - ax0, ay1 - ay0) * 0.25);
        ax0 -= pad; ay0 -= pad; ax1 += pad; ay1 += pad;
        vb = ax0.toFixed(0) + ' ' + ay0.toFixed(0) + ' ' +
             Math.max(ax1 - ax0, 200).toFixed(0) + ' ' + Math.max(ay1 - ay0, 140).toFixed(0);
      }
    }

    if (this._editVB) { const _v = this._editVB; vb = _v.x + ' ' + _v.y + ' ' + _v.w + ' ' + _v.h; }   // user zoom/pan overrides auto-fit
    let svg = '<svg viewBox="' + vb + '" class="fp-svg fp-editor-svg" id="fp-editor-svg" style="width:100%;height:100%;background:rgba(0,5,10,0.9);border:1px solid var(--line);border-radius:var(--radius);cursor:crosshair;">';

    // Grid — 10px with 50px major lines
    svg += '<defs>';
    svg += '<pattern id="fp-grid-sm" width="10" height="10" patternUnits="userSpaceOnUse"><path d="M 10 0 L 0 0 0 10" fill="none" stroke="rgba(0,242,254,0.04)" stroke-width="0.2"/></pattern>';
    svg += '<pattern id="fp-grid-lg" width="50" height="50" patternUnits="userSpaceOnUse"><path d="M 50 0 L 0 0 0 50" fill="none" stroke="rgba(0,242,254,0.1)" stroke-width="0.3"/></pattern>';
    svg += '</defs>';
    // Grid spans the ACTUAL viewBox (negative coords included) so the front yard and
    // the yard beside the garage — which live at x<0 / y<0 — are on the grid too.
    const _vbp = vb.split(' ').map(Number);
    const _gx = _vbp[0], _gy = _vbp[1], _gw = _vbp[2], _gh = _vbp[3];
    svg += '<rect class="fp-grid-rect" x="' + _gx + '" y="' + _gy + '" width="' + _gw + '" height="' + _gh + '" fill="url(#fp-grid-sm)"/>';
    svg += '<rect class="fp-grid-rect" x="' + _gx + '" y="' + _gy + '" width="' + _gw + '" height="' + _gh + '" fill="url(#fp-grid-lg)"/>';

    // Satellite background (Esri World Imagery) — under the imported plan,
    // rooms and cones. Display only; no effect on plan geometry or m² math.
    try { svg += this._satLayerHTML({ x: _gx, y: _gy, w: _gw, h: _gh }, floor); } catch (_) {}
    // Two-point calibration markers (plan points picked so far).
    svg += this._satCalibMarkersHTML();

    // Axis labels across the whole viewBox
    for (let x = Math.ceil(_gx / 50) * 50; x < _gx + _gw; x += 50) {
      svg += '<text x="' + x + '" y="' + (_gy + 8) + '" fill="rgba(0,242,254,0.15)" font-size="3" font-family="JetBrains Mono">' + x + '</text>';
    }
    for (let y = Math.ceil(_gy / 50) * 50; y < _gy + _gh; y += 50) {
      svg += '<text x="' + (_gx + 2) + '" y="' + y + '" fill="rgba(0,242,254,0.15)" font-size="3" font-family="JetBrains Mono">' + y + '</text>';
    }

    // Background image
    const bgs = this._data().config?.floor_plan_bg;
    if (bgs) {
      try {
        const bgData = typeof bgs === 'string' ? JSON.parse(bgs) : bgs;
        if (bgData[floor]) {
          let _bgOp = parseFloat(this._data().config?.floor_plan_bg_opacity);
          if (!(isFinite(_bgOp) && _bgOp >= 0 && _bgOp <= 1)) _bgOp = 0.2;
          // Grundriss r4: fixed rectangle in PLAN units (draggable, resizable),
          // never 100% of the viewBox — zoom/pan used to rescale + shift it.
          const _bt = this._bgTransform(floor);
          svg += '<g transform="rotate(' + (_bt.rot || 0) + ' ' + (_bt.x + _bt.w / 2) + ' ' + (_bt.y + _bt.h / 2) + ')">'
            + '<image class="fp-bg-img" href="' + bgData[floor] + '" x="' + _bt.x + '" y="' + _bt.y + '" width="' + _bt.w + '" height="' + _bt.h + '" opacity="' + _bgOp + '" preserveAspectRatio="xMidYMid meet" style="cursor:move"/>'
            + '<rect class="fp-bg-handle" x="' + (_bt.x + _bt.w - 6) + '" y="' + (_bt.y + _bt.h - 6) + '" width="12" height="12" fill="#00f2fe" stroke="#0a0a0a" stroke-width="0.7" style="cursor:nwse-resize"/></g>';
        }
      } catch (_) {}
    }

    // Property boundary (the lot) — draw behind rooms; vertices are draggable.
    var _prop = [];
    try { _prop = this._propertyPts() || []; } catch (_) { _prop = []; }
    if (_prop.length >= 2) {
      var _ppath = _prop.map(function (p, k) { return (k ? 'L' : 'M') + p[0] + ' ' + p[1]; }).join(' ') + ' Z';
      svg += '<path class="fp-prop-path" d="' + _ppath + '" fill="rgba(255,180,90,0.03)" stroke="#ffb85a" stroke-width="1" stroke-dasharray="6 4" pointer-events="none"/>';
      for (var _vi = 0; _vi < _prop.length; _vi++) {
        var _a = _prop[_vi], _b = _prop[(_vi + 1) % _prop.length];
        svg += '<circle class="fp-prop-mid" data-prop-edge="' + _vi + '" cx="' + ((_a[0] + _b[0]) / 2) + '" cy="' + ((_a[1] + _b[1]) / 2) + '" r="2.2" fill="none" stroke="#ffb85a" stroke-width="0.7" opacity="0.5" style="cursor:copy"/>';
      }
      for (var _pi = 0; _pi < _prop.length; _pi++) {
        svg += '<circle class="fp-prop-vtx" data-prop-vtx="' + _pi + '" cx="' + _prop[_pi][0] + '" cy="' + _prop[_pi][1] + '" r="3" fill="#ffb85a" stroke="#0a0a0a" stroke-width="0.7" style="cursor:grab"/>';
      }
    }

    // Ghost of the floor directly below — a red footprint reference so this floor's
    // rooms can be kept within it (v7.94.0). Enclosed rooms only (not outdoor zones).
    var _below = this._floorBelow(floor), _belowRooms = [];
    if (_below) { try { _belowRooms = ((this._getEditingPlan()[_below] || {}).rooms || []).filter(function (r) { return r.type !== 'outdoor'; }); } catch (_) { _belowRooms = []; } }
    if (_belowRooms.length) {
      var _gbx = 1e9, _gby = 1e9;
      _belowRooms.forEach(function (r) {
        var gp = (r.points && r.points.length >= 3) ? r.points : [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.h], [r.x, r.y + r.h]];
        gp.forEach(function (p) { if (p[0] < _gbx) _gbx = p[0]; if (p[1] < _gby) _gby = p[1]; });
        svg += '<path d="' + gp.map(function (p, k) { return (k ? 'L' : 'M') + p[0] + ' ' + p[1]; }).join(' ') + ' Z" fill="none" stroke="rgba(255,90,90,0.45)" stroke-width="1" stroke-dasharray="4 3" pointer-events="none"/>';
      });
      svg += '<text x="' + _gbx.toFixed(1) + '" y="' + (_gby - 3).toFixed(1) + '" fill="rgba(255,120,120,0.85)" font-size="5" font-family="JetBrains Mono, monospace" pointer-events="none">\u2193 ' + _below.toUpperCase() + ' BELOW (stay within)</text>';
    }

    // Rooms
    for (let i = 0; i < (floorData.rooms || []).length; i++) {
      const rm = floorData.rooms[i];
      const colors = {room:'#00f2fe',bath:'#567685',stairs:'#0a7d94',door:'#ff9d2e',outdoor:'#00f5a0'};
      const c = colors[rm.type] || '#00f2fe';
      const _out = rm.type === 'outdoor';
      const fs = rm.w > 80 ? 7 : (rm.w > 50 ? 5.5 : (rm.w > 25 ? 4 : 3));
      if (_out || (rm.points && rm.points.length >= 3)) {
        const _zpts = this._zonePoints(rm);
        let _zcx = 0, _zcy = 0; _zpts.forEach(p => { _zcx += p[0]; _zcy += p[1]; }); _zcx /= _zpts.length; _zcy /= _zpts.length;
        svg += '<g class="fp-zone" data-zone-idx="' + i + '">';
        svg += '<path class="fp-zone-path" data-zone-idx="' + i + '" d="' + this._propPathD(_zpts) + '" fill="' + c + '" fill-opacity="0.06" stroke="' + c + '" stroke-width="1"' + (_out ? ' stroke-dasharray="4 3"' : '') + ' style="cursor:move"/>';
        svg += '<text x="' + _zcx.toFixed(1) + '" y="' + _zcy.toFixed(1) + '" text-anchor="middle" fill="' + c + '" font-size="' + fs + '" font-family="Orbitron, monospace" letter-spacing="0.3" pointer-events="none">' + rm.name.toUpperCase() + '</text>';
        for (let _vi = 0; _vi < _zpts.length; _vi++) { const _a = _zpts[_vi], _b = _zpts[(_vi + 1) % _zpts.length]; svg += '<circle class="fp-zone-mid" data-zone-idx="' + i + '" data-edge="' + _vi + '" cx="' + ((_a[0] + _b[0]) / 2) + '" cy="' + ((_a[1] + _b[1]) / 2) + '" r="2" fill="none" stroke="' + c + '" stroke-width="0.6" opacity="0.5" style="cursor:copy"/>'; }
        for (let _vi = 0; _vi < _zpts.length; _vi++) { svg += '<circle class="fp-zone-vtx" data-zone-idx="' + i + '" data-vtx="' + _vi + '" cx="' + _zpts[_vi][0] + '" cy="' + _zpts[_vi][1] + '" r="2.8" fill="' + c + '" stroke="#0a0a0a" stroke-width="0.6" style="cursor:grab"/>'; }
        svg += '</g>';
      } else {
      svg += '<g class="fp-drag-room" data-idx="' + i + '" style="cursor:move">';
      svg += '<rect x="' + rm.x + '" y="' + rm.y + '" width="' + rm.w + '" height="' + rm.h + '" rx="2" fill="' + (_out ? 'rgba(0,245,160,0.04)' : 'rgba(0,242,254,0.06)') + '" stroke="' + c + '" stroke-width="1"' + (_out ? ' stroke-dasharray="4 3"' : '') + ' class="fp-drag-rect"/>';
      svg += '<text x="' + (rm.x + rm.w/2) + '" y="' + (rm.y + rm.h/2 + 2) + '" text-anchor="middle" fill="' + c + '" font-size="' + fs + '" font-family="Orbitron, monospace" letter-spacing="0.3" pointer-events="none">' + rm.name.toUpperCase() + '</text>';
      if (rm.w > 30 && rm.h > 24) svg += '<text x="' + (rm.x + rm.w/2) + '" y="' + (rm.y + rm.h/2 + fs + 2.5) + '" text-anchor="middle" fill="' + c + '" opacity="0.6" font-size="' + (fs*0.72).toFixed(1) + '" font-family="JetBrains Mono, monospace" pointer-events="none">' + this._fpDim(rm.w) + ' \u00d7 ' + this._fpDim(rm.h) + '</text>';
      svg += '<rect x="' + (rm.x + rm.w - 8) + '" y="' + (rm.y + rm.h - 8) + '" width="8" height="8" fill="' + c + '" opacity="0.3" rx="1" class="fp-resize-handle" data-idx="' + i + '" style="cursor:nwse-resize"/>';
      svg += '</g>';
      }
    }

    // Labels
    for (const lbl of (floorData.labels || [])) {
      svg += '<text x="' + lbl.x + '" y="' + lbl.y + '" text-anchor="middle" fill="#1a3040" font-size="4" font-family="JetBrains Mono, monospace">' + lbl.text + '</text>';
    }

    // placed openings as wall markers (v7.94.0) — edge-anchored + draggable:
    // drag a marker and it snaps onto the nearest room edge, so openings land
    // on L-room notch walls and detached buildings, not just the bbox sides.
    var _els = (this._getEditingElements()[floor]) || [];
    if (_els.length && floorData.rooms && floorData.rooms.length) {
      var mnx = 1e9, mny = 1e9, mxx = -1e9, mxy = -1e9;
      floorData.rooms.forEach(function (r) { if (r.type === 'outdoor') return; mnx = Math.min(mnx, r.x); mny = Math.min(mny, r.y); mxx = Math.max(mxx, r.x + r.w); mxy = Math.max(mxy, r.y + r.h); });
      _els.forEach((e, i) => {
        if (e.type === 'dormer') {
          var dp = e.pos != null ? e.pos : 0.5, dcx = mnx + dp * (mxx - mnx), dcy = e.slope === 'rear' ? mxy : mny;
          svg += '<rect class="op-marker" data-op-marker="' + i + '" x="' + (dcx - 4) + '" y="' + (dcy - 3) + '" width="8" height="6" fill="#b06aff" opacity="0.9" rx="1.5" pointer-events="none"/>';
          return;
        }
        var a = this._openingAnchorRooms(floorData.rooms, e);
        if (!a) return;
        var w = e.w || 20;
        var col = e.type === 'window' ? '#00f2fe' : (e.kind === 'interior' ? '#5a7a8a' : (e.kind === 'cellar' ? '#c98a2a' : (e.kind === 'cased' ? '#78b9d7' : (e.kind === 'french' ? '#4fd4e0' : '#ffaa28'))));
        var deg = Math.atan2(a.uy, a.ux) * 180 / Math.PI;
        svg += '<g class="fp-op" data-op-i="' + i + '" transform="translate(' + a.x.toFixed(1) + ' ' + a.y.toFixed(1) + ') rotate(' + deg.toFixed(1) + ')" style="cursor:grab">'
          + '<rect class="op-marker" data-op-marker="' + i + '" x="' + (-w / 2) + '" y="-2" width="' + w + '" height="4" fill="' + col + '" opacity="0.9" rx="1"/>'
          + '<rect x="' + (-w / 2 - 2) + '" y="-5" width="' + (w + 4) + '" height="10" fill="#000" fill-opacity="0"/>'
          + '</g>';
      });
    }

    // Cameras — icon + FOV cone, clipped to walls (bleeds through openings).
    var _cams = [];
    try { _cams = this._camsFor(floor) || []; } catch (_) { _cams = []; }
    var _camGeo = _cams.length ? this._planGeometry(floor) : null;
    // Satellite on + property line drawn: split outdoor cones by the
    // property — red = cone beyond the line (overshoot), orange = inside.
    var _satOn = false, _propPts = [];
    try { var _ss = this._satSettings(); _satOn = _ss.enabled && Number.isFinite(_ss.lat) && Number.isFinite(_ss.lon); _propPts = this._propertyPts() || []; } catch (_) {}
    if (_satOn && _propPts.length >= 3) {
      svg += '<defs><clipPath id="fp-prop-clip"><polygon points="' + _propPts.map(function (p) { return p[0] + ',' + p[1]; }).join(' ') + '"/></clipPath></defs>';
    }
    for (var _ci = 0; _ci < _cams.length; _ci++) {
      var _cam = _cams[_ci], _out = _cam.indoor === false;
      var _d = this._clippedCone(_cam, _camGeo);
      svg += '<g class="fp-cam" data-cam-idx="' + _ci + '">';
      if (_out && _satOn && _propPts.length >= 3) {
        svg += '<path class="fp-cam-cone" d="' + _d + '" fill="rgba(255,80,80,0.10)" stroke="rgba(255,110,110,0.6)" stroke-width="0.7" pointer-events="none"/>'
          + '<path class="fp-cam-cone-in" d="' + _d + '" clip-path="url(#fp-prop-clip)" fill="rgba(255,170,60,0.16)" stroke="rgba(255,185,90,0.7)" stroke-width="0.7" pointer-events="none"/>';
      } else {
        svg += '<path class="fp-cam-cone" d="' + _d + '" fill="' + (_out ? 'rgba(255,170,60,0.10)' : 'rgba(255,80,80,0.10)') + '" stroke="' + (_out ? 'rgba(255,185,90,0.6)' : 'rgba(255,110,110,0.6)') + '" stroke-width="0.7" pointer-events="none"/>';
      }
      svg += '<circle class="fp-cam-dot" cx="' + _cam.x + '" cy="' + _cam.y + '" r="3.2" fill="' + (_out ? '#ffaa3c' : '#ff5a5a') + '" stroke="#fff" stroke-width="0.7" style="cursor:grab"/>'
        + '<text x="' + _cam.x + '" y="' + (_cam.y - 5) + '" text-anchor="middle" fill="' + (_out ? '#ffaa3c' : '#ff7a7a') + '" font-size="5" font-family="JetBrains Mono, monospace" pointer-events="none">' + (_ci + 1) + '</text>'
        + '</g>';
    }

    // Placed device pins — live state; drag to move, tap to control (v7.94.0).
    var _ents = [];
    try { _ents = this._entsFor(floor) || []; } catch (_) { _ents = []; }
    for (var _ei = 0; _ei < _ents.length; _ei++) {
      var _ent = _ents[_ei];
      if (!_ent || !_ent.e) continue;
      var _ms = this._entMarkerStyle(_ent.e);
      var _nm = _ms.name.length > 16 ? (_ms.name.slice(0, 15) + '\u2026') : _ms.name;
      svg += '<g class="fp-ent" data-ent-idx="' + _ei + '" data-ent-id="' + this._esc(_ent.e) + '" style="cursor:pointer">'
        + '<circle class="fp-ent-dot" cx="' + _ent.x + '" cy="' + _ent.y + '" r="3" fill="' + _ms.color + '" stroke="#0a0a0a" stroke-width="0.7"/>'
        + '<text class="fp-ent-nm" x="' + _ent.x + '" y="' + (_ent.y - 4) + '" text-anchor="middle" fill="' + _ms.color + '" font-size="3.4" font-family="JetBrains Mono, monospace" pointer-events="none">' + this._esc(_nm) + '</text>'
        + '<text class="fp-ent-val" x="' + _ent.x + '" y="' + (_ent.y + 6.5) + '" text-anchor="middle" fill="#9fb3c0" font-size="3" font-family="JetBrains Mono, monospace" pointer-events="none">' + this._esc(_ms.val) + '</text>'
        + '</g>';
    }

    svg += '</svg>';
    return svg;
  }



  _renderOnboarding(d) {
    const ob = d.onboarding;
    if (!ob || !ob.show) return '';
    const steps = ob.steps || [];
    const rows = steps.map(s => `
      <div class="ob-step ${s.done ? 'ob-done' : ''}">
        <span class="ob-check">${s.done ? '✓' : '○'}</span>
        <div class="ob-step-text">
          <div class="ob-step-label">${this._esc(s.label)}</div>
          <div class="ob-step-hint">${this._esc(s.hint)}</div>
        </div>
        ${s.jump ? `<button class="ob-step-go" data-ob-jump="${this._esc(s.jump)}" title="Go to this setting">→</button>` : ''}
      </div>`).join('');
    return `
      <div class="onboarding-card">
        <div class="ob-head">
          <div class="ob-title">Welcome — let's get JARVIS working for you</div>
          <button class="ob-dismiss" id="ob-dismiss" title="Dismiss">✕</button>
        </div>
        <div class="ob-sub">JARVIS is installed and its brain is online. A few quick steps unlock the rest — none are required, and you can talk to it right now.</div>
        <div class="ob-progress"><span>${ob.done_count}/${ob.total} done</span><i style="width:${Math.round((ob.done_count/ob.total)*100)}%"></i></div>
        <div class="ob-steps">${rows}</div>
        <div class="ob-actions">
          <button class="ob-go" data-tab-jump="settings">Open Settings →</button>
          <span class="ob-tip">Tip: try asking JARVIS <em>"what's the weather"</em> or <em>"is anything open in the house?"</em></span>
        </div>
      </div>`;
  }

  _html() {
    const d = this._data();
    const now = new Date();
    const hh = String(now.getHours()).padStart(2,"0");
    const mm = String(now.getMinutes()).padStart(2,"0");
    const ss = String(now.getSeconds()).padStart(2,"0");
    const days = ["SUN","MON","TUE","WED","THU","FRI","SAT"];
    const mons = ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"];

    const statusRow = (key, stateObj) => `
      <div class="status-row ${stateObj.level}">
        <span class="k"><span class="dot ${stateObj.level}"></span>${key}</span>
        <span class="v">${stateObj.state}</span>
      </div>`;

    // Capability icons + labels — option C: icons above text codes
    const CAP_ICONS = {
      sat:    '<svg viewBox="0 0 24 24"><path d="M12,2A3,3 0 0,1 15,5V11A3,3 0 0,1 12,14A3,3 0 0,1 9,11V5A3,3 0 0,1 12,2M19,11C19,14.53 16.39,17.44 13,17.93V21H11V17.93C7.61,17.44 5,14.53 5,11H7A5,5 0 0,0 12,16A5,5 0 0,0 17,11H19Z"/></svg>',
      spkr:   '<svg viewBox="0 0 24 24"><path d="M14,3.23V5.29C16.89,6.15 19,8.83 19,12C19,15.17 16.89,17.84 14,18.7V20.77C18,19.86 21,16.28 21,12C21,7.72 18,4.14 14,3.23M16.5,12C16.5,10.23 15.5,8.71 14,7.97V16C15.5,15.29 16.5,13.76 16.5,12M3,9V15H7L12,20V4L7,9H3Z"/></svg>',
      mmwave: '<svg viewBox="0 0 24 24"><path d="M5,17L9.5,12.5L13.5,16.5L17,13L21,17L19.59,18.41L17,15.83L13.5,19.33L9.5,15.33L5,19.83L3.59,18.41L5,17M5,10.5L9.5,6L13.5,10L17,6.5L21,10.5L19.59,11.91L17,9.33L13.5,12.83L9.5,8.83L5,13.33L3.59,11.91L5,10.5Z"/></svg>',
      cam:    '<svg viewBox="0 0 24 24"><path d="M17,10.5V7A1,1 0 0,0 16,6H4A1,1 0 0,0 3,7V17A1,1 0 0,0 4,18H16A1,1 0 0,0 17,17V13.5L21,17.5V6.5L17,10.5Z"/></svg>',
      light:  '<svg viewBox="0 0 24 24"><path d="M12,2A7,7 0 0,0 5,9C5,11.38 6.19,13.47 8,14.74V17A1,1 0 0,0 9,18H15A1,1 0 0,0 16,17V14.74C17.81,13.47 19,11.38 19,9A7,7 0 0,0 12,2M9,21A1,1 0 0,0 10,22H14A1,1 0 0,0 15,21V20H9V21Z"/></svg>',
      switch: '<svg viewBox="0 0 24 24"><path d="M17,7H7A5,5 0 0,0 2,12A5,5 0 0,0 7,17H17A5,5 0 0,0 22,12A5,5 0 0,0 17,7M17,15A3,3 0 0,1 14,12A3,3 0 0,1 17,9A3,3 0 0,1 20,12A3,3 0 0,1 17,15Z"/></svg>',
      lock:   '<svg viewBox="0 0 24 24"><path d="M12,17A2,2 0 0,0 14,15C14,13.89 13.1,13 12,13A2,2 0 0,0 10,15A2,2 0 0,0 12,17M18,8A2,2 0 0,1 20,10V20A2,2 0 0,1 18,22H6A2,2 0 0,1 4,20V10C4,8.89 4.9,8 6,8H7V6A5,5 0 0,1 12,1A5,5 0 0,1 17,6V8H18M12,3A3,3 0 0,0 9,6V8H15V6A3,3 0 0,0 12,3Z"/></svg>',
      climate:'<svg viewBox="0 0 24 24"><path d="M15,13V5A3,3 0 0,0 12,2A3,3 0 0,0 9,5V13A5,5 0 1,0 15,13M12,4A1,1 0 0,1 13,5V8H11V5A1,1 0 0,1 12,4Z"/></svg>',
      door:   '<svg viewBox="0 0 24 24"><path d="M12,3V6H7V18H12V21H19V3H12M17,19H13V18H15V6H13V5H17V19Z"/></svg>',
      leak:   '<svg viewBox="0 0 24 24"><path d="M12,20A6,6 0 0,1 6,14C6,10 12,3.25 12,3.25C12,3.25 18,10 18,14A6,6 0 0,1 12,20Z"/></svg>',
      alarm:  '<svg viewBox="0 0 24 24"><path d="M21,19V20H3V19L5,17V11C5,7.9 7.03,5.17 10,4.29C10,4.2 10,4.1 10,4A2,2 0 0,1 12,2A2,2 0 0,1 14,4C14,4.1 14,4.2 14,4.29C16.97,5.17 19,7.9 19,11V17L21,19M14,21A2,2 0 0,1 12,23A2,2 0 0,1 10,21"/></svg>',
    };
    const capLabel = (c) => c.toUpperCase();
    const capIcon  = (c) => CAP_ICONS[c] || '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/></svg>';

    const areaTile = (a) => {
      const caps = a.caps || [];
      const iconsRow = caps.length
        ? `<div class="area-caps">
             ${caps.slice(0, 5).map(c => `
               <div class="cap" title="${capLabel(c)}">
                 <span class="cap-icon">${capIcon(c)}</span>
                 <span class="cap-lbl">${capLabel(c)}</span>
               </div>
             `).join("")}
           </div>`
        : `<div class="area-caps"><div class="cap cap-empty"><span class="cap-lbl">—</span></div></div>`;
      const hasLights = (a.lights_total || 0) > 0;
      const lit = hasLights && (a.lights_on || 0) > 0;
      const ctlOn = (this._liveData && this._liveData.config && this._liveData.config.light_control_enabled) !== false;
      const lightCtl = hasLights
        ? `<button class="area-light ${lit ? 'on' : ''} ${ctlOn ? '' : 'static'}" data-light-area="${this._esc(a.id || '')}" data-area-name="${this._esc(a.name)}" title="${a.lights_on}/${a.lights_total} lights on${ctlOn ? ' — tap to toggle' : ''}">
             <span class="al-dot"></span>${lit ? 'ON' : 'OFF'}
           </button>`
        : '';
      // v7.94.0: temp/humidity readout + sparkline, when the area has a sensor.
      const spark = this._sparklines?.[a.id] || {};
      const tempSpark = spark.temp ? this._sparklineSvg(spark.temp, 'var(--cyan-dim)') : '';
      const humSpark = spark.humidity ? this._sparklineSvg(spark.humidity, 'var(--green)') : '';
      const readingsRow = (a.temp || a.humidity) ? `
        <div class="area-readings">
          ${a.temp ? `<span class="area-reading">${this._esc(a.temp)}${tempSpark}</span>` : ''}
          ${a.humidity ? `<span class="area-reading">${this._esc(a.humidity)}${humSpark}</span>` : ''}
        </div>` : '';
      return `
        <div class="area ${a.active ? 'active' : ''} ${a.bedroom ? 'bedroom' : ''}" data-area-id="${this._esc(a.id || '')}" tabindex="0" role="button" aria-label="${this._esc(a.name)} details">
          ${iconsRow}
          ${readingsRow}
          <div class="area-foot">
            <div class="area-name" title="${this._esc(a.name)}">${a.name}</div>
            ${lightCtl}
          </div>
        </div>`;
    };

    return `
<div class="app">

  <!-- MASTHEAD -->
  <div class="masthead">
    <button class="menu-btn" id="menu-btn" title="Menu" aria-label="Open sidebar">
      <svg viewBox="0 0 24 24"><path d="M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z"/></svg>
    </button>
    <div class="brand"><img class="brand-logo" src="/jarvis_panel_static/jarvis-logo.png" alt="" onerror="this.style.display='none'"/>J·A·R·V·I·S <span>// v${this._liveData?.version || '—'}</span><span class="status-badge ${this._liveData?.lockdown?.active ? 'alert' : ''}">[ STATUS: ${this._liveData?.lockdown?.active ? 'LOCKDOWN' : 'NOMINAL'} ]</span></div>
    <div class="greeting"><span id="greeting-text">${this._greeting()}</span>, <b>${this._esc(this._honorific())}</b></div>
    <div class="masthead-right">
      <div class="gsearch" id="gsearch">
        <input id="gsearch-input" class="gsearch-input" type="search" autocomplete="off" spellcheck="false"
               placeholder="Search entities & settings…" aria-label="Search entities and settings" />
        <div class="gsearch-results" id="gsearch-results" role="listbox" hidden></div>
      </div>
      <div class="clock">
        <div class="time" id="clock-time">${hh}:${mm}:${ss}</div>
        <div class="date" id="clock-date">${days[now.getDay()]} · ${String(now.getDate()).padStart(2,"0")} · ${mons[now.getMonth()]} · ${now.getFullYear()}</div>
      </div>
      <button class="lockdown-toggle ${this._liveData?.lockdown?.active ? 'on' : ''}" id="lockdown-btn"
        role="switch" aria-checked="${this._liveData?.lockdown?.active ? 'true' : 'false'}" aria-label="Lockdown"
        title="${this._liveData?.lockdown?.active ? 'Lockdown engaged — tap to lift' : 'Tap to engage lockdown'}">
        <span class="ld-switch" aria-hidden="true"><span class="ld-knob"></span></span>
        <span class="ld-label">LOCKDOWN</span>
        <span class="ld-state">${this._liveData?.lockdown?.active ? 'ARMED' : 'OFF'}</span>
      </button>
    </div>
  </div>

  <!-- TAB NAV -->
  <div class="tab-bar">
    <button class="tab ${this._currentTab === 'dashboard' ? 'active' : ''}" data-tab="dashboard">Command Center</button>
    <button class="tab ${this._currentTab === 'chat' ? 'active' : ''}" data-tab="chat">Chat</button>
    <button class="tab ${this._currentTab === 'residence' ? 'active' : ''}" data-tab="residence">Residence</button>
    <button class="tab ${this._currentTab === 'intrusion' ? 'active' : ''}" data-tab="intrusion">Intrusion</button>
    <button class="tab ${this._currentTab === 'faces' ? 'active' : ''}" data-tab="faces">Faces</button>
    <button class="tab ${this._currentTab === 'suggestions' ? 'active' : ''}" data-tab="suggestions">Suggestions</button>
    <button class="tab ${this._currentTab === 'settings' ? 'active' : ''}" data-tab="settings">Settings</button>
    <button class="tab ${this._currentTab === 'logs' ? 'active' : ''}" data-tab="logs">Logs</button>
    <button class="tab ${this._currentTab === 'memory' ? 'active' : ''}" data-tab="memory">Memory</button>
  </div>

  ${this._currentTab === 'dashboard' ? `
  <!-- ═══ DASHBOARD TAB ═══ -->

  ${this._renderOnboarding(d)}

  <!-- MAIN GRID -->
  <div class="grid">

    <!-- LEFT: STATUS -->
    <div class="c-status panel">
      <div class="head">
        <span>System Status</span>
        <span class="side">◉ LIVE</span>
      </div>
      <div class="status-list">
        ${statusRow("Observer",   d.observer)}
        ${statusRow("Sleep",      d.sleep)}
        ${statusRow("LLM Providers", d.llm_providers)}
        ${statusRow("Broadcast",  d.broadcast)}
        ${statusRow("Notify",     d.notify)}
        ${statusRow("Satellites", d.satellites)}
      </div>
      <div class="meta">
        Bedrooms <span>${d.bedrooms}</span><br>
        Areas Monitored <span>${d.areas}</span><br>
        Announcements Today <span>${d.announcements_today}</span><br>
        Uptime <span>${d.uptime}</span>
      </div>
      <div class="meta" id="cognitive-stats" style="margin-top:8px;border-top:1px solid var(--line);padding-top:8px;">
        <span style="color:var(--cyan);font-family:var(--font-display);font-size:9px;letter-spacing:0.2em;">COGNITIVE CORE</span><br>
        <span class="loading-cog" style="font-size:10px;color:var(--text-dim);">Loading...</span>
      </div>
    </div>

    <!-- CENTER: CAMERA WATCH — full width (residence now has its own tab) -->
    <div class="c-camera panel">
      <div class="head">
        <span>Camera Watch</span>
        <button class="cam-diag-btn" id="cam-diag-btn" title="Probe this camera's frame sources end-to-end">DIAG</button>
        <span class="side" id="cam-state">◉ LIVE</span>
      </div>
      <div class="cam-sel" id="cam-sel"></div>
      <div class="cam-quality" id="cam-quality"></div>
      <div class="cam-feed" id="cam-feed">
        <div class="cam-none">NO CAMERA SELECTED</div>
        <div class="cam-tag" id="cam-tag"></div>
        <div class="cam-vig"></div><div class="cam-scan"></div>
      </div>
      <div class="cam-strip" id="cam-strip"></div>
    </div>

    <!-- RIGHT: ACTIVITY -->
    <div class="c-log panel">
      <div class="head">
        <span>Activity Feed</span>
        <span class="side" id="activity-count">LAST ${d.activity.length}</span>
      </div>
      <input id="activity-search" class="log-search activity-search" type="text" placeholder="search…" autocomplete="off" value="${this._esc(this._activitySearch || '')}" />
      <div class="log" id="activity-feed">
        ${this._activityFiltered().rows.map(e => this._evtRowHtml(e)).join("")}
      </div>
    </div>

  </div>

  <!-- AREAS -->
  <div class="panel">
    <div class="head">
      <span>${this._t("Areas · {n} Registered", { n: d.areas })}</span>
      <span class="side">◉ ${this._t("{n} Occupied", { n: d.areasGrid.filter(a => a.active).length })}</span>
    </div>
    <div class="areas">
      ${d.areasGrid.map(areaTile).join("")}
    </div>
  </div>

  <!-- GOALS -->
  ${this._renderGoals(d)}

  <!-- QUICK ACTIONS (dashboard only — full settings in Settings tab) -->
  <div class="panel">
    <div class="head">
      <span>Quick Actions</span>
      <span class="side">CMD</span>
    </div>
    <div class="controls">
      <button class="ctrl primary" data-svc="jarvis.briefing" title="Speak a status briefing now — weather, calendar, overnight events, energy and any hazards.">Briefing</button>
      <button class="ctrl"         data-svc="jarvis.nap" data-svc-data='{"duration_minutes":30}' title="Mute JARVIS's non-critical announcements for 30 minutes. Does NOT change lights, blinds/covers, or locks — only quiets proactive speech. Safety alerts still come through.">Nap 30m</button>
      <button class="ctrl"         data-svc="jarvis.nap" data-svc-data='{"duration_minutes":60}' title="Mute JARVIS's non-critical announcements for 60 minutes. Does NOT change lights, blinds/covers, or locks — only quiets proactive speech. Safety alerts still come through.">Nap 60m</button>
      <button class="ctrl"         data-svc="jarvis.unshush" title="Cancel any active Nap/Shush and resume normal announcements immediately.">Unshush All</button>
      <button class="ctrl"         data-svc="jarvis.observer_status" title="Log a diagnostic dump of the observer's current state to the JARVIS log.">Status Dump</button>
      <button class="ctrl"         id="qa-run-analysis" title="Run a cognition/observer analysis pass now instead of waiting for the next scheduled one.">Analyze Now</button>
    </div>
    <div class="qa-result" id="qa-analysis-result"></div>
  </div>
  ` : ''}

  ${this._currentTab === 'residence' ? `
  <!-- ═══ RESIDENCE TAB ═══ -->
  <div class="res-tab">
    <div class="res-main panel floorplan-panel">
      <div class="head">
        <span>Residence Overview</span>
        <span class="side">◉ PRESENCE</span>
      </div>

      <!-- style template + floor controls -->
      <div class="res-controls">
        <div class="res-style">
          <label>HOME STYLE</label>
          <select class="res-style-sel" id="res-style-sel">
            ${this._residenceStyleOptions(d)}
          </select>
        </div>
        <div class="floor-tabs">
          <button class="floor-tab ${this._currentFloor === 'all' ? 'active' : ''}" data-floor="all">All</button>
          <button class="floor-tab ${this._currentFloor === '1f' ? 'active' : ''}" data-floor="1f">1st Floor</button>
          ${String(d.config?.home_stories ?? '1.5') !== '1' ? `<button class="floor-tab ${this._currentFloor === '2f' ? 'active' : ''}" data-floor="2f">2nd Floor</button>` : ''}
          ${(d.config?.has_basement !== false) ? `<button class="floor-tab ${this._currentFloor === 'bsmt' ? 'active' : ''}" data-floor="bsmt">Basement</button>` : ''}
          ${(((this._getFloorPlan() || {}).attic || {}).rooms || []).length ? `<button class="floor-tab ${this._currentFloor === 'attic' ? 'active' : ''}" data-floor="attic">Attic</button>` : ''}
        </div>
        <div class="res-overlays" title="Overlay live floor-plan layers on the 3D model">
          <button class="res-overlay-tog ${this._house3dShowDevices ? 'active' : ''}" data-overlay="devices" title="Show device pins (live state) on the model">◉ Devices</button>
          <button class="res-overlay-tog ${this._house3dShowCameras ? 'active' : ''}" data-overlay="cameras" title="Show camera coverage cones on the model">▲ Cameras</button>
        </div>
      </div>

      <div class="floorplan-wrap res-wrap-big" id="floorplan-wrap">
        <div class="house3d-scene iso-scene" id="house3d-scene">
          <div class="res-iso" id="res-iso"></div>
          ${this._navOverlay('residence')}
          <div class="res-callouts" id="res-callouts"></div>
          <div class="res-banner">
            <div class="res-banner-t">PROPERTY · <span id="res-addr">ADDRESS NOT SET</span></div>
            <div class="res-banner-s">SATELLITE + ARCHITECTURAL DATA MERGE</div>
          </div>
          <div class="res-stat">
            <div class="res-stat-i"><label>EST SQ FT</label><b id="res-sqft">—</b></div>
            <div class="res-stat-i"><label>BED / BATH</label><b id="res-bb">—</b></div>
            <div class="res-stat-i"><label>STYLE</label><b id="res-style-tag">—</b></div>
            <div class="res-stat-i"><label>OCCUPIED</label><b id="res-occ">—</b></div>
          </div>
        </div>
      </div>

      <div class="dom-info">
        <div class="dom-left">
          <div class="dom-name" id="dom-name">${d.dominantRoom.name}</div>
          <div class="dom-sub" id="dom-sub">${d.dominantRoom.subtitle}</div>
        </div>
        <div class="dom-gauges">
          ${this._domGauges(d.dominantRoom)}
        </div>
      </div>

      ${this._renderDoorMapping(d)}
    </div>

    <!-- mmWave presence overview (v7.94.0) -->
    <div class="res-side panel mmwave-panel">
      <div class="head">
        <span>mmWave Presence</span>
        <span class="side" id="mmwave-summary">◉ SCAN</span>
      </div>
      <div class="mem-sub">Live occupancy per room from presence / motion / mmWave sensors — the ground truth behind the floor-plan glow.</div>
      <div class="mmwave-list" id="mmwave-list">
        <div class="mmwave-empty">Reading sensors…</div>
      </div>
    </div>

    ${this._renderOpeningWatch(d)}
  </div>
  ` : ''}

  ${this._currentTab === 'faces' ? `
  <!-- ═══ FACES TAB (#140) ═══ -->
  <div class="faces-page">
    <div class="panel faces-panel">
      <div class="head">
        <span>Faces</span>
        <span class="side" id="faces-count">◉ WHITELIST</span>
      </div>
      <div class="mem-sub">Faces JARVIS recognizes from your vision backend — Frigate face recognition, or middleware like Double Take paired with external detectors such as CompreFace or DeepStack. JARVIS runs no face engine of its own; flag the people who live here as residents so it can tell a household member from a guest or an unknown face, and stand intrusion monitoring down when the person it sees is a resident. A recognized face that isn't a resident is a <b>guest</b> — the <code>jarvis_face_recognized</code> event carries that status (<code>relationship</code>: resident / guest / unknown) so your automations can treat household and visitors differently.</div>
      <div class="faces-add-row">
        <input class="cfg-field" id="faces-add-name" type="text" placeholder="Add a resident by name"/>
        <button class="btn primary" id="faces-add-btn">+ Add resident</button>
        <button class="btn" id="faces-refresh">⟳ Refresh</button>
      </div>
      <div class="faces-src-row">
        <label>Identity source</label>
        <select class="cfg-field" data-cfg-key="recognition_source">${this._optsLabeled([['both','Both (Double Take + Frigate)'],['frigate','Frigate only (sub_label)'],['doubletake','Double Take only']], d.config?.recognition_source || 'both')}</select>
      </div>
      <div class="mem-sub faces-llm-note">Which backend's face identities JARVIS trusts. A Frigate or Double Take recognition always <b>overrides</b> a best-effort LLM guess on the same camera.</div>
      <div class="faces-llm-row">
        <label>Best-effort face recognition <span class="faces-exp">EXPERIMENTAL</span></label>
        <button class="toggle-btn ${d.config?.llm_face_recognition ? 'on' : 'off'}" data-cfg-key="llm_face_recognition" data-cfg-val="${d.config?.llm_face_recognition ? 'false' : 'true'}">${d.config?.llm_face_recognition ? 'ON' : 'OFF'}</button>
      </div>
      <div class="mem-sub faces-llm-note">No dedicated face backend? With this on, JARVIS asks its own local vision model whether a camera frame matches a resident's <b>reference photo</b> (set one on each resident card below). It's a rough guess — results are clearly marked <b>LLM GUESS</b>, and this never disables intrusion alerts. For reliable recognition, use Frigate's native face recognition instead.</div>
      <div class="faces-llm-row">
        <label>Train from Frigate / Double Take <span class="faces-exp">EXPERIMENTAL</span></label>
        <button class="toggle-btn ${d.config?.llm_face_autotrain ? 'on' : 'off'}" data-cfg-key="llm_face_autotrain" data-cfg-val="${d.config?.llm_face_autotrain ? 'false' : 'true'}">${d.config?.llm_face_autotrain ? 'ON' : 'OFF'}</button>
      </div>
      <div class="mem-sub faces-llm-note">When Frigate or Double Take recognizes a resident with high confidence, JARVIS can auto-save that frame as their reference photo — so the best-effort matcher learns residents with no manual upload. Auto-saved photos are tagged <b>auto</b> and never overwrite one you set yourself; this feeds only the guess path above and never affects intrusion alerts.</div>
      <div class="faces-body" id="faces-body"><div class="mmwave-empty">Loading recognized faces…</div></div>
      <div class="voices-body" id="voices-body"></div>
    </div>
  </div>
  ` : ''}

  ${this._currentTab === 'settings' ? `
  <!-- ═══ SETTINGS TAB ═══ -->
  <div class="settings-page">

    <div class="settings-subnav">
      ${[
        ['general', 'General'], ['voice', 'Voice & Audio'],
        ['learning', 'Learning'], ['safety', 'Safety & Energy'],
        ['cameras', 'Cameras'], ['home', 'Home & Extras'],
        ['floorplan', 'Floor Plan'], ['governance', 'Governance'],
      ].map(([id, label]) => `<button class="settings-subnav-btn ${this._settingsSection === id ? 'active' : ''}" data-settings-section="${id}">${label}</button>`).join('')}
    </div>

    <div class="settings-grid">
      ${this._renderConfigParity(d)}
      ${this._renderAuditedSettings(d)}
      <!-- RESIDENCE / HOME -->
      <div class="panel">
        <div class="head">
          <span>Residence / Home</span>
          <span class="side">3D MODEL</span>
        </div>
        <div class="home-cfg">
          <div class="cfg-row">
            <label>Home type</label>
            <select class="cfg-field" data-cfg-key="residence_style">${this._residenceStyleOptions(d)}</select>
          </div>
          <div class="cfg-row">
            <label>Attached side <span class="cfg-sub">UK semi / terrace party wall</span></label>
            <select class="cfg-field" data-cfg-key="home_attached">${this._optsLabeled([['','Style default'],['none','Detached'],['left','Semi — party wall left'],['right','Semi — party wall right'],['top','Semi — party wall top'],['bottom','Semi — party wall bottom'],['both','Terrace — both sides']], d.config?.home_attached ?? '')}</select>
          </div>
          <div class="cfg-row">
            <label>Roof type <span class="cfg-sub">overrides the style's roof</span></label>
            <select class="cfg-field" data-cfg-key="home_roof">${this._optsLabeled(this._roofTypePairs(), d.config?.home_roof ?? '')}</select>
          </div>
          <div class="cfg-row">
            <label>Stories</label>
            <select class="cfg-field" data-cfg-key="home_stories">${this._opts(['1','1.5','2','3'], String(d.config?.home_stories ?? '1.5'))}</select>
          </div>
          <div class="cfg-row">
            <label>Garage bays</label>
            <select class="cfg-field" data-cfg-key="garage_bays">${this._opts(['0','1','2','3','4'], String(d.config?.garage_bays ?? '3'))}</select>
          </div>
          <div class="cfg-row">
            <label>Front dormers</label>
            <select class="cfg-field" data-cfg-key="dormers_front">${this._opts(['0','1','2','3'], String(d.config?.dormers_front ?? '2'))}</select>
          </div>
          <div class="cfg-row">
            <label>Rear dormers</label>
            <select class="cfg-field" data-cfg-key="dormers_rear">${this._opts(['0','1','2'], String(d.config?.dormers_rear ?? '1'))}</select>
          </div>
          <div class="cfg-row">
            <label>Chimney</label>
            <select class="cfg-field" data-cfg-key="chimney_side">${this._optsLabeled([['right','East / right'],['left','West / left'],['center','Center / ridge'],['none','None']], d.config?.chimney_side || 'right')}</select>
          </div>
          <div class="cfg-row">
            <label>Chimneys</label>
            <select class="cfg-field" data-cfg-key="chimney_count"${(d.config?.chimney_side || 'right') === 'none' ? ' disabled' : ''}>${(d.config?.chimney_side || 'right') === 'none' ? this._opts(['0'], '0') : this._opts(['1','2','3','4'], String(d.config?.chimney_count ?? '1'))}</select>
          </div>
          <div class="cfg-row">
            <label>Basement</label>
            <button class="toggle-btn ${(d.config?.has_basement !== false) ? 'on' : 'off'}" data-cfg-key="has_basement" data-cfg-val="${(d.config?.has_basement !== false) ? 'false' : 'true'}">${(d.config?.has_basement !== false) ? 'YES' : 'NO'}</button>
          </div>
          ${(d.config?.has_basement !== false) ? `
          <div class="cfg-row">
            <label>Cellar entrance</label>
            <select class="cfg-field" data-cfg-key="basement_entrance">${this._optsLabeled([['bulkhead','Exterior bulkhead'],['interior','Interior stairs (inside)']], d.config?.basement_entrance || 'bulkhead')}</select>
          </div>` : ''}
          <div class="cfg-row">
            <label>Bedrooms</label>
            <input class="cfg-field cfg-num" type="number" min="0" max="12" data-cfg-key="home_bedrooms" value="${d.config?.home_bedrooms ?? ''}" placeholder="3">
          </div>
          <div class="cfg-row">
            <label>Bathrooms</label>
            <input class="cfg-field cfg-num" type="number" min="0" max="12" step="0.5" data-cfg-key="home_bathrooms" value="${d.config?.home_bathrooms ?? ''}" placeholder="2">
          </div>
          <div class="cfg-row">
            <label>Square feet</label>
            <input class="cfg-field cfg-num" type="number" min="0" max="20000" step="50" data-cfg-key="floor_plan_sqft" value="${d.config?.floor_plan_sqft ?? ''}" placeholder="1800">
          </div>
          <div class="home-cfg-hint">Drives the Residence 3D model + property stats. Detailed room layout is edited in the floor-plan editor.</div>
        </div>
      </div>
      <!-- GENERAL -->
      <div class="panel">
        <div class="head">
          <span>General</span>
          <span class="side">CORE</span>
        </div>
        <div class="home-cfg" style="margin-bottom:10px;">
          <div class="cfg-row">
            <label>Panel language</label>
            <select id="ui-lang-select" class="cfg-field" data-cfg-key="ui_language">${this._optsLabeled([['auto','Auto (Home Assistant)'],['en','English'],['zh','中文（简体）'],['zh-hant','中文（繁體）'],['cs','Čeština'],['da','Dansk'],['de','Deutsch'],['es','Español'],['fr','Français'],['it','Italiano'],['nl','Nederlands'],['nb','Norsk bokmål'],['pl','Polski'],['pt','Português'],['pt-br','Português (Brasil)'],['ro','Română'],['ru','Русский'],['sk','Slovenčina'],['fi','Suomi'],['sv','Svenska'],['tr','Türkçe'],['uk','Українська']], d.config?.ui_language || 'auto')}</select>
          </div>
          <div class="cfg-row">
            <label>JARVIS speaks</label>
            <select class="cfg-field" data-cfg-key="output_language">${this._optsLabeled([['','Auto (Home Assistant)'],['en','English'],['zh','中文 (Chinese)'],['cs','Čeština (Czech)'],['da','Dansk (Danish)'],['nl','Nederlands (Dutch)'],['fi','Suomi (Finnish)'],['fr','Français (French)'],['de','Deutsch (German)'],['el','Ελληνικά (Greek)'],['he','עברית (Hebrew)'],['hu','Magyar (Hungarian)'],['id','Indonesia (Indonesian)'],['it','Italiano (Italian)'],['ja','日本語 (Japanese)'],['ko','한국어 (Korean)'],['nb','Norsk (Norwegian)'],['pl','Polski (Polish)'],['pt','Português (Portuguese)'],['ro','Română (Romanian)'],['ru','Русский (Russian)'],['sk','Slovenčina (Slovak)'],['es','Español (Spanish)'],['sv','Svenska (Swedish)'],['th','ไทย (Thai)'],['tr','Türkçe (Turkish)'],['uk','Українська (Ukrainian)'],['vi','Tiếng Việt (Vietnamese)']], d.config?.output_language || '')}</select>
          </div>
          <div class="mem-sub" style="margin-top:2px;">“Panel language” translates this dashboard. “JARVIS speaks” is the language of JARVIS's own briefings, camera analysis and announcements — set it when your Home Assistant runs in English but you want JARVIS in another language. Auto follows Home Assistant. A spoken request in another language is still answered in that language.</div>
        </div>
        <div class="toggle-list">
          <div class="toggle-row">
            <span class="toggle-label">Announcements</span>
            <span class="toggle-desc">Master switch — all proactive speech</span>
            <button class="toggle-btn ${(d.config?.announcements_enabled) ? 'on' : 'off'}"
              data-cfg-key="announcements_enabled"
              data-cfg-val="${(d.config?.announcements_enabled) ? 'false' : 'true'}">
              ${(d.config?.announcements_enabled) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Notifications only</span>
            <span class="toggle-desc">Mute speakers — proactive announcements go to your phone/text instead (incl. critical). No unsolicited speaker interruptions.</span>
            <button class="toggle-btn ${(d.config?.announce_notify_only) ? 'on' : 'off'}"
              data-cfg-key="announce_notify_only"
              data-cfg-val="${(d.config?.announce_notify_only) ? 'false' : 'true'}">
              ${(d.config?.announce_notify_only) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Sentinel</span>
            <span class="toggle-desc">Door/garage/lock-left-open alerts</span>
            <button class="toggle-btn ${(d.config?.sentinel_enabled) ? 'on' : 'off'}"
              data-cfg-key="sentinel_enabled"
              data-cfg-val="${(d.config?.sentinel_enabled) ? 'false' : 'true'}">
              ${(d.config?.sentinel_enabled) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Intrusion: breach only</span>
            <span class="toggle-desc">Treat interior motion as residents/pets &mdash; an intrusion is only investigated on a real breach (an exterior door/window/garage opening) or a person confirmed on a camera. Cuts motion false alarms. Turn off to also seed from bare motion while away/armed.</span>
            <button class="toggle-btn ${(d.config?.intrusion_breach_only !== false) ? 'on' : 'off'}"
              data-cfg-key="intrusion_breach_only"
              data-cfg-val="${(d.config?.intrusion_breach_only !== false) ? 'false' : 'true'}">
              ${(d.config?.intrusion_breach_only !== false) ? 'ON' : 'OFF'}
            </button>
          </div>
          ${this._escalationRows(d.config || {})}
          ${this._wellnessRows(d.config || {})}
          <div class="toggle-row">
            <span class="toggle-label">Observer</span>
            <span class="toggle-desc">AI event awareness (uses API)</span>
            <button class="toggle-btn ${(d.config?.observer_enabled) ? 'on' : 'off'}"
              data-cfg-key="observer_enabled"
              data-cfg-val="${(d.config?.observer_enabled) ? 'false' : 'true'}">
              ${(d.config?.observer_enabled) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Nighttime cover securing</span>
            <span class="toggle-desc">What JARVIS may close on its own at night once the house is asleep. <b>Doors, garage &amp; gate only</b> (default) secures perimeter openings but never rolls a motorized shutter/blind/shade down over a window or patio door you might need as a fire exit. <b>Every open cover</b> restores the old behaviour. <b>Never close covers</b> leaves them alone (locks still auto-lock). Excluded entities are never touched in any mode.</span>
            <select class="cfg-field" data-cfg-key="nighttime_lockdown_covers">${this._optsLabeled([['secure','Doors, garage &amp; gate only (default)'],['all','Every open cover (legacy)'],['off','Never close covers']], d.config?.nighttime_lockdown_covers || 'secure')}</select>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Cognition</span>
            <span class="toggle-desc">Local triage — sees all telemetry, gates cloud</span>
            <button class="toggle-btn ${(d.config?.cognition_enabled) ? 'on' : 'off'}"
              data-cfg-key="cognition_enabled"
              data-cfg-val="${(d.config?.cognition_enabled) ? 'false' : 'true'}">
              ${(d.config?.cognition_enabled) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Adaptive interruptions</span>
            <span class="toggle-desc">Interrupt less after recent alerts were dismissed as unneeded</span>
            <button class="toggle-btn ${(d.config?.adaptive_interruption_budget) ? 'on' : 'off'}"
              data-cfg-key="adaptive_interruption_budget"
              data-cfg-val="${(d.config?.adaptive_interruption_budget) ? 'false' : 'true'}">
              ${(d.config?.adaptive_interruption_budget) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Adaptive suggestions</span>
            <span class="toggle-desc">Tune the suggestion bar from how often past suggestions were useful</span>
            <button class="toggle-btn ${(d.config?.adaptive_suggestion_threshold) ? 'on' : 'off'}"
              data-cfg-key="adaptive_suggestion_threshold"
              data-cfg-val="${(d.config?.adaptive_suggestion_threshold) ? 'false' : 'true'}">
              ${(d.config?.adaptive_suggestion_threshold) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Adaptive awareness</span>
            <span class="toggle-desc">Tune the anticipation/anomaly bar from how welcome recent alerts were</span>
            <button class="toggle-btn ${(d.config?.adaptive_cognition_threshold) ? 'on' : 'off'}"
              data-cfg-key="adaptive_cognition_threshold"
              data-cfg-val="${(d.config?.adaptive_cognition_threshold) ? 'false' : 'true'}">
              ${(d.config?.adaptive_cognition_threshold) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Camera Watch</span>
            <span class="toggle-desc">Inspect doorbell presses (vision + event-media)</span>
            <button class="toggle-btn ${(d.config?.camera_auto_analyze) ? 'on' : 'off'}"
              data-cfg-key="camera_auto_analyze"
              data-cfg-val="${(d.config?.camera_auto_analyze) ? 'false' : 'true'}">
              ${(d.config?.camera_auto_analyze) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Analyze Motion Events</span>
            <span class="toggle-desc">Also inspect Frigate person/object detections, not just doorbell presses (needs Camera Watch on)</span>
            <button class="toggle-btn ${(d.config?.camera_auto_analyze_motion) ? 'on' : 'off'}"
              data-cfg-key="camera_auto_analyze_motion"
              data-cfg-val="${(d.config?.camera_auto_analyze_motion) ? 'false' : 'true'}">
              ${(d.config?.camera_auto_analyze_motion) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Analyze HA motion (no NVR)</span>
            <span class="toggle-desc">No Frigate/Nest? A Home Assistant motion/occupancy sensor firing silently analyzes the camera covering that room — so best-effort face recognition &amp; scene learning work on plain cameras. Throttled per camera; no spoken alerts.</span>
            <button class="toggle-btn ${(d.config?.camera_motion_vision) ? 'on' : 'off'}"
              data-cfg-key="camera_motion_vision"
              data-cfg-val="${(d.config?.camera_motion_vision) ? 'false' : 'true'}">
              ${(d.config?.camera_motion_vision) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Camera alerts</span>
            <span class="toggle-desc">When auto reviews speak aloud. Everything is still analyzed &amp; logged — this only gates what's announced. Intrusion alerts are always spoken.</span>
            <select class="cfg-field" data-cfg-key="camera_alert_level">${this._optsLabeled([['off','Off — observe only'],['urgent','Urgent only (default)'],['important','Important — + deliveries'],['all','Everything notable']], d.config?.camera_alert_level || 'urgent')}</select>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Property-only scope</span>
            <span class="toggle-desc">Auto reviews consider only what happens on your property — the home and its own yard, driveway, path, porch &amp; entryways. Activity beyond the property line (the street, sidewalk, a neighbour, passing traffic) is ignored, so a street-facing camera won't narrate the public road. Turn off to also watch public areas. A manual "analyze" always reports the whole frame.</span>
            <button class="toggle-btn ${(d.config?.camera_property_scope_only !== false) ? 'on' : 'off'}"
              data-cfg-key="camera_property_scope_only"
              data-cfg-val="${(d.config?.camera_property_scope_only !== false) ? 'false' : 'true'}">
              ${(d.config?.camera_property_scope_only !== false) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Package Watch</span>
            <span class="toggle-desc">Detect packages &amp; mail at the door</span>
            <button class="toggle-btn ${(d.config?.package_detection) ? 'on' : 'off'}"
              data-cfg-key="package_detection"
              data-cfg-val="${(d.config?.package_detection) ? 'false' : 'true'}">
              ${(d.config?.package_detection) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Visitor Learning</span>
            <span class="toggle-desc">Silently learn from person events — never spoken</span>
            <button class="toggle-btn ${(d.config?.visitor_learning) ? 'on' : 'off'}"
              data-cfg-key="visitor_learning"
              data-cfg-val="${(d.config?.visitor_learning) ? 'false' : 'true'}">
              ${(d.config?.visitor_learning) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Rich Reasoning</span>
            <span class="toggle-desc">Cloud-first judgment for medium+ events</span>
            <button class="toggle-btn ${(d.config?.rich_reasoning) ? 'on' : 'off'}"
              data-cfg-key="rich_reasoning"
              data-cfg-val="${(d.config?.rich_reasoning) ? 'false' : 'true'}">
              ${(d.config?.rich_reasoning) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Direct Reasoning</span>
            <span class="toggle-desc">On = skip JARVIS's local classification and send chat input straight to the reasoning agent. For installs that front JARVIS with their own agent (#469); off keeps the zero-API local engine primary</span>
            <button class="toggle-btn ${(d.config?.direct_reasoning) ? 'on' : 'off'}"
              data-cfg-key="direct_reasoning"
              data-cfg-val="${(d.config?.direct_reasoning) ? 'false' : 'true'}">
              ${(d.config?.direct_reasoning) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Light Control</span>
            <span class="toggle-desc">Off = still show which rooms have lights on, but disable toggling from the dashboard</span>
            <button class="toggle-btn ${(d.config?.light_control_enabled !== false) ? 'on' : 'off'}"
              data-cfg-key="light_control_enabled"
              data-cfg-val="${(d.config?.light_control_enabled !== false) ? 'false' : 'true'}">
              ${(d.config?.light_control_enabled !== false) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Appliance Power Guessing</span>
            <span class="toggle-desc">Off = only announce appliances with native sensors or ones you've mapped (no guessing from the power meter)</span>
            <button class="toggle-btn ${(d.config?.appliance_power_guessing) ? 'on' : 'off'}"
              data-cfg-key="appliance_power_guessing"
              data-cfg-val="${(d.config?.appliance_power_guessing) ? 'false' : 'true'}">
              ${(d.config?.appliance_power_guessing) ? 'ON' : 'OFF'}
            </button>
          </div>
        </div>
      </div>

      <!-- SUB-AGENTS & AUTOMATION (v7.96.0) -->
      <div class="panel">
        <div class="head">
          <span>Sub-Agents &amp; Automation</span>
          <span class="side">AGENTS</span>
        </div>
        <div class="toggle-list">
          <div class="toggle-row">
            <span class="toggle-label">FRIDAY automator</span>
            <span class="toggle-desc">⚠️ Advanced. A background sub-agent that can CONTROL devices, run scenes and scripts on its own — every other sub-agent is read-only. Off by default; enabling asks you to confirm.</span>
            <button class="toggle-btn ${(d.config?.friday_automator === true) ? 'on' : 'off'}"
              data-cfg-key="friday_automator"
              data-cfg-val="${(d.config?.friday_automator === true) ? 'false' : 'true'}"
              data-confirm="Enable the FRIDAY automator?&#10;&#10;Unlike every other sub-agent, FRIDAY can CONTROL your devices, run scenes and run scripts on its own. Only enable it if you want JARVIS to actuate your home autonomously.">
              ${(d.config?.friday_automator === true) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Act without asking (kernel-governed)</span>
            <span class="toggle-desc">⚠️ Lets JARVIS carry out automations you've already approved enough times WITHOUT asking each time — governed by the kernel's graduated-autonomy ladder. Security &amp; safety capabilities (unlock, disarm, garage/lockdown off) NEVER auto-act; they always ask. Off by default; turn it off here anytime.</span>
            <button class="toggle-btn ${(d.config?.autonomy_enforce === true) ? 'on' : 'off'}"
              data-cfg-key="autonomy_enforce"
              data-cfg-val="${(d.config?.autonomy_enforce === true) ? 'false' : 'true'}"
              data-confirm="Let JARVIS act without asking?&#10;&#10;When ON, JARVIS will perform convenience automations it has learned you approve (e.g. lights on at dusk) on its own, without a prompt each time — governed by the kernel's per-capability trust ladder.&#10;&#10;It will NEVER auto-act security- or safety-critical capabilities: unlocking doors, disarming the alarm, opening the garage, or turning lockdown off ALWAYS ask first, no matter how often approved.&#10;&#10;You can turn this back off here at any time. Enable kernel-governed autonomy?">
              ${(d.config?.autonomy_enforce === true) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Proximity TTS volume</span>
            <span class="toggle-desc">Soften announcements when mmWave distance sensors show you're close to the speaker. No effect in rooms without distance sensors; never dampens critical alerts.</span>
            <button class="toggle-btn ${(d.config?.proximity_volume !== false) ? 'on' : 'off'}"
              data-cfg-key="proximity_volume"
              data-cfg-val="${(d.config?.proximity_volume !== false) ? 'false' : 'true'}">
              ${(d.config?.proximity_volume !== false) ? 'ON' : 'OFF'}
            </button>
          </div>
          <div class="toggle-row">
            <span class="toggle-label">Host hardware monitoring</span>
            <span class="toggle-desc">Read the server's CPU temperature, memory pressure and NVMe I/O (from /proc and /sys) and fold critical stress into the infrastructure audit &amp; System Diagnostics.</span>
            <button class="toggle-btn ${(d.config?.host_telemetry !== false) ? 'on' : 'off'}"
              data-cfg-key="host_telemetry"
              data-cfg-val="${(d.config?.host_telemetry !== false) ? 'false' : 'true'}">
              ${(d.config?.host_telemetry !== false) ? 'ON' : 'OFF'}
            </button>
          </div>
        </div>
      </div>

      <!-- ANTICIPATION & MEMORY (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Anticipation &amp; Memory</span>
          <span class="side">PROACTIVE</span>
        </div>
        <div class="home-cfg">
          <div class="cfg-row">
            <label>Departure alerts</label>
            <button class="toggle-btn ${(d.config?.departure_alerts_enabled) ? 'on' : 'off'}" data-cfg-key="departure_alerts_enabled" data-cfg-val="${(d.config?.departure_alerts_enabled) ? 'false' : 'true'}">${(d.config?.departure_alerts_enabled) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Only for events with a location<span class="cfg-hint">skip "time to head out" for online meetings &amp; events with no place set</span></label>
            <button class="toggle-btn ${(d.config?.departure_require_location !== false) ? 'on' : 'off'}" data-cfg-key="departure_require_location" data-cfg-val="${(d.config?.departure_require_location !== false) ? 'false' : 'true'}">${(d.config?.departure_require_location !== false) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Routine alerts</label>
            <button class="toggle-btn ${(d.config?.routine_alerts_enabled) ? 'on' : 'off'}" data-cfg-key="routine_alerts_enabled" data-cfg-val="${(d.config?.routine_alerts_enabled) ? 'false' : 'true'}">${(d.config?.routine_alerts_enabled) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Door/window/garage alerts<span class="cfg-hint">announce when one is open at an unusual time &mdash; they stay monitored for security either way</span></label>
            <button class="toggle-btn ${(d.config?.door_window_alerts_enabled !== false) ? 'on' : 'off'}" data-cfg-key="door_window_alerts_enabled" data-cfg-val="${(d.config?.door_window_alerts_enabled !== false) ? 'false' : 'true'}">${(d.config?.door_window_alerts_enabled !== false) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Memory threading</label>
            <button class="toggle-btn ${(d.config?.memory_threading_enabled) ? 'on' : 'off'}" data-cfg-key="memory_threading_enabled" data-cfg-val="${(d.config?.memory_threading_enabled) ? 'false' : 'true'}">${(d.config?.memory_threading_enabled) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Learn motion/presence triggers</label>
            <button class="toggle-btn ${(d.config?.pattern_learn_motion) ? 'on' : 'off'}" data-cfg-key="pattern_learn_motion" data-cfg-val="${(d.config?.pattern_learn_motion) ? 'false' : 'true'}">${(d.config?.pattern_learn_motion) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Sibling-burst coalescing (sec)</label>
            <input class="cfg-field cfg-num" type="number" min="0" max="600" step="10" data-cfg-key="observer_group_debounce" value="${d.config?.observer_group_debounce ?? ''}" placeholder="90">
          </div>
          <div class="cfg-row">
            <label>Continued conversation</label>
            <button class="toggle-btn ${(d.config?.continued_conversation_enabled) ? 'on' : 'off'}" data-cfg-key="continued_conversation_enabled" data-cfg-val="${(d.config?.continued_conversation_enabled) ? 'false' : 'true'}">${(d.config?.continued_conversation_enabled) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Always listen for a follow-up<span class="cfg-hint">keep the mic open after every reply, not only when JARVIS asks a question &mdash; true back-and-forth. Off by default: near a TV it re-triggers on dialogue. The follow-up turn still passes the relevance gate.</span></label>
            <button class="toggle-btn ${(d.config?.continued_conversation_follow_up) ? 'on' : 'off'}" data-cfg-key="continued_conversation_follow_up" data-cfg-val="${(d.config?.continued_conversation_follow_up) ? 'false' : 'true'}">${(d.config?.continued_conversation_follow_up) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Follow me between rooms<span class="cfg-hint">reopen the mic in the room you moved to (needs 2+ satellites)</span></label>
            <button class="toggle-btn ${(d.config?.continued_conversation_multi_satellite) ? 'on' : 'off'}" data-cfg-key="continued_conversation_multi_satellite" data-cfg-val="${(d.config?.continued_conversation_multi_satellite) ? 'false' : 'true'}">${(d.config?.continued_conversation_multi_satellite) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Follow-up mic reopen (speaker-aware)</label>
            <button class="toggle-btn ${(d.config?.continued_conversation_speaker_reopen !== false) ? 'on' : 'off'}" data-cfg-key="continued_conversation_speaker_reopen" data-cfg-val="${(d.config?.continued_conversation_speaker_reopen !== false) ? 'false' : 'true'}">${(d.config?.continued_conversation_speaker_reopen !== false) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Room-follow responsiveness (sec)<span class="cfg-hint">how often JARVIS re-checks who's where to light the room you enter and darken the one you leave. Lower = snappier, more CPU. 2&ndash;300, default 3; applies live.</span></label>
            <input class="cfg-field cfg-num" type="number" min="2" max="300" step="1" data-cfg-key="presence_follow_interval" value="${d.config?.presence_follow_interval ?? ''}" placeholder="3">
          </div>
          <div class="cfg-row">
            <label>Use Home Assistant's TTS voice<span class="cfg-hint">briefings &amp; announcements use the voice selected in your HA Assist pipeline instead of JARVIS's built-in Piper voice &mdash; change voices in HA &rarr; Settings &rarr; Voice assistants, no config editing needed</span></label>
            <button class="toggle-btn ${(d.config?.tts_use_ha_voice) ? 'on' : 'off'}" data-cfg-key="tts_use_ha_voice" data-cfg-val="${(d.config?.tts_use_ha_voice) ? 'false' : 'true'}">${(d.config?.tts_use_ha_voice) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Narrate where residents are<span class="cfg-hint">speak a running read-out of which room each resident is in ("Sam is in the kitchen") &mdash; and let a camera call out a recognised resident. OFF (default) keeps JARVIS quiet about your whereabouts; the follow-you lights and room-aware audio still work either way.</span></label>
            <button class="toggle-btn ${(d.config?.narrate_whereabouts) ? 'on' : 'off'}" data-cfg-key="narrate_whereabouts" data-cfg-val="${(d.config?.narrate_whereabouts) ? 'false' : 'true'}">${(d.config?.narrate_whereabouts) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row" style="margin-top:10px;border-top:1px solid rgba(255,255,255,0.08);padding-top:12px;">
            <label>Arrival greeting <span class="cfg-hint">greet a resident by name when they come through a chosen door &mdash; identified by face (if the door has a camera) or by their phone/tracker arriving home; stays silent if it can't tell who. Opt-in.</span></label>
            <button class="toggle-btn ${(d.config?.arrival_greeting_enabled) ? 'on' : 'off'}" data-cfg-key="arrival_greeting_enabled" data-cfg-val="${(d.config?.arrival_greeting_enabled) ? 'false' : 'true'}">${(d.config?.arrival_greeting_enabled) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Doors <span class="cfg-hint">pick the door / entry sensors (locks and covers also listed) to watch; add as many as you like</span></label>
            <div class="greet-doors-field" style="flex:1;min-width:0;">
              <div class="pl-add">
                <select class="op-field pl-input" id="greet-door-select">${this._doorEntityOptions('', '— pick a door to add —')}</select>
                <button class="ctrl" id="greet-door-add">+ Add</button>
              </div>
              <div class="pl-chips" id="greet-door-chips">${this._greetDoorChips()}</div>
            </div>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Greeting hours <span class="cfg-hint">only greet between these times; leave both blank for any time</span></label>
            <span style="display:flex;gap:6px;align-items:center;">
              <input class="cfg-field" type="time" data-cfg-key="arrival_greeting_start" value="${this._esc(d.config?.arrival_greeting_start || '')}">
              <span style="color:var(--text-dim);font-size:10px;">to</span>
              <input class="cfg-field" type="time" data-cfg-key="arrival_greeting_end" value="${this._esc(d.config?.arrival_greeting_end || '')}">
            </span>
          </div>
          <div class="cfg-row" style="border-bottom:1px solid rgba(255,255,255,0.08);padding-bottom:12px;margin-bottom:2px;">
            <label>&nbsp;&nbsp;↳ Repeat cooldown (min) <span class="cfg-hint">don't re-greet the same person within this many minutes</span></label>
            <input class="cfg-field cfg-num" type="number" min="0" max="1440" step="5" data-cfg-key="arrival_greeting_cooldown_min" value="${d.config?.arrival_greeting_cooldown_min ?? ''}" placeholder="30">
          </div>
          <div class="cfg-row">
            <label>Departure lead (min)</label>
            <input class="cfg-field cfg-num" type="number" min="0" max="240" step="5" data-cfg-key="departure_lead_minutes" value="${d.config?.departure_lead_minutes ?? ''}" placeholder="30">
          </div>
          <div class="cfg-row">
            <label>Memory window (hrs)</label>
            <input class="cfg-field cfg-num" type="number" min="1" max="336" step="1" data-cfg-key="memory_threading_hours" value="${d.config?.memory_threading_hours ?? ''}" placeholder="48">
          </div>
          <div class="cfg-row">
            <label>Memory max turns</label>
            <input class="cfg-field cfg-num" type="number" min="1" max="50" step="1" data-cfg-key="memory_threading_max" value="${d.config?.memory_threading_max ?? ''}" placeholder="12">
          </div>
          <div class="cfg-row">
            <label>Origin tracker <span class="cfg-hint">where you set out from for drive-time &mdash; your phone or car GPS (a zone or a location sensor works too); blank uses whoever&rsquo;s tracked, then home</span></label>
            <select class="cfg-field" data-cfg-key="departure_origin_entity">${this._trackerOptions(d.config?.departure_origin_entity || '')}</select>
          </div>
          <div class="cfg-row">
            <label>OSRM URL <span class="cfg-hint">optional self-hosted routing server (OSRM); blank uses the free public router</span></label>
            <input class="cfg-field cfg-text" type="text" data-cfg-key="departure_osrm_url" value="${this._esc(d.config?.departure_osrm_url || '')}" placeholder="self-host (optional)">
          </div>
          <div class="cfg-row">
            <label>Travel sensor <span class="cfg-hint">optional override &mdash; a sensor that already reports drive-time in minutes (Waze, Google/HERE Maps&hellip;); blank computes it from your origin via OSRM</span></label>
            <select class="cfg-field" data-cfg-key="departure_travel_sensor">${this._travelSensorOptions(d.config?.departure_travel_sensor || '')}</select>
          </div>
          <div class="cfg-row" style="margin-top:10px;border-top:1px solid rgba(255,255,255,0.08);padding-top:12px;">
            <label>Driving mode <span class="cfg-hint">send alerts to the car screen (Android Auto) instead of the house when your phone is connected</span></label>
            <button class="toggle-btn ${(d.config?.driving_mode_enabled) ? 'on' : 'off'}" data-cfg-key="driving_mode_enabled" data-cfg-val="${(d.config?.driving_mode_enabled) ? 'false' : 'true'}">${(d.config?.driving_mode_enabled) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Departure &amp; travel alerts</label>
            <button class="toggle-btn ${(d.config?.driving_notify_travel !== false) ? 'on' : 'off'}" data-cfg-key="driving_notify_travel" data-cfg-val="${(d.config?.driving_notify_travel !== false) ? 'false' : 'true'}">${(d.config?.driving_notify_travel !== false) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Proactive briefings</label>
            <button class="toggle-btn ${(d.config?.driving_notify_briefings !== false) ? 'on' : 'off'}" data-cfg-key="driving_notify_briefings" data-cfg-val="${(d.config?.driving_notify_briefings !== false) ? 'false' : 'true'}">${(d.config?.driving_notify_briefings !== false) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Security &amp; hazard alerts</label>
            <button class="toggle-btn ${(d.config?.driving_notify_security !== false) ? 'on' : 'off'}" data-cfg-key="driving_notify_security" data-cfg-val="${(d.config?.driving_notify_security !== false) ? 'false' : 'true'}">${(d.config?.driving_notify_security !== false) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Silence home speakers while driving</label>
            <button class="toggle-btn ${(d.config?.driving_suppress_home_audio !== false) ? 'on' : 'off'}" data-cfg-key="driving_suppress_home_audio" data-cfg-val="${(d.config?.driving_suppress_home_audio !== false) ? 'false' : 'true'}">${(d.config?.driving_suppress_home_audio !== false) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>&nbsp;&nbsp;↳ Car connection sensor</label>
            <select class="cfg-field" data-cfg-key="driving_car_sensor">${this._carSensorOptions(d.config?.driving_car_sensor || '')}</select>
          </div>
          <div class="home-cfg-hint">Departure warns when to leave for calendar events using your device location + open-source routing (Nominatim + OSRM). Routine alerts learn per-person timing over about a week. Continued conversation keeps the mic open after a question &mdash; best tuned on your satellites. Driving mode reroutes the alerts you pick to the car&rsquo;s Android Auto screen when your phone reports it&rsquo;s connected &mdash; leave the sensor on auto-detect to use the Home Assistant companion app&rsquo;s Android Auto sensor.</div>
        </div>
      </div>
      <!-- AI MODELS -->
      <div class="panel">
        <div class="head">
          <span>AI Models</span>
          <span class="side">LLM</span>
        </div>
        <div class="model-list">
          ${this._renderModelRoles(d)}
        </div>
        <div class="model-hint">Model lists are fetched live from each provider. Pick "Custom…" to enter one manually.</div>
        <div class="model-hint">Groq, OpenAI, Google Gemini, Anthropic, a local Ollama server, and any OpenAI-compatible endpoint (Custom) are all supported. A provider marked <em>needs setup</em> has no key yet — add one in Settings → Devices &amp; Services → JARVIS → Configure, then it appears here ready to use.</div>
        <div class="ctx-size-row" style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line);display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <span style="font-family:var(--font-mono);font-size:10px;color:var(--text-dim);letter-spacing:0.04em;">PROMPT SIZE \u00b7 entity names per type</span>
          <input class="cfg-field cfg-num" type="number" min="0" max="15" step="1" data-cfg-key="home_context_max_entities" value="${d.config?.home_context_max_entities ?? 15}" style="width:56px;" title="Fewer names = smaller prompt">
          <span style="font-size:9px;color:var(--text-faint);font-style:italic;max-width:520px;">Lower this (0 = counts only) if your LLM provider rejects requests for being too large \u2014 e.g. Groq\'s free tier caps tokens-per-minute. The assistant still discovers entities on demand, so nothing breaks.</span>
        </div>
        <div class="llm-url-row">
          <span class="llm-url-label">CUSTOM URL</span>
          <input class="custom-llm-url-input llm-url-input" type="text"
            placeholder="http://gpu-server:11434/v1"
            value="${this._esc(this._customLlmUrl(d.config))}"
            title="OpenAI-compatible endpoint for the custom provider."/>
        </div>
        <div class="llm-url-row">
          <span class="llm-url-label">OLLAMA URL</span>
          <input class="ollama-llm-url-input llm-url-input" type="text"
            placeholder="http://gpu-server:11434/v1"
            value="${this._esc(this._ollamaLlmUrl(d.config))}"
            title="Leave empty to use Ollama's default Home Assistant endpoint."/>
        </div>
        <div class="llm-url-row">
          <span class="llm-url-label">OLLAMA num_ctx</span>
          <input class="cfg-field cfg-num" type="number" min="512" max="131072" step="512"
            data-cfg-key="ollama_num_ctx" value="${d.config?.ollama_num_ctx ?? ''}" placeholder="8192"
            title="Context window for local Ollama models. Larger = more context, but more VRAM and slower. Default 8192."/>
        </div>
        <div class="llm-url-row">
          <span class="llm-url-label">OLLAMA keep_alive</span>
          <input class="cfg-field cfg-text" type="text"
            data-cfg-key="ollama_keep_alive" value="${this._esc(d.config?.ollama_keep_alive ?? '')}" placeholder="30m"
            title="How long Ollama keeps the model in VRAM between turns: a duration (30m, 1h), seconds, 0 to unload immediately, or -1 to keep it loaded indefinitely. Default 30m."/>
        </div>
      </div>

      <!-- NOTIFICATIONS -->
      <div class="panel">
        <div class="head">
          <span>Notifications</span>
          <span class="side">PUSH</span>
        </div>
        <div class="toggle-list">
          <div class="toggle-row">
            <span class="toggle-label">Notify Device</span>
            <span class="toggle-desc">Phone push for high/critical alerts</span>
            <select class="notify-select" id="notify-select">
              ${this._renderNotifyOptions(d)}
            </select>
          </div>
          ${this._smsRows(d.config || {})}
          ${this._sipRows(d.config || {})}
        </div>
      </div>
      <!-- MUTED ANNOUNCEMENTS (#181) -->
      <div class="panel">
        <div class="head">
          <span>Muted Announcements</span>
          <span class="side">SHUSH</span>
        </div>
        <div class="mem-sub">Things JARVIS has been told to stop announcing — a window that's often open, a decorative light, etc. Muting an entity silences announcements <b>about it</b> while JARVIS keeps observing it normally (not the same as excluding it). Persists across restarts.</div>
        <div class="mutes-body" id="mutes-body"><div class="mmwave-empty">Loading…</div></div>
        <div class="doclib-controls">
          <input class="cfg-field" id="mutes-add-entity" type="text" placeholder="entity_id to mute (e.g. binary_sensor.lounge_window)" style="flex:1;min-width:200px;"/>
          <button class="btn primary" id="mutes-add-btn">Mute</button>
          <button class="btn" id="mutes-refresh">⟳ Refresh</button>
        </div>
      </div>
${this._renderRoutineLearning(d)}
${this._renderExcludedEntities(d)}
      <!-- APPLIANCES / ENERGY PROFILE -->
      <div class="panel">
        <div class="head">
          <span>Appliances</span>
          <span class="side">ENERGY PROFILE</span>
        </div>
        <div class="appliance-intro">Tell JARVIS which appliances exist so it names cycles correctly instead of guessing from the whole-home meter. Map a dedicated power or status entity when one exists (most accurate); otherwise set typical running watts so the meter can match it.</div>
        <div class="appliance-list" id="appliance-list">
          ${this._renderAppliances(d)}
        </div>
        <div class="appliance-actions">
          <button class="btn" id="appliance-add">+ Add appliance</button>
          <button class="btn primary" id="appliance-save">Save appliances</button>
        </div>
        <label class="appliance-unknown">
          <input type="checkbox" id="appliance-unknown-toggle" ${d.config?.appliance_announce_unknown ? 'checked' : ''}/>
          <span>Announce unidentified loads (loads matching no declared appliance)</span>
        </label>
      </div>

      <!-- SENTINEL RULES -->
      <div class="panel">
        <div class="head">
          <span>Sentinel Rules</span>
          <span class="side">${(d.config?.sentinel_rules || []).length} RULES</span>
        </div>
        <div class="rule-list">
          ${this._renderSentinelRules(d)}
        </div>
      </div>

      <!-- OBSERVER STATS -->
      <div class="panel">
        <div class="head">
          <span>Observer Tuning</span>
          <span class="side">STATS</span>
        </div>
        <div class="status-list">
          <div class="status-row ${d.config?.observer_stats?.running ? 'live' : 'off'}">
            <span class="k">Status</span>
            <span class="v">${d.config?.observer_stats?.running ? 'RUNNING' : 'STOPPED'}</span>
          </div>
          <div class="status-row live">
            <span class="k">Calls / Hour</span>
            <span class="v">${d.config?.observer_stats?.calls_last_hour || 0} / ${(d.config?.observer_stats?.rate_limit ?? 30) <= 0 ? '&#8734;' : (d.config?.observer_stats?.rate_limit ?? 30)}</span>
          </div>
          <div class="status-row live">
            <span class="k">Hourly Cap</span>
            <span class="v"><input type="number" min="0" step="1" class="rate-limit-input" value="${d.config?.observer_stats?.rate_limit ?? 30}" title="Max observer LLM calls per hour. 0 = unlimited (local LLM / high-quota tiers)." style="width:58px;background:rgba(0,0,0,0.4);border:1px solid var(--line-hot,#2a3f4a);color:var(--text,#cde);padding:2px 6px;border-radius:4px;font-family:inherit;font-size:inherit;text-align:right;"></span>
          </div>
          <div class="status-row live">
            <span class="k">Events 24h</span>
            <span class="v">${d.config?.observer_stats?.events_24h || 0}</span>
          </div>
          <div class="status-row live">
            <span class="k">Flagged 24h</span>
            <span class="v">${d.config?.observer_stats?.flagged_24h || 0}</span>
          </div>
          <div class="status-row live">
            <span class="k">Spoken 24h</span>
            <span class="v">${d.config?.observer_stats?.spoken_24h || 0}</span>
          </div>
          <div class="status-row ${d.config?.observer_stats?.cognition_enabled ? 'live' : 'off'}">
            <span class="k">Cognition</span>
            <span class="v">${d.config?.observer_stats?.cognition_enabled ? 'ACTIVE' : 'OFF'}</span>
          </div>
          <div class="status-row live">
            <span class="k">Tracked Entities</span>
            <span class="v">${d.config?.observer_stats?.cog_entities || 0}</span>
          </div>
          <div class="status-row live">
            <span class="k">Predictable</span>
            <span class="v">${d.config?.observer_stats?.cog_predictable || 0}</span>
          </div>
          <div class="status-row live">
            <span class="k">Routines Learned</span>
            <span class="v">${d.config?.observer_stats?.cog_routines || 0}</span>
          </div>
          <div class="status-row live">
            <span class="k">Presence Routines</span>
            <span class="v">${d.config?.observer_stats?.cog_presence || 0}</span>
          </div>
          ${(d.config?.observer_stats?.presence || []).map(p => `
          <div class="status-row live">
            <span class="k">${p.name}${p.gps ? ' 📍' : ''}</span>
            <span class="v">${p.zone}${p.distance_km != null ? ' · ' + p.distance_km + ' km' : ''}</span>
          </div>`).join('')}
          <div class="status-row live">
            <span class="k">Cog Escalated</span>
            <span class="v">${d.config?.observer_stats?.cog_escalated || 0}</span>
          </div>
          <div class="status-row live">
            <span class="k">Local Decisions</span>
            <span class="v">${d.config?.observer_stats?.local_rate || 0}% (${d.config?.observer_stats?.local_decisions || 0} local / ${d.config?.observer_stats?.cloud_calls || 0} cloud)</span>
          </div>
          <div class="status-row live">
            <span class="k">Learned Patterns</span>
            <span class="v">${d.config?.observer_stats?.learned_patterns || 0}</span>
          </div>
          <div class="status-row live">
            <span class="k">LLM Link</span>
            <span class="v" style="${(d.config?.observer_stats?.llm_breaker === 'open') ? 'color:#ff8a8a' : ((d.config?.observer_stats?.llm_breaker === 'half_open') ? 'color:#ffcf6a' : '')}">${(d.config?.observer_stats?.llm_breaker === 'open') ? 'LOCAL-ONLY' : ((d.config?.observer_stats?.llm_breaker === 'half_open') ? 'PROBING' : 'ONLINE')}</span>
          </div>
        </div>
      </div>

      <!-- MEMORY -->
      <div class="panel">
        <div class="head">
          <span>Memory</span>
          <span class="side">RECALL</span>
        </div>
        <div class="status-list">
          <div class="status-row live">
            <span class="k">Backend</span>
            <span class="v">${d.config?.memory_stats?.backend || '—'}</span>
          </div>
          <div class="status-row live">
            <span class="k">Stored Memories</span>
            <span class="v">${d.config?.memory_stats?.total_memories || 0}</span>
          </div>
        </div>
      </div>

      <!-- OPERATIONAL MODE (Directive Layer, v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Operational Mode</span>
          <span class="side" id="mode-active">…</span>
        </div>
        <div class="mem-sub" id="mode-desc">A high-level state that shifts JARVIS's whole behavior — proactivity, tone, what it surfaces. Safety always stays active.</div>
        <div class="mode-auto-row">
          <span class="mode-auto-label">AUTO · follow occupancy (away ↔ normal). Off = you set modes by hand or voice; discretionary modes (party/movie/lab/…) are always manual.</span>
          <button class="toggle-btn ${d.config?.operational_mode_auto !== false ? 'on' : 'off'}" data-cfg-key="operational_mode_auto" data-cfg-val="${d.config?.operational_mode_auto !== false ? 'false' : 'true'}">${d.config?.operational_mode_auto !== false ? 'ON' : 'OFF'}</button>
        </div>
        <div class="mode-grid" id="mode-grid"></div>
        ${this._renderModeBindings(d)}
      </div>

      <!-- WELLBEING CONTEXT (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Wellbeing Context</span>
          <span class="side" id="bio-status">…</span>
        </div>
        <div class="mem-sub">Lets JARVIS read a connected wearable (heart rate, sleep, steps) so it can be quieter when you're resting. <strong>Context only — not medical.</strong> Off by default; health data stays private.</div>
        <div class="doclib-controls">
          <button class="cam-diag-btn" id="bio-toggle">◉ ENABLE</button>
        </div>
        <div class="bio-body" id="bio-body">
          <div class="mmwave-empty">Loading…</div>
        </div>
      </div>

      <!-- ENERGY MANAGEMENT (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Energy Management</span>
          <span class="side" id="energy-draw">…</span>
        </div>
        <div class="mem-sub">Whole-home power, peak awareness, and load advice. Pick how much JARVIS may act — it never sheds critical loads (fridge, medical, network).</div>
        <div class="energy-agency" id="energy-agency">
          <span class="energy-agency-label">Agency</span>
          <button class="mode-chip" data-agency="advisory">advisory</button>
          <button class="mode-chip" data-agency="opt_in">opt-in</button>
          <button class="mode-chip" data-agency="autonomous">autonomous</button>
        </div>
        <div class="energy-body" id="energy-body">
          <div class="mmwave-empty">Loading…</div>
        </div>
      </div>

      <!-- SYSTEM DIAGNOSTICS (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>System Diagnostics</span>
          <span class="side" id="diag-overall">…</span>
        </div>
        <div class="mem-sub">Health of the core services JARVIS calls — LLM, embeddings, speech. A quick "is everything up?" check.</div>
        <div class="doclib-controls">
          <button class="cam-diag-btn" id="diag-refresh">⟳ RUN CHECK</button>
          <button class="cam-diag-btn" id="diag-download" title="Download JARVIS's full diagnostics as a JSON file (credential-redacted) — for sharing when reporting an issue.">⬇ DOWNLOAD DIAG</button>
          <button class="cam-diag-btn" id="soak-export" title="Export MCU certification soak evidence as one JSON file (metrics-only, credential- and PII-scrubbed) — for an M23 certification soak and sign-off.">⬇ EXPORT SOAK</button>
        </div>
        <div class="diag-body" id="diag-body">
          <div class="mmwave-empty">Loading…</div>
        </div>
      </div>

      <!-- MULTI-HAZARD MONITOR (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Hazard Monitor</span>
          <span class="side" id="hazard-overall">OFF</span>
        </div>
        <div class="mem-sub">Real-time nearby earthquakes (USGS), severe-weather warnings (NWS), and natural disasters like wildfires (NASA EONET). Scoped to your home location; alerts speak and push like any JARVIS alert.</div>
        <div class="haz-row">
          <span class="haz-label">Monitor</span>
          <button class="toggle-btn ${d.config?.hazard_monitor_enabled ? 'on' : 'off'}" data-cfg-key="hazard_monitor_enabled" data-cfg-val="${d.config?.hazard_monitor_enabled ? 'false' : 'true'}" id="haz-enable">${d.config?.hazard_monitor_enabled ? 'ON' : 'OFF'}</button>
        </div>
        <div class="haz-feeds">
          <button class="toggle-btn ${d.config?.hazard_quakes_on !== false ? 'on' : 'off'}" data-cfg-key="hazard_quakes_on" data-cfg-val="${d.config?.hazard_quakes_on !== false ? 'false' : 'true'}">${d.config?.hazard_quakes_on !== false ? 'EARTHQUAKES ON' : 'EARTHQUAKES OFF'}</button>
          <button class="toggle-btn ${d.config?.hazard_weather_on !== false ? 'on' : 'off'}" data-cfg-key="hazard_weather_on" data-cfg-val="${d.config?.hazard_weather_on !== false ? 'false' : 'true'}">${d.config?.hazard_weather_on !== false ? 'WEATHER ON' : 'WEATHER OFF'}</button>
          <button class="toggle-btn ${d.config?.hazard_disasters_on !== false ? 'on' : 'off'}" data-cfg-key="hazard_disasters_on" data-cfg-val="${d.config?.hazard_disasters_on !== false ? 'false' : 'true'}">${d.config?.hazard_disasters_on !== false ? 'DISASTERS ON' : 'DISASTERS OFF'}</button>
        </div>
        <div class="haz-loc" id="haz-loc">Location: using home coordinates.</div>
        <div class="haz-override">
          <span class="haz-label">Override (optional)</span>
          <input class="cfg-field cfg-text haz-in" type="text" inputmode="decimal" data-cfg-key="hazard_lat" value="${this._esc(d.config?.hazard_lat || '')}" placeholder="latitude">
          <input class="cfg-field cfg-text haz-in" type="text" inputmode="decimal" data-cfg-key="hazard_lon" value="${this._esc(d.config?.hazard_lon || '')}" placeholder="longitude">
        </div>
        <div class="haz-tune">
          <span class="haz-label">Quake radius (km)</span>
          <input class="cfg-field cfg-text haz-in" type="text" inputmode="numeric" data-cfg-key="hazard_quake_radius_km" value="${this._esc(d.config?.hazard_quake_radius_km ?? 300)}">
          <span class="haz-label">Min magnitude</span>
          <input class="cfg-field cfg-text haz-in" type="text" inputmode="decimal" data-cfg-key="hazard_quake_min_mag" value="${this._esc(d.config?.hazard_quake_min_mag ?? 2.5)}">
        </div>
        <div class="doclib-controls">
          <button class="cam-diag-btn" id="haz-scan">⟳ SCAN NOW</button>
        </div>
        <div class="haz-body" id="haz-body"></div>
      </div>

      <!-- SCHEDULED BRIEFINGS (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Briefings</span>
          <span class="side">${(d.config?.briefing_morning_enabled || d.config?.briefing_evening_enabled) ? 'SCHEDULED' : 'OFF'}</span>
        </div>
        <div class="mem-sub">JARVIS speaks a summary at the times you set — weather and the day's forecast, your calendar, what happened overnight, power draw, and any active hazards nearby.</div>
        <div class="haz-row">
          <span class="haz-label">${d.config?.briefing_weekend_separate ? 'Morning · Mon–Fri' : 'Morning'}</span>
          <input class="cfg-field cfg-text haz-in" type="text" data-cfg-key="briefing_morning_time" value="${this._esc(d.config?.briefing_morning_time || '07:30')}" placeholder="07:30">
          <button class="toggle-btn ${d.config?.briefing_morning_enabled ? 'on' : 'off'}" data-cfg-key="briefing_morning_enabled" data-cfg-val="${d.config?.briefing_morning_enabled ? 'false' : 'true'}">${d.config?.briefing_morning_enabled ? 'ON' : 'OFF'}</button>
        </div>
        <div class="haz-row">
          <span class="haz-label">${d.config?.briefing_weekend_separate ? 'Evening · Mon–Fri' : 'Evening'}</span>
          <input class="cfg-field cfg-text haz-in" type="text" data-cfg-key="briefing_evening_time" value="${this._esc(d.config?.briefing_evening_time || '19:30')}" placeholder="19:30">
          <button class="toggle-btn ${d.config?.briefing_evening_enabled ? 'on' : 'off'}" data-cfg-key="briefing_evening_enabled" data-cfg-val="${d.config?.briefing_evening_enabled ? 'false' : 'true'}">${d.config?.briefing_evening_enabled ? 'ON' : 'OFF'}</button>
        </div>
        <!-- weekend times (#124): Sat & Sun get their own clock times; blank = weekday time -->
        <div class="haz-row">
          <span class="haz-label">Different times on weekends</span>
          <button class="toggle-btn ${d.config?.briefing_weekend_separate ? 'on' : 'off'}" data-cfg-key="briefing_weekend_separate" data-cfg-val="${d.config?.briefing_weekend_separate ? 'false' : 'true'}">${d.config?.briefing_weekend_separate ? 'ON' : 'OFF'}</button>
        </div>
        ${d.config?.briefing_weekend_separate ? `
        <div class="haz-row">
          <span class="haz-label">Morning · Sat &amp; Sun</span>
          <input class="cfg-field cfg-text haz-in" type="text" data-cfg-key="briefing_morning_time_weekend" value="${this._esc(d.config?.briefing_morning_time_weekend || '')}" placeholder="${this._esc(d.config?.briefing_morning_time || '07:30')}">
        </div>
        <div class="haz-row">
          <span class="haz-label">Evening · Sat &amp; Sun</span>
          <input class="cfg-field cfg-text haz-in" type="text" data-cfg-key="briefing_evening_time_weekend" value="${this._esc(d.config?.briefing_evening_time_weekend || '')}" placeholder="${this._esc(d.config?.briefing_evening_time || '19:30')}">
        </div>
        <div class="mem-sub">Blank = same time as on weekdays. On/off above applies to every day.</div>` : ''}
        <div class="haz-row">
          <span class="haz-label">Only when someone's home</span>
          <button class="toggle-btn ${d.config?.briefing_require_home !== false ? 'on' : 'off'}" data-cfg-key="briefing_require_home" data-cfg-val="${d.config?.briefing_require_home !== false ? 'false' : 'true'}">${d.config?.briefing_require_home !== false ? 'YES' : 'NO'}</button>
        </div>
        <div class="haz-label" style="margin:10px 0 6px">Include</div>
        <div class="haz-feeds">
          <button class="toggle-btn ${d.config?.briefing_include_weather !== false ? 'on' : 'off'}" data-cfg-key="briefing_include_weather" data-cfg-val="${d.config?.briefing_include_weather !== false ? 'false' : 'true'}">WEATHER</button>
          <button class="toggle-btn ${d.config?.briefing_include_calendar !== false ? 'on' : 'off'}" data-cfg-key="briefing_include_calendar" data-cfg-val="${d.config?.briefing_include_calendar !== false ? 'false' : 'true'}">CALENDAR</button>
          <button class="toggle-btn ${d.config?.briefing_include_events !== false ? 'on' : 'off'}" data-cfg-key="briefing_include_events" data-cfg-val="${d.config?.briefing_include_events !== false ? 'false' : 'true'}">OVERNIGHT</button>
          <button class="toggle-btn ${d.config?.briefing_include_energy !== false ? 'on' : 'off'}" data-cfg-key="briefing_include_energy" data-cfg-val="${d.config?.briefing_include_energy !== false ? 'false' : 'true'}">ENERGY</button>
          <button class="toggle-btn ${d.config?.briefing_include_hazards !== false ? 'on' : 'off'}" data-cfg-key="briefing_include_hazards" data-cfg-val="${d.config?.briefing_include_hazards !== false ? 'false' : 'true'}">HAZARDS</button>
        </div>
        <div class="doclib-controls">
          <button class="cam-diag-btn" id="brief-now">▶ BRIEF ME NOW</button>
        </div>
      </div>

      <!-- DOCUMENT LIBRARY (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Document Library</span>
          <span class="side" id="doclib-status">RAG</span>
        </div>
        <div class="mem-sub">Drop manuals &amp; receipts (PDF, .txt, .md) into <code>/config/jarvis/documents</code> or upload below, then ingest. Ask JARVIS "what's the furnace filter size?" and it answers from your paperwork.</div>
        <div class="doclib-controls">
          <button class="cam-diag-btn" id="doclib-upload-btn">⬆ UPLOAD FILE</button>
          <input type="file" id="doclib-file" accept=".pdf,.txt,.md" style="display:none;" />
          <button class="cam-diag-btn" id="doclib-ingest">⟳ INGEST FOLDER</button>
          <input class="log-search doclib-q" id="doclib-q" type="text" placeholder="test a search — e.g. furnace filter size" autocomplete="off" />
        </div>
        <div class="doclib-watch">
          <input class="log-search doclib-watch-field" id="doclib-watch" type="text" placeholder="watch folders (one per line/comma) — e.g. /media/downloads" autocomplete="off" />
          <button class="cam-diag-btn" id="doclib-scan">⟳ SCAN WATCH</button>
        </div>
        <div class="doclib-body" id="doclib-body">
          <div class="mmwave-empty">Loading library…</div>
        </div>
        <div class="vecbk" id="vecbk">
          <div class="vecbk-row">
            <span class="vecbk-label">Search engine</span>
            <span class="vecbk-state" id="vecbk-state">…</span>
          </div>
          <div class="vecbk-hint" id="vecbk-hint"></div>
          <button class="cam-diag-btn" id="vecbk-toggle" style="display:none;">⬆ ENABLE SEMANTIC SEARCH</button>
        </div>
      </div>

      <!-- JARVIS CHARACTER + RESEARCH (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>JARVIS Character &amp; Research</span>
          <span class="side">PERSONA · WEB</span>
        </div>
        <div class="mem-sub">Banter is silenced automatically during anything urgent — a safety alert always speaks plainly. DuckDuckGo needs no setup; SearXNG needs a URL.</div>
        <div class="home-cfg">
          <div class="cfg-row">
            <label>Banter level</label>
            <select class="cfg-field" data-cfg-key="banter_level">${this._optsLabeled([['0','Plain — no wit'],['1','Dry — occasional wit (default)'],['2','Full — MCU JARVIS']], String(d.config?.banter_level ?? '1'))}</select>
          </div>
          <div class="cfg-row">
            <label>Web research backend</label>
            <select class="cfg-field" data-cfg-key="search_backend">${this._optsLabeled([['duckduckgo','DuckDuckGo (no key, default)'],['searxng','SearXNG (self-hosted)']], d.config?.search_backend || 'duckduckgo')}</select>
          </div>
          <div class="cfg-row">
            <label>SearXNG URL</label>
            <input class="cfg-field" type="text" data-cfg-key="searxng_url"
                   value="${this._esc(d.config?.searxng_url || '')}" placeholder="http://searxng.local:8080" autocomplete="off" />
          </div>
          <div class="cfg-row">
            <label>Escalate to LLM web search</label>
            <button class="toggle-btn ${(d.config?.web_research_llm_fallback) ? 'on' : 'off'}" data-cfg-key="web_research_llm_fallback" data-cfg-val="${(d.config?.web_research_llm_fallback) ? 'false' : 'true'}" title="When the backend above finds nothing, let JARVIS fall back to the configured LLM's own live web search (currently Gemini only). Off by default.">${(d.config?.web_research_llm_fallback) ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Calendar tight-gap (min)</label>
            <input class="cfg-field" type="number" min="0" max="120" data-cfg-key="calendar_tight_gap_min"
                   value="${this._esc(String(d.config?.calendar_tight_gap_min ?? 15))}" autocomplete="off" />
          </div>
        </div>
      </div>

      <!-- CAMERAS (names + location designation, v7.94.0 — moved from Command Center) -->
      <div class="panel">
        <div class="head">
          <span>Cameras</span>
          <span class="side">NAMES · LOCATION</span>
        </div>
        <div class="mem-sub">Names are JARVIS-only (HA untouched; blank reverts). Location governs intrusion + outdoor-event filtering — AUTO shows what the heuristics resolve.</div>
        <div class="home-cfg" style="margin-bottom:10px;">
          <div class="cfg-row">
            <label>Face recognition source</label>
            <select class="cfg-field" data-cfg-key="recognition_source">${this._optsLabeled([['both','Both (Double Take + Frigate)'],['frigate','Frigate only (sub_label)'],['doubletake','Double Take only']], d.config?.recognition_source || 'both')}</select>
          </div>
          <div class="cfg-row">
            <label>Recognition confidence</label>
            <input class="cfg-field cfg-num" type="number" min="0" max="1" step="0.05" data-cfg-key="identity_min_confidence" value="${d.config?.identity_min_confidence ?? ''}" placeholder="0.45" title="Below this face-match confidence a person is recorded as 'unknown'. Higher = stricter, fewer false names.">
          </div>
        </div>
        <div class="camset-list" id="camset-body">
          ${this._renderCameraSettings(d)}
        </div>
      </div>

      <!-- INTRUSION / SECURITY + LOG moved to their own tab (v7.94.0) -->

      <!-- VOICE CONFIRMATION (v7.94.0) -->
      <div class="panel">
        <div class="head">
          <span>Voice Confirmation</span>
          <span class="side" id="vc-status">${d.config?.voice_confirm_enabled ? '<span class="diag-ok">ON</span>' : '<span class="diag-off">OFF</span>'}</span>
        </div>
        <div class="mem-sub">Ask out loud before sensitive actions (unlock, garage, disarm) and listen for a spoken yes/no. Native mode uses the satellite's own audio; gated mode speaks through the room speaker (Nest) — run the test to see which your setup supports.</div>
        <div class="home-cfg">
          <div class="cfg-row">
            <label>Voice confirmation</label>
            <button class="toggle-btn ${d.config?.voice_confirm_enabled ? 'on' : 'off'}" data-cfg-key="voice_confirm_enabled" data-cfg-val="${d.config?.voice_confirm_enabled ? 'false' : 'true'}">${d.config?.voice_confirm_enabled ? 'ON' : 'OFF'}</button>
          </div>
          <div class="cfg-row">
            <label>Mode</label>
            <select class="cfg-field" data-cfg-key="voice_confirm_mode">${this._optsLabeled([['auto','Auto (try native, fall back)'],['native','Native (satellite audio)'],['gated','Gated (room speaker)']], d.config?.voice_confirm_mode || 'auto')}</select>
          </div>
        </div>
        <div class="doclib-controls">
          <button class="cam-diag-btn" id="vc-test">▶ TEST SATELLITE AUDIO</button>
        </div>
        <div class="vc-test-result" id="vc-test-result"></div>
      </div>

      <!-- SATELLITE ROUTING -->
      <div class="panel">
        <div class="head">
          <span>Satellite → Speaker</span>
          <span class="side">ROUTING</span>
        </div>
        <div class="pairing-list">
          ${this._renderSatellitePairings(d)}
        </div>
      </div>

      <!-- ANNOUNCEMENT SPEAKERS -->
      <div class="panel">
        <div class="head">
          <span>Announcement Speakers</span>
          <span class="side">BROADCAST</span>
        </div>
        <div class="rule-list">
          ${this._renderAnnouncementSpeakers(d)}
        </div>
      </div>

      <!-- DIAGNOSTICS (moved under announcements) -->
      <div class="panel">
        <div class="head">
          <span>Diagnostics</span>
          <span class="side">TEST</span>
        </div>
        <div class="diag-row">
          <div class="label">TTS — JARVIS voice test</div>
          <button class="btn" data-svc="jarvis.test_tts">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Observer — fire status event</div>
          <button class="btn" data-svc="jarvis.observer_status">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Briefing — manual trigger</div>
          <button class="btn" data-svc="jarvis.briefing">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Doorbell — run diagnostics</div>
          <button class="btn" data-svc="jarvis.diagnose_doorbell">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Notification — test phone push</div>
          <button class="btn" data-svc="jarvis.test_notify">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Routing — dump routing state to log</div>
          <button class="btn" data-svc="jarvis.test_routing">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Announcements — resume (cancel any Nap/Shush)</div>
          <button class="btn" data-svc="jarvis.unshush">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Backup — snapshot JARVIS data now</div>
          <button class="btn" data-svc="jarvis.backup">Run</button>
        </div>
        <div class="diag-row">
          <div class="label">Camera — analyze now (vision → reasoning)</div>
          <select class="notify-select diag-camera-select">${this._renderCameraOptions(d)}</select>
          <button class="btn diag-camera-run">Run</button>
        </div>
      </div>
    </div>

    <!-- FLOOR PLAN EDITOR — full width below settings grid; its own sub-tab -->
    <div class="panel settings-extra-panel" data-section="floorplan" style="margin-top:16px;">
      <div class="head">
        <span>Floor Plan Editor</span>
        <span class="side">LAYOUT</span>
      </div>
      <div class="fp-editor" id="fp-editor-wrap">
        ${this._renderFloorPlanEditor(d)}
      </div>
    </div>

    <!-- DOORBELL TRAINING — backlog scan + analysed-event dataset -->
    <div class="panel settings-extra-panel" data-section="cameras" style="margin-top:16px;">
      <div class="head">
        <span>Doorbell Training</span>
        <span class="side">DATASET</span>
      </div>
      <div class="dbt-intro">Analysed doorbell events — JARVIS's visitor training data. Each press is logged automatically; run a backlog scan to mine the Nest recorded-event history into the dataset.</div>
      ${this._renderDoorbellTraining(d)}
    </div>

    <!-- GOVERNANCE — kernel enforcement kill-switches (owner control surface) -->
    <div class="panel settings-extra-panel" data-section="governance" style="margin-top:16px;">
      <div class="head">
        <span>Governance</span>
        <span class="side">ENFORCEMENT</span>
      </div>
      <div class="mem-sub">JARVIS's kernel brings each capability online along a shadow → parity → enforce ladder, each behind a kill-switch. Here you control those switches: the opt-in capabilities ship OFF (enable when you're ready), and the live safety guards ship ON (leave them on). Changes take effect immediately and survive a restart.</div>
      <div class="gov-body" id="gov-body"><div class="mem-sub">Loading governance switches…</div></div>
      <div class="gov-evidence" id="gov-evidence"></div>
      <div class="gov-stepup" id="gov-stepup"></div>
    </div>

  </div>
  ` : ''}

  ${this._currentTab === 'intrusion' ? `
  <!-- ═══ INTRUSION TAB ═══ -->
  <div class="logs-tab">
    <!-- INTRUSION / SECURITY -->
    <div class="panel">
      <div class="head">
        <span>Intrusion</span>
        <span class="side" id="intr-status">…</span>
      </div>
      <div class="mem-sub">Last intrusion snapshot and false-alarm call-off. When JARVIS confirms an intruder on camera it grabs a still; if it's not real, call it off here or say "it's a false alarm".</div>
      <div class="intr-body" id="intr-body">
        <div class="mmwave-empty">Loading…</div>
      </div>
    </div>

    <!-- INTRUSION LOG + TRAINING -->
    <div class="panel">
      <div class="head">
        <span>Intrusion Log</span>
        <span class="side" id="ilog-learn">…</span>
      </div>
      <div class="mem-sub">Every intrusion event with its snapshot. Mark each one <b>real</b> or <b>false alarm</b> — JARVIS learns from your labels and stops firing the low-confidence alerts for patterns you keep calling false. A confirmed intrusion always alerts, no matter what it has learned.</div>
      <div class="doclib-controls">
        <button class="cam-diag-btn" id="ilog-refresh">⟳ REFRESH</button>
      </div>
      <div class="ilog-body" id="ilog-body">
        <div class="mmwave-empty">Loading…</div>
      </div>
    </div>
  </div>
  ` : ''}

  ${this._currentTab === 'suggestions' ? `
  <div class="logs-tab">
    <div class="panel">
      <div class="head"><span>SUGGESTIONS</span></div>
      <div class="sug-tab-intro">Automations JARVIS has learned from watching your
        routines. Review each — approve to create it in Home Assistant, or dismiss
        it. Nothing runs until you approve, and you can see the exact automation
        before deciding.</div>
      ${this._renderSuggestions(d)}
    </div>
  </div>
  ` : ''}

  ${this._currentTab === 'logs' ? `
  <div class="logs-tab">
    <div class="panel">
      <div class="head">
        <span>System Log</span>
        <span class="side">JARVIS INTERNAL</span>
      </div>
      <div class="log-filters">
        <input id="log-search" class="log-search" type="text" placeholder="search…" autocomplete="off" value="${this._esc(this._logSearch || '')}" />
        <button class="log-filter ${(this._logFilter || 'all') === 'all' ? 'active' : ''}" data-filter="all">ALL</button>
        <button class="log-filter ${this._logFilter === 'CONV' ? 'active' : ''}" data-filter="CONV">CONV</button>
        <button class="log-filter ${this._logFilter === 'LOCAL' ? 'active' : ''}" data-filter="LOCAL">LOCAL</button>
        <button class="log-filter ${this._logFilter === 'AGENT' ? 'active' : ''}" data-filter="AGENT">AGENT</button>
        <button class="log-filter ${this._logFilter === 'GATE' ? 'active' : ''}" data-filter="GATE">GATE</button>
        <button class="log-filter ${this._logFilter === 'DEDUP' ? 'active' : ''}" data-filter="DEDUP">DEDUP</button>
        <button class="log-filter ${this._logFilter === 'CLASSIFY' ? 'active' : ''}" data-filter="CLASSIFY">CLASSIFY</button>
        <button class="log-filter ${this._logFilter === 'CAMERA' ? 'active' : ''}" data-filter="CAMERA">CAMERA</button>
        <button class="log-filter ${this._logFilter === 'ROUTE' ? 'active' : ''}" data-filter="ROUTE">ROUTE</button>
        <button class="log-filter ${this._logFilter === 'ERROR' ? 'active' : ''}" data-filter="ERROR">ERROR</button>
        <button id="log-download" class="log-download-btn" title="Download the current system-log view as a .txt file">⬇ DOWNLOAD LOGS</button>
      </div>
      <div class="log-count" id="log-count"></div>
      <div id="debug-log-entries" class="log-entries">
        <div class="log-loading">Loading...</div>
      </div>
    </div>
  </div>
  ` : ''}

  ${this._currentTab === 'memory' ? `
  <!-- ═══ MEMORY TAB ═══ -->
  <div class="mem-tab">
    <div class="panel">
      <div class="head">
        <span>What JARVIS Knows</span>
        <span class="side" id="mem-count">— FACTS</span>
      </div>
      <div class="mem-sub">Durable facts &amp; preferences JARVIS recalls in conversation. Give it a <b>what</b> and an <b>is</b> — both fields — then TEACH, or forget anything with ✕.</div>
      <div class="mem-teach">
        <input id="mem-key" class="mem-input" placeholder="what  (e.g. trash day)" autocomplete="off" />
        <input id="mem-val" class="mem-input" placeholder="is  (e.g. Tuesday)" autocomplete="off" />
        <select id="mem-subject" class="mem-input mem-select">
          <option value="household">Household</option>
          <option value="primary">About me</option>
          <option value="people">People</option>
        </select>
        <button id="mem-add" class="mem-btn" disabled title="Fill in both the “what” and the “is” fields">TEACH</button>
      </div>
      <label class="mem-people-toggle" title="When on, the People topic (residents, guests, neighbours, family) is one shared household directory everyone recalls. When off, each resident keeps their own people notes, private to them.">
        <input type="checkbox" id="mem-people-shared" ${this._data()?.config?.people_topic_shared !== false ? 'checked' : ''} />
        <span>Share the <b>People</b> topic across the household <span class="mem-people-hint">(off = each resident keeps their own)</span></span>
      </label>
      <div id="mem-status" class="mem-status" role="status" aria-live="polite"></div>
      <div id="memory-list" class="mem-list"><div class="mem-empty">Loading…</div></div>
    </div>

    <div class="panel">
      <div class="head">
        <span>Person Routines</span>
        <span class="side">LEARNED</span>
      </div>
      <div class="mem-sub">Habits JARVIS has confidently attributed to one person, from 30 days of sole-occupant activity — separate from household-wide facts above.</div>
      <div id="proutine-list" class="mem-list"><div class="mem-empty">Loading…</div></div>
    </div>

    <div class="panel">
      <div class="head">
        <span>Recent Briefings</span>
        <span class="side">FULL TEXT</span>
      </div>
      <div class="mem-sub">The full briefings JARVIS delivered — read here when a phone notification truncated a long one.</div>
      <div id="briefings-list" class="mem-list"><div class="mem-empty">Loading…</div></div>
    </div>
  </div>
  ` : ''}

  ${this._currentTab === 'chat' ? `
  <!-- ═══ CHAT TAB (issue #322) ═══ -->
  <div class="chat-tab">
    <div class="panel chat-panel">
      <div class="head">
        <span>Talk to JARVIS</span>
        <span class="side">${this._chatAgentLabel()}</span>
      </div>
      <div id="chat-log" class="chat-log">${this._renderChatMessages()}</div>
      <div class="chat-compose">
        <textarea id="chat-input" class="chat-input" rows="1" placeholder="Type a message — Enter to send, Shift+Enter for a new line" ${this._chatBusy ? 'disabled' : ''} autocomplete="off"></textarea>
        <button id="chat-send" class="chat-send" ${this._chatBusy ? 'disabled' : ''} title="Send">${this._chatBusy ? '…' : 'SEND'}</button>
      </div>
      <div class="chat-hint">Same brain as voice &amp; the HA Assist box — it can answer questions and control the home. History clears on reload. <button id="chat-clear" class="chat-clear">clear</button></div>
    </div>

    <!-- SAY SOMETHING (TTS compose, moved to the Chat tab with speaker selection) -->
    <div class="panel chat-announce-panel" style="margin-top:14px;">
      <div class="head">
        <span>Say Something</span>
        <span class="side">ANNOUNCE</span>
      </div>
      <div class="rule-list">
        <div class="mode-bind-row">
          <label>Speaker <span class="mode-bind-sub">broadcast to all announcement speakers, or pick one specific speaker</span></label>
          <select class="cfg-field" id="announce-speaker">${this._announceSpeakerOptions(this._announceSpeaker || '')}</select>
        </div>
        <div class="mode-bind-row">
          <label>To <span class="mode-bind-sub">optional &mdash; a person ("Dad"); blank announces to everyone</span></label>
          <input class="cfg-field cfg-text" id="announce-to" type="text" placeholder="(optional) who it's for">
        </div>
        <textarea class="cfg-field cfg-text" id="announce-msg" rows="2" placeholder="Type a message for JARVIS to speak on the selected speaker(s)&hellip;"></textarea>
        <div class="announce-send-row"><button class="btn" id="announce-send">Speak</button></div>
      </div>
    </div>
  </div>
  ` : ''}

  <!-- FOOTER -->
  <div class="footer">
    <div>NODE: <span class="hl">HOMEASSISTANT.LOCAL</span></div>
    <div class="mid">// JARVIS · v${this._liveData?.version || '—'} · ${this._currentTab.toUpperCase()}</div>
    <div>STATUS: <span class="hl">NOMINAL</span></div>
  </div>

  <!-- Toast container -->
  <div class="toast-wrap" id="toast-wrap"></div>

  <!-- AREA DETAIL (drill-down) -->
  ${this._renderAreaDetail(d)}

  <!-- ROOM LIGHTS (per-light list + toggles, #234) -->
  ${this._renderAreaLightsPopover()}
</div>
    `;
  }

  _renderAreaLightsPopover() {
    const p = this._lightsPopover;
    if (!p) return '';
    const rows = (() => {
      if (p.lights === null) {
        return `<div class="alp-loading">Loading lights…</div>`;
      }
      if (!p.lights.length) {
        return `<div class="alp-loading">No controllable lights in this room.</div>`;
      }
      return p.lights.map(l => `
        <button class="alp-row ${l.on ? 'on' : ''}" data-light-eid="${this._esc(l.entity_id)}" data-light-on="${l.on ? '1' : '0'}">
          <span class="alp-dot"></span>
          <span class="alp-name">${this._esc(l.name)}</span>
          <span class="alp-state">${l.on ? 'ON' : 'OFF'}</span>
        </button>`).join('');
    })();
    const anyOn = Array.isArray(p.lights) && p.lights.some(l => l.on);
    return `
      <div class="area-lights-overlay" id="area-lights-overlay">
        <div class="area-lights-card">
          <div class="alp-head">
            <span class="alp-title">${this._esc(p.name || 'Lights')}</span>
            <button class="alp-close" aria-label="Close">✕</button>
          </div>
          <div class="alp-list">${rows}</div>
          <div class="alp-foot">
            <button class="alp-all-off" ${anyOn ? '' : 'disabled'}>Turn all off</button>
          </div>
        </div>
      </div>`;
  }

  async _openAreaLights(areaId, name) {
    if (!this._hass || !areaId) return;
    this._lightsPopover = { areaId, name, lights: null };
    this._render();
    try {
      const res = await this._hass.callWS({ type: 'jarvis/area_lights', area_id: areaId });
      // Ignore if the user already closed it or opened a different room.
      if (this._lightsPopover && this._lightsPopover.areaId === areaId) {
        this._lightsPopover.lights = Array.isArray(res?.lights) ? res.lights : [];
        if (res?.name) this._lightsPopover.name = res.name;
        this._render();
      }
    } catch (err) {
      if (this._lightsPopover && this._lightsPopover.areaId === areaId) {
        this._lightsPopover.lights = [];
        this._render();
      }
      this._toast('✗ lights — ' + (err && err.message || err), 'err');
    }
  }

  _closeAreaLights() {
    this._lightsPopover = null;
    this._render();
  }

  async _toggleOneLight(entityId, isOn) {
    if (!this._hass || !entityId) return;
    try {
      await this._hass.callService('light', isOn ? 'turn_off' : 'turn_on', { entity_id: entityId });
      // Optimistic local flip so the row updates immediately.
      const p = this._lightsPopover;
      if (p && Array.isArray(p.lights)) {
        const row = p.lights.find(l => l.entity_id === entityId);
        if (row) row.on = !isOn;
        this._render();
      }
      setTimeout(() => { try { this._fetchLiveData(); } catch (e) {} }, 500);
    } catch (err) {
      this._toast('✗ light — ' + (err && err.message || err), 'err');
    }
  }

  // ─── Event wiring ────────────────────────────────────────────────────────

  // ── Config-flow parity cards (9.19.0) ──────────────────────────────────────
  // Every non-secret field from the integration's Configure flow, mirrored into
  // the main panel. Secrets (provider API keys, the IMAP password) stay in the
  // config flow / secrets.yaml and are never entered here. Headings are mapped to
  // sub-sections in _stampSettingsSections(); controls use the shared cfg-field /
  // toggle wiring (bedroom areas use the dedicated chip handler, like lab areas).
  _renderConfigParity(d) {
    const c = (d && d.config) || {};
    const esc = (v) => this._esc(String(v == null ? '' : v));
    const tog = (key, on) =>
      `<button class="toggle-btn ${on ? 'on' : 'off'}" data-cfg-key="${key}" data-cfg-val="${on ? 'false' : 'true'}">${on ? 'ON' : 'OFF'}</button>`;
    const presets = Array.isArray(c.directive_presets) ? c.directive_presets : [];
    const areas = (d && d.areasGrid) || [];
    const bed = Array.isArray(c.bedroom_areas) ? c.bedroom_areas : [];
    const bedChips = areas.length
      ? areas.map(a => `<button class="area-chip ${bed.includes(a.id) ? 'on' : ''}" data-bedroom-area="${esc(a.id)}">${esc(a.name)}</button>`).join('')
      : '<span class="mode-bind-empty">No rooms detected yet.</span>';

    return `
      <!-- PERSONA & CORE (config-flow parity) -->
      <div class="panel">
        <div class="head"><span>Persona &amp; Core</span><span class="side">IDENTITY · DIRECTIVE</span></div>
        <div class="mem-sub">Who JARVIS is and how it addresses you. A custom directive overrides the preset when set.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Form of address <span class="mode-bind-sub">pick one or type your own</span></label><input class="cfg-field cfg-text" type="text" data-cfg-key="honorific" list="jx-dl-honorific-form" value="${esc(c.honorific || '')}" placeholder="sir" autocomplete="off">${this._honorificDatalist('jx-dl-honorific-form')}</div>
          <div class="cfg-row"><label>Per-person address <span class="mode-bind-sub">pick a person → their form of address (#597)</span></label>${this._renderKvMap('honorific_by_person', c.honorific_by_person, { keyType: 'entity:person', valType: 'honorific', addLabel: '+ Person', empty: 'None — everyone gets the form of address above.' })}</div>
          <div class="cfg-row"><label>Only when sole occupant <span class="mode-bind-sub">use a person's address only when they're the only one home</span></label>${tog("honorific_require_sole_occupant", c.honorific_require_sole_occupant !== false)}</div>
          <div class="cfg-row"><label>Directive preset</label><select class="cfg-field" data-cfg-key="directive_preset">${this._opts(presets, String(c.directive_preset || ''))}</select></div>
          <div class="cfg-row"><label>Custom directive <span class="mode-bind-sub">overrides preset</span></label><textarea class="cfg-field cfg-text" data-cfg-key="directive" rows="3" placeholder="(optional) a custom standing directive">${esc(c.directive || '')}</textarea></div>
          <div class="cfg-row"><label>Use Home Assistant LLM API</label>${tog('use_hass_api', c.use_hass_api !== false)}</div>
          <div class="cfg-row"><label>Extra HA LLM APIs <span class="mode-bind-sub">comma-separated api ids (MCP, HACS tools)</span></label><input class="cfg-field cfg-text" type="text" data-cfg-key="extra_llm_apis" value="${esc(c.extra_llm_apis || '')}" placeholder="(optional) e.g. mcp-myserver"></div>
          <div class="cfg-row"><label>LLM web-search fallback</label>${tog('web_research_llm_fallback', !!c.web_research_llm_fallback)}</div>
        </div>
      </div>

      <!-- ROUTING (config-flow parity) -->
      <div class="panel">
        <div class="head"><span>Routing</span><span class="side">AREAS · BROADCAST</span></div>
        <div class="mem-sub">Bedroom areas drive sleep detection during quiet hours. The broadcast group is the media_player JARVIS announces through.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Bedroom areas <span class="mode-bind-sub">sleep detection</span></label><div class="area-chips" id="bedroom-area-chips">${bedChips}</div></div>
          <div class="cfg-row"><label>Broadcast group <span class="mode-bind-sub">media_player</span></label><select class="cfg-field" data-cfg-key="broadcast_group">${this._mediaPlayerOptions(c.broadcast_group || '')}</select></div>
        </div>
      </div>

      <!-- QUIET HOURS (config-flow parity) -->
      <div class="panel">
        <div class="head"><span>Quiet Hours</span><span class="side">${esc(c.observer_quiet_start || '22:00')}–${esc(c.observer_quiet_end || '07:00')}</span></div>
        <div class="mem-sub">Between these times JARVIS stays quiet — proactive announcements, briefings and the Observer back off.</div>
        <div class="home-cfg">
          <div class="cfg-row">
            <label>Quiet window <span class="cfg-hint">start → end</span></label>
            <span style="display:flex;gap:6px;align-items:center;">
              <input class="cfg-field" type="time" data-cfg-key="observer_quiet_start" value="${esc(c.observer_quiet_start || '22:00')}">
              <span style="color:var(--text-dim);font-size:10px;">to</span>
              <input class="cfg-field" type="time" data-cfg-key="observer_quiet_end" value="${esc(c.observer_quiet_end || '07:00')}">
            </span>
          </div>
        </div>
      </div>

      <!-- IDENTITY (config-flow parity) -->
      <div class="panel">
        <div class="head"><span>Identity</span><span class="side">RECOGNITION</span></div>
        <div class="mem-sub">Per-person recognition. The voice-fingerprint tier needs a GPU; the face-match confidence lives in the Cameras card.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Per-person recognition</label>${tog('identity_enabled', c.identity_enabled !== false)}</div>
          <div class="cfg-row"><label>Voice fingerprint <span class="mode-bind-sub">needs a GPU</span></label>${tog('identity_voice_fingerprint', !!c.identity_voice_fingerprint)}</div>
          <div class="cfg-row"><label>Voice recognition source</label><input class="cfg-field cfg-text" type="text" data-cfg-key="voice_recognition_source" value="${esc(c.voice_recognition_source || '')}" placeholder="(optional)"></div>
          <div class="cfg-row"><label>Auto-enroll new voices</label>${tog('voice_recognition_auto_enroll', c.voice_recognition_auto_enroll !== false)}</div>
        </div>
      </div>

      <!-- EMAIL / IMAP (config-flow parity; password stays in secrets.yaml) -->
      <div class="panel">
        <div class="head"><span>Email (IMAP)</span><span class="side">READ-ONLY INBOX</span></div>
        <div class="mem-sub">Read-only inbox access. The <b>password is not entered here</b> — set it in Settings → Devices &amp; Services → JARVIS → Configure → Email (it lives in Home Assistant secrets.yaml).</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Enabled</label>${tog('imap_enabled', !!c.imap_enabled)}</div>
          <div class="cfg-row"><label>Host</label><input class="cfg-field cfg-text" type="text" data-cfg-key="imap_host" value="${esc(c.imap_host || '')}" placeholder="imap.example.com"></div>
          <div class="cfg-row"><label>Port</label><input class="cfg-field cfg-num" type="number" min="1" max="65535" step="1" data-cfg-key="imap_port" value="${c.imap_port ?? 993}" placeholder="993"></div>
          <div class="cfg-row"><label>User</label><input class="cfg-field cfg-text" type="text" data-cfg-key="imap_user" value="${esc(c.imap_user || '')}" placeholder="you@example.com"></div>
          <div class="cfg-row"><label>Folder</label><input class="cfg-field cfg-text" type="text" data-cfg-key="imap_folder" value="${esc(c.imap_folder || 'INBOX')}" placeholder="INBOX"></div>
          <div class="cfg-row"><label>SSL</label>${tog('imap_ssl', c.imap_ssl !== false)}</div>
        </div>
      </div>
    `;
  }

  // ── Settings audit (9.166.0) ──────────────────────────────────────────────
  // Surfaces 38 previously UI-less writable keys as real controls. Each card's
  // heading is mapped to a sub-section in _stampSettingsSections(); every control
  // uses a literal data-cfg-key (writable-parity) and reads d.config?.<key>
  // (read-back parity) so it reflects the stored value instead of a default.
  // List fields use data-cfg-parse="csv"; map fields use data-cfg-parse="json".
  _renderAuditedSettings(d) {
    const esc = (v) => this._esc(String(v == null ? '' : v));
    const csvV = (v) => esc((Array.isArray(v) ? v : []).join(', '));
    const jsnV = (v) => esc(JSON.stringify((v && typeof v === 'object') ? v : {}, null, 2));
    // Booleans precomputed with each key's canonical default (opt-in vs opt-out).
    const b = {
      opening_watch_enabled:           !!(d.config?.opening_watch_enabled),
      intrusion_require_corroboration: d.config?.intrusion_require_corroboration !== false,
      lockdown_auto_on_arm:            d.config?.lockdown_auto_on_arm !== false,
      observer_proactive:              d.config?.observer_proactive !== false,
      arrival_push_enabled:            !!(d.config?.arrival_push_enabled),
      proactive_questions_interactive: d.config?.proactive_questions_interactive !== false,
      quiet_hours_push_critical_only:  !!(d.config?.quiet_hours_push_critical_only),
      briefing_include_presence:       d.config?.briefing_include_presence !== false,
      ollama_keep_warm:                d.config?.ollama_keep_warm !== false,
      goals_kernel_authoritative:      d.config?.goals_kernel_authoritative !== false,
      camera_audio_enabled:            !!(d.config?.camera_audio_enabled),
      camera_listen_enabled:           !!(d.config?.camera_listen_enabled),
    };
    return `
      <!-- OPENING WATCH (settings audit) -->
      <div class="panel">
        <div class="head"><span>Opening Watch</span><span class="side">CAMERAS</span></div>
        <div class="mem-sub">Periodically re-check doors &amp; windows left open via camera vision (issue #530).</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Opening watch <span class="mode-bind-sub">periodic open-cover vision sweep</span></label><button class="toggle-btn ${b.opening_watch_enabled ? 'on' : 'off'}" data-cfg-key="opening_watch_enabled" data-cfg-val="${b.opening_watch_enabled ? 'false' : 'true'}">${b.opening_watch_enabled ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Sweep interval <span class="cfg-sub">minutes</span></label><input class="cfg-field cfg-num" type="number" min="1" max="1440" step="1" data-cfg-key="opening_watch_interval_min" value="${d.config?.opening_watch_interval_min ?? ''}" placeholder="30"></div>
        </div>
      </div>

      <!-- SENTINEL ZONES & LOCKDOWN (settings audit) -->
      <div class="panel">
        <div class="head"><span>Sentinel Zones &amp; Lockdown</span><span class="side">INTRUSION</span></div>
        <div class="mem-sub">Fine-tune intrusion corroboration and the indoor/outdoor zone model the Sentinel reasons over.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Require corroboration <span class="mode-bind-sub">a second signal before escalating</span></label><button class="toggle-btn ${b.intrusion_require_corroboration ? 'on' : 'off'}" data-cfg-key="intrusion_require_corroboration" data-cfg-val="${b.intrusion_require_corroboration ? 'false' : 'true'}">${b.intrusion_require_corroboration ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Auto-lockdown on arm <span class="mode-bind-sub">run the sweep when the alarm arms</span></label><button class="toggle-btn ${b.lockdown_auto_on_arm ? 'on' : 'off'}" data-cfg-key="lockdown_auto_on_arm" data-cfg-val="${b.lockdown_auto_on_arm ? 'false' : 'true'}">${b.lockdown_auto_on_arm ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Inward depth <span class="cfg-sub">rooms deep a breach must reach</span></label><input class="cfg-field cfg-num" type="number" min="1" max="10" step="1" data-cfg-key="intrusion_inward_depth" value="${d.config?.intrusion_inward_depth ?? ''}" placeholder="2"></div>
          <div class="cfg-row"><label>Spread zones <span class="cfg-sub">motion across N zones ⇒ moving through</span></label><input class="cfg-field cfg-num" type="number" min="1" max="10" step="1" data-cfg-key="intrusion_spread_zones" value="${d.config?.intrusion_spread_zones ?? ''}" placeholder="2"></div>
          <div class="cfg-row"><label>Outdoor areas <span class="mode-bind-sub">tap the rooms that are outdoors</span></label>${this._renderEnumMulti('outdoor_areas', (d.areasGrid || []).map(a => [a.id, a.name]), d.config?.outdoor_areas)}</div>
          <div class="cfg-row"><label>Outdoor entities <span class="mode-bind-sub">type to find outdoor sensors</span></label>${this._renderEntityMulti('outdoor_entities', d.config?.outdoor_entities, { placeholder: 'type to find an entity…' })}</div>
          <div class="cfg-row"><label>Indoor entities <span class="mode-bind-sub">type to find indoor sensors</span></label>${this._renderEntityMulti('indoor_entities', d.config?.indoor_entities, { placeholder: 'type to find an entity…' })}</div>
        </div>
      </div>

      <!-- HAZARD, ENERGY & APPLIANCES (settings audit) -->
      <div class="panel">
        <div class="head"><span>Hazard, Energy &amp; Appliances</span><span class="side">MONITORS</span></div>
        <div class="mem-sub">Disaster watch radius, energy-mode escalation list, intercom call domains and declared appliance sensors.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Disaster radius <span class="cfg-sub">km from home (EONET)</span></label><input class="cfg-field cfg-num" type="number" min="0" max="20000" step="10" data-cfg-key="hazard_disaster_radius_km" value="${d.config?.hazard_disaster_radius_km ?? ''}" placeholder="300"></div>
          <div class="cfg-row"><label>Energy mode bump <span class="mode-bind-sub">tap the modes that raise energy agency</span></label>${this._renderEnumMulti('energy_mode_bump', [['normal', 'Normal'], ['party', 'Party'], ['lab', 'Lab'], ['movie', 'Movie'], ['guest', 'Guest'], ['away', 'Away'], ['focus', 'Focus']].concat(Object.keys((d.config && d.config.custom_modes && typeof d.config.custom_modes === 'object') ? d.config.custom_modes : {}).map(m => [m, m])), d.config?.energy_mode_bump)}</div>
          <div class="cfg-row"><label>Call integration domains <span class="mode-bind-sub">extra VoIP/SIP domains (#554)</span></label><input class="cfg-field cfg-text" type="text" data-cfg-key="call_integration_domains" value="${esc(d.config?.call_integration_domains || '')}" placeholder="voip, sip_custom"></div>
          <div class="cfg-row"><label>Appliance sensors <span class="mode-bind-sub">name an appliance → pick its power/energy sensor</span></label>${this._renderKvMap('appliance_sensors', d.config?.appliance_sensors, { keyType: 'text', valType: 'entity:sensor', addLabel: '+ Appliance', empty: 'None — appliances are auto-detected.' })}</div>
        </div>
      </div>

      <!-- OBSERVER & ROUTINE LEARNING (settings audit) -->
      <div class="panel">
        <div class="head"><span>Observer &amp; Routine Learning</span><span class="side">COGNITION</span></div>
        <div class="mem-sub">Thresholds for the Observer's proactive salience and the routine-pattern learner.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Observer proactive remarks</label><button class="toggle-btn ${b.observer_proactive ? 'on' : 'off'}" data-cfg-key="observer_proactive" data-cfg-val="${b.observer_proactive ? 'false' : 'true'}">${b.observer_proactive ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Cognition threshold <span class="cfg-sub">0–1 salience bar</span></label><input class="cfg-field cfg-num" type="number" min="0" max="1" step="0.01" data-cfg-key="cognition_threshold" value="${d.config?.cognition_threshold ?? ''}" placeholder="0.6"></div>
          <div class="cfg-row"><label>Pattern min occurrences <span class="cfg-sub">repeats before learning</span></label><input class="cfg-field cfg-num" type="number" min="1" max="100" step="1" data-cfg-key="pattern_min_occurrences" value="${d.config?.pattern_min_occurrences ?? ''}" placeholder="4"></div>
          <div class="cfg-row"><label>Pattern confidence <span class="cfg-sub">0–1 threshold</span></label><input class="cfg-field cfg-num" type="number" min="0" max="1" step="0.01" data-cfg-key="pattern_confidence" value="${d.config?.pattern_confidence ?? ''}" placeholder="0.55"></div>
        </div>
      </div>

      <!-- ANTICIPATION & PRESENCE (settings audit) -->
      <div class="panel">
        <div class="head"><span>Anticipation &amp; Presence</span><span class="side">ARRIVALS</span></div>
        <div class="mem-sub">Arrival anticipation, interactive proactive questions, quiet-hours push policy and presence-only entities.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Arrival push <span class="mode-bind-sub">also push the "heading home" alert</span></label><button class="toggle-btn ${b.arrival_push_enabled ? 'on' : 'off'}" data-cfg-key="arrival_push_enabled" data-cfg-val="${b.arrival_push_enabled ? 'false' : 'true'}">${b.arrival_push_enabled ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Interactive questions <span class="mode-bind-sub">open the mic for proactive questions</span></label><button class="toggle-btn ${b.proactive_questions_interactive ? 'on' : 'off'}" data-cfg-key="proactive_questions_interactive" data-cfg-val="${b.proactive_questions_interactive ? 'false' : 'true'}">${b.proactive_questions_interactive ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Quiet-hours: critical push only</label><button class="toggle-btn ${b.quiet_hours_push_critical_only ? 'on' : 'off'}" data-cfg-key="quiet_hours_push_critical_only" data-cfg-val="${b.quiet_hours_push_critical_only ? 'false' : 'true'}">${b.quiet_hours_push_critical_only ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Min away minutes <span class="cfg-sub">before an arrival counts</span></label><input class="cfg-field cfg-num" type="number" min="0" max="1440" step="1" data-cfg-key="arrival_min_away_minutes" value="${d.config?.arrival_min_away_minutes ?? ''}" placeholder="10"></div>
          <div class="cfg-row"><label>Presence-only entities <span class="mode-bind-sub">seen for presence, never announced</span></label>${this._renderEntityMulti('presence_only_entities', d.config?.presence_only_entities, { placeholder: 'type to find an entity…' })}</div>
        </div>
      </div>

      <!-- ANNOUNCEMENT & TTS ENGINES (settings audit) -->
      <div class="panel">
        <div class="head"><span>Announcement &amp; TTS Engines</span><span class="side">SPEECH</span></div>
        <div class="mem-sub">TTS engine selection, a premium engine for chosen contexts, local-model warmth and briefing presence context.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Keep model warm <span class="mode-bind-sub">hold the local model in VRAM</span></label><button class="toggle-btn ${b.ollama_keep_warm ? 'on' : 'off'}" data-cfg-key="ollama_keep_warm" data-cfg-val="${b.ollama_keep_warm ? 'false' : 'true'}">${b.ollama_keep_warm ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Briefing presence context</label><button class="toggle-btn ${b.briefing_include_presence ? 'on' : 'off'}" data-cfg-key="briefing_include_presence" data-cfg-val="${b.briefing_include_presence ? 'false' : 'true'}">${b.briefing_include_presence ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>TTS engine <span class="mode-bind-sub">"auto" picks per install</span></label><select class="cfg-field" data-cfg-key="tts_engine">${this._ttsEntityOptions(d.config?.tts_engine, { auto: true })}</select></div>
          <div class="cfg-row"><label>Premium TTS engine <span class="mode-bind-sub">blank = none</span></label><select class="cfg-field" data-cfg-key="tts_premium_engine">${this._ttsEntityOptions(d.config?.tts_premium_engine, { auto: false, placeholder: '— none —' })}</select></div>
          <div class="cfg-row"><label>Premium TTS contexts <span class="mode-bind-sub">tap the contexts that use the premium engine</span></label>${this._renderEnumMulti('tts_premium_contexts', [['briefing', 'Briefing'], ['camera', 'Camera'], ['doorbell', 'Doorbell'], ['recognition', 'Recognition'], ['sentinel', 'Sentinel alerts'], ['reminder', 'Reminders'], ['routine', 'Routine'], ['announcement', 'Announcements'], ['summary', 'Summary'], ['appliance', 'Appliance'], ['reply', 'Reply'], ['chat', 'Chat']], d.config?.tts_premium_contexts)}</div>
        </div>
      </div>

      <!-- VOICE IDENTITY & CONFIRMATION (settings audit) -->
      <div class="panel">
        <div class="head"><span>Voice Identity &amp; Confirmation</span><span class="side">IDENTITY</span></div>
        <div class="mem-sub">Local speaker-ID thresholds, confirm-before-acting entities and per-satellite audio/start overrides.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Trust threshold <span class="cfg-sub">cosine ≥ this ⇒ trusted</span></label><input class="cfg-field cfg-num" type="number" min="0" max="1" step="0.01" data-cfg-key="voice_local_trust_threshold" value="${d.config?.voice_local_trust_threshold ?? ''}" placeholder="0.75"></div>
          <div class="cfg-row"><label>Guess threshold <span class="cfg-sub">cosine ≥ this ⇒ panel guess</span></label><input class="cfg-field cfg-num" type="number" min="0" max="1" step="0.01" data-cfg-key="voice_local_guess_threshold" value="${d.config?.voice_local_guess_threshold ?? ''}" placeholder="0.55"></div>
          <div class="cfg-row"><label>Min samples <span class="cfg-sub">enrolled before trusting</span></label><input class="cfg-field cfg-num" type="number" min="1" max="50" step="1" data-cfg-key="voice_local_min_samples" value="${d.config?.voice_local_min_samples ?? ''}" placeholder="2"></div>
          <div class="cfg-row"><label>Voice-confirm entities <span class="mode-bind-sub">type to find locks / covers / alarms to confirm first</span></label>${this._renderEntityMulti('voice_confirm_entities', d.config?.voice_confirm_entities, { placeholder: 'type to find an entity…' })}</div>
          <div class="cfg-row"><label>Satellite audio-out <span class="mode-bind-sub">pick a satellite → the speaker it should play through</span></label>${this._renderKvMap('satellite_audio_out', d.config?.satellite_audio_out, { keyType: 'satellite', valType: 'media_player', addLabel: '+ Satellite', empty: 'None — satellites use their own audio.' })}</div>
          <div class="cfg-row"><label>Satellite start action <span class="mode-bind-sub">pick a satellite → the service to start its mic (ESPHome fallback)</span></label>${this._renderKvMap('satellite_start_action', d.config?.satellite_start_action, { keyType: 'satellite', valType: 'service', addLabel: '+ Satellite', empty: 'None — native start_conversation is used.' })}</div>
        </div>
      </div>

      <!-- DOCUMENT EMBEDDINGS (settings audit) -->
      <div class="panel">
        <div class="head"><span>Document Embeddings</span><span class="side">LIBRARY</span></div>
        <div class="mem-sub">Embedding model and endpoint used to index your document library for semantic recall.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Embed model</label><input class="cfg-field cfg-text" type="text" data-cfg-key="embed_model" value="${esc(d.config?.embed_model || '')}" placeholder="nomic-embed-text"></div>
          <div class="cfg-row"><label>Embed base URL <span class="mode-bind-sub">blank = Ollama base URL</span></label><input class="cfg-field cfg-text" type="text" data-cfg-key="embed_base_url" value="${esc(d.config?.embed_base_url || '')}" placeholder="http://localhost:11434"></div>
        </div>
      </div>

      <!-- GOALS, WELLBEING & MODES (settings audit) -->
      <div class="panel">
        <div class="head"><span>Goals, Wellbeing &amp; Modes</span><span class="side">ADVANCED</span></div>
        <div class="mem-sub">Kernel goal authority, biometric wellbeing entities and custom operational-mode definitions.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Goals kernel authoritative <span class="mode-bind-sub">kernel Plan owns goal step state</span></label><button class="toggle-btn ${b.goals_kernel_authoritative ? 'on' : 'off'}" data-cfg-key="goals_kernel_authoritative" data-cfg-val="${b.goals_kernel_authoritative ? 'false' : 'true'}">${b.goals_kernel_authoritative ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Biometric entities <span class="mode-bind-sub">name a metric (heart_rate, sleep_stage…) → pick its sensor</span></label>${this._renderKvMap('biometric_entities', d.config?.biometric_entities, { keyType: 'text', valType: 'entity:sensor', addLabel: '+ Metric', empty: 'None — biometrics are auto-detected.' })}</div>
          <div class="cfg-row"><label>Custom modes <span class="mode-bind-sub">JSON map: mode name → definition</span></label><textarea class="cfg-field cfg-text" data-cfg-key="custom_modes" data-cfg-parse="json" rows="3" placeholder="{}">${jsnV(d.config?.custom_modes)}</textarea></div>
        </div>
      </div>

      <!-- CAMERA AUDIO — TWO-WAY (talk half, #552) -->
      <div class="panel">
        <div class="head"><span>Camera Audio (Two-Way)</span><span class="side">INTERCOM</span></div>
        <div class="mem-sub">Let JARVIS speak through a camera's speaker via go2rtc's backchannel (Frigate or HA go2rtc). Runs on the LAN, so it works even remotely over Nabu Casa. Ships <b>muted</b> — nothing speaks through a camera until you turn this on. Listen-only cameras (e.g. Nest) are refused automatically. Use the <code>jarvis.camera_speak</code> service (camera + message) once configured. <b>Listening</b> is the reverse direction — JARVIS can hear a camera on demand (<code>listen_to_camera</code>): a short, bounded capture that's transcribed, never continuous. It ships <b>off</b> and is separately gated below.</div>
        <div class="home-cfg">
          <div class="cfg-row"><label>Camera audio <span class="mode-bind-sub">master gate — muted until requested</span></label><button class="toggle-btn ${b.camera_audio_enabled ? 'on' : 'off'}" data-cfg-key="camera_audio_enabled" data-cfg-val="${b.camera_audio_enabled ? 'false' : 'true'}" data-confirm="Allow JARVIS to speak through your camera speakers? This opens an outbound audio backchannel to configured cameras via go2rtc. It never listens — only speaks — and listen-only cameras are refused. Enable camera talkback?">${b.camera_audio_enabled ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>go2rtc base URL <span class="mode-bind-sub">default http://127.0.0.1:1984</span></label><input class="cfg-field cfg-text" type="text" data-cfg-key="go2rtc_base_url" value="${esc(d.config?.go2rtc_base_url || '')}" placeholder="http://127.0.0.1:1984"></div>
          <div class="cfg-row"><label>Backchannel stream map <span class="mode-bind-sub">pick a camera → type its go2rtc stream name</span></label>${this._renderKvMap('camera_backchannel_map', d.config?.camera_backchannel_map, { keyType: 'camera', valType: 'text', addLabel: '+ Camera', empty: 'None — the camera name is used.' })}</div>
          <div class="cfg-row"><label>Backchannel groups <span class="mode-bind-sub">pick a camera → type its shared-NVR lock group</span></label>${this._renderKvMap('camera_backchannel_groups', d.config?.camera_backchannel_groups, { keyType: 'camera', valType: 'text', addLabel: '+ Camera', empty: 'None — each camera talks independently.' })}</div>
          <div class="cfg-row"><label>Listen to cameras <span class="mode-bind-sub">master gate — off until requested (#552)</span></label><button class="toggle-btn ${b.camera_listen_enabled ? 'on' : 'off'}" data-cfg-key="camera_listen_enabled" data-cfg-val="${b.camera_listen_enabled ? 'false' : 'true'}" data-confirm="Allow JARVIS to LISTEN to your cameras? When you ask (e.g. 'can you hear anyone in the garage'), JARVIS captures a few seconds of that camera's audio and transcribes it. It only listens on demand for a short, bounded window — never continuously. Enable camera listening?">${b.camera_listen_enabled ? 'ON' : 'OFF'}</button></div>
          <div class="cfg-row"><label>Listen source map <span class="mode-bind-sub">pick a camera → type an RTSP URL with audio (optional override)</span></label>${this._renderKvMap('camera_listen_source', d.config?.camera_listen_source, { keyType: 'camera', valType: 'text', addLabel: '+ Camera', empty: 'None — the camera’s own stream is used.' })}</div>
          <div class="cfg-row"><label>Listen STT engine <span class="mode-bind-sub">entity to transcribe with; blank = your voice delegate / any stt.*</span></label><select class="cfg-field" data-cfg-key="camera_listen_stt">${this._sttEntityOptions(d.config?.camera_listen_stt)}</select></div>
        </div>
      </div>
    `;
  }

  _stampSettingsSections() {
    // Assign each Settings card to a sub-section and record it on the element as
    // data-section. Runs while headings are still their original English text, so
    // the mapping is stable even after _localizeDOM() translates the visible text.
    // Matching the *displayed* text (as this used to) silently put every card in
    // "general" on any non-English UI — leaving every other sub-tab empty.
    const root = this.shadowRoot;
    const grid = root && root.querySelector(".settings-grid");
    if (!grid) return;
    // Card heading → section. Unmapped cards fall into "general" so nothing ever
    // disappears (a new/renamed card just shows under General until mapped).
    const MAP = {
      "Residence / Home": "general", "General": "general",
      "Persona & Core": "general", "Routing": "general", "Identity": "general",
      "Quiet Hours": "learning", "Email (IMAP)": "home",
      "Sub-Agents & Automation": "general",
      "Operational Mode": "general", "System Diagnostics": "general",
      "AI Models": "voice", "Briefings": "voice", "Voice Confirmation": "voice",
      "Satellite → Speaker": "voice",
      "Announcement Speakers": "voice",
      "Anticipation & Memory": "learning", "Memory": "learning",
      "Observer Tuning": "learning", "Routine Learning": "learning",
      "Excluded Entities": "learning",
      "Notifications": "safety", "Muted Announcements": "safety", "Sentinel Rules": "safety",
      "Hazard Monitor": "safety", "Energy Management": "safety",
      "Appliances": "safety",
      "Cameras": "cameras", "Diagnostics": "cameras",
      "Doorbell Training": "cameras",
      "Floor Plan Editor": "home", "Wellbeing Context": "home",
      "JARVIS Character & Research": "home", "Document Library": "home",
      // ── Settings audit (9.166.0): new cards grouped into existing sub-sections.
      // Keys use literal '&' because textContent decodes the HTML '&amp;' entity.
      "Opening Watch": "cameras",
      "Sentinel Zones & Lockdown": "safety",
      "Hazard, Energy & Appliances": "safety",
      "Observer & Routine Learning": "learning",
      "Anticipation & Presence": "learning",
      "Announcement & TTS Engines": "voice",
      "Voice Identity & Confirmation": "voice",
      "Document Embeddings": "home",
      "Goals, Wellbeing & Modes": "general",
      "Camera Audio (Two-Way)": "cameras",
    };
    // Inline stroke icons per sub-section (stroke:currentColor so they inherit
    // the button's active/hover colour). floorplan/governance have no grid cards
    // of their own — their content is a full-width extra-panel — but still get an
    // icon + count.
    const ICONS = {
      general: '<svg class="subnav-ico" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.77 1.05 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>',
      voice: '<svg class="subnav-ico" viewBox="0 0 24 24"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v4M8 23h8"/></svg>',
      learning: '<svg class="subnav-ico" viewBox="0 0 24 24"><path d="M12 2a7 7 0 0 1 7 7c0 2.38-1.19 4.47-3 5.74V17a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2v-2.26C6.19 13.47 5 11.38 5 9a7 7 0 0 1 7-7z"/><path d="M9 21h6"/></svg>',
      safety: '<svg class="subnav-ico" viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
      cameras: '<svg class="subnav-ico" viewBox="0 0 24 24"><path d="M23 7l-7 5 7 5V7z"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>',
      home: '<svg class="subnav-ico" viewBox="0 0 24 24"><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg>',
      floorplan: '<svg class="subnav-ico" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 21V9"/></svg>',
      governance: '<svg class="subnav-ico" viewBox="0 0 24 24"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5M2 12l10 5 10-5"/></svg>',
    };

    const counts = {};
    Array.from(grid.children).forEach(card => {
      if (!card.classList || !card.classList.contains("panel")) return;
      const h = card.querySelector(".head span");
      const title = h ? h.textContent.trim() : "";
      const sec = MAP[title] || "general";
      card.dataset.section = sec;
      counts[sec] = (counts[sec] || 0) + 1;
    });
    // Full-width panels that live OUTSIDE the grid also count toward their badge.
    root.querySelectorAll(".settings-page .settings-extra-panel[data-section]").forEach(p => {
      const sec = p.getAttribute("data-section");
      if (sec) counts[sec] = (counts[sec] || 0) + 1;
    });

    // Style dependent '↳' rows as indented tree branches.
    root.querySelectorAll(".settings-page .cfg-row > label").forEach(lbl => {
      if (lbl.textContent.includes("↳")) {
        lbl.closest(".cfg-row")?.classList.add("cfg-subrow");
      }
    });

    // Decorate sub-nav buttons with icon + card-count badge (idempotent per render).
    root.querySelectorAll(".settings-subnav-btn").forEach(btn => {
      const sec = btn.getAttribute("data-settings-section");
      if (sec && ICONS[sec] && !btn.querySelector(".subnav-ico")) {
        btn.insertAdjacentHTML("afterbegin", ICONS[sec]);
      }
      if (sec && counts[sec] && !btn.querySelector(".subnav-count")) {
        const badge = document.createElement("span");
        badge.className = "subnav-count";
        badge.textContent = counts[sec];
        btn.appendChild(badge);
      }
    });

    // Inject a live "filter settings cards" search box into the sub-nav dock.
    const subnav = root.querySelector(".settings-subnav");
    if (subnav && !subnav.querySelector("#settings-card-filter")) {
      const input = document.createElement("input");
      input.id = "settings-card-filter";
      input.className = "settings-filter-input";
      input.type = "search";
      input.placeholder = "Filter settings cards…";
      input.value = this._settingsFilterQuery || "";
      input.addEventListener("input", (e) => {
        this._settingsFilterQuery = e.currentTarget.value;
        this._applySettingsSections();
      });
      subnav.appendChild(input);
    }
  }

  _applySettingsSections() {
    const root = this.shadowRoot;
    const grid = root && root.querySelector(".settings-grid");
    if (!grid) return;
    const active = this._settingsSection || "general";
    const query = (this._settingsFilterQuery || "").trim().toLowerCase();

    // With a filter query active, matching cards show across every section and
    // the sub-nav highlight clears; otherwise it's plain section switching.
    root.querySelectorAll(".settings-subnav-btn").forEach(b => {
      b.classList.toggle("active", !query && b.getAttribute("data-settings-section") === active);
    });
    Array.from(grid.children).forEach(card => {
      if (!card.classList || !card.classList.contains("panel")) return;
      // Read the section stamped at render time (localization-proof), not the
      // possibly-translated heading text.
      const section = card.dataset.section || "general";
      const match = query ? card.textContent.toLowerCase().includes(query) : section === active;
      card.style.display = match ? "" : "none";
    });
    // Full-width panels that live OUTSIDE the grid (Floor Plan Editor,
    // Doorbell Training) carry their own data-section. Without this they render
    // under every sub-tab, since the loop above only touches grid children.
    root.querySelectorAll(".settings-page .settings-extra-panel[data-section]").forEach(p => {
      const section = p.getAttribute("data-section");
      const match = query ? p.textContent.toLowerCase().includes(query) : section === active;
      p.style.display = match ? "" : "none";
    });
  }

  _wire() {
    // Hamburger menu → HA sidebar toggle
    const mBtn = this.shadowRoot.querySelector("#menu-btn");
    if (mBtn) {
      mBtn.addEventListener("click", () => {
        this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }));
      });
    }

    // Lockdown toggle
    const ldBtn = this.shadowRoot.querySelector("#lockdown-btn");
    if (ldBtn) {
      ldBtn.addEventListener("click", async () => {
        const active = !!this._liveData?.lockdown?.active;
        ldBtn.disabled = true;
        try {
          const res = await this._hass.callWS({ type: "jarvis/set_lockdown", on: !active });
          if (res && res.lockdown) {
            if (!this._liveData) this._liveData = {};
            this._liveData.lockdown = res.lockdown;
            this._patchLockdown(this._liveData);   // flip the switch on the WS result, not the next poll
          }
          await this._fetchLiveData();
        } catch (e) {
          console.warn("JARVIS: lockdown toggle failed", e);
        } finally {
          ldBtn.disabled = false;
        }
      });
    }

    // Tab switching
    this.shadowRoot.querySelectorAll(".tab").forEach(tab => {
      tab.addEventListener("click", (e) => {
        const newTab = e.currentTarget.getAttribute("data-tab");
        if (newTab && newTab !== this._currentTab) {
          this._currentTab = newTab;
          this._render();
          if (newTab === "logs") this._fetchDebugLog();
          if (newTab === "memory") { this._fetchKnowledge(); this._fetchPersonRoutines(); this._fetchBriefings(); }
          if (newTab === "chat") this.shadowRoot?.getElementById("chat-input")?.focus();
        }
      });
    });

    // Chat tab (issue #322) — send on button click or Enter (Shift+Enter = newline).
    const chatSend = this.shadowRoot.querySelector("#chat-send");
    if (chatSend) chatSend.addEventListener("click", () => this._sendChat());
    const chatInput = this.shadowRoot.querySelector("#chat-input");
    if (chatInput) {
      chatInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); this._sendChat(); }
      });
      if (this._currentTab === "chat") {
        const log = this.shadowRoot.getElementById("chat-log");
        if (log) log.scrollTop = log.scrollHeight;
      }
    }
    const chatClear = this.shadowRoot.querySelector("#chat-clear");
    if (chatClear) chatClear.addEventListener("click", () => this._clearChat());

    // Settings sub-navigation: switch section without a full re-render (cards
    // stay in the DOM; we just show the active section's cards).
    this.shadowRoot.querySelectorAll(".settings-subnav-btn").forEach(btn => {
      btn.addEventListener("click", (e) => {
        const sec = e.currentTarget.getAttribute("data-settings-section");
        if (sec && sec !== this._settingsSection) {
          this._settingsSection = sec;
          this._applySettingsSections();
          if (sec === "governance") { this._fetchEnforcement(); this._fetchShadowEvidence(); this._fetchStepUp(); }
        }
      });
    });
    // Apply the active section on every render (Settings tab only).
    if (this._currentTab === "settings") {
      this._applySettingsSections();
      this._fetchEnforcement();   // populate the Governance tab's switches
      this._fetchShadowEvidence();   // + the observe-only shadows' accrued evidence
      this._fetchStepUp();           // + the step-up authentication card
    }

    // Global search (issue #209) — header box over entities + sections.
    const gsIn = this.shadowRoot.getElementById("gsearch-input");
    const gsBox = this.shadowRoot.getElementById("gsearch-results");
    if (gsIn) {
      gsIn.addEventListener("input", (e) => this._runGlobalSearch(e.currentTarget.value));
      gsIn.addEventListener("focus", (e) => { if (e.currentTarget.value) this._runGlobalSearch(e.currentTarget.value); });
      gsIn.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          e.currentTarget.value = "";
          if (gsBox) { gsBox.hidden = true; gsBox.innerHTML = ""; }
          e.currentTarget.blur();
        }
      });
      // Hide the dropdown when focus leaves the box — deferred so a result
      // click (which steals focus) still fires before we tear the list down.
      gsIn.addEventListener("blur", () => {
        setTimeout(() => { if (gsBox) gsBox.hidden = true; }, 150);
      });
    }
    if (gsBox) {
      // mousedown (not click) so the pick registers before the input's blur.
      gsBox.addEventListener("mousedown", (e) => {
        const item = e.target.closest(".gs-item");
        if (!item) return;
        e.preventDefault();
        this._onGlobalSearchPick(item);
      });
    }

    // Memory tab: teach a new fact
    const memAdd = this.shadowRoot.querySelector("#mem-add");
    if (memAdd) {
      memAdd.addEventListener("click", () => this._teachKnowledge());
      ["mem-key", "mem-val"].forEach(id => {
        const el = this.shadowRoot.getElementById(id);
        if (el) {
          el.addEventListener("keydown", (e) => {
            if (e.key === "Enter") { e.preventDefault(); this._teachKnowledge(); }
          });
          // #596: enable TEACH only when both fields are filled, and clear a
          // stale hint/error the moment the user starts correcting it.
          el.addEventListener("input", () => {
            this._syncMemTeachBtn();
            this._setMemStatus("", null);
          });
        }
      });
      this._syncMemTeachBtn();            // #596: initial disabled state (both empty)
      // first paint of the tab renders whatever we already have, then refresh
      this._renderKnowledgeList();
      this._renderPersonRoutines();
    }

    // #717: shared vs per-person "People" memory topic.
    const peopleShared = this.shadowRoot.getElementById("mem-people-shared");
    if (peopleShared) {
      peopleShared.addEventListener("change", async (e) => {
        const next = !!e.currentTarget.checked;
        try {
          await this._hass.callWS({ type: "jarvis/update_config", key: "people_topic_shared", value: next });
          this._setMemStatus(next
            ? "The People topic is now shared across the household."
            : "The People topic is now kept per-person.", "ok");
        } catch (err) {
          this._setMemStatus("Couldn’t change the People topic setting.", "err");
          e.currentTarget.checked = !next;
        }
      });
    }

    // Log filter buttons
    this.shadowRoot.querySelectorAll(".log-filter").forEach(btn => {
      btn.addEventListener("click", (e) => {
        const filter = e.currentTarget.getAttribute("data-filter");
        this._logFilter = filter;
        // Update active state
        this.shadowRoot.querySelectorAll(".log-filter").forEach(b => b.classList.remove("active"));
        e.currentTarget.classList.add("active");
        this._fetchDebugLog();
      });
    });

    // #634: export the current System Log view as a .txt (NOT a .log-filter, so
    // the category handler above never treats it as a filter selection).
    const logDownload = this.shadowRoot.querySelector("#log-download");
    if (logDownload && !logDownload._dlWired) {
      logDownload._dlWired = true;
      logDownload.addEventListener("click", () => this._downloadLogs());
    }

    // Log text search — debounced, filters client-side alongside the category buttons
    const logSearch = this.shadowRoot.querySelector("#log-search");
    if (logSearch) {
      logSearch.addEventListener("input", (e) => {
        clearTimeout(this._logSearchDebounce);
        const val = e.currentTarget.value;
        this._logSearchDebounce = setTimeout(() => {
          this._logSearch = val;
          this._fetchDebugLog();
        }, 200);
      });
    }

    // Activity feed search — debounced; updates only the feed rows so the
    // input keeps focus while typing (no full re-render).
    const actSearch = this.shadowRoot.querySelector("#activity-search");
    if (actSearch) {
      actSearch.addEventListener("input", (e) => {
        clearTimeout(this._activitySearchDebounce);
        const val = e.currentTarget.value;
        this._activitySearchDebounce = setTimeout(() => {
          this._activitySearch = val;
          this._updateActivityFeed();
        }, 200);
      });
    }

    // Floor plan tabs — rebuild 3D house
    this.shadowRoot.querySelectorAll(".view-btn").forEach(btn => {
      btn.addEventListener("click", (e) => {
        const t = e.currentTarget, scope = t.getAttribute("data-vscope"), theta = parseFloat(t.getAttribute("data-vtheta"));
        if (this._viewLock && this._viewLock[scope]) return;   // #717: locked view ignores presets
        this._setView(scope, theta);
        t.parentElement.querySelectorAll(".view-btn").forEach(b => b.classList.remove("active"));
        t.classList.add("active");
      });
    });
    this._wireNav();
    this._wireViewButtons();
    this._wireEditorPreviewDrag();

    this.shadowRoot.querySelectorAll(".floor-tab").forEach(btn => {
      btn.addEventListener("click", (e) => {
        const floor = e.currentTarget.getAttribute("data-floor");
        if (floor && floor !== this._currentFloor) {
          this._currentFloor = floor;
          this.shadowRoot.querySelectorAll(".floor-tab").forEach(b => b.classList.remove("active"));
          e.currentTarget.classList.add("active");
          this._build3DHouse();
        }
      });
    });

    // Camera Watch lives on the Command Center; the 3D house on its own tab.
    if (this._currentTab === 'dashboard') {
      this._setupCameras();
      this.shadowRoot.getElementById("cam-diag-btn")
        ?.addEventListener("click", () => this._runCamDiagnostics());
    }
    if (this._currentTab === 'residence') {
      this._build3DHouse();
      this._wire3DDrag();
      this._wireResidenceControls();
      this._fetchMmwave();
    }
    if (this._currentTab === 'settings') {
      this._wireCameraSettings();
      this._wireMode();
      this._wireBio();
      this._wireEnergy();
      this._wireDiagnostics();
      this._wireHazard();
      this._wireBriefings();
      this._wireDocLibrary();
      this._wireMutes();
    }
    if (this._currentTab === 'faces') {
      this._wireFaces();
    }
    if (this._currentTab === 'intrusion') {
      this._wireIntrusion();
      this._wireIntrusionLog();
    }

    // Service-call buttons
    this.shadowRoot.querySelectorAll("[data-svc]").forEach(btn => {
      btn.addEventListener("click", async (e) => {
        const svcAttr = e.currentTarget.getAttribute("data-svc");
        const dataAttr = e.currentTarget.getAttribute("data-svc-data");
        if (!svcAttr || !this._hass) return;
        const [domain, service] = svcAttr.split(".");
        let serviceData = {};
        if (dataAttr) {
          try { serviceData = JSON.parse(dataAttr); } catch (_) { serviceData = {}; }
        }
        try {
          await this._hass.callService(domain, service, serviceData);
          this._toast(`✓ ${svcAttr}`, "ok");
        } catch (err) {
          this._toast(`✗ ${svcAttr} — ${err?.message || err}`, "err");
        }
      });
    });

    // Observer hourly call cap (0 = unlimited). Saves live to runtime_config.
    const rl = this.shadowRoot.querySelector(".rate-limit-input");
    if (rl) {
      rl.addEventListener("change", async () => {
        let v = parseInt(rl.value, 10);
        if (isNaN(v) || v < 0) v = 0;
        rl.value = v;
        await this._saveConfig("classifier_rate_limit", v);
        this._toast(v === 0 ? "✓ hourly cap → unlimited" : `✓ hourly cap → ${v}/hr`, "ok");
      });
    }

    // Area-card light toggles (flat, always-clickable control mirroring the 3D lamp).
    // Skipped entirely when light control is disabled — the pill stays as a pure indicator.
    const _lightCtlOn = (this._liveData && this._liveData.config && this._liveData.config.light_control_enabled) !== false;
    if (_lightCtlOn) {
      this.shadowRoot.querySelectorAll('.area-light').forEach(btn => {
        btn.addEventListener('click', (ev) => {
          ev.stopPropagation();
          const areaId = btn.getAttribute('data-light-area');
          const name = btn.getAttribute('data-area-name') || 'Area';
          // #234: open the per-light list instead of blindly turning them all
          // off — the popover lists each light with its own toggle and keeps a
          // "turn all off" action.
          this._openAreaLights(areaId, name);
        });
      });
    }

    // Room lights popover (#234): per-light toggles + turn-all-off + close.
    const lightsOverlay = this.shadowRoot.querySelector('#area-lights-overlay');
    if (lightsOverlay) {
      lightsOverlay.addEventListener('click', (ev) => {
        if (ev.target === lightsOverlay) this._closeAreaLights();   // backdrop only
      });
      lightsOverlay.querySelector('.alp-close')?.addEventListener('click', () => this._closeAreaLights());
      lightsOverlay.querySelectorAll('.alp-row').forEach(row => {
        row.addEventListener('click', () => {
          const eid = row.getAttribute('data-light-eid');
          const isOn = row.getAttribute('data-light-on') === '1';
          this._toggleOneLight(eid, isOn);
        });
      });
      const allOff = lightsOverlay.querySelector('.alp-all-off');
      if (allOff) {
        allOff.addEventListener('click', async () => {
          const p = this._lightsPopover;
          if (!p) return;
          await this._toggleAreaLights(p.areaId, p.name, true);  // isOn=true → turn_off
          // Reflect the all-off locally, then close.
          if (this._lightsPopover && Array.isArray(this._lightsPopover.lights)) {
            this._lightsPopover.lights.forEach(l => { l.on = false; });
          }
          this._closeAreaLights();
        });
      }
    }

    // Area tiles: click (or Enter/Space) opens the drill-down detail card.
    // The light-toggle pill inside a tile already stopPropagation()s so it
    // doesn't also trigger the expand.
    this.shadowRoot.querySelectorAll('.area[data-area-id]').forEach(tile => {
      const open = () => {
        const id = tile.getAttribute('data-area-id');
        if (!id) return;
        this._expandedArea = id;
        this._render();
      };
      tile.addEventListener('click', open);
      tile.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); }
      });
    });

    // Area detail overlay: close on the ✕ button or a backdrop click.
    const detailOverlay = this.shadowRoot.querySelector('#area-detail-overlay');
    if (detailOverlay) {
      const close = () => { this._expandedArea = null; this._render(); };
      detailOverlay.addEventListener('click', (ev) => {
        if (ev.target === detailOverlay) close();   // backdrop only
      });
      detailOverlay.querySelector('.area-detail-close')?.addEventListener('click', close);
    }

    // Pattern-engine suggestions: approve / dismiss / YAML reveal
    this.shadowRoot.querySelectorAll(".sug").forEach(card => {
      const sid = parseInt(card.getAttribute("data-sug-id"), 10);
      const act = async (action) => {
        if (!this._hass || isNaN(sid)) return;
        try {
          const res = await this._hass.callWS({ type: "jarvis/suggestion_action", suggestion_id: sid, action });
          if (action === "approve") {
            // v7.94.0: approval now installs the automation into HA directly.
            this._toast(res?.installed
              ? `✓ installed — "${res.alias || 'automation'}" is now live in Home Assistant`
              : `✓ approved — advisory only${res?.reason ? ` (${res.reason})` : ''}`, "ok");
          } else {
            this._toast("✓ dismissed", "ok");
          }
          card.style.opacity = "0.35";
          card.querySelectorAll("button").forEach(b => b.disabled = true);
        } catch (err) {
          this._toast(`✗ suggestion — ${err?.message || err}`, "err");
        }
      };
      card.querySelector(".sug-approve")?.addEventListener("click", () => act("approve"));
      card.querySelector(".sug-dismiss")?.addEventListener("click", () => act("dismiss"));
      card.querySelector(".sug-yaml-btn")?.addEventListener("click", () => {
        const pre = card.querySelector(".sug-yaml");
        if (pre) pre.hidden = !pre.hidden;
      });
    });

    // NL automation composer: describe → draft (validated, not installed) →
    // review → install. Nothing is written until Install is clicked.
    const cInput = this.shadowRoot.getElementById("composer-input");
    const cDraftBtn = this.shadowRoot.getElementById("composer-draft");
    const cResult = this.shadowRoot.getElementById("composer-result");
    const cMsg = this.shadowRoot.getElementById("composer-msg");
    const cYaml = this.shadowRoot.getElementById("composer-yaml");
    const cInstall = this.shadowRoot.getElementById("composer-install");
    const cDiscard = this.shadowRoot.getElementById("composer-discard");
    if (cDraftBtn) {
      cDraftBtn.addEventListener("click", async () => {
        const text = (cInput?.value || "").trim();
        if (!text) { this._toast("Describe the automation first", "err"); return; }
        if (!this._hass) return;
        cDraftBtn.disabled = true; cDraftBtn.textContent = "… drafting";
        try {
          const res = await this._hass.callWS({
            type: "jarvis/compose_automation", action: "draft", text });
          if (res?.ok) {
            this._composerDraft = res.draft;
            if (cMsg) cMsg.textContent =
              `Review "${res.draft?.alias || 'automation'}" before installing:`;
            if (cYaml) { cYaml.textContent = res.draft?.yaml || ""; cYaml.hidden = false; }
            if (cInstall) cInstall.hidden = false;
            if (cResult) cResult.hidden = false;
          } else {
            this._composerDraft = null;
            if (cMsg) cMsg.textContent = res?.error || "Couldn't draft that.";
            const attempted = res?.draft?.args
              ? JSON.stringify(res.draft.args, null, 2) : "";
            if (cYaml) { cYaml.textContent = attempted; cYaml.hidden = !attempted; }
            if (cInstall) cInstall.hidden = true;   // never offer install on an invalid draft
            if (cResult) cResult.hidden = false;
          }
        } catch (err) {
          this._toast(`✗ draft — ${err?.message || err}`, "err");
        } finally {
          cDraftBtn.disabled = false; cDraftBtn.textContent = "✎ Draft automation";
        }
      });
    }
    if (cInstall) {
      cInstall.addEventListener("click", async () => {
        if (!this._hass || !this._composerDraft) return;
        cInstall.disabled = true;
        try {
          const res = await this._hass.callWS({
            type: "jarvis/compose_automation", action: "install",
            draft: this._composerDraft });
          if (res?.ok) {
            this._toast(`✓ installed — "${res.alias || 'automation'}" is now live`, "ok");
            this._composerDraft = null;
            if (cResult) cResult.hidden = true;
            if (cInput) cInput.value = "";
          } else {
            this._toast(`✗ ${res?.error || 'install failed'}`, "err");
          }
        } catch (err) {
          this._toast(`✗ install — ${err?.message || err}`, "err");
        } finally {
          cInstall.disabled = false;
        }
      });
    }
    if (cDiscard) {
      cDiscard.addEventListener("click", () => {
        this._composerDraft = null;
        if (cResult) cResult.hidden = true;
      });
    }

    // Goals: cancel an active goal
    this.shadowRoot.querySelectorAll(".goal-cancel").forEach(btn => {
      btn.addEventListener("click", async (e) => {
        const card = e.currentTarget.closest(".goal");
        const gid = parseInt(card?.getAttribute("data-goal-id"), 10);
        if (!this._hass || isNaN(gid)) return;
        e.currentTarget.disabled = true;
        try {
          await this._hass.callWS({ type: "jarvis/goal_action", goal_id: gid, action: "cancel" });
          this._toast("✓ goal cancelled", "ok");
          await this._fetchAndRender();   // #643: force a re-render so the Goals card updates
        } catch (err) {
          this._toast(`✗ cancel — ${err?.message || err}`, "err");
          e.currentTarget.disabled = false;
        }
      });
    });

    // Goals: delete a finished/cancelled goal (tidy the list)
    this.shadowRoot.querySelectorAll(".goal-delete").forEach(btn => {
      btn.addEventListener("click", async (e) => {
        const card = e.currentTarget.closest(".goal");
        const gid = parseInt(card?.getAttribute("data-goal-id"), 10);
        if (!this._hass || isNaN(gid)) return;
        e.currentTarget.disabled = true;
        try {
          await this._hass.callWS({ type: "jarvis/goal_action", goal_id: gid, action: "delete" });
          this._toast("✓ goal deleted", "ok");
          await this._fetchAndRender();   // #643: force a re-render so the Goals card updates
        } catch (err) {
          this._toast(`✗ delete — ${err?.message || err}`, "err");
          e.currentTarget.disabled = false;
        }
      });
    });

    // Goals: write in a new goal from the panel
    const goalInput = this.shadowRoot.querySelector(".goal-new-input");
    const goalBtn = this.shadowRoot.querySelector(".goal-new-btn");
    const submitGoal = async () => {
      const outcome = (goalInput?.value || "").trim();
      if (!this._hass || !outcome) return;
      if (goalBtn) goalBtn.disabled = true;
      if (goalInput) goalInput.disabled = true;
      try {
        await this._hass.callWS({ type: "jarvis/goal_action", action: "create", outcome });
        this._toast("✓ goal added", "ok");
        if (goalInput) goalInput.value = "";
        // #643: the create succeeds but _fetchLiveData() only patches the DOM (no
        // Goals-card refresh unless the area count changed), so the card kept
        // showing "No goals yet" with the input/button stuck disabled. Force a
        // full re-render so the new goal shows and the controls are restored.
        await this._fetchAndRender();
      } catch (err) {
        this._toast(`✗ add — ${err?.message || err}`, "err");
        if (goalBtn) goalBtn.disabled = false;
        if (goalInput) goalInput.disabled = false;
      }
    };
    goalBtn?.addEventListener("click", submitGoal);
    goalInput?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); submitGoal(); }
    });

    // Local LLM base URL (Ollama / GPU server endpoint)
    const customLlmUrl = this.shadowRoot.querySelector(".custom-llm-url-input");
    if (customLlmUrl) {
      customLlmUrl.addEventListener("change", async () => {
        const v = customLlmUrl.value.trim();
        await this._saveConfig("custom_base_url", v);
        this._toast(v ? `✓ custom endpoint → ${v}` : "✓ custom endpoint cleared", "ok");
      });
    }
    const ollamaLlmUrl = this.shadowRoot.querySelector(".ollama-llm-url-input");
    if (ollamaLlmUrl) {
      ollamaLlmUrl.addEventListener("change", async () => {
        const v = ollamaLlmUrl.value.trim();
        await this._saveConfig("ollama_base_url", v);
        this._toast(v ? `✓ ollama endpoint → ${v}` : "✓ ollama endpoint cleared", "ok");
      });
    }

    // Doorbell backlog training scan
    const dbtScan = this.shadowRoot.querySelector(".dbt-scan");
    if (dbtScan) {
      dbtScan.addEventListener("click", async () => {
        if (!this._hass) return;
        const limInput = this.shadowRoot.querySelector(".dbt-limit");
        let limit = limInput ? parseInt(limInput.value, 10) : 40;
        if (isNaN(limit) || limit < 1) limit = 40;
        this._toast(`⏳ scanning doorbell backlog (up to ${limit})…`, "ok");
        try {
          await this._hass.callService("jarvis", "train_doorbell_backlog", { limit });
          this._toast("✓ backlog scan running — dataset updates shortly (see Logs)", "ok");
          setTimeout(() => this._fetchLiveData && this._fetchLiveData(), 4000);
        } catch (err) {
          this._toast(`✗ backlog — ${err?.message || err}`, "err");
        }
      });
    }

    // Camera diagnostic: run a full vision → reasoning → incorporate review
    // on the selected camera. Manual call, so it always reports the result.
    const camRun = this.shadowRoot.querySelector(".diag-camera-run");
    if (camRun) {
      camRun.addEventListener("click", async () => {
        const sel = this.shadowRoot.querySelector(".diag-camera-select");
        const entity_id = sel ? sel.value : "";
        if (!entity_id || !this._hass) {
          this._toast("✗ no camera selected", "err");
          return;
        }
        this._toast(`⏳ analyzing ${entity_id}…`, "ok");
        try {
          await this._hass.callService("jarvis", "analyze_camera", {
            entity_id, announce: true,
          });
          this._toast(`✓ camera review ran — check Logs for the result`, "ok");
        } catch (err) {
          this._toast(`✗ camera — ${err?.message || err}`, "err");
        }
      });
    }

    // Config toggle buttons (Settings panel). Scope to elements that carry a
    // toggle VALUE (data-cfg-val) — i.e. the on/off buttons. Without this,
    // the selector also matched the AI-Models provider/model <select>s (which
    // carry data-cfg-key but no data-cfg-val), and their click fired this
    // handler too — writing data-cfg-val (null) over the just-saved value and
    // reverting the provider to groq.
    // Routine learning: add/remove specific opt-in entities (v7.94.0)
    const _plAddBtn = this.shadowRoot.querySelector('#pl-add-entity');
    if (_plAddBtn) _plAddBtn.addEventListener('click', () => {
      const inp = this.shadowRoot.querySelector('#pl-entity-input');
      const eid = inp && inp.value.trim();
      if (!eid) return;
      if (this._hass && this._hass.states && this._hass.states[eid]) {
        const arr = this._plList();
        if (!arr.includes(eid)) { arr.push(eid); this._plSave(arr); }
      } else {
        this._toast(`"${eid}" is not a known entity id`, 'err');
      }
    });
    this.shadowRoot.querySelectorAll('.pl-del').forEach(b => b.addEventListener('click', () => {
      const arr = this._plList(); arr.splice(parseInt(b.getAttribute('data-i')), 1); this._plSave(arr);
    }));

    // Excluded entities: three chip pickers (entities / domains / labels)
    const _exclAdd = (addId, inpId, key, validate) => {
      const btn = this.shadowRoot.querySelector('#' + addId);
      if (!btn) return;
      btn.addEventListener('click', () => {
        const inp = this.shadowRoot.querySelector('#' + inpId);
        const val = inp && inp.value.trim();
        if (!val) return;
        if (validate && !validate(val)) return;
        const arr = this._exclArr((this._data().config || {})[key]);
        if (!arr.includes(val)) { arr.push(val); this._exclSave(key, arr); }
      });
    };
    _exclAdd('excl-ent-add', 'excl-ent-input', 'excluded_entities', (v) => {
      if (this._hass && this._hass.states && this._hass.states[v]) return true;
      this._toast(`"${v}" is not a known entity id`, 'err'); return false;
    });
    _exclAdd('excl-dom-add', 'excl-dom-input', 'excluded_domains', null);
    _exclAdd('excl-lab-add', 'excl-lab-input', 'excluded_labels', null);
    const _exclDel = (cls, key) => this.shadowRoot.querySelectorAll('.' + cls).forEach(b =>
      b.addEventListener('click', () => {
        const arr = this._exclArr((this._data().config || {})[key]);
        arr.splice(parseInt(b.getAttribute('data-i')), 1); this._exclSave(key, arr);
      }));
    _exclDel('excl-ent-del', 'excluded_entities');
    _exclDel('excl-dom-del', 'excluded_domains');
    _exclDel('excl-lab-del', 'excluded_labels');

    this._wirePickers();

    this._wireConfigToggles(this.shadowRoot);

    this._wireSip(this.shadowRoot);

    // Voice Confirmation: announce test (v7.94.0)
    // Manual "Analyze Now" — force a pattern-analysis pass (bypasses only the
    // 6h throttle, not the data gate) and show the outcome. (v7.94.0)
    const runAnaBtn = this.shadowRoot?.getElementById("qa-run-analysis");
    if (runAnaBtn && !runAnaBtn._wired) {
      runAnaBtn._wired = true;
      runAnaBtn.addEventListener("click", async () => {
        if (!this._hass) return;
        const out = this.shadowRoot?.getElementById("qa-analysis-result");
        runAnaBtn.disabled = true;
        const orig = runAnaBtn.textContent;
        runAnaBtn.textContent = "Analyzing…";
        if (out) out.textContent = "Running pattern analysis over your history…";
        try {
          const res = await this._hass.callWS({ type: "jarvis/run_analysis" });
          const bf = res.backfill || {};
          const bfNote = bf.imported ? `<br><span class="qa-diag">Imported ${bf.imported} past event${bf.imported === 1 ? "" : "s"} from history for ${bf.entities} new entit${bf.entities === 1 ? "y" : "ies"}.</span>` : "";
          if (out) {
            if (res.ran) {
              const nf = res.patterns_found ?? 0;
              const ns = res.new_suggestions ?? 0;
              let msg = `<span class="diag-ok">✓</span> Found ${nf} pattern${nf === 1 ? "" : "s"}, ${ns} new suggestion${ns === 1 ? "" : "s"}.`;
              if (ns > 0) {
                msg += ` Check Review Suggestions.`;
              } else {
                msg += ` Nothing cleared the confidence bar this pass.`;
                const dg = res.diagnostic || {};
                const cand = (dg.candidates || [])[0];
                if (cand) {
                  const hr = String(cand.hour).padStart(2, "0");
                  msg += `<br><span class="qa-diag">Closest routine: <b>${this._esc(cand.entity_id)}</b> → ${this._esc(cand.state)} ~${hr}:00, seen ${cand.days}/${dg.total_days} days (needs ${dg.min_days}).</span>`;
                }
                const src = (dg.top_sources || [])[0];
                if (src) {
                  msg += `<br><span class="qa-diag">Busiest source: ${this._esc(src.entity_id)} (${src.changes} changes).</span>`;
                }
              }
              const nm = Array.isArray(res.near_misses) ? res.near_misses : [];
              if (nm.length) {
                msg += `<br><span class="qa-diag">Building toward suggestions:</span>`;
                msg += nm.slice(0, 5).map(m => {
                  const prog = m.needed ? ` (${m.occurrences}/${m.needed})` : ` (${m.occurrences}×)`;
                  return `<br><span class="qa-diag">• ${this._esc(m.description || m.type)}${prog}</span>`;
                }).join("");
              }
              out.innerHTML = msg + bfNote;
            } else {
              out.innerHTML = `<span class="diag-down">✕</span> ${this._esc(res.reason || res.error || "Analysis did not run.")}` + bfNote;
            }
          }
          // Refresh the cognitive readout so the last-analysis line updates
          try { await this._fetchLiveData?.(); } catch (_) {}
        } catch (err) {
          if (out) out.innerHTML = `<span class="diag-down">✕</span> ${this._esc(err?.message || String(err))}`;
        } finally {
          runAnaBtn.disabled = false;
          runAnaBtn.textContent = orig;
        }
      });
    }

    const vcTestBtn = this.shadowRoot?.getElementById("vc-test");
    if (vcTestBtn && !vcTestBtn._wired) {
      vcTestBtn._wired = true;
      vcTestBtn.addEventListener("click", async () => {
        if (!this._hass) return;
        const out = this.shadowRoot?.getElementById("vc-test-result");
        vcTestBtn.disabled = true;
        const orig = vcTestBtn.textContent;
        vcTestBtn.textContent = "▶ PLAYING…";
        if (out) out.textContent = "Firing announce to your satellite — listen for it…";
        try {
          const res = await this._hass.callWS({ type: "jarvis/voice_confirm_test" });
          if (out) out.innerHTML = res.ok
            ? `<span class="diag-ok">✓</span> ${this._esc(res.note || "Announce fired.")} <span class="vc-sat">(${this._esc(res.satellite || "")})</span>`
            : `<span class="diag-down">✕</span> ${this._esc(res.note || res.error || "Test failed.")}`;
        } catch (err) {
          if (out) out.innerHTML = `<span class="diag-down">✕</span> ${this._esc(err?.message || String(err))}`;
        } finally {
          vcTestBtn.disabled = false;
          vcTestBtn.textContent = orig;
        }
      });
    }

    // Onboarding welcome card: dismiss + settings jump (v7.94.0)
    const obDismiss = this.shadowRoot?.getElementById("ob-dismiss");
    obDismiss?.addEventListener("click", async () => {
      if (this._liveData?.onboarding) this._liveData.onboarding.show = false;
      this._render();
      try {
        await this._hass?.callWS({ type: "jarvis/update_config", key: "onboarding_dismissed", value: true });
      } catch (_) {}
    });
    const obGo = this.shadowRoot?.querySelector(".ob-go[data-tab-jump]");
    obGo?.addEventListener("click", () => {
      this._currentTab = "settings";
      this._render();
    });
    // Per-step jump: switch to Settings and scroll/flash the relevant card (v7.94.0)
    this.shadowRoot?.querySelectorAll(".ob-step-go[data-ob-jump]").forEach(btn => {
      btn.addEventListener("click", () => {
        const title = btn.getAttribute("data-ob-jump") || "";
        this._currentTab = "settings";
        this._render();
        requestAnimationFrame(() => {
          const panels = this.shadowRoot?.querySelectorAll(".settings-grid .panel") || [];
          for (const p of panels) {
            const head = (p.querySelector(".head span")?.textContent || "").trim();
            if (title && head.includes(title)) {
              p.scrollIntoView({ behavior: "smooth", block: "start" });
              p.classList.add("ob-flash");
              setTimeout(() => p.classList.remove("ob-flash"), 1600);
              break;
            }
          }
        });
      });
    });

    // Saves on change; empty number fields clear the key so the model reverts to its default.
    this.shadowRoot.querySelectorAll("[data-lab-area]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-lab-area");
        let cur = this._data().config?.lab_areas;
        cur = Array.isArray(cur) ? cur.slice() : [];
        const i = cur.indexOf(id);
        if (i >= 0) cur.splice(i, 1); else cur.push(id);
        try { await this._saveConfig("lab_areas", cur); } catch (_) {}
        await this._fetchAndRender();
      });
    });

    // Bedroom-area chips (config-flow parity) — same toggle-list pattern as lab
    // areas; saves the full area-id list so sleep detection stays a real list.
    this.shadowRoot.querySelectorAll("[data-bedroom-area]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-bedroom-area");
        let cur = this._data().config?.bedroom_areas;
        cur = Array.isArray(cur) ? cur.slice() : [];
        const i = cur.indexOf(id);
        if (i >= 0) cur.splice(i, 1); else cur.push(id);
        try { await this._saveConfig("bedroom_areas", cur); } catch (_) {}
        await this._fetchAndRender();
      });
    });

    this.shadowRoot.querySelectorAll("select.cfg-field[data-cfg-key], input.cfg-field[data-cfg-key], textarea.cfg-field[data-cfg-key]").forEach(el => {
      if (el._cfgWired) return;
      el._cfgWired = true;
      el.addEventListener("change", async () => {
        const key = el.getAttribute("data-cfg-key");
        if (!key) return;
        // ui_language is owned entirely by the dedicated handler below, which
        // orders the string load before the save/re-render; letting the generic
        // handler also save + re-fetch here raced it and lagged the switch by one
        // selection (#55).
        if (key === "ui_language") return;
        let value = el.value;
        // Optional parse mode (settings-audit list/map overrides, 9.166.0):
        //   data-cfg-parse="csv"  -> trimmed non-empty comma items as a list
        //   data-cfg-parse="json" -> parsed object/array (invalid JSON aborts
        //                            the save with a toast instead of writing junk)
        const parse = el.getAttribute("data-cfg-parse");
        if (parse === "csv") {
          value = this._cfgCsv(value);
        } else if (parse === "json") {
          try { value = this._cfgJson(value); }
          catch (_) { this._toast(`✗ ${key} — invalid JSON, not saved`, "err"); return; }
        } else if (el.type === "number") {
          value = (value === "" ? null : Number(value));
        }
        await this._saveConfig(key, value);
        // #639: a native type="time" picker must NOT trigger a full panel
        // re-render. Rebuilding the DOM mid-interaction destroys the open picker,
        // and the browser then re-fires `change` on the torn-down/rebuilt field —
        // a save+re-render storm that pollutes the window (14:45–14:47…) and could
        // take Home Assistant down with it. The field already holds its value and
        // the 5s poll reconciles; other fields keep the re-render (some reveal
        // dependent settings when they change).
        if (el.type !== "time") await this._fetchAndRender();
      });
    });

    // Language override: this is the SOLE handler for ui_language (the generic
    // cfg handler skips it). It applies the chosen language deterministically —
    // load the matching strings for the explicit choice first, then persist, then
    // re-render — so the switch is immediate and never lags by one selection (#55).
    const _langSel = this.shadowRoot.getElementById("ui-lang-select");
    if (_langSel && !_langSel._langWired) {
      _langSel._langWired = true;
      _langSel.addEventListener("change", async () => {
        const chosen = String(_langSel.value || "auto");
        // Reflect the choice in local config immediately so neither the save
        // round-trip nor the re-render can revert to the previous value.
        try { const c = this._data && this._data(); if (c && c.config) c.config.ui_language = chosen; } catch (_) {}
        this._uiLangLoaded = null;
        await this._loadUiStrings(chosen);
        try { await this._saveConfig("ui_language", chosen); } catch (_) {}
        await this._fetchAndRender();
      });
    }

    // AI Models: provider + live-fetched model dropdowns, with custom fallback.
    // No _fetchAndRender on change — that would tear down the just-populated
    // model list. The native <select> already reflects the new value, and the
    // 5s poll leaves the settings tab untouched (see _patchLiveDom guard).
    this.shadowRoot.querySelectorAll(".model-row").forEach(row => {
      const provSel = row.querySelector(".prov-select");
      const modelSel = row.querySelector(".model-select");
      const customInput = row.querySelector(".model-custom");
      if (!provSel || !modelSel) return;
      // Custom input is shown only when the current model isn't a listed one;
      // hidden by default, revealed when "Custom…" is chosen.
      if (customInput) customInput.style.display = "none";
      // Populate live models for the current provider.
      this._loadModelsFor(provSel.value, modelSel);
      // Provider change → persist + refetch this role's model list, then
      // persist the resulting first model so provider+model stay CONSISTENT.
      // (Without this, switching groq→gemini→groq left a gemini model under
      // the groq provider, which fails at call time.)
      provSel.addEventListener("change", async (e) => {
        const provider = e.target.value;
        const provKey = provSel.getAttribute("data-cfg-key");
        await this._saveConfig(provKey, provider);
        // Main Agent only: clear the shared base_url when switching to a
        // provider that has a built-in endpoint, so a stale base_url can't
        // misroute the call (e.g. a Groq client pointed at Google's URL →
        // 500 INTERNAL). Ollama/custom keep their URL (they need one).
        if (provKey === "llm_provider" &&
            ["groq", "openai", "gemini", "anthropic"].includes(provider)) {
          await this._saveConfig("llm_base_url", "");
        }
        modelSel.setAttribute("data-current", "");
        if (customInput) customInput.style.display = "none";
        await this._loadModelsFor(provider, modelSel);
        const newModel = modelSel.value;
        if (newModel && newModel !== "__custom__" && newModel !== "") {
          await this._saveConfig(modelSel.getAttribute("data-cfg-key"), newModel);
          modelSel.setAttribute("data-current", newModel);
        }
      });
      // Model change → persist, or reveal custom input.
      modelSel.addEventListener("change", async (e) => {
        if (e.target.value === "__custom__") {
          if (customInput) { customInput.style.display = ""; customInput.focus(); }
          return;
        }
        if (customInput) customInput.style.display = "none";
        await this._saveConfig(modelSel.getAttribute("data-cfg-key"), e.target.value);
        modelSel.setAttribute("data-current", e.target.value);
      });
      // Custom model entry → persist on commit.
      if (customInput) {
        customInput.addEventListener("change", async (e) => {
          const v = (e.target.value || "").trim();
          if (v) {
            await this._saveConfig(customInput.getAttribute("data-cfg-key"), v);
            modelSel.setAttribute("data-current", v);
          }
        });
      }
    });

    // Fast Chat diagnostics (#726): fill the read-only status line, and wire the
    // opt-in "Test fast model" button (admin-only connectivity check, no download).
    if (this.shadowRoot.querySelector("[data-fast-status]")) this._loadFastChatStatus();
    const fcTest = this.shadowRoot.querySelector("[data-fast-test]");
    if (fcTest && !fcTest._wired) {
      fcTest._wired = true;
      fcTest.addEventListener("click", async () => {
        const out = this.shadowRoot.querySelector("[data-fast-test-result]");
        if (!this._hass) return;
        fcTest.disabled = true;
        if (out) { out.textContent = "Checking…"; out.className = "fast-chat-test-result"; }
        try {
          const res = await this._hass.callWS({ type: "jarvis/fast_chat_test" });
          const detail = (res && res.detail) || "No response.";
          if (out) { out.textContent = detail; out.className = "fast-chat-test-result " + (res && res.ok ? "ok" : "warn"); }
          this._toast(res && res.ok ? "✓ fast model reachable" : "Fast model check — see result", res && res.ok ? "ok" : "warn");
        } catch (e) {
          if (out) { out.textContent = "Check failed — see Home Assistant logs."; out.className = "fast-chat-test-result warn"; }
        } finally {
          fcTest.disabled = false;
        }
      });
    }

    // Notify device dropdown
    const notifySel = this.shadowRoot.querySelector("#notify-select");
    if (notifySel) {
      notifySel.addEventListener("change", async (e) => {
        const value = e.target.value || "";
        if (!this._hass) return;
        try {
          await this._hass.callWS({
            type: "jarvis/update_config",
            key: "notify_service",
            value: value,
          });
          this._toast(`✓ notify → ${value || 'none'}`, "ok");
        } catch (err) {
          this._toast(`✗ notify — ${err?.message || err}`, "err");
        }
      });
    }

    // Appliance profile editor (Settings → Appliances)
    const apList = this.shadowRoot.querySelector("#appliance-list");
    const apAdd = this.shadowRoot.querySelector("#appliance-add");
    const apSave = this.shadowRoot.querySelector("#appliance-save");
    const apUnknown = this.shadowRoot.querySelector("#appliance-unknown-toggle");
    if (apAdd && apList) {
      apAdd.addEventListener("click", () => {
        const empty = apList.querySelector(".appliance-empty");
        if (empty) empty.remove();
        const tmp = document.createElement("div");
        tmp.innerHTML = this._applianceRow({ name: "", type: "appliance", entity: "", watts: "" }, 0);
        const row = tmp.firstElementChild;
        if (row) apList.appendChild(row);
      });
    }
    if (apList) {
      apList.addEventListener("click", (e) => {
        const rm = e.target.closest(".appliance-remove");
        if (rm) {
          e.preventDefault();
          const row = rm.closest(".appliance-row");
          if (row) row.remove();
        }
      });
    }
    if (apSave) {
      apSave.addEventListener("click", async () => {
        const rows = Array.from(this.shadowRoot.querySelectorAll(".appliance-row"));
        const out = [];
        rows.forEach(r => {
          const name = (r.querySelector(".appliance-name")?.value || "").trim();
          if (!name) return;
          out.push({
            name,
            type: r.querySelector(".appliance-type")?.value || "appliance",
            entity: r.querySelector(".appliance-entity")?.value || "",
            watts: parseFloat(r.querySelector(".appliance-watts")?.value || "0") || 0,
          });
        });
        await this._saveConfig("appliance_profile", JSON.stringify(out));
        try {
          await this._hass.callWS({ type: "jarvis/reload_appliances" });
          this._toast(`✓ ${out.length} appliance(s) applied`, "ok");
        } catch (err) {
          this._toast(`✗ reload — ${err?.message || err}`, "err");
        }
      });
    }
    if (apUnknown) {
      apUnknown.addEventListener("change", async (e) => {
        await this._saveConfig("appliance_announce_unknown", e.target.checked);
        try { await this._hass.callWS({ type: "jarvis/reload_appliances" }); } catch (err) {}
      });
    }

    // Sentinel rule toggles
    this.shadowRoot.querySelectorAll(".rule-toggle").forEach(btn => {
      btn.addEventListener("click", async (e) => {
        const ruleId = e.currentTarget.getAttribute("data-rule-id");
        if (!ruleId || !this._hass) return;
        const d = this._data();
        const current = d.config?.disabled_sentinel_rules || [];
        const isDisabled = current.includes(ruleId);
        const updated = isDisabled
          ? current.filter(id => id !== ruleId)
          : [...current, ruleId];
        try {
          await this._hass.callWS({
            type: "jarvis/update_config",
            key: "disabled_sentinel_rules",
            value: JSON.stringify(updated),
          });
          this._toast(`✓ ${ruleId} → ${isDisabled ? 'ON' : 'OFF'}`, "ok");
          await this._fetchAndRender();
        } catch (err) {
          this._toast(`✗ rule toggle — ${err?.message || err}`, "err");
        }
      });
    });

    // Satellite → Cast device pairing dropdowns
    this.shadowRoot.querySelectorAll(".sat-pair-select").forEach(sel => {
      sel.addEventListener("change", async (e) => {
        const satId = e.currentTarget.getAttribute("data-sat-id");
        const castId = e.currentTarget.value || "";
        if (!satId || !this._hass) return;
        const d = this._data();
        const pairings = {...(d.config?.satellite_pairings || {})};
        if (castId) {
          pairings[satId] = castId;
        } else {
          delete pairings[satId];
        }
        try {
          await this._hass.callWS({
            type: "jarvis/update_config",
            key: "satellite_pairings",
            value: JSON.stringify(pairings),
          });
          const label = castId ? castId.split(".").pop() : "none";
          this._toast(`✓ paired → ${label}`, "ok");
        } catch (err) {
          this._toast(`✗ pairing — ${err?.message || err}`, "err");
        }
      });
    });

    // Announcement speakers: add any media_player (dropdown) / remove a chip,
    // saved as the `announcement_speakers` JSON list \u2014 no fixed limit (#528).
    const _annAdd = this.shadowRoot.getElementById("ann-speaker-add");
    if (_annAdd) _annAdd.addEventListener("click", () => {
      const sel = this.shadowRoot.getElementById("ann-speaker-select");
      const eid = sel && sel.value.trim();
      if (!eid) return;
      const arr = this._annSpeakersList();
      if (arr.includes(eid)) { this._toast(`${eid} is already added`, "ok"); return; }
      arr.push(eid);
      this._annSpeakersSave(arr);
    });
    this.shadowRoot.querySelectorAll(".ann-speaker-del").forEach(b => b.addEventListener("click", () => {
      const arr = this._annSpeakersList();
      arr.splice(parseInt(b.getAttribute("data-i")), 1);
      this._annSpeakersSave(arr);
    }));

    // #540/#552: "Say Something" (Chat tab) — type a message and have JARVIS
    // speak it (person-framed with a recipient, a broadcast without). The speaker
    // picker targets one media_player, or all announcement speakers when blank.
    const _annSpeakerSel = this.shadowRoot.getElementById("announce-speaker");
    if (_annSpeakerSel) _annSpeakerSel.addEventListener("change", () => {
      this._announceSpeaker = _annSpeakerSel.value || "";
    });
    const _annSendBtn = this.shadowRoot.getElementById("announce-send");
    if (_annSendBtn) _annSendBtn.addEventListener("click", async () => {
      if (!this._hass) return;
      const msgEl = this.shadowRoot.getElementById("announce-msg");
      const toEl = this.shadowRoot.getElementById("announce-to");
      const spkEl = this.shadowRoot.getElementById("announce-speaker");
      const message = (msgEl && msgEl.value || "").trim();
      const to = (toEl && toEl.value || "").trim();
      const speaker = (spkEl && spkEl.value || "").trim();
      if (!message) { this._toast("Type a message first", "err"); return; }
      _annSendBtn.disabled = true;
      try {
        const payload = { type: "jarvis/announce", message, to };
        if (speaker) payload.speakers = [speaker];
        const res = await this._hass.callWS(payload);
        const targetNote = speaker ? ` (${speaker})` : "";
        this._toast(res && res.note ? `✓ spoken${targetNote} — ${res.note}` : `✓ spoken${targetNote}`, "ok");
        if (msgEl) msgEl.value = "";
      } catch (err) {
        this._toast(`✗ ${err?.message || err}`, "err");
      } finally {
        _annSendBtn.disabled = false;
      }
    });

    // Arrival-greeting doors: a dropdown of door / entry / lock / cover entities
    // + removable chips, saved as a JSON list (#60). The toggle / hours / cooldown
    // use the generic data-cfg-key path.
    const _greetDoorAdd = this.shadowRoot.getElementById("greet-door-add");
    if (_greetDoorAdd) _greetDoorAdd.addEventListener("click", () => {
      const sel = this.shadowRoot.getElementById("greet-door-select");
      const eid = sel && sel.value.trim();
      if (!eid) return;
      const arr = this._greetDoorsList();
      if (arr.includes(eid)) { this._toast(`${eid} is already added`, "ok"); return; }
      arr.push(eid);
      this._greetDoorsSave(arr);
    });
    this.shadowRoot.querySelectorAll(".greet-door-del").forEach(b => b.addEventListener("click", () => {
      const arr = this._greetDoorsList();
      arr.splice(parseInt(b.getAttribute("data-i")), 1);
      this._greetDoorsSave(arr);
    }));

    // Floor plan editor controls (floor tabs, add/save/reset/units/map/image, drag)
    this._wireFloorPlanControls();
  }

  // Wire the config pickers (9.244.0). Container-level event delegation so rows
  // added after render still work, and idempotent per element (_pw flag) so a
  // re-render re-wires fresh DOM without double-binding. Saves mirror the old
  // text fields exactly: multi-selects save a list, map editors save an object.
  _wirePickers() {
    const sr = this.shadowRoot;
    if (!sr) return;
    const saveList = async (key, arr) => {
      if (this._liveData && this._liveData.config) this._liveData.config[key] = arr;
      await this._saveConfig(key, arr);
      await this._fetchAndRender();
    };
    const saveMap = async (key, obj) => {
      if (this._liveData && this._liveData.config) this._liveData.config[key] = obj;
      await this._saveConfig(key, obj);
      await this._fetchAndRender();
    };
    // #717 follow-up: map editors keep in-progress rows in the DOM. A full
    // re-render after every change wiped a half-filled row (pick the camera
    // first, type the value second -> the row snapped away before it could be
    // finished), so only re-render when nothing is half-filled; otherwise save
    // the config silently and let the rows stand until they are complete.
    const mapComplete = (cont) => {
      let rows = 0, complete = 0;
      cont.querySelectorAll('.jx-map-row').forEach(row => {
        rows++;
        const k = (row.querySelector('.jx-mk')?.value || '').trim();
        const v = (row.querySelector('.jx-mv')?.value || '').trim();
        if (k && v) complete++;
      });
      return rows === complete;
    };
    const saveMapDraft = async (key, obj, cont) => {
      if (this._liveData && this._liveData.config) this._liveData.config[key] = obj;
      await this._saveConfig(key, obj);
      if (mapComplete(cont)) await this._fetchAndRender();
    };

    // ── Entity multi-select: type-to-search add + removable chips ──
    sr.querySelectorAll('.jx-emulti').forEach(cont => {
      if (cont._pw) return; cont._pw = true;
      const key = cont.getAttribute('data-mkey');
      const domain = (cont.getAttribute('data-mdomain') || '').replace(/\.$/, '');
      const curArr = () => this._asList((this._data().config || {})[key]);
      const addVal = () => {
        const inp = cont.querySelector('.jx-emadd-input');
        const val = inp && inp.value.trim();
        if (!val) return;
        if (!(this._hass && this._hass.states && this._hass.states[val])) {
          this._toast('"' + val + '" is not a known entity id', 'err'); return;
        }
        if (domain && val.split('.')[0] !== domain) {
          this._toast('"' + val + '" is not a ' + domain + ' entity', 'err'); return;
        }
        const arr = curArr();
        if (!arr.includes(val)) { arr.push(val); saveList(key, arr); }
        else if (inp) inp.value = '';
      };
      cont.querySelector('.jx-emadd-btn')?.addEventListener('click', addVal);
      cont.querySelector('.jx-emadd-input')?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); addVal(); }
      });
      cont.addEventListener('click', (e) => {
        const del = e.target.closest && e.target.closest('.jx-emdel');
        if (!del) return;
        const v = del.getAttribute('data-val');
        saveList(key, curArr().filter(x => x !== v));
      });
    });

    // ── Fixed-enum / area toggle multi-select ──
    sr.querySelectorAll('.jx-enum').forEach(cont => {
      if (cont._pw) return; cont._pw = true;
      const key = cont.getAttribute('data-mkey');
      cont.addEventListener('click', (e) => {
        const btn = e.target.closest && e.target.closest('.jx-enum-opt');
        if (!btn) return;
        const v = btn.getAttribute('data-val');
        const arr = this._asList((this._data().config || {})[key]).map(String);
        const i = arr.indexOf(String(v));
        if (i >= 0) arr.splice(i, 1); else arr.push(v);
        saveList(key, arr);
      });
    });

    // ── Key → value map editor ──
    sr.querySelectorAll('.jx-map').forEach(cont => {
      if (cont._pw) return; cont._pw = true;
      const key = cont.getAttribute('data-mkey');
      const ktype = cont.getAttribute('data-ktype');
      const vtype = cont.getAttribute('data-vtype');
      const collect = () => {
        const out = {};
        cont.querySelectorAll('.jx-map-row').forEach(row => {
          const k = (row.querySelector('.jx-mk')?.value || '').trim();
          let v = row.querySelector('.jx-mv')?.value;
          v = (v == null ? '' : String(v).trim());
          if (k && v !== '') out[k] = v;
        });
        return out;
      };
      cont.addEventListener('change', (e) => {
        if (e.target.closest && (e.target.closest('.jx-mk') || e.target.closest('.jx-mv'))) saveMapDraft(key, collect(), cont);
      });
      cont.addEventListener('click', (e) => {
        const t = e.target;
        if (t.closest && t.closest('.jx-mdel')) {
          const row = t.closest('.jx-map-row'); if (row) row.remove();
          saveMapDraft(key, collect(), cont); return;
        }
        if (t.closest && t.closest('.jx-madd')) {
          const rowsWrap = cont.querySelector('.jx-map-rows');
          const emptyEl = rowsWrap.querySelector('.jx-map-empty'); if (emptyEl) emptyEl.remove();
          const div = document.createElement('div');
          div.className = 'jx-map-row';
          div.innerHTML = this._mapKeyControl(ktype, '') + '<span class="jx-arrow">→</span>' + this._mapValControl(vtype, '') + '<button class="ctrl jx-mdel" type="button" title="Remove">×</button>';
          rowsWrap.appendChild(div);
        }
      });
    });

    // ── HD/SD stream sources editor (camera → [{label, src}]) ──
    sr.querySelectorAll('.jx-streams').forEach(cont => {
      if (cont._pw) return; cont._pw = true;
      const key = cont.getAttribute('data-mkey');
      const collect = () => {
        const out = {};
        cont.querySelectorAll('.jx-stream-cam').forEach(camEl => {
          const cam = (camEl.querySelector('.jx-stream-key')?.value || '').trim();
          if (!cam) return;
          const list = [];
          camEl.querySelectorAll('.jx-stream-sub').forEach(sub => {
            const src = (sub.querySelector('.jx-stream-src')?.value || '').trim();
            if (!src) return;
            const label = (sub.querySelector('.jx-stream-label')?.value || '').trim() || src.split('.').pop();
            list.push({ label, src });
          });
          if (list.length) out[cam] = list;
        });
        return out;
      };
      // #717 follow-up: same half-filled-row protection as the kv map editor.
      const streamsComplete = () => {
        let cams = 0, complete = 0;
        cont.querySelectorAll('.jx-stream-cam').forEach(camEl => {
          cams++;
          const cam = (camEl.querySelector('.jx-stream-key')?.value || '').trim();
          const subs = camEl.querySelectorAll('.jx-stream-sub');
          let ok = 0;
          subs.forEach(sub => {
            if ((sub.querySelector('.jx-stream-src')?.value || '').trim()) ok++;
          });
          if (cam && (!subs.length || ok === subs.length)) complete++;
        });
        return cams === complete;
      };
      const saveStreamsDraft = async () => {
        if (this._liveData && this._liveData.config) this._liveData.config[key] = collect();
        await this._saveConfig(key, collect());
        if (streamsComplete()) await this._fetchAndRender();
      };
      cont.addEventListener('change', (e) => {
        if (e.target.closest && (e.target.closest('.jx-stream-key') || e.target.closest('.jx-stream-src') || e.target.closest('.jx-stream-label'))) saveStreamsDraft();
      });
      cont.addEventListener('click', (e) => {
        const t = e.target;
        if (t.closest && t.closest('.jx-stream-del')) { const sub = t.closest('.jx-stream-sub'); if (sub) sub.remove(); saveStreamsDraft(); return; }
        if (t.closest && t.closest('.jx-cam-del')) { const cam = t.closest('.jx-stream-cam'); if (cam) cam.remove(); saveStreamsDraft(); return; }
        if (t.closest && t.closest('.jx-stream-add')) {
          const camEl = t.closest('.jx-stream-cam'); const subs = camEl && camEl.querySelector('.jx-stream-subs');
          if (subs) { const div = document.createElement('div'); div.innerHTML = this._streamSubRow({}); if (div.firstChild) subs.appendChild(div.firstChild); }
          return;
        }
        if (t.closest && t.closest('.jx-cam-add')) {
          const rows = cont.querySelector('.jx-streams-rows');
          const empty = rows.querySelector('.pl-empty'); if (empty) empty.remove();
          const div = document.createElement('div'); div.innerHTML = this._streamCamRow('', []); if (div.firstChild) rows.appendChild(div.firstChild);
          return;
        }
      });
    });
  }

  // Re-render the floor-plan editor AND re-wire every control (not just drag), so
  // floor switching, Add Room, delete, etc. keep working after each update (v7.94.0).
  _rerenderFloorEditor() {
    const edWrap = this.shadowRoot.querySelector("#fp-editor-wrap");
    if (!edWrap) return;
    edWrap.innerHTML = this._renderFloorPlanEditor(this._data());
    this._wireFloorPlanControls();
    // Grundriss r6: the rebuild also recreates the 3D preview + its nav/lock
    // buttons — re-wire them, otherwise the 3D lock/drag stay dead until a
    // full page reload (same class of bug as the 2D #fp-lock in r5).
    this._wireEditorPreviewDrag();
    this._wireViewButtons();
  }
  // Zoom/lock buttons (.zoom-btn, .nav-lock) — extracted from _wire() so the
  // editor preview's lock survives _rerenderFloorEditor. Guarded per element.
  _wireViewButtons() {
    (this.shadowRoot ? this.shadowRoot.querySelectorAll(".zoom-btn, .nav-lock") : []).forEach(btn => {
      if (btn._vbWired) return;
      btn._vbWired = true;
      if (btn.getAttribute('id') === 'fp-lock') return;  // r5: wired in _wireFloorPlanControls
      btn.addEventListener("click", (e) => {
        const t = e.currentTarget;
        const sc = t.getAttribute("data-zscope");
        if (t.getAttribute("data-lock")) {
          if (!this._viewLock) this._viewLock = { residence: false, editor: false, editor3d: false };
          this._viewLock[sc] = !this._viewLock[sc];
          try { window.localStorage.setItem('jarvis_view_lock', JSON.stringify(this._viewLock)); } catch (_) {}
          (this.shadowRoot ? this.shadowRoot.querySelectorAll('[data-lock]') : []).forEach(b => {
            const bon = !!(this._viewLock && this._viewLock[b.getAttribute('data-zscope')]);
            b.classList.toggle('on', bon);
            b.textContent = bon ? '\uD83D\uDD12' : '\uD83D\uDD13';
            b.title = bon ? 'View fixed \u2014 click to unlock (wheel/drag work again)' : 'Fix view \u2014 click to lock (wheel/drag zoom frozen)';
          });
          return;
        }
        if (this._viewLock && this._viewLock[sc]) return;
        const z = t.getAttribute("data-zoom");
        this._zoomBy(sc, z === 'in' ? 1.25 : z === 'out' ? 0.8 : 0);
      });
    });
  }

  _wireFloorPlanControls() {
    // Floor tabs
    this.shadowRoot.querySelectorAll(".fp-ed-floor").forEach(btn => {
      btn.addEventListener("click", (e) => {
        this._editorFloor = e.currentTarget.getAttribute("data-ed-floor");
        this._editVB = null;   // refit the new floor
        this._rerenderFloorEditor();
      });
    });
    const fpFit = this.shadowRoot.querySelector("#fp-zoom-fit");
    if (fpFit) fpFit.addEventListener("click", () => { this._editVB = null; this._rerenderFloorEditor(); });
    // Grundriss r5: view-lock (scroll/zoom freeze) — wired HERE so it survives
    // every _rerenderFloorEditor (the main _wire() only runs on full renders).
    const fpLock = this.shadowRoot.querySelector("#fp-lock");
    if (fpLock) fpLock.addEventListener("click", () => {
      if (!this._viewLock) this._viewLock = { residence: false, editor: false, editor3d: false };
      this._viewLock.editor = !this._viewLock.editor;
      try { window.localStorage.setItem('jarvis_view_lock', JSON.stringify(this._viewLock)); } catch (_) {}
      (this.shadowRoot ? this.shadowRoot.querySelectorAll('[data-lock]') : []).forEach(b => {
        const bon = !!(this._viewLock && this._viewLock[b.getAttribute('data-zscope')]);
        b.classList.toggle('on', bon);
        b.textContent = bon ? '\uD83D\uDD12' : '\uD83D\uDD13';
        b.title = bon ? 'View fixed \u2014 click to unlock (wheel/drag work again)' : 'Fix view \u2014 click to lock (wheel/drag zoom frozen)';
      });
      this._rerenderFloorEditor();
    });
    // Grundriss r4: hand-tool (pan) and object-lock toggles — persisted, re-rendered.
    // Grundriss r5: ONE mode switch — Pan (navigate) vs Bearbeiten (edit).
    const fpPan = this.shadowRoot.querySelector("#fp-pan-mode");
    if (fpPan) fpPan.addEventListener("click", () => {
      this._fpEditMode = !this._fpEditMode;
      try { window.localStorage.setItem('jarvis_fp_edit_mode', this._fpEditMode ? '1' : '0'); } catch (_) {}
      this._rerenderFloorEditor();
      this._toast(this._fpEditMode ? 'Edit mode: drag moves objects' : 'Pan mode: drag pans the map, click selects', 'ok');
    });
    // Collapsible side sections persist their open state.
    this.shadowRoot.querySelectorAll('.fp-side-sec').forEach(d => {
      d.addEventListener('toggle', () => {
        try { window.localStorage.setItem('jarvis_fp_side_' + d.getAttribute('data-sec'), d.open ? '1' : '0'); } catch (_) {}
      });
    });
    // Imported-plan placement: numeric X/Y/W/H, fit, delete.
    const fpBgFit = this.shadowRoot.querySelector("#fp-bg-fit");
    if (fpBgFit) fpBgFit.addEventListener("click", async () => {
      try { await this._saveBgTransform(this._editorFloor || '1f', null); this._rerenderFloorEditor(); this._toast('Imported plan fitted to the rooms', 'ok'); }
      catch (err) { this._toast('\u2717 ' + err, 'err'); }
    });
    const fpBgDel = this.shadowRoot.querySelector("#fp-bg-del");
    if (fpBgDel) fpBgDel.addEventListener("click", async () => {
      const floor = this._editorFloor || '1f';
      if (!confirm('Delete the imported plan for this floor? Rooms and settings stay.')) return;
      try {
        let bgs = {};
        try { const raw = this._data().config?.floor_plan_bg; if (raw) bgs = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (_) {}
        delete bgs[floor];
        await this._hass.callWS({ type: 'jarvis/update_config', key: 'floor_plan_bg', value: JSON.stringify(bgs) });
        if (this._liveData && this._liveData.config) this._liveData.config.floor_plan_bg = bgs;
        await this._saveBgTransform(floor, null);
        this._rerenderFloorEditor();
        this._toast('Imported plan deleted', 'ok');
      } catch (err) { this._toast('\u2717 Delete failed — ' + err, 'err'); }
    });
    const fpBgRot = this.shadowRoot.querySelector("#fp-bg-rot");
    if (fpBgRot) {
      const _rv = this.shadowRoot.querySelector("#fp-bg-rot-val");
      fpBgRot.addEventListener('input', () => { if (_rv) _rv.textContent = Math.round(parseFloat(fpBgRot.value)) + '\u00b0'; });
      fpBgRot.addEventListener('change', async () => {
        const floor = this._editorFloor || '1f';
        try { const cur = this._bgTransform(floor); await this._saveBgTransform(floor, { x: cur.x, y: cur.y, w: cur.w, h: cur.h, rot: ((parseFloat(fpBgRot.value) % 360) + 360) % 360 }); this._rerenderFloorEditor(); }
        catch (err) { this._toast('\u2717 ' + (err && (err.message || (typeof err === 'string' ? err : JSON.stringify(err)) || 'Could not save background transform')), 'err'); }
      });
    }
    const _rotBgErr = (err) => { const m = err && (err.message || (typeof err === 'string' ? err : JSON.stringify(err))); return '\u2717 ' + (m || 'Could not save background transform'); };
    const _rotBg90 = async () => {
      const floor = this._editorFloor || '1f';
      try { const cur = this._bgTransform(floor); await this._saveBgTransform(floor, { x: cur.x, y: cur.y, w: cur.w, h: cur.h, rot: (((cur.rot || 0) + 90) % 360 + 360) % 360 }); this._rerenderFloorEditor(); }
      catch (err) { this._toast(_rotBgErr(err), 'err'); }
    };
    const fpBgRotR = this.shadowRoot.querySelector("#fp-bg-rot-r"); if (fpBgRotR) fpBgRotR.addEventListener('click', _rotBg90);
    this.shadowRoot.querySelectorAll('.fp-bg-coord').forEach(inp => {
      inp.addEventListener('change', async () => {
        const floor = this._editorFloor || '1f';
        const vals = {};
        let ok = true;
        this.shadowRoot.querySelectorAll('.fp-bg-coord').forEach(el => {
          const v = parseFloat(el.value);
          if (!isFinite(v)) ok = false; else vals[el.getAttribute('data-bg')] = v;
        });
        if (!ok || !(vals.w > 0) || !(vals.h > 0)) { this._toast('Position/size must be numbers, W/H > 0', 'err'); return; }
        try { const _cur = this._bgTransform(floor); await this._saveBgTransform(floor, { x: vals.x, y: vals.y, w: vals.w, h: vals.h, rot: _cur.rot || 0 }); this._rerenderFloorEditor(); }
        catch (err) { this._toast('\u2717 ' + (err && (err.message || (typeof err === 'string' ? err : JSON.stringify(err)) || 'Could not save coordinates')), 'err'); }
      });
    });

    // Satellite background (Esri World Imagery) — display-only overlay.
    const _satReadForm = () => {
      const q = (id) => this.shadowRoot.querySelector('#' + id);
      const _pf = (el) => { const n = el ? parseFloat(el.value) : NaN; return isFinite(n) ? n : null; };
      const org = this._satOrigin(this._editorFloor || '1f');
      return {
        enabled: !!(q('fp-sat-on') && q('fp-sat-on').checked),
        lat: _pf(q('fp-sat-lat')), lon: _pf(q('fp-sat-lon')),
        rot: _pf(q('fp-sat-rot')) || 0,
        zoom: parseInt(q('fp-sat-zoom') ? q('fp-sat-zoom').value : '17', 10) || 17,
        opacity: _pf(q('fp-sat-op')) || 0.85,
        mpu: _pf(q('fp-sat-mpu')) || 0.06096,
        ox: org.x, oy: org.y,
      };
    };
    const _satSave = async () => {
      try { await this._saveSatSettings(_satReadForm()); this._rerenderFloorEditor(); }
      catch (err) { this._toast('\u2717 ' + (err && (err.message || (typeof err === 'string' ? err : JSON.stringify(err)) || 'Could not save satellite settings')), 'err'); }
    };
    const _satOn = this.shadowRoot.querySelector('#fp-sat-on');
    if (_satOn) _satOn.addEventListener('change', _satSave);
    ['fp-sat-lat', 'fp-sat-lon', 'fp-sat-mpu'].forEach(id => {
      const el = this.shadowRoot.querySelector('#' + id);
      if (el) el.addEventListener('change', _satSave);
    });
    const _satRot = this.shadowRoot.querySelector('#fp-sat-rot');
    if (_satRot) {
      const _rv = this.shadowRoot.querySelector('#fp-sat-rot-val');
      _satRot.addEventListener('input', () => { if (_rv) _rv.textContent = Math.round(parseFloat(_satRot.value)) + '\u00b0'; });
      _satRot.addEventListener('change', _satSave);
    }
    const _satRotBtn = (id, apply) => { const el = this.shadowRoot.querySelector('#' + id); if (el) el.addEventListener('click', async () => { try { const s = _satReadForm(); apply(s); await _saveSatSettings(s); this._rerenderFloorEditor(); } catch (err) { this._toast('\u2717 Could not save rotation', 'err'); } }); };
    _satRotBtn('fp-sat-rot-m15', s => { s.rot = ((s.rot - 15) % 360 + 360) % 360; });
    _satRotBtn('fp-sat-rot-p15', s => { s.rot = ((s.rot + 15) % 360 + 360) % 360; });
    _satRotBtn('fp-sat-rot-0', s => { s.rot = 0; });
    const _satShift = this.shadowRoot.querySelector('#fp-sat-shift');
    if (_satShift) _satShift.addEventListener('click', () => { this._satShiftMode = !this._satShiftMode; this._rerenderFloorEditor(); });
    const _satCalibBtn = this.shadowRoot.querySelector('#fp-sat-calib');
    if (_satCalibBtn) _satCalibBtn.addEventListener('click', () => {
      const s = this._satSettings();
      if (!s.enabled || !Number.isFinite(s.lat) || !Number.isFinite(s.lon)) { this._toast('Enable the satellite background and set lat/lon first', 'err'); return; }
      this._satCalib = { step: 0, pA: null, gA: null, pB: null, gB: null };
      this._rerenderFloorEditor();
    });
    const _satCalibApply = this.shadowRoot.querySelector('#fp-sat-calib-apply');
    if (_satCalibApply) _satCalibApply.addEventListener('click', async () => {
      const r = this._satCalibReview();
      if (!r) { this._toast('Calibration could not be solved', 'err'); return; }
      try {
        const s = _satReadForm();   // keeps ox/oy, zoom, opacity, enabled
        s.lat = r.lat; s.lon = r.lon; s.rot = r.rot; s.mpu = r.mpu;
        await this._saveSatSettings(s);
        this._satCalib = null;
        this._rerenderFloorEditor();
        this._toast('Satellite calibrated — map aligned to the house', 'ok');
      } catch (err) { this._toast('\u2717 Could not save calibration', 'err'); }
    });
    const _satCalibCancel = this.shadowRoot.querySelector('#fp-sat-calib-cancel');
    if (_satCalibCancel) _satCalibCancel.addEventListener('click', () => { this._satCalib = null; this._rerenderFloorEditor(); });
    const _satZoom = this.shadowRoot.querySelector('#fp-sat-zoom');
    if (_satZoom) _satZoom.addEventListener('change', _satSave);
    const _satOp = this.shadowRoot.querySelector('#fp-sat-op');
    if (_satOp) {
      const _ov = this.shadowRoot.querySelector('#fp-sat-op-val');
      _satOp.addEventListener('input', () => { if (_ov) _ov.textContent = Math.round(parseFloat(_satOp.value) * 100) + '%'; });
      _satOp.addEventListener('change', _satSave);
    }
    const _satHome = this.shadowRoot.querySelector('#fp-sat-home');
    if (_satHome) _satHome.addEventListener('click', async () => {
      const hc = this._hass && this._hass.config;
      if (!hc || !isFinite(hc.latitude) || !isFinite(hc.longitude)) { this._toast('HA has no home coordinates set', 'err'); return; }
      const la = this.shadowRoot.querySelector('#fp-sat-lat'), lo = this.shadowRoot.querySelector('#fp-sat-lon');
      if (la) la.value = Number(hc.latitude).toFixed(5);
      if (lo) lo.value = Number(hc.longitude).toFixed(5);
      await _satSave();
    });
    const _satCenter = this.shadowRoot.querySelector('#fp-sat-center');
    if (_satCenter) _satCenter.addEventListener('click', async () => {
      const floor = this._editorFloor || '1f';
      const c = this._satHouseCentre(floor);
      if (!c) { this._toast('No rooms on this floor yet', 'err'); return; }
      try { const s = _satReadForm(); s.ox = c.x; s.oy = c.y; await this._saveSatSettings(s); this._rerenderFloorEditor(); }
      catch (err) { this._toast('\u2717 Could not save satellite origin', 'err'); }
    });
    const _satMpuReset = this.shadowRoot.querySelector('#fp-sat-mpu-reset');
    if (_satMpuReset) _satMpuReset.addEventListener('click', async () => {
      const el = this.shadowRoot.querySelector('#fp-sat-mpu');
      if (el) el.value = '0.06096';
      await _satSave();
    });

    // Save
    const fpSave = this.shadowRoot.querySelector("#fp-save");
    if (fpSave) {
      fpSave.addEventListener("click", async () => {
        if (!this._editingPlan && !this._editingElements && !this._editingCameras && !this._editingEntities) return;
        const savedPlan = this._editingPlan, savedEls = this._editingElements, savedCams = this._editingCameras, savedEnts = this._editingEntities;
        try {
          if (savedPlan) await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_rooms", value: JSON.stringify(savedPlan) });
          if (savedEls) await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_elements", value: JSON.stringify(savedEls) });
          if (savedCams) await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_cameras", value: JSON.stringify(savedCams) });
          if (savedEnts) await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_entities", value: JSON.stringify(savedEnts) });
          if (this._editingProperty !== null && this._editingProperty !== undefined) await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_property", value: JSON.stringify({ points: this._editingProperty }) });
          // Reflect immediately so the 3D house updates now, not on the next fetch.
          if (this._liveData && this._liveData.config) {
            if (savedPlan) this._liveData.config.floor_plan_rooms = savedPlan;
            if (savedEls) this._liveData.config.floor_plan_elements = savedEls;
            if (savedCams) this._liveData.config.floor_plan_cameras = savedCams;
            if (savedEnts) this._liveData.config.floor_plan_entities = savedEnts;
            if (this._editingProperty !== null && this._editingProperty !== undefined) this._liveData.config.floor_plan_property = { points: this._editingProperty };
          }
          this._house3dBoxKey = null;
          this._editingPlan = null; this._editingElements = null; this._editingCameras = null; this._editingEntities = null; this._editingProperty = null;
          this._toast("\u2713 Floor plan saved", "ok");
        } catch (err) { this._toast("\u2717 Save failed \u2014 " + err, "err"); }
      });
    }

    // Reset
    const fpReset = this.shadowRoot.querySelector("#fp-reset");
    if (fpReset) {
      fpReset.addEventListener("click", async () => {
        this._editingPlan = null;
        try {
          await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_rooms", value: "" });
          if (this._liveData && this._liveData.config) this._liveData.config.floor_plan_rooms = {};
          this._house3dBoxKey = null;
          this._editingPlan = null;
          this._toast("\u2713 Floor plan reset to default", "ok");
          this._rerenderFloorEditor();
        } catch (err) { this._toast("\u2717 Reset failed \u2014 " + err, "err"); }
      });
    }

    // Add Room
    const fpAdd = this.shadowRoot.querySelector("#fp-add-room");
    if (fpAdd) {
      fpAdd.addEventListener("click", () => {
        const plan = this._getEditingPlan();
        const floor = this._editorFloor || '1f';
        if (!plan[floor]) return;
        const name = prompt("Room name:");
        if (!name) return;
        const type = prompt("Type (room, bath, stairs, door, outdoor):", "room") || "room";
        plan[floor].rooms = plan[floor].rooms || [];
        plan[floor].rooms.push({ name: name, x: 50, y: 50, w: 60, h: 40, type: type });
        this._rerenderFloorEditor();
        this._toast("Added " + name + " \u2014 drag to position, then Save", "ok");
      });
    }
    // L-shaped room: a six-corner polygon you can pull into any L/T/U by
    // dragging corners; edge midpoints add more corners.
    const fpLRoom = this.shadowRoot.querySelector("#fp-add-lroom");
    if (fpLRoom) {
      fpLRoom.addEventListener("click", () => {
        const plan = this._getEditingPlan();
        const floor = this._editorFloor || '1f';
        if (!plan[floor]) return;
        const name = prompt("Room name:");
        if (!name) return;
        const x = 40, y = 40;
        const pts = [[x, y], [x + 80, y], [x + 80, y + 45], [x + 45, y + 45], [x + 45, y + 80], [x, y + 80]];
        plan[floor].rooms = plan[floor].rooms || [];
        plan[floor].rooms.push({ name: name, x: x, y: y, w: 80, h: 80, type: 'room', points: pts });
        this._rerenderFloorEditor();
        this._toast("Added L-shaped " + name + " \u2014 drag the corners to shape it, then Save", "ok");
      });
    }
    // House style + attached side, settable right in the editor — saves config
    // and re-renders the 3D preview live.
    const fpHomeType = this.shadowRoot.querySelector("#fp-home-type");
    if (fpHomeType) {
      fpHomeType.addEventListener("change", async () => {
        const val = fpHomeType.value;
        if (this._liveData && this._liveData.config) this._liveData.config.residence_style = val;
        this._refreshEditorPreview();
        const rs = this._resStyles()[val];
        this._toast("\u25c9 Home type \u2192 " + (rs ? rs.label : val), "ok");
        try { await this._saveConfig('residence_style', val); } catch (_) {}
      });
    }
    const fpHomeAttach = this.shadowRoot.querySelector("#fp-home-attached");
    if (fpHomeAttach) {
      fpHomeAttach.addEventListener("change", async () => {
        const val = fpHomeAttach.value;
        if (this._liveData && this._liveData.config) this._liveData.config.home_attached = val;
        this._refreshEditorPreview();
        this._toast("\u25c9 Attached \u2192 " + (val === 'none' ? 'detached' : val), "ok");
        try { await this._saveConfig('home_attached', val); } catch (_) {}
      });
    }
    const fpHomeRoof = this.shadowRoot.querySelector("#fp-home-roof");
    if (fpHomeRoof) {
      fpHomeRoof.addEventListener("change", async () => {
        const val = fpHomeRoof.value;
        if (this._liveData && this._liveData.config) this._liveData.config.home_roof = val;
        this._refreshEditorPreview();
        this._toast("\u25c9 Roof \u2192 " + (val || 'style default'), "ok");
        try { await this._saveConfig('home_roof', val); } catch (_) {}
      });
    }
    const fpZone = this.shadowRoot.querySelector("#fp-add-zone");
    if (fpZone) {
      fpZone.addEventListener("click", () => {
        const plan = this._getEditingPlan();
        const floor = this._editorFloor || '1f';
        if (!plan[floor]) return;
        const name = prompt("Outdoor zone name (e.g. Front Yard, Driveway, Backyard):");
        if (!name) return;
        plan[floor].rooms = plan[floor].rooms || [];
        const _house = plan[floor].rooms.filter(r => r.type !== 'outdoor');
        let _zx = 40, _zy = 40, _zw = 90, _zh = 70;
        if (_house.length) {
          let hx0 = 1e9, hx1 = -1e9, hy1 = -1e9;
          _house.forEach(r => { hx0 = Math.min(hx0, r.x); hx1 = Math.max(hx1, r.x + r.w); hy1 = Math.max(hy1, r.y + r.h); });
          _zx = Math.round(hx0); _zy = Math.round(hy1 + 25); _zw = Math.round(Math.max(hx1 - hx0, 90));
        }
        plan[floor].rooms.push({ name: name, x: _zx, y: _zy, w: _zw, h: _zh, type: 'outdoor', points: [[_zx, _zy], [_zx + _zw, _zy], [_zx + _zw, _zy + _zh], [_zx, _zy + _zh]] });
        this._rerenderFloorEditor();
        this._toast("Added zone " + name + " \u2014 size it over the area the camera watches, then Save", "ok");
      });
    }
    const fpProp = this.shadowRoot.querySelector("#fp-add-property");
    if (fpProp) {
      fpProp.addEventListener("click", () => {
        const cur = this._propertyPts();
        if (cur.length >= 3) {
          if (confirm(this._t("Remove the property boundary?"))) { this._setProperty([]); this._rerenderFloorEditor(); this._toast("Property boundary cleared", "ok"); }
          return;
        }
        const floor = this._editorFloor || '1f';
        const rooms = ((this._getEditingPlan()[floor] || {}).rooms) || [];
        let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
        rooms.forEach(r => { x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y); x1 = Math.max(x1, r.x + r.w); y1 = Math.max(y1, r.y + r.h); });
        if (!isFinite(x0)) { x0 = 20; y0 = 20; x1 = 220; y1 = 170; }
        const m = Math.max(150, Math.max(x1 - x0, y1 - y0) * 0.7);   // generous default lot — front/back/side room to place zones
        this._setProperty([[Math.round(x0 - m), Math.round(y0 - m)], [Math.round(x1 + m), Math.round(y0 - m)], [Math.round(x1 + m), Math.round(y1 + m)], [Math.round(x0 - m), Math.round(y1 + m)]]);
        this._rerenderFloorEditor();
        this._toast("Property boundary added \u2014 drag the corners to your lot lines; double-click an edge to add a corner, right-click a corner to remove", "ok");
      });
    }

    // Units toggle
    const fpUnits = this.shadowRoot.querySelector("#fp-units");
    if (fpUnits) {
      fpUnits.addEventListener("click", async () => {
        const next = this._fpUnits() === 'metric' ? 'imperial' : 'metric';
        try {
          await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_units", value: next });
          if (this._liveData && this._liveData.config) this._liveData.config.floor_plan_units = next;
          this._rerenderFloorEditor();
          this._toast("Units: " + (next === 'metric' ? 'Metric (m)' : 'Imperial (ft)'), "ok");
        } catch (err) { this._toast("\u2717 " + err, "err"); }
      });
    }

    // Image import
    const fpImg = this.shadowRoot.querySelector(".fp-import-img");
    if (fpImg) {
      fpImg.addEventListener("change", async (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = async (ev) => {
          const base64 = ev.target.result;
          const floor = this._editorFloor || "1f";
          let bgs = {};
          try {
            const raw = this._data().config?.floor_plan_bg;
            if (raw) bgs = typeof raw === 'string' ? JSON.parse(raw) : raw;
          } catch (_) {}
          bgs[floor] = base64;
          try {
            await this._hass.callWS({ type: "jarvis/update_config", key: "floor_plan_bg", value: JSON.stringify(bgs) });
            try { await this._saveBgTransform(floor, null); } catch (_) {}  // new image: default fit
            this._toast("\u2713 Background image set for " + floor, "ok");
            this._rerenderFloorEditor();
          } catch (err) { this._toast("\u2717 Image import failed \u2014 " + err, "err"); }
        };
        reader.readAsDataURL(file);
      });
    }

    // Import a floor plan from a vacuum-map / image entity (#405). Populate the
    // source dropdown lazily, then import the chosen entity's current image.
    const fpEntSel = this.shadowRoot.querySelector(".fp-import-entity");
    if (fpEntSel && !fpEntSel._loaded) {
      fpEntSel._loaded = true;
      (async () => {
        try {
          const res = await this._hass.callWS({ type: "jarvis/floorplan_sources" });
          const sources = (res && res.sources) || [];
          for (const s of sources) {
            const opt = document.createElement("option");
            opt.value = s.entity_id;
            opt.textContent = (s.name || s.entity_id) + " (" + s.domain + ")";
            fpEntSel.appendChild(opt);
          }
          if (!sources.length) {
            const opt = document.createElement("option");
            opt.value = ""; opt.disabled = true;
            opt.textContent = "no map/image entities found";
            fpEntSel.appendChild(opt);
          }
        } catch (_) { /* best-effort */ }
      })();
    }
    const fpEntBtn = this.shadowRoot.getElementById("fp-import-entity-btn");
    if (fpEntBtn) {
      fpEntBtn.addEventListener("click", async () => {
        const sel = this.shadowRoot.querySelector(".fp-import-entity");
        const entity_id = sel && sel.value;
        if (!entity_id) { this._toast("Pick a map/image entity first", "err"); return; }
        const floor = this._editorFloor || "1f";
        try {
          await this._hass.callWS({ type: "jarvis/import_floorplan", entity_id, floor });
          this._toast("✓ Floor plan imported from " + entity_id + " for " + floor, "ok");
          await this._fetchAndRender();
          try { await this._saveBgTransform(floor, null); } catch (_) {}  // new map: default fit
          this._rerenderFloorEditor();
        } catch (err) {
          this._toast("✗ Import failed — " + (err?.message || err), "err");
        }
      });
    }

    // Detect room SHAPES from the selected vacuum/map entity (#405 follow-up):
    // the backend segments the map into room polygons; we append them to the
    // editing plan for the user to review/rename/position, then Save.
    const fpDetectBtn = this.shadowRoot.getElementById("fp-detect-rooms-btn");
    if (fpDetectBtn) {
      fpDetectBtn.addEventListener("click", async () => {
        const sel = this.shadowRoot.querySelector(".fp-import-entity");
        const entity_id = sel && sel.value;
        if (!entity_id) { this._toast("Pick a map/image entity first", "err"); return; }
        const floor = this._editorFloor || "1f";
        this._toast("Detecting rooms from " + entity_id + "…", "ok");
        try {
          const res = await this._hass.callWS({ type: "jarvis/segment_floorplan_rooms", entity_id });
          const rooms = (res && res.rooms) || [];
          if (!rooms.length) { this._toast("No rooms detected in that map", "err"); return; }
          const plan = this._getEditingPlan();
          if (!plan[floor]) return;
          plan[floor].rooms = plan[floor].rooms || [];
          for (const r of rooms) plan[floor].rooms.push(r);
          this._rerenderFloorEditor();
          this._toast("✓ Detected " + rooms.length + " room(s) — review, rename, position, then Save", "ok");
        } catch (err) {
          this._toast("✗ Room detection failed — " + (err?.message || err), "err");
        }
      });
    }

    // Export layout to a JSON file (backup / restore for home-layout upgrades)
    const fpExport = this.shadowRoot.querySelector("#fp-export");
    if (fpExport) {
      fpExport.addEventListener("click", () => {
        try {
          const data = JSON.stringify(this._getEditingPlan(), null, 2);
          const blob = new Blob([data], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url; a.download = "jarvis-floor-plan.json";
          a.click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
          this._toast("\u2713 Floor plan exported", "ok");
        } catch (err) { this._toast("\u2717 Export failed \u2014 " + err, "err"); }
      });
    }

    // Import a layout JSON file into the editor (review, then Save to apply)
    const fpImportLayout = this.shadowRoot.querySelector(".fp-import-layout");
    if (fpImportLayout) {
      fpImportLayout.addEventListener("change", (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = (ev) => {
          try {
            const parsed = JSON.parse(ev.target.result);
            if (!parsed || typeof parsed !== "object" || !Object.keys(parsed).length) throw new Error("empty");
            this._editingPlan = parsed;
            if (!this._editingPlan[this._editorFloor]) this._editorFloor = Object.keys(parsed)[0];
            this._rerenderFloorEditor();
            this._toast("\u2713 Layout imported \u2014 review, then Save to apply", "ok");
          } catch (err) { this._toast("\u2717 Invalid layout file", "err"); }
        };
        reader.readAsText(file);
      });
    }

    // Openings (windows/doors) — add / edit / remove (v7.94.0)
    const addElem = (type, kind) => {
      const fl = this._editorFloor || '1f';
      this._elemsFor(fl).push({ id: 'e' + Date.now().toString(36), type: type, kind: kind, wall: 'front', pos: 0.5, w: 20, entity: '' });
      this._rerenderFloorEditor();
    };
    const _oaw = this.shadowRoot.querySelector('#op-add-window'); if (_oaw) _oaw.addEventListener('click', () => addElem('window', null));
    const _oiw = this.shadowRoot.querySelector('#op-add-intwindow'); if (_oiw) _oiw.addEventListener('click', () => addElem('window', 'interior'));
    const _ofr = this.shadowRoot.querySelector('#op-add-frenchdoor'); if (_ofr) _ofr.addEventListener('click', () => addElem('door', 'french'));
    const _oae = this.shadowRoot.querySelector('#op-add-extdoor'); if (_oae) _oae.addEventListener('click', () => addElem('door', 'exterior'));
    const _oac = this.shadowRoot.querySelector('#op-add-cellar'); if (_oac) _oac.addEventListener('click', () => addElem('door', 'cellar'));
    const _ofd = this.shadowRoot.querySelector('#op-add-fdormer'); if (_ofd) _ofd.addEventListener('click', () => { this._elemsFor(this._editorFloor || '1f').push({ id: 'e' + Date.now().toString(36), type: 'dormer', slope: 'front', pos: 0.5, entity: '' }); this._rerenderFloorEditor(); });
    const _ord = this.shadowRoot.querySelector('#op-add-rdormer'); if (_ord) _ord.addEventListener('click', () => { this._elemsFor(this._editorFloor || '1f').push({ id: 'e' + Date.now().toString(36), type: 'dormer', slope: 'rear', pos: 0.5, entity: '' }); this._rerenderFloorEditor(); });
    const _oai = this.shadowRoot.querySelector('#op-add-intdoor'); if (_oai) _oai.addEventListener('click', () => addElem('door', 'interior'));
    const _ocs = this.shadowRoot.querySelector('#op-add-cased'); if (_ocs) _ocs.addEventListener('click', () => addElem('door', 'cased'));
    // Cameras: add / configure / toggle indoor-outdoor / delete
    const _cadd = this.shadowRoot.querySelector('#cam-add');
    if (_cadd) _cadd.addEventListener('click', () => {
      const fl = this._editorFloor || '1f';
      const rms2 = ((this._getEditingPlan()[fl] || {}).rooms) || [];
      let ccx = 100, ccy = 80;
      if (rms2.length) { let mnx=1e9,mny=1e9,mxx=-1e9,mxy=-1e9; rms2.forEach(r=>{mnx=Math.min(mnx,r.x);mny=Math.min(mny,r.y);mxx=Math.max(mxx,r.x+r.w);mxy=Math.max(mxy,r.y+r.h);}); ccx=Math.round((mnx+mxx)/2); ccy=Math.round((mny+mxy)/2); }
      this._camsFor(fl).push({ id: 'c' + Date.now().toString(36), x: ccx, y: ccy, angle: 270, fov: 90, range: 55, entity: '', indoor: true });
      this._rerenderFloorEditor();
    });
    const _setCamField = (f) => {
      const cam = this._camsFor(this._editorFloor || '1f')[parseInt(f.getAttribute('data-ci'))];
      if (!cam) return null;
      const k = f.getAttribute('data-cam');
      if (k === 'range') cam.range = this._fpFromReal(parseFloat(f.value) || 10);
      else if (k === 'angle' || k === 'fov') { cam[k] = parseFloat(f.value); if (k === 'fov') cam.fov_src = 'manual'; }
      else cam[k] = f.value;
      return cam;
    };
    this.shadowRoot.querySelectorAll('.cam-field').forEach(f => {
      // during drag: update just the cone (cheap). On commit: full re-render → coverage recomputes.
      f.addEventListener('input', () => {
        const cam = _setCamField(f);
        if (!cam || f.getAttribute('data-cam') === 'entity') return;
        const g = this.shadowRoot.querySelector('.fp-cam[data-cam-idx="' + f.getAttribute('data-ci') + '"]');
        if (g) { const cone = g.querySelector('.fp-cam-cone'); if (cone) cone.setAttribute('d', this._clippedCone(cam, this._planGeometry(this._editorFloor || '1f'))); }
      });
      f.addEventListener('change', () => { _setCamField(f); this._rerenderFloorEditor(); });
    });
    this.shadowRoot.querySelectorAll('.cam-io').forEach(b => b.addEventListener('click', () => {
      const cam = this._camsFor(this._editorFloor || '1f')[parseInt(b.getAttribute('data-ci'))];
      if (!cam) return; cam.indoor = (cam.indoor === false); this._rerenderFloorEditor();
    }));
    this.shadowRoot.querySelectorAll('.cam-del').forEach(b => b.addEventListener('click', () => {
      this._camsFor(this._editorFloor || '1f').splice(parseInt(b.getAttribute('data-ci')), 1);
      this._rerenderFloorEditor();
    }));
    // FOV help (no manual needed): lens calculator, presets, diagonal
    // converter, default. Values land in the existing cam.fov (slider
    // range 20-170, step 5) + fov_src so the row shows a ~est badge.
    const _fhCam = (ci) => this._camsFor(this._editorFloor || '1f')[parseInt(ci)];
    const _fhPanel = (ci) => this.shadowRoot.querySelector('.cam-fovhelp[data-ci="' + ci + '"]');
    const _fhSnap = (v) => Math.max(20, Math.min(170, Math.round(v / 5) * 5));
    const _fhApply = (cam, h, src, extra) => {
      if (!cam || !isFinite(h) || h == null) return;   // isFinite(null) is true — guard first
      cam.fov = _fhSnap(h); cam.fov_src = src;
      if (extra) Object.assign(cam, extra);
      this._rerenderFloorEditor();
    };
    this.shadowRoot.querySelectorAll('.cam-fh-toggle').forEach(b => b.addEventListener('click', () => {
      const ci = parseInt(b.getAttribute('data-ci'));
      this._camFovHelpOpen = (this._camFovHelpOpen === ci) ? null : ci;
      this._rerenderFloorEditor();
    }));
    // Live readouts while typing (no re-render — just the computed spans).
    const _fhLensOut = (ci) => {
      const panel = _fhPanel(ci); if (!panel) return;
      const lensEl = panel.querySelector('.cam-fh-lens'), senEl = panel.querySelector('.cam-fh-sensor'), out = panel.querySelector('.cam-fh-out');
      if (!lensEl || !senEl || !out) return;
      const h = this._camFovFromLens(parseFloat(lensEl.value), parseFloat(senEl.value));
      out.innerHTML = '\u2192 <b>' + (h != null ? Math.round(h * 10) / 10 : '\u2014') + '\u00b0</b> horizontal';
    };
    const _fhDiagOut = (ci) => {
      const panel = _fhPanel(ci); if (!panel) return;
      const dEl = panel.querySelector('.cam-fh-diag'), aEl = panel.querySelector('.cam-fh-aspect'), out = panel.querySelector('.cam-fh-diag-out');
      if (!dEl || !aEl || !out) return;
      const parts = aEl.value.split(':').map(Number);
      const h = this._camFovDiagToHorizontal(parseFloat(dEl.value), parts[0], parts[1]);
      out.innerHTML = '\u2192 <b>' + (h != null ? Math.round(h * 10) / 10 : '\u2014') + '\u00b0</b> horizontal';
    };
    this.shadowRoot.querySelectorAll('.cam-fh-lens, .cam-fh-sensor').forEach(el => el.addEventListener('input', () => _fhLensOut(el.getAttribute('data-ci'))));
    this.shadowRoot.querySelectorAll('.cam-fh-diag, .cam-fh-aspect').forEach(el => el.addEventListener('input', () => _fhDiagOut(el.getAttribute('data-ci'))));
    this.shadowRoot.querySelectorAll('.cam-fh-preset').forEach(b => b.addEventListener('click', () => {
      const ci = b.getAttribute('data-ci'), panel = _fhPanel(ci);
      if (!panel) return;
      const lensEl = panel.querySelector('.cam-fh-lens'), senEl = panel.querySelector('.cam-fh-sensor');
      if (lensEl) lensEl.value = b.getAttribute('data-mm');
      // Presets apply immediately (not just the lens input) — otherwise the
      // FOV slider visibly "snaps back" to the old value.
      _fhApply(_fhCam(ci), this._camFovFromLens(parseFloat(b.getAttribute('data-mm')), senEl ? parseFloat(senEl.value) : 5.6), 'lens', { fov_lens: parseFloat(b.getAttribute('data-mm')), fov_sensor: senEl ? parseFloat(senEl.value) : 5.6 });
    }));
    this.shadowRoot.querySelectorAll('.cam-fh-apply-lens').forEach(b => b.addEventListener('click', () => {
      const ci = b.getAttribute('data-ci'), panel = _fhPanel(ci);
      if (!panel) return;
      const lensEl = panel.querySelector('.cam-fh-lens'), senEl = panel.querySelector('.cam-fh-sensor');
      if (!lensEl || !senEl) return;
      _fhApply(_fhCam(ci), this._camFovFromLens(parseFloat(lensEl.value), parseFloat(senEl.value)), 'lens', { fov_lens: parseFloat(lensEl.value), fov_sensor: parseFloat(senEl.value) });
    }));
    this.shadowRoot.querySelectorAll('.cam-fh-apply-diag').forEach(b => b.addEventListener('click', () => {
      const ci = b.getAttribute('data-ci'), panel = _fhPanel(ci);
      if (!panel) return;
      const dEl = panel.querySelector('.cam-fh-diag'), aEl = panel.querySelector('.cam-fh-aspect');
      if (!dEl || !aEl) return;
      const parts = aEl.value.split(':').map(Number);
      _fhApply(_fhCam(ci), this._camFovDiagToHorizontal(parseFloat(dEl.value), parts[0], parts[1]), 'diagonal');
    }));
    this.shadowRoot.querySelectorAll('.cam-fh-default').forEach(b => b.addEventListener('click', () => {
      _fhApply(_fhCam(b.getAttribute('data-ci')), 100, 'default');
    }));

    // Devices on plan: add / remove (positions saved with the plan) + bg opacity (saved immediately)
    const _eadd = this.shadowRoot.querySelector('#ent-add');
    if (_eadd) _eadd.addEventListener('click', () => {
      const inp = this.shadowRoot.querySelector('#fp-ent-input');
      const val = inp && inp.value.trim();
      if (!val) return;
      if (!(this._hass && this._hass.states && this._hass.states[val])) { this._toast('"' + val + '" is not a known entity id', 'err'); return; }
      const fl = this._editorFloor || '1f';
      if (this._entsFor(fl).some(x => x.e === val)) { this._toast('Already placed on this floor', 'err'); return; }
      const rms3 = ((this._getEditingPlan()[fl] || {}).rooms) || [];
      let ecx = 100, ecy = 80;
      if (rms3.length) { let mnx=1e9,mny=1e9,mxx=-1e9,mxy=-1e9; rms3.forEach(r=>{mnx=Math.min(mnx,r.x);mny=Math.min(mny,r.y);mxx=Math.max(mxx,r.x+r.w);mxy=Math.max(mxy,r.y+r.h);}); ecx=Math.round((mnx+mxx)/2); ecy=Math.round((mny+mxy)/2); }
      this._entsFor(fl).push({ e: val, x: ecx, y: ecy });
      this._rerenderFloorEditor();
    });
    this.shadowRoot.querySelectorAll('.ent-del').forEach(b => b.addEventListener('click', () => {
      this._entsFor(this._editorFloor || '1f').splice(parseInt(b.getAttribute('data-ei')), 1);
      this._rerenderFloorEditor();
    }));
    const _bgop = this.shadowRoot.querySelector('#fp-bg-op');
    if (_bgop) {
      const _bgv = this.shadowRoot.querySelector('#fp-bg-op-val');
      _bgop.addEventListener('input', () => { if (_bgv) _bgv.textContent = Math.round(parseFloat(_bgop.value) * 100) + '%'; });
      _bgop.addEventListener('change', async () => {
        const v = String(parseFloat(_bgop.value));
        try {
          await this._hass.callWS({ type: 'jarvis/update_config', key: 'floor_plan_bg_opacity', value: v });
          if (this._liveData && this._liveData.config) this._liveData.config.floor_plan_bg_opacity = v;
          this._rerenderFloorEditor();
        } catch (err) { this._toast('\u2717 ' + err, 'err'); }
      });
    }

    const _ccomp = this.shadowRoot.querySelector('#cam-compute');
    if (_ccomp) _ccomp.addEventListener('click', async () => {
      const fl = this._editorFloor || '1f';
      const cams = this._camsFor(fl);
      if (!cams.length) return;
      _ccomp.disabled = true; const _lbl = _ccomp.textContent; _ccomp.textContent = 'Computing\u2026';
      const geo = this._planGeometry(fl), openings = this._openingDescriptions(fl);
      for (const cam of cams) {
        const cand = this._computeCoverage(fl, cam, geo);
        const ctx = { entity: cam.entity || '', room: this._roomAt(fl, cam.x, cam.y), fov: cam.fov || 90, range_ft: this._fpToReal(cam.range || 55), indoor: cam.indoor !== false, candidates: cand, openings: openings };
        try { cam.coverage = await this._hass.callWS({ type: 'jarvis/compute_camera_coverage', camera: ctx }); } catch (err) { /* keep going */ }
      }
      _ccomp.disabled = false; _ccomp.textContent = _lbl;
      this._rerenderFloorEditor();
      this._toast('\u2713 Coverage computed \u2014 Save Layout to keep it', 'ok');
    });
    this.shadowRoot.querySelectorAll('.op-field').forEach(f => {
      f.addEventListener('change', () => {
        const arr = this._elemsFor(this._editorFloor || '1f'), e = arr[parseInt(f.getAttribute('data-i'))];
        if (!e) return;
        const op = f.getAttribute('data-op');
        if (op === 'w') e.w = this._fpFromReal(parseFloat(f.value) || 4);
        else if (op === 'pos') e.pos = parseFloat(f.value);
        else if (op === 'edge') {
          e.edge = parseInt(f.value, 10) || 0;
          const a = this._openingAnchor(this._editorFloor || '1f', e);
          if (a) e.wall = a.wall;
        }
        else if (op === 'room') { e.room = f.value; delete e.edge; }
        else e[op] = f.value;
        this._rerenderFloorEditor();
      });
    });
    this.shadowRoot.querySelectorAll('.op-del').forEach(b => b.addEventListener('click', () => {
      this._elemsFor(this._editorFloor || '1f').splice(parseInt(b.getAttribute('data-i')), 1);
      this._rerenderFloorEditor();
    }));
    // Highlight an opening's marker while you hover its row or pick its sensor (v7.94.0)
    const glowMarker = (i, on) => {
      const m = this.shadowRoot.querySelector('.op-marker[data-op-marker="' + i + '"]');
      if (m) m.classList.toggle('op-glow', on);
    };
    this.shadowRoot.querySelectorAll('.op-row').forEach(row => {
      const i = row.getAttribute('data-i');
      row.addEventListener('mouseenter', () => glowMarker(i, true));
      row.addEventListener('mouseleave', () => glowMarker(i, false));
      const ent = row.querySelector('.op-ent');
      if (ent) {
        ent.addEventListener('focus', () => glowMarker(i, true));
        ent.addEventListener('blur', () => glowMarker(i, false));
      }
    });

    // Drag / resize / select / right-click delete
    this._wireFloorPlanDrag();
  }

  _toast(msg, kind = "ok") {
    const wrap = this.shadowRoot.querySelector("#toast-wrap");
    if (!wrap) return;
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    wrap.appendChild(el);
    setTimeout(() => el.classList.add("out"), 2600);
    setTimeout(() => el.remove(), 3100);
  }

  _wireFloorPlanDrag() {
    const svgEl = this.shadowRoot.querySelector("#fp-editor-svg");
    if (!svgEl) return;
    this._updateSatOverlay();   // initial scale-bar sizing for the fitted view
    const self = this;
    const plan = this._getEditingPlan(); // shared editing copy
    const floor = this._editorFloor || '1f';
    const rooms = plan[floor]?.rooms;
    if (!rooms) return;

    let dragging = null;
    let panning = null;
    let _infoIdx = -1;
    // Grundriss r4: in Pan mode or with objects locked, object drags are
    // disabled — the SVG pan handler (below) then pans instead. A plain
    // click still selects (room/zone selection in the pan handler).
    const _editMode = () => !!self._fpEditMode;
        const infoEl = this.shadowRoot.querySelector("#fp-selected-info");

    function svgPoint(e) {
      const pt = svgEl.createSVGPoint();
      const ctm = svgEl.getScreenCTM().inverse();
      pt.x = e.clientX; pt.y = e.clientY;
      return pt.matrixTransform(ctm);
    }
    const vbFromAttr = () => { const p = (svgEl.getAttribute('viewBox') || '0 0 320 140').split(' ').map(Number); return { x: p[0], y: p[1], w: p[2], h: p[3] }; };

    // Edge-snap: pull a moving/resizing room flush against another building's
    // edges, so enclosed rooms form ONE connected footprint — one roof mass in
    // the 3D render instead of a gable per disjoint room.
    const SNAP_T = 4;
    const _edgeCoords = (skipIdx) => {
      const xs = [], ys = [];
      rooms.forEach((r, j) => {
        if (j === skipIdx || r.type === 'outdoor' || r.type === 'stairs' || r.type === 'door') return;
        self._zonePoints(r).forEach(p => { xs.push(p[0]); ys.push(p[1]); });
      });
      return { xs, ys };
    };
    const _snapAxis = (edges, cands) => {
      let best = null;
      edges.forEach(v => cands.forEach(c => {
        const d = c - v;
        if (Math.abs(d) <= SNAP_T && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, pos: c };
      }));
      return best;
    };
    const _snapGuide = (vx, hy) => {
      let g = svgEl.querySelector('.fp-snap-g');
      if (vx == null && hy == null) { if (g) g.remove(); return; }
      if (!g) {
        g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        g.setAttribute('class', 'fp-snap-g'); g.setAttribute('pointer-events', 'none');
        svgEl.appendChild(g);
      }
      const v = vbFromAttr();
      let h = '';
      if (vx != null) h += '<line x1="' + vx + '" y1="' + v.y + '" x2="' + vx + '" y2="' + (v.y + v.h) + '" stroke="#00f5a0" stroke-width="0.7" stroke-dasharray="3 2"/>';
      if (hy != null) h += '<line x1="' + v.x + '" y1="' + hy + '" x2="' + (v.x + v.w) + '" y2="' + hy + '" stroke="#00f5a0" stroke-width="0.7" stroke-dasharray="3 2"/>';
      g.innerHTML = h;
    };
    // Floating W × H readout that tracks the shape while you resize/drag it.
    const _showLiveDims = (g, x, y, txt) => {
      if (!g) return;
      let t = g.querySelector('.fp-live-dims');
      if (!t) {
        t = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        t.setAttribute('class', 'fp-live-dims');
        t.setAttribute('text-anchor', 'middle');
        t.setAttribute('pointer-events', 'none');
        t.setAttribute('style', 'font-size:5.5px;fill:#ffb85a;letter-spacing:0.4px;');
        g.appendChild(t);
      }
      t.setAttribute('x', x); t.setAttribute('y', y);
      t.textContent = txt;
    };

    function updateInfo(rm) {
      if (!infoEl || !rm) return;
      const idx = rooms.indexOf(rm), uL = self._fpUnitLabel();
      const ist = 'width:54px;background:var(--bg);border:1px solid var(--line);color:var(--cyan);border-radius:4px;padding:2px 4px;font-family:var(--font-mono);font-size:11px;';
      if (idx !== _infoIdx) {
        _infoIdx = idx;
        const isPoly = !!(rm.points && rm.points.length >= 3);
        infoEl.innerHTML = '<b>' + rm.name.toUpperCase() + '</b> \u00b7 ' + rm.type + ' \u00b7 '
          + (isPoly
            ? rm.points.length + ' corners \u00b7 '
              + 'W <input class="fp-dim-in" data-dim="w" type="number" step="0.5" min="1" style="' + ist + '"> ' + uL
              + ' \u00d7 L <input class="fp-dim-in" data-dim="h" type="number" step="0.5" min="1" style="' + ist + '"> ' + uL
              + ' \u00b7 drag corners to reshape'
              + ' <button class="ctrl fp-unshape-btn" style="padding:2px 8px;font-size:9px;margin-left:8px;">\u25ad Make rectangular</button>'
            : 'W <input class="fp-dim-in" data-dim="w" type="number" step="0.5" min="1" style="' + ist + '"> ' + uL
              + ' \u00d7 L <input class="fp-dim-in" data-dim="h" type="number" step="0.5" min="1" style="' + ist + '"> ' + uL
              + (rm.type !== 'outdoor' ? ' <button class="ctrl fp-reshape-btn" style="padding:2px 8px;font-size:9px;margin-left:8px;">\u25c7 Reshape</button>' : ''));
        const rshBtn = infoEl.querySelector('.fp-reshape-btn');
        if (rshBtn) rshBtn.addEventListener('click', () => {
          const r = rooms[_infoIdx]; if (!r) return;
          self._ensureZonePoints(r); self._syncRoomBBox(r);
          _infoIdx = -1;
          self._rerenderFloorEditor();
          self._toast('Reshape: drag the corners, click an edge midpoint to add one, right-click a corner to remove', 'ok');
        });
        const ushBtn = infoEl.querySelector('.fp-unshape-btn');
        if (ushBtn) ushBtn.addEventListener('click', () => {
          const r = rooms[_infoIdx]; if (!r) return;
          delete r.points;
          _infoIdx = -1;
          self._rerenderFloorEditor();
        });
        // Per-building roof type — only meaningful on a disjoint building
        // (merged masses share one roof); pick "House default" to inherit.
        if (rm.type !== 'outdoor' && rm.type !== 'stairs' && rm.type !== 'door') {
          infoEl.insertAdjacentHTML('beforeend', ' \u00b7 roof <select class="fp-room-roof" style="background:var(--bg);border:1px solid var(--line);color:var(--cyan);border-radius:4px;padding:1px 3px;font-family:var(--font-mono);font-size:10px;">'
            + self._optsLabeled([['', 'House default']].concat(self._roofTypePairs().slice(1)), rm.roof || '') + '</select>');
          infoEl.querySelector('.fp-room-roof').addEventListener('change', (ev) => {
            const r = rooms[_infoIdx]; if (!r) return;
            if (ev.target.value) r.roof = ev.target.value; else delete r.roof;
            self._refreshEditorPreview();
          });
        }
        infoEl.querySelectorAll('.fp-dim-in').forEach(inp => {
          inp.addEventListener('change', () => {
            const r = rooms[_infoIdx]; if (!r) return;
            const v = parseFloat(inp.value); if (!(v > 0)) return;
            const isW = inp.getAttribute('data-dim') === 'w', nu = self._fpFromReal(v);
            if (r.points && r.points.length >= 3) {
              // Polygon: scale the whole shape so its bounding box hits the
              // typed dimension — proportions keep, shape stays an L.
              let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
              r.points.forEach(p => { x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]); });
              const s = isW ? nu / Math.max(1, x1 - x0) : nu / Math.max(1, y1 - y0);
              r.points.forEach(p => { if (isW) p[0] = x0 + (p[0] - x0) * s; else p[1] = y0 + (p[1] - y0) * s; });
              self._syncRoomBBox(r);
            } else if (isW) r.w = nu; else r.h = nu;
            redraw();
          });
        });
      }
      if (rm.points && rm.points.length >= 3) self._syncRoomBBox(rm);
      const wIn = infoEl.querySelector('.fp-dim-in[data-dim="w"]');
      const hIn = infoEl.querySelector('.fp-dim-in[data-dim="h"]');
      const act = self.shadowRoot.activeElement;
      if (wIn && act !== wIn) wIn.value = self._fpToReal(rm.w);
      if (hIn && act !== hIn) hIn.value = self._fpToReal(rm.h);
    }

    function redraw() {
      const canvas = self.shadowRoot.querySelector("#fp-editor-canvas");
      if (canvas) {
        canvas.innerHTML = self._renderEditableSVG(plan, floor);
        setTimeout(() => self._wireFloorPlanDrag(), 10);
      }
      self._refreshEditorPreview();
    }

    // Room drag start
    svgEl.querySelectorAll(".fp-drag-room").forEach(g => {
      const rect = g.querySelector(".fp-drag-rect");
      if (!rect) return;

      // Left click — drag
      rect.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4: pan / locked — let the SVG pan
        if (e.button !== 0) return;
        e.preventDefault();
        const idx = parseInt(g.getAttribute("data-idx"));
        const rm = rooms[idx];
        if (!rm) return;
        const pt = svgPoint(e);
        dragging = { idx, startX: pt.x, startY: pt.y, origX: rm.x, origY: rm.y, resize: false };
        rect.setAttribute("stroke-width", "2.5");
        self._fpSelIdx = idx;
        updateInfo(rm);
      });

      // Right click — delete
      g.addEventListener("contextmenu", (e) => {
        if (!_editMode()) { e.preventDefault(); return; }   // r7: in Pan mode right-click does nothing
        e.preventDefault();
        const idx = parseInt(g.getAttribute("data-idx"));
        const rm = rooms[idx];
        if (!rm) return;
        if (confirm(self._t("Delete '{t}' from floor plan?", { t: rm.name }))) {
          rooms.splice(idx, 1);
          self._fpSelIdx = null;
          redraw();
          self._toast("Removed " + rm.name, "ok");
        }
      });
    });

    // Outdoor zone polygons: drag body (move), drag corner (reshape), add/remove corners
    svgEl.querySelectorAll(".fp-zone-path").forEach(pth => {
      pth.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const zi = parseInt(pth.getAttribute("data-zone-idx"));
        const rm = rooms[zi]; if (!rm) return;
        self._ensureZonePoints(rm);
        const pt = svgPoint(e);
        dragging = { zoneBody: true, zi, startX: pt.x, startY: pt.y, ddx: 0, ddy: 0 };
        self._fpSelIdx = zi;
        updateInfo(rm);
      });
    });
    svgEl.querySelectorAll(".fp-zone-vtx").forEach(v => {
      v.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const zi = parseInt(v.getAttribute("data-zone-idx")), vi = parseInt(v.getAttribute("data-vtx"));
        const rm = rooms[zi]; if (!rm) return;
        const pts = self._ensureZonePoints(rm); const p = pts[vi]; if (!p) return;
        const pt = svgPoint(e);
        dragging = { zoneVtx: true, zi, vi, startX: pt.x, startY: pt.y, origX: p[0], origY: p[1] };
        self._fpSelIdx = zi;
      });
      v.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        const zi = parseInt(v.getAttribute("data-zone-idx")), vi = parseInt(v.getAttribute("data-vtx"));
        const rm = rooms[zi]; if (!rm) return;
        const pts = self._ensureZonePoints(rm);
        if (pts.length <= 3) { self._toast("Needs at least 3 corners", "warn"); return; }
        // Removing vertex vi merges edges (vi-1) and vi into one — remap anchors
        // onto the merged edge before the splice changes indices.
        const n = pts.length, pv = (vi - 1 + n) % n;
        const va = pts[pv], vb = pts[vi], vc = pts[(vi + 1) % n];
        const lenA = Math.hypot(vb[0] - va[0], vb[1] - va[1]), lenB = Math.hypot(vc[0] - vb[0], vc[1] - vb[1]), tot = lenA + lenB || 1;
        const midx = (vi === 0) ? n - 2 : vi - 1;
        (self._elemsFor(floor) || []).forEach(el => {
          if (el.room !== rm.name || el.edge == null) return;
          const p = el.pos != null ? el.pos : 0.5;
          if (el.edge === pv) { el.edge = midx; el.pos = p * lenA / tot; }
          else if (el.edge === vi) { el.edge = midx; el.pos = (lenA + lenB * p) / tot; }
          else if (el.edge > vi) el.edge -= 1;
        });
        pts.splice(vi, 1); self._syncRoomBBox(rm); self._rerenderFloorEditor();
      });
    });
    svgEl.querySelectorAll(".fp-zone-mid").forEach(m => {
      m.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const zi = parseInt(m.getAttribute("data-zone-idx")), ei = parseInt(m.getAttribute("data-edge"));
        const rm = rooms[zi]; if (!rm) return;
        const pts = self._ensureZonePoints(rm);
        const a = pts[ei], b = pts[(ei + 1) % pts.length]; if (!a || !b) return;
        pts.splice(ei + 1, 0, [Math.round((a[0] + b[0]) / 2), Math.round((a[1] + b[1]) / 2)]);
        // Remap opening anchors: edge ei just split in two at its midpoint.
        (self._elemsFor(floor) || []).forEach(el => {
          if (el.room !== rm.name || el.edge == null) return;
          const p = el.pos != null ? el.pos : 0.5;
          if (el.edge === ei) { if (p > 0.5) { el.edge = ei + 1; el.pos = p * 2 - 1; } else el.pos = p * 2; }
          else if (el.edge > ei) el.edge += 1;
        });
        self._rerenderFloorEditor();
      });
    });

    // Property boundary: drag a corner, add a corner (edge midpoint), remove (right-click)
    svgEl.querySelectorAll(".fp-prop-vtx").forEach(v => {
      v.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const pi = parseInt(v.getAttribute("data-prop-vtx"));
        const p = (self._propertyPts() || [])[pi];
        if (!p) return;
        const pt = svgPoint(e);
        dragging = { propVtx: pi, startX: pt.x, startY: pt.y, origX: p[0], origY: p[1], property: true };
      });
      v.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        const pi = parseInt(v.getAttribute("data-prop-vtx"));
        const pts = self._propertyPts();
        if (pts.length <= 3) { self._toast("A boundary needs at least 3 corners", "warn"); return; }
        pts.splice(pi, 1); self._rerenderFloorEditor();
      });
    });
    svgEl.querySelectorAll(".fp-prop-mid").forEach(m => {
      m.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const ei = parseInt(m.getAttribute("data-prop-edge"));
        const pts = self._propertyPts();
        const a = pts[ei], b = pts[(ei + 1) % pts.length];
        if (!a || !b) return;
        pts.splice(ei + 1, 0, [Math.round((a[0] + b[0]) / 2), Math.round((a[1] + b[1]) / 2)]);
        self._rerenderFloorEditor();
      });
    });

    // Camera drag + right-click delete
    svgEl.querySelectorAll(".fp-cam").forEach(g => {
      const dot = g.querySelector(".fp-cam-dot");
      if (dot) dot.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const ci = parseInt(g.getAttribute("data-cam-idx"));
        const cam = (self._camsFor(floor) || [])[ci];
        if (!cam) return;
        const pt = svgPoint(e);
        dragging = { camIdx: ci, startX: pt.x, startY: pt.y, origX: cam.x, origY: cam.y, camera: true, geo: self._planGeometry(floor) };
      });
      g.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        const ci = parseInt(g.getAttribute("data-cam-idx"));
        const arr = self._camsFor(floor);
        if (arr[ci] && confirm(self._t("Delete this camera?"))) { arr.splice(ci, 1); redraw(); self._toast("Camera removed", "ok"); }
      });
    });

    // Device pins — drag to move (saved with the plan); a tap with no drag opens
    // the entity's controls; right-click removes it.
    svgEl.querySelectorAll(".fp-ent").forEach(g => {
      g.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const ei = parseInt(g.getAttribute("data-ent-idx"));
        const ent = (self._entsFor(floor) || [])[ei];
        if (!ent) return;
        const pt = svgPoint(e);
        dragging = { entIdx: ei, startX: pt.x, startY: pt.y, origX: ent.x, origY: ent.y, entity: true, moved: false, entId: g.getAttribute("data-ent-id") };
      });
      g.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        const ei = parseInt(g.getAttribute("data-ent-idx"));
        const arr = self._entsFor(floor);
        if (arr[ei] && confirm(self._t("Remove this device from the plan?"))) { arr.splice(ei, 1); redraw(); self._toast("Device removed", "ok"); }
      });
    });

    // Opening markers — drag snaps onto the nearest wall edge of any room
    // (incl. detached buildings); right-click removes the opening.
    svgEl.querySelectorAll(".fp-op").forEach(g => {
      g.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        const oi = parseInt(g.getAttribute("data-op-i"));
        if (!(self._elemsFor(floor) || [])[oi]) return;
        dragging = { opening: oi, snap: null };
      });
      g.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        const oi = parseInt(g.getAttribute("data-op-i"));
        const arr = self._elemsFor(floor);
        if (arr[oi] && confirm(self._t("Delete this opening?"))) { arr.splice(oi, 1); redraw(); self._toast("Opening removed", "ok"); }
      });
    });

    // Grundriss r4: imported-plan image — drag to move, corner handle to resize.
    // Committed on mouseup via _saveBgTransform (plan-unit rectangle).
    const _bgImg = svgEl.querySelector(".fp-bg-img");
    if (_bgImg) _bgImg.addEventListener("mousedown", (e) => {
      if (!_editMode()) return;   // r4
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      const pt = svgPoint(e);
      dragging = { bgMove: true, startX: pt.x, startY: pt.y, origX: parseFloat(_bgImg.getAttribute('x')) || 0, origY: parseFloat(_bgImg.getAttribute('y')) || 0, rot: self._bgTransform(floor).rot || 0 };
    });
    const _bgHandle = svgEl.querySelector(".fp-bg-handle");
    if (_bgHandle) _bgHandle.addEventListener("mousedown", (e) => {
      if (!_editMode()) return;   // r4
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      const pt = svgPoint(e);
      dragging = { bgResize: true, startX: pt.x, startY: pt.y, origX: parseFloat(_bgImg.getAttribute('x')) || 0, origY: parseFloat(_bgImg.getAttribute('y')) || 0, origW: parseFloat(_bgImg.getAttribute('width')) || 0, origH: parseFloat(_bgImg.getAttribute('height')) || 0, rot: self._bgTransform(floor).rot || 0 };
    });

    // Resize handles
    svgEl.querySelectorAll(".fp-resize-handle").forEach(handle => {
      handle.addEventListener("mousedown", (e) => {
        if (!_editMode()) return;   // r4
        if (e.button !== 0) return;
        e.preventDefault();
        e.stopPropagation();
        const idx = parseInt(handle.getAttribute("data-idx"));
        const rm = rooms[idx];
        if (!rm) return;
        const pt = svgPoint(e);
        dragging = { idx, startX: pt.x, startY: pt.y, origW: rm.w, origH: rm.h, resize: true };
        updateInfo(rm);
      });
    });

    svgEl.addEventListener("mousemove", (e) => {
      if (dragging && dragging.satShift) {
        // Live preview: shift the origin, redraw the tiles from _liveData.
        const pt = svgPoint(e);
        if (self._liveData && self._liveData.config) {
          const cur = (typeof self._liveData.config.floor_plan_sat === 'string') ? JSON.parse(self._liveData.config.floor_plan_sat || '{}') : Object.assign({}, self._liveData.config.floor_plan_sat);
          cur.ox = dragging.origOx + (pt.x - dragging.startX);
          cur.oy = dragging.origOy + (pt.y - dragging.startY);
          self._liveData.config.floor_plan_sat = cur;
        }
        self._satTileKeyCache = null;
        self._refreshSatTiles(svgEl);
        return;
      }
      if (dragging && (dragging.bgMove || dragging.bgResize)) {
        const pt = svgPoint(e);
        const img = svgEl.querySelector('.fp-bg-img'), hd = svgEl.querySelector('.fp-bg-handle');
        const grp = img && img.parentNode && img.parentNode.tagName && img.parentNode.tagName.toLowerCase() === 'g' ? img.parentNode : null;
        const rot = dragging.rot || 0;
        if (dragging.bgMove && img) {
          const nx = Math.round(dragging.origX + (pt.x - dragging.startX));
          const ny = Math.round(dragging.origY + (pt.y - dragging.startY));
          const w = parseFloat(img.getAttribute('width')) || 0;
          const h = parseFloat(img.getAttribute('height')) || 0;
          img.setAttribute('x', nx); img.setAttribute('y', ny);
          if (hd) { hd.setAttribute('x', nx + w - 6); hd.setAttribute('y', ny + h - 6); }
          if (grp) grp.setAttribute('transform', 'rotate(' + rot + ' ' + (nx + w / 2) + ' ' + (ny + h / 2) + ')');
        } else if (dragging.bgResize && img) {
          const dx = pt.x - dragging.startX, dy = pt.y - dragging.startY;
          const rad = -rot * Math.PI / 180;
          const ldx = dx * Math.cos(rad) - dy * Math.sin(rad);
          const ldy = dx * Math.sin(rad) + dy * Math.cos(rad);
          const nw = Math.max(20, Math.round(dragging.origW + ldx));
          const nh = Math.max(20, Math.round(dragging.origH + ldy));
          const dw = nw - dragging.origW, dh = nh - dragging.origH;
          const t = rot * Math.PI / 180;
          const nx = Math.round(dragging.origX + (dw * Math.cos(t) - dh * Math.sin(t) - dw) / 2);
          const ny = Math.round(dragging.origY + (dw * Math.sin(t) + dh * Math.cos(t) - dh) / 2);
          img.setAttribute('x', nx); img.setAttribute('y', ny);
          img.setAttribute('width', nw); img.setAttribute('height', nh);
          if (hd) { hd.setAttribute('x', nx + nw - 6); hd.setAttribute('y', ny + nh - 6); }
          if (grp) grp.setAttribute('transform', 'rotate(' + rot + ' ' + (nx + nw / 2) + ' ' + (ny + nh / 2) + ')');
        }
        return;
      }
      if (panning) {
        const rect = svgEl.getBoundingClientRect();
        const sx = panning.w / rect.width, sy = panning.h / rect.height;
        self._editVB = { x: panning.vbX - (e.clientX - panning.sx) * sx, y: panning.vbY - (e.clientY - panning.sy) * sy, w: panning.w, h: panning.h };
        self._applyEditVB(svgEl);
        return;
      }
      if (!dragging) return;
      const pt = svgPoint(e);
      if (dragging.zoneVtx) {
        const rm = rooms[dragging.zi]; if (!rm || !rm.points) return;
        const p = rm.points[dragging.vi]; if (!p) return;
        p[0] = Math.round(dragging.origX + (pt.x - dragging.startX));
        p[1] = Math.round(dragging.origY + (pt.y - dragging.startY));
        const _oc = _edgeCoords(dragging.zi);
        const _sx = _snapAxis([p[0]], _oc.xs), _sy = _snapAxis([p[1]], _oc.ys);
        if (_sx) p[0] += _sx.d;
        if (_sy) p[1] += _sy.d;
        _snapGuide(_sx ? _sx.pos : null, _sy ? _sy.pos : null);
        const g = svgEl.querySelector('.fp-zone[data-zone-idx="' + dragging.zi + '"]');
        if (g) {
          const path = g.querySelector('.fp-zone-path'); if (path) path.setAttribute('d', self._propPathD(rm.points));
          const dot = g.querySelector('.fp-zone-vtx[data-vtx="' + dragging.vi + '"]'); if (dot) { dot.setAttribute('cx', p[0]); dot.setAttribute('cy', p[1]); }
          let _bx0 = 1e9, _by0 = 1e9, _bx1 = -1e9, _by1 = -1e9;
          rm.points.forEach(q => { _bx0 = Math.min(_bx0, q[0]); _by0 = Math.min(_by0, q[1]); _bx1 = Math.max(_bx1, q[0]); _by1 = Math.max(_by1, q[1]); });
          _showLiveDims(g, (_bx0 + _bx1) / 2, _by0 - 4, self._fpToReal(_bx1 - _bx0) + ' × ' + self._fpToReal(_by1 - _by0) + ' ' + self._fpUnitLabel());
        }
        return;
      }
      if (dragging.zoneBody) {
        dragging.ddx = Math.round(pt.x - dragging.startX); dragging.ddy = Math.round(pt.y - dragging.startY);
        const _zr = rooms[dragging.zi];
        if (_zr && _zr.points) {
          let _bx0 = 1e9, _by0 = 1e9, _bx1 = -1e9, _by1 = -1e9;
          _zr.points.forEach(p => { _bx0 = Math.min(_bx0, p[0]); _by0 = Math.min(_by0, p[1]); _bx1 = Math.max(_bx1, p[0]); _by1 = Math.max(_by1, p[1]); });
          const _oc = _edgeCoords(dragging.zi);
          const _sx = _snapAxis([_bx0 + dragging.ddx, _bx1 + dragging.ddx], _oc.xs);
          const _sy = _snapAxis([_by0 + dragging.ddy, _by1 + dragging.ddy], _oc.ys);
          if (_sx) dragging.ddx += _sx.d;
          if (_sy) dragging.ddy += _sy.d;
          _snapGuide(_sx ? _sx.pos : null, _sy ? _sy.pos : null);
        }
        const g = svgEl.querySelector('.fp-zone[data-zone-idx="' + dragging.zi + '"]');
        if (g) g.setAttribute('transform', 'translate(' + dragging.ddx + ',' + dragging.ddy + ')');
        return;
      }
      if (dragging.property) {
        const p = (self._propertyPts() || [])[dragging.propVtx];
        if (!p) return;
        p[0] = Math.round(dragging.origX + (pt.x - dragging.startX));
        p[1] = Math.round(dragging.origY + (pt.y - dragging.startY));
        const dot = svgEl.querySelector('.fp-prop-vtx[data-prop-vtx="' + dragging.propVtx + '"]');
        if (dot) { dot.setAttribute('cx', p[0]); dot.setAttribute('cy', p[1]); }
        const path = svgEl.querySelector('.fp-prop-path');
        if (path) path.setAttribute('d', self._propPathD(self._propertyPts()));
        return;
      }
      if (dragging.camera) {
        const cam = (self._camsFor(floor) || [])[dragging.camIdx];
        if (!cam) return;
        cam.x = Math.round(dragging.origX + (pt.x - dragging.startX));
        cam.y = Math.round(dragging.origY + (pt.y - dragging.startY));
        const gc = svgEl.querySelector('.fp-cam[data-cam-idx="' + dragging.camIdx + '"]');
        if (gc) {
          const dot = gc.querySelector('.fp-cam-dot'); if (dot) { dot.setAttribute('cx', cam.x); dot.setAttribute('cy', cam.y); }
          const cone = gc.querySelector('.fp-cam-cone'); if (cone) cone.setAttribute('d', self._clippedCone(cam, dragging.geo));
          const tx = gc.querySelector('text'); if (tx) { tx.setAttribute('x', cam.x); tx.setAttribute('y', cam.y - 5); }
        }
        return;
      }
      if (dragging.entity) {
        const ent = (self._entsFor(floor) || [])[dragging.entIdx];
        if (!ent) return;
        const nx = Math.round(dragging.origX + (pt.x - dragging.startX));
        const ny = Math.round(dragging.origY + (pt.y - dragging.startY));
        if (Math.abs(nx - dragging.origX) > 1 || Math.abs(ny - dragging.origY) > 1) dragging.moved = true;
        ent.x = nx; ent.y = ny;
        const ge = svgEl.querySelector('.fp-ent[data-ent-idx="' + dragging.entIdx + '"]');
        if (ge) {
          const dot = ge.querySelector('.fp-ent-dot'); if (dot) { dot.setAttribute('cx', nx); dot.setAttribute('cy', ny); }
          const nm = ge.querySelector('.fp-ent-nm'); if (nm) { nm.setAttribute('x', nx); nm.setAttribute('y', ny - 4); }
          const vl = ge.querySelector('.fp-ent-val'); if (vl) { vl.setAttribute('x', nx); vl.setAttribute('y', ny + 6.5); }
        }
        return;
      }
      if (dragging.opening != null) {
        const s = self._snapToWall(floor, pt.x, pt.y);
        if (s) {
          dragging.snap = s;
          const g = svgEl.querySelector('.fp-op[data-op-i="' + dragging.opening + '"]');
          if (g) g.setAttribute('transform', 'translate(' + s.x.toFixed(1) + ' ' + s.y.toFixed(1) + ') rotate(' + s.deg.toFixed(1) + ')');
        }
        return;
      }
      const rm = rooms[dragging.idx];
      if (!rm) return;
      // r4: drag threshold — below ~3 plan units this is a click (select only),
      // not a move, so a misclick never nudges a room.
      if (!dragging._thr && Math.hypot(pt.x - dragging.startX, pt.y - dragging.startY) < 3) return;
      dragging._thr = true;

      const _oc = _edgeCoords(dragging.idx);
      let _gx = null, _gy = null;
      if (dragging.resize) {
        rm.w = Math.max(15, Math.round(dragging.origW + (pt.x - dragging.startX)));
        rm.h = Math.max(10, Math.round(dragging.origH + (pt.y - dragging.startY)));
        const _sx = _snapAxis([rm.x + rm.w], _oc.xs); if (_sx) { rm.w += _sx.d; _gx = _sx.pos; }
        const _sy = _snapAxis([rm.y + rm.h], _oc.ys); if (_sy) { rm.h += _sy.d; _gy = _sy.pos; }
      } else {
        // No positive clamp — objects place anywhere in the field, including left of
        // the garage (x<0) and in front of the home (y<0). (v7.94.0)
        rm.x = Math.round(dragging.origX + (pt.x - dragging.startX));
        rm.y = Math.round(dragging.origY + (pt.y - dragging.startY));
        // ...but pull flush to a neighbour's edge so rooms read as one building.
        const _sx = _snapAxis([rm.x, rm.x + rm.w], _oc.xs); if (_sx) { rm.x += _sx.d; _gx = _sx.pos; }
        const _sy = _snapAxis([rm.y, rm.y + rm.h], _oc.ys); if (_sy) { rm.y += _sy.d; _gy = _sy.pos; }
      }
      _snapGuide(_gx, _gy);
      updateInfo(rm);

      // Live update SVG elements
      const g = svgEl.querySelector('.fp-drag-room[data-idx="' + dragging.idx + '"]');
      if (g) {
        const r = g.querySelector(".fp-drag-rect");
        if (r) { r.setAttribute("x", rm.x); r.setAttribute("y", rm.y); r.setAttribute("width", rm.w); r.setAttribute("height", rm.h); }
        const t = g.querySelector("text");
        if (t) { t.setAttribute("x", rm.x + rm.w/2); t.setAttribute("y", rm.y + rm.h/2 + 2); }
        const rh = g.querySelector(".fp-resize-handle");
        if (rh) { rh.setAttribute("x", rm.x + rm.w - 8); rh.setAttribute("y", rm.y + rm.h - 8); }
        _showLiveDims(g, rm.x + rm.w / 2, rm.y - 4, self._fpToReal(rm.w) + ' × ' + self._fpToReal(rm.h) + ' ' + self._fpUnitLabel());
      }
    });

    const endDrag = () => {
      if (panning) { panning = null; return; }
      if (!dragging) return;
      if (dragging.satShift) {
        // Persist the shifted origin (the live preview already moved it).
        try {
          const s = self._satSettings();
          self._saveSatSettings(s).then(() => self._rerenderFloorEditor()).catch(() => {});
        } catch (_) {}
        dragging = null;
        return;
      }
      if (dragging.bgMove || dragging.bgResize) {
        const img = svgEl.querySelector('.fp-bg-img');
        if (img) {
          const t = { x: parseFloat(img.getAttribute('x')) || 0, y: parseFloat(img.getAttribute('y')) || 0, w: parseFloat(img.getAttribute('width')) || 0, h: parseFloat(img.getAttribute('height')) || 0, rot: self._bgTransform(floor).rot || 0 };
          self.shadowRoot.querySelectorAll('.fp-bg-coord').forEach(el => { const k = el.getAttribute('data-bg'); if (k in t) el.value = t[k]; });
          self._saveBgTransform(floor, t).catch(() => {});
        }
        dragging = null;
        return;
      }
      if (dragging.zoneBody) {
        const rm = rooms[dragging.zi];
        if (rm && rm.points && (dragging.ddx || dragging.ddy)) rm.points.forEach(p => { p[0] += dragging.ddx; p[1] += dragging.ddy; });
      }
      if ((dragging.zoneVtx || dragging.zoneBody) && rooms[dragging.zi]) self._syncRoomBBox(rooms[dragging.zi]);
      // A device pin clicked without dragging → open its HA more-info controls.
      if (dragging.entity && !dragging.moved && dragging.entId) {
        self.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId: dragging.entId }, bubbles: true, composed: true }));
      }
      // Commit an opening drag: anchor it to the room whose edge it snapped to.
      if (dragging.opening != null) {
        const el = (self._elemsFor(floor) || [])[dragging.opening], s = dragging.snap;
        if (el && s) {
          const rr = rooms[s.zi];
          if (rr) {
            el.room = rr.name;
            el.edge = s.edge;
            el.pos = Math.round(s.t * 100) / 100;
            el.wall = self._wallFromNormal(s.nx, s.ny);
          }
        }
      }
      const heavy = dragging.camera || dragging.property || dragging.zoneVtx || dragging.zoneBody || dragging.opening != null;
      dragging = null;
      const _sg = svgEl.querySelector('.fp-snap-g'); if (_sg) _sg.remove();
      svgEl.querySelectorAll('.fp-live-dims').forEach(t => t.remove());
      if (heavy) self._rerenderFloorEditor(); else redraw();
    };
    svgEl.addEventListener("mouseup", endDrag);
    svgEl.addEventListener("mouseleave", endDrag);
    // Restore the selected-room info bar after a heavy re-render (endDrag
    // rebuilds the editor DOM for zone drags, which used to wipe it).
    if (self._fpSelIdx != null && rooms[self._fpSelIdx]) updateInfo(rooms[self._fpSelIdx]);
    // Zoom (wheel, cursor-centered) + pan (middle-drag, or left-drag on empty space)
    svgEl.addEventListener("wheel", (e) => {
      if (self._viewLock && self._viewLock.editor) return;   // #717: locked 2D view — let the page scroll
      e.preventDefault();
      const v = self._editVB || vbFromAttr();
      const p = svgPoint(e);
      const f = e.deltaY < 0 ? 0.85 : 1.18;
      const nw = Math.max(60, Math.min(8000, v.w * f)), nh = Math.max(42, Math.min(8000, v.h * f));
      const fx = nw / v.w, fy = nh / v.h;
      self._editVB = { x: p.x - (p.x - v.x) * fx, y: p.y - (p.y - v.y) * fy, w: nw, h: nh };
      self._applyEditVB(svgEl);
    }, { passive: false });
    // Two-point calibration (capture phase): while calibrating, every click
    // is a control point, never a drag. Plan points (steps 0/2) are exact;
    // image clicks (steps 1/3) are inverted through the CURRENT transform —
    // the image was rendered with it, so its inverse recovers the true geo
    // of the clicked feature no matter how rough the current alignment is.
    svgEl.addEventListener("mousedown", (e) => {
      if (!self._satCalib || e.button !== 0) return;
      const s = self._satSettings();
      if (!s.enabled || !Number.isFinite(s.lat) || !Number.isFinite(s.lon)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const pt = svgPoint(e);
      const org = self._satOrigin(self._editorFloor || '1f');
      const c = self._satCalib;
      if (c.step === 0) { c.pA = { x: pt.x, y: pt.y }; c.step = 1; }
      else if (c.step === 1) { c.gA = self._satPlanToLatLon(pt.x - org.x, pt.y - org.y, s); c.step = 2; }
      else if (c.step === 2) { c.pB = { x: pt.x, y: pt.y }; c.step = 3; }
      else if (c.step === 3) { c.gB = self._satPlanToLatLon(pt.x - org.x, pt.y - org.y, s); c.step = 4; }
      self._rerenderFloorEditor();
    }, true);
    // Satellite shift mode (capture phase): the satellite map is the movable
    // layer — the house drawing stays the fixed anchor, like the imported
    // background. This fires BEFORE the room/camera/zone drag handlers on
    // the elements themselves, so every left-drag shifts the satellite
    // (origin) instead of moving plan objects or panning.
    svgEl.addEventListener("mousedown", (e) => {
      if (!self._satShiftMode || !self._satSettings().enabled || e.button !== 0) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const pt = svgPoint(e);
      const org = self._satOrigin(self._editorFloor || '1f');
      dragging = { satShift: true, startX: pt.x, startY: pt.y, origOx: org.x, origOy: org.y };
    }, true);
    svgEl.addEventListener("mousedown", (e) => {
      if (self._viewLock && self._viewLock.editor) return;   // #717: locked 2D view ignores pan
      if (dragging) return;   // an object drag started first (its handler ran)
      const mid = e.button === 1;
      const _isObj = e.target.closest && e.target.closest('.fp-drag-room, .fp-cam, .fp-zone, .fp-prop-vtx, .fp-prop-mid, .fp-zone-vtx, .fp-zone-mid, .fp-zone-path, .fp-resize-handle, .fp-op, .fp-ent, .fp-bg-img, .fp-bg-handle');
      // r4: Pan mode / object lock → every left-drag pans, even on top of an
      // object. A plain click on a room/zone still selects it (info bar).
      if (!_editMode() && e.button === 0) {
        const rg = e.target.closest && e.target.closest('.fp-drag-room');
        if (rg) { const rm = rooms[parseInt(rg.getAttribute('data-idx'))]; if (rm) updateInfo(rm); }
        const zg = e.target.closest && e.target.closest('.fp-zone-path');
        if (zg) { const rm = rooms[parseInt(zg.getAttribute('data-zone-idx'))]; if (rm) updateInfo(rm); }
      }
      const bg = e.button === 0 && (!_editMode() || !_isObj);
      if (!mid && !bg) return;
      e.preventDefault();
      const v = self._editVB || vbFromAttr();
      self._editVB = { x: v.x, y: v.y, w: v.w, h: v.h };
      panning = { sx: e.clientX, sy: e.clientY, vbX: v.x, vbY: v.y, w: v.w, h: v.h };
    });
  }

  // ─── Styles (ported from HTML mockup; pared for panel) ──────────────────

  // ─── Camera Watch: live, selectable, event auto-focus ──────────────────
  _setupCameras() {
    const d = this._liveData;
    const cams = ((d && d.config && d.config.cameras) || []).filter(c => c.enabled !== false);
    this._cams = Array.isArray(cams) ? cams : [];
    if (!this._activeCam && this._cams.length) {
      // Persist the chosen camera across tab navigation / panel re-creation
      // (#231): restore the stored pick if it's still an enabled camera,
      // otherwise fall back to the first.
      let stored = null;
      try { stored = window.localStorage.getItem("jarvis_active_cam"); } catch (_) {}
      const remembered = stored && this._cams.some(c => c.entity_id === stored);
      this._activeCam = remembered ? stored : this._cams[0].entity_id;
      this._manualCam = this._activeCam;
    }
    // Restore remembered HD/SD stream picks (per-browser; 9.221.0). Safe to fail.
    try {
      const store = JSON.parse(window.localStorage.getItem("jarvis_cam_streams") || "{}");
      if (store && typeof store === "object") this._camStreamPick = store;
    } catch (_) {}
    this._lastCamKey = "";  // a full render replaced the feed node — force re-attach
    this._renderCamSelector();
    this._renderCamQuality();
    this._renderCameraFeed();
  }

  _renderCamSelector() {
    const sel = this.shadowRoot?.getElementById("cam-sel");
    if (!sel) return;
    if (!this._cams.length) { sel.innerHTML = '<span class="camchip">— no cameras —</span>'; return; }
    sel.innerHTML = this._cams.map(c => {
      const on = c.entity_id === this._activeCam;
      const evt = this._camFocus && this._camFocus.entity === c.entity_id;
      const short = (c.name || c.entity_id).replace(/^camera\./, "").toUpperCase().slice(0, 18);
      return `<span class="camchip ${on ? 'on' : ''} ${evt ? 'evt' : ''}" data-cam="${this._esc(c.entity_id)}">${this._esc(short)}</span>`;
    }).join("");
    sel.querySelectorAll(".camchip[data-cam]").forEach(chip =>
      chip.addEventListener("click", () => this._selectCam(chip.getAttribute("data-cam"))));
  }

  // HD/SD stream selector (9.221.0): a chip row for the active camera's
  // declared streams. Shown only when a camera offers ≥2 — a single stream (or
  // none) needs no switch, so the row collapses. The active chip reflects the
  // current _camSource; clicking swaps it live.
  _renderCamQuality() {
    const row = this.shadowRoot?.getElementById("cam-quality");
    if (!row) return;
    const entity = this._activeCam;
    const streams = entity ? this._camStreamsFor(entity) : [];
    if (!entity || streams.length < 2) { row.innerHTML = ""; return; }
    const cur = this._camSource(entity);
    row.innerHTML = streams.map(s =>
      `<span class="qualchip ${s.src === cur ? 'on' : ''}" data-src="${this._esc(s.src)}" title="${this._esc(s.src)}">${this._esc(String(s.label).toUpperCase().slice(0, 10))}</span>`
    ).join("");
    row.querySelectorAll(".qualchip[data-src]").forEach(chip =>
      chip.addEventListener("click", () => this._selectStream(entity, chip.getAttribute("data-src"))));
  }

  // Pick a stream (quality) for a camera. Per-browser preference, remembered
  // across tab navigation / panel re-creation like the active-camera pick;
  // safe to fail. Re-attaches the feed to the chosen source at once.
  _selectStream(entity, src) {
    if (!entity || !src) return;
    const streams = this._camStreamsFor(entity);
    if (!streams.some(s => s.src === src)) return;   // ignore stale/unknown
    this._camStreamPick[entity] = src;
    try {
      const store = JSON.parse(window.localStorage.getItem("jarvis_cam_streams") || "{}");
      store[entity] = src;
      window.localStorage.setItem("jarvis_cam_streams", JSON.stringify(store));
    } catch (_) {}
    this._renderCamQuality();
    this._renderCameraFeed();
  }

  _camToken(entity) {
    const st = this._hass && this._hass.states && this._hass.states[entity];
    return st && st.attributes ? st.attributes.access_token : null;
  }

  // Configured selectable streams for a camera (HD/SD selector, 9.221.0):
  // [{label, src}, …] from config.camera_streams, or [] when none. Malformed
  // entries are dropped so the UI never renders a broken chip.
  _camStreamsFor(entity) {
    const map = (this._liveData && this._liveData.config && this._liveData.config.camera_streams) || {};
    const list = map[entity];
    if (!Array.isArray(list)) return [];
    return list.filter(s => s && typeof s === "object" && s.src)
               .map(s => ({ label: String(s.label || String(s.src).split(".").pop()), src: String(s.src) }));
  }

  _camSource(entity) {
    // Mirrors server-side resolve_camera_source: camera_overrides maps a
    // camera to its frame source (e.g. a go2rtc/Frigate restream of a Nest
    // cam). Chip identity stays the original; pixels come from the source.
    // HD/SD selector (9.221.0): when a camera declares selectable streams, the
    // viewer's live pick (or the first/HD entry) wins — a pure viewer-side
    // preference. A camera with no camera_streams behaves exactly as before.
    const streams = this._camStreamsFor(entity);
    if (streams.length) {
      const pick = this._camStreamPick && this._camStreamPick[entity];
      if (pick && streams.some(s => s.src === pick)) return pick;
      return streams[0].src;
    }
    const ov = (this._liveData && this._liveData.config && this._liveData.config.camera_overrides) || {};
    return ov[entity] || entity;
  }

  _camName(entity) {
    // JARVIS-only display name (v7.94.0): camera_names map → picker name →
    // entity tail. Mirrors server-side camera.display_name.
    const cfg = (this._liveData && this._liveData.config) || {};
    const custom = (cfg.camera_names || {})[entity];
    if (typeof custom === "string" && custom.trim()) return custom.trim();
    const cam = (this._cams || []).find(c => c.entity_id === entity);
    return (cam && cam.name) || entity.split(".").pop();
  }

  _renderCameraFeed() {
    const feed = this.shadowRoot?.getElementById("cam-feed");
    if (!feed) return;
    const entity = this._activeCam;
    const stateEl = this.shadowRoot.getElementById("cam-state");
    const tagEl = this.shadowRoot.getElementById("cam-tag");
    const stripEl = this.shadowRoot.getElementById("cam-strip");

    if (!entity) {
      feed.querySelector("img")?.remove();
      if (!feed.querySelector(".cam-none")) {
        const n = document.createElement("div"); n.className = "cam-none"; n.textContent = "NO CAMERA SELECTED"; feed.prepend(n);
      }
      if (stripEl) stripEl.innerHTML = "";
      return;
    }
    const cam = this._cams.find(c => c.entity_id === entity);
    if (tagEl) tagEl.textContent = "◱ " + entity;

    // event-focus banner
    let foc = feed.querySelector(".cam-focus");
    if (this._camFocus && this._camFocus.entity === entity) {
      if (!foc) { foc = document.createElement("div"); foc.className = "cam-focus"; feed.appendChild(foc); }
      const cf = this._camFocus.conf != null ? ` ${this._camFocus.conf}%` : "";
      foc.innerHTML = `<i></i>EVENT · ${this._esc((this._camFocus.label || "").toUpperCase())}${cf}`;
      if (stateEl) { stateEl.textContent = "◉ EVENT"; stateEl.style.color = "var(--red)"; }
    } else {
      foc?.remove();
      if (stateEl) { stateEl.textContent = "◉ LIVE"; stateEl.style.color = "var(--green)"; }
    }

    // live MJPEG via HA's camera proxy; only (re)attach when entity, source,
    // or token changes. src = the frame source (override-aware, v7.94.0).
    const src = this._camSource(entity);
    const tok = this._camToken(src);
    const key = entity + "|" + src + "|" + (tok || "");
    if (key !== this._lastCamKey) {
      this._lastCamKey = key;
      this._camMode = "stream";
      if (this._camWsTimer) { clearInterval(this._camWsTimer); this._camWsTimer = null; }
      feed.querySelector(".cam-none")?.remove();
      let img = feed.querySelector("img");
      if (!img) {
        img = document.createElement("img");
        feed.prepend(img);
        // Escalating fallback chain (v7.94.0): MJPEG stream → proxy stills →
        // JARVIS backend snapshot. WebRTC-only Nest cams fail BOTH proxy
        // tiers (no MJPEG; no stills while idle), which used to leave the
        // tile blank in an error loop.
        img.addEventListener("error", () => {
          if (this._camMode === "stream") this._camFallback(entity);
          else if (this._camMode === "still") this._camJarvisFallback(entity);
        });
        // v7.94.0: a decoded frame proves the tier works only if it isn't
        // BLACK — Nest MJPEG happily decodes an all-black stream.
        img.addEventListener("load", () => {
          if (img.naturalWidth > 0 && this._camWatchdog) {
            const luma = this._frameLuma(img);
            if (luma === null || luma > 10) {
              clearTimeout(this._camWatchdog); this._camWatchdog = null;
            }
          }
        });
      }
      img.src = tok
        ? `/api/camera_proxy_stream/${src}?token=${encodeURIComponent(tok)}`
        : `/api/camera_proxy_stream/${src}`;
      // A camera that already escalated to the JARVIS tier will fail both
      // proxy tiers again — skip the blank-flash and go straight there.
      if (this._camModeByEntity[entity] === "jarvis") {
        this._camJarvisFallback(entity);
      } else {
        // v7.94.0: no-frame watchdog. Nest WebRTC proxies typically HANG
        // (HTTP 200, zero frames) instead of erroring, so the error-driven
        // chain never fired. No decoded pixels within the window ⇒ escalate.
        this._armCamWatchdog(entity, img, "stream", 6000);
      }
    }
    if (stripEl && this._camMode !== "jarvis") {
      const tgt = this._camFocus && this._camFocus.entity === entity && this._camFocus.conf != null
        ? `${(this._camFocus.label || 'OBJECT').toUpperCase()} [${this._camFocus.conf}%]` : "STREAMING";
      const srcLbl = src !== entity
        ? `${this._esc(this._camName(entity))} → <b>${this._esc(src.split(".").pop())}</b>`
        : `<b>${this._esc(this._camName(entity))}</b>`;
      stripEl.innerHTML = `<span>SRC ${srcLbl}</span><span>MJPEG</span><span>TARGET <b>${this._esc(tgt)}</b></span>`;
    }
  }

  _renderCameraSettings(d) {
    const cams = (d.config && d.config.cameras) || [];
    if (!cams.length) return `<div class="mem-empty">No camera entities in Home Assistant.</div>`;
    const names = (d.config && d.config.camera_names) || {};
    const overrides = (d.config && d.config.camera_overrides) || {};
    const nOn = cams.filter(c => c.enabled !== false).length;
    const head = `<div class="camset-head">
      <span id="camset-count">${nOn} of ${cams.length} cameras in use</span>
      <span class="camset-bulk">
        <button class="cam-diag-btn" id="cam-enable-all">Enable all</button>
        <button class="cam-diag-btn" id="cam-disable-all">Disable all</button>
      </span>
    </div>`;
    // HD/SD stream selector config (9.221.0): a camera → [{label,src}] map that
    // gives the live camera tile a quality switch. First entry is the default
    // (HD); saved via the generic cfg-field JSON handler. Blank = no selector.
    const streams = (d.config && d.config.camera_streams && typeof d.config.camera_streams === "object")
      ? d.config.camera_streams : {};
    const streamsEditor = `<div class="cfg-row camset-streams">
      <label>HD/SD stream sources <span class="mode-bind-sub">pick a camera → add quality rows (label + source camera); first row is the default (HD)</span></label>
      ${this._renderStreamsMap('camera_streams', streams)}
    </div>`;
    return head + streamsEditor + cams.map(c => {
      const enabled = c.enabled !== false;
      const custom = names[c.entity_id] || "";
      const mode = c.location_mode || "auto";
      const resolved = c.outdoor ? "outdoor" : "indoor";
      const chip = (m, label) =>
        `<button class="cam-diag-btn cam-loc-chip ${mode === m ? 'active' : ''}" data-loc="${m}" data-cam="${this._esc(c.entity_id)}">${label}</button>`;
      const ov = overrides[c.entity_id];
      return `<div class="camset-row ${enabled ? '' : 'cam-off'}" data-cam="${this._esc(c.entity_id)}">
        <div class="camset-id">
          <button class="cam-enable-toggle ${enabled ? 'on' : 'off'}" data-cam="${this._esc(c.entity_id)}" title="${enabled ? 'In use \u2014 click to disable' : 'Disabled \u2014 click to enable'}">${enabled ? 'ON' : 'OFF'}</button>
          <span class="camset-ent">${this._esc(c.entity_id)}${ov ? ` <span class="camset-ov">\u2192 ${this._esc(ov)}</span>` : ''}</span>
        </div>
        <div class="camset-controls">
          <input class="log-search camset-name" type="text" data-cam="${this._esc(c.entity_id)}"
                 value="${this._esc(custom)}" placeholder="${this._esc(c.raw_name || c.entity_id)}" autocomplete="off" />
          <div class="camset-chips">
            ${chip("auto", `AUTO (${resolved})`)}
            ${chip("indoor", "⌂ INDOOR")}
            ${chip("outdoor", "▲ OUTDOOR")}
          </div>
        </div>
      </div>`;
    }).join("");
  }

  // ── Wellbeing Context (v7.94.0) ──
  async _fetchBio() {
    if (!this._hass) return;
    try {
      this._bio = await this._hass.callWS({ type: "jarvis/biometrics", action: "status" });
    } catch (_) {
      this._bio = { error: true };
    }
    this._renderBio();
  }

  _renderBio() {
    const body = this.shadowRoot?.getElementById("bio-body");
    const statusEl = this.shadowRoot?.getElementById("bio-status");
    const btn = this.shadowRoot?.getElementById("bio-toggle");
    if (!body) return;
    const b = this._bio || {};
    if (b.error) {
      body.innerHTML = `<div class="mmwave-empty">Couldn't load — restart Home Assistant after updating.</div>`;
      if (statusEl) statusEl.textContent = "—";
      return;
    }
    if (statusEl) statusEl.innerHTML = b.enabled
      ? `<span class="diag-ok">ON · ${b.found || 0} sensor${b.found === 1 ? "" : "s"}</span>`
      : `<span class="diag-off">OFF</span>`;
    if (btn) btn.textContent = b.enabled ? "✕ DISABLE" : "◉ ENABLE";
    const ents = b.entities || [];
    if (!b.enabled) {
      body.innerHTML = `<div class="mmwave-empty">Off — enable to let JARVIS use wearable context. Health readings are never diagnosed or alarmed on.</div>`;
      return;
    }
    if (!ents.length) {
      body.innerHTML = `<div class="mmwave-empty">No wearable entities found. Connect a wearable integration (Withings, Google Fit, Oura, etc.) to Home Assistant.</div>`;
      return;
    }
    body.innerHTML = `<div class="bio-list">` + ents.map(e =>
      `<div class="bio-row"><span class="bio-kind">${this._esc((e.kind || "").replace(/_/g, " "))}</span><span class="bio-val">${this._esc(e.value)}${e.unit ? " " + this._esc(e.unit) : ""}</span></div>`
    ).join("") + `</div>`;
  }

  _wireBio() {
    this._fetchBio();
    const btn = this.shadowRoot?.getElementById("bio-toggle");
    btn?.addEventListener("click", async () => {
      if (!this._hass) return;
      const enabling = !(this._bio && this._bio.enabled);
      btn.disabled = true;
      try {
        await this._hass.callWS({ type: "jarvis/biometrics", action: enabling ? "enable" : "disable" });
        this._toast(enabling ? "✓ wellbeing context on" : "✓ wellbeing context off", "ok");
        await this._fetchBio();
      } catch (err) {
        this._toast(`✗ ${err?.message || err}`, "err");
      } finally {
        btn.disabled = false;
      }
    });
  }

  // ── Energy Management (v7.94.0) ──
  async _fetchEnergy() {
    if (!this._hass) return;
    try {
      this._energy = await this._hass.callWS({ type: "jarvis/energy", action: "status" });
    } catch (_) {
      this._energy = { error: true };
    }
    this._renderEnergy();
  }

  _renderEnergy() {
    const body = this.shadowRoot?.getElementById("energy-body");
    const drawEl = this.shadowRoot?.getElementById("energy-draw");
    const agencyBox = this.shadowRoot?.getElementById("energy-agency");
    if (!body) return;
    const e = this._energy || {};
    if (e.error) {
      body.innerHTML = `<div class="mmwave-empty">Couldn't load energy data — restart Home Assistant after updating.</div>`;
      if (drawEl) drawEl.textContent = "—";
      return;
    }
    if (drawEl) {
      if (e.kw == null) { drawEl.innerHTML = `<span class="diag-off">NO METER</span>`; }
      else {
        const cls = e.over_peak ? "diag-warn" : "diag-ok";
        drawEl.innerHTML = `<span class="${cls}">${e.kw} kW${e.over_peak ? " · OVER PEAK" : ""}</span>`;
      }
    }
    // highlight the active agency chip (configured, not effective)
    if (agencyBox) {
      agencyBox.querySelectorAll(".mode-chip").forEach(b => {
        b.classList.toggle("mode-chip-on", b.dataset.agency === e.configured_agency);
      });
    }
    const advice = (e.advice || []).map(a => `<div class="energy-advice">${this._esc(a)}</div>`).join("");
    const running = (e.running || []);
    const runHtml = running.length
      ? `<div class="energy-run-head">Running now</div>` + running.map(r =>
          `<div class="energy-run-row"><span class="energy-run-name">${this._esc(r.name || r.entity)}</span><span class="energy-run-w ${r.shed_ok ? "" : "energy-locked"}">${r.watts} W${r.shed_ok ? "" : " · protected"}</span></div>`
        ).join("")
      : "";

    // Whole-home power sensor selector + peak threshold (#476). Pick the meter
    // explicitly so JARVIS doesn't auto-latch onto the wrong sensor (e.g. a
    // Powerwall max-discharge entity) and cry "over peak". Live reading shown so
    // the choice is verifiable; export is labelled and never counts as import.
    const cands = e.candidates || [];
    const cur = e.configured_meter || "";
    const opts = [`<option value=""${cur ? "" : " selected"}>(auto-detect)</option>`]
      .concat(cands.map(c => {
        const w = c.watts == null ? "" : ` — ${(c.watts / 1000).toFixed(2)} kW`;
        const sel = (c.entity === cur) ? " selected" : "";
        return `<option value="${this._esc(c.entity)}"${sel}>${this._esc(c.name || c.entity)}${this._esc(w)}</option>`;
      }));
    // if a configured meter isn't among the candidates (unavailable), keep it visible
    if (cur && !cands.some(c => c.entity === cur)) {
      opts.push(`<option value="${this._esc(cur)}" selected>${this._esc(cur)} — unavailable</option>`);
    }
    const peakKw = (e.peak_watts != null) ? (e.peak_watts / 1000) : "";
    let reading = "";
    if (e.kw != null) {
      const src = e.configured_meter || e.meter || "auto";
      reading = e.exporting
        ? `<div class="energy-meter-live"><span class="diag-ok">Exporting ${(Math.abs(e.signed_watts) / 1000).toFixed(2)} kW</span> · ${this._esc(src)}</div>`
        : `<div class="energy-meter-live">Import ${e.kw} kW · ${this._esc(src)}</div>`;
    }
    const cfgHtml =
      `<div class="energy-cfg">
         <label class="energy-cfg-label">Whole-home power sensor</label>
         <select class="cfg-field" id="energy-meter-select">${opts.join("")}</select>
         ${reading}
         <label class="energy-cfg-label" style="margin-top:8px">Peak threshold (kW)</label>
         <input class="cfg-field cfg-num" id="energy-peak-input" type="number" min="0" step="0.5" value="${peakKw}" placeholder="8" />
       </div>`;

    body.innerHTML = cfgHtml + advice + runHtml;

    // Wire the dynamically-rendered controls (re-rendered on every fetch).
    const sel = this.shadowRoot?.getElementById("energy-meter-select");
    sel?.addEventListener("change", async () => {
      try {
        await this._hass.callWS({ type: "jarvis/update_config", key: "energy_power_sensor", value: sel.value || "" });
        this._toast(sel.value ? "✓ power sensor set" : "✓ power sensor → auto-detect", "ok");
        await this._fetchEnergy();
      } catch (err) { this._toast(`✗ ${err?.message || err}`, "err"); }
    });
    const peakInput = this.shadowRoot?.getElementById("energy-peak-input");
    peakInput?.addEventListener("change", async () => {
      const kw = parseFloat(peakInput.value);
      if (isNaN(kw) || kw < 0) { this._toast("✗ enter a peak in kW", "err"); return; }
      try {
        await this._hass.callWS({ type: "jarvis/update_config", key: "energy_peak_watts", value: Math.round(kw * 1000) });
        this._toast(`✓ peak → ${kw} kW`, "ok");
        await this._fetchEnergy();
      } catch (err) { this._toast(`✗ ${err?.message || err}`, "err"); }
    });
  }

  _wireEnergy() {
    this._fetchEnergy();
    const agencyBox = this.shadowRoot?.getElementById("energy-agency");
    agencyBox?.querySelectorAll(".mode-chip").forEach(btn => {
      btn.addEventListener("click", async () => {
        if (!this._hass) return;
        const agency = btn.dataset.agency;
        agencyBox.querySelectorAll(".mode-chip").forEach(b => b.disabled = true);
        try {
          await this._hass.callWS({ type: "jarvis/energy", action: "set_agency", agency });
          this._toast(`✓ energy agency: ${agency}`, "ok");
          await this._fetchEnergy();
        } catch (err) {
          this._toast(`✗ ${err?.message || err}`, "err");
        } finally {
          agencyBox.querySelectorAll(".mode-chip").forEach(b => b.disabled = false);
        }
      });
    });
  }

  // ── Operational Mode (Directive Layer, v7.94.0) ──
  // ── Intrusion / Security (v7.94.0) ──
  async _fetchIntrusion() {
    if (!this._hass) return;
    // pull the configured response timeout so the select reflects the saved value
    try {
      const cfg = this._liveData?.config || {};
      if (cfg.intrusion_response_timeout != null) this._intrTimeout = cfg.intrusion_response_timeout;
    } catch (_) {}
    try {
      this._intr = await this._hass.callWS({ type: "jarvis/intrusion", action: "status" });
    } catch (_) {
      this._intr = { error: true };
    }
    this._renderIntrusion();
  }

  _renderIntrusion() {
    const body = this.shadowRoot?.getElementById("intr-body");
    const statusEl = this.shadowRoot?.getElementById("intr-status");
    if (!body) return;
    const s = this._intr || {};
    if (s.error) {
      body.innerHTML = `<div class="mmwave-empty">Couldn't load — restart Home Assistant after updating.</div>`;
      if (statusEl) statusEl.textContent = "—";
      return;
    }
    if (statusEl) {
      statusEl.innerHTML = s.called_off
        ? `<span class="diag-warn">CALLED OFF · ${s.suppressed_for}s</span>`
        : `<span class="diag-ok">ARMED</span>`;
    }
    const snap = s.last_snapshot;
    const snapFname = this._intrusionSnapFilename(snap);
    let html = "";
    if (snap && snapFname) {
      const when = snap.ts ? new Date(snap.ts * 1000).toLocaleString() : "";
      html += `<div class="intr-snap">
        <img data-intr-snap="${this._esc(snapFname)}" alt="intrusion snapshot" class="intr-img" style="display:none" />
        <div class="intr-snap-meta">${this._esc((snap.camera || "").replace("camera.", "").replace(/_/g, " "))} · ${this._esc(when)}</div>
      </div>`;
    } else {
      html += `<div class="mmwave-empty">No intrusion snapshots captured. This stays empty unless JARVIS confirms an intruder on camera.</div>`;
    }
    if (s.false_alarms_24h) {
      html += `<div class="intr-fa">${s.false_alarms_24h} false alarm${s.false_alarms_24h === 1 ? "" : "s"} called off in the last 24h</div>`;
    }
    if (s.acknowledged) {
      html += `<div class="intr-ack">✓ Acknowledged — automatic escalation held (you're handling it)</div>`;
    }
    html += `<div class="intr-timeout-row">
      <label>Auto-escalate if no response after</label>
      <select class="cfg-field intr-timeout" data-cfg-key="intrusion_response_timeout">${this._optsLabeled([['60','1 min'],['120','2 min'],['180','3 min'],['300','5 min'],['600','10 min']], String(this._intrTimeout || 120))}</select>
    </div>`;
    html += `<div class="intr-timeout-row">
      <label>Confirm Frigate person with JARVIS vision before alarming</label>
      <button class="toggle-btn ${this._liveData?.config?.intrusion_vision_confirm !== false ? 'on' : 'off'}" data-cfg-key="intrusion_vision_confirm" data-cfg-val="${this._liveData?.config?.intrusion_vision_confirm !== false ? 'false' : 'true'}">${this._liveData?.config?.intrusion_vision_confirm !== false ? 'ON' : 'OFF'}</button>
    </div>`;
    html += `<div class="intr-timeout-row">
      <label>Stay silent when JARVIS's own cameras clearly show no one (recommended) — turn OFF to stay ever-vigilant and alert on any unanswered activity</label>
      <button class="toggle-btn ${this._liveData?.config?.intrusion_vision_veto !== false ? 'on' : 'off'}" data-cfg-key="intrusion_vision_veto" data-cfg-val="${this._liveData?.config?.intrusion_vision_veto !== false ? 'false' : 'true'}">${this._liveData?.config?.intrusion_vision_veto !== false ? 'ON' : 'OFF'}</button>
    </div>`;
    html += `<div class="intr-timeout-row">
      <label>Require confinement (Lockdown or armed alarm) for intrusion monitoring</label>
      <button class="toggle-btn ${this._liveData?.config?.intrusion_requires_confinement === true ? 'on' : 'off'}" data-cfg-key="intrusion_requires_confinement" data-cfg-val="${this._liveData?.config?.intrusion_requires_confinement === true ? 'false' : 'true'}">${this._liveData?.config?.intrusion_requires_confinement === true ? 'ON' : 'OFF'}</button>
    </div>`;
    html += `<div class="doclib-controls">
      <button class="cam-diag-btn intr-ack-btn">✓ I'M LOOKING (HOLD)</button>
      <button class="cam-diag-btn intr-dismiss">✕ CALL OFF (FALSE ALARM)</button>
    </div>`;
    body.innerHTML = html;
    this._loadIntrusionSnaps(body);
    // This card is rendered after the main wiring pass, so its on/off toggles
    // (vision-confirm, require-confinement) need wiring here or they do nothing
    // when clicked (issue #111).
    this._wireConfigToggles(body);
    const btn = body.querySelector(".intr-dismiss");
    btn?.addEventListener("click", async () => {
      if (!this._hass) return;
      btn.disabled = true;
      try {
        await this._hass.callWS({ type: "jarvis/intrusion", action: "dismiss", reason: "panel" });
        this._toast("✓ intrusion called off", "ok");
        await this._fetchIntrusion();
      } catch (err) {
        this._toast(`✗ ${err?.message || err}`, "err");
        btn.disabled = false;
      }
    });
    const ackBtn = body.querySelector(".intr-ack-btn");
    ackBtn?.addEventListener("click", async () => {
      if (!this._hass) return;
      ackBtn.disabled = true;
      try {
        await this._hass.callWS({ type: "jarvis/intrusion", action: "acknowledge", reason: "panel" });
        this._toast("✓ acknowledged — holding escalation", "ok");
        await this._fetchIntrusion();
      } catch (err) {
        this._toast(`✗ ${err?.message || err}`, "err");
        ackBtn.disabled = false;
      }
    });
  }

  _intrusionSnapFilename(snapOrEvent) {
    if (!snapOrEvent) return "";
    const direct = snapOrEvent.filename || snapOrEvent.snapshot_filename || "";
    if (direct) return String(direct);
    const url = snapOrEvent.url || snapOrEvent.snapshot_url || "";
    if (!url) return "";
    const clean = String(url).split("?", 1)[0];
    const parts = clean.split("/");
    return parts[parts.length - 1] || "";
  }

  _loadIntrusionSnaps(container) {
    if (!container || !this._hass) return;
    this._intrSnaps = this._intrSnaps || {};
    container.querySelectorAll("img[data-intr-snap]").forEach(async (img) => {
      const fname = img.getAttribute("data-intr-snap");
      if (!fname) return;
      const show = (dataUrl) => {
        if (!dataUrl || !img.isConnected) return;
        img.src = dataUrl;
        img.style.display = "";
      };
      const cached = this._intrSnaps[fname];
      if (cached === null) return;
      if (typeof cached === "string") { show(cached); return; }
      try {
        const res = await this._hass.callWS({ type: "jarvis/intrusion_snapshot", filename: fname });
        if (res?.image) {
          this._intrSnaps[fname] = res.image;
          show(res.image);
        } else {
          this._intrSnaps[fname] = null;
        }
      } catch (_) {
        this._intrSnaps[fname] = null;
      }
    });
  }

  // ── Intrusion Log + training (v7.94.0) ──
  async _wireIntrusionLog() {
    await this._fetchIntrusionLog();
    const btn = this.shadowRoot?.getElementById("ilog-refresh");
    btn?.addEventListener("click", async () => {
      btn.disabled = true;
      const orig = btn.textContent;
      btn.textContent = "\u27f3 LOADING\u2026";
      try { await this._fetchIntrusionLog(); }
      finally { btn.disabled = false; btn.textContent = orig; }
    });
  }

  async _fetchIntrusionLog() {
    const body = this.shadowRoot?.getElementById("ilog-body");
    const side = this.shadowRoot?.getElementById("ilog-learn");
    if (!this._hass || !body) return;
    try {
      const res = await this._hass.callWS({ type: "jarvis/intrusion", action: "log", limit: 40 });
      this._ilog = res;
      const L = res?.learning || {};
      if (side) side.textContent = `${L.labeled || 0}/${L.events || 0} LABELLED`;
      body.innerHTML = this._renderIntrusionLog(res);
      this._loadIntrusionSnaps(body);
      this._wireIntrusionLabels();
    } catch (err) {
      body.innerHTML = `<div class="mmwave-empty">Could not load the log.</div>`;
    }
  }

  _renderIntrusionLog(res) {
    const evs = (res && res.events) || [];
    if (!evs.length) {
      return `<div class="mmwave-empty">No intrusion events recorded yet.</div>`;
    }
    const damped = ((res.learning || {}).damped_patterns || []).length;
    let html = "";
    if (damped) {
      html += `<div class="ilog-learned">JARVIS has learned ${damped} benign pattern${damped === 1 ? "" : "s"} — low-confidence alerts for these stay quiet.</div>`;
    }
    for (const e of evs) {
      const when = new Date((e.ts || 0) * 1000).toLocaleString();
      const kindCls = { confirmed: "ilog-confirmed", unresolved: "ilog-unresolved",
                        investigating: "ilog-investigating" }[e.kind] || "ilog-investigating";
      const label = e.label || "";
      const evFname = this._intrusionSnapFilename(e);
      html += `<div class="ilog-item" data-ev="${this._esc(e.id)}">
        <div class="ilog-row">
          <span class="ilog-kind ${kindCls}">${this._esc((e.kind || "").toUpperCase())}</span>
          <span class="ilog-when">${this._esc(when)}</span>
        </div>
        <div class="ilog-what">${this._esc(e.breach || e.camera || "activity")}${e.reason ? " — " + this._esc(e.reason) : ""}</div>
        ${evFname ? `<img class="ilog-snap" data-intr-snap="${this._esc(evFname)}" alt="snapshot" style="display:none">` : ""}
        <div class="ilog-actions">
          <button class="ilog-btn ilog-real ${label === "real" ? "ilog-on" : ""}" data-label="real">REAL</button>
          <button class="ilog-btn ilog-false ${label === "false" ? "ilog-on" : ""}" data-label="false">FALSE ALARM</button>
          ${label ? `<button class="ilog-btn ilog-clear" data-label="">CLEAR</button>` : ""}
        </div>
      </div>`;
    }
    return html;
  }

  _wireIntrusionLabels() {
    const body = this.shadowRoot?.getElementById("ilog-body");
    body?.querySelectorAll(".ilog-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        const item = btn.closest(".ilog-item");
        const id = item?.getAttribute("data-ev");
        if (!id || !this._hass) return;
        try {
          await this._hass.callWS({ type: "jarvis/intrusion", action: "label",
                                    event_id: id, label: btn.getAttribute("data-label") });
          await this._fetchIntrusionLog();
        } catch (_) {}
      });
    });
  }

  _wireIntrusion() {
    this._fetchIntrusion();
  }

  // ── Household Faces / resident whitelist (#140) ──
  // ── Muted announcements (#181) ──
  _wireMutes() {
    const addBtn = this.shadowRoot?.getElementById("mutes-add-btn");
    const input = this.shadowRoot?.getElementById("mutes-add-entity");
    const refresh = this.shadowRoot?.getElementById("mutes-refresh");
    const add = async () => {
      const eid = (input?.value || "").trim();
      if (!eid) return;
      await this._mutesAction("mute", { entity_id: eid });
      if (input) input.value = "";
    };
    addBtn?.addEventListener("click", add);
    input?.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
    refresh?.addEventListener("click", () => this._fetchMutes());
    this._fetchMutes();
  }

  async _mutesAction(action, extra) {
    if (!this._hass) return;
    try {
      this._mutes = await this._hass.callWS({ type: "jarvis/mutes", action, ...(extra || {}) });
      this._renderMutes();
    } catch (err) {
      this._toast(`✗ ${err?.message || err}`, "err");
    }
  }

  async _fetchMutes() {
    if (!this._hass) return;
    try {
      this._mutes = await this._hass.callWS({ type: "jarvis/mutes", action: "list" });
    } catch (_) {
      this._mutes = { error: true };
    }
    this._renderMutes();
  }

  _renderMutes() {
    const body = this.shadowRoot?.getElementById("mutes-body");
    if (!body) return;
    const m = this._mutes || {};
    if (m.error) {
      body.innerHTML = `<div class="mmwave-empty">Couldn't load — restart Home Assistant after updating.</div>`;
      return;
    }
    const ents = Array.isArray(m.entities) ? m.entities : [];
    const cats = Array.isArray(m.categories) ? m.categories : [];
    let html = "";
    if (m.all) {
      html += `<div class="intr-fa">Blanket mute is ON — <b>all</b> announcements are suppressed. <button class="btn mutes-x" data-unmute-all="1">Turn off</button></div>`;
    }
    if (ents.length || cats.length) {
      html += `<div class="mutes-chips">`;
      html += ents.map(e =>
        `<span class="mutes-chip">${this._esc(e)}<button class="mutes-x" data-unmute-entity="${this._esc(e)}" title="Unmute">✕</button></span>`).join("");
      html += cats.map(c =>
        `<span class="mutes-chip cat">${this._esc(c)} <span class="mutes-tag">category</span><button class="mutes-x" data-unmute-category="${this._esc(c)}" title="Unmute">✕</button></span>`).join("");
      html += `</div>`;
    } else if (!m.all) {
      html += `<div class="mmwave-empty">Nothing muted. JARVIS announces about everything it observes. Mute an entity above (or say/run <code>jarvis.shush</code>) to silence announcements about it without excluding it.</div>`;
    }
    body.innerHTML = html;
    body.querySelectorAll("[data-unmute-entity]").forEach(el =>
      el.addEventListener("click", () => this._mutesAction("unmute", { entity_id: el.getAttribute("data-unmute-entity") })));
    body.querySelectorAll("[data-unmute-category]").forEach(el =>
      el.addEventListener("click", () => this._mutesAction("unmute", { category: el.getAttribute("data-unmute-category") })));
    body.querySelectorAll("[data-unmute-all]").forEach(el =>
      el.addEventListener("click", () => this._mutesAction("clear", {})));
  }

  _wireFaces() {
    const addBtn = this.shadowRoot?.getElementById("faces-add-btn");
    const input = this.shadowRoot?.getElementById("faces-add-name");
    const refresh = this.shadowRoot?.getElementById("faces-refresh");
    const add = async () => {
      const name = (input?.value || "").trim();
      if (!name) return;
      await this._facesAction("add_resident", name);
      if (input) input.value = "";
    };
    addBtn?.addEventListener("click", add);
    input?.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
    refresh?.addEventListener("click", () => { this._fetchFaces(); this._fetchVoices(); });
    this._fetchFaces();
    this._fetchVoices();
  }

  async _facesAction(action, name, note) {
    if (!this._hass) return;
    try {
      const payload = { type: "jarvis/faces", action, name };
      if (note !== undefined) payload.note = note;   // #549 known-guest note
      await this._hass.callWS(payload);
      const toast = {
        add_resident: "✓ added resident",
        remove_resident: "✓ removed resident",
        set_guest: "✓ saved guest",
        remove_guest: "✓ removed guest",
        remove_reference: "✓ removed photo",
      }[action] || "✓ done";
      this._toast(toast, "ok");
      await this._fetchFaces();
    } catch (err) {
      this._toast(`✗ ${err?.message || err}`, "err");
    }
  }

  // #717: move one person's stored reference photos onto the correct identity
  // (sibling / false-match cleanup). Guards against a no-op / same-name request.
  async _facesReassign(fromName, toName) {
    if (!this._hass) return;
    const from = (fromName || "").trim();
    const to = (toName || "").trim();
    if (!from || !to) {
      this._toast("Enter both a wrong name and the correct person.", "warn");
      return;
    }
    if (from.toLowerCase() === to.toLowerCase()) {
      this._toast("Those are the same person.", "warn");
      return;
    }
    try {
      await this._hass.callWS({
        type: "jarvis/faces", action: "reassign", from_name: from, to_name: to });
      this._toast(`✓ moved ${from}'s photos to ${to}`, "ok");
      await this._fetchFaces();
    } catch (err) {
      this._toast(`✗ ${err?.message || err}`, "err");
    }
  }

  async _fetchFaces() {
    if (!this._hass) return;
    try {
      this._faces = await this._hass.callWS({ type: "jarvis/faces", action: "list", limit: 24 });
    } catch (_) {
      this._faces = { error: true };
    }
    this._renderFaces();
  }

  // ── Voices (vocal biometrics, Path B; #397) ──────────────────────────────
  async _fetchVoices() {
    if (!this._hass) return;
    try {
      this._voices = await this._hass.callWS({ type: "jarvis/voices", action: "list" });
    } catch (_) {
      this._voices = { error: true };
    }
    this._renderVoices();
  }

  _renderVoices() {
    const body = this.shadowRoot?.getElementById("voices-body");
    if (!body) return;
    const v = this._voices || {};
    if (v.error) { body.innerHTML = ""; return; }   // stay quiet on older backends
    const esc = (s) => this._esc(String(s ?? ""));
    const profiles = Array.isArray(v.profiles) ? v.profiles : [];
    const cur = v.current;
    const backend = !!v.backend_available;
    const statusLine = backend
      ? `<span class="voices-ok">● speaker-ID backend ready</span>`
      : `<span class="voices-off">○ backend not installed — add onnxruntime + a model to enable</span>`;
    const curLine = cur && cur.name
      ? `Speaking now: <b>${esc(cur.name)}</b> ${cur.trusted ? "" : "<span class='voices-guess'>(guess)</span>"} · ${esc(Math.round(cur.score || 0))}%`
      : "Speaking now: —";
    const rows = profiles.length
      ? profiles.map(p =>
          `<div class="voices-row"><span class="voices-name">${esc(p.name)}</span>`
          + `<span class="voices-meta">${esc(p.count)} sample${p.count === 1 ? "" : "s"}</span>`
          + `<button class="btn voices-forget" data-voice-forget="${esc(p.name)}" title="Forget this voiceprint">✕</button></div>`
        ).join("")
      : `<div class="mmwave-empty">No enrolled voices yet. Record a short sample below to teach JARVIS a voice.</div>`;
    const localOn = !!v.local_enabled;
    body.innerHTML = `
      <div class="faces-section voices-section">
        <div class="faces-section-head"><span>Voices</span><span class="faces-exp">EXPERIMENTAL</span></div>
        <div class="faces-llm-row">
          <label>Identify speakers in-process</label>
          <button class="toggle-btn ${localOn ? 'on' : 'off'}" data-voice-toggle="${localOn ? 'false' : 'true'}">${localOn ? 'ON' : 'OFF'}</button>
        </div>
        ${localOn ? `<div class="voices-cfg">
          <input class="cfg-field voices-delegate" type="text" placeholder="Delegate STT entity (e.g. stt.whisper)" value="${esc(v.delegate_stt || '')}"/>
          <input class="cfg-field voices-model" type="text" placeholder="Model path (…/jarvis/models/speaker.onnx)" value="${esc(v.model_path || '')}"/>
        </div>` : ''}
        <div class="voices-status">${statusLine} · ${curLine}</div>
        <div class="voices-list">${rows}</div>
        <div class="voices-enroll">
          <input class="cfg-field voices-name-input" type="text" placeholder="Name this voice…" list="faces-names-dl"/>
          <button class="btn voices-rec" data-voice-rec="enroll" ${backend ? "" : "disabled"} title="Record ~4s and enroll">🎤 Record &amp; enroll</button>
          <button class="btn voices-rec" data-voice-rec="identify" ${backend ? "" : "disabled"} title="Record ~4s and identify">🎤 Identify</button>
        </div>
        <div class="mem-sub">Voiceprints are stored as embeddings, never audio. A match only identifies a resident above a confidence threshold; weaker matches are shown as a guess and never stand security alerts down.</div>
      </div>`;
    body.querySelectorAll("[data-voice-forget]").forEach(el =>
      el.addEventListener("click", () => this._voicesForget(el.getAttribute("data-voice-forget"))));
    body.querySelectorAll("[data-voice-rec]").forEach(el =>
      el.addEventListener("click", () => this._voicesRecord(el.getAttribute("data-voice-rec"))));
    const toggle = body.querySelector("[data-voice-toggle]");
    if (toggle) toggle.addEventListener("click", () =>
      // data-voice-toggle carries the NEXT state as a string ("true"/"false").
      // Send a real boolean — not the raw string — so turning it off stores
      // `false`, not the STRING "false", which is truthy everywhere and left the
      // local voice tier impossible to switch off (#542).
      this._voicesSetCfg("voice_recognition_local",
                         toggle.getAttribute("data-voice-toggle") === "true"));
    const saveField = (sel, key) => {
      const el = body.querySelector(sel);
      if (!el) return;
      el.dataset.saved = el.value;
      const save = () => { if (el.value !== el.dataset.saved) { el.dataset.saved = el.value; this._voicesSetCfg(key, el.value); } };
      el.addEventListener("blur", save);
      el.addEventListener("keydown", (e) => { if (e.key === "Enter") el.blur(); });
    };
    saveField(".voices-delegate", "voice_recognition_delegate_stt");
    saveField(".voices-model", "voice_embedding_model_path");
  }

  async _voicesSetCfg(key, value) {
    if (!this._hass) return;
    try {
      await this._hass.callWS({ type: "jarvis/update_config", key, value });
      this._toast("✓ saved", "ok");
      await this._fetchVoices();
    } catch (err) { this._toast(`✗ ${err?.message || err}`, "err"); }
  }

  async _voicesForget(name) {
    if (!name || !this._hass) return;
    try {
      await this._hass.callWS({ type: "jarvis/voices", action: "forget", name });
      this._toast(`✓ forgot voiceprint for ${name}`, "ok");
      await this._fetchVoices();
    } catch (err) { this._toast(`✗ ${err?.message || err}`, "err"); }
  }

  async _voicesRecord(mode) {
    const body = this.shadowRoot?.getElementById("voices-body");
    const nameInput = body?.querySelector(".voices-name-input");
    const name = (nameInput?.value || "").trim();
    if (mode === "enroll" && !name) { this._toast("✗ name the voice first", "err"); return; }
    let wavB64;
    try {
      wavB64 = await this._recordWavBase64(4);
    } catch (err) {
      this._toast(`✗ mic unavailable — ${err?.message || err}`, "err");
      return;
    }
    if (!wavB64) { this._toast("✗ no audio captured", "err"); return; }
    try {
      if (mode === "enroll") {
        await this._hass.callWS({ type: "jarvis/voices", action: "enroll", name, audio: wavB64 });
        if (nameInput) nameInput.value = "";
        this._toast(`✓ enrolled ${name}`, "ok");
        await this._fetchVoices();
      } else {
        const res = await this._hass.callWS({ type: "jarvis/voices", action: "identify", audio: wavB64 });
        const m = res?.match;
        this._toast(m && m.name
          ? `Heard: ${m.name} (${Math.round(m.score || 0)}%${m.trusted ? "" : ", guess"})`
          : "No confident match", m && m.trusted ? "ok" : "");
      }
    } catch (err) { this._toast(`✗ ${err?.message || err}`, "err"); }
  }

  // Record `seconds` from the mic and return a base64 16 kHz mono 16-bit WAV.
  // All browser-only APIs live here (never at render), feature-detected.
  async _recordWavBase64(seconds) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices?.getUserMedia || !AC) {
      throw new Error("recording not supported in this browser");
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const ctx = new AC();
    try {
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      const chunks = [];
      source.connect(proc);
      proc.connect(ctx.destination);
      await new Promise((resolve) => {
        proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
        setTimeout(resolve, Math.max(1, seconds) * 1000);
      });
      proc.disconnect(); source.disconnect();
      return this._encodeWavBase64(chunks, ctx.sampleRate);
    } finally {
      try { stream.getTracks().forEach(t => t.stop()); } catch (_) {}
      try { await ctx.close(); } catch (_) {}
    }
  }

  _encodeWavBase64(chunks, sampleRate) {
    // Flatten, downsample to 16 kHz, encode 16-bit PCM mono WAV.
    let total = 0; chunks.forEach(c => total += c.length);
    const flat = new Float32Array(total);
    let o = 0; chunks.forEach(c => { flat.set(c, o); o += c.length; });
    const target = 16000;
    const ratio = sampleRate / target;
    const outLen = Math.floor(flat.length / ratio);
    const pcm = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const s = Math.max(-1, Math.min(1, flat[Math.floor(i * ratio)] || 0));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    const buf = new ArrayBuffer(44 + pcm.length * 2);
    const dv = new DataView(buf);
    const wr = (off, str) => { for (let i = 0; i < str.length; i++) dv.setUint8(off + i, str.charCodeAt(i)); };
    wr(0, "RIFF"); dv.setUint32(4, 36 + pcm.length * 2, true); wr(8, "WAVE");
    wr(12, "fmt "); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true);
    dv.setUint16(22, 1, true); dv.setUint32(24, target, true);
    dv.setUint32(28, target * 2, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
    wr(36, "data"); dv.setUint32(40, pcm.length * 2, true);
    for (let i = 0; i < pcm.length; i++) dv.setInt16(44 + i * 2, pcm[i], true);
    let bin = ""; const bytes = new Uint8Array(buf);
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return "data:audio/wav;base64," + btoa(bin);
  }

  _renderFaces() {
    const body = this.shadowRoot?.getElementById("faces-body");
    if (!body) return;
    const f = this._faces || {};
    if (f.error) {
      body.innerHTML = `<div class="mmwave-empty">Couldn't load — restart Home Assistant after updating.</div>`;
      return;
    }
    const residents = Array.isArray(f.residents) ? f.residents : [];
    const recent = Array.isArray(f.recent) ? f.recent : [];
    const refSet = new Set((Array.isArray(f.references) ? f.references : []).map(x => String(x).toLowerCase()));
    const autoRefSet = new Set((Array.isArray(f.auto_references) ? f.auto_references : []).map(x => String(x).toLowerCase()));
    const calib = (f.calibration && typeof f.calibration === "object") ? f.calibration : {};
    // Per-person stored-photo counts (#717), keyed by display name as sent.
    const refCounts = (f.reference_counts && typeof f.reference_counts === "object") ? f.reference_counts : {};
    const llmOn = !!f.llm_face_recognition;
    const countEl = this.shadowRoot?.getElementById("faces-count");
    if (countEl) countEl.textContent = `◉ ${residents.length} RESIDENT${residents.length === 1 ? "" : "S"}`;

    // Freshest sighting per normalized name, so a resident's card can show the
    // snapshot from the camera that last saw them.
    const seenByName = {};
    for (const r of recent) {
      const k = (r.name || "").trim().toLowerCase();
      if (!k) continue;
      if (!seenByName[k] || (r.age_seconds || 0) < (seenByName[k].age_seconds || 0)) seenByName[k] = r;
    }

    // ── Section 1: Household (residents) ──
    let html = `<div class="faces-section">
      <div class="faces-section-head"><span>Household</span><span class="faces-section-sub">people who live here</span></div>`;
    if (residents.length) {
      html += `<div class="faces-gallery">` + residents.map(n => {
        const seen = seenByName[(n || "").trim().toLowerCase()];
        return this._faceCard({
          name: n,
          camera_entity: seen?.camera_entity,
          camera: seen?.camera,
          confidence: seen?.confidence,
          age_seconds: seen ? seen.age_seconds : null,
          snapshot_key: seen?.snapshot_key,
          snapshot_url: seen?.snapshot_url,
          relation: "resident",
          source: seen?.source,
          actions: [{ label: "Remove", kind: "remove", name: n }],
          ref_name: n,
          has_ref: refSet.has(this._faceNorm(n)),
          auto_ref: autoRefSet.has(this._faceNorm(n)),
          ref_hint: llmOn,
          // Enroll straight from the camera that last saw them (#140).
          can_capture: !!(seen && seen.camera_entity),
          // Best-effort-matcher training progress for this resident (#41 §9).
          training: calib[this._faceNorm(n)] || null,
          // How many reference photos are stored for this resident (#717).
          img_count: refCounts[n] || 0,
        });
      }).join("") + `</div>`;
    } else {
      html += `<div class="mmwave-empty">No residents yet. Add the people who live here (or mark a recognized face below); recognized residents then won't trigger intrusion alerts.</div>`;
    }
    html += `</div>`;

    // ── Section 1b: Known guests & friends (curated, with notes) — #549 ──
    // Recurring visitors JARVIS should recognize, each with a free-text note of
    // how the household wants them treated. Distinct from Section 2, which is
    // whatever the backend happened to recognize recently.
    const guests = Array.isArray(f.guests) ? f.guests : [];
    const notesOn = f.guest_notes_in_context !== false;   // default on
    html += `<div class="faces-section">
      <div class="faces-section-head"><span>Known Guests &amp; Friends</span><span class="faces-section-sub">recurring visitors &mdash; and how JARVIS should treat them</span></div>
      <div class="faces-src-row"><label>Share these notes with JARVIS's reasoning <span class="mode-bind-sub">off &rarr; the guest is still recognized, but the note text isn't sent to the model</span></label><button class="toggle-btn ${notesOn ? 'on' : 'off'}" data-guest-notes-toggle data-next="${notesOn ? 'false' : 'true'}">${notesOn ? 'ON' : 'OFF'}</button></div>`;
    if (guests.length) {
      html += `<div class="guests-list">` + guests.map(g => {
        const nm = g.name || "";
        // #717: guests get reference photos too (same name-keyed store as
        // residents), a thumbnail, and a count of what's stored — so a guest a
        // camera keeps mis-naming can be given a photo, or cleaned up.
        const gHas = refSet.has(this._faceNorm(nm));
        const gN = Number(refCounts[nm] || 0);
        const gInit = this._esc((nm || "?").trim().charAt(0).toUpperCase() || "?");
        const gThumb = gHas
          ? `<img class="faces-thumb-img guest-thumb" data-faces-refimg="${this._esc(nm)}" alt="${this._esc(nm)}" style="display:none"/><div class="faces-thumb-ph guest-thumb-ph">${gInit}</div>`
          : `<div class="faces-thumb-ph guest-thumb-ph">${gInit}</div>`;
        const gPhotoLbl = gHas ? "📷 Change" : "📷 Set photo";
        const gCount = gN > 0 ? `<span class="guest-imgcount" title="reference photos stored">📷 ${gN}</span>` : "";
        const gDelPhoto = gHas ? `<button class="guest-btn guest-refdel" data-guest-refdel="${this._esc(nm)}" title="Remove this guest's reference photo">✕ photo</button>` : "";
        return `<div class="guest-row">
          <div class="guest-thumb-wrap" title="${this._esc(nm)}">${gThumb}</div>
          <span class="guest-name">${this._esc(nm)}${gCount}</span>
          <input class="guest-note cfg-text" type="text" data-guest-note="${this._esc(nm)}" value="${this._esc(g.note || "")}" placeholder="e.g. best friend; fine here alone; tell me when he arrives">
          <label class="faces-ref guest-ref ${gHas ? "set" : ""}" title="Enroll a reference photo so best-effort recognition can match this guest">${gPhotoLbl}<input type="file" accept="image/*" data-faces-ref="${this._esc(nm)}" style="display:none"/></label>
          ${gDelPhoto}
          <button class="guest-btn" data-guest-save="${this._esc(nm)}">Save</button>
          <button class="guest-btn guest-del" data-guest-remove="${this._esc(nm)}">Remove</button>
        </div>`;
      }).join("") + `</div>`;
    } else {
      html += `<div class="mmwave-empty">No known guests yet. Add a recurring friend or visitor your camera recognizes, with a note on how JARVIS should treat them (e.g. &ldquo;best friend, fine to be here alone&rdquo;, &ldquo;don't disturb&rdquo;, &ldquo;let me know when he arrives&rdquo;).</div>`;
    }
    html += `<div class="guest-add-row">
      <input id="guest-add-name" class="cfg-text" type="text" placeholder="Name (as your camera recognizes them)">
      <input id="guest-add-note" class="cfg-text" type="text" placeholder="Note (optional)">
      <button id="guest-add-btn" class="guest-btn">Add guest</button>
    </div>`;
    html += `</div>`;

    // ── Section 2: Recently seen (non-residents: guests + unknown) ──
    // A recognized face that isn't a resident is a GUEST (issue #388); an
    // unidentified face is UNKNOWN. Promoting a guest to resident = "+ Resident";
    // removing a resident (Section 1) drops them back to a guest.
    const others = recent.filter(r => !r.is_resident);
    html += `<div class="faces-section">
      <div class="faces-section-head"><span>Recently Seen</span><span class="faces-section-sub">guests &amp; unknown faces</span></div>`;
    if (others.length) {
      html += `<div class="faces-gallery">` + others.map(r => this._faceCard({
        name: r.name,
        camera_entity: r.camera_entity,
        camera: r.camera,
        confidence: r.confidence,
        age_seconds: r.age_seconds,
        snapshot_key: r.snapshot_key,
        snapshot_url: r.snapshot_url,
        relation: r.relationship || (r.is_unknown ? "unknown" : "guest"),
        low_conf: !!r.is_low_confidence,
        source: r.source,
        actions: r.is_unknown ? [] : [{ label: "+ Resident", kind: "add", name: r.name }],
        // Free-text "Name this face" field (residents offered as suggestions).
        labelable: true,
      })).join("") + `</div>`;
    } else {
      html += `<div class="mmwave-empty">No guests or unknown faces seen recently. When your backend names a face that isn't a resident, it appears here as a guest.</div>`;
    }
    html += `</div>`;

    // ── Section 3: Fix a false match (#717) ──
    // Frigate mislabels — a stored face can be enrolled under the wrong person
    // (mixed-up siblings, an auto-inserted wrong name). Move one person's stored
    // photos onto the right identity; the source is left clean.
    html += `<div class="faces-section">
      <div class="faces-section-head"><span>Fix a false match</span><span class="faces-section-sub">move a person's stored photos onto the right identity</span></div>
      <div class="mem-sub">If a camera enrolled photos under the wrong name (e.g. mixed-up siblings, or an auto-inserted wrong name), move them to the right person. The source is left with no stored photos and its best-effort training is reset.</div>
      <div class="faces-reassign-row">
        <input id="faces-reassign-from" class="cfg-text" type="text" list="faces-names-dl" placeholder="From (the wrong name)">
        <span class="faces-reassign-arrow">&rarr;</span>
        <input id="faces-reassign-to" class="cfg-text" type="text" list="faces-names-dl" placeholder="To (the correct person)">
        <button id="faces-reassign-btn" class="guest-btn" data-faces-reassign>Re-assign photos</button>
      </div>
    </div>`;

    if (f.recognition_source) {
      html += `<div class="faces-src">Reading identities from: <b>${this._esc(String(f.recognition_source))}</b> · each snapshot is the frame captured when JARVIS recognized the face (falls back to the live camera view until the next sighting).</div>`;
    }

    // Shared suggestions for the "Name this face" / re-assign fields: existing
    // residents and curated guests, so you can pick one quickly or type a new name.
    html += `<datalist id="faces-names-dl">`
      + residents.map(n => `<option value="${this._esc(n)}"></option>`).join("")
      + guests.map(g => `<option value="${this._esc(g.name || "")}"></option>`).join("")
      + `</datalist>`;

    body.innerHTML = html;
    body.querySelectorAll("[data-faces-add]").forEach(el =>
      el.addEventListener("click", () => this._facesAction("add_resident", el.getAttribute("data-faces-add"))));
    body.querySelectorAll("[data-faces-remove]").forEach(el =>
      el.addEventListener("click", () => this._facesAction("remove_resident", el.getAttribute("data-faces-remove"))));
    // #549 known guests: save the edited note, remove, or add a new one.
    body.querySelectorAll("[data-guest-save]").forEach(el =>
      el.addEventListener("click", () => {
        const row = el.closest(".guest-row");
        const inp = row ? row.querySelector(".guest-note") : null;
        this._facesAction("set_guest", el.getAttribute("data-guest-save"), inp ? inp.value : "");
      }));
    body.querySelectorAll("[data-guest-remove]").forEach(el =>
      el.addEventListener("click", () => this._facesAction("remove_guest", el.getAttribute("data-guest-remove"))));
    // #717: remove just a guest's reference photo (keep the guest + note).
    body.querySelectorAll("[data-guest-refdel]").forEach(el =>
      el.addEventListener("click", () => this._facesAction("remove_reference", el.getAttribute("data-guest-refdel"))));
    // #717: re-assign one person's stored photos onto the correct identity.
    {
      const rBtn = body.querySelector("[data-faces-reassign]");
      rBtn?.addEventListener("click", () => {
        const from = (body.querySelector("#faces-reassign-from")?.value || "").trim();
        const to = (body.querySelector("#faces-reassign-to")?.value || "").trim();
        this._facesReassign(from, to);
      });
    }
    {
      const gAddBtn = body.querySelector("#guest-add-btn");
      const gName = body.querySelector("#guest-add-name");
      const gNote = body.querySelector("#guest-add-note");
      const addGuest = () => {
        const nm = (gName?.value || "").trim();
        if (!nm) return;
        this._facesAction("set_guest", nm, gNote?.value || "");
        if (gName) gName.value = "";
        if (gNote) gNote.value = "";
      };
      gAddBtn?.addEventListener("click", addGuest);
      gName?.addEventListener("keydown", e => { if (e.key === "Enter") addGuest(); });
      gNote?.addEventListener("keydown", e => { if (e.key === "Enter") addGuest(); });
    }
    // Privacy toggle: whether guest notes are shared with the agent context.
    const gNotesToggle = body.querySelector("[data-guest-notes-toggle]");
    gNotesToggle?.addEventListener("click", async () => {
      if (!this._hass) return;
      const next = gNotesToggle.getAttribute("data-next") === "true";
      try {
        await this._hass.callWS({ type: "jarvis/update_config", key: "guest_notes_in_context", value: next });
        this._toast(`✓ guest notes in context → ${next}`, "ok");
        await this._fetchFaces();
      } catch (err) {
        this._toast(`✗ ${err?.message || err}`, "err");
      }
    });
    // Load pinned recognition-time face snapshots over the authenticated
    // jarvis/face_snapshot websocket as inline data URLs (#751).
    this._facePinnedSnaps = {};
    body.querySelectorAll("img[data-faces-snapkey]").forEach(img =>
      this._loadFacePinnedSnap(img.getAttribute("data-faces-snapkey"), img));
    // Fill each card's snapshot from the camera that saw the subject.
    body.querySelectorAll("img[data-faces-cam]").forEach(img =>
      this._loadFaceSnap(img.getAttribute("data-faces-cam"), img));
    // …and show the enrolled reference photo on residents with no live sighting
    // (#394: the uploaded snapshot must actually appear on the card).
    body.querySelectorAll("img[data-faces-refimg]").forEach(img =>
      this._loadFaceReference(img.getAttribute("data-faces-refimg"), img));
    // Reference-photo upload (Phase 3): a resident card's file input enrolls a
    // reference image the best-effort LLM matcher compares camera frames against.
    body.querySelectorAll("input[type=file][data-faces-ref]").forEach(inp =>
      inp.addEventListener("change", (e) => this._uploadFaceReference(
        inp.getAttribute("data-faces-ref"), e.target.files && e.target.files[0])));
    // On-the-fly labeling (#140 / #388 follow-up): enroll a Recently-Seen frame
    // under a typed name (a new person, or an existing resident from the
    // suggestions) as that name's reference photo.
    const labelFromCard = (el) => {
      const card = el.closest(".faces-card");
      const inp = card && card.querySelector(".faces-label-input");
      const name = inp && inp.value.trim();
      if (card && name) { inp.value = ""; this._labelFaceAs(card, name); }
    };
    body.querySelectorAll("button[data-faces-label]").forEach(btn =>
      btn.addEventListener("click", () => labelFromCard(btn)));
    body.querySelectorAll(".faces-label-input").forEach(inp =>
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") labelFromCard(inp); }));
    // Click any snapshot to enlarge it for identification (#388 follow-up).
    body.querySelectorAll(".faces-thumb").forEach(th =>
      th.addEventListener("click", () => {
        const card = th.closest(".faces-card");
        const cap = card && card.querySelector(".faces-card-name")
          ? card.querySelector(".faces-card-name").textContent : "";
        this._openFaceLightbox(card, cap);
      }));
    // …or enroll a resident's reference straight from their last sighting.
    body.querySelectorAll("button[data-faces-capture]").forEach(el =>
      el.addEventListener("click", () => {
        const card = el.closest(".faces-card");
        if (card) this._labelFaceAs(card, el.getAttribute("data-faces-capture"));
      }));
    // Remember the chosen snapshot camera per-browser so it persists across the
    // panel's re-renders / reopen instead of resetting each time (#394).
    body.querySelectorAll("select.faces-snap-cam").forEach(sel =>
      sel.addEventListener("change", () => this._setFacesSnapCam(sel.value)));
    // …or snapshot a fresh frame from a chosen camera right now (#140).
    body.querySelectorAll("button[data-faces-snapshot]").forEach(el =>
      el.addEventListener("click", () => {
        const wrap = el.closest(".faces-card-snap");
        const sel = wrap && wrap.querySelector("select.faces-snap-cam");
        this._snapshotReferenceNow(el.getAttribute("data-faces-snapshot"), sel && sel.value);
      }));
  }

  // Normalized name key, mirroring recognition._face_norm, so the panel can tell
  // whether a resident already has an enrolled reference photo.
  _faceNorm(name) {
    return String(name || "").trim().toLowerCase().split(/\s+/).join("_")
      .replace(/[^a-z0-9_-]/g, "").slice(0, 80);
  }

  async _uploadFaceReference(name, file) {
    if (!name || !file || !this._hass) return;
    try {
      const b64 = await new Promise((resolve, reject) => {
        const fr = new FileReader();
        fr.onload = () => resolve(String(fr.result || ""));
        fr.onerror = reject;
        fr.readAsDataURL(file);
      });
      await this._hass.callWS({ type: "jarvis/faces", action: "set_reference", name, image: b64 });
      if (this._faceRefs) delete this._faceRefs[name];   // show the new photo, not a cached one
      this._toast(`✓ reference photo set for ${name}`, "ok");
      await this._fetchFaces();
    } catch (err) {
      this._toast(`✗ ${err?.message || err}`, "err");
    }
  }

  // On-the-fly labeling (#140): grab the image a face card is showing and enroll
  // it as a resident's reference photo, so the dataset can be built straight from
  // real-world detections instead of manual file uploads. Prefers the exact frame
  // on the card (a loaded live frame or the pinned recognition-time snapshot);
  // falls back to a fresh frame from the card's camera.
  async _captureFaceImage(cardEl) {
    if (!cardEl) return null;
    const img = cardEl.querySelector("img.faces-thumb-img");
    const src = img && img.getAttribute("src");
    // A live frame already loaded into the card is a base64 data URL — use as-is.
    if (src && src.startsWith("data:")) return src;
    // A pinned snapshot is a same-origin URL (served by HA) — read its bytes.
    if (src) {
      try {
        const blob = await (await fetch(src)).blob();
        return await new Promise((resolve, reject) => {
          const fr = new FileReader();
          fr.onload = () => resolve(String(fr.result || ""));
          fr.onerror = reject;
          fr.readAsDataURL(blob);
        });
      } catch (_) { /* fall through to a fresh camera frame */ }
    }
    // Only a placeholder was shown → pull a fresh frame from the card's camera.
    const cam = cardEl.dataset ? cardEl.dataset.cam : "";
    if (cam && this._hass) {
      try {
        const res = await this._hass.callWS({ type: "jarvis/camera_snapshot", entity_id: cam });
        if (res?.image) return `data:image/jpeg;base64,${res.image}`;
      } catch (_) { /* nothing to assign */ }
    }
    return null;
  }

  async _labelFaceAs(cardEl, name) {
    if (!name || !this._hass) return;
    try {
      const image = await this._captureFaceImage(cardEl);
      if (!image) { this._toast("✗ no snapshot available to assign", "err"); return; }
      await this._hass.callWS({ type: "jarvis/faces", action: "set_reference", name, image });
      if (this._faceRefs) delete this._faceRefs[name];
      this._toast(`✓ reference photo set for ${name} from this sighting`, "ok");
      await this._fetchFaces();
    } catch (err) {
      this._toast(`✗ ${err?.message || err}`, "err");
    }
  }

  // Snapshot-from-camera-now (#140): grab a fresh frame off the chosen camera
  // and enroll it as a resident's reference photo. Unlike "From sighting" (which
  // reuses the frame that last saw them), this works for a resident who has
  // never been detected yet — so the matcher's dataset can be bootstrapped from
  // a live camera, no prior sighting and no file upload required.
  async _snapshotReferenceNow(name, cameraEntity) {
    if (!name || !this._hass) return;
    if (!cameraEntity) { this._toast("✗ pick a camera first", "err"); return; }
    try {
      const res = await this._hass.callWS({ type: "jarvis/camera_snapshot", entity_id: cameraEntity });
      if (!res?.image) { this._toast("✗ no frame from that camera", "err"); return; }
      const image = `data:image/jpeg;base64,${res.image}`;
      await this._hass.callWS({ type: "jarvis/faces", action: "set_reference", name, image });
      if (this._faceRefs) delete this._faceRefs[name];
      this._toast(`✓ reference photo set for ${name} from ${String(cameraEntity).replace(/^camera\./, "")}`, "ok");
      await this._fetchFaces();
    } catch (err) {
      this._toast(`✗ ${err?.message || err}`, "err");
    }
  }

  // Enlarge a face snapshot in a lightbox for identification (#388 follow-up).
  // Prefers the frame already shown on the card; falls back to pulling one from
  // the card's camera. Click anywhere (or Esc) to close.
  async _openFaceLightbox(cardEl, caption) {
    if (!cardEl || !this.shadowRoot) return;
    const imgEl = cardEl.querySelector("img.faces-thumb-img");
    const shown = imgEl && imgEl.getAttribute("src") && imgEl.style.display !== "none";
    const src = shown ? imgEl.getAttribute("src") : await this._captureFaceImage(cardEl);
    if (!src) { this._toast("✗ no snapshot to enlarge", "err"); return; }
    let ov = this.shadowRoot.getElementById("faces-lightbox");
    if (!ov) {
      ov = document.createElement("div");
      ov.id = "faces-lightbox";
      ov.className = "faces-lightbox";
      // Stable close + key handler stored on the node so any close path (click
      // or Esc) detaches the document listener — no accumulation across opens.
      ov._close = () => {
        ov.style.display = "none";
        ov.innerHTML = "";
        document.removeEventListener("keydown", ov._onKey);
      };
      ov._onKey = (e) => { if (e.key === "Escape") ov._close(); };
      ov.addEventListener("click", () => ov._close());
      this.shadowRoot.appendChild(ov);
    }
    const cap = caption ? `<div class="faces-lightbox-cap">${this._esc(caption)}</div>` : "";
    ov.innerHTML = `<div class="faces-lightbox-inner"><img src="${this._esc(src)}" alt="enlarged face"/>${cap}</div>`;
    ov.style.display = "flex";
    document.addEventListener("keydown", ov._onKey);
  }

  // Map a recognition source to a short provenance label for a face card.
  // LLM guesses carry their own "LLM GUESS" badge, so they get no source chip.
  _faceSourceLabel(source) {
    switch (String(source || "")) {
      case "frigate":
      case "frigate_sensor":
      case "frigate_tracked_object": return "FRIGATE";
      case "doubletake":             return "DOUBLE TAKE";
      case "recent_cache":           return "RECOGNIZED";
      default:                       return "";
    }
  }

  // One face card: snapshot (or an initial placeholder) with the name under it.
  _faceCard({ name, camera_entity, camera, confidence, age_seconds, relation, actions,
              snapshot_key, snapshot_url, low_conf, source, ref_name, has_ref, auto_ref, ref_hint,
              labelable, can_capture, training, img_count }) {
    const safe = this._esc(name || "Unknown");
    const initial = this._esc((name || "?").trim().charAt(0).toUpperCase() || "?");
    let badge = relation === "resident" ? `<span class="faces-badge resident">RESIDENT</span>`
      : relation === "unknown" ? `<span class="faces-badge unknown">UNKNOWN</span>`
      : relation === "guest" ? `<span class="faces-badge guest">GUEST</span>` : "";
    // A best-effort LLM guess is flagged distinctly and never looks authoritative.
    if (low_conf) badge = `<span class="faces-badge guess">LLM GUESS</span>`;
    // Which backend named this face (Frigate / Double Take / generic). Not shown
    // for an LLM guess (its badge already says so) or an unlabelled unknown.
    const srcLabel = low_conf ? "" : this._faceSourceLabel(source);
    const srcChip = srcLabel ? `<span class="faces-srcchip">${srcLabel}</span>` : "";
    // Thumbnail priority: a pinned recognition-time sighting (fetched over the
    // authenticated jarvis/face_snapshot websocket, #751) → the enrolled
    // reference photo the user uploaded (#394: it must actually show up) → a
    // live frame from the camera that saw them → an initial-letter avatar.
    const fbRef = (has_ref && ref_name) ? ` data-faces-fb-ref="${this._esc(ref_name)}"` : "";
    const fbCam = camera_entity ? ` data-faces-fb-cam="${this._esc(camera_entity)}"` : "";
    const thumb = snapshot_key
      ? `<img class="faces-thumb-img" data-faces-snapkey="${this._esc(snapshot_key)}"${fbRef}${fbCam} alt="${safe}" style="display:none"/><div class="faces-thumb-ph">${initial}</div>`
      : snapshot_url
        ? `<img class="faces-thumb-img" src="${this._esc(snapshot_url)}" alt="${safe}"/>`
        : (has_ref && ref_name)
          ? `<img class="faces-thumb-img" data-faces-refimg="${this._esc(ref_name)}" alt="${safe}" style="display:none"/><div class="faces-thumb-ph">${initial}</div>`
          : camera_entity
            ? `<img class="faces-thumb-img" data-faces-cam="${this._esc(camera_entity)}" alt="${safe}" style="display:none"/><div class="faces-thumb-ph">${initial}</div>`
            : `<div class="faces-thumb-ph">${initial}</div>`;
    const meta = [];
    if (camera) meta.push(this._esc(String(camera).replace(/_/g, " ")));
    if (relation !== "unknown" && !low_conf && confidence) meta.push(`${Math.round(confidence)}%`);
    const age = this._facesAge(age_seconds);
    if (age) meta.push(age);
    else if (relation === "resident" && !camera_entity) meta.push("not seen recently");
    // How many reference photos are stored for this person (#717) — so the
    // household can see what's enrolled rather than guess.
    const nImg = Number(img_count || 0);
    if (ref_name && nImg > 0) meta.push(`📷 ${nImg} photo${nImg === 1 ? "" : "s"}`);
    const acts = (actions || []).map(a =>
      `<button class="btn faces-mark" data-faces-${a.kind === "remove" ? "remove" : "add"}="${this._esc(a.name)}">${this._esc(a.label)}</button>`
    ).join("");
    // Reference-photo control for resident cards (enrollment for the LLM matcher).
    let refCtl = "";
    if (ref_name) {
      const lbl = has_ref ? "📷 Change photo" : "📷 Set photo";
      refCtl = `<label class="faces-ref ${has_ref ? "set" : ""}"${ref_hint && !has_ref ? ' title="Add a reference photo to let best-effort recognition match this resident"' : ""}>${lbl}`
        + `<input type="file" accept="image/*" data-faces-ref="${this._esc(ref_name)}" style="display:none"/></label>`;
      // An auto-enrolled reference (captured from a confident backend recognition)
      // is marked so the user can tell it from one they set — and knows a manual
      // "Change photo" will make it sticky.
      if (has_ref && auto_ref) {
        refCtl += `<span class="faces-ref-auto" title="Auto-saved from a confident Frigate / Double Take recognition. Set your own photo to override.">auto</span>`;
      }
      // On-the-fly: enroll this resident's reference straight from the frame that
      // last saw them, no file upload needed (#140).
      if (can_capture) {
        refCtl += `<button class="faces-ref faces-cap" data-faces-capture="${this._esc(ref_name)}" title="Use this sighting as the reference photo">📷 From sighting</button>`;
      }
    }
    // Snapshot-from-camera-now (#140): enroll a reference from a live frame off
    // any chosen camera, right now — works even for a resident never seen yet,
    // so the dataset can be bootstrapped without waiting for a sighting or a
    // file upload. Only offered when at least one camera entity exists.
    let snapCtl = "";
    if (ref_name) {
      // Preselect the camera the user last chose here, so the choice survives a
      // panel re-render / reopen instead of resetting every time (#394).
      const camOpts = this._cameraEntityOptions(this._facesSnapCam());
      if (camOpts.includes('value="camera.')) {
        snapCtl = `<div class="faces-card-snap">`
          + `<select class="faces-assign-sel faces-snap-cam" aria-label="Camera to snapshot ${safe} from">${camOpts}</select>`
          + `<button class="faces-ref faces-cap faces-snapnow" data-faces-snapshot="${this._esc(ref_name)}" title="Grab a frame from the selected camera now and use it as the reference photo">📷 Snapshot now</button>`
          + `</div>`;
      }
    }
    // On-the-fly labeling for Recently-Seen cards (#140; extended per the #388
    // follow-up): a free-text name field — with existing residents offered as
    // suggestions via a shared datalist — enrolls the shown frame as that name's
    // reference photo. Unlike the old residents-only dropdown, you can name a NEW
    // person, and it sits right under the snapshot for quick identification.
    let labelCtl = "";
    if (labelable) {
      labelCtl = `<div class="faces-card-label">`
        + `<input class="faces-label-input" type="text" list="faces-names-dl" placeholder="Name this face…" aria-label="Name this face"/>`
        + `<button class="btn faces-mark faces-label-btn" data-faces-label="1">Label</button>`
        + `</div>`;
    }
    // Per-resident best-effort-matcher training progress (#41 §9). Only shown when
    // the LLM matcher is enabled (ref_hint) and we have calibration for this
    // person: references enrolled, shadow comparisons in the window + agreement,
    // and whether they've GRADUATED to assisting narration (vs still TRAINING).
    let trainChip = "";
    if (training && ref_hint) {
      const refs = Number(training.refs || 0);
      const samples = Number(training.samples || 0);
      const grad = !!training.graduated;
      const pct = samples ? Math.round(Number(training.precision || 0) * 100) : 0;
      const col = grad ? "#36d399" : "#9aa7b4";
      trainChip = `<div class="faces-train" title="Best-effort LLM face matcher training for this resident — it assists camera narration only once GRADUATED, and never affects intrusion alerts." `
        + `style="font-size:10px;letter-spacing:.3px;margin-top:4px;color:${col}">`
        + `Refs ${refs}/4 · Shadow ${samples}/15${samples ? ` (${pct}%)` : ""} · <b>${grad ? "GRADUATED" : "TRAINING"}</b></div>`;
    }
    return `<div class="faces-card" data-cam="${this._esc(camera_entity || "")}">
      <div class="faces-thumb" title="Click to enlarge">${thumb}${badge}${srcChip}</div>
      ${labelCtl}
      <div class="faces-card-name">${safe}</div>
      <div class="faces-card-meta">${meta.join(" · ")}</div>
      ${trainChip}
      ${acts ? `<div class="faces-card-act">${acts}</div>` : ""}
      ${refCtl ? `<div class="faces-card-ref">${refCtl}</div>` : ""}
      ${snapCtl}
    </div>`;
  }

  // Lazily fetch a camera frame for a face card, caching per camera so multiple
  // cards sharing a camera don't each hit the backend. Leaves the initial
  // placeholder in place when no frame is available.
  // The camera last chosen in a Faces "Snapshot now" dropdown, remembered
  // per-browser so it survives the panel's periodic re-render and reopen (#394).
  _facesSnapCam() {
    try { return window.localStorage.getItem("jarvis_faces_snap_cam") || ""; }
    catch (_) { return ""; }
  }

  _setFacesSnapCam(entity) {
    try {
      if (entity) window.localStorage.setItem("jarvis_faces_snap_cam", entity);
    } catch (_) { /* per-browser convenience; safe to ignore */ }
  }

  // Lazily pull a private recognition-time face snapshot over the authenticated
  // websocket (NOT a public /local URL) and show it as the card thumbnail (#751).
  // Falls back to enrolled reference or live camera frame if the file is missing.
  async _loadFacePinnedSnap(key, img) {
    if (!key || !img || !this._hass) return;
    this._facePinnedSnaps = this._facePinnedSnaps || {};
    const k = String(key);
    const cached = this._facePinnedSnaps[k];
    const show = (dataUrl) => {
      if (!dataUrl || !img.isConnected) return;
      img.src = dataUrl;
      img.style.display = "";
      const ph = img.parentElement?.querySelector(".faces-thumb-ph");
      if (ph) ph.style.display = "none";
    };
    const fallback = () => {
      if (!img.isConnected) return;
      const fbRef = img.getAttribute("data-faces-fb-ref");
      const fbCam = img.getAttribute("data-faces-fb-cam");
      if (fbRef) this._loadFaceReference(fbRef, img);
      else if (fbCam) this._loadFaceSnap(fbCam, img);
    };
    if (cached === null) { fallback(); return; }
    if (typeof cached === "string") { show(cached); return; }
    try {
      const res = await this._hass.callWS({ type: "jarvis/face_snapshot", key: k });
      if (res?.image) {
        this._facePinnedSnaps[k] = res.image;
        show(res.image);
      } else {
        this._facePinnedSnaps[k] = null;
        fallback();
      }
    } catch (_) {
      this._facePinnedSnaps[k] = null;
      fallback();
    }
  }

  // Lazily pull an enrolled reference photo (served inline over the
  // authenticated websocket — it is NOT a public /local URL) and show it as the
  // card thumbnail. Cached per name for the panel's lifetime (#394).
  async _loadFaceReference(name, img) {
    if (!name || !img || !this._hass) return;
    this._faceRefs = this._faceRefs || {};
    const key = String(name);
    const cached = this._faceRefs[key];
    const show = (dataUrl) => {
      if (!dataUrl || !img.isConnected) return;
      img.src = dataUrl;
      img.style.display = "";
      const ph = img.parentElement?.querySelector(".faces-thumb-ph");
      if (ph) ph.style.display = "none";
    };
    if (cached === null) return;            // known-empty, don't refetch
    if (typeof cached === "string") { show(cached); return; }
    try {
      const res = await this._hass.callWS({ type: "jarvis/face_reference", name: key });
      if (res?.image) {
        this._faceRefs[key] = res.image;
        show(res.image);
      } else {
        this._faceRefs[key] = null;
      }
    } catch (_) {
      this._faceRefs[key] = null;            // leave the placeholder
    }
  }

  async _loadFaceSnap(cameraEntity, img) {
    if (!cameraEntity || !img || !this._hass) return;
    this._faceSnaps = this._faceSnaps || {};
    const cached = this._faceSnaps[cameraEntity];
    const show = (dataUrl) => {
      if (!dataUrl || !img.isConnected) return;
      img.src = dataUrl;
      img.style.display = "";
      const ph = img.parentElement?.querySelector(".faces-thumb-ph");
      if (ph) ph.style.display = "none";
    };
    if (cached === null) return;            // known-empty, don't refetch
    if (typeof cached === "string") { show(cached); return; }
    try {
      const res = await this._hass.callWS({ type: "jarvis/camera_snapshot", entity_id: cameraEntity });
      if (res?.image) {
        const url = `data:image/jpeg;base64,${res.image}`;
        this._faceSnaps[cameraEntity] = url;
        show(url);
      } else {
        this._faceSnaps[cameraEntity] = null;
      }
    } catch (_) {
      this._faceSnaps[cameraEntity] = null;  // leave the placeholder
    }
  }

  _facesAge(secs) {
    const s = Number(secs);
    if (!isFinite(s) || s < 0 || s >= 1e8) return "";
    if (s < 60) return `${Math.round(s)}s ago`;
    if (s < 3600) return `${Math.round(s / 60)}m ago`;
    return `${Math.round(s / 3600)}h ago`;
  }

  async _fetchMode() {
    if (!this._hass) return;
    try {
      this._mode = await this._hass.callWS({ type: "jarvis/mode", action: "status" });
    } catch (_) {
      this._mode = { error: true };
    }
    this._renderMode();
  }

  _renderMode() {
    const grid = this.shadowRoot?.getElementById("mode-grid");
    const activeEl = this.shadowRoot?.getElementById("mode-active");
    const descEl = this.shadowRoot?.getElementById("mode-desc");
    if (!grid) return;
    const m = this._mode || {};
    if (m.error) {
      grid.innerHTML = `<div class="mmwave-empty">Couldn't load modes — restart Home Assistant after updating.</div>`;
      if (activeEl) activeEl.textContent = "—";
      return;
    }
    const active = m.active || "normal";
    if (activeEl) activeEl.innerHTML = `<span class="mode-active-tag">${this._esc(active.toUpperCase())}</span>`;
    if (descEl && m.description) descEl.textContent = m.description;
    const avail = m.available || [];
    grid.innerHTML = avail.map(mo =>
      `<button class="mode-chip ${mo.name === active ? "mode-chip-on" : ""}" data-mode="${this._esc(mo.name)}" title="${this._esc(mo.description || "")}">${this._esc(mo.name)}</button>`
    ).join("");
    grid.querySelectorAll(".mode-chip").forEach(btn => {
      btn.addEventListener("click", async () => {
        const mode = btn.dataset.mode;
        if (!this._hass || mode === active) return;
        grid.querySelectorAll(".mode-chip").forEach(b => b.disabled = true);
        try {
          await this._hass.callWS({ type: "jarvis/mode", action: "set", mode });
          this._toast(`✓ ${mode} mode`, "ok");
          await this._fetchMode();
        } catch (err) {
          this._toast(`✗ ${err?.message || err}`, "err");
          grid.querySelectorAll(".mode-chip").forEach(b => b.disabled = false);
        }
      });
    });
  }

  _wireMode() {
    this._fetchMode();
  }

  // ── System Diagnostics — core service health (v7.94.0) ──
  async _fetchDiagnostics() {
    if (!this._hass) return;
    try {
      this._diag = await this._hass.callWS({ type: "jarvis/diagnostics" });
    } catch (_) {
      this._diag = { error: true };
    }
    try {
      this._calib = await this._hass.callWS({ type: "jarvis/get_calibration" });
    } catch (_) {
      this._calib = null;
    }
    this._renderDiagnostics();
  }

  _renderDiagnostics() {
    const body = this.shadowRoot?.getElementById("diag-body");
    const overallEl = this.shadowRoot?.getElementById("diag-overall");
    if (!body) return;
    const d = this._diag || {};
    if (d.error) {
      body.innerHTML = `<div class="mmwave-empty">Couldn't run diagnostics — restart Home Assistant after updating.</div>`;
      if (overallEl) overallEl.textContent = "—";
      return;
    }
    const cls = (st) => ({ ok: "diag-ok", warn: "diag-warn", idle: "diag-idle", down: "diag-down", off: "diag-off" }[st] || "diag-off");
    const label = (st) => ({ ok: "OK", warn: "WARN", idle: "IDLE", down: "DOWN", off: "OFF" }[st] || "?");
    if (overallEl) {
      const ov = d.overall || "off";
      overallEl.innerHTML = `<span class="${cls(ov)}">${(d.summary || ov).toUpperCase()}</span>`;
    }
    const svcs = d.services || [];
    body.innerHTML = `<div class="diag-list">` + svcs.map(s =>
      // #717 audit round 3: status dot leads the row (right at the start,
      // next to the service name); the OK/WARN status stays on the right.
      `<div class="diag-row">
         <div class="diag-row-head"><span class="diag-dot ${cls(s.status)}">◉</span><span class="diag-name">${this._esc(s.name)}</span><span class="diag-st ${cls(s.status)}">${label(s.status)}</span></div>
         <div class="diag-detail">${this._esc(s.detail || "")}</div>
       </div>`
    ).join("") + `</div>` + this._renderCalibration();
  }

  _renderCalibration() {
    const c = this._calib || {};
    const cal = c.calibration || {};
    const ib = c.interruption_budget || {};
    const top = `margin-top:14px;padding-top:12px;border-top:1px solid rgba(120,160,220,0.15)`;
    if (!cal.n) {
      return `<div style="${top}">
        <div style="font-weight:600;margin-bottom:6px">Judgment calibration</div>
        <div class="diag-detail">No judged decisions yet — this appears once JARVIS's decisions accrue outcomes.</div></div>`;
    }
    const pct = (v) => v == null ? "—" : Math.round(v * 100) + "%";
    const bars = (cal.bins || []).filter(b => b.count > 0).map(b => {
      const w = Math.round((b.good_rate ?? 0) * 100);
      return `<div style="display:flex;align-items:center;gap:8px;margin:3px 0;font-size:12px">
        <span style="width:74px;color:#9fb3d0">${pct(b.lo)}–${pct(b.hi)}</span>
        <span style="flex:1;height:8px;background:rgba(120,160,220,0.15);border-radius:4px;overflow:hidden">
          <span style="display:block;height:100%;width:${w}%;background:#5aa0ff"></span></span>
        <span style="width:104px;text-align:right;color:#c8d6ea">${pct(b.good_rate)} good · n=${b.count}</span>
      </div>`;
    }).join("");
    const budgetLine = ib.judged
      ? `Interruption budget: <b>${this._esc(ib.assessment || "")}</b> — ${pct(ib.unwelcome_rate)} of ${ib.judged} recent decisions dismissed (cap ×${ib.multiplier ?? 1}).`
      : `Interruption budget: no recent judged decisions.`;
    const st = c.suggestion_threshold;
    let suggestLine = "";
    if (st && Math.abs(st.learned_delta || 0) > 0.001) {
      const dir = st.learned_delta > 0 ? "raised" : "lowered";
      suggestLine = `<div class="diag-detail" style="margin-top:4px">Suggestion bar ${dir} to ${pct(st.effective)} (from ${pct(st.base)}) based on recent usefulness.</div>`;
    }
    return `<div style="${top}">
      <div style="font-weight:600;margin-bottom:6px">Judgment calibration
        <span style="font-weight:400;color:#8496b0;font-size:11px">Brier ${cal.brier ?? "—"} · ECE ${cal.ece ?? "—"} · n=${cal.n}</span></div>
      ${bars}
      <div class="diag-detail" style="margin-top:8px">${budgetLine}</div>
      ${suggestLine}
    </div>`;
  }

  _wireDiagnostics() {
    this._fetchDiagnostics();
    const btn = this.shadowRoot?.getElementById("diag-refresh");
    btn?.addEventListener("click", async () => {
      if (!this._hass) return;
      btn.disabled = true;
      const orig = btn.textContent;
      btn.textContent = "⟳ CHECKING…";
      try { await this._fetchDiagnostics(); }
      finally { btn.disabled = false; btn.textContent = orig; }
    });

    // Download the full diagnostics dump straight from the panel. This goes over
    // the authenticated websocket and builds the file in the browser, so it never
    // depends on HA's own "Download diagnostics" endpoint (which can choke on a
    // value its JSON serializer rejects). The backend payload is already
    // credential-redacted and JSON-safe. (v9.78.0)
    const dl = this.shadowRoot?.getElementById("diag-download");
    dl?.addEventListener("click", async () => {
      if (!this._hass) return;
      dl.disabled = true;
      const orig = dl.textContent;
      dl.textContent = "⬇ BUILDING…";
      try {
        const data = await this._hass.callWS({ type: "jarvis/download_diagnostics" });
        const text = JSON.stringify(data, null, 2);
        const blob = new Blob([text], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
        a.href = url;
        a.download = `jarvis-diagnostics-${stamp}.json`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        this._toast("✓ Diagnostics downloaded", "ok");
      } catch (err) {
        this._toast(`✗ Diagnostics download failed — ${err?.message || err}`, "err");
      } finally {
        dl.disabled = false; dl.textContent = orig;
      }
    });

    // Export the MCU certification soak evidence — one metrics-only, PII-scrubbed
    // JSON file for an M23 soak and the certification sign-off. Same browser-side
    // build-and-download path as the diagnostics dump; the backend payload is
    // already scrubbed and JSON-safe.
    const soak = this.shadowRoot?.getElementById("soak-export");
    soak?.addEventListener("click", async () => {
      if (!this._hass) return;
      soak.disabled = true;
      const orig = soak.textContent;
      soak.textContent = "⬇ BUILDING…";
      try {
        const data = await this._hass.callWS({ type: "jarvis/soak_export" });
        const text = JSON.stringify(data, null, 2);
        const blob = new Blob([text], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
        a.href = url;
        a.download = `jarvis-soak-evidence-${stamp}.json`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        this._toast("✓ Soak evidence exported", "ok");
      } catch (err) {
        this._toast(`✗ Soak export failed — ${err?.message || err}`, "err");
      } finally {
        soak.disabled = false; soak.textContent = orig;
      }
    });
  }

  // ── Multi-Hazard Monitor — v7.94.0 ──
  // ── Scheduled briefings — v7.94.0 ──
  _wireBriefings() {
    const btn = this.shadowRoot?.getElementById("brief-now");
    btn?.addEventListener("click", async () => {
      if (!this._hass) return;
      // Silent-until-configured: a briefing with no announcement speakers set
      // won't play, so tell the user where to set them instead of firing quietly.
      const cfg = this._liveData?.config || {};
      const spk = cfg.announcement_speakers;
      const hasTargets = (Array.isArray(spk) && spk.length > 0) || !!cfg.broadcast_group;
      if (!hasTargets) {
        this._toast("No announcement speakers set \u2014 choose them in Settings \u2192 Announcement Speakers", "err");
        return;
      }
      btn.disabled = true;
      const orig = btn.textContent;
      btn.textContent = "\u25b6 BRIEFING\u2026";
      try {
        await this._hass.callService("jarvis", "briefing", { announce: true });
        this._toast("\u2713 briefing requested", "ok");
      } catch (err) {
        this._toast(`\u2717 ${err?.message || err}`, "err");
      } finally {
        btn.disabled = false; btn.textContent = orig;
      }
    });
  }

  async _wireHazard() {
    const loc = this.shadowRoot?.getElementById("haz-loc");
    const overall = this.shadowRoot?.getElementById("hazard-overall");
    try {
      const st = await this._hass?.callWS({ type: "jarvis/hazard", action: "status" });
      if (st) {
        if (overall) overall.textContent = st.enabled ? "ON" : "OFF";
        if (loc) {
          if (st.center) {
            loc.textContent = st.using_override
              ? `Location: override ${st.center[0]}, ${st.center[1]}.`
              : `Location: home ${st.center[0]}, ${st.center[1]}.`;
          } else {
            loc.textContent = "Location: no home coordinates set in Home Assistant.";
          }
        }
      }
    } catch (_) {}

    const btn = this.shadowRoot?.getElementById("haz-scan");
    const body = this.shadowRoot?.getElementById("haz-body");
    btn?.addEventListener("click", async () => {
      if (!this._hass) return;
      btn.disabled = true;
      const orig = btn.textContent;
      btn.textContent = "⟳ SCANNING…";
      if (body) body.innerHTML = `<div class="mmwave-empty">Checking USGS, NWS, and NASA EONET…</div>`;
      try {
        const res = await this._hass.callWS({ type: "jarvis/hazard", action: "scan" });
        if (body) body.innerHTML = this._renderHazardScan(res);
      } catch (err) {
        if (body) body.innerHTML = `<div class="mmwave-empty">Scan failed: ${this._esc(err?.message || String(err))}</div>`;
      } finally {
        btn.disabled = false; btn.textContent = orig;
      }
    });
  }

  _renderHazardScan(res) {
    if (!res || res.ok === false) {
      return `<div class="mmwave-empty">${this._esc(res?.error || "No location configured.")}</div>`;
    }
    const q = res.earthquakes || [], w = res.weather || [], d = res.disasters || [];
    if (!q.length && !w.length && !d.length) {
      return `<div class="haz-clear">✓ All clear near ${res.center ? res.center[0] + ", " + res.center[1] : "home"} — no active earthquakes, severe weather, or disasters.</div>`;
    }
    let html = "";
    for (const e of q) {
      const mag = (typeof e.mag === "number") ? `M${e.mag.toFixed(1)}` : "M?";
      html += `<div class="haz-item"><span class="haz-badge haz-quake">${mag}</span> ${this._esc(e.place)} — ${e.dist_km} km away</div>`;
    }
    for (const e of w) {
      html += `<div class="haz-item"><span class="haz-badge haz-wx">${this._esc(e.severity)}</span> ${this._esc(e.event)}${e.area ? " — " + this._esc(e.area) : ""}</div>`;
    }
    for (const e of d) {
      html += `<div class="haz-item"><span class="haz-badge haz-dis">${this._esc(e.category)}</span> ${this._esc(e.title)} — ${e.dist_km} km away</div>`;
    }
    return html;
  }

  // ── Document Library (RAG) — v7.94.0 ──
  async _fetchDocLibrary() {
    if (!this._hass) return;
    try {
      this._docLib = await this._hass.callWS({ type: "jarvis/documents", action: "status" });
    } catch (_) {
      this._docLib = { error: true };
    }
    this._renderDocLibrary();
  }

  _renderDocLibrary() {
    const body = this.shadowRoot?.getElementById("doclib-body");
    const statusEl = this.shadowRoot?.getElementById("doclib-status");
    if (!body) return;
    const d = this._docLib || {};
    if (d.error) {
      body.innerHTML = `<div class="mmwave-empty">Couldn't reach the library — restart Home Assistant after updating, then reopen.</div>`;
      if (statusEl) statusEl.textContent = "—";
      return;
    }
    const backend = d.chroma ? "VECTOR" : d.fts ? "KEYWORD" : "NONE";
    if (statusEl) statusEl.textContent = `${backend} · ${d.chunk_count || 0} chunks`;
    const sources = d.sources || [];
    if (!sources.length) {
      body.innerHTML = `<div class="mmwave-empty">No documents ingested yet. Add PDF/.txt/.md files to <code>/config/jarvis/documents</code> and press Ingest.${d.chroma ? "" : " (Vector search needs ChromaDB; keyword fallback is active.)"}</div>`;
      return;
    }
    body.innerHTML = `<div class="doclib-list">` + sources.map(s =>
      `<div class="doclib-row"><span class="doclib-name">${this._esc(s.source)}</span><span class="doclib-row-r"><span class="doclib-chunks">${s.chunks} chunks</span><button class="doclib-del" data-src="${this._esc(s.source)}" title="Remove document">✕</button></span></div>`
    ).join("") + `</div>`;
    // wire delete buttons
    body.querySelectorAll(".doclib-del").forEach(btn => {
      btn.addEventListener("click", async () => {
        const src = btn.getAttribute("data-src");
        if (!src || !this._hass) return;
        if (!window.confirm(this._t('Remove "{t}" from the library? This deletes the file and its indexed chunks.', { t: src }))) return;
        try {
          await this._hass.callWS({ type: "jarvis/documents", action: "delete", filename: src });
          this._toast(`✓ removed ${src}`, "ok");
          await this._fetchDocLibrary();
        } catch (err) {
          this._toast(`✗ delete — ${err?.message || err}`, "err");
        }
      });
    });
  }

  _renderDocSearch(hits) {
    const body = this.shadowRoot?.getElementById("doclib-body");
    if (!body) return;
    if (!hits || !hits.length) {
      body.innerHTML = `<div class="mmwave-empty">No matches. Try different words, or ingest more documents.</div>`;
      return;
    }
    body.innerHTML = `<div class="doclib-list">` + hits.map(h => {
      const score = (h.score != null) ? ` · ${Math.round(h.score * 100)}%` : "";
      const excerpt = (h.text || "").slice(0, 220);
      return `<div class="doclib-hit"><div class="doclib-hit-src">${this._esc(h.source || "?")}${score}</div><div class="doclib-hit-txt">${this._esc(excerpt)}${h.text && h.text.length > 220 ? "…" : ""}</div></div>`;
    }).join("") + `</div>`;
  }

  _wireDocLibrary() {
    this._fetchDocLibrary();
    this._fetchVectorBackend();
    this._wireVectorBackend();
    const ingestBtn = this.shadowRoot?.getElementById("doclib-ingest");
    ingestBtn?.addEventListener("click", async () => {
      if (!this._hass) return;
      ingestBtn.disabled = true;
      const orig = ingestBtn.textContent;
      ingestBtn.textContent = "⟳ INGESTING…";
      try {
        const res = await this._hass.callWS({ type: "jarvis/documents", action: "ingest" });
        this._toast(`✓ ingested ${res.files_ingested || 0} file(s), ${res.total_chunks || 0} chunks`, "ok");
        await this._fetchDocLibrary();
      } catch (err) {
        this._toast(`✗ ingest — ${err?.message || err}`, "err");
      } finally {
        ingestBtn.disabled = false;
        ingestBtn.textContent = orig;
      }
    });
    const q = this.shadowRoot?.getElementById("doclib-q");
    q?.addEventListener("keydown", async (ev) => {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      const query = q.value.trim();
      if (!query || !this._hass) { this._fetchDocLibrary(); return; }
      try {
        const res = await this._hass.callWS({ type: "jarvis/documents", action: "search", query });
        this._renderDocSearch(res?.results || []);
      } catch (err) {
        this._toast(`✗ search — ${err?.message || err}`, "err");
      }
    });

    // ── upload (file → base64 → WS) ──
    const upBtn = this.shadowRoot?.getElementById("doclib-upload-btn");
    const fileInput = this.shadowRoot?.getElementById("doclib-file");
    upBtn?.addEventListener("click", () => fileInput?.click());
    fileInput?.addEventListener("change", async () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file || !this._hass) return;
      if (file.size > 25 * 1024 * 1024) {
        this._toast("✗ file exceeds 25MB", "err");
        fileInput.value = ""; return;
      }
      upBtn.disabled = true;
      const orig = upBtn.textContent;
      upBtn.textContent = "⬆ UPLOADING…";
      try {
        const b64 = await new Promise((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve(String(r.result).split(",")[1] || "");
          r.onerror = () => reject(new Error("read failed"));
          r.readAsDataURL(file);
        });
        const res = await this._hass.callWS({ type: "jarvis/documents", action: "upload", filename: file.name, content: b64 });
        if (res.ok) {
          this._toast(`✓ uploaded ${res.filename} — ${res.chunks || 0} chunks${res.embedded ? `, ${res.embedded} embedded` : ""}`, "ok");
          await this._fetchDocLibrary();
        } else {
          this._toast(`✗ upload — ${res.error || "failed"}`, "err");
        }
      } catch (err) {
        this._toast(`✗ upload — ${err?.message || err}`, "err");
      } finally {
        upBtn.disabled = false;
        upBtn.textContent = orig;
        fileInput.value = "";
      }
    });

    // ── watch folders (config field + scan button) ──
    const watchField = this.shadowRoot?.getElementById("doclib-watch");
    if (watchField && this._hass) {
      // prefill from config
      this._hass.callWS({ type: "jarvis/get_panel_data" }).then(pd => {
        const wf = pd?.config?.document_watch_folders;
        if (wf && !watchField.value) watchField.value = Array.isArray(wf) ? wf.join("\n") : wf;
      }).catch(() => {});
      const saveWatch = async () => {
        try {
          await this._hass.callWS({ type: "jarvis/update_config", key: "document_watch_folders", value: watchField.value.trim() });
        } catch (_) {}
      };
      watchField.addEventListener("blur", saveWatch);
    }
    const scanBtn = this.shadowRoot?.getElementById("doclib-scan");
    scanBtn?.addEventListener("click", async () => {
      if (!this._hass) return;
      // persist the field first so the scan sees current folders
      if (watchField) {
        try { await this._hass.callWS({ type: "jarvis/update_config", key: "document_watch_folders", value: watchField.value.trim() }); } catch (_) {}
      }
      scanBtn.disabled = true;
      const orig = scanBtn.textContent;
      scanBtn.textContent = "⟳ SCANNING…";
      try {
        const res = await this._hass.callWS({ type: "jarvis/documents", action: "scan_watch" });
        if (res.watched === 0) {
          this._toast("no watch folders configured", "err");
        } else {
          this._toast(`✓ scanned ${res.watched} folder(s) — ${res.new_files || 0} new document(s)`, "ok");
          await this._fetchDocLibrary();
        }
      } catch (err) {
        this._toast(`✗ scan — ${err?.message || err}`, "err");
      } finally {
        scanBtn.disabled = false;
        scanBtn.textContent = orig;
      }
    });
  }

  // ── Optional ChromaDB vector backend — v7.94.0 ──
  async _fetchVectorBackend() {
    if (!this._hass) return;
    try {
      this._vecbk = await this._hass.callWS({ type: "jarvis/semantic_search", action: "status" });
    } catch (_) {
      this._vecbk = { error: true };
    }
    this._renderVectorBackend();
  }

  _renderVectorBackend() {
    const stateEl = this.shadowRoot?.getElementById("vecbk-state");
    const hintEl = this.shadowRoot?.getElementById("vecbk-hint");
    const btn = this.shadowRoot?.getElementById("vecbk-toggle");
    if (!stateEl) return;
    const v = this._vecbk || {};
    if (v.error) { stateEl.textContent = "—"; if (btn) btn.style.display = "none"; return; }

    if (v.enabled) {
      stateEl.innerHTML = `<span class="vecbk-on">◉ SEMANTIC (Ollama)</span>`;
      if (hintEl) hintEl.textContent =
        `Meaning-based matching via Ollama ${v.model || "nomic-embed-text"}${v.vector_count ? ` · ${v.vector_count} vectors` : " · re-ingest to embed your documents"}.`;
      if (btn) { btn.style.display = ""; btn.textContent = "✕ DISABLE SEMANTIC SEARCH"; btn.dataset.mode = "disable"; }
    } else if (!v.ollama_configured) {
      stateEl.innerHTML = `<span class="vecbk-off">KEYWORD (FTS)</span>`;
      if (hintEl) hintEl.textContent =
        "Works everywhere with no setup. Semantic search needs an Ollama host — set the LLM base URL (llm_base_url) to your Ollama server and pull an embed model (ollama pull nomic-embed-text).";
      if (btn) btn.style.display = "none";
    } else {
      stateEl.innerHTML = `<span class="vecbk-off">KEYWORD (FTS)</span>`;
      if (hintEl) hintEl.textContent =
        `Enable semantic search to match on meaning, using your Ollama server (${v.model || "nomic-embed-text"}). No install, no ChromaDB — embeddings run on Ollama. Re-ingest afterward to embed existing docs.`;
      if (btn) { btn.style.display = ""; btn.textContent = "⬆ ENABLE SEMANTIC SEARCH"; btn.dataset.mode = "enable"; }
    }
  }

  _wireVectorBackend() {
    const btn = this.shadowRoot?.getElementById("vecbk-toggle");
    btn?.addEventListener("click", async () => {
      if (!this._hass) return;
      const mode = btn.dataset.mode || "enable";
      if (mode === "disable") {
        try {
          await this._hass.callWS({ type: "jarvis/semantic_search", action: "disable" });
          this._toast("✓ semantic search disabled — keyword active", "ok");
          await this._fetchVectorBackend();
        } catch (err) { this._toast(`✗ ${err?.message || err}`, "err"); }
        return;
      }
      btn.disabled = true;
      const orig = btn.textContent;
      btn.textContent = "⬆ CHECKING OLLAMA…";
      try {
        const res = await this._hass.callWS({ type: "jarvis/semantic_search", action: "enable" });
        if (res.ok) {
          this._toast(`✓ semantic search on (Ollama ${res.model}, ${res.dim}-dim) — re-ingest to embed docs`, "ok");
        } else {
          this._toast(`⚠ enabled, but Ollama isn't ready: ${res.error || "unreachable"}`, "err");
        }
        await this._fetchVectorBackend();
        this._fetchDocLibrary();
      } catch (err) {
        this._toast(`✗ ${err?.message || err}`, "err");
      } finally {
        btn.disabled = false;
        if (btn.textContent === "⬆ CHECKING OLLAMA…") btn.textContent = orig;
      }
    });
  }

  _rerenderCameraSettings() {
    const host = this.shadowRoot?.querySelector("#camset-body");
    if (!host) return;
    host.innerHTML = this._renderCameraSettings(this._data());
    this._wireCameraSettings();
  }

  _wireCameraSettings() {
    // Camera on/off toggles — choose which cameras JARVIS uses (v7.94.0).
    const applyDisabled = async (next, msg) => {
      try {
        await this._hass.callWS({ type: "jarvis/update_config", key: "disabled_cameras", value: JSON.stringify(next) });
        if (this._liveData && this._liveData.config) {
          this._liveData.config.disabled_cameras = next;
          const off = new Set(next);
          (this._liveData.config.cameras || []).forEach(c => { c.enabled = !off.has(c.entity_id); });
        }
        this._rerenderCameraSettings();
        this._toast(msg, "ok");
      } catch (err) { this._toast("\u2717 " + (err?.message || err), "err"); }
    };
    const curDisabled = () => {
      const v = (this._data().config || {}).disabled_cameras;
      return Array.isArray(v) ? v.slice() : [];
    };
    this.shadowRoot.querySelectorAll(".cam-enable-toggle[data-cam]").forEach(btn => {
      btn.addEventListener("click", () => {
        const cam = btn.getAttribute("data-cam"), cur = curDisabled(), isOff = cur.includes(cam);
        applyDisabled(isOff ? cur.filter(c => c !== cam) : [...cur, cam], isOff ? "Camera enabled" : "Camera disabled");
      });
    });
    const enAll = this.shadowRoot.querySelector("#cam-enable-all");
    if (enAll) enAll.addEventListener("click", () => applyDisabled([], "All cameras enabled"));
    const disAll = this.shadowRoot.querySelector("#cam-disable-all");
    if (disAll) disAll.addEventListener("click", () =>
      applyDisabled(((this._data().config || {}).cameras || []).map(c => c.entity_id), "All cameras disabled"));

    // Name inputs: save on Enter or blur, only when changed. The settings
    // tab skips poll re-renders, so typing is never wiped mid-edit.
    this.shadowRoot.querySelectorAll(".camset-name").forEach(input => {
      input.dataset.saved = input.value;
      const save = async () => {
        const entity = input.getAttribute("data-cam");
        const name = input.value;
        if (name === input.dataset.saved) return;      // unchanged — no call
        try {
          const res = await this._hass.callWS({
            type: "jarvis/rename_camera", entity_id: entity, name,
          });
          input.dataset.saved = name;
          if (this._liveData?.config) {
            this._liveData.config.camera_names = res?.camera_names || {};
            if (Array.isArray(res?.cameras)) {
              this._liveData.config.cameras = res.cameras;
              this._cams = res.cameras;
            }
          }
          this._toast(`✓ ${name.trim() ? `renamed to "${name.trim()}"` : "name reverted"}`, "ok");
        } catch (err) {
          this._toast(`✗ rename — ${err?.message || err}`, "err");
        }
      };
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") { ev.preventDefault(); input.blur(); }
      });
      input.addEventListener("blur", save);
    });

    // Location chips: instant save, row-local refresh.
    this.shadowRoot.querySelectorAll(".camset-row .cam-loc-chip").forEach(chipEl => {
      chipEl.addEventListener("click", async () => {
        const entity = chipEl.getAttribute("data-cam");
        const m = chipEl.getAttribute("data-loc");
        chipEl.disabled = true;
        try {
          const res = await this._hass.callWS({
            type: "jarvis/camera_location", entity_id: entity, mode: m,
          });
          if (Array.isArray(res?.cameras) && this._liveData?.config) {
            this._liveData.config.cameras = res.cameras;
            this._cams = res.cameras;
          }
          const fresh = (this._cams || []).find(c => c.entity_id === entity);
          const resolved = fresh && fresh.outdoor ? "outdoor" : "indoor";
          // entity_ids are [a-z0-9._] — safe raw inside a quoted attribute
          // selector; CSS.escape isn't guaranteed in every embedding.
          const row = this.shadowRoot.querySelector(`.camset-row[data-cam="${entity}"]`);
          row?.querySelectorAll(".cam-loc-chip").forEach(c => {
            c.classList.toggle("active", c.getAttribute("data-loc") === m);
            if (c.getAttribute("data-loc") === "auto") c.textContent = `AUTO (${resolved})`;
            c.disabled = false;
          });
          this._toast(`✓ ${this._camName(entity)} → ${m === "auto" ? `auto (${resolved})` : m}`, "ok");
        } catch (err) {
          this._toast(`✗ location — ${err?.message || err}`, "err");
          chipEl.disabled = false;
        }
      });
    });
  }

  async _runCamDiagnostics() {
    const feed = this.shadowRoot?.getElementById("cam-feed");
    const btn = this.shadowRoot?.getElementById("cam-diag-btn");
    if (!feed || !this._hass) return;
    const existing = feed.querySelector(".cam-diag");
    if (existing) { existing.remove(); return; }   // toggle off
    const box = document.createElement("div");
    box.className = "cam-diag";
    box.innerHTML = `<div class="cam-diag-line">PROBING ${this._esc(this._activeCam || "—")} … may take up to ~30s (stream wake)</div>`;
    feed.appendChild(box);
    if (btn) btn.disabled = true;
    try {
      const res = await this._hass.callWS({
        type: "jarvis/camera_diagnostics", entity_id: this._activeCam || undefined,
      });
      const esc = (s) => this._esc(String(s == null ? "" : s));
      // What the TILE itself is showing right now — the client half of the story.
      const tileImg = feed.querySelector("img");
      let tileLine = `<b>TILE</b> mode=${esc(this._camMode)}`;
      if (tileImg && tileImg.naturalWidth > 0) {
        const luma = this._frameLuma(tileImg);
        tileLine += `  decoded ${tileImg.naturalWidth}×${tileImg.naturalHeight}`;
        if (luma !== null) {
          tileLine += luma <= 10
            ? `  <span class="cam-diag-bad">lum ${luma.toFixed(1)} — BLACK STREAM (decodes fine, shows nothing)</span>`
            : `  <span class="cam-diag-ok">lum ${luma.toFixed(1)}</span>`;
        }
      } else {
        tileLine += `  <span class="cam-diag-bad">no decoded pixels</span>`;
      }
      const plats = Object.entries(res?.platforms || {})
        .map(([p, n]) => `${esc(p)}×${n}`).join("  ") || "none";
      const lines = [];
      lines.push(`<div class="cam-diag-line">${tileLine}</div>`);
      // #650: no Nest cameras is normal — Reolink / Synology / ONVIF / generic
      // cameras all work — so don't cry wolf about Google Nest SDM credentials
      // when the user doesn't use Nest at all. Show a neutral N/A note instead of
      // a red error (the per-tier probe below reports the selected camera's real
      // health regardless of platform).
      const _nestNote = /nest/.test(plats)
        ? ""
        : "  <span class='cam-diag-hint'>— no Nest cameras (N/A)</span>";
      lines.push(`<div class="cam-diag-line"><b>HA CAMERAS</b> ${plats}${_nestNote}</div>`);
      const p = res?.probe;
      if (p) {
        lines.push(`<div class="cam-diag-line"><b>${esc(p.entity_id)}</b>  state=${esc(p.state)}  platform=${esc(p.platform || "?")}${p.attrs?.frontend_stream_type ? "  stream=" + esc(p.attrs.frontend_stream_type) : ""}</div>`);
        (p.tiers || []).forEach(([tier, detail]) => {
          const ok = /^OK/.test(String(detail));
          lines.push(`<div class="cam-diag-line">  ${esc(tier)}: <span class="${ok ? "cam-diag-ok" : "cam-diag-bad"}">${esc(detail)}</span></div>`);
        });
        lines.push(`<div class="cam-diag-line cam-diag-verdict">${esc(p.verdict || "")}${p.elapsed_ms != null ? `  (${p.elapsed_ms}ms)` : ""}</div>`);
      }
      lines.push(`<div class="cam-diag-line cam-diag-hint">tap DIAG again to close · verdict also logged to the Logs tab</div>`);
      box.innerHTML = lines.join("");
    } catch (err) {
      box.innerHTML = `<div class="cam-diag-line cam-diag-bad">DIAG failed — ${this._esc(String(err?.message || err))}. If this says unknown command, restart Home Assistant after updating.</div>`;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  _frameLuma(img) {
    // Mean luminance of the img's CURRENT frame via a small canvas, or null
    // if it can't be sampled (no pixels yet, no 2d context in the harness,
    // tainted canvas). Same-origin proxy URLs and data: URLs sample fine.
    try {
      if (!img || !img.naturalWidth) return null;
      const c = document.createElement("canvas");
      c.width = 32; c.height = 32;
      const ctx = c.getContext("2d");
      if (!ctx) return null;
      ctx.drawImage(img, 0, 0, 32, 32);
      const d = ctx.getImageData(0, 0, 32, 32).data;
      let sum = 0;
      for (let i = 0; i < d.length; i += 4) sum += (d[i] + d[i + 1] + d[i + 2]) / 3;
      return sum / (d.length / 4);
    } catch (_) { return null; }
  }

  _armCamWatchdog(entity, img, expectMode, ms) {
    if (this._camWatchdog) { clearTimeout(this._camWatchdog); }
    this._camWatchdog = setTimeout(() => {
      this._camWatchdog = null;
      if (this._activeCam !== entity || this._camMode !== expectMode) return;
      // v7.94.0: pixels alone don't prove a working tier — a Nest MJPEG can
      // decode a steady BLACK stream (naturalWidth > 0, nothing visible),
      // which defeated the original watchdog. Escalate on no-pixels OR a
      // near-black frame; an unsampleable frame gets the benefit of the doubt.
      if (img && img.naturalWidth > 0) {
        const luma = this._frameLuma(img);
        if (luma === null || luma > 10) return;   // real (or unverifiable) frame
      }
      if (expectMode === "stream") this._camFallback(entity);
      else if (expectMode === "still") this._camJarvisFallback(entity);
    }, ms);
  }

  _camFallback(entity) {
    // Nest/WebRTC cameras may not serve MJPEG — fall back to a refreshed still.
    if (entity !== this._activeCam) return;
    this._camMode = "still";
    const feed = this.shadowRoot?.getElementById("cam-feed");
    const img = feed && feed.querySelector("img");
    if (!img) return;
    const src = this._camSource(entity);
    const tok = this._camToken(src);
    const still = () => { img.src = `/api/camera_proxy/${src}?token=${encodeURIComponent(tok || "")}&_=${Date.now()}`; };
    still();
    if (!this._camStillTimer) this._camStillTimer = setInterval(() => { if (this._activeCam === entity) still(); }, 2000);
    // Stills can hang exactly like the stream tier — watchdog here too.
    this._armCamWatchdog(entity, img, "still", 5000);
  }

  _camJarvisFallback(entity) {
    // Last tier: frames through JARVIS's backend registry (Nest event media,
    // stream-wake) over WS. Slower cadence — stream-wake isn't free.
    if (entity !== this._activeCam) return;
    this._camMode = "jarvis";
    this._camModeByEntity[entity] = "jarvis";
    if (this._camStillTimer) { clearInterval(this._camStillTimer); this._camStillTimer = null; }
    if (this._camWatchdog) { clearTimeout(this._camWatchdog); this._camWatchdog = null; }
    const feed = this.shadowRoot?.getElementById("cam-feed");
    const img = feed && feed.querySelector("img");
    if (!img || !this._hass) return;
    const strip = this.shadowRoot?.querySelector("#cam-strip");
    if (strip) strip.innerHTML = `<span>SRC <b>${this._esc(this._camName(entity))}</b></span><span>JARVIS SNAPSHOT</span>`;
    const hint = (text) => {
      let d = feed.querySelector(".cam-none");
      if (!d) { d = document.createElement("div"); d.className = "cam-none"; feed.appendChild(d); }
      d.textContent = text;
      img.style.display = "none";
    };
    const shot = async () => {
      if (this._activeCam !== entity || this._camMode !== "jarvis") return;
      try {
        const res = await this._hass.callWS({ type: "jarvis/camera_snapshot", entity_id: entity });
        if (res?.image) {
          feed.querySelector(".cam-none")?.remove();
          img.style.display = "";
          img.src = `data:image/jpeg;base64,${res.image}`;
        } else {
          hint("NO FRAME — camera idle or unreachable. For Nest: verify the Google Nest integration is loaded and events are enabled.");
        }
      } catch (err) {
        // v7.94.0: don't swallow this — the most common cause is the WS
        // command not existing because HA wasn't restarted after updating.
        const m = String(err?.message || err?.code || err || "");
        hint(/unknown|not.*found|invalid.*type/i.test(m)
          ? "JARVIS SNAPSHOT UNAVAILABLE — restart Home Assistant to load the updated integration, then refresh."
          : `JARVIS SNAPSHOT ERROR — ${m.slice(0, 120)}`);
      }
    };
    shot();
    if (!this._camWsTimer) this._camWsTimer = setInterval(shot, 6000);
  }

  _selectCam(entity) {
    if (!entity) return;
    if (this._camStillTimer) { clearInterval(this._camStillTimer); this._camStillTimer = null; }
    this._activeCam = entity;
    this._manualCam = entity;
    this._camFocus = null;
    // Remember the explicit pick so it survives tab navigation / panel
    // re-creation (#231). Per-browser preference; safe to fail.
    try { window.localStorage.setItem("jarvis_active_cam", entity); } catch (_) {}
    this._renderCamSelector();
    this._renderCamQuality();
    this._renderCameraFeed();
  }

  // Domains whose changes actually move something on the dashboard (area
  // occupancy/lights, sparklines, lockdown, presence). Deliberately excludes
  // chatty domains the panel never displays (update, automation, etc.) so a
  // burst of unrelated HA activity can't trigger refreshes.
  static _REALTIME_DOMAINS = new Set([
    "light", "lock", "cover", "climate", "sensor", "binary_sensor",
    "person", "device_tracker", "alarm_control_panel",
  ]);

  async _subscribeStateEvents() {
    const conn = this._hass && this._hass.connection;
    if (!conn || this._stateSubs.length) return;  // subscribe once
    try {
      this._stateSubs.push(await conn.subscribeEvents(
        e => this._onStateChangedEvent(e.data || {}), "state_changed"));
    } catch (_) {}
  }

  _onStateChangedEvent(data) {
    const entityId = data.entity_id || "";
    const domain = entityId.split(".", 1)[0];
    if (!JarvisPanel._REALTIME_DOMAINS.has(domain)) return;
    this._scheduleRealtimeRefresh();
  }

  _scheduleRealtimeRefresh() {
    // Throttle with a trailing edge: refresh immediately if we haven't in a
    // while, otherwise coalesce a burst (e.g. a scene firing many entities
    // at once) into a single refresh at the end of the window — never more
    // than one fetch per window, never longer than one window's delay.
    const MIN_GAP_MS = 2000;
    const now = Date.now();
    const elapsed = now - this._lastRealtimeFetch;
    if (elapsed >= MIN_GAP_MS) {
      this._lastRealtimeFetch = now;
      this._fetchLiveData();
      return;
    }
    if (this._realtimeTrailing) return;
    this._realtimeTrailing = setTimeout(() => {
      this._realtimeTrailing = null;
      this._lastRealtimeFetch = Date.now();
      this._fetchLiveData();
    }, MIN_GAP_MS - elapsed);
  }

  async _subscribeCameraEvents() {
    const conn = this._hass && this._hass.connection;
    if (!conn || this._camSubs.length) return;  // subscribe once
    try {
      this._camSubs.push(await conn.subscribeEvents(e => this._onCamEvent(e.data || {}), "jarvis_camera_event"));
    } catch (_) {}
    try {
      this._camSubs.push(await conn.subscribeEvents(e => {
        const x = e.data || {};
        if (x.is_confident && x.camera_entity) {
          this._onCamEvent({ entity_id: x.camera_entity, label: x.name || "FACE", confidence: Math.round(x.confidence || 0) });
        }
      }, "jarvis_face_recognized"));
    } catch (_) {}
  }

  _onCamEvent(data) {
    const entity = data.entity_id;
    if (!entity) return;
    if (this._camStillTimer) { clearInterval(this._camStillTimer); this._camStillTimer = null; }
    if (!this._cams.find(c => c.entity_id === entity)) this._cams.push({ entity_id: entity, name: entity });
    this._manualCam = this._manualCam || this._activeCam;
    this._activeCam = entity;
    this._camFocus = { entity, label: data.label || "EVENT", conf: (data.confidence != null ? data.confidence : null) };
    this._lastCamKey = "";  // force the stream to re-attach to the event camera
    this._renderCamSelector();
    this._renderCameraFeed();
    this._toast(`◉ EVENT · ${entity.split(".").pop()} — camera focused`, "ok");
    if (this._camFocusTimer) clearTimeout(this._camFocusTimer);
    this._camFocusTimer = setTimeout(() => {
      this._camFocus = null;
      if (this._manualCam) { this._activeCam = this._manualCam; this._lastCamKey = ""; }
      this._renderCamSelector();
      this._renderCameraFeed();
    }, 25000);
  }

  _styles() {
    return `
<style>
  @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@400;500;600;700&family=JetBrains+Mono:wght@300;400;500&family=Rajdhani:wght@300;400;500;600;700&display=swap');

  :host {
    display: block;
    height: 100%;
    background-color: #060a13;
    background-image:
      linear-gradient(rgba(0, 242, 254, 0.022) 1px, transparent 1px),
      linear-gradient(90deg, rgba(0, 242, 254, 0.022) 1px, transparent 1px),
      radial-gradient(circle at 50% 0%, rgba(0, 242, 254, 0.05) 0%, transparent 50%),
      radial-gradient(circle at 100% 100%, rgba(10, 18, 36, 0.85) 0%, #060a13 100%);
    background-size: 44px 44px, 44px 44px, 100% 100%, 100% 100%;
    background-attachment: fixed;
    color: #e2e8f0;
    /* The panel is a dark surface. Declaring the scheme makes the browser render
       native form controls — above all the <option> popup of every <select> —
       in dark mode, so option lists aren't light-text-on-white. Without it the
       shadow root inherits the light scheme and native popups render light; that
       is why the appliance (#716) and faces (#717, desktop Firefox/Edge) dropdown
       lists were near-invisible. Fixes the whole class in one place; the explicit
       option colour pairs below stay as belt-and-suspenders for older engines. */
    color-scheme: dark;
    font-family: 'Space Grotesk', 'Rajdhani', 'Segoe UI', sans-serif;
    --bg:         #060a13;
    --bg-panel:   rgba(10, 18, 36, 0.45);
    --bg-elev:    rgba(14, 24, 44, 0.55);
    --line:       rgba(0, 242, 254, 0.12);
    --line-hot:   rgba(0, 242, 254, 0.35);
    --cyan:       #00f2fe;
    --cyan-dim:   #1fb6c9;
    --cyan-glow:  rgba(0, 242, 254, 0.45);
    --cyan-faint: rgba(0, 242, 254, 0.07);
    --amber:      #ffb454;
    --red:        #ff4d6d;
    --green:      #00f5a0;
    --purple:     #b48cff;
    --pink:       #ff6b9d;
    --text:       #e2e8f0;
    --text-dim:   #64748b;
    --text-faint: #334155;
    --font-display: 'Space Grotesk', 'Rajdhani', sans-serif;
    --font-body:    'Space Grotesk', 'Segoe UI', sans-serif;
    --font-mono:    'JetBrains Mono', 'Consolas', monospace;
    --radius:     8px;
    --radius-lg:  12px;
  }
  * { box-sizing: border-box; }
  *::-webkit-scrollbar { width: 4px; height: 4px; }
  *::-webkit-scrollbar-thumb { background: rgba(0, 242, 254, 0.14); border-radius: 2px; }
  *::-webkit-scrollbar-thumb:hover { background: rgba(0, 242, 254, 0.3); }
  *::-webkit-scrollbar-track { background: transparent; }

  .app {
    min-height: 100%;
    background: radial-gradient(ellipse at 50% 0%, rgba(0, 242, 254, 0.03) 0%, transparent 60%),
                radial-gradient(ellipse at 80% 100%, rgba(0, 100, 180, 0.02) 0%, transparent 50%),
                var(--bg);
    padding: 20px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    position: relative;
  }
  .app::before {
    content: '';
    position: absolute;
    inset: 0;
    background: repeating-linear-gradient(
      to bottom,
      transparent 0, transparent 3px,
      rgba(0, 242, 254, 0.008) 3px, rgba(0, 242, 254, 0.008) 4px
    );
    pointer-events: none;
    z-index: 0;
  }
  .app > * { position: relative; z-index: 1; }

  /* MASTHEAD */
  .masthead {
    display: grid;
    grid-template-columns: auto 1fr auto;
    align-items: center;
    gap: 24px;
    padding: 16px 20px;
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    background: var(--bg-panel);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
    position: relative;
    /* backdrop-filter makes the masthead its own stacking context, so the
       search dropdown's z-index only counted inside it and the tab bar below
       painted over the results: clicks hit a tab instead of the result. */
    z-index: 70;
  }
  .status-badge {
    font-family: var(--font-mono);
    font-size: 0.68rem;
    font-weight: 500;
    background: rgba(0, 245, 160, 0.05);
    border: 1px solid rgba(0, 245, 160, 0.3);
    padding: 3px 9px;
    border-radius: 4px;
    letter-spacing: 1px;
    color: var(--green);
    margin-left: 14px;
    vertical-align: middle;
    white-space: nowrap;
  }
  .status-badge.alert {
    background: rgba(255, 77, 109, 0.06);
    border-color: rgba(255, 77, 109, 0.4);
    color: var(--red);
    animation: ldpulse 1.6s infinite;
  }
  .masthead::before, .masthead::after {
    content: ''; position: absolute; width: 14px; height: 14px; border-color: var(--cyan);
  }
  .masthead::before { top: -1px; left: -1px; border-top: 2px solid; border-left: 2px solid; border-radius: var(--radius-lg) 0 0 0; }
  .masthead::after  { bottom: -1px; right: -1px; border-bottom: 2px solid; border-right: 2px solid; border-radius: 0 0 var(--radius-lg) 0; }

  .menu-btn {
    display: none;
    width: 40px; height: 40px;
    border-radius: 4px;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--text);
    cursor: pointer;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    padding: 0;
  }
  .menu-btn:hover { background: rgba(255,255,255,0.05); border-color: var(--cyan-dim); }
  .menu-btn svg { width: 22px; height: 22px; fill: currentColor; }

  .brand {
    display: flex;
    align-items: center;
    gap: 12px;
    font-family: var(--font-display);
    font-weight: 500;
    font-size: 19px;
    letter-spacing: 0.35em;
    color: var(--text);
  }
  .brand > span:not(.status-badge) {
    color: var(--cyan);
    text-shadow: 0 0 10px var(--cyan-glow);
    font-weight: 500;
  }
  .brand-logo {
    width: 38px;
    height: 38px;
    border-radius: 9px;
    flex: 0 0 auto;
    box-shadow: 0 0 16px var(--cyan-glow);
  }
  .brand span { color: var(--text-dim); font-weight: 400; }

  /* Lockdown toggle switch */
  .lockdown-toggle {
    display: inline-flex; align-items: center; gap: 8px;
    background: rgba(0,0,0,0.35);
    border: 1px solid var(--line-hot, #2a3f4a);
    padding: 5px 10px 5px 8px; border-radius: 999px; cursor: pointer;
    transition: border-color .2s ease, box-shadow .2s ease; white-space: nowrap;
    -webkit-tap-highlight-color: transparent;
  }
  .lockdown-toggle:hover { border-color: var(--cyan); }
  .lockdown-toggle:focus-visible { outline: none; border-color: var(--cyan); box-shadow: 0 0 0 2px rgba(0,242,254,0.35); }
  .ld-switch {
    position: relative; flex: 0 0 auto; box-sizing: border-box;
    width: 40px; height: 22px; border-radius: 999px;
    background: rgba(120,150,165,0.18);
    border: 1px solid var(--line-hot, #2a3f4a);
    transition: background .2s ease, border-color .2s ease, box-shadow .2s ease;
  }
  .ld-knob {
    position: absolute; top: 2px; left: 2px; box-sizing: border-box;
    width: 16px; height: 16px; border-radius: 50%;
    background: #7d97a6;
    transition: transform .2s ease, background .2s ease, box-shadow .2s ease;
  }
  .ld-label {
    font-family: var(--font-display); font-size: 12px; letter-spacing: 0.16em;
    color: var(--text-dim); transition: color .2s ease;
  }
  .ld-state {
    font-family: var(--font-mono); font-size: 9px; font-weight: 600; letter-spacing: 0.14em;
    color: var(--text-faint); transition: color .2s ease;
    /* issue #208: size to the actual state text ("OFF"/"ARMED") instead of
       reserving a fixed 34px — that reserved width was dead clickable space to
       the right of "OFF" that made the pill easy to toggle by accident. */
    min-width: 0;
  }
  /* armed */
  .lockdown-toggle.on { border-color: #ff5a5a; box-shadow: 0 0 18px rgba(255,60,60,0.30); }
  .lockdown-toggle.on .ld-switch {
    background: rgba(255,60,60,0.28); border-color: #ff6a6a;
    box-shadow: 0 0 10px rgba(255,60,60,0.45), inset 0 0 6px rgba(255,60,60,0.35);
  }
  .lockdown-toggle.on .ld-knob {
    transform: translateX(18px); background: #ff8080; box-shadow: 0 0 9px #ff5a5a;
  }
  .lockdown-toggle.on .ld-label { color: #ff9a9a; }
  .lockdown-toggle.on .ld-state { color: #ff6a6a; animation: ldpulse 1.6s ease-in-out infinite; }
  @keyframes ldpulse { 0%,100% { opacity: 1; } 50% { opacity: 0.4; } }

  .greeting {
    font-size: 15px;
    letter-spacing: 0.25em;
    text-transform: uppercase;
    color: var(--text-dim);
    text-align: center;
  }
  .greeting b { color: var(--text); font-weight: 500; margin-left: 0.4em; }

  .clock { text-align: right; font-family: var(--font-mono); }
  .clock .time {
    font-size: 26px;
    font-weight: 500;
    color: var(--cyan);
    letter-spacing: 0.12em;
    line-height: 1;
    text-shadow: 0 0 12px var(--cyan-glow);
  }
  .clock .date {
    font-size: 11px;
    color: var(--text-dim);
    letter-spacing: 0.3em;
    margin-top: 4px;
  }

  /* Right-hand masthead cluster: search · clock · lockdown */
  .masthead-right {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 16px;
  }

  /* Global search (issue #209) */
  .gsearch { position: relative; }
  .gsearch-input {
    width: 180px;
    max-width: 30vw;
    background: rgba(0,0,0,0.35);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 7px 12px;
    color: var(--text);
    font-family: var(--font-mono);
    font-size: 12px;
    letter-spacing: 0.04em;
    outline: none;
    transition: border-color .2s ease, box-shadow .2s ease, width .2s ease;
  }
  .gsearch-input::placeholder { color: var(--text-dim); }
  .gsearch-input:focus {
    border-color: var(--cyan);
    box-shadow: 0 0 0 2px rgba(0,242,254,0.18);
    width: 230px;
  }
  .gsearch-results {
    position: absolute;
    top: calc(100% + 6px);
    right: 0;
    width: 320px;
    max-width: 80vw;
    max-height: 60vh;
    overflow-y: auto;
    z-index: 60;
    background: var(--bg-panel, #0b1620);
    border: 1px solid var(--line);
    border-radius: 10px;
    box-shadow: 0 12px 40px rgba(0,0,0,0.55);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    padding: 6px;
  }
  .gs-group {
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: var(--text-dim);
    padding: 8px 8px 4px;
  }
  .gs-item {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 1px;
    width: 100%;
    text-align: left;
    background: transparent;
    border: none;
    border-radius: 7px;
    padding: 8px 10px;
    color: var(--text);
    font-size: 13px;
    cursor: pointer;
  }
  .gs-item:hover { background: rgba(0,242,254,0.08); }
  .gs-ent-name { color: var(--text); }
  .gs-ent-id {
    font-family: var(--font-mono);
    font-size: 10px;
    color: var(--text-dim);
    letter-spacing: 0.02em;
  }
  .gs-empty {
    color: var(--text-dim);
    font-size: 12px;
    padding: 12px 10px;
    font-family: var(--font-mono);
  }

  /* GRID */
  .grid {
    display: grid;
    grid-template-columns: 240px 1fr 300px;
    gap: 16px;
    align-items: start;
  }

  /* PANEL base */
  .panel {
    background: var(--bg-panel);
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    padding: 20px;
    position: relative;
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
    transition: border-color 0.3s, box-shadow 0.3s;
  }
  .panel:hover {
    border-color: var(--line-hot);
    box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37), 0 0 24px rgba(0, 242, 254, 0.05);
  }
  .panel::before, .panel::after {
    content: ''; position: absolute; width: 10px; height: 10px; border-color: var(--cyan-dim);
  }
  .panel::before { top: -1px; left: -1px; border-top: 1.5px solid; border-left: 1.5px solid; border-radius: var(--radius-lg) 0 0 0; }
  .panel::after  { bottom: -1px; right: -1px; border-bottom: 1.5px solid; border-right: 1.5px solid; border-radius: 0 0 var(--radius-lg) 0; }

  .panel .head {
    font-family: var(--font-display);
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.25em;
    color: var(--text-dim);
    text-transform: uppercase;
    padding-bottom: 10px;
    margin-bottom: 15px;
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);
    display: flex; justify-content: space-between; align-items: center;
  }
  .panel .head > span:first-child { color: var(--text-main, var(--text)); }
  .panel:hover .head > span:first-child { color: var(--cyan); transition: color 0.4s; }
  .panel .head .side {
    font-family: var(--font-mono);
    color: var(--text-dim);
    font-size: 9px;
    letter-spacing: 0.2em;
  }

  /* STATUS */
  .status-list { display: flex; flex-direction: column; gap: 10px; }
  .status-row {
    /* #717: minmax(0,1fr) so a long translated label (e.g. German
       "BENACHRICHTIGUNG") can shrink/wrap instead of pushing the value
       column out of the row; the value stays right and unbroken. */
    display: grid; grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    padding: 10px 12px;
    background: var(--bg-elev);
    border-left: 2px solid var(--line);
    border-radius: var(--radius);
    font-size: 13px; letter-spacing: 0.08em;
    transition: border-color 0.3s, background 0.3s;
  }
  .status-row.live { border-left-color: var(--green); background: rgba(0, 245, 160, 0.03); }
  .status-row.warn { border-left-color: var(--amber); background: rgba(255, 157, 46, 0.03); }
  .status-row.off  { border-left-color: var(--text-faint); }
  .status-row .k {
    color: var(--text-dim);
    text-transform: uppercase;
    font-size: 11px;
    letter-spacing: 0.22em;
    /* long German compounds have no break opportunities: allow wrapping
       anywhere so the label stays inside its column in every language */
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .status-row .v {
    font-family: var(--font-mono);
    color: var(--text);
    font-size: 12px;
    letter-spacing: 0.1em;
    white-space: nowrap;
    text-align: right;
  }
  .status-row.live .v { color: var(--green); }
  .status-row.warn .v { color: var(--amber); }
  .dot {
    display: inline-block;
    width: 6px; height: 6px;
    border-radius: 50%;
    background: var(--green);
    margin-right: 8px;
    box-shadow: 0 0 8px var(--green);
    animation: pulse 2.6s ease-in-out infinite;
  }
  .dot.warn { background: var(--amber); box-shadow: 0 0 8px var(--amber); }
  .dot.off  { background: var(--text-faint); box-shadow: none; animation: none; }

  @keyframes pulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50%      { opacity: 0.5; transform: scale(0.85); }
  }

  .meta {
    margin-top: 14px;
    padding-top: 14px;
    border-top: 1px dashed var(--line);
    font-size: 10px;
    color: var(--text-dim);
    letter-spacing: 0.18em;
    font-family: var(--font-mono);
    line-height: 1.8;
    text-transform: uppercase;
  }
  .meta span { color: var(--cyan); }

  /* ANCHOR */
  .anchor {
    background: linear-gradient(135deg, rgba(5, 7, 9, 0.9), rgba(0, 30, 50, 0.3));
    border: 1px solid var(--line-hot);
    border-radius: var(--radius-lg);
    padding: 28px 24px 24px;
    position: relative;
    min-height: 360px;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    backdrop-filter: blur(12px);
    box-shadow: inset 0 0 60px rgba(0, 242, 254, 0.02);
  }
  .anchor::before {
    content: ''; position: absolute;
    top: 50%; left: 50%;
    width: 420px; height: 420px;
    border: 1px solid var(--cyan-faint);
    border-radius: 50%;
    transform: translate(-50%, -50%);
    pointer-events: none;
  }
  .anchor::after {
    content: ''; position: absolute;
    top: 50%; left: 50%;
    width: 280px; height: 280px;
    border: 1px solid var(--cyan-faint);
    border-radius: 50%;
    transform: translate(-50%, -50%);
    pointer-events: none;
    animation: rotate-slow 90s linear infinite;
    border-top-color: var(--cyan-dim);
  }
  @keyframes rotate-slow {
    from { transform: translate(-50%, -50%) rotate(0deg); }
    to   { transform: translate(-50%, -50%) rotate(360deg); }
  }

  .anchor-head {
    display: flex; justify-content: space-between; align-items: flex-start;
    position: relative; z-index: 2;
  }
  .anchor-label {
    font-family: var(--font-display);
    font-size: 10px; letter-spacing: 0.4em;
    color: var(--cyan); text-transform: uppercase;
  }
  .anchor-coord {
    font-family: var(--font-mono);
    font-size: 10px; color: var(--text-dim); letter-spacing: 0.15em;
  }

  .anchor-core {
    flex: 1;
    display: flex; flex-direction: column;
    justify-content: center; align-items: center;
    position: relative; z-index: 2;
    padding: 20px 0;
  }

  .room-name {
    font-family: var(--font-display);
    font-size: 42px; font-weight: 500;
    letter-spacing: 0.1em;
    color: var(--text);
    text-transform: uppercase;
    text-shadow: 0 0 30px var(--cyan-glow);
    margin-bottom: 6px;
    text-align: center;
    transition: opacity 0.25s;
  }
  .room-sub {
    font-size: 11px;
    color: var(--cyan);
    letter-spacing: 0.3em;
    text-transform: uppercase;
    margin-bottom: 24px;
    display: flex; align-items: center; gap: 10px;
  }
  .room-sub::before, .room-sub::after {
    content: ''; width: 30px; height: 1px; background: var(--cyan-dim);
  }

  .reactor {
    width: 72px; height: 72px;
    border-radius: 50%;
    background: radial-gradient(circle at center, var(--cyan) 0%, var(--cyan-dim) 40%, transparent 70%);
    box-shadow: 0 0 40px var(--cyan-glow), inset 0 0 20px rgba(255,255,255,0.1);
    animation: reactor-pulse 3s ease-in-out infinite;
    position: relative;
    margin-bottom: 24px;
  }
  .reactor::before {
    content: ''; position: absolute; inset: 10px;
    border-radius: 50%;
    border: 1px solid rgba(255,255,255,0.25);
  }
  .reactor::after {
    content: ''; position: absolute; inset: 22px;
    border-radius: 50%;
    background: rgba(255,255,255,0.9);
    box-shadow: 0 0 20px rgba(255,255,255,0.6);
  }
  @keyframes reactor-pulse {
    0%, 100% { box-shadow: 0 0 40px var(--cyan-glow), inset 0 0 20px rgba(255,255,255,0.1); }
    50%      { box-shadow: 0 0 60px var(--cyan-glow), inset 0 0 25px rgba(255,255,255,0.2); }
  }

  .room-stats {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 18px;
    width: 100%;
    max-width: 380px;
  }
  .stat {
    text-align: center;
    padding: 10px;
    border: 1px solid var(--line);
    border-radius: var(--radius);
    background: rgba(0, 242, 254, 0.02);
    backdrop-filter: blur(4px);
    transition: border-color 0.3s;
  }
  .stat:hover { border-color: var(--cyan-dim); }
  .stat .v {
    font-family: var(--font-display);
    font-size: 20px; font-weight: 500;
    color: var(--cyan); line-height: 1;
    margin-bottom: 6px;
  }
  .stat .k {
    font-size: 9px; color: var(--text-dim);
    letter-spacing: 0.25em; text-transform: uppercase;
  }

  .anchor-foot {
    position: relative; z-index: 2;
    display: flex; justify-content: space-between;
    font-family: var(--font-mono);
    font-size: 10px; color: var(--text-dim);
    letter-spacing: 0.15em;
    padding-top: 16px;
    border-top: 1px solid var(--line);
  }
  .anchor-foot span { color: var(--cyan); }

  /* FLOOR PLAN */
  .floorplan-panel {
    padding: 16px;
  }
  .floor-tabs {
    display: flex;
    gap: 4px;
    margin-bottom: 12px;
  }
  .floor-tab {
    padding: 5px 16px;
    border: 1px solid var(--line);
    border-radius: 20px;
    background: transparent;
    color: var(--text-dim);
    font-family: var(--font-display);
    font-size: 9px;
    letter-spacing: 0.2em;
    text-transform: uppercase;
    cursor: pointer;
    transition: all 0.25s;
  }
  .floor-tab:hover {
    border-color: var(--cyan-dim);
    color: var(--text);
  }
  .floor-tab.active {
    border-color: var(--cyan);
    color: var(--cyan);
    background: rgba(0, 242, 254, 0.08);
    box-shadow: 0 0 10px rgba(0, 242, 254, 0.15);
  }
  /* #676: Residence 3D overlay toggles (Devices / Cameras) */
  .res-overlays { display: flex; gap: 4px; }
  .res-overlay-tog {
    padding: 5px 14px;
    border: 1px solid var(--line);
    border-radius: 20px;
    background: transparent;
    color: var(--text-dim);
    font-family: var(--font-display);
    font-size: 9px;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    cursor: pointer;
    transition: all 0.25s;
  }
  .res-overlay-tog:hover { border-color: var(--cyan-dim); color: var(--text); }
  .res-overlay-tog.active {
    border-color: var(--cyan);
    color: var(--cyan);
    background: rgba(0, 242, 254, 0.08);
    box-shadow: 0 0 10px rgba(0, 242, 254, 0.15);
  }
  .floorplan-wrap {
    background: rgba(0, 5, 10, 0.5);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0;
    min-height: 450px;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
  }

  /* 3D House Scene */
  .nav-host { position: relative; }
  .lamp-pop { position: absolute; z-index: 5; min-width: 240px; max-width: 300px; padding: 8px 10px; background: rgba(8,20,30,0.92); border: 1px solid rgba(255,200,120,0.35);
    border-radius: 12px; backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px); box-shadow: 0 10px 28px rgba(0,0,0,0.5); font-size: 12px; color: rgba(220,240,250,0.92); cursor: default; }
  .lamp-pop[hidden] { display: none; }
  .lp-head { display: flex; justify-content: space-between; align-items: center; font: 700 10px var(--font-mono, monospace); letter-spacing: .12em; text-transform: uppercase; color: rgba(255,210,150,0.95); margin-bottom: 6px; }
  .lp-x { background: none; border: 0; color: rgba(220,240,250,0.6); font-size: 16px; cursor: pointer; line-height: 1; }
  .lp-row { display: flex; align-items: center; gap: 8px; padding: 5px 0; border-top: 1px solid rgba(0,242,254,0.08); }
  .lp-dot { width: 8px; height: 8px; border-radius: 50%; background: rgba(160,180,190,0.35); flex: none; }
  .lp-row.on .lp-dot { background: #ffd28a; box-shadow: 0 0 8px rgba(255,200,110,0.9); }
  .lp-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .lp-dim { width: 70px; accent-color: #ffc870; }
  .lp-tog { min-width: 42px; padding: 3px 8px; border-radius: 999px; border: 1px solid rgba(0,242,254,0.3); background: transparent; color: rgba(160,235,250,0.85); font: 700 10px var(--font-mono, monospace); cursor: pointer; }
  .lp-row.on .lp-tog { background: rgba(255,200,110,0.18); border-color: rgba(255,200,110,0.6); color: #ffd9a0; }
  .lp-tog:disabled { opacity: .4; cursor: default; }
  .lp-empty { color: rgba(220,240,250,0.5); padding: 4px 0; }
  .nav3d { position: absolute; inset: 0; pointer-events: none; z-index: 3; }
  .nav3d .viewcube { position: absolute; right: 14px; bottom: 58px; width: 124px; height: 124px; pointer-events: auto; overflow: visible; filter: drop-shadow(0 4px 10px rgba(0,0,0,0.45)); }
  .vc-face polygon { fill: rgba(16,34,48,0.88); stroke: rgba(0,242,254,0.45); stroke-width: 0.8; cursor: pointer; transition: fill .15s; }
  .vc-face:hover polygon { fill: rgba(0,242,254,0.22); }
  .vc-face text { font: 700 9.5px var(--font-mono, monospace); letter-spacing: .08em; fill: rgba(190,245,255,0.92); text-anchor: middle; pointer-events: none; }
  .vc-top polygon { fill: rgba(22,46,62,0.92); stroke: rgba(0,242,254,0.5); stroke-width: 0.8; }
  .vc-notch { fill: rgba(0,242,254,0.18); stroke: rgba(0,242,254,0.45); stroke-width: 0.5; cursor: pointer; transition: fill .15s; }
  .vc-notch:hover { fill: rgba(0,242,254,0.55); }
  .vc-top text { font: 700 8px var(--font-mono, monospace); letter-spacing: .08em; fill: rgba(190,245,255,0.85); text-anchor: middle; pointer-events: none; }
  .vc-top { cursor: pointer; }
  .vc-top:hover polygon { fill: rgba(0,242,254,0.18); }
  .nav3d .navbar { position: absolute; left: 50%; bottom: 12px; transform: translateX(-50%); display: flex; align-items: center; gap: 2px; padding: 4px 8px;
    background: rgba(8,20,30,0.72); border: 1px solid rgba(0,242,254,0.22); border-radius: 999px; backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
    box-shadow: 0 6px 18px rgba(0,0,0,0.4); pointer-events: auto; }
  .nav-b { width: 30px; height: 30px; display: grid; place-items: center; border: 0; border-radius: 50%; background: transparent; color: rgba(160,235,250,0.85); cursor: pointer; transition: background .15s, color .15s; }
  .nav-b:hover { background: rgba(0,242,254,0.14); color: var(--cyan, #00f2fe); }
  .nav-b:active { transform: scale(0.94); }
  .nav-b.off { color: rgba(160,235,250,0.3); }
  .nav-b.off svg { stroke-dasharray: 2 2; }
  .nav-sep { width: 1px; height: 18px; background: rgba(0,242,254,0.2); margin: 0 4px; }
  .fp-3d-preview + .nav3d .viewcube { width: 72px; height: 72px; bottom: 50px; }
  .house3d-scene {
    width: 100%;
    height: 450px;
    perspective: 1100px;
    touch-action: pan-y;
    background:
      radial-gradient(ellipse at 50% 42%, rgba(0, 242, 254, 0.05) 0%, transparent 55%),
      radial-gradient(ellipse at 50% 40%, rgba(0, 25, 45, 0.35), #04070d 72%);
    position: relative;
    overflow: hidden;
    cursor: grab;
    border-radius: var(--radius);
  }
  .house3d-scene::before {
    content: '';
    position: absolute; inset: -30%;
    background-image:
      linear-gradient(rgba(0, 242, 254, 0.035) 1px, transparent 1px),
      linear-gradient(90deg, rgba(0, 242, 254, 0.035) 1px, transparent 1px);
    background-size: 34px 34px;
    transform: rotateX(60deg) scale(1.15);
    transform-origin: 50% 60%;
    pointer-events: none;
    -webkit-mask-image: radial-gradient(ellipse at 50% 55%, #000 30%, transparent 72%);
    mask-image: radial-gradient(ellipse at 50% 55%, #000 30%, transparent 72%);
  }
  .house3d-scene::after {
    content: '';
    position: absolute; inset: -25%;
    background: conic-gradient(from 0deg at 50% 55%,
      transparent 0deg, rgba(0, 242, 254, 0.05) 16deg,
      rgba(0, 242, 254, 0.012) 32deg, transparent 52deg);
    animation: radarSweep 16s linear infinite;
    pointer-events: none;
  }
  @keyframes radarSweep { to { transform: rotate(360deg); } }
  .house3d-scene:active { cursor: grabbing; }
  .house3d {
    position: absolute;
    left: 50%;
    top: 52%;
    transform-style: preserve-3d;
  }
  .res-iso {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 6px 12px 14px;
  }
  .res-iso svg { width: 100%; height: 100%; display: block; }
  /* 2D isometric: drop the 3D perspective grid/radar so it doesn't clash with the SVG */
  .iso-scene::before, .iso-scene::after { display: none; }
  .iso-scene, .iso-scene:active { cursor: default; }
  .h3d-face {
    position: absolute;
    backface-visibility: visible;
  }
  .h3d-label {
    position: absolute;
    font-family: var(--font-display);
    letter-spacing: 1.5px;
    text-align: center;
    pointer-events: none;
    text-transform: uppercase;
    font-weight: 500;
  }
  .h3d-occ-dot {
    position: absolute;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--green);
    animation: pulse 2.5s ease-in-out infinite;
  }
  .h3d-occ-dot-dom {
    width: 9px;
    height: 9px;
    box-shadow: 0 0 10px 3px rgba(0,245,160,0.75);
  }
  .h3d-glow { box-shadow: 0 0 16px 2px rgba(0,242,254,0.32); }  .h3d-glow-dom {
    box-shadow: 0 0 18px 3px rgba(0,242,254,0.45);
    animation: h3dDom 2.4s ease-in-out infinite;
  }
  @keyframes h3dDom {
    0%, 100% { box-shadow: 0 0 16px 3px rgba(0,242,254,0.40); }
    50%      { box-shadow: 0 0 32px 7px rgba(0,242,254,0.72); }
  }
  .h3d-platform {
    box-shadow: 0 0 30px 2px rgba(0,242,254,0.16);
    pointer-events: none;
  }
  .h3d-floor-badge {
    position: absolute;
    font-family: var(--font-display);
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 3px;
    color: rgba(120,225,255,0.85);
    text-shadow: 0 0 10px rgba(0,242,254,0.6);
    pointer-events: none;
    white-space: nowrap;
  }
  .h3d-lit {
    box-shadow: 0 0 18px 2px rgba(255,184,72,0.30);
  }
  .h3d-lamp {
    position: absolute;
    width: 17px;
    height: 17px;
    display: flex;
    align-items: center;
    justify-content: center;
    border-radius: 50%;
    color: rgba(0,242,254,0.35);
    background: rgba(6,14,22,0.55);
    border: 1px solid rgba(0,242,254,0.22);
    cursor: pointer;
    pointer-events: auto;
    transition: transform 0.12s ease, box-shadow 0.2s ease, color 0.2s ease;
  }
  .h3d-lamp:hover {
    color: #fff;
    border-color: rgba(255,200,110,0.7);
    transform: scale(1.18);
  }
  .h3d-lamp.on {
    color: #ffce6b;
    background: rgba(58,40,12,0.6);
    border-color: rgba(255,196,96,0.75);
    box-shadow: 0 0 13px 2px rgba(255,184,72,0.6);
  }
  .house3d-hud-tl, .house3d-hud-tr {
    position: absolute;
    color: rgba(0,242,254,0.4);
    font-family: var(--font-mono);
    font-size: 8px;
    letter-spacing: 2px;
    pointer-events: none;
  }
  .house3d-hud-tl { top: 8px; left: 12px; }
  .house3d-hud-tr { top: 8px; right: 12px; }
  .fp-svg {
    width: 100%;
    max-height: 240px;
  }
  .fp-room { cursor: pointer; transition: opacity 0.3s; }
  .fp-room:hover rect { stroke-width: 2 !important; }

  /* Dominant room info bar */
  .dom-info {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-top: 12px;
    padding-top: 12px;
    border-top: 1px solid var(--line);
    gap: 16px;
  }
  .dom-left { flex: 1; }
  .dom-name {
    font-family: var(--font-display);
    font-size: 18px;
    font-weight: 500;
    letter-spacing: 0.1em;
    color: var(--cyan);
    text-transform: uppercase;
    text-shadow: 0 0 12px var(--cyan-glow);
  }
  .dom-sub {
    font-size: 11px;
    color: var(--text-dim);
    letter-spacing: 0.12em;
    margin-top: 2px;
  }
  .dom-gauges {
    display: flex;
    gap: 14px;
  }
  .rgauge {
    position: relative;
    width: 64px;
    text-align: center;
    transition: opacity 0.3s ease;
  }
  .rgauge.dim { opacity: 0.45; }
  .rgauge-svg { width: 64px; height: 64px; display: block; }
  .rgauge-track {
    fill: none;
    stroke: rgba(0, 242, 254, 0.12);
    stroke-width: 5;
  }
  .rgauge-fill {
    fill: none;
    stroke-width: 5;
    stroke-linecap: round;
    transform: rotate(-90deg);
    transform-origin: 50% 50%;
    transition: stroke-dashoffset 0.8s cubic-bezier(0.22, 1, 0.36, 1), stroke 0.6s ease;
    filter: drop-shadow(0 0 4px currentColor);
  }
  .rgauge-val {
    position: absolute;
    top: 26px;
    left: 0;
    width: 64px;
    font-family: var(--font-display);
    font-size: 13px;
    font-weight: 600;
    color: var(--text);
    line-height: 1;
    text-shadow: 0 0 8px var(--cyan-glow);
  }
  .rgauge-lbl {
    margin-top: 2px;
    font-size: 8px;
    color: var(--text-dim);
    letter-spacing: 0.18em;
    text-transform: uppercase;
  }

  /* AREAS */
  .areas {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
    gap: 10px;
  }
  .area {
    padding: 12px 10px 10px;
    background: var(--bg-panel);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border: 1px solid var(--line);
    border-radius: 10px;
    display: flex; flex-direction: column; gap: 8px;
    position: relative;
    cursor: pointer;
    transition: transform 0.2s, border-color 0.3s, box-shadow 0.3s;
    min-height: 88px;
  }
  .area:focus-visible { outline: none; border-color: var(--cyan); box-shadow: 0 0 0 2px rgba(0,242,254,0.35); }
  .area:hover {
    border-color: rgba(0, 242, 254, 0.4);
    transform: translateY(-2px);
  }
  .area.active {
    border-color: var(--cyan);
    background: rgba(0, 242, 254, 0.03);
    box-shadow: inset 0 0 15px rgba(0, 242, 254, 0.05), 0 0 18px rgba(0, 242, 254, 0.08);
  }
  .area.active::before {
    content: ''; position: absolute;
    top: 6px; right: 6px;
    width: 7px; height: 7px;
    border-radius: 50%;
    background: var(--green);
    box-shadow: 0 0 8px var(--green);
    animation: pulse 2.6s ease-in-out infinite;
  }

  /* Capability row (icons above, labels below) */
  .area-caps {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: flex-start;
    min-height: 42px;
  }
  .cap {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    min-width: 26px;
  }
  .cap-icon {
    width: 18px; height: 18px;
    display: flex; align-items: center; justify-content: center;
    color: var(--text-dim);
    transition: color 0.25s;
  }
  .cap-icon svg {
    width: 18px; height: 18px;
    fill: currentColor;
  }
  .cap-lbl {
    font-family: var(--font-mono);
    font-size: 8px;
    letter-spacing: 0.1em;
    color: var(--text-dim);
    line-height: 1;
  }
  .cap-empty .cap-lbl { opacity: 0.4; }
  .area.active .cap-icon { color: var(--cyan); }
  .area.active .cap-lbl  { color: var(--cyan-dim); }

  .area-name {
    font-size: 12px; color: var(--text);
    letter-spacing: 0.1em; text-transform: uppercase;
    font-weight: 500;
    padding-top: 4px;
    border-top: 1px solid var(--line);
    margin-top: auto;
  }
  .area.active .area-name { color: var(--cyan); border-top-color: var(--cyan-faint); }
  .area-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-top: auto;
    border-top: 1px solid var(--line);
    padding-top: 4px;
  }
  .area-foot .area-name {
    border-top: none;
    padding-top: 0;
    margin-top: 0;
    /* Shrink/ellipsize a long room name instead of shoving the light pill
       past the card edge into the next card (#188). Short names are
       unaffected; the full name stays available via the title tooltip. */
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .area.active .area-foot { border-top-color: var(--cyan-faint); }
  .area-light {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-family: var(--font-mono);
    font-size: 8.5px;
    letter-spacing: 0.08em;
    padding: 3px 7px;
    border-radius: 999px;
    cursor: pointer;
    background: transparent;
    border: 1px solid rgba(0,242,254,0.22);
    color: var(--text-dim);
    transition: color 0.15s, border-color 0.15s, box-shadow 0.2s;
    flex-shrink: 0;
  }
  .area-light .al-dot {
    width: 6px; height: 6px; border-radius: 50%;
    background: rgba(0,242,254,0.3);
    transition: background 0.15s, box-shadow 0.2s;
  }
  .area-light:hover { color: #fff; border-color: rgba(255,200,110,0.6); }
  .area-light.on {
    color: #ffce6b;
    border-color: rgba(255,196,96,0.7);
    box-shadow: 0 0 10px rgba(255,184,72,0.4);
  }
  .area-light.on .al-dot {
    background: #ffce6b;
    box-shadow: 0 0 8px 1px rgba(255,184,72,0.8);
  }
  .area-light.static { cursor: default; }
  .area-light.static:hover { color: var(--text-dim); border-color: rgba(0,242,254,0.22); }
  .area-light.static.on:hover { color: #ffce6b; border-color: rgba(255,196,96,0.7); }
  .h3d-lamp.static { cursor: default; }
  .area.bedroom .area-name::before { content: '◐ '; color: var(--amber); }

  /* AREA READINGS + SPARKLINES (v7.94.0) */
  .area-readings { display: flex; gap: 10px; flex-wrap: wrap; }
  .area-reading {
    display: inline-flex; align-items: center; gap: 5px;
    font-family: var(--font-mono); font-size: 10px; color: var(--text-dim);
  }
  .spark { width: 44px; height: 14px; flex-shrink: 0; opacity: 0.85; }

  /* AREA DETAIL DRILL-DOWN (v7.94.0) */
  .area-detail-overlay {
    position: fixed; inset: 0; z-index: 40;
    background: rgba(2, 6, 10, 0.75);
    backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px);
    display: flex; align-items: center; justify-content: center;
    padding: 20px;
  }
  .area-detail-card {
    width: 100%; max-width: 420px;
    background: var(--bg-panel);
    border: 1px solid var(--line-hot);
    border-radius: 12px;
    box-shadow: 0 0 40px rgba(0,242,254,0.15);
    padding: 16px 18px 18px;
  }
  .area-detail-head {
    display: flex; align-items: center; gap: 10px; margin-bottom: 14px;
  }
  .area-detail-title {
    flex: 1; font-family: var(--font-display); font-size: 15px;
    letter-spacing: 0.08em; color: var(--cyan); text-transform: uppercase;
  }
  .area-detail-status {
    font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.1em;
    color: var(--text-dim);
  }
  .area-detail-status.active { color: var(--green); }
  .area-detail-close {
    background: transparent; border: 1px solid var(--line); color: var(--text-dim);
    border-radius: 4px; width: 22px; height: 22px; cursor: pointer; line-height: 1;
  }
  .area-detail-close:hover { border-color: var(--red); color: var(--red); }
  .area-detail-grid {
    display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px;
  }
  .area-detail-stat {
    border: 1px solid var(--line); border-radius: 8px; padding: 10px;
    display: flex; flex-direction: column; gap: 6px;
  }
  .ads-label {
    font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.12em;
    color: var(--text-dim); text-transform: uppercase;
  }
  .ads-value { font-size: 20px; color: var(--text); font-weight: 500; }
  .ads-spark { width: 100%; }
  .ads-spark .spark { width: 100%; height: 24px; }
  .area-detail-meta { display: flex; flex-direction: column; gap: 0; }
  .adm-row {
    display: flex; justify-content: space-between; gap: 10px;
    padding: 7px 0; border-top: 1px dashed var(--line);
    font-family: var(--font-mono); font-size: 10px; color: var(--text-dim);
  }
  .adm-row:first-child { border-top: none; }
  .adm-row span:last-child { color: var(--text); }
  .area-light.adl { margin: 0; }

  /* ROOM LIGHTS popover — per-light list + toggles (#234) */
  .area-lights-overlay {
    position: fixed; inset: 0; z-index: 42;
    background: rgba(2, 6, 10, 0.75);
    backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px);
    display: flex; align-items: center; justify-content: center;
    padding: 20px;
  }
  .area-lights-card {
    width: 100%; max-width: 380px;
    max-height: 70vh; display: flex; flex-direction: column;
    background: var(--bg-panel);
    border: 1px solid var(--line-hot);
    border-radius: 12px;
    box-shadow: 0 0 40px rgba(255,196,96,0.15);
    padding: 16px 18px 18px;
  }
  .alp-head { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
  .alp-title {
    flex: 1; font-family: var(--font-display); font-size: 15px;
    letter-spacing: 0.08em; color: #ffce6b; text-transform: uppercase;
  }
  .alp-close {
    background: transparent; border: 1px solid var(--line); color: var(--text-dim);
    border-radius: 4px; width: 22px; height: 22px; cursor: pointer; line-height: 1;
  }
  .alp-close:hover { border-color: var(--red); color: var(--red); }
  .alp-list { overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
  .alp-loading {
    font-family: var(--font-mono); font-size: 11px; color: var(--text-dim);
    padding: 14px 2px; text-align: center;
  }
  .alp-row {
    display: flex; align-items: center; gap: 10px;
    padding: 9px 11px; cursor: pointer; text-align: left;
    background: transparent; border: 1px solid var(--line); border-radius: 8px;
    color: var(--text-dim); font-family: var(--font-mono); font-size: 12px;
  }
  .alp-row:hover { border-color: rgba(255,200,110,0.6); color: #fff; }
  .alp-dot {
    width: 9px; height: 9px; border-radius: 50%; flex: none;
    background: var(--text-dim); box-shadow: none;
  }
  .alp-row.on { color: #ffce6b; border-color: rgba(255,196,96,0.5); }
  .alp-row.on .alp-dot { background: #ffce6b; box-shadow: 0 0 8px rgba(255,196,96,0.8); }
  .alp-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .alp-state { font-size: 9px; letter-spacing: 0.1em; }
  .alp-foot { margin-top: 12px; display: flex; justify-content: flex-end; }
  .alp-all-off {
    font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.1em;
    padding: 6px 14px; border-radius: 6px; cursor: pointer;
    background: transparent; border: 1px solid var(--line); color: var(--text-dim);
    text-transform: uppercase;
  }
  .alp-all-off:hover:not([disabled]) { border-color: var(--red); color: var(--red); }
  .alp-all-off[disabled] { opacity: 0.4; cursor: default; }

  /* CAMERA DIAGNOSTICS (v7.94.0) */
  .cam-diag-btn {
    font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.14em;
    padding: 2px 8px; margin-left: 10px; border-radius: 3px; cursor: pointer;
    background: transparent; border: 1px solid var(--line); color: var(--text-dim);
  }
  .cam-diag-btn:hover { border-color: var(--cyan-dim); color: var(--cyan); }
  .cam-diag-btn:disabled { opacity: 0.5; cursor: wait; }
  .cam-diag {
    position: absolute; inset: 8px; z-index: 5; overflow: auto;
    background: rgba(2, 6, 10, 0.92); border: 1px solid var(--line-hot);
    border-radius: 6px; padding: 10px 12px;
    font-family: var(--font-mono); font-size: 9.5px; line-height: 1.7;
    color: var(--text); white-space: pre-wrap; word-break: break-word;
  }
  .cam-diag-line { min-height: 14px; }
  .cam-diag-ok { color: var(--green); }
  .cam-diag-bad { color: #ff8a9d; }
  .cam-diag-verdict { margin-top: 6px; color: var(--cyan); }
  .cam-diag-hint { margin-top: 6px; color: var(--text-dim); font-size: 8.5px; }
  .cam-loc-chip.active { border-color: var(--cyan); color: var(--cyan); background: rgba(0, 242, 254, 0.08); }
  .camset-list { display: flex; flex-direction: column; gap: 10px; }
  .camset-row { border-top: 1px dashed var(--line); padding-top: 10px; }
  .camset-row:first-child { border-top: none; padding-top: 0; }
  .camset-id { font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); letter-spacing: 0.04em; margin-bottom: 6px; display: flex; align-items: center; gap: 8px; }
  .camset-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; font-family: var(--font-mono); font-size: 10px; color: var(--text-dim); letter-spacing: 0.04em; }
  .camset-bulk { display: flex; gap: 6px; }
  .camset-streams { margin-bottom: 12px; padding-bottom: 12px; border-bottom: 1px dashed var(--line); }
  .camset-streams textarea { width: 100%; box-sizing: border-box; }
  .cam-enable-toggle { flex-shrink: 0; min-width: 34px; padding: 2px 8px; border-radius: var(--radius); font-family: var(--font-mono); font-size: 9px; font-weight: 600; letter-spacing: 0.08em; cursor: pointer; }
  .cam-enable-toggle.on { background: var(--cyan-faint); color: var(--cyan); border: 1px solid var(--cyan-dim); }
  .cam-enable-toggle.off { background: rgba(120,140,160,0.08); color: var(--text-faint); border: 1px solid var(--line); }
  .cam-enable-toggle:hover { filter: brightness(1.3); }
  .camset-ent { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .camset-row.cam-off { opacity: 0.5; }
  .fp-openings { margin-top: 12px; border-top: 1px dashed var(--line); padding-top: 10px; }
  .op-headr { font-family: var(--font-mono); font-size: 10px; color: var(--cyan); letter-spacing: 0.06em; margin-bottom: 8px; }
  .op-hint { color: var(--text-dim); margin-left: 8px; letter-spacing: 0.02em; }
  .op-add { display: flex; gap: 6px; margin-bottom: 10px; }
  .op-add .ctrl { padding: 5px 10px; font-size: 9px; }
  .op-row { display: flex; align-items: center; gap: 6px; padding: 5px 0; border-top: 1px solid rgba(0,242,254,0.06); flex-wrap: wrap; }
  .op-type { flex-shrink: 0; min-width: 66px; text-align: center; padding: 2px 6px; border-radius: 4px; font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.06em; }
  .op-window { background: rgba(0,242,254,0.12); color: var(--cyan); border: 1px solid var(--cyan-dim); }
  .op-door { background: rgba(255,170,40,0.14); color: #ffb84d; border: 1px solid rgba(255,170,40,0.4); }
  .op-door.op-int { background: rgba(120,140,160,0.1); color: var(--text-faint); border: 1px solid var(--line); }
  .op-door.op-cellar { background: rgba(201,138,42,0.14); color: #e0a94a; border: 1px solid rgba(201,138,42,0.4); }
  .op-dormer { background: rgba(176,106,255,0.14); color: #c79bff; border: 1px solid rgba(176,106,255,0.4); }
  .op-door.op-cased { background: rgba(120,185,215,0.12); color: #9fd0e8; border: 1px solid rgba(120,185,215,0.4); }
  .op-cased-tag { font-size: 9px; color: var(--text-faint); font-style: italic; opacity: 0.85; }
  .fp-3d-preview { height: 260px; margin-bottom: 12px; border: 1px solid var(--line); border-radius: var(--radius); background: radial-gradient(ellipse at 50% 40%, rgba(0,40,60,0.4), rgba(0,5,10,0.85)); overflow: hidden; display: flex; align-items: center; justify-content: center; }
  .fp-3d-preview svg { max-height: 100%; max-width: 100%; }
  .fp-3d-empty { color: var(--text-dim); font-family: var(--font-mono); font-size: 11px; }
  .op-room { max-width: 120px; }
  .op-field { background: var(--bg); border: 1px solid var(--line); color: var(--cyan); border-radius: 4px; padding: 2px 5px; font-family: var(--font-mono); font-size: 10px; }
  .fp-cameras { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--line); }
  .cam-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 5px 0; }
  .cam-fov-src { font-family: var(--font-mono); font-size: 8px; color: #ffb85a; border: 1px solid rgba(255,184,90,0.5); border-radius: 4px; padding: 1px 4px; }
  .cam-fovhelp { border: 1px dashed rgba(255,209,102,0.45); border-radius: 6px; padding: 8px; margin: 4px 0 4px 56px; }
  .cam-fovhelp .cam-fh-out, .cam-fovhelp .cam-fh-diag-out { font-family: var(--font-mono); font-size: 10px; color: var(--cyan); }
  .cam-tag { flex-shrink: 0; min-width: 52px; text-align: center; padding: 2px 6px; border-radius: 4px; font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.06em; background: rgba(255,90,90,0.14); color: #ff8a8a; border: 1px solid rgba(255,90,90,0.4); }
  .cam-tag.out { background: rgba(255,170,60,0.14); color: #ffbb5c; border-color: rgba(255,170,60,0.4); }
  .cam-field { background: var(--bg); border: 1px solid var(--line); color: var(--cyan); border-radius: 4px; padding: 2px 5px; font-family: var(--font-mono); font-size: 10px; }
  .cam-num { width: 46px; }
  .cam-lbl { font-size: 9px; color: var(--text-dim); display: inline-flex; align-items: center; gap: 4px; }
  .cam-io { font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.06em; padding: 3px 8px; border-radius: 4px; cursor: pointer; background: rgba(255,90,90,0.1); color: #ff8a8a; border: 1px solid rgba(255,90,90,0.35); }
  .cam-io.out { background: rgba(255,170,60,0.1); color: #ffbb5c; border-color: rgba(255,170,60,0.35); }
  .cam-item { margin: 5px 0; }
  .cam-cov { font-size: 9px; color: var(--text-dim); margin: 2px 0 0 56px; letter-spacing: 0.02em; }
  .cam-cov-room { color: var(--text-faint); }
  .cam-cov-room.full { color: var(--cyan); }
  .cam-cov-room.zone { color: #00f5a0; }
  .cam-cov-none { color: #b06a6a; opacity: 0.8; font-style: italic; }
  .cam-cov-llm { font-size: 9px; margin: 2px 0 0 56px; line-height: 1.45; }
  .cam-cov-conf { color: #34d399; font-family: var(--font-mono); letter-spacing: 0.04em; }
  .cam-cov-reason { color: var(--text-dim); font-style: italic; }
  .op-pos { padding: 0; }
  .op-ent { flex: 1; min-width: 130px; }
  .op-del { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: 14px; padding: 0 4px; }
  .op-del:hover { color: #ff5a5a; }
  .op-empty { color: var(--text-dim); font-family: var(--font-mono); font-size: 10px; padding: 6px 0; }
  .op-marker { transition: all 0.12s ease; }
  .op-marker.op-glow { opacity: 1; stroke: #ffffff; stroke-width: 2.5; filter: drop-shadow(0 0 6px #ffffff); }
  .op-row:hover { background: rgba(0,242,254,0.04); }
  .camset-ov { color: var(--cyan-dim); }
  .camset-controls { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .camset-name { width: 200px; font-size: 11px; }
  .camset-chips { display: flex; gap: 6px; }

  /* LOG */
  .log {
    display: flex; flex-direction: column; gap: 1px;
    max-height: 480px;
    overflow-y: auto;
  }
  .log::-webkit-scrollbar { width: 2px; }
  .log::-webkit-scrollbar-track { background: var(--line); }
  .log::-webkit-scrollbar-thumb { background: var(--cyan-dim); }
  .evt {
    padding: 10px 12px;
    border-left: 2px solid var(--cyan);
    border-radius: 0 6px 6px 0;
    background: rgba(255, 255, 255, 0.02);
    display: grid; grid-template-columns: 52px 16px 1fr;
    gap: 8px; font-size: 12px;
    animation: evt-in 0.5s ease-out;
    transition: background 0.2s, border-color 0.2s;
    margin-bottom: 2px;
  }
  .evt:hover { background: rgba(0, 242, 254, 0.04); }
  @keyframes evt-in {
    from { opacity: 0; transform: translateX(8px); }
    to   { opacity: 1; transform: translateX(0); }
  }
  .evt .ts {
    font-family: var(--font-mono);
    color: var(--text-dim);
    font-size: 10px; letter-spacing: 0.1em;
  }
  .evt .msg { color: var(--text); line-height: 1.4; }
  .evt-icon { color: var(--cyan-dim); align-self: start; margin-top: 2px; opacity: 0.9; }
  .evt.critical .evt-icon { color: var(--red); opacity: 1; }
  .evt.high .evt-icon { color: var(--amber); opacity: 1; }
  .evt.medium .evt-icon { color: var(--cyan); }
  .evt .msg b {
    color: var(--cyan); font-weight: 500; letter-spacing: 0.08em;
  }
  .evt.critical { border-left-color: var(--red); background: rgba(255, 59, 59, 0.04); }
  .evt.critical .msg b { color: var(--red); }
  .evt.high     { border-left-color: var(--amber); background: rgba(255, 157, 46, 0.04); }
  .evt.high .msg b { color: var(--amber); }
  .evt.medium   { border-left-color: var(--cyan-dim); }
  .evt.low      { border-left-color: var(--text-faint); opacity: 0.75; }
  .evt.muted    { border-left-color: var(--text-faint); opacity: 0.5; }
  .evt.muted .msg { font-style: italic; }

  /* CONTROLS */
  .controls {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
    gap: 8px;
  }

  /* LOGS TAB */
  .logs-tab { padding: 0; }
  .log-filters {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 0 0 12px;
    margin-bottom: 12px;
    border-bottom: 1px solid var(--line);
  }
  .log-filter {
    padding: 4px 12px;
    border: 1px solid var(--line);
    border-radius: 20px;
    background: transparent;
    color: var(--text-dim);
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.12em;
    cursor: pointer;
    transition: all 0.2s;
  }
  .log-filter:hover {
    border-color: var(--cyan-dim);
    color: var(--text);
    background: rgba(0, 242, 254, 0.04);
  }
  .log-download-btn {
    margin-left: auto;
    padding: 4px 12px;
    border: 1px solid var(--cyan-dim);
    border-radius: 20px;
    background: rgba(0, 242, 254, 0.06);
    color: var(--text-dim);
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.12em;
    cursor: pointer;
    transition: all 0.2s;
  }
  .log-download-btn:hover { border-color: var(--cyan); color: var(--cyan); background: rgba(0, 242, 254, 0.14); }
  .log-download-btn:disabled { opacity: 0.6; cursor: default; }
  .log-search {
    padding: 4px 12px;
    border: 1px solid var(--line);
    border-radius: 20px;
    background: rgba(0, 242, 254, 0.03);
    color: var(--text);
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.04em;
    width: 140px;
    outline: none;
  }
  .log-search::placeholder { color: var(--text-faint); letter-spacing: 0.1em; }
  .log-search:focus { border-color: var(--cyan-dim); background: rgba(0, 242, 254, 0.06); }
  .activity-search { width: 100%; margin-bottom: 8px; box-sizing: border-box; }
  .log-count {
    font-family: var(--font-mono); font-size: 9px; color: var(--text-dim);
    letter-spacing: 0.08em; margin: -6px 0 10px;
  }
  .log-filter.active {
    border-color: var(--cyan);
    color: var(--cyan);
    background: rgba(0, 242, 254, 0.1);
    box-shadow: 0 0 8px rgba(0, 242, 254, 0.15);
  }
  .log-entries {
    max-height: 65vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .log-entries::-webkit-scrollbar { width: 3px; }
  .log-entries::-webkit-scrollbar-track { background: var(--bg-elev); border-radius: 3px; }
  .log-entries::-webkit-scrollbar-thumb { background: var(--cyan-dim); border-radius: 3px; }
  .log-entry {
    display: grid;
    /* Tag column must fit the widest category tag. Categories are open-ended
       (the backend emits arbitrary tags like WORKING_MEMORY, not just the ones
       in cc{}), so this was 70px and long tags overflowed into the message,
       overlapping it. 120px holds WORKING_MEMORY; longer tags clip cleanly via
       .log-cat's ellipsis rather than bleeding over. */
    grid-template-columns: 60px 120px 1fr;
    gap: 10px;
    padding: 6px 10px;
    background: var(--bg-elev);
    border-radius: var(--radius);
    border-left: 2px solid var(--line);
    font-family: var(--font-mono);
    font-size: 11px;
    line-height: 1.5;
    transition: background 0.2s;
    animation: evt-in 0.3s ease-out;
  }
  .log-entry:hover { background: rgba(0, 242, 254, 0.02); }
  .log-entry-error {
    border-left-color: var(--red) !important;
    background: rgba(255, 59, 59, 0.04) !important;
  }
  .log-ts {
    color: var(--text-dim);
    font-size: 10px;
    letter-spacing: 0.05em;
    white-space: nowrap;
  }
  .log-cat {
    font-weight: 600;
    font-size: 10px;
    letter-spacing: 0.08em;
    /* Stay on one line and never spill into the message. If a tag is wider than
       its track, clip with an ellipsis (min-width:0 lets the grid cell shrink so
       the ellipsis engages); the full tag stays available via the title attr. */
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }
  .log-msg {
    color: var(--text);
    word-break: break-word;
  }
  .log-loading {
    color: var(--cyan-dim);
    padding: 16px;
    text-align: center;
    font-family: var(--font-mono);
    font-size: 11px;
    letter-spacing: 0.1em;
  }

  /* TAB BAR */
  .tab-bar {
    display: flex;
    gap: 2px;
    border-bottom: 1px solid var(--line);
    padding: 0 4px;
  }
  .tab {
    padding: 10px 24px;
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: var(--radius) var(--radius) 0 0;
    color: var(--text-dim);
    font-family: var(--font-display);
    font-size: 11px;
    letter-spacing: 0.3em;
    text-transform: uppercase;
    cursor: pointer;
    transition: all 0.25s;
  }
  .tab:hover {
    color: var(--text);
    background: rgba(0, 242, 254, 0.04);
  }
  .tab.active {
    color: var(--cyan);
    border-bottom-color: var(--cyan);
    background: rgba(0, 242, 254, 0.06);
    text-shadow: 0 0 8px var(--cyan-glow);
  }

  /* SETTINGS PAGE */
  .settings-page {
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .settings-subnav {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    border-bottom: 1px solid var(--line);
    padding-bottom: 12px;
  }
  .settings-subnav-btn {
    background: transparent;
    border: 1px solid var(--line);
    border-radius: 6px;
    color: var(--text-dim);
    font-family: var(--font-display);
    font-size: 10px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    padding: 8px 14px;
    cursor: pointer;
    transition: color 0.15s, border-color 0.15s, background 0.15s;
  }
  .settings-subnav-btn:hover { color: var(--text); border-color: var(--cyan-dim); }
  .settings-subnav-btn.active {
    color: var(--bg);
    background: var(--cyan);
    border-color: var(--cyan);
  }
  .settings-grid {
    /* CSS grid (not multi-column): multicol + display:none section toggling
       miscalculates column balancing on desktop/WebKit and drops cards. Grid
       removes hidden items from flow cleanly, so sub-nav switching is reliable. */
    display: grid;
    /* #717: min(400px,100%) so the grid can never force a 400px track on a
       narrow viewport (Firefox does not clamp it -> cut-off cards). */
    grid-template-columns: repeat(auto-fill, minmax(min(400px, 100%), 1fr));
    gap: 16px;
    align-items: start;
  }
  .settings-grid > * {
    min-width: 0;
  }
  .ctrl {
    padding: 12px 16px;
    background: var(--bg-elev);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    color: var(--text-dim);
    font-family: var(--font-body);
    font-size: 12px; font-weight: 500;
    letter-spacing: 0.25em;
    text-transform: uppercase;
    cursor: pointer;
    transition: all 0.25s;
    text-align: center;
  }
  .ctrl:hover {
    border-color: var(--cyan); color: var(--cyan);
    background: rgba(0, 242, 254, 0.06);
    box-shadow: 0 0 15px var(--cyan-glow);
    text-shadow: 0 0 8px var(--cyan-glow);
    transform: translateY(-1px);
  }
  .ctrl.primary { border-color: var(--cyan-dim); color: var(--cyan); }
  .ctrl.warn    { border-color: var(--amber); color: var(--amber); }
  .ctrl.warn:hover { background: rgba(255, 157, 46, 0.05); box-shadow: 0 0 15px rgba(255, 157, 46, 0.2); }

  /* SETTINGS TOGGLES */
  .toggle-list { display: flex; flex-direction: column; gap: 8px; }
  .toggle-row {
    display: grid;
    grid-template-columns: 1fr auto;
    grid-template-rows: auto auto;
    align-items: center;
    padding: 10px 12px;
    background: var(--bg-elev);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    gap: 2px 12px;
    transition: border-color 0.2s;
  }
  .toggle-row:hover { border-color: var(--line-hot); }
  .toggle-label {
    font-size: 12px; font-weight: 500;
    letter-spacing: 0.15em;
    text-transform: uppercase;
    color: var(--text);
    grid-column: 1; grid-row: 1;
  }
  .toggle-desc {
    font-size: 9px;
    color: var(--text-dim);
    letter-spacing: 0.1em;
    grid-column: 1; grid-row: 2;
  }
  .toggle-btn {
    grid-column: 2; grid-row: 1 / 3;
    padding: 6px 14px;
    border: 1px solid var(--line);
    border-radius: var(--radius);
    background: var(--bg-elev);
    font-family: var(--font-mono);
    font-size: 11px; font-weight: 500;
    letter-spacing: 0.2em;
    cursor: pointer;
    transition: all 0.25s;
    min-width: 52px;
    text-align: center;
  }
  .toggle-btn.on {
    border-color: var(--green);
    color: var(--green);
    background: rgba(0, 245, 160, 0.08);
    box-shadow: 0 0 10px rgba(0, 245, 160, 0.1);
  }
  .toggle-btn.off {
    border-color: var(--text-faint);
    color: var(--text-dim);
  }
  .toggle-btn:hover {
    border-color: var(--cyan);
    color: var(--cyan);
    background: rgba(0, 242, 254, 0.06);
  }

  /* Residence / Home config card */
  .home-cfg { display: flex; flex-direction: column; gap: 8px; }
  .cfg-row {
    display: grid;
    grid-template-columns: 1fr auto;
    align-items: center;
    gap: 10px;
    padding: 9px 12px;
    background: var(--bg-elev);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    transition: border-color 0.2s;
  }
  .cfg-row:hover { border-color: var(--cyan-dim); }
  .cfg-row > label {
    font-family: var(--font-mono);
    font-size: 11px;
    letter-spacing: 0.06em;
    color: var(--text-dim);
  }
  .cfg-field {
    grid-column: 2;
    min-width: 140px;
    padding: 6px 10px;
    background: var(--bg);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    color: var(--cyan);
    font-family: var(--font-mono);
    font-size: 12px;
    letter-spacing: 0.04em;
    cursor: pointer;
    transition: all 0.2s;
  }
  .cfg-field:hover, .cfg-field:focus { border-color: var(--cyan); outline: none; }
  .cfg-num { width: 92px; min-width: 0; text-align: right; cursor: text; }
  .cfg-text { width: 100%; min-width: 0; cursor: text; letter-spacing: 0; }
  .cfg-row:has(.cfg-text) { grid-template-columns: 1fr; gap: 5px; }
  .cfg-row:has(.cfg-text) > label { grid-column: 1; }
  .cfg-row:has(.cfg-text) > .cfg-text { grid-column: 1; }
  .home-cfg-hint {
    font-family: var(--font-mono);
    font-size: 10px;
    line-height: 1.5;
    color: var(--text-faint);
    padding: 4px 4px 0;
  }
  .notify-select {
    grid-column: 2; grid-row: 1 / 3;
    padding: 6px 10px;
    border: 1px solid var(--line);
    border-radius: var(--radius);
    background: var(--bg-elev);
    color: var(--cyan);
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.1em;
    cursor: pointer;
    min-width: 120px;
    max-width: 180px;
    transition: border-color 0.2s;
  }
  .notify-select:hover { border-color: var(--cyan-dim); }
  .notify-select option {
    background: var(--bg-panel);
    color: var(--text);
  }

  /* AI MODELS */
  .model-list { display: flex; flex-direction: column; gap: 8px; }
  .model-row {
    display: grid;
    grid-template-columns: 90px 1fr 1.4fr;
    grid-auto-rows: auto;
    gap: 6px;
    align-items: center;
  }
  .model-hint { grid-column: 1 / -1; font-family: var(--font-mono); font-size: 10px;
    line-height: 1.4; color: var(--text-dim); margin-top: 2px; opacity: 0.85; }
  .model-label {
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.12em;
    color: var(--text-dim);
    text-transform: uppercase;
  }
  .model-row .prov-select,
  .model-row .model-select {
    grid-column: auto; grid-row: auto;
    min-width: 0; max-width: none; width: 100%;
  }
  .model-custom {
    grid-column: 2 / 4;
    padding: 6px 10px;
    border: 1px solid var(--line);
    border-radius: var(--radius);
    background: var(--bg-elev);
    color: var(--cyan);
    font-family: var(--font-mono);
    font-size: 10px;
    letter-spacing: 0.08em;
    width: 100%;
    box-sizing: border-box;
  }
  .model-custom:focus { outline: none; border-color: var(--cyan-dim); }
  .model-hint {
    margin-top: 8px;
    font-family: var(--font-mono);
    font-size: 9px;
    color: var(--text-dim);
    letter-spacing: 0.05em;
    opacity: 0.7;
  }
  .model-thinking-row {
    display: flex;
    align-items: center;
    gap: 8px;
    text-transform: uppercase;
  }
  .model-thinking-row .toggle-btn { font-size: 9px; padding: 4px 10px; }
  /* Fast Chat status + routing preview (#726) */
  .fast-chat-status { grid-column: 1 / -1; font-family: var(--font-mono); font-size: 10px;
    margin-top: 4px; padding: 6px 8px; border: 1px solid var(--line);
    border-radius: 6px; background: rgba(0, 242, 254, 0.03); }
  .fast-chat-status .fc-state { display: flex; align-items: flex-start; gap: 8px; }
  .fast-chat-status .fc-badge { flex: 0 0 auto; font-weight: 700; letter-spacing: 0.06em;
    padding: 1px 6px; border-radius: 4px; border: 1px solid var(--line-hot); color: var(--text); }
  .fast-chat-status .fc-badge.ok { color: var(--green); border-color: var(--green); }
  .fast-chat-status .fc-badge.warn { color: var(--amber); border-color: var(--amber); }
  .fast-chat-status .fc-reason { opacity: 0.85; line-height: 1.4; text-transform: none; }
  .fast-chat-status .fc-preview { margin-top: 6px; display: flex; flex-direction: column; gap: 2px; }
  .fast-chat-status .fc-prev-head { opacity: 0.6; text-transform: uppercase; letter-spacing: 0.05em; }
  .fast-chat-status .fc-prev-row { display: flex; justify-content: space-between; gap: 10px; }
  .fast-chat-status .fc-prev-row b { font-weight: 600; opacity: 0.8; }
  .fast-chat-status .fc-prev-row b.ok { color: var(--green); opacity: 1; }
  .fast-chat-test-result { font-family: var(--font-mono); font-size: 10px; text-transform: none;
    line-height: 1.4; opacity: 0.9; }
  .fast-chat-test-result.ok { color: var(--green); }
  .fast-chat-test-result.warn { color: var(--amber); }
  .model-thinking-tokens {
    display: flex;
    align-items: center;
    gap: 6px;
    text-transform: none;
    opacity: 0.9;
  }
  .model-thinking-tokens label { font-size: 9px; color: var(--text-dim); }
  .model-thinking-tokens .cfg-num { width: 76px; }

  /* APPLIANCES / ENERGY PROFILE */
  .pl-entities { padding: 10px 14px 14px; border-top: 1px solid var(--line); }
  .pl-ehead { font-family: var(--font-mono); font-size: 10px; color: var(--cyan); letter-spacing: 0.06em; margin-bottom: 8px; }
  .pl-hint { color: var(--text-dim); margin-left: 6px; letter-spacing: 0.02em; }
  .pl-add { display: flex; gap: 8px; margin-bottom: 10px; }
  .pl-add .op-field, .pl-add .pl-input { flex: 1; min-width: 0; }
  .pl-chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .pl-chip { display: inline-flex; align-items: center; gap: 4px; background: rgba(0,242,254,0.1); border: 1px solid var(--cyan-dim); color: var(--cyan); border-radius: 12px; padding: 3px 6px 3px 10px; font-family: var(--font-mono); font-size: 10px; }
  .pl-del { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: 13px; padding: 0 2px; }
  .pl-del:hover { color: #ff5a5a; }
  .pl-empty { color: var(--text-dim); font-family: var(--font-mono); font-size: 10px; }
  .appliance-intro {
    font-family: var(--font-mono); font-size: 9px; color: var(--text-dim);
    letter-spacing: 0.04em; opacity: 0.8; margin-bottom: 8px; line-height: 1.5;
  }
  .appliance-list { display: flex; flex-direction: column; gap: 8px; }
  .appliance-empty {
    font-family: var(--font-mono); font-size: 10px; color: var(--text-dim);
    opacity: 0.7; padding: 6px 2px;
  }
  .appliance-row {
    border: 1px solid rgba(0, 242, 254, 0.12);
    border-radius: var(--radius);
    background: rgba(0, 242, 254, 0.02);
    padding: 7px 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }
  .ar-line1 { display: flex; gap: 6px; align-items: center; }
  .ar-line1 .appliance-name { flex: 1 1 auto; min-width: 0; }
  .ar-line2 {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) 56px;
    gap: 6px;
    align-items: center;
  }
  .appliance-row input, .appliance-row select {
    background: rgba(0, 242, 254, 0.04);
    border: 1px solid rgba(0, 242, 254, 0.2);
    color: var(--text); font-family: var(--font-mono); font-size: 10px;
    padding: 5px 6px; border-radius: 4px; min-width: 0; width: 100%;
    box-sizing: border-box;
  }
  .appliance-row input:focus, .appliance-row select:focus {
    outline: none; border-color: var(--cyan);
  }
  /* Native dropdown options render in a system popup, not on the panel surface —
     a solid colour pair so the type/entity lists aren't light-on-white on engines
     that don't honour color-scheme for the option list (#716). Solid hex, not a
     translucent token: a translucent background composites over the popup's white
     and washes out again. */
  .appliance-row select option { background: #0d1b2a; color: var(--text); }
  .appliance-learned {
    font-family: var(--font-mono); font-size: 8px; color: var(--cyan);
    opacity: 0.75; letter-spacing: 0.05em;
  }
  .appliance-remove {
    flex: 0 0 auto;
    width: 26px; height: 26px;
    padding: 0; font-size: 11px; line-height: 1;
    display: flex; align-items: center; justify-content: center;
    background: transparent; border: 1px solid rgba(255, 90, 90, 0.3);
    color: #ff8a8a; border-radius: 4px; cursor: pointer;
  }
  .appliance-remove:hover { border-color: #ff5a5a; background: rgba(255, 90, 90, 0.08); }
  .appliance-actions { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  .appliance-actions .btn.primary {
    border-color: var(--cyan); color: var(--cyan);
  }
  .appliance-unknown {
    display: flex; align-items: center; gap: 8px; margin-top: 10px;
    font-family: var(--font-mono); font-size: 9px; color: var(--text-dim);
    letter-spacing: 0.04em; cursor: pointer;
  }
  .appliance-unknown input { accent-color: var(--cyan); flex: 0 0 auto; }

  .rule-list { display: flex; flex-direction: column; gap: 4px; }
  .rule-row {
    display: grid; grid-template-columns: 1fr auto;
    grid-template-rows: auto auto;
    padding: 8px 12px;
    background: var(--bg-elev);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    gap: 2px 10px;
    transition: border-color 0.2s;
  }
  .rule-row:hover { border-color: var(--line-hot); }
  .rule-name {
    font-size: 11px; font-weight: 500;
    letter-spacing: 0.12em; text-transform: uppercase;
    color: var(--text); grid-column: 1; grid-row: 1;
  }
  .rule-desc {
    font-size: 9px; color: var(--text-dim);
    letter-spacing: 0.08em; grid-column: 1; grid-row: 2;
  }
  .rule-toggle {
    grid-column: 2; grid-row: 1 / 3;
    padding: 4px 10px;
    font-size: 10px;
    min-width: 42px;
    border-radius: var(--radius);
  }

  /* PAIRING ROWS */
  .pairing-list { display: flex; flex-direction: column; gap: 6px; }
  .pairing-row {
    display: grid; grid-template-columns: 1fr auto;
    align-items: center;
    padding: 8px 12px;
    background: var(--bg-elev);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    gap: 8px;
    transition: border-color 0.2s;
  }
  .pairing-row:hover { border-color: var(--line-hot); }
  .pairing-label {
    font-size: 11px; font-weight: 500;
    letter-spacing: 0.12em; text-transform: uppercase;
    color: var(--text);
  }
  .sat-pair-select {
    min-width: 160px; max-width: 220px;
  }

  .diag-row {
    display: grid; grid-template-columns: 1fr auto;
    align-items: center;
    padding: 10px 12px;
    background: var(--bg-elev);
    border: 1px dashed var(--line);
    border-radius: var(--radius);
    margin-bottom: 6px; gap: 12px;
    transition: border-color 0.2s;
  }
  .diag-row:hover { border-color: var(--line-hot); }

  /* SUGGESTIONS */
  .sug-tab-intro { font-family: var(--font-mono); font-size: 11px; line-height: 1.5;
    color: var(--text-dim); margin: 4px 0 12px; max-width: 640px; }
  .sug-empty { text-align: center; padding: 8px 0 4px; }
  .sug-empty-body { display: flex; flex-direction: column; align-items: center;
    gap: 6px; padding: 28px 16px; }
  .sug-empty-icon { font-size: 32px; color: var(--green); opacity: 0.5;
    line-height: 1; }
  .sug-empty-title { font-family: var(--font-display); font-size: 13px;
    letter-spacing: 0.08em; color: var(--text); }
  .sug-empty-sub { font-family: var(--font-mono); font-size: 11px; line-height: 1.6;
    color: var(--text-dim); max-width: 460px; }
  .sug-list { display: flex; flex-direction: column; gap: 8px; margin-top: 8px; }
  .sug-header { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 4px; }
  .sug-header-title { color: var(--green); font-family: var(--font-display); font-size: 9px; letter-spacing: 0.2em; }
  .sug-header-sub { font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); }
  .sug {
    background: rgba(0, 245, 160, 0.03);
    border: 1px solid rgba(0, 245, 160, 0.18);
    border-radius: 8px; padding: 11px 12px;
    transition: opacity 0.3s;
  }
  .sug-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; }
  .sug-type {
    font-family: var(--font-mono); font-size: 8.5px; letter-spacing: 0.08em;
    padding: 2px 7px; border-radius: 4px;
    background: rgba(0, 245, 160, 0.10); color: var(--green);
    border: 1px solid rgba(0, 245, 160, 0.3);
  }
  .sug-type-repeated_command { background: rgba(0,242,254,0.10); color: var(--cyan); border-color: rgba(0,242,254,0.3); }
  .sug-type-presence { background: rgba(180,120,255,0.10); color: #c8a6ff; border-color: rgba(180,120,255,0.3); }
  .sug-type-temp_pref { background: rgba(255,180,0,0.10); color: var(--amber); border-color: rgba(255,180,0,0.3); }
  .sug-pct-txt { font-family: var(--font-mono); font-size: 9px; white-space: nowrap; }
  .sug-pct-txt.sug-hi { color: var(--green); }
  .sug-pct-txt.sug-mid { color: var(--amber); }
  .sug-pct-txt.sug-lo { color: var(--text-dim); }
  .sug-why { font-size: 12px; color: var(--text); font-weight: 500; margin-bottom: 3px; }
  .sug-desc { font-size: 10.5px; color: var(--text-dim); line-height: 1.45; margin-bottom: 8px; }
  .sug-ev-label {
    font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.1em;
    color: var(--text-dim); text-transform: uppercase; margin-bottom: 4px;
  }
  .sug-ev { margin: 0 0 8px; padding-left: 15px; }
  .sug-ev li { font-size: 10.5px; color: var(--text); line-height: 1.55; }
  .sug-ents { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 8px; }
  .sug-ent {
    font-family: var(--font-mono); font-size: 8.5px; color: var(--cyan-dim);
    background: rgba(0,242,254,0.06); border: 1px solid var(--line);
    border-radius: 3px; padding: 1px 6px;
  }
  .sug-conf-row { display: flex; align-items: center; gap: 8px; margin-bottom: 9px; }
  .sug-conf {
    flex: 1; height: 4px; background: rgba(0, 245, 160, 0.12);
    border-radius: 2px; overflow: hidden;
  }
  .sug-conf i { display: block; height: 100%; background: var(--green); box-shadow: 0 0 6px rgba(0,245,160,0.6); }
  .sug-conf.sug-mid i { background: var(--amber); box-shadow: 0 0 6px rgba(255,180,0,0.5); }
  .sug-conf.sug-lo i { background: var(--text-dim); box-shadow: none; }
  .sug-seen { font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); white-space: nowrap; }
  .sug-actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .sug-btn {
    font-family: var(--font-mono); font-size: 9px; line-height: 1;
    padding: 6px 10px; border-radius: 5px; cursor: pointer;
    background: transparent; border: 1px solid var(--line); color: var(--text-dim);
  }
  .sug-btn:hover { border-color: var(--line-hot); color: var(--text); }
  .sug-composer { margin-top: 8px; }
  .composer-sub { font-size: 11px; opacity: 0.65; margin: 2px 0 6px; line-height: 1.4; }
  .composer-input {
    width: 100%; box-sizing: border-box; resize: vertical;
    background: rgba(4, 8, 14, 0.7); border: 1px solid var(--line);
    color: var(--text, #e2e8f0); border-radius: 6px; padding: 8px;
    font: inherit; font-size: 12px;
  }
  .composer-input:focus { outline: none; border-color: var(--green); }
  .composer-actions { display: flex; gap: 8px; margin-top: 6px; flex-wrap: wrap; }
  .composer-result { margin-top: 8px; }
  .composer-msg { font-size: 12px; margin-bottom: 6px; }
  .composer-draft { border-color: rgba(0,245,160,0.35); color: var(--green); }
  .composer-draft:hover { border-color: var(--green); background: rgba(0,245,160,0.08); }
  .sug-approve { border-color: rgba(0,245,160,0.35); color: var(--green); }
  .sug-approve:hover { border-color: var(--green); background: rgba(0,245,160,0.08); }
  .sug-dismiss { border-color: rgba(255,77,109,0.3); color: #ff8a9d; }
  .sug-dismiss:hover { border-color: var(--red); }
  .sug-yaml {
    margin: 8px 0 0; padding: 8px; max-height: 160px; overflow: auto;
    background: rgba(4, 8, 14, 0.7); border: 1px solid var(--line);
    border-radius: 4px; font-family: var(--font-mono); font-size: 9.5px;
    color: var(--cyan-dim); white-space: pre-wrap; word-break: break-word;
    user-select: text;
  }

  /* GOALS */
  .goal-list { display: flex; flex-direction: column; gap: 8px; }
  .goal {
    background: rgba(0, 242, 254, 0.025);
    border: 1px solid var(--line);
    border-left: 2px solid var(--cyan-dim);
    border-radius: 6px; padding: 9px 10px;
  }
  .goal-done      { border-left-color: var(--green); opacity: 0.7; }
  .goal-failed    { border-left-color: var(--red); opacity: 0.7; }
  .goal-cancelled { border-left-color: var(--text-dim); opacity: 0.5; }
  .goal-top { display: flex; align-items: center; gap: 8px; }
  .goal-status-badge {
    font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.1em;
    color: var(--cyan-dim); border: 1px solid var(--line-hot); border-radius: 3px;
    padding: 1px 5px; white-space: nowrap;
  }
  .goal-done .goal-status-badge      { color: var(--green); border-color: rgba(0,245,160,0.35); }
  .goal-failed .goal-status-badge    { color: #ff8a9d; border-color: rgba(255,77,109,0.3); }
  .goal-cancelled .goal-status-badge { color: var(--text-dim); }
  .goal-title { flex: 1; font-size: 11.5px; color: var(--text); font-weight: 600; }
  .goal-cancel {
    font-family: var(--font-mono); font-size: 9px; line-height: 1;
    padding: 3px 6px; border-radius: 4px; cursor: pointer;
    background: transparent; border: 1px solid var(--line); color: var(--text-dim);
  }
  .goal-cancel:hover { border-color: var(--red); color: var(--red); }
  .goal-delete {
    margin-left: auto; background: transparent; border: 1px solid var(--line);
    color: var(--text-dim); border-radius: 4px; cursor: pointer;
    font-size: 11px; padding: 1px 7px; line-height: 1.4;
  }
  .goal-delete:hover { border-color: var(--red); color: var(--red); }
  .goal-new { display: flex; gap: 6px; margin: 8px 0; }
  .goal-new-input {
    flex: 1; background: rgba(0,0,0,0.25); border: 1px solid var(--line);
    border-radius: 5px; color: var(--text); font-size: 12px; padding: 7px 10px;
    font-family: var(--font-display); outline: none;
  }
  .goal-new-input:focus { border-color: var(--cyan); }
  .goal-new-btn {
    font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.1em;
    padding: 6px 12px; border-radius: 5px; cursor: pointer;
    background: rgba(0,242,254,0.1); border: 1px solid var(--cyan); color: var(--cyan);
  }
  .goal-new-btn:hover { background: rgba(0,242,254,0.2); }
  .goal-new-btn:disabled { opacity: 0.5; cursor: default; }
  .goal-empty { color: var(--text-dim); font-size: 11px; padding: 8px 4px; }
  .vc-test-result { font-size: 10.5px; color: var(--text-dim); margin-top: 8px; line-height: 1.5; min-height: 14px; }
  .vc-sat { color: var(--text-faint); font-family: var(--font-mono); font-size: 9px; }
  .intr-snap { margin-top: 6px; }
  .intr-img { width: 100%; max-height: 260px; object-fit: cover; border-radius: 6px; border: 1px solid var(--line); display: block; }
  .intr-snap-meta { font-size: 9px; color: var(--text-dim); font-family: var(--font-mono); margin-top: 4px; }
  .intr-fa { font-size: 10px; color: var(--amber); margin-top: 8px; }
  .intr-ack { font-size: 10px; color: var(--green); margin-top: 8px; }
  /* Faces tab (#140) */
  .faces-page { padding: 0 16px 24px; }
  .faces-panel { margin-top: 12px; }
  .faces-add-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 10px 0 4px; }
  .faces-add-row #faces-add-name { flex: 1; min-width: 160px; }
  .faces-section { margin-top: 16px; }
  .faces-section-head { display: flex; align-items: baseline; gap: 10px; border-bottom: 1px solid var(--border, rgba(255,255,255,.1)); padding-bottom: 6px; margin-bottom: 12px; }
  .faces-section-head > span:first-child { font-size: 13px; letter-spacing: .04em; color: var(--text, #cfe); }
  .faces-section-sub { font-size: 10px; letter-spacing: .06em; text-transform: uppercase; color: var(--text-dim); font-family: var(--font-mono); }
  .faces-gallery { display: grid; grid-template-columns: repeat(auto-fill, minmax(132px, 1fr)); gap: 12px; }
  .faces-card { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 4px; min-width: 0; }
  .faces-thumb { position: relative; width: 100%; aspect-ratio: 1 / 1; border-radius: 10px; overflow: hidden; background: var(--panel-2, rgba(255,255,255,.04)); border: 1px solid var(--border, rgba(255,255,255,.1)); display: flex; align-items: center; justify-content: center; cursor: zoom-in; }
  .faces-thumb:hover { border-color: var(--cyan, #00f2fe); }
  .faces-thumb-img { width: 100%; height: 100%; object-fit: cover; }
  .faces-thumb-ph { font-size: 32px; font-weight: 600; color: var(--text-dim); font-family: var(--font-mono); }
  .faces-card-name { font-size: 13px; color: var(--text, #cfe); margin-top: 4px; word-break: break-word; }
  .faces-card-meta { font-size: 10px; color: var(--text-dim); font-family: var(--font-mono); }
  .faces-card-act { margin-top: 4px; }
  .faces-mark { font-size: 10px; padding: 3px 8px; }
  .faces-badge { position: absolute; top: 6px; left: 6px; font-size: 8px; letter-spacing: .06em; padding: 1px 5px; border-radius: 7px; font-family: var(--font-mono); }
  .faces-badge.resident { background: rgba(80,200,120,.85); color: #04210f; }
  .faces-badge.guest { background: rgba(90,170,235,.88); color: #04172b; }
  .faces-badge.unknown { background: rgba(230,180,60,.85); color: #241a02; }
  .faces-badge.guess { background: rgba(170,120,230,.9); color: #160a26; }
  /* Provenance chip: which backend named this face (top-right of the thumb). */
  .faces-srcchip { position: absolute; top: 6px; right: 6px; font-size: 7px; letter-spacing: .06em; padding: 1px 4px; border-radius: 6px; font-family: var(--font-mono); background: rgba(0,0,0,.55); color: var(--text-dim, #9fb3c8); border: 1px solid var(--border, rgba(255,255,255,.14)); }
  .faces-src { font-size: 10px; color: var(--text-dim); margin-top: 16px; font-family: var(--font-mono); }
  /* Identity-source selector row on the Faces tab (mirrors Settings → Cameras). */
  .faces-src-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 10px 0 2px; }
  .faces-src-row label { font-size: 12px; color: var(--text, #cfe); }
  /* #548: the Identity-source dropdown is the only .cfg-field select in a flex
     row (every other one sits in a width-constraining grid cell), so nothing
     capped its native width — Firefox/Edge sized it to the longest option
     ("Both (Double Take + Frigate)") and it overflowed the panel. Cap it to the
     row and include padding in the box so it fits like the grid ones. */
  .faces-src-row select { min-width: 0; max-width: 100%; box-sizing: border-box; }
  .guests-list { margin: 6px 0; }
  .guest-row { display: flex; align-items: center; gap: 8px; margin: 6px 0; }
  .guest-row .guest-name { min-width: 90px; font-weight: 600; color: var(--text, #cfe); overflow: hidden; text-overflow: ellipsis; display: flex; align-items: center; gap: 6px; }
  .guest-row .guest-note { flex: 1; min-width: 0; }
  /* #717: guest reference-photo controls, image-count badge, re-assign row */
  .guest-thumb-wrap { flex: 0 0 auto; width: 34px; height: 34px; border-radius: 6px; overflow: hidden; }
  .guest-thumb-wrap .faces-thumb-img, .guest-thumb-wrap .guest-thumb-ph { width: 34px; height: 34px; object-fit: cover; border-radius: 6px; }
  .guest-thumb-ph { display: flex; align-items: center; justify-content: center; background: var(--chip, rgba(255,255,255,.06)); color: var(--text-dim); font-weight: 700; font-size: 14px; }
  .guest-imgcount { font-size: 10px; font-family: var(--font-mono); color: var(--text-dim); letter-spacing: .04em; }
  .guest-ref { font-size: 11px; white-space: nowrap; cursor: pointer; }
  .guest-refdel { color: var(--danger, #e06a6a); }
  .faces-reassign-row { display: flex; align-items: center; gap: 8px; margin: 8px 0 2px; }
  .faces-reassign-row input { flex: 1; min-width: 0; }
  .faces-reassign-arrow { color: var(--text-dim); font-weight: 700; }
  .guest-add-row { display: flex; align-items: center; gap: 8px; margin: 10px 0 2px; }
  .guest-add-row #guest-add-name { width: 38%; }
  .guest-add-row #guest-add-note { flex: 1; min-width: 0; }
  .guest-btn { white-space: nowrap; cursor: pointer; }
  .announce-send-row { margin-top: 8px; display: flex; justify-content: flex-end; }
  #announce-msg { width: 100%; box-sizing: border-box; margin-top: 8px; }
  #announce-to { width: 100%; box-sizing: border-box; }
  /* Phase 3: best-effort LLM recognition controls */
  .faces-llm-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 10px 0 2px; }
  .faces-llm-row label { font-size: 12px; color: var(--text, #cfe); display: flex; align-items: center; gap: 6px; }
  .faces-exp { font-size: 8px; letter-spacing: .08em; padding: 1px 5px; border-radius: 6px; background: rgba(170,120,230,.22); color: var(--purple, #b488e6); font-family: var(--font-mono); }
  .faces-llm-note { margin-bottom: 4px; }
  .voices-status { font-family: var(--font-mono); font-size: 11px; color: var(--text-dim); margin-bottom: 8px; }
  .voices-ok { color: var(--green, #6ad28f); }
  .voices-off { color: var(--text-dim); }
  .voices-guess { color: var(--purple, #b488e6); }
  .voices-row { display: flex; align-items: center; gap: 10px; padding: 5px 0; border-bottom: 1px solid var(--border, rgba(255,255,255,.07)); }
  .voices-name { flex: 1; font-size: 13px; color: var(--text, #cfe); }
  .voices-meta { font-family: var(--font-mono); font-size: 11px; color: var(--text-dim); }
  .voices-forget { padding: 2px 8px; }
  .voices-enroll { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; }
  .voices-enroll .voices-name-input { flex: 1; min-width: 140px; }
  .faces-card-ref { margin-top: 4px; }
  .faces-ref { display: inline-block; font-size: 10px; padding: 3px 8px; border-radius: 6px; border: 1px dashed var(--border, rgba(255,255,255,.2)); color: var(--text-dim); cursor: pointer; }
  .faces-ref.set { border-style: solid; color: var(--text, #cfe); }
  .faces-ref:hover { border-color: var(--cyan, #00f2fe); }
  .faces-ref-auto { margin-left: 6px; font-size: 8px; letter-spacing: .06em; padding: 1px 5px; border-radius: 6px; font-family: var(--font-mono); background: rgba(170,120,230,.18); color: var(--purple, #b488e6); vertical-align: middle; }
  /* On-the-fly labeling (#140) */
  .faces-cap { background: transparent; margin-left: 6px; font-family: inherit; }
  .faces-card-snap { margin-top: 4px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; max-width: 100%; min-width: 0; }
  .faces-snap-cam { max-width: 140px; }
  /* The camera <select> carries both .faces-assign-sel and .faces-snap-cam; since
     .faces-assign-sel's max-width:100% is declared later at equal specificity it
     beat the 140px cap, so Firefox/Edge sized the control to its longest camera
     name and it spilled out of the card (#717). Re-assert the cap with a higher-
     specificity selector; min() keeps it inside very narrow mobile columns. */
  .faces-card-snap select.faces-snap-cam { min-width: 0; max-width: min(140px, 100%); box-sizing: border-box; }
  .faces-snapnow { margin-left: 0; }
  .faces-assign-sel {
    font-size: 10px; font-family: var(--font-mono);
    padding: 3px 6px; border-radius: 6px;
    background: var(--panel-2, rgba(255,255,255,.05));
    border: 1px dashed var(--border, rgba(255,255,255,.2));
    color: var(--text, #cfe); cursor: pointer; max-width: 100%;
  }
  .faces-assign-sel:hover { border-color: var(--cyan, #00f2fe); color: var(--text, #cfe); }
  .faces-assign-sel:focus { outline: none; border-color: var(--cyan, #00f2fe); }
  /* Native dropdown options render in a system popup; force a readable, solid
     colour pair so they aren't near-invisible on the dim theme. */
  .faces-panel select option, .faces-panel datalist option { color: #e8f4ff; background: #0d1b2a; }
  /* Free-text "Name this face" labeling (#388 follow-up) */
  .faces-card-label { margin-top: 6px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; justify-content: center; }
  .faces-label-input {
    font-size: 11px; font-family: var(--font-mono);
    padding: 4px 7px; border-radius: 6px; width: 120px; max-width: 100%;
    background: var(--panel-2, rgba(255,255,255,.05));
    border: 1px solid var(--border, rgba(255,255,255,.2));
    color: var(--text, #cfe);
  }
  .faces-label-input::placeholder { color: var(--text-dim); }
  .faces-label-input:focus { outline: none; border-color: var(--cyan, #00f2fe); }
  /* Snapshot lightbox (#388 follow-up) */
  .faces-lightbox { position: fixed; inset: 0; z-index: 10000; background: rgba(0,0,0,.84); display: none; align-items: center; justify-content: center; cursor: zoom-out; padding: 24px; }
  .faces-lightbox-inner { display: flex; flex-direction: column; align-items: center; gap: 10px; max-width: min(92vw, 720px); max-height: 92vh; }
  .faces-lightbox img { max-width: 100%; max-height: 82vh; object-fit: contain; border-radius: 12px; border: 1px solid var(--border, rgba(255,255,255,.15)); box-shadow: 0 10px 44px rgba(0,0,0,.6); }
  .faces-lightbox-cap { font-family: var(--font-mono); font-size: 13px; color: var(--text, #cfe); }
  /* Muted announcements (#181) */
  .mutes-chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
  .mutes-chip { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-family: var(--font-mono); background: var(--panel-2, rgba(255,255,255,.05)); border: 1px solid var(--border, rgba(255,255,255,.12)); border-radius: 12px; padding: 3px 4px 3px 10px; }
  .mutes-chip.cat { border-style: dashed; }
  .mutes-tag { font-size: 8px; letter-spacing: .05em; color: var(--text-dim); text-transform: uppercase; }
  .mutes-x { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: 11px; line-height: 1; padding: 0 3px; }
  .mutes-x:hover { color: var(--red, #e55); }
  .intr-timeout-row { display: flex; justify-content: space-between; align-items: center; margin-top: 10px; }
  .intr-timeout-row label { font-size: 11px; color: var(--text-dim); }
  .intr-timeout { background: rgba(0,0,0,0.25); border: 1px solid var(--line); border-radius: 5px; color: var(--text); font-size: 11px; padding: 5px 9px; }
  .onboarding-card { background: linear-gradient(135deg, rgba(0,242,254,0.08), rgba(10,18,36,0.6)); border: 1px solid var(--cyan); border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }
  .ob-head { display: flex; justify-content: space-between; align-items: flex-start; }
  .ob-title { font-size: 16px; font-weight: 600; color: var(--text); }
  .ob-dismiss { background: transparent; border: none; color: var(--text-dim); font-size: 15px; cursor: pointer; padding: 0 2px; line-height: 1; }
  .ob-dismiss:hover { color: var(--text); }
  .ob-sub { font-size: 12px; color: var(--text-dim); margin: 6px 0 12px; line-height: 1.5; }
  .ob-progress { position: relative; height: 5px; background: rgba(255,255,255,0.06); border-radius: 3px; margin-bottom: 14px; overflow: hidden; }
  .ob-progress i { position: absolute; left: 0; top: 0; height: 100%; background: var(--cyan); border-radius: 3px; }
  .ob-progress span { position: absolute; right: 0; top: -16px; font-size: 9px; font-family: var(--font-mono); color: var(--text-dim); }
  .ob-steps { display: flex; flex-direction: column; gap: 8px; margin-bottom: 14px; }
  .ob-step { display: flex; gap: 10px; align-items: flex-start; }
  .ob-check { font-family: var(--font-mono); color: var(--text-dim); font-size: 13px; line-height: 1.4; }
  .ob-done .ob-check { color: var(--green); }
  .ob-step-label { font-size: 12.5px; color: var(--text); font-weight: 500; }
  .ob-done .ob-step-label { color: var(--text-dim); }
  .ob-step-hint { font-size: 10.5px; color: var(--text-dim); margin-top: 1px; line-height: 1.4; }
  .ob-step-go { margin-left: auto; align-self: center; flex-shrink: 0; background: var(--cyan-faint); color: var(--cyan); border: 1px solid var(--cyan-dim); border-radius: var(--radius); padding: 1px 9px; cursor: pointer; font-family: var(--font-mono); font-size: 14px; line-height: 1.3; }
  .ob-step-go:hover { background: var(--cyan-glow); color: #fff; }
  .settings-grid .panel.ob-flash { outline: 1px solid var(--cyan); outline-offset: 2px; animation: obFlash 1.6s ease-out; }
  @keyframes obFlash { 0% { background: var(--cyan-faint); } 100% { background: transparent; } }
  .ob-actions { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
  .ob-go { font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.08em; padding: 7px 14px; border-radius: 6px; cursor: pointer; background: rgba(0,242,254,0.12); border: 1px solid var(--cyan); color: var(--cyan); }
  .ob-go:hover { background: rgba(0,242,254,0.22); }
  .ob-tip { font-size: 10.5px; color: var(--text-dim); }
  .ob-tip em { color: var(--text); font-style: normal; }
  .goal-outcome { font-size: 10.5px; color: var(--text-dim); line-height: 1.4; margin-top: 4px; }
  .goal-meta { display: flex; align-items: center; gap: 7px; margin-top: 7px; }
  .goal-steps-bar {
    flex: 1; height: 3px; background: rgba(0, 242, 254, 0.12);
    border-radius: 2px; overflow: hidden;
  }
  .goal-steps-bar i { display: block; height: 100%; background: var(--cyan-dim); box-shadow: 0 0 6px var(--cyan-glow); }
  .goal-steps-pct { font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); white-space: nowrap; }
  .goal-when { font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); margin-top: 6px; letter-spacing: 0.04em; }

  /* RECENT BRIEFINGS (#232) — full text, newest first */
  .brief-item { padding: 8px 0; border-top: 1px dashed var(--line); }
  .brief-item:first-of-type { border-top: none; }
  .brief-when { font-family: var(--font-mono); font-size: 9px; color: var(--text-dim); letter-spacing: 0.04em; margin-bottom: 4px; }
  .brief-text { font-size: 12px; color: var(--text); line-height: 1.5; white-space: pre-wrap; }
  .brief-latest .brief-text { color: var(--text, #cfe); }
  .brief-latest .brief-when { color: var(--cyan, #00f2fe); }

  /* PERSON ROUTINES (reuses .sug-conf / .mem-group styling) */
  .proutine-item {
    padding: 6px 0; border-top: 1px dashed var(--line);
  }
  .mem-group .proutine-item:first-of-type { border-top: none; }
  .proutine-desc { font-size: 11px; color: var(--text); line-height: 1.45; }
  .proutine-meta { display: flex; align-items: center; gap: 7px; margin-top: 5px; }


  /* LOCAL LLM URL */
  .llm-url-row { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
  .llm-url-label {
    font-family: var(--font-mono); font-size: 9px; color: var(--text-dim);
    letter-spacing: 0.1em; white-space: nowrap;
  }
  .llm-url-input {
    flex: 1; min-width: 0;
    background: rgba(0, 242, 254, 0.04);
    border: 1px solid rgba(0, 242, 254, 0.2); color: var(--text);
    font-family: var(--font-mono); font-size: 10px; padding: 6px 8px; border-radius: 4px;
  }
  .llm-url-input:focus { outline: none; border-color: var(--cyan); }

  /* DOORBELL TRAINING */
  .dbt-intro {
    font-family: var(--font-mono); font-size: 11px; color: var(--text-dim);
    line-height: 1.5; margin-bottom: 12px; opacity: 0.85;
  }
  .dbt-controls { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
  .dbt-scan {
    border-color: var(--cyan); color: var(--cyan); white-space: nowrap;
  }
  .dbt-limit {
    width: 64px; background: rgba(0,242,254,0.04);
    border: 1px solid rgba(0,242,254,0.2); color: var(--text);
    font-family: var(--font-mono); font-size: 11px; padding: 6px 8px; border-radius: 4px;
  }
  .dbt-stat {
    font-family: var(--font-mono); font-size: 11px; color: var(--text-dim);
    letter-spacing: 0.04em;
  }
  .dbt-list { display: flex; flex-direction: column; gap: 5px; max-height: 320px; overflow-y: auto; }
  .dbt-empty {
    font-family: var(--font-mono); font-size: 11px; color: var(--text-dim);
    opacity: 0.7; padding: 14px 6px; text-align: center;
  }
  .dbt-row {
    display: grid; grid-template-columns: 84px 78px auto 1fr; gap: 8px;
    align-items: baseline; padding: 7px 9px;
    background: var(--bg-elev); border: 1px solid var(--line);
    border-left: 2px solid rgba(0,242,254,0.3);
    border-radius: 4px; font-family: var(--font-mono); font-size: 11px;
  }
  .dbt-row.dbt-notable { border-left-color: var(--amber, #ffb300); }
  .dbt-ts { color: var(--text-dim); white-space: nowrap; }
  .dbt-src {
    text-transform: uppercase; font-size: 9px; letter-spacing: 0.08em;
    padding: 2px 5px; border-radius: 3px; text-align: center; white-space: nowrap;
    color: var(--cyan); border: 1px solid rgba(0,242,254,0.3);
  }
  .dbt-src-backlog { color: #b48cff; border-color: rgba(180,140,255,0.4); }
  .dbt-src-eventmedia { color: #ffb300; border-color: rgba(255,179,0,0.4); }
  .dbt-cat {
    color: var(--text-dim); text-transform: uppercase; font-size: 9px;
    letter-spacing: 0.06em; align-self: center; white-space: nowrap;
  }
  .dbt-desc { color: var(--text); line-height: 1.4; }

  /* FLOOR PLAN EDITOR */
  .fp-editor { display: flex; flex-direction: column; gap: 4px; }
  /* .fp-editor-canvas is itself a COLUMN flex container and the SVG grows
     via flex: 1 1 0 — a plain height:100% on the SVG does NOT resolve against
     a flex-grown parent (indefinite height), so the SVG used to stick at its
     320px min-height while the canvas grew around it. Column direction is
     essential: in a row container flex-grow only widens the SVG. */
  .fp-editor-canvas { flex: 1 1 auto; min-height: 320px; display: flex; flex-direction: column; position: relative; }
  /* Satellite compass + scale bar: fixed over the plan, never intercepts drags. */
  .fp-sat-overlay { position: absolute; inset: 0; pointer-events: none; z-index: 5; }
  .fp-sat-compass { position: absolute; top: 10px; right: 12px; text-align: center; }
  .fp-sat-compass-lbl { font-size: 9px; font-family: var(--font-mono); color: var(--cyan); margin-top: 2px; }
  .fp-sat-scale { position: absolute; left: 12px; bottom: 12px; text-align: center; }
  .fp-sat-scale-lbl { font-size: 10px; font-family: var(--font-mono); color: var(--cyan); margin-bottom: 3px; text-shadow: 0 1px 2px rgba(0,0,0,0.8); }
  .fp-sat-scale-bar { display: flex; height: 6px; border: 1px solid var(--cyan); background: rgba(0,20,30,0.55); }
  .fp-sat-seg { flex: 1 1 0; }
  .fp-sat-seg.on { background: var(--cyan); }
  /* max-height: none undoes .fp-svg's 240px cap (min-height then wins over
     it, which is why the editor SVG used to stick at exactly 320px). */
  #fp-editor-svg { flex: 1 1 0; min-height: 320px; max-height: none; }
  /* Grundriss r4: map left, collapsible settings right (sticky, own scroll).
     The workbench gets a definite viewport height so BOTH columns fill the
     screen at any browser zoom: .fp-main (and its flex-grown canvas) and
     .fp-side stretch to the row height instead of the row being sized by
     content (3D preview + canvas minimum), which used to leave the map
     stuck at its min-height while the sidebar ran past the viewport. */
  .fp-workbench { display: flex; gap: 12px; align-items: stretch; height: calc(100vh - 56px); height: calc(100dvh - 56px); min-height: 480px; }
  .fp-main { flex: 1 1 0; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
  .fp-side { flex: 0 0 380px; min-width: 0; max-height: 100%; overflow-y: auto; overflow-x: hidden; position: sticky; top: 12px; padding: 10px; border: 1px solid var(--line); border-radius: var(--radius); background: rgba(255,255,255,0.02); }
  /* Short viewports (browser zoom 125%+): drop the 3D preview so the map
     gets the full height (it fits iff viewport >= ~673px). */
  @media (max-height: 680px) { .fp-3d-preview { display: none; } }
  .fp-side-sec { border: 1px solid var(--line); border-radius: var(--radius); margin-bottom: 10px; background: rgba(255, 255, 255, 0.02); }
  .fp-side-sec > summary { cursor: pointer; padding: 8px 10px; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.06em; color: var(--cyan); list-style: none; }
  .fp-side-sec > summary::-webkit-details-marker { display: none; }
  .fp-side-sec .fp-sec-body { padding: 0 10px 10px; }
  .fp-side-sec .fp-openings, .fp-side-sec .fp-cameras { margin-top: 0; border-top: none; padding-top: 0; }
  .fp-bg-row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 6px 0; }
  .fp-bg-coord-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin: 6px 0; }
  .fp-bg-coord-grid .cam-lbl { display: flex; align-items: center; gap: 6px; }
  .fp-bg-coord-grid .cam-lbl input { flex: 1 1 auto; min-width: 0; }
  .fp-bg-coord { width: 66px; }
  /* Lat/Lon: identical geometry, no number spinners (the Firefox spinner
     made one field look shifted/wider than the other). */
  #fp-sat-lat, #fp-sat-lon { width: 100%; box-sizing: border-box; height: 22px; -moz-appearance: textfield; appearance: textfield; }
  #fp-sat-lat::-webkit-outer-spin-button, #fp-sat-lat::-webkit-inner-spin-button,
  #fp-sat-lon::-webkit-outer-spin-button, #fp-sat-lon::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
  @media (max-width: 900px) {
    .fp-workbench { flex-direction: column; height: auto; min-height: 0; }
    .fp-main { flex: none; }
    .fp-editor-canvas { min-height: 480px; }
    #fp-editor-svg { min-height: 480px; }
    .fp-side { flex: none; width: 100%; max-height: none; position: static; }
  }
  /* Grundriss r6: compact side lists — add buttons in a 2-col grid that never
     overflow the 380px column, rows stay tight, coord inputs readable. */
  .fp-side-sec:last-child { margin-bottom: 0; }
  .op-add { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-bottom: 8px; }
  .op-add .ctrl { white-space: nowrap; text-align: center; padding: 5px 4px; font-size: 9px; }
  .op-row { gap: 5px; padding: 4px 0; }
  .cam-row { gap: 5px; padding: 4px 0; }
  .cam-cov { margin-left: 0; }
  .fp-bg-coord { width: 74px; text-align: center; }
  .fp-bg-coord::-webkit-inner-spin-button, .fp-bg-coord::-webkit-outer-spin-button { -webkit-appearance: none; margin: 0; }
  input[type="number"].fp-bg-coord { -moz-appearance: textfield; appearance: textfield; }
  .diag-row .label {
    font-size: 11px; color: var(--text-dim);
    letter-spacing: 0.15em; text-transform: uppercase;
  }
  .diag-row .btn {
    padding: 6px 12px;
    border: 1px solid var(--cyan-dim);
    border-radius: var(--radius);
    color: var(--cyan);
    background: transparent;
    font-family: var(--font-mono);
    font-size: 10px; letter-spacing: 0.2em;
    text-transform: uppercase;
    cursor: pointer;
    transition: all 0.25s;
  }
  .diag-row .btn:hover {
    background: rgba(0, 242, 254, 0.1);
    box-shadow: 0 0 12px var(--cyan-glow);
    transform: translateY(-1px);
  }

  /* FOOTER */
  .footer {
    display: grid;
    grid-template-columns: auto 1fr auto;
    align-items: center;
    gap: 24px;
    padding: 10px 20px;
    border-top: 1px solid var(--line);
    border-radius: 0 0 var(--radius-lg) var(--radius-lg);
    font-family: var(--font-mono);
    font-size: 10px; letter-spacing: 0.2em;
    color: var(--text-dim);
    text-transform: uppercase;
    background: linear-gradient(to right, rgba(5, 7, 9, 0.5), transparent, rgba(5, 7, 9, 0.5));
  }
  .footer .mid { text-align: center; color: var(--cyan-dim); }
  .footer .hl { color: var(--cyan); }

  /* TOASTS */
  .toast-wrap {
    position: fixed;
    bottom: 20px; right: 20px;
    z-index: 9999;
    display: flex; flex-direction: column; gap: 8px;
    align-items: flex-end;
  }
  .toast {
    padding: 10px 16px;
    background: var(--bg-elev);
    border: 1px solid var(--cyan-dim);
    border-radius: var(--radius);
    color: var(--cyan);
    font-family: var(--font-mono);
    font-size: 12px; letter-spacing: 0.1em;
    box-shadow: 0 0 20px var(--cyan-glow);
    transition: opacity 0.3s, transform 0.3s;
    backdrop-filter: blur(8px);
  }
  .toast.err { border-color: var(--red); color: var(--red); box-shadow: 0 0 20px rgba(255,59,59,0.4); }
  .toast.out { opacity: 0; transform: translateX(20px); }

  /* #717 audit round 3: the same squeeze happens inside NARROW SETTINGS CARDS
     on wide viewports (the settings grid is container-sized, the media query
     below is viewport-sized). Guarantee the label a usable minimum and let the
     time pair shrink into whatever room is left — at every width. */
  .cfg-row:has(input[type="time"]) { grid-template-columns: minmax(130px, 1fr) auto; }
  .cfg-row:has(input[type="time"]) > span { min-width: 0; }
  .cfg-row:has(input[type="time"]) > span > span { flex: 0 0 auto; }
  .cfg-row:has(input[type="time"]) input[type="time"] { min-width: 0; flex: 1 1 0; }

  /* #717: rows pairing a label with two time inputs overflow narrow phones
     (.cfg-field carries min-width:140px). Stack them under 600px and let the
     time fields share the row width instead. */
  @media (max-width: 600px) {
    .cfg-row:has(input[type="time"]) { grid-template-columns: 1fr; gap: 5px; }
    .cfg-row:has(input[type="time"]) > label { grid-column: 1; }
    .cfg-row:has(input[type="time"]) > span { grid-column: 1; }
    .cfg-row:has(input[type="time"]) input[type="time"] { min-width: 0; flex: 1 1 0; }
  }

  /* MOBILE */
  @media (max-width: 900px) {
    .menu-btn { display: flex; }
    /* the search box wraps to the left edge here; a right-aligned dropdown
       would hang off the left side of the screen */
    .gsearch-results { right: auto; left: 0; }
    .app { padding: 12px; gap: 12px; }
    .grid { grid-template-columns: 1fr; }
    .masthead {
      grid-template-columns: auto 1fr auto;
      gap: 10px;
      padding: 10px 12px;
    }
    .brand { font-size: 14px; letter-spacing: 0.25em; }
    .greeting { font-size: 11px; letter-spacing: 0.15em; }
    .clock .time { font-size: 18px; }
    .clock .date { display: none; }
    .room-name { font-size: 28px; }
    .anchor { padding: 20px 16px; min-height: 280px; }
    .anchor::before { width: 320px; height: 320px; }
    .anchor::after  { width: 200px; height: 200px; animation: none; }
    .reactor { width: 56px; height: 56px; margin-bottom: 18px; }
    .settings-grid { grid-template-columns: 1fr; }
    .areas { grid-template-columns: repeat(2, 1fr); }
    .log { max-height: 320px; }
    .footer { grid-template-columns: 1fr; text-align: center; gap: 4px; padding: 10px; }
    .footer .mid, .footer > div:last-child { display: none; }
  }
  /* CENTER: camera (primary) + residence overview, side by side */
  .c-center { display: grid; grid-template-columns: 1.5fr 1fr; gap: 16px; align-items: start; min-width: 0; }
  .c-center > .panel { min-width: 0; }
  @media (max-width: 1280px) { .c-center { grid-template-columns: 1fr; } }

  .c-camera { display: flex; flex-direction: column; }
  .cam-sel { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
  .camchip {
    font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.05em; color: var(--text-dim);
    border: 1px solid var(--line); padding: 4px 9px; cursor: pointer; transition: all 0.2s; white-space: nowrap;
  }
  .camchip:hover { border-color: var(--line-hot); color: var(--cyan); }
  .camchip.on { color: var(--cyan); border-color: var(--line-hot); background: rgba(0,242,254,0.08); }
  .camchip.evt { color: var(--red); border-color: rgba(255,77,109,0.5); background: rgba(255,77,109,0.08); }
  /* HD/SD stream selector (9.221.0): a compact quality-chip row under the
     camera picker. Empty (one/no stream) ⇒ collapsed, no stray gap. */
  .cam-quality { display: flex; gap: 5px; flex-wrap: wrap; }
  .cam-quality:not(:empty) { margin-bottom: 10px; }
  .qualchip {
    font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.08em; color: var(--text-dim);
    border: 1px solid var(--line); border-radius: 3px; padding: 2px 8px; cursor: pointer;
    transition: all 0.2s; white-space: nowrap;
  }
  .qualchip:hover { border-color: var(--line-hot); color: var(--cyan); }
  .qualchip.on { color: var(--cyan); border-color: var(--line-hot); background: rgba(0,242,254,0.08); }
  .cam-feed {
    position: relative; width: 100%; min-height: 220px; overflow: hidden;
    border: 1px solid var(--line); background: #05090f; border-radius: 4px;
  }
  .cam-feed img { display: block; width: 100%; height: auto; }
  .cam-none {
    position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
    color: var(--text-faint); font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.1em;
  }
  .cam-vig { position: absolute; inset: 0; z-index: 3; pointer-events: none;
    background: radial-gradient(ellipse 78% 80% at 50% 46%, transparent 55%, rgba(0,0,0,0.7) 100%); }
  .cam-scan { position: absolute; inset: 0; z-index: 4; pointer-events: none; opacity: 0.35;
    background: linear-gradient(rgba(0,0,0,0) 50%, rgba(0,0,0,0.22) 50%),
                linear-gradient(90deg, rgba(255,0,0,0.05), rgba(0,255,0,0.02), rgba(0,0,255,0.05));
    background-size: 100% 3px, 7px 100%; }
  /* #717 audit round 3: scoped to the camera-feed overlay tag — unscoped it
     also hit the "CAM n" chips in the editor's camera rows, which then flew
     out of their row and stacked over the card heading. */
  .cam-feed .cam-tag { position: absolute; top: 8px; left: 10px; z-index: 6; font-family: var(--font-mono);
    font-size: 9px; letter-spacing: 0.08em; color: rgba(0,242,254,0.7); }
  .cam-focus { position: absolute; top: 8px; right: 10px; z-index: 6; font-family: var(--font-mono);
    font-size: 9px; letter-spacing: 0.08em; color: var(--red); display: flex; align-items: center; gap: 5px;
    background: rgba(8,12,20,0.72); padding: 3px 8px; border: 1px solid rgba(255,77,109,0.4); }
  .cam-focus i { width: 6px; height: 6px; border-radius: 50%; background: var(--red); animation: camblink 1.1s steps(1) infinite; }
  @keyframes camblink { 50% { opacity: 0; } }
  .cam-strip { display: flex; justify-content: space-between; font-family: var(--font-mono); font-size: 11px;
    letter-spacing: 0.05em; color: var(--cyan); padding: 9px 2px 0; margin-top: 10px; border-top: 1px solid var(--line); }
  .cam-strip b { color: var(--text); }
  /* RESIDENCE OVERVIEW — architectural data-merge overlay */
  #house3d { filter: drop-shadow(0 0 12px rgba(0, 242, 254, 0.10)); }
  .res-banner { position: absolute; top: 10px; left: 13px; z-index: 8; pointer-events: none; }
  .res-banner-t { font-family: var(--font-display); font-size: 11px; font-weight: 700; letter-spacing: 0.16em; color: var(--cyan); text-shadow: 0 0 12px rgba(0,242,254,0.35); }
  .res-banner-s { font-family: var(--font-mono); font-size: 7.5px; letter-spacing: 0.22em; color: var(--text-dim); margin-top: 3px; }
  .res-stat { position: absolute; top: 9px; right: 13px; z-index: 8; pointer-events: none; display: flex; gap: 16px; }
  .res-stat-i { text-align: right; }
  .res-stat-i label { display: block; font-family: var(--font-mono); font-size: 7px; letter-spacing: 0.2em; color: var(--text-dim); }
  .res-stat-i b { font-family: var(--font-display); font-size: 13px; font-weight: 500; color: var(--cyan); letter-spacing: 0.04em; }

  .res-callouts { position: absolute; inset: 0; z-index: 7; pointer-events: none; }
  .res-co { position: absolute; display: flex; align-items: center; opacity: 0; animation: coIn 0.5s ease forwards; }
  @keyframes coIn { to { opacity: 1; } }
  .res-co.left  { left: 13px;  flex-direction: row; }
  .res-co.right { right: 13px; flex-direction: row-reverse; }
  .res-co-label { padding: 4px 9px; background: rgba(6, 11, 20, 0.80); border: 1px solid var(--line);
    border-left: 2px solid var(--cyan-dim); min-width: 116px; backdrop-filter: blur(2px); }
  .res-co.right .res-co-label { border-left: 1px solid var(--line); border-right: 2px solid var(--cyan-dim); text-align: right; }
  .res-co-t { font-family: var(--font-display); font-size: 9.5px; font-weight: 500; letter-spacing: 0.12em; color: var(--text); }
  .res-co-l { font-family: var(--font-mono); font-size: 7.5px; letter-spacing: 0.05em; color: var(--text-dim); margin-top: 2px; }
  .res-co-line { width: 60px; height: 1px; background: linear-gradient(90deg, var(--cyan-dim), transparent); }
  .res-co.right .res-co-line { background: linear-gradient(270deg, var(--cyan-dim), transparent); }
  .res-co-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--cyan); box-shadow: 0 0 7px var(--cyan); margin-left: -3px; flex: none; }
  .res-co.right .res-co-dot { margin-left: 0; margin-right: -3px; }
  .res-co.occ .res-co-label { border-left-color: var(--cyan); }
  .res-co.occ.right .res-co-label { border-right-color: var(--cyan); border-left-color: var(--line); }
  .res-co.occ .res-co-t { color: var(--cyan); }
  .res-co.occ .res-co-line { background: linear-gradient(90deg, var(--cyan), transparent); }
  .res-co.occ.right .res-co-line { background: linear-gradient(270deg, var(--cyan), transparent); }
  .res-co.dom .res-co-label { border-left-color: var(--red); box-shadow: 0 0 16px rgba(255,77,109,0.20); }
  .res-co.dom .res-co-t { color: var(--red); }
  .res-co.dom .res-co-dot { background: var(--red); box-shadow: 0 0 9px var(--red); }
  .res-co.dom .res-co-line { background: linear-gradient(90deg, var(--red), transparent); }
  @media (max-width: 1480px) {
    .res-co-label { min-width: 96px; padding: 3px 7px; }
    .res-co-line { width: 34px; }
    .res-co-l { font-size: 7px; }
  }
  /* RESIDENCE TAB — full-width house with style template */
  .res-tab { display: block; }
  .mmwave-panel { margin-top: 12px; }
  .mmwave-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 8px; margin-top: 8px; }
  .mmwave-empty { color: var(--text-dim); font-size: 11px; font-family: var(--font-mono); padding: 12px; grid-column: 1 / -1; }
  .mmwave-room { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 6px; background: rgba(0,0,0,0.2); }
  .mmwave-room.live { border-color: rgba(0,245,160,0.35); background: rgba(0,245,160,0.05); }
  .mmwave-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--text-faint); flex: none; }
  .mmwave-dot.on { background: var(--green); box-shadow: 0 0 8px var(--green); animation: mmwavePulse 2s ease-in-out infinite; }
  @keyframes mmwavePulse { 0%,100% { opacity: 1; } 50% { opacity: 0.45; } }
  .mmwave-name { font-size: 12px; color: var(--text); font-family: var(--font-display); letter-spacing: 0.03em; }
  .mmwave-meta { font-size: 9px; color: var(--text-dim); font-family: var(--font-mono); letter-spacing: 0.05em; margin-top: 2px; }
  .mmwave-out { color: var(--amber); font-size: 8px; font-family: var(--font-mono); }
  .doclib-controls { display: flex; gap: 8px; margin: 8px 0; align-items: center; flex-wrap: wrap; }
  .doclib-q { flex: 1; min-width: 200px; font-size: 11px; }
  .doclib-list { display: flex; flex-direction: column; gap: 4px; margin-top: 6px; }
  .doclib-row { display: flex; justify-content: space-between; padding: 6px 8px; border: 1px solid var(--line); border-radius: 5px; background: rgba(0,0,0,0.2); align-items: center; }
  .doclib-row-r { display: flex; align-items: center; gap: 8px; }
  .doclib-del { background: transparent; border: 1px solid var(--line); color: var(--text-dim); border-radius: 3px; font-size: 9px; cursor: pointer; padding: 2px 6px; line-height: 1; }
  .doclib-del:hover { color: var(--red, #ff6b81); border-color: var(--red, #ff6b81); }
  .doclib-watch { display: flex; gap: 8px; margin: 6px 0; align-items: center; }
  .doclib-watch-field { flex: 1; min-width: 200px; font-size: 11px; }
  .doclib-name { font-size: 11px; color: var(--text); font-family: var(--font-mono); }
  .doclib-chunks { font-size: 9px; color: var(--text-dim); font-family: var(--font-mono); }
  .doclib-hit { padding: 8px 10px; border: 1px solid var(--line); border-left: 2px solid var(--cyan); border-radius: 5px; background: rgba(0,242,254,0.03); margin-bottom: 6px; }
  .doclib-hit-src { font-size: 9px; color: var(--cyan); font-family: var(--font-mono); letter-spacing: 0.05em; margin-bottom: 3px; }
  .doclib-hit-txt { font-size: 11px; color: var(--text); line-height: 1.5; }
  .diag-list { display: flex; flex-direction: column; gap: 5px; margin-top: 6px; }
  .diag-row { padding: 7px 9px; border: 1px solid var(--line); border-radius: 5px; background: rgba(0,0,0,0.2); }
  /* #717 audit round 3: dot leads, name follows, status pinned right */
  .diag-row-head { display: flex; align-items: center; gap: 6px; }
  .diag-name { font-size: 11px; color: var(--text); font-family: var(--font-display); font-weight: 600; }
  .diag-detail { font-size: 9.5px; color: var(--text-dim); margin-top: 2px; line-height: 1.4; }
  .diag-dot { font-size: 9px; margin-right: 4px; }
  .diag-st { font-size: 9px; font-family: var(--font-mono); letter-spacing: 0.06em; margin-left: auto; }
  .ilog-learned { font-size: 10.5px; color: var(--green); margin-bottom: 10px; font-family: var(--font-mono); }
  .ilog-item { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; background: rgba(0,0,0,0.18); }
  .ilog-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .ilog-kind { font-family: var(--font-mono); font-size: 9px; padding: 2px 6px; border-radius: 4px; letter-spacing: 0.05em; }
  .ilog-confirmed { background: rgba(255,107,129,0.14); color: #ff6b81; border: 1px solid #ff6b81; }
  .ilog-unresolved { background: rgba(255,180,0,0.14); color: var(--amber); border: 1px solid var(--amber); }
  .ilog-investigating { background: rgba(0,242,254,0.10); color: var(--cyan); border: 1px solid var(--cyan); }
  .ilog-when { font-size: 10px; color: var(--text-dim); font-family: var(--font-mono); }
  .ilog-what { font-size: 11.5px; color: var(--text); margin: 6px 0; }
  .ilog-snap { max-width: 100%; border-radius: 6px; border: 1px solid var(--line); margin: 4px 0 8px; display: block; }
  .ilog-actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .ilog-btn { font-family: var(--font-mono); font-size: 9px; padding: 5px 10px; border-radius: 5px; cursor: pointer; background: transparent; border: 1px solid var(--line); color: var(--text-dim); }
  .ilog-btn:hover { color: var(--text); }
  .ilog-real.ilog-on { background: rgba(255,107,129,0.18); color: #ff6b81; border-color: #ff6b81; }
  .ilog-false.ilog-on { background: rgba(0,245,160,0.15); color: var(--green); border-color: var(--green); }
  .diag-ok { color: var(--green); }
  .diag-warn { color: var(--amber); }
  .diag-idle { color: var(--text-dim); }
  .diag-down { color: #ff6b81; }
  .haz-row { display: flex; align-items: center; justify-content: space-between; margin: 10px 0 6px; }
  .haz-label { font-size: 10px; font-family: var(--font-mono); color: var(--text-dim); letter-spacing: 0.06em; }
  .haz-feeds { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
  .haz-feeds .toggle-btn { font-size: 9px; padding: 5px 8px; }
  .haz-loc { font-size: 10.5px; color: var(--text-dim); font-family: var(--font-mono); margin-bottom: 10px; }
  .haz-override, .haz-tune { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
  .haz-in { width: 90px; background: rgba(0,0,0,0.25); border: 1px solid var(--line); border-radius: 5px; color: var(--text); font-size: 11px; padding: 5px 8px; }
  .haz-body { margin-top: 10px; }
  .haz-clear { font-size: 12px; color: var(--green); padding: 8px 0; }
  .haz-item { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--text); padding: 5px 0; border-bottom: 1px solid rgba(255,255,255,0.04); }
  .haz-badge { font-family: var(--font-mono); font-size: 9px; padding: 2px 6px; border-radius: 4px; letter-spacing: 0.04em; white-space: nowrap; }
  .haz-quake { background: rgba(255,180,0,0.15); color: var(--amber); border: 1px solid var(--amber); }
  .haz-wx { background: rgba(255,107,129,0.14); color: #ff6b81; border: 1px solid #ff6b81; }
  .haz-dis { background: rgba(0,242,254,0.12); color: var(--cyan); border: 1px solid var(--cyan); }
  .diag-off { color: var(--text-faint); }
  .mode-grid { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .mode-chip { font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.05em; text-transform: uppercase; padding: 6px 12px; border-radius: 5px; cursor: pointer; background: rgba(0,0,0,0.25); border: 1px solid var(--line); color: var(--text-dim); transition: all 0.15s; }
  .mode-chip:hover { border-color: var(--cyan); color: var(--text); }
  .mode-chip-on { background: rgba(0,242,254,0.12); border-color: var(--cyan); color: var(--cyan); font-weight: 600; }
  .mode-active-tag { color: var(--cyan); font-weight: 600; }
  .energy-cfg { margin: 6px 0 10px; padding-bottom: 8px; border-bottom: 1px solid var(--line); }
  .energy-cfg-label { display: block; font-size: 9px; color: var(--text-dim); font-family: var(--font-mono); text-transform: uppercase; letter-spacing: 0.06em; margin-bottom: 3px; }
  .energy-meter-live { font-size: 10.5px; color: var(--text); font-family: var(--font-mono); margin-top: 4px; }
  .energy-agency { display: flex; align-items: center; gap: 6px; margin: 8px 0; flex-wrap: wrap; }
  .energy-agency-label { font-size: 10px; color: var(--text-dim); font-family: var(--font-mono); text-transform: uppercase; letter-spacing: 0.06em; margin-right: 2px; }
  .energy-advice { font-size: 11px; color: var(--text); line-height: 1.5; padding: 7px 9px; border: 1px solid var(--line); border-left: 2px solid var(--cyan); border-radius: 5px; background: rgba(0,242,254,0.03); margin-bottom: 6px; }
  .energy-run-head { font-size: 9px; color: var(--text-dim); font-family: var(--font-mono); text-transform: uppercase; letter-spacing: 0.06em; margin: 8px 0 4px; }
  .energy-run-row { display: flex; justify-content: space-between; padding: 5px 8px; border: 1px solid var(--line); border-radius: 4px; background: rgba(0,0,0,0.2); margin-bottom: 3px; }
  .energy-run-name { font-size: 10.5px; color: var(--text); font-family: var(--font-mono); }
  .energy-run-w { font-size: 9.5px; color: var(--amber); font-family: var(--font-mono); }
  .energy-locked { color: var(--text-faint); }
  .bio-list { display: flex; flex-direction: column; gap: 4px; margin-top: 6px; }
  .bio-row { display: flex; justify-content: space-between; padding: 6px 9px; border: 1px solid var(--line); border-radius: 5px; background: rgba(0,0,0,0.2); }
  .bio-kind { font-size: 10.5px; color: var(--text); font-family: var(--font-mono); text-transform: capitalize; }
  .bio-val { font-size: 10.5px; color: var(--cyan); font-family: var(--font-mono); }
  .vecbk { margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--line); }
  .vecbk-row { display: flex; justify-content: space-between; align-items: center; }
  .vecbk-label { font-size: 11px; color: var(--text); font-family: var(--font-display); letter-spacing: 0.03em; }
  .vecbk-state { font-size: 10px; font-family: var(--font-mono); letter-spacing: 0.05em; }
  .vecbk-on { color: var(--green); }
  .vecbk-off { color: var(--amber); }
  .vecbk-hint { font-size: 9.5px; color: var(--text-dim); margin: 5px 0 7px; line-height: 1.5; }

  .res-main { display: flex; flex-direction: column; }
  .res-controls { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 12px; flex-wrap: wrap; }
  .res-angles { display: flex; gap: 4px; flex-wrap: wrap; }
  .res-style { display: flex; align-items: center; gap: 8px; }
  .res-style > label { font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.18em; color: var(--text-dim); }
  .res-style-sel {
    background: var(--bg); color: var(--cyan); border: 1px solid var(--line);
    font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.05em; padding: 6px 11px;
    border-radius: var(--radius); outline: none; cursor: pointer;
  }
  .res-style-sel:hover { border-color: var(--line-hot); }
  .door-map { margin-top: 14px; border-top: 1px solid var(--line); padding-top: 12px; }
  .door-map-head { font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.18em; color: var(--text-dim); margin-bottom: 10px; }
  .door-map-hint { color: var(--line-hot); letter-spacing: 0.08em; }
  .door-map-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 8px 16px; }
  .door-map-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .door-map-row > label { font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.08em; color: var(--text-dim); white-space: nowrap; }
  .door-map-sel {
    background: var(--bg); color: var(--cyan); border: 1px solid var(--line);
    font-family: var(--font-mono); font-size: 10px; padding: 5px 9px;
    border-radius: var(--radius); outline: none; cursor: pointer; flex: 1 1 auto; min-width: 0;
  }
  .door-map-sel:hover { border-color: var(--line-hot); }
  .res-wrap-big { min-height: 560px; }
  .res-wrap-big .house3d-scene { height: 560px; }
  .h3d-roof { position: absolute; }
  .h3d-roof-gable { position: absolute; backface-visibility: hidden; }

  /* ───────────────── PHONE (≤600px) ───────────────── */
  @media (max-width: 600px) {
    .app { padding: 8px; gap: 10px; overflow-x: hidden; }

    /* top tab bar: scroll horizontally instead of overflowing; comfortable tap height */
    .tab-bar { overflow-x: auto; flex-wrap: nowrap; padding: 0 2px; scrollbar-width: none; -webkit-overflow-scrolling: touch; }
    .tab-bar::-webkit-scrollbar { display: none; }
    .tab { padding: 11px 13px; font-size: 10px; letter-spacing: 0.1em; white-space: nowrap; flex: 0 0 auto; }

    /* masthead compact */
    .masthead { padding: 9px 10px; gap: 8px; }
    .ld-state { display: none; }
    /* Let the brand row wrap and ellipsize instead of spilling the version badge
       off the right edge on a phone (#717 "version doesn't fit the screen"). */
    .brand { font-size: 13px; letter-spacing: 0.2em; gap: 8px; flex-wrap: wrap; row-gap: 2px; }
    .brand > span:not(.status-badge) { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .status-badge { margin-left: 0; padding: 2px 6px; font-size: 0.58rem; letter-spacing: 0.5px; }
    .greeting { font-size: 10px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .clock .time { font-size: 16px; }
    /* hide the search box on phones — too little room beside the clock/lockdown */
    .masthead-right { gap: 8px; }
    .gsearch { display: none; }
    .gsearch-results { width: 80vw; }

    /* dominant-room hero smaller */
    .room-name { font-size: 24px; }
    .anchor { padding: 16px 12px; min-height: 240px; }

    /* residence 3D scene shorter so the model + its controls fit one phone screen */
    .floorplan-wrap, .res-wrap-big { min-height: 340px; }

    /* Logs: a fixed tag column leaves too little for the message on a phone, so
       stack — timestamp + tag on one line, the full-width message below. The tag
       column becomes 1fr here, so even long tags (e.g. WORKING_MEMORY) show in
       full without clipping or overlap. */
    .log-entry { grid-template-columns: 56px 1fr; gap: 4px 8px; }
    .log-msg { grid-column: 1 / -1; }
  }

  /* #717 audit: the rules below are generic component styles (mode bindings,
     config pickers, 3D-view controls). They sat inside the @media
     (max-width: 600px) block above because that block was never closed
     (since 9.244.0) - on desktop every one of them was dead: map-editor
     rows fell back to the fat base .ctrl buttons, Betriebsmodus rows lost
     their spacing, the view-lock button was unstyled. Close the mobile
     block here; the residence overlays further down get their own
     @media (max-width: 600px) wrapper again. */

  .mode-auto-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 8px 0 10px; }
  .mode-auto-label { font-size: 10px; line-height: 1.4; color: var(--text-dim); letter-spacing: 0.02em; }
  .mode-bindings { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line); }
  .mode-bind-head { font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.1em; color: var(--cyan-dim); margin-bottom: 8px; }
  /* #717 audit: Betriebsmodus/Film rows — the long entity selects used to
     overflow the card edge; keep them inside the row with even spacing. */
  .mode-bind-row { display: flex; align-items: center; gap: 10px; margin: 8px 0; flex-wrap: wrap; row-gap: 8px; }
  .mode-bind-row > label { font-size: 10px; color: var(--text-dim); min-width: 92px; flex: 0 0 auto; }
  .mode-bind-row select, .mode-bind-row input { min-width: 0; max-width: 100%; flex: 1 1 140px; box-sizing: border-box; }
  .mode-bind-sub { opacity: 0.55; }
  .mode-bind-empty { font-size: 10px; color: var(--text-dim); opacity: 0.6; }
  .area-chips { display: flex; flex-wrap: wrap; gap: 4px; flex: 1; }
  .area-chip { font-family: var(--font-mono); font-size: 9px; padding: 3px 8px; background: rgba(0,242,254,0.05); border: 1px solid var(--cyan-dim); color: var(--text-dim); border-radius: 4px; cursor: pointer; }
  .area-chip.on { color: var(--cyan); border-color: var(--cyan); background: rgba(0,242,254,0.16); }
  /* Config pickers (9.244.0): entity/enum/map controls in the Settings tabs. */
  .jx-map, .jx-streams, .jx-emulti, .jx-enum { width: 100%; }
  .jx-map-rows, .jx-streams-rows { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
  /* #717 audit: map-editor rows — symmetric, slim controls; the delete
     button sits beside the value field at the same height and turns red on
     hover; add-buttons are slim inline pills instead of wide blocks. */
  .jx-map-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; row-gap: 6px; }
  .jx-map-row .jx-mk, .jx-map-row .jx-mv { flex: 1 1 130px; min-width: 0; max-width: 100%; box-sizing: border-box; height: 30px; }
  .jx-arrow { color: var(--text-dim); font-family: var(--font-mono); font-size: 11px; flex: 0 0 auto; }
  .jx-mdel, .jx-cam-del, .jx-stream-del { flex: 0 0 30px; width: 30px; height: 30px; padding: 0; display: grid; place-items: center; box-sizing: border-box; }
  .jx-mdel:hover, .jx-cam-del:hover, .jx-stream-del:hover { color: var(--red, #ff5a5a); border-color: var(--red, #ff5a5a); background: rgba(255, 90, 90, 0.08); }
  /* slim inline pills for the add-buttons (NOT the del-buttons: a generic
     .jx-map .ctrl would out-specify .jx-mdel and fatten it back up) */
  .jx-madd, .jx-cam-add, .jx-stream-add { padding: 5px 12px; font-size: 9.5px; letter-spacing: 0.1em; border-radius: 6px; width: auto; flex: 0 0 auto; align-self: flex-start; }
  .jx-stream-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; row-gap: 6px; }
  .jx-stream-head .jx-stream-key { flex: 1 1 130px; min-width: 0; max-width: 100%; height: 30px; box-sizing: border-box; }
  .jx-stream-sub { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; row-gap: 6px; }
  .jx-stream-sub .jx-stream-label { flex: 0 0 90px; min-width: 0; height: 30px; box-sizing: border-box; }
  .jx-stream-sub .jx-stream-src { flex: 1 1 130px; min-width: 0; max-width: 100%; height: 30px; box-sizing: border-box; }
  .jx-map-empty { padding: 2px 0; }
  .jx-stream-cam { border: 1px solid var(--cyan-dim); border-radius: 6px; padding: 8px; display: flex; flex-direction: column; gap: 6px; }
  /* #717 audit: the older duplicate head/sub/key/label/src rules that used to
     sit here (which out-ranked and partially overrode the slim versions
     above) are removed; only the subs container stays. */
  .jx-stream-subs { display: flex; flex-direction: column; gap: 5px; padding-left: 10px; }
  .view-presets { display: flex; align-items: center; gap: 4px; margin: 0 0 8px; flex-wrap: wrap; }
  .view-btn { font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.08em; padding: 3px 9px; background: rgba(0,242,254,0.06); border: 1px solid var(--cyan-dim); color: var(--text-dim); border-radius: 4px; cursor: pointer; }
  .zoom-btn { font-family: var(--font-mono); font-size: 10px; padding: 2px 8px; background: rgba(0,242,254,0.06); border: 1px solid var(--cyan-dim); color: var(--text-dim); border-radius: 4px; cursor: pointer; }
  /* #717: lock toggle on the view preset bar — 🔒 = view frozen, 🔓 = zoomable */
  .zoom-btn.lock-btn { font-size: 11px; padding: 2px 7px; line-height: 1; }
  .zoom-btn.lock-btn.on { color: var(--green); border-color: var(--green); background: rgba(0, 245, 160, 0.10); }
  /* #717: lock button inside the round 3D navbar (same toggle as above) */
  .nav-lock { font-size: 13px; }
  .nav-lock.on { color: var(--green); background: rgba(0, 245, 160, 0.12); }
  .zoom-btn:hover { color: var(--cyan); border-color: var(--cyan); }
  .view-btn:hover, .view-btn.active { color: var(--cyan); border-color: var(--cyan); background: rgba(0,242,254,0.14); }
  .view-hint { font-family: var(--font-mono); font-size: 8px; letter-spacing: 0.06em; color: var(--text-dim); opacity: 0.6; margin-left: 4px; }
  #fp-3d-preview { cursor: grab; }
  #fp-3d-preview.dragging { cursor: grabbing; }

  /* residence overlays/controls stay compact on a narrow scene (mobile only) */
  @media (max-width: 600px) {
    .house3d-scene, .res-wrap-big .house3d-scene { height: 340px; }

    /* residence overlays: compact, avoid banner/stat collision on a narrow scene */
    .res-banner { top: 6px; left: 8px; }
    .res-banner-t { font-size: 9px; letter-spacing: 0.1em; }
    .res-banner-s { display: none; }
    .res-stat { top: 6px; right: 8px; gap: 9px; }
    .res-stat-i label { font-size: 7px; letter-spacing: 0.08em; }
    .res-stat-i b { font-size: 11px; }
    .res-stat-i:nth-child(3) { display: none; }   /* drop STYLE stat to save width */

    /* residence controls stack full-width; floor pills wrap with bigger tap targets */
    .res-controls { flex-direction: column; align-items: stretch; gap: 8px; }
    .res-style { width: 100%; }
    .res-style-sel { flex: 1 1 auto; }
    .floor-tabs { flex-wrap: wrap; gap: 6px; }
    .floor-tab { padding: 8px 14px; font-size: 9px; }

    /* let dense settings rows shrink within the viewport instead of overflowing */
    .model-row > *, .dbt-row > *, .ar-line2 > * { min-width: 0; }
    .log { max-height: 300px; }
  }

  /* ───────────────── very small phones (≤380px) ───────────────── */
  @media (max-width: 380px) {
    .tab { padding: 10px 10px; letter-spacing: 0.05em; }
    .brand { font-size: 12px; }
    .floor-tab { padding: 7px 11px; }
    .res-stat-i:nth-child(1) { display: none; }   /* keep BED/BATH + OCCUPIED only */
  }
  /* ── Memory tab ───────────────────────────────────────────────── */
  .mem-tab { padding: 4px 0 16px; }
  .mem-sub {
    color: var(--text-dim); font-size: 12px; line-height: 1.5;
    margin: 2px 2px 14px; font-family: var(--font-body);
  }
  .mem-teach {
    display: flex; gap: 8px; flex-wrap: wrap; align-items: center;
    margin-bottom: 16px;
  }
  .mem-people-toggle {
    display: flex; gap: 8px; align-items: center; cursor: pointer;
    margin: -8px 0 16px; font-size: 11px; color: var(--text-dim);
    font-family: var(--font-mono); letter-spacing: 0.02em;
  }
  .mem-people-toggle input { flex: 0 0 auto; cursor: pointer; }
  .mem-people-toggle b { color: var(--text); font-weight: 500; }
  .mem-people-hint { opacity: 0.7; }
  .mem-input {
    flex: 1 1 160px; min-width: 0;
    padding: 9px 12px;
    background: var(--bg-elev);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    color: var(--text);
    font-family: var(--font-body); font-size: 13px;
    transition: border-color 0.2s, box-shadow 0.2s;
  }
  .mem-input::placeholder { color: var(--text-faint); }
  .mem-input:focus {
    outline: none; border-color: var(--cyan);
    box-shadow: 0 0 10px rgba(0, 242, 254, 0.12);
  }
  .mem-select { flex: 0 0 130px; cursor: pointer; }
  .mem-btn {
    flex: 0 0 auto;
    padding: 9px 18px;
    border: 1px solid var(--cyan);
    border-radius: var(--radius);
    background: rgba(0, 242, 254, 0.1);
    color: var(--cyan);
    font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.14em;
    cursor: pointer; transition: all 0.2s;
  }
  .mem-btn:hover {
    background: rgba(0, 242, 254, 0.2);
    box-shadow: 0 0 12px rgba(0, 242, 254, 0.25);
  }
  .mem-btn:disabled {
    opacity: 0.4; cursor: not-allowed;
    border-color: var(--line); color: var(--text-faint);
    background: transparent; box-shadow: none;
  }
  .mem-status {
    min-height: 15px; margin: -8px 2px 14px; padding: 0 2px;
    font-family: var(--font-body); font-size: 12px; line-height: 1.3;
    color: var(--text-dim); transition: color 0.2s;
  }
  .mem-status.ok   { color: var(--green, #3fb950); }
  .mem-status.err  { color: var(--red, #ff5c6c); }
  .mem-status.warn { color: var(--amber, #e3b341); }
  .mem-list { display: flex; flex-direction: column; gap: 14px; }
  .mem-empty {
    color: var(--text-dim); font-size: 13px; text-align: center;
    padding: 28px 12px; font-family: var(--font-body);
  }
  .mem-group { display: flex; flex-direction: column; gap: 2px; }
  .mem-group-head {
    color: var(--cyan-dim); font-family: var(--font-mono);
    font-size: 10px; letter-spacing: 0.18em;
    padding: 2px 2px 6px; border-bottom: 1px solid var(--line);
    margin-bottom: 6px;
  }
  .mem-fact {
    display: flex; align-items: center; gap: 10px;
    padding: 9px 10px; border: 1px solid var(--line);
    border-left: 2px solid var(--cyan-dim);
    border-radius: var(--radius);
    background: var(--cyan-faint);
    transition: border-color 0.18s, background 0.18s;
  }
  .mem-fact:hover { border-color: var(--line-hot); background: rgba(0, 242, 254, 0.06); }
  .mem-kv { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .mem-key {
    color: var(--text-dim); font-family: var(--font-mono);
    font-size: 10px; letter-spacing: 0.06em; text-transform: uppercase;
  }
  .mem-val {
    color: var(--text); font-family: var(--font-body); font-size: 14px;
    word-break: break-word;
  }
  .mem-hedge { color: var(--amber); margin-left: 6px; font-weight: 600; cursor: help; }
  .mem-exp { margin-left: 6px; opacity: 0.6; cursor: help; }
  .mem-forget {
    flex: 0 0 auto; width: 26px; height: 26px;
    border: 1px solid var(--line); border-radius: 6px;
    background: transparent; color: var(--text-faint);
    font-size: 13px; line-height: 1; cursor: pointer;
    transition: all 0.18s;
  }
  .mem-forget:hover {
    border-color: var(--red); color: var(--red);
    background: rgba(255, 77, 109, 0.1);
  }

  /* ── Chat tab (issue #322) ──────────────────────────────────────────── */
  .chat-tab { padding: 4px 0 16px; }
  .chat-panel { display: flex; flex-direction: column; }
  .chat-log {
    flex: 1 1 auto;
    min-height: 240px;
    max-height: 56vh;
    overflow-y: auto;
    padding: 12px 4px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .chat-empty {
    color: var(--text-dim); font-size: 13px; font-style: italic;
    text-align: center; padding: 32px 16px; line-height: 1.6;
  }
  .chat-msg {
    display: flex; flex-direction: column; gap: 3px;
    max-width: 82%; padding: 8px 12px; border-radius: var(--radius);
    font-size: 13px; line-height: 1.5; word-wrap: break-word;
    white-space: pre-wrap;
  }
  .chat-who {
    font-family: var(--font-mono); font-size: 9px; letter-spacing: 0.08em;
    opacity: 0.7;
  }
  .chat-user {
    align-self: flex-end;
    background: var(--cyan-faint);
    border: 1px solid var(--line-hot);
    color: var(--text);
  }
  .chat-user .chat-who { color: var(--cyan-dim); text-align: right; }
  .chat-jarvis {
    align-self: flex-start;
    background: var(--bg-elev);
    border: 1px solid var(--line);
    color: var(--text);
  }
  .chat-jarvis .chat-who { color: var(--cyan); }
  .chat-error {
    align-self: flex-start;
    background: rgba(255, 77, 109, 0.08);
    border: 1px solid var(--red);
    color: var(--red);
  }
  .chat-error .chat-who { color: var(--red); }
  .chat-typing .chat-text { letter-spacing: 2px; opacity: 0.6; }
  .chat-compose {
    display: flex; gap: 8px; align-items: flex-end;
    padding-top: 10px; border-top: 1px solid var(--line);
  }
  .chat-input {
    flex: 1 1 auto;
    background: rgba(0, 0, 0, 0.4);
    border: 1px solid var(--line-hot);
    color: var(--text);
    border-radius: var(--radius);
    padding: 10px 12px;
    font-family: var(--font-body); font-size: 13px; line-height: 1.4;
    resize: none; max-height: 140px; min-height: 40px;
    outline: none;
  }
  .chat-input::placeholder { color: var(--text-faint); }
  .chat-input:focus { border-color: var(--cyan); }
  .chat-input:disabled { opacity: 0.5; }
  .chat-send {
    flex: 0 0 auto;
    background: var(--cyan-faint);
    border: 1px solid var(--line-hot);
    color: var(--cyan);
    border-radius: var(--radius);
    padding: 0 18px; height: 40px;
    font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.08em;
    cursor: pointer; transition: all 0.18s;
  }
  .chat-send:hover:not(:disabled) {
    background: var(--cyan); color: var(--bg); border-color: var(--cyan);
  }
  .chat-send:disabled { opacity: 0.5; cursor: default; }
  .chat-hint {
    margin-top: 8px; font-size: 10px; color: var(--text-dim);
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  }
  .chat-clear {
    background: transparent; border: none; color: var(--text-dim);
    text-decoration: underline; cursor: pointer; font-size: 10px;
    font-family: inherit; padding: 0;
  }
  .chat-clear:hover { color: var(--red); }

  /* ═══════════════════════════════════════════════════════════════════════
   * SETTINGS HUD VISUAL UPGRADE — uniform card chassis, pill toggles, aligned
   * inputs, sticky icon sub-nav with card counts + live filter. All rules are
   * scoped to .settings-page so no other tab is affected. (.settings-grid's
   * track sizing lives above so the max-width:900px single-column override
   * still wins on small screens.)
   * ═════════════════════════════════════════════════════════════════════ */
  .settings-page { display: flex; flex-direction: column; gap: 18px; padding-bottom: 32px; }

  /* Sticky sub-navigation dock */
  .settings-subnav {
    position: sticky; top: 0; z-index: 30;
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
    padding: 10px 12px;
    background: linear-gradient(180deg, rgba(6,15,24,0.96) 0%, rgba(4,10,16,0.93) 100%);
    border: 1px solid rgba(0,242,254,0.24); border-radius: 6px;
    backdrop-filter: blur(12px);
    box-shadow: 0 10px 30px rgba(0,0,0,0.65), inset 0 1px 0 rgba(0,242,254,0.14);
  }
  .settings-subnav-btn {
    position: relative; display: inline-flex; align-items: center; gap: 7px;
    padding: 7px 12px; background: rgba(10,22,34,0.7);
    border: 1px solid rgba(0,242,254,0.14); border-radius: 4px;
    color: var(--text-dim, #6e91a3);
    font-family: var(--font-mono, 'JetBrains Mono', monospace);
    font-size: 11px; font-weight: 500; letter-spacing: 0.08em; text-transform: uppercase;
    cursor: pointer; transition: all 0.16s ease;
  }
  .settings-subnav-btn svg.subnav-ico {
    width: 13px; height: 13px; stroke: currentColor; fill: none;
    stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; opacity: 0.8;
  }
  .settings-subnav-btn:hover {
    color: #dffaff; border-color: rgba(0,242,254,0.45);
    background: rgba(0,242,254,0.08); transform: translateY(-1px);
  }
  .settings-subnav-btn.active {
    color: #00f2fe;
    background: linear-gradient(180deg, rgba(0,242,254,0.18) 0%, rgba(0,242,254,0.05) 100%);
    border-color: rgba(0,242,254,0.8);
    box-shadow: 0 0 16px rgba(0,242,254,0.22), inset 0 -2px 0 #00f2fe;
  }
  .settings-subnav-btn .subnav-count {
    display: inline-flex; align-items: center; justify-content: center;
    min-width: 18px; height: 16px; padding: 0 5px; border-radius: 9px;
    font-size: 9px; background: rgba(0,242,254,0.12);
    color: rgba(165,235,255,0.85); border: 1px solid rgba(0,242,254,0.22);
  }
  .settings-subnav-btn.active .subnav-count {
    background: rgba(0,242,254,0.26); color: #fff; border-color: rgba(0,242,254,0.65);
  }
  .settings-filter-input {
    margin-left: auto; min-width: 210px; padding: 6px 11px;
    background: rgba(3,8,14,0.9); border: 1px solid rgba(0,242,254,0.26);
    border-radius: 4px; color: #dffaff;
    font-family: var(--font-mono, 'JetBrains Mono', monospace); font-size: 11px;
    outline: none; transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .settings-filter-input:focus { border-color: #00f2fe; box-shadow: 0 0 12px rgba(0,242,254,0.28); }

  /* Card chassis */
  .settings-page .panel {
    position: relative;
    background: linear-gradient(165deg, rgba(12,25,38,0.88) 0%, rgba(6,13,21,0.95) 100%);
    border: 1px solid rgba(0,242,254,0.18); border-radius: 6px; padding: 16px 18px;
    box-shadow: 0 6px 22px rgba(0,0,0,0.5), inset 0 1px 0 rgba(0,242,254,0.08);
    transition: border-color 0.18s ease, box-shadow 0.18s ease; overflow: hidden;
  }
  .settings-page .panel::before {
    content: ""; position: absolute; top: 0; left: 0; right: 0; height: 2px;
    background: linear-gradient(90deg, rgba(0,242,254,0.8), rgba(0,245,160,0.35) 55%, transparent 100%);
    opacity: 0.8; pointer-events: none;
  }
  .settings-page .panel:hover {
    border-color: rgba(0,242,254,0.38);
    box-shadow: 0 8px 28px rgba(0,0,0,0.62), 0 0 18px rgba(0,242,254,0.08);
  }
  .settings-page .panel > .head {
    display: flex; justify-content: space-between; align-items: center;
    padding-bottom: 10px; margin-bottom: 12px; border-bottom: 1px solid rgba(0,242,254,0.15);
    font-family: var(--font-display, 'Space Grotesk', sans-serif);
    font-size: 13px; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase;
    color: #e6fbff;
  }
  .settings-page .panel > .head .side {
    padding: 2px 8px; border-radius: 3px;
    background: rgba(0,242,254,0.1); border: 1px solid rgba(0,242,254,0.28);
    font-family: var(--font-mono, 'JetBrains Mono', monospace);
    font-size: 9.5px; font-weight: 500; letter-spacing: 0.12em; color: #00f2fe;
  }
  /* #717 audit: annotation blocks read as one coherent card at every zoom
     and width (faint full perimeter + left accent) instead of a stray
     floating vertical line next to the text. */
  .settings-page .mem-sub,
  .settings-page .appliance-intro,
  .settings-page .dbt-intro,
  .settings-page .home-cfg-hint {
    font-size: 11.5px; line-height: 1.5; color: rgba(168,206,224,0.82);
    background: rgba(0,20,34,0.45);
    border: 1px solid rgba(0,242,254,0.10);
    border-left: 2px solid rgba(0,242,254,0.42);
    padding: 7px 10px; border-radius: 0 6px 6px 0; margin-bottom: 12px;
    box-sizing: border-box;
  }

  /* Tactile pill switch (.toggle-btn) — one shape for every settings toggle */
  .settings-page .toggle-btn {
    position: relative; display: inline-flex; align-items: center; justify-content: flex-end;
    min-width: 64px; height: 26px; padding: 0 9px 0 28px; border-radius: 13px;
    font-family: var(--font-mono, 'JetBrains Mono', monospace);
    font-size: 10px; font-weight: 600; letter-spacing: 0.08em; cursor: pointer;
    transition: all 0.2s cubic-bezier(0.22,1,0.36,1); flex-shrink: 0;
  }
  .settings-page .toggle-btn::before {
    content: ""; position: absolute; top: 3px; left: 4px; width: 18px; height: 18px;
    border-radius: 50%; background: #5b7989; box-shadow: 0 1px 4px rgba(0,0,0,0.65);
    transition: transform 0.2s cubic-bezier(0.22,1,0.36,1), background 0.2s ease, box-shadow 0.2s ease;
  }
  .settings-page .toggle-btn.off {
    background: rgba(8,18,28,0.92); border: 1px solid rgba(90,130,150,0.35);
    color: #6d8d9e; justify-content: flex-end;
  }
  .settings-page .toggle-btn.on {
    background: linear-gradient(90deg, rgba(0,245,160,0.25) 0%, rgba(0,242,254,0.28) 100%);
    border: 1px solid rgba(0,245,160,0.78); color: #d6fff0;
    justify-content: flex-start; padding: 0 28px 0 9px; box-shadow: 0 0 12px rgba(0,245,160,0.22);
  }
  .settings-page .toggle-btn.on::before { transform: translateX(36px); background: #00f5a0; box-shadow: 0 0 8px #00f5a0; }
  /* Safety-gated switches ([data-confirm]) glow amber when armed */
  .settings-page .toggle-btn[data-confirm].on {
    background: linear-gradient(90deg, rgba(255,157,46,0.3) 0%, rgba(255,110,30,0.22) 100%);
    border-color: #ff9d2e; color: #ffe3be; box-shadow: 0 0 12px rgba(255,157,46,0.32);
  }
  .settings-page .toggle-btn[data-confirm].on::before { background: #ff9d2e; box-shadow: 0 0 8px #ff9d2e; }
  /* #717 audit round 3: action buttons with longer labels ("Set PIN",
     "Authenticate") must not wear the sliding switch knob — on them it
     landed mid-word. no-knob = plain centred pill, no knob. */
  .settings-page .toggle-btn.no-knob::before { content: none; }
  .settings-page .toggle-btn.no-knob { justify-content: center; padding: 0 12px; }

  /* Rows: label (+ description) on the left, control on the right */
  .settings-page .toggle-list,
  .settings-page .home-cfg,
  .settings-page .rule-list,
  .settings-page .pairing-list { display: flex; flex-direction: column; gap: 6px; }
  .settings-page .toggle-row,
  .settings-page .cfg-row,
  .settings-page .rule-row,
  .settings-page .pairing-row,
  .settings-page .diag-row {
    display: grid; grid-template-columns: 1fr auto; align-items: center; gap: 4px 14px;
    padding: 9px 11px; background: rgba(6,15,24,0.56);
    border: 1px solid rgba(0,242,254,0.08); border-radius: 5px;
    transition: background 0.14s ease, border-color 0.14s ease;
  }
  .settings-page .toggle-row:hover,
  .settings-page .cfg-row:hover,
  .settings-page .rule-row:hover,
  .settings-page .pairing-row:hover,
  .settings-page .diag-row:hover {
    background: rgba(0,242,254,0.05); border-color: rgba(0,242,254,0.24);
  }
  .settings-page .toggle-row .toggle-label,
  .settings-page .cfg-row > label,
  .settings-page .rule-row .rule-name,
  .settings-page .pairing-row .pairing-label {
    font-size: 12.5px; font-weight: 500; color: #e4f7ff; grid-column: 1;
  }
  .settings-page .toggle-row .toggle-desc,
  .settings-page .cfg-row > label .cfg-hint,
  .settings-page .cfg-row > label .cfg-sub,
  .settings-page .cfg-row > label .mode-bind-sub,
  .settings-page .rule-row .rule-desc {
    display: block; font-size: 11px; font-weight: 400; line-height: 1.4;
    color: rgba(140,180,200,0.78); grid-column: 1; margin-top: 2px;
  }
  .settings-page .toggle-row > .toggle-btn,
  .settings-page .toggle-row > .cfg-field,
  .settings-page .toggle-row > .notify-select,
  .settings-page .rule-row > .toggle-btn { grid-column: 2; grid-row: 1 / span 2; }
  /* Sub-row tree indentation for ↳ dependent settings */
  .settings-page .cfg-row.cfg-subrow {
    margin-left: 16px; border-left: 2px solid rgba(0,242,254,0.42);
    background: rgba(3,10,18,0.68); padding-left: 10px; border-radius: 0 4px 4px 0;
  }

  /* Inputs, selects & textareas */
  .settings-page .cfg-field,
  .settings-page .notify-select,
  .settings-page .op-field {
    padding: 6px 10px; background: rgba(3,9,15,0.92);
    border: 1px solid rgba(0,242,254,0.26); border-radius: 4px; color: #daf8ff;
    font-family: var(--font-mono, 'JetBrains Mono', monospace); font-size: 11.5px;
    outline: none; transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .settings-page .cfg-field:focus,
  .settings-page .notify-select:focus,
  .settings-page .op-field:focus { border-color: #00f2fe; box-shadow: 0 0 10px rgba(0,242,254,0.26); }
  .settings-page .cfg-num { width: 78px; text-align: right; }

  /* AI Models rack */
  .settings-page .model-list { display: flex; flex-direction: column; gap: 8px; }
  .settings-page .model-row {
    display: grid; grid-template-columns: 110px 135px 1fr; gap: 8px; align-items: center;
    padding: 10px 12px;
    background: linear-gradient(90deg, rgba(0,242,254,0.06) 0%, rgba(6,15,24,0.65) 100%);
    border: 1px solid rgba(0,242,254,0.16); border-left: 3px solid #00f2fe; border-radius: 5px;
  }
  .settings-page .model-label {
    font-family: var(--font-mono, 'JetBrains Mono', monospace);
    font-size: 11px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; color: #00f2fe;
  }
  .settings-page .model-row .model-hint,
  .settings-page .model-row .model-thinking-row { grid-column: 1 / -1; }
  .settings-page .model-thinking-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding-top: 6px; margin-top: 4px; border-top: 1px dashed rgba(0,242,254,0.15);
    font-size: 11px; color: #9ec6d8;
  }

  /* Area & entity chips */
  .settings-page .area-chips,
  .settings-page .pl-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .settings-page .area-chip,
  .settings-page .pl-chip {
    display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 14px;
    background: rgba(8,20,32,0.85); border: 1px solid rgba(0,242,254,0.22); color: #9ec6d8;
    font-family: var(--font-mono, 'JetBrains Mono', monospace); font-size: 10.5px;
    cursor: pointer; transition: all 0.15s ease;
  }
  .settings-page .area-chip.on {
    background: rgba(0,242,254,0.18); border-color: #00f2fe; color: #e8fdff;
    box-shadow: 0 0 10px rgba(0,242,254,0.2);
  }

  /* Observer / Memory telemetry grid */
  .settings-page .status-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(185px, 1fr)); gap: 7px; }
  .settings-page .status-row {
    display: flex; justify-content: space-between; align-items: center; padding: 8px 10px;
    background: rgba(5,13,21,0.72); border: 1px solid rgba(0,242,254,0.12); border-radius: 4px;
    font-family: var(--font-mono, 'JetBrains Mono', monospace); font-size: 11px;
  }
  .settings-page .status-row .k { color: rgba(145,185,205,0.82); font-size: 10px; text-transform: uppercase; letter-spacing: 0.06em; }
  .settings-page .status-row .v { color: #00f2fe; font-weight: 600; }

  /* Labeled toggle chips (hazard feeds, briefing includes) put their own text
     label INSIDE the button ("EARTHQUAKES ON", "WEATHER"), so the sliding-knob
     pill from the HUD upgrade would sit on top of the words. Keep these as
     compact, centered colored chips — no knob — so the label stays legible.
     (Fix for the 9.91.0 Settings HUD toggle overlap.) */
  .settings-page .haz-feeds .toggle-btn,
  .settings-page .haz-feeds .toggle-btn.on,
  .settings-page .haz-feeds .toggle-btn.off {
    min-width: 0; height: auto; padding: 5px 10px;
    justify-content: center; font-size: 9px; letter-spacing: 0.04em;
  }
  .settings-page .haz-feeds .toggle-btn::before { content: none; }

</style>
    `;
  }
}

// Register the custom element — must match webcomponent_name in panel registration
if (!customElements.get("jarvis-panel")) {
  customElements.define("jarvis-panel", JarvisPanel);
}

console.info(
  "%c JARVIS Panel %c v7.94.0 ",
  "color: #00f2fe; background: #050709; padding: 2px 6px;",
  "color: #567685; background: #0a0d12; padding: 2px 6px;"
);
