"""Optional Xschem, KiCad, LTspice, RNL, Canvas JSON, and EDA Source v3 plugins for CktIR."""
from __future__ import annotations

from ._eda_routing import (
    ModuleGeometryPlan,
    PlacedSymbolPlan,
    RoutedWire,
    RoutingPlan,
    UpstreamImplicitTie,
    UpstreamMarker,
    UpstreamRail,
    UpstreamStub,
    reanchor_geometry_plan,
    resolve_upstream_geometry,
    route_nets_orthogonal,
)
from .backend_canvas_json import (
    DEFAULT_SYMBOL_MAP,
    FlowCanvasJsonBackend,
    export_design_canvas_json,
    export_geometry_canvas_json,
    export_snapshot_canvas_json,
)
from .backend_eda_source_v3 import (
    EDA_DEVICE_CLASS_MAP,
    export_eda_source_v3,
)
from .backend_rnl import (
    SPICE_PIN_ORDER,
    FlowRnlBackend,
    RnlDialect,
    export_snapshot_rnl,
    extract_geometry_plan,
    extract_snapshot_geometry,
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
from .fidelity_bridge import (
    EdaSymbolProfile,
    FidelityMetrics,
    MaterializedSheetPlan,
    NativeSymbolMetrics,
    translate_module_fidelity,
)
from .frontend_kicad import KiCadFrontend
from .frontend_ltspice import LTspiceFrontend
from .frontend_xschem import XschemFrontend
from .icproj_geometry import load_icproj_geometry_plans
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
from .pdk_profile import (
    GF180MCU_PROFILE,
    IHP_SG13G2_PROFILE,
    SKY130_PROFILE,
    BasePdkProfile,
    PdkProfile,
    PdkSimConfig,
    SymbolGeometryMetrics,
    get_pdk_profile,
    infer_pdk_profile,
    list_pdk_profiles,
    register_pdk_profile,
    resolve_profile_for_sym,
)
from .xschem_extract import verify_xschem_extraction
from .xschem_fidelity import XschemSymbolProfile, render_xschem_fidelity_sch
from .xschem_params import (
    HoistedParamTable,
    hoist_module_formula_params,
    is_hoistable_formula,
)
from .xschem_pdk import XschemSymbolSpec, infer_pdk, resolve_xschem_device_symbol, resolve_xschem_symbol
from .xschem_project import render_code_blocks, write_xschemrc
from .xschem_sym import parse_xschem_sym_pins, render_xschem_sym
from .xschem_sym_upstream import (
    UpstreamSubcircuitGeometry,
    extract_subcircuit_symbol_geometry,
    render_xschem_sym_from_upstream,
)

__version__ = "0.5.0"

__all__ = [
    "ALIGN_VALID_CONSTRAINTS",
    "D4_ORIENTS",
    "DEFAULT_SYMBOL_MAP",
    "EDA_DEVICE_CLASS_MAP",
    "FlowCanvasJsonBackend",
    "FlowRnlBackend",
    "HoistedParamTable",
    "KiCadBackend",
    "KiCadFrontend",
    "LTspiceBackend",
    "LTspiceFrontend",
    "ModuleGeometryPlan",
    "PlacedSymbolPlan",
    "RnlDialect",
    "RoutedWire",
    "RoutingPlan",
    "UpstreamImplicitTie",
    "UpstreamMarker",
    "UpstreamRail",
    "UpstreamStub",
    "UpstreamSubcircuitGeometry",
    "SPICE_PIN_ORDER",
    "VLSIR_PRIMITIVES_DOMAIN",
    "VlsirUnavailableError",
    "XschemBackend",
    "XschemFrontend",
    "BasePdkProfile",
    "GF180MCU_PROFILE",
    "IHP_SG13G2_PROFILE",
    "PdkProfile",
    "PdkSimConfig",
    "SKY130_PROFILE",
    "SymbolGeometryMetrics",
    "XschemSymbolSpec",
    "EdaSymbolProfile",
    "FidelityMetrics",
    "MaterializedSheetPlan",
    "NativeSymbolMetrics",
    "XschemSymbolProfile",
    "render_xschem_fidelity_sch",
    "translate_module_fidelity",
    "__version__",
    "_build_neighbor_target_anchors",
    "_place_with_d4_anchors",
    "apply_d4",
    "design_to_vlsir_dict",
    "design_to_vlsir_package",
    "export_align_constraints",
    "export_design_canvas_json",
    "export_eda_source_v3",
    "export_geometry_canvas_json",
    "export_klayout_constraints",
    "export_netgen_lvs_bundle",
    "export_snapshot_canvas_json",
    "export_snapshot_rnl",
    "export_vlsir_proto",
    "extract_geometry_plan",
    "extract_snapshot_geometry",
    "extract_subcircuit_symbol_geometry",
    "import_vlsir_proto",
    "hoist_module_formula_params",
    "get_pdk_profile",
    "infer_pdk",
    "infer_pdk_profile",
    "list_pdk_profiles",
    "register_pdk_profile",
    "resolve_profile_for_sym",
    "is_hoistable_formula",
    "load_icproj_geometry_plans",
    "parse_xschem_sym_pins",
    "reanchor_geometry_plan",
    "render_code_blocks",
    "render_xschem_sym",
    "render_xschem_sym_from_upstream",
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
