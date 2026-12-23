"""
JARVIS car watch (MCU-GCR-002, M19 — machines beyond the house core; gap 12).

Modern vehicle integrations (Tesla, BMW, Kia/Hyundai, VW, Volvo, FordPass, …)
publish a car into Home Assistant as a cluster of entities: a ``device_tracker``
for location, ``sensor`` readings for charge/fuel/range, a ``lock`` for the doors,
``binary_sensor`` door/window/charging states, and a ``climate`` entity for the
cabin. This module reads that cluster as one coherent status and — strictly as a
**suggestion, never an action** — offers to pre-condition the cabin before a
calendar departure.

Design rules this module holds to:

* **Status is read-only and offline.** ``car_status`` is a plain state read; it
  works with every LLM provider down and changes nothing. On by default (a benign,
  owner-initiated read, surfaced as the ``car_status`` agent tool).
* **Pre-conditioning is suggestion-first.** JARVIS never starts the car's climate
  on its own. Before a departure it *offers* ("shall I warm the car?"); acting
  happens only if the owner says yes, through the existing climate actuator — so no
  new actuation path and no new kernel work. Off by default (a proactive surface).
* **Portable, never hard-coded.** No vehicle id, brand, or topology is baked in. A
  car's entities are found by a brand/vehicle token in the id/name, or by the
  owner's explicit list, and grouped into a car by their shared name. Exclusions
  are honoured.
* **No world-mutating service call here.** The suggestion rides the anticipation
  announce path; the status read calls nothing. The actuation kernel's bypass
  ledger is untouched.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Brand / integration tokens — matched anchored (token == needle or startswith), so
# "teslemetry" and "tesla_custom" both resolve to a Tesla. Brands don't collide
# with common words, so a prefix match is safe for them.
_BRAND_HINTS: tuple[str, ...] = (
    "tesla", "teslemetry", "teslafi", "bmw", "mini", "kia", "hyundai", "uvo",
    "bluelink", "leaf", "nissan", "renault", "zoe", "volkswagen", "weconnect",
    "vwid", "skoda", "seat", "cupra", "audi", "volvo", "polestar", "toyota",
    "lexus", "ford", "fordpass", "mazda", "subaru", "mercedes", "smartcar",
    "porsche", "jaguar", "peugeot", "citroen", "opel", "fiat", "mustang",
)
# Generic vehicle words — matched only as a WHOLE token (never a prefix), so they
# don't drag in "cargo", "vehicular", etc.
_CAR_WORDS: frozenset = frozenset({"car", "vehicle", "ev", "evse"})

# Tokens that, as a whole, name a *field* rather than the vehicle — stripped when
# grouping entities into a car and when naming the car.
_FIELD_WORDS: frozenset = frozenset({
    "battery", "charge", "charging", "charger", "charged", "soc", "level",
    "fuel", "gas", "petrol", "diesel", "range", "odometer", "odo", "mileage",
    "miles", "location", "tracker", "lock", "locked", "door", "doors", "window",
    "windows", "trunk", "frunk", "climate", "hvac", "heater", "heating", "heat",
    "ac", "cooling", "defrost", "precondition", "preconditioning", "temperature",
    "temp", "cabin", "inside", "status", "state", "plug", "plugged", "sensor",
    "binary", "device",
})

_DEAD = {"unknown", "unavailable", "none", "", None}
_CLIMATE_ON = {"heat", "cool", "auto", "heat_cool", "dry", "fan_only", "on"}

# One suggestion per departure event per day.
_SUGGESTED: dict[str, int] = {}

DEFAULT_PRECONDITION_LEAD_MIN = 10


def reset() -> None:
    _SUGGESTED.clear()


# ── config ───────────────────────────────────────────────────────────────────

def _opt(hass, key: str, default=None):
    try:
        from .const import DOMAIN
        for data in (hass.data.get(DOMAIN, {}) or {}).values() if hass else ():
            rc = data.get("runtime_config") if isinstance(data, dict) else None
            if isinstance(rc, dict) and rc.get(key) not in (None, ""):
                return rc[key]
    except Exception:
        pass
    try:
        from . import jarvis_config
        v = jarvis_config.get(key, None)
        return default if v in (None, "") else v
    except Exception:
        return default


def _as_bool(v, default: bool = False) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _as_list(v) -> list:
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str):
        return [p.strip() for p in v.split(",") if p.strip()]
    return []


def car_status_enabled(hass) -> bool:
    """On by default — reading the car's status is a benign owner-initiated read."""
    return _as_bool(_opt(hass, "car_status_enabled", True), True)


def preconditioning_enabled(hass) -> bool:
    """Off by default — a proactive pre-departure suggestion is owner-chosen."""
    return _as_bool(_opt(hass, "car_preconditioning_enabled", False), False)


def precondition_lead_minutes(hass) -> int:
    try:
        v = int(_opt(hass, "car_precondition_lead_minutes", DEFAULT_PRECONDITION_LEAD_MIN))
    except (TypeError, ValueError):
        return DEFAULT_PRECONDITION_LEAD_MIN
    return max(1, min(120, v))


# ── pure helpers ────────────────────────────────────────────────────────────

def _tokens(s) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(s or ""))
    return [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]


def is_car_entity(entity_id: str, friendly_name: str = "") -> bool:
    """A portable test for an entity belonging to a vehicle: a brand token (anchored)
    or a whole-token generic vehicle word in the id/name."""
    toks = set(_tokens(f"{entity_id} {friendly_name}"))
    if toks & _CAR_WORDS:
        return True
    for t in toks:
        if any(t == b or t.startswith(b) for b in _BRAND_HINTS):
            return True
    return False


def _name_tokens(entity_id: str, friendly_name: str = "") -> set:
    """The vehicle-identifying tokens of an entity: its id/name tokens minus the
    field words and the domain. Used to group entities into one car."""
    obj = str(entity_id or "").split(".", 1)[-1]
    toks = set(_tokens(obj) + _tokens(friendly_name))
    return {t for t in toks if t not in _FIELD_WORDS}


def classify_car_field(entity_id: str, friendly_name: str, device_class: str = "") -> Optional[str]:
    """Which car status field an entity reports, or None."""
    domain = str(entity_id or "").split(".", 1)[0]
    dc = str(device_class or "").strip().lower()
    toks = set(_tokens(f"{entity_id} {friendly_name}"))
    if domain == "device_tracker":
        return "location"
    if domain == "lock":
        return "lock"
    if domain == "climate":
        return "climate"
    if domain == "binary_sensor":
        if dc == "battery_charging" or (toks & {"charging", "charge", "plugged", "plug", "charger"}):
            return "charging"
        if dc == "door" or (toks & {"door", "doors", "trunk", "frunk"}):
            return "door"
        if dc == "window" or (toks & {"window", "windows"}):
            return "window"
        return None
    if domain == "sensor":
        if dc == "battery" or (toks & {"battery", "charge", "charged", "soc"}):
            return "charge"
        if toks & {"fuel", "gas", "petrol", "diesel"}:
            return "fuel"
        if "range" in toks:
            return "range"
        if toks & {"odometer", "odo", "mileage"}:
            return "odometer"
        return None
    if domain in ("switch", "button"):
        if toks & {"climate", "hvac", "precondition", "preconditioning", "defrost", "heater"}:
            return "climate_control"
        return None
    return None


def car_display_name(name_tokens: set, fallback: str = "the car") -> str:
    if not name_tokens:
        return fallback
    # keep a stable, readable order: alphabetical, capitalised
    parts = [t.capitalize() if not t.isdigit() else t for t in sorted(name_tokens)]
    return " ".join(parts) or fallback


def _clean_name(friendly: str, entity_id: str) -> str:
    """A readable vehicle name: the friendly name (or object id) with any trailing
    field words ('… Location', '… Battery') stripped, so 'My Model 3 Location'
    becomes 'My Model 3'."""
    raw = str(friendly or "").strip() or str(entity_id or "").split(".", 1)[-1].replace("_", " ")
    words = raw.split()
    while words and words[-1].lower() in _FIELD_WORDS:
        words.pop()
    return " ".join(words).strip()


def _best_name(members, tokens: set) -> str:
    """Pick the clearest display name for a grouped car: the vehicle name from its
    tracker/lock/climate entity if one reads cleanly, else a token join."""
    for domain in ("device_tracker", "lock", "climate", "sensor", "binary_sensor"):
        for st in members:
            if st.entity_id.split(".", 1)[0] != domain:
                continue
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            name = _clean_name(fn, st.entity_id)
            if name:
                return name
    return car_display_name(tokens)


def _num(state) -> Optional[float]:
    try:
        return float(str(state).strip().rstrip("%").strip())
    except (TypeError, ValueError):
        return None


# ── discovery + grouping ──────────────────────────────────────────────────────

def _excluded(hass, entity_id: str) -> bool:
    try:
        from .entity_filter import is_excluded
        return bool(is_excluded(hass, entity_id))
    except Exception:
        return False


# Fields that, clustered together under a shared name, signal a vehicle rather
# than a room. "location" (a device_tracker) is the strongest single signal —
# rooms don't carry one.
_VEHICLE_FIELDS: frozenset = frozenset({
    "location", "lock", "climate", "charge", "fuel", "range", "charging",
    "door", "window", "odometer", "climate_control",
})


def car_candidates(hass) -> list:
    """State objects that could belong to a vehicle: the owner's explicit list,
    any brand/word-tagged entity, and any entity that classifies as a car field
    (a tracker, lock, climate, or a charge/fuel/range/... sensor). The grouping
    step decides which clusters are actually cars. Exclusions honoured."""
    out = []
    seen: set[str] = set()
    want = set(_as_list(_opt(hass, "car_entities", [])))
    try:
        for st in hass.states.async_all():
            eid = st.entity_id
            if eid in seen or _excluded(hass, eid):
                continue
            fn = getattr(st, "attributes", {}).get("friendly_name", "")
            dc = getattr(st, "attributes", {}).get("device_class")
            if (eid in want or is_car_entity(eid, fn)
                    or classify_car_field(eid, fn, dc) is not None):
                out.append(st)
                seen.add(eid)
    except Exception:
        pass
    return out


def _group(states) -> list[dict]:
    """Greedy-group candidate state objects into one cluster per shared name-token."""
    groups: list[dict] = []   # {tokens:set, members:list}
    for st in states:
        fn = getattr(st, "attributes", {}).get("friendly_name", "")
        toks = _name_tokens(st.entity_id, fn)
        placed = False
        for g in groups:
            if toks & g["tokens"]:
                g["tokens"] |= toks
                g["members"].append(st)
                placed = True
                break
        if not placed:
            groups.append({"tokens": set(toks), "members": [st]})
    return groups


def _group_is_car(hass, g: dict) -> bool:
    """A cluster is a car if it carries a brand/word tag or is explicitly listed,
    or if it has a device_tracker plus at least two distinct vehicle fields (which
    a per-room lock/climate cluster never does)."""
    want = set(_as_list(_opt(hass, "car_entities", [])))
    has_tracker = False
    fields: set = set()
    for st in g["members"]:
        fn = getattr(st, "attributes", {}).get("friendly_name", "")
        if st.entity_id in want or is_car_entity(st.entity_id, fn):
            return True
        f = classify_car_field(st.entity_id, fn,
                               getattr(st, "attributes", {}).get("device_class"))
        if f in _VEHICLE_FIELDS:
            fields.add(f)
        if f == "location":
            has_tracker = True
    return has_tracker and len(fields) >= 2


def cars(hass) -> list[dict]:
    """A status dict per detected car. Read-only; never raises."""
    out: list[dict] = []
    try:
        groups = [g for g in _group(car_candidates(hass)) if _group_is_car(hass, g)]
        for g in groups:
            status = {"name": _best_name(g["members"], g["tokens"]), "entities": {}}
            for st in g["members"]:
                fn = getattr(st, "attributes", {}).get("friendly_name", "")
                attrs = getattr(st, "attributes", {}) or {}
                field = classify_car_field(st.entity_id, fn, attrs.get("device_class"))
                if field is None:
                    continue
                status["entities"].setdefault(field, st.entity_id)
                _apply_field(status, field, st, attrs)
            if status.get("entities"):
                out.append(status)
    except Exception:
        pass
    return out


def _apply_field(status: dict, field: str, st, attrs: dict) -> None:
    state = st.state
    if field == "location":
        loc = "home" if state == "home" else ("away" if state == "not_home" else str(state))
        status["location"] = loc
    elif field == "charge":
        n = _num(state)
        if n is not None:
            status["charge_pct"] = max(0.0, min(100.0, n))
    elif field == "fuel":
        n = _num(state)
        if n is not None:
            status["fuel_pct"] = max(0.0, min(100.0, n))
    elif field == "range":
        n = _num(state)
        if n is not None:
            status["range"] = n
            status["range_unit"] = attrs.get("unit_of_measurement", "")
    elif field == "odometer":
        n = _num(state)
        if n is not None:
            status["odometer"] = n
    elif field == "charging":
        status["charging"] = str(state).strip().lower() in ("on", "true", "charging", "yes")
    elif field == "lock":
        status["locked"] = (str(state).strip().lower() == "locked")
    elif field == "door":
        if str(state).strip().lower() in ("on", "open", "true"):
            status["doors_open"] = True
        else:
            status.setdefault("doors_open", False)
    elif field == "window":
        if str(state).strip().lower() in ("on", "open", "true"):
            status["windows_open"] = True
        else:
            status.setdefault("windows_open", False)
    elif field == "climate":
        status["climate"] = str(state)
        status["climate_entity"] = st.entity_id


def climate_is_off(status: dict) -> bool:
    """True when the car's cabin climate is not running (so a pre-condition offer
    makes sense). Unknown/absent climate counts as off."""
    c = str(status.get("climate", "")).strip().lower()
    if not c or c in _DEAD:
        return True
    return c not in _CLIMATE_ON


def spoken_status(status: dict) -> str:
    """A concise spoken line for one car's status."""
    name = status.get("name", "the car")
    bits: list[str] = []
    if "charge_pct" in status:
        seg = f"charged to {round(status['charge_pct'])}%"
        if status.get("charging"):
            seg += " and charging"
        bits.append(seg)
    elif "charging" in status and status["charging"]:
        bits.append("charging")
    if "fuel_pct" in status:
        bits.append(f"fuel at {round(status['fuel_pct'])}%")
    if "range" in status:
        unit = status.get("range_unit") or ""
        bits.append(f"about {round(status['range'])} {unit}".strip() + " of range")
    if "locked" in status:
        bits.append("locked" if status["locked"] else "unlocked")
    if status.get("doors_open"):
        bits.append("a door open")
    if status.get("windows_open"):
        bits.append("a window open")
    if "location" in status:
        loc = status["location"]
        bits.append("at home" if loc == "home" else (f"away" if loc == "away" else f"at {loc}"))
    if not bits:
        return f"{name}: no status available."
    return f"{name} is " + ", ".join(bits) + "."


def status_report(hass, name: Optional[str] = None) -> dict:
    """The car_status tool payload: every car, or the one whose name matches."""
    found = cars(hass)
    if name:
        nt = set(_tokens(name))
        filtered = [c for c in found if nt & set(_tokens(c.get("name", "")))]
        found = filtered or found
    return {
        "enabled": True,
        "cars": [{**c, "spoken": spoken_status(c)} for c in found],
        "count": len(found),
    }


# ── pre-conditioning suggestion (suggestion-first; rides the anticipation path) ─

_UNSET = object()


async def precondition_suggestion(hass, now: float = None, *, origin=_UNSET,
                                  events=None, travel_fn=None) -> list:
    """Before a timed calendar departure the owner drives to, offer to pre-condition
    the car's cabin — a *suggestion*, never an action. One offer per event per day.
    Off unless the owner enables it and a car with its climate off is present.
    Async (travel estimate does network); never raises.

    Seams (``origin``, ``events``, ``travel_fn``) are injectable for tests; by
    default they resolve through cognition/comms/travel."""
    out: list = []
    try:
        if not preconditioning_enabled(hass):
            return out
        now = now or time.time()
        found = [c for c in cars(hass) if climate_is_off(c)]
        if not found:
            return out
        car = found[0]

        import datetime
        from . import cognition, comms
        from . import jarvis_config

        try:
            lead_default = int(jarvis_config.get("departure_lead_minutes",
                               cognition.DEFAULT_DEPART_LEAD_MIN)
                               or cognition.DEFAULT_DEPART_LEAD_MIN)
        except Exception:
            lead_default = cognition.DEFAULT_DEPART_LEAD_MIN
        pre_lead = precondition_lead_minutes(hass)
        osrm_url = str(jarvis_config.get("departure_osrm_url", "") or "").strip() or None
        nominatim_url = str(jarvis_config.get("departure_nominatim_url", "") or "").strip() or None
        local_only = bool(jarvis_config.get("departure_local_only", False))
        if origin is _UNSET:
            origin = cognition._current_origin(hass)
        if events is None:
            events = comms.gather_events(hass)
        events = [e for e in events if e.get("start") and not e.get("all_day")]
        events.sort(key=lambda e: e["start"])
        now_dt = datetime.datetime.fromtimestamp(now)
        today = cognition._local_day(now)

        for ev in events:
            start_dt = ev["start"]
            if start_dt <= now_dt:
                continue
            if (start_dt - now_dt) > datetime.timedelta(hours=cognition.DEPART_LOOKAHEAD_H):
                break
            loc = ev.get("location")
            if not cognition._has_physical_location(loc):
                continue
            travel_min = None
            if origin and loc:
                tf = travel_fn
                if tf is None:
                    from . import travel
                    tf = lambda h, o, d: travel.travel_minutes(
                        h, o, d, osrm_url, nominatim_url, local_only)
                travel_min = await tf(hass, origin, loc)
            lead = (travel_min + cognition.DEPART_PREP_BUFFER_MIN) if travel_min is not None else lead_default
            leave_at = start_dt - datetime.timedelta(minutes=lead)
            precondition_at = leave_at - datetime.timedelta(minutes=pre_lead)
            # fire inside the window [precondition_at, leave_at)
            if now_dt < precondition_at or now_dt >= leave_at:
                continue
            title = ev.get("title") or "an event"
            key = "precondition:%s:%s" % (title, start_dt.strftime("%Y%m%d%H%M"))
            if _SUGGESTED.get(key) == today:
                continue
            _SUGGESTED[key] = today
            mins_to_leave = max(0, int((leave_at - now_dt).total_seconds() // 60))
            lang = cognition._lang(hass)
            try:
                from . import anticipation_i18n as _ai
                msg = _ai.message("precondition", lang, car=car.get("name", "the car"),
                                  event=title, minutes=mins_to_leave)
            except Exception:
                msg = (f"You leave for {title} in about {mins_to_leave} minutes — "
                       f"shall I start the {car.get('name', 'car')}'s climate so it's ready?")
            out.append({
                "type": "anticipation_precondition", "urgency": "low",
                "message": msg, "pattern_key": key, "offer": True,
            })
            break
    except Exception as exc:
        _LOGGER.debug("car precondition_suggestion error: %s", exc)
    return out
