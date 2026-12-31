"""Declarative multi-PDK profile registry for Xschem materialization, extraction, and ngspice parity.

Consolidates PDK-specific conventions (symbol paths, model aliases, unit/parameter normalization,
symbol geometry metrics, label keepout boxes, xschemrc library paths, and ngspice `.lib`/OSDI
directives) behind a single ``PdkProfile`` interface so core geometry, routing, extraction, and
parity modules stay PDK-agnostic.
"""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from cktir.model import Design, Device, Module

__all__ = [
    "BasePdkProfile",
    "GF180MCU_PROFILE",
    "IHP_SG13G2_PROFILE",
    "PdkProfile",
    "PdkSimConfig",
    "SKY130_PROFILE",
    "SymbolGeometryMetrics",
    "align_sky130_xschem_mos_defaults",
    "all_bench_lib_strip_markers",
    "all_pdk_sym_lib_prefixes",
    "format_sky130_micron_value",
    "get_pdk_profile",
    "infer_pdk_profile",
    "infer_pdk_profile_from_spice",
    "list_pdk_profiles",
    "register_pdk_profile",
    "render_pdk_lib_directive",
    "resolve_profile_for_device",
    "resolve_profile_for_model",
    "resolve_profile_for_sym",
    "sky130_micron_to_si",
    "unregister_pdk_profile",
]

_PDK_MOS_OFFSETS: dict[str, tuple[float, float]] = {"D": (20.0, -30.0), "G": (-20.0, 0.0), "S": (20.0, 30.0), "B": (20.0, 0.0)}
_PDK_PMOS_OFFSETS: dict[str, tuple[float, float]] = {"S": (20.0, -30.0), "G": (-20.0, 0.0), "D": (20.0, 30.0), "B": (20.0, 0.0)}
_PDK_TWO_PIN_OFFSETS: dict[str, tuple[float, float]] = {"P": (0.0, -30.0), "N": (0.0, 30.0)}
_PDK_DIODE_OFFSETS: dict[str, tuple[float, float]] = {"A": (0.0, -30.0), "K": (0.0, 30.0)}
_PDK_NPN_OFFSETS: dict[str, tuple[float, float]] = {"C": (20.0, -30.0), "B": (-20.0, 0.0), "E": (20.0, 30.0)}
_PDK_PNP_OFFSETS: dict[str, tuple[float, float]] = {"E": (20.0, -30.0), "B": (-20.0, 0.0), "C": (20.0, 30.0)}

_SG13G2_RFCMIM_OFFSETS: dict[str, tuple[float, float]] = {"P": (0.0, -30.0), "N": (0.0, 30.0), "SUB": (-30.0, 0.0)}
_SG13G2_SVARICAP_OFFSETS: dict[str, tuple[float, float]] = {"P": (-40.0, 0.0), "N": (40.0, 0.0), "CTRL": (0.0, -30.0), "SUB": (0.0, 30.0)}

_DEFAULT_CORNER_SUPPLIES: dict[str, tuple[float, float]] = {
    "tt": (1.8, 27.0),
    "ss": (1.62, 125.0),
    "ff": (1.95, -40.0),
    "sf": (1.8, 27.0),
    "fs": (1.8, 27.0),
}

_SG13G2_CORNER_SUPPLIES: dict[str, tuple[float, float]] = {
    "tt": (1.2, 27.0),
    "ss": (1.08, 125.0),
    "ff": (1.32, -40.0),
    "sf": (1.2, 27.0),
    "fs": (1.2, 27.0),
}


def _bbox_from_pins(offsets: Mapping[str, tuple[float, float]], pad: float = 10.0) -> tuple[float, float, float, float]:
    if not offsets:
        return (-20.0, -20.0, 20.0, 20.0)
    xs = [pt[0] for pt in offsets.values()]
    ys = [pt[1] for pt in offsets.values()]
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    if x2 - x1 < 20.0:
        x1, x2 = x1 - pad, x2 + pad
    if y2 - y1 < 20.0:
        y1, y2 = y1 - pad, y2 + pad
    return (x1, y1, x2, y2)


@dataclass(frozen=True)
class SymbolGeometryMetrics:
    """Numeric geometry metadata for a native PDK symbol (Apache-2.0 safe)."""

    pin_offsets: dict[str, tuple[float, float]]
    body_bbox: tuple[float, float, float, float]
    label_keepout_boxes: tuple[tuple[float, float, float, float], ...] = ()


@dataclass(frozen=True)
class PdkSimConfig:
    """Project xschemrc and ngspice/OSDI simulation configuration for one PDK."""

    pdk_env_name: str
    xschem_lib_relpath: str
    ngspice_lib_relpath: str
    default_lib_directive: str
    bench_lib_template: str = ""
    bench_lib_strip_markers: tuple[str, ...] = ()
    corner_supplies: Mapping[str, tuple[float, float]] = None  # type: ignore[assignment]
    osdi_models: tuple[str, ...] = ()
    xschem_extra_lib_relpaths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.corner_supplies is None:
            object.__setattr__(self, "corner_supplies", dict(_DEFAULT_CORNER_SUPPLIES))

    @property
    def xschem_lib_env_path(self) -> str:
        """Return ``$env(PDK_ROOT)/<xschem_lib_relpath>`` for project-local xschemrc files."""
        return f"$env(PDK_ROOT)/{self.xschem_lib_relpath}"

    @property
    def xschem_extra_lib_env_paths(self) -> tuple[str, ...]:
        """Return additional ``$env(PDK_ROOT)/<relpath>`` entries for project-local xschemrc."""
        return tuple(f"$env(PDK_ROOT)/{rel}" for rel in self.xschem_extra_lib_relpaths)

    def format_lib_directive(self, pdk_root: str, corner: str = "tt") -> str:
        """Render a concrete ``.lib`` / ``.include`` bench header line for *pdk_root* and *corner*."""
        root = pdk_root.rstrip("/")
        if self.bench_lib_template:
            return self.bench_lib_template.format(pdk_root=root, corner=corner)
        return self.default_lib_directive.replace("$::env(PDK_ROOT)", root)


class PdkProfile(Protocol):
    """Declarative protocol encapsulating all PDK-specific Xschem & simulation rules."""

    name: str
    model_prefixes: tuple[str, ...]
    sym_lib_prefixes: tuple[str, ...]
    sim: PdkSimConfig

    def matches_model(self, model: str) -> bool: ...
    def matches_sym_path(self, sym_path: str) -> bool: ...
    def effective_model(self, dev: Device) -> str:
        return str(dev.params.get("md", "")).strip()

    def resolve_sym_path(self, model: str) -> str | None: ...
    def normalize_export_model(self, model: str) -> str: ...
    def normalize_import_model(self, sym_path: str, raw_model: str) -> str: ...
    def normalize_export_ref(self, ref: str, sym_path: str) -> str: ...
    def get_symbol_metrics(
        self, sym_path: str, *, dev_kind: str = "", pin_names: Collection[str] = ()
    ) -> SymbolGeometryMetrics: ...
    def get_label_keepout_boxes(
        self,
        sym_path: str,
        *,
        ref: str,
        orient: str,
        x: float,
        y: float,
        attrs: Sequence[str] = (),
    ) -> tuple[tuple[float, float, float, float], ...]: ...
    def format_export_attrs(
        self,
        dev: Device,
        sym_path: str,
        rp: Callable[[str], str],
        fmt_attr: Callable[[str, str], str],
    ) -> list[str]: ...
    def infer_kind_and_pins(
        self, sym_path: str, attrs: Mapping[str, str]
    ) -> tuple[str, dict[str, tuple[float, float]]] | None: ...
    def normalize_import_param(self, sym_path: str, key: str, value: str) -> str: ...
    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device: ...
    def normalize_bench_spice(self, spice_text: str, *, align_defaults: bool = False) -> str: ...
    def needs_wide_bulk_tie_clearance(self, sym_path: str) -> bool: ...
    def get_text_clearance_bbox(
        self,
        body: tuple[float, float, float, float],
        attrs: Sequence[str],
        sym_path: str,
    ) -> tuple[float, float, float, float] | None: ...
    def rewrite_native_spice_line(self, line: str) -> str: ...


class BasePdkProfile:
    """Reusable base implementation of ``PdkProfile`` with sensible PDK defaults."""

    name: str = ""
    model_prefixes: tuple[str, ...] = ()
    sym_lib_prefixes: tuple[str, ...] = ()
    sim: PdkSimConfig

    def matches_model(self, model: str) -> bool:
        low = model.lower()
        return any(low.startswith(pref) for pref in self.model_prefixes)

    def matches_sym_path(self, sym_path: str) -> bool:
        low = sym_path.lower()
        return any(low.startswith(pref) for pref in self.sym_lib_prefixes)

    def resolve_sym_path(self, model: str) -> str | None:
        if not self.sym_lib_prefixes or not self.matches_model(model):
            return None
        return f"{self.sym_lib_prefixes[0]}{model}.sym"

    def normalize_export_model(self, model: str) -> str:
        return model

    def normalize_import_model(self, sym_path: str, raw_model: str) -> str:
        return raw_model

    def normalize_export_ref(self, ref: str, sym_path: str) -> str:
        return ref

    def get_symbol_metrics(
        self, sym_path: str, *, dev_kind: str = "", pin_names: Collection[str] = ()
    ) -> SymbolGeometryMetrics:
        kind = dev_kind.lower()
        if kind == "pmos":
            offs = dict(_PDK_PMOS_OFFSETS)
        elif kind == "nmos":
            offs = dict(_PDK_MOS_OFFSETS)
        elif kind == "npn":
            offs = dict(_PDK_NPN_OFFSETS)
        elif kind == "pnp":
            offs = dict(_PDK_PNP_OFFSETS)
        elif kind == "diode":
            offs = dict(_PDK_DIODE_OFFSETS) if "A" in pin_names else dict(_PDK_TWO_PIN_OFFSETS)
        else:
            offs = dict(_PDK_TWO_PIN_OFFSETS)
        return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))

    def get_label_keepout_boxes(
        self,
        sym_path: str,
        *,
        ref: str,
        orient: str,
        x: float,
        y: float,
        attrs: Sequence[str] = (),
    ) -> tuple[tuple[float, float, float, float], ...]:
        return ()

    def format_export_attrs(
        self,
        dev: Device,
        sym_path: str,
        rp: Callable[[str], str],
        fmt_attr: Callable[[str, str], str],
    ) -> list[str]:
        md = rp(dev.params.get("md", ""))
        sym_model = self.normalize_export_model(md)
        attrs: list[str] = [f"name={self.normalize_export_ref(dev.ref, sym_path)}"]
        if dev.kind in ("nmos", "pmos"):
            attrs.append(fmt_attr("model", sym_model))
            w_val = rp(dev.params.get("w", dev.params.get("W", "1u")))
            l_val = rp(dev.params.get("l", dev.params.get("L", "180n")))
            attrs.append(fmt_attr("W", w_val))
            attrs.append(fmt_attr("L", l_val))
            attrs.append(fmt_attr("nf", rp(dev.params.get("nf", "1"))))
            attrs.append(fmt_attr("mult", rp(dev.params.get("m", dev.params.get("mult", "1")))))
            return attrs
        if dev.kind in ("npn", "pnp"):
            attrs.append(fmt_attr("model", sym_model))
            for k in ("area", "m", "mult"):
                if k in dev.params:
                    attrs.append(fmt_attr(k, rp(dev.params[k])))
            return attrs
        if dev.kind == "diode":
            attrs.append(fmt_attr("model", sym_model))
            for k in ("area", "pj", "m", "mult"):
                if k in dev.params:
                    attrs.append(fmt_attr(k, rp(dev.params[k])))
            return attrs
        attrs.append(fmt_attr("model", sym_model))
        if dev.value:
            attrs.append(fmt_attr("value", rp(dev.value)))
        for k_src, k_dst in (("w", "W"), ("l", "L"), ("mf", "mf"), ("vm", "vm"), ("m", "m"), ("mult", "mult")):
            if k_src in dev.params:
                attrs.append(fmt_attr(k_dst, rp(dev.params[k_src])))
        return attrs

    def infer_kind_and_pins(
        self, sym_path: str, attrs: Mapping[str, str]
    ) -> tuple[str, dict[str, tuple[float, float]]] | None:
        if not self.matches_sym_path(sym_path):
            return None
        low = (attrs.get("model", "") or sym_path).lower()
        if "pfet" in low or "pmos" in low:
            return "pmos", dict(_PDK_PMOS_OFFSETS)
        if "nfet" in low or "nmos" in low:
            return "nmos", dict(_PDK_MOS_OFFSETS)
        if "pnp" in low:
            return "pnp", dict(_PDK_PNP_OFFSETS)
        if "npn" in low:
            return "npn", dict(_PDK_NPN_OFFSETS)
        if "diode" in low:
            return "diode", dict(_PDK_DIODE_OFFSETS)
        if "cap" in low or "mim" in low:
            return "cap", dict(_PDK_TWO_PIN_OFFSETS)
        if "ind" in low:
            return "ind", dict(_PDK_TWO_PIN_OFFSETS)
        return "res", dict(_PDK_TWO_PIN_OFFSETS)

    def normalize_import_param(self, sym_path: str, key: str, value: str) -> str:
        return value

    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device:
        return dev

    def normalize_bench_spice(self, spice_text: str, *, align_defaults: bool = False) -> str:
        return spice_text

    def effective_model(self, dev: Device) -> str:
        return str(dev.params.get('md', '')).strip()

    def needs_wide_bulk_tie_clearance(self, sym_path: str) -> bool:
        return False

    def get_text_clearance_bbox(
        self,
        body: tuple[float, float, float, float],
        attrs: Sequence[str],
        sym_path: str,
    ) -> tuple[float, float, float, float] | None:
        return None

    def rewrite_native_spice_line(self, line: str) -> str:
        return line


from ._pdk_builtins import (  # noqa: E402
    GF180MCU_PROFILE,
    IHP_SG13G2_PROFILE,
    SKY130_PROFILE,
    align_sky130_xschem_mos_defaults,
    format_sky130_micron_value,
    sky130_micron_to_si,
)

_PDK_REGISTRY: dict[str, PdkProfile] = {
    SKY130_PROFILE.name: SKY130_PROFILE,
    IHP_SG13G2_PROFILE.name: IHP_SG13G2_PROFILE,
    GF180MCU_PROFILE.name: GF180MCU_PROFILE,
}


def register_pdk_profile(profile: PdkProfile) -> None:
    """Register or override a ``PdkProfile`` by normalized lowercase name."""
    key = profile.name.strip().lower()
    if not key:
        raise ValueError("PdkProfile.name must be a non-empty string.")
    _PDK_REGISTRY[key] = profile


def unregister_pdk_profile(name: str) -> PdkProfile | None:
    """Remove a registered ``PdkProfile`` by name (primarily for test cleanup)."""
    return _PDK_REGISTRY.pop(name.strip().lower(), None)


def list_pdk_profiles() -> tuple[str, ...]:
    """Return sorted names of all currently registered PDK profiles."""
    return tuple(sorted(_PDK_REGISTRY))


def get_pdk_profile(name: str | None) -> PdkProfile | None:
    """Look up a registered ``PdkProfile`` by name (case-insensitive)."""
    if not name:
        return None
    return _PDK_REGISTRY.get(name.strip().lower())


def infer_pdk_profile(design_or_mod: Design | Module) -> PdkProfile | None:
    """Infer the active ``PdkProfile`` from device models when not explicitly provided."""
    mods = design_or_mod.modules.values() if isinstance(design_or_mod, Design) else (design_or_mod,)
    for mod in mods:
        for dev in mod.devices.values():
            for profile in _PDK_REGISTRY.values():
                md = profile.effective_model(dev) if hasattr(profile, "effective_model") else dev.params.get("md", "")
                if md and profile.matches_model(md):
                    return profile
    return None


def infer_pdk_profile_from_spice(spice_text: str) -> PdkProfile | None:
    """Infer the active ``PdkProfile`` from raw SPICE text by scanning registered model prefixes."""
    low = spice_text.lower()
    for profile in _PDK_REGISTRY.values():
        if any(pref in low for pref in profile.model_prefixes):
            return profile
    return None


def resolve_profile_for_sym(sym_path: str) -> PdkProfile | None:
    """Return the registered ``PdkProfile`` owning *sym_path*, if any."""
    for profile in _PDK_REGISTRY.values():
        if profile.matches_sym_path(sym_path):
            return profile
    return None


def resolve_profile_for_model(model: str, pdk: str | None = None) -> PdkProfile | None:
    """Resolve the ``PdkProfile`` for *model*, prioritizing explicit *pdk* then prefix match."""
    if not model:
        return None
    if pdk:
        explicit = get_pdk_profile(pdk)
        if explicit is not None and explicit.resolve_sym_path(model) is not None:
            return explicit
    for profile in _PDK_REGISTRY.values():
        if profile.matches_model(model) and profile.resolve_sym_path(model) is not None:
            return profile
    return None


def resolve_profile_for_device(dev: Device, pdk: str | None = None) -> tuple[PdkProfile | None, str]:
    """Resolve ``(PdkProfile, effective_model)`` for *dev*, recovering implicit PDK models."""
    raw_md = str(dev.params.get("md", "")).strip()
    if raw_md:
        prof = resolve_profile_for_model(raw_md, pdk)
        if prof is not None:
            return prof, raw_md
    candidates = [get_pdk_profile(pdk)] if pdk else list(_PDK_REGISTRY.values())
    for profile in candidates:
        if profile is None:
            continue
        eff = profile.effective_model(dev) if hasattr(profile, "effective_model") else raw_md
        if eff and profile.matches_model(eff) and profile.resolve_sym_path(eff) is not None:
            return profile, eff
    return None, raw_md


def all_pdk_sym_lib_prefixes() -> tuple[str, ...]:
    """Return all registered PDK symbol library path prefixes (e.g. ``'sky130_fd_pr/'``)."""
    prefixes: list[str] = []
    for profile in _PDK_REGISTRY.values():
        for pref in profile.sym_lib_prefixes:
            if pref not in prefixes:
                prefixes.append(pref)
    return tuple(prefixes)


def all_bench_lib_strip_markers() -> tuple[str, ...]:
    """Return all registered PDK `.lib` filename markers stripped by bench normalization."""
    markers: list[str] = []
    for profile in _PDK_REGISTRY.values():
        for mk in profile.sim.bench_lib_strip_markers:
            if mk not in markers:
                markers.append(mk)
    return tuple(markers)


def render_pdk_lib_directive(pdk_root: str, *, corner: str = "tt", pdk: str | None = None) -> str:
    """Render the ngspice ``.lib``/``.include`` bench header for *pdk* (defaults to ``sky130``)."""
    profile = get_pdk_profile(pdk or "sky130")
    if profile is None:
        raise ValueError(f"Unsupported PDK '{pdk}'. Expected one of {list(list_pdk_profiles())}.")
    eff_corner = corner
    if profile.name == "ihp_sg13g2" and not corner.startswith("mos_"):
        eff_corner = f"mos_{corner}"
    return profile.sim.format_lib_directive(pdk_root, corner=eff_corner)
