# cktir-eda

**Live Interactive Showcase:** [SKY130 SerDes 5G (12/12) Xschem Gallery & 4x4 Cross-EDA Migration Matrix](https://why250.github.io/cktir-eda/)

Optional bidirectional **Xschem (`.sch`/`.sym`/`xschemrc`)**, **KiCad (`.kicad_sch`/`.net`)**, and **LTspice (`.asc`/`.cir`)** EDA frontend and backend plugins for [CktIR](https://github.com/why250/cktir) (`>=5.2.0`).

## Installation

```bash
pip install "cktir[eda]"
# or with cktir-flow automatic schematic layout handoff:
pip install "cktir[eda,schematic]"
```

## Bidirectional EDA Workflows

```bash
# Import any supported EDA schematic into canonical .ckt.json (auto-detected)
cktir import-project my_amp.sch -o ir_out
cktir import-project my_amp.kicad_sch -o ir_out
cktir import-project my_amp.asc -o ir_out
cktir import-project my_amp.net --frontend kicad -o ir_out

# Materialize to any target EDA tool
cktir materialize ir_out/my_amp.ckt.json -b xschem -o xschem_proj --layout-compiler auto
cktir materialize ir_out/my_amp.ckt.json -b kicad -o kicad_proj
cktir materialize ir_out/my_amp.ckt.json -b ltspice -o ltspice_proj
```

`XschemBackend.materialize()` writes a complete, hierarchically drillable Xschem project:
- `<top>.sch` + `<sub.sch>` + generated `<sub.sym>` submodule symbols
- Native `sky130` / `gf180mcu` / `ihp_sg13g2` PDK symbols and self-contained `cktir_bsrc.sym` / `cktir_vswitch.sym` / `cktir_mutual.sym` stubs
- Project-local `xschemrc` (`XSCHEM_LIBRARY_PATH` with `.` and `$PDK_ROOT`) and `devices/code_shown.sym` library blocks
- Companion `<top>.spice` netlist with 1-WL SVS verification (`verify_xschem_extraction`)

## Verified 4×4 Compatibility Matrix (`v0.3.0`)

All 16 `(source EDA -> CktIR -> target EDA -> re-import)` pairs pass `L1` (`1-WL SVS` `equivalent=True`), preserve tool-specific `extensions["xschem"|"kicad"|"ltspice"]` losslessly, and achieve `L2` (`l2_reason="match"`) on SPICE-simulatable testbenches with `ngspice`:

| Source Frontend \ Target Backend | `spice` | `xschem` | `kicad` | `ltspice` |
|---|---|---|---|---|
| `spice` (`.sp`/`.cir`) | **L1 / L2** (SVS + DC) | **L3** (SVS + Project) | **L3** (SVS + Project) | **L3** (SVS + Project) |
| `xschem` (`.sch` / `xschemrc`) | **L1** (SVS) | **L3** (SVS + `extensions`) | **L3** (SVS + Project) | **L3** (SVS + Project) |
| `kicad` (`.kicad_sch` / `.net`) | **L1** (SVS) | **L3** (SVS + Project) | **L3** (SVS + `extensions`) | **L3** (SVS + Project) |
| `ltspice` (`.asc`) | **L1** (SVS) | **L3** (SVS + Project) | **L3** (SVS + Project) | **L3** (SVS + `extensions`) |

## Registered Entry Points

### `cktir.frontends`
- `xschem` (`XschemFrontend`) — `.sch` and `xschemrc` project directory importer with `extensions["xschem"]`
- `kicad` (`KiCadFrontend`) — `.kicad_sch` (primary auto-detect) and S-expression `.net` (`(export ` sniffed; use `--frontend kicad` when disambiguating from SPICE `.net`) with `extensions["kicad"]`
- `ltspice` (`LTspiceFrontend`) — native `.asc` schematic importer (full `R0–R270`/`M0–M270` transforms, `IOPIN` ports, directives) with `extensions["ltspice"]`

### `cktir.backends`
- `xschem` (`XschemBackend`) — D4-aligned hierarchical `.sch`/`.sym`/`xschemrc` + `.spice` emission and 1-WL SVS extraction
- `kicad` (`KiCadBackend`) — S-expression `.kicad_sch` + `.net` emission honoring `extensions["kicad"]`
- `ltspice` (`LTspiceBackend`) — native `.asc` + `.cir` emission honoring `extensions["ltspice"]`

## Roadmap

- **Completed (`v0.3.0`)**: [Bidirectional EDA Frontends, `extensions` Passthrough & 4×4 Compatibility Matrix Plan](docs/archive/bidirectional-frontends-and-4x4-matrix-plan.md) (`F1–F4`)
- **Completed (`v0.2.0`)**: [Xschem Project Materialization Plan](docs/archive/xschem-project-materialization-plan.md) (`E1–E4`)
