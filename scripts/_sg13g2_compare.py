"""SG13G2 2.4 GHz LC-VCO FPLL schematic extraction and Flow vs Reference comparison builder."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from _xschem_ref_svg import render_xschem_sch_svg
from cktir.import_spice import import_spice_file
from cktir.model import Design
from cktir.parser import load_design

from cktir_eda import XschemFrontend

_PREFERRED_SCH_PATHS: dict[str, str] = {
    "CHARGE_PUMP": "xschem/charge-pump/CHARGE_PUMP.sch",
    "LOOP_FILTER": "xschem/loop-filter/LOOP_FILTER.sch",
    "PHASE_FREQ_DET": "xschem/phase-freq-detector/PHASE_FREQ_DET.sch",
    "BANDGAP_REF": "xschem/bgr/BANDGAP_REF.sch",
    "LC_VCO_NOIND": "xschem/lc-vco/LC_VCO_NOIND.sch",
    "LC_VCO": "xschem/lc-vco/LC_VCO.sch",
    "PFD_CP_LF": "xschem/PFD_CP_LF.sch",
    "LC_VCO_FPLL": "xschem/top-pll/LC_VCO_FPLL.sch",
}

_UPSTREAM_PNG_MAP: dict[str, str] = {
    "sg13g2_lc_vco": "xschem/lc-vco/images/VCO_v2_Sch.png",
    "sg13g2_lc_vco_fpll": "images/PLL_integrated_schematic.png",
}


def _load_sg13g2_task_specs(cktir_repo: Path | None, sg13g2_repo: Path) -> list[dict[str, Any]]:
    if cktir_repo is not None:
        sources_json = cktir_repo / "benchmarks" / "external_rf" / "sources.json"
        if sources_json.is_file():
            doc = json.loads(sources_json.read_text(encoding="utf-8"))
            for entry in doc.get("sources", []):
                if entry.get("id") == "sg13g2_2p4ghz_lc_vco_fpll":
                    return list(entry.get("tasks", []))
    return [
        {"id": f"sg13g2_{k.lower()}", "spice_path": f"spice/{k}.spice", "top_module": k}
        for k in _PREFERRED_SCH_PATHS
        if (sg13g2_repo / "spice" / f"{k}.spice").is_file()
    ]


def _resolve_sch_path(sg13g2_repo: Path, top_module: str) -> Path | None:
    pref = _PREFERRED_SCH_PATHS.get(top_module)
    if pref:
        cand = sg13g2_repo / pref
        if cand.is_file():
            return cand
    matches = sorted((sg13g2_repo / "xschem").rglob(f"{top_module}.sch"))
    return matches[0] if matches else None


def _compile_sg13g2_flow(design: Design, flow_svg_path: Path, render_mode: str) -> dict[str, Any]:
    if render_mode == "none":
        return {"flow_svg": None, "flow_score": None, "hard_gates_passed": None, "tier": None}
    try:
        from cktir_flow import FlowConfig, FlowSchematicCompiler
        from cktir_flow.layer_d import evaluate_compiled_schematic
    except ImportError:
        if render_mode == "flow":
            raise
        return {"flow_svg": None, "flow_score": None, "hard_gates_passed": None, "tier": None}

    compiled = FlowSchematicCompiler(FlowConfig(theme="xschem")).compile(design.root)
    report = evaluate_compiled_schematic(compiled, design.root)
    flow_svg_path.parent.mkdir(parents=True, exist_ok=True)
    flow_svg_path.write_text(compiled.svg, encoding="utf-8")

    hg_fields = (
        "connectivity_opens",
        "connectivity_shorts",
        "floating_ports",
        "device_overlaps",
        "wire_device_crossings",
        "label_collisions",
        "vdd_label_crossings",
        "inverted_above_vdd",
        "viewbox_clipping",
    )
    nonzero_gates = {f: int(getattr(report.hard_gates, f)) for f in hg_fields if getattr(report.hard_gates, f) > 0}
    diag = {k: float(v) for k, v in dict(report.diagnostics).items()}
    return {
        "flow_svg": f"assets/sg13g2_flow/{flow_svg_path.name}",
        "flow_score": round(float(report.score), 1),
        "hard_gates_passed": bool(report.hard_gates.passed),
        "tier": int(report.tier),
        "aspect_ratio": round(float(compiled.metrics.aspect_ratio), 2),
        "area_utilization": round(float(compiled.metrics.area_utilization), 3),
        "wire_crossings": int(diag.get("wire_wire_crossings", 0)),
        "wire_bends": int(diag.get("wire_bends", 0)),
        "text_crossings": int(diag.get("text_crossings", 0)),
        "off_grid_segs": int(diag.get("off_grid_segs", 0)),
        "nonzero_hard_gates": nonzero_gates,
    }


def build_sg13g2_comparisons(
    *,
    cktir_repo: Path | None,
    sg13g2_repo: Path | None,
    work_dir: Path,
    out_dir: Path,
    render_mode: str,
) -> list[dict[str, Any]]:
    """Build Flow SVG + Reference Xschem SVG (+ optional upstream PNG) pairs for SG13G2 PLL."""
    if sg13g2_repo is None or not sg13g2_repo.is_dir():
        return []

    tasks = _load_sg13g2_task_specs(cktir_repo, sg13g2_repo)
    records: list[dict[str, Any]] = []
    fe = XschemFrontend()

    for task in tasks:
        if task.get("skip_schematic"):
            continue
        task_id = str(task["id"])
        top_mod = str(task["top_module"])
        spice_path = sg13g2_repo / str(task["spice_path"])
        if not spice_path.is_file():
            continue

        ir_dir = work_dir / f"sg13g2_{task_id}" / "ir"
        ir_files = import_spice_file(spice_path, ir_dir)
        if not ir_files:
            continue
        target_json = next((f for f in ir_files if f.name.lower() == f"{top_mod.lower()}.ckt.json"), ir_files[-1])
        design = load_design(target_json)
        if not design.ok:
            continue

        ref_svg_rel: str | None = None
        sch_path = _resolve_sch_path(sg13g2_repo, top_mod)
        sch_devs: int | None = None
        sch_insts: int | None = None
        if sch_path is not None:
            ref_svg_path = out_dir / "assets" / "sg13g2_ref" / f"{task_id}.svg"
            ref_svg_path.parent.mkdir(parents=True, exist_ok=True)
            ref_svg_path.write_text(
                render_xschem_sch_svg(sch_path, repo_root=sg13g2_repo, title=top_mod),
                encoding="utf-8",
            )
            ref_svg_rel = f"assets/sg13g2_ref/{task_id}.svg"
            try:
                sch_ir = fe.import_project(sch_path, work_dir / f"sg13g2_{task_id}" / "sch_ir")
                if sch_ir:
                    sch_top = next((f for f in sch_ir if f.name.lower() == f"{top_mod.lower()}.ckt.json"), sch_ir[-1])
                    sch_doc = json.loads(sch_top.read_text(encoding="utf-8"))
                    sch_devs = len(sch_doc.get("devices", {}))
                    sch_insts = len(sch_doc.get("instances", {}))
            except Exception:  # noqa: BLE001
                sch_devs, sch_insts = None, None

        orig_png_rel: str | None = None
        png_src_rel = _UPSTREAM_PNG_MAP.get(task_id)
        if png_src_rel:
            png_src = sg13g2_repo / png_src_rel
            if png_src.is_file():
                png_dst = out_dir / "assets" / "sg13g2_ref" / f"{task_id}_orig.png"
                png_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(png_src, png_dst)
                orig_png_rel = f"assets/sg13g2_ref/{task_id}_orig.png"

        flow_info = _compile_sg13g2_flow(design, out_dir / "assets" / "sg13g2_flow" / f"{task_id}.svg", render_mode)
        records.append(
            {
                "task_id": task_id,
                "module": design.root.name,
                "module_count": len(design.modules),
                "device_count": len(design.root.devices),
                "instance_count": len(design.root.instances),
                "net_count": len({n for d in design.root.devices.values() for n in d.pins.values() if n} | {n for inst in design.root.instances.values() for n in inst.pin_bindings.values() if n}),
                "port_count": len(design.root.ports),
                "sch_path": str(sch_path.relative_to(sg13g2_repo)).replace("\\", "/") if sch_path else None,
                "ref_svg": ref_svg_rel,
                "orig_png": orig_png_rel,
                "sch_device_count": sch_devs,
                "sch_instance_count": sch_insts,
                **flow_info,
            }
        )
    return records
