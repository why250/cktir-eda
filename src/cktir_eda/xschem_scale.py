"""Choose the Xschem fidelity scale that maps upstream pin pitch onto native symbols."""
from __future__ import annotations

from collections.abc import Mapping

from cktir.model import Design, Module

from ._eda_routing import ModuleGeometryPlan
from .xschem_libcells import ihp_stdcell_pin_offsets, is_ihp_stdcell_name
from .xschem_pdk import infer_pdk, resolve_xschem_device_symbol

XSCHEM_FIDELITY_SCALE = 3.0
_IHP_COMPACT_SCALE = 2.0


def _pin_span(pins: Mapping[str, tuple[float, float]]) -> float:
    if len(pins) < 2:
        return 0.0
    xs = [pt[0] for pt in pins.values()]
    ys = [pt[1] for pt in pins.values()]
    return max(max(xs) - min(xs), max(ys) - min(ys))


def _shared_pins(
    upstream: Mapping[str, tuple[float, float]],
    native: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, tuple[float, float]], dict[str, tuple[float, float]]]:
    native_ci = {name.lower(): name for name in native}
    up_keep: dict[str, tuple[float, float]] = {}
    nat_keep: dict[str, tuple[float, float]] = {}
    for name, pt in upstream.items():
        native_name = name if name in native else native_ci.get(name.lower())
        if native_name is None:
            continue
        up_keep[native_name] = pt
        nat_keep[native_name] = native[native_name]
    return up_keep, nat_keep


def _collect_pin_ratios(
    mod: Module,
    plan: ModuleGeometryPlan,
    *,
    pdk: str,
    sub_pin_offsets: Mapping[str, Mapping[str, tuple[float, float]]] | None = None,
) -> list[float]:
    ratios: list[float] = []
    for ref, dev in mod.devices.items():
        placed = plan.placements.get(ref)
        if placed is None:
            continue
        native = resolve_xschem_device_symbol(dev, pdk=pdk)
        up_pins, nat_pins = _shared_pins(dict(getattr(placed, "pins", ()) or ()), native.pin_offsets)
        up_span, nat_span = _pin_span(up_pins), _pin_span(nat_pins)
        if up_span > 1.0 and nat_span > 1.0:
            ratios.append(nat_span / up_span)
    offsets = sub_pin_offsets or {}
    for inst_name, inst in mod.instances.items():
        placed = plan.placements.get(inst_name) or plan.placements.get(f"inst:{inst_name}")
        if placed is None:
            continue
        native_pins = dict(offsets.get(inst.module_name, {}))
        if not native_pins and pdk == "ihp_sg13g2" and is_ihp_stdcell_name(inst.module_name):
            native_pins = ihp_stdcell_pin_offsets(inst.module_name)
        up_pins, nat_pins = _shared_pins(dict(getattr(placed, "pins", ()) or ()), native_pins)
        up_span, nat_span = _pin_span(up_pins), _pin_span(nat_pins)
        if up_span > 1.0 and nat_span > 1.0:
            ratios.append(nat_span / up_span)
    return ratios


def _scale_from_ratios(ratios: list[float], *, pdk: str) -> float:
    if pdk != "ihp_sg13g2" or not ratios:
        return XSCHEM_FIDELITY_SCALE
    ordered = sorted(ratios)
    median = ordered[len(ordered) // 2]
    # Fixture plans bake native pins at 1/3 scale. Flow 10Z^2 lockfiles sit near 1.5.
    if median >= 2.5:
        return XSCHEM_FIDELITY_SCALE
    if median >= 0.9:
        return _IHP_COMPACT_SCALE
    return XSCHEM_FIDELITY_SCALE


def infer_xschem_fidelity_scale(
    mod: Module,
    plan: ModuleGeometryPlan,
    *,
    pdk: str | None = None,
    sub_pin_offsets: Mapping[str, Mapping[str, tuple[float, float]]] | None = None,
) -> float:
    """Return 3.0 for SKY130/fixtures, or 2.0 when an IHP lockfile uses textbook pin pitch."""
    eff_pdk = pdk or infer_pdk(mod)
    return _scale_from_ratios(
        _collect_pin_ratios(mod, plan, pdk=eff_pdk, sub_pin_offsets=sub_pin_offsets),
        pdk=eff_pdk,
    )


def infer_design_xschem_scale(
    design: Design,
    geometry_plan: Mapping[str, ModuleGeometryPlan],
    *,
    pdk: str | None = None,
    sub_pin_offsets: Mapping[str, Mapping[str, tuple[float, float]]] | None = None,
) -> float:
    """Infer one project-wide scale so parent sheets and child symbols stay aligned.

    Pass *sub_pin_offsets* when library or generated child pin maps are already
    resolved. If omitted, IHP stdcell ratios still use the built-in pin table.
    Generated non-library child symbols are emitted only after this scale is
    chosen, so their pin offsets do not participate unless the caller supplies them.
    """
    eff_pdk = pdk or infer_pdk(design)
    ratios: list[float] = []
    for name, mod in design.modules.items():
        plan = geometry_plan.get(name)
        if plan is None:
            continue
        ratios.extend(_collect_pin_ratios(mod, plan, pdk=eff_pdk, sub_pin_offsets=sub_pin_offsets))
    return _scale_from_ratios(ratios, pdk=eff_pdk)
