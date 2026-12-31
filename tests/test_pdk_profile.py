"""Unit tests for the declarative PdkProfile registry and consolidated Xschem PDK configs."""
from __future__ import annotations

from pathlib import Path

import pytest
from cktir.model import Design, Device, Module, Port

from cktir_eda import (
    GF180MCU_PROFILE,
    IHP_SG13G2_PROFILE,
    SKY130_PROFILE,
    BasePdkProfile,
    PdkSimConfig,
    get_pdk_profile,
    infer_pdk,
    infer_pdk_profile,
    list_pdk_profiles,
    register_pdk_profile,
    render_code_blocks,
    resolve_profile_for_sym,
    resolve_xschem_device_symbol,
    write_xschemrc,
)
from cktir_eda.pdk_profile import (
    all_pdk_sym_lib_prefixes,
    unregister_pdk_profile,
)
from cktir_eda.xschem_gui_tb import render_gui_tb_xschemrc
from cktir_eda.xschem_pdk import infer_kind_and_pins_from_sym


def test_builtin_pdk_profiles_registered_and_lookup_is_case_insensitive() -> None:
    names = list_pdk_profiles()
    assert {"sky130", "ihp_sg13g2", "gf180mcu"}.issubset(set(names))
    assert get_pdk_profile("SKY130") is SKY130_PROFILE
    assert get_pdk_profile("ihp_sg13g2") is IHP_SG13G2_PROFILE
    assert get_pdk_profile("gf180mcu") is GF180MCU_PROFILE
    assert get_pdk_profile("unknown_pdk") is None
    assert get_pdk_profile(None) is None
    assert resolve_profile_for_sym("sky130_fd_pr/nfet_01v8.sym") is SKY130_PROFILE
    assert resolve_profile_for_sym("sg13g2_pr/sg13_lv_nmos.sym") is IHP_SG13G2_PROFILE
    assert resolve_profile_for_sym("gf180mcu_fd_pr/nfet_03v3.sym") is GF180MCU_PROFILE
    assert set(all_pdk_sym_lib_prefixes()) >= {"sky130_fd_pr/", "sg13g2_pr/", "gf180mcu_fd_pr/"}


@pytest.mark.parametrize(
    ("pdk", "expected_env", "expected_xschem_rel", "expected_ngspice_rel", "expected_lib"),
    [
        ("sky130", "sky130A", "sky130A/libs.tech/xschem", "sky130A/libs.tech/ngspice", "sky130.lib.spice tt"),
        (
            "ihp_sg13g2",
            "ihp-sg13g2",
            "ihp-sg13g2/libs.tech/xschem",
            "ihp-sg13g2/libs.tech/ngspice",
            "cornerMOSlv.lib mos_tt",
        ),
        (
            "gf180mcu",
            "gf180mcuD",
            "gf180mcuD/libs.tech/xschem",
            "gf180mcuD/libs.tech/ngspice",
            "design.ngspice",
        ),
    ],
)
def test_xschem_project_and_gui_tb_share_single_pdk_sim_config(
    tmp_path: Path,
    pdk: str,
    expected_env: str,
    expected_xschem_rel: str,
    expected_ngspice_rel: str,
    expected_lib: str,
) -> None:
    rc_path = write_xschemrc(tmp_path, pdk=pdk)
    rc_text = rc_path.read_text(encoding="utf-8")
    assert f"$env(PDK_ROOT)/{expected_xschem_rel}" in rc_text

    gui_rc = render_gui_tb_xschemrc(pdk=pdk)
    assert f"set env(PDK) {expected_env}" in gui_rc
    assert f"$env(PDK_ROOT)/{expected_xschem_rel}" in gui_rc
    assert f"$env(PDK_ROOT)/{expected_ngspice_rel}" in gui_rc

    mod = Module(name="TOP", kind="module", ports={"IN": Port("IN", "in")})
    blocks = render_code_blocks(Design(root=mod, modules={"TOP": mod}), pdk=pdk)
    assert len(blocks) == 1
    assert expected_lib in blocks[0]


def test_sg13g2_magic_lvs_rfcmim_and_cmim_alias_normalization() -> None:
    rfcmim = resolve_xschem_device_symbol(
        Device("C1", "cap", "", {"P": "A", "N": "B", "SUB": "VSS"}, params={"md": "rfcmim", "w": "10u", "l": "10u"}),
        pdk="ihp_sg13g2",
    )
    assert rfcmim.sym_path == "sg13g2_pr/cap_rfcmim.sym"
    assert "model=cap_rfcmim" in rfcmim.attrs
    assert rfcmim.pin_offsets == {"P": (0.0, -30.0), "N": (0.0, 30.0), "SUB": (-30.0, 0.0)}

    cmim = resolve_xschem_device_symbol(
        Device("C2", "cap", "", {"P": "A", "N": "B"}, params={"md": "cmim", "w": "5u", "l": "5u"}),
        pdk="ihp_sg13g2",
    )
    assert cmim.sym_path == "sg13g2_pr/cap_cmim.sym"
    assert "model=cap_cmim" in cmim.attrs

    norm_dev = IHP_SG13G2_PROFILE.normalize_svs_device(
        Device("C1", "cap", "", {"P": "A", "N": "B", "SUB": "VSS"}, params={"md": "rfcmim"})
    )
    assert norm_dev.params["md"] == "cap_rfcmim"


def test_custom_runtime_pdk_profile_registration_roundtrip(tmp_path: Path) -> None:
    class _MockCommercialProfile(BasePdkProfile):
        name = "mock_comm_28"
        model_prefixes = ("mc28_",)
        sym_lib_prefixes = ("mc28_pr/",)
        sim = PdkSimConfig(
            pdk_env_name="mock28",
            xschem_lib_relpath="mock28/libs.tech/xschem",
            ngspice_lib_relpath="mock28/libs.tech/ngspice",
            default_lib_directive=".lib $::env(PDK_ROOT)/mock28/models/top.lib tt",
        )

    prof = _MockCommercialProfile()
    register_pdk_profile(prof)
    try:
        dev = Device(
            "M1",
            "nmos",
            "svt",
            {"D": "OUT", "G": "IN", "S": "VSS", "B": "VSS"},
            params={"md": "mc28_nfet_svt", "w": "2u", "l": "28n"},
        )
        mod = Module(name="INV", kind="module", devices={"M1": dev})
        assert infer_pdk_profile(mod) is prof
        assert infer_pdk(mod) == "mock_comm_28"

        spec = resolve_xschem_device_symbol(dev)
        assert spec.sym_path == "mc28_pr/mc28_nfet_svt.sym"
        assert "model=mc28_nfet_svt" in spec.attrs
        assert "W=2u" in spec.attrs
        assert "L=28n" in spec.attrs

        resolved = infer_kind_and_pins_from_sym("mc28_pr/mc28_nfet_svt.sym", {"model": "mc28_nfet_svt"})
        assert resolved is not None
        assert resolved[0] == "nmos"

        rc = write_xschemrc(tmp_path, pdk="mock_comm_28").read_text(encoding="utf-8")
        assert "$env(PDK_ROOT)/mock28/libs.tech/xschem" in rc
        assert "set env(PDK) mock28" in render_gui_tb_xschemrc("mock_comm_28")
    finally:
        unregister_pdk_profile("mock_comm_28")
    assert get_pdk_profile("mock_comm_28") is None
