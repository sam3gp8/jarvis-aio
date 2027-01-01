"""Spatial & temporal model (kernel primitive — roadmap Phase Q, Embodied JARVIS).

A pure, immutable first-class model of **space** (areas and their adjacency — a
floor-plan graph) and **time** (an hour/weekday resolved to a coarse daypart).
Both are built from plain data — the caller does the HA / floor-plan / clock
extraction — so this stays unit-testable and never touches I/O.

ENFORCE (Phase Q / M9): live consumers in ``cognitive_core.py`` (area/daypart
grounding) and ``proactive_audio.py`` (room-aware speaker routing via
``SpatialGraph.route_area``) consume this primitive alongside the fallback
``residence_graph`` / ``camera_coverage`` helpers. All structures remain pure,
immutable, and unit-testable with zero I/O.

Adjacency rows mirror ``residence_graph.room_adjacency`` exactly, so a builder
can hand its output straight across::

    {area: iterable(neighbor_area)}   # undirected; each side may list the other

Area names are matched case-insensitively (the display name is the first
spelling seen) so "Living Room" and "living room" are one node. Everything is a
frozen dataclass of plain values, hashable and cheap to pass around.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Tuple


def _norm(value) -> str:
    """Display form: stringified and stripped."""
    return str(value if value is not None else "").strip()


def _key(value) -> str:
    """Match form: normalized, lowercased — the identity used to merge areas."""
    return _norm(value).lower()


# ── temporal: coarse dayparts ──────────────────────────────────────────────────
# Canonical, ordered parts of the day. The order is meaningful (cadence /
# before-after comparisons), so keep it chronological from the start of the day.
NIGHT = "night"            # 00:00–04:59
MORNING = "morning"        # 05:00–10:59
MIDDAY = "midday"          # 11:00–13:59
AFTERNOON = "afternoon"    # 14:00–17:59
EVENING = "evening"        # 18:00–21:59
LATE_NIGHT = "late_night"  # 22:00–23:59

DAYPARTS: Tuple[str, ...] = (NIGHT, MORNING, MIDDAY, AFTERNOON, EVENING, LATE_NIGHT)

# Dayparts that count as daylight/active hours (morning through afternoon).
_DAYTIME = frozenset({MORNING, MIDDAY, AFTERNOON})


def _hour(value) -> int:
    """Normalize an hour to 0–23, or -1 when it is missing / out of range."""
    try:
        h = int(value)
    except (TypeError, ValueError):
        return -1
    return h if 0 <= h <= 23 else -1


def daypart_of(hour) -> str:
    """Coarse part-of-day for an hour (0–23). ``""`` when the hour is unknown.

    Boundaries mirror the integration's existing daypart sense (cf.
    ``awareness._daypart_phrase`` and the morning/evening briefing schedule)."""
    h = _hour(hour)
    if h < 0:
        return ""
    if h < 5:
        return NIGHT
    if h < 11:
        return MORNING
    if h < 14:
        return MIDDAY
    if h < 18:
        return AFTERNOON
    if h < 22:
        return EVENING
    return LATE_NIGHT


@dataclass(frozen=True)
class TemporalFrame:
    """When it is, coarsely: an hour resolved to a daypart, with the weekday.

    Build it with :meth:`at`; never mutate. ``hour`` is -1 and ``daypart`` ""
    when the hour was unknown; ``weekday`` is -1 (unknown) or 0=Mon … 6=Sun."""

    hour: int = -1
    weekday: int = -1
    daypart: str = ""

    @classmethod
    def at(cls, hour, weekday=None) -> "TemporalFrame":
        """A frame for a given hour (0–23) and optional weekday (0=Mon … 6=Sun).

        Pure and total — garbage in yields an "unknown" frame, never a raise."""
        h = _hour(hour)
        try:
            wd = int(weekday)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            wd = -1
        if not 0 <= wd <= 6:
            wd = -1
        return cls(hour=h, weekday=wd, daypart=daypart_of(h))

    @property
    def is_known(self) -> bool:
        return self.hour >= 0

    @property
    def is_weekend(self) -> bool:
        """True only when the weekday is known and is Saturday or Sunday."""
        return self.weekday in (5, 6)

    @property
    def is_daytime(self) -> bool:
        """True for morning / midday / afternoon (daylight, active hours)."""
        return self.daypart in _DAYTIME


@dataclass(frozen=True)
class Area:
    """A node: a named area (room / zone), optionally on a floor."""

    name: str
    floor: str = ""


# Plan scale: 0.2 ft per plan unit (the editor's default mpu). The frontend
# warns when a calibrated mpu deviates from this by more than 15%.
PLAN_SCALE_MPU = 0.06096
# Local tangent-plane metres per degree of latitude/longitude, and the
# cos(lat) longitude shrink — the same convention the frontend satellite
# transform uses (jarvis-panel.js _satPlanToLatLon / _satLatLonToPlan).
_METERS_PER_DEG = 111320.0


@dataclass(frozen=True)
class GeoAnchor:
    """Geo-anchor for a floor plan: the plan's origin in lat/lon plus the
    rotation/scale that maps plan units to metres.

    This mirrors the frontend satellite calibration exactly — same
    111320 m/deg and cos(lat) longitude convention — so the frontend
    calibration and backend geometry speak the same coordinate system.
    Pure and immutable; build it with :meth:`from_settings`.

    ``enabled`` follows the global geo-context switch: when geo context is
    off the anchor is still stored (calibration stays reversible) but must
    not be applied — callers check it before converting anything.
    """

    lat: float = 0.0
    lon: float = 0.0
    rot: float = 0.0      # degrees clockwise from north-up (rot 0: +x east, +y south)
    mpu: float = PLAN_SCALE_MPU  # metres per plan unit
    ox: float = 0.0       # plan-unit origin
    oy: float = 0.0
    enabled: bool = True

    @classmethod
    def from_settings(cls, raw, *, geo_context: bool = True) -> Optional["GeoAnchor"]:
        """Build an anchor from a stored ``floor_plan_sat`` JSON (dict or
        JSON string). ``None`` when lat/lon are missing or non-finite;
        mpu falls back to the plan scale when missing or non-positive,
        exactly like the frontend. ``enabled`` follows the global
        geo-context switch (default on). Never raises on messy input."""
        import json as _json
        import math as _math

        if isinstance(raw, str):
            try:
                raw = _json.loads(raw or "{}")
            except ValueError:
                return None
        if not isinstance(raw, Mapping):
            return None

        def _num(key, default=None):
            try:
                v = float(raw.get(key))
            except (TypeError, ValueError):
                return default
            return v if _math.isfinite(v) else default

        lat = _num("lat")
        lon = _num("lon")
        if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            return None
        mpu = _num("mpu")
        if mpu is None or mpu <= 0:
            mpu = PLAN_SCALE_MPU
        rot = _num("rot", 0.0) % 360.0
        return cls(
            lat=lat, lon=lon, rot=rot, mpu=mpu,
            ox=_num("ox", 0.0), oy=_num("oy", 0.0),
            enabled=bool(geo_context),
        )

    def to_settings(self) -> Dict[str, float]:
        """Back to the stored ``floor_plan_sat`` fields (anchor fields
        only) — the inverse of :meth:`from_settings`."""
        return {
            "lat": self.lat, "lon": self.lon, "rot": self.rot,
            "mpu": self.mpu, "ox": self.ox, "oy": self.oy,
        }

    def is_valid(self) -> bool:
        """Finite coordinates in range and a positive scale."""
        import math as _math
        return (
            all(_math.isfinite(v) for v in (self.lat, self.lon, self.rot, self.mpu, self.ox, self.oy))
            and -90 <= self.lat <= 90 and -180 <= self.lon <= 180
            and self.mpu > 0
        )

    def is_plausible_scale(self) -> bool:
        """mpu within 15% of the plan scale — the same sanity bound the
        frontend calibration warns about. A misplaced anchor must not feed
        garbage distances into reasoning."""
        return self.is_valid() and abs(self.mpu - PLAN_SCALE_MPU) / PLAN_SCALE_MPU <= 0.15

    def plan_to_meters(self, x: float, y: float) -> Tuple[float, float]:
        """Plan point → local tangent-plane (east, north) metres, relative
        to the anchor origin."""
        import math as _math
        r = _math.radians(self.rot)
        dx, dy = float(x) - self.ox, float(y) - self.oy
        return (
            self.mpu * (dx * _math.cos(r) - dy * _math.sin(r)),
            self.mpu * (-dx * _math.sin(r) - dy * _math.cos(r)),
        )

    def plan_to_latlon(self, x: float, y: float) -> Tuple[float, float]:
        """Plan point → (lat, lon), mirroring _satPlanToLatLon."""
        import math as _math
        east, north = self.plan_to_meters(x, y)
        return (
            self.lat + north / _METERS_PER_DEG,
            self.lon + east / (_METERS_PER_DEG * _math.cos(_math.radians(self.lat))),
        )

    def latlon_to_plan(self, lat: float, lon: float) -> Tuple[float, float]:
        """(lat, lon) → plan point, mirroring _satLatLonToPlan."""
        import math as _math
        r = _math.radians(self.rot)
        east = (float(lon) - self.lon) * _METERS_PER_DEG * _math.cos(_math.radians(self.lat))
        north = (float(lat) - self.lat) * _METERS_PER_DEG
        return (
            self.ox + (east * _math.cos(r) - north * _math.sin(r)) / self.mpu,
            self.oy + (-east * _math.sin(r) - north * _math.cos(r)) / self.mpu,
        )

    def meters_to_plan(self, east: float, north: float) -> Tuple[float, float]:
        """Tangent-plane (east, north) metres → plan point."""
        import math as _math
        r = _math.radians(self.rot)
        return (
            self.ox + (float(east) * _math.cos(r) - float(north) * _math.sin(r)) / self.mpu,
            self.oy + (-float(east) * _math.sin(r) - float(north) * _math.cos(r)) / self.mpu,
        )


@dataclass(frozen=True)
class SpatialGraph:
    """An immutable floor-plan graph: named areas and undirected adjacency, with
    a small query surface (neighbors / adjacency / BFS distance). Build it with
    :meth:`from_adjacency`; never mutate — derive a new one.

    Edges are stored once, each as a pair of display names ordered by match-key,
    so the graph is hashable and de-duplicated. Home floor plans are small, so
    the queries scan edges directly (same approach as ``kernel.graph``)."""

    areas: Tuple[Area, ...] = ()
    edges: Tuple[Tuple[str, str], ...] = ()
    # Optional geo-anchor for the plan (see GeoAnchor). Additive and
    # optional: un-anchored plans keep working exactly as before.
    geo_anchor: Optional[GeoAnchor] = None

    # ── construction ─────────────────────────────────────────────────────────
    @classmethod
    def from_adjacency(
        cls,
        adjacency: Mapping = None,
        floors: Mapping = None,
        geo_anchor: Optional[GeoAnchor] = None,
    ) -> "SpatialGraph":
        """Build a graph from an adjacency map ``{area: iterable(neighbor)}``.

        The map is treated as undirected: an edge is added whether one side or
        both list the other. Self-loops, blank names and duplicate edges are
        dropped. ``floors`` optionally maps an area name → its floor label. Pure
        and total — never raises on messy input."""
        names: Dict[str, str] = {}        # match-key -> display name (first wins)
        floor_by: Dict[str, str] = {}     # match-key -> floor label

        def _see(raw) -> str:
            disp = _norm(raw)
            k = disp.lower()
            if k and k not in names:
                names[k] = disp
            return k

        # Seed floor labels first so an area that only appears in `floors` (no
        # edges) still becomes a node with its floor.
        for raw_area, raw_floor in (floors or {}).items():
            k = _see(raw_area)
            fl = _norm(raw_floor)
            if k and fl and k not in floor_by:
                floor_by[k] = fl

        edges: List[Tuple[str, str]] = []
        seen_edges = set()
        for raw_area, neighbors in (adjacency or {}).items():
            ak = _see(raw_area)
            if not ak:
                continue
            if isinstance(neighbors, (str, bytes, Mapping)):
                neighbors = (neighbors,)
            for raw_neighbor in neighbors or ():
                nk = _see(raw_neighbor)
                if not nk or nk == ak:
                    continue
                lo, hi = sorted((ak, nk))
                if (lo, hi) in seen_edges:
                    continue
                seen_edges.add((lo, hi))
                edges.append((names[lo], names[hi]))

        areas = tuple(
            Area(name=names[k], floor=floor_by.get(k, ""))
            for k in sorted(names)
        )
        return cls(areas=areas, edges=tuple(edges), geo_anchor=geo_anchor)

    # ── queries (all pure, case-insensitive) ──────────────────────────────────
    def area(self, name: str) -> Optional[Area]:
        """The area node with this name (case-insensitive), or None."""
        k = _key(name)
        for a in self.areas:
            if _key(a.name) == k:
                return a
        return None

    def neighbors(self, name: str) -> List[str]:
        """Display names of areas directly adjacent to ``name`` (case-insensitive),
        sorted by match-key for determinism. Empty for an unknown area."""
        k = _key(name)
        out: List[str] = []
        seen = set()
        for a, b in self.edges:
            other = None
            if _key(a) == k:
                other = b
            elif _key(b) == k:
                other = a
            if other is not None:
                ok = _key(other)
                if ok not in seen:
                    seen.add(ok)
                    out.append(other)
        return sorted(out, key=_key)

    def adjacent(self, a: str, b: str) -> bool:
        """True when areas ``a`` and ``b`` share an edge (case-insensitive)."""
        ka, kb = _key(a), _key(b)
        for x, y in self.edges:
            kx, ky = _key(x), _key(y)
            if (kx == ka and ky == kb) or (kx == kb and ky == ka):
                return True
        return False

    def hops_from(self, origin: str) -> Dict[str, int]:
        """BFS distance in rooms of every reachable area from ``origin``, keyed
        by display name: ``{origin: 0, neighbor: 1, ...}``. Unreachable areas are
        omitted; an unknown origin yields ``{}``. (Pure counterpart of
        ``residence_graph.hops_from_breach``.)"""
        start = self.area(origin)
        if start is None:
            return {}
        depth: Dict[str, int] = {start.name: 0}
        frontier: deque = deque([start.name])
        while frontier:
            here = frontier.popleft()
            for nxt in self.neighbors(here):
                if nxt not in depth:
                    depth[nxt] = depth[here] + 1
                    frontier.append(nxt)
        return depth

    def distance(self, a: str, b: str) -> Optional[int]:
        """Number of room-hops between ``a`` and ``b`` (0 if the same area), or
        None when either is unknown or they are not connected."""
        if self.area(a) is None or self.area(b) is None:
            return None
        kb = _key(b)
        for name, d in self.hops_from(a).items():
            if _key(name) == kb:
                return d
        return None

    def within(self, origin: str, hops: int) -> List[str]:
        """Display names of areas reachable within ``hops`` of ``origin``
        (excluding ``origin`` itself), nearest first then by match-key. Empty for
        an unknown origin or ``hops`` < 1."""
        if hops < 1:
            return []
        reached = [
            (d, name)
            for name, d in self.hops_from(origin).items()
            if 0 < d <= hops
        ]
        reached.sort(key=lambda item: (item[0], _key(item[1])))
        return [name for _, name in reached]

    def is_empty(self) -> bool:
        return not self.areas and not self.edges

    def route_area(
        self,
        target_area: str,
        available_areas: Iterable[str],
        *,
        fallback_area: Optional[str] = None,
    ) -> Tuple[Optional[str], str]:
        """Route to ``target_area`` using the configured floor/area graph with
        documented fallback tiers (#M9):

        1. ``"exact"``: ``target_area`` is directly in ``available_areas``.
        2. ``"graph_hop"``: nearest reachable available area by BFS room hops.
        3. ``"same_floor"``: available area on the same configured floor.
        4. ``"fallback"``: caller-provided ``fallback_area``.
        5. ``"none"``: no route available.
        """
        avail_by_key = {_key(a): str(a) for a in (available_areas or ()) if _key(a)}
        tk = _key(target_area)
        if tk and tk in avail_by_key:
            return avail_by_key[tk], "exact"
        if tk and not self.is_empty():
            hops = self.hops_from(target_area)
            reachable = [
                (d, _key(name), avail_by_key[_key(name)])
                for name, d in hops.items()
                if _key(name) in avail_by_key
            ]
            if reachable:
                reachable.sort()
                return reachable[0][2], "graph_hop"
            target_node = self.area(target_area)
            if target_node is not None and target_node.floor:
                same_floor = [
                    (_key(a.name), avail_by_key[_key(a.name)])
                    for a in self.areas
                    if a.floor == target_node.floor and _key(a.name) in avail_by_key
                ]
                if same_floor:
                    same_floor.sort()
                    return same_floor[0][1], "same_floor"
        if fallback_area and _key(fallback_area):
            return str(fallback_area), "fallback"
        return None, "none"

