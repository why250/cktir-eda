# `cktir-eda` Pure-Fidelity Geometry Bridge Charter

- **Status:** Accepted (Drafted & Locked on `2026-12-29`)
- **PR Class:** `Docs` (follow-up implementation PRs `PR-1` through `PR-4` are `Milestone` / `Patch` PRs)
- **Repository:** `why250/cktir-eda`
- **Tri-Repo Baselines:**
  - `why250/cktir`: `main@cbfc8e6` (`v6.0.0`)
  - `why250/cktir-flow`: `main@656f334` (`v0.30.0`, Post-M18 Maintenance Mode)
  - `why250/cktir-eda`: `main@456fffb` (`#56` merged)
- **Scope:** Bridge layer translating approved coordinate-bearing `ModuleGeometryPlan v2` (`*.geom.json` from `cktir-flow` or `analog-canvas`) into native editable EDA schematics (primary target: **Xschem**; reusable across **KiCad** / **LTspice**).
- **Code Evidence Anchors:** `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch`, `src/cktir_eda/_eda_routing.py:reanchor_geometry_plan`, `src/cktir_eda/xschem_layout.py:plan_xschem_ports_and_wires`, `src/cktir_eda/xschem_layout.py:_scale_plan_wires`, `src/cktir_eda/xschem_layout.py:expand_xschem_plan_ink_spacing`, `src/cktir_eda/xschem_pdk.py:_GENERIC_PIN_OFFSETS`, `src/cktir_eda/xschem_readability.py:analyze_xschem_sheet`.
- **Reference Inspiration:** Clean-room architectural adaptation of SchIR OS's `geometry_binding` triad (`infer_pin_approach_axes` + `solve_optimal_device_origin` + `merge_and_reanchor_net_routes`).

---

## 1. Purpose & Core Definition: What "Pure-Fidelity" Means

> **`cktir-eda` is a high-fidelity geometry translator, never a second schematic layout engine.**

When an upstream compiler (`cktir-flow` `sketch/*.geom.json`) delivers an approved `ModuleGeometryPlan v2` containing complete `placements` and `wires`:

1. **Single Source of Visual Truth (SSOT):** The upstream geometry plan is authoritative — not a loose placement hint.
2. **No Silent Re-Layout:** `cktir-eda` must never silently discard upstream `plan_wires`, re-run a global router/placer, or distort column symmetry to compensate for symbol size mismatches.
3. **Degradation = Bridge Bug:** Any visual degradation between the approved upstream SVG/PNG and the native Xschem `.sch` output (broken wires, isolated devices, extra doglegs, colliding labels, shattered power rails) is classified as a **fidelity bug in `cktir-eda`**, fixed via coordinate alignment, endpoint re-anchoring, or display-layer decoupling.

---

## 2. Six Architectural Laws (Charter)

### Law 1 · Fixed 2x Uniform Scale + Zero Global Re-Layout
- Map upstream `10Z^2` (`cktir-flow` `sketch`) coordinates to Xschem's `20Z^2` / `10`-unit half-grid using a **fixed `2x` global uniform scale**, preserving the original visual aspect ratio (`~1:1` perceived proportions).
- Disable blind global X-stretching (`expand_xschem_plan_ink_spacing`) when complete upstream `wires` exist; resolve native symbol size mismatches strictly at the device-origin and pin-lead level (Law 2 & Law 3).
- Preserve D4 orientation symmetry (`R0`, `R90`, `R180`, `R270`, `MX`, `MY`, `MXR90`, `MYR90`) from the upstream plan.

### Law 2 · Pin-Approach Inference & Decoupled XY Zero-Jog Origin Solving
Because upstream symbols (`cktir-flow` `10Z^2`) and native Xschem/PDK symbols (`sky130`, `devices/*.sym`) differ non-proportionally (e.g., scaled MOS pins `(±40, ±40)` vs native `(±20, ±30)`, scaled passives `(0, ±40)` vs native `(0, ±30)`), naïve center-to-center placement breaks collinearity and invalidates `required_pts`.

Adopt the two-step clean-room solver:
1. **`infer_pin_approach_axes`**: From the first segment of each upstream wire attached to a pin, record `(axis, out_sign, first_seg_len)` where `axis` is `'H'` (horizontal entry/exit) or `'V'` (vertical entry/exit).
2. **`solve_optimal_device_origin`**: Solve `ox` and `oy` **independently** over exact pin-alignment candidates on the legal target grid, scored lexicographically by:
   1. `jog_cnt` (number of newly introduced bends; X locks `'V'` pins such as MOS `D/S` and vertical `R/C/L`; Y locks `'H'` pins such as MOS `G/B` and op-amp inputs/outputs);
   2. `cond_jog_err` (conduction-channel pin alignment error);
   3. `total_jog_err` (sum of transverse pin alignment errors);
   4. `overshoot_err` (heavy penalty when symbol expansion along the exit axis exceeds `first_seg_len`, preventing foldbacks);
   5. `off_major_cnt` / `node_off_grid` (grid legality);
   6. `stretch_err` / `center_err` (minimum displacement tie-breakers).

### Law 3 · Merge & Re-Anchor Routes Before Falling Back
Never drop an entire net's upstream wires just because a pin offset shifted by `10` or `20` units. Apply a 3-stage net-preserving pipeline:
1. **Collinear Merge:** Merge redundant degree-2 collinear splits at unprotected interior vertices (never merge across T-junctions, ports, or pins).
2. **Pin-Shift Re-Anchoring:** Given `pin_shifts: [(upstream_scaled_xy, native_actual_xy)]`, rewrite wire endpoints directly onto native symbol pins. If a residual 2D shift remains, insert a single orthogonal elbow respecting the original segment's dominant orientation (`was_horiz`).
3. **Foldback Collapse:** Collapse any 180° collinear hairpin caused by outward pin expansion crossing an adjacent bend.

**Fallback Policy (Local & Audited):** Only if a specific re-anchored segment still causes a **real foreign-net short or strict symbol-body crossing** after local re-anchoring may that **local connection** degrade to a stub — never discard the whole net silently. Every fallback must emit a structured warning and be counted by the fidelity gate.

### Law 4 · Simulation Attributes vs. Canvas Display Decoupling
- **Electrical Truth Intact:** Full PDK/SPICE parameters (`w`, `l`, `nf`, `ad`, `as`, `pd`, `ps`, `floor(...)` expressions, etc.) must remain intact on the instance / netlist so `xschem -n -s -q`, `1-WL SVS`, and `ngspice-47 .op` stay 100% equivalent.
- **Readable Canvas Text Only:** Long derived expressions (such as `ad/as/pd/ps` `floor(...)` or complex resistor ratios) must be kept out of visible schematic canvas labels. Render only concise primary parameters on canvas (e.g., `W/L/nf`, `R`/`C`, `name`) to eliminate text-over-wire and text-over-device clutter.

### Law 5 · Preserve Visual Rail Continuity & Clean Boundary Ports
- **Rail Continuity Default:** Preserve continuous upstream power/ground rails (`lock.rails` exported in `ModuleGeometryPlan.wires`) by default instead of shattering them into isolated `cktir_vdd.sym` / `cktir_gnd.sym` mushrooms per transistor. Allow local stubs for MOS bulk `B` pins and genuinely congested or long-span bias/control nets.
- **No Duplicate Port Clutter:** When an external port pin (`ipin`/`opin`/`iopin`) can connect directly without crossing obstacles, prefer direct connection over placing both an outer port symbol and a redundant inner `lab_pin`.

### Law 6 · Anti-False-Victory Fidelity Gates
In addition to existing electrical & structural gates (`1-WL SVS`, `collision_count == 0`, `isolated_device_count == 0`, `wrapper_box_count == 0`), enforce quantitative **translation-fidelity metrics** in `xschem_readability.py` and CI/live verification:

| Metric | Definition | Target |
|---|---|---|
| `upstream_wire_preserved_ratio` | Fraction of upstream `plan_wires` nets kept via re-anchoring (not dropped to `_route_orthogonal_clear` or stubs) | `>= 0.95` |
| `added_jog_count` | Extra orthogonal bends introduced relative to the upstream plan | Minimize (`-> 0`) |
| `reanchor_fallback_count` | Count of local segments degraded to stubs due to real short/box crossing | Tracked & audited (`-> 0`) |
| `label_collision_count` | Estimated canvas text bbox overlaps against foreign wires, bodies, or labels | `0` |
| `isolated_device_count` | Devices with signal stubs but zero continuous wires | `0` |

---

## 3. Clean-Room Implementation Roadmap (Aligned to Current Codebase)

1. **PR-1 (`geometry_reanchor.py` + `xschem_layout.py`):** Implement clean-room `infer_pin_approach_axes`, `solve_optimal_device_origin`, and `merge_and_reanchor_net_routes`; lock fixed `2x` scale when upstream `wires` exist; wire `upstream_wire_preserved_ratio`, `added_jog_count`, and `reanchor_fallback_count` into diagnostics.
2. **PR-2 (`xschem_pdk.py` + display templates):** Decouple simulation attributes (`ad/as/pd/ps` `floor(...)`) from visible canvas labels so only concise `W/L/nf`, `R/C`, and `name` appear on screen while preserving `ngspice-47` and `1-WL SVS` parity.
3. **PR-3 (`xschem_layout.py` rail & port fidelity):** Stop shattering `lock.rails` into per-pin power stubs (reserve stubs for MOS `B` and congested nets); reduce redundant outer `ipin`/`opin` + inner `lab_pin` duplication.
4. **PR-4 (`xschem_readability.py` + live 12/12 Gate G5 sweep):** Add `label_collision_count` and fidelity metrics to the verifier, clear remaining `pi_v4_5g` isolated devices, and re-run native `XSCHEM V3.4.8RC` + `ngspice-47` + PNG visual sign-off across all `12/12` `serdes_sky130` blocks.
