"""M22 gap 20 — home administration by conversation: the READ tier.

HA's administrator tool set (2026.x) lets a conversation agent change the Home
Assistant configuration itself. That is the highest-blast-radius gap in the roadmap,
so it ships in two tiers:

  * READ (this module, always available): report areas/floors/labels and the
    installed integrations, and summarise an automation/script trace. Reads disclose
    nothing beyond what existing tools already do, so there is no new switch — but
    secrets are never surfaced (integration credentials are never read).
  * WRITE (a later slice): create/rename areas, floors and labels; move/rename/hide
    an entity or device; add a helper — behind an owner-only, default-off Governance
    switch, confirmed, journalled, through the authority-gated actuator seam, with
    hard exclusions (no delete, no credentials, no safety entities, no self-modify).

Everything here only READS the registries and config entries. It commands no device
and changes no configuration, so the agent tool is a non-actuator.

The shaping/summarising helpers are pure (no HA) so they can be unit-tested; the
registry/config/trace reads live in the async entry point.
"""
from __future__ import annotations

import logging
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Keys that must never be echoed if a config-entry data mapping is ever handled.
# The registry reads below never touch entry.data, but this is a belt-and-braces
# guard so a future caller can't leak a credential through this module.
_SECRET_HINTS = ("password", "token", "api_key", "apikey", "secret", "key",
                 "credential", "access_token", "refresh_token", "client_secret",
                 "pin", "cookie", "authorization", "auth")

_READ_KINDS = ("areas", "labels", "integrations", "trace")


# ── pure shaping helpers ──────────────────────────────────────────────────────

def is_secret_key(name: str) -> bool:
    low = str(name or "").strip().lower()
    return any(h in low for h in _SECRET_HINTS)


def redact(data) -> dict:
    """Strip credential-looking keys from a mapping (defensive — this module never
    reads entry.data, but a caller might pass something that holds secrets)."""
    if not isinstance(data, dict):
        return {}
    return {k: ("<hidden>" if is_secret_key(k) else v) for k, v in data.items()}


def area_line(name: str, *, floor: Optional[str] = None, labels=None,
              n_devices: int = 0, n_entities: int = 0) -> dict:
    out = {"name": name, "devices": int(n_devices), "entities": int(n_entities)}
    if floor:
        out["floor"] = floor
    labs = [str(x) for x in (labels or []) if x]
    if labs:
        out["labels"] = labs
    return out


def integration_line(domain: str, title: str = "", state: str = "",
                     source: str = "") -> dict:
    """A config-entry summary — domain, title, state, source ONLY. Never any of the
    entry's data (which can hold credentials)."""
    out = {"domain": str(domain or "")}
    if title:
        out["title"] = str(title)
    if state:
        out["state"] = str(state)
    if source:
        out["source"] = str(source)
    return out


def trace_summary(trace) -> dict:
    """Compact summary of one automation/script trace dict: when it ran, how it
    finished, and any error — not the whole step tree."""
    if not isinstance(trace, dict):
        return {}
    out = {}
    for k in ("run_id", "item_id", "state"):
        if trace.get(k) is not None:
            out[k] = trace.get(k)
    ts = trace.get("timestamp")
    if isinstance(ts, dict):
        out["started"] = ts.get("start")
        out["finished"] = ts.get("finish")
    err = trace.get("error")
    if err:
        out["error"] = str(err)
    script_exec = trace.get("script_execution")
    if script_exec:
        out["result"] = str(script_exec)
    return out


def normalize_kind(kind: str) -> Optional[str]:
    k = str(kind or "").strip().lower()
    if k in ("area", "areas", "floors", "floor"):
        return "areas"
    if k in ("label", "labels"):
        return "labels"
    if k in ("integration", "integrations", "config", "config_entries"):
        return "integrations"
    if k in ("trace", "traces"):
        return "trace"
    return k if k in _READ_KINDS else None


# ── HA read entry (lazy HA imports; never raises) ─────────────────────────────

def _registries(hass):
    from homeassistant.helpers import (
        area_registry as areg, entity_registry as er, device_registry as dr,
    )
    return areg.async_get(hass), er.async_get(hass), dr.async_get(hass)


def _report_areas(hass) -> dict:
    area_reg, ent_reg, dev_reg = _registries(hass)
    floor_name_by_id = {}
    try:
        from homeassistant.helpers import floor_registry as fr
        floor_reg = fr.async_get(hass)
        floor_name_by_id = {f.floor_id: f.name for f in floor_reg.async_list_floors()}
    except Exception:
        floor_name_by_id = {}
    label_name_by_id = {}
    try:
        from homeassistant.helpers import label_registry as lr
        label_reg = lr.async_get(hass)
        label_name_by_id = {l.label_id: l.name for l in label_reg.async_list_labels()}
    except Exception:
        label_name_by_id = {}

    dev_count: dict = {}
    for dev in dev_reg.devices.values():
        if getattr(dev, "area_id", None):
            dev_count[dev.area_id] = dev_count.get(dev.area_id, 0) + 1
    ent_count: dict = {}
    for ent in ent_reg.entities.values():
        aid = ent.area_id
        if not aid and ent.device_id:
            dev = dev_reg.async_get(ent.device_id)
            aid = getattr(dev, "area_id", None) if dev else None
        if aid:
            ent_count[aid] = ent_count.get(aid, 0) + 1

    areas = []
    for area in area_reg.async_list_areas():
        floor = floor_name_by_id.get(getattr(area, "floor_id", None))
        labs = [label_name_by_id.get(x, x) for x in (getattr(area, "labels", None) or [])]
        areas.append(area_line(area.name, floor=floor, labels=labs,
                               n_devices=dev_count.get(area.id, 0),
                               n_entities=ent_count.get(area.id, 0)))
    areas.sort(key=lambda a: (a.get("floor", ""), a["name"]))
    return {"kind": "areas", "count": len(areas), "areas": areas}


def _report_labels(hass) -> dict:
    try:
        from homeassistant.helpers import label_registry as lr
        label_reg = lr.async_get(hass)
        labels = [{"name": l.name, "color": getattr(l, "color", None)}
                  for l in label_reg.async_list_labels()]
        return {"kind": "labels", "count": len(labels), "labels": labels}
    except Exception:
        return {"kind": "labels", "count": 0, "labels": [],
                "note": "This Home Assistant has no label registry."}


def _report_integrations(hass) -> dict:
    entries = []
    try:
        for e in hass.config_entries.async_entries():
            state = getattr(getattr(e, "state", None), "value", None) or str(
                getattr(e, "state", "") or "")
            entries.append(integration_line(
                getattr(e, "domain", ""), getattr(e, "title", ""),
                state, getattr(e, "source", "")))
    except Exception as err:
        return {"kind": "integrations", "count": 0, "integrations": [],
                "note": "Couldn't read config entries: %s" % err}
    entries.sort(key=lambda x: (x.get("domain", ""), x.get("title", "")))
    return {"kind": "integrations", "count": len(entries), "integrations": entries}


async def _report_trace(hass, target: str) -> dict:
    if not target:
        return {"kind": "trace", "error": "Name the automation or script to trace."}
    try:
        from homeassistant.components.trace import async_get_traces
        domain = target.split(".")[0] if "." in target else "automation"
        item_id = target.split(".", 1)[1] if "." in target else target
        # resolve a script/automation entity to its unique item id when possible
        try:
            from homeassistant.helpers import entity_registry as er
            ent = er.async_get(hass).async_get(target)
            if ent and ent.unique_id:
                item_id = ent.unique_id
        except Exception:
            pass
        traces = await async_get_traces(hass, domain, item_id)
        if not traces:
            return {"kind": "trace", "target": target, "traces": [],
                    "note": "No recorded traces for that item yet."}
        recent = [trace_summary(t.as_short_dict() if hasattr(t, "as_short_dict") else t)
                  for t in list(traces)[-3:]]
        return {"kind": "trace", "target": target, "count": len(recent),
                "traces": recent}
    except Exception as err:
        return {"kind": "trace", "target": target,
                "note": "Couldn't read traces here: %s" % err}


async def report(hass, kind: str, target: Optional[str] = None) -> dict:
    """Read-only administration report. Never raises; never surfaces a secret."""
    k = normalize_kind(kind)
    if k is None:
        return {"error": "unknown_kind",
                "message": "I can report areas, labels, integrations, or a trace."}
    try:
        if k == "areas":
            return _report_areas(hass)
        if k == "labels":
            return _report_labels(hass)
        if k == "integrations":
            return _report_integrations(hass)
        if k == "trace":
            return await _report_trace(hass, target or "")
    except Exception as err:  # pragma: no cover - defensive
        _LOGGER.debug("home_admin.report(%s) failed: %s", k, err)
        return {"error": "read_failed", "message": str(err)}
    return {"error": "unknown_kind"}
