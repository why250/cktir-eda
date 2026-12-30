# AGENTS.md — `why250/cktir-eda`

## Start here (active roadmap & anti-drift gate)

Read [`docs/ROADMAP.md`](docs/ROADMAP.md) first before planning or editing:

* **Tri-Repo Ultimate Mission:** Turn **pure netlist input** (LLM-generated or open-source, zero coordinate leakage) into real native EDA projects that human engineers can read, drill down, and independently verify against real PDK business specs. Follow the canonical 4-gate standard, Set A/B benchmark definitions, and Public/Commercial dual-track project selection rubric in [`docs/ACCEPTANCE_STANDARD.md`](docs/ACCEPTANCE_STANDARD.md).
* **Active near-term stage (`Phase 1`):** Netlist-only complex IP (`why250/serdes_sky130`) -> readable schematic -> truly openable, `xschem -n -s -q` CLI-extractable Xschem project via **Track 1A** (`XschemBackend` Gates `G1`–`G5`) and **Track 1B** (clean-room `.icproj.json -> ModuleGeometryPlan v2` coordinate reader).
* **Deferred (`Phase 2+`):** Automated cross-PDK `gm/Id` re-sizing and Spectre/CDL de-gauging wait until Phase 1 Gates `G1`–`G5` close.
* **Frozen upstream:** Never push new aesthetic/typesetting work into `why250/cktir-flow` (Post-M18 Maintenance Mode).
* **Two-Stage Readability Gate & Zero Silent-Fallback:** `cktir-eda` is strictly a **pure-fidelity EDA bridge**. Human-readable Xschem verification (`Gate G5` / `G-READ`) MUST consume an upstream visually approved `ModuleGeometryPlan v2` (`placements` + `wires` from `cktir-flow` `.geom.json` or `analog-canvas` `.icproj.json`), NEVER a zero-LLM `auto_sketch` fallback grid. Never re-layout or clear non-empty upstream `wires`, and fail loudly if a readability check silently falls back to `auto_sketch`.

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
