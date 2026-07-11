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
import copy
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
    "policy_file": "",
    "project": {
        "name": "Tile ECO Dashboard",
        "review_mode": "closure_tracking",
        "timezone": "local",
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
        "board_path_groups": ["reg2reg", "reg2cgate", "reg2rams", "rams2reg", "rep_reg2reg"],
        "group_rules": {},
    },
    "classification": {
        "corner_class_priority": ["gc", "scan", "func", "other"],
        "corner_class": {
            "gc": {"include": ["*_gc", "*_gc_*", "*_gc_setup", "*_gc_hold"]},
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
        "skip_corners": {
            "enabled": False,
            "patterns": [],
            "corner_classes": [],
        },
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
            "data_unknown_score": 100,
            "data_unknown_row_points": 25,
            "data_suspect_score": 15,
            "primary_issue": {
                "enabled": True,
                "severity_points": {"RED": 28, "ORANGE": 18, "YELLOW": 8, "GREEN": 0},
                "gc_red_floor": 24,
                "external_red_cap": 24,
                "internal_func_red_bonus": 6,
                "extreme_wns_threshold_ns": -0.10,
                "extreme_wns_bonus": 4,
                "max_points": 38,
            },
            "issue_diversity": {
                "enabled": True,
                "thresholds": [
                    {"min": 6, "points": 14},
                    {"min": 4, "points": 10},
                    {"min": 2, "points": 4},
                    {"min": 1, "points": 2},
                ],
            },
            "corner_spread": {
                "enabled": True,
                "thresholds": [
                    {"min": 51, "points": 18},
                    {"min": 21, "points": 14},
                    {"min": 6, "points": 8},
                    {"min": 1, "points": 3},
                ],
            },
            "gc_special": {"enabled": True, "red_points": 10, "worsening_red_points": 14},
            "drv_score": {
                "enabled": True,
                "clock": {"RED": 14, "ORANGE": 9, "YELLOW": 5},
                "other": {"RED": 8, "ORANGE": 8, "YELLOW": 3},
            },
            "delta_score": {"enabled": True, "primary_worse": 12, "any_worse": 7, "any_better": -8},
            "gc_red_min_priority": "P1",
            "gc_red_worse_priority": "P0",
            "external_red_min_priority": "P1",
            "clock_orange_min_priority": "P1",
        },
    },
    "output": {
        "report_root": "reports",
        "snapshot_id": "auto",
        "retention_mode": "daily_latest",
        "archive": False,
        "auto_refresh_seconds": 600,
        "keep_latest_copy": False,
        "write_history": True,
        "max_timing_rows_per_tile": 1000,
    },
}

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
    policy_status: str = "ACTIVE"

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
    policy_status: str = "ACTIVE"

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
    report_time: str = ""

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


def read_config_file(p: Path) -> Dict[str, Any]:
    if not p.exists():
        raise FileNotFoundError(f"config not found: {p}")
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        return json.loads(text)
    else:
        try:
            import yaml  # type: ignore
            return yaml.safe_load(text) or {}
        except Exception as e:
            raise RuntimeError("YAML config requires PyYAML, or use JSON config. Error: %s" % e)


def load_config(path: str) -> Dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not path:
        return cfg
    p = Path(path)
    user_cfg = read_config_file(p)
    cfg = deep_merge(cfg, user_cfg)
    policy_file = user_cfg.get("policy_file") or cfg.get("policy_file")
    if policy_file:
        pp = Path(str(policy_file))
        if not pp.is_absolute():
            pp = p.parent / pp
            if not pp.exists() and Path(str(policy_file)).exists():
                pp = Path(str(policy_file))
        policy_cfg = read_config_file(pp)
        if "policy" not in policy_cfg:
            policy_cfg = {"policy": policy_cfg}
        cfg = deep_merge(cfg, policy_cfg)
    return cfg


def ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def now_snapshot_id() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M")


def html_escape(x: Any) -> str:
    return html.escape("" if x is None else str(x))


ISSUE_NUMBER_RE = re.compile(r"(?<=[=:/ ])[-+]?\d+(?:\.\d+)?(?=ns|[,，\s<]|$)")
METRIC_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def issue_html(x: Any) -> str:
    escaped = html_escape(x)
    return ISSUE_NUMBER_RE.sub(lambda m: f'<span class="issue-number">{m.group(0)}</span>', escaped)


def metric_text_html(x: Any, severity: Any = "MISSING") -> str:
    escaped = html_escape("-" if x is None or x == "" else str(x))
    sev = str(severity or "MISSING").upper()
    css = {
        "RED": "metric-red",
        "ORANGE": "metric-orange",
        "YELLOW": "metric-yellow",
        "GREEN": "metric-green",
    }.get(sev, "metric-missing")
    return METRIC_NUMBER_RE.sub(lambda m: f'<span class="metric-number {css}">{m.group(0)}</span>', escaped)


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


def header_key(cell: str) -> str:
    return re.sub(r"\s+", "_", cell.strip().lower())


def is_separator_line(line: str) -> bool:
    s = line.strip()
    return bool(s) and set(s) <= {"-", "|", "+", " "}


def extend_header_names(names: List[str], cells: List[str], ignore: set[str]) -> None:
    for cell in cells:
        name = cell.strip().strip("|")
        low = header_key(name)
        if not name or low in ignore or numeric_token(name) is not None:
            continue
        if name not in names:
            names.append(name)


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
    if v in {"OK", "VALID", "GREEN", "改善", "CLEAN", "ACTIVE"}:
        return "green"
    if v == "IGNORED_BY_POLICY":
        return "gray"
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
    return f"{v:+.4f}"


def fmt_float4(v: Optional[float]) -> str:
    if v is None:
        return ""
    return f"{v:.4f}"


def report_time_from_mtime(mtime: float) -> str:
    return dt.datetime.fromtimestamp(mtime).strftime("%Y%m%d_%H%M%S")


def compact_report_time(value: str) -> str:
    text = str(value or "").strip()
    m = re.search(r"(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})", text)
    if not m:
        return text or "-"
    month = int(m.group(2))
    day = int(m.group(3))
    return f"{month}/{day} {m.group(4)}:{m.group(5)}"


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
        hits.append(f"WNS {wps:.4f}ps")
    if tns_v > 0:
        hits.append(f"TNS {tns_v:.4f}ns")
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


def corner_is_skipped(corner: str, cfg: Dict[str, Any]) -> bool:
    spec = cfg.get("policy", {}).get("skip_corners", {})
    if not spec.get("enabled", False):
        return False
    patterns = spec.get("patterns") or []
    if isinstance(patterns, str):
        patterns = [patterns]
    return any(glob_match(corner, str(pattern)) for pattern in patterns if str(pattern).strip())


def corner_policy_status(corner: str, corner_class: str, cfg: Dict[str, Any]) -> str:
    spec = cfg.get("policy", {}).get("skip_corners", {})
    ignored_classes = [str(x).lower() for x in (spec.get("corner_classes") or [])]
    ignored = corner_is_skipped(corner, cfg) or (bool(spec.get("enabled", False)) and corner_class.lower() in ignored_classes)
    return "IGNORED_BY_POLICY" if ignored else "ACTIVE"


def decision_timing_rows(rows: List[TimingRow]) -> List[TimingRow]:
    return [r for r in rows if r.policy_status == "ACTIVE"]


def decision_drv_rows(rows: List[DrvRow]) -> List[DrvRow]:
    return [r for r in rows if r.policy_status == "ACTIVE"]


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
    row.policy_status = corner_policy_status(corner, cclass, cfg)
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
    row.policy_status = corner_policy_status(corner, cclass, cfg)
    return row


def build_timing_row(tile: str, version: str, corner: str, path_group: str, wns: float, tns: float, num: int, lineno: int, raw: str, cfg: Dict[str, Any]) -> Optional[TimingRow]:
    check = detect_check_type(corner, [corner])
    if check == "unknown":
        return None
    cclass = classify_corner(corner, cfg)
    scope = classify_scope(path_group, corner, raw, cfg)
    sev = timing_severity(scope, wns, tns, num, cfg)
    row = TimingRow(tile, version, corner, cclass, scope, check, path_group, wns, tns, num, sev, lineno, raw)
    acc, why = timing_acceptance(row, cfg)
    row.acceptance = acc
    row.trigger_rule = timing_rule_hit(row, cfg) if acc == "PASS" else f"{timing_rule_hit(row, cfg)}; acceptance: {why}"
    row.policy_status = corner_policy_status(corner, cclass, cfg)
    return row


def parse_timing_table_row(tile: str, version: str, line: str, lineno: int, path_groups: List[str], cfg: Dict[str, Any]) -> List[TimingRow]:
    cells = split_row(line)
    if len(cells) < 2 or numeric_token(cells[0]) is None:
        return []
    corner = cells[1].strip()
    rows: List[TimingRow] = []
    for idx, path_group in enumerate(path_groups):
        base = 2 + idx * 3
        if base + 2 >= len(cells):
            break
        wns = numeric_token(cells[base])
        tns = numeric_token(cells[base + 1])
        num_v = numeric_token(cells[base + 2])
        if wns is None or tns is None or num_v is None:
            continue
        raw = f"{line.strip()} [path_group={path_group}]"
        row = build_timing_row(tile, version, corner, path_group, float(wns), float(tns), int(round(num_v)), lineno, raw, cfg)
        if row:
            rows.append(row)
    return rows


def parse_drv_table_row(tile: str, version: str, line: str, lineno: int, drv_types: List[str], cfg: Dict[str, Any]) -> List[DrvRow]:
    cells = split_row(line)
    if len(cells) < 2 or numeric_token(cells[0]) is None:
        return []
    corner = cells[1].strip()
    cclass = classify_corner(corner, cfg)
    rows: List[DrvRow] = []
    for idx, drv_type in enumerate(drv_types):
        cell_idx = 2 + idx
        if cell_idx >= len(cells):
            break
        count_v = numeric_token(cells[cell_idx])
        if count_v is None:
            continue
        count = int(round(count_v))
        if count <= 0:
            continue
        group = drv_group_for_type(drv_type, cfg)
        sev = drv_severity(drv_type, count, cfg)
        row = DrvRow(tile, version, corner, cclass, group, drv_type, count, sev, lineno, f"{line.strip()} [drv_type={drv_type}]")
        acc, why = drv_acceptance(row, cfg)
        row.acceptance = acc
        row.trigger_rule = drv_rule_hit(row) if acc == "PASS" else f"{drv_rule_hit(row)}; acceptance: {why}"
        row.policy_status = corner_policy_status(corner, cclass, cfg)
        rows.append(row)
    return rows


def parse_report(info: ReportInfo, cfg: Dict[str, Any]) -> Tuple[List[TimingRow], List[DrvRow], VersionSummary]:
    p = Path(info.report_path)
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception as e:
        vs = VersionSummary(info.tile, info.group, info.group_leader, info.owner, info.version_id, info.version_sort_key, info.report_path, "PARSE_FAIL", str(e), 0, 0, 0, None, None, 0, 0, 0, 0, report_time=report_time_from_mtime(info.mtime))
        return [], [], vs
    timing: List[TimingRow] = []
    drv: List[DrvRow] = []
    section = ""
    timing_path_groups: List[str] = []
    drv_types: List[str] = []
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        low = stripped.lower()
        if "pt_timing_status" in low:
            section = "timing"
            timing_path_groups = []
            drv_types = []
            continue
        if "drv_detail_summary" in low:
            section = "drv"
            timing_path_groups = []
            drv_types = []
            continue
        if is_separator_line(stripped):
            continue
        if "|" in stripped:
            cells = split_row(stripped)
            lcells = [header_key(c) for c in cells]
            if section == "timing":
                if "target_name" in lcells:
                    target_idx = lcells.index("target_name")
                    after = lcells[target_idx + 1:]
                    if not any(x in {"wns", "tns", "num"} for x in after):
                        timing_path_groups = [c for c in cells[target_idx + 1:] if c]
                    continue
                if timing_path_groups and numeric_token(cells[0]) is None:
                    if not any(x in {"wns", "tns", "num"} for x in lcells):
                        extend_header_names(timing_path_groups, cells, {"index", "target_name", "wns", "tns", "num"})
                    continue
                if timing_path_groups:
                    parsed = parse_timing_table_row(info.tile, info.version_id, stripped, i, timing_path_groups, cfg)
                    if parsed:
                        timing.extend(parsed)
                    continue
                continue
            if section == "drv":
                if "target_name" in lcells:
                    target_idx = lcells.index("target_name")
                    drv_types = [c for c in cells[target_idx + 1:] if c]
                    continue
                if drv_types and numeric_token(cells[0]) is None:
                    extend_header_names(drv_types, cells, {"index", "target_name"})
                    continue
                if drv_types:
                    parsed_drv = parse_drv_table_row(info.tile, info.version_id, stripped, i, drv_types, cfg)
                    if parsed_drv:
                        drv.extend(parsed_drv)
                    continue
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
    vs = VersionSummary(info.tile, info.group, info.group_leader, info.owner, info.version_id, info.version_sort_key, info.report_path, status, "; ".join(reasons) if reasons else "OK", len(corners), len(timing), len(drv), worst_wns, worst_tns, max_num, len(fail_corners), red_count, orange_count, report_time=report_time_from_mtime(info.mtime))
    return timing, drv, vs

# ----------------------------- analysis -----------------------------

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
    return sorted(
        rows,
        key=lambda r: (SEV_RANK.get(r.severity, 0), -r.wns, -r.tns, r.num),
        reverse=True,
    )[0]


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
            detail = f"ΔWNS={d_wns:+.4f}, ΔNUM={d_num:+d}"
        else:
            delta, detail = "无对比", "无前一版本问题簇"
        clusters.append(IssueCluster(tile, version, key, rep.timing_scope, rep.corner_class, rep.check_type, rep.path_group, sev, corners, worst_wns, worst_tns, max_num, delta, detail, rep.corner))
    return sorted(
        clusters,
        key=lambda c: (
            SEV_RANK.get(c.severity, 0),
            -(c.worst_wns if c.worst_wns is not None else 999.0),
            -(c.worst_tns if c.worst_tns is not None else 999999.0),
            c.max_num,
            c.corners,
        ),
        reverse=True,
    )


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
    reason = "auto: severity > WNS > TNS > NUM"
    override = cfg.get("representative_corners", {}).get("manual_override", {}).get(tile, {}).get(check_type)
    if override:
        matched = [r for r in candidates if r.corner == override]
        if matched:
            candidates = matched
            reason = f"manual_override: {override}"
        else:
            reason = f"manual_override={override} not found; fallback auto"
    best = sorted(
        candidates,
        key=lambda r: (SEV_RANK.get(r.severity, 0), -r.wns, -r.tns, r.num),
        reverse=True,
    )[0]
    prev = next((p for p in prev_rows if p.corner == best.corner and p.path_group == best.path_group and p.check_type == best.check_type), None)
    delta_wns = None if prev is None else best.wns - prev.wns
    delta_num = None if prev is None else best.num - prev.num
    return RepresentativeCorner(tile, version, check_type, best.corner, best.path_group, best.severity, best.wns, best.tns, best.num, delta_wns, delta_num, delta_label(delta_wns, delta_num), reason)


def configured_corner_path_groups(cfg: Dict[str, Any]) -> List[str]:
    groups = cfg.get("representative_corners", {}).get("board_path_groups")
    return list(groups or ["reg2reg", "reg2cgate", "reg2rams", "rams2reg", "rep_reg2reg"])


def configured_drv_types(cfg: Dict[str, Any]) -> List[str]:
    types = cfg.get("representative_corners", {}).get("board_drv_types")
    return list(types or [
        "clk_tran", "data_tran", "clk_double_switch", "noise_all_vio",
        "max_cap", "max_fanout", "min_period", "min_pulse_width",
        "noise_height", "clock_noise_height", "non_clk", "Not_Annotated",
        "data_deltaDelay", "clk_deltaDelay",
    ])


def timing_triplet(r: Optional[TimingRow]) -> str:
    if r is None:
        return "-"
    return f"{fmt_float4(r.wns)} / {fmt_float4(r.tns)} / {r.num}"


def timing_cell_html(value: Any, severity: Any = "MISSING") -> str:
    text = "-" if value is None or value == "" else str(value)
    sev = str(severity or "MISSING").upper()
    css = "timing-missing" if sev == "MISSING" else ""
    class_attr = f' class="mono timing-cell {css}"' if css else ' class="mono timing-cell"'
    return f'<span{class_attr}>{metric_text_html(text, sev)}</span>'


def drv_cell_html(value: Any, severity: Any = "MISSING") -> str:
    text = "-" if value is None or value == "" else str(value)
    sev = str(severity or "MISSING").upper()
    css = "timing-missing" if sev == "MISSING" else ""
    class_attr = f' class="mono timing-cell {css}"' if css else ' class="mono timing-cell"'
    return f'<span{class_attr}>{metric_text_html(text, sev)}</span>'


def ordered_values(preferred: List[str], observed: List[str]) -> List[str]:
    result: List[str] = []
    for value in preferred + observed:
        if value and value not in result:
            result.append(value)
    return result


def detail_timing_matrix_rows(rows: List[TimingRow], path_groups: List[str]) -> List[str]:
    by_corner: Dict[str, Dict[str, TimingRow]] = {}
    corner_meta: Dict[str, Dict[str, str]] = {}
    for r in rows:
        by_corner.setdefault(r.corner, {})[r.path_group] = r
        meta = corner_meta.setdefault(r.corner, {
            "check": r.check_type,
            "class": r.corner_class,
            "scope": r.timing_scope,
            "policy": r.policy_status,
            "severity": r.severity,
        })
        if SEV_RANK.get(r.severity, 0) > SEV_RANK.get(meta["severity"], 0):
            meta["severity"] = r.severity
        if r.policy_status == "ACTIVE":
            meta["policy"] = "ACTIVE"
    ordered_corners = sorted(by_corner, key=lambda c: (-SEV_RANK.get(corner_meta[c]["severity"], 0), c))
    trs: List[str] = []
    for corner in ordered_corners:
        meta = corner_meta[corner]
        cells = []
        for pg in path_groups:
            r = by_corner[corner].get(pg)
            cells.append(f"<td>{timing_cell_html(timing_triplet(r), r.severity if r else 'MISSING')}</td>")
        trs.append(
            f"<tr data-check='{html_escape(meta['check'])}' data-class='{html_escape(meta['class'])}' "
            f"data-scope='{html_escape(meta['scope'])}' data-sev='{html_escape(meta['severity'])}' "
            f"data-policy='{html_escape(meta['policy'])}' data-corner='{html_escape(corner)}'>"
            f"<td class='mono'>{html_escape(corner)}</td>{''.join(cells)}</tr>"
        )
    return trs


def detail_drv_matrix_rows(rows: List[DrvRow], drv_types: List[str]) -> List[str]:
    by_corner: Dict[str, Dict[str, DrvRow]] = {}
    corner_meta: Dict[str, Dict[str, str]] = {}
    for r in rows:
        by_corner.setdefault(r.corner, {})[r.drv_type] = r
        meta = corner_meta.setdefault(r.corner, {
            "class": r.corner_class,
            "policy": r.policy_status,
            "severity": r.severity,
            "nonzero": "0",
        })
        if SEV_RANK.get(r.severity, 0) > SEV_RANK.get(meta["severity"], 0):
            meta["severity"] = r.severity
        if r.policy_status == "ACTIVE":
            meta["policy"] = "ACTIVE"
        if r.count > 0:
            meta["nonzero"] = "1"
    ordered_corners = sorted(by_corner, key=lambda c: (-SEV_RANK.get(corner_meta[c]["severity"], 0), c))
    trs: List[str] = []
    for corner in ordered_corners:
        meta = corner_meta[corner]
        cells = []
        for drv_type in drv_types:
            r = by_corner[corner].get(drv_type)
            cells.append(f"<td>{drv_cell_html(r.count, r.severity) if r else drv_cell_html('-', 'MISSING')}</td>")
        trs.append(
            f"<tr data-class='{html_escape(meta['class'])}' data-sev='{html_escape(meta['severity'])}' "
            f"data-policy='{html_escape(meta['policy'])}' data-nonzero='{html_escape(meta['nonzero'])}' "
            f"data-corner='{html_escape(corner)}'><td class='mono'>{html_escape(corner)}</td>{''.join(cells)}</tr>"
        )
    return trs


def configured_corner_row_severity(row: Dict[str, Any], path_groups: List[str]) -> str:
    severities = [str(row.get(f"{pg}_severity", "MISSING")).upper() for pg in path_groups]
    active = [s for s in severities if s != "MISSING"]
    if not active:
        return "MISSING"
    return max(active, key=lambda s: SEV_RANK.get(s, 0))


def parse_timing_triplet(text: Any) -> Tuple[float, float, int]:
    parts = [p.strip() for p in str(text or "-").split("/")]
    if len(parts) != 3:
        return (999.0, 999999.0, -1)
    try:
        return (float(parts[0]), float(parts[1]), int(float(parts[2])))
    except ValueError:
        return (999.0, 999999.0, -1)


BUILTIN_CORNER_SCOPES = [
    ("__all__", "全部 Corner 最差"),
    ("__func__", "func 最差"),
    ("__scanshift__", "scanshift 最差"),
    ("__scancapture__", "scancapture 最差"),
    ("__gc__", "GC 最差"),
]


def configured_corner_reg2reg_sort_key(row: Dict[str, Any]) -> Tuple[int, float, float, int, str, str]:
    severity = str(row.get("reg2reg_severity", "MISSING")).upper()
    wns, tns, num = parse_timing_triplet(row.get("reg2reg"))
    scope_rank = {name: idx for idx, (name, _label) in enumerate(BUILTIN_CORNER_SCOPES)}
    filter_rank = scope_rank.get(str(row.get("corner_filter")), len(scope_rank))
    return (filter_rank, -SEV_RANK.get(severity, -1), wns, tns, -num, str(row.get("group", "")), str(row.get("tile", "")))


def configured_corner_score(rows: List[TimingRow]) -> Tuple[int, float, float, int, int, str]:
    worst_rank = max((SEV_RANK.get(r.severity, -1) for r in rows), default=-1)
    fail_path_groups = len({r.path_group for r in rows if SEV_RANK.get(r.severity, 0) > 0})
    max_num = max((r.num for r in rows), default=-1)
    worst_wns = min((r.wns for r in rows), default=999.0)
    worst_tns = min((r.tns for r in rows), default=999999.0)
    corner = rows[0].corner if rows else ""
    return (worst_rank, -worst_wns, -worst_tns, max_num, fail_path_groups, corner)


def choose_worst_corner(rows: List[TimingRow]) -> Optional[str]:
    by_corner: Dict[str, List[TimingRow]] = {}
    for row in rows:
        by_corner.setdefault(row.corner, []).append(row)
    if not by_corner:
        return None
    return max(by_corner, key=lambda corner: configured_corner_score(by_corner[corner]))


def configured_scope_candidates(rows: List[TimingRow], check_type: str, scope: str) -> List[TimingRow]:
    candidates = [r for r in rows if r.check_type == check_type]
    if scope == "__all__":
        return candidates
    if scope == "__func__":
        return [r for r in candidates if r.corner_class == "func"]
    if scope == "__scanshift__":
        return [r for r in candidates if "scanshift" in r.corner.lower() or "scan_shift" in r.corner.lower()]
    if scope == "__scancapture__":
        return [r for r in candidates if "scancapture" in r.corner.lower() or "scan_capture" in r.corner.lower()]
    if scope == "__gc__":
        return [r for r in candidates if r.corner_class == "gc"]
    return []


def configured_rule_candidates(rows: List[TimingRow], check_type: str, includes: List[Any]) -> List[TimingRow]:
    patterns = [str(p).strip() for p in includes if str(p).strip()]
    if not patterns:
        return []
    return [
        r for r in rows
        if r.check_type == check_type and any(glob_match(r.corner, pat) for pat in patterns)
    ]


def configured_rule_include_patterns(rule: Dict[str, Any]) -> List[str]:
    includes = rule.get("include") or []
    if isinstance(includes, str):
        includes = [includes]
    patterns: List[str] = []
    for item in includes:
        for token in str(item).split():
            token = token.strip()
            if token:
                patterns.append(token)
    return patterns


def configured_corner_filter_options(cfg: Dict[str, Any]) -> List[str]:
    rules_by_group = cfg.get("representative_corners", {}).get("group_rules", {})
    out: List[str] = []
    seen: set[str] = set()
    for _group, group_rules in rules_by_group.items():
        for _check_type, rule in group_rules.items():
            for pattern in configured_rule_include_patterns(rule):
                if pattern not in seen:
                    seen.add(pattern)
                    out.append(pattern)
    return out


def configured_corner_select_options(cfg: Dict[str, Any]) -> List[Tuple[str, str]]:
    options = list(BUILTIN_CORNER_SCOPES)
    options.extend((pattern, pattern) for pattern in configured_corner_filter_options(cfg))
    return options


def configured_version_order(status: TileStatus, versions_by_tile: Optional[Dict[str, List[VersionSummary]]]) -> List[str]:
    if not versions_by_tile or status.tile not in versions_by_tile:
        return [status.selected_version]
    versions = sorted(versions_by_tile.get(status.tile, []), key=lambda v: v.version_sort_key, reverse=True)
    selected = next((v for v in versions if v.version == status.selected_version), None)
    if selected is None:
        return [status.selected_version] + [v.version for v in versions if v.version != status.selected_version and valid_for_selection(v)]
    older = [v.version for v in versions if v.version_sort_key < selected.version_sort_key and valid_for_selection(v)]
    return [status.selected_version] + older


def configured_report_time(tile: str, version: str, versions_by_tile: Optional[Dict[str, List[VersionSummary]]]) -> str:
    if not versions_by_tile:
        return "-"
    for item in versions_by_tile.get(tile, []):
        if item.version == version:
            return item.report_time or "-"
    return "-"


def configured_report_date(tile: str, version: str, versions_by_tile: Optional[Dict[str, List[VersionSummary]]]) -> str:
    return compact_report_time(configured_report_time(tile, version, versions_by_tile))


def build_configured_corner_item(status: TileStatus, check_type: str, corner_filter: str, corner_rule: str, corner: str, source_version: str, report_date: str, report_time_sort: str, corner_status: str, rows: List[TimingRow], path_groups: List[str]) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "group": status.group,
        "tile": status.tile,
        "owner": status.owner,
        "report_date": report_date,
        "report_time_sort": report_time_sort,
        "check": check_type,
        "corner_filter": corner_filter,
        "corner_rule": corner_rule,
        "corner": corner,
        "source_version": source_version,
        "corner_status": corner_status,
    }
    for path_group in path_groups:
        pg_rows = [r for r in rows if r.corner == corner and r.path_group == path_group]
        rep = choose_rep(pg_rows) if pg_rows else None
        item[path_group] = timing_triplet(rep)
        item[f"{path_group}_severity"] = rep.severity if rep else "MISSING"
    return item


def build_missing_configured_corner_item(status: TileStatus, check_type: str, corner_filter: str, corner_rule: str, path_groups: List[str]) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "group": status.group,
        "tile": status.tile,
        "owner": status.owner,
        "report_date": "-",
        "report_time_sort": "-",
        "check": check_type,
        "corner_filter": corner_filter,
        "corner_rule": corner_rule,
        "corner": "MISSING_RULE_CORNER",
        "source_version": "-",
        "corner_status": "MISSING",
    }
    for path_group in path_groups:
        item[path_group] = "-"
        item[f"{path_group}_severity"] = "MISSING"
    return item


def build_configured_corner_board_rows(statuses: List[TileStatus], timing_by: Dict[Tuple[str, str], List[TimingRow]], cfg: Dict[str, Any], versions_by_tile: Optional[Dict[str, List[VersionSummary]]] = None) -> List[Dict[str, Any]]:
    rules_by_group = cfg.get("representative_corners", {}).get("group_rules", {})
    path_groups = configured_corner_path_groups(cfg)
    out: List[Dict[str, Any]] = []
    for status in sorted(statuses, key=lambda s: (s.group, s.tile)):
        group_rules = rules_by_group.get(status.group, {})
        if not group_rules:
            continue
        version_order = configured_version_order(status, versions_by_tile)
        for check_type, rule in group_rules.items():
            label = str(rule.get("label") or f"{status.group} {check_type}")
            includes = configured_rule_include_patterns(rule)
            for scope, scope_label in BUILTIN_CORNER_SCOPES:
                scope_added = False
                for idx, version in enumerate(version_order):
                    raw_rows = timing_by.get((status.tile, version), [])
                    rows = raw_rows if scope == "__gc__" else decision_timing_rows(raw_rows)
                    candidates = configured_scope_candidates(rows, check_type, scope)
                    corner = choose_worst_corner(candidates)
                    if corner:
                        report_time = configured_report_time(status.tile, version, versions_by_tile)
                        out.append(build_configured_corner_item(
                            status, check_type, scope, scope_label, corner, version,
                            compact_report_time(report_time), report_time,
                            "CURRENT" if idx == 0 else "FALLBACK_PREVIOUS",
                            candidates, path_groups,
                        ))
                        scope_added = True
                        break
                if not scope_added:
                    out.append(build_missing_configured_corner_item(status, check_type, scope, scope_label, path_groups))

            for include_pattern in includes:
                configured_added = False
                for idx, version in enumerate(version_order):
                    rows = decision_timing_rows(timing_by.get((status.tile, version), []))
                    candidates = configured_rule_candidates(rows, check_type, [include_pattern])
                    corner = choose_worst_corner(candidates)
                    if corner:
                        report_time = configured_report_time(status.tile, version, versions_by_tile)
                        out.append(build_configured_corner_item(
                            status, check_type, include_pattern, label, corner, version,
                            compact_report_time(report_time), report_time,
                            "CURRENT" if idx == 0 else "FALLBACK_PREVIOUS",
                            candidates, path_groups,
                        ))
                        configured_added = True
                        break
                if not configured_added:
                    out.append(build_missing_configured_corner_item(status, check_type, include_pattern, label, path_groups))
    return sorted(out, key=configured_corner_reg2reg_sort_key)


def configured_drv_sort_key(row: Dict[str, Any], drv_types: List[str]) -> Tuple[int, int, str, str]:
    severities = [str(row.get(f"{dtype}_severity", "MISSING")).upper() for dtype in drv_types]
    worst_rank = max((SEV_RANK.get(sev, -1) for sev in severities), default=-1)
    max_count = max((int(row.get(dtype, 0)) for dtype in drv_types if str(row.get(dtype, "-")).isdigit()), default=0)
    return (-worst_rank, -max_count, str(row.get("group", "")), str(row.get("tile", "")))


def build_configured_drv_board_rows(configured_corner_rows: List[Dict[str, Any]], statuses: List[TileStatus], drv_by: Dict[Tuple[str, str], List[DrvRow]], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    drv_types = configured_drv_types(cfg)
    version_by_tile = {s.tile: s.selected_version for s in statuses}
    out: List[Dict[str, Any]] = []
    for corner_row in configured_corner_rows:
        tile = str(corner_row.get("tile", ""))
        corner = str(corner_row.get("corner", ""))
        source_version = str(corner_row.get("source_version") or version_by_tile.get(tile, ""))
        item: Dict[str, Any] = {
            "group": corner_row.get("group", ""),
            "tile": tile,
            "owner": corner_row.get("owner", ""),
            "report_date": corner_row.get("report_date", "-"),
            "report_time_sort": corner_row.get("report_time_sort", "-"),
            "check": corner_row.get("check", ""),
            "corner_filter": corner_row.get("corner_filter", ""),
            "corner_rule": corner_row.get("corner_rule", ""),
            "corner": corner,
            "source_version": source_version or "-",
            "corner_status": corner_row.get("corner_status", "CURRENT"),
        }
        if not corner or corner == "MISSING_RULE_CORNER":
            for dtype in drv_types:
                item[dtype] = "-"
                item[f"{dtype}_severity"] = "MISSING"
            out.append(item)
            continue
        raw_rows = drv_by.get((tile, source_version), [])
        rows = raw_rows if corner_row.get("corner_filter") == "__gc__" else decision_drv_rows(raw_rows)
        by_type = {r.drv_type: r for r in rows if r.corner == corner}
        for dtype in drv_types:
            drv_row = by_type.get(dtype)
            if drv_row:
                item[dtype] = drv_row.count
                item[f"{dtype}_severity"] = drv_row.severity
            else:
                item[dtype] = 0
                item[f"{dtype}_severity"] = "GREEN"
        out.append(item)
    return sorted(out, key=lambda row: configured_drv_sort_key(row, drv_types))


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


def threshold_points(value: int, thresholds: List[Dict[str, Any]]) -> int:
    for item in sorted(thresholds, key=lambda x: int(x.get("min", 0)), reverse=True):
        if value >= int(item.get("min", 0)):
            return int(item.get("points", 0))
    return 0


def risk_score_cfg(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return cfg.get("policy", {}).get("risk_score", {})


def risk_factor_enabled(cfg: Dict[str, Any], name: str) -> bool:
    item = risk_score_cfg(cfg).get(name, {})
    return not isinstance(item, dict) or bool(item.get("enabled", True))


def score_spread(corners: int, cfg: Dict[str, Any]) -> int:
    if not risk_factor_enabled(cfg, "corner_spread"):
        return 0
    rcfg = risk_score_cfg(cfg).get("corner_spread", {})
    return threshold_points(corners, rcfg.get("thresholds", []))


def score_diversity(n: int, cfg: Dict[str, Any]) -> int:
    if not risk_factor_enabled(cfg, "issue_diversity"):
        return 0
    rcfg = risk_score_cfg(cfg).get("issue_diversity", {})
    return threshold_points(n, rcfg.get("thresholds", []))


def primary_issue_score(c: Optional[IssueCluster], cfg: Dict[str, Any]) -> int:
    if c is None:
        return 0
    if not risk_factor_enabled(cfg, "primary_issue"):
        return 0
    pcfg = risk_score_cfg(cfg).get("primary_issue", {})
    base = int(pcfg.get("severity_points", {}).get(c.severity, 0))
    if c.corner_class == "gc" and c.severity == "RED":
        base = max(base, int(pcfg.get("gc_red_floor", 24)))
    if c.timing_scope == "external" and c.severity == "RED":
        base = min(base, int(pcfg.get("external_red_cap", 24)))
    if c.timing_scope == "internal" and c.corner_class == "func" and c.severity == "RED":
        base += int(pcfg.get("internal_func_red_bonus", 6))
    if c.worst_wns is not None and c.worst_wns < float(pcfg.get("extreme_wns_threshold_ns", -0.10)):
        base += int(pcfg.get("extreme_wns_bonus", 4))
    return min(base, int(pcfg.get("max_points", 38)))


def drv_score(drv_rows: List[DrvRow], cfg: Dict[str, Any]) -> int:
    if not drv_rows:
        return 0
    if not risk_factor_enabled(cfg, "drv_score"):
        return 0
    dcfg = risk_score_cfg(cfg).get("drv_score", {})
    worst_clock = [d for d in drv_rows if d.drv_group == "clock" and SEV_RANK.get(d.severity,0) > 0]
    if worst_clock:
        w = sorted(worst_clock, key=lambda d: (SEV_RANK.get(d.severity,0), d.count), reverse=True)[0]
        return int(dcfg.get("clock", {}).get(w.severity, 0))
    worst = [d for d in drv_rows if SEV_RANK.get(d.severity,0) > 0]
    if worst:
        w = sorted(worst, key=lambda d: (SEV_RANK.get(d.severity,0), d.count), reverse=True)[0]
        return int(dcfg.get("other", {}).get(w.severity, 0))
    return 0


def risk_and_priority(status: str, clusters: List[IssueCluster], drv_rows: List[DrvRow], cfg: Dict[str, Any]) -> Tuple[int, str, str, List[List[Any]], str]:
    score_rows: List[List[Any]] = []
    rcfg = risk_score_cfg(cfg)
    if status in {"MISSING", "PARSE_FAIL"}:
        score = int(rcfg.get("data_unknown_score", 100))
        score_rows.append(["Data", int(rcfg.get("data_unknown_row_points", 25)), status])
        return score, "P0", "UNKNOWN", score_rows, "数据未知，先补报告/解析"
    data_score = int(rcfg.get("data_suspect_score", 15)) if status == "SUSPECT" else 0
    primary = clusters[0] if clusters else None
    primary_score = primary_issue_score(primary, cfg)
    diversity_score = score_diversity(len(clusters), cfg)
    total_corners = sum(c.corners for c in clusters)
    spread = score_spread(total_corners, cfg)
    gc_red = [c for c in clusters if c.corner_class == "gc" and c.severity == "RED"]
    gcfg = rcfg.get("gc_special", {})
    gc_enabled = risk_factor_enabled(cfg, "gc_special")
    gc_score = int(gcfg.get("worsening_red_points", 14)) if gc_enabled and any(c.delta_status == "恶化" for c in gc_red) else int(gcfg.get("red_points", 10)) if gc_enabled and gc_red else 0
    dscore = drv_score(drv_rows, cfg)
    deltas = [c.delta_status for c in clusters[:3]]
    delcfg = rcfg.get("delta_score", {})
    if not risk_factor_enabled(cfg, "delta_score"):
        delta_score = 0
    elif "恶化" in deltas:
        delta_score = int(delcfg.get("primary_worse", 12)) if primary and primary.delta_status == "恶化" else int(delcfg.get("any_worse", 7))
    elif "改善" in deltas:
        delta_score = int(delcfg.get("any_better", -8))
    else:
        delta_score = 0
    score = max(0, min(100, data_score + primary_score + diversity_score + spread + gc_score + dscore + delta_score))
    score_rows += [
        ["Data", data_score, status],
        ["Primary Issue", primary_score, primary.issue_key if primary else "clean"],
        ["Issue Diversity", diversity_score, f"{len(clusters)} issue clusters"],
        ["Corner Spread", spread, f"{total_corners} fail corners"],
        ["GC Special", gc_score, "disabled" if not gc_enabled else "GC RED" if gc_red else "GC clean"],
        ["Clock/DRV", dscore, "clock/DRV risk" if dscore else "OK"],
        ["Delta", delta_score, ",".join(deltas) if deltas else "clean"],
    ]
    bands = rcfg.get("bands", {})
    if score >= int(bands.get("p0",85)):
        priority = "P0"
    elif score >= int(bands.get("p1",65)):
        priority = "P1"
    elif score >= int(bands.get("p2",40)):
        priority = "P2"
    elif score >= int(bands.get("p3",15)):
        priority = "P3"
    else:
        priority = "OK"
    # Priority overrides for special cases
    if gc_enabled and gc_red and any(c.delta_status == "恶化" for c in gc_red):
        priority = max_priority(priority, str(rcfg.get("gc_red_worse_priority", "P0")))
    elif gc_enabled and gc_red:
        priority = max_priority(priority, str(rcfg.get("gc_red_min_priority", "P1")))
    if primary and primary.timing_scope == "external" and primary.severity == "RED":
        priority = max_priority(priority, str(rcfg.get("external_red_min_priority", "P1")))
    if any(d.drv_group == "clock" and d.severity in {"RED", "ORANGE"} for d in drv_rows):
        priority = max_priority(priority, str(rcfg.get("clock_orange_min_priority", "P1")))
    signoff = "CLEAN" if not clusters and not any(SEV_RANK.get(d.severity,0)>0 for d in drv_rows) else "BLOCKING" if any(c.severity == "RED" for c in clusters) else "NOT_CLEAN"
    primary_text = primary.issue_key + f"，WNS={primary.worst_wns:.4f}ns，NUM={primary.max_num}" if primary and primary.worst_wns is not None else "当前 policy 下 clean"
    return score, priority, signoff, score_rows, primary_text


def max_priority(a: str, b: str) -> str:
    return a if PRI_RANK.get(a,0) >= PRI_RANK.get(b,0) else b

# ----------------------------- CSV helpers -----------------------------

def write_csv(path: Path, rows: List[Any], fields: Optional[List[str]] = None) -> None:
    ensure_dir(path.parent)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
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
        formatted = [{k: (fmt_float4(v) if isinstance(v, float) else v) for k, v in row.items()} for row in dicts]
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(formatted)

# ----------------------------- HTML -----------------------------

CSS = r"""
:root{--bg:#f4f6fb;--panel:#fff;--text:#172033;--muted:#64748b;--line:#e5e7eb;--red:#dc2626;--orange:#ea580c;--yellow:#ca8a04;--green:#16a34a;--blue:#2563eb;--gray:#6b7280;--shadow:0 12px 32px rgba(15,23,42,.08)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,"Microsoft YaHei",sans-serif}.shell{max-width:1780px;margin:0 auto;padding:22px}.top{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:14px}.eyebrow{font-size:12px;color:var(--muted);font-weight:900;letter-spacing:.14em;text-transform:uppercase}h1{font-size:30px;margin:4px 0 8px}.sub{font-size:13px;color:var(--muted);line-height:1.65}.nav{display:flex;gap:8px;flex-wrap:wrap}.nav a{text-decoration:none;color:#334155;background:white;border:1px solid var(--line);border-radius:999px;padding:8px 12px;font-size:13px;font-weight:850}.callout{background:#eff6ff;border:1px solid #bfdbfe;color:#1e3a8a;border-radius:12px;padding:12px 14px;font-size:13px;font-weight:850;line-height:1.7;margin-bottom:14px}.grid{display:grid;gap:14px}.cards{grid-template-columns:repeat(7,1fr);margin-bottom:14px}.card,.panel{background:white;border:1px solid var(--line);border-radius:8px;box-shadow:var(--shadow)}.card{padding:14px}.card .k{font-size:12px;color:var(--muted);font-weight:900}.card .v{font-size:27px;font-weight:950;margin-top:5px}.card .s{font-size:12px;color:var(--muted);margin-top:5px}.panel{padding:16px;margin-bottom:14px}.ph{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:12px}h2{font-size:18px;margin:0}.desc{font-size:13px;color:var(--muted);margin-top:5px;line-height:1.55}.toolbar,.filters{display:flex;gap:8px;flex-wrap:wrap}.filters{margin:9px 0}.filters select,.filters input{border:1px solid var(--line);border-radius:8px;padding:8px 10px;background:#fff;font-size:13px}.chip{font-size:12px;padding:7px 10px;border:1px solid var(--line);border-radius:999px;background:#f8fafc;font-weight:850;color:#334155}.badge{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:4px 9px;font-size:12px;font-weight:950;white-space:nowrap}.badge:before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor}.red{color:var(--red);background:#fef2f2}.orange{color:var(--orange);background:#fff7ed}.yellow{color:var(--yellow);background:#fefce8}.green{color:var(--green);background:#f0fdf4}.blue{color:var(--blue);background:#eff6ff}.gray{color:var(--gray);background:#f3f4f6}.risk{display:flex;align-items:center;gap:8px}.bar{width:82px;height:8px;background:#e5e7eb;border-radius:999px;overflow:hidden}.bar i{display:block;height:100%;border-radius:999px}.mono{font-family:"JetBrains Mono","SFMono-Regular",Consolas,monospace;font-size:12px}.timing-cell{display:inline-flex;min-width:148px;justify-content:center;border-radius:8px;padding:5px 8px;border:1px solid var(--line);font-weight:400;background:#fff;color:#475569}.metric-number{font-weight:900}.metric-red{color:#e11d48}.metric-orange{color:#ea580c}.metric-yellow{color:#d97706}.metric-green{color:#16a34a}.metric-missing{color:#64748b}.timing-missing{color:#64748b;background:#fff}.tablewrap{border:1px solid var(--line);border-radius:8px;overflow:auto;background:#fff;max-height:560px}table{border-collapse:separate;border-spacing:0;width:100%;min-width:1120px}th,td{padding:8px 9px;border-bottom:1px solid var(--line);text-align:left;font-size:13px;white-space:nowrap;vertical-align:top}th{position:sticky;top:0;z-index:2;background:#f8fafc;color:#475569;font-size:12px;letter-spacing:.04em;text-transform:uppercase;cursor:pointer}tr:last-child td{border-bottom:none}tr:hover td{background:#fbfbfd}.sticky-key th:nth-child(-n+4),.sticky-key td:nth-child(-n+4){position:sticky;background:#fff;z-index:3}.sticky-key th:nth-child(-n+4){background:#f8fafc;z-index:4}.sticky-key th:nth-child(1),.sticky-key td:nth-child(1){left:0;min-width:72px}.sticky-key th:nth-child(2),.sticky-key td:nth-child(2){left:72px;min-width:118px}.sticky-key th:nth-child(3),.sticky-key td:nth-child(3){left:190px;min-width:110px}.sticky-key th:nth-child(4),.sticky-key td:nth-child(4){left:300px;min-width:180px;box-shadow:10px 0 14px rgba(15,23,42,.06)}.worklist-key th:nth-child(1),.worklist-key td:nth-child(1){left:0;min-width:64px}.worklist-key th:nth-child(2),.worklist-key td:nth-child(2){left:64px;min-width:116px}.worklist-key th:nth-child(3),.worklist-key td:nth-child(3){left:180px;min-width:120px}.worklist-key th:nth-child(4),.worklist-key td:nth-child(4){left:300px;min-width:84px}.configured-key th:nth-child(1),.configured-key td:nth-child(1){left:0;min-width:64px}.configured-key th:nth-child(2),.configured-key td:nth-child(2){left:64px;min-width:118px}.configured-key th:nth-child(3),.configured-key td:nth-child(3){left:182px;min-width:84px}.configured-key th:nth-child(4),.configured-key td:nth-child(4){left:266px;min-width:92px;max-width:92px}.mainissue{max-width:560px;white-space:normal;line-height:1.45}.issue-number{color:var(--red);font-weight:950}.dist{max-width:280px;white-space:normal;line-height:1.45}.link{color:var(--blue);font-weight:850;text-decoration:none;border-bottom:1px dashed rgba(37,99,235,.35)}.mini-summary{border-left:4px solid #dbeafe;padding-left:12px;margin-top:12px}.kv{display:grid;grid-template-columns:180px 1fr;gap:8px 10px;font-size:13px}.kv div:nth-child(odd){color:var(--muted);font-weight:900}.mini{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:12px 0}.minicard{border:1px solid var(--line);background:#fafafa;border-radius:8px;padding:11px}.minicard .name{font-size:12px;color:var(--muted);font-weight:900}.minicard .val{font-size:18px;font-weight:950;margin-top:4px}.section-title{font-size:15px;font-weight:950;margin:16px 0 8px}.layer{border-left:4px solid #dbeafe;padding-left:12px;margin-top:14px}.note{font-size:12px;color:var(--muted);line-height:1.6}details{border:1px solid var(--line);border-radius:8px;overflow:hidden;background:#fff;margin-top:10px}summary{background:#f8fafc;padding:11px 13px;font-weight:900;cursor:pointer}.detailsbody{padding:12px}@media(max-width:1300px){.cards{grid-template-columns:repeat(2,1fr)}.mini{grid-template-columns:1fr}.sticky-key th:nth-child(-n+4),.sticky-key td:nth-child(-n+4){position:static;box-shadow:none}}
"""

JS_SORT_FILTER = r"""
function cellSortValue(cell){
  return cell&&cell.dataset.sort!==undefined?cell.dataset.sort:null;
}
function sortTableByHeader(e){
  const th=e.target.closest('th'); if(!th||!th.closest('table')) return;
  const table=th.closest('table'); if(!table.tBodies.length) return;
  const idx=Array.prototype.indexOf.call(th.parentNode.children, th);
  const rows=Array.from(table.tBodies[0].rows), asc=th.getAttribute('data-asc')!=='1';
  rows.sort((a,b)=>{
    const cellA=a.children[idx], cellB=b.children[idx];
    const sortA=cellSortValue(cellA), sortB=cellSortValue(cellB);
    if(sortA!==null||sortB!==null){
      const sa=sortA||'', sb=sortB||'';
      return asc?sa.localeCompare(sb):sb.localeCompare(sa);
    }
    const ta=(cellA?.innerText||'').replace(/,/g,''), tb=(cellB?.innerText||'').replace(/,/g,'');
    const na=parseFloat((ta.match(/-?\d+(\.\d+)?/)||[''])[0]), nb=parseFloat((tb.match(/-?\d+(\.\d+)?/)||[''])[0]);
    if(!isNaN(na)&&!isNaN(nb)) return asc?na-nb:nb-na;
    return asc?ta.localeCompare(tb):tb.localeCompare(ta);
  });
  th.setAttribute('data-asc',asc?'1':'0'); rows.forEach(r=>table.tBodies[0].appendChild(r));
}
document.addEventListener('click', sortTableByHeader);

function csvEscape(v){
  const s=(v||'').replace(/\r?\n/g,' ').trim();
  return /[",\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;
}
function exportFilteredTableCsv(tableId,filename){
  const table=document.getElementById(tableId); if(!table||!table.tHead||!table.tBodies.length)return;
  const rows=[Array.from(table.tHead.rows[0].cells).map(th=>csvEscape(th.innerText)).join(',')];
  Array.from(table.tBodies[0].rows).forEach(r=>{
    if(r.style.display==='none')return;
    rows.push(Array.from(r.cells).map(td=>csvEscape(td.innerText)).join(','));
  });
  const bom="\ufeff";
  const blob=new Blob([bom+rows.join('\n')+'\n'],{type:'text/csv;charset=utf-8'});
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob); a.download=filename;
  document.body.appendChild(a); a.click();
  URL.revokeObjectURL(a.href); a.remove();
}
"""


def table_html(headers: List[str], rows: List[str], table_id: str = "") -> str:
    tid = f' id="{table_id}"' if table_id else ""
    class_names = []
    if table_id in {"configuredCornerTable", "configuredDrvTable", "tileTable"}:
        class_names.append("sticky-key")
    if table_id in {"configuredCornerTable", "configuredDrvTable"}:
        class_names.append("configured-key")
    if table_id == "tileTable":
        class_names.append("worklist-key")
    css_class = f' class="{" ".join(class_names)}"' if class_names else ""
    return '<div class="tablewrap"><table%s%s><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (
        tid,
        css_class,
        "".join(f"<th>{html_escape(h)}</th>" for h in headers),
        "".join(rows),
    )


def write_index_html(snapshot_dir: Path, cfg: Dict[str, Any], statuses: List[TileStatus], group_rows: List[Dict[str, Any]], score_by_tile: Dict[str, List[List[Any]]], configured_corner_rows: Optional[List[Dict[str, Any]]] = None, board_path_groups: Optional[List[str]] = None, configured_drv_rows: Optional[List[Dict[str, Any]]] = None, board_drv_types: Optional[List[str]] = None) -> None:
    refresh = int(cfg["output"].get("auto_refresh_seconds", 0) or 0)
    meta_refresh = f'<meta http-equiv="refresh" content="{refresh}">' if refresh > 0 else ""
    total = len(statuses)
    cards = [
        ("Tile 总数", total, "当前快照"),
        ("阻塞", sum(1 for s in statuses if s.signoff == "BLOCKING"), "required corner 未收敛"),
        ("P0", sum(1 for s in statuses if s.priority == "P0"), "立即处理/补数据"),
        ("P1", sum(1 for s in statuses if s.priority == "P1"), "本轮重点"),
        ("数据问题", sum(1 for s in statuses if s.data != "VALID"), "SUSPECT/MISSING/PARSE_FAIL"),
        ("GC RED", sum(1 for s in statuses if "GC RED" in s.corner_distribution), "国产工艺特殊 corner"),
        ("接口协同", sum(1 for s in statuses if "external" in s.primary_issue), "external 时序"),
    ]
    cards_html = '<section class="grid cards">' + ''.join(f'<div class="card"><div class="k">{html_escape(k)}</div><div class="v">{v}</div><div class="s">{html_escape(desc)}</div></div>' for k,v,desc in cards) + '</section>'
    group_trs = []
    for g in group_rows:
        group_trs.append(f"""
<tr onclick="filterGroup('{html_escape(g['group'])}')">
<td><b>{html_escape(g['group'])}</b></td><td>{html_escape(g['group_leader'])}</td><td>{g['tile_count']}</td>
<td>{badge('P0')} {g['p0']}</td><td>{badge('P1')} {g['p1']}</td><td>{badge('BLOCKING')} {g['blocking']}</td>
<td>{g['data_issue']}</td><td>{g['gc_red']}</td><td>{g['external']}</td><td>{g['clock_drv']}</td>
<td>{risk_html(g['worst_risk'])}</td><td class="mainissue">{issue_html(g['top_issue'])}</td>
</tr>""")
    tile_trs = []
    for s in sorted(statuses, key=lambda x: (-PRI_RANK.get(x.priority, 0), -x.risk_score, x.group, x.tile)):
        tile_trs.append(f"""
<tr class="tile-row" data-group="{html_escape(s.group)}" data-priority="{html_escape(s.priority)}" data-data="{html_escape(s.data)}" data-signoff="{html_escape(s.signoff)}" data-tile="{html_escape(s.tile)}">
<td>{html_escape(s.group)}</td><td>{html_escape(s.group_leader)}</td>
<td><a class="link" href="{html_escape(s.detail_href)}"><b>{html_escape(s.tile)}</b></a></td>
<td>{html_escape(s.owner)}</td><td>{badge(s.data)}</td><td>{badge(s.priority)}</td><td>{risk_html(s.risk_score)}</td>
<td>{badge(s.delta)}</td><td class="mainissue">{issue_html(s.primary_issue)}</td><td class="dist">{issue_html(s.drv_focus)}</td>
<td class="dist">{html_escape(s.corner_distribution)}</td>
<td class="mono">{html_escape(s.selected_version)}</td><td><a class="link" href="{html_escape(s.detail_href)}">查看详情</a></td>
</tr>""")
    group_options = "".join(f'<option value="{html_escape(g["group"])}">{html_escape(g["group"])}</option>' for g in group_rows)
    priority_options = "".join(f"<option>{p}</option>" for p in ["P0","P1","P2","P3","OK"])
    board_path_groups = board_path_groups or []
    cc_group_options = "".join(
        f'<option value="{html_escape(group)}">{html_escape(group)}</option>'
        for group in sorted({str(r.get("group", "")) for r in (configured_corner_rows or []) if r.get("group")})
    )
    cc_corner_options = "".join(
        f'<option value="{html_escape(value)}"{" selected" if value == "__all__" else ""}>{html_escape(label)}</option>'
        for value, label in configured_corner_select_options(cfg)
    )
    board_trs = []
    for r in configured_corner_rows or []:
        row_severity = configured_corner_row_severity(r, board_path_groups)
        corner = str(r.get("corner", ""))
        cells = [
            f"<td>{html_escape(r.get('group', ''))}</td>",
            f"<td><a class='link' href='tile/{safe_name(str(r.get('tile', '')))}.html'><b>{html_escape(r.get('tile', ''))}</b></a></td>",
            f"<td>{html_escape(r.get('owner', ''))}</td>",
            f"<td class='mono' data-sort='{html_escape(r.get('report_time_sort', '-'))}'>{html_escape(r.get('report_date', '-'))}</td>",
            f"<td class='mono'>{html_escape(corner)}</td>",
        ]
        cells.extend(timing_cell_html(r.get(pg, "-"), r.get(f"{pg}_severity", "MISSING")).join(["<td>", "</td>"]) for pg in board_path_groups)
        cells.extend([
            f"<td class='mono'>{html_escape(r.get('source_version', '-'))}</td>",
            f"<td>{badge(r.get('corner_status', 'CURRENT'))}</td>",
        ])
        board_trs.append(
            f'<tr data-group="{html_escape(r.get("group", ""))}" data-owner="{html_escape(r.get("owner", ""))}" data-check="{html_escape(r.get("check", ""))}" data-severity="{html_escape(row_severity)}" data-corner="{html_escape(corner)}" data-corner-filter="{html_escape(r.get("corner_filter", ""))}">'
            + "".join(cells)
            + "</tr>"
        )
    configured_board_html = ""
    if board_trs:
        configured_board_html = f"""<section class="panel" id="configured-corner"><div class="ph"><div><h2>指定 Corner 时序表</h2><div class="desc">默认显示每个 tile 在全部 active corner 中的整体最差 corner；筛选框可切到 func、scanshift、scancapture、GC 或配置的代表 corner。GC 最差仅用于看板展示，不参与被策略忽略后的风险评分。path group 单元格格式为 WNS / TNS / NUM。</div></div><div class="toolbar"><a class="chip" href="data/tile_configured_corner_board.csv" download="tile_configured_corner_board.csv">导出全部 CSV</a><button class="chip" type="button" onclick="exportFilteredTableCsv('configuredCornerTable','tile_configured_corner_board.filtered.csv')">导出当前筛选</button></div></div><div class="filters"><select id="ccCheck"><option value="setup" selected>setup</option><option value="hold">hold</option><option value="">setup + hold</option></select><select id="ccGroup"><option value="">全部 Group</option>{cc_group_options}</select><select id="ccSeverity"><option value="">全部等级</option><option>RED</option><option>ORANGE</option><option>YELLOW</option><option>GREEN</option><option>MISSING</option></select><select id="ccCorner">{cc_corner_options}</select><input id="ccSearch" placeholder="搜索 tile / 负责人 / corner"/></div>{table_html(['Group','Tile','负责人','日期','Corner'] + board_path_groups + ['版本','来源'], board_trs, 'configuredCornerTable')}</section>"""
    board_drv_types = board_drv_types or []
    drv_trs = []
    for r in configured_drv_rows or []:
        row_severity = configured_corner_row_severity(r, board_drv_types)
        corner = str(r.get("corner", ""))
        cells = [
            f"<td>{html_escape(r.get('group', ''))}</td>",
            f"<td><a class='link' href='tile/{safe_name(str(r.get('tile', '')))}.html'><b>{html_escape(r.get('tile', ''))}</b></a></td>",
            f"<td>{html_escape(r.get('owner', ''))}</td>",
            f"<td class='mono' data-sort='{html_escape(r.get('report_time_sort', '-'))}'>{html_escape(r.get('report_date', '-'))}</td>",
            f"<td class='mono'>{html_escape(corner)}</td>",
        ]
        cells.extend(drv_cell_html(r.get(dtype, "-"), r.get(f"{dtype}_severity", "MISSING")).join(["<td>", "</td>"]) for dtype in board_drv_types)
        cells.extend([
            f"<td class='mono'>{html_escape(r.get('source_version', '-'))}</td>",
            f"<td>{badge(r.get('corner_status', 'CURRENT'))}</td>",
        ])
        drv_trs.append(
            f'<tr data-group="{html_escape(r.get("group", ""))}" data-owner="{html_escape(r.get("owner", ""))}" data-check="{html_escape(r.get("check", ""))}" data-severity="{html_escape(row_severity)}" data-corner="{html_escape(corner)}" data-corner-filter="{html_escape(r.get("corner_filter", ""))}">'
            + "".join(cells)
            + "</tr>"
        )
    configured_drv_html = ""
    if drv_trs:
        configured_drv_html = f"""<section class="panel" id="configured-drv"><div class="ph"><div><h2>指定 Corner DRV 表</h2><div class="desc">复用同一批 corner 视图；默认显示全部 corner 最差行，也可切到 func、scanshift、scancapture、GC 或配置 corner 查看对应 DRV 数量。</div></div><div class="toolbar"><a class="chip" href="data/tile_configured_drv_board.csv" download="tile_configured_drv_board.csv">导出全部 CSV</a><button class="chip" type="button" onclick="exportFilteredTableCsv('configuredDrvTable','tile_configured_drv_board.filtered.csv')">导出当前筛选</button></div></div><div class="filters"><select id="cdCheck"><option value="setup" selected>setup</option><option value="hold">hold</option><option value="">setup + hold</option></select><select id="cdGroup"><option value="">全部 Group</option>{cc_group_options}</select><select id="cdSeverity"><option value="">全部等级</option><option>RED</option><option>ORANGE</option><option>YELLOW</option><option>GREEN</option><option>MISSING</option></select><select id="cdCorner">{cc_corner_options}</select><input id="cdSearch" placeholder="搜索 tile / 负责人 / corner"/></div>{table_html(['Group','Tile','负责人','日期','Corner'] + board_drv_types + ['版本','来源'], drv_trs, 'configuredDrvTable')}</section>"""
    html_doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/>{meta_refresh}<title>{html_escape(cfg['project']['name'])}</title><style>{CSS}</style></head><body>
<div class="shell">
  <div class="top"><div><div class="eyebrow">Tile ECO · 状态看板</div><h1>Tile ECO 状态看板</h1><div class="sub">快照：<b>{html_escape(snapshot_dir.name)}</b> · 模式：<b>{html_escape(cfg['project'].get('review_mode','closure_tracking'))}</b><br/>最新状态每 10 分钟刷新；点击 tile 查看详情。</div></div><div class="nav"><a href="../../history.html">历史</a><a href="#group">Group 概览</a><a href="#worklist">Tile 处理队列</a><a href="#configured-corner">指定 Corner 时序</a><a href="#configured-drv">指定 Corner DRV</a><a href="#policy">规则说明</a></div></div>
  <div class="callout">主线：先看 Group 风险和 Tile 处理队列，再看指定 corner 的 timing / DRV 证据。</div>
  {cards_html}
  <section class="panel" id="group"><div class="ph"><div><h2>Group 概览</h2><div class="desc">点击 group 行会过滤下方 Tile 处理队列。</div></div><div class="toolbar"><span class="chip">Group 是一级管理对象</span><span class="chip">Group Leader → Tile 负责人</span></div></div>{table_html(['Group','Group Leader','Tile数','P0','P1','阻塞','数据问题','GC RED','接口','Clock DRV','最差排序分','主问题'], group_trs)}</section>
  <section class="panel" id="worklist"><div class="ph"><div><h2>Tile 处理队列</h2><div class="desc">点击 tile 名进入完整详情；首页只保留负责人需要扫视的字段。</div></div></div><div class="filters"><select id="fGroup"><option value="">全部 Group</option>{group_options}</select><select id="fPriority"><option value="">全部优先级</option>{priority_options}</select><select id="fData"><option value="">全部数据</option><option>VALID</option><option>SUSPECT</option><option>MISSING</option><option>PARSE_FAIL</option></select><input id="fSearch" placeholder="搜索 tile / 负责人 / 主因 / gc / external"/></div>{table_html(['Group','Group Leader','Tile','负责人','数据','优先级','排序分','变化','主因','DRV 关注','Corner 分布','版本','详情'], tile_trs, 'tileTable')}</section>
  {configured_board_html}
  {configured_drv_html}
  <section class="panel" id="policy"><details><summary>规则说明</summary><div class="detailsbody"><div class="desc">排序分用于 review 排序，不等价 signoff 通过；最终 signoff 仍要求 required corners clean。</div><div class="grid cards" style="grid-template-columns:repeat(4,1fr)"><div class="card"><div class="k">Corner 类别</div><div class="s">func=常规功能；scan=test/scan；gc=国产工艺特殊 corner；other=未识别。</div></div><div class="card"><div class="k">时序范围</div><div class="s">internal=tile 内部；external=接口时序，可能需要上下游协同。</div></div><div class="card"><div class="k">问题簇</div><div class="s">scope + class + setup/hold + path_group，用于合并重复暴露。</div></div><div class="card"><div class="k">报告保留</div><div class="s">每 10 分钟覆盖 latest；每天保留一份 daily HTML，需要冻结时手动 archive。</div></div></div></div></details></section>
</div>
<script>{JS_SORT_FILTER}
function filterBoard(tableId,checkId,groupId,severityId,cornerId,searchId){{ const table=document.getElementById(tableId); if(!table)return; const check=document.getElementById(checkId).value,g=document.getElementById(groupId).value,sev=document.getElementById(severityId).value,corner=document.getElementById(cornerId).value,q=document.getElementById(searchId).value.toLowerCase(); table.querySelectorAll('tbody tr').forEach(r=>{{let ok=true;if(check&&r.dataset.check!==check)ok=false;if(g&&r.dataset.group!==g)ok=false;if(sev&&r.dataset.severity!==sev)ok=false;if(corner&&r.dataset.cornerFilter!==corner)ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
function filterConfiguredCorner(){{filterBoard('configuredCornerTable','ccCheck','ccGroup','ccSeverity','ccCorner','ccSearch');}}
function filterConfiguredDrv(){{filterBoard('configuredDrvTable','cdCheck','cdGroup','cdSeverity','cdCorner','cdSearch');}}
function filterRows(){{ const g=document.getElementById('fGroup').value,p=document.getElementById('fPriority').value,d=document.getElementById('fData').value,q=document.getElementById('fSearch').value.toLowerCase(); document.querySelectorAll('#tileTable tbody tr').forEach(r=>{{let ok=true;if(g&&r.dataset.group!==g)ok=false;if(p&&r.dataset.priority!==p)ok=false;if(d&&r.dataset.data!==d)ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
function filterGroup(g){{document.getElementById('fGroup').value=g;filterRows();}}
['ccCheck','ccGroup','ccSeverity','ccCorner','ccSearch'].forEach(id=>{{const el=document.getElementById(id);if(el){{el.addEventListener('input',filterConfiguredCorner);el.addEventListener('change',filterConfiguredCorner);}}}});
['cdCheck','cdGroup','cdSeverity','cdCorner','cdSearch'].forEach(id=>{{const el=document.getElementById(id);if(el){{el.addEventListener('input',filterConfiguredDrv);el.addEventListener('change',filterConfiguredDrv);}}}});
['fGroup','fPriority','fData','fSearch'].forEach(id=>{{document.getElementById(id).addEventListener('input',filterRows);document.getElementById(id).addEventListener('change',filterRows);}});
filterConfiguredCorner();
filterConfiguredDrv();
</script></body></html>"""
    (snapshot_dir / "index.html").write_text(html_doc, encoding="utf-8")


def write_tile_html(snapshot_dir: Path, cfg: Dict[str, Any], status: TileStatus, clusters: List[IssueCluster], timing_rows: List[TimingRow], drv_rows: List[DrvRow], versions: List[VersionSummary], score_rows: List[List[Any]], prev_timing_rows: Optional[List[TimingRow]] = None, selection: Optional[CurrentSelection] = None, representative_rows: Optional[List[RepresentativeCorner]] = None, drv_type_rows: Optional[List[DrvTypeSummary]] = None) -> None:
    tile_dir = snapshot_dir / "tile"
    ensure_dir(tile_dir)
    issue_trs = []
    for c in clusters:
        issue_trs.append(f"<tr><td>{html_escape(c.timing_scope)}</td><td>{html_escape(c.corner_class)}</td><td>{html_escape(c.check_type)}</td><td>{html_escape(c.path_group)}</td><td>{badge(c.severity)}</td><td>{c.corners}</td><td class='mono'>{fmt_float4(c.worst_wns)}</td><td class='mono'>{fmt_float4(c.worst_tns)}</td><td class='mono'>{c.max_num}</td><td>{badge(c.delta_status)}</td><td>{html_escape(c.delta_detail)}</td><td class='mono'>{html_escape(c.rep_corner)}</td></tr>")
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
        rep_trs.append(f"<tr><td>{html_escape(name)}</td><td>{html_escape(c.corner_class + ' ' + c.check_type)}</td><td>{html_escape(c.issue_key)}</td><td class='mono'>{html_escape(c.rep_corner)}</td><td>{badge(c.severity)}</td><td class='mono'>{fmt_float4(c.worst_wns)}</td><td class='mono'>{fmt_float4(c.worst_tns)}</td><td class='mono'>{c.max_num}</td><td>{badge(c.delta_status)}</td></tr>")
    rc_trs = []
    def select_reason_text(reason: str) -> str:
        return str(reason).replace("auto: severity > WNS > TNS > NUM", "自动选择：等级 > WNS > TNS > NUM")

    for r in representative_rows or []:
        rc_trs.append(f"<tr><td>{html_escape(r.check_type)}</td><td class='mono'>{html_escape(r.corner)}</td><td>{html_escape(r.path_group)}</td><td>{badge(r.severity)}</td><td class='mono'>{fmt_float4(r.wns)}</td><td class='mono'>{fmt_float4(r.tns)}</td><td class='mono'>{'' if r.num is None else r.num}</td><td class='mono'>{fmt_delta_float(r.delta_wns)}</td><td class='mono'>{fmt_delta_int(r.delta_num)}</td><td>{badge(r.delta_status)}</td><td>{html_escape(select_reason_text(r.select_reason))}</td></tr>")
    prev_by_key = {(r.corner, r.path_group, r.check_type): r for r in (prev_timing_rows or [])}
    timing_groups = sorted({r.path_group for r in timing_rows})
    timing_group_options = "".join(f'<option value="{html_escape(g)}">{html_escape(g)}</option>' for g in timing_groups)
    matrix_path_groups = ordered_values(configured_corner_path_groups(cfg), [r.path_group for r in timing_rows])
    preferred_drv_types = configured_drv_types(cfg)
    clock_drv_types = ordered_values(
        [t for t in preferred_drv_types if drv_group_for_type(t, cfg) == "clock"],
        [d.drv_type for d in drv_rows if d.drv_group == "clock"],
    )
    other_drv_types = ordered_values(
        [t for t in preferred_drv_types if drv_group_for_type(t, cfg) != "clock"],
        [d.drv_type for d in drv_rows if d.drv_group != "clock"],
    )
    timing_matrix_trs = detail_timing_matrix_rows(timing_rows, matrix_path_groups)
    clock_drv_matrix_trs = detail_drv_matrix_rows([d for d in drv_rows if d.drv_group == "clock"], clock_drv_types)
    other_drv_matrix_trs = detail_drv_matrix_rows([d for d in drv_rows if d.drv_group != "clock"], other_drv_types)
    max_timing_rows = int(cfg.get("output", {}).get("max_timing_rows_per_tile", 1000))
    timing_trs = []
    timing_ordered = sorted(timing_rows, key=lambda x: (x.severity == "GREEN", -SEV_RANK.get(x.severity, 0), -x.num, x.wns))[:max_timing_rows]
    for r in timing_ordered:
        prev = prev_by_key.get((r.corner, r.path_group, r.check_type))
        delta_wns = None if prev is None else r.wns - prev.wns
        delta_num = None if prev is None else r.num - prev.num
        timing_trs.append(f"<tr data-check='{html_escape(r.check_type)}' data-class='{html_escape(r.corner_class)}' data-scope='{html_escape(r.timing_scope)}' data-sev='{html_escape(r.severity)}' data-group='{html_escape(r.path_group)}' data-policy='{html_escape(r.policy_status)}'><td>{badge(r.policy_status)}</td><td>{html_escape(r.check_type)}</td><td>{html_escape(r.corner_class)}</td><td>{html_escape(r.timing_scope)}</td><td class='mono'>{html_escape(r.corner)}</td><td>{html_escape(r.path_group)}</td><td>{badge(r.severity)}</td><td>{badge(r.acceptance)}</td><td class='mono'>{fmt_float4(r.wns)}</td><td class='mono'>{fmt_float4(r.tns)}</td><td class='mono'>{r.num}</td><td class='mono'>{fmt_delta_float(delta_wns)}</td><td class='mono'>{fmt_delta_int(delta_num)}</td><td>{html_escape(r.trigger_rule)}</td><td class='mono'>{r.source_line}</td><td class='mainissue'>{html_escape(r.raw)}</td></tr>")
    drv_summary_trs = []
    clock_drv_summary_trs = []
    for d in drv_type_rows or []:
        row = f"<tr data-group='{html_escape(d.drv_group)}' data-sev='{html_escape(d.severity)}' data-nonzero='{1 if d.max_count > 0 else 0}'><td>{html_escape(d.drv_group)}</td><td>{html_escape(d.drv_type)}</td><td>{badge(d.severity)}</td><td class='mono'>{d.max_count}</td><td class='mono'>{d.nonzero_corner_count}</td><td class='mono'>{html_escape(d.worst_corner)}</td><td>{badge(d.delta_status)}</td><td class='mono'>{fmt_delta_int(d.delta_count)}</td><td class='mainissue'>{html_escape(d.note)}</td></tr>"
        drv_summary_trs.append(row)
        if d.drv_group == "clock":
            clock_drv_summary_trs.append(row)
    drv_trs = []
    for d in sorted(drv_rows, key=lambda x: (SEV_RANK.get(x.severity,0), x.count), reverse=True):
        drv_trs.append(f"<tr data-policy='{html_escape(d.policy_status)}'><td>{badge(d.policy_status)}</td><td>{html_escape(d.drv_group)}</td><td>{html_escape(d.drv_type)}</td><td>{badge(d.severity)}</td><td>{badge(d.acceptance)}</td><td class='mono'>{d.count}</td><td class='mono'>{html_escape(d.corner)}</td><td>{html_escape(d.corner_class)}</td><td>{html_escape(d.trigger_rule)}</td><td class='mono'>{d.source_line}</td><td class='mainissue'>{html_escape(d.raw)}</td></tr>")
    status_report_link = report_path_link(status.report_path)
    focus_cluster = clusters[0] if clusters else None
    if focus_cluster:
        focus_where = f"{focus_cluster.check_type} / {focus_cluster.path_group} / {focus_cluster.severity}"
        focus_corner = focus_cluster.rep_corner
        focus_metric = f"WNS={fmt_float4(focus_cluster.worst_wns)} / TNS={fmt_float4(focus_cluster.worst_tns)} / NUM={focus_cluster.max_num}"
        focus_link = '<a class="link" href="#timing-detail">查看时序明细</a>'
    else:
        focus_where = "当前 policy 下 clean"
        focus_corner = "-"
        focus_metric = "-"
        focus_link = '<a class="link" href="#version-audit">查看版本证据</a>'
    if selection is None:
        selection = CurrentSelection(status.tile, status.selected_version, "", "latest_valid", "OK", "latest VALID version", "", 0, 0, status.previous_version if status.previous_version != "-" else "", status.report_path)
    selection_reason = str(selection.selection_reason)
    selection_reason = selection_reason.replace("latest VALID version", "最新 VALID 版本")
    selection_reason = selection_reason.replace("fallback latest VALID", "回退到最新 VALID 版本")
    selection_html = f"<div class='kv'><div>选择策略</div><div>{html_escape(selection.selection_policy)}</div><div>选择状态</div><div>{badge(selection.selection_status)}</div><div>选择原因</div><div>{html_escape(selection_reason)}</div><div>选择告警</div><div>{html_escape(selection.selection_warning or '-')}</div><div>版本数量</div><div>{selection.version_count}</div><div>有效版本数</div><div>{selection.valid_version_count}</div><div>前一有效版本</div><div class='mono'>{html_escape(selection.previous_valid_version or '-')}</div></div>"
    ver_trs = []
    for v in sorted(versions, key=lambda x: x.version_sort_key):
        selected = "SELECTED" if v.version == status.selected_version else "PREVIOUS" if v.version == status.previous_version else "FOUND"
        ver_trs.append(f"<tr><td class='mono'>{html_escape(v.version)}</td><td class='mono'>{html_escape(v.report_time or '-')}</td><td>{badge(v.quality_status)}</td><td>{html_escape(v.quality_reason)}</td><td>{v.corner_count}</td><td>{v.timing_rows}</td><td>{v.drv_rows}</td><td class='mono'>{fmt_float4(v.worst_wns)}</td><td>{v.max_num}</td><td>{v.fail_corner_count}</td><td>{badge(selected)}</td><td class='mono'>{report_path_link(v.report_path, 'pt.rpt')}</td></tr>")
    score_label = {
        "Data": "数据质量",
        "Primary Issue": "主问题",
        "Issue Diversity": "问题数量",
        "Corner Spread": "Corner 扩散",
        "GC Special": "GC 特殊项",
        "Clock/DRV": "Clock/DRV",
        "Delta": "变化",
    }
    def score_reason_text(reason: Any) -> str:
        text = str(reason)
        text = text.replace(" issue clusters", " 个问题簇")
        text = text.replace(" fail corners", " 个失败 corner")
        text = text.replace("GC clean", "无 GC RED")
        text = text.replace("clock/DRV risk", "Clock/DRV 风险")
        text = text.replace("disabled", "已关闭")
        return text

    score_trs = [f"<tr><td>{html_escape(score_label.get(str(r[0]), r[0]))}</td><td class='mono'>{html_escape(r[1])}</td><td>{html_escape(score_reason_text(r[2]))}</td></tr>" for r in score_rows]
    html_doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/><title>{html_escape(status.tile)} Detail</title><style>{CSS}</style></head><body><div class="shell">
<div class="top"><div><div class="eyebrow">Tile 详情 · {html_escape(status.group)}</div><h1>{html_escape(status.tile)}</h1><div class="sub">Group：<b>{html_escape(status.group)}</b> / Group Leader：<b>{html_escape(status.group_leader)}</b> / 负责人：<b>{html_escape(status.owner)}</b><br/>快照：<b>{html_escape(snapshot_dir.name)}</b> · <a class="link" href="../index.html">返回状态看板</a></div></div></div>
<div class="callout">Tile 详情页是 pt.rpt 增强阅读器：原始表负责可信证据，提炼信息负责快速判断。</div>
<section class="panel"><div class="section-title">1. 轻 Summary</div><div class="kv"><div>当前状态</div><div>{badge(status.data)} {badge(status.priority)} {badge(status.signoff)} {badge(status.delta)}</div><div>主问题</div><div>{issue_html(status.primary_issue)}</div><div>排序分</div><div>{risk_html(status.risk_score)}</div><div>Corner 分布</div><div>{html_escape(status.corner_distribution)}</div><div>DRV 关注点</div><div>{issue_html(status.drv_focus)}</div><div>版本选择</div><div class="mono">{html_escape(status.selected_version)} / {html_escape(status.previous_version)}</div><div>版本选择原因</div><div>{html_escape(selection_reason)}</div><div>pt.rpt</div><div class="mono">{status_report_link}</div></div></section>
<section class="panel" id="derived-info"><div class="section-title">2. 提炼信息</div><div class="desc">这里是脚本从 pt.rpt 提炼出的判断线索，不替代原始表。负责人先看问题簇和代表 corner，再回到下方原表确认证据。</div><div class="section-title">问题簇</div>{table_html(['范围','Corner 类别','检查','Path Group','等级','Corner 数','最差 WNS','最差 TNS','最大 NUM','变化','变化说明','代表 Corner'], issue_trs)}<div class="section-title">Setup/Hold 代表 Corner</div>{table_html(['检查','Corner','Path Group','等级','WNS','TNS','NUM','Delta WNS','Delta NUM','变化','选择原因'], rc_trs)}<div class="section-title">策略 / 排序分</div>{table_html(['分数项','分数','原因'], score_trs)}</section>
<section class="panel" id="timing-detail"><div class="section-title">3. pt_timing_status 原表增强</div><div class="desc">行是 corner，列是 path group，单元格格式为 WNS / TNS / NUM。默认只看参与评分且非 GREEN 的问题行；需要时可切到被忽略或 GREEN。</div><div class="filters"><select id="tmPolicy"><option value="">全部策略</option><option value="ACTIVE" selected>参与评分</option><option value="IGNORED_BY_POLICY">被忽略</option></select><select id="tmCheck"><option value="">setup + hold</option><option value="setup">setup</option><option value="hold">hold</option></select><select id="tmClass"><option value="">func / scan / gc / other</option><option value="func">func</option><option value="scan">scan</option><option value="gc">gc</option><option value="other">other</option></select><select id="tmSev"><option value="">全部等级</option><option value="ISSUE" selected>只看问题</option><option>RED</option><option>ORANGE</option><option>YELLOW</option><option>GREEN</option></select><input id="tmSearch" placeholder="搜索 corner"/></div>{table_html(['Corner'] + matrix_path_groups, timing_matrix_trs, 'timingMatrixTable')}</section>
<section class="panel"><div class="section-title">4. drv_detail_summary 原表增强</div><div class="desc">行是 corner，列是 DRV 类型，单元格为 count。Clock DRV 单独成表，其他 DRV 保持在第二张表，便于不同负责人分工。</div><div class="filters"><select id="dmPolicy"><option value="">全部策略</option><option value="ACTIVE" selected>参与评分</option><option value="IGNORED_BY_POLICY">被忽略</option></select><select id="dmClass"><option value="">func / scan / gc / other</option><option value="func">func</option><option value="scan">scan</option><option value="gc">gc</option><option value="other">other</option></select><select id="dmSev"><option value="">全部等级</option><option>RED</option><option>ORANGE</option><option>YELLOW</option><option>GREEN</option></select><label class="chip"><input id="dmNonzero" type="checkbox"/> 只看非零</label><input id="dmSearch" placeholder="搜索 corner"/></div><div class="section-title">Clock DRV</div>{table_html(['Corner'] + clock_drv_types, clock_drv_matrix_trs, 'clockDrvMatrixTable')}<div class="section-title">其他 DRV</div>{table_html(['Corner'] + other_drv_types, other_drv_matrix_trs, 'otherDrvMatrixTable')}</section>
<section class="panel"><details><summary>5. 原始行证据</summary><div class="detailsbody"><div class="section-title">Timing 明细行</div><div class="filters"><select id="tfPolicy"><option value="">全部策略</option><option value="ACTIVE" selected>参与评分</option><option value="IGNORED_BY_POLICY">被忽略</option></select><select id="tfCheck"><option value="">setup + hold</option><option value="setup">setup</option><option value="hold">hold</option></select><select id="tfClass"><option value="">func / scan / gc / other</option><option value="func">func</option><option value="scan">scan</option><option value="gc">gc</option><option value="other">other</option></select><select id="tfScope"><option value="">internal / external</option><option value="internal">internal</option><option value="external">external</option></select><select id="tfSev"><option value="">全部等级</option><option value="ISSUE" selected>只看问题</option><option>RED</option><option>ORANGE</option><option>YELLOW</option><option>GREEN</option></select><select id="tfGroup"><option value="">全部 path_group</option>{timing_group_options}</select><input id="tfSearch" placeholder="搜索 corner / path_group / 规则 / 原始行"/></div>{table_html(['策略','检查','Corner 类别','范围','Corner','Path Group','等级','判定','WNS','TNS','NUM','Delta WNS','Delta NUM','命中规则','行号','原始行'], timing_trs, 'timingTable')}<div class="section-title">Clock DRV 汇总</div>{table_html(['DRV 分组','DRV 类型','等级','最大值','非零 Corner 数','最差 Corner','变化','变化数量','说明'], clock_drv_summary_trs, 'clockDrvSummaryTable')}<div class="section-title">完整 DRV 汇总</div>{table_html(['DRV 分组','DRV 类型','等级','最大值','非零 Corner 数','最差 Corner','变化','变化数量','说明'], drv_summary_trs, 'drvSummaryTable')}<details><summary>DRV 原始明细</summary><div class="detailsbody">{table_html(['策略','DRV 分组','DRV 类型','等级','判定','数量','Corner','Corner 类别','命中规则','行号','原始行'], drv_trs)}</div></details></div></details></section>
<section class="panel" id="version-audit"><details><summary>6. 版本与审计</summary><div class="detailsbody"><div class="section-title">版本选择记录</div>{selection_html}<div class="section-title">版本历史</div>{table_html(['版本','报告时间','质量','原因','Corner 数','Timing 行数','DRV 行数','最差 WNS','最大 NUM','失败 Corner 数','状态','报告路径'], ver_trs)}<div class="note">报告时间直接来自 pt.rpt 文件修改时间；版本名或路径中的时间只用于版本排序。当前页面为该 snapshot 的固定证据页。</div></div></details></section>
</div><script>{JS_SORT_FILTER}
function filterTimingMatrix(){{ const p=document.getElementById('tmPolicy').value,c=document.getElementById('tmCheck').value,k=document.getElementById('tmClass').value,sev=document.getElementById('tmSev').value,q=document.getElementById('tmSearch').value.toLowerCase(); document.querySelectorAll('#timingMatrixTable tbody tr').forEach(r=>{{let ok=true;if(p&&r.dataset.policy!==p)ok=false;if(c&&r.dataset.check!==c)ok=false;if(k&&r.dataset.class!==k)ok=false;if(sev==='ISSUE'&&r.dataset.sev==='GREEN')ok=false;else if(sev&&sev!=='ISSUE'&&r.dataset.sev!==sev)ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
['tmPolicy','tmCheck','tmClass','tmSev','tmSearch'].forEach(id=>{{const el=document.getElementById(id); if(el){{el.addEventListener('input',filterTimingMatrix); el.addEventListener('change',filterTimingMatrix);}}}});
filterTimingMatrix();
function filterDrvMatrix(){{ const p=document.getElementById('dmPolicy').value,k=document.getElementById('dmClass').value,sev=document.getElementById('dmSev').value,nz=document.getElementById('dmNonzero').checked,q=document.getElementById('dmSearch').value.toLowerCase(); document.querySelectorAll('#clockDrvMatrixTable tbody tr,#otherDrvMatrixTable tbody tr').forEach(r=>{{let ok=true;if(p&&r.dataset.policy!==p)ok=false;if(k&&r.dataset.class!==k)ok=false;if(sev&&r.dataset.sev!==sev)ok=false;if(nz&&r.dataset.nonzero!=='1')ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
['dmPolicy','dmClass','dmSev','dmNonzero','dmSearch'].forEach(id=>{{const el=document.getElementById(id); if(el){{el.addEventListener('input',filterDrvMatrix); el.addEventListener('change',filterDrvMatrix);}}}});
filterDrvMatrix();
function filterTiming(){{ const p=document.getElementById('tfPolicy').value,c=document.getElementById('tfCheck').value,k=document.getElementById('tfClass').value,s=document.getElementById('tfScope').value,sev=document.getElementById('tfSev').value,g=document.getElementById('tfGroup').value,q=document.getElementById('tfSearch').value.toLowerCase(); document.querySelectorAll('#timingTable tbody tr').forEach(r=>{{let ok=true;if(p&&r.dataset.policy!==p)ok=false;if(c&&r.dataset.check!==c)ok=false;if(k&&r.dataset.class!==k)ok=false;if(s&&r.dataset.scope!==s)ok=false;if(sev==='ISSUE'&&r.dataset.sev==='GREEN')ok=false;else if(sev&&sev!=='ISSUE'&&r.dataset.sev!==sev)ok=false;if(g&&r.dataset.group!==g)ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
['tfPolicy','tfCheck','tfClass','tfScope','tfSev','tfGroup','tfSearch'].forEach(id=>{{const el=document.getElementById(id); if(el){{el.addEventListener('input',filterTiming); el.addEventListener('change',filterTiming);}}}});
filterTiming();
function filterDrvSummary(){{ const g=document.getElementById('dfGroup').value,sev=document.getElementById('dfSev').value,nz=document.getElementById('dfNonzero').checked,q=document.getElementById('dfSearch').value.toLowerCase(); document.querySelectorAll('#clockDrvSummaryTable tbody tr,#drvSummaryTable tbody tr').forEach(r=>{{let ok=true;if(g&&r.dataset.group!==g)ok=false;if(sev&&r.dataset.sev!==sev)ok=false;if(nz&&r.dataset.nonzero!=='1')ok=false;if(q&&!r.innerText.toLowerCase().includes(q))ok=false;r.style.display=ok?'':'none';}});}}
['dfGroup','dfSev','dfNonzero','dfSearch'].forEach(id=>{{const el=document.getElementById(id); if(el){{el.addEventListener('input',filterDrvSummary); el.addEventListener('change',filterDrvSummary);}}}});
</script></body></html>"""
    (tile_dir / f"{safe_name(status.tile)}.html").write_text(html_doc, encoding="utf-8")


def unique_join(values: List[str]) -> str:
    seen: List[str] = []
    for value in values:
        v = str(value).strip()
        if v and v != "-" and v not in seen:
            seen.append(v)
    return ", ".join(seen) if seen else "-"


def build_group_rows(statuses: List[TileStatus]) -> List[Dict[str, Any]]:
    groups: Dict[str, List[TileStatus]] = {}
    for s in statuses:
        groups.setdefault(s.group, []).append(s)
    group_rows: List[Dict[str, Any]] = []
    for g, arr in sorted(groups.items()):
        worst = max(arr, key=lambda x: x.risk_score)
        group_rows.append({
            "group": g,
            "group_leader": unique_join([x.group_leader for x in arr]),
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
    return group_rows


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)


def replace_dir(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    ensure_dir(dst.parent)
    shutil.copytree(src, dst)


def report_metrics(timestamp: str, statuses: List[TileStatus], group_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    worst_group = max(group_rows, key=lambda g: g["worst_risk"])["group"] if group_rows else "-"
    worst_tile_status = max(statuses, key=lambda s: s.risk_score) if statuses else None
    return {
        "timestamp": timestamp,
        "date": timestamp.split("_")[0],
        "total_tiles": len(statuses),
        "p0": sum(1 for s in statuses if s.priority == "P0"),
        "p1": sum(1 for s in statuses if s.priority == "P1"),
        "p2": sum(1 for s in statuses if s.priority == "P2"),
        "p3": sum(1 for s in statuses if s.priority == "P3"),
        "ok": sum(1 for s in statuses if s.priority == "OK"),
        "blocking": sum(1 for s in statuses if s.signoff == "BLOCKING"),
        "data_issue": sum(1 for s in statuses if s.data != "VALID"),
        "gc_red": sum(1 for s in statuses if "GC RED" in s.corner_distribution),
        "external": sum(1 for s in statuses if "external" in s.primary_issue),
        "clock_drv": sum(1 for s in statuses if s.drv_focus.startswith("CLK") and "OK" not in s.drv_focus),
        "worst_group": worst_group,
        "worst_tile": worst_tile_status.tile if worst_tile_status else "-",
        "worst_risk": worst_tile_status.risk_score if worst_tile_status else 0,
    }


def append_run_metrics(report_root: Path, metrics: Dict[str, Any]) -> None:
    metrics_csv = report_root / "run_metrics.csv"
    existed = metrics_csv.exists()
    with metrics_csv.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(metrics.keys()))
        if not existed:
            writer.writeheader()
        writer.writerow(metrics)


def upsert_daily_manifest(report_root: Path, metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
    manifest_csv = report_root / "manifest.csv"
    fields = [
        "date", "timestamp", "path", "total_tiles", "p0", "p1", "blocking",
        "data_issue", "gc_red", "external", "clock_drv", "worst_group",
        "worst_tile", "worst_risk",
    ]
    rows: List[Dict[str, Any]] = []
    if manifest_csv.exists():
        with manifest_csv.open("r", encoding="utf-8") as f:
            rows = [{k: r.get(k, "") for k in fields} for r in csv.DictReader(f) if r.get("date")]
    row = {k: metrics.get(k, "") for k in fields}
    row["path"] = f"daily/{metrics['date']}/index.html"
    replaced = False
    for idx, existing in enumerate(rows):
        if existing.get("date") == row["date"]:
            rows[idx] = row
            replaced = True
            break
    if not replaced:
        rows.append(row)
    rows.sort(key=lambda r: r.get("date", ""))
    with manifest_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return rows


def write_latest_and_history(report_root: Path, snapshot_id: str, statuses: List[TileStatus], group_rows: List[Dict[str, Any]], cfg: Dict[str, Any]) -> None:
    latest = report_root / "latest.html"
    latest.write_text(f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=latest/index.html"><a href="latest/index.html">打开最新报告</a>', encoding="utf-8")
    metrics = report_metrics(snapshot_id, statuses, group_rows)
    ensure_dir(report_root)
    append_run_metrics(report_root, metrics)
    rows = upsert_daily_manifest(report_root, metrics)
    trs = []
    for r in reversed(rows[-200:]):
        trs.append(f"<tr><td class='mono'>{html_escape(r.get('date'))}</td><td class='mono'>{html_escape(r.get('timestamp'))}</td><td>{r.get('total_tiles')}</td><td>{badge('P0')} {r.get('p0')}</td><td>{badge('P1')} {r.get('p1')}</td><td>{badge('BLOCKING')} {r.get('blocking')}</td><td>{html_escape(r.get('worst_group'))}</td><td>{html_escape(r.get('worst_tile'))}</td><td>{html_escape(r.get('worst_risk'))}</td><td><a class='link' href='{html_escape(r.get('path'))}'>打开</a></td></tr>")
    hist = f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>Tile ECO 历史报告</title><style>{CSS}</style></head><body><div class='shell'><div class='top'><div><div class='eyebrow'>Tile ECO · 历史</div><h1>每日历史报告</h1><div class='sub'><a class='link' href='latest.html'>打开最新报告</a> · 每天只保留一份 HTML；10 分钟趋势见 run_metrics.csv。</div></div></div><section class='panel'>{table_html(['日期','最后更新','Tile数','P0','P1','阻塞','最差 Group','最差 Tile','最差排序分','入口'], trs)}</section></div><script>{JS_SORT_FILTER}</script></body></html>"
    (report_root / "history.html").write_text(hist, encoding="utf-8")

# ----------------------------- main pipeline -----------------------------

def build_dashboard(cfg: Dict[str, Any]) -> Path:
    tile_root = Path(cfg["input"]["tile_root"]).expanduser().resolve()
    tile_list = Path(cfg["input"]["tile_list"]).expanduser().resolve()
    report_root = Path(cfg["output"]["report_root"]).expanduser().resolve()
    snapshot_id = cfg["output"].get("snapshot_id")
    if not snapshot_id or snapshot_id == "auto":
        snapshot_id = now_snapshot_id()
    date_id = snapshot_id.split("_")[0]
    latest_dir = report_root / "latest"
    daily_dir = report_root / "daily" / date_id
    archive_dir = report_root / "snapshots" / snapshot_id
    tmp_dir = report_root / ".building" / snapshot_id
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    ensure_dir(tmp_dir)
    ensure_dir(tmp_dir / "data")
    ensure_dir(tmp_dir / "tile")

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

    # Add missing summaries for tiles without reports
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
        decision_timing = decision_timing_rows(curr_timing)
        decision_prev_timing = decision_timing_rows(prev_timing)
        decision_drv = decision_drv_rows(curr_drv)
        decision_prev_drv = decision_drv_rows(prev_drv)
        clusters = aggregate_issues(tile, sel.version, decision_timing, decision_prev_timing)
        all_clusters.extend(clusters)
        clusters_by_tile[tile] = clusters
        reps = [
            select_representative_corner(tile, sel.version, "setup", decision_timing, decision_prev_timing, cfg),
            select_representative_corner(tile, sel.version, "hold", decision_timing, decision_prev_timing, cfg),
        ]
        representative_by_tile[tile] = reps
        all_representatives.extend(reps)
        drv_type_rows = summarize_drv_types(tile, sel.version, decision_drv, decision_prev_drv)
        drv_type_by_tile[tile] = drv_type_rows
        all_drv_type_summary.extend(drv_type_rows)
        risk, pri, signoff, score_rows, primary = risk_and_priority(sel.quality_status, clusters, decision_drv, cfg)
        score_by_tile[tile] = score_rows
        if sel.quality_status in {"MISSING", "PARSE_FAIL", "SUSPECT"}:
            data = sel.quality_status
        else:
            data = "VALID"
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
        drv_focus = summarize_drv(tile, sel.version, decision_drv)
        status = TileStatus(sel.group, sel.group_leader, tile, sel.owner, data, pri, risk, ("RED" if risk>=80 else "ORANGE" if risk>=55 else "YELLOW" if risk>=30 else "GREEN"), signoff, delta, primary, len(clusters), corner_dist, drv_focus, sel.version, prev.version if prev else "-", sel.report_path, f"tile/{safe_name(tile)}.html")
        statuses.append(status)

    # Group summary
    group_rows = build_group_rows(statuses)
    board_path_groups = configured_corner_path_groups(cfg)
    configured_corner_rows = build_configured_corner_board_rows(statuses, timing_by, cfg, vers_by_tile)
    board_drv_types = configured_drv_types(cfg)
    configured_drv_rows = build_configured_drv_board_rows(configured_corner_rows, statuses, drv_by, cfg)

    # CSV outputs
    write_csv(tmp_dir / "data" / "tile_report_discovery.csv", reports)
    write_csv(
        tmp_dir / "data" / "tile_version_quality.csv",
        summaries,
        fields=[
            "tile", "group", "group_leader", "owner", "version", "report_time",
            "version_sort_key", "report_path", "quality_status", "quality_reason",
            "corner_count", "timing_rows", "drv_rows", "worst_wns", "worst_tns",
            "max_num", "fail_corner_count", "red_row_count", "orange_row_count",
        ],
    )
    write_csv(tmp_dir / "data" / "tile_timing_long.csv", all_timing)
    write_csv(tmp_dir / "data" / "tile_drv_long.csv", all_drv)
    write_csv(tmp_dir / "data" / "tile_issue_cluster_summary.csv", all_clusters)
    write_csv(tmp_dir / "data" / "tile_current_selection.csv", selection_rows)
    write_csv(tmp_dir / "data" / "tile_delta_summary.csv", delta_rows)
    write_csv(tmp_dir / "data" / "tile_representative_corner.csv", all_representatives)
    write_csv(tmp_dir / "data" / "tile_drv_type_summary.csv", all_drv_type_summary)
    write_csv(tmp_dir / "data" / "tile_current_status.csv", statuses)
    write_csv(tmp_dir / "data" / "tile_group_summary.csv", group_rows)
    write_csv(
        tmp_dir / "data" / "tile_configured_corner_board.csv",
        configured_corner_rows,
        fields=["group", "tile", "owner", "report_date", "check", "corner_filter", "corner"] + board_path_groups + ["source_version", "corner_status"],
    )
    write_csv(
        tmp_dir / "data" / "tile_configured_drv_board.csv",
        configured_drv_rows,
        fields=["group", "tile", "owner", "report_date", "check", "corner_filter", "corner"] + board_drv_types + ["source_version", "corner_status"],
    )
    risk_rows = []
    for tile, rows in score_by_tile.items():
        for item, points, reason in rows:
            risk_rows.append({"tile": tile, "score_item": item, "points": points, "reason": reason})
    write_csv(tmp_dir / "data" / "tile_risk_score.csv", risk_rows)

    # HTML outputs
    write_index_html(tmp_dir, cfg, statuses, group_rows, score_by_tile, configured_corner_rows, board_path_groups, configured_drv_rows, board_drv_types)
    for s in statuses:
        prev_timing = timing_by.get((s.tile, s.previous_version), []) if s.previous_version and s.previous_version != "-" else []
        write_tile_html(tmp_dir, cfg, s, clusters_by_tile.get(s.tile, []), timing_by.get((s.tile, s.selected_version), []), drv_by.get((s.tile, s.selected_version), []), vers_by_tile.get(s.tile, []), score_by_tile.get(s.tile, []), prev_timing_rows=prev_timing, selection=selection_by_tile.get(s.tile), representative_rows=representative_by_tile.get(s.tile, []), drv_type_rows=drv_type_by_tile.get(s.tile, []))

    # Publish current views. latest/ and daily/YYYYMMDD/ are refreshed in place;
    # snapshots/ is reserved for explicit manual archive runs.
    replace_dir(tmp_dir, latest_dir)
    replace_dir(tmp_dir, daily_dir)
    if cfg.get("output", {}).get("archive", False):
        replace_dir(tmp_dir, archive_dir)
    shutil.rmtree(tmp_dir)
    write_latest_and_history(report_root, snapshot_id, statuses, group_rows, cfg)
    return latest_dir

# ----------------------------- sample init -----------------------------

def write_sample(base: Path) -> None:
    ensure_dir(base / "config")
    ensure_dir(base / "sample_input" / "dnoc_core" / "v20260701_1500")
    ensure_dir(base / "sample_input" / "dnoc_core" / "v20260701_1830")
    ensure_dir(base / "sample_input" / "soc_bus" / "run_20260701_1600")
    (base / "config" / "tile.list").write_text("""group,group_leader,tile,owner
dnoc,Leader_DNOC,dnoc_core,张工
soc,Leader_SOC,soc_bus,王工
""", encoding="utf-8")
    cfg = DEFAULT_CONFIG.copy()
    (base / "config" / "tile_eco_dashboard.yaml").write_text("""project:
  name: Tile ECO 当前状态看板
  review_mode: closure_tracking
input:
  tile_root: sample_input
  tile_list: config/tile.list
output:
  report_root: reports
  snapshot_id: auto
  retention_mode: daily_latest
  archive: false
  auto_refresh_seconds: 600
discover:
  report_glob:
    - "**/pt.rpt"
  version_id:
    mode: parent_under_tile
    depth_from_tile: 1
""", encoding="utf-8")
    rpt1 = """pt_timing_status
check corner path_group WNS TNS NUM
hold pt_func_ffgnp0p715v0c_cworst0c_hold reg2reg -0.092 -12.20 1220
hold pt_gc_ffgnp0p715v0c_cworst0c_hold reg2reg -0.053 -3.90 320
setup pt_func_ssgnp0p675v125c_cworst125c_setup reg2rams -0.031 -1.40 94

drv_detail_summary
drv_type corner count
clk_tran pt_func_ffgnp0p715v0c_cworst0c_hold 58
max_cap pt_func_ssgnp0p675v125c_cworst125c_setup 14
non_clk pt_scan_ffgnp0p715v0c_hold 8
"""
    rpt2 = """pt_timing_status
check corner path_group WNS TNS NUM
hold pt_func_ffgnp0p715v0c_cworst0c_hold reg2reg -0.118 -18.42 1840
hold pt_gc_ffgnp0p715v0c_cworst0c_hold reg2reg -0.064 -4.80 410
setup pt_func_ssgnp0p675v125c_cworst125c_setup reg2rams -0.027 -1.22 138
hold pt_scan_ffgnp0p715v0c_hold reg2reg -0.031 -2.90 510
setup pt_func_tt0p75v85c_reg2out_setup reg2out -0.142 -24.00 42

drv_detail_summary
drv_type corner count
clk_tran pt_func_ffgnp0p715v0c_cworst0c_hold 86
clock_noise_height pt_gc_ffgnp0p715v0c_cworst0c_hold 6
max_cap pt_func_ssgnp0p675v125c_cworst125c_setup 14
non_clk pt_scan_ffgnp0p715v0c_hold 8
"""
    rpt3 = """pt_timing_status
check corner path_group WNS TNS NUM
setup pt_func_tt0p75v85c_reg2out_setup reg2out -0.220 -80.00 300
setup pt_func_ssgnp0p675v125c_reg2out_setup reg2out -0.180 -62.00 210
setup pt_func_tt0p75v85c_setup reg2rams -0.005 -0.10 16

drv_detail_summary
drv_type corner count
clk_tran pt_func_tt0p75v85c_setup 0
max_cap pt_func_tt0p75v85c_setup 6
"""
    (base / "sample_input" / "dnoc_core" / "v20260701_1500" / "pt.rpt").write_text(rpt1, encoding="utf-8")
    (base / "sample_input" / "dnoc_core" / "v20260701_1830" / "pt.rpt").write_text(rpt2, encoding="utf-8")
    (base / "sample_input" / "soc_bus" / "run_20260701_1600" / "pt.rpt").write_text(rpt3, encoding="utf-8")
    print(f"Sample written under: {base}")
    print("Run: python tile_eco_dashboard.py run --config config/tile_eco_dashboard.yaml")

# ----------------------------- Parse debug -----------------------------

def debug_parse_report_text(report_path: Path, cfg: Dict[str, Any], max_events: int = 120) -> str:
    path = Path(report_path)
    out = [f"report: {path}"]
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception as e:
        return "\n".join(out + [f"read_error: {e}"])
    out.append(f"line_count: {len(lines)}")
    section = ""
    timing_path_groups: List[str] = []
    drv_types: List[str] = []
    events = 0

    def emit(msg: str) -> None:
        nonlocal events
        if events < max_events:
            out.append(msg)
        events += 1

    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        low = stripped.lower()
        if "pt_timing_status" in low:
            section = "timing"
            timing_path_groups = []
            drv_types = []
            emit(f"L{i}: SECTION timing")
            continue
        if "drv_detail_summary" in low:
            section = "drv"
            timing_path_groups = []
            drv_types = []
            emit(f"L{i}: SECTION drv")
            continue
        if is_separator_line(stripped):
            continue
        if "|" not in stripped:
            if section:
                emit(f"L{i}: non_pipe_in_{section}: {stripped[:160]}")
            continue
        cells = split_row(stripped)
        lcells = [header_key(c) for c in cells]
        if section == "timing":
            if "target_name" in lcells:
                target_idx = lcells.index("target_name")
                after = lcells[target_idx + 1:]
                if any(x in {"wns", "tns", "num"} for x in after):
                    emit(f"L{i}: timing metric header cells={cells[:12]}")
                else:
                    timing_path_groups = [c for c in cells[target_idx + 1:] if c]
                    emit(f"L{i}: timing_path_groups: {timing_path_groups}")
                continue
            if timing_path_groups and cells and numeric_token(cells[0]) is None:
                if not any(x in {"wns", "tns", "num"} for x in lcells):
                    before = list(timing_path_groups)
                    extend_header_names(timing_path_groups, cells, {"index", "target_name", "wns", "tns", "num"})
                    if timing_path_groups != before:
                        emit(f"L{i}: timing_path_groups extended: {timing_path_groups}")
                else:
                    emit(f"L{i}: timing metric header cells={cells[:12]}")
                continue
            if timing_path_groups:
                parsed = parse_timing_table_row("debug_tile", "debug_version", stripped, i, timing_path_groups, cfg)
                emit(f"L{i}: timing data cells={len(cells)} parsed_rows={len(parsed)} first_cells={cells[:8]}")
                continue
            emit(f"L{i}: timing pipe skipped: path_groups_not_ready cells={cells[:8]}")
            continue
        if section == "drv":
            if "target_name" in lcells:
                target_idx = lcells.index("target_name")
                drv_types = [c for c in cells[target_idx + 1:] if c]
                emit(f"L{i}: drv_types: {drv_types}")
                continue
            if drv_types and cells and numeric_token(cells[0]) is None:
                before = list(drv_types)
                extend_header_names(drv_types, cells, {"index", "target_name"})
                if drv_types != before:
                    emit(f"L{i}: drv_types extended: {drv_types}")
                continue
            if drv_types:
                parsed_drv = parse_drv_table_row("debug_tile", "debug_version", stripped, i, drv_types, cfg)
                emit(f"L{i}: drv data cells={len(cells)} parsed_rows={len(parsed_drv)} first_cells={cells[:8]}")
                continue
            emit(f"L{i}: drv pipe skipped: drv_types_not_ready cells={cells[:8]}")
            continue
        emit(f"L{i}: pipe outside section cells={cells[:8]}")

    if events > max_events:
        out.append(f"... truncated {events - max_events} debug events; rerun with --max-events {events}")
    info = ReportInfo(
        tile="debug_tile",
        group="debug",
        group_leader="debug",
        owner="debug",
        version_id=path.parent.name,
        version_sort_key=path.parent.name,
        version_time="",
        report_path=str(path),
        rel_report_path=str(path),
        mtime=path.stat().st_mtime if path.exists() else 0.0,
    )
    timing, drv, summary = parse_report(info, cfg)
    out.append(f"parse_result: timing_rows={len(timing)} drv_rows={len(drv)} quality={summary.quality_status} reason={summary.quality_reason}")
    if timing:
        r = timing[0]
        out.append(f"first_timing: line={r.source_line} corner={r.corner} path_group={r.path_group} wns={fmt_float4(r.wns)} tns={fmt_float4(r.tns)} num={r.num}")
    if drv:
        d = drv[0]
        out.append(f"first_drv: line={d.source_line} corner={d.corner} drv_type={d.drv_type} count={d.count}")
    return "\n".join(out)

# ----------------------------- CLI -----------------------------

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Tile ECO Dashboard v4")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="build dashboard")
    p_run.add_argument("--config", default="config/tile_eco_dashboard.yaml")
    p_run.add_argument("--archive", action="store_true", help="also freeze this run under reports/snapshots/<timestamp>")
    p_init = sub.add_parser("init-sample", help="write sample config/input files")
    p_init.add_argument("--out", default=".")
    p_debug = sub.add_parser("debug-parse", help="print parser trace for one pt.rpt")
    p_debug.add_argument("report")
    p_debug.add_argument("--config", default="config/tile_eco_dashboard.yaml")
    p_debug.add_argument("--max-events", type=int, default=120)
    args = ap.parse_args(argv)
    if args.cmd == "init-sample":
        write_sample(Path(args.out).resolve())
        return 0
    if args.cmd == "debug-parse":
        cfg = load_config(args.config)
        print(debug_parse_report_text(Path(args.report).resolve(), cfg, args.max_events))
        return 0
    if args.cmd == "run":
        cfg = load_config(args.config)
        if args.archive:
            cfg = deep_merge(cfg, {"output": {"archive": True}})
        snap = build_dashboard(cfg)
        print(f"Generated report: {snap}")
        print(f"Open latest: {snap.parent / 'latest.html'}")
        return 0
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
