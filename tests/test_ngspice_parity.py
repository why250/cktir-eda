"""Unit and live-ngspice tests for Gate G5 Stage 1 & 2 paired DC .op, AC, Tran, and param-override parity."""
from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

import pytest

from cktir_eda.ngspice_dynamic_parity import (
    AcPoint,
    build_paired_ac_benches,
    build_paired_tran_benches,
    compare_ac_parity,
    compare_tran_parity,
    measure_iq_phase_deg,
    measure_tran_waveform,
    override_subckt_instance_params,
    parse_ngspice_ac_table,
    parse_ngspice_tran_table,
    select_parity_tier,
)
from cktir_eda.ngspice_parity import (
    OpMetrics,
    align_sky130_xschem_mos_defaults,
    build_op_testbench,
    build_paired_op_benches,
    compare_op_parity,
    extract_subckt_ports,
    normalize_spice_for_bench,
    parse_ngspice_op_metrics,
)


def test_extract_subckt_ports_handles_xschem_wrappers_continuations_and_params() -> None:
    spice = """
** sch_path: /tmp/demo/cp_5g.sch
**.subckt cp_5g_prog_pdk up dn d[0]
*+ vdd vss params: wn=4 wp=8
R1 up dn 1k
**.ends
"""
    assert extract_subckt_ports(spice, "cp_5g_prog_pdk") == ["up", "dn", "d[0]", "vdd", "vss"]


def test_build_paired_op_benches_aligns_reordered_ports_and_bus_brackets() -> None:
    golden = """
.subckt demo_amp inp inn d[0] vdd vss
R1 vdd inp 10k
R2 inp vss 10k
R3 inn d[0] 5k
.ends
"""
    extracted = """
**.subckt demo_amp vss d[0] inn inp vdd
R1 vdd inp 10k
R2 inp vss 10k
R3 inn d[0] 5k
**.ends
"""
    paired = build_paired_op_benches("demo_amp", golden, extracted, pdk_root="/foss/pdks")
    assert paired.golden_ports == ("inp", "inn", "d[0]", "vdd", "vss")
    assert paired.extracted_ports == ("vss", "d[0]", "inn", "inp", "vdd")
    assert ".lib /foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice tt" in paired.golden_bench
    # Xdut binds pins in each netlist's own header order while voltage source IDs stay identical.
    assert "Xdut n_inp n_inn n_d_0_ n_vdd n_vss demo_amp" in paired.golden_bench
    assert "Xdut n_vss n_d_0_ n_inn n_inp n_vdd demo_amp" in paired.extracted_bench
    assert "v_drv_d_0_ n_d_0_ 0 0.9" in paired.golden_bench
    assert "v_drv_d_0_ n_d_0_ 0 0.9" in paired.extracted_bench


def test_parse_ngspice_op_metrics_and_compare_thresholds() -> None:
    g_log = """
CKTIR_OP_BEGIN
v(n_vdd) = 1.800000e+00
v(n_vss) = 0.000000e+00
i(v_drv_vdd) = -1.250000e-03
v_drv_vss#branch = 1.250000e-03
i(v_drv_in) = 1.000000e-12
CKTIR_OP_END
"""
    e_log_ok = """
CKTIR_OP_BEGIN
v(n_vdd) = 1.800200e+00
v(n_vss) = 0.000000e+00
i(v_drv_vdd) = -1.250800e-03
v_drv_vss#branch = 1.250500e-03
i(v_drv_in) = 2.000000e-12
CKTIR_OP_END
"""
    e_log_bad = """
CKTIR_OP_BEGIN
v(n_vdd) = 1.800000e+00
v(n_vss) = 0.000000e+00
i(v_drv_vdd) = -1.320000e-03
v_drv_vss#branch = 1.320000e-03
i(v_drv_in) = 1.000000e-12
CKTIR_OP_END
"""
    gm = parse_ngspice_op_metrics(g_log)
    em_ok = parse_ngspice_op_metrics(e_log_ok)
    em_bad = parse_ngspice_op_metrics(e_log_bad)

    res_ok = compare_op_parity(gm, em_ok)
    assert res_ok.ok is True
    assert res_ok.compared_voltages == 2
    assert res_ok.compared_currents == 3
    assert res_ok.max_v_err < 1e-3

    res_bad = compare_op_parity(gm, em_bad)
    assert res_bad.ok is False
    assert any(m.kind == "current" and "v_drv_vdd" in m.signal for m in res_bad.mismatches)


def test_compare_op_parity_rejects_errors_and_missing_signals() -> None:
    gm = OpMetrics(voltages={"n_vdd": 1.8}, currents={"v_drv_vdd": -1e-3})
    em_err = parse_ngspice_op_metrics("Error: couldn't find model sky130_fd_pr__nfet_01v8")
    res = compare_op_parity(gm, em_err)
    assert res.ok is False
    assert any(m.kind == "error" for m in res.mismatches)

    em_missing = OpMetrics(voltages={"n_vdd": 1.8}, currents={})
    res_m = compare_op_parity(gm, em_missing)
    assert res_m.ok is False
    assert any(m.kind == "missing" for m in res_m.mismatches)


def test_build_op_testbench_rejects_empty_ports() -> None:
    with pytest.raises(ValueError, match="No ports found"):
        build_op_testbench("missing_mod", "R1 a b 1k")


def test_normalize_spice_for_bench_promotes_sky130_subckt_devices_to_x() -> None:
    raw = """* comment mip outn inp sp vss sky130_fd_pr__nfet_01v8_lvt
.subckt demo inp outp vdd vss
mip outp inp vss vss sky130_fd_pr__nfet_01v8_lvt w=19.2 l=0.15 nf=8
Rload vdd outp vss sky130_fd_pr__res_high_po_2p85 l=2.83
C1 outp vss sky130_fd_pr__cap_mim_m3_1 w=6 l=6
XM_already outp inp vss vss sky130_fd_pr__nfet_01v8 w=1 l=0.18
D1 outp vss sky130_fd_pr__diode_pw2nd_05v5
Rideal outp vss 1k
.ends
"""
    norm = normalize_spice_for_bench(raw)
    assert "* comment mip outn inp sp vss sky130_fd_pr__nfet_01v8_lvt" in norm
    assert "\nXmip outp inp vss vss sky130_fd_pr__nfet_01v8_lvt" in norm
    assert "\nXRload vdd outp vss sky130_fd_pr__res_high_po_2p85" in norm
    assert "\nXC1 outp vss sky130_fd_pr__cap_mim_m3_1" in norm
    assert "\nXM_already outp inp vss vss sky130_fd_pr__nfet_01v8" in norm
    assert "\nXXM_already" not in norm
    assert "\nD1 outp vss sky130_fd_pr__diode_pw2nd_05v5" in norm
    assert "\nRideal outp vss 1k" in norm


def test_align_sky130_xschem_mos_defaults_matches_sym_formulas_and_is_idempotent() -> None:
    raw = """.subckt demo a y vdd vss win=19.2 nfin=8
Xu_mp1 y a vdd vdd sky130_fd_pr__pfet_01v8 w=2.4 l=0.15 nf=1
Xip y a vss vss sky130_fd_pr__nfet_01v8_lvt w={win} l=0.15 nf={nfin}
+ ad={floor((nfin+1)/2)*(win/nfin)*0.29} as={floor((nfin+2)/2)*(win/nfin)*0.29}
+ pd={2*floor((nfin+1)/2)*(win/nfin+0.29)} ps={2*floor((nfin+2)/2)*(win/nfin+0.29)}
Xm_mult y a vss vss sky130_fd_pr__nfet_01v8 w=3 l=0.15 nf=2 m=2
Xr1 y vss vss sky130_fd_pr__res_high_po_2p85 l=2.83
.ends
"""
    aligned = align_sky130_xschem_mos_defaults(raw)
    # Xu_mp1 gets all missing ad/as/pd/ps/nrd/nrs/sa/sb/sd/mult defaults
    assert "+ ad={floor(((1)+1)/2)*((2.4)/(1))*0.29}" in aligned
    assert "nrd={0.29/(2.4)} nrs={0.29/(2.4)} sa=0 sb=0 sd=0 mult=1" in aligned
    # Xip keeps existing ad/as/pd/ps and only appends missing nrd/nrs/sa/sb/sd/mult
    assert "+ nrd={0.29/(win)} nrs={0.29/(win)} sa=0 sb=0 sd=0 mult=1" in aligned
    assert aligned.count("ad=") == 3
    # Xm_mult keeps m=2 and does NOT add mult=1
    assert "m=2\n+ ad={floor(((2)+1)/2)*((3)/(2))*0.29}" in aligned
    assert "m=2\n+ ad={floor(((2)+1)/2)*((3)/(2))*0.29}" in aligned and "sd=0\n" in aligned
    # Non-MOS resistor is untouched
    assert "Xr1 y vss vss sky130_fd_pr__res_high_po_2p85 l=2.83\n" in aligned
    # Idempotent
    assert align_sky130_xschem_mos_defaults(aligned) == aligned


@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice binary not installed")
def test_live_ngspice_paired_op_parity_passes_on_reordered_ports_and_catches_5pct_perturbation(
    tmp_path: Path,
) -> None:
    golden = """
.subckt leaf_stage a y vdd vss rval=2k
Rpu vdd y {rval}
Rpd y vss 1k
Rin a y 4k
.ends

.subckt top_demo in out vdd vss
X1 in mid vdd vss leaf_stage rval=2k
X2 mid out vdd vss leaf_stage rval=3k
.ends
"""
    # Xschem-style extracted netlist: **.subckt wrapper + reordered top ports + *+ continuation
    extracted_same = """
**.subckt top_demo vss out
*+ in vdd
X1 in mid vdd vss leaf_stage rval=2k
X2 mid out vdd vss leaf_stage rval=3k
**.ends

.subckt leaf_stage a y vdd vss rval=2k
Rpu vdd y {rval}
Rpd y vss 1k
Rin a y 4k
.ends
"""
    # Perturb X2's rval by 5% (3k -> 3.15k): must fail paired numerical parity
    extracted_perturbed = extracted_same.replace("rval=3k", "rval=3.15k")

    def _run_pair(ext_txt: str, tag: str):
        paired = build_paired_op_benches("top_demo", golden, ext_txt, pdk_root=None)
        g_sp = tmp_path / f"{tag}_g.sp"
        e_sp = tmp_path / f"{tag}_e.sp"
        g_log = tmp_path / f"{tag}_g.log"
        e_log = tmp_path / f"{tag}_e.log"
        g_sp.write_text(paired.golden_bench, encoding="utf-8")
        e_sp.write_text(paired.extracted_bench, encoding="utf-8")
        subprocess.run(["ngspice", "-b", "-o", str(g_log), str(g_sp)], check=True, capture_output=True)
        subprocess.run(["ngspice", "-b", "-o", str(e_log), str(e_sp)], check=True, capture_output=True)
        return compare_op_parity(
            parse_ngspice_op_metrics(g_log.read_text(encoding="utf-8")),
            parse_ngspice_op_metrics(e_log.read_text(encoding="utf-8")),
        )

    res_same = _run_pair(extracted_same, "same")
    assert res_same.ok is True, res_same.summary
    assert res_same.compared_voltages == 4
    assert res_same.compared_currents == 4
    assert res_same.max_v_err == 0.0
    assert res_same.max_i_rel_err == 0.0

    res_diff = _run_pair(extracted_perturbed, "diff")
    assert res_diff.ok is False, "5% parameter perturbation must be caught by paired OP parity"
    assert any(m.kind == "current" for m in res_diff.mismatches)


def test_select_parity_tier_matches_g5_plan() -> None:
    assert select_parity_tier("tcoil_5g", "hs_tcoil_m5m4_em") == "ac"
    assert select_parity_tier("ctle_5g", "rx_ctle_ind_6n5_pdk") == "ac"
    assert select_parity_tier("lf_5g", "lf_5g_prog_pdk") == "ac"
    assert select_parity_tier("lc_vco_5g", "vco5g_oct_div2_quad") == "tran"
    assert select_parity_tier("lc_vco_5g", "vco5g_oct_cml_latch_5g") == "op"
    assert select_parity_tier("cp_v5", "cp_5g_prog_pdk") == "op"
    assert select_parity_tier("slicer_5g", "serdes_rx_dt_slicer_5g") == "op"
    assert select_parity_tier("pfd_5g", "pfd_5g_prog_pdk") == "op"


def test_compare_ac_parity_handles_phase_wrap_and_thresholds() -> None:
    g_pts = [
        AcPoint(freq_hz=1e7, mag_db=-6.0, phase_deg=179.9),
        AcPoint(freq_hz=1e9, mag_db=-9.5, phase_deg=-45.0),
    ]
    e_ok = [
        AcPoint(freq_hz=1e7, mag_db=-6.02, phase_deg=-179.9),  # wrapped diff = 0.2 deg <= 0.5 deg
        AcPoint(freq_hz=1e9, mag_db=-9.54, phase_deg=-45.3),
    ]
    res_ok = compare_ac_parity(g_pts, e_ok)
    assert res_ok.ok is True
    assert res_ok.compared_points == 2
    assert res_ok.max_phase_deg_err == pytest.approx(0.3, abs=1e-6)

    e_bad = [
        AcPoint(freq_hz=1e7, mag_db=-6.08, phase_deg=179.9),  # 0.08 dB > 0.05 dB
        AcPoint(freq_hz=1e9, mag_db=-9.5, phase_deg=-45.0),
    ]
    res_bad = compare_ac_parity(g_pts, e_bad)
    assert res_bad.ok is False
    assert res_bad.max_mag_db_err == pytest.approx(0.08, abs=1e-6)


def test_override_subckt_instance_params_updates_and_appends_continuations() -> None:
    spice = """.subckt top ip in qp qn clkp clkn vdd vss
Xm ip in qp qn clkp clkn vdd vss vco5g_oct_cml_latch_5g
+ rlen=5.6 wc=20 wd=16 wh=14 wt=36
Xs qp qn in ip clkn clkp vdd vss vco5g_oct_cml_latch_5g params: rlen=5.6 wd=16
.ends
"""
    updated = override_subckt_instance_params(
        spice,
        "vco5g_oct_cml_latch_5g",
        {"wd": "20", "rlen": "6.4", "extra": "2"},
    )
    assert "rlen=6.4" in updated
    assert "wd=20" in updated
    assert "extra=2" in updated
    assert "rlen=5.6" not in updated
    assert "wd=16" not in updated
    assert "params:" in updated


def test_measure_tran_waveform_and_iq_phase_90deg() -> None:
    freq = 2.5e9
    times = [k * 4e-12 for k in range(1000)]  # 0 to 4 ns
    ip_vals = [0.9 + 0.3 * math.sin(2 * math.pi * freq * t) for t in times]
    qp_vals = [0.9 + 0.3 * math.sin(2 * math.pi * freq * t - math.pi / 2.0) for t in times]
    qp_shifted = [0.9 + 0.3 * math.sin(2 * math.pi * freq * t - math.radians(93.0)) for t in times]

    g_ip = measure_tran_waveform(times, ip_vals, signal="ip")
    g_qp = measure_tran_waveform(times, qp_vals, signal="qp")
    e_qp_bad = measure_tran_waveform(times, qp_shifted, signal="qp")

    assert g_ip.vpp == pytest.approx(0.6, abs=1e-3)
    assert g_ip.freq_hz == pytest.approx(freq, rel=1e-3)
    iq_deg = measure_iq_phase_deg(g_ip, g_qp)
    assert iq_deg == pytest.approx(90.0, abs=0.2)

    res_ok = compare_tran_parity({"ip": g_ip, "qp": g_qp}, {"ip": g_ip, "qp": g_qp})
    assert res_ok.ok is True
    assert res_ok.iq_phase_err_deg == pytest.approx(0.0, abs=1e-6)

    res_bad = compare_tran_parity({"ip": g_ip, "qp": g_qp}, {"ip": g_ip, "qp": e_qp_bad})
    assert res_bad.ok is False
    assert res_bad.iq_phase_err_deg is not None and res_bad.iq_phase_err_deg > 1.0


@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice binary not installed")
def test_live_ngspice_paired_ac_parity_passes_on_reordered_ports_and_catches_5pct_cap(
    tmp_path: Path,
) -> None:
    golden = """
.subckt tcoil_demo in out vss
L1 in mid 1.2n
R1 mid out 25
C1 mid vss 0.6p
C2 out vss 0.4p
.ends
"""
    extracted_same = """
**.subckt tcoil_demo vss out
*+ in
L1 in mid 1.2n
R1 mid out 25
C1 mid vss 0.6p
C2 out vss 0.4p
**.ends
"""
    extracted_perturbed = extracted_same.replace("C1 mid vss 0.6p", "C1 mid vss 0.63p")

    def _run_ac_pair(ext_txt: str, tag: str):
        paired = build_paired_ac_benches("tcoil_demo", golden, ext_txt, pdk_root=None)
        g_sp = tmp_path / f"{tag}_g_ac.sp"
        e_sp = tmp_path / f"{tag}_e_ac.sp"
        g_sp.write_text(paired.golden_bench, encoding="utf-8")
        e_sp.write_text(paired.extracted_bench, encoding="utf-8")
        subprocess.run(["ngspice", "-b", "-o", f"{tag}_g.log", g_sp.name], cwd=tmp_path, check=True, capture_output=True)
        subprocess.run(["ngspice", "-b", "-o", f"{tag}_e.log", e_sp.name], cwd=tmp_path, check=True, capture_output=True)
        return compare_ac_parity(
            parse_ngspice_ac_table((tmp_path / paired.golden_table).read_text(encoding="utf-8")),
            parse_ngspice_ac_table((tmp_path / paired.extracted_table).read_text(encoding="utf-8")),
        )

    res_same = _run_ac_pair(extracted_same, "ac_same")
    assert res_same.ok is True, res_same.summary
    assert res_same.compared_points == 61
    assert res_same.max_mag_db_err == 0.0
    assert res_same.max_phase_deg_err == 0.0

    res_diff = _run_ac_pair(extracted_perturbed, "ac_diff")
    assert res_diff.ok is False, "5% capacitance perturbation must be caught by paired AC parity"


@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice binary not installed")
def test_live_ngspice_paired_tran_and_subckt_param_override_parity(tmp_path: Path) -> None:
    golden = """
.subckt sub_rc_stage inp inn outp outn vss rval=120 cval=0.35p
R1 inp outp {rval}
C1 outp vss {cval}
R2 inn outn {rval}
C2 outn vss {cval}
.ends

.subckt top_quad_demo clkp clkn ip in qp qn vdd vss
Xm clkp clkn ip in vss sub_rc_stage rval=120 cval=0.35p
Xs ip in qp qn vss sub_rc_stage rval=120 cval=0.35p
Rbias vdd vss 10k
.ends
"""
    extracted_clean = """
**.subckt top_quad_demo vss vdd qn qp in ip clkn clkp
Xm clkp clkn ip in vss sub_rc_stage rval=120 cval=0.35p
Xs ip in qp qn vss sub_rc_stage rval=120 cval=0.35p
Rbias vdd vss 10k
**.ends

.subckt sub_rc_stage inp inn outp outn vss rval=120 cval=0.35p
R1 inp outp {rval}
C1 outp vss {cval}
R2 inn outn {rval}
C2 outn vss {cval}
.ends
"""
    # Regression simulation: hardcoded device value inside subckt matches nominal (120)
    # but ignores caller param override (280), so nominal passes while override catches it!
    extracted_shadowed = extracted_clean.replace("R1 inp outp {rval}", "R1 inp outp 120")

    def _run_tran_pair(ext_txt: str, tag: str, overrides=None):
        paired = build_paired_tran_benches(
            "top_quad_demo",
            golden,
            ext_txt,
            pdk_root=None,
            tstep="5p",
            tstop="2n",
            subckt_param_overrides=overrides,
            tag=tag,
        )
        g_sp = tmp_path / f"{tag}_g.sp"
        e_sp = tmp_path / f"{tag}_e.sp"
        g_sp.write_text(paired.golden_bench, encoding="utf-8")
        e_sp.write_text(paired.extracted_bench, encoding="utf-8")
        subprocess.run(["ngspice", "-b", "-o", f"{tag}_g.log", g_sp.name], cwd=tmp_path, check=True, capture_output=True)
        subprocess.run(["ngspice", "-b", "-o", f"{tag}_e.log", e_sp.name], cwd=tmp_path, check=True, capture_output=True)
        gt, gser = parse_ngspice_tran_table((tmp_path / paired.golden_table).read_text(encoding="utf-8"), paired.output_ports)
        et, eser = parse_ngspice_tran_table((tmp_path / paired.extracted_table).read_text(encoding="utf-8"), paired.output_ports)
        gm = {s: measure_tran_waveform(gt, gser[s], signal=s) for s in paired.output_ports}
        em = {s: measure_tran_waveform(et, eser[s], signal=s) for s in paired.output_ports}
        return compare_tran_parity(gm, em), gm, em

    res_nom, gm_nom, _ = _run_tran_pair(extracted_clean, "tr_nom")
    assert res_nom.ok is True, res_nom.summary
    assert res_nom.compared_signals == 4
    assert res_nom.max_vpp_err == 0.0
    assert res_nom.iq_phase_err_deg == pytest.approx(0.0, abs=1e-6)

    ov = {"sub_rc_stage": {"rval": "280", "cval": "0.7p"}}
    res_ov, gm_ov, _ = _run_tran_pair(extracted_clean, "tr_ov", overrides=ov)
    assert res_ov.ok is True, res_ov.summary
    # Confirm the override actually changed the physical transient amplitude in ngspice
    assert abs(gm_ov["qp"].vpp - gm_nom["qp"].vpp) > 0.05

    # Nominal passes on hardcoded 120, but param-override (rval=280) catches the broken propagation!
    res_nom_hardcoded, _, _ = _run_tran_pair(extracted_shadowed, "tr_hc_nom")
    assert res_nom_hardcoded.ok is True
    res_bad, _, _ = _run_tran_pair(extracted_shadowed, "tr_shadow", overrides=ov)
    assert res_bad.ok is False, "Hardcoded subckt param must fail param-override parity"
