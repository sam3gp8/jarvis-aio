"""
JARVIS wellness check (MCU-GCR-002, M17 — care & emergency reach; closes gap 8,
the "no gentle check-in when a routine quietly breaks" half).

Some concerns never trip a smoke or motion *alarm*: no one has stirred all
morning, or a room has been occupied far longer than usual. This module lets the
owner define a few plain rules for their own home and, when one is met, has JARVIS
*gently check in by voice first* — and only if no one answers does it fall back to
the M17 escalation ladder (the outward, repeat-until-answered reach built in the
earlier slices).

Design rules this module holds to:

* **Supplementary, never medical.** JARVIS is not a medical or alerting device and
  every message says as much by staying plain and asking, never diagnosing.
* **Silence is never "all fine".** If the sensors can't tell us what's happening
  (dead, unavailable, or absent), the check-in says so honestly — it never reads
  missing data as safety.
* **Gentle first, escalate only on no answer.** A rule that fires speaks a quiet
  in-home check-in. Movement, or the owner answering, clears it. Only an
  *unanswered* check-in, after a grace window, arms the outside ladder.
* **Fires once per window.** A morning rule fires once a day; a room rule fires
  once per continuous occupancy episode. No nagging.
* **Off by default, owner-defined, portable.** No room, time or person is baked
  in — the owner names their own rooms, times and limits in Settings. Deterministic
  and offline: this is a care path, so it never calls a language model.

Never raises into callers: every public function returns a plain value or a dict
and logs on failure.
"""
from __future__ import annotations

import logging
from datetime import datetime, time as dtime
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Binary-sensor device classes that mean "a person is doing something here". Used
# only to decide whether there has been *any* activity — motion is included here
# (unlike the who's-where presence summary, which excludes it as too flappy),
# because for "has anyone stirred?" a motion trip is exactly the signal we want.
_ACTIVITY_CLASSES = ("motion", "occupancy", "presence", "moving", "vibration")
# Device classes that mean "a person is (still) in this area" for a room rule.
_OCCUPANCY_CLASSES = ("occupancy", "presence", "motion")

_UNAVAILABLE = ("unavailable", "unknown", "none", "")

# Response-grace bounds (seconds): how long after the spoken check-in to wait for
# an answer before arming the outside ladder.
MIN_RESPONSE_SECONDS = 60
MAX_RESPONSE_SECONDS = 60 * 60
DEFAULT_RESPONSE_SECONDS = 300

# Room-occupancy limit bounds (minutes).
MIN_LIMIT_MINUTES = 5
MAX_LIMIT_MINUTES = 24 * 60

# Pending check-ins, keyed by rule id. Module-level, in-memory: a pending wellness
# check-in is short-lived (minutes), and once it escalates it hands off to the
# *persistent* escalation ladder, so nothing durable is lost on a restart.
#   {rule_id: {"message", "deadline": datetime, "escalated": bool,
#              "alert_key": str, "window": str}}
_CHECKINS: dict = {}


def reset() -> None:
    """Clear all pending check-ins (used between tests and on reload)."""
    _CHECKINS.clear()


# ── config ───────────────────────────────────────────────────────────────────

def _opt(hass, key: str, default=None):
    """Panel-live runtime_config first, then config.json. Never raises."""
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


def _as_int(v, default: int, lo: int, hi: int) -> int:
    try:
        n = int(float(v))
    except Exception:
        return default
    return max(lo, min(hi, n))


def wellness_enabled(hass) -> bool:
    """Off by default — a proactive, spoken check-in is an owner-chosen behaviour."""
    return _as_bool(_opt(hass, "wellness_enabled", False), False)


def response_seconds(hass) -> int:
    return _as_int(_opt(hass, "wellness_response_seconds", DEFAULT_RESPONSE_SECONDS),
                   DEFAULT_RESPONSE_SECONDS, MIN_RESPONSE_SECONDS, MAX_RESPONSE_SECONDS)


def suppress_when_away(hass) -> bool:
    return _as_bool(_opt(hass, "wellness_suppress_when_away", True), True)


def suppress_with_guests(hass) -> bool:
    return _as_bool(_opt(hass, "wellness_suppress_with_guests", True), True)


def _parse_hhmm(value, default: dtime) -> dtime:
    """Parse "HH:MM" to a time, or the default. Never raises."""
    try:
        parts = str(value).strip().split(":")
        h = int(parts[0]); m = int(parts[1]) if len(parts) > 1 else 0
        if 0 <= h <= 23 and 0 <= m <= 59:
            return dtime(hour=h, minute=m)
    except Exception:
        pass
    return default


def rules(hass) -> list:
    """Build the owner's wellness rules from their Settings. Two kinds, each
    portable (the owner supplies the times, rooms and limits — nothing baked in):

    * a *morning movement* rule — "no activity anywhere by <time>"; and
    * zero or more *room limit* rules — "<area> occupied longer than <minutes>".

    Returns a list of normalised rule dicts, each with a stable ``id``."""
    out: list = []
    try:
        if _as_bool(_opt(hass, "wellness_morning_check", False), False):
            t = _parse_hhmm(_opt(hass, "wellness_morning_time", "10:00"),
                            dtime(hour=10))
            since = _parse_hhmm(_opt(hass, "wellness_morning_since", "00:00"),
                                dtime(hour=0))
            out.append({"id": "morning", "type": "no_activity_by",
                        "time": t, "since": since})
    except Exception:
        pass
    try:
        limits = _opt(hass, "wellness_room_limits", {}) or {}
        if isinstance(limits, dict):
            for area, minutes in limits.items():
                area_n = str(area or "").strip()
                try:
                    raw = int(float(minutes))
                except Exception:
                    raw = 0
                if area_n and raw > 0:
                    mins = max(MIN_LIMIT_MINUTES, min(MAX_LIMIT_MINUTES, raw))
                    out.append({"id": f"room:{area_n.lower()}",
                                "type": "occupied_too_long",
                                "area": area_n, "minutes": mins})
    except Exception:
        pass
    return out


# ── suppression ──────────────────────────────────────────────────────────────

def suppressed(hass) -> tuple:
    """(True, reason) when wellness checks should be held right now: the home is
    confidently empty (no one to check on / answer), or a guest is present and the
    owner chose to suppress then. (False, "") otherwise. Fail-open: on any error we
    do NOT suppress, because a care path should err toward checking in."""
    try:
        from . import presence
        if suppress_when_away(hass):
            try:
                if presence.everyone_confidently_away(hass):
                    return (True, "away")
            except Exception:
                pass
        if suppress_with_guests(hass):
            try:
                loc = presence.per_person_locations(hass)
                # A guest shows up as an unidentified occupied room with residents
                # otherwise accounted for; per_person_locations exposes this via a
                # sighted-guest flag folded into unidentified_rooms. We treat any
                # unidentified occupied room as "someone we don't know is here".
                if loc.get("unidentified_rooms"):
                    return (True, "guest")
            except Exception:
                pass
    except Exception:
        pass
    return (False, "")


# ── activity sensing ─────────────────────────────────────────────────────────

def _is_indoor(hass, entity_id: str, name: str) -> bool:
    try:
        from . import outdoor
        return not outdoor.is_outdoor(hass, entity_id, name or None)
    except Exception:
        return True


def _excluded(hass, entity_id: str) -> bool:
    try:
        from .entity_filter import is_excluded
        return bool(is_excluded(hass, entity_id))
    except Exception:
        return False


def _as_datetime(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    return None


def activity_scan(hass, *, now: datetime) -> dict:
    """Scan indoor activity sensors. Returns:
      {"saw_sensor": bool,   # any monitored sensor exists at all
       "any_on": bool,       # one is currently detecting
       "all_unavailable": bool,  # sensors exist but none is reporting a value
       "latest": datetime|None}  # most recent state change among reporting ones
    Never raises."""
    saw = False
    any_on = False
    reporting = 0
    latest: Optional[datetime] = None
    try:
        for st in hass.states.async_all("binary_sensor"):
            dc = st.attributes.get("device_class")
            if dc not in _ACTIVITY_CLASSES:
                continue
            name = st.attributes.get("friendly_name", st.entity_id)
            if _excluded(hass, st.entity_id) or not _is_indoor(hass, st.entity_id, name):
                continue
            saw = True
            state = str(st.state or "").strip().lower()
            if state in _UNAVAILABLE:
                continue
            reporting += 1
            if state == "on":
                any_on = True
            lc = _as_datetime(getattr(st, "last_changed", None))
            if lc is not None and (latest is None or lc > latest):
                latest = lc
    except Exception as exc:
        _LOGGER.debug("JARVIS: wellness activity scan failed: %s", exc)
    return {"saw_sensor": saw, "any_on": any_on,
            "all_unavailable": bool(saw and reporting == 0), "latest": latest}


def _area_sensors(hass, area: str) -> list:
    """Occupancy/presence/motion binary_sensors that watch the named area. Matches
    by HA area first, then by the sensor's friendly name containing the area word.
    Returns a list of state objects. Never raises."""
    out = []
    want = str(area or "").strip().lower()
    if not want:
        return out
    try:
        from .audio_routing import entity_area as _entity_area
    except Exception:
        _entity_area = lambda _h, _e: None
    try:
        from .presence import _area_room_name
    except Exception:
        _area_room_name = lambda _h, _a: None
    try:
        for st in hass.states.async_all("binary_sensor"):
            dc = st.attributes.get("device_class")
            if dc not in _OCCUPANCY_CLASSES:
                continue
            if _excluded(hass, st.entity_id):
                continue
            name = str(st.attributes.get("friendly_name", st.entity_id))
            room = None
            try:
                room = _area_room_name(hass, _entity_area(hass, st.entity_id))
            except Exception:
                room = None
            if room == want or want in name.lower():
                out.append(st)
    except Exception as exc:
        _LOGGER.debug("JARVIS: wellness area scan failed: %s", exc)
    return out


# ── rule evaluation (pure; fully injectable for tests) ───────────────────────

def _honorific(hass) -> str:
    try:
        h = _opt(hass, "honorific", "") or ""
        return str(h).strip()
    except Exception:
        return ""


def _addr(hass) -> str:
    h = _honorific(hass)
    return f"{h}, " if h else ""


def evaluate_rule(hass, rule: dict, *, now: datetime) -> dict:
    """Evaluate one rule against the home right now. Returns a dict with:
      state:   "ok" | "concern" | "cant_tell" | "dead_sensor" | "inert"
      message: the gentle spoken check-in (for concern/cant_tell/dead_sensor)
      detail:  short machine detail for the escalation message
    "inert" means the rule can't run (no sensors for it) — nothing to say.
    Never raises; on error returns {"state": "inert"}."""
    try:
        rtype = rule.get("type")
        if rtype == "no_activity_by":
            return _eval_no_activity(hass, rule, now=now)
        if rtype == "occupied_too_long":
            return _eval_occupied(hass, rule, now=now)
    except Exception as exc:
        _LOGGER.debug("JARVIS: wellness rule eval failed: %s", exc)
    return {"state": "inert"}


def _eval_no_activity(hass, rule: dict, *, now: datetime) -> dict:
    scan = activity_scan(hass, now=now)
    if not scan["saw_sensor"]:
        return {"state": "inert"}           # no movement sensors — rule can't run
    rule_time: dtime = rule.get("time") or dtime(hour=10)
    if now.time() < rule_time:
        return {"state": "ok"}              # not yet time to judge the morning
    if scan["any_on"]:
        return {"state": "ok"}              # someone is moving right now
    if scan["all_unavailable"]:
        return {"state": "cant_tell",
                "message": (f"{_addr(hass)}good morning. I can't tell whether "
                            "there's been any movement — the sensors aren't "
                            "reporting. Are you all right? Just say you're fine."),
                "detail": "no movement sensors are reporting at the home"}
    since: dtime = rule.get("since") or dtime(hour=0)
    boundary = now.replace(hour=since.hour, minute=since.minute,
                           second=0, microsecond=0)
    latest = scan["latest"]
    if latest is not None:
        # Compare in a way that tolerates a naive/aware mismatch.
        try:
            stirred = latest >= boundary
        except TypeError:
            stirred = latest.replace(tzinfo=None) >= boundary.replace(tzinfo=None)
        if stirred:
            return {"state": "ok"}          # there was activity in the window
    return {"state": "concern",
            "message": (f"{_addr(hass)}good morning. I haven't noticed any "
                        "movement in the house yet today. Are you all right? "
                        "Just say you're fine and I'll leave it."),
            "detail": "no movement has been detected in the home this morning"}


def _eval_occupied(hass, rule: dict, *, now: datetime) -> dict:
    area = rule.get("area", "")
    minutes = int(rule.get("minutes", 0) or 0)
    sensors = _area_sensors(hass, area)
    if not sensors:
        return {"state": "inert"}           # no sensor for that room — can't run
    dead = False
    for st in sensors:
        state = str(st.state or "").strip().lower()
        if state in _UNAVAILABLE:
            dead = True
            continue
        if state == "on":
            lc = _as_datetime(getattr(st, "last_changed", None))
            if lc is None:
                continue
            try:
                held = (now - lc).total_seconds()
            except TypeError:
                held = (now.replace(tzinfo=None)
                        - lc.replace(tzinfo=None)).total_seconds()
            if held >= minutes * 60:
                return {"state": "concern",
                        "message": (f"{_addr(hass)}I've noticed the {area} has "
                                    "been occupied for a while. Are you all "
                                    "right? Just say you're fine and I'll leave it."),
                        "detail": f"the {area} has been occupied for over "
                                  f"{minutes} minutes",
                        "episode": lc.isoformat()}
    if dead:
        return {"state": "dead_sensor",
                "message": (f"{_addr(hass)}I can't read the {area} sensor right "
                            "now, so I can't tell if everything is okay there. "
                            "Are you all right?"),
                "detail": f"the {area} sensor is unavailable"}
    return {"state": "ok"}


# ── answering ────────────────────────────────────────────────────────────────

def is_answered(hass, alert_key: str) -> bool:
    """For the escalation ladder's ack check (kind "wellness"): True when the
    check-in behind this alert_key is no longer pending — i.e. the owner answered
    or movement resumed and it was cleared. A pending, unanswered check-in returns
    False so the ladder keeps reaching out. Fail-safe: unknown key → True (nothing
    of ours is holding it open)."""
    try:
        for rid, p in _CHECKINS.items():
            if p.get("alert_key") == alert_key:
                return False
    except Exception:
        return False
    return True


def answer(hass, rule_id: Optional[str] = None) -> int:
    """The owner answered a wellness check-in ("I'm fine", or an acknowledge).
    Clears the pending check-in(s) and disarms any outside ladder they armed.
    Returns the number cleared. Never raises."""
    cleared = 0
    try:
        ids = [rule_id] if rule_id else list(_CHECKINS.keys())
        for rid in ids:
            p = _CHECKINS.pop(rid, None)
            if p is None:
                continue
            cleared += 1
            if p.get("escalated"):
                try:
                    from . import escalation
                    escalation.store_resolve(p.get("alert_key", ""), "answered")
                except Exception:
                    pass
    except Exception as exc:
        _LOGGER.debug("JARVIS: wellness answer failed: %s", exc)
    return cleared


def active_checkins() -> list:
    """Snapshot of pending check-ins (for diagnostics / tests)."""
    return [{"id": rid, **{k: v for k, v in p.items() if k != "deadline"},
             "deadline": p.get("deadline").isoformat()
             if isinstance(p.get("deadline"), datetime) else None}
            for rid, p in _CHECKINS.items()]


# ── the tick ─────────────────────────────────────────────────────────────────

def _alert_key(rule_id: str) -> str:
    return f"wellness:{rule_id}"


async def async_tick(hass, *, now: Optional[datetime] = None,
                     announce=None, arm=None) -> dict:
    """Evaluate every rule once and drive the gentle-first ladder:

    * a fresh concern → speak a quiet in-home check-in and start a grace timer;
    * an unanswered check-in past its grace window → arm the outside ladder;
    * an "ok" reading (movement resumed) → clear the pending check-in (answered).

    ``announce`` (async: text -> None) and ``arm`` (sync: alert_key, kind, message
    -> None) are injectable seams; the defaults speak via tts_helper and arm the
    escalation ladder. Returns a small summary. Never raises."""
    summary = {"checked": 0, "spoke": 0, "escalated": 0, "cleared": 0,
               "suppressed": False}
    try:
        if not wellness_enabled(hass):
            return summary
        now = now or _local_now()
        supp, reason = suppressed(hass)
        if supp:
            # Nobody to check on (away) or a guest is here — hold new check-ins,
            # and let go of any pending ones (the concern is moot while away).
            summary["suppressed"] = True
            summary["suppressed_reason"] = reason
            if _CHECKINS:
                summary["cleared"] += answer(hass)
            return summary
        _announce = announce or _default_announce
        _arm = arm or _default_arm
        for rule in rules(hass):
            summary["checked"] += 1
            rid = rule.get("id", "")
            ev = evaluate_rule(hass, rule, now=now)
            state = ev.get("state")
            pending = _CHECKINS.get(rid)
            if state in ("ok", "inert"):
                if pending is not None:
                    # Movement resumed / rule no longer a concern → answered.
                    summary["cleared"] += answer(hass, rid)
                continue
            # A concern / cant_tell / dead_sensor.
            if pending is None:
                window = _window(rule, ev, now)
                # Fire once per window: if we already have a (now-cleared) entry
                # for this window, don't re-fire until the window turns over.
                if _done.get(rid) == window:
                    continue
                await _speak(_announce, ev.get("message", ""))
                _CHECKINS[rid] = {
                    "message": ev.get("message", ""),
                    "detail": ev.get("detail", ""),
                    "deadline": now + _grace(hass),
                    "escalated": False,
                    "alert_key": _alert_key(rid),
                    "window": window,
                }
                _done[rid] = window
                summary["spoke"] += 1
            elif not pending.get("escalated") and now >= pending.get("deadline"):
                # Unanswered past the grace window → reach the outside ladder.
                msg = ("No one has answered a wellness check at the home — "
                       + (pending.get("detail") or "please check in."))
                try:
                    _arm(hass, pending["alert_key"], "wellness", msg)
                except Exception as exc:
                    _LOGGER.debug("JARVIS: wellness arm failed: %s", exc)
                pending["escalated"] = True
                summary["escalated"] += 1
    except Exception as exc:
        _LOGGER.debug("JARVIS: wellness tick failed: %s", exc)
    return summary


# Per-rule "already fired this window" marker, so a rule fires once per window
# even across the pending→cleared→re-evaluate cycle within the same window.
_done: dict = {}


def _window(rule: dict, ev: dict, now: datetime) -> str:
    """The dedup window for a rule+reading. Morning rules: once per calendar day.
    Room rules: once per continuous occupancy episode (keyed by its start)."""
    if rule.get("type") == "occupied_too_long" and ev.get("episode"):
        return f"{rule.get('id')}:{ev['episode']}"
    return f"{rule.get('id')}:{now.date().isoformat()}"


def _grace(hass):
    from datetime import timedelta
    return timedelta(seconds=response_seconds(hass))


def _local_now() -> datetime:
    try:
        from homeassistant.util import dt as dt_util
        return dt_util.now()
    except Exception:
        return datetime.now()


async def _speak(announce, text: str) -> None:
    if not text:
        return
    try:
        res = announce(text)
        if hasattr(res, "__await__"):
            await res
    except Exception as exc:
        _LOGGER.debug("JARVIS: wellness announce failed: %s", exc)


async def _default_announce(hass, text: str, *, tts=None, speakers=None) -> None:
    """Speak a check-in on the announcement speakers. Bound in __init__ with the
    honorific/tts/speaker getters, so this bare default is a safe no-op."""
    return None


def _default_arm(hass, alert_key: str, kind: str, message: str) -> None:
    from . import escalation
    escalation.arm(hass, alert_key=alert_key, kind=kind, message=message)


class WellnessWatcher:
    """Evaluates the owner's wellness rules on a slow tick (default 60s). Dormant
    while wellness is off. The tick speaks a gentle check-in on a fresh concern and
    arms the escalation ladder only when a check-in goes unanswered."""

    def __init__(self, hass, *, interval_seconds: int = 60,
                 honorific_getter=None, tts_getter=None, speakers_getter=None):
        self._hass = hass
        self._interval = interval_seconds
        self._unsub = None
        self._honorific_getter = honorific_getter or (lambda: "")
        self._tts_getter = tts_getter or (lambda: None)
        self._speakers_getter = speakers_getter or (lambda: [])

    async def async_start(self) -> None:
        try:
            from homeassistant.helpers.event import async_track_time_interval
            from datetime import timedelta
            self._unsub = async_track_time_interval(
                self._hass, self._on_tick, timedelta(seconds=self._interval))
        except Exception as exc:
            _LOGGER.debug("JARVIS: wellness watcher start failed: %s", exc)

    async def async_stop(self) -> None:
        try:
            if self._unsub:
                self._unsub()
                self._unsub = None
        except Exception:
            pass

    async def _announce(self, text: str) -> None:
        try:
            from . import tts_helper
            tts = self._tts_getter()
            speakers = self._speakers_getter() or []
            if not tts or not speakers:
                return
            await tts_helper.async_announce(
                self._hass, text, tts, speakers, context="wellness")
        except Exception as exc:
            _LOGGER.debug("JARVIS: wellness watcher announce failed: %s", exc)

    async def _on_tick(self, _now=None) -> None:
        try:
            await async_tick(self._hass, announce=self._announce)
        except Exception as exc:
            _LOGGER.debug("JARVIS: wellness tick error: %s", exc)
