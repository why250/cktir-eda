"""HTML/CSS/JS fragment for the SG13G2 LC-VCO FPLL Flow vs Reference comparison tab."""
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
        '<div class="muted">Side-by-side comparison of <code>cktir-flow</code> deterministic synthesis from '
        'SPICE netlists against human-drawn Xschem <code>.sch</code> schematics (<code>why250/SG13G2_2.4GHz_LC_VCO_FPLL</code>, IHP SG13G2).</div>'
        '</div>'
        '<div class="gallery-grid">'
        '<div id="sg13-list" class="task-list"></div>'
        '<div id="sg13-detail" class="detail-panel"></div>'
        '</div>'
        '</section>'
    )


def render_sg13g2_script(sg13g2_tasks: list[dict[str, Any]]) -> str:
    """Emit client-side JS controlling the SG13G2 side-by-side comparison tab."""
    sg_json = json.dumps(sg13g2_tasks, ensure_ascii=False).replace("</", "<\\/")
    return f"""
const SG13_TASKS = {sg_json};
let sgIdx = 0;
let sgRefMode = 'sch';

function renderSgList() {{
  const el = document.getElementById('sg13-list');
  if (!el || !SG13_TASKS.length) return;
  el.innerHTML = SG13_TASKS.map((t, i) => {{
    const ok = t.hard_gates_passed;
    const badge = t.flow_score != null
      ? `<span class="badge ${{ok ? 'ok' : 'fail'}}">${{ok ? 'T' + t.tier + ' ' + t.flow_score : 'FAIL'}}</span>`
      : '<span class="badge">REF ONLY</span>';
    return `<button class="task-item ${{i === sgIdx ? 'active' : ''}}" data-sidx="${{i}}">
      <div class="task-title"><span>${{esc(t.module)}}</span>${{badge}}</div>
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
  const refUrl = (sgRefMode === 'png' && t.orig_png) ? t.orig_png : (t.ref_svg || t.orig_png || '');
  const refToggle = t.orig_png && t.ref_svg
    ? `<button class="btn sm ${{sgRefMode === 'sch' ? 'primary' : ''}}" id="sg-mode-sch">.sch Vector</button>
       <button class="btn sm ${{sgRefMode === 'png' ? 'primary' : ''}}" id="sg-mode-png">Author PNG</button>`
    : '';
  const schNote = (t.sch_device_count != null || t.sch_instance_count != null)
    ? `<span class="pill" style="font-size:11px;padding:2px 8px;">XschemFrontend: ${{t.sch_device_count ?? 0}} dev / ${{t.sch_instance_count ?? 0}} inst</span>`
    : '';
  const flowBadge = t.flow_score != null
    ? `<span class="badge ${{t.hard_gates_passed ? 'ok' : 'fail'}}">${{t.hard_gates_passed ? 'Tier-' + t.tier + ' Score ' + t.flow_score : 'Tier-0 FAIL'}}</span>`
    : '<span class="badge">Flow Disabled</span>';
  const statPills = t.flow_score != null
    ? `<span class="file-tab">Crossings: ${{t.wire_crossings ?? 0}}</span>
       <span class="file-tab">Bends: ${{t.wire_bends ?? 0}}</span>
       <span class="file-tab">Text Crossings: ${{t.text_crossings ?? 0}}</span>
       <span class="file-tab">Off-Grid: ${{t.off_grid_segs ?? 0}}</span>
       <span class="file-tab">AR: ${{t.aspect_ratio ?? '—'}}</span>
       <span class="file-tab">Util: ${{t.area_utilization != null ? Math.round(t.area_utilization * 100) + '%' : '—'}}</span>`
    : '';
  panel.innerHTML = `
    <div class="detail-head">
      <div>
        <h2>${{esc(t.module)}} ${{flowBadge}} ${{schNote}}</h2>
        <div class="muted">${{esc(t.sch_path || '')}} · ${{t.device_count}} dev · ${{t.instance_count}} inst · ${{t.net_count}} nets · ${{t.port_count}} ports</div>
      </div>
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
          <span class="cmp-pane-title">cktir-flow Render (from SPICE)</span>
          <div class="zoom-controls">
            <button class="btn sm" id="sg-f-out">−</button>
            <span class="zoom-label" id="sg-f-val">Fit</span>
            <button class="btn sm" id="sg-f-in">+</button>
            <button class="btn sm" id="sg-f-fit">Fit</button>
            <button class="btn sm" id="sg-f-full">⛶</button>
          </div>
        </div>
        ${{t.flow_svg
          ? `<div class="cmp-vp" id="sg-f-vp"><div class="preview-canvas"><img id="sg-f-img" src="${{esc(t.flow_svg)}}" alt="${{esc(t.module)}} cktir-flow render"/></div></div>`
          : '<div class="preview-empty"><p class="muted">cktir-flow rendering disabled in this build.</p></div>'}}
      </div>
    </div>
  `;
  const bSch = document.getElementById('sg-mode-sch');
  const bPng = document.getElementById('sg-mode-png');
  if (bSch) bSch.onclick = () => {{ sgRefMode = 'sch'; renderSgDetail(); }};
  if (bPng) bPng.onclick = () => {{ sgRefMode = 'png'; renderSgDetail(); }};
  if (refUrl) bindPaneZoom('sg-r-vp', 'sg-r-img', 'sg-r-val', 'sg-r-in', 'sg-r-out', 'sg-r-fit', 'sg-r-full', t.module + ' Reference', refUrl);
  if (t.flow_svg) bindPaneZoom('sg-f-vp', 'sg-f-img', 'sg-f-val', 'sg-f-in', 'sg-f-out', 'sg-f-fit', 'sg-f-full', t.module + ' cktir-flow', t.flow_svg);
}}

renderSgList();
renderSgDetail();
"""
