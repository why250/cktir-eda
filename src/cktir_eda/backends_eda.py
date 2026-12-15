"""KiCad (.kicad_sch) and LTspice (.asc) backend plugins for CktIR."""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from pathlib import Path

from cktir import backend as _b
from cktir.backends_eda import _compute_grid_positions
from cktir.model import Design, Module
from cktir.motifs import classify_rails

from ._eda_routing import ModuleGeometryPlan, reanchor_geometry_plan, route_nets_orthogonal
from ._frontend_io import get_device_extension
from .backend_xschem import _build_neighbor_target_anchors, _place_with_d4_anchors
from .xschem_pdk import _resolve_param


def _deterministic_uuid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"cktir:{seed}"))

def _format_mos_val(dev: object, mod_params: Mapping[str, str], *, style: str) -> str:
    params = getattr(dev, "params", {})
    w = _resolve_param(params.get("w", "1u" if style == "ltspice" else "?"), mod_params)
    l_val = _resolve_param(params.get("l", "180n" if style == "ltspice" else "?"), mod_params)
    base = f"W={w} L={l_val}" if style == "ltspice" else f"{w}/{l_val}"
    extras = [
        f"{k}={_resolve_param(params[k], mod_params)}"
        for k in ("m", "nf", "md")
        if k in params and str(params[k]).strip()
    ]
    return " ".join([base, *extras])


def _format_dev_val(dev: object, mod_params: Mapping[str, str], *, style: str) -> str:
    kind = getattr(dev, "kind", "")
    params = getattr(dev, "params", {})
    if kind in ("nmos", "pmos"):
        return _format_mos_val(dev, mod_params, style=style)
    if kind == "bsrc":
        for bkey in ("V", "v", "I", "i"):
            if bkey in params and str(params[bkey]).strip():
                expr = _resolve_param(params[bkey], mod_params).strip().strip('"')
                return f"{bkey.upper()}={expr}"
        val = getattr(dev, "value", None)
        return _resolve_param(val, mod_params) if val else "V=0"
    if kind == "mutual":
        k_val = _resolve_param(getattr(dev, "value", None) or params.get("k", "0"), mod_params)
        return f"{k_val} l1={params.get('l1', '')} l2={params.get('l2', '')}".strip()
    kv = [
        f"{k}={_resolve_param(v, mod_params)}"
        for k, v in params.items()
        if k != "role" and not k.startswith("ext.") and str(v).strip()
    ]
    val = getattr(dev, "value", None)
    if val:
        base = _resolve_param(val, mod_params)
        return " ".join([base, *kv]) if (kv and kind in ("res", "cap", "ind", "diode", "vswitch")) else base
    if kv:
        return " ".join(kv)
    return str(getattr(dev, "variant", ""))


def _mutual_directive(dev: object, mod_params: Mapping[str, str]) -> str:
    ref = str(getattr(dev, "ref", "K1"))
    kref = ref if ref.upper().startswith("K") else f"K{ref}"
    params = getattr(dev, "params", {})
    k_val = _resolve_param(getattr(dev, "value", None) or params.get("k", "0"), mod_params)
    return f"{kref} {params.get('l1', '')} {params.get('l2', '')} {k_val}".strip()


def _esc_sexpr(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


class KiCadBackend:
    """Reference open-source KiCad S-expression netlist (.net) and schematic (.kicad_sch) backend."""

    name = "kicad"

    _LIB_MAP: dict[str, str] = {
        "res": "Device:R", "cap": "Device:C", "ind": "Device:L", "diode": "Device:D", "nmos": "Device:Q_NMOS_DGS",
        "pmos": "Device:Q_PMOS_DGS", "npn": "Device:Q_NPN_CBE", "pnp": "Device:Q_PNP_CBE",
        "vsrc": "Simulation_SPICE:VDC", "isrc": "Simulation_SPICE:IDC",
        "vswitch": "Simulation_SPICE:VSWITCH", "bsrc": "Simulation_SPICE:BV",
        "mutual": "Simulation_SPICE:K",
    }

    def emit_netlist(self, design: Design) -> str:
        if not design.ok:
            raise ValueError("Cannot emit KiCad netlist for invalid design.")
        mod = design.root
        port_spec = ",".join(f"{k}:{p.direction}" for k, p in mod.ports.items())
        lines = [
            '(export (version "E")',
            f'  (design (source "{mod.name}.ckt.json") (tool "CktIR")'
            + (f' (sheet (number "1") (name "/") (title_block (comment (number "1") (value "cktir_ports={port_spec}"))))' if port_spec else "")
            + ")",
            "  (components",
        ]
        for dev in mod.devices.values():
            k_ext = get_device_extension(mod, dev, "kicad")
            val = _esc_sexpr(_format_dev_val(dev, mod.params, style="kicad"))
            lib_id = str(k_ext.get("lib_id") or self._LIB_MAP.get(dev.kind, f"Device:{dev.kind}"))
            lib, part = lib_id.split(":", 1) if ":" in lib_id else ("Device", lib_id)
            fp = str(k_ext.get("footprint") or "")
            fp_part = f' (footprint "{fp}")' if fp else ""
            lines.append(f'    (comp (ref "{dev.ref}") (value "{val}"){fp_part} (libsource (lib "{lib}") (part "{part}")))')
        nets: dict[str, list[tuple[str, str]]] = {}
        for dev in mod.devices.values():
            for pin, net in dev.pins.items():
                nets.setdefault(net, []).append((dev.ref, pin))
        lines.extend(["  )", "  (nets"])
        for idx, (net_name, nodes) in enumerate(sorted(nets.items()), start=1):
            node_str = " ".join(f'(node (ref "{r}") (pin "{p}"))' for r, p in nodes)
            lines.append(f'    (net (code "{idx}") (name "{net_name}") {node_str})')
        lines.extend(["  )", ")"])
        return "\n".join(lines) + "\n"

    _PIN_OFFSETS_MM: dict[str, dict[str, tuple[float, float]]] = {
        "Device:Q_NMOS_DGS": {"D": (2.54, -5.08), "G": (-5.08, 0.0), "S": (2.54, 5.08), "B": (2.54, 0.0)},
        "Device:Q_PMOS_DGS": {"S": (2.54, -5.08), "G": (-5.08, 0.0), "D": (2.54, 5.08), "B": (2.54, 0.0)},
        "Device:Q_NPN_CBE": {"C": (2.54, -5.08), "B": (-5.08, 0.0), "E": (2.54, 5.08)},
        "Device:Q_PNP_CBE": {"E": (2.54, -5.08), "B": (-5.08, 0.0), "C": (2.54, 5.08)},
        "Device:R": {"P": (0.0, -3.81), "N": (0.0, 3.81)}, "Device:C": {"P": (0.0, -3.81), "N": (0.0, 3.81)},
        "Device:L": {"P": (0.0, -3.81), "N": (0.0, 3.81)}, "Device:D": {"A": (0.0, -3.81), "K": (0.0, 3.81)},
        "Simulation_SPICE:VDC": {"P": (0.0, -5.08), "N": (0.0, 5.08)}, "Simulation_SPICE:IDC": {"P": (0.0, -5.08), "N": (0.0, 5.08)},
        "Simulation_SPICE:VSWITCH": {"P": (2.54, -5.08), "N": (2.54, 5.08), "CP": (-5.08, -2.54), "CN": (-5.08, 2.54)},
        "Simulation_SPICE:BV": {"P": (0.0, -5.08), "N": (0.0, 5.08)},
    }

    def render_kicad_sch(self, mod: Module, *, geometry_plan: ModuleGeometryPlan | None = None) -> str:
        pos = _compute_grid_positions(mod)
        power, ground = classify_rails(mod)
        all_rails = power | ground
        port_dir_shape = {"in": "input", "out": "output", "inout": "bidirectional"}
        lines = ["(kicad_sch", "  (version 20231120)", '  (generator "cktir")', f'  (uuid "{_deterministic_uuid(mod.name)}")', '  (paper "A4")']
        net_pins: dict[str, list[tuple[float, float]]] = {}
        all_pin_coords: dict[tuple[float, float], set[str]] = {}
        label_lines: list[str] = []
        sym_lines: list[str] = []
        sheet_lines: list[str] = []

        def _klabel(net: str, x: float, y: float, seed: str) -> None:
            if net in mod.ports:
                shape = port_dir_shape.get(mod.ports[net].direction, "bidirectional")
                label_lines.append(f'  (global_label "{net}" (shape {shape}) (at {x:.2f} {y:.2f} 0) (uuid "{_deterministic_uuid(seed)}"))')
            else:
                label_lines.append(f'  (label "{net}" (at {x:.2f} {y:.2f} 0) (uuid "{_deterministic_uuid(seed)}"))')

        inst_x_mm, inst_y_mm, x_dev_offset = 38.1, 40.64, 63.5 if mod.instances else 0.0
        for inst in mod.instances.values():
            ports_list = list(inst.pin_bindings.items())
            sheet_w, sheet_h = 30.48, round(max(20.32, 10.16 + len(ports_list) * 5.08), 2)
            sheet_lines.extend([
                f'  (sheet (at {inst_x_mm:.2f} {inst_y_mm:.2f}) (size {sheet_w:.2f} {sheet_h:.2f})',
                '    (stroke (width 0.1524) (type solid))', '    (fill (color 0 0 0 0.0000))',
                f'    (uuid "{_deterministic_uuid(f"{mod.name}:sheet:{inst.name}")}")',
                f'    (property "Sheetname" "{inst.name}" (at {inst_x_mm:.2f} {inst_y_mm - 1.27:.2f} 0))',
                f'    (property "Sheetfile" "{inst.module_name}.kicad_sch" (at {inst_x_mm:.2f} {inst_y_mm + sheet_h + 2.54:.2f} 0))',
            ])
            for p_idx, (port_name, net) in enumerate(ports_list):
                is_out = port_name.upper().startswith(("OUT", "VO", "Y"))
                px, py = round(inst_x_mm + (sheet_w if is_out else 0.0), 2), round(inst_y_mm + 5.08 + p_idx * 5.08, 2)
                sheet_lines.append(
                    f'    (pin "{port_name}" {"output" if is_out else "input"} (at {px:.2f} {py:.2f} {0 if is_out else 180}) '
                    f'(uuid "{_deterministic_uuid(f"{mod.name}:sheet:{inst.name}:pin:{port_name}")}"))'
                )
                all_pin_coords.setdefault((px, py), set()).add(net)
                if net in all_rails:
                    _klabel(net, px, py, f"{mod.name}:{inst.name}:{port_name}")
                else:
                    net_pins.setdefault(net, []).append((px, py))
            sheet_lines.append("  )")
            inst_y_mm = round(inst_y_mm + sheet_h + 15.24, 2)

        placed_origins_mm: list[tuple[float, float]] = []
        placed_pins_mm: dict[str, tuple[float, float]] = {}
        upstream = reanchor_geometry_plan(geometry_plan, mod.devices, 2.54, lambda _r, _d: ("R0",), scale=0.127, min_sep_x=20.32, min_sep_y=15.24) if geometry_plan is not None else {}
        text_lines: list[str] = []
        for ref, dev in mod.devices.items():
            if dev.kind == "mutual":
                ty = round(20.32 + len(text_lines) * 5.08, 2)
                text_lines.append(f'  (text "{_esc_sexpr(_mutual_directive(dev, mod.params))}" (at 25.40 {ty:.2f} 0) (uuid "{_deterministic_uuid(f"{mod.name}:{ref}")}"))')
                continue
            col, row = pos[ref]
            k_ext = get_device_extension(mod, dev, "kicad")
            default_lib_id = self._LIB_MAP.get(dev.kind, "Device:R")
            lib_id = str(k_ext.get("lib_id") or default_lib_id)
            offsets = self._PIN_OFFSETS_MM.get(lib_id) or self._PIN_OFFSETS_MM.get(default_lib_id, {"P": (0.0, -3.81), "N": (0.0, 3.81)})
            if ref in upstream:
                _orient, ox_mm, oy_mm = upstream[ref]
            else:
                anchors = _build_neighbor_target_anchors(dev, placed_pins_mm, net_pins, ignore_nets=all_rails)
                _orient, ox_mm, oy_mm, _err = _place_with_d4_anchors(
                    offsets, anchors, round(50.8 + x_dev_offset + col * 38.1, 2), round(40.64 + row * 30.48, 2),
                    placed_origins_mm, grid_step=2.54, allowed_orients=("R0",), min_sep_x=20.32, min_sep_y=15.24, max_pull=38.1,
                )
            x_mm, y_mm = round(ox_mm, 2), round(oy_mm, 2)
            placed_origins_mm.append((x_mm, y_mm))
            val = _esc_sexpr(_format_dev_val(dev, mod.params, style="kicad"))
            fp = str(k_ext.get("footprint") or "")
            sym_lines.extend([
                f'  (symbol (lib_id "{lib_id}") (at {x_mm:.2f} {y_mm:.2f} 0) (unit 1)',
                f'    (uuid "{_deterministic_uuid(f"{mod.name}:{ref}")}")',
                f'    (property "Reference" "{ref}" (at {x_mm + 5.08:.2f} {y_mm - 2.54:.2f} 0))',
                f'    (property "Value" "{val}" (at {x_mm + 5.08:.2f} {y_mm + 2.54:.2f} 0))',
            ])
            if fp:
                sym_lines.append(f'    (property "Footprint" "{fp}" (at {x_mm + 5.08:.2f} {y_mm + 5.08:.2f} 0))')
            sym_lines.append("  )")
            for pin_name, net in dev.pins.items():
                if pin_name not in offsets:
                    continue
                px, py = round(x_mm + offsets[pin_name][0], 2), round(y_mm + offsets[pin_name][1], 2)
                all_pin_coords.setdefault((px, py), set()).add(net)
                if net in all_rails:
                    _klabel(net, px, py, f"{mod.name}:{ref}:{pin_name}")
                else:
                    net_pins.setdefault(net, []).append((px, py))

        for net, pts in sorted(net_pins.items()):
            if pts:
                _klabel(net, pts[0][0], pts[0][1], f"{mod.name}:lbl:{net}")
        plan = route_nets_orthogonal(net_pins, grid_step=2.54, all_pin_coords=all_pin_coords, avoid_collisions=True)
        wire_lines = [
            f'  (wire (pts (xy {w.x1:.2f} {w.y1:.2f}) (xy {w.x2:.2f} {w.y2:.2f})) (stroke (width 0) (type default)) (uuid "{_deterministic_uuid(f"{mod.name}:w:{w.net}:{idx}")}"))'
            for idx, w in enumerate(plan.wires)
        ]
        junc_lines = [
            f'  (junction (at {jx:.2f} {jy:.2f}) (diameter 0) (color 0 0 0 0) (uuid "{_deterministic_uuid(f"{mod.name}:j:{net}:{idx}")}"))'
            for idx, (jx, jy, net) in enumerate(plan.junctions)
        ]
        for idx, (sx, sy, net) in enumerate(plan.stub_pins):
            if len(net_pins.get(net, [])) > 1:
                _klabel(net, sx, sy, f"{mod.name}:stub:{net}:{idx}")
        lines.extend([*wire_lines, *junc_lines, *label_lines, *sheet_lines, *sym_lines, *text_lines, ")"])
        return "\n".join(lines) + "\n"

    def materialize(self, design: Design, out_dir: Path, *, geometry_plan: Mapping[str, ModuleGeometryPlan] | None = None) -> list[Path]:
        if not design.ok:
            raise ValueError("Cannot materialize KiCad files for invalid design.")
        out_dir.mkdir(parents=True, exist_ok=True)
        net_path = out_dir / f"{design.root.name}.net"
        net_path.write_text(self.emit_netlist(design), encoding="utf-8")
        written = [net_path]
        for mod in design.modules.values():
            sch_path = out_dir / f"{mod.name}.kicad_sch"
            sch_path.write_text(self.render_kicad_sch(mod, geometry_plan=geometry_plan.get(mod.name) if geometry_plan else None), encoding="utf-8")
            written.append(sch_path)
        return written


class LTspiceBackend:
    """Reference LTspice .cir netlist and native .asc schematic materializer."""

    name = "ltspice"

    _SYM_MAP: dict[str, str] = {"res": "res", "cap": "cap", "ind": "ind", "diode": "diode", "nmos": "nmos4", "pmos": "pmos4", "npn": "npn", "pnp": "pnp", "vsrc": "voltage", "isrc": "current", "vswitch": "sw", "bsrc": "bv"}

    def emit_netlist(self, design: Design) -> str:
        return _b.SpiceBackend().emit_netlist(design)

    # Calibrated LTspice standard library pin offsets on native 16px grid (R0 orientation)
    _PIN_OFFSETS: dict[str, dict[str, tuple[int, int]]] = {
        "nmos4": {"D": (48, 0), "G": (0, 80), "S": (48, 96), "B": (48, 48)}, "pmos4": {"S": (48, 0), "G": (0, 16), "D": (48, 96), "B": (48, 48)},
        "res": {"P": (16, 16), "N": (16, 96)}, "cap": {"P": (16, 0), "N": (16, 64)}, "ind": {"P": (16, 16), "N": (16, 96)},
        "diode": {"A": (16, 0), "K": (16, 64)}, "npn": {"C": (64, 0), "B": (0, 48), "E": (64, 96)}, "pnp": {"E": (64, 0), "B": (0, 48), "C": (64, 96)},
        "voltage": {"P": (0, 16), "N": (0, 96)}, "current": {"P": (0, 16), "N": (0, 96)},
        "sw": {"P": (16, 0), "N": (16, 96), "CP": (-32, 32), "CN": (-32, 64)},
        "bv": {"P": (0, 16), "N": (0, 96)},
    }

    def render_ltspice_asc(self, mod: Module, *, geometry_plan: ModuleGeometryPlan | None = None) -> str:
        pos = _compute_grid_positions(mod)
        power, ground = classify_rails(mod)
        iopin_dir = {"in": "In", "out": "Out", "inout": "BiDir"}
        lines = ["Version 4", "SHEET 1 1600 1000"]
        net_pins: dict[str, list[tuple[int, int]]] = {}
        all_pin_coords_lt: dict[tuple[float, float], set[str]] = {}
        flag_lines: list[str] = []
        sym_lines: list[str] = []

        def _emit_flag(px: int, py: int, net: str) -> None:
            if net in mod.ports:
                flag_lines.append(f"FLAG {px} {py} {net}")
                flag_lines.append(f"IOPIN {px} {py} {iopin_dir.get(mod.ports[net].direction, 'BiDir')}")
            elif net in ground:
                flag_lines.append(f"FLAG {px} {py} 0")
            else:
                flag_lines.append(f"FLAG {px} {py} {net}")

        def _record_lt_pin(px: int, py: int, net: str) -> None:
            all_pin_coords_lt.setdefault((float(px), float(py)), set()).add(net)
            if net in ground or net in power:
                _emit_flag(px, py, net)
            else:
                net_pins.setdefault(net, []).append((px, py))

        inst_x, inst_y, x_dev_offset = 128, 128, 320 if mod.instances else 0
        for inst in mod.instances.values():
            sym_lines.extend([f"SYMBOL {inst.module_name} {inst_x} {inst_y} R0", f"SYMATTR InstName {inst.name}"])
            for p_idx, (port_name, net) in enumerate(sorted(inst.pin_bindings.items())):
                _record_lt_pin(inst_x + (160 if port_name.upper().startswith(("OUT", "VO", "Y")) else 0), inst_y + 16 + p_idx * 32, net)
            inst_y += max(160, 48 + len(inst.pin_bindings) * 32)

        all_rails_lt = power | ground
        placed_origins_lt: list[tuple[float, float]] = []
        net_pins_f: dict[str, list[tuple[float, float]]] = {k: [(float(px), float(py)) for px, py in v] for k, v in net_pins.items()}
        upstream = reanchor_geometry_plan(geometry_plan, mod.devices, 16.0, lambda _r, _d: ("R0",), scale=0.8, min_sep_x=112.0, min_sep_y=112.0) if geometry_plan is not None else {}
        text_lines: list[str] = []
        for ref, dev in mod.devices.items():
            if dev.kind == "mutual":
                ty = 32 + len(text_lines) * 32
                text_lines.append(f"TEXT 32 {ty} Left 2 !{_mutual_directive(dev, mod.params)}")
                continue
            col, row = pos[ref]
            lt_ext = get_device_extension(mod, dev, "ltspice")
            default_sym = self._SYM_MAP.get(dev.kind, "res")
            sym = str(lt_ext.get("symbol") or default_sym)
            offsets = self._PIN_OFFSETS.get(sym) or self._PIN_OFFSETS.get(default_sym, {"P": (16, 0), "N": (16, 64)})
            offsets_f = {k: (float(vx), float(vy)) for k, (vx, vy) in offsets.items()}
            if ref in upstream:
                _orient, ox_lt, oy_lt = upstream[ref]
            else:
                anchors = _build_neighbor_target_anchors(dev, {}, net_pins_f, ignore_nets=all_rails_lt)
                _orient, ox_lt, oy_lt, _err = _place_with_d4_anchors(
                    offsets_f, anchors, float(160 + x_dev_offset + col * 224), float(112 + row * 192),
                    placed_origins_lt, grid_step=16.0, allowed_orients=("R0",), min_sep_x=112.0, min_sep_y=112.0, max_pull=224.0,
                )
            x, y = int(round(ox_lt)), int(round(oy_lt))
            placed_origins_lt.append((float(x), float(y)))
            spice_model = str(lt_ext.get("spice_model") or "")
            val = _format_dev_val(dev, mod.params, style="ltspice")
            sym_lines.extend([f"SYMBOL {sym} {x} {y} R0", f"SYMATTR InstName {ref}", f"SYMATTR Value {val}"])
            if spice_model:
                sym_lines.append(f"SYMATTR Value2 {spice_model}")
            for pin_name, net in dev.pins.items():
                if pin_name in offsets:
                    px, py = x + offsets[pin_name][0], y + offsets[pin_name][1]
                    _record_lt_pin(px, py, net)
                    if net not in all_rails_lt:
                        net_pins_f.setdefault(net, []).append((float(px), float(py)))

        for net, pts in sorted(net_pins.items()):
            if pts:
                _emit_flag(pts[0][0], pts[0][1], net)
        plan = route_nets_orthogonal(net_pins_f, grid_step=16.0, all_pin_coords=all_pin_coords_lt, avoid_collisions=True)
        wire_lines = [f"WIRE {int(round(w.x1))} {int(round(w.y1))} {int(round(w.x2))} {int(round(w.y2))}" for w in plan.wires]
        for sx, sy, net in plan.stub_pins:
            if len(net_pins.get(net, [])) > 1:
                _emit_flag(int(round(sx)), int(round(sy)), net)
        lines.extend([*wire_lines, *flag_lines, *sym_lines, *text_lines])
        return "\n".join(lines) + "\n"

    def materialize(self, design: Design, out_dir: Path, *, geometry_plan: Mapping[str, ModuleGeometryPlan] | None = None) -> list[Path]:
        if not design.ok:
            raise ValueError("Cannot materialize LTspice files for invalid design.")
        out_dir.mkdir(parents=True, exist_ok=True)
        cir_path = out_dir / f"{design.root.name}.cir"
        cir_path.write_text(self.emit_netlist(design), encoding="utf-8")
        written = [cir_path]
        for mod in design.modules.values():
            asc_path = out_dir / f"{mod.name}.asc"
            asc_path.write_text(self.render_ltspice_asc(mod, geometry_plan=geometry_plan.get(mod.name) if geometry_plan else None), encoding="utf-8")
            written.append(asc_path)
        return written


__all__ = ["KiCadBackend", "LTspiceBackend"]
