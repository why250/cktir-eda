"""Unit tests for src/cktir_eda/g2_review_pack.py."""

from __future__ import annotations

import base64
from dataclasses import replace
from pathlib import Path

import pytest

from cktir_eda.g2_review_pack import (
    G2ReviewRecord,
    evaluate_record_blockers,
    render_g2_review_pack_html,
    write_g2_review_pack,
)

_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
# SVG includes xmlns="http://www.w3.org/2000/svg" to verify base64 embedding leaves zero http:// in HTML.
_SVG_SAMPLE = '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20"/></svg>'


def _make_clean_record(tmp_path: Path, *, block_id: str = "blk_a", benchmark_set: str = "A") -> G2ReviewRecord:
    native = tmp_path / f"{block_id}_native.svg"
    native.write_text(_SVG_SAMPLE, encoding="utf-8")
    human_ref: Path | None = None
    if benchmark_set == "A":
        human_ref = tmp_path / f"{block_id}_ref.png"
        human_ref.write_bytes(_PNG_1X1)
    return G2ReviewRecord(
        block_id=block_id,
        top_module=f"{block_id}_top",
        pdk="mock_pdk",
        benchmark_set=benchmark_set,
        native_svg_or_png=native,
        human_ref_svg_or_png=human_ref,
        g1_svs_ok=True,
        wire_preserved_ratio=1.0,
        geom_source="geom_plan_v2",
    )


def test_deterministic_html_and_zero_external_urls(tmp_path: Path) -> None:
    rec_a = _make_clean_record(tmp_path, block_id="mixer", benchmark_set="A")
    rec_b = _make_clean_record(tmp_path, block_id="tcoil", benchmark_set="B")
    html1 = render_g2_review_pack_html([rec_a, rec_b])
    html2 = render_g2_review_pack_html([rec_b, rec_a])
    assert html1 == html2
    assert "http://" not in html1.lower() and "https://" not in html1.lower() and "//cdn" not in html1.lower()
    assert "data:image/svg+xml;base64," in html1 and "data:image/png;base64," in html1
    assert "OVERALL: PASS" in html1


def test_set_a_paired_and_set_b_single_pane_rendering(tmp_path: Path) -> None:
    rec_a = _make_clean_record(tmp_path, block_id="lpf", benchmark_set="A")
    rec_b = _make_clean_record(tmp_path, block_id="vco", benchmark_set="B")
    out = render_g2_review_pack_html([rec_a, rec_b])
    assert 'class="panes-set-a"' in out and "Human Reference (Set A Blind Ref)" in out
    assert 'class="panes-set-b"' in out and "Native Xschem Real-PDK Render (Set B)" in out
    assert 'type="checkbox"' in out


@pytest.mark.parametrize(
    ("overrides", "expected_token"),
    [
        ({"collision_count": 2}, "collision_count=2"),
        ({"isolated_device_count": 1}, "isolated_device_count=1"),
        ({"pin_mismatch_count": 3}, "pin_mismatch_count=3"),
        ({"geom_source": "auto_sketch"}, "fallback geom_source=auto_sketch"),
        ({"g1_svs_ok": False}, "G1 SVS failed"),
        ({"wire_preserved_ratio": 0.91}, "wire_preserved_ratio=0.910"),
    ],
)
def test_blocked_badges_for_failure_conditions(tmp_path: Path, overrides: dict, expected_token: str) -> None:
    base = _make_clean_record(tmp_path, block_id="blk_fail", benchmark_set="B")
    rec = replace(base, **overrides)
    assert any(expected_token in b for b in evaluate_record_blockers(rec))
    out = render_g2_review_pack_html([rec])
    assert "OVERALL: BLOCKED" in out and "badge-blocked" in out and expected_token in out


def test_write_g2_review_pack_escaping_and_missing_asset(tmp_path: Path) -> None:
    rec = G2ReviewRecord(
        block_id="<script>alert(1)</script>",
        top_module="top",
        pdk="mock_pdk",
        benchmark_set="B",
        native_svg_or_png=tmp_path / "does_not_exist.png",
        g1_svs_ok=True,
    )
    out_file = write_g2_review_pack([rec], tmp_path / "nested" / "g2_review_pack.html")
    assert out_file.is_file()
    content = out_file.read_text(encoding="utf-8")
    assert "<script>" not in content and "&lt;script&gt;alert(1)&lt;/script&gt;" in content
    assert "Missing asset: does_not_exist.png" in content
