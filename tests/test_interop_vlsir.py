"""Self-contained tests for cktir_eda.interop_vlsir (VLSIR dict & duck-typed Protobuf bridge)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from cktir import check_svs, parse_design_dict

from cktir_eda import (
    VLSIR_PRIMITIVES_DOMAIN,
    VlsirUnavailableError,
    design_to_vlsir_dict,
    export_vlsir_proto,
    vlsir_dict_to_design,
    vlsir_package_to_design,
)


def _sample_diff_stage_design():
    design = parse_design_dict({
        "$schema": "cktir/v0.2",
        "module": "DIFF_STAGE",
        "params": {"W_IN": "10u", "L_IN": "180n"},
        "ports": {
            "INP": "in",
            "INN": "in",
            "OUTP": "out",
            "OUTN": "out",
            "VTAIL": "in bias",
            "VDD": "inout power",
            "VSS": "inout power",
        },
        "devices": {
            "M1": "nmos.svt (OUTN INP TAIL B=VSS) w={W_IN} l={L_IN}",
            "M2": "nmos.svt (OUTP INN TAIL B=VSS) w={W_IN} l={L_IN}",
            "M3": "nmos.svt (TAIL VTAIL VSS B=VSS) w=20u l=360n",
            "R1": "res (VDD OUTN) 5k",
            "R2": "res (VDD OUTP) 5k",
        },
        "constraints": {"match": [["M1", "M2"], ["R1", "R2"]]},
    })
    assert design.ok, design.diagnostics
    return design


def test_vlsir_dict_roundtrip_preserves_1wl_svs() -> None:
    orig = _sample_diff_stage_design()
    pkg_dict = design_to_vlsir_dict(orig)
    assert pkg_dict["domain"] == "cktir"
    assert pkg_dict["top"] == "DIFF_STAGE"
    assert len(pkg_dict["modules"]) == 1
    assert any(
        i["module"].get("external", {}).get("domain") == VLSIR_PRIMITIVES_DOMAIN
        for i in pkg_dict["modules"][0]["instances"]
    )

    restored = vlsir_dict_to_design(pkg_dict)
    assert restored.ok
    assert check_svs(orig, restored).equivalent is True


def test_vlsir_duck_typed_protobuf_roundtrip_and_missing_extra(tmp_path) -> None:
    orig = _sample_diff_stage_design()
    pkg_dict = design_to_vlsir_dict(orig)

    class _FakeModRef:
        def __init__(self, d: dict) -> None:
            self._d = d
            if "external" in d:
                self.external = SimpleNamespace(**d["external"])
            else:
                self.local = d["local"]

        def WhichOneof(self, _field: str) -> str:
            return "external" if "external" in self._d else "local"

    fake_modules = []
    for m in pkg_dict["modules"]:
        fake_insts = [
            SimpleNamespace(
                name=i["name"],
                module=_FakeModRef(i["module"]),
                parameters=[SimpleNamespace(name=p["name"], value=SimpleNamespace(string_value=p["value"])) for p in i["parameters"]],
                connections=[SimpleNamespace(portname=c["portname"], target=SimpleNamespace(sig=c["target"]["sig"])) for c in i["connections"]],
            )
            for i in m["instances"]
        ]
        fake_modules.append(
            SimpleNamespace(
                name=m["name"],
                ports=[SimpleNamespace(direction=p["direction"], signal=p["signal"]) for p in m["ports"]],
                signals=[SimpleNamespace(name=s["name"], width=s["width"]) for s in m["signals"]],
                parameters=[SimpleNamespace(name=p["name"], value=SimpleNamespace(string_value=p["value"])) for p in m["parameters"]],
                instances=fake_insts,
            )
        )
    fake_pkg = SimpleNamespace(domain="cktir", modules=fake_modules)
    restored = vlsir_package_to_design(fake_pkg)
    assert restored.ok
    assert check_svs(orig, restored).equivalent is True

    # Without vlsir installed, export_vlsir_proto raises VlsirUnavailableError with install hint
    try:
        import vlsir  # noqa: F401
    except ImportError:
        with pytest.raises(VlsirUnavailableError, match="cktir\\[vlsir\\]"):
            export_vlsir_proto(orig, tmp_path / "out.pb")
