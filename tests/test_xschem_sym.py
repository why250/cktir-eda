"""Unit tests for the semantic Xschem (.sym) symbol generator."""
from __future__ import annotations

from pathlib import Path

from cktir.model import Device, Module, Port

from cktir_eda.xschem_sym import classify_xschem_pins, parse_xschem_sym_pins, render_xschem_sym


def test_five_bucket_semantic_xschem_sym_and_grid_alignment(tmp_path: Path) -> None:
    """Positive supplies top, negative/ground bottom, inputs left-upper, controls left-lower, outputs right."""
    mod = Module(
        name="serdes_rx_ctle_shunt_5g_pdk",
        ports={
            "vdd": Port(name="vdd", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
            "inp": Port(name="inp", direction="inout"),
            "inn": Port(name="inn", direction="inout"),
            "vbias": Port(name="vbias", direction="inout"),
            "eq0": Port(name="eq0", direction="inout"),
            "eq1": Port(name="eq1", direction="inout"),
            "outp": Port(name="outp", direction="inout"),
            "outn": Port(name="outn", direction="inout"),
        },
    )
    layout = classify_xschem_pins(mod)
    assert layout.top_power == ("vdd",)
    assert layout.bottom_ground_neg == ("vss",)
    assert layout.left_inputs == ("inp", "inn", "vbias")
    assert layout.left_controls == ("eq0", "eq1")
    assert layout.right_outputs == ("outp", "outn")
    assert layout.shape == "rect"

    sym_text, offsets = render_xschem_sym(mod, grid_step=20.0)
    assert "{dash=2}" in sym_text
    # Every pin snapped to 20px grid
    for pname, (px, py) in offsets.items():
        assert px % 20.0 == 0.0 and py % 20.0 == 0.0, f"{pname} off-grid: {(px, py)}"
    # Semantic spatial invariants
    assert offsets["vdd"][1] < offsets["inp"][1] < offsets["eq0"][1] < offsets["vss"][1]
    assert offsets["inp"][0] < offsets["vdd"][0] < offsets["outp"][0]

    # Exact round-trip with parse_xschem_sym_pins
    sym_path = tmp_path / "ctle.sym"
    sym_path.write_text(sym_text, encoding="utf-8")
    assert parse_xschem_sym_pins(sym_path) == offsets


def test_iconic_inverter_and_opamp_xschem_sym(tmp_path: Path) -> None:
    """Inverter and op-amp emit standard Xschem vector shapes with 20px-snapped pins."""
    inv = Module(
        name="serdes_cmos_inv",
        ports={
            "a": Port(name="a", direction="inout"),
            "y": Port(name="y", direction="inout"),
            "vdd": Port(name="vdd", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
        },
    )
    inv_text, inv_off = render_xschem_sym(inv, grid_step=20.0)
    assert "A 4 " in inv_text
    assert inv_off["a"][0] < inv_off["y"][0]
    assert inv_off["vdd"][1] < inv_off["a"][1] < inv_off["vss"][1]
    inv_path = tmp_path / "inv.sym"
    inv_path.write_text(inv_text, encoding="utf-8")
    assert parse_xschem_sym_pins(inv_path) == inv_off

    ota = Module(
        name="ota_folded_cascode",
        ports={
            "vip": Port(name="vip", direction="inout"),
            "vin": Port(name="vin", direction="inout"),
            "en": Port(name="en", direction="inout"),
            "vout": Port(name="vout", direction="inout"),
            "vdd": Port(name="vdd", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
        },
    )
    ota_text, ota_off = render_xschem_sym(ota, grid_step=20.0)
    assert "T {+}" in ota_text and "T {-}" in ota_text
    assert ota_off["vip"][1] < ota_off["vin"][1] < ota_off["en"][1]
    assert ota_off["vip"][0] < ota_off["vout"][0]
    for pname, (px, py) in ota_off.items():
        assert px % 20.0 == 0.0 and py % 20.0 == 0.0, f"{pname} off-grid: {(px, py)}"


def test_topology_assisted_inout_direction_inference() -> None:
    """Ambiguous inout ports fall back to MOSFET gate->left / drain->right inference."""
    mod = Module(
        name="custom_gain_cell",
        ports={
            "sig_1": Port(name="sig_1", direction="inout"),
            "node_x": Port(name="node_x", direction="inout"),
            "vdd": Port(name="vdd", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
        },
        devices={
            "M1": Device(ref="M1", kind="nmos", variant="std", pins={"D": "node_x", "G": "sig_1", "S": "vss", "B": "vss"}),
        },
    )
    layout = classify_xschem_pins(mod)
    assert layout.left_inputs == ("sig_1",)
    assert layout.right_outputs == ("node_x",)


def test_symname_does_not_collide_with_top_power_pin_label() -> None:
    import re

    mod = Module(
        name="serdes_rx_ctle_shunt_5g_pdk",
        ports={
            "vdd": Port(name="vdd", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
            "inp": Port(name="inp", direction="inout"),
            "outp": Port(name="outp", direction="inout"),
        },
    )
    sym_text, _ = render_xschem_sym(mod, grid_step=20.0)
    symname_m = re.search(r"T \{@symname\} (-?\d+) (-?\d+)", sym_text)
    vdd_m = re.search(r"T \{vdd\} (-?\d+) (-?\d+)", sym_text)
    assert symname_m is not None and vdd_m is not None
    assert int(symname_m.group(2)) - int(vdd_m.group(2)) >= 18
