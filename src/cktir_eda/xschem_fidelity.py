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
from .fidelity_types import D4_ORIENTS
from .xschem_libcells import is_ihp_stdcell_name, stdcell_instance_attrs
from .xschem_params import (
    DEFAULT_MAX_INLINE_PARAM_LEN,
    format_hoisted_param_block,
    hoist_module_formula_params,
)
from .xschem_pdk import fmt_xschem_attr, infer_pdk, resolve_xschem_device_symbol
from .xschem_scale import XSCHEM_FIDELITY_SCALE, infer_xschem_fidelity_scale
from .xschem_sym import render_xschem_rail_sym

__all__ = [
    "XSCHEM_FIDELITY_SCALE",
    "XschemSymbolProfile",
    "infer_xschem_fidelity_scale",
    "render_xschem_fidelity_sch",
]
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
_CODE_BLOCK_COORD_RE = re.compile(r"^(C\s+\{[^}]+\}\s+)-?\d+\s+-?\d+(\s+.*)$")


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 2.0) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def _hseg_hits_seg(x1: int, x2: int, y: int, seg: tuple[float, float, float, float], tol: float = 1e-3) -> bool:
    lo, hi = (x1, x2) if x1 <= x2 else (x2, x1)
    sx1, sy1, sx2, sy2 = seg
    if abs(sy1 - sy2) <= tol:
        if abs(sy1 - y) > tol:
            return False
        slo, shi = (sx1, sx2) if sx1 <= sx2 else (sx2, sx1)
        return not (hi < slo - tol or shi < lo - tol)
    if abs(sx1 - sx2) <= tol:
        slo, shi = (sy1, sy2) if sy1 <= sy2 else (sy2, sy1)
        return (lo - tol <= sx1 <= hi + tol) and (slo - tol <= y <= shi + tol)
    return False


def _vseg_hits_seg(x: int, y1: int, y2: int, seg: tuple[float, float, float, float], tol: float = 1e-3) -> bool:
    lo, hi = (y1, y2) if y1 <= y2 else (y2, y1)
    sx1, sy1, sx2, sy2 = seg
    if abs(sx1 - sx2) <= tol:
        if abs(sx1 - x) > tol:
            return False
        slo, shi = (sy1, sy2) if sy1 <= sy2 else (sy2, sy1)
        return not (hi < slo - tol or shi < lo - tol)
    if abs(sy1 - sy2) <= tol:
        slo, shi = (sx1, sx2) if sx1 <= sx2 else (sx2, sx1)
        return (lo - tol <= sy1 <= hi + tol) and (slo - tol <= x <= shi + tol)
    return False


def _rail_label_box(sym: str, x: int, y: int, lab: str) -> tuple[float, float, float, float]:
    w = max(12.0, len(lab or "n") * 6.0)
    dy = -16.0 if sym == "cktir_vdd.sym" else 16.0
    return (x - w / 2.0, y + dy - 6.0, x + w / 2.0, y + dy + 6.0)


def _reposition_code_block(block: str, x: int, y: int) -> str:
    m = _CODE_BLOCK_COORD_RE.match(block.strip())
    if not m:
        return block
    return f"{m.group(1)}{x} {y}{m.group(2)}"


def _resolve_bulk_tie_positions(
    sheet: MaterializedSheetPlan,
    collected_stubs: dict[str, str] | None,
    *,
    rail_style: str = "symbol",
) -> list[tuple[str, str, int, int, int, int, int]]:
    """Return ``(net, rsym, bx, by, knee_x, tx, ty)`` with compact L-bend or horizontal bulk leaders."""
    pl_by_ref = {pl.ref: pl for pl in sheet.placements}
    pin_pts: set[tuple[int, int]] = set()
    body_boxes: list[tuple[float, float, float, float]] = []
    model_text_boxes: list[tuple[float, float, float, float]] = []
    for pl in sheet.placements:
        for px, py in pl.pin_world.values():
            pin_pts.add((int(round(px)), int(round(py))))
        is_builtin = pl.sym_path.startswith(("devices/", "sky130_fd_pr/", "gf180mcu_fd_pr/", "sg13g2_pr/", "cktir_"))
        hw, hh = (20.0, 24.0) if is_builtin else (40.0, 30.0)
        bw = pl.body_world
        body_boxes.append((
            min(bw[0], pl.x - hw),
            min(bw[1], pl.y - hh),
            max(bw[2], pl.x + hw),
            max(bw[3], pl.y + hh),
        ))
        if pl.sym_path.startswith("sky130_fd_pr/") and any(t in pl.sym_path.lower() for t in ("nfet", "pfet")):
            # SKY130 MOS symbols render ref/model/W/L text on the bulk side (right in R0, left in MY).
            model_len = max(len(pl.ref), 10)
            for attr in pl.attrs:
                if attr.startswith("model="):
                    model_len = max(model_len, len(attr) - len("model="))
            tw = model_len * 6.5 + 8.0
            is_left = pl.orient.upper() in {"MY", "R180"}
            if is_left:
                model_text_boxes.append((pl.x - 24.0 - tw, pl.y - 26.0, pl.x - 24.0, pl.y + 24.0))
            else:
                model_text_boxes.append((pl.x + 24.0, pl.y - 26.0, pl.x + 24.0 + tw, pl.y + 24.0))
        elif pl.sym_path.startswith("sg13g2_pr/") and any(t in pl.sym_path.lower() for t in ("nmos", "pmos", "ntap1", "ptap1", "rppd")):
            # IHP symbols park name/model/w/l text to the right of the body (x ~= 15..31).
            tw = 24.0
            for attr in pl.attrs:
                if not attr.startswith(("name=", "format=", "body=", "$SUB=")):
                    tw = max(tw, len(attr) * 6.0)
            tw = min(tw, 140.0)
            ori = pl.orient.upper()
            if ori in {"MY", "R180"}:
                model_text_boxes.append((pl.x - 28.0 - tw, pl.y - 32.0, pl.x - 12.0, pl.y + 32.0))
            elif ori in {"R90", "MYR90"}:
                model_text_boxes.append((pl.x - 32.0, pl.y + 16.0, pl.x + 32.0, pl.y + 28.0 + tw))
            elif ori in {"R270", "MXR90"}:
                model_text_boxes.append((pl.x - 32.0, pl.y - 28.0 - tw, pl.x + 32.0, pl.y - 16.0))
            else:
                model_text_boxes.append((pl.x + 16.0, pl.y - 32.0, pl.x + 28.0 + tw, pl.y + 32.0))

    segs_by_net: list[tuple[str, tuple[float, float, float, float]]] = [
        (w.net, (w.x1, w.y1, w.x2, w.y2)) for w in sheet.wires
    ]
    for st in sheet.port_stubs:
        pin_pts.add((int(round(st.tip[0])), int(round(st.tip[1]))))
        segs_by_net.append((st.net, (st.anchor[0], st.anchor[1], st.tip[0], st.tip[1])))
    for mk in sheet.markers:
        pin_pts.add((int(round(mk.tip[0])), int(round(mk.tip[1]))))
        segs_by_net.append((mk.net, (mk.anchor[0], mk.anchor[1], mk.tip[0], mk.tip[1])))

    used_label_boxes: list[tuple[float, float, float, float]] = []
    for rail in sheet.rails:
        rsym = _rail_sym_for(rail.net, rail.role, None)
        used_label_boxes.append(_rail_label_box(rsym, int(round(rail.marker_x)), int(round(rail.y)), rail.net))
    for mk in sheet.markers:
        rsym = _rail_sym_for(mk.net, mk.role, None)
        used_label_boxes.append(_rail_label_box(rsym, int(round(mk.tip[0])), int(round(mk.tip[1])), mk.net))

    def _leg_clear(net: str, bx: int, by: int, tx: int, ty: int) -> bool:
        if (tx, ty) in pin_pts:
            return False
        # Check horizontal leg (bx, by) -> (tx, by) skipping start pin (bx, by)
        step_x = bx + (1 if tx > bx else -1)
        if tx != bx:
            if any((min(step_x, tx) <= px <= max(step_x, tx)) and py == by for px, py in pin_pts):
                return False
            if any(wnet != net and _hseg_hits_seg(bx, tx, by, seg) for wnet, seg in segs_by_net):
                return False
        # Check vertical leg (tx, by) -> (tx, ty) skipping knee if ty != by
        if ty != by:
            step_y = by + (1 if ty > by else -1)
            if any(px == tx and (min(step_y, ty) <= py <= max(step_y, ty)) for px, py in pin_pts):
                return False
            if any(wnet != net and _vseg_hits_seg(tx, by, ty, seg) for wnet, seg in segs_by_net):
                return False
        # Avoid landing directly on an existing same-net wire (e.g. an existing lab_pin stub)
        if any(wnet == net and _hseg_hits_seg(tx, tx, ty, seg) for wnet, seg in segs_by_net):
            return False
        return True

    placed: list[tuple[str, str, int, int, int, int, int]] = []
    for tie in sheet.bulk_ties:
        bx, by = int(round(tie.pos[0])), int(round(tie.pos[1]))
        rsym = _rail_sym_for(tie.net, tie.role, collected_stubs, rail_style=rail_style)
        pl = pl_by_ref.get(tie.ref)
        is_horiz_mos = pl is not None and abs(by - pl.y) > abs(bx - pl.x)
        v_sign = -1 if (tie.role == "power" or tie.net.lower().startswith("vdd")) else 1
        if is_horiz_mos and pl is not None:
            dir_y = 1 if by >= pl.y else -1
            # For horizontal (R90/R270) MOSFETs, exit vertically outward from the bulk pin
            if rail_style == "label" or pl.sym_path.startswith("sg13g2_pr/"):
                ideal_pts: tuple[tuple[int, int], ...] = (
                    (0, dir_y * 80),
                    (0, dir_y * 100),
                    (0, dir_y * 120),
                    (0, dir_y * 140),
                    (0, dir_y * 160),
                    (0, dir_y * 180),
                    (0, dir_y * 60),
                    (0, dir_y * 40),
                    (20, dir_y * 80),
                    (-20, dir_y * 80),
                )
                fallback_pts: tuple[tuple[int, int], ...] = ((0, dir_y * 80), (0, dir_y * 60), (0, dir_y * 40))
            else:
                ideal_pts = (
                    (0, dir_y * 20),
                    (0, dir_y * 30),
                    (0, dir_y * 40),
                    (20, dir_y * 20),
                    (-20, dir_y * 20),
                )
                fallback_pts = ((0, dir_y * 20), (0, dir_y * 30))
        else:
            dir_x = 1 if (pl is None or bx >= pl.x) else -1
            # Prefer compact outward horizontal or short L-bend before long horizontal runs
            ideal_pts = (
                (dir_x * 40, 0),
                (dir_x * 20, v_sign * 30),
                (dir_x * 30, v_sign * 30),
                (dir_x * 20, v_sign * 40),
                (dir_x * 60, 0),
                (dir_x * 80, 0),
                (dir_x * 100, 0),
                (dir_x * 120, 0),
                (dir_x * 30, 0),
                (dir_x * 20, 0),
            )
            fallback_pts = (
                (dir_x * 40, 0),
                (dir_x * 20, v_sign * 30),
                (dir_x * 30, 0),
                (dir_x * 20, 0),
            )
            if pl is not None and (rail_style == "label" or pl.sym_path.startswith("sg13g2_pr/")):
                ideal_pts = ((dir_x * 100, 0), (dir_x * 120, 0), (dir_x * 140, 0), (dir_x * 80, 0)) + ideal_pts
        chosen_tx, chosen_ty = bx, by
        chosen_box: tuple[float, float, float, float] | None = None
        for avoid_model, cands in ((True, ideal_pts), (False, fallback_pts)):
            for ox_off, oy_off in cands:
                tx, ty = bx + ox_off, by + oy_off
                if not _leg_clear(tie.net, bx, by, tx, ty):
                    continue
                lbox = _rail_label_box(rsym, tx, ty, tie.net)
                if any(_boxes_overlap(lbox, bb) for bb in body_boxes):
                    continue
                if avoid_model and any(_boxes_overlap(lbox, mb) for mb in model_text_boxes):
                    continue
                if any(_boxes_overlap(lbox, ub) for ub in used_label_boxes):
                    continue
                chosen_tx, chosen_ty = tx, ty
                chosen_box = lbox
                break
            if (chosen_tx, chosen_ty) != (bx, by):
                break
        if chosen_tx != bx:
            segs_by_net.append((tie.net, (float(bx), float(by), float(chosen_tx), float(by))))
        if chosen_ty != by:
            segs_by_net.append((tie.net, (float(chosen_tx), float(by), float(chosen_tx), float(chosen_ty))))
        if (chosen_tx, chosen_ty) != (bx, by):
            pin_pts.add((chosen_tx, chosen_ty))
        if chosen_box is not None:
            used_label_boxes.append(chosen_box)
        placed.append((tie.net, rsym, bx, by, chosen_tx, chosen_tx, chosen_ty))
    return placed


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


def _ihp_text_clearance_bbox(
    body: tuple[float, float, float, float],
    attrs: tuple[str, ...] | list[str],
    sym_path: str,
) -> tuple[float, float, float, float] | None:
    """Symbol-local box covering IHP name/model/w/l text to the right of the body."""
    low = sym_path.lower()
    if not low.startswith("sg13g2_pr/") or not any(t in low for t in ("nmos", "pmos", "ntap1", "ptap1", "rppd")):
        return None
    tw = 24.0
    for attr in attrs:
        if not str(attr).startswith(("name=", "format=", "body=", "$SUB=")):
            tw = max(tw, len(str(attr)) * 6.0)
    tw = min(tw, 140.0)
    return (body[0], min(body[1], -32.0), max(body[2], 48.0 + tw), max(body[3], 32.0))


class XschemSymbolProfile:
    """EdaSymbolProfile implementation for native Xschem schematics at the active sheet scale."""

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
        sub_sym_paths: Mapping[str, str] | None = None,
        collected_stubs: dict[str, str] | None = None,
        scale: float = XSCHEM_FIDELITY_SCALE,
    ) -> None:
        self._mod = mod
        self._pdk = pdk or infer_pdk(mod)
        self._sub_pin_offsets = sub_pin_offsets or {}
        self._sub_sym_paths = sub_sym_paths or {}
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
            allowed = D4_ORIENTS
            default_cn = None
        else:
            allowed = ("R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90")
            default_cn = None
        # Shrink pin-span bbox slightly inward so touching wire pins do not count as body overlap.
        # IHP parameter text stays in model_text_boxes; body_bbox covers only the symbol graphic.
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
            clearance_bbox=_ihp_text_clearance_bbox(body, spec.attrs, spec.sym_path) if self._pdk == "ihp_sg13g2" else None,
        )

    def resolve_subcircuit_symbol(self, inst: Instance) -> NativeSymbolMetrics:
        offs = dict(self._sub_pin_offsets.get(inst.module_name, {}))
        virtual_pins: frozenset[str] = frozenset()
        if self._pdk == "ihp_sg13g2" and is_ihp_stdcell_name(inst.module_name):
            attrs = stdcell_instance_attrs(inst.name, dict(inst.pin_bindings))
            offs_ci = {k.lower() for k in offs}
            virtual_pins = frozenset(pn for pn in inst.pin_bindings if pn.lower() not in offs_ci)
        else:
            attrs = [f"name={inst.name}"]
            for pk, pv in sorted(inst.param_bindings.items()):
                attrs.append(fmt_xschem_attr(pk, pv))
        bx1, by1, bx2, by2 = _bbox_from_offsets(offs, pad=20.0)
        body = (bx1 + 5.0, by1 + 5.0, bx2 - 5.0, by2 - 5.0) if (bx2 - bx1 > 12.0 and by2 - by1 > 12.0) else (bx1, by1, bx2, by2)
        return NativeSymbolMetrics(
            sym_path=self._sub_sym_paths.get(inst.module_name, f"{inst.module_name}.sym"),
            pin_offsets=offs,
            body_bbox=body,
            attrs=tuple(attrs),
            virtual_attr_pins=virtual_pins,
        )


_LEFT_TEXT_PIN_SYMS = frozenset({"devices/ipin.sym", "devices/lab_pin.sym"})


def _port_rot_mir(
    anchor: tuple[float, float],
    tip: tuple[float, float],
    sym: str = "devices/opin.sym",
) -> tuple[int, int]:
    """Orient Xschem pin symbols so their text extends outward away from the attached wire.

    In Xschem's native devices/*.sym library at (rot=0, mir=0):
      - ipin.sym and lab_pin.sym right-align @lab at negative X (text extends LEFT).
      - opin.sym and iopin.sym left-align @lab at positive X (text extends RIGHT).
    """
    dx, dy = tip[0] - anchor[0], tip[1] - anchor[1]
    left_default = sym in _LEFT_TEXT_PIN_SYMS
    if abs(dx) >= abs(dy):
        want_left = dx < 0
        return (0, 0) if (want_left == left_default) else (0, 1)
    want_up = dy < 0
    if left_default:
        return (1, 0) if want_up else (3, 0)
    return (3, 0) if want_up else (1, 0)


def _rail_sym_for(
    net: str,
    role: str,
    collected_stubs: dict[str, str] | None,
    *,
    rail_style: str = "symbol",
) -> str:
    if rail_style == "label":
        return "devices/lab_pin.sym"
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
    sub_sym_paths: Mapping[str, str] | None = None,
    code_blocks: list[str] | None = None,
    collected_stubs: dict[str, str] | None = None,
    cktir_version: str = "",
    scale: float | None = None,
    hoist_formula_params: bool = True,
    max_inline_param_len: int = DEFAULT_MAX_INLINE_PARAM_LEN,
    rail_style: str = "symbol",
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

    eff_pdk = pdk or infer_pdk(render_mod)
    sheet_scale = float(scale) if scale is not None else infer_xschem_fidelity_scale(
        render_mod, plan, pdk=eff_pdk, sub_pin_offsets=sub_pin_offsets,
    )
    profile = XschemSymbolProfile(
        render_mod,
        pdk=eff_pdk,
        sub_pin_offsets=sub_pin_offsets,
        sub_sym_paths=sub_sym_paths,
        collected_stubs=collected_stubs,
        scale=sheet_scale,
    )
    sheet = translate_module_fidelity(render_mod, plan, profile, cktir_version=cktir_version)

    k_fields: list[str] = []
    if sheet.source_geom_digest:
        k_fields.append(f"cktir_geom_sha={sheet.source_geom_digest}")
    if sheet.cktir_version:
        k_fields.append(f"cktir_version={sheet.cktir_version}")
    k_fields.append(f"cktir_xschem_scale={sheet.scale:g}")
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

    # 2. Collect all wire segments (routes + port stubs + marker stubs + bulk leaders) and split same-net H/V crossings
    occupied_pins: set[tuple[int, int]] = set()
    for pl in sheet.placements:
        for _pn, (px, py) in pl.pin_world.items():
            occupied_pins.add((int(round(px)), int(round(py))))

    bulk_ties_placed = _resolve_bulk_tie_positions(sheet, collected_stubs, rail_style=rail_style)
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
    for bnet, _, bx, by, kx, tx, ty in bulk_ties_placed:
        if (bx, by) != (kx, by):
            segs_by_net.setdefault(bnet, []).append((float(bx), float(by), float(kx), float(by)))
        if (kx, by) != (tx, ty):
            segs_by_net.setdefault(bnet, []).append((float(kx), float(by), float(tx), float(ty)))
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
        if stub.net in sanitized_ports and stub.net not in emitted_ports and (not stub.is_fallback or stub.tip != stub.anchor):
            pdir = sanitized_ports[stub.net].direction
            sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
            rot, mir = _port_rot_mir(stub.anchor, stub.tip, sym)
            emitted_ports.add(stub.net)
            lines.append(f"C {{{sym}}} {tx} {ty} {rot} {mir} {{name=p{p_idx} lab={stub.net}}}")
        else:
            sym = "devices/lab_pin.sym"
            rot, mir = _port_rot_mir(stub.anchor, stub.tip, sym)
            lines.append(f"C {{{sym}}} {tx} {ty} {rot} {mir} {{name=l{p_idx} lab={stub.net}}}")

    # 4. Continuous rails (1 clean rail symbol per rail in 'symbol' mode; label/port only in 'label' mode)
    rail_idx = 0
    for rail in sheet.rails:
        rail_idx += 1
        mx, ry = int(round(rail.marker_x)), int(round(rail.y))
        if rail_style != "label":
            rsym = _rail_sym_for(rail.net, rail.role, collected_stubs, rail_style=rail_style)
            lines.append(f"C {{{rsym}}} {mx} {ry} 0 0 {{name=r{rail_idx} lab={rail.net}}}")
        if rail.net in sanitized_ports and rail.net not in emitted_ports:
            p_idx += 1
            pdir = sanitized_ports[rail.net].direction
            sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
            emitted_ports.add(rail.net)
            ex = int(round(rail.x_span[0]))
            r_rot, r_mir = _port_rot_mir((rail.x_span[1], ry), (ex, ry), sym)
            lines.append(f"C {{{sym}}} {ex} {ry} {r_rot} {r_mir} {{name=p{p_idx} lab={rail.net}}}")

    # 5. Compact local markers
    for mk in sheet.markers:
        rail_idx += 1
        ax, ay = int(round(mk.anchor[0])), int(round(mk.anchor[1]))
        tx, ty = int(round(mk.tip[0])), int(round(mk.tip[1]))
        if rail_style == "label":
            if mk.net in sanitized_ports and mk.net not in emitted_ports:
                p_idx += 1
                pdir = sanitized_ports[mk.net].direction
                sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
                emitted_ports.add(mk.net)
                r_rot, r_mir = _port_rot_mir((ax, ay), (tx, ty), sym)
                lines.append(f"C {{{sym}}} {tx} {ty} {r_rot} {r_mir} {{name=p{p_idx} lab={mk.net}}}")
            else:
                sym = "devices/lab_pin.sym"
                r_rot, r_mir = _port_rot_mir((ax, ay), (tx, ty), sym)
                lines.append(f"C {{{sym}}} {tx} {ty} {r_rot} {r_mir} {{name=m{rail_idx} lab={mk.net}}}")
            continue
        rsym = _rail_sym_for(mk.net, mk.role, collected_stubs, rail_style=rail_style)
        lines.append(f"C {{{rsym}}} {tx} {ty} 0 0 {{name=m{rail_idx} lab={mk.net}}}")
        if mk.net in sanitized_ports and mk.net not in emitted_ports:
            p_idx += 1
            pdir = sanitized_ports[mk.net].direction
            sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
            emitted_ports.add(mk.net)
            lines.append(f"C {{{sym}}} {ax} {ay} 0 0 {{name=p{p_idx} lab={mk.net}}}")

    # 6. Compact local bulk ties (with safe outward leader when clear)
    for bnet, rsym, bx, by, kx, tx, ty in bulk_ties_placed:
        rail_idx += 1
        if rail_style == "label":
            anchor_pt = (kx, by) if (kx, by) != (tx, ty) else (bx, by)
            if bnet in sanitized_ports and bnet not in emitted_ports:
                p_idx += 1
                pdir = sanitized_ports[bnet].direction
                sym = _PORT_SYMS.get(pdir, "devices/iopin.sym")
                emitted_ports.add(bnet)
                r_rot, r_mir = _port_rot_mir(anchor_pt, (tx, ty), sym)
                lines.append(f"C {{{sym}}} {tx} {ty} {r_rot} {r_mir} {{name=p{p_idx} lab={bnet}}}")
            else:
                sym = "devices/lab_pin.sym"
                r_rot, r_mir = _port_rot_mir(anchor_pt, (tx, ty), sym)
                lines.append(f"C {{{sym}}} {tx} {ty} {r_rot} {r_mir} {{name=b{rail_idx} lab={bnet}}}")
            continue
        lines.append(f"C {{{rsym}}} {tx} {ty} 0 0 {{name=b{rail_idx} lab={bnet}}}")

    # 7. Guarantee every module port is represented in .sch (e.g. rail/bulk-only ports)
    env_xs: list[float] = [pl.body_world[0] for pl in sheet.placements]
    env_ys: list[float] = [pl.body_world[1] for pl in sheet.placements]
    env_max_ys: list[float] = [pl.body_world[3] for pl in sheet.placements]
    for w in sheet.wires:
        env_xs.extend((w.x1, w.x2))
        env_ys.extend((w.y1, w.y2))
        env_max_ys.extend((w.y1, w.y2))
    for st in sheet.port_stubs:
        env_xs.extend((st.anchor[0], st.tip[0]))
        env_ys.extend((st.anchor[1], st.tip[1]))
        env_max_ys.extend((st.anchor[1], st.tip[1]))
    for rail in sheet.rails:
        env_xs.extend((rail.x_span[0], rail.x_span[1]))
        env_ys.append(rail.y)
        env_max_ys.append(rail.y)
    min_x = int(round(min(env_xs, default=0.0)))
    min_y = int(round(min(env_ys, default=0.0)))
    max_y = int(round(max(env_max_ys, default=0.0)))
    # Index wire endpoints so un-stubbed ports attach to their routed wire
    wire_adj_by_net: dict[str, dict[tuple[int, int], list[tuple[int, int]]]] = {}
    for w in sheet.wires:
        a = (int(round(w.x1)), int(round(w.y1)))
        b = (int(round(w.x2)), int(round(w.y2)))
        if a == b:
            continue
        adj = wire_adj_by_net.setdefault(w.net, {})
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)

    extra_y = max_y + 80
    for snet, port in sanitized_ports.items():
        if snet in emitted_ports:
            continue
        p_idx += 1
        sym = _PORT_SYMS.get(port.direction, "devices/iopin.sym")
        adj = wire_adj_by_net.get(snet)
        if adj:
            free_tips = [pt for pt, nbrs in adj.items() if len(nbrs) == 1 and pt not in occupied_pins]
            if free_tips:
                pt = free_tips[0]
                rot, mir = _port_rot_mir(adj[pt][0], pt, sym)
            else:
                pt = next(iter(adj))
                rot, mir = 0, 0
            lines.append(f"C {{{sym}}} {pt[0]} {pt[1]} {rot} {mir} {{name=p{p_idx} lab={snet}}}")
        else:
            lines.append(f"C {{{sym}}} {min_x} {extra_y} 0 0 {{name=p{p_idx} lab={snet}}}")
            extra_y += 40

    # Place auxiliary control/parameter blocks in a single compact top header row
    header_x = min_x
    has_mod_param_icon = bool(hoisted_params) or (code_blocks is None and bool(mod.params))
    header_y = min_y - (180 if has_mod_param_icon else (160 if rail_style == "label" else 100))
    if code_blocks:
        for cb in code_blocks:
            lines.append(_reposition_code_block(cb, header_x, header_y))
            vm = re.search(r'value="([^"]*)"', cb)
            est_w = int(len(vm.group(1)) * 7.2) + 80 if vm else 380
            header_x += max(380, est_w)
    param_block = format_hoisted_param_block(
        hoisted_params,
        existing_mod_params=mod.params if code_blocks is None else None,
        x=header_x,
        y=header_y,
    )
    if param_block is not None:
        lines.append(param_block)
    return "\n".join(lines) + "\n", sheet
