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


def test_lowercase_upstream_mos_pins_reanchor_wires_without_spurious_fallback_stubs() -> None:
    """Inlined MOS wrappers retain lowercase d/g/s/b keys; native D/G/S/B must still shift wires."""
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan

    mod = Module(
        name="mos_cap_ci_demo",
        ports={
            "fn": Port(name="fn", direction="in"),
            "tb0": Port(name="tb0", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
        },
        devices={
            "Mcn0": Device(
                ref="Mcn0",
                kind="nmos",
                variant="sky130_fd_pr__nfet_01v8",
                pins={"D": "tb0", "G": "fn", "S": "tb0", "B": "vss"},
                params={"W": "0.45", "L": "0.18"},
            ),
        },
    )
    plan = ModuleGeometryPlan(
        module_name="mos_cap_ci_demo",
        grid_step=10.0,
        placements={
            "Mcn0": PlacedSymbolPlan(
                ref="Mcn0",
                x=400.0,
                y=280.0,
                orient="R0",
                pins=(
                    ("d", (360.0, 260.0)),
                    ("g", (360.0, 280.0)),
                    ("s", (360.0, 300.0)),
                    ("b", (400.0, 320.0)),
                ),
                keepout=(360.0, 240.0, 440.0, 320.0),
                pin_sides=(("d", "left"), ("g", "left"), ("s", "left"), ("b", "bottom")),
            ),
        },
        wires={
            "tb0": (
                (360.0, 260.0, 300.0, 260.0),
                (300.0, 260.0, 300.0, 300.0),
                (300.0, 300.0, 360.0, 300.0),
            ),
            "fn": ((280.0, 280.0, 360.0, 280.0),),
        },
    )
    _, sheet = render_xschem_fidelity_sch(mod, plan, pdk="sky130")
    # Every non-bulk native pin (D, G, S) must be touched by a real wire of its net, with 0 fallback stubs.
    mcn0 = next(pl for pl in sheet.placements if pl.ref == "Mcn0")
    for pn, net in (("D", "tb0"), ("G", "fn"), ("S", "tb0")):
        px, py = mcn0.pin_world[pn]
        touched = any(
            w.net == net and ((w.x1, w.y1) == (px, py) or (w.x2, w.y2) == (px, py))
            for w in sheet.wires
        )
        assert touched, f"pin {pn} at {(px, py)} not connected by real wire for net {net}"
    assert not [st for st in sheet.port_stubs if st.is_fallback and st.net in {"tb0", "fn"}]
    assert sheet.metrics.isolated_device_count == 0


def test_port_stub_rotates_away_from_foreign_pin_and_wire_short() -> None:
    """When a native MOS pin changes side, a port stub must not cross B/S pins or foreign wires."""
    from cktir_eda._eda_routing import UpstreamStub
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan

    mod = Module(
        name="tgate_stub_demo",
        ports={
            "a": Port(name="a", direction="inout"),
            "b": Port(name="b", direction="inout"),
            "en": Port(name="en", direction="in"),
            "vss": Port(name="vss", direction="inout"),
        },
        devices={
            "Mn": Device(
                ref="Mn",
                kind="nmos",
                variant="sky130_fd_pr__nfet_01v8",
                pins={"D": "a", "G": "en", "S": "b", "B": "vss"},
                params={"W": "4", "L": "0.18"},
            ),
        },
    )
    # Upstream places stub('a') pointing LEFT (-20, 0), which on native R90 Mn runs through B(vss) & S(b).
    plan = ModuleGeometryPlan(
        module_name="tgate_stub_demo",
        grid_step=10.0,
        placements={
            "Mn": PlacedSymbolPlan(
                ref="Mn",
                x=190.0,
                y=156.6667,
                orient="R90",
                pins=(
                    ("d", (200.0, 163.3333)),
                    ("g", (190.0, 150.0)),
                    ("s", (180.0, 163.3333)),
                    ("b", (190.0, 163.3333)),
                ),
                keepout=(170.0, 140.0, 210.0, 180.0),
                pin_sides=(("d", "right"), ("g", "top"), ("s", "left"), ("b", "bottom")),
            ),
        },
        stubs=(
            UpstreamStub(net="a", anchor=(200.0, 163.3333), tip=(180.0, 163.3333)),
        ),
    )
    _, sheet = render_xschem_fidelity_sch(mod, plan, pdk="sky130")
    mn = next(pl for pl in sheet.placements if pl.ref == "Mn")
    a_stub = next(st for st in sheet.port_stubs if st.net == "a" and not st.is_fallback)
    ax, ay = a_stub.anchor
    tx, ty = a_stub.tip
    assert (ax, ay) == mn.pin_world["D"]
    # Stub must never cross Mn.B (vss) or Mn.S (b)
    for bad_pin in ("B", "S"):
        bx, by = mn.pin_world[bad_pin]
        on_h = abs(ay - ty) < 1e-3 and abs(by - ay) < 1e-3 and min(ax, tx) <= bx <= max(ax, tx)
        on_v = abs(ax - tx) < 1e-3 and abs(bx - ax) < 1e-3 and min(ay, ty) <= by <= max(ay, ty)
        assert not (on_h or on_v), f"stub(a) {a_stub} collides with {bad_pin} at {(bx, by)}"
