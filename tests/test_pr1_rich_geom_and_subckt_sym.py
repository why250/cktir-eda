"""Unit tests for PR-1: rich .geom.json v2 preservation, convex_normal, and 3x upstream subcircuit .sym synthesis."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from _xschem_test_geom import make_module_geometry_plan
from cktir.model import Design, Device, Instance, Module, Port
from cktir.schematic.api import validate_geometry_plan

from cktir_eda import (
    PlacedSymbolPlan,
    UpstreamImplicitTie,
    UpstreamMarker,
    UpstreamRail,
    UpstreamStub,
    XschemBackend,
    apply_d4,
    extract_subcircuit_symbol_geometry,
    load_icproj_geometry_plans,
    parse_xschem_sym_pins,
    render_xschem_sym,
    render_xschem_sym_from_upstream,
    verify_xschem_extraction,
)
from cktir_eda.xschem_inline import remap_inlined_geometry_plans


def _hierarchical_design() -> Design:
    sub = Module(
        name="rx_ind_pdk",
        ports={
            "pa": Port("pa", "inout"),
            "pb": Port("pb", "inout"),
            "ct": Port("ct", "inout", category="power"),
            "sub": Port("sub", "inout", category="ground"),
        },
        devices={
            "L1": Device("L1", "ind", "", {"P": "pa", "N": "ct"}, value="3n"),
            "L2": Device("L2", "ind", "", {"P": "ct", "N": "pb"}, value="3n"),
            "Rsub": Device("Rsub", "res", "", {"P": "ct", "N": "sub"}, value="100k"),
        },
    )
    top = Module(
        name="rx_stage",
        ports={
            "inp": Port("inp", "in"),
            "outp": Port("outp", "out"),
            "vdd": Port("vdd", "in", category="power"),
            "vss": Port("vss", "in", category="ground"),
        },
        devices={
            "M1": Device("M1", "nmos", "svt", {"D": "outp", "G": "inp", "S": "vss", "B": "vss"}, params={"w": "2u", "l": "180n"}),
        },
        instances={
            "Xind": Instance("Xind", "rx_ind_pdk", {"pa": "outp", "pb": "outp", "ct": "vdd", "sub": "vss"}),
        },
    )
    return Design(root=top, modules={"rx_stage": top, "rx_ind_pdk": sub})


def _rich_geom_payload() -> dict[str, object]:
    return {
        "module_name": "rx_stage",
        "grid_step": 10,
        "geometry_plan_version": 2,
        "elements": [
            {
                "ref": "Xind",
                "kind": "subckt",
                "x": 290,
                "y": 90,
                "orient": "MY",
                "pins": [["pa", [330, 90]], ["pb", [250, 90]], ["ct", [290, 60]], ["sub", [290, 120]]],
                "keepout": [250, 60, 330, 120],
                "is_instance": True,
                "module_name": "rx_ind_pdk",
                "pin_sides": [["pa", "left"], ["pb", "right"], ["ct", "top"], ["sub", "bottom"]],
                "symbol_hint": "box",
                "convex_normal": [0.0, -1.0],
            },
            {
                "ref": "M1",
                "kind": "nmos",
                "x": 290,
                "y": 240,
                "orient": "R0",
                "pins": [["D", [300, 220]], ["G", [270, 240]], ["S", [300, 260]]],
                "keepout": [270, 220, 310, 260],
                "is_instance": False,
                "module_name": "",
                "pin_sides": [],
                "symbol_hint": "box",
            },
        ],
        "wires": [
            ["outp", [[300, 220, 330, 220], [330, 220, 330, 90], [250, 90, 250, 220], [250, 220, 300, 220]]],
        ],
        "stubs": [
            ["inp", [270, 240], [240, 240]],
            ["outp", [330, 150], [360, 150]],
        ],
        "rails": [
            {"net": "vdd", "role": "power", "y": 10, "x_span": [100, 500], "marker_x": 290, "taps": [["Xind", "ct"]]},
        ],
        "markers": [
            {"net": "vss", "role": "ground", "anchor": [290, 120], "tip": [290, 130]},
            {"net": "vss", "role": "ground", "anchor": [300, 260], "tip": [300, 270]},
        ],
        "implicit_ties": [
            ["M1", "B", "vss"],
        ],
    }


def test_geom_v2_preserves_rich_fields_convex_normal_and_digest(tmp_path: Path) -> None:
    design = _hierarchical_design()
    payload = _rich_geom_payload()
    geom_path = tmp_path / "rx_stage.geom.json"
    geom_path.write_text(json.dumps(payload), encoding="utf-8")

    plans = load_icproj_geometry_plans(geom_path, design=design)
    plan = plans["rx_stage"]
    assert validate_geometry_plan(plan, design.root) == []
    assert len(plan.source_geom_digest) == 64

    xind = plan.placements["Xind"]
    assert isinstance(xind, PlacedSymbolPlan)
    assert xind.is_instance is True
    assert xind.module_name == "rx_ind_pdk"
    assert xind.orient == "MY"
    assert xind.keepout == (250.0, 60.0, 330.0, 120.0)
    assert dict(xind.pins) == {"pa": (330.0, 90.0), "pb": (250.0, 90.0), "ct": (290.0, 60.0), "sub": (290.0, 120.0)}
    assert dict(xind.pin_sides) == {"pa": "left", "pb": "right", "ct": "top", "sub": "bottom"}
    assert xind.symbol_hint == "box"
    assert xind.convex_normal == (0.0, -1.0)
    assert plan.placements["M1"].convex_normal is None

    assert plan.stubs == (
        UpstreamStub("inp", (270.0, 240.0), (240.0, 240.0)),
        UpstreamStub("outp", (330.0, 150.0), (360.0, 150.0)),
    )
    assert plan.rails == (
        UpstreamRail("vdd", "power", 10.0, (100.0, 500.0), 290.0, (("Xind", "ct"),)),
    )
    assert plan.markers == (
        UpstreamMarker("vss", "ground", (290.0, 120.0), (290.0, 130.0)),
        UpstreamMarker("vss", "ground", (300.0, 260.0), (300.0, 270.0)),
    )
    assert plan.implicit_ties == (
        UpstreamImplicitTie("M1", "B", "vss"),
    )


def test_rejects_malformed_convex_normal() -> None:
    payload = _rich_geom_payload()
    payload["elements"][0]["convex_normal"] = [float("nan"), 1.0]  # type: ignore[index]
    with pytest.raises(ValueError, match="finite numeric"):
        load_icproj_geometry_plans(payload)


def test_remap_inlined_geometry_plans_updates_rails_and_implicit_ties() -> None:
    plans = load_icproj_geometry_plans(_rich_geom_payload())
    remapped = remap_inlined_geometry_plans(plans, {"rx_stage": {"M1": "M1_inlined", "Xind": "Xind_ren"}})
    assert remapped is not None
    gp = remapped["rx_stage"]
    assert "M1_inlined" in gp.placements
    assert gp.rails[0].taps == (("Xind_ren", "ct"),)
    assert gp.implicit_ties == (UpstreamImplicitTie("M1_inlined", "B", "vss"),)


@pytest.mark.parametrize("orient", ["R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90"])
def test_3x_subcircuit_sym_synthesis_zero_pin_mismatch_all_d4_orients(tmp_path: Path, orient: str) -> None:
    design = _hierarchical_design()
    sub = design.modules["rx_ind_pdk"]
    ox, oy = 290.0, 90.0
    local_pins = {"pa": (-40.0, 0.0), "pb": (40.0, 0.0), "ct": (0.0, -30.0), "sub": (0.0, 30.0)}
    world_pins = [[pn, [ox + apply_d4(lx, ly, orient)[0], oy + apply_d4(lx, ly, orient)[1]]] for pn, (lx, ly) in local_pins.items()]
    corners = [apply_d4(kx, ky, orient) for kx in (-40.0, 40.0) for ky in (-30.0, 30.0)]
    world_ko = [
        ox + min(c[0] for c in corners),
        oy + min(c[1] for c in corners),
        ox + max(c[0] for c in corners),
        oy + max(c[1] for c in corners),
    ]
    payload = _rich_geom_payload()
    payload["elements"][0]["orient"] = orient  # type: ignore[index]
    payload["elements"][0]["pins"] = world_pins  # type: ignore[index]
    payload["elements"][0]["keepout"] = world_ko  # type: ignore[index]

    plans = load_icproj_geometry_plans(payload, design=design)
    upstreams = extract_subcircuit_symbol_geometry(plans)
    assert "rx_ind_pdk" in upstreams

    sym_text, offs = render_xschem_sym_from_upstream(sub, upstreams["rx_ind_pdk"], scale=3.0)
    sym_path = tmp_path / "rx_ind_pdk.sym"
    sym_path.write_text(sym_text, encoding="utf-8")
    parsed_pins = parse_xschem_sym_pins(sym_path)
    assert parsed_pins == offs

    # Verify zero pin mismatch at 3x world scale under the instance's D4 orientation
    for pn, (wx, wy) in dict(plans["rx_stage"].placements["Xind"].pins).items():
        dx, dy = apply_d4(parsed_pins[pn][0], parsed_pins[pn][1], orient)
        assert (ox * 3.0 + dx, oy * 3.0 + dy) == (wx * 3.0, wy * 3.0)

    # Also verify render_xschem_sym dispatches to upstream synthesis by default at 3x
    sym_text2, offs2 = render_xschem_sym(sub, upstream_geom=upstreams["rx_ind_pdk"])
    assert sym_text2 == sym_text
    assert offs2 == offs


def test_backend_materialize_honors_subcircuit_orient_and_passes_svs(tmp_path: Path) -> None:
    design = _hierarchical_design()
    plans = load_icproj_geometry_plans(_rich_geom_payload(), design=design)
    plans["rx_ind_pdk"] = make_module_geometry_plan(design.modules["rx_ind_pdk"])
    out_dir = tmp_path / "xschem_out"
    XschemBackend().materialize(design, out_dir, geometry_plan=plans, inline_single_device_wrappers=False)

    sch_text = (out_dir / "rx_stage.sch").read_text(encoding="utf-8")
    # Xind has orient="MY" -> Xschem rot=0, mir=1
    m = re.search(r"^C \{rx_ind_pdk\.sym\}\s+(-?\d+)\s+(-?\d+)\s+(\d+)\s+(\d+)\s+\{name=Xind\}", sch_text, re.M)
    assert m is not None, f"Expected oriented Xind instance in:\n{sch_text}"
    assert (int(m.group(3)), int(m.group(4))) == (0, 1)

    svs = verify_xschem_extraction(design, out_dir / "rx_stage.sch", tmp_path / "svs_work")
    assert svs.equivalent is True
