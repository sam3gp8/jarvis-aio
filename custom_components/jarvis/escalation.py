"""
JARVIS emergency escalation ladder (MCU-GCR-002, M17 — care & emergency reach;
closes gap 7, the "no outside reach, no repeat-until-answered" half).

When a *critical* hazard (smoke, CO, water) or a *confirmed* intrusion goes
unacknowledged, the household push alone is not enough: nobody may be home to see
it. This module adds the outward, repeat-until-answered half of the alert.

The household is still notified first, by the existing hazard/intrusion path. The
ladder then waits a configured grace window for someone to acknowledge; if no one
does, it reaches owner-defined *outside* contacts — each through its own
transport, a real SIP/VoIP call where the owner configured one, otherwise an SMS
or a push — and repeats, round after round, until someone acknowledges or the
rounds are exhausted. Every round is journaled (a ``jarvis_escalation`` event and
a durable row) so the sequence is auditable.

Design rules this module holds to:

* **Deterministic and offline.** This is a safety path, so it never calls a
  language model and never depends on the cloud. Reaching a contact uses only the
  M16 communication seams (``sip_call`` / ``sms_link`` / ``notify``).
* **A placed call is NOT an acknowledgement.** A SIP call that "completes" is
  indistinguishable from one that went to voicemail, so the ladder only ever
  stops on a *real* acknowledgement (the owner's ack on the hazard or intrusion),
  never because a message was sent.
* **Never reaches emergency services.** It inherits ``sip_call``'s block on
  911/988/N11/premium numbers; JARVIS is supplementary and says so.
* **Off by default, owner-enabled, portable.** No contact, number or topology is
  baked in — the owner supplies the contacts and transports in Settings.
* **Survives restart.** Active ladders live in SQLite, so an escalation that was
  running before a restart keeps running after it.

Never raises into callers: every public coroutine/function returns a dict (or a
plain value) and logs on failure.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from homeassistant.core import callback

from .paths import config_path
from .sqlite_utils import ClosingConnection

_LOGGER = logging.getLogger(__name__)

DB_PATH = config_path("jarvis", "escalation.db")

# Bounds (seconds / rounds). The grace window is how long the household has to
# acknowledge before the first outside reach, and between rounds.
MIN_STEP_SECONDS = 15
MAX_STEP_SECONDS = 60 * 60
DEFAULT_STEP_SECONDS = 120
MIN_ROUNDS = 1
MAX_ROUNDS_CAP = 20
DEFAULT_MAX_ROUNDS = 3

VALID_TRANSPORTS = ("call", "sms", "notify")

SCHEMA = """
CREATE TABLE IF NOT EXISTS escalations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created     TEXT NOT NULL,
    alert_key   TEXT NOT NULL,
    kind        TEXT NOT NULL,          -- 'hazard' | 'intrusion'
    message     TEXT NOT NULL DEFAULT '',
    armed_at    TEXT NOT NULL,
    next_fire   TEXT NOT NULL,          -- ISO; when the next round is due
    round_no    INTEGER NOT NULL DEFAULT 0,
    resolved    INTEGER NOT NULL DEFAULT 0,
    reason      TEXT NOT NULL DEFAULT '',
    last_round  TEXT NOT NULL DEFAULT ''  -- JSON of the last round's per-contact results
);
CREATE INDEX IF NOT EXISTS idx_esc_next_fire ON escalations(next_fire);
CREATE INDEX IF NOT EXISTS idx_esc_key ON escalations(alert_key);
"""


# ── config ─────────────────────────────────────────────────────────────────────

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


def _as_int(v, default: int, lo: int, hi: int) -> int:
    try:
        n = int(float(v))
    except Exception:
        return default
    return max(lo, min(hi, n))


def escalation_enabled(hass) -> bool:
    """Off by default — reaching outside the home is a serious, owner-chosen
    action, so it stays dormant until the owner turns it on and adds contacts."""
    return _as_bool(_opt(hass, "escalation_enabled", False))


def step_seconds(hass) -> int:
    return _as_int(_opt(hass, "escalation_step_seconds", DEFAULT_STEP_SECONDS),
                   DEFAULT_STEP_SECONDS, MIN_STEP_SECONDS, MAX_STEP_SECONDS)


def max_rounds(hass) -> int:
    return _as_int(_opt(hass, "escalation_max_rounds", DEFAULT_MAX_ROUNDS),
                   DEFAULT_MAX_ROUNDS, MIN_ROUNDS, MAX_ROUNDS_CAP)


def contacts(hass) -> list:
    """Normalise the owner's emergency contacts to a list of
    ``{"name", "transport", "address"}``. Drops entries missing an address or
    with an unknown transport, so a half-filled row never silently misfires."""
    raw = _opt(hass, "emergency_contacts", []) or []
    if isinstance(raw, dict):
        # Two map shapes are tolerated: the panel saves {address: transport}
        # (key is the number / notify.* service, value the transport), and an
        # older {name: {transport, address}} nested shape.
        expanded = []
        for k, v in raw.items():
            if isinstance(v, dict):
                expanded.append({"name": k, **v})
            else:
                expanded.append({"name": k, "address": k, "transport": v})
        raw = expanded
    out = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        transport = str(item.get("transport", "")).strip().lower()
        address = str(item.get("address", "")).strip()
        name = str(item.get("name", "")).strip() or address
        if transport not in VALID_TRANSPORTS or not address:
            continue
        out.append({"name": name, "transport": transport, "address": address})
    return out


# ── store (sync; call via async_add_executor_job) ───────────────────────────────

def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), factory=ClosingConnection)
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def _row_to_dict(row) -> dict:
    d = dict(row)
    try:
        d["last_round"] = json.loads(d.get("last_round") or "[]")
    except Exception:
        d["last_round"] = []
    return d


def store_arm(alert_key: str, kind: str, message: str,
              armed_at: datetime, next_fire: datetime) -> int:
    """Open a ladder for an alert. Idempotent per unresolved ``alert_key`` — if
    one is already running for this alert we keep it (returns its id), so a hazard
    that keeps re-firing doesn't stack ladders."""
    try:
        with _connect() as conn:
            cur = conn.execute(
                "SELECT id FROM escalations WHERE alert_key = ? AND resolved = 0 "
                "ORDER BY id LIMIT 1", (str(alert_key),))
            existing = cur.fetchone()
            if existing:
                return int(existing["id"])
            cur = conn.execute(
                "INSERT INTO escalations (created, alert_key, kind, message, "
                "armed_at, next_fire) VALUES (?, ?, ?, ?, ?, ?)",
                (datetime.now().isoformat(), str(alert_key), str(kind),
                 str(message or ""), armed_at.isoformat(), next_fire.isoformat()),
            )
            return int(cur.lastrowid)
    except Exception as exc:
        _LOGGER.warning("JARVIS: escalation arm failed: %s", exc)
        return -1


def store_due(now: datetime) -> list:
    try:
        with _connect() as conn:
            cur = conn.execute(
                "SELECT * FROM escalations WHERE resolved = 0 AND next_fire <= ? "
                "ORDER BY id", (now.isoformat(),))
            return [_row_to_dict(r) for r in cur.fetchall()]
    except Exception as exc:
        _LOGGER.debug("JARVIS: escalation due read failed: %s", exc)
        return []


def store_active() -> list:
    try:
        with _connect() as conn:
            cur = conn.execute(
                "SELECT * FROM escalations WHERE resolved = 0 ORDER BY id")
            return [_row_to_dict(r) for r in cur.fetchall()]
    except Exception:
        return []


def store_advance(esc_id: int, next_fire: datetime, round_no: int,
                  last_round: Optional[list] = None) -> bool:
    try:
        with _connect() as conn:
            cur = conn.execute(
                "UPDATE escalations SET next_fire = ?, round_no = ?, last_round = ? "
                "WHERE id = ? AND resolved = 0",
                (next_fire.isoformat(), int(round_no),
                 json.dumps(last_round or []), int(esc_id)),
            )
            return cur.rowcount == 1
    except Exception as exc:
        _LOGGER.debug("JARVIS: escalation advance failed: %s", exc)
        return False


def store_resolve(alert_key: str, reason: str) -> int:
    """Resolve every open ladder for an alert key. Returns how many were closed
    (so a caller can tell whether an ack actually stopped something)."""
    try:
        with _connect() as conn:
            cur = conn.execute(
                "UPDATE escalations SET resolved = 1, reason = ? "
                "WHERE alert_key = ? AND resolved = 0",
                (str(reason or "resolved"), str(alert_key)),
            )
            return cur.rowcount
    except Exception as exc:
        _LOGGER.debug("JARVIS: escalation resolve failed: %s", exc)
        return 0


def store_resolve_id(esc_id: int, reason: str) -> bool:
    try:
        with _connect() as conn:
            cur = conn.execute(
                "UPDATE escalations SET resolved = 1, reason = ? "
                "WHERE id = ? AND resolved = 0",
                (str(reason or "resolved"), int(esc_id)),
            )
            return cur.rowcount == 1
    except Exception:
        return False


def store_purge_resolved() -> int:
    try:
        with _connect() as conn:
            cur = conn.execute("DELETE FROM escalations WHERE resolved = 1")
            return cur.rowcount
    except Exception:
        return 0


# ── acknowledgement ──────────────────────────────────────────────────────────

def parse_alert_key(alert_key: str) -> tuple:
    """``"hazard:<kind>:<sensor_id>"`` → ("hazard", kind, sensor_id);
    ``"intrusion"`` → ("intrusion", "", ""). Tolerant of extra colons in ids."""
    parts = str(alert_key or "").split(":", 2)
    if not parts:
        return ("", "", "")
    head = parts[0]
    kind = parts[1] if len(parts) > 1 else ""
    sensor = parts[2] if len(parts) > 2 else ""
    return (head, kind, sensor)


def hazard_alert_key(hazard_kind: str, sensor_id: str) -> str:
    return f"hazard:{hazard_kind}:{sensor_id}"


def default_ack_check(hass, kind: str, alert_key: str) -> bool:
    """True when the alert has been acknowledged OR is no longer active (nothing
    left to escalate). Fail-safe: on any error, returns False so the ladder keeps
    trying rather than silently stopping on a real emergency."""
    try:
        if kind == "intrusion":
            from . import intrusion
            return bool(intrusion.is_acknowledged())
        if kind == "hazard":
            from . import hazard_situation
            mgr = hazard_situation._get_lifecycle_manager(hass)
            if mgr is None:
                return False
            _, hk, sensor = parse_alert_key(alert_key)
            found = False
            for h in mgr.active_hazards():
                if str(h.get("hazard_kind", "")) == hk and \
                        str(h.get("sensor_id", "")) == sensor:
                    found = True
                    if h.get("acknowledged"):
                        return True
            # The episode is gone (cleared/resolved) → nothing to escalate.
            return not found
        if kind == "wellness":
            from . import wellness
            return bool(wellness.is_answered(hass, alert_key))
    except Exception as exc:
        _LOGGER.debug("JARVIS: escalation ack check failed: %s", exc)
    return False


# ── reaching contacts ──────────────────────────────────────────────────────────

def _contact_text(message: str) -> str:
    msg = str(message or "").strip() or "A home emergency alert was raised."
    # Always make clear this is an automated, non-emergency-services message.
    return (f"{msg} This is an automated alert from the home assistant — it is "
            "not an emergency service. Please check on the home.")


async def _default_send(hass, contact: dict, message: str) -> dict:
    """Reach one contact through its transport. Returns a JSON-safe result dict.
    Never raises. The notify transport is the only world-mutating service call in
    this module (classified in kernel_bypass_check); call and sms go through the
    already-classified M16 seams."""
    transport = contact.get("transport")
    address = contact.get("address", "")
    text = str(message or "")
    try:
        if transport == "call":
            from . import sip_call
            # confirm=True: the owner pre-authorised this by configuring the
            # contact for emergency escalation. The emergency-number block still
            # applies inside place_call.
            res = await sip_call.place_call(
                hass, to=address, message=text, purpose="emergency escalation",
                confirm=True)
            ok = bool(res.get("success"))
            return {"contact": contact.get("name"), "transport": "call",
                    "ok": ok, "detail": res.get("error") or res.get("status", "")}
        if transport == "sms":
            from . import sms_link
            ok = bool(await sms_link._send(hass, text, recipient=address))
            return {"contact": contact.get("name"), "transport": "sms", "ok": ok}
        if transport == "notify":
            name = address.split(".", 1)[1] if address.startswith("notify.") else address
            await hass.services.async_call(
                "notify", name, {"message": text,
                                  "title": "Home emergency alert"}, blocking=False)
            return {"contact": contact.get("name"), "transport": "notify", "ok": True}
    except Exception as exc:
        _LOGGER.debug("JARVIS: escalation reach failed (%s): %s", transport, exc)
        return {"contact": contact.get("name"), "transport": transport,
                "ok": False, "detail": str(exc)}
    return {"contact": contact.get("name"), "transport": transport,
            "ok": False, "detail": "unknown transport"}


async def reach_contacts(hass, message: str, *, send=None) -> list:
    """Reach every configured contact once, with the non-emergency-services
    disclaimer applied here (policy, not transport) so it holds whatever send
    seam is used. ``send`` is injectable for tests."""
    sender = send or _default_send
    text = _contact_text(message)
    results = []
    for c in contacts(hass):
        results.append(await sender(hass, c, text))
    return results


# ── arming / disarming ───────────────────────────────────────────────────────

def arm(hass, *, alert_key: str, kind: str, message: str,
        now: Optional[datetime] = None) -> dict:
    """Arm a ladder for an unacknowledged critical alert. The first outside reach
    happens one grace window from now, giving the household time to acknowledge.
    No-op (but not an error) when the feature is off or no contacts are set."""
    try:
        if not escalation_enabled(hass):
            return {"armed": False, "reason": "disabled"}
        if not contacts(hass):
            return {"armed": False, "reason": "no_contacts"}
        now = now or datetime.now()
        next_fire = now + timedelta(seconds=step_seconds(hass))
        esc_id = store_arm(str(alert_key), str(kind), str(message or ""),
                           now, next_fire)
        if esc_id < 0:
            return {"armed": False, "reason": "store_error"}
        return {"armed": True, "id": esc_id, "alert_key": alert_key,
                "first_reach_at": next_fire.isoformat()}
    except Exception as exc:
        _LOGGER.debug("JARVIS: escalation arm error: %s", exc)
        return {"armed": False, "reason": "error"}


def disarm(hass, alert_key: str, *, reason: str = "acknowledged") -> dict:
    """Stop the ladder(s) for an alert — called when the owner acknowledges."""
    try:
        closed = store_resolve(str(alert_key), str(reason))
        return {"disarmed": closed > 0, "closed": closed}
    except Exception:
        return {"disarmed": False, "closed": 0}


# ── the tick ─────────────────────────────────────────────────────────────────

def _fire_event(hass, payload: dict) -> None:
    try:
        hass.bus.async_fire("jarvis_escalation", payload)
    except Exception:
        pass


async def async_fire_due(hass, *, now: Optional[datetime] = None,
                         ack_check=None, send=None) -> dict:
    """Advance every due ladder once. For each: if acknowledged (or no longer
    active) → resolve; else if rounds exhausted → resolve; else reach all
    contacts, journal, and schedule the next round. Returns a small summary."""
    now = now or datetime.now()
    checker = ack_check or default_ack_check
    reached_rounds = 0
    resolved = 0
    try:
        due = await hass.async_add_executor_job(store_due, now)
    except Exception:
        due = store_due(now)
    for esc in due:
        alert_key = esc.get("alert_key", "")
        kind = esc.get("kind", "")
        esc_id = int(esc.get("id", 0))
        # 1) Acknowledged / no longer active → stop. A placed call never counts.
        try:
            acked = bool(checker(hass, kind, alert_key))
        except Exception:
            acked = False
        if acked:
            await _store(hass, store_resolve, alert_key, "acknowledged")
            _fire_event(hass, {"alert_key": alert_key, "action": "resolved",
                               "reason": "acknowledged"})
            resolved += 1
            continue
        # 2) Rounds exhausted → stop, but say so.
        round_no = int(esc.get("round_no", 0))
        if round_no >= max_rounds(hass):
            await _store(hass, store_resolve, alert_key, "exhausted")
            _fire_event(hass, {"alert_key": alert_key, "action": "resolved",
                               "reason": "exhausted", "rounds": round_no})
            resolved += 1
            continue
        # 3) Reach the contacts, journal, schedule the next round.
        results = await reach_contacts(hass, esc.get("message", ""), send=send)
        next_fire = now + timedelta(seconds=step_seconds(hass))
        await _store(hass, store_advance, esc_id, next_fire, round_no + 1, results)
        _fire_event(hass, {"alert_key": alert_key, "action": "reached",
                           "round": round_no + 1, "results": results})
        reached_rounds += 1
    return {"reached": reached_rounds, "resolved": resolved, "due": len(due)}


async def _store(hass, fn, *args):
    """Run a sync store call off the event loop when possible."""
    try:
        return await hass.async_add_executor_job(fn, *args)
    except Exception:
        return fn(*args)


# ── watcher ────────────────────────────────────────────────────────────────────

class EscalationWatcher:
    """Periodic task that advances due ladders. Mirrors TimerWatcher. The tick is
    injectable so the firing logic is unit-testable without Home Assistant."""

    INTERVAL_S = 30

    def __init__(self, hass, tracker=None):
        self.hass = hass
        self._tracker = tracker
        self._unsub = None

    def _default_tracker(self, cb):
        from homeassistant.helpers.event import async_track_time_interval
        return async_track_time_interval(
            self.hass, cb, timedelta(seconds=self.INTERVAL_S))

    async def async_start(self) -> None:
        @callback
        def _cb(now=None):
            return self.hass.async_create_task(self._check_async())
        self._unsub = (self._tracker or self._default_tracker)(_cb)
        _LOGGER.info("JARVIS emergency escalation active.")

    async def async_stop(self) -> None:
        if self._unsub:
            try:
                self._unsub()
            except Exception:
                pass
            self._unsub = None

    async def _check_async(self) -> None:
        if not escalation_enabled(self.hass):
            return
        await async_fire_due(self.hass)
