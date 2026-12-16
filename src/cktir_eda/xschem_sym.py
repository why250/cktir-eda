"""Submodule Xschem (.sym) symbol generator and sibling pin-offset parser."""
from __future__ import annotations

import re
from pathlib import Path

from cktir.model import Module
from cktir.motifs import classify_rails

_PIN_BOX_RE = re.compile(
    r"^B\s+5\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+\{(.*)\}\s*$"
)
_KV_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=("[^"]*"|[^\s]+)')


def _snap(val: float, grid_step: float) -> int:
    return int(round(round(val / grid_step) * grid_step))


def render_xschem_sym(mod: Module, *, grid_step: float = 20.0) -> tuple[str, dict[str, tuple[float, float]]]:
    """Generate a deterministic Xschem .sym file for a subcircuit Module and its exact pin offsets."""
    power, ground = classify_rails(mod)
    left_ports: list[str] = []
    right_ports: list[str] = []
    top_ports: list[str] = []
    bot_ports: list[str] = []

    for pname, port in mod.ports.items():
        if pname in power:
            top_ports.append(pname)
        elif pname in ground:
            bot_ports.append(pname)
        elif port.direction == "in":
            left_ports.append(pname)
        else:
            right_ports.append(pname)

    step = int(round(grid_step))
    pin_pitch = step * 2
    side_count = max(len(left_ports), len(right_ports), 1)
    top_bot_count = max(len(top_ports), len(bot_ports), 1)

    half_w = _snap(max(60.0, top_bot_count * step), grid_step)
    half_h = _snap(max(40.0, (side_count + 1) * step), grid_step)
    pin_x_left = -half_w - step
    pin_x_right = half_w + step
    pin_y_top = -half_h - step
    pin_y_bot = half_h + step

    pin_offsets: dict[str, tuple[float, float]] = {}
    lines = [
        "v {xschem version=3.4.5 file_version=1.2}",
        "G {}",
        (
            'K {type=subcircuit\nformat="@name @pinlist @symname '
            + " ".join(f"{k}=@{k}" for k in sorted(mod.params))
            + '"\ntemplate="name=x1 '
            + " ".join(f"{k}={v}" for k, v in sorted(mod.params.items()))
            + '"}'
            if mod.params
            else 'K {type=subcircuit\nformat="@name @pinlist @symname"\ntemplate="name=x1"}'
        ),
        "V {}",
        "S {}",
        "E {}",
        f"L 4 {-half_w} {-half_h} {half_w} {-half_h} {{}}",
        f"L 4 {half_w} {-half_h} {half_w} {half_h} {{}}",
        f"L 4 {half_w} {half_h} {-half_w} {half_h} {{}}",
        f"L 4 {-half_w} {half_h} {-half_w} {-half_h} {{}}",
        f"T {{@symname}} {-half_w + 10} {-half_h + 10} 0 0 0.25 0.25 {{}}",
        f"T {{@name}} {-half_w + 10} {half_h - 18} 0 0 0.2 0.2 {{}}",
    ]

    def _add_pin(pname: str, px: int, py: int, bx: int, by: int, direction: str) -> None:
        pin_offsets[pname] = (float(px), float(py))
        lines.append(f"L 4 {bx} {by} {px} {py} {{}}")
        lines.append(f"B 5 {px - 2.5:.1f} {py - 2.5:.1f} {px + 2.5:.1f} {py + 2.5:.1f} {{name={pname} dir={direction}}}")
        tx = bx + (6 if bx < 0 else (-28 if bx > 0 else -8))
        ty = by - 6 if by == py else (by + 8 if by < 0 else by - 14)
        lines.append(f"T {{{pname}}} {tx} {ty} 0 0 0.2 0.2 {{}}")

    def _centered_coords(count: int) -> list[int]:
        if count == 0:
            return []
        start = -((count - 1) * pin_pitch) // 2
        return [_snap(start + i * pin_pitch, grid_step) for i in range(count)]

    for pname, py in zip(left_ports, _centered_coords(len(left_ports)), strict=True):
        _add_pin(pname, pin_x_left, py, -half_w, py, "in")
    for pname, py in zip(right_ports, _centered_coords(len(right_ports)), strict=True):
        pdir = mod.ports[pname].direction if pname in mod.ports else "inout"
        _add_pin(pname, pin_x_right, py, half_w, py, pdir)
    for pname, px in zip(top_ports, _centered_coords(len(top_ports)), strict=True):
        _add_pin(pname, px, pin_y_top, px, -half_h, "inout")
    for pname, px in zip(bot_ports, _centered_coords(len(bot_ports)), strict=True):
        _add_pin(pname, px, pin_y_bot, px, half_h, "inout")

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
