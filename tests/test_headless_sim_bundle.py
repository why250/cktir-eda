"""Contract tests for Stage 1 headless ngspice + IHP SG13G2 sim bundle."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = REPO_ROOT / "docker" / "Dockerfile.headless-ngspice"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "headless-sim-bundle.yml"
INSTALLER = REPO_ROOT / "scripts" / "install_headless_sim.sh"


def test_headless_ngspice_dockerfile_contract() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "debian:12-slim" in text
    assert "--enable-osdi" in text
    assert "--enable-klu" in text
    assert "--without-x" in text
    assert "SPICE_USERINIT_DIR" in text
    assert "ngspice.real" in text


def test_headless_sim_workflow_contract() -> None:
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "cancel-in-progress: true" in wf
    assert "hpretl/iic-osic-tools:latest" in wf
    assert "/tool_metadata.yml" in wf
    assert "readelf" in wf
    assert "2, 36" in wf
    assert "sg13_lv_nmos" in wf
    assert "rhigh" in wf
    assert "headless-sim-latest" in wf
    assert "cktir-headless-ngspice-debian12-x86_64.tar.gz" in wf
    assert "cktir-pdk-sim-ihp-sg13g2.tar.gz" in wf


def test_install_headless_sim_script_syntax_and_dry_run() -> None:
    syntax = subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, text=True, check=False)
    assert syntax.returncode == 0, syntax.stderr

    help_cp = subprocess.run(["bash", str(INSTALLER), "--help"], capture_output=True, text=True, check=False)
    assert help_cp.returncode == 0, help_cp.stderr
    assert "install_headless_sim.sh" in help_cp.stdout

    dry = subprocess.run(
        ["bash", str(INSTALLER), "--dry-run", "--pdk=sg13g2", "--prefix=/tmp/test-sim"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry.returncode == 0, dry.stderr
    assert "prefix=/tmp/test-sim" in dry.stdout
    assert "cktir-headless-ngspice-debian12-x86_64.tar.gz" in dry.stdout
    assert "cktir-pdk-sim-ihp-sg13g2.tar.gz" in dry.stdout

    bad = subprocess.run(
        ["bash", str(INSTALLER), "--dry-run", "--pdk=unknown_pdk"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 2
    assert "Unsupported PDK" in bad.stderr
