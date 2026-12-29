"""Static readability & pure-fidelity audit metrics for generated Xschem schematics.

Measures per-sheet and aggregate wire continuity (``stub_ratio``, ``signal_stub_ratio``,
``tier1_routed_ratio``), single-device wrapper box counts (``wrapper_box_count``),
foreign wire collisions (``collision_count``), isolated devices (``isolated_device_count``),
canvas text label collisions (``label_collision_count``), and Charter Law 7
``FidelityMetrics`` aggregation without requiring an external Xschem binary.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from pathlib import Path

from cktir.model import Design
from cktir.schematic.api import classify_visual_nets

__all__ = [
    "aggregate_fidelity_metrics",
    "analyze_xschem_project",
    "analyze_xschem_sheet",
    "check_readability_thresholds",
    "estimate_label_collisions",
]

_WIRE_RE = re.compile(r"^N\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+\{(.*)\}\s*$")
_COMP_RE = re.compile(r"^C\s+\{([^}]+)\}\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+\{(.*)\}\s*$")
_K_DIGEST_RE = re.compile(r"^K\s+\{[^}]*\bcktir_geom_sha=([0-9a-fA-F]{8,})\b")
_LAB_RE = re.compile(r"\blab=([^\s}]+)")
_NAME_RE = re.compile(r"\bname=([^\s}]+)")
_ATTR_KV_RE = re.compile(r'\b([A-Za-z_][A-Za-z0-9_]*)=(?:"([^"]*)"|([^\s}]+))')
_BUILTIN_PREFIXES = ("devices/", "sky130_fd_pr/", "gf180mcu_fd_pr/", "sg13g2_pr/", "cktir_")
_MOS_SYM_TOKENS = ("nfet", "pfet", "nmos", "pmos")
_STUB_SYMS = frozenset({"devices/lab_pin.sym", "cktir_vdd.sym", "cktir_gnd.sym"})
_PORT_SYMS = frozenset({"devices/ipin.sym", "devices/opin.sym", "devices/iopin.sym"})
_CODE_SYMS = frozenset({"devices/code.sym", "devices/code_shown.sym", "cktir_mutual.sym"})
_RAIL_NET_RE = re.compile(r"^(?:vdd|vss|gnd|vee|sub|0)(?:[a-z0-9_]*)$", re.IGNORECASE)
_VISIBLE_DEV_ATTRS = ("W", "L", "nf", "value", "r", "c", "l")
_CHAR_W = 6.5
_LINE_H = 11.0


def _pt_on_seg(px: int, py: int, x1: int, y1: int, x2: int, y2: int) -> bool:
    return (y1 == y2 and py == y1 and min(x1, x2) <= px <= max(x1, x2)) or (
        x1 == x2 and px == x1 and min(y1, y2) <= py <= max(y1, y2)
    )


def _segs_collide(ax1: int, ay1: int, ax2: int, ay2: int, bx1: int, by1: int, bx2: int, by2: int) -> bool:
    ah, bh = (ay1 == ay2), (by1 == by2)
    if ah and bh:
        return ay1 == by1 and max(min(ax1, ax2), min(bx1, bx2)) <= min(max(ax1, ax2), max(bx1, bx2))
    if not ah and not bh:
        return ax1 == bx1 and max(min(ay1, ay2), min(by1, by2)) <= min(max(ay1, ay2), max(by1, by2))
    return (
        _pt_on_seg(ax1, ay1, bx1, by1, bx2, by2)
        or _pt_on_seg(ax2, ay2, bx1, by1, bx2, by2)
        or _pt_on_seg(bx1, by1, ax1, ay1, ax2, ay2)
        or _pt_on_seg(bx2, by2, ax1, ay1, ax2, ay2)
    )


def _boxes_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    *,
    margin: float = 0.0,
) -> bool:
    return (
        a[0] + margin < b[2]
        and b[0] + margin < a[2]
        and a[1] + margin < b[3]
        and b[1] + margin < a[3]
    )


def _parse_attrs(attr_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_KV_RE.finditer(attr_str):
        out[m.group(1)] = m.group(2) if m.group(2) is not None else (m.group(3) or "")
    return out


def _estimate_device_label_box(
    sym: str,
    x: int,
    y: int,
    rot: int,
    flip: int,
    attrs: Mapping[str, str],
) -> tuple[str, tuple[float, float, float, float]]:
    """Estimate the Xschem canvas text bbox for a primitive device's visible attributes."""
    ref = attrs.get("name", sym)
    lines: list[str] = [ref]
    kv_parts = [f"{k}={attrs[k]}" for k in _VISIBLE_DEV_ATTRS if k in attrs and attrs[k]]
    if kv_parts:
        lines.append(" ".join(kv_parts[:3]))
    max_chars = max(len(ln) for ln in lines)
    w = max(16.0, max_chars * _CHAR_W)
    h = max(_LINE_H, len(lines) * _LINE_H)
    # Native SKY130/device symbols place text to the right for rot=0/flip=0, left when mirrored/rotated 180,
    # above the body for rot=3, and below the body for rot=1 (horizontal MOS/passives rotated 90/270).
    if rot == 3:
        box = (x - h / 2.0, y - 24.0 - w, x + h / 2.0, y - 24.0)
    elif rot == 1:
        box = (x - h / 2.0, y + 24.0, x + h / 2.0, y + 24.0 + w)
    elif (rot == 2 and flip == 0) or (rot == 0 and flip == 1):
        box = (x - 24.0 - w, y - h / 2.0, x - 24.0, y + h / 2.0)
    else:
        box = (x + 24.0, y - h / 2.0, x + 24.0 + w, y + h / 2.0)
    return ref, box


def _estimate_pin_label_box(
    sym: str,
    x: int,
    y: int,
    rot: int,
    flip: int,
    lab: str,
) -> tuple[float, float, float, float]:
    """Estimate the Xschem canvas text bbox for a port or stub label."""
    w = max(12.0, len(lab or "n") * _CHAR_W)
    h = _LINE_H
    if sym in {"cktir_vdd.sym", "cktir_gnd.sym"}:
        dy = -16.0 if sym == "cktir_vdd.sym" else 16.0
        return (x - w / 2.0, y + dy - h / 2.0, x + w / 2.0, y + dy + h / 2.0)
    left_default = sym in {"devices/ipin.sym", "devices/lab_pin.sym"}
    if rot == 1:
        if left_default:
            return (x - h / 2.0, y - 6.0 - w, x + h / 2.0, y - 6.0)
        return (x - h / 2.0, y + 6.0, x + h / 2.0, y + 6.0 + w)
    if rot == 3:
        if left_default:
            return (x - h / 2.0, y + 6.0, x + h / 2.0, y + 6.0 + w)
        return (x - h / 2.0, y - 6.0 - w, x + h / 2.0, y - 6.0)
    base_left = (rot == 2 and flip == 0) or (rot == 0 and flip == 1)
    is_left = (not base_left) if left_default else base_left
    if is_left:
        return (x - 6.0 - w, y - h / 2.0, x - 6.0, y + h / 2.0)
    return (x + 6.0, y - h / 2.0, x + 6.0 + w, y + h / 2.0)


def estimate_label_collisions(
    components: list[tuple[str, int, int, int, int, str]],
) -> tuple[int, list[str]]:
    """Count estimated text label overlaps (label-vs-label and label-vs-foreign-symbol-body).

    Parameters
    ----------
    components:
        List of ``(sym, x, y, rot, flip, attrs_str)`` tuples parsed from ``C`` lines.
    """
    labels: list[tuple[str, str, int, int, tuple[float, float, float, float]]] = []
    bodies: list[tuple[str, tuple[float, float, float, float]]] = []
    for sym, x, y, rot, flip, attr_str in components:
        if sym in _CODE_SYMS:
            continue
        attrs = _parse_attrs(attr_str)
        if sym in _STUB_SYMS or sym in _PORT_SYMS:
            lab = attrs.get("lab", "")
            if not lab:
                continue
            key = f"{attrs.get('name', sym)}({lab})"
            labels.append((key, lab, x, y, _estimate_pin_label_box(sym, x, y, rot, flip, lab)))
            continue
        ref = attrs.get("name", sym)
        if sym.startswith(_BUILTIN_PREFIXES):
            bodies.append((ref, (x - 20.0, y - 24.0, x + 20.0, y + 24.0)))
            _, lbox = _estimate_device_label_box(sym, x, y, rot, flip, attrs)
            labels.append((ref, ref, x, y, lbox))
        else:
            bodies.append((ref, (x - 40.0, y - 30.0, x + 40.0, y + 30.0)))

    collisions: list[str] = []
    # 1. Label-vs-label collisions (ignore co-located same-net rail+port pairs)
    for i, (ka, na, xa, ya, ba) in enumerate(labels):
        for kb, nb, xb, yb, bb in labels[i + 1 :]:
            if na == nb and abs(xa - xb) <= 20 and abs(ya - yb) <= 20:
                continue
            if _boxes_overlap(ba, bb, margin=2.0):
                collisions.append(f"label-overlap:{ka}<->{kb}")

    # 2. Label-vs-foreign-symbol-body collisions (catches long unhoisted formulas intruding into neighbors)
    for key, _, _, _, lbox in labels:
        for bref, bbox in bodies:
            if key == bref:
                continue
            if _boxes_overlap(lbox, bbox, margin=2.0):
                collisions.append(f"label-body:{key}->{bref}")

    return len(collisions), collisions


def _is_wrapper_sheet(sch_path: Path) -> bool:
    """Detect whether a local .sch file represents a 1-MOS, 0-subcircuit passthrough wrapper sheet."""
    if not sch_path.is_file():
        return False
    mos_dev = 0
    other_dev = 0
    local_sub = 0
    for line in sch_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = _COMP_RE.match(line.strip())
        if not m:
            continue
        sym = m.group(1).strip()
        if sym in _STUB_SYMS or sym in _PORT_SYMS or sym in _CODE_SYMS:
            continue
        if sym.startswith(_BUILTIN_PREFIXES):
            if any(tok in sym.lower() for tok in _MOS_SYM_TOKENS):
                mos_dev += 1
            else:
                other_dev += 1
        else:
            local_sub += 1
    return mos_dev == 1 and other_dev == 0 and local_sub == 0


def analyze_xschem_sheet(
    sch_path: Path,
    *,
    wrapper_syms: frozenset[str] = frozenset(),
    tier1_nets: frozenset[str] | None = None,
) -> dict[str, object]:
    """Compute readability & text-collision metrics for a single Xschem .sch file."""
    text = sch_path.read_text(encoding="utf-8", errors="ignore")
    lab_pin_coords: dict[tuple[int, int], tuple[str, str]] = {}
    port_pin_coords: list[tuple[int, int, str]] = []
    wires: list[tuple[int, int, int, int, str]] = []
    comp_xs: set[int] = set()
    builtin_devs: list[tuple[str, int, int]] = []
    parsed_comps: list[tuple[str, int, int, int, int, str]] = []
    wrapper_boxes = 0
    has_geom_digest = False

    for raw in text.splitlines():
        st = raw.strip()
        if not has_geom_digest and _K_DIGEST_RE.match(st):
            has_geom_digest = True
        cm = _COMP_RE.match(st)
        if cm:
            sym = cm.group(1).strip()
            x, y, rot, flip = int(cm.group(2)), int(cm.group(3)), int(cm.group(4)), int(cm.group(5))
            attrs = cm.group(6)
            parsed_comps.append((sym, x, y, rot, flip, attrs))
            lm = _LAB_RE.search(attrs)
            lab = lm.group(1) if lm else ""
            if sym in _STUB_SYMS:
                lab_pin_coords[(x, y)] = (sym, lab)
                continue
            if sym in _PORT_SYMS:
                port_pin_coords.append((x, y, lab))
                continue
            if sym in _CODE_SYMS:
                continue
            comp_xs.add(x)
            if sym in wrapper_syms:
                wrapper_boxes += 1
            if sym.startswith(_BUILTIN_PREFIXES):
                nm_m = _NAME_RE.search(attrs)
                builtin_devs.append((nm_m.group(1) if nm_m else sym, x, y))
            continue
        wm = _WIRE_RE.match(st)
        if wm:
            x1, y1, x2, y2, attrs = int(wm.group(1)), int(wm.group(2)), int(wm.group(3)), int(wm.group(4)), wm.group(5)
            lm = _LAB_RE.search(attrs)
            net = lm.group(1) if lm else ""
            wires.append((x1, y1, x2, y2, net))

    stub_n = 0
    power_stub_n = 0
    real_wire_nets: set[str] = set()
    real_wire_pts: set[tuple[int, int]] = set()
    stub_signal_pts: list[tuple[int, int, str]] = []
    all_wire_nets: set[str] = set()
    for x1, y1, x2, y2, net in wires:
        if net:
            all_wire_nets.add(net)
        end_info = lab_pin_coords.get((x1, y1)) or lab_pin_coords.get((x2, y2))
        if end_info is not None:
            stub_n += 1
            sym_hit, lab_hit = end_info
            if sym_hit in {"cktir_vdd.sym", "cktir_gnd.sym"} or _RAIL_NET_RE.match(net or lab_hit):
                power_stub_n += 1
            else:
                pin_pt = (x2, y2) if (x1, y1) in lab_pin_coords else (x1, y1)
                stub_signal_pts.append((pin_pt[0], pin_pt[1], net or lab_hit))
        else:
            if net:
                real_wire_nets.add(net)
            real_wire_pts.add((x1, y1))
            real_wire_pts.add((x2, y2))

    # A device is "isolated" if it has >=1 non-rail signal stub yet zero continuous wires attached to any pin.
    isolated_devs: list[str] = []
    for dname, dx, dy in builtin_devs:
        has_real = any(abs(wx - dx) <= 30 and abs(wy - dy) <= 40 for wx, wy in real_wire_pts)
        has_sig_stub = any(abs(sx - dx) <= 30 and abs(sy - dy) <= 40 for sx, sy, _ in stub_signal_pts)
        if has_sig_stub and not has_real:
            isolated_devs.append(dname)

    collisions = 0
    for i, (ax1, ay1, ax2, ay2, an) in enumerate(wires):
        for bx1, by1, bx2, by2, bn in wires[i + 1 :]:
            if an and bn and an != bn and _segs_collide(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2):
                collisions += 1
    for px, py, pn in port_pin_coords:
        if pn and any(wn and wn != pn and _pt_on_seg(px, py, x1, y1, x2, y2) for x1, y1, x2, y2, wn in wires):
            collisions += 1

    label_collision_count, label_collisions = estimate_label_collisions(parsed_comps)

    total_n = len(wires)
    real_n = total_n - stub_n
    signal_stub_n = stub_n - power_stub_n
    signal_total_n = real_n + signal_stub_n
    stub_ratio = round(stub_n / total_n, 4) if total_n else 0.0
    signal_stub_ratio = round(signal_stub_n / signal_total_n, 4) if signal_total_n else 0.0

    tier1_routed_ratio: float | None = None
    if tier1_nets is not None:
        present_t1 = tier1_nets & all_wire_nets
        if present_t1:
            tier1_routed_ratio = round(len(present_t1 & real_wire_nets) / len(present_t1), 4)

    return {
        "sheet": sch_path.name,
        "has_geom_digest": has_geom_digest,
        "total_wires": total_n,
        "stub_wires": stub_n,
        "power_stub_wires": power_stub_n,
        "signal_stub_wires": signal_stub_n,
        "real_wires": real_n,
        "stub_ratio": stub_ratio,
        "signal_stub_ratio": signal_stub_ratio,
        "tier1_routed_ratio": tier1_routed_ratio,
        "wrapper_box_count": wrapper_boxes,
        "collision_count": collisions,
        "label_collision_count": label_collision_count,
        "label_collisions": label_collisions[:20],
        "isolated_device_count": len(isolated_devs),
        "isolated_devices": sorted(isolated_devs),
        "x_columns": sorted(comp_xs),
    }


def _metrics_to_dict(item: object) -> dict[str, object]:
    if is_dataclass(item) and not isinstance(item, type):
        return asdict(item)
    if isinstance(item, Mapping):
        return dict(item)
    raise TypeError(f"Unsupported fidelity metrics entry: {type(item).__name__}")


def aggregate_fidelity_metrics(
    fidelity_metrics: Mapping[str, object],
) -> dict[str, object]:
    """Aggregate per-sheet FidelityMetrics into Charter Law 7 project totals."""
    if not fidelity_metrics:
        return {}
    per_sheet: dict[str, dict[str, object]] = {}
    ratios: list[float] = []
    subckt_mism = 0
    added_jogs = 0
    reanchor_fb = 0
    transposed = 0
    nudges = 0
    isolated = 0
    for mname, raw in sorted(fidelity_metrics.items()):
        rec = _metrics_to_dict(raw)
        per_sheet[mname] = rec
        ratios.append(float(rec.get("upstream_wire_preserved_ratio", 1.0)))
        subckt_mism += int(rec.get("subckt_pin_mismatch_count", 0))
        added_jogs += int(rec.get("added_jog_count", 0))
        reanchor_fb += int(rec.get("reanchor_fallback_count", 0))
        transposed += int(rec.get("transposed_pin_pair_count", 0))
        nudges += int(rec.get("footprint_nudge_count", 0))
        isolated += int(rec.get("isolated_device_count", 0))
    return {
        "sheet_count": len(per_sheet),
        "min_upstream_wire_preserved_ratio": round(min(ratios), 4) if ratios else 1.0,
        "subckt_pin_mismatch_count": subckt_mism,
        "added_jog_count": added_jogs,
        "reanchor_fallback_count": reanchor_fb,
        "transposed_pin_pair_count": transposed,
        "footprint_nudge_count": nudges,
        "isolated_device_count": isolated,
        "per_sheet": per_sheet,
    }


def analyze_xschem_project(
    proj_dir: Path,
    top_name: str,
    *,
    design: Design | None = None,
    fidelity_metrics: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Walk hierarchy from *top_name*.sch and compute per-sheet & aggregate readability + fidelity metrics."""
    visited: list[str] = []
    seen: set[str] = set()
    queue = [top_name]
    while queue:
        mod = queue.pop(0)
        if mod in seen:
            continue
        seen.add(mod)
        sch_path = proj_dir / f"{mod}.sch"
        if not sch_path.is_file():
            continue
        visited.append(mod)
        for line in sch_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = _COMP_RE.match(line.strip())
            if not m:
                continue
            sym = m.group(1).strip()
            if sym.startswith(_BUILTIN_PREFIXES):
                continue
            sub_mod = Path(sym).stem
            if sub_mod not in seen and (proj_dir / f"{sub_mod}.sch").is_file():
                queue.append(sub_mod)

    wrapper_syms = frozenset(
        f"{m}.sym" for m in visited if m != top_name and _is_wrapper_sheet(proj_dir / f"{m}.sch")
    )

    t1_by_mod: dict[str, frozenset[str]] = {}
    if design is not None:
        for mname, mod in design.modules.items():
            pin_counts: dict[str, int] = {}
            for dev in mod.devices.values():
                for net in dev.pins.values():
                    pin_counts[net] = pin_counts.get(net, 0) + 1
            for inst in mod.instances.values():
                for net in inst.pin_bindings.values():
                    pin_counts[net] = pin_counts.get(net, 0) + 1
            t1_by_mod[mname] = frozenset(
                n for n in classify_visual_nets(mod).tier1_signal_nets if pin_counts.get(n, 0) >= 2
            )

    sheets: list[dict[str, object]] = []
    tot_n = 0
    tot_stub = 0
    tot_power_stub = 0
    tot_wrap = 0
    tot_collisions = 0
    tot_label_collisions = 0
    tot_isolated = 0
    isolated_all: list[str] = []
    label_collisions_all: list[str] = []
    t1_ratios: list[float] = []
    for mname in visited:
        rec = analyze_xschem_sheet(
            proj_dir / f"{mname}.sch",
            wrapper_syms=wrapper_syms,
            tier1_nets=t1_by_mod.get(mname),
        )
        sheets.append(rec)
        tot_n += int(rec["total_wires"])
        tot_stub += int(rec["stub_wires"])
        tot_power_stub += int(rec["power_stub_wires"])
        tot_wrap += int(rec["wrapper_box_count"])
        tot_collisions += int(rec["collision_count"])
        tot_label_collisions += int(rec["label_collision_count"])
        tot_isolated += int(rec["isolated_device_count"])
        isolated_all.extend(f"{mname}.{dn}" for dn in rec["isolated_devices"])  # type: ignore[union-attr]
        label_collisions_all.extend(f"{mname}:{lc}" for lc in rec["label_collisions"])  # type: ignore[union-attr]
        if rec["tier1_routed_ratio"] is not None:
            t1_ratios.append(float(rec["tier1_routed_ratio"]))

    tot_real = tot_n - tot_stub
    tot_sig_stub = tot_stub - tot_power_stub
    tot_sig_total = tot_real + tot_sig_stub
    agg_stub_ratio = round(tot_stub / tot_n, 4) if tot_n else 0.0
    agg_sig_stub_ratio = round(tot_sig_stub / tot_sig_total, 4) if tot_sig_total else 0.0
    agg_t1_ratio = round(sum(t1_ratios) / len(t1_ratios), 4) if t1_ratios else None
    result: dict[str, object] = {
        "sheet_count": len(sheets),
        "total_wires": tot_n,
        "stub_wires": tot_stub,
        "power_stub_wires": tot_power_stub,
        "signal_stub_wires": tot_sig_stub,
        "real_wires": tot_real,
        "stub_ratio": agg_stub_ratio,
        "signal_stub_ratio": agg_sig_stub_ratio,
        "tier1_routed_ratio": agg_t1_ratio,
        "wrapper_box_count": tot_wrap,
        "collision_count": tot_collisions,
        "label_collision_count": tot_label_collisions,
        "label_collisions": label_collisions_all[:30],
        "isolated_device_count": tot_isolated,
        "isolated_devices": isolated_all,
        "wrapper_syms": sorted(wrapper_syms),
        "sheets": sheets,
    }
    if fidelity_metrics:
        result["fidelity"] = aggregate_fidelity_metrics(fidelity_metrics)
    return result


def check_readability_thresholds(
    metrics: Mapping[str, object],
    *,
    min_tier1_routed_ratio: float = 0.80,
    max_stub_ratio: float = 0.45,
    max_wrapper_boxes: int = 0,
    max_isolated_devices: int = 0,
    fallback_auto_sketch: bool = False,
    use_signal_stub_ratio: bool = False,
    max_label_collisions: int | None = None,
    min_upstream_wire_preserved_ratio: float | None = None,
    max_subckt_pin_mismatch: int | None = None,
    max_reanchor_fallbacks: int | None = None,
) -> list[str]:
    """Return human-readable gate violations when readability or Law 7 fidelity thresholds fail."""
    issues: list[str] = []
    if fallback_auto_sketch:
        issues.append("silent fallback to zero-LLM auto_sketch is disallowed under --enforce-readability (provide --geometry-source)")
    ratio_key = "signal_stub_ratio" if use_signal_stub_ratio and "signal_stub_ratio" in metrics else "stub_ratio"
    stub_ratio = float(metrics.get(ratio_key, 1.0))
    if stub_ratio > max_stub_ratio:
        issues.append(f"{ratio_key}={stub_ratio:.3f} exceeds max {max_stub_ratio:.2f}")
    if int(metrics.get("collision_count", 0)) > 0:
        issues.append(f"collision_count={int(metrics['collision_count'])} foreign net collisions detected")
    if max_label_collisions is not None:
        lcoll = int(metrics.get("label_collision_count", 0))
        if lcoll > max_label_collisions:
            issues.append(f"label_collision_count={lcoll} exceeds max {max_label_collisions}")
    if int(metrics.get("isolated_device_count", 0)) > max_isolated_devices:
        issues.append(
            f"isolated_device_count={int(metrics['isolated_device_count'])} exceeds max {max_isolated_devices}"
        )
    t1 = metrics.get("tier1_routed_ratio")
    if t1 is not None and float(t1) < min_tier1_routed_ratio:
        issues.append(f"tier1_routed_ratio={float(t1):.3f} below min {min_tier1_routed_ratio:.2f}")
    wcount = int(metrics.get("wrapper_box_count", 0))
    if wcount > max_wrapper_boxes:
        issues.append(f"wrapper_box_count={wcount} exceeds max {max_wrapper_boxes}")

    fid = metrics.get("fidelity")
    if isinstance(fid, Mapping):
        if min_upstream_wire_preserved_ratio is not None:
            pres = float(fid.get("min_upstream_wire_preserved_ratio", 1.0))
            if pres < min_upstream_wire_preserved_ratio:
                issues.append(
                    f"min_upstream_wire_preserved_ratio={pres:.3f} below min {min_upstream_wire_preserved_ratio:.2f}"
                )
        if max_subckt_pin_mismatch is not None:
            mism = int(fid.get("subckt_pin_mismatch_count", 0))
            if mism > max_subckt_pin_mismatch:
                issues.append(f"subckt_pin_mismatch_count={mism} exceeds max {max_subckt_pin_mismatch}")
        if max_reanchor_fallbacks is not None:
            fb = int(fid.get("reanchor_fallback_count", 0))
            if fb > max_reanchor_fallbacks:
                issues.append(f"reanchor_fallback_count={fb} exceeds max {max_reanchor_fallbacks}")
    return issues
