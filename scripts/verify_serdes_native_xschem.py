#!/usr/bin/env python3
"""Live Phase 1 Gate G4 verifier: real `xschem -n -s -q` extraction (1-WL SVS) & `ngspice-47` parity on serdes_sky130.

Runs natively when `xschem` / `ngspice` are on PATH, or inside `docker.io/hpretl/iic-osic-tools:latest`
(via `docker` or `podman`, optionally over `CKTIR_OPEN_EDA_SSH`). Zero private hostnames or credentials.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cktir.import_spice import import_spice_file
from cktir.parser import load_design
from cktir.svs import check_svs

from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.xschem_extract import _norm_design_for_xschem_svs

DEFAULT_IMAGE = "docker.io/hpretl/iic-osic-tools:latest"
DEFAULT_SERDES_BLOCKS: tuple[str, ...] = (
    "ctle_5g",
    "slicer_5g",
    "cp_v5",
    "lc_vco_5g",
    "pfd_5g",
    "lpf_5g",
    "div2_cml",
    "mux_2to1",
    "demux_1to2",
    "tx_drv_5g",
    "bias_gen",
    "serdes_top",
)
DEFAULT_SIM_BLOCKS: tuple[str, ...] = ("ctle_5g", "slicer_5g", "cp_v5")


def build_container_cmd(
    work_dir: Path,
    inner_bash: str,
    *,
    runtime: str = "podman",
    image: str = DEFAULT_IMAGE,
    ssh_target: str | None = None,
    pdk_root: str = "/foss/pdks",
) -> list[str]:
    """Build parameterized container (or SSH-wrapped container) command for iic-osic-tools."""
    base = [
        runtime,
        "run",
        "--rm",
        *(["--security-opt", "label=disable", "--userns=keep-id"] if runtime == "podman" else []),
        "-e",
        f"PDK_ROOT={pdk_root}",
        "-v",
        f"{work_dir.resolve()}:/work",
        "--workdir",
        "/work",
        image,
        "--skip",
        "bash",
        "-lc",
        inner_bash,
    ]
    if ssh_target:
        return ["ssh", ssh_target, " ".join(shlex.quote(tok) for tok in base)]
    return base


def _discover_spice_blocks(serdes_repo: Path, requested: list[str]) -> list[tuple[str, Path]]:
    candidates = sorted(
        p for p in serdes_repo.rglob("*")
        if p.is_file() and p.suffix.lower() in {".spice", ".sp", ".cir", ".ckt"} and ".git" not in p.parts
    )
    by_stem = {p.stem.lower(): p for p in candidates}
    if requested == ["all"]:
        found = [(b, by_stem[b]) for b in DEFAULT_SERDES_BLOCKS if b in by_stem]
        return found if found else [(p.stem, p) for p in candidates[:12]]
    return [(b, by_stem[b.lower()]) for b in requested if b.lower() in by_stem]


def _run_xschem_extract(
    proj_dir: Path,
    top_name: str,
    *,
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
) -> Path:
    net_out = proj_dir / f"{top_name}.xschem.spice"
    inner = f"xschem -n -s -q --rcfile xschemrc -o . -N {shlex.quote(net_out.name)} {shlex.quote(top_name + '.sch')}"
    if runtime == "native":
        env = os.environ.copy()
        env.setdefault("PDK_ROOT", pdk_root)
        subprocess.run(["bash", "-lc", inner], cwd=proj_dir, env=env, check=True)
    else:
        cmd = build_container_cmd(proj_dir, inner, runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root)
        subprocess.run(cmd, check=True)
    if not net_out.exists():
        raise RuntimeError(f"Xschem extraction did not produce {net_out}")
    return net_out


def _run_ngspice_op_check(
    netlist_path: Path,
    *,
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
) -> bool:
    log_name = f"{netlist_path.stem}.ngspice.log"
    inner = f"ngspice -b -o {shlex.quote(log_name)} {shlex.quote(netlist_path.name)}"
    if runtime == "native":
        env = os.environ.copy()
        env.setdefault("PDK_ROOT", pdk_root)
        res = subprocess.run(["bash", "-lc", inner], cwd=netlist_path.parent, env=env, check=False)
    else:
        cmd = build_container_cmd(netlist_path.parent, inner, runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root)
        res = subprocess.run(cmd, check=False)
    return res.returncode == 0


def _detect_runtime(preferred: str | None) -> str:
    if preferred:
        return preferred
    if shutil.which("xschem"):
        return "native"
    if shutil.which("podman"):
        return "podman"
    if shutil.which("docker"):
        return "docker"
    return "podman"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Verify serdes_sky130 native xschem -n -s -q extraction & ngspice-47 parity.")
    ap.add_argument("--serdes-repo", type=Path, default=Path("../serdes_sky130"), help="Path to why250/serdes_sky130 clone.")
    ap.add_argument("--blocks", default="all", help="Comma-separated block names or 'all'.")
    ap.add_argument("--sim-blocks", default=",".join(DEFAULT_SIM_BLOCKS), help="Comma-separated blocks for ngspice-47 parity.")
    ap.add_argument("--runtime", choices=["native", "docker", "podman"], default=None, help="Execution runtime override.")
    ap.add_argument("--image", default=DEFAULT_IMAGE, help="Container image for iic-osic-tools.")
    ap.add_argument("--ssh-target", default=os.environ.get("CKTIR_OPEN_EDA_SSH"), help="Optional SSH host (defaults to $CKTIR_OPEN_EDA_SSH).")
    ap.add_argument("--pdk-root", default=os.environ.get("PDK_ROOT", "/foss/pdks"), help="PDK_ROOT path inside runtime.")
    ap.add_argument("--out-dir", type=Path, default=None, help="Optional persistent output directory.")
    ap.add_argument("--list-blocks", action="store_true", help="Print default SerDes block targets and exit.")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.list_blocks:
        print(json.dumps({"blocks": list(DEFAULT_SERDES_BLOCKS), "sim_blocks": list(DEFAULT_SIM_BLOCKS)}, indent=2))
        return 0
    if not args.serdes_repo.exists():
        print(f"ERROR: serdes repo not found at {args.serdes_repo}", file=sys.stderr)
        return 2

    requested = ["all"] if args.blocks.strip().lower() == "all" else [b.strip() for b in args.blocks.split(",") if b.strip()]
    sim_set = {b.strip().lower() for b in args.sim_blocks.split(",") if b.strip()}
    blocks = _discover_spice_blocks(args.serdes_repo, requested)
    if not blocks:
        print(f"ERROR: no matching SPICE blocks found under {args.serdes_repo}", file=sys.stderr)
        return 2

    runtime = _detect_runtime(args.runtime)
    work_root = args.out_dir or Path(tempfile.mkdtemp(prefix="cktir_serdes_g4_"))
    work_root.mkdir(parents=True, exist_ok=True)
    backend = XschemBackend()
    report: list[dict[str, object]] = []
    failures = 0

    for block_name, sp_path in blocks:
        bdir = work_root / block_name
        imp_dir, proj_dir, reimp_dir = bdir / "ir", bdir / "xschem", bdir / "reimp"
        imp_files = import_spice_file(sp_path, imp_dir)
        design = load_design(imp_files[0])
        backend.materialize(design, proj_dir, pdk="sky130")
        ext_net = _run_xschem_extract(
            proj_dir, design.root.name, runtime=runtime, image=args.image, ssh_target=args.ssh_target, pdk_root=args.pdk_root,
        )
        reimp_files = import_spice_file(ext_net, reimp_dir)
        reimp_design = load_design(reimp_files[0])
        svs = check_svs(_norm_design_for_xschem_svs(design, native_lvs=True), _norm_design_for_xschem_svs(reimp_design, native_lvs=True), allow_port_rename=True)
        sim_ok: bool | None = None
        if block_name.lower() in sim_set:
            sim_ok = _run_ngspice_op_check(ext_net, runtime=runtime, image=args.image, ssh_target=args.ssh_target, pdk_root=args.pdk_root)
        ok = svs.equivalent and (sim_ok is not False)
        if not ok:
            failures += 1
        report.append({"block": block_name, "svs_equivalent": svs.equivalent, "ngspice_ok": sim_ok, "ok": ok})

    summary = {"runtime": runtime, "total": len(report), "passed": len(report) - failures, "results": report}
    print(json.dumps(summary, indent=2))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
