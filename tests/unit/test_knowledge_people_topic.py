"""#717: the "people" memory topic — shared household directory vs per-person.

`people_topic_shared` (owner toggle, default shared) decides whether the `people`
subject is classified HOUSEHOLD (everyone recalls it) or PERSONAL (each resident
keeps their own). Pins the subject classification, the write-subject resolver, and
that the privacy enforce rung discloses a shared people fact to any resident but
withholds a per-person one from a different resident.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def knowledge(load):
    return load("knowledge")


def _fact(subject, key="k", value="v"):
    return {"subject": subject, "key": key, "value": value}


# ── subject classification ───────────────────────────────────────────────────

def test_household_always_shared(knowledge, monkeypatch):
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: False)
    assert knowledge.is_shared_subject("household") is True
    assert knowledge.is_shared_subject("") is True            # blank == household-wide


def test_people_shared_follows_toggle(knowledge, monkeypatch):
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: True)
    assert knowledge.is_shared_subject("people") is True
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: False)
    assert knowledge.is_shared_subject("people") is False


def test_a_resident_subject_is_never_shared(knowledge, monkeypatch):
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: True)
    assert knowledge.is_shared_subject("alice") is False
    assert knowledge.is_shared_subject("primary") is False


# ── write-subject resolver ───────────────────────────────────────────────────

def test_people_subject_for_shared_is_people_bucket(knowledge, monkeypatch):
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: True)
    assert knowledge.people_subject_for("alice") == "people"
    assert knowledge.people_subject_for(None) == "people"


def test_people_subject_for_perperson_is_recorder(knowledge, monkeypatch):
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: False)
    assert knowledge.people_subject_for("alice") == "alice"
    assert knowledge.people_subject_for(None) == "primary"    # unknown recorder → primary


# ── privacy enforce rung respects the toggle ─────────────────────────────────

def test_shared_people_fact_disclosed_to_any_resident(knowledge, monkeypatch):
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: True)
    facts = [_fact("alice"), _fact("people", key="neighbour")]
    out = knowledge._privacy_enforce_filter(facts, "alice")
    # Both pass: alice's own fact + the shared people fact (classified household).
    assert any(f["subject"] == "people" for f in out), "shared people fact must disclose"
    assert len(out) == 2


def test_perperson_people_fact_withheld_from_other_resident(knowledge, monkeypatch):
    monkeypatch.setattr(knowledge, "people_topic_shared", lambda: False)
    facts = [_fact("alice"), _fact("people", key="neighbour")]
    out = knowledge._privacy_enforce_filter(facts, "alice")
    # With people personal, a "people"-subject fact is about someone other than
    # the requester → withheld by the cross-subject rule.
    assert all(f["subject"] != "people" for f in out), "per-person people fact must be withheld"
    assert len(out) == 1


def test_people_label_present(knowledge):
    assert knowledge._SUBJECT_LABEL.get("people")
