"""Unit tests for Phase 1.5 Track 3 readability metrics probe and Option C CLI flags."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from cktir_eda.xschem_readability import (
    analyze_xschem_project,
    analyze_xschem_sheet,
    check_readability_thresholds,
)


def _load_verifier_module():
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "verify_serdes_native_xschem.py"
    spec = importlib.util.spec_from_file_location("verify_serdes_native_xschem", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_analyze_xschem_project_counts_stubs_real_wires_and_wrappers(tmp_path: Path) -> None:
    (tmp_path / "serdes_nfet.sch").write_text(
        "\n".join([
            "v {xschem version=3.4.5 file_version=1.2}",
            "C {sky130_fd_pr/nfet_01v8.sym} 440 200 0 0 {name=M1 model=nfet_01v8}",
            "N 420 200 400 200 {lab=g}",
            "C {devices/lab_pin.sym} 400 200 0 0 {name=l_1 lab=g}",
        ]) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "top.sch").write_text(
        "\n".join([
            "v {xschem version=3.4.5 file_version=1.2}",
            "C {serdes_nfet.sym} 440 200 0 0 {name=Xip}",
            "C {sky130_fd_pr/res_high_po_2p85.sym} 920 200 0 0 {name=R1}",
            "N 460 170 920 170 {lab=outn}",
            "N 420 200 400 200 {lab=inp}",
            "C {devices/lab_pin.sym} 400 200 0 0 {name=l_1 lab=inp}",
        ]) + "\n",
        encoding="utf-8",
    )

    sheet = analyze_xschem_sheet(
        tmp_path / "top.sch",
        wrapper_syms=frozenset({"serdes_nfet.sym"}),
        tier1_nets=frozenset({"outn", "inp"}),
    )
    assert sheet["total_wires"] == 2
    assert sheet["stub_wires"] == 1
    assert sheet["real_wires"] == 1
    assert sheet["stub_ratio"] == 0.5
    assert sheet["tier1_routed_ratio"] == 0.5
    assert sheet["wrapper_box_count"] == 1
    assert sheet["x_columns"] == [440, 920]

    proj = analyze_xschem_project(tmp_path, "top")
    assert proj["sheet_count"] == 2
    assert proj["total_wires"] == 3
    assert proj["stub_wires"] == 2
    assert proj["real_wires"] == 1
    assert proj["wrapper_box_count"] == 1
    assert proj["wrapper_syms"] == ["serdes_nfet.sym"]

    issues = check_readability_thresholds(proj)
    assert any("stub_ratio" in msg for msg in issues)
    assert any("wrapper_box_count" in msg for msg in issues)


def test_verifier_cli_supports_option_c_geometry_source_and_readability_flags(tmp_path: Path) -> None:
    verifier = _load_verifier_module()
    icproj = tmp_path / "ctle_5g.icproj.json"
    args = verifier.parse_args([
        "--blocks", "ctle_5g",
        "--geometry-source", str(icproj),
        "--enforce-readability",
        "--no-inline-wrappers",
    ])
    assert args.geometry_source == icproj
    assert args.enforce_readability is True
    assert args.no_inline_wrappers is True


def test_check_readability_thresholds_blocks_silent_auto_sketch_fallback() -> None:
    clean_metrics = {"stub_ratio": 0.1, "tier1_routed_ratio": 0.95, "wrapper_box_count": 0}
    assert check_readability_thresholds(clean_metrics, fallback_auto_sketch=False) == []
    issues = check_readability_thresholds(clean_metrics, fallback_auto_sketch=True)
    assert len(issues) == 1
    assert "auto_sketch" in issues[0]


def test_verifier_cli_accepts_geom_json_geometry_source(tmp_path: Path) -> None:
    verifier = _load_verifier_module()
    geom = tmp_path / "serdes_rx_ctle_shunt_5g_pdk.geom.json"
    args = verifier.parse_args([
        "--blocks", "ctle_5g",
        "--geometry-source", str(geom),
        "--enforce-readability",
    ])
    assert args.geometry_source == geom
    assert args.enforce_readability is True


def test_signal_stub_ratio_and_collision_count_with_rail_syms(tmp_path: Path) -> None:
    from cktir_eda.xschem_sym import render_xschem_rail_sym

    vdd_sym = render_xschem_rail_sym("vdd")
    gnd_sym = render_xschem_rail_sym("gnd")
    assert "global=" not in vdd_sym and "global=" not in gnd_sym
    assert "type=label" in vdd_sym and "type=label" in gnd_sym

    (tmp_path / "blk.sch").write_text(
        "\n".join([
            "v {xschem version=3.4.5 file_version=1.2}",
            "N 100 100 200 100 {lab=sig}",
            "N 100 200 100 220 {lab=vss}",
            "C {cktir_gnd.sym} 100 220 0 0 {name=l_1 lab=vss}",
            "N 150 80 150 100 {lab=other}",  # T-junction short onto sig interior
        ]) + "\n",
        encoding="utf-8",
    )
    sheet = analyze_xschem_sheet(tmp_path / "blk.sch")
    assert sheet["total_wires"] == 3
    assert sheet["power_stub_wires"] == 1
    assert sheet["signal_stub_wires"] == 0
    assert sheet["signal_stub_ratio"] == 0.0
    assert sheet["collision_count"] == 1
    issues = check_readability_thresholds(sheet, use_signal_stub_ratio=True)
    assert any("collision_count=1" in m for m in issues)
    assert not any("signal_stub_ratio" in m for m in issues)

    (tmp_path / "cross_ok.sch").write_text(
        "\n".join([
            "v {xschem version=3.4.5 file_version=1.2}",
            "N 100 100 200 100 {lab=sig}",
            "N 150 80 150 120 {lab=other}",  # pure crossing, no endpoint on foreign segment
        ]) + "\n",
        encoding="utf-8",
    )
    assert analyze_xschem_sheet(tmp_path / "cross_ok.sch")["collision_count"] == 0

    (tmp_path / "iso.sch").write_text(
        "\n".join([
            "v {xschem version=3.4.5 file_version=1.2}",
            "C {sky130_fd_pr/pfet_01v8.sym} 200 200 0 0 {name=Miso}",
            "N 220 170 220 150 {lab=outp_b}",
            "C {devices/lab_pin.sym} 220 150 0 0 {name=l_1 lab=outp_b}",
            "N 220 230 220 250 {lab=vdd}",
            "C {cktir_vdd.sym} 220 250 0 0 {name=l_2 lab=vdd}",
        ]) + "\n",
        encoding="utf-8",
    )
    iso_res = analyze_xschem_sheet(tmp_path / "iso.sch")
    assert iso_res["isolated_device_count"] == 1
    assert iso_res["isolated_devices"] == ["Miso"]
    iso_issues = check_readability_thresholds(iso_res, use_signal_stub_ratio=True)
    assert any("isolated_device_count=1" in m for m in iso_issues)
