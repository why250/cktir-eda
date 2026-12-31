# Systematic Native Xschem Fidelity Architecture (5-Pillar Spec)

**Status:** Active Design Spec — Pillars 1, 2, and 4 landing in `why250/cktir-eda`  
**Motivation:** Side-by-side comparison of `cktir-flow` `sketch_sg13g2` SVG renders (`show_values=True`) vs. native `XSCHEM V3.4.8RC` (`sg13g2_pr`) renders for `V2` (`why250/SG13G2_2.4GHz_LC_VCO_FPLL`, 7 lockfile-backed modules) exposed systematic translation gaps rather than isolated circuit bugs.  
**Guardrail:** Never patch individual benchmarks or push aesthetic changes into frozen `why250/cktir-flow`.

---

## 1. Root Causes Identified From Side-by-Side Comparison

| Observed Failure | Affected Modules | Architectural Root Cause |
| --- | --- | --- |
| Straight `x1 -> x2 -> x3` wires became bent jogs; `subckt_pin_mismatch_count=16` | `PFD_CP_LF` | `cktir_flow.sketch.lock_to_geometry_plan` strips `is_instance`, `module_name`, and `pin_sides`, so `extract_subcircuit_symbol_geometry` returned empty and `xschem_sym.py` fell back to a generic direction-sorted rectangle. |
| Literal `/ @m` emitted by `sg13g2_pr/rppd.sym` `lvs_format` | `PFD_CP_LF` (`LOOP_FILTER`) | No `.sym` contract check verifies that every `@param` token referenced in `format=`/`lvs_format=` has an emitted attribute default (e.g., `m=1`). |
| Dangling vertical `VDD`/`VSS` stubs and `subckt_pin_mismatch_count=13` | `PHASE_FREQ_DET` | PDK stdcells pass `VDD`/`VSS` via instance attributes, not drawn pins, yet `fidelity_bridge.py` treated all lockfile supply pins as physical pins. |
| Symmetric rows/tap banks staggered into staircases (`nudge=20, fb=20`) | `BANDGAP_REF`, `LC_VCO`, `CHARGE_PUMP` | `nudge_overlapping_footprints` shifts single colliding devices instead of inserting uniform row/column whitespace channels; text bboxes are estimated by scattered heuristics. |
| 14-char meter strings (`w=1.72499477e-04`) overflow tap banks | `CHARGE_PUMP`, `LC_VCO`, `BANDGAP_REF` | `format_ihp_tcleval_geom` expands display width to satisfy `tcleval` without compact formatting or channel slack; upstream `cktir-flow` itself also overlaps text when `show_values=True`. |

---

## 2. Five Orthogonal Pillars

### Pillar 1 — Unified `SymGeometryContract` (`src/cktir_eda/xschem_sym_contract.py`)
Parse real Xschem `.sym` files (with lightweight static fallback tables when `$PDK_ROOT` is absent in CI):
* `pin_offsets` & `pin_dirs` from `B 5` boxes.
* `ink_bbox` from symbol graphics (`L`, `B 4`, `A`, `P`).
* `format_str`, `lvs_format_str`, `template_defaults`, and `required_params` (`@token` references excluding Xschem built-ins such as `@name`, `@pinlist`, `@symname`, `@spiceprefix`, `@model`, `@value`).
* Enforce required `@param` defaults during symbol emission (eliminates `/ @m` bugs by construction across all PDKs).

### Pillar 2 — Upstream-Faithful Subcircuit Symbol Synthesis (`xschem_sym_upstream.py`)
* Accept `design=` in `extract_subcircuit_symbol_geometry(geometry_plans, design=design)` so instances are recovered even when `lock_to_geometry_plan` omits `is_instance` / `module_name`.
* Infer `pin_sides` geometrically from `local_pins` vs. `local_keepout` whenever absent, preserving upstream side assignment and relative pin order on a snapped Xschem grid.

### Pillar 3 — Global Row/Column Channel Expansion *(Phase 2 follow-up)*
* Replace single-device `nudge_overlapping_footprints` as the primary spacing solver with uniform X/Y channel expansion driven by Pillar 1's real ink + orientation-aware text bboxes.
* Keep collinear rows, symmetric differential pairs, and tap banks aligned with zero added jogs.

### Pillar 4 — First-Class `virtual_attr_pins` & Subcircuit Supply Style (`fidelity_types.py`, `fidelity_bridge.py`, `xschem_fidelity.py`)
* Add `virtual_attr_pins: frozenset[str]` to `NativeSymbolMetrics` for template-attribute-bound supply pins (e.g., `sg13g2_stdcell` `VDD`/`VSS`).
* Exclude `virtual_attr_pins` from `subckt_pin_mismatch_count`, suppress rail-tap vertical stubs and markers targeting them at the source in `fidelity_bridge.py` (removing ad-hoc filtering from `xschem_fidelity.py`).
* Standardize `rail_style="label"` for hierarchical subcircuit sheets where supplies are module ports (`VDD:B`, `VSS:B`, `GND:B`). Keep `rail_style="symbol"` opt-in for legacy SKY130 tests.

### Pillar 5 — Parameter Display Hygiene & Lockfile Guard *(Phase 2 follow-up)*
* Compact parameter display for IHP `tcleval` devices (`ntap1`/`ptap1`/`cap_cmim`/`cap_rfcmim`) while preserving `<= 1e-8` geometry accuracy.
* Surface explicit warnings/errors on stale-net lockfiles (e.g., `LOOP_FILTER.geom.json` `net2` vs. `OUT`) instead of silently mutating nets.

---

## 3. Rollout & Verification Matrix

1. **This increment (Pillars 1, 2, 4):**
   * `xschem_sym_contract.py` + `rppd`/`rhigh`/`rsil` `@m` contract enforcement in `xschem_pdk.py`.
   * `extract_subcircuit_symbol_geometry(..., design=design)` + geometric `pin_sides` inference.
   * `virtual_attr_pins` in `NativeSymbolMetrics` / `fidelity_bridge.py` / `xschem_fidelity.py`.
   * Unit tests + live `IC_Server` `XSCHEM V3.4.8RC` + `1-WL SVS` re-verification on `V2` (7 modules) and `V1` regression (`iqmod_mixer`, `iqmod_mfb_lpf`).
2. **Next increment (Pillars 3, 5):**
   * Global channel expansion replacing per-device nudge, compact `tcleval` display, and `DSM_N_FREQ_DIV` `G2-A` lockfile for top-level `LC_VCO_FPLL`.
