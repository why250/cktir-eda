# Changelog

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
