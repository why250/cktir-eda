"""Upstream-driven Xschem subcircuit (.sym) symbol synthesis from ModuleGeometryPlan v2.

Synthesizes local subcircuit ``.sym`` files directly from scaled upstream ``keepout``,
``pins``, and ``pin_sides`` inverted into symbol-local coordinates so that placing the
instance with its upstream D4 ``orient`` (``rot``/``mir``) yields 0 pin offset error.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from cktir.model import Module

__all__ = [
    "UpstreamSubcircuitGeometry",
    "extract_subcircuit_symbol_geometry",
    "render_xschem_sym_from_upstream",
    "resolve_xschem_plan_scale",
]


@dataclass(frozen=True)
class UpstreamSubcircuitGeometry:
    """Canonical local-space subcircuit symbol geometry extracted from upstream .geom.json."""

    module_name: str
    local_keepout: tuple[float, float, float, float]
    local_pins: dict[str, tuple[float, float]]
    pin_sides: dict[str, str]
    symbol_hint: str = "box"


def _snap(val: float, grid_step: float) -> int:
    return int(round(round(val / grid_step) * grid_step))


def _inv_d4(dx: float, dy: float, orient: str) -> tuple[float, float]:
    """Invert a dihedral D4 orientation transform from world offset to symbol-local offset."""
    o = orient.upper()
    if o == "R0":
        return (dx, dy)
    if o == "R90":
        return (dy, -dx)
    if o == "R180":
        return (-dx, -dy)
    if o == "R270":
        return (-dy, dx)
    if o == "MY":
        return (-dx, dy)
    if o == "MX":
        return (dx, -dy)
    if o == "MYR90":
        return (-dy, -dx)
    if o == "MXR90":
        return (dy, dx)
    raise ValueError(f"Unsupported D4 orientation: {orient!r}")


def resolve_xschem_plan_scale(geometry_plans: Mapping[str, Any] | None) -> float:
    """Return the active Xschem sheet scale matching the first non-null plan's grid_step."""
    steps = [
        float(getattr(gp, "grid_step", 20.0) or 20.0)
        for gp in (geometry_plans or {}).values()
        if gp is not None
    ]
    base_step = steps[0] if steps else 20.0
    return (20.0 / base_step) if 0.0 < base_step < 20.0 else 1.0


def _infer_pin_sides_from_keepout(
    local_pins: Mapping[str, tuple[float, float]],
    local_ko: tuple[float, float, float, float],
) -> dict[str, str]:
    """Infer pin side (left/right/top/bottom) from position relative to local keepout."""
    kx1, ky1, kx2, ky2 = local_ko
    inferred: dict[str, str] = {}
    for pname, (lx, ly) in local_pins.items():
        dists = {
            "left": abs(lx - kx1),
            "right": abs(lx - kx2),
            "top": abs(ly - ky1),
            "bottom": abs(ly - ky2),
        }
        inferred[pname] = min(dists.items(), key=lambda kv: kv[1])[0]
    return inferred


def extract_subcircuit_symbol_geometry(
    geometry_plans: Mapping[str, Any] | None,
    *,
    design: Any | None = None,
) -> dict[str, UpstreamSubcircuitGeometry]:
    """Extract canonical local-space subcircuit symbol geometry per module_name from geometry plans.

    When upstream converters such as ``cktir_flow.sketch.lock_to_geometry_plan`` strip
    ``is_instance``, ``module_name``, or ``pin_sides``, pass *design* so instance identity
    is recovered from the IR and pin sides are inferred from local pin offsets vs. keepout.
    """
    if not geometry_plans:
        return {}
    design_mods = getattr(design, "modules", None) or {}
    sig_counts: dict[str, Counter[tuple[Any, ...]]] = {}
    sig_payload: dict[tuple[str, tuple[Any, ...]], UpstreamSubcircuitGeometry] = {}
    for plan_name, plan in geometry_plans.items():
        placements = getattr(plan, "placements", None) or {}
        mod = design_mods.get(plan_name) or design_mods.get(getattr(plan, "module_name", ""))
        mod_instances = getattr(mod, "instances", None) or {}
        for p_key, p in placements.items():
            ref = str(getattr(p, "ref", "") or p_key)
            ir_inst = mod_instances.get(ref) or (mod_instances.get(ref[5:]) if ref.startswith("inst:") else None)
            is_inst = bool(getattr(p, "is_instance", False)) or (ir_inst is not None)
            if not is_inst:
                continue
            mod_name = str(getattr(p, "module_name", "") or (ir_inst.module_name if ir_inst is not None else "")).strip()
            raw_pins = getattr(p, "pins", ()) or ()
            if not mod_name or not raw_pins:
                continue
            ox, oy = float(p.x), float(p.y)
            orient = str(getattr(p, "orient", "R0") or "R0").upper()
            local_pins: dict[str, tuple[float, float]] = {}
            for pname, (px, py) in raw_pins:
                lx, ly = _inv_d4(float(px) - ox, float(py) - oy, orient)
                local_pins[str(pname)] = (round(lx, 4), round(ly, 4))
            raw_ko = getattr(p, "keepout", None)
            if raw_ko is not None and len(raw_ko) == 4:
                corners = [
                    _inv_d4(float(kx) - ox, float(ky) - oy, orient)
                    for kx in (raw_ko[0], raw_ko[2])
                    for ky in (raw_ko[1], raw_ko[3])
                ]
                local_ko = (
                    round(min(c[0] for c in corners), 4),
                    round(min(c[1] for c in corners), 4),
                    round(max(c[0] for c in corners), 4),
                    round(max(c[1] for c in corners), 4),
                )
            else:
                xs = [pt[0] for pt in local_pins.values()]
                ys = [pt[1] for pt in local_pins.values()]
                local_ko = (min(xs), min(ys), max(xs), max(ys))
            pin_sides = {str(pn): str(sd).lower() for pn, sd in (getattr(p, "pin_sides", ()) or ())}
            if not pin_sides:
                pin_sides = _infer_pin_sides_from_keepout(local_pins, local_ko)
            hint = str(getattr(p, "symbol_hint", "") or "box").strip().lower()
            sig = (
                tuple(sorted(local_pins.items())),
                local_ko,
                tuple(sorted(pin_sides.items())),
                hint,
            )
            sig_counts.setdefault(mod_name, Counter())[sig] += 1
            sig_payload.setdefault(
                (mod_name, sig),
                UpstreamSubcircuitGeometry(
                    module_name=mod_name,
                    local_keepout=local_ko,
                    local_pins=local_pins,
                    pin_sides=pin_sides,
                    symbol_hint=hint,
                ),
            )
    return {
        mod_name: sig_payload[(mod_name, max(counts.items(), key=lambda kv: kv[1])[0])]
        for mod_name, counts in sig_counts.items()
    }


def render_xschem_sym_from_upstream(
    mod: Module,
    upstream_geom: UpstreamSubcircuitGeometry,
    *,
    scale: float = 3.0,
    grid_step: float = 10.0,
    fold_buses: bool = False,
) -> tuple[str, dict[str, tuple[float, float]]]:
    """Synthesize a local Xschem .sym directly from scaled upstream keepout and pin offsets."""
    from .xschem_sym import _header_lines, fold_module_port_buses

    if fold_buses:
        mod = fold_module_port_buses(mod)
    kx1, ky1, kx2, ky2 = (
        _snap(upstream_geom.local_keepout[0] * scale, grid_step),
        _snap(upstream_geom.local_keepout[1] * scale, grid_step),
        _snap(upstream_geom.local_keepout[2] * scale, grid_step),
        _snap(upstream_geom.local_keepout[3] * scale, grid_step),
    )
    if kx2 <= kx1:
        kx1, kx2 = -20, 20
    if ky2 <= ky1:
        ky1, ky2 = -20, 20

    local_ci = {k.lower(): v for k, v in upstream_geom.local_pins.items()}
    sides_ci = {k.lower(): v for k, v in upstream_geom.pin_sides.items()}

    scaled_pins: dict[str, tuple[int, int]] = {}
    missing_ports: list[str] = []
    for pname in mod.ports:
        raw_pt = upstream_geom.local_pins.get(pname) or local_ci.get(pname.lower())
        if raw_pt is not None:
            scaled_pins[pname] = (_snap(raw_pt[0] * scale, grid_step), _snap(raw_pt[1] * scale, grid_step))
        else:
            missing_ports.append(pname)

    step = max(10, int(round(grid_step)))
    for idx, pname in enumerate(missing_ports):
        scaled_pins[pname] = (kx2 + step, _snap(ky1 + idx * step * 2, grid_step))

    bx1, by1, bx2, by2 = kx1, ky1, kx2, ky2
    if any(px <= bx1 for px, _ in scaled_pins.values()) and (bx2 - (bx1 + step)) >= 20:
        bx1 += step
    if any(px >= bx2 for px, _ in scaled_pins.values()) and ((bx2 - step) - bx1) >= 20:
        bx2 -= step
    if any(py <= by1 for _, py in scaled_pins.values()) and (by2 - (by1 + step)) >= 20:
        by1 += step
    if any(py >= by2 for _, py in scaled_pins.values()) and ((by2 - step) - by1) >= 20:
        by2 -= step

    lines = _header_lines(mod)
    lines.extend(
        [
            f"L 4 {bx1} {by1} {bx2} {by1} {{}}",
            f"L 4 {bx2} {by1} {bx2} {by2} {{}}",
            f"L 4 {bx2} {by2} {bx1} {by2} {{}}",
            f"L 4 {bx1} {by2} {bx1} {by1} {{}}",
            f"T {{@name}} {bx1 + 4} {by1 - 16} 0 0 0.2 0.2 {{}}",
            f"T {{@symname}} {bx1 + 4} {by2 + 6} 0 0 0.18 0.18 {{}}",
        ]
    )

    pin_offsets: dict[str, tuple[float, float]] = {}
    for pname, port in mod.ports.items():
        px, py = scaled_pins[pname]
        pin_offsets[pname] = (float(px), float(py))
        side = upstream_geom.pin_sides.get(pname) or sides_ci.get(pname.lower()) or ""
        cx = min(max(px, bx1), bx2)
        cy = min(max(py, by1), by2)
        if side == "left":
            cx, cy = bx1, min(max(py, by1), by2)
        elif side == "right":
            cx, cy = bx2, min(max(py, by1), by2)
        elif side == "top":
            cx, cy = min(max(px, bx1), bx2), by1
        elif side == "bottom":
            cx, cy = min(max(px, bx1), bx2), by2
        if (cx, cy) != (px, py):
            lines.append(f"L 4 {cx} {cy} {px} {py} {{}}")
        # Keep top/bottom power rails as inout; signal pins strictly match .sch ipin/opin/iopin (avoids rc=10).
        if side in {"top", "bottom"}:
            pdir = "inout"
        else:
            pdir = port.direction if port.direction in {"in", "out", "inout"} else "inout"
        lines.append(f"B 5 {px - 2.5:.1f} {py - 2.5:.1f} {px + 2.5:.1f} {py + 2.5:.1f} {{name={pname} dir={pdir}}}")
        if side == "left" or (not side and px <= bx1):
            tx, ty = bx1 + 4, py - 5
        elif side == "right" or (not side and px >= bx2):
            tx, ty = bx2 - max(16, len(pname) * 6 + 4), py - 5
        elif side == "top" or (not side and py <= by1):
            tx, ty = px - max(6, len(pname) * 3), by1 + 4
        else:
            tx, ty = px - max(6, len(pname) * 3), by2 - 14
        lines.append(f"T {{{pname}}} {tx} {ty} 0 0 0.16 0.16 {{}}")

    return "\n".join(lines) + "\n", pin_offsets
