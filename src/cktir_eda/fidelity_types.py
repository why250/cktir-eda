"""EDA-agnostic data contracts and symbol profile protocol for pure-fidelity schematic translation."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from cktir.model import Device, Instance

__all__ = [
    "D4_ORIENTS",
    "EdaSymbolProfile",
    "FidelityMetrics",
    "MaterializedBulkTie",
    "MaterializedMarker",
    "MaterializedPlacement",
    "MaterializedPortStub",
    "MaterializedRail",
    "MaterializedSheetPlan",
    "MaterializedWire",
    "NativeSymbolMetrics",
    "PinApproach",
    "apply_d4",
    "is_on_grid",
    "snap_to_grid",
]

D4_ORIENTS: tuple[str, ...] = ("R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90")


def apply_d4(dx: float, dy: float, orient: str) -> tuple[float, float]:
    """Apply a dihedral D4 orientation transform to a symbol-local vector (dx, dy)."""
    o = orient.upper()
    if o == "R0":
        return (dx, dy)
    if o == "R90":
        return (-dy, dx)
    if o == "R180":
        return (-dx, -dy)
    if o == "R270":
        return (dy, -dx)
    if o == "MY":
        return (-dx, dy)
    if o == "MX":
        return (dx, -dy)
    if o == "MYR90":
        return (-dy, -dx)
    if o == "MXR90":
        return (dy, dx)
    raise ValueError(f"Unsupported D4 orientation '{orient}'. Expected one of {D4_ORIENTS}.")


def snap_to_grid(val: float, grid_step: float) -> float:
    """Snap *val* to the nearest multiple of *grid_step*."""
    if grid_step <= 0:
        return round(val, 4)
    return round(round(val / grid_step) * grid_step, 4)


def is_on_grid(val: float, grid_step: float, tol: float = 1e-3) -> bool:
    """Return True if *val* lies within *tol* of an integer multiple of *grid_step*."""
    if grid_step <= 0:
        return True
    return abs(val - round(val / grid_step) * grid_step) <= tol


@dataclass(frozen=True)
class NativeSymbolMetrics:
    """Target-EDA symbol metadata in symbol-local coordinates."""

    sym_path: str
    pin_offsets: dict[str, tuple[float, float]]
    body_bbox: tuple[float, float, float, float]
    allowed_orients: tuple[str, ...] = D4_ORIENTS
    default_convex_normal: tuple[float, float] | None = None
    attrs: tuple[str, ...] = ()
    inline_sym_text: str | None = None
    clearance_bbox: tuple[float, float, float, float] | None = None
    virtual_attr_pins: frozenset[str] = frozenset()


@runtime_checkable
class EdaSymbolProfile(Protocol):
    """Minimal protocol implemented by each target EDA backend adapter."""

    eda_name: str
    scale: float
    major_grid: float
    snap_grid: float
    y_axis_sign: float

    def sanitize_net_name(self, raw_net: str) -> str: ...
    def resolve_device_symbol(self, ref: str, dev: Device) -> NativeSymbolMetrics: ...
    def resolve_subcircuit_symbol(self, inst: Instance) -> NativeSymbolMetrics: ...


@dataclass(frozen=True)
class PinApproach:
    """First-segment wire approach geometry attached to an upstream symbol pin."""

    axis: str  # 'H' or 'V'
    out_sign: int  # +1 or -1 along axis leaving the pin
    first_seg_len: float


@dataclass(frozen=True)
class MaterializedPlacement:
    """Solved placement of a primitive device or subcircuit instance in target-EDA space."""

    ref: str
    sym_path: str
    x: float
    y: float
    orient: str
    is_instance: bool
    pin_world: dict[str, tuple[float, float]]
    body_world: tuple[float, float, float, float]
    attrs: tuple[str, ...] = ()
    nudged: bool = False


@dataclass(frozen=True)
class MaterializedWire:
    """Orthogonal wire segment in target-EDA coordinates."""

    x1: float
    y1: float
    x2: float
    y2: float
    net: str
    is_rail: bool = False


@dataclass(frozen=True)
class MaterializedPortStub:
    """Direct 1:1 port or net stub with anchor, outer tip, and direction."""

    net: str
    direction: str
    anchor: tuple[float, float]
    tip: tuple[float, float]
    is_fallback: bool = False


@dataclass(frozen=True)
class MaterializedRail:
    """Continuous horizontal power/ground rail in target-EDA coordinates."""

    net: str
    role: str
    y: float
    x_span: tuple[float, float]
    marker_x: float
    taps: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class MaterializedMarker:
    """Compact local power/ground symbol anchored at a pin."""

    net: str
    role: str
    anchor: tuple[float, float]
    tip: tuple[float, float]


@dataclass(frozen=True)
class MaterializedBulkTie:
    """Compact local substrate/bulk tie directly on a solved device bulk pin."""

    ref: str
    pin: str
    net: str
    pos: tuple[float, float]
    role: str


@dataclass(frozen=True)
class FidelityMetrics:
    """Cross-EDA anti-false-victory fidelity audit metrics."""

    upstream_wire_preserved_ratio: float
    subckt_pin_mismatch_count: int
    added_jog_count: int
    reanchor_fallback_count: int
    transposed_pin_pair_count: int
    footprint_nudge_count: int
    isolated_device_count: int


@dataclass(frozen=True)
class MaterializedSheetPlan:
    """Immutable target-EDA sheet plan emitted by fidelity_bridge.translate_module_fidelity."""

    module_name: str
    eda_name: str
    scale: float
    major_grid: float
    snap_grid: float
    placements: tuple[MaterializedPlacement, ...]
    wires: tuple[MaterializedWire, ...]
    port_stubs: tuple[MaterializedPortStub, ...]
    rails: tuple[MaterializedRail, ...]
    markers: tuple[MaterializedMarker, ...]
    bulk_ties: tuple[MaterializedBulkTie, ...]
    net_name_map: dict[str, str] = field(default_factory=dict)
    source_geom_digest: str = ""
    cktir_version: str = ""
    metrics: FidelityMetrics = field(
        default_factory=lambda: FidelityMetrics(1.0, 0, 0, 0, 0, 0, 0)
    )
    warnings: tuple[str, ...] = ()
