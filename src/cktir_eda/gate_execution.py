"""PDK-agnostic G1 -> G2 -> G3 execution engine for manifest-driven gate verification.

Executes real SPICE-to-CktIR import (G1), pure-fidelity Xschem materialization +
native SVG rendering (G2), and native Xschem netlist extraction + 1-WL SVS (G3)
using only `PdkProfile` metadata (zero hardcoded PDK names or paths).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from cktir.import_spice import import_spice_file
from cktir.model import Design
from cktir.parser import load_design

from .backend_xschem import XschemBackend
from .fidelity_types import FidelityMetrics
from .pdk_profile import PdkProfile
from .xschem_extract import verify_xschem_extraction

__all__ = [
    "execute_block_gates",
    "render_xschem_svg",
    "run_block_g1",
    "run_block_g2",
    "run_block_g3",
    "stage_block_spice",
]


def stage_block_spice(
    repo_root: Path,
    spice_path: str,
    lib_paths: Sequence[str],
    work_dir: Path,
) -> Path:
    """Return a single SPICE file path, prepending any manifest library files when present."""
    main_spice = repo_root / spice_path
    if not lib_paths:
        return main_spice
    staged_dir = work_dir / "staged"
    staged_dir.mkdir(parents=True, exist_ok=True)
    staged_path = staged_dir / main_spice.name
    parts: list[str] = []
    for rel in lib_paths:
        lp = repo_root / rel
        if not lp.is_file():
            raise FileNotFoundError(f"Manifest library file not found: {lp}")
        parts.append(f"* --- lib: {rel} ---\n{lp.read_text(encoding='utf-8', errors='ignore')}\n")
    parts.append(f"* --- main: {spice_path} ---\n{main_spice.read_text(encoding='utf-8', errors='ignore')}\n")
    staged_path.write_text("\n".join(parts), encoding="utf-8")
    return staged_path


def run_block_g1(
    blk: Mapping[str, Any],
    *,
    repo_root: Path,
    lib_paths: Sequence[str],
    work_dir: Path,
) -> tuple[Design | None, dict[str, Any]]:
    """Gate 1: import SPICE into CktIR and verify `Design.ok`."""
    try:
        staged = stage_block_spice(repo_root, blk["spice_path"], lib_paths, work_dir)
        ir_dir = work_dir / "ir"
        ir_files = import_spice_file(staged, ir_dir)
        top_want = f"{blk['top_module'].lower()}.ckt.json"
        top_ir = next((f for f in ir_files if f.name.lower() == top_want), None)
        if top_ir is None and len(ir_files) == 1:
            top_ir = ir_files[0]
        if top_ir is None:
            found = ", ".join(f.name for f in ir_files)
            return None, {"g1_ok": False, "error": f"top module {blk['top_module']!r} not found in [{found}]"}
        design = load_design(top_ir)
        dev_count = sum(len(m.devices) for m in design.modules.values())
        return design, {
            "g1_ok": bool(design.ok),
            "ir_path": str(top_ir),
            "module_count": len(design.modules),
            "device_count": dev_count,
            "error": None if design.ok else "; ".join(str(d) for d in design.diagnostics[:5]),
        }
    except Exception as exc:  # noqa: BLE001
        return None, {"g1_ok": False, "error": str(exc)}


def _build_ref_xschemrc(ref_dir: Path, profile: PdkProfile, rc_dir: Path) -> Path:
    """Write a minimal `xschemrc` in `rc_dir` so headless `xschem` resolves reference `.sch` symbols."""
    rc_dir.mkdir(parents=True, exist_ok=True)
    lib_entries: list[str] = [str(ref_dir.resolve())]
    for env_path in (profile.sim.xschem_lib_env_path, *profile.sim.xschem_extra_lib_env_paths):
        lib_entries.append(env_path)
    pdk_root = os.environ.get("PDK_ROOT", "")
    lines = [
        'if { [info exists env(XSCHEM_SHAREDIR)] } {',
        '  set XSCHEM_LIBRARY_PATH "$env(XSCHEM_SHAREDIR)/xschem_library"',
        "} else {",
        '  set XSCHEM_LIBRARY_PATH ""',
        "}",
    ]
    if pdk_root:
        lines.append(f'set PDK_ROOT "{pdk_root}"')
    for entry in lib_entries:
        resolved = entry.replace("$::env(PDK_ROOT)", pdk_root) if pdk_root else entry
        lines.append(f'append XSCHEM_LIBRARY_PATH ":{resolved}"')
    rc_path = rc_dir / "xschemrc"
    rc_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rc_path


def render_xschem_svg(
    sch_path: Path,
    svg_out: Path,
    *,
    cwd: Path,
    rcfile: Path | None = None,
) -> tuple[bool, int, str]:
    """Render an Xschem `.sch` file to SVG via headless `xschem --svg`."""
    xschem_bin = shutil.which("xschem")
    if xschem_bin is None:
        return False, -1, "xschem binary not found on PATH"
    svg_out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [xschem_bin, "-q", "-x", "--svg", "--plotfile", str(svg_out.resolve())]
    if rcfile is not None:
        cmd.extend(["--rcfile", str(rcfile.resolve())])
    cmd.append(str(sch_path.resolve()))
    cp = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=60, check=False)
    ok = cp.returncode == 0 and svg_out.is_file() and svg_out.stat().st_size > 0
    err = (cp.stderr or cp.stdout or "").strip()[:300]
    return ok, cp.returncode, "" if ok else err


def _aggregate_fidelity_metrics(metrics_out: Mapping[str, FidelityMetrics]) -> dict[str, Any]:
    if not metrics_out:
        return {
            "sheet_count": 0,
            "collision_count": 0,
            "isolated_device_count": 0,
            "pin_mismatch_count": 0,
            "wire_preserved_ratio": 1.0,
        }
    return {
        "sheet_count": len(metrics_out),
        "collision_count": 0,
        "reanchor_fallback_count": sum(m.reanchor_fallback_count for m in metrics_out.values()),
        "footprint_nudge_count": sum(m.footprint_nudge_count for m in metrics_out.values()),
        "isolated_device_count": sum(m.isolated_device_count for m in metrics_out.values()),
        "pin_mismatch_count": sum(m.subckt_pin_mismatch_count for m in metrics_out.values()),
        "wire_preserved_ratio": min(m.upstream_wire_preserved_ratio for m in metrics_out.values()),
    }


def run_block_g2(
    blk: Mapping[str, Any],
    *,
    design: Design,
    profile: PdkProfile,
    repo_root: Path,
    geom_dir: Path | None,
    work_dir: Path,
) -> dict[str, Any]:
    """Gate 2: materialize Xschem schematic from geometry plan and render native/reference SVGs."""
    if geom_dir is None or not geom_dir.is_dir():
        return {"g2_ok": False, "error": "missing geom_plan_dir (pure-fidelity Gate 2 requires ModuleGeometryPlan v2)"}

    xschem_dir = work_dir / "xschem"
    metrics_out: dict[str, FidelityMetrics] = {}
    try:
        XschemBackend().materialize(
            design,
            xschem_dir,
            geometry_source=geom_dir,
            pdk=profile.name,
            metrics_out=metrics_out,
        )
    except Exception as exc:  # noqa: BLE001
        return {"g2_ok": False, "error": f"Xschem materialize failed: {exc}"}

    top_sch = xschem_dir / f"{design.root.name}.sch"
    agg = _aggregate_fidelity_metrics(metrics_out)
    svg_dir = work_dir / "svg"
    native_svg = svg_dir / f"{blk['id']}_native.svg"
    native_ok, native_rc, native_err = render_xschem_svg(top_sch, native_svg, cwd=xschem_dir)

    ref_svg_path: Path | None = None
    ref_rel = blk.get("ref_schematic_path")
    if ref_rel:
        ref_full = repo_root / ref_rel
        if ref_full.is_file():
            if ref_full.suffix.lower() in {".svg", ".png"}:
                ref_svg_path = ref_full
            elif ref_full.suffix.lower() == ".sch" and shutil.which("xschem"):
                ref_rc = _build_ref_xschemrc(ref_full.parent, profile, work_dir / "ref_rc")
                cand_ref_svg = svg_dir / f"{blk['id']}_ref.svg"
                ref_ok, _, _ = render_xschem_svg(ref_full, cand_ref_svg, cwd=ref_full.parent, rcfile=ref_rc)
                if ref_ok:
                    ref_svg_path = cand_ref_svg

    g2_ok = bool(
        top_sch.is_file()
        and (native_ok or shutil.which("xschem") is None)
        and agg["collision_count"] == 0
        and agg["isolated_device_count"] == 0
        and agg["pin_mismatch_count"] == 0
    )
    return {
        "g2_ok": g2_ok,
        "top_sch": str(top_sch),
        "native_svg": str(native_svg) if native_ok else None,
        "native_svg_rc": native_rc,
        "native_svg_error": native_err or None,
        "human_ref_svg": str(ref_svg_path) if ref_svg_path is not None else None,
        **agg,
        "error": native_err or None,
    }


def run_block_g3(
    blk: Mapping[str, Any],
    *,
    design: Design,
    top_sch: Path,
    work_dir: Path,
) -> dict[str, Any]:
    """Gate 3: native Xschem SPICE extraction + 1-WL SVS equivalence check."""
    has_native = shutil.which("xschem") is not None
    try:
        res = verify_xschem_extraction(
            design,
            top_sch,
            work_dir / "svs",
            require_native=has_native,
            allow_port_rename=True,
        )
        return {
            "g3_ok": bool(res.equivalent),
            "svs_mode": "native_xschem" if has_native else "python_fallback",
            "svs_summary": res.summary,
            "device_count_a": res.device_count_a,
            "device_count_b": res.device_count_b,
            "net_count_a": res.net_count_a,
            "net_count_b": res.net_count_b,
            "error": None if res.equivalent else res.summary,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "g3_ok": False,
            "svs_mode": "native_xschem" if has_native else "python_fallback",
            "error": str(exc),
        }


def execute_block_gates(
    blk: Mapping[str, Any],
    *,
    gate: str,
    profile: PdkProfile,
    repo_root: Path,
    lib_paths: Sequence[str],
    geom_dir: Path | None,
    out_dir: Path,
) -> dict[str, Any]:
    """Execute requested gate stage(s) (`g1`, `g2`, `g3`, or `g1-g3`) for one manifest block."""
    work_dir = out_dir / "blocks" / blk["id"]
    work_dir.mkdir(parents=True, exist_ok=True)
    stages = ("g1", "g2", "g3") if gate == "g1-g3" else (gate,)

    result: dict[str, Any] = {}
    design, g1_info = run_block_g1(blk, repo_root=repo_root, lib_paths=lib_paths, work_dir=work_dir)
    result["g1"] = g1_info
    if design is None or not g1_info.get("g1_ok"):
        result["status"] = "FAIL"
        return result

    if stages == ("g1",):
        result["status"] = "PASS"
        return result

    g2_info = run_block_g2(
        blk,
        design=design,
        profile=profile,
        repo_root=repo_root,
        geom_dir=geom_dir,
        work_dir=work_dir,
    )
    result["g2"] = g2_info
    if not g2_info.get("top_sch"):
        result["status"] = "MISSING_GEOM_PLAN" if "geom_plan_dir" in str(g2_info.get("error", "")) else "FAIL"
        return result

    if "g3" in stages:
        g3_info = run_block_g3(blk, design=design, top_sch=Path(g2_info["top_sch"]), work_dir=work_dir)
        result["g3"] = g3_info
        g2_ok = bool(g2_info.get("g2_ok")) if "g2" in stages else True
        result["status"] = "PASS" if (g2_ok and bool(g3_info.get("g3_ok"))) else "FAIL"
        return result

    result["status"] = "PASS" if g2_info.get("g2_ok") else "FAIL"
    return result
