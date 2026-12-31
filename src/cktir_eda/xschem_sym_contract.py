"""Unified Xschem symbol contract parser and `@param` completeness checker.

Parses real `.sym` files (when `$PDK_ROOT` is installed) into a single
`SymGeometryContract` containing pin coordinates, pin directions, graphic ink
bbox, `format`/`lvs_format` strings, template defaults, and referenced `@param`
tokens. Provides a static fallback table for well-known PDK devices whose
`lvs_format`/`format` requires defaults in headless CI without a PDK checkout.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

_PIN_BOX_RE = re.compile(
    r"^B\s+5\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+\{(.*)\}\s*$"
)
_LINE_RE = re.compile(
    r"^L\s+\d+\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+"
)
_BOX4_RE = re.compile(
    r"^B\s+4\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+"
)
_KV_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=("[^"]*"|[^\s]+)')
_PARAM_TOKEN_RE = re.compile(r"@([A-Za-z_][A-Za-z0-9_]*)")
_FIELD_RE = re.compile(r'\b(format|lvs_format|template)\s*=\s*"((?:\\.|[^"\\])*)"', re.S)

_BUILTIN_AT_TOKENS: frozenset[str] = frozenset(
    {
        "name",
        "pinlist",
        "symname",
        "spiceprefix",
        "model",
        "value",
        "prefix",
        "lab",
        "schname",
        "path",
        "sym_path",
    }
)

# Static required `@param` defaults verified against live iic-osic-tools (ihp-sg13g2).
# Used whenever `$PDK_ROOT` is unavailable or a symbol's format omits a template default.
STATIC_REQUIRED_PARAM_DEFAULTS: dict[str, dict[str, str]] = {
    "sg13g2_pr/rppd.sym": {"m": "1", "b": "0"},
    "sg13g2_pr/rhigh.sym": {"m": "1", "b": "0"},
    "sg13g2_pr/rsil.sym": {"m": "1", "b": "0"},
    "sg13g2_pr/sg13_lv_nmos.sym": {"ng": "1", "m": "1"},
    "sg13g2_pr/sg13_lv_pmos.sym": {"ng": "1", "m": "1"},
    "sg13g2_pr/sg13_hv_nmos.sym": {"ng": "1", "m": "1"},
    "sg13g2_pr/sg13_hv_pmos.sym": {"ng": "1", "m": "1"},
}

_PDK_SYM_SUBDIRS: tuple[str, ...] = (
    "ihp-sg13g2/libs.tech/xschem",
    "ihp-sg13g2/libs.ref/sg13g2_stdcell/sym/xschem",
    "sky130A/libs.tech/xschem",
    "gf180mcuD/libs.tech/xschem",
)

_CONTRACT_CACHE: dict[Path, SymGeometryContract] = {}


@dataclass(frozen=True)
class SymGeometryContract:
    """Canonical contract extracted from a native Xschem `.sym` file."""

    sym_path: str
    pin_offsets: dict[str, tuple[float, float]]
    pin_dirs: dict[str, str]
    ink_bbox: tuple[float, float, float, float] | None
    template_defaults: dict[str, str]
    format_str: str
    lvs_format_str: str
    required_params: frozenset[str]


def _extract_k_block(text: str) -> str:
    idx = text.find("K {")
    if idx < 0:
        return ""
    depth = 0
    for pos in range(idx + 2, len(text)):
        ch = text[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[idx + 3 : pos]
    return text[idx + 3 :]


def parse_xschem_sym_contract(sym_path: Path, *, logical_name: str | None = None) -> SymGeometryContract:
    """Parse pins, graphic ink bbox, format/lvs_format, and template defaults from a `.sym` file."""
    resolved = sym_path.resolve()
    cached = _CONTRACT_CACHE.get(resolved)
    if cached is not None:
        return cached

    text = sym_path.read_text(encoding="utf-8", errors="ignore")
    k_body = _extract_k_block(text)
    fields = {m.group(1): m.group(2) for m in _FIELD_RE.finditer(k_body)}
    fmt_str = fields.get("format", "")
    lvs_fmt_str = fields.get("lvs_format", "")
    tmpl_str = fields.get("template", "")
    tmpl_defaults = {k: v.strip('"') for k, v in _KV_RE.findall(tmpl_str)}

    req: set[str] = set()
    for src in (fmt_str, lvs_fmt_str):
        for tok in _PARAM_TOKEN_RE.findall(src):
            if tok not in _BUILTIN_AT_TOKENS:
                req.add(tok)

    pins: dict[str, tuple[float, float]] = {}
    pin_dirs: dict[str, str] = {}
    ink_xs: list[float] = []
    ink_ys: list[float] = []
    for raw in text.splitlines():
        line = raw.strip()
        mp = _PIN_BOX_RE.match(line)
        if mp:
            x1, y1, x2, y2 = float(mp.group(1)), float(mp.group(2)), float(mp.group(3)), float(mp.group(4))
            attrs = {k: v.strip('"') for k, v in _KV_RE.findall(mp.group(5))}
            pname = attrs.get("name")
            if pname:
                pins[pname] = (round((x1 + x2) * 0.5, 4), round((y1 + y2) * 0.5, 4))
                pin_dirs[pname] = attrs.get("dir", "inout")
            continue
        ml = _LINE_RE.match(line) or _BOX4_RE.match(line)
        if ml:
            ink_xs.extend((float(ml.group(1)), float(ml.group(3))))
            ink_ys.extend((float(ml.group(2)), float(ml.group(4))))

    ink_bbox = (min(ink_xs), min(ink_ys), max(ink_xs), max(ink_ys)) if ink_xs and ink_ys else None
    contract = SymGeometryContract(
        sym_path=logical_name or sym_path.name,
        pin_offsets=pins,
        pin_dirs=pin_dirs,
        ink_bbox=ink_bbox,
        template_defaults=tmpl_defaults,
        format_str=fmt_str,
        lvs_format_str=lvs_fmt_str,
        required_params=frozenset(req),
    )
    _CONTRACT_CACHE[resolved] = contract
    return contract


def resolve_pdk_sym_file(sym_path: str) -> Path | None:
    """Resolve a logical symbol path (e.g., `sg13g2_pr/rppd.sym`) under `$PDK_ROOT`."""
    rel = Path(sym_path)
    for env_key in ("PDK_ROOT", "PDKPATH"):
        raw = os.environ.get(env_key, "").strip()
        if not raw:
            continue
        root = Path(raw)
        for sub in _PDK_SYM_SUBDIRS:
            cand = root / sub / rel
            if cand.is_file():
                return cand
            cand_name = root / sub / rel.name
            if cand_name.is_file():
                return cand_name
    return None


def required_param_defaults_for_symbol(sym_path: str) -> dict[str, str]:
    """Return required `@param` defaults combining live `.sym` contract and static fallbacks."""
    defaults = dict(STATIC_REQUIRED_PARAM_DEFAULTS.get(sym_path.lower(), {}))
    if not defaults:
        defaults = dict(STATIC_REQUIRED_PARAM_DEFAULTS.get(sym_path, {}))
    live = resolve_pdk_sym_file(sym_path)
    if live is not None:
        contract = parse_xschem_sym_contract(live, logical_name=sym_path)
        for pname in contract.required_params:
            if pname not in defaults and pname in contract.template_defaults:
                val = contract.template_defaults[pname]
                if val and not val.startswith("@"):
                    defaults[pname] = val
    return defaults


def ensure_required_format_params(
    attrs: list[str],
    sym_path: str,
    *,
    extra_defaults: dict[str, str] | None = None,
) -> list[str]:
    """Append missing required `@param` defaults so Xschem never emits literal `@param` tokens."""
    present = {a.split("=", 1)[0] for a in attrs if "=" in a}
    present_ci = {k.lower() for k in present}
    defaults = required_param_defaults_for_symbol(sym_path)
    if extra_defaults:
        for k, v in extra_defaults.items():
            defaults.setdefault(k, v)
    out = list(attrs)
    for pname, default_val in defaults.items():
        if pname in present or pname.lower() in present_ci:
            continue
        out.append(f"{pname}={default_val}")
        present.add(pname)
        present_ci.add(pname.lower())
    return out
