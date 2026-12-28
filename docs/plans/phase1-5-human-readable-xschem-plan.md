# Phase 1.5 Plan Gate: True Human-Readable Xschem Schematics (`G-READ`)

- **Status:** `Plan Gate — Pending Visual Route Selection (A/B/C) & Slice Execution`
- **Last updated:** `2026-12-28`
- **Repository:** `why250/cktir-eda`
- **Tri-Repo Baselines:**
  - `why250/cktir`: `main@d8d3788` (`v6.0.0`; `#163`, `#164`, `#166` merged — `Analog LLVM/CIRCT` niche map, 3 differentiated product pillars, Dual-Channel `ModuleGeometryPlan v2`, `ΔE`/`ΔM`/`ΔT` subspace PR review; `0` open PRs)
  - `why250/cktir-flow`: `main@dded720` (`v0.30.0` + M18; `#238`–`#240` merged — **strictly frozen Post-M18 Maintenance Mode**, enforced by `tests/test_packaging_hygiene.py`; `0` open PRs)
  - `why250/cktir-eda`: `main@b7fafc1` (`#40`–`#48` merged) + PR `#49` (`fix/phase1-live-g4-g5-native-xschem-signoff`, Gate `G4` electrical baseline)
- **Strategic Policy:** [`why250/cktir/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention`](https://github.com/why250/cktir/blob/main/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention)
- **Runtime Verification:** `docker.io/hpretl/iic-osic-tools:2026.11` (`XSCHEM V3.4.8RC`, `ngspice-47`, `PDK_ROOT=/foss/pdks`, `sky130A`) — pass any remote SSH alias via `$CKTIR_OPEN_EDA_SSH` at runtime only; never commit private hostnames, IPs, proxies, or credentials.

---

## 1. Current Verified State & Honest Gap (Why `G5` Is NOT Done Yet)

### What IS Verified (`Gate G4` Electrical Baseline — PR `#49`)
- **Native `xschem -n -s -q` extraction (`rc=0`) + full `1-WL SVS`:** `12/12` `why250/serdes_sky130` blocks PASS (`2,043` flattened devices incl. `962`-dev `pi_v4_5g`, `264`-dev `div_ab_5g`, `210`-dev `ldo_hv18`).
- **Native `ngspice-47` `.op` convergence:** `3/3` representative blocks PASS (`ctle_5g`, `slicer_5g`, `cp_v5`).
- **Headless drill-down & unbound-symbol check:** `12/12` PASS (`0` missing-symbol red boxes, `0` `XX` double-prefixed refs).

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
| **Slice 1** *(Restore solid wires & compact spacing)* | `src/cktir_eda/xschem_layout.py`, `src/cktir_eda/xschem_sym.py`, `src/cktir_eda/backend_xschem.py` | Stop hard-truncating `Tier-1` nets at `max_wire_span = 320.0` (restrict span cutoff to `Tier-3` / high-fanout bias/control nets, scaled with `grid_step`); compact over-expanded column spacing; fix `@symname`/`vdd` and `ipin`/`lab_pin` label overlaps. | `ctle_5g` `stub_ratio` drops sharply from `98%`; real obstacle-free solid wires appear between stages; `0` label overlaps. |
| **Slice 2** *(Inline single-MOS wrapper subcircuits)* | `src/cktir_eda/backend_xschem.py` (or tiny new helper module `src/cktir_eda/xschem_inline.py`) | Add opt-in/default `inline_single_device_wrappers=True` pass collapsing 1-device, 0-instance passthrough subcircuits (`serdes_nfet`, `serdes_nfet_lvt`, `serdes_pfet`) with parameter substitution (`w/l/nf/ad/as/pd/ps`) directly into native `sky130_fd_pr/*.sym` symbols while preserving `1-WL SVS`. | `ctle_inner` renders real MOSFET symbols for `Xip`/`Xin`/`Xtp`/`Xtn`/`Xtie0`/`Xtie1` (`wrapper_box_count == 0`) with `1-WL SVS` PASS. |
| **Slice 3** *(`ctle_5g` side-by-side layout shootout)* | `scripts/verify_serdes_native_xschem.py` + local `analog-canvas` (optional) | Render the inlined `serdes_rx_ctle_shunt_5g_pdk` core through the exact same repaired `XschemBackend` from up to 3 layout sources and output real Xschem PNGs side-by-side for maintainer selection: **(A)** `cktir-flow` `auto_sketch`; **(B)** existing `cktir-flow --llm` (`*.geom.json` lockfile, if LLM API key configured); **(C)** external `analog-canvas` Channel B -> `.icproj.json` -> `icproj_geometry.py`. | Maintainer visually picks the winning primary layout workflow based on real Xschem PNGs. |
| **Slice 4** *(Lock anti-false-victory gate & scale to 12/12)* | `scripts/verify_serdes_native_xschem.py`, `docs/ROADMAP.md` | Print and enforce `tier1_routed_ratio`, `stub_ratio`, and `wrapper_box_count` in the verifier report (fail hard on `99%` stubs), apply the winning Slice 3 workflow across all `12/12` `serdes_sky130` blocks, and verify `12/12` `XSCHEM V3.4.8RC` + `3/3` `ngspice-47` OP + PNG spot-checks. | Full `12/12` pass with real readability metrics and maintainer visual sign-off. |

---

## 4. Open Decisions Before Coding on the New Machine

1. **Slice 3 Shootout Scope:** Compare all three (**A `auto_sketch` vs B `cktir-flow --llm` vs C `analog-canvas` `.icproj.json`**) or skip B and compare **A vs C** first (no LLM API key needed)?
2. **Deferred Follow-Ups (Do NOT Start Early):**
   - `why250/cktir#165` (`svs.py` symmetric cell-array orbit pruning for the last `3/71` slow flattened SVS designs: `vco_ring4_r6`, `clock_frontend_r6q`, `tx_sst_top_5g_v6`).
   - **Phase 2+:** Cross-PDK electrical-preserving `gm/Id` re-sizing (`SKY130 <-> IHP SG13G2 <-> GF180MCU`) and Spectre/CDL de-gauging — strictly blocked until Phase 1.5 closes.
   - **Frozen:** `why250/cktir-flow` stays in Post-M18 Maintenance Mode (zero `M19+` feature PRs).

---

## 5. New-Machine Quick Bootstrap Checklist

1. Clone/pull siblings side-by-side: `why250/cktir` (`main`), `why250/cktir-flow` (`main`), `why250/cktir-eda` (`main`, after merging PR `#49`), and `why250/serdes_sky130`.
2. Ensure Python `3.11+`, `pytest`, and `ruff` are available; pass `CKTIR_OPEN_EDA_SSH` (or local `podman`/`docker` with `docker.io/hpretl/iic-osic-tools:latest`) at runtime for Gate `G4`/`G5` checks.
3. Read `AGENTS.md` -> `docs/ROADMAP.md` -> this file (`docs/plans/phase1-5-human-readable-xschem-plan.md`), confirm the Slice 3 decision above, and start with **Slice 1** on `ctle_5g` only.
