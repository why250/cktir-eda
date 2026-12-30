# cktir-eda

> **Ultimate Tri-Repo Mission:** Turn **pure netlist input only** (LLM-generated or open-source—solving the "Lean-proof" readability gap where AI-synthesized netlists pass simulation yet cannot be audited by humans) into **real native EDA projects** that engineers can read, hierarchically drill down, and verify against real PDK business specs. See the canonical 4-gate acceptance standard & benchmark selection rubric in [`docs/ACCEPTANCE_STANDARD.md`](docs/ACCEPTANCE_STANDARD.md) and tri-repo charter in [`why250/cktir/docs/architecture.md`](https://github.com/why250/cktir/blob/main/docs/architecture.md#tri-repository-ultimate-mission-the-lean-proof-gap).

**Live Interactive Showcase:** [SKY130 SerDes 5G (12/12) & SG13G2 FPLL Auto vs. Semantics Gallery & 4×4 Cross-EDA Matrix](https://why250.github.io/cktir-eda/)

> **Foundational Charter:** Read the position paper on **gauge-invariant analog schematic textualization** (`I(S) = E (+) M (+) T (+) G_gauge`, dual Xschem/SPICE pipelines, and PR diff contracts) in [`why250/cktir`](https://github.com/why250/cktir/blob/main/docs/papers/gauge-invariant-analog-schematic-textualization.md).

Ring-3 external EDA and interchange plugin suite for [CktIR](https://github.com/why250/cktir) (`>=5.2.0`, tested with `6.0.0`): bidirectional **Xschem (`.sch`/`.sym`/`xschemrc`)**, **KiCad (`.kicad_sch`/`.net`)**, and **LTspice (`.asc`/`.cir`)** frontends/backends, **`flow-rnl` / `flow-canvas` / `eda_source_v3`** geometry exporters, plus **`VLSIR`** protobuf interop and physical **`layout_constraints`** (ALIGN / KLayout / Netgen LVS).

## Three-Repository Ecosystem

| Repository | Subspace / Role | Core Responsibility | Install |
|---|---|---|---|
| **[`why250/cktir`](https://github.com/why250/cktir)** | $\mathcal{E} \oplus \mathcal{M}$ · Language Kernel & Contracts | Coordinate-free Circuit IR (`cktir/v0.2`), zero-hash `semantics` & `G_sig` verification, `1-WL SVS`, `ngspice`/`Xyce` `@spec` signoff kernel, MCP server (`11` core / `21` full), and `API_VERSION = 2` plugin protocols (zero runtime deps; built-in `spice`, `sky130`, `rnl`) | `pip install cktir` |
| **[`why250/cktir-flow`](https://github.com/why250/cktir-flow)** | $\mathcal{T} \to \mathcal{G}_{\text{gauge}}$ · Schematic Compiler | Pure-Python $\Lambda = 10\mathbb{Z}^2$ single-kernel schematic compiler (`auto_sketch`, `*.sketch.json` / `*.geom.json`), stateful MCP & `--llm` synthesis, Union-Find SVS referee, `ModuleGeometryPlan v2` handoff, and offline Web Viewer | `pip install "cktir[schematic]"` |
| **[`why250/cktir-eda`](https://github.com/why250/cktir-eda)** *(this repo)* | Ring-3 · Native EDA & Interchange Bridges | Bidirectional `Xschem`, `KiCad`, and `LTspice` frontends/backends, `VLSIR` & physical `layout_constraints`, plus `flow-rnl` / `flow-canvas` / `eda_source_v3` geometry exporters | `pip install "cktir[eda]"` |

## Strategic Positioning & Primary Investment

Per the [CktIR Ecosystem Strategic Positioning Charter](https://github.com/why250/cktir/blob/main/docs/architecture.md#strategic-positioning-differentiation-and-anti-wheel-reinvention), `cktir-eda` is a **primary investment pillar (~45% ecosystem effort)** alongside `why250/cktir`. See [`docs/ROADMAP.md`](docs/ROADMAP.md) for the active **Phase 1** execution plan (`Track 1A` real Xschem usability + `Track 1B` clean-room `.icproj.json` coordinate reader) and deferred `Phase 2+` scope:

- **Double down on (Phase 1 active):** closing the 5 `XschemBackend` usability & real `xschem -n -s -q` CLI extraction gaps, clean-room `.icproj.json -> ModuleGeometryPlan v2` coordinate import from external `analog-canvas` sessions, and real-world reverse de-gauging (`xschem` / SPICE -> `cktir-degauge-hints-v1` + `Module.semantics.blocks`).
- **Deferred (`Phase 2+`):** automated cross-PDK electrical-preserving `gm/Id` migration (`SKY130` <-> `IHP SG13G2` <-> `GF180`) and Spectre/CDL bridges wait until Phase 1 closes.
- **Explicit non-goals:** do not rebuild an interactive GUI schematic editor (delegate to `xschem` and `analog-canvas`), fork AGPL-3.0 upstream code, or build a physical layout engine (export constraints to ALIGN / KLayout / Netgen).

## Installation

```bash
# Install native EDA bridges (Xschem, KiCad, LTspice, flow-rnl, flow-canvas, layout_constraints)
pip install "cktir[eda]"

# Include cktir-flow automatic schematic layout handoff
pip install "cktir[eda,schematic]"

# Include optional VLSIR protobuf interoperability
pip install "cktir[vlsir]"   # or: pip install "cktir-eda[vlsir]"
```

## Bidirectional EDA & Interchange Workflows

```bash
# Import any supported EDA schematic into canonical .ckt.json (auto-detected)
cktir import-project my_amp.sch -o ir_out
cktir import-project my_amp.kicad_sch -o ir_out
cktir import-project my_amp.asc -o ir_out
cktir import-project my_amp.net --frontend kicad -o ir_out

# Materialize to any target EDA tool or interchange format
cktir materialize ir_out/my_amp.ckt.json -b xschem -o xschem_proj --layout-compiler auto
cktir materialize ir_out/my_amp.ckt.json -b kicad -o kicad_proj
cktir materialize ir_out/my_amp.ckt.json -b ltspice -o ltspice_proj
cktir materialize ir_out/my_amp.ckt.json -b flow-rnl -o rnl_out
cktir materialize ir_out/my_amp.ckt.json -b flow-canvas -o canvas_out
```

`XschemBackend.materialize()` writes a complete, hierarchically drillable Xschem project:
- `<top>.sch` + `<sub.sch>` + generated `<sub.sym>` submodule symbols
- Native `sky130` / `gf180mcu` / `ihp_sg13g2` PDK symbols and self-contained `cktir_bsrc.sym` / `cktir_vswitch.sym` / `cktir_mutual.sym` stubs
- Project-local `xschemrc` (`XSCHEM_LIBRARY_PATH` with `.` and `$PDK_ROOT`) and `devices/code_shown.sym` library blocks
- Companion `<top>.spice` netlist with 1-WL SVS verification (`verify_xschem_extraction`)

## Verified 4×4 Compatibility Matrix (`v0.5.0`)

All 16 `(source EDA -> CktIR -> target EDA -> re-import)` pairs pass `L1` (`1-WL SVS` `equivalent=True`), preserve tool-specific `extensions["xschem"|"kicad"|"ltspice"]` and `K`/`S`/`B` primitives losslessly, and achieve `L2` (`l2_reason="match"`) on SPICE-simulatable testbenches with `ngspice`:

| Source Frontend \ Target Backend | `spice` | `xschem` | `kicad` | `ltspice` |
|---|---|---|---|---|
| `spice` (`.sp`/`.cir`) | **L1 / L2** (SVS + DC) | **L3** (SVS + Project) | **L3** (SVS + Project) | **L3** (SVS + Project) |
| `xschem` (`.sch` / `xschemrc`) | **L1** (SVS) | **L3** (SVS + `extensions`) | **L3** (SVS + Project) | **L3** (SVS + Project) |
| `kicad` (`.kicad_sch` / `.net`) | **L1** (SVS) | **L3** (SVS + Project) | **L3** (SVS + `extensions`) | **L3** (SVS + Project) |
| `ltspice` (`.asc`) | **L1** (SVS) | **L3** (SVS + Project) | **L3** (SVS + Project) | **L3** (SVS + `extensions`) |

## Registered Entry Points & Python Modules

### `cktir.frontends`
- `xschem` (`XschemFrontend`) — `.sch` and `xschemrc` project directory importer with `extensions["xschem"]`
- `kicad` (`KiCadFrontend`) — `.kicad_sch` (primary auto-detect) and S-expression `.net` (`(export ` sniffed; use `--frontend kicad` when disambiguating from SPICE `.net`) with `extensions["kicad"]`
- `ltspice` (`LTspiceFrontend`) — native `.asc` schematic importer (full `R0–R270`/`M0–M270` transforms, `IOPIN` ports, directives) with `extensions["ltspice"]`

### `cktir.backends`
- `xschem` (`XschemBackend`) — D4-aligned hierarchical `.sch`/`.sym`/`xschemrc` + `.spice` emission and 1-WL SVS extraction
- `kicad` (`KiCadBackend`) — S-expression `.kicad_sch` + `.net` emission honoring `extensions["kicad"]`
- `ltspice` (`LTspiceBackend`) — native `.asc` + `.cir` emission honoring `extensions["ltspice"]`
- `flow-rnl` (`FlowRnlBackend`) — SPICE+RNL `0.4` (`@PLACE` / `@WIRE`) exporter consuming upstream `ModuleGeometryPlan` (for RNL 0.4 tools)
- `flow-canvas` (`FlowCanvasJsonBackend`) — clean-room Portable Canvas JSON exporter carrying placements, `D4` orientations, pin-to-net bindings, and orthogonal wire polylines

### Additional Ring-3 Python Modules (`cktir_eda`)
- `cktir_eda.interop_vlsir` — `VLSIR` protobuf/dict bidirectional conversion (`design_to_vlsir_package`, `export_vlsir_proto`, `import_vlsir_proto`; requires `cktir-eda[vlsir]`)
- `cktir_eda.layout_constraints` — physical layout & LVS constraint export (`export_align_constraints`, `export_klayout_constraints`, `export_netgen_lvs_bundle`)
- `cktir_eda.backend_eda_source_v3` — canonical `eda_source_v3` geometry snapshot emitter (`export_eda_source_v3`)
- `cktir_eda.xschem_layout` — clean-room Xschem wire scaling (`10Z^2 -> 20`), symbol ink-bounds obstacle avoidance, Tier-3 / `>320`-unit stub truncation, and left/right boundary port rails (`plan_xschem_ports_and_wires`)
- `cktir_eda.icproj_geometry` — clean-room Apache-2.0 `.icproj.json` & `analog-canvas-eda-source-v3` -> `ModuleGeometryPlan v2` coordinate reader (`load_icproj_geometry_plans`; also accepted via `XschemBackend.materialize(..., geometry_source=...)`)

## Roadmap

See **[`docs/ACCEPTANCE_STANDARD.md`](docs/ACCEPTANCE_STANDARD.md)** for the canonical cross-EDA / cross-PDK two-tier simulation acceptance standard (**Tier A** Bridge Parity + **Tier B** End-to-End Raw-Source Parity), and **[`docs/ROADMAP.md`](docs/ROADMAP.md)** for the single-page active plan (**Phase 1:** `Track 1A` `XschemBackend` usability & native `xschem -n -s -q` extraction gates `G1`–`G5`, `Track 1B` clean-room `.icproj.json -> ModuleGeometryPlan v2` coordinate reader; **Phase 2+ deferred:** cross-PDK `gm/Id` re-sizing and Spectre/CDL bridges).

- **Post-`v0.5.0` (`main`)**:
  - **$10\mathbb{Z}^2$ Sketch Lockfile & Xschem Grid Integration (`#35`–`#37`)**: 2× scaling of `cktir-flow` $10\mathbb{Z}^2$ geometry onto native Xschem grid, wiring `12/12` SKY130 SerDes 5G and `8/8` SG13G2 FPLL Sketch lockfiles into the live Pages showcase.
  - **Touchstone 1 Visual De-gauging Hard Gate**: Upgraded `xschem_degauge.py` from retired `semantic-layout-plan-v3` to coordinate-free `cktir-degauge-hints-v1` + `Module.semantics.blocks`, and enabled `cktir-flow@main` roundtrip verification in CI with zero skips.
  - **Cross-Repo Milestones**: See [`why250/cktir` Touchstone 1–4 Status](https://github.com/why250/cktir#roadmap-status) and [`why250/cktir-flow` ROADMAP (`M1–M18`)](https://github.com/why250/cktir-flow/blob/main/docs/ROADMAP.md).
- **Completed (`v0.5.0`)**: Ring-3 consolidation (`interop_vlsir` & `layout_constraints` migrated from `cktir`; `flow-rnl`, `flow-canvas`, and `eda_source_v3` migrated from `cktir-flow`), SSOT `cktir.semantics` consumption in the Auto vs. Semantics SKY130 SerDes + SG13G2 FPLL showcase (`#19–#24`)
- **Completed (`v0.4.0`)**: Full `K`/`S`/`B` primitive and modeled passive roundtrips across KiCad & LTspice with `4×4` SerDes verification
- **Completed (`v0.3.0`)**: [Bidirectional EDA Frontends, `extensions` Passthrough & 4×4 Compatibility Matrix Plan](docs/archive/bidirectional-frontends-and-4x4-matrix-plan.md) (`F1–F4`)
- **Completed (`v0.2.0`)**: [Xschem Project Materialization Plan](docs/archive/xschem-project-materialization-plan.md) (`E1–E4`)
