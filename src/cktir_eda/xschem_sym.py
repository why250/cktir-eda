"""Submodule Xschem (.sym) symbol generator and sibling pin-offset parser.

Implements the canonical 5-bucket semantic pin taxonomy (positive supply top,
negative supply & ground bottom, inputs left-upper, controls left-lower with
visual separation, outputs right), adaptive symbol sizing, and standard vector
shapes (inverter, buffer, op-amp/comparator) with strict ``grid_step`` pin
snapping for Xschem compatibility.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from cktir.model import Module, Port
from cktir.motifs import classify_rails

from .xschem_sym_upstream import (
    UpstreamSubcircuitGeometry,
    render_xschem_sym_from_upstream,
)

_PIN_BOX_RE = re.compile(
    r"^B\s+5\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+\{(.*)\}\s*$"
)
_KV_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=("[^"]*"|[^\s]+)')
_BUS_IDX_RE = re.compile(r"(?:\[[0-9:]+\]|<[0-9:]+>)$")

_POS_SUPPLY_RE = re.compile(r"^(?:A|D|I|O|IO|CORE|ANA|DIG|HV|LV|RF|PLL)?V(?:DD|CC|PWR|POS|PLUS|PB)(?:[A-Z0-9_]*)$")
_NEG_GROUND_RE = re.compile(
    r"^(?:(?:A|D|I|O|IO|CORE|ANA|DIG|HV|LV|RF|PLL)?(?:V(?:SS|EE|NEG|MINUS|NB|BB)|GND|SUB|BULK)(?:[A-Z0-9_]*)|0)$"
)
_SIGNAL_RAIL_SUFFIX_RE = re.compile(r"_(?:O|OUT|I|IN|EN|SW|SEL|CTRL|Z|B|N|P|CLK|RST|DRV)$")
_PRIMARY_CLK_RE = re.compile(r"^(?:CLK|CK|CLOCK)(?:_?(?:IN|I|P|N|B|BAR|MAIN|REF|SYS|EXT))?$")
_COMPLEMENT_CLK_RE = re.compile(r"^(?:CLK|CK)(?:B|N|BAR|_B|_N|_BAR)$")
_INPUT_PREFIX_RE = re.compile(
    r"^(?:IN|VIN|VIP|IIN|CLK|CK|REF|VREF|VCM|VBIAS|IBIAS|BIAS|FB|VFB|SENSE|D_IN|DIN|DATA_IN|A|B|D|X)(?:$|[_0-9])"
)
_OUTPUT_RE = re.compile(
    r"^(?:OUT|VOUT|IOUT|DOUT|Q|QB|QP|QN|Y|YB|Z|ZB|VO|VOP|VON|OP|ON|EOC|RDY|READY|DONE|VALID|FLAG|ERR|DET|TOP|VTOP|BOT|VBOT|COMP_OUT)(?:$|[_0-9PNB])"
    r"|_(?:OUT|O|Q|QB|QP|QN|Y|YB|Z|ZB|RESULT|DO|DOUT|VALID|DONE|RDY|FLAG|DET)$"
)
_CONTROL_RE = re.compile(
    r"^(?:EN|ENB|ENABLE|RST|RSTB|RSTN|RESET|SEL|MODE|CTRL|TRIM|CAL|CODE|SW|PD|PDB|PWRDN|SHDN|SLEEP|STBY|DLY|DELAY|"
    r"CFG|CONF|GAIN|BAND|RANGE|BANK|STEP|WEIGHT|PHASE|BIAS_EN|START|STOP|LOAD|HOLD|SAMPLE|TRACK|EQ\d*|SA|SB|RB|OFF|"
    r"T\d+|B\d+|F\d+|S\d+|C\d+|W\d+|SW\d+|EN_.*|RST_.*|SEL_.*|CTRL_.*|TRIM_.*|CAL_.*)$"
)

_INV_TOKENS = {"INV", "INVERTER", "NOT"}
_BUF_TOKENS = {"BUF", "BUFFER", "DRV", "DRIVER"}
_OPAMP_TOKENS = {"OPAMP", "OTA", "AMP", "COMP", "COMPARATOR", "SLICER", "DIFFAMP"}
_SYMMETRIC_PAIRS = {("A", "B"), ("P", "N"), ("IN", "OUT"), ("D", "S"), ("PLUS", "MINUS")}


@dataclass(frozen=True)
class XschemPinLayout:
    """Canonical 5-bucket semantic pin layout for an Xschem subcircuit symbol."""

    left_inputs: tuple[str, ...]
    left_controls: tuple[str, ...]
    right_outputs: tuple[str, ...]
    top_power: tuple[str, ...]
    bottom_ground_neg: tuple[str, ...]
    shape: str = "rect"


def _snap(val: float, grid_step: float) -> int:
    return int(round(round(val / grid_step) * grid_step))


def _norm_pin(pname: str) -> str:
    return _BUS_IDX_RE.sub("", pname.strip().upper())


def _module_tokens(module_name: str) -> set[str]:
    parts = re.split(r"[^A-Za-z0-9]+", module_name.upper())
    toks: set[str] = set()
    for p in parts:
        if not p:
            continue
        toks.add(p)
        m = re.match(r"^([A-Z]+)\d+$", p)
        if m:
            toks.add(m.group(1))
    return toks


def _is_positive_supply(pname: str, power_rails: set[str]) -> bool:
    up = _norm_pin(pname)
    if _SIGNAL_RAIL_SUFFIX_RE.search(up):
        return False
    return bool(_POS_SUPPLY_RE.match(up)) or (pname in power_rails and up != "VP")


def _is_negative_or_ground(pname: str, ground_rails: set[str]) -> bool:
    up = _norm_pin(pname)
    if _SIGNAL_RAIL_SUFFIX_RE.search(up):
        return False
    return bool(_NEG_GROUND_RE.match(up)) or (pname in ground_rails and up != "VN")


def _infer_topology_direction(mod: Module, pname: str) -> str:
    """Infer 'in' vs 'out' for an ambiguous inout port from internal MOSFET terminals."""
    if not mod.devices:
        return ""
    sees_gate = False
    sees_drain = False
    for dev in mod.devices.values():
        if dev.kind.lower() not in {"nmos", "pmos", "mos", "nfet", "pfet"}:
            continue
        if dev.pins.get("G") == pname:
            sees_gate = True
        if dev.pins.get("D") == pname:
            sees_drain = True
    if sees_gate and not sees_drain:
        return "in"
    if sees_drain and not sees_gate:
        return "out"
    return ""


def _detect_xschem_shape(
    module_name: str,
    left_inputs: list[str],
    left_controls: list[str],
    right_outputs: list[str],
    top_power: list[str],
    bottom_ground_neg: list[str],
) -> str:
    toks = _module_tokens(module_name)
    if not toks:
        return "rect"
    n_in, n_ctrl, n_out = len(left_inputs), len(left_controls), len(right_outputs)
    n_top, n_bot = len(top_power), len(bottom_ground_neg)
    if n_in == 1 and n_ctrl == 0 and n_out == 1 and n_top <= 1 and n_bot <= 1:
        if toks & _INV_TOKENS:
            return "inverter"
        if toks & _BUF_TOKENS:
            return "buffer"
    if n_in == 2 and n_out in (1, 2) and n_ctrl <= 2 and n_top <= 1 and n_bot <= 1 and (toks & _OPAMP_TOKENS):
        return "opamp"
    return "rect"


def classify_xschem_pins(mod: Module) -> XschemPinLayout:
    """Classify a Module's ports into strictly semantic 5-bucket Xschem symbol sides."""
    power, ground = classify_rails(mod)
    p_rails, g_rails = set(power), set(ground)
    norm_pins = {_norm_pin(pn) for pn in mod.ports}
    has_primary_clk = any(_PRIMARY_CLK_RE.match(up) for up in norm_pins)
    has_explicit_pos = any(_norm_pin(pn) != "VP" and _is_positive_supply(pn, p_rails) for pn in mod.ports)
    has_explicit_neg = any(_norm_pin(pn) != "VN" and _is_negative_or_ground(pn, g_rails) for pn in mod.ports)
    has_quad_iq = {"IP", "IN", "QP", "QN"}.issubset(norm_pins)
    has_vp_vn = "VP" in norm_pins and "VN" in norm_pins
    mod_toks = _module_tokens(mod.name)
    is_quad_source = bool(mod_toks & {"DIV", "DIV2", "VCO", "OSC", "GEN", "PLL"})
    is_quad_sink = has_quad_iq and not is_quad_source and any(
        bool(_OUTPUT_RE.match(_norm_pin(pn))) and _norm_pin(pn) not in {"QP", "QN"} for pn in mod.ports
    )
    is_logic_driver = bool(mod_toks & {"LOGIC", "CTRL", "FSM", "CONTROLLER", "DECODER", "ENCODER"})

    top_p: list[str] = []
    bot_p: list[str] = []
    left_in: list[str] = []
    left_ctrl: list[str] = []
    right_out: list[str] = []

    for pname, port in mod.ports.items():
        up = _norm_pin(pname)
        if up == "VP" and has_explicit_pos:
            pass
        elif _is_positive_supply(pname, p_rails) or (up == "VP" and not has_explicit_pos):
            top_p.append(pname)
            continue
        if up == "VN" and has_explicit_neg:
            pass
        elif _is_negative_or_ground(pname, g_rails) or (up == "VN" and not has_explicit_neg):
            bot_p.append(pname)
            continue

        if port.direction == "out":
            right_out.append(pname)
            continue
        if port.direction == "in":
            (left_ctrl if _CONTROL_RE.match(up) else left_in).append(pname)
            continue

        if is_quad_sink and up in {"IP", "IN", "QP", "QN"}:
            left_in.append(pname)
            continue
        is_derived_clk = (
            has_primary_clk
            and (up.startswith("CLK_") or up.startswith("CK_"))
            and not _PRIMARY_CLK_RE.match(up)
            and not _COMPLEMENT_CLK_RE.match(up)
        )
        is_logic_bit_out = is_logic_driver and bool(re.match(r"^(?:B_[PN]|BIT|SW|CTRL)\d+$", up))
        is_quad_i_out = has_quad_iq and is_quad_source and up in {"IP", "IN"}
        is_diff_v_out = has_vp_vn and has_explicit_pos and has_explicit_neg and up in {"VP", "VN"}
        if bool(_OUTPUT_RE.match(up)) or is_derived_clk or is_logic_bit_out or is_quad_i_out or is_diff_v_out:
            right_out.append(pname)
            continue
        if _CONTROL_RE.match(up):
            left_ctrl.append(pname)
            continue
        if _INPUT_PREFIX_RE.match(up):
            left_in.append(pname)
            continue

        topo_dir = _infer_topology_direction(mod, pname)
        if topo_dir == "out":
            right_out.append(pname)
        else:
            left_in.append(pname)

    if not right_out and left_in:
        if not left_ctrl and len(left_in) == 2:
            pair_u = (left_in[0].strip().upper(), left_in[1].strip().upper())
            if pair_u in _SYMMETRIC_PAIRS or (pair_u[1], pair_u[0]) in _SYMMETRIC_PAIRS:
                right_out.append(left_in.pop())
        elif mod_toks & {"GEN", "BGR", "BANDGAP", "OSC"} and not (mod_toks & {"LOGIC", "SW", "SWITCH"}):
            right_out.extend(left_in)
            left_in.clear()

    shape = _detect_xschem_shape(mod.name, left_in, left_ctrl, right_out, top_p, bot_p)
    return XschemPinLayout(
        left_inputs=tuple(left_in),
        left_controls=tuple(left_ctrl),
        right_outputs=tuple(right_out),
        top_power=tuple(top_p),
        bottom_ground_neg=tuple(bot_p),
        shape=shape,
    )


def _header_lines(mod: Module) -> list[str]:
    k_block = (
        'K {type=subcircuit\nformat="@name @pinlist @symname '
        + " ".join(f"{k}=@{k}" for k in sorted(mod.params))
        + '"\ntemplate="name=x1 '
        + " ".join(f"{k}={v}" for k, v in sorted(mod.params.items()))
        + '"}'
        if mod.params
        else 'K {type=subcircuit\nformat="@name @pinlist @symname"\ntemplate="name=x1"}'
    )
    return [
        "v {xschem version=3.4.5 file_version=1.2}",
        "G {}",
        k_block,
        "V {}",
        "S {}",
        "E {}",
    ]


def _centered_grid_coords(count: int, pitch: int, grid_step: float) -> list[int]:
    if count == 0:
        return []
    start = -((count - 1) * pitch) / 2.0
    return [_snap(start + i * pitch, grid_step) for i in range(count)]


def _render_iconic_sym(
    mod: Module, layout: XschemPinLayout, grid_step: float
) -> tuple[str, dict[str, tuple[float, float]]]:
    step = int(round(grid_step))
    lines = _header_lines(mod)
    pin_offsets: dict[str, tuple[float, float]] = {}

    def _emit_pin(pname: str, px: int, py: int, bx: int, by: int, direction: str, *, show_label: bool = True) -> None:
        cdir = _canonical_sym_pin_dir(mod, pname, direction)
        pin_offsets[pname] = (float(px), float(py))
        lines.append(f"L 4 {bx} {by} {px} {py} {{}}")
        lines.append(f"B 5 {px - 2.5:.1f} {py - 2.5:.1f} {px + 2.5:.1f} {py + 2.5:.1f} {{name={pname} dir={cdir}}}")
        if show_label:
            if bx == px:
                tx, ty = px + 6, by + (8 if by < py else -14)
            elif px < bx:
                tx, ty = bx + 6, py - 6
            else:
                tx, ty = bx - max(18, len(pname) * 7), py - 6
            lines.append(f"T {{{pname}}} {tx} {ty} 0 0 0.18 0.18 {{}}")

    if layout.shape in {"inverter", "buffer"}:
        hw, hh = step * 2, step * 2
        tip_x = hw - (step // 2 if layout.shape == "inverter" else 0)
        lines.extend(
            [
                f"L 4 {-hw} {-hh} {tip_x} 0 {{}}",
                f"L 4 {tip_x} 0 {-hw} {hh} {{}}",
                f"L 4 {-hw} {hh} {-hw} {-hh} {{}}",
                f"T {{@name}} {-hw} {-hh - 16} 0 0 0.2 0.2 {{}}",
                f"T {{@symname}} {-hw} {hh + 6} 0 0 0.2 0.2 {{}}",
            ]
        )
        if layout.shape == "inverter":
            r = max(4, step // 4)
            lines.append(f"A 4 {tip_x + r} 0 {r} 0 360 {{}}")
            out_body_x = tip_x + 2 * r
        else:
            out_body_x = tip_x
        _emit_pin(layout.left_inputs[0], -hw - step, 0, -hw, 0, "in", show_label=False)
        _emit_pin(layout.right_outputs[0], hw + step, 0, out_body_x, 0, "out", show_label=False)
        if layout.top_power:
            _emit_pin(layout.top_power[0], 0, -hh - step, 0, -hh // 2, "inout", show_label=True)
        if layout.bottom_ground_neg:
            _emit_pin(layout.bottom_ground_neg[0], 0, hh + step, 0, hh // 2, "inout", show_label=True)
        return "\n".join(lines) + "\n", pin_offsets

    # Op-amp / OTA / Comparator triangle
    hw, hh = step * 3, step * 3
    lines.extend(
        [
            f"L 4 {-hw} {-hh} {hw} 0 {{}}",
            f"L 4 {hw} 0 {-hw} {hh} {{}}",
            f"L 4 {-hw} {hh} {-hw} {-hh} {{}}",
            f"T {{@name}} {-hw} {-hh - 16} 0 0 0.22 0.22 {{}}",
            f"T {{@symname}} {-hw} {hh + 6} 0 0 0.2 0.2 {{}}",
        ]
    )
    in_a, in_b = layout.left_inputs[0], layout.left_inputs[1]
    if _norm_pin(in_b).endswith(("P", "PLUS")) and not _norm_pin(in_a).endswith(("P", "PLUS")):
        in_a, in_b = in_b, in_a
    _emit_pin(in_a, -hw - step, -step, -hw, -step, "in", show_label=False)
    _emit_pin(in_b, -hw - step, step, -hw, step, "in", show_label=False)
    lines.append(f"T {{+}} {-hw + 8} {-step - 6} 0 0 0.25 0.25 {{}}")
    lines.append(f"T {{-}} {-hw + 8} {step - 6} 0 0 0.25 0.25 {{}}")
    for idx, cp in enumerate(layout.left_controls):
        cy = step * (2 + idx)
        _emit_pin(cp, -hw - step, cy, -hw, cy, "in", show_label=True)
    if len(layout.right_outputs) == 1:
        _emit_pin(layout.right_outputs[0], hw + step, 0, hw, 0, "out", show_label=False)
    else:
        _emit_pin(layout.right_outputs[0], hw + step, -step, hw - step, -step, "out", show_label=True)
        _emit_pin(layout.right_outputs[1], hw + step, step, hw - step, step, "out", show_label=True)
    if layout.top_power:
        _emit_pin(layout.top_power[0], 0, -hh - step, 0, -hh // 2, "inout", show_label=True)
    if layout.bottom_ground_neg:
        _emit_pin(layout.bottom_ground_neg[0], 0, hh + step, 0, hh // 2, "inout", show_label=True)
    return "\n".join(lines) + "\n", pin_offsets


def fold_module_port_buses(mod: Module) -> Module:
    """Collapse expanded scalar ports belonging to PortBus descriptors into single bused pins."""
    port_buses = getattr(mod, "port_buses", ()) or ()
    if not port_buses:
        return mod
    member_to_bus = {m: bus for bus in port_buses for m in bus.members}
    folded_ports: dict[str, Port] = {}
    emitted_buses: set[str] = set()
    for pname, port in mod.ports.items():
        bus = member_to_bus.get(pname)
        if bus is None:
            folded_ports[pname] = port
        elif bus.raw_name not in emitted_buses:
            emitted_buses.add(bus.raw_name)
            folded_ports[bus.raw_name] = replace(port, name=bus.raw_name, direction=bus.direction)
    return replace(mod, ports=folded_ports)


def _canonical_sym_pin_dir(mod: Module, pname: str, fallback: str) -> str:
    """Return canonical Xschem .sym pin dir matching the module's .sch ipin/opin/iopin."""
    if pname in mod.ports and mod.ports[pname].direction in {"in", "out", "inout"}:
        return mod.ports[pname].direction
    return fallback


def xschem_sym_pin_dirs(mod: Module, *, fold_buses: bool = False) -> dict[str, str]:
    """Return exact {pin_name: dir} written onto a subcircuit's Xschem .sym B 5 boxes."""
    if fold_buses:
        mod = fold_module_port_buses(mod)
    layout = classify_xschem_pins(mod)
    dirs: dict[str, str] = {}
    for pname in (*layout.left_inputs, *layout.left_controls):
        dirs[pname] = _canonical_sym_pin_dir(mod, pname, "in")
    for pname in layout.right_outputs:
        dirs[pname] = _canonical_sym_pin_dir(mod, pname, "out")
    for pname in (*layout.top_power, *layout.bottom_ground_neg):
        dirs[pname] = "inout"
    return dirs


def render_xschem_sym(
    mod: Module, *, grid_step: float = 20.0, fold_buses: bool = False,
    upstream_geom: UpstreamSubcircuitGeometry | None = None, scale: float = 3.0,
) -> tuple[str, dict[str, tuple[float, float]]]:
    """Generate a deterministic Xschem .sym file for a subcircuit Module and its exact pin offsets."""
    if upstream_geom is not None:
        return render_xschem_sym_from_upstream(mod, upstream_geom, scale=scale, grid_step=min(grid_step, 10.0), fold_buses=fold_buses)
    if fold_buses:
        mod = fold_module_port_buses(mod)
    layout = classify_xschem_pins(mod)
    if layout.shape in {"inverter", "buffer", "opamp"}:
        return _render_iconic_sym(mod, layout, grid_step)

    step = int(round(grid_step))
    pin_pitch = step * 2
    has_ctrl_gap = bool(layout.left_inputs and layout.left_controls)
    left_slots = len(layout.left_inputs) + len(layout.left_controls) + (1 if has_ctrl_gap else 0)
    side_slots = max(left_slots, len(layout.right_outputs), 1)
    top_bot_count = max(len(layout.top_power), len(layout.bottom_ground_neg), 1)

    max_l_len = max((len(p) for p in (*layout.left_inputs, *layout.left_controls)), default=0)
    max_r_len = max((len(p) for p in layout.right_outputs), default=0)
    label_need_w = (max_l_len + max_r_len) * 8.0 + 48.0
    title_need_w = len(mod.name) * 8.5 + 32.0
    rail_need_w = top_bot_count * pin_pitch + 40.0
    half_w = _snap(max(60.0, label_need_w * 0.5, title_need_w * 0.5, rail_need_w * 0.5), grid_step)
    half_h = _snap(max(60.0, (side_slots + 1) * step + 20.0), grid_step)

    pin_x_left = -half_w - step
    pin_x_right = half_w + step
    pin_y_top = -half_h - step
    pin_y_bot = half_h + step

    pin_offsets: dict[str, tuple[float, float]] = {}
    lines = _header_lines(mod)
    lines.extend(
        [
            f"L 4 {-half_w} {-half_h} {half_w} {-half_h} {{}}",
            f"L 4 {half_w} {-half_h} {half_w} {half_h} {{}}",
            f"L 4 {half_w} {half_h} {-half_w} {half_h} {{}}",
            f"L 4 {-half_w} {half_h} {-half_w} {-half_h} {{}}",
            f"T {{@name}} {-half_w + 8} {-half_h - 18} 0 0 0.22 0.22 {{}}",
            f"T {{@symname}} {-half_w + 10} {-half_h + 28} 0 0 0.24 0.24 {{}}",
        ]
    )

    def _add_pin(pname: str, px: int, py: int, bx: int, by: int, direction: str, *, force_dir: bool = False) -> None:
        cdir = direction if force_dir else _canonical_sym_pin_dir(mod, pname, direction)
        pin_offsets[pname] = (float(px), float(py))
        lines.append(f"L 4 {bx} {by} {px} {py} {{}}")
        lines.append(f"B 5 {px - 2.5:.1f} {py - 2.5:.1f} {px + 2.5:.1f} {py + 2.5:.1f} {{name={pname} dir={cdir}}}")
        if by == py:
            tx = bx + 6 if bx < 0 else bx - max(22, len(pname) * 7 + 6)
            ty = by - 6
        else:
            tx = bx - max(8, len(pname) * 3)
            ty = by + 6 if by < 0 else by - 16
        lines.append(f"T {{{pname}}} {tx} {ty} 0 0 0.2 0.2 {{}}")

    # Left side: inputs (upper) + optional visual divider + controls (lower)
    left_y_all = _centered_grid_coords(left_slots, pin_pitch, grid_step)
    for pname, py in zip(layout.left_inputs, left_y_all[: len(layout.left_inputs)], strict=True):
        _add_pin(pname, pin_x_left, py, -half_w, py, "in")
    if has_ctrl_gap:
        div_y = left_y_all[len(layout.left_inputs)]
        lines.append(f"L 4 {-half_w + 6} {div_y} {0} {div_y} {{dash=2}}")
        ctrl_ys = left_y_all[len(layout.left_inputs) + 1 :]
    else:
        ctrl_ys = left_y_all[len(layout.left_inputs) :]
    for pname, py in zip(layout.left_controls, ctrl_ys, strict=True):
        _add_pin(pname, pin_x_left, py, -half_w, py, "in")

    # Right side: outputs
    for pname, py in zip(layout.right_outputs, _centered_grid_coords(len(layout.right_outputs), pin_pitch, grid_step), strict=True):
        _add_pin(pname, pin_x_right, py, half_w, py, "out")

    # Top: positive supply rails; Bottom: negative supply rails & ground (always inout)
    for pname, px in zip(layout.top_power, _centered_grid_coords(len(layout.top_power), pin_pitch, grid_step), strict=True):
        _add_pin(pname, px, pin_y_top, px, -half_h, "inout", force_dir=True)
    for pname, px in zip(layout.bottom_ground_neg, _centered_grid_coords(len(layout.bottom_ground_neg), pin_pitch, grid_step), strict=True):
        _add_pin(pname, px, pin_y_bot, px, half_h, "inout", force_dir=True)

    return "\n".join(lines) + "\n", pin_offsets


def parse_xschem_sym_pins(sym_path: Path) -> dict[str, tuple[float, float]]:
    """Parse B 5 pin boxes from a sibling Xschem .sym file into {pin_name: (dx, dy)}."""
    if not sym_path.is_file():
        return {}
    pins: dict[str, tuple[float, float]] = {}
    for line in sym_path.read_text(encoding="utf-8").splitlines():
        m = _PIN_BOX_RE.match(line.strip())
        if not m:
            continue
        x1, y1, x2, y2 = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        attrs = {k: v.strip('"') for k, v in _KV_RE.findall(m.group(5))}
        if "name" in attrs:
            pins[attrs["name"]] = (round((x1 + x2) * 0.5, 4), round((y1 + y2) * 0.5, 4))
    return pins


def render_xschem_rail_sym(kind: str) -> str:
    """Return a clean-room Apache-2.0 Xschem label symbol (no global= netlist override) for textbook power/ground."""
    header = (
        "v {xschem version=3.4.5 file_version=1.2}\n"
        "G {}\n"
    )
    if kind == "vdd":
        return (
            header
            + 'K {type=label\nfunction0="H"\nformat="*.alias @lab"\ntemplate="name=l1 lab=vdd"}\n'
            + "V {}\nS {}\nE {}\n"
            + "L 4 0 0 0 -10 {}\n"
            + "L 4 -10 -10 10 -10 {}\n"
            + "B 5 -2.5 -2.5 2.5 2.5 {name=p dir=inout}\n"
            + "T {@lab} 0 -22 0 0 0.16 0.16 {hcenter=true}\n"
        )
    if kind == "gnd":
        return (
            header
            + 'K {type=label\nfunction0="L"\nformat="*.alias @lab"\ntemplate="name=l1 lab=vss"}\n'
            + "V {}\nS {}\nE {}\n"
            + "L 4 0 0 0 8 {}\n"
            + "L 4 -10 8 10 8 {}\n"
            + "L 4 -6 12 6 12 {}\n"
            + "L 4 -2 16 2 16 {}\n"
            + "B 5 -2.5 -2.5 2.5 2.5 {name=p dir=inout}\n"
        )
    raise ValueError(f"Unsupported rail symbol kind: {kind!r}")
