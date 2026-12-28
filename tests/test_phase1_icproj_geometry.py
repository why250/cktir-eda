"""Unit tests for Wave 1C clean-room .icproj.json and eda-source-v3 geometry reader."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from cktir.model import Design, Device, Module, Port
from cktir.schematic.api import validate_geometry_plan

from cktir_eda.backend_eda_source_v3 import export_eda_source_v3
from cktir_eda.icproj_geometry import load_icproj_geometry_plans


def _cs_amp_design() -> Design:
    mod = Module(
        name="cs_amp",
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
    return Design(root=mod, modules={"cs_amp": mod})


def test_roundtrip_eda_source_v3_payload(tmp_path: Path) -> None:
    design = _cs_amp_design()
    payload = export_eda_source_v3(design)
    plans_from_dict = load_icproj_geometry_plans(payload, design=design)
    assert "cs_amp" in plans_from_dict
    plan = plans_from_dict["cs_amp"]
    assert plan.grid_step == 10.0
    assert plan.geometry_plan_version == 2
    assert set(plan.placements) == {"M1", "R1"}
    assert validate_geometry_plan(plan, design.root) == []
    for segs in plan.wires.values():
        for x1, y1, x2, y2 in segs:
            assert all(math.isfinite(v) for v in (x1, y1, x2, y2))
            assert x1 == x2 or y1 == y2

    json_path = tmp_path / "cs_amp.eda-source-v3.json"
    json_path.write_text(json.dumps(payload), encoding="utf-8")
    plans_from_path = load_icproj_geometry_plans(json_path, design=design)
    assert plans_from_path == plans_from_dict


def test_icproj_documents_fixture_with_ui_metadata_ignored(tmp_path: Path) -> None:
    design = _cs_amp_design()
    fixture = {
        "schemaVersion": "2.0",
        "cloudSync": {"userId": "anon", "theme": "dark"},
        "viewport": {"zoom": 1.5, "pan": [12, -34]},
        "documents": [
            {
                "name": "cs_amp",
                "style": {"gridColor": "#eee"},
                "instances": [
                    {"ref": "M1", "placement": {"x": 14.0, "y": 23.0, "rotation": 90, "mirror": "horizontal"}},
                    {"ref": "R1", "placement": {"x": 86.0, "y": -12.0, "rotation": 180, "mirror": "vertical"}},
                ],
                "wires": [
                    {"net": "vout", "points": [[10, 20], [50, 20], [80, 50]]},
                ],
            }
        ],
    }
    icproj_path = tmp_path / "demo.icproj.json"
    icproj_path.write_text(json.dumps(fixture), encoding="utf-8")

    plans = load_icproj_geometry_plans(icproj_path, design=design)
    plan = plans["cs_amp"]
    assert plan.grid_step == 10.0
    assert plan.geometry_plan_version == 2
    assert (plan.placements["M1"].x, plan.placements["M1"].y, plan.placements["M1"].orient) == (10.0, 20.0, "MYR90")
    assert (plan.placements["R1"].x, plan.placements["R1"].y, plan.placements["R1"].orient) == (90.0, -10.0, "MY")
    assert plan.wires["vout"] == ((10.0, 20.0, 50.0, 20.0), (50.0, 20.0, 80.0, 20.0), (80.0, 20.0, 80.0, 50.0))
    assert validate_geometry_plan(plan, design.root) == []


@pytest.mark.parametrize(
    ("rotation", "mirror", "expected"),
    [
        (0, "none", "R0"),
        (90, "none", "R90"),
        (180, "none", "R180"),
        (270, "none", "R270"),
        (0, "horizontal", "MY"),
        (90, "horizontal", "MYR90"),
        (180, "horizontal", "MX"),
        (270, "horizontal", "MXR90"),
        (0, "vertical", "MX"),
        (90, "vertical", "MXR90"),
        (180, "vertical", "MY"),
        (270, "vertical", "MYR90"),
        (0, True, "MY"),
        (0, False, "R0"),
    ],
)
def test_d4_orientation_mapping_full_table(rotation: int, mirror: str | bool, expected: str) -> None:
    payload = {
        "documents": [
            {
                "name": "m",
                "instances": [{"ref": "M1", "placement": {"x": 0, "y": 0, "rotation": rotation, "mirror": mirror}}],
                "wires": [],
            }
        ]
    }
    plan = load_icproj_geometry_plans(payload)["m"]
    assert plan.placements["M1"].orient == expected


def test_rejects_unsupported_schema_and_malformed_json(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unsupported schema"):
        load_icproj_geometry_plans({"schema": "unknown-v99", "documents": []})
    with pytest.raises(ValueError, match="Unsupported .icproj.json"):
        load_icproj_geometry_plans({"schemaVersion": "9.0", "documents": []})
    with pytest.raises(ValueError, match="Unsupported geometry payload"):
        load_icproj_geometry_plans({"unrelated": []})

    bad_json = tmp_path / "bad.icproj.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed JSON"):
        load_icproj_geometry_plans(bad_json)


@pytest.mark.parametrize("bad_coord", [float("nan"), float("inf"), float("-inf"), "10", True])
def test_rejects_non_finite_and_non_numeric_coordinates(bad_coord: object) -> None:
    payload = {
        "documents": [{"name": "m", "instances": [{"ref": "M1", "placement": {"x": bad_coord, "y": 0}}], "wires": []}]
    }
    with pytest.raises(ValueError, match="finite numeric"):
        load_icproj_geometry_plans(payload)


def test_rejects_invalid_rotation_mirror_and_duplicate_refs() -> None:
    with pytest.raises(ValueError, match="multiple of 90"):
        load_icproj_geometry_plans(
            {"documents": [{"name": "m", "instances": [{"ref": "M1", "placement": {"x": 0, "y": 0, "rotation": 45}}]}]}
        )
    with pytest.raises(ValueError, match="Unsupported mirror"):
        load_icproj_geometry_plans(
            {"documents": [{"name": "m", "instances": [{"ref": "M1", "placement": {"x": 0, "y": 0, "mirror": "diag"}}]}]}
        )
    with pytest.raises(ValueError, match="Duplicate instance reference"):
        load_icproj_geometry_plans(
            {
                "documents": [
                    {
                        "name": "m",
                        "instances": [
                            {"ref": "M1", "placement": {"x": 0, "y": 0}},
                            {"ref": "M1", "placement": {"x": 20, "y": 0}},
                        ],
                    }
                ]
            }
        )


def test_design_ref_matching_fails_on_mismatch() -> None:
    design = _cs_amp_design()
    missing_ref = {"documents": [{"name": "cs_amp", "instances": [{"ref": "M1", "placement": {"x": 0, "y": 0}}]}]}
    with pytest.raises(ValueError, match="Geometry plan mismatch"):
        load_icproj_geometry_plans(missing_ref, design=design)

    extra_ref = {
        "documents": [
            {
                "name": "cs_amp",
                "instances": [
                    {"ref": "M1", "placement": {"x": 0, "y": 0}},
                    {"ref": "R1", "placement": {"x": 20, "y": 0}},
                    {"ref": "M99", "placement": {"x": 40, "y": 0}},
                ],
            }
        ]
    }
    with pytest.raises(ValueError, match="Unexpected placement refs"):
        load_icproj_geometry_plans(extra_ref, design=design)


def test_loads_cktir_flow_geom_v2_json_with_elements_and_wire_pairs(tmp_path: Path) -> None:
    design = _cs_amp_design()
    geom_payload = {
        "module_name": "cs_amp",
        "grid_step": 10,
        "geometry_plan_version": 2,
        "elements": [
            {"ref": "M1", "kind": "nmos", "x": 160, "y": 290, "orient": "R0"},
            {"ref": "R1", "kind": "res", "x": 160, "y": 190, "orient": "MY"},
        ],
        "wires": [
            ["vout", [[170, 210, 170, 270]]],
        ],
    }
    geom_path = tmp_path / "cs_amp.geom.json"
    geom_path.write_text(json.dumps(geom_payload), encoding="utf-8")

    plans = load_icproj_geometry_plans(geom_path, design=design)
    assert "cs_amp" in plans
    plan = plans["cs_amp"]
    assert plan.grid_step == 10.0
    assert plan.geometry_plan_version == 2
    assert (plan.placements["M1"].x, plan.placements["M1"].y, plan.placements["M1"].orient) == (160.0, 290.0, "R0")
    assert (plan.placements["R1"].x, plan.placements["R1"].y, plan.placements["R1"].orient) == (160.0, 190.0, "MY")
    assert plan.wires == {"vout": ((170.0, 210.0, 170.0, 270.0),)}
    assert validate_geometry_plan(plan, design.root) == []

    # Directory loading also works
    plans_dir = load_icproj_geometry_plans(tmp_path, design=design)
    assert plans_dir == plans


def test_loads_analog_canvas_v93_icproj_skipping_ui_markers_and_symbolic_routes(tmp_path: Path) -> None:
    design = _cs_amp_design()
    v93_payload = {
        "schemaVersion": 93,
        "name": "cs_amp",
        "topDocumentId": "main",
        "documents": [
            {
                "id": "main",
                "name": "dut",
                "instances": [
                    {"type": "vdd-port", "id": "vdd_top", "coordinate": [160, 0]},
                    {"type": "ground", "id": "gnd_0", "coordinate": [160, 400]},
                    {"type": "port", "id": "p_vin", "coordinate": [60, 290]},
                    {"type": "nmos", "name": "M1", "id": "inst-1", "coordinate": [160, 290]},
                    {"type": "resistor", "name": "R1", "id": "inst-2", "coordinate": [160, 190], "mirror": "horizontal"},
                ],
                "routes": [
                    {"id": "wire-1", "start": {"terminal": ["inst-1", "D"]}, "end": {"terminal": ["inst-2", "2"]}},
                ],
            },
            {
                "id": "unused_child",
                "name": "unused_child",
                "instances": [{"type": "port", "id": "p0", "coordinate": [0, 0]}],
                "routes": [],
            },
        ],
    }
    ic_path = tmp_path / "cs_amp.icproj.json"
    ic_path.write_text(json.dumps(v93_payload), encoding="utf-8")

    plans = load_icproj_geometry_plans(ic_path, design=design)
    assert list(plans) == ["cs_amp"]
    plan = plans["cs_amp"]
    assert set(plan.placements) == {"M1", "R1"}
    assert (plan.placements["M1"].x, plan.placements["M1"].y, plan.placements["M1"].orient) == (160.0, 290.0, "R0")
    assert (plan.placements["R1"].x, plan.placements["R1"].y, plan.placements["R1"].orient) == (160.0, 190.0, "MY")
    assert validate_geometry_plan(plan, design.root) == []
