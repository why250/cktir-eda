"""EDA-agnostic pin-approach inference, D4 convex_normal tie-breaking, XY origin solver, and overlap-only nudge."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from ._eda_routing import ModuleGeometryPlan, PlacedSymbolPlan
from .fidelity_types import (
    MaterializedPlacement,
    NativeSymbolMetrics,
    PinApproach,
    apply_d4,
    is_on_grid,
    snap_to_grid,
)

__all__ = [
    "CONDUCTION_PINS",
    "infer_pin_approach_axes",
    "nudge_overlapping_footprints",
    "select_best_d4_orient",
    "solve_optimal_device_origin",
    "transform_bbox",
]

CONDUCTION_PINS: frozenset[str] = frozenset({"D", "S", "P", "N", "C", "E", "A", "K", "PLUS", "MINUS"})


def transform_bbox(
    bbox: tuple[float, float, float, float],
    ox: float,
    oy: float,
    orient: str,
) -> tuple[float, float, float, float]:
    """Transform a symbol-local bounding box into world coordinates."""
    x1, y1, x2, y2 = bbox
    corners = [apply_d4(cx, cy, orient) for cx in (x1, x2) for cy in (y1, y2)]
    return (
        round(ox + min(c[0] for c in corners), 4),
        round(oy + min(c[1] for c in corners), 4),
        round(ox + max(c[0] for c in corners), 4),
        round(oy + max(c[1] for c in corners), 4),
    )


def infer_pin_approach_axes(
    plan: ModuleGeometryPlan,
    *,
    scale: float,
    y_axis_sign: float = 1.0,
) -> dict[tuple[str, str], PinApproach]:
    """Infer first-segment wire/stub approach (axis, out_sign, first_seg_len) for every upstream pin."""
    point_segs: dict[tuple[float, float], list[tuple[float, float, float, float]]] = {}

    def _index_seg(x1: float, y1: float, x2: float, y2: float) -> None:
        p1 = (round(x1 * scale, 4), round(y1 * scale * y_axis_sign, 4))
        p2 = (round(x2 * scale, 4), round(y2 * scale * y_axis_sign, 4))
        if p1 == p2:
            return
        seg = (p1[0], p1[1], p2[0], p2[1])
        point_segs.setdefault(p1, []).append(seg)
        point_segs.setdefault(p2, []).append(seg)

    for segs in plan.wires.values():
        for x1, y1, x2, y2 in segs:
            _index_seg(x1, y1, x2, y2)
    for stub in getattr(plan, "stubs", ()) or ():
        _index_seg(stub.anchor[0], stub.anchor[1], stub.tip[0], stub.tip[1])
    for marker in getattr(plan, "markers", ()) or ():
        _index_seg(marker.anchor[0], marker.anchor[1], marker.tip[0], marker.tip[1])

    out: dict[tuple[str, str], PinApproach] = {}
    for ref, p in plan.placements.items():
        for pname, (px, py) in getattr(p, "pins", ()) or ():
            pt = (round(px * scale, 4), round(py * scale * y_axis_sign, 4))
            cands = point_segs.get(pt)
            if not cands:
                continue
            # Prefer longest first segment if multiple touch the pin
            best: PinApproach | None = None
            for x1, y1, x2, y2 in cands:
                other = (x2, y2) if (x1, y1) == pt else (x1, y1)
                dx, dy = other[0] - pt[0], other[1] - pt[1]
                if abs(dx) >= abs(dy) and abs(dx) > 1e-6:
                    cand = PinApproach(axis="H", out_sign=1 if dx > 0 else -1, first_seg_len=abs(dx))
                elif abs(dy) > 1e-6:
                    cand = PinApproach(axis="V", out_sign=1 if dy > 0 else -1, first_seg_len=abs(dy))
                else:
                    continue
                if best is None or cand.first_seg_len > best.first_seg_len:
                    best = cand
            if best is not None:
                out[(ref, pname)] = best
    return out


def select_best_d4_orient(
    p: PlacedSymbolPlan,
    native: NativeSymbolMetrics,
    *,
    scale: float,
    y_axis_sign: float = 1.0,
) -> str:
    """Select the best D4 orientation matching upstream pin directions with convex_normal tie-breaking."""
    allowed = native.allowed_orients or ("R0",)
    if len(allowed) == 1:
        return allowed[0]
    up_pins = {pn: ((px - p.x) * scale, (py - p.y) * scale * y_axis_sign) for pn, (px, py) in (getattr(p, 'pins', ()) or ())}
    up_ci = {k.lower(): v for k, v in up_pins.items()}
    pref = p.orient.upper() if p.orient else "R0"
    up_cn = getattr(p, "convex_normal", None)
    if up_cn is not None:
        up_cn = (up_cn[0], up_cn[1] * y_axis_sign)

    best_score: tuple[float, float, int, int] | None = None
    best_orient = pref if pref in allowed else allowed[0]
    for idx, orient in enumerate(allowed):
        pin_align = 0.0
        for pname, (ndx, ndy) in native.pin_offsets.items():
            uvec = up_pins.get(pname) or up_ci.get(pname.lower())
            if uvec is None:
                continue
            tdx, tdy = apply_d4(ndx, ndy, orient)
            umag = (uvec[0] ** 2 + uvec[1] ** 2) ** 0.5
            tmag = (tdx ** 2 + tdy ** 2) ** 0.5
            if umag > 1e-6 and tmag > 1e-6:
                pin_align += (uvec[0] * tdx + uvec[1] * tdy) / (umag * tmag)
        cn_align = 0.0
        if up_cn is not None and native.default_convex_normal is not None:
            tcn = apply_d4(native.default_convex_normal[0], native.default_convex_normal[1], orient)
            cn_align = round(up_cn[0] * tcn[0] + up_cn[1] * tcn[1], 6)
        score = (round(pin_align, 5), cn_align, 1 if orient == pref else 0, -idx)
        if best_score is None or score > best_score:
            best_score = score
            best_orient = orient
    return best_orient


def solve_optimal_device_origin(
    upstream_origin: tuple[float, float],
    upstream_pins: Mapping[str, tuple[float, float]],
    native_pin_offsets: Mapping[str, tuple[float, float]],
    approaches: Mapping[str, PinApproach],
    *,
    major_grid: float,
    snap_grid: float,
    conduction_pins: frozenset[str] = CONDUCTION_PINS,
) -> tuple[float, float]:
    """Solve (ox, oy) independently on the dual grid (major_grid / snap_grid) minimizing jogs."""
    up_ox, up_oy = upstream_origin
    matched: list[tuple[str, tuple[float, float], tuple[float, float], PinApproach | None]] = []
    up_ci = {k.lower(): (k, v) for k, v in upstream_pins.items()}
    for pn, noff in native_pin_offsets.items():
        if pn in upstream_pins:
            matched.append((pn, upstream_pins[pn], noff, approaches.get(pn)))
        elif pn.lower() in up_ci:
            orig_k, upt = up_ci[pn.lower()]
            matched.append((pn, upt, noff, approaches.get(orig_k)))

    if not matched:
        return snap_to_grid(up_ox, major_grid), snap_to_grid(up_oy, major_grid)

    def _solve_axis(is_x: bool) -> float:
        up_o = up_ox if is_x else up_oy
        lock_axis = "V" if is_x else "H"
        exit_axis = "H" if is_x else "V"
        cands: set[float] = {snap_to_grid(up_o, major_grid), snap_to_grid(up_o, snap_grid)}
        for _, upt, noff, _ in matched:
            raw = (upt[0] - noff[0]) if is_x else (upt[1] - noff[1])
            cands.add(snap_to_grid(raw, major_grid))
            cands.add(snap_to_grid(raw, snap_grid))

        best_key: tuple[int, float, float, float, int, float] | None = None
        best_val = snap_to_grid(up_o, major_grid)
        for cand in sorted(cands):
            jog_cnt = 0
            cond_jog_err = 0.0
            total_jog_err = 0.0
            overshoot_err = 0.0
            for pn, upt, noff, app in matched:
                nat_pos = cand + (noff[0] if is_x else noff[1])
                up_pos = upt[0] if is_x else upt[1]
                delta = nat_pos - up_pos
                err = abs(delta)
                if app is not None and app.axis == lock_axis:
                    if err > 1e-3:
                        jog_cnt += 1
                    total_jog_err += err
                    if pn.upper() in conduction_pins:
                        cond_jog_err += err
                elif app is not None and app.axis == exit_axis:
                    # Moving outward beyond first_seg_len causes a hairpin foldback
                    along = delta * app.out_sign
                    if along > app.first_seg_len - 1e-3:
                        overshoot_err += along - app.first_seg_len + 1.0
                else:
                    total_jog_err += err * 0.25
            off_major = 0 if is_on_grid(cand, major_grid) else 1
            center_err = abs(cand - up_o)
            key = (
                jog_cnt,
                round(cond_jog_err, 4),
                round(total_jog_err, 4),
                round(overshoot_err, 4),
                off_major,
                round(center_err, 4),
            )
            if best_key is None or key < best_key:
                best_key = key
                best_val = cand
        return best_val

    return _solve_axis(True), _solve_axis(False)


def _bboxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] - 1e-3 and a[2] > b[0] + 1e-3 and a[1] < b[3] - 1e-3 and a[3] > b[1] + 1e-3


def nudge_overlapping_footprints(
    placements: Sequence[MaterializedPlacement],
    *,
    major_grid: float,
    snap_grid: float,
    max_passes: int = 4,
) -> tuple[list[MaterializedPlacement], int]:
    """Minimal-L1 separation strictly when native symbol bboxes actually overlap (0-op otherwise)."""
    items = list(placements)
    nudged_refs: set[str] = set()
    step = major_grid if major_grid > 0 else snap_grid
    if step <= 0:
        return items, 0

    for _ in range(max_passes):
        moved_any = False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if not _bboxes_overlap(a.body_world, b.body_world):
                    continue
                ax1, ay1, ax2, ay2 = a.body_world
                bx1, by1, bx2, by2 = b.body_world
                ox_pen = min(ax2 - bx1, bx2 - ax1)
                oy_pen = min(ay2 - by1, by2 - ay1)
                if ox_pen <= oy_pen:
                    sgn = 1.0 if (bx1 + bx2) >= (ax1 + ax2) else -1.0
                    shift = snap_to_grid(ox_pen + step * 0.5, step)
                    dx, dy = sgn * max(step, shift), 0.0
                else:
                    sgn = 1.0 if (by1 + by2) >= (ay1 + ay2) else -1.0
                    shift = snap_to_grid(oy_pen + step * 0.5, step)
                    dx, dy = 0.0, sgn * max(step, shift)
                new_pins = {pn: (round(px + dx, 4), round(py + dy, 4)) for pn, (px, py) in b.pin_world.items()}
                new_box = (round(bx1 + dx, 4), round(by1 + dy, 4), round(bx2 + dx, 4), round(by2 + dy, 4))
                items[j] = MaterializedPlacement(
                    ref=b.ref,
                    sym_path=b.sym_path,
                    x=round(b.x + dx, 4),
                    y=round(b.y + dy, 4),
                    orient=b.orient,
                    is_instance=b.is_instance,
                    pin_world=new_pins,
                    body_world=new_box,
                    attrs=b.attrs,
                    nudged=True,
                )
                nudged_refs.add(b.ref)
                moved_any = True
        if not moved_any:
            break
    return items, len(nudged_refs)
