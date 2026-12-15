# cktir-eda

Optional **Xschem (`.sch`/`.sym`/`xschemrc`)**, **KiCad (`.kicad_sch`/`.net`)**, and **LTspice (`.asc`/`.cir`)** schematic backend plugins for [CktIR](https://github.com/why250/cktir).

## Installation

```bash
pip install "cktir[eda]"
# or with cktir-flow automatic schematic layout handoff:
pip install "cktir[eda,schematic]"
```

## One-Command SPICE-to-Xschem Project Workflow

```bash
cktir import-spice my_circuit.sp -o ir_out
cktir materialize ir_out/top.ckt.json -b xschem -o xschem_proj --layout-compiler auto
```

`XschemBackend.materialize()` writes a complete, hierarchically drillable Xschem project:
- `<top>.sch` + `<sub.sch>` + generated `<sub.sym>` submodule symbols
- Native `sky130` / `gf180mcu` / `ihp_sg13g2` PDK symbols and self-contained `cktir_bsrc.sym` / `cktir_vswitch.sym` / `cktir_mutual.sym` stubs
- Project-local `xschemrc` (`XSCHEM_LIBRARY_PATH` with `.` and `$PDK_ROOT`) and `devices/code_shown.sym` library blocks
- Companion `<top>.spice` netlist with 1-WL SVS verification (`verify_xschem_extraction`)

## Registered `cktir.backends` Entry Points

- `xschem` (`XschemBackend`) — D4-aligned hierarchical `.sch`/`.sym`/`xschemrc` + `.spice` emission and 1-WL SVS extraction
- `kicad` (`KiCadBackend`) — S-expression `.kicad_sch` + `.net` emission
- `ltspice` (`LTspiceBackend`) — native `.asc` + `.cir` emission

## Roadmap

- **Active (`v0.3.0`)**: [Bidirectional EDA Frontends, `extensions` Passthrough & 4×4 Compatibility Matrix Plan](docs/bidirectional-frontends-and-4x4-matrix-plan.md) (`F1–F4`: `XschemFrontend`, `KiCadFrontend`, `LTspiceFrontend` under `cktir.frontends` + lossless `extensions` + 16-pair matrix)
- **Completed (`v0.2.0`)**: [Xschem Project Materialization Plan](docs/archive/xschem-project-materialization-plan.md) (`E1–E4`)
