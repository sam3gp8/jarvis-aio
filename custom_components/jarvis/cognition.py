"""
JARVIS local cognition layer.

A zero-cloud-cost reasoning stage that sees EVERY state change, maintains a
lightweight per-entity model of the home's normal rhythm, and decides which
events are salient enough to escalate to a cloud LLM.

It is strictly ADDITIVE to the observer's existing static pre-filter: it never
suppresses anything the static filter already escalates (no regression). It
only *adds* escalations for genuine anomalies the static filter would miss —
e.g. a numeric sensor spiking far outside its learned range, or a device
changing at an hour it normally never does. The user-configurable hourly cap
(`classifier_rate_limit`) remains the hard backstop on cloud cost.

This module is also the substrate for future ANTICIPATION: the per-entity model
(change frequency, value range, time-of-day histogram) is exactly what a
predictor will read to forecast "this usually happens by now" events. The
salience scorer is deliberately swappable behind decide() — today it is
heuristics; once a local Ollama model is available it can back the same call
with no change to the observer pipeline.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import math
import re
import time
from collections import deque, namedtuple

from . import anticipation_i18n as _ai  # leaf module, no package imports (#539)

_LOGGER = logging.getLogger(__name__)

# ── Tunables ─────────────────────────────────────────────────────────────────
MODEL_MAX_ENTITIES = 1500       # bound memory; evict least-recently-changed
TRANSITION_WINDOW = 50          # keep last N transition timestamps per entity
RARE_TRANSITIONS_PER_DAY = 3.0  # ≤ this many/day (avg) ⇒ a "rare" change
NUMERIC_MIN_SAMPLES = 30        # need this many readings before trusting stats
Z_SPIKE = 4.0                   # |z| ≥ this ⇒ strong anomaly
Z_DRIFT = 3.0                   # |z| ≥ this ⇒ mild anomaly
DEFAULT_THRESHOLD = 0.6         # salience ≥ this ⇒ escalate (anomaly path)

SAFETY_CLASSES = {
    "smoke", "gas", "carbon_monoxide", "moisture", "safety", "tamper",
}
# device_class "problem" is a DIAGNOSTIC, not life-safety — a stale backup, a
# failed update check, an addon complaint. It gets its own moderate tier below,
# and system-maintenance entities are damped to informational so housekeeping
# flags never masquerade as security events.
_MAINTENANCE_HINTS = (
    "backup", "stale", "update", "snapshot", "certificat", "reboot",
    "restart_required", "hacs", "supervisor", "firmware", "addon", "config_entry",
)
SECURITY_DOMAINS = {"lock", "alarm_control_panel"}
OPENING_CLASSES = {"door", "window", "garage_door", "opening"}

# Diagnostic / technical numeric sensors a home butler has no business reasoning
# about: their values legitimately swing (board/CPU temps, RF signal, reactive
# power, link stats, frame rates), so the numeric-anomaly path would escalate
# them endlessly. We suppress only the ANOMALY signal for these — genuine
# safety/access triggers are unaffected (and don't apply to these anyway).
# Matched by device_class, unit, or entity-id hint so no entity registry needed.
_TECH_DEVICE_CLASSES = frozenset({
    "signal_strength", "data_rate", "data_size", "frequency",
})
_TECH_UNITS = frozenset({
    "dbm", "kvar", "var", "va", "kva", "hz", "khz", "mhz", "ghz",
    "mbit/s", "kbit/s", "kb/s", "mb/s", "gb/s", "kib/s", "mib/s",
})
_TECH_ENTITY_HINTS = (
    "hwmon", "signal_strength", "rssi", "linkquality", "_lqi", "uptime",
    "packet", "cpu_", "_cpu", "package_id", "core_temp", "_temp_core",
    "memory_use", "disk_use", "processor", "load_1m", "load_5m", "load_15m",
    "throughput", "bytes", "framerate", "_fps",
)
# A safety binary_sensor is an emergency only in its ACTIVE state ("on"); an
# alarm panel only when "triggered"/"pending". Going unavailable/unknown or
# returning to normal (off/dry/clear) is NEVER a trigger.
_ALARM_ACTIVE = {"triggered", "pending"}

Decision = namedtuple("Decision", ["escalate", "salience", "reason"])

# ── Anticipation: occupancy / expected-state-by-hour ─────────────────────────
OCCUPANCY_DOMAINS = {"lock", "cover", "alarm_control_panel"}
OCCUPANCY_BINARY_CLASSES = {"door", "window", "garage_door", "opening", "garage", "lock"}
# Opening classes (doors/windows/garage) whose "unusual for this hour"
# anticipation can be silenced independently of awareness (v7.90.0). Excludes
# "lock" deliberately — lock-state anticipations are governed separately.
_OPENING_CLASSES = {"door", "window", "garage_door", "opening", "garage"}
OCC_SAMPLE_INTERVAL = 900       # seconds between occupancy samples (≈15 min)
OCC_MIN_SAMPLES_PER_HOUR = 20   # need ~5 days of samples before trusting an hour
OCC_UNUSUAL_SHARE = 0.20        # current state < this share at this hour ⇒ unusual
OCC_MIN_STILLNESS = 600         # entity must have held the state ≥ 10 min (not transient)
PREDICT_COOLDOWN = 3600         # re-announce the same entity at most hourly
_DEAD_STATES = {"unknown", "unavailable", "none", "", None}

# Recurring daily-event ("usually happened by now") detection
RECUR_DOMAINS = {"binary_sensor", "lock", "cover", "alarm_control_panel"}
RECUR_MIN_DAYS = 7              # need at least a week of daily occurrences
RECUR_MAX_STD = 2700            # ≤45-min spread ⇒ a consistent daily routine
RECUR_TOL_MIN = 1800            # overdue grace floor (30 min past usual time)
RECUR_TOL_MAX = 3600            # overdue grace cap (60 min)

# Presence routines (person / device_tracker)
PRESENCE_DOMAINS = {"person", "device_tracker"}
PRESENCE_DEBOUNCE = 300         # router/bluetooth trackers must hold ≥5 min
                                # (debounces Wi-Fi flap that plagues LAN trackers)
PRESENCE_DEBOUNCE_GPS = 60      # GPS/location trackers report reliably off-network,
                                # so they're trusted far faster than network trackers
APPROACH_OUTER_KM = 5.0         # within this of home AND closing ⇒ "heading home"
APPROACH_MIN_CLOSE_KM = 0.05    # must be ≥50 m closer than last reading to count

_PREDICT_COOLDOWNS: dict = {}
_RECUR_ALERTED: dict = {}       # entity_id -> local-day-ordinal last alerted
_LAST_DIST: dict = {}           # entity_id -> last distance-to-home (km)
_APPROACH_ALERTED: dict = {}    # entity_id -> already flagged this approach


class _Entry:
    """Lightweight per-entity model. Bounded memory."""
    __slots__ = (
        "last_state", "last_changed", "first_seen", "transitions",
        "n", "mean", "m2", "hours", "occ", "daily_first", "last_first_day",
        "depart_first", "return_first", "pres_depart_day", "pres_return_day",
    )

    def __init__(self, now: float):
        self.last_state = ""
        self.last_changed = now
        self.first_seen = now
        self.transitions: deque = deque(maxlen=TRANSITION_WINDOW)
        # Welford online numeric stats
        self.n = 0
        self.mean = 0.0
        self.m2 = 0.0
        # change count per hour-of-day (0..23)
        self.hours = [0] * 24
        # occupancy: per-hour {state: count} — "what state is normal at hour H"
        self.occ: dict = {}
        # daily routine: seconds-since-local-midnight of the FIRST change each
        # day (one per day), for "this usually happens by now" detection.
        self.daily_first: deque = deque(maxlen=45)
        self.last_first_day = 0
        # presence routines (person/device_tracker): first DEBOUNCED departure
        # and latest DEBOUNCED arrival each day, for "usually out/home by now".
        self.depart_first: deque = deque(maxlen=45)
        self.return_first: deque = deque(maxlen=45)
        self.pres_depart_day = 0
        self.pres_return_day = 0


# ── Module state ─────────────────────────────────────────────────────────────
_MODEL: dict[str, _Entry] = {}
_EVENTS_SEEN = 0
_ANOMALIES_ESCALATED = 0

# Per-entity cooldown for anomaly-only escalations, so one noisy sensor can't
# flood the pipeline. Safety/access triggers bypass this entirely.
ANOMALY_COOLDOWN = 1800.0        # seconds — re-escalate a given entity ≤ every 30 min
_LAST_ANOMALY: dict = {}         # entity_id -> last anomaly-escalation time


def reset() -> None:
    """Clear the learned model (called on observer restart)."""
    global _EVENTS_SEEN, _ANOMALIES_ESCALATED
    _MODEL.clear()
    _PREDICT_COOLDOWNS.clear()
    _RECUR_ALERTED.clear()
    _LAST_DIST.clear()
    _APPROACH_ALERTED.clear()
    _LAST_ANOMALY.clear()
    _EVENTS_SEEN = 0
    _ANOMALIES_ESCALATED = 0


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _local_day(now: float) -> int:
    # Proleptic Gregorian ordinal in LOCAL time: monotonic (good for spans) and
    # unique per calendar day (good for equality).
    return datetime.datetime.fromtimestamp(now).toordinal()


def _secs_since_midnight(now: float) -> int:
    lt = time.localtime(now)
    return lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec


def _evict_if_full() -> None:
    if len(_MODEL) < MODEL_MAX_ENTITIES:
        return
    # Evict the least-recently-changed entity (cheap, rare).
    oldest_key = min(_MODEL, key=lambda k: _MODEL[k].last_changed)
    _MODEL.pop(oldest_key, None)


def observe(entity_id: str, old_state, new_value, now: float) -> _Entry:
    """
    Update the per-entity model from a state change. Called for EVERY event,
    including telemetry the static filter drops — this is the learning surface.
    Returns the entry (post-update).
    """
    entry = _MODEL.get(entity_id)
    if entry is None:
        _evict_if_full()
        entry = _Entry(now)
        _MODEL[entity_id] = entry

    # Transition bookkeeping (only count genuine value changes)
    if new_value != entry.last_state:
        entry.transitions.append(now)
        lt = time.localtime(now)
        entry.hours[lt.tm_hour] += 1
        entry.last_changed = now
        # First change of the day → record (day, time-of-day) for routine detection
        day_ord = _local_day(now)
        if entry.last_first_day != day_ord:
            entry.last_first_day = day_ord
            entry.daily_first.append((day_ord, _secs_since_midnight(now)))
    entry.last_state = new_value if new_value is not None else entry.last_state

    # Numeric running stats (Welford) — only for parseable numbers
    val = _to_float(new_value)
    if val is not None:
        entry.n += 1
        delta = val - entry.mean
        entry.mean += delta / entry.n
        entry.m2 += delta * (val - entry.mean)

    return entry


def _is_rare(entry: _Entry, now: float) -> bool:
    """True if this entity changes infrequently (avg ≤ RARE/day over its life)."""
    if len(entry.transitions) < 2:
        return False
    span = max(now - entry.first_seen, 1.0)
    per_day = len(entry.transitions) / (span / 86400.0)
    return per_day <= RARE_TRANSITIONS_PER_DAY


def _is_unusual_hour(entry: _Entry, now: float) -> bool:
    """True if this hour is one the entity rarely changes in (and we have history)."""
    total = sum(entry.hours)
    if total < 20:  # not enough history to judge
        return False
    hour = time.localtime(now).tm_hour
    share = entry.hours[hour] / total
    return share < 0.02  # this hour accounts for <2% of all its changes


def _is_safety_trigger(domain, dclass, new_value) -> bool:
    """
    True only when a safety/security sensor ENTERS its active/emergency state.
    Unavailability, unknown, or a return to normal (off/dry/clear) is never a
    trigger — connectivity blips must not be read as the sensor going off.
    """
    v = str(new_value).lower() if new_value is not None else ""
    if v in ("", "unavailable", "unknown", "none"):
        return False
    if dclass in SAFETY_CLASSES:
        return v == "on"
    if domain == "alarm_control_panel":
        return v in _ALARM_ACTIVE
    return False


def _is_technical(entity_id, dclass, unit) -> bool:
    """A diagnostic/technical numeric sensor whose swings aren't worth reasoning
    about (CPU/board temps, RF signal, reactive power, link stats). Matched by
    device_class, unit, or entity-id hint so it needs no entity registry."""
    eid = (entity_id or "").lower()
    if any(h in eid for h in _TECH_ENTITY_HINTS):
        return True
    if dclass and str(dclass).lower() in _TECH_DEVICE_CLASSES:
        return True
    if unit and str(unit).lower() in _TECH_UNITS:
        return True
    return False


def _salience(domain, dclass, new_value, entry, now, entity_id="", unit=None) -> tuple:
    """Local heuristic salience in [0, 1] plus a short human reason."""
    score = 0.0
    reasons = []

    eid = (entity_id or "").lower()
    maintenance = any(h in eid for h in _MAINTENANCE_HINTS)

    if _is_safety_trigger(domain, dclass, new_value):
        score = max(score, 0.9); reasons.append("safety/security trigger")
    elif dclass == "problem" and str(new_value).lower() == "on":
        if maintenance:
            score = max(score, 0.15); reasons.append("system maintenance — informational")
        else:
            score = max(score, 0.4); reasons.append("device problem reported")
    elif domain == "cover" or dclass in OPENING_CLASSES or domain in SECURITY_DOMAINS:
        score = max(score, 0.55); reasons.append("access-point")

    # Numeric anomaly — the core value-add (catches spikes the static filter drops).
    # Skipped for diagnostic/technical sensors, whose values legitimately spike and
    # would otherwise flood the pipeline with meaningless escalations.
    val = _to_float(new_value)
    if (val is not None and entry.n >= NUMERIC_MIN_SAMPLES
            and not _is_technical(entity_id, dclass, unit)):
        variance = entry.m2 / entry.n if entry.n else 0.0
        std = variance ** 0.5
        if std > 1e-9:
            z = abs(val - entry.mean) / std
            if z >= Z_SPIKE:
                score = max(score, 0.7); reasons.append(f"value spike (z={z:.1f})")
            elif z >= Z_DRIFT:
                score = max(score, 0.55); reasons.append(f"value drift (z={z:.1f})")

    if _is_rare(entry, now):
        score = min(1.0, score + 0.15); reasons.append("rare transition")
    if _is_unusual_hour(entry, now):
        score = min(1.0, score + 0.10); reasons.append("unusual hour")

    return score, ", ".join(reasons) if reasons else "routine"


def process(event, threshold: float = DEFAULT_THRESHOLD) -> Decision:
    """
    Observe an event into the model and decide whether it is salient enough to
    escalate to the cloud LLM. Safe to call on every state change.

    The returned Decision.escalate is the *anomaly* signal — the observer ORs it
    with the static pre-filter, so escalate=True here only ever ADDS coverage.
    """
    global _EVENTS_SEEN, _ANOMALIES_ESCALATED
    _EVENTS_SEEN += 1

    try:
        entity_id = event.data.get("entity_id", "")
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        new_value = new_state.state if new_state else None
        dclass = new_state.attributes.get("device_class") if new_state else None
        unit = new_state.attributes.get("unit_of_measurement") if new_state else None
        domain = entity_id.split(".", 1)[0] if entity_id else ""
        now = time.time()

        entry = observe(entity_id, old_state, new_value, now)
        score, reason = _salience(domain, dclass, new_value, entry, now, entity_id, unit)
        escalate = score >= threshold
        if escalate:
            # An anomaly-only escalation (no safety/access driver) is subject to a
            # per-entity cooldown so a single noisy sensor can't flood the pipeline.
            # Safety and access triggers always pass through immediately.
            important = ("safety/security trigger" in reason
                         or "access-point" in reason
                         or "device problem reported" in reason)
            if not important:
                last = _LAST_ANOMALY.get(entity_id, 0.0)
                if now - last < ANOMALY_COOLDOWN:
                    escalate = False
                else:
                    _LAST_ANOMALY[entity_id] = now
        if escalate:
            _ANOMALIES_ESCALATED += 1
        return Decision(escalate=escalate, salience=round(score, 3), reason=reason)
    except Exception as exc:  # never let cognition break the observer
        _LOGGER.debug("cognition.process error: %s", exc)
        return Decision(escalate=False, salience=0.0, reason="error")


def stats() -> dict:
    """Snapshot for the panel / observability, incl. learning progress."""
    predictable = 0
    routines = 0
    presence_routines = 0
    for eid, e in _MODEL.items():
        if any(sum(b.values()) >= OCC_MIN_SAMPLES_PER_HOUR for b in e.occ.values()):
            predictable += 1
        if eid.split(".", 1)[0] in PRESENCE_DOMAINS:
            if _routine_of_pts(list(e.depart_first)):
                presence_routines += 1
            if _routine_of_pts(list(e.return_first)):
                presence_routines += 1
        elif _routine_of(e) is not None:
            routines += 1
    return {
        "entities_tracked": len(_MODEL),
        "events_seen": _EVENTS_SEEN,
        "anomalies_escalated": _ANOMALIES_ESCALATED,
        "predictable": predictable,
        "routines": routines,
        "presence_routines": presence_routines,
    }


def presence_schedule(hass=None) -> list:
    """Learned usual leave / arrive times per presence entity (person or
    device_tracker).

    Returns a list of ``{entity_id, name, usual_depart, usual_return, …}`` for
    each presence entity that has a CONSISTENT near-daily routine (``_routine_of_pts``
    — at least a week of day-to-day data with a ≤45-min spread); ``usual_depart``
    is when they usually leave, ``usual_return`` when they usually get home (both
    ``HH:MM``), each with its spread in minutes and the sample count. Entities with
    no learned routine are omitted, so an empty list means "nothing learned yet".
    A pure read of the in-memory model; never raises."""
    out: list = []
    try:
        for eid, e in _MODEL.items():
            if eid.split(".", 1)[0] not in PRESENCE_DOMAINS:
                continue
            dep = _routine_of_pts(list(e.depart_first))
            ret = _routine_of_pts(list(e.return_first))
            if not dep and not ret:
                continue
            name = eid
            if hass is not None:
                try:
                    st = hass.states.get(eid)
                    if st:
                        name = st.attributes.get("friendly_name", eid)
                except Exception:
                    pass
            row = {"entity_id": eid, "name": name}
            if dep:
                row["usual_depart"] = _hhmm(dep[0])
                row["depart_spread_min"] = round(dep[1] / 60.0, 1)
                row["depart_samples"] = len(e.depart_first)
            if ret:
                row["usual_return"] = _hhmm(ret[0])
                row["return_spread_min"] = round(ret[1] / 60.0, 1)
                row["return_samples"] = len(e.return_first)
            out.append(row)
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("presence_schedule error: %s", exc)
    return out


# ── Anticipation ─────────────────────────────────────────────────────────────
def _humanize(state, dclass) -> str:
    """Render a state for speech (door 'on'→open, lock stays locked/unlocked)."""
    s = str(state)
    if dclass in ("door", "window", "garage_door", "opening", "garage"):
        return {"on": "open", "off": "closed"}.get(s, s)
    return s.replace("_", " ")


def _lang(hass) -> str:
    """The household's configured output language for proactive alerts (#539).

    These anticipation / routine mentions are built WITHOUT the LLM, so the
    agent's language directive never touched them — a non-English household got
    them in hard-coded English. They carry no per-request pipeline language
    (they fire from a background loop), so this resolves from JARVIS's
    output_language / ui_language / the HA system language. Never raises."""
    try:
        from .language import configured_language
        return configured_language(hass)
    except Exception:
        return "en"


def _occupancy_candidates(hass):
    """Discrete-state entities whose 'normal state by hour' is meaningful."""
    out = []
    states = hass.states
    for dom in OCCUPANCY_DOMAINS:
        try:
            out.extend(states.async_all(dom))
        except Exception:
            pass
    try:
        for st in states.async_all("binary_sensor"):
            if st.attributes.get("device_class") in OCCUPANCY_BINARY_CLASSES:
                out.append(st)
    except Exception:
        pass
    return out


def sample_occupancy(hass, now: float = None) -> int:
    """
    Sample the current state of occupancy-relevant entities into the per-hour
    occupancy model. Called periodically (≈every 15 min) — over days this learns
    'the garage is closed at this hour 95% of the time'. Returns count sampled.
    """
    now = now or time.time()
    hour = time.localtime(now).tm_hour
    sampled = 0
    try:
        for st in _occupancy_candidates(hass):
            sval = st.state
            if sval in _DEAD_STATES:
                continue
            eid = st.entity_id
            entry = _MODEL.get(eid)
            if entry is None:
                _evict_if_full()
                entry = _Entry(now)
                entry.last_state = sval
                _MODEL[eid] = entry
            bucket = entry.occ.setdefault(hour, {})
            bucket[sval] = bucket.get(sval, 0) + 1
            if bucket[sval] > 50000:  # decay guard
                for k in list(bucket):
                    bucket[k] //= 2
            sampled += 1
    except Exception as exc:
        _LOGGER.debug("sample_occupancy error: %s", exc)
    return sampled


def _opening_alerts_enabled() -> bool:
    """Whether to announce door/window/garage 'unusual for this time' alerts.
    On by default. When off, those entities stay fully in awareness (Sentinel,
    intrusion, lockdown, status queries) — only the proactive spoken mention of
    their open/closed state is suppressed."""
    try:
        from . import jarvis_config
        return bool(jarvis_config.get("door_window_alerts_enabled", True))
    except Exception:
        return True


def predict(hass, now: float = None) -> list:
    """
    Flag entities currently in a state that's unusual for this hour, held long
    enough to not be a transient. Returns action dicts (same shape the proactive
    managers use) for the cognitive-core tick to announce through the gated path.
    """
    now = now or time.time()
    hour = time.localtime(now).tm_hour
    out = []
    try:
        for eid, entry in list(_MODEL.items()):
            bucket = entry.occ.get(hour)
            if not bucket:
                continue
            total = sum(bucket.values())
            if total < OCC_MIN_SAMPLES_PER_HOUR:
                continue
            st = hass.states.get(eid)
            if st is None or st.state in _DEAD_STATES:
                continue
            cur = st.state
            share = bucket.get(cur, 0) / total
            if share >= OCC_UNUSUAL_SHARE:
                continue  # normal for this hour
            if (now - entry.last_changed) < OCC_MIN_STILLNESS:
                continue  # transient — let it settle
            if (now - _PREDICT_COOLDOWNS.get(eid, 0.0)) < PREDICT_COOLDOWN:
                continue
            dominant = max(bucket, key=bucket.get)
            if dominant == cur:
                continue
            dclass = st.attributes.get("device_class")
            # Door/window/garage "open at an unusual time" mentions are separately
            # silenceable (v7.90.0). The entity is still sampled and stays visible
            # to every other subsystem; only this proactive announcement is gated.
            if dclass in _OPENING_CLASSES and not _opening_alerts_enabled():
                continue
            _PREDICT_COOLDOWNS[eid] = now
            name = st.attributes.get("friendly_name", eid)
            domain = eid.split(".", 1)[0]
            urgency = "medium" if domain in ("lock", "alarm_control_panel", "cover") else "low"
            lang = _lang(hass)
            msg = _ai.message(
                "unusual_state", lang, name=name,
                state=_ai.state_word(cur, lang, dclass),
                usual=_ai.state_word(dominant, lang, dclass))
            out.append({
                "type": "anticipation",
                "urgency": urgency,
                "message": msg,
                "pattern_key": f"anticipate:{eid}",
                "offer": False,
            })
    except Exception as exc:
        _LOGGER.debug("predict error: %s", exc)
    return out


def _routine_of_pts(pts):
    """
    Core routine test on a list of (day_ord, secs) points: enough days, low
    time-of-day spread, and occurring on most days in its span. Returns
    (mean_secs, std_secs) or None.
    """
    if len(pts) < RECUR_MIN_DAYS:
        return None
    secs = [s for (_d, s) in pts]
    m = sum(secs) / len(secs)
    std = (sum((x - m) ** 2 for x in secs) / len(secs)) ** 0.5
    if std > RECUR_MAX_STD:
        return None
    days = [d for (d, _s) in pts]
    span = (max(days) - min(days)) + 1
    if span <= 0 or (len(pts) / span) < 0.6:
        return None
    return m, std


def _routine_of(entry: _Entry):
    """
    Return (mean_secs, std_secs) if this entity has a CONSISTENT, near-daily
    routine — enough days, low time-of-day spread, and occurring on most days in
    its observed span. Otherwise None. This is what makes "usually by now" safe:
    it won't fire for events that merely happen at a consistent time but rarely.
    """
    return _routine_of_pts(list(entry.daily_first))


def _hhmm(secs: float) -> str:
    return f"{int(secs // 3600):02d}:{int((secs % 3600) // 60):02d}"


def _is_home(state) -> bool:
    return state == "home"


def _is_away(state) -> bool:
    return state not in _DEAD_STATES and state != "home"


def _last_changed_ts(st):
    try:
        return st.last_changed.timestamp()
    except Exception:
        return None


def _source_type(st) -> str:
    return (st.attributes.get("source_type") or "").lower()


def _entity_coords(st):
    lat = st.attributes.get("latitude")
    lon = st.attributes.get("longitude")
    if lat is None or lon is None:
        return None
    try:
        return float(lat), float(lon)
    except (TypeError, ValueError):
        return None


def _is_gps(st) -> bool:
    # A tracker is location-aware (works off-network) if HA marks it gps OR it
    # exposes coordinates — covers person entities backed by a GPS tracker.
    return _source_type(st) == "gps" or _entity_coords(st) is not None


def _debounce_for(st) -> int:
    return PRESENCE_DEBOUNCE_GPS if _is_gps(st) else PRESENCE_DEBOUNCE


def _home_coords(hass):
    z = hass.states.get("zone.home")
    if z is not None:
        c = _entity_coords(z)
        if c:
            return c
    try:
        return float(hass.config.latitude), float(hass.config.longitude)
    except Exception:
        return None


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def distance_home_km(hass, st):
    """Great-circle distance from an entity's GPS coords to home, or None."""
    hc = _home_coords(hass)
    ec = _entity_coords(st)
    if not hc or not ec:
        return None
    return _haversine_km(ec[0], ec[1], hc[0], hc[1])


def _log_decision(kind, observation, interpretation, decision, reason, confidence=None):
    """Record a proactive decision to the immutable Decision Record (v7.32.0).
    Best-effort by design — a logging failure must never break the decision."""
    try:
        from . import decision_record
        decision_record.record(
            kind, observation=observation, interpretation=interpretation,
            decision=decision, reason=reason, confidence=confidence,
        )
    except Exception:
        pass


def predict_overdue(hass, now: float = None) -> list:
    """Legacy sync API for the cognitive scheduler and tests."""
    out, pending = _predict_overdue_loop(hass, now)
    for key, today, args in pending:
        _log_decision(*args)
        _RECUR_ALERTED[key] = today
    return out


async def async_predict_overdue(hass, now: float = None) -> list:
    """Loop-owned predictor with decision-record writes on the executor."""
    out, pending = _predict_overdue_loop(hass, now)
    for key, today, args in pending:
        await hass.async_add_executor_job(_log_decision, *args)
        _RECUR_ALERTED[key] = today
    return out


def _predict_overdue_loop(hass, now: float = None) -> tuple[list, list]:
    now = now or time.time()
    out = []
    pending = []
    today = _local_day(now)
    now_secs = _secs_since_midnight(now)
    try:
        for eid, entry in list(_MODEL.items()):
            if eid.split(".", 1)[0] not in RECUR_DOMAINS:
                continue
            routine = _routine_of(entry)
            if routine is None:
                continue
            mean_s, std_s = routine
            tol = min(max(2 * std_s, RECUR_TOL_MIN), RECUR_TOL_MAX)
            if now_secs <= mean_s + tol:
                continue
            if entry.last_first_day == today:
                continue
            if _RECUR_ALERTED.get(eid) == today:
                continue
            st = hass.states.get(eid)
            name = st.attributes.get("friendly_name", eid) if st else eid
            usual = f"{int(mean_s // 3600):02d}:{int((mean_s % 3600) // 60):02d}"
            pending.append((eid, today, (
                "anticipation_overdue",
                {"entity": name, "entity_id": eid, "usual_active_by": usual},
                {"predicted": "no activity yet, past the usual time"},
                "flag overdue activity",
                "recurring daily activity pattern",
            )))
            out.append({
                "type": "anticipation_overdue",
                "urgency": "low",
                "message": _ai.message("overdue_activity", _lang(hass),
                                       name=name, time=usual),
                "pattern_key": f"overdue:{eid}",
                "offer": False,
            })
    except Exception as exc:
        _LOGGER.debug("predict_overdue error: %s", exc)
    return out, pending


def _predict_overdue_sync(hass, now: float = None) -> list:
    """Compatibility alias for callers that used the pre-refactor helper."""
    out, pending = _predict_overdue_loop(hass, now)
    for key, today, args in pending:
        _log_decision(*args)
        _RECUR_ALERTED[key] = today
    return out


def _presence_entities(hass):
    out = []
    for dom in PRESENCE_DOMAINS:
        try:
            out.extend(hass.states.async_all(dom))
        except Exception:
            pass
    return out


def sample_presence(hass, now: float = None) -> int:
    """
    Record debounced departure/arrival times for person/device_tracker entities.
    A state must have held ≥PRESENCE_DEBOUNCE to count, so brief Wi-Fi/GPS flaps
    don't pollute the routine. Departure = first stable 'away' of the day;
    arrival = the LATEST stable 'home' of the day (i.e. home-for-the-evening),
    only counted on days the person actually left. Called periodically.
    """
    now = now or time.time()
    today = _local_day(now)
    seen = 0
    try:
        for st in _presence_entities(hass):
            cur = st.state
            if cur in _DEAD_STATES:
                continue
            eid = st.entity_id
            entry = _MODEL.get(eid)
            if entry is None:
                _evict_if_full()
                entry = _Entry(now)
                entry.last_state = cur
                _MODEL[eid] = entry
            ts = _last_changed_ts(st)
            if ts is None or (now - ts) < _debounce_for(st):
                continue  # unknown age, or not held long enough for THIS tracker type
            tsecs = _secs_since_midnight(ts)
            seen += 1
            if _is_away(cur):
                if entry.pres_depart_day != today:        # first stable away today
                    entry.pres_depart_day = today
                    entry.depart_first.append((today, tsecs))
            elif _is_home(cur):
                if entry.pres_depart_day == today:         # returned after leaving
                    if entry.pres_return_day == today and entry.return_first \
                            and entry.return_first[-1][0] == today:
                        entry.return_first[-1] = (today, tsecs)  # keep LATEST arrival
                    else:
                        entry.pres_return_day = today
                        entry.return_first.append((today, tsecs))
    except Exception as exc:
        _LOGGER.debug("sample_presence error: %s", exc)
    return seen


# ── Leave-time / departure anticipation (v6.84.0) ───────────────────────
DEFAULT_DEPART_LEAD_MIN = 30    # prep+travel lead when no travel sensor is set
DEPART_PREP_BUFFER_MIN = 5      # added to the computed travel-time minutes
DEPART_LOOKAHEAD_H = 3          # only consider events starting within N hours

# A "time to head out" alert only makes sense for events you physically travel
# to. These markers identify a location that is really a video/phone call (or an
# explicit "online" note) rather than a place — those are skipped when the
# departure_require_location gate is on (issue #233).
_VIRTUAL_LOCATION_RE = re.compile(
    r"https?://|zoom\.us|meet\.google|teams\.microsoft|teams\.live|"
    r"webex\.|gotomeet|whereby\.com|\bgoogle meet\b|\bmicrosoft teams\b|"
    r"\bonline\b|\bvirtual\b|\bvideo ?call\b|\bphone ?call\b|\bdial-?in\b",
    re.IGNORECASE,
)


def _has_physical_location(loc) -> bool:
    """True when a calendar event's location looks like a real place to travel
    to — non-empty and not a video-call link / 'online' marker. Departure
    ('time to head out') alerts are only meaningful for physical locations."""
    s = str(loc or "").strip()
    if not s:
        return False
    return _VIRTUAL_LOCATION_RE.search(s) is None


def _current_origin(hass):
    """Where the user is now, for travel time: a configured origin entity, else
    the first person with GPS coordinates, else home (v6.89.0)."""
    try:
        from . import jarvis_config
        ent = str(jarvis_config.get("departure_origin_entity", "") or "").strip()
        if ent:
            st = hass.states.get(ent)
            if st is not None:
                c = _entity_coords(st)
                if c:
                    return c
        for st in hass.states.async_all("person"):
            c = _entity_coords(st)
            if c:
                return c
    except Exception:
        pass
    return _home_coords(hass)


async def predict_departure(hass, now: float = None) -> list:
    """Leave-time anticipation ("leave now, sir"): for the nearest upcoming
    timed calendar event, warn once when it's time to head out.

    Travel time is computed from device tracking (your live location) to the
    event's geocoded location via open-source geocoding + routing (Nominatim +
    OSRM, keyless) — see travel.py. An explicit travel-time sensor is used
    instead if you've set one; failing everything, a configurable default lead
    is used. Returns action dicts for the gated announce path. One alert per
    event per day. Async (does network); never raises.
    """
    now = now or time.time()
    out = []
    try:
        from . import jarvis_config
        if not bool(jarvis_config.get("departure_alerts_enabled", True)):
            return out
        try:
            lead_default = int(jarvis_config.get("departure_lead_minutes",
                               DEFAULT_DEPART_LEAD_MIN) or DEFAULT_DEPART_LEAD_MIN)
        except Exception:
            lead_default = DEFAULT_DEPART_LEAD_MIN
        # only nudge for events you actually travel to — online meetings and
        # location-less events are skipped unless the gate is turned off (#233)
        require_loc = bool(jarvis_config.get("departure_require_location", True))
        # optional explicit travel-time sensor override (minutes)
        sensor_min = None
        travel_entity = str(jarvis_config.get("departure_travel_sensor", "") or "").strip()
        if travel_entity and hass is not None:
            tst = hass.states.get(travel_entity)
            if tst is not None and tst.state not in _DEAD_STATES:
                try:
                    sensor_min = float(tst.state)
                except Exception:
                    sensor_min = None
        osrm_url = str(jarvis_config.get("departure_osrm_url", "") or "").strip() or None
        nominatim_url = str(jarvis_config.get("departure_nominatim_url", "") or "").strip() or None
        local_only = bool(jarvis_config.get("departure_local_only", False))
        origin = _current_origin(hass)

        from . import comms
        events = [e for e in comms.gather_events(hass)
                  if e.get("start") and not e.get("all_day")]
        events.sort(key=lambda e: e["start"])

        now_dt = datetime.datetime.fromtimestamp(now)
        today = _local_day(now)
        for ev in events:
            start_dt = ev["start"]
            if start_dt <= now_dt:
                continue
            if (start_dt - now_dt) > datetime.timedelta(hours=DEPART_LOOKAHEAD_H):
                break  # sorted — nothing closer beyond the horizon
            loc = ev.get("location")
            if require_loc and not _has_physical_location(loc):
                continue  # online / location-less event — no "time to head out"
            # travel minutes: explicit sensor > OSS route(origin -> location) > default
            travel_min = sensor_min
            if travel_min is None and origin and loc:
                from . import travel
                travel_min = await travel.travel_minutes(
                    hass, origin, loc, osrm_url, nominatim_url, local_only)
            lead = (travel_min + DEPART_PREP_BUFFER_MIN) if travel_min is not None else lead_default
            leave_at = start_dt - datetime.timedelta(minutes=lead)
            if now_dt < leave_at:
                continue  # not time to leave yet
            title = ev.get("title") or "an event"
            key = "depart:%s:%s" % (title, start_dt.strftime("%Y%m%d%H%M"))
            if _RECUR_ALERTED.get(key) == today:
                continue
            mins_to = max(0, int((start_dt - now_dt).total_seconds() // 60))
            await hass.async_add_executor_job(
                _log_decision,
                "anticipation_departure",
                {"event": title, "location": loc or None, "minutes_until": mins_to},
                {"predicted": "departure imminent — should leave soon"},
                "announce departure heads-up",
                "recurring calendar event + estimated travel time",
            )
            _RECUR_ALERTED[key] = today
            lang = _lang(hass)
            ev_title = ev.get("title") or _ai.an_event(lang)
            dmsg = (_ai.message("departure_at", lang, event=ev_title,
                                location=loc, minutes=mins_to) if loc
                    else _ai.message("departure", lang, event=ev_title,
                                     minutes=mins_to))
            out.append({
                "type": "anticipation_departure", "urgency": "low",
                "message": dmsg,
                "pattern_key": key, "offer": False,
            })
            break  # one departure alert per tick — the nearest event
    except Exception as exc:
        _LOGGER.debug("predict_departure error: %s", exc)
    return out


# ── Routine commute ETA (v9.307.0) ──────────────────────────────────────
COMMUTE_WINDOW_MIN = 90     # start the commute ETA this many minutes before the usual return
COMMUTE_MIN_KM = 0.5        # don't bother once essentially home already


async def async_predict_commute(hass, now: float = None) -> list:
    """Routine commute ETA ("leaving work, going home"): for a resident who is
    OUT with a learned usual-return routine, as that time approaches, estimate
    the drive HOME from their live GPS and say how long it is and when to set
    off to be back by the usual time.

    Destination is home — a ``lat,lon`` literal — so NO geocoder is needed; the
    routing goes through the same open-source pipeline as the calendar path
    (travel.py), honouring the self-hosted OSRM/Nominatim URLs and the
    local-only switch. Without live traffic these are free-flow estimates.
    Opt-in (``commute_travel_enabled``, default off). One alert per person per
    day; fires only before the usual arrival (the "not back yet" alert covers
    after). Stays SILENT when routing is unavailable rather than inventing a
    time. Async (does network); never raises.
    """
    now = now or time.time()
    out = []
    try:
        from . import jarvis_config
        if not bool(jarvis_config.get("commute_travel_enabled", False)):
            return out
        home = _home_coords(hass)
        if not home:
            return out
        home_str = "%f,%f" % (home[0], home[1])
        osrm_url = str(jarvis_config.get("departure_osrm_url", "") or "").strip() or None
        nominatim_url = str(jarvis_config.get("departure_nominatim_url", "") or "").strip() or None
        local_only = bool(jarvis_config.get("departure_local_only", False))
        today = _local_day(now)
        now_secs = _secs_since_midnight(now)
        from . import travel
        for eid, entry in list(_MODEL.items()):
            if eid.split(".", 1)[0] not in PRESENCE_DOMAINS:
                continue
            ret = _routine_of_pts(list(entry.return_first))
            if not ret:
                continue                       # no learned "usually home by" routine
            st = hass.states.get(eid)
            if st is None or st.state in _DEAD_STATES:
                continue
            if not _is_away(st.state):
                continue                       # already home / not out → no commute ETA
            if entry.pres_return_day == today:
                continue                       # already back today
            m, _sd = ret
            if not (m - COMMUTE_WINDOW_MIN * 60 <= now_secs <= m):
                continue                       # outside the pre-arrival window
            key = "commute:" + eid
            if _RECUR_ALERTED.get(key) == today:
                continue
            origin = _entity_coords(st)
            if not origin:
                continue                       # need live GPS for "from where you are"
            dist = distance_home_km(hass, st)
            if dist is not None and dist < COMMUTE_MIN_KM:
                continue                       # essentially home already
            travel_min = await travel.travel_minutes(
                hass, origin, home_str, osrm_url, nominatim_url, local_only)
            if travel_min is None:
                continue                       # no local routing → stay silent
            name = st.attributes.get("friendly_name", eid)
            mins = max(1, int(round(travel_min)))
            usual = _hhmm(m)
            leave_by = _hhmm(max(0.0, m - travel_min * 60))
            await hass.async_add_executor_job(
                _log_decision,
                "anticipation_commute",
                {"person": name, "entity_id": eid, "minutes_home": mins,
                 "usual_home_by": usual, "leave_by": leave_by},
                {"predicted": "estimated drive home from the current location"},
                "announce commute ETA",
                "recurring arrival routine + estimated drive time",
            )
            _RECUR_ALERTED[key] = today
            out.append({
                "type": "anticipation_commute", "urgency": "low",
                "message": _ai.message("commute_home", _lang(hass), name=name,
                                       minutes=mins, usual=usual, leave_by=leave_by),
                "pattern_key": key, "offer": False,
            })
    except Exception as exc:
        _LOGGER.debug("predict_commute error: %s", exc)
    return out


# ── Routine-start anticipation (v6.85.0) ──────────────────────────
ROUTINE_START_CONF_MIN = 0.65   # only surface reasonably-confident routines
ROUTINE_START_TOL_MIN = 30      # fire within this many minutes past the usual time


def predict_routine_start(hass, now: float = None) -> list:
    """Legacy sync API for routine-start anticipation."""
    out, pending = _predict_routine_start_loop(hass, now)
    for key, today, args in pending:
        _log_decision(*args)
        _RECUR_ALERTED[key] = today
    return out


async def async_predict_routine_start(hass, now: float = None) -> list:
    """Loop-owned predictor with decision-record writes on the executor."""
    from . import person_patterns
    from . import jarvis_config
    routines = await hass.async_add_executor_job(person_patterns.read)
    alerts_enabled = await hass.async_add_executor_job(
        jarvis_config.get, "routine_alerts_enabled", True
    )
    out, pending = _predict_routine_start_loop(
        hass, now, routines, bool(alerts_enabled)
    )
    for key, today, args in pending:
        await hass.async_add_executor_job(_log_decision, *args)
        _RECUR_ALERTED[key] = today
    return out


# #560: several stored rows can describe ONE routine — person_patterns inserts a
# fresh row every 6h because the rolling "on N of M days" / "(N times)" figure is
# baked into the description, which is its dedup key. They collapse to a single
# alert only if keyed on (person, state, hour): the state is the stable identity.
# Structured rows carry it directly; legacy routine_other rows (which predate the
# structured state/entity fields and so render the English description verbatim)
# only hold it inside that description, so recover it from there.
_ROUTINE_STAT_RE = re.compile(r"\s*(?:on \d+ of \d+ days|\(\s*\d+ times[^)]*\))",
                              re.IGNORECASE)
_ROUTINE_STATE_RE = re.compile(r"\bturns (\w+) around\b|\bchanges to '([^']+)'")


def _routine_identity(person, data, desc, hour):
    """A routine's stable identity for per-cycle dedup: (person, state, hour).
    ``state`` comes from the structured field, else is recovered from ``desc``,
    else falls back to the description with its volatile count stripped — so the
    many stat-only variants of one routine share an identity and emit once."""
    state = str((data or {}).get("state") or "").strip()
    if not state and desc:
        m = _ROUTINE_STATE_RE.search(desc)
        if m:
            state = (m.group(1) or m.group(2) or "").strip()
    ident = state or _ROUTINE_STAT_RE.sub("", desc or "").strip()
    return (person, ident, int(hour))


def _predict_routine_start_loop(
    hass, now: float = None, routines: list | None = None,
    alerts_enabled: bool | None = None,
) -> tuple[list, list]:
    import json as _json
    now = now or time.time()
    out = []
    pending = []
    try:
        from . import jarvis_config
        if alerts_enabled is None:
            alerts_enabled = bool(jarvis_config.get("routine_alerts_enabled", True))
        if not alerts_enabled:
            return out, pending
        if routines is None:
            from . import person_patterns
            routines = person_patterns.read()
        if not routines:
            return out, pending
        try:
            from . import identity
            home = {identity.normalize(n) for n in identity._home_people(hass)}
        except Exception:
            home = set()
        today = _local_day(now)
        now_dt = datetime.datetime.fromtimestamp(now)
        now_min = now_dt.hour * 60 + now_dt.minute
        # #560: prefer structured rows (device state / command) so the alert that
        # survives dedup is the localized one, not an English routine_other.
        def _struct_rank(_r):
            try:
                _d = _json.loads(_r.get("data") or "{}")
            except Exception:
                return 2
            if _d.get("entity") and _d.get("state"):
                return 0
            return 1 if _d.get("command") else 2
        try:
            routines = sorted(routines, key=_struct_rank)
        except Exception:
            pass
        _emitted = set()   # (person, state|desc, hour) already alerted THIS cycle
        for r in routines:
            person = r.get("person")
            if not person or person not in home:
                continue
            if float(r.get("confidence") or 0.0) < ROUTINE_START_CONF_MIN:
                continue
            try:
                data = _json.loads(r.get("data") or "{}")
            except Exception:
                data = {}
            hour = data.get("hour")
            if hour is None:
                continue
            delta = now_min - int(hour) * 60
            if not (0 <= delta <= ROUTINE_START_TOL_MIN):
                continue
            desc = str(r.get("description") or "").strip()
            if not desc:
                continue
            # #560: a stored event.*/update.* routine (learned before the noise
            # filter, or still in an old DB) must never produce a routine push.
            _ent = str(data.get("entity") or "").strip()
            if _ent and _ent.split(".", 1)[0] in ("event", "update"):
                continue
            # #560: person_patterns holds several rows for one routine (each
            # re-analysis stores a new row because the rolling "N of M days" stat
            # sits in the description, its dedup key). Collapse them to ONE alert
            # per (person, state, hour) per cycle, keyed on the routine's stable
            # identity rather than its volatile text, so legacy routine_other rows
            # that differ only by that stat no longer each fire.
            canon = _routine_identity(person, data, desc, hour)
            if canon in _emitted:
                continue
            _emitted.add(canon)
            key = "routine:%s:%s" % (person, r.get("id") or desc)
            if _RECUR_ALERTED.get(key) == today:
                continue
            pending.append((key, today, (
                "anticipation_routine",
                {"person": person, "routine": desc},
                {"predicted": "routine usually starts around now"},
                "prompt routine start",
                "learned per-person routine",
            )))
            lang = _lang(hass)
            cmd = str(data.get("command") or "").strip()
            dev_state = str(data.get("state") or "").strip()
            dev_entity = str(data.get("entity") or "").strip()
            if cmd:
                # A learned spoken command — passed through verbatim (a person's
                # own words are never translated).
                rmsg = _ai.message("routine_command", lang, command=cmd)
            elif dev_state and dev_entity:
                st = hass.states.get(dev_entity) if hass else None
                nm = (st.attributes.get("friendly_name") if st else None) or dev_entity
                rmsg = _ai.message("routine_device", lang, name=nm,
                                   state=_ai.state_word(dev_state, lang))
            else:
                # No structured parts (an older stored routine): localize the
                # lead-in and show the stored description as-is.
                rmsg = _ai.message("routine_other", lang, routine=desc)
            out.append({
                "type": "anticipation_routine", "urgency": "low",
                "message": rmsg,
                "pattern_key": key, "offer": False,
            })
    except Exception as exc:
        _LOGGER.debug("predict_routine_start error: %s", exc)
    return out, pending


def _predict_routine_start_sync(hass, now: float = None) -> list:
    """Compatibility alias for callers that used the pre-refactor helper."""
    out, pending = _predict_routine_start_loop(hass, now)
    for key, today, args in pending:
        _log_decision(*args)
        _RECUR_ALERTED[key] = today
    return out


def predict_presence(hass, now: float = None) -> list:
    """Legacy sync API for presence-routine overdue checks."""
    out, pending = _predict_presence_loop(hass, now)
    for key, today, args in pending:
        _log_decision(*args)
        _RECUR_ALERTED[key] = today
    return out


async def async_predict_presence(hass, now: float = None) -> list:
    """Loop-owned predictor with decision-record writes on the executor."""
    out, pending = _predict_presence_loop(hass, now)
    for key, today, args in pending:
        await hass.async_add_executor_job(_log_decision, *args)
        _RECUR_ALERTED[key] = today
    return out


def _predict_presence_loop(hass, now: float = None) -> tuple[list, list]:
    now = now or time.time()
    out = []
    pending = []
    today = _local_day(now)
    now_secs = _secs_since_midnight(now)
    try:
        for eid, entry in list(_MODEL.items()):
            if eid.split(".", 1)[0] not in PRESENCE_DOMAINS:
                continue
            st = hass.states.get(eid)
            if st is None or st.state in _DEAD_STATES:
                continue
            cur = st.state
            name = st.attributes.get("friendly_name", eid)

            dep = _routine_of_pts(list(entry.depart_first))
            if dep and _is_home(cur) and entry.pres_depart_day != today:
                m, sd = dep
                tol = min(max(2 * sd, RECUR_TOL_MIN), RECUR_TOL_MAX)
                key = "dep:" + eid
                if now_secs > m + tol and _RECUR_ALERTED.get(key) != today:
                    pending.append((key, today, (
                        "anticipation_presence",
                        {"person": name, "entity_id": eid, "usual_out_by": _hhmm(m)},
                        {"predicted": "still home past the usual departure time"},
                        "flag still-home",
                        "recurring departure pattern",
                    )))
                    out.append({
                        "type": "anticipation_presence", "urgency": "low",
                        "message": _ai.message("still_home", _lang(hass),
                                               name=name, time=_hhmm(m)),
                        "pattern_key": f"presence_depart:{eid}", "offer": False,
                    })

            ret = _routine_of_pts(list(entry.return_first))
            if ret and _is_away(cur) and entry.pres_depart_day == today \
                    and entry.pres_return_day != today:
                m, sd = ret
                tol = min(max(2 * sd, RECUR_TOL_MIN), RECUR_TOL_MAX)
                key = "arr:" + eid
                if now_secs > m + tol and _RECUR_ALERTED.get(key) != today:
                    pending.append((key, today, (
                        "anticipation_presence",
                        {"person": name, "entity_id": eid, "usual_home_by": _hhmm(m)},
                        {"predicted": "not home yet, past the usual arrival time"},
                        "flag not-back",
                        "recurring arrival pattern",
                    )))
                    out.append({
                        "type": "anticipation_presence", "urgency": "low",
                        "message": _ai.message("not_back", _lang(hass),
                                               name=name, time=_hhmm(m)),
                        "pattern_key": f"presence_arrive:{eid}", "offer": False,
                    })
    except Exception as exc:
        _LOGGER.debug("predict_presence error: %s", exc)
    return out, pending


def _predict_presence_sync(hass, now: float = None) -> list:
    """Compatibility alias for callers that used the pre-refactor helper."""
    out, pending = _predict_presence_loop(hass, now)
    for key, today, args in pending:
        _log_decision(*args)
        _RECUR_ALERTED[key] = today
    return out


def presence_status(hass) -> list:
    """
    Current whereabouts of each tracked person — zone, tracker type, and distance
    from home for location-aware trackers. Prefers person.* entities (they
    aggregate trackers); falls back to device_tracker.*. For panel / context.
    """
    out = []
    try:
        ents = []
        try:
            ents = list(hass.states.async_all("person"))
        except Exception:
            ents = []
        if not ents:
            try:
                ents = list(hass.states.async_all("device_tracker"))
            except Exception:
                ents = []
        for st in ents:
            if st.state in _DEAD_STATES:
                continue
            d = distance_home_km(hass, st)
            zone = "Home" if _is_home(st.state) else (
                "Away" if st.state == "not_home" else st.state)
            out.append({
                "entity_id": st.entity_id,
                "name": st.attributes.get("friendly_name", st.entity_id),
                "zone": zone,
                "gps": _is_gps(st),
                "distance_km": round(d, 1) if d is not None else None,
            })
    except Exception as exc:
        _LOGGER.debug("presence_status error: %s", exc)
    return out


def predict_proximity(hass, now: float = None) -> list:
    """
    Detect a location-aware (GPS) tracker heading home and flag it ONCE per trip
    when it crosses inside APPROACH_OUTER_KM while closing. Works entirely off
    the local network. State resets when the person reaches home. Returns action
    dicts for the gated announce path.

    Deduped per person (#265): a ``person`` entity and the ``device_tracker``s it
    owns (its "Track these devices" list) are all presence sources here, so
    without this the same arrival fires once per entity — e.g. ``brewston`` AND
    ``brewston_S26``. The approach alert is keyed by the owning PERSON, so
    whichever of a person's sources crosses the threshold first alerts and the
    rest are suppressed for that trip; no alert is lost even if the person entity
    itself lacks live GPS, and the message names the person, not the phone.
    """
    out = []
    try:
        # tracker entity_id -> owning person entity_id (from device_trackers attr).
        owner_of: dict = {}
        try:
            for p in hass.states.async_all("person"):
                for dev in (p.attributes.get("device_trackers") or []):
                    owner_of[dev] = p.entity_id
        except Exception:
            owner_of = {}

        def _person_key(entity_id: str) -> str:
            if entity_id.startswith("person."):
                return entity_id
            return owner_of.get(entity_id, entity_id)

        for st in _presence_entities(hass):
            eid = st.entity_id
            pkey = _person_key(eid)
            if _is_home(st.state):
                _LAST_DIST.pop(eid, None)
                _APPROACH_ALERTED.pop(pkey, None)
                continue
            ec = _entity_coords(st)
            if ec is None:
                continue  # no location → can't do proximity (network-only tracker)
            d = distance_home_km(hass, st)
            if d is None:
                continue
            prev = _LAST_DIST.get(eid)
            _LAST_DIST[eid] = d
            if prev is None:
                continue  # need a previous reading to know direction
            closing = d < (prev - APPROACH_MIN_CLOSE_KM)
            if closing and d <= APPROACH_OUTER_KM and not _APPROACH_ALERTED.get(pkey):
                _APPROACH_ALERTED[pkey] = True
                name = st.attributes.get("friendly_name", eid)
                # Prefer the owning person's name when a claimed tracker crossed.
                if pkey != eid:
                    pst = hass.states.get(pkey)
                    if pst is not None:
                        name = pst.attributes.get("friendly_name") or name
                lang = _lang(hass)
                out.append({
                    "type": "anticipation_arriving", "urgency": "low",
                    "message": _ai.message("arriving", lang, name=name,
                                           distance=_ai.number(d, lang, 1)),
                    "pattern_key": f"arriving:{pkey}", "offer": False,
                    # Push-eligible (issue #265): low urgency so it is normally
                    # spoken only; _emit_action pushes it to the phone when the
                    # household opts in (arrival_push_enabled), so you can be told
                    # someone's on the way home while you're out.
                    "push": True,
                })
    except Exception as exc:
        _LOGGER.debug("predict_proximity error: %s", exc)
    return out


# ── Persistence (patterns.db) ────────────────────────────────────────────────
def _entry_to_dict(e: _Entry) -> dict:
    return {
        "last_state": e.last_state, "last_changed": e.last_changed,
        "first_seen": e.first_seen, "transitions": list(e.transitions),
        "n": e.n, "mean": e.mean, "m2": e.m2, "hours": e.hours,
        "occ": {str(h): d for h, d in e.occ.items()},
        "daily_first": list(e.daily_first), "last_first_day": e.last_first_day,
        "depart_first": list(e.depart_first), "return_first": list(e.return_first),
        "pres_depart_day": e.pres_depart_day, "pres_return_day": e.pres_return_day,
    }


def _entry_from_dict(d: dict) -> _Entry:
    e = _Entry(float(d.get("first_seen", time.time())))
    e.last_state = d.get("last_state", "")
    e.last_changed = float(d.get("last_changed", e.first_seen))
    e.transitions = deque(d.get("transitions", []), maxlen=TRANSITION_WINDOW)
    e.n = int(d.get("n", 0)); e.mean = float(d.get("mean", 0.0)); e.m2 = float(d.get("m2", 0.0))
    h = d.get("hours") or [0] * 24
    e.hours = h if len(h) == 24 else [0] * 24
    e.occ = {int(k): {s: int(c) for s, c in v.items()} for k, v in (d.get("occ") or {}).items()}
    e.daily_first = deque([tuple(x) for x in (d.get("daily_first") or [])], maxlen=45)
    e.last_first_day = int(d.get("last_first_day", 0))
    e.depart_first = deque([tuple(x) for x in (d.get("depart_first") or [])], maxlen=45)
    e.return_first = deque([tuple(x) for x in (d.get("return_first") or [])], maxlen=45)
    e.pres_depart_day = int(d.get("pres_depart_day", 0))
    e.pres_return_day = int(d.get("pres_return_day", 0))
    return e


def save_to_db(db_path: str) -> int:
    """Persist the model to patterns.db. SYNC — call via executor."""
    import json
    import sqlite3
    from .sqlite_utils import ClosingConnection
    try:
        with sqlite3.connect(db_path, timeout=10, factory=ClosingConnection) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS cognition_model "
                "(entity_id TEXT PRIMARY KEY, data TEXT, updated REAL)"
            )
            rows = [(eid, json.dumps(_entry_to_dict(e)), time.time())
                    for eid, e in list(_MODEL.items())]
            conn.executemany(
                "INSERT OR REPLACE INTO cognition_model (entity_id, data, updated) "
                "VALUES (?, ?, ?)", rows,
            )
            conn.commit()
        return len(rows)
    except Exception as exc:
        _LOGGER.debug("cognition save_to_db failed: %s", exc)
        return 0


def load_from_db(db_path: str) -> int:
    """Load the model from patterns.db. SYNC — call via executor."""
    import json
    import sqlite3
    from .sqlite_utils import ClosingConnection
    n = 0
    try:
        with sqlite3.connect(db_path, timeout=10, factory=ClosingConnection) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS cognition_model "
                "(entity_id TEXT PRIMARY KEY, data TEXT, updated REAL)"
            )
            cur = conn.execute("SELECT entity_id, data FROM cognition_model")
            for eid, data in cur.fetchall():
                try:
                    _MODEL[eid] = _entry_from_dict(json.loads(data))
                    n += 1
                except Exception:
                    pass
        _LOGGER.info("cognition: loaded %d entity models from patterns.db", n)
    except Exception as exc:
        _LOGGER.debug("cognition load_from_db failed: %s", exc)
    return n
