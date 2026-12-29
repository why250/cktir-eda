"""Static readability metrics for generated Xschem schematics (Phase 1.5 G-READ probe).

Measures per-sheet and aggregate wire continuity (``stub_ratio``, ``tier1_routed_ratio``),
single-device wrapper box counts (``wrapper_box_count``), and component X-column pitch
without requiring an external Xschem binary.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from cktir.model import Design
from cktir.schematic.api import classify_visual_nets

__all__ = ["analyze_xschem_project", "analyze_xschem_sheet", "check_readability_thresholds"]

_WIRE_RE = re.compile(r"^N\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+\{(.*)\}\s*$")
_COMP_RE = re.compile(r"^C\s+\{([^}]+)\}\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+\{(.*)\}\s*$")
_LAB_RE = re.compile(r"\blab=([^\s}]+)")
_BUILTIN_PREFIXES = ("devices/", "sky130_fd_pr/", "gf180mcu_fd_pr/", "sg13g2_pr/", "cktir_")


_MOS_SYM_TOKENS = ("nfet", "pfet", "nmos", "pmos")


_STUB_SYMS = frozenset({"devices/lab_pin.sym", "cktir_vdd.sym", "cktir_gnd.sym"})
_PORT_SYMS = frozenset({"devices/ipin.sym", "devices/opin.sym", "devices/iopin.sym"})
_RAIL_NET_RE = re.compile(r"^(?:vdd|vss|gnd|vee|sub|0)(?:[a-z0-9_]*)$", re.IGNORECASE)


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
        if sym in _STUB_SYMS or sym in _PORT_SYMS or sym in {"devices/code.sym", "devices/code_shown.sym"}:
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
    """Compute readability metrics for a single Xschem .sch file."""
    text = sch_path.read_text(encoding="utf-8", errors="ignore")
    lab_pin_coords: dict[tuple[int, int], tuple[str, str]] = {}
    port_pin_coords: list[tuple[int, int, str]] = []
    wires: list[tuple[int, int, int, int, str]] = []
    comp_xs: set[int] = set()
    builtin_devs: list[tuple[str, int, int]] = []
    wrapper_boxes = 0

    for raw in text.splitlines():
        st = raw.strip()
        cm = _COMP_RE.match(st)
        if cm:
            sym, x, y, attrs = cm.group(1).strip(), int(cm.group(2)), int(cm.group(3)), cm.group(6)
            lm = _LAB_RE.search(attrs)
            lab = lm.group(1) if lm else ""
            if sym in _STUB_SYMS:
                lab_pin_coords[(x, y)] = (sym, lab)
                continue
            if sym in _PORT_SYMS:
                port_pin_coords.append((x, y, lab))
                continue
            if sym in {"devices/code.sym", "devices/code_shown.sym"}:
                continue
            comp_xs.add(x)
            if sym in wrapper_syms:
                wrapper_boxes += 1
            if sym.startswith(_BUILTIN_PREFIXES):
                nm_m = re.search(r"\bname=([^\s}]+)", attrs)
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
        "isolated_device_count": len(isolated_devs),
        "isolated_devices": sorted(isolated_devs),
        "x_columns": sorted(comp_xs),
    }


def analyze_xschem_project(
    proj_dir: Path,
    top_name: str,
    *,
    design: Design | None = None,
) -> dict[str, object]:
    """Walk hierarchy from *top_name*.sch and compute per-sheet & aggregate readability metrics."""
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
            # Only multi-pin (>=2 internal pins) Tier-1 nets can be continuously wired
            t1_by_mod[mname] = frozenset(
                n for n in classify_visual_nets(mod).tier1_signal_nets if pin_counts.get(n, 0) >= 2
            )

    sheets: list[dict[str, object]] = []
    tot_n = 0
    tot_stub = 0
    tot_power_stub = 0
    tot_wrap = 0
    tot_collisions = 0
    tot_isolated = 0
    isolated_all: list[str] = []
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
        tot_isolated += int(rec["isolated_device_count"])
        isolated_all.extend(f"{mname}.{dn}" for dn in rec["isolated_devices"])  # type: ignore[union-attr]
        if rec["tier1_routed_ratio"] is not None:
            t1_ratios.append(float(rec["tier1_routed_ratio"]))

    tot_real = tot_n - tot_stub
    tot_sig_stub = tot_stub - tot_power_stub
    tot_sig_total = tot_real + tot_sig_stub
    agg_stub_ratio = round(tot_stub / tot_n, 4) if tot_n else 0.0
    agg_sig_stub_ratio = round(tot_sig_stub / tot_sig_total, 4) if tot_sig_total else 0.0
    agg_t1_ratio = round(sum(t1_ratios) / len(t1_ratios), 4) if t1_ratios else None
    return {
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
        "isolated_device_count": tot_isolated,
        "isolated_devices": isolated_all,
        "wrapper_syms": sorted(wrapper_syms),
        "sheets": sheets,
    }


def check_readability_thresholds(
    metrics: Mapping[str, object],
    *,
    min_tier1_routed_ratio: float = 0.80,
    max_stub_ratio: float = 0.45,
    max_wrapper_boxes: int = 0,
    max_isolated_devices: int = 0,
    fallback_auto_sketch: bool = False,
    use_signal_stub_ratio: bool = False,
) -> list[str]:
    """Return human-readable gate violations when Phase 1.5 / Milestone 2 readability thresholds fail."""
    issues: list[str] = []
    if fallback_auto_sketch:
        issues.append("silent fallback to zero-LLM auto_sketch is disallowed under --enforce-readability (provide --geometry-source)")
    ratio_key = "signal_stub_ratio" if use_signal_stub_ratio and "signal_stub_ratio" in metrics else "stub_ratio"
    stub_ratio = float(metrics.get(ratio_key, 1.0))
    if stub_ratio > max_stub_ratio:
        issues.append(f"{ratio_key}={stub_ratio:.3f} exceeds max {max_stub_ratio:.2f}")
    if int(metrics.get("collision_count", 0)) > 0:
        issues.append(f"collision_count={int(metrics['collision_count'])} foreign net collisions detected")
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
    return issues
