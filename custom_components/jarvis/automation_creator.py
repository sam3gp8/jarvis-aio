"""
JARVIS Automation Creator (v5.6.0).

Registers a custom HA service + tool that allows JARVIS to create
Home Assistant automations from natural language instructions.

Usage via conversation: "JARVIS, create an automation that turns off
the living room lights at midnight."

The LLM generates the automation YAML, this module validates and
registers it with HA.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
import tempfile
import yaml
from typing import Any

from homeassistant.core import HomeAssistant

from .tool_driver import Done, run_tool_loop, supports_tools
# Re-exported: the composer's JSON parsing lives in the shared driver now, but
# tests and any caller still reach it here.
from .tool_driver import _extract_json, _extract_json_actions  # noqa: F401

_LOGGER = logging.getLogger(__name__)

# A HA entity_id / dotted service reference: domain.object_id, all lowercase.
_DOTTED_RE = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z0-9_]+$")

# Repeatable button/remote gestures (multi-press, hold). An event.* state trigger
# that pins attribute:event_type to one of these via `to:` won't re-fire when the
# gesture repeats back-to-back — the robust shape is a state-change trigger gated
# by a condition on event_type. Names vary by integration, so match on substrings.
_REPEATABLE_GESTURE_RE = re.compile(
    r"(double|triple|treble|quadruple|quad|penta|multi|many|"
    r"\b[2-9]x?\b|_[2-9]_|hold|held|long[_ ]?press|long[_ ]?hold|longpress)",
    re.IGNORECASE,
)


# Automation execution modes HA accepts.
_VALID_MODES = {"single", "restart", "queued", "parallel"}
# The only states a binary_sensor can ever report.
_BINARY_SENSOR_STATES = {"on", "off", "unavailable", "unknown"}
# Domains whose turn_on/off/toggle-style services only make sense aimed at an
# entity of the SAME domain (light.turn_on → light.*, never switch.*). The
# universal homeassistant.* services are deliberately excluded (they're allowed
# on any domain), as are read-only domains like sensor/binary_sensor.
_STRICT_ACTUATABLE_DOMAINS = {
    "light", "switch", "fan", "lock", "cover", "climate", "media_player",
    "humidifier", "vacuum", "siren", "input_boolean",
}
# Keys that make a mapping a real HA action step.
_VALID_ACTION_KEYS = {
    "action", "service", "delay", "wait_template", "wait_for_trigger", "choose",
    "if", "repeat", "parallel", "stop", "event", "scene", "variables", "device_id",
}
# Branding prefixes to strip before (re)applying "JARVIS · " exactly once, so a
# learned-suggestion alias ("JARVIS Learned: …") or an already-branded one doesn't
# compound into "JARVIS · JARVIS Learned: …".
_ALIAS_PREFIX_RE = re.compile(
    r"^(?:JARVIS\s*·\s*)+|^(?:JARVIS\s+Learned(?:\s*\(review\))?\s*:\s*)+", re.I)


def _clean_alias(alias: str) -> str:
    """Strip any leading JARVIS branding so the caller's real name is recovered."""
    s = (alias or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _ALIAS_PREFIX_RE.sub("", s, count=1).strip()
    return s or "automation"


def _slug_alias(clean_alias: str) -> str:
    """Strict, collision-resistant automation id from a cleaned alias."""
    slug = re.sub(r"[^a-z0-9]+", "_", clean_alias.lower()).strip("_")[:40] or "unnamed"
    return f"jarvis_auto_{slug}"


def _normalize_steps(value: Any, *, field: str):
    """Coerce a trigger/condition/action into a non-empty ``list[dict]``.
    Wraps a single dict; rejects strings, empty lists, and lists holding any
    non-dict item. Returns ``(steps, None)`` or ``(None, error_message)``."""
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list) or not value:
        return None, f"{field} must be a non-empty list of steps (got {type(value).__name__})"
    if any(not isinstance(item, dict) for item in value):
        return None, f"every {field} step must be a mapping, not a bare string or value"
    return value, None


def _is_step_or_steps(v: Any) -> bool:
    """True when ``v`` is a dict or a non-empty list of dicts."""
    if isinstance(v, dict):
        return True
    return isinstance(v, list) and bool(v) and all(isinstance(it, dict) for it in v)


def _csv_split(val: Any) -> list:
    """Split a comma-separated entity_id string; pass anything else through as [v]."""
    if isinstance(val, str) and "," in val:
        return [p.strip() for p in val.split(",")]
    return [val]


def _classify_entity(e: Any, entities: set, bad_entities: set | None) -> None:
    if not isinstance(e, str):
        return
    s = e.strip()
    if not s or "{{" in s or s in ("all", "none"):
        return
    if _DOTTED_RE.match(s):
        entities.add(s)
    elif bad_entities is not None:
        bad_entities.add(s)


def _classify_service(val: str, services: set, bad_services: set | None) -> None:
    s = val.strip()
    if "{{" in s:
        return
    if _DOTTED_RE.match(s):
        services.add(s)
    elif s and bad_services is not None:
        bad_services.add(s)


def _collect_refs(obj: Any, entities: set, services: set,
                  bad_entities: set | None = None, bad_services: set | None = None,
                  *, in_data: bool = False) -> None:
    """Walk a trigger/condition/action config and collect the entity_ids and
    service names it references. Dotted, HA-shaped names land in ``entities`` /
    ``services``; non-dotted ones (a hallucinated ``"Living Room Light"`` or
    ``"turn_on"``) land in the optional ``bad_*`` sets so a free-text name can be
    *flagged* instead of silently ignored. Templates (``{{ … }}``) and the
    sentinels ``all``/``none`` are skipped. ``service``/``action`` keys are only
    read as services at config level — never inside a ``data``/``response_variable``
    payload, where ``action`` can be a mobile-notification button id. Pure; never
    raises."""
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key == "entity_id":
                for e in (val if isinstance(val, list) else _csv_split(val)):
                    _classify_entity(e, entities, bad_entities)
            elif key in ("service", "action") and not in_data and isinstance(val, str):
                _classify_service(val, services, bad_services)
            else:
                _collect_refs(val, entities, services, bad_entities, bad_services,
                              in_data=in_data or key in ("data", "response_variable"))
    elif isinstance(obj, list):
        for item in obj:
            _collect_refs(item, entities, services, bad_entities, bad_services,
                          in_data=in_data)


def _as_list(v: Any) -> list:
    """Normalize a trigger/condition/action section to a list for iteration."""
    if isinstance(v, list):
        return v
    if not v:
        return []
    return [v]


def _walk_dicts(obj: Any):
    """Yield every dict nested anywhere inside ``obj`` (depth-first)."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk_dicts(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_dicts(item)


def _target_entities(d: dict) -> list:
    """Dotted entity_ids an action step points at — top-level, ``target``, or
    ``data`` (legacy service-data form)."""
    out: list = []
    srcs = [d.get("entity_id")]
    for holder in ("target", "data"):
        sub = d.get(holder)
        if isinstance(sub, dict):
            srcs.append(sub.get("entity_id"))
    for src in srcs:
        for e in (src if isinstance(src, list) else [src]):
            if isinstance(e, str) and _DOTTED_RE.match(e):
                out.append(e)
    return out


def _semantic_errors(trigger, condition, action) -> list[str]:
    """Structurally-valid-but-nonsensical mistakes a name check can't catch: an
    always-false sun window, a type-less trigger, an impossible binary_sensor
    state, a service aimed at the wrong domain, an action step with no action.
    Pure; fail-open (never raises)."""
    errors: list[str] = []
    try:
        for t in _as_list(trigger):
            if isinstance(t, dict) and not (t.get("trigger") or t.get("platform")):
                errors.append("a trigger is missing its 'trigger'/'platform' type")
            # An event.* entity state trigger carrying attribute:event_type + to: a
            # REPEATABLE button gesture (double/triple press, hold) fires only when
            # that value CHANGES, so the same gesture twice in a row never re-fires
            # (a known HA event-entity gotcha). One-shot event_types (a doorbell
            # 'ring', a camera 'person') are left alone — repeating them identically
            # back-to-back isn't the point. Nudge the gesture case to the robust shape.
            if (isinstance(t, dict)
                    and (t.get("trigger") or t.get("platform")) == "state"
                    and t.get("attribute") == "event_type"
                    and t.get("to") is not None):
                eids = t.get("entity_id")
                tos = t["to"] if isinstance(t["to"], list) else [t["to"]]
                if (any(isinstance(e, str) and e.startswith("event.")
                        for e in (eids if isinstance(eids, list) else [eids]))
                        and any(isinstance(v, str) and _REPEATABLE_GESTURE_RE.search(v)
                                for v in tos)):
                    errors.append(
                        "a state trigger on an event.* entity with attribute:"
                        "event_type + to: a repeatable gesture (double/triple press, "
                        "hold) will not re-fire when the same gesture repeats; trigger "
                        "on the entity's state change and gate the gesture with a "
                        "condition on attribute event_type")
        for d in list(_walk_dicts(trigger)) + list(_walk_dicts(condition)):
            eids = d.get("entity_id")
            if any(isinstance(e, str) and e.startswith("binary_sensor.")
                   for e in (eids if isinstance(eids, list) else [eids])):
                for k in ("to", "from", "state"):
                    v = d.get(k)
                    for vv in (v if isinstance(v, list) else [v]):
                        if (isinstance(vv, str) and vv and "{{" not in vv
                                and vv not in _BINARY_SENSOR_STATES):
                            errors.append(
                                f"binary_sensor {k}:'{vv}' is not a valid state "
                                "(use on/off/unavailable/unknown)")
        for d in _walk_dicts(condition):
            if (d.get("condition") == "sun" and d.get("after") == "sunset"
                    and d.get("before") == "sunrise"):
                errors.append(
                    "a sun condition with after:sunset AND before:sunrise is always "
                    "false (same-day AND); use {\"condition\":\"state\",\"entity_id\":"
                    "\"sun.sun\",\"state\":\"below_horizon\"}")
        for a in _as_list(action):
            if isinstance(a, dict) and not (set(a.keys()) & _VALID_ACTION_KEYS):
                errors.append("an action step has no valid action key "
                              "(action/service/delay/choose/…)")
        for d in _walk_dicts(action):
            svc = d.get("action") or d.get("service")
            if isinstance(svc, str) and "{{" not in svc and _DOTTED_RE.match(svc):
                sdom = svc.split(".")[0]
                if sdom in _STRICT_ACTUATABLE_DOMAINS:
                    for e in _target_entities(d):
                        edom = e.split(".")[0]
                        if edom != sdom:
                            errors.append(
                                f"action '{svc}' targets '{e}' in a different domain "
                                f"({edom} ≠ {sdom})")
    except Exception as exc:  # pragma: no cover - defensive, fail-open
        _LOGGER.debug("semantic validation error (ignored): %s", exc)
    return list(dict.fromkeys(errors))


def _known_services(hass: HomeAssistant) -> set:
    """The set of "domain.service" strings HA currently has registered."""
    out: set = set()
    try:
        for domain, svcs in (hass.services.async_services() or {}).items():
            for svc in svcs:
                out.add(f"{domain}.{svc}")
    except Exception:  # pragma: no cover - defensive
        pass
    return out


# ── Entity-context enrichment & home-capability discovery (spec P1 + P2) ──────
# The drafting model fails on the entities a flat "id — name" list can't describe:
# it can't see which media_player is a speaker GROUP, which `to:` values an event
# entity accepts (ring, …), or a person's live state — so it "confesses they're
# missing" and hallucinates (person.sam) or proxies (a plate sensor for a chime).
# A short, domain-specific suffix per entity + a services/TTS block fixes that.

def _entity_attr_hint(st: Any) -> str:
    """A compact, domain-specific suffix for an entity line so the model knows
    what a plain id can't tell it: a person's state, an event's valid trigger
    values, and whether a media_player is a speaker GROUP. Best-effort; '' on
    anything unexpected so it never breaks the candidate list."""
    try:
        dom = st.entity_id.split(".")[0]
        attrs = getattr(st, "attributes", None) or {}
        if dom == "person":
            state = getattr(st, "state", None)
            return f" [person · state: {state}]" if state else " [person]"
        if dom == "event":
            ets = attrs.get("event_types")
            dclass = attrs.get("device_class")
            kind = "button/remote" if dclass in ("button", "doorbell") else "event"
            if isinstance(ets, (list, tuple)) and ets:
                return (f" [{kind} · event_type one of: "
                        + ", ".join(str(e) for e in ets[:10])
                        + " · trigger on its state change, gate the gesture with a "
                        "condition on attribute event_type — see the trigger shapes]")
            return (f" [{kind} · trigger on its state change, gate on attribute "
                    "event_type — see the trigger shapes]")
        if dom == "media_player":
            members = attrs.get("group_members")
            if (isinstance(members, (list, tuple)) and members) or st.entity_id.endswith("_group"):
                return " [speaker group — targets every member at once]"
    except Exception:
        pass
    return ""


def _capability_context(hass: HomeAssistant) -> str:
    """A services/TTS block for the drafting prompt: the real notify.* services
    (so the model binds 'my Pixel 9 Pro' → notify.mobile_app_pixel_9_pro instead
    of falling back to notify.notify) and the configured TTS engine + JARVIS voice
    id (so tts.speak targets a real tts.* engine with the real voice, not a guess).
    Best-effort; returns '' when nothing can be discovered."""
    lines: list[str] = []
    try:
        notifies = sorted(
            f"notify.{s}" for s in (hass.services.async_services().get("notify", {}) or {}))
    except Exception:
        notifies = []
    if notifies:
        lines.append(
            "Notification services — use the EXACT service for the named device "
            "(a phone/watch/speaker), and only fall back to notify.notify when none "
            "matches:\n  " + ", ".join(notifies))
    tts_entity = voice = None
    try:
        from .tts_helper import find_best_tts_entity, voice_options
        tts_entity = find_best_tts_entity(hass)
        if tts_entity:
            voice = (voice_options(hass, tts_entity) or {}).get("voice")
    except Exception:
        tts_entity = voice = None
    if tts_entity:
        v = f", speaking in voice '{voice}'" if voice else ""
        lines.append(
            f"Text-to-speech — call action tts.speak with target.entity_id "
            f"'{tts_entity}' (the tts.* ENGINE, never a media_player){v}; name the "
            f"destination speaker under data.media_player_entity_id.")
    return "\n".join(lines)


# Concise, correct action-schema examples the LLM otherwise gets wrong at runtime
# (spec P3): tts.speak aimed at a media_player, and Android push keys flattened
# into data: instead of nested under data.data:.
_ACTION_SCHEMA_HINT = (
    "Action shapes — emit EXACTLY these (a wrong shape crashes at runtime):\n"
    '  tts.speak: {"action":"tts.speak","target":{"entity_id":"tts.<engine>"},'
    '"data":{"media_player_entity_id":"media_player.<speaker>","message":"...",'
    '"options":{"voice":"<voice_id>"}}}  — target is the tts.* ENGINE, the speaker '
    "goes in data.media_player_entity_id, NEVER the other way around.\n"
    '  High-priority mobile push: nest the Android options under data.data (NOT at '
    'the top of data): {"action":"notify.mobile_app_<device>","data":{"title":"...",'
    '"message":"...","data":{"ttl":0,"priority":"high","channel":"...",'
    '"importance":"high","tag":"..."}}}\n'
    "  Prefer a light.* entity over a switch.* of the same device when the request "
    "is about a lamp or light."
)


# Trigger shapes the LLM gets wrong for buttons, remotes and camera events (spec
# P3, M18 gap 21). The event.* entity is the modern surface for a button/remote
# gesture (single/double/triple/quadruple press, hold) and for an ONVIF camera
# event (line-crossing, person, vehicle, doorbell). The footgun: a state trigger
# with attribute:event_type + to: fires only when that attribute's VALUE changes,
# so the SAME gesture repeated (double, then double) never re-fires — a long-
# standing HA gotcha. Fire on the entity's state change (its state is a timestamp
# that updates on EVERY event) and gate the gesture with a condition instead.
_TRIGGER_SCHEMA_HINT = (
    "Trigger shapes for buttons, remotes and camera events (a wrong shape means the "
    "automation never fires, or fires only the first time):\n"
    "  Button / remote gesture, or a camera/ONVIF event entity (an event.* entity) — "
    "fire on EVERY event, then gate the gesture with a condition on the event_type "
    "attribute. Do NOT put attribute:event_type + to: on the trigger: it will not "
    "re-fire when the SAME gesture repeats. Emit:\n"
    '    "trigger":[{"trigger":"state","entity_id":"event.<button_or_camera>"}]\n'
    '    "condition":[{"condition":"state","entity_id":"event.<button_or_camera>",'
    '"attribute":"event_type","state":"<gesture>"}]\n'
    "  Use the EXACT gesture string from that entity's event_types list — names vary "
    "by integration ('single'/'double'/'triple', 'short_press'/'long_press', "
    "'press'/'hold', '1_single'/'2_double', and ONVIF classes like 'person'/'vehicle'/"
    "'line_crossing'). For a camera event, the event_type is the detection class.\n"
    "  \"While held\" (act only while a button is held down): a remote fires a hold "
    "gesture and a separate release gesture. Set an input_boolean.<x> on the hold "
    "gesture and clear it on the release gesture, then test input_boolean.<x> with a "
    "state condition wherever you need \"is held\".\n"
    "  Remote with NO event.* entity (some Zigbee/Z-Wave/deCONZ remotes): use a device "
    'trigger {"trigger":"device","domain":"<integration>","device_id":"<id>","type":'
    '"<e.g. remote_button_double_press>","subtype":"<button>"}, or a raw bus event '
    '{"trigger":"event","event_type":"<zha_event|deconz_event|…>","event_data":{…}}. '
    "The device_id and the type/subtype or event_data codes are integration-specific — "
    "search for the device or confirm the codes first; never invent them."
)


def validate_automation_config(
    hass: HomeAssistant, *, trigger, condition, action
) -> dict[str, Any]:
    """Check every entity_id and service a would-be automation references against
    what Home Assistant actually has, so JARVIS never installs an automation that
    silently refers to a guessed/misspelled name. Returns
    ``{"ok": bool, "invalid_entities": {bad: closest|None},
       "invalid_services": {bad: closest|None}}``. Best-effort and never raises;
    on any internal error it reports ``ok=True`` (fail-open — validation must
    never be what blocks a legitimate automation)."""
    try:
        entities: set = set()
        services: set = set()
        bad_entities: set = set()
        bad_services: set = set()
        for section in (trigger, condition, action):
            _collect_refs(section, entities, services, bad_entities, bad_services)

        known_entities = {s.entity_id for s in hass.states.async_all()}
        known_services = _known_services(hass)

        invalid_entities: dict = {}
        for e in sorted(entities):
            if e not in known_entities:
                match = difflib.get_close_matches(e, known_entities, n=1, cutoff=0.6)
                invalid_entities[e] = match[0] if match else None
        # Non-dotted strings that tried to be an entity ("Living Room Light") are
        # invalid by construction — flag them (best-effort nearest real id).
        for e in sorted(bad_entities):
            match = difflib.get_close_matches(
                e.lower().replace(" ", "_"), known_entities, n=1, cutoff=0.5)
            invalid_entities[e] = match[0] if match else None

        invalid_services: dict = {}
        for s in sorted(services):
            if s not in known_services:
                match = difflib.get_close_matches(s, known_services, n=1, cutoff=0.6)
                invalid_services[s] = match[0] if match else None
        # Non-dotted service/action strings ("turn_on") can never name a service.
        for s in sorted(bad_services):
            match = difflib.get_close_matches(s, known_services, n=1, cutoff=0.5)
            invalid_services[s] = match[0] if match else None

        return {
            "ok": not invalid_entities and not invalid_services,
            "invalid_entities": invalid_entities,
            "invalid_services": invalid_services,
            "semantic_errors": _semantic_errors(trigger, condition, action),
        }
    except Exception as exc:  # pragma: no cover - defensive, fail-open
        _LOGGER.debug("automation validation error (fail-open): %s", exc)
        return {"ok": True, "invalid_entities": {}, "invalid_services": {},
                "semantic_errors": []}


# ── Native HA schema validation + id-collision guard (spec P6) ────────────────

def _native_config_validator():
    """Home Assistant's OWN automation config-item validator, or None when HA is
    not importable (the unit sandbox). Isolated behind one function so a test can
    inject a stub and so an import failure can never raise into the caller."""
    try:
        from homeassistant.components.automation import config as _auto_cfg
    except Exception:
        return None
    return getattr(_auto_cfg, "async_validate_config_item", None)


async def _native_validate(hass, *, trigger, condition, action, mode) -> str | None:
    """Run the would-be automation through Home Assistant's own automation schema,
    so an invalid service payload or target is caught BEFORE anything is written.
    Returns an error string only on a clear schema rejection; returns None when it
    passes OR when HA's validator isn't available (fail-open — the name/semantic
    checks remain the baseline, and a validator-availability hiccup must never be
    what blocks a legitimate automation)."""
    validator = _native_config_validator()
    if validator is None:
        return None
    item: dict[str, Any] = {"trigger": trigger, "action": action, "mode": mode}
    if condition:
        item["condition"] = condition
    try:
        res = validator(hass, item)
        if hasattr(res, "__await__"):
            await res
        return None
    except Exception as exc:
        # Only a schema/validation rejection should block. Anything else (a
        # changed signature, a missing dependency) is a validator-availability
        # problem → fail open.
        if type(exc).__name__ in ("Invalid", "MultipleInvalid", "HomeAssistantError"):
            return f"Home Assistant rejected the config: {exc}"
        _LOGGER.debug("native automation validation unavailable (fail-open): %s", exc)
        return None


def _existing_automation_ids(hass) -> dict:
    """``{automation id -> friendly_name}`` for the automations HA already has,
    read from the live ``automation.*`` entities (their ``id`` attribute is the
    config id). Best-effort; ``{}`` when states aren't available."""
    out: dict = {}
    try:
        for st in hass.states.async_all("automation"):
            attrs = getattr(st, "attributes", None) or {}
            aid = attrs.get("id")
            if isinstance(aid, str) and aid:
                out[aid] = attrs.get("friendly_name") or ""
    except Exception:
        pass
    return out


def _unique_automation_id(base_id: str, display_alias: str, existing: dict) -> str:
    """Keep ``base_id`` when it is free OR already ours (same alias → an update in
    place). When a DIFFERENT automation holds it, suffix ``_2``, ``_3``… so the NL
    builder never silently overwrites a user's own automation whose name happens to
    slug the same (e.g. two different requests both → ``jarvis_auto_check``)."""
    owner = existing.get(base_id)
    if owner is None or owner == display_alias:
        return base_id
    n = 2
    cand = f"{base_id}_{n}"
    while cand in existing and existing[cand] != display_alias:
        n += 1
        cand = f"{base_id}_{n}"
    return cand


# ── Default execution hygiene (spec P4) ───────────────────────────────────────
# Values a reconnecting entity reports — a bulb that dropped offline and returns
# as 'on' must not look like a genuine "turned on" to a state trigger.
_RECONNECT_IGNORE = ["unavailable", "unknown"]


def _harden_triggers(triggers: list) -> list:
    """Default a plain ``state`` trigger that watches for a specific ``to:`` state
    to ignore reconnect phantoms (``not_from: [unavailable, unknown]``). Only such
    a trigger is touched — an attribute trigger (``attribute: event_type``) or one
    the author already constrained with ``from``/``not_from`` is left exactly as
    written. Returns new dicts; never mutates the caller's. Pure; fail-open."""
    out: list = []
    for t in triggers:
        nt = t
        try:
            if (isinstance(t, dict)
                    and (t.get("trigger") or t.get("platform")) == "state"
                    and t.get("to") is not None
                    and "attribute" not in t
                    and "from" not in t and "not_from" not in t):
                nt = dict(t)
                nt["not_from"] = list(_RECONNECT_IGNORE)
        except Exception:
            nt = t
        out.append(nt)
    return out


def _resolve_max_exceeded(explicit: str | None, mode: str) -> str | None:
    """``max_exceeded: silent`` by default alongside ``mode: single`` (so overflow
    runs are dropped quietly instead of logged as errors), unless the caller set it
    explicitly. An explicit ``""`` clears it; any other mode defaults to none."""
    if explicit is not None:
        return explicit or None
    return "silent" if mode == "single" else None


async def create_automation(
    hass: HomeAssistant,
    *,
    alias: str,
    description: str = "",
    trigger: list[dict] | dict = None,
    condition: list[dict] | dict | None = None,
    action: list[dict] | dict = None,
    mode: str = "single",
    max_exceeded: str | None = None,
    validate: bool = False,
    install: bool = True,
) -> dict[str, Any]:
    """
    Create and register a new HA automation programmatically.

    Args:
        alias: Human-readable name for the automation
        description: Optional description
        trigger: Trigger configuration (HA automation trigger format)
        condition: Optional condition(s)
        action: Action(s) to perform
        mode: Execution mode (single, restart, queued, parallel)

    Returns:
        {"success": True, "automation_id": "...", "alias": "..."}
        or {"success": False, "error": "..."}
    """
    if not trigger or not action:
        return {"success": False, "error": "Both trigger and action are required"}

    # Structural schema (always on, even without validate): a corrupted tool call
    # can hand us a string where a list[dict] belongs — reject it here instead of
    # letting it render as invalid YAML that silently never runs.
    trigger, err = _normalize_steps(trigger, field="trigger")
    if err:
        return {"success": False, "error": err}
    action, err = _normalize_steps(action, field="action")
    if err:
        return {"success": False, "error": err}
    if condition:
        condition, err = _normalize_steps(condition, field="condition")
        if err:
            return {"success": False, "error": err}
    else:
        condition = None  # empty list / None → no conditions block

    # Mode must be one HA accepts. When validating, reject a bad one; otherwise
    # (back-compat for service callers) fall back to the safe default.
    if mode not in _VALID_MODES:
        if validate:
            return {"success": False,
                    "error": f"mode '{mode}' is invalid (use one of "
                             f"{', '.join(sorted(_VALID_MODES))})"}
        mode = "single"

    # Validate every referenced entity_id and service against the live HA
    # instance before writing anything (opt-in), plus semantic sanity (an
    # impossible sun window, a cross-domain service, a bogus binary_sensor
    # state). An LLM can confidently emit a plausible-but-wrong name or shape;
    # installing that produces an automation that silently never fires. Refuse up
    # front and hand back the closest real name. Off by default, so existing
    # callers (the HA service + the learned-suggestion installer) are unchanged.
    if validate:
        report = validate_automation_config(
            hass, trigger=trigger, condition=condition, action=action)
        semantic = report.get("semantic_errors") or []
        if not report["ok"] or semantic:
            parts = []
            for bad, near in report["invalid_entities"].items():
                parts.append(f"entity '{bad}'" + (f" (did you mean '{near}'?)" if near else " (no close match)"))
            for bad, near in report["invalid_services"].items():
                parts.append(f"service '{bad}'" + (f" (did you mean '{near}'?)" if near else " (no close match)"))
            parts.extend(semantic)
            return {
                "success": False,
                "error": "Validation failed: " + "; ".join(parts)
                         + ". Fix these (use search_entities for real ids) and retry.",
                "invalid_entities": report["invalid_entities"],
                "invalid_services": report["invalid_services"],
                "semantic_errors": semantic,
            }
        # Last line of defense: Home Assistant's OWN automation schema catches an
        # invalid service payload or target the name/semantic checks can't (a
        # tts.speak aimed at a media_player, mis-nested push data). Fail-open when
        # HA isn't importable (the service/learned-installer path sets validate
        # False and is unaffected).
        native_err = await _native_validate(
            hass, trigger=trigger, condition=condition, action=action, mode=mode)
        if native_err:
            return {"success": False, "error": "Validation failed: " + native_err
                    + " Fix the action/target shape and retry."}

    # Build the automation config. Strip any existing JARVIS branding so the id
    # and display alias are derived once, cleanly, from the user's real name.
    clean_alias = _clean_alias(alias)
    display_alias = f"JARVIS · {clean_alias}"
    # Never silently clobber a DIFFERENT automation that slugs the same id.
    automation_id = _unique_automation_id(
        _slug_alias(clean_alias), display_alias, _existing_automation_ids(hass))

    # Default execution hygiene (P4): ignore reconnect phantoms on state triggers;
    # drop overflow runs quietly in single mode.
    trigger = _harden_triggers(trigger)
    me = _resolve_max_exceeded(max_exceeded, mode)

    # Idiomatic HA key order (P5): id, alias, description, triggers, conditions,
    # actions, mode, max_exceeded — never the alphabetical sort PyYAML defaults to.
    auto_config = {
        "id": automation_id,
        "alias": display_alias,
        "description": description or f"Created by JARVIS: {clean_alias}",
        "triggers": trigger,
    }
    if condition:
        auto_config["conditions"] = condition
    auto_config["actions"] = action
    auto_config["mode"] = mode
    if me:
        auto_config["max_exceeded"] = me

    # Serialize the single automation for preview: preserve key order and keep
    # unicode as unicode (so "JARVIS · …" isn't mangled into "\xB7").
    try:
        yaml_str = yaml.dump(auto_config, default_flow_style=False,
                             sort_keys=False, allow_unicode=True)
        _LOGGER.debug("JARVIS automation YAML:\n%s", yaml_str)
    except Exception as exc:
        return {"success": False, "error": f"YAML generation failed: {exc}"}

    # Dry-run (review before install): validation has already run above, so hand
    # back the built config + its YAML for the caller to show the user, WITHOUT
    # writing anything. Used by the Suggestions-tab composer so a drafted
    # automation is reviewed and only installed on an explicit second step.
    if not install:
        return {
            "success": True,
            "preview": True,
            "automation_id": automation_id,
            "alias": display_alias,
            "config": auto_config,
            "yaml": yaml_str,
        }

    # Write to automations.yaml
    try:
        automations_path = hass.config.path("automations.yaml")
        parent = os.path.dirname(automations_path) or "."

        def _write_automation():
            # Read existing. A missing file is a fresh start, but an UNPARSEABLE
            # one (HA !secret/!include tags, hand-edit syntax error) or a non-list
            # is NOT: silently resetting it to [] and writing would wipe every
            # automation the user already has. Abort instead — the file is theirs.
            if os.path.exists(automations_path):
                with open(automations_path) as f:
                    existing = yaml.safe_load(f)
                if existing is None:
                    existing = []
                elif not isinstance(existing, list):
                    raise ValueError(
                        "automations.yaml did not parse to a list of automations; "
                        "refusing to overwrite it (fix or back it up first)")
            else:
                existing = []

            # Drop any prior automation with this id, then append the new one.
            existing = [a for a in existing
                        if not (isinstance(a, dict) and a.get("id") == automation_id)]
            existing.append(auto_config)

            # Write atomically: a temp file in the same dir, fsync'd, then an
            # os.replace swap — so a crash mid-write can never truncate the real
            # file. Clean the temp up on any error.
            fd, tmp_path = tempfile.mkstemp(
                prefix=".automations.", suffix=".tmp", dir=parent)
            try:
                with os.fdopen(fd, "w") as f:
                    yaml.dump(existing, f, default_flow_style=False,
                              sort_keys=False, allow_unicode=True)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, automations_path)
            except Exception:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise

        await hass.async_add_executor_job(_write_automation)

        # Reload automations
        await hass.services.async_call("automation", "reload", blocking=True)

        _LOGGER.info("JARVIS created automation: %s (id=%s)", display_alias, automation_id)
        return {
            "success": True,
            "automation_id": automation_id,
            "alias": display_alias,
        }

    except Exception as exc:
        _LOGGER.error("JARVIS automation creation failed: %s", exc)
        return {"success": False, "error": str(exc)}


# ── Natural-language composer (Suggestions tab) ──────────────────────────────
# The chat agent already authors automations from plain language via its
# create_automation tool. The Suggestions tab had no equivalent — only a review
# list of machine-learned patterns. draft_automation gives the panel a one-shot
# "describe it → review it → install it" path that reuses the SAME validation,
# so a drafted automation is checked against the real home before it is written,
# and only installed on an explicit second step (review before install).

_COMPOSER_TOOL = {
    "type": "function",
    "function": {
        "name": "create_automation",
        "description": ("Define the single automation the user described, using "
                        "ONLY real entity_ids and services from the home."),
        "parameters": {
            "type": "object",
            "properties": {
                "alias": {"type": "string", "description": "Short human name."},
                "description": {"type": "string"},
                "trigger": {"type": "array", "items": {"type": "object"},
                            "description": ("HA trigger(s), e.g. "
                                            "[{\"trigger\":\"sun\",\"event\":\"sunset\"}] "
                                            "or [{\"trigger\":\"state\",\"entity_id\":"
                                            "\"binary_sensor.front_door\",\"to\":\"on\"}].")},
                "condition": {"type": "array", "items": {"type": "object"}},
                "action": {"type": "array", "items": {"type": "object"},
                           "description": ("HA action(s), e.g. "
                                           "[{\"action\":\"light.turn_on\",\"target\":"
                                           "{\"entity_id\":\"light.porch\"}}].")},
                "mode": {"type": "string"},
                "max_exceeded": {"type": "string", "description": (
                    "Overflow-run logging; omit to let JARVIS default it to "
                    "'silent' with mode 'single'.")},
            },
            "required": ["alias", "trigger", "action"],
        },
    },
}

# Domains worth offering the drafting model as references.
_ACTUATABLE = ("light", "switch", "fan", "lock", "cover", "climate", "media_player",
               "input_boolean", "scene", "script", "humidifier", "vacuum", "siren")
# person.* and event.* (a doorbell chime, a button) are first-class TRIGGER
# sources; without them the model confesses they're missing and hallucinates a
# person or proxies a chime with a sensor (spec P1).
_TRIGGERABLE = ("binary_sensor", "device_tracker", "person", "event", "sensor",
                "input_boolean")


def _entity_hint(hass: HomeAssistant, limit: int = 160) -> str:
    """A compact 'entity_id — friendly name' list so the drafting model references
    real ids instead of inventing them, each with a domain-specific suffix (a
    person's state, an event's valid trigger values, a speaker group). Capped;
    best-effort; never raises."""
    lines: list[str] = []
    seen: set = set()

    def _add(domains, cap):
        for dom in domains:
            try:
                for st in hass.states.async_all(dom):
                    if st.entity_id in seen:
                        continue
                    seen.add(st.entity_id)
                    fn = st.attributes.get("friendly_name") or st.entity_id
                    lines.append(f"{st.entity_id} — {fn}{_entity_attr_hint(st)}")
                    if len(lines) >= cap:
                        return
            except Exception:
                return

    _add(_ACTUATABLE, limit)
    _add(_TRIGGERABLE, limit * 2)
    return "\n".join(lines[:limit * 2])


_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "search_entities",
        "description": ("Find the real entity_ids this automation needs, by name "
                        "and (optionally) domain. Call this FIRST to resolve devices "
                        "before composing, and again to correct an unknown name."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "A name or keyword, e.g. 'porch'."},
                "domain": {"type": "string", "description": "Optional HA domain, e.g. 'light'."},
            },
            "required": ["query"],
        },
    },
}

# How many compose/search rounds the drafter gets before giving up.
_DRAFT_MAX_STEPS = 5


def _search_entities_for_draft(hass: HomeAssistant, query: str,
                               domain: str | None = None, limit: int = 12) -> list[dict]:
    """Lightweight name search over the live home for the composer's agentic loop
    — enough to resolve real entity_ids without importing the agent. Best-effort."""
    q = (query or "").lower().strip()
    qwords = [w for w in q.split() if w]
    domains = [domain] if domain else list(_ACTUATABLE + _TRIGGERABLE)
    out: list[dict] = []
    seen: set = set()
    for dom in domains:
        try:
            for st in hass.states.async_all(dom):
                if st.entity_id in seen:
                    continue
                fn = str(st.attributes.get("friendly_name") or "").lower()
                hay = fn + " " + st.entity_id.lower().replace(".", " ").replace("_", " ")
                if q and (q in fn or q in st.entity_id.lower()
                          or (qwords and any(w in hay for w in qwords))):
                    seen.add(st.entity_id)
                    out.append({"entity_id": st.entity_id,
                                "friendly_name": st.attributes.get("friendly_name", "")})
                    if len(out) >= limit:
                        return out
        except Exception:
            continue
    return out


def _draft_ok(preview: dict, args: dict) -> dict:
    return {"ok": True, "draft": {"alias": preview.get("alias"),
                                  "yaml": preview.get("yaml"), "args": args}}


def _draft_fail(last_error: dict | None, last_args: dict | None,
                prose: str | None = None) -> dict:
    err = (last_error or {}).get("error")
    # A capable model's clarifying question ("which light?") is more useful than
    # the generic fallback — surface it when we have nothing better.
    if prose and (not err or "name the trigger" in err):
        err = prose
    return {"ok": False,
            "error": err or "I couldn't compose that automation — try describing "
                            "it more specifically.",
            "invalid_entities": (last_error or {}).get("invalid_entities"),
            "invalid_services": (last_error or {}).get("invalid_services"),
            "draft": ({"args": last_args} if last_args else None)}


def _prefers_oneshot(client) -> bool:
    """True when the provider asks the composer to draft via its one-shot path
    (local models that can't drive the agentic loop). Best-effort; False by
    default so any provider without the hint keeps the capability-probe routing."""
    try:
        return bool(client.prefers_oneshot_compose())
    except Exception:
        return False


async def draft_automation(hass: HomeAssistant, text: str, *, client) -> dict[str, Any]:
    """Turn a plain-language request into a reviewed automation draft WITHOUT
    installing it.

    Routes by what the model can actually DO (not merely whether it can emit a
    tool call):
      • a capable cloud model runs the agentic loop — search → compose →
        validate, retrying a bad name;
      • a local model (Gemma via Ollama) runs a ONE-SHOT compose instead, EVEN
        when it can emit a tool call: it loops on search without committing (or a
        reasoning model returns empty) if made to drive the loop. JARVIS
        pre-searches the request and ranks the real devices, hands the model that
        focused list, and asks for the automation in a single reply (no search
        tool to get stuck on), with deterministic bad-name correction. The
        provider declares this via prefers_oneshot_compose().

    Returns the draft + its YAML for review (install is a separate step), or the
    last validation failure with the closest real names. Never raises."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "Describe the automation you'd like."}
    if client is None:
        return {"ok": False, "error": ("No reasoning provider is configured, so I "
                "can't draft automations from the panel yet.")}
    # A local model (Gemma via Ollama) can emit a tool call — so the tool probe
    # may say True — but it can't reliably DRIVE the multi-step search→create
    # agentic loop in a large home: it loops on search without committing, or a
    # reasoning model returns empty. It drafts via the robust one-shot path, which
    # pre-searches and ranks the devices for it. (#462 established this; the probe
    # flipping to True for Gemma was silently rerouting it back into the loop it
    # can't drive — the real failure behind "agentic draft produced nothing".)
    if _prefers_oneshot(client):
        return await _compose_oneshot(hass, text, client)
    try:
        cap = await supports_tools(hass, client)
    except Exception:
        cap = None
    if cap is True:
        return await _draft_agentic(hass, text, client)
    return await _compose_oneshot(hass, text, client)


async def _draft_agentic(hass: HomeAssistant, text: str, client) -> dict[str, Any]:
    """Agentic search → compose → validate loop for a tool-capable model."""
    state: dict[str, Any] = {"last_error": None, "last_args": None}

    def _do_search(args: dict):
        hits = _search_entities_for_draft(hass, args.get("query", ""), args.get("domain"))
        return "search results: " + json.dumps(hits)

    async def _do_create(args: dict):
        auto = _coerce_automation(args) or (args if isinstance(args, dict) else {})
        last_args = {
            "alias": auto.get("alias") or "Automation",
            "description": auto.get("description", ""),
            "trigger": auto.get("trigger"), "condition": auto.get("condition"),
            "action": auto.get("action"), "mode": auto.get("mode", "single"),
            "max_exceeded": auto.get("max_exceeded"),
        }
        state["last_args"] = last_args
        preview = await create_automation(hass, validate=True, install=False, **last_args)
        if preview.get("success"):
            return Done(_draft_ok(preview, last_args))
        state["last_error"] = preview
        bad = _bad_names(preview)
        if bad:
            return (f"Those names are not in the home: {bad}. "
                    "Use search_entities to find the correct ids, then try again.")
        # A semantic failure (impossible sun window, cross-domain service, bad
        # binary_sensor state) isn't a lookup problem — don't send it searching.
        return ((preview.get("error") or "That automation didn't validate.")
                + " Revise the automation and call create_automation again.")

    handlers = {
        "search": _do_search, "search_entities": _do_search,
        "create": _do_create, "create_automation": _do_create,
    }
    caps = _capability_context(hass)
    system_native = (
        "You compose ONE Home Assistant automation from the user's request. "
        "FIRST call search_entities to resolve the real entity_ids you need — "
        "never invent names — THEN call create_automation with those ids and the "
        "modern keys ('trigger', 'action'). If create_automation reports an unknown "
        "name, search for the correct one and try again.\n\n"
        + _ACTION_SCHEMA_HINT
        + "\n\n" + _TRIGGER_SCHEMA_HINT
        + (("\n\n" + caps) if caps else "")
        + "\n\nSome of the home's entities:\n" + _entity_hint(hass))
    json_hint = (
        "Each trigger/action item uses Home Assistant's modern keys "
        "'trigger'/'action', e.g. "
        '{"trigger":"state","entity_id":"binary_sensor.x","to":"on"} and '
        '{"action":"light.turn_on","target":{"entity_id":"light.y"}}. '
        'Build it with {"tool":"create_automation","args":{"alias":"...",'
        '"trigger":[...],"condition":[...],"action":[...]}}.')

    res = await run_tool_loop(
        hass, client, system=system_native, user=text,
        tools=[_SEARCH_TOOL, _COMPOSER_TOOL], handlers=handlers,
        json_hint=json_hint, default_tool="create",
        max_steps=_DRAFT_MAX_STEPS, max_tokens=_ONESHOT_MAX_TOKENS,
        temperature=0.2, native=True)

    if isinstance(res.get("done"), dict):
        return res["done"]
    _log_compose(hass, "agentic draft produced nothing — model last said: %s"
                 % ((res.get("last_raw") or res.get("text") or "")[:200]), [],
                 bad=_bad_names(state["last_error"]) if state.get("last_error") else None)
    return _draft_fail(state["last_error"], state["last_args"], prose=res.get("text"))


# How many one-shot attempts a local model gets (first try + bad-name corrections).
_ONESHOT_ATTEMPTS = 3
# Token budget per one-shot attempt. A reasoning model (e.g. gemma4) spends part
# of its budget on hidden thinking before emitting the JSON, so this must leave
# room to think AND answer — the old 1024 was smaller than the briefing's own
# reasoning-aware budget and left such models returning empty content. The
# provider retries once with 4× more if a reply still comes back empty-on-length.
_ONESHOT_MAX_TOKENS = 2048


def _log_compose(hass, msg: str, cands: list, *, bad: str | None = None) -> None:
    """Record a composer step in the JARVIS log so a failure is diagnosable — the
    candidates we offered (did we even find the right devices?) and what the model
    did with them. Never raises."""
    try:
        from .websocket import jarvis_log
        cand_s = (", ".join(c["entity_id"] for c in cands[:14]) or "none") if cands else "—"
        jarvis_log("AGENT", "composer: %s | candidates[%d]: %s%s"
                   % (msg, len(cands or []), cand_s, (f" | bad: {bad}" if bad else "")))
    except Exception:
        pass


def _first_automation(raw: str) -> dict | None:
    """Pull the first object that looks like an automation (has trigger+action)
    out of a reply, skipping any stray search/other JSON the model emitted."""
    for obj in _extract_json_actions(raw):
        auto = _coerce_automation(obj)
        if auto:
            return auto
    return _coerce_automation(_extract_json(raw))


def _corrections_for(hass: HomeAssistant, preview: dict) -> str:
    """For each bad entity name, offer the closest real ids from the home, so the
    retry can fix it deterministically rather than hoping the model guesses."""
    lines: list[str] = []
    for bad in list((preview.get("invalid_entities") or {}).keys()):
        key = bad.split(".")[-1].replace("_", " ")
        hits = _search_entities_for_draft(hass, key, limit=5)
        opts = [h["entity_id"] for h in hits]
        near = (preview.get("invalid_entities") or {}).get(bad)
        if not opts and near:
            opts = [near]
        if opts:
            lines.append(f"  instead of '{bad}': " + ", ".join(opts))
    return "\n".join(lines)


def _automation_from_result(res: dict) -> dict | None:
    """Pull the automation out of a one-shot reply, in order of preference:
    a NATIVE create_automation tool call (a function-calling model's strength —
    Gemma 4 is built for this), then a JSON object in the visible content. The
    Ollama provider already recovers Gemma's native call format into tool_calls.

    The private reasoning channel is deliberately NOT scraped: a thinking model's
    scratchpad holds discarded drafts and half-formed JSON, and lifting an
    automation out of it installs something the model never actually committed to.
    An empty visible reply is surfaced to the user as such, not silently salvaged."""
    for tc in (res or {}).get("tool_calls") or []:
        if (tc or {}).get("name") in ("create_automation", "create"):
            auto = _coerce_automation(tc.get("args") or {})
            if auto:
                return auto
    return _first_automation((res or {}).get("text") or "")


async def _compose_oneshot(hass: HomeAssistant, text: str, client) -> dict[str, Any]:
    """One-shot compose for a model that can't drive the multi-step agentic loop.
    JARVIS pre-searches + ranks the real devices the request names, hands the
    model that focused list, and asks it to build the automation in a SINGLE call
    to create_automation — its NATIVE function-calling, not a free-form JSON reply
    (a function-calling model like Gemma 4 is far more reliable calling a tool than
    emitting raw JSON prose), and no search tool to loop on. A JSON object in the
    content or reasoning is still accepted as a fallback. Validates, and on a bad
    name retries with the closest real ids. Logs candidates + outcome."""
    cands = _relevant_entities(hass, text, limit=40)
    cand_lines = ("\n".join(f"- {c['entity_id']} ({c['friendly']}){c.get('hint', '')}"
                            for c in cands)
                  or "(no obvious device matches were found for this request)")
    caps = _capability_context(hass)
    system = (
        "You create ONE Home Assistant automation for the user's request by "
        "calling the create_automation function exactly once — no search, no "
        "extra calls.\n\n"
        "Use ONLY these real devices (copy the entity_id EXACTLY; never invent "
        "one):\n" + cand_lines + "\n\n"
        + (caps + "\n\n" if caps else "")
        + _ACTION_SCHEMA_HINT + "\n\n"
        + _TRIGGER_SCHEMA_HINT + "\n\n"
        "Call create_automation with Home Assistant's modern keys "
        "('trigger', 'condition', 'action'). Item examples:\n"
        '  trigger:   {"trigger":"state","entity_id":"binary_sensor.x","to":"on"}\n'
        '             {"trigger":"sun","event":"sunset"}\n'
        '  condition: {"condition":"state","entity_id":"sun.sun","state":"below_horizon"}  '
        "(dusk-to-dawn / night-only window — NOT condition:sun with after/before, "
        "which is always false)\n"
        '  action:    {"action":"light.turn_on","target":{"entity_id":"light.y"}}\n'
        "If the request implies ON and OFF (e.g. a presence sensor going to 'on' "
        "AND 'off'), DON'T emit one unconditional sequence — give each trigger an "
        "id and branch with choose:\n"
        '  trigger: [{"trigger":"state","entity_id":"binary_sensor.x","to":"on","id":"on"},\n'
        '            {"trigger":"state","entity_id":"binary_sensor.x","to":"off","id":"off"}]\n'
        '  action:  [{"choose":[\n'
        '    {"conditions":[{"condition":"trigger","id":"on"}],'
        '"sequence":[{"action":"light.turn_on","target":{"entity_id":"light.y"}}]},\n'
        '    {"conditions":[{"condition":"trigger","id":"off"}],'
        '"sequence":[{"action":"light.turn_off","target":{"entity_id":"light.y"}}]}]}]\n'
        "Call create_automation now.")
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": text}]
    last_error: dict | None = None
    last_args: dict | None = None
    last_raw = ""
    last_finish: str | None = None
    saw_reasoning = False

    use_tools = True
    for attempt in range(_ONESHOT_ATTEMPTS):
        def _call():
            kwargs = dict(messages=messages,
                          max_tokens=_ONESHOT_MAX_TOKENS, temperature=0.1)
            if use_tools:
                kwargs["tools"] = [_COMPOSER_TOOL]
            # thinking=False keeps a reasoning model from spending its whole budget
            # on hidden scratch-work; passed defensively so a minimal stub whose
            # chat() lacks the kwarg still works.
            try:
                return client.chat(thinking=False, **kwargs)
            except TypeError:
                return client.chat(**kwargs)
        try:
            res = await hass.async_add_executor_job(_call)
        except Exception as exc:
            # Some Ollama tool-call setups can't parse the tool schema and raise
            # here. Don't fail the draft — drop to tools-free raw-JSON mode and
            # retry within the remaining attempts.
            if use_tools:
                use_tools = False
                _log_compose(hass, f"tool-calling unavailable ({exc}); "
                             "retrying tools-free JSON", cands)
                messages.append({"role": "user", "content":
                    "Reply with ONE raw JSON object and nothing else: "
                    '{"alias":"...","trigger":[...],"condition":[...],"action":[...]} '
                    "— use only the real entity_ids listed above."})
                continue
            _log_compose(hass, f"one-shot call failed: {exc}", cands)
            return _draft_fail({"error": f"Drafting failed: {exc}"}, last_args)
        raw = (res or {}).get("text") or ""
        last_raw = raw or last_raw
        last_finish = (res or {}).get("finish_reason") or last_finish
        if (res or {}).get("reasoning"):
            saw_reasoning = True
            if not last_raw:
                last_raw = res["reasoning"]
        # Prefer the native create_automation call; fall back to JSON in the
        # content or the reasoning channel.
        auto = _automation_from_result(res)
        if not auto:
            messages.append({"role": "assistant", "content": raw[:1000]})
            messages.append({"role": "user", "content":
                "Call create_automation once now with the automation — alias, "
                "trigger, condition, action — using only the real entity_ids "
                "listed above. No search, no prose."})
            continue
        last_args = {
            "alias": auto.get("alias") or "Automation",
            "description": auto.get("description", ""),
            "trigger": auto.get("trigger"), "condition": auto.get("condition"),
            "action": auto.get("action"), "mode": auto.get("mode", "single"),
            "max_exceeded": auto.get("max_exceeded"),
        }
        preview = await create_automation(hass, validate=True, install=False, **last_args)
        if preview.get("success"):
            _log_compose(hass, "one-shot OK (attempt %d): %s"
                         % (attempt + 1, last_args.get("alias")), cands)
            return _draft_ok(preview, last_args)
        last_error = preview
        corrections = _corrections_for(hass, preview)
        # A native tool call leaves `raw` (visible text) empty — serialize what the
        # model actually drafted so the retry turn remembers it instead of a blank.
        transcript = raw[:1000] if raw.strip() else json.dumps(last_args)[:1000]
        messages.append({"role": "assistant", "content": transcript})
        bad = _bad_names(preview)
        messages.append({"role": "user", "content":
            (f"These are NOT real devices and must be replaced: {bad}.\n"
             + (("Use one of these real ids instead:\n" + corrections + "\n")
                if corrections else "")
             if bad else
             f"That automation didn't validate: {preview.get('error')}\n")
            + "Call create_automation again with the FULL, corrected automation, "
              "using only real entity_ids from the list."})

    # Distinguish an empty response (the model emitted no visible text at all —
    # typically a thinking model that spent its budget reasoning) from a non-empty
    # reply we couldn't use, so the failure is diagnosable instead of a black box.
    empty = not (last_raw or "").strip()
    said = "(empty response)" if empty else last_raw[:200]
    if empty:
        said += " [finish_reason=%s reasoning=%s]" % (last_finish,
                                                      "yes" if saw_reasoning else "no")
    _log_compose(hass, "one-shot gave up after %d attempts — model last said: %s"
                 % (_ONESHOT_ATTEMPTS, said), cands,
                 bad=(_bad_names(last_error) if last_error else "no valid JSON object"))
    if empty and last_error is None:
        # Nothing to build from. Name the likely cause and a remedy rather than the
        # generic "describe it more specifically", which misdirects the user.
        return _draft_fail(
            {"error": "The model returned an empty response, so there was nothing to "
                      "build from. This usually means a local 'thinking' model spent "
                      "its whole output budget on internal reasoning. Try a model "
                      "without thinking mode for the composer, or give it a larger "
                      "output/context budget, then try again."},
            last_args)
    # No valid automation ever parsed → surface the model's own words (e.g. a
    # clarifying question); a validation failure → surface the specific bad names.
    prose = last_raw.strip() if last_error is None else None
    return _draft_fail(last_error, last_args, prose=prose)


_DRAFT_STOP = {
    "the", "a", "an", "and", "or", "to", "from", "on", "off", "when", "once",
    "that", "this", "is", "are", "be", "will", "with", "in", "at", "by", "of",
    "it", "they", "them", "up", "down", "turn", "set", "for", "if", "then", "my",
    "you", "your", "space", "please", "detected", "leave", "person", "people",
}


def _relevant_entities(hass: HomeAssistant, text: str, limit: int = 40) -> list[dict]:
    """Rank the home's devices by how well they match the request, so a one-shot
    composer hands the model a SMALL, FOCUSED, correctly-ordered candidate list
    (the living-room occupancy sensor that matches 'living'+'room'+'occupancy'
    outranks a bedroom sensor that matches only 'room'). Essential in a big home
    where a flat dump of hundreds of entities drowns the few that matter.

    Scored by the number of distinct request keywords found in the entity's
    friendly name + id; actuatable domains (for actions) are scanned before
    triggerable ones (for triggers). Best-effort; never raises."""
    words = {w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
             if len(w) >= 3 and w not in _DRAFT_STOP}
    if not words:
        return []
    scored: list[dict] = []
    seen: set = set()
    for pri, dom in enumerate(_ACTUATABLE + _TRIGGERABLE):
        try:
            for st in hass.states.async_all(dom):
                if st.entity_id in seen:
                    continue
                fn = str(st.attributes.get("friendly_name") or "")
                hay = (fn + " " + st.entity_id.replace(".", " ").replace("_", " ")).lower()
                score = sum(1 for w in words if w in hay)
                if score > 0:
                    seen.add(st.entity_id)
                    scored.append({"entity_id": st.entity_id,
                                   "friendly": fn or st.entity_id,
                                   "domain": dom, "score": score, "pri": pri,
                                   "hint": _entity_attr_hint(st)})
        except Exception:
            continue
    # highest keyword overlap first; ties broken by domain priority (actuatable
    # before triggerable — and light before switch), then entity_id for stability.
    scored.sort(key=lambda c: (-c["score"], c["pri"], c["entity_id"]))
    return _prefer_light_over_switch(scored, text)[:limit]


_LIGHT_WORDS = ("light", "lights", "lamp", "lamps", "lighting", "sconce", "chandelier")


def _prefer_light_over_switch(scored: list[dict], text: str) -> list[dict]:
    """Spec P7 — a device exposing BOTH ``light.foo`` and ``switch.foo`` is a
    lamp wired through a switch entity. When the request is about lights/lamps,
    drop the ``switch.foo`` duplicate so the composer binds the ``light.foo``
    (dimmable, colour-aware) one, not the bare switch. Only drops the switch when
    the matching light is also a candidate; leaves standalone switches alone."""
    low = (text or "").lower()
    if not any(w in low for w in _LIGHT_WORDS):
        return scored
    lights = {c["entity_id"].split(".", 1)[1] for c in scored
              if c["entity_id"].startswith("light.")}
    return [c for c in scored
            if not (c["entity_id"].startswith("switch.")
                    and c["entity_id"].split(".", 1)[1] in lights)]


def _bad_names(preview: dict) -> str:
    return ", ".join(list((preview.get("invalid_entities") or {}).keys())
                     + list((preview.get("invalid_services") or {}).keys()))


def _coerce_automation(data: dict) -> dict | None:
    """Pull an automation object out of a model's JSON action — either a wrapped
    ``{"automation":{...}}`` or a bare ``{alias,trigger,action}``. Accepts Home
    Assistant's modern PLURAL keys (``triggers``/``conditions``/``actions``) and
    normalizes them to the singular forms the rest of the drafter expects.
    Returns None unless it carries a usable trigger AND action (a dict or a
    non-empty list of dicts — not a corrupted string)."""
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("automation"), dict):
        data = data["automation"]
    out = dict(data)
    for plural, singular in (("triggers", "trigger"),
                             ("conditions", "condition"),
                             ("actions", "action")):
        if plural in out:
            if singular not in out:
                out[singular] = out[plural]
            out.pop(plural, None)
    if _is_step_or_steps(out.get("trigger")) and _is_step_or_steps(out.get("action")):
        return out
    return None
