"""EDA-agnostic pure-fidelity geometry translation kernel (Layer A).

Translates an approved upstream ``ModuleGeometryPlan v2`` into an immutable target-EDA
``MaterializedSheetPlan`` + ``FidelityMetrics`` through the ``EdaSymbolProfile`` protocol.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import replace

from cktir.model import Module
from cktir.motifs import classify_rails

from ._eda_routing import ModuleGeometryPlan
from .fidelity_origin import (
    align_coaxial_parallel_groups,
    infer_pin_approach_axes,
    nudge_overlapping_footprints,
    select_best_d4_orient,
    solve_optimal_device_origin,
    transform_bbox,
)
from .fidelity_routes import (
    ReanchorResult,
    TransposedPinPair,
    _pt_on_ortho_seg,
    _seg_hits_foreign_pin,
    _segs_short_collide,
    detect_transposed_side_pairs,
    join_renamed_net_islands,
    merge_and_reanchor_net_routes,
    remap_lock_nets_to_ir_pins,
)
from .fidelity_types import (
    D4_ORIENTS,
    EdaSymbolProfile,
    FidelityMetrics,
    MaterializedBulkTie,
    MaterializedMarker,
    MaterializedPlacement,
    MaterializedPortStub,
    MaterializedRail,
    MaterializedSheetPlan,
    MaterializedWire,
    NativeSymbolMetrics,
    PinApproach,
    apply_d4,
    is_on_grid,
    snap_to_grid,
)

__all__ = [
    "D4_ORIENTS",
    "EdaSymbolProfile",
    "FidelityMetrics",
    "MaterializedBulkTie",
    "MaterializedMarker",
    "MaterializedPlacement",
    "MaterializedPortStub",
    "MaterializedRail",
    "MaterializedSheetPlan",
    "MaterializedWire",
    "NativeSymbolMetrics",
    "PinApproach",
    "ReanchorResult",
    "TransposedPinPair",
    "apply_d4",
    "infer_pin_approach_axes",
    "is_on_grid",
    "merge_and_reanchor_net_routes",
    "nudge_overlapping_footprints",
    "snap_to_grid",
    "solve_optimal_device_origin",
    "translate_module_fidelity",
]


def _scale_pt(x: float, y: float, scale: float, y_sign: float) -> tuple[float, float]:
    return (round(x * scale, 4), round(y * scale * y_sign, 4))


def _lookup_pin_val(pin_map: Mapping[str, object], pin_name: str) -> object | None:
    if pin_name in pin_map:
        return pin_map[pin_name]
    low = pin_name.lower()
    for k, v in pin_map.items():
        if k.lower() == low:
            return v
    return None


def _lookup_pin_net(pin_map: Mapping[str, str], pin_name: str) -> str | None:
    val = _lookup_pin_val(pin_map, pin_name)
    return val if isinstance(val, str) else None


_D4_ORIENTS = ("R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90")


def _select_subckt_orient_and_pins(
    ox: float,
    oy: float,
    base_orient: str,
    pin_offsets: Mapping[str, tuple[float, float]],
    up_pins: Mapping[str, tuple[float, float]],
    vpins_ci: set[str],
) -> tuple[str, dict[str, tuple[float, float]]]:
    def _pw(o: str) -> dict[str, tuple[float, float]]:
        return {
            pn: (round(ox + apply_d4(dx, dy, o)[0], 4), round(oy + apply_d4(dx, dy, o)[1], 4))
            for pn, (dx, dy) in pin_offsets.items()
        }

    def _score(o: str) -> tuple[int, float, int]:
        pw = _pw(o)
        mism, l1 = 0, 0.0
        for pn, upt in up_pins.items():
            if pn.lower() in vpins_ci:
                continue
            npt = _lookup_pin_val(pw, pn)
            if isinstance(npt, tuple):
                err = abs(npt[0] - upt[0]) + abs(npt[1] - upt[1])
                if abs(npt[0] - upt[0]) > 1e-3 or abs(npt[1] - upt[1]) > 1e-3:
                    mism += 1
                l1 += err
        return (mism, round(l1, 4), 0 if o == base_orient else 1)

    chosen = base_orient
    if _score(chosen)[0] > 0:
        chosen = min(_D4_ORIENTS, key=_score)
    return chosen, _pw(chosen)


def translate_module_fidelity(
    mod: Module,
    plan: ModuleGeometryPlan,
    profile: EdaSymbolProfile,
    *,
    cktir_version: str = "",
) -> MaterializedSheetPlan:
    """Translate *plan* into target-EDA coordinates via *profile* with 0 auto-layout fallback."""
    scale = float(profile.scale)
    major_grid = float(profile.major_grid)
    snap_grid = float(profile.snap_grid)
    y_sign = float(profile.y_axis_sign)

    net_name_map: dict[str, str] = {}

    def _snet(raw: str) -> str:
        if raw not in net_name_map:
            net_name_map[raw] = profile.sanitize_net_name(raw)
        return net_name_map[raw]

    power_rails, ground_rails = classify_rails(mod)
    approaches = infer_pin_approach_axes(plan, scale=scale, y_axis_sign=y_sign)

    placements_list: list[MaterializedPlacement] = []
    upstream_pins_by_ref: dict[str, dict[str, tuple[float, float]]] = {}
    ref_pin_nets: dict[str, dict[str, str]] = {}
    native_by_ref: dict[str, NativeSymbolMetrics] = {}
    virtual_attr_pin_refs: dict[str, frozenset[str]] = {}
    virtual_attr_pin_pts: set[tuple[str, tuple[float, float]]] = set()
    subckt_mismatch_cnt = 0

    # 1. Subcircuit instances: exact scaled origin + upstream D4 orient (0 offset error by construction)
    for iname, inst in mod.instances.items():
        gp = plan.placements.get(iname) or plan.placements.get(f"inst:{iname}")
        if gp is None:
            raise ValueError(f"Module '{mod.name}' missing upstream placement for instance '{iname}'.")
        native = profile.resolve_subcircuit_symbol(inst)
        native_by_ref[iname] = native
        vpins_ci = {vp.lower() for vp in native.virtual_attr_pins}
        if vpins_ci:
            virtual_attr_pin_refs[iname] = frozenset(vpins_ci)
        orient = str(gp.orient or "R0").upper()
        ox = snap_to_grid(gp.x * scale, snap_grid)
        oy = snap_to_grid(gp.y * scale * y_sign, snap_grid)
        up_pins = {pn: _scale_pt(px, py, scale, y_sign) for pn, (px, py) in gp.pins}

        orient, pin_world = _select_subckt_orient_and_pins(ox, oy, orient, native.pin_offsets, up_pins, vpins_ci)
        upstream_pins_by_ref[iname] = up_pins
        for pn, upt in up_pins.items():
            if pn.lower() in vpins_ci:
                bound_net = _lookup_pin_net(inst.pin_bindings, pn)
                if bound_net:
                    virtual_attr_pin_pts.add((_snet(bound_net), upt))
                virtual_attr_pin_pts.add((_snet(pn), upt))
                continue
            npt = _lookup_pin_val(pin_world, pn)
            if isinstance(npt, tuple) and (abs(npt[0] - upt[0]) > 1e-3 or abs(npt[1] - upt[1]) > 1e-3):
                subckt_mismatch_cnt += 1
        ref_pin_nets[iname] = {pn: _snet(net) for pn, net in inst.pin_bindings.items()}
        placements_list.append(
            MaterializedPlacement(
                ref=iname,
                sym_path=native.sym_path,
                x=ox,
                y=oy,
                orient=orient,
                is_instance=True,
                pin_world=pin_world,
                body_world=transform_bbox(native.body_bbox, ox, oy, orient),
                attrs=native.attrs,
            )
        )

    # 2. Primitive devices: D4 orientation (with convex_normal tie-breaking) + decoupled XY zero-jog origin
    upstream_origins: dict[str, tuple[float, float]] = {}
    native_bodies: dict[str, tuple[float, float, float, float]] = {}
    mutual_idx = 0
    for ref, dev in mod.devices.items():
        gp = plan.placements.get(ref)
        if gp is None and dev.kind == "mutual" and not dev.pins:
            native = profile.resolve_device_symbol(ref, dev)
            native_by_ref[ref] = native
            ox = snap_to_grid(mutual_idx * 120.0, major_grid)
            oy = snap_to_grid(-80.0, major_grid)
            mutual_idx += 1
            placements_list.append(
                MaterializedPlacement(
                    ref=ref,
                    sym_path=native.sym_path,
                    x=ox,
                    y=oy,
                    orient="R0",
                    is_instance=False,
                    pin_world={},
                    body_world=transform_bbox(native.body_bbox, ox, oy, "R0"),
                    attrs=native.attrs,
                )
            )
            continue
        if gp is None:
            raise ValueError(f"Module '{mod.name}' missing upstream placement for device '{ref}'.")
        native = profile.resolve_device_symbol(ref, dev)
        native_by_ref[ref] = native
        orient = select_best_d4_orient(gp, native, scale=scale, y_axis_sign=y_sign)
        t_offs = {pn: apply_d4(dx, dy, orient) for pn, (dx, dy) in native.pin_offsets.items()}
        up_pins = {pn: _scale_pt(px, py, scale, y_sign) for pn, (px, py) in (getattr(gp, "pins", ()) or ())}
        dev_apps = {pn: approaches[(ref, pn)] for pn in up_pins if (ref, pn) in approaches}
        up_origin = _scale_pt(gp.x, gp.y, scale, y_sign)
        ox, oy = solve_optimal_device_origin(
            up_origin,
            up_pins,
            t_offs,
            dev_apps,
            major_grid=major_grid,
            snap_grid=snap_grid,
        )
        upstream_origins[ref] = up_origin
        native_bodies[ref] = native.body_bbox
        pin_world = {pn: (round(ox + dx, 4), round(oy + dy, 4)) for pn, (dx, dy) in t_offs.items()}
        upstream_pins_by_ref[ref] = up_pins
        ref_pin_nets[ref] = {pn: _snet(net) for pn, net in dev.pins.items()}
        placements_list.append(
            MaterializedPlacement(
                ref=ref,
                sym_path=native.sym_path,
                x=ox,
                y=oy,
                orient=orient,
                is_instance=False,
                pin_world=pin_world,
                body_world=transform_bbox(native.body_bbox, ox, oy, orient),
                attrs=native.attrs,
            )
        )

    # 2b. Coaxial parallel 2-pin device alignment (keeps bridge/shunt pairs centered together)
    placements_list = align_coaxial_parallel_groups(
        placements_list, ref_pin_nets, upstream_origins, native_bodies, major_grid=major_grid,
    )

    # 3. Overlap-only footprint nudge. Use optional clearance boxes so IHP
    # parameter text can separate devices without widening collision body_bbox.
    nudge_input = []
    for pl in placements_list:
        native = native_by_ref.get(pl.ref)
        box = native.clearance_bbox if native is not None and native.clearance_bbox is not None else None
        nudge_input.append(replace(pl, body_world=transform_bbox(box, pl.x, pl.y, pl.orient)) if box else pl)
    placements_list, nudge_cnt = nudge_overlapping_footprints(
        nudge_input, major_grid=major_grid, snap_grid=snap_grid,
    )
    placements_list = [
        replace(pl, body_world=transform_bbox(native_by_ref[pl.ref].body_bbox, pl.x, pl.y, pl.orient))
        if pl.ref in native_by_ref else pl
        for pl in placements_list
    ]
    pl_by_ref = {pl.ref: pl for pl in placements_list}

    # 4. Collect pin shifts, all_pin_nets, and transposed side pairs
    pin_shifts_by_net: dict[str, list[tuple[tuple[float, float], tuple[float, float]]]] = defaultdict(list)
    all_pin_nets: dict[tuple[float, float], set[str]] = defaultdict(set)
    protected_by_net: dict[str, set[tuple[float, float]]] = defaultdict(set)
    for pl in placements_list:
        up_map = upstream_pins_by_ref.get(pl.ref, {})
        p_nets = ref_pin_nets.get(pl.ref, {})
        for pn, nxy in pl.pin_world.items():
            net = _lookup_pin_net(p_nets, pn)
            if not net:
                continue
            all_pin_nets[nxy].add(net)
            protected_by_net[net].add(nxy)
            up_pt = _lookup_pin_val(up_map, pn)
            if isinstance(up_pt, tuple):
                pin_shifts_by_net[net].append((up_pt, nxy))
                protected_by_net[net].add(up_pt)

    transposed_pairs = detect_transposed_side_pairs(placements_list, upstream_pins_by_ref)

    # 5. Scale upstream wires + continuous rails into net_segments
    net_segments: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)
    for raw_net, segs in plan.wires.items():
        snet = _snet(raw_net)
        for x1, y1, x2, y2 in segs:
            p1 = _scale_pt(x1, y1, scale, y_sign)
            p2 = _scale_pt(x2, y2, scale, y_sign)
            if p1 != p2:
                net_segments[snet].append((p1[0], p1[1], p2[0], p2[1]))

    # 5b. Relabel stale lockfile nets whose wire vertices sit on IR device pins.
    pin_nets_at_upstream: dict[tuple[float, float], str] = {}
    for ref, up_pins in upstream_pins_by_ref.items():
        p_nets = ref_pin_nets.get(ref, {})
        for pn, upt in up_pins.items():
            net = _lookup_pin_net(p_nets, pn)
            if net:
                pin_nets_at_upstream[(round(upt[0], 4), round(upt[1], 4))] = net
    remapped_nets, renamed_dests = remap_lock_nets_to_ir_pins(net_segments, pin_nets_at_upstream)
    net_segments = defaultdict(list, remapped_nets)
    join_renamed_net_islands(net_segments, renamed_dests, all_pin_nets)

    rails_out: list[MaterializedRail] = []
    rail_net_set: set[str] = set()
    for rail in getattr(plan, "rails", ()) or ():
        snet = _snet(rail.net)
        rail_net_set.add(snet)
        ry = snap_to_grid(rail.y * scale * y_sign, snap_grid)
        rx0 = snap_to_grid(rail.x_span[0] * scale, snap_grid)
        rx1 = snap_to_grid(rail.x_span[1] * scale, snap_grid)
        rmx = snap_to_grid(rail.marker_x * scale, snap_grid)
        # Ensure continuous horizontal rail spans all tapped native pins (skip attribute-only virtual pins)
        active_taps: list[tuple[str, str]] = []
        for tref, tpin in rail.taps:
            if tpin.lower() in virtual_attr_pin_refs.get(tref, frozenset()):
                continue
            active_taps.append((tref, tpin))
            pl = pl_by_ref.get(tref)
            tpt = _lookup_pin_val(pl.pin_world, tpin) if pl else None
            if isinstance(tpt, tuple):
                tx, ty = tpt
                rx0, rx1 = min(rx0, tx), max(rx1, tx)
                if abs(ty - ry) > 1e-4:
                    net_segments[snet].append((tx, ty, tx, ry))
                protected_by_net[snet].add((tx, ry))
        if abs(rx1 - rx0) > 1e-4:
            net_segments[snet].append((rx0, ry, rx1, ry))
        protected_by_net[snet].add((rmx, ry))
        rails_out.append(MaterializedRail(net=snet, role=rail.role, y=ry, x_span=(rx0, rx1), marker_x=rmx, taps=tuple(active_taps)))

    # Protect stub anchors so collinear merge never swallows a port/stub tap
    shift_lookup_by_net = {
        net: {up: nat for up, nat in pairs}
        for net, pairs in pin_shifts_by_net.items()
    }
    port_stubs_out: list[MaterializedPortStub] = []
    for stub in getattr(plan, "stubs", ()) or ():
        snet = _snet(stub.net)
        anc = _scale_pt(stub.anchor[0], stub.anchor[1], scale, y_sign)
        tip = _scale_pt(stub.tip[0], stub.tip[1], scale, y_sign)
        nat_anc = shift_lookup_by_net.get(snet, {}).get(anc, anc)
        # Preserve stub vector length/direction from actual native anchor
        dx, dy = tip[0] - anc[0], tip[1] - anc[1]
        nat_tip = (snap_to_grid(nat_anc[0] + dx, snap_grid), snap_to_grid(nat_anc[1] + dy, snap_grid))
        protected_by_net[snet].add(anc)
        protected_by_net[snet].add(nat_anc)
        pdir = mod.ports[stub.net].direction if stub.net in mod.ports else "inout"
        port_stubs_out.append(MaterializedPortStub(net=snet, direction=pdir, anchor=nat_anc, tip=nat_tip))

    # 6. Run 3-stage route preservation & re-anchoring
    reanchor = merge_and_reanchor_net_routes(
        net_segments,
        pin_shifts_by_net,
        protected_pts_by_net=protected_by_net,
        all_pin_nets=all_pin_nets,
        rail_nets=rail_net_set,
        transposed_pairs=transposed_pairs,
        snap_grid=snap_grid,
    )
    # Validate non-fallback port stubs against foreign pins, re-anchored wires, and other stubs
    validated_stubs: list[MaterializedPortStub] = []
    accepted_stub_segs: list[tuple[str, tuple[float, float, float, float]]] = []

    def _stub_seg_conflicts(snet: str, seg: tuple[float, float, float, float]) -> bool:
        if all_pin_nets and _seg_hits_foreign_pin(seg, snet, all_pin_nets):
            return True
        if any(w.net != snet and _segs_short_collide(seg, (w.x1, w.y1, w.x2, w.y2)) for w in reanchor.wires):
            return True
        return any(on != snet and _segs_short_collide(seg, oseg) for on, oseg in accepted_stub_segs)

    for st in port_stubs_out:
        ax, ay = st.anchor
        tx, ty = st.tip
        if (ax, ay) == (tx, ty) or not _stub_seg_conflicts(st.net, (ax, ay, tx, ty)):
            validated_stubs.append(st)
            if (ax, ay) != (tx, ty):
                accepted_stub_segs.append((st.net, (ax, ay, tx, ty)))
            continue
        step = max(abs(tx - ax), abs(ty - ay), major_grid)
        chosen: tuple[float, float] | None = None
        for cdx, cdy in ((step, 0.0), (-step, 0.0), (0.0, -step), (0.0, step)):
            cand = (snap_to_grid(ax + cdx, snap_grid), snap_to_grid(ay + cdy, snap_grid))
            if cand != (ax, ay) and not _stub_seg_conflicts(st.net, (ax, ay, cand[0], cand[1])):
                chosen = cand
                break
        if chosen is None:
            chosen = (ax, ay)
        validated_stubs.append(
            MaterializedPortStub(
                net=st.net,
                direction=st.direction,
                anchor=st.anchor,
                tip=chosen,
                is_fallback=st.is_fallback,
            )
        )
        if chosen != (ax, ay):
            accepted_stub_segs.append((st.net, (ax, ay, chosen[0], chosen[1])))
    port_stubs_out = validated_stubs
    seen_fb: set[tuple[str, tuple[float, float]]] = set()
    for fnet, fanc, ftip in reanchor.fallback_stubs:
        for fpt in (fanc, ftip):
            if (fnet, fpt) in seen_fb:
                continue
            # Never drop a fallback lab_pin onto a foreign pin or foreign wire (would short nets)
            if any(fn != fnet for fn in all_pin_nets.get(fpt, ())):
                continue
            if any(w.net != fnet and _pt_on_ortho_seg(fpt[0], fpt[1], (w.x1, w.y1, w.x2, w.y2)) for w in reanchor.wires):
                continue
            seen_fb.add((fnet, fpt))
            port_stubs_out.append(MaterializedPortStub(net=fnet, direction="inout", anchor=fpt, tip=fpt, is_fallback=True))

    # 6b. Attach lab_pin stubs to extra native PDK pins absent from 2-pin upstream symbols (e.g., svaricap CTRL)
    for pl in placements_list:
        if pl.is_instance:
            continue
        up_p = upstream_pins_by_ref.get(pl.ref, {})
        pin_nets = ref_pin_nets.get(pl.ref, {})
        for pn, fpt in pl.pin_world.items():
            if _lookup_pin_val(up_p, pn) is not None or pn.upper() in ("B", "SUB"):
                continue
            fnet = _lookup_pin_net(pin_nets, pn)
            if not fnet or (fnet, fpt) in seen_fb:
                continue
            if any(w.net == fnet and _pt_on_ortho_seg(fpt[0], fpt[1], (w.x1, w.y1, w.x2, w.y2)) for w in reanchor.wires):
                continue
            if any(fn != fnet for fn in all_pin_nets.get(fpt, ())):
                continue
            if any(w.net != fnet and _pt_on_ortho_seg(fpt[0], fpt[1], (w.x1, w.y1, w.x2, w.y2)) for w in reanchor.wires):
                continue
            seen_fb.add((fnet, fpt))
            port_stubs_out.append(MaterializedPortStub(net=fnet, direction="inout", anchor=fpt, tip=fpt, is_fallback=True))

    # 7. Normalize markers & implicit bulk ties (skip markers attached to attribute-only virtual pins)
    markers_out: list[MaterializedMarker] = []
    for mk in getattr(plan, "markers", ()) or ():
        snet = _snet(mk.net)
        anc = _scale_pt(mk.anchor[0], mk.anchor[1], scale, y_sign)
        if (snet, anc) in virtual_attr_pin_pts:
            continue
        tip = _scale_pt(mk.tip[0], mk.tip[1], scale, y_sign)
        nat_anc = shift_lookup_by_net.get(snet, {}).get(anc, anc)
        if (snet, nat_anc) in virtual_attr_pin_pts:
            continue
        dx, dy = tip[0] - anc[0], tip[1] - anc[1]
        nat_tip = (snap_to_grid(nat_anc[0] + dx, snap_grid), snap_to_grid(nat_anc[1] + dy, snap_grid))
        def _tip_conflicts(pt: tuple[float, float], target_net: str = snet) -> bool:
            if any(fn != target_net for fn in all_pin_nets.get(pt, ())):
                return True
            return any(
                w.net != target_net and _pt_on_ortho_seg(pt[0], pt[1], (w.x1, w.y1, w.x2, w.y2))
                for w in reanchor.wires
            )
        if _tip_conflicts(nat_tip):
            step = max(abs(dx), abs(dy), major_grid)
            for cdx, cdy in ((-step, 0.0), (step, 0.0), (0.0, -step), (0.0, step)):
                cand = (snap_to_grid(nat_anc[0] + cdx, snap_grid), snap_to_grid(nat_anc[1] + cdy, snap_grid))
                if not _tip_conflicts(cand):
                    nat_tip = cand
                    break
        markers_out.append(MaterializedMarker(net=snet, role=mk.role, anchor=nat_anc, tip=nat_tip))

    bulk_ties_out: list[MaterializedBulkTie] = []
    for tie in getattr(plan, "implicit_ties", ()) or ():
        pl = pl_by_ref.get(tie.ref)
        if pl is None:
            continue
        pos = _lookup_pin_val(pl.pin_world, tie.pin)
        if not isinstance(pos, tuple):
            continue
        snet = _snet(tie.net)
        role = "power" if (tie.net in power_rails or tie.net.lower().startswith("vdd")) else (
            "ground" if (tie.net in ground_rails or tie.net.lower() in {"vss", "gnd", "sub", "0"}) else "ground"
        )
        bulk_ties_out.append(MaterializedBulkTie(ref=tie.ref, pin=tie.pin, net=snet, pos=pos, role=role))

    # 7b. Ensure no device bulk pin (B/SUB) is left completely unconnected (prevents Xschem undriven #netN rc=10).
    connected_pts: set[tuple[float, float]] = set()
    for w in reanchor.wires:
        connected_pts.add((w.x1, w.y1))
        connected_pts.add((w.x2, w.y2))
    for st in port_stubs_out:
        connected_pts.add(st.anchor)
        connected_pts.add(st.tip)
    for bt in bulk_ties_out:
        connected_pts.add(bt.pos)
    for mk in markers_out:
        connected_pts.add(mk.anchor)
    for pl in placements_list:
        if pl.is_instance:
            continue
        pin_nets = ref_pin_nets.get(pl.ref, {})
        for pn in ("B", "SUB"):
            pos = pl.pin_world.get(pn)
            raw_net = pin_nets.get(pn)
            if pos is None or not raw_net:
                continue
            if pos in connected_pts:
                continue
            if any(w.net == _snet(raw_net) and _pt_on_ortho_seg(pos[0], pos[1], (w.x1, w.y1, w.x2, w.y2)) for w in reanchor.wires):
                continue
            snet = _snet(raw_net)
            low_n = raw_net.lower()
            if raw_net in power_rails or low_n.startswith("vdd"):
                bulk_ties_out.append(MaterializedBulkTie(ref=pl.ref, pin=pn, net=snet, pos=pos, role="power"))
            elif raw_net in ground_rails or low_n in {"vss", "gnd", "sub", "0"}:
                bulk_ties_out.append(MaterializedBulkTie(ref=pl.ref, pin=pn, net=snet, pos=pos, role="ground"))
            else:
                port_stubs_out.append(MaterializedPortStub(net=snet, direction="inout", anchor=pos, tip=pos, is_fallback=True))
            connected_pts.add(pos)

    # 7c. Label any remaining unconnected device pin with its IR net so stale lockfile
    # net names cannot leave conduction pins floating after native pin re-anchoring.
    for pl in placements_list:
        pin_nets = ref_pin_nets.get(pl.ref, {})
        for pn, pos in pl.pin_world.items():
            raw_net = pin_nets.get(pn) or _lookup_pin_net(pin_nets, pn)
            if not raw_net:
                continue
            if pos in connected_pts:
                continue
            snet = _snet(raw_net)
            if any(w.net == snet and _pt_on_ortho_seg(pos[0], pos[1], (w.x1, w.y1, w.x2, w.y2)) for w in reanchor.wires):
                continue
            if any(fn != snet for fn in all_pin_nets.get(pos, ())):
                continue
            port_stubs_out.append(MaterializedPortStub(net=snet, direction="inout", anchor=pos, tip=pos, is_fallback=True))
            connected_pts.add(pos)

    # 7d. Move zero-length fallback lab_pins off the device pin so labels clear sg13g2_pr text.
    pin_origin: dict[tuple[float, float], tuple[float, float]] = {}
    for pl in placements_list:
        for pos in pl.pin_world.values():
            pin_origin[pos] = (pl.x, pl.y)
    occupied_tips = {st.tip for st in port_stubs_out}
    extended_stubs: list[MaterializedPortStub] = []
    for st in port_stubs_out:
        if not st.is_fallback or st.tip != st.anchor:
            extended_stubs.append(st)
            continue
        ax, ay = st.anchor
        ox, oy = pin_origin.get(st.anchor, st.anchor)
        outward_x = 1.0 if ax >= ox else -1.0
        outward_y = 1.0 if ay >= oy else -1.0
        signs = ((outward_x, 0.0), (0.0, outward_y), (-outward_x, 0.0), (0.0, -outward_y))
        chosen = st.tip
        for dist in (40.0, 60.0, 20.0):
            for sx, sy in signs:
                cand = (snap_to_grid(ax + sx * dist, snap_grid), snap_to_grid(ay + sy * dist, snap_grid))
                if cand == (ax, ay) or cand in occupied_tips or cand in all_pin_nets:
                    continue
                if _stub_seg_conflicts(st.net, (ax, ay, cand[0], cand[1])):
                    continue
                chosen = cand
                break
            if chosen != st.tip:
                break
        occupied_tips.add(chosen)
        if chosen != st.anchor:
            accepted_stub_segs.append((st.net, (ax, ay, chosen[0], chosen[1])))
        extended_stubs.append(MaterializedPortStub(net=st.net, direction=st.direction, anchor=st.anchor, tip=chosen, is_fallback=True))
    port_stubs_out = extended_stubs

    # 8. Compute FidelityMetrics
    wired_pts: set[tuple[float, float]] = set()
    for w in reanchor.wires:
        wired_pts.add((w.x1, w.y1))
        wired_pts.add((w.x2, w.y2))
    if len(placements_list) == 1:
        for _, (sx1, sy1, sx2, sy2) in accepted_stub_segs:
            if (sx1, sy1) != (sx2, sy2):
                wired_pts.add((sx1, sy1))
                wired_pts.add((sx2, sy2))
    stub_pts = {s.anchor for s in port_stubs_out}
    isolated_cnt = 0
    for pl in placements_list:
        p_pts = set(pl.pin_world.values())
        if (p_pts & stub_pts) and not (p_pts & wired_pts):
            isolated_cnt += 1

    preserved_ratio = (
        round(reanchor.preserved_net_count / reanchor.total_input_net_count, 4)
        if reanchor.total_input_net_count > 0
        else 1.0
    )
    metrics = FidelityMetrics(
        upstream_wire_preserved_ratio=preserved_ratio,
        subckt_pin_mismatch_count=subckt_mismatch_cnt,
        added_jog_count=reanchor.added_jog_count,
        reanchor_fallback_count=reanchor.reanchor_fallback_count,
        transposed_pin_pair_count=len(transposed_pairs),
        footprint_nudge_count=nudge_cnt,
        isolated_device_count=isolated_cnt,
    )
    return MaterializedSheetPlan(
        module_name=mod.name,
        eda_name=profile.eda_name,
        scale=scale,
        major_grid=major_grid,
        snap_grid=snap_grid,
        placements=tuple(placements_list),
        wires=reanchor.wires,
        port_stubs=tuple(port_stubs_out),
        rails=tuple(rails_out),
        markers=tuple(markers_out),
        bulk_ties=tuple(bulk_ties_out),
        net_name_map=net_name_map,
        source_geom_digest=getattr(plan, "source_geom_digest", "") or "",
        cktir_version=cktir_version,
        metrics=metrics,
        warnings=reanchor.warnings,
    )
