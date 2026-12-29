"""M1 tests: Full 4x4 Bidirectional Matrix on SKY130 SerDes T-Coil + CTLE (`K`/`S`/`B` + hierarchy) in KiCad & LTspice."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from _xschem_test_geom import make_design_geometry_plans
from cktir.backend import SpiceBackend, get_backend, register_backend
from cktir.frontend import SpiceFrontend, get_frontend, register_frontend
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
SERDES_SLICE = CKTIR_REPO / "examples" / "cross_eda_migration_showcase" / "fixtures" / "serdes_tcoil_ctle_slice.ckt.json"

EDAS = ("spice", "xschem", "kicad", "ltspice")
PAIRS = [(src, dst) for src in EDAS for dst in EDAS]


def _ensure_registered() -> None:
    for backend in (SpiceBackend(), XschemBackend(), KiCadBackend(), LTspiceBackend()):
        register_backend(backend)
    for frontend in (SpiceFrontend(), XschemFrontend(), KiCadFrontend(), LTspiceFrontend()):
        register_frontend(frontend)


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


def _pick_root_json(files: list[Path], root_name: str) -> Path:
    target = f"{root_name.lower()}.ckt.json"
    for f in files:
        if f.name.lower() == target:
            return f
    return files[0]


@pytest.mark.parametrize(("src_eda", "dst_eda"), PAIRS, ids=[f"{s}_to_{d}" for s, d in PAIRS])
def test_serdes_4x4_bidirectional_matrix(tmp_path: Path, src_eda: str, dst_eda: str) -> None:
    _ensure_registered()
    seed = load_design(SERDES_SLICE)
    assert seed.ok

    src_art = _materialize_eda(seed, src_eda, tmp_path / f"seed_{src_eda}")
    ir_files = get_frontend(src_eda).import_project(src_art, tmp_path / f"ir_{src_eda}")
    ir_design = load_design(_pick_root_json(ir_files, seed.root.name))
    assert ir_design.ok, f"Import from {src_eda} failed: {[d.message for d in ir_design.diagnostics]}"

    dst_art = _materialize_eda(ir_design, dst_eda, tmp_path / f"mat_{dst_eda}")
    re_files = get_frontend(dst_eda).import_project(dst_art, tmp_path / f"re_{dst_eda}")
    re_design = load_design(_pick_root_json(re_files, seed.root.name))
    assert re_design.ok, f"Reimport from {dst_eda} failed: {[d.message for d in re_design.diagnostics]}"

    svs = check_svs(seed, re_design, allow_port_rename=True)
    assert svs.equivalent is True, f"{src_eda}->{dst_eda} SVS failed: {svs.summary} {svs.mismatches[:3]}"
    assert svs.device_count_b == 14
    assert svs.net_count_b == 12
    assert len(re_design.root.ports) == 8
    assert re_design.root.devices["K_TCOIL"].kind == "mutual"
    assert re_design.root.devices["K_TCOIL"].params == {"l1": "L_A", "l2": "L_B"}
    assert re_design.root.devices["S_CAL"].kind == "vswitch"
    assert re_design.root.devices["S_CAL"].params.get("md") == "SW_CAL"


@pytest.mark.parametrize("eda", ("kicad", "ltspice"))
def test_standalone_ksb_primitives_roundtrip(tmp_path: Path, eda: str) -> None:
    _ensure_registered()
    doc = {
        "cktir": "1.0",
        "kind": "module",
        "name": "KSB_UNIT",
        "ports": {"IN": "in", "OUT": "out", "CTRL": "in", "VSS": "inout"},
        "devices": {
            "L1": "ind (IN N1) 2n",
            "L2": "ind (N1 OUT) 2n",
            "K12": "mutual () 0.7 l1=L1 l2=L2",
            "S1": "vswitch (N1 VSS CTRL VSS) md=SW_IDEAL",
            "B1": 'bsrc (OUT VSS) v="V(IN)*0.5"',
        },
    }
    src_json = tmp_path / "ksb_unit.ckt.json"
    src_json.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    seed = load_design(src_json)
    assert seed.ok

    art = _materialize_eda(seed, eda, tmp_path / f"mat_{eda}")
    re_files = get_frontend(eda).import_project(art, tmp_path / f"re_{eda}")
    re_design = load_design(_pick_root_json(re_files, seed.root.name))
    assert re_design.ok, [d.message for d in re_design.diagnostics]

    svs = check_svs(seed, re_design, allow_port_rename=True)
    assert svs.equivalent is True, f"{eda} K/S/B SVS failed: {svs.summary} {svs.mismatches}"
    assert re_design.root.devices["K12"].kind == "mutual"
    assert re_design.root.devices["K12"].params == {"l1": "L1", "l2": "L2"}
    assert re_design.root.devices["S1"].kind == "vswitch"
    assert re_design.root.devices["S1"].params.get("md") == "SW_IDEAL"
    assert re_design.root.devices["B1"].kind == "bsrc"
    assert re_design.root.devices["B1"].params.get("v", "").strip('"') == "V(IN)*0.5"


def test_kicad_netlist_ksb_roundtrip(tmp_path: Path) -> None:
    _ensure_registered()
    doc = {
        "cktir": "1.0",
        "kind": "module",
        "name": "KSB_NET",
        "ports": {"IN": "in", "OUT": "out", "CTRL": "in", "VSS": "inout"},
        "devices": {
            "L1": "ind (IN N1) 1n",
            "L2": "ind (N1 OUT) 1n",
            "K12": "mutual () 0.65 l1=L1 l2=L2",
            "S1": "vswitch (N1 VSS CTRL VSS) md=SW_CAL",
            "B1": 'bsrc (OUT VSS) v="V(IN)"',
        },
    }
    src_json = tmp_path / "ksb_net.ckt.json"
    src_json.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    seed = load_design(src_json)
    assert seed.ok

    net_path = tmp_path / "KSB_NET.net"
    net_path.write_text(KiCadBackend().emit_netlist(seed), encoding="utf-8")
    re_files = KiCadFrontend().import_project(net_path, tmp_path / "re_net")
    re_design = load_design(re_files[0])
    assert re_design.ok
    svs = check_svs(seed, re_design, allow_port_rename=True)
    assert svs.equivalent is True, f"KiCad .net K/S/B SVS failed: {svs.summary} {svs.mismatches}"
