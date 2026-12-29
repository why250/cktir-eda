"""D4 zero-jog Xschem schematic backend and cross-EDA SVS roundtrip verifier."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from cktir.backend import SpiceBackend
from cktir.model import Design, Device, Instance, Module
from cktir.motifs import classify_rails, detect_motifs
from cktir.svs import check_svs

from ._eda_routing import ModuleGeometryPlan, reanchor_geometry_plan
from ._frontend_io import get_device_extension
from .icproj_geometry import load_icproj_geometry_plans
from .xschem_extract import _extract_xschem_sch_design, _norm_design_for_xschem_svs, verify_xschem_extraction
from .xschem_layout import (
    XschemObstacleBox,
    compact_geometry_plan_columns,
    expand_xschem_plan_ink_spacing,
    finalize_xschem_port_taps_and_stubs,
    plan_xschem_ports_and_wires,
)
from .xschem_pdk import fmt_xschem_attr, infer_pdk, resolve_xschem_device_symbol
from .xschem_project import render_code_blocks, write_xschemrc
from .xschem_sym import fold_module_port_buses, render_xschem_rail_sym, render_xschem_sym
from .xschem_sym_upstream import extract_subcircuit_symbol_geometry, resolve_xschem_plan_scale

D4_ORIENTS: tuple[str, ...] = ("R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90")


def apply_d4(dx: float, dy: float, orient: str) -> tuple[float, float]:
    """Apply a dihedral D4 orientation transform to a local pin offset (dx, dy)."""
    o = orient.upper()
    if o == "R0":
        return (dx, dy)
    if o == "R90":
        return (-dy, dx)
    if o == "R180":
        return (-dx, -dy)
    if o == "R270":
        return (dy, -dx)
    if o == "MY":
        return (-dx, dy)
    if o == "MX":
        return (dx, -dy)
    if o == "MYR90":
        return (-dy, -dx)
    if o == "MXR90":
        return (dy, dx)
    raise ValueError(f"Unsupported D4 orientation '{orient}'. Expected one of {D4_ORIENTS}.")


def _snap_grid(val: float, grid_step: float) -> float:
    return round(round(val / grid_step) * grid_step, 4)


def solve_d4_zero_jog_origin(
    pin_offsets: dict[str, tuple[float, float]], target_anchors: dict[str, tuple[float, float]], *,
    grid_step: float = 20.0, allowed_orients: tuple[str, ...] = ("R0", "MY"),
) -> tuple[str, float, float, float]:
    """Solve (orient, origin_x, origin_y, total_error) on a legal EDA grid with D4 orientation constraints."""
    best: tuple[float, str, float, float] | None = None
    common = [p for p in target_anchors if p in pin_offsets]
    for orient in allowed_orients:
        t_offsets = {p: apply_d4(pin_offsets[p][0], pin_offsets[p][1], orient) for p in pin_offsets}
        if common:
            ox_raw = sum(target_anchors[p][0] - t_offsets[p][0] for p in common) / len(common)
            oy_raw = sum(target_anchors[p][1] - t_offsets[p][1] for p in common) / len(common)
        else:
            ox_raw, oy_raw = 0.0, 0.0
        ox = _snap_grid(ox_raw, grid_step)
        oy = _snap_grid(oy_raw, grid_step)
        err = sum(
            abs((ox + t_offsets[p][0]) - target_anchors[p][0])
            + abs((oy + t_offsets[p][1]) - target_anchors[p][1])
            for p in common
        )
        cand = (err, orient, ox, oy)
        if best is None or cand[0] < best[0]:
            best = cand
    assert best is not None
    return best[1], best[2], best[3], round(best[0], 4)


def _build_neighbor_target_anchors(
    dev: Device, placed_pins: dict[str, tuple[float, float]], net_to_pins: dict[str, list[tuple[float, float]]], *,
    ignore_nets: set[str] | frozenset[str] = frozenset(),
) -> dict[str, tuple[float, float]]:
    """Build per-pin target anchor coordinates from already-placed neighboring pins on shared nets."""
    anchors: dict[str, tuple[float, float]] = {}
    for pin_name, net in dev.pins.items():
        if pin_name in placed_pins:
            anchors[pin_name] = placed_pins[pin_name]
            continue
        qualified = f"{dev.ref}.{pin_name}"
        if qualified in placed_pins:
            anchors[pin_name] = placed_pins[qualified]
            continue
        if net in ignore_nets:
            continue
        pts = net_to_pins.get(net)
        if pts:
            anchors[pin_name] = (sum(pt[0] for pt in pts) / len(pts), sum(pt[1] for pt in pts) / len(pts))
    return anchors


def _place_with_d4_anchors(
    offsets: dict[str, tuple[float, float]], anchors: dict[str, tuple[float, float]], base_x: float, base_y: float,
    placed_origins: list[tuple[float, float]], *, grid_step: float, allowed_orients: tuple[str, ...],
    min_sep_x: float, min_sep_y: float, max_pull: float,
) -> tuple[str, float, float, float]:
    """Solve D4 orientation & origin using neighbor anchors while preventing symbol overlap."""
    base_ox = _snap_grid(base_x, grid_step)
    base_oy = _snap_grid(base_y, grid_step)

    def _clear(cx: float, cy: float) -> bool:
        return all(abs(cx - px) >= min_sep_x - 1e-4 or abs(cy - py) >= min_sep_y - 1e-4 for px, py in placed_origins)

    if not anchors:
        if _clear(base_ox, base_oy):
            return allowed_orients[0], base_ox, base_oy, 0.0
        for step in range(1, 20):
            for dy in (step * min_sep_y, -step * min_sep_y):
                if _clear(base_ox, base_oy + dy):
                    return allowed_orients[0], base_ox, base_oy + dy, 0.0
        return allowed_orients[0], base_ox, base_oy, 0.0

    orient, ox_sol, oy_sol, err = solve_d4_zero_jog_origin(
        offsets, anchors, grid_step=grid_step, allowed_orients=allowed_orients,
    )
    if abs(ox_sol - base_ox) <= max_pull and abs(oy_sol - base_oy) <= max_pull and _clear(ox_sol, oy_sol):
        return orient, ox_sol, oy_sol, err

    candidates = (
        [(ox_sol, base_oy), (base_ox, oy_sol)]
        if abs(base_oy - oy_sol) >= abs(base_ox - ox_sol)
        else [(base_ox, oy_sol), (ox_sol, base_oy)]
    )
    for cx, cy in [*candidates, (base_ox, base_oy)]:
        if _clear(cx, cy):
            return orient, cx, cy, err
    for step in range(1, 20):
        for dy in (step * min_sep_y, -step * min_sep_y):
            if _clear(base_ox, base_oy + dy):
                return orient, base_ox, base_oy + dy, err
    return orient, base_ox, base_oy, err


_XSCHEM_D4_ROT_MIR: dict[str, tuple[int, int]] = {
    "R0": (0, 0), "R90": (1, 0), "R180": (2, 0), "R270": (3, 0),
    "MY": (0, 1), "MX": (2, 1), "MYR90": (1, 1), "MXR90": (3, 1),
}
_PORT_SYMS: dict[str, str] = {"in": "devices/ipin.sym", "out": "devices/opin.sym", "inout": "devices/iopin.sym"}
_ALL_PORT_SYMS: frozenset[str] = frozenset({"devices/lab_pin.sym", *_PORT_SYMS.values()})


_BUS_ELEM_RE = re.compile(r"^(.+)<(\d+)>$")
_BUS_SLICE_RE = re.compile(r"^.+<\d+:\d+>$")


def _infer_bus_net_name(nets: list[str], net_to_bus: Mapping[str, str], fallback: str) -> str:
    """Infer parent bus net name from matched member nets without overwriting internal buses."""
    for net in nets:
        if net in net_to_bus:
            return net_to_bus[net]
    if len(nets) == 1 and _BUS_SLICE_RE.match(nets[0]):
        return nets[0]
    if nets:
        matches = [_BUS_ELEM_RE.match(n) for n in nets]
        if all(m is not None for m in matches):
            stems = {m.group(1) for m in matches if m is not None}
            idxs = [int(m.group(2)) for m in matches if m is not None]
            if len(stems) == 1 and len(set(idxs)) == len(idxs) and max(idxs) - min(idxs) == len(idxs) - 1:
                return f"{next(iter(stems))}<{idxs[0]}:{idxs[-1]}>"
    return fallback


def fold_module_for_xschem(
    mod: Module, *, sub_modules: Mapping[str, Module] | None = None,
) -> Module:
    """Collapse DeviceArray, InstanceArray, and PortBus members into compact Xschem bused entries."""
    dev_arrays = getattr(mod, "device_arrays", ()) or ()
    inst_arrays = getattr(mod, "instance_arrays", ()) or ()
    port_buses = getattr(mod, "port_buses", ()) or ()
    if not (dev_arrays or inst_arrays or port_buses):
        return mod

    folded = fold_module_port_buses(mod)
    net_to_bus = {m: bus.raw_name for bus in port_buses for m in bus.members}
    dev_member_to_arr = {m: arr for arr in dev_arrays for m in arr.members}
    folded_devs: dict[str, Device] = {}
    emitted_dev_arrs: set[str] = set()
    for ref, dev in mod.devices.items():
        arr = dev_member_to_arr.get(ref)
        if arr is None:
            folded_devs[ref] = dev
        elif arr.raw_ref not in emitted_dev_arrs:
            emitted_dev_arrs.add(arr.raw_ref)
            folded_devs[arr.raw_ref] = Device(
                ref=arr.raw_ref,
                kind=arr.kind or dev.kind,
                variant=arr.variant or dev.variant,
                pins=dict(arr.pin_bindings),
                value=arr.value if arr.value is not None else dev.value,
                params=dict(arr.params) if arr.params else dict(dev.params),
                extensions=dict(dev.extensions),
            )

    inst_member_to_arr = {m: arr for arr in inst_arrays for m in arr.members}
    folded_insts: dict[str, Instance] = {}
    emitted_inst_arrs: set[str] = set()
    for iname, inst in mod.instances.items():
        arr = inst_member_to_arr.get(iname)
        if arr is None:
            sub_mod = (sub_modules or {}).get(inst.module_name)
            sub_buses = getattr(sub_mod, "port_buses", ()) or () if sub_mod is not None else ()
            if sub_buses:
                sub_m2b = {m: bus for bus in sub_buses for m in bus.members}
                sb_nets: dict[str, list[str]] = {}
                for bus in sub_buses:
                    sb_nets[bus.raw_name] = [inst.pin_bindings[m] for m in bus.members if m in inst.pin_bindings]
                new_pins: dict[str, str] = {}
                seen_sb: set[str] = set()
                for pk, net in inst.pin_bindings.items():
                    sbus = sub_m2b.get(pk)
                    if sbus is None:
                        new_pins[pk] = net_to_bus.get(net, net)
                    elif sbus.raw_name not in seen_sb:
                        seen_sb.add(sbus.raw_name)
                        new_pins[sbus.raw_name] = _infer_bus_net_name(sb_nets[sbus.raw_name], net_to_bus, sbus.raw_name)
                folded_insts[iname] = replace(inst, pin_bindings=new_pins)
            else:
                folded_insts[iname] = inst
        elif arr.raw_name not in emitted_inst_arrs:
            emitted_inst_arrs.add(arr.raw_name)
            folded_insts[arr.raw_name] = Instance(
                name=arr.raw_name,
                module_name=arr.module_name or inst.module_name,
                pin_bindings=dict(arr.pin_bindings),
                param_bindings=dict(arr.param_bindings) if arr.param_bindings else dict(inst.param_bindings),
            )
    return replace(folded, devices=folded_devs, instances=folded_insts)


def _has_folded_plan_anchors(mod: Module, geometry_plan: ModuleGeometryPlan | None) -> bool:
    """Return True when geometry_plan carries folded DeviceArray or InstanceArray anchors."""
    if geometry_plan is None:
        return False
    placements = getattr(geometry_plan, "placements", None) or {}
    if not placements:
        return False
    for arr in getattr(mod, "device_arrays", ()) or ():
        if arr.raw_ref in placements:
            return True
    for arr in getattr(mod, "instance_arrays", ()) or ():
        if arr.raw_name in placements or f"inst:{arr.raw_name}" in placements:
            return True
    return False


class XschemBackend:
    """Open-source Xschem (.sch) schematic and companion SPICE (.spice) materializer using D4 grid alignment."""

    name = "xschem"

    _SYM_MAP: dict[str, str] = {
        "nmos": "devices/nmos4.sym", "pmos": "devices/pmos4.sym", "res": "devices/res.sym", "cap": "devices/capa.sym",
        "ind": "devices/ind.sym", "diode": "devices/diode.sym", "npn": "devices/npn.sym", "pnp": "devices/pnp.sym",
        "vsrc": "devices/vsource.sym", "isrc": "devices/isource.sym",
    }

    _PIN_OFFSETS: dict[str, dict[str, tuple[float, float]]] = {
        "devices/nmos4.sym": {"D": (20.0, -30.0), "G": (-20.0, 0.0), "S": (20.0, 30.0), "B": (20.0, 0.0)},
        "devices/pmos4.sym": {"S": (20.0, -30.0), "G": (-20.0, 0.0), "D": (20.0, 30.0), "B": (20.0, 0.0)},
        "devices/res.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)}, "devices/capa.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)},
        "devices/ind.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)}, "devices/diode.sym": {"A": (0.0, -30.0), "K": (0.0, 30.0)},
        "devices/npn.sym": {"C": (20.0, -30.0), "B": (-20.0, 0.0), "E": (20.0, 30.0)}, "devices/pnp.sym": {"E": (20.0, -30.0), "B": (-20.0, 0.0), "C": (20.0, 30.0)},
        "devices/vsource.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)}, "devices/isource.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)},
    }

    def emit_netlist(self, design: Design) -> str:
        return SpiceBackend().emit_netlist(design)

    def render_xschem_sch(
        self, mod: Module, *, geometry_plan: ModuleGeometryPlan | None = None,
        sub_pin_offsets: Mapping[str, Mapping[str, tuple[float, float]]] | None = None,
        pdk: str | None = None, code_blocks: list[str] | None = None,
        collected_stubs: dict[str, str] | None = None,
        fold_arrays: bool | None = None,
        sub_modules: Mapping[str, Module] | None = None,
    ) -> str:
        from cktir.backends_eda import _compute_grid_positions

        use_folded = bool(fold_arrays) if fold_arrays is not None else _has_folded_plan_anchors(mod, geometry_plan)
        if use_folded:
            mod = fold_module_for_xschem(mod, sub_modules=sub_modules)
        pos = _compute_grid_positions(mod)
        motifs = detect_motifs(mod)
        power, ground = classify_rails(mod)
        all_rails = power | ground
        port_names = set(mod.ports)
        mirror_right_refs = {m.devices[1] for m in motifs if m.kind == "diff_pair" and len(m.devices) == 2}
        mirror_left_refs = {m.devices[0] for m in motifs if m.kind == "current_mirror" and len(m.devices) >= 2}

        k_props = " ".join(f"{k}={v}" for k, v in sorted(mod.params.items()))
        k_line = f'K {{cktir_params="{k_props}"}}' if k_props else "K {}"
        lines = ["v {xschem version=3.4.5 file_version=1.2}", "G {}", k_line, "V {}", "S {}", "E {}"]
        net_pins_f: dict[str, list[tuple[float, float]]] = {}
        pin_coords_by_net: dict[str, list[tuple[str, int, int, str]]] = {}
        all_pin_coords: dict[tuple[float, float], set[str]] = {}
        placed_origins: list[tuple[float, float]] = []
        placed_boxes: list[XschemObstacleBox] = []
        placed_pins: dict[str, tuple[float, float]] = {}
        x_dev_offset = 240 if mod.instances else 0

        _plan_step = float(getattr(geometry_plan, "grid_step", 20.0) or 20.0) if geometry_plan is not None else 20.0
        _plan_scale = (20.0 / _plan_step) if 0.0 < _plan_step < 20.0 else 1.0
        geometry_plan = compact_geometry_plan_columns(geometry_plan, plan_scale=_plan_scale)
        geometry_plan = expand_xschem_plan_ink_spacing(geometry_plan, plan_scale=_plan_scale)
        gp_placements = getattr(geometry_plan, "placements", None) or {}
        inst_cursor_y = 120
        for inst in mod.instances.values():
            sub_offs = (sub_pin_offsets or {}).get(inst.module_name, {})
            gp_inst = gp_placements.get(inst.name) or gp_placements.get(f"inst:{inst.name}")
            inst_orient = str(getattr(gp_inst, "orient", "R0") or "R0").upper() if gp_inst is not None else "R0"
            t_sub_offs = {pn: apply_d4(dx, dy, inst_orient) for pn, (dx, dy) in sub_offs.items()}
            half_h = int(max((abs(dy) for _, dy in t_sub_offs.values()), default=60))
            half_w = float(max((abs(dx) for dx, _ in t_sub_offs.values()), default=60.0))
            if gp_inst is not None:
                inst_x = int(round(_snap_grid(float(gp_inst.x) * _plan_scale, 20.0)))
                inst_y = int(round(_snap_grid(float(gp_inst.y) * _plan_scale, 20.0)))
                while any(abs(inst_x - px) < 160.0 and abs(inst_y - py) < 120.0 for px, py in placed_origins):
                    inst_y += max(half_h * 2 + 60, 160)
                while any(
                    net not in all_pin_coords.get((float(int(round(inst_x + t_sub_offs[pn][0]))), float(int(round(inst_y + t_sub_offs[pn][1])))), {net})
                    for pn, net in inst.pin_bindings.items() if pn in t_sub_offs
                ):
                    inst_y += 40
            else:
                inst_x = 120
                inst_y = int(round((inst_cursor_y + half_h) / 20.0)) * 20
            inst_attrs = [f"name={inst.name}"]
            for pk, pv in sorted(inst.param_bindings.items()):
                inst_attrs.append(fmt_xschem_attr(pk, pv))
            inst_rot, inst_mir = _XSCHEM_D4_ROT_MIR.get(inst_orient, (0, 0))
            lines.append(f"C {{{inst.module_name}.sym}} {inst_x} {inst_y} {inst_rot} {inst_mir} {{{' '.join(inst_attrs)}}}")
            placed_origins.append((float(inst_x), float(inst_y)))
            bw, bh = max(20.0, half_w - 20.0), max(20.0, float(half_h) - 20.0)
            placed_boxes.append(XschemObstacleBox(inst_x - bw, inst_y - bh, inst_x + bw, inst_y + bh, inst.name))
            for p_idx, (pname, net) in enumerate(inst.pin_bindings.items()):
                if pname in t_sub_offs:
                    px, py = int(round(inst_x + t_sub_offs[pname][0])), int(round(inst_y + t_sub_offs[pname][1]))
                else:
                    px, py = inst_x + 80, inst_y + p_idx * 40
                all_pin_coords.setdefault((float(px), float(py)), set()).add(net)
                pin_coords_by_net.setdefault(net, []).append((inst.name, px, py, pname))
                if net not in all_rails:
                    net_pins_f.setdefault(net, []).append((float(px), float(py)))
            inst_cursor_y = inst_y + max(half_h, len(inst.pin_bindings) * 20) + 120

        def _xschem_allowed(r: str, d: object) -> tuple[str, ...]:
            if r in (mirror_right_refs | mirror_left_refs):
                return ("MY",)
            return ("R0", "R90", "R180", "R270") if getattr(d, "kind", "") in ("res", "cap", "ind", "diode") else ("R0", "MY")

        upstream = reanchor_geometry_plan(geometry_plan, mod.devices, 20.0, _xschem_allowed, scale=_plan_scale, min_sep_x=80.0, min_sep_y=100.0) if geometry_plan is not None else {}
        eff_pdk = pdk or infer_pdk(mod)
        for ref, dev in mod.devices.items():
            col, row = pos[ref]
            spec = resolve_xschem_device_symbol(dev, pdk=eff_pdk, module_params=None, ext_override=get_device_extension(mod, dev, "xschem"))
            sym, offsets, attrs = spec.sym_path, spec.pin_offsets, spec.attrs
            if spec.inline_sym_text and collected_stubs is not None:
                collected_stubs[sym] = spec.inline_sym_text
            target_x = 160.0 + x_dev_offset + col * 180.0
            target_y = 120.0 + row * 160.0
            if ref in upstream:
                orient, ox, oy = upstream[ref]
            elif offsets:
                anchors = _build_neighbor_target_anchors(dev, placed_pins, net_pins_f, ignore_nets=all_rails)
                orient, ox, oy, _err = _place_with_d4_anchors(
                    offsets, anchors, target_x, target_y, placed_origins, grid_step=20.0, allowed_orients=_xschem_allowed(ref, dev),
                    min_sep_x=80.0, min_sep_y=100.0, max_pull=220.0,
                )
            else:
                orient, ox, oy = "R0", _snap_grid(target_x, 20.0), _snap_grid(target_y, 20.0)
            for pn, net in dev.pins.items():
                if pn in offsets:
                    ddx, ddy = apply_d4(offsets[pn][0], offsets[pn][1], orient)
                    pt = (float(int(round(ox + ddx))), float(int(round(oy + ddy))))
                    if pt in all_pin_coords and net not in all_pin_coords[pt]:
                        ox, oy = _snap_grid(target_x, 20.0), _snap_grid(target_y, 20.0)
                        break
            placed_origins.append((ox, oy))
            t_offs = [apply_d4(dx, dy, orient) for dx, dy in offsets.values()] if offsets else []
            rx = max(10.0, max((abs(tx) for tx, _ in t_offs), default=20.0) - 5.0)
            ry = max(10.0, max((abs(ty) for _, ty in t_offs), default=20.0) - 10.0)
            placed_boxes.append(XschemObstacleBox(ox - rx, oy - ry, ox + rx, oy + ry, ref))
            rot, mir = _XSCHEM_D4_ROT_MIR.get(orient, (0, 0))
            lines.append(f"C {{{sym}}} {int(round(ox))} {int(round(oy))} {rot} {mir} {{{' '.join(attrs)}}}")

            for pin_name, net in dev.pins.items():
                if pin_name not in offsets:
                    continue
                dx, dy = apply_d4(offsets[pin_name][0], offsets[pin_name][1], orient)
                px, py = int(round(ox + dx)), int(round(oy + dy))
                all_pin_coords.setdefault((float(px), float(py)), set()).add(net)
                pin_coords_by_net.setdefault(net, []).append((ref, px, py, pin_name))
                if net not in all_rails:
                    net_pins_f.setdefault(net, []).append((float(px), float(py)))

        routed_wires, pin_placements = plan_xschem_ports_and_wires(
            mod, placed_boxes=placed_boxes, pin_coords=pin_coords_by_net, geometry_plan=geometry_plan,
        )
        pin_placements = finalize_xschem_port_taps_and_stubs(
            port_names=port_names, pin_coords_by_net=pin_coords_by_net, all_pin_coords=all_pin_coords,
            routed_wires=routed_wires, pin_placements=pin_placements, placed_boxes=placed_boxes, step=20,
        )
        for x1, y1, x2, y2, net in routed_wires:
            lines.append(f"N {x1} {y1} {x2} {y2} {{lab={net}}}")
        for pp in pin_placements:
            if pp.leader_wire is not None:
                lines.append(f"N {pp.leader_wire[0]} {pp.leader_wire[1]} {pp.leader_wire[2]} {pp.leader_wire[3]} {{lab={pp.lab}}}")
            sym_out, rot_out, mir_out = pp.sym_path, pp.rot, pp.mir
            if collected_stubs is not None and pp.sym_path == "devices/lab_pin.sym":
                lab_low = pp.lab.lower()
                if lab_low in {"vdd", "vss", "gnd"}:
                    rkind = "vdd" if lab_low == "vdd" else "gnd"
                    sym_out, rot_out, mir_out = f"cktir_{rkind}.sym", 0, 0
                    collected_stubs.setdefault(sym_out, render_xschem_rail_sym(rkind))
            lines.append(f"C {{{sym_out}}} {pp.x} {pp.y} {rot_out} {mir_out} {{name={pp.name} lab={pp.lab}}}")
        if mod.params and code_blocks is None:
            p_str = " ".join(f"{pk}={pv}" for pk, pv in sorted(mod.params.items()))
            px_env = int(_snap_grid(min((min(b.x_min, b.x_max) for b in placed_boxes), default=0.0), 20.0))
            py_env = int(_snap_grid(max((max(b.y_min, b.y_max) for b in placed_boxes), default=0.0) + 120.0, 20.0))
            lines.append(f'C {{devices/code.sym}} {px_env} {py_env} 0 0 {{name=CKTIR_MOD_PARAMS value=".param {p_str}"}}')
        if code_blocks:
            lines.extend(code_blocks)
        return "\n".join(lines) + "\n"

    def materialize(
        self, design: Design, out_dir: Path, *, geometry_plan: Mapping[str, ModuleGeometryPlan] | None = None,
        geometry_source: Path | None = None, pdk: str | None = None, fold_arrays: bool | None = None,
        inline_single_device_wrappers: bool = True, pure_fidelity: bool = False,
    ) -> list[Path]:
        if not design.ok:
            raise ValueError("Cannot materialize Xschem files for invalid design.")
        if geometry_source is not None and geometry_plan is None:
            geometry_plan = load_icproj_geometry_plans(geometry_source, design=design)
        inline_renames: dict[str, dict[str, str]] = {}
        if inline_single_device_wrappers:
            from .xschem_inline import inline_single_device_wrappers as _inline_design_wrappers
            from .xschem_inline import remap_inlined_geometry_plans
            design, inline_renames = _inline_design_wrappers(design)
        if inline_renames:
            geometry_plan = remap_inlined_geometry_plans(geometry_plan, inline_renames)  # type: ignore[assignment]
        out_dir.mkdir(parents=True, exist_ok=True)
        eff_pdk = pdk or infer_pdk(design)
        written: list[Path] = []
        sp_path = out_dir / f"{design.root.name}.spice"
        sp_path.write_text(self.emit_netlist(design), encoding="utf-8")
        written.append(sp_path)

        any_folded = bool(fold_arrays) if fold_arrays is not None else any(
            _has_folded_plan_anchors(m, geometry_plan.get(m.name) if geometry_plan else None)
            for m in design.modules.values()
        )
        if pure_fidelity and not geometry_plan:
            raise ValueError("pure_fidelity=True requires an upstream geometry_plan or geometry_source.")
        sub_upstreams = extract_subcircuit_symbol_geometry(geometry_plan)
        sym_scale = 3.0 if pure_fidelity else resolve_xschem_plan_scale(geometry_plan)
        sub_pin_offsets: dict[str, dict[str, tuple[float, float]]] = {}
        for mod in design.modules.values():
            if mod.name != design.root.name:
                sym_text, offs = render_xschem_sym(mod, fold_buses=any_folded, upstream_geom=sub_upstreams.get(mod.name), scale=sym_scale)
                sym_path = out_dir / f"{mod.name}.sym"
                sym_path.write_text(sym_text, encoding="utf-8")
                written.append(sym_path)
                sub_pin_offsets[mod.name] = offs

        collected_stubs: dict[str, str] = {}
        root_code = render_code_blocks(design, pdk=eff_pdk)
        from .xschem_fidelity import render_xschem_fidelity_sch
        for mod in design.modules.values():
            sch_path, mod_gp = out_dir / f"{mod.name}.sch", (geometry_plan.get(mod.name) if geometry_plan else None)
            if pure_fidelity and mod_gp is not None:
                sch_text, _ = render_xschem_fidelity_sch(
                    mod, mod_gp, pdk=eff_pdk, sub_pin_offsets=sub_pin_offsets,
                    code_blocks=root_code if mod.name == design.root.name else None, collected_stubs=collected_stubs,
                )
            else:
                sch_text = self.render_xschem_sch(
                    mod, geometry_plan=mod_gp, sub_pin_offsets=sub_pin_offsets, pdk=eff_pdk,
                    code_blocks=root_code if mod.name == design.root.name else None,
                    collected_stubs=collected_stubs, fold_arrays=fold_arrays, sub_modules=design.modules,
                )
            sch_path.write_text(sch_text, encoding="utf-8")
            written.append(sch_path)

        for stub_name, stub_text in sorted(collected_stubs.items()):
            stub_path = out_dir / stub_name
            stub_path.write_text(stub_text, encoding="utf-8")
            written.append(stub_path)

        written.append(write_xschemrc(out_dir, pdk=eff_pdk))
        return written


def verify_eda_roundtrip_svs(design: Design, backend_name: str, work_dir: Path) -> dict[str, object]:
    """Materialize a design to an EDA backend, read back its netlist, and prove SVS equivalence."""
    from cktir.backend import get_backend
    from cktir.import_spice import import_spice_file
    from cktir.parser import load_design

    backend = get_backend(backend_name)
    out_dir = work_dir / f"mat_{backend_name}"
    written = backend.materialize(design, out_dir)

    if backend_name in ("ltspice", "xschem"):
        ext = ".cir" if backend_name == "ltspice" else ".spice"
        sp_file = next(p for p in written if p.suffix == ext)
        reimp_dir = work_dir / f"reimp_{backend_name}"
        reimp_files = import_spice_file(sp_file, reimp_dir)
        target = next((f for f in reimp_files if f.stem.startswith(design.root.name.lower())), reimp_files[0])
        reimported = load_design(target)
        svs_res = check_svs(_norm_design_for_xschem_svs(design), reimported, allow_port_rename=True)
        return {
            "ok": svs_res.equivalent, "backend": backend_name, "verification_method": "companion_netlist",
            "files": [str(p) for p in written], "svs": svs_res.to_dict(),
        }

    if backend_name == "kicad":
        import re

        net_file = next(p for p in written if p.suffix == ".net")
        net_text = net_file.read_text(encoding="utf-8")
        net_map: dict[str, set[tuple[str, str]]] = {}
        for m in re.finditer(r'\(net \(code "\d+"\) \(name "([^"]+)"\) ([^\n]+)\)', net_text):
            nname, body = m.group(1), m.group(2)
            nodes = set(re.findall(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)\)', body))
            net_map[nname] = nodes
        expected: dict[str, set[tuple[str, str]]] = {}
        for dev in design.root.devices.values():
            for pin, net in dev.pins.items():
                expected.setdefault(net, set()).add((dev.ref, pin))
        return {"ok": net_map == expected, "backend": backend_name, "files": [str(p) for p in written], "net_count": len(net_map)}

    raise ValueError(f"Roundtrip SVS verification not implemented for backend '{backend_name}'.")


__all__ = [
    "D4_ORIENTS", "XschemBackend", "_build_neighbor_target_anchors", "_extract_xschem_sch_design",
    "_place_with_d4_anchors", "apply_d4", "fold_module_for_xschem", "solve_d4_zero_jog_origin", "verify_eda_roundtrip_svs", "verify_xschem_extraction",
]
