"""Regression tests for single-device port-stub connectivity, D4 subckt pin align, and G4 .model hoisting (Wave 1D / PR-1D)."""
from __future__ import annotations

from cktir.model import Device, Instance, Module, Port

from cktir_eda._eda_routing import ModuleGeometryPlan, PlacedSymbolPlan, UpstreamStub
from cktir_eda.fidelity_bridge import translate_module_fidelity
from cktir_eda.gate_execution import _extract_top_level_model_cards, _prepend_missing_models
from cktir_eda.xschem_fidelity import XschemSymbolProfile


def _make_single_res_plan(stub_tip_offset: float) -> tuple[Module, ModuleGeometryPlan]:
    mod = Module(
        name="res_wrap",
        ports={"a": Port("a", "inout"), "b": Port("b", "inout")},
        devices={"R1": Device(ref="R1", kind="resistor", variant="res", pins={"p": "a", "n": "b"})},
    )
    pl = PlacedSymbolPlan(
        ref="R1",
        x=100.0,
        y=100.0,
        orient="R0",
        pins=(("p", (100.0, 90.0)), ("n", (100.0, 110.0))),
        keepout=(90.0, 90.0, 110.0, 110.0),
    )
    plan = ModuleGeometryPlan(
        module_name="res_wrap",
        grid_step=10.0,
        placements={"R1": pl},
        wires={},
        stubs=(
            UpstreamStub(net="a", anchor=(100.0, 90.0), tip=(100.0, 90.0 - stub_tip_offset)),
            UpstreamStub(net="b", anchor=(100.0, 110.0), tip=(100.0, 110.0 + stub_tip_offset)),
        ),
    )
    return mod, plan


def test_single_device_wrapper_nonzero_port_stubs_not_isolated() -> None:
    mod, plan = _make_single_res_plan(stub_tip_offset=20.0)
    sheet = translate_module_fidelity(mod, plan, XschemSymbolProfile(mod))
    assert sheet.metrics.isolated_device_count == 0


def test_multi_device_sheet_stub_only_device_still_flagged_isolated() -> None:
    mod = Module(
        name="two_res",
        ports={"a": Port("a", "inout"), "b": Port("b", "inout"), "c": Port("c", "inout")},
        devices={
            "R1": Device(ref="R1", kind="resistor", variant="res", pins={"p": "a", "n": "b"}),
            "R2": Device(ref="R2", kind="resistor", variant="res", pins={"p": "a", "n": "c"}),
        },
    )
    p1 = PlacedSymbolPlan(
        ref="R1", x=100.0, y=100.0, orient="R0",
        pins=(("p", (100.0, 90.0)), ("n", (100.0, 110.0))),
        keepout=(90.0, 90.0, 110.0, 110.0),
    )
    p2 = PlacedSymbolPlan(
        ref="R2", x=240.0, y=100.0, orient="R0",
        pins=(("p", (240.0, 90.0)), ("n", (240.0, 110.0))),
        keepout=(230.0, 90.0, 250.0, 110.0),
    )
    plan = ModuleGeometryPlan(
        module_name="two_res",
        grid_step=10.0,
        placements={"R1": p1, "R2": p2},
        wires={"a": ((60.0, 90.0, 100.0, 90.0),)},
        stubs=(
            UpstreamStub(net="a", anchor=(240.0, 90.0), tip=(240.0, 70.0)),
            UpstreamStub(net="c", anchor=(240.0, 110.0), tip=(240.0, 130.0)),
        ),
    )
    sheet = translate_module_fidelity(mod, plan, XschemSymbolProfile(mod))
    assert sheet.metrics.isolated_device_count == 1


def test_subckt_d4_mirror_aligns_mirrored_instance_pins() -> None:
    mod = Module(
        name="top_sub",
        ports={"a": Port("a", "inout"), "b": Port("b", "inout"), "sub": Port("sub", "inout")},
        instances={"Xr": Instance(name="Xr", module_name="rdiv32k", pin_bindings={"a": "a", "b": "b", "sub": "sub"})},
    )
    # Upstream places `sub` at bottom (0, +30) while shared symbol has `sub` at top (0, -30) -> MX match!
    gp = PlacedSymbolPlan(
        ref="Xr", x=100.0, y=100.0, orient="R0", is_instance=True, module_name="rdiv32k",
        pins=(("a", (60.0, 100.0)), ("b", (140.0, 100.0)), ("sub", (100.0, 130.0))),
        keepout=(60.0, 70.0, 140.0, 130.0),
    )
    plan = ModuleGeometryPlan(
        module_name="top_sub",
        grid_step=10.0,
        placements={"Xr": gp},
        wires={},
        stubs=(
            UpstreamStub(net="a", anchor=(60.0, 100.0), tip=(40.0, 100.0)),
            UpstreamStub(net="b", anchor=(140.0, 100.0), tip=(160.0, 100.0)),
            UpstreamStub(net="sub", anchor=(100.0, 130.0), tip=(100.0, 150.0)),
        ),
    )
    profile = XschemSymbolProfile(
        mod,
        sub_pin_offsets={"rdiv32k": {"a": (-120.0, 0.0), "b": (120.0, 0.0), "sub": (0.0, -90.0)}},
    )
    sheet = translate_module_fidelity(mod, plan, profile)
    assert sheet.metrics.subckt_pin_mismatch_count == 0
    assert sheet.placements[0].orient == "MX"


def test_subckt_non_congruent_pin_offset_still_reported() -> None:
    mod = Module(
        name="top_bad",
        ports={"ap": Port("ap", "inout"), "an": Port("an", "inout")},
        instances={"Xcc": Instance(name="Xcc", module_name="cc_soft", pin_bindings={"ap": "ap", "an": "an"})},
    )
    # Upstream puts both ap and an on left, while shared symbol has ap left and an right (non-D4-congruent)
    gp = PlacedSymbolPlan(
        ref="Xcc", x=100.0, y=100.0, orient="R0", is_instance=True, module_name="cc_soft",
        pins=(("ap", (60.0, 90.0)), ("an", (60.0, 110.0))),
        keepout=(60.0, 70.0, 140.0, 130.0),
    )
    plan = ModuleGeometryPlan(module_name="top_bad", grid_step=10.0, placements={"Xcc": gp}, wires={})
    profile = XschemSymbolProfile(
        mod,
        sub_pin_offsets={"cc_soft": {"ap": (-120.0, 0.0), "an": (120.0, 0.0)}},
    )
    sheet = translate_module_fidelity(mod, plan, profile)
    assert sheet.metrics.subckt_pin_mismatch_count == 2


def test_extract_and_prepend_top_level_model_cards() -> None:
    src = """* ESD testbench
.model sw_hbm sw(vt=0.5 vh=0.0
+ ron=1 roff=1e9)
.subckt hs_esd_5g pad vss
.model local_d d(is=1e-14)
S1 pad vss pad vss sw_hbm
.ends hs_esd_5g
.model d_clamp d(is=1e-12)
"""
    cards = _extract_top_level_model_cards(src)
    assert len(cards) == 2
    assert "sw_hbm" in cards[0] and "+ ron=1 roff=1e9)" in cards[0]
    assert "d_clamp" in cards[1]
    assert all("local_d" not in c for c in cards)

    ir_netlist = ".subckt hs_esd_5g pad vss\nS1 pad vss pad vss sw_hbm\n.ends\n"
    patched = _prepend_missing_models(ir_netlist, cards)
    assert ".model sw_hbm sw(vt=0.5 vh=0.0\n+ ron=1 roff=1e9)" in patched
    assert ".model d_clamp d(is=1e-12)" in patched
    assert _prepend_missing_models(patched, cards) == patched
