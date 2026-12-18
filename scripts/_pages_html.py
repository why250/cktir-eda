"""HTML renderer for the why250/cktir-eda GitHub Pages interactive showcase."""
from __future__ import annotations

import html
import json
from typing import Any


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
    ver = _esc(manifest.get("version", "0.4.0"))
    sha = _esc(manifest.get("git_sha", "local"))
    built = _esc(manifest.get("built_at_utc", ""))
    all_zip = manifest.get("all_bundle_zip") or ""
    bode_svg = manifest.get("bode_svg") or ""
    tasks_json = json.dumps(manifest.get("serdes_tasks", []), ensure_ascii=False).replace("</", "<\\/")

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
      display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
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
      display: inline-block; padding: 8px 14px; border-radius: 8px; font-size: 13px; font-weight: 600;
      background: var(--panel); color: var(--text); border: 1px solid var(--border); cursor: pointer;
    }}
    .btn.primary {{ background: #0284c7; border-color: #38bdf8; color: #f8fafc; }}
    .btn:hover {{ filter: brightness(1.1); text-decoration: none; }}
    .gallery-grid {{ display: grid; grid-template-columns: 320px 1fr; gap: 16px; align-items: start; }}
    @media (max-width: 900px) {{ .gallery-grid {{ grid-template-columns: 1fr; }} }}
    .task-list {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
      max-height: 680px; overflow-y: auto; padding: 8px;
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
      background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 16px;
    }}
    .detail-head {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 10px; padding-bottom: 12px; border-bottom: 1px solid var(--border); margin-bottom: 14px;
    }}
    .detail-head h2 {{ margin: 0; font-size: 17px; }}
    .preview-box {{
      background: #020617; border: 1px solid var(--border); border-radius: 8px;
      padding: 10px; margin-bottom: 14px; text-align: center; overflow: auto; max-height: 420px;
    }}
    .preview-box img {{ max-width: 100%; height: auto; }}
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
  </style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>cktir-eda · Interactive Xschem &amp; Cross-EDA Migration Showcase</h1>
      <p>Live CI-verified bidirectional Xschem (<code>.sch</code>/<code>.sym</code>/<code>xschemrc</code>), KiCad (<code>.kicad_sch</code>), and LTspice (<code>.asc</code>) plugins for <a href="https://github.com/why250/cktir">CktIR</a> — featuring all 12 real 5 Gb/s <a href="https://github.com/why250/serdes_sky130">SKY130 SerDes</a> blocks and 4×4 cross-EDA parity.</p>
    </div>
    <div class="meta-pills">
      <span class="pill ok">cktir-eda v{ver}</span>
      <span class="pill">@{sha}</span>
      <a class="btn" href="https://github.com/why250/cktir-eda">GitHub Repo</a>
    </div>
  </header>

  <section class="kpi-grid">
    {_render_kpi_cards(manifest)}
  </section>

  <nav class="tabs" role="tablist">
    <button class="tab-btn active" data-tab="gallery">SKY130 SerDes Xschem Gallery</button>
    <button class="tab-btn" data-tab="migration">4×4 Cross-EDA Matrix &amp; ngspice Parity</button>
    <button class="tab-btn" data-tab="quickstart">Quickstart &amp; PDK Coverage</button>
  </nav>

  <section id="tab-gallery" class="tab-panel active">
    <div class="toolbar">
      <div class="muted">Select any block to inspect its materialized Xschem hierarchy, preview SVG, source files, and download the ready-to-open project archive (<code>xschemrc</code> + <code>.sch</code> + <code>.sym</code>).</div>
      <div>{all_zip_btn}</div>
    </div>
    <div class="gallery-grid">
      <div id="task-list" class="task-list"></div>
      <div id="detail-panel" class="detail-panel"></div>
    </div>
  </section>

  <section id="tab-migration" class="tab-panel">
    <h3>4-Hop Closed-Loop Migration (<code>Xschem → KiCad → LTspice → SPICE</code>)</h3>
    {bode_block}
    {_render_hops_table(manifest)}
    <h3>4×4 Bidirectional Compatibility Matrix (<code>SERDES_TCOIL_CTLE_TOP</code>)</h3>
    {_render_matrix_table(manifest)}
  </section>

  <section id="tab-quickstart" class="tab-panel">
    <h3>Install &amp; CLI Usage</h3>
    <pre class="code">pip install "cktir[eda]"
# Optional: enable cktir-flow deterministic schematic layout handoff
pip install "cktir[eda,schematic]"

# Import any EDA schematic into canonical .ckt.json
cktir import-project my_amp.sch -o ir_out
cktir import-project my_amp.kicad_sch -o ir_out
cktir import-project my_amp.asc -o ir_out

# Materialize to Xschem, KiCad, or LTspice
cktir materialize ir_out/my_amp.ckt.json -b xschem -o xschem_proj --layout-compiler auto
cktir materialize ir_out/my_amp.ckt.json -b kicad -o kicad_proj
cktir materialize ir_out/my_amp.ckt.json -b ltspice -o ltspice_proj</pre>
    <h3>Native PDK &amp; Primitive Support</h3>
    <table class="data-table">
      <thead><tr><th>Domain</th><th>Target Symbols / Stubs</th><th>Notes</th></tr></thead>
      <tbody>
        <tr><td><code>sky130</code></td><td><code>sky130_fd_pr/*.sym</code></td><td>NFET/PFET, high-poly resistors, MIM capacitors, varactors, <code>W/L/nf/m</code> preserved</td></tr>
        <tr><td><code>gf180mcu</code></td><td><code>gf180mcu_fd_pr/*.sym</code></td><td>3.3 V / 6 V MOS &amp; passive mapping</td></tr>
        <tr><td><code>ihp_sg13g2</code></td><td><code>sg13g2_pr/*.sym</code></td><td>LV/HV MOS &amp; RF passive mapping</td></tr>
        <tr><td><code>K / S / B</code> Primitives</td><td><code>cktir_mutual.sym</code>, <code>cktir_vswitch.sym</code>, <code>cktir_bsrc.sym</code></td><td>Self-contained local stubs emitted alongside <code>xschemrc</code></td></tr>
      </tbody>
    </table>
  </section>

  <footer>
    <span>Built automatically from <code>why250/cktir-eda@{sha}</code> ({built}) · Apache-2.0</span>
    <span><a href="manifest.json">manifest.json</a> · <a href="https://why250.github.io/cktir-flow/">cktir-flow Layout Showcase</a></span>
  </footer>
</div>

<script>
const TASKS = {tasks_json};
let activeIdx = 0;
let activeFile = 0;

document.querySelectorAll('.tab-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('tab-' + btn.dataset.tab).classList.add('active');
  }});
}});

function esc(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

function renderList() {{
  const el = document.getElementById('task-list');
  el.innerHTML = TASKS.map((t, i) => `
    <button class="task-item ${{i === activeIdx ? 'active' : ''}}" data-idx="${{i}}">
      <div class="task-title">
        <span>${{esc(t.task_id)}}</span>
        <span class="badge ${{t.svs_equivalent ? 'ok' : 'fail'}}">${{t.svs_equivalent ? 'SVS PASS' : 'FAIL'}}</span>
      </div>
      <div class="task-meta">${{esc(t.module)}} · ${{t.module_count}} mod · ${{t.device_count}} dev · ${{t.sch_count}} .sch / ${{t.sym_count}} .sym</div>
    </button>
  `).join('');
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
  const stubs = (t.primitive_stubs && t.primitive_stubs.length)
    ? t.primitive_stubs.map(s => `<code>${{esc(s)}}</code>`).join(' ')
    : '<span class="muted">None</span>';
  const preview = t.preview_svg
    ? `<div class="preview-box"><img src="${{esc(t.preview_svg)}}" alt="${{esc(t.module)}} schematic preview"/></div>`
    : '<div class="preview-box"><p class="muted">SVG preview disabled in offline mode — download the .zip archive to open in Xschem.</p></div>';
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
        <h2>${{esc(t.module)}} <span class="badge ${{t.svs_equivalent ? 'ok' : 'fail'}}">${{t.svs_equivalent ? '1-WL SVS PASS' : 'FAIL'}}</span></h2>
        <div class="muted">${{esc(t.svs_summary)}} · Stubs: ${{stubs}}</div>
      </div>
      <div>${{zipBtn}}</div>
    </div>
    ${{preview}}
    <div class="file-tabs">${{fileTabs}}</div>
    <pre class="code">${{f ? esc(f.content) : ''}}</pre>
  `;
  panel.querySelectorAll('.file-tab').forEach(btn => {{
    btn.addEventListener('click', () => {{
      activeFile = Number(btn.dataset.fidx);
      renderDetail();
    }});
  }});
}}

renderList();
renderDetail();
</script>
</body>
</html>
"""
