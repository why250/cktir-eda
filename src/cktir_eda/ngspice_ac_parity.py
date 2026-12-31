"""Paired AC frequency-sweep ngspice parity helpers (Gate G5 Stage 2)."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .ngspice_parity import (
    default_op_stimulus_voltage,
    extract_subckt_ports,
    normalize_spice_for_bench,
    sanitize_bench_id,
)
from .pdk_profile import render_pdk_lib_directive

__all__ = [
    "AcParityResult",
    "AcPoint",
    "PairedAcBenches",
    "_is_rail_or_ctrl",
    "_make_port_id_map",
    "_wrap_deg_diff",
    "build_ac_testbench",
    "build_paired_ac_benches",
    "compare_ac_parity",
    "parse_ngspice_ac_table",
]

_RAIL_OR_CTRL_PREFIXES = (
    "vdd",
    "avdd",
    "dvdd",
    "vss",
    "gnd",
    "vbias",
    "vcm",
    "ibias",
    "en",
    "sel",
    "ctrl",
    "rz_",
    "cp_",
    "dly_",
    "mode",
)


@dataclass(frozen=True)
class AcPoint:
    freq_hz: float
    mag_db: float
    phase_deg: float


@dataclass(frozen=True)
class AcParityResult:
    ok: bool
    compared_points: int
    max_mag_db_err: float
    max_phase_deg_err: float
    mismatches: tuple[dict[str, object], ...] = ()
    summary: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "tier": "ac",
            "ok": self.ok,
            "compared_points": self.compared_points,
            "max_mag_db_err": self.max_mag_db_err,
            "max_phase_deg_err": self.max_phase_deg_err,
            "mismatches": list(self.mismatches),
            "summary": self.summary,
        }


@dataclass(frozen=True)
class PairedAcBenches:
    top_name: str
    input_port: str
    output_port: str
    golden_bench: str
    extracted_bench: str
    golden_table: str
    extracted_table: str


def _is_rail_or_ctrl(port_name: str) -> bool:
    low = port_name.strip().lower()
    return low == "0" or low.startswith(_RAIL_OR_CTRL_PREFIXES) or "[" in low


def _make_port_id_map(ports: Sequence[str], existing: Mapping[str, str] | None = None) -> dict[str, str]:
    id_map: dict[str, str] = {}
    used: set[str] = set()
    for p in ports:
        key = p.lower()
        if existing and key in existing:
            pid = existing[key]
        else:
            base = sanitize_bench_id(p)
            pid = base
            suffix = 2
            while pid in used:
                pid = f"{base}_{suffix}"
                suffix += 1
        used.add(pid)
        id_map[key] = pid
    return id_map


def _wrap_deg_diff(a: float, b: float) -> float:
    return abs(((a - b + 180.0) % 360.0) - 180.0)


def _pick_ac_io_ports(
    ports: Sequence[str],
    input_port: str | None = None,
    output_port: str | None = None,
) -> tuple[str, str]:
    by_low = {p.lower(): p for p in ports}
    sig_ports = [p for p in ports if not _is_rail_or_ctrl(p)]
    if len(sig_ports) < 2:
        sig_ports = list(ports)
    if len(sig_ports) < 2:
        raise ValueError(f"AC bench requires at least 2 ports, got {list(ports)}")

    if input_port and input_port.lower() in by_low:
        pin_in = by_low[input_port.lower()]
    else:
        in_prefs = ("in", "inp", "in_p", "rx_in", "p_in", "pin", "p1", "a", "cp_in")
        pin_in = next((by_low[k] for k in in_prefs if k in by_low), sig_ports[0])

    if output_port and output_port.lower() in by_low:
        pin_out = by_low[output_port.lower()]
    else:
        out_prefs = ("out", "outp", "out_p", "vctrl", "p_out", "pout", "p2", "z", "y", "b")
        pin_out = next(
            (by_low[k] for k in out_prefs if k in by_low and by_low[k].lower() != pin_in.lower()),
            next(p for p in reversed(sig_ports) if p.lower() != pin_in.lower()),
        )
    return pin_in, pin_out


def build_ac_testbench(
    top_name: str,
    spice_text: str,
    *,
    table_filename: str,
    pdk_root: str | None = None,
    corner: str = "tt",
    pdk: str | None = None,
    fallback_ports: Sequence[str] = (),
    port_id_map: Mapping[str, str] | None = None,
    input_port: str | None = None,
    output_port: str | None = None,
    f_start: str = "10meg",
    f_stop: str = "10g",
    pts_per_dec: int = 20,
    r_src: float = 50.0,
    r_load: float = 50.0,
    align_sky130_mos_defaults: bool = False,
) -> tuple[str, str, str, dict[str, str]]:
    """Build a deterministic ngspice AC frequency-sweep testbench writing (freq, dB, deg) to table_filename."""
    body = normalize_spice_for_bench(spice_text, align_sky130_mos_defaults=align_sky130_mos_defaults, pdk=pdk)
    header_ports = extract_subckt_ports(body, top_name)
    ports = header_ports if header_ports else list(fallback_ports)
    if not ports:
        raise ValueError(f"No ports found for top-level subcircuit '{top_name}'")

    id_map = _make_port_id_map(ports, port_id_map)
    pin_in, pin_out = _pick_ac_io_ports(ports, input_port=input_port, output_port=output_port)
    in_id = id_map[pin_in.lower()]
    out_id = id_map[pin_out.lower()]

    drives: list[str] = []
    for p in sorted(ports, key=lambda x: x.lower()):
        pid = id_map[p.lower()]
        bias = default_op_stimulus_voltage(p)
        if p.lower() == pin_in.lower():
            drives.append(f"v_ac_in n_ac_src 0 dc {bias:g} ac 1")
            drives.append(f"r_ac_src n_ac_src n_{in_id} {r_src:g}")
        elif p.lower() == pin_out.lower():
            drives.append(f"r_ac_load n_{out_id} 0 {r_load:g}")
        else:
            drives.append(f"v_drv_{pid} n_{pid} 0 {bias:g}")

    xdut_nodes = " ".join(f"n_{id_map[p.lower()]}" for p in ports)
    header = [f"* {top_name} paired AC parity testbench ({pin_in} -> {pin_out})"]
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
            f"ac dec {pts_per_dec} {f_start} {f_stop}",
            f"let ac_mag_db = db(v(n_{out_id}))",
            f"let ac_ph_deg = 180 / pi * ph(v(n_{out_id}))",
            f"wrdata {table_filename} ac_mag_db ac_ph_deg",
            "quit 0",
            ".endc",
            ".end",
            "",
        ]
    )
    return bench, pin_in, pin_out, id_map


def build_paired_ac_benches(
    top_name: str,
    golden_spice: str,
    extracted_spice: str,
    *,
    pdk_root: str | None = None,
    corner: str = "tt",
    pdk: str | None = None,
    fallback_ports: Sequence[str] = (),
    input_port: str | None = None,
    output_port: str | None = None,
    f_start: str = "10meg",
    f_stop: str = "10g",
    pts_per_dec: int = 20,
    r_src: float = 50.0,
    r_load: float = 50.0,
    align_sky130_mos_defaults: bool = False,
) -> PairedAcBenches:
    g_tbl = f"{top_name}.golden.ac.dat"
    e_tbl = f"{top_name}.extracted.ac.dat"
    g_bench, pin_in, pin_out, id_map = build_ac_testbench(
        top_name,
        golden_spice,
        table_filename=g_tbl,
        pdk_root=pdk_root,
        corner=corner,
        pdk=pdk,
        fallback_ports=fallback_ports,
        input_port=input_port,
        output_port=output_port,
        f_start=f_start,
        f_stop=f_stop,
        pts_per_dec=pts_per_dec,
        r_src=r_src,
        r_load=r_load,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    e_bench, _, _, _ = build_ac_testbench(
        top_name,
        extracted_spice,
        table_filename=e_tbl,
        pdk_root=pdk_root,
        corner=corner,
        pdk=pdk,
        fallback_ports=fallback_ports,
        port_id_map=id_map,
        input_port=pin_in,
        output_port=pin_out,
        f_start=f_start,
        f_stop=f_stop,
        pts_per_dec=pts_per_dec,
        r_src=r_src,
        r_load=r_load,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    return PairedAcBenches(
        top_name=top_name,
        input_port=pin_in,
        output_port=pin_out,
        golden_bench=g_bench,
        extracted_bench=e_bench,
        golden_table=g_tbl,
        extracted_table=e_tbl,
    )


def parse_ngspice_ac_table(table_text: str) -> list[AcPoint]:
    """Parse ngspice `wrdata` 3-column (freq, mag_db, phase_deg) AC sweep output."""
    pts: list[AcPoint] = []
    for raw in table_text.splitlines():
        st = raw.strip()
        if not st or st.startswith(("*", "#")):
            continue
        cols = st.split()
        if len(cols) < 3:
            continue
        try:
            f, m, ph = float(cols[0]), float(cols[1]), float(cols[2])
        except ValueError:
            continue
        if math.isfinite(f) and math.isfinite(m) and math.isfinite(ph):
            pts.append(AcPoint(freq_hz=f, mag_db=m, phase_deg=ph))
    return pts


def compare_ac_parity(
    golden: Sequence[AcPoint],
    extracted: Sequence[AcPoint],
    *,
    max_mag_db: float = 0.05,
    max_phase_deg: float = 0.5,
) -> AcParityResult:
    """Compare Golden vs. Xschem-extracted AC magnitude (dB) and wrapped phase (deg)."""
    if not golden or not extracted:
        return AcParityResult(
            ok=False,
            compared_points=0,
            max_mag_db_err=0.0,
            max_phase_deg_err=0.0,
            mismatches=({"kind": "missing", "detail": "empty AC sweep table"},),
            summary="AC PARITY FAIL (empty AC table)",
        )
    if len(golden) != len(extracted):
        return AcParityResult(
            ok=False,
            compared_points=min(len(golden), len(extracted)),
            max_mag_db_err=0.0,
            max_phase_deg_err=0.0,
            mismatches=({"kind": "length", "golden": len(golden), "extracted": len(extracted)},),
            summary=f"AC PARITY FAIL (point count {len(golden)} != {len(extracted)})",
        )

    worst_mag = 0.0
    worst_ph = 0.0
    mismatches: list[dict[str, object]] = []
    for gp, ep in zip(golden, extracted, strict=True):
        dmag = abs(gp.mag_db - ep.mag_db)
        dph = _wrap_deg_diff(gp.phase_deg, ep.phase_deg)
        worst_mag = max(worst_mag, dmag)
        worst_ph = max(worst_ph, dph)
        if dmag > max_mag_db or dph > max_phase_deg:
            mismatches.append(
                {
                    "freq_hz": gp.freq_hz,
                    "dmag_db": dmag,
                    "dphase_deg": dph,
                    "golden_db": gp.mag_db,
                    "extracted_db": ep.mag_db,
                }
            )

    ok = not mismatches
    summary = (
        f"AC PARITY {'PASS' if ok else 'FAIL'} ({len(golden)} pts, "
        f"max_dMag={worst_mag:.4g}dB, max_dPhase={worst_ph:.4g}deg)"
    )
    return AcParityResult(
        ok=ok,
        compared_points=len(golden),
        max_mag_db_err=worst_mag,
        max_phase_deg_err=worst_ph,
        mismatches=tuple(mismatches[:10]),
        summary=summary,
    )
