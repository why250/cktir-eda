"""Unit and live-ngspice tests for Gate G5 Stage 1 paired DC .op numerical parity."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from cktir_eda.ngspice_parity import (
    OpMetrics,
    build_op_testbench,
    build_paired_op_benches,
    compare_op_parity,
    extract_subckt_ports,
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
