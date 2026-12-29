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
        "docker.io/hpretl/iic-osic-tools:latest",
        "actions/upload-artifact@v4",
        "g5_ngspice_parity_report.json",
        "scripts/run_g5_sky130_signoff.sh",
    ):
        assert token in txt, f"Missing expected workflow entry: {token}"
