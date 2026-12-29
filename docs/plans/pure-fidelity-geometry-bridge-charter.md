# `cktir-eda` Pure-Fidelity Geometry Bridge Charter

- **Status:** Accepted (Architecture Locked on `2026-12-29`; Cross-EDA Layering Updated on `2026-12-29`)
- **PR Class:** `Docs` (follow-up implementation PRs `PR-1` through `PR-5` are `Milestone` / `Patch` PRs)
- **Repository:** `why250/cktir-eda`
- **Tri-Repo Baselines:**
  - `why250/cktir`: `main@cbfc8e6` (`v6.0.0`)
  - `why250/cktir-flow`: `main@15b3c90` (`v0.30.0`, Post-M18 Maintenance Mode + 19 approved SKY130 SerDes lockfiles)
  - `why250/cktir-eda`: `main@6ebfee3` (`#58` merged — Pure-Fidelity Geometry Bridge Charter v1)
- **Scope:** Cross-EDA bridge architecture separating an **EDA-agnostic pure-fidelity geometry kernel (`fidelity_bridge.py`)** from **thin EDA-specific backend adapters** translating approved coordinate-bearing `ModuleGeometryPlan v2` (`*.geom.json` from `cktir-flow` or equivalent upstream geometry) into native editable schematics (primary reference backend: **Xschem**; designed for direct reuse across **KiCad**, **LTspice**, **Cadence Virtuoso SKILL**, and **Keysight ADS AEL**).
- **Code Evidence Anchors:** `src/cktir_eda/_eda_routing.py:ModuleGeometryPlan`, `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch`, `src/cktir_eda/backend_xschem.py:XschemBackend.materialize`, `src/cktir_eda/backends_eda.py:KiCadBackend`, `src/cktir_eda/icproj_geometry.py:load_icproj_geometry_plans`, `src/cktir_eda/xschem_sym.py:render_xschem_sym`, `src/cktir_eda/xschem_layout.py:plan_xschem_ports_and_wires`, `src/cktir_eda/xschem_pdk.py:_GENERIC_PIN_OFFSETS`, `src/cktir_eda/xschem_readability.py:analyze_xschem_sheet`.
- **Reference Inspiration:** Clean-room architectural adaptation of SchIR OS's `geometry_binding` triad (`infer_pin_approach_axes` + `solve_optimal_device_origin` + `merge_and_reanchor_net_routes`), `transposed_side_pairs` / `convex_normal` / `_nudge_overlapping_footprints` edge-case safeguards, and declarative profile / digest-provenance patterns (`eda_domain_registry.py`, `schir_netlist_digest`), lifted into an EDA-agnostic kernel and extended with upstream-driven subcircuit symbol synthesis and direct semantic-attachment mapping.

---

## 1. Purpose & Core Contract: Cross-EDA Geometry-Required Pure-Fidelity Translator

> **`cktir-eda` is strictly a cross-EDA high-fidelity geometry translator — never a schematic layout engine.**

Live `XSCHEM V3.4.8RC` PNG inspection (`docs/reports/m2-live-xschem-g5-verification.md`) proved that mixing heuristic auto-layout/re-routing with upstream `.geom.json` translation causes structural visual degradation (shattered signal spines, stretched empty canvases, mismatched subcircuit boxes, floating port rails, and colliding PDK formula labels). Moreover, the underlying geometry-alignment problem (~70% of translation complexity: uniform coordinate scaling, native PDK pin-offset absorption, 3-stage wire re-anchoring, subcircuit box/pin synthesis, and semantic attachment normalization) is **identical across Xschem, KiCad, LTspice, Virtuoso, and ADS**.

Accordingly, `cktir-eda` locks the following **hard architectural boundaries**:

1. **Mandatory Upstream Geometry (No Auto-Layout Fallback):** Schematic materialization backends (`XschemBackend.materialize()` / `render_xschem_sch()`, and future fidelity backends) **require** an approved upstream geometry plan (`geometry_plan` / `geometry_source`). Importing a raw SPICE/CktIR netlist into a schematic editor without upstream geometry has no human-readability value and must **fail fast** with an actionable `ValueError` directing the user to generate an upstream schematic first (`cktir-flow` or `analog-canvas`).
2. **Single Source of Visual Truth (SSOT):** The upstream `.geom.json` (`elements`, `wires`, `rails`, `stubs`, `markers`, `implicit_ties`, `keepout`, `pins`, `orient`) is authoritative — never a loose hint.
3. **Two-Layer Cross-EDA Separation (Shared Kernel + Thin Backends):**
   - **Layer A — EDA-Agnostic Fidelity Kernel (`src/cktir_eda/fidelity_bridge.py`):** Owns all EDA-independent geometry math and auditing (`scale`/Y-axis transform, `infer_pin_approach_axes`, decoupled XY `solve_optimal_device_origin`, 3-stage `merge_and_reanchor_net_routes`, semantic attachment normalization, and `FidelityMetrics`). It communicates with any target EDA strictly through an **`EdaSymbolProfile`** protocol and outputs an immutable, target-space **`MaterializedSheetPlan`**.
   - **Layer B — Thin EDA Backend Adapters:** Each EDA implements `EdaSymbolProfile` (grid step, global scale, Y-axis convention, native PDK pin/bbox lookup, subcircuit symbol metadata) plus a thin serializer from `MaterializedSheetPlan`:
     - *File-emitting EDAs* (`xschem_fidelity.py`, future `kicad_fidelity.py`, `ltspice_fidelity.py`) emit native project/schematic/symbol files directly.
     - *Host-scripted / API-driven EDAs* (future Virtuoso SKILL/OpenAccess, Keysight ADS AEL) emit deterministic replay scripts or structured payloads from the exact same `MaterializedSheetPlan` for host-side execution.
4. **Degradation = Bridge Bug:** Any visual degradation between an approved upstream SVG/PNG and the native EDA schematic output (broken wires, isolated devices, extra doglegs, colliding labels, shattered rails, misoriented subcircuits) is a **fidelity bug in `cktir-eda`**, never a reason to re-run placement or global routing inside `cktir-eda`.

### Cross-EDA Responsibility Split

| Layer / Module | Owned Responsibilities | Target-EDA Coupling |
|---|---|---|
| `icproj_geometry.py` + `_eda_routing.py` | Parse `.geom.json` v2 / `.icproj.json` v93 into enriched `ModuleGeometryPlan` (`keepout`, `pins`, `pin_sides`, `stubs`, `rails`, `markers`, `implicit_ties`) | **None** (100% shared) |
| `fidelity_bridge.py` | `EdaSymbolProfile` protocol (incl. `major_grid`/`snap_grid`, `sanitize_net_name`), uniform scaling & axis mapping, `convex_normal` D4 tie-breaking, `infer_pin_approach_axes`, `solve_optimal_device_origin`, `transposed_side_pairs` handling, overlap-only footprint nudge, `merge_and_reanchor_net_routes`, semantic attachment normalization, `MaterializedSheetPlan` (incl. `net_name_map` & `source_geom_digest`), `FidelityMetrics` | **None** (100% shared via `EdaSymbolProfile`) |
| `xschem_fidelity.py` + `xschem_sym.py` + `xschem_pdk.py` | `XschemSymbolProfile` (`3x` scale, `major_grid=20`/`snap_grid=10`, `sky130_fd_pr/*.sym` pin lookup), `3x` subcircuit `.sym` writer, `.param` label hoisting, `source_geom_digest`/`cktir_version` header provenance, `.sch` text serialization | **Xschem only** (thin adapter) |
| Future `kicad_fidelity.py` / `ltspice_fidelity.py` / `virtuoso_skill.py` / `ads_ael.py` | Declarative per-EDA JSON/profile (`major_grid`/`snap_grid`, `y_axis_sign`, `sanitize_net_name`, native symbol pin table) + native file or SKILL/AEL script serializer | **Per-EDA only** (thin adapter) |

---

## 2. Seven Architectural Laws (Charter)

### Law 1 · Two-Layer Pure-Fidelity Pipeline (`fidelity_bridge.py` + Thin `xschem_fidelity.py`) & Removal of Heuristic Auto-Layout
- Replace the tangled `xschem_layout.py` heuristic hybrid with:
  1. **`src/cktir_eda/fidelity_bridge.py`**: the EDA-agnostic pure-fidelity geometry translation kernel (`EdaSymbolProfile` -> `MaterializedSheetPlan` + `FidelityMetrics`);
  2. **`src/cktir_eda/xschem_fidelity.py`**: the thin Xschem backend adapter implementing `XschemSymbolProfile` and serializing `MaterializedSheetPlan` into `.sch` files.
- **Delete** heuristic Xschem auto-layout fallback code (`expand_xschem_plan_ink_spacing`, `compact_geometry_plan_columns`, blind `_compute_grid_positions` placement, whole-sheet `_route_orthogonal_clear` / MST fallback, and detached boundary port-rail generators) once the pure-fidelity translator is live.
- Legacy raw-netlist unit tests and `plugin-check` fixtures will supply minimal valid `ModuleGeometryPlan v2` fixtures rather than keeping dead auto-layout paths alive.

### Law 2 · 100% Native PDK Symbols + Per-EDA Uniform Global Scale (Xschem `3x`)
- **100% Native PDK Symbols:** Render primitives strictly with native PDK/EDA symbols (for Xschem: `sky130_fd_pr/*.sym`, `devices/*.sym`) — zero custom display-wrapper `.sym` hacks for primitives.
- **Dual-Grid Contract (`major_grid` vs. `snap_grid`):** Every `EdaSymbolProfile` explicitly declares both `major_grid` (preferred placement/routing grid for manual editing) and `snap_grid` (finer legal pin half-grid), e.g., Xschem `(20, 10)` and KiCad `(2.54mm, 1.27mm)`. Placement and wires snap to `major_grid` whenever possible and drop to `snap_grid` only when required by native half-grid pins.
- **Per-EDA Uniform Global Scale (declared in `EdaSymbolProfile`):** Preserve exact `1:1` perceived aspect ratio and D4 orientation symmetry via a single uniform scale factor per target EDA:
  - **Xschem (`3x`):** Map upstream `10Z^2` coordinates (`cktir-flow` `sketch`) to Xschem's `10`-unit pin half-grid / `20`-unit major grid at a **fixed `3x` uniform global scale**. Native `sky130_fd_pr/*.sym` files embed fixed multi-line PDK annotations (`@name`, `@model`, `nf=`, `m x W/L`, `LVT`, `id=`, `gm=`), so `3x` gives ~50% more inter-device breathing room than `2x` without distorting column symmetry.
  - **Other EDAs:** Declare their native grid/scale in their own `EdaSymbolProfile` (e.g., KiCad `1.27mm`/`2.54mm`, LTspice `16px`, Virtuoso `0.0625in`, ADS `0.125in`) while sharing the exact same scaling and snapping pipeline.
- **Net-Name Sanitization & Bi-Directional Map:** `EdaSymbolProfile` exposes `sanitize_net_name(raw_net) -> str` to handle target-EDA rules (bus subscripts `<0>`/`[0]`, reserved `0` vs `GND`, `.`/`/` escaping). `MaterializedSheetPlan` retains `net_name_map` (logical ↔ native) so `1-WL SVS` round-trips never trigger false mismatches.

### Law 3 · Exact Subcircuit Symbol Synthesis from Upstream Geometry (`xschem_sym.py` + `EdaSymbolProfile`)
- Local subcircuit symbols are generated by `cktir-eda` itself. Never re-invent arbitrary rectangular boxes or pin orders when upstream geometry provides `elements[].keepout`, `elements[].pins`, and `elements[].pin_sides`.
- **Synthesize subcircuit symbol geometry directly from the scaled upstream `keepout` and `pins`**, and **honor subcircuit instance `orient`** (`R0`, `R90`, `R180`, `R270`, `MX`, `MY`, `MXR90`, `MYR90`) in instance emission (for Xschem: `C {sub.sym} x y rot mir` instead of hardcoding `0 0`).
- **Result:** Subcircuit pin coordinates match scaled upstream wires with **0 offset error and 0 jogs by construction** across every EDA that supports custom subcircuit symbols.

### Law 4 · EDA-Agnostic Pin-Approach Inference & Decoupled XY Zero-Jog Primitive Origin Solving
Because native PDK primitive symbols across EDA tools (e.g., Xschem `sky130_fd_pr/nfet_*.sym` at `(±20, ±30)`, Virtuoso/ADS PDK cells, KiCad/LTspice symbols) have fixed pin offsets that differ non-proportionally from scaled upstream `10Z^2` pins (`(±60, ±60)` at `3x`), naïve center-to-center placement breaks collinearity.

Implement the clean-room origin solver inside **`fidelity_bridge.py`** (parameterized by `EdaSymbolProfile` pin geometry and dual-grid rules):
0. **D4 Polarity / Convexity Tie-Breaking (`convex_normal`):** For geometrically symmetric two-terminal parts (e.g., inductors, coupled coils, diodes), pin coordinates alone cannot distinguish mirrored D4 poses. Preserve an optional `convex_normal` vector on `PlacedSymbolPlan` to break D4 orientation ties cleanly and prevent reversed inductor arcs or back-to-back coils.
1. **`infer_pin_approach_axes`**: From the first segment of each upstream wire attached to a pin, record `(axis, out_sign, first_seg_len)` where `axis` is `'H'` (horizontal entry/exit) or `'V'` (vertical entry/exit).
2. **`solve_optimal_device_origin`**: Solve `ox` and `oy` **independently** over exact pin-alignment candidates on the target EDA's dual grid (`major_grid` preferred, `snap_grid` fallback), scored lexicographically by:
   1. `jog_cnt` (newly introduced bends; X locks `'V'` conduction pins such as MOS `D/S` and vertical `R/C/L`; Y locks `'H'` pins such as MOS `G` and horizontal passives);
   2. `cond_jog_err` (conduction-channel pin alignment error);
   3. `total_jog_err` (sum of transverse pin alignment errors);
   4. `overshoot_err` (heavy penalty when symbol expansion along the exit axis exceeds `first_seg_len`, preventing foldbacks);
   5. `off_major_cnt` / `node_off_grid` (grid legality);
   6. `stretch_err` / `center_err` (minimum displacement tie-breakers).

### Law 5 · EDA-Agnostic Three-Stage Route Preservation (`merge_and_reanchor_net_routes`)
Never discard an entire net's upstream wires because a native primitive pin shifted by a few grid units. Apply a shared 3-stage net-preserving pipeline inside **`fidelity_bridge.py`** to all upstream `wires` and continuous `rails`:
1. **Collinear Merge:** Merge redundant degree-2 collinear splits at unprotected interior vertices (never merge across T-junctions, ports, or pins).
2. **Pin-Shift Re-Anchoring:** Given `pin_shifts: [(upstream_scaled_xy, native_actual_xy)]`, rewrite wire endpoints directly onto native symbol pins. If a residual 2D shift remains, insert a single orthogonal elbow respecting the original segment's dominant orientation (`was_horiz`).
3. **Foldback Collapse:** Collapse any 180° collinear hairpin caused by outward pin expansion crossing an adjacent bend.

**Edge-Case Safeguards (Zero Normal-Case Perturbation):**
- **Same-Side Transposed Pin Pairs (`transposed_side_pairs`):** When a native EDA symbol swaps the order of two pins on the same side relative to the upstream symbol (e.g., `CP/CN` on switches or `+/-` on op-amps/controlled sources), no D4 rotation can align both pins simultaneously. Detect these pairs explicitly, exclude them from naive `pin_shifts` (which would short/cross the wires), retract the original wire endpoints outward (`retracts`), and emit a clean two-track local swap.
- **Overlap-Only Footprint Nudge (`nudge_overlapping_footprints`):** Even under `3x` uniform scaling, rare oversized PDK primitives (e.g., `rfcmim`, `svaricap`, multi-pin switches) can overlap neighbors. Apply a minimal-L1 separation pass **strictly when actual bbox overlap is detected** (0-op on normal circuits), feed resulting deltas back into `pin_shifts`, and re-run `merge_and_reanchor_net_routes`.

**Fallback Policy (Local & Audited):** Only if a specific re-anchored segment still causes a **real foreign-net short or strict symbol-body crossing** after local re-anchoring may that **single local connection** degrade to a stub — never discard the whole net silently. Every fallback must emit a structured warning and be counted in `FidelityMetrics`.

### Law 6 · Direct 1:1 Mapping of Upstream Semantic Attachments (`stubs`, `rails`, `markers`, `implicit_ties`)
Normalize every visual primitive already computed in `.geom.json` inside `MaterializedSheetPlan` so each thin EDA adapter emits its native equivalent 1:1 instead of re-guessing them:
- **`stubs` -> Direct Port Symbols:** Place native port symbols (Xschem: `devices/ipin.sym` / `opin.sym` / `iopin.sym`; KiCad: hierarchical/global labels; Virtuoso: `ipin`/`opin`/`iopin`) directly at the scaled upstream stub tip with its matching leader wire, **eliminating detached floating boundary port rails and duplicate inner label clutter**.
- **`rails` -> Continuous Power/Ground Rails:** Emit continuous rail wires from `lock.rails` plus a single clean power/ground symbol per rail (do not shatter rails into per-transistor mushrooms).
- **`markers` -> Compact Local Rail Symbols:** Place a compact power/ground symbol directly at each upstream `markers[]` anchor (e.g., subcircuit power/ground pins).
- **`implicit_ties` -> Clean Local Bulk Ties:** Connect MOS bulk `B` pins listed in `implicit_ties` via a compact local power/ground tie directly at the bulk pin without polluting signal routing channels.

### Law 7 · Canvas Text Hygiene (`.param` Hoisting), Digest Provenance & Cross-EDA Anti-False-Victory Fidelity Gates
- **Concise Native PDK Labels:** Preserve 100% of electrical truth (`w`, `l`, `nf`, `ad/as/pd/ps` `floor(...)`, `res_high_po`/`cap_mim` dimensions) so netlist extraction (`xschem -n -s -q`, `1-WL SVS`, `ngspice-47 .op`) stays bit-for-bit equivalent, while hoisting long derived SPICE expressions into `.param` definitions (in `CKTIR_MOD_PARAMS`) or non-rendered attributes (or target-EDA visibility flags) so native canvas text stays short (`name`, `W/L/nf`, concise `R`/`C` parameter name) and never spans across neighboring devices or wires.
- **Source Digest Provenance:** Stamp `source_geom_digest` (SHA-256 of the upstream `.geom.json` module plan) and `cktir_version` into the target schematic header/properties (e.g., Xschem `K {cktir_geom_sha=... cktir_version=...}`), enabling instant detection of stale or hand-edited native sheets.
- **Cross-EDA Anti-False-Victory Fidelity Gates:** Compute `FidelityMetrics` centrally in `fidelity_bridge.py` and enforce them alongside electrical & structural gates (`1-WL SVS`, simulator `.op`, `collision_count == 0`, `wrapper_box_count == 0`) in `xschem_readability.py` and CI/live verification:

| Metric | Definition | Target |
|---|---|---|
| `upstream_wire_preserved_ratio` | Fraction of upstream `plan_wires` nets preserved via re-anchoring (zero whole-net drops) | `>= 0.95` |
| `subckt_pin_mismatch_count` | Count of subcircuit instance pins deviating from scaled upstream coordinates | `0` |
| `added_jog_count` | Extra orthogonal bends introduced relative to the upstream plan | Minimize (`-> 0`) |
| `reanchor_fallback_count` | Count of local segments degraded to stubs due to real short/box crossing | Tracked & audited (`-> 0`) |
| `transposed_pin_pair_count` | Count of same-side native pin reversals routed via `retracts` + two-track swap | Tracked & audited |
| `footprint_nudge_count` | Count of devices minimally nudged due to oversized native PDK bbox overlap | Tracked & audited (`-> 0`) |
| `label_collision_count` | Estimated canvas text bbox overlaps against foreign wires, bodies, or labels | `0` |
| `isolated_device_count` | Devices with signal stubs but zero continuous wires | `0` |

---

## 3. Clean-Room Implementation Roadmap (5 Scoped PRs + Future EDA Adapters)

1. **PR-1 (`icproj_geometry.py` + `xschem_sym.py`):** Extend `.geom.json` v2 loader to preserve rich upstream geometry (`keepout`, `pins`, `pin_sides`, `stubs`, `rails`, `markers`, `implicit_ties`); synthesize local subcircuit `.sym` files directly from `3x`-scaled upstream `keepout`/`pins` and honor subcircuit `orient` (`rot`/`mir`).
2. **PR-2 (`fidelity_bridge.py` + thin `xschem_fidelity.py`):** Implement the EDA-agnostic pure-fidelity kernel (`EdaSymbolProfile` with `major_grid`/`snap_grid` and `sanitize_net_name`, `MaterializedSheetPlan` with `net_name_map` and `source_geom_digest`, `FidelityMetrics`, `convex_normal` D4 tie-breaking, `infer_pin_approach_axes`, `solve_optimal_device_origin`, `transposed_side_pairs` + overlap-only `nudge_overlapping_footprints`, `merge_and_reanchor_net_routes`, semantic attachment normalization) in `src/cktir_eda/fidelity_bridge.py`, plus the thin Xschem adapter (`XschemSymbolProfile`, digest header stamping, `.sch` serializer) in `src/cktir_eda/xschem_fidelity.py`.
3. **PR-3 (`xschem_pdk.py` + `xschem_inline.py` `.param` hoisting):** Hoist long derived SPICE formulas (`ad/as/pd/ps` `floor(...)`, `res_high_po`/`cap_mim` expressions) into concise `.param` bindings / non-rendered attributes so native `sky130_fd_pr/*.sym` labels stay readable on canvas while preserving `1-WL SVS` and `ngspice-47 .op` parity.
4. **PR-4 (Retire Xschem Heuristic Auto-Layout & Unify Geometry Contract):** Enforce mandatory upstream geometry in `XschemBackend.materialize()` / `render_xschem_sch()` (fail fast with actionable `ValueError` when missing), remove dead Xschem heuristic auto-layout code (`expand_xschem_plan_ink_spacing`, `compact_geometry_plan_columns`, blind grid placer/router, floating boundary port rails), and migrate legacy tests to supply minimal `ModuleGeometryPlan v2` fixtures.
5. **PR-5 (`xschem_readability.py` + Live 12/12 Gate G5 Sign-Off):** Wire `FidelityMetrics` + `label_collision_count` into `xschem_readability.py` and `verify_serdes_native_xschem.py`, re-run native `XSCHEM V3.4.8RC` + `ngspice-47 .op` + headless PNG visual sign-off across all `12/12` `serdes_sky130` blocks, and close Gate `G5`.
6. **Future Thin Adapters (`PR-6+`, Out of Scope for Gate G5):** Upgrade `KiCadBackend` / `LTspiceBackend` and add host-scripted adapters (e.g., Cadence Virtuoso SKILL, Keysight ADS AEL) directly on top of `fidelity_bridge.py` using declarative per-EDA JSON profiles (avoiding scattered `if eda == ...` branches across registry/CLI/tests) plus each target's serializer.
