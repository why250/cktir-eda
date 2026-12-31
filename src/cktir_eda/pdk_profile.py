"""Declarative multi-PDK profile registry for Xschem materialization, extraction, and ngspice parity.

Consolidates PDK-specific conventions (symbol paths, model aliases, unit/parameter normalization,
symbol geometry metrics, xschemrc library paths, and default ngspice library directives) behind a
single ``PdkProfile`` interface so core geometry, routing, and extraction modules stay PDK-agnostic.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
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
    "all_pdk_sym_lib_prefixes",
    "format_sky130_micron_value",
    "get_pdk_profile",
    "infer_pdk_profile",
    "list_pdk_profiles",
    "register_pdk_profile",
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

_SI_NUM_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z\u00b5]*)$")
_SKY130_UM_SCALE: dict[str, float] = {
    "m": 1e3, "u": 1.0, "um": 1.0, "\u00b5": 1.0, "\u00b5m": 1.0,
    "n": 1e-3, "nm": 1e-3, "p": 1e-6, "pm": 1e-6, "f": 1e-9, "fm": 1e-9,
}
_SPICEPREFIX_X_KINDS = frozenset({"M", "R", "C", "L", "D", "Q"})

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


def format_sky130_micron_value(val: str) -> str:
    """Convert SI-suffixed or scientific-meter geometry strings to dimensionless SKY130 microns."""
    s = val.strip()
    if not s or (s.startswith("{") and s.endswith("}")):
        return s
    m = _SI_NUM_RE.match(s)
    if not m:
        return s
    num_s, suf = m.group(1), m.group(2).lower()
    num = float(num_s)
    if num < 0:
        return s
    if num == 0.0:
        return "0"
    if not suf:
        um = num * 1e6 if ("e" in num_s.lower() and abs(num) < 1e-3) else num
    elif suf in _SKY130_UM_SCALE:
        um = num * _SKY130_UM_SCALE[suf]
    else:
        return s
    out = f"{um:.9f}".rstrip("0").rstrip(".")
    return out if out and out != "-0" else "0"


def sky130_micron_to_si(val: str) -> str:
    """Convert dimensionless SKY130 micron geometry strings back to SI 'u' suffix for SVS parity."""
    s = val.strip()
    if not s or (s.startswith("{") and s.endswith("}")):
        return s
    m = _SI_NUM_RE.match(s)
    if not m or m.group(2):
        return s
    num = float(m.group(1))
    if num <= 0 or ("e" in m.group(1).lower() and abs(num) < 1e-3):
        return s
    return f"{s}u"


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
    corner_supplies: Mapping[str, tuple[float, float]] = None  # type: ignore[assignment]
    osdi_models: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.corner_supplies is None:
            object.__setattr__(self, "corner_supplies", dict(_DEFAULT_CORNER_SUPPLIES))

    @property
    def xschem_lib_env_path(self) -> str:
        """Return ``$env(PDK_ROOT)/<xschem_lib_relpath>`` for project-local xschemrc files."""
        return f"$env(PDK_ROOT)/{self.xschem_lib_relpath}"


class PdkProfile(Protocol):
    """Declarative protocol encapsulating all PDK-specific Xschem & simulation rules."""

    name: str
    model_prefixes: tuple[str, ...]
    sym_lib_prefixes: tuple[str, ...]
    sim: PdkSimConfig

    def matches_model(self, model: str) -> bool: ...
    def matches_sym_path(self, sym_path: str) -> bool: ...
    def resolve_sym_path(self, model: str) -> str | None: ...
    def normalize_export_model(self, model: str) -> str: ...
    def normalize_import_model(self, sym_path: str, raw_model: str) -> str: ...
    def normalize_export_ref(self, ref: str, sym_path: str) -> str: ...
    def get_symbol_metrics(
        self, sym_path: str, *, dev_kind: str = "", pin_names: Collection[str] = ()
    ) -> SymbolGeometryMetrics: ...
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
    def normalize_import_params(
        self, sym_path: str, kind: str, attrs: Mapping[str, str]
    ) -> dict[str, str]: ...
    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device: ...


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

    def normalize_import_params(
        self, sym_path: str, kind: str, attrs: Mapping[str, str]
    ) -> dict[str, str]:
        return {}

    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device:
        return dev


class Sky130Profile(BasePdkProfile):
    """SKY130 (sky130A / sky130_fd_pr) Xschem & ngspice profile."""

    name = "sky130"
    model_prefixes = ("sky130_fd_pr__", "sky130_")
    sym_lib_prefixes = ("sky130_fd_pr/",)
    sim = PdkSimConfig(
        pdk_env_name="sky130A",
        xschem_lib_relpath="sky130A/libs.tech/xschem",
        ngspice_lib_relpath="sky130A/libs.tech/ngspice",
        default_lib_directive=".lib $::env(PDK_ROOT)/sky130A/libs.tech/ngspice/sky130.lib.spice tt",
        corner_supplies=_DEFAULT_CORNER_SUPPLIES,
    )

    _THREE_PIN_RES_PREFIXES = (
        "sky130_fd_pr/res_high_po",
        "sky130_fd_pr/res_xhigh_po",
        "sky130_fd_pr/res_generic_nd",
        "sky130_fd_pr/res_generic_pd",
        "sky130_fd_pr/res_iso_pw",
    )

    def resolve_sym_path(self, model: str) -> str | None:
        low = model.lower()
        if low.startswith("sky130_fd_pr__"):
            short = model[len("sky130_fd_pr__"):]
            return f"sky130_fd_pr/{short}.sym"
        if low.startswith("sky130_"):
            return f"sky130_fd_pr/{model}.sym"
        return None

    def normalize_export_model(self, model: str) -> str:
        if model.lower().startswith("sky130_fd_pr__"):
            return model[len("sky130_fd_pr__"):]
        return model

    def normalize_import_model(self, sym_path: str, raw_model: str) -> str:
        if self.matches_sym_path(sym_path) and raw_model and not raw_model.startswith("sky130_fd_pr__"):
            return f"sky130_fd_pr__{raw_model}"
        return raw_model

    def normalize_export_ref(self, ref: str, sym_path: str) -> str:
        if not self.matches_sym_path(sym_path):
            return ref
        if len(ref) >= 2 and ref[0].upper() == "X" and ref[1].upper() in _SPICEPREFIX_X_KINDS:
            return ref[1:]
        return ref

    def get_symbol_metrics(
        self, sym_path: str, *, dev_kind: str = "", pin_names: Collection[str] = ()
    ) -> SymbolGeometryMetrics:
        sym_low = sym_path.lower()
        b_key = "SUB" if "SUB" in pin_names else "B"
        if sym_low.startswith("sky130_fd_pr/cap_var_") and b_key in pin_names:
            offs = {"P": (0.0, -30.0), "N": (0.0, 30.0), b_key: (-40.0, 20.0)}
            return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))
        if sym_low.startswith(self._THREE_PIN_RES_PREFIXES) and b_key in pin_names:
            offs = {"P": (0.0, -30.0), "N": (0.0, 30.0), b_key: (-20.0, 0.0)}
            return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))
        return super().get_symbol_metrics(sym_path, dev_kind=dev_kind, pin_names=pin_names)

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
            attrs.append(fmt_attr("W", format_sky130_micron_value(w_val)))
            attrs.append(fmt_attr("L", format_sky130_micron_value(l_val)))
            attrs.append(fmt_attr("nf", rp(dev.params.get("nf", "1"))))
            attrs.append(fmt_attr("mult", rp(dev.params.get("m", dev.params.get("mult", "1")))))
            return attrs
        if dev.kind in ("npn", "pnp", "diode"):
            return super().format_export_attrs(dev, sym_path, rp, fmt_attr)

        sym_low = sym_path.lower()
        attrs.append(fmt_attr("model", sym_model))
        if dev.value:
            attrs.append(fmt_attr("value", rp(dev.value)))
        is_sky_mim = sym_low.startswith("sky130_fd_pr/cap_mim_")
        is_sky_var = sym_low.startswith("sky130_fd_pr/cap_var_")
        for k_src, k_dst in (
            ("w", "W"),
            ("l", "L"),
            ("mf", "MF" if is_sky_mim else "mf"),
            ("vm", "VM" if is_sky_var else "vm"),
            ("m", "m"),
            ("mult", "mult"),
        ):
            if k_src in dev.params:
                if (is_sky_mim or is_sky_var) and k_src in ("m", "mult"):
                    continue
                pv = rp(dev.params[k_src])
                attrs.append(fmt_attr(k_dst, format_sky130_micron_value(pv) if k_src in ("w", "l") else pv))
        if is_sky_mim:
            if "MF" not in {a.split("=", 1)[0] for a in attrs} and "m" in dev.params:
                attrs.append(fmt_attr("MF", rp(dev.params["m"])))
            # Override upstream xschem_sky130 format="... MF=@MF m=@MF" to prevent ngspice double-multiplication.
            attrs.append('format="@spiceprefix@name @pinlist sky130_fd_pr__@model W=@W L=@L MF=@MF"')
        if is_sky_var:
            if "VM" not in {a.split("=", 1)[0] for a in attrs} and "m" in dev.params:
                attrs.append(fmt_attr("VM", rp(dev.params["m"])))
            # Override upstream xschem_sky130 format="... VM=@VM m=@VM" to prevent ngspice double-multiplication.
            attrs.append('format="@spiceprefix@name @pinlist sky130_fd_pr__@model W=@W L=@L VM=@VM"')
        return attrs

    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device:
        np = dict(dev.params)
        if np.get("md", "").lower().startswith("sky130_fd_pr__"):
            for gk in ("w", "l"):
                if gk in np:
                    np[gk] = sky130_micron_to_si(np[gk])
        if dev.kind == "res" and np.get("md", "").startswith("sky130_fd_pr__res_high_po_"):
            np.pop("w", None)
        return replace(dev, params=np) if np != dev.params else dev


class IhpSg13g2Profile(BasePdkProfile):
    """IHP SG13G2 (ihp-sg13g2 / sg13g2_pr) Xschem & ngspice OSDI profile."""

    name = "ihp_sg13g2"
    model_prefixes = ("sg13g2_", "sg13_")
    sym_lib_prefixes = ("sg13g2_pr/",)
    sim = PdkSimConfig(
        pdk_env_name="ihp-sg13g2",
        xschem_lib_relpath="ihp-sg13g2/libs.tech/xschem",
        ngspice_lib_relpath="ihp-sg13g2/libs.tech/ngspice",
        default_lib_directive=".lib $::env(PDK_ROOT)/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib mos_tt",
        corner_supplies=_SG13G2_CORNER_SUPPLIES,
        osdi_models=("psp103", "r3_cmc", "mosvar"),
    )

    # Magic/Netgen LVS netlists emit bare `rfcmim` / `cmim`, while ngspice capacitors_mod.lib defines `cap_rfcmim` / `cap_cmim`.
    _MODEL_ALIASES: dict[str, str] = {
        "rfcmim": "cap_rfcmim",
        "cmim": "cap_cmim",
        "cap_rfcmim": "cap_rfcmim",
        "cap_cmim": "cap_cmim",
    }

    def resolve_sym_path(self, model: str) -> str | None:
        low = model.lower()
        if low in self._MODEL_ALIASES:
            return f"sg13g2_pr/{self._MODEL_ALIASES[low]}.sym"
        if low.startswith(("sg13g2_", "sg13_")):
            return f"sg13g2_pr/{model}.sym"
        return None

    def normalize_export_model(self, model: str) -> str:
        low = model.lower()
        return self._MODEL_ALIASES.get(low, model)

    def get_symbol_metrics(
        self, sym_path: str, *, dev_kind: str = "", pin_names: Collection[str] = ()
    ) -> SymbolGeometryMetrics:
        sym_low = sym_path.lower()
        if "svaricap" in sym_low:
            offs = dict(_SG13G2_SVARICAP_OFFSETS)
            return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))
        if "rfcmim" in sym_low:
            offs = dict(_SG13G2_RFCMIM_OFFSETS)
            return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))
        return super().get_symbol_metrics(sym_path, dev_kind=dev_kind, pin_names=pin_names)

    def infer_kind_and_pins(
        self, sym_path: str, attrs: Mapping[str, str]
    ) -> tuple[str, dict[str, tuple[float, float]]] | None:
        if not self.matches_sym_path(sym_path):
            return None
        low_sym = sym_path.lower()
        low = (attrs.get("model", "") or sym_path).lower()
        if "svaricap" in low_sym or "svaricap" in low:
            return "cap", dict(_SG13G2_SVARICAP_OFFSETS)
        if "rfcmim" in low_sym or "rfcmim" in low:
            return "cap", dict(_SG13G2_RFCMIM_OFFSETS)
        return super().infer_kind_and_pins(sym_path, attrs)

    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device:
        md = dev.params.get("md", "")
        canon = self._MODEL_ALIASES.get(md.lower())
        if canon and canon != md:
            np = dict(dev.params)
            np["md"] = canon
            return replace(dev, params=np)
        return dev


class Gf180mcuProfile(BasePdkProfile):
    """GF180MCU (gf180mcuD / gf180mcu_fd_pr) Xschem & ngspice profile."""

    name = "gf180mcu"
    model_prefixes = ("gf180mcu_fd_pr__", "gf180mcu_")
    sym_lib_prefixes = ("gf180mcu_fd_pr/",)
    sim = PdkSimConfig(
        pdk_env_name="gf180mcuD",
        xschem_lib_relpath="gf180mcuD/libs.tech/xschem",
        ngspice_lib_relpath="gf180mcuD/libs.tech/ngspice",
        default_lib_directive=".include $::env(PDK_ROOT)/gf180mcuD/libs.tech/ngspice/design.ngspice",
        corner_supplies=_DEFAULT_CORNER_SUPPLIES,
    )

    def resolve_sym_path(self, model: str) -> str | None:
        low = model.lower()
        if low.startswith("gf180mcu_fd_pr__"):
            short = model[len("gf180mcu_fd_pr__"):]
            return f"gf180mcu_fd_pr/{short}.sym"
        if low.startswith("gf180mcu_"):
            return f"gf180mcu_fd_pr/{model}.sym"
        return None


SKY130_PROFILE = Sky130Profile()
IHP_SG13G2_PROFILE = IhpSg13g2Profile()
GF180MCU_PROFILE = Gf180mcuProfile()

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
    """Infer the active ``PdkProfile`` from device model prefixes when not explicitly provided."""
    mods = design_or_mod.modules.values() if isinstance(design_or_mod, Design) else (design_or_mod,)
    for mod in mods:
        for dev in mod.devices.values():
            md = dev.params.get("md", "")
            if not md:
                continue
            for profile in _PDK_REGISTRY.values():
                if profile.matches_model(md):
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


def all_pdk_sym_lib_prefixes() -> tuple[str, ...]:
    """Return all registered PDK symbol library path prefixes (e.g. ``'sky130_fd_pr/'``)."""
    prefixes: list[str] = []
    for profile in _PDK_REGISTRY.values():
        for pref in profile.sym_lib_prefixes:
            if pref not in prefixes:
                prefixes.append(pref)
    return tuple(prefixes)
