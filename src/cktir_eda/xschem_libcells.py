"""Bind IHP SG13G2 PDK stdcells and empty black-box leaves to library symbols.

Original V2 Xschem projects instantiate PDK stdcell symbols and a 2-pin inductor
symbol. Expanding those cells into generated transistor or empty sheets is not a
G2 geometry source. Library leaves therefore skip ModuleGeometryPlan coverage
and drill down through the installed PDK or a generated black-box symbol.
"""
from __future__ import annotations

import os
import warnings
from pathlib import Path

from cktir.model import Design, Module

from .xschem_sym import parse_xschem_sym_pins, render_xschem_sym

IHP_STDCELL_SYM_REL = "ihp-sg13g2/libs.ref/sg13g2_stdcell/sym/xschem"
IHP_STDCELL_SCH_REL = "ihp-sg13g2/libs.ref/sg13g2_stdcell/sch/xschem"

# Pin centers from IHP SG13G2 stdcell .sym B-boxes. VDD/VSS are attributes, not drawn pins.
_IHP_STDCELL_PINS: dict[str, dict[str, tuple[float, float]]] = {
    "sg13g2_a21o_1": {"A1": (-80.0, -40.0), "A2": (-80.0, 0.0), "B1": (-80.0, 40.0), "X": (80.0, 0.0)},
    "sg13g2_a21o_2": {"A1": (-80.0, -40.0), "A2": (-80.0, 0.0), "B1": (-80.0, 40.0), "X": (80.0, 0.0)},
    "sg13g2_a21oi_1": {"A1": (-80.0, -40.0), "A2": (-80.0, 0.0), "B1": (-80.0, 40.0), "Y": (80.0, 0.0)},
    "sg13g2_a21oi_2": {"A1": (-80.0, -40.0), "A2": (-80.0, 0.0), "B1": (-80.0, 40.0), "Y": (80.0, 0.0)},
    "sg13g2_a221oi_1": {
        "A1": (-80.0, -80.0), "A2": (-80.0, -40.0), "B1": (-80.0, 0.0),
        "B2": (-80.0, 40.0), "C1": (-80.0, 80.0), "Y": (80.0, 0.0),
    },
    "sg13g2_and2_1": {"A": (-60.0, -20.0), "B": (-60.0, 20.0), "X": (60.0, 0.0)},
    "sg13g2_and3_1": {"A": (-60.0, -40.0), "B": (-60.0, 0.0), "C": (-60.0, 40.0), "X": (60.0, 0.0)},
    "sg13g2_buf_1": {"A": (-40.0, 0.0), "X": (40.0, 0.0)},
    "sg13g2_buf_16": {"A": (-40.0, 0.0), "X": (40.0, 0.0)},
    "sg13g2_decap_4": {},
    "sg13g2_decap_8": {},
    "sg13g2_dfrbp_2": {
        "CLK": (-90.0, -20.0), "D": (-90.0, 0.0), "RESET_B": (-90.0, 20.0),
        "Q": (90.0, -20.0), "Q_N": (90.0, 0.0),
    },
    "sg13g2_dfrbpq_1": {"CLK": (-90.0, -20.0), "D": (-90.0, 0.0), "RESET_B": (-90.0, 20.0), "Q": (90.0, -20.0)},
    "sg13g2_fill_1": {},
    "sg13g2_fill_2": {},
    "sg13g2_inv_1": {"A": (-40.0, 0.0), "Y": (40.0, 0.0)},
    "sg13g2_mux2_1": {"A0": (-40.0, -20.0), "A1": (-40.0, 20.0), "S": (-40.0, 60.0), "X": (40.0, 0.0)},
    "sg13g2_nand2_1": {"A": (-60.0, -20.0), "B": (-60.0, 20.0), "Y": (60.0, 0.0)},
    "sg13g2_nand2_2": {"A": (-60.0, -20.0), "B": (-60.0, 20.0), "Y": (60.0, 0.0)},
    "sg13g2_nand2b_1": {"A_N": (-60.0, -20.0), "B": (-60.0, 20.0), "Y": (60.0, 0.0)},
    "sg13g2_nand3_1": {"A": (-60.0, -40.0), "B": (-60.0, 0.0), "C": (-60.0, 40.0), "Y": (60.0, 0.0)},
    "sg13g2_nor2_1": {"A": (-60.0, -20.0), "B": (-60.0, 20.0), "Y": (60.0, 0.0)},
    "sg13g2_nor2b_1": {"A": (-60.0, -20.0), "B_N": (-60.0, 20.0), "Y": (60.0, 0.0)},
    "sg13g2_nor3_1": {"A": (-60.0, -40.0), "B": (-60.0, 0.0), "C": (-60.0, 40.0), "Y": (60.0, 0.0)},
    "sg13g2_o21ai_1": {"A1": (-80.0, -40.0), "A2": (-80.0, 0.0), "B1": (-80.0, 40.0), "Y": (80.0, 0.0)},
    "sg13g2_xnor2_1": {"A": (-60.0, -20.0), "B": (-60.0, 20.0), "Y": (60.0, 0.0)},
    "sg13g2_xor2_1": {"A": (-60.0, -20.0), "B": (-60.0, 20.0), "X": (60.0, 0.0)},
}

# Empty leaves that are known LVS/black-box symbols, not failed imports.
_EMPTY_BLACKBOX_ALLOWLIST: frozenset[str] = frozenset({"4nH_INDUCTOR"})


def is_ihp_stdcell_name(name: str) -> bool:
    """Return True only for catalogued IHP stdcells or a resolvable PDK `.sym`."""
    return name in _IHP_STDCELL_PINS or resolve_ihp_stdcell_sym_file(name) is not None


def is_empty_blackbox_leaf(mod: Module, *, root_name: str) -> bool:
    if mod.name == root_name or mod.devices or mod.instances:
        return False
    if mod.name in _EMPTY_BLACKBOX_ALLOWLIST:
        return True
    warnings.warn(
        f"Empty subcircuit {mod.name!r} is not on the black-box allowlist; "
        "refusing silent library binding so a failed import cannot hide as a leaf symbol.",
        RuntimeWarning,
        stacklevel=2,
    )
    return False


def library_bound_module_names(design: Design, *, pdk: str | None) -> frozenset[str]:
    bound: set[str] = set()
    for name, mod in design.modules.items():
        if pdk == "ihp_sg13g2" and name != design.root.name and is_ihp_stdcell_name(name):
            bound.add(name)
        elif is_empty_blackbox_leaf(mod, root_name=design.root.name):
            bound.add(name)
    return frozenset(bound)


def _pdk_roots() -> list[Path]:
    roots: list[Path] = []
    for key in ("PDK_ROOT", "PDKPATH"):
        raw = os.environ.get(key, "").strip()
        if raw:
            roots.append(Path(raw))
    return roots


def resolve_ihp_stdcell_sym_file(cell: str) -> Path | None:
    for root in _pdk_roots():
        for cand in (
            root / IHP_STDCELL_SYM_REL / f"{cell}.sym",
            root / "libs.ref/sg13g2_stdcell/sym/xschem" / f"{cell}.sym",
        ):
            if cand.is_file():
                return cand
    return None


def ihp_stdcell_pin_offsets(cell: str) -> dict[str, tuple[float, float]]:
    parsed = resolve_ihp_stdcell_sym_file(cell)
    if parsed is not None:
        pins = parse_xschem_sym_pins(parsed)
        if pins or cell in _IHP_STDCELL_PINS:
            return pins
    if cell in _IHP_STDCELL_PINS:
        return dict(_IHP_STDCELL_PINS[cell])
    raise ValueError(
        f"No IHP stdcell pin map for {cell!r}. Install the SG13G2 PDK or add the cell to the pin table."
    )


def library_symbol_binding(
    mod: Module,
    *,
    pdk: str | None,
    fold_buses: bool = False,
    upstream_geom: object | None = None,  # UpstreamSubcircuitGeometry | None
    scale: float = 3.0,
) -> tuple[str, dict[str, tuple[float, float]], bool, str | None]:
    """Return (sym_path, pin_offsets, emit_local_sym, local_sym_text) for a library-bound module."""
    if pdk == "ihp_sg13g2" and is_ihp_stdcell_name(mod.name):
        return (f"{mod.name}.sym", ihp_stdcell_pin_offsets(mod.name), False, None)
    sym_text, offs = render_xschem_sym(
        mod, fold_buses=fold_buses, upstream_geom=upstream_geom, scale=scale,  # type: ignore[arg-type]
    )
    return (f"{mod.name}.sym", offs, True, sym_text)


def _binding_net(pin_bindings: dict[str, str], pin: str) -> str | None:
    if pin in pin_bindings:
        return pin_bindings[pin]
    pin_lo = pin.lower()
    for name, net in pin_bindings.items():
        if name.lower() == pin_lo:
            return net
    return None


def stdcell_instance_attrs(inst_name: str, pin_bindings: dict[str, str]) -> list[str]:
    attrs = [f"name={inst_name}"]
    for supply in ("VDD", "VSS"):
        net = _binding_net(pin_bindings, supply)
        if net is not None:
            attrs.append(f"{supply}={net}")
    attrs.append("prefix=sg13g2_")
    return attrs
