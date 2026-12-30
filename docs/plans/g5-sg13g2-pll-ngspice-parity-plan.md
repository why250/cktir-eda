# Gate G5 Plan: Live IHP SG13G2 2.4 GHz LC-VCO FPLL Native Xschem & `ngspice` Parity Sign-Off

**Status**: **Gate 1 (Native CLI Extraction) Pre-Check PASS (`8/8`, `#net=0`; 4/8 SVS equiv, 4/8 `$SUB` vs `SUB!` pin)** · **Gate 2 (Human Readability `G2-A` / `G2-B`) BLOCKED / NOT PASSED** *(top-8 `flow_score=100.0` was measured on abstract SVGs only; child subcircuits still lack `.geom.json` lockfiles and native `sg13g2_pr` Xschem GUI inspection failed human readability review)* · **Gate 4 (`G5-A` / `G5-B` Simulation Parity) Pre-Check Smoke ONLY** *(cannot sign off until Gate 2 closes)*  
**Benchmark**: `why250/SG13G2_2.4GHz_LC_VCO_FPLL` (**Public Tier-1 Gold**, **Set A — Blind Reference-Paired**, `IHP SG13G2` 130 nm BiCMOS, `VDD = 1.2 V`)  
**Scope**: Close Gates 3 and 4 for all **8 SG13G2 PLL modules**:  
`Raw SG13G2 SPICE -> CktIR -> cktir-flow (.geom.json) -> cktir-eda (Native Xschem Project) -> Native xschem -n -s -q + ngspice Tier A/B Parity`

---

## 1. Current Baseline & Remaining Gaps

| Gate (`ACCEPTANCE_STANDARD.md`) | Current Status | Remaining Gap to Close |
| --- | --- | --- |
| **Gate 1 — Structural Equivalence** | **Pre-check PASS**: `8/8` native `xschem -n -s -q -x` (`rc=0`, `#net=0`) + exact dev/net counts (`4/8` SVS equiv; `4/8` differ only in Magic `$SUB` annotation vs. native `rppd` 3rd pin `SUB!`) | Reconcile `$SUB` vs. 3rd-pin `SUB!` SVS normalization cleanly and re-run after Gate 2 layout updates |
| **Gate 2 — Human Readability (`G2-A` + `G2-B`, Hard Blocker)** | **BLOCKED / NOT PASSED**: top-8 abstract SVG lockfiles (`flow_score=100.0`) exist, **but** child subcircuits lack `.geom.json` (falling back to minimal grid) and native `sg13g2_pr` Xschem GUI inspection showed poor readability | 1. **`G2-A`:** Author visually approved `ModuleGeometryPlan v2` for child subcircuits (zero fallback grid).<br>2. **`G2-B`:** Re-layout/polish inside **native Xschem with real `sg13g2_pr` ink-bounds**, export side-by-side blind comparison PNGs vs. upstream `xschem/**/*.sch`, and obtain maintainer visual sign-off |
| **Gate 3 — Native Tool Inspectability** | **Partial**: ERC-clean clickable GUI TBs (`8/8` `xschem_rc=0`, `ngspice_rc=0`) + `LC_VCO_FPLL.sch` built via `xschem_gui_tb.py` | Re-verify `e`-key drill-down, clean symbol rendering, and zero `#net` warnings after Gate 2 polish |
| **Gate 4 — Two-Tier Simulation Parity (`G5-A` + `G5-B`)** | **Smoke Only (Hold Sign-Off Until `G2` Closes)**: `39/40` unseeded (`40/40` w/ nodeset on `PFD_CP_LF [sf]`) + `LC_VCO` `2.42 GHz` tran (`0.0388%` / `0.134 mV`) | Re-run full `tt/ss/ff` Tier A + Tier B business TBs **only after** `G2-A` & `G2-B` pass and lockfiles freeze |

---

## 2. Target 8-Module Matrix & Business-Spec Observables

Every module is compiled strictly from **coordinate-free pure text SPICE** (`spice/<MODULE>.spice`); upstream `xschem/**/*.sch` files are used strictly post-hoc for blind readability comparison and business-TB stimulus reference.

| # | Module | Hierarchy / Scale | Exact `.subckt` Ports | SG13G2 Device Models | Tier A (`--golden-source ir`) | Tier B Business TB (`--golden-source raw`, `VDD = 1.2 V`) |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `BANDGAP_REF` | Leaf (`53` dev) | `VDD GND VBGR SUB!` | `sg13_lv_nmos/pmos`, `rppd`, `cap_cmim` | 5-corner DC `.op` (`V(VBGR)`, `I(VDD)`) | Ref `tb_BGR.sch`: `V(VBGR)` at `27 °C`, temp sweep `-50 °C..100 °C` (`TC` / `ΔV_BGR`), `I_DD` (`<= 1 mV`, `<= 0.1%`) |
| 2 | `CHARGE_PUMP` | Leaf (`16` dev) | `UP VDD VCP VBGR GND DN SUB!` | `sg13_lv_nmos/pmos` | 5-corner DC `.op` (`UP/DN` biased) | Ref `tb_CP.sch`: sourcing `I_UP` & sinking `I_DN` vs. `VCP ∈ [0.2 V, 1.0 V]` (`<= 0.1%` rel err) |
| 3 | `LOOP_FILTER` | Leaf (`9` dev, passive) | `OUT IN GND SUB!` | `rppd`, `cap_cmim` | 5-corner AC sweep (`1 kHz..1 GHz`) | 3rd-order passive RC `|H(f)|` (`<= 0.05 dB`) and `∠H(f)` (`<= 0.5°`) |
| 4 | `PHASE_FREQ_DET` | 2-level (`3` stdcells, `72` dev) | `FREF UP VDD GND FDIV DN` | `sg13g2_dfrbp_2`, `sg13g2_nand2_2` | 5-corner DC `.op` + `tran` | Ref `tb_PHASE_FREQ_DET.sch`: phase lead/lag `UP`/`DN` pulse widths & reset delay (`<= 1%` / transparent raw delta) |
| 5 | `PFD_CP_LF` | 3-level (`3` blocks, `94` dev) | `CLK_IN VCTRL VDD VSS CLK_FB VBGR` | `PHASE_FREQ_DET` + `CHARGE_PUMP` + `LOOP_FILTER` | 5-corner DC `.op` + `tran` | Open-loop `PFD -> CP -> LF` `VCTRL` pump-up / pump-down ramp slope parity (`<= 1 mV` / `<= 0.5%`) |
| 6 | `LC_VCO_NOIND` | Leaf (`26` dev) | `FOUT VCTRL VBGR VDD GND OUTn OUTp` | `sg13_lv_nmos/pmos`, `sg13_hv_svaricap`, `rfcmim` | 5-corner DC `.op` (`V(OUTp/n)`, `I(VDD)`) | Negative-$g_m$ small-signal / tank bias parity with external ideal `4 nH` inductor |
| 7 | `LC_VCO` | 2-level (`26` dev + `4nH_INDUCTOR`) | `VDD VCTRL GND FOUT VBGR` | `LC_VCO_NOIND` + `4nH_INDUCTOR` (`RLC`) | 5-corner DC `.op` + `tran` (`2.4 GHz`) | Ref `LC_VCO_standalone_tb.sch`: free-running `f_osc` (`~2.4 GHz`, `<= 0.1%`), `V_pp` (`<= 1 mV`), `K_VCO` (`VCTRL = 0.2/0.6/1.0 V`), `P_avg` |
| 8 | `LC_VCO_FPLL` | 3-level (`2,422` dev, `6` blocks + `1` cap) | `CLK_IN VDD CLK_OUT VSS EN RST SDATA SCLK` | All above + `DSM_N_FREQ_DIV` (`dantenna`/`dpantenna`) | Native Xschem drill-down + `1-WL SVS` + `.op` (`LC_VCO_PLL_op_tb.sch`) | Ref `LC_VCO_PLL_op_tb.sch`: top-level `.op` supply current & internal bias node parity (`VBGR`, `VCTRL`); optional `tran` smoke |

---

## 3. Staged PR Execution Plan (DAG)

```text
[Stage 0 (This Plan PR): docs/plans/g5-sg13g2-pll-ngspice-parity-plan.md]
        │
        ▼
[Stage 1: Native Xschem CLI Verifier (scripts/verify_sg13g2_native_xschem.py)]
   - 8/8 materialize from cktir-flow/benchmarks/sketch_sg13g2/*.geom.json
   - Native `xschem -n -s -q` extraction (`rc == 0`), zero `#net` warnings, `1-WL SVS == EQUIVALENT`
   - Native `xschem --svg` + readability/drill-down report
        │
        ▼
[Stage 2: Tier A Bridge Parity + On-Demand CI (.github/workflows/g5-sg13g2-sim.yml)]
   - Reuse `src/cktir_eda/ngspice_parity.py`, `ngspice_ac_parity.py`, `ngspice_dynamic_parity.py`
   - IHP SG13G2 corner loader (`cornerMOSlv.lib`, `cornerMOShv.lib`, `cornerRES.lib`, `cornerCAP.lib`, `cornerDIO.lib`)
   - 5-corner (`mos_tt/ss/ff/sf/fs`) Tier A (`--golden-source ir`) matrix + `scripts/run_g5_sg13g2_signoff.sh`
        │
        ▼
[Stage 3: Tier B Raw-Source & Real Business TBs (src/cktir_eda/sg13g2_business_tbs.py + g5-sg13g2-business-tbs.yml)]
   - `--golden-source raw` comparing unmodified `SG13G2_2.4GHz_LC_VCO_FPLL/spice/*.spice` vs. `*.xschem.spice`
   - 6 real business TBs (`BANDGAP_REF`, `CHARGE_PUMP`, `LOOP_FILTER`, `PHASE_FREQ_DET`, `PFD_CP_LF`, `LC_VCO`) + `LC_VCO_FPLL` `.op`
   - Transparent reporting of any native `sg13g2_pr` symbol-vs-raw parameter deltas (zero silent masking)
        │
        ▼
[Stage 4: Live Host / IIC Container Sign-Off & Report Archival]
   - Run full sign-off in `hpretl/iic-osic-tools:latest` or maintainer's local IHP SG13G2 host
   - Archive `docs/reports/g5_sg13g2_ngspice_parity_<sha>.{json,md}` & `g5_sg13g2_tier_b_business_tbs_<sha>.{json,md}`
   - Update `docs/ACCEPTANCE_STANDARD.md` & `docs/ROADMAP.md` -> close SG13G2 Gate G5
```

---

## 4. Live Host / IIC Container Verification Runbook (For Maintainer Spot-Check)

Because full IHP SG13G2 PDK models (`cornerMOSlv.lib`, `sg13g2_pr/*.sym`) ship inside `hpretl/iic-osic-tools:latest` (or a local IHP-Open-PDK install), a maintainer can verify the exported SG13G2 Xschem projects directly on host right now using the ZIP bundles already built by `cktir-eda` (or locally materialized from `main`):

### 4.1 Materialize All 8 SG13G2 Xschem Projects Locally
```bash
# Inside a workspace containing cktir, cktir-flow, cktir-eda, and SG13G2_2.4GHz_LC_VCO_FPLL:
python3 - << 'EOF'
import json
from pathlib import Path
from cktir.import_spice import import_spice_file
from cktir.parser import load_design
from cktir_flow.sketch import SketchGeometryLock, lock_to_geometry_plan
from cktir_eda import XschemBackend
import sys
sys.path.insert(0, "cktir-eda/scripts")
from build_pages_showcase import _build_minimal_xschem_plans

out_root = Path("out_sg13g2_xschem")
for mod in ["BANDGAP_REF", "CHARGE_PUMP", "LOOP_FILTER", "PHASE_FREQ_DET", "PFD_CP_LF", "LC_VCO_NOIND", "LC_VCO", "LC_VCO_FPLL"]:
    ir_dir = out_root / "_ir" / mod
    ir_files = import_spice_file(Path(f"SG13G2_2.4GHz_LC_VCO_FPLL/spice/{mod}.spice"), ir_dir)
    target = next(f for f in ir_files if f.name.lower() == f"{mod.lower()}.ckt.json")
    design = load_design(target)
    lock = SketchGeometryLock.from_dict(json.loads(Path(f"cktir-flow/benchmarks/sketch_sg13g2/{mod}.geom.json").read_text()))
    plans = _build_minimal_xschem_plans(design)
    plans[mod] = lock_to_geometry_plan(design.root, lock)
    XschemBackend().materialize(design, out_root / mod, geometry_plan=plans)
    print(f"[OK] materialized {out_root / mod / (mod + '.sch')}")
EOF
```

### 4.2 Native Headless Xschem Extraction & SVG Check (in `iic-osic-tools` or Local IHP Host)
```bash
export PDK=ihp-sg13g2
export SPICE_USERINIT_DIR="${PDK_ROOT}/ihp-sg13g2/libs.tech/ngspice"

for mod in BANDGAP_REF CHARGE_PUMP LOOP_FILTER PHASE_FREQ_DET PFD_CP_LF LC_VCO_NOIND LC_VCO LC_VCO_FPLL; do
  echo "=== $mod ==="
  (cd "out_sg13g2_xschem/$mod" && \
    xschem --rcfile xschemrc -n -s -q -x -o . -N "${mod}.xschem.spice" "${mod}.sch" && \
    xschem --rcfile xschemrc -q -x --svg -o . "${mod}.sch")
done
```

### 4.3 Quick GUI Spot-Check Checklist
1. Open `out_sg13g2_xschem/LC_VCO/LC_VCO.sch` and `out_sg13g2_xschem/LC_VCO_FPLL/LC_VCO_FPLL.sch` in `xschem --rcfile xschemrc`.
2. Confirm **zero** missing symbols (`sg13g2_pr/*.sym` resolve cleanly; `sg13_hv_svaricap`, `rfcmim`, `cap_cmim`, `rppd`, `sg13_lv_nmos/pmos` render with proper pin connections).
3. Press `e` on `4nH_INDUCTOR`, `PHASE_FREQ_DET`, `CHARGE_PUMP`, `LOOP_FILTER`, `BANDGAP_REF`, `LC_VCO`, and `DSM_N_FREQ_DIV` to verify clean multi-level hierarchy drill-down.
4. Inspect extracted `*.xschem.spice` for zero floating `#net` warnings and verify `$SUB=SUB!` / `ng` / `w` / `l` / `b` / `m` parameters match raw `spice/*.spice`.

---

## 5. Known IHP SG13G2 / Xschem / `ngspice` Pitfalls to Guard Against

1. **`.spiceinit` & `SPICE_USERINIT_DIR`**: IHP SG13G2 PSP103/OSDI models require `SPICE_USERINIT_DIR="$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice"` so `ngspice` loads the compiled OSDI shared objects (`psp103_nqs.osdi`, `r3_cmc.osdi`, `mosvar.osdi`) via `pre_osdi`.
2. **Global substrate net `SUB!` & `$SUB` attribute**: SG13G2 resistors (`rppd`/`rhigh`) carry `$SUB=SUB!` in raw SPICE; verify native `xschem -n -s -q` preserves the `SUB!` net name without Tcl variable expansion errors (`$SUB` vs. escaped attribute).
3. **3-Terminal `sg13_hv_svaricap` & `rfcmim` native symbol pins**: Verify that `xschem_pdk.py` pin offsets and `fidelity_bridge.py` extra-pin `lab_pin` stubs (`CTRL` on `sg13_hv_svaricap`, `SUB` on `rfcmim`) match the real IHP `sg13g2_pr/*.sym` pin coordinates and netlist pin order (`G1 W G2` / `c1 c2 b`).
4. **Diode & stdcell subcircuits in `LC_VCO_FPLL`**: `LC_VCO_FPLL.spice` references `dantenna` / `dpantenna` (antenna diodes) and `sg13g2_dfrbp_2` / `sg13g2_nand2_2` / `DSM_N_FREQ_DIV` (`2,422` devices); ensure `cornerDIO.lib` (or `diodes.lib`) is included in the `ngspice` harness and `xschemrc` resolves `sg13g2_pr/dantenna.sym` / `dpantenna.sym`.
5. **Name-based `Xdut` port binding**: As mandated by `docs/ACCEPTANCE_STANDARD.md`, always bind testbench `Xdut` ports by name against each netlist's own `.subckt` header (never positional order), since Xschem emits top-level ports in pin-encounter order.
6. **No silent masking in Tier B**: If native `sg13g2_pr/*.sym` emits extra default attributes (e.g., `rfmode`, `m`, `ng`, `b`, `wfeed`, or `ps`/`pd`) that differ from raw `spice/*.spice`, report the unmodified delta transparently in the signed report before deciding whether to align `.sch` emission.
