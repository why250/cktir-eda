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
