"""PDK-agnostic generator for ERC-clean, clickable Xschem GUI testbench schematics.

Emits ``tb_<block>_gui.sch`` wrapping a materialized DUT ``.sym`` with real
graphical ``devices/vsource.sym``, ``devices/isource.sym``, ``devices/res.sym``,
``devices/capa.sym``, and ``devices/gnd.sym`` instances so Xschem ERC reports
zero errors/warnings and ``Netlist -> Simulate`` runs immediately in ``ngspice``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .serdes_business_tbs import BUSINESS_TB_BLOCKS, get_business_tb_spec
from .xschem_sym import parse_xschem_sym_pins

_CORNER_SUPPLIES: dict[str, tuple[float, float]] = {
    "tt": (1.8, 27.0),
    "ss": (1.62, 125.0),
    "ff": (1.95, -40.0),
    "sf": (1.8, 27.0),
    "fs": (1.8, 27.0),
}

_PDK_CONFIG: dict[str, tuple[str, str, str]] = {
    "sky130": ("sky130A", "sky130A/libs.tech/xschem", "sky130A/libs.tech/ngspice"),
    "ihp_sg13g2": ("ihp-sg13g2", "ihp-sg13g2/libs.tech/xschem", "ihp-sg13g2/libs.tech/ngspice"),
    "gf180mcu": ("gf180mcuD", "gf180mcuD/libs.tech/xschem", "gf180mcuD/libs.tech/ngspice"),
}

_BOX_LINE_RE = re.compile(
    r"^L\s+4\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+"
)


@dataclass(frozen=True)
class GuiTbSource:
    """One graphical stimulus or load device placed on the GUI testbench."""

    kind: str  # "vsource" | "isource" | "res" | "cap"
    name: str
    p_net: str
    n_net: str
    value: str
    column: str = "left"  # "left" | "right"


@dataclass(frozen=True)
class GuiTbSpec:
    """Complete declarative specification for a clickable Xschem GUI testbench."""

    tb_name: str
    dut_module: str
    title: str
    sources: tuple[GuiTbSource, ...]
    lib_directive: str
    sim_control: str
    net_overrides: dict[str, str] = field(default_factory=dict)
    pdk: str = "sky130"


@dataclass(frozen=True)
class SymGeometry:
    """Parsed symbol pin coordinates, body bounding box, and template defaults."""

    pins: dict[str, tuple[float, float]]
    bbox: tuple[float, float, float, float] | None
    template_attrs: str


def _extract_default_attrs(template: str) -> str:
    """Strip leading ``name=...`` from an Xschem ``template=\"...\"`` string."""
    t = template.strip()
    if t.startswith('template="') and t.endswith('"'):
        t = t[len('template="') : -1]
    parts = [p for p in t.split() if p and not p.startswith("name=")]
    return " ".join(parts)


def parse_xschem_sym_geometry(sym_path: Path) -> SymGeometry:
    """Read pins, outer body box, and default instance attrs from an Xschem ``.sym``."""
    pins = parse_xschem_sym_pins(sym_path)
    text = sym_path.read_text(encoding="utf-8")
    xs: list[float] = []
    ys: list[float] = []
    template = ""
    for raw in text.splitlines():
        s = raw.strip()
        if not template and s.startswith("template="):
            template = s
        m = _BOX_LINE_RE.match(s)
        if m:
            x1, y1, x2, y2 = (float(m.group(i)) for i in range(1, 5))
            # Skip short pin-tick lines; capture the actual rectangle perimeter.
            if abs(x2 - x1) >= 40.0 or abs(y2 - y1) >= 40.0:
                xs.extend((x1, x2))
                ys.extend((y1, y2))
    bbox = (min(xs), min(ys), max(xs), max(ys)) if xs and ys else None
    return SymGeometry(pins=pins, bbox=bbox, template_attrs=_extract_default_attrs(template))


def _pin_exits_horizontally(
    dx: float,
    dy: float,
    bbox: tuple[float, float, float, float] | None,
    max_abs_x: float,
    max_abs_y: float,
) -> bool:
    """Determine true outward edge even on tall narrow symbols where ``|dy| > |dx|``."""
    if bbox is not None:
        xmin, ymin, xmax, ymax = bbox
        # Pin connects outside left/right perimeter -> always exit horizontally.
        if dx < xmin - 1e-3 or dx > xmax + 1e-3:
            return True
        if dy < ymin - 1e-3 or dy > ymax + 1e-3:
            return False
    # Fallback when no perimeter rectangle exists: pins on extreme X wall exit horizontally
    # unless they sit strictly on the extreme top/bottom edge inside the box.
    if abs(dy) >= max_abs_y - 1e-3 and abs(dx) < max_abs_x - 1e-3:
        return False
    return True


def _emit_endpoint(
    lines: list[str],
    x: int,
    y: int,
    net: str,
    tag: str,
    *,
    is_top: bool,
) -> None:
    if net == "0":
        rot = 2 if is_top else 0
        lines.append(f"C {{devices/gnd.sym}} {x} {y} {rot} 0 {{name=g_{tag} lab=0}}")
    else:
        rot = 1 if is_top else 3
        lines.append(f"C {{devices/lab_pin.sym}} {x} {y} {rot} 0 {{name=l_{tag} lab={net}}}")


def _emit_source(lines: list[str], src: GuiTbSource, x: int, y: int) -> None:
    val = src.value
    needs_quotes = any(ch in val for ch in (" ", "(", ")"))
    val_tok = f'"{val}"' if needs_quotes else val
    if src.kind == "vsource":
        lines.append(f"C {{devices/vsource.sym}} {x} {y} 0 0 {{name={src.name} value={val_tok} savecurrent=false}}")
    elif src.kind == "isource":
        lines.append(f"C {{devices/isource.sym}} {x} {y} 0 0 {{name={src.name} value={val_tok}}}")
    elif src.kind == "res":
        lines.append(f"C {{devices/res.sym}} {x} {y} 0 0 {{name={src.name} value={val_tok} m=1}}")
    elif src.kind == "cap":
        lines.append(f"C {{devices/capa.sym}} {x} {y} 0 0 {{name={src.name} m=1 value={val_tok}}}")
    else:
        raise ValueError(f"Unsupported GuiTbSource kind: {src.kind!r}")
    _emit_endpoint(lines, x, y - 30, src.p_net, f"{src.name}_p", is_top=True)
    _emit_endpoint(lines, x, y + 30, src.n_net, f"{src.name}_n", is_top=False)


def _place_xdut(
    lines: list[str],
    dut_module: str,
    sym_geom: SymGeometry,
    *,
    cx: int,
    cy: int,
    net_overrides: dict[str, str],
) -> None:
    attrs = f"name=Xdut {sym_geom.template_attrs}".strip()
    lines.append(f"C {{{dut_module}.sym}} {cx} {cy} 0 0 {{{attrs}}}")
    pins = sym_geom.pins
    max_x = max((abs(dx) for dx, _ in pins.values()), default=0.0)
    max_y = max((abs(dy) for _, dy in pins.values()), default=0.0)
    for idx, (pname, (dx, dy)) in enumerate(pins.items()):
        px, py = int(round(cx + dx)), int(round(cy + dy))
        net = net_overrides.get(pname, pname)
        horiz = _pin_exits_horizontally(dx, dy, sym_geom.bbox, max_x, max_y)
        if net == "0":
            if horiz:
                tx, ty = (px - 20 if dx < 0 else px + 20), py
                rot = 3 if dx < 0 else 1
            else:
                tx, ty = px, (py - 20 if dy < 0 else py + 20)
                rot = 2 if dy < 0 else 0
            lines.append(f"N {px} {py} {tx} {ty} {{lab=0}}")
            lines.append(f"C {{devices/gnd.sym}} {tx} {ty} {rot} 0 {{name=g_d{idx} lab=0}}")
        else:
            if horiz:
                tx, ty = (px - 40 if dx < 0 else px + 40), py
                rot, flip = 0, (0 if dx < 0 else 1)
            else:
                tx, ty = px, (py - 20 if dy < 0 else py + 20)
                rot, flip = (1 if dy < 0 else 3), 0
            lines.append(f"N {px} {py} {tx} {ty} {{lab={net}}}")
            lines.append(f"C {{devices/lab_pin.sym}} {tx} {ty} {rot} {flip} {{name=ld_{idx} lab={net}}}")


def _tcl_lib_code_shown(lib_directive: str, pdk_root: str) -> str:
    """Convert a concrete ``.lib <pdk_root>/...`` line into portable ``tcleval(...)``."""
    root_norm = pdk_root.rstrip("/")
    tcl_val = lib_directive
    if root_norm and lib_directive.startswith(f".lib {root_norm}/"):
        tcl_expr = lib_directive.replace(root_norm, "$::env(PDK_ROOT)", 1)
        return (
            f'format="tcleval({tcl_expr})" '
            f'value="{tcl_expr}"'
        )
    return f'value="{tcl_val}"'


def render_xschem_gui_tb(
    spec: GuiTbSpec,
    dut_sym_path: Path,
    *,
    cx: int = 760,
    cy: int = 400,
    pdk_root: str = "/foss/pdks",
) -> str:
    """Render an ERC-clean, clickable Xschem GUI testbench ``.sch`` string."""
    if not dut_sym_path.is_file():
        raise FileNotFoundError(f"DUT symbol not found: {dut_sym_path}")
    sym_geom = parse_xschem_sym_geometry(dut_sym_path)
    lines = [
        "v {xschem version=3.4.5 file_version=1.2}",
        "G {}",
        "K {}",
        "V {}",
        "S {}",
        "E {}",
        f"T {{{spec.title}}} 100 40 0 0 0.30 0.30 {{}}",
    ]
    _place_xdut(lines, spec.dut_module, sym_geom, cx=cx, cy=cy, net_overrides=spec.net_overrides)

    left_short: list[GuiTbSource] = []
    left_long: list[GuiTbSource] = []
    right_srcs: list[GuiTbSource] = []
    for src in spec.sources:
        if src.column == "right":
            right_srcs.append(src)
        elif len(src.value) > 22:
            left_long.append(src)
        else:
            left_short.append(src)

    # Lay out short sources in clean 4-row vertical columns on the left.
    rows_per_col = 4
    for i, src in enumerate(left_short):
        col = i // rows_per_col
        row = i % rows_per_col
        _emit_source(lines, src, 120 + col * 140, 180 + row * 140)

    # Place long PWL/PULSE sources underneath on their own wide horizontal row
    # so long text strings never collide with neighboring columns or Xdut.
    long_y = 760
    for i, src in enumerate(left_long):
        _emit_source(lines, src, 120, long_y + i * 140)

    # Place load sources/devices in clean 4-row columns on the right.
    for i, src in enumerate(right_srcs):
        col = i // rows_per_col
        row = i % rows_per_col
        _emit_source(lines, src, cx + 320 + col * 140, 200 + row * 140)

    lib_y = max(900, long_y + len(left_long) * 140 + 40)
    lib_attrs = _tcl_lib_code_shown(spec.lib_directive, pdk_root)
    lines.append(f"C {{devices/code_shown.sym}} 120 {lib_y} 0 0 {{name=CKTIR_LIBS only_toplevel=true {lib_attrs}}}")
    lines.append(f'C {{devices/code_shown.sym}} {cx + 500} 140 0 0 {{name=SIM_CMD only_toplevel=true value="{spec.sim_control}"}}')
    return "\n".join(lines) + "\n"


def render_gui_tb_xschemrc(pdk: str = "sky130") -> str:
    """Render a portable ``xschemrc`` configured for GUI ``Netlist -> Simulate``."""
    pdk_key = pdk.strip().lower()
    if pdk_key not in _PDK_CONFIG:
        raise ValueError(f"Unsupported PDK '{pdk}'. Expected one of {sorted(_PDK_CONFIG)}.")
    pdk_env, xschem_rel, ngspice_rel = _PDK_CONFIG[pdk_key]
    return "\n".join([
        "# Generated by cktir-eda xschem_gui_tb",
        "set XSCHEM_START_WINDOW {}",
        "set netlist_dir [file dirname [file normalize [info script]]]",
        f"set env(PDK) {pdk_env}",
        "if {![info exists env(PDK_ROOT)]} {",
        "  set env(PDK_ROOT) /foss/pdks",
        "}",
        f"set env(SPICE_USERINIT_DIR) $env(PDK_ROOT)/{ngspice_rel}",
        "set _ck_prev_lib_path [expr {[info exists XSCHEM_LIBRARY_PATH] ? $XSCHEM_LIBRARY_PATH : {}}]",
        "set XSCHEM_LIBRARY_PATH {}",
        "append XSCHEM_LIBRARY_PATH :[file dirname [file normalize [info script]]]",
        "append XSCHEM_LIBRARY_PATH :.",
        f"append XSCHEM_LIBRARY_PATH :$env(PDK_ROOT)/{xschem_rel}",
        "if {[info exists XSCHEM_SHAREDIR]} {",
        "  append XSCHEM_LIBRARY_PATH :${XSCHEM_SHAREDIR}/xschem_library/devices",
        "  append XSCHEM_LIBRARY_PATH :${XSCHEM_SHAREDIR}/xschem_library",
        "}",
        "",
    ])


def export_gui_tb(
    spec: GuiTbSpec,
    proj_dir: Path,
    *,
    pdk_root: str = "/foss/pdks",
    write_xschemrc: bool = False,
    out_name: str | None = None,
) -> Path:
    """Write ``tb_<name>_gui.sch`` into *proj_dir* alongside the DUT ``.sym``."""
    dut_sym = proj_dir / f"{spec.dut_module}.sym"
    sch_text = render_xschem_gui_tb(spec, dut_sym, pdk_root=pdk_root)
    tb_path = proj_dir / (out_name or f"tb_{spec.tb_name}_gui.sch")
    tb_path.write_text(sch_text, encoding="utf-8")
    if write_xschemrc:
        (proj_dir / "xschemrc").write_text(render_gui_tb_xschemrc(spec.pdk), encoding="utf-8")
    return tb_path


def build_serdes_gui_tb_spec(
    block: str,
    *,
    pdk_root: str = "/foss/pdks",
    corner: str = "tt",
) -> GuiTbSpec:
    """Build the canonical ERC-clean GUI testbench spec for any ``serdes_sky130`` block."""
    spec = get_business_tb_spec(block)
    if corner not in _CORNER_SUPPLIES:
        raise ValueError(f"Unsupported corner '{corner}'. Expected one of {sorted(_CORNER_SUPPLIES)}.")
    vdd, temp_c = _CORNER_SUPPLIES[corner]
    vdd_s = f"{vdd:g}"
    temp_opt = f".temp {temp_c:g}\n"
    lib_line = f".lib {pdk_root.rstrip('/')}/sky130A/libs.tech/ngspice/sky130.lib.spice {corner}"

    if spec.block == "tcoil_5g":
        return GuiTbSpec(
            tb_name=spec.block,
            dut_module=spec.top_module,
            title=f"V0 tcoil_5g ({corner}, 50-Ohm S11/S21 0.1-10 GHz) | Netlist -> Simulate | Press 'e' on Xdut",
            net_overrides={"sub": "0"},
            sources=(
                GuiTbSource("vsource", "Vsrc", "src", "0", "DC 0 AC 2"),
                GuiTbSource("res", "Rs", "src", "pad", "50"),
                GuiTbSource("cap", "Cpad", "pad", "0", "320f"),
                GuiTbSource("cap", "Ccore", "core", "0", "70f", column="right"),
                GuiTbSource("res", "Rload", "core", "0", "50", column="right"),
            ),
            lib_directive=lib_line,
            sim_control=(
                f"{temp_opt}.control\n"
                "ac dec 25 100meg 10g\n"
                "let s21_db = db(v(core))\n"
                "let s11_db = db(v(pad)-1)\n"
                "meas ac s21_2p5g FIND s21_db AT=2.5g\n"
                "meas ac s11_2p5g FIND s11_db AT=2.5g\n"
                "plot s21_db s11_db title 'tcoil_5g S21 & S11 (dB)'\n"
                ".endc"
            ),
        )

    if spec.block == "ctle_5g":
        return GuiTbSpec(
            tb_name=spec.block,
            dut_module=spec.top_module,
            title=f"V0 ctle_5g ({corner}, eq=11 Vcm=1.05V 20fF load) | Netlist -> Simulate | Press 'e' on Xdut",
            net_overrides={"vss": "0"},
            sources=(
                GuiTbSource("vsource", "Vdd", "vdd", "0", vdd_s),
                GuiTbSource("vsource", "Vbias", "vbias", "0", "0.62"),
                GuiTbSource("vsource", "Veq0", "eq0", "0", vdd_s),
                GuiTbSource("vsource", "Veq1", "eq1", "0", vdd_s),
                GuiTbSource("vsource", "Vinp", "inp", "0", "DC 1.05 AC 0.5"),
                GuiTbSource("vsource", "Vinn", "inn", "0", "DC 1.05 AC -0.5"),
                GuiTbSource("cap", "Clp", "outp", "0", "20f", column="right"),
                GuiTbSource("cap", "Cln", "outn", "0", "20f", column="right"),
            ),
            lib_directive=lib_line,
            sim_control=(
                f"{temp_opt}.control\n"
                "op\n"
                "let idd = -i(Vdd)\n"
                "let vcm_out = 0.5*(v(outp)+v(outn))\n"
                "print idd vcm_out\n"
                "ac dec 25 10meg 10g\n"
                "let gain_db = db(v(outp)-v(outn))\n"
                "meas ac gain_lf FIND gain_db AT=10meg\n"
                "meas ac gain_2p5g FIND gain_db AT=2.5g\n"
                "meas ac gain_max MAX gain_db\n"
                "plot gain_db title 'ctle_5g Differential AC Gain (dB)'\n"
                ".endc"
            ),
        )

    if spec.block == "lf_5g":
        return GuiTbSpec(
            tb_name=spec.block,
            dut_module=spec.top_module,
            title=f"V0 lf_5g ({corner}, impedance Z(f) 10k-1G) | Netlist -> Simulate | Press 'e' on Xdut",
            net_overrides={"vss": "0"},
            sources=(
                GuiTbSource("vsource", "Vdd", "vdd", "0", vdd_s),
                GuiTbSource("vsource", "Vrz0", "rz_sel0", "0", "0"),
                GuiTbSource("vsource", "Vrz1", "rz_sel1", "0", vdd_s),
                GuiTbSource("vsource", "Vdc_ref", "vdc_ref", "0", "0.9"),
                GuiTbSource("res", "Rdc", "vctrl_cp", "vdc_ref", "1g"),
                GuiTbSource("isource", "Iin", "0", "vctrl_cp", "DC 0 AC 1m"),
                GuiTbSource("cap", "Cvar", "vctrl", "0", "210f", column="right"),
            ),
            lib_directive=lib_line,
            sim_control=(
                f"{temp_opt}.control\n"
                "ac dec 20 10k 1g\n"
                "let z_db = db(v(vctrl_cp)/1m)\n"
                "let spur_db = db(v(vctrl)/v(vctrl_cp))\n"
                "meas ac z_1meg FIND z_db AT=1meg\n"
                "meas ac spur_100m FIND spur_db AT=100meg\n"
                "plot z_db title 'lf_5g Impedance |Z(f)| (dB-Ohm)'\n"
                "plot spur_db title 'lf_5g Spur Attenuation (dB)'\n"
                ".endc"
            ),
        )

    if spec.block == "cp_v5":
        return GuiTbSpec(
            tb_name=spec.block,
            dut_module=spec.top_module,
            title=f"V0 cp_v5 ({corner}, steering CP Iup/Idn/leakage) | Netlist -> Simulate | Press 'e' on Xdut",
            net_overrides={"vss": "0"},
            sources=(
                GuiTbSource("vsource", "Vdd", "vdd", "0", vdd_s),
                GuiTbSource("isource", "Iref", "vdd", "ibias", "50u"),
                GuiTbSource("vsource", "Vs0", "icp_sel0", "0", vdd_s),
                GuiTbSource("vsource", "Vs1", "icp_sel1", "0", vdd_s),
                GuiTbSource("vsource", "Vcp_en", "cp_en", "0", vdd_s),
                GuiTbSource("vsource", "Vup", "up", "0", vdd_s),
                GuiTbSource("vsource", "Vup_b", "up_b", "0", "0"),
                GuiTbSource("vsource", "Vdn", "dn", "0", "0"),
                GuiTbSource("vsource", "Vdn_b", "dn_b", "0", vdd_s),
                GuiTbSource("vsource", "Vctrl", "vctrl", "0", "0.9", column="right"),
            ),
            lib_directive=lib_line,
            sim_control=(
                f"{temp_opt}.options reltol=1e-4 abstol=1p vntol=1u\n"
                ".control\n"
                "op\n"
                "let i_up = -i(Vctrl)\n"
                "let idd_up = -i(Vdd)\n"
                "print i_up idd_up\n"
                "alter Vup dc = 0\n"
                f"alter Vup_b dc = {vdd_s}\n"
                f"alter Vdn dc = {vdd_s}\n"
                "alter Vdn_b dc = 0\n"
                "op\n"
                "let i_dn = i(Vctrl)\n"
                "let idd_dn = -i(Vdd)\n"
                "print i_dn idd_dn\n"
                "alter Vcp_en dc = 0\n"
                "op\n"
                "let i_leak = abs(i(Vctrl))\n"
                "print i_leak\n"
                ".endc"
            ),
        )

    if spec.block == "pfd_5g":
        return GuiTbSpec(
            tb_name=spec.block,
            dut_module=spec.top_module,
            title=f"V0 pfd_5g ({corner}, 250 MHz +80ps ref lead) | Netlist -> Simulate | Press 'e' on Xdut",
            net_overrides={"vss": "0"},
            sources=(
                GuiTbSource("vsource", "Vdd", "vdd", "0", vdd_s),
                GuiTbSource("vsource", "Vd0", "dly_sel0", "0", "0"),
                GuiTbSource("vsource", "Vd1", "dly_sel1", "0", "0"),
                GuiTbSource("vsource", "Vrst", "rst_b", "0", f"PWL(0 0 0.8n 0 0.85n {vdd_s} 12n {vdd_s})"),
                GuiTbSource("vsource", "Vref", "ref", "0", f"PULSE(0 {vdd_s} 2.0n 25p 25p 1.975n 4n)"),
                GuiTbSource("vsource", "Vfb", "fb", "0", f"PULSE(0 {vdd_s} 2.08n 25p 25p 1.975n 4n)"),
                GuiTbSource("cap", "Cup", "up", "0", "10f", column="right"),
                GuiTbSource("cap", "Cupb", "up_b", "0", "10f", column="right"),
                GuiTbSource("cap", "Cdn", "dn", "0", "10f", column="right"),
                GuiTbSource("cap", "Cdnb", "dn_b", "0", "10f", column="right"),
            ),
            lib_directive=lib_line,
            sim_control=(
                f"{temp_opt}.options reltol=1e-4 abstol=1p vntol=1u\n"
                ".control\n"
                "tran 10p 11n\n"
                "plot v(ref) v(fb)+2 v(up)+4 v(dn)+6 title 'pfd_5g UP/DN Pulses (250 MHz, +80ps)'\n"
                ".endc"
            ),
        )

    if spec.block == "slicer_5g":
        return GuiTbSpec(
            tb_name=spec.block,
            dut_module=spec.top_module,
            title=f"V0 slicer_5g ({corner}, 1.25 GHz StrongARM +50/-50/+10/-10 mV) | Netlist -> Simulate | Press 'e' on Xdut",
            net_overrides={"vss": "0"},
            sources=(
                GuiTbSource("vsource", "Vdd", "vdd", "0", vdd_s),
                GuiTbSource("vsource", "Vcm", "cm", "0", "1.45"),
                GuiTbSource("vsource", "Vt5", "t5", "0", vdd_s),
                GuiTbSource("vsource", "Vt4", "t4", "0", "0"),
                GuiTbSource("vsource", "Vt3", "t3", "0", "0"),
                GuiTbSource("vsource", "Vt2", "t2", "0", "0"),
                GuiTbSource("vsource", "Vt1", "t1", "0", "0"),
                GuiTbSource("vsource", "Vt0", "t0", "0", "0"),
                GuiTbSource("res", "Rsp", "dsrc_p", "inp", "600"),
                GuiTbSource("res", "Rsn", "dsrc_n", "inn", "600"),
                GuiTbSource("cap", "Ccp", "inp", "0", "20f"),
                GuiTbSource("cap", "Ccn", "inn", "0", "20f"),
                GuiTbSource("vsource", "Vclk", "clk", "0", f"PULSE(0 {vdd_s} 0.78n 20p 20p 0.38n 0.8n)"),
                GuiTbSource(
                    "vsource", "Vdp", "dsrc_p", "cm",
                    "PWL(0 0.025 1.3n 0.025 1.34n -0.025 2.1n -0.025 2.14n 0.005 2.9n 0.005 2.94n -0.005 3.6n -0.005)",
                ),
                GuiTbSource(
                    "vsource", "Vdn", "dsrc_n", "cm",
                    "PWL(0 -0.025 1.3n -0.025 1.34n 0.025 2.1n 0.025 2.14n -0.005 2.9n -0.005 2.94n 0.005 3.6n 0.005)",
                ),
                GuiTbSource("cap", "Clp", "qp", "0", "10f", column="right"),
                GuiTbSource("cap", "Cln", "qn", "0", "10f", column="right"),
            ),
            lib_directive=lib_line,
            sim_control=(
                f"{temp_opt}.options reltol=1e-4 abstol=1p vntol=1u\n"
                ".control\n"
                "tran 5p 3.6n\n"
                "plot v(inp)-v(inn) title 'slicer_5g Differential Input (V)'\n"
                "plot v(clk) v(qp)+2 v(qn)+4 title 'slicer_5g CLK & Outputs (QP/QN)'\n"
                ".endc"
            ),
        )

    # lc_vco_5g
    return GuiTbSpec(
        tb_name=spec.block,
        dut_module=spec.top_module,
        title=f"V0 lc_vco_5g ({corner}, 5 GHz LC-VCO + /2 I/Q) | Netlist -> Simulate | Press 'e' on Xdut",
        net_overrides={"vss": "0"},
        sources=(
            GuiTbSource("vsource", "Vdd", "vdd", "0", vdd_s),
            GuiTbSource("vsource", "Vctrl", "vctrl", "0", "0.85"),
            GuiTbSource("vsource", "Vb0", "b0", "0", "0"),
            GuiTbSource("vsource", "Vb1", "b1", "0", vdd_s),
            GuiTbSource("vsource", "Vb2", "b2", "0", vdd_s),
            GuiTbSource("vsource", "Vb3", "b3", "0", "0"),
            GuiTbSource("isource", "Ikick", "vp", "vn", "PWL(0 0 0.2n 0 0.21n 120u 0.26n 120u 0.27n 0)"),
            GuiTbSource("isource", "Ikick_d", "ip", "in", "PWL(0 0 3.0n 0 3.01n 80u 3.06n 80u 3.07n 0)"),
            GuiTbSource("cap", "Cip", "ip", "0", "30f", column="right"),
            GuiTbSource("cap", "Cin", "in", "0", "30f", column="right"),
            GuiTbSource("cap", "Cqp", "qp", "0", "30f", column="right"),
            GuiTbSource("cap", "Cqn", "qn", "0", "30f", column="right"),
        ),
        lib_directive=lib_line,
        sim_control=(
            f"{temp_opt}.options reltol=3e-4 abstol=10p vntol=10u gmin=1e-11 method=gear maxord=2 itl4=40\n"
            ".control\n"
            "set num_threads=1\n"
            "tran 5p 10n 5n 2p\n"
            "plot v(vp)-v(vn) title 'lc_vco_5g Differential Tank Output (V)'\n"
            "plot v(ip) v(qp)+2 title 'lc_vco_5g /2 Divider I & Q (90 deg)'\n"
            ".endc"
        ),
    )


def export_serdes_gui_tb(
    block: str,
    proj_dir: Path,
    *,
    pdk_root: str = "/foss/pdks",
    corner: str = "tt",
    write_xschemrc: bool = False,
) -> Path:
    """Export the canonical GUI testbench schematic for a ``serdes_sky130`` block."""
    if block.strip().lower() not in BUSINESS_TB_BLOCKS:
        raise ValueError(f"Unsupported serdes GUI TB block '{block}'. Expected one of {BUSINESS_TB_BLOCKS}.")
    spec = build_serdes_gui_tb_spec(block, pdk_root=pdk_root, corner=corner)
    return export_gui_tb(spec, proj_dir, pdk_root=pdk_root, write_xschemrc=write_xschemrc)


__all__ = [
    "GuiTbSource",
    "GuiTbSpec",
    "SymGeometry",
    "build_serdes_gui_tb_spec",
    "export_gui_tb",
    "export_serdes_gui_tb",
    "parse_xschem_sym_geometry",
    "render_gui_tb_xschemrc",
    "render_xschem_gui_tb",
]
