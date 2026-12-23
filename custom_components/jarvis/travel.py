"""
JARVIS — open-source travel time (v9.307.0).

Computes drive time from where you are now to a destination using device
tracking + open-source services only — no Google Travel Time (a paid API) and
no Waze/HERE (all need a static origin+destination per integration instance,
forcing one instance per place). Origin comes from the person's live GPS; a
place string is geocoded via Nominatim (OpenStreetMap) and routed via OSRM.
Both are keyless.

Fully self-hostable / offline: BOTH the OSRM router and the Nominatim geocoder
base URLs are configurable, so the whole pipeline can point at servers on your
own network. With ``local_only=True`` the public demo servers are never
contacted — if no self-hosted URL is set for a leg that needs it, the call
returns None and the caller falls back to a fixed lead rather than reaching out.
A destination given as a ``lat,lon`` literal (e.g. home) needs no geocoder at
all, so that leg is always local.

All network I/O is async (HA's shared aiohttp session, short timeout) and
returns None on any failure, so the caller falls back to a fixed lead. Geocoding
results are cached in-process to respect Nominatim's usage policy. The response
parsers are pure and unit-tested without touching the network.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

_LOGGER = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
DEFAULT_OSRM = "https://router.project-osrm.org"
_TIMEOUT = 8
_UA = "jarvis-home-assistant (Home Assistant integration)"
_GEO_CACHE: dict = {}          # normalized location string -> (lat, lon)
_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def _coords_from_str(s: str):
    """A 'lat,lon' string -> (lat, lon); else None (needs geocoding)."""
    m = _COORD_RE.match(str(s or ""))
    if not m:
        return None
    try:
        return float(m.group(1)), float(m.group(2))
    except ValueError:
        return None


def _parse_geocode(data) -> Optional[tuple]:
    """First Nominatim hit -> (lat, lon). Pure."""
    try:
        if isinstance(data, list) and data:
            return float(data[0]["lat"]), float(data[0]["lon"])
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _route_url(origin, dest, base: str = None) -> str:
    """OSRM driving-route URL. OSRM expects lon,lat order."""
    base = (base or DEFAULT_OSRM).rstrip("/")
    return ("%s/route/v1/driving/%f,%f;%f,%f?overview=false"
            % (base, origin[1], origin[0], dest[1], dest[0]))


def _geocode_endpoint(base: str = None) -> str:
    """The Nominatim /search endpoint. ``base`` is a self-hosted server's base
    URL (e.g. ``http://nominatim.lan:8080``); blank uses the public OSM one."""
    if not base:
        return NOMINATIM_URL
    return base.rstrip("/") + "/search"


def _parse_route(data) -> Optional[float]:
    """OSRM response -> drive minutes. Pure."""
    try:
        if (data or {}).get("code") == "Ok":
            secs = data["routes"][0]["duration"]
            return round(float(secs) / 60.0, 1)
    except (KeyError, IndexError, TypeError, ValueError):
        pass
    return None


async def _get_json(hass, url: str, params: dict = None):
    """GET url -> parsed JSON, or None. Async, short timeout, UA set."""
    try:
        import aiohttp
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        session = async_get_clientsession(hass)
        async with session.get(
            url, params=params, headers={"User-Agent": _UA},
            timeout=aiohttp.ClientTimeout(total=_TIMEOUT),
        ) as resp:
            if resp.status != 200:
                return None
            return await resp.json(content_type=None)
    except Exception as exc:
        _LOGGER.debug("travel _get_json(%s) failed: %s", url, exc)
        return None


async def _geocode(hass, location: str,
                   nominatim_url: str = None) -> Optional[tuple]:
    """Geocode a place string to (lat, lon) via Nominatim, cached. None on miss.
    ``nominatim_url`` is a self-hosted server's base URL; blank uses public OSM.
    Cached per (endpoint, location) so a self-hosted and the public server never
    collide."""
    key = (location or "").strip().lower()
    if not key:
        return None
    endpoint = _geocode_endpoint(nominatim_url)
    cache_key = (endpoint, key)
    if cache_key in _GEO_CACHE:
        return _GEO_CACHE[cache_key]
    data = await _get_json(hass, endpoint,
                           {"q": location, "format": "json", "limit": "1"})
    coords = _parse_geocode(data)
    if coords:
        _GEO_CACHE[cache_key] = coords
    return coords


async def travel_minutes(hass, origin, dest_location: str,
                         osrm_url: str = None, nominatim_url: str = None,
                         local_only: bool = False) -> Optional[float]:
    """Drive minutes from origin (lat, lon) to dest_location (a place string or
    'lat,lon'), via open-source geocode + route. None on any failure so the
    caller can fall back to a fixed lead.

    ``osrm_url`` / ``nominatim_url`` point the router / geocoder at self-hosted
    servers (blank = the public keyless demo servers). With ``local_only=True``
    the public servers are never contacted: a leg that would need one returns
    None instead. A ``lat,lon`` destination skips geocoding, so it stays local
    regardless.
    """
    if not origin or not dest_location:
        return None
    dest = _coords_from_str(dest_location)
    if dest is None:
        # A place string needs the geocoder. Under local-only we won't reach a
        # public geocoder — require a self-hosted one or give up (fixed lead).
        if local_only and not nominatim_url:
            return None
        dest = await _geocode(hass, dest_location, nominatim_url)
    if not dest:
        return None
    # Likewise the router: local-only won't touch the public OSRM demo server.
    if local_only and not osrm_url:
        return None
    data = await _get_json(hass, _route_url(origin, dest, osrm_url))
    return _parse_route(data)
