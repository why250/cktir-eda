"""End-to-end Wave 2 tests: G1 hierarchical placement, G2/G3 layout join, G6 geometry_source, and G4 script."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from _xschem_test_geom import make_design_geometry_plans
from cktir.model import Design, Device, Instance, Module, Port

import cktir_eda
from cktir_eda.backend_eda_source_v3 import export_eda_source_v3
from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.xschem_extract import verify_xschem_extraction


def _hierarchical_design() -> Design:
    stage = Module(
        name="amp_stage",
        ports={
            "in": Port("in", "in"),
            "out": Port("out", "out"),
            "vdd": Port("vdd", "in", category="power"),
            "vss": Port("vss", "in", category="ground"),
        },
        devices={
            "M1": Device("M1", "nmos", "svt", {"D": "out", "G": "in", "S": "vss", "B": "vss"}, params={"w": "2u", "l": "180n"}),
            "R1": Device("R1", "res", "", {"P": "vdd", "N": "out"}, value="2k"),
        },
    )
    top = Module(
        name="two_stage_top",
        ports={
            "vin": Port("vin", "in"),
            "vout": Port("vout", "out"),
            "vdd": Port("vdd", "in", category="power"),
            "vss": Port("vss", "in", category="ground"),
        },
        instances={
            "X1": Instance("X1", "amp_stage", {"in": "vin", "out": "n_mid", "vdd": "vdd", "vss": "vss"}),
            "X2": Instance("X2", "amp_stage", {"in": "n_mid", "out": "vout", "vdd": "vdd", "vss": "vss"}),
        },
    )
    return Design(root=top, modules={"two_stage_top": top, "amp_stage": stage})


def test_g1_non_folded_hierarchical_instances_honor_geometry_plan(tmp_path: Path) -> None:
    design = _hierarchical_design()
    gp = make_design_geometry_plans(design)
    top_gp = gp["two_stage_top"]
    gp["two_stage_top"] = top_gp
    XschemBackend().materialize(design, tmp_path, geometry_plan=gp, fold_arrays=False)
    sch = (tmp_path / "two_stage_top.sch").read_text(encoding="utf-8")

    # Scaled 10Z^2 -> 3x Xschem grid: X1 and X2 placed horizontally side-by-side
    m_x1 = re.search(r"C \{amp_stage\.sym\} (-?\d+) (-?\d+) 0 0 \{name=X1\}", sch)
    m_x2 = re.search(r"C \{amp_stage\.sym\} (-?\d+) (-?\d+) 0 0 \{name=X2\}", sch)
    assert m_x1 and m_x2
    assert int(m_x1.group(1)) == 360
    assert int(m_x2.group(1)) == 960
    assert int(m_x1.group(1)) != int(m_x2.group(1))

    # Boundary rails emitted for ipin / opin
    assert "C {devices/ipin.sym}" in sch
    assert "C {devices/opin.sym}" in sch
    assert verify_xschem_extraction(design, tmp_path / "two_stage_top.sch", tmp_path / "svs").equivalent


def test_g6_materialize_from_icproj_and_eda_source_v3_geometry_source(tmp_path: Path) -> None:
    assert hasattr(cktir_eda, "load_icproj_geometry_plans")
    mod = Module(
        name="cs_stage",
        ports={
            "vin": Port("vin", "in"),
            "vout": Port("vout", "out"),
            "vdd": Port("vdd", "in", category="power"),
            "vss": Port("vss", "in", category="ground"),
        },
        devices={
            "M1": Device("M1", "nmos", "svt", {"D": "vout", "G": "vin", "S": "vss", "B": "vss"}, params={"w": "2u", "l": "180n"}),
            "R1": Device("R1", "res", "", {"P": "vdd", "N": "vout"}, value="1k"),
        },
    )
    design = Design(root=mod, modules={"cs_stage": mod})

    # 1. From analog-canvas-eda-source-v3 JSON (loads plan & materializes cleanly)
    v3_path = tmp_path / "cs_stage.eda-source-v3.json"
    v3_path.write_text(json.dumps(export_eda_source_v3(design)), encoding="utf-8")
    out_v3 = tmp_path / "xschem_v3"
    XschemBackend().materialize(design, out_v3, geometry_source=v3_path)
    assert (out_v3 / "cs_stage.sch").is_file()

    # 2. From portable .icproj.json
    icproj_path = tmp_path / "cs_stage.icproj.json"
    icproj_path.write_text(
        json.dumps(
            {
                "schemaVersion": "2.0",
                "documents": [
                    {
                        "name": "cs_stage",
                        "instances": [
                            {"ref": "M1", "placement": {"x": 80, "y": 140, "rotation": 0, "mirror": "none"}},
                            {"ref": "R1", "placement": {"x": 180, "y": 80, "rotation": 0, "mirror": "none"}},
                        ],
                        "wires": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    out_ic = tmp_path / "xschem_icproj"
    XschemBackend().materialize(design, out_ic, geometry_source=icproj_path)
    assert (out_ic / "cs_stage.sch").is_file()


def test_verify_serdes_script_cli_and_loc_guardrail() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    script = repo_root / "scripts" / "verify_serdes_native_xschem.py"
    res = subprocess.run([sys.executable, str(script), "--list-blocks"], capture_output=True, text=True, check=True)
    payload = json.loads(res.stdout)
    assert len(payload["blocks"]) == 12
    assert payload["sim_blocks"] == ["ctle_5g", "slicer_5g", "cp_v5"]

    bx_raw = len((repo_root / "src" / "cktir_eda" / "backend_xschem.py").read_text(encoding="utf-8").splitlines())
    assert bx_raw <= 560, f"backend_xschem.py exceeded Wave 2 cap: {bx_raw} > 560"


def test_g5_headless_drilldown_integrity_and_svg_tcl(tmp_path: Path) -> None:
    import importlib.util

    repo_root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("verify_serdes_native_xschem", repo_root / "scripts" / "verify_serdes_native_xschem.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    design = _hierarchical_design()
    XschemBackend().materialize(design, tmp_path, geometry_plan=make_design_geometry_plans(design))
    assert mod.check_xschem_drilldown_integrity(tmp_path, "two_stage_top") == []

    # Removing target <sub.sch> must be caught immediately by static G5 check
    (tmp_path / "amp_stage.sch").unlink()
    errs = mod.check_xschem_drilldown_integrity(tmp_path, "two_stage_top")
    assert any("amp_stage.sch" in e for e in errs)

    tcl = mod.build_g5_svg_tcl("two_stage_top.g5.svg")
    assert "xschem zoom_full center" in tcl and "xschem print svg {two_stage_top.g5.svg}" in tcl


def test_half_grid_pin_snap_and_tcleval_code_block_regressions(tmp_path: Path) -> None:
    """Regressions from live XSCHEM V3.4.8RC + sky130A verification on 12/12 serdes_sky130 blocks."""
    from cktir_eda.fidelity_routes import merge_and_reanchor_net_routes
    from cktir_eda.xschem_project import render_code_blocks
    from cktir_eda.xschem_sym import xschem_sym_pin_dirs

    design = _hierarchical_design()
    # 1. Power/ground rails match .sym dir=inout (fixes real Xschem rc=10 mismatch)
    dirs = xschem_sym_pin_dirs(design.root)
    assert dirs["vdd"] == "inout" and dirs["vss"] == "inout"
    assert dirs["vin"] == "in" and dirs["vout"] == "out"

    # 2. Odd 10-unit Xschem pin offsets (e.g. y=230, y=450) stay connected on snap_grid=10
    reanchored = merge_and_reanchor_net_routes(
        {"n_mid": [(220.0, 230.0, 220.0, 450.0)]},
        {},
        all_pin_nets={(220.0, 230.0): {"n_mid"}, (220.0, 450.0): {"n_mid"}},
        snap_grid=10.0,
    )
    assert [(int(w.x1), int(w.y1), int(w.x2), int(w.y2), w.net) for w in reanchored.wires] == [(220, 230, 220, 450, "n_mid")]

    # 3. code_shown.sym emits tcleval(...) so ngspice-47 receives expanded PDK_ROOT paths
    blocks = render_code_blocks(design, pdk="sky130")
    assert len(blocks) == 1 and 'format="tcleval(.lib $::env(PDK_ROOT)/sky130A/libs.tech/ngspice/sky130.lib.spice tt)"' in blocks[0]
