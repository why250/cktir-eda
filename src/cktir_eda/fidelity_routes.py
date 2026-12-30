"""EDA-agnostic 3-stage wire route preservation, transposed side-pair handling, and local audited fallback."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .fidelity_types import MaterializedPlacement, MaterializedWire, snap_to_grid

__all__ = [
    "ReanchorResult",
    "TransposedPinPair",
    "detect_transposed_side_pairs",
    "merge_and_reanchor_net_routes",
]


@dataclass(frozen=True)
class TransposedPinPair:
    """Two pins on the same side of a symbol whose native order is reversed relative to upstream."""

    ref: str
    pin_a: str
    pin_b: str
    side_axis: str  # 'X' (vertical edge, pins vary in Y) or 'Y' (horizontal edge, pins vary in X)
    out_sign: int
    up_a: tuple[float, float]
    up_b: tuple[float, float]
    nat_a: tuple[float, float]
    nat_b: tuple[float, float]


@dataclass(frozen=True)
class ReanchorResult:
    """Result of 3-stage route re-anchoring across all nets."""

    wires: tuple[MaterializedWire, ...]
    fallback_stubs: tuple[tuple[str, tuple[float, float], tuple[float, float]], ...]
    added_jog_count: int
    reanchor_fallback_count: int
    preserved_net_count: int
    total_input_net_count: int
    warnings: tuple[str, ...]


def detect_transposed_side_pairs(
    placements: Sequence[MaterializedPlacement],
    upstream_pins_by_ref: Mapping[str, Mapping[str, tuple[float, float]]],
) -> list[TransposedPinPair]:
    """Detect same-side native pin order reversals (e.g., CP/CN or +/-) that naive shifting would short."""
    pairs: list[TransposedPinPair] = []
    for pl in placements:
        up_map = upstream_pins_by_ref.get(pl.ref)
        if not up_map:
            continue
        up_ci = {k.lower(): v for k, v in up_map.items()}
        common = [pn for pn in pl.pin_world if pn in up_map or pn.lower() in up_ci]
        if len(common) < 2:
            continue
        for i in range(len(common)):
            for j in range(i + 1, len(common)):
                pa, pb = common[i], common[j]
                uxa, uya = up_map.get(pa) or up_ci[pa.lower()]
                uxb, uyb = up_map.get(pb) or up_ci[pb.lower()]
                nxa, nya = pl.pin_world[pa]
                nxb, nyb = pl.pin_world[pb]
                # Vertical edge: same X on upstream and native, opposite Y order
                if abs(uxa - uxb) <= 1e-3 and abs(nxa - nxb) <= 1e-3 and (uya - uyb) * (nya - nyb) < -1e-3:
                    out_s = -1 if nxa < pl.x else 1
                    pairs.append(TransposedPinPair(pl.ref, pa, pb, "X", out_s, (uxa, uya), (uxb, uyb), (nxa, nya), (nxb, nyb)))
                # Horizontal edge: same Y on upstream and native, opposite X order
                elif abs(uya - uyb) <= 1e-3 and abs(nya - nyb) <= 1e-3 and (uxa - uxb) * (nxa - nxb) < -1e-3:
                    out_s = -1 if nya < pl.y else 1
                    pairs.append(TransposedPinPair(pl.ref, pa, pb, "Y", out_s, (uxa, uya), (uxb, uyb), (nxa, nya), (nxb, nyb)))
    return pairs


def _norm_seg(x1: float, y1: float, x2: float, y2: float) -> tuple[float, float, float, float]:
    p1, p2 = (round(x1, 4), round(y1, 4)), (round(x2, 4), round(y2, 4))
    return (p1[0], p1[1], p2[0], p2[1]) if p1 <= p2 else (p2[0], p2[1], p1[0], p1[1])



def _split_at_junctions(
    segs: list[tuple[float, float, float, float]],
    extra_pts: set[tuple[float, float]],
) -> tuple[list[tuple[float, float, float, float]], set[tuple[float, float]]]:
    """Split segments at perpendicular same-net T-junctions or protected pin vertices in their interior."""
    h_endpts: set[tuple[float, float]] = set(extra_pts)
    v_endpts: set[tuple[float, float]] = set(extra_pts)
    for x1, y1, x2, y2 in segs:
        p1, p2 = (round(x1, 4), round(y1, 4)), (round(x2, 4), round(y2, 4))
        if abs(y1 - y2) <= 1e-4:
            h_endpts.add(p1)
            h_endpts.add(p2)
        elif abs(x1 - x2) <= 1e-4:
            v_endpts.add(p1)
            v_endpts.add(p2)
    out: list[tuple[float, float, float, float]] = []
    junctions: set[tuple[float, float]] = set()
    for x1, y1, x2, y2 in segs:
        if abs(y1 - y2) <= 1e-4:
            lo, hi = min(x1, x2), max(x1, x2)
            mids = sorted(px for px, py in v_endpts if abs(py - y1) <= 1e-4 and lo + 1e-4 < px < hi - 1e-4)
            if mids:
                for mx in mids:
                    junctions.add((mx, round(y1, 4)))
                xs = [lo, *mids, hi]
                for a, b in zip(xs, xs[1:], strict=False):
                    out.append(_norm_seg(a, y1, b, y1))
            else:
                out.append(_norm_seg(x1, y1, x2, y2))
        elif abs(x1 - x2) <= 1e-4:
            lo, hi = min(y1, y2), max(y1, y2)
            mids = sorted(py for px, py in h_endpts if abs(px - x1) <= 1e-4 and lo + 1e-4 < py < hi - 1e-4)
            if mids:
                for my in mids:
                    junctions.add((round(x1, 4), my))
                ys = [lo, *mids, hi]
                for a, b in zip(ys, ys[1:], strict=False):
                    out.append(_norm_seg(x1, a, x1, b))
            else:
                out.append(_norm_seg(x1, y1, x2, y2))
        else:
            out.append(_norm_seg(x1, y1, x2, y2))
    return list(dict.fromkeys(out)), junctions


def _merge_collinear(
    segs: list[tuple[float, float, float, float]],
    protected: set[tuple[float, float]],
) -> list[tuple[float, float, float, float]]:
    """Stage 1: merge redundant degree-2 collinear splits at unprotected interior vertices."""
    cur = list(dict.fromkeys(_norm_seg(*s) for s in segs if (s[0], s[1]) != (s[2], s[3])))
    changed = True
    while changed:
        changed = False
        adj: dict[tuple[float, float], list[int]] = defaultdict(list)
        for idx, (x1, y1, x2, y2) in enumerate(cur):
            adj[(x1, y1)].append(idx)
            adj[(x2, y2)].append(idx)
        for pt, idxs in adj.items():
            if len(idxs) != 2 or pt in protected:
                continue
            i, j = idxs
            s1, s2 = cur[i], cur[j]
            h1, h2 = abs(s1[1] - s1[3]) <= 1e-4, abs(s2[1] - s2[3]) <= 1e-4
            v1, v2 = abs(s1[0] - s1[2]) <= 1e-4, abs(s2[0] - s2[2]) <= 1e-4
            if not ((h1 and h2) or (v1 and v2)):
                continue
            o1 = (s1[2], s1[3]) if (s1[0], s1[1]) == pt else (s1[0], s1[1])
            o2 = (s2[2], s2[3]) if (s2[0], s2[1]) == pt else (s2[0], s2[1])
            merged = _norm_seg(o1[0], o1[1], o2[0], o2[1])
            cur = [s for k, s in enumerate(cur) if k not in (i, j)]
            if (merged[0], merged[1]) != (merged[2], merged[3]):
                cur.append(merged)
            changed = True
            break
    return cur


def _collapse_foldbacks(
    segs: list[tuple[float, float, float, float]],
    protected: set[tuple[float, float]] | None = None,
) -> list[tuple[float, float, float, float]]:
    """Stage 3: collapse 180-degree collinear hairpins without unplugging protected pin vertices."""
    prot = protected or set()
    cur = list(dict.fromkeys(_norm_seg(*s) for s in segs if (s[0], s[1]) != (s[2], s[3])))
    changed = True
    while changed:
        changed = False
        adj: dict[tuple[float, float], list[int]] = defaultdict(list)
        for idx, (x1, y1, x2, y2) in enumerate(cur):
            adj[(x1, y1)].append(idx)
            adj[(x2, y2)].append(idx)
        for pt, idxs in adj.items():
            if len(idxs) != 2:
                continue
            i, j = idxs
            s1, s2 = cur[i], cur[j]
            o1 = (s1[2], s1[3]) if (s1[0], s1[1]) == pt else (s1[0], s1[1])
            o2 = (s2[2], s2[3]) if (s2[0], s2[1]) == pt else (s2[0], s2[1])
            v1 = (o1[0] - pt[0], o1[1] - pt[1])
            v2 = (o2[0] - pt[0], o2[1] - pt[1])
            is_h = abs(v1[1]) <= 1e-4 and abs(v2[1]) <= 1e-4 and v1[0] * v2[0] > 1e-6
            is_v = abs(v1[0]) <= 1e-4 and abs(v2[0]) <= 1e-4 and v1[1] * v2[1] > 1e-6
            if is_h or is_v:
                if pt in prot:
                    # Keep the longer segment reaching the protected pin; shorten the redundant overlapping overlap
                    d1 = abs(v1[0]) + abs(v1[1])
                    d2 = abs(v2[0]) + abs(v2[1])
                    far, near = (o1, o2) if d1 >= d2 else (o2, o1)
                    cur = [s for k, s in enumerate(cur) if k not in (i, j)]
                    if far != near:
                        cur.append(_norm_seg(far[0], far[1], near[0], near[1]))
                    if near != pt:
                        cur.append(_norm_seg(near[0], near[1], pt[0], pt[1]))
                else:
                    cur = [s for k, s in enumerate(cur) if k not in (i, j)]
                    if o1 != o2:
                        cur.append(_norm_seg(o1[0], o1[1], o2[0], o2[1]))
                changed = True
                break
    return cur


def _split_same_net_crossings(
    segs: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Split same-net H/V interior crossings so Xschem connects them with a solder dot."""
    h_segs = [s for s in segs if abs(s[1] - s[3]) <= 1e-4]
    v_segs = [s for s in segs if abs(s[0] - s[2]) <= 1e-4]
    other = [s for s in segs if abs(s[1] - s[3]) > 1e-4 and abs(s[0] - s[2]) > 1e-4]
    h_splits: dict[int, set[float]] = defaultdict(set)
    v_splits: dict[int, set[float]] = defaultdict(set)
    for hi, (hx1, hy, hx2, _) in enumerate(h_segs):
        hlo, hhi = min(hx1, hx2), max(hx1, hx2)
        for vi, (vx, vy1, _, vy2) in enumerate(v_segs):
            vlo, vhi = min(vy1, vy2), max(vy1, vy2)
            if hlo + 1e-4 < vx < hhi - 1e-4 and vlo + 1e-4 < hy < vhi - 1e-4:
                h_splits[hi].add(vx)
                v_splits[vi].add(hy)
    if not h_splits and not v_splits:
        return segs
    out: list[tuple[float, float, float, float]] = list(other)
    for hi, (hx1, hy, hx2, _) in enumerate(h_segs):
        pts = sorted({min(hx1, hx2), max(hx1, hx2), *h_splits.get(hi, ())})
        for a, b in zip(pts, pts[1:], strict=False):
            out.append(_norm_seg(a, hy, b, hy))
    for vi, (vx, vy1, _, vy2) in enumerate(v_segs):
        pts = sorted({min(vy1, vy2), max(vy1, vy2), *v_splits.get(vi, ())})
        for a, b in zip(pts, pts[1:], strict=False):
            out.append(_norm_seg(vx, a, vx, b))
    return list(dict.fromkeys(out))



def _pt_on_ortho_seg(px: float, py: float, s: tuple[float, float, float, float]) -> bool:
    x1, y1, x2, y2 = s
    if abs(y1 - y2) <= 1e-4:
        return abs(py - y1) <= 1e-4 and min(x1, x2) - 1e-4 <= px <= max(x1, x2) + 1e-4
    if abs(x1 - x2) <= 1e-4:
        return abs(px - x1) <= 1e-4 and min(y1, y2) - 1e-4 <= py <= max(y1, y2) + 1e-4
    return False


def _segs_short_collide(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> bool:
    """Return True if two orthogonal segments create an electrical short in Xschem (collinear overlap or T/L touch)."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ah, bh = abs(ay1 - ay2) <= 1e-4, abs(by1 - by2) <= 1e-4
    if ah and bh:
        return abs(ay1 - by1) <= 1e-4 and max(min(ax1, ax2), min(bx1, bx2)) <= min(max(ax1, ax2), max(bx1, bx2)) + 1e-4
    if not ah and not bh:
        return abs(ax1 - bx1) <= 1e-4 and max(min(ay1, ay2), min(by1, by2)) <= min(max(ay1, ay2), max(by1, by2)) + 1e-4
    return (
        _pt_on_ortho_seg(ax1, ay1, b)
        or _pt_on_ortho_seg(ax2, ay2, b)
        or _pt_on_ortho_seg(bx1, by1, a)
        or _pt_on_ortho_seg(bx2, by2, a)
    )


def _seg_hits_foreign_pin(
    seg: tuple[float, float, float, float],
    net: str,
    all_pin_nets: Mapping[tuple[float, float], set[str]],
) -> bool:
    x1, y1, x2, y2 = seg
    lo_x, hi_x = min(x1, x2), max(x1, x2)
    lo_y, hi_y = min(y1, y2), max(y1, y2)
    is_h = abs(y1 - y2) <= 1e-4
    for (px, py), pnets in all_pin_nets.items():
        if net in pnets:
            continue
        if is_h and abs(py - y1) <= 1e-4 and lo_x - 1e-4 <= px <= hi_x + 1e-4:
            return True
        if not is_h and abs(px - x1) <= 1e-4 and lo_y - 1e-4 <= py <= hi_y + 1e-4:
            return True
    return False


def _emit_transposed_swap(
    pair: TransposedPinPair,
    snap_grid: float,
    track_step: float,
) -> dict[tuple[float, float], list[tuple[float, float, float, float]]]:
    """Emit clean two-track local swap segments for a same-side transposed pin pair."""
    step = max(track_step, snap_grid, 10.0)
    t1 = step
    t2 = step * 2.0
    if pair.side_axis == "X":
        # Pins on vertical edge; retract horizontally by out_sign * t1 / t2
        x_a = snap_to_grid(pair.nat_a[0] + pair.out_sign * t1, snap_grid)
        x_b = snap_to_grid(pair.nat_b[0] + pair.out_sign * t2, snap_grid)
        segs_a = [
            (pair.nat_a[0], pair.nat_a[1], x_a, pair.nat_a[1]),
            (x_a, pair.nat_a[1], x_a, pair.up_a[1]),
            (x_a, pair.up_a[1], pair.up_a[0], pair.up_a[1]),
        ]
        segs_b = [
            (pair.nat_b[0], pair.nat_b[1], x_b, pair.nat_b[1]),
            (x_b, pair.nat_b[1], x_b, pair.up_b[1]),
            (x_b, pair.up_b[1], pair.up_b[0], pair.up_b[1]),
        ]
    else:
        y_a = snap_to_grid(pair.nat_a[1] + pair.out_sign * t1, snap_grid)
        y_b = snap_to_grid(pair.nat_b[1] + pair.out_sign * t2, snap_grid)
        segs_a = [
            (pair.nat_a[0], pair.nat_a[1], pair.nat_a[0], y_a),
            (pair.nat_a[0], y_a, pair.up_a[0], y_a),
            (pair.up_a[0], y_a, pair.up_a[0], pair.up_a[1]),
        ]
        segs_b = [
            (pair.nat_b[0], pair.nat_b[1], pair.nat_b[0], y_b),
            (pair.nat_b[0], y_b, pair.up_b[0], y_b),
            (pair.up_b[0], y_b, pair.up_b[0], pair.up_b[1]),
        ]
    return {
        pair.up_a: [s for s in segs_a if (s[0], s[1]) != (s[2], s[3])],
        pair.up_b: [s for s in segs_b if (s[0], s[1]) != (s[2], s[3])],
    }


def merge_and_reanchor_net_routes(
    net_segments: Mapping[str, Sequence[tuple[float, float, float, float]]],
    pin_shifts_by_net: Mapping[str, Sequence[tuple[tuple[float, float], tuple[float, float]]]],
    *,
    protected_pts_by_net: Mapping[str, set[tuple[float, float]]] | None = None,
    all_pin_nets: Mapping[tuple[float, float], set[str]] | None = None,
    rail_nets: set[str] | frozenset[str] = frozenset(),
    transposed_pairs: Sequence[TransposedPinPair] = (),
    snap_grid: float = 10.0,
) -> ReanchorResult:
    """Apply 3-stage net-preserving route re-anchoring across all nets."""
    transposed_swap_map: dict[tuple[float, float], list[tuple[float, float, float, float]]] = {}
    for pair in transposed_pairs:
        transposed_swap_map.update(_emit_transposed_swap(pair, snap_grid, snap_grid))

    wires_out: list[MaterializedWire] = []
    fallback_stubs: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
    warnings: list[str] = []
    added_jogs = 0
    fallback_cnt = 0
    preserved_nets = 0
    total_nets = 0

    for net, raw_segs in sorted(net_segments.items()):
        if not raw_segs:
            continue
        total_nets += 1
        shifts_map: dict[tuple[float, float], tuple[float, float]] = {}
        for up_xy, nat_xy in pin_shifts_by_net.get(net, ()):
            u_pt = (round(up_xy[0], 4), round(up_xy[1], 4))
            n_pt = (round(nat_xy[0], 4), round(nat_xy[1], 4))
            if u_pt not in transposed_swap_map:
                shifts_map[u_pt] = n_pt

        prot = set(protected_pts_by_net.get(net, set())) if protected_pts_by_net else set()
        prot.update(shifts_map.keys())
        prot.update(transposed_swap_map.keys())

        # Stage 0: Split at all T-junction endpoints & pin vertices so pin shifts never detach a T-branch
        split_raw, junc_pts = _split_at_junctions(list(raw_segs), prot)
        prot.update(junc_pts)

        # Stage 1: Collinear merge (preserves all protected pins and T-junctions)
        segs = _merge_collinear(split_raw, prot)

        # Stage 2: Pin-shift re-anchoring (respecting was_horiz) + transposed swaps
        reanchored: list[tuple[float, float, float, float]] = []
        extra_swaps: list[tuple[float, float, float, float]] = []
        used_swaps: set[tuple[float, float]] = set()
        for x1, y1, x2, y2 in segs:
            was_horiz = abs(y1 - y2) <= 1e-4
            p1, p2 = (x1, y1), (x2, y2)
            if p1 in transposed_swap_map and p1 not in used_swaps:
                extra_swaps.extend(transposed_swap_map[p1])
                used_swaps.add(p1)
            if p2 in transposed_swap_map and p2 not in used_swaps:
                extra_swaps.extend(transposed_swap_map[p2])
                used_swaps.add(p2)
            np1 = shifts_map.get(p1, p1)
            np2 = shifts_map.get(p2, p2)
            if np1 == np2:
                continue
            if abs(np1[0] - np2[0]) <= 1e-4 or abs(np1[1] - np2[1]) <= 1e-4:
                reanchored.append(_norm_seg(np1[0], np1[1], np2[0], np2[1]))
            else:
                # Insert single orthogonal elbow respecting original segment's dominant orientation
                elbow = (np2[0], np1[1]) if was_horiz else (np1[0], np2[1])
                reanchored.append(_norm_seg(np1[0], np1[1], elbow[0], elbow[1]))
                reanchored.append(_norm_seg(elbow[0], elbow[1], np2[0], np2[1]))
                added_jogs += 1
        reanchored.extend(_norm_seg(*s) for s in extra_swaps)

        # Stage 3: Foldback collapse (preserving protected native pin endpoints) + same-net crossing splits
        collapsed = _split_same_net_crossings(_collapse_foldbacks(reanchored, protected=prot))

        # Local audited fallback: drop any single segment that shorts a foreign-net pin or foreign wire
        kept_any = False
        pin_map = all_pin_nets or {}
        for seg in collapsed:
            if pin_map and _seg_hits_foreign_pin(seg, net, pin_map):
                fallback_cnt += 1
                warnings.append(f"Local fallback on net '{net}': re-anchored segment {seg} touches foreign pin.")
                fallback_stubs.append((net, (seg[0], seg[1]), (seg[2], seg[3])))
                continue
            if any(
                w.net != net and _segs_short_collide(seg, (w.x1, w.y1, w.x2, w.y2))
                for w in wires_out
            ):
                fallback_cnt += 1
                warnings.append(f"Local fallback on net '{net}': re-anchored segment {seg} shorts foreign wire.")
                fallback_stubs.append((net, (seg[0], seg[1]), (seg[2], seg[3])))
                continue
            wires_out.append(MaterializedWire(seg[0], seg[1], seg[2], seg[3], net=net, is_rail=net in rail_nets))
            kept_any = True
        if kept_any:
            preserved_nets += 1

    return ReanchorResult(
        wires=tuple(wires_out),
        fallback_stubs=tuple(fallback_stubs),
        added_jog_count=added_jogs,
        reanchor_fallback_count=fallback_cnt,
        preserved_net_count=preserved_nets,
        total_input_net_count=total_nets,
        warnings=tuple(warnings),
    )


def remap_lock_nets_to_ir_pins(
    net_segments: Mapping[str, list[tuple[float, float, float, float]]],
    pin_nets_at_upstream: Mapping[tuple[float, float], str],
) -> tuple[dict[str, list[tuple[float, float, float, float]]], set[str]]:
    """Rename lockfile wire nets when a connected component lands on IR device pins."""
    remapped: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)
    renamed_dests: set[str] = set()
    for raw_net, segs in net_segments.items():
        parent: dict[tuple[float, float], tuple[float, float]] = {}

        def _find(pt: tuple[float, float], uf: dict[tuple[float, float], tuple[float, float]] = parent) -> tuple[float, float]:
            uf.setdefault(pt, pt)
            while uf[pt] != pt:
                uf[pt] = uf[uf[pt]]
                pt = uf[pt]
            return pt

        def _union(
            a: tuple[float, float],
            b: tuple[float, float],
            uf: dict[tuple[float, float], tuple[float, float]] = parent,
        ) -> None:
            ra, rb = _find(a, uf), _find(b, uf)
            if ra != rb:
                uf[rb] = ra

        keyed: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float, float, float]]] = []
        for x1, y1, x2, y2 in segs:
            p1 = (round(x1, 4), round(y1, 4))
            p2 = (round(x2, 4), round(y2, 4))
            _union(p1, p2)
            keyed.append((p1, p2, (x1, y1, x2, y2)))

        hits_by_root: dict[tuple[float, float], set[str]] = defaultdict(set)
        for pt, ir_net in pin_nets_at_upstream.items():
            if pt in parent:
                hits_by_root[_find(pt)].add(ir_net)
            else:
                for other in list(parent):
                    if abs(other[0] - pt[0]) <= 1e-3 and abs(other[1] - pt[1]) <= 1e-3:
                        hits_by_root[_find(other)].add(ir_net)

        for p1, _p2, seg in keyed:
            hits = hits_by_root.get(_find(p1), set())
            dest = next(iter(hits)) if len(hits) == 1 else raw_net
            remapped[dest].append(seg)
            if dest != raw_net:
                renamed_dests.add(dest)
    return remapped, renamed_dests


def _pt_key(x: float, y: float) -> tuple[float, float]:
    return (round(x, 4), round(y, 4))


def _net_islands(
    segs: list[tuple[float, float, float, float]],
) -> list[list[tuple[float, float, float, float]]]:
    """Group same-net segments into geometrically connected islands, including T-junctions."""
    parent: dict[tuple[float, float], tuple[float, float]] = {}

    def _find(pt: tuple[float, float], uf: dict[tuple[float, float], tuple[float, float]] = parent) -> tuple[float, float]:
        uf.setdefault(pt, pt)
        while uf[pt] != pt:
            uf[pt] = uf[uf[pt]]
            pt = uf[pt]
        return pt

    def _union(
        a: tuple[float, float],
        b: tuple[float, float],
        uf: dict[tuple[float, float], tuple[float, float]] = parent,
    ) -> None:
        ra, rb = _find(a, uf), _find(b, uf)
        if ra != rb:
            uf[rb] = ra

    keyed: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float, float, float]]] = []
    for x1, y1, x2, y2 in segs:
        p1, p2 = _pt_key(x1, y1), _pt_key(x2, y2)
        _union(p1, p2)
        keyed.append((p1, p2, (x1, y1, x2, y2)))
    for idx, (p1, p2, _seg) in enumerate(keyed):
        for jdx, (other_p1, other_p2, other) in enumerate(keyed):
            if idx == jdx:
                continue
            if _pt_on_ortho_seg(p1[0], p1[1], other) or _pt_on_ortho_seg(p2[0], p2[1], other):
                _union(p1, other_p1)
                _union(p2, other_p2)
    grouped: dict[tuple[float, float], list[tuple[float, float, float, float]]] = defaultdict(list)
    for p1, _p2, seg in keyed:
        grouped[_find(p1)].append(seg)
    return list(grouped.values())


def _island_endpoints(island: list[tuple[float, float, float, float]]) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for x1, y1, x2, y2 in island:
        pts.append(_pt_key(x1, y1))
        pts.append(_pt_key(x2, y2))
    return pts


def _manhattan_joins(
    a: tuple[float, float],
    b: tuple[float, float],
) -> list[list[tuple[float, float, float, float]]]:
    if a == b:
        return []
    if abs(a[0] - b[0]) <= 1e-4 or abs(a[1] - b[1]) <= 1e-4:
        return [[(a[0], a[1], b[0], b[1])]]
    mid_h = (b[0], a[1])
    mid_v = (a[0], b[1])
    return [
        [(a[0], a[1], mid_h[0], mid_h[1]), (mid_h[0], mid_h[1], b[0], b[1])],
        [(a[0], a[1], mid_v[0], mid_v[1]), (mid_v[0], mid_v[1], b[0], b[1])],
    ]


def join_renamed_net_islands(
    net_segments: dict[str, list[tuple[float, float, float, float]]],
    renamed_dests: set[str],
    all_pin_nets: Mapping[tuple[float, float], set[str]],
) -> None:
    """Reconnect stale-lockfile islands that now share an IR net after pin-based relabel."""
    for net, segs in list(net_segments.items()):
        if net not in renamed_dests:
            continue
        islands = _net_islands(segs)
        if len(islands) <= 1:
            continue
        foreign = [
            other
            for onet, osegs in net_segments.items()
            if onet != net
            for other in osegs
        ]
        changed = True
        while changed and len(islands) > 1:
            changed = False
            best: tuple[float, int, int, list[tuple[float, float, float, float]]] | None = None
            for i in range(len(islands)):
                for j in range(i + 1, len(islands)):
                    for pa in _island_endpoints(islands[i]):
                        for pb in _island_endpoints(islands[j]):
                            dist = abs(pa[0] - pb[0]) + abs(pa[1] - pb[1])
                            for path in _manhattan_joins(pa, pb):
                                if any(_seg_hits_foreign_pin(seg, net, all_pin_nets) for seg in path):
                                    continue
                                if any(_segs_short_collide(seg, other) for seg in path for other in foreign):
                                    continue
                                if best is None or dist < best[0]:
                                    best = (dist, i, j, path)
            if best is None:
                break
            _dist, i, j, path = best
            net_segments[net].extend(path)
            merged = islands[i] + islands[j] + path
            islands = [island for k, island in enumerate(islands) if k not in {i, j}]
            islands.append(merged)
            changed = True
