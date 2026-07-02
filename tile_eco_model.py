#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Model and policy logic for Tile ECO Dashboard."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tile_eco_parse import (
    CurrentSelection, DrvRow, DrvTypeSummary, IssueCluster, PRI_RANK,
    RepresentativeCorner, ReportInfo, SEV_RANK, TileMeta, TileStatus,
    TimingRow, VersionSummary, discover_reports, parse_report, read_tile_list,
)


@dataclass
class DashboardModel:
    snapshot_id: str
    reports: List[ReportInfo]
    summaries: List[VersionSummary]
    all_timing: List[TimingRow]
    all_drv: List[DrvRow]
    statuses: List[TileStatus]
    group_rows: List[Dict[str, Any]]
    selection_rows: List[CurrentSelection]
    delta_rows: List[Dict[str, Any]]
    all_clusters: List[IssueCluster]
    all_representatives: List[RepresentativeCorner]
    all_drv_type_summary: List[DrvTypeSummary]
    score_by_tile: Dict[str, List[List[Any]]]
    clusters_by_tile: Dict[str, List[IssueCluster]]
    representative_by_tile: Dict[str, List[RepresentativeCorner]]
    drv_type_by_tile: Dict[str, List[DrvTypeSummary]]
    timing_by: Dict[Tuple[str, str], List[TimingRow]]
    drv_by: Dict[Tuple[str, str], List[DrvRow]]
    vers_by_tile: Dict[str, List[VersionSummary]]
    selection_by_tile: Dict[str, CurrentSelection]


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)

def valid_for_selection(v: VersionSummary) -> bool:
    return v.quality_status == "VALID"


def valid_for_delta(v: VersionSummary, cfg: Dict[str, Any]) -> bool:
    if v.quality_status == "VALID":
        return True
    return bool(cfg.get("quality", {}).get("include_suspect_for_delta", False) and v.quality_status == "SUSPECT")


def select_versions_with_audit(summaries: List[VersionSummary], cfg: Dict[str, Any]) -> Tuple[Dict[str, Tuple[Optional[VersionSummary], Optional[VersionSummary]]], List[CurrentSelection]]:
    by_tile: Dict[str, List[VersionSummary]] = {}
    for s in summaries:
        by_tile.setdefault(s.tile, []).append(s)
    out: Dict[str, Tuple[Optional[VersionSummary], Optional[VersionSummary]]] = {}
    audits: List[CurrentSelection] = []
    manual = cfg.get("selection", {}).get("manual_override", {}) or {}
    fallback = cfg.get("selection", {}).get("fallback", {}).get("if_manual_invalid", "latest_valid")
    for tile, arr in by_tile.items():
        arr = sorted(arr, key=lambda x: x.version_sort_key)
        valid = [x for x in arr if valid_for_selection(x)]
        selected: Optional[VersionSummary] = None
        prev: Optional[VersionSummary] = None
        policy = "latest_valid"
        status = "OK"
        reason = "latest VALID version"
        warning = ""
        mid = manual.get(tile)
        if mid:
            policy = "manual_override"
            selected = next((x for x in arr if x.version == mid and valid_for_selection(x)), None)
            if selected:
                reason = "manual override version"
            else:
                warning = f"manual_override={mid} invalid or not VALID"
                if fallback != "latest_valid":
                    status = "ERROR"
                    reason = warning
        if selected is None and valid and status != "ERROR":
            policy = "latest_valid" if not mid else "manual_override_fallback_latest_valid"
            selected = valid[-1]
            reason = "latest VALID version" if not warning else f"{warning}; fallback latest VALID"
        if selected is None and not valid:
            policy = "unknown" if not mid else policy
            status = "UNKNOWN" if status != "ERROR" else status
            selected = arr[-1] if arr else None
            reason = "no VALID version; using latest discovered for audit" if selected else "no version discovered"
        if selected and valid:
            prev_candidates = [x for x in valid if x.version_sort_key < selected.version_sort_key]
            prev = prev_candidates[-1] if prev_candidates else None
        else:
            prev = None
        out[tile] = (selected, prev)
        audits.append(CurrentSelection(
            tile=tile,
            selected_version=selected.version if selected else "",
            selected_version_sort_key=selected.version_sort_key if selected else "",
            selection_policy=policy,
            selection_status=status,
            selection_reason=reason,
            selection_warning=warning,
            version_count=len(arr),
            valid_version_count=len(valid),
            previous_valid_version=prev.version if prev else "",
            report_path=selected.report_path if selected else "",
        ))
    return out, audits


def select_versions(summaries: List[VersionSummary], cfg: Dict[str, Any]) -> Dict[str, Tuple[Optional[VersionSummary], Optional[VersionSummary]]]:
    selections, _audits = select_versions_with_audit(summaries, cfg)
    return selections


def issue_key(r: TimingRow) -> str:
    return f"{r.timing_scope}/{r.corner_class}/{r.check_type}/{r.path_group}"


def choose_rep(rows: List[TimingRow]) -> TimingRow:
    return sorted(rows, key=lambda r: (SEV_RANK.get(r.severity, 0), r.num, -r.wns if r.wns is not None else 0), reverse=True)[0]


def aggregate_issues(tile: str, version: str, rows: List[TimingRow], prev_rows: List[TimingRow]) -> List[IssueCluster]:
    curr_by: Dict[str, List[TimingRow]] = {}
    prev_by: Dict[str, List[TimingRow]] = {}
    for r in rows:
        if SEV_RANK.get(r.severity, 0) > 0:
            curr_by.setdefault(issue_key(r), []).append(r)
    for r in prev_rows:
        if SEV_RANK.get(r.severity, 0) > 0:
            prev_by.setdefault(issue_key(r), []).append(r)
    clusters: List[IssueCluster] = []
    for key, rs in curr_by.items():
        rep = choose_rep(rs)
        sev = max((r.severity for r in rs), key=lambda s: SEV_RANK.get(s, 0))
        corners = len({r.corner for r in rs})
        worst_wns = min(r.wns for r in rs)
        worst_tns = min(r.tns for r in rs)
        max_num = max(r.num for r in rs)
        prs = prev_by.get(key, [])
        if prs:
            p_wns = min(r.wns for r in prs)
            p_num = max(r.num for r in prs)
            d_wns = worst_wns - p_wns
            d_num = max_num - p_num
            if d_wns < -0.005 or d_num > 50:
                delta = "恶化"
            elif d_wns > 0.005 or d_num < -50:
                delta = "改善"
            elif (d_wns > 0 and d_num > 0) or (d_wns < 0 and d_num < 0):
                delta = "混合"
            else:
                delta = "持平"
            detail = f"ΔWNS={d_wns:+.3f}, ΔNUM={d_num:+d}"
        else:
            delta, detail = "无对比", "new/no previous cluster"
        clusters.append(IssueCluster(tile, version, key, rep.timing_scope, rep.corner_class, rep.check_type, rep.path_group, sev, corners, worst_wns, worst_tns, max_num, delta, detail, rep.corner))
    return sorted(clusters, key=lambda c: (SEV_RANK.get(c.severity, 0), c.corners, c.max_num), reverse=True)


def summarize_corner_distribution(clusters: List[IssueCluster]) -> str:
    if not clusters:
        return "FUNC GREEN | SCAN GREEN | GC GREEN"
    d: Dict[str, Dict[str, int]] = {}
    for c in clusters:
        dd = d.setdefault(c.corner_class.upper(), {"RED":0,"ORANGE":0,"YELLOW":0})
        if c.severity in dd:
            dd[c.severity] += c.corners
    parts = []
    for cls_name in ["FUNC", "SCAN", "GC", "OTHER"]:
        if cls_name in d:
            dd = d[cls_name]
            sev = "RED" if dd["RED"] else "ORANGE" if dd["ORANGE"] else "YELLOW"
            cnt = dd[sev]
            parts.append(f"{cls_name} {sev} {cnt}")
        elif cls_name in ["FUNC", "SCAN", "GC"]:
            parts.append(f"{cls_name} GREEN")
    return " | ".join(parts)


def summarize_drv(tile: str, version: str, drv_rows: List[DrvRow]) -> str:
    bad = [d for d in drv_rows if SEV_RANK.get(d.severity, 0) > 0]
    clock = [d for d in bad if d.drv_group == "clock"]
    if clock:
        worst = sorted(clock, key=lambda d: (SEV_RANK.get(d.severity,0), d.count), reverse=True)[0]
        return f"CLK {worst.severity}: {worst.drv_type}={worst.count}"
    if bad:
        worst = sorted(bad, key=lambda d: (SEV_RANK.get(d.severity,0), d.count), reverse=True)[0]
        return f"{worst.drv_group.upper()} {worst.severity}: {worst.drv_type}={worst.count}"
    return "DRV OK"


def delta_label(delta_wns: Optional[float], delta_num: Optional[int]) -> str:
    if delta_wns is None and delta_num is None:
        return "无对比"
    worse = (delta_wns is not None and delta_wns < -0.005) or (delta_num is not None and delta_num > 50)
    better = (delta_wns is not None and delta_wns > 0.005) or (delta_num is not None and delta_num < -50)
    if worse and not better:
        return "恶化"
    if better and not worse:
        return "改善"
    if worse and better:
        return "混合"
    return "持平"


def select_representative_corner(tile: str, version: str, check_type: str, rows: List[TimingRow], prev_rows: List[TimingRow], cfg: Dict[str, Any]) -> RepresentativeCorner:
    candidates = [r for r in rows if r.check_type == check_type]
    if not candidates:
        return RepresentativeCorner(tile, version, check_type, "-", "-", "GRAY", None, None, None, None, None, "无对比", f"no {check_type} rows")
    reason = "auto: severity > NUM > WNS > TNS"
    override = cfg.get("representative_corners", {}).get("manual_override", {}).get(tile, {}).get(check_type)
    if override:
        matched = [r for r in candidates if r.corner == override]
        if matched:
            candidates = matched
            reason = f"manual_override: {override}"
        else:
            reason = f"manual_override={override} not found; fallback auto"
    best = sorted(candidates, key=lambda r: (SEV_RANK.get(r.severity, 0), r.num, -r.wns, -r.tns), reverse=True)[0]
    prev = next((p for p in prev_rows if p.corner == best.corner and p.path_group == best.path_group and p.check_type == best.check_type), None)
    delta_wns = None if prev is None else best.wns - prev.wns
    delta_num = None if prev is None else best.num - prev.num
    return RepresentativeCorner(tile, version, check_type, best.corner, best.path_group, best.severity, best.wns, best.tns, best.num, delta_wns, delta_num, delta_label(delta_wns, delta_num), reason)


def summarize_drv_types(tile: str, version: str, rows: List[DrvRow], prev_rows: List[DrvRow]) -> List[DrvTypeSummary]:
    prev_max: Dict[str, int] = {}
    for p in prev_rows:
        prev_max[p.drv_type] = max(prev_max.get(p.drv_type, 0), p.count)
    out: List[DrvTypeSummary] = []
    for dtype in sorted({r.drv_type for r in rows}):
        rs = [r for r in rows if r.drv_type == dtype]
        worst = sorted(rs, key=lambda r: (SEV_RANK.get(r.severity, 0), r.count), reverse=True)[0]
        max_count = max(r.count for r in rs)
        nonzero = [r for r in rs if r.count > 0]
        old = prev_max.get(dtype)
        delta_count = None if old is None else max_count - old
        if delta_count is None:
            delta_status = "无对比"
        elif delta_count > 0:
            delta_status = "恶化"
        elif delta_count < 0:
            delta_status = "改善"
        else:
            delta_status = "持平"
        note = worst.trigger_rule if worst.trigger_rule else drv_rule_hit(worst)
        out.append(DrvTypeSummary(tile, version, worst.drv_group, dtype, max_count, len({r.corner for r in nonzero}), worst.corner, worst.severity, delta_status, delta_count, note))
    order = {"clock": 0, "annotation": 1, "physical": 2, "other": 3}
    return sorted(out, key=lambda d: (order.get(d.drv_group, 9), -SEV_RANK.get(d.severity, 0), -d.max_count, d.drv_type))


def _score_rule_value(cfg: Dict[str, Any], name: str, default: Any) -> Any:
    return cfg.get("policy", {}).get("score_rules", {}).get(name, default)


def score_spread(corners: int, cfg: Optional[Dict[str, Any]] = None) -> int:
    bands = _score_rule_value(cfg or {}, "corner_spread", [
        {"min_corners": 51, "points": 18},
        {"min_corners": 21, "points": 14},
        {"min_corners": 6, "points": 8},
        {"min_corners": 1, "points": 3},
    ])
    for item in bands:
        if corners >= int(item.get("min_corners", 0)):
            return int(item.get("points", 0))
    return 0


def score_diversity(n: int, cfg: Optional[Dict[str, Any]] = None) -> int:
    bands = _score_rule_value(cfg or {}, "issue_diversity", [
        {"min_clusters": 6, "points": 14},
        {"min_clusters": 4, "points": 10},
        {"min_clusters": 2, "points": 4},
        {"min_clusters": 1, "points": 2},
    ])
    for item in bands:
        if n >= int(item.get("min_clusters", 0)):
            return int(item.get("points", 0))
    return 0


def primary_issue_score(c: Optional[IssueCluster], cfg: Optional[Dict[str, Any]] = None) -> int:
    if c is None:
        return 0
    rules = _score_rule_value(cfg or {}, "primary_issue", {})
    by_severity = rules.get("by_severity", {"RED": 28, "ORANGE": 18, "YELLOW": 8, "GREEN": 0})
    base = int(by_severity.get(c.severity, 0))
    if c.corner_class == "gc" and c.severity == "RED":
        base = max(base, int(rules.get("gc_red_min", 24)))
    if c.timing_scope == "external" and c.severity == "RED":
        base = min(base, int(rules.get("external_red_cap", 24)))
    if c.timing_scope == "internal" and c.corner_class == "func" and c.severity == "RED":
        base += int(rules.get("internal_func_red_bonus", 6))
    if c.worst_wns is not None and c.worst_wns < float(rules.get("extreme_wns_ns", -0.10)):
        base += int(rules.get("extreme_wns_bonus", 4))
    return min(base, int(rules.get("max_points", 38)))


def drv_score(drv_rows: List[DrvRow], cfg: Optional[Dict[str, Any]] = None) -> int:
    if not drv_rows:
        return 0
    rules = _score_rule_value(cfg or {}, "drv", {})
    clock_points = rules.get("clock", {"RED": 14, "ORANGE": 9, "YELLOW": 5})
    other_points = rules.get("other", {"RED": 8, "ORANGE": 8, "YELLOW": 3})
    worst_clock = [d for d in drv_rows if d.drv_group == "clock" and SEV_RANK.get(d.severity, 0) > 0]
    if worst_clock:
        w = sorted(worst_clock, key=lambda d: (SEV_RANK.get(d.severity, 0), d.count), reverse=True)[0]
        return int(clock_points.get(w.severity, 0))
    worst = [d for d in drv_rows if SEV_RANK.get(d.severity, 0) > 0]
    if worst:
        w = sorted(worst, key=lambda d: (SEV_RANK.get(d.severity, 0), d.count), reverse=True)[0]
        return int(other_points.get(w.severity, 0))
    return 0


def _rule_matches(rule: Dict[str, Any], status: str, clusters: List[IssueCluster], drv_rows: List[DrvRow], score: int) -> bool:
    when = rule.get("when", {})
    data_status = when.get("data_status_in")
    if data_status and status not in set(data_status):
        return False
    min_score = when.get("min_sort_score")
    if min_score is not None and score < int(min_score):
        return False
    if when.get("gc_red_worse"):
        if not any(c.corner_class == "gc" and c.severity == "RED" and c.delta_status == "恶化" for c in clusters):
            return False
    if when.get("gc_red"):
        if not any(c.corner_class == "gc" and c.severity == "RED" for c in clusters):
            return False
    if when.get("external_red"):
        if not any(c.timing_scope == "external" and c.severity == "RED" for c in clusters):
            return False
    clock_sev = when.get("clock_drv_severity_in")
    if clock_sev:
        allowed = set(clock_sev)
        if not any(d.drv_group == "clock" and d.severity in allowed for d in drv_rows):
            return False
    if when.get("any_blocking_timing"):
        if not any(SEV_RANK.get(c.severity, 0) > 0 for c in clusters):
            return False
    if when.get("any_drv_issue"):
        if not any(SEV_RANK.get(d.severity, 0) > 0 for d in drv_rows):
            return False
    return True


def evaluate_priority_rules(status: str, clusters: List[IssueCluster], drv_rows: List[DrvRow], score: int, cfg: Dict[str, Any]) -> Tuple[str, str, str]:
    rules = cfg.get("policy", {}).get("priority_rules", [])
    for rule in rules:
        if _rule_matches(rule, status, clusters, drv_rows, score):
            return str(rule.get("priority", "OK")), str(rule.get("id", "unnamed_rule")), str(rule.get("reason", "matched explicit priority rule"))
    if status == "SUSPECT":
        return "P3", "data_suspect", "SUSPECT data needs review before signoff trust"
    if clusters or any(SEV_RANK.get(d.severity, 0) > 0 for d in drv_rows):
        return "P3", "any_open_issue", "Open timing/DRV issue exists"
    return "OK", "clean", "No open timing/DRV issue under current policy"


def risk_and_priority(status: str, clusters: List[IssueCluster], drv_rows: List[DrvRow], cfg: Dict[str, Any]) -> Tuple[int, str, str, List[List[Any]], str]:
    score_rows: List[List[Any]] = []
    if status in {"MISSING", "PARSE_FAIL"}:
        score = int(_score_rule_value(cfg, "data_missing_score", 100))
        priority, rule_id, reason = evaluate_priority_rules(status, clusters, drv_rows, score, cfg)
        score_rows.append(["Data", score, status])
        score_rows.append(["Priority Rule", priority, f"{rule_id}: {reason}"])
        return score, priority, "UNKNOWN", score_rows, "数据未知，先补报告/解析"
    data_score = int(_score_rule_value(cfg, "data_suspect", 15)) if status == "SUSPECT" else 0
    primary = clusters[0] if clusters else None
    primary_score = primary_issue_score(primary, cfg)
    diversity_score = score_diversity(len(clusters), cfg)
    total_corners = sum(c.corners for c in clusters)
    spread = score_spread(total_corners, cfg)
    gc_red = [c for c in clusters if c.corner_class == "gc" and c.severity == "RED"]
    gc_rules = _score_rule_value(cfg, "gc_special", {"red_worse": 14, "red": 10})
    gc_score = int(gc_rules.get("red_worse", 14)) if any(c.delta_status == "恶化" for c in gc_red) else int(gc_rules.get("red", 10)) if gc_red else 0
    dscore = drv_score(drv_rows, cfg)
    deltas = [c.delta_status for c in clusters[:3]]
    delta_rules = _score_rule_value(cfg, "delta", {"primary_worse": 12, "any_worse": 7, "any_better": -8})
    if "恶化" in deltas:
        delta_score = int(delta_rules.get("primary_worse", 12)) if primary and primary.delta_status == "恶化" else int(delta_rules.get("any_worse", 7))
    elif "改善" in deltas:
        delta_score = int(delta_rules.get("any_better", -8))
    else:
        delta_score = 0
    score = max(0, min(100, data_score + primary_score + diversity_score + spread + gc_score + dscore + delta_score))
    priority, rule_id, rule_reason = evaluate_priority_rules(status, clusters, drv_rows, score, cfg)
    score_rows += [
        ["Data", data_score, status],
        ["Primary Issue", primary_score, primary.issue_key if primary else "clean"],
        ["Issue Diversity", diversity_score, f"{len(clusters)} issue clusters"],
        ["Corner Spread", spread, f"{total_corners} fail corners"],
        ["GC Special", gc_score, "GC RED" if gc_red else "GC clean"],
        ["Clock/DRV", dscore, "clock/DRV risk" if dscore else "OK"],
        ["Delta", delta_score, ",".join(deltas) if deltas else "clean"],
        ["Priority Rule", priority, f"{rule_id}: {rule_reason}"],
    ]
    signoff = "CLEAN" if not clusters and not any(SEV_RANK.get(d.severity, 0) > 0 for d in drv_rows) else "BLOCKING" if any(c.severity == "RED" for c in clusters) else "NOT_CLEAN"
    primary_text = primary.issue_key + f"，WNS={primary.worst_wns:.3f}ns，NUM={primary.max_num}" if primary and primary.worst_wns is not None else "当前 policy 下 clean"
    return score, priority, signoff, score_rows, primary_text


def max_priority(a: str, b: str) -> str:
    return a if PRI_RANK.get(a,0) >= PRI_RANK.get(b,0) else b

# ----------------------------- CSV helpers -----------------------------



def build_dashboard_model(cfg: Dict[str, Any]) -> DashboardModel:
    from tile_eco_parse import now_snapshot_id

    tile_root = Path(cfg["input"]["tile_root"]).expanduser().resolve()
    tile_list = Path(cfg["input"]["tile_list"]).expanduser().resolve()
    snapshot_id = cfg["output"].get("snapshot_id")
    if not snapshot_id or snapshot_id == "auto":
        snapshot_id = now_snapshot_id()

    metas = read_tile_list(tile_list)
    reports = discover_reports(tile_root, metas, cfg)
    all_timing: List[TimingRow] = []
    all_drv: List[DrvRow] = []
    summaries: List[VersionSummary] = []
    for info in reports:
        timing, drv, summary = parse_report(info, cfg)
        all_timing.extend(timing)
        all_drv.extend(drv)
        summaries.append(summary)

    reported_tiles = {s.tile for s in summaries}
    for m in metas:
        if m.tile not in reported_tiles:
            summaries.append(VersionSummary(m.tile, m.group, m.group_leader, m.owner, "-", "", "", "MISSING", "tile dir/report not found", 0, 0, 0, None, None, 0, 0, 0, 0))

    selections, selection_rows = select_versions_with_audit(summaries, cfg)
    selection_by_tile = {s.tile: s for s in selection_rows}
    timing_by: Dict[Tuple[str, str], List[TimingRow]] = {}
    drv_by: Dict[Tuple[str, str], List[DrvRow]] = {}
    vers_by_tile: Dict[str, List[VersionSummary]] = {}
    for r in all_timing:
        timing_by.setdefault((r.tile, r.version), []).append(r)
    for d in all_drv:
        drv_by.setdefault((d.tile, d.version), []).append(d)
    for s in summaries:
        vers_by_tile.setdefault(s.tile, []).append(s)

    statuses: List[TileStatus] = []
    all_clusters: List[IssueCluster] = []
    score_by_tile: Dict[str, List[List[Any]]] = {}
    clusters_by_tile: Dict[str, List[IssueCluster]] = {}
    representative_by_tile: Dict[str, List[RepresentativeCorner]] = {}
    drv_type_by_tile: Dict[str, List[DrvTypeSummary]] = {}
    all_representatives: List[RepresentativeCorner] = []
    all_drv_type_summary: List[DrvTypeSummary] = []
    delta_rows: List[Dict[str, Any]] = []

    for tile, (sel, prev) in selections.items():
        if sel is None:
            continue
        curr_timing = timing_by.get((tile, sel.version), [])
        prev_timing = timing_by.get((tile, prev.version), []) if prev else []
        curr_drv = drv_by.get((tile, sel.version), [])
        prev_drv = drv_by.get((tile, prev.version), []) if prev else []
        clusters = aggregate_issues(tile, sel.version, curr_timing, prev_timing)
        all_clusters.extend(clusters)
        clusters_by_tile[tile] = clusters
        reps = [
            select_representative_corner(tile, sel.version, "setup", curr_timing, prev_timing, cfg),
            select_representative_corner(tile, sel.version, "hold", curr_timing, prev_timing, cfg),
        ]
        representative_by_tile[tile] = reps
        all_representatives.extend(reps)
        drv_type_rows = summarize_drv_types(tile, sel.version, curr_drv, prev_drv)
        drv_type_by_tile[tile] = drv_type_rows
        all_drv_type_summary.extend(drv_type_rows)
        risk, pri, signoff, score_rows, primary = risk_and_priority(sel.quality_status, clusters, curr_drv, cfg)
        score_by_tile[tile] = score_rows
        data = sel.quality_status if sel.quality_status in {"MISSING", "PARSE_FAIL", "SUSPECT"} else "VALID"
        delta = clusters[0].delta_status if clusters else "持平"
        rep_by_type = {r.check_type: r for r in reps}

        def pick_drv_summary(rows: List[DrvTypeSummary]) -> Optional[DrvTypeSummary]:
            if not rows:
                return None
            return sorted(rows, key=lambda d: (-SEV_RANK.get(d.severity, 0), -d.max_count, -(abs(d.delta_count) if d.delta_count is not None else -1), d.drv_type))[0]

        clock_drv_summary = pick_drv_summary([d for d in drv_type_rows if d.drv_group == "clock"])
        full_drv_summary = pick_drv_summary(drv_type_rows)
        selected_audit = selection_by_tile.get(tile)
        delta_rows.append({
            "tile": tile,
            "selected_version": sel.version,
            "previous_version": prev.version if prev else "-",
            "cluster_delta_status": delta,
            "issue_cluster_count": len(clusters),
            "representative_setup_corner": rep_by_type.get("setup").corner if rep_by_type.get("setup") else "-",
            "representative_setup_delta": rep_by_type.get("setup").delta_status if rep_by_type.get("setup") else "-",
            "representative_hold_corner": rep_by_type.get("hold").corner if rep_by_type.get("hold") else "-",
            "representative_hold_delta": rep_by_type.get("hold").delta_status if rep_by_type.get("hold") else "-",
            "drv_clock_type": clock_drv_summary.drv_type if clock_drv_summary else "-",
            "drv_clock_delta_count": clock_drv_summary.delta_count if clock_drv_summary else None,
            "drv_clock_delta_status": clock_drv_summary.delta_status if clock_drv_summary else "-",
            "drv_full_type": full_drv_summary.drv_type if full_drv_summary else "-",
            "drv_full_delta_count": full_drv_summary.delta_count if full_drv_summary else None,
            "drv_full_delta_status": full_drv_summary.delta_status if full_drv_summary else "-",
            "selection_policy": selected_audit.selection_policy if selected_audit else "-",
            "selection_status": selected_audit.selection_status if selected_audit else "-",
            "selection_warning": selected_audit.selection_warning if selected_audit else "-",
        })
        corner_dist = summarize_corner_distribution(clusters)
        drv_focus = summarize_drv(tile, sel.version, curr_drv)
        status = TileStatus(sel.group, sel.group_leader, tile, sel.owner, data, pri, risk, ("RED" if risk >= 80 else "ORANGE" if risk >= 55 else "YELLOW" if risk >= 30 else "GREEN"), signoff, delta, primary, len(clusters), corner_dist, drv_focus, sel.version, prev.version if prev else "-", sel.report_path, f"tile/{safe_name(tile)}.html")
        statuses.append(status)

    groups: Dict[str, List[TileStatus]] = {}
    for s in statuses:
        groups.setdefault(s.group, []).append(s)
    group_rows: List[Dict[str, Any]] = []
    for g, arr in sorted(groups.items()):
        worst = max(arr, key=lambda x: x.risk_score)
        group_rows.append({
            "group": g,
            "group_leader": arr[0].group_leader,
            "tile_count": len(arr),
            "p0": sum(1 for x in arr if x.priority == "P0"),
            "p1": sum(1 for x in arr if x.priority == "P1"),
            "blocking": sum(1 for x in arr if x.signoff == "BLOCKING"),
            "data_issue": sum(1 for x in arr if x.data != "VALID"),
            "gc_red": sum(1 for x in arr if "GC RED" in x.corner_distribution),
            "external": sum(1 for x in arr if "external" in x.primary_issue),
            "clock_drv": sum(1 for x in arr if x.drv_focus.startswith("CLK") and "OK" not in x.drv_focus),
            "worst_risk": worst.risk_score,
            "top_issue": worst.primary_issue,
        })

    return DashboardModel(
        snapshot_id=snapshot_id,
        reports=reports,
        summaries=summaries,
        all_timing=all_timing,
        all_drv=all_drv,
        statuses=statuses,
        group_rows=group_rows,
        selection_rows=selection_rows,
        delta_rows=delta_rows,
        all_clusters=all_clusters,
        all_representatives=all_representatives,
        all_drv_type_summary=all_drv_type_summary,
        score_by_tile=score_by_tile,
        clusters_by_tile=clusters_by_tile,
        representative_by_tile=representative_by_tile,
        drv_type_by_tile=drv_type_by_tile,
        timing_by=timing_by,
        drv_by=drv_by,
        vers_by_tile=vers_by_tile,
        selection_by_tile=selection_by_tile,
    )

