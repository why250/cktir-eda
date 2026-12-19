# SG13G2 2.4 GHz LC-VCO FPLL Reference Comparison & `cktir-flow` Improvement Plan

> **Ecosystem Baselines:**
> - `why250/cktir@2694afe` (`benchmarks/external_rf/sources.json`, `docs/development-workflow.md`)
> - `why250/cktir-eda@b5d4044` (`scripts/build_pages_showcase.py`, `src/cktir_eda/xschem_extract.py`)
> - `why250/cktir-flow@d7d640a` (`src/cktir_flow/compiler.py`, `layer_a/box.py`, `layer_a/symbols.py`, `layer_b/p5_shunts.py`)
> - `why250/SG13G2_2.4GHz_LC_VCO_FPLL@dd4be9d` (`spice/*.spice`, `xschem/**/*.sch`, `UNSPECIFIED_DO_NOT_VENDOR`)
>
> **Classification:** Cross-repo `Milestone` plan (`cktir-eda` + `cktir-flow`).
> **Objective:** Add an automated side-by-side comparison showcase between human-drawn Xschem reference schematics in `why250/SG13G2_2.4GHz_LC_VCO_FPLL` and `cktir-flow` renderings compiled from coordinate-free SPICE netlists, and use the resulting defect/SVS audits to improve `cktir-flow` and `cktir-eda` generically without vendoring non-Apache upstream files into Git.

---

## 1. Phase 1 Measured Baseline & Code-Audited Gaps

Running `FlowSchematicCompiler(FlowConfig(theme="xschem"))` + `XschemFrontend` across the 8 schematic blocks of `why250/SG13G2_2.4GHz_LC_VCO_FPLL@dd4be9d` yields:

| Task ID | Top Module | Devices / Insts | Baseline Score | Hard-Gate / Defect Diagnostics |
|---|---|---:|---:|---|
| `sg13g2_charge_pump` | `CHARGE_PUMP` | `16` dev (`5` taps) | **`0.0`** (Tier 0) | `connectivity_opens=1` (`NW`), `off_grid_segs=7`, `wire_wire_crossings=6` |
| `sg13g2_loop_filter` | `LOOP_FILTER` | `6` dev (`2` taps) | `97.1` | `2` `ptap1` tap resistors cluttering filter |
| `sg13g2_phase_freq_det` | `PHASE_FREQ_DET` | `3` inst | `82.6` | `AR=3.23`, `tail_bend_excess=8`, `wire_wire_crossings=6` |
| `sg13g2_bandgap_ref` | `BANDGAP_REF` | `53` dev (`11` taps) | **`52.1`** | `wire_wire_crossings=28`, `wire_bends=95`, `text_crossings=4`, `off_grid_segs=6` |
| `sg13g2_lc_vco_noind` | `LC_VCO_NOIND` | `26` dev (`12` taps) | **`0.0`** (Tier 0) | `connectivity_opens=2` (`NW`, `SUB!`), `non_orthogonal_segs=4`, `VCTRL` pin missing on varactors (`CC2`/`CC3`) |
| `sg13g2_lc_vco` | `LC_VCO` | `26` dev + `1` inst (`12` taps) | **`0.0`** (Tier 0) | `connectivity_opens=2` (`NW`, `SUB!`), `non_orthogonal_segs=4`, `VCTRL` pin missing on varactors (`CC2`/`CC3`) |
| `sg13g2_pfd_cp_lf` | `PFD_CP_LF` | `3` inst | `93.3` | `AR=3.23`, `wire_wire_crossings=6` |
| `sg13g2_lc_vco_fpll` | `LC_VCO_FPLL` | `1` dev + `6` inst | `77.6` | `short_jog_stubs=9`, `wire_bends=33`, `wire_wire_crossings=12` |

### Root-Cause Gaps

| ID | Repo | Gap Area | Exact Code Evidence (`file:symbol`) | Target Standard |
|---|---|---|---|---|
| **G1** | `cktir-eda` | Real-world multi-line `.sch` & `sg13g2_pr` extraction failure | `src/cktir_eda/xschem_extract.py:_extract_xschem_module` (L89–124) scans line-by-line (dropping multi-line braced `C`/`N` records), misses bare `ipin.sym`/`vdd.sym`/`gnd.sym` symbols, and skips `sg13g2_pr/` + ancestor `.sym` lookups. | Brace-aware statement parser, bare port/supply symbol support, ancestor `.sym`/`.sch` lookup, and `sg13g2_pr` (`cap_rfcmim`, `sg13_svaricap`, `cap_cmim`, `rppd`) mapping. |
| **G2** | `cktir-eda` | Showcase only supports `sky130_serdes_5g` and lacks reference comparison view | `scripts/build_pages_showcase.py:_load_serdes_designs` (L345–376) and `scripts/_pages_html.py:render_index_html` (L280–295) only display SKY130 SerDes. | Generalize external RF loader for `sg13g2_2p4ghz_lc_vco_fpll`, add tool-free `.sch` reference SVG renderer + side-by-side comparison tab in `index.html`, cloned ephemerally in `.github/workflows/pages.yml`. |
| **G3** | `cktir-flow` | Parallel-folded single-pin nets trigger `connectivity_opens` (`score = 0.0`) & tap clutter | `layer_b/p4_parallel_fold.py:apply_parallel_fold_postprocess` (L287–297) expands folded pins onto a net that had only `1` visible pin in `work_mod`, leaving `0` wire/stub geometry in SVG (`NW`, `SUB!`). Substrate/well taps (`ntap1`/`ptap1`) also clutter analog cores. | Fix folded single-pin stub/tie closure and cleanly dock substrate/well tap devices into a dedicated tie strip while preserving 100% `1-WL SVS` & zero-trust connectivity. |
| **G4** | `cktir-flow` | Varactor `CTRL` (`VCTRL`) & RF passive pins dropped | `layer_a/box.py:build_device_box` (L276–290) and `layer_a/primitives.py:render_device_symbol` (L427–434) treat 3/4-pin varactors (`cap` with `CTRL`) as 2-pin `P`/`N` boxes, omitting `CTRL` (`missing_visible_pins > 0`). | Add 3-terminal varactor Box IR & vector symbol (`P`, `N`, `CTRL`) with full D4 orientation support so `VCTRL` routes physically and `missing_visible_pins == 0`. |
| **G5** | `cktir-flow` | Multi-device bandgap / RF readability | `BANDGAP_REF` (`53` devices, `28` crossings, `4` text crossings) & `LC_VCO` layout structure lag behind human reference schematics. | Combine tap isolation (`G3`), varactor support (`G4`), and clean symmetric / bandgap core routing to achieve `8/8` hard-gate pass and substantial score gains. |

---

## 2. Execution Matrix & Verification

| Slice | Repo | Fixes | Verification Target |
|---|---|---|---|
| **S1** | `cktir-eda` | G1, G2 | `ruff check src tests scripts`, `pytest -q`, offline + live `SG13G2` side-by-side Pages build |
| **S2** | `cktir-flow` | G3, G4, G5 | `ruff check src tests scripts`, full `cktir-flow` `pytest` suite (`0` regressions), `8/8` `SG13G2` hard-gate pass (`0` opens, `0` missing pins) |
| **S3** | `cktir-eda` + `cktir-flow` | Integration | Rebuild full showcase with improved `cktir-flow` and confirm before/after score improvements |

### Guardrails
- **Apache-2.0 cleanliness:** `SG13G2_2.4GHz_LC_VCO_FPLL` is never vendored into `cktir-eda` or `cktir-flow` Git; CI fetches it ephemerally into `_site` build workspace only.
- **No circuit-specific patches in `cktir-flow`:** All `cktir-flow` improvements operate strictly on generic graph topology, pin roles, and device primitives.
- **Module size budget:** Keep all Python source modules `<= 600` raw lines (`<= 560` in `cktir-flow/src/`).
