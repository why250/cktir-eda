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


def test_bulk_tie_leader_and_code_block_relocation(tmp_path: Path) -> None:
    from cktir.model import Design, Device, Module, Port

    from cktir_eda.xschem_fidelity import render_xschem_fidelity_sch
    from cktir_eda.xschem_project import render_code_blocks
    from cktir_eda.xschem_readability import analyze_xschem_sheet

    mod = Module(
        name="bulk_code_check",
        ports={
            "in": Port(name="in", direction="in"),
            "out": Port(name="out", direction="out"),
            "vdd": Port(name="vdd", direction="inout"),
            "vss": Port(name="vss", direction="inout"),
        },
        devices={
            "Mp": Device(
                ref="Mp", kind="pmos", variant="std",
                pins={"D": "out", "G": "in", "S": "vdd", "B": "vdd"},
                params={"md": "sky130_fd_pr__pfet_01v8", "w": "2u", "l": "0.15u"},
            ),
            "K_ab": Device(
                ref="K_ab", kind="mutual", variant="std", pins={},
                params={"l1": "La", "l2": "Lb"}, value="0.5",
            ),
        },
        instances={},
    )
    design = Design(root=mod, modules={"bulk_code_check": mod})
    gplan = make_design_geometry_plans(design)["bulk_code_check"]
    # Move K_ab right onto default CKTIR_LIBS (-200, -100) region
    from dataclasses import replace as _dc_replace

    gplan.placements["K_ab"] = _dc_replace(gplan.placements["K_ab"], x=0.0, y=-26.67)
    gplan = _dc_replace(
        gplan,
        implicit_ties=(*gplan.implicit_ties, type("_Tie", (), {"ref": "Mp", "pin": "B", "net": "vdd"})()),
    )
    # 1. Even with competing horizontal stub l4, compact L-bend routes b1 safely upward clear of Mp & l4
    code_blocks = render_code_blocks(design, pdk="sky130")
    sch_fb, _ = render_xschem_fidelity_sch(mod, gplan, pdk="sky130", code_blocks=code_blocks)
    assert "C {cktir_vdd.sym} 410 330 0 0 {name=b1 lab=vdd}" in sch_fb

    # CKTIR_LIBS must be placed strictly above K_ab (y <= -180)
    k_y = next(int(ln.split()[3]) for ln in sch_fb.splitlines() if "name=K_ab" in ln)
    lib_y = next(int(ln.split()[3]) for ln in sch_fb.splitlines() if "name=CKTIR_LIBS" in ln)
    assert lib_y <= k_y - 80

    # 2. Without competing bulk stub, bulk tie uses a compact L-bend clearing Mp body and model text
    gplan_clear = _dc_replace(
        gplan,
        stubs=tuple(s for s in gplan.stubs if not (s.net == "vdd" and abs(s.anchor[1] - 120.0) < 1.0)),
    )
    sch_text, _ = render_xschem_fidelity_sch(mod, gplan_clear, pdk="sky130", code_blocks=code_blocks)
    sch_path = tmp_path / "bulk_code_check.sch"
    sch_path.write_text(sch_text, encoding="utf-8")
    assert "N 390 360 410 360 {lab=vdd}" in sch_text
    assert "N 410 360 410 330 {lab=vdd}" in sch_text
    assert "C {cktir_vdd.sym} 410 330 0 0 {name=b1 lab=vdd}" in sch_text
    sh = analyze_xschem_sheet(sch_path)
    assert not any("b1(vdd)->Mp" in c for c in sh["label_collisions"])


def test_port_rot_mir_points_outward_away_from_wire() -> None:
    from cktir_eda.xschem_fidelity import _port_rot_mir

    assert _port_rot_mir((100.0, 100.0), (40.0, 100.0)) == (0, 1)
    assert _port_rot_mir((100.0, 100.0), (160.0, 100.0)) == (0, 0)
    assert _port_rot_mir((100.0, 100.0), (100.0, 40.0)) == (3, 0)
    assert _port_rot_mir((100.0, 100.0), (100.0, 160.0)) == (1, 0)


def test_rotated_passive_label_box_avoids_horizontal_port_false_positive() -> None:
    from cktir_eda.xschem_readability import estimate_label_collisions

    cnt, items = estimate_label_collisions([
        ("devices/res.sym", 1980, 510, 3, 0, 'name=Rsb2 value="10" tc1=3.2e-3'),
        ("devices/iopin.sym", 2130, 510, 0, 1, "name=p2 lab=pb"),
    ])
    assert cnt == 0
    assert items == []


def test_symmetric_origin_keeps_coaxial_parallel_caps_aligned() -> None:
    from cktir_eda.fidelity_origin import solve_optimal_device_origin
    from cktir_eda.fidelity_types import PinApproach

    # Cab_par: upstream pins P=1020, N=1140 (center 1080), vertical trunks (lock_axis=V),
    # native capa.sym span is 60 (P=-30, N=+30). Must stay centered at 1080 (30/30), NOT shift to 1050 (0/60).
    ox, oy = solve_optimal_device_origin(
        (1080.0, 210.0),
        {"P": (1020.0, 210.0), "N": (1140.0, 210.0)},
        {"P": (-30.0, 0.0), "N": (30.0, 0.0)},
        {"P": PinApproach("V", 1, 180.0), "N": PinApproach("V", 1, 180.0)},
        major_grid=20.0,
        snap_grid=10.0,
    )
    assert ox == 1080.0
    assert oy == 200.0


def test_horizontal_mosfet_preserves_d4_r90_r270_orient() -> None:
    from cktir.model import Device, Module, Port

    from cktir_eda._eda_routing import PlacedSymbolPlan
    from cktir_eda.fidelity_origin import select_best_d4_orient
    from cktir_eda.xschem_fidelity import XschemSymbolProfile

    mod = Module(
        name="tg_orient",
        ports={"a": Port("a", "inout"), "b": Port("b", "inout"), "g": Port("g", "in"), "vss": Port("vss", "inout")},
        devices={
            "Mtg_n": Device(
                ref="Mtg_n", kind="nmos", variant="std",
                pins={"D": "a", "G": "g", "S": "b", "B": "vss"},
                params={"md": "sky130_fd_pr__nfet_01v8_lvt", "w": "2u", "l": "0.15u"},
            ),
        },
        instances={},
    )
    prof = XschemSymbolProfile(mod, pdk="sky130")
    native = prof.resolve_device_symbol("Mtg_n", mod.devices["Mtg_n"])
    gp = PlacedSymbolPlan(
        ref="Mtg_n", x=610.0, y=310.0, orient="R90", kind="nmos", is_instance=False,
        pins=(("D", (590.0, 300.0)), ("G", (610.0, 330.0)), ("S", (630.0, 300.0))),
    )
    orient = select_best_d4_orient(gp, native, scale=3.0)
    assert orient in {"R90", "R270", "MXR90", "MYR90"}


def test_align_coaxial_parallel_groups_covers_4pin_mos_transmission_gate() -> None:
    from cktir_eda.fidelity_origin import align_coaxial_parallel_groups
    from cktir_eda.fidelity_types import MaterializedPlacement

    pn = MaterializedPlacement(
        ref="Xtg0_n", sym_path="sky130_fd_pr/nfet_01v8_lvt.sym",
        x=1800.0, y=920.0, orient="R270", is_instance=False,
        pin_world={"D": (1770.0, 900.0), "S": (1830.0, 900.0), "G": (1800.0, 940.0), "B": (1800.0, 900.0)},
        body_world=(1770.0, 900.0, 1830.0, 940.0),
    )
    pp = MaterializedPlacement(
        ref="Xtg0_p", sym_path="sky130_fd_pr/pfet_01v8_lvt.sym",
        x=1840.0, y=670.0, orient="R90", is_instance=False,
        pin_world={"D": (1810.0, 690.0), "S": (1870.0, 690.0), "G": (1840.0, 650.0), "B": (1840.0, 690.0)},
        body_world=(1810.0, 650.0, 1870.0, 690.0),
    )
    out = align_coaxial_parallel_groups(
        [pn, pp],
        ref_pin_nets={
            "Xtg0_n": {"D": "t0", "S": "z", "G": "s00", "B": "vss"},
            "Xtg0_p": {"D": "t0", "S": "z", "G": "s00_b", "B": "vdd"},
        },
        upstream_origins={"Xtg0_n": (1830.0, 930.0), "Xtg0_p": (1830.0, 660.0)},
        native_bodies={"Xtg0_n": (-30.0, -20.0, 30.0, 20.0), "Xtg0_p": (-30.0, -20.0, 30.0, 20.0)},
        major_grid=20.0,
    )
    assert out[0].x == out[1].x == 1840.0


def test_hoisted_param_block_uses_real_newlines() -> None:
    from cktir_eda.xschem_params import format_hoisted_param_block

    block = format_hoisted_param_block({"p_val_1": "csub*c_scale", "p_val_2": "0.5*rs*rm_scale"})
    assert block is not None
    assert "\\n" not in block
    assert ".param p_val_1='csub*c_scale'\n.param p_val_2='0.5*rs*rm_scale'" in block


def test_port_rot_mir_respects_left_vs_right_default_pin_symbols() -> None:
    from cktir_eda.xschem_fidelity import _port_rot_mir

    # Left-default symbols (ipin.sym, lab_pin.sym): text extends LEFT at (0, 0)
    for sym in ("devices/ipin.sym", "devices/lab_pin.sym"):
        assert _port_rot_mir((100.0, 100.0), (80.0, 100.0), sym) == (0, 0)   # left stub -> extend left
        assert _port_rot_mir((100.0, 100.0), (120.0, 100.0), sym) == (0, 1)  # right stub -> flip to extend right
        assert _port_rot_mir((100.0, 100.0), (100.0, 80.0), sym) == (1, 0)   # up stub -> rotate up
        assert _port_rot_mir((100.0, 100.0), (100.0, 120.0), sym) == (3, 0)  # down stub -> rotate down

    # Right-default symbols (opin.sym, iopin.sym): text extends RIGHT at (0, 0)
    for sym in ("devices/opin.sym", "devices/iopin.sym"):
        assert _port_rot_mir((100.0, 100.0), (80.0, 100.0), sym) == (0, 1)   # left stub -> flip to extend left
        assert _port_rot_mir((100.0, 100.0), (120.0, 100.0), sym) == (0, 0)  # right stub -> extend right
        assert _port_rot_mir((100.0, 100.0), (100.0, 80.0), sym) == (3, 0)   # up stub -> rotate up
        assert _port_rot_mir((100.0, 100.0), (100.0, 120.0), sym) == (1, 0)  # down stub -> rotate down


def test_estimate_pin_label_box_matches_ipin_and_lab_pin_polarity() -> None:
    from cktir_eda.xschem_readability import _estimate_pin_label_box

    # At (rot=0, flip=0), lab_pin extends LEFT (x1 < 100) while opin extends RIGHT (x0 > 100)
    lx0, _, lx1, _ = _estimate_pin_label_box("devices/lab_pin.sym", 100.0, 100.0, 0, 0, "cp_en_b")
    ox0, _, ox1, _ = _estimate_pin_label_box("devices/opin.sym", 100.0, 100.0, 0, 0, "cp_en_b")
    assert lx1 < 100.0 and lx0 < lx1
    assert ox0 > 100.0 and ox0 < ox1

    # At (rot=1, flip=0), ipin extends UP (y1 < 100) while opin extends DOWN (y0 > 100)
    _, iy0, _, iy1 = _estimate_pin_label_box("devices/ipin.sym", 100.0, 100.0, 1, 0, "clk")
    _, oy0, _, oy1 = _estimate_pin_label_box("devices/opin.sym", 100.0, 100.0, 1, 0, "clk")
    assert iy1 < 100.0 and iy0 < iy1
    assert oy0 > 100.0 and oy0 < oy1


def test_subcircuit_sch_omits_redundant_mod_param_override_while_keeping_hoisted_exprs(tmp_path: Path) -> None:
    from cktir.model import Design, Device, Instance, Module, Port

    from cktir_eda._eda_routing import ModuleGeometryPlan, PlacedSymbolPlan
    from cktir_eda.backend_xschem import XschemBackend

    child = Module(
        name="leaf_stage",
        ports={
            "a": Port("a", "in"),
            "y": Port("y", "out"),
            "vdd": Port("vdd", "inout"),
            "vss": Port("vss", "inout"),
        },
        params={"wn": "1.0"},
        devices={
            "Mn": Device(
                "Mn",
                "nmos",
                "sky130_fd_pr__nfet_01v8",
                {"D": "y", "G": "a", "S": "vss", "B": "vss"},
                params={
                    "w": "{wn}",
                    "l": "0.15",
                    "nf": "2",
                    "ad": "{floor((2+1)/2)*(wn/2)*0.29}",
                },
            ),
        },
        instances={},
    )
    top = Module(
        name="top_stage",
        ports={
            "in": Port("in", "in"),
            "out": Port("out", "out"),
            "vdd": Port("vdd", "inout"),
            "vss": Port("vss", "inout"),
        },
        params={},
        devices={},
        instances={
            "X1": Instance(
                "X1",
                "leaf_stage",
                {"a": "in", "y": "out", "vdd": "vdd", "vss": "vss"},
                param_bindings={"wn": "4.0"},
            ),
        },
    )
    design = Design(root=top, modules={"top_stage": top, "leaf_stage": child})
    gplans = {
        "leaf_stage": ModuleGeometryPlan(
            module_name="leaf_stage",
            grid_step=10.0,
            placements={"Mn": PlacedSymbolPlan(ref="Mn", kind="nmos", x=100.0, y=100.0, orient="R0")},
        ),
        "top_stage": ModuleGeometryPlan(
            module_name="top_stage",
            grid_step=10.0,
            placements={
                "X1": PlacedSymbolPlan(
                    ref="X1", kind="subckt", x=100.0, y=100.0, orient="R0", is_instance=True, module_name="leaf_stage"
                )
            },
        ),
    }

    XschemBackend().materialize(design, tmp_path, geometry_plan=gplans, pdk="sky130", inline_single_device_wrappers=False)
    child_sch = (tmp_path / "leaf_stage.sch").read_text(encoding="utf-8")
    child_sym = (tmp_path / "leaf_stage.sym").read_text(encoding="utf-8")
    assert "wn=1.0" in child_sym
    assert ".param wn=1.0" not in child_sch
    assert ".param p_ad_1=" in child_sch


def test_subckt_sym_preserves_inout_signal_pin_dir_matching_sch_iopin() -> None:
    from cktir.model import Module, Port

    from cktir_eda.xschem_sym import render_xschem_sym, xschem_sym_pin_dirs
    from cktir_eda.xschem_sym_upstream import UpstreamSubcircuitGeometry, render_xschem_sym_from_upstream

    mod = Module(
        name="cml_latch",
        ports={
            "dp": Port("dp", "in"),
            "qp": Port("qp", "inout"),
            "qn": Port("qn", "inout"),
            "vdd": Port("vdd", "inout"),
            "vss": Port("vss", "inout"),
        },
        devices={},
        instances={},
    )
    dirs = xschem_sym_pin_dirs(mod)
    assert dirs["dp"] == "in"
    assert dirs["qp"] == "inout"
    assert dirs["qn"] == "inout"

    sym_std, _ = render_xschem_sym(mod)
    assert "{name=qp dir=inout}" in sym_std
    assert "{name=qn dir=inout}" in sym_std

    up_geom = UpstreamSubcircuitGeometry(
        module_name="cml_latch",
        local_pins={"dp": (-40.0, 0.0), "qp": (40.0, -10.0), "qn": (40.0, 10.0), "vdd": (0.0, -40.0), "vss": (0.0, 40.0)},
        pin_sides={"dp": "left", "qp": "right", "qn": "right", "vdd": "top", "vss": "bottom"},
        local_keepout=(-35.0, -35.0, 35.0, 35.0),
    )
    sym_up, _ = render_xschem_sym_from_upstream(mod, up_geom)
    assert "{name=dp dir=in}" in sym_up
    assert "{name=qp dir=inout}" in sym_up
    assert "{name=qn dir=inout}" in sym_up
