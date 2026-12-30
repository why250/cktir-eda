"""Real business-spec paired testbench builders & parsers for why250/serdes_sky130 (Gate G5 Tier B).

All 7 SerDes blocks are evaluated with circuit-realistic stimuli matching the upstream
``serdes_sky130`` verification physics (zero ``serdes_flow`` dependency, strict name-based port
binding, and explicit opt-in ``align_sky130_mos_defaults=False`` by default per
``docs/ACCEPTANCE_STANDARD.md`` Rule 3 so raw symbol-vs-source deltas are never silently masked).
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .ngspice_parity import (
    extract_subckt_ports,
    normalize_spice_for_bench,
    sanitize_bench_id,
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
            "op",
            "let i_up = -i(Vctrl)",
            "let idd_up = -i(Vdd)",
            "alter Vup dc=0",
            f"alter Vupb dc={vdd:g}",
            f"alter Vdn dc={vdd:g}",
            f"alter Vdnb dc=0",
            "op",
            "let i_dn = i(Vctrl)",
            "let idd_dn = -i(Vdd)",
            "alter Ven dc=0",
            "op",
            "let i_leak = abs(i(Vctrl))",
            "echo CKTIR_BIZ_BEGIN",
            "print i_up i_dn i_leak idd_up idd_dn",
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
        ".options reltol=3e-4 abstol=10p vntol=10u gmin=1e-11 method=gear",
        ".control",
        "set noaskquit",
        "set num_threads=1",
        "set wr_singlescale",
        "tran 5p 10n 5n 5p",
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


def _load_cols(text: str, n_cols: int) -> list[list[float]]:
    rows: list[list[float]] = []
    for raw in text.splitlines():
        st = raw.strip()
        if not st or st.startswith(("*", "#")):
            continue
        toks = st.split()
        if len(toks) < n_cols:
            continue
        try:
            vals = [float(toks[k]) for k in range(n_cols)]
        except ValueError:
            continue
        if all(math.isfinite(v) for v in vals):
            rows.append(vals)
    return rows


def _rising_crossings(times: Sequence[float], values: Sequence[float], thr: float) -> list[float]:
    out: list[float] = []
    for k in range(1, len(times)):
        v0, v1 = values[k - 1], values[k]
        if v0 < thr <= v1 and v1 != v0:
            out.append(times[k - 1] + (thr - v0) / (v1 - v0) * (times[k] - times[k - 1]))
    return out


def _falling_crossings(times: Sequence[float], values: Sequence[float], thr: float) -> list[float]:
    out: list[float] = []
    for k in range(1, len(times)):
        v0, v1 = values[k - 1], values[k]
        if v0 > thr >= v1 and v1 != v0:
            out.append(times[k - 1] + (thr - v0) / (v1 - v0) * (times[k] - times[k - 1]))
    return out


def _avg_freq(crossings: Sequence[float]) -> float | None:
    if len(crossings) < 2:
        return None
    periods = [crossings[i] - crossings[i - 1] for i in range(1, len(crossings)) if crossings[i] > crossings[i - 1]]
    return (len(periods) / sum(periods)) if periods and sum(periods) > 0 else None


def parse_business_metrics(block: str, files: Mapping[str, str], *, corner: str = "tt") -> dict[str, float]:
    """Extract real circuit-spec observables from a block's ngspice outputs."""
    vdd, _ = _corner_vdd_temp(corner)
    mid = 0.5 * vdd
    b = block.strip().lower()

    if b == "tcoil_5g":
        dat = next((v for k, v in files.items() if k.endswith(".dat")), "")
        rows = _load_cols(dat, 4)
        if not rows:
            return {}
        freqs = [r[0] for r in rows]
        s21 = [r[1] for r in rows]
        s11 = [r[2] for r in rows]
        lf = s21[0]
        bw_hz = freqs[-1]
        for f, g in zip(freqs, s21, strict=False):
            if g <= lf - 3.0:
                bw_hz = f
                break
        return {
            "s21_lf_db": lf,
            "s21_5g_db": min(zip(freqs, s21, strict=False), key=lambda fg: abs(fg[0] - 5e9))[1],
            "s11_worst_db": max(s11),
            "bw_3db_ghz": bw_hz * 1e-9,
        }

    if b == "ctle_5g":
        op_txt = next((v for k, v in files.items() if k.endswith(".op.dat")), "")
        ac_txt = next((v for k, v in files.items() if k.endswith(".dat") and not k.endswith(".op.dat")), "")
        op_rows = _load_cols(op_txt, 3)
        ac_rows = _load_cols(ac_txt, 3)
        if not ac_rows:
            return {}
        freqs = [r[0] for r in ac_rows]
        gains = [r[1] for r in ac_rows]
        lf = gains[0]
        g2p5 = min(zip(freqs, gains, strict=False), key=lambda fg: abs(fg[0] - 2.5e9))[1]
        pk = max(gains)
        out = {
            "gain_lf_db": lf,
            "gain_2p5g_db": g2p5,
            "peaking_db": pk - lf,
        }
        if op_rows:
            out["idd_ma"] = op_rows[0][1] * 1e3
            out["vcm_out_v"] = op_rows[0][2]
        return out

    if b == "lf_5g":
        dat = next((v for k, v in files.items() if k.endswith(".dat")), "")
        rows = _load_cols(dat, 4)
        if not rows:
            return {}
        freqs = [r[0] for r in rows]
        z_db = [r[1] for r in rows]
        spur_db = [r[3] for r in rows]
        return {
            "z_10k_dbohm": z_db[0],
            "z_10m_dbohm": min(zip(freqs, z_db, strict=False), key=lambda fg: abs(fg[0] - 10e6))[1],
            "spur_250m_db": min(zip(freqs, spur_db, strict=False), key=lambda fg: abs(fg[0] - 250e6))[1],
        }

    if b == "cp_v5":
        log_txt = next((v for k, v in files.items() if k.endswith(".log")), "")
        vals: dict[str, float] = {}
        for raw in log_txt.splitlines():
            if "=" not in raw:
                continue
            k, v = raw.split("=", 1)
            kn = sanitize_bench_id(k)
            if kn in {"i_up", "i_dn", "i_leak", "idd_up", "idd_dn"}:
                try:
                    vals[kn] = float(v.strip())
                except ValueError:
                    pass
        if "i_up" in vals and "i_dn" in vals:
            avg = 0.5 * (abs(vals["i_up"]) + abs(vals["i_dn"]))
            vals["i_up_ua"] = vals["i_up"] * 1e6
            vals["i_dn_ua"] = vals["i_dn"] * 1e6
            vals["i_leak_na"] = vals.get("i_leak", 0.0) * 1e9
            vals["mismatch_pct"] = (abs(vals["i_up"] - vals["i_dn"]) / avg * 100.0) if avg > 1e-9 else 0.0
        return vals

    if b == "pfd_5g":
        dat = next((v for k, v in files.items() if k.endswith(".dat")), "")
        rows = _load_cols(dat, 3)
        if not rows:
            return {}
        t = [r[0] for r in rows]
        up = [r[1] for r in rows]
        dn = [r[2] for r in rows]
        up_r = [x for x in _rising_crossings(t, up, mid) if x >= 4e-9]
        up_f = [x for x in _falling_crossings(t, up, mid) if x >= 4e-9]
        dn_r = [x for x in _rising_crossings(t, dn, mid) if x >= 4e-9]
        dn_f = [x for x in _falling_crossings(t, dn, mid) if x >= 4e-9]
        up_w = next((f - up_r[0] for f in up_f if up_r and f > up_r[0]), 0.0)
        dn_w = next((f - dn_r[0] for f in dn_f if dn_r and f > dn_r[0]), 0.0)
        return {
            "up_pw_ps": up_w * 1e12,
            "dn_pw_ps": dn_w * 1e12,
            "net_pw_ps": (up_w - dn_w) * 1e12,
        }

    if b == "slicer_5g":
        dat = next((v for k, v in files.items() if k.endswith(".dat")), "")
        rows = _load_cols(dat, 4)
        if not rows:
            return {}
        t = [r[0] for r in rows]
        clk = [r[1] for r in rows]
        qp = [r[2] for r in rows]
        qn = [r[3] for r in rows]
        clk_r = _rising_crossings(t, clk, mid)[:4]
        expected = [1, 0, 1, 0]
        correct = 0
        delays_ps: list[float] = []
        for idx, tr in enumerate(clk_r):
            sample_t = tr + 0.35e-9
            s_idx = min(range(len(t)), key=lambda i: abs(t[i] - sample_t))
            bit = 1 if qp[s_idx] > qn[s_idx] else 0
            if idx < len(expected) and bit == expected[idx]:
                correct += 1
            for k in range(len(t)):
                if t[k] > tr and abs(qp[k] - qn[k]) >= 0.5 * vdd:
                    delays_ps.append((t[k] - tr) * 1e12)
                    break
        return {
            "accuracy_bits": float(correct),
            "clk_q_avg_ps": (sum(delays_ps) / len(delays_ps)) if delays_ps else 0.0,
        }

    if b == "lc_vco_5g":
        dat = next((v for k, v in files.items() if k.endswith(".dat")), "")
        rows = _load_cols(dat, 7)
        if not rows:
            return {}
        t = [r[0] for r in rows]
        vdiff = [r[1] - r[2] for r in rows]
        idiff = [r[3] - r[4] for r in rows]
        qdiff = [r[5] - r[6] for r in rows]
        f_vco = _avg_freq(_rising_crossings(t, vdiff, 0.0)) or 0.0
        i_cr = _rising_crossings(t, idiff, 0.0)
        q_cr = _rising_crossings(t, qdiff, 0.0)
        f_div = _avg_freq(i_cr) or 0.0
        iq_deg = 0.0
        if f_div > 0 and i_cr and q_cr:
            t_i = i_cr[0]
            t_q = next((x for x in q_cr if x >= t_i), q_cr[0])
            iq_deg = ((t_q - t_i) * f_div * 360.0) % 360.0
        return {
            "vco_freq_ghz": f_vco * 1e-9,
            "div2_freq_ghz": f_div * 1e-9,
            "vco_vpp_diff_v": max(vdiff) - min(vdiff),
            "div2_vpp_diff_v": max(idiff) - min(idiff),
            "iq_phase_deg": iq_deg,
        }

    return {}


def compare_business_metrics(
    block: str,
    golden: Mapping[str, float],
    extracted: Mapping[str, float],
    *,
    max_db_err: float = 0.1,
    max_rel_err: float = 0.02,
    max_abs_ps: float = 10.0,
    max_phase_deg: float = 5.0,
) -> dict[str, object]:
    """Compare real business-spec metrics between Golden and Xschem-extracted netlists."""
    if not golden or not extracted:
        return {
            "ok": False,
            "block": block,
            "summary": "FAIL (missing metrics on one or both sides)",
            "diffs": [],
        }
    diffs: list[dict[str, object]] = []
    ok = True
    for key in sorted(set(golden) | set(extracted)):
        gv = golden.get(key)
        ev = extracted.get(key)
        if gv is None or ev is None:
            diffs.append({"metric": key, "golden": gv, "extracted": ev, "ok": False})
            ok = False
            continue
        abs_e = abs(gv - ev)
        if key.endswith("_db") or key.endswith("_dbohm"):
            m_ok = abs_e <= max_db_err
        elif key.endswith("_ps"):
            m_ok = abs_e <= max_abs_ps
        elif key.endswith("_deg"):
            raw_d = abs_e % 360.0
            abs_e = min(raw_d, 360.0 - raw_d)
            m_ok = abs_e <= max_phase_deg
        elif key == "accuracy_bits":
            m_ok = gv == ev
        elif key == "mismatch_pct":
            m_ok = abs_e <= 1.0
        elif key == "i_leak_na":
            m_ok = abs_e <= 50.0
        else:
            denom = max(abs(gv), abs(ev), 1e-6)
            m_ok = (abs_e / denom) <= max_rel_err
        if not m_ok:
            ok = False
        diffs.append({"metric": key, "golden": round(gv, 5), "extracted": round(ev, 5), "abs_err": round(abs_e, 5), "ok": m_ok})
    summary = f"BUSINESS TB {'PASS' if ok else 'FAIL'} ({sum(1 for d in diffs if d['ok'])}/{len(diffs)} metrics)"
    return {"ok": ok, "block": block, "summary": summary, "diffs": diffs}
