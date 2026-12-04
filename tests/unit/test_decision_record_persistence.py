"""#636: decision_record uses the canonical kernel.persistence.connect, and a
failed schema migration is logged (Finding #3) instead of silently swallowed.

decision_record._connect() opened a bare sqlite3 connection and caught the
post-schema ALTER-TABLE migration with a bare `except: pass`. It now opens via
persistence.connect (10s busy-timeout + the shared ClosingConnection), falls
back to a bare connection if the kernel layer is unavailable (this module stays
dependency-light), and logs a migration failure with context.
"""
import logging
import sqlite3
import sys

import pytest

# An old-style schema without ref / correlation_id (and without the indexes that
# reference them), so _connect's ALTER-TABLE migration path is actually reached —
# the real _SCHEMA already includes those columns, making the migration a no-op.
_OLD_SCHEMA = """
CREATE TABLE IF NOT EXISTS decision_records (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    ts   REAL NOT NULL,
    kind TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dr_ts ON decision_records (ts);
"""


@pytest.fixture
def dr(load):
    return load("decision_record")


def _persistence_module():
    return (sys.modules.get("jc.kernel.persistence")
            or sys.modules.get("custom_components.jarvis.kernel.persistence"))


def test_connect_uses_canonical_busy_timeout(dr, tmp_path):
    # persistence.connect applies the project's 10s busy-timeout (vs sqlite's 5s
    # default on a bare connect), so the decision store backs off under contention.
    conn = dr._connect(str(tmp_path / "decisions.db"))
    try:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10000
    finally:
        conn.close()


def test_connect_migrates_old_schema(dr, tmp_path, monkeypatch):
    # An old DB missing ref / correlation_id gets them added by the migration.
    monkeypatch.setattr(dr, "_SCHEMA", _OLD_SCHEMA)
    conn = dr._connect(str(tmp_path / "old.db"))
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(decision_records)").fetchall()}
        assert {"ref", "correlation_id"} <= cols
    finally:
        conn.close()


def test_migration_failure_is_logged_not_swallowed(dr, tmp_path, caplog, monkeypatch):
    # #636 Finding #3: a migration failure must be surfaced, not hidden. Force the
    # ALTER to raise and assert a warning is logged (and _connect still returns a
    # usable connection — logging is best-effort, not fatal).
    monkeypatch.setattr(dr, "_SCHEMA", _OLD_SCHEMA)
    dr._connect(str(tmp_path / "warm.db")).close()   # warm the lazy persistence import
    pmod = _persistence_module()
    assert pmod is not None
    real_connect = pmod.connect

    class _AlterRaises:
        """Delegates to a real connection but makes every ALTER statement fail."""
        def __init__(self, real):
            object.__setattr__(self, "_real", real)
        def __getattr__(self, name):
            return getattr(self._real, name)
        def __setattr__(self, name, value):
            setattr(self._real, name, value)
        def execute(self, sql, *args, **kwargs):
            if str(sql).lstrip().upper().startswith("ALTER"):
                raise sqlite3.OperationalError("simulated migration failure")
            return self._real.execute(sql, *args, **kwargs)

    monkeypatch.setattr(pmod, "connect", lambda path, **kw: _AlterRaises(real_connect(path, **kw)))

    with caplog.at_level(logging.WARNING):
        conn = dr._connect(str(tmp_path / "fail.db"))
    try:
        assert any("migration" in r.getMessage().lower() for r in caplog.records), \
            "a failed schema migration must be logged, not swallowed"
    finally:
        conn.close()


def test_connect_falls_back_when_persistence_unavailable(dr, tmp_path, monkeypatch):
    # The module must keep logging decisions even if the kernel layer can't be
    # imported: _connect falls back to a bare sqlite3 connection instead of raising.
    dr._connect(str(tmp_path / "warm.db")).close()   # warm the lazy persistence import
    pmod = _persistence_module()
    assert pmod is not None

    def _boom(*a, **k):
        raise RuntimeError("kernel layer unavailable")
    monkeypatch.setattr(pmod, "connect", _boom)

    conn = dr._connect(str(tmp_path / "fallback.db"))   # must not raise
    try:
        assert conn.execute("SELECT 1").fetchone()[0] == 1   # a usable connection
    finally:
        conn.close()
