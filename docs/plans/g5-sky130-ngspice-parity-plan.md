# Gate G5 Plan: Live SKY130 `ngspice` Simulation Parity Sign-Off

**Status**: Proposed Plan (Baseline: `why250/cktir-eda@d6376be`)  
**Scope**: Close the final unverified link in the SKY130 end-to-end flow:  
`Raw SKY130 SPICE -> CktIR -> cktir-flow (.geom.json) -> cktir-eda (Native Xschem Project) -> ngspice Simulation Parity`

---

## 1. Current Baseline & Remaining Gaps

### Already Verified on Real Headless Xschem 3.4.7 (`main@d6376be`)
- **Geometry & Hierarchy Fidelity**: `min_upstream_wire_preserved_ratio = 1.0`, `reanchor_fallback_count = 0`, `subckt_pin_mismatch_count = 0`.
- **Single-Level SerDes Modules (7/7 PASS)**: `tcoil_5g`, `ctle_5g`, `hs_esd_5g`, `slicer_5g`, `lf_5g`, `cp_v5`, `pfd_5g` pass native `xschem -q -n -s` netlist extraction, cross-netlist SVS equivalence, and visual inspection (including PR #66 `.param` newlines / D4 MOS symmetry and PR #67 `ipin`/`lab_pin` outward orientation).
- **Multi-Level Hierarchy (PASS)**:
  - Real 2-level SKY130 module `lc_vco_5g` / `vco5g_oct_div2_quad` (`Xm`, `Xs` -> `vco5g_oct_cml_latch_5g`): native recursive SPICE extraction (`xschem_rc = 0`), cross-hierarchy SVS (`EQUIVALENT: 30 devices, 18 nets, 8 root ports`), real `xschem descend` / `go_back` verified, and PR #67 removed redundant `.param` overrides inside `.subckt` bodies.
  - 3-level nested hierarchy with differentiated `param_bindings` (`top_3lvl` -> `mid_buf` x2 -> `leaf_inv` x2): native recursive extraction, 2-hop `descend`, and cross-3-level SVS verified.

### Concrete Gaps in `scripts/verify_serdes_native_xschem.py` Today
1. **Convergence-only check, no numerical parity**: Lines 707–724 only assert `ngspice` exit code `0`, absence of `error:`, and presence of `total analysis time`. It does **not** run the original Golden SKY130 SPICE netlist under the identical testbench and compare DC node voltages or supply branch currents against the Xschem-extracted netlist.
2. **`--lockfile-modules-only` bypasses `ngspice`**: Multi-level lockfile modules (notably 2-level `vco5g_oct_div2_quad`) and single-module lockfiles under `--lockfile-modules-only` never execute the `ngspice` check.
3. **DC `.op` only**: `.op` validates biasing, device sizing (`W/L/nf/m`), and `.param` evaluation for active DC blocks, but cannot meaningfully validate passive/RF frequency response (`tcoil_5g`, `ctle_5g`, `lf_5g`) or dynamic switching / divider behavior and subcircuit parameter overrides (`vco5g_oct_div2_quad`).
4. **No repeatable CI / host sign-off workflow**: `.github/workflows/` has no `workflow_dispatch` job to run full SKY130 `ngspice` parity and archive a signed `g5_ngspice_parity_report.json` artifact.

---

## 2. Principles & Guardrails

- **Paired Golden vs. Extracted Parity Only**: Never declare simulation sign-off based on `returncode == 0` alone. Every simulated block runs both the **Golden source SPICE** and the **Xschem-extracted SPICE** under the exact same stimuli, corner (`sky130.lib.spice tt`), temperature (`27°C`), and `.spiceinit` (`ngbehavior=hsa`, `SPICE_USERINIT_DIR=$PDK_ROOT/sky130A/libs.tech/ngspice`).
- **Sandbox-First Harness Testing**: Testbench synthesis, `.op`/`.ac`/`.tran` table parsers, tolerance checkers, and CLI plumbing must be 100% unit-tested in the lightweight sandbox (`ruff` + `pytest`) before executing on a live SKY130 PDK host or container.
- **Zero Bloat on Default PR CI**: Keep the default PR CI fast (Python tests + lightweight headless Xschem bundle). Run full SKY130 `ngspice` model-library parity on demand (`workflow_dispatch`) or via local/SSH `hpretl/iic-osic-tools:latest`.

---

## 3. Staged PR Execution Plan (DAG)

```text
[Plan PR #68: docs/plans/g5-sky130-ngspice-parity-plan.md]
        │
        ▼
[Stage 1 / PR-A: Paired DC .op Parity Engine + Lockfile Hook + Unit Tests]
        │
        ▼
[Stage 2 / PR-B: Tiered .op / .ac / .tran + Subckt Param-Override Benches]
        │
        ▼
[Stage 3 / PR-C: Live IIC/Host Runner + Manual CI Workflow (g5-sky130-sim.yml)]
        │
        ▼
[Stage 4 / PR-D: Live Sign-Off Run & Archived Baseline Report]
```

### Stage 1 (PR-A): Paired DC `.op` Parity Engine & Lockfile Integration
- **Files**:
  - `src/cktir_eda/ngspice_parity.py` (or `scripts/_ngspice_parity.py`):
    - `build_paired_op_benches(design, golden_spice, extracted_spice, pdk_root)`: strips conflicting `.lib`/`.end`, converts Xschem `**.subckt` / `**.ends` top wrappers cleanly, aligns port ordering from each `.subckt` header, and writes deterministic `.control` blocks exporting all top-level supply currents (`i(v_drv_*)`) and port/probe DC voltages via `wrdata` / structured stdout markers.
    - `parse_op_metrics(log_or_table_text)` and `compare_op_parity(golden, extracted, max_v_err=1e-3, max_i_rel=1e-3, min_i_abs=1e-8)` returning a structured `ParityResult` (pass/fail, worst `|ΔV|`, worst `|ΔI|` & relative error, mismatched signal list).
  - `scripts/verify_serdes_native_xschem.py`:
    - Replace the single-sided convergence check with paired Golden vs. Xschem `.op` parity.
    - Wire the same paired parity runner into `--lockfile-modules-only` so `vco5g_oct_div2_quad` and all lockfile modules are covered.
  - `tests/test_ngspice_parity.py`:
    - Unit tests for port-order alignment (when Xschem emits top ports in a different order than Golden SPICE), `**.subckt` normalization, metric parsing, tolerance pass/fail edges, and `--lockfile-modules-only` wiring.
- **Acceptance Criteria**:
  - `ruff check src tests scripts` and `pytest -q` pass cleanly in sandbox.
  - Deliberately perturbing a single transistor `W` by 5% or swapping two pins in a mock testbench is caught as a hard parity failure.

### Stage 2 (PR-B): Tiered `.op` / `.ac` / `.tran` & Subcircuit Param-Override Benches
Apply the right physical testbench per circuit class instead of forcing `.op` onto passive/dynamic blocks:

| Tier | Target Modules | Stimulus & Measured Observables | Pass Threshold |
| --- | --- | --- | --- |
| **DC `.op`** | `cp_v5` (`cp_5g_prog_pdk`), `slicer_5g` (`serdes_rx_sr_latch_5g`), `pfd_5g` (`pfd_5g_prog_pdk`), `vco5g_oct_cml_latch_5g` | Nominal `VDD=1.8 V`, bias/control DC sources; compare all `I(V_DRV_*)` and top port/output DC voltages | `max(\|ΔV\|) <= 1 mV`, `rel_err(\|ΔI\|) <= 0.1%` (or `<= 10 nA` floor) |
| **AC Sweep** | `tcoil_5g` (`hs_tcoil_m5m4_em`), `ctle_5g` (`rx_ctle_ind_6n5_pdk`), `lf_5g` (`lf_5g_prog_pdk`) | `10 MHz – 10 GHz` dec-sweep (`20 pts/dec`) with `50 Ω` source/load terminations; compare `\|H(f)\|` (dB) and `∠H(f)` (deg) | `max(\|ΔMag\|) <= 0.05 dB`, `max(\|ΔPhase\|) <= 0.5°` |
| **Tran + Param Override** | 2-level `lc_vco_5g` (`vco5g_oct_div2_quad` instantiating `Xm`/`Xs`) | 5 GHz differential clock (`0.9 V ± 0.3 V`), transient `0 – 4 ns`; compare `ip/in/qp/qn` divide-by-2 frequency, peak-to-peak swing, and I/Q 90° phase offset; plus a second run overriding `Xm`/`Xs` `wd` & `rlen` to prove PR #67 subcircuit parameter propagation works in live `ngspice` | `rel_err(freq) <= 0.1%`, `\|ΔVpp\| <= 1 mV`, `\|ΔPhase_IQ\| <= 1.0°` |

- **Acceptance Criteria**:
  - All bench generators and AC/Tran metric comparators are unit-tested in sandbox (`tests/test_ngspice_parity.py`).
  - Zero hardcoded machine paths; all PDK paths resolve strictly from `--pdk-root` / `$PDK_ROOT`.

### Stage 3 (PR-C): Live Execution Runner & Manual CI Workflow
- **Host / Container CLI**:
  - Document and verify single-command invocation against `docker.io/hpretl/iic-osic-tools:latest` (local Docker/Podman or over `CKTIR_OPEN_EDA_SSH`):
    ```bash
    python3 scripts/verify_serdes_native_xschem.py \
      --serdes-repo ../serdes_sky130 \
      --runtime docker \
      --blocks tcoil_5g,ctle_5g,lf_5g,cp_v5,pfd_5g,slicer_5g,lc_vco_5g \
      --sim-blocks tcoil_5g,ctle_5g,lf_5g,cp_v5,pfd_5g,slicer_5g,lc_vco_5g \
      --lockfile-modules-only \
      --out-dir /tmp/g5-sky130-sim-signoff
    ```
- **GitHub Actions Workflow (`.github/workflows/g5-sky130-sim.yml`)**:
  - Triggered via `workflow_dispatch` (inputs: `blocks`, `corner` default `tt`).
  - Evaluates lightweight `ngspice` + `volare` SKY130 `libs.tech/ngspice` fetch vs. `hpretl/iic-osic-tools:latest` container and standardizes on the fastest reproducible runner that passes all 3 tiers.
  - Uploads `g5_ngspice_parity_report.json` and per-block logs as workflow artifacts.

### Stage 4 (PR-D): Live Sign-Off & Archived Baseline Evidence
- Execute Stage 3 on live SKY130 PDK models (`ngspice` + `sky130A`), plus a brief manual Xschem GUI `Netlist -> Simulate` spot-check on `cp_v5` and 2-level `vco5g_oct_div2_quad`.
- Archive the signed JSON report and concise comparison table under `docs/reports/g5_sky130_ngspice_parity_<sha>.md` & `.json`.

---

## 4. Known SKY130 / `ngspice` Pitfalls to Guard Against

1. **`.spiceinit` & `SPICE_USERINIT_DIR`**: SKY130 BSIM4 models require `set ngbehavior=hsa` and `set ng_nomodcheck` from `$PDK_ROOT/sky130A/libs.tech/ngspice/.spiceinit`; containers defaulting to another PDK (e.g. `ihp-sg13g2`) will fail unless `SPICE_USERINIT_DIR` is explicitly overridden per run.
2. **Top-level port ordering mismatch**: Xschem emits `**.subckt <top> <ports...>` ordered by pin placement/encounter rather than source SPICE order. The paired bench builder **must** bind `Xdut` ports by name against each netlist's own `.subckt` header (never positional assumption).
3. **Device prefix & SKY130 model wrapping**: Xschem SKY130 MOSFET symbols emit `XM... sky130_fd_pr__nfet_01v8 ...` (subcircuit call), while raw SPICE may use `M...` or `X...`. Both must resolve identically under `sky130.lib.spice tt`; any difference in `ad/as/pd/ps/nrd/nrs` formulas will immediately show up in `.op` / `.ac` parity.
4. **Long-expression `.param` hoisting**: Verify that hoisted `.param p_ad_1='floor((...))'` inside both top-level and subcircuit `.sch` files evaluate cleanly in `ngspice` without syntax or scoping errors.
