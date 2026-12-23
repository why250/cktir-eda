"""Tests for Wave 1C: Xschem visual de-gauging (T1) into coordinate-free plan-v3 + intent_notes."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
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
    XschemBackend().materialize(design, mat_dir)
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
    assert plan["schema"] == "semantic-layout-plan-v3"
    assert plan["module"] == design.root.name
    assert len(plan["columns"]) >= 1
    assert len(plan["stage_order"]) == len(plan["columns"])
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
    assert ["M5", "M3", "M1"] in res.plan["columns"]
    assert ["M6", "M4", "M2"] in res.plan["columns"]
    _assert_no_raw_coords(res.plan)
