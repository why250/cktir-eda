# AGENTS.md — `why250/cktir-eda`

## Shared development workflow

Follow the canonical ecosystem workflow in [why250/cktir/docs/development-workflow.md](https://github.com/why250/cktir/blob/main/docs/development-workflow.md) (pin the exact `why250/cktir@<SHA>` in every Milestone plan and PR). Do not duplicate policy rules here.

* All in-repository docs, plans, code comments, commit messages, and PR descriptions must be written in English only.

* Classify every PR (`Docs`, `Patch`, `Milestone`, `Release`, or `P0 Hotfix`) before editing.

* Never use `--no-verify`, never force-push shared branches, and never consider a PR complete until all required GitHub Actions CI jobs pass green on the pushed head.

## Repository scope & hard guardrails

* **Role**: EDA format frontends and backends (`xschem`, `kicad`, `ltspice`), bidirectional import/export round trips, geometry handoff, and tool-specific validation.

* **Host compatibility**: Maintain declared compatibility with `cktir>=5.2.0` (and optional `cktir-flow>=0.9.0` for geometry handoff).

* **Electrical equivalence**: Round-trip changes must preserve net connectivity, device parameters, and subcircuit hierarchy without silent drops.

* **License**: Apache-2.0 clean repository. Do not vendor proprietary EDA files or PDK models.

* **Strategic focus**: Follow [why250/cktir/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention](https://github.com/why250/cktir/blob/main/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention). Prioritize real-world de-gauging coverage, cross-PDK migration pass rates, and clean external tool bridges without rebuilding GUI editors or forking AGPL-3.0 upstreams.

* **Code evidence**: Ground every gap, plan item, and review claim in exact `file:symbol` references.

## Contract-bearing non-code files

Changes to the following paths are never Docs-only and must run their contract and CI checks:

* `pyproject.toml` (version, host bounds, 6 backend/frontend entry points)

* `.github/workflows/**`

## Local verification commands

* **L1 (lint & unit tests)**:

  * `ruff check src tests`

  * `pytest -q`

* **L2 / L3 (host integration & plugin matrix)**:

  * `cktir plugin-check xschem examples/diff_stage.ckt.json`

  * `cktir plugin-check all examples/diff_stage.ckt.json --matrix --format json`

* **L5 (release wheel smoke)**:

  * Build wheel with `python -m pip wheel --no-deps . -w /tmp/cktir_eda_wheels`, install alongside the target `cktir` release in a clean venv, run `pip check` and `pytest -q`.
