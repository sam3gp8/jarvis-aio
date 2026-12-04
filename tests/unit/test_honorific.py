"""#597: per-person, presence-aware honorific resolution.

honorific.resolve() returns the global form of address unless a mapped resident
is home and (by default) the sole occupant, in which case their mapped honorific.
Fail-soft: anything unexpected falls back to the global value, so installs with
no mapping behave exactly as before.
"""
import pytest


@pytest.fixture
def hon(load):
    return load("honorific")


@pytest.fixture
def jc(load):
    return load("jarvis_config")


def _configure(jc, monkeypatch, *, mapping=None, require_sole=True):
    data = {"honorific_require_sole_occupant": require_sole}
    if mapping is not None:
        data["honorific_by_person"] = mapping
    monkeypatch.setattr(jc, "get", lambda k, d=None: data.get(k, d))


def _home(fake_hass, **people):
    for name, state in people.items():
        fake_hass.states.set(f"person.{name}", state)


MAP = {"person.sindy": "ma'am", "person.joseph": "sir"}


def test_no_mapping_returns_global(hon, jc, fake_hass, monkeypatch):
    _configure(jc, monkeypatch, mapping={})            # nothing configured
    _home(fake_hass, sindy="home")
    assert hon.resolve(fake_hass, base="sir") == "sir"   # byte-for-byte unchanged


def test_both_residents_home_uses_global(hon, jc, fake_hass, monkeypatch):
    _configure(jc, monkeypatch, mapping=MAP, require_sole=True)
    _home(fake_hass, sindy="home", joseph="home")
    assert hon.resolve(fake_hass, base="sir") == "sir"   # not sole → global


def test_mapped_sole_occupant_uses_mapped(hon, jc, fake_hass, monkeypatch):
    _configure(jc, monkeypatch, mapping=MAP, require_sole=True)
    _home(fake_hass, sindy="home", joseph="not_home")
    assert hon.resolve(fake_hass, base="sir") == "ma'am"


def test_nobody_home_uses_global(hon, jc, fake_hass, monkeypatch):
    _configure(jc, monkeypatch, mapping=MAP, require_sole=True)
    _home(fake_hass, sindy="not_home", joseph="away")
    assert hon.resolve(fake_hass, base="sir") == "sir"


def test_unmapped_sole_occupant_uses_global(hon, jc, fake_hass, monkeypatch):
    # a resident who is home alone but has no mapping → global fallback
    _configure(jc, monkeypatch, mapping={"person.sindy": "ma'am"}, require_sole=True)
    _home(fake_hass, joseph="home", sindy="not_home")
    assert hon.resolve(fake_hass, base="sir") == "sir"


def test_blank_global_overridden_by_mapping(hon, jc, fake_hass, monkeypatch):
    # an explicitly blank global means "no form of address" — but a mapping that
    # actually applies still wins ("unless a mapping is explicitly chosen").
    _configure(jc, monkeypatch, mapping=MAP, require_sole=True)
    _home(fake_hass, sindy="home", joseph="not_home")
    assert hon.resolve(fake_hass, base="") == "ma'am"


def test_blank_global_preserved_when_no_mapping_applies(hon, jc, fake_hass, monkeypatch):
    _configure(jc, monkeypatch, mapping=MAP, require_sole=True)
    _home(fake_hass, sindy="home", joseph="home")        # not sole
    assert hon.resolve(fake_hass, base="") == ""          # opt-out preserved


def test_relaxed_single_mapped_person_home(hon, jc, fake_hass, monkeypatch):
    # require_sole False: a single mapped resident home wins even if an unmapped
    # resident is also home; several mapped home → ambiguous → global.
    _configure(jc, monkeypatch, mapping={"person.sindy": "ma'am"}, require_sole=False)
    _home(fake_hass, sindy="home", joseph="home")
    assert hon.resolve(fake_hass, base="sir") == "ma'am"
    _configure(jc, monkeypatch, mapping=MAP, require_sole=False)
    _home(fake_hass, sindy="home", joseph="home")        # two mapped home → ambiguous
    assert hon.resolve(fake_hass, base="sir") == "sir"


def test_require_sole_string_false_is_respected(hon, jc, fake_hass, monkeypatch):
    # a hand-edited string "false" must disable sole-occupant, not read truthy
    _configure(jc, monkeypatch, mapping={"person.sindy": "ma'am"}, require_sole="false")
    _home(fake_hass, sindy="home", joseph="home")
    assert hon.resolve(fake_hass, base="sir") == "ma'am"


def test_mapping_as_json_string(hon, jc, fake_hass, monkeypatch):
    import json
    _configure(jc, monkeypatch, mapping=json.dumps(MAP), require_sole=True)
    _home(fake_hass, sindy="home", joseph="not_home")
    assert hon.resolve(fake_hass, base="sir") == "ma'am"


def test_fail_soft_without_hass(hon, jc, fake_hass, monkeypatch):
    _configure(jc, monkeypatch, mapping=MAP, require_sole=True)
    assert hon.resolve(None, base="sir") == "sir"         # no hass → global
