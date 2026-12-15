"""F1 tests: XschemFrontend protocol, flat & hierarchical roundtrips, and extensions['xschem']."""
from __future__ import annotations

import json
from pathlib import Path

from cktir.frontend import FrontendPlugin
from cktir.parser import load_design
from cktir.svs import check_svs

from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.frontend_xschem import XschemFrontend
from cktir_eda.xschem_extract import _norm_design_for_xschem_svs

CKTIR_REPO = Path(__file__).resolve().parents[2] / "cktir"
BENCH_OTA = CKTIR_REPO / "benchmarks" / "analog_ip" / "01_five_t_ota.ckt.json"
SAR_ADC = CKTIR_REPO / "benchmarks" / "sar_adc" / "sar_adc_8b.ckt.json"
SERDES_TOP = CKTIR_REPO / "benchmarks" / "external_pdk" / "sky130_serdes_5g" / "serdes_top.ckt.json"


def test_xschem_frontend_protocol_and_can_import(tmp_path: Path) -> None:
    fe = XschemFrontend()
    assert isinstance(fe, FrontendPlugin)
    assert fe.name == "xschem"
    assert fe.extensions == (".sch",)

    sch = tmp_path / "demo.sch"
    sch.write_text("v {xschem version=3.4.5 file_version=1.2}\nG {}\n", encoding="utf-8")
    assert fe.can_import(sch) is True

    other = tmp_path / "other.sch"
    other.write_text("EESchema Schematic File Version 4\n", encoding="utf-8")
    assert fe.can_import(other) is False
    assert fe.can_import(tmp_path / "nonexistent.sch") is True
    assert fe.can_import(tmp_path / "demo.kicad_sch") is False

    proj = tmp_path / "proj"
    proj.mkdir()
    assert fe.can_import(proj) is False
    (proj / "xschemrc").write_text("# xschemrc\n", encoding="utf-8")
    (proj / "top.sch").write_text("v {xschem version=3.4.5}\n", encoding="utf-8")
    assert fe.can_import(proj) is True


def test_xschem_flat_ota_and_extensions_roundtrip(tmp_path: Path) -> None:
    doc = json.loads(BENCH_OTA.read_text(encoding="utf-8"))
    doc["extensions"] = {
        "xschem": {
            "devices": {
                "M1": {
                    "symbol": "custom_pdk/nfet_custom.sym",
                    "format": "@name @pinlist @model w=@w l=@l",
                    "attrs": {"spice_tag": "matched_pair"},
                }
            }
        }
    }
    src_json = tmp_path / "ota_ext.ckt.json"
    src_json.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    design = load_design(src_json)
    assert design.ok

    mat_dir = tmp_path / "xschem_out"
    XschemBackend().materialize(design, mat_dir)
    sch_text = (mat_dir / f"{design.root.name}.sch").read_text(encoding="utf-8")
    assert "custom_pdk/nfet_custom.sym" in sch_text
    assert "spice_tag=matched_pair" in sch_text

    fe = XschemFrontend()
    reimp_files = fe.import_project(mat_dir, tmp_path / "reimp")
    assert len(reimp_files) == 1
    reimp = load_design(reimp_files[0])
    assert reimp.ok
    assert check_svs(design, reimp, allow_port_rename=True).equivalent is True

    m1_ext = reimp.root.extensions["xschem"]["devices"]["M1"]
    assert m1_ext["symbol"] == "custom_pdk/nfet_custom.sym"
    assert m1_ext["format"] == "@name @pinlist @model w=@w l=@l"
    assert m1_ext["attrs"]["spice_tag"] == "matched_pair"


def test_xschem_hierarchical_sar_adc_and_serdes_roundtrip(tmp_path: Path) -> None:
    fe = XschemFrontend()
    for label, src_path in (("sar_adc", SAR_ADC), ("serdes", SERDES_TOP)):
        if not src_path.is_file():
            continue
        design = load_design(src_path)
        assert design.ok
        mat_dir = tmp_path / f"{label}_mat"
        XschemBackend().materialize(design, mat_dir)
        reimp_files = fe.import_project(mat_dir / f"{design.root.name}.sch", tmp_path / f"{label}_reimp")
        assert len(reimp_files) == len(design.modules)
        reimp = load_design(reimp_files[0])
        assert reimp.ok, [d.message for d in reimp.diagnostics]
        svs = check_svs(_norm_design_for_xschem_svs(design), reimp, allow_port_rename=True)
        assert svs.equivalent is True, f"{label} SVS failed: {svs.summary} {svs.mismatches[:3]}"
