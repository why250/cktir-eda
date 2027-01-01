"""Unit tests for SG13G2 pure-fidelity Xschem export/import round-trip fixes."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from _xschem_test_geom import make_module_geometry_plan
from cktir.model import Design, Device, Instance, Module, Port

from cktir_eda import XschemBackend, verify_xschem_extraction
from cktir_eda.xschem_libcells import ihp_stdcell_pin_offsets
from cktir_eda.xschem_pdk import (
    _SG13G2_RFCMIM_OFFSETS,
    format_ihp_tcleval_geom,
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
    assert svar.pin_offsets == {"P": (-40.0, 0.0), "N": (40.0, 0.0), "CTRL": (0.0, -30.0)}
    assert "body=VSS" in svar.attrs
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
    assert "model=cap_rfcmim" in rfcmim.attrs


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
    spec = resolve_xschem_device_symbol(
        Device("RR3", "res", "", {"P": "GND", "N": "SUB!"}, params={"md": "ptap1", "A": "4.6752e-11", "P": "0.00031168"}),
        pdk="ihp_sg13g2",
    )
    assert spec.sym_path == "sg13g2_pr/ptap1.sym"
    w_attr = next(a.split("=", 1)[1] for a in spec.attrs if a.startswith("w="))
    l_attr = next(a.split("=", 1)[1] for a in spec.attrs if a.startswith("l="))
    assert "u" not in w_attr and "u" not in l_attr
    assert abs(float(w_attr) * float(l_attr) - 4.6752e-11) / 4.6752e-11 < 1e-8
    assert not any(a.startswith("A=") or a.startswith("P=") for a in spec.attrs)
    mim = resolve_xschem_device_symbol(
        Device("CC1", "cap", "", {"P": "A", "N": "B"}, params={"md": "cap_cmim", "w": "18.2u", "l": "18.2u"}),
        pdk="ihp_sg13g2",
    )
    assert "w=1.82e-05" in mim.attrs or "w=1.82e-5" in mim.attrs
    assert format_ihp_tcleval_geom("18.2u") in {"1.82e-05", "1.82e-5"}
    compact_w = format_ihp_tcleval_geom("172.49947735u")
    assert "u" not in compact_w
    assert len(compact_w) <= 16
    assert abs(float(compact_w) - 1.7249947735e-4) / 1.7249947735e-4 < 1e-8


def test_sg13g2_mos_body_bbox_covers_symbol_graphic_only() -> None:
    from cktir_eda.xschem_fidelity import XschemSymbolProfile

    mod = Module(
        name="MOS_BBOX",
        ports={"D": Port("D", "inout"), "G": Port("G", "in"), "S": Port("S", "inout"), "B": Port("B", "inout")},
        devices={
            "MM1": Device(
                "MM1",
                "nmos",
                "",
                {"D": "D", "G": "G", "S": "S", "B": "B"},
                params={"md": "sg13_lv_nmos", "w": "7.14u", "l": "5u", "ng": "4", "m": "1"},
            ),
        },
    )
    native = XschemSymbolProfile(mod, pdk="ihp_sg13g2").resolve_device_symbol("MM1", mod.devices["MM1"])
    assert native.body_bbox[0] <= -15.0 and native.body_bbox[2] <= 20.0
    assert native.body_bbox[2] < 40.0
    assert native.clearance_bbox is not None and native.clearance_bbox[2] > native.body_bbox[2]
    assert native.pin_offsets["B"] == (20.0, 0.0)


def test_sg13g2_fallback_lab_pin_extends_off_svaricap_ctrl() -> None:
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch

    mod = Module(
        name="VAR_CTRL",
        ports={"VP": Port("VP", "inout"), "VN": Port("VN", "inout"), "VCTRL": Port("VCTRL", "in"), "VSS": Port("VSS", "inout")},
        devices={
            "CC1": Device(
                "CC1",
                "cap",
                "sg13_hv_svaricap",
                {"P": "VP", "N": "VN", "CTRL": "VCTRL", "SUB": "VSS"},
                params={"md": "sg13_hv_svaricap", "w": "2u", "l": "0.5u"},
            ),
        },
    )
    plan = ModuleGeometryPlan(
        module_name="VAR_CTRL",
        grid_step=10.0,
        placements={
            "CC1": PlacedSymbolPlan(
                ref="CC1",
                x=200.0,
                y=140.0,
                orient="R0",
                pins=(("P", (160.0, 140.0)), ("N", (240.0, 140.0))),
            ),
        },
        wires={"VP": ((160.0, 140.0, 120.0, 140.0),), "VN": ((240.0, 140.0, 280.0, 140.0),)},
    )
    sch, sheet = render_xschem_fidelity_sch(mod, plan, pdk="ihp_sg13g2")
    ctrl = next(st for st in sheet.port_stubs if st.net == "VCTRL")
    assert ctrl.tip != ctrl.anchor
    assert "lab=VCTRL" in sch
    assert "C {devices/iopin.sym}" in sch or "C {devices/ipin.sym}" in sch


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


def test_native_rppd_third_pin_matches_golden_dollar_sub(tmp_path: Path) -> None:
    """Raw native `XRR2 OUT IN SUB! rppd` must SVS-match Magic `$SUB=SUB!` after pin recovery."""
    from cktir.import_spice import import_spice_file
    from cktir.parser import load_design
    from cktir.svs import check_svs

    from cktir_eda.xschem_extract import _norm_design_for_xschem_svs

    golden = tmp_path / "golden.spice"
    native = tmp_path / "native.spice"
    golden.write_text(
        ".subckt LOOP_FILTER OUT IN GND SUB!\n"
        "RR2 OUT IN -14840.7 $SUB=SUB! $[rppd] w=2e-6 l=407.2e-6 b=0 m=1\n"
        ".ends\n",
        encoding="utf-8",
    )
    native.write_text(
        ".subckt LOOP_FILTER GND OUT IN SUB!\n"
        "XRR2 OUT IN SUB! rppd w=2u l=407.2u m=1 b=0 mm_ok=1\n"
        ".ends\n",
        encoding="utf-8",
    )
    raw = load_design(next(f for f in import_spice_file(golden, tmp_path / "raw") if f.name.lower() == "loop_filter.ckt.json"))
    ext = load_design(next(f for f in import_spice_file(native, tmp_path / "ext") if f.stem.lower().startswith("loop_filter")))
    res = check_svs(
        _norm_design_for_xschem_svs(raw, native_lvs=True),
        _norm_design_for_xschem_svs(ext, native_lvs=True),
        allow_port_rename=True,
    )
    assert res.equivalent, res.summary


def test_ihp_stdcell_pin_map_omits_supply_attributes() -> None:
    nand = ihp_stdcell_pin_offsets("sg13g2_nand2_2")
    flop = ihp_stdcell_pin_offsets("sg13g2_dfrbp_2")
    assert nand["A"] == (-60.0, -20.0)
    assert nand["Y"] == (60.0, 0.0)
    assert "VDD" not in nand and "VSS" not in nand
    assert flop["CLK"] == (-90.0, -20.0)
    assert flop["Q_N"] == (90.0, 0.0)


def test_phase_freq_det_binds_pdk_stdcells_without_child_lockfiles(tmp_path: Path) -> None:
    nand = Module(
        name="sg13g2_nand2_2",
        ports={
            "Y": Port("Y", "out"), "A": Port("A", "in"), "B": Port("B", "in"),
            "VDD": Port("VDD", "inout"), "VSS": Port("VSS", "inout"),
        },
        devices={
            "MN0": Device("MN0", "nmos", "sg13_lv_nmos", {"D": "Y", "G": "A", "S": "VSS", "B": "VSS"}, params={"md": "sg13_lv_nmos", "w": "1u", "l": "0.13u"}),
        },
    )
    top = Module(
        name="PHASE_FREQ_DET",
        ports={"A": Port("A", "in"), "B": Port("B", "in"), "Y": Port("Y", "out"), "VDD": Port("VDD", "inout"), "GND": Port("GND", "inout")},
        instances={"x3": Instance("x3", "sg13g2_nand2_2", {"Y": "Y", "A": "A", "B": "B", "VDD": "VDD", "VSS": "GND"})},
    )
    design = Design(root=top, modules={"PHASE_FREQ_DET": top, "sg13g2_nand2_2": nand})
    written = XschemBackend().materialize(
        design,
        tmp_path,
        geometry_plan={"PHASE_FREQ_DET": make_module_geometry_plan(top, pdk="ihp_sg13g2", sub_modules=design.modules)},
        pdk="ihp_sg13g2",
        inline_single_device_wrappers=False,
    )
    names = {p.name for p in written}
    sch = (tmp_path / "PHASE_FREQ_DET.sch").read_text(encoding="utf-8")
    rc = (tmp_path / "xschemrc").read_text(encoding="utf-8")
    assert "sg13g2_nand2_2.sch" not in names
    assert "sg13g2_nand2_2.sym" not in names
    assert "C {sg13g2_nand2_2.sym}" in sch
    assert "VDD=VDD" in sch and "VSS=GND" in sch and "prefix=sg13g2_" in sch
    assert "libs.ref/sg13g2_stdcell/sym/xschem" in rc
    assert "libs.ref/sg13g2_stdcell/sch/xschem" in rc


def test_empty_inductor_leaf_emits_symbol_without_geometry_plan(tmp_path: Path) -> None:
    inductor = Module(
        name="4nH_INDUCTOR",
        ports={"1": Port("1", "inout"), "2": Port("2", "inout")},
    )
    top = Module(
        name="LC_VCO",
        ports={"OUTn": Port("OUTn", "inout"), "OUTp": Port("OUTp", "inout")},
        devices={
            "MM1": Device("MM1", "nmos", "sg13_lv_nmos", {"D": "OUTn", "G": "OUTp", "S": "OUTn", "B": "OUTn"}, params={"md": "sg13_lv_nmos", "w": "2u", "l": "0.13u"}),
        },
        instances={"x1": Instance("x1", "4nH_INDUCTOR", {"1": "OUTn", "2": "OUTp"})},
    )
    design = Design(root=top, modules={"LC_VCO": top, "4nH_INDUCTOR": inductor})
    written = XschemBackend().materialize(
        design,
        tmp_path,
        geometry_plan={"LC_VCO": make_module_geometry_plan(top, pdk="ihp_sg13g2", sub_modules=design.modules)},
        pdk="ihp_sg13g2",
        inline_single_device_wrappers=False,
    )
    names = {p.name for p in written}
    sch = (tmp_path / "LC_VCO.sch").read_text(encoding="utf-8")
    sym = (tmp_path / "4nH_INDUCTOR.sym").read_text(encoding="utf-8")
    assert "4nH_INDUCTOR.sym" in names
    assert "4nH_INDUCTOR.sch" not in names
    assert "C {4nH_INDUCTOR.sym}" in sch
    assert "{name=1 " in sym and "{name=2 " in sym
    from cktir_eda.xschem_sym import parse_xschem_sym_pins
    pins = parse_xschem_sym_pins(tmp_path / "4nH_INDUCTOR.sym")
    inst = next(line for line in sch.splitlines() if "4nH_INDUCTOR.sym" in line)
    _c, _sym, ox, oy, *_rest = inst.split()
    for pname, (dx, dy) in pins.items():
        px, py = int(round(float(ox) + dx)), int(round(float(oy) + dy))
        assert any(
            line.startswith("N ") and f"{px} {py}" in line
            for line in sch.splitlines()
        ), f"inductor pin {pname} at {(px, py)} is not on a wire"


def test_ihp_flow_lockfile_uses_compact_pin_pitch_scale() -> None:
    """Textbook 40-unit MOS pin spans must map to native 60-unit IHP pins at scale 2.0."""
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch
    from cktir_eda.xschem_scale import infer_xschem_fidelity_scale

    mod = Module(
        name="CP_SCALE",
        ports={"D": Port("D", "inout"), "G": Port("G", "in"), "S": Port("S", "inout"), "B": Port("B", "inout")},
        devices={
            "MM1": Device(
                "MM1",
                "nmos",
                "",
                {"D": "D", "G": "G", "S": "S", "B": "B"},
                params={"md": "sg13_lv_nmos", "w": "7.14u", "l": "5u", "ng": "4", "m": "1"},
            ),
        },
    )
    flow_plan = ModuleGeometryPlan(
        module_name="CP_SCALE",
        grid_step=10.0,
        placements={
            "MM1": PlacedSymbolPlan(
                ref="MM1",
                x=130.0,
                y=80.0,
                orient="R0",
                pins=(("D", (140.0, 60.0)), ("G", (110.0, 80.0)), ("S", (140.0, 100.0)), ("B", (150.0, 80.0))),
            ),
        },
        wires={"D": ((140.0, 60.0, 140.0, 40.0),), "S": ((140.0, 100.0, 140.0, 120.0),)},
    )
    assert infer_xschem_fidelity_scale(mod, flow_plan, pdk="ihp_sg13g2") == 2.0
    sch, sheet = render_xschem_fidelity_sch(mod, flow_plan, pdk="ihp_sg13g2")
    assert sheet.scale == 2.0
    assert "cktir_xschem_scale=2" in sch
    fixture = make_module_geometry_plan(mod, pdk="ihp_sg13g2")
    assert infer_xschem_fidelity_scale(mod, fixture, pdk="ihp_sg13g2") == 3.0
    sky_sch, sky_sheet = render_xschem_fidelity_sch(mod, flow_plan, pdk="sky130")
    assert sky_sheet.scale == 3.0
    assert "cktir_xschem_scale=3" in sky_sch


def test_rail_style_label_omits_vdd_gnd_symbols_and_clears_header() -> None:
    """Subcircuit VDD/VSS ports must stay native iopin/lab_pin labels under rail_style='label'."""
    from cktir_eda._eda_routing import UpstreamMarker
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch

    top = Module(
        name="TOP_LABEL",
        ports={"A": Port("A", "in"), "Y": Port("Y", "out"), "VDD": Port("VDD", "inout"), "VSS": Port("VSS", "inout")},
        instances={
            "x1": Instance("x1", "BUF_LEAF", {"A": "A", "Y": "mid", "VDD": "VDD", "VSS": "VSS"}),
            "x2": Instance("x2", "BUF_LEAF", {"A": "mid", "Y": "Y", "VDD": "VDD", "VSS": "VSS"}),
        },
    )
    sub_pins = {"BUF_LEAF": {"A": (-60.0, 0.0), "Y": (60.0, 0.0), "VDD": (0.0, -60.0), "VSS": (0.0, 60.0)}}
    plan = ModuleGeometryPlan(
        module_name="TOP_LABEL",
        grid_step=10.0,
        placements={
            "x1": PlacedSymbolPlan("x1", 100.0, 100.0, "R0", is_instance=True, module_name="BUF_LEAF", pins=(("A", (70.0, 100.0)), ("Y", (130.0, 100.0)), ("VDD", (100.0, 70.0)), ("VSS", (100.0, 130.0)))),
            "x2": PlacedSymbolPlan("x2", 240.0, 100.0, "R0", is_instance=True, module_name="BUF_LEAF", pins=(("A", (210.0, 100.0)), ("Y", (270.0, 100.0)), ("VDD", (240.0, 70.0)), ("VSS", (240.0, 130.0)))),
        },
        wires={"mid": ((130.0, 100.0, 210.0, 100.0),)},
        markers=(
            UpstreamMarker("VDD", "power", (100.0, 70.0), (100.0, 50.0)),
            UpstreamMarker("VSS", "ground", (100.0, 130.0), (100.0, 150.0)),
            UpstreamMarker("VDD", "power", (240.0, 70.0), (240.0, 50.0)),
            UpstreamMarker("VSS", "ground", (240.0, 130.0), (240.0, 150.0)),
        ),
    )
    stubs: dict[str, str] = {}
    lib_cb = 'C {devices/code_shown.sym} 0 0 0 0 {name=CKTIR_LIBS only_toplevel=true value=".lib foo.lib tt"}'
    sch, _ = render_xschem_fidelity_sch(
        top,
        plan,
        pdk="ihp_sg13g2",
        sub_pin_offsets=sub_pins,
        code_blocks=[lib_cb],
        collected_stubs=stubs,
        scale=2.0,
        rail_style="label",
    )
    assert "cktir_vdd.sym" not in sch
    assert "cktir_gnd.sym" not in sch
    assert not stubs
    assert sch.count("C {devices/iopin.sym}") == 2
    assert sch.count("C {devices/lab_pin.sym}") == 2
    lib_line = next(ln for ln in sch.splitlines() if "name=CKTIR_LIBS" in ln)
    lib_y = int(lib_line.split()[3])
    # Under rail_style='label', CKTIR_LIBS gets extra vertical headroom above min_y (145 - 160 = -15)
    assert lib_y <= -15


def test_sg13g2_horizontal_mos_bulk_tie_avoids_rotated_text() -> None:
    """R90/R270 SG13G2 MOS bulk ties must exit past rotated parameter text under rail_style='label'."""
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch

    mod = Module(
        name="TG_ROT",
        ports={"v_a": Port("v_a", "inout"), "v_b": Port("v_b", "inout"), "g": Port("g", "in"), "VDD": Port("VDD", "inout")},
        devices={
            "XM2": Device(
                "XM2",
                "pmos",
                "",
                {"D": "v_a", "G": "g", "S": "v_b", "B": "VDD"},
                params={"md": "sg13_lv_pmos", "w": "18u", "l": "0.13u", "ng": "6", "m": "1"},
            ),
        },
    )
    plan = ModuleGeometryPlan(
        module_name="TG_ROT",
        grid_step=10.0,
        placements={
            "XM2": PlacedSymbolPlan(
                ref="XM2",
                x=160.0,
                y=110.0,
                orient="R90",
                pins=(("D", (145.0, 120.0)), ("S", (175.0, 120.0)), ("G", (160.0, 100.0)), ("B", (160.0, 120.0))),
            ),
        },
        wires={"v_a": ((145.0, 120.0, 100.0, 120.0),), "v_b": ((175.0, 120.0, 220.0, 120.0),)},
    )
    sch, _ = render_xschem_fidelity_sch(mod, plan, pdk="ihp_sg13g2", scale=2.0, rail_style="label")
    assert "cktir_vdd.sym" not in sch
    vdd_line = next(ln for ln in sch.splitlines() if "lab=VDD" in ln and ln.startswith("C {devices/"))
    vdd_y = int(vdd_line.split()[3])
    # Body center is at 220 (B at 240); label must exit strictly outward past rotated body/text (not 240)
    assert vdd_y != 240
    assert vdd_y >= 280


def test_step7_ipin_points_away_from_wire_and_drops_orphan_stdcell_markers() -> None:
    """Left-edge ipin.sym must extend left (rot=0,mir=0) and orphan stdcell supply markers must be dropped."""
    from cktir_eda._eda_routing import UpstreamMarker
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch

    mod = Module(
        name="PFD_VIS",
        ports={"FREF": Port("FREF", "in"), "UP": Port("UP", "out"), "VDD": Port("VDD", "inout"), "VSS": Port("VSS", "inout")},
        instances={"x1": Instance("x1", "sg13g2_dfrbp_2", {"CLK": "FREF", "D": "VDD", "RESET_B": "VDD", "Q": "UP", "Q_N": "nc", "VDD": "VDD", "VSS": "VSS"})},
    )
    sub_pins = {"sg13g2_dfrbp_2": ihp_stdcell_pin_offsets("sg13g2_dfrbp_2")}
    plan = ModuleGeometryPlan(
        module_name="PFD_VIS",
        grid_step=10.0,
        placements={
            "x1": PlacedSymbolPlan(
                "x1",
                160.0,
                120.0,
                "R0",
                is_instance=True,
                module_name="sg13g2_dfrbp_2",
                pins=(("CLK", (115.0, 110.0)), ("D", (115.0, 120.0)), ("RESET_B", (115.0, 130.0)), ("Q", (205.0, 110.0)), ("Q_N", (205.0, 120.0)), ("VDD", (160.0, 90.0)), ("VSS", (160.0, 150.0))),
            ),
        },
        wires={"FREF": ((40.0, 110.0, 115.0, 110.0),), "UP": ((205.0, 110.0, 260.0, 110.0),)},
        markers=(
            UpstreamMarker("VDD", "power", (115.0, 120.0), (105.0, 120.0)),  # real x1.D pin -> keep
            UpstreamMarker("VSS", "ground", (160.0, 150.0), (160.0, 160.0)),  # virtual attr VSS pin -> drop
        ),
    )
    sch, _ = render_xschem_fidelity_sch(mod, plan, pdk="ihp_sg13g2", sub_pin_offsets=sub_pins, scale=2.0)
    fref_line = next(ln for ln in sch.splitlines() if "lab=FREF" in ln and "ipin.sym" in ln)
    parts = fref_line.split()
    assert (parts[4], parts[5]) == ("0", "0"), fref_line
    assert "lab=VDD" in sch
    assert "C {cktir_gnd.sym}" not in sch


def test_sym_contract_supplies_missing_rppd_m_default(tmp_path: Path) -> None:
    """Pillar 1: rppd without explicit m must emit m=1 so lvs_format never leaks `/ @m`."""
    from cktir_eda.xschem_sym_contract import ensure_required_format_params, parse_xschem_sym_contract

    spec = resolve_xschem_device_symbol(
        Device("RR1", "res", "", {"P": "IN", "N": "OUT"}, params={"md": "rppd", "w": "2u", "l": "407.2u", "b": "0", "$SUB": "SUB!"}),
        pdk="ihp_sg13g2",
    )
    assert "m=1" in spec.attrs
    assert "b=0" in spec.attrs

    sym = tmp_path / "custom_res.sym"
    sym.write_text(
        "v {xschem version=3.4.5 file_version=1.2}\n"
        'K {type=res\nlvs_format="@name @pinlist @model foo=@foo bar=@bar"\ntemplate="name=R1 foo=7 bar=3"}\n'
        "L 4 0 -20 0 20 {}\n"
        "B 5 -2.5 -22.5 2.5 -17.5 {name=P dir=inout}\n"
        "B 5 -2.5 17.5 2.5 22.5 {name=N dir=inout}\n",
        encoding="utf-8",
    )
    contract = parse_xschem_sym_contract(sym, logical_name="custom_res.sym")
    assert contract.required_params == frozenset({"foo", "bar"})
    assert contract.ink_bbox == (0.0, -20.0, 0.0, 20.0)
    assert contract.pin_offsets == {"P": (0.0, -20.0), "N": (0.0, 20.0)}
    assert ensure_required_format_params(["name=R1", "foo=9"], "custom_res.sym", extra_defaults=contract.template_defaults) == [
        "name=R1",
        "foo=9",
        "bar=3",
    ]


def test_extract_subcircuit_symbol_geometry_recovers_from_design_ir() -> None:
    """Pillar 2: recover instance module_name and pin_sides even when lock_to_geometry_plan strips them."""
    from cktir_eda.icproj_geometry import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.xschem_sym_upstream import extract_subcircuit_symbol_geometry

    sub = Module(name="CP_BOX", ports={"IN": Port("IN", "in"), "OUT": Port("OUT", "out"), "VDD": Port("VDD", "inout"), "GND": Port("GND", "inout")})
    top = Module(name="TOP_BOX", ports={"IN": Port("IN", "in"), "OUT": Port("OUT", "out")}, instances={"x1": Instance("x1", "CP_BOX", {"IN": "IN", "OUT": "OUT", "VDD": "VDD", "GND": "GND"})})
    design = Design(root=top, modules={"TOP_BOX": top, "CP_BOX": sub})
    # Deliberately omit is_instance, module_name, and pin_sides (mirroring lock_to_geometry_plan output)
    plan = ModuleGeometryPlan(
        module_name="TOP_BOX",
        grid_step=10.0,
        placements={
            "x1": PlacedSymbolPlan(
                ref="x1",
                x=100.0,
                y=100.0,
                orient="R0",
                pins=(("IN", (60.0, 100.0)), ("OUT", (140.0, 100.0)), ("VDD", (100.0, 60.0)), ("GND", (100.0, 140.0))),
                keepout=(60.0, 60.0, 140.0, 140.0),
            ),
        },
    )
    up = extract_subcircuit_symbol_geometry({"TOP_BOX": plan}, design=design)
    assert "CP_BOX" in up
    assert up["CP_BOX"].pin_sides == {"IN": "left", "OUT": "right", "VDD": "top", "GND": "bottom"}




def test_custom_sg13g2_named_module_is_not_treated_as_stdcell() -> None:
    from cktir_eda.xschem_libcells import is_ihp_stdcell_name, library_bound_module_names

    assert is_ihp_stdcell_name("sg13g2_nand2_2") is True
    assert is_ihp_stdcell_name("sg13g2_bias_gen") is False
    bias = Module(
        name="sg13g2_bias_gen",
        ports={"VDD": Port("VDD", "inout"), "VSS": Port("VSS", "inout")},
        devices={"MM1": Device("MM1", "nmos", "", {"D": "VDD", "G": "VDD", "S": "VSS", "B": "VSS"})},
    )
    top = Module(
        name="TOP_BIAS",
        ports={"VDD": Port("VDD", "inout"), "VSS": Port("VSS", "inout")},
        instances={"x1": Instance("x1", "sg13g2_bias_gen", {"VDD": "VDD", "VSS": "VSS"})},
    )
    design = Design(root=top, modules={"TOP_BIAS": top, "sg13g2_bias_gen": bias})
    assert "sg13g2_bias_gen" not in library_bound_module_names(design, pdk="ihp_sg13g2")


def test_unknown_empty_leaf_is_not_silently_library_bound() -> None:
    from cktir_eda.xschem_libcells import library_bound_module_names

    empty = Module(name="FAILED_IMPORT_LEAF", ports={"A": Port("A", "inout")})
    top = Module(
        name="TOP_EMPTY",
        ports={"A": Port("A", "inout")},
        instances={"x1": Instance("x1", "FAILED_IMPORT_LEAF", {"A": "A"})},
    )
    design = Design(root=top, modules={"TOP_EMPTY": top, "FAILED_IMPORT_LEAF": empty})
    with pytest.warns(RuntimeWarning, match="FAILED_IMPORT_LEAF"):
        bound = library_bound_module_names(design, pdk="ihp_sg13g2")
    assert "FAILED_IMPORT_LEAF" not in bound


def test_stdcell_attrs_accept_lowercase_supply_bindings() -> None:
    from cktir_eda.xschem_libcells import stdcell_instance_attrs

    attrs = stdcell_instance_attrs("x3", {"A": "A", "Y": "Y", "vdd": "VDD", "vss": "GND"})
    assert "VDD=VDD" in attrs
    assert "VSS=GND" in attrs
    assert "prefix=sg13g2_" in attrs


def test_prepare_native_xschem_spice_joins_multiline_expr_eng_and_unbrackets_rppd() -> None:
    """Wrapped IHP expr_eng(...) lines join before stripping, and $[rppd] resolves to IHP profile."""
    from cktir_eda.pdk_profile import resolve_profile_for_device
    from cktir_eda.xschem_extract import prepare_native_xschem_spice

    raw = (
        "RRR15 net1 net2 expr_eng( ( 70.0e-6 / 500n\n"
        "+ + 260.0 * 38.65u / 500n ) / 1 ) $SUB=sub!\n"
        "+ $[rppd] w=500n l=38.65u b=0 m=1\n"
    )
    cleaned = prepare_native_xschem_spice(raw)
    assert "expr_eng(" not in cleaned
    assert "$[rppd]" in cleaned
    prof, _ = resolve_profile_for_device(
        Device("RR15", "res", "std", {"P": "net1", "N": "net2"}, params={"md": "$[rppd]", "w": "500n", "l": "38.65u"})
    )
    assert prof is not None and prof.name == "ihp_sg13g2"
