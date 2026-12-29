"""Single-device wrapper subcircuit inlining for human-readable Xschem schematics (Phase 1.5 Slice 2).

Collapses 1-device, 0-instance passthrough subcircuits (such as SKY130 ``serdes_nfet``,
``serdes_nfet_lvt``, ``serdes_pfet``, ``serdes_pfet_lvt``) into native PDK device symbols
with safe SPICE parameter substitution (including braced ``floor(...)`` expressions) while
preserving ``1-WL SVS`` equivalence and ``ngspice`` evaluation.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace

from cktir.model import Design, Device, Instance, Module

__all__ = [
    "inline_single_device_wrappers",
    "is_single_device_wrapper",
    "remap_inlined_geometry_plans",
    "substitute_wrapper_param",
]

_SIMPLE_TOKEN_RE = re.compile(r"^[+-]?(?:[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d*)?(?:[eE][+-]?\d+)?[A-Za-z]*)$")
_IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_SPICE_KIND_PREFIX: dict[str, str] = {
    "nmos": "M",
    "pmos": "M",
    "res": "R",
    "cap": "C",
    "ind": "L",
    "diode": "D",
    "npn": "Q",
    "pnp": "Q",
    "vsrc": "V",
    "isrc": "I",
    "bsrc": "B",
}


def is_single_device_wrapper(mod: Module) -> bool:
    """Return True iff *mod* is a 1-device, 0-instance passthrough wrapper subcircuit."""
    if len(mod.devices) != 1 or mod.instances or not mod.ports:
        return False
    dev = next(iter(mod.devices.values()))
    if dev.kind.lower() not in {"nmos", "pmos"} or not dev.pins:
        return False
    port_names = set(mod.ports)
    # Every device terminal must pass straight through to a module port (no hidden internal nodes).
    return all(net in port_names for net in dev.pins.values())


def _unwrap_braces(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and s[0] == "{" and s[-1] == "}":
        return s[1:-1].strip()
    return s


def _lookup_binding(name: str, bindings: Mapping[str, str], ci_map: Mapping[str, str]) -> str | None:
    if name in bindings:
        return bindings[name]
    return ci_map.get(name.lower())


def substitute_wrapper_param(val: str, bindings: Mapping[str, str]) -> str:
    """Substitute wrapper formal parameters into *val*, preserving valid SPICE braced expressions."""
    if not bindings:
        return val
    s = val.strip()
    ci_map = {k.lower(): v for k, v in bindings.items()}

    # Direct single-parameter reference: "{w}" -> bindings["w"]
    if len(s) >= 2 and s[0] == "{" and s[-1] == "}":
        inner = s[1:-1].strip()
        direct = _lookup_binding(inner, bindings, ci_map)
        if direct is not None:
            return direct

        def _repl(match: re.Match[str]) -> str:
            tok = match.group(1)
            bound = _lookup_binding(tok, bindings, ci_map)
            if bound is None:
                return tok
            bare = _unwrap_braces(bound)
            return bare if _SIMPLE_TOKEN_RE.match(bare) else f"({bare})"

        replaced = _IDENT_RE.sub(_repl, inner)
        return "{" + replaced + "}"

    # Unbraced exact formal parameter reference (rare, e.g., "w")
    direct = _lookup_binding(s, bindings, ci_map)
    return direct if direct is not None else val


def _inlined_device_ref(inst_name: str, dev_kind: str, used_refs: set[str]) -> str:
    """Derive a clean, collision-free device ref that avoids XX double-prefix on SKY130 symbols."""
    prefix = _SPICE_KIND_PREFIX.get(dev_kind.lower(), "D")
    stem = inst_name[1:] if (len(inst_name) >= 2 and inst_name[0].upper() == "X") else inst_name
    base = stem if stem.upper().startswith(prefix) else f"{prefix}{stem}"
    cand = base
    idx = 1
    while cand in used_refs:
        idx += 1
        cand = f"{base}_{idx}"
    used_refs.add(cand)
    return cand


def _inline_instance(
    inst: Instance,
    wrapper: Module,
    used_refs: set[str],
) -> Device:
    inner_dev = next(iter(wrapper.devices.values()))
    effective_bindings: dict[str, str] = dict(wrapper.params)
    for k, v in inst.param_bindings.items():
        # Match case-insensitively to wrapper formal parameter names when present
        matched_key = next((wk for wk in wrapper.params if wk.lower() == k.lower()), k)
        effective_bindings[matched_key] = v

    # Map wrapper formal ports -> caller nets (case-insensitive fallback for SPICE safety)
    port_to_net: dict[str, str] = dict(inst.pin_bindings)
    port_to_net_ci: dict[str, str] = {k.lower(): v for k, v in inst.pin_bindings.items()}
    new_pins: dict[str, str] = {}
    for pin_name, formal_net in inner_dev.pins.items():
        if formal_net in port_to_net:
            new_pins[pin_name] = port_to_net[formal_net]
        elif formal_net.lower() in port_to_net_ci:
            new_pins[pin_name] = port_to_net_ci[formal_net.lower()]
        else:
            new_pins[pin_name] = formal_net

    new_params = {
        pk: substitute_wrapper_param(pv, effective_bindings)
        for pk, pv in inner_dev.params.items()
    }
    new_value = (
        substitute_wrapper_param(inner_dev.value, effective_bindings)
        if inner_dev.value is not None
        else None
    )
    new_ref = _inlined_device_ref(inst.name, inner_dev.kind, used_refs)
    return Device(
        ref=new_ref,
        kind=inner_dev.kind,
        variant=inner_dev.variant,
        pins=new_pins,
        value=new_value,
        params=new_params,
        extensions=dict(inner_dev.extensions),
    )


def inline_single_device_wrappers(
    design: Design,
) -> tuple[Design, dict[str, dict[str, str]]]:
    """Collapse 1-device, 0-instance passthrough subcircuits into native devices.

    Returns ``(new_design, rename_map)`` where ``rename_map[mod_name][old_inst_name] = new_dev_ref``.
    Unreferenced wrapper modules are pruned (the root module is never pruned).
    """
    wrapper_names = {
        mname
        for mname, mod in design.modules.items()
        if mname != design.root.name and is_single_device_wrapper(mod)
    }
    if not wrapper_names:
        return design, {}

    new_modules: dict[str, Module] = {}
    rename_map: dict[str, dict[str, str]] = {}
    still_referenced: set[str] = {design.root.name}

    for mname, mod in design.modules.items():
        if mname in wrapper_names:
            continue
        used_refs = set(mod.devices)
        new_devices = dict(mod.devices)
        new_instances: dict[str, Instance] = {}
        mod_renames: dict[str, str] = {}
        for iname, inst in mod.instances.items():
            if inst.module_name in wrapper_names:
                dev = _inline_instance(inst, design.modules[inst.module_name], used_refs)
                new_devices[dev.ref] = dev
                mod_renames[iname] = dev.ref
            else:
                new_instances[iname] = inst
                still_referenced.add(inst.module_name)
        if mod_renames:
            rename_map[mname] = mod_renames
            new_modules[mname] = replace(mod, devices=new_devices, instances=new_instances)
        else:
            new_modules[mname] = mod

    # Keep only modules reachable from root or non-wrapper modules
    for mname in wrapper_names:
        if mname in still_referenced:
            new_modules[mname] = design.modules[mname]

    new_root = new_modules[design.root.name]
    return replace(design, root=new_root, modules=new_modules), rename_map


def remap_inlined_geometry_plans(
    geometry_plan: Mapping[str, object] | None,
    inline_renames: Mapping[str, Mapping[str, str]],
) -> Mapping[str, object] | None:
    """Remap pre-inlined instance placement keys to their new inlined device refs."""
    if not geometry_plan or not inline_renames:
        return geometry_plan
    remapped: dict[str, object] = {}
    for mname, gp in geometry_plan.items():
        ren = inline_renames.get(mname)
        placements = getattr(gp, "placements", None)
        if ren and placements:
            new_pl = {}
            for k, v in placements.items():
                bare = k[5:] if k.startswith("inst:") else k
                target_k = ren.get(bare, k)
                new_pl[target_k] = replace(v, ref=target_k) if hasattr(v, "ref") else v
            updates: dict[str, object] = {"placements": new_pl}
            rails = getattr(gp, "rails", None)
            if rails:
                updates["rails"] = tuple(
                    replace(r, taps=tuple((ren.get(ref, ref), pin) for ref, pin in r.taps))
                    if hasattr(r, "taps") else r
                    for r in rails
                )
            ties = getattr(gp, "implicit_ties", None)
            if ties:
                updates["implicit_ties"] = tuple(
                    replace(t, ref=ren.get(t.ref, t.ref)) if hasattr(t, "ref") else t
                    for t in ties
                )
            remapped[mname] = replace(gp, **updates)
        else:
            remapped[mname] = gp
    return remapped
