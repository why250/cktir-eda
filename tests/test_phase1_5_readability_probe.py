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
