"""Unit tests for the PDK-agnostic ERC-clean Xschem GUI testbench exporter."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from cktir_eda.serdes_business_tbs import BUSINESS_TB_BLOCKS
from cktir_eda.xschem_gui_tb import (
    GuiTbSource,
    GuiTbSpec,
    build_serdes_gui_tb_spec,
    export_serdes_gui_tb,
    parse_xschem_sym_geometry,
    render_gui_tb_xschemrc,
    render_xschem_gui_tb,
)

_TALL_SLICER_SYM = """\
v {xschem version=3.4.5 file_version=1.2}
G {}
K {type=subcircuit
format="@name @pinlist @symname"
template="name=x1"}
V {}
S {}
E {}
L 4 -100 -200 100 -200 {}
L 4 100 -200 100 200 {}
L 4 100 200 -100 200 {}
L 4 -100 200 -100 -200 {}
L 4 -100 -160 -110 -160 {}
B 5 -112.5 -162.5 -107.5 -157.5 {name=inp dir=in}
L 4 -100 -120 -110 -120 {}
B 5 -112.5 -122.5 -107.5 -117.5 {name=inn dir=in}
L 4 -100 120 -110 120 {}
B 5 -112.5 117.5 -107.5 122.5 {name=t1 dir=in}
L 4 -100 160 -110 160 {}
B 5 -112.5 157.5 -107.5 162.5 {name=t0 dir=in}
L 4 100 -30 110 -30 {}
B 5 107.5 -32.5 112.5 -27.5 {name=qp dir=out}
L 4 0 -200 0 -210 {}
B 5 -2.5 -212.5 2.5 -207.5 {name=vdd dir=inout}
L 4 0 200 0 210 {}
B 5 -2.5 207.5 2.5 212.5 {name=vss dir=inout}
"""


def test_tall_narrow_symbol_side_pins_exit_horizontally(tmp_path: Path) -> None:
    sym_path = tmp_path / "tall_dut.sym"
    sym_path.write_text(_TALL_SLICER_SYM, encoding="utf-8")

    geom = parse_xschem_sym_geometry(sym_path)
    assert geom.bbox == (-100.0, -200.0, 100.0, 200.0)

    spec = GuiTbSpec(
        tb_name="tall",
        dut_module="tall_dut",
        title="Tall symbol test",
        sources=(GuiTbSource("vsource", "Vdd", "vdd", "0", "1.8"),),
        net_overrides={"vss": "0"},
        lib_directive=".lib /foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice tt",
        sim_control=".control\nop\n.endc",
    )
    sch = render_xschem_gui_tb(spec, sym_path, cx=760, cy=400)
    wire_by_net = {
        m.group(5): tuple(int(m.group(i)) for i in range(1, 5))
        for m in re.finditer(r"^N (-?\d+) (-?\d+) (-?\d+) (-?\d+) \{lab=([^}]+)\}$", sch, re.M)
    }
    # Side-wall pins must extend horizontally left (x2 < x1, y1 == y2) even though |dy| > |dx|.
    for side_pin in ("inp", "inn", "t1", "t0"):
        x1, y1, x2, y2 = wire_by_net[side_pin]
        assert y1 == y2 and x2 < x1, f"{side_pin} did not exit horizontally left: {(x1, y1, x2, y2)}"
    # Right-wall pin extends horizontally right.
    x1, y1, x2, y2 = wire_by_net["qp"]
    assert y1 == y2 and x2 > x1
    # Top/bottom pins extend vertically outward.
    x1, y1, x2, y2 = wire_by_net["vdd"]
    assert x1 == x2 and y2 < y1
    x1, y1, x2, y2 = wire_by_net["0"]
    assert x1 == x2 and y2 > y1


@pytest.mark.parametrize("block", BUSINESS_TB_BLOCKS)
def test_all_serdes_gui_tbs_render_erc_clean_symbols(tmp_path: Path, block: str) -> None:
    spec = build_serdes_gui_tb_spec(block, pdk_root="/foss/pdks", corner="tt")
    sym_path = tmp_path / f"{spec.dut_module}.sym"
    # Minimal matching box with distinct side pins
    sym_lines = [
        "v {xschem version=3.4.5 file_version=1.2}",
        "G {}",
        'K {type=subcircuit\nformat="@name @pinlist @symname"\ntemplate="name=x1"}',
        "V {}", "S {}", "E {}",
        "L 4 -100 -160 100 -160 {}",
        "L 4 100 -160 100 160 {}",
        "L 4 100 160 -100 160 {}",
        "L 4 -100 160 -100 -160 {}",
    ]
    used_nets = sorted({s.p_net for s in spec.sources} | {s.n_net for s in spec.sources})
    for idx, net in enumerate(used_nets):
        if net == "0":
            continue
        dy = -120 + idx * 20
        sym_lines.append(f"B 5 -112.5 {dy - 2.5} -107.5 {dy + 2.5} {{name={net} dir=inout}}")
    sym_path.write_text("\n".join(sym_lines) + "\n", encoding="utf-8")

    tb_path = export_serdes_gui_tb(block, tmp_path, write_xschemrc=True)
    assert tb_path.name == f"tb_{block}_gui.sch"
    text = tb_path.read_text(encoding="utf-8")
    assert f"C {{{spec.dut_module}.sym}}" in text
    assert "only_toplevel=true" in text
    assert "tcleval(.lib $::env(PDK_ROOT)/sky130A/libs.tech/ngspice/sky130.lib.spice tt)" in text
    assert "devices/vsource.sym" in text or "devices/isource.sym" in text
    assert "devices/gnd.sym" in text
    names = re.findall(r"\bname=([A-Za-z0-9_]+)", text)
    assert len(names) == len(set(names)), f"Duplicate instance names in {block}: {names}"
    assert (tmp_path / "xschemrc").is_file()


def test_render_gui_tb_xschemrc_supports_all_open_pdks() -> None:
    for pdk, token in (("sky130", "sky130A"), ("ihp_sg13g2", "ihp-sg13g2"), ("gf180mcu", "gf180mcuD")):
        rc = render_gui_tb_xschemrc(pdk)
        assert f"set env(PDK) {token}" in rc
        assert "set netlist_dir" in rc
        assert "SPICE_USERINIT_DIR" in rc


def test_gui_tb_errors_are_explicit(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unsupported serdes GUI TB block"):
        export_serdes_gui_tb("unknown_block", tmp_path)
    with pytest.raises(FileNotFoundError, match="DUT symbol not found"):
        export_serdes_gui_tb("tcoil_5g", tmp_path)
