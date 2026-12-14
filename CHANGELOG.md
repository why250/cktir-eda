# Changelog

## [0.1.0] - 2026-12-14

### Added
- Initial standalone `cktir-eda` plugin package extracted from `cktir` (`v5.0.0` E3).
- Registered `cktir.backends` entry points: `xschem` (`XschemBackend`), `kicad` (`KiCadBackend`), and `ltspice` (`LTspiceBackend`).
- Shared collision-aware orthogonal trunk-and-drop router (`_eda_routing.py`), Xschem `.sch` SVS extraction (`xschem_extract.py`), and optional `cktir-flow` geometry handoff (`ModuleGeometryPlan` / `reanchor_geometry_plan`).
