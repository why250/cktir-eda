"""Visual de-gauging of Xschem .sch files into coordinate-free T (cktir-degauge-hints-v1) + M (semantics)."""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cktir.model import Module

from .xschem_extract import iter_xschem_statements

_COMP_RE = re.compile(
    r"^C\s+\{([^}]+)\}\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(\d+)\s+(\d+)\s+\{(.*)\}\s*$",
    re.S,
)
_TEXT_RE = re.compile(
    r"^T\s+\{(.*)\}\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+\d+\s+\d+\s+",
    re.S,
)
_NAME_ATTR_RE = re.compile(r"\bname\s*=\s*([^\s\}]+)")
_BOILERPLATE_RE = re.compile(
    r"^(?:title|author|date|rev(?:ision)?|sheet|page|copyright|license|schematic|drawn\s+by|company)\b[:\s]*$",
    re.I,
)
_SUPPLY_NET_RE = re.compile(r"^(?:0|gnd\w*|vss\w*|vdd\w*|avss\w*|avdd\w*|dvss\w*|dvdd\w*|vpwr|vgnd|vcc|vee)$", re.I)
_MID_RAIL_RE = re.compile(r"^(?:vcm\w*|vmid\w*|vref\w*|vbias\w*|avdd_mid|vhalf)$", re.I)
_ACTIVE_KINDS = frozenset({"nmos", "pmos", "npn", "pnp"})
_PASSIVE_KINDS = frozenset({"res", "cap", "ind", "diode"})
_PLACED_KINDS = _ACTIVE_KINDS | _PASSIVE_KINDS


@dataclass(frozen=True)
class DegaugedSchematic:
    """Coordinate-free topological/semantic projection of an Xschem .sch file."""

    intent_notes: list[str]
    mid_rails: list[str]
    plan: dict[str, Any]
    semantics_blocks: list[dict[str, Any]]


@dataclass(frozen=True)
class _PlacedComp:
    ref: str
    x: float
    y: float
    rot: int
    mir: int


def _clean_note(raw: str) -> str:
    text = raw.replace(r"\{", "{").replace(r"\}", "}").replace(r"\n", " ").strip()
    text = re.sub(r"\s+", " ", text)
    if not text or text.startswith("@") or "tcleval(" in text.lower():
        return ""
    if _BOILERPLATE_RE.match(text):
        return ""
    return text


def _estimate_pitch(coords: list[float], default: float = 40.0) -> float:
    uniq = sorted({round(c, 2) for c in coords})
    diffs = [b - a for a, b in zip(uniq, uniq[1:], strict=False) if b - a > 1.0]
    if not diffs:
        return default
    return max(20.0, min(120.0, float(statistics.median(diffs)) * 0.45))


def _is_clusterable(module: Module, ref: str) -> bool:
    return (ref in module.devices and module.devices[ref].kind in _PLACED_KINDS) or ref in module.instances


def _signal_nets(module: Module, ref: str) -> set[str]:
    dev = module.devices.get(ref)
    if dev is not None:
        return {n for p, n in dev.pins.items() if p not in ("B", "SUB", "DNW", "ISO") and not _SUPPLY_NET_RE.match(n)}
    inst = module.instances.get(ref)
    if inst is not None:
        return {n for n in inst.pin_bindings.values() if not _SUPPLY_NET_RE.match(n)}
    return set()


def _supply_nets(module: Module, ref: str) -> set[str]:
    dev = module.devices.get(ref)
    if dev is None:
        return set()
    return {n for p, n in dev.pins.items() if p not in ("B", "SUB", "DNW", "ISO") and _SUPPLY_NET_RE.match(n)}


def _cluster_columns(placed: list[_PlacedComp], module: Module, x_tol: float) -> tuple[list[list[str]], list[float]]:
    active = [c for c in placed if _is_clusterable(module, c.ref)]
    if not active:
        return [], []
    active.sort(key=lambda c: (c.x, c.y, c.ref))
    bands: list[list[_PlacedComp]] = []
    for comp in active:
        if bands and abs(comp.x - statistics.mean(p.x for p in bands[-1])) <= x_tol:
            bands[-1].append(comp)
        else:
            bands.append([comp])

    columns: list[list[str]] = []
    centroids: list[float] = []
    for band in bands:
        ordered = sorted(band, key=lambda c: (c.y, c.ref))
        # Partition a band into vertically connected DC chains if multiple unrelated groups share x
        chains: list[list[_PlacedComp]] = []
        for comp in ordered:
            nets = _signal_nets(module, comp.ref)
            attached = False
            for ch in reversed(chains):
                ch_nets = set().union(*(_signal_nets(module, p.ref) for p in ch))
                if nets & ch_nets:
                    ch.append(comp)
                    attached = True
                    break
            if not attached:
                chains.append([comp])
        for ch in chains:
            ch.sort(key=lambda c: (c.y, c.ref))
            columns.append([c.ref for c in ch])
            centroids.append(statistics.mean(c.x for c in ch))
    return columns, centroids


def _detect_symmetry_pairs(placed: list[_PlacedComp], module: Module, y_tol: float) -> list[list[str]]:
    active = [c for c in placed if c.ref in module.devices and module.devices[c.ref].kind in _PLACED_KINDS]
    candidates: list[tuple[float, str, str]] = []
    for i, a in enumerate(active):
        da = module.devices[a.ref]
        na = _signal_nets(module, a.ref)
        sa = _supply_nets(module, a.ref) if da.kind in _PASSIVE_KINDS else set()
        for b in active[i + 1 :]:
            db = module.devices[b.ref]
            if (da.kind, da.variant) != (db.kind, db.variant):
                continue
            if abs(a.y - b.y) > y_tol:
                continue
            if da.kind in _ACTIVE_KINDS:
                if a.mir == b.mir or not (na & _signal_nets(module, b.ref)):
                    continue
            elif not ((na & _signal_nets(module, b.ref)) or (sa & _supply_nets(module, b.ref))):
                continue
            left, right = (a, b) if (a.x, a.ref) <= (b.x, b.ref) else (b, a)
            candidates.append((abs(a.y - b.y), left.ref, right.ref))

    candidates.sort(key=lambda t: (t[0], t[1], t[2]))
    used: set[str] = set()
    pairs: list[list[str]] = []
    for _dy, r1, r2 in candidates:
        if r1 in used or r2 in used:
            continue
        used.add(r1)
        used.add(r2)
        pairs.append([r1, r2])
    return pairs


def _quantize_stages(centroids: list[float], x_tol: float) -> list[int]:
    if not centroids:
        return []
    ranks: list[int] = [0]
    stage_x = centroids[0]
    rank = 0
    for cx in centroids[1:]:
        if abs(cx - stage_x) > max(x_tol * 1.5, 40.0):
            rank += 1
            stage_x = cx
        ranks.append(rank)
    return ranks


def degauge_xschem_sch(sch_path: Path, module: Module) -> DegaugedSchematic:
    """Project an Xschem .sch file into coordinate-free intent_notes, mid_rails, semantics blocks, and hints."""
    text = Path(sch_path).read_text(encoding="utf-8", errors="ignore")
    notes: list[str] = []
    seen_notes: set[str] = set()
    placed: list[_PlacedComp] = []
    known_refs = set(module.devices.keys()) | set(module.instances.keys())

    for stmt in iter_xschem_statements(text):
        m_t = _TEXT_RE.match(stmt)
        if m_t:
            cleaned = _clean_note(m_t.group(1))
            if cleaned and cleaned not in seen_notes:
                seen_notes.add(cleaned)
                notes.append(cleaned)
            continue
        m_c = _COMP_RE.match(stmt)
        if m_c:
            attrs = m_c.group(6)
            m_name = _NAME_ATTR_RE.search(attrs)
            if not m_name:
                continue
            ref = m_name.group(1).strip().strip('"')
            if ref in known_refs:
                placed.append(
                    _PlacedComp(
                        ref=ref,
                        x=float(m_c.group(2)),
                        y=float(m_c.group(3)),
                        rot=int(m_c.group(4)),
                        mir=int(m_c.group(5)),
                    )
                )

    all_nets = set(module.ports.keys())
    for dev in module.devices.values():
        all_nets.update(dev.pins.values())
    mid_rails = sorted(n for n in all_nets if _MID_RAIL_RE.match(n))

    x_tol = _estimate_pitch([c.x for c in placed], default=40.0)
    y_tol = _estimate_pitch([c.y for c in placed], default=40.0)
    columns, centroids = _cluster_columns(placed, module, x_tol)
    symmetry_pairs = _detect_symmetry_pairs(placed, module, y_tol)
    stage_order = _quantize_stages(centroids, x_tol)

    by_ref = {c.ref: c for c in placed}
    overlap_refs = set(module.devices.keys()) & set(module.instances.keys())

    def _fmt_ref(ref: str) -> str:
        return f"inst:{ref}" if ref in overlap_refs and ref in module.instances else ref

    placements: list[dict[str, Any]] = []
    groups: list[dict[str, Any]] = []
    align_x: list[list[str]] = []
    for col_idx, col in enumerate(columns):
        fmt_col = [_fmt_ref(r) for r in col]
        for row_idx, r in enumerate(col):
            comp = by_ref[r]
            entry: dict[str, Any] = {"ref": _fmt_ref(r), "col": float(col_idx), "tier": float(row_idx)}
            if comp.mir == 1:
                entry["flip_x"] = True
            if comp.rot in (1, 3):
                entry["horizontal"] = True
            placements.append(entry)
        if fmt_col:
            groups.append({"id": f"col_{col_idx}", "refs": fmt_col, "order": stage_order[col_idx]})
        if len(fmt_col) >= 2:
            align_x.append(fmt_col)

    plan: dict[str, Any] = {
        "schema": "cktir-degauge-hints-v1",
        "placements": placements,
        "symmetry_pairs": [[_fmt_ref(a), _fmt_ref(b)] for a, b in symmetry_pairs],
        "groups": groups,
    }
    if align_x:
        plan["align_x"] = align_x
    if mid_rails:
        plan["rails"] = {"mid": mid_rails}
    if len(placements) < len(module.devices) + len(module.instances):
        plan["partial"] = True

    semantics_blocks: list[dict[str, Any]] = []
    for col_idx, col in enumerate(columns):
        dev_refs = [r for r in col if r in module.devices]
        if dev_refs:
            semantics_blocks.append(
                {
                    "name": f"col_{col_idx}",
                    "role": "degauged_column",
                    "devices": dev_refs,
                }
            )
    return DegaugedSchematic(
        intent_notes=notes,
        mid_rails=mid_rails,
        plan=plan,
        semantics_blocks=semantics_blocks,
    )


__all__ = ["DegaugedSchematic", "degauge_xschem_sch"]
