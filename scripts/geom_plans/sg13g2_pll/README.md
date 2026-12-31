# IHP SG13G2 2.4 GHz LC-VCO FPLL Clean-Room Geometry Plans

Clean-room Apache-2.0 `ModuleGeometryPlan v2` (`*.geom.json`) lockfiles for the
7 analog/mixed-signal blocks of `why250/SG13G2_2.4GHz_LC_VCO_FPLL` (`ihp_sg13g2`),
consumed by `scripts/project_manifests/ihp_sg13g2_pll.json`.

- **Zero vendored upstream files**: no `.spice` or `.sch` files from the upstream
  repository are stored here; run `verify_project_gates.py --repo-root <checkout>`.
- **Directory split for upstream `LOOP_FILTER` netlist drift**:
  - `loop_filter/LOOP_FILTER.geom.json`: standalone 9-device 3rd-order `LOOP_FILTER`
    matching `spice/LOOP_FILTER.spice` and `xschem/loop-filter/LOOP_FILTER.sch`.
  - `pfd_cp_lf/LOOP_FILTER.geom.json`: 6-device 2nd-order `LOOP_FILTER` matching
    the older `.subckt LOOP_FILTER` embedded inside `spice/PFD_CP_LF.spice` and
    `spice/LC_VCO_FPLL.spice` (upstream netlists preserved unmodified).
  - `shared/`: `BANDGAP_REF`, `CHARGE_PUMP`, `PHASE_FREQ_DET` (aligned to native
    `sg13g2_dfrbp_2`/`sg13g2_nand2_2` pin geometry), `LC_VCO_NOIND`, and `LC_VCO`.
- **Note on `LC_VCO_FPLL`**: Top-level `LC_VCO_FPLL` includes synthesized digital
  subcircuit `DSM_N_FREQ_DIV` (542 stdcell instances), which does not yet have a
  hand-curated `ModuleGeometryPlan v2` lockfile (`geom_plan_dir: null`).
