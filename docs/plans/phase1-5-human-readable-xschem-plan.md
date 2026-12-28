# Phase 1.5 Plan Gate: True Human-Readable Xschem Schematics (`G-READ`)

- **Status:** `Approved for Slice 1 + Slice 2 Execution (Slice 3 Locked: A vs C)`
- **Last updated:** `2026-12-28`
- **Repository:** `why250/cktir-eda`
- **Tri-Repo + Benchmark Baselines:**
  - `why250/cktir`: `main@d8d3788` (`v6.0.0`; `#163`, `#164`, `#166` merged — `Analog LLVM/CIRCT` niche map, 3 differentiated product pillars, Dual-Channel `ModuleGeometryPlan v2`, `ΔE`/`ΔM`/`ΔT` subspace PR review; `0` open PRs)
  - `why250/cktir-flow`: `main@dded720` (`v0.30.0` + M18; `#238`–`#240` merged — **strictly frozen Post-M18 Maintenance Mode**, enforced by `tests/test_packaging_hygiene.py`; `0` open PRs)
  - `why250/cktir-eda`: `main@85121ca` (`#40`–`#49` merged — PR `#49` Gate `G4` electrical baseline landed)
  - `why250/serdes_sky130`: `main@70d2101`
- **Strategic Policy:** [`why250/cktir/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention`](https://github.com/why250/cktir/blob/main/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention)
- **Runtime Verification:** `docker.io/hpretl/iic-osic-tools` (digest `sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380`, `XSCHEM V3.4.8RC`, `ngspice-47` KLU, `PDK_ROOT=/foss/pdks`, `sky130A`, Ghostscript `/usr/bin/gs` for PDF-to-PNG rasterization) — pass any remote SSH alias via `$CKTIR_OPEN_EDA_SSH` at runtime only; never commit private hostnames, IPs, proxies, or credentials.

---

## 1. Current Verified State & Honest Gap (Why `G5` Is NOT Done Yet)

### What IS Verified (`Gate G4` Electrical Baseline — PR `#49`)
- **Native `xschem -n -s -q` extraction (`rc=0`) + full `1-WL SVS`:** `12/12` `why250/serdes_sky130` blocks PASS (`2,043` flattened devices incl. `962`-dev `pi_v4_5g`, `264`-dev `div_ab_5g`, `210`-dev `ldo_hv18`).
- **Native `ngspice-47` `.op` convergence:** `3/3` representative blocks PASS (`ctle_5g`, `slicer_5g`, `cp_v5`).
- **Headless drill-down & unbound-symbol check:** `12/12` PASS (`0` missing-symbol red boxes, `0` `XX` double-prefixed refs).

### Live `ctle_5g` Baseline Snapshot (Measured on `main@85121ca` Before Slice 1 + Slice 2)
Executed with `scripts/verify_serdes_native_xschem.py --blocks ctle_5g --sim-blocks ctle_5g --runtime podman --ssh-target $CKTIR_OPEN_EDA_SSH`:
- **Electrical result:** `xschem_rc=0`, `svs_equivalent=true` (`EQUIVALENT (35 devices, 24 nets, 9 root ports)`), `ngspice_ok=true`, `g5_drilldown_ok=true`, `g5_svg_ok=true`, `g5_issues=[]`.
- **Per-sheet readability baseline (`8` sheets):**

| Sheet | Total `N` lines | `lab_pin` stubs (`stub_N`) | Real wires (`real_N`) | Wrapper boxes | Component X columns |
|---|---:|---:|---:|---:|---|
| `serdes_rx_ctle_shunt_5g_pdk.sch` | 65 | 62 | 3 | **6** | `[440, 920, 1400, 1880, 2360]` (`480` pitch) |
| `ctle5g_inv_s.sch` | 8 | 8 | 0 | **2** | `[440, 920]` |
| `ctle5g_tgate_s.sch` | 8 | 8 | 0 | **2** | `[440, 920]` |
| `rx_ctle_ind_6n5_pdk.sch` | 28 | 28 | 0 | 0 | `[1880]` |
| `serdes_rx_ctle_shunt_5g_w3_pdk.sch` | 9 | 9 | 0 | 0 | `[440]` |
| `serdes_nfet.sch` | 4 | 4 | 0 | 0 | `[440]` |
| `serdes_nfet_lvt.sch` | 4 | 4 | 0 | 0 | `[440]` |
| `serdes_pfet.sch` | 4 | 4 | 0 | 0 | `[440]` |
| **Total (`ctle_5g`, 8 sheets)** | **130** | **127 (`97.7%`)** | **3 (`2.3%`)** | **10** | — |

- **Confirmed visual defects from `xschem print pdf` + `gs` PNG renders:**
  1. `serdes_rx_ctle_shunt_5g_pdk.sch` renders as 5 rigid columns (`480`-unit pitch) with only `3` real wires and `6` green wrapper boxes (`Xip`, `Xin`, `Xtp`, `Xtn`, `Xtie0`, `Xtie1`); `ctle5g_inv_s` and `ctle5g_tgate_s` add `4` more (`10` total).
  2. `@symname` (`(-half_w + 10, -half_h + 10)`) collides directly with the top `vdd`/`vss` pin label (`y = -half_h + 8`) on rectangular subcircuit symbols (`serdes_rx_ctle_shunt_5g_pdk`, `ctle5g_tgate_s`, `rx_ctle_ind_6n5_pdk`, `serdes_nfet*`).
  3. Left/right boundary `ipin`/`opin` rails sit only `3 * grid_step` (`60` units) from the placed bounding box, colliding directly with outward `lab_pin` text labels `20` units out on both `ctle_top` (`inp`, `inn`, `vbias`, `eq0`, `eq1`, `outp`, `outn`) and `ctle_inner` (e.g., `inp`/`inn`/`vbias`/`eq0`/`eq1`).
  4. Minor cosmetic item: `CKTIR_PARAMS` / `CKTIR_MOD_PARAMS` at `(-240, -220)` slightly touches the printed top-left sheet filename header in `ctle_top` PDF output.

### What FAILED Manual Visual Review (`Gate G5` — Why Phase 1.5 Exists)
Electrical SVS passes even when every pin uses a disconnected `lab_pin.sym` name stub. Opening the real generated schematics in Xschem GUI revealed **3 concrete root causes** that make the current output unreadable to humans:

1. **99% `lab_pin` stubs, 1% real signal wires (`max_wire_span` scaling bug):**
   - Measured across all `122` sheets of the `12` `serdes_sky130` blocks: **`4,083` total `N` lines, `4,034` (`99%`) `lab_pin.sym` stubs, only `49` (`1%`) real signal wires** (`div_ab_5g`, `slicer_5g`, `tcoil_5g`: **`0` real wires**; `ctle_5g`: **`3` real wires across `8` sheets**).
   - Root cause: `cktir-flow` `auto_sketch` placed `serdes_rx_ctle_shunt_5g_pdk` columns at `x = [220, 460, 700, 940, 1180]` (`240`-unit pitch). After `2x` scaling onto the Xschem `20`-unit grid, adjacent columns sit **`480` units apart**, exceeding the unscaled `max_wire_span = 320.0` cutoff in `src/cktir_eda/xschem_layout.py:plan_xschem_ports_and_wires`, turning nearly every Tier-1 signal net into a `20`-unit stub.
2. **No LLM layout & no inner subcircuit sketch used:**
   - `scripts/verify_serdes_native_xschem.py` invoked zero-LLM `auto_sketch` (`FlowSchematicCompiler().compile_geometry(..., use_cktir_semantics=True)`), producing a flat `5x4` grid rather than an analog differential topology.
   - `why250/cktir-flow/benchmarks/sketch_serdes_sky130/serdes_rx_ctle_shunt_5g_w3_pdk.sketch.json` only wraps the single top-level `Xw3` symbol box — the inner core `serdes_rx_ctle_shunt_5g_pdk` has never been LLM-sketched.
3. **Single-MOS wrapper `subckt`s render as giant green boxes:**
   - `serdes_sky130` wraps individual SKY130 MOSFETs inside 1-device subcircuits (`serdes_nfet_lvt`, `serdes_nfet`, `serdes_pfet`) to share `ad/as/pd/ps` formulas. As a result, `ctle_inner` renders the input diff pair (`Xip`/`Xin`), tail sources (`Xtp`/`Xtn`), and discharge ties (`Xtie0`/`Xtie1`) as 6 large rectangular boxes instead of transistor symbols.
4. **Two minor cosmetic text overlaps** observed in rasterized Xschem PNGs (`ctle_top`, `slicer_top`):
   - `@symname` slightly overlaps the top `vdd` pin label on rectangular subcircuit symbols (`src/cktir_eda/xschem_sym.py`).
   - Boundary `ipin`/`opin` labels sit too close to outward `lab_pin` text (`src/cktir_eda/xschem_layout.py`).

---

## 2. True Definition of Done (No False Victory Allowed)

Phase 1.5 passes **only** when ALL 5 conditions hold simultaneously:

1. **Real Signal Continuity:** `Tier-1` signal nets stay continuously wired (`tier1_routed_ratio >= 80%`, `stub_ratio <= 45%` on representative analog core sheets: `ctle_5g`, `slicer_5g`, `tcoil_5g`, `lc_vco_5g`). Only rails, bulk ties, clocks, and long-span Tier-3 bias/control nets become stubs.
2. **Zero Single-Device Wrapper Boxes:** Single-device passthrough subcircuits (`serdes_nfet`, `serdes_nfet_lvt`, `serdes_pfet`, etc.) expand into native `sky130_fd_pr/{nfet,pfet}_*.sym` transistor symbols (`wrapper_box_count == 0`).
3. **Classic Analog Topology Readability:** Differential pairs symmetric, inputs on left, tail sources below, loads above, power on top / ground below; `0` missing-symbol red boxes, `0` `@symname`/`vdd` collisions, `0` `ipin`/`lab_pin` collisions.
4. **Zero Electrical Regression:** `12/12` `XSCHEM V3.4.8RC` `rc=0` + `1-WL SVS` + `3/3` `ngspice-47` `.op` convergence remain green.
5. **Human Visual Sign-Off (Sole Final Authority):** Maintainer inspects real Xschem GUI / PNG output and confirms the circuit is immediately readable. Until then, status remains `Pending Visual Sign-off`.

---

## 3. Execution Slices (Prove on `ctle_5g` First, Then Scale to 12/12)

| Slice | Target Files (`why250/cktir-eda`) | Scope | Acceptance Check |
|---|---|---|---|
| **Slice 1** *(Restore solid wires & compact spacing)* | `src/cktir_eda/xschem_layout.py`, `src/cktir_eda/xschem_sym.py`, `src/cktir_eda/backend_xschem.py`, `tests/test_phase1_xschem_layout.py` | Stop hard-truncating `Tier-1` nets at `max_wire_span = 320.0` (restrict span cutoff to `Tier-3` / high-fanout bias/control nets, scaled with `grid_step`); compact over-expanded column spacing; fix `@symname`/`vdd` and `ipin`/`lab_pin` label overlaps. | `ctle_5g` `stub_ratio` drops sharply from `97.7%`; real obstacle-free solid wires appear between stages; `0` label overlaps. |
| **Slice 2** *(Inline single-MOS wrapper subcircuits)* | `src/cktir_eda/xschem_inline.py` (new helper), `src/cktir_eda/backend_xschem.py`, unit tests | Add default `inline_single_device_wrappers: bool = True` pass collapsing 1-device, 0-instance passthrough subcircuits (`serdes_nfet`, `serdes_nfet_lvt`, `serdes_pfet`, `serdes_pfet_lvt`) with parameter substitution (`w/l/nf/ad/as/pd/ps`) directly into native `sky130_fd_pr/*.sym` symbols while preserving `1-WL SVS` and `ngspice-47` OP. | `ctle_5g` `wrapper_box_count` drops from `10 -> 0` (`6 -> 0` on `serdes_rx_ctle_shunt_5g_pdk`, `2 -> 0` on `ctle5g_inv_s`, `2 -> 0` on `ctle5g_tgate_s`) with `1-WL SVS` and `.op` PASS. |
| **Slice 3** *(`ctle_5g` side-by-side layout shootout — **A vs C**)* | `scripts/verify_serdes_native_xschem.py` + local `analog-canvas` | Render the inlined `serdes_rx_ctle_shunt_5g_pdk` core through the exact same repaired `XschemBackend` from 2 layout sources and output real Xschem PNGs side-by-side for maintainer selection: **(A)** `cktir-flow` `auto_sketch`; **(C)** external `analog-canvas` Channel B -> `.icproj.json` -> `icproj_geometry.py`. **(B)** `cktir-flow --llm` is skipped for now (no LLM API key configured). | Maintainer visually picks the winning primary layout workflow based on real Xschem PNGs. |
| **Slice 4** *(Lock anti-false-victory gate & scale to 12/12)* | `scripts/verify_serdes_native_xschem.py`, `docs/ROADMAP.md` | Print and enforce `tier1_routed_ratio`, `stub_ratio`, and `wrapper_box_count` in the verifier report (fail hard on `99%` stubs), apply the winning Slice 3 workflow across all `12/12` `serdes_sky130` blocks, and verify `12/12` `XSCHEM V3.4.8RC` + `3/3` `ngspice-47` OP + PNG spot-checks. | Full `12/12` pass with real readability metrics and maintainer visual sign-off. |

### 3.1 Cloud-Sandbox Implementation Spec for Slice 1 + Slice 2 (`ctle_5g` Only)

1. **Slice 1 — Wire continuity & label clearance:**
   - `src/cktir_eda/xschem_layout.py:plan_xschem_ports_and_wires`:
     - Currently applies unscaled `max_wire_span: float = 320.0` to *all* nets (including `Tier-1` signal nets). Because upstream `cktir-flow` uses `grid_step = 10.0` (`2x` scale onto Xschem `20`-unit grid), adjacent columns sit `480` units apart (`> 320.0`), turning `127/130` (`97.7%`) `N` lines across `ctle_5g` into stubs.
     - Fix: apply span truncation only to `Tier-3` / high-fanout bias/control nets (scaled with `scale` / `grid_step`), keeping `Tier-1` signal nets routed with obstacle avoidance (`_route_orthogonal_clear` / `_scale_plan_wires`).
     - Boundary rails currently sit at `left_x = env_x_min - 3 * grid_step` (`-60`) and `right_x = env_x_max + 3 * grid_step` (`+60`), colliding directly with outward `lab_pin` text labels `20` units out. Push rails outward enough to clear the widest outward `lab_pin` label on that side (e.g., compute label clearance dynamically instead of fixed `3 * grid_step`).
     - **Existing test update required:** `tests/test_phase1_xschem_layout.py` (`test_public_api_contract_and_dataclasses` and `test_tier3_and_long_span_nets_truncated_to_stubs`) currently asserts that `vout` with `span = 360 > 320` becomes a stub; update tests cleanly to lock the new Tier-1 vs Tier-3 contract.
   - `src/cktir_eda/xschem_sym.py:render_xschem_sym`:
     - Currently places `@symname` at `(-half_w + 10, -half_h + 10)` and top `vdd`/`vss` pin label at `(px - max(8, len(pname) * 3), -half_h + 8)`. Move `@symname` clear of the top rail label zone (e.g., vertically below top pin labels or outside the box where no pin sits) so long names like `serdes_rx_ctle_shunt_5g_pdk` never collide with top pins.
   - `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch`:
     - Compact over-expanded column spacing when upstream `geometry_plan` places columns at `480`-unit scaled pitch (without modifying frozen `why250/cktir-flow`).
     - Minor cleanup (optional in Slice 1): nudge `CKTIR_PARAMS` / `CKTIR_MOD_PARAMS` (`-240, -220`) slightly down/right so Xschem's printed top-left sheet filename header does not touch `CKTIR_PARAMS` in PDF output.
2. **Slice 2 — Single-device wrapper inlining:**
   - Add `src/cktir_eda/xschem_inline.py` (or helper invoked by `XschemBackend.materialize` / `render_xschem_sch`) controlled by `inline_single_device_wrappers: bool = True`.
   - Collapse any `Module` with `len(devices) == 1`, `len(instances) == 0`, matching pin passthrough (`serdes_nfet`, `serdes_nfet_lvt`, `serdes_pfet`, `serdes_pfet_lvt` from `sky130_primitives.spice` / `sky130_pfet_lvt.spice`), substituting instance `param_bindings` into device parameters (`w`, `l`, `nf`, `ad`, `as`, `pd`, `ps`) and omitting the unreferenced wrapper `.sym`/`.sch` sheets.
   - **Live-EDA risk to handle carefully:** `sky130_primitives.spice` defines `ad={floor((nf+1)/2)*(w/nf)*0.29}`, `as={floor((nf+2)/2)*(w/nf)*0.29}`, `pd={2*floor((nf+1)/2)*(w/nf+0.29)}`, `ps={2*floor((nf+2)/2)*(w/nf+0.29)}`. Ensure parameter substitution preserves valid braced expressions and Tcl escaping (`fmt_xschem_attr`) so both `xschem -n -s -q` and `ngspice-47` `.op` evaluate cleanly.
   - **Readability metrics contract (report on `ctle_5g`):** count per-sheet and total `N` lines, `stub_N` (endpoints matching `devices/lab_pin.sym`), `real_N = N - stub_N`, `stub_ratio`, `tier1_routed_ratio`, and `wrapper_box_count` (instances referencing single-MOS wrapper `.sym` files).

### 3.2 Strict Division of Work (Cloud Sandbox vs Live Verification Host)

| Environment | Responsibilities |
|---|---|
| **Cloud Sandbox / GitHub Actions CI** *(Pure Python, no PDK/Xschem needed)* | Implement Slice 1 + Slice 2 PR on `why250/cktir-eda`; add/update unit tests; run `ruff check src tests`, `pytest -q`, `cktir plugin-check xschem examples/diff_stage.ckt.json`, and `tests/test_doc_drift.py`; pass all required PR CI checks. |
| **Live Verification Host** *(`$CKTIR_OPEN_EDA_SSH`, `podman` + `iic-osic-tools` via isolated `tar-over-SSH` temp dirs)* | Pull the pushed Slice 1 + Slice 2 branch and run `scripts/verify_serdes_native_xschem.py --blocks ctle_5g --sim-blocks ctle_5g`: native `xschem -n -s -q`, `1-WL SVS`, `ngspice-47 .op` (specifically verifying `ad/as/pd/ps` `floor(...)` expression evaluation), readability metric delta vs baseline (`97.7%` stub / `10` wrappers), and `xschem print pdf` + `gs` PNG before/after visual review. Never touch existing legacy clones on the host. |

---

## 4. Locked Decisions & Deferred Follow-Ups

1. **Slice 3 Shootout Scope (CONFIRMED):** Compare **A vs C** (`auto_sketch` vs `analog-canvas` `.icproj.json`). Skip **B** (`cktir-flow --llm`) for now since no LLM API key is configured on the live verification host.
2. **Execution Boundary (CONFIRMED):** Pure-Python code changes, `ruff`, `pytest`, and CI run in the cloud sandbox / GitHub Actions; the live host runs only `xschem` / `ngspice` / PDF-to-PNG verification in isolated `tar-over-SSH` temp directories.
3. **Deferred Follow-Ups (Do NOT Start Early):**
   - `why250/cktir#165` (`svs.py` symmetric cell-array orbit pruning for the last `3/71` slow flattened SVS designs: `vco_ring4_r6`, `clock_frontend_r6q`, `tx_sst_top_5g_v6`).
   - **Phase 2+:** Cross-PDK electrical-preserving `gm/Id` re-sizing (`SKY130 <-> IHP SG13G2 <-> GF180MCU`) and Spectre/CDL de-gauging — strictly blocked until Phase 1.5 closes.
   - **Frozen:** `why250/cktir-flow` stays in Post-M18 Maintenance Mode (zero `M19+` feature PRs).

---

## 5. Quick Bootstrap Checklist (For Cloud Sandbox & Live Host)

1. Align sibling repos on `main`: `why250/cktir@d8d3788`, `why250/cktir-flow@dded720` (frozen), `why250/cktir-eda@85121ca`, and `why250/serdes_sky130@70d2101`.
2. **Cloud sandbox:** Branch from `why250/cktir-eda@main`, implement **Slice 1 + Slice 2** per Section 3.1 (target `ctle_5g` only first), run `ruff check src tests` and `pytest -q`, push branch, and ensure CI passes green.
3. **Live verification host:** Pull that branch and run `scripts/verify_serdes_native_xschem.py --blocks ctle_5g --sim-blocks ctle_5g --runtime podman --ssh-target $CKTIR_OPEN_EDA_SSH`, then compare metrics and PNGs against the Section 1 baseline snapshot.
