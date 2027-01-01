"""OSM Editor Layer Index (ELI) open-licensed aerial imagery resolver for jarvis-aio.

Downloads and caches ``imagery.geojson`` from ``osmlab/editor-layer-index``,
runs zero-dependency point-in-polygon matching against Home Assistant's home
coordinates (``hass.config.latitude``, ``hass.config.longitude``), filters to
open-licensed aerial/orthophoto layers (excluding proprietary and OSM-editor-only
sources), normalizes tile URL templates for MapLibre GL JS / Leaflet, and ranks
layers by resolution, freshness, and geographic specificity.

Drop-in location for jarvis-aio:
    custom_components/jarvis/eli_imagery_resolver.py
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import TYPE_CHECKING, Any, Literal
import urllib.request

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

ELI_GEOJSON_URL = "https://osmlab.github.io/editor-layer-index/imagery.geojson"
DEFAULT_CACHE_TTL_SECONDS = 7 * 24 * 3600  # 7 days
DEFAULT_USER_AGENT = "jarvis-aio-imagery-resolver/1.0 (+https://github.com/sam3gp8/jarvis-aio)"

LicenseStatus = Literal["open", "restricted", "unknown"]

# Providers / URL patterns that are proprietary or licensed strictly for OSM editing.
_RESTRICTED_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\besri\b",
        r"arcgisonline\.com",
        r"arcgis\.com/sharing",
        r"\bbing\b",
        r"virtualearth\.net",
        r"\bmapbox\b",
        r"\bmaxar\b",
        r"\bdigitalglobe\b",
        r"\bnearmap\b",
        r"\bgoogle\b",
        r"\byandex\b",
        r"\bhere\.com\b",
        r"maps\.apple\.com",
        r"only[_\-\s]+for[_\-\s]+osm",
        r"osm[_\-\s]+only",
        r"openstreetmap[_\-\s]+only",
        r"permission.*openstreetmap",
        r"cc[\-\s]?by[\-\s]?nc",  # Non-commercial only
        r"creativecommons\.org/licenses/by-n[cd]",  # standard CC BY-NC / BY-ND URLs
        r"non[\-\s]?commercial",
    )
)

# License URL / text patterns indicating general open-data reuse (CC0, CC-BY, OGL,
# Etalab, Datenlizenz Deutschland, US/national public-domain & open-data portals).
_OPEN_LICENSE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"creativecommons\.org/publicdomain/",
        r"creativecommons\.org/licenses/by/",
        r"creativecommons\.org/licenses/by-sa/",
        r"\bcc0\b",
        r"\bcc[\-\s]?by(?:[\-\s]?sa)?[\-\s]?[234]\.0\b",
        r"public[_\-\s]?domain",
        r"publicly[_\-\s]?available[_\-\s]?data",
        r"open[\-\s]?government[\-\s]?licen[cs]e",
        r"nationalarchives\.gov\.uk/doc/open-government-licence",
        r"ogl[_\-\s]?canada",
        r"etalab\.gouv\.fr",
        r"licence[\-\s]?ouverte",
        r"datenlizenz[_\-\s]?deutschland",
        r"dl-de/",
        r"govdata\.de/dl-de",
        r"opendata",
        r"open[\-_]data",
        r"licence_open_data",
        r"\busgs\.gov\b",
        r"\busda\.gov\b",
        r"\bnoaa\.gov\b",
        r"\bpasda\.psu\.edu\b",
        r"\bpdok\.nl\b",
        r"\bswisstopo\.admin\.ch\b",
        r"\bkartverket\.no\b",
        r"\blinz\.govt\.nz\b",
        r"\bmaps\.gsi\.go\.jp\b",
        r"\bgeoportal\.gov\.pl\b",
        r"\bmaanmittauslaitos\.fi\b",
        r"\bdataforsyningen\.dk\b",
        r"\bgeoportail\.gouv\.fr\b",
        r"\bbasemap\.at\b",
        r"\bimagico\.de/map/osmim_tiles\.php\b",
    )
)

_SWITCH_RE = re.compile(r"\{switch:([^}]+)\}")
_APIKEY_RE = re.compile(r"\{apikey\}", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ImageryLayer:
    """Normalized aerial imagery layer ready for MapLibre GL JS or Leaflet."""

    id: str
    name: str
    layer_type: str  # "tms", "wms", "wmts", "wms_endpoint"
    url: str  # Normalized URL template ({z}/{x}/{y} for TMS/XYZ)
    raw_url: str
    tile_scheme: Literal["xyz", "tms", "wms", "wmts"]
    category: str
    min_zoom: int
    max_zoom: int
    best: bool
    start_date: str | None
    end_date: str | None
    country_code: str | None
    license_url: str | None
    license_status: LicenseStatus
    attribution_text: str | None
    attribution_url: str | None
    coverage_area_deg2: float | None  # Smaller = more local (county/city)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dict for HA WebSocket / REST responses."""
        return asdict(self)


def _ring_bbox(ring: list[list[float]]) -> tuple[float, float, float, float]:
    """Return (min_lon, min_lat, max_lon, max_lat) for a linear ring."""
    xs = [pt[0] for pt in ring]
    ys = [pt[1] for pt in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Ray-casting point-in-ring test (pure Python, no external GIS libs)."""
    n = len(ring)
    if n < 3:
        return False

    min_x, min_y, max_x, max_y = _ring_bbox(ring)
    if lon < min_x or lon > max_x or lat < min_y or lat > max_y:
        return False

    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat):
            x_intersect = (xj - xi) * (lat - yi) / (yj - yi) + xi
            if lon < x_intersect:
                inside = not inside
        j = i
    return inside


def _point_in_polygon_coords(
    lon: float, lat: float, polygon_coords: list[list[list[float]]]
) -> bool:
    """Check if (lon, lat) lies inside a GeoJSON Polygon's outer ring and outside holes."""
    if not polygon_coords or not _point_in_ring(lon, lat, polygon_coords[0]):
        return False
    for hole in polygon_coords[1:]:
        if _point_in_ring(lon, lat, hole):
            return False
    return True


def _geometry_contains_point(
    geometry: dict[str, Any] | None, lon: float, lat: float
) -> tuple[bool, float | None]:
    """Return (contains, approx_bbox_area_deg2) for a GeoJSON geometry."""
    if geometry is None:
        return False, None

    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if not coords:
        return False, None

    if gtype == "Polygon":
        if _point_in_polygon_coords(lon, lat, coords):
            min_x, min_y, max_x, max_y = _ring_bbox(coords[0])
            return True, abs((max_x - min_x) * (max_y - min_y))
        return False, None

    if gtype == "MultiPolygon":
        for poly in coords:
            if _point_in_polygon_coords(lon, lat, poly):
                min_x, min_y, max_x, max_y = _ring_bbox(poly[0])
                return True, abs((max_x - min_x) * (max_y - min_y))
        return False, None

    return False, None


def classify_license(properties: dict[str, Any]) -> LicenseStatus:
    """Classify an ELI feature's license as 'open', 'restricted', or 'unknown'."""
    license_url = (properties.get("license_url") or "").strip()
    name = (properties.get("name") or "").strip()
    layer_id = (properties.get("id") or "").strip()
    url = (properties.get("url") or "").strip()
    attribution = properties.get("attribution") or {}
    attr_text = (attribution.get("text") or "") if isinstance(attribution, dict) else ""

    combined = " ".join((license_url, name, layer_id, url, attr_text))

    for pat in _RESTRICTED_PATTERNS:
        if pat.search(combined):
            return "restricted"

    if license_url:
        for pat in _OPEN_LICENSE_PATTERNS:
            if pat.search(license_url):
                return "open"

    # Secondary check on attribution / host for well-known public-domain agencies
    for pat in _OPEN_LICENSE_PATTERNS:
        if pat.search(url) or pat.search(attr_text):
            return "open"

    return "unknown"


def normalize_tile_url(
    raw_url: str, layer_type: str
) -> tuple[str, Literal["xyz", "tms", "wms", "wmts"]]:
    """Normalize ELI URL template tokens for MapLibre GL JS / Leaflet."""
    url = raw_url.strip()

    # Replace {switch:a,b,c} with first subdomain for deterministic single-URL use.
    url = _SWITCH_RE.sub(lambda m: m.group(1).split(",")[0].strip(), url)

    if layer_type == "tms":
        url = url.replace("{zoom}", "{z}")
        if "{-y}" in url:
            url = url.replace("{-y}", "{y}")
            return url, "tms"
        return url, "xyz"

    if layer_type in ("wms", "wms_endpoint"):
        return url, "wms"

    if layer_type == "wmts":
        return url, "wmts"

    return url, "xyz"


def _parse_year(date_str: str | None) -> int:
    """Extract a 4-digit year from an ELI start_date/end_date string."""
    if not date_str:
        return 0
    match = re.match(r"^(\d{4})", str(date_str).strip())
    return int(match.group(1)) if match else 0


def filter_eli_geojson(
    geojson_data: dict[str, Any],
    latitude: float,
    longitude: float,
    *,
    open_only: bool = True,
    include_historic: bool = False,
    include_global: bool = False,
    allow_api_key_layers: bool = False,
    allowed_types: tuple[str, ...] = ("tms", "wmts", "wms"),
    limit: int = 10,
) -> list[ImageryLayer]:
    """Filter parsed ELI GeoJSON features for aerial layers covering (latitude, longitude).

    Results are ranked so the sharpest, most local, browser-ready (TMS/WMTS) open
    orthophoto appears first.
    """
    allowed_categories = {"photo", "historicphoto"} if include_historic else {"photo"}
    matches: list[ImageryLayer] = []

    for feature in geojson_data.get("features", []):
        props = feature.get("properties") or {}
        category = props.get("category")
        if category not in allowed_categories:
            continue

        layer_type = (props.get("type") or "").lower()
        if layer_type not in allowed_types:
            continue

        raw_url = (props.get("url") or "").strip()
        if not raw_url:
            continue
        if not allow_api_key_layers and _APIKEY_RE.search(raw_url):
            continue

        geom = feature.get("geometry")
        if geom is None:
            if not include_global:
                continue
            area_deg2 = None
        else:
            contains, area_deg2 = _geometry_contains_point(geom, longitude, latitude)
            if not contains:
                continue

        lic_status = classify_license(props)
        if open_only and lic_status != "open":
            continue
        if not open_only and lic_status == "restricted":
            continue

        norm_url, tile_scheme = normalize_tile_url(raw_url, layer_type)
        attribution = props.get("attribution") or {}
        attr_text = attribution.get("text") if isinstance(attribution, dict) else None
        attr_url = attribution.get("url") if isinstance(attribution, dict) else None

        matches.append(
            ImageryLayer(
                id=str(props.get("id") or props.get("name") or norm_url),
                name=str(props.get("name") or props.get("id") or "Unnamed Layer"),
                layer_type=layer_type,
                url=norm_url,
                raw_url=raw_url,
                tile_scheme=tile_scheme,
                category=str(category),
                min_zoom=int(props.get("min_zoom") or 0),
                max_zoom=int(props.get("max_zoom") or 18),
                best=bool(props.get("best", False)),
                start_date=props.get("start_date"),
                end_date=props.get("end_date"),
                country_code=props.get("country_code"),
                license_url=props.get("license_url"),
                license_status=lic_status,
                attribution_text=attr_text,
                attribution_url=attr_url,
                coverage_area_deg2=round(area_deg2, 6) if area_deg2 is not None else None,
            )
        )

    # Ranking:
    # 1. ELI 'best' flag
    # 2. Direct web-tile types (tms/wmts) before raw wms
    # 3. Higher max_zoom (sharper ground resolution)
    # 4. Newer capture year
    # 5. Smaller coverage polygon (local county/city orthos beat coarse national layers)
    def _rank_key(layer: ImageryLayer) -> tuple[int, int, int, int, float]:
        type_priority = 2 if layer.layer_type == "tms" else (1 if layer.layer_type == "wmts" else 0)
        year = max(_parse_year(layer.end_date), _parse_year(layer.start_date))
        area = layer.coverage_area_deg2 if layer.coverage_area_deg2 is not None else 1e9
        return (
            1 if layer.best else 0,
            type_priority,
            layer.max_zoom,
            year,
            -area,
        )

    matches.sort(key=_rank_key, reverse=True)
    return matches[:limit]


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write bytes to disk to prevent partial cache corruption."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, path)


def _is_cache_fresh(cache_path: Path, ttl_seconds: int) -> bool:
    if not cache_path.is_file():
        return False
    age = time.time() - cache_path.stat().st_mtime
    return age < ttl_seconds and cache_path.stat().st_size > 1000


def _load_json_sync(cache_path: Path) -> dict[str, Any]:
    with cache_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _download_sync(url: str, timeout: int = 30) -> bytes:
    # CLI-only fallback (hass is None). Only ever fetch the open ELI index over
    # http(s); refuse file:/ftp:/custom schemes so a stray url can't read a local
    # file or reach an unexpected scheme (bandit B310). The HA runtime path uses
    # aiohttp, not this.
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise ValueError(f"refusing non-http(s) imagery index URL: {url!r}")
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - scheme checked above
        return resp.read()


async def async_ensure_eli_cache(
    hass: HomeAssistant | None,
    cache_path: Path,
    *,
    ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    force_refresh: bool = False,
    url: str = ELI_GEOJSON_URL,
) -> Path:
    """Download and cache imagery.geojson asynchronously (safe for HA event loop)."""
    etag_path = cache_path.with_suffix(".etag")

    def _precheck() -> tuple[bool, str, bool]:
        """Read freshness, the stored ETag and existence off the event loop.

        Path.is_file()/stat() and reading the sidecar .etag are blocking disk
        I/O; doing them inline would trip Home Assistant's event-loop blocking
        detector, so the whole precheck is handed to an executor below.
        """
        fresh = _is_cache_fresh(cache_path, ttl_seconds)
        exists = cache_path.is_file()
        etag = ""
        if exists and etag_path.is_file():
            try:
                etag = etag_path.read_text(encoding="utf-8").strip()
            except OSError:
                etag = ""
        return fresh, etag, exists

    if hass is not None:
        fresh, stored_etag, exists = await hass.async_add_executor_job(_precheck)
    else:
        fresh, stored_etag, exists = await asyncio.to_thread(_precheck)

    if not force_refresh and fresh:
        return cache_path

    headers = {"User-Agent": DEFAULT_USER_AGENT}
    if not force_refresh and stored_etag:
        headers["If-None-Match"] = stored_etag

    raw_bytes: bytes | None = None
    new_etag: str | None = None

    if hass is not None:
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        session = async_get_clientsession(hass)
        async with session.get(
            url, headers=headers, timeout=aiohttp.ClientTimeout(total=45)
        ) as resp:
            if resp.status == 304 and exists:
                await hass.async_add_executor_job(os.utime, cache_path, None)
                return cache_path
            resp.raise_for_status()
            raw_bytes = await resp.read()
            new_etag = resp.headers.get("ETag")
    else:
        raw_bytes = await asyncio.to_thread(_download_sync, url, 45)

    if raw_bytes:
        if hass is not None:
            await hass.async_add_executor_job(_atomic_write_bytes, cache_path, raw_bytes)
            if new_etag:
                await hass.async_add_executor_job(
                    _atomic_write_bytes, etag_path, new_etag.encode("utf-8")
                )
        else:
            await asyncio.to_thread(_atomic_write_bytes, cache_path, raw_bytes)

    return cache_path


async def async_resolve_home_imagery(
    hass: HomeAssistant,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    open_only: bool = True,
    include_historic: bool = False,
    limit: int = 10,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Resolve open-licensed ELI aerial layers for Home Assistant's configured home.

    Returns a JSON-serializable payload suitable for a jarvis-aio WebSocket command
    or frontend floorplan setup wizard.
    """
    lat = latitude if latitude is not None else hass.config.latitude
    lon = longitude if longitude is not None else hass.config.longitude
    if lat is None or lon is None:
        raise ValueError("Home Assistant latitude/longitude is not configured")

    cache_path = Path(hass.config.path("jarvis", "cache", "eli_imagery.geojson"))
    await async_ensure_eli_cache(hass, cache_path, force_refresh=force_refresh)

    def _query_sync() -> list[ImageryLayer]:
        data = _load_json_sync(cache_path)
        return filter_eli_geojson(
            data,
            lat,
            lon,
            open_only=open_only,
            include_historic=include_historic,
            limit=limit,
        )

    layers = await hass.async_add_executor_job(_query_sync)
    return {
        "latitude": lat,
        "longitude": lon,
        "source": "osm_editor_layer_index",
        "open_only": open_only,
        "count": len(layers),
        "layers": [layer.to_dict() for layer in layers],
        "fallback": {
            "vector_style": "https://tiles.openfreemap.org/styles/liberty",
            "oam_xyz": "https://global.imagery.hotosm.org/{z}/{x}/{y}.png",
        },
    }


async def _cli_main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Resolve open-licensed OSM ELI aerial imagery for a lat/lon."
    )
    parser.add_argument("lat", type=float, help="Latitude in WGS84 degrees")
    parser.add_argument("lon", type=float, help="Longitude in WGS84 degrees")
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path("/tmp/eli_imagery.geojson"),
        help="Path to cached imagery.geojson",
    )
    parser.add_argument(
        "--include-unknown-license",
        action="store_true",
        help="Include layers with unverified/missing license URLs (still blocks proprietary/OSM-only)",
    )
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()

    await async_ensure_eli_cache(None, args.cache)
    data = _load_json_sync(args.cache)
    layers = filter_eli_geojson(
        data,
        args.lat,
        args.lon,
        open_only=not args.include_unknown_license,
        limit=args.limit,
    )
    print(json.dumps([layer.to_dict() for layer in layers], indent=2))


if __name__ == "__main__":
    asyncio.run(_cli_main())