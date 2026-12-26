"""SG13G2 2.4 GHz LC-VCO FPLL schematic extraction and 3-way Flow/Semantics/Reference comparison builder."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from _semantics_harness import (
    attach_semantics_overlay,
    compile_flow_mode,
    load_semantics_overlay,
    resolve_overlays_dir,
    strip_module_semantics,
)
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


def _compile_sg13g2_flow(
    design: Design,
    task_id: str,
    out_dir: Path,
    render_mode: str,
    *,
    overlays_dir: Path | None = None,
    sketch_dir: Path | None = None,
) -> dict[str, Any]:
    overlay, overlay_path = load_semantics_overlay(task_id, overlays_dir=overlays_dir)
    sem_mod, sem_audit = attach_semantics_overlay(design.root, overlay)
    if render_mode == "none":
        return {
            "flow_svg": None,
            "flow_score": None,
            "hard_gates_passed": None,
            "tier": None,
            "semantics_overlay": overlay_path.name if overlay_path else None,
            "semantics_audit": sem_audit,
            "semantics_svg": None,
            "semantics_score": None,
            "semantics_hard_gates_passed": None,
            "semantics_tier": None,
            "semantics_source": "overlay" if overlay is not None else "auto_synthesized",
            "delta_sem_vs_auto": None,
            "comparison": {"auto": None, "semantics": None, "delta_sem_vs_auto": None},
        }

    auto_mod = strip_module_semantics(design.root)
    auto_rel = f"assets/sg13g2_flow/{task_id}.svg"
    has_sketch_lock = bool(sketch_dir is not None and (sketch_dir / f"{auto_mod.name}.geom.json").is_file())
    _, auto_rec = compile_flow_mode(
        auto_mod,
        svg_path=out_dir / auto_rel,
        svg_rel=auto_rel,
        render_mode=render_mode,
        use_cktir_semantics=False,
        sketch_dir=sketch_dir if has_sketch_lock else None,
    )
    if auto_rec is None:
        return {
            "flow_svg": None,
            "flow_score": None,
            "hard_gates_passed": None,
            "tier": None,
            "semantics_overlay": overlay_path.name if overlay_path else None,
            "semantics_audit": sem_audit,
            "semantics_svg": None,
            "semantics_score": None,
            "semantics_hard_gates_passed": None,
            "semantics_tier": None,
            "semantics_source": "overlay" if overlay is not None else "auto_synthesized",
            "delta_sem_vs_auto": None,
            "comparison": {"auto": None, "semantics": None, "delta_sem_vs_auto": None},
        }

    sem_rel = f"assets/sg13g2_semantics/{task_id}.svg"
    _, sem_rec = compile_flow_mode(
        sem_mod,
        svg_path=out_dir / sem_rel,
        svg_rel=sem_rel,
        render_mode=render_mode,
        use_cktir_semantics=True,
        sketch_dir=sketch_dir if has_sketch_lock else None,
    )
    if sem_rec is not None:
        sem_rec["source"] = "overlay" if overlay is not None else "auto_synthesized"
        if overlay is not None:
            _, auto_syn_rec = compile_flow_mode(
                auto_mod,
                svg_path=None,
                svg_rel=None,
                render_mode=render_mode,
                use_cktir_semantics=True,
            )
            sem_rec["auto_synthesized_score"] = auto_syn_rec["flow_score"] if auto_syn_rec else None
        else:
            sem_rec["auto_synthesized_score"] = sem_rec["flow_score"]

    auto_score = auto_rec.get("flow_score")
    sem_score = sem_rec.get("flow_score") if sem_rec else None
    delta_sem = (
        round(float(sem_score) - float(auto_score), 1)
        if auto_score is not None and sem_score is not None
        else None
    )

    return {
        "flow_svg": auto_rec["svg"],
        "flow_score": auto_score,
        "hard_gates_passed": auto_rec["hard_gates_passed"],
        "tier": auto_rec["tier"],
        "aspect_ratio": auto_rec["aspect_ratio"],
        "area_utilization": auto_rec["area_utilization"],
        "wire_crossings": auto_rec["wire_crossings"],
        "wire_bends": auto_rec["wire_bends"],
        "text_crossings": auto_rec["text_crossings"],
        "off_grid_segs": auto_rec["off_grid_segs"],
        "stubbed_nets": auto_rec["stubbed_nets"],
        "short_jog_stubs": auto_rec["short_jog_stubs"],
        "parallel_double_lines": auto_rec["parallel_double_lines"],
        "nonzero_hard_gates": auto_rec["nonzero_hard_gates"],
        "semantics_overlay": overlay_path.name if overlay_path else None,
        "semantics_audit": sem_audit,
        "semantics_svg": sem_rec["svg"] if sem_rec else None,
        "semantics_score": sem_score,
        "semantics_hard_gates_passed": sem_rec["hard_gates_passed"] if sem_rec else None,
        "semantics_tier": sem_rec["tier"] if sem_rec else None,
        "semantics_source": sem_rec["source"] if sem_rec else None,
        "delta_sem_vs_auto": delta_sem,
        "comparison": {
            "auto": auto_rec,
            "semantics": sem_rec,
            "delta_sem_vs_auto": delta_sem,
        },
    }


def build_sg13g2_comparisons(
    *,
    cktir_repo: Path | None,
    sg13g2_repo: Path | None,
    work_dir: Path,
    out_dir: Path,
    render_mode: str,
    overlays_dir: Path | None = None,
    sketch_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Build Auto Flow SVG + Semantics Flow SVG + Reference Xschem SVG pairs for SG13G2 PLL."""
    if sg13g2_repo is None or not sg13g2_repo.is_dir():
        return []

    resolved_overlays_dir = resolve_overlays_dir(cktir_repo=cktir_repo, overlays_dir=overlays_dir)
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

        flow_info = _compile_sg13g2_flow(
            design,
            task_id,
            out_dir,
            render_mode,
            overlays_dir=resolved_overlays_dir,
            sketch_dir=sketch_dir,
        )
        records.append(
            {
                "task_id": task_id,
                "module": design.root.name,
                "module_count": len(design.modules),
                "device_count": len(design.root.devices),
                "instance_count": len(design.root.instances),
                "net_count": len(
                    {n for d in design.root.devices.values() for n in d.pins.values() if n}
                    | {n for inst in design.root.instances.values() for n in inst.pin_bindings.values() if n}
                ),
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
