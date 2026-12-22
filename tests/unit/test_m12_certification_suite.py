"""M12 — MCU systems-certification suite guard (anti-inflation).

docs/MCU_GAP_CLOSURE_ROADMAP.md, **M12 (final gate)**. M12's Definition of Done
demands every required scenario class pass "without inflated N/A classifications",
and the owner approves the certification report. The roadmap lists **fourteen**
required scenario classes; the certification kernel wires ten of them to honest
live surfaces. The remaining four — ``privacy``, ``multimodal_handoff``,
``hazard``, ``optimization`` — have no automated closed-loop surface yet and are
demonstrated only under the owner's physical soak + failure injection (M21).

These tests pin the honest shape of the suite so a later change cannot quietly
(a) drop a required class, (b) report "certified" over a subset of the suite, or
(c) hollow-wire an open class to inflate coverage. They are the from-here half of
M12; the physical soak + owner sign-off (M21) is the other half. See
docs/M12_CERTIFICATION_READINESS.md for the per-class evidence split.
"""
import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
COMP = ROOT / "custom_components" / "jarvis"
GATE = ROOT / "scripts" / "kernel_certification_check.py"

# The fourteen scenario classes the M12 roadmap gate requires, by canonical name.
REQUIRED = {
    "conversational", "proactive", "long_horizon", "delegation", "failure",
    "security", "conflicting_priorities", "provider_failure", "cognitive_error",
    "restart", "privacy", "multimodal_handoff", "hazard", "optimization",
}
# The four with no automated closed-loop surface — proven only at the M21 soak.
OPEN = {"privacy", "multimodal_handoff", "hazard", "optimization"}


@pytest.fixture
def C(load):
    return load("kernel.certification")


def _load_gate():
    spec = importlib.util.spec_from_file_location("kernel_certification_check", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_suite_is_exactly_the_fourteen_required_classes(C):
    assert set(C.CLASSES) == REQUIRED
    assert len(C.CLASSES) == 14


def test_the_four_open_classes_are_declared_open_not_faked():
    gate = _load_gate()
    # The open classes are the gate's unobservable set; the ten wired classes are
    # its observable set; together they account for every canonical class.
    assert {c.lower() for c in gate._UNOBSERVED} == OPEN
    assert set(gate._OBSERVED) & set(gate._UNOBSERVED) == set()
    accounted = {c.lower() for c in (set(gate._OBSERVED) | set(gate._UNOBSERVED))}
    assert accounted == REQUIRED


def test_no_automated_emit_for_the_open_classes():
    # HONESTY: no owner module may emit CERT.<OPEN_CLASS> — a hollow observation
    # would fake-certify a class the physical soak has not yet proven.
    for py in COMP.glob("*.py"):
        src = py.read_text(encoding="utf-8")
        for cls in OPEN:
            assert f"CERT.{cls.upper()}" not in src, (
                f"{py.name} falsely wires the open class {cls}")


def test_automated_evidence_alone_cannot_certify(C):
    # Every live-wired class closed, yet the report is NOT certified — the four
    # open classes stay missing. This is the anti-inflation invariant of M12.
    live = REQUIRED - OPEN
    rep = C.from_map({c: True for c in live})
    assert len(rep.closed_classes) == 10
    assert rep.is_certified is False
    assert set(rep.missing_classes) == OPEN


def test_physical_soak_closing_the_remaining_four_certifies(C):
    # Documents exactly what the M21 soak must still achieve: once the four open
    # classes also close end-to-end, and only then, the suite certifies.
    rep = C.from_map({c: True for c in REQUIRED})
    assert rep.is_certified is True
    assert rep.missing_classes == ()


def test_coverage_denominator_is_the_full_suite(C):
    # Coverage is measured against all fourteen, so a subset can never read 100%.
    rep = C.from_map({c: True for c in (REQUIRED - OPEN)})
    assert abs(rep.coverage - 10 / 14) < 1e-9


def test_gate_passes_and_accounts_for_every_class():
    gate = _load_gate()
    assert gate.main(["--check"]) == 0
    checks = gate._checks()
    accounting = [c for c in checks
                  if c[0] == "every canonical class is observed or declared open"]
    assert accounting and accounting[0][1] is True
