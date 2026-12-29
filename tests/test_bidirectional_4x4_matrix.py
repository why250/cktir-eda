"""F4 tests: Full 4x4 Bidirectional EDA Compatibility Matrix, entry-point discovery, L2 ngspice DC parity, and guardrails."""
from __future__ import annotations

import ast
import json
import shutil
import sys
from pathlib import Path

import pytest
from _xschem_test_geom import make_design_geometry_plans
from cktir.backend import SpiceBackend, get_backend, register_backend
from cktir.frontend import SpiceFrontend, discover_frontends, get_frontend, list_frontends, register_frontend
from cktir.interop_matrix import evaluate_interop_pair
from cktir.parser import load_design
from cktir.svs import check_svs

from cktir_eda import (
    KiCadBackend,
    KiCadFrontend,
    LTspiceBackend,
    LTspiceFrontend,
    XschemBackend,
    XschemFrontend,
)

CKTIR_REPO = Path(__file__).resolve().parents[2] / "cktir"
BENCH_OTA = CKTIR_REPO / "benchmarks" / "analog_ip" / "01_five_t_ota.ckt.json"
TB_DIFF = CKTIR_REPO / "examples" / "tb_diff_ac.ckt.json"
SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "cktir_eda"

EDAS = ("spice", "xschem", "kicad", "ltspice")
PAIRS = [(src, dst) for src in EDAS for dst in EDAS]


def _ensure_registered() -> None:
    register_backend(SpiceBackend())
    register_backend(XschemBackend())
    register_backend(KiCadBackend())
    register_backend(LTspiceBackend())
    register_frontend(SpiceFrontend())
    register_frontend(XschemFrontend())
    register_frontend(KiCadFrontend())
    register_frontend(LTspiceFrontend())


def _materialize_eda(design, eda: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    if eda == "spice":
        sp = out_dir / f"{design.root.name}.sp"
        sp.write_text(get_backend("spice").emit_netlist(design), encoding="utf-8")
        return sp
    if eda == "xschem":
        written = list(get_backend(eda).materialize(design, out_dir, geometry_plan=make_design_geometry_plans(design)))
    else:
        written = list(get_backend(eda).materialize(design, out_dir))
    suffix_map = {"xschem": ".sch", "kicad": ".kicad_sch", "ltspice": ".asc"}
    return next(p for p in written if p.suffix == suffix_map[eda] and p.stem == design.root.name)


@pytest.mark.parametrize(("src_eda", "dst_eda"), PAIRS, ids=[f"{s}_to_{d}" for s, d in PAIRS])
def test_4x4_bidirectional_compatibility_matrix(tmp_path: Path, src_eda: str, dst_eda: str) -> None:
    _ensure_registered()
    seed = load_design(BENCH_OTA)
    assert seed.ok

    # 1. Produce a native source artifact in src_eda
    src_artifact = _materialize_eda(seed, src_eda, tmp_path / f"seed_{src_eda}")
    # 2. Import src_eda -> CktIR
    imported_files = get_frontend(src_eda).import_project(src_artifact, tmp_path / f"ir_from_{src_eda}")
    ir_design = load_design(imported_files[0])
    assert ir_design.ok, f"Import from {src_eda} failed: {[d.message for d in ir_design.diagnostics]}"

    # 3. Materialize CktIR -> dst_eda
    dst_artifact = _materialize_eda(ir_design, dst_eda, tmp_path / f"mat_{dst_eda}")
    # 4. Re-import dst_eda -> CktIR and verify 1-WL SVS
    reimp_files = get_frontend(dst_eda).import_project(dst_artifact, tmp_path / f"reimp_{dst_eda}")
    reimp_design = load_design(reimp_files[0])
    assert reimp_design.ok, f"Reimport from {dst_eda} failed: {[d.message for d in reimp_design.diagnostics]}"

    svs = check_svs(seed, reimp_design, allow_port_rename=True)
    assert svs.equivalent is True, f"{src_eda}->{dst_eda} SVS failed: {svs.summary} {svs.mismatches[:3]}"


@pytest.mark.parametrize(
    ("eda", "ext_payload"),
    [
        ("xschem", {"symbol": "custom_pdk/nfet_01v8.sym", "attrs": {"tag": "pair"}}),
        ("kicad", {"lib_id": "Custom:Q_NMOS_4P", "footprint": "Package_TO_SOT_SMD:SOT-23"}),
        ("ltspice", {"symbol": "nmos4_custom", "spice_model": "NMOS_LVT"}),
    ],
)
def test_lossless_extensions_roundtrip_all_three_edas(tmp_path: Path, eda: str, ext_payload: dict[str, object]) -> None:
    _ensure_registered()
    doc = json.loads(BENCH_OTA.read_text(encoding="utf-8"))
    doc["extensions"] = {eda: {"devices": {"M1": ext_payload}}}
    p_src = tmp_path / f"ota_{eda}.ckt.json"
    p_src.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    design = load_design(p_src)
    assert design.ok

    art = _materialize_eda(design, eda, tmp_path / f"mat_{eda}")
    reimp = load_design(get_frontend(eda).import_project(art, tmp_path / f"reimp_{eda}")[0])
    assert reimp.ok
    assert check_svs(design, reimp, allow_port_rename=True).equivalent is True
    got = reimp.root.extensions[eda]["devices"]["M1"]
    for k, v in ext_payload.items():
        assert got[k] == v


def test_discover_frontends_and_ngspice_l2_parity(tmp_path: Path) -> None:
    discover_frontends(force=True)
    frontends = list_frontends()
    for name in ("kicad", "ltspice", "spice", "xschem"):
        assert name in frontends

    if shutil.which("ngspice") is not None and TB_DIFF.is_file():
        tb = load_design(TB_DIFF)
        rep = evaluate_interop_pair(tb, "spice", tmp_path / "l2_spice", frontend_name="spice", run_l2=True)
        assert rep.l1_topology_svs is True
        assert rep.l2_electrical_parity is True
        assert rep.l2_reason == "match"
        assert rep.tier == "L2"


def test_architecture_guardrails_loc_and_zero_extra_deps() -> None:
    allowed = set(sys.stdlib_module_names) | {"cktir", "cktir_eda"}
    violations: list[str] = []
    oversized: list[tuple[str, int]] = []
    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        nb = sum(1 for ln in py_file.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#"))
        if nb > 600:
            oversized.append((py_file.name, nb))
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] not in allowed:
                        violations.append(f"{py_file.name}:{alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.split(".")[0] not in allowed:
                    violations.append(f"{py_file.name}:{node.module}")
    assert oversized == [], f"Modules exceeding 600 LOC: {oversized}"
    assert violations == [], f"Unexpected third-party imports: {violations}"


@pytest.mark.parametrize("eda", ["xschem", "kicad", "ltspice"])
def test_cli_import_project_autodetect_bidirectional(tmp_path: Path, eda: str) -> None:
    from cktir.cli import main as cli_main

    _ensure_registered()
    seed = load_design(BENCH_OTA)
    art = _materialize_eda(seed, eda, tmp_path / f"cli_src_{eda}")
    out_dir = tmp_path / f"cli_ir_{eda}"
    assert cli_main(["import-project", str(art), "-o", str(out_dir)]) == 0
    reimp = load_design(out_dir / f"{seed.root.name.lower()}.ckt.json")
    assert reimp.ok
    assert check_svs(seed, reimp, allow_port_rename=True).equivalent is True


def test_kicad_and_ltspice_preserve_mos_multiplier_m_and_nf(tmp_path: Path) -> None:
    """Regression test: MOSFET m/nf multipliers survive native KiCad (.kicad_sch/.net) and LTspice (.asc) roundtrip."""
    from cktir import check_svs, load_design, parse_design_dict

    from cktir_eda import KiCadBackend, KiCadFrontend, LTspiceBackend, LTspiceFrontend

    design = parse_design_dict({
        "$schema": "cktir/v0.2",
        "module": "DIFF_MULT",
        "kind": "module",
        "ports": {
            "VDD": "inout power v=1.8",
            "VSS": "inout power v=0",
            "INP": "in signal",
            "INM": "in signal",
            "VBIAS": "in bias",
            "OUT": "out signal",
        },
        "devices": {
            "M1": "nmos (N1 INM TAIL B=VSS) w=20u l=180n nf=4",
            "M2": "nmos (OUT INP TAIL B=VSS) w=20u l=180n nf=4",
            "M3": "pmos (N1 N1 VDD B=VDD) w=10u l=300n",
            "M4": "pmos (OUT N1 VDD B=VDD) w=10u l=300n",
            "M5": "nmos (TAIL VBIAS VSS B=VSS) w=30u l=500n m=2",
            "C1": "cap (OUT VSS) 500f",
        },
    })
    assert design.ok

    # KiCad .kicad_sch and .net
    k_dir = tmp_path / "kicad"
    k_written = KiCadBackend().materialize(design, k_dir)
    for ext in (".kicad_sch", ".net"):
        art = next(p for p in k_written if p.suffix == ext)
        reimp = load_design(KiCadFrontend().import_project(art, tmp_path / f"re_k_{ext[1:]}")[0])
        svs = check_svs(design, reimp, allow_port_rename=True)
        assert svs.equivalent, f"KiCad {ext} SVS failed: {svs.summary} {svs.mismatches}"
        assert reimp.root.devices["M5"].params.get("m") == "2"
        assert reimp.root.devices["M1"].params.get("nf") == "4"

    # LTspice .asc
    l_dir = tmp_path / "ltspice"
    l_written = LTspiceBackend().materialize(design, l_dir)
    asc = next(p for p in l_written if p.suffix == ".asc")
    reimp_l = load_design(LTspiceFrontend().import_project(asc, tmp_path / "re_lt")[0])
    svs_l = check_svs(design, reimp_l, allow_port_rename=True)
    assert svs_l.equivalent, f"LTspice .asc SVS failed: {svs_l.summary} {svs_l.mismatches}"
    assert reimp_l.root.devices["M5"].params.get("m") == "2"
    assert reimp_l.root.devices["M1"].params.get("nf") == "4"
