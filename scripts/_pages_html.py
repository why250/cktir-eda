"""HTML renderer for the why250/cktir-eda GitHub Pages interactive showcase."""
from __future__ import annotations

import html
import json
from typing import Any

from _pages_compare_tab import SG13G2_COMPARE_CSS, render_sg13g2_script, render_sg13g2_tab_panel


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _render_kpi_cards(manifest: dict[str, Any]) -> str:
    s = manifest["summary"]
    serdes_ok = s["serdes_passed"] == s["serdes_total"] and s["serdes_total"] > 0
    mat_ok = s["matrix_passed"] == s["matrix_total"] and s["matrix_total"] > 0
    dc_str = f"{s['dc_max_delta_mv']:.3f} mV" if s.get("dc_max_delta_mv") is not None else "N/A (offline)"
    ac_str = f"{s['bode_max_delta_db']:.3f} dB" if s.get("bode_max_delta_db") is not None else "N/A (offline)"
    cards = [
        ("SKY130 SerDes Xschem", f"{s['serdes_passed']}/{s['serdes_total']} PASS", f"{s['total_modules']} modules · {s['total_devices']:,} devices", serdes_ok),
        ("4x4 Cross-EDA Matrix", f"{s['matrix_passed']}/{s['matrix_total']} PASS", "SPICE · Xschem · KiCad · LTspice", mat_ok),
        ("ngspice DC OP Parity", dc_str, "Max |ΔV_DC| after 4-hop roundtrip", s.get("dc_max_delta_mv") is not None),
        ("ngspice AC Bode Parity", ac_str, "Max |ΔGain| (10 MHz – 20 GHz)", s.get("bode_max_delta_db") is not None),
    ]
    if s.get("semantics_compiled", 0) > 0:
        sem_ok = s.get("semantics_hard_gates_passed", 0) == s["semantics_compiled"]
        avg_sem = s.get("semantics_avg_score")
        delta = s.get("semantics_avg_delta_vs_auto")
        d_str = f" ({delta:+.1f} vs Auto)" if delta is not None else ""
        ov_cnt = s.get("semantics_overlays_loaded", 0)
        sem_sub = f"Avg {avg_sem}{d_str} · {ov_cnt} v0.2 overlays"
        cards.insert(
            1,
            (
                "Semantics-Driven Layout",
                f"{s.get('semantics_hard_gates_passed', 0)}/{s['semantics_compiled']} PASS",
                sem_sub,
                sem_ok,
            ),
        )
    if s.get("sg13g2_total", 0) > 0:
        sg_ok = s.get("sg13g2_passed", 0) == s["sg13g2_total"]
        avg_s = s.get("sg13g2_avg_score")
        avg_sem_sg = s.get("sg13g2_semantics_avg_score")
        if avg_s is not None and avg_sem_sg is not None:
            sg_sub = f"Auto {avg_s} · Semantics {avg_sem_sg} vs .sch Ref"
        elif avg_s is not None:
            sg_sub = f"Avg Flow Score {avg_s} · Side-by-Side vs .sch Ref"
        else:
            sg_sub = "Reference .sch SVG Rendered"
        cards.insert(1, ("SG13G2 PLL Flow Parity", f"{s.get('sg13g2_passed', 0)}/{s['sg13g2_total']} PASS", sg_sub, sg_ok))
    out: list[str] = []
    for label, val, sub, ok in cards:
        cls = "kpi-val ok" if ok else "kpi-val"
        out.append(
            f'<div class="kpi-card"><div class="kpi-label">{_esc(label)}</div>'
            f'<div class="{cls}">{_esc(val)}</div><div class="kpi-sub">{_esc(sub)}</div></div>'
        )
    return "\n".join(out)


def _render_matrix_table(manifest: dict[str, Any]) -> str:
    rows = manifest.get("matrix_4x4", [])
    if not rows:
        return "<p class='muted'>No matrix results recorded.</p>"
    edas = [cell["target"] for cell in rows[0]]
    head = "".join(f"<th>{_esc(e.upper())}</th>" for e in edas)
    body_rows: list[str] = []
    for row in rows:
        src = row[0]["source"].upper()
        cells: list[str] = []
        for cell in row:
            cls = "mat-pass" if cell["passed"] else "mat-fail"
            badge = "PASS" if cell["passed"] else "FAIL"
            cells.append(f'<td class="{cls}" title="{_esc(cell["summary"])}">{badge}</td>')
        body_rows.append(f"<tr><th>{_esc(src)}</th>{''.join(cells)}</tr>")
    return (
        "<table class='data-table matrix-table'>"
        f"<thead><tr><th>Source \\ Target</th>{head}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody></table>"
    )


def _render_hops_table(manifest: dict[str, Any]) -> str:
    hops = manifest.get("migration_hops", [])
    if not hops:
        return "<p class='muted'>No migration hop data recorded.</p>"
    rows: list[str] = []
    for h in hops:
        cls = "badge ok" if h["svs_equivalent"] else "badge fail"
        verdict = "PASS" if h["svs_equivalent"] else "FAIL"
        rows.append(
            f"<tr><td>{h['hop']}</td><td><code>{_esc(h['target_eda'])}</code></td>"
            f"<td><span class='{cls}'>{verdict}</span> {_esc(h['svs_summary'])}</td>"
            f"<td>{_esc(h.get('l2_summary') or '—')}</td></tr>"
        )
    return (
        "<table class='data-table'>"
        "<thead><tr><th>Hop</th><th>Target EDA</th><th>1-WL SVS (L1)</th><th>Electrical Parity (L2)</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def render_index_html(manifest: dict[str, Any]) -> str:
    """Render the self-contained interactive HTML showcase from a build manifest."""
    ver = _esc(manifest.get("version", "0.5.0"))
    sha = _esc(manifest.get("git_sha", "local"))
    built = _esc(manifest.get("built_at_utc", ""))
    flow_ver = manifest.get("cktir_flow_version")
    flow_sha = manifest.get("cktir_flow_sha")
    flow_badge = ""
    flow_footer = ""
    if flow_ver or flow_sha:
        label = f"cktir-flow v{flow_ver}" if flow_ver else "cktir-flow"
        if flow_sha:
            label = f"{label}@{flow_sha}"
        flow_badge = f'<span class="pill">{_esc(label)}</span>'
        flow_footer = f" · rendered by <code>{_esc(label)}</code>"

    all_zip = manifest.get("all_bundle_zip") or ""
    bode_svg = manifest.get("bode_svg") or ""
    sem_json_rel = manifest.get("semantics_comparison_json") or "semantics_comparison_summary.json"
    tasks_json = json.dumps(manifest.get("serdes_tasks", []), ensure_ascii=False).replace("</", "<\\/")
    sg13_tasks = manifest.get("sg13g2_tasks", [])
    sg13_btn_lbl = f"SG13G2 PLL vs Reference ({len(sg13_tasks)})" if sg13_tasks else "SG13G2 PLL vs Reference"
    sg13_panel_html = render_sg13g2_tab_panel(sg13_tasks)
    sg13_script_js = render_sg13g2_script(sg13_tasks)

    all_zip_btn = (
        f'<a class="btn primary" href="{_esc(all_zip)}" download>Download All Xschem Projects (.zip)</a>'
        if all_zip
        else ""
    )
    bode_block = (
        f'<div class="bode-wrap"><img src="{_esc(bode_svg)}" alt="SKY130 SerDes Cross-EDA AC Bode & DC Parity"/></div>'
        if bode_svg
        else "<p class='muted'>Live ngspice Bode plot is generated in full CI builds with ngspice installed.</p>"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>cktir-eda — Interactive Xschem &amp; Cross-EDA Migration Showcase</title>
  <style>
    :root {{
      --bg: #0b1120; --panel: #111827; --panel2: #0f172a; --border: #1e293b;
      --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8; --green: #22c55e; --red: #ef4444;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.5;
    }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .eco-bar {{
      background: #060a14; border-bottom: 1px solid var(--border); font-size: 12px;
    }}
    .eco-bar-inner {{
      max-width: 1420px; margin: 0 auto; padding: 6px 18px;
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
    }}
    .eco-brand {{ font-weight: 700; color: #f8fafc; }}
    .eco-links {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
    .eco-links a {{ padding: 3px 10px; border-radius: 6px; color: var(--muted); text-decoration: none; font-weight: 500; }}
    .eco-links a:hover {{ color: #f8fafc; background: var(--panel); text-decoration: none; }}
    .eco-links a.active {{ color: #06101f; background: var(--accent); font-weight: 700; }}
    .eco-ext {{ display: flex; align-items: center; gap: 12px; }}
    .eco-ext a {{ color: var(--muted); font-size: 12px; }}
    .eco-ext a:hover {{ color: var(--accent); }}
    .ring3-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-top: 14px; }}
    .ring3-card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }}
    .ring3-card strong {{ display: block; color: var(--accent); font-size: 13px; margin-bottom: 4px; }}
    .ring3-card p {{ margin: 0; color: var(--muted); font-size: 12px; }}
    .wrap {{ max-width: 1280px; margin: 0 auto; padding: 20px 24px 48px; }}
    header {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start;
      gap: 16px; padding-bottom: 18px; border-bottom: 1px solid var(--border);
    }}
    header h1 {{ margin: 0; font-size: 22px; color: #f8fafc; }}
    header p {{ margin: 6px 0 0; color: var(--muted); font-size: 14px; max-width: 760px; }}
    .meta-pills {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
    .pill {{
      font-size: 12px; font-weight: 600; padding: 4px 10px; border-radius: 999px;
      background: #172554; color: #7dd3fc; border: 1px solid #0284c7;
    }}
    .pill.ok {{ background: #14532d; color: #86efac; border-color: var(--green); }}
    .kpi-grid {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 12px; margin: 18px 0 20px;
    }}
    .kpi-card {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px;
    }}
    .kpi-label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-val {{ font-size: 20px; font-weight: 700; margin-top: 4px; color: #f8fafc; }}
    .kpi-val.ok {{ color: #4ade80; }}
    .kpi-sub {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
    .tabs {{ display: flex; flex-wrap: wrap; gap: 8px; border-bottom: 1px solid var(--border); margin-bottom: 18px; }}
    .tab-btn {{
      background: transparent; border: none; border-bottom: 2px solid transparent;
      color: var(--muted); padding: 10px 14px; font-size: 14px; font-weight: 600; cursor: pointer;
    }}
    .tab-btn.active {{ color: #f8fafc; border-bottom-color: var(--accent); }}
    .tab-panel {{ display: none; }}
    .tab-panel.active {{ display: block; }}
    .toolbar {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 12px; margin-bottom: 14px;
    }}
    .btn {{
      display: inline-block; padding: 7px 12px; border-radius: 8px; font-size: 13px; font-weight: 600;
      background: var(--panel); color: var(--text); border: 1px solid var(--border); cursor: pointer;
    }}
    .btn.sm {{ padding: 4px 9px; font-size: 12px; border-radius: 6px; }}
    .btn.primary {{ background: #0284c7; border-color: #38bdf8; color: #f8fafc; }}
    .btn:hover {{ filter: brightness(1.12); text-decoration: none; }}
    .gallery-grid {{ display: grid; grid-template-columns: 310px 1fr; gap: 16px; align-items: start; }}
    @media (max-width: 900px) {{ .gallery-grid {{ grid-template-columns: 1fr; }} }}
    .task-list {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
      max-height: 760px; overflow-y: auto; padding: 8px;
    }}
    .task-item {{
      width: 100%; text-align: left; background: transparent; border: 1px solid transparent;
      border-radius: 8px; padding: 10px 12px; color: var(--text); cursor: pointer; margin-bottom: 4px;
    }}
    .task-item:hover {{ background: #1e293b; }}
    .task-item.active {{ background: #172554; border-color: #38bdf8; }}
    .task-title {{ font-size: 13px; font-weight: 700; display: flex; justify-content: space-between; gap: 8px; }}
    .task-meta {{ font-size: 12px; color: var(--muted); margin-top: 3px; }}
    .detail-panel {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 16px; min-width: 0;
    }}
    .detail-head {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 10px; padding-bottom: 12px; border-bottom: 1px solid var(--border); margin-bottom: 12px;
    }}
    .detail-head h2 {{ margin: 0; font-size: 17px; }}
    .zoom-bar {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 8px; margin-bottom: 8px;
    }}
    .zoom-controls {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .zoom-label {{ font-size: 12px; color: var(--muted); min-width: 44px; text-align: center; font-variant-numeric: tabular-nums; }}
    .preview-viewport {{
      background: #ffffff; border: 1px solid var(--border); border-radius: 8px;
      height: 380px; overflow: auto; margin-bottom: 14px; position: relative; cursor: grab;
      user-select: none;
    }}
    .preview-viewport.dragging {{ cursor: grabbing; }}
    .preview-canvas {{
      display: inline-block; padding: 12px; min-width: 100%; min-height: 100%;
    }}
    .preview-canvas img {{
      display: block; max-width: none; height: auto; pointer-events: none;
    }}
    .preview-empty {{
      background: #020617; border: 1px solid var(--border); border-radius: 8px;
      padding: 20px; margin-bottom: 14px; text-align: center;
    }}
    .modal {{
      display: none; position: fixed; inset: 0; z-index: 1000;
      background: rgba(2, 6, 23, 0.92); padding: 18px; flex-direction: column; gap: 10px;
    }}
    .modal.open {{ display: flex; }}
    .modal-head {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px;
    }}
    .modal-viewport {{
      flex: 1; background: #ffffff; border: 1px solid var(--border); border-radius: 10px;
      overflow: auto; cursor: grab; user-select: none;
    }}
    .modal-viewport.dragging {{ cursor: grabbing; }}
    .file-tabs {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }}
    .file-tab {{
      font-size: 12px; padding: 4px 10px; border-radius: 6px; background: var(--panel2);
      border: 1px solid var(--border); color: var(--muted); cursor: pointer;
    }}
    .file-tab.active {{ color: #f8fafc; border-color: var(--accent); background: #172554; }}
    pre.code {{
      margin: 0; background: #020617; border: 1px solid var(--border); border-radius: 8px;
      padding: 12px; font-size: 12px; overflow: auto; max-height: 320px; color: #cbd5e1;
    }}
    .data-table {{ width: 100%; border-collapse: collapse; margin: 12px 0 20px; font-size: 13px; }}
    .data-table th, .data-table td {{
      border: 1px solid var(--border); padding: 8px 10px; text-align: left;
    }}
    .data-table th {{ background: var(--panel); color: #f8fafc; }}
    .matrix-table td {{ text-align: center; font-weight: 700; }}
    .mat-pass {{ background: rgba(34, 197, 94, 0.14); color: #4ade80; }}
    .mat-fail {{ background: rgba(239, 68, 68, 0.18); color: #f87171; }}
    .badge {{
      display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 999px;
    }}
    .badge.ok {{ background: #14532d; color: #86efac; }}
    .badge.fail {{ background: #7f1d1d; color: #fecaca; }}
    .bode-wrap {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
      padding: 12px; text-align: center; margin-bottom: 18px;
    }}
    .bode-wrap img {{ max-width: 100%; height: auto; }}
    .muted {{ color: var(--muted); font-size: 13px; }}
    footer {{
      margin-top: 32px; padding-top: 14px; border-top: 1px solid var(--border);
      font-size: 12px; color: var(--muted); display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px;
    }}
    {SG13G2_COMPARE_CSS}
  </style>
</head>
<body>
<nav class="eco-bar" aria-label="CktIR Ecosystem">
  <div class="eco-bar-inner">
    <span class="eco-brand">CktIR Ecosystem</span>
    <div class="eco-links">
      <a href="https://why250.github.io/cktir/">Portal &amp; IR</a>
      <a href="https://why250.github.io/cktir-flow/">Schematic Compiler (flow)</a>
      <a class="active" href="https://why250.github.io/cktir-eda/">EDA Bridges (eda)</a>
    </div>
    <div class="eco-ext">
      <a href="https://github.com/why250/cktir/blob/main/docs/papers/gauge-invariant-analog-schematic-textualization.md" target="_blank" rel="noopener">Charter Paper &#8599;</a>
      <a href="https://github.com/why250/cktir-eda" target="_blank" rel="noopener">GitHub &#8599;</a>
    </div>
  </div>
</nav>
<div class="wrap">
  <header>
    <div>
      <h1>cktir-eda · Interactive Xschem &amp; Cross-EDA Migration Showcase</h1>
      <p>Ring-3 bidirectional Xschem (<code>.sch</code>/<code>.sym</code>/<code>xschemrc</code>), KiCad (<code>.kicad_sch</code>), LTspice (<code>.asc</code>), <code>flow-rnl</code>, <code>flow-canvas</code>, and <code>VLSIR</code> bridges for <a href="https://github.com/why250/cktir">CktIR</a> — featuring downloadable SKY130 SerDes Xschem projects, SG13G2 FPLL vs. human Xschem comparisons, and a verified 4&times;4 cross-EDA matrix.</p>
    </div>
    <div class="meta-pills">
      <span class="pill ok">cktir-eda v{ver}</span>
      <span class="pill">@{sha}</span>
      {flow_badge}
      <a class="btn" href="https://github.com/why250/cktir-eda">GitHub Repo</a>
    </div>
  </header>

  <section class="kpi-grid">
    {_render_kpi_cards(manifest)}
  </section>

  <nav class="tabs" role="tablist">
    <button class="tab-btn active" data-tab="gallery">SKY130 SerDes Xschem Projects</button>
    <button class="tab-btn" data-tab="sg13g2">{_esc(sg13_btn_lbl)}</button>
    <button class="tab-btn" data-tab="migration">4×4 Cross-EDA Matrix &amp; Ring-3 Exports</button>
  </nav>

  <section id="tab-gallery" class="tab-panel active">
    <div class="toolbar">
      <div class="muted">Inspect generated Xschem projects (<code>Auto</code> vs. <code>cktir.semantics</code> compiled by <code>cktir-flow</code>) and download full <code>.sch</code>/<code>.sym</code>/<code>xschemrc</code> archives.</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <a class="btn sm" href="https://why250.github.io/cktir-flow/real_world_semantics.html" target="_blank" rel="noopener">Compiler Metrics (cktir-flow) &#8599;</a>
        {all_zip_btn}
      </div>
    </div>
    <div class="gallery-grid">
      <div id="task-list" class="task-list"></div>
      <div id="detail-panel" class="detail-panel"></div>
    </div>
  </section>

  {sg13_panel_html}

  <section id="tab-migration" class="tab-panel">
    <h3>4-Hop Closed-Loop Migration (<code>Xschem → KiCad → LTspice → SPICE</code>)</h3>
    {bode_block}
    {_render_hops_table(manifest)}
    <h3>4×4 Bidirectional Compatibility Matrix (<code>SERDES_TCOIL_CTLE_TOP</code>)</h3>
    {_render_matrix_table(manifest)}
    <h3>Ring-3 Interchange &amp; Physical Export Modules (<code>v0.5.0</code>)</h3>
    <div class="ring3-grid">
      <div class="ring3-card"><strong>flow-rnl &amp; flow-canvas</strong><p>Export deterministic <code>ModuleGeometryPlan</code> layouts to SPICE+RNL 0.4 and Portable Canvas JSON (<code>analog-canvas</code> interop).</p></div>
      <div class="ring3-card"><strong>VLSIR Protobuf Interop</strong><p>Bidirectional <code>cktir_eda.interop_vlsir</code> package conversion via <code>pip install "cktir[vlsir]"</code>.</p></div>
      <div class="ring3-card"><strong>Physical Layout &amp; LVS Constraints</strong><p>ALIGN, KLayout, and Netgen LVS bundle export via <code>cktir_eda.layout_constraints</code>.</p></div>
      <div class="ring3-card"><strong>Native Open-PDK Symbols</strong><p><code>sky130</code>, <code>gf180mcu</code>, <code>ihp_sg13g2</code> plus self-contained <code>K/S/B</code> stubs and project <code>xschemrc</code>.</p></div>
    </div>
  </section>

  <footer>
    <span>Install: <code>pip install "cktir[eda]"</code> · Built from <code>why250/cktir-eda@{sha}</code> ({built}){flow_footer} · Apache-2.0</span>
    <span><a href="manifest.json">manifest.json</a> · <a href="{_esc(sem_json_rel)}">semantics_comparison_summary.json</a> · <a href="https://github.com/why250/cktir-eda#readme">Quickstart &amp; Docs &#8599;</a></span>
  </footer>
</div>

<div id="svg-modal" class="modal" role="dialog" aria-modal="true">
  <div class="modal-head">
    <strong id="modal-title"></strong>
    <div class="zoom-controls">
      <button class="btn sm" id="m-zoom-out">−</button>
      <span class="zoom-label" id="m-zoom-val">100%</span>
      <button class="btn sm" id="m-zoom-in">+</button>
      <button class="btn sm" id="m-zoom-fit">Fit</button>
      <button class="btn sm" id="m-zoom-100">100%</button>
      <button class="btn sm" id="m-zoom-200">200%</button>
      <a class="btn sm" id="m-raw-link" target="_blank" rel="noopener">↗ Raw SVG</a>
      <button class="btn sm primary" id="m-close">✕ Close (Esc)</button>
    </div>
  </div>
  <div id="modal-viewport" class="modal-viewport">
    <div class="preview-canvas"><img id="modal-img" alt="Fullscreen schematic preview"/></div>
  </div>
</div>

<script>
const TASKS = {tasks_json};
let activeIdx = 0;
let activeFile = 0;
let serdesViewMode = 'semantics';
let inlineZoom = 1.0;
let modalZoom = 1.0;

function activateTab(tabId, updateHash) {{
  const btn = document.querySelector(`.tab-btn[data-tab="${{tabId}}"]`);
  const panel = document.getElementById('tab-' + tabId);
  if (!btn || !panel) return;
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
  panel.classList.add('active');
  if (updateHash && window.location.hash !== '#' + tabId) {{
    history.replaceState(null, '', '#' + tabId);
  }}
  if (tabId === 'sg13g2' && typeof renderSgDetail === 'function') renderSgDetail();
}}
document.querySelectorAll('.tab-btn').forEach(btn => {{
  btn.addEventListener('click', () => activateTab(btn.dataset.tab, true));
}});
window.addEventListener('hashchange', () => {{
  const h = window.location.hash.replace(/^#/, '');
  if (h) activateTab(h, false);
}});

function esc(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

function applyZoom(img, labelEl, z) {{
  if (!img) return;
  const clamped = Math.max(0.05, Math.min(6.0, z));
  const natW = img.naturalWidth || 1000;
  img.style.width = Math.round(natW * clamped) + 'px';
  if (labelEl) labelEl.textContent = Math.round(clamped * 100) + '%';
  return clamped;
}}

function computeFitZoom(viewport, img) {{
  const natW = img.naturalWidth || 1000;
  const natH = img.naturalHeight || 600;
  const availW = Math.max(200, viewport.clientWidth - 28);
  const availH = Math.max(200, viewport.clientHeight - 28);
  return Math.max(0.05, Math.min(2.0, availW / natW, availH / natH));
}}

function enableDragPan(viewport) {{
  let dragging = false, sx = 0, sy = 0, sl = 0, st = 0;
  viewport.addEventListener('mousedown', e => {{
    dragging = true; viewport.classList.add('dragging');
    sx = e.clientX; sy = e.clientY; sl = viewport.scrollLeft; st = viewport.scrollTop;
  }});
  window.addEventListener('mouseup', () => {{
    if (dragging) {{ dragging = false; viewport.classList.remove('dragging'); }}
  }});
  window.addEventListener('mousemove', e => {{
    if (!dragging) return;
    viewport.scrollLeft = sl - (e.clientX - sx);
    viewport.scrollTop = st - (e.clientY - sy);
  }});
}}

function openModal(t) {{
  const modal = document.getElementById('svg-modal');
  const img = document.getElementById('modal-img');
  const vp = document.getElementById('modal-viewport');
  const lbl = document.getElementById('m-zoom-val');
  document.getElementById('modal-title').textContent = t.task_id + (t.module ? ' · ' + t.module : '');
  document.getElementById('m-raw-link').href = t.preview_svg;
  modal.classList.add('open');
  img.onload = () => {{ modalZoom = applyZoom(img, lbl, computeFitZoom(vp, img)); }};
  img.src = t.preview_svg;
}}

const mVp = document.getElementById('modal-viewport');
const mImg = document.getElementById('modal-img');
const mLbl = document.getElementById('m-zoom-val');
enableDragPan(mVp);
document.getElementById('m-zoom-in').onclick = () => {{ modalZoom = applyZoom(mImg, mLbl, modalZoom * 1.25); }};
document.getElementById('m-zoom-out').onclick = () => {{ modalZoom = applyZoom(mImg, mLbl, modalZoom / 1.25); }};
document.getElementById('m-zoom-fit').onclick = () => {{ modalZoom = applyZoom(mImg, mLbl, computeFitZoom(mVp, mImg)); }};
document.getElementById('m-zoom-100').onclick = () => {{ modalZoom = applyZoom(mImg, mLbl, 1.0); }};
document.getElementById('m-zoom-200').onclick = () => {{ modalZoom = applyZoom(mImg, mLbl, 2.0); }};
document.getElementById('m-close').onclick = () => document.getElementById('svg-modal').classList.remove('open');
document.getElementById('svg-modal').addEventListener('click', e => {{
  if (e.target.id === 'svg-modal') e.target.classList.remove('open');
}});
window.addEventListener('keydown', e => {{
  if (e.key === 'Escape') document.getElementById('svg-modal').classList.remove('open');
}});
mVp.addEventListener('wheel', e => {{
  if (!e.ctrlKey && !e.metaKey) return;
  e.preventDefault();
  modalZoom = applyZoom(mImg, mLbl, modalZoom * (e.deltaY < 0 ? 1.15 : 0.87));
}}, {{ passive: false }});

function resolveSerdesView(t) {{
  const cmp = t.comparison || {{}};
  const modes = [];
  if (cmp.auto && cmp.auto.svg) modes.push('auto');
  if (cmp.semantics && cmp.semantics.svg) modes.push('semantics');
  let cur = serdesViewMode;
  if (modes.length && !modes.includes(cur)) {{
    cur = modes.includes('semantics') ? 'semantics' : modes[0];
  }}
  const rec = cmp[cur] || null;
  const svgUrl = rec ? rec.svg : (t.preview_svg || '');
  return {{ cur, modes, cmp, rec, svgUrl }};
}}

function renderList() {{
  const el = document.getElementById('task-list');
  el.innerHTML = TASKS.map((t, i) => {{
    const cmp = t.comparison || {{}};
    const dBadge = fmtDeltaBadge('Δ', cmp.delta_sem_vs_auto);
    return `
    <button class="task-item ${{i === activeIdx ? 'active' : ''}}" data-idx="${{i}}">
      <div class="task-title">
        <span>${{esc(t.task_id)}}</span>
        <span><span class="badge ${{t.svs_equivalent ? 'ok' : 'fail'}}">${{t.svs_equivalent ? 'SVS PASS' : 'FAIL'}}</span> ${{dBadge}}</span>
      </div>
      <div class="task-meta">${{esc(t.module)}} · ${{t.module_count}} mod · ${{t.device_count}} dev · ${{t.sch_count}} .sch / ${{t.sym_count}} .sym</div>
    </button>`;
  }}).join('');
  el.querySelectorAll('.task-item').forEach(btn => {{
    btn.addEventListener('click', () => {{
      activeIdx = Number(btn.dataset.idx);
      activeFile = 0;
      renderList();
      renderDetail();
    }});
  }});
}}

function renderDetail() {{
  const panel = document.getElementById('detail-panel');
  const t = TASKS[activeIdx];
  if (!t) {{ panel.innerHTML = '<p class="muted">No tasks found.</p>'; return; }}
  const view = resolveSerdesView(t);
  const cmp = view.cmp;
  const rec = view.rec;
  const stubs = (t.primitive_stubs && t.primitive_stubs.length)
    ? t.primitive_stubs.map(s => `<code>${{esc(s)}}</code>`).join(' ')
    : '<span class="muted">None</span>';

  const modeLabels = {{
    auto: 'Auto (Netlist Only)',
    semantics: 'Semantics (cktir.semantics)'
  }};
  const modeSwitch = view.modes.length > 1
    ? `<div class="mode-switch">${{view.modes.map(m => {{
        const sc = cmp[m] && cmp[m].flow_score != null ? ' (' + cmp[m].flow_score + ')' : '';
        return `<button class="mode-btn ${{m === view.cur ? 'active' : ''}}" data-vmode="${{m}}">${{modeLabels[m] || m}}${{sc}}</button>`;
      }}).join('')}}</div>`
    : '';

  const statPills = rec && rec.flow_score != null
    ? `<div class="cmp-stats">
         <span class="file-tab">Tier: T${{rec.tier ?? '—'}}</span>
         <span class="file-tab">Score: ${{rec.flow_score}}</span>
         <span class="file-tab">Crossings: ${{rec.wire_crossings ?? 0}}</span>
         <span class="file-tab">Bends: ${{rec.wire_bends ?? 0}}</span>
         <span class="file-tab">Stubs: ${{rec.stubbed_nets ?? 0}}</span>
         <span class="file-tab">AR: ${{rec.aspect_ratio ?? '—'}}</span>
         ${{fmtDeltaBadge('Δ Sem vs Auto', cmp.delta_sem_vs_auto)}}
       </div>`
    : '';

  const preview = view.svgUrl
    ? `<div class="zoom-bar">
         <div class="zoom-controls">
           ${{modeSwitch}}
           <button class="btn sm" id="z-out">−</button>
           <span class="zoom-label" id="z-val">100%</span>
           <button class="btn sm" id="z-in">+</button>
           <button class="btn sm" id="z-fit">Fit</button>
           <button class="btn sm" id="z-100">100%</button>
           <button class="btn sm" id="z-200">200%</button>
         </div>
         <div class="zoom-controls">
           <button class="btn sm primary" id="z-full">⛶ Fullscreen</button>
           <a class="btn sm" href="${{esc(view.svgUrl)}}" target="_blank" rel="noopener">↗ Raw SVG</a>
         </div>
       </div>
       ${{statPills}}
       <div class="preview-viewport" id="inline-vp">
         <div class="preview-canvas"><img id="inline-img" src="${{esc(view.svgUrl)}}" alt="${{esc(t.module)}} schematic preview"/></div>
       </div>`
    : '<div class="preview-empty"><p class="muted">SVG preview disabled in offline mode — download the .zip archive to open in Xschem.</p></div>';
  const files = t.sample_files || [];
  const f = files[activeFile] || files[0];
  const fileTabs = files.map((item, idx) =>
    `<button class="file-tab ${{idx === activeFile ? 'active' : ''}}" data-fidx="${{idx}}">${{esc(item.name)}}</button>`
  ).join('');
  const zipBtn = t.bundle_zip
    ? `<a class="btn primary" href="${{esc(t.bundle_zip)}}" download>Download ${{esc(t.task_id)}}.zip</a>`
    : '';
  panel.innerHTML = `
    <div class="detail-head">
      <div>
        <h2>${{esc(t.module)}} <span class="badge ${{t.svs_equivalent ? 'ok' : 'fail'}}">${{t.svs_equivalent ? '1-WL SVS PASS' : 'FAIL'}}</span> ${{t.layout_mode && t.layout_mode !== 'none' ? `<span class="pill" style="font-size:11px;padding:2px 8px;">${{esc(t.layout_mode)}}${{t.layout_score != null ? ' · score ' + t.layout_score : ''}}</span>` : ''}}</h2>
        <div class="muted">${{esc(t.svs_summary)}} · Stubs: ${{stubs}}</div>
      </div>
      <div>${{zipBtn}}</div>
    </div>
    ${{preview}}
    <div class="file-tabs">${{fileTabs}}</div>
    <div class="muted" style="font-size:12px;margin:-4px 0 8px;">Full <code>.sym</code> library and <code>xschemrc</code> config are included in the <code>.zip</code> archive.</div>
    <pre class="code">${{f ? esc(f.content) : ''}}</pre>
  `;
  panel.querySelectorAll('.mode-btn').forEach(btn => {{
    btn.addEventListener('click', () => {{
      serdesViewMode = btn.dataset.vmode;
      renderDetail();
    }});
  }});
  panel.querySelectorAll('.file-tab').forEach(btn => {{
    btn.addEventListener('click', () => {{
      activeFile = Number(btn.dataset.fidx);
      renderDetail();
    }});
  }});
  const vp = document.getElementById('inline-vp');
  const img = document.getElementById('inline-img');
  const lbl = document.getElementById('z-val');
  if (vp && img) {{
    enableDragPan(vp);
    img.onload = () => {{
      inlineZoom = applyZoom(img, lbl, computeFitZoom(vp, img));
    }};
    document.getElementById('z-in').onclick = () => {{ inlineZoom = applyZoom(img, lbl, inlineZoom * 1.25); }};
    document.getElementById('z-out').onclick = () => {{ inlineZoom = applyZoom(img, lbl, inlineZoom / 1.25); }};
    document.getElementById('z-fit').onclick = () => {{ inlineZoom = applyZoom(img, lbl, computeFitZoom(vp, img)); }};
    document.getElementById('z-100').onclick = () => {{ inlineZoom = applyZoom(img, lbl, 1.0); }};
    document.getElementById('z-200').onclick = () => {{ inlineZoom = applyZoom(img, lbl, 2.0); }};
    document.getElementById('z-full').onclick = () => openModal({{task_id: t.task_id + ' (' + view.cur + ')', module: t.module, preview_svg: view.svgUrl}});
    vp.addEventListener('wheel', e => {{
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      inlineZoom = applyZoom(img, lbl, inlineZoom * (e.deltaY < 0 ? 1.15 : 0.87));
    }}, {{ passive: false }});
  }}
}}

{sg13_script_js}
renderList();
renderDetail();
const initHash = window.location.hash.replace(/^#/, '');
if (initHash) activateTab(initHash, false);
</script>
</body>
</html>
"""
