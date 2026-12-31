#!/usr/bin/env python3
"""Reusable live IHP SG13G2 G4 parity verifier for V1 TinyWhisper (Tier A IR + Tier B Raw).

Intended to run inside ``docker.io/hpretl/iic-osic-tools:latest`` (with ``ngspice-47``
and ``ihp-sg13g2`` PDK models mounted at ``$PDK_ROOT``).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
from pathlib import Path

CORNERS: dict[str, tuple[str, str, str, float, int]] = {
    "tt": ("mos_tt", "res_typ", "cap_typ", 1.2, 27),
    "ss": ("mos_ss", "res_wcs", "cap_wcs", 1.08, 125),
    "ff": ("mos_ff", "res_bcs", "cap_bcs", 1.32, -40),
    "sf": ("mos_sf", "res_typ", "cap_typ", 1.2, 27),
    "fs": ("mos_fs", "res_typ", "cap_typ", 1.2, 27),
}


def _extract_body(text: str, name: str) -> tuple[list[str], str]:
    out: list[str] = []
    skip = False
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("**** begin user architecture code"):
            skip = True
            continue
        if s.startswith("**** end user architecture code"):
            skip = False
            continue
        if skip or s.lower() == ".end" or s.lower().startswith(".global "):
            continue
        if s.startswith("**.subckt ") or s.startswith("**.ends"):
            out.append(s[2:])
        else:
            out.append(ln)
    body = "\n".join(out) + "\n"
    m = re.search(rf"^\s*\.subckt\s+{re.escape(name)}\s+(.+)$", body, re.I | re.M)
    if not m:
        raise ValueError(f"Missing .subckt {name}")
    return m.group(1).split(), body


def _bind_xdut(name: str, ports: list[str], net_map: dict[str, str]) -> str:
    lm = {k.lower(): v for k, v in net_map.items()}
    return f"Xdut {' '.join(lm[p.lower()] for p in ports)} {name}"


def _parse_kv(log: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for ln in log.splitlines():
        m = re.match(r"^\s*([a-zA-Z0-9_().!#]+)\s*=\s*([+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)", ln)
        if m:
            out[m.group(1).lower()] = float(m.group(2))
    return out


def _parse_ac(path: Path) -> list[tuple[float, float, float]]:
    rows: list[tuple[float, float, float]] = []
    for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = ln.split()
        if len(parts) >= 3:
            try:
                rows.append((float(parts[0]), float(parts[1]), float(parts[2])))
            except ValueError:
                pass
    return rows


def run_pair(
    mod: str,
    tier: str,
    golden_path: Path,
    ext_path: Path,
    corner: str,
    work_dir: Path,
    pdk_models: str,
) -> dict[str, object]:
    mlv, res, cap, vdd, temp = CORNERS[corner]
    g_ports, g_body = _extract_body(golden_path.read_text(encoding="utf-8"), mod)
    e_ports, e_body = _extract_body(ext_path.read_text(encoding="utf-8"), mod)
    hdr = "\n".join([
        f".lib {pdk_models}/cornerMOSlv.lib {mlv}",
        f".lib {pdk_models}/cornerRES.lib {res}",
        f".lib {pdk_models}/cornerCAP.lib {cap}",
        f".temp {temp}",
        ".options rshunt=1e12 reltol=1e-4",
    ])
    if mod == "iqmod_mixer":
        nmap = {
            "vdd": "vdd", "vss": "0",
            "vinp_if": "vifp", "vinn_if": "vifn",
            "voutp_rf": "vrfp", "voutn_rf": "vrfn",
            "vinp_lo": "vlop", "vinn_lo": "vlon",
        }
        mode = "op"
        base_stim = [
            f"Vdd vdd 0 DC {vdd}",
            f"Vifp vifp 0 DC {vdd / 2 + 0.1:.4f}",
            f"Vifn vifn 0 DC {vdd / 2 - 0.1:.4f}",
            f"Vlop vlop 0 DC {vdd}",
            "Vlon vlon 0 DC 0",
            "Rlp vrfp 0 1k",
            "Rln vrfn 0 1k",
            ".control",
            "op",
            "echo VRFP=$&v(vrfp)",
            "echo VRFN=$&v(vrfn)",
            "echo IDD=$&i(vdd)",
            "quit 0",
            ".endc",
        ]
    else:
        nmap = {
            "vdd": "vdd", "vss": "0",
            "vinp": "vinp", "vinn": "vinn",
            "voutp": "voutp", "voutn": "voutn",
            "di_filter_en": "en",
        }
        mode = "ac"
        base_stim = []

    sides: dict[str, tuple[int, dict[str, float]]] = {}
    for side, ports, body in (("golden", g_ports, g_body), ("ext", e_ports, e_body)):
        if mode == "ac":
            ac_dat = work_dir / f"{mod}_{tier}_{side}_{corner}_ac.dat"
            stim = [
                f"Vdd vdd 0 DC {vdd}",
                f"Ven en 0 DC {vdd}",
                f"Vinp vinp 0 DC {vdd / 2:.4f} AC 0.5",
                f"Vinn vinn 0 DC {vdd / 2:.4f} AC -0.5",
                "Rlp voutp 0 100k",
                "Rln voutn 0 100k",
                ".control",
                "op",
                "echo VOUTP_OP=$&v(voutp)",
                "echo VOUTN_OP=$&v(voutn)",
                "echo IDD_OP=$&i(vdd)",
                "ac dec 20 100 100Meg",
                "let mag_diff = vdb(voutp,voutn)",
                "meas ac dc_gain find mag_diff at=100",
                "meas ac fc_3db when mag_diff=-3 fall=1",
                f"wrdata {ac_dat} vdb(voutp,voutn) vp(voutp,voutn)",
                "quit 0",
                ".endc",
            ]
        else:
            stim = base_stim
        tb = work_dir / f"{mod}_{tier}_{side}_{corner}.sp"
        tb.write_text("\n".join([f"* {mod} {tier} {side} {corner}", hdr, body, _bind_xdut(mod, ports, nmap), *stim, ".end", ""]), encoding="utf-8")
        proc = subprocess.run(["ngspice", "-b", str(tb)], capture_output=True, text=True, timeout=120, check=False)
        log = proc.stdout + "\n" + proc.stderr
        (work_dir / f"{mod}_{tier}_{side}_{corner}.log").write_text(log, encoding="utf-8")
        sides[side] = (proc.returncode, _parse_kv(log))

    rc_g, kv_g = sides["golden"]
    rc_e, kv_e = sides["ext"]
    ok = rc_g == 0 and rc_e == 0
    max_dv, max_di_pct = 0.0, 0.0
    rec: dict[str, object] = {"module": mod, "tier": tier, "corner": corner, "mode": mode, "rc_golden": rc_g, "rc_ext": rc_e}
    for k in sorted(set(kv_g) & set(kv_e)):
        vg, ve = kv_g[k], kv_e[k]
        if "idd" in k:
            rel_pct = abs(vg - ve) / max(abs(vg), 1e-8) * 100.0
            max_di_pct = max(max_di_pct, rel_pct)
            ok = ok and rel_pct <= 0.1
        elif k in ("dc_gain", "fc_3db"):
            rec[f"{k}_golden"] = vg
            rec[f"{k}_ext"] = ve
        else:
            dv = abs(vg - ve)
            max_dv = max(max_dv, dv)
            ok = ok and dv <= 0.001
    rec["max_dv_v"] = max_dv
    rec["max_di_pct"] = max_di_pct
    if mode == "ac":
        ag = _parse_ac(work_dir / f"{mod}_{tier}_golden_{corner}_ac.dat")
        ae = _parse_ac(work_dir / f"{mod}_{tier}_ext_{corner}_ac.dat")
        if ag and len(ag) == len(ae):
            dmag = max(abs(a[1] - b[1]) for a, b in zip(ag, ae, strict=True))
            dph = max(abs(math.degrees(a[2] - b[2])) for a, b in zip(ag, ae, strict=True))
            ok = ok and dmag <= 0.05 and dph <= 0.5
            rec["ac_pts"] = len(ag)
            rec["max_dmag_db"] = dmag
            rec["max_dphase_deg"] = dph
        else:
            ok = False
            rec["ac_len_mismatch"] = f"{len(ag)} vs {len(ae)}"
    rec["pass"] = ok
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work-root", type=Path, required=True)
    ap.add_argument("--corners", default="tt,ss,ff,sf,fs")
    ap.add_argument("--report-json", type=Path, required=True)
    ap.add_argument("--pdk-root", default=os.environ.get("PDK_ROOT", "/foss/pdks"))
    args = ap.parse_args()

    corner_list = [c.strip() for c in args.corners.split(",") if c.strip()]
    pdk_models = f"{args.pdk_root.rstrip('/')}/ihp-sg13g2/libs.tech/ngspice/models"
    sim_dir = args.work_root / "sim"
    sim_dir.mkdir(parents=True, exist_ok=True)

    pairs: list[dict[str, object]] = []
    for mod in ("iqmod_mixer", "iqmod_mfb_lpf"):
        ext_p = args.work_root / "work" / mod / f"{mod}.xschem.spice"
        for tier, g_path in (
            ("tier_a_ir", args.work_root / "ir_golden" / f"{mod}.ir.spice"),
            ("tier_b_raw", args.work_root / "raw" / f"{mod}_magic.spice"),
        ):
            for c in corner_list:
                r = run_pair(mod, tier, g_path, ext_p, c, sim_dir, pdk_models)
                pairs.append(r)
                extra = ""
                if r["mode"] == "ac":
                    extra = f" dMag={r.get('max_dmag_db', -1):.2e}dB dPh={r.get('max_dphase_deg', -1):.2e}deg fc={r.get('fc_3db_ext', 0) / 1e3:.1f}kHz"
                print(f"{mod:14s} {tier:10s} [{c}] {'PASS' if r['pass'] else 'FAIL'} | dV={r['max_dv_v']:.2e}V dI={r['max_di_pct']:.4f}%{extra}")

    passed = sum(1 for r in pairs if r["pass"])
    report = {"total": len(pairs), "passed": passed, "all_pass": passed == len(pairs), "g4_parity": pairs}
    args.report_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(0 if report["all_pass"] else 1)


if __name__ == "__main__":
    main()
