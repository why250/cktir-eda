"""Tests for Touchstone 1: Xschem visual de-gauging into coordinate-free hints + semantics & cktir-flow roundtrip."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from _xschem_test_geom import make_design_geometry_plans
from cktir import check_svs, load_design
from cktir.parser import parse_design_dict

from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.frontend_xschem import XschemFrontend
from cktir_eda.xschem_degauge import DegaugedSchematic, degauge_xschem_sch

_FORBIDDEN_COORD_KEYS = {"x", "y", "px", "py", "bbox", "width", "height", "coords", "pixel_coords"}


def _assert_no_raw_coords(obj: object) -> None:
    if isinstance(obj, dict):
        assert not (set(obj.keys()) & _FORBIDDEN_COORD_KEYS), f"Raw coordinate keys leaked: {obj.keys()}"
        for v in obj.values():
            _assert_no_raw_coords(v)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_raw_coords(item)


def _folded_cascode_ota_dict() -> dict:
    return {
        "$schema": "cktir/v0.2",
        "module": "FOLDED_CASCODE_OTA",
        "kind": "module",
        "ports": {
            "INP": "in signal",
            "INN": "in signal",
            "VBN": "in bias",
            "VBP": "in bias",
            "OUT": "out signal",
            "VDD": "inout power",
            "VSS": "inout power",
        },
        "devices": {
            "M_TAIL": "nmos (TAIL VBN VSS B=VSS) w=8u l=360n",
            "M1": "nmos (N1 INP TAIL B=VSS) w=4u l=180n",
            "M2": "nmos (N2 INN TAIL B=VSS) w=4u l=180n",
            "M3": "pmos (N1 VBP VDD B=VDD) w=8u l=360n",
            "M4": "pmos (N2 VBP VDD B=VDD) w=8u l=360n",
            "M5": "pmos (N3 VBP N1 B=VDD) w=4u l=180n",
            "M6": "pmos (OUT VBP N2 B=VDD) w=4u l=180n",
            "M7": "nmos (N3 N3 VSS B=VSS) w=4u l=360n",
            "M8": "nmos (OUT N3 VSS B=VSS) w=4u l=360n",
        },
    }


def _strongarm_comp_dict() -> dict:
    return {
        "$schema": "cktir/v0.2",
        "module": "STRONGARM_COMP",
        "kind": "module",
        "ports": {
            "INP": "in signal",
            "INN": "in signal",
            "CLK": "in clock",
            "OUTP": "out signal",
            "OUTN": "out signal",
            "VDD": "inout power",
            "VSS": "inout power",
        },
        "devices": {
            "M_CLK": "nmos (TAIL CLK VSS B=VSS) w=4u l=180n",
            "M1": "nmos (D1 INP TAIL B=VSS) w=2u l=180n",
            "M2": "nmos (D2 INN TAIL B=VSS) w=2u l=180n",
            "M3": "nmos (OUTN OUTP D1 B=VSS) w=2u l=180n",
            "M4": "nmos (OUTP OUTN D2 B=VSS) w=2u l=180n",
            "M5": "pmos (OUTN OUTP VDD B=VDD) w=4u l=180n",
            "M6": "pmos (OUTP OUTN VDD B=VDD) w=4u l=180n",
        },
    }


def _bandgap_ref_dict() -> dict:
    return {
        "$schema": "cktir/v0.2",
        "module": "BANDGAP_REF",
        "kind": "module",
        "ports": {
            "VREF": "out signal",
            "VDD": "inout power",
            "VSS": "inout power",
        },
        "devices": {
            "MP1": "pmos (N1 VG VDD B=VDD) w=4u l=500n",
            "MP2": "pmos (N2 VG VDD B=VDD) w=4u l=500n",
            "MN1": "nmos (N1 N1 VSS B=VSS) w=2u l=500n",
            "MN2": "nmos (N2 N1 VSS B=VSS) w=2u l=500n",
            "R1": "res (N2 VREF) 10k",
            "R2": "res (VREF VSS) 20k",
        },
    }


@pytest.mark.parametrize(
    "factory",
    [_folded_cascode_ota_dict, _bandgap_ref_dict, _strongarm_comp_dict],
    ids=["folded_cascode_ota", "bandgap_ref", "strongarm_comp"],
)
def test_xschem_degauging_roundtrip_svs_and_coordinate_free_plan(tmp_path: Path, factory) -> None:
    design = parse_design_dict(factory())
    mat_dir = tmp_path / "xschem_mat"
    XschemBackend().materialize(design, mat_dir, geometry_plan=make_design_geometry_plans(design))
    sch_path = mat_dir / f"{design.root.name}.sch"
    sch_text = sch_path.read_text(encoding="utf-8")
    # Inject human-authored canvas annotation + title-block boilerplate
    sch_path.write_text(
        sch_text + "\nT {Matched differential input stage} 100 -200 0 0 0.3 0.3 {}\nT {Title} 0 0 0 0 0.2 0.2 {}\n",
        encoding="utf-8",
    )

    # 1. Default import_project (emit_plan=False) stays 100% backward compatible
    out_default = tmp_path / "out_default"
    written_def = XschemFrontend().import_project(sch_path, out_default)
    assert len(written_def) == 1
    assert not (out_default / f"{design.root.name.lower()}.plan.json").exists()

    # 2. Opt-in emit_plan=True + lift_notes=True
    out_plan = tmp_path / "out_plan"
    written = XschemFrontend().import_project(sch_path, out_plan, emit_plan=True, lift_notes=True)
    assert len(written) == 1
    reimp = load_design(written[0])
    assert reimp.ok, [d.to_dict() for d in reimp.diagnostics]
    assert check_svs(design, reimp).equivalent is True

    doc = json.loads(written[0].read_text(encoding="utf-8"))
    notes = doc.get("semantics", {}).get("intent_notes", [])
    assert "Matched differential input stage" in notes
    assert "Title" not in notes

    plan_path = out_plan / f"{design.root.name.lower()}.plan.json"
    assert plan_path.is_file()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["schema"] == "cktir-degauge-hints-v1"
    assert "module" not in plan and "columns" not in plan and "stage_order" not in plan
    assert len(plan["placements"]) >= 1
    assert len(plan["groups"]) >= 1
    _assert_no_raw_coords(plan)


def test_degauge_detects_mirror_symmetry_pairs_and_mid_rails(tmp_path: Path) -> None:
    mod_dict = _strongarm_comp_dict()
    mod_dict["ports"]["VCM"] = "inout signal"
    design = parse_design_dict(mod_dict)
    # Synthetic Xschem .sch with explicit complementary dihedral mirror (mir=0 vs mir=1) at equal y
    sch = (
        "v {xschem version=3.4.5 file_version=1.2}\n"
        "G {}\nK {}\nV {}\nS {}\nE {}\n"
        "T {StrongARM dynamic latch} 200 -400 0 0 0.3 0.3 {}\n"
        "T {@symname} 0 0 0 0 0.2 0.2 {}\n"
        "C {devices/nmos.sym} 100 200 0 0 {name=M1}\n"
        "C {devices/nmos.sym} 300 200 0 1 {name=M2}\n"
        "C {devices/nmos.sym} 100 100 0 0 {name=M3}\n"
        "C {devices/nmos.sym} 300 100 0 1 {name=M4}\n"
        "C {devices/pmos.sym} 100 0 0 0 {name=M5}\n"
        "C {devices/pmos.sym} 300 0 0 1 {name=M6}\n"
        "C {devices/nmos.sym} 200 320 0 0 {name=M_CLK}\n"
    )
    sch_path = tmp_path / "strongarm_sym.sch"
    sch_path.write_text(sch, encoding="utf-8")

    res = degauge_xschem_sch(sch_path, design.root)
    assert isinstance(res, DegaugedSchematic)
    assert res.intent_notes == ["StrongARM dynamic latch"]
    assert "VCM" in res.mid_rails
    assert ["M1", "M2"] in res.plan["symmetry_pairs"]
    assert ["M3", "M4"] in res.plan["symmetry_pairs"]
    assert ["M5", "M6"] in res.plan["symmetry_pairs"]
    group_refs = [g["refs"] for g in res.plan["groups"]]
    assert ["M5", "M3", "M1"] in group_refs
    assert ["M6", "M4", "M2"] in group_refs
    assert res.plan["rails"]["mid"] == ["VCM"]
    _assert_no_raw_coords(res.plan)


def test_degauge_includes_passives_instances_and_passive_symmetry(tmp_path: Path) -> None:
    sub = {
        "$schema": "cktir/v0.2",
        "module": "OUT_BUF",
        "kind": "module",
        "ports": {"IN": "in signal", "OUT": "out signal", "VDD": "inout power", "VSS": "inout power"},
        "devices": {
            "MN": "nmos (OUT IN VSS B=VSS) w=2u l=180n",
            "MP": "pmos (OUT IN VDD B=VDD) w=4u l=180n",
        },
    }
    top = {
        "$schema": "cktir/v0.2",
        "module": "RF_DIFF_LOAD",
        "kind": "module",
        "ports": {
            "INP": "in signal", "INN": "in signal", "VBN": "in bias",
            "OUTP": "out signal", "OUTN": "out signal", "VOUT": "out signal",
            "VDD": "inout power", "VSS": "inout power",
        },
        "devices": {
            "M1": "nmos (OUTP INP TAIL B=VSS) w=4u l=180n",
            "M2": "nmos (OUTN INN TAIL B=VSS) w=4u l=180n",
            "M_TAIL": "nmos (TAIL VBN VSS B=VSS) w=8u l=360n",
            "R1": "res (VDD OUTP) 2k",
            "R2": "res (VDD OUTN) 2k",
            "C1": "cap (OUTP OUTN) 200f",
        },
        "instances": {
            "XBUF": "OUT_BUF (IN=OUTP OUT=VOUT VDD=VDD VSS=VSS)",
        },
    }
    from cktir.model import Design

    sub_mod = parse_design_dict(sub).root
    top_mod = parse_design_dict(top).root
    design = Design(root=top_mod, modules={"RF_DIFF_LOAD": top_mod, "OUT_BUF": sub_mod})

    sch = "\n".join([
        "v {xschem version=3.4.5 file_version=1.2}",
        "G {}", "K {}", "V {}", "S {}", "E {}",
        "C {devices/res.sym} 100 0 0 0 {name=R1}",
        "C {devices/res.sym} 300 0 0 0 {name=R2}",
        "C {devices/capa.sym} 200 60 1 0 {name=C1}",
        "C {devices/nmos.sym} 100 120 0 0 {name=M1}",
        "C {devices/nmos.sym} 300 120 0 1 {name=M2}",
        "C {devices/nmos.sym} 200 240 0 0 {name=M_TAIL}",
        "C {OUT_BUF.sym} 500 120 0 0 {name=XBUF}",
    ]) + "\n"
    sch_path = tmp_path / "rf_diff.sch"
    sch_path.write_text(sch, encoding="utf-8")

    res = degauge_xschem_sch(sch_path, design.root)
    placed_refs = {p["ref"] for p in res.plan["placements"]}
    assert {"R1", "R2", "C1", "M1", "M2", "M_TAIL", "XBUF"} <= placed_refs
    assert ["M1", "M2"] in res.plan["symmetry_pairs"]
    assert ["R1", "R2"] in res.plan["symmetry_pairs"]
    _assert_no_raw_coords(res.plan)


@pytest.mark.parametrize(
    "factory",
    [_folded_cascode_ota_dict, _bandgap_ref_dict, _strongarm_comp_dict],
    ids=["folded_cascode_ota", "bandgap_ref", "strongarm_comp"],
)
def test_degauged_plan_roundtrips_through_cktir_flow_end_to_end(tmp_path: Path, factory) -> None:
    from cktir.schematic import audit_svg_connectivity
    from cktir_flow.compiler import FlowSchematicCompiler

    design = parse_design_dict(factory())
    mat_dir = tmp_path / "mat"
    XschemBackend().materialize(design, mat_dir, geometry_plan=make_design_geometry_plans(design))
    sch_path = mat_dir / f"{design.root.name}.sch"

    out_dir = tmp_path / "reimport"
    written = XschemFrontend().import_project(sch_path, out_dir, emit_plan=True, lift_notes=True)
    reimp = load_design(written[0])
    assert reimp.ok and reimp.root is not None
    assert check_svs(design, reimp).equivalent is True

    plan = json.loads((out_dir / f"{design.root.name.lower()}.plan.json").read_text(encoding="utf-8"))
    assert plan["schema"] == "cktir-degauge-hints-v1"
    _assert_no_raw_coords(plan)
    assert reimp.root.semantics and reimp.root.semantics.get("blocks")

    compiled = FlowSchematicCompiler().compile(reimp.root, use_cktir_semantics=True)
    audit = audit_svg_connectivity(compiled, reimp.root)
    assert audit.passed is True, f"Roundtrip cktir-flow audit failed: {audit}"
    assert compiled.metrics.device_overlaps == 0
