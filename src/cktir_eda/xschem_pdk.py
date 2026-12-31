"""PDK symbol catalog facade (via pdk_profile) and SerDes K/S/B primitive stubs for Xschem."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from cktir.model import Design, Device, Module

from ._pdk_builtins import format_ihp_tcleval_geom, ihp_body_net, tap_wl_from_area_perimeter
from .pdk_profile import (
    _PDK_MOS_OFFSETS,
    _PDK_PMOS_OFFSETS,
    _PDK_TWO_PIN_OFFSETS,
    _SG13G2_RFCMIM_OFFSETS,
    _SG13G2_SVARICAP_OFFSETS,
    format_sky130_micron_value,
    infer_pdk_profile,
    resolve_profile_for_device,
    resolve_profile_for_model,
    resolve_profile_for_sym,
    sky130_micron_to_si,
)

__all__ = [
    "XschemSymbolSpec",
    "_EXTRA_SPICE_PARAMS",
    "_GENERIC_SYM_MAP",
    "_PDK_MOS_OFFSETS",
    "_PDK_PMOS_OFFSETS",
    "_PDK_TWO_PIN_OFFSETS",
    "_SG13G2_RFCMIM_OFFSETS",
    "_SG13G2_SVARICAP_OFFSETS",
    "fmt_xschem_attr",
    "format_ihp_tcleval_geom",
    "format_sky130_micron_value",
    "ihp_body_net",
    "infer_kind_and_pins_from_sym",
    "infer_pdk",
    "normalize_xschem_spiceprefix_ref",
    "resolve_xschem_device_symbol",
    "resolve_xschem_symbol",
    "sky130_micron_to_si",
    "tap_wl_from_area_perimeter",
]


@dataclass(frozen=True)
class XschemSymbolSpec:
    """Resolved Xschem symbol path, pin offsets, attributes, and optional local .sym stub text."""

    sym_path: str
    pin_offsets: dict[str, tuple[float, float]]
    attrs: list[str]
    inline_sym_text: str | None = None


_GENERIC_SYM_MAP: dict[str, str] = {
    "nmos": "devices/nmos4.sym", "pmos": "devices/pmos4.sym", "res": "devices/res.sym", "cap": "devices/capa.sym",
    "ind": "devices/ind.sym", "diode": "devices/diode.sym", "npn": "devices/npn.sym", "pnp": "devices/pnp.sym",
    "vsrc": "devices/vsource.sym", "isrc": "devices/isource.sym",
}

_GENERIC_PIN_OFFSETS: dict[str, dict[str, tuple[float, float]]] = {
    "devices/nmos4.sym": {"D": (20.0, -30.0), "G": (-20.0, 0.0), "S": (20.0, 30.0), "B": (20.0, 0.0)},
    "devices/pmos4.sym": {"S": (20.0, -30.0), "G": (-20.0, 0.0), "D": (20.0, 30.0), "B": (20.0, 0.0)},
    "devices/res.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)},
    "devices/capa.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)},
    "devices/ind.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)},
    "devices/diode.sym": {"A": (0.0, -30.0), "K": (0.0, 30.0)},
    "devices/npn.sym": {"C": (20.0, -30.0), "B": (-20.0, 0.0), "E": (20.0, 30.0)},
    "devices/pnp.sym": {"E": (20.0, -30.0), "B": (-20.0, 0.0), "C": (20.0, 30.0)},
    "devices/vsource.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)},
    "devices/isource.sym": {"P": (0.0, -30.0), "N": (0.0, 30.0)},
}

_BSRC_OFFSETS: dict[str, tuple[float, float]] = {"P": (0.0, -40.0), "N": (0.0, 40.0)}
_VSWITCH_OFFSETS: dict[str, tuple[float, float]] = {
    "P": (20.0, -40.0), "N": (20.0, 40.0), "CP": (-40.0, -20.0), "CN": (-40.0, 20.0),
}
_MUTUAL_OFFSETS: dict[str, tuple[float, float]] = {}

_BSRC_SYM_TEXT = """v {xschem version=3.4.5 file_version=1.2}
G {}
K {type=bsrc
format="@name @pinlist @value"
template="name=B1 value=V=0"}
V {}
S {}
E {}
L 4 -20 -20 20 -20 {}
L 4 20 -20 20 20 {}
L 4 20 20 -20 20 {}
L 4 -20 20 -20 -20 {}
L 4 0 -40 0 -20 {}
L 4 0 20 0 40 {}
B 5 -2.5 -42.5 2.5 -37.5 {name=P dir=inout}
B 5 -2.5 37.5 2.5 42.5 {name=N dir=inout}
T {@name} 25 -10 0 0 0.2 0.2 {}
T {@value} 25 8 0 0 0.2 0.2 {}
"""

_VSWITCH_SYM_TEXT = """v {xschem version=3.4.5 file_version=1.2}
G {}
K {type=vswitch
format="@name @pinlist @model"
template="name=S1 model=SW"}
V {}
S {}
E {}
L 4 -20 -20 20 -20 {}
L 4 20 -20 20 20 {}
L 4 20 20 -20 20 {}
L 4 -20 20 -20 -20 {}
L 4 20 -40 20 -20 {}
L 4 20 20 20 40 {}
L 4 -40 -20 -20 -20 {}
L 4 -40 20 -20 20 {}
B 5 17.5 -42.5 22.5 -37.5 {name=P dir=inout}
B 5 17.5 37.5 22.5 42.5 {name=N dir=inout}
B 5 -42.5 -22.5 -37.5 -17.5 {name=CP dir=in}
B 5 -42.5 17.5 -37.5 22.5 {name=CN dir=in}
T {@name} 25 -10 0 0 0.2 0.2 {}
T {@model} 25 8 0 0 0.2 0.2 {}
"""

_MUTUAL_SYM_TEXT = """v {xschem version=3.4.5 file_version=1.2}
G {}
K {type=mutual
format="@name @l1 @l2 @value"
template="name=K1 l1=L1 l2=L2 value=0.9"}
V {}
S {}
E {}
L 4 -40 -20 40 -20 {}
L 4 40 -20 40 20 {}
L 4 40 20 -40 20 {}
L 4 -40 20 -40 -20 {}
T {@name} -32 -12 0 0 0.2 0.2 {}
T {K=@value} -32 4 0 0 0.2 0.2 {}
"""

_EXTRA_SPICE_PARAMS: frozenset[str] = frozenset({
    "ad", "as", "pd", "ps", "nrd", "nrs", "sa", "sb", "sd", "ic", "tc1", "tc2", "vm",
    "v0", "v1", "td", "tr", "tf", "pw", "per", "ac", "dc", "phase", "freq", "amp",
    "$SUB", "A", "Nx", "P", "b", "ng", "wfeed",
})


def fmt_xschem_attr(k: str, v: str) -> str:
    """Format an attribute key=value for Xschem .sch, escaping braces/quotes for Tcl parsing."""
    if any(ch.isspace() or ch in '{}"\\' for ch in v):
        esc = v.replace("\\", "\\\\").replace('"', '\\"').replace("{", "\\{").replace("}", "\\}")
        return f'{k}="{esc}"'
    return f"{k}={v}"


_fmt_attr = fmt_xschem_attr


def _append_extra_spice_params(attrs: list[str], dev: Device, rp) -> None:
    existing = {a.split("=", 1)[0].lower() for a in attrs}
    for k, v in sorted(dev.params.items()):
        if k in _EXTRA_SPICE_PARAMS and k.lower() not in existing:
            attrs.append(_fmt_attr(k, rp(v)))


def _resolve_param(val: str, module_params: Mapping[str, str] | None) -> str:
    if module_params and val.startswith("{") and val.endswith("}") and val[1:-1] in module_params:
        return module_params[val[1:-1]]
    return val


def infer_pdk(design_or_mod: Design | Module) -> str | None:
    """Infer open PDK family from device model prefixes when not explicitly provided."""
    profile = infer_pdk_profile(design_or_mod)
    return profile.name if profile is not None else None


def normalize_xschem_spiceprefix_ref(ref: str, *, sym_path: str) -> str:
    """Normalize leading 'X' on PDK symbols carrying spiceprefix=X (delegates to PdkProfile)."""
    profile = resolve_profile_for_sym(sym_path)
    return profile.normalize_export_ref(ref, sym_path) if profile is not None else ref


def _apply_xschem_ext(spec: XschemSymbolSpec, dev: Device, ext: Mapping[str, object] | None) -> XschemSymbolSpec:
    merged: dict[str, object] = dict(ext or {})
    if isinstance(dev.extensions.get("xschem"), Mapping):
        merged.update(dev.extensions["xschem"])
    if not merged:
        return spec
    sym = str(merged["symbol"]) if merged.get("symbol") else spec.sym_path
    offsets = dict(_GENERIC_PIN_OFFSETS[sym]) if sym in _GENERIC_PIN_OFFSETS else dict(spec.pin_offsets)
    attrs = list(spec.attrs)
    if merged.get("format"):
        fmt_val = str(merged["format"])
        attrs = [a for a in attrs if not a.startswith("format=")]
        attrs.append(f'format="{fmt_val}"')
    extra_map: dict[str, object] = {}
    if isinstance(merged.get("attrs"), Mapping):
        extra_map.update(merged["attrs"])
    for k, v in merged.items():
        if k not in ("symbol", "format", "attrs") and v is not None:
            extra_map[k] = v
    for k, v in extra_map.items():
        vs = str(v)
        attrs = [a for a in attrs if not a.startswith(f"{k}=")]
        attrs.append(f'{k}="{vs}"' if " " in vs else f"{k}={vs}")
    return XschemSymbolSpec(sym, offsets, attrs, spec.inline_sym_text if sym == spec.sym_path else None)


def resolve_xschem_device_symbol(
    dev: Device, *, pdk: str | None = None, module_params: Mapping[str, str] | None = None,
    ext_override: Mapping[str, object] | None = None,
) -> XschemSymbolSpec:
    """Resolve Xschem symbol path, pin offsets, attributes, and optional stub .sym for any CktIR Device."""
    rp = lambda v: _resolve_param(v, module_params)  # noqa: E731
    attrs: list[str] = [f"name={dev.ref}"]

    if dev.kind == "bsrc":
        raw_expr = dev.value or dev.params.get("expr")
        if not raw_expr:
            for bk in ("V", "I", "v", "i"):
                if bk in dev.params:
                    raw_expr = f"{bk.upper()}={dev.params[bk].strip(chr(34))}"
                    break
        expr = rp(raw_expr or "V=0")
        attrs.append(_fmt_attr("value", expr))
        return _apply_xschem_ext(XschemSymbolSpec("cktir_bsrc.sym", dict(_BSRC_OFFSETS), attrs, _BSRC_SYM_TEXT), dev, ext_override)

    if dev.kind == "vswitch":
        md = rp(dev.params.get("md", dev.value or "SW"))
        attrs.append(f"model={md}")
        return _apply_xschem_ext(XschemSymbolSpec("cktir_vswitch.sym", dict(_VSWITCH_OFFSETS), attrs, _VSWITCH_SYM_TEXT), dev, ext_override)

    if dev.kind == "mutual":
        l1 = rp(dev.params.get("l1", "L1"))
        l2 = rp(dev.params.get("l2", "L2"))
        val = rp(dev.value or dev.params.get("k", "0.9"))
        attrs.extend([_fmt_attr("l1", l1), _fmt_attr("l2", l2), _fmt_attr("value", val)])
        return _apply_xschem_ext(XschemSymbolSpec("cktir_mutual.sym", dict(_MUTUAL_OFFSETS), attrs, _MUTUAL_SYM_TEXT), dev, ext_override)

    profile, raw_md = resolve_profile_for_device(dev, pdk)
    md = rp(raw_md) if raw_md else ""
    if profile is None and md:
        profile = resolve_profile_for_model(md, pdk)
    pdk_sym = profile.resolve_sym_path(md) if (profile is not None and md) else None

    if profile is not None and pdk_sym is not None:
        metrics = profile.get_symbol_metrics(pdk_sym, dev_kind=dev.kind, pin_names=dev.pins.keys())
        pdk_attrs = profile.format_export_attrs(dev, pdk_sym, rp, _fmt_attr)
        _append_extra_spice_params(pdk_attrs, dev, rp)
        if profile.name == "ihp_sg13g2" and md.lower() in {"ntap1", "ptap1"}:
            pdk_attrs[:] = [a for a in pdk_attrs if a.split("=", 1)[0] not in {"A", "P"}]
        from .xschem_sym_contract import ensure_required_format_params

        pdk_attrs = ensure_required_format_params(pdk_attrs, pdk_sym)
        return _apply_xschem_ext(XschemSymbolSpec(pdk_sym, dict(metrics.pin_offsets), pdk_attrs), dev, ext_override)

    sym = _GENERIC_SYM_MAP.get(dev.kind, "devices/res.sym")
    offsets = dict(_GENERIC_PIN_OFFSETS.get(sym, {"P": (0.0, -30.0), "N": (0.0, 30.0)}))
    if dev.kind in ("nmos", "pmos"):
        m_val = md or dev.kind
        attrs += [
            _fmt_attr("model", m_val),
            _fmt_attr("w", rp(dev.params.get("w", "1u"))),
            _fmt_attr("l", rp(dev.params.get("l", "180n"))),
            _fmt_attr("m", rp(dev.params.get("m", "1"))),
        ]
    elif dev.kind in ("npn", "pnp", "diode"):
        m_val = md or dev.kind
        attrs.append(_fmt_attr("model", m_val))
        if "area" in dev.params:
            attrs.append(_fmt_attr("area", rp(dev.params["area"])))
        elif dev.kind == "pnp":
            attrs.append('format="@spiceprefix@name @pinlist @model m=@m"')
        elif dev.kind == "npn":
            attrs.append('format="@name @pinlist @model m=@m"')
        else:
            attrs.append('format="@name @pinlist @model"')
        if dev.kind in ("npn", "pnp") and "m" in dev.params:
            attrs.append(f"m={rp(dev.params['m'])}")
    else:
        if md:
            attrs.append(_fmt_attr("model", md))
        eff_val = rp(dev.value) if dev.value else ""
        if not eff_val and dev.kind in ("vsrc", "isrc"):
            if dev.variant == "pulse" or ("v0" in dev.params and "v1" in dev.params):
                p_args = [rp(dev.params[k]) for k in ("v0", "v1", "td", "tr", "tf", "pw", "per") if k in dev.params]
                if p_args:
                    eff_val = f"pulse({' '.join(p_args)})"
            elif dev.variant == "sin" or "freq" in dev.params:
                s_args = [rp(dev.params[k]) for k in ("v0", "amp", "freq", "td", "theta") if k in dev.params]
                if s_args:
                    eff_val = f"sin({' '.join(s_args)})"
            elif "dc" in dev.params or "ac" in dev.params:
                parts = []
                if "dc" in dev.params:
                    parts.append(f"dc {rp(dev.params['dc'])}")
                if "ac" in dev.params:
                    parts.append(f"ac {rp(dev.params['ac'])}")
                eff_val = " ".join(parts)
        if eff_val:
            attrs.append(_fmt_attr("value", eff_val))
        if dev.kind in ("res", "cap", "ind"):
            extra_fmt = [f"{ek}=@{ek}" for ek in ("ic", "tc1", "tc2") if ek in dev.params]
            if extra_fmt:
                attrs.append(f'format="@name @pinlist @value {" ".join(extra_fmt)} m=@m"')
        for k in ("w", "l", "mf", "m"):
            if k in dev.params and (k != "m" or rp(dev.params[k]) != "1"):
                attrs.append(_fmt_attr(k, rp(dev.params[k])))
    _append_extra_spice_params(attrs, dev, rp)
    return _apply_xschem_ext(XschemSymbolSpec(sym, offsets, attrs), dev, ext_override)


def infer_kind_and_pins_from_sym(sym: str, attrs: Mapping[str, str]) -> tuple[str, dict[str, tuple[float, float]]] | None:
    """Resolve device kind and pin offsets for generic, PDK, and local K/S/B Xschem symbols."""
    inv_generic = {v: k for k, v in _GENERIC_SYM_MAP.items()}
    if sym in inv_generic:
        return inv_generic[sym], dict(_GENERIC_PIN_OFFSETS[sym])
    bare_generic = f"devices/{sym}" if "/" not in sym else ""
    if bare_generic in inv_generic:
        return inv_generic[bare_generic], dict(_GENERIC_PIN_OFFSETS[bare_generic])
    if sym == "cktir_bsrc.sym":
        return "bsrc", dict(_BSRC_OFFSETS)
    if sym == "cktir_vswitch.sym":
        return "vswitch", dict(_VSWITCH_OFFSETS)
    if sym == "cktir_mutual.sym":
        return "mutual", dict(_MUTUAL_OFFSETS)
    profile = resolve_profile_for_sym(sym)
    if profile is not None:
        return profile.infer_kind_and_pins(sym, attrs)
    if "/" in sym and sym.endswith(".sym"):
        low = (attrs.get("model", "") or sym).lower()
        for pat, kind in (("pfet", "pmos"), ("pmos", "pmos"), ("nfet", "nmos"), ("nmos", "nmos"),
                          ("npn", "npn"), ("pnp", "pnp"), ("diode", "diode"), ("vsource", "vsrc"),
                          ("isource", "isrc"), ("cap", "cap"), ("ind", "ind"), ("res", "res")):
            if pat in low:
                return kind, dict(_GENERIC_PIN_OFFSETS[_GENERIC_SYM_MAP[kind]])
    return None


resolve_xschem_symbol = resolve_xschem_device_symbol
