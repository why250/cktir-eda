# Pre-Gate IHP SG13G2 Bridge Smoke Report (`V1` `TinyWhisper` & `V2` `SG13G2_2.4GHz_LC_VCO_FPLL`)

> [!WARNING]
> **Pre-Gate Electrical/CLI Smoke Only — Gate 2 (Human Readability) NOT Passed.**
> Per `docs/ACCEPTANCE_STANDARD.md` §0, neither `V1` nor `V2` is stage-signed-off yet:
> - **`V1` (`TinyWhisper`)** used `_build_minimal_xschem_plans` fallback grids (no approved `ModuleGeometryPlan v2` lockfiles) — **`G2-A` / `G2-B` NOT started**.
> - **`V2` (`SG13G2_2.4GHz_LC_VCO_FPLL`)** lacks `.geom.json` lockfiles for child subcircuits and failed maintainer visual inspection in native Xschem (`sg13g2_pr` ink-bounds & layout polish pending) — **`G2-A` partial / `G2-B` BLOCKED**.
> - The results below prove only **PDK symbol mapping, native CLI extraction (`G1` pre-check), and electrical simulation bridge parity** and must NOT be treated as Gate 2 or Gate 4 sign-off.

- **Date:** `2026-12-30`
- **Repository:** `why250/cktir-eda` (base `main@052cb75`, local branch `fix/sg13g2-native-xschem-fidelity` + `cap_rfcmim`/`cap_cmim` ngspice model fix in `src/cktir_eda/xschem_pdk.py` & `src/cktir_eda/xschem_extract.py`)
- **Pinned Ecosystem Inputs:**
  - `why250/cktir@dd2a860`, `why250/cktir-flow@381e633` (`benchmarks/sketch_sg13g2/*.geom.json`)
  - **`V1`:** `iic-jku/TinyWhisper@fef492849a00dcef4131a521c1c025411b5aa68d` (Solderpad Hardware License v2.1; ephemeral fetch, zero files vendored)
  - **`V2`:** `why250/SG13G2_2.4GHz_LC_VCO_FPLL@dd4be9d` (`spice/*.spice`)
- **Live Verification Environment:**
  - Host: `ic-server` (`IC_Server`, RHEL 9.7, `podman`), isolated temp directories `/tmp/cktir_v1_tinywhisper` and `/tmp/cktir_pr96_live`
  - Image: `docker.io/hpretl/iic-osic-tools:latest` (`2026.11`), `PDK=ihp-sg13g2`, `PDK_ROOT=/foss/pdks`, `SPICE_USERINIT_DIR=/foss/pdks/ihp-sg13g2/libs.tech/ngspice`
  - Tools: `XSCHEM V3.4.8RC`, `ngspice-47` (KLU, OSDI `psp103` / `r3_cmc` / `mosvar`)

---

## 1. Real PDK Bug Caught & Fixed Live

Live `ngspice-47` caught a real model-name mismatch in `sg13g2_pr/cap_rfcmim.sym`:
- Magic LVS netlists write `rfcmim`, whereas IHP SG13G2 `capacitors_mod.lib:88` defines `.subckt cap_rfcmim PLUS MINUS bn` (and `capacitors_mod.lib:64` defines `.subckt cap_cmim PLUS MINUS`).
- **Fix:** Normalize `sym_model` to `cap_rfcmim` / `cap_cmim` in `src/cktir_eda/xschem_pdk.py:resolve_xschem_device_symbol`, with matching SVS alias normalization in `src/cktir_eda/xschem_extract.py:_norm_design_for_xschem_svs`, and added regression assertion in `tests/test_sg13g2_xschem_fidelity.py`.
- **Verification:** `ruff check src tests` PASS; `pytest -q tests/test_sg13g2_xschem_fidelity.py tests/test_xschem_pdk_and_serdes.py tests/test_eda_backends.py tests/test_pr5_fidelity_metrics_g5.py` -> `47 passed`.

---

## 2. `V1` — `iic-jku/TinyWhisper@fef4928` (`IHP SG13G2`, `Set A` Warm-Up)

| Block | Modules | Native `xschem -n -s -q -x` | Native `1-WL SVS` | `ngspice-47` 5-Corner Tier B (`tt/ss/ff/sf/fs`, raw vs ext) |
| --- | :---: | :---: | :---: | --- |
| `iqmod_mixer` | `8` | `rc=0`, `137` lines, `#net=0` | `EQUIVALENT` (`116/116` dev, `30/30` net, `8` ports) | **5/5 PASS**: `dV=0.00e+00`, `ΔI=0.0000%` |
| `iqmod_mfb_lpf` | `13` | `rc=0`, `231` lines, `#net=0` | `EQUIVALENT` (`134/134` dev, `39/39` net, `7` ports) | **5/5 PASS** (`.op` + AC `100 Hz..100 MHz`, `61` pts): `dV=0.00e+00`, `ΔI=0.0000%`, `max_dMag <= 1.000e-06 dB`, `max_dPhase = 0.000e+00 deg` |

**Result:** **10/10** live 5-corner pairs PASS with unmodified `*_magic.spice`. Blind side-by-side readability comparison vs. original `TinyWhisper` `.sch` and reusable `g5-sg13g2-sim.yml` CI workflow remain open.

---

## 3. `V2` — `why250/SG13G2_2.4GHz_LC_VCO_FPLL@dd4be9d` (`IHP SG13G2`, `Set A` Tier-1 Gold)

> **Transparency Note (Tier B Magic-LVS-to-ngspice Shim):** Upstream `spice/*.spice` files are Magic/Netgen LVS netlists (`M`/`R`/`C`/`D` prefixes, `$SUB=SUB! $[rppd]`, bare `rfcmim`). Only mechanical syntax prefix/token translation (plus `.include 4nH_INDUCTOR.spice` and `sg13g2_stdcell.spice`/`DSM_N_FREQ_DIV.spice` on the `raw` side) was applied so `ngspice-47` could parse them; **zero electrical parameters were edited**.

### 3.1 Native `XSCHEM V3.4.8RC` Extraction & `1-WL SVS` (`8/8`)

| Block | `xschem -n -s -q -x` | `#net` | Flattened Devs / Nets (Raw vs Native) | SVS Note |
| --- | :---: | :---: | :---: | --- |
| `BANDGAP_REF` | `rc=0` | `0` | `53/53` · `34/34` | Only `$SUB` annotation vs native 3rd pin `SUB!` |
| `CHARGE_PUMP` | `rc=0` | `0` | `16/16` · `15/15` | **EQUIVALENT** |
| `LOOP_FILTER` | `rc=0` | `0` | `6/6` · `5/5` | Only `$SUB` annotation vs native 3rd pin `SUB!` |
| `PHASE_FREQ_DET` | `rc=0` | `0` | `72/72` · `41/41` | **EQUIVALENT** |
| `PFD_CP_LF` | `rc=0` | `0` | `94/94` · `52/52` | Only `$SUB` annotation vs native 3rd pin `SUB!` |
| `LC_VCO_NOIND` | `rc=0` | `0` | `26/26` · `14/14` | **EQUIVALENT** |
| `LC_VCO` | `rc=0` | `0` | `26/26` · `14/14` | **EQUIVALENT** |
| `LC_VCO_FPLL` | `rc=0` | `0` | `2,422/2,422` · `946/946` | Only `$SUB` annotation vs native 3rd pin `SUB!` |

### 3.2 Live `ngspice-47` 5-Corner Tier B Parity (`tt/ss/ff/sf/fs`)

- **40/40** pairs executed cleanly (`rc=0` on both `raw` and `ext`); **39/40** passed directly unseeded, and the single `PFD_CP_LF [sf]` discrepancy (`VCTRL: 0.01049 vs 1.19999`) was proven to be a `sg13g2_dfrbp_2` power-on bistable DC state: with identical `.nodeset v(xdut.up)=1.2 v(xdut.dn)=1.2 v(vctrl)=0.6` and `1 MΩ` bleed, both `raw` and `ext` converged identically to **`VCTRL=1.69346e-06 V`**, **`VCP=1.78289e-06 V`**, **`IDD=-8.69591e-05 A`** (`0.0000%` delta).
- `LOOP_FILTER` AC `1 kHz..1 GHz` (`61` pts): **`max_dMag=0.000e+00 dB`, `max_dPhase=0.000e+00 deg`** across all 5 corners.
- `BANDGAP_REF` `.op`: `dV=0.00e+00`, `ΔI <= 0.0008%` across all 5 corners (`VBGR=0.60229 V` at `tt`, `0.62424 V` at `ss`, `0.56873 V` at `ff`).
- `LC_VCO_FPLL` (`2,422` devs) `.op`: `dV <= 2.00e-06 V`, `ΔI <= 0.0025%` across all 5 corners.

### 3.3 Live `LC_VCO` Free-Running `2.4 GHz` Transient Parity (`tt`, `VCTRL=0.6 V`, `30 ns`)

| Metric | Raw | Native Xschem Extracted | Delta | Gate Threshold | Status |
| --- | :---: | :---: | :---: | :---: | :---: |
| `f_osc` | `2.422575 GHz` | `2.423514 GHz` | `0.0388%` | `<= 0.1%` | **PASS** |
| `V_pp` (`FOUT`) | `1.23480 V` | `1.23493 V` | `1.34e-04 V` | `<= 1.0 mV` | **PASS** |

---

## 4. `V4a` (`GF180MCU`) Readiness Check

Confirmed installed inside the same `iic-osic-tools:2026.11` container on `ic-server`:
- Symbols: `/foss/pdks/gf180mcuD/libs.tech/xschem/symbols/{nfet_03v3,pfet_03v3,nfet_03v3_dss,pfet_03v3_dss}.sym`
- Models: `/foss/pdks/gf180mcuD/libs.tech/ngspice/{design.ngspice,sm141064.spice}` (`typical`, `ff`, `nfet_03v3_t`, `pfet_03v3_t`)

---

## 5. Open Items (Including Manual Checks Needed)

1. **Manual GUI Spot-Check (User):**
   - `V0` (`serdes_sky130`): open exported Xschem sheet(s) in GUI and spot-check `Netlist -> Simulate`.
   - `V1` (`TinyWhisper`) & `V2` (`SG13G2_2.4GHz_LC_VCO_FPLL`): visually inspect `/tmp/cktir_pr96_live/LC_VCO/LC_VCO.sch` and `LC_VCO_FPLL/LC_VCO_FPLL.sch` in Xschem GUI (drill-down with `e`, confirm `sg13_svaricap` / `cap_rfcmim` / `rppd` symbols render cleanly) and blind-compare vs. upstream `.sch`.
2. **Automated Follow-Ups:**
   - Package reusable `g5-sg13g2-sim.yml` CI workflow + real `V2` business TBs (`BANDGAP_REF` temp sweep, `CHARGE_PUMP` `I_UP/I_DN` sweep, `PFD_CP_LF` dynamic ramp, `LC_VCO` `K_VCO`).
   - Run `V3` (`SKY130_OpAmp`, `sky130_sw_ip__por`, `SAR_ADC_12bit`) and `V4a` (`GF180MCU` inverter smoke).
   - Coordinate final `git commit` / PR once the concurrent `fidelity_bridge.py` / `fidelity_routes.py` refactor in the working tree completes.
