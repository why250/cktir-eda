"""Offline contract tests for scripts/build_pages_showcase.py."""
from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = REPO_ROOT / "scripts" / "build_pages_showcase.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("_cktir_eda_pages_builder", BUILDER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_offline_pages_showcase_build_and_manifest(tmp_path: Path) -> None:
    builder = _load_builder()
    out_dir = tmp_path / "_site"
    manifest = builder.build_showcase(
        out_dir=out_dir,
        cktir_repo=None,
        serdes_repo=None,
        render_mode="none",
        skip_ngspice=True,
    )

    assert manifest["mode"] == "offline"
    summary = manifest["summary"]
    assert summary["serdes_total"] == 1
    assert summary["serdes_passed"] == 1
    assert summary["matrix_total"] == 16
    assert summary["matrix_passed"] == 16

    manifest_file = out_dir / "manifest.json"
    index_file = out_dir / "index.html"
    assert manifest_file.is_file()
    assert index_file.is_file()
    parsed = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert parsed["summary"] == summary

    sample_names = [f["name"] for f in manifest["serdes_tasks"][0]["sample_files"]]
    assert "SERDES_TCOIL_CTLE_TOP.ckt.json" in sample_names
    assert "SERDES_TCOIL_CTLE_TOP.sch" in sample_names
    assert "xschemrc" in sample_names

    html_text = index_file.read_text(encoding="utf-8")
    assert "cktir-eda" in html_text
    assert "SERDES_TCOIL_CTLE_TOP" in html_text
    assert "svg-modal" in html_text
    assert manifest["all_bundle_zip"] in html_text
    assert len(manifest["migration_hops"]) == 4
    assert all(h["svs_equivalent"] for h in manifest["migration_hops"])


def test_offline_pages_bundles_are_deterministic_and_valid(tmp_path: Path) -> None:
    builder = _load_builder()
    out1 = tmp_path / "site1"
    out2 = tmp_path / "site2"

    m1 = builder.build_showcase(out_dir=out1, render_mode="none", skip_ngspice=True)
    m2 = builder.build_showcase(out_dir=out2, render_mode="none", skip_ngspice=True)

    zip1 = out1 / m1["all_bundle_zip"]
    zip2 = out2 / m2["all_bundle_zip"]
    assert zip1.is_file() and zip2.is_file()
    assert zip1.read_bytes() == zip2.read_bytes()

    task_zip = out1 / m1["serdes_tasks"][0]["bundle_zip"]
    assert task_zip.is_file()
    with zipfile.ZipFile(task_zip) as zf:
        names = set(zf.namelist())
        assert "SERDES_TCOIL_CTLE_TOP.sch" in names
        assert "xschemrc" in names
        assert "CTLE_STAGE.sym" in names
        assert "cktir_mutual.sym" in names
        for info in zf.infolist():
            assert info.date_time == (2026, 1, 1, 0, 0, 0)


def test_curated_serdes_semantic_plans_are_valid_v2() -> None:
    plans_dir = REPO_ROOT / "scripts" / "semantic_plans"
    plan_files = sorted(plans_dir.glob("*.plan.json"))
    assert len(plan_files) == 12
    for pf in plan_files:
        doc = json.loads(pf.read_text(encoding="utf-8"))
        assert doc["schema"] == "semantic-layout-plan-v2"
        assert doc.get("circuit_role")
        assert isinstance(doc.get("placements"), list) and len(doc["placements"]) >= 1


def test_pfd_plan_has_no_stub_net_degeneration() -> None:
    pfd_plan = REPO_ROOT / "scripts" / "semantic_plans" / "sky130_serdes_pfd_5g.plan.json"
    doc = json.loads(pfd_plan.read_text(encoding="utf-8"))
    stub_nets = doc.get("net_hints", {}).get("stub_nets", [])
    assert len(stub_nets) == 0


def test_select_best_layout_prefers_higher_calibrated_score() -> None:
    builder = _load_builder()
    plan_low = ("plan_svg", "semantic-layout-plan-v2", 21.0)
    auto_high = ("auto_svg", "auto", 75.7)
    chosen = builder._select_best_layout(plan_low, auto_high)
    assert chosen == auto_high

    plan_high = ("plan_svg", "semantic-layout-plan-v2", 96.6)
    auto_low = ("auto_svg", "auto", 91.2)
    assert builder._select_best_layout(plan_high, auto_low) == plan_high
    assert builder._select_best_layout(None, auto_low) == auto_low


def test_sg13g2_reference_svg_and_comparison_manifest(tmp_path: Path) -> None:
    """Offline synthetic SG13G2 checkout renders .sch reference SVGs and comparison HTML tab."""
    sg_repo = tmp_path / "sg13g2_mock"
    sch_dir = sg_repo / "xschem" / "loop-filter"
    sp_dir = sg_repo / "spice"
    sch_dir.mkdir(parents=True)
    sp_dir.mkdir(parents=True)

    (sp_dir / "LOOP_FILTER.spice").write_text(
        "\n".join(
            [
                "** subckt LOOP_FILTER",
                ".subckt LOOP_FILTER IN OUT GND",
                "R1 IN OUT 1k",
                "C1 OUT GND 10p",
                ".ends",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (sch_dir / "LOOP_FILTER.sch").write_text(
        "\n".join(
            [
                "v {xschem version=3.4.8 file_version=1.3}",
                "G {}",
                "K {}",
                "V {}",
                "S {}",
                "E {}",
                "P 4 5 -120 -80 140 -80 140 80 -120 80 -120 -80 {}",
                "T {Loop Filter} -110 -60 0 0 0.4 0.4 {}",
                "N -80 0 -30 0 {lab=IN}",
                "N 30 0 80 0 {lab=OUT}",
                "N 80 0 80 20 {lab=OUT}",
                "N 80 80 80 100 {lab=GND}",
                "C {ipin.sym} -80 0 0 0 {name=p1 lab=IN}",
                "C {opin.sym} 80 0 0 0 {name=p2 lab=OUT}",
                "C {sg13g2_pr/rppd.sym} 0 0 1 0 {name=R1 w=1u l=2u}",
                "C {sg13g2_pr/cap_cmim.sym} 80 50 0 0 {name=C1 w=5u l=5u}",
                "C {gnd.sym} 80 100 0 0 {name=l1 lab=GND}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    builder = _load_builder()
    out_dir = tmp_path / "_site_sg"
    manifest = builder.build_showcase(
        out_dir=out_dir,
        cktir_repo=None,
        serdes_repo=None,
        sg13g2_repo=sg_repo,
        render_mode="none",
        skip_ngspice=True,
    )

    assert manifest["summary"]["sg13g2_total"] == 1
    assert len(manifest["sg13g2_tasks"]) == 1
    task = manifest["sg13g2_tasks"][0]
    assert task["module"] == "LOOP_FILTER"
    assert task["sch_device_count"] == 2
    assert task["sch_instance_count"] == 0
    assert task["ref_svg"] == "assets/sg13g2_ref/sg13g2_loop_filter.svg"
    ref_svg_file = out_dir / task["ref_svg"]
    assert ref_svg_file.is_file()
    svg_txt = ref_svg_file.read_text(encoding="utf-8")
    assert "Loop Filter" in svg_txt
    assert "<polyline" in svg_txt

    html_txt = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "SG13G2 PLL vs Reference (1)" in html_txt
    assert "SG13_TASKS" in html_txt
    assert "assets/sg13g2_ref/sg13g2_loop_filter.svg" in html_txt

    if importlib.util.find_spec("cktir_flow") is not None:
        flow_out = tmp_path / "_site_sg_flow"
        m_flow = builder.build_showcase(
            out_dir=flow_out,
            cktir_repo=None,
            serdes_repo=None,
            sg13g2_repo=sg_repo,
            render_mode="flow",
            skip_ngspice=True,
        )
        t_flow = m_flow["sg13g2_tasks"][0]
        assert t_flow["flow_svg"] == "assets/sg13g2_flow/sg13g2_loop_filter.svg"
        assert (flow_out / t_flow["flow_svg"]).is_file()
        assert t_flow["hard_gates_passed"] is True
        assert t_flow["flow_score"] is not None
