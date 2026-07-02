#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tile ECO Dashboard v4

Purpose
- Build a static ECO/signoff review website from per-tile pt.rpt summaries.
- Main HTML serves project owner + group leader.
- Each tile gets a full-width detail HTML for tile owner/debug.
- Every run creates an immutable snapshot and updates reports/latest.html.

Core model
Project -> Group -> Tile -> Issue Cluster -> Evidence

Issue cluster key:
  timing_scope + corner_class + check_type + path_group

Corner class:
  gc   : domestic/special process corner, e.g. name contains gc suffix/keyword
  scan : scan/test corner
  func : normal functional corner
  other: unclassified

This script is intentionally self-contained and uses only Python stdlib. YAML config
is supported when PyYAML is installed; JSON config also works.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import math
import os
import re
import shutil
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ----------------------------- defaults -----------------------------

DEFAULT_CONFIG: Dict[str, Any] = {
    "project": {
        "name": "Tile ECO Dashboard",
        "review_mode": "closure_tracking",
        "timezone": "local",
    },
    "rules": {
        "file": "",
    },
    "input": {
        "tile_root": "sample_input",
        "tile_list": "config/tile.list",
    },
    "discover": {
        "report_glob": ["**/pt.rpt"],
        "version_id": {
            "mode": "parent_under_tile",  # parent_under_tile | parent_of_report | regex
            "depth_from_tile": 1,
            "regex": "",
        },
        "version_time": {
            "patterns": [
                r"(20\d{6})[_-]?(\d{4})?",
                r"(20\d{2})[-_](\d{2})[-_](\d{2})[_-]?(\d{2})(\d{2})?",
            ],
            "prefer": ["version_id", "relative_path", "mtime"],
        },
    },
    "quality": {
        "min_timing_rows": 1,
        "min_drv_rows": 0,
        "min_corner_count": 1,
        "allow_missing_drv": True,
        "include_suspect_for_delta": False,
    },
    "selection": {
        "manual_override": {},
        "fallback": {
            "if_manual_invalid": "latest_valid",
            "if_no_valid": "unknown",
        },
    },
    "representative_corners": {
        "manual_override": {},
    },
    "classification": {
        "corner_class_priority": ["gc", "scan", "func", "other"],
        "corner_class": {
            "gc": {"include": ["*gc*", "*_gc_*", "*_gc_*", "*gc_setup*", "*gc_hold*"]},
            "scan": {"include": ["*scan*", "*mbist*", "*bist*"]},
            "func": {"include": ["*func*", "*functional*"]},
            "other": {"default": True},
        },
        "timing_scope": {
            "external_path_groups": ["in2reg", "reg2out", "in2out", "io2reg", "reg2io", "feedthrough", "input", "output"],
            "external_keywords": ["io", "port", "boundary", "in2", "out", "reg2out", "in2reg"],
            "internal_default": True,
        },
    },
    "policy": {
        "timing_thresholds": {
            "internal": {
                "green_wns_ps": 50,
                "yellow_wns_ps": 100,
                "green_tns_ns": 10,
                "yellow_tns_ns": 100,
                "green_num": 10,
                "yellow_num": 1000,
            },
            "external": {
                "green_wns_ps": 100,
                "yellow_wns_ps": 300,
                "green_tns_ns": 20,
                "yellow_tns_ns": 200,
                "green_num": 50,
                "yellow_num": 1000,
            },
        },
        "drv": {
            "clock_types": ["clk_tran", "clk_deltaDelay", "clk_double_switch", "clock_noise_height", "min_period", "min_pulse_width"],
            "annotation_types": ["Not_Annotated", "non_clk"],
            "red_count": 100,
            "orange_count": 20,
            "yellow_count": 1,
            "not_annotated_p0": True,
        },
        "acceptance": {
            "timing": {
                "allow_negative_wns": False,
                "allow_num_gt_zero": False,
            },
            "drv": {
                "allowed_nonzero_types": ["non_clk"],
                "max_allowed": {"non_clk": 10},
            },
        },
        "risk_score": {
            "bands": {"p0": 85, "p1": 65, "p2": 40, "p3": 15},
            "gc_red_min_priority": "P1",
            "gc_red_worse_priority": "P0",
            "external_red_min_priority": "P1",
            "clock_orange_min_priority": "P1",
        },
    },
    "output": {
        "report_root": "reports",
        "snapshot_id": "auto",
        "auto_refresh_seconds": 600,
        "keep_latest_copy": False,
        "write_history": True,
        "max_timing_rows_per_tile": 1000,
    },
}

DEFAULT_RULES_YAML = """policy:
  priority_rules:
    - id: data_missing_or_parse_fail
      priority: P0
      reason: Missing or unparsed data blocks any signoff judgement.
      when:
        data_status_in: [MISSING, PARSE_FAIL]
    - id: gc_red_worse
      priority: P0
      reason: GC/special-corner RED got worse and needs immediate owner action.
      when:
        gc_red_worse: true
    - id: gc_red
      priority: P1
      reason: GC/special-corner RED is a high-priority closure risk.
      when:
        gc_red: true
    - id: external_red
      priority: P1
      reason: External RED timing can require upstream/downstream coordination.
      when:
        external_red: true
    - id: clock_drv_red_or_orange
      priority: P1
      reason: Clock DRV RED/ORANGE is a signoff-facing physical risk.
      when:
        clock_drv_severity_in: [RED, ORANGE]
    - id: open_timing_or_drv_issue
      priority: P3
      reason: An open timing or DRV issue exists, but no higher explicit rule matched.
      when:
        any_blocking_timing: true
    - id: open_drv_issue
      priority: P3
      reason: An open DRV issue exists, but no higher explicit rule matched.
      when:
        any_drv_issue: true
  score_rules:
    data_missing_score: 100
    data_suspect: 15
    primary_issue:
      by_severity:
        RED: 28
        ORANGE: 18
        YELLOW: 8
        GREEN: 0
      gc_red_min: 24
      external_red_cap: 24
      internal_func_red_bonus: 6
      extreme_wns_ns: -0.10
      extreme_wns_bonus: 4
      max_points: 38
    issue_diversity:
      - min_clusters: 6
        points: 14
      - min_clusters: 4
        points: 10
      - min_clusters: 2
        points: 4
      - min_clusters: 1
        points: 2
    corner_spread:
      - min_corners: 51
        points: 18
      - min_corners: 21
        points: 14
      - min_corners: 6
        points: 8
      - min_corners: 1
        points: 3
    gc_special:
      red_worse: 14
      red: 10
    drv:
      clock:
        RED: 14
        ORANGE: 9
        YELLOW: 5
      other:
        RED: 8
        ORANGE: 8
        YELLOW: 3
    delta:
      primary_worse: 12
      any_worse: 7
      any_better: -8
"""

SEV_RANK = {"GREEN": 0, "YELLOW": 1, "ORANGE": 2, "RED": 3, "GRAY": -1}
PRI_RANK = {"OK": 0, "P3": 1, "P2": 2, "P1": 3, "P0": 4, "UNKNOWN": 0}

KNOWN_PATH_GROUPS = [
    "reg2reg", "reg2rams", "rams2reg", "ram2reg", "reg2cgate", "clock_gating_default",
    "in2reg", "reg2out", "in2out", "io2reg", "reg2io", "feedthrough", "macro2reg", "reg2macro",
]

DRV_KEYWORDS = [
    "clk_tran", "clk_deltaDelay", "clk_double_switch", "clock_noise_height", "min_period", "min_pulse_width",
    "max_cap", "max_fanout", "max_transition", "max_tran", "min_cap", "Not_Annotated", "non_clk",
    "noise", "em", "antenna", "drc", "overflow",
]

# ----------------------------- dataclasses -----------------------------

@dataclass
class TileMeta:
    group: str
    group_leader: str
    tile: str
    owner: str

@dataclass
class ReportInfo:
    tile: str
    group: str
    group_leader: str
    owner: str
    version_id: str
    version_sort_key: str
    version_time: str
    report_path: str
    rel_report_path: str
    mtime: float

@dataclass
class TimingRow:
    tile: str
    version: str
    corner: str
    corner_class: str
    timing_scope: str
    check_type: str
    path_group: str
    wns: float
    tns: float
    num: int
    severity: str
    source_line: int
    raw: str
    acceptance: str = "PASS"
    trigger_rule: str = "-"

@dataclass
class DrvRow:
    tile: str
    version: str
    corner: str
    corner_class: str
    drv_group: str
    drv_type: str
    count: int
    severity: str
    source_line: int
    raw: str
    acceptance: str = "PASS"
    trigger_rule: str = "-"

@dataclass
class VersionSummary:
    tile: str
    group: str
    group_leader: str
    owner: str
    version: str
    version_sort_key: str
    report_path: str
    quality_status: str
    quality_reason: str
    corner_count: int
    timing_rows: int
    drv_rows: int
    worst_wns: Optional[float]
    worst_tns: Optional[float]
    max_num: int
    fail_corner_count: int
    red_row_count: int
    orange_row_count: int

@dataclass
class IssueCluster:
    tile: str
    version: str
    issue_key: str
    timing_scope: str
    corner_class: str
    check_type: str
    path_group: str
    severity: str
    corners: int
    worst_wns: Optional[float]
    worst_tns: Optional[float]
    max_num: int
    delta_status: str
    delta_detail: str
    rep_corner: str

@dataclass
class TileStatus:
    group: str
    group_leader: str
    tile: str
    owner: str
    data: str
    priority: str
    risk_score: int
    risk_level: str
    signoff: str
    delta: str
    primary_issue: str
    issue_count: int
    corner_distribution: str
    drv_focus: str
    selected_version: str
    previous_version: str
    report_path: str
    detail_href: str

@dataclass
class CurrentSelection:
    tile: str
    selected_version: str
    selected_version_sort_key: str
    selection_policy: str
    selection_status: str
    selection_reason: str
    selection_warning: str
    version_count: int
    valid_version_count: int
    previous_valid_version: str
    report_path: str

@dataclass
class RepresentativeCorner:
    tile: str
    version: str
    check_type: str
    corner: str
    path_group: str
    severity: str
    wns: Optional[float]
    tns: Optional[float]
    num: Optional[int]
    delta_wns: Optional[float]
    delta_num: Optional[int]
    delta_status: str
    select_reason: str

@dataclass
class DrvTypeSummary:
    tile: str
    version: str
    drv_group: str
    drv_type: str
    max_count: int
    nonzero_corner_count: int
    worst_corner: str
    severity: str
    delta_status: str
    delta_count: Optional[int]
    note: str

# ----------------------------- small utils -----------------------------

def deep_merge(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(a)
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load_structured_file(path: Path) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    try:
        import yaml  # type: ignore
        return yaml.safe_load(text) or {}
    except Exception as e:
        raise RuntimeError("YAML config requires PyYAML, or use JSON config. Error: %s" % e)


def load_config(path: str) -> Dict[str, Any]:
    cfg = DEFAULT_CONFIG
    if not path:
        return cfg
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"config not found: {p}")
    user_cfg = _load_structured_file(p)
    cfg = deep_merge(DEFAULT_CONFIG, user_cfg)
    rules_file = cfg.get("rules", {}).get("file")
    if rules_file:
        rules_path = Path(rules_file).expanduser()
        if not rules_path.is_absolute():
            rules_path = p.parent / rules_path
        if not rules_path.exists():
            raise FileNotFoundError(f"rules file not found: {rules_path}")
        cfg = deep_merge(cfg, _load_structured_file(rules_path))
        cfg["_rules_file_path"] = str(rules_path.resolve())
    return cfg


def ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def now_snapshot_id() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def html_escape(x: Any) -> str:
    return html.escape("" if x is None else str(x))


def relpath(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base)).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def numeric_token(tok: str) -> Optional[float]:
    tok = tok.strip().strip(",;|[]()")
    if re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", tok):
        try:
            return float(tok)
        except ValueError:
            return None
    return None


def split_row(line: str) -> List[str]:
    if "|" in line:
        parts = [x.strip() for x in line.strip().strip("|").split("|")]
    elif "," in line and line.count(",") >= 3:
        parts = [x.strip() for x in line.split(",")]
    else:
        parts = re.split(r"\s+", line.strip())
    return [p for p in parts if p != ""]


def glob_match(text: str, pattern: str) -> bool:
    regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
    return re.search(regex, text, flags=re.I) is not None


def rank_to_sev(rank: int) -> str:
    if rank >= 3:
        return "RED"
    if rank == 2:
        return "ORANGE"
    if rank == 1:
        return "YELLOW"
    return "GREEN"


def badge(v: Any) -> str:
    v = str(v)
    c = badge_class(v)
    return f'<span class="badge {c}">{html_escape(v)}</span>'


def badge_class(v: str) -> str:
    if v in {"P0", "RED", "BLOCKING", "恶化", "MISSING", "PARSE_FAIL"}:
        return "red"
    if v in {"P1", "ORANGE", "混合", "SUSPECT", "NOT_CLEAN"}:
        return "orange"
    if v in {"P2", "YELLOW"}:
        return "yellow"
    if v in {"P3", "GRAY", "UNKNOWN", "无对比", "不可比较", "持平"}:
        return "gray"
    if v in {"OK", "VALID", "GREEN", "改善", "CLEAN"}:
        return "green"
    return "blue"


def risk_color(score: int) -> str:
    if score >= 80:
        return "#dc2626"
    if score >= 55:
        return "#ea580c"
    if score >= 30:
        return "#ca8a04"
    return "#16a34a"


def risk_html(score: int) -> str:
    return f'<div class="risk"><b>{score}</b><span class="bar"><i style="width:{score}%;background:{risk_color(score)}"></i></span></div>'


def fmt_delta_float(v: Optional[float]) -> str:
    if v is None:
        return "-"
    return f"{v:+.3f}"


def fmt_delta_int(v: Optional[int]) -> str:
    if v is None:
        return "-"
    return f"{v:+d}"


def timing_rule_hit(r: TimingRow, cfg: Dict[str, Any]) -> str:
    if r.severity == "GREEN":
        return "Clean"
    th = cfg["policy"]["timing_thresholds"].get(r.timing_scope) or cfg["policy"]["timing_thresholds"].get("internal", {})
    wps = max(0.0, -r.wns * 1000.0)
    tns_v = max(0.0, -r.tns)
    hits = []
    if wps > 0:
        hits.append(f"WNS {wps:.1f}ps")
    if tns_v > 0:
        hits.append(f"TNS {tns_v:.3f}ns")
    if r.num > 0:
        hits.append(f"NUM {r.num}")
    yellow = f"yellow>{th.get('green_wns_ps')}ps/{th.get('green_tns_ns')}ns/{th.get('green_num')}"
    orange = f"orange>{th.get('yellow_wns_ps')}ps/{th.get('yellow_tns_ns')}ns/{th.get('yellow_num')}"
    return f"{r.severity}: {', '.join(hits)} ({yellow}; {orange})"


def timing_acceptance(r: TimingRow, cfg: Dict[str, Any]) -> Tuple[str, str]:
    acc = cfg.get("policy", {}).get("acceptance", {}).get("timing", {})
    reasons = []
    if not acc.get("allow_negative_wns", True) and r.wns < 0:
        reasons.append("negative WNS not allowed")
    if not acc.get("allow_num_gt_zero", True) and r.num > 0:
        reasons.append("NUM>0 not allowed")
    return ("FAIL", "; ".join(reasons)) if reasons else ("PASS", "-")


def drv_acceptance(d: DrvRow, cfg: Dict[str, Any]) -> Tuple[str, str]:
    if d.count <= 0:
        return "PASS", "-"
    acc = cfg.get("policy", {}).get("acceptance", {}).get("drv", {})
    allowed = set(acc.get("allowed_nonzero_types", []))
    limits = acc.get("max_allowed", {})
    if d.drv_type in allowed and d.count <= int(limits.get(d.drv_type, d.count)):
        return "PASS", f"{d.drv_type}<={limits.get(d.drv_type, d.count)} allowed"
    return "FAIL", f"{d.drv_type} nonzero not allowed"


def drv_rule_hit(d: DrvRow) -> str:
    if d.count <= 0:
        return "Clean"
    return f"{d.severity}: {d.drv_type} count={d.count}"


def local_file_href(path: str) -> str:
    if not path:
        return ""
    try:
        return Path(path).expanduser().resolve().as_uri()
    except Exception:
        return path


def report_path_link(path: str, label: Optional[str] = None) -> str:
    if not path:
        return "-"
    text = label or path
    return f'<a class="link" href="{html_escape(local_file_href(path))}">{html_escape(text)}</a>'

# ----------------------------- tile list -----------------------------

def read_tile_list(path: Path) -> List[TileMeta]:
    if not path.exists():
        raise FileNotFoundError(f"tile list not found: {path}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    lines = [l for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
    first = [x.strip().lower() for x in lines[0].split(",")]
    has_header = any(x in first for x in ["tile", "owner", "group", "group_leader"])
    metas: List[TileMeta] = []
    if has_header:
        reader = csv.DictReader(lines)
        for row in reader:
            tile = (row.get("tile") or row.get("tile_name") or "").strip()
            if not tile:
                continue
            owner = (row.get("owner") or row.get("tile_owner") or "-").strip() or "-"
            group = (row.get("group") or "unknown").strip() or "unknown"
            gl = (row.get("group_leader") or row.get("leader") or "-").strip() or "-"
            metas.append(TileMeta(group, gl, tile, owner))
    else:
        for line in lines:
            parts = [x.strip() for x in line.split(",")]
            if len(parts) == 1:
                metas.append(TileMeta("unknown", "-", parts[0], "-"))
            elif len(parts) == 2:
                metas.append(TileMeta("unknown", "-", parts[0], parts[1] or "-"))
            elif len(parts) == 3:
                # old format: tile,owner,group
                metas.append(TileMeta(parts[2] or "unknown", "-", parts[0], parts[1] or "-"))
            else:
                # preferred no-header fallback: group,group_leader,tile,owner
                metas.append(TileMeta(parts[0] or "unknown", parts[1] or "-", parts[2], parts[3] or "-"))
    return metas

# ----------------------------- discovery -----------------------------

def parse_time_from_text(text: str, patterns: List[str]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text)
        if not m:
            continue
        gs = m.groups()
        if len(gs) >= 2 and gs[0] and len(gs[0]) == 8:
            date = gs[0]
            tm = gs[1] if gs[1] else "0000"
            return f"{date}_{tm[:4]}"
        if len(gs) >= 5:
            y, mo, d, h, mi = gs[0], gs[1], gs[2], gs[3], gs[4] or "00"
            return f"{y}{mo}{d}_{h}{mi}"
    return None


def extract_version_id(tile_dir: Path, rpt: Path, cfg: Dict[str, Any]) -> Tuple[str, str]:
    rel = rpt.relative_to(tile_dir)
    parts = rel.parts
    vcfg = cfg["discover"].get("version_id", {})
    mode = vcfg.get("mode", "parent_under_tile")
    if mode == "parent_of_report":
        vid = parts[-2] if len(parts) >= 2 else "root"
        return vid, "parent_of_report"
    if mode == "regex":
        pat = vcfg.get("regex", "")
        if pat:
            m = re.search(pat, str(rel))
            if m:
                return (m.group(1) if m.groups() else m.group(0)), "regex"
    depth = int(vcfg.get("depth_from_tile", 1) or 1)
    idx = max(depth - 1, 0)
    if len(parts) > idx:
        return parts[idx], f"parent_under_tile[{depth}]"
    return "root", "fallback"


def discover_reports(tile_root: Path, metas: List[TileMeta], cfg: Dict[str, Any]) -> List[ReportInfo]:
    globs = cfg["discover"].get("report_glob", ["**/pt.rpt"])
    patterns = cfg["discover"].get("version_time", {}).get("patterns", [])
    infos: List[ReportInfo] = []
    for meta in metas:
        tile_dir = tile_root / meta.tile
        if not tile_dir.exists():
            continue
        seen: set[Path] = set()
        for gp in globs:
            for rpt in tile_dir.glob(gp):
                if not rpt.is_file() or rpt in seen:
                    continue
                seen.add(rpt)
                version_id, _src = extract_version_id(tile_dir, rpt, cfg)
                rel = relpath(rpt, tile_dir)
                time = parse_time_from_text(version_id, patterns) or parse_time_from_text(rel, patterns)
                mtime = rpt.stat().st_mtime
                if time is None:
                    time = dt.datetime.fromtimestamp(mtime).strftime("%Y%m%d_%H%M%S")
                sort_key = f"{time}__{version_id}__{mtime:.0f}"
                infos.append(ReportInfo(meta.tile, meta.group, meta.group_leader, meta.owner, version_id, sort_key, time, str(rpt), rel, mtime))
    return sorted(infos, key=lambda x: (x.group, x.tile, x.version_sort_key))

# ----------------------------- parsing/classification -----------------------------

def classify_corner(corner: str, cfg: Dict[str, Any]) -> str:
    c = corner.lower()
    ccfg = cfg["classification"].get("corner_class", {})
    priority = cfg["classification"].get("corner_class_priority", ["gc", "scan", "func", "other"])
    for cls_name in priority:
        spec = ccfg.get(cls_name, {})
        if spec.get("default"):
            continue
        for pat in spec.get("include", []):
            if glob_match(c, pat.lower()):
                return cls_name
    return "other"


def classify_scope(path_group: str, corner: str, raw: str, cfg: Dict[str, Any]) -> str:
    scfg = cfg["classification"].get("timing_scope", {})
    pg = (path_group or "").lower()
    hay = f"{path_group} {corner} {raw}".lower()
    for p in scfg.get("external_path_groups", []):
        if p.lower() == pg:
            return "external"
    for kw in scfg.get("external_keywords", []):
        if kw.lower() in hay and pg in scfg.get("external_path_groups", []) + [kw.lower()]:
            return "external"
    # Strong path group keyword fallback
    if any(k in pg for k in ["in2", "out", "io", "feedthrough", "port"]):
        return "external"
    return "internal" if scfg.get("internal_default", True) else "unknown"


def timing_severity(scope: str, wns: float, tns: float, num: int, cfg: Dict[str, Any]) -> str:
    th = cfg["policy"]["timing_thresholds"].get(scope) or cfg["policy"]["timing_thresholds"].get("internal")
    wps = max(0.0, -wns * 1000.0)  # ns -> ps
    tns_v = max(0.0, -tns)         # ns
    rank = 0
    if wps > th["yellow_wns_ps"] or tns_v > th["yellow_tns_ns"] or num > th["yellow_num"]:
        rank = max(rank, 3)
    elif wps > th["green_wns_ps"] or tns_v > th["green_tns_ns"] or num > th["green_num"]:
        rank = max(rank, 2)
    elif wps > 0 or tns_v > 0 or num > 0:
        rank = max(rank, 1)
    return rank_to_sev(rank)


def detect_check_type(line: str, tokens: List[str]) -> str:
    low = line.lower()
    if "setup" in low:
        return "setup"
    if "hold" in low:
        return "hold"
    for tok in tokens:
        if tok.lower() in {"setup", "hold"}:
            return tok.lower()
    return "unknown"


def detect_corner(tokens: List[str], line: str) -> str:
    # Prefer tokens containing pt_/func/scan/gc plus setup/hold.
    for tok in tokens:
        tl = tok.strip().strip("|,").lower()
        if "pt_" in tl:
            return tok.strip().strip("|,")
    for tok in tokens:
        tl = tok.lower()
        if any(k in tl for k in ["func", "scan", "gc"]) and any(k in tl for k in ["setup", "hold"]):
            return tok.strip().strip("|,")
    # Fallback: first long non-numeric token before path_group.
    for tok in tokens:
        if numeric_token(tok) is None and len(tok) > 6 and tok.lower() not in {"setup", "hold"}:
            return tok.strip().strip("|,")
    return "unknown_corner"


def detect_path_group(tokens: List[str], line: str) -> str:
    low = line.lower()
    for pg in KNOWN_PATH_GROUPS:
        if re.search(rf"(^|[\s,|]){re.escape(pg)}($|[\s,|])", low):
            return pg
    for tok in tokens:
        tl = tok.lower().strip("|,")
        if any(k in tl for k in ["reg2", "in2", "out", "ram", "clock_gating", "feedthrough"]):
            if numeric_token(tok) is None and tl not in {"setup", "hold"}:
                return tl
    return "unknown"


def parse_timing_line(tile: str, version: str, line: str, lineno: int, cfg: Dict[str, Any]) -> Optional[TimingRow]:
    low = line.lower()
    if "wns" in low and "tns" in low and "num" in low:
        return None
    if not any(k in low for k in ["setup", "hold", "reg2", "in2", "out", "pt_", "func", "scan", "gc"]):
        return None
    tokens = split_row(line)
    nums: List[float] = []
    for tok in tokens:
        val = numeric_token(tok)
        if val is not None:
            nums.append(val)
    if len(nums) < 3:
        return None
    # WNS/TNS/NUM are usually the first 3 pure numeric columns in timing summary rows.
    wns, tns = float(nums[0]), float(nums[1])
    num = int(round(nums[2]))
    check = detect_check_type(line, tokens)
    if check == "unknown":
        return None
    corner = detect_corner(tokens, line)
    pg = detect_path_group(tokens, line)
    cclass = classify_corner(corner, cfg)
    scope = classify_scope(pg, corner, line, cfg)
    sev = timing_severity(scope, wns, tns, num, cfg)
    row = TimingRow(tile, version, corner, cclass, scope, check, pg, wns, tns, num, sev, lineno, line.strip())
    acc, why = timing_acceptance(row, cfg)
    row.acceptance = acc
    row.trigger_rule = timing_rule_hit(row, cfg) if acc == "PASS" else f"{timing_rule_hit(row, cfg)}; acceptance: {why}"
    return row


def drv_group_for_type(drv_type: str, cfg: Dict[str, Any]) -> str:
    d = drv_type.lower()
    pol = cfg["policy"].get("drv", {})
    if any(x.lower() == d for x in pol.get("clock_types", [])):
        return "clock"
    if any(x.lower() == d for x in pol.get("annotation_types", [])):
        return "annotation"
    if any(k in d for k in ["cap", "fanout", "tran", "transition"]):
        return "physical"
    return "other"


def drv_severity(drv_type: str, count: int, cfg: Dict[str, Any]) -> str:
    pol = cfg["policy"].get("drv", {})
    if drv_type.lower() == "not_annotated" and count > 0:
        return "RED"
    if count >= int(pol.get("red_count", 100)):
        return "RED"
    if count >= int(pol.get("orange_count", 20)):
        return "ORANGE"
    if count >= int(pol.get("yellow_count", 1)):
        return "YELLOW"
    return "GREEN"


def parse_drv_line(tile: str, version: str, line: str, lineno: int, cfg: Dict[str, Any]) -> Optional[DrvRow]:
    low = line.lower()
    drv_type = None
    for kw in DRV_KEYWORDS:
        if kw.lower() in low:
            drv_type = kw
            break
    if not drv_type:
        return None
    tokens = split_row(line)
    nums = [numeric_token(tok) for tok in tokens]
    nums = [x for x in nums if x is not None]
    count = int(round(nums[0])) if nums else 0
    corner = detect_corner(tokens, line)
    cclass = classify_corner(corner, cfg)
    group = drv_group_for_type(drv_type, cfg)
    sev = drv_severity(drv_type, count, cfg)
    row = DrvRow(tile, version, corner, cclass, group, drv_type, count, sev, lineno, line.strip())
    acc, why = drv_acceptance(row, cfg)
    row.acceptance = acc
    row.trigger_rule = drv_rule_hit(row) if acc == "PASS" else f"{drv_rule_hit(row)}; acceptance: {why}"
    return row


def parse_report(info: ReportInfo, cfg: Dict[str, Any]) -> Tuple[List[TimingRow], List[DrvRow], VersionSummary]:
    p = Path(info.report_path)
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception as e:
        vs = VersionSummary(info.tile, info.group, info.group_leader, info.owner, info.version_id, info.version_sort_key, info.report_path, "PARSE_FAIL", str(e), 0, 0, 0, None, None, 0, 0, 0, 0)
        return [], [], vs
    timing: List[TimingRow] = []
    drv: List[DrvRow] = []
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        tr = parse_timing_line(info.tile, info.version_id, stripped, i, cfg)
        if tr:
            timing.append(tr)
            continue
        dr = parse_drv_line(info.tile, info.version_id, stripped, i, cfg)
        if dr:
            drv.append(dr)
    corners = {r.corner for r in timing if r.corner != "unknown_corner"}
    qcfg = cfg.get("quality", {})
    reasons = []
    status = "VALID"
    if len(timing) == 0:
        status = "PARSE_FAIL"
        reasons.append("no timing rows parsed")
    elif len(timing) < int(qcfg.get("min_timing_rows", 1)):
        status = "SUSPECT"
        reasons.append(f"timing_rows<{qcfg.get('min_timing_rows')}")
    if len(corners) < int(qcfg.get("min_corner_count", 1)):
        status = "SUSPECT" if status == "VALID" else status
        reasons.append(f"corner_count<{qcfg.get('min_corner_count')}")
    if not qcfg.get("allow_missing_drv", True) and len(drv) < int(qcfg.get("min_drv_rows", 0)):
        status = "SUSPECT" if status == "VALID" else status
        reasons.append("drv rows missing")
    worst_wns = min([r.wns for r in timing], default=None)
    worst_tns = min([r.tns for r in timing], default=None)
    max_num = max([r.num for r in timing], default=0)
    fail_corners = {r.corner for r in timing if SEV_RANK.get(r.severity, 0) > 0}
    red_count = sum(1 for r in timing if r.severity == "RED")
    orange_count = sum(1 for r in timing if r.severity == "ORANGE")
    vs = VersionSummary(info.tile, info.group, info.group_leader, info.owner, info.version_id, info.version_sort_key, info.report_path, status, "; ".join(reasons) if reasons else "OK", len(corners), len(timing), len(drv), worst_wns, worst_tns, max_num, len(fail_corners), red_count, orange_count)
    return timing, drv, vs

# ----------------------------- analysis -----------------------------

def valid_for_selection(v: VersionSummary) -> bool:
    return v.quality_status == "VALID"

