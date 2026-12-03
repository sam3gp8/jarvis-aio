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
