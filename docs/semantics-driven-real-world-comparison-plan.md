# Semantics-Driven Real-World Engineering Comparison Plan (`SG13G2` & `SKY130 SerDes 5G`)

- **Target Repository:** `why250/cktir-eda` (cross-repo Milestone coordinating `cktir`, `cktir-flow`, and `cktir-eda`)
- **Pinned Host Baseline:** `why250/cktir@26cfdc1fdeff` (`v5.6.0`, `cktir-semantics/v0.2`)
- **Pinned Layout Engine Baseline:** `why250/cktir-flow@e8fd4a5ff62c` (post-PR #124, anchor-free `semantics_bridge` + `--use-cktir-semantics`)
- **Pinned EDA Plugin Baseline:** `why250/cktir-eda@c7b319e39097` (`v0.5.0`)
- **PR Classification:** Milestone (Plan Gate — plan-only commit on Draft PR; 3 implementation slices `S1`–`S3`)
- **Proposed Path:** `docs/semantics-driven-real-world-comparison-plan.md`

---

## 1. Strategic Context & North-Star Shift

With `why250/cktir-flow` formally freezing zero-hint pure-topology auto-placer expansion (`why250/cktir-flow#125`), the ecosystem's north-star metric shifts from **zero-hint heuristic scores on static golden corpora** to **end-to-end real-world engineering readability**:

> Can coordinate-free **`cktir.semantics` (`v0.2`)** — without hand-authored `plan.json` grid coordinates — drive `cktir-flow --use-cktir-semantics` to match or approach hand-crafted `plan.json` layouts and human-drawn Xschem reference schematics (`sg13g2_ref`) across real analog/RF designs?

`why250/cktir-eda` already hosts the two real-world engineering suites needed for this evaluation on [why250.github.io/cktir-eda/](https://why250.github.io/cktir-eda/):

| Real-World Suite | Modules | Current Flow Compilation Path (`cktir-eda@c7b319e`) | Current Reference Baseline | `use_cktir_semantics` Coverage |
| :--- | :---: | :--- | :--- | :---: |
| **SKY130 SerDes 5G** (`why250/serdes_sky130`) | `12` (`cp_v5`, `ctle_5g`, `div_ab_5g`, `hs_esd_5g`, `lc_vco_5g`, `ldo_hv18`, `lf_5g`, `pfd_5g`, `pi_v4_5g`, `slicer_5g`, `sspd_5g`, `tcoil_5g`) | `scripts/build_pages_showcase.py:_render_flow_preview` (L200–216): compares `auto` (`semantic_plan=None`) vs. 12 hand-crafted `scripts/semantic_plans/sky130_serdes_*.plan.json` | 12 hand-crafted `plan.json` + 4-EDA round-trip (`Xschem -> KiCad -> LTspice -> SPICE`) | **`0 / 12`** |
| **IHP SG13G2 2.4 GHz LC-VCO FPLL** (`why250/SG13G2_2.4GHz_LC_VCO_FPLL`) | `8` (`CHARGE_PUMP`, `LOOP_FILTER`, `PHASE_FREQ_DET`, `BANDGAP_REF`, `LC_VCO_NOIND`, `LC_VCO`, `PFD_CP_LF`, `LC_VCO_FPLL`) | `scripts/_sg13g2_compare.py:_compile_sg13g2_flow` (L58–70): runs pure zero-hint `FlowSchematicCompiler(FlowConfig(theme="xschem")).compile(design.root)` only | Human-drawn Xschem `.sch` reference (`_xschem_ref_svg.py` -> `assets/sg13g2_ref/*.svg`) | **`0 / 8`** |
| **Total** | **`20` modules** | `auto` + `12` hand-written `plan.json` | `12` `plan.json` + `8` human Xschem refs | **`0 / 20`** |

---

## 2. Code-Grounded Gaps (`file:symbol`)

1. **Missing `use_cktir_semantics` Track in SerDes Showcase (`scripts/build_pages_showcase.py:_render_flow_preview`, L190–225):**
   - Currently evaluates only `auto_candidate` (`semantic_plan=None`) and `plan_candidate` (`scripts/semantic_plans/*.plan.json`).
   - Does not invoke `FlowSchematicCompiler.compile(..., use_cktir_semantics=True)` or emit a separate semantics-driven SVG/metric record, making it impossible to measure how much of the hand-written `plan.json` quality is already captured by coordinate-free `cktir.semantics`.
2. **Missing `use_cktir_semantics` Track in SG13G2 Comparison (`scripts/_sg13g2_compare.py:_compile_sg13g2_flow`, L58–100):**
   - Calls `FlowSchematicCompiler(FlowConfig(theme="xschem")).compile(design.root)` without passing `use_cktir_semantics=True` or injecting optional coordinate-free `cktir-semantics/v0.2` overlays.
   - As a result, `BANDGAP_REF` (`53` devices), `LC_VCO`, and `LC_VCO_FPLL` are compared against human Xschem schematics using pure zero-hint topology heuristics alone.
3. **No Coordinate-Free Semantic Overlay Harness (Apache-2.0 Clean):**
   - External SPICE/Xschem sources (`serdes_sky130`, `SG13G2_2.4GHz_LC_VCO_FPLL`) are never vendored into Git.
   - To benchmark LLM/engineer-authored `cktir-semantics/v0.2` without mutating upstream repos, `cktir-eda` needs a clean-room `scripts/semantics_overlays/<task_id>.semantics.json` convention (holding only coordinate-free `rails`, `blocks`, `signal_paths`, `feedback_nets`, `intent_notes`, and optional `constraints.match` — zero coordinates, zero device netlists).
4. **Showcase UI Lacks 3-Way Toggle (`scripts/_pages_compare_tab.py`, `scripts/_pages_html.py`):**
   - `render_sg13g2_tab_panel` and `render_sg13g2_script` currently toggle only `Flow (auto)` vs. `Reference (.sch)`.
   - Upgrading to a 3-way selector (`Auto` vs. `cktir.semantics (no plan.json)` vs. `Hand-Written plan.json` / `Human Reference`) turns the live Pages site into a transparent regression and readability dashboard.

---

## 3. Evaluation Protocol & North-Star Metrics

Every module in both suites (`12` SKY130 SerDes + `8` SG13G2 FPLL = `20` modules) is compiled in three strictly isolated modes (all using `FlowConfig(theme="xschem")` and identical `cktir-flow` version):

1. **Mode A — `auto` (Zero-Hint Baseline):** `semantic_plan=None, use_cktir_semantics=False`.
2. **Mode B — `semantics` (North-Star Target, Zero `plan.json`):** `semantic_plan=None, use_cktir_semantics=True`, with optional coordinate-free `cktir-semantics/v0.2` overlay attached to `design.root.semantics` (validated via `cktir.semantics` compile-time graph checks before rendering; zero grid coordinates or slot overrides).
3. **Mode C — Reference Baseline:**
   - For **SKY130 SerDes (12 modules):** existing hand-crafted `scripts/semantic_plans/sky130_serdes_*.plan.json`.
   - For **IHP SG13G2 (8 modules):** human-drawn Xschem `.sch` reference (`assets/sg13g2_ref/*.svg`).

### Recorded Metrics per Module (`comparison_metrics.json`)
- **Hard Gates:** `hard_gates_passed` (`bool`), `nonzero_hard_gates` (must be empty), `stubbed_nets` count (target: `0` on single-page analog blocks), `1-WL SVS` parity (`PASS`).
- **Layout Quality:** calibrated Layer D `flow_score`, `tier`, `wire_crossings`, `wire_bends`, `text_crossings`, `aspect_ratio`, `short_jog_stubs`, `parallel_double_lines`.
- **Delta Reporting:** `delta_sem_vs_auto` (gain from `cktir.semantics` over zero-hint `auto`) and `gap_sem_vs_plan` (remaining gap vs. hand-authored `plan.json` on SerDes).
- **Feedback Loop to `cktir-flow`:** Any module where Mode B (`semantics`) fails a hard gate or exhibits a clear structural readability gap vs. Mode C is filed as a **generic `semantics_bridge` / Ring-1 engine gap** (never a circuit-specific patch in `layer_b/p4_*`).

---

## 4. Multi-Slice Execution Matrix

| Slice | Scope & Deliverables | Depends On | Est. LOC Delta | Risk | CI Impact |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **S1** | **Semantics Harness & Metrics Pipeline:** Add `use_cktir_semantics` compilation path and graceful `cktir-flow` capability check in `scripts/build_pages_showcase.py` and `scripts/_sg13g2_compare.py`; add clean-room `scripts/semantics_overlays/` loader (validating against `cktir.semantics`); emit structured `semantics_comparison_summary.json` alongside existing assets; add unit tests in `tests/test_pages_showcase.py`. | Plan Gate approval | `+180 / -20` | Low | L1 (`ruff` + `pytest`) |
| **S2** | **Coordinate-Free `cktir-semantics/v0.2` Overlays (`20` Modules):** Author clean-room, coordinate-free `.semantics.json` overlays (starting with high-signal modules: `BANDGAP_REF`, `LC_VCO`, `LC_VCO_FPLL`, `CHARGE_PUMP`, `CTLE`, `TCOIL`, `SLICER`, `PI_V4`, then completing all 20); run full 3-way benchmark and log concrete `semantics_bridge` / Ring-1 gaps in a tracked gap table. | S1 | `+450` (JSON overlays) | Low | L1 + live Pages dry-run |
| **S3** | **3-Way Interactive Comparison UI & Live Pages Deployment:** Upgrade `scripts/_pages_compare_tab.py` and `scripts/_pages_html.py` so both SKY130 SerDes and SG13G2 tabs support instant `Auto` / `cktir.semantics` / `Reference (plan.json or .sch)` switching with side-by-side metric badges; verify `.github/workflows/pages.yml` builds cleanly and deploys to `https://why250.github.io/cktir-eda/`. | S1, S2 | `+140 / -30` | Low | L1 + Pages workflow |

---

## 5. Non-Goals, Guardrails & Risk Mitigations

- **Apache-2.0 Cleanliness:** Never vendor upstream `.spice`, `.sch`, `.sym`, or PNG files from `why250/serdes_sky130` or `why250/SG13G2_2.4GHz_LC_VCO_FPLL`. Semantic overlays in `scripts/semantics_overlays/` contain strictly coordinate-free structural intent authored clean-room.
- **No Hand-Crafted Coordinates in Overlays:** Every `.semantics.json` file must conform strictly to `cktir-semantics/v0.2` (`rails`, `blocks`, `signal_paths`, `feedback_nets`, `intent_notes`, optional `constraints.match`) — zero `(x, y)`, `col`, `row`, or `plan.json` directives.
- **Backward Compatibility with Older `cktir-flow` Wheels:** Inspect `FlowSchematicCompiler.compile` signature (or catch `TypeError`) so `cktir-eda` degrades cleanly when installed against `cktir-flow<0.29` without `use_cktir_semantics`.
- **Zero Ring-2 Regressions:** Gaps uncovered by Mode B comparisons must be addressed via `cktir.semantics` / `semantics_bridge.py` / Ring-1 generic placement & routing in `cktir-flow`, never by adding topology-specific `p4_*` branches.

### Risks & Mitigations
- **Risk:** `use_cktir_semantics=True` on raw imported SPICE without explicit `blocks`/`signal_paths` produces identical output to `auto` on simple cells.
  - **Mitigation:** Report both `auto-synthesized semantics` (no overlay) and `annotated semantics` (with coordinate-free overlay) so the marginal value of semantic annotations is explicitly quantified.
- **Risk:** Pages build time increases by compiling each module in 2–3 modes.
  - **Mitigation:** `20` modules × ~0.5–1.5s/compile adds `< 30s` total to `.github/workflows/pages.yml`, well within GitHub Actions limits; offline unit tests use minimal synthetic modules and keep `pytest -q` under 10s.

---

## 6. Verification Commands & Acceptance Dashboard

### Verification Commands

```bash
# L1: lint & unit tests (including showcase 3-way contract tests)
ruff check src tests scripts
pytest -q

# L2: host integration & plugin matrix
cktir plugin-check xschem examples/diff_stage.ckt.json
cktir plugin-check all examples/diff_stage.ckt.json --matrix --format json

# Showcase dry-run (offline synthetic + live with sibling repos when available)
python3 scripts/build_pages_showcase.py --out-dir /tmp/cktir_eda_site --render-mode auto
```

### Before vs. Target Acceptance Dashboard

| Metric | Baseline (`c7b319e`) | Target (After S1–S3) |
| :--- | :---: | :---: |
| Modules compiled with `--use-cktir-semantics` | `0 / 20` | **`20 / 20`** (`12` SerDes + `8` SG13G2) |
| Mode B (`semantics`) hard-gate pass rate | Unmeasured | **`20 / 20` (`100%`)** |
| Mode B `1-WL SVS` parity | Unmeasured | **`20 / 20` (`100%`)** |
| Interactive 3-way comparison UI (`Auto` / `Semantics` / `Ref`) | Missing | Live on `https://why250.github.io/cktir-eda/` |
| Actionable `cktir-flow` Ring-1 / `semantics_bridge` gap list | None | Quantified per-module delta report (`semantics_comparison_summary.json`) |
