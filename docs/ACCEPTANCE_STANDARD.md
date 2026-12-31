# `cktir-eda` Engineering Acceptance Standard

> **Canonical Repo-Wide Sign-Off Policy** for every EDA backend (`Xschem`, `KiCad`, `LTspice`, `Virtuoso`, `ADS`, etc.), PDK (`SKY130`, `IHP SG13G2`, `GF180MCU`, etc.), and benchmark circuit project materialized through `why250/cktir-eda`.

---

## 0. Ultimate Validation Mission & Four Mandatory Gates

> **The "Lean-Proof" Problem of LLM Analog IC Design:** Just as Lean can formally verify a proof that no human can read, LLMs can synthesize SPICE netlists that pass simulation yet cannot be audited, trusted, or signed off by analog engineers.

**Canonical Tri-Repo Mission** (shared across `why250/cktir`, `why250/cktir-flow`, and `why250/cktir-eda`; see [`why250/cktir/docs/architecture.md`](https://github.com/why250/cktir/blob/main/docs/architecture.md#tri-repository-ultimate-mission-the-lean-proof-gap)):

- **Allowed Input Boundary:** **Pure text netlist only** (`.spice` / `.cir` / `.cdl`) + target PDK + business simulation specs. Original schematic coordinates (`.sch` / `.icproj.json`) must **never** leak into the compilation input; if an upstream repo ships human-drawn schematics, they are used strictly post-hoc for blind readability comparison.
- **Required Deliverable:** A real native EDA project (e.g., Xschem `.sch` / `.sym` / `xschemrc` + runnable testbenches) that a human engineer can open, inspect, modify, and sign off.

A benchmark project passes end-to-end validation **only** when it clears all **four mandatory gates in strict order** (`G1 -> G2 -> G3 -> G4`):

1. **Structural Equivalence (`G1`):** Native EDA CLI netlist extraction (`rc == 0`) + flattened `1-WL SVS == EQUIVALENT`, with zero silent fallbacks or floating/disconnected nets.
2. **Human Readability (`G2` — Hard Blocker Before `G4` Simulation Sign-Off):** Clean hierarchy decomposition, recognizable analog/RF semantic blocks (differential pairs, mirrors, bias chains, folded arrays), clear left-to-right signal flow, zero overlaps/collisions, and zero isolated devices **as rendered in the real native EDA tool**.
   - **`G2-A` (Upstream Plan Coverage):** Visually approved `ModuleGeometryPlan v2` (`*.geom.json` or `*.icproj.json`) exists for **every** rendered sheet—including child subcircuits. Zero-LLM `auto_sketch` or `_build_minimal_xschem_plans` fallback grids are **never** accepted for `G2`.
   - **`G2-B` (Native-EDA Visual & Blind Sign-Off):** Verified on native EDA renders with real PDK symbols (`sky130_fd_pr`, `sg13g2_pr`, `gf180mcu_fd_pr`), NOT solely on abstract upstream SVG scores (`cktir-flow` `flow_score=100` alone never closes `G2`). For **Set A** benchmarks, side-by-side blind comparison images against original human-drawn schematics must be reviewed by a human maintainer.
3. **Native Tool Inspectability (`G3`):** Opens cleanly in the real EDA tool (e.g., Xschem), supports full hierarchical drill-down (`e`-key) to leaf modules, exports clean visuals and netlists, and ships ERC-clean clickable GUI testbench schematics (`tb_<block>_gui.sch`, `0` errors / `0` warnings).
4. **Reproducible Business Specs (`G4`):** Passes the Two-Tier Simulation Parity Gate (`Tier A` Bridge Parity + `Tier B` Raw-Source & Business-Spec Testbenches) across target process corners with transparent reporting of any native PDK parameter deltas.

> **Hard Sequencing Rule (`G2` Before `G4` Sign-Off):**
> - **Never fast-forward** from netlist extraction to multi-corner business-TB sign-off (`G4`) while `G2` is missing, blocked, or failed.
> - **Narrow PDK Bring-Up Smoke Exception:** When onboarding a **new PDK** (e.g., first contact with `IHP SG13G2` or `GF180MCU`), a single lightweight CLI/model smoke check (`xschem -n -s -q` + minimal `ngspice` check) is permitted strictly to catch hard symbol/model bugs (such as `rfcmim` vs. `cap_rfcmim`). Such runs **must be labeled `Pre-Gate Bridge Smoke Only — Gate 2 BLOCKED`**, never counted as stage sign-off or `G4` completion.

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
   - **Subcircuit supply port convention (`rail_style="label"`):** In hierarchical subcircuit `.sch` sheets where `VDD`/`VSS` are ordinary module ports (not global ideal node `0`), emit native `devices/iopin.sym` (once per port) and `devices/lab_pin.sym` labels—never unlabeled earth-ground triangles (`cktir_gnd.sym`) or supply bars (`cktir_vdd.sym`). Reserve `devices/gnd.sym` strictly for global `0` in top-level testbenches.
2. **Native EDA CLI Extraction & Hierarchy Drill-Down**:
   - Native tool opens the generated project, drills through every subcircuit hierarchy level cleanly, exports visual SVG/PNG with verified non-blank geometry, and extracts a SPICE netlist with `rc == 0` (zero floating/undriven `#net` warnings or pin-direction mismatches).
   - **`xschem -n -s -q -x` `RC=10` triage rule:** Always investigate non-zero `RC=10` even when `#net == 0` and SVS passes. Re-run without `-q` (`--no_x`) to catch `Error: overlapped instance found` (e.g., co-located supply markers), and verify every custom `.sym` pin `dir=` matches its `.sch` `ipin`/`opin`/`iopin` symbol.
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

## 4. Benchmark Sets, Dual Verification Tracks & Project Selection Rubric

As the ecosystem scales to validate many open-source and industrial projects, every candidate benchmark is classified using the following **A/B Benchmark Sets**, **Dual Verification Tracks**, and **5-Dimension Selection Rubric**.

### 4.1 Two Complementary Benchmark Sets

| Set | Definition | Input Discipline | Primary Validation Purpose |
| --- | --- | --- | --- |
| **Set A — Reference-Paired Blind Benchmark** | Real open-source projects that **ship human-drawn schematics** alongside netlists & testbenches | **Strict zero-leakage:** strip all coordinates and feed **pure netlist only** | Proves **zero drift** against human engineering standards—comparing both electrical business specs (`Tier B`) and schematic readability/hierarchy side-by-side against the original human project |
| **Set B — Netlist-Only Field Benchmark** | Real open-source or **LLM-generated netlist-only** projects with no prior schematic | Pure text netlist + business specs | Proves **real-world zero-to-one closure**—turning an uninspectable text netlist into a human-auditable, signoff-ready EDA project |

### 4.2 Admission Red Lines & Dual Verification Tracks

1. **Explicit Verification Track Assignment (Do Not Mix):**
   - **Public CI Track (Open-Source Mainline):** Built on open PDKs (`SKY130`, `IHP SG13G2`, `GF180MCU`) and open simulators (`ngspice` / `Xyce` in `hpretl/iic-osic-tools`), fully reproducible in GitHub Actions CI.
   - **Private Commercial Track (Optional Local/Private):** Commercial PDKs and proprietary EDA/simulators (e.g., Virtuoso, Spectre, HSPICE, commercial CDL) executed privately by maintainers under the **exact same 4-gate + Tier A/B standard**. **Hard NDA / Apache-2.0 Boundary:** public repos host only generic frontend/backend/mapping adapters—never vendor proprietary models, PDK symbols, or NDA netlists.
2. **Clean Zero-Leakage Netlist Input:** A coordinate-free text netlist (`.spice` / `.cir` / `.cdl`) must be obtainable cleanly without relying on opaque GUI-only binary state.
3. **Pinned Reproducibility & License Hygiene:** Pin an exact Git commit SHA. `Apache-2.0` / `MIT` / `BSD` projects may be referenced freely; `GPL` / `AGPL` / unspecified-license projects are **never vendored into Git** (ephemeral CI `git clone` only).

### 4.3 Five-Dimension Project Selection Rubric

Evaluate every candidate across five orthogonal dimensions before admitting it to a tier:

1. **Benchmark Set Balance (`Set A` vs. `Set B`):** Pair blind human-reference benchmarks (`Set A`) with true netlist-only / LLM-generated projects (`Set B`).
2. **Pre-Sim Business Loop Completeness:**
   - *Full Pre-Sim Closed Loop (`Tier-1` eligible):* Schematic-level netlist directly reproduces core circuit metrics (gain, BW, frequency, phase, jitter, power, INL/DNL, PSRR, etc.).
   - *Post-Layout PEX / LVS-Only (`Tier-2` Stress Only):* Schematic netlist lacks EM/pre-sim models (e.g., LVS CDL with EM-simulated coils); test readability, SVS/LVS, or DC bias only—never force fake pre-sim parity.
3. **Scale & Hierarchy Diversity:** Cover multi-level hierarchical systems (`50–1,000+` devices for `e`-key drill-down & `.subckt` `param_override`), large flat netlists (`50–200+` devices for auto block clustering & series/parallel folding), and canonical analog cores (`10–50` devices).
4. **PDK & Device Diversity:** Span `SKY130`, `IHP SG13G2`, and `GF180MCU`, intentionally exercising non-CMOS primitives (SiGe HBTs, varactors, MIM/MOM caps, 3-terminal resistors, on-chip inductors/mutual `K`, ESD clamps, isolated-well devices).
5. **Circuit Class & CI Runtime Budget:** Balance across four domains—**High-Speed I/O (SerDes)**, **RF / Frequency Synthesis (PLL/VCO/LNA)**, **Analog / Power (Bandgap/LDO/OpAmp)**, and **Data Converters (ADC/DAC)**—keeping public CI Tier B runs within practical minute-scale budgets.

### 4.4 Public Benchmark Tiering

- **Tier-1 — Public Full-Loop Gold:** Open PDK + full pre-sim business TB + all 4 mandatory gates + CI-reproducible.
- **Tier-2 — Public Targeted Stress:** Open PDK + high-value stress target (e.g., flat CDL folding, SiGe HBT/ESD, mutual-inductance S-params, LVS) without a full pre-sim business loop; explicitly declares scoped gates.
- **Tier-3 — Public Candidate Backlog:** Triage queue recording a standardized intake card (`repo@SHA`, license, PDK, `Set A/B`, pre-sim vs. PEX, circuit class, target gates) before promotion.

---

## 5. Current Project Registry & Status

| Project | Track & Tier | Set | PDK & Domain | Current Gate Status |
| --- | --- | --- | --- | --- |
| **`why250/serdes_sky130`** | Public **Tier-1 Gold** | **Set B** (Netlist-Only) | `SKY130` · 5G SerDes (multi-level) | **Gate G5-A (Tier A) CLOSED** (`35/35` 5-corner + `div2_quad_5g` `tran`/`param_override`, [`175e84c`](reports/g5_sky130_ngspice_parity_175e84c.md)); **Gate G5-B (Tier B) 5-corner COMPLETE** (Wave 1 `35/35` aligned + **`7/7` unmasked** `tt/auto`; Wave 2 **`35/35` aligned** / **`30/35` unmasked** across `tt/ss/ff/sf/fs`, [`49a8e33`](reports/g5_sky130_5corner_complete_49a8e33.md)). Plan: [`g5-sky130-ngspice-parity-plan.md`](plans/g5-sky130-ngspice-parity-plan.md). |
| **`why250/SG13G2_2.4GHz_LC_VCO_FPLL`** | Public **Tier-1 Gold** *(ephemeral clone)* | **Set A** (Blind Ref-Paired) | `IHP SG13G2` · 2.4 GHz RF PLL (multi-level) | Pure-fidelity Xschem export + `8/8` Python `1-WL SVS` + Pages dual-engine comparison (`flow_score=100.0`) complete (`#69`, `#72`); native `xschem -n -s -q` & IHP `ngspice` Tier A/B pending. Plan: [`g5-sg13g2-pll-ngspice-parity-plan.md`](plans/g5-sg13g2-pll-ngspice-parity-plan.md). |
| **`why250/oa-gnss-lna`** | Public **Tier-2 Stress** *(Apache-2.0)* | **Set A** (Blind Ref-Paired) | `IHP SG13G2` · SiGe HBT GNSS LNA (flat CDL + PEX) | Registered for flat CDL auto-clustering/folding blind readability vs. `docs/schematic.png`, SiGe HBT (`npn13G2`/`npn13G2v`) & ESD symbol coverage, and mutual-inductance `board.spice` AC/S-param stress (not Tier-1 pre-sim due to EM-modeled coils). |

- **Staged Validation Master Plan (`V0`–`V5`):** [`docs/plans/ecosystem-validation-master-plan.md`](plans/ecosystem-validation-master-plan.md).
- **Active Milestone Tracking:** [`docs/ROADMAP.md`](ROADMAP.md).
