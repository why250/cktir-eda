"""Clean-room Xschem wire scaling, ink-bounds obstacle avoidance, and outward port/stub layout."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import median

from cktir.model import Module
from cktir.schematic.api import ModuleGeometryPlan, classify_visual_nets

__all__ = ["XschemObstacleBox", "XschemPinPlacement", "plan_xschem_ports_and_wires"]

_EPS = 1e-6
_PORT_SYMS = {"in": "devices/ipin.sym", "out": "devices/opin.sym", "inout": "devices/iopin.sym"}


@dataclass(frozen=True)
class XschemObstacleBox:
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    owner: str


@dataclass(frozen=True)
class XschemPinPlacement:
    sym_path: str
    x: int
    y: int
    rot: int
    mir: int
    name: str
    lab: str
    leader_wire: tuple[int, int, int, int] | None


def _snap_int(val: float, step: float) -> int:
    return int(round(round(val / step) * step))


def _norm_box(b: XschemObstacleBox) -> tuple[float, float, float, float]:
    return (min(b.x_min, b.x_max), min(b.y_min, b.y_max), max(b.x_min, b.x_max), max(b.y_min, b.y_max))


def _seg_crosses_box(x1: float, y1: float, x2: float, y2: float, box: XschemObstacleBox) -> bool:
    """Return True iff orthogonal segment (x1,y1)-(x2,y2) passes strictly through box interior."""
    bx0, by0, bx1, by1 = _norm_box(box)
    if abs(y1 - y2) <= _EPS:
        return (by0 + _EPS < y1 < by1 - _EPS) and (max(min(x1, x2), bx0) < min(max(x1, x2), bx1) - _EPS)
    if abs(x1 - x2) <= _EPS:
        return (bx0 + _EPS < x1 < bx1 - _EPS) and (max(min(y1, y2), by0) < min(max(y1, y2), by1) - _EPS)
    return True


def _seg_hits_any(x1: float, y1: float, x2: float, y2: float, boxes: Sequence[XschemObstacleBox]) -> bool:
    return any(_seg_crosses_box(x1, y1, x2, y2, b) for b in boxes)


def _point_clear(x: float, y: float, boxes: Sequence[XschemObstacleBox]) -> bool:
    for b in boxes:
        bx0, by0, bx1, by1 = _norm_box(b)
        if (bx0 - _EPS <= x <= bx1 + _EPS) and (by0 - _EPS <= y <= by1 + _EPS):
            return False
    return True


def _dedup_segs(segs: Sequence[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    out: list[tuple[int, int, int, int]] = []
    seen: set[tuple[int, int, int, int]] = set()
    for x1, y1, x2, y2 in segs:
        if x1 == x2 and y1 == y2:
            continue
        key = (x1, y1, x2, y2) if (x1, y1) <= (x2, y2) else (x2, y2, x1, y1)
        if key not in seen:
            seen.add(key)
            out.append((x1, y1, x2, y2))
    return out


def _plan_outward_stub(
    owner: str, px: int, py: int, net: str, idx: int,
    *, boxes: Sequence[XschemObstacleBox], box_by_owner: Mapping[str, XschemObstacleBox], step: int,
) -> XschemPinPlacement:
    """Place an outward-oriented lab_pin.sym with a 1-step leader wire clear of all symbol boxes."""
    ref_box = box_by_owner.get(owner)
    if ref_box is None and boxes:
        ref_box = min(boxes, key=lambda b: abs(px - 0.5 * (b.x_min + b.x_max)) + abs(py - 0.5 * (b.y_min + b.y_max)))
    if ref_box is not None:
        bx0, by0, bx1, by1 = _norm_box(ref_box)
        cx = 0.5 * (bx0 + bx1)
        h_pref = (-1, 0) if px <= cx else (1, 0)
        h_alt = (1, 0) if px <= cx else (-1, 0)
        if px <= bx0 + _EPS:
            preferred = [(-1, 0), (0, -1), (0, 1), (1, 0)]
        elif px >= bx1 - _EPS:
            preferred = [(1, 0), (0, -1), (0, 1), (-1, 0)]
        elif abs(py - by0) <= abs(by1 - py):
            preferred = [(0, -1), h_pref, h_alt, (0, 1)]
        else:
            preferred = [(0, 1), h_pref, h_alt, (0, -1)]
    else:
        cx, preferred = float(px), [(-1, 0), (1, 0), (0, -1), (0, 1)]

    dx, dy = preferred[0]
    lx, ly = px + dx * step, py + dy * step
    found = False
    for mult in (1, 2, 3):
        for cand_dx, cand_dy in preferred:
            cx_l, cy_l = px + cand_dx * step * mult, py + cand_dy * step * mult
            if _point_clear(cx_l, cy_l, boxes) and not _seg_hits_any(px, py, cx_l, cy_l, boxes):
                dx, dy, lx, ly = cand_dx, cand_dy, cx_l, cy_l
                found = True
                break
        if found:
            break
    mir = 1 if (dx > 0 or (dx == 0 and px > cx)) else 0
    return XschemPinPlacement("devices/lab_pin.sym", lx, ly, 0, mir, f"l_{idx}", net, (px, py, lx, ly))


def _route_orthogonal_clear(
    pts: Sequence[tuple[int, int]], boxes: Sequence[XschemObstacleBox], step: int,
) -> list[tuple[int, int, int, int]] | None:
    if len(pts) == 2:
        (x1, y1), (x2, y2) = pts
        cands: list[list[tuple[int, int, int, int]]] = (
            [[(x1, y1, x2, y2)]]
            if (x1 == x2 or y1 == y2)
            else [[(x1, y1, x2, y1), (x2, y1, x2, y2)], [(x1, y1, x1, y2), (x1, y2, x2, y2)]]
        )
        for k in range(1, 21):
            for sgn in (-1, 1):
                ym, xm = y1 + sgn * k * step, x1 + sgn * k * step
                cands.append([(x1, y1, x1, ym), (x1, ym, x2, ym), (x2, ym, x2, y2)])
                cands.append([(x1, y1, xm, y1), (xm, y1, xm, y2), (xm, y2, x2, y2)])
        for segs in cands:
            clean = _dedup_segs(segs)
            if clean and not any(_seg_hits_any(a, b, c, d, boxes) for a, b, c, d in clean):
                return clean
        return None

    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    base_y = _snap_int(float(median(ys)), float(step))
    x_lo, x_hi = min(xs), max(xs)
    for dy in [0, *(sgn * k * step for k in range(1, 21) for sgn in (-1, 1))]:
        ty = base_y + dy
        clean = _dedup_segs([(x_lo, ty, x_hi, ty), *((px, py, px, ty) for px, py in pts if py != ty)])
        if clean and not any(_seg_hits_any(a, b, c, d, boxes) for a, b, c, d in clean):
            return clean
    return None


def _scale_plan_wires(
    raw_segs: Sequence[Sequence[float]], scale: float, grid_step: float, boxes: Sequence[XschemObstacleBox],
) -> list[tuple[int, int, int, int]] | None:
    scaled: list[tuple[int, int, int, int]] = []
    for seg in raw_segs:
        if len(seg) != 4:
            return None
        x1, y1 = _snap_int(float(seg[0]) * scale, grid_step), _snap_int(float(seg[1]) * scale, grid_step)
        x2, y2 = _snap_int(float(seg[2]) * scale, grid_step), _snap_int(float(seg[3]) * scale, grid_step)
        if x1 == x2 and y1 == y2:
            continue
        if (x1 != x2 and y1 != y2) or _seg_hits_any(x1, y1, x2, y2, boxes):
            return None
        scaled.append((x1, y1, x2, y2))
    deduped = _dedup_segs(scaled)
    return deduped if deduped else None


def plan_xschem_ports_and_wires(
    mod: Module,
    *,
    placed_boxes: Sequence[XschemObstacleBox],
    pin_coords: Mapping[str, list[tuple[str, int, int, str]]],
    geometry_plan: ModuleGeometryPlan | None,
    grid_step: float = 20.0,
    max_wire_span: float = 320.0,
) -> tuple[list[tuple[int, int, int, int, str]], list[XschemPinPlacement]]:
    """Plan obstacle-free Xschem wires, outward lab_pin stubs, and left/right boundary port rails."""
    step = max(1, int(round(grid_step)))
    box_by_owner = {b.owner: b for b in placed_boxes}
    stub_nets = set(classify_visual_nets(mod).tier3_stub_nets)

    plan_wires = getattr(geometry_plan, "wires", None) if geometry_plan is not None else None
    plan_step = float(getattr(geometry_plan, "grid_step", grid_step) or grid_step) if geometry_plan is not None else grid_step
    scale = (grid_step / plan_step) if 0.0 < plan_step < grid_step else 1.0

    wires_out: list[tuple[int, int, int, int, str]] = []
    pins_out: list[XschemPinPlacement] = []
    stub_idx = 0

    for net in sorted(pin_coords):
        entries = pin_coords[net]
        if not entries:
            continue
        uniq_pts = list(dict.fromkeys((int(px), int(py)) for _, px, py, _ in entries))
        span = (
            (max(p[0] for p in uniq_pts) - min(p[0] for p in uniq_pts))
            + (max(p[1] for p in uniq_pts) - min(p[1] for p in uniq_pts))
            if len(uniq_pts) >= 2 else 0.0
        )
        routed: list[tuple[int, int, int, int]] | None = None
        if net not in stub_nets and span <= max_wire_span and len(uniq_pts) >= 2:
            if isinstance(plan_wires, Mapping) and plan_wires.get(net):
                routed = _scale_plan_wires(plan_wires[net], scale, grid_step, placed_boxes)
            if routed is None:
                routed = _route_orthogonal_clear(uniq_pts, placed_boxes, step)

        if routed:
            wires_out.extend((x1, y1, x2, y2, net) for x1, y1, x2, y2 in routed)
        else:
            for owner, px, py, _ in entries:
                stub_idx += 1
                pins_out.append(_plan_outward_stub(owner, int(px), int(py), net, stub_idx, boxes=placed_boxes, box_by_owner=box_by_owner, step=step))

    env_x_min = min((min(b.x_min, b.x_max) for b in placed_boxes), default=0.0)
    env_x_max = max((max(b.x_min, b.x_max) for b in placed_boxes), default=0.0)
    env_y_min = min((min(b.y_min, b.y_max) for b in placed_boxes), default=0.0)

    left_x = _snap_int(env_x_min - 3 * grid_step, grid_step)
    right_x = _snap_int(env_x_max + 3 * grid_step, grid_step)
    while not _point_clear(left_x, env_y_min, placed_boxes):
        left_x -= step
    while not _point_clear(right_x, env_y_min, placed_boxes):
        right_x += step

    rails: dict[int, list[tuple[float, str, str]]] = {0: [], 1: []}
    for pname, port in mod.ports.items():
        entries = pin_coords.get(pname, [])
        avg_y = sum(py for _, _, py, _ in entries) / len(entries) if entries else float("inf")
        rails[0 if port.direction == "in" else 1].append((avg_y, pname, _PORT_SYMS.get(port.direction, "devices/iopin.sym")))

    for mir, rail_x in ((0, left_x), (1, right_x)):
        used_y: set[int] = set()
        next_y = _snap_int(env_y_min, grid_step)
        for avg_y, pname, sym in sorted(rails[mir], key=lambda t: (t[0], t[1])):
            ty = _snap_int(avg_y, grid_step) if avg_y != float("inf") else next_y
            while ty in used_y or not _point_clear(rail_x, ty, placed_boxes):
                ty += 2 * step
            used_y.add(ty)
            next_y = max(next_y, ty + 2 * step)
            pins_out.append(XschemPinPlacement(sym, rail_x, ty, 0, mir, f"p_{pname}", pname, None))

    return wires_out, pins_out
