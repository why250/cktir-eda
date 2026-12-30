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
            "--golden-mode",
            "raw",
            "--corner",
            "ss",
            "--report-json",
            str(report_path),
            "--lockfile-modules-only",
        ]
    )
    assert args.sim_tier == "tran"
    assert args.golden_mode == "raw"
    assert args.corner == "ss"
    assert args.report_json == report_path
    assert args.lockfile_modules_only is True
    assert args.align_sky130_mos_defaults is None

    args_on = mod.parse_args(["--golden-mode", "raw", "--align-sky130-mos-defaults"])
    assert args_on.align_sky130_mos_defaults is True
    args_off = mod.parse_args(["--golden-mode", "ir", "--no-align-sky130-mos-defaults"])
    assert args_off.align_sky130_mos_defaults is False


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
        "golden_mode:",
        "align_sky130_mos_defaults:",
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

