"""Unit tests for Wave 1A Xschem wire scaling, ink-bounds avoidance, stubs, and boundary rails."""
from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from cktir.model import Device, Module, Port
from cktir.schematic.api import ModuleGeometryPlan as CktirGeometryPlan
from cktir.schematic.api import PlacedSymbolPlan

from cktir_eda._eda_routing import ModuleGeometryPlan as EdaGeometryPlan
from cktir_eda.xschem_layout import XschemObstacleBox, XschemPinPlacement, plan_xschem_ports_and_wires


def _seg_crosses_interior(x1: int, y1: int, x2: int, y2: int, box: XschemObstacleBox) -> bool:
    bx0, bx1 = min(box.x_min, box.x_max), max(box.x_min, box.x_max)
    by0, by1 = min(box.y_min, box.y_max), max(box.y_min, box.y_max)
    if y1 == y2:
        return (by0 < y1 < by1) and (max(min(x1, x2), bx0) < min(max(x1, x2), bx1))
    if x1 == x2:
        return (bx0 < x1 < bx1) and (max(min(y1, y2), by0) < min(max(y1, y2), by1))
    return True


def _point_in_box(x: int, y: int, box: XschemObstacleBox) -> bool:
    bx0, bx1 = min(box.x_min, box.x_max), max(box.x_min, box.x_max)
    by0, by1 = min(box.y_min, box.y_max), max(box.y_min, box.y_max)
    return bx0 <= x <= bx1 and by0 <= y <= by1


def _sample_mod() -> Module:
    return Module(
        name="amp",
        ports={
            "vin": Port("vin", "in"),
            "vout": Port("vout", "out"),
            "vbias": Port("vbias", "inout"),
            "vdd": Port("vdd", "in", category="power"),
            "vss": Port("vss", "in", category="ground"),
        },
        devices={
            "M1": Device("M1", "nmos", "svt", {"D": "vout", "G": "vin", "S": "vss", "B": "vss"}),
            "R1": Device("R1", "res", "", {"P": "vdd", "N": "vout"}, value="1k"),
        },
    )


def test_public_api_contract_and_dataclasses() -> None:
    sig = inspect.signature(plan_xschem_ports_and_wires)
    assert list(sig.parameters) == ["mod", "placed_boxes", "pin_coords", "geometry_plan", "grid_step", "max_wire_span"]
    assert sig.parameters["grid_step"].default == 20.0
    assert sig.parameters["max_wire_span"].default == 320.0

    box = XschemObstacleBox(0.0, 0.0, 40.0, 60.0, "M1")
    pin = XschemPinPlacement("devices/ipin.sym", -60, 0, 0, 0, "p_vin", "vin", None)
    with pytest.raises(AttributeError):
        box.owner = "M2"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        pin.x = 10  # type: ignore[misc]


def test_10z2_wire_scaling_and_obstacle_preservation() -> None:
    mod = _sample_mod()
    boxes = [
        XschemObstacleBox(0.0, -40.0, 40.0, 40.0, "M1"),
        XschemObstacleBox(120.0, -40.0, 160.0, 40.0, "R1"),
    ]
    pin_coords = {"vout": [("M1", 40, -20, "D"), ("R1", 120, -20, "N")]}
    gp = CktirGeometryPlan(
        module_name="amp",
        grid_step=10.0,
        placements={"M1": PlacedSymbolPlan("M1", 10.0, 0.0), "R1": PlacedSymbolPlan("R1", 70.0, 0.0)},
        wires={"vout": ((20.0, -10.0, 60.0, -10.0),)},
        geometry_plan_version=2,
    )
    wires, _ = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=gp)
    assert wires == [(40, -20, 120, -20, "vout")]


def test_strict_interior_crossing_rejected_and_rerouted() -> None:
    mod = _sample_mod()
    boxes = [
        XschemObstacleBox(0.0, -40.0, 40.0, 40.0, "M1"),
        XschemObstacleBox(80.0, -60.0, 140.0, 60.0, "BLOCK"),
        XschemObstacleBox(200.0, -40.0, 240.0, 40.0, "R1"),
    ]
    pin_coords = {"vout": [("M1", 40, 0, "D"), ("R1", 200, 0, "N")]}
    gp = CktirGeometryPlan(
        module_name="amp",
        grid_step=10.0,
        placements={},
        wires={"vout": ((20.0, 0.0, 100.0, 0.0),)},  # scales to y=0 straight through BLOCK
        geometry_plan_version=2,
    )
    wires, _ = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=gp)
    assert wires, "Expected obstacle-free fallback wire around BLOCK"
    for x1, y1, x2, y2, _ in wires:
        for b in boxes:
            assert not _seg_crosses_interior(x1, y1, x2, y2, b)


def test_tightly_packed_boxes_fallback_to_outward_stubs() -> None:
    mod = _sample_mod()
    # Huge obstacle wall blocking all +-20*step detours between pins
    boxes = [
        XschemObstacleBox(0.0, -40.0, 40.0, 40.0, "M1"),
        XschemObstacleBox(60.0, -1000.0, 140.0, 1000.0, "WALL"),
        XschemObstacleBox(160.0, -40.0, 200.0, 40.0, "R1"),
    ]
    pin_coords = {"vout": [("M1", 40, 0, "D"), ("R1", 160, 0, "N")]}
    wires, pins = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=None)
    assert wires == []
    lab_pins = [p for p in pins if p.sym_path == "devices/lab_pin.sym" and p.lab == "vout"]
    assert len(lab_pins) == 2
    for lp in lab_pins:
        assert lp.leader_wire is not None
        assert not any(_point_in_box(lp.x, lp.y, b) for b in boxes)


def test_tier3_and_long_span_nets_truncated_to_stubs() -> None:
    mod = _sample_mod()
    boxes = [
        XschemObstacleBox(0.0, -40.0, 40.0, 40.0, "M1"),
        XschemObstacleBox(400.0, -40.0, 440.0, 40.0, "R1"),
    ]
    pin_coords = {
        "vdd": [("M1", 20, -40, "D"), ("R1", 420, -40, "P")],
        "vout": [("M1", 40, 0, "D"), ("R1", 400, 0, "N")],  # Tier-1 signal net stays continuously routed
        "aux_ctrl": [("M1", 0, 20, "G"), ("R1", 440, 20, "P")],  # non-Tier-1 span = 440 > 320 -> stubs
    }
    wires, pins = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=None)
    assert any(w[4] == "vout" for w in wires), "Tier-1 signal net 'vout' must remain continuously routed"
    assert not any(w[4] == "vdd" for w in wires)
    assert not any(w[4] == "aux_ctrl" for w in wires)
    stubs_by_net = {net: [p for p in pins if p.sym_path == "devices/lab_pin.sym" and p.lab == net] for net in ("vdd", "aux_ctrl")}
    assert len(stubs_by_net["vdd"]) == 2
    assert len(stubs_by_net["aux_ctrl"]) == 2


def test_boundary_rails_clear_outward_lab_pin_text() -> None:
    mod = _sample_mod()
    boxes = [XschemObstacleBox(100.0, -40.0, 140.0, 40.0, "M1")]
    pin_coords = {
        "very_long_input_net": [("M1", 100, 0, "G")],
        "very_long_output_net": [("M1", 140, 0, "D")],
    }
    _, pins = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=None)
    left_stub = next(p for p in pins if p.sym_path == "devices/lab_pin.sym" and p.lab == "very_long_input_net")
    right_stub = next(p for p in pins if p.sym_path == "devices/lab_pin.sym" and p.lab == "very_long_output_net")
    ipins = [p for p in pins if p.sym_path == "devices/ipin.sym"]
    opins = [p for p in pins if p.sym_path == "devices/opin.sym"]
    assert all(p.x <= left_stub.x - 160 for p in ipins), f"ipin rail too close to left lab_pin: {ipins} vs {left_stub}"
    assert all(p.x >= right_stub.x + 160 for p in opins), f"opin rail too close to right lab_pin: {opins} vs {right_stub}"


def test_lab_pin_outward_orientation_and_20_unit_leader() -> None:
    mod = _sample_mod()
    boxes = [XschemObstacleBox(100.0, -40.0, 140.0, 40.0, "M1")]
    pin_coords = {
        "vin": [("M1", 100, 0, "G")],
        "vout": [("M1", 140, 0, "D")],
    }
    _, pins = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=None)
    vin_stub = next(p for p in pins if p.sym_path == "devices/lab_pin.sym" and p.lab == "vin")
    vout_stub = next(p for p in pins if p.sym_path == "devices/lab_pin.sym" and p.lab == "vout")
    assert (vin_stub.x, vin_stub.y, vin_stub.rot, vin_stub.mir) == (80, 0, 0, 0)
    assert vin_stub.leader_wire == (100, 0, 80, 0)
    assert (vout_stub.x, vout_stub.y, vout_stub.rot, vout_stub.mir) == (160, 0, 0, 1)
    assert vout_stub.leader_wire == (140, 0, 160, 0)


def test_boundary_rail_alignment_for_top_level_ports() -> None:
    mod = _sample_mod()
    boxes = [
        XschemObstacleBox(0.0, -40.0, 40.0, 40.0, "M1"),
        XschemObstacleBox(120.0, -40.0, 160.0, 40.0, "R1"),
    ]
    pin_coords = {"vin": [("M1", 0, 0, "G")], "vout": [("R1", 160, -20, "N")]}
    _, pins = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=None)
    ipins = [p for p in pins if p.sym_path == "devices/ipin.sym"]
    opins = [p for p in pins if p.sym_path == "devices/opin.sym"]
    iopins = [p for p in pins if p.sym_path == "devices/iopin.sym"]
    assert len(ipins) == 2 and len({p.x for p in ipins}) == 1 and all(p.mir == 0 for p in ipins)
    assert len(opins) == 1 and opins[0].x > 160 and opins[0].mir == 1
    # Power/ground rails match xschem_sym.py's dir=inout to satisfy real Xschem DRC (rc=0)
    assert len(iopins) == 2 and all(p.x > 160 for p in iopins)
    assert len({(p.x, p.y) for p in ipins + opins + iopins}) == len(ipins + opins + iopins)
    for p in ipins + opins + iopins:
        assert not any(_point_in_box(p.x, p.y, b) for b in boxes)


def test_edge_cases_empty_plan_and_duck_typed_plans() -> None:
    mod = _sample_mod()
    wires, pins = plan_xschem_ports_and_wires(mod, placed_boxes=[], pin_coords={}, geometry_plan=None)
    assert wires == []
    assert len([p for p in pins if p.sym_path in ("devices/ipin.sym", "devices/opin.sym", "devices/iopin.sym")]) == 5

    boxes = [XschemObstacleBox(0.0, -40.0, 40.0, 40.0, "M1"), XschemObstacleBox(120.0, -40.0, 160.0, 40.0, "R1")]
    pin_coords = {"vout": [("M1", 40, -20, "D"), ("R1", 120, -20, "N")]}
    for gp in (
        EdaGeometryPlan(module_name="amp", grid_step=10.0, wires={"vout": [(20.0, -10.0, 60.0, -10.0)]}),
        SimpleNamespace(grid_step=10.0, wires={"vout": [(20.0, -10.0, 60.0, -10.0)]}),
    ):
        w, _ = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=gp)  # type: ignore[arg-type]
        assert w == [(40, -20, 120, -20, "vout")]


def test_routed_wire_avoids_foreign_net_pin_and_stub_fallback_avoids_foreign_net() -> None:
    """Regression: routed wires must not corner/pass over foreign pins, and crowded stubs never short foreign nets."""
    mod = _sample_mod()
    # Mirrors pfd_sc_prog: net 'up' connects (5940,630)->(6120,570) while 'vss' owns (6120,630) & (6120,600)
    boxes = [
        XschemObstacleBox(5905.0, 580.0, 5935.0, 620.0, "M1"),
        XschemObstacleBox(6085.0, 580.0, 6115.0, 620.0, "M2"),
    ]
    pin_coords = {
        "up": [("M1", 5940, 630, "D"), ("M2", 6120, 570, "D")],
        "vss": [("M2", 6120, 630, "S"), ("M2", 6120, 600, "B")],
    }
    wires, _ = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=None)
    for x1, y1, x2, y2, net in wires:
        if net == "up":
            for fx, fy in ((6120, 630), (6120, 600)):
                assert not (y1 == y2 == fy and min(x1, x2) <= fx <= max(x1, x2))
                assert not (x1 == x2 == fx and min(y1, y2) <= fy <= max(y1, y2))

    # Crowded stubs inside a large instance box: t0 at (130,440) and t7 at (170,440) must NOT both land on (150,440)
    big_boxes = [XschemObstacleBox(0.0, 300.0, 300.0, 700.0, "Xbig")]
    pin_coords2 = {
        "t0": [("Xbig", 130, 440, "t0")],
        "t7": [("Xbig", 170, 440, "t7")],
    }
    _, pins2 = plan_xschem_ports_and_wires(mod, placed_boxes=big_boxes, pin_coords=pin_coords2, geometry_plan=None)
    t0_stub = next(p for p in pins2 if p.sym_path == "devices/lab_pin.sym" and p.lab == "t0")
    t7_stub = next(p for p in pins2 if p.sym_path == "devices/lab_pin.sym" and p.lab == "t7")
    assert (t0_stub.x, t0_stub.y) != (t7_stub.x, t7_stub.y)


def test_compact_geometry_plan_columns_preserves_non_empty_upstream_wires() -> None:
    from cktir.schematic.api import ModuleGeometryPlan, PlacedSymbolPlan

    from cktir_eda.xschem_layout import compact_geometry_plan_columns

    placements = {
        "M1": PlacedSymbolPlan(ref="M1", x=220.0, y=100.0, orient="R0"),
        "M2": PlacedSymbolPlan(ref="M2", x=460.0, y=100.0, orient="R0"),
        "M3": PlacedSymbolPlan(ref="M3", x=700.0, y=100.0, orient="R0"),
    }
    upstream_wires = {"sig": ((220.0, 100.0, 460.0, 100.0), (460.0, 100.0, 700.0, 100.0))}
    plan_with_wires = ModuleGeometryPlan(
        module_name="m_wired",
        grid_step=10.0,
        placements=placements,
        wires=upstream_wires,
    )
    preserved = compact_geometry_plan_columns(plan_with_wires, plan_scale=2.0)
    assert preserved is plan_with_wires
    assert preserved.placements == placements
    assert preserved.wires == upstream_wires

    plan_without_wires = ModuleGeometryPlan(
        module_name="m_unwired",
        grid_step=10.0,
        placements=placements,
        wires={},
    )
    compacted = compact_geometry_plan_columns(plan_without_wires, plan_scale=2.0)
    assert compacted is not None
    assert compacted.placements["M2"].x < placements["M2"].x
    assert compacted.placements["M3"].x < placements["M3"].x


def test_port_tap_lab_pin_never_touches_foreign_wire_interior() -> None:
    """Regression for ctle5g_tgate_s: port tap lab_pin stub must not land on a foreign vertical wire interior."""
    import re

    from cktir_eda.backend_xschem import XschemBackend
    from cktir_eda.xschem_layout import _segs_short

    tgate = Module(
        name="tgate_reg",
        ports={
            "a": Port("a", "inout"),
            "b": Port("b", "inout"),
            "en": Port("en", "in"),
            "en_b": Port("en_b", "in"),
            "vdd": Port("vdd", "inout", category="power"),
            "vss": Port("vss", "inout", category="ground"),
        },
        devices={
            "Mn": Device("Mn", "nmos", "std", {"D": "a", "G": "en", "S": "b", "B": "vss"}, params={"md": "sky130_fd_pr__nfet_01v8"}),
            "Mp": Device("Mp", "pmos", "std", {"D": "a", "G": "en_b", "S": "b", "B": "vdd"}, params={"md": "sky130_fd_pr__pfet_01v8"}),
        },
    )
    sch = XschemBackend().render_xschem_sch(tgate, pdk="sky130")
    wire_re = re.compile(r"^N\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+\{lab=([^}\s]+)\}")
    segs: list[tuple[int, int, int, int, str]] = []
    for line in sch.splitlines():
        m = wire_re.match(line.strip())
        if m:
            segs.append((int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5)))
    assert segs, "Expected routed wires and lab_pin stubs in generated tgate schematic"
    for i, (ax1, ay1, ax2, ay2, anet) in enumerate(segs):
        for bx1, by1, bx2, by2, bnet in segs[i + 1 :]:
            if anet != bnet:
                assert not _segs_short(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2), (
                    f"Foreign wire collision: {anet} {(ax1, ay1, ax2, ay2)} vs {bnet} {(bx1, by1, bx2, by2)}"
                )


def test_boundary_port_rails_clear_routed_wire_trunks() -> None:
    """Regression for pi_v4_5g: ipin/opin boundary rails must stay strictly outside routed vertical wire trunks."""
    mod = _sample_mod()
    boxes = [
        XschemObstacleBox(100.0, 0.0, 140.0, 40.0, "M1"),
        XschemObstacleBox(100.0, 200.0, 140.0, 240.0, "R1"),
    ]
    pin_coords = {
        "vout": [("M1", 100, 20, "D"), ("R1", 100, 220, "N")],
        "vin": [("M1", 100, 10, "G")],
    }
    gp = CktirGeometryPlan(
        module_name="amp",
        grid_step=20.0,
        placements={},
        # Vertical trunk extending far left to x=-140 (where default left_x=40 or shifted rail could sit)
        wires={"vout": ((100.0, 20.0, -140.0, 20.0), (-140.0, 20.0, -140.0, 220.0), (-140.0, 220.0, 100.0, 220.0))},
        geometry_plan_version=2,
    )
    wires, pins = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=gp)
    assert wires, "Expected routed trunk wire to be preserved"
    min_wire_x = min(min(x1, x2) for x1, _, x2, _, _ in wires)
    max_wire_x = max(max(x1, x2) for x1, _, x2, _, _ in wires)
    ipins = [p for p in pins if p.sym_path == "devices/ipin.sym"]
    opins = [p for p in pins if p.sym_path in ("devices/opin.sym", "devices/iopin.sym")]
    assert all(p.x < min_wire_x for p in ipins), f"ipin collided with wire trunk x={min_wire_x}: {ipins}"
    assert all(p.x > max_wire_x for p in opins), f"opin/iopin collided with wire trunk x={max_wire_x}: {opins}"


def test_expand_xschem_plan_ink_spacing_preserves_wires_and_symmetry() -> None:
    from cktir_eda.xschem_layout import expand_xschem_plan_ink_spacing

    placements = {
        "mp1p": PlacedSymbolPlan(ref="mp1p", x=210.0, y=110.0, orient="R0"),
        "mc1p": PlacedSymbolPlan(ref="mc1p", x=280.0, y=110.0, orient="MY"),
        "mn1p": PlacedSymbolPlan(ref="mn1p", x=250.0, y=340.0, orient="R0"),
    }
    wires = {"sig": ((220.0, 110.0, 270.0, 110.0), (270.0, 110.0, 270.0, 340.0))}
    plan = CktirGeometryPlan(module_name="rec", grid_step=10.0, placements=placements, wires=wires)
    expanded = expand_xschem_plan_ink_spacing(plan, plan_scale=2.0, min_x_gap=260.0)
    assert expanded is not None
    # Same-row gap 140 -> >= 260 in Xschem units (130 in 10.0-grid units)
    assert (expanded.placements["mc1p"].x - expanded.placements["mp1p"].x) * 2.0 >= 260.0
    # Intermediate lower-row device stays strictly between mp1p and mc1p
    assert expanded.placements["mp1p"].x < expanded.placements["mn1p"].x < expanded.placements["mc1p"].x
    # Upstream wires are preserved (never cleared)
    assert expanded.wires and "sig" in expanded.wires


def test_mos_bulk_stub_uses_longer_leader_clear_of_symbol_text() -> None:
    mod = _sample_mod()
    boxes = [XschemObstacleBox(305.0, 560.0, 335.0, 600.0, "M1")]
    pin_coords = {"vss": [("M1", 340, 580, "B")]}
    _, pins = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=None)
    stub = next(p for p in pins if p.sym_path == "devices/lab_pin.sym" and p.lab == "vss")
    assert stub.x >= 400, f"Expected MOS bulk stub pushed clear of text (>=400), got {stub}"
    assert stub.mir == 1


def test_mod_params_code_block_placed_below_envelope() -> None:
    import re

    from cktir_eda.backend_xschem import XschemBackend

    mod = Module(
        name="pblock",
        params={"win": "2"},
        ports={"g": Port("g", "in"), "d": Port("d", "out"), "s": Port("s", "inout")},
        devices={"M1": Device("M1", "nmos", "std", {"D": "d", "G": "g", "S": "s", "B": "s"})},
    )
    sch = XschemBackend().render_xschem_sch(mod, pdk="sky130")
    m = re.search(r"C \{devices/code\.sym\} (-?\d+) (-?\d+) \d+ \d+ \{name=CKTIR_MOD_PARAMS", sch)
    assert m is not None
    assert int(m.group(2)) > 0, f"CKTIR_MOD_PARAMS should be placed below schematic envelope, got y={m.group(2)}"


def test_upstream_non_rail_signal_wires_override_tier3_stub_truncation() -> None:
    """Regression for slicer_5g/lc_vco_5g: approved upstream wires for vp/vn/outp_b must not become stubs."""
    mod = Module(
        name="tank",
        ports={"vp": Port("vp", "inout"), "vdd": Port("vdd", "inout", category="power")},
        devices={
            f"M{i}": Device(f"M{i}", "pmos", "std", {"D": "vp", "G": "vp", "S": "vdd", "B": "vdd"})
            for i in range(6)
        },
    )
    boxes = [XschemObstacleBox(i * 260.0 - 15.0, 180.0, i * 260.0 + 15.0, 220.0, f"M{i}") for i in range(6)]
    pin_coords = {
        "vp": [(f"M{i}", i * 260 + 20, 230, "D") for i in range(6)],
        "vdd": [(f"M{i}", i * 260 + 20, 170, "S") for i in range(6)],
    }
    gp = CktirGeometryPlan(
        module_name="tank",
        grid_step=20.0,
        placements={},
        wires={
            "vp": ((20.0, 230.0, 1320.0, 230.0),),
            "vdd": ((20.0, 170.0, 1320.0, 170.0),),
        },
        geometry_plan_version=2,
    )
    wires, _ = plan_xschem_ports_and_wires(mod, placed_boxes=boxes, pin_coords=pin_coords, geometry_plan=gp)
    assert any(w[4] == "vp" for w in wires), "Non-rail upstream signal net 'vp' must remain continuously wired"
    assert not any(w[4] == "vdd" for w in wires), "True power rail 'vdd' must remain a rail symbol/stub"
