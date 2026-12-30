"""Contract tests for Gate G5 Stage 3 host/IIC sign-off runner and workflow_dispatch CI."""
from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VERIFY_SCRIPT = REPO_ROOT / "scripts" / "verify_serdes_native_xschem.py"
RUNNER_SCRIPT = REPO_ROOT / "scripts" / "run_g5_sky130_signoff.sh"
WORKFLOW_FILE = REPO_ROOT / ".github" / "workflows" / "g5-sky130-sim.yml"


def _load_verify_module():
    spec = importlib.util.spec_from_file_location("verify_serdes_native_xschem", VERIFY_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_verify_script_supports_corner_sim_tier_and_report_json(tmp_path: Path) -> None:
    mod = _load_verify_module()
    report_path = tmp_path / "g5_ngspice_parity_report.json"
    args = mod.parse_args(
        [
            "--blocks",
            "tcoil_5g,lc_vco_5g",
            "--sim-blocks",
            "tcoil_5g,lc_vco_5g",
            "--sim-tier",
            "tran",
            "--corner",
            "ss",
            "--report-json",
            str(report_path),
            "--lockfile-modules-only",
        ]
    )
    assert args.sim_tier == "tran"
    assert args.corner == "ss"
    assert args.report_json == report_path
    assert args.lockfile_modules_only is True


def test_run_g5_sky130_signoff_shell_syntax_and_executable() -> None:
    assert RUNNER_SCRIPT.is_file()
    mode = os.stat(RUNNER_SCRIPT).st_mode
    assert mode & stat.S_IXUSR, "run_g5_sky130_signoff.sh must be executable"
    res = subprocess.run(["bash", "-n", str(RUNNER_SCRIPT)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    txt = RUNNER_SCRIPT.read_text(encoding="utf-8")
    assert "--lockfile-modules-only" in txt
    assert "--report-json" in txt
    assert "--corner" in txt
    assert "--sim-tier" in txt
    assert "--golden-source" in txt


def test_g5_sky130_sim_workflow_is_manual_only_and_uploads_report() -> None:
    assert WORKFLOW_FILE.is_file()
    txt = WORKFLOW_FILE.read_text(encoding="utf-8")
    assert "workflow_dispatch:" in txt
    assert "\n  push:" not in txt
    assert "\n  pull_request:" not in txt
    for token in (
        "blocks:",
        "corner:",
        "sim_tier:",
        "golden_source:",
        "GOLDEN_SOURCE:",
        "docker.io/hpretl/iic-osic-tools:latest",
        "actions/upload-artifact@v4",
        "g5_ngspice_parity_report.json",
        "scripts/run_g5_sky130_signoff.sh",
    ):
        assert token in txt, f"Missing expected workflow entry: {token}"


def test_build_container_cmd_includes_ssh_keepalive() -> None:
    mod = _load_verify_module()
    cmd = mod.build_container_cmd(
        "/tmp/demo",
        "echo ok",
        runtime="podman",
        ssh_target="eda-host",
    )
    assert cmd[0] == "ssh"
    assert "BatchMode=yes" in cmd
    assert "ServerAliveInterval=15" in cmd
    assert "ServerAliveCountMax=4" in cmd
    assert "eda-host" in cmd


def test_attach_runner_diag_surfaces_missing_outputs_and_stderr(tmp_path: Path) -> None:
    mod = _load_verify_module()
    expected = (tmp_path / "a.log", tmp_path / "b.log")
    expected[0].write_text("ok", encoding="utf-8")
    out: dict[str, object] = {"ok": False, "summary": "OP PARITY FAIL"}
    res = subprocess.CompletedProcess(
        args=["ssh"],
        returncode=255,
        stdout=b"",
        stderr=b"client_loop: send disconnect: Connection reset\n",
    )
    mod._attach_runner_diag(out, res, expected)
    assert out["runner_returncode"] == 255
    assert out["missing_outputs"] == ["b.log"]
    assert "Connection reset" in str(out["runner_stderr_tail"])
    assert out["summary"] == "OP PARITY FAIL (runner rc=255)"

    clean_out: dict[str, object] = {"ok": True, "summary": "OP PARITY PASS"}
    expected[1].write_text("ok", encoding="utf-8")
    mod._attach_runner_diag(clean_out, subprocess.CompletedProcess(["ssh"], 0, b"", b""), expected)
    assert "runner_returncode" not in clean_out
    assert "missing_outputs" not in clean_out


def test_run_in_eda_env_surfaces_pull_ssh_failure(tmp_path: Path, monkeypatch) -> None:
    mod = _load_verify_module()
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "demo.sch").write_text("v {xschem version=3.4.5}\n", encoding="utf-8")
    calls: list[list[str]] = []

    def _fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        if len(calls) == 1:  # stage
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        if len(calls) == 2:  # container run
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        if len(calls) == 3:  # pull
            return subprocess.CompletedProcess(cmd, 255, b"", b"Connection reset")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")  # cleanup

    monkeypatch.setattr(mod.subprocess, "run", _fake_run)
    res = mod._run_in_eda_env(
        proj,
        "echo hi",
        runtime="podman",
        image="demo:latest",
        ssh_target="eda-host",
        pdk_root="/foss/pdks",
        pull_files=("demo.log",),
        remote_dir="/tmp/demo_pull_fail",
    )
    assert res.returncode == 255
    assert b"[pull] Connection reset" in res.stderr
    for c in calls:
        assert "ServerAliveInterval=15" in c
        assert "ServerAliveCountMax=4" in c



def test_golden_source_cli_and_resolver_tier_a_vs_tier_b(tmp_path: Path) -> None:
    import pytest

    mod = _load_verify_module()
    default_args = mod.parse_args([])
    assert default_args.golden_source == "ir"

    raw_args = mod.parse_args(["--golden-source", "raw"])
    assert raw_args.golden_source == "raw"

    proj = tmp_path / "proj"
    raw_file = tmp_path / "_combined.spice"
    ir_path, ir_align = mod._resolve_golden_netlist(
        proj, "cp_5g_prog_pdk", golden_source="ir", raw_golden_path=raw_file, pdk_root="/foss/pdks",
    )
    assert ir_path == proj / "cp_5g_prog_pdk.spice"
    assert ir_align is True

    raw_path, raw_align = mod._resolve_golden_netlist(
        proj, "cp_5g_prog_pdk", golden_source="raw", raw_golden_path=raw_file, pdk_root="/foss/pdks",
    )
    assert raw_path == raw_file
    assert raw_align is False

    with pytest.raises(ValueError, match="raw_golden_path"):
        mod._resolve_golden_netlist(
            proj, "cp_5g_prog_pdk", golden_source="raw", raw_golden_path=None, pdk_root="/foss/pdks",
        )


def test_tier_b_raw_golden_catches_frontend_common_mode_drift_live_ngspice(tmp_path: Path) -> None:
    import shutil

    import pytest

    from cktir_eda.ngspice_parity import (
        build_paired_op_benches,
        compare_op_parity,
        parse_ngspice_op_metrics,
    )

    ngspice = shutil.which("ngspice")
    if not ngspice:
        pytest.skip("ngspice binary not installed in environment")

    # Unmodified upstream raw source with a single-device wrapper subcircuit (R=1k).
    raw_upstream = """
.subckt unit_res a b params: rval=1k
R0 a b {rval}
.ends unit_res

.subckt div_top vdd out vss
X1 vdd out unit_res rval=1k
X2 out vss unit_res rval=1k
.ends div_top
"""
    # Simulated front-end import/inlining bug that drifted R1 from 1k -> 2k in BOTH IR Golden and Xschem Extracted.
    drifted_ir_and_extracted = """
.subckt div_top vdd out vss
R1 vdd out 2k
R2 out vss 1k
.ends div_top
"""
    # Faithful Xschem extraction with no front-end drift (R1=1k, R2=1k).
    faithful_extracted = """
.subckt div_top vdd out vss
R1 vdd out 1k
R2 out vss 1k
.ends div_top
"""

    def _run_pair(golden_txt: str, ext_txt: str, tag: str):
        paired = build_paired_op_benches(
            "div_top", golden_txt, ext_txt, pdk_root="", align_sky130_mos_defaults=False,
        )
        g_tb, e_tb = tmp_path / f"{tag}_g.sp", tmp_path / f"{tag}_e.sp"
        g_log, e_log = tmp_path / f"{tag}_g.log", tmp_path / f"{tag}_e.log"
        g_tb.write_text(paired.golden_bench, encoding="utf-8")
        e_tb.write_text(paired.extracted_bench, encoding="utf-8")
        subprocess.run([ngspice, "-b", "-o", str(g_log), str(g_tb)], check=False)
        subprocess.run([ngspice, "-b", "-o", str(e_log), str(e_tb)], check=False)
        return compare_op_parity(
            parse_ngspice_op_metrics(g_log.read_text(encoding="utf-8", errors="replace")),
            parse_ngspice_op_metrics(e_log.read_text(encoding="utf-8", errors="replace")),
        )

    # Tier A (IR vs Extracted) suffers common-mode blind spot when front-end drifted both sides.
    tier_a_drifted = _run_pair(drifted_ir_and_extracted, drifted_ir_and_extracted, "tier_a_drift")
    assert tier_a_drifted.ok is True

    # Tier B (Raw Upstream vs Extracted) catches the front-end drift immediately.
    tier_b_drifted = _run_pair(raw_upstream, drifted_ir_and_extracted, "tier_b_drift")
    assert tier_b_drifted.ok is False
    assert tier_b_drifted.max_i_rel_err > 0.1

    # Tier B passes cleanly when extraction is faithful to unmodified upstream raw SPICE.
    tier_b_clean = _run_pair(raw_upstream, faithful_extracted, "tier_b_clean")
    assert tier_b_clean.ok is True
    assert tier_b_clean.max_v_err == 0.0
    assert tier_b_clean.max_i_rel_err < 1e-6
