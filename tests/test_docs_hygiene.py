"""Documentation and packaging metadata hygiene tests for cktir-eda."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import cktir_eda

REPO_ROOT = Path(__file__).resolve().parent.parent
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def test_version_matches_pyproject() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert cktir_eda.__version__ == pyproject["project"]["version"]


def test_readme_documents_all_registered_entry_points() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    entry_points = pyproject["project"]["entry-points"]
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    for group in ("cktir.frontends", "cktir.backends"):
        for name in entry_points.get(group, {}):
            assert f"`{name}`" in readme, f"Entry point {group}:{name!r} is missing from README.md"


def test_readme_relative_links_resolve() -> None:
    readme_path = REPO_ROOT / "README.md"
    text = readme_path.read_text(encoding="utf-8")
    stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)

    broken: list[str] = []
    for match in _MD_LINK_RE.finditer(stripped):
        raw_target = match.group(1).strip().split()[0]
        if raw_target.startswith(("http://", "https://", "mailto:")):
            continue
        path_part = raw_target.partition("#")[0]
        target = (readme_path.parent / path_part).resolve() if path_part else readme_path.resolve()
        if not target.exists():
            broken.append(raw_target)
    assert not broken, f"Broken relative links in README.md: {broken}"
