# Milestone 2 / Gate G5 Live Xschem Verification Report (`main@456fffb`)

- **Date:** `2026-12-29`
- **Repository:** `why250/cktir-eda`
- **Baselines:**
  - `why250/cktir-eda`: `main@456fffb` (includes PR `#54` `ee4a3c4`, PR `#55` `a8ae65f`, PR `#56` `456fffb`)
  - `why250/cktir`: `main@d8d3788`
  - `why250/serdes_sky130`: `main@11171b5` (`docs/schematics/` 19 dual-engine core sheets)
- **Live Verification Environment:**
  - Remote host via `$CKTIR_OPEN_EDA_SSH`, `podman 5.6.0`
  - Image: `docker.io/hpretl/iic-osic-tools` (`2026.11`, image ID `f1b01a36803e`), `PDK_ROOT=/foss/pdks`, `sky130A`
  - Tools: `XSCHEM V3.4.8RC`, `ngspice-47`, Ghostscript `10.02.1`
  - Isolated temporary remote directories only (no existing host directories modified)
- **Gate G5 Status:** **Open / Pending** (`pi_v4_5g` subcircuits still have `28` isolated devices; full `12/12` `isolated_device_count == 0` sweep and final maintainer visual sign-off remain).

---

## 1. Fixes Landed in PRs `#54`–`#56`

| PR | Commit | Scope | Key Outcome |
|---|---|---|---|
| **#54** | `ee4a3c4` | `xschem_layout.py:finalize_xschem_port_taps_and_stubs`, `backend_xschem.py`, `plan_xschem_ports_and_wires` | Prevented `lab_pin` taps from touching foreign wire interiors (`ctle5g_tgate_s.sch`) and pushed boundary `ipin`/`opin`/`iopin` rails outside routed wire trunks (`pi_v4_5g`). Restored **`12/12` SVS equivalence**. |
| **#55** | `a8ae65f` | `xschem_layout.py:expand_xschem_plan_ink_spacing`, `_plan_outward_stub`, `backend_xschem.py` | Xschem-only same-row X spacing inflation (`>= 260` units, monotonically remapping upstream `wires`), longer MOSFET bulk `B` leader (`min_mult=3`), and `CKTIR_MOD_PARAMS` relocated below the bottom-left schematic envelope. Kept frozen `why250/cktir-flow` untouched. |
| **#56** | `456fffb` | `xschem_sym.py:render_xschem_rail_sym`, `xschem_extract.py`, `xschem_layout.py`, `xschem_readability.py` | Added clean-room textbook `cktir_vdd.sym` (upright T-bar) and `cktir_gnd.sym` (upright 3-bar ground, no `global=` override), split `signal_stub_ratio` from raw `stub_ratio`, added static `collision_count == 0` guard, preserved approved upstream non-rail signal wires (`outp_b`/`outn_b`, `vp`/`vn`), added MST pairwise fallback (`ac1n`), and added `isolated_device_count == 0` hard gate. |

---

## 2. Four Core Modules Live Verification (`main@456fffb`, `cktir_flow` `.geom.json`)

Executed against `why250/serdes_sky130/docs/schematics/cktir_flow` with `scripts/verify_serdes_native_xschem.py` (`--runtime podman --ssh-target "$CKTIR_OPEN_EDA_SSH"`):

| Block | Top Module | `xschem_rc` | `svs_equivalent` | `ngspice-47 .op` | `collision_count` | `isolated_device_count` | `wrapper_box_count` | `tier1_routed_ratio` | `signal_stub_ratio` | `raw stub_ratio` |
|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|
| **`ctle_5g`** | `serdes_rx_ctle_shunt_5g_w3_pdk` | `0` | `true` (35d) | **`true`** | **`0`** | **`0`** | **`0`** | **`1.000`** | **`0.2294`** | **`0.4043`** (`57/141`) |
| **`lc_vco_5g`** | `vco5g_lc_div2_oct_pdk` | `0` | `true` (192d) | — | **`0`** | **`0`** | **`0`** | **`0.950`** | **`0.4028`** | `0.5943` |
| **`slicer_5g`** | `serdes_rx_dt_slicer_5g` | `0` | `true` (67d) | **`true`** | **`0`** | **`0`** | **`0`** | `0.7286` | **`0.356`** | `0.5816` |
| **`pi_v4_5g`** | `serdes_rx_pi_4ph_iq_8ph` | `0` | `true` (962d) | — | **`0`** | **`28`** (`pi4_diff_rec.sch`: `0`) | **`0`** | `0.7347` | `0.5424` | `0.684` |

### Exact `ngspice-47` & `floor(...)` Check
- Inline single-MOS `ad`/`as`/`pd`/`ps` `floor(...)` expressions evaluate cleanly with `0` `floor` errors and `0` `error:` lines.
- `ctle_5g` (both engines during PR `#54` smoke) and `slicer_5g` / `cp_v5` all converge (`Total analysis time` reported).

### Remaining `28` Isolated Devices in `pi_v4_5g` Subcircuits (Open Follow-Up)
The core inspected page `pi4_diff_rec.sch` has **`0` isolated devices**. The project-wide gate flagged `28` remaining isolated devices inside subcircuits:
- `serdes_rx_octature_4to8_2p5g`: `csl0`, `csl1`, `csl2`
- `pi4_mixer8`: `cmix`
- `pi4_e_lock_ctrl`: `Mlpf_cap`, `Mlpf_rst`
- `pi4_clk_gate_lo`: `Mclmp`
- `pi4_clk_gate_hi`: `Mclmp`
- `pi4_diff_latch`: `Mkn1`, `Mkn2`, `Mkp1`, `Mkp2`, `Mrn`, `Mrp`, `Mtgp_n`, `Mtgp_pl`, `Mtgp_ps`
- `pi4_diff_latch_e`: `Mkn1`, `Mkn2`, `Mkp1`, `Mkp2`, `Mrn`, `Mrp`, `Mtgp_n`, `Mtgp_pl`, `Mtgp_ps`
- `pi4_slice_r`: `Mdn`, `Mdp`

---

## 3. Full `12/12` Scoreboard (PR `#56` commit `b0f6dc5`, prior to `94fe5fd` wire/MST fix)

> Full `12/12` sweep was captured on `b0f6dc5` (before the `94fe5fd` non-rail wire / MST fix improved `ctle_5g`, `lc_vco_5g`, `slicer_5g`, and `pi_v4_5g` above). Re-running the full `12/12` sweep with `isolated_device_count == 0` is queued as the next verification step.

| Block | `svs_equivalent` | `ngspice-47 .op` | `collision_count` | `wrapper_box_count` | `tier1_routed_ratio` | `raw stub_ratio` | `signal_stub_ratio` (`pwr` / `sig` / `real`) |
|---|---|---|---:|---:|---:|---:|---:|
| `lc_vco_5g` | `true` (192d) | — | `0` | `0` | `0.875` | `0.7143` | `0.5678` (`102` / `113` / `86`) |
| `sspd_5g` | `true` (66d) | — | `0` | `0` | `0.820` | `0.6505` | `0.3734` (`191` / `90` / `151`) |
| `div_ab_5g` | `true` (264d) | — | `0` | `0` | `0.8391` | `0.7171` | `0.5556` (`185` / `180` / `144`) |
| `pfd_5g` | `true` (112d) | — | `0` | `0` | `0.9455` | `0.5693` | `0.2375` (`201` / `62` / `199`) |
| `cp_v5` | `true` (73d) | `true` | `0` | `0` | `0.8205` | `0.5922` | `0.3505` (`115` / `68` / `126`) |
| `lf_5g` | `true` (43d) | — | `0` | `0` | `1.000` | `0.5205` | `0.1881` (`70` / `19` / `82`) |
| `ctle_5g` | `true` (35d) | `true` | `0` | `0` | `1.000` | `0.4779` | `0.3173` (`32` / `33` / `71`) |
| `pi_v4_5g` | `true` (962d) | — | `0` | `0` | `0.7264` | `0.7088` | `0.5753` (`423` / `531` / `392`) |
| `slicer_5g` | `true` (67d) | `true` | `0` | `0` | `0.700` | `0.7695` | `0.6265` (`103` / `104` / `62`) |
| `ldo_hv18` | `true` (210d) | — | `0` | `0` | `0.9688` | `0.6382` | `0.500` (`120` / `157` / `157`) |
| `tcoil_5g` | `true` (13d) | — | `0` | `0` | `1.000` | `0.2069` | `0.1154` (`3` / `3` / `23`) |
| `hs_esd_5g` | `true` (6d) | — | `0` | `0` | `1.000` | `0.1111` | `0.1111` (`0` / `2` / `16`) |

---

## 4. Clean-Room Note on `analog-canvas` `.icproj.json`

`serdes_rx_ctle_shunt_5g_pdk.icproj.json` contains `49` symbolic terminal-anchored `routes` (referencing `analog-canvas` internal symbol library IDs without explicit `net` names or endpoint `(x, y)` coordinates). `src/cktir_eda/icproj_geometry.py` intentionally skips these symbolic routes to uphold the repository's clean-room boundary (zero reverse-engineering of AGPL-3.0 `analog-canvas` symbol internals).

---

## 5. Archived Headless Xschem PNG Renders (`xschem print pdf` + `gs -r180`)

### 5.1 `serdes_rx_sa_comp_5g.sch` (`slicer_5g`, `main@456fffb`, `iso=0`)
![slicer_5g serdes_rx_sa_comp_5g](assets/m2_g5_456fffb/slicer_5g_serdes_rx_sa_comp_5g.png)

### 5.2 `vco5g_lc_core_oct_pdk.sch` (`lc_vco_5g`, `main@456fffb`, `iso=0`)
![lc_vco_5g vco5g_lc_core_oct_pdk](assets/m2_g5_456fffb/lc_vco_5g_vco5g_lc_core_oct_pdk.png)

### 5.3 `pi4_diff_rec.sch` (`pi_v4_5g`, `main@456fffb`, core page `iso=0`)
![pi_v4_5g pi4_diff_rec](assets/m2_g5_456fffb/pi_v4_5g_pi4_diff_rec.png)

### 5.4 `serdes_rx_ctle_shunt_5g_pdk.sch` (`ctle_5g`, `cktir_flow` `.geom.json`, `b0f6dc5` render; `94fe5fd` reaches `raw stub=0.4043`, `iso=0`)
![ctle_5g serdes_rx_ctle_shunt_5g_pdk](assets/m2_g5_456fffb/ctle_5g_serdes_rx_ctle_shunt_5g_pdk.png)

### 5.5 `serdes_rx_ctle_shunt_5g_pdk.sch` (`ctle_5g`, `analog-canvas` `.icproj.json`, PR `#54` `ee4a3c4` preview baseline)
![ctle_5g analog-canvas preview](assets/m2_g5_456fffb/ctle_5g_analog_canvas_pr54_preview.png)
