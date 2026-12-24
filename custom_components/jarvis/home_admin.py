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

# ── WRITE tier (owner-gated, default OFF, confirmed, journalled) ──────────────
# The write tier changes the HA configuration itself. It ships behind its own
# default-off switch that only the owner enables; every change is confirmed and
# journalled, and the hard exclusions below hold EVEN WITH THE SWITCH ON.
_WRITE_OPS = ("create_area", "rename_area", "create_label", "create_floor",
              "rename_floor", "hide_entity", "unhide_entity")
# Reversible-by-design: all current write ops can be undone (rename back, delete
# the new area in the UI, unhide). None is flagged irreversible.
_IRREVERSIBLE_OPS: tuple = ()
_SAFETY_DOMAINS = ("lock", "alarm_control_panel")
_HAZARD_CLASSES = ("smoke", "carbon_monoxide", "gas", "moisture")
_SELF_HINTS = ("jarvis",)
_DELETE_HINTS = ("delete", "remove", "destroy", "purge", "wipe")
_CRED_HINTS = ("credential", "password", "token", "api_key", "apikey", "secret",
               "reauth", "reconfigure", "oauth")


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


def _opt(hass, key: str, default=None):
    try:
        from .const import DOMAIN
    except Exception:
        DOMAIN = "jarvis"
    try:
        data = (hass.data.get(DOMAIN) or {}) if hass is not None else {}
    except Exception:
        return default
    for _eid, bucket in (data.items() if isinstance(data, dict) else []):
        if isinstance(bucket, dict) and isinstance(bucket.get("runtime_config"), dict):
            rc = bucket["runtime_config"]
            if key in rc:
                return rc[key]
    return default


def _as_bool(v, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def write_enabled(hass) -> bool:
    """The write tier ships OFF; only the owner enables it (Settings → Governance).
    Learning never touches this switch."""
    return _as_bool(_opt(hass, "home_admin_write_enabled", False), False)


def is_safety_entity(entity_id: str, device_class: str = "") -> bool:
    """A lock, alarm panel, or a hazard sensor — never hidden or disabled by an
    admin write, even with the switch on."""
    eid = str(entity_id or "")
    domain = eid.split(".")[0] if "." in eid else ""
    if domain in _SAFETY_DOMAINS:
        return True
    return str(device_class or "").strip().lower() in _HAZARD_CLASSES


def is_self_target(target: str) -> bool:
    """JARVIS's own config entry, entities or governance switches — never
    self-modified by an admin write."""
    t = str(target or "").strip().lower()
    if not t:
        return False
    domain = t.split(".")[0] if "." in t else ""
    if domain in _SELF_HINTS:
        return True
    return any(h in t for h in _SELF_HINTS) and (
        "governance" in t or "enforce" in t or "jarvis" in t)


def validate_write(op: str, *, target: str = "", domain: str = "",
                   device_class: str = "") -> tuple:
    """The hard exclusions — enforced regardless of the switch. Returns
    (allowed: bool, reason). A disallowed op is refused with a plain reason."""
    o = str(op or "").strip().lower()
    if o not in _WRITE_OPS:
        if any(h in o for h in _DELETE_HINTS):
            return (False, "Deleting an entity, device or area isn't allowed — ever.")
        if any(h in o for h in _CRED_HINTS):
            return (False, "Changing an integration's credentials isn't allowed.")
        return (False, "That administrative change isn't one JARVIS will make.")
    if is_self_target(target):
        return (False, "JARVIS won't change its own configuration or a governance "
                       "switch.")
    if o in ("hide_entity",) and is_safety_entity(target, device_class):
        return (False, "That looks like a safety device (a lock, alarm panel or "
                       "hazard sensor); JARVIS won't hide or disable it.")
    return (True, "")


def op_is_reversible(op: str) -> bool:
    return str(op or "").strip().lower() not in _IRREVERSIBLE_OPS


def dry_run_summary(op: str, params: dict) -> str:
    """A one-line description of the pending change, for the spoken/shown
    confirmation before it runs."""
    o = str(op or "").strip().lower()
    p = params or {}
    name = p.get("name", "")
    new_name = p.get("new_name", "")
    target = p.get("target", "")
    rev = "reversible" if op_is_reversible(o) else "NOT reversible"
    if o == "create_area":
        return "Create a new area called '%s' (%s)." % (name, rev)
    if o == "rename_area":
        return "Rename the area '%s' to '%s' (%s)." % (target, new_name or name, rev)
    if o == "create_label":
        return "Create a new label '%s' (%s)." % (name, rev)
    if o == "create_floor":
        return "Create a new floor '%s' (%s)." % (name, rev)
    if o == "rename_floor":
        return "Rename the floor '%s' to '%s' (%s)." % (target, new_name or name, rev)
    if o == "hide_entity":
        return "Hide %s from the dashboards (%s)." % (target, rev)
    if o == "unhide_entity":
        return "Un-hide %s (%s)." % (target, rev)
    return "Apply '%s' (%s)." % (o, rev)


def confirm_details(op: str, params: dict, friendly: str = "") -> list:
    """What the user has to be told before their yes counts: every name the
    change touches. An entity may be called by its id or its friendly name."""
    o = str(op or "").strip().lower()
    p = params or {}
    if o in ("hide_entity", "unhide_entity"):
        return [(p.get("target", ""), friendly)]
    if o in ("rename_area", "rename_floor"):
        return [p.get("target", ""), p.get("new_name") or p.get("name", "")]
    return [p.get("name", "")]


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
        try:
            from homeassistant.components.trace.util import async_list_traces
        except ImportError:   # before HA moved it out of the package root
            from homeassistant.components.trace import async_list_traces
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
        traces = await async_list_traces(hass, domain, f"{domain}.{item_id}")
        if not traces:
            return {"kind": "trace", "target": target, "traces": [],
                    "note": "No recorded traces for that item yet."}
        # Newest last. HA lists runs that never triggered after the real ones.
        traces = sorted(traces, key=lambda t: str(
            (t.get("timestamp") or {}).get("start") or ""))
        recent = [trace_summary(t) for t in traces[-3:]]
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


def _resolve_area(area_reg, target: str):
    t = str(target or "").strip().lower()
    for a in area_reg.async_list_areas():
        if a.id == target or a.name.lower() == t or t in a.name.lower():
            return a
    return None


def _reg(hass, kind: str, registries):
    """Resolve a registry — from the injected ``registries`` seam (tests) or from
    Home Assistant. ``kind`` is area/label/floor/entity."""
    if registries and kind in registries:
        return registries[kind]
    if kind == "area":
        from homeassistant.helpers import area_registry as m
    elif kind == "label":
        from homeassistant.helpers import label_registry as m
    elif kind == "floor":
        from homeassistant.helpers import floor_registry as m
    else:
        from homeassistant.helpers import entity_registry as m
    return m.async_get(hass)


async def apply_write(hass, op: str, params: dict, *, registries=None) -> tuple:
    """Perform the registry mutation for an already-validated, confirmed write.
    The owner-gate, exclusions, confirmation and authority gate are applied by the
    caller; this only touches the registry. Returns (ok: bool, detail). Never
    raises. It creates/renames organisational objects and hides/unhides an entity;
    it deletes nothing and touches no device, credential or safety entity.

    ``registries`` is an injectable seam for tests: a dict mapping
    area/label/floor/entity → a registry object (else resolved from HA)."""
    o = str(op or "").strip().lower()
    p = params or {}
    name = str(p.get("name", "") or "").strip()
    new_name = str(p.get("new_name", "") or name).strip()
    target = str(p.get("target", "") or "").strip()
    try:
        if o in ("create_area", "rename_area"):
            reg = _reg(hass, "area", registries)
            if o == "create_area":
                if not name:
                    return (False, "A new area needs a name.")
                area = reg.async_create(name)
                return (True, "Created area '%s'." % getattr(area, "name", name))
            area = _resolve_area(reg, target)
            if not area:
                return (False, "I couldn't find an area called '%s'." % target)
            if not new_name:
                return (False, "Give the new name for the area.")
            reg.async_update(area.id, name=new_name)
            return (True, "Renamed the area to '%s'." % new_name)
        if o == "create_label":
            if not name:
                return (False, "A new label needs a name.")
            lab = _reg(hass, "label", registries).async_create(name=name)
            return (True, "Created label '%s'." % getattr(lab, "name", name))
        if o in ("create_floor", "rename_floor"):
            reg = _reg(hass, "floor", registries)
            if o == "create_floor":
                if not name:
                    return (False, "A new floor needs a name.")
                fl = reg.async_create(name=name)
                return (True, "Created floor '%s'." % getattr(fl, "name", name))
            flo = None
            for f in reg.async_list_floors():
                if f.floor_id == target or f.name.lower() == target.lower():
                    flo = f
                    break
            if not flo:
                return (False, "I couldn't find a floor called '%s'." % target)
            reg.async_update(flo.floor_id, name=new_name)
            return (True, "Renamed the floor to '%s'." % new_name)
        if o in ("hide_entity", "unhide_entity"):
            from homeassistant.helpers import entity_registry as er
            reg = er.async_get(hass)
            if not reg.async_get(target):
                return (False, "I couldn't find the entity '%s'." % target)
            if o == "hide_entity":
                hider = getattr(er, "RegistryEntryHider", None)
                reg.async_update_entity(
                    target, hidden_by=(hider.USER if hider else "user"))
                return (True, "Hid %s from the dashboards." % target)
            reg.async_update_entity(target, hidden_by=None)
            return (True, "Un-hid %s." % target)
    except Exception as err:
        _LOGGER.debug("home_admin.apply_write(%s) failed: %s", o, err)
        return (False, "That change couldn't be applied: %s" % err)
    return (False, "Unknown administrative operation '%s'." % o)
