"""
JARVIS home upkeep watch (MCU-GCR-002, M15 — household utilities; closes gap 6).

A read-only health scan of the *home* (distinct from system_diagnostics, which
watches JARVIS's own services): low batteries, devices that have been unavailable
too long, pending Home Assistant / add-on / device updates, and a stale last
backup. It only ever REPORTS — it never installs an update, never touches a
device. Surfaced two ways: a line in the briefing (a pull, so a finding appears
once per briefing, not on every state change — unlike the observer, which
deliberately excludes battery noise), and an ``upkeep_report`` agent tool for
"what needs attention around the house?".

Portable: no hardcoded entity ids. It reads device classes and domains
(``battery``, ``update.*``, ``timestamp`` backup sensors) so it works on any
install. On by default, with an ``upkeep_watch`` panel switch and tunable
thresholds. Never raises into callers.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

_LOGGER = logging.getLogger(__name__)

DEFAULT_BATTERY_THRESHOLD = 20      # percent
DEFAULT_UNAVAILABLE_HOURS = 24      # hours a device may be unavailable before noted
DEFAULT_BACKUP_MAX_DAYS = 7         # days since last successful backup
MAX_PER_CATEGORY = 20               # keep a report (and the briefing line) bounded

_UNAVAILABLE_STATES = {"unavailable"}
_BAD_NUMERIC = {"unavailable", "unknown", "none", "", None}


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


def _as_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def upkeep_watch_enabled(hass) -> bool:
    """On by default — a read-only health scan is benign."""
    v = _opt(hass, "upkeep_watch", None)
    if v in (None, ""):
        return True
    return _as_bool(v)


def _battery_threshold(hass) -> float:
    return _num(_opt(hass, "upkeep_battery_threshold", DEFAULT_BATTERY_THRESHOLD),
                DEFAULT_BATTERY_THRESHOLD)


def _unavailable_hours(hass) -> float:
    return _num(_opt(hass, "upkeep_unavailable_hours", DEFAULT_UNAVAILABLE_HOURS),
                DEFAULT_UNAVAILABLE_HOURS)


def _backup_max_days(hass) -> float:
    return _num(_opt(hass, "upkeep_backup_max_days", DEFAULT_BACKUP_MAX_DAYS),
                DEFAULT_BACKUP_MAX_DAYS)


# ── helpers ──────────────────────────────────────────────────────────────────

def _friendly(state) -> str:
    return (state.attributes.get("friendly_name")
            or state.entity_id)


def _utcnow() -> datetime:
    try:
        from homeassistant.util import dt as dt_util
        return dt_util.utcnow()
    except Exception:
        return datetime.now(timezone.utc)


def _as_aware(dt: datetime) -> Optional[datetime]:
    if not isinstance(dt, datetime):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _age_hours(when, now: Optional[datetime] = None) -> Optional[float]:
    """Hours between `when` (datetime or ISO string) and now, or None."""
    now = now or _utcnow()
    if isinstance(when, str):
        try:
            when = datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            return None
    when = _as_aware(when)
    if when is None:
        return None
    return (now - when).total_seconds() / 3600.0


# ── scans (each returns list[str], newest/worst-ish first; never raises) ──────

def low_batteries(hass, threshold: Optional[float] = None) -> list[str]:
    thr = threshold if threshold is not None else _battery_threshold(hass)
    out: list[tuple[float, str]] = []
    try:
        # Numeric battery level sensors.
        for st in hass.states.async_all("sensor"):
            if st.attributes.get("device_class") != "battery":
                continue
            if st.state in _BAD_NUMERIC:
                continue
            lvl = _num(st.state)
            if lvl is None or lvl >= thr:
                continue
            out.append((lvl, f"{_friendly(st)} at {lvl:.0f}%"))
        # Binary low-battery sensors (device_class battery, state "on" = low).
        for st in hass.states.async_all("binary_sensor"):
            if st.attributes.get("device_class") != "battery":
                continue
            if str(st.state).lower() == "on":
                out.append((0.0, f"{_friendly(st)} battery low"))
    except Exception as exc:
        _LOGGER.debug("JARVIS upkeep: battery scan error: %s", exc)
    out.sort(key=lambda p: p[0])      # lowest charge first
    return [s for _, s in out[:MAX_PER_CATEGORY]]


def unavailable_devices(hass, min_hours: Optional[float] = None,
                        now: Optional[datetime] = None) -> list[str]:
    hrs = min_hours if min_hours is not None else _unavailable_hours(hass)
    out: list[tuple[float, str]] = []
    try:
        for st in hass.states.async_all():
            if str(st.state).lower() not in _UNAVAILABLE_STATES:
                continue
            age = _age_hours(getattr(st, "last_changed", None), now)
            if age is None or age < hrs:
                continue
            if age >= 48:
                dur = f"{age / 24:.0f} days"
            else:
                dur = f"{age:.0f} hours"
            out.append((age, f"{_friendly(st)} (unavailable {dur})"))
    except Exception as exc:
        _LOGGER.debug("JARVIS upkeep: unavailable scan error: %s", exc)
    out.sort(key=lambda p: -p[0])     # longest unavailable first
    return [s for _, s in out[:MAX_PER_CATEGORY]]


def pending_updates(hass) -> list[str]:
    out: list[str] = []
    try:
        for st in hass.states.async_all("update"):
            if str(st.state).lower() != "on":
                continue
            latest = st.attributes.get("latest_version")
            installed = st.attributes.get("installed_version")
            name = _friendly(st)
            if latest and installed:
                out.append(f"{name}: {installed} → {latest}")
            elif latest:
                out.append(f"{name}: update to {latest}")
            else:
                out.append(f"{name}: update available")
    except Exception as exc:
        _LOGGER.debug("JARVIS upkeep: update scan error: %s", exc)
    return out[:MAX_PER_CATEGORY]


def stale_backups(hass, max_days: Optional[float] = None,
                  now: Optional[datetime] = None) -> list[str]:
    """Report a backup timestamp sensor whose last success is older than
    max_days. Portable: finds timestamp sensors whose id/name mentions backup."""
    days = max_days if max_days is not None else _backup_max_days(hass)
    out: list[str] = []
    try:
        for st in hass.states.async_all("sensor"):
            name = (st.entity_id + " " + str(st.attributes.get("friendly_name", ""))).lower()
            if "backup" not in name:
                continue
            if st.attributes.get("device_class") != "timestamp":
                continue
            if st.state in _BAD_NUMERIC:
                continue
            age = _age_hours(st.state, now)
            if age is None or age < days * 24:
                continue
            out.append(f"{_friendly(st)}: {age / 24:.0f} days ago")
    except Exception as exc:
        _LOGGER.debug("JARVIS upkeep: backup scan error: %s", exc)
    return out[:MAX_PER_CATEGORY]


# ── report ────────────────────────────────────────────────────────────────────

def report(hass) -> dict:
    """The full upkeep report (read-only). Always a dict; empty lists when
    nothing needs attention."""
    if not upkeep_watch_enabled(hass):
        return {"enabled": False, "batteries": [], "unavailable": [],
                "updates": [], "backups": [], "total": 0}
    batteries = low_batteries(hass)
    unavailable = unavailable_devices(hass)
    updates = pending_updates(hass)
    backups = stale_backups(hass)
    total = len(batteries) + len(unavailable) + len(updates) + len(backups)
    return {
        "enabled": True,
        "batteries": batteries,
        "unavailable": unavailable,
        "updates": updates,
        "backups": backups,
        "total": total,
        # Reports only — JARVIS never installs an update or touches a device here.
        "note": "read-only; nothing was changed or installed",
    }


def _summarize(category: str, items: list[str], limit: int = 3) -> Optional[str]:
    if not items:
        return None
    shown = items[:limit]
    extra = len(items) - len(shown)
    tail = f", and {extra} more" if extra > 0 else ""
    return f"{category}: {'; '.join(shown)}{tail}"


def briefing_line(hass) -> Optional[str]:
    """A single spoken line for the briefing, or None when all is well."""
    rep = report(hass)
    if not rep.get("enabled") or not rep.get("total"):
        return None
    parts = []
    for cat, items in (("Low batteries", rep["batteries"]),
                       ("Offline", rep["unavailable"]),
                       ("Updates pending", rep["updates"]),
                       ("Backup", rep["backups"])):
        s = _summarize(cat, items)
        if s:
            parts.append(s)
    if not parts:
        return None
    return "Upkeep — " + ". ".join(parts) + "."


def spoken_report(hass, honorific: str = "sir") -> str:
    """A spoken answer for the upkeep_report tool / a direct question."""
    rep = report(hass)
    if not rep.get("enabled"):
        return "The upkeep watch is turned off."
    if not rep.get("total"):
        return f"Everything looks well kept, {honorific}. Nothing needs attention."
    line = briefing_line(hass) or ""
    return line.replace("Upkeep — ", "", 1) if line else "Nothing needs attention."
