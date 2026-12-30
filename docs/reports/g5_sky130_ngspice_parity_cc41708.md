# Gate G5 Stage 4 Sign-Off Report: Live SKY130 `ngspice` Simulation Parity (`cc41708`)

- **Nominal Sign-Off Run (`tt`, `auto`)**: [`g5-sky130-sim.yml` Run #7](https://github.com/why250/cktir-eda/actions/runs/52560920500) — **`7/7 PASS`**
- **Container**: `docker.io/hpretl/iic-osic-tools:latest` (`Xschem` + `ngspice-47` + `sky130A`)
- **Commit**: `why250/cktir-eda@cc41708` (`--lockfile-modules-only`)
- **Raw JSON (`tt`, `auto`)**: [`docs/reports/g5_sky130_ngspice_parity_cc41708.json`](g5_sky130_ngspice_parity_cc41708.json)
- **Prior Baseline (`8325edc`, `4/4` executed)**: [`docs/reports/g5_sky130_ngspice_parity_8325edc.md`](g5_sky130_ngspice_parity_8325edc.md)

## 1. Nominal Sign-Off Results (`tt`, `auto` — `7/7 PASS`, `535` Devices)

| Block / Top Module | Tier | `xschem_rc` | SVS | Coll / Iso | Drill / SVG | Live SKY130 `ngspice` Parity (`tt`) | Status |
| --- | :---: | :---: | :---: | :---: | :---: | --- | :---: |
| `tcoil_5g` / `hs_tcoil_m5m4_em` | AC | `0` | PASS (13 devs, 9 nets, 4 ports) | `0` / `0` | `True` / `True` | `61 pts, max_dMag=0 dB, max_dPhase=0 deg` | **PASS** |
| `ctle_5g` / `serdes_rx_ctle_shunt_5g_w3_pdk` | AC | `0` | PASS (35 devs, 24 nets, 9 ports) | `0` / `0` | `True` / `True` | `61 pts, max_dMag=0.002525 dB, max_dPhase=0.005678 deg` | **PASS** |
| `lf_5g` / `lf_5g_prog_pdk` | AC | `0` | PASS (43 devs, 21 nets, 6 ports) | `0` / `4` | `True` / `True` | `61 pts, max_dMag=0.004678 dB, max_dPhase=0.01583 deg` | **PASS** |
| `cp_v5` / `cp_5g_prog_pdk` | OP | `0` | PASS (73 devs, 43 nets, 11 ports) | `0` / `1` | `True` / `True` | `11V / 11I, max_dV=0 V, max_dI_rel=0.007%` | **PASS** |
| `pfd_5g` / `pfd_5g_prog_pdk` | OP | `0` | PASS (112 devs, 60 nets, 11 ports) | `0` / `3` | `True` / `True` | `11V / 11I, max_dV=0 V, max_dI_rel=0.021%` | **PASS** |
| `slicer_5g` / `serdes_rx_dt_slicer_5g` | OP | `0` | PASS (67 devs, 32 nets, 13 ports) | `0` / `0` | `True` / `True` | `13V / 13I, max_dV=0 V, max_dI_rel=0.020%` | **PASS** |
| `lc_vco_5g` / `vco5g_lc_div2_oct_pdk` | OP | `0` | PASS (192 devs, 62 nets, 13 ports) | `0` / `0` | `True` / `True` | `13V / 13I, max_dV=0 V, max_dI_rel=0.008%` | **PASS** |

## 2. Multi-Corner Sweep (`tt` / `ss` / `ff` / `sf` / `fs`, `sim_tier=auto` — `34/35` PASS)

| Corner | Run ID | Passed | `tcoil_5g` | `ctle_5g` | `lf_5g` | `cp_v5` | `pfd_5g` | `slicer_5g` | `lc_vco_5g` |
| :---: | --- | :---: | --- | --- | --- | --- | --- | --- | --- |
| **`tt`** | [`52560920500`](https://github.com/why250/cktir-eda/actions/runs/52560920500) | **7/7** | `0 dB / 0°` | `0.0025 dB / 0.0057°` | `0.0047 dB / 0.0158°` | `0.007%` | `0.021%` | `0.020%` | `0.008%` |
| **`ss`** | [`52659031566`](https://github.com/why250/cktir-eda/actions/runs/52659031566) | **7/7** | `0 dB / 0°` | `0.0021 dB / 0.0041°` | `0.0050 dB / 0.0170°` | `0.004%` | `0.021%` | `0.019%` | `0.008%` |
| **`ff`** | [`52659071780`](https://github.com/why250/cktir-eda/actions/runs/52659071780) | **7/7** | `0 dB / 0°` | `0.0029 dB / 0.0076°` | `0.0039 dB / 0.0134°` | `0.017%` | `0.022%` | `0.021%` | `0.007%` |
| **`fs`** | [`52659252002`](https://github.com/why250/cktir-eda/actions/runs/52659252002) | **7/7** | `0 dB / 0°` | `0.0019 dB / 0.0036°` | `0.0050 dB / 0.0169°` | `0.007%` | `0.021%` | `0.005%` | `0.008%` |
| **`sf`** | [`52659194242`](https://github.com/why250/cktir-eda/actions/runs/52659194242) | **6/7** | `0 dB / 0°` | `0.0030 dB / 0.0086°` | `0.0047 dB / 0.0159°` | `0.005%` | **FAIL (`1.839%`)** | `0.021%` | `0.033%` |

### Note on `pfd_5g` at `sf` (`6/7`)
- All 4 external PFD outputs match Golden within `0.022%`: `i(v_drv_up)` / `i(v_drv_dn)` `-3.05794 mA` vs `-3.05728 mA` (`0.022%`), `i(v_drv_up_b)` / `i(v_drv_dn_b)` `1.318128 mA` vs `1.318021 mA` (`0.008%`).
- Only internal supply currents shift symmetrically: `i(v_drv_vdd)` `-2.70186 mA` vs `-2.75249 mA` (`Δ = -50.6 µA`, `1.839%`) and `i(v_drv_vss)` `6.18148 mA` vs `6.23100 mA` (`Δ = +49.5 µA`, `0.795%`).
- Root cause: Xschem's `sky130_fd_pr` MOS symbols emit `nrd='0.29 / W' nrs='0.29 / W' sa=0 sb=0 sd=0 mult=1`, whereas the Golden `sky130_primitives.spice` wrappers emit only `ad/as/pd/ps`. With all digital inputs biased at mid-rail (`0.9 V`) under the skewed `sf` corner, this small S/D resistance delta produces a `~50 µA` internal crowbar current shift across a regenerative latch node.

## 3. Exploratory Transient Run (`lc_vco_5g`, `tt`, `sim_tier=tran`)
- **Run**: [`52659241433`](https://github.com/why250/cktir-eda/actions/runs/52659241433) (`0/1` on `vco5g_lc_div2_oct_pdk`)
- **Initial transient solution matches identically** on all top ports (`n_ip = n_in = n_qp = n_qn = 1.54981 V` on both sides) and within `0.13 µV` on internal tank bank nodes (`0.00181316 V` vs `0.00181329 V`).
- **Why transient waveforms diverged**: Running `sim_tier=tran` on the free-running top-level `vco5g_lc_div2_oct_pdk` caused `_pick_tran_ports` to inject a single-ended `5 GHz` sine into `vp` while holding `vn = 0.9 V`, rather than driving the dedicated 2-level differential `/2` divider `vco5g_oct_div2_quad` (`clkp`/`clkn`). Combined with the small `nrd/nrs/sa/sb/sd` delta above, the regenerative divider latch diverged in startup trajectory (`max_dVpp=0.2401 V`, `max_dFreq=3.473%`).
- **Follow-up**: Expose a direct sub-module target option (e.g. `vco5g_oct_div2_quad`) in `verify_serdes_native_xschem.py` when running `sim_tier=tran` with differential `clkp`/`clkn` excitation and `vco5g_oct_cml_latch_5g` parameter override.

## 4. Fixes Landed Between Run #4 (`4/4` Executed) and Run #7 (`7/7 PASS`)
- **PR #79 (`786aac0`)**: Accept upstream `kind="port"` refs matching `Module.ports` in `icproj_geometry.py` and tie unconnected MOS bulk pins (`B`/`SUB`) in `fidelity_bridge.py` (unblocked `slicer_5g` and `lc_vco_5g` lockfile loading).
- **PR #80 (`e8159b5`)**:
  - `src/cktir_eda/ngspice_parity.py`: `normalize_spice_for_bench` promotes Golden `M`/`R`/`C` `sky130_fd_pr__(nfet/pfet/res/cap)*` cards to `X...` subcircuit calls (fixes `could not find a valid modelname` on `ctle_5g`, `slicer_5g`, and `lc_vco_5g`).
  - `src/cktir_eda/fidelity_bridge.py` & `src/cktir_eda/fidelity_routes.py`: case-insensitive upstream/native pin lookups (`d/g/s/b` vs `D/G/S/B`), fixing `serdes_rx_trim_5g` net splits (`32 -> 44` flattened nets, `isolated_device_count: 12 -> 0`).
- **PR #81 (`cc41708`)**:
  - `src/cktir_eda/fidelity_bridge.py`: conflict-check non-fallback `port_stubs` against foreign pins, foreign wires, and other stubs after `merge_and_reanchor_net_routes`, rotating colliding stubs to a clear cardinal direction (eliminated `xschem rc=10` shorts in `ctle5g_inv_s`, `ctle5g_tgate_s`, and `dt_inv_static_5g`).
