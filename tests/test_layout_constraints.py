"""Self-contained tests for cktir_eda.layout_constraints (ALIGN, KLayout, Netgen LVS)."""
from __future__ import annotations

import os
from pathlib import Path

from cktir import parse_design_dict

from cktir_eda import (
    ALIGN_VALID_CONSTRAINTS,
    export_align_constraints,
    export_klayout_constraints,
    export_netgen_lvs_bundle,
    validate_align_constraints,
)


def _sample_ota_design():
    design = parse_design_dict({
        "$schema": "cktir/v0.2",
        "module": "FIVE_T_OTA",
        "ports": {
            "INP": "in",
            "INN": "in",
            "OUT": "out",
            "VBIAS": "in bias",
            "CLK": "in clock",
            "VDD": "inout power",
            "VSS": "inout power",
        },
        "devices": {
            "M1": "nmos.svt (N_M INP TAIL B=VSS) w=10u l=180n",
            "M2": "nmos.svt (OUT INN TAIL B=VSS) w=10u l=180n",
            "M3": "pmos.svt (N_M N_M VDD B=VDD) w=20u l=180n",
            "M4": "pmos.svt (OUT N_M VDD B=VDD) w=20u l=180n",
            "M5": "nmos.svt (TAIL VBIAS VSS B=VSS) w=20u l=360n",
            "SW1": "nmos.svt (OUT CLK VSS B=VSS) w=2u l=180n",
        },
        "constraints": {"match": [["M1", "M2"], ["M3", "M4"]]},
    })
    assert design.ok, design.diagnostics
    return design


def test_align_klayout_and_netgen_lvs_exports(tmp_path: Path) -> None:
    design = _sample_ota_design()

    consts = export_align_constraints(design)
    assert validate_align_constraints(consts) == []
    kinds = {c["constraint"] for c in consts}
    assert kinds <= ALIGN_VALID_CONSTRAINTS
    assert {"PowerPorts", "GroundPorts", "ClockPorts", "SymmetricBlocks"} <= kinds

    kl = export_klayout_constraints(design)
    assert kl["$schema"] == "cktir/klayout-constraints/v0.1"
    assert kl["module"] == "FIVE_T_OTA"
    assert "VDD" in kl["rails"]["power"]
    assert "VSS" in kl["rails"]["ground"]
    assert len(kl["symmetry_pairs"]) >= 2

    lvs_files = export_netgen_lvs_bundle(
        design,
        tmp_path / "lvs_out",
        layout_spice="ota_extracted.spice",
        setup_file="sky130A_setup.tcl",
    )
    assert lvs_files["schematic_spice"].is_file()
    assert lvs_files["tcl"].is_file()
    assert lvs_files["shell"].is_file()
    assert os.access(lvs_files["shell"], os.X_OK)
    tcl_text = lvs_files["tcl"].read_text(encoding="utf-8")
    assert "ota_extracted.spice" in tcl_text
    assert "sky130A_setup.tcl" in tcl_text
    assert "lvs " in tcl_text
