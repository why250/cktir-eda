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
3. **Hard Stage-Gate Closure:** Every stage has explicit pass/fail exit criteria. Never silently skip an unmet criterion or silently fall back to `auto_sketch` / masked PDK defaults.
4. **Archived Proof:** Every closed stage archives machine-readable JSON + human-readable Markdown sign-off reports under `docs/reports/` pinned to the exact commit SHA and CI run URL.

---

## 2. Staged Validation Sequence (`V0`–`V5`, Easy → Hard)

| Stage | Target Project(s) | Set / Tier | PDK & Scale (Subckts / Device Lines) | Primary Capability Unlocked | Hard Exit Criteria (Gate Closure) | Status |
| :---: | --- | --- | --- | --- | --- | :---: |
| **`V0`** | **`why250/serdes_sky130`** (5G SerDes) | `Set B` · **Tier-1 Gold** | `SKY130` · 12 showcase blocks (up to 32 subckts / 962 devs; 71 `.spice` files) | Seal the first complete end-to-end public benchmark (already G5-A `35/35` CLOSED + G5-B `7/7` aligned / `6/7` unmasked archived) | 1. Clear remaining `28` isolated devices in `pi_v4_5g` subcircuits.<br>2. Make `align_sky130_mos_defaults` explicitly opt-in in `g5-sky130-sim.yml` `--golden-mode raw`.<br>3. Complete maintainer Xschem GUI `Netlist -> Simulate` spot-check & sign-off. | **In Progress** *(final cleanup)* |
| **`V1`** | **`iic-jku/TinyWhisper`** (`ihp_tinywhisper_mixer`, `ihp_tinywhisper_lpf`) | `Set A` · **IHP Warm-Up** | `IHP SG13G2` · 8 subckts / 40 devs (`mixer`); 13 subckts / 79 devs (`lpf`) | De-risk native **IHP SG13G2** `xschem -n -s -q` + `ngspice` OSDI (`psp103` / `r3_cmc`) and stand up reusable `g5-sg13g2-sim.yml` CI using an `iic-jku` native reference design | 1. `2/2` native Xschem extraction (`rc=0`), drill-down, SVG, and `1-WL SVS` PASS.<br>2. IHP SG13G2 `ngspice` Tier A & Tier B (`.op` / `.ac`) PASS.<br>3. Blind readability comparison against original `TinyWhisper` schematics archived. | **Next Up** |
| **`V2`** | **`why250/SG13G2_2.4GHz_LC_VCO_FPLL`** *(ephemeral CI clone only)* | `Set A` · **Tier-1 Gold** | `IHP SG13G2` · 8 blocks (incl. 53-dev `BANDGAP_REF`, `LC_VCO`, `PFD_CP_LF`, top `LC_VCO_FPLL`) | Close the **second PDK Tier-1 Gold loop** reusing `V1` CI: multi-level SG13G2 hierarchy, 3-terminal `sg13_hv_svaricap`, and RF PLL business specs | 1. `8/8` native `xschem -n -s -q`, hierarchy drill-down, SVG, and `1-WL SVS` PASS.<br>2. Core blocks pass `tt/ss/ff` Tier A + Tier B business TBs (Bandgap Vref, CP current, LF impedance, LC-VCO oscillation freq & swing).<br>3. Signed report archived under `docs/reports/`. | **Planned** *(8/8 Python SVS & Pages done)* |
| **`V3`** | **V3a:** `embelon/SKY130_OpAmp` (`opamp_cascode`) + `efabless/sky130_sw_ip__por`<br>**V3b:** **`why250/SAR_ADC_12bit`** (`sky130_sar12_*`) | `Set A` · **Tier-1 Gold** | `SKY130` · V3a: 1/98 & 5/139; V3b: 5 leaf blocks (14–40 devs) -> 17 subckts / 207 devs (`top`) | Fill the **Analog Core (OpAmp/POR)** and **Data Converter (12-bit SAR ADC)** domains, reusing SKY130 CI and existing `cktir` `opamp_cascode` / `sar12_preamp` / `sar12_adc_fft` TBs | 1. V3a: OpAmp & POR pass blind readability comparison + Tier A/B DC/AC specs.<br>2. V3b: All 5 `sar12` subblocks + top pass native Xschem drill-down & `1-WL SVS`.<br>3. Tier A/B reproduces preamp gain and top-level SAR ADC dynamic / FFT metrics. | **Planned** |
| **`V4`** | **V4a:** `gf180_inv1_xschem` (`sscs-chipathon-2026`)<br>**V4b:** `why250/oa-gnss-lna`, `sky130_bias_gen`, `sky130_sar9b` | `Set A` · **Tier-2 Stress** | `GF180MCU` (1/2); `IHP SG13G2` (flat CDL ~90+ devs, SiGe HBT/ESD); `SKY130` (3/890 flat array; 39/261 deep hierarchy) | Smoke-test **third PDK (`GF180MCU`)**; stress-test three extreme structural/device regimes without forcing fake pre-sim loops | 1. V4a: `GF180MCU` minimal native Xschem + `ngspice` parity smoke PASS.<br>2. `oa-gnss-lna`: flat CDL blind clustering/folding vs. `docs/schematic.png` + SiGe HBT (`npn13G2`/`npn13G2v`) & ESD symbols + mutual-`K` `board.spice` AC/S-param parity.<br>3. `sky130_bias_gen` (890-dev array folding) & `sky130_sar9b` (39-subckt drill-down) pass readability, native extraction & SVS. | **Planned** |
| **`V5`** | **Public Tier-3 Candidate Backlog** + **Private Commercial Track** | Public + Private | Multi-PDK (`SKY130` / `SG13G2` / `GF180` + private commercial PDKs) | Scale coverage across new open-source & LLM-generated netlists (Public CI) and commercial Spectre/CDL/Virtuoso flows (Maintainer Local) | Every new public candidate clears the 5-dimension rubric in `ACCEPTANCE_STANDARD.md` §4 before promotion; private commercial runs obey the same 4-gate + Tier A/B standard with strict NDA/Apache-2.0 isolation. | **Ongoing** |

---

## 3. Standard Per-Stage Runbook

For each stage `V1`–`V4`, execute in three sequential checkpoints:

1. **Checkpoint 1 — Sandbox Structural & Native-CLI Lock-Down:**
   - Fetch pinned upstream commit (pure netlist only; never vendor non-Apache files).
   - Run `cktir` import/folding/semantics -> `cktir-flow` geometry -> `cktir-eda` Xschem materialization -> headless `xschem -n -s -q` + SVG + `1-WL SVS`.
2. **Checkpoint 2 — Blind Human Readability Check (`Set A`):**
   - Compare exported Xschem SVGs side-by-side against original human schematics (hierarchy, signal flow, semantic block grouping, zero collisions/isolated devices).
3. **Checkpoint 3 — Live PDK Simulation Sign-Off (`Tier A` -> `Tier B`):**
   - Run `Tier A` (IR Golden vs. Xschem-extracted) to prove zero bridge drift.
   - Run `Tier B` (unmodified upstream raw source netlist + real business-spec TBs across corners) with zero silent masking, then archive signed JSON + Markdown reports in `docs/reports/` and update this table.
