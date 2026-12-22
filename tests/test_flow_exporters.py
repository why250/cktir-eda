"""Unit and integration tests for RNL, Canvas JSON, and EDA Source v3 exporters in cktir-eda."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path

import pytest
from cktir.backend import discover_backends
from cktir.parser import parse_design_dict

from cktir_eda import (
    DEFAULT_SYMBOL_MAP,
    EDA_DEVICE_CLASS_MAP,
    SPICE_PIN_ORDER,
    FlowCanvasJsonBackend,
    FlowRnlBackend,
    export_design_canvas_json,
    export_eda_source_v3,
    export_geometry_canvas_json,
    export_snapshot_canvas_json,
    export_snapshot_rnl,
    extract_geometry_plan,
)


@dataclass
class _DummyPlacedSymbol:
    ref: str
    x: float
    y: float
    orient: str = "R0"
    role: str = ""
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 40.0, 40.0)
    pin_anchors: dict[str, tuple[float, float]] = field(default_factory=dict)


@dataclass
class _DummyGeometryPlan:
    module_name: str
    grid_step: float = 20.0
    viewbox: tuple[float, float, float, float] = (0.0, 0.0, 400.0, 300.0)
    placements: dict[str, _DummyPlacedSymbol] = field(default_factory=dict)
    wires: dict[str, tuple[tuple[float, float, float, float], ...]] = field(default_factory=dict)
    junctions: dict[str, tuple[tuple[float, float], ...]] = field(default_factory=dict)
    port_positions: dict[str, tuple[float, float]] = field(default_factory=dict)


def _make_cs_amp_design():
    doc = {
        "$schema": "cktir/v0.2",
        "module": "cs_amp",
        "ports": {"VIN": "in", "VOUT": "out", "VDD": "inout", "VSS": "inout"},
        "devices": {
            "M1": "nmos.svt (VOUT VIN VSS B=VSS) w=10u l=1u",
            "R1": "res (VDD VOUT) r=10k",
        },
    }
    return parse_design_dict(doc)


def _make_dummy_plan() -> _DummyGeometryPlan:
    return _DummyGeometryPlan(
        module_name="cs_amp",
        viewbox=(0.0, 0.0, 400.0, 300.0),
        placements={
            "M1": _DummyPlacedSymbol(
                ref="M1",
                x=160.0,
                y=180.0,
                orient="R0",
                role="driver",
                bbox=(136.0, 140.0, 184.0, 220.0),
                pin_anchors={
                    "G": (136.0, 180.0),
                    "D": (184.0, 140.0),
                    "S": (184.0, 220.0),
                    "B": (184.0, 180.0),
                },
            ),
            "R1": _DummyPlacedSymbol(
                ref="R1",
                x=184.0,
                y=80.0,
                orient="R0",
                role="load",
                bbox=(168.0, 52.0, 200.0, 108.0),
                pin_anchors={"p": (184.0, 52.0), "n": (184.0, 108.0)},
            ),
        },
        wires={
            "VIN": ((60.0, 180.0, 136.0, 180.0),),
            "VOUT": ((184.0, 108.0, 184.0, 140.0), (184.0, 124.0, 320.0, 124.0)),
            "VDD": ((184.0, 24.0, 184.0, 52.0),),
            "VSS": ((184.0, 220.0, 184.0, 260.0),),
        },
        junctions={"VOUT": ((184.0, 124.0),)},
        port_positions={"VIN": (60.0, 180.0), "VOUT": (320.0, 124.0)},
    )


def test_backends_registered_in_entry_points() -> None:
    backends = discover_backends()
    assert "flow-rnl" in backends
    assert "flow-canvas" in backends
    eps = {
        ep.name: ep
        for ep in entry_points(group="cktir.backends")
        if ep.value.startswith("cktir_eda.")
    }
    assert "flow-rnl" in eps
    assert "flow-canvas" in eps
    assert eps["flow-rnl"].load() is FlowRnlBackend
    assert eps["flow-canvas"].load() is FlowCanvasJsonBackend


def test_constants_exported() -> None:
    assert "nmos" in SPICE_PIN_ORDER
    assert "nmos" in DEFAULT_SYMBOL_MAP
    assert "nmos" in EDA_DEVICE_CLASS_MAP


def test_extract_geometry_plan_from_duck_typed_plan() -> None:
    plan = _make_dummy_plan()
    placements, segments = extract_geometry_plan(plan)
    assert set(placements.keys()) == {"M1", "R1"}
    assert placements["M1"] == (160, 180, "R0", "driver")
    assert placements["R1"] == (184, 80, "R0", "load")
    assert len(segments) == 5


def test_export_snapshot_rnl_dialects_without_cktir_flow() -> None:
    design = _make_cs_amp_design()
    plan = _make_dummy_plan()
    compiled = {"cs_amp": plan}

    rnl04 = export_snapshot_rnl(design, dialect="rnl04", compiled_snapshots=compiled)
    assert '@RNL(type="header")' in rnl04
    assert ".subckt cs_amp" in rnl04
    assert ".ends cs_amp" in rnl04
    assert "#M1 @PLACE" in rnl04
    assert "#R1 @PLACE" in rnl04

    legacy = export_snapshot_rnl(design, dialect="legacy", compiled_snapshots=compiled)
    assert ".subckt cs_amp" in legacy
    assert '*# @PLACE("M1"' in legacy
    assert "*# @WIRE(" in legacy


def test_export_geometry_canvas_json_without_cktir_flow() -> None:
    design = _make_cs_amp_design()
    mod = design.root
    plan = _make_dummy_plan()

    payload = export_geometry_canvas_json(mod, plan)
    assert payload["format"] == "cktir-flow.portable-canvas"
    assert payload["module"] == "cs_amp"
    assert len(payload["components"]) == 2
    m1 = next(c for c in payload["components"] if c["ref"] == "M1")
    assert m1["symbol_id"] == DEFAULT_SYMBOL_MAP["nmos"]
    assert m1["position"] == [160, 180]
    assert len(payload["wires"]) >= 4


def test_export_eda_source_v3_without_cktir_flow() -> None:
    design = _make_cs_amp_design()
    plan = _make_dummy_plan()

    payload = export_eda_source_v3(design, compiled_snapshots={"cs_amp": plan})
    assert payload["schema"] == "analog-canvas-eda-source-v3"
    assert len(payload["circuits"]) == 1
    circuit = payload["circuits"][0]
    assert circuit["cellName"] == "cs_amp"
    assert len(circuit["instances"]) == 2
    assert len(circuit["sourceGeometry"]["routes"]) >= 1


def test_flow_backends_end_to_end_with_cktir_flow(tmp_path: Path) -> None:
    pytest.importorskip("cktir_flow")
    design = _make_cs_amp_design()

    rnl_files = FlowRnlBackend().materialize(design, tmp_path / "rnl")
    assert len(rnl_files) == 1
    rnl_out = rnl_files[0].read_text(encoding="utf-8")
    assert ".subckt cs_amp" in rnl_out
    assert "#M1 @PLACE" in rnl_out

    canvas_files = FlowCanvasJsonBackend().materialize(design, tmp_path / "canvas")
    assert len(canvas_files) == 1
    canvas_obj = json.loads(canvas_files[0].read_text(encoding="utf-8"))
    assert canvas_obj["format"] == "cktir-flow.portable-canvas-bundle"
    assert canvas_obj["root"] == "cs_amp"
    assert len(canvas_obj["cells"]["cs_amp"]["components"]) == 2

    design_canvas = export_design_canvas_json(design)
    assert design_canvas["root"] == "cs_amp"

    from cktir_flow.compiler import FlowSchematicCompiler

    snap, _ = FlowSchematicCompiler().compile_with_snapshot(design.root)
    snap_canvas = export_snapshot_canvas_json(design.root, snap)
    assert snap_canvas["module"] == "cs_amp"

    v3 = export_eda_source_v3(design, compiled_snapshots={"cs_amp": snap})
    assert v3["schema"] == "analog-canvas-eda-source-v3"
    assert len(v3["circuits"]) == 1
