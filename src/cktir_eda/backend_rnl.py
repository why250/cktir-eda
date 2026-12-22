"""Export CktIR ModuleGeometryPlan geometry to standard RNL 0.4 SPICE+RNL (.rnl.sp)."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from cktir.backend import SpiceBackend
from cktir.model import Design, Module

RnlDialect = Literal["rnl04", "legacy"]

GRID_UNIT = 20

_TWO_TERM_PINS: dict[str, int] = {
    "P": 1, "A": 1, "+": 1, "POS": 1, "1": 1,
    "N": 2, "K": 2, "-": 2, "NEG": 2, "2": 2,
}

SPICE_PIN_ORDER: dict[str, dict[str, int]] = {
    "nmos": {"D": 1, "G": 2, "S": 3, "B": 4},
    "pmos": {"D": 1, "G": 2, "S": 3, "B": 4},
    "res": _TWO_TERM_PINS,
    "cap": _TWO_TERM_PINS,
    "ind": _TWO_TERM_PINS,
    "diode": _TWO_TERM_PINS,
    "vsrc": _TWO_TERM_PINS,
    "isrc": _TWO_TERM_PINS,
    "npn": {"C": 1, "B": 2, "E": 3, "S": 4},
    "pnp": {"C": 1, "B": 2, "E": 3, "S": 4},
    "vcvs": {"P": 1, "N": 2, "CP": 3, "CN": 4},
    "vccs": {"P": 1, "N": 2, "CP": 3, "CN": 4},
    "ccvs": {"P": 1, "N": 2},
    "cccs": {"P": 1, "N": 2},
    "switch": {"P": 1, "N": 2, "CP": 3, "CN": 4},
    "vswitch": {"P": 1, "N": 2, "CP": 3, "CN": 4},
    "tcoil": {"P1": 1, "P2": 2, "CT": 3, "TAP": 3, "C": 3},
}


def _is_geometry_plan(obj: Any) -> bool:
    return hasattr(obj, "placements") and hasattr(obj, "wires") and hasattr(obj, "grid_step")


def _coerce_geometry_plan(source: Any, module: Module | None = None, *, grid_step: float = GRID_UNIT) -> Any:
    if _is_geometry_plan(source):
        return source
    try:
        from cktir_flow.compiler import geometry_plan_from_snapshot
    except ImportError as exc:
        raise ImportError(
            "Converting a PassSnapshot requires 'cktir-flow'. Install with: pip install \"cktir-eda[schematic]\""
        ) from exc
    return geometry_plan_from_snapshot(module, source, grid_step=grid_step)


def _compile_geometry_with_flow(module: Module, *, solver: str = "flow", config: Any | None = None) -> Any:
    try:
        from cktir_flow.compiler import FlowSchematicCompiler
    except ImportError as exc:
        raise ImportError(
            "Compiling schematic geometry for flow-rnl/flow-canvas requires 'cktir-flow'. "
            "Install with: pip install \"cktir-eda[schematic]\""
        ) from exc
    return FlowSchematicCompiler(config=config).compile_geometry(module, solver=solver)


def _plan_viewbox(plan: Any) -> tuple[float, float, float, float]:
    vb = getattr(plan, "viewbox", None)
    if vb is not None and len(vb) == 4:
        return (float(vb[0]), float(vb[1]), float(vb[2]), float(vb[3]))
    xs = [float(p.x) for p in plan.placements.values()]
    ys = [float(p.y) for p in plan.placements.values()]
    for segs in plan.wires.values():
        for x1, y1, x2, y2 in segs:
            xs.extend((float(x1), float(x2)))
            ys.extend((float(y1), float(y2)))
    if not xs or not ys:
        return (0.0, 0.0, 0.0, 0.0)
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    return (min_x, min_y, max_x - min_x, max_y - min_y)


def extract_geometry_plan(
    plan: Any,
    *,
    invert_y: bool = False,
) -> tuple[dict[str, tuple[int, int, str, str]], list[tuple[int, int, int, int]]]:
    """Extract normalized (x, y, orient, role) placements and orthogonal wire segments from a ModuleGeometryPlan."""
    vb_x, vb_y, _vb_w, vb_h = _plan_viewbox(plan)
    y_max = vb_y + vb_h

    def _norm_xy(x: float, y: float) -> tuple[int, int]:
        return round(x - vb_x), round((y_max - y) if invert_y else (y - vb_y))

    placements: dict[str, tuple[int, int, str, str]] = {}
    for ref, sym in sorted(plan.placements.items(), key=lambda kv: kv[0]):
        nx, ny = _norm_xy(sym.x, sym.y)
        placements[ref] = (nx, ny, getattr(sym, "orient", "R0"), getattr(sym, "role", "general"))

    wires: list[tuple[int, int, int, int]] = []
    seen: set[tuple[int, int, int, int]] = set()
    for segs in plan.wires.values():
        for x1, y1, x2, y2 in segs:
            nx1, ny1 = _norm_xy(x1, y1)
            nx2, ny2 = _norm_xy(x2, y2)
            seg = (nx1, ny1, nx2, ny2)
            if (nx1, ny1) != (nx2, ny2) and seg not in seen:
                seen.add(seg)
                wires.append(seg)
    return placements, wires


def extract_snapshot_geometry(
    source: Any,
    *,
    invert_y: bool = False,
) -> tuple[dict[str, tuple[int, int, str, str]], list[tuple[int, int, int, int]]]:
    """Backward-compatible helper accepting a ModuleGeometryPlan or legacy PassSnapshot."""
    plan = _coerce_geometry_plan(source, None)
    return extract_geometry_plan(plan, invert_y=invert_y)


def _device_pin_index(kind: str, pin_name: str, sorted_pins: list[str]) -> int:
    table = SPICE_PIN_ORDER.get(kind.lower())
    if table is not None and pin_name.upper() in table:
        return table[pin_name.upper()]
    return sorted_pins.index(pin_name) + 1


def _collect_net_terminals(module: Module, design: Design) -> dict[str, list[str]]:
    net_terms: dict[str, list[str]] = {}
    for ref in sorted(module.devices):
        dev = module.devices[ref]
        sorted_pins = sorted(dev.pins)
        for pin_name in sorted_pins:
            pin_idx = _device_pin_index(dev.kind, pin_name, sorted_pins)
            net_terms.setdefault(dev.pins[pin_name], []).append(f"#{ref}:{pin_idx}")
    for iname in sorted(module.instances):
        inst = module.instances[iname]
        target_mod = design.modules.get(inst.module_name)
        port_order = list(target_mod.ports) if target_mod is not None else sorted(inst.pin_bindings)
        port_idx = {pname: idx + 1 for idx, pname in enumerate(port_order)}
        fallback_pins = sorted(inst.pin_bindings)
        for pin_name in fallback_pins:
            pin_idx = port_idx.get(pin_name, fallback_pins.index(pin_name) + 1)
            net_terms.setdefault(inst.pin_bindings[pin_name], []).append(f"#{iname}:{pin_idx}")
    return net_terms


def _snap_grid_unique(nx: int, ny: int, grid_scale: float, occupied: set[tuple[int, int]]) -> tuple[int, int]:
    gx, gy = round(nx / grid_scale), round(ny / grid_scale)
    if (gx, gy) not in occupied:
        occupied.add((gx, gy))
        return gx, gy
    radius = 1
    while True:
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                if abs(dx) != radius and abs(dy) != radius:
                    continue
                cand = (gx + dx, gy + dy)
                if cand not in occupied:
                    occupied.add(cand)
                    return cand
        radius += 1


def _reserve_grid_near(gx: int, gy: int, occupied: set[tuple[int, int]]) -> tuple[int, int]:
    if (gx, gy) not in occupied:
        occupied.add((gx, gy))
        return gx, gy
    return _snap_grid_unique(gx, gy, 1.0, occupied)


def _emit_rnl04_cell(
    module: Module,
    design: Design,
    plan: Any,
    placements: dict[str, tuple[int, int, str, str]],
    *,
    include_wires: bool,
    grid_scale: float,
) -> list[str]:
    lines: list[str] = [f'* @RNL(cell="{module.name}") {{']
    occupied: set[tuple[int, int]] = set()
    ref_grid: dict[str, tuple[int, int]] = {}
    for ref, (nx, ny, orient, _role) in placements.items():
        gx, gy = _snap_grid_unique(nx, ny, grid_scale, occupied)
        ref_grid[ref] = (gx, gy)
        lines.append(f'*   #{ref} @PLACE({gx}, {gy}) => @ORIENT("{orient}");')

    if include_wires:
        net_terms = _collect_net_terminals(module, design)
        power_rails = set(getattr(plan, "power_rails", ()))
        ground_rails = set(getattr(plan, "ground_rails", ()))
        supply_idx = 0
        for rail in sorted(power_rails):
            if rail in net_terms:
                lines.append(f"*   &{rail} @ADD-TO $SUPPLY_NET_SET;")
                for term in net_terms[rail]:
                    supply_idx += 1
                    ref_name = term[1:].split(":", 1)[0]
                    bx, by = ref_grid.get(ref_name, (0, 0))
                    sx, sy = _reserve_grid_near(bx, by + 2, occupied)
                    sym = f"%s{supply_idx}"
                    lines.append(
                        f"*   {sym} = $SUPPLY @ATTACH {term}::net => @PLACE({sx}, {sy}); "
                        f"{term}::net @WIRE {{{term} {sym}:p}};"
                    )
        ground_idx = 0
        for rail in sorted(ground_rails - power_rails):
            if rail in net_terms:
                for term in net_terms[rail]:
                    ground_idx += 1
                    ref_name = term[1:].split(":", 1)[0]
                    bx, by = ref_grid.get(ref_name, (0, 0))
                    gx_pos, gy_pos = _reserve_grid_near(bx, by - 2, occupied)
                    sym = f"%g{ground_idx}"
                    lines.append(
                        f"*   {sym} = $GROUND @ATTACH {term}::net => @PLACE({gx_pos}, {gy_pos}); "
                        f"{term}::net @WIRE {{{term} {sym}:p}};"
                    )
        for net, terms in sorted(net_terms.items()):
            if net not in power_rails and net not in ground_rails and len(terms) >= 2:
                lines.append(f"*   &{net} @WIRE {{ {' '.join(terms)} }};")

    lines.append("* }")
    return lines


def _resolve_precompiled_plan(
    compiled_snapshots: Mapping[str, Any] | None,
    mod_name: str,
    mod: Module,
    grid_step: float,
) -> Any | None:
    if not compiled_snapshots or mod_name not in compiled_snapshots:
        return None
    entry = compiled_snapshots[mod_name]
    raw = entry[1] if isinstance(entry, tuple) else entry
    return _coerce_geometry_plan(raw, mod, grid_step=grid_step)


def export_snapshot_rnl(
    design: Design,
    *,
    solver: str = "flow",
    include_wires: bool = True,
    invert_y: bool = True,
    dialect: RnlDialect = "rnl04",
    grid_scale: float = GRID_UNIT,
    config: Any | None = None,
    compiled_snapshots: Mapping[str, Any] | None = None,
) -> str:
    """Compile every module in a CktIR Design with cktir-flow and emit SPICE+RNL."""
    if not design.ok:
        raise ValueError("Cannot export SPICE+RNL for an invalid CktIR Design.")
    if dialect not in ("rnl04", "legacy"):
        raise ValueError(f"Unknown RNL dialect {dialect!r}. Expected 'rnl04' or 'legacy'.")
    if grid_scale <= 0:
        raise ValueError(f"grid_scale must be positive, got {grid_scale!r}.")

    spice_text = SpiceBackend().emit_netlist(design)
    ordered_names = [m for m in sorted(design.modules) if m != design.root.name] + [design.root.name]
    step = float(getattr(config, "grid_unit", GRID_UNIT)) if config is not None else float(GRID_UNIT)

    def _get_plan(mod_name: str, mod: Module) -> Any:
        pre = _resolve_precompiled_plan(compiled_snapshots, mod_name, mod, step)
        if pre is not None:
            return pre
        return _compile_geometry_with_flow(mod, solver=solver, config=config)

    if dialect == "legacy":
        header = ['*# @VERSION("0.4")', '*# @GENERATOR("cktir-flow")']
        rnl_blocks: list[str] = []
        for mod_name in ordered_names:
            mod = design.modules[mod_name]
            plan = _get_plan(mod_name, mod)
            placements, wires = extract_geometry_plan(plan, invert_y=invert_y)
            rnl_blocks.append(f'*# @CELL("{mod.name}")')
            for ref, (x, y, orient, role) in placements.items():
                rnl_blocks.append(f'*# @PLACE("{ref}", x={x}, y={y}, orient="{orient}", role="{role}")')
            if include_wires:
                rnl_blocks.extend(f"*# @WIRE(x1={x1}, y1={y1}, x2={x2}, y2={y2})" for x1, y1, x2, y2 in wires)
        return "\n".join(header) + "\n" + spice_text + "\n" + "\n".join(rnl_blocks) + "\n"

    header = ['* @RNL(type="header") { @USE-PACKAGE(name="rnl-std-all", version="0.4"); @VERSION("0.4") }']
    rnl_blocks = []
    for mod_name in ordered_names:
        mod = design.modules[mod_name]
        plan = _get_plan(mod_name, mod)
        placements, _wires = extract_geometry_plan(plan, invert_y=invert_y)
        rnl_blocks.extend(
            _emit_rnl04_cell(mod, design, plan, placements, include_wires=include_wires, grid_scale=grid_scale)
        )
    return "\n".join(header) + "\n" + spice_text + "\n" + "\n".join(rnl_blocks) + "\n"


class FlowRnlBackend:
    """CktIR backend plugin (`flow-rnl`) exporting ModuleGeometryPlan geometry as SPICE+RNL (.rnl.sp)."""

    name: str = "flow-rnl"

    def __init__(
        self,
        *,
        solver: str = "flow",
        include_wires: bool = True,
        invert_y: bool = True,
        dialect: RnlDialect = "rnl04",
        grid_scale: float = GRID_UNIT,
        config: Any | None = None,
    ) -> None:
        self.solver = solver
        self.include_wires = include_wires
        self.invert_y = invert_y
        self.dialect: RnlDialect = dialect
        self.grid_scale = grid_scale
        self.config = config

    def emit_netlist(self, design: Design) -> str:
        return export_snapshot_rnl(
            design,
            solver=self.solver,
            include_wires=self.include_wires,
            invert_y=self.invert_y,
            dialect=self.dialect,
            grid_scale=self.grid_scale,
            config=self.config,
        )

    def materialize(self, design: Design, out_dir: Path) -> list[Path]:
        if not design.ok:
            raise ValueError("Cannot materialize flow-rnl file for invalid design.")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{design.root.name}.rnl.sp"
        out_path.write_text(self.emit_netlist(design), encoding="utf-8")
        return [out_path]
