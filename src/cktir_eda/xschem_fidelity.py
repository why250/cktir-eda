"""Thin Xschem pure-fidelity backend adapter (Layer B) over fidelity_bridge.py."""
from __future__ import annotations

import re
from collections.abc import Mapping

from cktir.model import Device, Instance, Module

from ._eda_routing import ModuleGeometryPlan
from ._frontend_io import get_device_extension
from .fidelity_bridge import (
    MaterializedSheetPlan,
    NativeSymbolMetrics,
    translate_module_fidelity,
)
from .fidelity_routes import _split_same_net_crossings
from .xschem_params import (
    DEFAULT_MAX_INLINE_PARAM_LEN,
    format_hoisted_param_block,
    hoist_module_formula_params,
)
from .xschem_pdk import fmt_xschem_attr, infer_pdk, resolve_xschem_device_symbol
from .xschem_sym import render_xschem_rail_sym

__all__ = [
    "XSCHEM_FIDELITY_SCALE",
    "XschemSymbolProfile",
    "render_xschem_fidelity_sch",
]

XSCHEM_FIDELITY_SCALE = 3.0
_XSCHEM_D4_ROT_MIR: dict[str, tuple[int, int]] = {
    "R0": (0, 0),
    "R90": (1, 0),
    "R180": (2, 0),
    "R270": (3, 0),
    "MY": (0, 1),
    "MX": (2, 1),
    "MYR90": (1, 1),
    "MXR90": (3, 1),
}
_PORT_SYMS: dict[str, str] = {
    "in": "devices/ipin.sym",
    "out": "devices/opin.sym",
    "inout": "devices/iopin.sym",
}
_UNSAFE_NET_RE = re.compile(r"[\s{}\"]+")


def _bbox_from_offsets(offsets: Mapping[str, tuple[float, float]], pad: float = 10.0) -> tuple[float, float, float, float]:
    if not offsets:
        return (-20.0, -20.0, 20.0, 20.0)
    xs = [pt[0] for pt in offsets.values()]
    ys = [pt[1] for pt in offsets.values()]
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    if x2 - x1 < 20.0:
        x1, x2 = x1 - pad, x2 + pad
    if y2 - y1 < 20.0:
        y1, y2 = y1 - pad, y2 + pad
    return (x1, y1, x2, y2)


class XschemSymbolProfile:
    """EdaSymbolProfile implementation for native Xschem schematics at 3x uniform scale."""

    eda_name: str = "xschem"
    scale: float = XSCHEM_FIDELITY_SCALE
    major_grid: float = 20.0
    snap_grid: float = 10.0
    y_axis_sign: float = 1.0

    def __init__(
        self,
        mod: Module,
        *,
        pdk: str | None = None,
        sub_pin_offsets: Mapping[str, Mapping[str, tuple[float, float]]] | None = None,
        collected_stubs: dict[str, str] | None = None,
        scale: float = XSCHEM_FIDELITY_SCALE,
    ) -> None:
        self._mod = mod
        self._pdk = pdk or infer_pdk(mod)
        self._sub_pin_offsets = sub_pin_offsets or {}
        self._collected_stubs = collected_stubs
        self.scale = scale

    def sanitize_net_name(self, raw_net: str) -> str:
        s = raw_net.strip()
        if not s:
            return "net_unnamed"
        return _UNSAFE_NET_RE.sub("_", s)

    def resolve_device_symbol(self, ref: str, dev: Device) -> NativeSymbolMetrics:
        spec = resolve_xschem_device_symbol(
            dev,
            pdk=self._pdk,
            module_params=None,
            ext_override=get_device_extension(self._mod, dev, "xschem"),
        )
        if spec.inline_sym_text and self._collected_stubs is not None:
            self._collected_stubs[spec.sym_path] = spec.inline_sym_text
        kind = dev.kind.lower()
        if kind in {"res", "cap", "ind", "diode", "vsrc", "isrc", "bsrc"}:
            allowed: tuple[str, ...] = ("R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90")
            default_cn = (1.0, 0.0) if kind == "ind" else None
        elif kind in {"nmos", "pmos", "mos", "nfet", "pfet", "npn", "pnp"}:
            allowed = ("R0", "MY", "R180", "MX")
            default_cn = None
        else:
            allowed = ("R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90")
            default_cn = None
        # Shrink pin-span bbox slightly inward so touching wire pins do not count as body overlap
        bx1, by1, bx2, by2 = _bbox_from_offsets(spec.pin_offsets)
        body = (bx1 + 5.0, by1 + 5.0, bx2 - 5.0, by2 - 5.0) if (bx2 - bx1 > 12.0 and by2 - by1 > 12.0) else (bx1, by1, bx2, by2)
        return NativeSymbolMetrics(
            sym_path=spec.sym_path,
            pin_offsets=dict(spec.pin_offsets),
            body_bbox=body,
            allowed_orients=allowed,
            default_convex_normal=default_cn,
            attrs=tuple(spec.attrs),
            inline_sym_text=spec.inline_sym_text,
        )

    def resolve_subcircuit_symbol(self, inst: Instance) -> NativeSymbolMetrics:
        offs = dict(self._sub_pin_offsets.get(inst.module_name, {}))
        attrs = [f"name={inst.name}"]
        for pk, pv in sorted(inst.param_bindings.items()):
            attrs.append(fmt_xschem_attr(pk, pv))
        bx1, by1, bx2, by2 = _bbox_from_offsets(offs, pad=20.0)
        body = (bx1 + 5.0, by1 + 5.0, bx2 - 5.0, by2 - 5.0) if (bx2 - bx1 > 12.0 and by2 - by1 > 12.0) else (bx1, by1, bx2, by2)
        return NativeSymbolMetrics(
            sym_path=f"{inst.module_name}.sym",
            pin_offsets=offs,
            body_bbox=body,
            attrs=tuple(attrs),
        )


def _port_rot_mir(anchor: tuple[float, float], tip: tuple[float, float]) -> tuple[int, int]:
    dx, dy = tip[0] - anchor[0], tip[1] - anchor[1]
    if abs(dx) >= abs(dy):
        return (0, 0) if dx < 0 else (0, 1)
    return (1, 0) if dy < 0 else (3, 0)


def _rail_sym_for(net: str, role: str, collected_stubs: dict[str, str] | None) -> str:
    rkind = "vdd" if (role == "power" or net.lower().startswith("vdd")) else "gnd"
    sym_name = f"cktir_{rkind}.sym"
    if collected_stubs is not None:
        collected_stubs.setdefault(sym_name, render_xschem_rail_sym(rkind))
    return sym_name


def render_xschem_fidelity_sch(
    mod: Module,
    plan: ModuleGeometryPlan,
    *,
    pdk: str | None = None,
    sub_pin_offsets: Mapping[str, Mapping[str, tuple[float, float]]] | None = None,
    code_blocks: list[str] | None = None,
    collected_stubs: dict[str, str] | None = None,
    cktir_version: str = "",
    scale: float = XSCHEM_FIDELITY_SCALE,
    hoist_formula_params: bool = True,
    max_inline_param_len: int = DEFAULT_MAX_INLINE_PARAM_LEN,
) -> tuple[str, MaterializedSheetPlan]:
    """Translate *plan* through fidelity_bridge and serialize 1:1 into native Xschem .sch text."""
    if not cktir_version:
        import cktir

        cktir_version = str(getattr(cktir, "__version__", ""))

    render_mod = mod
    hoisted_params: dict[str, str] = {}
    if hoist_formula_params:
        render_mod, hoisted_tbl = hoist_module_formula_params(mod, max_inline_len=max_inline_param_len)
        hoisted_params = hoisted_tbl.params

    profile = XschemSymbolProfile(
        render_mod,
        pdk=pdk,
        sub_pin_offsets=sub_pin_offsets,
        collected_stubs=collected_stubs,
        scale=scale,
    )
    sheet = translate_module_fidelity(render_mod, plan, profile, cktir_version=cktir_version)

    k_fields: list[str] = []
    if sheet.source_geom_digest:
        k_fields.append(f"cktir_geom_sha={sheet.source_geom_digest}")
    if sheet.cktir_version:
        k_fields.append(f"cktir_version={sheet.cktir_version}")
    if mod.params:
        p_str = " ".join(f"{k}={v}" for k, v in sorted(mod.params.items()))
        k_fields.append(f'cktir_params="{p_str}"')
    k_line = f"K {{{' '.join(k_fields)}}}" if k_fields else "K {}"
    lines = ["v {xschem version=3.4.5 file_version=1.2}", "G {}", k_line, "V {}", "S {}", "E {}"]

    # 1. Subcircuit instances & primitive devices
    for pl in sheet.placements:
        rot, mir = _XSCHEM_D4_ROT_MIR.get(pl.orient, (0, 0))
        attr_str = " ".join(pl.attrs) if pl.attrs else f"name={pl.ref}"
        lines.append(f"C {{{pl.sym_path}}} {int(round(pl.x))} {int(round(pl.y))} {rot} {mir} {{{attr_str}}}")

    # 2. Collect all wire segments (routes + port stubs + marker stubs) and split same-net H/V crossings
    segs_by_net: dict[str, list[tuple[float, float, float, float]]] = {}
    for w in sheet.wires:
        segs_by_net.setdefault(w.net, []).append((float(int(round(w.x1))), float(int(round(w.y1))), float(int(round(w.x2))), float(int(round(w.y2)))))
    for stub in sheet.port_stubs:
        ax, ay = int(round(stub.anchor[0])), int(round(stub.anchor[1]))
        tx, ty = int(round(stub.tip[0])), int(round(stub.tip[1]))
        if (ax, ay) != (tx, ty):
            segs_by_net.setdefault(stub.net, []).append((float(ax), float(ay), float(tx), float(ty)))
    for mk in sheet.markers:
        ax, ay = int(round(mk.anchor[0])), int(round(mk.anchor[1]))
        tx, ty = int(round(mk.tip[0])), int(round(mk.tip[1]))
        if (ax, ay) != (tx, ty):
            segs_by_net.setdefault(mk.net, []).append((float(ax), float(ay), float(tx), float(ty)))
    for wnet, nsegs in segs_by_net.items():
        for x1, y1, x2, y2 in _split_same_net_crossings(nsegs):
            lines.append(f"N {int(round(x1))} {int(round(y1))} {int(round(x2))} {int(round(y2))} {{lab={wnet}}}")

    # 3. Direct 1:1 port & net stubs
    sanitized_ports = {sheet.net_name_map.get(pn, profile.sanitize_net_name(pn)): port for pn, port in mod.ports.items()}
    emitted_ports: set[str] = set()
    p_idx = 0
    for stub in sheet.port_stubs:
        ax, ay = int(round(stub.anchor[0])), int(round(stub.anchor[1]))
        tx, ty = int(round(stub.tip[0])), int(round(stub.tip[1]))
        p_idx += 1
        rot, mir = _port_rot_mir(stub.anchor, stub.tip)
        if stub.net in sanitized_ports and stub.net not in emitted_ports and not stub.is_fallback:
            pdir = sanitized_ports[stub.net].direction
            sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
            emitted_ports.add(stub.net)
            lines.append(f"C {{{sym}}} {tx} {ty} {rot} {mir} {{name=p{p_idx} lab={stub.net}}}")
        else:
            lines.append(f"C {{devices/lab_pin.sym}} {tx} {ty} {rot} {mir} {{name=l{p_idx} lab={stub.net}}}")

    # 4. Continuous rails (1 clean rail symbol per rail; also emit port symbol if rail is a module port)
    rail_idx = 0
    for rail in sheet.rails:
        rail_idx += 1
        mx, ry = int(round(rail.marker_x)), int(round(rail.y))
        rsym = _rail_sym_for(rail.net, rail.role, collected_stubs)
        lines.append(f"C {{{rsym}}} {mx} {ry} 0 0 {{name=r{rail_idx} lab={rail.net}}}")
        if rail.net in sanitized_ports and rail.net not in emitted_ports:
            p_idx += 1
            pdir = sanitized_ports[rail.net].direction
            sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
            emitted_ports.add(rail.net)
            ex = int(round(rail.x_span[0]))
            lines.append(f"C {{{sym}}} {ex} {ry} 0 0 {{name=p{p_idx} lab={rail.net}}}")

    # 5. Compact local markers
    for mk in sheet.markers:
        rail_idx += 1
        ax, ay = int(round(mk.anchor[0])), int(round(mk.anchor[1]))
        tx, ty = int(round(mk.tip[0])), int(round(mk.tip[1]))
        rsym = _rail_sym_for(mk.net, mk.role, collected_stubs)
        lines.append(f"C {{{rsym}}} {tx} {ty} 0 0 {{name=m{rail_idx} lab={mk.net}}}")
        if mk.net in sanitized_ports and mk.net not in emitted_ports:
            p_idx += 1
            pdir = sanitized_ports[mk.net].direction
            sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
            emitted_ports.add(mk.net)
            lines.append(f"C {{{sym}}} {ax} {ay} 0 0 {{name=p{p_idx} lab={mk.net}}}")

    # 6. Compact local bulk ties directly on solved bulk pins
    for tie in sheet.bulk_ties:
        rail_idx += 1
        bx, by = int(round(tie.pos[0])), int(round(tie.pos[1]))
        rsym = _rail_sym_for(tie.net, tie.role, collected_stubs)
        lines.append(f"C {{{rsym}}} {bx} {by} 0 0 {{name=b{rail_idx} lab={tie.net}}}")

    # 7. Guarantee every module port is represented in .sch (e.g. rail/bulk-only ports)
    min_x = int(round(min((pl.body_world[0] for pl in sheet.placements), default=0.0)))
    max_y = int(round(max((pl.body_world[3] for pl in sheet.placements), default=0.0)))
    extra_y = max_y + 80
    for snet, port in sanitized_ports.items():
        if snet in emitted_ports:
            continue
        p_idx += 1
        sym = _PORT_SYMS.get(port.direction, "devices/iopin.sym")
        lines.append(f"C {{{sym}}} {min_x} {extra_y} 0 0 {{name=p{p_idx} lab={snet}}}")
        extra_y += 40

    param_block = format_hoisted_param_block(
        hoisted_params,
        existing_mod_params=mod.params if code_blocks is None else None,
        x=min_x,
        y=extra_y + 40,
    )
    if param_block is not None:
        lines.append(param_block)
    if code_blocks:
        lines.extend(code_blocks)
    return "\n".join(lines) + "\n", sheet
