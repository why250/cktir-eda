"""Tool-free Xschem .sch -> vector reference SVG renderer for Pages showcase comparisons."""
from __future__ import annotations

import math
import re
from collections import defaultdict
from html import escape
from pathlib import Path

from cktir_eda.xschem_extract import iter_xschem_statements

_BRACED_RE = re.compile(r"\{([^{}]*)\}")
_KV_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s{}]+)")
_SKIP_SYMS: frozenset[str] = frozenset({
    "code.sym",
    "code_shown.sym",
    "simulator_commands.sym",
    "simulator_commands_shown.sym",
    "title.sym",
    "launcher.sym",
    "annotate_fet_params.sym",
})


def _xform(x: float, y: float, cx: float, cy: float, rot: int, flip: int) -> tuple[float, float]:
    rx = -x if flip else x
    ry = y
    r = rot % 4
    if r == 1:
        rx, ry = -ry, rx
    elif r == 2:
        rx, ry = -rx, -ry
    elif r == 3:
        rx, ry = ry, -rx
    return (cx + rx, cy + ry)


def _parse_attrs(blob: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in _KV_RE.finditer(blob)}


def _build_sym_index(repo_root: Path | None) -> dict[str, Path]:
    idx: dict[str, Path] = {}
    if repo_root is None or not repo_root.is_dir():
        return idx
    for p in sorted(repo_root.rglob("*.sym")):
        idx.setdefault(p.name.lower(), p)
    return idx


def _resolve_local_sym(sym_ref: str, sch_path: Path, repo_root: Path | None, sym_index: dict[str, Path]) -> Path | None:
    rel = sym_ref.replace("\\", "/").lstrip("/")
    cands = [sch_path.parent / rel, sch_path.parent / Path(rel).name]
    if repo_root is not None:
        cands.extend([repo_root / rel, repo_root / "xschem" / rel])
    for c in cands:
        if c.is_file():
            return c
    return sym_index.get(Path(rel).name.lower())


def _parse_trailing_brace(stmt: str) -> tuple[str, str]:
    s = stmt.strip()
    if s.endswith("}"):
        depth = 0
        for idx in range(len(s) - 1, -1, -1):
            if s[idx] == "}":
                depth += 1
            elif s[idx] == "{":
                depth -= 1
                if depth == 0:
                    return s[:idx].strip(), s[idx + 1 : -1].strip()
    return s, ""


def _render_arc_svg(
    cx_w: float,
    cy_w: float,
    r: float,
    start_deg: float,
    arc_deg: float,
    icx: float,
    icy: float,
    rot: int,
    flip: int,
    stroke: str,
    width: float,
    xs: list[float],
    ys: list[float],
) -> str:
    p0_l = (cx_w + r * math.cos(math.radians(start_deg)), cy_w - r * math.sin(math.radians(start_deg)))
    pm_l = (cx_w + r * math.cos(math.radians(start_deg + arc_deg * 0.5)), cy_w - r * math.sin(math.radians(start_deg + arc_deg * 0.5)))
    p1_l = (cx_w + r * math.cos(math.radians(start_deg + arc_deg)), cy_w - r * math.sin(math.radians(start_deg + arc_deg)))
    x0, y0 = _xform(*p0_l, icx, icy, rot, flip)
    xm, ym = _xform(*pm_l, icx, icy, rot, flip)
    x1, y1 = _xform(*p1_l, icx, icy, rot, flip)
    xs.extend((x0, xm, x1))
    ys.extend((y0, ym, y1))
    if abs(abs(arc_deg) - 360.0) < 1e-2:
        wcx, wcy = _xform(cx_w, cy_w, icx, icy, rot, flip)
        xs.extend((wcx - r, wcx + r))
        ys.extend((wcy - r, wcy + r))
        return f'    <circle cx="{wcx:.1f}" cy="{wcy:.1f}" r="{r:.1f}" fill="none" stroke="{stroke}" stroke-width="{width:.1f}"/>'
    large = 1 if abs(arc_deg) > 180.0 else 0
    cross = (xm - x0) * (y1 - y0) - (ym - y0) * (x1 - x0)
    sweep = 0 if cross > 0.0 else 1
    return (
        f'    <path d="M {x0:.1f} {y0:.1f} A {r:.1f} {r:.1f} 0 {large} {sweep} {x1:.1f} {y1:.1f}" '
        f'fill="none" stroke="{stroke}" stroke-width="{width:.1f}" stroke-linecap="round"/>'
    )


def _render_sym_file(
    sym_path: Path,
    icx: float,
    icy: float,
    rot: int,
    flip: int,
    attrs: dict[str, str],
    out: list[str],
    xs: list[float],
    ys: list[float],
) -> None:
    sym_stem = sym_path.stem
    inst_name = attrs.get("name", sym_stem)
    for raw in iter_xschem_statements(sym_path.read_text(encoding="utf-8", errors="replace")):
        head, tail = _parse_trailing_brace(raw)
        if not head:
            continue
        toks = head.split()
        tag = toks[0]
        if tag == "L" and len(toks) >= 6:
            x1, y1 = _xform(float(toks[2]), float(toks[3]), icx, icy, rot, flip)
            x2, y2 = _xform(float(toks[4]), float(toks[5]), icx, icy, rot, flip)
            xs.extend((x1, x2))
            ys.extend((y1, y2))
            col = "#94a3b8" if toks[1] == "7" else "#0f172a"
            out.append(f'    <line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{col}" stroke-width="1.6" stroke-linecap="round"/>')
        elif tag == "B" and len(toks) >= 6:
            x1, y1 = _xform(float(toks[2]), float(toks[3]), icx, icy, rot, flip)
            x2, y2 = _xform(float(toks[4]), float(toks[5]), icx, icy, rot, flip)
            bx1, bx2 = min(x1, x2), max(x1, x2)
            by1, by2 = min(y1, y2), max(y1, y2)
            xs.extend((bx1, bx2))
            ys.extend((by1, by2))
            fill = "#dc2626" if toks[1] == "5" else "none"
            stroke = "#dc2626" if toks[1] == "5" else "#0f172a"
            out.append(f'    <rect x="{bx1:.1f}" y="{by1:.1f}" width="{max(2.0, bx2 - bx1):.1f}" height="{max(2.0, by2 - by1):.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>')
        elif tag == "P" and len(toks) >= 7:
            coords = [float(v) for v in toks[3:]]
            pts = [_xform(coords[i], coords[i + 1], icx, icy, rot, flip) for i in range(0, len(coords) - 1, 2)]
            for px, py in pts:
                xs.append(px)
                ys.append(py)
            pts_s = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
            fill = "#0f172a" if "fill=true" in tail else "none"
            out.append(f'    <polygon points="{pts_s}" fill="{fill}" stroke="#0f172a" stroke-width="1.6" stroke-linejoin="round"/>')
        elif tag == "A" and len(toks) >= 7:
            out.append(_render_arc_svg(float(toks[2]), float(toks[3]), float(toks[4]), float(toks[5]), float(toks[6]), icx, icy, rot, flip, "#0f172a", 1.6, xs, ys))
        elif tag == "T" and raw.startswith("T {"):
            m = _BRACED_RE.match(raw[2:].strip())
            if not m:
                continue
            txt = m.group(1).replace("@name", inst_name).replace("@symname", sym_stem)
            if not txt or txt.startswith("@") or "tcleval" in txt:
                continue
            rest = raw[2:].strip()[m.end() :].split()
            if len(rest) >= 2:
                tx, ty = _xform(float(rest[0]), float(rest[1]), icx, icy, rot, flip)
                xs.append(tx)
                ys.append(ty)
                col = "#2563eb" if "@" in m.group(1) else "#475569"
                out.append(f'    <text x="{tx:.1f}" y="{ty + 4:.1f}" text-anchor="middle" font-size="8.5" font-weight="600" fill="{col}">{escape(txt)}</text>')


def _render_builtin_sym(sym_name: str, cx: float, cy: float, rot: int, flip: int, attrs: dict[str, str], out: list[str], xs: list[float], ys: list[float]) -> None:
    base = Path(sym_name.replace("\\", "/")).name.lower()
    if base in _SKIP_SYMS:
        return
    name = attrs.get("name", "")
    lab = attrs.get("lab", "")
    w_s, l_s = attrs.get("w", attrs.get("W", "")), attrs.get("l", attrs.get("L", ""))
    val = f"{w_s}/{l_s}" if (w_s and l_s) else (attrs.get("value") or attrs.get("model") or "")

    def line(x1: float, y1: float, x2: float, y2: float, stroke: str = "#0f172a", sw: float = 1.6, dash: str = "") -> None:
        wx1, wy1 = _xform(x1, y1, cx, cy, rot, flip)
        wx2, wy2 = _xform(x2, y2, cx, cy, rot, flip)
        xs.extend((wx1, wx2))
        ys.extend((wy1, wy2))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'    <line x1="{wx1:.1f}" y1="{wy1:.1f}" x2="{wx2:.1f}" y2="{wy2:.1f}" stroke="{stroke}" stroke-width="{sw:.1f}" stroke-linecap="round"{da}/>')

    def txt(x: float, y: float, label: str, *, fs: float = 8.5, fill: str = "#0f172a", anchor: str = "middle", bold: bool = False) -> None:
        if not label:
            return
        wx, wy = _xform(x, y, cx, cy, rot, flip)
        xs.extend((wx - len(label) * 3.0, wx + len(label) * 3.0))
        ys.extend((wy - fs, wy + 2.0))
        fw = ' font-weight="700"' if bold else ""
        out.append(f'    <text x="{wx:.1f}" y="{wy:.1f}" text-anchor="{anchor}" font-size="{fs:.1f}"{fw} fill="{fill}">{escape(label)}</text>')

    if "nmos" in base or "pmos" in base:
        is_p = "pmos" in base
        line(-20, 0, -8, 0)
        line(-8, -14, -8, 14, sw=2.1)
        line(-2, -14, -2, 14, sw=2.0)
        line(-2, -10, 20, -10)
        line(20, -30, 20, -10)
        line(-2, 10, 20, 10)
        line(20, 10, 20, 30)
        line(2, 0, 20, 0, stroke="#64748b", sw=1.1, dash="2 2")
        apts = (
            (_xform(10, -10, cx, cy, rot, flip), _xform(3, -13, cx, cy, rot, flip), _xform(3, -7, cx, cy, rot, flip))
            if is_p
            else (_xform(14, 10, cx, cy, rot, flip), _xform(7, 7, cx, cy, rot, flip), _xform(7, 13, cx, cy, rot, flip))
        )
        out.append(f'    <polygon points="{" ".join(f"{px:.1f},{py:.1f}" for px, py in apts)}" fill="#0f172a"/>')
        if is_p:
            gx, gy = _xform(-11, 0, cx, cy, rot, flip)
            out.append(f'    <circle cx="{gx:.1f}" cy="{gy:.1f}" r="2.8" fill="#ffffff" stroke="#0f172a" stroke-width="1.4"/>')
        txt(30, -4, name, fs=8.5, bold=True)
        txt(30, 8, val, fs=7.5, fill="#2563eb")
    elif "rppd" in base or base == "res.sym":
        pts = [(0, -30), (0, -18), (-6, -14), (6, -7), (-6, 0), (6, 7), (-6, 14), (0, 18), (0, 30)]
        wpts = [_xform(px, py, cx, cy, rot, flip) for px, py in pts]
        xs.extend(p[0] for p in wpts)
        ys.extend(p[1] for p in wpts)
        out.append(f'    <polyline points="{" ".join(f"{px:.1f},{py:.1f}" for px, py in wpts)}" fill="none" stroke="#0f172a" stroke-width="1.7" stroke-linejoin="round"/>')
        txt(16, -2, name, fs=8.5, bold=True)
        txt(16, 10, val, fs=7.5, fill="#2563eb")
    elif "svaricap" in base:
        line(-40, 0, -5, 0)
        line(-5, -13, -5, 13, sw=2.2)
        line(5, -13, 5, 13, sw=2.2)
        line(5, 0, 40, 0)
        line(0, -30, 0, -14)
        line(-8, -14, 8, -14, sw=1.8)
        line(0, 14, 0, 30, stroke="#64748b", sw=1.1, dash="2 2")
        line(-10, 10, 10, -10, sw=1.3)
        txt(0, -18, name, fs=8.5, bold=True)
    elif "cap" in base:
        line(0, -30, 0, -4)
        line(-12, -4, 12, -4, sw=2.2)
        line(-12, 4, 12, 4, sw=2.2)
        line(0, 4, 0, 30)
        if "rfcmim" in base:
            line(-30, 0, -14, 0, stroke="#64748b", sw=1.1, dash="2 2")
        txt(18, -2, name, fs=8.5, bold=True)
        txt(18, 10, val, fs=7.5, fill="#2563eb")
    elif base == "vdd.sym":
        line(0, 0, 0, -14, stroke="#dc2626", sw=1.8)
        line(-9, -14, 9, -14, stroke="#dc2626", sw=2.2)
        txt(0, -19, lab or "VDD", fs=8.5, fill="#dc2626", bold=True)
    elif base == "gnd.sym":
        line(0, 0, 0, 10, stroke="#334155", sw=1.6)
        line(-9, 10, 9, 10, stroke="#334155", sw=2.0)
        line(-6, 15, 6, 15, stroke="#334155", sw=1.8)
        line(-3, 20, 3, 20, stroke="#334155", sw=1.5)
        txt(0, 30, lab or "GND", fs=8.0, fill="#334155")
    elif base in ("ipin.sym", "opin.sym", "iopin.sym"):
        dx = 16.0 if base != "ipin.sym" else -16.0
        p0, p1, p2 = _xform(0, 0, cx, cy, rot, flip), _xform(dx, -6, cx, cy, rot, flip), _xform(dx, 6, cx, cy, rot, flip)
        xs.extend((p0[0], p1[0], p2[0]))
        ys.extend((p0[1], p1[1], p2[1]))
        out.append(f'    <polygon points="{p0[0]:.1f},{p0[1]:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="#fee2e2" stroke="#dc2626" stroke-width="1.3"/>')
        txt(dx * 2.2, 3, lab or name, fs=8.5, fill="#b91c1c", bold=True)
    elif base in ("lab_pin.sym", "lab_wire.sym"):
        if lab:
            txt(0, -3, lab, fs=8.0, fill="#0f766e", bold=True)
    elif base == "noconn.sym":
        line(-4, -4, 4, 4, stroke="#64748b", sw=1.2)
        line(-4, 4, 4, -4, stroke="#64748b", sw=1.2)


def render_xschem_sch_svg(sch_path: Path, *, repo_root: Path | None = None, title: str | None = None) -> str:
    """Render a human-drawn Xschem .sch schematic into a self-contained vector SVG."""
    text = sch_path.read_text(encoding="utf-8", errors="replace")
    sym_index = _build_sym_index(repo_root)
    frame_lines: list[str] = []
    wire_lines: list[str] = []
    comp_lines: list[str] = []
    label_lines: list[str] = []
    segs: list[tuple[float, float, float, float]] = []
    xs: list[float] = []
    ys: list[float] = []

    for raw in iter_xschem_statements(text):
        head, tail = _parse_trailing_brace(raw)
        if not head:
            continue
        toks = head.split()
        tag = toks[0]
        if tag == "N" and len(toks) >= 5:
            x1, y1, x2, y2 = (float(toks[1]), float(toks[2]), float(toks[3]), float(toks[4]))
            xs.extend((x1, x2))
            ys.extend((y1, y2))
            segs.append((x1, y1, x2, y2))
            wire_lines.append(f'    <line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#15803d" stroke-width="1.8" stroke-linecap="round"/>')
        elif tag == "L" and len(toks) >= 6:
            x1, y1, x2, y2 = (float(toks[2]), float(toks[3]), float(toks[4]), float(toks[5]))
            xs.extend((x1, x2))
            ys.extend((y1, y2))
            frame_lines.append(f'    <line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#94a3b8" stroke-width="1.2"/>')
        elif tag == "P" and len(toks) >= 7:
            coords = [float(v) for v in toks[3:]]
            pts = [(coords[i], coords[i + 1]) for i in range(0, len(coords) - 1, 2)]
            xs.extend(p[0] for p in pts)
            ys.extend(p[1] for p in pts)
            pts_s = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
            frame_lines.append(f'    <polyline points="{pts_s}" fill="none" stroke="#94a3b8" stroke-width="1.1" stroke-dasharray="6 4"/>')
        elif tag == "B" and len(toks) >= 6:
            x1, y1, x2, y2 = (float(toks[2]), float(toks[3]), float(toks[4]), float(toks[5]))
            bx1, bx2 = min(x1, x2), max(x1, x2)
            by1, by2 = min(y1, y2), max(y1, y2)
            xs.extend((bx1, bx2))
            ys.extend((by1, by2))
            frame_lines.append(f'    <rect x="{bx1:.1f}" y="{by1:.1f}" width="{bx2 - bx1:.1f}" height="{by2 - by1:.1f}" fill="none" stroke="#94a3b8" stroke-width="1.1"/>')
        elif tag == "T" and raw.startswith("T {"):
            m = _BRACED_RE.match(raw[2:].strip())
            if m:
                txt = m.group(1)
                rest = raw[2:].strip()[m.end() :].split()
                if txt and len(rest) >= 2:
                    tx, ty = float(rest[0]), float(rest[1])
                    xs.extend((tx, tx + len(txt) * 6.5))
                    ys.extend((ty - 14.0, ty + 6.0))
                    label_lines.append(f'    <text x="{tx:.1f}" y="{ty + 4:.1f}" font-size="11.5" font-weight="700" fill="#334155">{escape(txt)}</text>')
        elif tag == "C" and raw.startswith("C {"):
            m = _BRACED_RE.match(raw[2:].strip())
            if not m:
                continue
            sym_ref = m.group(1).strip()
            rest = raw[2:].strip()[m.end() :].split()
            if len(rest) < 4:
                continue
            icx, icy, rot, flip = float(rest[0]), float(rest[1]), int(rest[2]), int(rest[3])
            attrs = _parse_attrs(tail)
            local_sym = _resolve_local_sym(sym_ref, sch_path, repo_root, sym_index)
            if local_sym is not None:
                _render_sym_file(local_sym, icx, icy, rot, flip, attrs, comp_lines, xs, ys)
            else:
                _render_builtin_sym(sym_ref, icx, icy, rot, flip, attrs, comp_lines, xs, ys)

    ep_counts: dict[tuple[float, float], int] = defaultdict(int)
    for x1, y1, x2, y2 in segs:
        ep_counts[(round(x1, 1), round(y1, 1))] += 1
        ep_counts[(round(x2, 1), round(y2, 1))] += 1
    junc_pts = {pt for pt, cnt in ep_counts.items() if cnt >= 3}
    for jx, jy in sorted(junc_pts):
        wire_lines.append(f'    <circle cx="{jx:.1f}" cy="{jy:.1f}" r="2.6" fill="#15803d"/>')

    min_x = math.floor((min(xs) if xs else -200.0) - 48.0)
    min_y = math.floor((min(ys) if ys else -200.0) - 64.0)
    max_x = math.ceil((max(xs) if xs else 200.0) + 48.0)
    max_y = math.ceil((max(ys) if ys else 200.0) + 36.0)
    vw = max(480.0, max_x - min_x)
    vh = max(320.0, max_y - min_y)
    hdr_title = title or sch_path.stem
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(vw)}" height="{int(vh)}" '
            f'viewBox="{int(min_x)} {int(min_y)} {int(vw)} {int(vh)}" font-family="Inter,Segoe UI,Arial,sans-serif">',
            f'  <rect x="{min_x + 0.5:.1f}" y="{min_y + 0.5:.1f}" width="{vw - 1.0:.1f}" height="{vh - 1.0:.1f}" fill="#ffffff" stroke="#e2e8f0" stroke-width="1" rx="8"/>',
            f'  <text x="{min_x + 18.0:.1f}" y="{min_y + 26.0:.1f}" font-size="14" font-weight="700" fill="#0f172a">{escape(hdr_title)} (Reference .sch)</text>',
            f'  <line x1="{min_x + 16.0:.1f}" y1="{min_y + 38.0:.1f}" x2="{min_x + vw - 16.0:.1f}" y2="{min_y + 38.0:.1f}" stroke="#e2e8f0" stroke-width="1"/>',
            '  <g class="ref-frames">',
            *frame_lines,
            "  </g>",
            '  <g class="ref-wires">',
            *wire_lines,
            "  </g>",
            '  <g class="ref-components">',
            *comp_lines,
            "  </g>",
            '  <g class="ref-labels">',
            *label_lines,
            "  </g>",
            "</svg>",
        ]
    ) + "\n"
