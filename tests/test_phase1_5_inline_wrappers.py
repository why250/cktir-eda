"""Unit tests for Phase 1.5 Slice 2: single-device wrapper subcircuit inlining."""
from __future__ import annotations

from pathlib import Path

from _xschem_test_geom import make_design_geometry_plans
from cktir.model import Design, Device, Instance, Module, Port
from cktir.svs import check_svs

from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.xschem_extract import _norm_design_for_xschem_svs, verify_xschem_extraction
from cktir_eda.xschem_inline import (
    inline_single_device_wrappers,
    is_single_device_wrapper,
    substitute_wrapper_param,
)


def _build_ctle_wrapper_design() -> Design:
    nfet_lvt = Module(
        name="serdes_nfet_lvt",
        ports={p: Port(p, "inout") for p in ("d", "g", "s", "b")},
        params={"w": "1", "l": "0.15", "nf": "1"},
        devices={
            "Xmos": Device(
                ref="Xmos",
                kind="nmos",
                variant="",
                pins={"D": "d", "G": "g", "S": "s", "B": "b"},
                params={
                    "md": "sky130_fd_pr__nfet_01v8_lvt",
                    "w": "{w}",
                    "l": "{l}",
                    "nf": "{nf}",
                    "ad": "{floor((nf+1)/2)*(w/nf)*0.29}",
                    "as": "{floor((nf+2)/2)*(w/nf)*0.29}",
                    "pd": "{2*floor((nf+1)/2)*(w/nf+0.29)}",
                    "ps": "{2*floor((nf+2)/2)*(w/nf+0.29)}",
                },
            )
        },
    )
    pfet = Module(
        name="serdes_pfet",
        ports={p: Port(p, "inout") for p in ("d", "g", "s", "b")},
        params={"w": "3", "l": "0.15", "nf": "1"},
        devices={
            "Xmos": Device(
                ref="Xmos",
                kind="pmos",
                variant="",
                pins={"D": "d", "G": "g", "S": "s", "B": "b"},
                params={
                    "md": "sky130_fd_pr__pfet_01v8",
                    "w": "{w}",
                    "l": "{l}",
                    "nf": "{nf}",
                    "ad": "{floor((nf+1)/2)*(w/nf)*0.29}",
                },
            )
        },
    )
    tgate = Module(
        name="ctle5g_tgate_s",
        ports={p: Port(p, "inout") for p in ("a", "b", "en", "en_b", "vdd", "vss")},
        params={"wn": "4.0", "wp": "8.0"},
        instances={
            "Xn": Instance("Xn", "serdes_nfet_lvt", {"d": "a", "g": "en", "s": "b", "b": "vss"}, {"w": "{wn}", "l": "0.18", "nf": "2"}),
            "Xp": Instance("Xp", "serdes_pfet", {"d": "a", "g": "en_b", "s": "b", "b": "vdd"}, {"w": "{wp}", "l": "0.18", "nf": "4"}),
        },
    )
    top = Module(
        name="mini_ctle",
        ports={p: Port(p, "inout") for p in ("inp", "inn", "outp", "outn", "vbias", "eq0", "eq0_b", "vdd", "vss")},
        params={"win": "19.2", "nfin": "8", "wsw": "8"},
        instances={
            "Xip": Instance("Xip", "serdes_nfet_lvt", {"d": "outn", "g": "inp", "s": "sp", "b": "vss"}, {"w": "{win}", "l": "0.15", "nf": "{nfin}"}),
            "Xin": Instance("Xin", "serdes_nfet_lvt", {"d": "outp", "g": "inn", "s": "sn", "b": "vss"}, {"w": "{win}", "l": "0.15", "nf": "{nfin}"}),
            "Xtie0": Instance("Xtie0", "serdes_nfet_lvt", {"d": "sp", "g": "eq0_b", "s": "sn", "b": "vss"}, {"w": "0.42", "l": "0.50", "nf": "1"}),
            "Xsw0": Instance("Xsw0", "ctle5g_tgate_s", {"a": "sp", "b": "sn", "en": "eq0", "en_b": "eq0_b", "vdd": "vdd", "vss": "vss"}, {"wn": "{wsw}", "wp": "{2*wsw}"}),
        },
    )
    return Design(
        root=top,
        modules={"mini_ctle": top, "ctle5g_tgate_s": tgate, "serdes_nfet_lvt": nfet_lvt, "serdes_pfet": pfet},
    )


def test_substitute_wrapper_param_braced_floor_expressions() -> None:
    expr = "{floor((nf+1)/2)*(w/nf)*0.29}"
    assert substitute_wrapper_param(expr, {"w": "{win}", "nf": "{nfin}"}) == "{floor((nfin+1)/2)*(win/nfin)*0.29}"
    assert substitute_wrapper_param(expr, {"w": "0.42", "nf": "1"}) == "{floor((1+1)/2)*(0.42/1)*0.29}"
    # Complex expression gets parenthesized to preserve operator precedence
    assert substitute_wrapper_param(expr, {"w": "{2*wsw}", "nf": "4"}) == "{floor((4+1)/2)*((2*wsw)/4)*0.29}"
    assert substitute_wrapper_param("{w}", {"w": "{win}"}) == "{win}"
    assert substitute_wrapper_param("{l}", {"l": "0.15"}) == "0.15"


def test_inline_single_device_wrappers_collapses_wrappers_and_preserves_svs() -> None:
    design = _build_ctle_wrapper_design()
    assert is_single_device_wrapper(design.modules["serdes_nfet_lvt"])
    assert is_single_device_wrapper(design.modules["serdes_pfet"])
    assert not is_single_device_wrapper(design.modules["ctle5g_tgate_s"])
    assert not is_single_device_wrapper(design.modules["mini_ctle"])

    inlined, renames = inline_single_device_wrappers(design)
    assert "serdes_nfet_lvt" not in inlined.modules
    assert "serdes_pfet" not in inlined.modules
    assert "ctle5g_tgate_s" in inlined.modules
    assert set(inlined.root.instances) == {"Xsw0"}
    assert set(inlined.root.devices) == {"Mip", "Min", "Mtie0"}
    assert renames["mini_ctle"] == {"Xip": "Mip", "Xin": "Min", "Xtie0": "Mtie0"}
    assert inlined.root.devices["Mip"].params["w"] == "{win}"
    assert inlined.root.devices["Mip"].params["ad"] == "{floor((nfin+1)/2)*(win/nfin)*0.29}"
    assert inlined.root.devices["Mtie0"].params["ad"] == "{floor((1+1)/2)*(0.42/1)*0.29}"

    svs = check_svs(_norm_design_for_xschem_svs(design), _norm_design_for_xschem_svs(inlined), allow_port_rename=True)
    assert svs.equivalent, svs.summary


def test_xschem_backend_materialize_inlines_wrappers_by_default(tmp_path: Path) -> None:
    design = _build_ctle_wrapper_design()
    out_dir = tmp_path / "xschem_inlined"
    inlined_design, renames = inline_single_device_wrappers(design)
    gp = make_design_geometry_plans(inlined_design, pdk="sky130")
    # Map inlined device keys back to pre-inline wrapper refs so materialize() exercises remap_inlined_geometry_plans
    inv_map = {new_ref: old_ref for old_ref, new_ref in renames.get(design.root.name, {}).items()}
    from dataclasses import replace as _dc_replace
    root_gp = gp[design.root.name]
    gp[design.root.name] = _dc_replace(
        root_gp,
        placements={inv_map.get(k, k): _dc_replace(v, ref=inv_map.get(k, k)) for k, v in root_gp.placements.items()},
    )
    XschemBackend().materialize(design, out_dir, geometry_plan=gp, pdk="sky130")

    assert not (out_dir / "serdes_nfet_lvt.sym").exists()
    assert not (out_dir / "serdes_nfet_lvt.sch").exists()
    assert not (out_dir / "serdes_pfet.sym").exists()
    assert (out_dir / "ctle5g_tgate_s.sym").exists()

    sch_txt = (out_dir / "mini_ctle.sch").read_text(encoding="utf-8")
    assert "sky130_fd_pr/nfet_01v8_lvt.sym" in sch_txt
    assert "serdes_nfet_lvt.sym" not in sch_txt
    assert "name=Mip" in sch_txt
    assert "name=XX" not in sch_txt
    # Braced floor expression is hoisted into CKTIR_MOD_PARAMS and referenced cleanly on symbol
    assert "name=CKTIR_MOD_PARAMS" in sch_txt
    assert "floor((nfin+1)/2)*(win/nfin)*0.29" in sch_txt

    # Roundtrip extraction SVS against original un-inlined design must stay EQUIVALENT
    ext = verify_xschem_extraction(design, out_dir / "mini_ctle.sch", tmp_path / "svs", allow_port_rename=True)
    assert ext.equivalent, ext


def test_materialize_loads_geometry_source_before_inlining_wrappers(tmp_path: Path) -> None:
    import json

    design = _build_ctle_wrapper_design()
    root = design.root
    inst_entries = [
        {"ref": ref, "placement": {"x": 160 + i * 120, "y": 200, "rotation": 0, "mirror": "none"}}
        for i, ref in enumerate([*root.devices, *root.instances])
    ]
    tgate = design.modules["ctle5g_tgate_s"]
    tgate_entries = [
        {"ref": ref, "placement": {"x": 160 + i * 120, "y": 200, "rotation": 0, "mirror": "none"}}
        for i, ref in enumerate([*tgate.devices, *tgate.instances])
    ]
    icproj = {
        "schemaVersion": "2.0",
        "documents": [
            {"name": root.name, "instances": inst_entries, "wires": []},
            {"name": tgate.name, "instances": tgate_entries, "wires": []},
        ],
    }
    src_path = tmp_path / f"{root.name}.icproj.json"
    src_path.write_text(json.dumps(icproj), encoding="utf-8")

    out_dir = tmp_path / "xschem_out"
    XschemBackend().materialize(design, out_dir, geometry_source=src_path, pdk="sky130", inline_single_device_wrappers=True)
    sch_text = (out_dir / f"{root.name}.sch").read_text(encoding="utf-8")
    assert "serdes_nfet_lvt.sym" not in sch_text
    assert "serdes_pfet.sym" not in sch_text
