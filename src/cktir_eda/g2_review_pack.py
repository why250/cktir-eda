"""Offline-viewable G2-B human review pack HTML generator (pure Python stdlib).

Generates a single deterministic, self-contained `g2_review_pack.html` with zero
external URLs or CDN links. Pairs Set A human reference schematics side-by-side
with real-PDK native Xschem renders (and renders Set B as single-pane cards)
alongside G1/G2 metric cards and a pure-HTML G2-B sign-off checklist.
"""

from __future__ import annotations

import base64
import html
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

_FALLBACK_SOURCES = ("auto_sketch", "_build_minimal_xschem_plans")

_CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#f5f7fa;color:#1b2430;line-height:1.45}
.wrap{max-width:1360px;margin:0 auto;padding:18px}
.banner{padding:16px 20px;border-radius:10px;margin-bottom:18px;border:1px solid #d0d7de;background:#fff}
.banner.status-pass{border-left:6px solid #1a7f37}
.banner.status-blocked{border-left:6px solid #cf222e;background:#fff8f8}
.banner h1{margin:0 0 8px;font-size:1.3rem}
.meta-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:.88rem}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;font-weight:600;font-size:.78rem;background:#eaeef2;color:#24292f}
.pill-pass{background:#dafbe1;color:#116329}
.badge-blocked{background:#ffebe9;color:#a40e26;border:1px solid #ff8182}
.card{background:#fff;border:1px solid #d0d7de;border-radius:10px;padding:16px;margin-bottom:18px}
.card.card-blocked{border-color:#ff8182}
.card-head{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;margin-bottom:10px;align-items:center}
.card-title{font-size:1.05rem;font-weight:700}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:8px;margin:10px 0 14px}
.metric{background:#f6f8fa;border:1px solid #e1e4e8;border-radius:6px;padding:7px 10px;font-size:.82rem}
.metric.bad{background:#fff1f0;border-color:#ff8182;color:#a40e26;font-weight:600}
.metric span{display:block;color:#57606a;font-size:.72rem;text-transform:uppercase}
.panes-set-a{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.panes-set-b{display:grid;grid-template-columns:1fr;gap:12px}
@media (max-width:860px){.panes-set-a{grid-template-columns:1fr}}
.pane{border:1px solid #d8dee4;border-radius:8px;padding:10px;background:#fafbfc}
.pane-label{font-size:.82rem;font-weight:600;margin-bottom:8px;color:#24292f}
.sheet-img{display:block;width:100%;height:auto;max-height:520px;object-fit:contain;background:#fff;border:1px solid #eaeef2;border-radius:4px}
.media-empty{padding:28px 12px;text-align:center;color:#57606a;font-size:.85rem;background:#f6f8fa;border:1px dashed #c9d1d9;border-radius:6px}
.checklist{margin-top:12px;border:1px solid #d8dee4;border-radius:8px;padding:10px 14px;background:#f8fafc}
.checklist legend{font-size:.82rem;font-weight:700;padding:0 6px;color:#24292f}
.checklist label{display:flex;align-items:flex-start;gap:8px;font-size:.84rem;margin:5px 0;cursor:pointer}
"""


@dataclass(frozen=True, slots=True)
class G2ReviewRecord:
    """Per-block metrics and render paths for a G2-B human review pack."""

    block_id: str
    top_module: str
    pdk: str
    benchmark_set: str
    native_svg_or_png: Path | str | None
    human_ref_svg_or_png: Path | str | None = None
    g1_svs_ok: bool = False
    collision_count: int = 0
    isolated_device_count: int = 0
    pin_mismatch_count: int = 0
    wire_preserved_ratio: float = 1.0
    geom_source: str = "geom_plan"


def _is_fallback_geom_source(geom_source: str) -> bool:
    low = geom_source.strip().lower()
    return any(tok in low for tok in _FALLBACK_SOURCES)


def evaluate_record_blockers(
    rec: G2ReviewRecord,
    *,
    min_wire_preserved_ratio: float = 1.0,
) -> list[str]:
    """Return deterministic G2 blocker reasons for a single block record."""
    blockers: list[str] = []
    if not rec.g1_svs_ok:
        blockers.append("G1 SVS failed")
    if _is_fallback_geom_source(rec.geom_source):
        blockers.append(f"fallback geom_source={rec.geom_source}")
    if rec.collision_count > 0:
        blockers.append(f"collision_count={rec.collision_count}")
    if rec.isolated_device_count > 0:
        blockers.append(f"isolated_device_count={rec.isolated_device_count}")
    if rec.pin_mismatch_count > 0:
        blockers.append(f"pin_mismatch_count={rec.pin_mismatch_count}")
    if rec.wire_preserved_ratio < min_wire_preserved_ratio:
        blockers.append(
            f"wire_preserved_ratio={rec.wire_preserved_ratio:.3f}<{min_wire_preserved_ratio:.2f}"
        )
    if rec.benchmark_set.strip().upper() not in {"A", "B"}:
        blockers.append(f"invalid benchmark_set={rec.benchmark_set}")
    return blockers


def _embed_media(path: Path | str | None, alt: str) -> str:
    """Embed `.svg` or `.png` as a base64 data URI (zero external URLs)."""
    if path is None:
        return '<div class="media-empty">No image provided</div>'
    p = Path(path)
    if not p.is_file():
        return f'<div class="media-empty">Missing asset: {html.escape(p.name, quote=True)}</div>'
    ext = p.suffix.lower()
    if ext == ".svg":
        mime = "image/svg+xml"
    elif ext == ".png":
        mime = "image/png"
    else:
        return f'<div class="media-empty">Unsupported asset format: {html.escape(p.name, quote=True)}</div>'
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f'<img class="sheet-img" alt="{html.escape(alt, quote=True)}" src="data:{mime};base64,{b64}">'


def _render_card(rec: G2ReviewRecord, blockers: list[str], min_ratio: float) -> str:
    bset = rec.benchmark_set.strip().upper()
    esc_id = html.escape(rec.block_id, quote=True)
    esc_mod = html.escape(rec.top_module, quote=True)
    esc_pdk = html.escape(rec.pdk, quote=True)
    esc_src = html.escape(rec.geom_source, quote=True)
    status_pill = '<span class="pill badge-blocked">BLOCKED</span>' if blockers else '<span class="pill pill-pass">PASS</span>'
    blocker_pills = "".join(
        f'<span class="pill badge-blocked">{html.escape(b, quote=True)}</span>' for b in blockers
    )

    metrics = [
        ("G1 SVS", "PASS" if rec.g1_svs_ok else "FAIL", not rec.g1_svs_ok),
        ("Collisions", str(rec.collision_count), rec.collision_count > 0),
        ("Isolated Devs", str(rec.isolated_device_count), rec.isolated_device_count > 0),
        ("Pin Mismatches", str(rec.pin_mismatch_count), rec.pin_mismatch_count > 0),
        ("Wire Preserved", f"{rec.wire_preserved_ratio:.3f}", rec.wire_preserved_ratio < min_ratio),
        ("Geom Source", esc_src, _is_fallback_geom_source(rec.geom_source)),
    ]
    metric_html = "".join(
        f'<div class="metric{" bad" if is_bad else ""}"><span>{label}</span>{val}</div>'
        for label, val, is_bad in metrics
    )

    native_img = _embed_media(rec.native_svg_or_png, f"{rec.block_id} native render")
    if bset == "A":
        ref_img = _embed_media(rec.human_ref_svg_or_png, f"{rec.block_id} human reference")
        panes_html = (
            '<div class="panes-set-a">'
            f'<div class="pane"><div class="pane-label">Human Reference (Set A Blind Ref)</div>{ref_img}</div>'
            f'<div class="pane"><div class="pane-label">Native Xschem Real-PDK Render</div>{native_img}</div>'
            "</div>"
        )
        set_a_item = "<label><input type=\"checkbox\"> Set A blind comparison vs. human reference acceptable</label>"
    else:
        panes_html = (
            '<div class="panes-set-b">'
            f'<div class="pane"><div class="pane-label">Native Xschem Real-PDK Render (Set B)</div>{native_img}</div>'
            "</div>"
        )
        set_a_item = ""

    return (
        f'<section class="card{" card-blocked" if blockers else ""}">'
        '<div class="card-head">'
        f'<div class="card-title">{esc_id} <code>({esc_mod})</code></div>'
        f'<div class="meta-row"><span class="pill">PDK: {esc_pdk}</span>'
        f'<span class="pill">Set {html.escape(bset, quote=True)}</span>{status_pill}{blocker_pills}</div>'
        "</div>"
        f'<div class="metrics">{metric_html}</div>'
        f"{panes_html}"
        '<fieldset class="checklist"><legend>G2-B Human Sign-Off Checklist</legend>'
        '<label><input type="checkbox"> Hierarchy &amp; semantic analog blocks recognizable (clean left-to-right flow)</label>'
        '<label><input type="checkbox"> Zero visual overlaps, collisions, or unreadable text labels</label>'
        '<label><input type="checkbox"> Real PDK symbols verified (no auto_sketch grid fallback)</label>'
        f"{set_a_item}"
        '<label><input type="checkbox"> <strong>G2-B Approved by Maintainer</strong></label>'
        "</fieldset></section>"
    )


def render_g2_review_pack_html(
    records: Sequence[G2ReviewRecord],
    *,
    title: str = "G2-B Human Review Pack",
    min_wire_preserved_ratio: float = 1.0,
) -> str:
    """Render deterministic, fully offline `g2_review_pack.html` for a sequence of blocks."""
    ordered = sorted(records, key=lambda r: (r.benchmark_set.strip().upper(), r.block_id, r.top_module))
    evaluated = [(rec, evaluate_record_blockers(rec, min_wire_preserved_ratio=min_wire_preserved_ratio)) for rec in ordered]

    blocked_count = sum(1 for _, blk in evaluated if blk)
    overall_blocked = (not evaluated) or blocked_count > 0
    overall_status = "BLOCKED" if overall_blocked else "PASS"
    set_a_count = sum(1 for r, _ in evaluated if r.benchmark_set.strip().upper() == "A")
    set_b_count = sum(1 for r, _ in evaluated if r.benchmark_set.strip().upper() == "B")

    banner_badges: list[str] = []
    if not evaluated:
        banner_badges.append("no blocks supplied")
    else:
        for rec, blks in evaluated:
            for b in blks:
                banner_badges.append(f"{rec.block_id}: {b}")
    banner_badge_html = "".join(
        f'<span class="pill badge-blocked">{html.escape(b, quote=True)}</span>' for b in banner_badges
    )

    cards_html = "".join(_render_card(rec, blks, min_wire_preserved_ratio) for rec, blks in evaluated)
    esc_title = html.escape(title, quote=True)
    status_cls = "status-blocked" if overall_blocked else "status-pass"
    pill_cls = "badge-blocked" if overall_blocked else "pill-pass"

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc_title}</title><style>{_CSS}</style></head><body><div class=\"wrap\">"
        f'<header class="banner {status_cls}"><h1>{esc_title}</h1>'
        '<div class="meta-row">'
        f'<span class="pill {pill_cls}">OVERALL: {overall_status}</span>'
        f'<span class="pill">Blocks: {len(evaluated)}</span>'
        f'<span class="pill">Passed: {len(evaluated) - blocked_count}</span>'
        f'<span class="pill">Blocked: {blocked_count}</span>'
        f'<span class="pill">Set A: {set_a_count}</span>'
        f'<span class="pill">Set B: {set_b_count}</span>'
        f"{banner_badge_html}</div></header>"
        f"{cards_html}</div></body></html>\n"
    )


def write_g2_review_pack(
    records: Sequence[G2ReviewRecord],
    output_path: Path | str,
    *,
    title: str = "G2-B Human Review Pack",
    min_wire_preserved_ratio: float = 1.0,
) -> Path:
    """Write deterministic `g2_review_pack.html` to `output_path` and return its Path."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        render_g2_review_pack_html(
            records,
            title=title,
            min_wire_preserved_ratio=min_wire_preserved_ratio,
        ),
        encoding="utf-8",
    )
    return out
