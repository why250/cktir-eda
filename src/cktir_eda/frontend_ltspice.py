"""LTspice (.asc) native schematic frontend plugin for CktIR (cktir.frontends)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from cktir.model import Design, Device, Instance, Module, Port

from ._frontend_io import PointDSU, write_design_to_ckt_json
from .backends_eda import LTspiceBackend

_INV_SYM_MAP: dict[str, str] = {v: k for k, v in LTspiceBackend._SYM_MAP.items()}
_IOPIN_TO_DIR: dict[str, str] = {"In": "in", "Out": "out", "BiDir": "inout"}


def _apply_ltspice_orient(dx: int, dy: int, orient: str) -> tuple[int, int]:
    """Transform an R0 pin offset (dx, dy) under LTspice R0/R90/R180/R270/M0/M90/M180/M270."""
    o = orient.upper()
    if o.startswith("M"):
        dx = -dx
        o = "R" + o[1:]
    if o == "R90":
        return -dy, dx
    if o == "R180":
        return -dx, -dy
    if o == "R270":
        return dy, -dx
    return dx, dy


def _infer_kind_from_sym(sym: str) -> str:
    base = sym.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if base in _INV_SYM_MAP:
        return _INV_SYM_MAP[base]
    for pat, kind in (
        ("vswitch", "vswitch"), ("bsrc", "bsrc"),
        ("pmos", "pmos"), ("pfet", "pmos"), ("nmos", "nmos"), ("nfet", "nmos"),
        ("pnp", "pnp"), ("npn", "npn"), ("voltage", "vsrc"), ("current", "isrc"),
        ("diode", "diode"), ("ind", "ind"), ("cap", "cap"), ("res", "res"),
    ):
        if pat in base:
            return kind
    return "res"


_MUTUAL_RE = re.compile(r"^([Kk][A-Za-z0-9_]+)\s+([A-Za-z0-9_]+)\s+([A-Za-z0-9_]+)\s+([^\s]+)$")


def _parse_ltspice_val_params(kind: str, val_s: str, val2_s: str) -> tuple[str | None, dict[str, str]]:
    params: dict[str, str] = {}
    if kind in ("nmos", "pmos"):
        for k, v in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s]+)", f"{val_s} {val2_s}"):
            kl = k.lower()
            if kl in ("w", "l", "m", "nf", "md"):
                params[kl] = v
        return None, params
    if kind == "bsrc":
        m = re.match(r"^\s*([VIvi])\s*=\s*(.+)$", val_s.strip())
        if m:
            return None, {m.group(1).lower(): m.group(2).strip()}
        return (val_s.strip() or None), params
    if kind in ("res", "cap", "ind", "diode", "vswitch"):
        rest: list[str] = []
        for tok in val_s.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                if k.strip() and v.strip():
                    params[k.strip().lower()] = v.strip()
                    continue
            rest.append(tok)
        val_out = " ".join(rest).strip()
        return (val_out if val_out else None), params
    val = val_s.strip() or None
    return val, params


def _extract_ltspice_module(path: Path, mod_name: str, loaded: dict[str, Module]) -> Module:
    dsu = PointDSU()
    wire_segs: list[tuple[tuple[int, int], tuple[int, int]]] = []
    flag_at: dict[tuple[int, int], list[str]] = {}
    iopin_at: dict[tuple[int, int], str] = {}
    directives: list[str] = []
    raw_syms: list[dict[str, Any]] = []
    cur_sym: dict[str, Any] | None = None

    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        cmd = parts[0]
        if cmd == "WIRE" and len(parts) >= 5:
            p1, p2 = (int(parts[1]), int(parts[2])), (int(parts[3]), int(parts[4]))
            dsu.union(p1, p2)
            wire_segs.append((p1, p2))
            cur_sym = None
        elif cmd == "FLAG" and len(parts) >= 4:
            pt = (int(parts[1]), int(parts[2]))
            dsu.find(pt)
            flag_at.setdefault(pt, []).append(parts[3])
            cur_sym = None
        elif cmd == "IOPIN" and len(parts) >= 4:
            pt = (int(parts[1]), int(parts[2]))
            iopin_at[pt] = _IOPIN_TO_DIR.get(parts[3], "inout")
        elif cmd == "SYMBOL" and len(parts) >= 5:
            cur_sym = {"sym": parts[1], "x": int(parts[2]), "y": int(parts[3]), "orient": parts[4], "attrs": {}}
            raw_syms.append(cur_sym)
        elif cmd == "SYMATTR" and cur_sym is not None and len(parts) >= 3:
            cur_sym["attrs"][parts[1]] = line.split(None, 2)[2].strip()
        elif cmd == "TEXT" and "!" in line:
            directives.append(line.split("!", 1)[1].strip())
            cur_sym = None

    pin_pts: set[tuple[int, int]] = set()
    resolved_syms: list[tuple[dict[str, Any], str, dict[str, tuple[int, int]], bool]] = []
    for sym_rec in raw_syms:
        sym = sym_rec["sym"]
        sub_asc = path.parent / f"{sym}.asc"
        if sub_asc.is_file():
            if sym not in loaded:
                loaded[sym] = _extract_ltspice_module(sub_asc, sym, loaded)
            sub_mod = loaded[sym]
            offsets = {
                pname: (160 if pname.upper().startswith(("OUT", "VO", "Y")) else 0, 16 + idx * 32)
                for idx, pname in enumerate(sub_mod.ports)
            }
            resolved_syms.append((sym_rec, sym, offsets, True))
        else:
            kind = _infer_kind_from_sym(sym)
            default_sym = LTspiceBackend._SYM_MAP.get(kind, "res")
            offsets = LTspiceBackend._PIN_OFFSETS.get(sym) or LTspiceBackend._PIN_OFFSETS.get(default_sym, {"P": (16, 0), "N": (16, 64)})
            resolved_syms.append((sym_rec, kind, offsets, False))
        ox, oy, orient = sym_rec["x"], sym_rec["y"], sym_rec["orient"]
        for dx, dy in offsets.values():
            tx, ty = _apply_ltspice_orient(dx, dy, orient)
            pt = (ox + tx, oy + ty)
            dsu.find(pt)
            pin_pts.add(pt)

    all_pts = pin_pts | set(flag_at.keys()) | {p for seg in wire_segs for p in seg}
    for (x1, y1), (x2, y2) in wire_segs:
        lo_x, hi_x = (x1, x2) if x1 <= x2 else (x2, x1)
        lo_y, hi_y = (y1, y2) if y1 <= y2 else (y2, y1)
        for px, py in all_pts:
            if (x1 == x2 == px and lo_y <= py <= hi_y) or (y1 == y2 == py and lo_x <= px <= hi_x):
                dsu.union((x1, y1), (px, py))

    by_flag: dict[str, list[tuple[int, int]]] = {}
    port_dirs: dict[str, str] = {}
    for pt, labs in flag_at.items():
        for lab in labs:
            by_flag.setdefault(lab, []).append(pt)
            if pt in iopin_at:
                port_dirs[lab] = iopin_at[pt]
    for pts in by_flag.values():
        for pt in pts[1:]:
            dsu.union(pts[0], pt)

    root_to_net: dict[tuple[int, int], str] = {}
    for pt, labs in flag_at.items():
        r = dsu.find(pt)
        if r not in root_to_net and labs:
            root_to_net[r] = labs[0]

    anon = 0

    def _net_at(pt: tuple[int, int]) -> str:
        nonlocal anon
        r = dsu.find(pt)
        if r not in root_to_net:
            anon += 1
            root_to_net[r] = f"N_LT_{anon}"
        return root_to_net[r]

    devices: dict[str, Device] = {}
    instances: dict[str, Instance] = {}
    for sym_rec, kind_or_sub, offsets, is_inst in resolved_syms:
        ox, oy, orient, attrs = sym_rec["x"], sym_rec["y"], sym_rec["orient"], sym_rec["attrs"]
        ref = attrs.get("InstName", f"U{len(devices) + len(instances)}")
        pins = {
            pname: _net_at((ox + _apply_ltspice_orient(dx, dy, orient)[0], oy + _apply_ltspice_orient(dx, dy, orient)[1]))
            for pname, (dx, dy) in offsets.items()
        }
        if is_inst:
            instances[ref] = Instance(name=ref, module_name=kind_or_sub, pin_bindings=pins)
            continue
        kind = kind_or_sub
        val_s, val2_s = attrs.get("Value", ""), attrs.get("Value2", "")
        val, params = _parse_ltspice_val_params(kind, val_s, val2_s)
        lt_ext: dict[str, Any] = {}
        if sym_rec["sym"] != LTspiceBackend._SYM_MAP.get(kind):
            lt_ext["symbol"] = sym_rec["sym"]
        if val2_s:
            lt_ext["spice_model"] = val2_s
        devices[ref] = Device(
            ref=ref, kind=kind, variant="svt" if kind in ("nmos", "pmos") else "",
            pins=pins, value=val, params=params,
            extensions={"ltspice": lt_ext} if lt_ext else {},
        )

    rem_directives: list[str] = []
    for dline in directives:
        m_mut = _MUTUAL_RE.match(dline.strip())
        if m_mut:
            kref, l1, l2, kval = m_mut.groups()
            devices[kref] = Device(ref=kref, kind="mutual", variant="", pins={}, value=kval, params={"l1": l1, "l2": l2})
        else:
            rem_directives.append(dline)

    ports = {pname: Port(name=pname, direction=pdir) for pname, pdir in sorted(port_dirs.items())}
    mod_ext = {"ltspice": {"directives": rem_directives}} if rem_directives else {}
    return Module(
        name=mod_name, kind="module", ports=ports, devices=devices, instances=instances,
        extensions=mod_ext, source_path=path,
    )


class LTspiceFrontend:
    """Import native LTspice .asc schematics into canonical .ckt.json."""

    name = "ltspice"
    extensions: tuple[str, ...] = (".asc",)

    def can_import(self, path: Path) -> bool:
        p = Path(path)
        if p.suffix.lower() != ".asc":
            return False
        if not p.exists():
            return True
        return p.is_file() and p.read_text(encoding="utf-8", errors="ignore").lstrip().startswith("Version 4")

    def import_project(
        self, path: Path, out_dir: Path, *, pdk: str | None = None, **kwargs: Any,
    ) -> list[Path]:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"LTspice schematic not found: '{p}'.")
        mod_name = str(kwargs.get("module_name") or p.stem)
        loaded: dict[str, Module] = {}
        root = _extract_ltspice_module(p, mod_name, loaded)
        loaded[mod_name] = root
        design = Design(root=root, modules=loaded)
        return write_design_to_ckt_json(design, Path(out_dir))


__all__ = ["LTspiceFrontend"]
