"""Optional Xschem, KiCad, and LTspice bidirectional EDA frontend and backend plugins for CktIR."""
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
from .frontend_kicad import KiCadFrontend
from .frontend_ltspice import LTspiceFrontend
from .frontend_xschem import XschemFrontend
from .interop_vlsir import (
    VLSIR_PRIMITIVES_DOMAIN,
    VlsirUnavailableError,
    design_to_vlsir_dict,
    design_to_vlsir_package,
    export_vlsir_proto,
    import_vlsir_proto,
    vlsir_dict_to_design,
    vlsir_package_to_design,
)
from .layout_constraints import (
    ALIGN_VALID_CONSTRAINTS,
    export_align_constraints,
    export_klayout_constraints,
    export_netgen_lvs_bundle,
    validate_align_constraints,
)
from .xschem_extract import verify_xschem_extraction
from .xschem_pdk import XschemSymbolSpec, infer_pdk, resolve_xschem_device_symbol, resolve_xschem_symbol
from .xschem_project import render_code_blocks, write_xschemrc
from .xschem_sym import parse_xschem_sym_pins, render_xschem_sym

__version__ = "0.5.0"

__all__ = [
    "ALIGN_VALID_CONSTRAINTS",
    "D4_ORIENTS",
    "KiCadBackend",
    "KiCadFrontend",
    "LTspiceBackend",
    "LTspiceFrontend",
    "ModuleGeometryPlan",
    "PlacedSymbolPlan",
    "RoutedWire",
    "RoutingPlan",
    "VLSIR_PRIMITIVES_DOMAIN",
    "VlsirUnavailableError",
    "XschemBackend",
    "XschemFrontend",
    "XschemSymbolSpec",
    "__version__",
    "_build_neighbor_target_anchors",
    "_place_with_d4_anchors",
    "apply_d4",
    "design_to_vlsir_dict",
    "design_to_vlsir_package",
    "export_align_constraints",
    "export_klayout_constraints",
    "export_netgen_lvs_bundle",
    "export_vlsir_proto",
    "import_vlsir_proto",
    "infer_pdk",
    "parse_xschem_sym_pins",
    "reanchor_geometry_plan",
    "render_code_blocks",
    "render_xschem_sym",
    "resolve_upstream_geometry",
    "resolve_xschem_device_symbol",
    "resolve_xschem_symbol",
    "route_nets_orthogonal",
    "solve_d4_zero_jog_origin",
    "validate_align_constraints",
    "verify_eda_roundtrip_svs",
    "verify_xschem_extraction",
    "vlsir_dict_to_design",
    "vlsir_package_to_design",
    "write_xschemrc",
]
