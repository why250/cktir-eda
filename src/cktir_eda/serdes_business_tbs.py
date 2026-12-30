"""Real business-spec paired testbench builders & parsers for why250/serdes_sky130 (Gate G5 Tier B).

All 7 SerDes blocks are evaluated with circuit-realistic stimuli matching the upstream
``serdes_sky130`` verification physics (zero ``serdes_flow`` dependency, strict name-based port
binding, and explicit opt-in ``align_sky130_mos_defaults=False`` by default per
``docs/ACCEPTANCE_STANDARD.md`` Rule 3 so raw symbol-vs-source deltas are never silently masked).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .ngspice_parity import (
    extract_subckt_ports,
    normalize_spice_for_bench,
)
from .serdes_business_metrics import (
    compare_business_metrics,
    parse_business_metrics,
)

__all__ = [
    "BUSINESS_TB_BLOCKS",
    "BusinessTbSpec",
    "PairedBusinessTb",
    "build_business_tb",
    "build_paired_business_tb",
    "compare_business_metrics",
    "parse_business_metrics",
]

BUSINESS_TB_BLOCKS: tuple[str, ...] = (
    "tcoil_5g",
    "ctle_5g",
    "lf_5g",
    "cp_v5",
    "pfd_5g",
    "slicer_5g",
    "lc_vco_5g",
)


@dataclass(frozen=True)
class BusinessTbSpec:
    block: str
    top_module: str
    spice_rel: str
    analysis: str  # "ac" | "dc_multi" | "tran"
    description: str


@dataclass(frozen=True)
class PairedBusinessTb:
    block: str
    top_module: str
    analysis: str
    golden_bench: str
    extracted_bench: str
    golden_files: tuple[str, ...]
    extracted_files: tuple[str, ...]
    align_sky130_mos_defaults: bool


_SPECS: dict[str, BusinessTbSpec] = {
    "tcoil_5g": BusinessTbSpec(
        "tcoil_5g",
        "hs_tcoil_m5m4_em",
        "analog/io/hs_5g/spice/hs_tcoil_m5m4_em.spice",
        "ac",
        "Thevenin 50-Ohm S11/S21 (0.1-10 GHz) w/ 320 fF 2kV HBM pad cap + 70 fF RX load",
    ),
    "ctle_5g": BusinessTbSpec(
        "ctle_5g",
        "serdes_rx_ctle_shunt_5g_w3_pdk",
        "analog/rx/cmos_rx/spice/rx_ctle_shunt_5g_pdk.spice",
        "ac",
        "Differential AC equalization (Vcm=1.05V, eq=11, 20fF load): Idd, Vcm_out, LF/2.5G gain, peaking, -3dB BW",
    ),
    "lf_5g": BusinessTbSpec(
        "lf_5g",
        "lf_5g_prog_pdk",
        "analog/pll/loop_filter/spice/passive_rc_5g_prog.spice",
        "ac",
        "Loop-filter impedance Z(f) (10kHz-1GHz, rz_sel=10 18kOhm, 210fF varactor load, Vctrl=0.9V)",
    ),
    "cp_v5": BusinessTbSpec(
        "cp_v5",
        "cp_5g_prog_pdk",
        "analog/pll/cp/spice/charge_pump_steer_v5_prog.spice",
        "dc_multi",
        "Steering CP (ibias=50uA, icp_sel=11 400uA, Vctrl=0.9V): Iup, Idn, mismatch, cp_en=0 Hi-Z leakage",
    ),
    "pfd_5g": BusinessTbSpec(
        "pfd_5g",
        "pfd_5g_prog_pdk",
        "analog/pll/pfd/spice/pfd_sc_prog.spice",
        "tran",
        "250 MHz transient PFD (ref leads fb by +80 ps, dly_sel=00): UP/DN pulse widths & net skew",
    ),
    "slicer_5g": BusinessTbSpec(
        "slicer_5g",
        "serdes_rx_dt_slicer_5g",
        "analog/rx/cmos_rx/spice/rx_dt_sampler_5g.spice",
        "tran",
        "1.25 GHz StrongARM dynamic slicer (Vcm=1.45V, 600Ohm Rsrc, code 32): +50/-50/+10/-10 mV decisions",
    ),
    "lc_vco_5g": BusinessTbSpec(
        "lc_vco_5g",
        "vco5g_lc_div2_oct_pdk",
        "analog/pll/vco_5g/spice/lc_5g_div2_oct_pdk.spice",
        "tran",
        "Free-running 5GHz octagonal LC-VCO + /2 divider (Vctrl=0.85V, b=0110, 30fF load, strict sparse)",
    ),
}


def get_business_tb_spec(block: str) -> BusinessTbSpec:
    key = block.strip().lower()
    if key not in _SPECS:
        raise ValueError(f"Unsupported business TB block '{block}'. Expected one of {BUSINESS_TB_BLOCKS}.")
    return _SPECS[key]


def _bind_xdut(spice_body: str, top_name: str, port_to_node: Mapping[str, str]) -> str:
    ports = extract_subckt_ports(spice_body, top_name)
    if not ports:
        raise ValueError(f"No ports found for top-level subcircuit '{top_name}'")
    nodes: list[str] = []
    p_ci = {k.lower(): v for k, v in port_to_node.items()}
    for p in ports:
        key = p.lower()
        if key not in p_ci:
            raise ValueError(f"Missing net binding for port '{p}' of '{top_name}' (have {sorted(p_ci)})")
        nodes.append(p_ci[key])
    return f"Xdut {' '.join(nodes)} {top_name}"


def _corner_vdd_temp(corner: str) -> tuple[float, float]:
    c = corner.strip().lower()
    if c.startswith("ss"):
        return 1.65, 85.0
    if c.startswith("ff"):
        return 1.95, -40.0
    return 1.80, 27.0


def build_business_tb(
    block: str,
    spice_text: str,
    *,
    tag: str,
    pdk_root: str | None = "/foss/pdks",
    corner: str = "tt",
    align_sky130_mos_defaults: bool = False,
) -> tuple[str, tuple[str, ...]]:
    """Build one circuit-realistic ngspice testbench for *block*."""
    spec = get_business_tb_spec(block)
    body = normalize_spice_for_bench(spice_text, align_sky130_mos_defaults=align_sky130_mos_defaults)
    vdd, temp_c = _corner_vdd_temp(corner)
    hdr = [f"* {spec.block} ({spec.top_module}) business TB [{tag}] corner={corner}"]
    if pdk_root:
        hdr.append(f".lib {pdk_root.rstrip('/')}/sky130A/libs.tech/ngspice/sky130.lib.spice {corner}")

    dat = f"{spec.block}.{tag}.dat"
    log_dat = f"{spec.block}.{tag}.op.dat"

    if spec.block == "tcoil_5g":
        xdut = _bind_xdut(body, spec.top_module, {"pad": "pad", "core": "core", "tap": "tap", "sub": "0"})
        lines = [
            *hdr, body,
            "Vsrc src 0 DC 0 AC 2",
            "Rs src pad 50",
            "Cpad pad 0 320f",
            "Ccore core 0 70f",
            "Rload core 0 50",
            xdut,
            ".control",
            "set noaskquit",
            "set wr_singlescale",
            "ac dec 25 100meg 10g",
            "let s21_db = db(v(core))",
            "let s11_db = db(v(pad)-1)",
            "let s21_ph = 180/pi*ph(v(core))",
            f"wrdata {dat} s21_db s11_db s21_ph",
            "quit 0",
            ".endc",
            ".end",
        ]
        return "\n".join(lines) + "\n", (dat,)

    if spec.block == "ctle_5g":
        xdut = _bind_xdut(
            body,
            spec.top_module,
            {
                "inp": "inp", "inn": "inn", "outp": "outp", "outn": "outn",
                "eq0": "eq0", "eq1": "eq1", "vbias": "vbias", "vdd": "vdd", "vss": "0",
            },
        )
        lines = [
            *hdr, body,
            f"Vdd vdd 0 {vdd:g}",
            "Vbias vbias 0 0.62",
            f"Veq0 eq0 0 {vdd:g}",
            f"Veq1 eq1 0 {vdd:g}",
            "Vcm cm 0 1.05",
            "Vdm dm 0 DC 0 AC 1",
            "Eip inp cm dm 0 0.5",
            "Ein inn cm dm 0 -0.5",
            "Cop outp 0 20f",
            "Con outn 0 20f",
            xdut,
            f".temp {temp_c:g}",
            ".options reltol=1e-4 abstol=1p vntol=1u",
            ".control",
            "set noaskquit",
            "set wr_singlescale",
            "op",
            "let idd = -i(Vdd)",
            "let vcm_out = 0.5*(v(outp)+v(outn))",
            f"wrdata {log_dat} idd vcm_out",
            "ac dec 25 10meg 10g",
            "let gain_db = db(v(outp)-v(outn))",
            "let gain_ph = 180/pi*ph(v(outp)-v(outn))",
            f"wrdata {dat} gain_db gain_ph",
            "quit 0",
            ".endc",
            ".end",
        ]
        return "\n".join(lines) + "\n", (log_dat, dat)

    if spec.block == "lf_5g":
        xdut = _bind_xdut(
            body,
            spec.top_module,
            {"vctrl_cp": "vctrl_cp", "vctrl": "vctrl", "rz_sel0": "rz0", "rz_sel1": "rz1", "vdd": "vdd", "vss": "0"},
        )
        lines = [
            *hdr, body,
            f"Vdd vdd 0 {vdd:g}",
            "Vrz0 rz0 0 0",
            f"Vrz1 rz1 0 {vdd:g}",
            "Vdc_ref vdc_ref 0 0.9",
            "Rdc vctrl_cp vdc_ref 1g",
            "Iin 0 vctrl_cp DC 0 AC 1m",
            "Cvar vctrl 0 210f",
            xdut,
            f".temp {temp_c:g}",
            ".control",
            "set noaskquit",
            "set wr_singlescale",
            "ac dec 20 10k 1g",
            "let z_db = db(v(vctrl_cp)/1m)",
            "let z_ph = 180/pi*ph(v(vctrl_cp))",
            "let spur_db = db(v(vctrl)/v(vctrl_cp))",
            f"wrdata {dat} z_db z_ph spur_db",
            "quit 0",
            ".endc",
            ".end",
        ]
        return "\n".join(lines) + "\n", (dat,)

    if spec.block == "cp_v5":
        xdut = _bind_xdut(
            body,
            spec.top_module,
            {
                "up": "up", "up_b": "up_b", "dn": "dn", "dn_b": "dn_b",
                "ibias": "ibias", "icp_sel0": "s0", "icp_sel1": "s1",
                "cp_en": "en", "vctrl": "vctrl", "vdd": "vdd", "vss": "0",
            },
        )
        lines = [
            *hdr, body,
            f"Vdd vdd 0 {vdd:g}",
            "Iref vdd ibias 50u",
            f"Vs0 s0 0 {vdd:g}",
            f"Vs1 s1 0 {vdd:g}",
            f"Ven en 0 {vdd:g}",
            "Vctrl vctrl 0 0.9",
            f"Vup up 0 {vdd:g}",
            "Vupb up_b 0 0",
            "Vdn dn 0 0",
            f"Vdnb dn_b 0 {vdd:g}",
            xdut,
            f".temp {temp_c:g}",
            ".options reltol=1e-4 abstol=1p vntol=1u",
            ".control",
            "set noaskquit",
            "echo CKTIR_BIZ_BEGIN",
            "op",
            "let i_up = -i(Vctrl)",
            "let idd_up = -i(Vdd)",
            "print i_up idd_up",
            "alter Vup dc = 0",
            f"alter Vupb dc = {vdd:g}",
            f"alter Vdn dc = {vdd:g}",
            "alter Vdnb dc = 0",
            "op",
            "let i_dn = i(Vctrl)",
            "let idd_dn = -i(Vdd)",
            "print i_dn idd_dn",
            "alter Ven dc = 0",
            "op",
            "let i_leak = abs(i(Vctrl))",
            "print i_leak",
            "echo CKTIR_BIZ_END",
            "quit 0",
            ".endc",
            ".end",
        ]
        return "\n".join(lines) + "\n", (f"{spec.block}.{tag}.log",)

    if spec.block == "pfd_5g":
        xdut = _bind_xdut(
            body,
            spec.top_module,
            {
                "ref": "ref", "fb": "fb", "rst_b": "rst_b",
                "dly_sel0": "d0", "dly_sel1": "d1",
                "up": "up", "up_b": "up_b", "dn": "dn", "dn_b": "dn_b",
                "vdd": "vdd", "vss": "0",
            },
        )
        lines = [
            *hdr, body,
            f"Vdd vdd 0 {vdd:g}",
            f"Vrst rst_b 0 PWL(0 0 0.8n 0 0.85n {vdd:g} 12n {vdd:g})",
            "Vd0 d0 0 0",
            "Vd1 d1 0 0",
            f"Vref ref 0 PULSE(0 {vdd:g} 2.0n 25p 25p 1.975n 4n)",
            f"Vfb fb 0 PULSE(0 {vdd:g} 2.08n 25p 25p 1.975n 4n)",
            "Cup up 0 10f",
            "Cupb up_b 0 10f",
            "Cdn dn 0 10f",
            "Cdnb dn_b 0 10f",
            xdut,
            f".temp {temp_c:g}",
            ".options reltol=1e-4 abstol=1p vntol=1u",
            ".control",
            "set noaskquit",
            "set wr_singlescale",
            "tran 10p 11n",
            f"wrdata {dat} v(up) v(dn)",
            "quit 0",
            ".endc",
            ".end",
        ]
        return "\n".join(lines) + "\n", (dat,)

    if spec.block == "slicer_5g":
        xdut = _bind_xdut(
            body,
            spec.top_module,
            {
                "inp": "inp", "inn": "inn", "clk": "clk", "qp": "qp", "qn": "qn",
                "t5": "t5", "t4": "t4", "t3": "t3", "t2": "t2", "t1": "t1", "t0": "t0",
                "vdd": "vdd", "vss": "0",
            },
        )
        # 4 decisions @ 1.25 GHz (T=800ps): +50mV, -50mV, +10mV, -10mV
        lines = [
            *hdr, body,
            f"Vdd vdd 0 {vdd:g}",
            "Vcm cm 0 1.45",
            f"Vclk clk 0 PULSE(0 {vdd:g} 0.78n 20p 20p 0.38n 0.8n)",
            "Vdp dsrc_p cm PWL(0 0.025 1.3n 0.025 1.34n -0.025 2.1n -0.025 2.14n 0.005 2.9n 0.005 2.94n -0.005 3.6n -0.005)",
            "Vdn dsrc_n cm PWL(0 -0.025 1.3n -0.025 1.34n 0.025 2.1n 0.025 2.14n -0.005 2.9n -0.005 2.94n 0.005 3.6n 0.005)",
            "Rsp dsrc_p inp 600",
            "Rsn dsrc_n inn 600",
            "Ccp inp 0 20f",
            "Ccn inn 0 20f",
            f"Vt5 t5 0 {vdd:g}",
            "Vt4 t4 0 0",
            "Vt3 t3 0 0",
            "Vt2 t2 0 0",
            "Vt1 t1 0 0",
            "Vt0 t0 0 0",
            "Clp qp 0 10f",
            "Cln qn 0 10f",
            xdut,
            f".temp {temp_c:g}",
            ".options reltol=1e-4 abstol=1p vntol=1u",
            ".control",
            "set noaskquit",
            "set wr_singlescale",
            "tran 5p 3.6n",
            f"wrdata {dat} v(clk) v(qp) v(qn)",
            "quit 0",
            ".endc",
            ".end",
        ]
        return "\n".join(lines) + "\n", (dat,)

    # lc_vco_5g: free-running octagonal LC-VCO + /2 divider (strict sparse solver, NO klu, NO cshunt)
    xdut = _bind_xdut(
        body,
        spec.top_module,
        {
            "vp": "vp", "vn": "vn", "ip": "ip", "in": "in", "qp": "qp", "qn": "qn",
            "vctrl": "vctrl", "b0": "b0", "b1": "b1", "b2": "b2", "b3": "b3",
            "vdd": "vdd", "vss": "0",
        },
    )
    lines = [
        *hdr, body,
        f"Vdd vdd 0 {vdd:g}",
        "Vctrl vctrl 0 0.85",
        "Vb0 b0 0 0",
        f"Vb1 b1 0 {vdd:g}",
        f"Vb2 b2 0 {vdd:g}",
        "Vb3 b3 0 0",
        "Cip ip 0 30f",
        "Cin in 0 30f",
        "Cqp qp 0 30f",
        "Cqn qn 0 30f",
        "Ikick vp vn PWL(0 0 0.2n 0 0.21n 120u 0.26n 120u 0.27n 0)",
        "Ikick_d ip in PWL(0 0 3.0n 0 3.01n 80u 3.06n 80u 3.07n 0)",
        xdut,
        f".temp {temp_c:g}",
        ".options reltol=3e-4 abstol=10p vntol=10u gmin=1e-11 method=gear maxord=2 itl4=40",
        ".control",
        "set noaskquit",
        "set num_threads=1",
        "set wr_singlescale",
        "tran 5p 10n 5n 2p",
        f"wrdata {dat} v(vp) v(vn) v(ip) v(in) v(qp) v(qn)",
        "quit 0",
        ".endc",
        ".end",
    ]
    return "\n".join(lines) + "\n", (dat,)


def build_paired_business_tb(
    block: str,
    golden_spice: str,
    extracted_spice: str,
    *,
    pdk_root: str | None = "/foss/pdks",
    corner: str = "tt",
    align_sky130_mos_defaults: bool = False,
) -> PairedBusinessTb:
    spec = get_business_tb_spec(block)
    tag_g = "golden_aligned" if align_sky130_mos_defaults else "golden_raw"
    tag_e = "extracted_aligned" if align_sky130_mos_defaults else "extracted_raw"
    g_tb, g_files = build_business_tb(
        block, golden_spice, tag=tag_g, pdk_root=pdk_root, corner=corner,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    e_tb, e_files = build_business_tb(
        block, extracted_spice, tag=tag_e, pdk_root=pdk_root, corner=corner,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    return PairedBusinessTb(
        block=spec.block,
        top_module=spec.top_module,
        analysis=spec.analysis,
        golden_bench=g_tb,
        extracted_bench=e_tb,
        golden_files=g_files,
        extracted_files=e_files,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
