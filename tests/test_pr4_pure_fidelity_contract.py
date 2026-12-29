"""PR-4 tests: mandatory upstream geometry fail-fast contract & retired xschem_layout."""
from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest
from _xschem_test_geom import make_design_geometry_plans, make_module_geometry_plan
from cktir.model import Design, Device, Instance, Module, Port

from cktir_eda.backend_xschem import XschemBackend


def _simple_design() -> Design:
    mod = Module(
        name="inv1",
        params={"wn": "1u"},
        ports={"in": Port("in", "in"), "out": Port("out", "out"), "vdd": Port("vdd", "inout"), "vss": Port("vss", "inout")},
        devices={
            "Mn": Device("Mn", "nmos", "svt", {"D": "out", "G": "in", "S": "vss", "B": "vss"}, params={"w": "1u", "l": "180n"}),
            "Mp": Device("Mp", "pmos", "svt", {"D": "out", "G": "in", "S": "vdd", "B": "vdd"}, params={"w": "2u", "l": "180n"}),
        },
    )
    return Design(root=mod, modules={"inv1": mod})


def test_xschem_layout_module_is_retired() -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("cktir_eda.xschem_layout")


def test_xschem_backend_fails_fast_without_upstream_geometry(tmp_path: Path) -> None:
    design = _simple_design()
    backend = XschemBackend()

    with pytest.raises(ValueError, match="requires an upstream geometry_plan or geometry_source"):
        backend.materialize(design, tmp_path / "no_geom")

    with pytest.raises(ValueError, match="requires an upstream ModuleGeometryPlan"):
        backend.render_xschem_sch(design.root)

    with pytest.raises(ValueError, match="has been retired"):
        backend.materialize(
            design,
            tmp_path / "legacy",
            geometry_plan=make_design_geometry_plans(design),
            pure_fidelity=False,
        )


def test_xschem_backend_fails_fast_when_child_module_geometry_missing(tmp_path: Path) -> None:
    child = Module(
        name="child_buf",
        ports={"a": Port("a", "in"), "y": Port("y", "out")},
        devices={"R1": Device("R1", "res", "", {"P": "a", "N": "y"}, value="1k")},
    )
    top = Module(
        name="top_hier",
        ports={"a": Port("a", "in"), "y": Port("y", "out")},
        devices={},
        instances={"X1": Instance("X1", "child_buf", {"a": "a", "y": "y"})},
    )
    design = Design(root=top, modules={"top_hier": top, "child_buf": child})
    # Only provide root plan, omit child_buf
    partial_plans = {"top_hier": make_module_geometry_plan(top, sub_modules=design.modules)}

    with pytest.raises(ValueError, match="child_buf"):
        XschemBackend().materialize(design, tmp_path / "partial", geometry_plan=partial_plans, inline_single_device_wrappers=False)


def test_mod_params_code_block_placed_below_envelope_in_pure_fidelity() -> None:
    design = _simple_design()
    plan = make_module_geometry_plan(design.root, pdk="sky130")
    sch = XschemBackend().render_xschem_sch(design.root, geometry_plan=plan, pdk="sky130")
    m = re.search(r"C \{devices/code\.sym\} (-?\d+) (-?\d+) \d+ \d+ \{name=CKTIR_MOD_PARAMS", sch)
    assert m is not None
    assert int(m.group(2)) > 0
