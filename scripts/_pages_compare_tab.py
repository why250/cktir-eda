"""HTML/CSS/JS fragment for the SG13G2 LC-VCO FPLL dual-engine & Xschem comparison tab."""
from __future__ import annotations

import json
from typing import Any

SG13G2_COMPARE_CSS = """
    .cmp-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }
    @media (max-width: 1000px) { .cmp-grid { grid-template-columns: 1fr; } }
    .cmp-pane { background: #020617; border: 1px solid var(--border); border-radius: 8px; padding: 10px; min-width: 0; }
    .cmp-pane-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 8px; }
    .cmp-pane-title { font-size: 13px; font-weight: 700; color: #f8fafc; }
    .cmp-vp { background: #ffffff; border: 1px solid var(--border); border-radius: 6px; height: 420px; overflow: auto; cursor: grab; user-select: none; }
    .cmp-vp.dragging { cursor: grabbing; }
    .cmp-stats { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .mode-switch { display: inline-flex; flex-wrap: wrap; gap: 4px; align-items: center; background: #020617; border: 1px solid var(--border); border-radius: 8px; padding: 3px; }
    .mode-btn { background: transparent; border: none; color: var(--muted); font-size: 12px; font-weight: 600; padding: 4px 9px; border-radius: 6px; cursor: pointer; }
    .mode-btn:hover { color: #f8fafc; background: #1e293b; }
    .mode-btn.active { background: #0284c7; color: #f8fafc; }
    .badge.delta-pos { background: #14532d; color: #86efac; }
    .badge.delta-neg { background: #78350f; color: #fde68a; }
    .badge.delta-zero { background: #1e293b; color: #cbd5e1; }
    .sg-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
"""


def render_sg13g2_tab_panel(sg13g2_tasks: list[dict[str, Any]]) -> str:
    """Render the static shell of the SG13G2 comparison tab (populated client-side)."""
    if not sg13g2_tasks:
        return (
            '<section id="tab-sg13g2" class="tab-panel">'
            '<div class="preview-empty"><p class="muted">SG13G2 comparison gallery requires building with '
            '<code>--sg13g2-repo</code> pointing to <code>why250/SG13G2_2.4GHz_LC_VCO_FPLL</code>.</p></div>'
            '</section>'
        )
    return (
        '<section id="tab-sg13g2" class="tab-panel">'
        '<div class="toolbar">'
        '<div class="muted">Dual-engine &amp; Xschem comparison: toggle <code>cktir-flow</code> '
        '(<code>Auto</code> / <code>cktir.semantics</code>), <code>analog-canvas</code>, and '
        'pure-fidelity <code>Exported Xschem (.sch)</code> side-by-side against human-drawn Xschem '
        'schematics (<code>why250/SG13G2_2.4GHz_LC_VCO_FPLL</code>, IHP SG13G2), with downloadable '
        'SVS-verified Xschem project ZIP bundles.</div>'
        '</div>'
        '<div class="gallery-grid">'
        '<div id="sg13-list" class="task-list"></div>'
        '<div id="sg13-detail" class="detail-panel"></div>'
        '</div>'
        '</section>'
    )


def render_sg13g2_script(sg13g2_tasks: list[dict[str, Any]]) -> str:
    """Emit client-side JS controlling the SG13G2 comparison tab."""
    sg_json = json.dumps(sg13g2_tasks, ensure_ascii=False).replace("</", "<\\/")
    return f"""
const SG13_TASKS = {sg_json};
let sgIdx = 0;
let sgRefMode = 'sch';
let sgFlowMode = 'semantics';

function fmtDeltaBadge(label, val) {{
  if (val == null) return '';
  const sign = val > 0 ? '+' : '';
  const cls = val > 0 ? 'delta-pos' : (val < 0 ? 'delta-neg' : 'delta-zero');
  return `<span class="badge ${{cls}}">${{esc(label)}} ${{sign}}${{val}}</span>`;
}}

function renderSgList() {{
  const el = document.getElementById('sg13-list');
  if (!el || !SG13_TASKS.length) return;
  el.innerHTML = SG13_TASKS.map((t, i) => {{
    const semScore = t.semantics_score;
    const score = semScore != null ? semScore : t.flow_score;
    const ok = semScore != null ? t.semantics_hard_gates_passed : t.hard_gates_passed;
    const tier = semScore != null ? t.semantics_tier : t.tier;
    const badge = score != null
      ? `<span class="badge ${{ok ? 'ok' : 'fail'}}">${{ok ? 'T' + tier + ' ' + score : 'FAIL'}}</span>`
      : '<span class="badge">REF ONLY</span>';
    const svsBadge = t.svs_equivalent != null
      ? `<span class="badge ${{t.svs_equivalent ? 'ok' : 'fail'}}">${{t.svs_equivalent ? 'SVS' : 'SVS FAIL'}}</span>`
      : '';
    const dBadge = fmtDeltaBadge('Δ', t.delta_sem_vs_auto);
    return `<button class="task-item ${{i === sgIdx ? 'active' : ''}}" data-sidx="${{i}}">
      <div class="task-title"><span>${{esc(t.module)}}</span><span>${{badge}} ${{svsBadge}} ${{dBadge}}</span></div>
      <div class="task-meta">${{t.device_count}} dev · ${{t.instance_count}} inst · ${{t.net_count}} net · ${{t.port_count}} port</div>
    </button>`;
  }}).join('');
  el.querySelectorAll('.task-item').forEach(btn => {{
    btn.addEventListener('click', () => {{
      sgIdx = Number(btn.dataset.sidx);
      sgRefMode = 'sch';
      renderSgList();
      renderSgDetail();
    }});
  }});
}}

function bindPaneZoom(vpId, imgId, lblId, inId, outId, fitId, fullId, titleText, url) {{
  const vp = document.getElementById(vpId);
  const img = document.getElementById(imgId);
  const lbl = document.getElementById(lblId);
  if (!vp || !img) return;
  let z = 1.0;
  enableDragPan(vp);
  const apply = nz => {{ z = applyZoom(img, lbl, nz); }};
  img.onload = () => apply(computeFitZoom(vp, img));
  if (img.complete && img.naturalWidth) apply(computeFitZoom(vp, img));
  document.getElementById(inId).onclick = () => apply(z * 1.25);
  document.getElementById(outId).onclick = () => apply(z / 1.25);
  document.getElementById(fitId).onclick = () => apply(computeFitZoom(vp, img));
  document.getElementById(fullId).onclick = () => openModal({{task_id: titleText, module: '', preview_svg: url}});
  vp.addEventListener('wheel', e => {{
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    apply(z * (e.deltaY < 0 ? 1.15 : 0.87));
  }}, {{ passive: false }});
}}

function renderSgDetail() {{
  const panel = document.getElementById('sg13-detail');
  if (!panel || !SG13_TASKS.length) return;
  const t = SG13_TASKS[sgIdx];
  const cmp = t.comparison || {{}};
  const hasSem = !!(cmp.semantics && cmp.semantics.svg);
  const hasAuto = !!(cmp.auto && cmp.auto.svg) || !!t.flow_svg;
  const hasAC = !!t.analog_canvas_svg;
  const hasXschem = !!t.xschem_svg;

  if (sgFlowMode === 'semantics' && !hasSem) sgFlowMode = hasAuto ? 'auto' : (hasAC ? 'analog_canvas' : (hasXschem ? 'xschem' : 'auto'));
  if (sgFlowMode === 'auto' && !hasAuto) sgFlowMode = hasSem ? 'semantics' : (hasAC ? 'analog_canvas' : (hasXschem ? 'xschem' : 'auto'));
  if (sgFlowMode === 'analog_canvas' && !hasAC) sgFlowMode = hasSem ? 'semantics' : 'auto';
  if (sgFlowMode === 'xschem' && !hasXschem) sgFlowMode = hasSem ? 'semantics' : 'auto';

  const activeRec = (sgFlowMode === 'semantics' && cmp.semantics) ? cmp.semantics : (cmp.auto || t);
  let flowUrl = '';
  let flowLabel = 'cktir-flow Auto (zero-hint)';
  if (sgFlowMode === 'analog_canvas') {{
    flowUrl = t.analog_canvas_svg || '';
    flowLabel = 'analog-canvas (external renderer)';
  }} else if (sgFlowMode === 'xschem') {{
    flowUrl = t.xschem_svg || '';
    flowLabel = 'Exported Xschem (.sch)';
  }} else if (sgFlowMode === 'semantics') {{
    flowUrl = activeRec ? (activeRec.svg || t.flow_svg || '') : '';
    flowLabel = 'Semantics (cktir.semantics v0.2)';
  }} else {{
    flowUrl = activeRec ? (activeRec.svg || t.flow_svg || '') : '';
    flowLabel = 'cktir-flow Auto (zero-hint)';
  }}

  const refUrl = (sgRefMode === 'png' && t.orig_png) ? t.orig_png : (t.ref_svg || t.orig_png || '');
  const refToggle = t.orig_png && t.ref_svg
    ? `<button class="btn sm ${{sgRefMode === 'sch' ? 'primary' : ''}}" id="sg-mode-sch">.sch Vector</button>
       <button class="btn sm ${{sgRefMode === 'png' ? 'primary' : ''}}" id="sg-mode-png">Author PNG</button>`
    : '';
  const flowToggle = (hasAuto || hasSem || hasAC || hasXschem)
    ? `<div class="mode-switch">
         ${{hasAuto ? `<button class="mode-btn ${{sgFlowMode === 'auto' ? 'active' : ''}}" id="sg-fm-auto">Auto${{cmp.auto && cmp.auto.flow_score != null ? ' (' + cmp.auto.flow_score + ')' : ''}}</button>` : ''}}
         ${{hasSem ? `<button class="mode-btn ${{sgFlowMode === 'semantics' ? 'active' : ''}}" id="sg-fm-sem">cktir.semantics${{cmp.semantics && cmp.semantics.flow_score != null ? ' (' + cmp.semantics.flow_score + ')' : ''}}</button>` : ''}}
         ${{hasAC ? `<button class="mode-btn ${{sgFlowMode === 'analog_canvas' ? 'active' : ''}}" id="sg-fm-ac">analog-canvas</button>` : ''}}
         ${{hasXschem ? `<button class="mode-btn ${{sgFlowMode === 'xschem' ? 'active' : ''}}" id="sg-fm-xschem">Exported Xschem</button>` : ''}}
       </div>`
    : '';

  const svsBadge = t.svs_equivalent != null
    ? `<span class="badge ${{t.svs_equivalent ? 'ok' : 'fail'}}" title="${{esc(t.svs_summary || '')}}">${{t.svs_equivalent ? '1-WL SVS PASS' : 'SVS FAIL'}}</span>`
    : '';
  const zipBtn = t.bundle_zip
    ? `<a class="btn sm primary" href="${{esc(t.bundle_zip)}}" download>Download Xschem (.zip)</a>`
    : '';

  const schNote = (t.sch_device_count != null || t.sch_instance_count != null)
    ? `<span class="pill" style="font-size:11px;padding:2px 8px;">XschemFrontend: ${{t.sch_device_count ?? 0}} dev / ${{t.sch_instance_count ?? 0}} inst</span>`
    : '';
  const overlayPill = t.semantics_overlay
    ? `<span class="pill ok" style="font-size:11px;padding:2px 8px;">overlay: ${{esc(t.semantics_overlay)}}</span>`
    : '';
  const scoreVal = activeRec ? activeRec.flow_score : null;
  const hgOk = activeRec ? activeRec.hard_gates_passed : null;
  const tierVal = activeRec ? activeRec.tier : null;
  const flowBadge = scoreVal != null
    ? `<span class="badge ${{hgOk ? 'ok' : 'fail'}}">${{hgOk ? 'Tier-' + tierVal + ' Score ' + scoreVal : 'Tier-0 FAIL'}}</span>`
    : '<span class="badge">Flow Disabled</span>';
  const deltaBadge = fmtDeltaBadge('Δ Sem vs Auto', t.delta_sem_vs_auto);
  const statPills = scoreVal != null
    ? `<span class="file-tab">Crossings: ${{activeRec.wire_crossings ?? 0}}</span>
       <span class="file-tab">Bends: ${{activeRec.wire_bends ?? 0}}</span>
       <span class="file-tab">Text Crossings: ${{activeRec.text_crossings ?? 0}}</span>
       <span class="file-tab">Stubs: ${{activeRec.stubbed_nets ?? 0}}</span>
       <span class="file-tab">Off-Grid: ${{activeRec.off_grid_segs ?? 0}}</span>
       <span class="file-tab">AR: ${{activeRec.aspect_ratio ?? '—'}}</span>
       <span class="file-tab">Util: ${{activeRec.area_utilization != null ? Math.round(activeRec.area_utilization * 100) + '%' : '—'}}</span>`
    : '';
  panel.innerHTML = `
    <div class="detail-head">
      <div>
        <h2>${{esc(t.module)}} ${{flowBadge}} ${{svsBadge}} ${{deltaBadge}} ${{schNote}} ${{overlayPill}}</h2>
        <div class="muted">${{esc(t.sch_path || '')}} · ${{t.device_count}} dev · ${{t.instance_count}} inst · ${{t.net_count}} nets · ${{t.port_count}} ports</div>
      </div>
      <div class="sg-actions">${{zipBtn}} ${{flowToggle}}</div>
    </div>
    <div class="cmp-stats">${{statPills}}</div>
    <div class="cmp-grid">
      <div class="cmp-pane">
        <div class="cmp-pane-head">
          <span class="cmp-pane-title">Human Reference (Xschem)</span>
          <div class="zoom-controls">
            ${{refToggle}}
            <button class="btn sm" id="sg-r-out">−</button>
            <span class="zoom-label" id="sg-r-val">Fit</span>
            <button class="btn sm" id="sg-r-in">+</button>
            <button class="btn sm" id="sg-r-fit">Fit</button>
            <button class="btn sm" id="sg-r-full">⛶</button>
          </div>
        </div>
        ${{refUrl
          ? `<div class="cmp-vp" id="sg-r-vp"><div class="preview-canvas"><img id="sg-r-img" src="${{esc(refUrl)}}" alt="${{esc(t.module)}} reference schematic"/></div></div>`
          : '<div class="preview-empty"><p class="muted">No reference .sch found.</p></div>'}}
      </div>
      <div class="cmp-pane">
        <div class="cmp-pane-head">
          <span class="cmp-pane-title">${{esc(flowLabel)}}</span>
          <div class="zoom-controls">
            <button class="btn sm" id="sg-f-out">−</button>
            <span class="zoom-label" id="sg-f-val">Fit</span>
            <button class="btn sm" id="sg-f-in">+</button>
            <button class="btn sm" id="sg-f-fit">Fit</button>
            <button class="btn sm" id="sg-f-full">⛶</button>
          </div>
        </div>
        ${{flowUrl
          ? `<div class="cmp-vp" id="sg-f-vp"><div class="preview-canvas"><img id="sg-f-img" src="${{esc(flowUrl)}}" alt="${{esc(t.module)}} ${{esc(flowLabel)}}"/></div></div>`
          : '<div class="preview-empty"><p class="muted">cktir-flow rendering disabled in this build.</p></div>'}}
      </div>
    </div>
  `;
  const bSch = document.getElementById('sg-mode-sch');
  const bPng = document.getElementById('sg-mode-png');
  if (bSch) bSch.onclick = () => {{ sgRefMode = 'sch'; renderSgDetail(); }};
  if (bPng) bPng.onclick = () => {{ sgRefMode = 'png'; renderSgDetail(); }};
  const bAuto = document.getElementById('sg-fm-auto');
  const bSem = document.getElementById('sg-fm-sem');
  const bAC = document.getElementById('sg-fm-ac');
  const bXschem = document.getElementById('sg-fm-xschem');
  if (bAuto) bAuto.onclick = () => {{ sgFlowMode = 'auto'; renderSgDetail(); }};
  if (bSem) bSem.onclick = () => {{ sgFlowMode = 'semantics'; renderSgDetail(); }};
  if (bAC) bAC.onclick = () => {{ sgFlowMode = 'analog_canvas'; renderSgDetail(); }};
  if (bXschem) bXschem.onclick = () => {{ sgFlowMode = 'xschem'; renderSgDetail(); }};
  if (refUrl) bindPaneZoom('sg-r-vp', 'sg-r-img', 'sg-r-val', 'sg-r-in', 'sg-r-out', 'sg-r-fit', 'sg-r-full', t.module + ' Reference', refUrl);
  if (flowUrl) bindPaneZoom('sg-f-vp', 'sg-f-img', 'sg-f-val', 'sg-f-in', 'sg-f-out', 'sg-f-fit', 'sg-f-full', t.module + ' ' + flowLabel, flowUrl);
}}

renderSgList();
renderSgDetail();
"""
