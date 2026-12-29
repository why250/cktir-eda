"""Regression tests for Gate G5 Run #4 fixes: upstream kind='port' refs and unconnected MOS bulk pins."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from cktir.model import Design, Device, Module, Port

from cktir_eda.icproj_geometry import load_icproj_geometry_plans
from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch


def test_load_icproj_geometry_plans_allows_port_kind_matching_module_ports(tmp_path: Path) -> None:
    mod = Module(
        name="ind_demo",
        ports={"p": Port(name="p", direction="inout"), "n": Port(name="n", direction="inout")},
        devices={"L1": Device(ref="L1", kind="ind", variant="ideal", pins={"p": "p", "n": "n"}, params={"value": "1n"})},
    )
    design = Design(root=mod, modules={"ind_demo": mod})
    geom = {
        "module_name": "ind_demo",
        "grid_step": 10,
        "geometry_plan_version": 2,
        "elements": [
            {"ref": "L1", "kind": "ind", "x": 100, "y": 100, "orient": "R0", "pins": [["p", [80, 100]], ["n", [120, 100]]]},
            {"ref": "p", "kind": "port", "x": 60, "y": 100, "orient": "R0", "pins": []},
            {"ref": "n", "kind": "port", "x": 140, "y": 100, "orient": "R0", "pins": []},
        ],
        "wires": [],
        "junctions": [],
        "stubs": [],
        "rails": [],
        "labels": [],
        "implicit_ties": [],
        "viewbox": [0, 0, 200, 200],
        "markers": [],
        "route_labels": [],
        "stub_port_circles": [],
    }
    gp = tmp_path / "ind_demo.geom.json"
    gp.write_text(json.dumps(geom), encoding="utf-8")
    plans = load_icproj_geometry_plans(gp, design=design)
    assert "ind_demo" in plans
    assert "L1" in plans["ind_demo"].placements
    assert "p" not in plans["ind_demo"].placements

    # Unknown non-port ref must still fail hard
    geom["elements"].append({"ref": "bogus_port", "kind": "port", "x": 10, "y": 10, "orient": "R0", "pins": []})
    gp.write_text(json.dumps(geom), encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected placement refs"):
        load_icproj_geometry_plans(gp, design=design)


def test_unconnected_mos_bulk_pin_gets_bulk_tie_preventing_floating_net() -> None:
    mod = Module(
        name="inv_bulk_demo",
        ports={
            "a": Port(name="a", direction="in"),
            "y": Port(name="y", direction="out"),
            "vdd": Port(name="vdd", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
        },
        devices={
            "Mn": Device(ref="Mn", kind="nmos", variant="sky130_fd_pr__nfet_01v8", pins={"D": "y", "G": "a", "S": "vss", "B": "vss"}, params={"W": "1", "L": "0.18"}),
        },
    )
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan

    plan = ModuleGeometryPlan(
        module_name="inv_bulk_demo",
        grid_step=10.0,
        placements={
            "Mn": PlacedSymbolPlan(ref="Mn", x=200.0, y=200.0, orient="MXR90"),
        },
    )
    sch, sheet = render_xschem_fidelity_sch(mod, plan, pdk="sky130")
    assert any(bt.ref == "Mn" and bt.pin == "B" and bt.net == "vss" for bt in sheet.bulk_ties)
    assert "cktir_gnd.sym" in sch
