"""PR-5 tests: FidelityMetrics wiring, label_collision_count, Law 7 gates, and serdes_sky130 regressions."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from _xschem_test_geom import make_design_geometry_plans
from cktir.model import Design, Device, Module, Port

from cktir_eda.backend_xschem import XschemBackend, verify_xschem_extraction
from cktir_eda.fidelity_routes import _collapse_foldbacks, _split_same_net_crossings
from cktir_eda.fidelity_types import FidelityMetrics
from cktir_eda.xschem_readability import (
    aggregate_fidelity_metrics,
    analyze_xschem_project,
    analyze_xschem_sheet,
    check_readability_thresholds,
    estimate_label_collisions,
)


def _load_verifier_module():
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "verify_serdes_native_xschem.py"
    spec = importlib.util.spec_from_file_location("verify_serdes_native_xschem_pr5", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_label_collision_count_clean_vs_unhoisted_formula(tmp_path: Path) -> None:
    clean = tmp_path / "clean.sch"
    clean.write_text(
        "\n".join([
            "v {xschem version=3.4.5 file_version=1.2}",
            "K {cktir_geom_sha=0123456789abcdef}",
            "C {sky130_fd_pr/nfet_01v8.sym} 100 200 0 0 {name=M1 W=2 L=0.15 nf=1}",
            "C {sky130_fd_pr/nfet_01v8.sym} 360 200 0 0 {name=M2 W=2 L=0.15 nf=1}",
            "N 120 170 340 170 {lab=mid}",
        ]) + "\n",
        encoding="utf-8",
    )
    res_clean = analyze_xschem_sheet(clean)
    assert res_clean["has_geom_digest"] is True
    assert res_clean["label_collision_count"] == 0

    # Long unhoisted formula on M1 intrudes into neighbor M2 body & label
    crowded = tmp_path / "crowded.sch"
    crowded.write_text(
        "\n".join([
            "v {xschem version=3.4.5 file_version=1.2}",
            "C {sky130_fd_pr/nfet_01v8.sym} 100 200 0 0 {name=M1 W={2*w_unit+4*w_bias+w_extra_margin} L=0.15 nf=2}",
            "C {sky130_fd_pr/nfet_01v8.sym} 240 200 0 0 {name=M2 W=2 L=0.15 nf=1}",
        ]) + "\n",
        encoding="utf-8",
    )
    res_crowded = analyze_xschem_sheet(crowded)
    assert int(res_crowded["label_collision_count"]) >= 1
    assert any("M1" in msg for msg in res_crowded["label_collisions"])  # type: ignore[operator]

    # Direct helper check: two overlapping port labels at same location with different nets
    cnt, items = estimate_label_collisions([
        ("devices/iopin.sym", 100, 100, 0, 0, "name=p1 lab=sig_a"),
        ("devices/iopin.sym", 104, 100, 0, 0, "name=p2 lab=sig_b"),
    ])
    assert cnt == 1
    assert items == ["label-overlap:p1(sig_a)<->p2(sig_b)"]


def test_materialize_metrics_out_and_law7_threshold_gates(tmp_path: Path) -> None:
    mod = Module(
        name="rc_top",
        ports={"inp": Port("inp", "in"), "outp": Port("outp", "out"), "vss": Port("vss", "inout")},
        devices={
            "R1": Device(ref="R1", kind="res", variant=None, pins={"P": "inp", "N": "outp"}, params={"value": "1k"}),
            "C1": Device(ref="C1", kind="cap", variant=None, pins={"P": "outp", "N": "vss"}, params={"value": "1p"}),
        },
        instances={},
    )
    design = Design(root=mod, modules={"rc_top": mod})
    gplans = make_design_geometry_plans(design)
    metrics_out: dict[str, FidelityMetrics] = {}

    backend = XschemBackend()
    backend.materialize(design, tmp_path / "proj", geometry_plan=gplans, metrics_out=metrics_out)
    assert "rc_top" in metrics_out
    fm = metrics_out["rc_top"]
    assert fm.upstream_wire_preserved_ratio >= 0.95
    assert fm.subckt_pin_mismatch_count == 0

    proj = analyze_xschem_project(tmp_path / "proj", "rc_top", design=design, fidelity_metrics=metrics_out)
    assert "fidelity" in proj
    fid = proj["fidelity"]
    assert isinstance(fid, dict)
    assert fid["min_upstream_wire_preserved_ratio"] >= 0.95
    assert fid["subckt_pin_mismatch_count"] == 0

    # Law 7 gates pass on clean metrics and fail when degraded
    assert check_readability_thresholds(
        proj,
        max_stub_ratio=1.0,
        max_label_collisions=0,
        min_upstream_wire_preserved_ratio=0.95,
        max_subckt_pin_mismatch=0,
    ) == []

    bad_fid = aggregate_fidelity_metrics({
        "blk": FidelityMetrics(
            upstream_wire_preserved_ratio=0.80,
            subckt_pin_mismatch_count=2,
            added_jog_count=5,
            reanchor_fallback_count=3,
            transposed_pin_pair_count=1,
            footprint_nudge_count=0,
            isolated_device_count=0,
        ),
    })
    bad_metrics = {
        "stub_ratio": 0.1,
        "collision_count": 0,
        "label_collision_count": 4,
        "isolated_device_count": 0,
        "wrapper_box_count": 0,
        "fidelity": bad_fid,
    }
    issues = check_readability_thresholds(
        bad_metrics,
        max_label_collisions=0,
        min_upstream_wire_preserved_ratio=0.95,
        max_subckt_pin_mismatch=0,
        max_reanchor_fallbacks=0,
    )
    assert any("label_collision_count=4" in m for m in issues)
    assert any("min_upstream_wire_preserved_ratio=0.800" in m for m in issues)
    assert any("subckt_pin_mismatch_count=2" in m for m in issues)
    assert any("reanchor_fallback_count=3" in m for m in issues)


def test_collapse_foldbacks_preserves_protected_pin_and_splits_same_net_crossings() -> None:
    # Protected pin (1050, 390) reached by two collinear segments from the left must NOT be unplugged
    segs = [
        (270.0, 390.0, 1050.0, 390.0),
        (1020.0, 390.0, 1050.0, 390.0),
    ]
    collapsed = _collapse_foldbacks(segs, protected={(1050.0, 390.0)})
    pts = {(s[0], s[1]) for s in collapsed} | {(s[2], s[3]) for s in collapsed}
    assert (1050.0, 390.0) in pts

    # Same-net H/V crossing splits cleanly into 4 segments meeting at the intersection
    cross = [
        (0.0, 100.0, 200.0, 100.0),
        (100.0, 0.0, 100.0, 200.0),
    ]
    split = _split_same_net_crossings(cross)
    assert len(split) == 4
    assert (0.0, 100.0, 100.0, 100.0) in split
    assert (100.0, 100.0, 200.0, 100.0) in split
    assert (100.0, 0.0, 100.0, 100.0) in split
    assert (100.0, 100.0, 100.0, 200.0) in split


def test_mutual_device_materializes_and_roundtrips_svs(tmp_path: Path) -> None:
    mod = Module(
        name="tcoil_mini",
        ports={"pa": Port("pa", "inout"), "pb": Port("pb", "inout"), "ct": Port("ct", "inout")},
        devices={
            "La": Device(ref="La", kind="ind", variant=None, pins={"P": "pa", "N": "ct"}, params={"l": "1n"}),
            "Lb": Device(ref="Lb", kind="ind", variant=None, pins={"P": "ct", "N": "pb"}, params={"l": "1n"}),
            "K_ab": Device(ref="K_ab", kind="mutual", variant="", pins={}, value="0.5", params={"l1": "La", "l2": "Lb"}),
        },
        instances={},
    )
    design = Design(root=mod, modules={"tcoil_mini": mod})
    gplans = make_design_geometry_plans(design)
    # Remove K_ab from upstream placements to exercise the zero-pin mutual snap_to_grid branch
    gplans["tcoil_mini"].placements.pop("K_ab", None)
    proj = tmp_path / "proj"
    backend = XschemBackend()
    backend.materialize(design, proj, geometry_plan=gplans)
    assert (proj / "cktir_mutual.sym").is_file()
    svs = verify_xschem_extraction(design, proj / "tcoil_mini.sch", tmp_path / "svs")
    assert svs.equivalent is True


def test_verifier_cli_supports_pr5_offline_audit_flags() -> None:
    verifier = _load_verifier_module()
    args = verifier.parse_args([
        "--blocks", "ctle_5g,tcoil_5g",
        "--offline-audit",
        "--lockfile-modules-only",
        "--enforce-readability",
    ])
    assert args.offline_audit is True
    assert args.lockfile_modules_only is True
    assert args.enforce_readability is True


def test_t_junction_split_and_foreign_wire_short_guard() -> None:
    from cktir_eda.fidelity_routes import merge_and_reanchor_net_routes

    # Trunk (100, 0)-(100, 200) tapped by branch (0, 100)-(100, 100); top pin shifts 100->120.
    # Stage 0 must split trunk at (100, 100) so the branch remains attached at (100, 100).
    res = merge_and_reanchor_net_routes(
        net_segments={"xub": [(100.0, 0.0, 100.0, 200.0), (0.0, 100.0, 100.0, 100.0)]},
        pin_shifts_by_net={"xub": [((100.0, 0.0), (120.0, 0.0)), ((100.0, 200.0), (120.0, 200.0))]},
    )
    pts = {(w.x1, w.y1) for w in res.wires} | {(w.x2, w.y2) for w in res.wires}
    assert (100.0, 100.0) in pts
    assert (120.0, 0.0) in pts
    assert (120.0, 200.0) in pts

    # Foreign-wire T-junction short must be dropped to fallback_stubs instead of shorting nets
    res_short = merge_and_reanchor_net_routes(
        net_segments={
            "sn": [(100.0, 0.0, 100.0, 200.0)],
            "sp": [(0.0, 100.0, 100.0, 100.0)],
        },
        pin_shifts_by_net={},
    )
    assert res_short.reanchor_fallback_count == 1
    assert len(res_short.fallback_stubs) == 1
    assert all(w.net == "sn" for w in res_short.wires)
