"""Tests for 10*Z^2 Sketch ModuleGeometryPlan -> Xschem 20*Z^2 lattice scaling (M12 Track D)."""
from __future__ import annotations

import re
from types import SimpleNamespace

from cktir.model import Device, Module, Port

from cktir_eda.backend_xschem import XschemBackend


def test_xschem_scales_10z2_sketch_geometry_plan_by_3x() -> None:
    mod = Module(
        name="inv_sketch",
        ports={k: Port(name=k, direction="inout") for k in ("IN", "OUT", "VDD", "VSS")},
        devices={
            "MP1": Device(ref="MP1", kind="pmos", variant="svt", pins={"G": "IN", "D": "OUT", "S": "VDD", "B": "VDD"}),
            "MN1": Device(ref="MN1", kind="nmos", variant="svt", pins={"G": "IN", "D": "OUT", "S": "VSS", "B": "VSS"}),
        },
    )
    # Synthetic 10*Z^2 Sketch geometry plan (odd 10-grid coordinates 110, 70 -> 220, 140 on Xschem 20-grid)
    sketch_plan = SimpleNamespace(
        grid_step=10.0,
        placements={
            "MP1": SimpleNamespace(x=110.0, y=70.0, orient="R0"),
            "MN1": SimpleNamespace(x=110.0, y=150.0, orient="R0"),
        },
        wires={},
        power_rails=(),
        ground_rails=(),
    )

    sch = XschemBackend().render_xschem_sch(mod, geometry_plan=sketch_plan)
    coords = {
        m.group(3): (int(m.group(1)), int(m.group(2)))
        for m in re.finditer(r"^C \{[^}]+\} (-?\d+) (-?\d+) \d+ \d+ \{name=(MP1|MN1)\b", sch, re.MULTILINE)
    }
    assert set(coords) == {"MP1", "MN1"}
    # Coordinates stay on Xschem's 10-unit snap / 20-unit major grid and preserve 3x vertical separation (240)
    for x, y in coords.values():
        assert x % 10 == 0 and y % 10 == 0
    assert coords["MP1"][0] == coords["MN1"][0]
    assert coords["MN1"][1] - coords["MP1"][1] == 240
