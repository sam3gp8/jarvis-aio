"""
JARVIS to-do lists (MCU-GCR-002, M15 — household utilities; closes gap 3, the
list half).

JARVIS reads and edits the owner's Home Assistant to-do lists (``todo.*``
entities) — "add milk to the shopping list", "what's on the shopping list",
"tick off milk". A list is DATA, like a calendar, not a home-state actuation:
every call goes to the native ``todo.*`` services the user's own lists already
expose, through the single ``_todo_call`` site (classified as a data read/write
in the actuator-bypass gate, not routed through the device seam).

Portable: JARVIS embeds no list backend and assumes no provider — it drives
whatever ``todo.*`` entities the install has (Local To-do, Shopping List,
Google/Microsoft Tasks, …). Works with the cloud down: the offline path
(local_engine) adds and reads items through the same functions here.

On by default, with a ``lists_enabled`` panel switch to turn it off. Never
raises into callers: every public coroutine returns a dict.
"""
from __future__ import annotations

import logging
from typing import Optional

_LOGGER = logging.getLogger(__name__)

MAX_ITEM_CHARS = 255
MAX_ITEMS_READ = 50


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


def lists_enabled(hass) -> bool:
    """On by default — reading/editing the owner's own to-do lists is a benign,
    always owner-initiated utility. The owner can turn it off in the panel."""
    v = _opt(hass, "lists_enabled", None)
    if v in (None, ""):
        return True
    return _as_bool(v)


# ── resolving a list entity ──────────────────────────────────────────────────

def _friendly(hass, entity_id: str) -> str:
    try:
        st = hass.states.get(entity_id)
        name = (getattr(st, "attributes", {}) or {}).get("friendly_name") if st else None
        return str(name or entity_id.split(".", 1)[-1]).strip()
    except Exception:
        return entity_id


def list_entities(hass) -> list[str]:
    """Every ``todo.*`` entity the install exposes. Never raises."""
    out: list[str] = []
    try:
        for st in hass.states.async_all():
            eid = getattr(st, "entity_id", "")
            if isinstance(eid, str) and eid.startswith("todo."):
                out.append(eid)
    except Exception:
        pass
    return sorted(out)


def _norm(s: str) -> str:
    return "".join(ch for ch in str(s or "").lower() if ch.isalnum() or ch == " ").strip()


def resolve_list(hass, name: Optional[str]) -> Optional[str]:
    """Map a spoken list name to a ``todo.*`` entity_id.

    * No name and exactly one list → that list.
    * An exact / substring match on the friendly name or the entity id's slug.
    * No match → None (even if lists exist), so the caller asks which one rather
      than guessing wrong.
    """
    ents = list_entities(hass)
    if not ents:
        return None
    want = _norm(name)
    if not want:
        return ents[0] if len(ents) == 1 else None
    # strip a trailing "list" the user often says ("shopping list")
    if want.endswith(" list"):
        want = want[:-5].strip()
    best = None
    for eid in ents:
        slug = _norm(eid.split(".", 1)[-1].replace("_", " "))
        fname = _norm(_friendly(hass, eid))
        cands = {slug, fname, slug.replace(" list", "").strip(), fname.replace(" list", "").strip()}
        if want in cands:
            return eid                      # exact
        if any(want and (want in c or c in want) for c in cands):
            best = best or eid              # substring, first wins
    return best


# ── the single todo.* service site (data read/write, not a home actuation) ────

async def _todo_call(hass, service: str, data: dict, *, read: bool = False):
    """Every ``todo.*`` call funnels here. A to-do list is data (like a calendar),
    not a device, so this is classified as a data read/write in the actuator-bypass
    gate rather than routed through the device seam. Returns the service response
    for a read, else None. Raises are left to the caller to catch."""
    if read:
        return await hass.services.async_call(
            "todo", service, data, blocking=True, return_response=True)
    await hass.services.async_call("todo", service, data, blocking=True)
    return None


def _items_from_response(resp, entity_id: str) -> list[dict]:
    """Pull the item list out of a todo.get_items response, tolerant of shape."""
    try:
        block = (resp or {}).get(entity_id) or {}
        items = block.get("items")
        if items is None and len(resp or {}) == 1:
            items = next(iter(resp.values()), {}).get("items")
        return list(items or [])
    except Exception:
        return []


async def get_items(hass, entity_id: str, *, include_done: bool = False) -> list[dict]:
    """``[{"summary","status","uid"}, …]`` for a list. Pending items only unless
    ``include_done``. Never raises."""
    try:
        resp = await _todo_call(hass, "get_items", {"entity_id": entity_id}, read=True)
    except Exception as exc:
        _LOGGER.debug("todo.get_items failed: %s", exc)
        return []
    items = _items_from_response(resp, entity_id)
    if not include_done:
        items = [it for it in items if str(it.get("status", "needs_action")).lower() != "completed"]
    return items[:MAX_ITEMS_READ]


def _match_uid(items: list[dict], item: str) -> Optional[str]:
    """The uid of the pending item whose summary matches ``item`` (case-insensitive
    exact, else substring). None if no match."""
    want = _norm(item)
    if not want:
        return None
    for it in items:
        if _norm(it.get("summary", "")) == want:
            return it.get("uid") or it.get("summary")
    for it in items:
        if want in _norm(it.get("summary", "")):
            return it.get("uid") or it.get("summary")
    return None


# ── public operations (each returns a JSON-safe dict; never raises) ───────────

def _no_list(name: Optional[str], hass) -> dict:
    ents = list_entities(hass)
    if not ents:
        return {"error": "there are no to-do lists set up in Home Assistant"}
    names = ", ".join(_friendly(hass, e) for e in ents[:8])
    if name:
        return {"error": f"I couldn't find a list called '{name}'. You have: {names}"}
    return {"error": f"which list? You have: {names}"}


async def read_list(hass, name: Optional[str] = None, *, include_done: bool = False) -> dict:
    if not lists_enabled(hass):
        return {"error": "to-do lists are turned off in JARVIS Settings"}
    eid = resolve_list(hass, name)
    if not eid:
        return _no_list(name, hass)
    items = await get_items(hass, eid, include_done=include_done)
    return {"success": True, "list": _friendly(hass, eid),
            "items": [str(it.get("summary", "")).strip() for it in items if it.get("summary")],
            "count": len(items)}


async def add_item(hass, item: str, name: Optional[str] = None) -> dict:
    if not lists_enabled(hass):
        return {"error": "to-do lists are turned off in JARVIS Settings"}
    text = str(item or "").strip()[:MAX_ITEM_CHARS]
    if not text:
        return {"error": "what should I add?"}
    eid = resolve_list(hass, name)
    if not eid:
        return _no_list(name, hass)
    try:
        await _todo_call(hass, "add_item", {"entity_id": eid, "item": text})
    except Exception as exc:
        _LOGGER.debug("todo.add_item failed: %s", exc)
        return {"error": f"I couldn't add that: {exc}"}
    return {"success": True, "added": text, "list": _friendly(hass, eid)}


async def complete_item(hass, item: str, name: Optional[str] = None) -> dict:
    if not lists_enabled(hass):
        return {"error": "to-do lists are turned off in JARVIS Settings"}
    text = str(item or "").strip()
    if not text:
        return {"error": "which item should I tick off?"}
    eid = resolve_list(hass, name)
    if not eid:
        return _no_list(name, hass)
    items = await get_items(hass, eid, include_done=False)
    uid = _match_uid(items, text)
    if not uid:
        return {"error": f"'{text}' isn't on {_friendly(hass, eid)}"}
    try:
        await _todo_call(hass, "update_item",
                         {"entity_id": eid, "item": uid, "status": "completed"})
    except Exception as exc:
        _LOGGER.debug("todo.update_item failed: %s", exc)
        return {"error": f"I couldn't tick that off: {exc}"}
    return {"success": True, "completed": text, "list": _friendly(hass, eid)}


async def remove_item(hass, item: str, name: Optional[str] = None) -> dict:
    if not lists_enabled(hass):
        return {"error": "to-do lists are turned off in JARVIS Settings"}
    text = str(item or "").strip()
    if not text:
        return {"error": "which item should I remove?"}
    eid = resolve_list(hass, name)
    if not eid:
        return _no_list(name, hass)
    items = await get_items(hass, eid, include_done=True)
    uid = _match_uid(items, text)
    if not uid:
        return {"error": f"'{text}' isn't on {_friendly(hass, eid)}"}
    try:
        await _todo_call(hass, "remove_item", {"entity_id": eid, "item": uid})
    except Exception as exc:
        _LOGGER.debug("todo.remove_item failed: %s", exc)
        return {"error": f"I couldn't remove that: {exc}"}
    return {"success": True, "removed": text, "list": _friendly(hass, eid)}


# ── one consolidated entry point (used by the agent tool) ─────────────────────

async def manage(hass, *, action: str, item: Optional[str] = None,
                 list_name: Optional[str] = None) -> dict:
    """Dispatch a list action. ``action`` ∈ add | complete | remove | read."""
    act = str(action or "").strip().lower()
    if act in ("read", "show", "list", "get"):
        return await read_list(hass, list_name)
    if act in ("add", "put", "append"):
        return await add_item(hass, item or "", list_name)
    if act in ("complete", "check", "check_off", "tick", "done"):
        return await complete_item(hass, item or "", list_name)
    if act in ("remove", "delete", "drop"):
        return await remove_item(hass, item or "", list_name)
    return {"error": f"unknown list action '{action}'"}
