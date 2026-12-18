# GitHub Pages Interactive EDA Showcase Plan (`v0.4.0 -> v0.5.0`)

> **Baseline:** `why250/cktir-eda@f54d428` (`v0.4.0`, `12` Python files in `src/cktir_eda/`, `2,643` total lines, largest module `src/cktir_eda/backend_xschem.py` at `382` lines; `7` test files in `tests/`, `968` total lines; `69 passed` in `pytest -q`; `ruff check src tests` clean; `0` runtime dependencies beyond `cktir>=5.2.0`; GitHub Pages disabled).
> **Workflow Revision:** `why250/cktir@b5a87e6` (`docs/development-workflow.md`).
> **Objective:** Host a live, CI-built interactive GitHub Pages showcase at `https://why250.github.io/cktir-eda/` featuring the `12/12` `why250/serdes_sky130` Xschem project gallery, downloadable deterministic `.zip` bundles, and the `4x4` cross-EDA migration matrix with `ngspice` DC/AC Bode parity — restoring the broken showcase link while keeping `cktir-eda` 100% Apache-2.0 clean with zero vendored benchmarks or generated artifacts in Git.
> **Related Docs:** [`why250/cktir:docs/development-workflow.md`](https://github.com/why250/cktir/blob/b5a87e6649043083152bee482166e5c6c4855eaf/docs/development-workflow.md) · [`AGENTS.md`](../AGENTS.md) · [`README.md`](../README.md).

## 1. Code-Audited Gaps

| ID | Gap Area | Current Code Evidence (`file:symbol`) | Target Production Standard |
|---|---|---|---|
| **G1** | Broken showcase URL & misplaced EDA demo ownership | `why250/cktir@b5a87e6:examples/cross_eda_migration_showcase/README.md` (`L5`) links to `https://why250.github.io/cktir-flow/serdes_xschem_12x12.html`, which returns HTTP `404` because `why250/cktir-flow:.github/workflows/pages.yml` builds only `scripts/build_pages_showcase.py --manifest golden-corpus/manifest.json --out-dir _site` (Golden vs Flow layout showcase), leaving `demo/serdes_xschem_12x12.html` and `demo/cross_eda_migration.html` unpublished. | Own and publish the live EDA showcase directly under `why250/cktir-eda` at `https://why250.github.io/cktir-eda/`, update `why250/cktir` README links, and archive/remove stale unpublished EDA HTML pages in `why250/cktir-flow`. |
| **G2** | No reproducible Pages site builder in `cktir-eda` | `why250/cktir-eda@f54d428` has no `scripts/` directory and no generator bridging `src/cktir_eda/backend_xschem.py:XschemBackend.materialize`, `src/cktir_eda/xschem_extract.py:verify_xschem_extraction`, and `why250/cktir:examples/cross_eda_migration_showcase/run_showcase.py` into an interactive web bundle. | Add `scripts/build_pages_showcase.py` (`<= 600` LOC, zero new runtime deps) emitting `_site/index.html`, `_site/manifest.json`, `_site/assets/*.svg`, and deterministic `_site/bundles/*.zip` archives, with offline single-slice fallback when `--serdes-repo` is omitted. |
| **G3** | No GitHub Pages workflow or contract test | `why250/cktir-eda@f54d428:.github/workflows/` contains only `ci.yml` and `publish.yml`; GitHub Pages is disabled (`has_pages: false`) and no test guards Pages HTML/manifest/zip generation. | Add `.github/workflows/pages.yml` (shallow-cloning `why250/cktir`, `why250/serdes_sky130`, and optional `why250/cktir-flow` at build time, installing `ngspice`, deploying `_site`) and `tests/test_pages_showcase.py` verifying offline build determinism, manifest schema, zip contents, and HTML integrity. |

## 2. Architecture & Page Design (`https://why250.github.io/cktir-eda/`)

The showcase uses a single-page multi-tab layout (`_site/index.html`) backed by structured static assets (`_site/manifest.json`, `_site/assets/`, `_site/bundles/`) so all links are relative and self-contained:

1. **Live KPI Header**: Auto-populated from `_site/manifest.json` — `cktir-eda` version & commit SHA, build UTC timestamp, `serdes_sky130` SVS score (`12/12`), `4x4` matrix score (`16/16`), and `ngspice` parity (`max |ΔV_DC| = 0.000 mV`, `max |ΔGain| = 0.000 dB`).
2. **Tab 1 — SKY130 SerDes 5G (`12/12`) Xschem Gallery**:
   - Runs `XschemBackend().materialize()` + `verify_xschem_extraction()` across all 12 real blocks in `why250/serdes_sky130` (`122` modules, `2,043` flattened devices, `122` `.sch`, `114` `.sym`, `12` `xschemrc`).
   - Interactive block selector with module/device/file counts, primitive stub badges (`cktir_mutual.sym`, `cktir_vswitch.sym`), and `1-WL SVS` status.
   - Schematic SVG preview (rendered via optional `cktir-flow` in `--render-mode auto`, avoiding missing `$PDK_ROOT` symbols on GitHub runners) alongside a hierarchy/source viewer (`<top>.sch`, `<sub.sym>`, `xschemrc`) and direct `.zip` downloads (per-block + combined `serdes_sky130_xschem_12x12.zip`).
3. **Tab 2 — 4×4 Cross-EDA Migration & `ngspice` Parity**:
   - Runs the `SERDES_TCOIL_CTLE_TOP` 4-hop loop (`Xschem -> KiCad -> LTspice -> SPICE`) and full `4x4` bidirectional matrix (`16/16`), embedding the freshly generated `serdes_migration_bode_parity.svg` (`10 MHz–20 GHz` differential AC Bode + DC OP table).
4. **Tab 3 — Quickstart & PDK Reference**:
   - Copyable `pip install "cktir[eda]"`, `cktir import-project`, and `cktir materialize` commands plus supported PDK symbol coverage (`sky130`, `gf180mcu`, `ihp_sg13g2`).

## 3. Execution Matrix (Dependencies, Risk & Budget)

| Slice / PR | Repo | Path | Fixes | Depends On | Parallelizable With | Est. LOC | Risk | CI Impact |
|---|---|---|---|---|---|---:|---|---|
| **P1** (this draft PR, plan commit) | `why250/cktir-eda` | Milestone (plan) | G1–G3 design | None | — | `+120` (docs) | None | `0s` |
| **P2** (impl commit on this PR) | `why250/cktir-eda` | Milestone | G2, G3 | Maintainer approval of P1 | — | `+480` (`scripts/`, `workflows/`, `tests/`, `README.md`) | Low | `ci.yml` `+1–2s`; `pages.yml` `~45–60s` on `main` push / release |
| **P3** (follow-up PR) | `why250/cktir` | Docs | G1 | P2 merged & Pages live | P4 | `~5` (`examples/cross_eda_migration_showcase/README.md`) | Very Low | `0s` |
| **P4** (optional follow-up PR) | `why250/cktir-flow` | Docs | G1 | P2 merged & Pages live | P3 | `-` (remove/archive stale `demo/serdes_xschem_12x12.html` & `demo/cross_eda_migration.html`) | Very Low | `0s` |

## 4. Explicit Interface, Schema & Workflow Contracts

### 4.1 `scripts/build_pages_showcase.py` CLI & Function Contracts
- **CLI flags**:
  - `--cktir-repo <Path>` (optional; used to locate `examples/cross_eda_migration_showcase/` fixtures and runner; falls back to installed `cktir` + minimal synthetic fixture if absent)
  - `--serdes-repo <Path>` (optional; when provided, materializes all 12 `why250/serdes_sky130` tasks; when omitted, materializes the bundled `serdes_tcoil_ctle_slice.ckt.json` offline)
  - `--out-dir <Path>` (required; ephemeral output directory such as `_site`, never committed to Git)
  - `--render-mode {auto,flow,none}` (default `auto`: render SVG previews if `cktir_flow` is importable, else degrade cleanly to file-tree + source preview)
  - `--skip-ngspice` (optional boolean flag for offline unit tests where `ngspice` is not installed)
- **Key Python functions** (importable by `tests/test_pages_showcase.py`):
  - `build_showcase(*, out_dir: Path, cktir_repo: Path | None = None, serdes_repo: Path | None = None, render_mode: str = "auto", skip_ngspice: bool = False) -> dict[str, Any]`
  - `render_index_html(manifest: dict[str, Any]) -> str`
- **`_site/manifest.json` schema**:
  - `version: str`, `git_sha: str`, `built_at_utc: str`, `mode: "full" | "offline"`
  - `summary: {serdes_passed: int, serdes_total: int, total_modules: int, total_devices: int, matrix_passed: int, matrix_total: int, bode_max_delta_db: float | None, dc_max_delta_mv: float | None}`
  - `serdes_tasks: list[{task_id, module, module_count, device_count, net_count, port_count, sch_count, sym_count, primitive_stubs, svs_equivalent, bundle_zip, preview_svg, sample_files}]`
  - `migration_hops: list[{hop, target_eda, svs_equivalent, svs_summary, l2_summary}]`
  - `matrix_4x4: list[list[{source, target, passed, summary}]]`

### 4.2 `.github/workflows/pages.yml` Contract
- Triggers: `push` to `main` touching `scripts/build_pages_showcase.py`, `src/cktir_eda/**`, `pyproject.toml`, or `.github/workflows/pages.yml`; `release: [published]`; `workflow_dispatch`.
- Build steps: shallow-checkout `why250/cktir`, `why250/serdes_sky130`, and `why250/cktir-flow`; install `ngspice` via `apt-get`; install `cktir-host`, `cktir-eda` (`--no-deps`), and `cktir-flow` (`--no-deps`); run `scripts/build_pages_showcase.py --out-dir _site`; upload via `actions/upload-pages-artifact@v3` and deploy via `actions/deploy-pages@v4`.
- Repository prerequisite (maintainer one-time action): enable **Settings -> Pages -> Source: GitHub Actions** on `why250/cktir-eda` and update `Homepage` URL if desired.

### 4.3 `tests/test_pages_showcase.py` Contract
- Runs completely offline (`--skip-ngspice`, `--render-mode none`) inside standard `ci.yml` (`Python 3.11 / 3.12 / 3.13`).
- Verifies `_site/index.html`, `_site/manifest.json`, and `_site/bundles/*.zip` exist, zip files contain valid `<top>.sch` + `xschemrc` with deterministic timestamps, `manifest["summary"]["matrix_passed"] == 16`, and HTML contains no unescaped template placeholders or broken relative asset links.

## 5. Non-Goals & Compatibility Guardrails

- **Zero core runtime changes**: `src/cktir_eda/` behavior, `pyproject.toml` runtime dependencies (`cktir>=5.2.0`), and all 6 registered `cktir.frontends` / `cktir.backends` entry points remain unchanged.
- **Apache-2.0 clean Git history**: No `serdes_sky130` netlists, PDK files, rendered SVGs, `.zip` bundles, or built `_site/` HTML files are ever committed to `why250/cktir-eda`.
- **Module size budget**: Every new Python module remains `<= 600` LOC (split HTML template helpers into `scripts/_pages_html.py` if needed).
- **CI hygiene**: `ruff check src tests scripts` and `pytest -q` remain 100% green across Python 3.11–3.13.

## 6. Risks & Mitigations

| Risk | Failure Mode | Mitigation |
|---|---|---|
| Missing SKY130 PDK on GitHub runner | Headless `xschem --svg` renders missing-symbol boxes when `$PDK_ROOT` is absent | Use `--render-mode auto` (`cktir-flow` SVG preview, zero `$PDK_ROOT` requirement) while packaging full `xschemrc` + `sky130_fd_pr/*.sym` in downloadable `.zip` bundles for local Xschem use |
| Upstream `serdes_sky130` or `cktir` drift | `pages.yml` build fails after an upstream change | Isolate `pages.yml` from `ci.yml` so PR merges are never blocked; emit structured `manifest.json` diagnostics and support pinning ref inputs via `workflow_dispatch` |
| GitHub Pages environment not enabled | `deploy-pages@v4` fails on first merge to `main` | Document the one-time **Settings -> Pages -> GitHub Actions** toggle clearly in the PR sign-off checklist and verify on first `workflow_dispatch` |

## 7. Verification Commands & Quantitative Definition of Done

```bash
# L1: Lint & unit tests (including new offline Pages contract test)
ruff check src tests scripts
pytest -q

# L2: Offline Pages build smoke check
python3 scripts/build_pages_showcase.py \
  --cktir-repo ../cktir \
  --out-dir /tmp/cktir_eda_site_offline \
  --skip-ngspice

# L3: Full 12/12 serdes_sky130 + ngspice Pages build verification
python3 scripts/build_pages_showcase.py \
  --cktir-repo ../cktir \
  --serdes-repo ../serdes_sky130 \
  --out-dir /tmp/cktir_eda_site_full \
  --render-mode auto
```

### Acceptance Dashboard

| Metric | Baseline (`f54d428`) | Target (Post-P2) |
|---|---|---|
| `ruff check src tests scripts` | `0` errors (`src tests`) | `0` errors (`src tests scripts`) |
| `pytest -q` | `69 passed` | `>= 72 passed` (`0` failures) |
| `src/cktir_eda/` LOC | `2,643` (`<= 382`/module) | `2,643` (`+0` core LOC) |
| `serdes_sky130` Pages Gallery SVS | `N/A` (404 on `cktir-flow`) | `12/12 PASS` (`2,043` devices, `122` `.sch`, `114` `.sym`) |
| `4x4` Migration Matrix & `ngspice` Parity | `N/A` on Pages | `16/16 PASS`, `max |ΔV_DC| = 0.000 mV`, `max |ΔGain| = 0.000 dB` |
| Live URL (`https://why250.github.io/cktir-eda/`) | HTTP `404` | HTTP `200` with working `.zip` downloads |
