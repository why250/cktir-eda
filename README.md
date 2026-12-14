# cktir-eda

Optional **Xschem (`.sch`)**, **KiCad (`.kicad_sch` / `.net`)**, and **LTspice (`.asc` / `.cir`)** schematic backend plugins for [CktIR](https://github.com/why250/cktir).

## Installation

```bash
pip install "cktir[eda]"
# or with cktir-flow automatic schematic layout handoff:
pip install "cktir[eda,schematic]"
```

## Registered `cktir.backends` Entry Points

- `xschem` (`XschemBackend`) — D4-aligned `.sch` + `.spice` emission and 1-WL SVS `.sch` extraction (`verify_xschem_extraction`)
- `kicad` (`KiCadBackend`) — S-expression `.kicad_sch` + `.net` emission
- `ltspice` (`LTspiceBackend`) — native `.asc` + `.cir` emission

All three backends share the collision-aware orthogonal trunk-and-drop router (`_eda_routing.py`) and optionally consume upstream layout geometry from `cktir-flow` (`cktir materialize -b xschem --layout-compiler auto|builtin|flow`).
