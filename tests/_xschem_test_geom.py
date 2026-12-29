"""Minimal valid ModuleGeometryPlan v2 fixture builder for pure-fidelity Xschem tests."""
from __future__ import annotations

from collections.abc import Mapping

from cktir.model import Design, Module

from cktir_eda._eda_routing import ModuleGeometryPlan, PlacedSymbolPlan, UpstreamStub
from cktir_eda.backend_xschem import fold_module_for_xschem
from cktir_eda.xschem_fidelity import XSCHEM_FIDELITY_SCALE
from cktir_eda.xschem_pdk import infer_pdk, resolve_xschem_device_symbol


def _snap10(v: float) -> float:
    return round(v / 10.0) * 10.0


def make_module_geometry_plan(
    mod: Module,
    *,
    pdk: str | None = None,
    sub_modules: Mapping[str, Module] | None = None,
    fold_arrays: bool = False,
) -> ModuleGeometryPlan:
    """Build a minimal valid 10Z^2 ModuleGeometryPlan v2 with non-overlapping placements & pin stubs."""
    eff_mod = fold_module_for_xschem(mod, sub_modules=sub_modules) if fold_arrays else mod
    eff_pdk = pdk or infer_pdk(eff_mod)
    scale = XSCHEM_FIDELITY_SCALE

    placements: dict[str, PlacedSymbolPlan] = {}
    stubs: list[UpstreamStub] = []
    cols = 4
    spacing_x, spacing_y = 200.0, 180.0

    items: list[tuple[str, str, object]] = [
        *[("dev", ref, dev) for ref, dev in eff_mod.devices.items()],
        *[("inst", iname, inst) for iname, inst in eff_mod.instances.items()],
    ]

    for idx, (kind, ref, obj) in enumerate(items):
        cx = 120.0 + (idx % cols) * spacing_x
        cy = 120.0 + (idx // cols) * spacing_y

        if kind == "dev":
            spec = resolve_xschem_device_symbol(obj, pdk=eff_pdk)  # type: ignore[arg-type]
            pin_map: list[tuple[str, tuple[float, float]]] = []
            for pname, net in obj.pins.items():  # type: ignore[attr-defined]
                if pname not in spec.pin_offsets:
                    continue
                dx, dy = spec.pin_offsets[pname]
                px = _snap10(cx + dx / scale)
                py = _snap10(cy + dy / scale)
                pin_map.append((pname, (px, py)))
                # Stub points outward from symbol center
                if abs(dx) >= abs(dy):
                    tx = px + (20.0 if dx >= 0 else -20.0)
                    ty = py
                else:
                    tx = px
                    ty = py + (20.0 if dy >= 0 else -20.0)
                stubs.append(UpstreamStub(net=net, anchor=(px, py), tip=(tx, ty)))
            placements[ref] = PlacedSymbolPlan(
                ref=ref,
                x=cx,
                y=cy,
                orient="R0",
                pins=tuple(pin_map),
            )
        else:
            inst = obj  # type: ignore[assignment]
            pnames = sorted(inst.pin_bindings.keys())
            n_left = (len(pnames) + 1) // 2
            left_pins = pnames[:n_left]
            right_pins = pnames[n_left:]
            rows = max(len(left_pins), len(right_pins), 1)
            half_h = max(30.0, _snap10((rows + 1) * 10.0))
            half_w = 40.0
            pin_map = []
            pin_sides: list[tuple[str, str]] = []
            for i, pname in enumerate(left_pins):
                py = _snap10(cy - half_h + 20.0 * (i + 1))
                px = cx - half_w
                pin_map.append((pname, (px, py)))
                pin_sides.append((pname, "W"))
                stubs.append(UpstreamStub(net=inst.pin_bindings[pname], anchor=(px, py), tip=(px - 20.0, py)))
            for i, pname in enumerate(right_pins):
                py = _snap10(cy - half_h + 20.0 * (i + 1))
                px = cx + half_w
                pin_map.append((pname, (px, py)))
                pin_sides.append((pname, "E"))
                stubs.append(UpstreamStub(net=inst.pin_bindings[pname], anchor=(px, py), tip=(px + 20.0, py)))
            placements[ref] = PlacedSymbolPlan(
                ref=ref,
                x=cx,
                y=cy,
                orient="R0",
                keepout=(cx - half_w, cy - half_h, cx + half_w, cy + half_h),
                pins=tuple(pin_map),
                pin_sides=tuple(pin_sides),
            )

    return ModuleGeometryPlan(
        module_name=eff_mod.name,
        grid_step=10.0,
        placements=placements,
        wires={},
        stubs=tuple(stubs),
    )


def make_design_geometry_plans(
    design: Design,
    *,
    pdk: str | None = None,
    fold_arrays: bool = False,
) -> dict[str, ModuleGeometryPlan]:
    """Build minimal valid ModuleGeometryPlan v2 entries for every module in *design*."""
    eff_pdk = pdk or infer_pdk(design)
    return {
        mname: make_module_geometry_plan(mod, pdk=eff_pdk, sub_modules=design.modules, fold_arrays=fold_arrays)
        for mname, mod in design.modules.items()
    }
