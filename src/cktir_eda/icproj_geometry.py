"""Clean-room Apache-2.0 reader for .geom.json, .icproj.json, and analog-canvas-eda-source-v3 -> ModuleGeometryPlan v2."""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from cktir.model import Design
from cktir.schematic.api import ModuleGeometryPlan, PlacedSymbolPlan, validate_geometry_plan

__all__ = ["load_icproj_geometry_plans"]

_GRID_STEP = 10.0
_EDA_SOURCE_V3_SCHEMA = "analog-canvas-eda-source-v3"
_CANONICAL_D4 = frozenset({"R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90"})
_SUPPORTED_ICPROJ_VERSIONS = frozenset({"1", "2", "1.0", "2.0", "93"})
_NON_CIRCUIT_TYPES = frozenset({"vdd-port", "vss-port", "ground", "gnd", "port", "net-label"})
_D4_MAP: dict[tuple[int, str], str] = {
    (0, "none"): "R0", (90, "none"): "R90", (180, "none"): "R180", (270, "none"): "R270",
    (0, "h"): "MY", (90, "h"): "MYR90", (180, "h"): "MX", (270, "h"): "MXR90",
    (0, "v"): "MX", (90, "v"): "MXR90", (180, "v"): "MY", (270, "v"): "MYR90",
}


def _finite_float(val: Any, label: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        raise ValueError(f"Expected finite numeric coordinate for {label}, got {val!r}")
    return float(val)


def _snap(val: float, grid_step: float = _GRID_STEP) -> float:
    return round(round(val / grid_step) * grid_step, 4)


def _to_d4_orient(orient: Any = None, rotation: Any = 0, mirror: Any = "none") -> str:
    if orient is not None:
        if not isinstance(orient, str) or orient.strip().upper() not in _CANONICAL_D4:
            raise ValueError(f"Unsupported D4 orientation: {orient!r}")
        return orient.strip().upper()
    if isinstance(rotation, bool) or not isinstance(rotation, (int, float)) or not math.isfinite(rotation):
        raise ValueError(f"Unsupported rotation value: {rotation!r}")
    rot_f = float(rotation)
    if abs(rot_f - round(rot_f)) > 1e-6 or int(round(rot_f)) % 90 != 0:
        raise ValueError(f"Rotation must be a multiple of 90 degrees, got {rotation!r}")
    rot = int(round(rot_f)) % 360
    ml = "none" if (mirror is None or mirror is False) else ("h" if mirror is True else (mirror.strip().lower() if isinstance(mirror, str) else None))
    m_key = "none" if ml in ("", "none", "false", "0") else ("h" if ml in ("horizontal", "h", "x", "my", "true") else ("v" if ml in ("vertical", "v", "y", "mx") else None))
    if m_key is None:
        raise ValueError(f"Unsupported mirror value: {mirror!r}")
    return _D4_MAP[(rot, m_key)]


def _parse_point(raw: Any, label: str, grid_step: float = _GRID_STEP) -> tuple[float, float]:
    if isinstance(raw, Mapping):
        if isinstance(raw.get("sourcePoint"), Mapping):
            raw = raw["sourcePoint"]
        if "x" not in raw or "y" not in raw:
            raise ValueError(f"Missing x/y coordinates in {label}: {raw!r}")
        return _snap(_finite_float(raw["x"], f"{label}.x"), grid_step), _snap(_finite_float(raw["y"], f"{label}.y"), grid_step)
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) and len(raw) == 2:
        return _snap(_finite_float(raw[0], f"{label}[0]"), grid_step), _snap(_finite_float(raw[1], f"{label}[1]"), grid_step)
    raise ValueError(f"Malformed coordinate point for {label}: {raw!r}")


def _parse_wires(
    raw_wires: Any,
    net_id_map: Mapping[str, str],
    *,
    grid_step: float = _GRID_STEP,
    allow_symbolic_routes: bool = False,
) -> dict[str, tuple[tuple[float, float, float, float], ...]]:
    buckets: dict[str, list[tuple[float, float, float, float]]] = {}
    seen_map: dict[str, set[tuple[float, float, float, float]]] = {}

    def _add(net: str, x1: float, y1: float, x2: float, y2: float) -> None:
        if x1 == x2 and y1 == y2:
            return
        dst, seen = buckets.setdefault(net, []), seen_map.setdefault(net, set())
        for s in ([(x1, y1, x2, y2)] if (x1 == x2 or y1 == y2) else [(x1, y1, x2, y1), (x2, y1, x2, y2)]):
            if s not in seen:
                seen.add(s)
                dst.append(s)

    if isinstance(raw_wires, Mapping):
        for net, segs in raw_wires.items():
            if not isinstance(segs, Sequence) or isinstance(segs, (str, bytes)):
                raise ValueError(f"Invalid wire list for net {net!r}")
            for i, seg in enumerate(segs):
                if not (isinstance(seg, Sequence) and not isinstance(seg, (str, bytes)) and len(seg) == 4):
                    raise ValueError(f"Malformed wire segment for net {net!r}: {seg!r}")
                _add(str(net), *(_snap(_finite_float(seg[k], f"wire[{net}][{i}][{k}]"), grid_step) for k in range(4)))
    elif isinstance(raw_wires, Sequence) and not isinstance(raw_wires, (str, bytes)):
        for i, item in enumerate(raw_wires):
            if (
                isinstance(item, Sequence)
                and not isinstance(item, (str, bytes))
                and len(item) == 2
                and isinstance(item[0], str)
                and isinstance(item[1], Sequence)
                and not isinstance(item[1], (str, bytes))
            ):
                net, segs = item[0], item[1]
                for j, seg in enumerate(segs):
                    if not (isinstance(seg, Sequence) and not isinstance(seg, (str, bytes)) and len(seg) == 4):
                        raise ValueError(f"Malformed wire segment for net {net!r}: {seg!r}")
                    _add(net, *(_snap(_finite_float(seg[k], f"wire[{net}][{j}][{k}]"), grid_step) for k in range(4)))
                continue
            if not isinstance(item, Mapping):
                raise ValueError(f"Malformed wire/route entry at index {i}")
            raw_net = item.get("net") or item.get("netName") or item.get("name") or item.get("netId")
            if not isinstance(raw_net, str) or not raw_net.strip():
                if allow_symbolic_routes and ("start" in item or "legs" in item or "end" in item):
                    continue
                raise ValueError(f"Wire/route entry at index {i} missing net identifier")
            net = net_id_map.get(raw_net, raw_net[4:] if raw_net.startswith("net:") else raw_net)
            if "start" in item and "steps" in item:
                steps = item["steps"]
                if not isinstance(steps, Sequence) or isinstance(steps, (str, bytes)):
                    raise ValueError(f"Malformed steps in route[{i}]")
                pts = [_parse_point(item["start"], f"route[{i}].start", grid_step), *(_parse_point(st, f"route[{i}].steps[{j}]", grid_step) for j, st in enumerate(steps))]
                for (x1, y1), (x2, y2) in zip(pts, pts[1:], strict=False):
                    _add(net, x1, y1, x2, y2)
            elif any(k in item for k in ("points", "polyline", "bends")):
                raw_pts = item.get("points") or item.get("polyline") or item.get("bends")
                if not isinstance(raw_pts, Sequence) or isinstance(raw_pts, (str, bytes)) or len(raw_pts) < 2:
                    raise ValueError(f"Malformed polyline in wire[{i}]")
                pts = [_parse_point(pt, f"wire[{i}].points[{j}]", grid_step) for j, pt in enumerate(raw_pts)]
                for (x1, y1), (x2, y2) in zip(pts, pts[1:], strict=False):
                    _add(net, x1, y1, x2, y2)
            elif "start" in item and "end" in item:
                _add(net, *_parse_point(item["start"], f"wire[{i}].start", grid_step), *_parse_point(item["end"], f"wire[{i}].end", grid_step))
            elif all(k in item for k in ("x1", "y1", "x2", "y2")):
                _add(net, *(_snap(_finite_float(item[k], f"wire[{i}].{k}"), grid_step) for k in ("x1", "y1", "x2", "y2")))
            else:
                raise ValueError(f"Unsupported wire/route structure at index {i}")
    elif raw_wires is not None:
        raise ValueError(f"Expected list or mapping for wires/routes, got {type(raw_wires).__name__}")
    return {net: tuple(segs) for net, segs in buckets.items() if segs}


def _parse_placements(
    raw_insts: Any,
    mod_name: str,
    *,
    grid_step: float = _GRID_STEP,
    skip_non_circuit: bool = False,
) -> dict[str, PlacedSymbolPlan]:
    if raw_insts is None:
        return {}
    if isinstance(raw_insts, Mapping):
        items = [(str(k), v) for k, v in raw_insts.items()]
    elif isinstance(raw_insts, Sequence) and not isinstance(raw_insts, (str, bytes)):
        items = [(None, v) for v in raw_insts]
    else:
        raise ValueError(f"Invalid instances container in module {mod_name!r}")

    placements: dict[str, PlacedSymbolPlan] = {}
    for i, (key_ref, item) in enumerate(items):
        if not isinstance(item, Mapping):
            raise ValueError(f"Malformed instance entry {i} in module {mod_name!r}")
        if skip_non_circuit:
            itype = str(item.get("type") or "").strip().lower()
            if itype in _NON_CIRCUIT_TYPES:
                continue
        ref = key_ref or item.get("reference") or item.get("ref") or item.get("name")
        if not ref and isinstance(item.get("id"), str):
            if skip_non_circuit:
                continue
            ref = item["id"][5:] if item["id"].startswith("inst:") else item["id"]
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError(f"Instance entry {i} in module {mod_name!r} missing reference")
        ref = ref.strip()
        if ref in placements:
            raise ValueError(f"Duplicate instance reference {ref!r} in module {mod_name!r}")
        pos_src = item.get("placement") or item.get("sourcePosition") or item.get("position") or item.get("coordinate") or item
        x, y = _parse_point(pos_src, f"{mod_name}.{ref}", grid_step)
        tf = item.get("sourceTransform") or item.get("transform") or {}
        if not isinstance(tf, Mapping):
            raise ValueError(f"Malformed transform for {mod_name}.{ref}")
        pos_map = pos_src if isinstance(pos_src, Mapping) else {}
        orient = _to_d4_orient(
            orient=item.get("orient") or item.get("orientation") or pos_map.get("orient") or tf.get("orient"),
            rotation=tf.get("rotation", pos_map.get("rotation", item.get("rotation", 0))),
            mirror=tf.get("mirror", pos_map.get("mirror", item.get("mirror", "none"))),
        )
        placements[ref] = PlacedSymbolPlan(ref=ref, x=x, y=y, orient=orient)
    return placements


def _parse_module_entry(
    entry: Any,
    idx: int,
    *,
    override_name: str | None = None,
    skip_non_circuit: bool = False,
    allow_symbolic_routes: bool = False,
) -> ModuleGeometryPlan:
    if not isinstance(entry, Mapping):
        raise ValueError(f"Malformed module entry at index {idx}")
    mod_name = override_name or entry.get("cellName") or entry.get("module") or entry.get("name") or entry.get("id")
    if not isinstance(mod_name, str) or not mod_name.strip():
        raise ValueError(f"Module entry at index {idx} missing module name")
    mod_name = mod_name.strip()
    net_id_map = {
        n["id"]: n["name"]
        for n in (entry.get("nets") or ())
        if isinstance(n, Mapping) and isinstance(n.get("id"), str) and isinstance(n.get("name"), str)
    }
    raw_insts = entry.get("instances") if "instances" in entry else entry.get("components")
    src_geom = entry.get("sourceGeometry")
    raw_wires = (
        entry.get("wires") if "wires" in entry else
        entry.get("routes") if "routes" in entry else
        (src_geom.get("routes") if isinstance(src_geom, Mapping) else None)
    )
    return ModuleGeometryPlan(
        module_name=mod_name,
        grid_step=_GRID_STEP,
        placements=_parse_placements(raw_insts, mod_name, skip_non_circuit=skip_non_circuit),
        wires=_parse_wires(raw_wires, net_id_map, allow_symbolic_routes=allow_symbolic_routes),
        geometry_plan_version=2,
    )


def _parse_geom_v2(raw: Mapping[str, Any]) -> ModuleGeometryPlan:
    mod_name = raw.get("module_name")
    if not isinstance(mod_name, str) or not mod_name.strip():
        raise ValueError("cktir-flow .geom.json missing non-empty 'module_name'")
    mod_name = mod_name.strip()
    raw_step = raw.get("grid_step")
    grid_step = _finite_float(raw_step, "grid_step") if raw_step is not None else _GRID_STEP
    if grid_step <= 0:
        raise ValueError(f"Expected positive grid_step, got {raw_step!r}")
    raw_insts = raw["placements"] if "placements" in raw else raw.get("elements")
    return ModuleGeometryPlan(
        module_name=mod_name,
        grid_step=grid_step,
        placements=_parse_placements(raw_insts, mod_name, grid_step=grid_step),
        wires=_parse_wires(raw.get("wires"), {}, grid_step=grid_step),
        geometry_plan_version=2,
    )


def _validate_schema_version(data: Mapping[str, Any]) -> str:
    schema = data.get("schema")
    if schema == _EDA_SOURCE_V3_SCHEMA:
        return "v3"
    if schema is not None and (not isinstance(schema, str) or not schema.lower().startswith(("analog-canvas-icproj", "icproj"))):
        raise ValueError(f"Unsupported schema: {schema!r}")
    if (
        schema is None
        and "documents" not in data
        and isinstance(data.get("module_name"), str)
        and (data.get("geometry_plan_version") == 2 or "elements" in data or "placements" in data)
    ):
        return "geom_v2"
    for key in ("schemaVersion", "formatVersion", "version"):
        if data.get(key) is not None and str(data[key]).strip() not in _SUPPORTED_ICPROJ_VERSIONS:
            raise ValueError(f"Unsupported .icproj.json {key}: {data[key]!r}")
    if "documents" in data:
        if str(data.get("schemaVersion", "")).strip() == "93":
            return "icproj_v93"
        return "icproj"
    raise ValueError("Unsupported geometry payload: expected .geom.json v2, 'analog-canvas-eda-source-v3', or .icproj.json 'documents[]'")


def _normalize_icproj_v93_refs(plan: ModuleGeometryPlan, expected: set[str]) -> ModuleGeometryPlan:
    """Normalize analog-canvas v93 wrapper prefixes (e.g. BVctrl->Vctrl, XSsw->Ssw) when unambiguously matching."""
    extra = set(plan.placements) - expected
    if not extra:
        return plan
    new_pl = dict(plan.placements)
    changed = False
    for ref in sorted(extra):
        if len(ref) >= 2 and ref[0] in ("B", "X") and ref[1:] in expected and ref[1:] not in new_pl:
            cand = ref[1:]
            new_pl[cand] = replace(new_pl.pop(ref), ref=cand)
            changed = True
    return replace(plan, placements=new_pl) if changed else plan


def load_icproj_geometry_plans(
    source: Path | Mapping[str, Any],
    design: Design | None = None,
) -> dict[str, ModuleGeometryPlan]:
    """Load .geom.json (cktir-flow), .icproj.json (analog-canvas), or eda-source-v3 layouts into ModuleGeometryPlan v2."""
    if isinstance(source, Path) and source.is_dir():
        files = sorted(
            p for p in source.rglob("*.json")
            if p.name.endswith((".geom.json", ".icproj.json", ".eda-source-v3.json"))
        )
        if not files:
            raise ValueError(f"No .geom.json, .icproj.json, or .eda-source-v3.json files found in {source}")
        merged: dict[str, ModuleGeometryPlan] = {}
        for fp in files:
            merged.update(load_icproj_geometry_plans(fp, design=design))
        return merged

    if isinstance(source, Path):
        try:
            raw = json.loads(source.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Malformed JSON in {source}: {exc}") from exc
    elif isinstance(source, Mapping):
        raw = source
    else:
        raise ValueError(f"Unsupported geometry source type: {type(source).__name__}")
    if not isinstance(raw, Mapping):
        raise ValueError("Geometry JSON root must be a JSON object")

    kind = _validate_schema_version(raw)
    plans: dict[str, ModuleGeometryPlan] = {}
    if kind == "geom_v2":
        plan = _parse_geom_v2(raw)
        plans[plan.module_name] = plan
    elif kind == "icproj_v93":
        entries = raw.get("documents")
        if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)) or not entries:
            raise ValueError("Expected non-empty list for documents")
        top_id = raw.get("topDocumentId")
        top_entry = next((e for e in entries if isinstance(e, Mapping) and e.get("id") == top_id), entries[0])
        top_name = raw.get("name") if isinstance(raw.get("name"), str) and raw.get("name", "").strip() else None
        plan = _parse_module_entry(
            top_entry,
            0,
            override_name=top_name,
            skip_non_circuit=True,
            allow_symbolic_routes=True,
        )
        plans[plan.module_name] = plan
    else:
        entries = raw.get("circuits") if kind == "v3" else raw.get("documents")
        if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
            raise ValueError(f"Expected list for {'circuits' if kind == 'v3' else 'documents'}")
        for idx, entry in enumerate(entries):
            plan = _parse_module_entry(entry, idx)
            if plan.module_name in plans:
                raise ValueError(f"Duplicate module geometry entry: {plan.module_name!r}")
            plans[plan.module_name] = plan

    if design is not None:
        if not design.ok:
            raise ValueError("Design has unresolved diagnostics")
        for mname, plan in list(plans.items()):
            if mname not in design.modules:
                continue
            mod = design.modules[mname]
            visual_devs = {r: d for r, d in mod.devices.items() if not (d.kind == "mutual" and not d.pins)}
            val_mod = replace(mod, devices=visual_devs) if len(visual_devs) != len(mod.devices) else mod
            expected = set(mod.devices) | set(mod.instances) | {a.raw_ref for a in mod.device_arrays} | {a.raw_name for a in mod.instance_arrays}
            if kind == "icproj_v93":
                plan = _normalize_icproj_v93_refs(plan, expected)
                plans[mname] = plan
            errs = validate_geometry_plan(plan, val_mod)
            extra = sorted(set(plan.placements) - expected)
            if extra:
                errs.append(f"Unexpected placement refs not in module {mname!r}: {extra}")
            if errs:
                raise ValueError(f"Geometry plan mismatch for module {mname!r}: {'; '.join(errs)}")
    return plans
