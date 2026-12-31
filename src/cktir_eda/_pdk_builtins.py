"""Built-in open-PDK profile implementations (SKY130, IHP SG13G2, GF180MCU)."""
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace

from cktir.model import Device

from .pdk_profile import (
    _DEFAULT_CORNER_SUPPLIES,
    _SG13G2_CORNER_SUPPLIES,
    _SG13G2_RFCMIM_OFFSETS,
    _SG13G2_SVARICAP_OFFSETS,
    BasePdkProfile,
    PdkSimConfig,
    SymbolGeometryMetrics,
    _bbox_from_pins,
)

__all__ = [
    "GF180MCU_PROFILE",
    "Gf180mcuProfile",
    "IHP_SG13G2_PROFILE",
    "IhpSg13g2Profile",
    "SKY130_PROFILE",
    "Sky130Profile",
    "align_sky130_xschem_mos_defaults",
    "format_sky130_micron_value",
    "sky130_micron_to_si",
]

_SI_NUM_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z\u00b5]*)$")
_SKY130_UM_SCALE: dict[str, float] = {
    "m": 1e3, "u": 1.0, "um": 1.0, "\u00b5": 1.0, "\u00b5m": 1.0,
    "n": 1e-3, "nm": 1e-3, "p": 1e-6, "pm": 1e-6, "f": 1e-9, "fm": 1e-9,
}
_SPICEPREFIX_X_KINDS = frozenset({"M", "R", "C", "L", "D", "Q"})

_SKY130_SUBCKT_DEV_RE = re.compile(
    r"^(\s*)([MmRrCc][^\s]*\s+.*\bsky130_fd_pr__(?:(?:esd_|special_)?[np]fet|res|cap)[^\s]*.*)$",
    re.IGNORECASE,
)
_SKY130_MOS_MODEL_RE = re.compile(
    r"\bsky130_fd_pr__(?:(?:esd_|special_)?[np]fet)[^\s]*",
    re.IGNORECASE,
)
_PARAM_TOKEN_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\{[^}]*\}|'[^']*'|\"[^\"]*\"|[^\s]+)"
)


def _strip_outer_braces(expr: str) -> str:
    s = expr.strip()
    if len(s) >= 2 and s[0] == "{" and s[-1] == "}":
        return s[1:-1].strip()
    return s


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


def align_sky130_xschem_mos_defaults(spice_text: str) -> str:
    """Append missing Xschem sky130_fd_pr MOS default parasitics to a bench copy only."""
    lines = spice_text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        st = raw.strip()
        if not st or st.startswith(("*", ".", "+", "$")) or st[0].lower() != "x":
            out.append(raw)
            i += 1
            continue
        j = i + 1
        card_lines = [raw]
        while j < len(lines) and lines[j].lstrip().startswith("+"):
            card_lines.append(lines[j])
            j += 1
        joined = " ".join(
            [card_lines[0].strip(), *(cl.lstrip()[1:].strip() for cl in card_lines[1:])]
        )
        if not _SKY130_MOS_MODEL_RE.search(joined):
            out.extend(card_lines)
            i = j
            continue
        params = {m.group(1).lower(): m.group(2).strip() for m in _PARAM_TOKEN_RE.finditer(joined)}
        w_raw = params.get("w")
        if not w_raw:
            out.extend(card_lines)
            i = j
            continue
        w_expr = _strip_outer_braces(w_raw)
        nf_expr = _strip_outer_braces(params.get("nf", "1"))
        additions: list[str] = []
        if "ad" not in params:
            additions.append(f"ad={{floor((({nf_expr})+1)/2)*(({w_expr})/({nf_expr}))*0.29}}")
        if "as" not in params:
            additions.append(f"as={{floor((({nf_expr})+2)/2)*(({w_expr})/({nf_expr}))*0.29}}")
        if "pd" not in params:
            additions.append(f"pd={{2*floor((({nf_expr})+1)/2)*(({w_expr})/({nf_expr})+0.29)}}")
        if "ps" not in params:
            additions.append(f"ps={{2*floor((({nf_expr})+2)/2)*(({w_expr})/({nf_expr})+0.29)}}")
        if "nrd" not in params:
            additions.append(f"nrd={{0.29/({w_expr})}}")
        if "nrs" not in params:
            additions.append(f"nrs={{0.29/({w_expr})}}")
        for key in ("sa", "sb", "sd"):
            if key not in params:
                additions.append(f"{key}=0")
        if "mult" not in params and "m" not in params:
            additions.append("mult=1")
        out.extend(card_lines)
        if additions:
            out.append("+ " + " ".join(additions))
        i = j
    return "\n".join(out)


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
        bench_lib_template=".lib {pdk_root}/sky130A/libs.tech/ngspice/sky130.lib.spice {corner}",
        bench_lib_strip_markers=("sky130.lib.spice",),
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
            return f"sky130_fd_pr/{model[len('sky130_fd_pr__'):]}.sym"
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
        if not any(t in sym_path.lower() for t in ("nfet", "pfet")):
            return ()
        model_len = max(len(ref), 10)
        for attr in attrs:
            if attr.startswith("model="):
                model_len = max(model_len, len(attr) - len("model="))
        tw = model_len * 6.5 + 8.0
        if orient.upper() in {"MY", "R180"}:
            return ((x - 24.0 - tw, y - 26.0, x - 24.0, y + 24.0),)
        return ((x + 24.0, y - 26.0, x + 24.0 + tw, y + 24.0),)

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
            attrs.append('format="@spiceprefix@name @pinlist sky130_fd_pr__@model W=@W L=@L MF=@MF"')
        if is_sky_var:
            if "VM" not in {a.split("=", 1)[0] for a in attrs} and "m" in dev.params:
                attrs.append(fmt_attr("VM", rp(dev.params["m"])))
            attrs.append('format="@spiceprefix@name @pinlist sky130_fd_pr__@model W=@W L=@L VM=@VM"')
        return attrs

    def normalize_import_param(self, sym_path: str, key: str, value: str) -> str:
        if self.matches_sym_path(sym_path) and key.lower() in ("w", "l"):
            return sky130_micron_to_si(value)
        return value

    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device:
        np = dict(dev.params)
        if np.get("md", "").lower().startswith("sky130_fd_pr__"):
            for gk in ("w", "l"):
                if gk in np:
                    np[gk] = sky130_micron_to_si(np[gk])
        if dev.kind == "res" and np.get("md", "").startswith("sky130_fd_pr__res_high_po_"):
            np.pop("w", None)
        return replace(dev, params=np) if np != dev.params else dev

    def normalize_bench_spice(self, spice_text: str, *, align_defaults: bool = False) -> str:
        out: list[str] = []
        for raw in spice_text.splitlines():
            st = raw.strip()
            if not st.startswith(("*", ".", "+", "$")) and _SKY130_SUBCKT_DEV_RE.match(raw):
                out.append(_SKY130_SUBCKT_DEV_RE.sub(r"\1X\2", raw))
            else:
                out.append(raw)
        body = "\n".join(out)
        return align_sky130_xschem_mos_defaults(body) if align_defaults else body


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
    )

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
        return self._MODEL_ALIASES.get(model.lower(), model)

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
        bench_lib_template=".include {pdk_root}/gf180mcuD/libs.tech/ngspice/design.ngspice",
        bench_lib_strip_markers=("design.ngspice",),
        corner_supplies=_DEFAULT_CORNER_SUPPLIES,
    )

    def resolve_sym_path(self, model: str) -> str | None:
        low = model.lower()
        if low.startswith("gf180mcu_fd_pr__"):
            return f"gf180mcu_fd_pr/{model[len('gf180mcu_fd_pr__'):]}.sym"
        if low.startswith("gf180mcu_"):
            return f"gf180mcu_fd_pr/{model}.sym"
        return None


SKY130_PROFILE = Sky130Profile()
IHP_SG13G2_PROFILE = IhpSg13g2Profile()
GF180MCU_PROFILE = Gf180mcuProfile()
