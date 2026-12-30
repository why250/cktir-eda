#!/usr/bin/env python3
"""Wave 2 Gate G5 Tier B verifier: real serdes_sky130 business-spec testbenches.

Runs untouched raw ``serdes_sky130`` source SPICE vs. Xschem-extracted ``*.xschem.spice``
through circuit-realistic ``ngspice-47`` testbenches inside ``hpretl/iic-osic-tools:latest``.
Never silently masks raw-vs-symbol defaults (``align_sky130_mos_defaults=False`` by default).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from cktir.import_spice import import_spice_file
from cktir.parser import load_design

from cktir_eda.backend_xschem import XschemBackend
from cktir_eda.icproj_geometry import load_icproj_geometry_plans
from cktir_eda.serdes_business_tbs import (
    BUSINESS_TB_BLOCKS,
    build_paired_business_tb,
    compare_business_metrics,
    get_business_tb_spec,
    parse_business_metrics,
)
from cktir_eda.xschem_inline import inline_single_device_wrappers, remap_inlined_geometry_plans

DEFAULT_IMAGE = "docker.io/hpretl/iic-osic-tools:latest"
_COMMON_LIBS: tuple[str, ...] = (
    "analog/common/devices/spice/sky130_primitives.spice",
    "analog/common/devices/spice/sky130_pfet_lvt.spice",
    "analog/common/devices/spice/cmos_logic.spice",
    "analog/common/devices/spice/cmos_dff_reset.spice",
)


def _chmod_work_dir_host(work_dir: Path) -> None:
    try:
        work_dir.chmod(0o777)
        for child in work_dir.rglob("*"):
            child.chmod(0o777 if child.is_dir() else 0o666)
    except OSError:
        pass


def _run_docker_bash(work_dir: Path, script: str, *, runtime: str, image: str, pdk_root: str) -> subprocess.CompletedProcess[bytes]:
    script_text = script.replace("\r\n", "\n").rstrip("\n")
    if runtime == "native":
        env = os.environ.copy()
        env.pop("BASH_ENV", None)
        env.setdefault("PDK_ROOT", pdk_root)
        return subprocess.run(["bash"], input=(script_text + "\n").encode("utf-8"), cwd=work_dir, env=env, capture_output=True, check=False)
    if runtime == "docker":
        _chmod_work_dir_host(work_dir)
        script_text = f"{script_text}\n_cktir_rc=$?\nchmod -R a+rwX /work 2>/dev/null || true\nexit $_cktir_rc"
    script_bytes = (script_text + "\n").encode("utf-8")
    cmd = [
        runtime, "run", "-i", "--rm",
        *(["--security-opt", "label=disable", "--userns=keep-id"] if runtime == "podman" else []),
        "-e", f"PDK_ROOT={pdk_root}",
        "-v", f"{work_dir.resolve()}:/work",
        "--workdir", "/work",
        image, "--skip", "bash",
    ]
    return subprocess.run(cmd, input=script_bytes, capture_output=True, check=False)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Run real serdes_sky130 business-spec paired ngspice TBs (Tier B).")
    ap.add_argument("--serdes-repo", type=Path, default=Path("../serdes_sky130"))
    ap.add_argument("--blocks", default=",".join(BUSINESS_TB_BLOCKS))
    ap.add_argument("--corner", default="tt")
    ap.add_argument("--runtime", choices=["native", "docker", "podman"], default="docker")
    ap.add_argument("--image", default=DEFAULT_IMAGE)
    ap.add_argument("--pdk-root", default=os.environ.get("PDK_ROOT", "/foss/pdks"))
    ap.add_argument("--align-sky130-mos-defaults", action="store_true", help="Explicit opt-in diagnostic alignment (default False for unmasked Tier B).")
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--report-json", type=Path, default=None)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    blocks = [b.strip() for b in args.blocks.split(",") if b.strip()]
    work_root = args.out_dir or Path(tempfile.mkdtemp(prefix="cktir_biz_tb_"))
    work_root.mkdir(parents=True, exist_ok=True)
    common_paths = [args.serdes_repo / p for p in _COMMON_LIBS if (args.serdes_repo / p).is_file()]
    backend = XschemBackend()
    results: list[dict[str, object]] = []
    failures = 0

    for bname in blocks:
        spec = get_business_tb_spec(bname)
        sp_path = args.serdes_repo / spec.spice_rel
        geom_dir = args.serdes_repo / "docs" / "schematics" / "cktir_flow" / spec.block
        bdir = work_root / spec.block
        if bdir.exists():
            shutil.rmtree(bdir)
        ir_dir, proj_dir = bdir / "ir", bdir / "xschem"
        bdir.mkdir(parents=True, exist_ok=True)

        combo = bdir / "_raw_source.spice"
        combo.write_text("\n".join(p.read_text(encoding="utf-8") for p in [*common_paths, sp_path]), encoding="utf-8")
        imp_files = import_spice_file(combo, ir_dir)
        target = next((f for f in imp_files if f.name.lower() == f"{spec.top_module.lower()}.ckt.json"), imp_files[-1])
        design = load_design(target)
        eff_design, renames = inline_single_device_wrappers(design)
        gplans = load_icproj_geometry_plans(geom_dir, design=design)
        if renames:
            gplans = remap_inlined_geometry_plans(gplans, renames)
        backend.materialize(
            eff_design, proj_dir, geometry_plan=gplans, pdk="sky130", inline_single_device_wrappers=False,
        )

        # Extract via real Xschem and run paired business TB inside container
        ext_name = f"{spec.top_module}.xschem.spice"
        xschem_cmd = f"xschem -n -s -q --rcfile xschemrc -o . -N {shlex.quote(ext_name)} {shlex.quote(spec.top_module + '.sch')}"
        xr = _run_docker_bash(proj_dir, xschem_cmd, runtime=args.runtime, image=args.image, pdk_root=args.pdk_root)
        ext_path = proj_dir / ext_name
        if xr.returncode != 0 or not ext_path.exists():
            failures += 1
            x_diag = (
                (xr.stdout or b"").decode("utf-8", errors="replace")
                + "\n"
                + (xr.stderr or b"").decode("utf-8", errors="replace")
            ).strip()[-600:]
            results.append({
                "block": spec.block,
                "top_module": spec.top_module,
                "xschem_rc": xr.returncode,
                "xschem_diag_tail": x_diag,
                "ok": False,
                "summary": f"xschem failed rc={xr.returncode}",
            })
            continue

        paired = build_paired_business_tb(
            spec.block,
            combo.read_text(encoding="utf-8"),
            ext_path.read_text(encoding="utf-8"),
            pdk_root=args.pdk_root,
            corner=args.corner,
            align_sky130_mos_defaults=args.align_sky130_mos_defaults,
        )
        g_tb = f"{spec.block}.golden.biz.sp"
        e_tb = f"{spec.block}.extracted.biz.sp"
        g_log = f"{spec.block}.golden.biz.log"
        e_log = f"{spec.block}.extracted.biz.log"
        (proj_dir / g_tb).write_text(paired.golden_bench, encoding="utf-8")
        (proj_dir / e_tb).write_text(paired.extracted_bench, encoding="utf-8")

        sim_cmd = "\n".join([
            "set +e",
            f"export SPICE_USERINIT_DIR={shlex.quote(args.pdk_root.rstrip('/') + '/sky130A/libs.tech/ngspice')}",
            f"ngspice -b -o {shlex.quote(g_log)} {shlex.quote(g_tb)}",
            f"ngspice -b -o {shlex.quote(e_log)} {shlex.quote(e_tb)}",
        ])
        sr = _run_docker_bash(proj_dir, sim_cmd, runtime=args.runtime, image=args.image, pdk_root=args.pdk_root)

        g_map = {fn: (proj_dir / fn).read_text(encoding="utf-8", errors="replace") for fn in (*paired.golden_files, g_log) if (proj_dir / fn).exists()}
        e_map = {fn: (proj_dir / fn).read_text(encoding="utf-8", errors="replace") for fn in (*paired.extracted_files, e_log) if (proj_dir / fn).exists()}
        gm = parse_business_metrics(spec.block, g_map, corner=args.corner)
        em = parse_business_metrics(spec.block, e_map, corner=args.corner)
        cmp_res = compare_business_metrics(spec.block, gm, em)
        if not cmp_res["ok"]:
            failures += 1
        rec: dict[str, object] = {
            "block": spec.block,
            "top_module": spec.top_module,
            "analysis": spec.analysis,
            "description": spec.description,
            "align_sky130_mos_defaults": args.align_sky130_mos_defaults,
            "xschem_rc": xr.returncode,
            "golden_metrics": gm,
            "extracted_metrics": em,
            "comparison": cmp_res,
            "ok": bool(cmp_res["ok"]),
            "summary": cmp_res["summary"],
        }
        if not cmp_res["ok"] and (not gm or not em):
            rec["sim_runner_rc"] = sr.returncode
            rec["sim_stderr_tail"] = (sr.stderr or b"").decode("utf-8", errors="replace").strip()[-500:]
        results.append(rec)

    summary = {
        "mode": "serdes_business_tbs_tier_b",
        "corner": args.corner,
        "align_sky130_mos_defaults": args.align_sky130_mos_defaults,
        "total": len(results),
        "passed": len(results) - failures,
        "results": results,
    }
    payload = json.dumps(summary, indent=2)
    out_json = args.report_json or (work_root / "g5_business_tbs_report.json")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
