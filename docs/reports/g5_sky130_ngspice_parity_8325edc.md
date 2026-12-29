# Gate G5 Stage 4 Baseline Report: Live SKY130 `ngspice` Simulation Parity (`8325edc`)

- **Workflow Run**: [`g5-sky130-sim.yml` Run #4](https://github.com/why250/cktir-eda/actions/runs/52542387728)
- **Container**: `docker.io/hpretl/iic-osic-tools:latest` (`Xschem` + `ngspice` + `sky130A`)
- **Commit**: `why250/cktir-eda@8325edc` (`corner=tt`, `sim_tier=auto`, `--lockfile-modules-only`)
- **Raw JSON**: [`docs/reports/g5_sky130_ngspice_parity_8325edc.json`](g5_sky130_ngspice_parity_8325edc.json)

## 1. Per-Block Results (`4/4` Executed Blocks PASS Live SKY130 Parity)

| Block / Top Module | Tier | `xschem_rc` | SVS | Live SKY130 `ngspice` Parity (`tt`) | Status |
| --- | --- | :---: | :---: | --- | :---: |
| `tcoil_5g` / `hs_tcoil_m5m4_em` | AC | `0` | PASS | `61 pts, max_dMag=0 dB, max_dPhase=0 deg` | **PASS** |
| `lf_5g` / `lf_5g_prog_pdk` | AC | `0` | PASS | `61 pts, max_dMag=0.004678 dB, max_dPhase=0.01583 deg` | **PASS** |
| `cp_v5` / `cp_5g_prog_pdk` | OP | `0` | PASS | `11V / 11I, max_dV=0 V, max_dI_rel=0.007%` | **PASS** |
| `pfd_5g` / `pfd_5g_prog_pdk` | OP | `0` | PASS | `11V / 11I, max_dV=0 V, max_dI_rel=0.021%` | **PASS** |
| `ctle_5g` / `serdes_rx_ctle_shunt_5g_w3_pdk` | AC | `10` | FAIL | Not reached (`ctle5g_inv_s.sch` / `ctle5g_tgate_s.sch` undriven `#net1/#net2`) | BLOCKED (child cells) |
| `slicer_5g` / `serdes_rx_dt_slicer_5g` | OP | — | — | Not reached (`serdes_rx_trim_5g.geom.json`: unexpected placement refs `['fn', 'fp']`) | BLOCKED (upstream lockfile) |
| `lc_vco_5g` / `vco5g_lc_div2_oct_pdk` | Tran | — | — | Not reached (`vco5g_ind_oct_2n5_pdk.geom.json`: unexpected placement refs `['ct', 'n', 'p']`) | BLOCKED (upstream lockfile) |

## 2. Key Infrastructure Fixes Landed During Stage 4 Bring-Up
- **PR #75 (`faf66d3`)**: `chmod` mounted Docker workspace writable for `uid=1000` inside `hpretl/iic-osic-tools` (GitHub Actions runner is `uid=1001`) and capture concise `xschem` error tails on non-zero exit codes.
- **PR #76 (`e2f1d91`)**: `chmod -R a+rwX /work` at the end of the container script so host-side SVG stroke post-processing (`_boost_light_svg_strokes`) can update container-written SVGs.
- **PR #77 (`8325edc`)**: Isolate per-block `load_icproj_geometry_plans` `ValueError` exceptions into `geom_load_error` entries so all remaining blocks execute and `g5_ngspice_parity_report.json` is always emitted.

## 3. Next Steps to Reach `7/7`
1. **Upstream port-ref lockfile drift (`slicer_5g`, `lc_vco_5g`)**: Reconcile `serdes_rx_trim_5g.geom.json` (`['fn', 'fp']`) and `vco5g_ind_oct_2n5_pdk.geom.json` (`['ct', 'n', 'p']`) in `why250/serdes_sky130@main` (or handle port-only placement refs in `icproj_geometry.py`), which immediately unlocks live SKY130 `ngspice` **Tran + subckt param-override** sign-off on 2-level `vco5g_oct_div2_quad`.
2. **`ctle_5g` child cells**: Fix undriven `#net1`/`#net2` pins in auto-generated `ctle5g_inv_s.sch` and `ctle5g_tgate_s.sch` (or add `.geom.json` lockfiles for them) and re-run `g5-sky130-sim.yml`.
