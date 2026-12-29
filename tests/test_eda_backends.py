"""Unit and roundtrip SVS tests for cktir-eda (xschem, kicad, ltspice) backend plugins."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from _xschem_test_geom import make_design_geometry_plans
from cktir.backend import discover_backends, get_backend, register_backend
from cktir.parser import parse_design_dict

from cktir_eda import (
    D4_ORIENTS,
    KiCadBackend,
    LTspiceBackend,
    XschemBackend,
    apply_d4,
    solve_d4_zero_jog_origin,
    verify_eda_roundtrip_svs,
    verify_xschem_extraction,
)


def _sample_ota_design():
    doc = {
        "$schema": "cktir/v0.2",
        "module": "FIVE_T_OTA",
        "ports": {"INP": "in", "INN": "in", "OUT": "out", "VBIAS": "in", "VDD": "inout", "VSS": "inout"},
        "devices": {
            "M1": "nmos.svt (N1 INP TAIL B=VSS) w=2u l=180n",
            "M2": "nmos.svt (OUT INN TAIL B=VSS) w=2u l=180n",
            "M3": "pmos.svt (N1 N1 VDD B=VDD) w=4u l=180n",
            "M4": "pmos.svt (OUT N1 VDD B=VDD) w=4u l=180n",
            "M5": "nmos.svt (TAIL VBIAS VSS B=VSS) w=4u l=360n",
        },
    }
    d = parse_design_dict(doc)
    assert d.ok
    return d


def test_d4_transforms_and_zero_jog() -> None:
    for orient in D4_ORIENTS:
        tx, ty = apply_d4(20.0, -30.0, orient)
        assert tx * tx + ty * ty == 20.0 * 20.0 + 30.0 * 30.0
    offsets = {"D": (20.0, -30.0), "G": (-20.0, 0.0), "S": (20.0, 30.0)}
    targets = {"D": (180.0, 90.0), "G": (220.0, 120.0), "S": (180.0, 150.0)}
    orient, ox, oy, err = solve_d4_zero_jog_origin(offsets, targets, grid_step=20.0, allowed_orients=("R0", "MY"))
    assert orient == "MY" and err == 0.0 and (ox, oy) == (200.0, 120.0)


@pytest.mark.parametrize("backend_name", ["xschem", "kicad", "ltspice"])
def test_eda_roundtrip_svs_across_plugins(tmp_path: Path, backend_name: str) -> None:
    register_backend(XschemBackend())
    register_backend(KiCadBackend())
    register_backend(LTspiceBackend())
    assert backend_name in discover_backends() or get_backend(backend_name) is not None
    design = _sample_ota_design()
    gp = make_design_geometry_plans(design) if backend_name == 'xschem' else None
    res = verify_eda_roundtrip_svs(design, backend_name, tmp_path, geometry_plan=gp)
    assert res["ok"] is True


def test_xschem_extraction_and_broken_wire_rejection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    design = _sample_ota_design()
    written = XschemBackend().materialize(design, tmp_path / "mat", geometry_plan=make_design_geometry_plans(design))
    sch = next(p for p in written if p.suffix == ".sch")
    assert verify_xschem_extraction(design, sch, tmp_path / "ok", require_native=False).equivalent is True

    lines = sch.read_text(encoding="utf-8").splitlines()
    rm_idx = next(i for i, ln in enumerate(lines) if ln.startswith("N "))
    broken = tmp_path / "broken.sch"
    broken.write_text("\n".join(lines[:rm_idx] + lines[rm_idx + 1 :]) + "\n", encoding="utf-8")
    assert verify_xschem_extraction(design, broken, tmp_path / "bad", require_native=False).equivalent is False

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(FileNotFoundError, match="Native 'xschem' binary not found"):
        verify_xschem_extraction(design, sch, tmp_path / "strict", require_native=True)
