"""Unit tests for eli_imagery_resolver.

Pure, offline coverage of the open-imagery discovery logic (point-in-polygon,
licence classification, URL normalization, ranking) plus the on-disk cache
path with no live network. No HTTP is performed: the one cache test monkeypatches
the synchronous downloader.
"""
import json

import pytest


@pytest.fixture
def eli(load):
    return load("eli_imagery_resolver")


# ─── point-in-polygon (pure Python, no GIS deps) ──────────────────────────────
def test_point_in_ring_inside_and_bbox_reject(eli):
    square = [[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]
    assert eli._point_in_ring(5, 5, square) is True
    assert eli._point_in_ring(20, 5, square) is False   # outside bbox fast-reject
    assert eli._point_in_ring(-1, 5, square) is False


def test_point_in_polygon_hole_excluded(eli):
    outer = [[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]
    hole = [[4, 4], [4, 6], [6, 6], [6, 4], [4, 4]]
    poly = [outer, hole]
    assert eli._point_in_polygon_coords(2, 2, poly) is True    # inside outer, outside hole
    assert eli._point_in_polygon_coords(5, 5, poly) is False   # inside the hole


def test_geometry_multipolygon_second_poly_hit(eli):
    a = [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]
    b = [[[10, 10], [10, 12], [12, 12], [12, 10], [10, 10]]]
    geom = {"type": "MultiPolygon", "coordinates": [a, b]}
    hit, area = eli._geometry_contains_point(geom, 11, 11)     # lon,lat inside b
    assert hit is True and area is not None
    miss, _ = eli._geometry_contains_point(geom, 5, 5)
    assert miss is False


# ─── licence classification ───────────────────────────────────────────────────
@pytest.mark.parametrize("props", [
    {"url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/tile"},
    {"name": "Bing aerial", "url": "https://ecn.t0.tiles.virtualearth.net/"},
    {"url": "https://api.mapbox.com/v4/{z}/{x}/{y}"},
    {"name": "Only for OSM editing", "url": "https://x"},
    {"name": "CC-BY-NC imagery", "url": "https://x"},
    {"license_url": "https://creativecommons.org/licenses/by-nc/4.0/"},
    {"license_url": "https://creativecommons.org/licenses/by-nd/4.0/"},
])
def test_classify_restricted(eli, props):
    assert eli.classify_license(props) == "restricted"


@pytest.mark.parametrize("props", [
    {"license_url": "https://creativecommons.org/licenses/by/4.0/"},
    {"license_url": "https://www.etalab.gouv.fr/licence-ouverte"},
    {"url": "https://basemap.nationalmap.gov/x",
     "attribution": {"text": "USGS The National Map"},
     "license_url": "https://usgs.gov/open"},
    {"url": "https://geodata.pdok.nl/wmts"},   # host-based open, no licence_url
])
def test_classify_open(eli, props):
    assert eli.classify_license(props) == "open"


def test_classify_unknown(eli):
    assert eli.classify_license(
        {"name": "Mystery", "url": "https://example.com/{z}/{x}/{y}"}) == "unknown"
    assert eli.classify_license({}) == "unknown"


# ─── URL normalization ────────────────────────────────────────────────────────
def test_normalize_switch_and_zoom(eli):
    u, scheme = eli.normalize_tile_url(
        "https://{switch:a,b,c}.tiles/{zoom}/{x}/{y}.png", "tms")
    assert u == "https://a.tiles/{z}/{x}/{y}.png" and scheme == "xyz"


def test_normalize_tms_minus_y(eli):
    u, scheme = eli.normalize_tile_url("https://h/{z}/{x}/{-y}.png", "tms")
    assert scheme == "tms" and "{y}" in u and "{-y}" not in u


def test_normalize_wms_passthrough(eli):
    u, scheme = eli.normalize_tile_url("https://h/wms?BBOX=a", "wms")
    assert scheme == "wms" and u == "https://h/wms?BBOX=a"


# ─── filtering: apikey drop, ranking, geographic exclusion ────────────────────
def _feature(**p):
    geom = {"type": "Polygon",
            "coordinates": [[[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]]}
    props = {"category": "photo", "type": "tms",
             "url": "https://h/{z}/{x}/{y}.png",
             "license_url": "https://creativecommons.org/licenses/by/4.0/"}
    props.update(p)
    return {"type": "Feature", "geometry": geom, "properties": props}


def test_filter_drops_apikey_by_default(eli):
    data = {"features": [_feature(url="https://h/{z}/{x}/{y}.png?key={apikey}")]}
    assert eli.filter_eli_geojson(data, 5, 5) == []


def test_filter_ranks_best_then_zoom(eli):
    data = {"features": [
        _feature(id="plain", max_zoom=18),
        _feature(id="best", max_zoom=16, best=True),
        _feature(id="hi", max_zoom=21),
    ]}
    out = eli.filter_eli_geojson(data, 5, 5)
    assert out[0].id == "best"                        # the ELI 'best' flag wins
    ids = [layer.id for layer in out]
    assert ids.index("hi") < ids.index("plain")       # higher max_zoom ranks first


def test_filter_excludes_point_outside_polygon(eli):
    data = {"features": [_feature()]}
    assert eli.filter_eli_geojson(data, 50, 50) == []  # home (lon,lat) outside coverage


def test_filter_open_only_excludes_unknown(eli):
    # An unrecognized licence is 'unknown' → excluded while open_only=True.
    data = {"features": [_feature(license_url="https://example.com/mystery")]}
    assert eli.filter_eli_geojson(data, 5, 5, open_only=True) == []
    assert len(eli.filter_eli_geojson(data, 5, 5, open_only=False)) == 1


# ─── cache: atomic write, freshness, offline ensure (hass=None) ───────────────
def test_atomic_write_no_stray_tmp(eli, tmp_path):
    p = tmp_path / "sub" / "imagery.geojson"
    eli._atomic_write_bytes(p, b"hello-data-" + b"x" * 40)
    assert p.read_bytes().startswith(b"hello")
    assert not (p.parent / (p.name + ".tmp")).exists()
    assert list(tmp_path.rglob("*.tmp")) == []


def test_is_cache_fresh(eli, tmp_path):
    p = tmp_path / "c.json"
    assert eli._is_cache_fresh(p, 100) is False        # missing
    p.write_bytes(b"x" * 2000)
    assert eli._is_cache_fresh(p, 100) is True
    assert eli._is_cache_fresh(p, 0) is False           # ttl 0 → stale
    tiny = tmp_path / "tiny.json"
    tiny.write_bytes(b"x")
    assert eli._is_cache_fresh(tiny, 100) is False      # under the size floor


def test_ensure_cache_offline_download_then_fresh_skip(eli, tmp_path, monkeypatch):
    import asyncio

    calls = {"n": 0}
    # >1000 bytes so it clears _is_cache_fresh's truncated-file size floor.
    payload = json.dumps({"features": [], "_pad": "x" * 2000}).encode()

    def fake_dl(url, timeout=30):
        calls["n"] += 1
        return payload

    monkeypatch.setattr(eli, "_download_sync", fake_dl)
    cache = tmp_path / "imagery.geojson"
    # hass=None → the CLI/offline path (asyncio.to_thread), no HA event loop.
    # Driven with asyncio.run so the test needs no async-pytest plugin.
    out = asyncio.run(eli.async_ensure_eli_cache(None, cache, ttl_seconds=100))
    assert out == cache and cache.exists() and calls["n"] == 1
    # A fresh cache must not hit the network again.
    asyncio.run(eli.async_ensure_eli_cache(None, cache, ttl_seconds=100))
    assert calls["n"] == 1
