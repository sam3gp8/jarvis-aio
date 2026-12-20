"""M0 baseline reconciliation & engineering-truth contract tests.

Locks in the M0 invariants from ``docs/MCU_GAP_CLOSURE_ROADMAP.md`` so README,
``KERNEL_COVERAGE.md``, ``KERNEL_ADOPTION.md``, and ``docs/M0_BASELINE_REPORT.md``
cannot silently drift from the live generators or runtime switch defaults.
"""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "custom_components" / "jarvis"


def _load_script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_script_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_readme_coverage_matches_live_generator():
    kc = _load_script("kernel_coverage")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    # Compute the exact live headline and full-grid figures from kernel_coverage.
    total_cells = len(kc._PATHS) * len(kc._CONTRACTS)
    na_cells = sum(
        1
        for p in kc._PATHS.values()
        for c in kc._CONTRACTS
        if c in p.get("na", {})
    )
    applicable = total_cells - na_cells
    md = kc.render_markdown()

    m_head = re.search(r"Kernel coverage \(applicable\):\s*([0-9.]+%)", md)
    m_all = re.search(r"Across all (\d+) cells.*?:\s*[0-9.]+% weighted / ([0-9.]+%) honest", md)
    assert m_head and m_all, "Could not parse kernel_coverage.render_markdown()"
    headline_pct = m_head.group(1)
    all_cells_n = int(m_all.group(1))
    all_honest_pct = m_all.group(2)

    assert all_cells_n == total_cells
    assert headline_pct in readme, f"README.md missing live headline {headline_pct}"
    assert all_honest_pct in readme, f"README.md missing live full-grid {all_honest_pct}"
    assert f"{total_cells}-cell" in readme
    assert f"{applicable} kernel cells" in readme
    assert "68.8%" not in readme, "Stale 68.8% coverage figure still in README.md"


def test_kernel_coverage_prose_has_no_stale_84_cell_and_all_na_explained():
    kc = _load_script("kernel_coverage")
    doc = (ROOT / "KERNEL_COVERAGE.md").read_text(encoding="utf-8")
    assert "all-84" not in doc, "Stale all-84 wording remains in KERNEL_COVERAGE.md"

    # Every N/A cell must carry a non-empty justification string.
    for path_name, spec in kc._PATHS.items():
        for contract, reason in spec.get("na", {}).items():
            assert isinstance(reason, str) and len(reason.strip()) >= 10, (
                f"N/A cell {path_name}.{contract} lacks a defensible reason"
            )


def test_every_top_level_enforce_switch_documented_with_matching_default():
    report = (ROOT / "docs" / "M0_BASELINE_REPORT.md").read_text(encoding="utf-8")

    discovered: list[tuple[str, str, bool]] = []
    for py in sorted(PKG.rglob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in tree.body:
            target_name = None
            val_node = None
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                target_name = node.targets[0].id
                val_node = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                target_name = node.target.id
                val_node = node.value
            if not target_name:
                continue
            if not ("_ENFORCE" in target_name or target_name == "CONTINUITY_RESUME_ANNOUNCE"):
                continue
            if isinstance(val_node, ast.Constant) and isinstance(val_node.value, bool):
                discovered.append((target_name, py.name, val_node.value))

    assert len(discovered) >= 38, f"Expected >=38 boolean enforce switches, found {len(discovered)}"

    missing = []
    mismatched = []
    for flag, fname, default_val in discovered:
        pat = re.compile(
            rf"\|\s*`{re.escape(flag)}`\s*\|\s*`{re.escape(fname)}:\d+`\s*\|\s*`({default_val})`\s*\|"
        )
        if f"`{flag}`" not in report:
            missing.append(f"{flag} ({fname})")
        elif not pat.search(report):
            mismatched.append(f"{flag} ({fname}: expected default {default_val})")

    assert not missing, f"Switches missing from docs/M0_BASELINE_REPORT.md: {missing}"
    assert not mismatched, f"Switch defaults/locations drifted in docs/M0_BASELINE_REPORT.md: {mismatched}"


def test_m0_baseline_report_contains_required_inventories_and_ci_evidence():
    report = (ROOT / "docs" / "M0_BASELINE_REPORT.md").read_text(encoding="utf-8")
    assert "95bc37cd47648a26462fbdde72f0ad9e4b463d66" in report
    assert "https://github.com/sam3gp8/jarvis-aio/actions/runs/50618532016" in report
    assert "Inventory A — Consequential Action Paths" in report
    assert "Inventory B — Personal-Data Disclosure Paths" in report
    assert "Evidence Tier Separation" in report
