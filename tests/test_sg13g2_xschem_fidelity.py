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
    infer_pdk,
    resolve_xschem_device_symbol,
    tap_wl_from_area_perimeter,
)


def test_sg13g2_svaricap_and_rfcmim_export_import_pin_symmetry() -> None:
    """Export pin offsets for sg13_hv_svaricap and sg13_rfcmim match import side."""
    svar = resolve_xschem_device_symbol(
        Device(
            "C1",
            "cap",
            "sg13_hv_svaricap",
            {"P": "VP", "N": "VN", "CTRL": "VC", "SUB": "VSS"},
            params={"md": "sg13_hv_svaricap", "w": "2u", "l": "0.5u"},
        ),
        pdk="ihp_sg13g2",
    )
    assert svar.sym_path == "sg13g2_pr/sg13_svaricap.sym"
    assert svar.pin_offsets == _SG13G2_SVARICAP_OFFSETS
    assert svar.pin_offsets["P"] == (-40.0, 0.0)
    assert svar.pin_offsets["N"] == (40.0, 0.0)
    assert svar.pin_offsets["CTRL"] == (0.0, -30.0)
    assert "model=sg13_hv_svaricap" in svar.attrs
    assert any(a.startswith("w=") for a in svar.attrs)
    assert any(a.startswith("body=") for a in svar.attrs)

    rfcmim = resolve_xschem_device_symbol(
        Device(
            "C2",
            "cap",
            "rfcmim",
            {"P": "A", "N": "B", "SUB": "VSS"},
            params={"md": "rfcmim", "w": "10u", "l": "10u"},
        ),
        pdk="ihp_sg13g2",
    )
    assert rfcmim.sym_path == "sg13g2_pr/cap_rfcmim.sym"
    assert rfcmim.pin_offsets == _SG13G2_RFCMIM_OFFSETS
    assert "model=rfcmim" in rfcmim.attrs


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


def test_sg13g2_passive_models_map_to_real_pdk_symbols() -> None:
    """Bare IHP models resolve to the installed sg13g2_pr/*.sym files, not generic R/C."""
    cases = (
        ("res", "rppd", {"P": "IN", "N": "OUT"}, {"md": "rppd", "w": "2u", "l": "10u", "$SUB": "SUB!"}, "sg13g2_pr/rppd.sym"),
        ("cap", "cap_cmim", {"P": "A", "N": "B"}, {"md": "cap_cmim", "w": "7u", "l": "7u", "m": "2"}, "sg13g2_pr/cap_cmim.sym"),
        ("res", "ptap1", {"P": "GND", "N": "SUB!"}, {"md": "ptap1", "A": "4.6752e-11", "P": "0.00031168"}, "sg13g2_pr/ptap1.sym"),
        ("diode", "dantenna", {"A": "VSS", "K": "IN"}, {"md": "dantenna", "w": "780n", "l": "780n"}, "sg13g2_pr/dantenna.sym"),
    )
    for kind, _md, pins, params, expected in cases:
        spec = resolve_xschem_device_symbol(Device("X1", kind, "", pins, params=params), pdk="ihp_sg13g2")
        assert spec.sym_path == expected
        assert spec.sym_path not in {"devices/res.sym", "devices/capa.sym", "devices/diode.sym"}


def test_sg13g2_rppd_md_recovered_from_dollar_sub() -> None:
    spec = resolve_xschem_device_symbol(
        Device("RR2", "res", "", {"P": "OUT", "N": "IN"}, value="-14.84k", params={"w": "2u", "l": "407.2u", "$SUB": "SUB!", "b": "0"}),
        pdk="ihp_sg13g2",
    )
    assert spec.sym_path == "sg13g2_pr/rppd.sym"
    assert "model=rppd" in spec.attrs
    assert "body=SUB!" in spec.attrs
    assert not any(a.startswith("value=") for a in spec.attrs)


def test_sg13g2_lv_nmos_emits_lowercase_ihp_geometry() -> None:
    spec = resolve_xschem_device_symbol(
        Device(
            "MM1",
            "nmos",
            "",
            {"D": "D", "G": "G", "S": "S", "B": "B"},
            params={"md": "sg13_lv_nmos", "w": "7.14u", "l": "5u", "ng": "4", "m": "1"},
        ),
        pdk="ihp_sg13g2",
    )
    assert spec.sym_path == "sg13g2_pr/sg13_lv_nmos.sym"
    assert "w=7.14u" in spec.attrs
    assert "l=5u" in spec.attrs
    assert "ng=4" in spec.attrs
    assert "m=1" in spec.attrs
    assert not any(a.startswith("W=") or a.startswith("L=") or a.startswith("mult=") for a in spec.attrs)


def test_sg13g2_loop_filter_infers_ihp_without_mos() -> None:
    mod = Module(
        name="LOOP_FILTER",
        ports={"OUT": Port("OUT", "out"), "IN": Port("IN", "in"), "GND": Port("GND", "inout"), "SUB!": Port("SUB!", "inout")},
        devices={
            "CC1": Device("CC1", "cap", "", {"P": "net1", "N": "GND"}, params={"md": "cap_cmim", "w": "48.34u", "l": "48.34u"}),
            "RR3": Device("RR3", "res", "", {"P": "GND", "N": "SUB!"}, params={"md": "ptap1", "A": "4.6752e-11", "P": "0.00031168"}),
        },
    )
    assert infer_pdk(Design(root=mod, modules={"LOOP_FILTER": mod})) == "ihp_sg13g2"


def test_tap_wl_from_area_perimeter_recovers_positive_geometry() -> None:
    recovered = tap_wl_from_area_perimeter("4.6752e-11", "0.00031168")
    assert recovered is not None
    width, length = recovered
    assert width.endswith("u") and length.endswith("u")


def test_stale_lockfile_net_on_device_pin_is_relabelled_to_ir_net(tmp_path: Path) -> None:
    """A lockfile wire labelled net2 that lands on CC2.P must follow the IR net OUT."""
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch

    mod = Module(
        name="LF_NET",
        ports={"OUT": Port("OUT", "out"), "GND": Port("GND", "inout")},
        devices={"CC2": Device("CC2", "cap", "", {"P": "OUT", "N": "GND"}, params={"md": "cap_cmim", "w": "18.63u", "l": "18.63u"})},
    )
    plan = ModuleGeometryPlan(
        module_name="LF_NET",
        grid_step=10.0,
        placements={
            "CC2": PlacedSymbolPlan(
                ref="CC2",
                x=320.0,
                y=140.0,
                orient="R0",
                pins=(("P", (320.0, 120.0)), ("N", (320.0, 160.0))),
            ),
        },
        wires={"net2": ((320.0, 120.0, 320.0, 80.0),), "GND": ((320.0, 160.0, 320.0, 230.0),)},
    )
    sch, _sheet = render_xschem_fidelity_sch(mod, plan, pdk="ihp_sg13g2")
    assert "sg13g2_pr/cap_cmim.sym" in sch
    assert "lab=OUT" in sch
    design = Design(root=mod, modules={"LF_NET": mod})
    out_dir = tmp_path / "xschem"
    XschemBackend().materialize(design, out_dir, geometry_plan={"LF_NET": plan}, pdk="ihp_sg13g2")
    res = verify_xschem_extraction(design, out_dir / "LF_NET.sch", tmp_path / "svs", require_native=False, allow_port_rename=True)
    assert res.equivalent, res.summary


def test_renamed_lockfile_island_is_joined_to_existing_ir_net(tmp_path: Path) -> None:
    """A remapped net2 island on CC2.P must geometrically join the existing OUT island."""
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan

    mod = Module(
        name="LF_JOIN",
        ports={"OUT": Port("OUT", "out"), "GND": Port("GND", "inout")},
        devices={"CC2": Device("CC2", "cap", "", {"P": "OUT", "N": "GND"}, params={"md": "cap_cmim", "w": "18.63u", "l": "18.63u"})},
    )
    plan = ModuleGeometryPlan(
        module_name="LF_JOIN",
        grid_step=10.0,
        placements={
            "CC2": PlacedSymbolPlan(
                ref="CC2",
                x=320.0,
                y=140.0,
                orient="R0",
                pins=(("P", (320.0, 120.0)), ("N", (320.0, 160.0))),
            ),
            "OUT": PlacedSymbolPlan(ref="OUT", x=410.0, y=80.0, orient="R0", pins=(("P", (410.0, 80.0)),)),
        },
        wires={
            "net2": ((320.0, 120.0, 370.0, 120.0),),
            "OUT": ((410.0, 80.0, 450.0, 80.0),),
            "GND": ((320.0, 160.0, 320.0, 230.0),),
        },
    )
    design = Design(root=mod, modules={"LF_JOIN": mod})
    out_dir = tmp_path / "xschem"
    XschemBackend().materialize(design, out_dir, geometry_plan={"LF_JOIN": plan}, pdk="ihp_sg13g2")
    sch = (out_dir / "LF_JOIN.sch").read_text(encoding="utf-8")
    assert "lab=net2" not in sch
    res = verify_xschem_extraction(design, out_dir / "LF_JOIN.sch", tmp_path / "svs", require_native=False, allow_port_rename=True)
    assert res.equivalent, res.summary


def test_prepare_native_xschem_spice_recovers_rppd_body_as_dollar_sub() -> None:
    from cktir_eda.xschem_extract import prepare_native_xschem_spice

    raw = "**.subckt LOOP_FILTER GND OUT IN SUB!\nXRR2 OUT IN SUB! rppd w=2u l=407.2u m=1 b=0 mm_ok=1\nXCC1 OUTn OUTp sub! cap_rfcmim w=21.9u l=21.9u\n**.ends\n"
    fixed = prepare_native_xschem_spice(raw)
    assert ".subckt LOOP_FILTER" in fixed
    assert "XRR2 OUT IN rppd" in fixed
    assert "$SUB=SUB!" in fixed
    assert " rfcmim " in fixed
    assert "cap_rfcmim" not in fixed
    assert "**.subckt" not in fixed
