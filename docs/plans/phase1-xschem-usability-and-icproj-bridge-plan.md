# Phase 1 Milestone Plan Gate: Real Openable & CLI-Extractable Xschem Projects (`G1`–`G5`) and Clean-Room `.icproj.json` Bridge (`G6`)

- **Status:** `Plan Gate — Wave 0 (Pending Maintainer Approval)`
- **Date:** `2026-12-27`
- **Repository:** `why250/cktir-eda`
- **Baseline:** `origin/main@7176d81` (`v0.5.0`, `18` modules in `src/cktir_eda/`, `5,099` raw LOC / `4,481` non-blank LOC: `backend_xschem.py` `515` raw / `456` nb, `xschem_extract.py` `450` raw / `407` nb, `xschem_sym.py` `450` raw / `390` nb, `xschem_pdk.py` `357` raw / `315` nb, `_eda_routing.py` `262` raw / `231` nb, `xschem_project.py` `71` raw / `63` nb; `114` unit tests in GitHub Actions CI)
- **Companion Baselines (Zero Upstream Expansion):**
  - `why250/cktir` `origin/main@58d016b` (`v6.0.0`, `API_VERSION == 2`; reuse existing `cktir.schematic.api.classify_visual_nets`, `ModuleGeometryPlan`, and `import_spice` — `+0` Ring-1 LOC required)
  - `why250/cktir-flow` `origin/main@dded720` (`v0.30.0` + M18; **strictly frozen in Post-M18 Maintenance Mode** — `+0` changes)
- **Verification Runtime:** `docker.io/hpretl/iic-osic-tools:latest` (`2026.11`: `XSCHEM V3.4.8RC`, `ngspice-47`, `PDK_ROOT=/foss/pdks` with `sky130A`) for live Gates `G4`/`G5` (run locally or via parameterized `CKTIR_OPEN_EDA_SSH`), plus fast hermetic Python unit/contract tests in GitHub Actions CI.
- **Objective:** Turn netlist-only multi-module IP (`why250/serdes_sky130`, `12` blocks / `122` sheets) into readable schematics and genuinely openable, `e`-key drillable, `xschem -n -s -q` CLI-extractable SKY130 Xschem projects via the Dual-Channel `ModuleGeometryPlan v2` bus (`Track 1A` native Xschem usability & CLI parity + `Track 1B` clean-room `.icproj.json` coordinate reader).
- **Related Docs:** [`docs/ROADMAP.md`](../ROADMAP.md) · [`why250/cktir/docs/architecture.md`](https://github.com/why250/cktir/blob/main/docs/architecture.md#4-external-interactive-editor-interoperability) · [`why250/cktir/docs/improvement-plan-template.md`](https://github.com/why250/cktir/blob/main/docs/improvement-plan-template.md)

---

## 1. Code-Audited Gaps (`G1`–`G6`)

| ID | Gap Area | Current Code Evidence (`file:symbol`, `origin/main@7176d81`) | Target Production Standard |
|---|---|---|---|
| **G1** | Hierarchical sub-instance vertical tower stacking | `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch` (lines 326–335) queries `gp_placements` only `if use_folded else None`, forcing non-folded hierarchical subcircuit `.sym` instances into a single vertical stack at `inst_x = 120`. | Always consume `geometry_plan.placements` (`inst.name` or `f"inst:{inst.name}"`) scaled onto the `20`-unit Xschem grid, preserving left-to-right signal flow with overlap-free fallback only when absent. |
| **G2** | Discarded `geometry_plan.wires`, wire-body crossings & uncut long bias wires | `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch` (lines 360–408) discards `geometry_plan.wires` and re-routes all non-rail nets via `src/cktir_eda/_eda_routing.py:route_nets_orthogonal(..., max_tracks=60)`, which checks only pin points (`all_pin_coords`) rather than symbol ink bounding boxes and stretches distant bias/control nets across the sheet. | Scale/translate `geometry_plan.wires` (`10Z^2 -> 20` Xschem grid), enforce symbol ink-bounds obstacle avoidance (`0` wire-body crossings), and truncate `VisualNetTiers.tier3_stub_nets` (`cktir.schematic.api.classify_visual_nets`) plus nets spanning `> 4` device pitches (`> 320` Xschem units) into local `lab_pin.sym` stubs. |
| **G3** | Overlapping `R0` port & net-label glyphs | `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch` (`_emit_pin_sym`, lines 311–319) stamps `devices/ipin.sym`, `devices/opin.sym`, and `devices/lab_pin.sym` directly at `(px, py)` with hardcoded `0 0` (`R0`), overlapping device/subcircuit bodies and scattering module ports inside the core. | Place top-level `ipin`/`opin`/`iopin` on aligned left/right schematic boundary rails and emit outward-oriented (`R0` vs `MY`) `20`-unit leader stubs for `lab_pin.sym` with `0` symbol-body overlaps. |
| **G4** | Native `xschem -n -s -q` SKY130 micron scaling, `@spiceprefix` & `xschemrc` gaps | (a) `src/cktir_eda/backend_xschem.py:verify_eda_roundtrip_svs` (lines 482–497) checks the companion `.spice` file (`verification_method="companion_netlist"`) rather than real `xschem` binary extraction. (b) `src/cktir_eda/xschem_pdk.py:resolve_xschem_device_symbol` (lines 226–230) writes SI suffixes (`W=1u`, `L=150n`) into `sky130_fd_pr/*.sym`, whereas real `/foss/pdks/sky130A/libs.tech/xschem/sky130_fd_pr/nfet_01v8.sym` evaluates Tcl `expr('int((@nf + 1)/2) * @W / @nf * 0.29')` for `ad`/`as`/`pd`/`ps`/`nrd`/`nrs` using dimensionless microns (`W=1`, `L=0.15`) under `.option scale=1e-6` and sets `spiceprefix=X` (causing `XM1` refs to double-prefix to `XXM1` unless normalized). (c) `src/cktir_eda/xschem_project.py:write_xschemrc` & `render_code_blocks` (lines 17, 23–52) append to preloaded container `XSCHEM_LIBRARY_PATH` entries (e.g., `ihp-sg13g2` in `iic-osic-tools`) instead of prioritizing project-local + target PDK paths and emit unquoted shell-style `$PDK_ROOT` paths. | Normalize SKY130 dimensions to dimensionless microns (`W=1`, `L=0.15`), normalize `spiceprefix=X` device refs so Xschem emits `XM1` (never `XXM1`), emit self-sufficient `xschemrc` & ngspice-compatible `.lib` directives, and pass real `xschem -n -s -q` CLI extraction + `1-WL SVS` across `12/12` `why250/serdes_sky130` blocks plus `ngspice-47` simulation parity on `3` representative blocks (`ctle_5g`, `slicer_5g`, `cp_v5`). |
| **G5** | Unverified hierarchy drill-down & unbound-symbol safety | Needs automated verification of `0` unbound symbols / missing `<sub.sch>` targets plus quick human visual confirmation without wasting tokens on Agent GUI recording. | Run automated headless `xschem` drill-down & `zoom_full center; print svg` check in `scripts/verify_serdes_native_xschem.py`, followed by a quick manual user `e`/`Ctrl-e` GUI spot-check (any 15s README GIF is an optional human-recorded showcase asset, not a blocking gate). |
| **G6** (`Track 1B`) | Missing clean-room `.icproj.json` / `eda-source-v3` -> `ModuleGeometryPlan v2` reader | `src/cktir_eda/backend_eda_source_v3.py` exports `analog-canvas-eda-source-v3`, but `cktir-eda` lacks the reverse reader to ingest layouts polished in external `analog-canvas` sessions (`.icproj.json` or `analog-canvas-eda-source-v3`) into `ModuleGeometryPlan v2` for `XschemBackend`. | Add clean-room Apache-2.0 `src/cktir_eda/icproj_geometry.py` mapping `.icproj.json` `documents[]` and `analog-canvas-eda-source-v3` placements, `{rotation, mirror}` transforms, and orthogonal wire polylines into `ModuleGeometryPlan v2` (`grid_step=10.0`, `geometry_plan_version=2`). |

---

## 2. Wave DAG & Disjoint Write-Set Execution Matrix

| Wave | PR | Repo & Branch | Fixes | Depends On | Parallel With | Allowed Write-Set (Disjoint Within Wave) | `+LOC` Quota (nb / cap `<= 600` raw) | Risk | CI Impact |
|---|---|---|---|---|---|---|---|---|---|
| **Wave 0** | **PR-0** | `cktir-eda` `docs/phase1-xschem-usability-plan-gate` | Plan Gate | `origin/main@7176d81` | None (unlocks Wave 1) | `docs/plans/phase1-xschem-usability-and-icproj-bridge-plan.md`, `docs/ROADMAP.md` | `0` `src/` LOC | Low | `docs-only` (`~5s`) |
| **Wave 1A** | **PR-1A** | `cktir-eda` `feat/phase1-xschem-layout-bounds-stubs` | `G2`, `G3` (layout engine) | `PR-0` | `PR-1B`, `PR-1C` | `src/cktir_eda/xschem_layout.py` (new), `tests/test_phase1_xschem_layout.py` (new) | `<= +250` nb (`<= 300` raw) | Medium | `+5s` |
| **Wave 1B** | **PR-1B** | `cktir-eda` `feat/phase1-sky130-native-xschem-pdk` | `G4` (PDK scaling & `xschemrc`) | `PR-0` | `PR-1A`, `PR-1C` | `src/cktir_eda/xschem_pdk.py`, `src/cktir_eda/xschem_project.py`, `src/cktir_eda/xschem_extract.py` (readback micron awareness only), `tests/test_phase1_sky130_native_xschem.py` (new) | `<= +140` nb (`xschem_pdk <= 480` raw, `xschem_project <= 160` raw, `xschem_extract <= 480` raw) | Medium | `+5s` |
| **Wave 1C** | **PR-1C** | `cktir-eda` `feat/phase1-icproj-geometry-reader` | `G6` (`Track 1B`) | `PR-0` | `PR-1A`, `PR-1B` | `src/cktir_eda/icproj_geometry.py` (new), `tests/test_phase1_icproj_geometry.py` (new) | `<= +220` nb (`<= 270` raw) | Low | `+5s` |
| **Wave 2** | **PR-2** | `cktir-eda` `feat/phase1-xschem-join-and-serdes-signoff` | `G1`, join `1A`–`1C`, `G4`/`G5` live sign-off | `PR-1A`, `PR-1B`, `PR-1C` | None | `src/cktir_eda/backend_xschem.py`, `src/cktir_eda/__init__.py`, `scripts/verify_serdes_native_xschem.py` (new), `tests/test_phase1_xschem_end_to_end.py` (new), `docs/ROADMAP.md`, `README.md`, `CHANGELOG.md` | `<= +90` nb in `src/` (`backend_xschem <= 560` raw) | Medium | `+10s` (hermetic CI; live container script opt-in) |

**Forbidden cross-Wave overlap:** Wave 1A, 1B, and 1C must **never** touch `src/cktir_eda/backend_xschem.py`, `src/cktir_eda/__init__.py`, `docs/ROADMAP.md`, `README.md`, `CHANGELOG.md`, `why250/cktir`, or `why250/cktir-flow`.

---

## 3. Per-Track Specifications

### PR-1A (`Wave 1A`): Clean-Room Xschem Wire Translation, Ink-Bounds Avoidance & Outward Port/Stub Layout
- **Fixes Gaps:** `G2`, `G3` (layout planning module)
- **Branch & Base:** `feat/phase1-xschem-layout-bounds-stubs` from `origin/main` (post-Wave 0)
- **Allowed Write-Set:** `src/cktir_eda/xschem_layout.py` (new), `tests/test_phase1_xschem_layout.py` (new)
- **Forbidden Shared Files:** `backend_xschem.py`, `xschem_pdk.py`, `xschem_project.py`, `xschem_extract.py`, `icproj_geometry.py`, `__init__.py`, `docs/ROADMAP.md`, `README.md`, `CHANGELOG.md`
- **`+LOC` Quota:** `<= +250` nb (`<= 300` raw)
- **Interface Contracts (`src/cktir_eda/xschem_layout.py`):**
  ```python
  @dataclass(frozen=True)
  class XschemObstacleBox:
      x_min: float
      y_min: float
      x_max: float
      y_max: float
      owner: str

  @dataclass(frozen=True)
  class XschemPinPlacement:
      sym_path: str
      x: int
      y: int
      rot: int
      mir: int
      name: str
      lab: str
      leader_wire: tuple[int, int, int, int] | None

  def plan_xschem_ports_and_wires(
      mod: Module,
      *,
      placed_boxes: Sequence[XschemObstacleBox],
      pin_coords: Mapping[str, list[tuple[str, int, int, str]]],
      geometry_plan: ModuleGeometryPlan | None,
      grid_step: float = 20.0,
      max_wire_span: float = 320.0,
  ) -> tuple[list[tuple[int, int, int, int, str]], list[XschemPinPlacement]]: ...
  ```
- **Implementation Steps:**
  1. Classify nets with `cktir.schematic.api.classify_visual_nets(mod)` so `tier3_stub_nets` (rails, bulk-only ties, clocks, digital/high-fanout nets) are never stretched as sheet-spanning solid wires.
  2. When `geometry_plan.wires` is present, scale segments onto the `20`-unit Xschem grid, clip/drop any segment crossing a foreign `XschemObstacleBox`, and fall back to obstacle-aware orthogonal routing only for missing or clipped Tier-1 nets.
  3. Truncate any non-local net whose bounding-box Manhattan span exceeds `max_wire_span` (`320.0`, `~4` device pitches) into outward-oriented `lab_pin.sym` stubs with `20`-unit leader wires.
  4. Place top-level `ipin.sym` on an aligned left boundary rail (`R0`), `opin.sym` on an aligned right boundary rail (`MY` / outward), and `iopin.sym` clear of all `placed_boxes`.
- **Non-Goals:** Do not modify `backend_xschem.py` or `xschem_pdk.py`; do not call `cktir-flow` internals.
- **Risk & Mitigation:** *Risk:* Tightly packed subcircuits leave zero corridor around an obstacle box. *Mitigation:* Gracefully emit an outward `lab_pin.sym` stub for the colliding endpoint rather than drawing a wire across a device body or failing compilation.
- **Verification Commands & DoD:**
  ```bash
  ruff check src tests
  pytest -q tests/test_phase1_xschem_layout.py
  ```
  - Assert `0` wire-segment intersections with foreign `XschemObstacleBox` interiors, `0` pin/label placements inside `placed_boxes`, all `> 320`-unit Tier-3/bias nets converted to outward `lab_pin.sym` stubs, and left/right boundary alignment of top-level `ipin`/`opin` ports.

### PR-1B (`Wave 1B`): Native SKY130 Micron Scaling, `@spiceprefix=X` Normalization & Self-Sufficient `xschemrc`
- **Fixes Gap:** `G4` (PDK symbol attributes, `xschemrc`, `.lib` block & readback scaling)
- **Branch & Base:** `feat/phase1-sky130-native-xschem-pdk` from `origin/main` (post-Wave 0)
- **Allowed Write-Set:** `src/cktir_eda/xschem_pdk.py`, `src/cktir_eda/xschem_project.py`, `src/cktir_eda/xschem_extract.py`, `tests/test_phase1_sky130_native_xschem.py` (new)
- **Forbidden Shared Files:** `backend_xschem.py`, `xschem_layout.py`, `icproj_geometry.py`, `__init__.py`, `docs/ROADMAP.md`, `README.md`, `CHANGELOG.md`
- **`+LOC` Quota:** `<= +140` nb (`xschem_pdk <= 480` raw, `xschem_project <= 160` raw, `xschem_extract <= 480` raw)
- **Interface Contracts:**
  ```python
  def format_sky130_micron_value(val: str) -> str: ...
  def normalize_xschem_spiceprefix_ref(ref: str, *, sym_path: str) -> str: ...
  ```
- **Implementation Steps:**
  1. Convert SI-suffixed SKY130 geometry parameters (`"1u"` / `"1e-6"` -> `"1"`, `"150n"` -> `"0.15"`, `"0.5u"` -> `"0.5"`) inside `resolve_xschem_device_symbol` for `sky130_fd_pr/*` symbols while leaving `{PARAM}` expressions untouched; keep Python extraction (`xschem_extract.py`) roundtrip-aware so micron-formatted SKY130 attributes compare cleanly under `verify_xschem_extraction`.
  2. Normalize device `name=` attributes when targeting SKY130 symbols carrying `spiceprefix=X` (e.g., `XM1` -> `name=M1`) so real Xschem emits `XM1` rather than double-prefixed `XXM1`.
  3. Update `write_xschemrc` to prepend project-local `.` and `$env(PDK_ROOT)/<pdk_xschem_subdir>` ahead of (or isolating against) preloaded container `XSCHEM_LIBRARY_PATH` entries (e.g., `ihp-sg13g2` in `iic-osic-tools`), and update `render_code_blocks` to emit ngspice-compatible `.lib` directives resolving `$::env(PDK_ROOT)` cleanly.
- **Non-Goals:** Do not change `gf180mcu` or `ihp_sg13g2` sizing rules beyond keeping existing tests green; do not perform cross-PDK `gm/Id` resizing (`Phase 2+` deferred).
- **Risk & Mitigation:** *Risk:* Existing unit tests assert `W=1u` or `name=XM1` strings in older SKY130 snapshots. *Mitigation:* Check all existing `test_xschem_pdk_and_serdes.py` and `test_serdes_4x4_roundtrip.py` expectations; keep dimensionless micron formatting strictly scoped to `sky130_fd_pr/*` symbols where Xschem's `expr(...)` requires microns, and preserve `1-WL SVS` parity.
- **Verification Commands & DoD:**
  ```bash
  ruff check src tests
  pytest -q tests/test_phase1_sky130_native_xschem.py tests/test_xschem_pdk_and_serdes.py tests/test_frontends_xschem.py tests/test_serdes_4x4_roundtrip.py
  ```
  - Assert `format_sky130_micron_value("1u") == "1"`, `format_sky130_micron_value("150n") == "0.15"`, `format_sky130_micron_value("{W_IN}") == "{W_IN}"`, `normalize_xschem_spiceprefix_ref("XM1", sym_path="sky130_fd_pr/nfet_01v8.sym") == "M1"`, and zero regressions on existing SerDes/4x4 tests.

### PR-1C (`Wave 1C`): Clean-Room `.icproj.json` & `eda-source-v3` -> `ModuleGeometryPlan v2` Coordinate Reader (`Track 1B`)
- **Fixes Gap:** `G6`
- **Branch & Base:** `feat/phase1-icproj-geometry-reader` from `origin/main` (post-Wave 0)
- **Allowed Write-Set:** `src/cktir_eda/icproj_geometry.py` (new), `tests/test_phase1_icproj_geometry.py` (new)
- **Forbidden Shared Files:** `backend_xschem.py`, `backend_eda_source_v3.py`, `xschem_layout.py`, `xschem_pdk.py`, `xschem_project.py`, `xschem_extract.py`, `__init__.py`, `docs/ROADMAP.md`, `README.md`, `CHANGELOG.md`
- **`+LOC` Quota:** `<= +220` nb (`<= 270` raw)
- **Interface Contracts (`src/cktir_eda/icproj_geometry.py`):**
  ```python
  def load_icproj_geometry_plans(
      source: Path | Mapping[str, Any],
      design: Design | None = None,
  ) -> dict[str, ModuleGeometryPlan]: ...
  ```
- **Implementation Steps:**
  1. Support two user-exported JSON shapes with zero third-party deps (stdlib `json` only):
     - Portable `.icproj.json` (`documents[]` with instances, placements, `{rotation, mirror}` transforms, and orthogonal wire routes/bends).
     - `analog-canvas-eda-source-v3` payloads (matching the clean-room schema already targeted by `src/cktir_eda/backend_eda_source_v3.py`).
  2. Map `{rotation, mirror}` strictly onto canonical `D4` orientations (`R0`, `R90`, `R180`, `R270`, `MY`, `MX`, `MYR90`, `MXR90`) and snap coordinates onto `grid_step=10.0`, emitting `ModuleGeometryPlan(..., geometry_plan_version=2)`.
  3. Reject unsupported schema versions or malformed coordinates with explicit `ValueError` messages; ignore styling/UI/cloud metadata cleanly.
- **Non-Goals:** Never read, copy, or vendor AGPL-3.0 code or symbol SVG artwork from `analog-canvas`; never depend on Node.js or `rnl core 0.6`.
- **Risk & Mitigation:** *Risk:* External `.icproj.json` schema evolution breaks strict key lookup. *Mitigation:* Read only stable structural fields (`documents`, `instances`, `placement`, `wires`/`routes`) with defensive validation and optional `design` ref-matching so mismatched references fail fast instead of emitting shifted schematics.
- **Verification Commands & DoD:**
  ```bash
  ruff check src tests
  pytest -q tests/test_phase1_icproj_geometry.py
  ```
  - Assert clean roundtrip against a synthetic hermetic `.icproj.json` fixture and an `analog-canvas-eda-source-v3` payload produced by `backend_eda_source_v3.py`, verifying `grid_step == 10.0`, `geometry_plan_version == 2`, exact `D4` orientations, and finite orthogonal wire segments.

### PR-2 (`Wave 2`): Shared-Hub Join (`G1` + `1A`–`1C`) & Live `iic-osic-tools` `serdes_sky130` Verification (`G4`/`G5`)
- **Fixes Gaps:** `G1`, integrates `PR-1A`/`1B`/`1C`, completes live `G4`/`G5` sign-off
- **Branch & Base:** `feat/phase1-xschem-join-and-serdes-signoff` from `origin/main` (after `PR-1A`, `PR-1B`, and `PR-1C` merge)
- **Allowed Write-Set:** `src/cktir_eda/backend_xschem.py`, `src/cktir_eda/__init__.py`, `scripts/verify_serdes_native_xschem.py` (new), `tests/test_phase1_xschem_end_to_end.py` (new), `docs/ROADMAP.md`, `README.md`, `CHANGELOG.md`
- **Forbidden Shared Files:** `why250/cktir` (except optional docs-only GIF slot PR after sign-off), `why250/cktir-flow`
- **`+LOC` Quota:** `<= +90` nb in `src/` (`backend_xschem.py <= 560` raw)
- **Implementation Steps:**
  1. **Fix `G1`:** In `XschemBackend.render_xschem_sch`, consume `gp_placements.get(inst.name) or gp_placements.get(f"inst:{inst.name}")` unconditionally whenever `geometry_plan` is supplied (remove the `if use_folded else None` gate).
  2. Delegate port rail placement, outward `lab_pin.sym` stubs, wire translation, and symbol ink-bounds obstacle avoidance to `xschem_layout.plan_xschem_ports_and_wires(...)`.
  3. Export `load_icproj_geometry_plans` from `cktir_eda/__init__.py` and accept optional `geometry_source: Path | None = None` in `XschemBackend.materialize()` so users can materialize `.icproj.json` layouts directly into Xschem projects.
  4. Add `scripts/verify_serdes_native_xschem.py` invoking real `xschem -n -s -q` (locally or via `docker`/`podman run --rm --security-opt label=disable --userns=keep-id -v "$WORK:/work" --workdir /work docker.io/hpretl/iic-osic-tools:latest --skip bash`, optionally wrapped with `CKTIR_OPEN_EDA_SSH`), running `1-WL SVS` across `12/12` `why250/serdes_sky130` blocks and `ngspice-47` simulation checks on `ctle_5g`, `slicer_5g`, and `cp_v5`.
  5. Verify `G5` via automated headless hierarchy/unbound-symbol + static SVG checks in `scripts/verify_serdes_native_xschem.py`, plus manual user `e`/`Ctrl-e` GUI spot-check (README GIF optional/human-only), and update `docs/ROADMAP.md` + `CHANGELOG.md`.
- **Verification Commands & DoD:**
  ```bash
  ruff check src tests scripts
  pytest -q
  # Live container verification (when iic-osic-tools is available locally or via CKTIR_OPEN_EDA_SSH):
  python scripts/verify_serdes_native_xschem.py --serdes-repo ../serdes_sky130 --blocks all --sim-blocks ctle_5g,slicer_5g,cp_v5
  ```
  - All `114+` CI tests pass; `12/12` `serdes_sky130` blocks extract cleanly via real `xschem -n -s -q` with `1-WL SVS` equivalence; `3/3` simulation blocks pass `ngspice-47` parity; `G5` drill-down confirmed with `0` missing-symbol red boxes.

---

## 4. Quantitative Acceptance Dashboard

| Metric / Gate | Current Baseline (`origin/main@7176d81`) | Target After Phase 1 |
|---|---|---|
| Non-folded hierarchical sub-instance vertical tower stacking (`G1`) | Always piles at `inst_x = 120` when `use_folded=False` | `0` towers when `geometry_plan` carries instance coordinates |
| Wire crossings over foreign symbol ink bounding boxes (`G2`) | Unbounded (router checks pin coords only) | `0` wire-body crossings; Tier-3 / `> 320`-unit nets truncated to stubs |
| Port / `lab_pin` glyphs overlapping symbol bodies (`G3`) | Hardcoded `0 0` (`R0`) at `(px, py)` | `0` overlaps; left/right aligned `ipin`/`opin` boundary rails |
| Native `xschem -n -s -q` (`V3.4.8RC`, `sky130A`) extraction `1-WL SVS` (`G4`) | Not verified (`companion_netlist` only; `W=1u`/`XM1` mismatch) | `12/12` `why250/serdes_sky130` PASS (`0` `XXM1`, dimensionless microns) |
| `ngspice-47` simulation parity on Xschem-extracted netlists (`G4`) | Not verified | `3/3` PASS (`ctle_5g`, `slicer_5g`, `cp_v5`) |
| Xschem `e`-key drill-down & unbound-symbol check (`G5`) | Unverified | Automated headless `0` unbound-symbol / `0` missing `<sub.sch>` + non-blank SVG + manual user GUI spot-check (README GIF optional) |
| Clean-room `.icproj.json` / `eda-source-v3` -> Xschem roundtrip (`G6`) | Forward export only (`backend_eda_source_v3.py`) | `load_icproj_geometry_plans` -> `XschemBackend` roundtrip SVS PASS |
| Per-module LOC cap (`src/cktir_eda/*.py`) | Max `515` raw (`backend_xschem.py`) | Every module `<= 600` raw LOC (`backend_xschem.py <= 560`) |

---

## 5. Hard Guardrails & Non-Goals

- **`why250/cktir-flow` stays strictly frozen** in Post-M18 Maintenance Mode (`+0` edits; enforced by `test_post_m18_maintenance_mode_sketch_module_and_plan_freeze`).
- **`why250/cktir` Ring-1 stays unchanged** (`+0` Ring-1 LOC; reuse existing `classify_visual_nets`, `ModuleGeometryPlan`, and `import_spice`).
- **License & clean-room boundary:** Apache-2.0 only; zero AGPL-3.0 code, symbol artwork, or Node.js runtime vendored from `analog-canvas`.
- **Zero private environment leaks:** Keep container scripts parameterized (`CKTIR_OPEN_EDA_SSH`, `PDK_ROOT`); never commit hostnames, private IPs, proxy URLs, or credentials.
- **Deferred (`Phase 2+`):** Automated cross-PDK electrical-preserving `gm/Id` re-sizing (`SKY130 <-> IHP SG13G2 <-> GF180MCU`) and Spectre (`.scs`) / CDL de-gauging remain blocked until `G1`–`G6` close.

---

## 6. Per-Track Handoff Packets (Copy-Paste for Parallel Wave 1 Sessions)

```text
Track / Wave: PR-1A (Wave 1A — parallel with PR-1B, PR-1C)
Repository & branch: why250/cktir-eda, feat/phase1-xschem-layout-bounds-stubs, base origin/main (post-Wave 0)
Plan path: docs/plans/phase1-xschem-usability-and-icproj-bridge-plan.md
Allowed write-set: src/cktir_eda/xschem_layout.py, tests/test_phase1_xschem_layout.py
Forbidden shared files: backend_xschem.py, xschem_pdk.py, xschem_project.py, xschem_extract.py, icproj_geometry.py, __init__.py, docs/ROADMAP.md, README.md, CHANGELOG.md
+LOC quota & stop conditions: <= +250 nb (<= 300 raw); stop if any module > 600 raw LOC or touches forbidden files
Verification commands: ruff check src tests; pytest -q tests/test_phase1_xschem_layout.py
```

```text
Track / Wave: PR-1B (Wave 1B — parallel with PR-1A, PR-1C)
Repository & branch: why250/cktir-eda, feat/phase1-sky130-native-xschem-pdk, base origin/main (post-Wave 0)
Plan path: docs/plans/phase1-xschem-usability-and-icproj-bridge-plan.md
Allowed write-set: src/cktir_eda/xschem_pdk.py, src/cktir_eda/xschem_project.py, src/cktir_eda/xschem_extract.py, tests/test_phase1_sky130_native_xschem.py
Forbidden shared files: backend_xschem.py, xschem_layout.py, icproj_geometry.py, __init__.py, docs/ROADMAP.md, README.md, CHANGELOG.md
+LOC quota & stop conditions: <= +140 nb (xschem_pdk <= 480 raw, xschem_project <= 160 raw, xschem_extract <= 480 raw)
Verification commands: ruff check src tests; pytest -q tests/test_phase1_sky130_native_xschem.py tests/test_xschem_pdk_and_serdes.py tests/test_frontends_xschem.py tests/test_serdes_4x4_roundtrip.py
```

```text
Track / Wave: PR-1C (Wave 1C — parallel with PR-1A, PR-1B)
Repository & branch: why250/cktir-eda, feat/phase1-icproj-geometry-reader, base origin/main (post-Wave 0)
Plan path: docs/plans/phase1-xschem-usability-and-icproj-bridge-plan.md
Allowed write-set: src/cktir_eda/icproj_geometry.py, tests/test_phase1_icproj_geometry.py
Forbidden shared files: backend_xschem.py, backend_eda_source_v3.py, xschem_layout.py, xschem_pdk.py, xschem_project.py, xschem_extract.py, __init__.py, docs/ROADMAP.md, README.md, CHANGELOG.md
+LOC quota & stop conditions: <= +220 nb (<= 270 raw); zero AGPL-3.0 code/artwork or third-party deps
Verification commands: ruff check src tests; pytest -q tests/test_phase1_icproj_geometry.py
```

```text
Track / Wave: PR-2 (Wave 2 — after PR-1A, PR-1B, PR-1C merge)
Repository & branch: why250/cktir-eda, feat/phase1-xschem-join-and-serdes-signoff, base origin/main (post-Wave 1)
Plan path: docs/plans/phase1-xschem-usability-and-icproj-bridge-plan.md
Allowed write-set: src/cktir_eda/backend_xschem.py, src/cktir_eda/__init__.py, scripts/verify_serdes_native_xschem.py, tests/test_phase1_xschem_end_to_end.py, docs/ROADMAP.md, README.md, CHANGELOG.md
Forbidden shared files: why250/cktir, why250/cktir-flow
+LOC quota & stop conditions: <= +90 nb in src/ (backend_xschem.py <= 560 raw)
Verification commands: ruff check src tests scripts; pytest -q; python scripts/verify_serdes_native_xschem.py --serdes-repo ../serdes_sky130 --blocks all --sim-blocks ctle_5g,slicer_5g,cp_v5
```
