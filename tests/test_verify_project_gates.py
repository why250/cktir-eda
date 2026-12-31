"""Offline unit tests for scripts/verify_project_gates.py and project manifests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_DIR = REPO_ROOT / "scripts" / "project_manifests"
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import verify_project_gates as runner  # noqa: E402


@pytest.mark.parametrize(
    ("filename", "expected_pdk", "expected_set", "expected_blocks"),
    [
        ("sky130_serdes.json", "sky130", "B", 12),
        ("ihp_tinywhisper.json", "ihp_sg13g2", "A", 2),
        ("ihp_sg13g2_pll.json", "ihp_sg13g2", "A", 8),
    ],
)
def test_shipped_manifests_validate_and_resolve_pdk_profile(
    filename: str, expected_pdk: str, expected_set: str, expected_blocks: int
) -> None:
    manifest, profile = runner.load_and_validate_manifest(MANIFEST_DIR / filename)
    assert profile.name == expected_pdk
    assert manifest["benchmark_set"] == expected_set
    assert len(manifest["blocks"]) == expected_blocks


@pytest.mark.parametrize(
    ("patch", "match"),
    [
        ({"schema": "wrong/v0"}, "unsupported manifest schema"),
        ({"pdk": "unknown_pdk_99"}, "unknown pdk"),
        ({"benchmark_set": "C"}, "benchmark_set"),
        ({"tier": True}, "tier"),
        ({"tier": 4}, "tier"),
        ({"blocks": []}, "non-empty list"),
    ],
)
def test_validate_manifest_rejects_invalid_fields(patch: dict, match: str) -> None:
    base = json.loads((MANIFEST_DIR / "ihp_tinywhisper.json").read_text(encoding="utf-8"))
    base.update(patch)
    with pytest.raises(ValueError, match=match):
        runner.validate_manifest(base)


def test_validate_manifest_rejects_duplicate_block_ids() -> None:
    base = json.loads((MANIFEST_DIR / "ihp_tinywhisper.json").read_text(encoding="utf-8"))
    base["blocks"].append(dict(base["blocks"][0]))
    with pytest.raises(ValueError, match="duplicate block id"):
        runner.validate_manifest(base)


def test_gate_g4_refused_without_g2_receipt(tmp_path: Path) -> None:
    rc = runner.main(
        [
            "--manifest",
            str(MANIFEST_DIR / "sky130_serdes.json"),
            "--gate",
            "g4",
            "--out-dir",
            str(tmp_path),
            "--dry-run",
        ]
    )
    assert rc == 2
    report = json.loads((tmp_path / "sky130_serdes_g4_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "BLOCKED"
    assert report["signoff_eligible"] is False
    assert report["g2_receipt_ok"] is False


def test_gate_g4_refused_with_unsigned_or_mismatched_receipt(tmp_path: Path) -> None:
    bad_status = tmp_path / "unsigned.json"
    bad_status.write_text(
        json.dumps({"project_id": "ihp_tinywhisper", "status": "SIGNED_OFF", "g2a_pass": True, "g2b_pass": False}),
        encoding="utf-8",
    )
    assert runner.main(
        ["--manifest", str(MANIFEST_DIR / "ihp_tinywhisper.json"), "--gate", "g4", "--g2-receipt", str(bad_status), "--out-dir", str(tmp_path)]
    ) == 2

    wrong_pid = tmp_path / "wrong_pid.json"
    wrong_pid.write_text(
        json.dumps({"project_id": "other_proj", "status": "PASS", "g2a_pass": True, "g2b_pass": True}),
        encoding="utf-8",
    )
    assert runner.main(
        ["--manifest", str(MANIFEST_DIR / "ihp_tinywhisper.json"), "--gate", "g4", "--g2-receipt", str(wrong_pid), "--out-dir", str(tmp_path)]
    ) == 2


def test_gate_g4_pre_gate_smoke_only_stamps_required_label(tmp_path: Path) -> None:
    rc = runner.main(
        [
            "--manifest",
            str(MANIFEST_DIR / "ihp_tinywhisper.json"),
            "--gate",
            "g4",
            "--pre-gate-smoke-only",
            "--out-dir",
            str(tmp_path),
            "--dry-run",
        ]
    )
    assert rc == 0
    report = json.loads((tmp_path / "ihp_tinywhisper_g4_report.json").read_text(encoding="utf-8"))
    assert report["gate_label"] == "Pre-Gate Bridge Smoke Only — Gate 2 BLOCKED"
    assert report["signoff_eligible"] is False
    assert report["pre_gate_smoke_only"] is True


def test_gate_g4_succeeds_with_signed_g2_receipt(tmp_path: Path) -> None:
    receipt = tmp_path / "g2_receipt.json"
    receipt.write_text(
        json.dumps({"project_id": "ihp_tinywhisper", "status": "SIGNED_OFF", "g2a_pass": True, "g2b_pass": True}),
        encoding="utf-8",
    )
    rc = runner.main(
        [
            "--manifest",
            str(MANIFEST_DIR / "ihp_tinywhisper.json"),
            "--gate",
            "g4",
            "--g2-receipt",
            str(receipt),
            "--out-dir",
            str(tmp_path),
            "--dry-run",
        ]
    )
    assert rc == 0
    report = json.loads((tmp_path / "ihp_tinywhisper_g4_report.json").read_text(encoding="utf-8"))
    assert report["g2_receipt_ok"] is True
    assert report["signoff_eligible"] is True
    assert report["gate_label"] == "Gate 4 Sign-Off"


def test_offline_g1_dry_run_across_two_distinct_pdks(tmp_path: Path) -> None:
    rc1 = runner.main(
        [
            "--manifest",
            str(MANIFEST_DIR / "sky130_serdes.json"),
            "--gate",
            "g1",
            "--blocks",
            "tcoil_5g,lc_vco_5g",
            "--corners",
            "tt,ss",
            "--out-dir",
            str(tmp_path / "sky"),
            "--dry-run",
        ]
    )
    rc2 = runner.main(
        [
            "--manifest",
            str(MANIFEST_DIR / "ihp_tinywhisper.json"),
            "--gate",
            "g1",
            "--corners",
            "tt,ff",
            "--out-dir",
            str(tmp_path / "ihp"),
            "--dry-run",
        ]
    )
    assert rc1 == 0 and rc2 == 0
    rep_sky = json.loads((tmp_path / "sky" / "sky130_serdes_g1_report.json").read_text(encoding="utf-8"))
    rep_ihp = json.loads((tmp_path / "ihp" / "ihp_tinywhisper_g1_report.json").read_text(encoding="utf-8"))
    assert rep_sky["pdk_env_name"] == "sky130A"
    assert rep_ihp["pdk_env_name"] == "ihp-sg13g2"
    assert len(rep_sky["blocks"]) == 2
    assert "sky130.lib.spice" in rep_sky["lib_directives"]["tt"]
    assert "mos_tt" in rep_ihp["lib_directives"]["tt"]


def test_emit_g2_pack_writes_offline_html_for_set_a_and_set_b(tmp_path: Path) -> None:
    for fname, pid, pane_cls in (
        ("ihp_tinywhisper.json", "ihp_tinywhisper", "panes-set-a"),
        ("sky130_serdes.json", "sky130_serdes", "panes-set-b"),
    ):
        out_dir = tmp_path / pid
        rc = runner.main(
            ["--manifest", str(MANIFEST_DIR / fname), "--gate", "g1", "--out-dir", str(out_dir), "--dry-run", "--emit-g2-pack"]
        )
        assert rc == 0
        rep = json.loads((out_dir / f"{pid}_g1_report.json").read_text(encoding="utf-8"))
        pack = Path(rep["g2_review_pack_html"])
        assert pack.is_file()
        html_text = pack.read_text(encoding="utf-8")
        assert pane_cls in html_text and "http://" not in html_text.lower() and "https://" not in html_text.lower()


def test_live_g1_g2_g3_execution_and_g2_review_pack_embedding(tmp_path: Path) -> None:
    """End-to-end execution of --gate g1-g3 --emit-g2-pack on a self-contained project."""
    repo_dir = tmp_path / "demo_repo"
    spice_file = repo_dir / "spice" / "rc_stage.spice"
    spice_file.parent.mkdir(parents=True, exist_ok=True)
    spice_file.write_text(
        ".subckt rc_stage IN OUT VSS\n"
        "R1 IN OUT 1k\n"
        "C1 OUT VSS 1p\n"
        ".ends\n",
        encoding="utf-8",
    )
    geom_dir = repo_dir / "geom" / "rc_stage"
    geom_dir.mkdir(parents=True, exist_ok=True)
    geom_plan = {
        "module_name": "rc_stage",
        "grid_step": 10.0,
        "geometry_plan_version": 2,
        "source_geom_digest": "demo000000000001",
        "elements": [
            {
                "ref": "R1",
                "kind": "res",
                "x": 120.0,
                "y": 120.0,
                "orient": "R270",
                "pins": [["P", [90.0, 120.0]], ["N", [150.0, 120.0]]],
                "is_instance": False,
                "module_name": "",
            },
            {
                "ref": "C1",
                "kind": "cap",
                "x": 210.0,
                "y": 180.0,
                "orient": "R0",
                "pins": [["P", [210.0, 150.0]], ["N", [210.0, 210.0]]],
                "is_instance": False,
                "module_name": "",
            },
        ],
        "wires": {
            "IN": [[60.0, 120.0, 90.0, 120.0]],
            "OUT": [[150.0, 120.0, 210.0, 120.0], [210.0, 120.0, 210.0, 150.0]],
            "VSS": [[210.0, 210.0, 210.0, 240.0]],
        },
        "stubs": [
            {"net": "IN", "anchor": [60.0, 120.0], "tip": [40.0, 120.0]},
            {"net": "OUT", "anchor": [210.0, 120.0], "tip": [250.0, 120.0]},
            {"net": "VSS", "anchor": [210.0, 240.0], "tip": [210.0, 260.0]},
        ],
        "rails": [],
    }
    (geom_dir / "rc_stage.geom.json").write_text(json.dumps(geom_plan), encoding="utf-8")

    manifest_path = tmp_path / "demo_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema": "cktir-eda/project-manifest/v1",
                "project_id": "demo_rc",
                "repo": "example/demo_rc",
                "commit": "0000000",
                "license": "Apache-2.0",
                "vendoring_allowed": True,
                "benchmark_set": "B",
                "tier": 1,
                "pdk": "sky130",
                "common_lib_paths": [],
                "blocks": [
                    {
                        "id": "rc_stage",
                        "spice_path": "spice/rc_stage.spice",
                        "top_module": "rc_stage",
                        "lib_paths": [],
                        "geom_plan_dir": "geom/rc_stage",
                        "ref_schematic_path": None,
                        "business_tb_spec": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    rc = runner.main(
        [
            "--manifest",
            str(manifest_path),
            "--gate",
            "g1-g3",
            "--repo-root",
            str(repo_dir),
            "--out-dir",
            str(out_dir),
            "--emit-g2-pack",
        ]
    )
    assert rc == 0
    rep = json.loads((out_dir / "demo_rc_g1-g3_report.json").read_text(encoding="utf-8"))
    assert rep["status"] == "PASS"
    blk = rep["blocks"][0]
    assert blk["status"] == "PASS"
    assert blk["g1"]["g1_ok"] is True
    assert blk["g2"]["g2_ok"] is True
    assert blk["g3"]["g3_ok"] is True
    assert Path(blk["g2"]["top_sch"]).is_file()
    pack = Path(rep["g2_review_pack_html"])
    assert pack.is_file()
    html_text = pack.read_text(encoding="utf-8")
    assert "rc_stage" in html_text
    assert "http://" not in html_text.lower() and "https://" not in html_text.lower()


def test_prepare_native_xschem_spice_strips_ihp_expr_eng() -> None:
    from cktir_eda.xschem_extract import prepare_native_xschem_spice

    raw = (
        ".subckt R1 v_a v_b VSS\n"
        "RXR1 v_a net1 expr_eng( ( 1.6e-4 / 500n + 1360.0 * ( (0 + 1)* 27u ) / ( 500n - 0.04e-6 ) ) / 1 )\n"
        "+ $SUB=VSS $[rhigh] w=500n l=27u b=0 m=1\n"
        ".ends\n"
    )
    cleaned = prepare_native_xschem_spice(raw)
    assert "expr_eng" not in cleaned
    assert "RXR1 v_a net1" in cleaned
    assert "$[rhigh]" in cleaned


def test_live_g1_to_g4_ngspice_parity_with_signed_g2_receipt(tmp_path: Path) -> None:
    """Full G1 -> G2 -> G3 -> G4 real ngspice parity (DC .op + AC) on a self-contained project."""
    import shutil

    repo_dir = tmp_path / "demo_repo"
    spice_file = repo_dir / "spice" / "rc_stage.spice"
    spice_file.parent.mkdir(parents=True, exist_ok=True)
    spice_file.write_text(
        ".subckt rc_stage IN OUT VSS\n"
        "R1 IN OUT 1k\n"
        "C1 OUT VSS 1p\n"
        ".ends\n",
        encoding="utf-8",
    )
    geom_dir = repo_dir / "geom" / "rc_stage"
    geom_dir.mkdir(parents=True, exist_ok=True)
    geom_plan = {
        "module_name": "rc_stage",
        "grid_step": 10.0,
        "geometry_plan_version": 2,
        "source_geom_digest": "demo000000000002",
        "elements": [
            {
                "ref": "R1", "kind": "res", "x": 120.0, "y": 120.0, "orient": "R270",
                "pins": [["P", [90.0, 120.0]], ["N", [150.0, 120.0]]],
                "is_instance": False, "module_name": "",
            },
            {
                "ref": "C1", "kind": "cap", "x": 210.0, "y": 180.0, "orient": "R0",
                "pins": [["P", [210.0, 150.0]], ["N", [210.0, 210.0]]],
                "is_instance": False, "module_name": "",
            },
        ],
        "wires": {
            "IN": [[60.0, 120.0, 90.0, 120.0]],
            "OUT": [[150.0, 120.0, 210.0, 120.0], [210.0, 120.0, 210.0, 150.0]],
            "VSS": [[210.0, 210.0, 210.0, 240.0]],
        },
        "stubs": [
            {"net": "IN", "anchor": [60.0, 120.0], "tip": [40.0, 120.0]},
            {"net": "OUT", "anchor": [210.0, 120.0], "tip": [250.0, 120.0]},
            {"net": "VSS", "anchor": [210.0, 240.0], "tip": [210.0, 260.0]},
        ],
        "rails": [],
    }
    (geom_dir / "rc_stage.geom.json").write_text(json.dumps(geom_plan), encoding="utf-8")

    manifest_path = tmp_path / "demo_g4_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema": "cktir-eda/project-manifest/v1",
                "project_id": "demo_rc_g4",
                "repo": "example/demo_rc_g4",
                "commit": "0000000",
                "license": "Apache-2.0",
                "vendoring_allowed": True,
                "benchmark_set": "B",
                "tier": 1,
                "pdk": "sky130",
                "common_lib_paths": [],
                "blocks": [
                    {
                        "id": "rc_stage_op",
                        "spice_path": "spice/rc_stage.spice",
                        "top_module": "rc_stage",
                        "lib_paths": [],
                        "geom_plan_dir": "geom/rc_stage",
                        "ref_schematic_path": None,
                        "business_tb_spec": "rc_stage:op",
                    },
                    {
                        "id": "rc_stage_ac",
                        "spice_path": "spice/rc_stage.spice",
                        "top_module": "rc_stage",
                        "lib_paths": [],
                        "geom_plan_dir": "geom/rc_stage",
                        "ref_schematic_path": None,
                        "business_tb_spec": "rc_stage:ac",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # Without --g2-receipt, --gate g1-g4 must be refused (exit 2)
    rc_blocked = runner.main(
        ["--manifest", str(manifest_path), "--gate", "g1-g4", "--repo-root", str(repo_dir), "--out-dir", str(tmp_path / "blocked")]
    )
    assert rc_blocked == 2

    receipt = tmp_path / "g2_receipt.json"
    receipt.write_text(
        json.dumps({"project_id": "demo_rc_g4", "status": "SIGNED_OFF", "g2a_pass": True, "g2b_pass": True}),
        encoding="utf-8",
    )
    out_dir = tmp_path / "full_g1_g4"
    rc = runner.main(
        [
            "--manifest", str(manifest_path),
            "--gate", "g1-g4",
            "--repo-root", str(repo_dir),
            "--g2-receipt", str(receipt),
            "--corners", "tt",
            "--golden-mode", "raw",
            "--out-dir", str(out_dir),
            "--emit-g2-pack",
        ]
    )
    rep = json.loads((out_dir / "demo_rc_g4_g1-g4_report.json").read_text(encoding="utf-8"))
    if shutil.which("ngspice") is None:
        assert rep["status"] == "MISSING_NGSPICE"
        return
    assert rc == 0, rep
    assert rep["status"] == "PASS"
    assert rep["signoff_eligible"] is True
    assert rep["blocks"][0]["g4"]["analysis_mode"] == "op"
    assert rep["blocks"][0]["g4"]["g4_ok"] is True
    assert rep["blocks"][1]["g4"]["analysis_mode"] == "ac"
    assert rep["blocks"][1]["g4"]["g4_ok"] is True


def test_g4_missing_pdk_models_degrades_cleanly(tmp_path: Path, monkeypatch) -> None:
    """Active-device PDK blocks degrade to MISSING_PDK_MODELS when full ngspice models are absent."""
    import shutil
    repo_dir = tmp_path / "pdk_repo"
    (repo_dir / "spice").mkdir(parents=True)
    geom_dir = repo_dir / "geom" / "nmos_inv"
    geom_dir.mkdir(parents=True)
    (repo_dir / "spice" / "nmos_inv.spice").write_text(
        ".subckt nmos_inv IN OUT VDD VSS\n"
        "XM1 OUT IN VSS VSS sky130_fd_pr__nfet_01v8 L=0.15 W=1\n"
        "R1 VDD OUT 10k\n"
        ".ends nmos_inv\n",
        encoding="utf-8",
    )
    geom_plan = {
        "module_name": "nmos_inv",
        "grid_step": 10.0,
        "geometry_plan_version": 2,
        "source_geom_digest": "demo000000000003",
        "elements": [
            {
                "ref": "XM1", "kind": "nmos", "x": 150.0, "y": 160.0, "orient": "R0",
                "pins": [["D", [170.0, 130.0]], ["G", [130.0, 160.0]], ["S", [170.0, 190.0]], ["B", [170.0, 160.0]]],
                "is_instance": False, "module_name": "",
            },
            {
                "ref": "R1", "kind": "res", "x": 170.0, "y": 80.0, "orient": "R0",
                "pins": [["P", [170.0, 50.0]], ["N", [170.0, 110.0]]],
                "is_instance": False, "module_name": "",
            },
        ],
        "wires": {
            "IN": [[80.0, 160.0, 130.0, 160.0]],
            "OUT": [[170.0, 110.0, 170.0, 130.0], [170.0, 120.0, 240.0, 120.0]],
            "VDD": [[170.0, 30.0, 170.0, 50.0]],
            "VSS": [[170.0, 190.0, 170.0, 220.0]],
        },
        "stubs": [
            {"net": "IN", "anchor": [80.0, 160.0], "tip": [60.0, 160.0]},
            {"net": "OUT", "anchor": [240.0, 120.0], "tip": [260.0, 120.0]},
            {"net": "VDD", "anchor": [170.0, 30.0], "tip": [170.0, 10.0]},
            {"net": "VSS", "anchor": [170.0, 220.0], "tip": [170.0, 240.0]},
        ],
        "rails": [],
    }
    (geom_dir / "nmos_inv.geom.json").write_text(json.dumps(geom_plan), encoding="utf-8")
    manifest_path = tmp_path / "pdk_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema": "cktir-eda/project-manifest/v1",
                "project_id": "demo_pdk_missing",
                "repo": "example/demo_pdk_missing",
                "commit": "0000000",
                "license": "Apache-2.0",
                "vendoring_allowed": True,
                "benchmark_set": "B",
                "tier": 1,
                "pdk": "sky130",
                "common_lib_paths": [],
                "blocks": [
                    {
                        "id": "nmos_inv",
                        "spice_path": "spice/nmos_inv.spice",
                        "top_module": "nmos_inv",
                        "lib_paths": [],
                        "geom_plan_dir": "geom/nmos_inv",
                        "ref_schematic_path": None,
                        "business_tb_spec": "nmos_inv:op",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("PDK_ROOT", str(tmp_path / "empty_pdk"))
    out_dir = tmp_path / "out"
    rc = runner.main(
        [
            "--manifest", str(manifest_path),
            "--gate", "g4",
            "--pre-gate-smoke-only",
            "--repo-root", str(repo_dir),
            "--out-dir", str(out_dir),
        ]
    )
    rep = json.loads((out_dir / "demo_pdk_missing_g4_report.json").read_text(encoding="utf-8"))
    if shutil.which("ngspice") is None:
        assert rep["status"] == "MISSING_NGSPICE"
        assert rc == 3
        return
    assert rc == 3
    assert rep["status"] == "MISSING_PDK_MODELS"
    assert rep["blocks"][0]["g4"]["status"] == "MISSING_PDK_MODELS"
    assert rep["blocks"][0]["g4"]["g4_ok"] is False
