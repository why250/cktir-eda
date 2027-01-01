"""IHP SG13G2 open-PDK profile implementation."""
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace

from cktir.model import Device

from .pdk_profile import (
    _SG13G2_CORNER_SUPPLIES,
    _SG13G2_RFCMIM_OFFSETS,
    BasePdkProfile,
    PdkSimConfig,
    SymbolGeometryMetrics,
    _bbox_from_pins,
)

__all__ = [
    "IhpSg13g2Profile",
    "format_ihp_tcleval_geom",
    "ihp_body_net",
    "tap_wl_from_area_perimeter",
]


_SG13G2_DIODE_OFFSETS: dict[str, tuple[float, float]] = {"A": (0.0, 30.0), "K": (0.0, -30.0)}
_SG13G2_SVARICAP_3PIN_OFFSETS: dict[str, tuple[float, float]] = {"P": (-40.0, 0.0), "N": (40.0, 0.0), "CTRL": (0.0, -30.0)}
_SG13G2_POLY_RES: frozenset[str] = frozenset({"rppd", "rhigh", "rsil"})
_SG13G2_TAP_RES: frozenset[str] = frozenset({"ntap1", "ptap1"})
_IHP_POLY_BODY_RE = re.compile(
    r"^(?P<ref>\S+)\s+(?P<p>\S+)\s+(?P<n>\S+)\s+(?P<body>\S+)\s+(?P<model>rppd|rhigh|rsil)\b(?P<rest>.*)$",
    re.IGNORECASE,
)
_IHP_SI_NUM_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z\u00b5]*)\s*$")


def _ihp_parse_si_number(val: str) -> float | None:
    s = val.strip()
    if not s or (s.startswith("{") and s.endswith("}")):
        return None
    m = _IHP_SI_NUM_RE.match(s)
    if not m:
        try:
            return float(s)
        except ValueError:
            return None
    num = float(m.group(1))
    suf = m.group(2).lower()
    scale = {
        "": 1.0, "f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "um": 1e-6,
        "\u00b5": 1e-6, "\u00b5m": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6,
    }.get(suf)
    return None if scale is None else num * scale


def format_ihp_tcleval_geom(val: str) -> str:
    """Emit tap/MIM/rfcmim w/l in meters so PDK `tcleval` can evaluate `@w`/`@l`."""
    meters = _ihp_parse_si_number(val)
    if meters is None or meters <= 0.0:
        return val
    text = f"{meters:.12g}"
    if meters < 1e-3 and "e" not in text.lower():
        text = f"{meters:.8e}"
    return text


def tap_wl_from_area_perimeter(area: str, perim: str) -> tuple[str, str] | None:
    """Recover IHP tap `w`/`l` from imported `A`/`P` (`A=w*l`, `P=2*(w+l)`)."""
    a = _ihp_parse_si_number(area)
    p = _ihp_parse_si_number(perim)
    if a is None or p is None or a <= 0.0 or p <= 0.0:
        return None
    half_sum = p / 4.0
    disc = half_sum * half_sum - a
    if disc < 0.0:
        return None
    root = disc ** 0.5
    w_m, l_m = half_sum + root, half_sum - root
    if l_m <= 0.0:
        return None

    def _fmt_m(meters: float) -> str:
        txt = f"{meters * 1e6:.9f}".rstrip("0").rstrip(".")
        return f"{txt}u"

    return _fmt_m(w_m), _fmt_m(l_m)


def ihp_body_net(dev: Device) -> str:
    """Resolve the IHP `@body` / `$SUB` net from device pins or parameters."""
    for key in ("SUB", "B"):
        if key in dev.pins and str(dev.pins[key]).strip():
            return str(dev.pins[key]).strip()
    for key in ("body", "$SUB", "$sub"):
        if key in dev.params and str(dev.params[key]).strip():
            return str(dev.params[key]).strip()
    return ""



def _strip_expr_eng(line: str) -> str:
    """Remove unexpanded IHP `expr_eng( ... )` value expressions from native Xschem LVS lines."""
    while True:
        idx = line.find("expr_eng(")
        if idx < 0:
            return line
        depth = 0
        end = idx + len("expr_eng(") - 1
        for pos in range(end, len(line)):
            ch = line[pos]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = pos + 1
                    break
        else:
            return line
        before = line[:idx].rstrip()
        after = line[end:].lstrip()
        line = f"{before} {after}".strip() if after else before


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
        bench_lib_template=".lib {pdk_root}/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib {corner}",
        bench_lib_strip_markers=("cornermoslv.lib",),
        corner_supplies=_SG13G2_CORNER_SUPPLIES,
        osdi_models=("psp103", "r3_cmc", "mosvar"),
        xschem_extra_lib_relpaths=(
            "ihp-sg13g2/libs.ref/sg13g2_stdcell/sym/xschem",
            "ihp-sg13g2/libs.ref/sg13g2_stdcell/sch/xschem",
        ),
    )

    _BARE_MODEL_SYMS: dict[str, str] = {
        "rppd": "rppd",
        "rhigh": "rhigh",
        "rsil": "rsil",
        "cap_cmim": "cap_cmim",
        "cmim": "cap_cmim",
        "rfcmim": "cap_rfcmim",
        "cap_rfcmim": "cap_rfcmim",
        "ntap1": "ntap1",
        "ptap1": "ptap1",
        "dantenna": "dantenna",
        "dpantenna": "dpantenna",
        "sg13_hv_svaricap": "sg13_svaricap",
        "sg13_lv_svaricap": "sg13_svaricap",
        "sg13_svaricap": "sg13_svaricap",
    }
    _MODEL_ALIASES: dict[str, str] = {
        "rfcmim": "cap_rfcmim",
        "cmim": "cap_cmim",
        "cap_rfcmim": "cap_rfcmim",
        "cap_cmim": "cap_cmim",
    }

    @staticmethod
    def _unbracket_model(model: str) -> str:
        s = model.strip()
        if s.startswith("$[") and s.endswith("]"):
            return s[2:-1].strip()
        return s

    def matches_model(self, model: str) -> bool:
        clean = self._unbracket_model(model)
        low = clean.lower()
        return low in self._BARE_MODEL_SYMS or super().matches_model(clean)

    def effective_model(self, dev: Device) -> str:
        md = self._unbracket_model(str(dev.params.get("md", "")))
        if md:
            return md
        if dev.kind == "res" and ("$SUB" in dev.params or "$sub" in dev.params) and "w" in dev.params and "l" in dev.params:
            return "rppd"
        return ""

    def resolve_sym_path(self, model: str) -> str | None:
        low = model.lower()
        if low in self._BARE_MODEL_SYMS:
            return f"sg13g2_pr/{self._BARE_MODEL_SYMS[low]}.sym"
        if low.startswith(("sg13g2_", "sg13_")):
            return f"sg13g2_pr/{model}.sym"
        return None

    def normalize_export_model(self, model: str) -> str:
        low = model.lower()
        if "svaricap" in low:
            return model if low.startswith("sg13_") else "sg13_hv_svaricap"
        return self._MODEL_ALIASES.get(low, model)

    def get_symbol_metrics(
        self, sym_path: str, *, dev_kind: str = "", pin_names: Collection[str] = ()
    ) -> SymbolGeometryMetrics:
        sym_low = sym_path.lower()
        if "svaricap" in sym_low:
            offs = dict(_SG13G2_SVARICAP_3PIN_OFFSETS)
            return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))
        if "rfcmim" in sym_low:
            offs = dict(_SG13G2_RFCMIM_OFFSETS)
            return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))
        if "dantenna" in sym_low or "dpantenna" in sym_low:
            offs = dict(_SG13G2_DIODE_OFFSETS)
            return SymbolGeometryMetrics(pin_offsets=offs, body_bbox=_bbox_from_pins(offs))
        return super().get_symbol_metrics(sym_path, dev_kind=dev_kind, pin_names=pin_names)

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
        if not any(t in sym_path.lower() for t in ("nmos", "pmos", "ntap1", "ptap1", "rppd")):
            return ()
        tw = 24.0
        for attr in attrs:
            if not attr.startswith(("name=", "format=", "body=", "$SUB=")):
                tw = max(tw, len(attr) * 6.0)
        tw = min(tw, 140.0)
        ori = orient.upper()
        if ori in {"MY", "R180"}:
            return ((x - 28.0 - tw, y - 32.0, x - 12.0, y + 32.0),)
        if ori in {"R90", "MYR90"}:
            return ((x - 32.0, y + 16.0, x + 32.0, y + 28.0 + tw),)
        if ori in {"R270", "MXR90"}:
            return ((x - 32.0, y - 28.0 - tw, x + 32.0, y - 16.0),)
        return ((x + 16.0, y - 32.0, x + 28.0 + tw, y + 32.0),)

    def infer_kind_and_pins(
        self, sym_path: str, attrs: Mapping[str, str]
    ) -> tuple[str, dict[str, tuple[float, float]]] | None:
        if not self.matches_sym_path(sym_path):
            return None
        low_sym = sym_path.lower()
        low = (attrs.get("model", "") or sym_path).lower()
        if "svaricap" in low_sym or "svaricap" in low:
            return "cap", dict(_SG13G2_SVARICAP_3PIN_OFFSETS)
        if "rfcmim" in low_sym or "rfcmim" in low:
            return "cap", dict(_SG13G2_RFCMIM_OFFSETS)
        if "dantenna" in low_sym or "dpantenna" in low_sym or "dantenna" in low or "dpantenna" in low:
            return "diode", dict(_SG13G2_DIODE_OFFSETS)
        return super().infer_kind_and_pins(sym_path, attrs)

    def format_export_attrs(
        self,
        dev: Device,
        sym_path: str,
        rp: Callable[[str], str],
        fmt_attr: Callable[[str, str], str],
    ) -> list[str]:
        md = rp(self.effective_model(dev))
        sym_model = self.normalize_export_model(md)
        attrs: list[str] = [f"name={self.normalize_export_ref(dev.ref, sym_path)}"]
        if dev.kind in ("nmos", "pmos"):
            attrs.append(fmt_attr("model", sym_model))
            attrs.append(fmt_attr("w", rp(dev.params.get("w", dev.params.get("W", "1u")))))
            attrs.append(fmt_attr("l", rp(dev.params.get("l", dev.params.get("L", "180n")))))
            attrs.append(fmt_attr("ng", rp(dev.params.get("ng", "1"))))
            attrs.append(fmt_attr("m", rp(dev.params.get("m", dev.params.get("mult", "1")))))
            return attrs
        if dev.kind in ("npn", "pnp"):
            return super().format_export_attrs(dev, sym_path, rp, fmt_attr)
        if dev.kind == "diode":
            attrs.append(fmt_attr("model", sym_model))
            for k in ("w", "l", "area", "pj", "m", "mult"):
                if k in dev.params:
                    attrs.append(fmt_attr(k, rp(dev.params[k])))
            return attrs

        sym_low = sym_path.lower()
        md_low = md.lower()
        attrs.append(fmt_attr("model", sym_model))
        if dev.value and md_low not in (_SG13G2_POLY_RES | _SG13G2_TAP_RES):
            attrs.append(fmt_attr("value", rp(dev.value)))
        w_val = rp(dev.params["w"]) if "w" in dev.params else ""
        l_val = rp(dev.params["l"]) if "l" in dev.params else ""
        if md_low in _SG13G2_TAP_RES and (not w_val or not l_val) and "A" in dev.params and "P" in dev.params:
            recovered = tap_wl_from_area_perimeter(rp(dev.params["A"]), rp(dev.params["P"]))
            if recovered is not None:
                w_val, l_val = recovered
        if md_low in _SG13G2_TAP_RES or md_low in {"cap_cmim", "cmim", "cap_rfcmim", "rfcmim"} or "cmim" in sym_low:
            if w_val:
                w_val = format_ihp_tcleval_geom(w_val)
            if l_val:
                l_val = format_ihp_tcleval_geom(l_val)
        if w_val:
            attrs.append(fmt_attr("w", w_val))
        if l_val:
            attrs.append(fmt_attr("l", l_val))
        for k in ("m", "Nx", "wfeed", "b"):
            if k in dev.params:
                attrs.append(fmt_attr(k, rp(dev.params[k])))
        body = ihp_body_net(dev)
        if body and (md_low in _SG13G2_POLY_RES or "svaricap" in sym_low):
            attrs.append(fmt_attr("body", rp(body)))
            if "$SUB" not in {a.split("=", 1)[0] for a in attrs}:
                attrs.append(fmt_attr("$SUB", rp(body)))
        return attrs

    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device:
        np = dict(dev.params)
        val = dev.value
        md_raw = str(np.get("md", "")).strip()
        if md_raw.startswith("$[") and md_raw.endswith("]"):
            np["md"] = md_raw[2:-1].strip()
        md_low = str(np.get("md", "")).lower()
        if dev.kind == "res" and not md_low and ("$SUB" in np or "$sub" in np) and "w" in np and "l" in np:
            np["md"] = "rppd"
            md_low = "rppd"
        if dev.kind == "res" and md_low in _SG13G2_POLY_RES:
            val = None
            body_net = str(dev.pins.get("SUB") or dev.pins.get("B") or np.get("body") or "").strip()
            if body_net and "$SUB" not in np and "$sub" not in np:
                np["$SUB"] = body_net
            np.pop("body", None)
        if dev.kind == "res" and md_low in _SG13G2_TAP_RES:
            val = None
            if ("A" not in np or "P" not in np) and "w" in np and "l" in np:
                w_m = _ihp_parse_si_number(np["w"])
                l_m = _ihp_parse_si_number(np["l"])
                if w_m and l_m:
                    np["A"] = f"{w_m * l_m:.6e}"
                    np["P"] = f"{2.0 * (w_m + l_m):.6e}"
            np.pop("w", None)
            np.pop("l", None)
        if dev.kind == "cap" and "svaricap" in md_low:
            np.pop("body", None)
            np.pop("$SUB", None)
            np.pop("$sub", None)
        canon = self._MODEL_ALIASES.get(md_low)
        if canon and canon != np.get("md"):
            np["md"] = canon
            md_low = canon.lower()
        if native_lvs:
            np.pop("mm_ok", None)
            if dev.kind == "res" and md_low in _SG13G2_TAP_RES:
                np.pop("R", None)
                np.pop("r", None)
        return replace(dev, value=val, params=np) if (np != dev.params or val != dev.value) else dev

    def needs_wide_bulk_tie_clearance(self, sym_path: str) -> bool:
        return sym_path.startswith("sg13g2_pr/")

    def get_text_clearance_bbox(
        self,
        body: tuple[float, float, float, float],
        attrs: Sequence[str],
        sym_path: str,
    ) -> tuple[float, float, float, float] | None:
        low = sym_path.lower()
        if not low.startswith("sg13g2_pr/") or not any(t in low for t in ("nmos", "pmos", "ntap1", "ptap1", "rppd")):
            return None
        tw = 24.0
        for attr in attrs:
            if not str(attr).startswith(("name=", "format=", "body=", "$SUB=")):
                tw = max(tw, len(str(attr)) * 6.0)
        tw = min(tw, 140.0)
        return (body[0], min(body[1], -32.0), max(body[2], 48.0 + tw), max(body[3], 32.0))

    def rewrite_native_spice_line(self, line: str) -> str:
        line = _strip_expr_eng(line).replace(" cap_rfcmim", " rfcmim")
        stripped = line.lstrip()
        if stripped.startswith(("*", ".")):
            return line
        matched = _IHP_POLY_BODY_RE.match(stripped)
        if matched and "$SUB=" not in stripped and "$sub=" not in stripped:
            rest = matched.group("rest")
            return (
                f"{matched.group('ref')} {matched.group('p')} {matched.group('n')} "
                f"{matched.group('model')}{rest} $SUB={matched.group('body')}"
            )
        return line
