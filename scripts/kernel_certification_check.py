#!/usr/bin/env python3
"""Phase AE certification gate — the observable scenario classes stay wired.

Phase AE / M12 (MCU Certification) is the systems-certification bar: *"does the
complete JARVIS behave as one?"*, expressed as a suite of **fourteen scenario
classes** each meant to run closed-loop and journal-reconstructable. Ten are
observed from their own live surfaces and fold into one shared ledger. The other
four (``privacy``, ``multimodal_handoff``, ``hazard``, ``optimization``) are
required by the M12 gate but have no automated closed-loop surface yet — they are
demonstrated only under the owner's physical soak + failure injection (M21), so
they stay honestly UNWIRED here and the dashboard cannot certify without them.

This gate is the *enforce* rung's teeth — a CI check that forbids a silent
**un-wiring** of the certification suite. It fails the build if the certification
primitive is removed, if any observable class loses its live observer, or if the
dashboard accessor disappears — so the "behaves as one" evidence can never quietly
rot while the rest of CI stays green. It also keeps the suite HONEST: any class
listed as unobservable must stay unwired, so a hollow observation cannot be
slipped in to fake certification.

Invariants (all must hold):
  1. ``kernel/certification.py`` defines the record + tally: the ``CLASSES``,
     ``CertificationReport``, ``CertificationLedger``, and ``result``/``report``/
     ``from_map``.
  2. Each of the ten observable classes has its live observer wired — the owning
     module emits ``CERT.<CLASS>`` into the shared ledger.
  3. ``cognitive_core`` owns the shared seam: ``certification_observe`` +
     ``certification_report`` defined, and ``status()`` surfaces the dashboard.
  4. ``kernel_adoption`` declares ``certification`` at stage ``enforce``.
  5. HONESTY: any class still listed as not-yet-observable has NO emit call in any
     owner module — tracked as open work, never faked. The four M12-required
     classes (privacy, multimodal_handoff, hazard, optimization) sit here until a
     real live surface + physical soak (M21) earns each one.
  6. ACCOUNTING: every class in ``kernel.certification.CLASSES`` is either wired
     (observable) or declared open (unobservable) — none silently escapes the
     suite, so ``is_certified`` can never cover an unaccounted class.

Pure stdlib; no Home Assistant import. Run ``--check`` in CI; a bare run prints
each invariant's status.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
_COMP = ROOT / "custom_components" / "jarvis"
_CERT = _COMP / "kernel" / "certification.py"
_CORE = _COMP / "cognitive_core.py"
_ADOPTION = ROOT / "scripts" / "kernel_adoption.py"

# Each observable scenario class → the module whose live surface observes it.
_OBSERVED = {
    "PROACTIVE": "cognitive_core.py",
    "CONVERSATIONAL": "agent.py",
    "DELEGATION": "agent.py",
    "PROVIDER_FAILURE": "agent.py",
    "FAILURE": "actuation.py",
    "RESTART": "continuity.py",
    "LONG_HORIZON": "continuity.py",
    "SECURITY": "identity.py",
    # conflicting_priorities (convenience vs. safety): cognitive_core's
    # discretionary-autonomy path withholds a convenience action while a safety
    # situation outranks it on the priority ladder.
    "CONFLICTING_PRIORITIES": "cognitive_core.py",
    # cognitive_error (bad belief → observation → correction): a live intrusion
    # belief is corrected to BENIGN by a false-alarm dismissal.
    "COGNITIVE_ERROR": "intrusion.py",
}
# The four M12-required classes with no automated closed-loop surface yet. They
# are REQUIRED for certification (carried in kernel.certification.CLASSES, so the
# dashboard can never read "certified" without them) but must stay HONESTLY
# unwired — demonstrated only under the owner's physical soak + failure injection
# (M21), never with a hollow emit. The honesty invariant below fails the build if
# any of them gains a CERT.<CLASS> marker before a real live surface earns it.
_UNOBSERVED: tuple[str, ...] = (
    "PRIVACY", "MULTIMODAL_HANDOFF", "HAZARD", "OPTIMIZATION",
)

_OWNER_FILES = (
    "cognitive_core.py", "agent.py", "actuation.py", "continuity.py",
    "identity.py", "intrusion.py",
)


def _read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8")


def _checks() -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []

    # 1. the certification primitive
    try:
        ctext = _read(_CERT)
    except Exception as exc:
        return [("certification module present", False,
                 f"cannot read {_CERT.name}: {exc}")]
    for sym in ("CLASSES", "class CertificationReport", "class CertificationLedger",
                "def result(", "def report(", "def from_map("):
        out.append((f"certification defines {sym}", sym in ctext, ""))

    # 2. each observable class has its live observer wired
    owner_src: dict[str, str] = {}
    for fname in _OWNER_FILES:
        try:
            owner_src[fname] = _read(_COMP / fname)
        except Exception as exc:
            out.append((f"owner {fname} readable", False, str(exc)))
            owner_src[fname] = ""
    for cls, fname in _OBSERVED.items():
        marker = f"CERT.{cls}"
        out.append((f"{cls.lower()} observed in {fname}",
                    marker in owner_src.get(fname, ""), marker))

    # 3. cognitive_core owns the shared seam + dashboard
    core = owner_src.get("cognitive_core.py", "")
    out.append(("core defines certification_observe",
                "def certification_observe(" in core, ""))
    out.append(("core defines certification_report",
                "def certification_report(" in core, ""))
    out.append(("status() surfaces the dashboard",
                '"certification": certification_report(' in core, ""))

    # 4. the declared adoption stage
    try:
        spec = importlib.util.spec_from_file_location("_ka_cert_check", _ADOPTION)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)   # type: ignore[union-attr]
        stage = mod._DECLARED.get("certification", {}).get("stage")
        out.append(("certification declared enforce", stage == "enforce",
                    f"stage={stage}"))
    except Exception as exc:
        out.append(("certification declared enforce", False, f"read failed: {exc}"))

    # 5. HONESTY: every not-yet-observable class must NOT be emitted anywhere
    for cls in _UNOBSERVED:
        marker = f"CERT.{cls}"
        emitted_in = [f for f, src in owner_src.items() if marker in src]
        out.append((f"{cls.lower()} stays unobserved (honest)",
                    not emitted_in,
                    (f"falsely wired in {', '.join(emitted_in)}" if emitted_in
                     else "no emit — tracked as open work")))

    # 6. ACCOUNTING: every canonical class is either wired (_OBSERVED) or declared
    #    open (_UNOBSERVED) — no required class silently falls outside the suite.
    #    A class added to kernel.certification.CLASSES must be classified here, so
    #    the dashboard can never certify over an unaccounted class.
    try:
        cspec = importlib.util.spec_from_file_location("_cert_classes_check", _CERT)
        cmod = importlib.util.module_from_spec(cspec)
        # register before exec: the module's dataclasses resolve string annotations
        # (from __future__ import annotations) via sys.modules[cls.__module__].
        sys.modules[cspec.name] = cmod
        try:
            cspec.loader.exec_module(cmod)   # type: ignore[union-attr]
            canonical = {c.upper() for c in cmod.CLASSES}
        finally:
            sys.modules.pop(cspec.name, None)
        declared = set(_OBSERVED) | set(_UNOBSERVED)
        unaccounted = sorted(canonical - declared)
        out.append(("every canonical class is observed or declared open",
                    not unaccounted,
                    (f"unaccounted: {', '.join(c.lower() for c in unaccounted)}"
                     if unaccounted else f"{len(canonical)} classes accounted")))
    except Exception as exc:
        out.append(("every canonical class is observed or declared open", False,
                    f"read failed: {exc}"))

    return out


def main(argv: list[str]) -> int:
    checks = _checks()
    failed = [c for c in checks if not c[1]]
    if "--check" not in argv:
        for name, ok, detail in checks:
            print(f"  {'ok ' if ok else 'XX '}{name}"
                  + (f" — {detail}" if detail else ""))
        print(f"\n{len(checks)} invariants, {len(failed)} failing")
    if "--check" in argv:
        if failed:
            print("CERTIFICATION REGRESSION — the MCU certification suite is no "
                  "longer honestly wired:", file=sys.stderr)
            for name, _ok, detail in failed:
                print(f"  - {name}" + (f" ({detail})" if detail else ""),
                      file=sys.stderr)
            print("\nEach observable scenario class must keep its live observer "
                  "(emitting CERT.<CLASS> into the shared ledger via "
                  "cognitive_core.certification_observe), the dashboard must stay "
                  "surfaced in status(), the not-yet-observable classes must stay "
                  "unwired, and every canonical class must stay accounted for "
                  "(Phase AE / M12 enforce). Re-wire it, or update this gate "
                  "deliberately when a class gains or loses an honest surface.",
                  file=sys.stderr)
            return 1
        print(f"certification gate OK — {len(_OBSERVED)} observable scenario classes "
              f"wired, {len(_UNOBSERVED)} tracked as open work "
              f"({len(checks)} invariants, Phase AE enforce)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
