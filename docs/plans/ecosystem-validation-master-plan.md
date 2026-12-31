# Ecosystem Validation Master Plan (`V0`–`V5`)

> **Single Source of Truth** for the staged, easy-to-hard real-world validation sequence of the CktIR three-repository ecosystem (`why250/cktir`, `why250/cktir-flow`, `why250/cktir-eda`).
>
> **Canonical Policies:**
> - Tri-Repository Ultimate Mission: [`why250/cktir/docs/architecture.md#tri-repository-ultimate-mission-the-lean-proof-gap`](https://github.com/why250/cktir/blob/main/docs/architecture.md#tri-repository-ultimate-mission-the-lean-proof-gap)
> - 4-Gate Acceptance Standard, Set A/B Benchmark Definitions & 5-Dimension Selection Rubric: [`docs/ACCEPTANCE_STANDARD.md`](../ACCEPTANCE_STANDARD.md)
> - Active Repository Roadmap: [`docs/ROADMAP.md`](../ROADMAP.md)

- **Effective Date:** `2026-12-30`
- **Pinned Ecosystem Baselines:** `why250/cktir@d9390a5` (`#194`), `why250/cktir-flow@590b8a9` (`#258`), `why250/cktir-eda` (post-`#93`)
- **Classification:** Cross-repo living validation tracker (`Docs` updates as stages close; each stage spawns its own scoped execution PRs and archived sign-off reports under `docs/reports/`).

---

## 1. Execution Discipline (Applies to Every Stage `V0`–`V5`)

1. **Zero-Leakage Pure Netlist Input:** Feed only coordinate-free text netlists (`.spice` / `.cir` / `.cdl`) + PDK + business specs. For `Set A` projects that ship human-drawn schematics, original schematic coordinates are **never** passed into compilation and are used strictly post-hoc for blind readability comparison.
2. **Sandbox-First Lock-Down:** Before running any host or GitHub Actions PDK simulation (`hpretl/iic-osic-tools:latest`), lock down Python import/folding/geometry audits, headless native Xschem open/drill-down/SVG/extraction, `1-WL SVS`, and non-PDK/passive `ngspice` parity in the sandbox.
3. **Hard Stage-Gate Order (`G1 -> G2 -> G3 -> G4`):** Every stage has explicit pass/fail exit criteria. **Gate 2 (`G2-A` full approved geometry coverage incl. subcircuits + `G2-B` native-EDA visual & blind human review) is a hard blocker before `G4` simulation sign-off.** Never silently skip `G2`, never use `auto_sketch` / `_build_minimal_xschem_plans` fallback grids for `G2`, and never count an abstract `flow_score=100` SVG alone as native-EDA readability sign-off.
4. **PDK Bring-Up Smoke Exception:** Minimal CLI/model smoke checks on a newly onboarded PDK are allowed strictly to catch symbol/model bugs early, and **must** be labeled `Pre-Gate Bridge Smoke Only — Gate 2 BLOCKED` until `G2` closes.
5. **Archived Proof:** Every closed stage archives machine-readable JSON + human-readable Markdown sign-off reports (plus `Set A` side-by-side readability assets) under `docs/reports/` pinned to the exact commit SHA and CI run URL.

---

## 2. Staged Validation Sequence (`V0`–`V5`, Easy → Hard)

| Stage | Target Project(s) | Set / Tier | PDK & Scale (Subckts / Device Lines) | Gate Status (`G1` / `G2` / `G3` / `G4`) | Hard Exit Criteria (Gate Closure) | Overall Status |
| :---: | --- | --- | --- | --- | --- | :---: |
| **`V0`** | **`why250/serdes_sky130`** (5G SerDes) | `Set B` · **Tier-1 Gold** | `SKY130` · 12 showcase blocks (up to 32 subckts / 962 devs; 71 `.spice` files) | `G1`: **PASS** (`12/12` native)<br>`G2`: **Partial** (`wrap=0`, `coll=0`; `label_coll` on `10/12`, `iso=21` across 98 sheets, `pin_mismatch` on `3/12`)<br>`G3`: **7/7 GUI TBs signed off** (PR `#99`)<br>`G4`: **PASS** (G5-A `35/35`, G5-B `35/35` aligned / `30/35` unmasked) | 1. Clear remaining `isolated_device_count=21` (`sspd_5g=9`, `lf_5g=4`, `pi_v4_5g=4`, `pfd_5g=3`, `cp_v5=1`) and `label_collision_count` across `10/12` blocks.<br>2. Clear `subckt_pin_mismatch_count` (`ldo_hv18=15`, `div_ab_5g=4`, `slicer_5g=2`) & `reanchor_fallback_count`.<br>3. Maintainer visual sign-off on remaining 5 non-TB blocks. | **In Progress** *(final `G2` polish)* |
| **`V1`** | **`iic-jku/TinyWhisper`** (`ihp_tinywhisper_mixer`, `ihp_tinywhisper_lpf`) | `Set A` · **IHP Warm-Up** | `IHP SG13G2` · 8 subckts / 116 devs (`mixer`); 13 subckts / 134 devs (`lpf`) | `G1`: Pre-check PASS (`2/2`, `#net=0`)<br>`G2`: **BLOCKED (Not Started)** — smoke used `_build_minimal_xschem_plans` fallback<br>`G3`: Pre-check GUI TB built<br>`G4`: Smoke only (`10/10` 5-corner) | 1. **FIRST (`G2-A`):** Author visually approved `ModuleGeometryPlan v2` (`*.geom.json` / `*.icproj.json`) for `mixer`, `lpf`, and child subcircuits (zero fallback grid).<br>2. **SECOND (`G2-B`):** Side-by-side blind native-Xschem visual check vs. original `TinyWhisper` `.sch` (archived PNGs, `0` collisions / `0` isolated devs).<br>3. **THIRD (`G3` / `G4`):** Stand up reusable `g5-sg13g2-sim.yml` CI and archive formal Tier A/B sign-off. | **Blocked on `G2`** *(smoke done)* |
| **`V2`** | **`why250/SG13G2_2.4GHz_LC_VCO_FPLL`** *(ephemeral CI clone only)* | `Set A` · **Tier-1 Gold** | `IHP SG13G2` · 8 blocks (incl. 53-dev `BANDGAP_REF`, `LC_VCO`, `PFD_CP_LF`, 2,422-dev `LC_VCO_FPLL`) | `G1`: Pre-check PASS (`8/8`, `#net=0`; 4/8 SVS equiv, 4/8 `$SUB` vs `SUB!` pin)<br>`G2`: **BLOCKED** (`G2-A` top-8 only, subcircuits missing; `G2-B` native `sg13g2_pr` visual & blind check NOT passed)<br>`G3`: Pre-check GUI TBs built<br>`G4`: Smoke only (`39/40` unseeded, `40/40` w/ nodeset; `LC_VCO` `2.42 GHz` tran) | 1. **FIRST (`G2-A`):** Add approved `ModuleGeometryPlan v2` for child subcircuits (`sg13g2_dfrbp_2`, `nand2_2`, `DSM_N_FREQ_DIV`, etc.).<br>2. **SECOND (`G2-B`):** Re-audit and polish top-8 + subcircuits inside **native Xschem with real `sg13g2_pr` ink-bounds**, archive blind side-by-side PNGs vs. upstream `.sch`, and pass maintainer visual review.<br>3. **THIRD (`G3` / `G4`):** Re-run formal `tt/ss/ff` Tier A + Tier B business TBs (Bandgap temp sweep, CP current, LF Z/H, dynamic PFD/CP/LF, LC-VCO `K_VCO`). | **Blocked on `G2`** *(smoke done)* |
| **`V3`** | **V3a:** `embelon/SKY130_OpAmp` (`opamp_cascode`) + `efabless/sky130_sw_ip__por`<br>**V3b:** **`why250/SAR_ADC_12bit`** (`sky130_sar12_*`) | `Set A` · **Tier-1 Gold** | `SKY130` · V3a: 1/98 & 5/139; V3b: 5 leaf blocks (14–40 devs) -> 17 subckts / 207 devs (`top`) | `G1`–`G4`: **Not Started** | 1. Clear `G1` + **`G2-A`/`G2-B` blind native-Xschem readability** vs. original human `.sch` **before** running `G4`.<br>2. V3a: OpAmp & POR pass Tier A/B DC/AC specs with ERC-clean GUI TBs.<br>3. V3b: All 5 `sar12` subblocks + top pass drill-down, SVS, preamp gain & SAR ADC FFT metrics. | **Planned** |
| **`V4`** | **V4a:** `gf180_inv1_xschem` (`sscs-chipathon-2026`)<br>**V4b:** `why250/oa-gnss-lna`, `sky130_bias_gen`, `sky130_sar9b` | `Set A` · **Tier-2 Stress** | `GF180MCU` (1/2); `IHP SG13G2` (flat CDL ~90+ devs, SiGe HBT/ESD); `SKY130` (3/890 flat array; 39/261 deep hierarchy) | `G1`–`G4`: **Not Started** *(GF180 PDK presence confirmed in `iic-osic-tools:2026.11`)* | 1. V4a: `GF180MCU` minimal native Xschem + `ngspice` parity smoke PASS.<br>2. `oa-gnss-lna`: flat CDL blind clustering/folding vs. `docs/schematic.png` + SiGe HBT (`npn13G2`/`npn13G2v`) & ESD symbols + mutual-`K` `board.spice` AC/S-param parity.<br>3. `sky130_bias_gen` (890-dev array folding) & `sky130_sar9b` (39-subckt drill-down) pass `G2`, native extraction & SVS. | **Planned** |
| **`V5`** | **Public Tier-3 Candidate Backlog** + **Private Commercial Track** | Public + Private | Multi-PDK (`SKY130` / `SG13G2` / `GF180` + private commercial PDKs) | Ongoing | Every new public candidate clears the 5-dimension rubric in `ACCEPTANCE_STANDARD.md` §4 and enforces `G2` before `G4` sign-off; private commercial runs obey the same 4-gate + Tier A/B standard with strict NDA/Apache-2.0 isolation. | **Ongoing** |

---

## 3. Standard Per-Stage Runbook (Strict `G1 -> G2 -> G3 -> G4` Order)

For each stage `V1`–`V4`, execute in **three sequential hard-gated checkpoints** (do **not** advance to Checkpoint 3 sign-off while Checkpoint 2 is open):

1. **Checkpoint 1 — Structural Equivalence & Native-CLI Lock-Down (`G1`):**
   - Fetch pinned upstream commit (pure netlist only; never vendor non-Apache files).
   - Run `cktir` import/folding/semantics -> headless native `xschem -n -s -q` (`rc == 0`, `#net == 0`) + `1-WL SVS`.
2. **Checkpoint 2 — Native-EDA Human Readability & Blind Review (`G2-A` + `G2-B`, Hard Blocker):**
   - **No fallback grids:** author/approve `ModuleGeometryPlan v2` (`*.geom.json` or `*.icproj.json`) for **every** rendered sheet including child subcircuits (`G2-A`).
   - Render inside **real native Xschem** with real PDK symbols (`sky130_fd_pr` / `sg13g2_pr` / `gf180mcu_fd_pr`).
   - Pass quantitative checks (`wrapper_box_count == 0`, `collision_count == 0`, `isolated_device_count == 0`, `subckt_pin_mismatch_count == 0`, `reanchor_fallback_count == 0`) **and** visually compare exported SVGs/PNGs side-by-side against original human schematics (`Set A`) with maintainer sign-off (`G2-B`).
3. **Checkpoint 3 — GUI Inspectability & Live PDK Simulation Sign-Off (`G3` -> `G4`):**
   - Export ERC-clean clickable GUI testbenches (`tb_<block>_gui.sch`, `xschem_rc == 0`, `0` errors / `0` warnings) and verify `e`-key drill-down (`G3`).
   - Run `Tier A` (IR Golden vs. Xschem-extracted) -> `Tier B` (unmodified upstream raw source netlist + real business-spec TBs across corners) with zero silent masking, then archive signed JSON + Markdown reports + readability PNGs in `docs/reports/` and update the table above (`G4`).

### 3.1 Multi-PDK Sandbox & Unified Gate Runner SOP

1. **Install 3-PDK headless bundle** (`sky130A`, `ihp-sg13g2`, `gf180mcuD`, `<= 10 MB`): `bash scripts/install_headless_xschem.sh --install-deps`
2. **Run manifest-driven `G1`/`G2` and emit offline review pack:** `python3 scripts/verify_project_gates.py --manifest scripts/project_manifests/<project>.json --gate g1 --emit-g2-pack`
3. **Unlock `G4` only with a signed `G2` receipt** (or explicit `--pre-gate-smoke-only`, stamped `Pre-Gate Bridge Smoke Only — Gate 2 BLOCKED`): `python3 scripts/verify_project_gates.py --manifest scripts/project_manifests/<project>.json --gate g4 --g2-receipt <g2_receipt.json>`
