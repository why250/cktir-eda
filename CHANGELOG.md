# Changelog

## [Unreleased] - 2026-12-27

### Added & Changed (Phase 1 Waves 1–2: Xschem Usability `G1`–`G4` & Clean-Room `.icproj.json` Reader `G6`)
- **Unconditional Hierarchical Placement & Layout Join (`G1`–`G3`, `src/cktir_eda/backend_xschem.py`, `src/cktir_eda/xschem_layout.py`)**:
  - Removed the `if use_folded` gate on `geometry_plan.placements` for non-folded hierarchical subcircuit instances (`G1`) and scaled `10Z^2 -> 20` Xschem grid coordinates cleanly.
  - Added `xschem_layout.plan_xschem_ports_and_wires` for `10Z^2 -> 20` wire translation, strict symbol ink-bounds obstacle avoidance, Tier-3 / `>320`-unit outward `lab_pin.sym` stub truncation, and aligned left/right `ipin`/`opin`/`iopin` boundary rails with cross-net stub collision protection.
- **Native SKY130 Xschem CLI Compatibility (`G4`, `src/cktir_eda/xschem_pdk.py`, `src/cktir_eda/xschem_project.py`, `src/cktir_eda/xschem_extract.py`, `scripts/verify_serdes_native_xschem.py`)**:
  - Added `format_sky130_micron_value`, `sky130_micron_to_si`, and `normalize_xschem_spiceprefix_ref` (`XM1 -> name=M1`, dimensionless micron `W`/`L` for `sky130_fd_pr/*` while preserving `{PARAM}` and `1-WL SVS` readback parity).
  - Updated `write_xschemrc` to reset/prioritize project-local and target `$env(PDK_ROOT)` paths over preloaded container libraries, updated `render_code_blocks` to `$::env(PDK_ROOT)`, and added parameterized `scripts/verify_serdes_native_xschem.py` for live `iic-osic-tools` `12/12` `serdes_sky130` extraction + `3/3` `ngspice-47` verification.
- **`serdes_sky130` 71-File Sandbox Audit Hardening (`src/cktir_eda/xschem_pdk.py`, `src/cktir_eda/xschem_layout.py`, `src/cktir_eda/xschem_extract.py`)**:
  - Normalized 2-character SKY130 `spiceprefix=X` refs (`Xc`/`Xr`/`Xq` -> `c`/`r`/`q` while keeping `X1` intact) so Xschem netlists never emit `XX*` prefixes.
  - Added PDK `npn`/`pnp` BJT (`C`/`B`/`E`) and `diode` (`A`/`K`) symbol/pin-offset handling in `xschem_pdk.py` plus `sky130_fd_pr__` model prefix reconstruction in `xschem_extract.py`.
  - Preserved behavioral `bsrc` expressions stored in `dev.params["V"|"I"]` (stripping literal outer quotes) instead of falling back to `value=V=0`.
  - Added `x`/`y`-indexed foreign-net pin and wire-segment collision avoidance in `xschem_layout.py` plus a box-relaxed foreign-net-safe fallback in `_plan_outward_stub`, achieving `71/71` `materialize` + drill-down + zero `XX`-prefix pass (`68/71` full flattened SVS + `3/71` exact module-by-module parity) across `why250/serdes_sky130`.
- **Clean-Room `.icproj.json` & `eda-source-v3` Coordinate Reader (`G6`, `src/cktir_eda/icproj_geometry.py`)**:
  - Added stdlib-only `load_icproj_geometry_plans` (exported from `cktir_eda` and integrated via `XschemBackend.materialize(..., geometry_source=...)`) producing `ModuleGeometryPlan v2` (`grid_step=10.0`, canonical `D4` orientations, finite orthogonal wire segments).

## [0.4.0] - 2026-12-15
- **Full `K`/`S`/`B` Primitive & Modeled Passive Roundtrip in KiCad & LTspice (`src/cktir_eda/backends_eda.py`, `src/cktir_eda/frontend_kicad.py`, `src/cktir_eda/frontend_ltspice.py`)**:
  - Added lossless `mutual` (`K`, emitted as KiCad `(text ...)` / `.net` `Simulation_SPICE:K` and LTspice `TEXT ... !K...`), `vswitch` (`S`, `Simulation_SPICE:VSWITCH` / LTspice `sw`), and `bsrc` (`B`, `Simulation_SPICE:BV` / LTspice `bv`) support across KiCad and LTspice backends and frontends.
  - Preserved PDK model/sizing parameters (`md`, `w`, `l`, `m`, `nf`) on modeled passives (`res`, `cap`, `ind`, `diode`, `vswitch`) and MOSFETs, and aligned LTspice hierarchical subcircuit pin ordering (`sorted(inst.pin_bindings.items())`) with `LTspiceFrontend` port ordering.
  - Added `tests/test_serdes_4x4_roundtrip.py` verifying all 16 pairs of the 4×4 bidirectional matrix (`SPICE`/`Xschem`/`KiCad`/`LTspice`) on `SERDES_TCOIL_CTLE_TOP` (`14 devices, 12 nets, 8 root ports`) plus standalone `K`/`S`/`B` roundtrips.

## [0.3.1] - 2026-12-15
- **Preserve MOSFET Multipliers (`m`, `nf`) in KiCad & LTspice Roundtrips (`src/cktir_eda/backends_eda.py`, `src/cktir_eda/frontend_kicad.py`)**: Serialized `m=` and `nf=` parameters in `KiCadBackend` (`.kicad_sch` / `.net`) and `LTspiceBackend` (`.asc`) and parsed them in `KiCadFrontend`, fixing `1-WL SVS` parity on multiplied MOSFET designs such as `cktir/examples/diff_stage.ckt.json`.

## [0.3.0] - 2026-12-14

### Added
- **Symmetric `cktir.frontends` Plugins (`F1–F3`)**:
  - `XschemFrontend` (`src/cktir_eda/frontend_xschem.py`): imports Xschem `.sch` files and `xschemrc` project directories (flat and hierarchical) into canonical `.ckt.json`, capturing non-default `extensions["xschem"]` (`symbol`, `format`, extra attributes).
  - `KiCadFrontend` (`src/cktir_eda/frontend_kicad.py`): imports KiCad `.kicad_sch` schematics (balanced S-expression parser, orthogonal T-junction DSU, `global_label` ports, hierarchical sheets) and S-expression `.net` netlists (`(export ` content sniffing), preserving `extensions["kicad"]` (`lib_id`, `footprint`).
  - `LTspiceFrontend` (`src/cktir_eda/frontend_ltspice.py`): imports native LTspice `.asc` schematics (`WIRE`, `FLAG`, `IOPIN`, `SYMBOL`, `SYMATTR`, `TEXT !...` directives, `R0–R270`/`M0–M270` pin transforms), preserving `extensions["ltspice"]` (`symbol`, `spice_model`, `directives`).
  - Shared canonical `.ckt.json` serialization & DSU helper (`src/cktir_eda/_frontend_io.py`).
- **Lossless `extensions` Passthrough in Backends (`F1–F3`)**: `resolve_xschem_device_symbol` / `resolve_xschem_symbol`, `KiCadBackend`, and `LTspiceBackend` honor `extensions["xschem"|"kicad"|"ltspice"]` overrides (from both module-level `extensions[ns]["devices"][ref]` and in-memory `Device.extensions`), resolve module parameters during emission, and emit explicit port markers (`global_label` / `IOPIN`) and 4-pin KiCad MOSFET bulk connections.
- **Entry-Point Registration & 4×4 Compatibility Matrix (`F4`)**: Registered `xschem`, `kicad`, and `ltspice` under `[project.entry-points."cktir.frontends"]`, bumped dependency to `cktir>=5.2.0`, and added `tests/test_bidirectional_4x4_matrix.py` verifying all 16 `(source -> CktIR -> target -> re-import)` pairs (`1-WL SVS`), lossless `extensions` roundtrips, live `ngspice` `L2` DC parity, CLI `import-project` auto-detection, and `<= 600` LOC / zero extra dependency guardrails.

## [0.2.0] - 2026-12-14

### Added
- **Submodule `.sym` Materializer (`src/cktir_eda/xschem_sym.py`)**: Automatically generates `<mod>.sym` for every non-root submodule with grid-snapped `L`/`R`/`T`/`B` pins (`render_xschem_sym`) and sibling `.sym` pin extraction (`parse_xschem_sym_pins`) for hierarchical SVS verification.
- **PDK Symbol Catalog & SerDes `K`/`S`/`B` Stubs (`src/cktir_eda/xschem_pdk.py`)**: Maps `sky130`, `gf180mcu`, and `ihp_sg13g2` models to native PDK `.sym` paths + dimensional parameters (`W`, `L`, `nf`, `mult`, `mf`) and emits self-contained `cktir_bsrc.sym`, `cktir_vswitch.sym`, and `cktir_mutual.sym` stubs with zero fallback to `devices/res.sym`.
- **Project-Ready `xschemrc` & `code_shown.sym` (`src/cktir_eda/xschem_project.py`)**: Automatically generates project-local `xschemrc` (`XSCHEM_LIBRARY_PATH` with `.` and `env(PDK_ROOT)`) and `devices/code_shown.sym` library blocks in `<root>.sch` with automatic PDK inference.
- **SerDes & Hierarchical Roundtrip Suite (`tests/test_xschem_pdk_and_serdes.py`)**: Curated `serdes_sky130` hierarchical charge-pump/loop-filter and `K`/`S`/`B` roundtrip tests plus optional headless `xschem -n -q` netlist check.

## [0.1.0] - 2026-12-14

### Added
- Initial standalone `cktir-eda` plugin package extracted from `cktir` (`v5.0.0` E3).
- Registered `cktir.backends` entry points: `xschem` (`XschemBackend`), `kicad` (`KiCadBackend`), and `ltspice` (`LTspiceBackend`).
- Shared collision-aware orthogonal trunk-and-drop router (`_eda_routing.py`), Xschem `.sch` SVS extraction (`xschem_extract.py`), and optional `cktir-flow` geometry handoff (`ModuleGeometryPlan` / `reanchor_geometry_plan`).
