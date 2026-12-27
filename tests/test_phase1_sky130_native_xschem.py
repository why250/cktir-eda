"""Unit tests for Wave 1B native SKY130 Xschem micron scaling, @spiceprefix=X, and xschemrc."""
from __future__ import annotations

from pathlib import Path

import pytest
from cktir.model import Design, Device, Module, Port
from cktir.svs import check_svs

from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.xschem_extract import _extract_xschem_sch_design, verify_xschem_extraction
from cktir_eda.xschem_pdk import (
    format_sky130_micron_value,
    normalize_xschem_spiceprefix_ref,
    resolve_xschem_device_symbol,
)
from cktir_eda.xschem_project import render_code_blocks, write_xschemrc


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1u", "1"),
        ("1e-6", "1"),
        ("150n", "0.15"),
        ("0.5u", "0.5"),
        ("1000n", "1"),
        ("2.5", "2.5"),
        ("  2u  ", "2"),
        ("0", "0"),
        ("0u", "0"),
        ("{W_IN}", "{W_IN}"),
        ("W_PARAM", "W_PARAM"),
        ("-1u", "-1u"),
    ],
)
def test_format_sky130_micron_value_conversions(raw: str, expected: str) -> None:
    assert format_sky130_micron_value(raw) == expected


@pytest.mark.parametrize(
    ("ref", "sym_path", "expected"),
    [
        ("XM1", "sky130_fd_pr/nfet_01v8.sym", "M1"),
        ("xm2", "sky130_fd_pr/pfet_01v8.sym", "m2"),
        ("XR1", "sky130_fd_pr/res_high_po_0p35.sym", "R1"),
        ("XC1", "sky130_fd_pr/cap_mim_m3_1.sym", "C1"),
        ("M1", "sky130_fd_pr/nfet_01v8.sym", "M1"),
        ("X1", "sky130_fd_pr/nfet_01v8.sym", "X1"),
        ("XM1", "devices/nmos4.sym", "XM1"),
        ("XM1", "gf180mcu_fd_pr/nfet_03v3.sym", "XM1"),
    ],
)
def test_normalize_xschem_spiceprefix_ref(ref: str, sym_path: str, expected: str) -> None:
    assert normalize_xschem_spiceprefix_ref(ref, sym_path=sym_path) == expected


def test_resolve_xschem_device_symbol_sky130_micron_and_prefix() -> None:
    dev = Device(
        "XM1",
        "nmos",
        "svt",
        {"D": "vout", "G": "vin", "S": "vss", "B": "vss"},
        params={"md": "sky130_fd_pr__nfet_01v8", "w": "1u", "l": "150n"},
    )
    spec = resolve_xschem_device_symbol(dev, pdk="sky130")
    assert spec.sym_path == "sky130_fd_pr/nfet_01v8.sym"
    assert "name=M1" in spec.attrs
    assert "W=1" in spec.attrs
    assert "L=0.15" in spec.attrs

    dev_param = Device(
        "XM2",
        "nmos",
        "svt",
        {"D": "vout", "G": "vin", "S": "vss", "B": "vss"},
        params={"md": "sky130_fd_pr__nfet_01v8", "w": "{W_IN}", "l": "150n"},
    )
    spec_param = resolve_xschem_device_symbol(dev_param, pdk="sky130")
    assert any(a.startswith("W=") and "W_IN" in a for a in spec_param.attrs)
    assert "L=0.15" in spec_param.attrs

    gf_dev = Device(
        "XM3",
        "nmos",
        "svt",
        {"D": "vout", "G": "vin", "S": "vss", "B": "vss"},
        params={"md": "gf180mcu_fd_pr__nfet_03v3", "w": "1u", "l": "280n"},
    )
    gf_spec = resolve_xschem_device_symbol(gf_dev, pdk="gf180mcu")
    assert "name=XM3" in gf_spec.attrs
    assert "W=1u" in gf_spec.attrs


def test_write_xschemrc_isolates_container_library_path(tmp_path: Path) -> None:
    rc_path = write_xschemrc(tmp_path, pdk="sky130")
    rc = rc_path.read_text(encoding="utf-8")
    assert "set XSCHEM_LIBRARY_PATH {}" in rc
    assert "append XSCHEM_LIBRARY_PATH :." in rc
    assert "sky130A/libs.tech/xschem" in rc
    assert rc.index("append XSCHEM_LIBRARY_PATH :.") < rc.index("sky130A/libs.tech/xschem")
    assert "append XSCHEM_LIBRARY_PATH :$_ck_prev_lib_path" not in rc


def test_render_code_blocks_uses_tcl_env_pdk_root() -> None:
    mod = Module(name="top", ports={"vin": Port("vin", "in")})
    design = Design(root=mod, modules={"top": mod})
    blocks = render_code_blocks(design, pdk="sky130")
    assert len(blocks) == 1
    assert "$::env(PDK_ROOT)/sky130A/libs.tech/ngspice/sky130.lib.spice" in blocks[0]
    assert "only_toplevel=true place=end" in blocks[0]


def test_sky130_micron_roundtrip_svs_both_direct_and_verify(tmp_path: Path) -> None:
    mod = Module(
        name="sky_stage",
        ports={
            "vin": Port("vin", "in"),
            "vout": Port("vout", "out"),
            "vdd": Port("vdd", "in", category="power"),
            "vss": Port("vss", "in", category="ground"),
        },
        devices={
            "XM1": Device(
                "XM1",
                "nmos",
                "svt",
                {"D": "vout", "G": "vin", "S": "vss", "B": "vss"},
                params={"md": "sky130_fd_pr__nfet_01v8", "w": "2u", "l": "150n"},
            ),
            "XR1": Device(
                "XR1",
                "res",
                "",
                {"P": "vdd", "N": "vout"},
                params={"md": "sky130_fd_pr__res_high_po_0p35", "w": "0.35u", "l": "5u"},
            ),
            "XC1": Device(
                "XC1",
                "cap",
                "",
                {"P": "vout", "N": "vss"},
                params={"md": "sky130_fd_pr__cap_mim_m3_1", "w": "4u", "l": "4u"},
            ),
        },
    )
    design = Design(root=mod, modules={"sky_stage": mod})
    files = XschemBackend().materialize(design, tmp_path, pdk="sky130")
    sch = (tmp_path / "sky_stage.sch").read_text(encoding="utf-8")
    assert "name=M1" in sch and "name=XM1" not in sch
    assert "W=2" in sch and "L=0.15" in sch
    assert "name=R1" in sch and "L=5" in sch
    assert "name=C1" in sch and "W=4" in sch

    top_sch = tmp_path / "sky_stage.sch"
    extracted = _extract_xschem_sch_design(top_sch, "sky_stage")
    assert check_svs(design, extracted, allow_port_rename=True).equivalent
    assert verify_xschem_extraction(design, top_sch, tmp_path / "work").equivalent
    assert top_sch in files
