"""Clean-room Portable Canvas JSON exporter (`flow-canvas`) consuming ModuleGeometryPlan."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cktir.model import Design, Module

from .backend_rnl import (
    GRID_UNIT,
    _coerce_geometry_plan,
    _compile_geometry_with_flow,
    _plan_viewbox,
    extract_geometry_plan,
)

DEFAULT_SYMBOL_MAP: dict[str, str] = {
    "nmos": "analog.nmos4",
    "pmos": "analog.pmos4",
    "res": "passive.resistor",
    "cap": "passive.capacitor",
    "ind": "passive.inductor",
    "diode": "analog.diode",
    "npn": "analog.npn",
    "pnp": "analog.pnp",
    "vsrc": "source.vdc",
    "isrc": "source.idc",
    "vcvs": "source.vcvs",
    "vccs": "source.vccs",
    "ccvs": "source.ccvs",
    "cccs": "source.cccs",
    "switch": "analog.switch",
    "vswitch": "analog.switch",
    "tcoil": "passive.inductor",
    "tline": "passive.tline",
    "subckt": "hierarchy.block",
}


def _norm_xy(x: float, y: float, *, vb_x: float, vb_y: float, y_max: float, invert_y: bool) -> list[int]:
    return [round(x - vb_x), round((y_max - y) if invert_y else (y - vb_y))]


def _norm_bbox(
    bbox: tuple[float, float, float, float], *, vb_x: float, vb_y: float, y_max: float, invert_y: bool
) -> list[int]:
    x1, y1 = _norm_xy(bbox[0], bbox[1], vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y)
    x2, y2 = _norm_xy(bbox[2], bbox[3], vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y)
    return [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]


def _build_component_pins(
    ref: str,
    pin_bindings: Mapping[str, str],
    sym: Any | None,
    fallback_xy: tuple[int, int],
    nets_map: dict[str, list[dict[str, str]]],
    *,
    vb_x: float,
    vb_y: float,
    y_max: float,
    invert_y: bool,
) -> dict[str, dict[str, Any]]:
    raw_pins = getattr(sym, "pins", ()) if sym is not None else ()
    sym_pins = dict(raw_pins) if raw_pins else {}
    pins: dict[str, dict[str, Any]] = {}
    for pin_name in sorted(pin_bindings):
        net_name = pin_bindings[pin_name]
        pin_xy = (
            _norm_xy(*sym_pins[pin_name], vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y)
            if pin_name in sym_pins
            else [fallback_xy[0], fallback_xy[1]]
        )
        pins[pin_name] = {"net": net_name, "position": pin_xy}
        nets_map.setdefault(net_name, []).append({"ref": ref, "pin": pin_name})
    return pins


def export_geometry_canvas_json(
    module: Module,
    plan: Any,
    *,
    symbol_map: Mapping[str, str] | None = None,
    invert_y: bool = False,
) -> dict[str, Any]:
    """Serialize a solved ModuleGeometryPlan into a clean-room Portable Canvas JSON dict."""
    resolved_symbols = dict(DEFAULT_SYMBOL_MAP)
    if symbol_map:
        resolved_symbols.update(symbol_map)

    vb_x, vb_y, vb_w, vb_h = _plan_viewbox(plan)
    y_max = vb_y + vb_h
    placements, wires = extract_geometry_plan(plan, invert_y=invert_y)
    components: list[dict[str, Any]] = []
    nets_map: dict[str, list[dict[str, str]]] = {}

    for ref in sorted(module.devices):
        dev = module.devices[ref]
        sym = plan.placements.get(ref)
        x, y, orient, role = placements.get(ref, (0, 0, "R0", "general"))
        sym_bbox = getattr(sym, "bbox", None) if sym is not None else None
        bbox = (
            _norm_bbox(sym_bbox, vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y)
            if sym_bbox is not None
            else [x, y, x, y]
        )
        pins = _build_component_pins(
            ref, dev.pins, sym, (x, y), nets_map, vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y
        )
        comp: dict[str, Any] = {
            "ref": ref,
            "category": "device",
            "kind": dev.kind,
            "symbol_id": resolved_symbols.get(dev.kind, f"custom.{dev.kind}"),
            "position": [x, y],
            "bbox": bbox,
            "orient": orient,
            "role": role,
            "params": {k: dev.params[k] for k in sorted(dev.params)},
            "pins": pins,
        }
        if dev.variant:
            comp["variant"] = dev.variant
        if dev.value is not None:
            comp["value"] = dev.value
        components.append(comp)

    for iname in sorted(module.instances):
        inst = module.instances[iname]
        sym = plan.placements.get(iname)
        x, y, orient, role = placements.get(iname, (0, 0, "R0", "instance"))
        sym_bbox = getattr(sym, "bbox", None) if sym is not None else None
        bbox = (
            _norm_bbox(sym_bbox, vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y)
            if sym_bbox is not None
            else [x, y, x, y]
        )
        pins = _build_component_pins(
            iname, inst.pin_bindings, sym, (x, y), nets_map, vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y
        )
        components.append(
            {
                "ref": iname,
                "category": "instance",
                "kind": "subckt",
                "module": inst.module_name,
                "symbol_id": resolved_symbols.get("subckt", "hierarchy.block"),
                "position": [x, y],
                "bbox": bbox,
                "orient": orient,
                "role": role,
                "params": {k: inst.param_bindings[k] for k in sorted(inst.param_bindings)},
                "pins": pins,
            }
        )

    power_rails = set(getattr(plan, "power_rails", ()))
    ground_rails = set(getattr(plan, "ground_rails", ()))
    left_port_xy = dict(getattr(plan, "local_left_ports", ()))
    right_port_xy = dict(getattr(plan, "local_right_ports", ()))
    ports: list[dict[str, Any]] = []
    for port_name in sorted(module.ports):
        port = module.ports[port_name]
        if port_name in left_port_xy:
            side, pos = "left", _norm_xy(*left_port_xy[port_name], vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y)
        elif port_name in right_port_xy:
            side, pos = "right", _norm_xy(*right_port_xy[port_name], vb_x=vb_x, vb_y=vb_y, y_max=y_max, invert_y=invert_y)
        else:
            side = "rail" if (port_name in power_rails or port_name in ground_rails) else "unplaced"
            pos = [0, 0]
        ports.append({"name": port_name, "direction": port.direction, "category": port.category, "side": side, "position": pos})

    nets = [
        {
            "name": net_name,
            "is_power": net_name in power_rails,
            "is_ground": net_name in ground_rails,
            "connections": sorted(conns, key=lambda c: (c["ref"], c["pin"])),
        }
        for net_name, conns in sorted(nets_map.items())
    ]

    return {
        "format": "cktir-flow.portable-canvas",
        "version": "1.0",
        "generator": "cktir-flow",
        "module": module.name,
        "coordinate_system": {
            "grid_unit": round(plan.grid_step) if getattr(plan, "grid_step", 0) else GRID_UNIT,
            "origin": [0, 0],
            "y_axis": "up" if invert_y else "down",
            "width": round(vb_w),
            "height": round(vb_h),
        },
        "rails": {"power": sorted(power_rails), "ground": sorted(ground_rails)},
        "ports": ports,
        "components": components,
        "nets": nets,
        "wires": [{"x1": x1, "y1": y1, "x2": x2, "y2": y2} for x1, y1, x2, y2 in wires],
    }


def export_snapshot_canvas_json(
    module: Module,
    source: Any,
    *,
    symbol_map: Mapping[str, str] | None = None,
    invert_y: bool = False,
) -> dict[str, Any]:
    """Serialize a ModuleGeometryPlan (or legacy PassSnapshot) into Portable Canvas JSON."""
    plan = _coerce_geometry_plan(source, module)
    return export_geometry_canvas_json(module, plan, symbol_map=symbol_map, invert_y=invert_y)


def export_design_canvas_json(
    design: Design,
    *,
    solver: str = "flow",
    symbol_map: Mapping[str, str] | None = None,
    invert_y: bool = False,
    config: Any | None = None,
) -> dict[str, Any]:
    """Compile every module in a CktIR Design with cktir-flow and emit a multi-cell Portable Canvas JSON bundle."""
    if not design.ok:
        raise ValueError("Cannot export Portable Canvas JSON for an invalid CktIR Design.")
    ordered_names = [m for m in sorted(design.modules) if m != design.root.name] + [design.root.name]
    cells = {
        mod_name: export_geometry_canvas_json(
            design.modules[mod_name],
            _compile_geometry_with_flow(design.modules[mod_name], solver=solver, config=config),
            symbol_map=symbol_map,
            invert_y=invert_y,
        )
        for mod_name in ordered_names
    }
    return {
        "format": "cktir-flow.portable-canvas-bundle",
        "version": "1.0",
        "generator": "cktir-flow",
        "root": design.root.name,
        "cells": cells,
    }


class FlowCanvasJsonBackend:
    """CktIR backend plugin (`flow-canvas`) exporting ModuleGeometryPlan geometry as Portable Canvas JSON."""

    name: str = "flow-canvas"

    def __init__(
        self,
        *,
        solver: str = "flow",
        symbol_map: Mapping[str, str] | None = None,
        invert_y: bool = False,
        config: Any | None = None,
    ) -> None:
        self.solver = solver
        self.symbol_map = dict(symbol_map) if symbol_map is not None else None
        self.invert_y = invert_y
        self.config = config

    def emit_netlist(self, design: Design) -> str:
        payload = export_design_canvas_json(
            design, solver=self.solver, symbol_map=self.symbol_map, invert_y=self.invert_y, config=self.config
        )
        return json.dumps(payload, sort_keys=True, indent=2) + "\n"

    def materialize(self, design: Design, out_dir: Path) -> list[Path]:
        if not design.ok:
            raise ValueError("Cannot materialize flow-canvas file for invalid design.")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{design.root.name}.canvas.json"
        out_path.write_text(self.emit_netlist(design), encoding="utf-8")
        return [out_path]


from .backend_eda_source_v3 import export_eda_source_v3  # noqa: E402, F401
