#!/usr/bin/env python3
"""Build the why250/cktir-eda GitHub Pages interactive EDA showcase.

Keeps why250/cktir-eda Git 100% Apache-2.0 clean: external benchmarks
(why250/serdes_sky130) and generated Xschem/SVG/zip artifacts are assembled at CI
build time into an ephemeral Pages output directory (--out-dir).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cktir.backend import SpiceBackend, get_backend, register_backend
from cktir.frontend import SpiceFrontend, get_frontend, register_frontend
from cktir.import_spice import import_spice_file
from cktir.model import Design, Device, Instance, Module, Port
from cktir.parser import load_design
from cktir.svs import check_svs

from cktir_eda import (
    KiCadBackend,
    KiCadFrontend,
    LTspiceBackend,
    LTspiceFrontend,
    XschemBackend,
    XschemFrontend,
    verify_xschem_extraction,
)

# Allow running both as `python3 scripts/build_pages_showcase.py` and via importlib
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _pages_html import render_index_html  # noqa: E402
from _semantics_harness import (  # noqa: E402
    attach_semantics_overlay,
    build_semantics_comparison_summary,
    compile_flow_mode,
    load_semantics_overlay,
    resolve_overlays_dir,
    strip_module_semantics,
)
from _sg13g2_compare import build_sg13g2_comparisons  # noqa: E402

_DETERMINISTIC_ZIP_DT = (2026, 1, 1, 0, 0, 0)
_SVS_COUNTS_RE = re.compile(r"(\d+)\s+devices?,\s*(\d+)\s+nets?,\s*(\d+)\s+root\s+ports?")
_EDAS: tuple[str, ...] = ("spice", "xschem", "kicad", "ltspice")
_MAX_SAMPLE_LINES = 120


def _ensure_registered() -> None:
    for backend in (SpiceBackend(), XschemBackend(), KiCadBackend(), LTspiceBackend()):
        register_backend(backend)
    for frontend in (SpiceFrontend(), XschemFrontend(), KiCadFrontend(), LTspiceFrontend()):
        register_frontend(frontend)


def _git_short_sha(repo_root: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, text=True, stderr=subprocess.DEVNULL
        ).strip()
        return out or "local"
    except Exception:  # noqa: BLE001
        return "local"


def _package_version(repo_root: Path) -> str:
    pyproject = repo_root / "pyproject.toml"
    if pyproject.is_file():
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            return m.group(1)
    return "0.5.0"


def _detect_cktir_flow_info(cktir_flow_repo: Path | None) -> tuple[str | None, str | None]:
    ver: str | None = None
    try:
        import cktir_flow

        ver = getattr(cktir_flow, "__version__", None)
    except ImportError:
        ver = None
    sha = _git_short_sha(cktir_flow_repo) if cktir_flow_repo and cktir_flow_repo.is_dir() else None
    if sha == "local":
        sha = None
    return ver, sha


def _parse_svs_counts(summary: str) -> tuple[int, int, int]:
    m = _SVS_COUNTS_RE.search(summary)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)


def _fallback_seed_design() -> Design:
    """Minimal hierarchical SerDes-style fallback seed when cktir_repo is not provided."""
    ctle = Module(
        name="CTLE_STAGE",
        kind="module",
        ports={
            "INP": Port("INP", "in"),
            "INN": Port("INN", "in"),
            "OUTP": Port("OUTP", "out"),
            "OUTN": Port("OUTN", "out"),
            "VDD": Port("VDD", "inout"),
            "VSS": Port("VSS", "inout"),
        },
        devices={
            "M1": Device("M1", "nmos", "nch", {"D": "OUTN", "G": "INP", "S": "S1", "B": "VSS"}, params={"w": "4u", "l": "180n"}),
            "M2": Device("M2", "nmos", "nch", {"D": "OUTP", "G": "INN", "S": "S2", "B": "VSS"}, params={"w": "4u", "l": "180n"}),
            "RS": Device("RS", "res", "", {"P": "S1", "N": "S2"}, value="400"),
            "CS": Device("CS", "cap", "", {"P": "S1", "N": "S2"}, value="200f"),
            "RD1": Device("RD1", "res", "", {"P": "VDD", "N": "OUTN"}, value="500"),
            "RD2": Device("RD2", "res", "", {"P": "VDD", "N": "OUTP"}, value="500"),
        },
    )
    top = Module(
        name="SERDES_TCOIL_CTLE_TOP",
        kind="module",
        ports={
            "INP": Port("INP", "in"),
            "INN": Port("INN", "in"),
            "OUTP": Port("OUTP", "out"),
            "OUTN": Port("OUTN", "out"),
            "VDD": Port("VDD", "inout"),
            "VSS": Port("VSS", "inout"),
        },
        devices={
            "L1": Device("L1", "ind", "", {"P": "INP", "N": "MIDP"}, value="1n"),
            "L2": Device("L2", "ind", "", {"P": "MIDP", "N": "OUTP"}, value="1n"),
            "K1": Device("K1", "mutual", "", {}, value="0.5", params={"l1": "L1", "l2": "L2"}),
        },
        instances={
            "XCTLE": Instance("XCTLE", "CTLE_STAGE", {"INP": "MIDP", "INN": "INN", "OUTP": "OUTP", "OUTN": "OUTN", "VDD": "VDD", "VSS": "VSS"}),
        },
    )
    return Design(root=top, modules={"SERDES_TCOIL_CTLE_TOP": top, "CTLE_STAGE": ctle})


def _write_deterministic_zip(zip_path: Path, entries: list[tuple[str, bytes]]) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname, data in sorted(entries, key=lambda x: x[0]):
            info = zipfile.ZipInfo(filename=arcname, date_time=_DETERMINISTIC_ZIP_DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)


def _load_semantic_plan(task_id: str) -> tuple[dict[str, Any] | None, Path | None]:
    plan_path = _SCRIPTS_DIR / "semantic_plans" / f"{task_id}.plan.json"
    if plan_path.is_file():
        return json.loads(plan_path.read_text(encoding="utf-8")), plan_path
    return None, None


def _calibrated_layout_score(compiled: Any, root_module: Module) -> float | None:
    """Return the calibrated schematic score (penalizing stub-net abuse), with fallback."""
    try:
        from cktir_flow.layer_d.scorer import evaluate_compiled_schematic

        report = evaluate_compiled_schematic(compiled, root_module)
        return round(float(report.score), 1)
    except Exception:  # noqa: BLE001
        if getattr(compiled, "metrics", None) is not None:
            return round(float(compiled.metrics.layout_score), 1)
        return None


def _select_best_layout(
    plan_candidate: tuple[Any, str, float | None] | None,
    auto_candidate: tuple[Any, str, float | None],
) -> tuple[Any, str, float | None]:
    """Pick between semantic-plan and deterministic auto layouts by calibrated score."""
    if plan_candidate is None:
        return auto_candidate
    plan_score = plan_candidate[2] if plan_candidate[2] is not None else -1.0
    auto_score = auto_candidate[2] if auto_candidate[2] is not None else -1.0
    return auto_candidate if auto_score > plan_score else plan_candidate


def _render_preview_svg(
    design: Design,
    task_id: str,
    out_dir: Path,
    render_mode: str,
    semantic_plan: dict[str, Any] | None = None,
    semantics_overlay: dict[str, Any] | None = None,
    sketch_dir: Path | None = None,
) -> tuple[str | None, str, float | None, dict[str, Any], dict[str, Any] | None]:
    sem_mod, sem_audit = attach_semantics_overlay(design.root, semantics_overlay)
    empty_cmp: dict[str, Any] = {
        "auto": None,
        "semantics": None,
        "plan": None,
        "delta_sem_vs_auto": None,
        "gap_sem_vs_plan": None,
    }
    if render_mode == "none":
        return None, "none", None, empty_cmp, sem_audit

    try:
        auto_mod = strip_module_semantics(design.root)
        auto_rel = f"assets/previews/{task_id}_auto.svg"
        has_sketch_lock = bool(sketch_dir is not None and (sketch_dir / f"{auto_mod.name}.geom.json").is_file())
        auto_compiled, auto_rec = compile_flow_mode(
            auto_mod,
            svg_path=out_dir / auto_rel,
            svg_rel=auto_rel,
            render_mode=render_mode,
            use_cktir_semantics=False,
            sketch_dir=sketch_dir if has_sketch_lock else None,
        )
        if auto_compiled is None or auto_rec is None:
            return None, "none", None, empty_cmp, sem_audit

        sem_rel = f"assets/previews/{task_id}_semantics.svg"
        _, sem_rec = compile_flow_mode(
            sem_mod,
            svg_path=out_dir / sem_rel,
            svg_rel=sem_rel,
            render_mode=render_mode,
            use_cktir_semantics=True,
            sketch_dir=sketch_dir if has_sketch_lock else None,
        )
        if sem_rec is not None:
            sem_rec["source"] = "overlay" if semantics_overlay is not None else "auto_synthesized"
            if semantics_overlay is not None:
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

        auto_candidate = (auto_compiled, "sketch_10z2" if has_sketch_lock else "auto", auto_rec["flow_score"])
        plan_candidate: tuple[Any, str, float | None] | None = None
        plan_rec: dict[str, Any] | None = None
        if semantic_plan is not None:
            plan_rel = f"assets/previews/{task_id}_plan.svg"
            plan_compiled, plan_rec = compile_flow_mode(
                auto_mod,
                svg_path=out_dir / plan_rel,
                svg_rel=plan_rel,
                render_mode=render_mode,
                semantic_plan=semantic_plan,
                strict_semantic_plan=True,
                use_cktir_semantics=False,
                col_pitch=260,
                row_pitch=260,
            )
            if plan_compiled is not None and plan_rec is not None:
                plan_mode = str(semantic_plan.get("schema", "semantic-layout-plan-v2"))
                plan_rec["schema"] = plan_mode
                plan_candidate = (plan_compiled, plan_mode, plan_rec["flow_score"])

        compiled, mode, score = auto_candidate if has_sketch_lock else _select_best_layout(plan_candidate, auto_candidate)
        svg_path = out_dir / "assets" / "previews" / f"{task_id}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(compiled.svg, encoding="utf-8")

        auto_score = auto_rec.get("flow_score")
        sem_score = sem_rec.get("flow_score") if sem_rec else None
        plan_score = plan_rec.get("flow_score") if plan_rec else None
        delta_auto = (
            round(float(sem_score) - float(auto_score), 1)
            if sem_score is not None and auto_score is not None
            else None
        )
        gap_plan = (
            round(float(sem_score) - float(plan_score), 1)
            if sem_score is not None and plan_score is not None
            else None
        )
        comparison = {
            "auto": auto_rec,
            "semantics": sem_rec,
            "plan": plan_rec,
            "delta_sem_vs_auto": delta_auto,
            "gap_sem_vs_plan": gap_plan,
        }
        return f"assets/previews/{svg_path.name}", mode, score, comparison, sem_audit
    except Exception:  # noqa: BLE001
        if render_mode == "flow":
            raise
        return None, "none", None, empty_cmp, sem_audit


def _truncate_text(text: str, note: str) -> str:
    lines = text.splitlines()
    body = "\n".join(lines[:_MAX_SAMPLE_LINES])
    if len(lines) > _MAX_SAMPLE_LINES:
        body += f"\n... ({len(lines) - _MAX_SAMPLE_LINES} more lines {note})"
    return body


def _collect_sample_files(
    out_dir: Path,
    written_names: list[str],
    top_name: str,
    ckt_json_path: Path | None,
    plan_path: Path | None = None,
    overlay_path: Path | None = None,
) -> list[dict[str, str]]:
    samples: list[dict[str, str]] = []
    if overlay_path is not None and overlay_path.is_file():
        samples.append({
            "name": overlay_path.name,
            "content": _truncate_text(overlay_path.read_text(encoding="utf-8", errors="replace"), "in semantics overlay"),
        })
    if ckt_json_path is not None and ckt_json_path.is_file():
        samples.append({
            "name": f"{top_name}.ckt.json",
            "content": _truncate_text(ckt_json_path.read_text(encoding="utf-8", errors="replace"), "in canonical CktIR"),
        })

    preferred: list[str] = []
    for cand in (f"{top_name}.sch", f"{top_name}.spice"):
        if cand in written_names:
            preferred.append(cand)

    for name in preferred[:4]:
        fpath = out_dir / name
        if not fpath.is_file():
            continue
        samples.append({
            "name": name,
            "content": _truncate_text(fpath.read_text(encoding="utf-8", errors="replace"), "in .zip"),
        })
    return samples


def _build_minimal_xschem_plans(design: Design) -> dict[str, Any]:
    from cktir_eda._eda_routing import ModuleGeometryPlan, PlacedSymbolPlan, UpstreamStub
    from cktir_eda.xschem_fidelity import XSCHEM_FIDELITY_SCALE
    from cktir_eda.xschem_pdk import infer_pdk, resolve_xschem_device_symbol

    eff_pdk = infer_pdk(design)
    plans: dict[str, ModuleGeometryPlan] = {}
    for mname, mod in design.modules.items():
        pl: dict[str, PlacedSymbolPlan] = {}
        st: list[UpstreamStub] = []
        items = [*[("dev", r, d) for r, d in mod.devices.items()], *[("inst", n, i) for n, i in mod.instances.items()]]
        for idx, (k, ref, obj) in enumerate(items):
            cx, cy = 120.0 + (idx % 4) * 200.0, 120.0 + (idx // 4) * 180.0
            if k == "dev":
                sp = resolve_xschem_device_symbol(obj, pdk=eff_pdk)
                pm = []
                for pn, net in obj.pins.items():
                    if pn not in sp.pin_offsets:
                        continue
                    dx, dy = sp.pin_offsets[pn]
                    px = round((cx + dx / XSCHEM_FIDELITY_SCALE) / 10.0) * 10.0
                    py = round((cy + dy / XSCHEM_FIDELITY_SCALE) / 10.0) * 10.0
                    pm.append((pn, (px, py)))
                    tx = px + (20.0 if dx >= 0 else -20.0) if abs(dx) >= abs(dy) else px
                    ty = py if abs(dx) >= abs(dy) else py + (20.0 if dy >= 0 else -20.0)
                    st.append(UpstreamStub(net=net, anchor=(px, py), tip=(tx, ty)))
                pl[ref] = PlacedSymbolPlan(ref=ref, x=cx, y=cy, orient="R0", pins=tuple(pm))
            else:
                pns = sorted(obj.pin_bindings.keys())
                nl = (len(pns) + 1) // 2
                hh = max(30.0, round(((max(nl, len(pns) - nl, 1) + 1) * 10.0) / 10.0) * 10.0)
                pm, ps = [], []
                for i, pn in enumerate(pns[:nl]):
                    py = round((cy - hh + 20.0 * (i + 1)) / 10.0) * 10.0
                    pm.append((pn, (cx - 40.0, py)))
                    ps.append((pn, "W"))
                    st.append(UpstreamStub(net=obj.pin_bindings[pn], anchor=(cx - 40.0, py), tip=(cx - 60.0, py)))
                for i, pn in enumerate(pns[nl:]):
                    py = round((cy - hh + 20.0 * (i + 1)) / 10.0) * 10.0
                    pm.append((pn, (cx + 40.0, py)))
                    ps.append((pn, "E"))
                    st.append(UpstreamStub(net=obj.pin_bindings[pn], anchor=(cx + 40.0, py), tip=(cx + 60.0, py)))
                pl[ref] = PlacedSymbolPlan(
                    ref=ref, x=cx, y=cy, orient="R0",
                    keepout=(cx - 40.0, cy - hh, cx + 40.0, cy + hh),
                    pins=tuple(pm), pin_sides=tuple(ps),
                )
        plans[mname] = ModuleGeometryPlan(module_name=mname, grid_step=10.0, placements=pl, wires={}, stubs=tuple(st))
    return plans


def _materialize_task(
    design: Design,
    task_id: str,
    ckt_json_path: Path | None,
    work_dir: Path,
    out_dir: Path,
    render_mode: str,
    *,
    overlays_dir: Path | None = None,
    sketch_dir: Path | None = None,
) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    proj_dir = work_dir / task_id / "xschem"
    proj_dir.mkdir(parents=True, exist_ok=True)
    written = list(XschemBackend().materialize(design, proj_dir, geometry_plan=_build_minimal_xschem_plans(design)))
    names = sorted(p.name for p in written)
    top_sch = proj_dir / f"{design.root.name}.sch"
    svs = verify_xschem_extraction(
        design, top_sch, work_dir / task_id / "_svs", require_native=False, allow_port_rename=True
    )
    dev_cnt, net_cnt, port_cnt = _parse_svs_counts(svs.summary)
    sch_files = [n for n in names if n.endswith(".sch")]
    sym_files = [n for n in names if n.endswith(".sym")]

    if ckt_json_path is None:
        sp_path = proj_dir / f"{design.root.name}.spice"
        if sp_path.is_file():
            ir_files = import_spice_file(sp_path, work_dir / task_id / "_ir_sample")
            if ir_files:
                ckt_json_path = _pick_root_json(ir_files, design.root.name)

    zip_entries = [(n, (proj_dir / n).read_bytes()) for n in names if (proj_dir / n).is_file()]
    bundle_rel = f"bundles/{task_id}.zip"
    _write_deterministic_zip(out_dir / bundle_rel, zip_entries)

    semantic_plan, plan_path = _load_semantic_plan(task_id)
    semantics_overlay, overlay_path = load_semantics_overlay(task_id, overlays_dir=overlays_dir)
    preview_rel, layout_mode, layout_score, comparison, sem_audit = _render_preview_svg(
        design,
        task_id,
        out_dir,
        render_mode,
        semantic_plan=semantic_plan,
        semantics_overlay=semantics_overlay,
        sketch_dir=sketch_dir,
    )
    record = {
        "task_id": task_id,
        "module": design.root.name,
        "module_count": len(design.modules),
        "device_count": dev_cnt,
        "instance_count": len(design.root.instances),
        "net_count": net_cnt,
        "port_count": port_cnt,
        "sch_count": len(sch_files),
        "sym_count": len(sym_files),
        "primitive_stubs": [n for n in sym_files if n.startswith("cktir_")],
        "svs_equivalent": bool(svs.equivalent),
        "svs_summary": svs.summary,
        "bundle_zip": bundle_rel,
        "preview_svg": preview_rel,
        "layout_mode": layout_mode,
        "layout_score": layout_score,
        "semantics_overlay": overlay_path.name if overlay_path else None,
        "semantics_audit": sem_audit,
        "comparison": comparison,
        "sample_files": _collect_sample_files(
            proj_dir,
            names,
            design.root.name,
            ckt_json_path,
            plan_path=plan_path,
            overlay_path=overlay_path,
        ),
    }
    prefixed_entries = [(f"{task_id}/{n}", data) for n, data in zip_entries]
    return record, prefixed_entries


def _load_serdes_designs(
    cktir_repo: Path | None, serdes_repo: Path | None, work_dir: Path
) -> list[tuple[str, Design, Path | None]]:
    if serdes_repo is None:
        if cktir_repo is not None:
            fixture = cktir_repo / "examples" / "cross_eda_migration_showcase" / "fixtures" / "serdes_tcoil_ctle_slice.ckt.json"
            if fixture.is_file():
                d = load_design(fixture)
                if d.ok:
                    return [("serdes_tcoil_ctle_slice", d, fixture)]
        return [("serdes_tcoil_ctle_slice", _fallback_seed_design(), None)]

    serdes_tasks: list[dict[str, Any]] = []
    if cktir_repo is not None:
        sources_json = cktir_repo / "benchmarks" / "external_rf" / "sources.json"
        if sources_json.is_file():
            doc = json.loads(sources_json.read_text(encoding="utf-8"))
            for entry in doc.get("sources", []):
                if entry.get("id") == "sky130_serdes_5g":
                    serdes_tasks = list(entry.get("tasks", []))
                    break

    common_dir = serdes_repo / "analog" / "common" / "devices" / "spice"
    common_libs = sorted(common_dir.glob("*.spice")) if common_dir.is_dir() else []
    loaded: list[tuple[str, Design, Path | None]] = []
    for t in serdes_tasks:
        sp = serdes_repo / t["spice_path"]
        if not sp.is_file():
            continue
        task_id, top_mod = str(t["id"]), str(t["top_module"])
        t_dir = work_dir / f"import_{task_id}"
        t_dir.mkdir(parents=True, exist_ok=True)
        libs = [*common_libs, *(serdes_repo / lp for lp in t.get("lib_paths", []) if (serdes_repo / lp).is_file())]
        combo = t_dir / "_combined.spice"
        combo.write_text("\n".join(p.read_text(encoding="utf-8") for p in [*libs, sp]), encoding="utf-8")
        ir_files = import_spice_file(combo, t_dir / "_ir")
        if not ir_files:
            continue
        target = next((f for f in ir_files if f.name.lower() == f"{top_mod.lower()}.ckt.json"), ir_files[-1])
        design = load_design(target)
        if not design.ok:
            raise RuntimeError(f"Failed to load {task_id} ({top_mod}): {[d.message for d in design.diagnostics]}")
        loaded.append((task_id, design, target))
    return loaded


def _materialize_eda(design: Design, eda: str, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    if eda == "spice":
        sp = work_dir / f"{design.root.name}.sp"
        sp.write_text(get_backend("spice").emit_netlist(design), encoding="utf-8")
        return sp
    if eda == "xschem":
        written = list(get_backend(eda).materialize(design, work_dir, geometry_plan=_build_minimal_xschem_plans(design)))
    else:
        written = list(get_backend(eda).materialize(design, work_dir))
    suffix_map = {"xschem": ".sch", "kicad": ".kicad_sch", "ltspice": ".asc"}
    return next(p for p in written if p.suffix == suffix_map[eda] and p.stem == design.root.name)


def _pick_root_json(files: list[Path], root_name: str) -> Path:
    target = f"{root_name.lower()}.ckt.json"
    return next((f for f in files if f.name.lower() == target), files[0])


def _run_4x4_matrix(seed: Design, work_dir: Path) -> list[list[dict[str, Any]]]:
    _ensure_registered()
    matrix: list[list[dict[str, Any]]] = []
    for src in _EDAS:
        row: list[dict[str, Any]] = []
        src_art = _materialize_eda(seed, src, work_dir / f"seed_{src}")
        ir_files = get_frontend(src).import_project(src_art, work_dir / f"ir_{src}")
        ir_design = load_design(_pick_root_json(ir_files, seed.root.name))
        for dst in _EDAS:
            dst_art = _materialize_eda(ir_design, dst, work_dir / f"mat_{src}_{dst}")
            re_files = get_frontend(dst).import_project(dst_art, work_dir / f"re_{src}_{dst}")
            re_design = load_design(_pick_root_json(re_files, seed.root.name))
            svs = check_svs(seed, re_design, allow_port_rename=True)
            row.append({"source": src, "target": dst, "passed": bool(svs.equivalent), "summary": svs.summary})
        matrix.append(row)
    return matrix


def _run_migration_and_bode(
    seed: Design,
    cktir_repo: Path | None,
    out_dir: Path,
    work_dir: Path,
    skip_ngspice: bool,
) -> tuple[list[dict[str, Any]], str | None, float | None, float | None]:
    if not skip_ngspice and cktir_repo is not None and shutil.which("ngspice") is not None:
        runner_path = cktir_repo / "examples" / "cross_eda_migration_showcase" / "run_showcase.py"
        if runner_path.is_file():
            spec = importlib.util.spec_from_file_location("_cktir_run_showcase", runner_path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                svg_rel = "assets/serdes_migration_bode_parity.svg"
                res = mod.run_showcase(design="serdes", svg_out=out_dir / svg_rel, work_dir=work_dir / "showcase")
                sim = res.get("simulation", {})
                hops: list[dict[str, Any]] = []
                for idx, h in enumerate(res.get("hops", []), start=1):
                    l2 = None
                    if idx == len(res.get("hops", [])) and sim.get("ran"):
                        l2 = (
                            f"Peaking={sim['peaking_db']:+.2f} dB, "
                            f"max |ΔV_DC|={sim['max_dc_delta_v'] * 1000:.3f} mV, "
                            f"max |ΔGain|={sim['max_ac_gain_delta_db']:.3f} dB"
                        )
                    hops.append({
                        "hop": idx,
                        "target_eda": str(h.get("tool") or h.get("target_eda") or h.get("eda") or ""),
                        "svs_equivalent": bool(h.get("svs_equivalent", True)),
                        "svs_summary": str(h.get("svs_summary") or h.get("summary") or "1-WL SVS PASS"),
                        "l2_summary": l2,
                    })
                dc_mv = round(float(sim["max_dc_delta_v"]) * 1000.0, 6) if sim.get("ran") else None
                ac_db = round(float(sim["max_ac_gain_delta_db"]), 6) if sim.get("ran") else None
                return hops, (svg_rel if (out_dir / svg_rel).is_file() else None), dc_mv, ac_db

    # Offline 4-hop SVS chain without ngspice
    _ensure_registered()
    cur = seed
    hops_out: list[dict[str, Any]] = []
    for idx, eda in enumerate(("xschem", "kicad", "ltspice", "spice"), start=1):
        art = _materialize_eda(cur, eda, work_dir / f"hop_{idx}_{eda}")
        ir_files = get_frontend(eda).import_project(art, work_dir / f"hop_ir_{idx}_{eda}")
        cur = load_design(_pick_root_json(ir_files, seed.root.name))
        svs = check_svs(seed, cur, allow_port_rename=True)
        hops_out.append({
            "hop": idx,
            "target_eda": eda,
            "svs_equivalent": bool(svs.equivalent),
            "svs_summary": svs.summary,
            "l2_summary": None,
        })
    return hops_out, None, None, None


def build_showcase(
    *,
    out_dir: Path,
    cktir_repo: Path | None = None,
    serdes_repo: Path | None = None,
    sg13g2_repo: Path | None = None,
    cktir_flow_repo: Path | None = None,
    render_mode: str = "auto",
    skip_ngspice: bool = False,
    overlays_dir: Path | None = None,
) -> dict[str, Any]:
    """Build the complete static GitHub Pages showcase into out_dir."""
    repo_root = Path(__file__).resolve().parents[1]
    out_dir.mkdir(parents=True, exist_ok=True)
    _ensure_registered()
    flow_ver, flow_sha = _detect_cktir_flow_info(cktir_flow_repo)
    resolved_overlays_dir = resolve_overlays_dir(cktir_repo=cktir_repo, overlays_dir=overlays_dir)
    serdes_sketch_dir = (
        cktir_flow_repo / "benchmarks" / "sketch_serdes_sky130"
        if cktir_flow_repo is not None and (cktir_flow_repo / "benchmarks" / "sketch_serdes_sky130").is_dir()
        else None
    )
    sg13g2_sketch_dir = (
        cktir_flow_repo / "benchmarks" / "sketch_sg13g2"
        if cktir_flow_repo is not None and (cktir_flow_repo / "benchmarks" / "sketch_sg13g2").is_dir()
        else None
    )

    with tempfile.TemporaryDirectory(prefix="cktir_eda_pages_") as tmp:
        work_dir = Path(tmp)
        serdes_designs = _load_serdes_designs(cktir_repo, serdes_repo, work_dir)
        serdes_records: list[dict[str, Any]] = []
        all_zip_entries: list[tuple[str, bytes]] = []
        for task_id, design, ckt_json_path in serdes_designs:
            rec, entries = _materialize_task(
                design,
                task_id,
                ckt_json_path,
                work_dir,
                out_dir,
                render_mode,
                overlays_dir=resolved_overlays_dir,
                sketch_dir=serdes_sketch_dir,
            )
            serdes_records.append(rec)
            all_zip_entries.extend(entries)

        all_bundle_name = "serdes_sky130_xschem_12x12.zip" if serdes_repo is not None else "serdes_slice_xschem.zip"
        all_bundle_rel = f"bundles/{all_bundle_name}"
        _write_deterministic_zip(out_dir / all_bundle_rel, all_zip_entries)

        # Seed for 4x4 matrix & 4-hop migration
        seed_design = _load_serdes_designs(cktir_repo, None, work_dir)[0][1]
        matrix_4x4 = _run_4x4_matrix(seed_design, work_dir / "matrix")
        hops, bode_svg, dc_mv, ac_db = _run_migration_and_bode(
            seed_design, cktir_repo, out_dir, work_dir / "hops", skip_ngspice
        )
        sg13g2_records = build_sg13g2_comparisons(
            cktir_repo=cktir_repo,
            sg13g2_repo=sg13g2_repo,
            work_dir=work_dir,
            out_dir=out_dir,
            render_mode=render_mode,
            overlays_dir=resolved_overlays_dir,
            sketch_dir=sg13g2_sketch_dir,
        )

    sem_summary = build_semantics_comparison_summary(
        serdes_records,
        sg13g2_records,
        flow_version=flow_ver,
        flow_sha=flow_sha,
    )
    sem_agg = sem_summary["aggregates"]
    (out_dir / "semantics_comparison_summary.json").write_text(
        json.dumps(sem_summary, indent=2) + "\n", encoding="utf-8"
    )

    sg13g2_scores = [t["flow_score"] for t in sg13g2_records if t.get("flow_score") is not None]
    sg13g2_sem_scores = [t["semantics_score"] for t in sg13g2_records if t.get("semantics_score") is not None]
    matrix_flat = [cell for row in matrix_4x4 for cell in row]
    manifest: dict[str, Any] = {
        "version": _package_version(repo_root),
        "git_sha": _git_short_sha(repo_root),
        "cktir_flow_version": flow_ver,
        "cktir_flow_sha": flow_sha,
        "built_at_utc": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "mode": "full" if serdes_repo is not None else "offline",
        "all_bundle_zip": all_bundle_rel,
        "bode_svg": bode_svg,
        "semantics_comparison_json": "semantics_comparison_summary.json",
        "summary": {
            "serdes_passed": sum(1 for t in serdes_records if t["svs_equivalent"]),
            "serdes_total": len(serdes_records),
            "previews_rendered": sum(1 for t in serdes_records if t["preview_svg"]),
            "semantic_plan_rendered": sum(
                1 for t in serdes_records if str(t.get("layout_mode", "")).startswith("semantic-layout-plan")
            ),
            "sg13g2_total": len(sg13g2_records),
            "sg13g2_passed": sum(1 for t in sg13g2_records if t.get("hard_gates_passed")),
            "sg13g2_avg_score": round(sum(sg13g2_scores) / len(sg13g2_scores), 1) if sg13g2_scores else None,
            "sg13g2_semantics_avg_score": (
                round(sum(sg13g2_sem_scores) / len(sg13g2_sem_scores), 1) if sg13g2_sem_scores else None
            ),
            "semantics_total": sem_agg["total_modules"],
            "semantics_compiled": sem_agg["semantics_compiled"],
            "semantics_hard_gates_passed": sem_agg["semantics_hard_gates_passed"],
            "semantics_overlays_loaded": sem_agg["overlays_loaded"],
            "semantics_avg_score": sem_agg["avg_semantics_score"],
            "semantics_avg_delta_vs_auto": sem_agg["avg_delta_sem_vs_auto"],
            "semantics_avg_gap_vs_plan": sem_agg["avg_gap_sem_vs_plan"],
            "total_modules": sum(int(t["module_count"]) for t in serdes_records),
            "total_devices": sum(int(t["device_count"]) for t in serdes_records),
            "matrix_passed": sum(1 for c in matrix_flat if c["passed"]),
            "matrix_total": len(matrix_flat),
            "bode_max_delta_db": ac_db,
            "dc_max_delta_mv": dc_mv,
        },
        "serdes_tasks": serdes_records,
        "sg13g2_tasks": sg13g2_records,
        "migration_hops": hops,
        "matrix_4x4": matrix_4x4,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (out_dir / "index.html").write_text(render_index_html(manifest), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the cktir-eda GitHub Pages showcase.")
    parser.add_argument("--cktir-repo", type=Path, default=None, help="Path to why250/cktir checkout")
    parser.add_argument("--serdes-repo", type=Path, default=None, help="Path to why250/serdes_sky130 checkout")
    parser.add_argument("--sg13g2-repo", type=Path, default=None, help="Path to why250/SG13G2_2.4GHz_LC_VCO_FPLL checkout")
    parser.add_argument("--cktir-flow-repo", type=Path, default=None, help="Path to why250/cktir-flow checkout")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory (e.g. _site)")
    parser.add_argument("--render-mode", choices=("auto", "flow", "none"), default="auto")
    parser.add_argument("--overlays-dir", type=Path, default=None, help="Optional override directory for semantics overlays")
    parser.add_argument("--skip-ngspice", action="store_true", help="Skip live ngspice Bode simulation")
    args = parser.parse_args(argv)
    manifest = build_showcase(
        out_dir=args.out_dir,
        cktir_repo=args.cktir_repo,
        serdes_repo=args.serdes_repo,
        sg13g2_repo=args.sg13g2_repo,
        cktir_flow_repo=args.cktir_flow_repo,
        render_mode=args.render_mode,
        skip_ngspice=args.skip_ngspice,
        overlays_dir=args.overlays_dir,
    )
    print(json.dumps(manifest["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
