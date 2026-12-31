#!/usr/bin/env python3
"""Unified, manifest-driven, PDK-agnostic gate runner (G1 -> G2 -> G3 -> G4).

Consumes declarative `cktir-eda/project-manifest/v1` JSON files and resolves all
PDK paths, corner supplies, and SPICE `.lib` directives exclusively through
`cktir_eda.pdk_profile`. Enforces `docs/ACCEPTANCE_STANDARD.md` §0 strict gate
ordering (`G2` must be signed off before `G4`, unless `--pre-gate-smoke-only` is
passed explicitly).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from cktir_eda.g2_review_pack import G2ReviewRecord, write_g2_review_pack  # noqa: E402
from cktir_eda.gate_execution import execute_block_gates  # noqa: E402
from cktir_eda.pdk_profile import (  # noqa: E402
    PdkProfile,
    get_pdk_profile,
    list_pdk_profiles,
    render_pdk_lib_directive,
)

MANIFEST_SCHEMA = "cktir-eda/project-manifest/v1"
REPORT_SCHEMA = "cktir-eda/gate-report/v1"
PRE_GATE_SMOKE_LABEL = "Pre-Gate Bridge Smoke Only — Gate 2 BLOCKED"
VALID_GATES = ("g1", "g2", "g3", "g4", "g1-g3", "g1-g4")
VALID_GOLDEN_MODES = ("ir", "raw")
VALID_RECEIPT_STATUSES = {"PASS", "SIGNED_OFF"}


def _require_nonempty_str(mapping: dict[str, Any], key: str, ctx: str) -> str:
    val = mapping.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{ctx}: '{key}' must be a non-empty string")
    return val.strip()


def validate_manifest(data: Any) -> tuple[dict[str, Any], PdkProfile]:
    """Validate a `cktir-eda/project-manifest/v1` dict and resolve its PdkProfile."""
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")
    if data.get("schema") != MANIFEST_SCHEMA:
        raise ValueError(f"unsupported manifest schema: {data.get('schema')!r} (expected {MANIFEST_SCHEMA!r})")

    for field in ("project_id", "repo", "commit", "license", "pdk"):
        _require_nonempty_str(data, field, "manifest")

    if not isinstance(data.get("vendoring_allowed"), bool):
        raise ValueError("manifest: 'vendoring_allowed' must be a boolean")

    benchmark_set = data.get("benchmark_set")
    if benchmark_set not in {"A", "B"}:
        raise ValueError(f"manifest: 'benchmark_set' must be 'A' or 'B', got {benchmark_set!r}")

    tier = data.get("tier")
    if isinstance(tier, bool) or tier not in {1, 2, 3}:
        raise ValueError(f"manifest: 'tier' must be 1, 2, or 3, got {tier!r}")

    pdk_name = data["pdk"].strip()
    profile = get_pdk_profile(pdk_name)
    if profile is None:
        known = ", ".join(list_pdk_profiles())
        raise ValueError(f"manifest: unknown pdk {pdk_name!r}; registered profiles: {known}")

    common_libs = data.get("common_lib_paths", [])
    if not isinstance(common_libs, list) or not all(isinstance(p, str) and p.strip() for p in common_libs):
        raise ValueError("manifest: 'common_lib_paths' must be a list of non-empty strings")

    blocks = data.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("manifest: 'blocks' must be a non-empty list")

    seen_ids: set[str] = set()
    for idx, blk in enumerate(blocks):
        ctx = f"blocks[{idx}]"
        if not isinstance(blk, dict):
            raise ValueError(f"{ctx} must be a JSON object")
        bid = _require_nonempty_str(blk, "id", ctx)
        key = bid.lower()
        if key in seen_ids:
            raise ValueError(f"manifest: duplicate block id {bid!r}")
        seen_ids.add(key)
        _require_nonempty_str(blk, "spice_path", ctx)
        _require_nonempty_str(blk, "top_module", ctx)
        lib_paths = blk.get("lib_paths", [])
        if not isinstance(lib_paths, list) or not all(isinstance(p, str) and p.strip() for p in lib_paths):
            raise ValueError(f"{ctx}: 'lib_paths' must be a list of non-empty strings")
        for opt_key in ("geom_plan_dir", "ref_schematic_path", "business_tb_spec"):
            val = blk.get(opt_key)
            if val is not None and (not isinstance(val, str) or not val.strip()):
                raise ValueError(f"{ctx}: '{opt_key}' must be a non-empty string or null")

    return data, profile


def load_and_validate_manifest(path: Path) -> tuple[dict[str, Any], PdkProfile]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return validate_manifest(raw)


def select_blocks(manifest: dict[str, Any], blocks_csv: str | None) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = manifest["blocks"]
    if not blocks_csv or not blocks_csv.strip():
        return list(blocks)
    wanted = [item.strip().lower() for item in blocks_csv.split(",") if item.strip()]
    by_id = {b["id"].lower(): b for b in blocks}
    missing = [w for w in wanted if w not in by_id]
    if missing:
        raise ValueError(f"unknown block id(s): {', '.join(missing)}")
    return [by_id[w] for w in wanted]


def validate_g2_receipt(receipt_path: Path | None, *, project_id: str) -> tuple[bool, str]:
    if receipt_path is None:
        return False, "missing --g2-receipt (Gate 2 sign-off required before Gate 4)"
    if not receipt_path.is_file():
        return False, f"G2 receipt file not found: {receipt_path}"
    try:
        data = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"invalid G2 receipt JSON: {exc}"
    if not isinstance(data, dict):
        return False, "G2 receipt must be a JSON object"
    receipt_pid = data.get("project_id")
    if receipt_pid is not None and str(receipt_pid).strip() != project_id:
        return False, f"G2 receipt project_id mismatch: {receipt_pid!r} != {project_id!r}"
    status = str(data.get("status", "")).strip().upper()
    if status not in VALID_RECEIPT_STATUSES:
        return False, f"G2 receipt status is {status!r} (expected PASS or SIGNED_OFF)"
    if data.get("g2a_pass") is not True or data.get("g2b_pass") is not True:
        return False, "G2 receipt requires both g2a_pass=true and g2b_pass=true"
    return True, "signed_off"


def _resolve_geom_dir(geom_plan_dir: str | None, *, repo_root: Path | None) -> tuple[bool, str | None]:
    if not geom_plan_dir:
        return False, None
    rel = Path(geom_plan_dir)
    candidates = [REPO_ROOT / rel]
    if repo_root is not None:
        candidates.insert(0, repo_root / rel)
    for cand in candidates:
        if cand.is_dir():
            return True, str(cand)
    return False, geom_plan_dir


def build_gate_report(
    *,
    manifest: dict[str, Any],
    profile: PdkProfile,
    blocks: list[dict[str, Any]],
    gate: str,
    golden_mode: str,
    corners: list[str],
    dry_run: bool,
    pre_gate_smoke_only: bool,
    g2_receipt_ok: bool,
    g2_receipt_detail: str,
    repo_root: Path | None,
    overall_status: str,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    common_libs = list(manifest.get("common_lib_paths", []))
    lib_directives = {
        c: render_pdk_lib_directive("$PDK_ROOT", corner=c, pdk=profile.name)
        for c in corners
    }
    if pre_gate_smoke_only:
        gate_label: str | None = PRE_GATE_SMOKE_LABEL
    elif gate in {"g4", "g1-g4"} and g2_receipt_ok:
        gate_label = "Gate 4 Sign-Off"
    else:
        gate_label = None

    block_rows: list[dict[str, Any]] = []
    for blk in blocks:
        geom_present, geom_resolved = _resolve_geom_dir(blk.get("geom_plan_dir"), repo_root=repo_root)
        spice_present = bool(repo_root is not None and (repo_root / blk["spice_path"]).is_file())
        if overall_status == "BLOCKED":
            blk_status = "BLOCKED"
        elif dry_run:
            blk_status = "DRY_RUN_READY"
        elif repo_root is None:
            blk_status = "MISSING_REPO_ROOT"
        elif not spice_present:
            blk_status = "MISSING_SPICE_FILE"
        else:
            blk_status = "READY_FOR_EXECUTION"

        all_libs = common_libs + list(blk.get("lib_paths", []))
        exec_payload: dict[str, Any] = {}
        if blk_status == "READY_FOR_EXECUTION" and gate in VALID_GATES and repo_root is not None and out_dir is not None:
            exec_payload = execute_block_gates(
                blk,
                gate=gate,
                profile=profile,
                repo_root=repo_root,
                lib_paths=all_libs,
                geom_dir=Path(geom_resolved) if (geom_present and geom_resolved) else None,
                out_dir=out_dir,
                golden_mode=golden_mode,
                corners=corners,
            )
            blk_status = exec_payload.pop("status", blk_status)

        row: dict[str, Any] = {
            "id": blk["id"],
            "top_module": blk["top_module"],
            "spice_path": blk["spice_path"],
            "spice_present": spice_present,
            "lib_paths": all_libs,
            "geom_plan_dir": geom_resolved,
            "geom_plan_present": geom_present,
            "ref_schematic_path": blk.get("ref_schematic_path"),
            "business_tb_spec": blk.get("business_tb_spec"),
            "status": blk_status,
        }
        row.update(exec_payload)
        block_rows.append(row)

    return {
        "schema": REPORT_SCHEMA,
        "project_id": manifest["project_id"],
        "repo": manifest["repo"],
        "commit": manifest["commit"],
        "benchmark_set": manifest["benchmark_set"],
        "tier": manifest["tier"],
        "pdk": profile.name,
        "pdk_env_name": profile.sim.pdk_env_name,
        "xschem_lib_relpath": profile.sim.xschem_lib_relpath,
        "gate": gate,
        "golden_mode": golden_mode,
        "corners": corners,
        "dry_run": dry_run,
        "pre_gate_smoke_only": pre_gate_smoke_only,
        "gate_label": gate_label,
        "signoff_eligible": bool(gate not in {"g4", "g1-g4"} or (g2_receipt_ok and not pre_gate_smoke_only)),
        "g2_receipt_ok": g2_receipt_ok,
        "g2_receipt_detail": g2_receipt_detail,
        "status": overall_status,
        "lib_directives": lib_directives,
        "blocks": block_rows,
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Unified PDK-agnostic gate runner (G1/G2/G3/G4).")
    parser.add_argument("--manifest", type=Path, required=True, help="Path to project manifest JSON.")
    parser.add_argument("--gate", choices=VALID_GATES, required=True, help="Gate stage to execute.")
    parser.add_argument("--blocks", default=None, help="Comma-separated subset of block IDs.")
    parser.add_argument("--golden-mode", choices=VALID_GOLDEN_MODES, default="ir", help="Golden netlist mode.")
    parser.add_argument("--corners", default="tt,ss,ff", help="Comma-separated PVT corners.")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory for gate report JSON.")
    parser.add_argument("--g2-receipt", type=Path, default=None, help="Signed G2 receipt JSON (required for G4).")
    parser.add_argument(
        "--pre-gate-smoke-only",
        action="store_true",
        help="Allow G4 bridge smoke without G2 sign-off; stamps report as Gate 2 BLOCKED.",
    )
    parser.add_argument("--repo-root", type=Path, default=None, help="Local checkout of the benchmark repo.")
    parser.add_argument("--dry-run", action="store_true", help="Validate manifest/gates and emit plan JSON only.")
    parser.add_argument("--emit-g2-pack", action="store_true", help="Emit offline g2_review_pack.html alongside report.")
    return parser.parse_args(argv)



def emit_g2_review_pack_for_report(report: dict[str, Any], *, out_path: Path, repo_root: Path | None) -> Path:
    """Build and write an offline `g2_review_pack.html` from a gate runner report."""
    records: list[G2ReviewRecord] = []
    for blk in report["blocks"]:
        g1_info = blk.get("g1") if isinstance(blk.get("g1"), dict) else {}
        g2_info = blk.get("g2") if isinstance(blk.get("g2"), dict) else {}
        ref_path = blk.get("ref_schematic_path")
        human_ref: Path | str | None = g2_info.get("human_ref_svg")
        if human_ref is None and repo_root is not None and ref_path:
            cand = repo_root / ref_path
            if cand.suffix.lower() in {".svg", ".png"} and cand.is_file():
                human_ref = cand
        records.append(
            G2ReviewRecord(
                block_id=blk["id"],
                top_module=blk["top_module"],
                pdk=report["pdk"],
                benchmark_set=report["benchmark_set"],
                native_svg_or_png=g2_info.get("native_svg"),
                human_ref_svg_or_png=human_ref,
                g1_svs_ok=bool(g1_info.get("g1_ok", report["status"] != "BLOCKED")),
                collision_count=int(g2_info.get("collision_count", 0)),
                isolated_device_count=int(g2_info.get("isolated_device_count", 0)),
                pin_mismatch_count=int(g2_info.get("pin_mismatch_count", 0)),
                wire_preserved_ratio=float(g2_info.get("wire_preserved_ratio", 1.0)),
                geom_source="geom_plan_v2" if blk.get("geom_plan_present") else "missing_geom_plan",
            )
        )
    return write_g2_review_pack(records, out_path, title=f"{report['project_id']} G2-B Human Review Pack")

def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    manifest, profile = load_and_validate_manifest(args.manifest)
    blocks = select_blocks(manifest, args.blocks)
    corners = [c.strip() for c in args.corners.split(",") if c.strip()]
    if not corners:
        raise ValueError("--corners must specify at least one corner")

    out_dir = args.out_dir or (Path("out_gate_runner") / manifest["project_id"])
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / f"{manifest['project_id']}_{args.gate}_report.json"

    g2_ok, g2_detail = validate_g2_receipt(args.g2_receipt, project_id=manifest["project_id"])
    blocked = args.gate in {"g4", "g1-g4"} and not g2_ok and not args.pre_gate_smoke_only
    overall_status = "BLOCKED" if blocked else ("DRY_RUN_READY" if args.dry_run else "READY")

    report = build_gate_report(
        manifest=manifest,
        profile=profile,
        blocks=blocks,
        gate=args.gate,
        golden_mode=args.golden_mode,
        corners=corners,
        dry_run=args.dry_run,
        pre_gate_smoke_only=args.pre_gate_smoke_only,
        g2_receipt_ok=g2_ok,
        g2_receipt_detail=g2_detail,
        repo_root=args.repo_root,
        overall_status=overall_status,
        out_dir=out_dir,
    )
    if not blocked and not args.dry_run and args.repo_root is not None and args.gate in VALID_GATES:
        blk_statuses = [b["status"] for b in report["blocks"]]
        if blk_statuses and all(s == "PASS" for s in blk_statuses):
            report["status"] = "PASS"
        elif any(s in {"MISSING_PDK_MODELS", "MISSING_NGSPICE"} for s in blk_statuses) and not any(s == "FAIL" for s in blk_statuses):
            report["status"] = "MISSING_PDK_MODELS" if "MISSING_PDK_MODELS" in blk_statuses else "MISSING_NGSPICE"
        elif any(s in {"FAIL", "MISSING_GEOM_PLAN", "MISSING_SPICE_FILE", "MISSING_SCHEMATIC"} for s in blk_statuses):
            report["status"] = "FAIL"
    overall_status = report["status"]
    if args.emit_g2_pack:
        pack_path = emit_g2_review_pack_for_report(
            report,
            out_path=out_dir / f"{manifest['project_id']}_g2_review_pack.html",
            repo_root=args.repo_root,
        )
        report["g2_review_pack_html"] = str(pack_path)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if blocked:
        print(
            f"[BLOCKED] {manifest['project_id']} --gate g4 refused per docs/ACCEPTANCE_STANDARD.md §0: {g2_detail}. "
            "Pass a signed --g2-receipt or explicitly opt into --pre-gate-smoke-only.",
            file=sys.stderr,
        )
        return 2

    label_note = f" [{report['gate_label']}]" if report["gate_label"] else ""
    print(f"[{overall_status}] {manifest['project_id']} gate={args.gate} pdk={profile.name} blocks={len(blocks)}{label_note} -> {report_path}")
    if overall_status == "FAIL":
        return 1
    if overall_status in {"MISSING_PDK_MODELS", "MISSING_NGSPICE"}:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
