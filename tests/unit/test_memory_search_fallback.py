"""#635: pgvector memory search must fall back to the local backends.

``memory_pgvector.search()`` is fail-soft — it catches connection / embedding /
query errors and returns ``[]``. ``search_memory()`` therefore must NOT treat an
empty pgvector result as "done": it has to fall through to ChromaDB / FTS5, which
``memory.py`` still initialises when pgvector is selected. These tests use the
local FTS5 backend (no chromadb) as the fallback.
"""
import sys
import types

import pytest


@pytest.fixture
def mem(load, tmp_path, monkeypatch):
    m = load("memory")
    monkeypatch.setattr(m, "_DB_PATH", str(tmp_path / "jarvis.db"))
    monkeypatch.setattr(m, "_chromadb_available", False)   # FTS5 is the only local backend
    m._init_fts()
    return m


def _stub_pgvector(monkeypatch, search_fn):
    pg = types.ModuleType("jc.memory_pgvector")
    pg.search = search_fn
    # Inject both the sys.modules entry AND the jc package attribute — `from . import
    # memory_pgvector` binds the package attribute (the jc-package-attribute trap).
    monkeypatch.setitem(sys.modules, "jc.memory_pgvector", pg)
    monkeypatch.setattr(sys.modules["jc"], "memory_pgvector", pg, raising=False)


def test_pgvector_empty_falls_back_to_fts(mem, monkeypatch):
    mem.store_memory("the garage door was left open overnight", role="user")  # FTS has it
    monkeypatch.setattr(mem, "_pgvector_available", True)
    _stub_pgvector(monkeypatch, lambda query, k=5, hours=None: [])            # fail-soft empty
    hits = mem.search_memory("garage door", k=5)
    assert hits, "an empty pgvector result must fall through to the local FTS backend"
    assert any("garage door" in (h.get("text") or "").lower() for h in hits)


def test_pgvector_results_short_circuit(mem, monkeypatch):
    monkeypatch.setattr(mem, "_pgvector_available", True)
    sentinel = [{"text": "from pgvector", "role": "user", "timestamp": "t", "score": 0.9}]
    _stub_pgvector(monkeypatch, lambda query, k=5, hours=None: list(sentinel))
    assert mem.search_memory("anything", k=5) == sentinel                    # used as-is, no fallback


def test_pgvector_raise_falls_back_to_fts(mem, monkeypatch):
    mem.store_memory("the furnace filter needs replacing soon", role="user")
    monkeypatch.setattr(mem, "_pgvector_available", True)

    def _boom(query, k=5, hours=None):
        raise RuntimeError("pgvector connection refused")
    _stub_pgvector(monkeypatch, _boom)
    hits = mem.search_memory("furnace filter", k=5)
    assert hits and any("furnace" in (h.get("text") or "").lower() for h in hits)


# ── #636: FTS ops use the canonical kernel.persistence.connect ────────────────
# memory.py's FTS fallback opened bare sqlite3 connections and closed them by
# hand, so an error between open and close leaked the handle (and its write
# lock). The ops now go through persistence.connect — a context manager that
# commits / rolls back and closes deterministically, with the 10s busy-timeout.

def test_fts_ops_route_through_persistence_and_close(mem, monkeypatch):
    import sqlite3
    real_connect = mem.persistence.connect
    handed = []

    def track(path, **kw):
        c = real_connect(path, **kw)
        handed.append(c)
        return c

    monkeypatch.setattr(mem.persistence, "connect", track)
    assert mem.store_memory("the porch light stays on past midnight", role="user")
    assert mem.search_memory("porch light", k=5)
    assert handed                        # store + search both opened via persistence
    for c in handed:
        with pytest.raises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")        # closed on exit → operating on it raises


def test_fts_store_closes_connection_even_on_error(mem, monkeypatch):
    import sqlite3, json as _json
    real_connect = mem.persistence.connect
    handed = []

    def track(path, **kw):
        c = real_connect(path, **kw)
        handed.append(c)
        return c

    monkeypatch.setattr(mem.persistence, "connect", track)
    orig_dumps = _json.dumps

    def boom(*a, **k):
        raise RuntimeError("metadata serialization blew up mid-transaction")

    monkeypatch.setattr(_json, "dumps", boom)
    assert mem.store_memory("a memory that fails to serialize", role="user") is False
    assert handed
    for c in handed:
        with pytest.raises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")        # rolled back + closed despite the error
    # restore just json.dumps (NOT monkeypatch.undo() — the mem fixture shares
    # this monkeypatch, and undo would revert its _DB_PATH patch too)
    monkeypatch.setattr(_json, "dumps", orig_dumps)
    assert mem.store_memory("a memory that stores fine now", role="user")  # DB usable
    assert mem.search_memory("stores fine", k=5)


def test_fts_inherits_canonical_busy_timeout(mem):
    conn = mem.persistence.connect(mem._DB_PATH)
    try:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10000
    finally:
        conn.close()
