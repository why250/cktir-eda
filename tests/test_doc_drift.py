"""Cross-repo documentation drift & Touchstone 1 hard-gate guardrails.

Ensures retired ``cktir-flow`` contracts (``semantic-layout-plan-v3``,
``compile_with_snapshot``, ``highspy``, legacy ``P1-P7``) and silent
``pytest.importorskip("cktir_flow")`` bypasses cannot silently return.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

ACTIVE_DOCS: tuple[str, ...] = ("README.md", "docs/ROADMAP.md")

RETIRED_DOC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("semantic-layout-plan-v3", re.compile(r"semantic-layout-plan-v3", re.IGNORECASE)),
    ("compile_with_snapshot", re.compile(r"\bcompile_with_snapshot\b")),
    ("highspy", re.compile(r"\bhighspy\b", re.IGNORECASE)),
    ("P1-P7", re.compile(r"\bP1[–-]P7\b")),
    ("rnl core 0.6", re.compile(r"rnl\s+core\s+0\.6", re.IGNORECASE)),
)

HISTORICAL_QUALIFIER_RE = re.compile(
    r"\b(retir(?:ed|ement|ing)|legacy|supersed(?:ed|ing)|historical|removed|replaced|formerly|upgraded\s+from)\b",
    re.IGNORECASE,
)

RETIRED_CODE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("semantic-layout-plan-v3", re.compile(r"semantic-layout-plan-v3")),
    ("compile_with_snapshot", re.compile(r"\bcompile_with_snapshot\b")),
)

IMPORTORSKIP_FLOW_RE = re.compile(r"""pytest\.importorskip\(\s*["']cktir_flow["']""")


def test_active_docs_have_no_unguarded_retired_terms() -> None:
    violations: list[str] = []
    for rel_path in ACTIVE_DOCS:
        doc_path = REPO_ROOT / rel_path
        assert doc_path.is_file(), f"Missing active doc: {rel_path}"
        for lineno, line in enumerate(doc_path.read_text(encoding="utf-8").splitlines(), start=1):
            for label, pattern in RETIRED_DOC_PATTERNS:
                if pattern.search(line) and not HISTORICAL_QUALIFIER_RE.search(line):
                    violations.append(f"{rel_path}:{lineno} mentions retired term {label!r} without historical qualifier: {line.strip()}")
    assert not violations, "Documentation drift detected:\n" + "\n".join(violations)


def test_readme_documents_current_degauge_contract() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "cktir-degauge-hints-v1" in readme, "README.md must document the active cktir-degauge-hints-v1 contract"


def test_src_has_no_retired_flow_contracts() -> None:
    violations: list[str] = []
    for py_file in sorted((REPO_ROOT / "src").rglob("*.py")):
        rel = py_file.relative_to(REPO_ROOT)
        for lineno, line in enumerate(py_file.read_text(encoding="utf-8").splitlines(), start=1):
            for label, pattern in RETIRED_CODE_PATTERNS:
                if pattern.search(line):
                    violations.append(f"{rel}:{lineno} references retired contract {label!r}")
    assert not violations, "Retired cktir-flow contract found in src/:\n" + "\n".join(violations)


def test_tests_do_not_silently_skip_cktir_flow() -> None:
    self_path = Path(__file__).resolve()
    violations: list[str] = []
    for py_file in sorted((REPO_ROOT / "tests").rglob("*.py")):
        if py_file.resolve() == self_path:
            continue
        rel = py_file.relative_to(REPO_ROOT)
        for lineno, line in enumerate(py_file.read_text(encoding="utf-8").splitlines(), start=1):
            if IMPORTORSKIP_FLOW_RE.search(line):
                violations.append(f"{rel}:{lineno} uses pytest.importorskip('cktir_flow') which masks Touchstone 1 breakage")
    assert not violations, "Silent cktir_flow skip detected:\n" + "\n".join(violations)


def test_roadmap_and_agents_entry_gate_present() -> None:
    roadmap_path = REPO_ROOT / "docs/ROADMAP.md"
    assert roadmap_path.is_file(), "Missing single-page docs/ROADMAP.md"
    roadmap = roadmap_path.read_text(encoding="utf-8")
    for marker in ("Phase 1", "Track 1A", "Track 1B", "Deferred"):
        assert marker in roadmap, f"docs/ROADMAP.md missing required section marker {marker!r}"
    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "docs/ROADMAP.md" in agents, "AGENTS.md must point sessions to docs/ROADMAP.md"
