"""Unit and integration tests for PR-2: EDA-agnostic fidelity_bridge kernel and thin xschem_fidelity adapter."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from _xschem_test_geom import make_module_geometry_plan
from cktir.model import Design, Device, Instance, Module, Port

from cktir_eda import (
    ModuleGeometryPlan,
    NativeSymbolMetrics,
    PlacedSymbolPlan,
    XschemBackend,
    load_icproj_geometry_plans,
    render_xschem_fidelity_sch,
    translate_module_fidelity,
    verify_xschem_extraction,
)
from cktir_eda.fidelity_origin import (
    infer_pin_approach_axes,
    nudge_overlapping_footprints,
    select_best_d4_orient,
    solve_optimal_device_origin,
)
from cktir_eda.fidelity_routes import detect_transposed_side_pairs, merge_and_reanchor_net_routes
from cktir_eda.fidelity_types import MaterializedPlacement, PinApproach


class _MockKiCadProfile:
    """Minimal non-Xschem EdaSymbolProfile proving fidelity_bridge is 100% EDA-agnostic."""

    eda_name = "kicad_mock"
    scale = 1.0
    major_grid = 2.54
    snap_grid = 1.27
    y_axis_sign = -1.0

    def sanitize_net_name(self, raw_net: str) -> str:
        return "GND" if raw_net == "0" else raw_net.replace("<", "_").replace(">", "")

    def resolve_device_symbol(self, ref: str, dev: Device) -> NativeSymbolMetrics:
        return NativeSymbolMetrics(
            sym_path="Device:R",
            pin_offsets={"P": (0.0, -2.54), "N": (0.0, 2.54)},
            body_bbox=(-1.27, -2.54, 1.27, 2.54),
        )

    def resolve_subcircuit_symbol(self, inst: Instance) -> NativeSymbolMetrics:
        return NativeSymbolMetrics(sym_path=f"{inst.module_name}.kicad_sym", pin_offsets={}, body_bbox=(-2.54, -2.54, 2.54, 2.54))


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
            {"net": "vss", "role": "ground", "y": 310, "x_span": [100, 500], "marker_x": 290, "taps": [["M1", "S"]]},
        ],
        "markers": [
            {"net": "vss", "role": "ground", "anchor": [290, 120], "tip": [290, 130]},
        ],
        "implicit_ties": [
            ["M1", "B", "vss"],
        ],
    }


def test_convex_normal_breaks_symmetric_two_pin_d4_tie() -> None:
    native = NativeSymbolMetrics(
        sym_path="devices/ind.sym",
        pin_offsets={"P": (0.0, -30.0), "N": (0.0, 30.0)},
        body_bbox=(-10.0, -25.0, 10.0, 25.0),
        allowed_orients=("R0", "MY"),
        default_convex_normal=(1.0, 0.0),
    )
    # Pins P=(100, 80), N=(100, 120) are symmetric under R0 and MY, but convex_normal=(-1, 0) forces MY
    p = PlacedSymbolPlan(
        ref="L1", x=100.0, y=100.0, orient="R0",
        pins=(("P", (100.0, 80.0)), ("N", (100.0, 120.0))),
        convex_normal=(-1.0, 0.0),
    )
    assert select_best_d4_orient(p, native, scale=3.0) == "MY"


def test_decoupled_xy_origin_solver_locks_vertical_conduction_spine() -> None:
    # Upstream MOS at 3x: D=(900, 660), S=(900, 780), G=(810, 720); native offsets D=(20,-30), S=(20,30), G=(-20,0)
    up_pins = {"D": (900.0, 660.0), "S": (900.0, 780.0), "G": (810.0, 720.0)}
    nat_offs = {"D": (20.0, -30.0), "S": (20.0, 30.0), "G": (-20.0, 0.0)}
    apps = {
        "D": PinApproach("V", -1, 120.0),
        "S": PinApproach("V", 1, 120.0),
        "G": PinApproach("H", -1, 90.0),
    }
    ox, oy = solve_optimal_device_origin((870.0, 720.0), up_pins, nat_offs, apps, major_grid=20.0, snap_grid=10.0)
    # X locks vertical D/S conduction spine at x=900 -> ox = 900 - 20 = 880 (0 jog!)
    assert ox == 880.0
    assert oy == 720.0


def test_overlap_only_footprint_nudge_is_noop_when_clear_and_separates_overlaps() -> None:
    p1 = MaterializedPlacement("M1", "nmos.sym", 100.0, 100.0, "R0", False, {"D": (120.0, 70.0)}, (80.0, 70.0, 120.0, 130.0))
    p_far = MaterializedPlacement("M2", "nmos.sym", 300.0, 100.0, "R0", False, {"D": (320.0, 70.0)}, (280.0, 70.0, 320.0, 130.0))
    out_clear, cnt_clear = nudge_overlapping_footprints([p1, p_far], major_grid=20.0, snap_grid=10.0)
    assert cnt_clear == 0
    assert out_clear == [p1, p_far]

    p_hit = MaterializedPlacement("C1", "rfcmim.sym", 110.0, 100.0, "R0", False, {"P": (110.0, 70.0)}, (90.0, 70.0, 130.0, 130.0))
    out_nudged, cnt_nudged = nudge_overlapping_footprints([p1, p_hit], major_grid=20.0, snap_grid=10.0)
    assert cnt_nudged == 1
    assert out_nudged[1].nudged is True
    assert out_nudged[1].body_world[0] >= out_nudged[0].body_world[2] - 1e-3


def test_transposed_side_pairs_and_three_stage_reanchor_with_foldback_collapse() -> None:
    pl = MaterializedPlacement(
        "S1", "vswitch.sym", 200.0, 200.0, "R0", False,
        pin_world={"CP": (160.0, 220.0), "CN": (160.0, 180.0)},
        body_world=(165.0, 175.0, 235.0, 225.0),
    )
    up_pins = {"S1": {"CP": (160.0, 180.0), "CN": (160.0, 220.0)}}
    pairs = detect_transposed_side_pairs([pl], up_pins)
    assert len(pairs) == 1
    assert {pairs[0].pin_a, pairs[0].pin_b} == {"CP", "CN"}

    # Test collinear merge + foldback collapse
    res = merge_and_reanchor_net_routes(
        {
            "n1": [(0.0, 0.0, 40.0, 0.0), (40.0, 0.0, 100.0, 0.0)],
            "n_fold": [(0.0, 40.0, 60.0, 40.0), (60.0, 40.0, 20.0, 40.0)],
        },
        {},
    )
    n1_segs = [w for w in res.wires if w.net == "n1"]
    assert len(n1_segs) == 1
    assert (n1_segs[0].x1, n1_segs[0].x2) == (0.0, 100.0)
    fold_segs = [w for w in res.wires if w.net == "n_fold"]
    assert len(fold_segs) == 1
    assert (fold_segs[0].x1, fold_segs[0].x2) == (0.0, 20.0)


def test_eda_agnostic_mock_profile_net_sanitization_and_y_flip() -> None:
    mod = Module(
        name="r_div",
        ports={"in<0>": Port("in<0>", "in"), "0": Port("0", "in", category="ground")},
        devices={"R1": Device("R1", "res", "", {"P": "in<0>", "N": "0"}, value="1k")},
    )
    plan = ModuleGeometryPlan(
        module_name="r_div",
        grid_step=2.54,
        placements={
            "R1": PlacedSymbolPlan("R1", 10.16, 10.16, "R0", pins=(("P", (10.16, 12.7)), ("N", (10.16, 7.62)))),
        },
        wires={"in<0>": ((0.0, 12.7, 10.16, 12.7),)},
    )
    sheet = translate_module_fidelity(mod, plan, _MockKiCadProfile(), cktir_version="6.0.0")
    assert sheet.eda_name == "kicad_mock"
    assert sheet.net_name_map["0"] == "GND"
    assert sheet.net_name_map["in<0>"] == "in_0"
    assert sheet.placements[0].y < 0.0  # y_axis_sign = -1.0


def test_xschem_fidelity_end_to_end_materialize_provenance_and_svs(tmp_path: Path) -> None:
    design = _hierarchical_design()
    plans = load_icproj_geometry_plans(_rich_geom_payload(), design=design)
    plans["rx_ind_pdk"] = make_module_geometry_plan(design.modules["rx_ind_pdk"])

    # Pure-fidelity mode fails fast when geometry is missing
    with pytest.raises(ValueError, match="requires an upstream geometry_plan"):
        XschemBackend().materialize(design, tmp_path / "fail_out", pure_fidelity=True)

    out_dir = tmp_path / "fidelity_out"
    XschemBackend().materialize(
        design, out_dir, geometry_plan=plans, inline_single_device_wrappers=False, pure_fidelity=True,
    )
    sch_path = out_dir / "rx_stage.sch"
    sch_text = sch_path.read_text(encoding="utf-8")

    # Verify digest & cktir_version provenance in K header
    assert f"cktir_geom_sha={plans['rx_stage'].source_geom_digest}" in sch_text
    assert "cktir_version=" in sch_text
    # Verify Xind placed at 3x (870, 270) with MY orientation (rot=0, mir=1)
    m = re.search(r"^C \{rx_ind_pdk\.sym\}\s+870\s+270\s+0\s+1\s+\{name=Xind\}", sch_text, re.M)
    assert m is not None, f"Expected 3x MY Xind placement in:\n{sch_text}"
    # Verify direct stub ports (devices/ipin.sym, devices/opin.sym) and compact rail symbols
    assert "devices/ipin.sym" in sch_text
    assert "devices/opin.sym" in sch_text
    assert "cktir_vdd.sym" in sch_text
    assert "cktir_gnd.sym" in sch_text

    # Verify FidelityMetrics directly via render_xschem_fidelity_sch
    from cktir_eda import parse_xschem_sym_pins
    sub_offs = {"rx_ind_pdk": parse_xschem_sym_pins(out_dir / "rx_ind_pdk.sym")}
    _, sheet = render_xschem_fidelity_sch(design.root, plans["rx_stage"], sub_pin_offsets=sub_offs)
    assert sheet.metrics.subckt_pin_mismatch_count == 0
    assert sheet.metrics.upstream_wire_preserved_ratio == 1.0
    assert sheet.metrics.reanchor_fallback_count == 0
    assert sheet.metrics.footprint_nudge_count == 0

    # Verify 1-WL SVS round-trip equivalence
    svs = verify_xschem_extraction(design, sch_path, tmp_path / "svs_work")
    assert svs.equivalent is True
    assert infer_pin_approach_axes(plans["rx_stage"], scale=3.0)
