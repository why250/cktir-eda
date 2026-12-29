"""Tests for PR-3: SPICE formula `.param` hoisting & 1-WL SVS round-trip parity."""
from __future__ import annotations

from pathlib import Path

from cktir.model import Design, Device, Instance, Module, Port

from cktir_eda._eda_routing import ModuleGeometryPlan, PlacedSymbolPlan, UpstreamStub
from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.xschem_extract import _extract_xschem_sch_design, verify_xschem_extraction
from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch
from cktir_eda.xschem_inline import inline_single_device_wrappers
from cktir_eda.xschem_params import (
    expand_hoisted_param_ref,
    format_hoisted_param_block,
    hoist_module_formula_params,
    is_hoistable_formula,
    parse_spice_param_bindings,
)


def _sample_sky130_formula_module() -> tuple[Module, ModuleGeometryPlan]:
    mod = Module(
        name="cml_stage",
        params={"wn": "10", "lin": "0.18", "nfin": "4", "rs": "1500", "capw": "5", "capl": "5", "p_ad_1": "99"},
        ports={
            "inp": Port("inp", "in"),
            "inn": Port("inn", "in"),
            "outp": Port("outp", "out"),
            "outn": Port("outn", "out"),
            "vdd": Port("vdd", "inout"),
            "vss": Port("vss", "inout"),
        },
        devices={
            "XMp": Device(
                "XMp", "nmos", "lvt",
                {"D": "outn", "G": "inp", "S": "tail", "B": "vss"},
                params={
                    "md": "sky130_fd_pr__nfet_01v8_lvt",
                    "w": "{wn}",
                    "l": "{lin}",
                    "nf": "{nfin}",
                    "ad": "{floor((nfin+1)/2)*(wn/nfin)*0.29}",
                    "as": "{floor((nfin+2)/2)*(wn/nfin)*0.29}",
                    "pd": "{2*floor((nfin+1)/2)*(wn/nfin+0.29)}",
                    "ps": "{2*floor((nfin+2)/2)*(wn/nfin+0.29)}",
                },
            ),
            "XMn": Device(
                "XMn", "nmos", "lvt",
                {"D": "outp", "G": "inn", "S": "tail", "B": "vss"},
                params={
                    "md": "sky130_fd_pr__nfet_01v8_lvt",
                    "w": "{wn}",
                    "l": "{lin}",
                    "nf": "{nfin}",
                    "ad": "{floor((nfin+1)/2)*(wn/nfin)*0.29}",
                    "as": "{floor((nfin+2)/2)*(wn/nfin)*0.29}",
                    "pd": "{2*floor((nfin+1)/2)*(wn/nfin+0.29)}",
                    "ps": "{2*floor((nfin+2)/2)*(wn/nfin+0.29)}",
                },
            ),
            "XRp": Device(
                "XRp", "res", "",
                {"P": "vdd", "N": "outn", "B": "vss"},
                params={
                    "md": "sky130_fd_pr__res_high_po",
                    "w": "{max(1,ceil(1012/rs))}",
                    "l": "{(rs*max(1,ceil(1012/rs))-378)/317}",
                },
            ),
            "Cbp": Device(
                "Cbp", "cap", "",
                {"P": "outp", "N": "vss"},
                value="{0.0124e-15*(capw+0.28)*(capl+0.28)+0.041e-15*2*(capw+capl+0.56)+0.12e-15}",
            ),
            "Vctrl": Device(
                "Vctrl", "vsrc", "pulse",
                {"P": "inp", "N": "vss"},
                value="pulse(0 1.8 1n 200p 200p 1u 2u)",
            ),
        },
    )
    plan = ModuleGeometryPlan(
        module_name="cml_stage",
        grid_step=10.0,
        placements={
            "XMp": PlacedSymbolPlan(
                "XMp", 100.0, 200.0, "R0",
                pins=(("D", (120.0, 170.0)), ("G", (80.0, 200.0)), ("S", (120.0, 230.0)), ("B", (120.0, 200.0))),
            ),
            "XMn": PlacedSymbolPlan(
                "XMn", 260.0, 200.0, "MY",
                pins=(("D", (240.0, 170.0)), ("G", (280.0, 200.0)), ("S", (240.0, 230.0)), ("B", (240.0, 200.0))),
            ),
            "XRp": PlacedSymbolPlan(
                "XRp", 100.0, 80.0, "R0",
                pins=(("P", (100.0, 50.0)), ("N", (100.0, 110.0)), ("B", (80.0, 80.0))),
            ),
            "Cbp": PlacedSymbolPlan(
                "Cbp", 260.0, 80.0, "R0",
                pins=(("P", (260.0, 50.0)), ("N", (260.0, 110.0))),
            ),
            "Vctrl": PlacedSymbolPlan(
                "Vctrl", 20.0, 200.0, "R0",
                pins=(("P", (20.0, 170.0)), ("N", (20.0, 230.0))),
            ),
        },
        wires={
            "tail": ((120.0, 230.0, 240.0, 230.0),),
            "outn": ((120.0, 170.0, 100.0, 170.0), (100.0, 170.0, 100.0, 110.0)),
            "outp": ((240.0, 170.0, 260.0, 170.0), (260.0, 170.0, 260.0, 50.0)),
        },
        stubs=(
            UpstreamStub("inp", (80.0, 200.0), (60.0, 200.0)),
            UpstreamStub("inp", (20.0, 170.0), (20.0, 150.0)),
            UpstreamStub("inn", (280.0, 200.0), (300.0, 200.0)),
            UpstreamStub("outn", (100.0, 140.0), (80.0, 140.0)),
            UpstreamStub("outp", (260.0, 140.0), (280.0, 140.0)),
            UpstreamStub("vdd", (100.0, 50.0), (100.0, 30.0)),
            UpstreamStub("vss", (120.0, 200.0), (140.0, 200.0)),
            UpstreamStub("vss", (240.0, 200.0), (220.0, 200.0)),
            UpstreamStub("vss", (80.0, 80.0), (60.0, 80.0)),
            UpstreamStub("vss", (260.0, 110.0), (260.0, 130.0)),
            UpstreamStub("vss", (20.0, 230.0), (20.0, 250.0)),
        ),
    )
    return mod, plan


def test_is_hoistable_formula_classification() -> None:
    assert is_hoistable_formula("{floor((nfin+1)/2)*(wn/nfin)*0.29}")
    assert is_hoistable_formula("{(rs-378)/317}")
    assert is_hoistable_formula("{max(1,ceil(1012/r))}")
    assert is_hoistable_formula("{0.0124e-15*(capw+0.28)*(capl+0.28)+0.12e-15}")
    assert is_hoistable_formula("floor((nf+1)/2)*(w/nf)*0.29")

    # Simple numbers, simple param refs, short expressions, and SPICE waveforms must NOT hoist
    assert not is_hoistable_formula("1.2u")
    assert not is_hoistable_formula("180n")
    assert not is_hoistable_formula("{wn}")
    assert not is_hoistable_formula("{lin}")
    assert not is_hoistable_formula("{2*w}")
    assert not is_hoistable_formula("pulse(0 5 1n 200p 200p 1u 2u)")
    assert not is_hoistable_formula("sin(0 1 1G)")
    assert not is_hoistable_formula("dc 1.8")
    assert not is_hoistable_formula("V=v(in)*2")


def test_hoist_module_formula_params_dedup_and_collision_avoidance() -> None:
    mod, _ = _sample_sky130_formula_module()
    hoisted_mod, table = hoist_module_formula_params(mod)

    # p_ad_1 already exists in mod.params -> must skip to p_ad_2
    assert "p_ad_1" not in table.params
    assert "p_ad_2" in table.params
    assert hoisted_mod.devices["XMp"].params["ad"] == "{p_ad_2}"
    # Identical formulas across XMp & XMn deduplicate to the same .param name
    assert hoisted_mod.devices["XMn"].params["ad"] == "{p_ad_2}"
    assert hoisted_mod.devices["XMp"].params["as"] == hoisted_mod.devices["XMn"].params["as"]
    assert hoisted_mod.devices["XMp"].params["pd"] == hoisted_mod.devices["XMn"].params["pd"]
    assert hoisted_mod.devices["XMp"].params["ps"] == hoisted_mod.devices["XMn"].params["ps"]
    assert table.dedup_count >= 4

    # Short param refs & waveforms remain untouched
    assert hoisted_mod.devices["XMp"].params["w"] == "{wn}"
    assert hoisted_mod.devices["XMp"].params["l"] == "{lin}"
    assert hoisted_mod.devices["Vctrl"].value == "pulse(0 1.8 1n 200p 200p 1u 2u)"

    # Long res_high_po W/L and Cbp value are hoisted to short refs
    assert hoisted_mod.devices["XRp"].params["w"].startswith("{p_w_")
    assert hoisted_mod.devices["XRp"].params["l"].startswith("{p_l_")
    assert hoisted_mod.devices["Cbp"].value is not None
    assert hoisted_mod.devices["Cbp"].value.startswith("{p_val_")
    # Original mod.params is untouched
    assert hoisted_mod.params == mod.params


def test_format_and_parse_spice_param_block_roundtrip() -> None:
    hoisted = {
        "p_ad_1": "floor((nfin+1)/2)*(wn/nfin)*0.29",
        "p_val_1": "0.97922 * 200.0 / d_area",
    }
    block = format_hoisted_param_block(hoisted, existing_mod_params={"wn": "10"}, x=40, y=320)
    assert block is not None
    assert "C {devices/code.sym} 40 320 0 0 {name=CKTIR_MOD_PARAMS" in block
    assert ".param wn=10" in block
    assert ".param p_ad_1='floor((nfin+1)/2)*(wn/nfin)*0.29'" in block

    # Extract value="..." inner string and parse back
    val_start = block.index('value="') + len('value="')
    val_end = block.rindex('"}')
    parsed = parse_spice_param_bindings(block[val_start:val_end], hoisted_only=True)
    assert parsed == hoisted
    assert expand_hoisted_param_ref("{p_ad_1}", parsed) == "{floor((nfin+1)/2)*(wn/nfin)*0.29}"
    assert expand_hoisted_param_ref("{wn}", parsed) == "{wn}"


def test_render_xschem_fidelity_hoists_and_preserves_svs(tmp_path: Path) -> None:
    mod, plan = _sample_sky130_formula_module()
    design = Design(root=mod, modules={mod.name: mod})

    sch_txt, _sheet = render_xschem_fidelity_sch(mod, plan, pdk="sky130")
    # Canvas device lines must NOT contain bloated floor(...) or 70-char Cbp formulas
    dev_lines = [ln for ln in sch_txt.splitlines() if ln.startswith("C {") and "CKTIR_MOD_PARAMS" not in ln]
    assert all("floor(" not in ln for ln in dev_lines), dev_lines
    assert all("0.0124e-15" not in ln for ln in dev_lines), dev_lines
    assert any(r'ad="\{p_ad_2\}"' in ln for ln in dev_lines)
    # CKTIR_MOD_PARAMS carries the hoisted .param formulas
    assert "name=CKTIR_MOD_PARAMS" in sch_txt
    assert "p_ad_2='floor((nfin+1)/2)*(wn/nfin)*0.29'" in sch_txt

    sch_path = tmp_path / f"{mod.name}.sch"
    sch_path.write_text(sch_txt, encoding="utf-8")

    # Python extraction expands hoisted .param refs back to exact original formulas
    extracted = _extract_xschem_sch_design(sch_path, mod.name, module_params=mod.params)
    assert extracted.root.devices["Mp"].params["ad"] == "{floor((nfin+1)/2)*(wn/nfin)*0.29}"
    assert extracted.root.devices["Cbp"].value == "{0.0124e-15*(capw+0.28)*(capl+0.28)+0.041e-15*2*(capw+capl+0.56)+0.12e-15}"

    # 1-WL SVS against original design must be EQUIVALENT
    svs = verify_xschem_extraction(design, sch_path, tmp_path / "svs", allow_port_rename=True)
    assert svs.equivalent, svs


def test_materialize_pure_fidelity_inlined_wrapper_hoisting_svs(tmp_path: Path) -> None:
    nfet_wrap = Module(
        name="serdes_nfet_lvt",
        params={"w": "1", "l": "0.15", "nf": "1"},
        ports={"d": Port("d", "inout"), "g": Port("g", "in"), "s": Port("s", "inout"), "b": Port("b", "inout")},
        devices={
            "Xmos": Device(
                "Xmos", "nmos", "lvt",
                {"D": "d", "G": "g", "S": "s", "B": "b"},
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
            ),
        },
    )
    root = Module(
        name="diff_pair",
        params={"win": "10", "lin": "0.15", "nfin": "4"},
        ports={"inp": Port("inp", "in"), "outp": Port("outp", "out"), "vss": Port("vss", "inout")},
        devices={},
        instances={
            "XM1": Instance(
                "XM1", "serdes_nfet_lvt",
                {"d": "outp", "g": "inp", "s": "vss", "b": "vss"},
                {"w": "{win}", "l": "{lin}", "nf": "{nfin}"},
            ),
        },
    )
    design = Design(root=root, modules={"diff_pair": root, "serdes_nfet_lvt": nfet_wrap})
    inlined, _ = inline_single_device_wrappers(design)
    # inline_single_device_wrappers keeps raw substituted formulas intact
    assert inlined.root.devices["M1"].params["ad"] == "{floor((nfin+1)/2)*(win/nfin)*0.29}"

    gp = {
        "diff_pair": ModuleGeometryPlan(
            module_name="diff_pair",
            grid_step=10.0,
            placements={
                "XM1": PlacedSymbolPlan(
                    "XM1", 100.0, 100.0, "R0",
                    pins=(("D", (120.0, 70.0)), ("G", (80.0, 100.0)), ("S", (120.0, 130.0)), ("B", (120.0, 100.0))),
                )
            },
            stubs=(
                UpstreamStub("outp", (120.0, 70.0), (120.0, 50.0)),
                UpstreamStub("inp", (80.0, 100.0), (60.0, 100.0)),
                UpstreamStub("vss", (120.0, 130.0), (120.0, 150.0)),
                UpstreamStub("vss", (120.0, 100.0), (140.0, 100.0)),
            ),
        )
    }
    out_dir = tmp_path / "out_pf"
    XschemBackend().materialize(design, out_dir, geometry_plan=gp, pdk="sky130", pure_fidelity=True)
    sch_txt = (out_dir / "diff_pair.sch").read_text(encoding="utf-8")

    # Root schematic emits BOTH CKTIR_PARAMS (root.params) AND CKTIR_MOD_PARAMS (hoisted formulas)
    assert "name=CKTIR_PARAMS" in sch_txt
    assert "name=CKTIR_MOD_PARAMS" in sch_txt
    dev_lines = [ln for ln in sch_txt.splitlines() if "sky130_fd_pr/nfet_01v8_lvt.sym" in ln]
    assert len(dev_lines) == 1
    assert "floor(" not in dev_lines[0]
    assert r'ad="\{p_ad_1\}"' in dev_lines[0]

    svs = verify_xschem_extraction(design, out_dir / "diff_pair.sch", tmp_path / "svs", allow_port_rename=True)
    assert svs.equivalent, svs
