# `cktir-eda` Engineering Acceptance Standard

> **Canonical Repo-Wide Sign-Off Policy** for every EDA backend (`Xschem`, `KiCad`, `LTspice`, `Virtuoso`, `ADS`, etc.), PDK (`SKY130`, `IHP SG13G2`, `GF180MCU`, etc.), and benchmark circuit project materialized through `why250/cktir-eda`.

---

## 1. Universal Two-Tier Simulation Parity Gate (`Tier A` + `Tier B`)

No EDA bridge or benchmark project is considered simulation-verified on `returncode == 0` alone. Every sign-off follows a **two-tier paired simulation parity standard** that separates fast bridge-layer fault isolation from airtight end-to-end proof:

| Tier | Golden Reference Source | Proven Boundary | Purpose & Pass Policy |
| --- | --- | --- | --- |
| **Tier A — Bridge Parity** *(`--golden-source ir`, Daily Regression Gate)* | Un-schematized `cktir`-exported reference SPICE | Schematic layout (`cktir-flow` / `.geom.json` / `.icproj.json`) + `cktir-eda` backend emission + native EDA netlist extraction | **Primary per-PR & regression gate.** Proves drawing, symbol mapping, pin-direction alignment, `.param` hoisting, and native CLI extraction introduce zero electrical drift, keeping failures strictly isolated to the schematic/EDA bridge layer. |
| **Tier B — End-to-End Raw-Source Parity** *(`--golden-source raw`, Final Engineering Sign-Off)* | **Unmodified original upstream source netlist** (with original `.include` / model wrappers, bypassing `cktir.import_spice` and wrapper inlining on the Golden side) | **Full end-to-end flow** (`Raw Source Netlist -> CktIR -> Layout -> EDA Backend -> Native Extraction -> Simulator`) | **Ultimate engineering acceptance gate.** Eliminates the common-mode blind spot where a front-end parser or wrapper-inlining bug affects both IR Golden and EDA Extracted identically. Required before declaring any project or EDA flow "end-to-end equivalent". |

### Anti-False-Victory & Transparency Rules
1. **No convergence-only claims**: Passing `ngspice` / `Xyce` exit code `0` without paired numerical comparison against Golden is never sufficient for sign-off.
2. **Name-based port binding**: Always bind `Xdut` pins by port name against each netlist's own `.subckt` header (never positional order), because EDA tools emit port lists in symbol/pin encounter order.
3. **No silent masking in Tier B**: In `raw` mode, never silently overwrite or normalize away native symbol-vs-raw parameter differences (e.g., PDK symbol defaults such as `nrd`, `nrs`, `sa`, `sb`, `sd`). Either report native unmodified deltas explicitly in the signed JSON/Markdown report, or align schematic emission faithfully so the unmodified native export matches.
4. **Tiered physical observables & numeric tolerances**:

| Analysis Tier | Target Circuit Class | Required Observables | Default Pass Threshold |
| --- | --- | --- | --- |
| **DC `.op`** | Active DC / bias / latch / comparator / charge-pump / PFD blocks | All supply branch currents `I(V_DRV_*)` and top port/output DC voltages | `max(\|ΔV\|) <= 1 mV`, `rel_err(\|ΔI\|) <= 0.1%` (with `10 nA` floor) |
| **AC Sweep** | Passive / RF / equalizer / loop-filter networks | `\|H(f)\|` (dB) and `∠H(f)` (deg) across operating decade sweep with matched terminations | `max(\|ΔMag\|) <= 0.05 dB`, `max(\|ΔPhase\|) <= 0.5°` |
| **Tran + Subckt Param Override** | Oscillators, dividers, dynamic switching & multi-level hierarchy | Frequency, peak-to-peak swing, phase relationship (e.g. I/Q `90°`), plus a second run overriding child `.subckt` parameters | `rel_err(freq) <= 0.1%`, `\|ΔVpp\| <= 1 mV`, `\|ΔPhase\| <= 1.0°` |

---

## 2. Structural, Geometry & Native-CLI Pre-Simulation Gates

Before running live PDK simulation, every materialized project must clear all structural and native-tool gates:

1. **Pure-Fidelity Geometry & Readability**:
   - `min_upstream_wire_preserved_ratio == 1.0`, `reanchor_fallback_count == 0`, `subckt_pin_mismatch_count == 0`.
   - `collision_count == 0` and `isolated_device_count == 0` on signed sheets; zero green-box single-device wrappers (`wrapper_box_count == 0`).
2. **Native EDA CLI Extraction & Hierarchy Drill-Down**:
   - Native tool opens the generated project, drills through every subcircuit hierarchy level cleanly, exports visual SVG/PNG with verified non-blank geometry, and extracts a SPICE netlist with `rc == 0` (zero floating/undriven `#net` warnings or pin-direction mismatches).
3. **1-WL SVS Structural Equivalence**:
   - Flattened cross-netlist SVS between the extracted netlist and reference netlist must report `EQUIVALENT` with exact device, net, and root-port counts.

---

## 3. Verification Division of Labor (Cloud Sandbox vs. Host / PDK CI)

To keep iteration fast and reproducible without deferring catchable bugs to slow external runners:

- **Must Be Locked Down in the Sandbox (Before Any Host / PDK CI Run)**:
  1. **Real-repo Python & geometry audit**: Clone target public benchmark repos directly in the sandbox and run full `import -> materialize -> geometry/readability/PDK-attribute checks` + `ruff` + `pytest`.
  2. **Real headless native EDA verification** (e.g., headless `Xschem 3.4.7` + PDK symbol bundle): real `.sch` open, hierarchy drill-down, SVG/PNG rendering, `xschem -n -s` SPICE extraction, and `1-WL SVS`.
  3. **Real non-PDK / passive `ngspice` parity**: paired `.op` / `.ac` / `.tran` and subckt param-override parity on unit/regression models and passive RLC blocks that do not require proprietary/full PDK active-device models.
- **Reserved Strictly for Local Host or On-Demand PDK CI (`hpretl/iic-osic-tools:latest` / `g5-sky130-sim.yml`)**:
  - Loading full PDK BSIM4/device model libraries (e.g., `sky130A` `sky130.lib.spice`, `ihp-sg13g2`, `gf180mcuD`) for multi-corner (`tt / ss / ff / sf / fs`) active-device Tier A and Tier B simulation sign-off.
  - Signed JSON and Markdown reports are archived under `docs/reports/` tied to the exact commit SHA and workflow run URL.

---

## 4. Current Project Instantiations

- **SKY130 SerDes 5G (`why250/serdes_sky130`)**: Instantiated as **Gate G5-A / G5-B** in [`docs/plans/g5-sky130-ngspice-parity-plan.md`](plans/g5-sky130-ngspice-parity-plan.md) — **Tier A (`G5-A`) CLOSED** (`35/35` across 5 corners + `div2_quad_5g` `tran` + `param_override` PASS in [`docs/reports/g5_sky130_ngspice_parity_175e84c.md`](reports/g5_sky130_ngspice_parity_175e84c.md)); **Tier B (`G5-B`, `--golden-mode raw` + real business TBs)** archived in [`docs/reports/g5_sky130_tier_b_raw_and_business_tbs_50c6a97.md`](reports/g5_sky130_tier_b_raw_and_business_tbs_50c6a97.md) (Wave 1 `35/35` + `div2_quad_5g` `1/1` aligned; Wave 2 `7/7` aligned / `6/7` unmasked with honest `+32 ps` `pfd_5g` delta).
- **Active Milestone Tracking**: [`docs/ROADMAP.md`](ROADMAP.md).
