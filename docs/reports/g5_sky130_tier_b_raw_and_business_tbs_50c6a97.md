# Gate G5-B (Tier B) Live SKY130 Raw-Source & Business-Spec Sign-Off Report

> **Raw JSON archive:** [`g5_sky130_tier_b_raw_and_business_tbs_50c6a97.json`](g5_sky130_tier_b_raw_and_business_tbs_50c6a97.json)  
> **Canonical policy:** [`docs/ACCEPTANCE_STANDARD.md`](../ACCEPTANCE_STANDARD.md) (Rule 3: zero silent masking in Tier B)

This report archives **both waves** of Gate G5-B end-to-end live `ngspice-47` verification (`docker.io/hpretl/iic-osic-tools:latest`, `sky130A`), comparing **unmodified upstream `why250/serdes_sky130` `.spice` source netlists** directly against **Xschem-extracted `*.xschem.spice` netlists**.

---

## 1. Executive Summary

| Wave | Workflow / Mode | Commit | Result | Key Takeaway |
| --- | --- | --- | --- | --- |
| **Wave 1** | `g5-sky130-sim.yml` `--golden-mode raw` (`align=true` diagnostic) | `4663f7f` | **35/35** (5 corners) + **1/1** `div2_quad_5g` `tran` + `param_override` | `0 dB / 0° / 0 V / 0.000%` across `tt/ss/ff/sf/fs` (worst `1e-7 dB / 1e-8°` at `fs`); `div2_quad_5g` `max_dFreq=0.000%`, `dIQ <= 0.0182°` |
| **Wave 2 (Unmasked Tier B)** | `g5-sky130-business-tbs.yml` `tt`, `align_sky130_mos_defaults=false` | `50c6a97` | **6/7 PASS** (`29/31` metrics) | Honest native symbol-vs-raw delta on `pfd_5g` only (`+31.46 ps` UP / `+33.16 ps` DN, `net_pw = -1.70 ps`) |
| **Wave 2 (Aligned Diagnostic)** | `g5-sky130-business-tbs.yml` `tt`, `align_sky130_mos_defaults=true` | `50c6a97` | **7/7 PASS** (`31/31` metrics) | Full circuit-spec parity incl. free-running `5.27 GHz` LC-VCO + `/2` I/Q (`0.19 MHz / 0.16°`), `1.25 GHz` slicer, `250 MHz` PFD, `400 µA` CP, CTLE, LF, T-coil |

---

## 2. Real Silicon-Impacting Bug Caught & Fixed (`PR #91`, `50c6a97`)

Before PR #91, Wave 2 runs [`52692083779`](https://github.com/why250/cktir-eda/actions/runs/52692083779) (`align=false`, `4/7`) and [`52692111814`](https://github.com/why250/cktir-eda/actions/runs/52692111814) (`align=true`, `5/7`) exposed a major real-world mismatch on **`lc_vco_5g`** that was invisible to DC `.op` and 1-WL SVS:

- **Before fix (`52692111814`, `align=true`)**: Golden `5.27215 GHz / 2.69919 Vpp` vs. Extracted `4.60727 GHz / 1.74772 Vpp` (**-665 MHz / -12.6% frequency shift, -0.95 V swing drop**).
- **Root cause**:
  1. Upstream `StefanSchippers/xschem_sky130` symbols `cap_var_lvt.sym`, `cap_var_hvt.sym`, and `cap_mim_m3_1.sym` define `format="@spiceprefix@name @pinlist sky130_fd_pr__@model W=@W L=@L VM=@VM m=@VM"` (and `MF=@MF m=@MF` on MIM caps). Under `ngspice-47`, both the subcircuit multiplier (`VM`) and instance multiplier (`m`) multiply together (`6 × 6 = 36×` instead of `6×` varactor capacitance).
  2. `_append_extra_spice_params` in `src/cktir_eda/xschem_pdk.py` checked existing attribute keys case-sensitively, emitting lowercase `vm=` alongside uppercase `VM=`.
- **Fix (`50c6a97`, PR #91)**:
  - Deduplicate `_append_extra_spice_params` case-insensitively.
  - Skip duplicate `m`/`mult` on `sky130_fd_pr/cap_var_*` and `cap_mim_*` (mapping them cleanly to `VM`/`MF`).
  - Emit an instance-level `format=` override omitting the duplicate `m=@VM` / `m=@MF`.
  - Fix `cp_v5` business TB `ngspice-47` plot scoping (print vectors immediately after each `op`).
- **After fix (`52695441106`, `align=true`)**: `lc_vco_5g` jumped from `4.60727 GHz / 1.74772 Vpp` directly to **`5.27234 GHz / 2.69934 Vpp`** (delta **`+0.19 MHz` / `+0.0036%`**, **`+0.15 mV`**).

---

## 3. Wave 1 — Raw-Source 5-Corner & `div2_quad_5g` Tran (`4663f7f`, `align=true` diagnostic)

| Corner / Tier | Run URL | Result | Worst Observable Delta |
| --- | --- | --- | --- |
| `tt / auto` | [`52686152353`](https://github.com/why250/cktir-eda/actions/runs/52686152353) | **7/7** | `0 dB / 0°`, `0 V / 0.000%` |
| `ss / auto` | [`52686187877`](https://github.com/why250/cktir-eda/actions/runs/52686187877) | **7/7** | `0 dB / 0°`, `0 V / 0.000%` |
| `ff / auto` | [`52686217828`](https://github.com/why250/cktir-eda/actions/runs/52686217828) | **7/7** | `0 dB / 0°`, `0 V / 0.000%` |
| `sf / auto` | [`52686251005`](https://github.com/why250/cktir-eda/actions/runs/52686251005) | **7/7** | `0 dB / 2e-10°`, `0 V / 0.000%` |
| `fs / auto` | [`52686281009`](https://github.com/why250/cktir-eda/actions/runs/52686281009) | **7/7** | `1e-7 dB / 1e-8°`, `0 V / 0.000%` |
| `tt / tran` (`div2_quad_5g`) | [`52686321900`](https://github.com/why250/cktir-eda/actions/runs/52686321900) | **1/1** | Nominal: `max_dVpp=9.3e-5 V`, `max_dFreq=0.000%`, `dIQ=0.0182°`; Override (`wd=20,rlen=6.4`): `max_dVpp=2.474e-5 V`, `max_dFreq=0.000%`, `dIQ=0.00661°` |

---

## 4. Wave 2 — Real `serdes_sky130` Business-Spec Paired Testbenches (`tt`, `50c6a97`)

### 4.1 Aligned Diagnostic (`align_sky130_mos_defaults=true`, Run [`52695441106`](https://github.com/why250/cktir-eda/actions/runs/52695441106)) — **7/7 PASS (31/31 metrics)**

| Block | Top Module | Key Metrics (Golden vs. Extracted) | Max Error | Status |
| --- | --- | --- | --- | --- |
| `tcoil_5g` | `hs_tcoil_m5m4_em` | `S21@5G=-0.46927 dB`, `S21_LF=-0.35331 dB`, `S11_worst=-7.30819 dB`, `BW=10.0 GHz` | `0.00000` | PASS (`4/4`) |
| `ctle_5g` | `serdes_rx_ctle_shunt_5g_w3_pdk` | `gain_LF=-1.79479 dB`, `gain_2.5G=4.04123 dB`, `peaking=8.24402 dB`, `Idd=0.73185 mA`, `Vcm_out=1.60774 V` | `0.00000` | PASS (`5/5`) |
| `lf_5g` | `lf_5g_prog_pdk` | `Z@10k=117.77659 vs 117.77656 dBΩ`, `Z@10M=79.99865 dBΩ`, `spur@250M=-9.77412 dB` | `0.00003 dBΩ` | PASS (`3/3`) |
| `cp_v5` | `cp_5g_prog_pdk` | `i_up_ua=-395.623 µA`, `i_dn_ua=-395.648 µA`, `mismatch=0.00632%`, `i_leak_na=3e-5 vs 1e-5 nA` | `2e-5 nA` | PASS (`9/9`) |
| `pfd_5g` | `pfd_5g_prog_pdk` | `up_pw=275.26619 ps`, `dn_pw=186.66671 ps`, `net_pw=88.59949 ps` | `0.00000 ps` | PASS (`3/3`) |
| `slicer_5g` | `serdes_rx_dt_slicer_5g` | `accuracy=4/4 bits` (`+50/-50/+10/-10 mV`), `clk->q=1.56208 ps` | `0.00000 ps` | PASS (`2/2`) |
| `lc_vco_5g` | `vco5g_lc_div2_oct_pdk` | `f_VCO=5.27215 vs 5.27234 GHz`, `f_div2=2.63604 vs 2.63616 GHz`, `Vpp_VCO=2.69919 vs 2.69934 V`, `Vpp_div2=1.08605 vs 1.08620 V`, `I/Q=269.99957° vs 270.16260°` | `0.19 MHz / 0.163°` | PASS (`5/5`) |

### 4.2 Unmasked Tier B (`align_sky130_mos_defaults=false`, Run [`52695407473`](https://github.com/why250/cktir-eda/actions/runs/52695407473)) — **6/7 PASS (29/31 metrics)**

- **Passing unmasked (6/7):** `tcoil_5g` (`0.000`), `ctle_5g` (`max Δ=0.00074 dB`), `lf_5g` (`max Δ=0.0276 dBΩ`), `cp_v5` (`max Δ=0.00000 µA`, `mismatch=0.00632%`), `slicer_5g` (`4/4 bits`, `Δclk->q=0.00154 ps`), `lc_vco_5g` (`Δf_VCO=0.59 MHz`, `ΔVpp=0.88 mV`, `ΔI/Q=0.088°`).
- **Honest unmodified native symbol-vs-raw delta (1/7, Rule 3 transparency):**
  - `pfd_5g`: `up_pw_ps = 243.80881` (raw) vs `275.26619` (Xschem official symbol, **`+31.46 ps`**); `dn_pw_ps = 153.50705` (raw) vs `186.66671` (Xschem official symbol, **`+33.16 ps`**); `net_pw_ps = 90.30176` vs `88.59949` (`-1.70 ps`, PASS).
  - Cause: `analog/pll/pfd/spice/pfd_sc_prog.spice` omits all 10 `ad/as/pd/ps/nrd/nrs/sa/sb/sd/mult` MOS geometry parameters, whereas official `sky130_fd_pr` Xschem symbols populate them automatically, adding diffusion area/perimeter capacitance that slows the self-reset pulse by ~32 ps.

---

## 5. Known Notes & Follow-Ups

- `cp_v5` branch sign: `i_up` uses `-i(Vctrl)` which prints `-395.623 µA` (same sign as `i_dn = -395.648 µA`) on both Golden and Extracted sides identically; both magnitudes and `mismatch=0.00632%` match to 0.000%.
- Consider reporting the `VM=@VM m=@VM` / `MF=@MF m=@MF` double-multiplication defect upstream to `StefanSchippers/xschem_sky130`.
- `scripts/verify_serdes_native_xschem.py` still defaults `align_sky130_mos_defaults=bool(pdk_root)` in `--golden-mode raw`; making it explicitly opt-in will align `g5-sky130-sim.yml` strictly with Rule 3.
