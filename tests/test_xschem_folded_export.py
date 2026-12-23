"""Tests for Wave 2C (PR-E2): Xschem folded-array export & 1-WL SVS parity."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from cktir.model import Design, Device, DeviceArray, Instance, InstanceArray, Module, Port, PortBus
from cktir.schematic.api import ModuleGeometryPlan, PlacedSymbolPlan

from cktir_eda.backend_xschem import XschemBackend, fold_module_for_xschem, verify_xschem_extraction
from cktir_eda.xschem_sym import fold_module_port_buses, render_xschem_sym


def _build_sar_adc_12bit_design() -> Design:
    """Build a valid hierarchical 12-bit SAR ADC Design with folded array descriptors."""
    dac_sw = Module(
        name="DAC_SW",
        kind="subckt",
        ports={
            "IN": Port("IN", "in", "signal"),
            "VREF": Port("VREF", "in", "bias"),
            "SEL": Port("SEL", "in", "digital"),
            "OUT": Port("OUT", "out", "signal"),
            "VDD": Port("VDD", "inout", "power"),
            "VSS": Port("VSS", "inout", "ground"),
        },
        devices={
            "M1": Device("M1", "nmos", "svt", {"D": "OUT", "G": "SEL", "S": "IN", "B": "VSS"}, params={"w": "2u", "l": "180n"}),
            "M2": Device("M2", "pmos", "svt", {"D": "OUT", "G": "SEL", "S": "VREF", "B": "VDD"}, params={"w": "4u", "l": "180n"}),
        },
    )
    comp = Module(
        name="STRONGARM_COMP",
        kind="subckt",
        ports={
            "INP": Port("INP", "in", "signal"),
            "INN": Port("INN", "in", "signal"),
            "CLK": Port("CLK", "in", "clock"),
            "OUTP": Port("OUTP", "out", "digital"),
            "OUTN": Port("OUTN", "out", "digital"),
            "VDD": Port("VDD", "inout", "power"),
            "VSS": Port("VSS", "inout", "ground"),
        },
        devices={
            "M1": Device("M1", "nmos", "svt", {"D": "OUTP", "G": "INP", "S": "TAIL", "B": "VSS"}, params={"w": "4u", "l": "180n"}),
            "M2": Device("M2", "nmos", "svt", {"D": "OUTN", "G": "INN", "S": "TAIL", "B": "VSS"}, params={"w": "4u", "l": "180n"}),
            "MTAIL": Device("MTAIL", "nmos", "svt", {"D": "TAIL", "G": "CLK", "S": "VSS", "B": "VSS"}, params={"w": "8u", "l": "180n"}),
            "R1": Device("R1", "res", "", {"P": "VDD", "N": "OUTP"}, value="10k"),
            "R2": Device("R2", "res", "", {"P": "VDD", "N": "OUTN"}, value="10k"),
        },
    )
    ctrl_ports: dict[str, Port] = {
        "INP": Port("INP", "in", "digital"),
        "INN": Port("INN", "in", "digital"),
        "CLK": Port("CLK", "in", "clock"),
        "CTRL_P": Port("CTRL_P", "out", "digital"),
        "CTRL_N": Port("CTRL_N", "out", "digital"),
        "VDD": Port("VDD", "inout", "power"),
        "VSS": Port("VSS", "inout", "ground"),
    }
    ctrl_dout = tuple(f"DOUT<{i}>" for i in range(12))
    for dm in ctrl_dout:
        ctrl_ports[dm] = Port(dm, "out", "digital")
    ctrl = Module(
        name="SAR_CTRL_12B",
        kind="subckt",
        ports=ctrl_ports,
        devices={
            "M1": Device("M1", "nmos", "svt", {"D": "CTRL_P", "G": "INP", "S": "VSS", "B": "VSS"}, params={"w": "1u", "l": "180n"}),
            "M2": Device("M2", "nmos", "svt", {"D": "CTRL_N", "G": "INN", "S": "VSS", "B": "VSS"}, params={"w": "1u", "l": "180n"}),
            "R1": Device("R1", "res", "", {"P": "VDD", "N": "CTRL_P"}, value="20k"),
            "R2": Device("R2", "res", "", {"P": "VDD", "N": "CTRL_N"}, value="20k"),
        },
        port_buses=(PortBus("DOUT<0:11>", ctrl_dout, "out", "digital"),),
    )

    root_ports: dict[str, Port] = {
        "VDD": Port("VDD", "inout", "power"),
        "VSS": Port("VSS", "inout", "ground"),
        "VINP": Port("VINP", "in", "signal"),
        "VINN": Port("VINN", "in", "signal"),
        "VREF": Port("VREF", "in", "bias"),
        "CLK": Port("CLK", "in", "clock"),
    }
    for dm in ctrl_dout:
        root_ports[dm] = Port(dm, "out", "digital")

    devices: dict[str, Device] = {}
    cp_members: list[str] = []
    cn_members: list[str] = []
    for i in range(12):
        rp, rn = f"C_P<{i}>", f"C_N<{i}>"
        cp_members.append(rp)
        cn_members.append(rn)
        devices[rp] = Device(rp, "cap", "mim", {"P": "VTOP_P", "N": f"B_P<{i}>"}, value="1f")
        devices[rn] = Device(rn, "cap", "mim", {"P": "VTOP_N", "N": f"B_N<{i}>"}, value="1f")

    instances: dict[str, Instance] = {
        "XCOMP": Instance(
            "XCOMP", "STRONGARM_COMP",
            {"INP": "VTOP_P", "INN": "VTOP_N", "CLK": "CLK", "OUTP": "CMP_P", "OUTN": "CMP_N", "VDD": "VDD", "VSS": "VSS"},
        ),
        "XSAR_LOGIC": Instance(
            "XSAR_LOGIC", "SAR_CTRL_12B",
            {"INP": "CMP_P", "INN": "CMP_N", "CLK": "CLK", "CTRL_P": "CTRL_P<0:11>", "CTRL_N": "CTRL_N<0:11>", **{f"DOUT<{i}>": f"DOUT<{i}>" for i in range(12)}, "VDD": "VDD", "VSS": "VSS"},
        ),
    }
    swp_members: list[str] = []
    swn_members: list[str] = []
    for i in range(12):
        sp, sn = f"XSW_P<{i}>", f"XSW_N<{i}>"
        swp_members.append(sp)
        swn_members.append(sn)
        instances[sp] = Instance(sp, "DAC_SW", {"IN": "VINP", "VREF": "VREF", "SEL": f"CTRL_P<{i}>", "OUT": f"B_P<{i}>", "VDD": "VDD", "VSS": "VSS"})
        instances[sn] = Instance(sn, "DAC_SW", {"IN": "VINN", "VREF": "VREF", "SEL": f"CTRL_N<{i}>", "OUT": f"B_N<{i}>", "VDD": "VDD", "VSS": "VSS"})

    root = Module(
        name="SAR_ADC_12bit",
        kind="module",
        ports=root_ports,
        devices=devices,
        instances=instances,
        port_buses=(PortBus("DOUT<0:11>", ctrl_dout, "out", "digital"),),
        device_arrays=(
            DeviceArray("C_P<0:11>", "cap", "mim", tuple(cp_members), {"P": "VTOP_P", "N": "B_P<0:11>"}, value="1f", weight_mode="binary_weighted"),
            DeviceArray("C_N<0:11>", "cap", "mim", tuple(cn_members), {"P": "VTOP_N", "N": "B_N<0:11>"}, value="1f", weight_mode="binary_weighted"),
        ),
        instance_arrays=(
            InstanceArray("XSW_P<0:11>", "DAC_SW", tuple(swp_members), {"IN": "VINP", "VREF": "VREF", "SEL": "CTRL_P<0:11>", "OUT": "B_P<0:11>", "VDD": "VDD", "VSS": "VSS"}),
            InstanceArray("XSW_N<0:11>", "DAC_SW", tuple(swn_members), {"IN": "VINN", "VREF": "VREF", "SEL": "CTRL_N<0:11>", "OUT": "B_N<0:11>", "VDD": "VDD", "VSS": "VSS"}),
        ),
    )
    return Design(root=root, modules={"SAR_ADC_12bit": root, "DAC_SW": dac_sw, "STRONGARM_COMP": comp, "SAR_CTRL_12B": ctrl})


def test_fold_module_for_xschem_and_sym_buses() -> None:
    design = _build_sar_adc_12bit_design()
    folded_root = fold_module_for_xschem(design.root)
    assert set(folded_root.devices) == {"C_P<0:11>", "C_N<0:11>"}
    assert set(folded_root.instances) == {"XSW_P<0:11>", "XSW_N<0:11>", "XCOMP", "XSAR_LOGIC"}
    assert "DOUT<0:11>" in folded_root.ports
    assert "DOUT<0>" not in folded_root.ports

    ctrl_folded = fold_module_port_buses(design.modules["SAR_CTRL_12B"])
    assert "DOUT<0:11>" in ctrl_folded.ports
    sym_text, offs = render_xschem_sym(design.modules["SAR_CTRL_12B"], fold_buses=True)
    assert "name=DOUT<0:11>" in sym_text
    assert "DOUT<0:11>" in offs
    assert "DOUT<0>" not in offs


def test_xschem_materialize_folded_array_from_geometry_plan_passes_svs(tmp_path: Path) -> None:
    design = _build_sar_adc_12bit_design()
    folded_plan = ModuleGeometryPlan(
        module_name="SAR_ADC_12bit",
        grid_step=20.0,
        wires=(),
        placements={
            "C_P<0:11>": PlacedSymbolPlan("C_P<0:11>", 360.0, 120.0, "R0"),
            "C_N<0:11>": PlacedSymbolPlan("C_N<0:11>", 360.0, 320.0, "R0"),
            "XSW_P<0:11>": PlacedSymbolPlan("XSW_P<0:11>", 120.0, 120.0, "R0"),
            "XSW_N<0:11>": PlacedSymbolPlan("XSW_N<0:11>", 120.0, 320.0, "R0"),
            "XCOMP": PlacedSymbolPlan("XCOMP", 600.0, 220.0, "R0"),
            "XSAR_LOGIC": PlacedSymbolPlan("XSAR_LOGIC", 880.0, 220.0, "R0"),
        },
    )

    out_dir = tmp_path / "xschem_folded"
    backend = XschemBackend()
    written = backend.materialize(design, out_dir, geometry_plan={"SAR_ADC_12bit": folded_plan})
    sch_path = out_dir / "SAR_ADC_12bit.sch"
    assert sch_path in written
    sch_text = sch_path.read_text(encoding="utf-8")

    # Compact bused instances & devices materialized (no expanded scalar C_P<0> / XSW_P<0>)
    assert "name=C_P<0:11>" in sch_text
    assert "name=C_N<0:11>" in sch_text
    assert "name=XSW_P<0:11>" in sch_text
    assert "name=XSW_N<0:11>" in sch_text
    assert "lab=DOUT<0:11>" in sch_text
    assert "name=C_P<0>" not in sch_text
    assert "name=XSW_P<0>" not in sch_text

    # 1-WL SVS verification against the folded reference design
    folded_mods = {mname: fold_module_for_xschem(m, sub_modules=design.modules) for mname, m in design.modules.items()}
    folded_design = replace(design, root=folded_mods[design.root.name], modules=folded_mods)
    svs = verify_xschem_extraction(folded_design, sch_path, tmp_path / "svs_work")
    assert svs.equivalent is True, f"Folded Xschem 1-WL SVS failed: {svs}"


def test_fold_module_for_xschem_preserves_internal_bus_net_name() -> None:
    bp_members = tuple(f"B_P<{i}>" for i in range(8))
    sub_ports = {"VDD": Port("VDD", "inout", "power"), "VSS": Port("VSS", "inout", "ground")}
    for m in bp_members:
        sub_ports[m] = Port(m, "in", "digital")
    sub = Module(
        name="CHILD_BUS",
        kind="module",
        ports=sub_ports,
        devices={"M1": Device("M1", "nmos", "svt", {"D": "VDD", "G": "B_P<0>", "S": "VSS", "B": "VSS"})},
        port_buses=(PortBus("B_P<0:7>", bp_members, "in", "digital"),),
    )
    parent = Module(
        name="PARENT_TOP",
        kind="module",
        ports={"VDD": Port("VDD", "inout", "power"), "VSS": Port("VSS", "inout", "ground")},
        instances={
            "XSUB": Instance(
                "XSUB",
                "CHILD_BUS",
                {"VDD": "VDD", "VSS": "VSS", **{f"B_P<{i}>": f"INT_CTRL<{i}>" for i in range(8)}},
            ),
        },
        port_buses=(PortBus("DUMMY<0:1>", ("DUMMY<0>", "DUMMY<1>"), "out", "digital"),),
    )
    folded = fold_module_for_xschem(parent, sub_modules={"CHILD_BUS": sub})
    assert folded.instances["XSUB"].pin_bindings["B_P<0:7>"] == "INT_CTRL<0:7>"
    assert folded.instances["XSUB"].pin_bindings["B_P<0:7>"] != "B_P<0:7>"
