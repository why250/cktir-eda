"""Shared frontend utilities: canonical .ckt.json emission, extensions merging, and DSU."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cktir.fmt import format_ckt_dict
from cktir.model import DEVICE_SPECS, Design, Device, Instance, Module


class PointDSU:
    """Disjoint-set union over hashable 2D grid coordinates."""

    def __init__(self) -> None:
        self._parent: dict[Any, Any] = {}

    def find(self, pt: Any) -> Any:
        self._parent.setdefault(pt, pt)
        while self._parent[pt] != pt:
            self._parent[pt] = self._parent[self._parent[pt]]
            pt = self._parent[pt]
        return pt

    def union(self, a: Any, b: Any) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[rb] = ra


def get_device_extension(mod: Module | None, dev: Device, namespace: str) -> dict[str, Any]:
    """Merge module-level extensions[ns]['devices'][ref] with in-memory dev.extensions[ns]."""
    merged: dict[str, Any] = {}
    if mod is not None:
        ns_map = mod.extensions.get(namespace)
        if isinstance(ns_map, Mapping):
            devs_map = ns_map.get("devices")
            if isinstance(devs_map, Mapping) and isinstance(devs_map.get(dev.ref), Mapping):
                merged.update(devs_map[dev.ref])
    dev_ns = dev.extensions.get(namespace)
    if isinstance(dev_ns, Mapping):
        merged.update(dev_ns)
    return merged


def _format_device_line(dev: Device) -> str:
    spec = DEVICE_SPECS.get(dev.kind)
    head = f"{dev.kind}.{dev.variant}" if dev.variant and dev.variant != "std" else dev.kind
    pin_tokens: list[str] = []
    used: set[str] = set()
    if spec is not None:
        for p in spec.positional_pins:
            if p in dev.pins:
                pin_tokens.append(dev.pins[p])
                used.add(p)
        for p in spec.optional_pins:
            if p in dev.pins and p not in used:
                pin_tokens.append(f"{p}={dev.pins[p]}")
                used.add(p)
    for p, net in dev.pins.items():
        if p not in used:
            pin_tokens.append(f"{p}={net}")
    parts = [f"{head} ({' '.join(pin_tokens)})"]
    if dev.value:
        val = dev.value.strip()
        if " " in val and not (val.startswith('"') and val.endswith('"')):
            val = f'"{val}"'
        parts.append(val)
    for k, v in dev.params.items():
        if v == "":
            continue
        sv = str(v)
        vs = f'"{sv}"' if ((" " in sv or (dev.kind == "bsrc" and k.lower() in ("v", "i"))) and not (sv.startswith('"') and sv.endswith('"'))) else sv
        parts.append(f"{k}={vs}")
    return " ".join(parts)


def _format_instance_line(inst: Instance) -> str:
    pins = " ".join(f"{p}={n}" for p, n in inst.pin_bindings.items())
    parts = [f"{inst.module_name} ({pins})"]
    for k, v in inst.param_bindings.items():
        parts.append(f"{k}={v}")
    return " ".join(parts)


def module_to_ckt_dict(mod: Module, *, available_modules: Mapping[str, Module] | None = None) -> dict[str, Any]:
    """Convert a CktIR Module into a canonically formatted .ckt.json dictionary."""
    imports = dict(mod.imports)
    if available_modules is not None:
        for inst in mod.instances.values():
            if inst.module_name in available_modules and inst.module_name not in imports:
                imports[inst.module_name] = f"./{inst.module_name.lower()}.ckt.json"

    extensions: dict[str, dict[str, Any]] = {
        ns: dict(val) for ns, val in mod.extensions.items() if isinstance(val, Mapping)
    }
    for ref, dev in mod.devices.items():
        for ns, ext_val in dev.extensions.items():
            if not ext_val:
                continue
            ns_dict = dict(extensions.get(ns, {}))
            devs_dict = dict(ns_dict.get("devices", {}))
            devs_dict[ref] = dict(ext_val)
            ns_dict["devices"] = devs_dict
            extensions[ns] = ns_dict

    data: dict[str, Any] = {
        "$schema": "cktir/v0.2",
        "module": mod.name,
        "kind": mod.kind,
    }
    if mod.desc:
        data["desc"] = mod.desc
    if imports:
        data["imports"] = imports
    if mod.params:
        data["params"] = dict(mod.params)
    if mod.ports:
        data["ports"] = {pname: port.direction for pname, port in mod.ports.items()}
    if mod.devices:
        data["devices"] = {ref: _format_device_line(dev) for ref, dev in mod.devices.items()}
    if mod.instances:
        data["instances"] = {iname: _format_instance_line(inst) for iname, inst in mod.instances.items()}
    if mod.sim:
        data["sim"] = dict(mod.sim)
    if extensions:
        data["extensions"] = extensions
    return format_ckt_dict(data, normalize_numbers=True)


def write_design_to_ckt_json(design: Design, out_dir: Path) -> list[Path]:
    """Write top and submodule canonical .ckt.json files and return [top_path, *sub_paths]."""
    out_dir.mkdir(parents=True, exist_ok=True)
    sub_paths: list[Path] = []
    for mname, mod in design.modules.items():
        if mname == design.root.name:
            continue
        p = out_dir / f"{mname.lower()}.ckt.json"
        doc = module_to_ckt_dict(mod, available_modules=design.modules)
        p.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sub_paths.append(p)
    top_path = out_dir / f"{design.root.name.lower()}.ckt.json"
    top_doc = module_to_ckt_dict(design.root, available_modules=design.modules)
    top_path.write_text(json.dumps(top_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return [top_path, *sub_paths]
