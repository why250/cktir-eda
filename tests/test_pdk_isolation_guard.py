"""Architectural isolation guard (PR-4) and multi-PDK parity/round-trip regression tests.

Enforces the #101 two-layer contract: PDK-agnostic core modules must never hardcode
PDK-specific symbol prefixes, model names, or `.lib` paths — all PDK knowledge lives in
``src/cktir_eda/pdk_profile.py`` (or runtime-registered ``PdkProfile`` plugins).
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest
from _xschem_test_geom import make_module_geometry_plan
from cktir.model import Design, Device, Module, Port

from cktir_eda import (
    BasePdkProfile,
    PdkSimConfig,
    XschemBackend,
    register_pdk_profile,
    verify_xschem_extraction,
)
from cktir_eda.ngspice_ac_parity import build_ac_testbench
from cktir_eda.ngspice_dynamic_parity import build_tran_testbench
from cktir_eda.ngspice_parity import build_op_testbench
from cktir_eda.pdk_profile import unregister_pdk_profile

REPO_ROOT = Path(__file__).resolve().parent.parent

PDK_AGNOSTIC_CORE_MODULES: tuple[str, ...] = (
    "src/cktir_eda/fidelity_bridge.py",
    "src/cktir_eda/fidelity_routes.py",
    "src/cktir_eda/xschem_fidelity.py",
    "src/cktir_eda/xschem_extract.py",
    "src/cktir_eda/xschem_project.py",
    "src/cktir_eda/xschem_gui_tb.py",
    "src/cktir_eda/ngspice_parity.py",
    "src/cktir_eda/ngspice_ac_parity.py",
    "src/cktir_eda/ngspice_dynamic_parity.py",
)

FORBIDDEN_PDK_TOKENS: tuple[str, ...] = (
    "sky130_fd_pr",
    "sky130.lib.spice",
    "sky130a",
    "sg13g2_pr",
    "ihp-sg13g2",
    "gf180mcu_fd_pr",
    "gf180mcud",
    "svaricap",
    "rfcmim",
)


def _iter_non_docstring_string_literals(tree: ast.AST) -> list[tuple[int, str]]:
    """Collect all string constant literals in *tree* excluding module/class/function docstrings."""
    docstring_nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstring_nodes.add(id(first.value))
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstring_nodes
        ):
            out.append((node.lineno, node.value))
    return out


def test_pdk_agnostic_core_modules_contain_no_hardcoded_pdk_literals() -> None:
    """Guardrail: core geometry, extraction, project, and parity modules must stay PDK-agnostic."""
    violations: list[str] = []
    for rel_path in PDK_AGNOSTIC_CORE_MODULES:
        file_path = REPO_ROOT / rel_path
        assert file_path.is_file(), f"Missing core module: {rel_path}"
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=rel_path)
        for lineno, literal in _iter_non_docstring_string_literals(tree):
            low = literal.lower()
            for tok in FORBIDDEN_PDK_TOKENS:
                if tok in low:
                    violations.append(f"{rel_path}:{lineno} contains hardcoded PDK literal {tok!r}: {literal!r}")
    assert not violations, "PDK coupling leaked into core modules:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    ("pdk", "corner", "expected_lib"),
    [
        ("sky130", "tt", ".lib /foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice tt"),
        ("ihp_sg13g2", "tt", ".lib /foss/pdks/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib mos_tt"),
        ("ihp_sg13g2", "mos_ss", ".lib /foss/pdks/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib mos_ss"),
        ("gf180mcu", "tt", ".include /foss/pdks/gf180mcuD/libs.tech/ngspice/design.ngspice"),
    ],
)
def test_ngspice_parity_builders_emit_pdk_profile_lib_headers(
    pdk: str, corner: str, expected_lib: str
) -> None:
    spice = """.subckt AMP IN OUT VDD VSS CLK
R1 IN OUT 1k
.ends AMP
"""
    op_bench, _, _ = build_op_testbench("AMP", spice, pdk_root="/foss/pdks", corner=corner, pdk=pdk)
    ac_bench, _, _, _ = build_ac_testbench(
        "AMP", spice, table_filename="ac.dat", pdk_root="/foss/pdks", corner=corner, pdk=pdk
    )
    tran_bench, _, _, _ = build_tran_testbench(
        "AMP", spice, table_filename="tran.dat", pdk_root="/foss/pdks", corner=corner, pdk=pdk
    )
    assert expected_lib in op_bench
    assert expected_lib in ac_bench
    assert expected_lib in tran_bench


def test_extract_pdk_sym_metrics_script_parses_numeric_geometry(tmp_path: Path) -> None:
    scripts_dir = REPO_ROOT / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from extract_pdk_sym_metrics import extract_directory_metrics

    sym_dir = tmp_path / "sg13g2_pr"
    sym_dir.mkdir()
    (sym_dir / "demo_nmos.sym").write_text(
        """v {xschem version=3.4.5 file_version=1.2}
G {}
K {type=nmos}
L 4 -20 -30 20 -30 {}
L 4 20 -30 20 30 {}
B 5 17.5 -32.5 22.5 -27.5 {name=D dir=inout}
B 5 -22.5 -2.5 -17.5 2.5 {name=G dir=in}
B 5 17.5 27.5 22.5 32.5 {name=S dir=inout}
B 5 17.5 -2.5 22.5 2.5 {name=B dir=in}
T {@name} 25 -10 0 0 0.2 0.2 {}
""",
        encoding="utf-8",
    )
    table = extract_directory_metrics(sym_dir, lib_prefix="sg13g2_pr")
    entry = table["sg13g2_pr/demo_nmos.sym"]
    assert entry["pin_offsets"] == {"D": [20.0, -30.0], "G": [-20.0, 0.0], "S": [20.0, 30.0], "B": [20.0, 0.0]}
    assert entry["body_bbox"] == [-20.0, -30.0, 20.0, 30.0]
    assert len(entry["label_keepout_boxes"]) == 1


def test_fourth_mock_pdk_full_materialize_extract_svs_roundtrip_without_core_edits(tmp_path: Path) -> None:
    """Adding a 4th PDK via register_pdk_profile() round-trips end-to-end with zero core edits."""

    class _MockFdx22Profile(BasePdkProfile):
        name = "mock_fdx22"
        model_prefixes = ("fdx22_",)
        sym_lib_prefixes = ("fdx22_pr/",)
        sim = PdkSimConfig(
            pdk_env_name="fdx22",
            xschem_lib_relpath="fdx22/libs.tech/xschem",
            ngspice_lib_relpath="fdx22/libs.tech/ngspice",
            default_lib_directive=".lib $::env(PDK_ROOT)/fdx22/models/top.lib tt",
        )

    register_pdk_profile(_MockFdx22Profile())
    try:
        mod = Module(
            name="FDX_INV",
            kind="module",
            ports={
                "IN": Port("IN", "in"),
                "OUT": Port("OUT", "out"),
                "VDD": Port("VDD", "inout"),
                "VSS": Port("VSS", "inout"),
            },
            devices={
                "MP1": Device(
                    "MP1",
                    "pmos",
                    "svt",
                    {"S": "VDD", "G": "IN", "D": "OUT", "B": "VDD"},
                    params={"md": "fdx22_pfet_svt", "w": "2u", "l": "22n"},
                ),
                "MN1": Device(
                    "MN1",
                    "nmos",
                    "svt",
                    {"D": "OUT", "G": "IN", "S": "VSS", "B": "VSS"},
                    params={"md": "fdx22_nfet_svt", "w": "1u", "l": "22n"},
                ),
            },
        )
        design = Design(root=mod, modules={"FDX_INV": mod})
        plan = make_module_geometry_plan(mod, pdk="mock_fdx22")
        out_dir = tmp_path / "xschem"
        XschemBackend().materialize(design, out_dir, geometry_plan={"FDX_INV": plan})

        sch = out_dir / "FDX_INV.sch"
        sch_text = sch.read_text(encoding="utf-8")
        assert "fdx22_pr/fdx22_pfet_svt.sym" in sch_text
        assert "fdx22_pr/fdx22_nfet_svt.sym" in sch_text
        assert "$env(PDK_ROOT)/fdx22/libs.tech/xschem" in (out_dir / "xschemrc").read_text(encoding="utf-8")

        res = verify_xschem_extraction(design, sch, tmp_path / "svs", require_native=False, allow_port_rename=True)
        assert res.equivalent, res.summary
    finally:
        unregister_pdk_profile("mock_fdx22")
