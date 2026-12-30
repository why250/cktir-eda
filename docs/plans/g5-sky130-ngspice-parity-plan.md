# Gate G5 Plan: Live SKY130 `ngspice` Simulation Parity Sign-Off

**Status**: **G5-A CLOSED (`35/35` across all 5 corners + `div2_quad_5g` `tran` + `param_override` PASS on `175e84c`, archived in PR #85)**; **G5-B (`--golden-source raw`) queued as final end-to-end acceptance gate**  
**Scope**: Close the final unverified link in the SKY130 end-to-end flow:  
`Raw SKY130 SPICE -> CktIR -> cktir-flow (.geom.json) -> cktir-eda (Native Xschem Project) -> ngspice Simulation Parity`

---

## 1. Two-Tier Gate Architecture (`G5-A` vs. `G5-B`)

To balance fast fault isolation with airtight end-to-end proof, simulation sign-off follows the **universal two-tier acceptance standard** defined canonically in [`docs/ACCEPTANCE_STANDARD.md`](../ACCEPTANCE_STANDARD.md) (applicable across all EDA backends, PDKs, and circuit projects), instantiated here for SKY130 as **G5-A** and **G5-B**:

| Gate | Golden Reference Source | Proven Boundary | Role & Acceptance Policy |
| --- | --- | --- | --- |
| **G5-A — Bridge Parity** *(CLOSED on `175e84c`, `--golden-source ir`)* | `cktir`-exported reference SPICE (un-schematized IR netlist) | `cktir-flow` + `cktir-eda` + native `Xschem` export & extraction | **Primary regression gate**: proves schematic materialization, symbol mapping, `.param` hoisting, and `xschem -n -s` extraction introduce zero electrical drift. Keeps failures cleanly isolated to the EDA/schematic bridge. |
| **G5-B — End-to-End Raw-Netlist Parity** *(Planned Final Sign-Off, `--golden-source raw`)* | Unmodified upstream `serdes_sky130` `.spice` files (+ original `.include` dependencies) | **Full end-to-end pipeline** (`cktir.import_spice` + `inline_single_device_wrappers` + layout + `Xschem`) | **Ultimate end-to-end acceptance gate**: eliminates the common-mode blind spot where an upstream `import_spice` or wrapper-inlining bug affects both IR Golden and Xschem Extracted identically. Reports native unmodified deltas transparently without silently masking PDK symbol defaults. |

---

## 2. Current Baseline & Remaining Gap

### Completed: G5-A Live SKY130 `ngspice-47` Sign-Off (`main@175e84c`, PR #85)
- **Archived Report**: [`docs/reports/g5_sky130_ngspice_parity_175e84c.md`](../reports/g5_sky130_ngspice_parity_175e84c.md) (`g5_sky130_ngspice_parity_175e84c.json`, `g5_sky130_div2_quad_tran_175e84c.json`).
- **5-Corner Matrix (`tt / ss / ff / fs / sf`)**: **`35/35 PASS`** (`0.000%` / `0 dB` / `<= 1e-8°` across all 7 blocks, `535` devices, `collision_count = 0`, `xschem_rc = 0`, `SVS = True`).
- **2-Level Differential Transient + Subckt Param Override (`div2_quad_5g` / `vco5g_oct_div2_quad`)**: **PASS** (`max_dFreq = 0.000%`, `dIQ <= 0.015°`).

### Remaining Gap for Final End-to-End Sign-Off (G5-B)
- Add `--golden-source {ir,raw}` to `scripts/verify_serdes_native_xschem.py` (and `.github/workflows/g5-sky130-sim.yml`) so `raw` mode compares unmodified upstream `serdes_sky130` `.spice` directly against Xschem-extracted netlists.

---

## 3. Principles & Verification Division of Labor

See [`docs/ACCEPTANCE_STANDARD.md`](../ACCEPTANCE_STANDARD.md) for the full repo-wide policy:
- **Paired Golden vs. Extracted Parity Only**: Never declare simulation sign-off based on `returncode == 0` alone.
- **Sandbox-First Boundary**: Lock down real-repo Python/geometry audits, real headless `Xschem 3.4.7` (open, drill-down, SVG, `xschem -n -s` netlist extraction, `1-WL SVS`), and non-PDK/passive `ngspice` parity in the sandbox; reserve local host or `g5-sky130-sim.yml` (`hpretl/iic-osic-tools:latest`) strictly for full `sky130A` multi-corner active-device simulation.
- **Zero Bloat on Default PR CI**: Keep default PR CI fast and run full SKY130 `ngspice` model-library parity on demand (`workflow_dispatch`).

---

## 4. Staged PR Execution Plan (DAG)

```text
[Plan PR #68: docs/plans/g5-sky130-ngspice-parity-plan.md]               (Merged)
        │
        ▼
[Stage 1 / PR #70: Paired DC .op Parity Engine + Lockfile Hook]          (Merged)
        │
        ▼
[Stage 2 / PR #72: Tiered .op / .ac / .tran + Subckt Param-Override]     (Merged)
        │
        ▼
[Stage 3 / PR #74: Live IIC/Host Runner + Manual CI (g5-sky130-sim.yml)] (Merged)
        │
        ▼
[Stage 4 / PR #75-#85: G5-A Live SKY130 Sign-Off (35/35 + Tran PASS)]    (Merged / CLOSED)
        │
        ▼
[Stage 5 / G5-B: --golden-source raw End-to-End Raw .spice Parity Gate]  (Planned)
```

### Stage 1–4 (PRs #70–#85 — Merged / G5-A Closed)
- **Stage 1 (`#70`)**: Paired DC `.op` engine (`src/cktir_eda/ngspice_parity.py`) and `--lockfile-modules-only` hook.
- **Stage 2 (`#72`)**: Tiered `.op` / `.ac` / `.tran` + subckt param-override engines (`ngspice_ac_parity.py`, `ngspice_dynamic_parity.py`).
- **Stage 3 (`#74`)**: `scripts/run_g5_sky130_signoff.sh` and `.github/workflows/g5-sky130-sim.yml`.
- **Stage 4 (`#75`–`#85`)**: Live SKY130 `ngspice-47` bring-up achieving **`35/35`** across all 5 corners + **`div2_quad_5g` differential `tran` + `param_override` PASS** (`docs/reports/g5_sky130_ngspice_parity_175e84c.md`).

### Stage 5 (Planned — G5-B): End-to-End Raw Upstream `.spice` vs. Xschem Extracted Parity
- **CLI & Workflow**:
  - Add `--golden-source {ir,raw}` (default `ir` for G5-A) to `scripts/verify_serdes_native_xschem.py`, `scripts/run_g5_sky130_signoff.sh`, and `.github/workflows/g5-sky130-sim.yml`.
  - In `raw` mode, load the unmodified upstream `serdes_sky130` `.spice` file and its original `.include` hierarchy (including original `sky130_primitives.spice` wrappers) directly as `golden_spice`, bypassing `cktir.import_spice` and `inline_single_device_wrappers` on the Golden side.
- **Transparency Rule on Symbol Defaults**:
  - Do not silently mask native symbol-vs-raw differences (such as `nrd/nrs/sa/sb/sd`) in `raw` mode; report unmodified deltas explicitly in `g5_ngspice_parity_report.json` (or align `.sch` emission faithfully if strict zero-delta is required).
- **Acceptance Criteria**:
  - Unit-tested in sandbox (`tests/test_ngspice_parity.py` & `tests/test_g5_signoff_workflow.py`) using a synthetic raw `.spice` fixture with a deliberate wrapper/param difference to prove G5-B catches front-end `import_spice` drift that G5-A would miss.
  - Live `g5-sky130-sim.yml` run with `golden_source=raw` passes across all 7 blocks + `div2_quad_5g` `tran`, archived under `docs/reports/g5b_sky130_raw_parity_<sha>.md` & `.json`.

---

## 5. Known SKY130 / `ngspice` Pitfalls to Guard Against

1. **`.spiceinit` & `SPICE_USERINIT_DIR`**: SKY130 BSIM4 models require `set ngbehavior=hsa` and `set ng_nomodcheck` from `$PDK_ROOT/sky130A/libs.tech/ngspice/.spiceinit`; containers defaulting to another PDK (e.g. `ihp-sg13g2`) will fail unless `SPICE_USERINIT_DIR` is explicitly overridden per run.
2. **Top-level port ordering mismatch**: Xschem emits `**.subckt <top> <ports...>` ordered by pin placement/encounter rather than source SPICE order. The paired bench builder **must** bind `Xdut` ports by name against each netlist's own `.subckt` header (never positional assumption).
3. **Device prefix & SKY130 model wrapping**: Xschem SKY130 MOSFET symbols emit `XM... sky130_fd_pr__nfet_01v8 ...` (subcircuit call), while raw SPICE may use `M...` or `X...`. Both must resolve identically under `sky130.lib.spice <corner>`; any difference in `ad/as/pd/ps/nrd/nrs/sa/sb/sd` formulas will immediately show up in `.op` / `.ac` / `.tran` parity.
4. **Long-expression `.param` hoisting**: Verify that hoisted `.param p_ad_1='floor((...))'` inside both top-level and subcircuit `.sch` files evaluate cleanly in `ngspice` without syntax or scoping errors.
