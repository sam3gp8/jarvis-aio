"""
JARVIS timers (MCU-GCR-002, M15 — household utilities; closes gap 3, the timer
half).

Named kitchen-style countdowns: "set a ten minute timer", "set a pasta timer for
15 minutes", "how long is left on the pasta timer", "cancel the pasta timer".

A timer is DATA, like a reminder — not a home-state actuation. The roadmap asks
for HA's native satellite timers where a device supports them, otherwise a small
persistent store; the native satellite timer manager is in-memory and
device-bound (it does not survive a restart and does not belong to "the house"),
so — and because the acceptance bar is "a named timer survives restart and fires
once" — JARVIS keeps its own persistent store here. It embeds no vendor timer and
assumes no hardware: a SQLite row per timer, a watcher that fires due timers via
TTS on the configured speakers. Creating, querying and cancelling are all local,
so timers work with the cloud down (the offline path in local_engine drives the
same functions).

On by default, with a ``timers_enabled`` panel switch. Never raises into callers:
every public coroutine returns a dict. Firing is deliberate and short-lived, so —
unlike reminders — it is not gated by quiet hours or presence: a timer you set
rings when it is up.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from homeassistant.core import callback

from .paths import config_path
from .sqlite_utils import ClosingConnection

_LOGGER = logging.getLogger(__name__)

DB_PATH = config_path("jarvis", "timers.db")

# Bounds: a timer is a short countdown, not a calendar reminder. 1 second to 24h.
MIN_SECONDS = 1
MAX_SECONDS = 24 * 60 * 60
MAX_ACTIVE = 50

SCHEMA = """
CREATE TABLE IF NOT EXISTS timers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created     TEXT NOT NULL,
    label       TEXT NOT NULL DEFAULT '',
    fire_at     TEXT NOT NULL,   -- ISO timestamp (naive local, matches reminders)
    duration_s  INTEGER NOT NULL,
    fired       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_timer_fire_at ON timers(fire_at);
"""


# ── config ───────────────────────────────────────────────────────────────────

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


def timers_enabled(hass) -> bool:
    """On by default — a countdown timer is a benign, always owner-initiated
    utility. The owner can turn it off in the panel."""
    v = _opt(hass, "timers_enabled", None)
    if v in (None, ""):
        return True
    return _as_bool(v)


# ── duration parsing ─────────────────────────────────────────────────────────

_DUR_UNIT = {
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
}
_DUR_PART = re.compile(
    r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?|[hms])\b", re.I)
_WORD_NUM = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fifteen": 15,
    "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60,
    "half": 0.5, "quarter": 0.25,
}


def _normalize_dur_text(text: str) -> str:
    """Spell out word-numbers next to a unit so the digit regex can see them
    ("an hour" -> "1 hour", "half an hour" -> "0.5 hour", "hour and a half" ->
    "hour 0.5x")."""
    t = str(text or "").strip().lower()
    t = re.sub(r"\bhalf\s+an?\s+", "0.5 ", t)
    t = re.sub(r"\bquarter\s+of\s+an?\s+", "0.25 ", t)
    t = re.sub(r"\band\s+a\s+half\b", " 0.5x", t)
    for word, num in _WORD_NUM.items():
        t = re.sub(rf"\b{re.escape(word)}\b", str(num), t)
    return t


def parse_duration(text: str) -> Optional[int]:
    """Parse a spoken duration into whole seconds, or None if nothing parses.

    Handles "10 minutes", "1 hour 30 minutes", "90 seconds", "an hour and a
    half", "half an hour", "a minute and a half", "quarter of an hour". A bare
    number with no unit is NOT a duration (avoids mis-reading e.g. "set a timer"
    with a stray number elsewhere)."""
    if not text:
        return None
    t = _normalize_dur_text(text)
    total = 0.0
    last_unit_s = 0
    found = False
    for m in _DUR_PART.finditer(t):
        found = True
        val = float(m.group(1))
        unit = m.group(2).lower()
        secs = _DUR_UNIT.get(unit, _DUR_UNIT.get(unit[0], 0))
        total += val * secs
        last_unit_s = secs
    # "... and a half" → half of the smallest unit just named.
    if re.search(r"\b0\.5x\b", t) and last_unit_s:
        total += 0.5 * last_unit_s
        found = True
    if not found:
        return None
    secs = int(round(total))
    return secs if secs > 0 else None


# Filler words stripped when pulling a timer's label out of a spoken phrase.
_LABEL_FILLER = {
    "set", "start", "create", "make", "run", "put", "on", "give", "me", "please",
    "a", "an", "the", "my", "for", "and", "of", "timer", "timers", "0.5x",
    "half", "quarter", "to", "with", "new",
}


def parse_timer_phrase(text: str) -> tuple[Optional[int], str]:
    """Split a spoken 'set' phrase into (seconds, label). Removes the duration
    tokens and filler so "set a pasta timer for 15 minutes" -> (900, "pasta")
    and "set a ten minute timer" -> (600, "")."""
    secs = parse_duration(text)
    norm = _normalize_dur_text(text)
    # Drop the duration spans (number + unit), then the lone unit markers.
    norm = _DUR_PART.sub(" ", norm)
    norm = re.sub(r"\b\d+(?:\.\d+)?\b", " ", norm)
    words = [w for w in re.split(r"\s+", re.sub(r"[.,!?;:]", " ", norm))
             if w and w not in _LABEL_FILLER]
    label = " ".join(words).strip()
    return secs, _clean_label(label)


def _clean_label(label: Optional[str]) -> str:
    """Normalize a timer label: trim, drop a trailing/leading 'timer', cap size."""
    if not label:
        return ""
    s = re.sub(r"\s+", " ", str(label)).strip().strip(".,!?;:").strip()
    s = re.sub(r"^(?:the|my|a|an)\s+", "", s, flags=re.I).strip()
    s = re.sub(r"\btimer$", "", s, flags=re.I).strip()
    return s[:60]


# ── store (sync; call via async_add_executor_job) ─────────────────────────────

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


def store_add(label: str, fire_at: datetime, duration_s: int) -> int:
    try:
        with _connect() as conn:
            cur = conn.execute(
                "INSERT INTO timers (created, label, fire_at, duration_s) "
                "VALUES (?, ?, ?, ?)",
                (datetime.now().isoformat(), label, fire_at.isoformat(), int(duration_s)),
            )
            return cur.lastrowid
    except Exception as exc:
        _LOGGER.warning("JARVIS: timer insert failed: %s", exc)
        return -1


def store_active(now: Optional[datetime] = None) -> list[dict]:
    """Every not-yet-fired timer, soonest first."""
    try:
        with _connect() as conn:
            rows = conn.execute(
                "SELECT * FROM timers WHERE fired = 0 ORDER BY fire_at ASC"
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        _LOGGER.warning("JARVIS: timer read error: %s", exc)
        return []


def store_due(now: Optional[datetime] = None) -> list[dict]:
    now = now or datetime.now()
    try:
        with _connect() as conn:
            rows = conn.execute(
                "SELECT * FROM timers WHERE fired = 0 AND fire_at <= ? "
                "ORDER BY fire_at ASC",
                (now.isoformat(),),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        _LOGGER.warning("JARVIS: timer due read error: %s", exc)
        return []


def store_claim(timer_id: int) -> bool:
    """Atomically mark a timer fired. Returns True exactly once per timer, so a
    due timer announces once even if a tick and a reload race."""
    try:
        with _connect() as conn:
            cur = conn.execute(
                "UPDATE timers SET fired = 1 WHERE id = ? AND fired = 0",
                (int(timer_id),),
            )
            return cur.rowcount == 1
    except Exception as exc:
        _LOGGER.debug("JARVIS: timer claim error: %s", exc)
        return False


def store_cancel(ids: list[int]) -> int:
    if not ids:
        return 0
    try:
        with _connect() as conn:
            marks = ",".join("?" for _ in ids)   # placeholders only — values bound below
            cur = conn.execute(
                f"DELETE FROM timers WHERE fired = 0 AND id IN ({marks})",  # nosec B608
                [int(i) for i in ids],
            )
            return cur.rowcount
    except Exception as exc:
        _LOGGER.debug("JARVIS: timer cancel error: %s", exc)
        return 0


def store_purge_fired(before: Optional[datetime] = None) -> int:
    """Housekeeping: drop fired rows so the table never grows without bound."""
    try:
        with _connect() as conn:
            cur = conn.execute("DELETE FROM timers WHERE fired = 1")
            return cur.rowcount
    except Exception:
        return 0


# ── helpers ──────────────────────────────────────────────────────────────────

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _remaining_s(timer: dict, now: Optional[datetime] = None) -> int:
    now = now or datetime.now()
    try:
        fire_at = datetime.fromisoformat(timer["fire_at"])
    except Exception:
        return 0
    return max(0, int(round((fire_at - now).total_seconds())))


def human_duration(secs: int) -> str:
    """"1 hour 5 minutes", "10 minutes", "45 seconds" — for speech."""
    secs = max(0, int(secs))
    if secs == 0:
        return "no time"
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if s and not h:  # drop seconds once we're into hours — speech stays short
        parts.append(f"{s} second{'s' if s != 1 else ''}")
    return " ".join(parts) or f"{secs} seconds"


def _label_phrase(label: str) -> str:
    """"pasta timer" / "timer" — how a timer is named back to the owner."""
    label = _clean_label(label)
    return f"{label} timer" if label else "timer"


def _match_timers(active: list[dict], label: Optional[str]) -> list[dict]:
    """Resolve which active timers a label refers to. No label → all. A label
    matches on its cleaned form against each timer's cleaned label (exact first,
    then substring)."""
    if label is None or not _clean_label(label):
        return list(active)
    want = _norm(_clean_label(label))
    exact = [t for t in active if _norm(t.get("label", "")) == want]
    if exact:
        return exact
    return [t for t in active if want in _norm(t.get("label", "")) or
            _norm(t.get("label", "")) in want and t.get("label")]


# ── public ops (never raise) ──────────────────────────────────────────────────

async def _run(hass, fn, *args):
    return await hass.async_add_executor_job(fn, *args)


async def start_timer(hass, *, duration=None, seconds=None, label=None) -> dict:
    """Create a countdown. ``seconds`` (number) wins; else ``duration`` is parsed
    as a spoken string. Returns a dict (never raises)."""
    secs: Optional[int] = None
    if seconds is not None:
        try:
            secs = int(round(float(seconds)))
        except (TypeError, ValueError):
            secs = None
    if secs is None and duration is not None:
        if isinstance(duration, (int, float)):
            secs = int(round(duration))
        else:
            secs = parse_duration(str(duration))
    if secs is None:
        return {"success": False, "error": "I didn't catch how long the timer "
                "should run. Tell me a duration, like ten minutes."}
    if secs < MIN_SECONDS:
        return {"success": False, "error": "That's too short for a timer."}
    if secs > MAX_SECONDS:
        return {"success": False, "error": "I can only set timers up to 24 hours."}

    active = await _run(hass, store_active)
    if len(active) >= MAX_ACTIVE:
        return {"success": False, "error": "There are too many timers running "
                "already. Cancel one first."}

    clean = _clean_label(label)
    fire_at = datetime.now() + timedelta(seconds=secs)
    tid = await _run(hass, store_add, clean, fire_at, secs)
    if tid < 0:
        return {"success": False, "error": "I couldn't start the timer."}
    return {
        "success": True,
        "timer_id": tid,
        "label": clean,
        "phrase": _label_phrase(clean),
        "seconds": secs,
        "duration": human_duration(secs),
        "fire_at": fire_at.isoformat(),
    }


async def query_timers(hass, *, label=None) -> dict:
    """List running timers (optionally matching a label) with remaining time."""
    active = await _run(hass, store_active)
    now = datetime.now()
    matched = _match_timers(active, label)
    timers = [{
        "label": t.get("label", ""),
        "phrase": _label_phrase(t.get("label", "")),
        "remaining_s": _remaining_s(t, now),
        "remaining": human_duration(_remaining_s(t, now)),
    } for t in matched]
    return {
        "success": True,
        "count": len(timers),
        "timers": timers,
        "matched_label": label,
        "any_running": bool(active),
    }


async def cancel_timer(hass, *, label=None) -> dict:
    """Cancel timers. No label with one running → cancel it; no label with
    several → ambiguous (lists them); "all"/"every" → cancel all; a label →
    cancel matching."""
    active = await _run(hass, store_active)
    if not active:
        return {"success": False, "error": "There are no timers running."}

    clean = _clean_label(label)
    if label is not None and _norm(str(label)) in ("all", "every", "all timers",
                                                   "every timer", "them all"):
        n = await _run(hass, store_cancel, [t["id"] for t in active])
        return {"success": True, "cancelled": n, "label": None, "all": True}

    if not clean:
        if len(active) == 1:
            n = await _run(hass, store_cancel, [active[0]["id"]])
            return {"success": True, "cancelled": n,
                    "phrase": _label_phrase(active[0].get("label", ""))}
        return {"success": False, "error": "Which timer? There's more than one "
                "running.", "options": [_label_phrase(t.get("label", "")) for t in active]}

    matched = _match_timers(active, label)
    if not matched:
        return {"success": False, "error": f"I don't have a {clean} timer running.",
                "options": [_label_phrase(t.get("label", "")) for t in active]}
    n = await _run(hass, store_cancel, [t["id"] for t in matched])
    return {"success": True, "cancelled": n, "phrase": _label_phrase(clean)}


async def manage(hass, *, action: str, duration=None, label=None) -> dict:
    """Dispatch for the agent tool. action ∈ {set, query, cancel}."""
    act = _norm(action)
    if act in ("set", "start", "add", "create"):
        return await start_timer(hass, duration=duration, label=label)
    if act in ("query", "status", "check", "read", "list", "remaining"):
        return await query_timers(hass, label=label)
    if act in ("cancel", "stop", "remove", "delete"):
        return await cancel_timer(hass, label=label)
    return {"success": False, "error": f"Unknown timer action '{action}'."}


# ── firing (watcher) ──────────────────────────────────────────────────────────

async def fire_due_timers(hass, honorific: str, tts_entity, speakers,
                          announce=None) -> list[str]:
    """Announce every due timer exactly once (atomic claim). Returns the phrases
    fired. No quiet-hours/presence gate: a countdown the owner set rings when it
    is up. ``announce`` is the coroutine used to speak (defaults to
    tts_helper.async_announce; injectable for tests). Never raises."""
    try:
        due = await _run(hass, store_due)
    except Exception:
        return []
    if not due:
        return []
    if announce is None:
        from .tts_helper import async_announce as announce
    fired: list[str] = []
    for t in due:
        claimed = await _run(hass, store_claim, t["id"])
        if not claimed:
            continue  # another tick/reload already fired it
        phrase = _label_phrase(t.get("label", ""))
        text = f"{honorific}, your {phrase} is up."
        try:
            await announce(hass, text, tts_entity, speakers)
        except Exception as exc:
            _LOGGER.warning("JARVIS: timer announce failed: %s", exc)
        fired.append(phrase)
    return fired


class TimerWatcher:
    """Periodic task that fires due timers via TTS. Mirrors ReminderWatcher.

    Timers persist in SQLite, so a timer set before a restart is still due after
    it and fires once (the claim guarantees once). The tick is injectable so the
    firing logic is unit-testable without Home Assistant.
    """

    INTERVAL_S = 10  # countdown accuracy; cheap single-row SQLite read per tick

    def __init__(self, hass, honorific_getter, tts_getter, speakers_getter,
                 tracker=None):
        self.hass = hass
        self._honorific_getter = honorific_getter
        self._tts_getter = tts_getter
        self._speakers_getter = speakers_getter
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
        _LOGGER.info("JARVIS timers active.")

    async def async_stop(self) -> None:
        if self._unsub:
            try:
                self._unsub()
            except Exception:
                pass
            self._unsub = None

    async def _check_async(self) -> None:
        if not timers_enabled(self.hass):
            return
        honorific = self._honorific_getter()
        tts_entity = self._tts_getter()
        speakers = self._speakers_getter()
        await fire_due_timers(self.hass, honorific, tts_entity, speakers)
