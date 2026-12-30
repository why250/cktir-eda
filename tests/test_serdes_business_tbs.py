"""Unit tests for real serdes_sky130 business-spec testbench builders & parsers (Tier B)."""
from __future__ import annotations

import math

from cktir_eda.serdes_business_tbs import (
    BUSINESS_TB_BLOCKS,
    build_paired_business_tb,
    compare_business_metrics,
    parse_business_metrics,
)


def test_build_paired_business_tb_covers_all_7_blocks_with_name_binding() -> None:
    headers = {
        "tcoil_5g": ("hs_tcoil_m5m4_em", "pad core tap sub", "sub tap core pad"),
        "ctle_5g": ("serdes_rx_ctle_shunt_5g_w3_pdk", "inp inn outp outn eq0 eq1 vbias vdd vss", "vss vdd vbias eq1 eq0 outn outp inn inp"),
        "lf_5g": ("lf_5g_prog_pdk", "vctrl_cp vctrl rz_sel0 rz_sel1 vdd vss", "vss vdd rz_sel1 rz_sel0 vctrl vctrl_cp"),
        "cp_v5": ("cp_5g_prog_pdk", "up up_b dn dn_b ibias icp_sel0 icp_sel1 cp_en vctrl vdd vss", "vss vdd vctrl cp_en icp_sel1 icp_sel0 ibias dn_b dn up_b up"),
        "pfd_5g": ("pfd_5g_prog_pdk", "ref fb rst_b dly_sel0 dly_sel1 up up_b dn dn_b vdd vss", "vss vdd dn_b dn up_b up dly_sel1 dly_sel0 rst_b fb ref"),
        "slicer_5g": ("serdes_rx_dt_slicer_5g", "inp inn clk qp qn t5 t4 t3 t2 t1 t0 vdd vss", "vss vdd t0 t1 t2 t3 t4 t5 qn qp clk inn inp"),
        "lc_vco_5g": ("vco5g_lc_div2_oct_pdk", "vp vn ip in qp qn vctrl b0 b1 b2 b3 vdd vss", "vss vdd b3 b2 b1 b0 vctrl qn qp in ip vn vp"),
    }
    assert set(headers) == set(BUSINESS_TB_BLOCKS)
    for block, (top, g_ports, e_ports) in headers.items():
        g_sp = f".subckt {top} {g_ports}\nR1 vss vss 1\n.ends\n"
        e_sp = f"**.subckt {top} {e_ports}\nR1 vss vss 1\n**.ends\n"
        pair = build_paired_business_tb(block, g_sp, e_sp, pdk_root="/foss/pdks", corner="tt")
        assert pair.align_sky130_mos_defaults is False
        assert ".lib /foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice tt" in pair.golden_bench
        assert "Xdut " in pair.golden_bench
        assert "Xdut " in pair.extracted_bench


def test_parse_and_compare_cp_and_slicer_business_metrics() -> None:
    cp_log = """
CKTIR_BIZ_BEGIN
i_up = 4.01e-04
i_dn = 3.99e-04
i_leak = 1.2e-08
idd_up = 8.1e-04
idd_dn = 8.2e-04
CKTIR_BIZ_END
"""
    m = parse_business_metrics("cp_v5", {"cp_v5.golden.log": cp_log}, corner="tt")
    assert round(m["i_up_ua"], 1) == 401.0
    assert round(m["mismatch_pct"], 2) == 0.5
    cmp_ok = compare_business_metrics("cp_v5", m, dict(m))
    assert cmp_ok["ok"] is True

    # LC-VCO 5 GHz + 2.5 GHz quadrature parser sanity
    rows = []
    for k in range(500):
        t = k * 5e-12
        vp = 0.9 * math.sin(2 * math.pi * 5e9 * t)
        ip = 0.5 * math.sin(2 * math.pi * 2.5e9 * t)
        qp = 0.5 * math.sin(2 * math.pi * 2.5e9 * t - math.pi / 2.0)
        rows.append(f"{t:.6e} {vp:.5f} {-vp:.5f} {ip:.5f} {-ip:.5f} {qp:.5f} {-qp:.5f}")
    vm = parse_business_metrics("lc_vco_5g", {"lc_vco_5g.dat": "\n".join(rows)}, corner="tt")
    assert abs(vm["vco_freq_ghz"] - 5.0) < 0.05
    assert abs(vm["div2_freq_ghz"] - 2.5) < 0.05
    assert abs(vm["iq_phase_deg"] - 90.0) < 5.0


def test_sky130_varactor_and_mim_avoid_double_multiplier_and_cp_prints_per_op() -> None:
    from cktir.model import Device

    from cktir_eda.xschem_pdk import resolve_xschem_device_symbol

    var_dev = Device(
        "Xvarp",
        "cap",
        "",
        {"P": "vp", "N": "vctrl", "SUB": "vss"},
        params={"md": "sky130_fd_pr__cap_var_lvt", "w": "{var_w}", "l": "{var_l}", "vm": "{var_m}"},
    )
    var_spec = resolve_xschem_device_symbol(var_dev, pdk="sky130")
    keys = [a.split("=", 1)[0] for a in var_spec.attrs]
    assert "VM" in keys
    assert "vm" not in keys
    assert "m" not in keys
    fmt_attr = next(a for a in var_spec.attrs if a.startswith("format="))
    assert "VM=@VM" in fmt_attr and "m=@VM" not in fmt_attr

    mim_dev = Device(
        "C1",
        "cap",
        "",
        {"P": "vp", "N": "vss"},
        params={"md": "sky130_fd_pr__cap_mim_m3_1", "w": "6", "l": "6", "m": "3"},
    )
    mim_spec = resolve_xschem_device_symbol(mim_dev, pdk="sky130")
    mkeys = [a.split("=", 1)[0] for a in mim_spec.attrs]
    assert "MF" in mkeys and "m" not in mkeys
    mfmt = next(a for a in mim_spec.attrs if a.startswith("format="))
    assert "MF=@MF" in mfmt and "m=@MF" not in mfmt

    cp_sp = ".subckt cp_5g_prog_pdk up up_b dn dn_b ibias icp_sel0 icp_sel1 cp_en vctrl vdd vss\nR1 vss vss 1\n.ends\n"
    cp_pair = build_paired_business_tb("cp_v5", cp_sp, cp_sp, pdk_root="/foss/pdks", corner="tt")
    assert "op\nlet i_up = -i(Vctrl)\nlet idd_up = -i(Vdd)\nprint i_up idd_up" in cp_pair.golden_bench
    assert "op\nlet i_dn = i(Vctrl)\nlet idd_dn = -i(Vdd)\nprint i_dn idd_dn" in cp_pair.golden_bench
    assert "op\nlet i_leak = abs(i(Vctrl))\nprint i_leak" in cp_pair.golden_bench


def test_slicer_clk_q_requires_expected_polarity_and_skips_edge0() -> None:
    # Edge 0 (0.78ns) tips early (false 0ps if naive); edges 1..3 flip polarity at +80ps, +90ps, +100ps.
    rows: list[str] = []
    edges = [0.78e-9, 1.58e-9, 2.38e-9, 3.18e-9]
    expected = [1, 0, 1, 0]
    true_d = [0.0, 80e-12, 90e-12, 100e-12]
    for i in range(720):
        t = i * 5e-12
        clk = 1.95 if any(e <= t < e + 0.38e-9 for e in edges) else 0.0
        # Default latched state holds previous bit until tr + true_d[idx].
        bit = 1
        for idx, e in enumerate(edges):
            if t >= e + true_d[idx]:
                bit = expected[idx]
        qp, qn = (1.95, 0.0) if bit == 1 else (0.0, 1.95)
        rows.append(f"{t:.6e} {clk:.4f} {qp:.4f} {qn:.4f}")
    m = parse_business_metrics("slicer_5g", {"slicer_5g.dat": "\n".join(rows)}, corner="ff")
    assert m["accuracy_bits"] == 4.0
    assert 87.0 <= m["clk_q_avg_ps"] <= 96.0
