"""Tiered AC sweep, transient waveform, and subcircuit param-override ngspice parity (Gate G5 Stage 2)."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .ngspice_ac_parity import (
    AcParityResult,
    AcPoint,
    PairedAcBenches,
    _is_rail_or_ctrl,
    _make_port_id_map,
    _wrap_deg_diff,
    build_ac_testbench,
    build_paired_ac_benches,
    compare_ac_parity,
    parse_ngspice_ac_table,
)
from .ngspice_parity import (
    default_op_stimulus_voltage,
    extract_subckt_ports,
    normalize_spice_for_bench,
)
from .pdk_profile import render_pdk_lib_directive

__all__ = [
    "AcParityResult",
    "AcPoint",
    "PairedAcBenches",
    "PairedTranBenches",
    "TranParityResult",
    "TranWaveformMetrics",
    "build_ac_testbench",
    "build_paired_ac_benches",
    "build_paired_tran_benches",
    "build_tran_testbench",
    "compare_ac_parity",
    "compare_tran_parity",
    "measure_iq_phase_deg",
    "measure_tran_waveform",
    "override_subckt_instance_params",
    "parse_ngspice_ac_table",
    "parse_ngspice_tran_table",
    "select_parity_tier",
]

_AC_BLOCKS_AND_MODS = frozenset(
    {
        "tcoil_5g",
        "hs_tcoil_m5m4_em",
        "ctle_5g",
        "rx_ctle_ind_6n5_pdk",
        "lf_5g",
        "lf_5g_prog_pdk",
    }
)
_TRAN_BLOCKS_AND_MODS = frozenset(
    {
        "lc_vco_5g",
        "vco5g_oct_div2_quad",
    }
)


@dataclass(frozen=True)
class TranWaveformMetrics:
    signal: str
    vpp: float
    vmid: float
    freq_hz: float | None
    rising_crossings: tuple[float, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "signal": self.signal,
            "vpp": self.vpp,
            "vmid": self.vmid,
            "freq_hz": self.freq_hz,
            "crossings": len(self.rising_crossings),
        }


@dataclass(frozen=True)
class TranParityResult:
    ok: bool
    compared_signals: int
    max_vpp_err: float
    max_freq_rel_err: float
    iq_phase_err_deg: float | None
    mismatches: tuple[dict[str, object], ...] = ()
    summary: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "tier": "tran",
            "ok": self.ok,
            "compared_signals": self.compared_signals,
            "max_vpp_err": self.max_vpp_err,
            "max_freq_rel_err": self.max_freq_rel_err,
            "iq_phase_err_deg": self.iq_phase_err_deg,
            "mismatches": list(self.mismatches),
            "summary": self.summary,
        }


@dataclass(frozen=True)
class PairedTranBenches:
    top_name: str
    clock_ports: tuple[str, ...]
    output_ports: tuple[str, ...]
    golden_bench: str
    extracted_bench: str
    golden_table: str
    extracted_table: str


def select_parity_tier(block_name: str, top_name: str) -> str:
    """Select the Gate G5 Stage 2 simulation tier ('op', 'ac', or 'tran') for a module."""
    b = block_name.strip().lower()
    t = top_name.strip().lower()
    if t in _TRAN_BLOCKS_AND_MODS:
        return "tran"
    if t in _AC_BLOCKS_AND_MODS or b in _AC_BLOCKS_AND_MODS:
        return "ac"
    return "op"


def override_subckt_instance_params(
    spice_text: str,
    subckt_name: str,
    overrides: Mapping[str, str],
) -> str:
    """Update or append `key=val` parameter bindings on all `X*` instances calling `subckt_name`."""
    if not overrides:
        return spice_text
    target = subckt_name.strip().lower()
    lines = spice_text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        st = raw.strip()
        if st.lower().startswith("x"):
            joined = st
            j = i + 1
            while j < len(lines) and lines[j].lstrip().startswith("+"):
                joined += " " + lines[j].lstrip()[1:].strip()
                j += 1
            toks = joined.split()
            mod_idx = -1
            for k in range(len(toks) - 1, 0, -1):
                if "=" not in toks[k] and toks[k].lower() != "params:":
                    mod_idx = k
                    break
            if mod_idx > 0 and toks[mod_idx].lower() == target:
                prefix = toks[: mod_idx + 1]
                param_toks = toks[mod_idx + 1 :]
                existing_keys: dict[str, int] = {}
                new_params: list[str] = []
                for pt in param_toks:
                    if "=" in pt:
                        pk, pv = pt.split("=", 1)
                        existing_keys[pk.lower()] = len(new_params)
                        new_params.append(f"{pk}={pv}")
                    else:
                        new_params.append(pt)
                for ok_k, ok_v in overrides.items():
                    kl = ok_k.lower()
                    if kl in existing_keys:
                        new_params[existing_keys[kl]] = f"{ok_k}={ok_v}"
                    else:
                        new_params.append(f"{ok_k}={ok_v}")
                out.append(" ".join([*prefix, *new_params]))
                i = j
                continue
        out.append(raw)
        i += 1
    return "\n".join(out) + ("\n" if spice_text.endswith("\n") else "")


def _pick_tran_ports(
    ports: Sequence[str],
    clock_ports: Sequence[str] | None = None,
    output_ports: Sequence[str] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    by_low = {p.lower(): p for p in ports}
    if clock_ports:
        clks = tuple(by_low[c.lower()] for c in clock_ports if c.lower() in by_low)
    elif "clkp" in by_low and "clkn" in by_low:
        clks = (by_low["clkp"], by_low["clkn"])
    elif "ckp" in by_low and "ckn" in by_low:
        clks = (by_low["ckp"], by_low["ckn"])
    elif "inp" in by_low and "inn" in by_low:
        clks = (by_low["inp"], by_low["inn"])
    else:
        sig = [p for p in ports if not _is_rail_or_ctrl(p)]
        clks = (sig[0],) if sig else (ports[0],)

    clk_set = {c.lower() for c in clks}
    if output_ports:
        outs = tuple(by_low[o.lower()] for o in output_ports if o.lower() in by_low)
    else:
        quad = [by_low[k] for k in ("ip", "in", "qp", "qn") if k in by_low and k not in clk_set]
        if quad:
            outs = tuple(quad)
        else:
            outs = tuple(
                p for p in ports if p.lower() not in clk_set and not _is_rail_or_ctrl(p)
            )
    if not outs:
        raise ValueError(f"No transient output ports identified in {list(ports)}")
    return clks, outs


def build_tran_testbench(
    top_name: str,
    spice_text: str,
    *,
    table_filename: str,
    pdk_root: str | None = None,
    corner: str = "tt",
    pdk: str | None = None,
    fallback_ports: Sequence[str] = (),
    port_id_map: Mapping[str, str] | None = None,
    clock_ports: Sequence[str] | None = None,
    output_ports: Sequence[str] | None = None,
    clk_freq_hz: float = 5e9,
    clk_vcm: float = 0.9,
    clk_amp: float = 0.3,
    tstep: str = "10p",
    tstop: str = "4n",
    c_load: str = "10f",
    subckt_param_overrides: Mapping[str, Mapping[str, str]] | None = None,
    align_sky130_mos_defaults: bool = False,
) -> tuple[str, tuple[str, ...], tuple[str, ...], dict[str, str]]:
    """Build a deterministic transient testbench with differential/single clock drive and wrdata export."""
    body = normalize_spice_for_bench(spice_text, align_sky130_mos_defaults=align_sky130_mos_defaults, pdk=pdk)
    if subckt_param_overrides:
        for sub_name, ov in subckt_param_overrides.items():
            body = override_subckt_instance_params(body, sub_name, ov)

    header_ports = extract_subckt_ports(body, top_name)
    ports = header_ports if header_ports else list(fallback_ports)
    if not ports:
        raise ValueError(f"No ports found for top-level subcircuit '{top_name}'")

    id_map = _make_port_id_map(ports, port_id_map)
    clks, outs = _pick_tran_ports(ports, clock_ports=clock_ports, output_ports=output_ports)
    clk_low = [c.lower() for c in clks]
    out_set = {o.lower() for o in outs}

    drives: list[str] = []
    for p in sorted(ports, key=lambda x: x.lower()):
        pid = id_map[p.lower()]
        pl = p.lower()
        if pl in clk_low:
            phase = 180 if clk_low.index(pl) % 2 == 1 else 0
            drives.append(
                f"v_clk_{pid} n_{pid} 0 dc {clk_vcm:g} sin({clk_vcm:g} {clk_amp:g} {clk_freq_hz:g} 0 0 {phase})"
            )
        elif pl in out_set:
            drives.append(f"c_load_{pid} n_{pid} 0 {c_load}")
        else:
            bias = default_op_stimulus_voltage(p)
            drives.append(f"v_drv_{pid} n_{pid} 0 {bias:g}")

    xdut_nodes = " ".join(f"n_{id_map[p.lower()]}" for p in ports)
    wr_cols = " ".join(f"v(n_{id_map[o.lower()]})" for o in outs)
    header = [f"* {top_name} paired Tran parity testbench (clk={','.join(clks)} -> out={','.join(outs)})"]
    if pdk_root:
        header.append(render_pdk_lib_directive(pdk_root, corner=corner, pdk=pdk))

    bench = "\n".join(
        [
            *header,
            body,
            *drives,
            f"Xdut {xdut_nodes} {top_name}",
            ".control",
            "set noaskquit",
            "set wr_singlescale",
            f"tran {tstep} {tstop}",
            f"wrdata {table_filename} {wr_cols}",
            "quit 0",
            ".endc",
            ".end",
            "",
        ]
    )
    return bench, clks, outs, id_map


def build_paired_tran_benches(
    top_name: str,
    golden_spice: str,
    extracted_spice: str,
    *,
    pdk_root: str | None = None,
    corner: str = "tt",
    pdk: str | None = None,
    fallback_ports: Sequence[str] = (),
    clock_ports: Sequence[str] | None = None,
    output_ports: Sequence[str] | None = None,
    clk_freq_hz: float = 5e9,
    tstep: str = "10p",
    tstop: str = "4n",
    subckt_param_overrides: Mapping[str, Mapping[str, str]] | None = None,
    tag: str = "tran",
    align_sky130_mos_defaults: bool = False,
) -> PairedTranBenches:
    g_tbl = f"{top_name}.golden.{tag}.dat"
    e_tbl = f"{top_name}.extracted.{tag}.dat"
    g_bench, clks, outs, id_map = build_tran_testbench(
        top_name,
        golden_spice,
        table_filename=g_tbl,
        pdk_root=pdk_root,
        corner=corner,
        pdk=pdk,
        fallback_ports=fallback_ports,
        clock_ports=clock_ports,
        output_ports=output_ports,
        clk_freq_hz=clk_freq_hz,
        tstep=tstep,
        tstop=tstop,
        subckt_param_overrides=subckt_param_overrides,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    e_bench, _, _, _ = build_tran_testbench(
        top_name,
        extracted_spice,
        table_filename=e_tbl,
        pdk_root=pdk_root,
        corner=corner,
        pdk=pdk,
        fallback_ports=fallback_ports,
        port_id_map=id_map,
        clock_ports=clks,
        output_ports=outs,
        clk_freq_hz=clk_freq_hz,
        tstep=tstep,
        tstop=tstop,
        subckt_param_overrides=subckt_param_overrides,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    return PairedTranBenches(
        top_name=top_name,
        clock_ports=clks,
        output_ports=outs,
        golden_bench=g_bench,
        extracted_bench=e_bench,
        golden_table=g_tbl,
        extracted_table=e_tbl,
    )


def parse_ngspice_tran_table(
    table_text: str, signal_names: Sequence[str]
) -> tuple[list[float], dict[str, list[float]]]:
    """Parse ngspice `wrdata` (time, v1, v2, ...) transient output into time and per-signal series."""
    times: list[float] = []
    series: dict[str, list[float]] = {s: [] for s in signal_names}
    expected_cols = 1 + len(signal_names)
    for raw in table_text.splitlines():
        st = raw.strip()
        if not st or st.startswith(("*", "#")):
            continue
        cols = st.split()
        if len(cols) < expected_cols:
            continue
        try:
            vals = [float(cols[k]) for k in range(expected_cols)]
        except ValueError:
            continue
        if not all(math.isfinite(v) for v in vals):
            continue
        times.append(vals[0])
        for idx, sname in enumerate(signal_names):
            series[sname].append(vals[idx + 1])
    return times, series


def measure_tran_waveform(
    times: Sequence[float],
    values: Sequence[float],
    *,
    signal: str = "sig",
    settle_fraction: float = 0.5,
) -> TranWaveformMetrics:
    """Measure steady-state peak-to-peak swing, midpoint, and rising-edge frequency."""
    if len(times) < 4 or len(times) != len(values):
        return TranWaveformMetrics(signal=signal, vpp=0.0, vmid=0.0, freq_hz=None)
    start_idx = max(0, int(len(times) * settle_fraction))
    t_sub = times[start_idx:]
    v_sub = values[start_idx:]
    vmin, vmax = min(v_sub), max(v_sub)
    vpp = vmax - vmin
    vmid = 0.5 * (vmin + vmax)

    crossings: list[float] = []
    if vpp > 1e-4:
        for k in range(1, len(v_sub)):
            v0, v1 = v_sub[k - 1], v_sub[k]
            if v0 < vmid <= v1 and v1 != v0:
                frac = (vmid - v0) / (v1 - v0)
                crossings.append(t_sub[k - 1] + frac * (t_sub[k] - t_sub[k - 1]))

    freq_hz: float | None = None
    if len(crossings) >= 2:
        periods = [
            crossings[k] - crossings[k - 1]
            for k in range(1, len(crossings))
            if crossings[k] > crossings[k - 1]
        ]
        if periods:
            avg_t = sum(periods) / len(periods)
            if avg_t > 0:
                freq_hz = 1.0 / avg_t

    return TranWaveformMetrics(
        signal=signal,
        vpp=vpp,
        vmid=vmid,
        freq_hz=freq_hz,
        rising_crossings=tuple(crossings),
    )


def measure_iq_phase_deg(i_wave: TranWaveformMetrics, q_wave: TranWaveformMetrics) -> float | None:
    """Measure phase offset (degrees in [0, 360)) from I rising crossing to next Q rising crossing."""
    if not i_wave.freq_hz or not i_wave.rising_crossings or not q_wave.rising_crossings:
        return None
    t_i = i_wave.rising_crossings[0]
    t_q = next((t for t in q_wave.rising_crossings if t >= t_i), q_wave.rising_crossings[0])
    return ((t_q - t_i) * i_wave.freq_hz * 360.0) % 360.0


def compare_tran_parity(
    golden: Mapping[str, TranWaveformMetrics],
    extracted: Mapping[str, TranWaveformMetrics],
    *,
    max_vpp_err: float = 1e-3,
    max_freq_rel: float = 1e-3,
    max_phase_deg: float = 1.0,
) -> TranParityResult:
    """Compare Golden vs. Xschem-extracted steady-state Vpp, frequency, and optional I/Q phase."""
    all_sigs = sorted(set(golden) | set(extracted))
    if not all_sigs:
        return TranParityResult(
            ok=False,
            compared_signals=0,
            max_vpp_err=0.0,
            max_freq_rel_err=0.0,
            iq_phase_err_deg=None,
            mismatches=({"kind": "missing", "detail": "no transient signals"},),
            summary="TRAN PARITY FAIL (no signals)",
        )

    worst_vpp = 0.0
    worst_frel = 0.0
    mismatches: list[dict[str, object]] = []
    compared = 0
    for sig in all_sigs:
        gm = golden.get(sig)
        em = extracted.get(sig)
        if gm is None or em is None:
            mismatches.append({"kind": "missing", "signal": sig})
            continue
        compared += 1
        dvpp = abs(gm.vpp - em.vpp)
        worst_vpp = max(worst_vpp, dvpp)
        if dvpp > max_vpp_err:
            mismatches.append({"kind": "vpp", "signal": sig, "golden": gm.vpp, "extracted": em.vpp, "abs_err": dvpp})
        if gm.freq_hz is not None and em.freq_hz is not None:
            denom = max(gm.freq_hz, em.freq_hz)
            frel = abs(gm.freq_hz - em.freq_hz) / denom if denom > 0 else 0.0
            worst_frel = max(worst_frel, frel)
            if frel > max_freq_rel:
                mismatches.append(
                    {"kind": "freq", "signal": sig, "golden": gm.freq_hz, "extracted": em.freq_hz, "rel_err": frel}
                )
        elif gm.freq_hz != em.freq_hz:
            mismatches.append({"kind": "freq_missing", "signal": sig, "golden": gm.freq_hz, "extracted": em.freq_hz})

    iq_err: float | None = None
    g_low = {k.lower(): v for k, v in golden.items()}
    e_low = {k.lower(): v for k, v in extracted.items()}
    if "ip" in g_low and "qp" in g_low and "ip" in e_low and "qp" in e_low:
        g_iq = measure_iq_phase_deg(g_low["ip"], g_low["qp"])
        e_iq = measure_iq_phase_deg(e_low["ip"], e_low["qp"])
        if g_iq is not None and e_iq is not None:
            iq_err = _wrap_deg_diff(g_iq, e_iq)
            if iq_err > max_phase_deg:
                mismatches.append({"kind": "iq_phase", "golden_deg": g_iq, "extracted_deg": e_iq, "abs_err": iq_err})

    ok = (not mismatches) and compared > 0
    summary = (
        f"TRAN PARITY {'PASS' if ok else 'FAIL'} ({compared} sigs, "
        f"max_dVpp={worst_vpp:.4g}V, max_dFreq={worst_frel:.3%}"
        + (f", dIQ={iq_err:.3g}deg)" if iq_err is not None else ")")
    )
    return TranParityResult(
        ok=ok,
        compared_signals=compared,
        max_vpp_err=worst_vpp,
        max_freq_rel_err=worst_frel,
        iq_phase_err_deg=iq_err,
        mismatches=tuple(mismatches[:10]),
        summary=summary,
    )
