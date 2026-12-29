"""Clean-room Xschem wire scaling, ink-bounds obstacle avoidance, and outward port/stub layout."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from statistics import median

from cktir.model import Module
from cktir.schematic.api import ModuleGeometryPlan, classify_visual_nets

from .xschem_sym import xschem_sym_pin_dirs

__all__ = [
    "XschemObstacleBox", "XschemPinPlacement", "compact_geometry_plan_columns",
    "expand_xschem_plan_ink_spacing", "finalize_xschem_port_taps_and_stubs", "plan_xschem_ports_and_wires",
]

_EPS = 1e-6
_PORT_SYMS = {"in": "devices/ipin.sym", "out": "devices/opin.sym", "inout": "devices/iopin.sym"}
_TRUE_RAIL_RE = re.compile(
    r"^(?:(?:a|d|i|o|io|core|ana|dig|hv|lv|rf|pll)?(?:v(?:dd|cc|pwr|ss|ee|bb)|gnd|sub|bulk)(?:[a-z0-9_]*)|0)$",
    re.IGNORECASE,
)
_PinIndex = Mapping[int, Sequence[tuple[int, set[str]]]]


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


def _pt_on_seg(px: int, py: int, x1: int, y1: int, x2: int, y2: int) -> bool:
    return (y1 == y2 and py == y1 and min(x1, x2) <= px <= max(x1, x2)) or (x1 == x2 and px == x1 and min(y1, y2) <= py <= max(y1, y2))


def _segs_short(ax1: int, ay1: int, ax2: int, ay2: int, bx1: int, by1: int, bx2: int, by2: int) -> bool:
    ah, bh = (ay1 == ay2), (by1 == by2)
    if ah and bh:
        return ay1 == by1 and max(min(ax1, ax2), min(bx1, bx2)) <= min(max(ax1, ax2), max(bx1, bx2))
    if not ah and not bh:
        return ax1 == bx1 and max(min(ay1, ay2), min(by1, by2)) <= min(max(ay1, ay2), max(by1, by2))
    return _pt_on_seg(ax1, ay1, bx1, by1, bx2, by2) or _pt_on_seg(ax2, ay2, bx1, by1, bx2, by2) or _pt_on_seg(bx1, by1, ax1, ay1, ax2, ay2) or _pt_on_seg(bx2, by2, ax1, ay1, ax2, ay2)


def _seg_hits_foreign(
    x1: int, y1: int, x2: int, y2: int, net: str,
    pts_by_x: _PinIndex, pts_by_y: _PinIndex, all_segs: Sequence[tuple[int, int, int, int, str]],
) -> bool:
    if y1 == y2:
        lo, hi = (x1, x2) if x1 <= x2 else (x2, x1)
        if any(lo <= px <= hi and any(m != net for m in ns) for px, ns in pts_by_y.get(y1, ())):
            return True
    elif x1 == x2:
        lo, hi = (y1, y2) if y1 <= y2 else (y2, y1)
        if any(lo <= py <= hi and any(m != net for m in ns) for py, ns in pts_by_x.get(x1, ())):
            return True
    else:
        return True
    return any(m != net and _segs_short(x1, y1, x2, y2, bx1, by1, bx2, by2) for bx1, by1, bx2, by2, m in all_segs)


def _seg_blocked(
    x1: int, y1: int, x2: int, y2: int, net: str, boxes: Sequence[XschemObstacleBox],
    pts_by_x: _PinIndex, pts_by_y: _PinIndex, all_segs: Sequence[tuple[int, int, int, int, str]],
) -> bool:
    return any(_seg_crosses_box(x1, y1, x2, y2, b) for b in boxes) or _seg_hits_foreign(x1, y1, x2, y2, net, pts_by_x, pts_by_y, all_segs)


def _point_clear(x: float, y: float, boxes: Sequence[XschemObstacleBox]) -> bool:
    return not any(bx0 - _EPS <= x <= bx1 + _EPS and by0 - _EPS <= y <= by1 + _EPS for bx0, by0, bx1, by1 in (_norm_box(b) for b in boxes))


def _dedup_segs(segs: Sequence[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    out, seen = [], set()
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
    pts_by_x: _PinIndex | None = None, pts_by_y: _PinIndex | None = None, all_segs: Sequence[tuple[int, int, int, int, str]] = (),
    min_mult: int = 1,
) -> XschemPinPlacement:
    """Place an outward lab_pin.sym clear of boxes and foreign nets (never shorting foreign nets)."""
    px_idx, py_idx = pts_by_x or {}, pts_by_y or {}
    ref_box = box_by_owner.get(owner) or (
        min(boxes, key=lambda b: abs(px - 0.5 * (b.x_min + b.x_max)) + abs(py - 0.5 * (b.y_min + b.y_max))) if boxes else None
    )
    if ref_box is not None:
        bx0, by0, bx1, by1 = _norm_box(ref_box)
        cx = 0.5 * (bx0 + bx1)
        h_pref, h_alt = ((-1, 0), (1, 0)) if px <= cx else ((1, 0), (-1, 0))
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
    mults = (3, 2, 1) if min_mult >= 3 else ((2, 3, 1) if min_mult == 2 else (1, 2, 3))
    for check_boxes in (True, False):
        for mult in mults:
            for cand_dx, cand_dy in preferred:
                cx_l, cy_l = px + cand_dx * step * mult, py + cand_dy * step * mult
                if _seg_hits_foreign(px, py, cx_l, cy_l, net, px_idx, py_idx, all_segs):
                    continue
                if check_boxes and (not _point_clear(cx_l, cy_l, boxes) or any(_seg_crosses_box(px, py, cx_l, cy_l, b) for b in boxes)):
                    continue
                dx, dy, lx, ly = cand_dx, cand_dy, cx_l, cy_l
                mir = 1 if (dx > 0 or (dx == 0 and px > cx)) else 0
                return XschemPinPlacement("devices/lab_pin.sym", lx, ly, 0, mir, f"l_{idx}", net, (px, py, lx, ly))
    mir = 1 if (dx > 0 or (dx == 0 and px > cx)) else 0
    return XschemPinPlacement("devices/lab_pin.sym", lx, ly, 0, mir, f"l_{idx}", net, (px, py, lx, ly))


def _route_orthogonal_clear(
    pts: Sequence[tuple[int, int]], net: str, boxes: Sequence[XschemObstacleBox], step: int,
    pts_by_x: _PinIndex, pts_by_y: _PinIndex, all_segs: Sequence[tuple[int, int, int, int, str]],
) -> list[tuple[int, int, int, int]] | None:
    if len(pts) == 2:
        (x1, y1), (x2, y2) = pts
        cands: list[list[tuple[int, int, int, int]]] = (
            [[(x1, y1, x2, y2)]] if (x1 == x2 or y1 == y2)
            else [[(x1, y1, x2, y1), (x2, y1, x2, y2)], [(x1, y1, x1, y2), (x1, y2, x2, y2)]]
        )
        for k in range(1, 21):
            for sgn in (-1, 1):
                ym, xm = y1 + sgn * k * step, x1 + sgn * k * step
                cands.append([(x1, y1, x1, ym), (x1, ym, x2, ym), (x2, ym, x2, y2)])
                cands.append([(x1, y1, xm, y1), (xm, y1, xm, y2), (xm, y2, x2, y2)])
        for segs in cands:
            clean = _dedup_segs(segs)
            if clean and not any(_seg_blocked(a, b, c, d, net, boxes, pts_by_x, pts_by_y, all_segs) for a, b, c, d in clean):
                return clean
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    base_y, x_lo, x_hi = _snap_int(float(median(ys)), float(step)), min(xs), max(xs)
    for dy in [0, *(sgn * k * step for k in range(1, 21) for sgn in (-1, 1))]:
        ty = base_y + dy
        clean = _dedup_segs([(x_lo, ty, x_hi, ty), *((px, py, px, ty) for px, py in pts if py != ty)])
        if clean and not any(_seg_blocked(a, b, c, d, net, boxes, pts_by_x, pts_by_y, all_segs) for a, b, c, d in clean):
            return clean
    base_x, y_lo, y_hi = _snap_int(float(median(xs)), float(step)), min(ys), max(ys)
    for dx in [0, *(sgn * k * step for k in range(1, 21) for sgn in (-1, 1))]:
        tx = base_x + dx
        clean = _dedup_segs([(tx, y_lo, tx, y_hi), *((px, py, tx, py) for px, py in pts if px != tx)])
        if clean and not any(_seg_blocked(a, b, c, d, net, boxes, pts_by_x, pts_by_y, all_segs) for a, b, c, d in clean):
            return clean
    # MST pairwise fallback for multi-pin nets when a single global trunk hits obstacles/stubs.
    if len(pts) >= 3:
        connected: list[tuple[int, int]] = [pts[0]]
        remaining = list(pts[1:])
        tree_segs: list[tuple[int, int, int, int]] = []
        local_segs: list[tuple[int, int, int, int, str]] = list(all_segs)
        while remaining:
            best_pair: tuple[tuple[int, int], tuple[int, int]] | None = None
            best_dist = float("inf")
            for u in connected:
                for v in remaining:
                    d = abs(u[0] - v[0]) + abs(u[1] - v[1])
                    if d < best_dist:
                        best_dist = d
                        best_pair = (u, v)
            assert best_pair is not None
            u, v = best_pair
            leg = _route_orthogonal_clear([u, v], net, boxes, step, pts_by_x, pts_by_y, local_segs)
            if not leg:
                return None
            tree_segs.extend(leg)
            local_segs.extend((*seg, net) for seg in leg)
            connected.append(v)
            remaining.remove(v)
        return _dedup_segs(tree_segs) or None
    return None


def _scale_plan_wires(
    raw_segs: Sequence[Sequence[float]], net: str, scale: float, grid_step: float, boxes: Sequence[XschemObstacleBox],
    pts_by_x: _PinIndex, pts_by_y: _PinIndex, all_segs: Sequence[tuple[int, int, int, int, str]],
    required_pts: Sequence[tuple[int, int]] = (),
) -> list[tuple[int, int, int, int]] | None:
    # Xschem devices/nmos4, res, cap, ind, vsource have pin offsets on 10-unit half-grid (e.g. +/-30),
    # so snapping scaled plan wires to grid_step=20 disconnects pins by 10 units.
    wire_snap = min(grid_step, 10.0) if grid_step >= 20.0 else grid_step
    scaled: list[tuple[int, int, int, int]] = []
    for seg in raw_segs:
        if len(seg) != 4:
            return None
        x1, y1 = _snap_int(float(seg[0]) * scale, wire_snap), _snap_int(float(seg[1]) * scale, wire_snap)
        x2, y2 = _snap_int(float(seg[2]) * scale, wire_snap), _snap_int(float(seg[3]) * scale, wire_snap)
        if x1 == x2 and y1 == y2:
            continue
        if (x1 != x2 and y1 != y2) or _seg_blocked(x1, y1, x2, y2, net, boxes, pts_by_x, pts_by_y, all_segs):
            return None
        scaled.append((x1, y1, x2, y2))
    deduped = _dedup_segs(scaled)
    if not deduped:
        return None
    if required_pts and any(not any(_pt_on_seg(px, py, a, b, c, d) for a, b, c, d in deduped) for px, py in required_pts):
        return None
    return deduped


def plan_xschem_ports_and_wires(
    mod: Module, *, placed_boxes: Sequence[XschemObstacleBox],
    pin_coords: Mapping[str, list[tuple[str, int, int, str]]],
    geometry_plan: ModuleGeometryPlan | None, grid_step: float = 20.0, max_wire_span: float = 320.0,
) -> tuple[list[tuple[int, int, int, int, str]], list[XschemPinPlacement]]:
    """Plan obstacle-free Xschem wires, outward lab_pin stubs, and left/right boundary port rails."""
    step, box_by_owner = max(1, int(round(grid_step))), {b.owner: b for b in placed_boxes}
    net_cls = classify_visual_nets(mod)
    stub_nets = set(net_cls.tier3_stub_nets)
    tier1_nets = set(net_cls.tier1_signal_nets)
    plan_wires = getattr(geometry_plan, "wires", None) if geometry_plan is not None else None
    plan_step = float(getattr(geometry_plan, "grid_step", grid_step) or grid_step) if geometry_plan is not None else grid_step
    scale = (grid_step / plan_step) if 0.0 < plan_step < grid_step else 1.0
    eff_max_span = max_wire_span * scale
    # Never drop approved upstream non-rail signal wires (e.g. outp_b/outn_b, vp/vn) to stubs.
    upstream_signal_nets = (
        {str(n) for n, segs in plan_wires.items() if segs and not _TRUE_RAIL_RE.match(str(n))}
        if isinstance(plan_wires, Mapping)
        else set()
    )
    stub_nets -= upstream_signal_nets
    tier1_nets |= upstream_signal_nets

    pt_nets: dict[tuple[int, int], set[str]] = {}
    for n, entries in pin_coords.items():
        for _, px, py, _ in entries:
            pt_nets.setdefault((int(px), int(py)), set()).add(n)
    pts_by_x: dict[int, list[tuple[int, set[str]]]] = {}
    pts_by_y: dict[int, list[tuple[int, set[str]]]] = {}
    for (px, py), ns in pt_nets.items():
        pts_by_x.setdefault(px, []).append((py, ns))
        pts_by_y.setdefault(py, []).append((px, ns))

    wires_out: list[tuple[int, int, int, int, str]] = []
    all_segs: list[tuple[int, int, int, int, str]] = []
    pins_out: list[XschemPinPlacement] = []
    stub_idx = 0

    for net in sorted(pin_coords):
        entries = pin_coords[net]
        if not entries:
            continue
        uniq_pts = list(dict.fromkeys((int(px), int(py)) for _, px, py, _ in entries))
        span = (max(p[0] for p in uniq_pts) - min(p[0] for p in uniq_pts)) + (
            max(p[1] for p in uniq_pts) - min(p[1] for p in uniq_pts)
        ) if len(uniq_pts) >= 2 else 0.0
        routed: list[tuple[int, int, int, int]] | None = None
        if net not in stub_nets and len(uniq_pts) >= 2 and (net in tier1_nets or span <= eff_max_span):
            if isinstance(plan_wires, Mapping) and plan_wires.get(net):
                routed = _scale_plan_wires(
                    plan_wires[net], net, scale, grid_step, placed_boxes, pts_by_x, pts_by_y, all_segs, required_pts=uniq_pts,
                )
            if routed is None:
                routed = _route_orthogonal_clear(uniq_pts, net, placed_boxes, step, pts_by_x, pts_by_y, all_segs)
        if routed:
            for x1, y1, x2, y2 in routed:
                seg = (x1, y1, x2, y2, net)
                wires_out.append(seg)
                all_segs.append(seg)
        else:
            for owner, px, py, pin_name in entries:
                stub_idx += 1
                dev = mod.devices.get(owner)
                is_mos_bulk = dev is not None and dev.kind in ("nmos", "pmos") and pin_name == "B"
                pp = _plan_outward_stub(
                    owner, int(px), int(py), net, stub_idx, boxes=placed_boxes, box_by_owner=box_by_owner,
                    step=step, pts_by_x=pts_by_x, pts_by_y=pts_by_y, all_segs=all_segs,
                    min_mult=3 if is_mos_bulk else 1,
                )
                pins_out.append(pp)
                if pp.leader_wire is not None:
                    all_segs.append((*pp.leader_wire, net))
                    ns = pt_nets.setdefault((pp.x, pp.y), set())
                    if not ns:
                        pts_by_x.setdefault(pp.x, []).append((pp.y, ns))
                        pts_by_y.setdefault(pp.y, []).append((pp.x, ns))
                    ns.add(net)

    env_x_min = min((min(b.x_min, b.x_max) for b in placed_boxes), default=0.0)
    env_x_max = max((max(b.x_min, b.x_max) for b in placed_boxes), default=0.0)
    env_y_min = min((min(b.y_min, b.y_max) for b in placed_boxes), default=0.0)
    left_clear_x, right_clear_x = env_x_min, env_x_max
    for x1, _, x2, _, _ in wires_out:
        left_clear_x = min(left_clear_x, float(x1), float(x2))
        right_clear_x = max(right_clear_x, float(x1), float(x2))
    for pp in pins_out:
        if pp.sym_path == "devices/lab_pin.sym":
            text_w = max(40.0, len(pp.lab) * 8.0 + 16.0)
            if pp.mir == 0:
                left_clear_x = min(left_clear_x, float(pp.x) - text_w)
            else:
                right_clear_x = max(right_clear_x, float(pp.x) + text_w)
    left_x = _snap_int(min(env_x_min - 3 * grid_step, left_clear_x - 2 * grid_step), grid_step)
    right_x = _snap_int(max(env_x_max + 3 * grid_step, right_clear_x + 2 * grid_step), grid_step)
    while not _point_clear(left_x, env_y_min, placed_boxes):
        left_x -= step
    while not _point_clear(right_x, env_y_min, placed_boxes):
        right_x += step

    rails: dict[int, list[tuple[float, str, str]]] = {0: [], 1: []}
    sym_dirs = xschem_sym_pin_dirs(mod)
    for pname, port in mod.ports.items():
        pdir = sym_dirs.get(pname, port.direction)
        entries = pin_coords.get(pname, [])
        avg_y = sum(py for _, _, py, _ in entries) / len(entries) if entries else float("inf")
        rails[0 if pdir == "in" else 1].append((avg_y, pname, _PORT_SYMS.get(pdir, "devices/iopin.sym")))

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


def compact_geometry_plan_columns(
    geometry_plan: ModuleGeometryPlan | None,
    *,
    plan_scale: float,
    grid_step: float = 20.0,
    min_cols: int = 3,
    gap_threshold: float = 400.0,
    max_col_pitch: float = 280.0,
) -> ModuleGeometryPlan | None:
    """Compact over-expanded upstream X columns (e.g. 480-unit scaled pitch -> <=280) when no upstream wires exist.

    Pure-fidelity guard: any ModuleGeometryPlan carrying non-empty ``wires`` is returned verbatim
    so approved upstream placements and wire routes are never shifted or cleared.
    """
    placements = getattr(geometry_plan, "placements", None) if geometry_plan is not None else None
    if not placements:
        return geometry_plan
    wires = getattr(geometry_plan, "wires", None)
    if wires and any(segs for segs in wires.values()):
        return geometry_plan
    raw_xs = sorted({float(_snap_int(float(p.x) * plan_scale, grid_step)) for p in placements.values()})
    if len(raw_xs) < min_cols or not any((b - a) >= gap_threshold for a, b in zip(raw_xs, raw_xs[1:], strict=False)):
        return geometry_plan
    acc = raw_xs[0]
    x_remap: dict[float, float] = {raw_xs[0]: acc}
    for prev_x, cur_x in zip(raw_xs, raw_xs[1:], strict=False):
        acc += min(cur_x - prev_x, max_col_pitch)
        x_remap[cur_x] = float(_snap_int(acc, grid_step))
    if not any(x_remap[k] != k for k in x_remap):
        return geometry_plan
    new_pl = {
        k: replace(p, x=x_remap.get(float(_snap_int(float(p.x) * plan_scale, grid_step)), float(p.x) * plan_scale) / plan_scale)
        for k, p in placements.items()
    }
    return replace(geometry_plan, placements=new_pl, wires={})


def expand_xschem_plan_ink_spacing(
    geometry_plan: ModuleGeometryPlan | None,
    *,
    plan_scale: float,
    grid_step: float = 20.0,
    min_x_gap: float = 260.0,
    row_band: float = 120.0,
) -> ModuleGeometryPlan | None:
    """Inflate cramped same-row X spacing for Xschem symbol+text ink boxes without changing topology or dropping wires."""
    placements = getattr(geometry_plan, "placements", None) if geometry_plan is not None else None
    if not placements or len(placements) < 2 or plan_scale <= 0.0:
        return geometry_plan

    scaled_pts = [(k, float(_snap_int(float(p.x) * plan_scale, grid_step)), float(_snap_int(float(p.y) * plan_scale, grid_step))) for k, p in placements.items()]
    xs = sorted({x for _, x, _ in scaled_pts})
    if len(xs) < 2:
        return geometry_plan
    x_idx = {x: i for i, x in enumerate(xs)}
    gaps = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]

    # Check every pair occupying the same horizontal band; distribute any deficit proportionally to preserve symmetry.
    needed = list(gaps)
    for i in range(len(scaled_pts)):
        _, xa, ya = scaled_pts[i]
        ia = x_idx[xa]
        for j in range(i + 1, len(scaled_pts)):
            _, xb, yb = scaled_pts[j]
            if abs(ya - yb) > row_band or xa == xb:
                continue
            ib = x_idx[xb]
            lo, hi = (ia, ib) if ia < ib else (ib, ia)
            cur_span = sum(needed[lo:hi])
            if cur_span < min_x_gap:
                deficit = min_x_gap - cur_span
                base_span = sum(gaps[lo:hi]) or 1.0
                for g in range(lo, hi):
                    needed[g] += deficit * (gaps[g] / base_span)

    if all(abs(needed[i] - gaps[i]) < 1.0 for i in range(len(gaps))):
        return geometry_plan

    new_xs: list[float] = [xs[0]]
    for i in range(len(gaps)):
        new_xs.append(float(_snap_int(new_xs[-1] + needed[i], grid_step)))
    x_shift = {xs[i]: new_xs[i] - xs[i] for i in range(len(xs))}

    def _map_x_val(x_scaled: float) -> float:
        if x_scaled in x_shift:
            return x_scaled + x_shift[x_scaled]
        if x_scaled <= xs[0]:
            return x_scaled + x_shift[xs[0]]
        if x_scaled >= xs[-1]:
            return x_scaled + x_shift[xs[-1]]
        for i in range(len(xs) - 1):
            x0, x1 = xs[i], xs[i + 1]
            if x0 <= x_scaled <= x1:
                if x_scaled - x0 <= 40.0:
                    return x_scaled + x_shift[x0]
                if x1 - x_scaled <= 40.0:
                    return x_scaled + x_shift[x1]
                t = (x_scaled - x0) / (x1 - x0)
                return float(_snap_int(new_xs[i] + t * (new_xs[i + 1] - new_xs[i]), min(grid_step, 10.0)))
        return x_scaled

    new_pl = {k: replace(p, x=(x_scaled + x_shift[x_scaled]) / plan_scale) for (k, x_scaled, _), p in zip(scaled_pts, placements.values(), strict=True)}
    raw_wires = getattr(geometry_plan, "wires", None)
    new_wires: dict[str, tuple[tuple[float, float, float, float], ...]] = {}
    if isinstance(raw_wires, Mapping) and raw_wires:
        for net, segs in raw_wires.items():
            mapped_segs = []
            for seg in segs:
                if len(seg) != 4:
                    continue
                mx1 = _map_x_val(float(seg[0]) * plan_scale) / plan_scale
                mx2 = _map_x_val(float(seg[2]) * plan_scale) / plan_scale
                mapped_segs.append((mx1, float(seg[1]), mx2, float(seg[3])))
            if mapped_segs:
                new_wires[str(net)] = tuple(mapped_segs)
    return replace(geometry_plan, placements=new_pl, wires=new_wires)


def finalize_xschem_port_taps_and_stubs(
    *,
    port_names: set[str],
    pin_coords_by_net: Mapping[str, list[tuple[str, int, int, str]]],
    all_pin_coords: Mapping[tuple[float, float], set[str]],
    routed_wires: Sequence[tuple[int, int, int, int, str]],
    pin_placements: Sequence[XschemPinPlacement],
    placed_boxes: Sequence[XschemObstacleBox],
    step: int = 20,
) -> list[XschemPinPlacement]:
    """Append collision-free port tap stubs and re-anchor any stub hitting foreign wire interiors."""
    pts_by_x: dict[int, list[tuple[int, set[str]]]] = {}
    pts_by_y: dict[int, list[tuple[int, set[str]]]] = {}
    for (fx, fy), ns in all_pin_coords.items():
        pts_by_x.setdefault(int(fx), []).append((int(fy), set(ns)))
        pts_by_y.setdefault(int(fy), []).append((int(fx), set(ns)))
    all_segs: list[tuple[int, int, int, int, str]] = list(routed_wires)
    out = list(pin_placements)

    def _register(pp: XschemPinPlacement) -> None:
        if pp.leader_wire is not None:
            all_segs.append((*pp.leader_wire, pp.lab))
            pts_by_x.setdefault(pp.x, []).append((pp.y, {pp.lab}))
            pts_by_y.setdefault(pp.y, []).append((pp.x, {pp.lab}))

    for pp in out:
        _register(pp)

    wire_nets = {w[4] for w in routed_wires}
    stub_nets_emitted = {p.lab for p in out if p.sym_path == "devices/lab_pin.sym"}
    box_by_owner = {b.owner: b for b in placed_boxes}
    tap_idx = len(out)
    for pnet in sorted(port_names & wire_nets - stub_nets_emitted):
        cands = pin_coords_by_net.get(pnet)
        if not cands:
            continue
        chosen_pp: XschemPinPlacement | None = None
        for owner, px, py, _ in cands:
            cand_pp = _plan_outward_stub(
                owner, px, py, pnet, tap_idx + 1,
                boxes=placed_boxes, box_by_owner=box_by_owner, step=step,
                pts_by_x=pts_by_x, pts_by_y=pts_by_y, all_segs=all_segs,
            )
            if chosen_pp is None:
                chosen_pp = cand_pp
            if cand_pp.leader_wire is None or not _seg_hits_foreign(
                *cand_pp.leader_wire, pnet, pts_by_x, pts_by_y, all_segs,
            ):
                chosen_pp = cand_pp
                break
        if chosen_pp is not None:
            tap_idx += 1
            out.append(chosen_pp)
            _register(chosen_pp)

    resolved: list[XschemPinPlacement] = []
    for pp in out:
        lw = pp.leader_wire
        if lw is not None and _seg_hits_foreign(lw[0], lw[1], pp.x, pp.y, pp.lab, pts_by_x, pts_by_y, all_segs):
            sx, sy = lw[0], lw[1]
            for check_boxes in (True, False):
                found = False
                for ddx, ddy in ((-20, 0), (20, 0), (0, -20), (0, 20), (-40, 0), (40, 0), (0, -40), (0, 40)):
                    cx, cy = sx + ddx, sy + ddy
                    if _seg_hits_foreign(sx, sy, cx, cy, pp.lab, pts_by_x, pts_by_y, all_segs):
                        continue
                    if check_boxes and (not _point_clear(cx, cy, placed_boxes) or any(_seg_crosses_box(sx, sy, cx, cy, b) for b in placed_boxes)):
                        continue
                    pp = replace(pp, x=cx, y=cy, mir=(1 if ddx > 0 else 0), leader_wire=(sx, sy, cx, cy))
                    _register(pp)
                    found = True
                    break
                if found:
                    break
        resolved.append(pp)
    return resolved
