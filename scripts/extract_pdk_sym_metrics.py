"""Extract numeric Xschem symbol geometry metrics from real PDK .sym files.

Reads Xschem ``.sym`` files (for example from ``$PDK_ROOT/<pdk>/libs.tech/xschem`` inside
``iic-osic-tools``) and writes Apache-2.0-safe numeric JSON tables containing only
``pin_offsets``, ``body_bbox``, and ``label_keepout_boxes`` — never raw symbol artwork.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

_PIN_BOX_RE = re.compile(
    r"^B\s+5\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+\{([^}]*)\}"
)
_LINE_RE = re.compile(
    r"^L\s+\d+\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+"
)
_BOX_RE = re.compile(
    r"^B\s+(\d+)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+"
)
_TEXT_RE = re.compile(
    r"^T\s+\{([^}]*)\}\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+(\d+)\s+(\d+)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+"
)
_NAME_RE = re.compile(r"\bname=([^\s}]+)")


def extract_sym_metrics(sym_path: Path) -> dict[str, Any]:
    """Extract numeric pin_offsets, body_bbox, and label_keepout_boxes from one Xschem .sym file."""
    pins: dict[str, list[float]] = {}
    body_xs: list[float] = []
    body_ys: list[float] = []
    label_boxes: list[list[float]] = []

    for raw in sym_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line:
            continue
        if mp := _PIN_BOX_RE.match(line):
            x1, y1, x2, y2 = (float(mp.group(i)) for i in range(1, 5))
            nm = _NAME_RE.search(mp.group(5))
            if nm:
                pins[nm.group(1)] = [round((x1 + x2) / 2.0, 2), round((y1 + y2) / 2.0, 2)]
            continue
        if ml := _LINE_RE.match(line):
            body_xs.extend((float(ml.group(1)), float(ml.group(3))))
            body_ys.extend((float(ml.group(2)), float(ml.group(4))))
            continue
        if mb := _BOX_RE.match(line):
            if mb.group(1) != "5":
                body_xs.extend((float(mb.group(2)), float(mb.group(4))))
                body_ys.extend((float(mb.group(3)), float(mb.group(5))))
            continue
        if mt := _TEXT_RE.match(line):
            txt = mt.group(1).strip()
            tx, ty = float(mt.group(2)), float(mt.group(3))
            sx, sy = abs(float(mt.group(6))), abs(float(mt.group(7)))
            est_w = max(12.0, len(txt or "x") * 32.0 * sx)
            est_h = max(10.0, 48.0 * sy)
            label_boxes.append([round(tx, 2), round(ty, 2), round(tx + est_w, 2), round(ty + est_h, 2)])

    if body_xs and body_ys:
        bbox = [round(min(body_xs), 2), round(min(body_ys), 2), round(max(body_xs), 2), round(max(body_ys), 2)]
    elif pins:
        pxs = [pt[0] for pt in pins.values()]
        pys = [pt[1] for pt in pins.values()]
        bbox = [round(min(pxs) - 10.0, 2), round(min(pys) - 10.0, 2), round(max(pxs) + 10.0, 2), round(max(pys) + 10.0, 2)]
    else:
        bbox = [-20.0, -20.0, 20.0, 20.0]

    return {
        "pin_offsets": pins,
        "body_bbox": bbox,
        "label_keepout_boxes": label_boxes,
    }


def extract_directory_metrics(sym_dir: Path, *, lib_prefix: str = "") -> dict[str, dict[str, Any]]:
    """Extract numeric symbol geometry tables for all ``*.sym`` files in *sym_dir*."""
    out: dict[str, dict[str, Any]] = {}
    pref = lib_prefix.rstrip("/") + "/" if lib_prefix else ""
    for sym_file in sorted(sym_dir.glob("*.sym")):
        out[f"{pref}{sym_file.name}"] = extract_sym_metrics(sym_file)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sym_dir", type=Path, help="Directory containing PDK .sym files")
    parser.add_argument("--lib-prefix", default="", help="Xschem library prefix (e.g. sky130_fd_pr or sg13g2_pr)")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output JSON path (stdout if omitted)")
    args = parser.parse_args(argv)
    payload = extract_directory_metrics(args.sym_dir, lib_prefix=args.lib_prefix)
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
