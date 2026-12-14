"""Optional Xschem, KiCad, and LTspice schematic backend plugins for CktIR."""
from __future__ import annotations

from ._eda_routing import (
    ModuleGeometryPlan,
    PlacedSymbolPlan,
    RoutedWire,
    RoutingPlan,
    reanchor_geometry_plan,
    resolve_upstream_geometry,
    route_nets_orthogonal,
)
from .backend_xschem import (
    D4_ORIENTS,
    XschemBackend,
    _build_neighbor_target_anchors,
    _place_with_d4_anchors,
    apply_d4,
    solve_d4_zero_jog_origin,
    verify_eda_roundtrip_svs,
)
from .backends_eda import KiCadBackend, LTspiceBackend
from .xschem_extract import verify_xschem_extraction

__version__ = "0.1.0"

__all__ = [
    "D4_ORIENTS",
    "KiCadBackend",
    "LTspiceBackend",
    "ModuleGeometryPlan",
    "PlacedSymbolPlan",
    "RoutedWire",
    "RoutingPlan",
    "XschemBackend",
    "__version__",
    "_build_neighbor_target_anchors",
    "_place_with_d4_anchors",
    "apply_d4",
    "reanchor_geometry_plan",
    "resolve_upstream_geometry",
    "route_nets_orthogonal",
    "solve_d4_zero_jog_origin",
    "verify_eda_roundtrip_svs",
    "verify_xschem_extraction",
]
