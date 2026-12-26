"""Shared semantics overlay loader, 3-mode cktir-flow compiler, and comparison metrics harness."""
from __future__ import annotations

import inspect
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from cktir.model import Module

_SCRIPTS_DIR = Path(__file__).resolve().parent
DEFAULT_OVERLAYS_DIR = _SCRIPTS_DIR / "semantics_overlays"

_FORBIDDEN_OVERLAY_KEYS: frozenset[str] = frozenset(
    {"x", "y", "col", "row", "placements", "slots", "grid", "coords", "coordinates", "bbox"}
)
_HARD_GATE_FIELDS: tuple[str, ...] = (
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


def _find_forbidden_keys(obj: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_path = f"{path}.{k}" if path else str(k)
            if str(k).lower() in _FORBIDDEN_OVERLAY_KEYS:
                found.append(key_path)
            found.extend(_find_forbidden_keys(v, key_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_find_forbidden_keys(item, f"{path}[{idx}]"))
    return found


def validate_coordinate_free_overlay(doc: dict[str, Any], source_name: str = "<overlay>") -> None:
    """Ensure a semantics overlay strictly follows coordinate-free cktir-semantics/v0.2."""
    schema = str(doc.get("schema") or "")
    if schema != "cktir-semantics/v0.2":
        raise ValueError(f"{source_name}: expected schema 'cktir-semantics/v0.2', got {schema!r}")
    forbidden = _find_forbidden_keys(doc)
    if forbidden:
        raise ValueError(f"{source_name}: coordinate/layout keys forbidden in semantics overlay: {forbidden}")


def resolve_overlays_dir(
    cktir_repo: Path | None = None,
    overlays_dir: Path | None = None,
) -> Path | None:
    """Resolve the SSOT semantics overlay directory (explicit override > cktir SSOT > local fallback)."""
    if overlays_dir is not None:
        return overlays_dir
    if cktir_repo is not None:
        ssot = cktir_repo / "benchmarks" / "external_rf" / "semantics_overlays"
        if ssot.is_dir():
            return ssot
    if DEFAULT_OVERLAYS_DIR.is_dir():
        return DEFAULT_OVERLAYS_DIR
    return None


def load_semantics_overlay(
    task_id: str,
    overlays_dir: Path | None = None,
    *,
    cktir_repo: Path | None = None,
) -> tuple[dict[str, Any] | None, Path | None]:
    """Load and validate an optional clean-room coordinate-free semantics overlay for task_id."""
    base = resolve_overlays_dir(cktir_repo=cktir_repo, overlays_dir=overlays_dir)
    if base is None:
        return None, None
    overlay_path = base / f"{task_id}.semantics.json"
    if not overlay_path.is_file():
        return None, None
    doc = json.loads(overlay_path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"{overlay_path.name}: overlay must be a JSON object")
    validate_coordinate_free_overlay(doc, overlay_path.name)
    return doc, overlay_path


def attach_semantics_overlay(
    module: Module, overlay: dict[str, Any] | None
) -> tuple[Module, dict[str, Any] | None]:
    """Return a copy of module with optional overlay attached, plus cktir.semantics audit summary."""
    if overlay is None:
        return module, None
    extra_constraints = overlay.get("constraints")
    sem_payload = {k: v for k, v in overlay.items() if k != "constraints"}
    new_constraints = dict(getattr(module, "constraints", None) or {})
    if isinstance(extra_constraints, dict):
        new_constraints.update(extra_constraints)
    updated = replace(module, semantics=sem_payload, constraints=new_constraints)
    audit_dict: dict[str, Any] | None = None
    try:
        from cktir.semantics import audit_semantics

        rep = audit_semantics(updated, include_advisories=True)
        audit_dict = {
            "ok": bool(rep.ok),
            "fresh_count": int(rep.fresh_count),
            "stale_count": int(rep.stale_count),
            "dangling_count": int(rep.dangling_count),
            "warning_count": int(rep.warning_count),
            "advisory_count": int(rep.advisory_count),
            "warnings": [d.message for d in rep.diagnostics if d.severity in ("warning", "error")],
        }
    except ImportError:
        audit_dict = None
    return updated, audit_dict


def strip_module_semantics(module: Module) -> Module:
    """Return a semantics-free copy of module for strict Mode A (zero-hint auto) isolation."""
    if hasattr(module, "semantics"):
        return replace(module, semantics={})
    return module


def compiler_supports_cktir_semantics(compiler_cls: Any) -> bool:
    """Check whether FlowSchematicCompiler.compile accepts use_cktir_semantics."""
    try:
        sig = inspect.signature(compiler_cls.compile)
        return "use_cktir_semantics" in sig.parameters
    except (TypeError, ValueError):
        return False


def extract_compiled_metrics(compiled: Any, root_module: Module) -> dict[str, Any]:
    """Extract calibrated Layer D score, hard gates, and routing diagnostics."""
    try:
        from cktir_flow.layer_d import evaluate_compiled_schematic

        report = evaluate_compiled_schematic(compiled, root_module)
        nonzero_gates = {
            f: int(getattr(report.hard_gates, f))
            for f in _HARD_GATE_FIELDS
            if int(getattr(report.hard_gates, f, 0)) > 0
        }
        diag = {k: float(v) for k, v in dict(report.diagnostics).items()}
        metrics = getattr(compiled, "metrics", None)
        return {
            "flow_score": round(float(report.score), 1),
            "hard_gates_passed": bool(report.hard_gates.passed),
            "tier": int(report.tier),
            "stubbed_nets": int(getattr(metrics, "distant_net_stubs", 0) or 0),
            "aspect_ratio": round(float(getattr(metrics, "aspect_ratio", 0.0) or 0.0), 2),
            "area_utilization": round(float(getattr(metrics, "area_utilization", 0.0) or 0.0), 3),
            "wire_crossings": int(diag.get("wire_wire_crossings", 0)),
            "wire_bends": int(diag.get("wire_bends", 0)),
            "text_crossings": int(diag.get("text_crossings", 0)),
            "off_grid_segs": int(diag.get("off_grid_segs", 0)),
            "short_jog_stubs": int(diag.get("short_jog_stubs", 0)),
            "parallel_double_lines": int(diag.get("parallel_double_lines", 0)),
            "nonzero_hard_gates": nonzero_gates,
        }
    except Exception:  # noqa: BLE001
        metrics = getattr(compiled, "metrics", None)
        score = round(float(metrics.layout_score), 1) if metrics is not None else None
        return {
            "flow_score": score,
            "hard_gates_passed": bool(getattr(metrics, "hard_gates_passed", False)) if metrics is not None else None,
            "tier": None,
            "stubbed_nets": int(getattr(metrics, "distant_net_stubs", 0) or 0) if metrics is not None else None,
            "aspect_ratio": round(float(getattr(metrics, "aspect_ratio", 0.0) or 0.0), 2) if metrics is not None else None,
            "area_utilization": round(float(getattr(metrics, "area_utilization", 0.0) or 0.0), 3) if metrics is not None else None,
            "wire_crossings": None,
            "wire_bends": int(getattr(metrics, "wire_bends", 0) or 0) if metrics is not None else None,
            "text_crossings": None,
            "off_grid_segs": None,
            "short_jog_stubs": None,
            "parallel_double_lines": None,
            "nonzero_hard_gates": {},
        }


def compile_flow_mode(
    module: Module,
    *,
    svg_path: Path | None,
    svg_rel: str | None,
    render_mode: str,
    semantic_plan: dict[str, Any] | None = None,
    strict_semantic_plan: bool = False,
    use_cktir_semantics: bool = False,
    col_pitch: int | None = None,
    row_pitch: int | None = None,
    sketch_dir: Path | str | None = None,
) -> tuple[Any | None, dict[str, Any] | None]:
    """Compile a single cktir-flow mode with graceful fallback for older cktir-flow wheels."""
    if render_mode == "none":
        return None, None
    try:
        from cktir_flow import FlowConfig, FlowSchematicCompiler
    except ImportError:
        if render_mode == "flow":
            raise
        return None, None

    cfg_params = inspect.signature(FlowConfig).parameters
    cfg_kwargs: dict[str, Any] = {"theme": "xschem"}
    if col_pitch is not None and "semantic_plan_col_pitch" in cfg_params:
        cfg_kwargs["semantic_plan_col_pitch"] = col_pitch
    if row_pitch is not None and "semantic_plan_row_pitch" in cfg_params:
        cfg_kwargs["semantic_plan_row_pitch"] = row_pitch
    if sketch_dir is not None and "sketch_dir" in cfg_params:
        cfg_kwargs["sketch_dir"] = sketch_dir
    compiler = FlowSchematicCompiler(FlowConfig(**cfg_kwargs))

    compile_params = inspect.signature(FlowSchematicCompiler.compile).parameters
    compile_kwargs: dict[str, Any] = {}
    if "semantic_plan" in compile_params:
        compile_kwargs["semantic_plan"] = semantic_plan
    if "strict_semantic_plan" in compile_params:
        compile_kwargs["strict_semantic_plan"] = strict_semantic_plan
    supported = compiler_supports_cktir_semantics(FlowSchematicCompiler)
    if use_cktir_semantics and supported:
        compile_kwargs["use_cktir_semantics"] = True

    try:
        compiled = compiler.compile(module, **compile_kwargs)
    except TypeError:
        compile_kwargs.pop("use_cktir_semantics", None)
        supported = False
        compiled = compiler.compile(module, **compile_kwargs)

    if svg_path is not None:
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(compiled.svg, encoding="utf-8")

    rec = extract_compiled_metrics(compiled, module)
    rec["svg"] = svg_rel if svg_path is not None else None
    if use_cktir_semantics:
        rec["supported"] = bool(supported)
    return compiled, rec


def _score_delta(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return round(float(a) - float(b), 1)


def build_semantics_comparison_summary(
    serdes_records: list[dict[str, Any]],
    sg13g2_records: list[dict[str, Any]],
    *,
    flow_version: str | None = None,
    flow_sha: str | None = None,
) -> dict[str, Any]:
    """Assemble the structured 3-way semantics_comparison_summary.json across both suites."""
    modules_out: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    def _collect(suite: str, records: list[dict[str, Any]]) -> None:
        for rec in records:
            cmp_block = rec.get("comparison") or {}
            auto_m = cmp_block.get("auto") or {}
            sem_m = cmp_block.get("semantics") or {}
            plan_m = cmp_block.get("plan") or {}
            auto_score = auto_m.get("flow_score")
            sem_score = sem_m.get("flow_score")
            plan_score = plan_m.get("flow_score") if plan_m else None
            delta_auto = _score_delta(sem_score, auto_score)
            gap_plan = _score_delta(sem_score, plan_score)
            entry = {
                "suite": suite,
                "task_id": rec["task_id"],
                "module": rec["module"],
                "device_count": rec.get("device_count", 0),
                "instance_count": rec.get("instance_count", 0),
                "svs_equivalent": rec.get("svs_equivalent", True),
                "semantics_overlay": rec.get("semantics_overlay"),
                "semantics_source": sem_m.get("source"),
                "semantics_audit": rec.get("semantics_audit"),
                "auto": auto_m or None,
                "semantics": sem_m or None,
                "plan": plan_m or None,
                "delta_sem_vs_auto": delta_auto,
                "gap_sem_vs_plan": gap_plan,
            }
            modules_out.append(entry)

            reasons: list[str] = []
            if sem_m and sem_m.get("hard_gates_passed") is False:
                reasons.append(f"hard_gate_fail:{sem_m.get('nonzero_hard_gates')}")
            if sem_m and (sem_m.get("stubbed_nets") or 0) > 0:
                reasons.append(f"stubbed_nets={sem_m.get('stubbed_nets')}")
            if delta_auto is not None and delta_auto < -2.0:
                reasons.append(f"regressed_vs_auto={delta_auto:+.1f}")
            if gap_plan is not None and gap_plan < -2.0:
                reasons.append(f"trails_plan={gap_plan:+.1f}")
            if reasons:
                gaps.append(
                    {
                        "suite": suite,
                        "task_id": rec["task_id"],
                        "module": rec["module"],
                        "auto_score": auto_score,
                        "semantics_score": sem_score,
                        "plan_score": plan_score,
                        "delta_sem_vs_auto": delta_auto,
                        "gap_sem_vs_plan": gap_plan,
                        "reasons": reasons,
                    }
                )

    _collect("sky130_serdes", serdes_records)
    _collect("ihp_sg13g2", sg13g2_records)

    sem_compiled = [m for m in modules_out if m["semantics"] and m["semantics"].get("flow_score") is not None]
    sem_hg_pass = [m for m in sem_compiled if m["semantics"].get("hard_gates_passed") is True]
    deltas_auto = [m["delta_sem_vs_auto"] for m in modules_out if m["delta_sem_vs_auto"] is not None]
    gaps_plan = [m["gap_sem_vs_plan"] for m in modules_out if m["gap_sem_vs_plan"] is not None]
    auto_scores = [m["auto"]["flow_score"] for m in modules_out if m["auto"] and m["auto"].get("flow_score") is not None]
    sem_scores = [m["semantics"]["flow_score"] for m in sem_compiled]
    plan_scores = [m["plan"]["flow_score"] for m in modules_out if m["plan"] and m["plan"].get("flow_score") is not None]

    return {
        "schema": "cktir-eda-semantics-comparison/v1",
        "cktir_flow_version": flow_version,
        "cktir_flow_sha": flow_sha,
        "aggregates": {
            "total_modules": len(modules_out),
            "semantics_compiled": len(sem_compiled),
            "semantics_hard_gates_passed": len(sem_hg_pass),
            "overlays_loaded": sum(1 for m in modules_out if m["semantics_overlay"]),
            "svs_passed": sum(1 for m in modules_out if m["svs_equivalent"]),
            "avg_auto_score": round(sum(auto_scores) / len(auto_scores), 1) if auto_scores else None,
            "avg_semantics_score": round(sum(sem_scores) / len(sem_scores), 1) if sem_scores else None,
            "avg_plan_score": round(sum(plan_scores) / len(plan_scores), 1) if plan_scores else None,
            "avg_delta_sem_vs_auto": round(sum(deltas_auto) / len(deltas_auto), 2) if deltas_auto else None,
            "avg_gap_sem_vs_plan": round(sum(gaps_plan) / len(gaps_plan), 2) if gaps_plan else None,
            "gap_count": len(gaps),
        },
        "gaps": gaps,
        "modules": modules_out,
    }
