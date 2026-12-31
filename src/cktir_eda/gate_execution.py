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

from cktir.backend import SpiceBackend
from cktir.import_spice import import_spice_file
from cktir.model import Design
from cktir.parser import load_design

from .backend_xschem import XschemBackend
from .fidelity_types import FidelityMetrics
from .ngspice_ac_parity import build_paired_ac_benches, compare_ac_parity, parse_ngspice_ac_table
from .ngspice_dynamic_parity import (
    build_paired_tran_benches,
    compare_tran_parity,
    measure_tran_waveform,
    parse_ngspice_tran_table,
)
from .ngspice_parity import build_paired_op_benches, compare_op_parity, parse_ngspice_op_metrics
from .pdk_profile import PdkProfile, render_pdk_lib_directive
from .xschem_extract import _extract_xschem_sch_design, verify_xschem_extraction

__all__ = [
    "execute_block_gates",
    "render_xschem_svg",
    "run_block_g1",
    "run_block_g2",
    "run_block_g3",
    "run_block_g4",
    "select_g4_analysis_mode",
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




def select_g4_analysis_mode(business_tb_spec: str | None) -> str:
    """Infer G4 ngspice parity analysis mode (`op`, `ac`, or `tran`) from `business_tb_spec`."""
    spec = (business_tb_spec or "").strip().lower()
    if ":ac" in spec or spec.startswith("ac_") or "_ac" in spec:
        return "ac"
    if ":tran" in spec or "tran_" in spec or spec.endswith("tran"):
        return "tran"
    return "op"


def _design_uses_pdk_models(design: Design, profile: PdkProfile) -> bool:
    for mod in design.modules.values():
        for dev in mod.devices.values():
            md = profile.effective_model(dev)
            if md and profile.matches_model(md):
                return True
    return False


def _resolve_pdk_model_path(profile: PdkProfile, pdk_root: str | None, corner: str) -> Path | None:
    if not pdk_root:
        return None
    directive = render_pdk_lib_directive(pdk_root, corner=corner, pdk=profile.name)
    tokens = directive.split()
    if len(tokens) >= 2:
        return Path(tokens[1].strip("'\""))
    return None


def _extract_sim_spice_from_sch(top_sch: Path, design: Design, work_dir: Path) -> str:
    """Extract an ngspice-ready SPICE netlist from `top_sch` (native xschem when available)."""
    xschem_bin = shutil.which("xschem")
    if xschem_bin is not None:
        ext_dir = work_dir / "g4" / "extracted"
        ext_dir.mkdir(parents=True, exist_ok=True)
        cmd = [xschem_bin, "-n", "-q", "-x", "-o", str(ext_dir), str(top_sch.resolve())]
        cp = subprocess.run(cmd, cwd=str(top_sch.resolve().parent), capture_output=True, text=True, timeout=60, check=False)
        spice_files = sorted(ext_dir.glob("*.spice")) + sorted(ext_dir.glob("*.sp"))
        if cp.returncode in (0, 10) and spice_files:
            return spice_files[0].read_text(encoding="utf-8", errors="ignore")
    reimp = _extract_xschem_sch_design(top_sch, design.root.name, module_params=design.root.params)
    return SpiceBackend().emit_netlist(reimp)


def _run_ngspice_batch(ngspice_bin: str, cir_path: Path, cwd: Path) -> tuple[int, str]:
    cp = subprocess.run(
        [ngspice_bin, "-b", str(cir_path.resolve())],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    return cp.returncode, (cp.stdout or "") + "\n" + (cp.stderr or "")


def _extract_top_level_model_cards(spice_text: str) -> list[str]:
    """Extract file-scope `.model` cards (with `+` continuations) outside `.subckt` blocks."""
    cards: list[str] = []
    depth = 0
    cur: list[str] | None = None
    for raw in spice_text.splitlines():
        s = raw.strip()
        if not s or s.startswith("*"):
            continue
        low = s.lower()
        if cur is not None:
            if s.startswith("+"):
                cur.append(raw)
                continue
            cards.append("\n".join(cur))
            cur = None
        if low.startswith(".subckt"):
            depth += 1
        elif low.startswith(".ends"):
            depth = max(0, depth - 1)
        elif depth == 0 and low.startswith(".model"):
            cur = [raw]
    if cur is not None:
        cards.append("\n".join(cur))
    return cards


def _prepend_missing_models(spice_text: str, model_cards: Sequence[str]) -> str:
    """Prepend top-level `.model` cards absent from *spice_text*."""
    if not model_cards:
        return spice_text
    existing: set[str] = set()
    for raw in spice_text.splitlines():
        parts = raw.strip().split()
        if len(parts) >= 2 and parts[0].lower() == ".model":
            existing.add(parts[1].lower())
    missing: list[str] = []
    for card in model_cards:
        parts = card.strip().split()
        mname = parts[1].lower() if len(parts) >= 2 else ""
        if mname and mname not in existing:
            missing.append(card)
            existing.add(mname)
    if not missing:
        return spice_text
    return "\n".join(missing) + "\n" + spice_text


def run_block_g4(
    blk: Mapping[str, Any],
    *,
    design: Design,
    profile: PdkProfile,
    repo_root: Path,
    lib_paths: Sequence[str],
    top_sch: Path | None,
    work_dir: Path,
    golden_mode: str = "ir",
    corners: Sequence[str] = ("tt",),
) -> dict[str, Any]:
    """Gate 4: multi-corner ngspice numerical parity (Tier A `ir` or Tier B `raw` golden)."""
    mode = select_g4_analysis_mode(blk.get("business_tb_spec"))
    ngspice_bin = shutil.which("ngspice")
    if ngspice_bin is None:
        return {"g4_ok": False, "status": "MISSING_NGSPICE", "analysis_mode": mode, "error": "ngspice binary not found on PATH"}
    if top_sch is None or not top_sch.is_file():
        return {"g4_ok": False, "status": "MISSING_SCHEMATIC", "analysis_mode": mode, "error": "Gate 2 schematic required before Gate 4"}

    needs_pdk = _design_uses_pdk_models(design, profile)
    pdk_root = os.environ.get("PDK_ROOT") or None
    if needs_pdk:
        probe = _resolve_pdk_model_path(profile, pdk_root, corners[0] if corners else "tt")
        if probe is None or not probe.is_file():
            return {
                "g4_ok": False,
                "status": "MISSING_PDK_MODELS",
                "analysis_mode": mode,
                "pdk_root": pdk_root,
                "expected_model_lib": str(probe) if probe else profile.sim.default_lib_directive,
                "error": (
                    f"Full PDK ngspice models not found for {profile.name}; "
                    "run --gate g4 on a full-PDK host or IIC container (e.g. g5-*.yml)."
                ),
            }
    sim_pdk_root = pdk_root if needs_pdk else None

    staged = stage_block_spice(repo_root, blk["spice_path"], lib_paths, work_dir)
    staged_spice = staged.read_text(encoding="utf-8", errors="ignore")
    top_models = _extract_top_level_model_cards(staged_spice)
    if golden_mode == "raw":
        golden_spice = staged_spice
    else:
        golden_spice = _prepend_missing_models(SpiceBackend().emit_netlist(design), top_models)

    extracted_spice = _prepend_missing_models(
        _extract_sim_spice_from_sch(top_sch, design, work_dir),
        top_models,
    )
    top_name = design.root.name
    fallback_ports = list(design.root.ports.keys())
    corner_results: dict[str, dict[str, Any]] = {}

    for corner in corners:
        cdir = work_dir / "g4" / corner
        cdir.mkdir(parents=True, exist_ok=True)
        try:
            if mode == "ac":
                benches = build_paired_ac_benches(
                    top_name, golden_spice, extracted_spice,
                    pdk_root=sim_pdk_root, corner=corner, pdk=profile.name if needs_pdk else None,
                    fallback_ports=fallback_ports,
                )
                g_cir, e_cir = cdir / "golden_ac.cir", cdir / "extracted_ac.cir"
                g_cir.write_text(benches.golden_bench, encoding="utf-8")
                e_cir.write_text(benches.extracted_bench, encoding="utf-8")
                _run_ngspice_batch(ngspice_bin, g_cir, cdir)
                _run_ngspice_batch(ngspice_bin, e_cir, cdir)
                g_tbl, e_tbl = cdir / benches.golden_table, cdir / benches.extracted_table
                g_pts = parse_ngspice_ac_table(g_tbl.read_text(encoding="utf-8")) if g_tbl.is_file() else []
                e_pts = parse_ngspice_ac_table(e_tbl.read_text(encoding="utf-8")) if e_tbl.is_file() else []
                res = compare_ac_parity(g_pts, e_pts)
                corner_results[corner] = {"ok": res.ok, "summary": res.summary, "max_mag_db_err": res.max_mag_db_err, "max_phase_deg_err": res.max_phase_deg_err}
            elif mode == "tran":
                benches = build_paired_tran_benches(
                    top_name, golden_spice, extracted_spice,
                    pdk_root=sim_pdk_root, corner=corner, pdk=profile.name if needs_pdk else None,
                    fallback_ports=fallback_ports,
                )
                g_cir, e_cir = cdir / "golden_tran.cir", cdir / "extracted_tran.cir"
                g_cir.write_text(benches.golden_bench, encoding="utf-8")
                e_cir.write_text(benches.extracted_bench, encoding="utf-8")
                _run_ngspice_batch(ngspice_bin, g_cir, cdir)
                _run_ngspice_batch(ngspice_bin, e_cir, cdir)
                g_tbl, e_tbl = cdir / benches.golden_table, cdir / benches.extracted_table
                g_t, g_cols = parse_ngspice_tran_table(g_tbl.read_text(encoding="utf-8"), benches.output_ports) if g_tbl.is_file() else ([], {})
                e_t, e_cols = parse_ngspice_tran_table(e_tbl.read_text(encoding="utf-8"), benches.output_ports) if e_tbl.is_file() else ([], {})
                g_m = {k: measure_tran_waveform(g_t, v) for k, v in g_cols.items()}
                e_m = {k: measure_tran_waveform(e_t, v) for k, v in e_cols.items()}
                res = compare_tran_parity(g_m, e_m)
                corner_results[corner] = {"ok": res.ok, "summary": res.summary, "max_vpp_err": res.max_vpp_err}
            else:
                benches = build_paired_op_benches(
                    top_name, golden_spice, extracted_spice,
                    pdk_root=sim_pdk_root, corner=corner, pdk=profile.name if needs_pdk else None,
                    fallback_ports=fallback_ports,
                )
                g_cir, e_cir = cdir / "golden_op.cir", cdir / "extracted_op.cir"
                g_cir.write_text(benches.golden_bench, encoding="utf-8")
                e_cir.write_text(benches.extracted_bench, encoding="utf-8")
                _, g_log = _run_ngspice_batch(ngspice_bin, g_cir, cdir)
                _, e_log = _run_ngspice_batch(ngspice_bin, e_cir, cdir)
                res = compare_op_parity(parse_ngspice_op_metrics(g_log), parse_ngspice_op_metrics(e_log))
                corner_results[corner] = {"ok": res.ok, "summary": res.summary, "max_v_err": res.max_v_err}
        except Exception as exc:  # noqa: BLE001
            corner_results[corner] = {"ok": False, "summary": f"ERROR: {exc}"}

    all_ok = bool(corner_results) and all(c["ok"] for c in corner_results.values())
    return {
        "g4_ok": all_ok,
        "status": "PASS" if all_ok else "FAIL",
        "analysis_mode": mode,
        "golden_mode": golden_mode,
        "uses_pdk_models": needs_pdk,
        "corners": corner_results,
        "error": None if all_ok else "; ".join(f"{k}: {v['summary']}" for k, v in corner_results.items() if not v["ok"]),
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
    golden_mode: str = "ir",
    corners: Sequence[str] = ("tt",),
) -> dict[str, Any]:
    """Execute requested gate stage(s) (`g1`, `g2`, `g3`, `g4`, `g1-g3`, or `g1-g4`) for one block."""
    work_dir = out_dir / "blocks" / blk["id"]
    work_dir.mkdir(parents=True, exist_ok=True)
    stage_map = {
        "g1": ("g1",),
        "g2": ("g1", "g2"),
        "g3": ("g1", "g3"),
        "g4": ("g1", "g4"),
        "g1-g3": ("g1", "g2", "g3"),
        "g1-g4": ("g1", "g2", "g3", "g4"),
    }
    stages = stage_map[gate]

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
    top_sch = Path(g2_info["top_sch"]) if g2_info.get("top_sch") else None
    if top_sch is None:
        result["status"] = "MISSING_GEOM_PLAN" if "geom_plan_dir" in str(g2_info.get("error", "")) else "FAIL"
        return result

    ok_so_far = bool(g2_info.get("g2_ok")) if "g2" in stages else True
    if "g3" in stages:
        g3_info = run_block_g3(blk, design=design, top_sch=top_sch, work_dir=work_dir)
        result["g3"] = g3_info
        ok_so_far = ok_so_far and bool(g3_info.get("g3_ok"))

    if "g4" in stages:
        g4_info = run_block_g4(
            blk,
            design=design,
            profile=profile,
            repo_root=repo_root,
            lib_paths=lib_paths,
            top_sch=top_sch,
            work_dir=work_dir,
            golden_mode=golden_mode,
            corners=corners,
        )
        result["g4"] = g4_info
        g4_status = str(g4_info.get("status", "FAIL"))
        if g4_status in {"MISSING_PDK_MODELS", "MISSING_NGSPICE", "MISSING_SCHEMATIC"}:
            result["status"] = g4_status
            return result
        ok_so_far = ok_so_far and bool(g4_info.get("g4_ok"))

    result["status"] = "PASS" if ok_so_far else "FAIL"
    return result
