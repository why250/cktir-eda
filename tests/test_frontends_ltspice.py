"""F3 tests: LTspiceFrontend (.asc), orientation transforms, and extensions['ltspice'] roundtrip."""
from __future__ import annotations

import json
from pathlib import Path

from cktir.frontend import FrontendPlugin
from cktir.parser import load_design
from cktir.svs import check_svs

from cktir_eda.backends_eda import LTspiceBackend
from cktir_eda.frontend_ltspice import LTspiceFrontend, _apply_ltspice_orient

CKTIR_REPO = Path(__file__).resolve().parents[2] / "cktir"
BENCH_OTA = CKTIR_REPO / "benchmarks" / "analog_ip" / "01_five_t_ota.ckt.json"


def test_ltspice_frontend_protocol_and_orientations(tmp_path: Path) -> None:
    fe = LTspiceFrontend()
    assert isinstance(fe, FrontendPlugin)
    assert fe.name == "ltspice"
    assert fe.extensions == (".asc",)

    asc = tmp_path / "rc.asc"
    asc.write_text("Version 4\nSHEET 1 880 680\n", encoding="utf-8")
    assert fe.can_import(asc) is True
    assert fe.can_import(tmp_path / "missing.asc") is True
    bad = tmp_path / "not_lt.asc"
    bad.write_text("NOT LTSPICE\n", encoding="utf-8")
    assert fe.can_import(bad) is False

    for orient in ("R0", "R90", "R180", "R270", "M0", "M90", "M180", "M270"):
        tx, ty = _apply_ltspice_orient(48, 16, orient)
        assert tx * tx + ty * ty == 48 * 48 + 16 * 16


def test_ltspice_asc_roundtrip_with_extensions_and_directives(tmp_path: Path) -> None:
    doc = json.loads(BENCH_OTA.read_text(encoding="utf-8"))
    doc["extensions"] = {
        "ltspice": {
            "devices": {
                "M1": {"symbol": "nmos4_custom", "spice_model": "NMOS_LVT"},
                "M3": {"spice_model": "PMOS_SVT"},
            }
        }
    }
    src_json = tmp_path / "ota_lt.ckt.json"
    src_json.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    design = load_design(src_json)
    assert design.ok

    mat_dir = tmp_path / "lt_out"
    LTspiceBackend().materialize(design, mat_dir)
    asc_path = mat_dir / f"{design.root.name}.asc"
    assert asc_path.is_file()
    # Append a SPICE directive TEXT line to verify directive capture
    asc_path.write_text(asc_path.read_text(encoding="utf-8") + "TEXT 16 16 Left 2 !.op\n", encoding="utf-8")

    fe = LTspiceFrontend()
    reimp_files = fe.import_project(asc_path, tmp_path / "reimp_lt")
    reimp = load_design(reimp_files[0])
    assert reimp.ok, [d.message for d in reimp.diagnostics]
    svs = check_svs(design, reimp, allow_port_rename=True)
    assert svs.equivalent is True, f"LTspice SVS failed: {svs.summary} {svs.mismatches[:3]}"

    m1_ext = reimp.root.extensions["ltspice"]["devices"]["M1"]
    assert m1_ext["symbol"] == "nmos4_custom"
    assert m1_ext["spice_model"] == "NMOS_LVT"
    assert reimp.root.extensions["ltspice"]["devices"]["M3"]["spice_model"] == "PMOS_SVT"
    assert ".op" in reimp.root.extensions["ltspice"]["directives"]
