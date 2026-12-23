"""
JARVIS network awareness (MCU-GCR-002, M18 — new perception inputs; closes gap 11).

JARVIS's own ``sentinel.py`` watches *entities*, not the network. Many owners run
a separate network monitor — a Sentinel add-on over AdGuard DNS logs, a router
integration, a Pi-hole, an IDS — that already surfaces findings (a new device
joined, an unusual destination, a blocked/isolated host) as Home Assistant
entities. This module lets JARVIS *read* those findings into its briefing and a
``network_status`` tool.

Design rules this module holds to:

* **JARVIS reports; the monitor acts.** This is read-only. JARVIS never blocks,
  isolates or changes anything on the network — it only tells the owner what its
  monitor found. There is no world-mutating service call here.
* **Portable, never hard-coded.** No vendor, add-on or entity id is baked in. The
  owner points JARVIS at the entities their monitor exposes (an explicit list
  and/or a name prefix). With nothing connected, the tool says so cleanly rather
  than pretending all is well.
* **Off by default.** A new perception surface stays dormant until the owner
  enables it and names a source.

Never raises into callers: every public function returns a plain value or dict
and logs on failure.
"""
from __future__ import annotations

import logging
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# States that mean a finding is *noteworthy* right now.
_ACTIVE_STATES = (
    "on", "true", "yes", "problem", "detected", "alert", "new", "blocked",
    "isolated", "unusual", "suspicious", "anomaly", "intrusion", "quarantined",
)
_INACTIVE_STATES = ("off", "false", "no", "clear", "ok", "normal", "none", "0", "")
_UNAVAILABLE = ("unavailable", "unknown")

# Attributes a finding entity may carry that name the subject of the finding.
_DETAIL_ATTRS = ("device", "device_name", "hostname", "mac", "ip", "destination",
                 "domain", "host", "client", "reason", "detail", "description")

# Findings already announced in a briefing, keyed by a stable per-finding id, so a
# given finding is surfaced once (acceptance: "a new device appears in the next
# briefing once"). Module-level; resets on restart, which is acceptable.
_BRIEFED: set = set()


def reset() -> None:
    """Clear the briefed-findings memory (tests / reload)."""
    _BRIEFED.clear()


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


def network_awareness_enabled(hass) -> bool:
    """Off by default — reading a network monitor's findings is an owner-chosen
    perception surface, and most need to point JARVIS at their own entities."""
    return _as_bool(_opt(hass, "network_awareness_enabled", False), False)


def finding_prefix(hass) -> str:
    """Name/entity substring used to auto-discover a monitor's finding entities.
    Default "sentinel"; the owner can change it to match their add-on."""
    return str(_opt(hass, "network_finding_prefix", "sentinel") or "sentinel").strip().lower()


# ── finding discovery ────────────────────────────────────────────────────────

def _excluded(hass, entity_id: str) -> bool:
    try:
        from .entity_filter import is_excluded
        return bool(is_excluded(hass, entity_id))
    except Exception:
        return False


def finding_entities(hass) -> list:
    """The entities that represent network findings: the owner's explicit list
    (`network_finding_entities`) plus any sensor/binary_sensor whose entity id or
    friendly name contains the finding prefix. De-duplicated. Never raises."""
    want_ids = set(_as_list(_opt(hass, "network_finding_entities", [])))
    prefix = finding_prefix(hass)
    out = []
    seen = set()

    def _add(st):
        if st is None or st.entity_id in seen or _excluded(hass, st.entity_id):
            return
        seen.add(st.entity_id)
        out.append(st)

    try:
        for eid in want_ids:
            _add(hass.states.get(eid))
        if prefix:
            for domain in ("binary_sensor", "sensor"):
                for st in hass.states.async_all(domain):
                    if st.entity_id in seen:
                        continue
                    name = str(st.attributes.get("friendly_name", st.entity_id)).lower()
                    if prefix in st.entity_id.lower() or prefix in name:
                        _add(st)
    except Exception as exc:
        _LOGGER.debug("JARVIS: network finding discovery failed: %s", exc)
    return out


def _to_number(value):
    try:
        f = float(value)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def classify(state: str) -> str:
    """"active" | "inactive" | "unavailable" for a finding entity's state."""
    s = str(state or "").strip().lower()
    if s in _UNAVAILABLE:
        return "unavailable"
    if s in _ACTIVE_STATES:
        return "active"
    n = _to_number(s)
    if n is not None:
        return "active" if n > 0 else "inactive"
    if s in _INACTIVE_STATES:
        return "inactive"
    # An unrecognised non-empty text state (e.g. a destination string) is a
    # finding worth surfacing, not silence.
    return "active"


def _detail(st) -> str:
    for attr in _DETAIL_ATTRS:
        v = st.attributes.get(attr)
        if v not in (None, "", []):
            return str(v)
    return ""


def findings(hass, *, active_only: bool = True) -> list:
    """Normalised findings from the configured/discovered monitor entities:
    ``[{entity_id, name, state, status, summary, key}]``. ``active_only`` keeps
    only the noteworthy ones (the briefing/report use that). Never raises."""
    out = []
    for st in finding_entities(hass):
        status = classify(st.state)
        if active_only and status != "active":
            continue
        name = str(st.attributes.get("friendly_name", st.entity_id))
        detail = _detail(st)
        summary = name
        if detail:
            summary = f"{name}: {detail}"
        elif classify(st.state) == "active" and str(st.state).strip().lower() not in _ACTIVE_STATES:
            summary = f"{name} ({st.state})"
        out.append({
            "entity_id": st.entity_id,
            "name": name,
            "state": str(st.state),
            "status": status,
            "summary": summary,
            "key": f"{st.entity_id}:{st.state}:{detail}",
        })
    return out


# ── report / tool / briefing ───────────────────────────────────────────────

def connected(hass) -> bool:
    """Whether any network-finding source is configured/present."""
    return bool(finding_entities(hass))


def report(hass) -> dict:
    """A JSON-safe status report for the `network_status` tool. Never raises."""
    try:
        if not network_awareness_enabled(hass):
            return {"enabled": False, "connected": False,
                    "note": "Network awareness is turned off."}
        if not connected(hass):
            return {"enabled": True, "connected": False, "findings": [], "total": 0,
                    "note": ("No network monitor is connected. Point JARVIS at your "
                             "monitor's entities in Settings to see its findings here.")}
        active = findings(hass, active_only=True)
        return {"enabled": True, "connected": True, "findings": active,
                "total": len(active),
                "note": ("Nothing unusual on the network right now."
                         if not active else
                         f"{len(active)} network finding(s) to review.")}
    except Exception as exc:
        _LOGGER.debug("JARVIS: network report failed: %s", exc)
        return {"enabled": True, "connected": False, "error": "network report failed"}


def spoken_report(hass) -> str:
    """A short spoken/text summary for a direct 'what's happening on the network?'"""
    r = report(hass)
    if not r.get("enabled"):
        return "Network awareness is off. You can turn it on in Settings."
    if not r.get("connected"):
        return r.get("note", "No network monitor is connected.")
    active = r.get("findings", [])
    if not active:
        return "Nothing unusual on the network right now."
    lines = "; ".join(f["summary"] for f in active[:6])
    return f"{len(active)} network finding(s): {lines}."


def briefing_line(hass) -> Optional[str]:
    """One briefing line naming findings not yet surfaced in a briefing, or None.
    Each finding is announced once (tracked in `_BRIEFED`). Never raises."""
    try:
        if not network_awareness_enabled(hass) or not connected(hass):
            return None
        fresh = [f for f in findings(hass, active_only=True)
                 if f["key"] not in _BRIEFED]
        if not fresh:
            return None
        for f in fresh:
            _BRIEFED.add(f["key"])
        if len(fresh) == 1:
            return f"On the network: {fresh[0]['summary']}."
        names = "; ".join(f["summary"] for f in fresh[:5])
        extra = "" if len(fresh) <= 5 else f" (+{len(fresh) - 5} more)"
        return f"On the network, {len(fresh)} new findings: {names}{extra}."
    except Exception as exc:
        _LOGGER.debug("JARVIS: network briefing line failed: %s", exc)
        return None
