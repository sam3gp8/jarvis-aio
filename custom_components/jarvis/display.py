"""M14 — visual output surfaces: show content on a screen.

``show_on_screen`` routes a camera stream, agenda, weather, energy, or a chart to
a named screen or "here" (the requesting room's display). Three rules hold on
every path:

1. **Privacy (M3 disclosure surface).** Every visual is a disclosure. The content
   carries a subject + classification; the screen carries an audience (everyone who
   can see it). The push is allowed only when ``privacy_guard.can_disclose`` passes
   for *every* person in that audience — so a private-room camera or another
   resident's agenda never lands on a shared screen. Fail-closed: unknown audience
   denies PERSONAL/SENSITIVE content.
2. **Single surface (M9 arbitration).** One request resolves to exactly one
   surface; the same content is never pushed to two.
3. **Actuator seam (MCU Phase H).** HA service calls (``media_player.play_media``,
   ``browser_mod.navigate``, ``fully_kiosk.load_url``) route through
   ``actuation.execute_actuator``, never directly. The JARVIS panel/HUD is driven
   by a ``jarvis_show_on_screen`` event, not a service call.

Gated behind the owner's ``visual_output`` switch (default off): showing content
on a screen is a new disclosure surface, so it ships off and is owner-enabled.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

_LOGGER = logging.getLogger(__name__)

# What show_on_screen can display. Camera is a live feed; the rest are dashboard
# views (agenda/weather/energy/chart) shown as a URL/path on a browser surface.
CONTENT_KINDS = ("camera", "agenda", "weather", "energy", "chart")

# Area-name hints for a private room whose camera is SENSITIVE. Owner-extendable
# via the ``visual_private_areas`` config (comma list / list of area ids|names).
_PRIVATE_AREA_HINTS = ("bedroom", "bed room", "bath", "bathroom", "ensuite",
                       "en-suite", "dressing", "nursery", "kids", "child",
                       "schlafzimmer", "bad", "kinderzimmer")

# Dashboard paths per non-camera content. Owner-overridable via
# ``visual_dashboard_paths`` (a dict content->path in config).
_DEFAULT_PATHS = {
    "agenda": "lovelace/agenda",
    "weather": "lovelace/weather",
    "energy": "energy",
    "chart": "lovelace/charts",
}

_PANEL_EVENT = "jarvis_show_on_screen"


def feature_enabled(config: Optional[dict]) -> bool:
    """Owner opt-in. Ships off (a new disclosure surface)."""
    return bool(config and config.get("visual_output"))


# ── content classification (for the privacy gate) ────────────────────────────
def _private_areas(config: Optional[dict]) -> set:
    raw = (config or {}).get("visual_private_areas")
    out = set()
    if isinstance(raw, str):
        out = {p.strip().lower() for p in raw.split(",") if p.strip()}
    elif isinstance(raw, (list, tuple)):
        out = {str(p).strip().lower() for p in raw if str(p).strip()}
    return out


def _area_is_private(area: str, config: Optional[dict]) -> bool:
    a = str(area or "").strip().lower()
    if not a:
        return False
    if a in _private_areas(config):
        return True
    return any(h in a for h in _PRIVATE_AREA_HINTS)


def classify_content(hass, content: str, *, target: str = "", person: str = "",
                     config: Optional[dict] = None):
    """Return ``(subject, classification)`` for a content request.

    - A camera in a private room is SENSITIVE to that room's residents; any other
      camera is HOUSEHOLD (shared).
    - An agenda is PERSONAL to the named person (the requester when unnamed).
    - Weather, energy and a house chart are HOUSEHOLD.
    """
    from .kernel import privacy as _p
    c = str(content or "").strip().lower()
    if c == "camera":
        area = ""
        try:
            from .audio_routing import entity_area
            area = entity_area(hass, target) or ""
        except Exception:
            area = ""
        if _area_is_private(area, config):
            return (area or target or "camera", _p.SENSITIVE)
        return ("", _p.HOUSEHOLD)
    if c == "agenda":
        subj = str(person or "").strip().lower()
        return (subj, _p.PERSONAL if subj else _p.HOUSEHOLD)
    # weather / energy / chart — household-shared, no personal subject
    return ("", _p.HOUSEHOLD)


# ── screen audience (who can see it) ─────────────────────────────────────────
def screen_audience(hass, area: str) -> list:
    """Identified people currently in the screen's room. Best-effort; an empty
    list means "unknown", which the privacy gate treats as fail-closed for
    PERSONAL/SENSITIVE content."""
    if not area:
        return []
    try:
        from . import presence
        loc = presence.per_person_locations(hass)
        return [p for p in presence.people_in_room(loc, area) if p]
    except Exception:
        return []


def can_show(hass, *, subject: str, classification: str, audience: list,
             requester: Any, purpose: str = "show_on_screen",
             surface: str = "") -> bool:
    """True only when every viewer of the screen may see this content.

    HOUSEHOLD/PUBLIC content shows to anyone. For PERSONAL/SENSITIVE content the
    gate must pass for the requester AND every identified person in the room; an
    unknown (empty) audience denies it (fail-closed)."""
    from . import privacy_guard as _pg
    from .kernel import privacy as _p
    cls = str(classification or "").strip().lower()
    if cls in (_p.PUBLIC, _p.HOUSEHOLD):
        return True
    viewers = list(audience or [])
    # The requester is always a viewer of a screen they asked to light up.
    req = _pg.requester_audience(requester)
    if req:
        viewers.append(req)
    viewers = [v for v in dict.fromkeys(v for v in viewers if v)]
    if not viewers:
        return False     # unknown audience, personal/sensitive content → deny
    return all(
        _pg.can_disclose(hass, subject=subject, audience=v, classification=cls,
                         purpose=purpose, surface=surface, record_prov=True)
        for v in viewers)


# ── screen / back-end resolution ─────────────────────────────────────────────
def _device_area(hass, device_id: str) -> str:
    """HA area_id for a device_id (a satellite's device), via the device registry.
    '' when unknown. Used to resolve "here" from the requesting satellite."""
    if not device_id:
        return ""
    try:
        from homeassistant.helpers import device_registry as dr
        dev = dr.async_get(hass).async_get(device_id)
        return str((dev.area_id if dev else "") or "")
    except Exception:
        return ""


def _friendly(hass, entity_id: str) -> str:
    try:
        st = hass.states.get(entity_id)
        return str((st.attributes.get("friendly_name") if st else "") or "").lower()
    except Exception:
        return ""


def _display_media_players(hass) -> list:
    """media_player entities that can show visual content (a screen/Cast display),
    not a pure speaker. Heuristic: supports a video/app feature or names a known
    display; we keep it permissive and let actuation verify existence."""
    out = []
    try:
        for st in hass.states.async_all("media_player"):
            if st.state in ("unavailable", "unknown"):
                continue
            out.append(st.entity_id)
    except Exception:
        pass
    return out


def resolve_screen(hass, screen: str, *, requesting_device: str = "",
                   config: Optional[dict] = None) -> Optional[dict]:
    """Resolve a screen request to ONE target surface.

    Returns ``{"kind", "entity_id", "area", "backend"}`` or None when nothing
    matches. ``backend`` is media_player | browser_mod | fully_kiosk | panel.
    "here"/"" uses the requesting satellite's room.
    """
    from .audio_routing import entity_area, _area_id_for_room
    s = str(screen or "").strip()

    # An explicit entity id wins.
    if "." in s and hass.states.get(s) is not None:
        dom = s.split(".", 1)[0]
        backend = {"media_player": "media_player"}.get(dom, dom)
        return {"kind": dom, "entity_id": s, "area": entity_area(hass, s) or "",
                "backend": backend if dom in ("media_player",) else "media_player"}

    # Resolve the target area: "here" → requesting device's room; else a named room.
    area = ""
    if s.lower() in ("", "here", "this room", "in here"):
        # requesting_device is a device_id (the satellite); resolve its area.
        area = _device_area(hass, requesting_device) if requesting_device else ""
        if not area and requesting_device:
            # Fall back to treating it as an entity id, just in case.
            area = entity_area(hass, requesting_device) or ""
    else:
        area = _area_id_for_room(hass, s) or ""

    # A screen named directly (friendly-name match on a media_player).
    if not area:
        want = s.lower()
        for eid in _display_media_players(hass):
            if want and want in _friendly(hass, eid):
                return {"kind": "media_player", "entity_id": eid,
                        "area": entity_area(hass, eid) or "", "backend": "media_player"}

    if area:
        # Prefer a media_player (Cast/TV) in that area.
        try:
            from .audio_routing import speakers_in_area
            for eid in speakers_in_area(hass, area):
                return {"kind": "media_player", "entity_id": eid, "area": area,
                        "backend": "media_player"}
        except Exception:
            pass
        # Fall back to the JARVIS panel/HUD scoped to that area.
        return {"kind": "panel", "entity_id": "", "area": area, "backend": "panel"}

    return None


def _service_available(hass, domain: str, service: str) -> bool:
    try:
        return bool(hass.services.has_service(domain, service))
    except Exception:
        return False


def _dashboard_path(content: str, config: Optional[dict]) -> str:
    paths = dict(_DEFAULT_PATHS)
    override = (config or {}).get("visual_dashboard_paths")
    if isinstance(override, dict):
        for k, v in override.items():
            if v:
                paths[str(k).strip().lower()] = str(v)
    return paths.get(str(content or "").strip().lower(), "")


def plan_backend(hass, content: str, screen: dict,
                 *, target: str = "", config: Optional[dict] = None) -> Optional[dict]:
    """Decide the HA service (or panel event) that shows ``content`` on ``screen``.

    Returns a dict describing the actuation:
      {"backend", "domain", "service", "data", "entity_id", "capability"}  (service)
      {"backend": "panel", "payload": {...}}                                (event)
    or None when no back end can show it there.
    """
    c = str(content or "").strip().lower()
    backend = screen.get("backend")

    if c == "camera":
        cam = target
        if not cam or hass.states.get(cam) is None:
            return None
        if backend == "media_player":
            return {"backend": "media_player", "domain": "media_player",
                    "service": "play_media", "entity_id": screen["entity_id"],
                    "capability": "media_player.play_media",
                    "data": {"entity_id": screen["entity_id"],
                             "media_content_id": f"media-source://camera/{cam}",
                             "media_content_type": "image/jpeg"}}
        # A camera on the panel/HUD: hand the panel the camera entity to render.
        return {"backend": "panel", "payload": {"content": "camera",
                "camera_entity": cam, "area": screen.get("area", "")}}

    # Dashboard content (agenda/weather/energy/chart).
    path = _dashboard_path(c, config)
    if backend == "media_player":
        # A Cast display can't reliably take a dashboard URL via play_media; prefer
        # a browser surface, else the panel event.
        backend = None
    if backend in (None, "browser_mod") and _service_available(hass, "browser_mod", "navigate"):
        data = {"path": f"/{path}" if path and not path.startswith("/") else path}
        if screen.get("entity_id"):
            data["entity_id"] = screen["entity_id"]
        return {"backend": "browser_mod", "domain": "browser_mod",
                "service": "navigate", "entity_id": screen.get("entity_id", ""),
                "capability": "browser_mod.navigate", "data": data}
    if backend in (None, "fully_kiosk") and screen.get("entity_id") \
            and _service_available(hass, "fully_kiosk", "load_url"):
        return {"backend": "fully_kiosk", "domain": "fully_kiosk",
                "service": "load_url", "entity_id": screen["entity_id"],
                "capability": "fully_kiosk.load_url",
                "data": {"entity_id": screen["entity_id"], "url": path}}
    # Everything else → the JARVIS panel/HUD event.
    return {"backend": "panel", "payload": {"content": c, "path": path,
            "area": screen.get("area", "")}}


# ── orchestration ─────────────────────────────────────────────────────────────
async def show(hass, *, content: str, target: str = "", screen: str = "",
               person: str = "", requester: Any = None,
               requesting_device: str = "", config: Optional[dict] = None) -> dict:
    """Resolve, privacy-check, arbitrate and actuate one visual. Returns a result
    dict (never raises for control flow)."""
    c = str(content or "").strip().lower()
    if c not in CONTENT_KINDS:
        return {"error": f"Unknown content '{content}'. One of: "
                f"{', '.join(CONTENT_KINDS)}."}
    if not feature_enabled(config):
        return {"error": "Visual output is off. Turn on 'Show on screen' in the "
                "JARVIS panel to let me put content on a display."}

    scr = resolve_screen(hass, screen, requesting_device=requesting_device,
                         config=config)
    if scr is None:
        where = screen or "here"
        return {"error": f"I couldn't find a screen for '{where}'. Name a room "
                "with a display, or a specific screen."}

    subject, classification = classify_content(
        hass, c, target=target, person=person, config=config)
    audience = screen_audience(hass, scr.get("area", ""))
    if not can_show(hass, subject=subject, classification=classification,
                    audience=audience, requester=requester,
                    surface=scr.get("entity_id") or f"panel:{scr.get('area','')}"):
        return {"error": "I can't show that there — it would reveal "
                f"{classification} content to who's in that room.",
                "privacy_blocked": True, "classification": classification}

    plan = plan_backend(hass, c, scr, target=target, config=config)
    if plan is None:
        return {"error": f"I can't display {c} on that screen."}

    if plan["backend"] == "panel":
        try:
            hass.bus.async_fire(_PANEL_EVENT, {
                "content": c, "screen_area": scr.get("area", ""),
                **plan.get("payload", {})})
        except Exception as exc:
            return {"error": f"Failed to reach the panel: {exc}"}
        return {"success": True, "content": c, "backend": "panel",
                "area": scr.get("area", ""),
                "screen": scr.get("entity_id") or f"panel:{scr.get('area','')}"}

    # HA-service back ends route through the universal actuator seam.
    from . import actuation
    areq = actuation.request(plan["capability"], plan["entity_id"],
                             params=plan["data"], action="show",
                             intent=f"show {c}")
    ok, detail = await actuation.execute_actuator(
        hass, capability=plan["capability"], entity_id=plan["entity_id"],
        domain=plan["domain"], service=plan["service"], data=plan["data"],
        action="show", areq=areq, area=scr.get("area", ""), verify=None)
    if not ok:
        return {"error": f"Failed to show {c} on {plan['entity_id']}: {detail}"}
    return {"success": True, "content": c, "backend": plan["backend"],
            "screen": plan["entity_id"], "area": scr.get("area", "")}
