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


def check_xschem_drilldown_integrity(proj_dir: Path, top_name: str) -> list[str]:
    """Static G5 check: every referenced local <sub.sym> exists and has a matching <sub.sch> for e-key drill-down."""
    import re

    comp_re = re.compile(r"^C\s+\{([^}]+)\}")
    errors: list[str] = []
    visited: set[str] = set()
    queue = [top_name]
    while queue:
        mod = queue.pop(0)
        if mod in visited:
            continue
        visited.add(mod)
        sch_path = proj_dir / f"{mod}.sch"
        if not sch_path.exists():
            errors.append(f"Missing schematic for e-key drill-down: {sch_path.name}")
            continue
        for line in sch_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = comp_re.match(line.strip())
            if not m:
                continue
            sym = m.group(1).strip()
            if sym.startswith(("devices/", "sky130_fd_pr/", "gf180mcu_fd_pr/", "sg13g2_pr/", "cktir_")):
                continue
            sym_path = proj_dir / sym
            if not sym_path.exists():
                errors.append(f"Unbound local symbol in {sch_path.name}: {sym}")
                continue
            sub_mod = sym_path.stem
            if not (proj_dir / f"{sub_mod}.sch").exists():
                errors.append(f"Symbol {sym} in {sch_path.name} missing target schematic {sub_mod}.sch")
            else:
                queue.append(sub_mod)
    return errors


def build_g5_svg_tcl(svg_name: str, *, width: int = 1600, height: int = 1000) -> str:
    """Build headless Xschem Tcl command to zoom_full and print a static SVG preview (no GUI GIF recording)."""
    return f"xschem zoom_full center; xschem print svg {{{svg_name}}} {width} {height}; exit"


def _run_g5_headless_svg(
    proj_dir: Path,
    top_name: str,
    *,
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
) -> tuple[bool, list[str]]:
    svg_out = proj_dir / f"{top_name}.g5.svg"
    tcl = build_g5_svg_tcl(svg_out.name)
    inner = f"xschem --rcfile xschemrc -q -x --tcl {shlex.quote(tcl)} {shlex.quote(top_name + '.sch')}"
    if runtime == "native":
        env = os.environ.copy()
        env.setdefault("PDK_ROOT", pdk_root)
        res = subprocess.run(["bash", "-lc", inner], cwd=proj_dir, env=env, capture_output=True, text=True, check=False)
    else:
        cmd = build_container_cmd(proj_dir, inner, runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root)
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    issues: list[str] = []
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    if res.returncode != 0:
        issues.append(f"xschem svg rc={res.returncode}")
    if "symbol not found" in combined.lower():
        issues.append("xschem reported unbound symbol(s)")
    if not svg_out.exists() or svg_out.stat().st_size <= 4096:
        issues.append(f"blank or missing SVG: {svg_out.name}")
    else:
        svg_text = svg_out.read_text(encoding="utf-8", errors="ignore")
        if svg_text.count("<path") + svg_text.count("<line") < 20:
            issues.append(f"sparse SVG geometry (<20 primitives): {svg_out.name}")
    return (len(issues) == 0), issues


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
    ap.add_argument("--skip-g5-svg", action="store_true", help="Skip headless G5 static SVG & unbound-symbol check.")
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
        drill_errs = check_xschem_drilldown_integrity(proj_dir, design.root.name)
        g5_svg_ok: bool | None = None
        g5_issues: list[str] = list(drill_errs)
        if not args.skip_g5_svg:
            g5_svg_ok, svg_errs = _run_g5_headless_svg(
                proj_dir, design.root.name, runtime=runtime, image=args.image, ssh_target=args.ssh_target, pdk_root=args.pdk_root,
            )
            g5_issues.extend(svg_errs)
        ok = svs.equivalent and (sim_ok is not False) and (not g5_issues)
        if not ok:
            failures += 1
        report.append({
            "block": block_name,
            "svs_equivalent": svs.equivalent,
            "ngspice_ok": sim_ok,
            "g5_drilldown_ok": len(drill_errs) == 0,
            "g5_svg_ok": g5_svg_ok,
            "g5_issues": g5_issues,
            "manual_gui_cmd": f"xschem --rcfile {proj_dir / 'xschemrc'} {proj_dir / (design.root.name + '.sch')}",
            "ok": ok,
        })

    summary = {"runtime": runtime, "total": len(report), "passed": len(report) - failures, "results": report}
    print(json.dumps(summary, indent=2))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
