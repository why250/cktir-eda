"""Tests for Xschem v0.2.0: hierarchical .sym, PDK symbols, K/S/B stubs, xschemrc, and serdes_sky130 roundtrip."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from cktir.import_spice import import_spice_file
from cktir.model import Design, Device, Instance, Module, Port
from cktir.parser import load_design, parse_design_dict
from cktir.svs import check_svs

from cktir_eda import (
    XschemBackend,
    infer_pdk,
    parse_xschem_sym_pins,
    render_xschem_sym,
    resolve_xschem_device_symbol,
    verify_xschem_extraction,
    write_xschemrc,
)
from cktir_eda.xschem_extract import _extract_xschem_sch_design


def _hier_design() -> Design:
    sub = Module(
        name="INV_CELL",
        kind="module",
        ports={"IN": Port("IN", "in"), "OUT": Port("OUT", "out"), "VDD": Port("VDD", "inout"), "VSS": Port("VSS", "inout")},
        devices={
            "MP": Device("MP", "pmos", "svt", {"D": "OUT", "G": "IN", "S": "VDD", "B": "VDD"}, params={"w": "2u", "l": "180n"}),
            "MN": Device("MN", "nmos", "svt", {"D": "OUT", "G": "IN", "S": "VSS", "B": "VSS"}, params={"w": "1u", "l": "180n"}),
        },
    )
    top = Module(
        name="BUF_TOP",
        kind="module",
        ports={"A": Port("A", "in"), "Y": Port("Y", "out"), "VDD": Port("VDD", "inout"), "VSS": Port("VSS", "inout")},
        instances={
            "X1": Instance("X1", "INV_CELL", {"IN": "A", "OUT": "MID", "VDD": "VDD", "VSS": "VSS"}),
            "X2": Instance("X2", "INV_CELL", {"IN": "MID", "OUT": "Y", "VDD": "VDD", "VSS": "VSS"}),
        },
    )
    return Design(root=top, modules={"BUF_TOP": top, "INV_CELL": sub})


def test_e1_render_xschem_sym_and_pin_parsing(tmp_path: Path) -> None:
    d = _hier_design()
    sym_text, offsets = render_xschem_sym(d.modules["INV_CELL"])
    assert "v {xschem version=3.4.5 file_version=1.2}" in sym_text
    assert set(offsets) == {"IN", "OUT", "VDD", "VSS"}
    assert offsets["IN"][0] < 0 and offsets["OUT"][0] > 0
    assert offsets["VDD"][1] < 0 and offsets["VSS"][1] > 0
    sym_file = tmp_path / "INV_CELL.sym"
    sym_file.write_text(sym_text, encoding="utf-8")
    parsed = parse_xschem_sym_pins(sym_file)
    assert parsed == offsets


def test_e1_hierarchical_materialize_and_extraction_svs(tmp_path: Path) -> None:
    d = _hier_design()
    written = XschemBackend().materialize(d, tmp_path)
    names = {p.name for p in written}
    assert {"BUF_TOP.spice", "BUF_TOP.sch", "INV_CELL.sch", "INV_CELL.sym", "xschemrc"}.issubset(names)

    extracted = _extract_xschem_sch_design(tmp_path / "BUF_TOP.sch", "BUF_TOP")
    assert set(extracted.modules) == {"BUF_TOP", "INV_CELL"}
    assert set(extracted.root.instances) == {"X1", "X2"}
    assert check_svs(d, extracted, allow_port_rename=True).equivalent is True


@pytest.mark.parametrize(
    ("kind", "md", "expected_prefix"),
    [
        ("nmos", "sky130_fd_pr__nfet_01v8", "sky130_fd_pr/nfet_01v8.sym"),
        ("pmos", "sky130_fd_pr__pfet_01v8", "sky130_fd_pr/pfet_01v8.sym"),
        ("res", "sky130_fd_pr__res_high_po_0p35", "sky130_fd_pr/res_high_po_0p35.sym"),
        ("cap", "sky130_fd_pr__cap_mim_m3_1", "sky130_fd_pr/cap_mim_m3_1.sym"),
        ("nmos", "gf180mcu_fd_pr__nfet_03v3", "gf180mcu_fd_pr/nfet_03v3.sym"),
        ("nmos", "sg13g2_lv_nmos", "sg13g2_pr/sg13g2_lv_nmos.sym"),
    ],
)
def test_e2_pdk_symbol_resolution_no_res_fallback(kind: str, md: str, expected_prefix: str) -> None:
    pins = {"D": "N1", "G": "N2", "S": "N3", "B": "VSS"} if kind in ("nmos", "pmos") else {"P": "N1", "N": "N2"}
    dev = Device("X1", kind, "", pins, params={"md": md, "w": "2u", "l": "1u", "mf": "2"})
    spec = resolve_xschem_device_symbol(dev)
    assert spec.sym_path == expected_prefix
    assert spec.sym_path != "devices/res.sym"
    assert f"model={md}" in spec.attrs
    assert any(a.startswith("W=") for a in spec.attrs)
    assert any(a.startswith("L=") for a in spec.attrs)


def test_e2_ksb_primitives_emit_dedicated_stubs_and_roundtrip(tmp_path: Path) -> None:
    mod = Module(
        name="SERDES_PRIMS",
        kind="module",
        ports={"IN": Port("IN", "in"), "OUT": Port("OUT", "out"), "CTRL": Port("CTRL", "in"), "VSS": Port("VSS", "inout")},
        devices={
            "L1": Device("L1", "ind", "", {"P": "IN", "N": "N1"}, value="1n"),
            "L2": Device("L2", "ind", "", {"P": "N1", "N": "OUT"}, value="1n"),
            "K1": Device("K1", "mutual", "", {}, value="0.85", params={"l1": "L1", "l2": "L2"}),
            "S1": Device("S1", "vswitch", "", {"P": "N1", "N": "VSS", "CP": "CTRL", "CN": "VSS"}, params={"md": "SW_IDEAL"}),
            "B1": Device("B1", "bsrc", "", {"P": "OUT", "N": "VSS"}, value="V=0.5*V(IN)"),
        },
    )
    d = Design(root=mod, modules={"SERDES_PRIMS": mod})
    written = XschemBackend().materialize(d, tmp_path)
    names = {p.name for p in written}
    assert {"cktir_bsrc.sym", "cktir_vswitch.sym", "cktir_mutual.sym"}.issubset(names)
    sch_text = (tmp_path / "SERDES_PRIMS.sch").read_text(encoding="utf-8")
    assert "devices/res.sym" not in sch_text
    assert verify_xschem_extraction(d, tmp_path / "SERDES_PRIMS.sch", tmp_path / "ext", require_native=False).equivalent is True


def test_e3_xschemrc_and_code_shown_blocks(tmp_path: Path) -> None:
    doc = {
        "$schema": "cktir/v0.2",
        "module": "SKY_AMP",
        "ports": {"IN": "in", "OUT": "out", "VDD": "inout", "VSS": "inout"},
        "devices": {
            "M1": "nmos.svt (OUT IN VSS B=VSS) md=sky130_fd_pr__nfet_01v8 w=2u l=150n",
            "R1": "res (VDD OUT) md=sky130_fd_pr__res_high_po_0p35 w=1u l=5u",
            "C1": "cap (OUT VSS) md=sky130_fd_pr__cap_mim_m3_1 w=4u l=4u mf=2",
        },
    }
    d = parse_design_dict(doc)
    assert d.ok
    assert infer_pdk(d) == "sky130"
    written = XschemBackend().materialize(d, tmp_path)
    rc_path = tmp_path / "xschemrc"
    assert rc_path in written
    rc_text = rc_path.read_text(encoding="utf-8")
    assert "append XSCHEM_LIBRARY_PATH :." in rc_text
    assert "sky130A/libs.tech/xschem" in rc_text
    assert "env(PDK_ROOT)" in rc_text

    # overwrite=False must not clobber existing xschemrc
    rc_path.write_text("# custom user rc\n", encoding="utf-8")
    write_xschemrc(tmp_path, pdk="sky130", overwrite=False)
    assert rc_path.read_text(encoding="utf-8") == "# custom user rc\n"

    sch_text = (tmp_path / "SKY_AMP.sch").read_text(encoding="utf-8")
    assert "devices/code_shown.sym" in sch_text
    assert "sky130_fd_pr/cap_mim_m3_1.sym" in sch_text
    assert "mf=2" in sch_text
    assert verify_xschem_extraction(d, tmp_path / "SKY_AMP.sch", tmp_path / "ext", require_native=False).equivalent is True


def test_e4_serdes_sky130_spice_to_xschem_roundtrip(tmp_path: Path) -> None:
    spice_src = tmp_path / "serdes_pll_lf.sp"
    spice_src.write_text(
        """* Curated serdes_sky130 hierarchical loop-filter + charge-pump fixture
.subckt CP_CORE UP DN OUT VDD VSS
XM1 OUT UP VDD VDD sky130_fd_pr__pfet_01v8 w=4u l=150n nf=2
XM2 OUT DN VSS VSS sky130_fd_pr__nfet_01v8 w=2u l=150n
.ends CP_CORE

.subckt PLL_LF_TOP UP DN VCTRL VDD VSS
XCP UP DN N_CP VDD VSS CP_CORE
XR1 N_CP VCTRL sky130_fd_pr__res_high_po_0p35 w=1u l=8u
XC1 VCTRL VSS sky130_fd_pr__cap_mim_m3_1 w=10u l=10u mf=4
.ends PLL_LF_TOP
""",
        encoding="utf-8",
    )
    ir_dir = tmp_path / "ir"
    ir_files = import_spice_file(spice_src, ir_dir)
    top_ir = next(f for f in ir_files if f.stem.lower() == "pll_lf_top.ckt")
    design = load_design(top_ir)
    assert design.ok

    xschem_dir = tmp_path / "xschem_proj"
    written = XschemBackend().materialize(design, xschem_dir)
    names = {p.name for p in written}
    assert {"PLL_LF_TOP.sch", "CP_CORE.sch", "CP_CORE.sym", "xschemrc", "PLL_LF_TOP.spice"}.issubset(names)

    extracted = _extract_xschem_sch_design(xschem_dir / "PLL_LF_TOP.sch", "PLL_LF_TOP")
    assert check_svs(design, extracted, allow_port_rename=True).equivalent is True

    if (xschem_bin := shutil.which("xschem")) is not None:
        net_out = tmp_path / "xschem_net"
        net_out.mkdir()
        cp = subprocess.run(
            [xschem_bin, "-n", "-q", "-x", "-o", str(net_out), str((xschem_dir / "PLL_LF_TOP.sch").resolve())],
            cwd=str(xschem_dir), capture_output=True, text=True, timeout=60, check=False,
        )
        assert cp.returncode == 0, cp.stderr
