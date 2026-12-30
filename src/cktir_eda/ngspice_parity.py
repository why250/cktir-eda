"""Paired Golden vs. Xschem-extracted ngspice DC .op numerical parity engine (Gate G5 Stage 1)."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

__all__ = [
    "OpMetrics",
    "OpParityMismatch",
    "OpParityResult",
    "PairedOpBenches",
    "align_sky130_xschem_mos_defaults",
    "build_op_testbench",
    "build_paired_op_benches",
    "compare_op_parity",
    "default_op_stimulus_voltage",
    "extract_subckt_ports",
    "normalize_spice_for_bench",
    "parse_ngspice_op_metrics",
    "sanitize_bench_id",
]

_FLOAT_RE = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_PRINT_LINE_RE = re.compile(
    rf"^\s*(?:(?P<kind>[vi])\((?P<name>[^)]+)\)|(?P<branch>[a-zA-Z_][a-zA-Z0-9_]*)#branch)\s*=\s*(?P<val>{_FLOAT_RE})\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class OpMetrics:
    """Parsed DC operating-point voltages and supply branch currents from an ngspice log."""

    voltages: dict[str, float] = field(default_factory=dict)
    currents: dict[str, float] = field(default_factory=dict)
    has_error: bool = False
    error_lines: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.voltages and not self.currents


@dataclass(frozen=True)
class OpParityMismatch:
    """Single voltage or current metric exceeding the Gate G5 parity threshold."""

    kind: str  # "voltage" | "current" | "missing" | "error"
    signal: str
    golden: float | None
    extracted: float | None
    abs_err: float | None = None
    rel_err: float | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "signal": self.signal,
            "golden": self.golden,
            "extracted": self.extracted,
            "abs_err": self.abs_err,
            "rel_err": self.rel_err,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class OpParityResult:
    """Structured result of comparing Golden SPICE vs. Xschem-extracted SPICE under DC .op."""

    ok: bool
    compared_voltages: int
    compared_currents: int
    max_v_err: float
    max_i_abs_err: float
    max_i_rel_err: float
    mismatches: tuple[OpParityMismatch, ...] = ()
    summary: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "compared_voltages": self.compared_voltages,
            "compared_currents": self.compared_currents,
            "max_v_err": self.max_v_err,
            "max_i_abs_err": self.max_i_abs_err,
            "max_i_rel_err": self.max_i_rel_err,
            "mismatches": [m.to_dict() for m in self.mismatches],
            "summary": self.summary,
        }


@dataclass(frozen=True)
class PairedOpBenches:
    """Matching Golden and Xschem-extracted DC .op testbenches keyed by canonical port names."""

    top_name: str
    golden_bench: str
    extracted_bench: str
    golden_ports: tuple[str, ...]
    extracted_ports: tuple[str, ...]
    port_id_map: dict[str, str]


def sanitize_bench_id(name: str) -> str:
    """Map an arbitrary SPICE port name (including bus brackets) to a safe ngspice identifier."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", name.strip().lower())
    if not cleaned:
        return "p"
    if cleaned[0].isdigit():
        cleaned = f"p_{cleaned}"
    return cleaned


def default_op_stimulus_voltage(port_name: str) -> float:
    """Return nominal SKY130 DC operating-point stimulus voltage for a top-level port."""
    low = port_name.strip().lower()
    if low in {"vss", "gnd", "0"} or low.startswith(("vss", "gnd")):
        return 0.0
    if low in {"vdd", "avdd", "dvdd"} or low.startswith(("vdd", "avdd", "dvdd")):
        return 1.8
    if any(tok in low for tok in ("vbias", "vcm", "ibias")):
        return 0.7
    return 0.9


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


def align_sky130_xschem_mos_defaults(spice_text: str) -> str:
    """Append missing Xschem sky130_fd_pr MOS default parasitics to a bench copy only.

    Matches the exact default expressions emitted by official SKY130 Xschem ``.sym`` files
    (``ad``, ``as``, ``pd``, ``ps``, ``nrd``, ``nrs``, ``sa=0``, ``sb=0``, ``sd=0``, ``mult=1``)
    so Golden vs. Xschem-extracted parity isolates schematic/extraction fidelity rather than
    hand-written SPICE vs. PDK symbol defaults. Existing parameters are never overwritten.
    """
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


def normalize_spice_for_bench(
    spice_text: str,
    *,
    align_sky130_mos_defaults: bool = False,
) -> str:
    """Strip conflicting .lib/.end directives and promote Xschem **.subckt wrappers."""
    lines_clean: list[str] = []
    for raw in spice_text.splitlines():
        st = raw.strip()
        low = st.lower()
        if low.startswith(".lib ") and "sky130.lib.spice" in low:
            continue
        if low == ".end":
            continue
        if low.startswith("**.subckt "):
            lines_clean.append(st[2:])
        elif low.startswith("**.ends"):
            lines_clean.append(st[2:])
        elif st.startswith("*+ "):
            lines_clean.append(st[1:])
        elif not st.startswith(("*", ".", "+", "$")) and _SKY130_SUBCKT_DEV_RE.match(raw):
            # SKY130 sky130_fd_pr__* MOS/res/cap devices are .subckt wrappers in sky130.lib.spice.
            lines_clean.append(_SKY130_SUBCKT_DEV_RE.sub(r"\1X\2", raw))
        else:
            lines_clean.append(raw)
    body = "\n".join(lines_clean)
    return align_sky130_xschem_mos_defaults(body) if align_sky130_mos_defaults else body


def extract_subckt_ports(spice_text: str, top_name: str) -> list[str]:
    """Extract ordered port names from the `.subckt <top_name>` (or `**.subckt`) header.

    Handles `+` / `*+` continuation lines and stops before `params:` or `key=value` defaults.
    """
    norm = normalize_spice_for_bench(spice_text)
    lines = norm.splitlines()
    target = top_name.strip().lower()
    i = 0
    while i < len(lines):
        st = lines[i].strip()
        if st.lower().startswith(".subckt "):
            joined = st
            j = i + 1
            while j < len(lines) and lines[j].lstrip().startswith("+"):
                joined += " " + lines[j].lstrip()[1:].strip()
                j += 1
            tokens = joined.split()
            if len(tokens) >= 2 and tokens[1].lower() == target:
                ports: list[str] = []
                for tok in tokens[2:]:
                    if tok.lower() == "params:" or "=" in tok:
                        break
                    ports.append(tok)
                return ports
            i = j
            continue
        i += 1
    return []


def build_op_testbench(
    top_name: str,
    spice_text: str,
    *,
    pdk_root: str | None = None,
    corner: str = "tt",
    fallback_ports: Sequence[str] = (),
    port_id_map: Mapping[str, str] | None = None,
    stimulus_overrides: Mapping[str, float] | None = None,
    extra_lines: Sequence[str] = (),
    align_sky130_mos_defaults: bool = False,
) -> tuple[str, list[str], dict[str, str]]:
    """Wrap a SPICE netlist in a deterministic DC .op testbench aligned by port name.

    Each top-level port is driven by a dedicated voltage source `v_drv_<id>` attached to a
    sanitized top-level node `n_<id>`. `Xdut` binds pins in the exact order declared by the
    netlist's own `.subckt <top_name>` header, making parity immune to top-level port reordering.
    """
    body = normalize_spice_for_bench(spice_text, align_sky130_mos_defaults=align_sky130_mos_defaults)
    header_ports = extract_subckt_ports(body, top_name)
    ports = header_ports if header_ports else list(fallback_ports)
    if not ports:
        raise ValueError(f"No ports found for top-level subcircuit '{top_name}'")

    id_map: dict[str, str] = {}
    used_ids: set[str] = set()
    for p in ports:
        key = p.lower()
        if port_id_map and key in port_id_map:
            pid = port_id_map[key]
        else:
            base = sanitize_bench_id(p)
            pid = base
            suffix = 2
            while pid in used_ids:
                pid = f"{base}_{suffix}"
                suffix += 1
        used_ids.add(pid)
        id_map[key] = pid

    overrides_low = {k.lower(): float(v) for k, v in (stimulus_overrides or {}).items()}
    drives: list[str] = []
    v_exprs: list[str] = []
    i_exprs: list[str] = []
    for p in sorted(ports, key=lambda x: x.lower()):
        pid = id_map[p.lower()]
        val = overrides_low.get(p.lower(), default_op_stimulus_voltage(p))
        drives.append(f"v_drv_{pid} n_{pid} 0 {val:g}")
        v_exprs.append(f"v(n_{pid})")
        i_exprs.append(f"i(v_drv_{pid})")

    xdut_nodes = " ".join(f"n_{id_map[p.lower()]}" for p in ports)
    header_lines = [f"* {top_name} paired DC OP parity testbench"]
    if pdk_root:
        header_lines.append(f".lib {pdk_root.rstrip('/')}/sky130A/libs.tech/ngspice/sky130.lib.spice {corner}")
    header_lines.extend(extra_lines)

    # Chunk print statements so ngspice never hits line-length limits on high-pin-count blocks.
    print_lines: list[str] = []
    all_exprs = [*v_exprs, *i_exprs]
    chunk_size = 8
    for idx in range(0, len(all_exprs), chunk_size):
        print_lines.append("print " + " ".join(all_exprs[idx : idx + chunk_size]))

    bench = "\n".join(
        [
            *header_lines,
            body,
            *drives,
            f"Xdut {xdut_nodes} {top_name}",
            ".control",
            "set noaskquit",
            "op",
            "echo CKTIR_OP_BEGIN",
            *print_lines,
            "echo CKTIR_OP_END",
            "quit 0",
            ".endc",
            ".end",
            "",
        ]
    )
    return bench, ports, id_map


def build_paired_op_benches(
    top_name: str,
    golden_spice: str,
    extracted_spice: str,
    *,
    pdk_root: str | None = None,
    corner: str = "tt",
    fallback_ports: Sequence[str] = (),
    stimulus_overrides: Mapping[str, float] | None = None,
    extra_lines: Sequence[str] = (),
    align_sky130_mos_defaults: bool = False,
) -> PairedOpBenches:
    """Build matched Golden and Xschem-extracted DC .op testbenches with shared signal IDs."""
    golden_bench, g_ports, id_map = build_op_testbench(
        top_name,
        golden_spice,
        pdk_root=pdk_root,
        corner=corner,
        fallback_ports=fallback_ports,
        stimulus_overrides=stimulus_overrides,
        extra_lines=extra_lines,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    extracted_bench, e_ports, _ = build_op_testbench(
        top_name,
        extracted_spice,
        pdk_root=pdk_root,
        corner=corner,
        fallback_ports=fallback_ports,
        port_id_map=id_map,
        stimulus_overrides=stimulus_overrides,
        extra_lines=extra_lines,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    return PairedOpBenches(
        top_name=top_name,
        golden_bench=golden_bench,
        extracted_bench=extracted_bench,
        golden_ports=tuple(g_ports),
        extracted_ports=tuple(e_ports),
        port_id_map=id_map,
    )


def parse_ngspice_op_metrics(log_text: str) -> OpMetrics:
    """Parse DC voltages and branch currents from ngspice batch stdout/log output."""
    voltages: dict[str, float] = {}
    currents: dict[str, float] = {}
    error_lines: list[str] = []

    for raw in log_text.splitlines():
        st = raw.strip()
        low = st.lower()
        if (
            low.startswith("error:")
            or "error:" in low
            or "simulation(s) aborted" in low
            or "doanalyses: iteration limit reached" in low
            or "couldn't find model" in low
        ):
            error_lines.append(st)
        m = _PRINT_LINE_RE.match(st)
        if not m:
            continue
        val = float(m.group("val"))
        if not math.isfinite(val):
            error_lines.append(f"non-finite value: {st}")
            continue
        if m.group("branch"):
            currents[m.group("branch").lower()] = val
        elif m.group("kind").lower() == "v":
            voltages[m.group("name").lower()] = val
        else:
            currents[m.group("name").lower()] = val

    return OpMetrics(
        voltages=voltages,
        currents=currents,
        has_error=bool(error_lines),
        error_lines=tuple(error_lines),
    )


def compare_op_parity(
    golden: OpMetrics,
    extracted: OpMetrics,
    *,
    max_v_err: float = 1e-3,
    max_i_rel: float = 1e-3,
    min_i_abs: float = 1e-8,
) -> OpParityResult:
    """Compare Golden vs. Xschem-extracted DC .op voltages and supply branch currents."""
    mismatches: list[OpParityMismatch] = []

    if golden.has_error:
        mismatches.append(
            OpParityMismatch("error", "golden", None, None, detail="; ".join(golden.error_lines[:3]))
        )
    if extracted.has_error:
        mismatches.append(
            OpParityMismatch("error", "extracted", None, None, detail="; ".join(extracted.error_lines[:3]))
        )
    if golden.is_empty:
        mismatches.append(OpParityMismatch("missing", "golden", None, None, detail="no OP metrics parsed"))
    if extracted.is_empty:
        mismatches.append(OpParityMismatch("missing", "extracted", None, None, detail="no OP metrics parsed"))

    all_v = sorted(set(golden.voltages) | set(extracted.voltages))
    all_i = sorted(set(golden.currents) | set(extracted.currents))

    worst_v = 0.0
    compared_v = 0
    for sig in all_v:
        gv = golden.voltages.get(sig)
        ev = extracted.voltages.get(sig)
        if gv is None or ev is None:
            mismatches.append(OpParityMismatch("missing", f"v({sig})", gv, ev, detail="signal missing on one side"))
            continue
        compared_v += 1
        err = abs(gv - ev)
        worst_v = max(worst_v, err)
        if err > max_v_err:
            mismatches.append(
                OpParityMismatch(
                    "voltage", f"v({sig})", gv, ev, abs_err=err, detail=f"|dV|={err:.4g} V > {max_v_err:.4g} V"
                )
            )

    worst_i_abs = 0.0
    worst_i_rel = 0.0
    compared_i = 0
    for sig in all_i:
        gi = golden.currents.get(sig)
        ei = extracted.currents.get(sig)
        if gi is None or ei is None:
            mismatches.append(OpParityMismatch("missing", f"i({sig})", gi, ei, detail="signal missing on one side"))
            continue
        compared_i += 1
        abs_err = abs(gi - ei)
        denom = max(abs(gi), abs(ei))
        rel_err = abs_err / denom if denom > min_i_abs else 0.0
        worst_i_abs = max(worst_i_abs, abs_err)
        worst_i_rel = max(worst_i_rel, rel_err)
        tol = max(min_i_abs, max_i_rel * denom)
        if abs_err > tol:
            mismatches.append(
                OpParityMismatch(
                    "current",
                    f"i({sig})",
                    gi,
                    ei,
                    abs_err=abs_err,
                    rel_err=rel_err,
                    detail=f"|dI|={abs_err:.4g} A (rel={rel_err:.4%}) > tol={tol:.4g} A",
                )
            )

    ok = (not mismatches) and (compared_v > 0 or compared_i > 0)
    if ok:
        summary = (
            f"OP PARITY PASS ({compared_v}V/{compared_i}I, "
            f"max_dV={worst_v:.3g}V, max_dI_rel={worst_i_rel:.3%})"
        )
    else:
        summary = f"OP PARITY FAIL ({len(mismatches)} mismatch(es), max_dV={worst_v:.3g}V, max_dI_rel={worst_i_rel:.3%})"

    return OpParityResult(
        ok=ok,
        compared_voltages=compared_v,
        compared_currents=compared_i,
        max_v_err=worst_v,
        max_i_abs_err=worst_i_abs,
        max_i_rel_err=worst_i_rel,
        mismatches=tuple(mismatches),
        summary=summary,
    )
