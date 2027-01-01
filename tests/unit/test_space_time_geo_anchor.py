"""GeoAnchor (kernel.space_time) — the backend half of the frontend
satellite calibration. It must speak exactly the frontend's coordinate
system (111320 m/deg, cos(lat) longitude shrink, same rotation sense),
so plan points round-trip through lat/lon without drift. PURE."""
import json
import math

import pytest


@pytest.fixture
def st(load):
    return load("kernel.space_time")


def _anchor(st, **kw):
    base = dict(lat=52.5200, lon=13.4050, rot=0.0, mpu=0.06096, ox=0.0, oy=0.0)
    base.update(kw)
    return st.GeoAnchor(**base)


# ── round trips ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("rot", [0.0, 37.0, 90.0, 270.0, 359.0])
@pytest.mark.parametrize("point", [(0.0, 0.0), (100.0, 0.0), (0.0, 100.0),
                                   (-123.5, 456.25), (2048.0, -1024.0)])
def test_plan_latlon_round_trip(st, rot, point):
    a = _anchor(st, rot=rot, ox=512.0, oy=384.0)
    lat, lon = a.plan_to_latlon(*point)
    x, y = a.latlon_to_plan(lat, lon)
    assert math.isclose(x, point[0], abs_tol=1e-6), (rot, point, x)
    assert math.isclose(y, point[1], abs_tol=1e-6), (rot, point, y)


@pytest.mark.parametrize("rot", [0.0, 45.0, 180.0])
def test_meters_round_trip(st, rot):
    a = _anchor(st, rot=rot, ox=10.0, oy=20.0)
    for point in [(0.0, 0.0), (300.0, -150.0)]:
        east, north = a.plan_to_meters(*point)
        x, y = a.meters_to_plan(east, north)
        assert math.isclose(x, point[0], abs_tol=1e-9)
        assert math.isclose(y, point[1], abs_tol=1e-9)


# ── formula pin (independent of the inverse) ─────────────────────────────────

def test_formula_matches_frontend_convention(st):
    # rot 0: +x east, +y south. plan (100, 0) = 100 * 0.06096 m east.
    a = _anchor(st, lat=52.0, lon=8.0, rot=0.0, mpu=0.06096)
    lat, lon = a.plan_to_latlon(100.0, 0.0)
    assert lat == 52.0  # no north component
    assert math.isclose(lon, 8.0 + 6.096 / (111320.0 * math.cos(math.radians(52.0))),
                        rel_tol=1e-12)
    # plan (0, 100) = 6.096 m south (negative north).
    lat, lon = a.plan_to_latlon(0.0, 100.0)
    assert math.isclose(lat, 52.0 - 6.096 / 111320.0, rel_tol=1e-12)
    assert lon == 8.0


def test_rotation_90_swaps_axes(st):
    # rot 90 (clockwise from north-up): plan +x points south, +y points west.
    a = _anchor(st, rot=90.0)
    east, north = a.plan_to_meters(100.0, 0.0)
    assert math.isclose(north, -6.096, abs_tol=1e-9)
    assert math.isclose(east, 0.0, abs_tol=1e-9)
    east, north = a.plan_to_meters(0.0, 100.0)
    assert math.isclose(east, -6.096, abs_tol=1e-9)
    assert math.isclose(north, 0.0, abs_tol=1e-9)


# ── settings round trip ───────────────────────────────────────────────────────

def test_settings_round_trip_dict_and_json(st):
    raw = {"lat": 52.5200, "lon": 13.4050, "rot": 37.0, "mpu": 0.0615,
           "ox": 512.0, "oy": 384.0, "enabled": True, "zoom": 17}
    a = st.GeoAnchor.from_settings(raw)
    assert a is not None and a.enabled is True
    assert a.to_settings() == {"lat": 52.5200, "lon": 13.4050, "rot": 37.0,
                               "mpu": 0.0615, "ox": 512.0, "oy": 384.0}
    # JSON-string input (how the config is stored) behaves identically.
    assert st.GeoAnchor.from_settings(json.dumps(raw)) == a


def test_from_settings_defaults_like_frontend(st):
    a = st.GeoAnchor.from_settings({"lat": 52.0, "lon": 8.0})
    assert a.mpu == st.PLAN_SCALE_MPU and a.rot == 0.0
    assert a.ox == 0.0 and a.oy == 0.0
    # mpu non-positive falls back to the plan scale; rot normalized.
    a = st.GeoAnchor.from_settings({"lat": 52.0, "lon": 8.0, "mpu": -1, "rot": 370})
    assert a.mpu == st.PLAN_SCALE_MPU and a.rot == 10.0


@pytest.mark.parametrize("raw", [{}, {"lat": 52.0}, {"lon": 8.0},
                                {"lat": 999.0, "lon": 8.0}, {"lat": "x", "lon": 8.0},
                                "not json", "{}", None, 42])
def test_from_settings_returns_none_on_bad_input(st, raw):
    assert st.GeoAnchor.from_settings(raw) is None


def test_geo_context_switch_disables_anchor(st):
    raw = {"lat": 52.0, "lon": 8.0}
    assert st.GeoAnchor.from_settings(raw).enabled is True
    assert st.GeoAnchor.from_settings(raw, geo_context=False).enabled is False


# ── plausibility / validity ───────────────────────────────────────────────────

def test_plausibility_bounds(st):
    assert _anchor(st).is_valid() and _anchor(st).is_plausible_scale()
    assert not _anchor(st, mpu=0.85).is_plausible_scale()  # ~14x off-scale
    assert not _anchor(st, mpu=0.0).is_valid()
    assert not _anchor(st, lat=91.0).is_valid()


def test_anchor_is_immutable(st):
    with pytest.raises(Exception):
        _anchor(st).lat = 1.0


# ── SpatialGraph carries the anchor (additive, optional) ───────────────────────

def test_graph_carries_geo_anchor_optionally(st):
    a = _anchor(st, rot=37.0)
    g = st.SpatialGraph.from_adjacency({"Kitchen": ["Hall"]}, geo_anchor=a)
    assert g.geo_anchor is a
    assert g.area("Kitchen") is not None  # graph queries unaffected
    g2 = st.SpatialGraph.from_adjacency({"Kitchen": ["Hall"]})
    assert g2.geo_anchor is None
