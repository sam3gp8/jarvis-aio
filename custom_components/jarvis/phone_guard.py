"""
Spot calls and texts inside automation steps and plans the model wrote.

``place_call`` and ``send_text`` decide who JARVIS may reach. The same services can
also be named in an automation or a plan, which would skip those rules, so both
check here first. Nested steps count, as do the owner's scripts when they are handed
values to pass on. A service or target that can't be settled in advance is reported
as unclear, not let through.

What it can't see: values left somewhere for the owner's own script or automation to
pick up later (a helper, an event), and services it doesn't know as phone services
unless they are given a phone number.

Read-only. Errors are raised, so a caller refuses what it couldn't check.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterator

from . import sip_call
from .const import DOMAIN
from .sms_link import GV_DOMAIN, GV_SEND

CALL, TEXT, UNCLEAR = "call", "text", "unclear"
_SERVICE_KEYS = ("action", "service", "service_template")
_PAYLOAD_KEYS = ("data", "data_template", "variables", "response_variable")
_NUMBER_KEYS = ("number", "to", "target", "phone", "phone_number", "recipient",
                "recipients", "destination", "mobile", "msisdn")
_ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
# A companion-app command that makes the phone itself open a call or text.
_PHONE_INTENT = re.compile(r"tel:|sms(to)?:|intent\.action\.(call|dial|send)")
_URI_PREFIX = re.compile(r"^\s*(tel|sms|smsto|whatsapp):", re.I)


@dataclass
class PhoneStep:
    kind: str
    via: str = ""                                # the script or service, if indirect
    values: list = field(default_factory=list)   # (name, value) it is given
    message: str = ""
    repeats: bool = False


def _is_template(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def _service_calls(node: Any, repeats: bool = False) -> Iterator[tuple]:
    """(service, step, repeats) for every service call, however deeply nested.
    Payloads are skipped: an ``action`` in there is a notification button."""
    if isinstance(node, dict):
        for key in _SERVICE_KEYS:
            if isinstance(node.get(key), str):
                yield node[key].strip().casefold(), node, repeats
        if node.get("device_id") and node.get("type") and node.get("domain"):
            yield f"{node['domain']}.{node['type']}".casefold(), node, repeats
        for key, value in node.items():
            if key not in _PAYLOAD_KEYS:
                yield from _service_calls(value, repeats or key == "repeat")
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _service_calls(item, repeats)


def _payload(step: dict) -> Any:
    """What the step hands over: a dict, or a template that makes one."""
    out: dict = {}
    for key in ("data", "data_template"):
        given = step.get(key)
        if isinstance(given, dict):
            out.update(given)
        elif given:
            return str(given)
    out.pop("entity_id", None)
    return out


def _targets(hass, step: dict) -> tuple:
    """(entity ids with groups opened up, whether that is all of them)."""
    todo, known = [], True
    for holder in (step, step.get("target"), step.get("data"), step.get("data_template")):
        if not isinstance(holder, dict):
            known = known and not holder
            continue
        if any(holder.get(k) for k in ("device_id", "area_id", "floor_id", "label_id")):
            known = False
        ids = holder.get("entity_id") or []
        todo += ids.split(",") if isinstance(ids, str) else list(ids)
    out: set = set()
    while todo:
        entity_id = str(todo.pop()).strip().casefold()
        if not _ENTITY_ID.fullmatch(entity_id):
            known = False                  # "all", a template, a registry id
        elif entity_id not in out:
            out.add(entity_id)
            if entity_id.startswith("group."):
                state = hass.states.get(entity_id)
                if state is None:
                    known = False
                else:
                    todo += list(state.attributes.get("entity_id") or [])
    return out, known


def _script(hass, *, service: str = "", entity_id: str = "") -> tuple:
    """(service name, steps) of one script; steps are None if they can't be read.
    A renamed script keeps its old service name, so the two can differ."""
    component = (hass.data or {}).get("script")
    for entity in getattr(component, "entities", ()):
        name = f"script.{getattr(entity, 'unique_id', '')}".casefold()
        if name == service or entity.entity_id == entity_id:
            raw = getattr(entity, "raw_config", None)
            return name, (raw or {}).get("sequence")
    return service or entity_id, None


def _classify(hass, service: str, step: dict, seen: frozenset = frozenset()) -> tuple:
    """(kind or "", the script or service it goes through)."""
    call = sip_call.call_service(hass).casefold()
    domain, _, name = service.partition(".")
    if domain == "homeassistant" and _is_template(name):
        name = "turn_on"                   # the only one that can pass a number on
    elif _is_template(domain) or (_is_template(name) and domain in (
            "script", GV_DOMAIN, DOMAIN, call.partition(".")[0])):
        return UNCLEAR, "a service chosen when it runs"
    if call and service == call:
        return CALL, ""
    if domain == GV_DOMAIN:
        return (TEXT if name == GV_SEND else CALL if "call" in name
                and name != sip_call.PROBE_SERVICE else ""), ""
    if service == f"{DOMAIN}.create_automation":
        return UNCLEAR, service
    if domain in ("script", "homeassistant"):
        return _classify_script(hass, domain, name, step, call, seen)
    given = _payload(step)
    if isinstance(given, str):
        return (UNCLEAR, service) if domain == "notify" else ("", "")
    text = json.dumps(step, default=str).casefold()
    if '"intent_' in text:
        if _PHONE_INTENT.search(text):
            return CALL, service
        if any(k.startswith("intent_") and _is_template(v) for k, v in _scalars(given)):
            return UNCLEAR, service
    if "telegram" in service:              # its chat ids look like phone numbers
        return "", ""
    to = [v for k, v in _scalars(given) if k in _NUMBER_KEYS]
    if any(map(_phone_like, to)):
        return TEXT if domain == "notify" else UNCLEAR, service
    return (UNCLEAR, service) if any(map(_is_template, to)) else ("", "")


def _classify_script(hass, domain, name, step, call, seen) -> tuple:
    given = _payload(step)
    if domain == "script" and name not in ("turn_on", "turn_off", "toggle", "reload"):
        scripts, known = [_script(hass, service=f"script.{name}")], True
    elif name in ("turn_on", "toggle"):
        ids, known = _targets(hass, step)
        scripts = [_script(hass, entity_id=i) for i in sorted(ids)
                   if i.startswith("script.")]
        if name == "toggle":
            given = {}                     # Home Assistant drops them on a toggle
        elif isinstance(given, dict):
            given = given.get("variables")
    else:
        return "", ""
    if call and any(script == call for script, _ in scripts):
        return CALL, ""
    # A script the owner wrote may call whom it likes. It only counts when the step
    # hands it something, since that could be the number.
    if not given:
        return "", ""
    if not known:
        return UNCLEAR, "scripts chosen when it runs"
    # Handed a phone number, a script is taken to use it, whatever is inside.
    numbers = any(_phone_like(v) for _, v in _scalars(given))
    for script, steps in scripts:
        if script in seen:
            continue
        if steps is None:
            return UNCLEAR, script
        for inner, inner_step, _ in _service_calls(steps):
            kind, _via = _classify(hass, inner, inner_step, seen | {script})
            if kind:
                return kind, script
        if numbers:
            return UNCLEAR, script
    return "", ""


def _scalars(node: Any, key: str = "") -> Iterator[tuple]:
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _scalars(v, str(k))
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _scalars(v, key)
    elif node is not None and not isinstance(node, bool):
        yield key, node


def _numbers_in(value: Any) -> list:
    """The number, or comma-separated numbers, that a value consists of. Text that
    merely mentions one ("humidity in room 211") has none."""
    parts = [_URI_PREFIX.sub("", p).strip() for p in str(value).split(",")]
    return parts if all(re.fullmatch(r"\+?[\d\s().-]*\d[\d\s().-]*", p)
                        for p in parts) else []


def _phone_like(value: Any) -> bool:
    return any(10 <= len(re.sub(r"\D", "", n)) <= 15 for n in _numbers_in(value))


def phone_steps(hass, actions: Any) -> list:
    """Every step that calls, texts, or can't be told apart from one."""
    number_keys = {sip_call._field_name(hass, "sip_call_number_field", "number"),
                   *_NUMBER_KEYS}
    message_keys = {sip_call._field_name(hass, "sip_call_message_field", "message"),
                    "message"}
    found = []
    for service, step, repeats in _service_calls(actions):
        kind, via = _classify(hass, service, step)
        if not kind:
            continue
        item = PhoneStep(kind, via, repeats=repeats)
        given = _payload(step)
        if isinstance(given, str):
            item.values.append(("", given))
            given = {}
        if via:
            # Which value is the number is up to the script, so all of them count.
            item.values += list(_scalars(given))
        else:
            for key, value in _scalars(given):
                if key in message_keys:
                    item.message = str(value)
                elif key in number_keys or _phone_like(value):
                    item.values.append((key, value))
        found.append(item)
    return found


def has_blocked_number(steps: list) -> bool:
    return any(sip_call.is_blocked_number(n) for s in steps for _, v in s.values
               for n in (_numbers_in(v) or ([] if s.via else [v])))


def _plain(value: Any, limit: int = 60) -> str:
    """Text from the model, unable to pose as part of the question around it."""
    text = re.sub(r"[\"“”„«»]", "'", " ".join(str(value).split()))
    return text if len(text) <= limit else text[:limit].rstrip() + "… (cut short)"


def _value(hass, value: Any) -> str:
    if _is_template(value):
        return "something worked out when it runs"
    dest = sip_call.normalize_number(value)
    for name, saved in sip_call.contacts(hass).items():
        if dest == saved:
            return f"{name.title()} ({_plain(value)})"
    return _plain(value)


def _when(triggers: Any) -> str:
    said = []
    for t in triggers if isinstance(triggers, list) else [triggers]:
        t = t if isinstance(t, dict) else {}
        kind = str(t.get("trigger") or t.get("platform") or "")
        if kind == "time" and t.get("at"):
            said.append("at " + ", ".join(_plain(v) for _, v in _scalars(t["at"])))
        elif kind == "time_pattern":
            said.append("over and over, on a timer")
        elif kind == "sun" and t.get("event"):
            said.append(f"at {_plain(t['event'])}")
        elif t.get("entity_id"):
            said.append("when " + ", ".join(
                _plain(v) for _, v in _scalars(t["entity_id"])) + " changes")
        else:
            said.append(f"when triggered by: {_plain(kind or 'something custom')}")
    return " or ".join(dict.fromkeys(said))


def _describe(hass, step: PhoneStep) -> str:
    if step.via:
        what = {CALL: "place a call", TEXT: "send a text",
                UNCLEAR: "run something I can't fully check, which could call or text,"
                }[step.kind] + f" using {_plain(step.via)}"
        given = ", ".join(f'{_plain(k)} "{_value(hass, v)}"' if k else _value(hass, v)
                          for k, v in step.values)
        what += f" with {given}" if given else ""
    else:
        what = f"{step.kind} " + (" and ".join(
            _value(hass, v) for _, v in step.values) or "a number I can't see")
    if step.message:
        what += f' and say "{_plain(step.message, 300)}"'
    return what + (" (repeatedly)" if step.repeats else "")


def question(hass, alias: str, triggers: Any, steps: list) -> str:
    """What the user is agreeing to, built from the steps, not the model's words."""
    said = [_describe(hass, s) for s in steps]
    parts = [w + (f" ({said.count(w)} times)" if said.count(w) > 1 else "")
             for w in dict.fromkeys(said)]
    return (f'The automation "{_plain(alias)}" will {", then ".join(parts)}, '
            f"{_when(triggers)}. Shall I create it?")
