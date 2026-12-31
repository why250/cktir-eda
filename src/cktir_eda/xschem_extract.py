"""Xschem .sch geometry re-extraction (generic, PDK, K/S/B, hierarchical) and 1-WL SVS verification."""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from cktir.model import Design, Device, Instance, Module, Port
from cktir.svs import SvsResult, check_svs

from .xschem_params import (
    _HOISTED_NAME_RE,
    expand_hoisted_param_ref,
    parse_spice_param_bindings,
)
from .xschem_pdk import _EXTRA_SPICE_PARAMS, _GENERIC_SYM_MAP, infer_kind_and_pins_from_sym, sky130_micron_to_si
from .xschem_sym import parse_xschem_sym_pins


def _si_meters(val: str) -> float | None:
    from .xschem_pdk import _parse_si_number
    return _parse_si_number(val)


_IHP_POLY_BODY_RE = re.compile(
    r"^(?P<ref>\S+)\s+(?P<p>\S+)\s+(?P<n>\S+)\s+(?P<body>\S+)\s+(?P<model>rppd|rhigh|rsil)\b(?P<rest>.*)$",
    re.IGNORECASE,
)


def prepare_native_xschem_spice(text: str) -> str:
    """Rewrite native IHP Xschem SPICE so `$SUB` body pins and `**.subckt` survive import.

    `cap_rfcmim` is rewritten to `rfcmim` only for CktIR import: `import_spice_pdk`
    currently recognizes `rfcmim`, while native ngspice needs the PDK name `cap_rfcmim`.
    """
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.replace("**.subckt", ".subckt").replace("**.ends", ".ends").replace(" cap_rfcmim", " rfcmim")
        stripped = line.lstrip()
        if stripped.startswith(("*", ".")):
            out.append(line)
            continue
        matched = _IHP_POLY_BODY_RE.match(stripped)
        if matched and "$SUB=" not in stripped and "$sub=" not in stripped:
            rest = matched.group("rest")
            line = (
                f"{matched.group('ref')} {matched.group('p')} {matched.group('n')} "
                f"{matched.group('model')}{rest} $SUB={matched.group('body')}"
            )
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def _norm_design_for_xschem_svs(design: Design, *, native_lvs: bool = False) -> Design:
    from .xschem_inline import inline_single_device_wrappers
    design, _ = inline_single_device_wrappers(design)
    """Normalize optional passive B/SUB pins, Xschem W/L casing, default m/nf=1, and bsrc exprs for SVS."""
    norm_modules: dict[str, Module] = {}
    for mname, mod in design.modules.items():
        hoisted_mod = {
            k: v.strip().strip("'\"")
            for k, v in mod.params.items()
            if _HOISTED_NAME_RE.fullmatch(k)
        }
        norm_devs = {}
        for dref, dev in mod.devices.items():
            pins = {k: v for k, v in dev.pins.items() if k not in ("B", "SUB")} if dev.kind in ("res", "cap", "ind") else dev.pins
            np: dict[str, str] = {}
            val = expand_hoisted_param_ref(dev.value, hoisted_mod) if (dev.value is not None and hoisted_mod) else dev.value
            for k, raw_v in dev.params.items():
                v = expand_hoisted_param_ref(raw_v, hoisted_mod) if hoisted_mod else raw_v
                kl = k.lower() if k in ("W", "L", "MF", "VM") else k
                if kl in ("mf", "vm") and dev.kind in ("cap", "res"):
                    kl = "m"
                if kl in ("nf", "m", "mult") and v == "1":
                    continue
                if dev.kind == "bsrc" and val is None and k in ("V", "I"):
                    val = f"{k}={v.strip(chr(34))}"
                    continue
                np[kl] = v
            if np.get("md", "").lower().startswith("sky130_fd_pr__"):
                for gk in ("w", "l"):
                    if gk in np:
                        np[gk] = sky130_micron_to_si(np[gk])
            if dev.kind == "res" and np.get("md", "").startswith("sky130_fd_pr__res_high_po_"):
                np.pop("w", None)
            md_low = np.get("md", "").lower()
            if dev.kind == "res" and not md_low and ("$SUB" in np or "$sub" in np) and "w" in np and "l" in np:
                np["md"] = "rppd"
                md_low = "rppd"
            if dev.kind == "res" and md_low in {"rppd", "rhigh", "rsil"}:
                val = None
                body_net = str(dev.pins.get("SUB") or dev.pins.get("B") or np.get("body") or "").strip()
                if body_net and "$SUB" not in np and "$sub" not in np:
                    np["$SUB"] = body_net
                np.pop("body", None)
            if dev.kind == "res" and md_low in {"ntap1", "ptap1"}:
                val = None
                if ("A" not in np or "P" not in np) and "w" in np and "l" in np:
                    w_m = _si_meters(np["w"])
                    l_m = _si_meters(np["l"])
                    if w_m and l_m:
                        np["A"] = f"{w_m * l_m:.6e}"
                        np["P"] = f"{2.0 * (w_m + l_m):.6e}"
                np.pop("w", None)
                np.pop("l", None)
            if dev.kind == "cap" and "svaricap" in md_low:
                np.pop("body", None)
                np.pop("$SUB", None)
                np.pop("$sub", None)
            if dev.kind == "cap" and md_low == "rfcmim":
                np["md"] = "cap_rfcmim"
                md_low = "cap_rfcmim"
            if dev.kind == "cap" and md_low == "cmim":
                np["md"] = "cap_cmim"
                md_low = "cap_cmim"
            if native_lvs:
                np.pop("mm_ok", None)
                if dev.kind == "res" and md_low in {"ntap1", "ptap1"}:
                    np.pop("R", None)
                    np.pop("r", None)
            if native_lvs and dev.kind in ("nmos", "pmos"):
                for pk in ("ad", "as", "pd", "ps", "nrd", "nrs", "sa", "sb", "sd"):
                    np.pop(pk, None)
            norm_devs[dref] = replace(dev, pins=pins, value=val, params=np)
        norm_insts = (
            {
                iname: replace(
                    inst,
                    param_bindings={pk: expand_hoisted_param_ref(pv, hoisted_mod) for pk, pv in inst.param_bindings.items()},
                )
                for iname, inst in mod.instances.items()
            }
            if hoisted_mod
            else mod.instances
        )
        clean_mod_params = {k: v for k, v in mod.params.items() if k not in hoisted_mod} if hoisted_mod else mod.params
        norm_modules[mname] = replace(mod, params=clean_mod_params, devices=norm_devs, instances=norm_insts)
    return replace(design, root=norm_modules[design.root.name], modules=norm_modules)


_BARE_PORT_SYMS: frozenset[str] = frozenset({"ipin.sym", "opin.sym", "iopin.sym"})
_NET_LABEL_SYMS: frozenset[str] = frozenset({"lab_pin.sym", "lab_wire.sym", "vdd.sym", "gnd.sym", "cktir_vdd.sym", "cktir_gnd.sym"})
_SKIP_META_SYMS: frozenset[str] = frozenset({
    "code.sym", "code_shown.sym", "simulator_commands.sym", "simulator_commands_shown.sym",
    "title.sym", "launcher.sym", "noconn.sym", "annotate_fet_params.sym",
})
_PRIM_K_TYPES: frozenset[str] = frozenset({"res", "cap", "ind", "diode", "nmos", "pmos", "npn", "pnp", "vsource", "isource"})


def iter_xschem_statements(text: str) -> list[str]:
    """Split an Xschem .sch/.sym file into logical statements, joining multi-line braced blocks."""
    stmts: list[str] = []
    buf: list[str] = []
    depth = 0
    escaped = False
    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\":
            buf.append(ch)
            escaped = True
            continue
        if ch == "{":
            depth += 1
            buf.append(ch)
        elif ch == "}":
            if depth > 0:
                depth -= 1
            buf.append(ch)
        elif ch == "\n" and depth == 0:
            line = "".join(buf).strip()
            if line:
                stmts.append(line)
            buf.clear()
        elif ch in ("\r", "\n"):
            buf.append(" ")
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def _find_project_root(start: Path) -> Path:
    cur = start
    for _ in range(4):
        if (cur / "xschemrc").is_file() or (cur / ".xschemrc").is_file() or (cur / ".git").exists():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return start


def _resolve_sym_file(sym: str, schematic: Path) -> Path | None:
    if not sym.endswith(".sym"):
        return None
    rel = Path(sym)
    if rel.is_absolute() and rel.is_file():
        return rel
    cur = schematic.parent
    for _ in range(5):
        cand = cur / rel
        if cand.is_file():
            return cand
        if cur.parent == cur:
            break
        cur = cur.parent
    root = _find_project_root(schematic.parent)
    skip_dirs = {"simulations", "simulation", "lvs", "pex", "runs", ".git"}
    hits = [
        p for p in sorted(root.rglob(rel.name))
        if not any(part.lower() in skip_dirs for part in p.relative_to(root).parts[:-1])
    ]
    if hits:
        return hits[0]
    from .xschem_libcells import is_ihp_stdcell_name, resolve_ihp_stdcell_sym_file

    stem = rel.stem
    if is_ihp_stdcell_name(stem):
        return resolve_ihp_stdcell_sym_file(stem)
    return None


def _resolve_sub_sch_file(sub_name: str, sym_file: Path | None, schematic: Path) -> Path | None:
    if sym_file is not None and sym_file.with_suffix(".sch").is_file():
        return sym_file.with_suffix(".sch")
    cand = schematic.parent / f"{sub_name}.sch"
    if cand.is_file():
        return cand
    root = _find_project_root(schematic.parent)
    skip_dirs = {"simulations", "simulation", "lvs", "pex", "runs", ".git"}
    hits = [
        p for p in sorted(root.rglob(f"{sub_name}.sch"))
        if not any(part.lower() in skip_dirs for part in p.relative_to(root).parts[:-1])
    ]
    return hits[0] if hits else None


def _parse_sym_k_attrs(sym_file: Path) -> dict[str, str]:
    kv_re = re.compile(r'([$A-Za-z_][A-Za-z0-9_$]*)=("(?:\\.|[^"])*"|[^\s]+)')
    for stmt in iter_xschem_statements(sym_file.read_text(encoding="utf-8", errors="ignore")):
        if stmt.startswith("K ") and "{" in stmt and stmt.endswith("}"):
            inner = stmt[stmt.find("{") + 1 : -1]
            return {k: v.strip('"') for k, v in kv_re.findall(inner)}
    return {}


def _extract_xschem_module(
    schematic: Path, module_name: str, *, module_params: dict[str, str] | None = None,
    loaded_modules: dict[str, Module] | None = None,
) -> Module:
    """Parse a single Xschem .sch file (devices + hierarchical subcircuit instances) into a Module."""
    from .backend_xschem import _ALL_PORT_SYMS, _XSCHEM_D4_ROT_MIR, apply_d4

    inv_rot_mir = {v: k for k, v in _XSCHEM_D4_ROT_MIR.items()}
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def _find(pt: tuple[int, int]) -> tuple[int, int]:
        parent.setdefault(pt, pt)
        while parent[pt] != pt:
            parent[pt] = parent[parent[pt]]
            pt = parent[pt]
        return pt

    def _union(a: tuple[int, int], b: tuple[int, int]) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    comp_re = re.compile(r"^C\s+\{([^}]+)\}\s+(-?\d+)\s+(-?\d+)\s+(\d+)\s+(\d+)\s+\{(.*)\}\s*$")
    wire_re = re.compile(r"^N\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+\{(.*)\}\s*$")
    kv_re = re.compile(r'([$A-Za-z_][A-Za-z0-9_$]*)=("(?:\\.|[^"])*"|[^\s]+)')

    def _unescape_attr(v: str) -> str:
        if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
            v = v[1:-1]
        return v.replace("\\{", "{").replace("\\}", "}").replace('\\"', '"').replace("\\\\", "\\")

    def _parse_attrs(raw_s: str) -> dict[str, str]:
        return {k: _unescape_attr(v) for k, v in kv_re.findall(raw_s)}

    k_block_re = re.compile(r"^K\s+\{(.*)\}\s*$")
    parsed_mod_params: dict[str, str] = {}
    hoisted_mod_params: dict[str, str] = {}
    lab_pin_at: dict[tuple[int, int], list[str]] = {}
    port_pin_labels: set[str] = set()
    wire_lab_at: dict[tuple[int, int], list[str]] = {}
    raw_devs: list[tuple[str, str, dict[str, tuple[float, float]], int, int, str, dict[str, str]]] = []
    raw_insts: list[tuple[str, dict[str, tuple[float, float]], int, int, str, dict[str, str], Path | None]] = []
    wire_segments: list[tuple[tuple[int, int], tuple[int, int], str]] = []

    for s in iter_xschem_statements(schematic.read_text(encoding="utf-8", errors="ignore")):
        if mk := k_block_re.match(s):
            k_attrs = _parse_attrs(mk.group(1))
            if "cktir_params" in k_attrs:
                parsed_mod_params.update(_parse_attrs(k_attrs["cktir_params"]))
            continue
        if mw := wire_re.match(s):
            p1, p2 = (int(mw.group(1)), int(mw.group(2))), (int(mw.group(3)), int(mw.group(4)))
            wlab = _parse_attrs(mw.group(5)).get("lab", "")
            _union(p1, p2)
            wire_segments.append((p1, p2, wlab))
            if wlab:
                wire_lab_at.setdefault(p1, []).append(wlab)
                wire_lab_at.setdefault(p2, []).append(wlab)
            continue
        if mc := comp_re.match(s):
            sym, ox, oy, rot, mir = mc.group(1), int(mc.group(2)), int(mc.group(3)), int(mc.group(4)), int(mc.group(5))
            sym_base = Path(sym).name
            attrs = _parse_attrs(mc.group(6))
            if sym in _ALL_PORT_SYMS or sym_base in _BARE_PORT_SYMS or sym_base in _NET_LABEL_SYMS:
                pt = (ox, oy)
                _find(pt)
                if attrs.get("lab"):
                    lab_pin_at.setdefault(pt, []).append(attrs["lab"])
                    if (sym in _ALL_PORT_SYMS and sym != "devices/lab_pin.sym") or sym_base in _BARE_PORT_SYMS:
                        port_pin_labels.add(attrs["lab"])
            elif sym_base in _SKIP_META_SYMS:
                if sym_base in ("code.sym", "code_shown.sym") and attrs.get("name") in ("CKTIR_MOD_PARAMS", "CKTIR_HOISTED_PARAMS", "CKTIR_PARAMS"):
                    hoisted_mod_params.update(parse_spice_param_bindings(attrs.get("value", ""), hoisted_only=True))
                continue
            elif (
                not sym.startswith(("devices/", "sky130_fd_pr/", "gf180mcu_fd_pr/", "sg13g2_pr/", "cktir_"))
                and (sym_file := _resolve_sym_file(sym, schematic)) is not None
            ):
                sub_pins = parse_xschem_sym_pins(sym_file)
                if not sub_pins:
                    continue
                k_meta = _parse_sym_k_attrs(sym_file)
                k_type = k_meta.get("type", "").lower()
                sub_sch = _resolve_sub_sch_file(sym_file.stem, sym_file, schematic)
                if sub_sch is None and k_type in _PRIM_K_TYPES:
                    dev_kind = {"vsource": "vsrc", "isource": "isrc"}.get(k_type, k_type)
                    if dev_kind in ("res", "cap", "ind") and set(sub_pins) == {"P", "M"}:
                        sub_pins = {"P": sub_pins["P"], "N": sub_pins["M"]}
                    raw_devs.append((sym, dev_kind, sub_pins, ox, oy, inv_rot_mir.get((rot, mir), "R0"), attrs))
                else:
                    raw_insts.append((sym_file.stem, sub_pins, ox, oy, inv_rot_mir.get((rot, mir), "R0"), attrs, sub_sch))
            elif (resolved := infer_kind_and_pins_from_sym(sym, attrs)) is not None:
                kind, pin_offs = resolved
                raw_devs.append((sym, kind, pin_offs, ox, oy, inv_rot_mir.get((rot, mir), "R0"), attrs))

    wire_end_labs: dict[tuple[int, int], set[str]] = {}
    for p1, p2, wlab in wire_segments:
        wire_end_labs.setdefault(p1, set()).add(wlab)
        wire_end_labs.setdefault(p2, set()).add(wlab)

    dev_pin_pts: set[tuple[int, int]] = set()
    for _sym, _kind, pin_offs, ox, oy, orient, _attrs in raw_devs:
        for dx, dy in pin_offs.values():
            tdx, tdy = apply_d4(dx, dy, orient)
            pt = (int(round(ox + tdx)), int(round(oy + tdy)))
            _find(pt)
            dev_pin_pts.add(pt)
    for _sub, sub_pins, ox, oy, orient, _attrs, _sub_sch in raw_insts:
        for dx, dy in sub_pins.values():
            tdx, tdy = apply_d4(dx, dy, orient)
            pt = (int(round(ox + tdx)), int(round(oy + tdy)))
            _find(pt)
            dev_pin_pts.add(pt)

    for (x1, y1), (x2, y2), wlab in wire_segments:
        lo_x, hi_x = (x1, x2) if x1 <= x2 else (x2, x1)
        lo_y, hi_y = (y1, y2) if y1 <= y2 else (y2, y1)
        for pt, pt_labs in wire_end_labs.items():
            px, py = pt
            if ((x1 == x2 == px and lo_y <= py <= hi_y) or (y1 == y2 == py and lo_x <= px <= hi_x)) and (
                (not wlab) or (wlab in pt_labs)
            ):
                _union((x1, y1), pt)
        for pt in dev_pin_pts:
            if pt in wire_end_labs or pt in lab_pin_at:
                continue
            px, py = pt
            if (x1 == x2 == px and lo_y <= py <= hi_y) or (y1 == y2 == py and lo_x <= px <= hi_x):
                _union((x1, y1), pt)

    by_port_label: dict[str, list[tuple[int, int]]] = {}
    for pt, labs in lab_pin_at.items():
        for lab in labs:
            by_port_label.setdefault(lab, []).append(pt)
    for pts in by_port_label.values():
        for pt in pts[1:]:
            _union(pts[0], pt)

    used_nets: set[str] = set()
    root_to_net: dict[tuple[int, int], str] = {}
    for is_wire, src in ((False, lab_pin_at), (True, wire_lab_at)):
        for pt, labs in src.items():
            if not labs:
                continue
            r = _find(pt)
            if r not in root_to_net:
                cand = f"{labs[0]}__split_{len(root_to_net)}" if (is_wire and labs[0] in used_nets) else labs[0]
                root_to_net[r] = cand
                used_nets.add(cand)

    anon_idx = 0

    def _net_at(px: int, py: int) -> str:
        nonlocal anon_idx
        r = _find((px, py))
        if r not in root_to_net:
            anon_idx += 1
            root_to_net[r] = f"N_SCH_{anon_idx}"
        return root_to_net[r]

    _std_attr_keys = frozenset({"name", "model", "w", "W", "l", "L", "nf", "m", "mult", "value", "area", "l1", "l2", "mf", "MF", "VM", "lab", "format"}) | _EXTRA_SPICE_PARAMS
    devices: dict[str, Device] = {}
    for sym, kind, pin_offs, ox, oy, orient, attrs in raw_devs:
        ref = attrs.get("name", f"X{len(devices)}")
        pins = {
            pname: _net_at(int(round(ox + apply_d4(dx, dy, orient)[0])), int(round(oy + apply_d4(dx, dy, orient)[1])))
            for pname, (dx, dy) in pin_offs.items()
        }
        params: dict[str, str] = {}
        val: str | None = None
        if kind in ("nmos", "pmos"):
            if "model" in attrs and attrs["model"] not in ("nmos", "pmos"):
                md_v = attrs["model"]
                if sym.startswith("sky130_fd_pr/") and not md_v.startswith("sky130_fd_pr__"):
                    md_v = f"sky130_fd_pr__{md_v}"
                params["md"] = md_v
            for gk, g_hi in (("w", "W"), ("l", "L")):
                if gk in attrs or g_hi in attrs:
                    gv = attrs.get(gk, attrs.get(g_hi, ""))
                    params[gk] = sky130_micron_to_si(gv) if sym.startswith("sky130_fd_pr/") else gv
            if "nf" in attrs and attrs["nf"] != "1":
                params["nf"] = attrs["nf"]
            m_val = attrs.get("m", attrs.get("mult", "1"))
            if m_val != "1":
                params["m"] = m_val
        elif kind in ("npn", "pnp", "diode", "vswitch"):
            if "model" in attrs and attrs["model"] != kind:
                md_v = attrs["model"]
                if sym.startswith("sky130_fd_pr/") and not md_v.startswith("sky130_fd_pr__"):
                    md_v = f"sky130_fd_pr__{md_v}"
                params["md"] = md_v
            if "area" in attrs:
                params["area"] = attrs["area"]
            for gk in ("w", "l"):
                if gk in attrs or gk.upper() in attrs:
                    params[gk] = attrs.get(gk, attrs.get(gk.upper(), ""))
            if kind in ("npn", "pnp", "diode") and "m" in attrs and attrs["m"] != "1":
                params["m"] = attrs["m"]
        elif kind == "mutual":
            if "l1" in attrs:
                params["l1"] = attrs["l1"]
            if "l2" in attrs:
                params["l2"] = attrs["l2"]
            val = attrs.get("value")
        else:
            if "model" in attrs:
                md_v = attrs["model"]
                if sym.startswith("sky130_fd_pr/") and not md_v.startswith("sky130_fd_pr__"):
                    md_v = f"sky130_fd_pr__{md_v}"
                params["md"] = md_v
            if "value" in attrs:
                raw_v = attrs["value"]
                if kind in ("vsrc", "isrc") and raw_v.lower().startswith(("pulse(", "sin(", "dc ", "ac ")) and any(
                    k in attrs for k in ("v0", "v1", "freq", "dc", "ac")
                ):
                    val = None
                else:
                    val = module_params[raw_v[1:-1]] if (module_params and raw_v.startswith("{") and raw_v.endswith("}") and raw_v[1:-1] in module_params) else raw_v
            for k_lo, k_hi in (("w", "W"), ("l", "L"), ("mf", "MF"), ("vm", "VM")):
                if k_lo in attrs or k_hi in attrs:
                    pv = attrs.get(k_lo, attrs.get(k_hi, ""))
                    params[k_lo] = sky130_micron_to_si(pv) if (sym.startswith("sky130_fd_pr/") and k_lo in ("w", "l")) else pv
            m_val = attrs.get("m", attrs.get("mult", "1"))
            if m_val != "1":
                params["m"] = m_val
        for ek in _EXTRA_SPICE_PARAMS:
            if ek in attrs and ek not in params:
                params[ek] = attrs[ek]
        if "body" in attrs and "$SUB" not in params:
            params["$SUB"] = attrs["body"]
        if hoisted_mod_params:
            if val is not None:
                val = expand_hoisted_param_ref(val, hoisted_mod_params)
            params = {pk: expand_hoisted_param_ref(pv, hoisted_mod_params) for pk, pv in params.items()}
        xschem_ext: dict[str, object] = {}
        if sym != _GENERIC_SYM_MAP.get(kind) and not sym.startswith("cktir_"):
            xschem_ext["symbol"] = sym
        if "format" in attrs and kind not in ("npn", "pnp", "diode"):
            xschem_ext["format"] = attrs["format"]
        extra_attrs = {k: v for k, v in attrs.items() if k not in _std_attr_keys}
        if extra_attrs:
            xschem_ext["attrs"] = extra_attrs
        dev_variant = "svt" if kind in ("nmos", "pmos") else ""
        if kind in ("vsrc", "isrc"):
            raw_v_lo = attrs.get("value", "").lower()
            if raw_v_lo.startswith("pulse(") or ("v0" in attrs and "v1" in attrs):
                dev_variant = "pulse"
            elif raw_v_lo.startswith("sin(") or "freq" in attrs:
                dev_variant = "sin"
        devices[ref] = Device(
            ref=ref, kind=kind, variant=dev_variant,
            pins=pins, value=val, params=params,
            extensions={"xschem": xschem_ext} if xschem_ext else {},
        )

    instances: dict[str, Instance] = {}
    for sub_name, sub_pins, ox, oy, orient, attrs, sub_sch in raw_insts:
        iname = attrs.get("name", f"X{len(instances)}")
        bindings = {
            pname: _net_at(int(round(ox + apply_d4(dx, dy, orient)[0])), int(round(oy + apply_d4(dx, dy, orient)[1])))
            for pname, (dx, dy) in sub_pins.items()
        }
        attr_ci = {key.lower(): val for key, val in attrs.items()}
        for supply in ("VDD", "VSS"):
            if supply in bindings or supply.lower() in {name.lower() for name in bindings}:
                continue
            supply_net = attrs.get(supply) or attr_ci.get(supply.lower())
            if supply_net:
                bindings[supply] = supply_net
        inst_pbind = {
            k: (expand_hoisted_param_ref(v, hoisted_mod_params) if hoisted_mod_params else v)
            for k, v in attrs.items()
            if k != "name"
        }
        instances[iname] = Instance(name=iname, module_name=sub_name, pin_bindings=bindings, param_bindings=inst_pbind)
        if loaded_modules is not None and sub_name not in loaded_modules:
            if sub_sch is not None and sub_sch.is_file():
                loaded_modules[sub_name] = _extract_xschem_module(sub_sch, sub_name, loaded_modules=loaded_modules)

    ports = {lab: Port(name=lab, direction="inout") for lab in sorted(port_pin_labels or by_port_label)}
    return Module(
        name=module_name, kind="module", params={**parsed_mod_params, **(module_params or {})},
        ports=ports, devices=devices, instances=instances, source_path=schematic,
    )


def _extract_xschem_sch_design(
    schematic: Path, module_name: str, *, module_params: dict[str, str] | None = None,
) -> Design:
    """Parse saved Xschem .sch geometry (including hierarchical subcircuits) into a Design."""
    loaded: dict[str, Module] = {}
    root_mod = _extract_xschem_module(schematic, module_name, module_params=module_params, loaded_modules=loaded)
    loaded[module_name] = root_mod
    return Design(root=root_mod, modules=loaded)


def verify_xschem_extraction(
    design: Design, schematic: Path, work_dir: Path, *, require_native: bool = False, allow_port_rename: bool = False,
) -> SvsResult:
    """Re-extract a saved Xschem .sch schematic and run 1-WL SVS (strict port identity by default)."""
    from cktir.import_spice import import_spice_file
    from cktir.parser import load_design

    if not schematic.is_file():
        raise FileNotFoundError(f"Xschem schematic file not found: '{schematic}'.")
    ref_design = _norm_design_for_xschem_svs(design)
    work_dir.mkdir(parents=True, exist_ok=True)
    xschem_bin = shutil.which("xschem")

    if xschem_bin is not None:
        ext_dir = work_dir / "xschem_native"
        ext_dir.mkdir(parents=True, exist_ok=True)
        cmd = [xschem_bin, "-n", "-q", "-x", "--tcl", "set lvs_netlist 1", "-o", str(ext_dir), str(schematic.resolve())]
        cp = subprocess.run(cmd, cwd=str(schematic.resolve().parent), capture_output=True, text=True, timeout=60, check=False)
        spice_files = sorted(ext_dir.glob("*.spice")) + sorted(ext_dir.glob("*.sp"))
        if cp.returncode not in (0, 10) or not spice_files:
            raise RuntimeError(f"Native xschem extraction failed (rc={cp.returncode}): {(cp.stderr or cp.stdout).strip()[:400]}")
        native_spice = work_dir / "reimp_native" / spice_files[0].name
        native_spice.parent.mkdir(parents=True, exist_ok=True)
        native_spice.write_text(prepare_native_xschem_spice(spice_files[0].read_text(encoding="utf-8", errors="ignore")), encoding="utf-8")
        reimp_files = import_spice_file(native_spice, work_dir / "reimp_native")
        target = next((f for f in reimp_files if f.stem.startswith(design.root.name.lower())), reimp_files[0])
        res = check_svs(_norm_design_for_xschem_svs(ref_design, native_lvs=True), _norm_design_for_xschem_svs(load_design(target), native_lvs=True), allow_port_rename=allow_port_rename)
        if cp.returncode == 10 and res.equivalent:
            return SvsResult(False, "Native xschem ERC error (rc=10).", res.device_count_a, res.device_count_b,
                             res.net_count_a, res.net_count_b, ["Native xschem reported ERC failure (rc=10)."])
        return res
    if require_native:
        raise FileNotFoundError("Native 'xschem' binary not found on PATH; cannot perform strict native schematic extraction.")
    extracted = _extract_xschem_sch_design(schematic, design.root.name, module_params=design.root.params)
    return check_svs(ref_design, _norm_design_for_xschem_svs(extracted), allow_port_rename=allow_port_rename)
