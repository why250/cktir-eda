# TinyWhisper V1 `ModuleGeometryPlan v2` Lockfiles

Clean-room `ModuleGeometryPlan v2` (`*.geom.json`) lockfiles generated purely
from netlist connectivity (zero coordinate leakage from upstream `.sch` files)
for the **`V1`** IHP SG13G2 benchmark:

* Upstream benchmark (ephemeral clone only, **never vendored**):
  `iic-jku/TinyWhisper@fef492849a00dcef4131a521c1c025411b5aa68d`
  (Solderpad Hardware License v2.1)
* Allowed netlist inputs:
  * `ihp130/macros/iqmod/netlist/schematic/iqmod_mixer_magic.spice`
  * `ihp130/macros/iqmod/netlist/schematic/iqmod_mfb_lpf_magic.spice`
* Sign-off report:
  [`docs/reports/v1_tinywhisper_g2_g3_g4_signoff.md`](../../../docs/reports/v1_tinywhisper_g2_g3_g4_signoff.md)

## Contents

* `iqmod_mixer/` — **8** lockfiles (`iqmod_mixer.geom.json` and 7 subcircuits).
* `iqmod_mfb_lpf/` — **13** lockfiles (`iqmod_mfb_lpf.geom.json` and 12 subcircuits).

All 21 sheets were signed off by human visual review at `G2-B` on `2026-12-30`
under native `XSCHEM V3.4.8RC` (`sg13g2_pr` symbols, `rail_style="label"`,
`scale=2.0`, `wrapper_box_count=0`, `collision_count=0`,
`isolated_device_count=0`, `subckt_pin_mismatch_count=0`,
`reanchor_fallback_count=0`, `min_upstream_wire_preserved_ratio=1.0`).

## Licensing

These JSON files contain only clean-room placement and wire coordinates derived
from netlist topology and are distributed under this repository's Apache-2.0
license. No upstream `.spice` or `.sch` files are stored in this repository.
