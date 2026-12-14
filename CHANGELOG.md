# Changelog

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
