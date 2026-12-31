# `V1` Sign-Off Report — `iic-jku/TinyWhisper` (`IHP SG13G2`, Gates `G1`–`G4`)

> **Full Four-Gate Sign-Off (`G1 -> G2 -> G3 -> G4`) Completed in Strict Order.**
> Per `docs/ACCEPTANCE_STANDARD.md` §0, both `G2-A` (full `ModuleGeometryPlan v2` coverage across all 21 sheets, zero fallback grids, zero coordinate leakage) and `G2-B` (native `XSCHEM V3.4.8RC` + `sg13g2_pr` visual blind review vs. upstream human `.sch`) were **explicitly signed off by the maintainer** prior to running `G3` GUI testbench verification and `G4` 5-corner Tier A/B sign-off.

- **Date:** `2026-12-30`
- **Repository:** `why250/cktir-eda` (branch `fix/sg13g2-native-xschem-fidelity@c1a2ccd`, `origin/main@9f1a358` incl. PRs `#99`, `#100`)
- **Pinned Ecosystem Inputs:**
  - `why250/cktir@dd2a860` (`6.0.0`), `why250/cktir-flow@381e633` (`0.29.0`, frozen Post-M18)
  - **`V1`:** `iic-jku/TinyWhisper@fef492849a00dcef4131a521c1c025411b5aa68d` (Solderpad Hardware License v2.1; ephemeral fetch only, **zero files vendored**)
  - **Allowed Input (Strict Zero-Leakage):** `ihp130/macros/iqmod/netlist/schematic/{iqmod_mixer_magic.spice,iqmod_mfb_lpf_magic.spice}` only
  - **Post-Hoc Blind Reference:** `ihp130/macros/iqmod/schematic/xschem/*.sch` (never read during compilation/layout)
- **Live Verification Environment:**
  - Host: `ic-server` (`IC_Server`, `podman`), `docker.io/hpretl/iic-osic-tools:latest` (`2026.11`)
  - `PDK=ihp-sg13g2`, `PDK_ROOT=/foss/pdks`, `SPICE_USERINIT_DIR=/foss/pdks/ihp-sg13g2/libs.tech/ngspice`
  - Tools: `XSCHEM V3.4.8RC`, `ngspice-47`
- **Machine-Readable Artifact:** [`v1_tinywhisper_g2_g3_g4_signoff.json`](v1_tinywhisper_g2_g3_g4_signoff.json)
- **Reusable CI Workflow:** [`.github/workflows/g5-sg13g2-sim.yml`](../../.github/workflows/g5-sg13g2-sim.yml)

---

## 1. Repository Fixes Landed for Native `sg13g2_pr` Readability

In `src/cktir_eda/xschem_fidelity.py` (fully backward-compatible; `ruff check` PASS):
1. Added opt-in **`rail_style="symbol" | "label"`** (default `"symbol"` preserves existing `SKY130` test assertions for `cktir_vdd.sym`/`cktir_gnd.sym`). Under `rail_style="label"`, subcircuit `VDD`/`VSS` ports emit native `devices/iopin.sym` (once per port) / `devices/lab_pin.sym` labels with **zero** misleading earth-ground triangles (`cktir_gnd.sym`) or supply bars (`cktir_vdd.sym`).
2. Extended open-PDK MOS model-text bounding-box avoidance in `_resolve_bulk_tie_positions` from `sky130_fd_pr/` to `sg13g2_pr/` and `gf180mcu_fd_pr/`, fixed rotated `R90`/`R270` parameter-text Y-signs, and fixed `v_sign` handling under `rail_style="label"`.
3. Increased `header_y` clearance for `CKTIR_LIBS` (`code_shown.sym`) under `rail_style="label"` so vertical `VDD` port labels never graze the library block.

---

## 2. Gate `G1` & Gate `G2` (`G2-A` + `G2-B`) — Maintainer Signed Off (`21/21` Sheets)

| Metric | `iqmod_mixer` (8 sheets) | `iqmod_mfb_lpf` (13 sheets) |
| --- | :---: | :---: |
| `cktir_vdd.sym` / `cktir_gnd.sym` count | **`0`** | **`0`** |
| Native `xschem -n -s -q -x` | **`RC=0`** (top + all key sub-sheets) | **`RC=0`** (top + all 5 sub-sheet classes) |
| `#net` warnings / SPICE lines | **`0`** / `137` | **`0`** / `231` |
| Native `1-WL SVS` | **`EQUIVALENT`** (`116/116` dev, `30/30` net, `8` ports) | **`EQUIVALENT`** (`134/134` dev, `39/39` net, `7` ports) |
| `has_geom_digest` (`ModuleGeometryPlan v2`) | **`8/8`** | **`13/13`** |
| `min_upstream_wire_preserved_ratio` | **`1.0`** | **`1.0`** |
| `wrapper_box_count` | **`0`** | **`0`** |
| `collision_count` | **`0`** | **`0`** |
| `isolated_device_count` | **`0`** *(baseline: `2`)* | **`0`** *(baseline: `10`)* |
| `subckt_pin_mismatch_count` | **`0`** | **`0`** |
| `reanchor_fallback_count` | **`0`** | **`0`** |
| `tier1_routed_ratio` | **`1.0`** | **`0.9846`** (`12/13` at `1.0`) |
| `stub_ratio` / `signal_stub_ratio` | **`0.125`** / **`0.0079`** *(base: `0.756` / `0.5543`)* | **`0.1502`** / **`0.0388`** *(base: `0.7798` / `0.6433`)* |
| `label_collision_count` (static heuristic) | **`0`** *(baseline: `15`)* | **`4`** *(baseline: `28`; `hybrid_bm` only)* |
| Maintainer `G2-B` Blind Review | **SIGNED OFF** (`2026-12-30`) | **SIGNED OFF** (`2026-12-30`) |

> **Non-blocking cosmetic follow-up recorded transparently:** `iqmod_mfb_lpf_ota_core_hybrid_bm.sch` retains `label_collision_count=4` (tight vertical control/supply labels between the middle columns) and `iqmod_mfb_lpf.sch` has `footprint_nudge_count=2` (`XC1b`/`XC2b` staggered slightly above `XC1a`/`XC2a`). Accepted by maintainer as non-blocking for `G2-B` sign-off.

---

## 3. Gate `G3` — ERC-Clean Clickable GUI Testbenches (`2/2` PASS)

Exported via `src/cktir_eda/xschem_gui_tb.py:export_gui_tb` (`pdk="ihp_sg13g2"`) directly alongside the `G2`-signed-off `.sch`/`.sym` files and executed via `xschem -n -s -q -x` -> `ngspice -b`:

| GUI Testbench | `xschem_rc` | `#net` | `ngspice_rc` | Key Simulated Metrics (`tt`, `1.2 V`, `27 °C`) |
| --- | :---: | :---: | :---: | --- |
| `tb_iqmod_mixer_gui.sch` | **`0`** | **`0`** | **`0`** | `VRFP=0.682899 V`, `VRFN=4.277e-6 V`, `IDD=-43.39 nA` |
| `tb_iqmod_mfb_lpf_gui.sch` | **`0`** | **`0`** | **`0`** | `VOUTP=VOUTN=0.579238 V`, `IDD=-3.121 mA`, **`DC Gain=-0.477 dB`**, **`f_c(-3dB)=402.185 kHz`** *(design target: `400 kHz`)* |

---

## 4. Gate `G4` — Full 5-Corner Tier A & Tier B `ngspice-47` Parity (`20/20` PASS)

Executed against the **exact `G2`-signed-off native Xschem extracted netlists** with zero silent masking:

| Block | Tier | Corner | Result | `max |ΔV|` | `max |ΔI|%` | AC `max |ΔMag|` / `|ΔPhase|` | Business Metrics (`ext`) |
| --- | --- | :---: | :---: | :---: | :---: | :---: | --- |
| `iqmod_mixer` | Tier A (`ir`) | `tt/ss/ff/sf/fs` (`5/5`) | **PASS** | `0.00e+00 V` | `0.0000%` | — | OP converged |
| `iqmod_mixer` | Tier B (`raw`) | `tt/ss/ff/sf/fs` (`5/5`) | **PASS** | `0.00e+00 V` | `0.0000%` | — | OP converged |
| `iqmod_mfb_lpf` | Tier A (`ir`) | `tt/ss/ff/sf/fs` (`5/5`) | **PASS** | `0.00e+00 V` | `0.0000%` | `0.00e+00 dB` / `0.00e+00 deg` | `gain=-0.548..-0.465 dB`, `fc=379.8..449.9 kHz` |
| `iqmod_mfb_lpf` | Tier B (`raw`) | `tt` | **PASS** | `0.00e+00 V` | `0.0000%` | `1.00e-07 dB` / `0.00e+00 deg` | `gain=-0.477 dB`, `fc=402.2 kHz` |
| `iqmod_mfb_lpf` | Tier B (`raw`) | `ss` | **PASS** | `0.00e+00 V` | `0.0000%` | `1.00e-06 dB` / `0.00e+00 deg` | `gain=-0.548 dB`, `fc=379.8 kHz` |
| `iqmod_mfb_lpf` | Tier B (`raw`) | `ff` | **PASS** | `0.00e+00 V` | `0.0000%` | `1.00e-08 dB` / `0.00e+00 deg` | `gain=-0.493 dB`, `fc=449.9 kHz` |
| `iqmod_mfb_lpf` | Tier B (`raw`) | `sf` | **PASS** | `0.00e+00 V` | `0.0000%` | `1.00e-07 dB` / `0.00e+00 deg` | `gain=-0.465 dB`, `fc=402.5 kHz` |
| `iqmod_mfb_lpf` | Tier B (`raw`) | `fs` | **PASS** | `0.00e+00 V` | `0.0000%` | `1.00e-07 dB` / `0.00e+00 deg` | `gain=-0.493 dB`, `fc=400.9 kHz` |

**Result:** **`20/20` PASS** (`10/10` Tier A + `10/10` Tier B). **`V1` (`iic-jku/TinyWhisper`) is CLOSED across all 4 mandatory gates (`G1`–`G4`).**
