"""Tests for the governance enforcement registry (panel Governance tab backend).

The registry names every live ``*_ENFORCE`` kill-switch, reports its value, and
lets the owner persist an override that is applied to the live flag. Here the
target modules and the config store are faked, so the test is pure and never
imports the heavy consumer modules.
"""
import types

import pytest


@pytest.fixture
def enf(load, monkeypatch):
    mod = load("enforcement")
    # One fake module per target, pre-seeded with its flag at the code default.
    fakes: dict[str, types.SimpleNamespace] = {}
    for sw in mod.all_switches():
        ns = fakes.setdefault(sw.module, types.SimpleNamespace())
        setattr(ns, sw.attr, sw.default)
    monkeypatch.setattr(mod, "_resolve", lambda name: fakes.get(name))
    # In-memory config store standing in for jarvis_config.
    store: dict = {}
    monkeypatch.setattr(mod, "_cfg_get", lambda k, d=None: store.get(k, d))
    monkeypatch.setattr(mod, "_cfg_set", lambda k, v: store.__setitem__(k, v))
    return types.SimpleNamespace(mod=mod, fakes=fakes, store=store)


def test_registry_is_wellformed(enf):
    switches = enf.mod.all_switches()
    assert switches, "registry must not be empty"
    keys = [s.key for s in switches]
    assert len(keys) == len(set(keys)), "switch keys must be unique"
    for s in switches:
        assert s.category in (enf.mod.CATEGORY_SAFETY, enf.mod.CATEGORY_CAPABILITY)
        assert s.name and s.explanation and s.attr and s.module
        assert isinstance(s.default, bool)


def test_known_defaults(enf):
    by_key = {s.key: s for s in enf.mod.all_switches()}
    # Owner-opt-in capability still OFF.
    assert by_key["continuity_resume"].default is False
    assert by_key["continuity_resume"].category == enf.mod.CATEGORY_CAPABILITY
    # Capabilities owner-enabled so far (knowledge_graph 8.158.0, agency_orchestration
    # 8.159.0, surfaces_consolidation 9.128.0) now ship ON — still capabilities
    # (reversible), fail-safe to incumbent.
    for k in ("knowledge_graph", "agency_orchestration", "surfaces_consolidation"):
        assert by_key[k].default is True
        assert by_key[k].category == enf.mod.CATEGORY_CAPABILITY
    # Live safety rungs ship ON.
    for k in ("authority", "agency_budget", "loop_detect", "safety_seam",
              "hazard_situation", "intrusion_gate", "delivery_situation",
              "memory_requester_scope"):
        assert by_key[k].default is True
        assert by_key[k].category == enf.mod.CATEGORY_SAFETY


def test_current_reports_defaults_without_override(enf):
    for entry in enf.mod.current():
        assert entry["enabled"] == entry["default"]
        assert entry["overridden"] is False


def test_set_switch_persists_and_flips_live(enf):
    entry = enf.mod.set_switch("continuity_resume", True)
    assert entry is not None and entry["enabled"] is True and entry["overridden"] is True
    # Persisted to the (fake) config store…
    sw = {s.key: s for s in enf.mod.all_switches()}["continuity_resume"]
    assert enf.store[sw.config_key] is True
    # …and applied to the live (fake) module attribute immediately.
    assert getattr(enf.fakes["continuity"], "CONTINUITY_RESUME_ENFORCE") is True


def test_set_switch_can_disable_a_safety_kill_switch(enf):
    # The safety rungs are kill-switches: turning one OFF must take effect.
    entry = enf.mod.set_switch("authority", False)
    assert entry is not None and entry["enabled"] is False
    assert getattr(enf.fakes["authority_bridge"], "AUTHORITY_ENFORCE") is False


def test_set_switch_unknown_key_returns_none(enf):
    assert enf.mod.set_switch("does_not_exist", True) is None


def test_apply_overrides_applies_only_stored(enf):
    sw = {s.key: s for s in enf.mod.all_switches()}
    enf.store[sw["continuity_resume"].config_key] = True
    enf.store[sw["authority"].config_key] = False
    applied = enf.mod.apply_overrides()
    assert applied == 2
    assert getattr(enf.fakes["continuity"], "CONTINUITY_RESUME_ENFORCE") is True
    assert getattr(enf.fakes["authority_bridge"], "AUTHORITY_ENFORCE") is False
    # A switch with no stored override keeps its code default (agency_orchestration
    # now ships True, so the fake — seeded from sw.default — stays True).
    assert getattr(enf.fakes["agent"], "AGENCY_ORCHESTRATION_ENFORCE") is True


def test_live_value_falls_back_when_module_missing(enf, monkeypatch):
    monkeypatch.setattr(enf.mod, "_resolve", lambda name: None)
    for entry in enf.mod.current():
        assert entry["enabled"] == entry["default"]   # default fallback, no raise


def test_apply_overrides_is_defensive(enf, monkeypatch):
    monkeypatch.setattr(enf.mod, "_resolve", lambda name: None)
    sw = {s.key: s for s in enf.mod.all_switches()}
    enf.store[sw["continuity_resume"].config_key] = True
    # Module unresolvable → applied count 0, no raise.
    assert enf.mod.apply_overrides() == 0


# ── config_alias: a flag also read from a legacy config key (the autonomy rungs) ──

def test_autonomy_switches_registered_with_aliases(enf):
    by_key = {s.key: s for s in enf.mod.all_switches()}
    expected = {
        "graduated_autonomy": "autonomy_enforce",
        "contextual_autonomy": "contextual_autonomy_enforce",
        "autonomy_earned": "autonomy_earned_enforce",
    }
    for key, alias in expected.items():
        sw = by_key[key]
        assert sw.config_alias == alias
        assert sw.category == enf.mod.CATEGORY_CAPABILITY   # owner opt-in
        assert sw.default is False                          # ship OFF (behaviour-preserving)


def test_live_value_reflects_legacy_alias_key(enf):
    sw = {s.key: s for s in enf.mod.all_switches()}["graduated_autonomy"]
    # module attr is False (seeded default); setting ONLY the legacy key reads as ON
    enf.store[sw.config_alias] = True
    entry = {e["key"]: e for e in enf.mod.current()}[sw.key]
    assert entry["enabled"] is True            # the EFFECTIVE state, not just the module attr
    assert entry["overridden"] is True         # the legacy key counts as an override


def test_set_switch_writes_both_keys_for_alias(enf):
    sw = {s.key: s for s in enf.mod.all_switches()}["graduated_autonomy"]
    enf.mod.set_switch("graduated_autonomy", True)
    assert enf.store[sw.config_key] is True            # the registry override key
    assert enf.store[sw.config_alias] is True          # AND the legacy key — kept in sync
    assert getattr(enf.fakes["cognitive_core"], "GRADUATED_AUTONOMY_ENFORCE") is True


def test_apply_overrides_sources_from_alias(enf):
    sw = {s.key: s for s in enf.mod.all_switches()}["autonomy_earned"]
    enf.store[sw.config_alias] = True          # only the legacy key is set (no registry key)
    assert enf.mod.apply_overrides() == 1
    assert getattr(enf.fakes["cognitive_core"], "AUTONOMY_EARNED_ENFORCE") is True


def test_alias_switch_off_with_nothing_set(enf):
    # the common case: no key set → off, not overridden (no regression)
    entry = {e["key"]: e for e in enf.mod.current()}["contextual_autonomy"]
    assert entry["enabled"] is False and entry["overridden"] is False


def test_current_entry_exposes_config_alias(enf):
    # the panel's set-enforcement handler reads entry["config_alias"] to sync the
    # legacy runtime_config key, so current() must carry it.
    by_key = {e["key"]: e for e in enf.mod.current()}
    assert by_key["graduated_autonomy"]["config_alias"] == "autonomy_enforce"
    assert by_key["continuity_resume"]["config_alias"] is None   # non-alias switch


def test_space_time_switch_registered(enf):
    # Phase Q space/time is owner-gated with the same legacy-key unification.
    sw = {s.key: s for s in enf.mod.all_switches()}.get("space_time")
    assert sw is not None, "space_time governance switch must be registered"
    assert sw.config_alias == "space_time_enforce"
    assert sw.category == enf.mod.CATEGORY_CAPABILITY and sw.default is False


# ── One-click "enable all ready & fail-safe shadows" ───────────────────────────

# The two capabilities that must NEVER be bulk-enabled: the autonomy GRANT and the
# SECURITY step-up PIN tier stay a conscious per-switch decision.
_NEVER_BULK = {"graduated_autonomy", "assertion_authentication"}


def test_bulk_safe_set_is_exactly_the_fail_safe_capabilities(enf):
    keys = {s.key for s in enf.mod.bulk_safe_switches()}
    assert keys == {"continuity_resume", "presence_follow", "space_time",
                    "contextual_autonomy", "autonomy_earned"}
    # Every bulk-safe switch is an owner opt-in capability that ships OFF.
    for sw in enf.mod.bulk_safe_switches():
        assert sw.category == enf.mod.CATEGORY_CAPABILITY
        assert sw.default is False
    # The excluded two are never in the set.
    assert not (_NEVER_BULK & keys)
    # No safety kill-switch is ever bulk-safe.
    assert all(not s.bulk_safe for s in enf.mod.all_switches()
               if s.category == enf.mod.CATEGORY_SAFETY)


def test_current_exposes_bulk_safe_flag(enf):
    by_key = {e["key"]: e for e in enf.mod.current()}
    assert by_key["space_time"]["bulk_safe"] is True
    assert by_key["graduated_autonomy"]["bulk_safe"] is False
    assert by_key["assertion_authentication"]["bulk_safe"] is False
    assert by_key["authority"]["bulk_safe"] is False   # a safety rung


def test_enable_ready_shadows_flips_only_bulk_safe_offs(enf):
    out = enf.mod.enable_ready_shadows()
    assert set(out["enabled"]) == {
        "continuity_resume", "presence_follow", "space_time",
        "contextual_autonomy", "autonomy_earned"}
    assert out["already_on"] == []
    # Each was actually set live + persisted.
    by_key = {s.key: s for s in enf.mod.all_switches()}
    for key in out["enabled"]:
        sw = by_key[key]
        assert enf.store[sw.config_key] is True
        assert getattr(enf.fakes[sw.module], sw.attr) is True


def test_enable_ready_shadows_never_touches_grant_or_stepup(enf):
    enf.mod.enable_ready_shadows()
    by_key = {s.key: s for s in enf.mod.all_switches()}
    for key in _NEVER_BULK:
        sw = by_key[key]
        # Not persisted, not flipped live — left exactly as shipped (OFF).
        assert sw.config_key not in enf.store
        if sw.config_alias:
            assert sw.config_alias not in enf.store
        assert getattr(enf.fakes[sw.module], sw.attr) is False
    # And the summary names them as deliberately excluded.
    out = enf.mod.enable_ready_shadows()
    assert _NEVER_BULK <= set(out["excluded"])


def test_enable_ready_shadows_is_idempotent(enf):
    first = enf.mod.enable_ready_shadows()
    assert first["enabled"], "first run should enable the ready shadows"
    second = enf.mod.enable_ready_shadows()
    assert second["enabled"] == []                      # nothing left to flip
    assert set(second["already_on"]) == set(first["enabled"])


def test_enable_ready_shadows_skips_already_on(enf):
    # presence_follow already enforcing (the common case for a live install).
    enf.mod.set_switch("presence_follow", True)
    out = enf.mod.enable_ready_shadows()
    assert "presence_follow" in out["already_on"]
    assert "presence_follow" not in out["enabled"]
    assert "space_time" in out["enabled"]


# ── Every shipped-OFF enforce rung is reachable from the panel ─────────────────
# Four owner-opt-in rungs (working memory, identity fabric, environment, cognitive
# cycle) were built with their own enforce flag + config key but never joined the
# registry, so the Governance tab couldn't show them and their shadows had no way
# to be promoted. These tests pin them in and stop it happening again.
import re
from pathlib import Path

_PKG = Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"
_FLAG_RE = re.compile(r"^([A-Z][A-Z0-9_]*_ENFORCE)\s*(?::\s*bool\s*)?=\s*(True|False)\s*$",
                      re.MULTILINE)

_NEWLY_SURFACED = {
    # key: (module, attr, config_alias)
    "working_memory": ("output_gate", "WORKING_MEMORY_ENFORCE", "working_memory_enforce"),
    "identity_fabric": ("identity", "IDENTITY_FABRIC_ENFORCE", "identity_fabric_enforce"),
    "environment": ("energy", "ENVIRONMENT_ENFORCE", "environment_enforce"),
    # The cycle's config key lives in the core's entry config, not jarvis_config,
    # so the switch drives the module flag alone (which the consumer honours).
    "cognitive_cycle": ("cognitive_core", "COGNITIVE_CYCLE_ENFORCE", None),
}


def _module_enforce_flags():
    """Every module-level ``*_ENFORCE = True|False`` flag in the package source."""
    flags = {}
    for path in _PKG.rglob("*.py"):
        rel = path.relative_to(_PKG).with_suffix("")
        module = ".".join(rel.parts)
        for m in _FLAG_RE.finditer(path.read_text(encoding="utf-8")):
            flags[(module, m.group(1))] = m.group(2) == "True"
    return flags


def test_previously_hidden_shadows_are_registered(enf):
    by_key = {s.key: s for s in enf.mod.all_switches()}
    for key, (module, attr, alias) in _NEWLY_SURFACED.items():
        assert key in by_key, f"{key} missing from the Governance registry"
        sw = by_key[key]
        assert (sw.module, sw.attr, sw.config_alias) == (module, attr, alias)
        assert sw.default is False
        assert sw.category == enf.mod.CATEGORY_CAPABILITY
        # A per-switch decision: the one-click control never flips these.
        assert sw.bulk_safe is False


def test_previously_hidden_shadows_reach_the_panel(enf):
    entries = {e["key"]: e for e in enf.mod.current()}
    for key in _NEWLY_SURFACED:
        e = entries[key]
        assert e["category"] == "capability"   # the panel renders this category
        assert e["enabled"] is False and e["overridden"] is False


def test_previously_hidden_shadows_can_be_switched_on(enf):
    for key, (module, attr, alias) in _NEWLY_SURFACED.items():
        entry = enf.mod.set_switch(key, True)
        assert entry["enabled"] is True
        assert getattr(enf.fakes[module], attr) is True
        if alias:
            assert enf.store[alias] is True


def test_enable_ready_shadows_leaves_newly_surfaced_switches_alone(enf):
    out = enf.mod.enable_ready_shadows()
    for key, (module, attr, _alias) in _NEWLY_SURFACED.items():
        assert key not in out["enabled"]
        assert key in out["excluded"]
        assert getattr(enf.fakes[module], attr) is False


def test_alias_matches_the_key_the_consumer_reads(enf):
    for key, (module, _attr, alias) in _NEWLY_SURFACED.items():
        if alias:
            src = (_PKG / f"{module}.py").read_text(encoding="utf-8")
            assert f'"{alias}"' in src, f"{module}.py never reads {alias!r}"


def test_every_registered_attr_exists_in_its_module(enf):
    flags = _module_enforce_flags()
    for sw in enf.mod.all_switches():
        if not sw.attr.endswith("_ENFORCE"):
            src = (_PKG / f"{sw.module}.py").read_text(encoding="utf-8")
            assert re.search(rf"^{sw.attr}\s*(?::\s*bool\s*)?=", src, re.MULTILINE), sw.attr
            continue
        assert (sw.module, sw.attr) in flags, f"{sw.module}.{sw.attr} not found"
        assert flags[(sw.module, sw.attr)] is sw.default, (
            f"{sw.key}: registry default {sw.default} != code default")


def test_every_shipped_off_enforce_flag_is_in_the_registry(enf):
    """A rung that ships OFF is a shadow waiting for the owner's opt-in. If it isn't
    in the registry the Governance tab can't show it, and it can never be promoted."""
    registered = {(s.module, s.attr) for s in enf.mod.all_switches()}
    hidden = sorted(f"{m}.{a}" for (m, a), on in _module_enforce_flags().items()
                    if not on and (m, a) not in registered)
    assert hidden == [], f"shipped-OFF enforce flags missing from the panel: {hidden}"
