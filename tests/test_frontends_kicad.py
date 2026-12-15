"""F2 tests: KiCadFrontend (.kicad_sch & S-expr .net), extensions['kicad'], and detect_frontend."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from cktir.frontend import FrontendPlugin, detect_frontend, register_frontend
from cktir.parser import load_design
from cktir.svs import check_svs

from cktir_eda.backends_eda import KiCadBackend
from cktir_eda.frontend_kicad import KiCadFrontend

CKTIR_REPO = Path(__file__).resolve().parents[2] / "cktir"
BENCH_OTA = CKTIR_REPO / "benchmarks" / "analog_ip" / "01_five_t_ota.ckt.json"


def test_kicad_frontend_protocol_and_net_sniffing(tmp_path: Path) -> None:
    fe = KiCadFrontend()
    assert isinstance(fe, FrontendPlugin)
    assert fe.name == "kicad"
    assert fe.extensions == (".kicad_sch", ".net")

    ksch = tmp_path / "amp.kicad_sch"
    ksch.write_text('(kicad_sch (version 20231120) (generator "cktir"))\n', encoding="utf-8")
    assert fe.can_import(ksch) is True
    assert fe.can_import(tmp_path / "new.kicad_sch") is True

    knet = tmp_path / "amp.net"
    knet.write_text('(export (version "E") (components) (nets))\n', encoding="utf-8")
    assert fe.can_import(knet) is True

    snet = tmp_path / "spice.net"
    snet.write_text("* SPICE netlist\nR1 IN OUT 1k\n.end\n", encoding="utf-8")
    assert fe.can_import(snet) is False

    register_frontend(fe)
    assert detect_frontend(ksch).name == "kicad"
    with pytest.raises(ValueError, match="Ambiguous frontend"):
        detect_frontend(knet)


def test_kicad_sch_and_net_roundtrip_with_extensions(tmp_path: Path) -> None:
    doc = json.loads(BENCH_OTA.read_text(encoding="utf-8"))
    doc["extensions"] = {
        "kicad": {
            "devices": {
                "M1": {"lib_id": "CustomAnalog:Q_NMOS_MATCHED", "footprint": "Package_TO_SOT_SMD:SOT-23"},
                "M3": {"footprint": "Package_TO_SOT_SMD:SOT-23-5"},
            }
        }
    }
    src_json = tmp_path / "ota_kicad.ckt.json"
    src_json.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    design = load_design(src_json)
    assert design.ok

    mat_dir = tmp_path / "kicad_out"
    KiCadBackend().materialize(design, mat_dir)
    sch_path = mat_dir / f"{design.root.name}.kicad_sch"
    net_path = mat_dir / f"{design.root.name}.net"
    assert sch_path.is_file() and net_path.is_file()

    fe = KiCadFrontend()
    for label, in_path in (("sch", sch_path), ("net", net_path)):
        reimp_files = fe.import_project(in_path, tmp_path / f"reimp_{label}")
        reimp = load_design(reimp_files[0])
        assert reimp.ok, f"{label}: {[d.message for d in reimp.diagnostics]}"
        svs = check_svs(design, reimp, allow_port_rename=True)
        assert svs.equivalent is True, f"{label} SVS failed: {svs.summary} {svs.mismatches[:3]}"
        m1_ext = reimp.root.extensions["kicad"]["devices"]["M1"]
        assert m1_ext["lib_id"] == "CustomAnalog:Q_NMOS_MATCHED"
        assert m1_ext["footprint"] == "Package_TO_SOT_SMD:SOT-23"
        assert reimp.root.extensions["kicad"]["devices"]["M3"]["footprint"] == "Package_TO_SOT_SMD:SOT-23-5"
