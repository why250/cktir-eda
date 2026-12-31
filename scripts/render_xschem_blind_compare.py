#!/usr/bin/env python3
"""Reusable native Xschem blind-comparison renderer & SVS pre-checker.

Automates the verified G1/G2-B visual comparison workflow across benchmarks:
1. Exports each sheet via ``xschem zoom_full center; xschem print pdf`` (avoiding
   the blank-canvas ``--svg`` without ``zoom_full`` pitfall) and rasterizes via ``gs``.
2. Optionally rotates portrait-aspect PDFs (auto-rotated 90 CW by Xschem) back upright.
3. Composes side-by-side comparison PNGs (post-hoc reference vs. exported sheet)
   plus a stacked summary grid.
4. Normalizes ``xschem -n -s -q -x`` output (stripping ``user architecture code``,
   ``**.subckt``/``**.ends``, and ``XX`` -> ``X``) for flattened ``1-WL SVS``.
"""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

from cktir.import_spice import import_spice_file
from cktir.parser import load_design
from cktir.svs import SvsResult, check_svs

from cktir_eda.xschem_extract import _norm_design_for_xschem_svs


def clean_xschem_extracted_spice(text: str) -> str:
    """Normalize Xschem-extracted SPICE so ``cktir.import_spice`` parses it cleanly for SVS."""
    out: list[str] = []
    skip = False
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("**** begin user architecture code"):
            skip = True
            continue
        if s.startswith("**** end user architecture code"):
            skip = False
            continue
        if skip or s.lower() == ".end":
            continue
        if s.startswith("**.subckt ") or s.startswith("**.ends"):
            out.append(s[2:])
        elif s.startswith("XX"):
            out.append("X" + s[2:])
        else:
            out.append(ln)
    return "\n".join(out) + "\n"


def check_xschem_svs(raw_spice: Path, ext_spice: Path, top_module: str) -> SvsResult:
    """Run flattened 1-WL SVS between a raw SPICE netlist and an Xschem-extracted netlist."""
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        (tdp / "raw").mkdir()
        (tdp / "ext").mkdir()
        cleaned = tdp / f"{top_module}_ext_clean.spice"
        cleaned.write_text(clean_xschem_extracted_spice(ext_spice.read_text(encoding="utf-8")), encoding="utf-8")
        import_spice_file(str(raw_spice), str(tdp / "raw"))
        import_spice_file(str(cleaned), str(tdp / "ext"))
        dr = load_design(str(tdp / "raw" / f"{top_module}.ckt.json"))
        de = load_design(str(tdp / "ext" / f"{top_module}.ckt.json"))
        return check_svs(_norm_design_for_xschem_svs(dr), _norm_design_for_xschem_svs(de))


def render_sheet_pdf_png(
    sch_path: Path,
    rcfile: Path,
    out_dir: Path,
    *,
    dpi: int = 180,
    timeout_s: int = 60,
) -> Path:
    """Render a single ``.sch`` sheet via native Xschem ``zoom_full center`` -> PDF -> ``gs`` PNG."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = sch_path.stem
    pdf = out_dir / f"{stem}.pdf"
    png = out_dir / f"{stem}.png"
    svg = out_dir / f"{stem}.svg"
    cmd = [
        "xschem",
        "--rcfile",
        str(rcfile),
        "-q",
        "-x",
        "--tcl",
        "set dark_colorscheme 0; set color_ps 1; set draw_grid 0",
        "--command",
        f"xschem load {sch_path}; xschem zoom_full center; xschem print svg {svg}; xschem print pdf {pdf}; xschem exit",
    ]
    subprocess.run(cmd, cwd=sch_path.parent, capture_output=True, text=True, timeout=timeout_s, check=False)
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise RuntimeError(f"Xschem failed to produce non-empty PDF for {sch_path}")
    subprocess.run(
        [
            "gs",
            "-q",
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-sDEVICE=png16m",
            f"-r{dpi}",
            f"-sOutputFile={png}",
            str(pdf),
        ],
        check=True,
        timeout=timeout_s,
    )
    return png


def _load_trimmed(path: Path):
    from PIL import Image

    im = Image.open(path).convert("RGB")
    mask = im.convert("L").point(lambda p: 255 if p < 248 else 0)
    bbox = mask.getbbox()
    if bbox:
        pad = 30
        im = im.crop((max(0, bbox[0] - pad), max(0, bbox[1] - pad), min(im.width, bbox[2] + pad), min(im.height, bbox[3] + pad)))
    return im


def _fit_panel(im, target_w: int, target_h: int):
    from PIL import Image

    canvas = Image.new("RGB", (target_w, target_h), (255, 255, 255))
    scale = min((target_w - 20) / max(1, im.width), (target_h - 20) / max(1, im.height))
    nw, nh = max(1, int(im.width * scale)), max(1, int(im.height * scale))
    canvas.paste(im.resize((nw, nh), Image.Resampling.LANCZOS), ((target_w - nw) // 2, (target_h - nh) // 2))
    return canvas


def build_side_by_side(
    orig_dir: Path,
    export_dir: Path,
    out_dir: Path,
    sheets: list[str],
    *,
    left_label: str = "ORIG Human .sch (Blind Ref)",
    right_label: str = "Exported .sch (Native Xschem)",
    rotate_upright: set[str] | None = None,
    grid_name: str = "summary_grid.png",
) -> list[Path]:
    """Compose per-sheet side-by-side comparison PNGs and one vertical summary grid."""
    from PIL import Image, ImageDraw, ImageFont

    out_dir.mkdir(parents=True, exist_ok=True)
    rotate_set = rotate_upright or set()
    font = ImageFont.load_default()
    panel_w, panel_h, hdr_h = 900, 620, 44
    rows: list[Image.Image] = []
    written: list[Path] = []
    for name in sheets:
        lp = orig_dir / f"{name}.png"
        rp = export_dir / f"{name}.png"
        if not (lp.is_file() and rp.is_file()):
            continue
        im_r = Image.open(rp)
        if name in rotate_set and im_r.height > im_r.width:
            im_r = im_r.rotate(90, expand=True)
            rp_up = export_dir / f"{name}_upright.png"
            im_r.save(rp_up)
            rp = rp_up
        li = _fit_panel(_load_trimmed(lp), panel_w, panel_h)
        ri = _fit_panel(_load_trimmed(rp), panel_w, panel_h)
        canvas = Image.new("RGB", (panel_w * 2 + 24, panel_h + hdr_h + 16), (240, 242, 245))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([8, 8, 8 + panel_w, hdr_h + 8 + panel_h], outline=(180, 185, 195), fill=(255, 255, 255))
        draw.rectangle([16 + panel_w, 8, 16 + 2 * panel_w, hdr_h + 8 + panel_h], outline=(180, 185, 195), fill=(255, 255, 255))
        draw.text((20, 18), f"{name}  |  {left_label}", fill=(20, 40, 80), font=font)
        draw.text((28 + panel_w, 18), f"{name}  |  {right_label}", fill=(120, 30, 30), font=font)
        canvas.paste(li, (8, hdr_h + 8))
        canvas.paste(ri, (16 + panel_w, hdr_h + 8))
        out_p = out_dir / f"{name}_compare.png"
        canvas.save(out_p)
        written.append(out_p)
        rows.append(canvas)
    if rows:
        tw = max(r.width for r in rows)
        th = sum(r.height for r in rows) + 12 * (len(rows) - 1)
        grid = Image.new("RGB", (tw, th), (225, 228, 232))
        y = 0
        for r in rows:
            grid.paste(r, (0, y))
            y += r.height + 12
        grid_p = out_dir / grid_name
        grid.save(grid_p)
        written.append(grid_p)
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cmp = sub.add_parser("compare", help="Build side-by-side PNG comparisons from rendered PNG directories.")
    p_cmp.add_argument("--orig-dir", type=Path, required=True)
    p_cmp.add_argument("--export-dir", type=Path, required=True)
    p_cmp.add_argument("--out-dir", type=Path, required=True)
    p_cmp.add_argument("--sheets", nargs="+", required=True)
    p_cmp.add_argument("--rotate-upright", nargs="*", default=[])
    p_cmp.add_argument("--left-label", default="ORIG Human .sch (Blind Ref)")
    p_cmp.add_argument("--right-label", default="Exported .sch (Native Xschem)")
    p_cmp.add_argument("--grid-name", default="summary_grid.png")

    p_svs = sub.add_parser("svs", help="Run normalized 1-WL SVS between raw and Xschem-extracted SPICE.")
    p_svs.add_argument("--raw-spice", type=Path, required=True)
    p_svs.add_argument("--ext-spice", type=Path, required=True)
    p_svs.add_argument("--top-module", required=True)

    args = ap.parse_args()
    if args.cmd == "compare":
        out = build_side_by_side(
            args.orig_dir,
            args.export_dir,
            args.out_dir,
            args.sheets,
            left_label=args.left_label,
            right_label=args.right_label,
            rotate_upright=set(args.rotate_upright),
            grid_name=args.grid_name,
        )
        print(f"Wrote {len(out)} comparison asset(s) to {args.out_dir}")
    elif args.cmd == "svs":
        res = check_xschem_svs(args.raw_spice, args.ext_spice, args.top_module)
        print(f"SVS equivalent={res.equivalent} {res.summary} dev={res.device_count_a}/{res.device_count_b} net={res.net_count_a}/{res.net_count_b}")
        raise SystemExit(0 if res.equivalent else 1)


if __name__ == "__main__":
    main()
