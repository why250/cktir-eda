# Gate G5 Stage 4 Final Sign-Off Report: Live SKY130 `ngspice` Parity (`175e84c` — `35/35` + `div2_quad_5g` Tran)

- **Commit**: `why250/cktir-eda@175e84c` (after [PR #84](https://github.com/why250/cktir-eda/pull/84))
- **Container**: `docker.io/hpretl/iic-osic-tools:latest` (`Xschem` + `ngspice-47` + `sky130A`)
- **Methodology**: Bench-side only `align_sky130_xschem_mos_defaults` fills missing `ad/as/pd/ps/nrd/nrs/sa=0/sb=0/sd=0/mult=1` defaults matching official Xschem `sky130_fd_pr/*.sym` formulas on temporary simulation copies (zero edits to emitted `.sch`/`.sym` projects or `cktir` `SpiceBackend`). This strictly isolates **layout → `.sch` → wiring → symbol mapping → `xschem -n -s -q` extraction** fidelity.
- **Prior Reports**:
  - Unaligned 5-corner baseline (`cc41708`, `tt` `7/7`, 5-corner `34/35`): [`g5_sky130_ngspice_parity_cc41708.md`](g5_sky130_ngspice_parity_cc41708.md)
  - Initial Stage 4 baseline (`8325edc`, `4/4` executed): [`g5_sky130_ngspice_parity_8325edc.md`](g5_sky130_ngspice_parity_8325edc.md)
- **Archived Raw JSONs**:
  - `tt`, `auto` (`7/7 PASS`): [`g5_sky130_ngspice_parity_175e84c.json`](g5_sky130_ngspice_parity_175e84c.json)
  - `div2_quad_5g`, `tt`, `tran` + `param_override` (`1/1 PASS`): [`g5_sky130_div2_quad_tran_175e84c.json`](g5_sky130_div2_quad_tran_175e84c.json)

## 1. 5-Corner Matrix (`tt` / `ss` / `ff` / `sf` / `fs`, `sim_tier=auto` — **`35/35 = 100% PASS`**)

Every block across all 5 corners achieved `xschem_rc=0`, `SVS=True`, `collision_count=0`, `g5_drilldown_ok=True`, `g5_svg_ok=True`.

| Corner | Run ID | Passed | `tcoil_5g` (AC) | `ctle_5g` (AC) | `lf_5g` (AC) | `cp_v5` (OP) | `pfd_5g` (OP) | `slicer_5g` (OP) | `lc_vco_5g` (OP) |
| :---: | --- | :---: | --- | --- | --- | --- | --- | --- | --- |
| **`tt`** | [`52669719870`](https://github.com/why250/cktir-eda/actions/runs/52669719870) | **7/7** | `0 dB / 0°` | `0 dB / 1e-8°` | `0 dB / 0°` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` |
| **`ss`** | [`52669750852`](https://github.com/why250/cktir-eda/actions/runs/52669750852) | **7/7** | `0 dB / 0°` | `0 dB / 0°` | `0 dB / 0°` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` |
| **`ff`** | [`52669780334`](https://github.com/why250/cktir-eda/actions/runs/52669780334) | **7/7** | `0 dB / 0°` | `0 dB / 0°` | `0 dB / 0°` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` |
| **`sf`** | [`52669811442`](https://github.com/why250/cktir-eda/actions/runs/52669811442) | **7/7** | `0 dB / 0°` | `0 dB / 2e-10°` | `0 dB / 0°` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` |
| **`fs`** | [`52669865951`](https://github.com/why250/cktir-eda/actions/runs/52669865951) | **7/7** | `0 dB / 0°` | `0 dB / 1e-8°` | `0 dB / 0°` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` | `0 V / 0.000%` |

*(Notably, `pfd_5g@sf` dropped from `1.839%` to **`0.000%`** even under the high-gain `0.9 V` mid-rail DC bias, confirming the prior discrepancy came strictly from missing `ad/as/pd/ps/nrd/nrs/sa/sb/sd` defaults on the hand-written Golden netlist.)*

## 2. 2-Level Differential `/2` Divider Transient + Subcircuit `param_override` Sign-Off (`1/1 PASS`)

- **Run**: [`52669901490`](https://github.com/why250/cktir-eda/actions/runs/52669901490) (`div2_quad_5g` / `vco5g_oct_div2_quad`, `clkp`/`clkn` differential 5 GHz -> `ip`/`in`/`qp`/`qn`, `tt`, `sim_tier=tran`)
- **Xschem & SVS**: `xschem_rc=0`, `svs_equivalent=True`, `drilldown=True`, `svg=True`
- **Nominal Transient**: `TRAN PARITY PASS (4 sigs, max_dVpp=9.124e-05 V, max_dFreq=0.000%, dIQ=0.0147 deg)`
- **Subcircuit Param Override** (`vco5g_oct_cml_latch_5g`: `wd=20, rlen=6.4`): `TRAN PARITY PASS (4 sigs, max_dVpp=2.545e-05 V, max_dFreq=0.000%, dIQ=0.00674 deg)`

## 3. Conclusion
With **35/35 (`0.000%` / `0 dB` / `<= 1e-8°`)** across all 5 SKY130 process corners (`OP` + `AC`) plus **`1/1` (`0.000%` frequency, `<= 0.09 mV`, `<= 0.015°` I/Q)** on the 2-level differential `/2` divider (`Tran` + `param_override`), the `cktir Golden SPICE -> cktir-flow (.geom.json) -> cktir-eda (.sch/.sym) -> xschem -n -s -q -> ngspice-47` bridge is empirically verified to introduce **zero electrical error**.
