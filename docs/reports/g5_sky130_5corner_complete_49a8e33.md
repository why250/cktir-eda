# Gate G5 Complete 5-Corner SKY130 Sign-Off Report (`49a8e33`)

> **Raw JSON summary:** [`g5_sky130_5corner_complete_49a8e33.json`](g5_sky130_5corner_complete_49a8e33.json)  
> **Prior reports:** [G5-A `175e84c`](g5_sky130_ngspice_parity_175e84c.md) · [G5-B `50c6a97`](g5_sky130_tier_b_raw_and_business_tbs_50c6a97.md)  
> **Canonical policy:** [`docs/ACCEPTANCE_STANDARD.md`](../ACCEPTANCE_STANDARD.md) (Rule 3: zero silent masking in Tier B)

This report completes the **full 5-corner (`tt` / `ss` / `ff` / `sf` / `fs`)** live `ngspice-47` (`docker.io/hpretl/iic-osic-tools:latest`, `sky130A`) verification matrix for `why250/serdes_sky130`, plus the **unmasked `--golden-mode raw`** opt-in check (PR #94) and the **12-block (`98`-sheet) offline readability & fidelity audit** (`serdes_sky130@a941169`).

---

## 1. Executive Summary

| Verification Axis | Result | Key Takeaway |
| --- | --- | --- |
| **G5-A Tier A Bridge (`ir`, 5 corners + `div2_quad_5g` tran)** | **35/35 + 1/1 PASS** | Previously closed on `175e84c` (`0 dB / <= 1e-8° / 0 V / 0.000%`) |
| **G5-B Wave 1 (`raw`, aligned diagnostic, 5 corners + `div2_quad_5g`)** | **35/35 + 1/1 PASS** | Previously archived on `4663f7f` (`<= 1e-7 dB / 1e-8°`) |
| **G5-B Wave 1 (`raw`, UNMASKED `align=false`, `tt/auto`, PR #94)** | **7/7 PASS** | Run [`52745094460`](https://github.com/why250/cktir-eda/actions/runs/52745094460) (`1b57838`): worst `0.00468 dB / 0.0158° / 0 V / 0.021%` |
| **G5-B Wave 2 Real Business TBs (5 corners, aligned diagnostic)** | **35/35 PASS** | **`100%`** across `tt/ss/ff/sf/fs` (`155/155` metrics) |
| **G5-B Wave 2 Real Business TBs (5 corners, UNMASKED Tier B)** | **30/35 PASS** | All 6 non-PFD blocks pass **5/5 corners unmasked**; `pfd_5g` exposes its raw-vs-symbol diffusion-parasitic delta |
| **12-Block Offline Audit (`serdes_sky130@a941169`, `98` sheets)** | **12/12 SVS PASS** | `0` device collisions, `0` wrapper boxes, `min_upstream_wire_preserved_ratio=1.0` |

---

## 2. Two Additional Fixes Landed in This Sign-Off Wave

1. **PR #94 (`1b57838`) — Rule 3 opt-in MOS alignment**: `scripts/verify_serdes_native_xschem.py` now defaults `align_sky130_mos_defaults` to `False` in `--golden-mode raw` (and `True` in `--golden-mode ir`), exposed via `g5-sky130-sim.yml` and `scripts/run_g5_sky130_signoff.sh`. Verified live unmasked on `tt/auto` ([`52745094460`](https://github.com/why250/cktir-eda/actions/runs/52745094460): **`7/7 PASS`**).
2. **PR #95 (`49a8e33`) — Polarity-aware `slicer_5g` `clk->q` & `lc_vco_5g` `ff` timestep stability**:
   - The `ff` (`1.95 V, -40 °C`) run exposed that `slicer_5g`'s old `abs(qp-qn) >= 0.5*vdd` check falsely triggered on the previous latched bit on edges 1–3 (`~0 ps`). Skipping unreset edge 0 and requiring expected output polarity reveals the true physical latency (**`84.9 ps` at `ff` -> `129.1 ps` at `tt` -> `202.2 ps` at `ss`**) with **`0.000 ps` Golden-vs-Extracted delta across all 5 corners**.
   - On `ff`, `lc_vco_5g` Golden previously aborted with `Error: -968.106 out of range for cosh` (`b.xdut.xcore.xvarn.bcg`). Capping `maxstep` to `2p` with `method=gear maxord=2 itl4=40` identically on both benches resolved convergence across all 5 corners (`ff` delta: **`+0.017 MHz / 0.0038°`**).

---

## 3. Unmasked `--golden-mode raw` `tt/auto` Verification (`1b57838`, Run [`52745094460`](https://github.com/why250/cktir-eda/actions/runs/52745094460))

| Block | Top Module | Tier | Result (`aligned=False`) |
| --- | --- | --- | --- |
| `tcoil_5g` | `hs_tcoil_m5m4_em` | `ac` | AC PARITY PASS (61 pts, max_dMag=0dB, max_dPhase=0deg) |
| `ctle_5g` | `serdes_rx_ctle_shunt_5g_w3_pdk` | `ac` | AC PARITY PASS (61 pts, max_dMag=0.002525dB, max_dPhase=0.005678deg) |
| `lf_5g` | `lf_5g_prog_pdk` | `ac` | AC PARITY PASS (61 pts, max_dMag=0.004678dB, max_dPhase=0.01583deg) |
| `cp_v5` | `cp_5g_prog_pdk` | `op` | OP PARITY PASS (11V/11I, max_dV=0V, max_dI_rel=0.007%) |
| `pfd_5g` | `pfd_5g_prog_pdk` | `op` | OP PARITY PASS (11V/11I, max_dV=0V, max_dI_rel=0.021%) |
| `slicer_5g` | `serdes_rx_dt_slicer_5g` | `op` | OP PARITY PASS (13V/13I, max_dV=0V, max_dI_rel=0.020%) |
| `lc_vco_5g` | `vco5g_lc_div2_oct_pdk` | `op` | OP PARITY PASS (13V/13I, max_dV=0V, max_dI_rel=0.008%) |

---

## 4. Wave 2 — Full 5-Corner Real Business-Spec Paired Testbenches

| Corner | Mode | Commit | Run | Passed | Notes |
| --- | --- | --- | --- | :---: | --- |
| `tt` | aligned diagnostic | `49a8e33` | [`52745892277`](https://github.com/why250/cktir-eda/actions/runs/52745892277) | **7/7** | All 7/7 pass |
| `tt` | unmasked Tier B | `50c6a97` | [`52695407473`](https://github.com/why250/cktir-eda/actions/runs/52695407473) | **6/7** | Only `pfd_5g` native raw-vs-symbol delta |
| `ss` | aligned diagnostic | `2491777` | [`52744346540`](https://github.com/why250/cktir-eda/actions/runs/52744346540) | **7/7** | All 7/7 pass |
| `ss` | unmasked Tier B | `2491777` | [`52744339565`](https://github.com/why250/cktir-eda/actions/runs/52744339565) | **6/7** | Only `pfd_5g` native raw-vs-symbol delta |
| `ff` | aligned diagnostic | `49a8e33` | [`52745875285`](https://github.com/why250/cktir-eda/actions/runs/52745875285) | **7/7** | All 7/7 pass |
| `ff` | unmasked Tier B | `49a8e33` | [`52745883557`](https://github.com/why250/cktir-eda/actions/runs/52745883557) | **6/7** | Only `pfd_5g` native raw-vs-symbol delta |
| `sf` | aligned diagnostic | `2491777` | [`52744374406`](https://github.com/why250/cktir-eda/actions/runs/52744374406) | **7/7** | All 7/7 pass |
| `sf` | unmasked Tier B | `2491777` | [`52744367597`](https://github.com/why250/cktir-eda/actions/runs/52744367597) | **6/7** | Only `pfd_5g` native raw-vs-symbol delta |
| `fs` | aligned diagnostic | `2491777` | [`52744388344`](https://github.com/why250/cktir-eda/actions/runs/52744388344) | **7/7** | All 7/7 pass |
| `fs` | unmasked Tier B | `2491777` | [`52744381518`](https://github.com/why250/cktir-eda/actions/runs/52744381518) | **6/7** | Only `pfd_5g` native raw-vs-symbol delta |

### 4.1 `slicer_5g` True Polarity-Aware `clk->q` Across All 5 Corners (`align=true`)

`tt` and `ff` were executed live after PR #95 (`49a8e33`); `ss`, `sf`, and `fs` were re-parsed with the identical polarity-aware rule from their archived `2491777` `.dat` waveforms:

| Corner | Source | Accuracy | Golden (ps) | Extracted (ps) | Δ (ps) |
| --- | --- | :---: | :---: | :---: | :---: |
| `tt` | Live PR #95 (`52745892277`) | `4/4` | `129.121` | `129.121` | `+0.00000` |
| `ss` | Re-parsed `.dat` (`52744346540`) | `4/4` | `202.217` | `202.217` | `+0.00000` |
| `ff` | Live PR #95 (`52745875285`) | `4/4` | `84.896` | `84.896` | `+0.00000` |
| `sf` | Re-parsed `.dat` (`52744374406`) | `4/4` | `124.473` | `124.473` | `+0.00000` |
| `fs` | Re-parsed `.dat` (`52744388344`) | `4/4` | `139.139` | `139.139` | `+0.00000` |

### 4.2 `lc_vco_5g` Free-Running LC-VCO + `/2` I/Q Across All 5 Corners (`align=true`)

| Corner | `f_VCO` (GHz, Golden vs Extracted) | `Vpp_VCO` (V) | `I/Q` Phase (deg) |
| --- | --- | --- | --- |
| `tt` | `5.29666` vs `5.29661` (`-0.044 MHz`) | `2.7124` vs `2.7119` | `270.052°` vs `270.047°` (`-0.0048°`) |
| `ss` | `5.32918` vs `5.32926` (`+0.082 MHz`) | `2.1490` vs `2.1489` | `270.094°` vs `270.098°` (`+0.0040°`) |
| `ff` | `5.16744` vs `5.16746` (`+0.017 MHz`) | `3.2823` vs `3.2822` | `270.060°` vs `270.057°` (`-0.0038°`) |
| `sf` | `5.33956` vs `5.33962` (`+0.061 MHz`) | `2.8842` vs `2.8840` | `270.041°` vs `270.072°` (`+0.0308°`) |
| `fs` | `5.27974` vs `5.27979` (`+0.046 MHz`) | `2.3343` vs `2.3347` | `270.072°` vs `269.989°` (`-0.0836°`) |

### 4.3 `pfd_5g` Honest Unmasked Tier B Raw-vs-Symbol Delta (`align=false`)

`analog/pll/pfd/spice/pfd_sc_prog.spice` omits all 10 `ad/as/pd/ps/nrd/nrs/sa/sb/sd/mult` MOS geometry parameters that official `sky130_fd_pr` Xschem symbols populate automatically (adding diffusion capacitance that slows the self-reset pulse):

| Corner | Run | `up_pw` (ps, Raw vs Sym) | `dn_pw` (ps, Raw vs Sym) | Δ `net_pw` (ps) |
| --- | --- | --- | --- | :---: |
| `tt` | [`52695407473`](https://github.com/why250/cktir-eda/actions/runs/52695407473) | `243.81` vs `275.27` (`+31.46`) | `153.51` vs `186.67` (`+33.16`) | `-1.70` |
| `ss` | [`52744339565`](https://github.com/why250/cktir-eda/actions/runs/52744339565) | `341.32` vs `398.02` (`+56.70`) | `250.50` vs `309.71` (`+59.21`) | `-2.51` |
| `ff` | [`52745883557`](https://github.com/why250/cktir-eda/actions/runs/52745883557) | `189.61` vs `207.32` (`+17.70`) | `101.96` vs `120.89` (`+18.93`) | `-1.22` |
| `sf` | [`52744367597`](https://github.com/why250/cktir-eda/actions/runs/52744367597) | `250.32` vs `281.33` (`+31.01`) | `158.30` vs `190.78` (`+32.49`) | `-1.48` |
| `fs` | [`52744381518`](https://github.com/why250/cktir-eda/actions/runs/52744381518) | `246.53` vs `279.05` (`+32.52`) | `158.76` vs `193.03` (`+34.27`) | `-1.74` |

---

## 5. 12-Block Offline Readability & Fidelity Audit (`serdes_sky130@a941169`, `98` sheets)

All `12/12` blocks pass `svs_equivalent=True`, `collision_count=0`, `wrapper_box_count=0`, and `min_upstream_wire_preserved_ratio=1.0`. Remaining readability/fidelity follow-ups are tracked cleanly below:

| Block | Top Module | Sheets | SVS | Collisions | Label Collisions | Isolated Devs | Wrapper Boxes | Subckt Pin Mismatches | Reanchor Fallbacks |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `lc_vco_5g` | `vco5g_lc_div2_oct_pdk` | `7` | `True` | `0` | `2` | `0` | `0` | `0` | `0` |
| `sspd_5g` | `sspd_5g_pdk` | `10` | `True` | `0` | `30` | `9` | `0` | `0` | `0` |
| `div_ab_5g` | `pll_div_ab_5g_v2` | `12` | `True` | `0` | `26` | `0` | `0` | `4` | `36` |
| `pfd_5g` | `pfd_5g_prog_pdk` | `1` | `True` | `0` | `20` | `3` | `0` | `0` | `0` |
| `cp_v5` | `cp_5g_prog_pdk` | `1` | `True` | `0` | `14` | `1` | `0` | `0` | `0` |
| `lf_5g` | `lf_5g_prog_pdk` | `1` | `True` | `0` | `12` | `4` | `0` | `0` | `0` |
| `ctle_5g` | `serdes_rx_ctle_shunt_5g_w3_pdk` | `5` | `True` | `0` | `3` | `0` | `0` | `0` | `6` |
| `pi_v4_5g` | `serdes_rx_pi_4ph_iq_8ph` | `24` | `True` | `0` | `29` | `4` | `0` | `0` | `34` |
| `slicer_5g` | `serdes_rx_dt_slicer_5g` | `5` | `True` | `0` | `1` | `0` | `0` | `2` | `2` |
| `ldo_hv18` | `serdes_pll_supply_hv18_v2_cur_probe` | `30` | `True` | `0` | `8` | `0` | `0` | `15` | `7` |
| `tcoil_5g` | `hs_tcoil_m5m4_em` | `1` | `True` | `0` | `0` | `0` | `0` | `0` | `0` |
| `hs_esd_5g` | `hbm_source_2kv` | `1` | `True` | `0` | `0` | `0` | `0` | `0` | `0` |

---

## 6. Remaining Open Items (Honest Closure Boundary)

1. **Readability / Law 7 polish**: Clear `label_collision_count` (`10/12` blocks), remaining `isolated_device_count` (`sspd_5g=9`, `lf_5g=4`, `pi_v4_5g=4`, `pfd_5g=3`, `cp_v5=1`), `subckt_pin_mismatch_count` (`ldo_hv18=15`, `div_ab_5g=4`, `slicer_5g=2`), and `reanchor_fallback_count` (`div_ab_5g=36`, `pi_v4_5g=34`, `ldo_hv18=7`, `ctle_5g=6`, `slicer_5g=2`).
2. **Manual GUI spot-check & maintainer sign-off**: Open final sheets in native Xschem GUI (`Netlist -> Simulate`).
3. **External upstream items**:
   - [`why250/cktir#165`](https://github.com/why250/cktir/issues/165) (open): flat-SVS symmetric cell-array orbit pruning for the remaining `3/71` `serdes_sky130` files (ring VCO & SST top).
   - Upstream report to `StefanSchippers/xschem_sky130` for the `VM=@VM m=@VM` / `MF=@MF m=@MF` double-multiplication defect worked around in PR #91.
