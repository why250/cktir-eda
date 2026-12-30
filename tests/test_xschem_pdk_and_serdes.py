"""Tests for Xschem v0.2.0: hierarchical .sym, PDK symbols, K/S/B stubs, xschemrc, and serdes_sky130 roundtrip."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from _xschem_test_geom import make_design_geometry_plans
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
    written = XschemBackend().materialize(d, tmp_path, geometry_plan=make_design_geometry_plans(d))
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
    expected_model = md.removeprefix("sky130_fd_pr__") if expected_prefix.startswith("sky130_fd_pr/") else md
    assert f"model={expected_model}" in spec.attrs
    if expected_prefix.startswith("sg13g2_pr/"):
        assert any(a.startswith("w=") for a in spec.attrs)
        assert any(a.startswith("l=") for a in spec.attrs)
        assert any(a.startswith("m=") for a in spec.attrs)
    else:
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
    written = XschemBackend().materialize(d, tmp_path, geometry_plan=make_design_geometry_plans(d))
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
    written = XschemBackend().materialize(d, tmp_path, geometry_plan=make_design_geometry_plans(d))
    rc_path = tmp_path / "xschemrc"
    assert rc_path in written
    rc_text = rc_path.read_text(encoding="utf-8")
    assert "append XSCHEM_LIBRARY_PATH :." in rc_text
    assert "sky130A/libs.tech/xschem" in rc_text
    assert "env(PDK_ROOT)" in rc_text

    sch_text = (tmp_path / "SKY_AMP.sch").read_text(encoding="utf-8")
    assert "devices/code_shown.sym" in sch_text
    assert "sky130_fd_pr/cap_mim_m3_1.sym" in sch_text
    assert "MF=2" in sch_text
    assert verify_xschem_extraction(d, tmp_path / "SKY_AMP.sch", tmp_path / "ext", require_native=False).equivalent is True

    # overwrite=False must not clobber existing xschemrc
    rc_path.write_text("# custom user rc\n", encoding="utf-8")
    write_xschemrc(tmp_path, pdk="sky130", overwrite=False)
    assert rc_path.read_text(encoding="utf-8") == "# custom user rc\n"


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
    written = XschemBackend().materialize(design, xschem_dir, geometry_plan=make_design_geometry_plans(design))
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


def test_xschem_preserves_hierarchical_param_bindings_and_extra_spice_params(tmp_path: Path) -> None:
    """Regression for sky130_serdes_5g: subckt param_bindings, BSIM4/varactor/pulse params, and lab_pin ports."""
    child = Module(
        name="SERDES_NFET_WRAP",
        kind="module",
        params={"w": "1", "l": "0.15", "nf": "1"},
        ports={p: Port(name=p, direction="inout") for p in ("D", "G", "S", "B")},
        devices={
            "Xmos": Device(
                ref="Xmos",
                kind="nmos",
                variant="std",
                pins={"D": "D", "G": "G", "S": "S", "B": "B"},
                params={
                    "md": "sky130_fd_pr__nfet_01v8",
                    "w": "{w}",
                    "l": "{l}",
                    "nf": "{nf}",
                    "ad": "0.58",
                    "as": "0.58",
                    "pd": "4.58",
                    "ps": "4.58",
                },
            ),
        },
        instances={},
    )
    top = Module(
        name="SERDES_PARAM_TOP",
        kind="module",
        params={"v_zap": "2000"},
        ports={p: Port(name=p, direction="inout") for p in ("IN", "OUT", "VDD", "VSS")},
        devices={
            "Xvar": Device(
                ref="Xvar",
                kind="cap",
                variant="std",
                pins={"P": "OUT", "N": "VSS"},
                params={"md": "sky130_fd_pr__cap_var_lvt", "w": "5.2", "l": "0.5", "vm": "6"},
            ),
            "Chbm": Device(ref="Chbm", kind="cap", variant="std", pins={"P": "IN", "N": "VSS"}, value="100p", params={"ic": "{v_zap}"}),
            "Vctrl": Device(
                ref="Vctrl",
                kind="vsrc",
                variant="pulse",
                pins={"P": "IN", "N": "VSS"},
                params={"v0": "0", "v1": "5", "td": "1n", "tr": "200p", "tf": "200p", "pw": "1u", "per": "2u"},
            ),
        },
        instances={
            "Xmn1": Instance(
                name="Xmn1",
                module_name="SERDES_NFET_WRAP",
                pin_bindings={"D": "OUT", "G": "IN", "S": "VSS", "B": "VSS"},
                param_bindings={"w": "4", "l": "0.18", "nf": "4"},
            ),
            "Xmn2": Instance(
                name="Xmn2",
                module_name="SERDES_NFET_WRAP",
                pin_bindings={"D": "VDD", "G": "OUT", "S": "n_mid", "B": "VSS"},
                param_bindings={"w": "8", "l": "0.18", "nf": "8"},
            ),
        },
    )
    design = Design(root=top, modules={top.name: top, child.name: child})
    out_dir = tmp_path / "xschem"
    XschemBackend().materialize(design, out_dir, geometry_plan=make_design_geometry_plans(design))
    res = verify_xschem_extraction(design, out_dir / "SERDES_PARAM_TOP.sch", tmp_path / "svs", allow_port_rename=True)
    assert res.equivalent, res


def test_xschem_tall_stacked_subcircuit_instances_do_not_overlap(tmp_path: Path) -> None:
    """Regression for sky130_serdes_pi_v4_5g: tall multi-pin subcircuit instances must not overlap vertically."""
    wide_ports = [f"P{i}" for i in range(16)] + ["VDD", "VSS"]
    child = Module(
        name="WIDE_MIXER",
        kind="module",
        ports={p: Port(name=p, direction="inout") for p in wide_ports},
        devices={
            f"R{i}": Device(ref=f"R{i}", kind="res", variant="std", pins={"P": f"P{i}", "N": "VSS"}, value="1k")
            for i in range(16)
        } | {"Rsup": Device(ref="Rsup", kind="res", variant="std", pins={"P": "VDD", "N": "VSS"}, value="10k")},
        instances={},
    )
    small = Module(
        name="TINY_INV",
        kind="module",
        ports={p: Port(name=p, direction="inout") for p in ("A", "Y", "VDD", "VSS")},
        devices={"R1": Device(ref="R1", kind="res", variant="std", pins={"P": "A", "N": "Y"}, value="1k")},
        instances={},
    )
    top_ports = ["IN", "OUT", "VDD", "VSS"] + [f"S{i}" for i in range(16)]
    top = Module(
        name="STACKED_TOP",
        kind="module",
        ports={p: Port(name=p, direction="inout") for p in top_ports},
        devices={},
        instances={
            "Xsmall": Instance(name="Xsmall", module_name="TINY_INV", pin_bindings={"A": "IN", "Y": "OUT", "VDD": "VDD", "VSS": "VSS"}),
            "Xwide": Instance(
                name="Xwide",
                module_name="WIDE_MIXER",
                pin_bindings={f"P{i}": f"S{i}" for i in range(16)} | {"VDD": "VDD", "VSS": "VSS"},
            ),
        },
    )
    design = Design(root=top, modules={top.name: top, child.name: child, small.name: small})
    out_dir = tmp_path / "xschem"
    XschemBackend().materialize(design, out_dir, geometry_plan=make_design_geometry_plans(design))
    res = verify_xschem_extraction(design, out_dir / "STACKED_TOP.sch", tmp_path / "svs", allow_port_rename=True)
    assert res.equivalent, res


def test_xschem_native_348rc_compatibility_features(tmp_path: Path) -> None:
    """Verify XSCHEM_SHAREDIR xschemrc, place=end libs, brace escaping, 3-pin SKY130 res, and tc1/pulse."""
    sub = Module(
        name="PARAM_SUB",
        kind="module",
        params={"r_val": "1k"},
        ports={"P": Port("P", "inout"), "N": Port("N", "inout")},
        devices={
            "Rsub": Device("Rsub", "res", "", {"P": "P", "N": "N"}, value="{r_val}", params={"tc1": "0.0032"}),
        },
    )
    top = Module(
        name="NATIVE_COMPAT_TOP",
        kind="module",
        params={"cb_mim": "40f"},
        ports={"IN": Port("IN", "in"), "OUT": Port("OUT", "out"), "VSS": Port("VSS", "inout")},
        devices={
            "Rpoly": Device(
                "Rpoly", "res", "", {"P": "IN", "N": "OUT", "SUB": "VSS"},
                params={"md": "sky130_fd_pr__res_high_po_0p69", "l": "7.34"},
            ),
            "Cext": Device("Cext", "cap", "", {"P": "OUT", "N": "VSS"}, value="{cb_mim}"),
            "Vpls": Device(
                "Vpls", "vsrc", "pulse", {"P": "IN", "N": "VSS"},
                params={"v0": "0", "v1": "1.8", "td": "1n", "tr": "100p", "tf": "100p", "pw": "5n", "per": "10n"},
            ),
        },
        instances={
            "X1": Instance("X1", "PARAM_SUB", {"P": "IN", "N": "OUT"}, param_bindings={"r_val": "{cb_mim}"}),
        },
    )
    d = Design(root=top, modules={"NATIVE_COMPAT_TOP": top, "PARAM_SUB": sub})
    out = tmp_path / "proj"
    XschemBackend().materialize(d, out, geometry_plan=make_design_geometry_plans(d, pdk="sky130"), pdk="sky130")

    rc_text = (out / "xschemrc").read_text(encoding="utf-8")
    assert "${XSCHEM_SHAREDIR}/xschem_library/devices" in rc_text
    assert "${XSCHEM_SHAREDIR}/xschem_library" in rc_text

    sym_text = (out / "PARAM_SUB.sym").read_text(encoding="utf-8")
    assert "r_val=@r_val" in sym_text and "r_val=1k" in sym_text

    sub_sch = (out / "PARAM_SUB.sch").read_text(encoding="utf-8")
    assert r'value="\{r_val\}"' in sub_sch
    assert "tc1=@tc1" in sub_sch

    top_sch = (out / "NATIVE_COMPAT_TOP.sch").read_text(encoding="utf-8")
    assert "only_toplevel=true place=end" in top_sch
    assert 'value="pulse(0 1.8 1n 100p 100p 5n 10n)"' in top_sch
    assert "model=res_high_po_0p69" in top_sch
    assert "C {devices/lab_pin.sym} 180 280 0 0 {name=l_Rpoly_SUB lab=VSS}" in top_sch or "lab=VSS" in top_sch

    assert verify_xschem_extraction(d, out / "NATIVE_COMPAT_TOP.sch", tmp_path / "svs", allow_port_rename=True).equivalent
