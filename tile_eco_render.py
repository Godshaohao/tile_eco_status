#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CSV and static HTML rendering for Tile ECO Dashboard."""
from __future__ import annotations

import csv
import datetime as dt
import json
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tile_eco_parse import (
    CurrentSelection, DrvRow, DrvTypeSummary, IssueCluster, PRI_RANK,
    RepresentativeCorner, SEV_RANK, TileStatus, TimingRow, VersionSummary,
    badge, ensure_dir, fmt_delta_float, fmt_delta_int, html_escape,
    report_path_link, risk_html,
)
from tile_eco_model import DashboardModel, safe_name

def write_csv(path: Path, rows: List[Any], fields: Optional[List[str]] = None) -> None:
    ensure_dir(path.parent)
    with path.open("w", newline="", encoding="utf-8") as f:
        if not rows:
            if fields:
                csv.DictWriter(f, fieldnames=fields).writeheader()
            return
        if hasattr(rows[0], "__dataclass_fields__"):
            dicts = [asdict(r) for r in rows]
        elif isinstance(rows[0], dict):
            dicts = rows
        else:
            raise TypeError("rows must be dataclass or dict")
        fieldnames = fields or list(dicts[0].keys())
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(dicts)

# ----------------------------- HTML -----------------------------

CSS = r"""
:root{--bg:#f4f6fb;--panel:#fff;--text:#172033;--muted:#64748b;--line:#e5e7eb;--red:#dc2626;--orange:#ea580c;--yellow:#ca8a04;--green:#16a34a;--blue:#2563eb;--gray:#6b7280;--shadow:0 12px 32px rgba(15,23,42,.08)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,"Microsoft YaHei",sans-serif}.shell{max-width:1780px;margin:0 auto;padding:22px}.top{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:14px}.eyebrow{font-size:12px;color:var(--muted);font-weight:900;letter-spacing:.14em;text-transform:uppercase}h1{font-size:30px;margin:4px 0 8px}.sub{font-size:13px;color:var(--muted);line-height:1.65}.nav{display:flex;gap:8px;flex-wrap:wrap}.nav a{text-decoration:none;color:#334155;background:white;border:1px solid var(--line);border-radius:999px;padding:8px 12px;font-size:13px;font-weight:850}.callout{background:#eff6ff;border:1px solid #bfdbfe;color:#1e3a8a;border-radius:16px;padding:12px 14px;font-size:13px;font-weight:850;line-height:1.7;margin-bottom:14px}.grid{display:grid;gap:14px}.cards{grid-template-columns:repeat(7,1fr);margin-bottom:14px}.card,.panel{background:white;border:1px solid var(--line);border-radius:18px;box-shadow:var(--shadow)}.card{padding:14px}.card .k{font-size:12px;color:var(--muted);font-weight:900}.card .v{font-size:27px;font-weight:950;margin-top:5px}.card .s{font-size:12px;color:var(--muted);margin-top:5px}.panel{padding:16px;margin-bottom:14px}.ph{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:12px}h2{font-size:18px;margin:0}.desc{font-size:13px;color:var(--muted);margin-top:5px;line-height:1.55}.toolbar,.filters{display:flex;gap:8px;flex-wrap:wrap}.filters{margin:9px 0}.filters select,.filters input{border:1px solid var(--line);border-radius:10px;padding:8px 10px;background:#fff;font-size:13px}.chip{font-size:12px;padding:7px 10px;border:1px solid var(--line);border-radius:999px;background:#f8fafc;font-weight:850;color:#334155}.badge{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:4px 9px;font-size:12px;font-weight:950;white-space:nowrap}.badge:before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor}.red{color:var(--red);background:#fef2f2}.orange{color:var(--orange);background:#fff7ed}.yellow{color:var(--yellow);background:#fefce8}.green{color:var(--green);background:#f0fdf4}.blue{color:var(--blue);background:#eff6ff}.gray{color:var(--gray);background:#f3f4f6}.risk{display:flex;align-items:center;gap:8px}.bar{width:82px;height:8px;background:#e5e7eb;border-radius:999px;overflow:hidden}.bar i{display:block;height:100%;border-radius:999px}.mono{font-family:"JetBrains Mono","SFMono-Regular",Consolas,monospace;font-size:12px}.tablewrap{border:1px solid var(--line);border-radius:15px;overflow:auto;background:#fff;max-height:560px}table{border-collapse:separate;border-spacing:0;width:100%;min-width:1220px}th,td{padding:10px 11px;border-bottom:1px solid var(--line);text-align:left;font-size:13px;white-space:nowrap;vertical-align:top}th{position:sticky;top:0;z-index:2;background:#f8fafc;color:#475569;font-size:12px;letter-spacing:.04em;text-transform:uppercase;cursor:pointer}tr:last-child td{border-bottom:none}tr:hover td{background:#fbfbfd}.mainissue{max-width:430px;white-space:normal;line-height:1.45}.dist{max-width:280px;white-space:normal;line-height:1.45}.link{color:var(--blue);font-weight:850;text-decoration:none;border-bottom:1px dashed rgba(37,99,235,.35)}.mini-summary{border-left:4px solid #dbeafe;padding-left:12px;margin-top:12px}.kv{display:grid;grid-template-columns:180px 1fr;gap:8px 10px;font-size:13px}.kv div:nth-child(odd){color:var(--muted);font-weight:900}.mini{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:12px 0}.minicard{border:1px solid var(--line);background:#fafafa;border-radius:14px;padding:11px}.minicard .name{font-size:12px;color:var(--muted);font-weight:900}.minicard .val{font-size:18px;font-weight:950;margin-top:4px}.section-title{font-size:15px;font-weight:950;margin:16px 0 8px}.layer{border-left:4px solid #dbeafe;padding-left:12px;margin-top:14px}.note{font-size:12px;color:var(--muted);line-height:1.6}details{border:1px solid var(--line);border-radius:14px;overflow:hidden;background:#fff;margin-top:10px}summary{background:#f8fafc;padding:11px 13px;font-weight:900;cursor:pointer}.detailsbody{padding:12px}@media(max-width:1300px){.cards{grid-template-columns:repeat(2,1fr)}.mini{grid-template-columns:1fr}}
"""

JS_SORT_FILTER = r"""
function sortTableByHeader(e){
  const th=e.target.closest('th'); if(!th||!th.closest('table')) return;
  const table=th.closest('table'); if(!table.tBodies.length) return;
  const idx=Array.prototype.indexOf.call(th.parentNode.children, th);
  const rows=Array.from(table.tBodies[0].rows), asc=th.getAttribute('data-asc')!=='1';
  rows.sort((a,b)=>{
    const ta=(a.children[idx]?.innerText||'').replace(/,/g,''), tb=(b.children[idx]?.innerText||'').replace(/,/g,'');
    const na=parseFloat((ta.match(/-?\d+(\.\d+)?/)||[''])[0]), nb=parseFloat((tb.match(/-?\d+(\.\d+)?/)||[''])[0]);
    if(!isNaN(na)&&!isNaN(nb)) return asc?na-nb:nb-na;
    return asc?ta.localeCompare(tb):tb.localeCompare(ta);
  });
  th.setAttribute('data-asc',asc?'1':'0'); rows.forEach(r=>table.tBodies[0].appendChild(r));
}
document.addEventListener('click', sortTableByHeader);
"""


def table_html(headers: List[str], rows: List[str], table_id: str = "") -> str:
    tid = f' id="{table_id}"' if table_id else ""
    return '<div class="tablewrap"><table%s><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (
        tid,
        "".join(f"<th>{html_escape(h)}</th>" for h in headers),
        "".join(rows),
    )


def write_index_html(snapshot_dir: Path, cfg: Dict[str, Any], statuses: List[TileStatus], group_rows: List[Dict[str, Any]], score_by_tile: Dict[str, List[List[Any]]]) -> None:
    refresh = int(cfg["output"].get("auto_refresh_seconds", 0) or 0)
    meta_refresh = f'<meta http-equiv="refresh" content="{refresh}">' if refresh > 0 else ""
    total = len(statuses)
    cards = [
        ("Total Tile", total, "当前 snapshot"),
        ("Blocking", sum(1 for s in statuses if s.signoff == "BLOCKING"), "最终 required corner 未 clean"),
        ("P0", sum(1 for s in statuses if s.priority == "P0"), "立即处理/补数据"),
        ("P1", sum(1 for s in statuses if s.priority == "P1"), "本轮重点"),
        ("Data Issue", sum(1 for s in statuses if s.data != "VALID"), "SUSPECT/MISSING/PARSE_FAIL"),
        ("GC RED", sum(1 for s in statuses if "GC RED" in s.corner_distribution), "国产工艺特殊 corner"),
        ("External", sum(1 for s in statuses if "external" in s.primary_issue), "接口协同"),
    ]
    cards_html = '<section class="grid cards">' + ''.join(f'<div class="card"><div class="k">{html_escape(k)}</div><div class="v">{v}</div><div class="s">{html_escape(desc)}</div></div>' for k,v,desc in cards) + '</section>'
    group_trs = []
    for g in group_rows:
        group_trs.append(f"""
<tr onclick="filterGroup('{html_escape(g['group'])}')">
<td><b>{html_escape(g['group'])}</b></td><td>{html_escape(g['group_leader'])}</td><td>{g['tile_count']}</td>
<td>{badge('P0')} {g['p0']}</td><td>{badge('P1')} {g['p1']}</td><td>{badge('BLOCKING')} {g['blocking']}</td>
<td>{g['data_issue']}</td><td>{g['gc_red']}</td><td>{g['external']}</td><td>{g['clock_drv']}</td>
<td>{risk_html(g['worst_risk'])}</td><td class="mainissue">{html_escape(g['top_issue'])}</td>
</tr>""")
    status_json = json.dumps([asdict(s) for s in statuses], ensure_ascii=False).replace("</script>", "<\\/script>")
    tile_trs = []
    for s in sorted(statuses, key=lambda x: (-PRI_RANK.get(x.priority, 0), -x.risk_score, x.group, x.tile)):
        tile_trs.append(f"""
<tr class="tile-row" data-group="{html_escape(s.group)}" data-priority="{html_escape(s.priority)}" data-data="{html_escape(s.data)}" data-signoff="{html_escape(s.signoff)}" data-tile="{html_escape(s.tile)}">
<td>{html_escape(s.group)}</td><td>{html_escape(s.group_leader)}</td>
<td><a class="link" href="#mini" onclick="showMini('{html_escape(s.tile)}');return false;"><b>{html_escape(s.tile)}</b></a></td>
<td>{html_escape(s.owner)}</td><td>{badge(s.data)}</td><td>{badge(s.priority)}</td><td>{risk_html(s.risk_score)}</td>
<td>{badge(s.signoff)}</td><td>{badge(s.delta)}</td><td class="mainissue">{html_escape(s.primary_issue)}</td>
<td>{s.issue_count}</td><td class="dist">{html_escape(s.corner_distribution)}</td><td class="dist">{html_escape(s.drv_focus)}</td>
<td class="mono">{html_escape(s.selected_version)}</td><td><a class="link" href="{html_escape(s.detail_href)}">Open Detail</a></td>
</tr>""")
    group_options = "".join(f'<option value="{html_escape(g["group"])}">{html_escape(g["group"])}</option>' for g in group_rows)
    priority_options = "".join(f"<option>{p}</option>" for p in ["P0","P1","P2","P3","OK"])
    html_doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/>{meta_refresh}<title>{html_escape(cfg['project']['name'])}</title><style>{CSS}</style></head><body>
<div class="shell">
  <div class="top"><div><div class="eyebrow">Tile ECO · Main Dashboard</div><h1>{html_escape(cfg['project']['name'])}</h1><div class="sub">Snapshot: <b>{html_escape(snapshot_dir.name)}</b> · Review Mode: <b>{html_escape(cfg['project'].get('review_mode','closure_tracking'))}</b><br/>主 HTML 服务项目负责人和 group leader；Tile detail 独立 HTML 服务 owner/debug。</div></div><div class="nav"><a href="../../history.html">History</a><a href="#group">Group Board</a><a href="#worklist">Tile Worklist</a><a href="#policy">Policy</a></div></div>
  <div class="callout">评价链路：Project → Group Leader → Tile Owner → Issue Cluster → Evidence。主页面只做管理视角；完整 Timing/DRV/Version/Audit 在每个 tile detail 页面。</div>
  {cards_html}
  <section class="panel" id="group"><div class="ph"><div><h2>Group Board</h2><div class="desc">点击 group 行会过滤下方 Tile Worklist。</div></div><div class="toolbar"><span class="chip">Group 是一级管理对象</span><span class="chip">Group Leader → Tile Owner</span></div></div>{table_html(['Group','Group Leader','Tile数','P0','P1','Blocking','Data Issue','GC RED','External','Clock DRV','Worst Risk','Top Issue'], group_trs)}</section>
  <section class="panel" id="worklist"><div class="ph"><div><h2>Tile Worklist</h2><div class="desc">点击 tile 名显示 mini summary；点击 Open Detail 进入完整 tile HTML。</div></div></div><div class="filters"><select id="fGroup"><option value="">全部 group</option>{group_options}</select><select id="fPriority"><option value="">全部 priority</option>{priority_options}</select><select id="fData"><option value="">全部 data</option><option>VALID</option><option>SUSPECT</option><option>MISSING</option><option>PARSE_FAIL</option></select><input id="fSearch" placeholder="搜索 tile/owner/主因/gc/external"/></div>{table_html(['Group','Group Leader','Tile','Owner','Data','Priority','Risk','Signoff','Delta','Primary Issue','Issues','Corner Distribution','DRV Focus','Version','Detail'], tile_trs, 'tileTable')}<div class="mini-summary" id="mini"><div class="section-title">Selected Tile Mini Summary</div><div id="miniBody" class="note">点击上方 tile 查看 10 秒摘要。</div></div></section>
  <section class="panel" id="policy"><div class="ph"><div><h2>Policy / 页面规则</h2><div class="desc">Risk Score 用于 review 排序，不等价 signoff 通过；最终 signoff 仍要求 required corners clean。</div></div></div><div class="grid cards" style="grid-template-columns:repeat(4,1fr)"><div class="card"><div class="k">Corner Class</div><div class="s">func=常规功能；scan=test/scan；gc=国产工艺/特殊工艺 corner；other=未识别。</div></div><div class="card"><div class="k">Timing Scope</div><div class="s">internal=tile 内部；external=接口时序，可能需要上下游协同。</div></div><div class="card"><div class="k">Issue Cluster</div><div class="s">scope + class + setup/hold + path_group，用于合并 100+ corner 的重复暴露。</div></div><div class="card"><div class="k">Snapshots</div><div class="s">每 10 分钟生成独立 snapshot，latest.html 指向最新。</div></div></div></section>
</div>
<script id="statusData" type="application/json">{status_json}</script><script>{JS_SORT_FILTER}
const STATUSES=JSON.parse(document.getElementById('statusData').textContent); const byTile=Object.fromEntries(STATUSES.map(x=>[x.tile,x]));
function filterRows(){{ const g=document.getElementById('fGroup').value,p=document.getElementById('fPriority').value,d=document.getElementById('fData').value,q=document.getElementById('fSearch').value.toLowerCase(); document.querySelectorAll('#tileTable tbody tr').forEach(r=>{{let ok=true;if(g&&r.dataset.group!==g)ok=false;if(p&&r.dataset.priority!==p)ok=false;if(d&&r.dataset.data!==d)ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
function filterGroup(g){{document.getElementById('fGroup').value=g;filterRows();}}
['fGroup','fPriority','fData','fSearch'].forEach(id=>{{document.getElementById(id).addEventListener('input',filterRows);document.getElementById(id).addEventListener('change',filterRows);}});
function cls(v){{if(['P0','RED','BLOCKING','恶化','MISSING','PARSE_FAIL'].includes(v))return'red';if(['P1','ORANGE','混合','SUSPECT','NOT_CLEAN'].includes(v))return'orange';if(['P2','YELLOW'].includes(v))return'yellow';if(['P3','GRAY','UNKNOWN','无对比','不可比较','持平'].includes(v))return'gray';if(['OK','VALID','GREEN','改善','CLEAN'].includes(v))return'green';return'blue';}}
function bd(v){{return `<span class="badge ${{cls(v)}}">${{v}}</span>`}} function risk(s){{return `<div class="risk"><b>${{s}}</b><span class="bar"><i style="width:${{s}}%;background:${{s>=80?'#dc2626':s>=55?'#ea580c':s>=30?'#ca8a04':'#16a34a'}}"></i></span></div>`}}
function showMini(tile){{const s=byTile[tile];document.getElementById('miniBody').innerHTML=`<div class="kv"><div>Group / Leader</div><div><b>${{s.group}}</b> / ${{s.group_leader}}</div><div>Tile / Owner</div><div><b>${{s.tile}}</b> / ${{s.owner}}</div><div>Data / Priority / Signoff</div><div>${{bd(s.data)}} ${{bd(s.priority)}} ${{bd(s.signoff)}}</div><div>Risk / Delta</div><div>${{risk(s.risk_score)}} ${{bd(s.delta)}}</div><div>Primary Issue</div><div>${{s.primary_issue}}</div><div>Corner Distribution</div><div>${{s.corner_distribution}}</div><div>Version</div><div class="mono">${{s.selected_version}}</div><div>Detail</div><div><a class="link" href="${{s.detail_href}}">Open Full Tile Detail</a></div></div>`;}}
if(STATUSES.length) showMini(STATUSES[0].tile);
</script></body></html>"""
    (snapshot_dir / "index.html").write_text(html_doc, encoding="utf-8")


def write_tile_html(snapshot_dir: Path, cfg: Dict[str, Any], status: TileStatus, clusters: List[IssueCluster], timing_rows: List[TimingRow], drv_rows: List[DrvRow], versions: List[VersionSummary], score_rows: List[List[Any]], prev_timing_rows: Optional[List[TimingRow]] = None, selection: Optional[CurrentSelection] = None, representative_rows: Optional[List[RepresentativeCorner]] = None, drv_type_rows: Optional[List[DrvTypeSummary]] = None) -> None:
    tile_dir = snapshot_dir / "tile"
    ensure_dir(tile_dir)
    issue_trs = []
    for c in clusters:
        issue_trs.append(f"<tr><td>{html_escape(c.timing_scope)}</td><td>{html_escape(c.corner_class)}</td><td>{html_escape(c.check_type)}</td><td>{html_escape(c.path_group)}</td><td>{badge(c.severity)}</td><td>{c.corners}</td><td class='mono'>{'' if c.worst_wns is None else f'{c.worst_wns:.3f}'}</td><td class='mono'>{'' if c.worst_tns is None else f'{c.worst_tns:.3f}'}</td><td class='mono'>{c.max_num}</td><td>{badge(c.delta_status)}</td><td>{html_escape(c.delta_detail)}</td><td class='mono'>{html_escape(c.rep_corner)}</td></tr>")
    rep_trs = []
    # representative rows: primary, gc top, external top, func setup/hold top
    reps: List[Tuple[str, IssueCluster]] = []
    if clusters:
        reps.append(("Primary Issue", clusters[0]))
        gc = next((c for c in clusters if c.corner_class == "gc"), None)
        ext = next((c for c in clusters if c.timing_scope == "external"), None)
        fs = next((c for c in clusters if c.corner_class == "func" and c.check_type == "setup"), None)
        fh = next((c for c in clusters if c.corner_class == "func" and c.check_type == "hold"), None)
        for name, c in [("GC Special", gc), ("External", ext), ("Func Setup", fs), ("Func Hold", fh)]:
            if c and all(c.issue_key != e.issue_key for _, e in reps):
                reps.append((name, c))
    for name, c in reps:
        rep_trs.append(f"<tr><td>{html_escape(name)}</td><td>{html_escape(c.corner_class + ' ' + c.check_type)}</td><td>{html_escape(c.issue_key)}</td><td class='mono'>{html_escape(c.rep_corner)}</td><td>{badge(c.severity)}</td><td class='mono'>{'' if c.worst_wns is None else f'{c.worst_wns:.3f}'}</td><td class='mono'>{'' if c.worst_tns is None else f'{c.worst_tns:.3f}'}</td><td class='mono'>{c.max_num}</td><td>{badge(c.delta_status)}</td></tr>")
    rc_trs = []
    for r in representative_rows or []:
        rc_trs.append(f"<tr><td>{html_escape(r.check_type)}</td><td class='mono'>{html_escape(r.corner)}</td><td>{html_escape(r.path_group)}</td><td>{badge(r.severity)}</td><td class='mono'>{'' if r.wns is None else f'{r.wns:.3f}'}</td><td class='mono'>{'' if r.tns is None else f'{r.tns:.3f}'}</td><td class='mono'>{'' if r.num is None else r.num}</td><td class='mono'>{fmt_delta_float(r.delta_wns)}</td><td class='mono'>{fmt_delta_int(r.delta_num)}</td><td>{badge(r.delta_status)}</td><td>{html_escape(r.select_reason)}</td></tr>")
    prev_by_key = {(r.corner, r.path_group, r.check_type): r for r in (prev_timing_rows or [])}
    timing_groups = sorted({r.path_group for r in timing_rows})
    timing_group_options = "".join(f'<option value="{html_escape(g)}">{html_escape(g)}</option>' for g in timing_groups)
    max_timing_rows = int(cfg.get("output", {}).get("max_timing_rows_per_tile", 1000))
    timing_trs = []
    timing_ordered = sorted(timing_rows, key=lambda x: (x.severity == "GREEN", -SEV_RANK.get(x.severity, 0), -x.num, x.wns))[:max_timing_rows]
    for r in timing_ordered:
        prev = prev_by_key.get((r.corner, r.path_group, r.check_type))
        delta_wns = None if prev is None else r.wns - prev.wns
        delta_num = None if prev is None else r.num - prev.num
        timing_trs.append(f"<tr data-check='{html_escape(r.check_type)}' data-class='{html_escape(r.corner_class)}' data-scope='{html_escape(r.timing_scope)}' data-sev='{html_escape(r.severity)}' data-group='{html_escape(r.path_group)}'><td>{html_escape(r.check_type)}</td><td>{html_escape(r.corner_class)}</td><td>{html_escape(r.timing_scope)}</td><td class='mono'>{html_escape(r.corner)}</td><td>{html_escape(r.path_group)}</td><td>{badge(r.severity)}</td><td>{badge(r.acceptance)}</td><td class='mono'>{r.wns:.3f}</td><td class='mono'>{r.tns:.3f}</td><td class='mono'>{r.num}</td><td class='mono'>{fmt_delta_float(delta_wns)}</td><td class='mono'>{fmt_delta_int(delta_num)}</td><td>{html_escape(r.trigger_rule)}</td><td class='mono'>{r.source_line}</td><td class='mainissue'>{html_escape(r.raw)}</td></tr>")
    drv_summary_trs = []
    clock_drv_summary_trs = []
    for d in drv_type_rows or []:
        row = f"<tr data-group='{html_escape(d.drv_group)}' data-sev='{html_escape(d.severity)}' data-nonzero='{1 if d.max_count > 0 else 0}'><td>{html_escape(d.drv_group)}</td><td>{html_escape(d.drv_type)}</td><td>{badge(d.severity)}</td><td class='mono'>{d.max_count}</td><td class='mono'>{d.nonzero_corner_count}</td><td class='mono'>{html_escape(d.worst_corner)}</td><td>{badge(d.delta_status)}</td><td class='mono'>{fmt_delta_int(d.delta_count)}</td><td class='mainissue'>{html_escape(d.note)}</td></tr>"
        drv_summary_trs.append(row)
        if d.drv_group == "clock":
            clock_drv_summary_trs.append(row)
    drv_trs = []
    for d in sorted(drv_rows, key=lambda x: (SEV_RANK.get(x.severity,0), x.count), reverse=True):
        drv_trs.append(f"<tr><td>{html_escape(d.drv_group)}</td><td>{html_escape(d.drv_type)}</td><td>{badge(d.severity)}</td><td>{badge(d.acceptance)}</td><td class='mono'>{d.count}</td><td class='mono'>{html_escape(d.corner)}</td><td>{html_escape(d.corner_class)}</td><td>{html_escape(d.trigger_rule)}</td><td class='mono'>{d.source_line}</td><td class='mainissue'>{html_escape(d.raw)}</td></tr>")
    status_report_link = report_path_link(status.report_path)
    if selection is None:
        selection = CurrentSelection(status.tile, status.selected_version, "", "latest_valid", "OK", "latest VALID version", "", 0, 0, status.previous_version if status.previous_version != "-" else "", status.report_path)
    selection_html = f"<div class='kv'><div>selection_policy</div><div>{html_escape(selection.selection_policy)}</div><div>selection_status</div><div>{badge(selection.selection_status)}</div><div>selection_reason</div><div>{html_escape(selection.selection_reason)}</div><div>selection_warning</div><div>{html_escape(selection.selection_warning or '-')}</div><div>version_count</div><div>{selection.version_count}</div><div>valid_version_count</div><div>{selection.valid_version_count}</div><div>previous_valid_version</div><div class='mono'>{html_escape(selection.previous_valid_version or '-')}</div></div>"
    ver_trs = []
    for v in sorted(versions, key=lambda x: x.version_sort_key):
        selected = "SELECTED" if v.version == status.selected_version else "PREVIOUS" if v.version == status.previous_version else "FOUND"
        ver_trs.append(f"<tr><td class='mono'>{html_escape(v.version)}</td><td>{badge(v.quality_status)}</td><td>{html_escape(v.quality_reason)}</td><td>{v.corner_count}</td><td>{v.timing_rows}</td><td>{v.drv_rows}</td><td class='mono'>{'' if v.worst_wns is None else f'{v.worst_wns:.3f}'}</td><td>{v.max_num}</td><td>{v.fail_corner_count}</td><td>{badge(selected)}</td><td class='mono'>{report_path_link(v.report_path, 'pt.rpt')}</td></tr>")
    score_trs = [f"<tr><td>{html_escape(r[0])}</td><td class='mono'>{html_escape(r[1])}</td><td>{html_escape(r[2])}</td></tr>" for r in score_rows]
    html_doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/><title>{html_escape(status.tile)} Detail</title><style>{CSS}</style></head><body><div class="shell">
<div class="top"><div><div class="eyebrow">Tile Detail · {html_escape(status.group)}</div><h1>{html_escape(status.tile)}</h1><div class="sub">Group: <b>{html_escape(status.group)}</b> / Leader: <b>{html_escape(status.group_leader)}</b> / Owner: <b>{html_escape(status.owner)}</b><br/>Snapshot: <b>{html_escape(snapshot_dir.name)}</b> · <a class="link" href="../index.html">Back to Main Dashboard</a></div></div></div>
<div class="callout">分层详情：结论层 → 问题簇层 → 代表 corner 层 → Timing/DRV 表格定位层 → Version/Quality/Audit。</div>
<section class="panel"><div class="section-title">1. 结论层：10 秒判断</div><div class="kv"><div>Data / Priority / Signoff</div><div>{badge(status.data)} {badge(status.priority)} {badge(status.signoff)}</div><div>Risk / Delta</div><div>{risk_html(status.risk_score)} {badge(status.delta)}</div><div>Primary Issue</div><div>{html_escape(status.primary_issue)}</div><div>Issue Count</div><div>{status.issue_count}</div><div>Corner Distribution</div><div>{html_escape(status.corner_distribution)}</div><div>DRV Focus</div><div>{html_escape(status.drv_focus)}</div><div>Selected / Previous</div><div class="mono">{html_escape(status.selected_version)} / {html_escape(status.previous_version)}</div><div>pt.rpt</div><div class="mono">{status_report_link}</div></div></section>
<section class="panel"><div class="section-title">2. 问题簇层：Issue Cluster</div>{table_html(['Scope','Class','Check','Path Group','Severity','Corners','Worst WNS','Worst TNS','Max NUM','Delta','Delta Detail','Rep Corner'], issue_trs)}</section>
<section class="panel"><div class="section-title">3. 代表 Corner 层</div><div class="desc">Representative Setup/Hold Corner 继承 v3 的定位方式，可用配置指定 manual_override；下方仍保留 v4 的 cluster representative。</div><div class="section-title">Representative Setup/Hold Corner</div>{table_html(['Check','Corner','Path Group','Severity','WNS','TNS','NUM','Delta WNS','Delta NUM','Delta','Select Reason'], rc_trs)}<div class="section-title">Issue Cluster Representatives</div>{table_html(['Type','Bucket','Issue Key','Representative Corner','Severity','WNS','TNS','NUM','Delta'], rep_trs)}</section>
<section class="panel"><div class="section-title">4. 表格定位层：Timing Summary</div><div class="desc">沿用 v3 的 debug 表格能力：支持 setup/hold、severity、path_group、corner/raw 搜索，并显示与上一有效 version 的 Delta。</div><div class="filters"><select id="tfCheck"><option value="">setup+hold</option><option value="setup">setup</option><option value="hold">hold</option></select><select id="tfClass"><option value="">func/scan/gc/other</option><option value="func">func</option><option value="scan">scan</option><option value="gc">gc</option><option value="other">other</option></select><select id="tfScope"><option value="">internal/external</option><option value="internal">internal</option><option value="external">external</option></select><select id="tfSev"><option value="">severity all</option><option>RED</option><option>ORANGE</option><option>YELLOW</option><option>GREEN</option></select><select id="tfGroup"><option value="">all path_group</option>{timing_group_options}</select><input id="tfSearch" placeholder="搜索 corner/path_group/rule/raw"/></div>{table_html(['Check','Class','Scope','Corner','Path Group','Severity','Acceptance','WNS','TNS','NUM','Delta WNS','Delta NUM','Rule Hit','Line','Raw'], timing_trs, 'timingTable')}</section>
<section class="panel"><div class="section-title">5. DRV 层：Clock/DRV Summary</div><div class="filters"><select id="dfGroup"><option value="">all drv_group</option><option>clock</option><option>annotation</option><option>physical</option><option>other</option></select><select id="dfSev"><option value="">severity all</option><option>RED</option><option>ORANGE</option><option>YELLOW</option><option>GREEN</option></select><label class="chip"><input id="dfNonzero" type="checkbox"/> nonzero only</label><input id="dfSearch" placeholder="搜索 drv_type/corner/rule"/></div><div class="section-title">Clock DRV Summary</div>{table_html(['DRV Group','DRV Type','Severity','Max','Nonzero Corners','Worst Corner','Delta','Delta Count','Note'], clock_drv_summary_trs, 'clockDrvSummaryTable')}<div class="section-title">Full DRV Summary</div>{table_html(['DRV Group','DRV Type','Severity','Max','Nonzero Corners','Worst Corner','Delta','Delta Count','Note'], drv_summary_trs, 'drvSummaryTable')}<details><summary>Raw DRV Rows</summary><div class="detailsbody">{table_html(['DRV Group','DRV Type','Severity','Acceptance','Count','Corner','Corner Class','Rule Hit','Line','Raw'], drv_trs)}</div></details></section>
<section class="panel"><details open><summary>6. Version History / Risk Score / Audit</summary><div class="detailsbody"><div class="section-title">Version Selection Audit</div>{selection_html}<div class="section-title">Version History</div>{table_html(['Version','Quality','Reason','Corners','Timing Rows','DRV Rows','Worst WNS','Max NUM','Fail Corners','Status','Report Path'], ver_trs)}<div class="section-title">Risk Score Breakdown</div>{table_html(['Score Item','Points','Reason'], score_trs)}<div class="note">真实工程中继续保留 selection policy、quality policy、raw CSV 和 report path。当前页面为该 snapshot 的固定证据页。</div></div></details></section>
</div><script>{JS_SORT_FILTER}
function filterTiming(){{ const c=document.getElementById('tfCheck').value,k=document.getElementById('tfClass').value,s=document.getElementById('tfScope').value,sev=document.getElementById('tfSev').value,g=document.getElementById('tfGroup').value,q=document.getElementById('tfSearch').value.toLowerCase(); document.querySelectorAll('#timingTable tbody tr').forEach(r=>{{let ok=true;if(c&&r.dataset.check!==c)ok=false;if(k&&r.dataset.class!==k)ok=false;if(s&&r.dataset.scope!==s)ok=false;if(sev&&r.dataset.sev!==sev)ok=false;if(g&&r.dataset.group!==g)ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
['tfCheck','tfClass','tfScope','tfSev','tfGroup','tfSearch'].forEach(id=>{{const el=document.getElementById(id); if(el){{el.addEventListener('input',filterTiming); el.addEventListener('change',filterTiming);}}}});
function filterDrvSummary(){{ const g=document.getElementById('dfGroup').value,sev=document.getElementById('dfSev').value,nz=document.getElementById('dfNonzero').checked,q=document.getElementById('dfSearch').value.toLowerCase(); document.querySelectorAll('#clockDrvSummaryTable tbody tr,#drvSummaryTable tbody tr').forEach(r=>{{let ok=true;if(g&&r.dataset.group!==g)ok=false;if(sev&&r.dataset.sev!==sev)ok=false;if(nz&&r.dataset.nonzero!=='1')ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
['dfGroup','dfSev','dfNonzero','dfSearch'].forEach(id=>{{const el=document.getElementById(id); if(el){{el.addEventListener('input',filterDrvSummary); el.addEventListener('change',filterDrvSummary);}}}});
</script></body></html>"""
    (tile_dir / f"{safe_name(status.tile)}.html").write_text(html_doc, encoding="utf-8")


def write_latest_and_history(report_root: Path, snapshot_id: str, statuses: List[TileStatus], group_rows: List[Dict[str, Any]], cfg: Dict[str, Any]) -> None:
    latest = report_root / "latest.html"
    latest.write_text(f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=snapshots/{snapshot_id}/index.html"><a href="snapshots/{snapshot_id}/index.html">Open latest report</a>', encoding="utf-8")
    manifest_csv = report_root / "manifest.csv"
    existed = manifest_csv.exists()
    row = {
        "snapshot_id": snapshot_id,
        "datetime": dt.datetime.now().isoformat(timespec="seconds"),
        "path": f"snapshots/{snapshot_id}/index.html",
        "total_tiles": len(statuses),
        "p0": sum(1 for s in statuses if s.priority == "P0"),
        "p1": sum(1 for s in statuses if s.priority == "P1"),
        "blocking": sum(1 for s in statuses if s.signoff == "BLOCKING"),
        "data_issue": sum(1 for s in statuses if s.data != "VALID"),
        "gc_red": sum(1 for s in statuses if "GC RED" in s.corner_distribution),
        "external": sum(1 for s in statuses if "external" in s.primary_issue),
        "worst_group": max(group_rows, key=lambda g: g["worst_risk"])["group"] if group_rows else "-",
        "worst_tile": max(statuses, key=lambda s: s.risk_score).tile if statuses else "-",
    }
    ensure_dir(manifest_csv.parent)
    with manifest_csv.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(row.keys()))
        if not existed:
            writer.writeheader()
        writer.writerow(row)
    # history page
    rows = []
    try:
        with manifest_csv.open("r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rows.append(r)
    except Exception:
        rows = []
    trs = []
    for r in reversed(rows[-200:]):
        trs.append(f"<tr><td class='mono'>{html_escape(r.get('snapshot_id'))}</td><td>{html_escape(r.get('datetime'))}</td><td>{r.get('total_tiles')}</td><td>{badge('P0')} {r.get('p0')}</td><td>{badge('P1')} {r.get('p1')}</td><td>{badge('BLOCKING')} {r.get('blocking')}</td><td>{html_escape(r.get('worst_group'))}</td><td>{html_escape(r.get('worst_tile'))}</td><td><a class='link' href='{html_escape(r.get('path'))}'>Open</a></td></tr>")
    hist = f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>Tile ECO History</title><style>{CSS}</style></head><body><div class='shell'><div class='top'><div><div class='eyebrow'>Tile ECO · History</div><h1>历史报告</h1><div class='sub'><a class='link' href='latest.html'>Open Latest</a></div></div></div><section class='panel'>{table_html(['Snapshot','Datetime','Tiles','P0','P1','Blocking','Worst Group','Worst Tile','Link'], trs)}</section></div><script>{JS_SORT_FILTER}</script></body></html>"
    (report_root / "history.html").write_text(hist, encoding="utf-8")

# ----------------------------- main pipeline -----------------------------



def unique_snapshot_dir(report_root: Path, snapshot_id: str) -> Tuple[str, Path]:
    base = report_root / "snapshots" / snapshot_id
    if not base.exists():
        return snapshot_id, base
    for idx in range(1, 1000):
        candidate_id = f"{snapshot_id}_{idx:02d}"
        candidate = report_root / "snapshots" / candidate_id
        if not candidate.exists():
            return candidate_id, candidate
    raise RuntimeError(f"cannot allocate unique snapshot directory for {snapshot_id}")


def render_dashboard_model(model: DashboardModel, cfg: Dict[str, Any]) -> Path:
    report_root = Path(cfg["output"]["report_root"]).expanduser().resolve()
    snapshot_id, snapshot_dir = unique_snapshot_dir(report_root, model.snapshot_id)
    tmp_dir = report_root / ".building" / snapshot_id
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    ensure_dir(tmp_dir)
    ensure_dir(tmp_dir / "data")
    ensure_dir(tmp_dir / "tile")

    model.snapshot_id = snapshot_id
    write_csv(tmp_dir / "data" / "tile_report_discovery.csv", model.reports)
    write_csv(tmp_dir / "data" / "tile_version_quality.csv", model.summaries)
    write_csv(tmp_dir / "data" / "tile_timing_long.csv", model.all_timing)
    write_csv(tmp_dir / "data" / "tile_drv_long.csv", model.all_drv)
    write_csv(tmp_dir / "data" / "tile_issue_cluster_summary.csv", model.all_clusters)
    write_csv(tmp_dir / "data" / "tile_current_selection.csv", model.selection_rows)
    write_csv(tmp_dir / "data" / "tile_delta_summary.csv", model.delta_rows)
    write_csv(tmp_dir / "data" / "tile_representative_corner.csv", model.all_representatives)
    write_csv(tmp_dir / "data" / "tile_drv_type_summary.csv", model.all_drv_type_summary)
    write_csv(tmp_dir / "data" / "tile_current_status.csv", model.statuses)
    write_csv(tmp_dir / "data" / "tile_group_summary.csv", model.group_rows)
    risk_rows = []
    for tile, rows in model.score_by_tile.items():
        for item, points, reason in rows:
            risk_rows.append({"tile": tile, "score_item": item, "points": points, "reason": reason})
    write_csv(tmp_dir / "data" / "tile_risk_score.csv", risk_rows)
    rules_path = cfg.get("_rules_file_path")
    if rules_path and Path(rules_path).exists():
        shutil.copyfile(rules_path, tmp_dir / "data" / "tile_eco_rules.yaml")

    write_index_html(tmp_dir, cfg, model.statuses, model.group_rows, model.score_by_tile)
    for s in model.statuses:
        prev_timing = model.timing_by.get((s.tile, s.previous_version), []) if s.previous_version and s.previous_version != "-" else []
        write_tile_html(
            tmp_dir,
            cfg,
            s,
            model.clusters_by_tile.get(s.tile, []),
            model.timing_by.get((s.tile, s.selected_version), []),
            model.drv_by.get((s.tile, s.selected_version), []),
            model.vers_by_tile.get(s.tile, []),
            model.score_by_tile.get(s.tile, []),
            prev_timing_rows=prev_timing,
            selection=model.selection_by_tile.get(s.tile),
            representative_rows=model.representative_by_tile.get(s.tile, []),
            drv_type_rows=model.drv_type_by_tile.get(s.tile, []),
        )

    ensure_dir(snapshot_dir.parent)
    shutil.move(str(tmp_dir), str(snapshot_dir))
    write_latest_and_history(report_root, snapshot_id, model.statuses, model.group_rows, cfg)
    return snapshot_dir
