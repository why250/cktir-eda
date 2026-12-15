"""KiCad (.kicad_sch and S-expression .net) frontend plugin for CktIR (cktir.frontends)."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from cktir.model import Design, Device, Instance, Module, Port

from ._frontend_io import PointDSU, write_design_to_ckt_json
from .backends_eda import KiCadBackend

_INV_LIB_MAP: dict[str, str] = {v: k for k, v in KiCadBackend._LIB_MAP.items()}
_SHAPE_TO_DIR: dict[str, str] = {"input": "in", "output": "out", "bidirectional": "inout", "passive": "inout"}


def _parse_sexpr(text: str) -> list[Any]:
    """Iterative balanced S-expression parser for KiCad .kicad_sch and .net files."""
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|\(|\)|[^\s()]+', text)
    root: list[Any] = []
    stack: list[list[Any]] = [root]
    for tok in tokens:
        if tok == "(":
            node: list[Any] = []
            stack[-1].append(node)
            stack.append(node)
        elif tok == ")":
            if len(stack) > 1:
                stack.pop()
        elif tok.startswith('"') and tok.endswith('"'):
            stack[-1].append(tok[1:-1].replace('\\"', '"').replace("\\\\", "\\"))
        else:
            stack[-1].append(tok)
    return root[0] if root else []


def _find_child(node: list[Any], tag: str) -> list[Any] | None:
    for item in node[1:]:
        if isinstance(item, list) and item and item[0] == tag:
            return item
    return None


def _iter_children(node: list[Any], tag: str) -> list[list[Any]]:
    return [item for item in node[1:] if isinstance(item, list) and item and item[0] == tag]


def _infer_kind_from_lib_id(lib_id: str) -> str:
    if lib_id in _INV_LIB_MAP:
        return _INV_LIB_MAP[lib_id]
    low = lib_id.lower()
    for pat, kind in (
        ("pmos", "pmos"), ("pfet", "pmos"), ("nmos", "nmos"), ("nfet", "nmos"),
        ("vswitch", "vswitch"), ("switch", "vswitch"), (":bv", "bsrc"), (":bi", "bsrc"), ("bsrc", "bsrc"),
        ("simulation_spice:k", "mutual"),
        ("pnp", "pnp"), ("npn", "npn"), ("vdc", "vsrc"), ("vsrc", "vsrc"),
        ("idc", "isrc"), ("isrc", "isrc"), ("diode", "diode"), (":d", "diode"),
        ("ind", "ind"), (":l", "ind"), ("cap", "cap"), (":c", "cap"), ("res", "res"), (":r", "res"),
    ):
        if pat in low:
            return kind
    return "res"


def _pt_key(x: float, y: float) -> tuple[int, int]:
    return (int(round(x * 100)), int(round(y * 100)))


def _rot_mm(dx: float, dy: float, deg: float) -> tuple[float, float]:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return dx * c - dy * s, dx * s + dy * c


_MUTUAL_RE = re.compile(r"^([Kk][A-Za-z0-9_]+)\s+([A-Za-z0-9_]+)\s+([A-Za-z0-9_]+)\s+([^\s]+)$")


def _parse_dev_val_params(kind: str, val: str) -> tuple[str | None, dict[str, str]]:
    params: dict[str, str] = {}
    if kind in ("nmos", "pmos"):
        parts = val.split()
        if parts and "/" in parts[0]:
            w, l_val = parts[0].split("/", 1)
            if w and w != "?":
                params["w"] = w.strip()
            if l_val and l_val != "?":
                params["l"] = l_val.strip()
        for tok in parts[1:] if (parts and "/" in parts[0]) else parts:
            if "=" in tok:
                k, v = tok.split("=", 1)
                kl = k.strip().lower()
                if kl in ("w", "l", "m", "nf", "md") and v.strip():
                    params[kl] = v.strip()
        return None, params
    if kind == "bsrc":
        m = re.match(r"^\s*([VIvi])\s*=\s*(.+)$", val.strip())
        if m:
            return None, {m.group(1).lower(): m.group(2).strip()}
        return (val.strip() or None), params
    if kind in ("res", "cap", "ind", "diode", "vswitch", "mutual"):
        rest: list[str] = []
        for tok in val.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                if k.strip() and v.strip():
                    params[k.strip().lower()] = v.strip()
                    continue
            rest.append(tok)
        val_out = " ".join(rest).strip()
        return (val_out if val_out else None), params
    return (val if val else None), params


def _extract_kicad_sch_module(path: Path, mod_name: str, loaded: dict[str, Module]) -> Module:
    tree = _parse_sexpr(path.read_text(encoding="utf-8"))
    dsu = PointDSU()
    wire_segs: list[tuple[tuple[int, int], tuple[int, int]]] = []
    label_at: dict[tuple[int, int], list[str]] = {}
    port_dirs: dict[str, str] = {}

    for wire in _iter_children(tree, "wire"):
        pts = _find_child(wire, "pts")
        if pts is None:
            continue
        xys = _iter_children(pts, "xy")
        if len(xys) >= 2:
            p1 = _pt_key(float(xys[0][1]), float(xys[0][2]))
            p2 = _pt_key(float(xys[1][1]), float(xys[1][2]))
            dsu.union(p1, p2)
            wire_segs.append((p1, p2))

    for tag in ("label", "global_label", "hierarchical_label"):
        for lbl in _iter_children(tree, tag):
            if len(lbl) < 2:
                continue
            net_name = str(lbl[1])
            at = _find_child(lbl, "at")
            if at is None or len(at) < 3:
                continue
            pt = _pt_key(float(at[1]), float(at[2]))
            dsu.find(pt)
            label_at.setdefault(pt, []).append(net_name)
            if tag in ("global_label", "hierarchical_label"):
                sh = _find_child(lbl, "shape")
                port_dirs[net_name] = _SHAPE_TO_DIR.get(str(sh[1]) if sh and len(sh) > 1 else "bidirectional", "inout")

    raw_syms: list[tuple[str, str, str, str, float, float, float, dict[str, tuple[float, float]]]] = []
    pin_pts: set[tuple[int, int]] = set()
    for sym in _iter_children(tree, "symbol"):
        lib_node = _find_child(sym, "lib_id")
        at = _find_child(sym, "at")
        if lib_node is None or at is None or len(at) < 3:
            continue
        lib_id = str(lib_node[1])
        kind = _infer_kind_from_lib_id(lib_id)
        x, y = float(at[1]), float(at[2])
        ang = float(at[3]) if len(at) > 3 else 0.0
        props = {str(p[1]): str(p[2]) for p in _iter_children(sym, "property") if len(p) >= 3}
        ref = props.get("Reference", f"U{len(raw_syms)}")
        val = props.get("Value", "")
        fp = props.get("Footprint", "")
        default_lib = KiCadBackend._LIB_MAP.get(kind, "Device:R")
        offsets = KiCadBackend._PIN_OFFSETS_MM.get(lib_id) or KiCadBackend._PIN_OFFSETS_MM.get(default_lib, {"P": (0.0, -3.81), "N": (0.0, 3.81)})
        raw_syms.append((ref, kind, lib_id, f"{val}\x00{fp}", x, y, ang, offsets))
        for dx, dy in offsets.values():
            rx, ry = _rot_mm(dx, dy, ang)
            pt = _pt_key(x + rx, y + ry)
            dsu.find(pt)
            pin_pts.add(pt)

    raw_sheets: list[tuple[str, str, list[tuple[str, tuple[int, int]]]]] = []
    for sh in _iter_children(tree, "sheet"):
        props = {str(p[1]): str(p[2]) for p in _iter_children(sh, "property") if len(p) >= 3}
        sname = props.get("Sheetname", f"X{len(raw_sheets)}")
        sfile = props.get("Sheetfile", "")
        sub_mod = Path(sfile).stem if sfile else sname
        sh_pins: list[tuple[str, tuple[int, int]]] = []
        for pin in _iter_children(sh, "pin"):
            at = _find_child(pin, "at")
            if len(pin) >= 2 and at is not None and len(at) >= 3:
                pt = _pt_key(float(at[1]), float(at[2]))
                dsu.find(pt)
                pin_pts.add(pt)
                sh_pins.append((str(pin[1]), pt))
        raw_sheets.append((sname, sub_mod, sh_pins))

    all_pts = pin_pts | set(label_at.keys()) | {p for seg in wire_segs for p in seg}
    for (x1, y1), (x2, y2) in wire_segs:
        lo_x, hi_x = (x1, x2) if x1 <= x2 else (x2, x1)
        lo_y, hi_y = (y1, y2) if y1 <= y2 else (y2, y1)
        for px, py in all_pts:
            if (x1 == x2 == px and lo_y <= py <= hi_y) or (y1 == y2 == py and lo_x <= px <= hi_x):
                dsu.union((x1, y1), (px, py))

    by_label: dict[str, list[tuple[int, int]]] = {}
    for pt, labs in label_at.items():
        for lab in labs:
            by_label.setdefault(lab, []).append(pt)
    for pts in by_label.values():
        for pt in pts[1:]:
            dsu.union(pts[0], pt)

    root_to_net: dict[tuple[int, int], str] = {}
    for pt, labs in label_at.items():
        r = dsu.find(pt)
        if r not in root_to_net and labs:
            root_to_net[r] = labs[0]

    anon = 0

    def _net_at(pt: tuple[int, int]) -> str:
        nonlocal anon
        r = dsu.find(pt)
        if r not in root_to_net:
            anon += 1
            root_to_net[r] = f"N_KICAD_{anon}"
        return root_to_net[r]

    devices: dict[str, Device] = {}
    for ref, kind, lib_id, val_fp, x, y, ang, offsets in raw_syms:
        val_s, fp = val_fp.split("\x00", 1)
        pins = {pname: _net_at(_pt_key(x + _rot_mm(dx, dy, ang)[0], y + _rot_mm(dx, dy, ang)[1])) for pname, (dx, dy) in offsets.items()}
        val, params = _parse_dev_val_params(kind, val_s)
        k_ext: dict[str, Any] = {}
        if lib_id != KiCadBackend._LIB_MAP.get(kind):
            k_ext["lib_id"] = lib_id
        if fp:
            k_ext["footprint"] = fp
        devices[ref] = Device(
            ref=ref, kind=kind, variant="svt" if kind in ("nmos", "pmos") else "",
            pins=pins, value=val, params=params,
            extensions={"kicad": k_ext} if k_ext else {},
        )

    for txt in _iter_children(tree, "text"):
        if len(txt) < 2:
            continue
        m_mut = _MUTUAL_RE.match(str(txt[1]).strip())
        if m_mut:
            kref, l1, l2, kval = m_mut.groups()
            devices[kref] = Device(ref=kref, kind="mutual", variant="", pins={}, value=kval, params={"l1": l1, "l2": l2})

    instances: dict[str, Instance] = {}
    for sname, sub_mod, sh_pins in raw_sheets:
        instances[sname] = Instance(name=sname, module_name=sub_mod, pin_bindings={p: _net_at(pt) for p, pt in sh_pins})
        sub_path = path.parent / f"{sub_mod}.kicad_sch"
        if sub_mod not in loaded and sub_path.is_file():
            loaded[sub_mod] = _extract_kicad_sch_module(sub_path, sub_mod, loaded)

    ports = {pname: Port(name=pname, direction=pdir) for pname, pdir in sorted(port_dirs.items())}
    return Module(name=mod_name, kind="module", ports=ports, devices=devices, instances=instances, source_path=path)


def _extract_kicad_net_design(path: Path, mod_name: str) -> Design:
    tree = _parse_sexpr(path.read_text(encoding="utf-8"))
    port_dirs: dict[str, str] = {}
    design_node = _find_child(tree, "design")
    if design_node is not None:
        for sh in _iter_children(design_node, "sheet"):
            tb = _find_child(sh, "title_block")
            if tb is None:
                continue
            for cmt in _iter_children(tb, "comment"):
                vnode = _find_child(cmt, "value")
                if vnode and len(vnode) > 1 and str(vnode[1]).startswith("cktir_ports="):
                    for tok in str(vnode[1])[len("cktir_ports="):].split(","):
                        if ":" in tok:
                            pn, pd = tok.split(":", 1)
                            if pn:
                                port_dirs[pn] = pd

    dev_pins: dict[str, dict[str, str]] = {}
    nets_node = _find_child(tree, "nets")
    if nets_node is not None:
        for net in _iter_children(nets_node, "net"):
            nname_node = _find_child(net, "name")
            if nname_node is None or len(nname_node) < 2:
                continue
            net_name = str(nname_node[1])
            for nd in _iter_children(net, "node"):
                rn, pn = _find_child(nd, "ref"), _find_child(nd, "pin")
                if rn and pn and len(rn) > 1 and len(pn) > 1:
                    dev_pins.setdefault(str(rn[1]), {})[str(pn[1])] = net_name

    devices: dict[str, Device] = {}
    comps_node = _find_child(tree, "components")
    if comps_node is not None:
        for comp in _iter_children(comps_node, "comp"):
            rn = _find_child(comp, "ref")
            if rn is None or len(rn) < 2:
                continue
            ref = str(rn[1])
            vn = _find_child(comp, "value")
            val_s = str(vn[1]) if vn and len(vn) > 1 else ""
            fpn = _find_child(comp, "footprint")
            fp = str(fpn[1]) if fpn and len(fpn) > 1 else ""
            ls = _find_child(comp, "libsource")
            lib_n = _find_child(ls, "lib") if ls else None
            part_n = _find_child(ls, "part") if ls else None
            lib_id = f"{lib_n[1]}:{part_n[1]}" if (lib_n and part_n and len(lib_n) > 1 and len(part_n) > 1) else "Device:R"
            kind = _infer_kind_from_lib_id(lib_id)
            val, params = _parse_dev_val_params(kind, val_s)
            k_ext: dict[str, Any] = {}
            if lib_id != KiCadBackend._LIB_MAP.get(kind):
                k_ext["lib_id"] = lib_id
            if fp:
                k_ext["footprint"] = fp
            devices[ref] = Device(
                ref=ref, kind=kind, variant="svt" if kind in ("nmos", "pmos") else "",
                pins=dev_pins.get(ref, {}), value=val, params=params,
                extensions={"kicad": k_ext} if k_ext else {},
            )

    ports = {pname: Port(name=pname, direction=pdir) for pname, pdir in sorted(port_dirs.items())}
    root = Module(name=mod_name, kind="module", ports=ports, devices=devices, source_path=path)
    return Design(root=root, modules={mod_name: root})


class KiCadFrontend:
    """Import KiCad .kicad_sch schematics and S-expression .net netlists into canonical .ckt.json."""

    name = "kicad"
    extensions: tuple[str, ...] = (".kicad_sch", ".net")

    def can_import(self, path: Path) -> bool:
        p = Path(path)
        suf = p.suffix.lower()
        if suf == ".kicad_sch":
            if not p.exists():
                return True
            return p.is_file() and p.read_text(encoding="utf-8", errors="ignore").lstrip().startswith("(kicad_sch")
        if suf == ".net" and p.is_file():
            return p.read_text(encoding="utf-8", errors="ignore").lstrip().startswith("(export ")
        return False

    def import_project(
        self, path: Path, out_dir: Path, *, pdk: str | None = None, **kwargs: Any,
    ) -> list[Path]:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"KiCad file not found: '{p}'.")
        mod_name = str(kwargs.get("module_name") or p.stem)
        if p.suffix.lower() == ".net":
            design = _extract_kicad_net_design(p, mod_name)
        else:
            loaded: dict[str, Module] = {}
            root = _extract_kicad_sch_module(p, mod_name, loaded)
            loaded[mod_name] = root
            design = Design(root=root, modules=loaded)
        return write_design_to_ckt_json(design, Path(out_dir))


__all__ = ["KiCadFrontend"]
