# `cktir-eda` Active Roadmap & Phase 1 Anti-Drift Charter

> **Single-page status truth** for humans and agents working in `why250/cktir-eda`. Canonical cross-EDA / cross-PDK sign-off policy lives in [`docs/ACCEPTANCE_STANDARD.md`](ACCEPTANCE_STANDARD.md). Canonical tri-repo policy lives in [`why250/cktir/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention`](https://github.com/why250/cktir/blob/main/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention).

- **Last updated:** `2026-12-30`
- **Baseline:** `cktir-eda` `v0.5.0+` (`main@2491777`, PRs `#49`–`#92` merged), `cktir>=5.2.0` (verified with `cktir 6.0.0` `main@dd2a860`), `cktir-flow` `v0.30.0` + M18 (`main@381e633`, **frozen Post-M18 Maintenance Mode**), `serdes_sky130` (`main@11171b5`)
- **Ultimate Tri-Repo Mission:** Turn pure netlist input (LLM-generated or open-source) into human-readable, drillable, spec-verified real EDA projects ([`docs/ACCEPTANCE_STANDARD.md#0-ultimate-validation-mission--four-mandatory-gates`](ACCEPTANCE_STANDARD.md#0-ultimate-validation-mission--four-mandatory-gates)).
- **Staged Validation Master Plan (`V0`–`V5`):** [`docs/plans/ecosystem-validation-master-plan.md`](plans/ecosystem-validation-master-plan.md).
- **Ecosystem allocation:** Primary investment pillar (`~45%` ecosystem effort) alongside `why250/cktir` (`~45%`); `why250/cktir-flow` (`<= 10%` Maintenance Mode)

---

## 1. Active Near-Term Stage (`Phase 1` -> `Phase 1.5`: True Human-Readable, Openable & CLI-Extractable Xschem Projects)

**Active Plan Gate (`Phase 1.5` — Read First):** [`docs/plans/phase1-5-human-readable-xschem-plan.md`](plans/phase1-5-human-readable-xschem-plan.md) — closes the **99% `lab_pin` stub** (`4,034 / 4,083` `N` lines across `122` sheets) and **single-MOS wrapper green-box** (`serdes_nfet` / `serdes_nfet_lvt` / `serdes_pfet`) defects discovered during manual Xschem GUI review, and runs the `ctle_5g` layout shootout (**A** `auto_sketch` vs **B** `cktir-flow --llm` vs **C** `analog-canvas` `.icproj.json`).

**Prior Electrical Baseline (`Phase 1` Wave 0–2):** [`docs/plans/phase1-xschem-usability-and-icproj-bridge-plan.md`](plans/phase1-xschem-usability-and-icproj-bridge-plan.md) — `Wave 0` (`#42`), `Wave 1A/1B/1C` (`#43`–`#45`), `Wave 2` (`#46`), headless `G5` policy update (`#47`), and `serdes_sky130` 71-file sandbox audit hardening (`#48`: `71/71` materialize + drill-down + zero `XX` violations; `68/71` full flattened SVS, remaining `3/71` tracked in [`why250/cktir#165`](https://github.com/why250/cktir/issues/165)) merged; PR `#49` verifies `12/12` native `XSCHEM V3.4.8RC` `1-WL SVS` + `3/3` `ngspice-47` OP.

**Objective:** Turn netlist-only multi-module IP (benchmark target: `why250/serdes_sky130`) into readable schematics and genuinely openable, `e`-key drillable, `xschem -n -s -q` CLI-extractable SKY130 Xschem projects.

### Dual-Channel `ModuleGeometryPlan v2` Architecture

Both automated batch layout and optional interactive polish converge onto the single `ModuleGeometryPlan v2` contract (`cktir.schematic.api`) before `XschemBackend` emits `.sch` / `.sym` / `xschemrc`:

1. **Upstream IR De-gauging & Folding (`why250/cktir`)**: Import and decompose flat/large SPICE netlists toward `<= 20` logical symbols per sheet, fold bused device/instance arrays and parallel fingers, and attach `Module.semantics` tier hints.
2. **Channel A — Default Headless Batch (`why250/cktir-flow`, frozen Post-M18)**: Compile `ModuleGeometryPlan v2` (`grid_step=10.0`) deterministically in `<20 ms` (`auto_sketch` or pinned `*.geom.json` lockfiles) for CI and multi-sheet batch generation.
3. **Channel B — Optional External Interactive/Agent Polish (`analog-canvas` -> `cktir-eda`)**: Open cleaned structural SPICE in an independent local `cascode-ai/analog-canvas` (`AGPL-3.0-only`) instance for human or Agent layout polish, save the user's `.icproj.json` circuit data file, and import placements, `D4` orientations, and wire polylines via Track 1B into the same `ModuleGeometryPlan v2` contract. Zero AGPL-3.0 code or symbol artwork is vendored.

### Three Clean-Room Readability Rules (Enforced Across Channels A & B)

1. **`<= 20` logical symbols per sheet** (achieved via upstream `cktir` hierarchy decomposition and array/finger folding before rendering).
2. **`> ~4`-pitch Tier-3 net truncation**: Power/ground rails, bulk ties, clocks, and long-span bias/control nets become outward-facing local `lab_pin.sym` stubs instead of sheet-spanning solid wires.
3. **Xschem symbol ink-bounds obstacle avoidance**: Wires route around symbol bounding boxes rather than cutting through device bodies.

### Track 1A — Close the 5 `XschemBackend` Last-Mile Usability & Native CLI Extraction Gaps

| Gate | Exact `file:symbol` Scope | Gap to Close | Acceptance Criteria |
|---|---|---|---|
| **G1** *(Code Done)* | `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch` | `gp_inst` is currently queried only `if use_folded else None`, piling non-folded hierarchical sub-instances into a vertical column at `inst_x = 120` | Unconditionally consume `geometry_plan.placements` for `mod.instances` (preserving left-to-right signal flow), with overlap-free grid fallback only when absent |
| **G2** *(Code Done)* | `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch`, `src/cktir_eda/_eda_routing.py:route_nets_orthogonal` | Upstream `geometry_plan.wires` are currently discarded; local re-routing ignores symbol bounding boxes and drops to stubs when `max_tracks=60` saturates | Translate/scale `geometry_plan.wires` (`10Z^2 -> 20` Xschem grid), avoid symbol ink-bounds, and apply Tier-3 `> ~4`-pitch stub truncation |
| **G3** *(Code Done)* | `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch` (`_emit_pin_sym`) | `_emit_pin_sym` stamps `ipin`/`opin`/`lab_pin` directly at `(px, py)` with hardcoded `0 0` (`R0`), overlapping device/subcircuit bodies | Place top-level `ipin`/`opin`/`iopin` on clean left/right schematic boundary rails and emit outward-oriented `lab_pin.sym` short leader stubs with zero symbol overlap |
| **G4** *(Verified Live: `12/12` `XSCHEM V3.4.8RC` + `3/3` `ngspice-47` OP)* | `src/cktir_eda/xschem_pdk.py`, `src/cktir_eda/xschem_project.py`, `src/cktir_eda/xschem_sym.py`, `src/cktir_eda/xschem_layout.py`, `scripts/verify_serdes_native_xschem.py` | Verified real `xschem -n -s -q` extraction (`rc=0`) + `1-WL SVS` across `12/12` `why250/serdes_sky130` blocks (`2,043` devices incl. `962`-dev `pi_v4_5g`, `264`-dev `div_ab_5g`, `210`-dev `ldo_hv18`) and `ngspice-47` `.op` convergence (`ctle_5g`, `slicer_5g`, `cp_v5`) inside `iic-osic-tools:2026.11` | Passed: fixed `.sym`/`.sch` pin-dir parity (`xschem_sym_pin_dirs`), `10`-unit half-grid pin snap in `_scale_plan_wires`, `tcleval(...)` `code_shown.sym` lib directive, `*+` multiline header continuation, and `SPICE_USERINIT_DIR` SKY130 override |
| **G5** *(Two-Tier Standard: **G5-A** CLOSED `35/35` + `div2_quad_5g`; **G5-B** Wave 1 `35/35` + Wave 2 `7/7` aligned / `6/7` unmasked archived)* | Live SKY130 `ngspice` Parity & Anti-False-Victory Gate ([standard](ACCEPTANCE_STANDARD.md), [plan](plans/g5-sky130-ngspice-parity-plan.md), [GUI report](reports/m2-live-xschem-g5-verification.md), [G5-A `175e84c`](reports/g5_sky130_ngspice_parity_175e84c.md), [G5-B `50c6a97`](reports/g5_sky130_tier_b_raw_and_business_tbs_50c6a97.md)) | **G5-A (Tier A Bridge Parity)** CLOSED on `175e84c` (PRs `#79`–`#85`): **`35/35`** across all 5 corners + **`div2_quad_5g` `tran` + `param_override` PASS**. **G5-B (Tier B Raw-Source + Business TBs)** archived on `50c6a97` (PRs `#88`–`#91`): Wave 1 `golden_mode=raw` (`align=true`) **`35/35`** + `div2_quad_5g` `tran` `1/1`; Wave 2 real business TBs **`7/7 PASS` (`31/31` metrics, aligned diagnostic)** and **`6/7 PASS` (`29/31` metrics, unmasked Tier B, honest `+32 ps` `pfd_5g` raw-vs-symbol diffusion-parasitic delta)**. Caught & fixed upstream `xschem_sky130` `cap_var_*`/`cap_mim_*` `VM=@VM m=@VM` double multiplication (`lc_vco_5g` `-665 MHz -> +0.19 MHz`). | Decide whether to run multi-corner (`ss/ff/sf/fs`) Wave 2 business TBs, make `align_sky130_mos_defaults` explicitly opt-in on `g5-sky130-sim.yml` `--golden-mode raw`, clear remaining `28` isolated devices inside `pi_v4_5g` subcircuits, spot-check GUI `Netlist -> Simulate`, and obtain final maintainer sign-off |

### Track 1B — Clean-Room `analog-canvas` `.icproj.json -> ModuleGeometryPlan v2` Coordinate Reader

- Add a lightweight Apache-2.0 clean-room adapter reading user-authored `.icproj.json` instance placements, `D4` orientations, and wire polylines into `ModuleGeometryPlan v2` for one-command `XschemBackend` materialization.
- **Boundary rule:** Never track or reverse-engineer `analog-canvas` runtime internals or vendor AGPL-3.0 assets; keep `flow-rnl` (`RNL 0.4`) and `flow-canvas` as general-purpose open geometry exporters (legacy `rnl core 0.6` compatibility is retired).

---

## 2. Deferred Long-Term Stage (`Phase 2+`) & Permanent Non-Goals

- **Deferred (`Phase 2+`, blocked until Phase 1 Gates G1–G5 pass):**
  - Automated electrical-preserving cross-PDK `gm/Id` re-sizing (`SKY130` <-> `IHP SG13G2` <-> `GF180MCU`).
  - Spectre (`.scs`) / CDL / commercial EDA de-gauging frontends and backends.
- **Permanent Non-Goals:**
  - Rebuilding an interactive GUI schematic editor (delegate to `xschem` and external `analog-canvas`).
  - Forking AGPL-3.0 `analog-canvas` or bundling Node.js runtimes.
  - Opening `cktir-flow` `M19+` aesthetic/typesetting milestones (enforced by CI freeze guard in `why250/cktir-flow/tests/test_packaging_hygiene.py`).
  - Rebuilding a physical layout engine (export constraints to ALIGN / KLayout / Netgen).
