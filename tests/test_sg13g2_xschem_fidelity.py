"""Unit tests for SG13G2 pure-fidelity Xschem export/import round-trip fixes."""
from __future__ import annotations

import sys
from pathlib import Path

from _xschem_test_geom import make_module_geometry_plan
from cktir.model import Design, Device, Module, Port

from cktir_eda import XschemBackend, verify_xschem_extraction
from cktir_eda.xschem_pdk import (
    _SG13G2_RFCMIM_OFFSETS,
    _SG13G2_SVARICAP_OFFSETS,
    resolve_xschem_device_symbol,
)


def test_sg13g2_svaricap_and_rfcmim_export_import_pin_symmetry() -> None:
    """Export pin offsets for sg13_hv_svaricap and sg13_rfcmim match import side."""
    svar = resolve_xschem_device_symbol(
        Device(
            "C1",
            "cap",
            "sg13_hv_svaricap",
            {"P": "VP", "N": "VN", "CTRL": "VC"},
            params={"md": "sg13_hv_svaricap", "w": "2u", "l": "0.5u"},
        ),
        pdk="ihp_sg13g2",
    )
    assert svar.sym_path == "sg13g2_pr/sg13_hv_svaricap.sym"
    assert svar.pin_offsets == _SG13G2_SVARICAP_OFFSETS

    rfcmim = resolve_xschem_device_symbol(
        Device(
            "C2",
            "cap",
            "sg13_rfcmim",
            {"P": "A", "N": "B", "SUB": "VSS"},
            params={"md": "sg13_rfcmim", "w": "10u", "l": "10u"},
        ),
        pdk="ihp_sg13g2",
    )
    assert rfcmim.sym_path == "sg13g2_pr/sg13_rfcmim.sym"
    assert rfcmim.pin_offsets == _SG13G2_RFCMIM_OFFSETS


def test_sg13g2_dollar_sub_and_extra_params_roundtrip(tmp_path: Path) -> None:
    """$SUB, b, ng parameters and sg13_hv_svaricap survive Xschem materialize -> extract SVS."""
    mod = Module(
        name="SG13_PARAM_CELL",
        kind="module",
        ports={
            "IN": Port("IN", "in"),
            "OUT": Port("OUT", "out"),
            "CTRL": Port("CTRL", "in"),
            "VSS": Port("VSS", "inout"),
        },
        devices={
            "R1": Device(
                "R1",
                "res",
                "rhigh",
                {"P": "IN", "N": "OUT"},
                params={"md": "rhigh", "w": "0.5u", "l": "5u", "b": "0", "m": "1", "$SUB": "VSS"},
            ),
            "C1": Device(
                "C1",
                "cap",
                "sg13_hv_svaricap",
                {"P": "OUT", "N": "VSS", "CTRL": "CTRL"},
                params={"md": "sg13_hv_svaricap", "w": "2u", "l": "0.5u", "ng": "2"},
            ),
        },
    )
    design = Design(root=mod, modules={"SG13_PARAM_CELL": mod})
    plan = make_module_geometry_plan(mod, pdk="ihp_sg13g2")
    out_dir = tmp_path / "xschem"
    XschemBackend().materialize(design, out_dir, geometry_plan={"SG13_PARAM_CELL": plan})
    sch = out_dir / "SG13_PARAM_CELL.sch"
    assert "$SUB=VSS" in sch.read_text(encoding="utf-8")

    res = verify_xschem_extraction(design, sch, tmp_path / "svs", require_native=False, allow_port_rename=True)
    assert res.equivalent, res.summary


def test_sg13g2_pages_compare_tab_renders_dual_engine_and_zip() -> None:
    """_pages_compare_tab emits analog-canvas, Exported Xschem, SVS badge, and ZIP controls."""
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from _pages_compare_tab import render_sg13g2_script, render_sg13g2_tab_panel

    sample = [
        {
            "task_id": "sg13g2_charge_pump",
            "module": "CHARGE_PUMP",
            "device_count": 16,
            "instance_count": 0,
            "net_count": 15,
            "port_count": 7,
            "bundle_zip": "bundles/sg13g2_charge_pump.zip",
            "xschem_svg": "assets/sg13g2_xschem/sg13g2_charge_pump.svg",
            "analog_canvas_svg": "assets/sg13g2_analog_canvas/sg13g2_charge_pump.svg",
            "svs_equivalent": True,
            "svs_summary": "1-WL SVS PASS",
        }
    ]
    panel_html = render_sg13g2_tab_panel(sample)
    script_js = render_sg13g2_script(sample)
    assert "analog-canvas" in panel_html
    assert "Exported Xschem" in panel_html
    assert "sg-fm-ac" in script_js
    assert "sg-fm-xschem" in script_js
    assert "Download Xschem (.zip)" in script_js
    assert "1-WL SVS PASS" in script_js
