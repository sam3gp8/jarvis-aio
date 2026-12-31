"""
Spot calls and texts inside automation steps the model wrote.

``place_call`` and ``send_text`` decide who JARVIS may reach. The same services can
also be named in an automation or a plan, which would skip those rules, so both
check here first. What matters is the service that ends up running: nested steps,
the ``script.*`` the owner uses for calling, scripts that pass a number on to it,
and names only worked out at run time all count.

Read-only. Errors are raised, so a caller refuses what it couldn't check.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator

from . import sip_call
from .const import DOMAIN
from .sms_link import GV_DOMAIN, GV_SEND

CALL, TEXT, UNCLEAR = "call", "text", "unclear"
_SERVICE_KEYS = ("action", "service", "service_template")
_PAYLOAD_KEYS = ("data", "data_template", "variables", "response_variable")
_UNSEEN = "a number worked out when it runs"


@dataclass
class PhoneStep:
    kind: str
    numbers: list = field(default_factory=list)    # as written, or _UNSEEN
    message: str = ""


def _is_template(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def _service_calls(node: Any) -> Iterator[tuple]:
    """(service, step) for every service call, however deeply nested. Payloads are
    skipped: an ``action`` in there is a notification button, not a service."""
    if isinstance(node, dict):
        for key in _SERVICE_KEYS:
            if isinstance(node.get(key), str):
                yield node[key].strip().casefold(), node
        for key, value in node.items():
            if key not in _PAYLOAD_KEYS:
                yield from _service_calls(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _service_calls(item)


def _script_config(hass, entity_id: str) -> Any:
    component = (hass.data or {}).get("script")
    entity = component.get_entity(entity_id) if hasattr(component, "get_entity") else None
    return getattr(entity, "raw_config", None)


def _entity_ids(step: dict) -> list:
    out: list = []
    for holder in (step, step.get("target"), step.get("data"), step.get("data_template")):
        ids = holder.get("entity_id") if isinstance(holder, dict) else None
        if isinstance(ids, str):
            ids = ids.split(",")
        out += [str(i).strip().casefold() for i in ids or []]
    return out


def _payload(step: dict) -> dict:
    out: dict = {}
    for key in ("data", "data_template"):
        if isinstance(step.get(key), dict):
            out.update(step[key])
    out.pop("entity_id", None)
    return out


def _kind(hass, service: str, step: dict, seen: frozenset = frozenset()) -> str:
    call = sip_call.call_service(hass).casefold()
    domain, _, name = service.partition(".")
    if _is_template(service):
        return UNCLEAR
    if call and service == call:
        return CALL
    if domain == GV_DOMAIN:
        return TEXT if name == GV_SEND else "" if name == sip_call.PROBE_SERVICE else CALL
    if service == f"{DOMAIN}.create_automation":
        return UNCLEAR
    if domain not in ("script", "homeassistant", "notify"):
        return ""
    # The call service can itself be an entity: script.ring, notify.sip_bridge.
    targets = _entity_ids(step)
    if call and any(call in t for t in targets):
        return CALL
    scripts = [t for t in targets if t.startswith("script.")]
    if domain == "script":
        if name not in ("turn_on", "toggle", "turn_off", "reload"):
            scripts = [service]
        elif name in ("turn_on", "toggle") and _payload(step) and (
                not targets or any(map(_is_template, targets))):
            return UNCLEAR
    # A script the owner wrote may call whom it likes. It only counts when the step
    # hands it something, since that could be the number.
    if _payload(step):
        for script in set(scripts) - seen:
            for inner, inner_step in _service_calls(_script_config(hass, script)):
                kind = _kind(hass, inner, inner_step, seen | {script})
                if kind in (CALL, TEXT):
                    return kind
    return ""


def _scalars(node: Any, key: str = "") -> Iterator[tuple]:
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _scalars(v, str(k))
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _scalars(v, key)
    elif node is not None and not isinstance(node, bool):
        yield key, node


def phone_steps(hass, actions: Any) -> list:
    """Every step that calls, texts, or can't be told apart from one."""
    number_key = sip_call._field_name(hass, "sip_call_number_field", "number")
    message_key = sip_call._field_name(hass, "sip_call_message_field", "message")
    found = []
    for service, step in _service_calls(actions):
        kind = _kind(hass, service, step)
        if not kind:
            continue
        item = PhoneStep(kind)
        for key, value in _scalars(_payload(step)):
            if key in (message_key, "message"):
                item.message = str(value)
            elif _is_template(value):
                item.numbers.append(_UNSEEN)
            elif (key in (number_key, "number", "to")
                  or sip_call.is_blocked_number(value)
                  or len(sip_call.normalize_number(value) or "") >= 8):
                item.numbers.append(str(value))
        item.numbers = list(dict.fromkeys(item.numbers))
        found.append(item)
    return found


def has_blocked_number(steps: list) -> bool:
    return any(sip_call.is_blocked_number(n) for s in steps for n in s.numbers)


def _who(hass, number: str) -> str:
    dest = sip_call.normalize_number(number)
    for name, saved in sip_call.contacts(hass).items():
        if dest == saved:
            return f"{name.title()} ({number})"
    return number


def _when(triggers: Any) -> str:
    said = []
    for t in triggers if isinstance(triggers, list) else [triggers]:
        t = t if isinstance(t, dict) else {}
        kind = str(t.get("trigger") or t.get("platform") or "")
        if kind == "time" and t.get("at"):
            at = t["at"]
            said.append("at " + ", ".join(map(str, at if isinstance(at, list) else [at])))
        elif kind == "time_pattern":
            said.append("over and over, on a timer")
        elif kind == "sun" and t.get("event"):
            said.append(f"at {t['event']}")
        elif t.get("entity_id"):
            ids = t["entity_id"]
            said.append("when " + ", ".join(ids if isinstance(ids, list) else [str(ids)])
                        + " changes")
        else:
            said.append(f"on a {kind or 'custom'} trigger")
    return " or ".join(dict.fromkeys(said))


def question(hass, alias: str, triggers: Any, steps: list) -> str:
    """What the user is agreeing to, built from the steps, not the model's words."""
    said = []
    for step in steps:
        who = " and ".join(_who(hass, n) for n in step.numbers) or "a number I can't see"
        if step.kind == UNCLEAR:
            what = "run something I can't check in advance, which could place a call"
            if step.numbers:
                what += f" to {who}"
        else:
            what = f"{step.kind} {who}"
        said.append(what + (f' and say "{step.message}"' if step.message else ""))
    return (f'The automation "{alias}" will {", then ".join(dict.fromkeys(said))}, '
            f"{_when(triggers)}. Shall I create it?")
