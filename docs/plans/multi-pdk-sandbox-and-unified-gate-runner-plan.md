# Multi-PDK Sandbox Xschem Bundle, Unified Gate Runner & `G2-B` Review Pack Plan

> **Classification:** `Wave 0` Plan Gate (`Docs` only; zero production code changes in this PR).
> **Pinned Baselines:** `why250/cktir@d9390a5`, `why250/cktir-flow@590b8a9`, `why250/cktir-eda@9f1a358`.
> **Coordination With Open PRs (Anti-Duplication):** Builds cleanly on top of the `PdkProfile` registry (`#101`–`#103`, `src/cktir_eda/pdk_profile.py`) and `V1` `TinyWhisper` / `g5-sg13g2-sim.yml` work (`#104`). Zero overlapping write-sets with `#101`–`#104`.
> **Governing Policies:** [`docs/ACCEPTANCE_STANDARD.md`](../ACCEPTANCE_STANDARD.md) (`G1 -> G2-A/G2-B -> G3 -> G4` strict ordering & Sandbox vs. Host/CI division of labor) and [`docs/plans/ecosystem-validation-master-plan.md`](ecosystem-validation-master-plan.md) (`V0`–`V5`).

---

## 1. Problem Statement & Code-Audited Gaps

`docs/ACCEPTANCE_STANDARD.md` now enforces a strict four-gate validation sequence (`G1 -> G2-A/G2-B -> G3 -> G4`) and a clear division of labor between the cloud sandbox and live PDK CI (`hpretl/iic-osic-tools:latest`). However, onboarding every new open-source benchmark project (`V1`–`V5`) currently hits three operational bottlenecks:

| Gap ID | Exact `file:symbol` Evidence | Current Bottleneck | Target State |
| --- | --- | --- | --- |
| **G1-BUNDLE** | `docker/Dockerfile.headless-xschem` (L39–45), `scripts/install_headless_xschem.sh`, `.github/workflows/headless-xschem-bundle.yml` | The relocatable headless Xschem 3.4.7 sandbox bundle only packages `StefanSchippers/xschem_sky130` (`sky130A/libs.tech/xschem`). Onboarding `IHP SG13G2` (`V1`/`V2`) or `GF180MCU` (`V4`) cannot execute real headless `xschem -n -s -q` extraction or real-PDK SVG rendering in the cloud sandbox without falling back to slow multi-GB `iic-osic-tools` runs. | Extend `Dockerfile.headless-xschem` with sparse-checked-out, symbol-only (`*.sym` + `xschemrc`, zero multi-GB SPICE/GDS models) trees for **`ihp-sg13g2`** (`sg13g2_pr`, `sg13g2_stdcell`) and **`gf180mcuD`** (`gf180mcu_fd_pr`), keeping the relocatable tarball compact (`<= 10 MB` compressed) and pinning every upstream SHA in `BUNDLE_VERSION`. |
| **G2-RUNNER** | `scripts/verify_serdes_native_xschem.py` (`1,121` LOC: `SerdesTaskSpec`, `_discover_tasks`, `_discover_block_geom_dir`), `scripts/verify_serdes_business_tbs.py` (`223` LOC) | Gate execution logic is hardcoded to `why250/serdes_sky130` layout conventions and CLI flags. Adding `TinyWhisper`, `SG13G2_2.4GHz_LC_VCO_FPLL`, `SAR_ADC_12bit`, or `oa-gnss-lna` risks copy-pasting per-project verification scripts that drift from `ACCEPTANCE_STANDARD.md`. | Introduce a declarative, PDK-agnostic `scripts/verify_project_gates.py --manifest <json> --gate {g1,g2,g3,g4}` consuming `PdkProfile` (`#102`/`#103`) and lightweight `scripts/project_manifests/*.json` manifests. Keep existing `verify_serdes_*.py` scripts backward-compatible (no CI breakage). |
| **G3-REVIEW** | `docs/ACCEPTANCE_STANDARD.md` §0 (`G2-B`), `scripts/verify_serdes_native_xschem.py:build_g5_svg_tcl` | `G2-B` is now a mandatory human sign-off gate before `G4`, yet reviewers must hunt through scattered SVG/PNG directories and JSON logs to inspect real-PDK renders and `Set A` blind comparisons against human reference schematics. | Auto-generate a single self-contained, offline-viewable **`g2_review_pack.html`** (plus paired side-by-side PNGs) right after `G1` passes in the sandbox: `[Human Reference (Set A)] \| [Native Xschem Real-PDK Render] \| [G1/G2 Metric Card: collisions, isolated devs, pin mismatches, SVS, wire_preserved_ratio]`, enabling 1–2 minute human `G2-B` sign-off. |

---

## 2. Parallel Wave-DAG Execution Plan

All Wave 1 tracks have **strictly disjoint write-sets** and can execute concurrently after `#102`–`#104` land (Track 1A and Track 1C have zero dependency on `#102`–`#104`; Track 1B consumes `PdkProfile` from `#102`/`#103`):

| Wave | Track / PR | Gap(s) | Disjoint Write-Set | `+LOC` Budget | Dependency |
| --- | --- | --- | --- | --- | --- |
| **Wave 0** | **PR-0 (this PR)** | Plan Gate | `docs/plans/multi-pdk-sandbox-and-unified-gate-runner-plan.md`, `docs/ROADMAP.md` | `0` code LOC | None |
| **Wave 1A** | **PR-1A — Multi-PDK Headless Xschem Bundle** | `G1-BUNDLE` | `docker/Dockerfile.headless-xschem`, `scripts/install_headless_xschem.sh`, `.github/workflows/headless-xschem-bundle.yml`, `docs/headless-xschem-bundle.md` | `<= +120` | Wave 0 |
| **Wave 1B** | **PR-1B — Unified Manifest-Driven Gate Runner** | `G2-RUNNER` | `scripts/verify_project_gates.py`, `scripts/project_manifests/sky130_serdes.json`, `scripts/project_manifests/ihp_tinywhisper.json`, `scripts/project_manifests/ihp_sg13g2_pll.json`, `tests/test_verify_project_gates.py` | `<= +450` (keep `verify_project_gates.py <= 500` LOC) | Wave 0 + `#102`/`#103` (`PdkProfile`) |
| **Wave 1C** | **PR-1C — `G2-B` Human Review Pack Generator** | `G3-REVIEW` | `src/cktir_eda/g2_review_pack.py`, `tests/test_g2_review_pack.py` | `<= +350` | Wave 0 |
| **Wave 2** | **PR-2 — Integration & Sandbox Smoke** | Join | Wire `g2_review_pack` into `scripts/verify_project_gates.py`, add `--emit-g2-pack`, update `docs/plans/ecosystem-validation-master-plan.md` SOP section | `<= +80` | Wave 1A + 1B + 1C |

---

## 3. Detailed Track Specifications & Acceptance Criteria

### Track 1A — Multi-PDK Headless Xschem Bundle (`G1-BUNDLE`)
- **Symbol Sources (Sparse Checkout, Pinned SHAs, Symbols Only):**
  - `sky130A`: existing `StefanSchippers/xschem_sky130` (`sky130_fd_pr`, `sky130_stdcells`, `xschemrc`).
  - `ihp-sg13g2`: sparse checkout of `IHP-GmbH/IHP-Open-PDK` (`ihp-sg13g2/libs.tech/xschem/sg13g2_pr`, `sg13g2_stdcell`, `xschemrc`) installed under `/opt/cktir-xschem/share/pdk/ihp-sg13g2/libs.tech/xschem/`.
  - `gf180mcuD`: sparse checkout of `StefanSchippers/xschem_gf180mcu` (or `efabless/gf180mcu_fd_pr` Xschem symbols) installed under `/opt/cktir-xschem/share/pdk/gf180mcuD/libs.tech/xschem/`.
- **Hard Guardrails:**
  - Zero SPICE model decks, `.gds`, `.lef`, or OpenROAD assets bundled; total compressed tarball `<= 10 MB`.
  - Record all pinned refs (`xschem_ref`, `xschem_sky130_ref`, `ihp_pdk_ref`, `gf180_xschem_ref`) in `/opt/cktir-xschem/BUNDLE_VERSION`.
- **Acceptance Criteria:**
  - `.github/workflows/headless-xschem-bundle.yml` builds green and runs a 3-PDK smoke (`xschem -n -s -q` + SVG export on one minimal `.sch` each for `sky130A`, `ihp-sg13g2`, `gf180mcuD`).
  - `scripts/install_headless_xschem.sh` prints verified PDK symbol directories upon unpack.

### Track 1B — Unified Manifest-Driven Gate Runner (`G2-RUNNER`)
- **Manifest Schema (`cktir-eda/project-manifest/v1`):**
  - Declares `project_id`, `repo`, `commit`, `license`, `vendoring_allowed`, `benchmark_set` (`A` | `B`), `tier` (`1` | `2` | `3`), `pdk` (resolved via `PdkProfile`), `blocks[]` (`id`, `spice_path`, `top_module`, `lib_paths`, `geom_plan_dir`, `ref_schematic_path`, `business_tb_spec`).
- **CLI Interface:**
  - `python3 scripts/verify_project_gates.py --manifest <file> --gate g1|g2|g3|g4 [--blocks ...] [--golden-mode ir|raw] [--corners tt,ss,ff] [--out-dir ...]`
  - Enforces `ACCEPTANCE_STANDARD.md` §0 strict gate ordering: refuses `--gate g4` unless a signed `G2` receipt is present (or `--pre-gate-smoke-only` is passed explicitly, stamping `Pre-Gate Bridge Smoke Only — Gate 2 BLOCKED` into the report).
- **Acceptance Criteria:**
  - `ruff check src tests scripts` and `pytest -q tests/test_verify_project_gates.py` pass with offline unit tests covering manifest validation, `G2`-before-`G4` refusal, and `--pre-gate-smoke-only` labeling.
  - Dry-run / sandbox `G1` verified on at least 2 distinct PDK manifests (`sky130_serdes` + `ihp_tinywhisper`).

### Track 1C — `G2-B` Human Review Pack Generator (`G3-REVIEW`)
- **Module (`src/cktir_eda/g2_review_pack.py`):**
  - Pure-Python stdlib HTML generator (zero external CDN links, fully offline-viewable in any browser or phone).
  - Takes a list of per-block records (`block_id`, `top_module`, `pdk`, `benchmark_set`, `native_svg_or_png`, optional `human_ref_svg_or_png`, `g1_svs_ok`, `collision_count`, `isolated_device_count`, `pin_mismatch_count`, `wire_preserved_ratio`, `geom_source`).
  - Emits `g2_review_pack.html` with a top summary banner (overall `PASS` / `BLOCKED` status, red badges for any `auto_sketch` fallback or non-zero collision/isolation), followed by side-by-side cards (`Human Reference` vs. `Native Xschem Real-PDK Render`) and a one-click checklist for maintainer `G2-B` sign-off.
- **Acceptance Criteria:**
  - `pytest -q tests/test_g2_review_pack.py` verifies deterministic HTML emission, zero external URLs/CDNs, explicit `BLOCKED` badge when `collision_count > 0` or `geom_source == "auto_sketch"`, and clean rendering for both `Set A` (paired) and `Set B` (single-pane).

---

## 4. Non-Goals & Guardrails

- Do **not** remove or break `scripts/verify_serdes_native_xschem.py` or `scripts/verify_serdes_business_tbs.py` during Wave 1; existing `g5-sky130-*.yml` workflows remain green throughout.
- Do **not** vendor non-Apache upstream netlists or full PDK simulation models into Git or the headless sandbox tarball.
- Do **not** introduce Agent-driven GUI screen recording or GIF capture as a verification gate (automated headless checks + single-page `G2-B` visual pack + brief manual GUI spot-check only).
