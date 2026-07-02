#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tile ECO Dashboard CLI.

The implementation is split into parse -> model -> render modules; this file keeps
the original single-file import and CLI surface stable.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, List, Dict, Any

from tile_eco_parse import *  # noqa: F401,F403
from tile_eco_model import *  # noqa: F401,F403
from tile_eco_render import *  # noqa: F401,F403
from tile_eco_model import build_dashboard_model
from tile_eco_render import render_dashboard_model


def build_dashboard(cfg: Dict[str, Any]) -> Path:
    model = build_dashboard_model(cfg)
    return render_dashboard_model(model, cfg)

def write_sample(base: Path) -> None:
    ensure_dir(base / "config")
    ensure_dir(base / "sample_input" / "dnoc_core" / "v20260701_1500")
    ensure_dir(base / "sample_input" / "dnoc_core" / "v20260701_1830")
    ensure_dir(base / "sample_input" / "soc_bus" / "run_20260701_1600")
    (base / "config" / "tile.list").write_text("""group,group_leader,tile,owner
dnoc,Leader_DNOC,dnoc_core,Owner_A
soc,Leader_SOC,soc_bus,Owner_C
""", encoding="utf-8")
    cfg = DEFAULT_CONFIG.copy()
    (base / "config" / "tile_eco_dashboard.yaml").write_text("""project:
  name: Tile ECO 当前状态看板
  review_mode: closure_tracking
input:
  tile_root: sample_input
  tile_list: config/tile.list
rules:
  file: tile_eco_rules.yaml
output:
  report_root: reports
  snapshot_id: auto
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
    (base / "config" / "tile_eco_rules.yaml").write_text(DEFAULT_RULES_YAML, encoding="utf-8")
    (base / "sample_input" / "dnoc_core" / "v20260701_1500" / "pt.rpt").write_text(rpt1, encoding="utf-8")
    (base / "sample_input" / "dnoc_core" / "v20260701_1830" / "pt.rpt").write_text(rpt2, encoding="utf-8")
    (base / "sample_input" / "soc_bus" / "run_20260701_1600" / "pt.rpt").write_text(rpt3, encoding="utf-8")
    print(f"Sample written under: {base}")
    print("Run: python tile_eco_dashboard_v4.py run --config config/tile_eco_dashboard.yaml")

# ----------------------------- CLI -----------------------------


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Tile ECO Dashboard v4")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="build dashboard")
    p_run.add_argument("--config", default="config/tile_eco_dashboard.yaml")
    p_init = sub.add_parser("init-sample", help="write sample config/input files")
    p_init.add_argument("--out", default=".")
    args = ap.parse_args(argv)
    if args.cmd == "init-sample":
        write_sample(Path(args.out).resolve())
        return 0
    if args.cmd == "run":
        cfg = load_config(args.config)
        snap = build_dashboard(cfg)
        print(f"Generated snapshot: {snap}")
        print(f"Open latest: {snap.parents[1] / 'latest.html'}")
        return 0
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
