"""
JARVIS Panel WebSocket API (v5.4.2).

Registers the `jarvis/get_panel_data` WebSocket command that the custom
panel calls (on mount + every 5s) to refresh live state.

The single command returns everything the panel needs in one round-trip:
status flags, area registry with capabilities and occupancy, dominant
room, satellite count, bedroom count, uptime.

Activity log is a separate endpoint (deferred to session 3, needs DB work).
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Optional

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from . import audio_routing, sleep_detection
from .const import (
    CONF_BEDROOM_AREAS,
    CONF_BROADCAST_GROUP,
    CONF_CUSTOM_BASE_URL,
    CONF_NOTIFY_SERVICE,
    CONF_OBSERVER_ENABLED,
    CONF_OBSERVER_QUIET_END,
    CONF_OBSERVER_QUIET_START,
    CONF_OLLAMA_BASE_URL,
    DEFAULT_HONORIFIC,
    DEFAULT_OBSERVER_QUIET_END,
    DEFAULT_OBSERVER_QUIET_START,
    DOMAIN,
    PROVIDER_API_KEY_FIELDS,
)

_LOGGER = logging.getLogger(__name__)

# Startup wall-clock — for uptime computation
_STARTUP_TS: float = time.time()


# ─── Command registration ────────────────────────────────────────────────────

@callback
def async_register(hass: HomeAssistant) -> None:
    """Register all JARVIS panel WebSocket commands. Idempotent-ish."""
    try:
        websocket_api.async_register_command(hass, ws_get_panel_data)
        websocket_api.async_register_command(hass, ws_get_activity_log)
        websocket_api.async_register_command(hass, ws_update_config)
        websocket_api.async_register_command(hass, ws_set_antigravity_key)
        websocket_api.async_register_command(hass, ws_test_antigravity)
        websocket_api.async_register_command(hass, ws_set_delegated_backend_key)
        websocket_api.async_register_command(hass, ws_test_delegated_backend)
        websocket_api.async_register_command(hass, ws_set_lockdown)
        websocket_api.async_register_command(hass, ws_get_knowledge)
        websocket_api.async_register_command(hass, ws_add_knowledge)
        websocket_api.async_register_command(hass, ws_forget_knowledge)
        websocket_api.async_register_command(hass, ws_root_cause)
        websocket_api.async_register_command(hass, ws_compute_camera_coverage)
        websocket_api.async_register_command(hass, ws_extract_manual_fov)
        websocket_api.async_register_command(hass, ws_reload_appliances)
        websocket_api.async_register_command(hass, ws_search_memory)
        websocket_api.async_register_command(hass, ws_get_briefings)
        websocket_api.async_register_command(hass, ws_area_lights)
        websocket_api.async_register_command(hass, ws_get_debug_log)
        websocket_api.async_register_command(hass, ws_get_cognitive_status)
        websocket_api.async_register_command(hass, ws_run_analysis)
        websocket_api.async_register_command(hass, ws_get_calibration)
        websocket_api.async_register_command(hass, ws_list_models)
        websocket_api.async_register_command(hass, ws_fast_chat_status)
        websocket_api.async_register_command(hass, ws_fast_chat_test)
        websocket_api.async_register_command(hass, ws_suggestion_action)
        websocket_api.async_register_command(hass, ws_compose_automation)
        websocket_api.async_register_command(hass, ws_goal_action)
        websocket_api.async_register_command(hass, ws_get_person_routines)
        websocket_api.async_register_command(hass, ws_forget_person_routine)
        websocket_api.async_register_command(hass, ws_get_area_sparklines)
        websocket_api.async_register_command(hass, ws_camera_snapshot)
        websocket_api.async_register_command(hass, ws_camera_diagnostics)
        websocket_api.async_register_command(hass, ws_rename_camera)
        websocket_api.async_register_command(hass, ws_camera_location)
        websocket_api.async_register_command(hass, ws_mmwave_overview)
        websocket_api.async_register_command(hass, ws_documents)
        websocket_api.async_register_command(hass, ws_semantic_search)
        websocket_api.async_register_command(hass, ws_diagnostics)
        websocket_api.async_register_command(hass, ws_download_diagnostics)
        websocket_api.async_register_command(hass, ws_soak_export)
        websocket_api.async_register_command(hass, ws_voice_confirm_test)
        websocket_api.async_register_command(hass, ws_announce)
        websocket_api.async_register_command(hass, ws_place_call)
        websocket_api.async_register_command(hass, ws_send_text)
        websocket_api.async_register_command(hass, ws_intrusion)
        websocket_api.async_register_command(hass, ws_intrusion_snapshot)
        websocket_api.async_register_command(hass, ws_faces)
        websocket_api.async_register_command(hass, ws_face_reference)
        websocket_api.async_register_command(hass, ws_face_snapshot)
        websocket_api.async_register_command(hass, ws_face_gallery)
        websocket_api.async_register_command(hass, ws_face_gallery_frame)
        websocket_api.async_register_command(hass, ws_voices)
        websocket_api.async_register_command(hass, ws_mutes)
        websocket_api.async_register_command(hass, ws_mode)
        websocket_api.async_register_command(hass, ws_energy)
        websocket_api.async_register_command(hass, ws_hazard)
        websocket_api.async_register_command(hass, ws_biometrics)
        websocket_api.async_register_command(hass, ws_get_enforcement)
        websocket_api.async_register_command(hass, ws_set_enforcement)
        websocket_api.async_register_command(hass, ws_enable_ready_shadows)
        websocket_api.async_register_command(hass, ws_get_shadow_evidence)
        websocket_api.async_register_command(hass, ws_step_up_authenticate)
        websocket_api.async_register_command(hass, ws_step_up_status)
        websocket_api.async_register_command(hass, ws_step_up_set_pin)
        websocket_api.async_register_command(hass, ws_set_sip_secret)
        websocket_api.async_register_command(hass, ws_sip_probe)
        websocket_api.async_register_command(hass, ws_resolve_imagery)
        websocket_api.async_register_command(hass, ws_floorplan_sources)
        websocket_api.async_register_command(hass, ws_import_floorplan)
        websocket_api.async_register_command(hass, ws_segment_floorplan_rooms)
        websocket_api.async_register_command(hass, ws_vision_chat)
    except Exception as exc:
        _LOGGER.debug("WS command register note: %s", exc)


# ─── Helpers ────────────────────────────────────────────────────────────────

def _get_entry(hass: HomeAssistant):
    """Return the first JARVIS config entry's ConfigEntry object, or None."""
    # hass.data[DOMAIN] is keyed by entry_id, values are dicts of runtime state.
    # We need the actual ConfigEntry object for options/data lookups.
    for entry in hass.config_entries.async_entries(DOMAIN):
        return entry
    return None


def _entry_opt(entry, key: str, default=None):
    """Config read via the canonical resolver (no hass here, so runtime_config is
    skipped): config.json → options → data → default."""
    from . import jarvis_config
    return jarvis_config.runtime_get(None, entry, key, default)


def _runtime_opt(hass: HomeAssistant, entry, key: str, default=None):
    """Runtime-aware config read via the canonical resolver (runtime_config →
    config.json → options → data → default)."""
    from . import jarvis_config
    return jarvis_config.runtime_get(hass, entry, key, default)


def _as_csv(v) -> str:
    """Coerce a stored list-or-string setting to a comma-separated string for a
    panel text input. The options flow stores a list (multi-select) while the
    panel writes a comma-separated string, so a plain ``list()`` would shatter a
    stored string into characters — branch on the type instead (#564)."""
    if isinstance(v, str):
        parts = v.split(",")
    elif isinstance(v, (list, tuple)):
        parts = [str(x) for x in v]
    else:
        parts = []
    return ", ".join(p.strip() for p in parts if str(p).strip())


def _sms_transport_ready(hass) -> bool:
    """Whether the Google Voice integration's send_sms service exists (panel hint
    for the texting rows). Never raises."""
    try:
        from . import sms_link
        return sms_link.transport_ready(hass)
    except Exception:
        return False


def _sip_transport_ready(hass) -> bool:
    """Whether the configured SIP call service exists (panel hint for the SIP
    rows). Never raises."""
    try:
        from . import sip_call
        return sip_call.transport_ready(hass)
    except Exception:
        return False


def _sip_send_voice(hass) -> bool:
    """The EFFECTIVE "speak in JARVIS's voice" state, so the panel switch shows the
    default (on for Google Voice, off otherwise) until the owner sets it. Never
    raises."""
    try:
        from . import sip_call
        return sip_call.send_voice(hass)
    except Exception:
        return False


def _as_bool(v, default: bool = False) -> bool:
    """Coerce a stored config flag to a real boolean for the panel payload. A
    bespoke toggle that saved its state as the STRING ``"false"`` (#542) reads
    back truthy under a plain ``bool()`` — so the toggle rendered ON after being
    turned off. Treat the usual false-y strings as False."""
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _honorific_payload(value) -> str:
    """Honorific for the panel payload. An explicitly-blank honorific (the owner
    wants no form of address) is preserved; only a truly-unset value (``None``)
    falls back to the default, so a cleared honorific no longer snaps back to
    "sir" on the next panel render (#400 #8)."""
    if value is None:
        return DEFAULT_HONORIFIC
    return str(value)


def _is_admin(connection) -> bool:
    """True only for an authenticated admin Home Assistant user. Fail-safe:
    a missing connection/user reads as non-admin, so write actions deny by
    default (CWE-862 hardening for the panel's websocket commands)."""
    user = getattr(connection, "user", None)
    return bool(user is not None and getattr(user, "is_admin", False))


def _deny_non_admin(connection, msg) -> bool:
    """Guard a *write* action on a mixed read/write panel command. Returns True
    (and sends an 'unauthorized' error) when the caller is not an admin, so the
    handler should ``return``; returns False when the caller may proceed.

    Read actions on the same command stay available to non-admin users — only
    the mutating branch is gated. Pure-write commands use the stronger
    ``@websocket_api.require_admin`` decorator instead."""
    if _is_admin(connection):
        return False
    connection.send_error(
        msg["id"], "unauthorized",
        "administrator privileges are required for this action")
    return True


def _int_opt(hass: HomeAssistant, entry, key: str, default: int) -> int:
    """Read an int option, preserving 0 — `value or default` clobbers a valid 0."""
    v = _runtime_opt(hass, entry, key, default)
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _area_name(hass: HomeAssistant, area_id: str) -> str:
    """Friendly name for an area_id."""
    try:
        from homeassistant.helpers import area_registry as ar
        reg = ar.async_get(hass)
        area = reg.async_get_area(area_id)
        if area:
            return area.name or area_id
    except Exception:
        pass
    return area_id


def _entities_in_area(hass: HomeAssistant, area_id: str) -> list[str]:
    """All entity_ids whose (entity area) or (device area) matches.

    Skips user-excluded entities so the room card (light count, capabilities,
    last motion) doesn't show or count entities the user has excluded.
    """
    from homeassistant.helpers import entity_registry as er, device_registry as dr
    try:
        from .entity_filter import is_excluded
    except Exception:
        is_excluded = lambda _h, _e: False
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    out = []
    for ent in ent_reg.entities.values():
        ent_area = ent.area_id
        if not ent_area and ent.device_id:
            dev = dev_reg.async_get(ent.device_id)
            if dev:
                ent_area = dev.area_id
        if ent_area == area_id:
            if is_excluded(hass, ent.entity_id):
                continue
            out.append(ent.entity_id)
    return out


def _area_capabilities(hass: HomeAssistant, area_id: str) -> list[str]:
    """
    Return a sorted list of capability codes present in this area.
    Each code is what the panel will render as icon + label.
    """
    caps: set[str] = set()
    for eid in _entities_in_area(hass, area_id):
        domain = eid.split(".", 1)[0]
        state = hass.states.get(eid)
        dclass = state.attributes.get("device_class") if state else None

        if domain == "assist_satellite":
            caps.add("sat")
        elif domain == "media_player":
            caps.add("spkr")
        elif domain == "camera":
            caps.add("cam")
        elif domain == "binary_sensor":
            if dclass in ("occupancy", "motion", "presence"):
                caps.add("mmwave")
            elif dclass in ("door", "window", "garage_door", "opening"):
                caps.add("door")
            elif dclass in ("moisture",):
                caps.add("leak")
            elif dclass in ("smoke", "gas", "carbon_monoxide"):
                caps.add("alarm")
            elif dclass in ("safety", "tamper", "problem"):
                caps.add("alarm")
        elif domain == "light":
            caps.add("light")
        elif domain == "switch":
            caps.add("switch")
        elif domain == "lock":
            caps.add("lock")
        elif domain == "climate":
            caps.add("climate")

    # Ordering: sat, spkr, mmwave, cam, light, switch, lock, climate, door, leak, alarm
    order = ["sat", "spkr", "mmwave", "cam", "light", "switch", "lock", "climate", "door", "leak", "alarm"]
    return [c for c in order if c in caps]


def _is_outdoor_area(hass: HomeAssistant, area_id: str) -> bool:
    """Heuristic: does the area name look outdoor?"""
    name = (_area_name(hass, area_id) or "").lower()
    outdoor_keywords = (
        "yard", "garden", "driveway", "patio", "deck", "porch",
        "pool", "outdoor", "outside", "exterior", "lawn",
    )
    return any(kw in name for kw in outdoor_keywords)


def _dominant_area(hass: HomeAssistant) -> str | None:
    """
    Pick the 'most alive' area — currently occupied, with most-recent motion.
    Prefers indoor areas over outdoor ones (you don't live in the yard).
    Returns area_id or None.
    """
    occupied = audio_routing.currently_occupied_areas(hass)
    if not occupied:
        return None

    # Split into indoor vs outdoor
    indoor = [a for a in occupied if not _is_outdoor_area(hass, a)]
    outdoor = [a for a in occupied if _is_outdoor_area(hass, a)]
    # Strongly prefer indoor; only use outdoor if that's all we have
    candidates = indoor or outdoor

    # Rank by most recent occupancy sensor change
    best_area = None
    best_ts = 0.0
    for area_id in candidates:
        for eid in audio_routing.presence_entities_in_area(hass, area_id):
            state = hass.states.get(eid)
            if state is None:
                continue
            # last_changed is a datetime
            try:
                ts = state.last_changed.timestamp()
            except Exception:
                continue
            if ts > best_ts:
                best_ts = ts
                best_area = area_id

    return best_area or candidates[0]


def _area_light_state(hass: HomeAssistant, area_id: str) -> tuple[int, int]:
    """Count (lights_on, lights_total) for an area — cheap, light-domain only.
    Used to drive the per-room light indicator + toggle in the 3D house."""
    on = total = 0
    for eid in _entities_in_area(hass, area_id):
        if not eid.startswith("light."):
            continue
        st = hass.states.get(eid)
        if st is None:
            continue
        total += 1
        if st.state == "on":
            on += 1
    return on, total


def _area_temp_humidity_entities(hass: HomeAssistant, area_id: str) -> tuple[Optional[str], Optional[str]]:
    """The first temperature/humidity sensor entity_id found in an area, or
    None. Same resolution order _area_live_readings uses, factored out so
    the areas grid and the sparkline history fetch use one source of truth."""
    temp_eid = None
    humidity_eid = None
    for eid in _entities_in_area(hass, area_id):
        if temp_eid and humidity_eid:
            break
        state = hass.states.get(eid)
        if state is None or eid.split(".", 1)[0] != "sensor":
            continue
        dclass = state.attributes.get("device_class")
        if dclass == "temperature" and temp_eid is None:
            temp_eid = eid
        elif dclass == "humidity" and humidity_eid is None:
            humidity_eid = eid
    return temp_eid, humidity_eid


def _area_live_readings(hass: HomeAssistant, area_id: str) -> dict:
    """Pull temperature, humidity, any lights-on count in the area."""
    temp = None
    humidity = None
    lights_on = 0
    lights_total = 0
    last_motion_seconds = None

    for eid in _entities_in_area(hass, area_id):
        state = hass.states.get(eid)
        if state is None:
            continue
        domain = eid.split(".", 1)[0]
        dclass = state.attributes.get("device_class")

        if domain == "sensor":
            if dclass == "temperature" and temp is None:
                try:
                    val = float(state.state)
                    unit = state.attributes.get("unit_of_measurement", "")
                    temp = f"{int(round(val))}°{unit.replace('°', '')[:1] or 'F'}"
                except (ValueError, TypeError):
                    pass
            elif dclass == "humidity" and humidity is None:
                try:
                    humidity = f"{int(round(float(state.state)))}%"
                except (ValueError, TypeError):
                    pass
        elif domain == "light":
            lights_total += 1
            if state.state == "on":
                lights_on += 1
        elif domain == "binary_sensor" and dclass in ("occupancy", "motion", "presence"):
            try:
                age = (time.time() - state.last_changed.timestamp())
                if last_motion_seconds is None or age < last_motion_seconds:
                    last_motion_seconds = age
            except Exception:
                pass

    lights_display = None
    if lights_total > 0:
        lights_display = f"{lights_on}/{lights_total}" if lights_total > 1 else ("ON" if lights_on else "OFF")

    return {
        "temp": temp,
        "humidity": humidity,
        "lights": lights_display,
        "last_motion_seconds": last_motion_seconds,
    }


def _format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    if seconds < 60:
        return f"{int(seconds)}s"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    return f"{int(seconds // 3600)}h"


def _satellite_count(hass: HomeAssistant) -> tuple[int, int]:
    """Return (available, total) satellite count."""
    total = 0
    avail = 0
    for state in hass.states.async_all("assist_satellite"):
        total += 1
        if state.state not in ("unavailable", "unknown"):
            avail += 1
    return avail, total


def _get_satellites(hass: HomeAssistant) -> list[dict]:
    """Return list of satellites with entity_id, name, and area."""
    satellites = []
    try:
        from homeassistant.helpers import (
            entity_registry as er,
            device_registry as dr,
            area_registry as areg,
        )
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
        area_reg = areg.async_get(hass)

        for state in hass.states.async_all("assist_satellite"):
            entry = ent_reg.async_get(state.entity_id)
            area_name = ""
            if entry and entry.device_id:
                device = dev_reg.async_get(entry.device_id)
                if device and device.area_id:
                    area = area_reg.async_get_area(device.area_id)
                    area_name = area.name if area else device.area_id
            name = state.attributes.get("friendly_name", state.entity_id)
            satellites.append({
                "entity_id": state.entity_id,
                "name": name,
                "area": area_name,
            })
    except Exception:
        for state in hass.states.async_all("assist_satellite"):
            satellites.append({
                "entity_id": state.entity_id,
                "name": state.attributes.get("friendly_name", state.entity_id),
                "area": "",
            })
    return satellites


def _get_camera_overrides() -> dict:
    """The camera_overrides runtime map (original → frame source), for the
    panel to mirror server-side source resolution (v6.47.0). Never raises."""
    try:
        from . import jarvis_config
        ov = jarvis_config.get("camera_overrides", {}) or {}
        return {str(k): str(v) for k, v in ov.items()} if isinstance(ov, dict) else {}
    except Exception:
        return {}


def _get_camera_names() -> dict:
    """The camera_names runtime map (entity_id → JARVIS-only display name),
    v6.48.0. Never raises."""
    try:
        from . import jarvis_config
        nm = jarvis_config.get("camera_names", {}) or {}
        return {str(k): str(v) for k, v in nm.items()} if isinstance(nm, dict) else {}
    except Exception:
        return {}


def _get_camera_streams() -> dict:
    """The camera_streams runtime map (entity_id → ordered list of selectable
    frame sources), for the panel's live HD/SD stream selector (9.221.0). Each
    entry is ``{"label": str, "src": str}`` where ``src`` is the camera entity
    whose frames back that quality (e.g. an HD camera.front and an SD
    camera.front_sub). The panel defaults to the first entry (HD) and lets the
    viewer switch live; JARVIS's own vision keeps using the camera / its
    camera_overrides source, so this is a pure viewer-side preference.

    Sanitized to str label/src with blanks and malformed entries dropped, and a
    missing label falls back to the source's entity tail. Never raises."""
    try:
        from . import jarvis_config
        raw = jarvis_config.get("camera_streams", {}) or {}
        if not isinstance(raw, dict):
            return {}
        out: dict = {}
        for ent, streams in raw.items():
            if not isinstance(streams, list):
                continue
            clean = []
            for s in streams:
                if not isinstance(s, dict):
                    continue
                src = str(s.get("src") or "").strip()
                if not src:
                    continue
                label = str(s.get("label") or "").strip() or src.split(".")[-1]
                clean.append({"label": label, "src": src})
            if clean:
                out[str(ent)] = clean
        return out
    except Exception:
        return {}


def _get_onboarding_state(hass: HomeAssistant, entry, current_notify: str) -> dict:
    """Compute the first-run onboarding checklist (v6.70.0). Reports which
    high-value setup steps are done so the panel can show a welcome card to new
    users and hide it once they're set up or dismiss it. Guidance, not config —
    the LLM key is already collected by the config flow before the panel loads;
    this covers the 'what now?' gap after install."""
    try:
        from . import jarvis_config
        dismissed = bool(jarvis_config.get("onboarding_dismissed", False))
    except Exception:
        dismissed = False
    has_notify = bool(current_notify)
    try:
        has_cameras = len(_get_cameras(hass)) > 0
    except Exception:
        has_cameras = False
    try:
        from . import jarvis_config
        banter_set = jarvis_config.get("banter_level", None) is not None
    except Exception:
        banter_set = False
    try:
        has_voice = any(
            e.entity_id.startswith("assist_satellite.")
            for e in hass.states.async_all("assist_satellite"))
    except Exception:
        has_voice = False
    try:
        from . import jarvis_config
        briefings_on = (bool(jarvis_config.get("briefing_morning_enabled", False))
                        or bool(jarvis_config.get("briefing_evening_enabled", False)))
    except Exception:
        briefings_on = False
    steps = [
        {"id": "notify", "label": "Set an alert destination",
         "hint": "Where JARVIS sends security alerts and notifications (your phone).",
         "jump": "Notifications", "done": has_notify},
        {"id": "cameras", "label": "Connect cameras (optional)",
         "hint": "Nest/Frigate cameras enable doorbell analysis, package detection, the live floor plan.",
         "jump": "Cameras", "done": has_cameras},
        {"id": "voice", "label": "Set up voice (optional)",
         "hint": "On HA OS/Supervised JARVIS installs the voice stack for you — or just talk to it in chat.",
         "done": has_voice},
        {"id": "banter", "label": "Pick a personality level",
         "hint": "Plain, dry, or full MCU-JARVIS wit — Settings \u2192 Character.",
         "jump": "JARVIS Character", "done": banter_set},
        {"id": "briefings", "label": "Turn on daily briefings",
         "hint": "Morning and evening summaries of weather, calendar, overnight "
                 "events, and energy, in Settings under Briefings. Anticipation "
                 "and cross-session memory live under Anticipation and Memory.",
         "jump": "Briefings", "done": briefings_on},
    ]
    done_count = sum(1 for s in steps if s["done"])
    return {
        "dismissed": dismissed,
        "show": (not dismissed) and (not has_notify or done_count < 2),
        "steps": steps,
        "done_count": done_count,
        "total": len(steps),
    }


def _get_cameras(hass: HomeAssistant) -> list[dict]:
    """Camera entities for the picker/chips. `name` honours the JARVIS-only
    camera_names map (v6.48.0); `raw_name` keeps the HA friendly name so the
    rename UI can show what blank reverts to."""
    cams = []
    names = _get_camera_names()
    try:
        from . import outdoor
        from .camera import display_name, _disabled_cameras
        indoor_list = outdoor._cfg_list("indoor_entities")
        outdoor_list = outdoor._cfg_list("outdoor_entities")
        disabled = _disabled_cameras()
        for state in hass.states.async_all("camera"):
            friendly = state.attributes.get("friendly_name", state.entity_id)
            cams.append({
                "entity_id": state.entity_id,
                "name": display_name(state.entity_id, friendly, names),
                "raw_name": friendly,
                # v6.49.0: location designation for the whole cognitive stack
                # (intrusion filter, notable-events, motion scan all consult
                # outdoor.is_outdoor).
                "enabled": state.entity_id not in disabled,
                "outdoor": outdoor.is_outdoor(hass, state.entity_id, friendly),
                "location_mode": outdoor.location_mode(
                    state.entity_id, indoor_list, outdoor_list),
            })
    except Exception:
        pass
    return sorted(cams, key=lambda c: c["name"])


def _get_cast_devices(hass: HomeAssistant) -> list[dict]:
    """Return list of Cast/Google media_player entities."""
    devices = []
    for state in hass.states.async_all("media_player"):
        # Include cast, Google, Sonos, Lenovo, and group players
        eid = state.entity_id
        name = state.attributes.get("friendly_name", eid)
        platform = state.attributes.get("platform", "")
        # Cast devices typically have these attributes
        is_cast = (
            "cast" in platform.lower()
            or "google" in name.lower()
            or "nest" in name.lower()
            or "lenovo" in name.lower()
            or "sonos" in name.lower()
            or "home_group" in eid
            or "group" in eid
            or state.attributes.get("supported_features", 0) & 16384  # PLAY_MEDIA
        )
        if is_cast and state.state not in ("unavailable",):
            devices.append({
                "entity_id": eid,
                "name": name,
            })
    return devices


def _all_areas_with_anything(hass: HomeAssistant) -> list[str]:
    """Areas that have at least one satellite, speaker, or presence sensor."""
    try:
        from homeassistant.helpers import area_registry as ar
        reg = ar.async_get(hass)
        all_ids = [a.id for a in reg.async_list_areas()]
    except Exception:
        return []

    interesting = []
    for aid in all_ids:
        if _area_capabilities(hass, aid):
            interesting.append(aid)
    return interesting


# ─── WebSocket command ───────────────────────────────────────────────────────

@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_panel_data",
})
@websocket_api.async_response
async def ws_get_panel_data(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return all data the panel needs for one render."""
    try:
        from . import ha_secrets
        from .const import (
            DIRECTIVE_PRESETS as _DIR_PRESETS,
            DEFAULT_DIRECTIVE_PRESET as _DEF_DIR_PRESET,
        )
        entry = _get_entry(hass)

        # ── Status flags ────────────────────────────────────────────────────
        observer_running = False
        if entry is not None:
            data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
            observer_running = bool(data.get("observer_running", False))

        bedroom_areas = _entry_opt(entry, CONF_BEDROOM_AREAS, []) or []
        quiet_start = _entry_opt(entry, CONF_OBSERVER_QUIET_START, DEFAULT_OBSERVER_QUIET_START)
        quiet_end = _entry_opt(entry, CONF_OBSERVER_QUIET_END, DEFAULT_OBSERVER_QUIET_END)

        sleeping, sleep_reason = sleep_detection.is_sleeping(
            hass,
            bedroom_area_ids=bedroom_areas,
            quiet_start=quiet_start,
            quiet_end=quiet_end,
        )

        configured_providers = await _configured_providers(hass, entry)
        (
            announcements_today,
            doorbell_training,
            knowledge_stats,
            suggestions,
            goals,
            observer_stats,
            memory_stats,
            camera_overrides,
            camera_names,
            camera_streams,
        ) = await asyncio.gather(
            hass.async_add_executor_job(_get_announcements_today),
            hass.async_add_executor_job(_get_doorbell_training),
            hass.async_add_executor_job(_get_knowledge_stats),
            hass.async_add_executor_job(_get_suggestions),
            hass.async_add_executor_job(_get_goals),
            _async_get_observer_stats(hass),
            hass.async_add_executor_job(_get_memory_stats),
            hass.async_add_executor_job(_get_camera_overrides),
            hass.async_add_executor_job(_get_camera_names),
            hass.async_add_executor_job(_get_camera_streams),
        )
        broadcast_group = _entry_opt(entry, CONF_BROADCAST_GROUP, "") or ""
        notify_service = _entry_opt(entry, CONF_NOTIFY_SERVICE, "") or ""
        observer_enabled_cfg = bool(_runtime_opt(hass, entry, CONF_OBSERVER_ENABLED, False))

        sat_avail, sat_total = _satellite_count(hass)

        # ── Areas grid ──────────────────────────────────────────────────────
        areas_list = []
        for aid in _all_areas_with_anything(hass):
            caps = _area_capabilities(hass, aid)
            active = audio_routing.is_area_occupied(hass, aid)
            l_on, l_total = _area_light_state(hass, aid)
            readings = _area_live_readings(hass, aid)
            temp_eid, humidity_eid = _area_temp_humidity_entities(hass, aid)
            areas_list.append({
                "id":       aid,
                "name":     _area_name(hass, aid),
                "caps":     caps,
                "active":   active,
                "bedroom":  aid in bedroom_areas,
                "lights_on":    l_on,
                "lights_total": l_total,
                "temp":         readings.get("temp"),
                "humidity":     readings.get("humidity"),
                "temp_entity":     temp_eid,
                "humidity_entity": humidity_eid,
                "last_motion":  _format_duration(readings.get("last_motion_seconds")),
            })
        # Sort: active first, then bedrooms, then alphabetical
        areas_list.sort(key=lambda a: (not a["active"], not a["bedroom"], a["name"].lower()))

        # ── Dominant room ───────────────────────────────────────────────────
        dominant_id = _dominant_area(hass)
        if dominant_id:
            readings = _area_live_readings(hass, dominant_id)
            dominant_satellites = audio_routing.satellites_in_area(hass, dominant_id)
            sat_id = dominant_satellites[0] if dominant_satellites else None
            dominant = {
                "area_id":    dominant_id,
                "name":       _area_name(hass, dominant_id),
                "subtitle":   f"Occupied · {_format_duration(readings.get('last_motion_seconds'))}" if readings.get('last_motion_seconds') is not None else "Occupied",
                "coord":      f"#{dominant_id[:8]}",
                "temp":       readings.get("temp") or "—",
                "humidity":   readings.get("humidity") or "—",
                "lights":     readings.get("lights") or "—",
                "satellite":  sat_id.split(".", 1)[-1][:20] if sat_id else "—",
                "last_motion": _format_duration(readings.get("last_motion_seconds")),
            }
        else:
            # No presence detected anywhere
            anyone = audio_routing.anyone_home(hass)
            dominant = {
                "area_id":    None,
                "name":       "AWAY" if not anyone else "AT HOME",
                "subtitle":   "no presence detected",
                "coord":      "—",
                "temp":       "—",
                "humidity":   "—",
                "lights":     "—",
                "satellite":  "—",
                "last_motion": "—",
            }

        # ── Status tiles ────────────────────────────────────────────────────
        status = {
            "observer": {
                "state": "RUNNING" if observer_running else ("READY" if observer_enabled_cfg else "DISABLED"),
                "level": "live" if observer_running else ("warn" if observer_enabled_cfg else "off"),
            },
            "sleep": {
                "state": "ASLEEP" if sleeping else "AWAKE",
                "level": "warn" if sleeping else "live",
            },
            "llm_providers": {
                "state": f"{len(configured_providers)} READY" if configured_providers else "UNSET",
                "level": "live" if configured_providers else "warn",
            },
            "broadcast": {
                "state": "ONLINE" if broadcast_group else "UNSET",
                "level": "live" if broadcast_group else "warn",
            },
            "notify": {
                "state": "READY" if notify_service else "UNSET",
                "level": "live" if notify_service else "warn",
            },
            "satellites": {
                "state": f"{sat_avail} / {sat_total}" if sat_total > 0 else "NONE",
                "level": "live" if sat_avail == sat_total and sat_total > 0 else ("warn" if sat_total > 0 else "off"),
            },
        }

        uptime_seconds = time.time() - _STARTUP_TS
        uptime_str = _format_uptime(uptime_seconds)

        # ── Config flags for settings panel ─────────────────────────────
        announcements_on = bool(_runtime_opt(hass, entry, "announcements_enabled", False))
        sentinel_on = bool(_runtime_opt(hass, entry, "sentinel_enabled", True))

        # Available notify services for phone notification dropdown
        notify_services = []
        try:
            for svc in hass.services.async_services().get("notify", {}):
                notify_services.append(f"notify.{svc}")
        except Exception:
            pass
        current_notify = str(_runtime_opt(hass, entry, CONF_NOTIFY_SERVICE, "") or "")

        result = {
            "status":         status,
            "version":        _INTEGRATION_VERSION,
            "meta": {
                "bedrooms":          len(bedroom_areas),
                "areas_monitored":   len(areas_list),
                "announcements_today": announcements_today,
                "est_cost":          _telemetry_est_cost(),
                "uptime":            uptime_str,
            },
            "dominant":       dominant,
            "areas":          areas_list,
            "sleep_reason":   sleep_reason if sleeping else None,
            "doorbell_training": doorbell_training,
            "doors":          _get_door_states(hass),
            "openings":       _get_opening_watch_states(hass),
            "lockdown":       _get_lockdown_status(),
            "intrusion":      _get_intrusion_status(),
            "knowledge":      knowledge_stats,
            "suggestions":    suggestions,
            "goals":          goals,
            "config": {
                # Preserve an explicitly-blank honorific (the owner wants no form
                # of address) — only fall back to the default when truly unset, so
                # the panel no longer snaps a cleared honorific back to "sir"
                # (#400 #8).
                "honorific": _honorific_payload(_runtime_opt(hass, entry, "honorific", None)),
                # #597: per-person, presence-aware form of address.
                "honorific_by_person": _runtime_opt(hass, entry, "honorific_by_person", {}) or {},
                # #717: shared vs per-person "people" memory topic.
                "people_topic_shared": bool(_runtime_opt(hass, entry, "people_topic_shared", True)),
                "honorific_require_sole_occupant":
                    bool(_runtime_opt(hass, entry, "honorific_require_sole_occupant", True)),
                # ── Config-flow parity (9.19.0): current values for the panel's
                # mirrored settings. Secrets (api keys, imap password) are never
                # surfaced here. ──
                "observer_quiet_start": quiet_start,
                "observer_quiet_end": quiet_end,
                # Antigravity delegated backend configuration. Never expose its
                # API key through panel readback; credentials remain in secrets.yaml.
                "antigravity_enabled": bool(_runtime_opt(hass, entry, "antigravity_enabled", False)),
                "antigravity_model": str(_runtime_opt(hass, entry, "antigravity_model", "gemini-4-hydrogen") or "gemini-4-hydrogen"),
                "antigravity_workspace": str(_runtime_opt(hass, entry, "antigravity_workspace", "") or ""),
                # Claude / OpenAI delegated backends (same posture as Antigravity:
                # API keys stay in secrets.yaml and are never echoed back).
                "claude_backend_enabled": bool(_runtime_opt(hass, entry, "claude_backend_enabled", False)),
                "claude_backend_model": str(_runtime_opt(hass, entry, "claude_backend_model", "sonnet") or "sonnet"),
                "claude_backend_workspace": str(_runtime_opt(hass, entry, "claude_backend_workspace", "") or ""),
                "openai_backend_enabled": bool(_runtime_opt(hass, entry, "openai_backend_enabled", False)),
                "openai_backend_model": str(_runtime_opt(hass, entry, "openai_backend_model", "gpt-5.1") or "gpt-5.1"),
                "openai_backend_workspace": str(_runtime_opt(hass, entry, "openai_backend_workspace", "") or ""),
                "bedroom_areas": list(bedroom_areas or []),
                # Presence & Sleep state bindings (panel pickers). Surfaced so the
                # chips reflect the owner's picks on re-render. Empty = automatic.
                "presence_home_entities": list(_runtime_opt(hass, entry, "presence_home_entities", []) or []),
                "sleep_asleep_entities": list(_runtime_opt(hass, entry, "sleep_asleep_entities", []) or []),
                "sleep_awake_entities": list(_runtime_opt(hass, entry, "sleep_awake_entities", []) or []),
                "broadcast_group": broadcast_group,
                # Follow-you entity allowlists (empty = every light/speaker in the
                # room). Surfaced so the panel control reflects the owner's picks.
                "follow_lights": list(_runtime_opt(hass, entry, "follow_lights", []) or []),
                "follow_speakers": list(_runtime_opt(hass, entry, "follow_speakers", []) or []),
                # Lights excluded from the room-to-room follow (never auto on/off),
                # but still controllable on command. Surfaced for the panel picker.
                "follow_exclude_lights": list(_runtime_opt(hass, entry, "follow_exclude_lights", []) or []),
                # How often presence-follow re-checks (seconds) — owner-tunable tick.
                "presence_follow_interval": _runtime_opt(hass, entry, "presence_follow_interval", 3),
                # Opt-in (default off): keep turning off interior lights that come
                # on while the house is empty, not just once when everyone leaves.
                "presence_follow_away_sweep": bool(_runtime_opt(hass, entry, "presence_follow_away_sweep", False)),
                # Database retention / storage + document watch folders. These are
                # panel-writable and the panel reads them back here to show the
                # current value; without this they snapped back to blank on every
                # re-render even though the save worked (defaults match the backend:
                # __init__ retention 90/0, empty storage path, documents.py folders).
                "db_retention_days": _runtime_opt(hass, entry, "db_retention_days", 90),
                "db_source_retention_days": _runtime_opt(hass, entry, "db_source_retention_days", 0),
                "db_storage_path": str(_runtime_opt(hass, entry, "db_storage_path", "") or ""),
                "document_watch_folders": _runtime_opt(hass, entry, "document_watch_folders", "") or "",
                # ── Issue #400 settings ──
                # (arrival_greeting_enabled is surfaced once, with its canonical
                # opt-in default False, below — the earlier duplicate here that
                # emitted True was removed in the 9.166.0 panel settings audit.)
                "arrival_min_away_minutes": int(_runtime_opt(hass, entry, "arrival_min_away_minutes", 10) or 0),
                "quiet_hours_push_critical_only": bool(_runtime_opt(hass, entry, "quiet_hours_push_critical_only", False)),
                "presence_only_entities": list(_runtime_opt(hass, entry, "presence_only_entities", []) or []),
                "proactive_questions_interactive": bool(_runtime_opt(hass, entry, "proactive_questions_interactive", True)),
                "directive_preset": str(_runtime_opt(hass, entry, "directive_preset", _DEF_DIR_PRESET)
                                        or _DEF_DIR_PRESET),
                # Strip so a directive that is only whitespace (an accidental
                # lone space saved once can't otherwise be erased, #542) shows as
                # empty in the panel — and matches get_directive, which already
                # ignores a blank custom directive.
                "directive": str(_runtime_opt(hass, entry, "directive", "") or "").strip(),
                "directive_presets": list(_DIR_PRESETS.keys()),
                "use_hass_api": bool(_runtime_opt(hass, entry, "use_hass_api", True)),
                "extra_llm_apis": _as_csv(_runtime_opt(hass, entry, "extra_llm_apis", [])),
                "identity_enabled": bool(_runtime_opt(hass, entry, "identity_enabled", True)),
                "identity_voice_fingerprint": bool(_runtime_opt(hass, entry, "identity_voice_fingerprint", False)),
                "voice_recognition_source": str(_runtime_opt(hass, entry, "voice_recognition_source", "") or ""),
                "voice_recognition_auto_enroll": bool(_runtime_opt(hass, entry, "voice_recognition_auto_enroll", True)),
                "voice_recognition_local": _as_bool(_runtime_opt(hass, entry, "voice_recognition_local", False)),
                "voice_recognition_delegate_stt": str(_runtime_opt(hass, entry, "voice_recognition_delegate_stt", "") or ""),
                "imap_enabled": bool(_runtime_opt(hass, entry, "imap_enabled", False)),
                "imap_host": str(_runtime_opt(hass, entry, "imap_host", "") or ""),
                "imap_port": int(_runtime_opt(hass, entry, "imap_port", 993) or 993),
                "imap_user": str(_runtime_opt(hass, entry, "imap_user", "") or ""),
                "imap_folder": str(_runtime_opt(hass, entry, "imap_folder", "INBOX") or "INBOX"),
                "imap_ssl": bool(_runtime_opt(hass, entry, "imap_ssl", True)),
                "announcements_enabled": announcements_on,
                "announce_notify_only": bool(_runtime_opt(hass, entry, "announce_notify_only", False)),
                "sentinel_enabled": sentinel_on,
                "observer_enabled": observer_enabled_cfg,
                "pattern_learn_doors":     bool(_runtime_opt(hass, entry, "pattern_learn_doors", False)),
                "pattern_learn_presence":  bool(_runtime_opt(hass, entry, "pattern_learn_presence", False)),
                "pattern_learn_buttons":   bool(_runtime_opt(hass, entry, "pattern_learn_buttons", False)),
                "pattern_include_entities": _get_runtime_json(hass, entry, "pattern_include_entities", []),
                "excluded_entities": _get_runtime_json(hass, entry, "excluded_entities", []),
                "excluded_domains": _get_runtime_json(hass, entry, "excluded_domains", []),
                "excluded_labels": _get_runtime_json(hass, entry, "excluded_labels", []),
                "control_read_only": _as_bool(_runtime_opt(hass, entry, "control_read_only", False)),
                "block_control_entities": _get_runtime_json(hass, entry, "block_control_entities", []),
                "block_control_domains": _get_runtime_json(hass, entry, "block_control_domains", []),
                "block_control_labels": _get_runtime_json(hass, entry, "block_control_labels", []),
                "available_labels": _available_labels(hass),
                "cognition_enabled": bool(_runtime_opt(hass, entry, "cognition_enabled", True)),
                "friday_automator": bool(_runtime_opt(hass, entry, "friday_automator", False)),
                "proximity_volume": bool(_runtime_opt(hass, entry, "proximity_volume", True)),
                "host_telemetry": bool(_runtime_opt(hass, entry, "host_telemetry", True)),
                "camera_auto_analyze": bool(_runtime_opt(hass, entry, "camera_auto_analyze", True)),
                "camera_auto_analyze_motion": bool(_runtime_opt(hass, entry, "camera_auto_analyze_motion", False)),
                "camera_motion_vision": bool(_runtime_opt(hass, entry, "camera_motion_vision", False)),
                "camera_important_only": bool(_runtime_opt(hass, entry, "camera_important_only", True)),
                "camera_alert_level": (
                    str(_runtime_opt(hass, entry, "camera_alert_level", "") or "")
                    or ("all" if _runtime_opt(hass, entry, "camera_important_only", True) is False else "urgent")
                ),
                "camera_property_scope_only": bool(_runtime_opt(hass, entry, "camera_property_scope_only", True)),
                "package_detection": bool(_runtime_opt(hass, entry, "package_detection", True)),
                "visitor_learning": bool(_runtime_opt(hass, entry, "visitor_learning", True)),
                "rich_reasoning": bool(_runtime_opt(hass, entry, "rich_reasoning", False)),
                "direct_reasoning": bool(_runtime_opt(hass, entry, "direct_reasoning", False)),
                "light_control_enabled": bool(_runtime_opt(hass, entry, "light_control_enabled", True)),
                "appliance_power_guessing": bool(_runtime_opt(hass, entry, "appliance_power_guessing", False)),
                "departure_alerts_enabled": bool(_runtime_opt(hass, entry, "departure_alerts_enabled", True)),
                "departure_require_location": bool(_runtime_opt(hass, entry, "departure_require_location", True)),
                "routine_alerts_enabled": bool(_runtime_opt(hass, entry, "routine_alerts_enabled", True)),
                "door_window_alerts_enabled": bool(_runtime_opt(hass, entry, "door_window_alerts_enabled", True)),
                "arrival_push_enabled": bool(_runtime_opt(hass, entry, "arrival_push_enabled", False)),
                "autonomy_enforce": bool(_runtime_opt(hass, entry, "autonomy_enforce", False)),
                "departure_lead_minutes": _runtime_opt(hass, entry, "departure_lead_minutes", 30),
                "departure_origin_entity": str(_runtime_opt(hass, entry, "departure_origin_entity", "") or ""),
                "departure_osrm_url": str(_runtime_opt(hass, entry, "departure_osrm_url", "") or ""),
                "departure_nominatim_url": str(_runtime_opt(hass, entry, "departure_nominatim_url", "") or ""),
                "departure_local_only": bool(_runtime_opt(hass, entry, "departure_local_only", False)),
                "commute_travel_enabled": bool(_runtime_opt(hass, entry, "commute_travel_enabled", False)),
                "departure_travel_sensor": str(_runtime_opt(hass, entry, "departure_travel_sensor", "") or ""),
                "driving_mode_enabled": bool(_runtime_opt(hass, entry, "driving_mode_enabled", False)),
                "driving_notify_briefings": bool(_runtime_opt(hass, entry, "driving_notify_briefings", True)),
                "driving_notify_travel": bool(_runtime_opt(hass, entry, "driving_notify_travel", True)),
                "driving_notify_security": bool(_runtime_opt(hass, entry, "driving_notify_security", True)),
                "driving_suppress_home_audio": bool(_runtime_opt(hass, entry, "driving_suppress_home_audio", True)),
                "driving_car_sensor": str(_runtime_opt(hass, entry, "driving_car_sensor", "") or ""),
                "identity_min_confidence": _runtime_opt(hass, entry, "identity_min_confidence", 0.45),
                "ollama_num_ctx": _runtime_opt(hass, entry, "ollama_num_ctx", 8192),
                "ollama_keep_alive": str(_runtime_opt(hass, entry, "ollama_keep_alive", "30m") or "30m"),
                "fast_chat_enabled": bool(_runtime_opt(hass, entry, "fast_chat_enabled", False)),
                "streaming_reply": bool(_runtime_opt(hass, entry, "streaming_reply", False)),
                "barge_in": bool(_runtime_opt(hass, entry, "barge_in", False)),
                "sms_owner_enabled": _as_bool(_runtime_opt(hass, entry, "sms_owner_enabled", False)),
                "sms_inbound_enabled": _as_bool(_runtime_opt(hass, entry, "sms_inbound_enabled", False)),
                "sms_owner_number": str(_runtime_opt(hass, entry, "sms_owner_number", "") or ""),
                "sms_allowed_numbers": _runtime_opt(hass, entry, "sms_allowed_numbers", "") or "",
                "sms_transport_ready": _sms_transport_ready(hass),
                "proactive_comms": _as_bool(_runtime_opt(hass, entry, "proactive_comms", False)),
                "answer_calls_enabled": _as_bool(_runtime_opt(hass, entry, "answer_calls_enabled", False)),
                "answer_calls_allow_info": _as_bool(_runtime_opt(hass, entry, "answer_calls_allow_info", False)),
                "answer_calls_allow_control": _as_bool(_runtime_opt(hass, entry, "answer_calls_allow_control", False)),
                "confirm_push_actions": _as_bool(_runtime_opt(hass, entry, "confirm_push_actions", False)),
                "restrict_agent_to_exposed_entities": _as_bool(_runtime_opt(hass, entry, "restrict_agent_to_exposed_entities", False)),
                "sip_enabled": _as_bool(_runtime_opt(hass, entry, "sip_enabled", False)),
                "sip_call_service": str(_runtime_opt(hass, entry, "sip_call_service", "") or ""),
                "sip_server": str(_runtime_opt(hass, entry, "sip_server", "") or ""),
                "sip_username": str(_runtime_opt(hass, entry, "sip_username", "") or ""),
                "sip_from": str(_runtime_opt(hass, entry, "sip_from", "") or ""),
                "sip_contacts": _get_runtime_json(hass, entry, "sip_contacts", {}),
                "sip_call_number_field": str(_runtime_opt(hass, entry, "sip_call_number_field", "") or ""),
                "sip_call_message_field": str(_runtime_opt(hass, entry, "sip_call_message_field", "") or ""),
                "sip_call_caller_id_field": str(_runtime_opt(hass, entry, "sip_call_caller_id_field", "") or ""),
                "sip_call_extra": _get_runtime_json(hass, entry, "sip_call_extra", {}),
                "sip_call_send_voice": _sip_send_voice(hass),
                "sip_call_tts_entity_field": str(_runtime_opt(hass, entry, "sip_call_tts_entity_field", "") or ""),
                "sip_call_voice_field": str(_runtime_opt(hass, entry, "sip_call_voice_field", "") or ""),
                "sip_call_language_field": str(_runtime_opt(hass, entry, "sip_call_language_field", "") or ""),
                "sip_call_tts_engine": str(_runtime_opt(hass, entry, "sip_call_tts_engine", "") or ""),
                "sip_call_tts_language": str(_runtime_opt(hass, entry, "sip_call_tts_language", "") or ""),
                "sip_call_tts_voice": str(_runtime_opt(hass, entry, "sip_call_tts_voice", "") or ""),
                "sip_password_set": _as_bool(_runtime_opt(hass, entry, "sip_password_set", False)),
                "sip_transport_ready": _sip_transport_ready(hass),
                "visual_output": bool(_runtime_opt(hass, entry, "visual_output", False)),
                "lists_enabled": _as_bool(_runtime_opt(hass, entry, "lists_enabled", True)),
                "timers_enabled": _as_bool(_runtime_opt(hass, entry, "timers_enabled", True)),
                "upkeep_watch": _as_bool(_runtime_opt(hass, entry, "upkeep_watch", True)),
                "soak_restart_tolerant": _as_bool(_runtime_opt(hass, entry, "soak_restart_tolerant", True), True),
                "upkeep_battery_threshold": _runtime_opt(hass, entry, "upkeep_battery_threshold", 20),
                "upkeep_unavailable_hours": _runtime_opt(hass, entry, "upkeep_unavailable_hours", 24),
                "upkeep_backup_max_days": _runtime_opt(hass, entry, "upkeep_backup_max_days", 7),
                "call_announcer_enabled": _as_bool(_runtime_opt(hass, entry, "call_announcer_enabled", False)),
                "call_announce_sensors": _runtime_opt(hass, entry, "call_announce_sensors", []) or [],
                "call_announce_urgent": _runtime_opt(hass, entry, "call_announce_urgent", []) or [],
                "call_announce_caller_attribute": str(_runtime_opt(hass, entry, "call_announce_caller_attribute", "") or ""),
                "visitor_dialogue_enabled": _as_bool(_runtime_opt(hass, entry, "visitor_dialogue_enabled", False)),
                "interpreter_enabled": _as_bool(_runtime_opt(hass, entry, "interpreter_enabled", False)),
                "interpreter_timeout_s": _runtime_opt(hass, entry, "interpreter_timeout_s", 180),
                "home_admin_write_enabled": _as_bool(_runtime_opt(hass, entry, "home_admin_write_enabled", False)),
                "escalation_enabled": _as_bool(_runtime_opt(hass, entry, "escalation_enabled", False)),
                "escalation_step_seconds": _runtime_opt(hass, entry, "escalation_step_seconds", 120),
                "escalation_max_rounds": _runtime_opt(hass, entry, "escalation_max_rounds", 3),
                "emergency_contacts": _runtime_opt(hass, entry, "emergency_contacts", []),
                "wellness_enabled": _as_bool(_runtime_opt(hass, entry, "wellness_enabled", False)),
                "wellness_morning_check": _as_bool(_runtime_opt(hass, entry, "wellness_morning_check", False)),
                "wellness_morning_time": str(_runtime_opt(hass, entry, "wellness_morning_time", "10:00") or "10:00"),
                "wellness_morning_since": str(_runtime_opt(hass, entry, "wellness_morning_since", "00:00") or "00:00"),
                "wellness_room_limits": _runtime_opt(hass, entry, "wellness_room_limits", {}),
                "wellness_response_seconds": _runtime_opt(hass, entry, "wellness_response_seconds", 300),
                "wellness_suppress_when_away": _as_bool(_runtime_opt(hass, entry, "wellness_suppress_when_away", True)),
                "wellness_suppress_with_guests": _as_bool(_runtime_opt(hass, entry, "wellness_suppress_with_guests", True)),
                "photo_chat_enabled": _as_bool(_runtime_opt(hass, entry, "photo_chat_enabled", True)),
                "network_awareness_enabled": _as_bool(_runtime_opt(hass, entry, "network_awareness_enabled", False)),
                "network_finding_entities": _runtime_opt(hass, entry, "network_finding_entities", []),
                "network_finding_prefix": str(_runtime_opt(hass, entry, "network_finding_prefix", "sentinel") or "sentinel"),
                "camera_events_enabled": _as_bool(_runtime_opt(hass, entry, "camera_events_enabled", False)),
                "camera_event_entities": _runtime_opt(hass, entry, "camera_event_entities", []),
                "camera_event_dedup_seconds": _runtime_opt(hass, entry, "camera_event_dedup_seconds", 120),
                "robot_area_guard_enabled": _as_bool(_runtime_opt(hass, entry, "robot_area_guard_enabled", True)),
                "robot_alerts_enabled": _as_bool(_runtime_opt(hass, entry, "robot_alerts_enabled", False)),
                "robot_clean_when_away": _as_bool(_runtime_opt(hass, entry, "robot_clean_when_away", False)),
                "workshop_alerts_enabled": _as_bool(_runtime_opt(hass, entry, "workshop_alerts_enabled", False)),
                "workshop_camera_check": _as_bool(_runtime_opt(hass, entry, "workshop_camera_check", True)),
                "workshop_printer_entities": _runtime_opt(hass, entry, "workshop_printer_entities", []),
                "car_status_enabled": _as_bool(_runtime_opt(hass, entry, "car_status_enabled", True)),
                "car_preconditioning_enabled": _as_bool(_runtime_opt(hass, entry, "car_preconditioning_enabled", False)),
                "car_precondition_lead_minutes": _runtime_opt(hass, entry, "car_precondition_lead_minutes", 10),
                "car_entities": _runtime_opt(hass, entry, "car_entities", []),
                "whatif_enabled": _as_bool(_runtime_opt(hass, entry, "whatif_enabled", True)),
                "whatif_min_hours": _runtime_opt(hass, entry, "whatif_min_hours", 48),
                "whatif_indoor_entity": _runtime_opt(hass, entry, "whatif_indoor_entity", []),
                "whatif_outdoor_entity": _runtime_opt(hass, entry, "whatif_outdoor_entity", []),
                "ai_task_enabled": _as_bool(_runtime_opt(hass, entry, "ai_task_enabled", False)),
                "ai_task_image_provider": str(_runtime_opt(hass, entry, "ai_task_image_provider", "") or ""),
                "fast_model": str(_runtime_opt(hass, entry, "fast_model", "") or ""),
                "fast_provider": str(_runtime_opt(hass, entry, "fast_provider", "") or ""),
                "fast_chat_max_complexity": _runtime_opt(hass, entry, "fast_chat_max_complexity", 70),
                "memory_threading_enabled": bool(_runtime_opt(hass, entry, "memory_threading_enabled", True)),
                "memory_threading_hours": _runtime_opt(hass, entry, "memory_threading_hours", 48),
                "memory_threading_max": _runtime_opt(hass, entry, "memory_threading_max", 12),
                "continued_conversation_enabled": bool(_runtime_opt(hass, entry, "continued_conversation_enabled", True)),
                "continued_conversation_follow_up": bool(_runtime_opt(hass, entry, "continued_conversation_follow_up", False)),
                "continued_conversation_speaker_reopen": bool(_runtime_opt(hass, entry, "continued_conversation_speaker_reopen", True)),
                "continued_conversation_multi_satellite": bool(_runtime_opt(hass, entry, "continued_conversation_multi_satellite", False)),
                "observer_group_debounce": _runtime_opt(hass, entry, "observer_group_debounce", 90),
                "adaptive_interruption_budget": bool(_runtime_opt(hass, entry, "adaptive_interruption_budget", False)),
                "adaptive_suggestion_threshold": bool(_runtime_opt(hass, entry, "adaptive_suggestion_threshold", False)),
                "adaptive_cognition_threshold": bool(_runtime_opt(hass, entry, "adaptive_cognition_threshold", False)),
                "tts_use_ha_voice": bool(_runtime_opt(hass, entry, "tts_use_ha_voice", False)),
                "narrate_whereabouts": bool(_runtime_opt(hass, entry, "narrate_whereabouts", False)),
                "arrival_greeting_enabled": bool(_runtime_opt(hass, entry, "arrival_greeting_enabled", False)),
                "proactive_arrival_briefing_enabled": bool(_runtime_opt(hass, entry, "proactive_arrival_briefing_enabled", False)),
                "arrival_greeting_doors": _get_runtime_json(hass, entry, "arrival_greeting_doors", []),
                "arrival_greeting_start": str(_runtime_opt(hass, entry, "arrival_greeting_start", "") or ""),
                "arrival_greeting_end": str(_runtime_opt(hass, entry, "arrival_greeting_end", "") or ""),
                "arrival_greeting_cooldown_min": _runtime_opt(hass, entry, "arrival_greeting_cooldown_min", 30),
                "pattern_learn_motion": bool(_runtime_opt(hass, entry, "pattern_learn_motion", False)),
                "suggest_garage_confirmation": bool(_runtime_opt(hass, entry, "suggest_garage_confirmation", False)),
                "operational_mode_auto": bool(_runtime_opt(hass, entry, "operational_mode_auto", True)),
                "lab_areas": _runtime_opt(hass, entry, "lab_areas", []) or [],
                "movie_area": str(_runtime_opt(hass, entry, "movie_area", "") or ""),
                "movie_media_player": str(_runtime_opt(hass, entry, "movie_media_player", "") or ""),
                "movie_dim_pct": int(_runtime_opt(hass, entry, "movie_dim_pct", 15) or 15),
                "llm_base_url": str(_runtime_opt(hass, entry, "llm_base_url", "") or ""),
                "custom_base_url": str(_runtime_opt(hass, entry, "custom_base_url", "") or ""),
                "ollama_base_url": str(_runtime_opt(hass, entry, "ollama_base_url", "") or ""),
                "notify_service": current_notify,
                "notify_services_available": notify_services,
                "onboarding": _get_onboarding_state(hass, entry, current_notify),
                "sentinel_rules": _get_sentinel_rules(),
                "disabled_sentinel_rules": _get_disabled_rules(hass, entry),
                "observer_stats": observer_stats,
                "lockdown": _get_lockdown_status(),
                "appliances": _get_appliance_status(),
                "appliance_profile": _get_runtime_json(hass, entry, "appliance_profile", []),
                "appliance_announce_unknown": _runtime_opt(hass, entry, "appliance_announce_unknown", False),
                "memory_stats": memory_stats,
                "satellites": _get_satellites(hass),
                "cast_devices": _get_cast_devices(hass),
                "cameras": _get_cameras(hass),
                "camera_overrides": camera_overrides,
                "camera_names": camera_names,
                "camera_streams": camera_streams,
                "satellite_pairings": _get_runtime_json(hass, entry, "satellite_pairings", {}),
                "announcement_speakers": _get_runtime_json(hass, entry, "announcement_speakers", []),
                "floor_plan_rooms": _get_runtime_json(hass, entry, "floor_plan_rooms", {}),
                "floor_plan_bg": _get_runtime_json(hass, entry, "floor_plan_bg", {}),
                "floor_plan_bg_transform": _get_runtime_json(hass, entry, "floor_plan_bg_transform", {}),
                "floor_plan_sat": _get_runtime_json(hass, entry, "floor_plan_sat", {}),
                "geo_context": bool(_runtime_opt(hass, entry, "geo_context", True)),
                "door_mapping": _get_runtime_json(hass, entry, "door_mapping", {}),
                # AI model selection (provider + model per role) — for the
                # Settings "AI Models" section's live-fetched dropdowns.
                "configured_providers": configured_providers,
                "llm_provider":        str(_runtime_opt(hass, entry, "llm_provider", "groq") or "groq"),
                "model":               str(_runtime_opt(hass, entry, "model", "") or ""),
                "classifier_provider": str(_runtime_opt(hass, entry, "classifier_provider", "") or ""),
                "classifier_model":    str(_runtime_opt(hass, entry, "classifier_model", "") or ""),
                "reasoning_provider":  str(_runtime_opt(hass, entry, "reasoning_provider", "") or ""),
                "reasoning_model":     str(_runtime_opt(hass, entry, "reasoning_model", "") or ""),
                # Extended "thinking" on models that support it (Gemini/Gemma,
                # Ollama reasoning models). Vision defaults OFF — its small
                # per-call token budget can be exhausted by thinking alone,
                # leaving no answer (see llm_provider.GeminiProvider).
                "vision_thinking_enabled":    bool(_runtime_opt(hass, entry, "vision_thinking_enabled", False)),
                # Token budget used ONLY when the toggle above is on — a
                # thinking model spends part of it on internal reasoning
                # before the answer, so it needs more room than the tight
                # non-thinking defaults (220/300 tokens).
                "vision_thinking_max_tokens":    _runtime_opt(hass, entry, "vision_thinking_max_tokens", 1024),
                # Global minimum seconds between AUTOMATIC camera analyses (motion
                # / auto event reviews) — a throttle so frequent triggers don't
                # exhaust a provider's daily token budget. 0 = off (#421).
                "vision_min_interval":    _runtime_opt(hass, entry, "vision_min_interval", 0),
                "review_enabled":      bool(_runtime_opt(hass, entry, "review_enabled", False)),
                "review_provider":     str(_runtime_opt(hass, entry, "review_provider", "") or ""),
                "review_model":        str(_runtime_opt(hass, entry, "review_model", "") or ""),
                "vision_provider":     str(_runtime_opt(hass, entry, "vision_provider", "") or ""),
                "vision_model":        str(_runtime_opt(hass, entry, "vision_model", "") or ""),
                "camera_reasoning_provider": str(_runtime_opt(hass, entry, "camera_reasoning_provider", "") or ""),
                "camera_reasoning_model":    str(_runtime_opt(hass, entry, "camera_reasoning_model", "") or ""),
                # JARVIS Character & Research — these must be surfaced here or
                # the panel's selects snap back to their defaults on every
                # re-render even though the value was saved (v6.64.1 fix).
                "banter_level":         _runtime_opt(hass, entry, "banter_level", 1),
                "search_backend":       str(_runtime_opt(hass, entry, "search_backend", "duckduckgo") or "duckduckgo"),
                "searxng_url":          str(_runtime_opt(hass, entry, "searxng_url", "") or ""),
                "web_research_llm_fallback": bool(_runtime_opt(hass, entry, "web_research_llm_fallback", False)),
                "calendar_tight_gap_min": _runtime_opt(hass, entry, "calendar_tight_gap_min", 15),
                "recognition_source":   str(_runtime_opt(hass, entry, "recognition_source", "both") or "both"),
                "llm_face_recognition": bool(_runtime_opt(hass, entry, "llm_face_recognition", False)),
                "llm_face_autotrain":   bool(_runtime_opt(hass, entry, "llm_face_autotrain", False)),
                "output_language":      str(_runtime_opt(hass, entry, "output_language", "") or ""),
                "voice_confirm_enabled": bool(_runtime_opt(hass, entry, "voice_confirm_enabled", False)),
                "voice_confirm_mode":   str(_runtime_opt(hass, entry, "voice_confirm_mode", "auto") or "auto"),
                "intrusion_response_timeout": _runtime_opt(hass, entry, "intrusion_response_timeout", 120),
                "intrusion_vision_confirm": bool(_runtime_opt(hass, entry, "intrusion_vision_confirm", True)),
                "intrusion_vision_veto": bool(_runtime_opt(hass, entry, "intrusion_vision_veto", True)),
                "intrusion_requires_confinement": bool(_runtime_opt(hass, entry, "intrusion_requires_confinement", False)),
                "intrusion_breach_only": bool(_runtime_opt(hass, entry, "intrusion_breach_only", True)),
                # Nighttime cover securing policy (issue #495): secure | all | off
                "nighttime_lockdown_covers": str(_runtime_opt(hass, entry, "nighttime_lockdown_covers", "secure") or "secure"),
                # Master opt-out for the whole autonomous nighttime sweep (#599)
                "nighttime_lockdown_enabled": bool(_runtime_opt(hass, entry, "nighttime_lockdown_enabled", True)),
                # Goals: kernel Plan authoritative over goal step state (H4b, 9.40.0)
                "goals_kernel_authoritative": bool(_runtime_opt(hass, entry, "goals_kernel_authoritative", True)),
                # ── Panel settings audit (9.166.0) ──────────────────────────────
                # Previously UI-less writable keys, now surfaced here so their new
                # panel controls reflect the stored value instead of snapping back
                # to a default on every re-render. Each default mirrors the key's
                # canonical backend reader (verified, not the audit doc's guesses).
                "opening_watch_enabled": bool(_runtime_opt(hass, entry, "opening_watch_enabled", False)),
                "opening_watch_interval_min": int(_runtime_opt(hass, entry, "opening_watch_interval_min", 30) or 30),
                "briefing_include_presence": bool(_runtime_opt(hass, entry, "briefing_include_presence", True)),
                "cognition_threshold": _runtime_opt(hass, entry, "cognition_threshold", 0.6),
                "observer_proactive": bool(_runtime_opt(hass, entry, "observer_proactive", True)),
                "pattern_min_occurrences": int(_runtime_opt(hass, entry, "pattern_min_occurrences", 4) or 4),
                "pattern_confidence": _runtime_opt(hass, entry, "pattern_confidence", 0.55),
                "outdoor_areas": _get_runtime_json(hass, entry, "outdoor_areas", []),
                "outdoor_entities": _get_runtime_json(hass, entry, "outdoor_entities", []),
                "indoor_entities": _get_runtime_json(hass, entry, "indoor_entities", []),
                "intrusion_inward_depth": int(_runtime_opt(hass, entry, "intrusion_inward_depth", 2) or 2),
                "intrusion_spread_zones": int(_runtime_opt(hass, entry, "intrusion_spread_zones", 2) or 2),
                "intrusion_require_corroboration": bool(_runtime_opt(hass, entry, "intrusion_require_corroboration", True)),
                "lockdown_auto_on_arm": bool(_runtime_opt(hass, entry, "lockdown_auto_on_arm", True)),
                "hazard_disaster_radius_km": _runtime_opt(hass, entry, "hazard_disaster_radius_km", 300.0),
                "energy_mode_bump": _get_runtime_json(hass, entry, "energy_mode_bump", []),
                "call_integration_domains": str(_runtime_opt(hass, entry, "call_integration_domains", "") or ""),
                "embed_model": str(_runtime_opt(hass, entry, "embed_model", "nomic-embed-text") or "nomic-embed-text"),
                "embed_base_url": str(_runtime_opt(hass, entry, "embed_base_url", "") or ""),
                "voice_confirm_entities": _get_runtime_json(hass, entry, "voice_confirm_entities", []),
                "satellite_audio_out": _get_runtime_json(hass, entry, "satellite_audio_out", {}),
                "satellite_start_action": _get_runtime_json(hass, entry, "satellite_start_action", {}),
                "voice_local_trust_threshold": _runtime_opt(hass, entry, "voice_local_trust_threshold", 0.75),
                "voice_local_guess_threshold": _runtime_opt(hass, entry, "voice_local_guess_threshold", 0.55),
                "voice_local_min_samples": int(_runtime_opt(hass, entry, "voice_local_min_samples", 2) or 2),
                "biometric_entities": _get_runtime_json(hass, entry, "biometric_entities", {}),
                "custom_modes": _get_runtime_json(hass, entry, "custom_modes", {}),
                "ollama_keep_warm": bool(_runtime_opt(hass, entry, "ollama_keep_warm", True)),
                "tts_engine": str(_runtime_opt(hass, entry, "tts_engine", "auto") or "auto"),
                "tts_premium_engine": str(_runtime_opt(hass, entry, "tts_premium_engine", "") or ""),
                "tts_premium_contexts": _get_runtime_json(hass, entry, "tts_premium_contexts", []),
                "appliance_sensors": _get_runtime_json(hass, entry, "appliance_sensors", {}),
                # ── end panel settings audit (9.166.0) ──────────────────────────
                # ── Two-way camera audio (talk half, #552, 9.167.0) ──
                "camera_audio_enabled": bool(_runtime_opt(hass, entry, "camera_audio_enabled", False)),
                "go2rtc_base_url": str(_runtime_opt(hass, entry, "go2rtc_base_url", "") or ""),
                "camera_backchannel_map": _get_runtime_json(hass, entry, "camera_backchannel_map", {}),
                "camera_backchannel_groups": _get_runtime_json(hass, entry, "camera_backchannel_groups", {}),
                "camera_listen_enabled": bool(_runtime_opt(hass, entry, "camera_listen_enabled", False)),
                "camera_listen_source": _get_runtime_json(hass, entry, "camera_listen_source", {}),
                "camera_listen_stt": str(_runtime_opt(hass, entry, "camera_listen_stt", "") or ""),
                # Scheduled briefings (v6.78.0)
                "briefing_morning_enabled": bool(_runtime_opt(hass, entry, "briefing_morning_enabled", False)),
                "briefing_evening_enabled": bool(_runtime_opt(hass, entry, "briefing_evening_enabled", False)),
                "briefing_morning_time": _runtime_opt(hass, entry, "briefing_morning_time", "07:30"),
                "briefing_evening_time": _runtime_opt(hass, entry, "briefing_evening_time", "19:30"),
                "briefing_weekend_separate": bool(_runtime_opt(hass, entry, "briefing_weekend_separate", False)),
                "briefing_morning_time_weekend": str(_runtime_opt(hass, entry, "briefing_morning_time_weekend", "") or ""),
                "briefing_evening_time_weekend": str(_runtime_opt(hass, entry, "briefing_evening_time_weekend", "") or ""),
                "briefing_require_home": bool(_runtime_opt(hass, entry, "briefing_require_home", True)),
                "briefing_include_weather": bool(_runtime_opt(hass, entry, "briefing_include_weather", True)),
                "briefing_include_calendar": bool(_runtime_opt(hass, entry, "briefing_include_calendar", True)),
                "briefing_include_events": bool(_runtime_opt(hass, entry, "briefing_include_events", True)),
                "briefing_include_energy": bool(_runtime_opt(hass, entry, "briefing_include_energy", True)),
                "briefing_include_hazards": bool(_runtime_opt(hass, entry, "briefing_include_hazards", True)),
                # Hazard monitor controls — same read-back requirement (v6.71.0)
                "hazard_monitor_enabled": bool(_runtime_opt(hass, entry, "hazard_monitor_enabled", False)),
                "hazard_lat":             _runtime_opt(hass, entry, "hazard_lat", ""),
                "hazard_lon":             _runtime_opt(hass, entry, "hazard_lon", ""),
                "hazard_quakes_on":       bool(_runtime_opt(hass, entry, "hazard_quakes_on", True)),
                "hazard_weather_on":      bool(_runtime_opt(hass, entry, "hazard_weather_on", True)),
                "hazard_disasters_on":    bool(_runtime_opt(hass, entry, "hazard_disasters_on", True)),
                "hazard_quake_radius_km": _runtime_opt(hass, entry, "hazard_quake_radius_km", 300),
                "hazard_quake_min_mag":   _runtime_opt(hass, entry, "hazard_quake_min_mag", 2.5),
                # Residence model detail controls — same read-back requirement:
                # these save fine but reset on re-render unless surfaced here.
                "residence_style":      str(_runtime_opt(hass, entry, "residence_style", "cape_cod") or "cape_cod"),
                "home_attached":        str(_runtime_opt(hass, entry, "home_attached", "") or ""),
                "home_roof":            str(_runtime_opt(hass, entry, "home_roof", "") or ""),
                "floor_plan_sqft":      _runtime_opt(hass, entry, "floor_plan_sqft", ""),
                "floor_plan_units":     str(_runtime_opt(hass, entry, "floor_plan_units", "imperial") or "imperial"),
                "floor_plan_elements":  _get_runtime_json(hass, entry, "floor_plan_elements", {}),
                "floor_plan_cameras":   _get_runtime_json(hass, entry, "floor_plan_cameras", {}),
                "floor_plan_entities":  _get_runtime_json(hass, entry, "floor_plan_entities", {}),
                "floor_plan_bg_opacity": _runtime_opt(hass, entry, "floor_plan_bg_opacity", ""),
                "floor_plan_property":  _get_runtime_json(hass, entry, "floor_plan_property", {}),
                "weather3d_forecast_scrubber": bool(_runtime_opt(hass, entry, "weather3d_forecast_scrubber", True)),
                "weather3d_sun_shadows":       bool(_runtime_opt(hass, entry, "weather3d_sun_shadows", True)),
                "weather3d_weather_entity":    _runtime_opt(hass, entry, "weather3d_weather_entity", []),
                "weather3d_cloud_sensor":      _runtime_opt(hass, entry, "weather3d_cloud_sensor", []),
                "weather3d_precip_sensor":     _runtime_opt(hass, entry, "weather3d_precip_sensor", []),
                "weather3d_wind_sensor":       _runtime_opt(hass, entry, "weather3d_wind_sensor", []),
                "weather3d_illuminance_sensor": _runtime_opt(hass, entry, "weather3d_illuminance_sensor", []),
                "home_context_max_entities": _int_opt(hass, entry, "home_context_max_entities", 15),
                "ui_language": _runtime_opt(hass, entry, "ui_language", "auto"),
                "disabled_cameras":     _get_runtime_json(hass, entry, "disabled_cameras", []),
                "home_stories":         _runtime_opt(hass, entry, "home_stories", "1.5"),
                "has_basement":         _runtime_opt(hass, entry, "has_basement", True),
                "dormers_front":        _runtime_opt(hass, entry, "dormers_front", 2),
                "dormers_rear":         _runtime_opt(hass, entry, "dormers_rear", 1),
                "garage_bays":          _runtime_opt(hass, entry, "garage_bays", 3),
                "chimney_side":         str(_runtime_opt(hass, entry, "chimney_side", "right") or "right"),
                "chimney_count":        _runtime_opt(hass, entry, "chimney_count", 1),
                "basement_entrance":    str(_runtime_opt(hass, entry, "basement_entrance", "bulkhead") or "bulkhead"),
                "home_bedrooms":        _runtime_opt(hass, entry, "home_bedrooms", ""),
                "home_bathrooms":       _runtime_opt(hass, entry, "home_bathrooms", ""),
            },
        }
        connection.send_result(msg["id"], result)
    except Exception as exc:
        _LOGGER.exception("ws_get_panel_data failed: %s", exc)
        connection.send_error(msg["id"], "panel_data_failed", str(exc))


def _format_uptime(seconds: float) -> str:
    """'2d 14h' / '14h 22m' / '42m 10s' format."""
    seconds = int(seconds)
    d, r = divmod(seconds, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    if d > 0:
        return f"{d}d {h}h"
    if h > 0:
        return f"{h}h {m}m"
    if m > 0:
        return f"{m}m {s}s"
    return f"{s}s"


def _telemetry_est_cost() -> str:
    """Session LLM spend estimate for the status panel, or the "—" placeholder.

    Thin delegate to ``llm_provider.telemetry_est_cost`` (TC4 enforce), which
    owns the kernel ``summarize`` read, the enforce kill-switch and the fail-safe
    formatting. Wrapped once more here so the panel never raises.
    """
    try:
        from . import llm_provider

        return llm_provider.telemetry_est_cost()
    except Exception:  # noqa: BLE001 - observe-only panel figure, never fatal
        return "—"


def _get_announcements_today() -> int:
    """Get today's spoken announcement count from DB. Returns 0 on error."""
    try:
        from .database import get_activity_count_today
        return get_activity_count_today()
    except Exception:
        return 0


def _door_entity_open(state_obj) -> bool:
    """Back-compat shim — door open logic now lives in door_state.py."""
    from . import door_state
    return door_state.entity_is_open(state_obj)


def _get_door_states(hass: HomeAssistant) -> dict:
    """
    Open/closed state of the home's doors for the Residence 3D model. Reads the
    explicit ``door_mapping`` (slot -> entity_id) the user set on the Residence
    tab, then delegates to door_state.get_door_states which honours it and
    auto-detects the rest. Never raises.
    """
    try:
        from . import door_state
        entry = _get_entry(hass)
        mapping = _get_runtime_json(hass, entry, "door_mapping", {}) or {}
        return door_state.get_door_states(hass, mapping)
    except Exception:
        return {}


def _get_opening_watch_states(hass: HomeAssistant) -> dict:
    """Last vision-read open/closed state of each sensor-less opening the watch
    covers (#530), for the Home-view readout. ``enabled`` says whether the watch
    is on, so the panel distinguishes 'off' from 'nothing seen yet'. Each item
    carries a human 'age' since its last check. Never raises."""
    import time as _t
    try:
        from . import opening_watch
        now = _t.time()
        items = []
        for rec in opening_watch.get_states().values():
            ts = rec.get("ts") or 0
            items.append({
                "id": rec.get("id"),
                "label": rec.get("label") or rec.get("type") or "opening",
                "type": rec.get("type"),
                "room": rec.get("room") or "",
                "floor": rec.get("floor") or "",
                "state": rec.get("state") or "unknown",
                "camera": rec.get("camera") or "",
                "age": _format_duration((now - ts) if ts else None),
                "ts": ts,
            })
        # Open or unknown first (the ones worth a glance), then most recently seen.
        _rank = {"open": 0, "unknown": 1, "closed": 2}
        items.sort(key=lambda r: (_rank.get(r["state"], 1), -(r["ts"] or 0)))
        return {"enabled": bool(opening_watch.is_enabled(hass)), "items": items}
    except Exception:
        return {"enabled": False, "items": []}


def _get_doorbell_training() -> dict:
    """Doorbell training-dataset stats + the most recent analysed events, for
    the panel's Doorbell Training view. Never raises."""
    try:
        from . import doorbell_training
        return {
            "stats": doorbell_training.stats(),
            "recent": doorbell_training.load_events(limit=12),
        }
    except Exception:
        return {"stats": {"total": 0}, "recent": []}


def _get_suggestions() -> list[dict]:
    """Pending automation suggestions from the pattern engine, panel-shaped.
    Includes the EVIDENCE behind each one (v6.80.0) so review shows why.
    Never raises."""
    try:
        import json as _json
        from .pattern_analyzer import get_analyzer, explain_suggestion
        out = []
        for s in get_analyzer().get_pending_suggestions():
            ptype = s.get("pattern_type", "") or ""
            try:
                details = _json.loads(s.get("details") or "{}")
            except Exception:
                details = {}
            try:
                entities = _json.loads(s.get("entity_ids") or "[]")
            except Exception:
                entities = []
            count = s.get("pattern_count", 0) or 0
            why = explain_suggestion(ptype, details, count)
            out.append({
                "id": s.get("id"),
                "created": s.get("created", ""),
                "description": s.get("description", ""),
                "yaml": s.get("automation_yaml", ""),
                "confidence": round(float(s.get("confidence", 0) or 0), 2),
                "count": count,
                "pattern_type": ptype,
                "entities": entities,
                "why_headline": why.get("headline", ""),
                "evidence": why.get("evidence", []),
            })
        return out
    except Exception:
        return []


def _get_goals() -> list[dict]:
    """Active + recently closed goals, panel-shaped. Never raises."""
    try:
        from . import goals
        out = []
        for g in goals.recent(limit=20):
            steps = g.get("steps") or []
            done = sum(1 for s in steps if s.get("status") == "done")
            out.append({
                "id": g.get("id"),
                "title": g.get("title", ""),
                "outcome": g.get("outcome", ""),
                "status": g.get("status", "active"),
                "steps_done": done,
                "steps_total": len(steps),
                "steps": steps,
                "next_check_ts": g.get("next_check_ts", ""),
                "deadline_ts": g.get("deadline_ts"),
                "last_result": g.get("last_result", ""),
                "updated_ts": g.get("updated_ts", ""),
            })
        return out
    except Exception:
        return []


def _get_person_routines() -> dict:
    """Per-person learned routines from the pattern engine, grouped by
    person for the Memory panel. Never raises."""
    try:
        from .pattern_analyzer import get_analyzer
        rows = get_analyzer().get_person_patterns()
        grouped: dict[str, list[dict]] = {}
        for r in rows:
            person = r.get("person", "")
            if not person:
                continue
            grouped.setdefault(person, []).append({
                "id": r.get("id"),
                "pattern_type": r.get("pattern_type", ""),
                "description": r.get("description", ""),
                "confidence": round(float(r.get("confidence", 0) or 0), 2),
                "occurrences": r.get("occurrences", 0),
                "last_seen": r.get("last_seen", ""),
            })
        return grouped
    except Exception:
        return {}


def _downsample(vals: list[float], n: int) -> list[float]:
    """Evenly-spaced downsample to at most n points — a sparkline doesn't
    need every recorder sample, just the shape."""
    if len(vals) <= n or n <= 0:
        return vals
    step = len(vals) / n
    return [vals[int(i * step)] for i in range(n)]


async def _get_area_sparklines(hass: HomeAssistant, entity_map: dict[str, dict[str, Optional[str]]],
                                hours: float = 12.0, points: int = 20) -> dict:
    """Compact recent history for area-tile sparklines, keyed by area_id:
    {area_id: {"temp": [floats], "humidity": [floats]}}. entity_map is
    {area_id: {"temp": entity_id_or_None, "humidity": entity_id_or_None}}.

    v6.43.0 — the first use of HA's recorder in this integration. Pattern
    learning deliberately built its own telemetry (patterns.db) instead of
    depending on recorder, but that store explicitly excludes sensor/
    binary_sensor domains as noise — exactly the domains a temperature
    sparkline needs. Recorder is the right tool for this one job. Read-only,
    wrapped defensively throughout: recorder internals vary by HA version
    and this integration has no other code path exercising them.
    Never raises — an empty dict just means no sparklines this cycle.
    """
    entity_ids = sorted({eid for m in entity_map.values() for eid in m.values() if eid})
    if not entity_ids:
        return {}
    try:
        from datetime import timedelta
        from homeassistant.components.recorder import get_instance, history
        from homeassistant.util import dt as dt_util
    except Exception:
        return {}

    end = dt_util.utcnow()
    start = end - timedelta(hours=hours)

    def _fetch() -> dict:
        return history.get_significant_states(
            hass, start, end, entity_ids,
            minimal_response=True, no_attributes=True)

    try:
        raw = await get_instance(hass).async_add_executor_job(_fetch)
    except Exception as exc:
        _LOGGER.debug("sparkline history fetch failed: %s", exc)
        return {}
    if not raw:
        return {}

    def _series(eid: str) -> list[float]:
        vals: list[float] = []
        for s in (raw.get(eid) or []):
            # minimal_response mixes full State objects (first/last entry)
            # with plain {"state": ..., "last_changed": ...} dicts.
            raw_state = getattr(s, "state", None) if not isinstance(s, dict) else s.get("state")
            try:
                vals.append(float(raw_state))
            except (TypeError, ValueError):
                continue
        return _downsample(vals, points)

    out: dict = {}
    for area_id, m in entity_map.items():
        entry: dict = {}
        if m.get("temp"):
            v = _series(m["temp"])
            if v:
                entry["temp"] = v
        if m.get("humidity"):
            v = _series(m["humidity"])
            if v:
                entry["humidity"] = v
        if entry:
            out[area_id] = entry
    return out


def _get_sentinel_rules() -> list[dict]:
    """Return list of sentinel rule IDs and descriptions."""
    try:
        from .sentinel import DEFAULT_RULES
        return [{"id": r["id"], "desc": r.get("message", "")[:60]} for r in DEFAULT_RULES]
    except Exception:
        return []


def _get_disabled_rules(hass: HomeAssistant, entry) -> list[str]:
    """Return list of disabled sentinel rule IDs from runtime config."""
    if entry is None:
        return []
    data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    rc = data.get("runtime_config", {}) if isinstance(data, dict) else {}
    raw = rc.get("disabled_sentinel_rules", _entry_opt(entry, "disabled_sentinel_rules", "[]"))
    if isinstance(raw, list):
        return raw
    try:
        import json
        return json.loads(raw) if isinstance(raw, str) else []
    except Exception:
        return []


def _get_lockdown_status() -> dict:
    """Formal lockdown state for the panel."""
    try:
        from . import cognitive_core
        return cognitive_core.lockdown_status()
    except Exception:
        return {"active": False, "since": 0.0, "reason": "", "auto": False, "exempt_windows": 0}


def _get_intrusion_status() -> dict:
    """Active intrusion investigation (breach point + route) for the panel."""
    try:
        from . import cognitive_core
        return cognitive_core.intrusion_status()
    except Exception:
        return {"active": False, "confirmed": False}


def _get_knowledge_stats() -> dict:
    """Curated-knowledge summary (counts) for the panel."""
    try:
        from . import knowledge
        return knowledge.stats()
    except Exception:
        return {"total": 0, "by_kind": {}, "by_subject": {}}


def _get_appliance_status() -> dict:
    """Appliance monitor state — declared profile (with learned watts) and what
    JARVIS is currently tracking — for the Settings → Appliances panel."""
    try:
        from . import appliance_monitor
        st = appliance_monitor.status()
        return {
            "running": st.get("running", False),
            "profile": st.get("profile", []),
            "tracked_sensors": [
                {"entity": eid, "name": s.get("friendly_name", eid),
                 "appliance": s.get("appliance"), "phase": s.get("phase"),
                 "power_w": round(s.get("power_w", 0) or 0),
                 "discovery": s.get("discovery")}
                for eid, s in (st.get("sensors") or {}).items()
            ],
            "native": [
                {"entity": eid, "name": n.get("device_name", eid),
                 "appliance": n.get("appliance"), "state": n.get("current_state")}
                for eid, n in (st.get("native_appliances") or {}).items()
            ],
            "whole_home": bool(st.get("whole_home_delta")),
        }
    except Exception:
        return {"running": False, "profile": [], "tracked_sensors": [],
                "native": [], "whole_home": False}


def _get_reasoning_stats() -> dict:
    """Learned-reasoning cache + connectivity breaker stats for the panel."""
    out = {
        "learned_patterns": 0, "cloud_calls": 0, "local_decisions": 0,
        "local_rate": 0, "llm_breaker": "closed",
    }
    try:
        from . import reasoning_cache
        out.update(reasoning_cache.stats())
    except Exception:
        pass
    try:
        from . import connectivity
        st = connectivity.status()
        out["llm_breaker"] = st.get("state", "closed") if isinstance(st, dict) else "closed"
    except Exception:
        pass
    return out


def _get_observer_stats(recent=None, reasoning_stats=None) -> dict:
    """Return observer pipeline stats for the tuning dashboard."""
    try:
        from . import observer as obs
        from .database import get_recent_activity
        state = obs._STATE

        # Classifier calls in last hour
        now = time.time()
        calls_last_hour = sum(1 for ts in state.classifier_timestamps if ts > now - 3600) if hasattr(state, 'classifier_timestamps') else 0

        # Activity stats from DB
        if recent is None:
            recent = get_recent_activity(hours=24, limit=500)
        total_events = len(recent)
        spoken = sum(1 for e in recent if e.get("was_spoken"))
        flagged = sum(1 for e in recent if "flagged" in (e.get("message") or ""))
        dropped = sum(1 for e in recent if "not worth" in (e.get("message") or ""))

        try:
            from . import cognition as _cog
            cog_stats = _cog.stats()
        except Exception:
            cog_stats = {"entities_tracked": 0, "events_seen": 0, "anomalies_escalated": 0}

        try:
            from . import cognition as _cog2
            presence = _cog2.presence_status(state.hass) if getattr(state, "hass", None) else []
        except Exception:
            presence = []

        return {
            "running": state.running,
            "calls_last_hour": calls_last_hour,
            "rate_limit": obs._effective_rate_limit(),
            "events_24h": total_events,
            "flagged_24h": flagged,
            "dropped_24h": dropped,
            "spoken_24h": spoken,
            "cognition_enabled": obs._cognition_enabled(),
            "cognition_threshold": obs._cognition_threshold(),
            "cog_entities": cog_stats.get("entities_tracked", 0),
            "cog_events_seen": cog_stats.get("events_seen", 0),
            "cog_escalated": cog_stats.get("anomalies_escalated", 0),
            "cog_predictable": cog_stats.get("predictable", 0),
            "cog_routines": cog_stats.get("routines", 0),
            "cog_presence": cog_stats.get("presence_routines", 0),
            "presence": presence,
            **(reasoning_stats or _get_reasoning_stats()),
        }
    except Exception:
        return {"running": False, "calls_last_hour": 0, "rate_limit": 30,
                "events_24h": 0, "flagged_24h": 0, "dropped_24h": 0, "spoken_24h": 0,
                "cognition_enabled": True, "cognition_threshold": 0.6,
                "cog_entities": 0, "cog_events_seen": 0, "cog_escalated": 0,
                "cog_predictable": 0, "cog_routines": 0, "cog_presence": 0,
                "presence": [], "learned_patterns": 0, "cloud_calls": 0,
                "local_decisions": 0, "local_rate": 0, "llm_breaker": "closed"}


async def _async_get_observer_stats(hass) -> dict:
    from .database import get_recent_activity
    recent, reasoning_stats = await asyncio.gather(
        hass.async_add_executor_job(get_recent_activity, 24, 500),
        hass.async_add_executor_job(_get_reasoning_stats),
    )
    return _get_observer_stats(recent, reasoning_stats)


# ─── Activity log WebSocket command ──────────────────────────────────────────

@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_activity_log",
    vol.Optional("hours", default=24): int,
    vol.Optional("limit", default=50): int,
})
@websocket_api.async_response
async def ws_get_activity_log(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return recent activity log entries for the panel."""
    try:
        from .database import get_recent_activity
        entries = await hass.async_add_executor_job(
            lambda: get_recent_activity(hours=msg["hours"], limit=msg["limit"])
        )
        # Format for the panel
        result = []
        for e in entries:
            ts_str = e.get("timestamp", "")
            # Parse "2026-04-23T05:30:00" → "05:30"
            try:
                from datetime import datetime as _dt, timezone as _tz
                from homeassistant.util import dt as dt_util
                # Parse UTC timestamp and convert to local
                dt = _dt.fromisoformat(ts_str).replace(tzinfo=_tz.utc)
                local_dt = dt_util.as_local(dt)
                hhmm = local_dt.strftime("%H:%M")
            except Exception:
                hhmm = ts_str[:5] if len(ts_str) >= 5 else ts_str
            result.append({
                "ts": hhmm,
                "urgency": e.get("urgency", "low"),
                "tag": (e.get("entity_id", "").split(".", 1)[-1][:20] or e.get("source", "")).upper(),
                "msg": e.get("message", ""),
                "source": e.get("source", "observer"),
            })
        connection.send_result(msg["id"], {"entries": result})
    except Exception as exc:
        _LOGGER.warning("ws_get_activity_log failed: %s", exc)
        connection.send_error(msg["id"], "activity_log_failed", str(exc))

# ─── Config update WebSocket command ─────────────────────────────────────────

# Only these keys can be toggled from the panel. Prevents arbitrary writes.
# Optional external delegated agent backends beyond Antigravity. Each runs a
# provider's agentic SDK with full host capability, so each is opt-in, off by
# default, gated behind the strong Settings warning, and its API key is write-only
# to secrets.yaml (never echoed). The SDK is installed only when enabled.
_DELEGATED_BACKENDS = {
    "claude": {
        "label": "Claude",
        "enabled_key": "claude_backend_enabled",
        "workspace_key": "claude_backend_workspace",
        "model_key": "claude_backend_model",
        "default_model": "sonnet",
        "secret": "jarvis_claude_backend_api_key",
        "requirement": "claude-agent-sdk",
        "key_hint": "Save an Anthropic API key first.",
        "marker": "JARVIS_CLAUDE_PIPELINE_OK",
    },
    "openai": {
        "label": "OpenAI",
        "enabled_key": "openai_backend_enabled",
        "workspace_key": "openai_backend_workspace",
        "model_key": "openai_backend_model",
        "default_model": "gpt-5.1",
        "secret": "jarvis_openai_backend_api_key",
        "requirement": "openai-agents",
        "key_hint": "Save an OpenAI API key first.",
        "marker": "JARVIS_OPENAI_PIPELINE_OK",
    },
}


PANEL_WRITABLE_KEYS = {
    # Antigravity delegated backend settings; credentials use a dedicated secret command.
    "antigravity_enabled",
    "antigravity_model",
    "antigravity_workspace",
    "claude_backend_enabled",
    "claude_backend_model",
    "claude_backend_workspace",
    "openai_backend_enabled",
    "openai_backend_model",
    "openai_backend_workspace",
    "ui_language",
    "announcements_enabled",
    "announce_notify_only",      # bool: mute speakers — proactive announcements go to notifications only (#181)
    "sentinel_enabled",
    "observer_enabled",
    "nighttime_lockdown_covers",   # str: "secure" (default, doors/garage/gate only) | "all" (legacy, every open cover) | "off" — bounds autonomous nighttime cover-closing so egress shutters aren't rolled down over sleeping residents (issue #495)
    "nighttime_lockdown_enabled",  # bool: master opt-out for the whole autonomous nighttime sweep (locks + covers); default True. Independent of the alarm-triggered LockdownManager (#599)
    "pattern_learn_doors",         # learn door/window activity for routines
    "pattern_learn_presence",      # learn presence/arrivals for routines
    "pattern_learn_buttons",       # learn button/remote presses ("press -> scene")
    "pattern_include_entities",    # JSON list: specific entities to always learn
    "excluded_entities",           # JSON list: entity_ids removed from JARVIS's awareness
    "excluded_domains",            # JSON list: whole domains removed from awareness
    "excluded_labels",             # JSON list: HA labels whose entities are removed from awareness
    "control_read_only",           # bool: read-only mode — JARVIS actuates nothing (default off, #873)
    "block_control_entities",      # JSON list: entity_ids JARVIS must never actuate (never-control denylist, #873)
    "block_control_domains",       # JSON list: whole domains JARVIS must never actuate
    "block_control_labels",        # JSON list: HA labels whose entities JARVIS must never actuate
    "notify_service",
    "departure_alerts_enabled",
    "departure_require_location",   # bool: only alert for events with a physical location (skip online meetings) — #233
    "routine_alerts_enabled",
    "door_window_alerts_enabled",   # bool: announce door/window/garage open-at-unusual-time (awareness kept either way)
    "departure_lead_minutes",
    "departure_origin_entity",
    "departure_osrm_url",
    "departure_nominatim_url",   # str: self-hosted Nominatim base URL (blank = public OSM geocoder)
    "departure_local_only",      # bool: never contact public OSM/OSRM — self-hosted only, else fall back to a fixed lead
    "commute_travel_enabled",    # bool: routine commute ETA (drive home from your current location near the usual return time)
    "departure_travel_sensor",
    "driving_mode_enabled",          # bool: route proactive alerts to phone/car (Android Auto / CarPlay) while driving
    "driving_car_sensor",            # str: car/driving binary_sensor or input_boolean (blank = auto-detect *android_auto* / *carplay* / *car_play*)
    "driving_notify_briefings",      # bool: route proactive briefings while driving
    "driving_notify_travel",         # bool: route departure / leave-now heads-ups while driving
    "driving_notify_security",       # bool: route security / hazard / camera alerts while driving
    "driving_suppress_home_audio",   # bool: while driving, skip the home spoken announcement for routed alerts
    "memory_threading_enabled",
    "memory_threading_hours",
    "memory_threading_max",
    "db_retention_days",             # int days: cap raw-observation retention to bound DB growth (0 = keep forever) — issue #491
    "db_source_retention_days",      # int days: flush raw learning source (state_changes/commands) sooner than the rest, 0 = use db_retention_days — issue #491b
    "db_storage_path",               # str: host the .db files on an external volume / share instead of <config>/jarvis — issue #491c
    "continued_conversation_enabled",
    "continued_conversation_follow_up",        # bool: keep listening after ANY reply, not only after a question/offer (opt-in, default off)
    "continued_conversation_speaker_reopen",   # bool: JARVIS times the follow-up mic reopen to the reply speaker finishing
    "continued_conversation_multi_satellite",  # bool: follow-up follows the person to another room's satellite when the start room empties
    "disabled_sentinel_rules",   # JSON list of disabled rule IDs
    "satellite_pairings",        # JSON dict: {satellite_entity_id: cast_entity_id}
    "announcement_speakers",     # JSON list of cast entity IDs for announcements
    "floor_plan_rooms",          # JSON: floor plan room positions per floor
    "floor_plan_entities",       # JSON: HA entities pinned to plan coords per floor
    "floor_plan_bg_opacity",     # 0-1: opacity of the imported floor-plan background image
    "floor_plan_bg",             # JSON: base64 background images per floor
    "floor_plan_bg_transform",    # JSON: {floor: {x,y,w,h,rot}} imported-plan placement
    "floor_plan_sat",              # JSON: satellite overlay settings {enabled,lat,lon,rot,zoom,opacity,mpu,ox,oy,src,custom_url,custom_maxzoom} (display only; open-imagery or custom tile URL)
    "geo_context",               # bool: global geo-context switch — off hides the satellite layer and geo-derived hints, reverting to the relative grid (default on; calibration stays stored)
    # Residence model (the 3D house on the Residence tab)
    "residence_style",           # str: home style template (cape_cod, ranch, …)
    "floor_plan_sqft",           # str/int: estimated square footage
    "floor_plan_units",          # "imperial" | "metric" for room dimensions
    "floor_plan_elements",       # JSON: placed windows/doors per floor (+ sensor map)
    "opening_watch_enabled",     # bool: vision-check sensor-less openings in camera sightlines (#530, owner-gated, off by default)
    "opening_watch_interval_min",# int: minutes between re-checks of each sensor-less opening (#530)
    "floor_plan_cameras",        # JSON: placed cameras per floor (pos/angle/fov/range) (v7.17.0)
    "floor_plan_property",       # JSON: property boundary polygon {points:[[x,y],...]} (v7.22.0)
    "home_context_max_entities", # int: entity names per domain in the system prompt (0=counts only) (v7.23.1)
    "disabled_cameras",          # JSON list: camera entity_ids JARVIS must not use
    "home_stories",              # str: number of stories (controls floor tabs)
    "has_basement",              # bool: whether to show the basement floor
    "dormers_front",             # int: front dormer count override
    "dormers_rear",              # int: rear dormer count override
    "home_attached",             # str: party wall side for UK semi/terrace (''|none|left|right|top|bottom|both)
    "home_roof",                 # str: roof type override (''|gable|hip|gambrel|mansard|flat|shed|dormer|mshape|butterfly|jerkinhead|crossgable|hipvalley)
    "garage_bays",               # int: garage bay count
    "chimney_side",              # str: chimney placement (left/right/center/none)
    "home_bedrooms",             # int: bedroom count (Residence stats)
    "home_bathrooms",            # int: bathroom count (Residence stats)
    "door_mapping",              # JSON: {model door slot -> entity_id}
    # Outdoor classification (feeds the intrusion false-alarm guards)
    "outdoor_areas",             # JSON list: extra area names treated as outdoor
    "outdoor_entities",          # JSON list: entity globs forced outdoor
    "indoor_entities",           # JSON list: entity globs forced indoor (wins)
    # Web Research + Communication agents (v6.51.0)
    "search_backend",            # str: "duckduckgo" (default) | "searxng"
    "searxng_url",               # str: SearXNG base URL when backend=searxng
    "web_research_llm_fallback", # bool: opt-in — escalate to the LLM's own web search on empty results
    "calendar_tight_gap_min",    # int: back-to-back gap flagged as "tight"
    # Persona (v6.51.0)
    "banter_level",              # int: 0 plain · 1 dry (default) · 2 full MCU wit
    # Local semantic search via Ollama embeddings (v6.57.0)
    "semantic_search",           # bool: use Ollama embeddings for doc retrieval
    "embed_model",               # str: Ollama embed model (default nomic-embed-text)
    "embed_base_url",            # str: override Ollama host for embeddings
    "custom_modes",              # dict: user-defined operational modes (v6.61.0)
    "operational_mode_auto",     # bool: auto away/normal by occupancy (v7.14.0)
    "lab_areas",                 # list: rooms Lab mode is scoped to (v7.15.0)
    "movie_area",                # str: room Movie mode is bound to (v7.15.0)
    "movie_media_player",        # str: Movie media_player binding (v7.15.0)
    "movie_dim_pct",             # int: Movie mood dim level 0-100 (v7.15.0)
    "energy_agency",             # str: advisory | opt_in | autonomous (v6.62.0)
    "energy_peak_watts",         # float: whole-home peak threshold in watts
    "energy_power_sensor",       # str: explicit whole-home power sensor entity_id (overrides auto-discovery; #476)
    "energy_mode_bump",          # list: modes that raise energy agency one step
    "biometrics_enabled",        # bool: read wearable context (opt-in) (v6.63.0)
    "biometric_entities",        # dict: explicit kind→entity_id overrides
    "recognition_source",        # str: both | doubletake | frigate (v6.64.1)
    "llm_face_recognition",      # bool: best-effort resident recognition via the local vision LLM, opt-in (#140 Phase 3)
    "llm_face_autotrain",        # bool: auto-enroll LLM reference photos from confident Frigate/Double Take recognitions, opt-in (#140 Phase 3 training, v9.86.0)
    "guest_notes_in_context",    # bool: include known-guest notes in the agent's live context (default on; privacy opt-out, #549)
    "people_topic_shared",       # bool: the "people" memory topic is a shared household directory (default) vs kept per-person (#717)
    "output_language",           # str: ISO code (e.g. "de") or ""/"auto" to follow HA; steers JARVIS's spoken/written output (#148)
    "voice_confirm_enabled",      # bool: voice-confirm sensitive actions (v6.67.0)
    "voice_confirm_mode",         # str: native | gated | auto
    "voice_confirm_entities",     # list: extra entities to confirm / !exempt
    "satellite_audio_out",        # dict/bool: satellites whose audio routes out
    "satellite_start_action",     # dict: satellite → esphome start action
    "intrusion_response_timeout", # float: secs before unanswered alert escalates
    "onboarding_dismissed",       # bool: user dismissed the first-run welcome card
    "friday_automator",           # bool: enable the FRIDAY actuating sub-agent (off by default; v7.96.0)
    "proximity_volume",           # bool: mmWave distance-based TTS volume dampening (v7.96.0)
    "host_telemetry",             # bool: read host CPU temp / memory pressure / NVMe I/O (v7.96.0)
    # Multi-hazard monitor (v6.71.0)
    "hazard_monitor_enabled",     # bool: master on/off for hazard polling
    "hazard_lat",                 # float|"": location override latitude
    "hazard_lon",                 # float|"": location override longitude
    "hazard_quakes_on",           # bool: earthquake feed
    "hazard_weather_on",          # bool: NWS severe-weather feed
    "hazard_disasters_on",        # bool: NASA EONET disaster feed
    "hazard_quake_radius_km",     # float: earthquake radius
    "hazard_quake_min_mag",       # float: min magnitude to alert
    "hazard_disaster_radius_km",  # float: disaster radius
    "intrusion_vision_confirm",   # bool: verify Frigate person detection with JARVIS vision before escalating
    "intrusion_vision_veto",      # bool: a clear visual "no person" vetoes low-confidence intrusion alerts (default on; off = ever-vigilant)
    "intrusion_inward_depth",     # int: rooms deep from breach motion must reach to confirm
    "intrusion_requires_confinement", # bool: gate intrusion on Lockdown/alarm-armed instead of auto away/sleep (#111)
    "intrusion_breach_only",      # bool: interior motion never alarms (residents/pets); only a breach (open exterior entry) or a camera-confirmed person opens an intrusion (default on; v9.85.0)
    "goals_kernel_authoritative", # bool: kernel journal is authoritative for goal step state (H4b, default on; off = store-authoritative parity)
    # Scheduled briefings (v6.78.0)
    "briefing_morning_enabled",   # bool: deliver a morning briefing
    "briefing_evening_enabled",   # bool: deliver an evening briefing
    "briefing_morning_time",      # str "HH:MM"
    "briefing_evening_time",      # str "HH:MM"
    "briefing_weekend_separate",  # bool: own times on Saturday/Sunday (#124)
    "briefing_morning_time_weekend",  # str "HH:MM"; blank = weekday time
    "briefing_evening_time_weekend",  # str "HH:MM"; blank = weekday time
    "briefing_require_home",      # bool: skip when nobody is home
    "briefing_include_weather",
    "briefing_include_calendar",
    "briefing_include_presence",
    "briefing_include_events",
    "briefing_include_energy",
    "briefing_include_hazards",
    "chimney_count",                # int: number of chimneys (1-4), spaced along the ridge (#324)
    "basement_entrance",            # str: cellar entry — bulkhead|interior (#324)
    "autonomy_enforce",             # bool: opt-in — kernel-governed graduated autonomy (security never auto-acts); confirmed in-panel
    "arrival_push_enabled",         # bool: also PUSH the "heading home" anticipation alert to phones (#265); default off, spoken either way
    "document_watch_folders",    # str/list: extra folders to auto-ingest new docs from
    # AI model selection (Settings → AI Models live-fetched dropdowns)
    "llm_provider",
    "model",
    "llm_base_url",
    "custom_base_url",
    "ollama_base_url",
    "classifier_provider",
    "classifier_model",
    "reasoning_provider",
    "reasoning_model",
    "review_enabled",               # bool: run the second-opinion review pass (issue #400 #10)
    "review_provider",
    "review_model",
    "vision_provider",
    "vision_model",
    "camera_reasoning_provider",
    "camera_reasoning_model",
    "vision_thinking_enabled",     # bool: let the vision pipeline's model think (default off)
    "vision_thinking_max_tokens",     # int: token budget when vision thinking is on
    "vision_min_interval",         # int seconds: global min gap between AUTOMATIC camera analyses (0 = off) — #421
    "classifier_rate_limit",
    "cognition_enabled",
    "cognition_threshold",
    "observer_group_debounce",      # seconds: coalesce a burst of numbered sibling entities (0 = off)
    "adaptive_interruption_budget",  # bool: scale the announcement cap down when recent proactive decisions were unwelcome
    "adaptive_suggestion_threshold", # bool: tune the suggestion confidence bar from how welcome recent suggestions were
    "adaptive_cognition_threshold",  # bool: tune the cognition/anticipation salience bar from how welcome recent alerts were
    "tts_use_ha_voice",              # bool: use Home Assistant's configured TTS voice instead of the JARVIS Piper voice
    "narrate_whereabouts",           # bool: speak a resident's room-level whereabouts / let a camera call out a recognised resident (opt-in; default off, 9.267.0)
    "arrival_greeting_enabled",      # bool: greet a resident by name on arrival through a chosen door (opt-in; v9.84.0)
    "proactive_arrival_briefing_enabled",  # bool: full spoken arrival briefing when a resident arrives home (split from arrival_greeting_enabled; #885). Default off for fresh installs; existing installs seeded by the v8→v9 migration.
    "arrival_greeting_doors",        # list: binary_sensor door entity_ids that trigger an arrival greeting
    "arrival_greeting_start",        # str: "HH:MM" start of the greeting window (blank = no start bound)
    "arrival_greeting_end",          # str: "HH:MM" end of the greeting window (blank = no end bound)
    "arrival_greeting_cooldown_min", # int: minutes before the same resident is greeted again
    # 3D Residence weather overlay — Tier 4 (localized forecast + local sensor overrides, display-only)
    "weather3d_forecast_scrubber",   # bool: show the hourly forecast time-scrubber on the 3D weather overlay (default on)
    "weather3d_sun_shadows",         # bool: cast a sun-position ground shadow across the 3D Residence (default on, display-only)
    "weather3d_weather_entity",      # list (first used): explicit weather.* entity for the overlay (blank = auto: weather.home → forecast_home → first)
    "weather3d_cloud_sensor",        # list (first used): local cloud-cover % sensor to override the weather entity's cloud coverage
    "weather3d_precip_sensor",       # list (first used): local precipitation-rate sensor (mm/h etc.) to override precipitation intensity
    "weather3d_wind_sensor",         # list (first used): local wind-speed sensor to override wind speed
    "weather3d_illuminance_sensor",  # list (first used): local outdoor lux sensor to grade scene brightness
    "pattern_learn_motion",          # bool: learn motion/occupancy triggers for "when X, do Y" suggestions (rate-limited)
    "suggest_garage_confirmation",   # bool: opt-in to safety-sensitive confirmation-sequence suggestions (e.g. close the garage once the car is confirmed inside)
    "appliance_profile",            # JSON list of declared appliances (name/type/entity/watts)
    "appliance_announce_unknown",   # bool: announce loads matching no declared appliance
    "camera_auto_analyze",          # bool: auto-inspect doorbell/person camera events
    "camera_auto_analyze_motion",   # bool: also auto-inspect motion events (noisier)
    "camera_motion_vision",         # bool: generic HA motion sensor → silent camera vision (#140)
    "camera_important_only",         # bool: (legacy) auto reviews announce only important events
    "camera_alert_level",            # str: off|urgent|important|all — severity threshold for auto camera announcements
    "camera_property_scope_only",    # bool: auto reviews consider only on-property activity; off = watch public areas too (v9.80.0)
    "package_detection",            # bool: watch porch cameras for packages & mail
    "visitor_learning",             # bool: silent vision learning from person events
    "rich_reasoning",               # bool: cloud-first reasoning for medium+ events
    "direct_reasoning",             # bool: skip JARVIS's local triage, send conversation input straight to the reasoning agent (#469)
    "llm_base_url",                 # str: OpenAI-compatible endpoint (Ollama GPU server)
    "pattern_min_occurrences",      # int: pattern engine repeat threshold
    "pattern_confidence",           # float: pattern engine confidence threshold
    "light_control_enabled",        # bool: allow toggling lights from the dashboard
    "appliance_power_guessing",     # bool: announce fingerprint/auto-discovered guesses
    "identity_min_confidence",      # float: face-match threshold below which a person is 'unknown'
    "ollama_num_ctx",               # int: Ollama context window for local models
    "ollama_keep_alive",            # str/int: how long Ollama holds the model in VRAM (30m, -1=forever, 0=unload)
    "fast_chat_enabled",            # bool: route simple conversational turns to a small/fast model (latency)
    "streaming_reply",              # bool (M13): stream the reply into HA's chat log so TTS starts on the first sentence (default off)
    "barge_in",                     # bool (M13): a new utterance stops JARVIS mid-announcement (grave alerts protected; default off)
    "sms_owner_enabled",            # bool (M16): also text owner alerts + reminders via the Google Voice integration (default off)
    "sms_owner_number",             # str (M16): the owner's phone number JARVIS texts (+15551234567)
    "sms_inbound_enabled",          # bool (M16): answer texts from approved numbers, read-only tools (default off)
    "sms_allowed_numbers",          # list/str (M16): extra numbers allowed to text JARVIS (owner number always is)
    "proactive_comms",              # bool (M16): let JARVIS place a call / send a text on its own when the situation calls for it (default off; needs sign-off)
    "sip_enabled",                  # bool (M16): let place_call ring a SIP contact / confirmed number (default off)
    "sip_call_service",             # str (M16): the HA service (domain.service) JARVIS calls to place a SIP call
    "sip_server",                   # str (M16): SIP registrar/server host (informational; referenced by the owner's SIP config)
    "sip_username",                 # str (M16): SIP account username (the password is a secret in secrets.yaml, never here)
    "sip_from",                     # str (M16): caller ID / from-number passed to the call service
    "sip_contacts",                 # map (M16): owner-entered name→number the model may call directly (learning never adds one)
    "sip_call_number_field",        # str (M16): payload field name for the destination (default "number"; adapt to the call service)
    "sip_call_message_field",       # str (M16): payload field name for the spoken message (default "message")
    "sip_call_caller_id_field",     # str (M16): payload field name for the caller ID (default "caller_id")
    "sip_call_extra",               # map (M16): fixed extra fields merged into every call payload (trunk, from-extension, …)
    "sip_call_send_voice",          # bool (M16): speak the call in JARVIS's own voice (tts_entity/voice/language); default off
    "sip_call_tts_entity_field",    # str (M16): payload field name for the TTS engine (default "tts_entity")
    "sip_call_voice_field",         # str (M16): payload field name for the engine voice ID (default "voice")
    "sip_call_language_field",      # str (M16): payload field name for the language (default "language")
    "sip_call_tts_engine",          # str: TTS engine for calls, picked from HA's tts.* entities (blank = JARVIS's own voice)
    "sip_call_tts_language",        # str: language for calls, picked from that engine's languages (blank = engine default)
    "sip_call_tts_voice",           # str: voice for calls, picked from that language's voices (blank = engine default)
    "visual_output",                # bool (M14): let show_on_screen put a camera/agenda/weather/energy/chart on a display (default off; privacy-gated)
    "lists_enabled",                # bool (M15): let manage_list read/edit HA todo.* lists (default on)
    "timers_enabled",               # bool (M15): countdown timers — manage_timer + offline (default on)
    "upkeep_watch",                 # bool (M15): home upkeep watch — briefing + upkeep_report (default on)
    "soak_restart_tolerant",        # bool (M23): accrue certification-soak uptime across restarts (one build) instead of resetting on reboot (default on)
    "upkeep_battery_threshold",     # int  (M15): battery % below which a device is "low" (default 20)
    "upkeep_unavailable_hours",     # int  (M15): hours offline before a device is reported (default 24)
    "upkeep_backup_max_days",       # int  (M15): days since last backup before it's "stale" (default 7)
    "call_announcer_enabled",       # bool (M16): announce incoming calls (default off)
    "call_announce_sensors",        # list (M16): phone-state sensors to watch (empty → auto-detect)
    "call_announce_urgent",         # list (M16): callers that announce even in sleep/quiet
    "call_announce_caller_attribute",  # str (M16): sensor attribute holding the caller id
    "answer_calls_enabled",         # bool (M16): JARVIS answers inbound VoIP/SIP calls as the Assist agent (default off)
    "answer_calls_allow_info",      # bool (M16): a phone caller may hear household status — who's home, locks, calendar (default off)
    "answer_calls_allow_control",   # bool (M16): a phone caller may control devices — lights, locks, scenes (default off)
    "confirm_push_actions",         # bool (#857): put Yes/No buttons on confirmation push notifications (default off)
    "restrict_agent_to_exposed_entities",  # bool: JARVIS only controls entities exposed to Assist (default off)
    "visitor_dialogue_enabled",     # bool (M16): talk to a visitor at the door (default off)
    "interpreter_enabled",          # bool (M16): two-language interpreter mode (default off)
    "interpreter_timeout_s",        # int  (M16): interpreter inactivity timeout, seconds (default 180)
    "home_admin_write_enabled",     # bool (M22 gap 20): admin WRITE tier — owner-gated, default OFF
    "escalation_enabled",           # bool (M17): emergency escalation ladder (default off)
    "escalation_step_seconds",      # int  (M17): grace/repeat interval, seconds (default 120)
    "escalation_max_rounds",        # int  (M17): max contact rounds before giving up (default 3)
    "emergency_contacts",           # list (M17): [{name, transport, address}] outside contacts
    "wellness_enabled",             # bool (M17 gap 8): wellness check (default off)
    "wellness_morning_check",       # bool (M17 gap 8): morning no-movement rule
    "wellness_morning_time",        # str  (M17 gap 8): HH:MM movement expected by
    "wellness_morning_since",       # str  (M17 gap 8): HH:MM the day counts from
    "wellness_room_limits",         # map  (M17 gap 8): {area: minutes} occupied-too-long rules
    "wellness_response_seconds",    # int  (M17 gap 8): grace before escalating a check-in
    "wellness_suppress_when_away",  # bool (M17 gap 8): hold checks while away (default on)
    "wellness_suppress_with_guests",# bool (M17 gap 8): hold checks with a guest (default on)
    "photo_chat_enabled",           # bool (M18 gap 10): share a photo in chat to ask about it (default on)
    "network_awareness_enabled",    # bool (M18 gap 11): read network-monitor findings (default off)
    "network_finding_entities",     # list (M18 gap 11): explicit finding entities to read
    "network_finding_prefix",       # str  (M18 gap 11): name prefix to auto-discover finding entities
    "camera_events_enabled",        # bool (M18 gap 21): read camera detections into awareness (default off)
    "camera_event_entities",        # list (M18 gap 21): explicit camera event.* entities to read
    "camera_event_dedup_seconds",   # int  (M18 gap 21): vision-dedup window / per-detection debounce
    "robot_area_guard_enabled",     # bool (M19 gap 12): occupancy + no-overlap guard on robot dispatch (default on)
    "robot_alerts_enabled",         # bool (M19 gap 12): speak up on robot error/stuck/bin-full (default off)
    "robot_clean_when_away",        # bool (M19 gap 12): offer to run the vacuum when everyone leaves (default off)
    "workshop_alerts_enabled",      # bool (M19 gap 12): 3D-printer finish/failure/pause alerts (default off)
    "workshop_camera_check",        # bool (M19 gap 12): look at the print-bed camera on a failure (default on)
    "workshop_printer_entities",    # list (M19 gap 12): explicit printer state/progress entities (else auto-detect)
    "car_status_enabled",           # bool (M19 gap 12): the read-only car_status tool (default on)
    "car_preconditioning_enabled",  # bool (M19 gap 12): suggest pre-conditioning before a departure (default off)
    "car_precondition_lead_minutes",# int (M19 gap 12): minutes before leave-time to suggest pre-conditioning
    "car_entities",                 # list (M19 gap 12): explicit car entities (else auto-detect by brand)
    "whatif_enabled",               # bool (M20 gap 15): the read-only what_if estimator (default on)
    "whatif_min_hours",             # int  (M20 gap 15): min outdoor history before answering (else "not enough data")
    "whatif_indoor_entity",         # list (M20 gap 15): explicit thermostat (else auto-detect a climate entity)
    "whatif_outdoor_entity",        # list (M20 gap 15): explicit outdoor temp source (else auto-detect sensor/weather)
    "ai_task_enabled",              # bool (M21 gap 19): expose JARVIS as an HA AI Task entity (default OFF)
    "ai_task_image_provider",       # str  (M21 gap 19): cloud image provider for generate_image (blank = data-only)
    "fast_model",                   # str: the small model for the fast-chat tier (e.g. gemma3n:e4b)
    "call_integration_domains",     # str: extra integration domains to treat as VoIP/SIP calls, full-duplex, no ambient gate (#554; HA `voip` is built in)
    "fast_provider",                # str: provider for the fast model (blank = same as Main Agent)
    "fast_chat_max_complexity",     # int: complexity score below which a turn uses the fast model (default 70)
    # ── Config-flow parity (9.19.0): every non-secret options-flow field is now
    # settable from the main panel too. Secrets (provider api_key, imap_secret_key)
    # stay in the config flow / secrets.yaml and are deliberately NOT here.
    "observer_quiet_start",         # str "HH:MM": quiet-hours start (proactive/observer back off)
    "observer_quiet_end",           # str "HH:MM": quiet-hours end
    "bedroom_areas",                # list[area_id]: rooms whose presence triggers sleep during quiet hours
    "presence_home_entities",       # list[entity_id]: user-bound "someone is home" signals (additive; empty = person.* only)
    "sleep_asleep_entities",        # list[entity_id]: user-bound "asleep" signals (override the occupancy/quiet-hours guess; empty = guess)
    "sleep_awake_entities",         # list[entity_id]: user-bound "awake" signals (override the occupancy/quiet-hours guess; empty = guess)
    "broadcast_group",              # str: media_player entity used as the announcement broadcast group
    "follow_lights",                # list[entity_id]: lights follow-you may control (empty = all in room)
    "follow_speakers",              # list[entity_id]: speakers follow-you may use (empty = all in room)
    "follow_exclude_lights",        # list[entity_id]: lights the room-to-room follow never auto on/off (still controllable on command)
    "presence_follow_interval",     # int seconds: how often presence-follow re-checks (2–300, default 3)
    "presence_follow_away_sweep",   # bool: re-sweep interior lights off while the house is empty (default off)
    "honorific",                    # str: form of address (e.g. "sir")
    "honorific_by_person",          # dict: person entity -> honorific (#597)
    "honorific_require_sole_occupant",  # bool: only map a person when sole occupant (#597)
    "directive_preset",             # str: persona directive preset key
    "directive",                    # str: custom standing directive (overrides the preset when set)
    "use_hass_api",                 # bool: let JARVIS use Home Assistant's own LLM API tools
    "extra_llm_apis",               # list|csv: extra HA LLM API ids to expose (#564)
    "identity_enabled",             # bool: per-person recognition master switch
    "identity_voice_fingerprint",   # bool: voice-fingerprint identity tier (needs a GPU)
    "voice_recognition_source",     # str: voice-recognition source identifier
    "voice_recognition_auto_enroll",# bool: auto-enroll newly heard voices
    "voice_recognition_local",      # bool: in-process speaker ID (Path B; needs backend+model)
    "voice_recognition_delegate_stt",  # str: underlying STT the tee delegates transcription to
    "voice_embedding_model_path",   # str: path to the ONNX speaker-embedding model
    "voice_local_trust_threshold",  # float: cosine ≥ this (with enough samples) = trusted match
    "voice_local_guess_threshold",  # float: cosine ≥ this = panel-only guess
    "voice_local_min_samples",      # int: enrolled samples required before a match can be trusted
    "imap_enabled",                 # bool: read-only IMAP inbox access
    "imap_host",                    # str: IMAP host
    "imap_port",                    # int: IMAP port (default 993)
    "imap_user",                    # str: IMAP username
    "imap_folder",                  # str: IMAP folder (default INBOX)
    "imap_ssl",                     # bool: IMAP over SSL
    # ── Issue #400 ──
    "arrival_greeting_enabled",     # bool: speak a welcome-home greeting on arrival (#3)
    "arrival_min_away_minutes",     # int: minimum minutes away before an arrival counts (#3)
    "quiet_hours_push_critical_only",  # bool: during quiet hours, push only critical (#4)
    "presence_only_entities",       # list[entity_id]: visible to presence, never escalated/announced (#4)
    "proactive_questions_interactive",  # bool: open the mic for proactive questions (#6)
    # ── Panel settings audit (9.166.0): high-value keys read across backend
    # modules that had no panel control and weren't writable from the panel. ──
    "ollama_keep_warm",             # bool: keep the local model warm in VRAM between turns
    "tts_engine",                   # str: TTS engine override ("auto" = pick per install)
    "tts_premium_engine",           # str: premium TTS engine for selected contexts (blank = none)
    "tts_premium_contexts",         # list|csv: contexts that use the premium TTS engine
    "observer_proactive",           # bool: let the Observer surface proactive remarks
    "lockdown_auto_on_arm",         # bool: run the lockdown sweep automatically when the alarm arms
    "intrusion_require_corroboration",  # bool: require a second signal before escalating an intrusion
    "intrusion_spread_zones",       # int: motion across this many zones ⇒ someone moving through
    "appliance_sensors",            # dict: map of appliance -> power/contact sensor entity_id
    # ── Two-way camera audio (talk half, #552) ──
    "camera_audio_enabled",         # bool: master gate — JARVIS may speak through camera speakers (ships off)
    "go2rtc_base_url",              # str: go2rtc REST base URL (default http://127.0.0.1:1984)
    "camera_backchannel_map",       # dict: camera entity/name -> go2rtc stream name for the 2-way backchannel
    "camera_backchannel_groups",    # dict: camera entity/name -> NVR backchannel mutex group
    "camera_listen_enabled",        # bool: master gate — JARVIS may listen to a camera's audio (ships off, #552)
    "camera_listen_source",         # dict: camera entity/name -> explicit RTSP audio URL (override the native stream)
    "camera_listen_stt",            # str: STT entity to transcribe camera audio (default: the voice delegate / any stt.*)
    "camera_streams",               # dict: camera entity -> [{label, src}] selectable HD/SD streams (9.221.0 live quality selector)
}

# ── Debug log ring buffer ────────────────────────────────────────────────────
from collections import deque as _deque
from datetime import datetime as _datetime
from pathlib import Path as _Path
import threading as _threading
import queue as _queue
import json as _json_mod
from .paths import config_path as _config_path

_DEBUG_LOG: _deque = _deque(maxlen=500)
# A dedicated buffer for conversation + reply-routing entries only, so a burst of
# observer/anomaly noise (e.g. many alarm-zone escalations at once) can't evict
# the reply-delivery decisions before they're read from diagnostics.
_CONV_CATEGORIES = frozenset({"CONV", "LOCAL", "AGENT", "REPLY", "ROUTE", "OFFLINE", "ERROR"})
_CONV_LOG: _deque = _deque(maxlen=80)
_LOG_FILE = _config_path("jarvis", "jarvis.log")


def _read_integration_version() -> str:
    """
    Read the integration version from manifest.json — the single source of
    truth. Done once at import (not per-request) so the panel can display the
    actually-running version. This fixes the banner drifting out of sync: the
    version was hardcoded in the panel JS, so a browser-cached panel showed a
    stale number after an addon update. Now the panel fetches this live.
    """
    try:
        mf = _Path(__file__).parent / "manifest.json"
        return _json_mod.loads(mf.read_text()).get("version", "?")
    except Exception:
        return "?"


_INTEGRATION_VERSION = _read_integration_version()

# Persistent-log writes happen on a dedicated daemon thread, never on the
# event loop. jarvis_log() is called synchronously from event-loop callbacks
# (the classifier, observer, etc.) — doing file I/O there blocks the loop, and
# under an announcement/classify storm that stall degrades the ESPHome
# satellite connections (mic ESP_ERR_TIMEOUT → crash-loop). Enqueue instead;
# the writer thread does the blocking open()/write()/rotate() off-loop.
_LOG_QUEUE: "_queue.Queue[dict]" = _queue.Queue(maxsize=2000)
_WRITER_STARTED = False
_WRITER_LOCK = _threading.Lock()
_WRITER_THREAD: "_threading.Thread | None" = None
# Pushed to the queue to tell the writer thread to exit (distinct from None,
# which the loop ignores). An object() sentinel can't collide with a log entry.
_WRITER_STOP = object()


def _log_writer_loop() -> None:
    """Drain the log queue and write to disk. Runs on a daemon thread.

    Exits when it dequeues the _WRITER_STOP sentinel (pushed by
    stop_log_writer), flushing anything queued ahead of it first.
    """
    while True:
        entry = _LOG_QUEUE.get()
        try:
            if entry is _WRITER_STOP:
                return
            if entry is None:
                continue
            _LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(_LOG_FILE, "a") as f:
                f.write(f"{entry['date']} {entry['ts']} [{entry['cat']}] {entry['msg']}\n")
            # Rotate if file gets too large (>2MB)
            if _LOG_FILE.stat().st_size > 2_000_000:
                lines = _LOG_FILE.read_text().splitlines()
                _LOG_FILE.write_text("\n".join(lines[-2000:]) + "\n")
        except Exception:
            pass
        finally:
            _LOG_QUEUE.task_done()


def _ensure_writer() -> None:
    """Start the background writer thread once, lazily."""
    global _WRITER_STARTED, _WRITER_THREAD
    if _WRITER_STARTED:
        return
    with _WRITER_LOCK:
        if _WRITER_STARTED:
            return
        t = _threading.Thread(
            target=_log_writer_loop, name="jarvis-log-writer", daemon=True,
        )
        t.start()
        _WRITER_THREAD = t
        _WRITER_STARTED = True


def stop_log_writer(timeout: float = 2.0) -> None:
    """Stop the background log-writer thread (idempotent).

    Called on unload so the thread does not outlive the config entry and leak
    across reloads. Safe to call when the writer was never started. This blocks
    briefly to join the thread, so callers on the event loop should run it in an
    executor. The thread wakes from its blocking get() the moment the sentinel
    is dequeued, so the join returns almost immediately in practice.
    """
    global _WRITER_STARTED, _WRITER_THREAD
    with _WRITER_LOCK:
        t = _WRITER_THREAD
        _WRITER_STARTED = False
        _WRITER_THREAD = None
        if t is None:
            return
        try:
            _LOG_QUEUE.put_nowait(_WRITER_STOP)
        except _queue.Full:
            # Queue is saturated; make room so the stop sentinel gets through.
            try:
                _LOG_QUEUE.get_nowait()
                _LOG_QUEUE.task_done()
                _LOG_QUEUE.put_nowait(_WRITER_STOP)
            except Exception:
                pass
    try:
        t.join(timeout=timeout)
    except Exception:
        pass


def _persist_log_entry(entry: dict) -> None:
    """Queue a log entry for the background writer (never blocks the caller)."""
    _ensure_writer()
    try:
        _LOG_QUEUE.put_nowait(entry)
    except _queue.Full:
        pass  # under extreme load, drop the persisted copy rather than block


def _load_persisted_log() -> None:
    """Load recent entries from persistent log on startup."""
    try:
        if _LOG_FILE.exists():
            import re
            lines = _LOG_FILE.read_text().splitlines()[-200:]
            for line in lines:
                m = re.match(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) \[(\w+)\] (.+)", line)
                if m:
                    _entry = {
                        "date": m.group(1),
                        "ts": m.group(2),
                        "cat": m.group(3),
                        "msg": m.group(4),
                    }
                    _DEBUG_LOG.append(_entry)
                    if m.group(3) in _CONV_CATEGORIES:
                        _CONV_LOG.append(_entry)
    except Exception:
        pass


# Load on import
_load_persisted_log()


def jarvis_log(category: str, message: str) -> None:
    """Add to JARVIS debug log (visible in panel Log tab + persistent file)."""
    now = _datetime.now()
    entry = {
        "date": now.strftime("%Y-%m-%d"),
        "ts": now.strftime("%H:%M:%S"),
        "cat": category,
        "msg": message[:500],
    }
    _DEBUG_LOG.append(entry)
    if category in _CONV_CATEGORIES:
        _CONV_LOG.append(entry)
    _persist_log_entry(entry)


def recent_conversation_log(n: int = 80) -> list:
    """Last ``n`` conversation/reply-routing entries, from a dedicated buffer that
    observer/anomaly noise cannot evict. Included in diagnostics so a spoken-reply
    delivery problem is diagnosable even when the main log is flooded."""
    entries = list(_CONV_LOG)
    return entries[-n:] if n and n > 0 else entries


def recent_debug_log(n: int = 150) -> list:
    """Return the last ``n`` debug-log entries (used by the diagnostics export so
    a spoken-reply issue is diagnosable from the downloaded file, not just the
    live Logs tab)."""
    entries = list(_DEBUG_LOG)
    return entries[-n:] if n and n > 0 else entries


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/reload_appliances",
})
@websocket_api.async_response
async def ws_reload_appliances(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Restart the appliance monitor so profile edits take effect immediately
    (no Home Assistant restart needed)."""
    try:
        from . import appliance_monitor, jarvis_config
        entry = _get_entry(hass)
        cfg: dict = {}
        if entry:
            data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
            rc = data.get("runtime_config", {}) if isinstance(data, dict) else {}
            cfg = await hass.async_add_executor_job(
                jarvis_config.effective_config_with_runtime, entry, rc)
        await appliance_monitor.start(hass, cfg)
        connection.send_result(msg["id"], {
            "ok": True, "appliances": _get_appliance_status(),
        })
    except Exception as exc:
        connection.send_error(msg["id"], "reload_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/set_lockdown",
    vol.Required("on"): bool,
})
@websocket_api.async_response
async def ws_set_lockdown(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Engage or lift the formal lockdown from the panel."""
    try:
        from . import cognitive_core
        ok = await cognitive_core.request_lockdown(
            bool(msg["on"]), reason="requested from panel", hass=hass)
        status = cognitive_core.lockdown_status()
        if not ok:
            _LOGGER.warning("Panel lockdown request returned not-ok (on=%s); status=%s",
                            bool(msg["on"]), status)
        connection.send_result(msg["id"], {"ok": ok, "lockdown": status})
    except Exception as exc:
        _LOGGER.exception("Panel lockdown request failed: %s", exc)
        connection.send_error(msg["id"], "lockdown_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_knowledge",
    vol.Optional("subject"): str,
})
@websocket_api.async_response
async def ws_get_knowledge(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the curated facts JARVIS knows, filtered to the authenticated WS
    requester's privacy scope (#M3)."""
    try:
        from . import knowledge
        subject = msg.get("subject")
        req = _connection_requester(hass, connection)
        raw_facts = await hass.async_add_executor_job(lambda: knowledge.all_facts(subject=subject))
        priv_filter = getattr(knowledge, "_privacy_enforce_filter", None)
        if callable(priv_filter):
            # Issue #775: the panel is the owner's management UI. An admin
            # (mapped or not) views their own memory: filter with the union
            # of their resolved subject AND the owner subject "primary" so
            # "About me" facts taught via the panel survive a fresh read.
            # The recall filter alone hides them whenever the audience is
            # the mapped subject (e.g. "sascha") rather than "primary".
            # Non-admin callers keep the single resolved audience (household
            # only when unmapped) — other residents' facts stay withheld.
            audiences = []
            if _is_admin(connection):
                from . import identity as _identity
                audiences.append(_identity.DEFAULT_PERSONAL_SUBJECT)
            if req and req not in audiences:
                audiences.append(req)
            if not audiences:
                audiences = [None]
            if len(audiences) == 1:
                facts = await hass.async_add_executor_job(
                    lambda: priv_filter(raw_facts, audiences[0], hass=hass,
                                        purpose="panel_knowledge")
                )
            else:
                seen: set[int] = set()
                for aud in audiences:
                    for f in await hass.async_add_executor_job(
                        lambda a=aud: priv_filter(raw_facts, a, hass=hass,
                                                  purpose="panel_knowledge")
                    ):
                        seen.add(id(f))
                facts = [f for f in raw_facts if id(f) in seen]
            kstats = {"total": len(facts)}
        else:
            facts = raw_facts
            kstats = await hass.async_add_executor_job(knowledge.stats)
        connection.send_result(msg["id"], {"facts": facts, "stats": kstats})
    except Exception as exc:
        _LOGGER.exception("get_knowledge failed: %s", exc)
        connection.send_error(msg["id"], "knowledge_failed", str(exc))


def _connection_requester(hass: HomeAssistant, connection: websocket_api.ActiveConnection) -> Optional[str]:
    """Resolve an authenticated WS connection's HA user to a normalized person
    subject via ``identity.resolve_assertions``, or None if unmapped (#M2)."""
    try:
        user = getattr(connection, "user", None)
        uid = getattr(user, "id", None) if user is not None else None
        if not uid:
            return None
        from . import identity as _identity
        res = _identity.resolve_assertions(hass, user_id=uid, include_ambient=False)
        return res.effective_subject
    except Exception:
        return None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/add_knowledge",
    vol.Required("key"): str,
    vol.Required("value"): str,
    vol.Optional("subject"): str,
    vol.Optional("kind"): str,
})
@websocket_api.async_response
async def ws_add_knowledge(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Teach JARVIS a fact from the Memory panel."""
    try:
        from . import knowledge
        subject = msg.get("subject", knowledge.DEFAULT_SUBJECT)
        # #717 / M2 / M3: resolve the authenticated WS user's person subject;
        # when unmapped, stay in shared household scope instead of defaulting to owner.
        if subject == knowledge.PEOPLE_SUBJECT:
            who = _connection_requester(hass, connection)
            subject = knowledge.people_subject_for(who) if who else knowledge.DEFAULT_SUBJECT
        f = await hass.async_add_executor_job(
            lambda: knowledge.remember(
                msg["key"], msg["value"],
                subject=subject,
                kind=msg.get("kind", "fact"), source="stated"))
        facts = await hass.async_add_executor_job(knowledge.all_facts)
        connection.send_result(msg["id"], {"ok": bool(f), "facts": facts})
    except Exception as exc:
        _LOGGER.exception("add_knowledge failed: %s", exc)
        connection.send_error(msg["id"], "add_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/forget_knowledge",
    vol.Optional("fact_id"): int,
    vol.Optional("subject"): str,
    vol.Optional("key"): str,
})
@websocket_api.async_response
async def ws_forget_knowledge(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Forget a fact (by fact_id, or subject+key) from the Memory panel.

    NOTE: the fact id is carried as ``fact_id``, not ``id`` — ``id`` is reserved
    by the HA WebSocket protocol for the message sequence number (the frontend
    overwrites any ``id`` we send), so using it here silently deleted nothing.
    """
    try:
        from . import knowledge
        fid = msg.get("fact_id")
        removed = await hass.async_add_executor_job(
            lambda: knowledge.forget(fact_id=fid, subject=msg.get("subject"), key=msg.get("key")))
        facts = await hass.async_add_executor_job(knowledge.all_facts)
        connection.send_result(msg["id"], {"removed": removed, "facts": facts})
    except Exception as exc:
        _LOGGER.exception("forget_knowledge failed: %s", exc)
        connection.send_error(msg["id"], "forget_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/root_cause",
    vol.Required("entity_id"): str,
    vol.Optional("event_time"): str,
    vol.Optional("window_secs"): int,
})
@websocket_api.async_response
async def ws_root_cause(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Root cause analysis for an entity's (latest or specified) change —
    the same engine the conversational 'why did …' tool uses, structured for
    the panel."""
    try:
        from . import rca
        result = await hass.async_add_executor_job(
            lambda: rca.analyze(
                msg["entity_id"],
                msg.get("event_time"),
                int(msg.get("window_secs") or rca.DEFAULT_WINDOW_SECS)))
        connection.send_result(msg["id"], result)
    except Exception as exc:
        _LOGGER.exception("root_cause failed: %s", exc)
        connection.send_error(msg["id"], "root_cause_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/compute_camera_coverage",
    vol.Required("camera"): dict,
})
@websocket_api.async_response
async def ws_compute_camera_coverage(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Judge one camera's coverage (which rooms it can confirm + a human reason)
    from the geometric candidates the panel supplies. Uses the reasoning LLM,
    falling back to a geometry-only summary."""
    try:
        from . import camera_coverage, jarvis_config
        entry = _get_entry(hass)
        try:
            config = jarvis_config.effective_config(entry) if entry else {}
        except Exception:
            config = {}
        result = await camera_coverage.infer_coverage(hass, config, msg["camera"])
        connection.send_result(msg["id"], result)
    except Exception as exc:
        _LOGGER.exception("compute_camera_coverage failed: %s", exc)
        connection.send_error(msg["id"], "coverage_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/extract_manual_fov",
    vol.Required("filename"): str,
})
@websocket_api.async_response
async def ws_extract_manual_fov(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Opt-in, experimental: extract FOV specs from a stored camera manual.

    Reads a PDF/.txt/.md already in the documents folder (upload path) and
    returns the parsed spec dict from manual_fov. Nothing automatic — the
    panel only calls this when the user explicitly clicks Extract."""
    try:
        from . import documents, manual_fov
        safe = documents._safe_filename(msg.get("filename", ""))
        if not safe:
            connection.send_error(msg["id"], "invalid_filename",
                                  "Unsupported or unsafe filename (allowed: .pdf, .txt, .md)")
            return
        path = documents.Path(documents.DOCS_DIR) / safe
        if not await hass.async_add_executor_job(path.exists):
            connection.send_error(msg["id"], "not_found",
                                  f"No such manual in the documents folder: {safe}")
            return
        text, err = await hass.async_add_executor_job(documents.extract_text, str(path))
        if err or not text:
            connection.send_error(msg["id"], "unreadable", err or "Could not read the manual")
            return
        connection.send_result(msg["id"], manual_fov.extract_fov_specs(text))
    except Exception as exc:
        _LOGGER.exception("extract_manual_fov failed: %s", exc)
        connection.send_error(msg["id"], "extract_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/update_config",
    vol.Required("key"): str,
    # list/dict are accepted so area/entity multi-selects (e.g. bedroom_areas,
    # lab_areas) can be saved as real JSON values rather than only scalars.
    vol.Required("value"): vol.Any(bool, str, int, float, list, dict, None),
})
@websocket_api.async_response
async def ws_update_config(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """
    Update a config toggle from the panel.

    Stores in hass.data runtime_config (NOT entry.options) to avoid
    triggering an entry reload which would navigate the browser away
    from the panel. Sentinel and observer check runtime_config first,
    then fall back to entry.options.
    """
    key = msg["key"]
    value = msg["value"]

    if key not in PANEL_WRITABLE_KEYS:
        connection.send_error(
            msg["id"], "invalid_key",
            f"Key '{key}' is not writable from the panel",
        )
        return

    if key == "antigravity_enabled" and value is True:
        from . import ha_secrets
        from pathlib import Path
        entry_for_check = _get_entry(hass)
        workspace = str(_runtime_opt(hass, entry_for_check, "antigravity_workspace", "") or "")
        workspace_path = Path(os.path.expandvars(workspace)).expanduser() if workspace else None
        if not workspace_path or not workspace_path.is_absolute() or not await hass.async_add_executor_job(workspace_path.is_dir):
            connection.send_error(msg["id"], "antigravity_workspace_required", "Set an existing absolute workspace directory first.")
            return
        if not await ha_secrets.async_get_secret(hass, "jarvis_antigravity_api_key"):
            connection.send_error(msg["id"], "antigravity_key_required", "Save a Gemini Developer API key first.")
            return

        # Install the SDK only when an administrator explicitly enables the
        # Antigravity backend. It is intentionally absent from manifest.json so
        # installations that never opt in incur no dependency or compatibility cost.
        if not _runtime_opt(hass, entry_for_check, "antigravity_enabled", False):
            try:
                from homeassistant.requirements import async_process_requirements
                await async_process_requirements(
                    hass, DOMAIN, ["google-antigravity==0.1.24"]
                )
            except Exception:
                _LOGGER.exception("Could not install the optional Antigravity SDK")
                connection.send_error(
                    msg["id"], "antigravity_dependency_failed",
                    "Could not install the Antigravity SDK. Check Home Assistant logs and try again.",
                )
                return

    if key == "antigravity_workspace":
        from pathlib import Path
        if value and (not isinstance(value, str) or len(value) > 1024):
            connection.send_error(msg["id"], "invalid_workspace", "Workspace must be a valid directory path.")
            return
        if value:
            workspace_path = Path(os.path.expandvars(value)).expanduser()
            if not workspace_path.is_absolute():
                connection.send_error(msg["id"], "invalid_workspace", "Workspace must be an absolute directory path.")
                return
            try:
                await hass.async_add_executor_job(
                    lambda: workspace_path.mkdir(parents=True, exist_ok=True)
                )
                if not await hass.async_add_executor_job(workspace_path.is_dir):
                    raise OSError("path is not a directory")
            except OSError:
                connection.send_error(msg["id"], "invalid_workspace", "JARVIS could not create the workspace directory. Check the path and permissions.")
                return
    if key == "antigravity_model" and (not isinstance(value, str) or not value.strip() or len(value) > 200):
        connection.send_error(msg["id"], "invalid_model", "Enter a valid model identifier.")
        return

    # Claude / OpenAI delegated backends: same gate as Antigravity — enabling one
    # requires a saved API key and an existing absolute workspace, and installs the
    # provider SDK on first enable (never a manifest dependency).
    for _bk, _bspec in _DELEGATED_BACKENDS.items():
        if key == _bspec["enabled_key"] and value is True:
            from . import ha_secrets
            from pathlib import Path
            entry_for_check = _get_entry(hass)
            workspace = str(_runtime_opt(hass, entry_for_check, _bspec["workspace_key"], "") or "")
            workspace_path = Path(os.path.expandvars(workspace)).expanduser() if workspace else None
            if not workspace_path or not workspace_path.is_absolute() or not await hass.async_add_executor_job(workspace_path.is_dir):
                connection.send_error(msg["id"], "delegated_workspace_required", f"Set an existing absolute workspace directory for the {_bspec['label']} backend first.")
                return
            if not await ha_secrets.async_get_secret(hass, _bspec["secret"]):
                connection.send_error(msg["id"], "delegated_key_required", _bspec["key_hint"])
                return
            if not _runtime_opt(hass, entry_for_check, _bspec["enabled_key"], False):
                try:
                    from homeassistant.requirements import async_process_requirements
                    await async_process_requirements(hass, DOMAIN, [_bspec["requirement"]])
                except Exception:
                    _LOGGER.exception("Could not install the optional %s SDK", _bspec["label"])
                    connection.send_error(msg["id"], "delegated_dependency_failed", f"Could not install the {_bspec['label']} SDK. Check Home Assistant logs and try again.")
                    return
        if key == _bspec["workspace_key"]:
            from pathlib import Path
            if value and (not isinstance(value, str) or len(value) > 1024):
                connection.send_error(msg["id"], "invalid_workspace", "Workspace must be a valid directory path.")
                return
            if value:
                ws_path = Path(os.path.expandvars(value)).expanduser()
                if not ws_path.is_absolute():
                    connection.send_error(msg["id"], "invalid_workspace", "Workspace must be an absolute directory path.")
                    return
                try:
                    await hass.async_add_executor_job(lambda p=ws_path: p.mkdir(parents=True, exist_ok=True))
                    if not await hass.async_add_executor_job(ws_path.is_dir):
                        raise OSError("path is not a directory")
                except OSError:
                    connection.send_error(msg["id"], "invalid_workspace", "JARVIS could not create the workspace directory. Check the path and permissions.")
                    return
        if key == _bspec["model_key"] and (not isinstance(value, str) or not value.strip() or len(value) > 200):
            connection.send_error(msg["id"], "invalid_model", "Enter a valid model identifier.")
            return

    entry = _get_entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "no_entry", "No JARVIS config entry found")
        return

    try:
        # Store in runtime_config — does NOT trigger entry reload
        data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
        if data is None:
            connection.send_error(msg["id"], "no_data", "JARVIS runtime data not found")
            return
        rc = data.setdefault("runtime_config", {})
        updates = {key: value}
        if key in {"review_provider", "review_model"} and value not in (None, ""):
            updates["review_enabled"] = True
        rc.update(updates)
        _LOGGER.info("JARVIS panel: set %s = %s", key, str(value)[:80])

        # Persist via centralized config module (survives restarts)
        try:
            from . import jarvis_config
            await hass.async_add_executor_job(jarvis_config.set_many, updates)
        except Exception as exc:
            _LOGGER.debug("Config persist note: %s", exc)

        # If toggling observer, start/stop immediately
        if key == "observer_enabled":
            from . import observer as observer_mod
            if value:
                from . import jarvis_config
                observer_config = await hass.async_add_executor_job(
                    jarvis_config.effective_config_with_runtime, entry, rc)
                await observer_mod.start(hass, observer_config)
                data["observer_running"] = True
            else:
                await observer_mod.stop()
                data["observer_running"] = False
        elif set(updates) & {
            "llm_provider",
            "model",
            "llm_base_url",
            "custom_base_url",
            "ollama_base_url",
            "classifier_provider",
            "classifier_model",
            "reasoning_provider",
            "reasoning_model",
            "review_provider",
            "review_model",
        }:
            from . import observer as observer_mod
            from .llm_provider import async_refresh_main_client

            if set(updates) & {
                "llm_provider",
                "model",
                "llm_base_url",
                "custom_base_url",
                "ollama_base_url",
            }:
                await async_refresh_main_client(hass, entry)
            if observer_mod.is_running():
                await observer_mod.refresh_tier_providers(hass, updates)

        connection.send_result(msg["id"], {"key": key, "value": value})
    except Exception as exc:
        _LOGGER.warning("ws_update_config failed: %s", exc)
        connection.send_error(msg["id"], "update_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/set_antigravity_key",
    vol.Required("api_key"): str,
})
@websocket_api.async_response
async def ws_set_antigravity_key(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Store the Antigravity Gemini API key in secrets.yaml; never echo it."""
    api_key = str(msg.get("api_key") or "").strip()
    if not api_key or len(api_key) > 4096:
        connection.send_error(msg["id"], "invalid_key", "Enter a valid API key.")
        return
    try:
        from . import ha_secrets
        ok = await hass.async_add_executor_job(
            ha_secrets.set_secret_sync, "jarvis_antigravity_api_key", api_key,
            ha_secrets._path_from_hass(hass),
        )
        if not ok:
            connection.send_error(msg["id"], "credential_save_failed", "Could not securely save the API key.")
            return
        connection.send_result(msg["id"], {"configured": True})
    except Exception:
        _LOGGER.exception("Could not save Antigravity credential")
        connection.send_error(msg["id"], "credential_save_failed", "Could not securely save the API key.")



@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/test_antigravity",
})
@websocket_api.async_response
async def ws_test_antigravity(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Exercise the Antigravity adapter through JARVIS's real delegation dispatcher."""
    entry = _get_entry(hass)
    if entry is None:
        connection.send_result(msg["id"], {"ok": False, "stage": "configuration", "error": "JARVIS config entry is unavailable."})
        return
    config = {
        key: _runtime_opt(hass, entry, key, default)
        for key, default in (
            ("antigravity_enabled", False),
            ("antigravity_model", "gemini-4-hydrogen"),
            ("antigravity_workspace", ""),
        )
    }
    if not config["antigravity_enabled"]:
        connection.send_result(msg["id"], {"ok": False, "stage": "configuration", "error": "Enable Antigravity before running the test."})
        return
    objective = (
        "Connection diagnostic: respond with exactly the text "
        "'JARVIS_ANTIGRAVITY_PIPELINE_OK'. Do not inspect, read, or modify workspace files."
    )
    try:
        from . import agent
        raw = await asyncio.wait_for(
            agent._run_delegated(
                hass,
                {"objective": objective, "backend": "antigravity"},
                persona="diagnostic",
                provider_name="diagnostic",
                api_key="",
                model="",
                base_url=None,
                config=config,
                depth=0,
                requester=None,
            ),
            timeout=195.0,
        )
        import json
        try:
            result = json.loads(raw) if isinstance(raw, str) else {"result": str(raw)}
        except (TypeError, ValueError):
            result = {"result": str(raw)}
        if result.get("error"):
            connection.send_result(msg["id"], {
                "ok": False, "stage": "delegation", "error": str(result["error"])[:500],
                "backend": result.get("backend", "antigravity"),
            })
            return
        response = str(result.get("text", "")).strip()
        passed = "JARVIS_ANTIGRAVITY_PIPELINE_OK" in response
        connection.send_result(msg["id"], {
            "ok": passed,
            "stage": "complete" if passed else "provider_response",
            "backend": result.get("backend", "antigravity"),
            "model": result.get("model", config["antigravity_model"]),
            "response": response[:1000],
            "error": None if passed else "The provider responded, but the diagnostic marker was not returned.",
        })
    except asyncio.TimeoutError:
        connection.send_result(msg["id"], {"ok": False, "stage": "timeout", "error": "Antigravity diagnostic exceeded 195 seconds."})
    except Exception:
        _LOGGER.exception("Antigravity connection diagnostic failed")
        connection.send_result(msg["id"], {"ok": False, "stage": "diagnostic", "error": "Antigravity diagnostic failed; see Home Assistant logs for details."})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/set_delegated_backend_key",
    vol.Required("backend"): str,
    vol.Required("api_key"): str,
})
@websocket_api.async_response
async def ws_set_delegated_backend_key(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Store a Claude/OpenAI delegated backend API key in secrets.yaml; never echo it."""
    backend = str(msg.get("backend") or "").strip().lower()
    spec = _DELEGATED_BACKENDS.get(backend)
    if spec is None:
        connection.send_error(msg["id"], "invalid_backend", "Unknown delegated backend.")
        return
    api_key = str(msg.get("api_key") or "").strip()
    if not api_key or len(api_key) > 4096:
        connection.send_error(msg["id"], "invalid_key", "Enter a valid API key.")
        return
    try:
        from . import ha_secrets
        ok = await hass.async_add_executor_job(
            ha_secrets.set_secret_sync, spec["secret"], api_key,
            ha_secrets._path_from_hass(hass),
        )
        if not ok:
            connection.send_error(msg["id"], "credential_save_failed", "Could not securely save the API key.")
            return
        connection.send_result(msg["id"], {"configured": True})
    except Exception:
        _LOGGER.exception("Could not save %s credential", spec["label"])
        connection.send_error(msg["id"], "credential_save_failed", "Could not securely save the API key.")


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/test_delegated_backend",
    vol.Required("backend"): str,
})
@websocket_api.async_response
async def ws_test_delegated_backend(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Exercise a Claude/OpenAI backend through JARVIS's real delegation dispatcher."""
    backend = str(msg.get("backend") or "").strip().lower()
    spec = _DELEGATED_BACKENDS.get(backend)
    if spec is None:
        connection.send_error(msg["id"], "invalid_backend", "Unknown delegated backend.")
        return
    entry = _get_entry(hass)
    if entry is None:
        connection.send_result(msg["id"], {"ok": False, "stage": "configuration", "error": "JARVIS config entry is unavailable."})
        return
    config = {
        spec["enabled_key"]: _runtime_opt(hass, entry, spec["enabled_key"], False),
        spec["model_key"]: _runtime_opt(hass, entry, spec["model_key"], spec["default_model"]),
        spec["workspace_key"]: _runtime_opt(hass, entry, spec["workspace_key"], ""),
    }
    if not config[spec["enabled_key"]]:
        connection.send_result(msg["id"], {"ok": False, "stage": "configuration", "error": f"Enable the {spec['label']} backend before running the test."})
        return
    marker = spec["marker"]
    objective = (
        f"Connection diagnostic: respond with exactly the text '{marker}'. "
        "Do not inspect, read, or modify workspace files."
    )
    try:
        from . import agent
        raw = await asyncio.wait_for(
            agent._run_delegated(
                hass,
                {"objective": objective, "backend": backend},
                persona="diagnostic",
                provider_name="diagnostic",
                api_key="",
                model="",
                base_url=None,
                config=config,
                depth=0,
                requester=None,
            ),
            timeout=195.0,
        )
        import json
        try:
            result = json.loads(raw) if isinstance(raw, str) else {"result": str(raw)}
        except (TypeError, ValueError):
            result = {"result": str(raw)}
        if result.get("error"):
            connection.send_result(msg["id"], {
                "ok": False, "stage": "delegation", "error": str(result["error"])[:500],
                "backend": result.get("backend", backend),
            })
            return
        response = str(result.get("text", "")).strip()
        passed = marker in response
        connection.send_result(msg["id"], {
            "ok": passed,
            "stage": "complete" if passed else "provider_response",
            "backend": result.get("backend", backend),
            "model": result.get("model", config[spec["model_key"]]),
            "response": response[:1000],
            "error": None if passed else "The provider responded, but the diagnostic marker was not returned.",
        })
    except asyncio.TimeoutError:
        connection.send_result(msg["id"], {"ok": False, "stage": "timeout", "error": f"{spec['label']} diagnostic exceeded 195 seconds."})
    except Exception:
        _LOGGER.exception("%s connection diagnostic failed", spec["label"])
        connection.send_result(msg["id"], {"ok": False, "stage": "diagnostic", "error": f"{spec['label']} diagnostic failed; see Home Assistant logs for details."})


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_enforcement",
})
@websocket_api.async_response
async def ws_get_enforcement(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the governance enforce switches for the panel's Governance tab:
    each switch's name, explanation, category, shipped default, live value and
    whether an owner override is stored."""
    try:
        from . import enforcement
        switches = await hass.async_add_executor_job(enforcement.current)
        connection.send_result(msg["id"], {"switches": switches})
    except Exception as exc:
        _LOGGER.warning("ws_get_enforcement failed: %s", exc)
        connection.send_error(msg["id"], "enforcement_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_shadow_evidence",
})
@websocket_api.async_response
async def ws_get_shadow_evidence(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the running governance shadows' accrued evidence for the panel's
    Governance tab: the assertion-tier shadow tally (SECURITY actions backed below
    authentication, by capability) and the presence-follow shadow tally ("the house
    follows you" — media/light follows by person and room, plus enforce/shadow/
    enabled state). Read-only diagnostics; it changes and flips nothing."""
    def _collect() -> dict:
        out: dict = {}
        try:
            from . import authority_bridge
            out["assertion_tier"] = authority_bridge.parity_summary(hass).get(
                "assertion_tier_shadow")
        except Exception as exc:
            out["assertion_tier_error"] = str(exc)[:200]
        try:
            from . import presence_follow
            out["presence_follow"] = presence_follow.follow_summary(hass)
        except Exception as exc:
            out["presence_follow_error"] = str(exc)[:200]
        return out
    try:
        evidence = await hass.async_add_executor_job(_collect)
        connection.send_result(msg["id"], evidence)
    except Exception as exc:
        _LOGGER.warning("ws_get_shadow_evidence failed: %s", exc)
        connection.send_error(msg["id"], "shadow_evidence_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/step_up_authenticate",
    vol.Required("person"): str,
    vol.Required("pin"): str,
})
@websocket_api.async_response
async def ws_step_up_authenticate(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Verify a step-up PIN for a resident and, on success, mark them authenticated
    for a bounded window — the AUTHENTICATION tier of the assertion ladder. Returns
    ``{ok, reason}`` (never the PIN). Shadow-only: this gates nothing yet; it only
    makes the assertion-tier shadow show real AUTHENTICATION-tier actions."""
    person = msg.get("person") or ""
    pin = msg.get("pin") or ""
    def _verify():
        from . import step_up_auth
        ok, reason = step_up_auth.verify_pin(hass, person, pin)
        now = step_up_auth.authenticated_now(hass) if ok else {}
        return ok, reason, now
    try:
        ok, reason, now = await hass.async_add_executor_job(_verify)
        result: dict = {"ok": bool(ok), "reason": reason}
        if ok:
            result["authenticated"] = now
        connection.send_result(msg["id"], result)
    except Exception as exc:
        _LOGGER.warning("ws_step_up_authenticate failed: %s", exc)
        connection.send_error(msg["id"], "step_up_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/step_up_status",
})
@websocket_api.async_response
async def ws_step_up_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Step-up status for the panel: whether a PIN is configured, the proof TTL, and
    who is currently authenticated (subject → seconds remaining). No PINs."""
    def _status():
        from . import step_up_auth
        return step_up_auth.status(hass)
    try:
        connection.send_result(msg["id"], await hass.async_add_executor_job(_status))
    except Exception as exc:
        _LOGGER.warning("ws_step_up_status failed: %s", exc)
        connection.send_error(msg["id"], "step_up_status_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/step_up_set_pin",
    vol.Optional("person"): str,
    vol.Required("pin"): str,
})
@websocket_api.async_response
async def ws_step_up_set_pin(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set (or clear, with an empty value) the step-up PIN — the household PIN by
    default, or a per-person PIN when ``person`` is given. The value is persisted
    but NEVER logged or echoed back (unlike the generic config setter). Returns the
    step-up status so the panel can reflect 'configured'."""
    if _deny_non_admin(connection, msg):
        return
    person = (msg.get("person") or "").strip()
    pin = msg.get("pin") or ""
    def _save():
        from . import jarvis_config, identity as _id, step_up_auth
        # Store a salted hash, never the cleartext PIN (defense in depth).
        if person:
            pins = dict(jarvis_config.get("step_up_pins", {}) or {})
            key = _id.normalize(person)
            if pin:
                pins[key] = step_up_auth.hash_pin(str(pin))
            else:
                pins.pop(key, None)
            jarvis_config.set_many({"step_up_pins": pins})
        else:
            jarvis_config.set_many(
                {"step_up_pin": step_up_auth.hash_pin(str(pin)) if pin else ""})
        return step_up_auth.status(hass)
    try:
        status = await hass.async_add_executor_job(_save)
        _LOGGER.info("JARVIS panel: step-up PIN %s for %s",
                     "set" if pin else "cleared", person or "household")
        connection.send_result(msg["id"], {"ok": True, "status": status})
    except Exception as exc:
        _LOGGER.warning("ws_step_up_set_pin failed: %s", exc)
        connection.send_error(msg["id"], "step_up_set_pin_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/set_sip_secret",
    vol.Required("value"): str,
})
@websocket_api.async_response
async def ws_set_sip_secret(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Store (or clear, with an empty value) the SIP account password in Home
    Assistant's secrets.yaml as ``jarvis_sip_password``. The value is persisted
    but NEVER logged or echoed back (like the step-up PIN) — the panel only ever
    sees the ``sip_password_set`` presence flag. The owner references the secret
    from their own SIP config as ``!secret jarvis_sip_password``."""
    if _deny_non_admin(connection, msg):
        return
    value = msg.get("value") or ""

    def _save():
        from . import ha_secrets, jarvis_config
        skey = ha_secrets.secret_key_for("sip_password")
        path = ha_secrets._path_from_hass(hass)
        ok = ha_secrets.set_secret_sync(skey, str(value) if value else "", path)
        present = bool(value) and ok
        # A non-secret presence flag so the panel can show "set" without ever
        # reading the secret back. The password itself is only in secrets.yaml.
        try:
            jarvis_config.set_many({"sip_password_set": bool(present)})
        except Exception:
            pass
        return ok, present

    try:
        ok, present = await hass.async_add_executor_job(_save)
        if not ok:
            connection.send_error(msg["id"], "set_sip_secret_failed",
                                  "could not write the SIP password")
            return
        _LOGGER.info("JARVIS panel: SIP password %s",
                     "set" if present else "cleared")
        connection.send_result(msg["id"], {"ok": True, "set": present})
    except Exception as exc:
        _LOGGER.warning("ws_set_sip_secret failed: %s", exc)
        connection.send_error(msg["id"], "set_sip_secret_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/sip_probe",
})
@websocket_api.async_response
async def ws_sip_probe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Run the Google Voice calling-readiness probe for the SIP settings section.
    Places no call; returns ``{"available": bool, "detail": str}``."""
    if _deny_non_admin(connection, msg):
        return
    try:
        from . import sip_call
        result = await sip_call.probe_calling(hass)
        connection.send_result(msg["id"], result)
    except Exception as exc:
        _LOGGER.warning("ws_sip_probe failed: %s", exc)
        connection.send_error(msg["id"], "sip_probe_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/set_enforcement",
    vol.Required("key"): str,
    vol.Required("enabled"): bool,
})
@websocket_api.async_response
async def ws_set_enforcement(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Persist an owner override for one enforce switch and update the live flag.

    The write survives restarts (``jarvis_config``) and takes effect immediately.
    An unknown key is rejected; everything else is defensive."""
    key = msg["key"]
    enabled = bool(msg["enabled"])
    try:
        from . import enforcement
        entry = await hass.async_add_executor_job(
            enforcement.set_switch, key, enabled)
        if entry is None:
            connection.send_error(
                msg["id"], "invalid_key",
                f"Unknown enforcement switch '{key}'")
            return
        _LOGGER.info("JARVIS panel: enforcement %s set to %s", key, enabled)
        # If this switch mirrors a legacy config key (config_alias), sync the live
        # runtime_config too, so a pre-existing panel control that reads that key via
        # runtime_config reflects the change at once (set_switch persists it to
        # jarvis_config; runtime_config is checked first on reads). Best-effort.
        alias = entry.get("config_alias")
        if alias:
            try:
                entry_obj = _get_entry(hass)
                data = hass.data.get(DOMAIN, {}).get(
                    entry_obj.entry_id, {}) if entry_obj is not None else None
                if isinstance(data, dict):
                    data.setdefault("runtime_config", {})[alias] = enabled
            except Exception as exc:
                _LOGGER.debug("enforcement alias runtime sync note: %s", exc)
        connection.send_result(msg["id"], {"switch": entry})
    except Exception as exc:
        _LOGGER.warning("ws_set_enforcement failed: %s", exc)
        connection.send_error(msg["id"], "enforcement_set_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/enable_ready_shadows",
})
@websocket_api.async_response
async def ws_enable_ready_shadows(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Turn ON every ready & fail-safe shadow in one step (the Governance tab's
    one-click control). Enables each bulk-safe switch that is currently OFF and
    never touches the autonomy GRANT or the SECURITY step-up tier — those stay a
    per-switch decision. Returns the change summary plus the refreshed switch list
    so the panel re-renders without a second round-trip."""
    try:
        from . import enforcement
        summary = await hass.async_add_executor_job(
            enforcement.enable_ready_shadows)
        # Mirror any config_alias-backed switch into the live runtime_config too,
        # so a pre-existing panel control reading that key reflects the change at
        # once (same best-effort sync as ws_set_enforcement). Only the newly
        # enabled switches need it.
        try:
            newly = set(summary.get("enabled") or [])
            entry_obj = _get_entry(hass)
            data = hass.data.get(DOMAIN, {}).get(
                entry_obj.entry_id, {}) if entry_obj is not None else None
            if isinstance(data, dict):
                for sw in enforcement.bulk_safe_switches():
                    if sw.key in newly and sw.config_alias:
                        data.setdefault("runtime_config", {})[sw.config_alias] = True
        except Exception as exc:
            _LOGGER.debug("enable_ready_shadows alias runtime sync note: %s", exc)
        switches = await hass.async_add_executor_job(enforcement.current)
        _LOGGER.info("JARVIS panel: enable-ready-shadows %s", summary)
        connection.send_result(
            msg["id"], {"summary": summary, "switches": switches})
    except Exception as exc:
        _LOGGER.warning("ws_enable_ready_shadows failed: %s", exc)
        connection.send_error(
            msg["id"], "enable_ready_shadows_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/floorplan/resolve_imagery",
    vol.Optional("latitude"): vol.Coerce(float),
    vol.Optional("longitude"): vol.Coerce(float),
    vol.Optional("open_only", default=True): bool,
    vol.Optional("include_historic", default=False): bool,
    vol.Optional("force_refresh", default=False): bool,
    vol.Optional("limit", default=10): vol.All(vol.Coerce(int), vol.Range(min=1, max=25)),
})
@websocket_api.async_response
async def ws_resolve_imagery(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Resolve keyless, open-licensed aerial imagery layers for the home's
    coordinates, for the floor-plan satellite background.

    Discovery is done by eli_imagery_resolver against the OSM Editor Layer
    Index (cached on disk). Proprietary/API-key/OSM-editor-only sources are
    filtered out so only re-usable open-data orthophotos (USGS, state/national
    GIS, etc.) are returned. Admin-gated; read-only (no config write). On a
    network failure with no cache it returns an empty layer list plus a vector
    fallback and a warning, so the panel degrades cleanly instead of erroring."""
    from .eli_imagery_resolver import async_resolve_home_imagery

    try:
        payload = await async_resolve_home_imagery(
            hass,
            latitude=msg.get("latitude"),
            longitude=msg.get("longitude"),
            open_only=msg["open_only"],
            include_historic=msg["include_historic"],
            limit=msg["limit"],
            force_refresh=msg["force_refresh"],
        )
    except ValueError:
        connection.send_error(
            msg["id"], "no_location",
            "Home Assistant latitude/longitude is not configured",
        )
        return
    except Exception as exc:  # network/parse failure with no usable cache
        _LOGGER.warning("ws_resolve_imagery degraded: %s", exc)
        lat = msg.get("latitude")
        lon = msg.get("longitude")
        connection.send_result(msg["id"], {
            "latitude": lat if lat is not None else hass.config.latitude,
            "longitude": lon if lon is not None else hass.config.longitude,
            "source": "osm_editor_layer_index",
            "open_only": msg["open_only"],
            "count": 0,
            "layers": [],
            "error": str(exc),
            "fallback": {
                "vector_style": "https://tiles.openfreemap.org/styles/liberty",
                "oam_xyz": "https://global.imagery.hotosm.org/{z}/{x}/{y}.png",
            },
        })
        return

    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/floorplan_sources",
})
@websocket_api.async_response
async def ws_floorplan_sources(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """List image/camera entities that look like a vacuum map or floor-plan image
    the user could import as a floor-plan background (#405)."""
    try:
        from . import floorplan_import
        connection.send_result(
            msg["id"], {"sources": floorplan_import.list_sources(hass)})
    except Exception as exc:
        _LOGGER.warning("ws_floorplan_sources failed: %s", exc)
        connection.send_error(msg["id"], "floorplan_sources_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/import_floorplan",
    vol.Required("entity_id"): str,
    vol.Optional("floor", default="1f"): str,
})
@websocket_api.async_response
async def ws_import_floorplan(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Fetch a vacuum-map / dashboard image entity's current image and store it as
    the floor-plan background for the given floor — no manual upload (#405).
    Admin-gated (it writes the floor-plan config)."""
    try:
        from . import floorplan_import
        res = await floorplan_import.async_import_to_floor(
            hass, msg["entity_id"], msg.get("floor", "1f"))
        _LOGGER.info("JARVIS panel: imported floor plan from %s", msg["entity_id"])
        connection.send_result(msg["id"], res)
    except ValueError as exc:
        connection.send_error(msg["id"], "import_failed", str(exc))
    except Exception as exc:
        _LOGGER.warning("ws_import_floorplan failed: %s", exc)
        connection.send_error(msg["id"], "import_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/segment_floorplan_rooms",
    vol.Required("entity_id"): str,
    vol.Optional("target_span", default=60.0): vol.Coerce(float),
})
@websocket_api.async_response
async def ws_segment_floorplan_rooms(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Auto-detect room polygons from a vacuum/map image entity (#405 follow-up).

    Fetches the entity's current image and segments it into room polygons the
    floor-plan editor can render — read-only (it returns candidate rooms for the
    panel to apply; it does not write the plan itself). Admin-gated and run off
    the event loop (numpy/Pillow are blocking)."""
    try:
        from . import floorplan_import, floorplan_segment
        content, _ctype = await floorplan_import._fetch_image_bytes(
            hass, msg["entity_id"])
        _span = float(msg.get("target_span", 60.0))
        res = await hass.async_add_executor_job(
            lambda: floorplan_segment.extract_rooms(content, target_span=_span))
        if res.get("ok"):
            _LOGGER.info("JARVIS panel: detected %d room(s) from %s",
                         res.get("count", 0), msg["entity_id"])
            connection.send_result(msg["id"], res)
        else:
            connection.send_error(msg["id"], res.get("error", "segment_failed"),
                                  res.get("message", "Room detection failed."))
    except ValueError as exc:
        connection.send_error(msg["id"], "segment_failed", str(exc))
    except Exception as exc:
        _LOGGER.warning("ws_segment_floorplan_rooms failed: %s", exc)
        connection.send_error(msg["id"], "segment_failed", str(exc))


def _resolve_provider_key(hass: HomeAssistant, entry, provider: str) -> str:
    """Deprecated synchronous shim — kept only so any stray caller doesn't hard
    crash. Credentials live in secrets.yaml now; use ha_secrets.async_get_provider_key
    (or get_provider_key_sync from the executor) instead, which this cannot be
    since secrets.yaml reads are blocking file I/O."""
    return ""


async def _configured_providers(hass: HomeAssistant, entry) -> list[str]:
    """Providers with a usable credential/endpoint today — drives the AI
    Models role dropdowns so you can't pick a provider with nothing to call.
    Ollama needs no key and uses the same default endpoint as create_provider;
    a Custom endpoint is likewise valid with no key at all.
    Credentials are read straight from secrets.yaml — the only place they live."""
    from . import ha_secrets
    out = []
    from .const import resolve_provider_base_url
    ollama_selected = False
    ollama_base_url = _runtime_opt(hass, entry, CONF_OLLAMA_BASE_URL, "")
    ollama_config = {
        CONF_OLLAMA_BASE_URL: ollama_base_url,
        "llm_base_url": "",
    }
    selected_providers = {
        str(_runtime_opt(hass, entry, key, "") or "")
        for key in (
            "llm_provider", "classifier_provider", "reasoning_provider",
            "review_provider", "vision_provider", "camera_reasoning_provider",
        )
    }
    ollama_selected = "ollama" in selected_providers
    if ollama_selected:
        ollama_config["llm_base_url"] = _runtime_opt(hass, entry, "llm_base_url", "")
    if ollama_selected and not resolve_provider_base_url(ollama_config, "ollama"):
        ollama_config[CONF_OLLAMA_BASE_URL] = "http://homeassistant.local:11434/v1"
    if resolve_provider_base_url(ollama_config, "ollama"):
        out.append("ollama")
    custom_selected = "custom" in selected_providers
    custom_config = {
        CONF_CUSTOM_BASE_URL: _runtime_opt(hass, entry, CONF_CUSTOM_BASE_URL, ""),
    }
    if custom_selected:
        custom_config["llm_base_url"] = _runtime_opt(hass, entry, "llm_base_url", "")
    if resolve_provider_base_url(custom_config, "custom"):
        out.append("custom")
    for provider, field in PROVIDER_API_KEY_FIELDS.items():
        if provider in out:
            continue
        if field and await ha_secrets.async_get_provider_key(hass, provider):
            out.append(provider)
    return out


def _ollama_tags_url(base_url: str) -> str:
    """URL for Ollama's model list.

    Ollama serves its model list at the NATIVE ``/api/tags`` endpoint, which
    lives at the server root — not under the OpenAI-compatible ``/v1`` prefix
    that JARVIS uses for chat. A base URL of ``http://host:11434/v1`` (the chat
    default, and what the Settings "Ollama URL" field holds) must therefore drop
    the ``/v1`` before ``/api/tags``; otherwise Ollama answers the resulting
    ``/v1/api/tags`` with a plain ``404 page not found`` and no models load."""
    base = (base_url or "").rstrip("/")
    if not base:
        base = "http://homeassistant.local:11434"
    if base.endswith("/v1"):
        base = base[: -len("/v1")].rstrip("/")
    return f"{base}/api/tags"


_ALLOWED_FETCH_SCHEMES = ("http", "https")


def _validate_fetch_url(url: str) -> str:
    """Guard a provider's models endpoint before we fetch it: only http(s) is
    allowed, so a configured ``base_url`` can't coerce the request into
    ``file://``, ``gopher://`` or similar (SSRF hardening — GHSA-fx76-fcmp-phmq).

    Private/loopback hosts stay allowed on purpose: a local LLM server (Ollama on
    a LAN IP or ``localhost``) is the primary supported setup, so the trust
    boundary for ``jarvis/list_models`` is its admin requirement, not an IP
    allowlist. Returns ``url`` unchanged when valid; raises ``ValueError``
    otherwise."""
    from urllib.parse import urlsplit
    scheme = urlsplit((url or "").strip()).scheme.lower()
    if scheme not in _ALLOWED_FETCH_SCHEMES:
        raise ValueError("provider endpoint must be an http(s) URL")
    return url


async def _fetch_models(hass, provider: str, api_key: str, base_url: str) -> list[str]:
    """
    Query a provider's models endpoint and return a sorted list of model IDs.
    Uses the native google-genai SDK for Gemini and HA's shared aiohttp session
    for other providers. Each provider has a different response shape; we
    normalise to a list of strings.
    """
    provider = (provider or "").lower()
    if provider in ("gemini", "antigravity"):
        return await hass.async_add_executor_job(_fetch_gemini_models, api_key)

    from homeassistant.helpers import aiohttp_client
    import async_timeout

    session = aiohttp_client.async_get_clientsession(hass)
    url = ""
    headers: dict = {}

    if provider == "groq":
        url = "https://api.groq.com/openai/v1/models"
        headers = {"Authorization": "Bearer " + api_key}
    elif provider == "openai":
        url = "https://api.openai.com/v1/models"
        headers = {"Authorization": "Bearer " + api_key}
    elif provider == "anthropic":
        url = "https://api.anthropic.com/v1/models"
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    elif provider == "ollama":
        url = _ollama_tags_url(base_url)
    elif provider == "custom":
        base = (base_url or "").rstrip("/")
        if not base:
            raise ValueError("base URL required for this provider")
        url = f"{base}/models"
        headers = {"Authorization": "Bearer " + api_key} if api_key else {}
    else:
        raise ValueError(f"unknown provider: {provider}")

    # SSRF hardening: only ever fetch http(s) endpoints (GHSA-fx76-fcmp-phmq).
    _validate_fetch_url(url)

    async with async_timeout.timeout(12):
        async with session.get(url, headers=headers) as resp:
            if resp.status != 200:
                # Do not reflect the upstream response body back to the caller —
                # that is the information-exposure half of GHSA-fx76-fcmp-phmq.
                raise RuntimeError(f"HTTP {resp.status}")
            data = await resp.json()

    # Normalise per provider
    models: list[str] = []
    if provider in ("ollama", "custom") and url.endswith("/api/tags"):
        for m in data.get("models", []):
            n = m.get("name")
            if n:
                models.append(n)
    else:
        # OpenAI-compatible shape: {"data": [{"id": ...}, ...]}
        for m in data.get("data", []):
            mid = m.get("id")
            if mid:
                models.append(mid)

    return sorted(set(models))


def _fetch_gemini_models(api_key: str) -> list[str]:
    """List Gemini text-generation models via Google's current GenAI SDK."""
    from google import genai

    client = genai.Client(api_key=api_key)
    models = []
    for model in client.models.list():
        name = str(getattr(model, "name", "") or "").removeprefix("models/")
        supported_actions = getattr(model, "supported_actions", None) or []
        if name and (not supported_actions or "generateContent" in supported_actions):
            models.append(name)
    return sorted(set(models))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/list_models",
    vol.Required("provider"): str,
    vol.Optional("base_url"): str,
})
@websocket_api.async_response
async def ws_list_models(hass: HomeAssistant, connection, msg) -> None:
    """Return the live model list for a provider (Settings AI-Models dropdowns).

    Admin-only (GHSA-fx76-fcmp-phmq): the handler fetches a caller-influenced
    provider endpoint, so it must not be reachable by non-admin users. Listing
    models is a provider-configuration action, which is already admin territory.
    """
    provider = (msg.get("provider") or "").lower()
    entry = _get_entry(hass)
    from . import ha_secrets
    if provider == "antigravity":
        api_key = await ha_secrets.async_get_secret(hass, "jarvis_antigravity_api_key")
    else:
        api_key = await ha_secrets.async_get_provider_key(hass, provider)
    from .const import PROVIDER_BASE_URL_FIELDS
    endpoint_field = PROVIDER_BASE_URL_FIELDS.get(provider)
    base_url = msg.get("base_url") or str(
        ((_runtime_opt(hass, entry, endpoint_field, "")
          or _runtime_opt(hass, entry, "llm_base_url", "")) if endpoint_field else "")
        or ""
    )
    try:
        models = await _fetch_models(hass, provider, api_key, base_url)
        connection.send_result(msg["id"], {"provider": provider, "models": models})
    except Exception as exc:
        # Log the specifics server-side only; return a generic message so the
        # caller can't read back upstream responses/reachability
        # (information-exposure half of GHSA-fx76-fcmp-phmq).
        _LOGGER.info("list_models(%s) failed: %s", provider, exc)
        connection.send_result(
            msg["id"],
            {
                "provider": provider,
                "models": [],
                "error": "could not retrieve models — check the provider URL and "
                         "API key; see the Home Assistant logs for details",
            },
        )

@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/fast_chat_status",
})
@websocket_api.async_response
async def ws_fast_chat_status(hass: HomeAssistant, connection, msg) -> None:
    """Read-only Fast Chat diagnostics for the panel (#726): whether the tier
    will route a low-complexity turn, the resolved provider/model/threshold,
    *why* it's inactive when it is, and a synthetic routing preview. No I/O and
    no user conversation content — just config + the routing policy."""
    entry = _get_entry(hass)
    cfg = {
        "fast_chat_enabled": _runtime_opt(hass, entry, "fast_chat_enabled", False),
        "fast_model": _runtime_opt(hass, entry, "fast_model", ""),
        "fast_provider": _runtime_opt(hass, entry, "fast_provider", ""),
        "fast_chat_max_complexity": _runtime_opt(hass, entry, "fast_chat_max_complexity", 70),
        "llm_provider": _runtime_opt(hass, entry, "llm_provider", ""),
        "direct_reasoning": _runtime_opt(hass, entry, "direct_reasoning", False),
    }
    from . import fast_chat as _fc
    connection.send_result(msg["id"], {
        "status": _fc.fast_chat_status(cfg),
        "preview": _fc.fast_chat_routing_preview(cfg),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/fast_chat_test",
})
@websocket_api.async_response
async def ws_fast_chat_test(hass: HomeAssistant, connection, msg) -> None:
    """Opt-in connectivity check for the configured fast model (#726): resolve
    its provider + model, list the provider's available models, and report
    whether the fast model is present and reachable.

    Admin-only (GHSA-fx76-fcmp-phmq): it fetches a caller-influenced provider
    endpoint, same as list_models. It NEVER downloads or pulls a model — it only
    lists what's already there, so enabling the tier can be verified without a
    silent model install."""
    entry = _get_entry(hass)
    from . import fast_chat as _fc
    cfg = {
        "fast_model": _runtime_opt(hass, entry, "fast_model", ""),
        "fast_provider": _runtime_opt(hass, entry, "fast_provider", ""),
        "llm_provider": _runtime_opt(hass, entry, "llm_provider", ""),
    }
    model = str(cfg.get("fast_model") or "").strip()
    provider = _fc.resolve_fast_provider(cfg)
    if not model:
        connection.send_result(msg["id"], {
            "ok": False, "provider": provider, "model": "",
            "detail": "No fast model is set — choose a Fast Chat model first.",
        })
        return
    from . import ha_secrets
    api_key = await ha_secrets.async_get_provider_key(hass, provider)
    from .const import PROVIDER_BASE_URL_FIELDS
    endpoint_field = PROVIDER_BASE_URL_FIELDS.get(provider)
    base_url = str(
        ((_runtime_opt(hass, entry, endpoint_field, "")
          or _runtime_opt(hass, entry, "llm_base_url", "")) if endpoint_field else "")
        or ""
    )
    try:
        models = await _fetch_models(hass, provider, api_key, base_url)
    except Exception as exc:
        # Generic message only (don't leak upstream reachability) — same policy
        # as list_models (information-exposure half of GHSA-fx76-fcmp-phmq).
        _LOGGER.info("fast_chat_test(%s) failed: %s", provider, exc)
        connection.send_result(msg["id"], {
            "ok": False, "provider": provider, "model": model,
            "detail": ("Could not reach the provider to list its models — check "
                       "the provider URL and API key; see the Home Assistant logs."),
        })
        return

    def _match(m: str) -> bool:
        m = (m or "").strip()
        # Ollama tags are name:tag; accept an exact id or a bare-name match.
        return m == model or m.split(":", 1)[0] == model.split(":", 1)[0]

    present = any(_match(m) for m in models)
    if present:
        detail = f"\u2713 {model} is available on {provider} and ready to serve the fast tier."
    else:
        sample = ", ".join(sorted(models)[:8]) if models else "(the provider returned no models)"
        detail = (f"{model} was not found on {provider}. Available: {sample}. "
                  f"Pull it on the server (it is never downloaded automatically), "
                  f"or pick one of the available models.")
    connection.send_result(msg["id"], {
        "ok": present, "provider": provider, "model": model, "detail": detail,
    })


def _get_memory_stats() -> dict:
    """Return memory system stats for the panel."""
    try:
        from .memory import get_memory_stats
        return get_memory_stats()
    except Exception:
        return {"backend": "unavailable", "total_memories": 0}


def _available_labels(hass: HomeAssistant) -> list:
    """[{id, name}] of Home Assistant labels, for the exclusion label picker.
    Empty list if the label registry isn't available on this HA version."""
    try:
        from homeassistant.helpers import label_registry as _lr
        reg = _lr.async_get(hass)
        out = []
        for lbl in reg.labels.values():
            out.append({"id": lbl.label_id, "name": lbl.name})
        out.sort(key=lambda x: (x.get("name") or "").lower())
        return out
    except Exception:
        return []


def _get_runtime_json(hass: HomeAssistant, entry, key: str, default):
    """Read a JSON-encoded value from runtime_config → jarvis_config → entry options."""
    import json as _json
    # 1. In-memory runtime_config (fastest)
    if entry is not None:
        data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
        rc = data.get("runtime_config", {}) if isinstance(data, dict) else {}
        raw = rc.get(key)
        if raw is not None:
            if isinstance(raw, (dict, list)):
                return raw
            try:
                return _json.loads(raw)
            except Exception:
                pass

    # 2. Persistent config file (survives restarts)
    try:
        from . import jarvis_config
        val = jarvis_config.get(key)
        if val is not None:
            if isinstance(val, (dict, list)):
                return val
            try:
                return _json.loads(val)
            except Exception:
                return val
    except Exception:
        pass

    # 3. Entry options (bootstrap defaults)
    if entry is not None:
        raw = _entry_opt(entry, key, None)
        if raw is not None:
            if isinstance(raw, (dict, list)):
                return raw
            try:
                return _json.loads(raw)
            except Exception:
                pass

    return default


def _get_runtime_str(hass: HomeAssistant, entry, key: str, default: str) -> str:
    """Read a plain string from runtime_config → jarvis_config → entry options."""
    # 1. In-memory runtime_config
    if entry is not None:
        data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
        rc = data.get("runtime_config", {}) if isinstance(data, dict) else {}
        raw = rc.get(key)
        if raw is not None:
            return str(raw)

    # 2. Persistent config file
    try:
        from . import jarvis_config
        val = jarvis_config.get(key)
        if val is not None:
            return str(val)
    except Exception:
        pass

    # 3. Entry options
    if entry is not None:
        raw = _entry_opt(entry, key, None)
        if raw is not None:
            return str(raw)

    return default# ─── Memory search WebSocket command ─────────────────────────────────────────

@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/search_memory",
    vol.Required("query"): str,
    vol.Optional("k", default=5): int,
})
@websocket_api.async_response
async def ws_search_memory(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Search long-term memory scoped to the authenticated WS requester (#M3)."""
    try:
        from .memory import search_memory
        req = _connection_requester(hass, connection) or ""
        def _do_search():
            try:
                return search_memory(msg["query"], k=msg["k"], requester=req)
            except TypeError:
                return search_memory(msg["query"], k=msg["k"])
        results = await hass.async_add_executor_job(_do_search)
        connection.send_result(msg["id"], {"results": results})
    except Exception as exc:
        _LOGGER.warning("ws_search_memory failed: %s", exc)
        connection.send_error(msg["id"], "search_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/briefings",
    vol.Optional("limit", default=10): int,
})
@websocket_api.async_response
async def ws_get_briefings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Recent briefings in full, newest first (#232).

    Phone notifications truncate long briefings; this lets the panel show the
    whole text. Briefings are persisted as conversation rows tagged
    device_id="briefing" with a "[Briefing] " content prefix (by both
    briefing.async_briefing and proactive_briefing)."""
    try:
        from .database import get_recent_messages
        limit = max(1, min(int(msg.get("limit", 10) or 10), 50))
        rows = await hass.async_add_executor_job(
            lambda: get_recent_messages(hours=24 * 30, device_id="briefing", limit=limit)
        )
        prefix = "[Briefing] "
        out = []
        for r in rows:
            text = str(r.get("content") or "")
            if text.startswith(prefix):
                text = text[len(prefix):]
            out.append({"text": text, "timestamp": r.get("timestamp")})
        out.reverse()  # get_recent_messages is oldest-first; show newest first
        connection.send_result(msg["id"], {"briefings": out})
    except Exception as exc:
        _LOGGER.warning("ws_get_briefings failed: %s", exc)
        connection.send_error(msg["id"], "briefings_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/area_lights",
    vol.Required("area_id"): str,
})
@websocket_api.async_response
async def ws_area_lights(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """The individual light entities in an area, with on/off state (#234).

    Lets the panel's room light pill list the lights and toggle them one at a
    time, instead of only turning them all off. Resolved through the same
    _entities_in_area path the room light count uses (one source of truth,
    respects excluded entities). Read-only — toggling is a plain HA service
    call from the frontend."""
    try:
        area_id = str(msg.get("area_id") or "")

        def _collect():
            lights = []
            for eid in _entities_in_area(hass, area_id):
                if not eid.startswith("light."):
                    continue
                st = hass.states.get(eid)
                if st is None:
                    continue
                name = str(st.attributes.get("friendly_name") or eid)
                lights.append({
                    "entity_id": eid,
                    "name": name,
                    "on": st.state == "on",
                })
            lights.sort(key=lambda x: x["name"].lower())
            return lights

        lights = await hass.async_add_executor_job(_collect)
        connection.send_result(msg["id"], {
            "area_id": area_id,
            "name": _area_name(hass, area_id),
            "lights": lights,
        })
    except Exception as exc:
        _LOGGER.warning("ws_area_lights failed: %s", exc)
        connection.send_error(msg["id"], "area_lights_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_debug_log",
})
@websocket_api.async_response
async def ws_get_debug_log(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Return JARVIS internal debug log entries. Admin-only: the debug log can
    carry internal state and operational detail, so it is not exposed to
    non-admin household members (CWE-862)."""
    connection.send_result(msg["id"], {"entries": list(_DEBUG_LOG)})


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_calibration",
})
@websocket_api.async_response
async def ws_get_calibration(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Confidence calibration + interruption-budget health for the dashboard."""
    try:
        from . import decision_record
        def _calibration_payload():
            payload = {
                "calibration": decision_record.calibration(),
                "interruption_budget": decision_record.interruption_budget(),
                "stats": decision_record.stats(),
                "suggestion": decision_record.outcome_rate("suggestion"),
            }
            try:
                from . import pattern_analyzer
                payload["suggestion_threshold"] = {
                    "base": round(pattern_analyzer.CONFIDENCE_THRESHOLD, 3),
                    "effective": round(pattern_analyzer._effective_threshold(), 3),
                    "learned_delta": round(pattern_analyzer._learned_threshold_delta(), 3),
                }
            except Exception:
                pass
            return payload

        payload = await hass.async_add_executor_job(_calibration_payload)
        connection.send_result(msg["id"], payload)
    except Exception as exc:
        connection.send_result(msg["id"], {
            "calibration": {"n": 0}, "interruption_budget": {"judged": 0},
            "error": str(exc),
        })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/run_analysis",
})
@websocket_api.async_response
async def ws_run_analysis(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Force a pattern-analysis pass now (manual 'Analyze Now')."""
    try:
        from . import cognitive_core
        res = await cognitive_core.run_analysis_now(hass)
        connection.send_result(msg["id"], res)
    except Exception as exc:
        connection.send_result(msg["id"], {"ran": False, "error": str(exc)})


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_cognitive_status",
})
@websocket_api.async_response
async def ws_get_cognitive_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Return JARVIS cognitive core status for the dashboard."""
    try:
        from . import cognitive_core
        status = cognitive_core.status()
        connection.send_result(msg["id"], status)
    except Exception as exc:
        connection.send_result(msg["id"], {
            "running": False,
            "error": str(exc),
            "learning": {},
        })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/suggestion_action",
    vol.Required("suggestion_id"): int,
    vol.Required("action"): vol.In(["approve", "dismiss"]),
})
@websocket_api.async_response
async def ws_suggestion_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Approve or dismiss a pattern-engine automation suggestion. Approval now
    installs the automation into HA, not just flags it (v6.52.0)."""
    try:
        from .pattern_analyzer import get_analyzer, install_approved_suggestion
        analyzer = get_analyzer()
        sid = int(msg["suggestion_id"])
        if msg["action"] == "approve":
            res = await install_approved_suggestion(hass, sid)
            if res.get("installed"):
                jarvis_log("LEARN", f"Suggestion #{sid} approved & installed "
                                    f"as '{res.get('alias')}'")
            elif res.get("ok"):
                jarvis_log("LEARN", f"Suggestion #{sid} approved "
                                    f"(advisory — {res.get('reason')})")
            out = {
                "ok": bool(res.get("ok")),
                "installed": bool(res.get("installed")),
                "reason": res.get("reason"),
                "alias": res.get("alias"),
            }
            # §7G: surface the validation/write failure so the review UI can tell
            # the user why an approved suggestion did not install. Only present on
            # the failure path, so success/advisory results keep their shape.
            if res.get("error"):
                out["error"] = res["error"]
            connection.send_result(msg["id"], out)
            return
        ok = await hass.async_add_executor_job(analyzer.dismiss_suggestion, sid)
        jarvis_log("LEARN", f"Suggestion #{sid} dismissed (ok={ok})")
        connection.send_result(msg["id"], {"ok": bool(ok)})
    except Exception as exc:
        _LOGGER.exception("ws_suggestion_action failed: %s", exc)
        connection.send_error(msg["id"], "suggestion_action_failed", str(exc))


def _resolve_llm_client(hass: HomeAssistant):
    """The shared LLM provider the conversation entity created (hass.data), or
    None when no provider is configured. Used by the Suggestions-tab composer."""
    try:
        for v in (hass.data.get(DOMAIN, {}) or {}).values():
            if isinstance(v, dict) and v.get("client") is not None:
                return v["client"]
    except Exception:
        pass
    return None


def _resolve_composer_client(hass: HomeAssistant):
    """The provider the Suggestions-tab composer should draft with. Prefers the
    REASONING tier (the model configured for structured, multi-step work) when the
    observer is running, falling back to the main conversation client otherwise —
    so a drafted automation is authored by the reasoning model, not whatever quick
    chat model answers conversation turns."""
    try:
        from . import observer
        rc = getattr(observer._STATE, "reasoning_provider", None)
        if rc is not None:
            return rc
    except Exception:
        pass
    return _resolve_llm_client(hass)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/compose_automation",
    vol.Required("action"): vol.In(["draft", "install"]),
    vol.Optional("text"): str,
    vol.Optional("draft"): dict,
})
@websocket_api.async_response
async def ws_compose_automation(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Natural-language automation composer for the Suggestions tab. 'draft' turns
    a plain-language description into a validated, NOT-yet-installed automation for
    review; 'install' writes a reviewed draft. Both validate every name against the
    live home before anything is written."""
    try:
        from .automation_creator import draft_automation, create_automation
        if msg["action"] == "draft":
            client = _resolve_composer_client(hass)
            res = await draft_automation(hass, msg.get("text", ""), client=client)
            connection.send_result(msg["id"], res)
            return
        # install a reviewed draft
        args = (msg.get("draft") or {}).get("args") or {}
        res = await create_automation(
            hass, alias=(args.get("alias") or "Automation"),
            description=args.get("description", ""),
            trigger=args.get("trigger"), condition=args.get("condition"),
            action=args.get("action"), mode=args.get("mode", "single"),
            validate=True, install=True)
        if res.get("success"):
            jarvis_log("LEARN", f"Composed automation installed: {res.get('alias')}")
        connection.send_result(msg["id"], {
            "ok": bool(res.get("success")),
            "alias": res.get("alias"),
            "error": res.get("error"),
        })
    except Exception as exc:
        _LOGGER.exception("ws_compose_automation failed: %s", exc)
        connection.send_error(msg["id"], "compose_automation_failed", str(exc))


_SNAP_LOG_TS: dict[str, float] = {}


def _snap_log(entity_id: str, msg: str) -> None:
    """CAMERA-log a snapshot failure at most once per 5 min per entity —
    the panel polls this tier every 6s, and a broken camera shouldn't
    flood the log while still leaving a visible trail."""
    now = time.time()
    if now - _SNAP_LOG_TS.get(entity_id, 0) < 300:
        return
    _SNAP_LOG_TS[entity_id] = now
    jarvis_log("CAMERA", f"{entity_id} snapshot: {msg}")


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/camera_snapshot",
    vol.Required("entity_id"): str,
})
@websocket_api.async_response
async def ws_camera_snapshot(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A frame via JARVIS's camera backend registry (Nest event media,
    Frigate snapshot, stream-wake). The panel's last-resort tile source for
    cameras where /api/camera_proxy* fails — WebRTC-only Nest cams have no
    MJPEG stream and can't produce stills while idle, so both proxy tiers
    404 and the tile went permanently blank (v6.46.0)."""
    import base64
    entity_id = str(msg["entity_id"])
    try:
        if not hass.states.get(entity_id) or not entity_id.startswith("camera."):
            connection.send_error(msg["id"], "unknown_camera", entity_id)
            return
        from . import camera as cam
        img = await cam._get_best_image(hass, entity_id)
        if not img:
            _snap_log(entity_id,
                      "no frame — backend and proxy paths all empty "
                      "(Nest: check integration is loaded and events enabled)")
            connection.send_result(msg["id"], {"image": None})
            return
        img = cam._downscale_jpeg(img, 960)
        connection.send_result(
            msg["id"], {"image": base64.b64encode(img).decode()})
    except Exception as exc:
        _LOGGER.debug("camera_snapshot failed for %s: %s", entity_id, exc)
        _snap_log(entity_id, f"error — {exc}")
        connection.send_error(msg["id"], "snapshot_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/rename_camera",
    vol.Required("entity_id"): str,
    vol.Required("name"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_rename_camera(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set a JARVIS-only display name for a camera (v6.48.0) — chips, strip,
    and pickers use it; HA's entity name is untouched. Blank name reverts."""
    entity_id = str(msg["entity_id"])
    new_name = msg.get("name")
    try:
        if not entity_id.startswith("camera.") or not hass.states.get(entity_id):
            connection.send_error(msg["id"], "unknown_camera", entity_id)
            return
        from . import jarvis_config
        from .camera import merge_camera_name
        names = merge_camera_name(_get_camera_names(), entity_id, new_name)
        await hass.async_add_executor_job(jarvis_config.set, "camera_names", names)
        shown = names.get(entity_id)
        jarvis_log("CONFIG", f"camera {entity_id} "
                             + (f"renamed to '{shown}'" if shown else "name reverted")
                             + " (JARVIS only)")
        connection.send_result(msg["id"], {
            "ok": True, "camera_names": names, "cameras": _get_cameras(hass),
        })
    except Exception as exc:
        _LOGGER.exception("rename_camera failed: %s", exc)
        connection.send_error(msg["id"], "rename_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/biometrics",
    vol.Required("action"): vol.In(["status", "enable", "disable"]),
})
@websocket_api.async_response
async def ws_biometrics(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Wellbeing/biometric context for the panel (v6.63.0) — discover connected
    wearable entities and toggle the feature. Context only; never medical."""
    try:
        from . import biometrics, jarvis_config
        if msg["action"] in ("enable", "disable") and _deny_non_admin(connection, msg):
            return
        if msg["action"] == "enable":
            await hass.async_add_executor_job(
                jarvis_config.set, "biometrics_enabled", True
            )
            jarvis_log("BIO", "biometric context enabled")
        elif msg["action"] == "disable":
            await hass.async_add_executor_job(
                jarvis_config.set, "biometrics_enabled", False
            )
            jarvis_log("BIO", "biometric context disabled")
        enabled = bool(jarvis_config.get("biometrics_enabled", False))
        states = (hass.states.async_all("sensor")
                  + hass.states.async_all("binary_sensor"))
        found = await hass.async_add_executor_job(
            biometrics.discover, None, states
        )
        # flatten discovered entities for the panel
        entities = []
        for kind, ents in found.items():
            for e in ents:
                entities.append({"kind": kind, **e})
        connection.send_result(msg["id"], {
            "enabled": enabled,
            "found": len(entities),
            "entities": entities,
        })
    except Exception as exc:
        _LOGGER.exception("ws_biometrics failed: %s", exc)
        connection.send_error(msg["id"], "biometrics_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/energy",
    vol.Required("action"): vol.In(["status", "set_agency"]),
    vol.Optional("agency"): str,
})
@websocket_api.async_response
async def ws_energy(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Energy management for the panel (v6.62.0): report the current power
    picture + advice, or set the agency level (advisory/opt_in/autonomous)."""
    try:
        from . import energy, jarvis_config
        states = {state.entity_id: state for state in hass.states.async_all()}
        if msg["action"] == "set_agency" and _deny_non_admin(connection, msg):
            return
        if msg["action"] == "set_agency":
            level = str(msg.get("agency", "") or "").lower()
            if level not in (energy.AGENCY_ADVISORY, energy.AGENCY_OPT_IN,
                             energy.AGENCY_AUTONOMOUS):
                connection.send_error(msg["id"], "bad_agency",
                                      f"unknown agency '{level}'")
                return
            await hass.async_add_executor_job(
                jarvis_config.set, "energy_agency", level
            )
            jarvis_log("ENERGY", f"agency → {level}")
            res = await hass.async_add_executor_job(energy.power_status, None, states)
            connection.send_result(msg["id"], res)
        else:
            res = await hass.async_add_executor_job(energy.power_status, None, states)
            connection.send_result(msg["id"], res)
    except Exception as exc:
        _LOGGER.exception("ws_energy failed: %s", exc)
        connection.send_error(msg["id"], "energy_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/hazard",
    vol.Required("action"): vol.In(["status", "scan"]),
})
@websocket_api.async_response
async def ws_hazard(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Multi-hazard monitor for the panel (v6.71.0): 'status' returns config +
    the resolved monitoring center; 'scan' runs a live read-only check of all
    feeds so the user can confirm it's wired to their area (does not alert or
    consume dedup)."""
    try:
        from . import hazard_monitor
        if msg["action"] == "scan":
            res = await hazard_monitor.scan_now(hass)
        else:
            res = await hazard_monitor.status(hass)
        connection.send_result(msg["id"], res)
    except Exception as exc:
        _LOGGER.exception("ws_hazard failed: %s", exc)
        connection.send_error(msg["id"], "hazard_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/mode",
    vol.Required("action"): vol.In(["status", "set"]),
    vol.Optional("mode"): str,
    vol.Optional("reason"): str,
})
@websocket_api.async_response
async def ws_mode(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Operational mode control for the panel (Directive Layer, v6.61.0):
    report the active mode + available modes, or switch modes. Modes shift the
    whole behavior profile (proactivity, tone, event scope) but never disable
    safety."""
    try:
        from . import modes
        if msg["action"] == "set" and _deny_non_admin(connection, msg):
            return
        if msg["action"] == "set":
            res = await hass.async_add_executor_job(
                modes.set_mode, msg.get("mode", ""), msg.get("reason", ""))
            if res.get("ok"):
                jarvis_log("MODE", f"mode → {res['mode']} (panel)")
                try:
                    from . import mode_scene
                    await mode_scene.apply_mode_entry(hass, res["mode"])
                except Exception:
                    pass
            connection.send_result(msg["id"], {**res, **modes.mode_info()})
        else:
            connection.send_result(msg["id"], modes.mode_info())
    except Exception as exc:
        _LOGGER.exception("ws_mode failed: %s", exc)
        connection.send_error(msg["id"], "mode_failed", str(exc))


async def _disarm_intrusion_escalation(hass: HomeAssistant, reason: str) -> None:
    """Stop any running M17 emergency escalation ladder for the intrusion when it
    is acknowledged or called off from the panel. Never raises."""
    try:
        from . import escalation
        await hass.async_add_executor_job(
            escalation.store_resolve, "intrusion", reason)
    except Exception:
        pass


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/intrusion",
    vol.Required("action"): vol.In(["status", "dismiss", "acknowledge",
                                    "log", "label", "learning"]),
    vol.Optional("reason"): str,
    vol.Optional("event_id"): str,
    vol.Optional("label"): vol.Any(str, None),
    vol.Optional("limit"): int,
})
@websocket_api.async_response
async def ws_intrusion(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Intrusion snapshot + call-off for the panel (v6.68.0): report the last
    snapshot and call-off state, dismiss an active alert as a false alarm, or
    acknowledge it (hold auto-escalation without cancelling) (v6.69.0)."""
    try:
        from . import intrusion
        if msg["action"] in ("dismiss", "acknowledge", "label") \
                and _deny_non_admin(connection, msg):
            return
        if msg["action"] == "dismiss":
            res = await intrusion.async_dismiss_intrusion(
                hass, msg.get("reason", "panel")
            )
            try:
                from . import cognitive_core
                core = getattr(cognitive_core, "_CORE", None)
                if core and getattr(core, "safety_mgr", None):
                    core.safety_mgr._investigation = None
            except Exception:
                pass
            jarvis_log("SAFETY", "Intrusion called off from panel (false alarm)")
            await _disarm_intrusion_escalation(hass, "called_off")
            connection.send_result(msg["id"], {**res, **intrusion.status()})
        elif msg["action"] == "acknowledge":
            res = intrusion.acknowledge(msg.get("reason", "panel"))
            jarvis_log("SAFETY", "Intrusion acknowledged from panel (holding escalation)")
            await _disarm_intrusion_escalation(hass, "acknowledged")
            connection.send_result(msg["id"], {**res, **intrusion.status()})
        elif msg["action"] == "log":
            # Reviewable event history with snapshots (v6.76.0)
            await intrusion.async_load(hass)
            connection.send_result(msg["id"], {
                "events": intrusion.get_log(msg.get("limit", 50)),
                "learning": intrusion.learning_summary(),
            })
        elif msg["action"] == "label":
            # The training signal: mark an event real or false
            res = await intrusion.async_label_event(
                hass, msg.get("event_id", ""), msg.get("label"))
            jarvis_log("SAFETY", f"Intrusion event labelled: "
                                 f"{msg.get('event_id')} = {msg.get('label')}")
            connection.send_result(msg["id"], {
                **res, "learning": intrusion.learning_summary()})
        elif msg["action"] == "learning":
            await intrusion.async_load(hass)
            connection.send_result(msg["id"], intrusion.learning_summary())
        else:
            connection.send_result(msg["id"], intrusion.status())
    except Exception as exc:
        _LOGGER.exception("ws_intrusion failed: %s", exc)
        connection.send_error(msg["id"], "intrusion_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/faces",
    vol.Optional("action"): vol.In(
        ["list", "add_resident", "remove_resident", "set_reference", "remove_reference",
         "clear_references", "set_guest", "remove_guest", "correct_llm_guess", "add_alias",
         "reassign"]),
    vol.Optional("name"): str,
    vol.Optional("from_name"): str,       # reassign (#717)
    vol.Optional("to_name"): str,
    vol.Optional("guessed"): str,         # set_reference: who the LLM said this was
    vol.Optional("camera_entity"): str,   # set_reference: where it was seen
    vol.Optional("alias"): str,   # a backend alias for `name` (#41 §4/§9)
    vol.Optional("note"): str,    # free-text note for a known guest (#549)
    vol.Optional("image"): str,   # base64 JPEG for set_reference (#140 Phase 3)
    vol.Optional("limit"): int,
})
@websocket_api.async_response
async def ws_faces(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Household Faces panel (#140): list recently recognized / unknown faces
    and manage the resident whitelist. JARVIS reads identity from the vision
    backend; this only curates the 'who is a resident' flag layered on top."""
    try:
        from . import recognition, face_roster, guest_roster
        action = msg.get("action", "list")
        if action in ("add_resident", "remove_resident", "set_reference",
                      "remove_reference", "clear_references", "set_guest",
                      "remove_guest", "correct_llm_guess", "add_alias", "reassign",
                      "dismiss_recent") \
                and _deny_non_admin(connection, msg):
            return
        # Roster file I/O happens on the executor; the read below then runs on the
        # event loop against an already-loaded roster (no blocking file read).
        if action == "add_resident" and msg.get("name"):
            await hass.async_add_executor_job(face_roster.add_resident, msg["name"])
            jarvis_log("CAMERA", f"Household resident added: {msg['name']}")
        elif action == "remove_resident" and msg.get("name"):
            await hass.async_add_executor_job(face_roster.remove_resident, msg["name"])
            # Drop the whole training set (slot + gallery) too, so nothing lingers.
            await hass.async_add_executor_job(recognition.clear_all_references, msg["name"])
            jarvis_log("CAMERA", f"Household resident removed: {msg['name']}")
        elif action == "set_reference" and msg.get("name") and msg.get("image"):
            if not await _add_labelled_face(hass, msg):
                connection.send_error(msg["id"], "reference_failed",
                                      "could not store the reference photo")
                return
        elif action in ("remove_reference", "clear_references") and msg.get("name"):
            # Every photo of them: the main one and the gallery.
            await hass.async_add_executor_job(recognition.clear_all_references, msg["name"])
            jarvis_log("CAMERA", f"Face training photos cleared: {msg['name']}")
        elif action == "set_guest" and msg.get("name"):
            # Curate a known guest/friend + note JARVIS keeps in mind (#549).
            await hass.async_add_executor_job(
                guest_roster.set_guest, msg["name"], msg.get("note", ""))
            jarvis_log("CAMERA", f"Known guest saved: {msg['name']}")
        elif action == "remove_guest" and msg.get("name"):
            await hass.async_add_executor_job(guest_roster.remove_guest, msg["name"])
            if not face_roster.is_resident(msg["name"]):
                await hass.async_add_executor_job(
                    recognition.clear_all_references, msg["name"])
            jarvis_log("CAMERA", f"Known guest removed: {msg['name']}")
        elif action == "correct_llm_guess" and msg.get("name"):
            # A human says the LLM matcher named the wrong person — record it as a
            # wrong-person user correction, which can immediately demote the
            # resident's matcher back to shadow-only (#41 §9). Never touches the
            # trusted recognition cache.
            await hass.async_add_executor_job(
                lambda: recognition.record_llm_calibration(
                    msg["name"], "wrong_person", source="user_correction"))
            jarvis_log("CAMERA", f"LLM face guess corrected (wrong person): {msg['name']}")
        elif action == "add_alias" and msg.get("name") and msg.get("alias"):
            await hass.async_add_executor_job(
                face_roster.add_alias, msg["alias"], msg["name"])
            jarvis_log("CAMERA", f"Face alias added: {msg['alias']} → {msg['name']}")
        elif action == "dismiss_recent" and msg.get("camera_entity"):
            # Hide one Recently-Seen sighting; next fresh sighting re-appears.
            await hass.async_add_executor_job(
                recognition.dismiss_recent_sighting,
                msg["camera_entity"], msg.get("name"))
            jarvis_log("CAMERA", f"Recently-seen sighting dismissed: {msg.get('name')} @ {msg['camera_entity']}")
        elif action == "reassign" and msg.get("from_name") and msg.get("to_name"):
            # #717: a stored face is actually <to_name>, not <from_name> — move the
            # enrolled photos onto the right person (sibling / false-match cleanup).
            if not (face_roster.is_resident(msg["to_name"])
                    or guest_roster.is_known_guest(msg["to_name"])):
                connection.send_error(
                    msg["id"], "reassign_failed",
                    f"{msg['to_name']} isn't a resident or known guest — check the "
                    "spelling, or add them first")
                return
            res = await hass.async_add_executor_job(
                recognition.reassign_references, msg["from_name"], msg["to_name"])
            if not res or not res.get("moved"):
                connection.send_error(
                    msg["id"], "reassign_failed",
                    "nothing to move — no stored photos for that person")
                return
            jarvis_log(
                "CAMERA",
                f"Face photos reassigned: {msg['from_name']} → {msg['to_name']} "
                f"({res.get('moved')} photo(s), {res.get('mode')})")
        else:
            await hass.async_add_executor_job(face_roster._load)
        recent = recognition.recent_faces(hass, int(msg.get("limit", 20)))
        refs = await hass.async_add_executor_job(recognition.list_face_references)
        auto_refs = await hass.async_add_executor_job(recognition.list_auto_references)
        # Phase-2 training telemetry (#41 §9): per-resident LLM calibration/graduation,
        # the registered backend aliases, and HA person.* names not yet whitelisted.
        calibration = await hass.async_add_executor_job(recognition.llm_calibration_summary)
        alias_map = await hass.async_add_executor_job(face_roster.aliases)
        try:
            unflagged = face_roster.unflagged_ha_persons(hass)   # reads person.* on the loop
        except Exception:
            unflagged = []
        # Known guests + notes — read on the executor so the roster file isn't
        # touched on the event loop (#549).
        guests = await hass.async_add_executor_job(guest_roster.guests)
        # Per-person stored-photo counts for the panel's "images" badge (#717),
        # covering residents and curated guests. Executor — reads the gallery dirs.
        _resident_names = face_roster.residents()
        _count_names = list(_resident_names) + [
            g.get("name") for g in guests if isinstance(g, dict) and g.get("name")]
        reference_counts = await hass.async_add_executor_job(
            recognition.reference_counts, _count_names)
        # Newest enrolled photo per person (#922): when a resident has no fresh
        # sighting, the card shows their most recently recognized face instead
        # of an arbitrary stored photo.
        latest_frames = await hass.async_add_executor_job(
            recognition.latest_gallery_frames, _count_names)
        entry = _get_entry(hass)
        connection.send_result(msg["id"], {
            "recent": recent,
            "residents": _resident_names,
            "guests": guests,
            # How many reference photos are stored for each resident/guest (#717).
            "reference_counts": reference_counts,
            # Newest enrolled photo per person (#922), for the card fallback.
            "latest_frames": latest_frames,
            # Privacy toggle: are guest notes shared with the agent's context? (#549)
            "guest_notes_in_context": bool(
                _runtime_opt(hass, entry, "guest_notes_in_context", True)),
            # Normalized names that have an enrolled reference photo (Phase 3).
            "references": refs,
            # Of those, the ones auto-enrolled from a backend recognition
            # (Phase 3 training) rather than uploaded by hand.
            "auto_references": auto_refs,
            "llm_face_recognition": bool(
                _runtime_opt(hass, entry, "llm_face_recognition", False)),
            "llm_face_autotrain": bool(
                _runtime_opt(hass, entry, "llm_face_autotrain", False)),
            "recognition_source": str(
                _runtime_opt(hass, entry, "recognition_source", "both") or "both"),
            # Per-resident LLM training progress / graduation for the Faces tab.
            "calibration": calibration,
            "aliases": alias_map,
            "unflagged_persons": unflagged,
        })
    except Exception as exc:
        _LOGGER.exception("ws_faces failed: %s", exc)
        connection.send_error(msg["id"], "faces_failed", str(exc))


async def _add_labelled_face(hass: HomeAssistant, msg: dict) -> bool:
    """Someone named the face on a card: add the photo to that person's training,
    and score the LLM matcher: on its guess when it made one, otherwise by testing
    it on the new photo. False if not stored."""
    import base64
    from . import face_roster, guest_roster, llm_recognition, recognition
    try:
        raw = base64.b64decode(str(msg["image"]).split(",", 1)[-1])
    except ValueError:
        return False
    camera = msg.get("camera_entity") or ""
    # An uploaded file says nothing about the light outside right now.
    bucket = recognition._lighting_bucket(hass) if camera else "day"
    guessed = (msg.get("guessed") or "").strip()
    if guessed and not recognition.answer_llm_guess(camera, guessed):
        guessed = ""    # judged already

    def _store():
        name = face_roster.canonical_name(msg["name"]) or msg["name"]
        # Read before storing, so the matcher is never shown the photo it's tested on.
        others = ({} if recognition.has_manual_photo(name, raw)
                  else llm_recognition.reference_photos())
        if not recognition.add_manual_reference_sync(name, raw, bucket=bucket, camera=camera):
            return None
        if not face_roster.is_resident(name) and not guest_roster.is_known_guest(name):
            # Photos only count for people JARVIS knows. A guest is the safe
            # default: guests never stand an intrusion alert down.
            guest_roster.set_guest(name)
        right = True
        if guessed:
            said = face_roster.canonical_name(guessed) or guessed
            right = said.strip().lower() == name.strip().lower()
            recognition.record_llm_calibration(
                said, "agreed" if right else "wrong_person",
                source="user_confirmed" if right else "user_correction")
        return name, right, others

    done = await hass.async_add_executor_job(_store)
    if not done:
        return False
    name, right, others = done
    jarvis_log("CAMERA", f"Face photo added: {name}"
               + ("" if right else f" (the guess was {guessed})"))
    if not guessed and others:
        hass.async_create_task(llm_recognition.calibrate_enrollment(
            hass, name, base64.b64encode(raw).decode(), others))
    return True


def _read_jpeg_data_url(path: Optional[str]) -> Optional[str]:
    """Read a private JPEG file on disk and return a ``data:image/jpeg;base64,…``
    URL, or None if missing/empty. Blocking I/O — call on the executor."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            raw = f.read()
        if not raw:
            return None
        import base64
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("read jpeg data url failed for %s: %s", path, exc)
        return None


def _read_reference_data_url(name: str) -> Optional[str]:
    """Read a resident's enrolled reference photo and return it as a
    ``data:image/jpeg;base64,…`` URL, or None if there is no reference. Does
    file I/O — call on the executor. Never raises.

    Reference photos live privately under ``<config>/jarvis/faces_ref`` (NOT in
    ``www``, so they are never exposed at an unauthenticated ``/local`` URL).
    Serving the bytes inline over this authenticated websocket is how the panel
    displays the photo the user uploaded without weakening that privacy (#394)."""
    try:
        from . import recognition
        return _read_jpeg_data_url(recognition.face_reference_path(name))
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("read reference failed for %s: %s", name, exc)
        return None


def _read_face_snapshot_data_url(key: str) -> Optional[str]:
    """Read a private recognition-time face snapshot (``<config>/jarvis/faces_snap``)
    and return it as an inline JPEG data URL (#751). Executor-only; never raises."""
    try:
        from . import recognition
        return _read_jpeg_data_url(recognition.face_snapshot_path(key))
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("read face snapshot failed for %s: %s", key, exc)
        return None


def _read_intrusion_snapshot_data_url(filename: str) -> Optional[str]:
    """Read a private intrusion snapshot (``<config>/jarvis/intrusion_snaps``)
    and return it as an inline JPEG data URL (#751). Executor-only; never raises."""
    try:
        from . import intrusion
        return _read_jpeg_data_url(intrusion.snapshot_path(filename))
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("read intrusion snapshot failed for %s: %s", filename, exc)
        return None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/face_reference",
    vol.Required("name"): str,
})
@websocket_api.async_response
async def ws_face_reference(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Return one resident's enrolled reference photo as an inline data URL so
    the Faces panel can show the snapshot the user uploaded (#394). Admin-only:
    the handler takes an arbitrary resident name, so it cannot be tied to the
    requesting household member's own data; a non-admin user must not be able to
    pull another resident's enrolled face (CWE-862, defense in depth)."""
    try:
        data_url = await hass.async_add_executor_job(
            _read_reference_data_url, msg["name"])
        connection.send_result(msg["id"], {"image": data_url})
    except Exception as exc:
        _LOGGER.exception("ws_face_reference failed: %s", exc)
        connection.send_error(msg["id"], "face_reference_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/face_snapshot",
    vol.Required("key"): str,
})
@websocket_api.async_response
async def ws_face_snapshot(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Return a private recognition-time face snapshot as an inline data URL for
    the Faces panel (#751). Admin-only: it takes an arbitrary snapshot key and
    so cannot be scoped to the caller's own data (CWE-862, defense in depth)."""
    try:
        data_url = await hass.async_add_executor_job(
            _read_face_snapshot_data_url, msg["key"])
        connection.send_result(msg["id"], {"image": data_url})
    except Exception as exc:
        _LOGGER.exception("ws_face_snapshot failed: %s", exc)
        connection.send_error(msg["id"], "face_snapshot_failed", str(exc))


def _read_gallery_frame_data_url(name: str, frame_id: str) -> Optional[str]:
    """Read one enrolled gallery frame (primary slot or a gallery file) as an
    inline JPEG data URL (#922). Executor-only; never raises. The frame id is
    re-validated against the person's own storage before any read."""
    try:
        from . import recognition
        path = recognition._resolve_gallery_frame_path(name, frame_id)
        return _read_jpeg_data_url(path)
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("read gallery frame failed for %s: %s", name, exc)
        return None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/face_gallery_frame",
    vol.Required("name"): str,
    vol.Required("frame_id"): str,
})
@websocket_api.async_response
async def ws_face_gallery_frame(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Return one enrolled training photo as an inline data URL for the Faces
    gallery modal (#922). Admin-only: it takes an arbitrary person name and
    frame id, so it cannot be tied to the requesting household member's own
    data (CWE-862, defense in depth) — same bar as ws_face_reference."""
    try:
        data_url = await hass.async_add_executor_job(
            _read_gallery_frame_data_url, msg["name"], msg["frame_id"])
        connection.send_result(msg["id"], {"image": data_url})
    except Exception as exc:
        _LOGGER.exception("ws_face_gallery_frame failed: %s", exc)
        connection.send_error(msg["id"], "face_gallery_frame_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/face_gallery",
    vol.Required("action"): str,
    vol.Optional("name"): str,
    vol.Optional("frame_id"): str,
    vol.Optional("from_name"): str,
    vol.Optional("to_name"): str,
})
@websocket_api.async_response
async def ws_face_gallery(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Per-person training-photo gallery (#922): list one person's enrolled
    photos newest-first, delete one photo, move one photo onto another
    person (per-frame reclassify, false-match fix), or rename a person's
    whole photo collection (and their resident/guest entry with it).
    Admin-only like ws_face_reference: every action takes an arbitrary
    person name. All file I/O runs on the executor."""
    from . import face_roster, guest_roster, recognition
    try:
        action = msg.get("action")
        if action == "list":
            if not msg.get("name"):
                connection.send_error(msg["id"], "face_gallery_failed", "name required")
                return
            frames = await hass.async_add_executor_job(
                recognition.list_gallery_frames, msg["name"])
            connection.send_result(msg["id"], {"name": msg["name"], "frames": frames})
            return
        if action == "delete":
            if not msg.get("name") or not msg.get("frame_id"):
                connection.send_error(msg["id"], "face_gallery_failed", "name and frame_id required")
                return
            ok = await hass.async_add_executor_job(
                recognition.delete_gallery_frame, msg["name"], msg["frame_id"])
            if not ok:
                connection.send_error(msg["id"], "face_gallery_failed", "no such photo")
                return
            jarvis_log("CAMERA", f"Gallery photo deleted: {msg['name']} ({msg['frame_id']})")
            connection.send_result(msg["id"], {"ok": True})
            return
        if action == "move":
            from_name, to_name, frame_id = msg.get("from_name"), msg.get("to_name"), msg.get("frame_id")
            if not (from_name and to_name and frame_id):
                connection.send_error(msg["id"], "face_gallery_failed", "from_name, to_name and frame_id required")
                return
            if not (face_roster.is_resident(to_name) or guest_roster.is_known_guest(to_name)):
                connection.send_error(
                    msg["id"], "face_gallery_failed",
                    f"{to_name} isn't a resident or known guest — check the spelling, or add them first")
                return
            res = await hass.async_add_executor_job(
                recognition.move_gallery_frame, from_name, to_name, frame_id)
            if not res.get("moved"):
                connection.send_error(msg["id"], "face_gallery_failed", "nothing to move")
                return
            jarvis_log("CAMERA", f"Gallery photo reclassified: {from_name} → {to_name}")
            connection.send_result(msg["id"], {"ok": True})
            return
        if action == "move_all":
            from_name, to_name = msg.get("from_name"), msg.get("to_name")
            if not (from_name and to_name):
                connection.send_error(msg["id"], "face_gallery_failed", "from_name and to_name required")
                return
            if not (face_roster.is_resident(to_name) or guest_roster.is_known_guest(to_name)):
                connection.send_error(
                    msg["id"], "face_gallery_failed",
                    f"{to_name} isn't a resident or known guest — check the spelling, or add them first")
                return
            res = await hass.async_add_executor_job(
                recognition.reassign_references, from_name, to_name)
            if not res or not res.get("moved"):
                connection.send_error(msg["id"], "face_gallery_failed", "nothing to move")
                return
            jarvis_log(
                "CAMERA",
                f"Gallery photos moved (all): {from_name} → {to_name} ({res.get('moved')} photo(s), {res.get('mode')})")
            connection.send_result(msg["id"], {"ok": True, "moved": res.get("moved"), "mode": res.get("mode")})
            return
        if action == "rename":
            from_name, to_name = msg.get("from_name"), msg.get("to_name")
            if not (from_name and to_name):
                connection.send_error(msg["id"], "face_gallery_failed", "from_name and to_name required")
                return
            if from_name.strip().lower() == to_name.strip().lower():
                connection.send_error(msg["id"], "face_gallery_failed", "that is the same person")
                return
            if face_roster.is_resident(to_name) or guest_roster.is_known_guest(to_name):
                connection.send_error(
                    msg["id"], "face_gallery_failed",
                    f"{to_name} already exists — pick a fresh name (rename does not merge two people)")
                return
            def _rename():
                moved = recognition.rename_person_photos(from_name, to_name)
                if face_roster.is_resident(from_name):
                    face_roster.add_resident(to_name)
                    face_roster.remove_resident(from_name)
                elif guest_roster.is_known_guest(from_name):
                    note = guest_roster.note_for(from_name)
                    guest_roster.set_guest(to_name, note)
                    guest_roster.remove_guest(from_name)
                return moved
            await hass.async_add_executor_job(_rename)
            jarvis_log("CAMERA", f"Face collection renamed: {from_name} → {to_name}")
            connection.send_result(msg["id"], {"ok": True})
            return
        connection.send_error(msg["id"], "face_gallery_failed", f"unknown action: {action}")
    except Exception as exc:
        _LOGGER.exception("ws_face_gallery failed: %s", exc)
        connection.send_error(msg["id"], "face_gallery_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/intrusion_snapshot",
    vol.Required("filename"): str,
})
@websocket_api.async_response
async def ws_intrusion_snapshot(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Return a private intrusion snapshot as an inline data URL for the
    Intrusion card and log (#751). Admin-only: it takes an arbitrary filename
    and so cannot be scoped to the caller's own data (CWE-862, defense in depth)."""
    try:
        data_url = await hass.async_add_executor_job(
            _read_intrusion_snapshot_data_url, msg["filename"])
        connection.send_result(msg["id"], {"image": data_url})
    except Exception as exc:
        _LOGGER.exception("ws_intrusion_snapshot failed: %s", exc)
        connection.send_error(msg["id"], "intrusion_snapshot_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/voices",
    vol.Optional("action"): vol.In(["list", "enroll", "identify", "forget", "download"]),
    vol.Optional("name"): str,
    vol.Optional("audio"): str,   # base64 WAV clip for enroll/identify (Path B)
})
@websocket_api.async_response
async def ws_voices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Voices panel (vocal biometrics, Path B; #397): enrolled voiceprints and
    the live in-process speaker. Writes (enroll / forget) require an admin; the
    list/identify reads stay open like the rest of the panel. Audio is embedded
    on the executor (model inference) and only the embedding is kept — never the
    clip."""
    try:
        from . import voice_roster, speaker_id, voice_recognition, speaker_nn
        action = msg.get("action", "list")
        if action in ("enroll", "forget", "download") and _deny_non_admin(connection, msg):
            return

        if action == "download":
            # Fetch (or re-fetch) the frozen numpy speaker model on demand. A
            # fresh download reloads the entry (after we reply) so the speaker-ID
            # STT tee registers.
            from . import speaker_model
            st = await speaker_model.async_ensure_model(hass, force=True)
            connection.send_result(msg["id"], {"provision": st})
            if st.get("downloaded"):
                entry0 = _get_entry(hass)
                if entry0 is not None:
                    hass.async_create_background_task(
                        hass.config_entries.async_reload(entry0.entry_id),
                        name="jarvis_reload_after_speaker_model")
            return

        if action == "enroll" and msg.get("name") and msg.get("audio"):
            import base64
            try:
                raw = base64.b64decode(str(msg["audio"]).split(",", 1)[-1])
            except Exception:
                raw = b""
            emb = await hass.async_add_executor_job(speaker_id.embed_wav, raw)
            if not emb:
                connection.send_error(
                    msg["id"], "enroll_failed",
                    "could not embed that clip (backend off, clip too short, or unreadable)")
                return
            ok = await hass.async_add_executor_job(
                voice_roster.enroll, msg["name"], emb)
            if not ok:
                connection.send_error(msg["id"], "enroll_failed",
                                      "could not store the voiceprint")
                return
            jarvis_log("VOICE", f"Voiceprint enrolled: {msg['name']}")

        elif action == "forget" and msg.get("name"):
            await hass.async_add_executor_job(voice_roster.remove, msg["name"])
            jarvis_log("VOICE", f"Voiceprint removed: {msg['name']}")

        elif action == "identify" and msg.get("audio"):
            import base64
            try:
                raw = base64.b64decode(str(msg["audio"]).split(",", 1)[-1])
            except Exception:
                raw = b""
            emb = await hass.async_add_executor_job(speaker_id.embed_wav, raw)
            match = await hass.async_add_executor_job(speaker_id.identify, emb) if emb else None
            connection.send_result(msg["id"], {"match": match})
            return

        entry = _get_entry(hass)
        profiles = await hass.async_add_executor_job(_voice_profiles_summary)
        md = await hass.async_add_executor_job(speaker_id.model_dir)
        backend = await hass.async_add_executor_job(speaker_id.backend_available)
        model_present = await hass.async_add_executor_job(speaker_nn.model_present, md)
        connection.send_result(msg["id"], {
            "profiles": profiles,
            "current": voice_recognition.current_local_speaker(),
            "local_enabled": _as_bool(_runtime_opt(hass, entry, "voice_recognition_local", False)),
            "delegate_stt": str(_runtime_opt(hass, entry, "voice_recognition_delegate_stt", "") or ""),
            "model_path": str(_runtime_opt(hass, entry, "voice_embedding_model_path", "") or ""),
            "model_dir": md,
            "model_present": bool(model_present),
            "engine": "numpy",
            "backend_available": bool(backend),
        })
    except Exception as exc:
        _LOGGER.exception("ws_voices failed: %s", exc)
        connection.send_error(msg["id"], "voices_failed", str(exc))


def _voice_profiles_summary() -> list:
    """Enrolled voiceprints as display rows (no embeddings) for the panel."""
    try:
        from . import voice_roster
        return [
            {"name": p["name"], "count": p["count"], "updated": p.get("updated", 0)}
            for p in voice_roster.all_profiles()
        ]
    except Exception:
        return []


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/mutes",
    vol.Optional("action"): vol.In(["list", "mute", "unmute", "clear"]),
    vol.Optional("entity_id"): str,
    vol.Optional("category"): str,
})
@websocket_api.async_response
async def ws_mutes(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Manage the announcement mute list from the panel (#181): the entities and
    categories JARVIS has been told to stop announcing (without excluding them
    from observation). Persisted across restarts by output_gate."""
    try:
        from . import output_gate
        action = msg.get("action", "list")
        if action in ("mute", "unmute", "clear") and _deny_non_admin(connection, msg):
            return
        eid = msg.get("entity_id")
        cat = msg.get("category")
        if action == "mute" and (eid or cat):
            await hass.async_add_executor_job(
                lambda: output_gate.shush(entity_id=eid, category=cat))
            jarvis_log("OBSERVER", f"Muted announcements: {eid or cat}")
        elif action == "unmute" and (eid or cat):
            await hass.async_add_executor_job(
                lambda: output_gate.unshush(entity_id=eid, category=cat))
            jarvis_log("OBSERVER", f"Unmuted announcements: {eid or cat}")
        elif action == "clear":
            await hass.async_add_executor_job(output_gate.unshush)
            jarvis_log("OBSERVER", "Cleared all announcement mutes")
        mutes = await hass.async_add_executor_job(output_gate.current_mutes)
        connection.send_result(msg["id"], mutes)
    except Exception as exc:
        _LOGGER.exception("ws_mutes failed: %s", exc)
        connection.send_error(msg["id"], "mutes_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/voice_confirm_test",
})
@websocket_api.async_response
async def ws_voice_confirm_test(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Fire the assist_satellite.announce test (v6.67.0) — the 'does it come out
    the Nest?' check that decides whether native voice-confirm works. The user
    listens and picks native vs gated based on whether they heard it."""
    try:
        from . import voice_confirm
        res = await voice_confirm.announce_test(hass)
        connection.send_result(msg["id"], res)
    except Exception as exc:
        _LOGGER.exception("ws_voice_confirm_test failed: %s", exc)
        connection.send_error(msg["id"], "test_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/announce",
    vol.Required("message"): str,
    vol.Optional("to"): str,       # person/room; blank = broadcast to all (#540)
    vol.Optional("from"): str,
    vol.Optional("speakers"): [str],  # explicit media_player entity_ids; blank/omitted = all (#552/panel)
    vol.Optional("speaker"): str,     # single media_player entity_id convenience
})
@websocket_api.async_response
async def ws_announce(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """#540: speak a typed message on the household speakers — the panel's TTS
    compose box. With a recipient it's a person-framed relay ("Message for
    Dad: …"); with none it's a plain broadcast ("Announcement: …"). Optional
    ``speakers`` / ``speaker`` target specific media_player(s) instead of
    broadcasting to all (#552/panel). Wraps the same relay backend the
    relay_message agent tool uses."""
    if _deny_non_admin(connection, msg):
        return
    text = str(msg.get("message", "")).strip()
    if not text:
        connection.send_error(msg["id"], "empty_message", "message is required")
        return
    # Explicit speaker selection from the Chat-tab picker: a list, a single
    # convenience "speaker", or neither (broadcast to all announcement speakers).
    raw_speakers = msg.get("speakers") or []
    single_speaker = str(msg.get("speaker", "") or "").strip()
    target_speakers = [str(s).strip() for s in raw_speakers if str(s).strip()]
    if single_speaker and single_speaker not in target_speakers:
        target_speakers.append(single_speaker)
    try:
        from . import relay
        res = await relay.async_relay(
            hass,
            str(msg.get("to", "")).strip(),
            text,
            str(msg.get("from", "")).strip() or None,
            speakers=target_speakers or None,
        )
        if res.get("success"):
            # Don't log the user-typed recipient — the debug log is readable by
            # non-admins (jarvis/get_debug_log), so keep household names out of it.
            jarvis_log("AGENT", "panel announce sent")
            connection.send_result(msg["id"], res)
        else:
            connection.send_error(msg["id"], "announce_failed",
                                  res.get("error", "announcement failed"))
    except Exception as exc:
        _LOGGER.exception("ws_announce failed: %s", exc)
        connection.send_error(msg["id"], "announce_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/place_call",
    vol.Required("to"): str,              # saved SIP contact name, or a number
    vol.Optional("message"): str,         # optional line spoken when it connects
})
@websocket_api.async_response
async def ws_place_call(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """M16: place a SIP call from the Chat-tab Call & Text box. The owner pressed
    Call, so this is their own explicit action — ``confirm`` is set, which lets
    sip_call ring a typed number as well as a saved contact; its block on
    emergency/short-code numbers, rate limit and transport check still apply.
    Admin-only, like every panel action that leaves the house."""
    if _deny_non_admin(connection, msg):
        return
    to = str(msg.get("to", "")).strip()
    if not to:
        connection.send_error(msg["id"], "empty_to", "who should I call?")
        return
    try:
        from . import sip_call
        res = await sip_call.place_call(
            hass, to=to,
            message=(str(msg.get("message", "")).strip() or None),
            confirm=True,
        )
        if res.get("success"):
            # Don't log the typed number — the debug log is readable by non-admins.
            jarvis_log("AGENT", "panel call placed")
            connection.send_result(msg["id"], res)
        else:
            connection.send_error(msg["id"], "call_failed",
                                  res.get("error", "the call couldn't be placed"))
    except Exception as exc:
        _LOGGER.exception("ws_place_call failed: %s", exc)
        connection.send_error(msg["id"], "call_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/send_text",
    vol.Required("to"): str,              # saved contact name, owner, or a number
    vol.Required("message"): str,
})
@websocket_api.async_response
async def ws_send_text(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """M16: send a text from the Chat-tab Call & Text box. The owner typed the
    recipient, so an un-listed number is allowed here (``allow_unapproved``) —
    the agent texting tool never sets that. Transport check, rate limit and dedup
    live in sms_link. Admin-only."""
    if _deny_non_admin(connection, msg):
        return
    to = str(msg.get("to", "")).strip()
    text = str(msg.get("message", "")).strip()
    if not to:
        connection.send_error(msg["id"], "empty_to", "who should I text?")
        return
    if not text:
        connection.send_error(msg["id"], "empty_message", "message is required")
        return
    try:
        from . import sms_link
        res = await sms_link.async_send_text(hass, to, text,
                                             allow_unapproved=True, kind="panel")
        if res.get("success"):
            jarvis_log("AGENT", "panel text sent")
            connection.send_result(msg["id"], res)
        else:
            connection.send_error(msg["id"], "text_failed",
                                  res.get("error", "the text couldn't be sent"))
    except Exception as exc:
        _LOGGER.exception("ws_send_text failed: %s", exc)
        connection.send_error(msg["id"], "text_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/vision_chat",
    vol.Required("image"): str,          # data: URL of the shared image
    vol.Optional("text"): str,           # the owner's question about it
})
@websocket_api.async_response
async def ws_vision_chat(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """M18 (gap 10): answer a question about an image the owner shares in the
    panel chat, routed to the Vision role. The image is held only for this one
    turn — never stored, cached or logged — so there is nothing for another
    resident to retrieve later. Off switch: photo_chat_enabled."""
    try:
        from . import owner_confirm, vision_chat
        # They've moved on: a later "yes" is about the photo, not an older question.
        owner_confirm.discard_user(str(getattr(
            getattr(connection, "user", None), "id", "") or ""))
        honorific = str(_runtime_opt(hass, None, "honorific", "") or "").strip()
        res = await vision_chat.ask(
            hass,
            text=str(msg.get("text", "") or ""),
            image=str(msg.get("image", "") or ""),
            honorific=honorific or None,
        )
        if res.get("ok"):
            jarvis_log("AGENT", "panel photo question answered")
            connection.send_result(msg["id"], {"response": res.get("response", "")})
        else:
            connection.send_error(msg["id"], "vision_chat_failed",
                                  res.get("error", "could not analyse the image"))
    except Exception as exc:
        _LOGGER.exception("ws_vision_chat failed: %s", exc)
        connection.send_error(msg["id"], "vision_chat_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/diagnostics",
})
@websocket_api.async_response
async def ws_diagnostics(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Core dependency health for the panel (v6.60.0): LLM, embeddings, TTS,
    STT. Returns per-service status so the user can see at a glance what's up
    and get a specific reason for anything down."""
    try:
        from . import diagnostics
        res = await diagnostics.run_service_health(hass)
        connection.send_result(msg["id"], res)
    except Exception as exc:
        _LOGGER.exception("ws_diagnostics failed: %s", exc)
        connection.send_error(msg["id"], "diagnostics_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/download_diagnostics",
})
@websocket_api.async_response
async def ws_download_diagnostics(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Build the full JARVIS diagnostics dump and hand it to the panel so the user
    can download it straight from Settings → General, without HA's own "Download
    diagnostics" button (v9.78.0+). It returns exactly what that button would —
    ``async_get_config_entry_diagnostics`` — which is credential-redacted and run
    through ``_json_safe`` so the payload is always strict, parseable JSON. Admin
    only, since the dump includes (redacted) config and recent logs."""
    if _deny_non_admin(connection, msg):
        return
    try:
        from . import diagnostics
        from .const import DOMAIN
        entries = hass.config_entries.async_entries(DOMAIN)
        entry = entries[0] if entries else None
        data = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
        connection.send_result(msg["id"], data)
    except Exception as exc:
        _LOGGER.exception("ws_download_diagnostics failed: %s", exc)
        connection.send_error(msg["id"], "diagnostics_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/soak_export",
})
@websocket_api.async_response
async def ws_soak_export(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Build the MCU certification soak-evidence artifact and hand it to the panel
    to download as one JSON file (M23 soak + sign-off). Unlike the diagnostics
    dump, this is metrics-only and PII-scrubbed — safe for the owner to share for
    the certification sign-off on the public repo. Admin only."""
    if _deny_non_admin(connection, msg):
        return
    try:
        from . import soak_export
        from .const import DOMAIN
        entries = hass.config_entries.async_entries(DOMAIN)
        entry = entries[0] if entries else None
        data = await soak_export.async_build_soak_evidence(hass, entry)
        connection.send_result(msg["id"], data)
    except Exception as exc:
        _LOGGER.exception("ws_soak_export failed: %s", exc)
        connection.send_error(msg["id"], "soak_export_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/semantic_search",
    vol.Required("action"): vol.In(["status", "enable", "disable", "test"]),
})
@websocket_api.async_response
async def ws_semantic_search(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Local semantic search control (v6.57.0). Instead of ChromaDB (whose
    onnxruntime dep has no Python-3.14 wheel), JARVIS embeds via the Ollama
    server it already uses and stores vectors in its own SQLite DB. This
    reports status, toggles it on/off, and runs a live embedding health check."""
    action = msg["action"]
    try:
        from . import embeddings, jarvis_config
        if action in ("enable", "disable") and _deny_non_admin(connection, msg):
            return
        if action == "enable":
            await hass.async_add_executor_job(
                jarvis_config.set, "semantic_search", True
            )
            await hass.async_add_executor_job(embeddings.init_store)
            res = await embeddings.probe(hass)
            res["enabled"] = True
            if res.get("ok"):
                jarvis_log("AGENT", f"semantic search enabled "
                                    f"(Ollama {res.get('model')}, dim "
                                    f"{res.get('dim')}) — re-ingest to embed docs")
            else:
                jarvis_log("AGENT", f"semantic search enabled but Ollama not "
                                    f"ready: {res.get('error')}")
            connection.send_result(msg["id"], res)
        elif action == "disable":
            await hass.async_add_executor_job(
                jarvis_config.set, "semantic_search", False
            )
            jarvis_log("AGENT", "semantic search disabled — keyword (FTS) active")
            connection.send_result(msg["id"], {"enabled": False, "ok": True})
        elif action == "test":
            res = await embeddings.probe(hass)
            connection.send_result(msg["id"], res)
        else:  # status
            enabled = bool(jarvis_config.get("semantic_search", False))
            base = embeddings._ollama_base()
            vcount = await hass.async_add_executor_job(embeddings.vector_count)
            connection.send_result(msg["id"], {
                "enabled": enabled,
                "ollama_configured": bool(base),
                "base": base or "",
                "model": embeddings._model(),
                "vector_count": vcount,
            })
    except Exception as exc:
        _LOGGER.exception("ws_semantic_search failed: %s", exc)
        connection.send_error(msg["id"], "semantic_search_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/documents",
    vol.Required("action"): vol.In(["status", "ingest", "search", "upload",
                                    "scan_watch", "delete"]),
    vol.Optional("query"): str,
    vol.Optional("filename"): str,
    vol.Optional("content"): str,        # base64 for upload
})
@websocket_api.async_response
async def ws_documents(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Document library control for the panel. status / ingest (rescan) /
    search / upload (base64 file → save + ingest) / scan_watch (pull new files
    from configured watch folders) / delete (remove a source). The retrieval
    JARVIS uses in conversation is the search_documents agent tool; this exposes
    the same store to the UI (v6.55.0; upload+watch v6.59.0)."""
    action = msg["action"]
    try:
        from . import documents
        if action in ("ingest", "upload", "scan_watch", "delete") \
                and _deny_non_admin(connection, msg):
            return
        if action == "status":
            res = await hass.async_add_executor_job(documents.library_status)
        elif action == "ingest":
            res = await documents.ingest_directory_async(hass)
            extra = (f", {res.get('embedded_chunks',0)} embedded"
                     if res.get("semantic") else "")
            jarvis_log("AGENT", f"documents ingested via panel: "
                                f"{res.get('files_ingested',0)} files, "
                                f"{res.get('total_chunks',0)} chunks{extra}")
        elif action == "upload":
            res = await documents.save_and_ingest_upload(
                hass, msg.get("filename", ""), msg.get("content", ""))
            if res.get("ok"):
                jarvis_log("AGENT", f"document uploaded: {res.get('filename')} "
                                    f"({res.get('chunks',0)} chunks)")
        elif action == "scan_watch":
            res = await documents.scan_watch_folders(hass)
            if res.get("new_files"):
                jarvis_log("AGENT", f"watch-folder scan: {res['new_files']} "
                                    f"new document(s) ingested")
        elif action == "delete":
            res = await hass.async_add_executor_job(
                documents.delete_source, msg.get("filename", ""))
            if res.get("ok"):
                jarvis_log("AGENT", f"document removed: {msg.get('filename')}")
        else:  # search
            hits = await documents.search_documents_async(
                hass, msg.get("query", ""), 5)
            res = {"results": hits}
        connection.send_result(msg["id"], res)
    except Exception as exc:
        _LOGGER.exception("ws_documents failed: %s", exc)
        connection.send_error(msg["id"], "documents_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/mmwave_overview",
})
@websocket_api.async_response
async def ws_mmwave_overview(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Per-area mmWave presence overview for the residence tab (v6.53.0).

    Distinct from the generic area grid: this reports *only* rooms with
    presence/occupancy/motion sensors, and for each the live sensor breakdown —
    how many sensors, how many currently detecting, the freshest detection age —
    so the panel can show genuine mmWave coverage and live state rather than a
    binary 'occupied' flag that could come from a door contact."""
    import time as _t
    try:
        from . import audio_routing
        rooms = []
        total_sensors = 0
        rooms_detecting = 0
        # Only real presence detectors: drop binary sensors that belong to a camera
        # (Frigate/Protect motion + object occupancy), which are video motion, not mmWave.
        from homeassistant.helpers import entity_registry as _er
        _reg = _er.async_get(hass)
        _CAM_PLATFORMS = {"frigate", "unifiprotect", "reolink", "amcrest", "onvif", "hikvision", "axis", "dahua", "blink", "ring", "nest", "tapo_control", "eufy_security"}
        _cam_devices = {en.device_id for en in _reg.entities.values() if en.domain == "camera" and en.device_id}
        def _is_camera_sensor(eid):
            en = _reg.async_get(eid)
            if en is None:
                return False
            return en.platform in _CAM_PLATFORMS or (en.device_id is not None and en.device_id in _cam_devices)
        for aid in _all_areas_with_anything(hass):
            sensors = [e for e in audio_routing.presence_entities_in_area(hass, aid) if not _is_camera_sensor(e)]
            if not sensors:
                continue
            detecting = 0
            freshest = None            # seconds since most-recent change
            sensor_rows = []
            for eid in sensors:
                st = hass.states.get(eid)
                if st is None:
                    continue
                on = st.state == "on"
                if on:
                    detecting += 1
                age = None
                try:
                    age = _t.time() - st.last_changed.timestamp()
                    if freshest is None or age < freshest:
                        freshest = age
                except Exception:
                    pass
                sensor_rows.append({
                    "entity_id": eid,
                    "name": (st.attributes.get("friendly_name") or eid),
                    "detecting": on,
                    "age": _format_duration(age),
                })
            total_sensors += len(sensor_rows)
            if detecting:
                rooms_detecting += 1
            rooms.append({
                "area_id": aid,
                "name": _area_name(hass, aid),
                "outdoor": _is_outdoor_area(hass, aid),
                "sensor_count": len(sensor_rows),
                "detecting_count": detecting,
                "state": ("detecting" if detecting else "clear"),
                "freshest": _format_duration(freshest),
                "sensors": sensor_rows,
            })
        # Detecting rooms first, then most-recently-active, then name
        rooms.sort(key=lambda r: (r["detecting_count"] == 0, r["name"].lower()))
        connection.send_result(msg["id"], {
            "rooms": rooms,
            "summary": {
                "rooms_with_mmwave": len(rooms),
                "rooms_detecting": rooms_detecting,
                "total_sensors": total_sensors,
            },
        })
    except Exception as exc:
        _LOGGER.exception("mmwave_overview failed: %s", exc)
        connection.send_error(msg["id"], "mmwave_overview_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/camera_location",
    vol.Required("entity_id"): str,
    vol.Required("mode"): vol.In(["auto", "indoor", "outdoor"]),
})
@websocket_api.async_response
async def ws_camera_location(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Designate a camera indoor/outdoor (or auto = heuristics), v6.49.0.
    Pins the exact entity id into the existing indoor_entities /
    outdoor_entities lists — outdoor.py's most-authoritative layer — so the
    designation immediately governs the intrusion investigator, the
    notable-outdoor-event filter, and the motion scan alike."""
    entity_id = str(msg["entity_id"])
    mode = str(msg["mode"])
    try:
        if not entity_id.startswith("camera.") or not hass.states.get(entity_id):
            connection.send_error(msg["id"], "unknown_camera", entity_id)
            return
        from . import jarvis_config, outdoor
        new_in, new_out = outdoor.set_entity_location(
            outdoor._cfg_list("indoor_entities"),
            outdoor._cfg_list("outdoor_entities"),
            entity_id, mode,
        )
        await hass.async_add_executor_job(
            jarvis_config.set_many,
            {"indoor_entities": new_in, "outdoor_entities": new_out},
        )
        jarvis_log("CONFIG", f"camera {entity_id} location → {mode.upper()}"
                             + ("" if mode != "auto" else " (heuristics)"))
        connection.send_result(msg["id"], {
            "ok": True, "cameras": _get_cameras(hass),
        })
    except Exception as exc:
        _LOGGER.exception("camera_location failed: %s", exc)
        connection.send_error(msg["id"], "camera_location_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/camera_diagnostics",
    vol.Optional("entity_id"): str,
})
@websocket_api.async_response
async def ws_camera_diagnostics(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """End-to-end probe of one camera's frame sources, plus a platform
    summary of every camera entity HA has — answers both "why is this tile
    blank" and "do my Nest entities even exist" in one call (v6.46.2)."""
    import asyncio as _aio
    try:
        summary = []
        platforms: dict[str, int] = {}
        try:
            from homeassistant.helpers import entity_registry as er
            reg = er.async_get(hass)
        except Exception:
            reg = None
        for st in hass.states.async_all("camera"):
            plat = None
            if reg:
                try:
                    e = reg.async_get(st.entity_id)
                    plat = e.platform if e else None
                except Exception:
                    plat = None
            platforms[plat or "?"] = platforms.get(plat or "?", 0) + 1
            summary.append({"entity_id": st.entity_id,
                            "state": st.state, "platform": plat})

        probe = None
        entity_id = msg.get("entity_id")
        if entity_id:
            from . import camera as cam
            try:
                probe = await _aio.wait_for(
                    cam.probe_camera(hass, str(entity_id)), timeout=30)
            except _aio.TimeoutError:
                probe = {"entity_id": entity_id, "tiers": [],
                         "verdict": "probe timed out after 30s "
                                    "(stream wake hanging?)"}
            jarvis_log("CAMERA", f"diag {entity_id}: {probe.get('verdict', '?')}")

        connection.send_result(msg["id"], {
            "summary": summary, "platforms": platforms, "probe": probe,
        })
    except Exception as exc:
        _LOGGER.exception("camera_diagnostics failed: %s", exc)
        connection.send_error(msg["id"], "camera_diag_failed", str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_area_sparklines",
})
@websocket_api.async_response
async def ws_get_area_sparklines(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Recent temp/humidity history per area, for dashboard sparklines.
    Deliberately a separate, slow-polled command — recorder history queries
    are heavier than the rest of the panel payload and shouldn't ride along
    on the fast real-time-triggered refresh."""
    try:
        entity_map: dict[str, dict[str, Optional[str]]] = {}
        for aid in _all_areas_with_anything(hass):
            t_eid, h_eid = _area_temp_humidity_entities(hass, aid)
            if t_eid or h_eid:
                entity_map[aid] = {"temp": t_eid, "humidity": h_eid}
        sparklines = await _get_area_sparklines(hass, entity_map)
        connection.send_result(msg["id"], {"sparklines": sparklines})
    except Exception as exc:
        _LOGGER.exception("get_area_sparklines failed: %s", exc)
        connection.send_error(msg["id"], "sparklines_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/goal_action",
    vol.Required("action"): vol.In(["cancel", "delete", "create"]),
    vol.Optional("goal_id"): int,
    vol.Optional("title"): str,
    vol.Optional("outcome"): str,
    vol.Optional("interval_min"): vol.Coerce(float),
    vol.Optional("deadline_minutes"): vol.Coerce(float),
    vol.Optional("steps"): [str],
})
@websocket_api.async_response
async def ws_goal_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Manage goals from the panel: create a new one, cancel an active one
    (keeps it in history), or delete one entirely (tidies the list). Goals also
    close themselves via the headless runner as before."""
    try:
        from . import goals
        action = msg["action"]
        if action == "create":
            outcome = str(msg.get("outcome", "") or "").strip()
            if not outcome:
                connection.send_error(msg["id"], "empty_outcome",
                                      "a goal needs an outcome to work toward")
                return
            title = str(msg.get("title", "") or "").strip()
            kwargs = {}
            if msg.get("interval_min") is not None:
                kwargs["check_interval_min"] = float(msg["interval_min"])
            if msg.get("deadline_minutes") is not None:
                kwargs["deadline_minutes"] = float(msg["deadline_minutes"])
            # #909: the panel can now send structured steps so a real multi-step
            # goal keeps its instructions (the old single-line input silently
            # truncated at 240 chars). goals.create normalises/limits them.
            steps = [str(s).strip() for s in (msg.get("steps") or [])
                     if str(s).strip()]
            if steps:
                kwargs["steps"] = steps
            res = await hass.async_add_executor_job(
                lambda: goals.create(title, outcome, **kwargs))
            if res.get("error"):
                connection.send_error(msg["id"], "create_failed", res["error"])
                return
            jarvis_log("LEARN", f"Goal created from panel: {title or outcome[:50]}")
            current_goals = await hass.async_add_executor_job(_get_goals)
            connection.send_result(msg["id"], {"ok": True, "goal": res,
                                               "goals": current_goals})
            return

        # cancel / delete both need a goal_id
        gid = msg.get("goal_id")
        if gid is None:
            connection.send_error(msg["id"], "missing_goal_id",
                                  f"{action} needs a goal_id")
            return
        gid = int(gid)
        if action == "delete":
            ok = await hass.async_add_executor_job(goals.delete, gid)
            jarvis_log("LEARN", f"Goal #{gid} deleted from panel (ok={ok})")
        else:  # cancel
            ok = await hass.async_add_executor_job(goals.cancel, gid)
            jarvis_log("LEARN", f"Goal #{gid} cancelled from panel (ok={ok})")
        current_goals = await hass.async_add_executor_job(_get_goals)
        connection.send_result(msg["id"], {"ok": bool(ok), "goals": current_goals})
    except Exception as exc:
        _LOGGER.exception("ws_goal_action failed: %s", exc)
        connection.send_error(msg["id"], "goal_action_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/get_person_routines",
})
@websocket_api.async_response
async def ws_get_person_routines(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Per-person learned routines, grouped by person, for the Memory panel.
    Admin-only: it returns every resident's behavioural routines at once, which
    can't be scoped to a single calling household member (CWE-862, defense in depth)."""
    try:
        routines = await hass.async_add_executor_job(_get_person_routines)
        connection.send_result(msg["id"], {"routines": routines})
    except Exception as exc:
        _LOGGER.exception("get_person_routines failed: %s", exc)
        connection.send_error(msg["id"], "person_routines_failed", str(exc))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "jarvis/forget_person_routine",
    vol.Required("routine_id"): int,
})
@websocket_api.async_response
async def ws_forget_person_routine(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete one learned per-person routine by id, then return the refreshed list
    (#594 — a supported way to clear a routine learned from noise).

    The id is carried as ``routine_id``: ``id`` is reserved by the HA WebSocket
    protocol for the message sequence number, so using it here would delete
    nothing (same gotcha as forget_knowledge)."""
    try:
        from . import person_patterns
        removed = await hass.async_add_executor_job(
            person_patterns.delete, int(msg["routine_id"]))
        routines = await hass.async_add_executor_job(_get_person_routines)
        connection.send_result(msg["id"], {"removed": removed, "routines": routines})
    except Exception as exc:
        _LOGGER.exception("forget_person_routine failed: %s", exc)
        connection.send_error(msg["id"], "forget_routine_failed", str(exc))
