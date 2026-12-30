"""Metric extraction and parity comparison for real serdes_sky130 business-spec testbenches."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from .ngspice_parity import sanitize_bench_id

__all__ = [
    "compare_business_metrics",
    "parse_business_metrics",
]


def _corner_vdd(corner: str) -> float:
    c = corner.strip().lower()
    if c.startswith("ss"):
        return 1.65
    if c.startswith("ff"):
        return 1.95
    return 1.80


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
    vdd = _corner_vdd(corner)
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
        out = {
            "gain_lf_db": lf,
            "gain_2p5g_db": g2p5,
            "peaking_db": max(gains) - lf,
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
            exp = expected[idx] if idx < len(expected) else bit
            if idx < len(expected) and bit == exp:
                correct += 1
            # Skip edge 0 (unreset DC saddle-point startup) and require expected polarity
            # so latched previous bits never trigger a false ~0 ps clk->q reading.
            if idx == 0:
                continue
            sign = 1.0 if exp == 1 else -1.0
            for k in range(len(t)):
                if t[k] > tr and sign * (qp[k] - qn[k]) >= 0.5 * vdd:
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
