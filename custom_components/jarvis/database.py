"""JARVIS — Conversation database (SQLite)."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .paths import config_path
from .sqlite_utils import ClosingConnection

_LOGGER = logging.getLogger(__name__)

DB_PATH = config_path("jarvis", "conversations.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT    NOT NULL,
    device_id   TEXT    NOT NULL DEFAULT 'unknown',
    role        TEXT    NOT NULL CHECK(role IN ('user','assistant')),
    content     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_timestamp ON conversations(timestamp);
CREATE INDEX IF NOT EXISTS idx_device    ON conversations(device_id);

CREATE TABLE IF NOT EXISTS sentinel_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT    NOT NULL,
    entity_id   TEXT    NOT NULL,
    event_type  TEXT    NOT NULL,
    detail      TEXT
);

CREATE TABLE IF NOT EXISTS activity_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT    NOT NULL,
    entity_id   TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL DEFAULT 'other',
    urgency     TEXT    NOT NULL DEFAULT 'low',
    message     TEXT    NOT NULL DEFAULT '',
    was_spoken  INTEGER NOT NULL DEFAULT 0,
    source      TEXT    NOT NULL DEFAULT 'observer'
);
CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_log(timestamp);

CREATE TABLE IF NOT EXISTS announcement_provenance (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp        TEXT    NOT NULL,
    context          TEXT    NOT NULL DEFAULT '',
    subsystem        TEXT    NOT NULL DEFAULT '',
    trigger          TEXT    NOT NULL DEFAULT '',
    context_hash     TEXT    NOT NULL DEFAULT '',
    context_lines    TEXT    NOT NULL DEFAULT '[]',
    raw_text         TEXT    NOT NULL DEFAULT '',
    final_text       TEXT    NOT NULL DEFAULT '',
    scrubbed         INTEGER NOT NULL DEFAULT 0,
    scrub_reasons    TEXT    NOT NULL DEFAULT '[]',
    delivery_channel TEXT    NOT NULL DEFAULT 'tts',
    tts_entity       TEXT    NOT NULL DEFAULT '',
    targets          TEXT    NOT NULL DEFAULT '[]',
    executed_actions TEXT    NOT NULL DEFAULT '[]',
    delivered        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ann_prov_ts ON announcement_provenance(timestamp);
"""


_last_error: Optional[str] = None   # last connect/schema failure, for diagnostics


# How long a contended connection waits for a lock before giving up. The
# conversation store is written by the observer/agent while diagnostics and the
# activity feed read it, so without this a concurrent access raised "database is
# locked" immediately (see database.py read/connect errors).
_BUSY_TIMEOUT_S = 15.0


def _connect() -> sqlite3.Connection:
    global _last_error
    conn: sqlite3.Connection | None = None
    try:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        # timeout → wait for a lock instead of raising "database is locked" at
        # once; WAL → a reader and a writer can hold the DB at the same time
        # (the recorder-style concurrency HA itself uses). busy_timeout is the
        # same wait expressed as a pragma, for the WAL checkpointer too.
        conn = sqlite3.connect(
            str(DB_PATH), timeout=_BUSY_TIMEOUT_S, factory=ClosingConnection)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            # A read-only FS or an exclusive lock can refuse the switch; the
            # busy_timeout below still prevents the immediate-lock failures.
            pass
        conn.execute(f"PRAGMA busy_timeout={int(_BUSY_TIMEOUT_S * 1000)}")
        conn.executescript(SCHEMA)
        conn.commit()
        _last_error = None
        return conn
    except Exception as exc:
        # A schema/migration failure is NOT swallowed silently — it's logged and
        # retained so diagnostics can report the store as degraded. Callers still
        # handle the raised error for the individual operation.
        if conn is not None:
            conn.close()
        _last_error = f"{type(exc).__name__}: {exc}"
        _LOGGER.error("conversation DB connect/schema failed: %s", exc)
        raise


def health() -> dict:
    """Actively probe the conversation store: connect, apply the schema, and run
    a trivial read. Returns ``{'ok': bool, 'error': str}``. Diagnostics uses this
    so a failed schema/migration surfaces as degraded instead of silent no-ops."""
    try:
        conn = _connect()
        try:
            conn.execute("SELECT 1 FROM conversations LIMIT 1")
        finally:
            conn.close()
        return {"ok": True, "error": ""}
    except Exception as exc:
        return {"ok": False, "error": _last_error or f"{type(exc).__name__}: {exc}"}


# ── Conversation history ──────────────────────────────────────────────────────

def save_message(role: str, content: str, device_id: str = "unknown") -> None:
    """Persist a single conversation turn."""
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO conversations (timestamp, device_id, role, content) VALUES (?,?,?,?)",
                (datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), device_id, role, content),
            )
    except Exception as exc:
        _LOGGER.warning("JARVIS DB write error: %s", exc)


def get_recent_messages(
    hours: int = 24,
    device_id: Optional[str] = None,
    limit: int = 200,
) -> list[dict]:
    """Return recent conversation rows, oldest first."""
    try:
        since = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)).isoformat()
        with _connect() as conn:
            if device_id:
                rows = conn.execute(
                    "SELECT * FROM (SELECT * FROM conversations WHERE timestamp > ? AND device_id = ? "
                    "ORDER BY timestamp DESC LIMIT ?) ORDER BY timestamp ASC",
                    (since, device_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM (SELECT * FROM conversations WHERE timestamp > ? "
                    "ORDER BY timestamp DESC LIMIT ?) ORDER BY timestamp ASC",
                    (since, limit),
                ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        _LOGGER.warning("JARVIS DB read error: %s", exc)
        return []


def get_stats() -> dict:
    """Return quick stats for diagnostics."""
    try:
        with _connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            oldest = conn.execute(
                "SELECT MIN(timestamp) FROM conversations"
            ).fetchone()[0]
            return {"total_messages": total, "oldest_entry": oldest}
    except Exception:
        return {}


# ── Sentinel events ───────────────────────────────────────────────────────────

def save_sentinel_event(entity_id: str, event_type: str, detail: str = "") -> None:
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO sentinel_events (timestamp, entity_id, event_type, detail) VALUES (?,?,?,?)",
                (datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), entity_id, event_type, detail),
            )
    except Exception as exc:
        _LOGGER.warning("JARVIS sentinel DB write error: %s", exc)


def purge_old_records(days: int = 30) -> int:
    """Delete conversation / sentinel / activity rows older than `days`, then
    VACUUM to reclaim the freed disk (a plain DELETE leaves the file the same
    size). `days` <= 0 is a no-op (keep forever). Returns total rows deleted."""
    try:
        if int(days) <= 0:
            return 0                              # retain everything
    except (TypeError, ValueError):
        return 0
    try:
        cutoff = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)).isoformat()
        deleted = 0
        with _connect() as conn:
            for tbl in ("conversations", "sentinel_events", "activity_log", "announcement_provenance"):
                cur = conn.execute(f"DELETE FROM {tbl} WHERE timestamp < ?", (cutoff,))
                deleted += cur.rowcount or 0
        if deleted:
            try:
                with sqlite3.connect(str(DB_PATH), isolation_level=None,
                                     factory=ClosingConnection) as vac:
                    vac.execute("VACUUM")
            except Exception:
                pass
        return deleted
    except Exception as exc:
        _LOGGER.warning("JARVIS DB purge error: %s", exc)
        return 0


# ── Activity log (v5.4.8) ────────────────────────────────────────────────────

def save_activity(
    *,
    entity_id: str = "",
    category: str = "other",
    urgency: str = "low",
    message: str = "",
    was_spoken: bool = False,
    source: str = "observer",
) -> None:
    """Persist an activity log entry (observer event, sentinel alert, etc.)."""
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO activity_log "
                "(timestamp, entity_id, category, urgency, message, was_spoken, source) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
                    entity_id,
                    category,
                    urgency,
                    message,
                    1 if was_spoken else 0,
                    source,
                ),
            )
    except Exception as exc:
        _LOGGER.warning("JARVIS activity log write error: %s", exc)


def get_recent_activity(
    hours: int = 24,
    limit: int = 50,
) -> list[dict]:
    """Return recent activity log rows, newest first."""
    try:
        since = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)).isoformat()
        with _connect() as conn:
            rows = conn.execute(
                "SELECT * FROM activity_log WHERE timestamp > ? "
                "ORDER BY timestamp DESC LIMIT ?",
                (since, limit),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        _LOGGER.warning("JARVIS activity log read error: %s", exc)
        return []


def get_activity_count_today() -> int:
    """Count of spoken announcements today."""
    try:
        today = datetime.now(timezone.utc).replace(tzinfo=None).replace(hour=0, minute=0, second=0).isoformat()
        with _connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM activity_log WHERE timestamp > ? AND was_spoken = 1",
                (today,),
            ).fetchone()
            return row[0] if row else 0
    except Exception:
        return 0


# ── Announcement provenance (#868 Fix C) ─────────────────────────────────────

_PROV_MAX_TEXT = 4000
_PROV_MAX_CTX_LINES = 50
_PROV_SECRET_PATTERNS = (
    (re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^/\s:@]+:[^/\s@]+)@"), r"\1***@"),
    (re.compile(r"(?i)([?&]authSig=)[^&\s\"']+"), r"\1**REDACTED**"),
    (re.compile(r"(?i)([?&](?:api_key|access_token|refresh_token|token|password|secret|key)=)[^&\s\"']+"), r"\1**REDACTED**"),
    (re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1**REDACTED**"),
    (re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,})\b"), "**REDACTED**"),
)


def _redact_provenance_text(text: str) -> str:
    """Scrub embedded URL creds, authSig, Bearer tokens, and raw API keys (#868)."""
    out = str(text or "")
    for pat, repl in _PROV_SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def _coerce_prov_seq(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    try:
        return [str(x) for x in value if x is not None and str(x) != ""]
    except TypeError:
        return [str(value)]


def save_announcement_provenance(
    *,
    context: str = "",
    subsystem: str = "",
    trigger: str = "",
    context_lines=None,
    raw_text: str = "",
    final_text: str = "",
    scrubbed: bool = False,
    scrub_reasons=None,
    delivery_channel: str = "tts",
    tts_entity: str = "",
    targets=None,
    executed_actions=None,
    delivered: bool = False,
) -> None:
    """Persist structured per-announcement provenance for briefing diagnosis (#868)."""
    try:
        ctx_list = [
            _redact_provenance_text(x)[:400]
            for x in _coerce_prov_seq(context_lines)[:_PROV_MAX_CTX_LINES]
        ]
        ctx_hash = hashlib.sha256("\n".join(ctx_list).encode("utf-8", errors="ignore")).hexdigest()[:16]
        safe_raw = _redact_provenance_text(raw_text)[:_PROV_MAX_TEXT]
        safe_final = _redact_provenance_text(final_text)[:_PROV_MAX_TEXT]
        with _connect() as conn:
            conn.execute(
                "INSERT INTO announcement_provenance ("
                "timestamp, context, subsystem, trigger, context_hash, context_lines, "
                "raw_text, final_text, scrubbed, scrub_reasons, delivery_channel, "
                "tts_entity, targets, executed_actions, delivered"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
                    str(context or "")[:64],
                    str(subsystem or "")[:64],
                    str(trigger or "")[:64],
                    ctx_hash,
                    json.dumps(ctx_list, ensure_ascii=False),
                    safe_raw,
                    safe_final,
                    1 if scrubbed else 0,
                    json.dumps(_coerce_prov_seq(scrub_reasons)[:32]),
                    str(delivery_channel or "tts")[:32],
                    str(tts_entity or "")[:128],
                    json.dumps(_coerce_prov_seq(targets)[:32]),
                    json.dumps(_coerce_prov_seq(executed_actions)[:32]),
                    1 if delivered else 0,
                ),
            )
    except Exception as exc:
        _LOGGER.warning("JARVIS announcement provenance write error: %s", exc)


def get_recent_announcement_provenance(
    hours: int = 24,
    limit: int = 50,
) -> list[dict]:
    """Return recent announcement provenance rows, newest first."""
    try:
        since = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)).isoformat()
        with _connect() as conn:
            rows = conn.execute(
                "SELECT * FROM announcement_provenance WHERE timestamp > ? "
                "ORDER BY timestamp DESC LIMIT ?",
                (since, limit),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        _LOGGER.warning("JARVIS announcement provenance read error: %s", exc)
        return []
