#!/usr/bin/env python3
"""Live Phase 1 Gate G4/G5 verifier: real `xschem -n -s -q` extraction (1-WL SVS) & `ngspice-47` OP parity on serdes_sky130.

Runs natively when `xschem` / `ngspice` are on PATH, or inside `docker.io/hpretl/iic-osic-tools:latest`
(via `docker` or `podman`, optionally over `CKTIR_OPEN_EDA_SSH` using tar-over-SSH staging so Windows
hosts can run Linux containers seamlessly). Zero private hostnames or credentials.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import replace as _dc_replace
from pathlib import Path
from typing import NamedTuple

from cktir.import_spice import import_spice_file
from cktir.model import Design
from cktir.parser import load_design
from cktir.svs import check_svs

from cktir_eda.backend_xschem import XschemBackend, verify_xschem_extraction
from cktir_eda.fidelity_types import FidelityMetrics
from cktir_eda.icproj_geometry import load_icproj_geometry_plans
from cktir_eda.ngspice_dynamic_parity import (
    build_paired_ac_benches,
    build_paired_tran_benches,
    compare_ac_parity,
    compare_tran_parity,
    measure_tran_waveform,
    parse_ngspice_ac_table,
    parse_ngspice_tran_table,
    select_parity_tier,
)
from cktir_eda.ngspice_parity import (
    build_op_testbench,
    build_paired_op_benches,
    compare_op_parity,
    parse_ngspice_op_metrics,
)
from cktir_eda.xschem_extract import _norm_design_for_xschem_svs
from cktir_eda.xschem_fidelity import XSCHEM_FIDELITY_SCALE, render_xschem_fidelity_sch
from cktir_eda.xschem_readability import (
    aggregate_fidelity_metrics,
    analyze_xschem_project,
    analyze_xschem_sheet,
    check_readability_thresholds,
)
from cktir_eda.xschem_sym import render_xschem_sym
from cktir_eda.xschem_sym_upstream import extract_subcircuit_symbol_geometry

DEFAULT_IMAGE = "docker.io/hpretl/iic-osic-tools:latest"
_COMMON_LIBS: tuple[str, ...] = (
    "analog/common/devices/spice/sky130_primitives.spice",
    "analog/common/devices/spice/sky130_pfet_lvt.spice",
    "analog/common/devices/spice/cmos_logic.spice",
    "analog/common/devices/spice/cmos_dff_reset.spice",
)


class SerdesTaskSpec(NamedTuple):
    block: str
    spice_path: str
    top_module: str
    lib_paths: tuple[str, ...] = ()


SERDES_TASKS: tuple[SerdesTaskSpec, ...] = (
    SerdesTaskSpec("lc_vco_5g", "analog/pll/vco_5g/spice/lc_5g_div2_oct_pdk.spice", "vco5g_lc_div2_oct_pdk"),
    SerdesTaskSpec("sspd_5g", "analog/pll/sspd/spice/sspd_5g_pdk.spice", "sspd_5g_pdk"),
    SerdesTaskSpec("div_ab_5g", "analog/pll/divider/spice/pll_div_ab_5g_v2.spice", "pll_div_ab_5g_v2"),
    SerdesTaskSpec("pfd_5g", "analog/pll/pfd/spice/pfd_sc_prog.spice", "pfd_5g_prog_pdk"),
    SerdesTaskSpec("cp_v5", "analog/pll/cp/spice/charge_pump_steer_v5_prog.spice", "cp_5g_prog_pdk"),
    SerdesTaskSpec("lf_5g", "analog/pll/loop_filter/spice/passive_rc_5g_prog.spice", "lf_5g_prog_pdk"),
    SerdesTaskSpec("ctle_5g", "analog/rx/cmos_rx/spice/rx_ctle_shunt_5g_pdk.spice", "serdes_rx_ctle_shunt_5g_w3_pdk"),
    SerdesTaskSpec("pi_v4_5g", "analog/rx/cmos_rx/spice/rx_pi_4ph_iq_5g_v4.spice", "serdes_rx_pi_4ph_iq_8ph"),
    SerdesTaskSpec("slicer_5g", "analog/rx/cmos_rx/spice/rx_dt_sampler_5g.spice", "serdes_rx_dt_slicer_5g"),
    SerdesTaskSpec(
        "ldo_hv18",
        "analog/ldo/spice/pll_supply_hv18_v2_cur.spice",
        "serdes_pll_supply_hv18_v2_cur_probe",
        ("analog/ldo/spice/ldo_v2_passives.spice", "analog/ldo/spice/ldo_hv18_core_v2.spice"),
    ),
    SerdesTaskSpec("tcoil_5g", "analog/io/hs_5g/spice/hs_tcoil_m5m4_em.spice", "hs_tcoil_m5m4_em"),
    SerdesTaskSpec("hs_esd_5g", "analog/io/hs_5g/spice/hs_io_esd_5g.spice", "hbm_source_2kv"),
)
DEFAULT_SERDES_BLOCKS: tuple[str, ...] = tuple(t.block for t in SERDES_TASKS)
DEFAULT_SIM_BLOCKS: tuple[str, ...] = ("ctle_5g", "slicer_5g", "cp_v5")
_TASK_BY_NAME: dict[str, SerdesTaskSpec] = {t.block.lower(): t for t in SERDES_TASKS}
_TASK_BY_NAME.update({f"sky130_serdes_{t.block}".lower(): t for t in SERDES_TASKS})
_EXTRA_SUBMODULE_TASKS: tuple[SerdesTaskSpec, ...] = (
    SerdesTaskSpec("div2_quad_5g", "analog/pll/vco_5g/spice/lc_5g_div2_oct_pdk.spice", "vco5g_oct_div2_quad"),
)
_TASK_BY_NAME.update({t.block.lower(): t for t in _EXTRA_SUBMODULE_TASKS})
_GEOM_BLOCK_ALIAS: dict[str, str] = {"div2_quad_5g": "lc_vco_5g"}


_SSH_BASE_OPTS: tuple[str, ...] = (
    "-T",
    "-o",
    "BatchMode=yes",
    "-o",
    "ServerAliveInterval=15",
    "-o",
    "ServerAliveCountMax=4",
)


def build_container_cmd(
    work_dir: Path | str,
    inner_bash: str,
    *,
    runtime: str = "podman",
    image: str = DEFAULT_IMAGE,
    ssh_target: str | None = None,
    pdk_root: str = "/foss/pdks",
    use_stdin: bool = False,
) -> list[str]:
    """Build parameterized container (or SSH-wrapped container) command for iic-osic-tools."""
    mount_src = work_dir if isinstance(work_dir, str) else str(work_dir.resolve())
    base = [
        runtime,
        "run",
        *(["-i"] if use_stdin else []),
        "--rm",
        *(["--security-opt", "label=disable", "--userns=keep-id"] if runtime == "podman" else []),
        "-e",
        f"PDK_ROOT={pdk_root}",
        "-v",
        f"{mount_src}:/work",
        "--workdir",
        "/work",
        image,
        "--skip",
        "bash",
        *([] if use_stdin else ["-lc", inner_bash]),
    ]
    if ssh_target:
        return ["ssh", *_SSH_BASE_OPTS, ssh_target, " ".join(shlex.quote(tok) for tok in base)]
    return base


def _run_in_eda_env(
    proj_dir: Path,
    bash_script: str,
    *,
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
    pull_files: tuple[str, ...] = (),
    remote_dir: str | None = None,
    keep_remote: bool = False,
) -> subprocess.CompletedProcess[bytes]:
    script_bytes = (bash_script.replace("\r\n", "\n").rstrip("\n") + "\n").encode("utf-8")
    if runtime == "native":
        env = os.environ.copy()
        env.pop("BASH_ENV", None)
        env.setdefault("PDK_ROOT", pdk_root)
        return subprocess.run(["bash"], input=script_bytes, cwd=proj_dir, env=env, capture_output=True, check=False)

    if not ssh_target:
        if runtime == "docker":
            try:
                proj_dir.chmod(0o777)
                for child in proj_dir.rglob("*"):
                    child.chmod(0o777 if child.is_dir() else 0o666)
            except OSError:
                pass
        if runtime == "docker":
            wrapped = (
                bash_script.replace("\r\n", "\n").rstrip("\n")
                + "\n_cktir_rc=$?\nchmod -R a+rwX /work 2>/dev/null || true\nexit $_cktir_rc\n"
            )
            script_bytes = wrapped.encode("utf-8")
        cmd = build_container_cmd(proj_dir, "", runtime=runtime, image=image, pdk_root=pdk_root, use_stdin=True)
        return subprocess.run(cmd, input=script_bytes, capture_output=True, check=False)

    rdir = remote_dir or f"/tmp/cktir_g4_{proj_dir.parent.name}_{proj_dir.name}"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for p in sorted(proj_dir.iterdir()):
            if p.is_file():
                tf.add(p, arcname=p.name)
    stage_cmd = f"rm -rf {shlex.quote(rdir)} && mkdir -p {shlex.quote(rdir)} && tar -xzf - -C {shlex.quote(rdir)}"
    subprocess.run(["ssh", *_SSH_BASE_OPTS, ssh_target, stage_cmd], input=buf.getvalue(), check=True, capture_output=True)

    cmd = build_container_cmd(rdir, "", runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root, use_stdin=True)
    res = subprocess.run(cmd, input=script_bytes, capture_output=True, check=False)

    if pull_files:
        existing_expr = " ".join(shlex.quote(f) for f in pull_files)
        pull_script = f"cd {shlex.quote(rdir)} && tar -czf - --ignore-failed-read {existing_expr} 2>/dev/null || true"
        pulled = subprocess.run(["ssh", *_SSH_BASE_OPTS, ssh_target, pull_script], capture_output=True, check=False)
        if pulled.stdout:
            try:
                with tarfile.open(fileobj=io.BytesIO(pulled.stdout), mode="r:gz") as tf:
                    for member in tf.getmembers():
                        if member.isfile():
                            fobj = tf.extractfile(member)
                            if fobj is not None:
                                (proj_dir / Path(member.name).name).write_bytes(fobj.read())
            except tarfile.TarError:
                pass
        if pulled.returncode != 0 and res.returncode == 0:
            res = subprocess.CompletedProcess(
                res.args,
                pulled.returncode,
                res.stdout,
                res.stderr + b"\n[pull] " + pulled.stderr,
            )
    if not keep_remote:
        subprocess.run(["ssh", *_SSH_BASE_OPTS, ssh_target, f"rm -rf {shlex.quote(rdir)}"], capture_output=True, check=False)
    return res


def _discover_tasks(serdes_repo: Path, requested: list[str]) -> list[tuple[str, Path, str | None, tuple[str, ...]]]:
    if requested == ["all"] and all((serdes_repo / t.spice_path).is_file() for t in SERDES_TASKS):
        return [(t.block, serdes_repo / t.spice_path, t.top_module, t.lib_paths) for t in SERDES_TASKS]
    matched: list[tuple[str, Path, str | None, tuple[str, ...]]] = []
    if requested != ["all"]:
        for req in requested:
            spec = _TASK_BY_NAME.get(req.lower())
            if spec is not None and (serdes_repo / spec.spice_path).is_file():
                matched.append((spec.block, serdes_repo / spec.spice_path, spec.top_module, spec.lib_paths))
        if len(matched) == len(requested):
            return matched

    candidates = sorted(
        p for p in serdes_repo.rglob("*")
        if p.is_file() and p.suffix.lower() in {".spice", ".sp", ".cir", ".ckt"} and ".git" not in p.parts
    )
    by_stem = {p.stem.lower(): p for p in candidates}
    if requested == ["all"]:
        return [(p.stem, p, None, ()) for p in candidates[:12]]
    return [(b, by_stem[b.lower()], None, ()) for b in requested if b.lower() in by_stem]


def _compile_flow_geometry(design: Design) -> dict[str, object] | None:
    try:
        from cktir_flow import FlowSchematicCompiler
    except ImportError:
        return None
    compiler = FlowSchematicCompiler()
    plans: dict[str, object] = {}
    for mname, mod in design.modules.items():
        try:
            plans[mname] = compiler.compile_geometry(mod, use_cktir_semantics=True)
        except Exception:
            continue
    return plans or None


def _build_ngspice_op_bench(design: Design, ext_spice_text: str, pdk_root: str) -> str:
    """Wrap an extracted Xschem SKY130 netlist in a nominal DC OP testbench for ngspice."""
    bench, _, _ = build_op_testbench(
        design.root.name,
        ext_spice_text,
        pdk_root=pdk_root,
        fallback_ports=list(design.root.ports.keys()),
    )
    return bench


def _attach_runner_diag(
    out: dict[str, object],
    res: subprocess.CompletedProcess[bytes],
    expected_paths: tuple[Path, ...],
) -> None:
    """Attach runner exit code and stderr tail when expected simulation outputs are missing."""
    missing = [p.name for p in expected_paths if not p.exists()]
    if not missing and res.returncode == 0:
        return
    stderr_tail = res.stderr.decode("utf-8", errors="replace").strip()[-500:]
    out["runner_returncode"] = res.returncode
    if missing:
        out["missing_outputs"] = missing
    if stderr_tail:
        out["runner_stderr_tail"] = stderr_tail
    if not out.get("ok") and missing and res.returncode != 0:
        base_summary = str(out.get("summary") or "").strip()
        out["summary"] = f"{base_summary} (runner rc={res.returncode})" if base_summary else f"runner rc={res.returncode}"


def _run_paired_ngspice_op(
    proj_dir: Path,
    top_name: str,
    design: Design,
    ext_net: Path,
    *,
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
    remote_dir: str | None,
    corner: str = "tt",
    golden_net_override: Path | None = None,
    golden_mode: str = "ir",
    align_sky130_mos_defaults: bool = False,
) -> tuple[bool, dict[str, object]]:
    """Run paired Golden SPICE vs. Xschem-extracted SPICE DC .op parity via ngspice."""
    golden_net = golden_net_override if golden_net_override is not None else (proj_dir / f"{top_name}.spice")
    if not golden_net.exists():
        return False, {"ok": False, "summary": f"missing golden netlist: {golden_net.name}", "mismatches": []}
    paired = build_paired_op_benches(
        top_name,
        golden_net.read_text(encoding="utf-8"),
        ext_net.read_text(encoding="utf-8"),
        pdk_root=pdk_root,
        corner=corner,
        fallback_ports=list(design.root.ports.keys()),
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    g_tb, e_tb = f"{top_name}.golden.op_tb.sp", f"{top_name}.extracted.op_tb.sp"
    g_log, e_log = f"{top_name}.golden.ngspice.log", f"{top_name}.extracted.ngspice.log"
    (proj_dir / g_tb).write_text(paired.golden_bench, encoding="utf-8")
    (proj_dir / e_tb).write_text(paired.extracted_bench, encoding="utf-8")

    # Override container default SPICE_USERINIT_DIR (which may point to a different PDK like ihp-sg13g2).
    sim_cmd = (
        f"export SPICE_USERINIT_DIR={shlex.quote(pdk_root.rstrip('/') + '/sky130A/libs.tech/ngspice')}\n"
        f"ngspice -b -o {shlex.quote(g_log)} {shlex.quote(g_tb)} || true\n"
        f"ngspice -b -o {shlex.quote(e_log)} {shlex.quote(e_tb)} || true"
    )
    run_res = _run_in_eda_env(
        proj_dir,
        sim_cmd,
        runtime=runtime,
        image=image,
        ssh_target=ssh_target,
        pdk_root=pdk_root,
        pull_files=(g_log, e_log),
        remote_dir=f"{remote_dir}_sim" if remote_dir else None,
        keep_remote=False,
    )
    g_txt = (proj_dir / g_log).read_text(encoding="utf-8", errors="replace") if (proj_dir / g_log).exists() else ""
    e_txt = (proj_dir / e_log).read_text(encoding="utf-8", errors="replace") if (proj_dir / e_log).exists() else ""
    res = compare_op_parity(parse_ngspice_op_metrics(g_txt), parse_ngspice_op_metrics(e_txt))
    out = res.to_dict()
    out["golden_mode"] = golden_mode
    out["sky130_mos_defaults_aligned"] = align_sky130_mos_defaults
    _attach_runner_diag(out, run_res, (proj_dir / g_log, proj_dir / e_log))
    return res.ok, out


def _run_paired_ngspice_ac(
    proj_dir: Path,
    top_name: str,
    design: Design,
    ext_net: Path,
    *,
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
    remote_dir: str | None,
    corner: str = "tt",
    golden_net_override: Path | None = None,
    golden_mode: str = "ir",
    align_sky130_mos_defaults: bool = False,
) -> tuple[bool, dict[str, object]]:
    """Run paired Golden SPICE vs. Xschem-extracted SPICE AC frequency-sweep parity via ngspice."""
    golden_net = golden_net_override if golden_net_override is not None else (proj_dir / f"{top_name}.spice")
    if not golden_net.exists():
        return False, {"tier": "ac", "ok": False, "summary": f"missing golden netlist: {golden_net.name}", "mismatches": []}
    paired = build_paired_ac_benches(
        top_name,
        golden_net.read_text(encoding="utf-8"),
        ext_net.read_text(encoding="utf-8"),
        pdk_root=pdk_root,
        corner=corner,
        fallback_ports=list(design.root.ports.keys()),
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    g_tb, e_tb = f"{top_name}.golden.ac_tb.sp", f"{top_name}.extracted.ac_tb.sp"
    g_log, e_log = f"{top_name}.golden.ac.log", f"{top_name}.extracted.ac.log"
    (proj_dir / g_tb).write_text(paired.golden_bench, encoding="utf-8")
    (proj_dir / e_tb).write_text(paired.extracted_bench, encoding="utf-8")

    sim_cmd = (
        f"export SPICE_USERINIT_DIR={shlex.quote(pdk_root.rstrip('/') + '/sky130A/libs.tech/ngspice')}\n"
        f"ngspice -b -o {shlex.quote(g_log)} {shlex.quote(g_tb)} || true\n"
        f"ngspice -b -o {shlex.quote(e_log)} {shlex.quote(e_tb)} || true"
    )
    run_res = _run_in_eda_env(
        proj_dir,
        sim_cmd,
        runtime=runtime,
        image=image,
        ssh_target=ssh_target,
        pdk_root=pdk_root,
        pull_files=(g_log, e_log, paired.golden_table, paired.extracted_table),
        remote_dir=f"{remote_dir}_ac" if remote_dir else None,
        keep_remote=False,
    )
    g_dat = (proj_dir / paired.golden_table).read_text(encoding="utf-8", errors="replace") if (proj_dir / paired.golden_table).exists() else ""
    e_dat = (proj_dir / paired.extracted_table).read_text(encoding="utf-8", errors="replace") if (proj_dir / paired.extracted_table).exists() else ""
    res = compare_ac_parity(parse_ngspice_ac_table(g_dat), parse_ngspice_ac_table(e_dat))
    out = res.to_dict()
    out["input_port"] = paired.input_port
    out["output_port"] = paired.output_port
    out["golden_mode"] = golden_mode
    out["sky130_mos_defaults_aligned"] = align_sky130_mos_defaults
    _attach_runner_diag(out, run_res, (proj_dir / paired.golden_table, proj_dir / paired.extracted_table))
    return res.ok, out


def _run_paired_ngspice_tran_once(
    proj_dir: Path,
    top_name: str,
    design: Design,
    ext_net: Path,
    *,
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
    remote_dir: str | None,
    corner: str = "tt",
    subckt_param_overrides: dict[str, dict[str, str]] | None = None,
    tag: str = "tran",
    golden_net_override: Path | None = None,
    golden_mode: str = "ir",
    align_sky130_mos_defaults: bool = False,
) -> tuple[bool, dict[str, object]]:
    """Run one paired Golden vs. Xschem-extracted transient waveform parity pass via ngspice."""
    golden_net = golden_net_override if golden_net_override is not None else (proj_dir / f"{top_name}.spice")
    if not golden_net.exists():
        return False, {"tier": "tran", "ok": False, "summary": f"missing golden netlist: {golden_net.name}", "mismatches": []}
    paired = build_paired_tran_benches(
        top_name,
        golden_net.read_text(encoding="utf-8"),
        ext_net.read_text(encoding="utf-8"),
        pdk_root=pdk_root,
        corner=corner,
        fallback_ports=list(design.root.ports.keys()),
        subckt_param_overrides=subckt_param_overrides,
        tag=tag,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    g_tb, e_tb = f"{top_name}.golden.{tag}_tb.sp", f"{top_name}.extracted.{tag}_tb.sp"
    g_log, e_log = f"{top_name}.golden.{tag}.log", f"{top_name}.extracted.{tag}.log"
    (proj_dir / g_tb).write_text(paired.golden_bench, encoding="utf-8")
    (proj_dir / e_tb).write_text(paired.extracted_bench, encoding="utf-8")

    sim_cmd = (
        f"export SPICE_USERINIT_DIR={shlex.quote(pdk_root.rstrip('/') + '/sky130A/libs.tech/ngspice')}\n"
        f"ngspice -b -o {shlex.quote(g_log)} {shlex.quote(g_tb)} || true\n"
        f"ngspice -b -o {shlex.quote(e_log)} {shlex.quote(e_tb)} || true"
    )
    run_res = _run_in_eda_env(
        proj_dir,
        sim_cmd,
        runtime=runtime,
        image=image,
        ssh_target=ssh_target,
        pdk_root=pdk_root,
        pull_files=(g_log, e_log, paired.golden_table, paired.extracted_table),
        remote_dir=f"{remote_dir}_{tag}" if remote_dir else None,
        keep_remote=False,
    )
    g_dat = (proj_dir / paired.golden_table).read_text(encoding="utf-8", errors="replace") if (proj_dir / paired.golden_table).exists() else ""
    e_dat = (proj_dir / paired.extracted_table).read_text(encoding="utf-8", errors="replace") if (proj_dir / paired.extracted_table).exists() else ""
    g_t, g_ser = parse_ngspice_tran_table(g_dat, paired.output_ports)
    e_t, e_ser = parse_ngspice_tran_table(e_dat, paired.output_ports)
    g_metrics = {s: measure_tran_waveform(g_t, g_ser[s], signal=s) for s in paired.output_ports if g_ser[s]}
    e_metrics = {s: measure_tran_waveform(e_t, e_ser[s], signal=s) for s in paired.output_ports if e_ser[s]}
    res = compare_tran_parity(g_metrics, e_metrics)
    out = res.to_dict()
    out["clock_ports"] = list(paired.clock_ports)
    out["output_ports"] = list(paired.output_ports)
    out["golden_mode"] = golden_mode
    out["sky130_mos_defaults_aligned"] = align_sky130_mos_defaults
    _attach_runner_diag(out, run_res, (proj_dir / paired.golden_table, proj_dir / paired.extracted_table))
    return res.ok, out


def _run_paired_ngspice_parity(
    block_name: str,
    proj_dir: Path,
    top_name: str,
    design: Design,
    ext_net: Path,
    *,
    sim_tier: str = "auto",
    corner: str = "tt",
    runtime: str,
    image: str,
    ssh_target: str | None,
    pdk_root: str,
    remote_dir: str | None,
    golden_net_override: Path | None = None,
    golden_mode: str = "ir",
    align_sky130_mos_defaults: bool = False,
) -> tuple[bool, dict[str, object]]:
    """Dispatch Gate G5 paired ngspice parity across op, ac, or tran (+ subckt param-override) tiers."""
    tier = select_parity_tier(block_name, top_name) if sim_tier == "auto" else sim_tier
    if tier == "ac":
        return _run_paired_ngspice_ac(
            proj_dir, top_name, design, ext_net,
            runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root, remote_dir=remote_dir,
            corner=corner, golden_net_override=golden_net_override, golden_mode=golden_mode,
            align_sky130_mos_defaults=align_sky130_mos_defaults,
        )
    if tier == "tran":
        nom_ok, nom_res = _run_paired_ngspice_tran_once(
            proj_dir, top_name, design, ext_net,
            runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root, remote_dir=remote_dir,
            corner=corner, tag="tran", golden_net_override=golden_net_override, golden_mode=golden_mode,
            align_sky130_mos_defaults=align_sky130_mos_defaults,
        )
        if "vco5g_oct_cml_latch_5g" in design.modules or top_name.lower() == "vco5g_oct_div2_quad":
            ov_ok, ov_res = _run_paired_ngspice_tran_once(
                proj_dir, top_name, design, ext_net,
                runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root, remote_dir=remote_dir,
                corner=corner,
                subckt_param_overrides={"vco5g_oct_cml_latch_5g": {"wd": "20", "rlen": "6.4"}},
                tag="tran_override", golden_net_override=golden_net_override, golden_mode=golden_mode,
                align_sky130_mos_defaults=align_sky130_mos_defaults,
            )
            nom_res["param_override"] = ov_res
            nom_ok = nom_ok and ov_ok
            nom_res["ok"] = nom_ok
        return nom_ok, nom_res
    op_ok, op_res = _run_paired_ngspice_op(
        proj_dir, top_name, design, ext_net,
        runtime=runtime, image=image, ssh_target=ssh_target, pdk_root=pdk_root, remote_dir=remote_dir,
        corner=corner, golden_net_override=golden_net_override, golden_mode=golden_mode,
        align_sky130_mos_defaults=align_sky130_mos_defaults,
    )
    op_res.setdefault("tier", "op")
    return op_ok, op_res


def check_xschem_drilldown_integrity(proj_dir: Path, top_name: str) -> list[str]:
    """Static G5 check: every referenced local <sub.sym> exists and has a matching <sub.sch> for e-key drill-down."""
    comp_re = re.compile(r"^C\s+\{([^}]+)\}")
    errors: list[str] = []
    visited: set[str] = set()
    queue = [top_name]
    while queue:
        mod = queue.pop(0)
        if mod in visited:
            continue
        visited.add(mod)
        sch_path = proj_dir / f"{mod}.sch"
        if not sch_path.exists():
            errors.append(f"Missing schematic for e-key drill-down: {sch_path.name}")
            continue
        for line in sch_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = comp_re.match(line.strip())
            if not m:
                continue
            sym = m.group(1).strip()
            if sym.startswith(("devices/", "sky130_fd_pr/", "gf180mcu_fd_pr/", "sg13g2_pr/", "cktir_")):
                continue
            sym_path = proj_dir / sym
            if not sym_path.exists():
                errors.append(f"Unbound local symbol in {sch_path.name}: {sym}")
                continue
            sub_mod = sym_path.stem
            if not (proj_dir / f"{sub_mod}.sch").exists():
                errors.append(f"Symbol {sym} in {sch_path.name} missing target schematic {sub_mod}.sch")
            else:
                queue.append(sub_mod)
    return errors


def build_g5_svg_tcl(svg_name: str, *, width: int = 1600, height: int = 1000) -> str:
    """Build headless Xschem Tcl command to zoom_full and print a static SVG preview (use with --command)."""
    return f"xschem zoom_full center; xschem print svg {{{svg_name}}} {width} {height}; exit"


def _g5_svg_cmds(sch_name: str, svg_name: str, *, dark_svg: bool = False) -> list[str]:
    """Return shell commands exporting a G5 SVG (white-background light mode by default)."""
    tcl = build_g5_svg_tcl(svg_name)
    if dark_svg:
        return [f"xschem --rcfile xschemrc -q --command {shlex.quote(tcl)} {shlex.quote(sch_name)}"]
    return [
        "cp xschemrc .xschemrc_g5_light && printf '\\nset dark_colorscheme 0\\n' >> .xschemrc_g5_light",
        f"xschem --rcfile .xschemrc_g5_light -q --command {shlex.quote(tcl)} {shlex.quote(sch_name)}",
        "rm -f .xschemrc_g5_light",
    ]


def _boost_light_svg_strokes(svg_path: Path, *, scale: float = 2.4, min_width: float = 0.85, max_width: float = 1.6) -> None:
    """Thicken Xschem light-mode SVG CSS stroke widths for readable full-sheet previews."""
    if not svg_path.is_file():
        return
    txt = svg_path.read_text(encoding="utf-8", errors="ignore")
    rule_re = re.compile(r"(\.l(\d+)\s*\{[^}]*?stroke-width:\s*)([0-9]*\.?[0-9]+)(;)")

    def _repl(m: re.Match[str]) -> str:
        layer = int(m.group(2))
        if layer == 0:
            return m.group(0)
        w = float(m.group(3))
        nw = min(max_width, max(min_width, w * scale))
        return f"{m.group(1)}{nw:.3f}{m.group(4)}"

    new_txt = rule_re.sub(_repl, txt)
    if new_txt != txt:
        svg_path.write_text(new_txt, encoding="utf-8")


def _detect_runtime(preferred: str | None) -> str:
    if preferred:
        return preferred
    if shutil.which("xschem"):
        return "native"
    if shutil.which("podman"):
        return "podman"
    if shutil.which("docker"):
        return "docker"
    return "podman"



def _discover_block_geom_dir(serdes_repo: Path, block_name: str) -> Path | None:
    eff_name = _GEOM_BLOCK_ALIAS.get(block_name.lower(), block_name)
    cand = serdes_repo / "docs" / "schematics" / "cktir_flow" / eff_name
    if cand.is_dir() and any(cand.glob("*.geom.json")):
        return cand
    return None


def _audit_lockfile_modules_offline(
    block_name: str,
    eff_design: Design,
    gplans: dict[str, object],
    proj_dir: Path,
    svs_dir: Path,
    backend: XschemBackend,
    *,
    enforce_readability: bool,
) -> dict[str, object]:
    """Audit every module with an approved .geom.json lockfile inside *block_name* without external Xschem."""
    sub_upstreams = extract_subcircuit_symbol_geometry(gplans)  # type: ignore[arg-type]
    sub_pin_offsets: dict[str, dict[str, tuple[float, float]]] = {}
    for sm_name, sm_mod in eff_design.modules.items():
        _, offs = render_xschem_sym(sm_mod, upstream_geom=sub_upstreams.get(sm_name), scale=XSCHEM_FIDELITY_SCALE)
        sub_pin_offsets[sm_name] = offs

    fidelity_by_mod: dict[str, FidelityMetrics] = {}
    sheet_reports: list[dict[str, object]] = []
    svs_results: dict[str, bool] = {}
    tot_coll = 0
    tot_lcoll = 0
    tot_iso = 0
    tot_wrap = 0
    proj_dir.mkdir(parents=True, exist_ok=True)
    for mname in sorted(gplans.keys()):
        if mname not in eff_design.modules:
            continue
        mod = eff_design.modules[mname]
        sch_text, sp = render_xschem_fidelity_sch(
            mod, gplans[mname], pdk="sky130", sub_pin_offsets=sub_pin_offsets,  # type: ignore[arg-type]
        )
        fidelity_by_mod[mname] = sp.metrics
        sch_path = proj_dir / f"{mname}.sch"
        sch_path.write_text(sch_text, encoding="utf-8")
        sh = analyze_xschem_sheet(sch_path)
        sheet_reports.append(sh)
        tot_coll += int(sh["collision_count"])
        tot_lcoll += int(sh["label_collision_count"])
        tot_iso += int(sh["isolated_device_count"])
        tot_wrap += int(sh["wrapper_box_count"])

        # Run full Python-side SVS when all child subcircuits also have lockfiles
        sub_mods = {mname: mod}
        queue = [mname]
        all_have_geom = True
        while queue:
            cur = queue.pop(0)
            for inst in eff_design.modules[cur].instances.values():
                sub_name = getattr(inst, "subcircuit", getattr(inst, "module_name", ""))
                if sub_name in eff_design.modules and sub_name not in sub_mods:
                    sub_mods[sub_name] = eff_design.modules[sub_name]
                    queue.append(sub_name)
                    if sub_name not in gplans:
                        all_have_geom = False
        if all_have_geom:
            sub_design = _dc_replace(eff_design, root=mod, modules=sub_mods)
            m_full = proj_dir / f"_svs_{mname}"
            m_svs = svs_dir / mname
            backend.materialize(sub_design, m_full, geometry_plan=gplans, pdk="sky130", inline_single_device_wrappers=False)  # type: ignore[arg-type]
            svs_res = verify_xschem_extraction(sub_design, m_full / f"{mname}.sch", m_svs)
            svs_results[mname] = bool(svs_res.equivalent)

    agg_fid = aggregate_fidelity_metrics(fidelity_by_mod)
    readability_summary: dict[str, object] = {
        "sheet_count": len(sheet_reports),
        "collision_count": tot_coll,
        "label_collision_count": tot_lcoll,
        "isolated_device_count": tot_iso,
        "wrapper_box_count": tot_wrap,
        "fidelity": agg_fid,
    }
    readability_issues = (
        check_readability_thresholds(
            readability_summary,
            max_stub_ratio=1.0,
            max_label_collisions=0,
            min_upstream_wire_preserved_ratio=0.95,
            max_subckt_pin_mismatch=0,
        )
        if enforce_readability
        else []
    )
    svs_ok = all(svs_results.values()) if svs_results else True
    ok = svs_ok and (not readability_issues)
    return {
        "block": block_name,
        "top_module": eff_design.root.name,
        "mode": "offline_lockfile_audit",
        "lockfile_modules": sorted(fidelity_by_mod.keys()),
        "svs_equivalent": svs_ok,
        "svs_by_module": svs_results,
        "readability": readability_summary,
        "readability_issues": readability_issues,
        "ok": ok,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Verify serdes_sky130 native xschem -n -s -q extraction & ngspice-47 parity.")
    ap.add_argument("--serdes-repo", type=Path, default=Path("../serdes_sky130"), help="Path to why250/serdes_sky130 clone.")
    ap.add_argument("--blocks", default="all", help="Comma-separated block names or 'all'.")
    ap.add_argument("--sim-blocks", default=",".join(DEFAULT_SIM_BLOCKS), help="Comma-separated blocks for ngspice-47 parity.")
    ap.add_argument("--sim-tier", choices=["auto", "op", "ac", "tran"], default="auto", help="Simulation parity tier: auto (plan-tiered op/ac/tran), op, ac, or tran.")
    ap.add_argument("--golden-mode", choices=["ir", "raw"], default="ir", help="Golden netlist source: 'ir' (cktir SpiceBackend output) or 'raw' (untouched serdes_sky130 source SPICE).")
    ap.add_argument(
        "--align-sky130-mos-defaults",
        dest="align_sky130_mos_defaults",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Diagnostic SKY130 MOS default alignment on bench copies (defaults to true in 'ir' Tier A, false in 'raw' Tier B).",
    )
    ap.add_argument("--corner", default="tt", help="SKY130 ngspice corner (e.g. tt, ss, ff, sf, fs).")
    ap.add_argument("--report-json", type=Path, default=None, help="Optional path to write structured JSON parity report.")
    ap.add_argument("--runtime", choices=["native", "docker", "podman"], default=None, help="Execution runtime override.")
    ap.add_argument("--image", default=DEFAULT_IMAGE, help="Container image for iic-osic-tools.")
    ap.add_argument("--ssh-target", default=os.environ.get("CKTIR_OPEN_EDA_SSH"), help="Optional SSH host (defaults to $CKTIR_OPEN_EDA_SSH).")
    ap.add_argument("--remote-keep-dir", default=None, help="Optional remote directory root to keep generated Xschem projects for GUI spot-check.")
    ap.add_argument("--pdk-root", default=os.environ.get("PDK_ROOT", "/foss/pdks"), help="PDK_ROOT path inside runtime.")
    ap.add_argument("--out-dir", type=Path, default=None, help="Optional persistent local output directory.")
    ap.add_argument("--skip-g5-svg", action="store_true", help="Skip headless G5 static SVG & unbound-symbol check.")
    ap.add_argument("--dark-svg", action="store_true", help="Export G5 SVGs with Xschem's dark colorscheme (default: white light mode).")
    ap.add_argument("--no-flow-geometry", action="store_true", help="Skip upstream cktir-flow ModuleGeometryPlan v2 compilation.")
    ap.add_argument("--geometry-source", type=Path, default=None, help="Approved upstream .geom.json (cktir-flow), .icproj.json (analog-canvas), eda-source-v3 file, or directory.")
    ap.add_argument("--no-inline-wrappers", action="store_true", help="Disable single-device wrapper subcircuit inlining (for A/B baseline).")
    ap.add_argument("--enforce-readability", action="store_true", help="Fail gate when Phase 1.5 / Charter Law 7 readability & fidelity thresholds are not met.")
    ap.add_argument("--offline-audit", action="store_true", help="Run Python-side materialize + 1-WL SVS + drilldown + Law 7 FidelityMetrics audit without invoking xschem/Docker.")
    ap.add_argument("--lockfile-modules-only", action="store_true", help="Audit all approved .geom.json lockfile modules inside each block (skipping uncovered digital stdcell wrappers).")
    ap.add_argument("--list-blocks", action="store_true", help="Print default SerDes block targets and exit.")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.list_blocks:
        print(json.dumps({"blocks": list(DEFAULT_SERDES_BLOCKS), "sim_blocks": list(DEFAULT_SIM_BLOCKS)}, indent=2))
        return 0
    if not args.serdes_repo.exists():
        print(f"ERROR: serdes repo not found at {args.serdes_repo}", file=sys.stderr)
        return 2

    requested = ["all"] if args.blocks.strip().lower() == "all" else [b.strip() for b in args.blocks.split(",") if b.strip()]
    sim_set = {b.strip().lower() for b in args.sim_blocks.split(",") if b.strip()}
    tasks = _discover_tasks(args.serdes_repo, requested)
    if not tasks:
        print(f"ERROR: no matching SPICE blocks found under {args.serdes_repo}", file=sys.stderr)
        return 2

    runtime = _detect_runtime(args.runtime)
    align_mos_defaults = (
        bool(args.align_sky130_mos_defaults)
        if args.align_sky130_mos_defaults is not None
        else (bool(args.pdk_root) and args.golden_mode == "ir")
    )
    work_root = args.out_dir or Path(tempfile.mkdtemp(prefix="cktir_serdes_g4_"))
    work_root.mkdir(parents=True, exist_ok=True)
    common_paths = [args.serdes_repo / p for p in _COMMON_LIBS if (args.serdes_repo / p).is_file()]
    backend = XschemBackend()
    report: list[dict[str, object]] = []
    failures = 0

    for block_name, sp_path, top_mod, extra_libs in tasks:
        bdir = work_root / block_name
        imp_dir, proj_dir, reimp_dir = bdir / "ir", bdir / "xschem", bdir / "reimp"
        if bdir.exists():
            shutil.rmtree(bdir)
        bdir.mkdir(parents=True, exist_ok=True)
        if top_mod and common_paths:
            lib_paths = [*common_paths, *(args.serdes_repo / lp for lp in extra_libs if (args.serdes_repo / lp).is_file())]
            combo = bdir / "_combined.spice"
            combo.write_text("\n".join(p.read_text(encoding="utf-8") for p in [*lib_paths, sp_path]), encoding="utf-8")
            raw_golden: Path | None = combo
            imp_files = import_spice_file(combo, imp_dir)
            target = next((f for f in imp_files if f.name.lower() == f"{top_mod.lower()}.ckt.json"), imp_files[-1])
        else:
            raw_golden = sp_path
            imp_files = import_spice_file(sp_path, imp_dir)
            target = imp_files[0]

        design = load_design(target)
        eff_design = design
        inline_renames: dict[str, dict[str, str]] = {}
        if not args.no_inline_wrappers:
            try:
                from cktir_eda.xschem_inline import inline_single_device_wrappers
                eff_design, inline_renames = inline_single_device_wrappers(design)
            except ImportError:
                pass
        fallback_auto_sketch = False
        geom_src = args.geometry_source or _discover_block_geom_dir(args.serdes_repo, block_name)
        if geom_src is not None:
            try:
                gplans = load_icproj_geometry_plans(geom_src, design=design)
            except ValueError as exc:
                failures += 1
                report.append({
                    "block": block_name,
                    "top_module": design.root.name,
                    "mode": "geom_load_error",
                    "error": str(exc),
                    "ok": False,
                })
                continue
            if inline_renames:
                try:
                    from cktir_eda.xschem_inline import remap_inlined_geometry_plans
                    gplans = remap_inlined_geometry_plans(gplans, inline_renames)
                except ImportError:
                    pass
        elif args.no_flow_geometry:
            gplans = None
        else:
            gplans = _compile_flow_geometry(eff_design)
            fallback_auto_sketch = gplans is not None
            if fallback_auto_sketch:
                print(
                    f"WARNING: block '{block_name}' fell back to zero-LLM auto_sketch; "
                    "pass --geometry-source <path> for Milestone 2 pure-fidelity import.",
                    file=sys.stderr,
                )

        if args.offline_audit and gplans and (args.lockfile_modules_only or any(m not in gplans for m in eff_design.modules)):
            rec = _audit_lockfile_modules_offline(
                block_name, eff_design, gplans, proj_dir, reimp_dir, backend,
                enforce_readability=args.enforce_readability,
            )
            if not rec["ok"]:
                failures += 1
            report.append(rec)
            continue

        if not args.offline_audit and args.lockfile_modules_only and gplans and any(m not in gplans for m in eff_design.modules):
            for mname in sorted(gplans.keys()):
                if mname not in eff_design.modules:
                    continue
                mod = eff_design.modules[mname]
                sub_mods = {mname: mod}
                queue = [mname]
                all_have_geom = True
                while queue:
                    cur = queue.pop(0)
                    for inst in eff_design.modules[cur].instances.values():
                        sub_name = getattr(inst, "subcircuit", getattr(inst, "module_name", ""))
                        if sub_name in eff_design.modules and sub_name not in sub_mods:
                            sub_mods[sub_name] = eff_design.modules[sub_name]
                            queue.append(sub_name)
                            if sub_name not in gplans:
                                all_have_geom = False
                if not all_have_geom:
                    continue
                sub_design = _dc_replace(eff_design, root=mod, modules=sub_mods)
                m_proj = proj_dir / mname
                m_reimp = reimp_dir / mname
                m_fid: dict[str, FidelityMetrics] = {}
                backend.materialize(
                    sub_design, m_proj, geometry_plan=gplans, pdk="sky130",
                    inline_single_device_wrappers=False, metrics_out=m_fid,
                )
                net_name, svg_name = f"{mname}.xschem.spice", f"{mname}.g5.svg"
                cmds = ["set -e", f"xschem -n -s -q --rcfile xschemrc -o . -N {shlex.quote(net_name)} {shlex.quote(mname + '.sch')}"]
                pull = [net_name]
                if not args.skip_g5_svg:
                    cmds.extend(_g5_svg_cmds(f"{mname}.sch", svg_name, dark_svg=args.dark_svg))
                    pull.append(svg_name)
                rdir = f"{args.remote_keep_dir.rstrip('/')}/{block_name}_{mname}" if args.remote_keep_dir else None
                res = _run_in_eda_env(
                    m_proj, "\n".join(cmds), runtime=runtime, image=args.image, ssh_target=args.ssh_target,
                    pdk_root=args.pdk_root, pull_files=tuple(pull), remote_dir=rdir, keep_remote=bool(args.remote_keep_dir),
                )
                out_txt = (res.stdout or b"").decode("utf-8", errors="replace") + "\n" + (res.stderr or b"").decode("utf-8", errors="replace")
                ext_net = m_proj / net_name
                svs_ok, svs_summary = False, "missing extracted netlist"
                if ext_net.exists() and res.returncode == 0:
                    reimp_in = bdir / f"{mname}.reimp_src.spice"
                    ext_txt = ext_net.read_text(encoding="utf-8").replace("**.subckt ", ".subckt ").replace("**.ends", ".ends").replace("\n*+ ", "\n+ ")
                    reimp_in.write_text(ext_txt, encoding="utf-8")
                    reimp_files = import_spice_file(reimp_in, m_reimp)
                    reimp_target = next((f for f in reimp_files if f.name.lower() == f"{mname.lower()}.ckt.json"), reimp_files[0])
                    reimp_design = load_design(reimp_target)
                    svs = check_svs(_norm_design_for_xschem_svs(sub_design, native_lvs=True), _norm_design_for_xschem_svs(reimp_design, native_lvs=True), allow_port_rename=True)
                    svs_ok, svs_summary = svs.equivalent, svs.summary
                sim_ok: bool | None = None
                sim_parity: dict[str, object] | None = None
                if (block_name.lower() in sim_set or mname.lower() in sim_set) and ext_net.exists() and res.returncode == 0:
                    sim_ok, sim_parity = _run_paired_ngspice_parity(
                        block_name, m_proj, mname, sub_design, ext_net,
                        sim_tier=args.sim_tier, corner=args.corner,
                        runtime=runtime, image=args.image, ssh_target=args.ssh_target,
                        pdk_root=args.pdk_root, remote_dir=rdir,
                        golden_net_override=raw_golden if args.golden_mode == "raw" else None,
                        golden_mode=args.golden_mode,
                        align_sky130_mos_defaults=align_mos_defaults,
                    )
                drill_errs = check_xschem_drilldown_integrity(m_proj, mname)
                g5_issues = list(drill_errs)
                if res.returncode != 0:
                    tail = " | ".join(ln.strip() for ln in out_txt.splitlines() if ln.strip())[-300:]
                    g5_issues.append(f"xschem rc={res.returncode}" + (f": {tail}" if tail else ""))
                if "symbol not found" in out_txt.lower():
                    g5_issues.append("xschem reported unbound symbol(s)")
                g5_svg_ok: bool | None = None
                if not args.skip_g5_svg:
                    svg_path = m_proj / svg_name
                    if not args.dark_svg:
                        _boost_light_svg_strokes(svg_path)
                    if not svg_path.exists() or svg_path.stat().st_size <= 4096:
                        g5_issues.append(f"blank or missing SVG: {svg_name}")
                    elif svg_path.read_text(encoding="utf-8", errors="ignore").count("<path") + svg_path.read_text(encoding="utf-8", errors="ignore").count("<line") < 20:
                        g5_issues.append(f"sparse SVG geometry (<20 primitives): {svg_name}")
                    g5_svg_ok = not any("SVG" in e or "unbound" in e for e in g5_issues)
                readability = analyze_xschem_project(m_proj, mname, design=sub_design, fidelity_metrics=m_fid)
                readability_issues = (
                    check_readability_thresholds(
                        readability,
                        fallback_auto_sketch=False,
                        max_label_collisions=0,
                        min_upstream_wire_preserved_ratio=0.95,
                        max_subckt_pin_mismatch=0,
                    )
                    if args.enforce_readability
                    else []
                )
                ok = svs_ok and (sim_ok is not False) and (not g5_issues) and (not readability_issues)
                if not ok:
                    failures += 1
                report.append({
                    "block": block_name, "top_module": mname, "mode": "live_lockfile_module",
                    "xschem_rc": res.returncode, "svs_equivalent": svs_ok, "svs_summary": svs_summary,
                    "ngspice_ok": sim_ok, "ngspice_parity": sim_parity,
                    "g5_drilldown_ok": len(drill_errs) == 0, "g5_svg_ok": g5_svg_ok,
                    "g5_issues": g5_issues, "fallback_auto_sketch": False,
                    "readability": {k: v for k, v in readability.items() if k != "sheets"},
                    "readability_issues": readability_issues, "ok": ok,
                })
            continue

        fidelity_by_mod: dict[str, FidelityMetrics] = {}
        mat_kwargs: dict[str, object] = {
            "geometry_plan": gplans,
            "pdk": "sky130",
            "inline_single_device_wrappers": False,
            "metrics_out": fidelity_by_mod,
        }
        backend.materialize(eff_design, proj_dir, **mat_kwargs)

        if args.offline_audit:
            top_name = eff_design.root.name
            svs = verify_xschem_extraction(eff_design, proj_dir / f"{top_name}.sch", reimp_dir)
            drill_errs = check_xschem_drilldown_integrity(proj_dir, top_name)
            readability = analyze_xschem_project(
                proj_dir, top_name, design=eff_design, fidelity_metrics=fidelity_by_mod,
            )
            readability_issues = (
                check_readability_thresholds(
                    readability,
                    fallback_auto_sketch=fallback_auto_sketch,
                    max_label_collisions=0,
                    min_upstream_wire_preserved_ratio=0.95,
                    max_subckt_pin_mismatch=0,
                )
                if args.enforce_readability
                else []
            )
            ok = bool(svs.equivalent) and (not drill_errs) and (not readability_issues)
            if not ok:
                failures += 1
            report.append({
                "block": block_name,
                "top_module": top_name,
                "mode": "offline_full_audit",
                "svs_equivalent": bool(svs.equivalent),
                "svs_summary": svs.summary,
                "g5_drilldown_ok": len(drill_errs) == 0,
                "g5_issues": drill_errs,
                "fallback_auto_sketch": fallback_auto_sketch,
                "readability": {k: v for k, v in readability.items() if k != "sheets"},
                "readability_issues": readability_issues,
                "ok": ok,
            })
            continue

        top_name = design.root.name
        net_name, svg_name = f"{top_name}.xschem.spice", f"{top_name}.g5.svg"
        cmds = ["set -e", f"xschem -n -s -q --rcfile xschemrc -o . -N {shlex.quote(net_name)} {shlex.quote(top_name + '.sch')}"]
        pull = [net_name]
        if not args.skip_g5_svg:
            cmds.extend(_g5_svg_cmds(f"{top_name}.sch", svg_name, dark_svg=args.dark_svg))
            pull.append(svg_name)

        rdir = f"{args.remote_keep_dir.rstrip('/')}/{block_name}" if args.remote_keep_dir else None
        res = _run_in_eda_env(
            proj_dir, "\n".join(cmds), runtime=runtime, image=args.image, ssh_target=args.ssh_target,
            pdk_root=args.pdk_root, pull_files=tuple(pull), remote_dir=rdir, keep_remote=bool(args.remote_keep_dir),
        )
        out_txt = (res.stdout or b"").decode("utf-8", errors="replace") + "\n" + (res.stderr or b"").decode("utf-8", errors="replace")
        ext_net = proj_dir / net_name
        svs_ok, svs_summary = False, "missing extracted netlist"
        if ext_net.exists() and res.returncode == 0:
            reimp_in = bdir / f"{top_name}.reimp_src.spice"
            ext_txt = ext_net.read_text(encoding="utf-8")
            ext_txt = ext_txt.replace("**.subckt ", ".subckt ").replace("**.ends", ".ends").replace("\n*+ ", "\n+ ")
            reimp_in.write_text(ext_txt, encoding="utf-8")
            reimp_files = import_spice_file(reimp_in, reimp_dir)
            reimp_target = next((f for f in reimp_files if f.name.lower() == f"{top_name.lower()}.ckt.json"), reimp_files[0])
            reimp_design = load_design(reimp_target)
            svs = check_svs(_norm_design_for_xschem_svs(design, native_lvs=True), _norm_design_for_xschem_svs(reimp_design, native_lvs=True), allow_port_rename=True)
            svs_ok, svs_summary = svs.equivalent, svs.summary

        sim_ok: bool | None = None
        sim_parity: dict[str, object] | None = None
        if (block_name.lower() in sim_set or top_name.lower() in sim_set) and ext_net.exists() and res.returncode == 0:
            sim_ok, sim_parity = _run_paired_ngspice_parity(
                block_name, proj_dir, top_name, design, ext_net,
                sim_tier=args.sim_tier, corner=args.corner,
                runtime=runtime, image=args.image, ssh_target=args.ssh_target,
                pdk_root=args.pdk_root, remote_dir=rdir,
                golden_net_override=raw_golden if args.golden_mode == "raw" else None,
                golden_mode=args.golden_mode,
                align_sky130_mos_defaults=align_mos_defaults,
            )

        drill_errs = check_xschem_drilldown_integrity(proj_dir, top_name)
        g5_issues = list(drill_errs)
        if res.returncode != 0:
            tail = " | ".join(ln.strip() for ln in out_txt.splitlines() if ln.strip())[-300:]
            g5_issues.append(f"xschem rc={res.returncode}" + (f": {tail}" if tail else ""))
        if "symbol not found" in out_txt.lower():
            g5_issues.append("xschem reported unbound symbol(s)")
        g5_svg_ok: bool | None = None
        if not args.skip_g5_svg:
            svg_path = proj_dir / svg_name
            if not args.dark_svg:
                _boost_light_svg_strokes(svg_path)
            if not svg_path.exists() or svg_path.stat().st_size <= 4096:
                g5_issues.append(f"blank or missing SVG: {svg_name}")
            elif svg_path.read_text(encoding="utf-8", errors="ignore").count("<path") + svg_path.read_text(encoding="utf-8", errors="ignore").count("<line") < 20:
                g5_issues.append(f"sparse SVG geometry (<20 primitives): {svg_name}")
            g5_svg_ok = not any("SVG" in e or "unbound" in e for e in g5_issues)

        readability = analyze_xschem_project(
            proj_dir, top_name, design=eff_design, fidelity_metrics=fidelity_by_mod,
        )
        readability_issues = (
            check_readability_thresholds(
                readability,
                fallback_auto_sketch=fallback_auto_sketch,
                max_label_collisions=0,
                min_upstream_wire_preserved_ratio=0.95,
                max_subckt_pin_mismatch=0,
            )
            if args.enforce_readability
            else []
        )
        ok = svs_ok and (sim_ok is not False) and (not g5_issues) and (not readability_issues)
        if not ok:
            failures += 1
        report.append({
            "block": block_name, "top_module": top_name, "xschem_rc": res.returncode,
            "svs_equivalent": svs_ok, "svs_summary": svs_summary,
            "ngspice_ok": sim_ok, "ngspice_parity": sim_parity,
            "g5_drilldown_ok": len(drill_errs) == 0, "g5_svg_ok": g5_svg_ok, "g5_issues": g5_issues,
            "fallback_auto_sketch": fallback_auto_sketch,
            "readability": {k: v for k, v in readability.items() if k != "sheets"},
            "readability_issues": readability_issues,
            "ok": ok,
        })

    summary = {
        "runtime": runtime,
        "corner": args.corner,
        "sim_tier": args.sim_tier,
        "golden_mode": args.golden_mode,
        "sky130_mos_defaults_aligned": align_mos_defaults,
        "total": len(report),
        "passed": len(report) - failures,
        "results": report,
    }
    payload = json.dumps(summary, indent=2)
    if args.report_json is not None:
        args.report_json.parent.mkdir(parents=True, exist_ok=True)
        args.report_json.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
