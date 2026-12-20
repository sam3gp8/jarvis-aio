"""Requester-scoped transcript recall (audit §5C, safe default-ON).

``search_memory`` used to return the globally-nearest memories regardless of who
stored them, so one resident's query could surface another resident's past
conversation. These tests pin the fix: a memory is recalled for a requester only
when it is the requester's own, unattributed (legacy / unidentified → shared), or
in the shared "primary" bucket — never another identified resident's. The switch
``MEMORY_REQUESTER_SCOPE_ENFORCE`` (a CATEGORY_SAFETY kill-switch) ships ON; OFF
and an empty requester both restore the prior household-wide recall.
"""
import pytest


@pytest.fixture
def mem(load, tmp_path, monkeypatch):
    m = load("memory")
    monkeypatch.setattr(m, "_DB_PATH", str(tmp_path / "jarvis.db"))
    monkeypatch.setattr(m, "_chromadb_available", False)   # FTS5 is the only local backend
    monkeypatch.setattr(m, "_pgvector_available", False)
    # Pin the shared bucket so the policy tests don't depend on identity resolution.
    monkeypatch.setattr(m, "_shared_subject", lambda: "primary")
    m._init_fts()
    return m


# ── pure policy: _visible_to ──────────────────────────────────────────────────

def test_visible_empty_requester_is_restricted(mem):
    # M3: missing/unknown requester is restricted — cannot see attributed residents' memories
    assert mem._visible_to("sam", "") is False
    assert mem._visible_to("bob", "") is False
    assert mem._visible_to("", "") is True
    assert mem._visible_to("household", "") is True


def test_visible_own_and_shared_and_legacy(mem):
    assert mem._visible_to("sam", "sam") is True          # own
    assert mem._visible_to("", "sam") is True             # legacy / unattributed
    assert mem._visible_to("household", "sam") is True    # shared household bucket


def test_visible_hides_other_identified_resident(mem):
    assert mem._visible_to("bob", "sam") is False
    assert mem._visible_to("sam", "bob") is False


def test_visible_unidentified_requester_still_hides_known(mem):
    # requester == primary only sees primary / household / legacy, never another resident
    assert mem._visible_to("sam", "primary") is False
    assert mem._visible_to("primary", "primary") is True
    assert mem._visible_to("", "primary") is True


# ── _scope_memories: filter + truncate + strip the internal owner ──────────────

def test_scope_filters_truncates_and_strips_person(mem):
    rows = [
        {"text": "a", "person": "sam"},
        {"text": "b", "person": "bob"},        # hidden from sam
        {"text": "c", "person": ""},           # legacy → visible
        {"text": "d", "person": "household"},  # shared → visible
    ]
    out = mem._scope_memories(rows, "sam", k=2)
    assert [m["text"] for m in out] == ["a", "c"]       # bob dropped, truncated to 2
    assert all("person" not in m for m in out)          # internal field stripped


def test_scope_no_requester_restricts_to_shared_and_strips_person(mem):
    rows = [
        {"text": "a", "person": "sam"},
        {"text": "b", "person": "bob"},
        {"text": "c", "person": "household"},
    ]
    out = mem._scope_memories(rows, "", k=10)
    assert [m["text"] for m in out] == ["c"]
    assert all("person" not in m for m in out)


# ── end-to-end through the real FTS5 backend ───────────────────────────────────

def _seed(mem):
    mem.store_memory("sam's dentist appointment is on tuesday", role="user", person="sam")
    mem.store_memory("bob's gym locker code is one two three four", role="user", person="bob")
    mem.store_memory("the spare key is under the mat", role="user", person="")         # legacy
    mem.store_memory("trash goes out on wednesday", role="user", person="household")   # shared


def test_recall_scoped_to_requester_hides_other_resident(mem):
    _seed(mem)
    # Sam asks a broad query; bob's private line must not surface.
    hits = mem.search_memory("code appointment key trash", k=10, requester="sam")
    texts = " ".join(h["text"] for h in hits)
    assert "dentist" in texts            # own
    assert "spare key" in texts          # legacy
    assert "trash" in texts              # shared household bucket
    assert "gym locker" not in texts     # bob's private — hidden
    assert all("person" not in h for h in hits)   # internal owner never leaks out


def test_recall_other_resident_symmetric(mem):
    _seed(mem)
    hits = mem.search_memory("code appointment key trash", k=10, requester="bob")
    texts = " ".join(h["text"] for h in hits)
    assert "gym locker" in texts         # own
    assert "dentist" not in texts        # sam's private — hidden


def test_recall_empty_requester_restricted_to_shared(mem):
    _seed(mem)
    hits = mem.search_memory("code appointment key trash", k=10, requester="")
    texts = " ".join(h["text"] for h in hits)
    assert "spare key" in texts and "trash" in texts
    assert "dentist" not in texts and "gym locker" not in texts


def test_switch_off_restores_household_wide(mem, monkeypatch):
    monkeypatch.setattr(mem, "MEMORY_REQUESTER_SCOPE_ENFORCE", False)
    _seed(mem)
    hits = mem.search_memory("code appointment key trash", k=10, requester="sam")
    texts = " ".join(h["text"] for h in hits)
    assert "gym locker" in texts         # kill-switch OFF → bob's line visible again


def test_get_conversation_context_scopes(mem):
    _seed(mem)
    block = mem.get_conversation_context("gym locker code", k=5, requester="sam")
    assert "gym locker" not in block     # bob's private not injected into sam's prompt
