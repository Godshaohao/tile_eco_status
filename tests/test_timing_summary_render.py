import json
import unittest
import tempfile
from pathlib import Path

import tile_eco_dashboard as dash


class TimingSummaryRenderTest(unittest.TestCase):
    def test_version_time_is_parsed_from_version_id_not_file_mtime(self):
        patterns = dash.DEFAULT_CONFIG["discover"]["version_time"]["patterns"]

        self.assertEqual(dash.parse_time_from_text("v20260701_1830", patterns), "20260701_1830")
        self.assertEqual(dash.parse_time_from_text("run_20260701_1600", patterns), "20260701_1600")

    def test_compact_report_time_uses_short_month_day(self):
        self.assertEqual(dash.compact_report_time("20260704_113835"), "7/4 11:38")
        self.assertEqual(dash.compact_report_time("20261231_235959"), "12/31 23:59")

    def test_parsed_rows_include_acceptance_and_trigger_rule_evidence(self):
        info = dash.ReportInfo(
            tile="dnoc_core",
            group="dnoc",
            group_leader="Leader_DNOC",
            owner="Owner_A",
            version_id="v20260701_1830",
            version_sort_key="202607011830",
            version_time="2026-07-01 18:30",
            report_path=str(Path("sample_input/dnoc_core/v20260701_1830/pt.rpt").resolve()),
            rel_report_path="dnoc_core/v20260701_1830/pt.rpt",
            mtime=0.0,
        )

        timing, drv, summary = dash.parse_report(info, dash.DEFAULT_CONFIG)

        self.assertTrue(any(r.acceptance == "FAIL" for r in timing))
        self.assertTrue(all(r.trigger_rule and r.trigger_rule != "-" for r in timing))
        self.assertTrue(any(r.acceptance == "FAIL" for r in drv if r.count > 0))
        self.assertTrue(all(r.trigger_rule and r.trigger_rule != "-" for r in drv))
        self.assertEqual(summary.report_time, dash.report_time_from_mtime(info.mtime))
        self.assertNotEqual(summary.report_time, info.version_time)

    def test_pipe_table_timing_and_drv_summary_parse_real_report_shape(self):
        info = dash.ReportInfo(
            tile="dnoc_core",
            group="dnoc",
            group_leader="Leader_DNOC",
            owner="Owner_A",
            version_id="v20260701_1830",
            version_sort_key="202607011830",
            version_time="2026-07-01 18:30",
            report_path=str(Path("sample_input/dnoc_core/v20260701_1830/pt.rpt").resolve()),
            rel_report_path="dnoc_core/v20260701_1830/pt.rpt",
            mtime=0.0,
        )

        timing, drv, summary = dash.parse_report(info, dash.DEFAULT_CONFIG)

        reg2reg = next(
            r for r in timing
            if r.corner == "pt_func_ffgnp0p715v0c_cbest0c_hold" and r.path_group == "reg2reg"
        )
        reg2rams = next(
            r for r in timing
            if r.corner == "pt_func_ffgnp0p715v0c_cbest0c_hold" and r.path_group == "reg2rams"
        )
        self.assertEqual(reg2reg.check_type, "hold")
        self.assertAlmostEqual(reg2reg.wns, -0.0038)
        self.assertAlmostEqual(reg2reg.tns, -0.0056)
        self.assertEqual(reg2reg.num, 3)
        self.assertAlmostEqual(reg2rams.wns, 0.0009)
        self.assertEqual(reg2rams.num, 0)

        clk_tran = next(
            d for d in drv
            if d.corner == "pt_func_ffgnp0p715v0c_cbest0c_hold" and d.drv_type == "clk_tran"
        )
        data_delta = next(
            d for d in drv
            if d.corner == "pt_func_ffgnp0p715v0c_rcworst0c_hold" and d.drv_type == "data_deltaDelay"
        )
        self.assertEqual(clk_tran.count, 86)
        self.assertEqual(clk_tran.drv_group, "clock")
        self.assertEqual(data_delta.count, 2)
        self.assertEqual(summary.quality_status, "VALID")

    def test_wrapped_table_headers_keep_all_path_groups_and_drv_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            rpt = Path(tmp) / "pt.rpt"
            rpt.write_text(
                """drv_detail_summary:
--------------------------------------------------------------------------------
| index | target_name | clk_tran | data_tran | clk_double_switch | noise_all_vio |
max_cap | max_fanout | min_period | min_pulse_width | noise_height | clock_noise_height | non_clk | Not_Annotated |
data_deltaDelay| clk_deltaDelay |
--------------------------------------------------------------------------------
| 1 | pt_func_ffgnp0p715v0c_cbest0c_hold | 0 | 0 | 0 | 0 | 7 | 0 | NA | NA | 0 | 0 | 0 | 0 | 2 | 0 |

pt_timing_status
--------------------------------------------------------------------------------
| index | target_name | reg2reg |
reg2cgate |
reg2rams | rams2reg | rep_reg2reg
| clock_gating_default |
--------------------------------------------------------------------------------
| index | target_name | WNS | TNS | NUM | WNS | TNS | NUM | WNS | TNS | NUM | WNS | TNS | NUM | WNS | TNS | NUM | WNS | TNS | NUM |
--------------------------------------------------------------------------------
| 1 | pt_func_ffgnp0p715v0c_cbest0c_hold | -0.001 | -0.002 | 1 | 0.0 | 0.0 | 0 | -0.003 | -0.004 | 5 | 0.0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 0.0 | 0.0 | 0 |
""",
                encoding="utf-8",
            )
            info = dash.ReportInfo(
                tile="dnoc_core",
                group="dnoc",
                group_leader="Leader_DNOC",
                owner="Owner_A",
                version_id="v20260701_1830",
                version_sort_key="202607011830",
                version_time="2026-07-01 18:30",
                report_path=str(rpt),
                rel_report_path="pt.rpt",
                mtime=0.0,
            )

            timing, drv, summary = dash.parse_report(info, dash.DEFAULT_CONFIG)

        self.assertEqual(summary.quality_status, "VALID")
        self.assertTrue(any(r.path_group == "reg2rams" and r.num == 5 for r in timing))
        self.assertTrue(any(r.path_group == "clock_gating_default" for r in timing))
        self.assertTrue(any(d.drv_type == "max_cap" and d.count == 7 for d in drv))
        self.assertTrue(any(d.drv_type == "data_deltaDelay" and d.count == 2 for d in drv))

    def test_pipe_headers_accept_target_name_with_space_and_na_drv_cells(self):
        with tempfile.TemporaryDirectory() as tmp:
            rpt = Path(tmp) / "pt.rpt"
            rpt.write_text(
                """drv_detail_summary:
--------------------------------------------------------------------------------
| index | target name | clk_tran | data_tran | min_period | min_pulse_width |
--------------------------------------------------------------------------------
| 1 | pt_func_ffgnp0p715v0c_cbest0c_hold | 0 | 0 | NA | NA |
| 2 | pt_func_ssgnp0p675v0c_cworst0c_t_setup | 0 | 0 | 3 | NA |

pt_timing_status
--------------------------------------------------------------------------------
| index | target name | reg2reg | reg2cgate |
--------------------------------------------------------------------------------
| index | target name | WNS | TNS | NUM | WNS | TNS | NUM |
--------------------------------------------------------------------------------
| 1 | pt_func_ffgnp0p715v0c_cbest0c_hold | 0.0037 | 0.0000 | 0 | 0.0142 | 0.0000 | 0 |
| 2 | pt_scanshift_ssgnp0p675v0c_rcworst0c_hold | -0.0000 | -0.0000 | 1 | 0.0 | 0.0 | 0 |
""",
                encoding="utf-8",
            )
            info = dash.ReportInfo(
                tile="dnoc_core",
                group="dnoc",
                group_leader="Leader_DNOC",
                owner="Owner_A",
                version_id="v20260701_1830",
                version_sort_key="202607011830",
                version_time="2026-07-01 18:30",
                report_path=str(rpt),
                rel_report_path="pt.rpt",
                mtime=0.0,
            )

            timing, drv, summary = dash.parse_report(info, dash.DEFAULT_CONFIG)
            debug_text = dash.debug_parse_report_text(rpt, dash.DEFAULT_CONFIG, max_events=40)

        self.assertEqual(summary.quality_status, "VALID")
        self.assertTrue(any(r.path_group == "reg2reg" and r.num == 1 for r in timing))
        self.assertTrue(any(r.path_group == "reg2cgate" for r in timing))
        self.assertEqual([d.count for d in drv], [3])
        self.assertIn("timing_path_groups: ['reg2reg', 'reg2cgate']", debug_text)
        self.assertIn("parse_result: timing_rows=4 drv_rows=1 quality=VALID", debug_text)

    def test_empty_wrapped_drv_table_does_not_create_fake_drv_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            rpt = Path(tmp) / "pt.rpt"
            rpt.write_text(
                """drv_detail_summary:
--------------------------------------------------------------------------------
| index | target_name | clk_tran | data_tran | clk_double_switch | noise_all_vio |
max_cap | max_fanout | min_period | min_pulse_width | noise_height | clock_noise_height | non_clk | Not_Annotated |
data_deltaDelay| clk_deltaDelay |
--------------------------------------------------------------------------------

pt_timing_status
--------------------------------------------------------------------------------
| index | target_name | reg2reg |
reg2rams |
--------------------------------------------------------------------------------
| index | target_name | WNS | TNS | NUM | WNS | TNS | NUM |
--------------------------------------------------------------------------------
| 1 | pt_func_ffgnp0p715v0c_cbest0c_hold | -0.001 | -0.002 | 1 | 0.0 | 0.0 | 0 |
""",
                encoding="utf-8",
            )
            info = dash.ReportInfo(
                tile="dnoc_core",
                group="dnoc",
                group_leader="Leader_DNOC",
                owner="Owner_A",
                version_id="v20260701_1830",
                version_sort_key="202607011830",
                version_time="2026-07-01 18:30",
                report_path=str(rpt),
                rel_report_path="pt.rpt",
                mtime=0.0,
            )

            timing, drv, summary = dash.parse_report(info, dash.DEFAULT_CONFIG)

        self.assertEqual(summary.quality_status, "VALID")
        self.assertEqual(drv, [])
        self.assertTrue(any(r.path_group == "reg2rams" for r in timing))

    def test_pipe_timing_rows_without_path_group_header_do_not_parse_index_as_wns(self):
        with tempfile.TemporaryDirectory() as tmp:
            rpt = Path(tmp) / "pt.rpt"
            rpt.write_text(
                """pt_timing_status
--------------------------------------------------------------------------------
| index | target_name | WNS | TNS | NUM |
--------------------------------------------------------------------------------
| 1 | pt_func_ffgnp0p715v0c_cbest0c_hold | -0.1234 | -1.2345 | 7 |
""",
                encoding="utf-8",
            )
            info = dash.ReportInfo(
                tile="dnoc_core",
                group="dnoc",
                group_leader="Leader_DNOC",
                owner="Owner_A",
                version_id="v20260701_1830",
                version_sort_key="202607011830",
                version_time="2026-07-01 18:30",
                report_path=str(rpt),
                rel_report_path="pt.rpt",
                mtime=0.0,
            )

            timing, drv, summary = dash.parse_report(info, dash.DEFAULT_CONFIG)

        self.assertEqual(timing, [])
        self.assertEqual(drv, [])
        self.assertEqual(summary.quality_status, "PARSE_FAIL")

    def test_skip_corners_marks_matching_rows_ignored_but_keeps_detail_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            rpt = Path(tmp) / "pt.rpt"
            rpt.write_text(
                """drv_detail_summary:
--------------------------------------------------------------------------------
| index | target_name | min_period |
--------------------------------------------------------------------------------
| 1 | pt_func_block_hold_gc | 3 |
| 2 | pt_func_block_hold | 0 |

pt_timing_status
--------------------------------------------------------------------------------
| index | target_name | reg2reg |
--------------------------------------------------------------------------------
| index | target_name | WNS | TNS | NUM |
--------------------------------------------------------------------------------
| 1 | pt_func_block_hold_gc | -0.1000 | -1.0000 | 10 |
| 2 | pt_func_block_hold | 0.0000 | 0.0000 | 0 |
""",
                encoding="utf-8",
            )
            cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
                "policy": {
                    "skip_corners": {
                        "enabled": True,
                        "patterns": ["*_gc"],
                    }
                }
            })
            info = dash.ReportInfo(
                tile="dnoc_core",
                group="dnoc",
                group_leader="Leader_DNOC",
                owner="Owner_A",
                version_id="v20260701_1830",
                version_sort_key="202607011830",
                version_time="2026-07-01 18:30",
                report_path=str(rpt),
                rel_report_path="pt.rpt",
                mtime=0.0,
            )

            timing, drv, summary = dash.parse_report(info, cfg)

        self.assertEqual(summary.quality_status, "VALID")
        self.assertEqual([r.corner for r in timing], ["pt_func_block_hold_gc", "pt_func_block_hold"])
        self.assertEqual([r.policy_status for r in timing], ["IGNORED_BY_POLICY", "ACTIVE"])
        self.assertEqual([d.corner for d in drv], ["pt_func_block_hold_gc"])
        self.assertEqual([d.policy_status for d in drv], ["IGNORED_BY_POLICY"])

        decision_timing = dash.decision_timing_rows(timing)
        decision_drv = dash.decision_drv_rows(drv)
        clusters = dash.aggregate_issues("dnoc_core", "v20260701_1830", decision_timing, [])
        score, priority, signoff, _score_rows, primary = dash.risk_and_priority("VALID", clusters, decision_drv, cfg)

        self.assertEqual(clusters, [])
        self.assertEqual(score, 0)
        self.assertEqual(priority, "OK")
        self.assertEqual(signoff, "CLEAN")
        self.assertEqual(primary, "当前 policy 下 clean")

    def test_choose_rep_prefers_worse_wns_then_tns_before_num(self):
        rows = [
            dash.TimingRow("dnoc_core", "v1", "pt_func_many_setup", "func", "internal", "setup", "reg2reg", -0.0500, -50.0000, 5000, "RED", 1, "many shallow"),
            dash.TimingRow("dnoc_core", "v1", "pt_func_deep_setup", "func", "internal", "setup", "reg2reg", -0.2000, -2.0000, 5, "RED", 2, "deep"),
        ]

        self.assertEqual(dash.choose_rep(rows).corner, "pt_func_deep_setup")

        equal_wns_rows = [
            dash.TimingRow("dnoc_core", "v1", "pt_func_many_setup", "func", "internal", "setup", "reg2reg", -0.1000, -1.0000, 5000, "RED", 3, "many"),
            dash.TimingRow("dnoc_core", "v1", "pt_func_tns_setup", "func", "internal", "setup", "reg2reg", -0.1000, -20.0000, 5, "RED", 4, "worse tns"),
        ]
        self.assertEqual(dash.choose_rep(equal_wns_rows).corner, "pt_func_tns_setup")

    def test_representative_corner_prefers_worse_wns_before_num(self):
        rows = [
            dash.TimingRow("dnoc_core", "v1", "pt_func_many_setup", "func", "internal", "setup", "reg2reg", -0.0500, -50.0000, 5000, "RED", 1, "many shallow"),
            dash.TimingRow("dnoc_core", "v1", "pt_func_deep_setup", "func", "internal", "setup", "reg2rams", -0.2000, -2.0000, 5, "RED", 2, "deep"),
        ]

        representative = dash.select_representative_corner("dnoc_core", "v1", "setup", rows, [], dash.DEFAULT_CONFIG)

        self.assertEqual(representative.corner, "pt_func_deep_setup")
        self.assertEqual(representative.select_reason, "auto: severity > WNS > TNS > NUM")

    def test_primary_issue_cluster_prefers_worse_wns_before_breadth(self):
        rows = [
            dash.TimingRow("dnoc_core", "v1", "pt_scan_many_a_setup", "scan", "internal", "setup", "reg2rams", -0.0500, -50.0000, 5000, "RED", 1, "many a"),
            dash.TimingRow("dnoc_core", "v1", "pt_scan_many_b_setup", "scan", "internal", "setup", "reg2rams", -0.0400, -40.0000, 4000, "RED", 2, "many b"),
            dash.TimingRow("dnoc_core", "v1", "pt_func_deep_setup", "func", "internal", "setup", "reg2reg", -0.2000, -2.0000, 5, "RED", 3, "deep"),
        ]

        clusters = dash.aggregate_issues("dnoc_core", "v1", rows, [])

        self.assertEqual(clusters[0].issue_key, "internal/func/setup/reg2reg")
        self.assertEqual(clusters[0].worst_wns, -0.2000)

    def test_configured_worst_corner_prefers_worse_wns_before_num_and_path_groups(self):
        rows = [
            dash.TimingRow("dnoc_core", "v1", "pt_func_many_setup", "func", "internal", "setup", "reg2reg", -0.0500, -50.0000, 5000, "RED", 1, "many reg2reg"),
            dash.TimingRow("dnoc_core", "v1", "pt_func_many_setup", "func", "internal", "setup", "reg2rams", -0.0400, -40.0000, 4000, "RED", 2, "many reg2rams"),
            dash.TimingRow("dnoc_core", "v1", "pt_func_deep_setup", "func", "internal", "setup", "reg2reg", -0.2000, -2.0000, 5, "RED", 3, "deep"),
        ]

        self.assertEqual(dash.choose_worst_corner(rows), "pt_func_deep_setup")

    def test_tile_detail_keeps_policy_ignored_rows_with_filterable_badge(self):
        timing_rows = [
            dash.TimingRow("dnoc_core", "v2", "pt_func_block_gc", "gc", "internal", "hold", "reg2reg", -0.1000, -1.0000, 10, "ORANGE", 12, "raw gc", policy_status="IGNORED_BY_POLICY"),
            dash.TimingRow("dnoc_core", "v2", "pt_func_block_hold", "func", "internal", "hold", "reg2reg", 0.0000, 0.0000, 0, "GREEN", 13, "raw func"),
        ]
        drv_rows = [
            dash.DrvRow("dnoc_core", "v2", "pt_func_block_gc", "gc", "clock", "min_period", 3, "YELLOW", 4, "raw drv", policy_status="IGNORED_BY_POLICY"),
        ]
        status = dash.TileStatus(
            group="dnoc",
            group_leader="Leader_DNOC",
            tile="dnoc_core",
            owner="Owner_A",
            data="VALID",
            priority="OK",
            risk_score=0,
            risk_level="GREEN",
            signoff="CLEAN",
            delta="持平",
            primary_issue="当前 policy 下 clean",
            issue_count=0,
            corner_distribution="FUNC GREEN | SCAN GREEN | GC GREEN",
            drv_focus="DRV OK",
            selected_version="v2",
            previous_version="-",
            report_path="sample_input/dnoc_core/v2/pt.rpt",
            detail_href="tile/dnoc_core.html",
        )
        version = dash.VersionSummary(
            tile="dnoc_core",
            group="dnoc",
            group_leader="Leader_DNOC",
            owner="Owner_A",
            version="v2",
            version_sort_key="v2",
            report_path="sample_input/dnoc_core/v2/pt.rpt",
            quality_status="VALID",
            quality_reason="OK",
            corner_count=2,
            timing_rows=2,
            drv_rows=1,
            worst_wns=-0.1000,
            worst_tns=-1.0000,
            max_num=10,
            fail_corner_count=1,
            red_row_count=0,
            orange_row_count=1,
        )

        with tempfile.TemporaryDirectory() as tmp:
            snapshot_dir = Path(tmp) / "latest"
            dash.write_tile_html(snapshot_dir, dash.DEFAULT_CONFIG, status, [], timing_rows, drv_rows, [version], [])
            html = (snapshot_dir / "tile" / "dnoc_core.html").read_text(encoding="utf-8")

        self.assertIn("策略", html)
        self.assertIn("IGNORED_BY_POLICY", html)
        self.assertIn("全部策略", html)
        self.assertIn("参与评分", html)
        self.assertIn("被忽略", html)
        self.assertIn("data-policy='IGNORED_BY_POLICY'", html)

    def test_gc_classification_requires_gc_suffix_or_separator(self):
        self.assertEqual(dash.classify_corner("pt_func_block_gc", dash.DEFAULT_CONFIG), "gc")
        self.assertEqual(dash.classify_corner("pt_func_block_gc_hold", dash.DEFAULT_CONFIG), "gc")
        self.assertEqual(dash.classify_corner("pt_func_agc_ctrl_hold", dash.DEFAULT_CONFIG), "func")

    def test_skip_corners_can_ignore_gc_corner_class_without_suffix_name(self):
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "policy": {
                "skip_corners": {
                    "enabled": True,
                    "patterns": [],
                    "corner_classes": ["gc"],
                }
            }
        })
        info = dash.ReportInfo(
            tile="dnoc_core",
            group="dnoc",
            group_leader="Leader_DNOC",
            owner="Owner_A",
            version_id="v20260701_1830",
            version_sort_key="202607011830",
            version_time="2026-07-01 18:30",
            report_path=str(Path("sample_input/dnoc_core/v20260701_1830/pt.rpt").resolve()),
            rel_report_path="dnoc_core/v20260701_1830/pt.rpt",
            mtime=0.0,
        )

        timing, drv, summary = dash.parse_report(info, cfg)
        gc_rows = [r for r in timing if r.corner_class == "gc"]
        decision_rows = dash.decision_timing_rows(timing)

        self.assertEqual(summary.quality_status, "VALID")
        self.assertTrue(gc_rows)
        self.assertTrue(all(r.policy_status == "IGNORED_BY_POLICY" for r in gc_rows))
        self.assertTrue(all(r.corner_class != "gc" for r in decision_rows))
        self.assertTrue(all(d.policy_status == "IGNORED_BY_POLICY" for d in drv if d.corner_class == "gc"))

    def test_skip_corners_allows_empty_yaml_patterns(self):
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "policy": {
                "skip_corners": {
                    "enabled": True,
                    "patterns": None,
                    "corner_classes": ["gc"],
                }
            }
        })

        self.assertEqual(dash.corner_policy_status("pt_gc_ff_hold", "gc", cfg), "IGNORED_BY_POLICY")
        self.assertEqual(dash.corner_policy_status("pt_func_ff_hold", "func", cfg), "ACTIVE")

    def test_group_board_deduplicates_group_leader_names(self):
        statuses = [
            dash.TileStatus("dnoc", "Leader_A", "tile_a", "Owner_A", "VALID", "P1", 70, "ORANGE", "BLOCKING", "持平", "issue_a", 1, "FUNC RED 1", "DRV OK", "v2", "v1", "a/pt.rpt", "tile/tile_a.html"),
            dash.TileStatus("dnoc", "Leader_A", "tile_b", "Owner_B", "VALID", "P2", 50, "YELLOW", "NOT_CLEAN", "持平", "issue_b", 1, "FUNC RED 1", "DRV OK", "v2", "v1", "b/pt.rpt", "tile/tile_b.html"),
            dash.TileStatus("dnoc", "Leader_B", "tile_c", "Owner_C", "VALID", "OK", 0, "GREEN", "CLEAN", "持平", "clean", 0, "FUNC GREEN", "DRV OK", "v2", "v1", "c/pt.rpt", "tile/tile_c.html"),
        ]

        rows = dash.build_group_rows(statuses)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["group_leader"], "Leader_A, Leader_B")
        self.assertEqual(rows[0]["tile_count"], 3)

    def test_full_dashboard_exports_v3_audit_csvs_and_detail_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
                "input": {
                    "tile_root": "sample_input",
                    "tile_list": "config/tile.list",
                },
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_v3_absorb",
                    "auto_refresh_seconds": 0,
                },
                "selection": {
                    "manual_override": {
                        "dnoc_core": "v20260701_1500"
                    }
                },
                "representative_corners": {
                    "manual_override": {
                        "dnoc_core": {
                            "hold": "pt_gc_ffgnp0p715v0c_cworst0c_hold"
                        }
                    }
                },
            })

            snapshot_dir = dash.build_dashboard(cfg)
            data_dir = snapshot_dir / "data"
            detail = (snapshot_dir / "tile" / "dnoc_core.html").read_text(encoding="utf-8")
            selection_csv = (data_dir / "tile_current_selection.csv").read_text(encoding="utf-8")
            delta_csv = (data_dir / "tile_delta_summary.csv").read_text(encoding="utf-8")
            rep_csv = (data_dir / "tile_representative_corner.csv").read_text(encoding="utf-8")
            drv_csv = (data_dir / "tile_drv_type_summary.csv").read_text(encoding="utf-8")

        self.assertIn("manual_override", selection_csv)
        self.assertIn("v20260701_1500", selection_csv)
        self.assertIn("representative_setup_delta", delta_csv)
        self.assertIn("drv_clock_delta_count", delta_csv)
        self.assertIn("Setup/Hold 代表 Corner", detail)
        self.assertIn("manual_override", rep_csv)
        self.assertIn("Clock DRV 汇总", detail)
        self.assertIn("完整 DRV 汇总", detail)
        self.assertIn("clk_tran", drv_csv)
        self.assertIn("判定", detail)

    def test_tile_detail_keeps_ptrpt_like_tables_as_primary_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
                "input": {
                    "tile_root": "sample_input",
                    "tile_list": "config/tile.list",
                },
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_detail_owner_view",
                    "auto_refresh_seconds": 0,
                },
            })

            snapshot_dir = dash.build_dashboard(cfg)
            detail = (snapshot_dir / "tile" / "dnoc_core.html").read_text(encoding="utf-8")

        self.assertIn("轻 Summary", detail)
        self.assertIn("版本选择原因", detail)
        self.assertIn("最新 VALID 版本", detail)
        self.assertIn("提炼信息", detail)
        self.assertIn("问题簇", detail)
        self.assertIn("策略 / 排序分", detail)
        self.assertIn("pt_timing_status 原表增强", detail)
        self.assertIn("drv_detail_summary 原表增强", detail)
        self.assertIn('id="timingMatrixTable"', detail)
        self.assertIn('id="clockDrvMatrixTable"', detail)
        self.assertIn('id="otherDrvMatrixTable"', detail)
        self.assertIn("<th>Corner</th><th>reg2reg</th><th>reg2cgate</th><th>reg2rams</th>", detail)
        self.assertIn("Clock DRV</div>", detail)
        self.assertIn("<th>Corner</th><th>clk_tran</th>", detail)
        self.assertIn("其他 DRV</div>", detail)
        self.assertIn("<th>Corner</th><th>data_tran", detail)
        self.assertIn("pt_func_tt0p75v85c_reg2out_setup", detail)
        self.assertIn('<span class="metric-number metric-yellow">-0.0020</span>', detail)
        self.assertIn('<span class="metric-number metric-yellow">-0.0010</span>', detail)
        self.assertIn('<span class="metric-number metric-yellow">1</span>', detail)
        self.assertIn("86", detail)
        self.assertIn('<option value="ACTIVE" selected>参与评分</option>', detail)
        self.assertIn('<option value="IGNORED_BY_POLICY">被忽略</option>', detail)
        self.assertIn('<option value="ISSUE" selected>只看问题</option>', detail)
        self.assertIn("filterTimingMatrix();", detail)
        self.assertIn("filterDrvMatrix();", detail)
        self.assertIn("<summary>5. 原始行证据</summary>", detail)
        self.assertIn("<summary>6. 版本与审计</summary>", detail)
        self.assertNotIn("Issue Cluster / Policy / Risk 辅助信息", detail)
        self.assertNotIn("原始明细 / 审计证据", detail)
        self.assertNotIn("版本 / 排序分 / 审计", detail)
        self.assertNotIn("排序分明细", detail)
        self.assertNotIn("处理建议", detail)
        self.assertNotIn("主阻塞项", detail)
        self.assertNotIn("证据入口", detail)
        self.assertNotIn("<details open><summary>6.", detail)
        self.assertNotIn("Primary issue", detail)
        self.assertNotIn(">Primary Issue<", detail)
        self.assertNotIn(">Issue Count<", detail)
        self.assertNotIn(">Acceptance<", detail)
        self.assertNotIn(">Rule Hit<", detail)

    def test_dashboard_selects_latest_version_from_version_id_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
                "input": {
                    "tile_root": "sample_input",
                    "tile_list": "config/tile.list",
                },
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_latest_selection",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            current_status = (report_dir / "data" / "tile_current_status.csv").read_text(encoding="utf-8")
            selection = (report_dir / "data" / "tile_current_selection.csv").read_text(encoding="utf-8")

        self.assertIn("dnoc_core,张工,VALID,P1", current_status)
        self.assertIn("v20260701_1830,v20260701_1500", current_status)
        self.assertIn("dnoc_core,v20260701_1830,20260701_1830", selection)

    def test_default_sample_dashboard_includes_dpc_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
                "input": {
                    "tile_root": "sample_input",
                    "tile_list": "config/tile.list",
                },
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_dpc_group",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            group_csv = (report_dir / "data" / "tile_group_summary.csv").read_text(encoding="utf-8")
            current_status = (report_dir / "data" / "tile_current_status.csv").read_text(encoding="utf-8")
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn("dpc,Leader_DPC,2", group_csv)
        self.assertIn("dpc_ctrl,陈工,VALID,OK", current_status)
        self.assertIn('<option value="dpc">dpc</option>', index_html)
        self.assertIn('href="tile/dpc_ctrl.html"><b>dpc_ctrl</b></a>', index_html)

    def test_default_sample_dashboard_has_multiple_tiles_per_configured_board_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.load_config("config/tile_eco_dashboard.yaml"), {
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_more_tiles",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            group_csv = (report_dir / "data" / "tile_group_summary.csv").read_text(encoding="utf-8")
            board_csv = (report_dir / "data" / "tile_configured_corner_board.csv").read_text(encoding="utf-8")
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn("dnoc,Leader_DNOC,2", group_csv)
        self.assertIn("dpc,Leader_DPC,2", group_csv)
        self.assertIn("soc,Leader_SOC,2", group_csv)
        self.assertIn("dnoc_dma", board_csv)
        self.assertIn("dpc_mem", board_csv)
        self.assertIn("soc_l3", board_csv)
        self.assertGreaterEqual(index_html.count('data-group="dnoc"'), 2)
        self.assertGreaterEqual(index_html.count('data-group="dpc"'), 2)
        self.assertGreaterEqual(index_html.count('data-group="soc"'), 2)

    def test_configured_corner_board_uses_group_rules_and_path_group_matrix(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
                "input": {
                    "tile_root": "sample_input",
                    "tile_list": "config/tile.list",
                },
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_configured_corner_board",
                    "auto_refresh_seconds": 0,
                },
                "representative_corners": {
                    "group_rules": {
                        "dnoc": {"setup": {"label": "tt75 setup", "include": ["*tt0p75v85c*setup*"]}},
                        "dpc": {"setup": {"label": "tt75 setup", "include": ["*tt0p75v85c*setup*"]}},
                        "soc": {"setup": {"label": "ss675 setup", "include": ["*ssgnp0p675*setup*"]}},
                    }
                },
            })

            report_dir = dash.build_dashboard(cfg)
            board_csv = (report_dir / "data" / "tile_configured_corner_board.csv").read_text(encoding="utf-8")
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn("指定 Corner 时序表", index_html)
        self.assertIn('id="ccGroup"', index_html)
        self.assertIn('id="ccSeverity"', index_html)
        self.assertIn('id="ccSearch"', index_html)
        self.assertIn("filterConfiguredCorner", index_html)
        self.assertIn('data-group="soc"', index_html)
        self.assertIn('data-severity="RED"', index_html)
        self.assertIn("<th>reg2reg</th>", index_html)
        self.assertIn("<th>rep_reg2reg</th>", index_html)
        self.assertIn("<th>Corner</th>", index_html)
        self.assertNotIn("<th>Corner Rule</th>", index_html)
        self.assertIn('class="metric-number metric-red"', index_html)
        self.assertIn('class="metric-number metric-green"', index_html)
        self.assertIn(".metric-number{font-weight:900}", index_html)
        self.assertIn(".metric-red{color:#e11d48}", index_html)
        self.assertIn(".metric-orange{color:#ea580c}", index_html)
        self.assertIn(".metric-yellow{color:#d97706}", index_html)
        self.assertIn(".metric-green{color:#16a34a}", index_html)
        self.assertNotIn('class="mono timing-cell timing-red"', index_html)
        self.assertNotIn("timing-red{color:#991b1b;background", index_html)
        self.assertNotIn("timing-green{color:#166534;background", index_html)
        self.assertIn("group,tile,owner,report_date,check,corner_filter,corner", board_csv.splitlines()[0])
        self.assertIn("<th>日期</th>", index_html)
        self.assertIn("dpc,dpc_ctrl,陈工,", board_csv)
        self.assertIn(",setup,*tt0p75v85c*setup*,pt_func_tt0p75v85c_setup", board_csv)
        self.assertIn("soc,soc_bus,王工,", board_csv)
        self.assertIn(",setup,*ssgnp0p675*setup*,pt_func_ssgnp0p675v125c_reg2out_setup", board_csv)
        self.assertNotIn("corner_rule", board_csv.splitlines()[0])
        self.assertNotIn("corner-label", index_html)
        self.assertIn('<option value="*tt0p75v85c*setup*">*tt0p75v85c*setup*</option>', index_html)
        self.assertIn('<option value="*ssgnp0p675*setup*">*ssgnp0p675*setup*</option>', index_html)
        self.assertIn('<span class="metric-number metric-red">-0.1800</span>', index_html)
        self.assertIn('<span class="metric-number metric-red">-62.0000</span>', index_html)
        self.assertIn('<span class="metric-number metric-red">210</span>', index_html)
        self.assertNotIn("Worst Path Group", index_html)
        self.assertNotIn("Policy</th><th>Detail", index_html)

    def test_configured_corner_board_defaults_to_worst_reg2reg_first_and_exports_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.load_config("config/tile_eco_dashboard.yaml"), {
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_configured_corner_sort_export",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            board_csv = (report_dir / "data" / "tile_configured_corner_board.csv").read_text(encoding="utf-8")
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        rows = board_csv.splitlines()[1:]
        self.assertGreaterEqual(len(rows), 6)
        self.assertTrue(rows[0].startswith("dnoc,dnoc_dma,李工,"))
        self.assertIn("dnoc,dnoc_core,张工,", board_csv)
        self.assertIn(",hold,*ffgnp0p715v0c*hold*,pt_func_ffgnp0p715v0c", board_csv)
        self.assertIn("soc,soc_bus,王工,", board_csv)
        self.assertIn("soc,soc_l3,赵工,", board_csv)
        self.assertIn('href="data/tile_configured_corner_board.csv"', index_html)
        self.assertIn('download="tile_configured_corner_board.csv"', index_html)
        self.assertIn("导出全部 CSV", index_html)
        self.assertIn("导出当前筛选", index_html)
        self.assertIn("exportFilteredTableCsv('configuredCornerTable'", index_html)

    def test_configured_corner_board_defaults_to_all_worst_and_falls_back_to_previous_configured_corner(self):
        statuses = [
            dash.TileStatus(
                group="dnoc",
                group_leader="Leader_DNOC",
                tile="dnoc_core",
                owner="Owner_A",
                data="VALID",
                priority="P1",
                risk_score=80,
                risk_level="RED",
                signoff="BLOCKING",
                delta="无对比",
                primary_issue="test",
                issue_count=1,
                corner_distribution="-",
                drv_focus="-",
                selected_version="v2",
                previous_version="-",
                report_path="pt.rpt",
                detail_href="tile/dnoc_core.html",
            )
        ]
        timing_by = {
            ("dnoc_core", "v1"): [
                dash.TimingRow("dnoc_core", "v1", "pt_func_expected_setup", "func", "internal", "setup", "reg2reg", -0.0500, -3.0, 5, "YELLOW", 1, "expected old"),
            ],
            ("dnoc_core", "v2"): [
                dash.TimingRow("dnoc_core", "v2", "pt_func_current_green_setup", "func", "internal", "setup", "reg2reg", 0.0100, 0.0, 0, "GREEN", 1, "green"),
                dash.TimingRow("dnoc_core", "v2", "pt_func_current_worst_setup", "func", "internal", "setup", "reg2reg", -0.2000, -10.0, 99, "RED", 2, "worst"),
            ],
        }
        versions_by_tile = {
            "dnoc_core": [
                dash.VersionSummary("dnoc_core", "dnoc", "Leader_DNOC", "Owner_A", "v1", "1", "old.rpt", "VALID", "OK", 1, 1, 0, -0.0500, -3.0, 5, 1, 0, 0),
                dash.VersionSummary("dnoc_core", "dnoc", "Leader_DNOC", "Owner_A", "v2", "2", "new.rpt", "VALID", "OK", 2, 2, 0, -0.2000, -10.0, 99, 1, 1, 0),
            ],
        }
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "representative_corners": {
                "board_path_groups": ["reg2reg"],
                "group_rules": {
                    "dnoc": {
                        "setup": {
                            "label": "tt75 setup",
                            "include": ["*expected_setup"],
                        }
                    }
                },
            }
        })

        rows = dash.build_configured_corner_board_rows(statuses, timing_by, cfg, versions_by_tile)

        all_row = next(row for row in rows if row["corner_filter"] == "__all__")
        self.assertEqual(all_row["corner"], "pt_func_current_worst_setup")
        self.assertEqual(all_row["corner_status"], "CURRENT")
        self.assertEqual(all_row["source_version"], "v2")
        self.assertEqual(all_row["reg2reg"], "-0.2000 / -10.0000 / 99")

        configured_row = next(row for row in rows if row["corner_filter"] == "*expected_setup")
        self.assertEqual(configured_row["corner"], "pt_func_expected_setup")
        self.assertEqual(configured_row["corner_status"], "FALLBACK_PREVIOUS")
        self.assertEqual(configured_row["source_version"], "v1")
        self.assertEqual(configured_row["reg2reg"], "-0.0500 / -3.0000 / 5")

    def test_configured_corner_board_renders_fallback_and_missing_with_source_after_metrics(self):
        statuses = [
            dash.TileStatus("dnoc", "Leader_DNOC", "dnoc_core", "Owner_A", "VALID", "P1", 80, "RED", "BLOCKING", "无对比", "test", 1, "-", "-", "v2", "-", "pt.rpt", "tile/dnoc_core.html"),
            dash.TileStatus("dnoc", "Leader_DNOC", "dnoc_aux", "Owner_B", "VALID", "P2", 50, "YELLOW", "NOT_CLEAN", "无对比", "test", 1, "-", "-", "v2", "-", "pt.rpt", "tile/dnoc_aux.html"),
        ]
        timing_by = {
            ("dnoc_core", "v1"): [
                dash.TimingRow("dnoc_core", "v1", "pt_func_expected_setup", "func", "internal", "setup", "reg2reg", -0.0500, -3.0, 5, "YELLOW", 1, "expected old"),
                dash.TimingRow("dnoc_core", "v1", "pt_func_expected_setup", "func", "internal", "setup", "rep_reg2reg", -0.0600, -4.0, 6, "YELLOW", 2, "expected old"),
            ],
            ("dnoc_core", "v2"): [
                dash.TimingRow("dnoc_core", "v2", "pt_func_current_worst_setup", "func", "internal", "setup", "reg2reg", -0.2000, -10.0, 99, "RED", 3, "worst"),
            ],
            ("dnoc_aux", "v2"): [
                dash.TimingRow("dnoc_aux", "v2", "pt_func_other_setup", "func", "internal", "setup", "reg2reg", -0.0100, -1.0, 1, "YELLOW", 4, "other"),
            ],
        }
        versions_by_tile = {
            "dnoc_core": [
                dash.VersionSummary("dnoc_core", "dnoc", "Leader_DNOC", "Owner_A", "v1", "1", "old.rpt", "VALID", "OK", 1, 2, 0, -0.0600, -4.0, 6, 1, 0, 0, "20260701_173000"),
                dash.VersionSummary("dnoc_core", "dnoc", "Leader_DNOC", "Owner_A", "v2", "2", "new.rpt", "VALID", "OK", 1, 1, 0, -0.2000, -10.0, 99, 1, 1, 0, "20260702_183000"),
            ],
            "dnoc_aux": [
                dash.VersionSummary("dnoc_aux", "dnoc", "Leader_DNOC", "Owner_B", "v2", "2", "aux.rpt", "VALID", "OK", 1, 1, 0, -0.0100, -1.0, 1, 1, 0, 0, "20260702_190000"),
            ],
        }
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "output": {"auto_refresh_seconds": 0},
            "representative_corners": {
                "board_path_groups": ["reg2reg", "rep_reg2reg"],
                "group_rules": {
                    "dnoc": {
                        "setup": {
                            "label": "tt75 setup",
                            "include": ["*expected_setup"],
                        }
                    }
                },
            },
        })

        rows = dash.build_configured_corner_board_rows(statuses, timing_by, cfg, versions_by_tile)
        fallback_row = next(row for row in rows if row["tile"] == "dnoc_core" and row["corner_filter"] == "*expected_setup")
        missing_row = next(row for row in rows if row["tile"] == "dnoc_aux" and row["corner_filter"] == "*expected_setup")

        self.assertEqual(fallback_row["corner_status"], "FALLBACK_PREVIOUS")
        self.assertEqual(fallback_row["source_version"], "v1")
        self.assertEqual(fallback_row["report_date"], "7/1 17:30")
        self.assertEqual(fallback_row["report_time_sort"], "20260701_173000")
        self.assertEqual(missing_row["corner"], "MISSING_RULE_CORNER")
        self.assertEqual(missing_row["corner_status"], "MISSING")

        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp)
            dash.write_index_html(report_dir, cfg, statuses, [], {}, rows, ["reg2reg", "rep_reg2reg"], [], [])
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn("<th>Corner</th><th>reg2reg</th><th>rep_reg2reg</th><th>版本</th><th>来源</th>", index_html)
        self.assertIn("<td class='mono' data-sort='20260701_173000'>7/1 17:30</td>", index_html)
        self.assertIn("cell.dataset.sort", index_html)
        self.assertIn("FALLBACK_PREVIOUS", index_html)
        self.assertIn("MISSING_RULE_CORNER", index_html)

    def test_configured_corner_filter_comes_from_configured_include_not_label(self):
        statuses = [
            dash.TileStatus("dnoc", "Leader_DNOC", "dnoc_core", "Owner_A", "VALID", "P1", 80, "RED", "BLOCKING", "无对比", "test", 1, "-", "-", "v1", "-", "pt.rpt", "tile/dnoc_core.html"),
        ]
        timing_by = {
            ("dnoc_core", "v1"): [
                dash.TimingRow("dnoc_core", "v1", "pt_func_custom_corner_setup", "func", "internal", "setup", "reg2reg", -0.0100, -1.0, 1, "YELLOW", 1, "custom"),
            ],
        }
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "output": {"auto_refresh_seconds": 0},
            "representative_corners": {
                "board_path_groups": ["reg2reg"],
                "group_rules": {
                    "dnoc": {
                        "setup": {
                            "label": "old hard label",
                            "include": ["*custom_corner_setup*"],
                        }
                    }
                },
            },
        })

        rows = dash.build_configured_corner_board_rows(statuses, timing_by, cfg)
        configured_row = next(row for row in rows if row["corner_filter"] == "*custom_corner_setup*")
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp)
            dash.write_index_html(report_dir, cfg, statuses, [], {}, rows, ["reg2reg"], [], [])
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertEqual(configured_row["corner_filter"], "*custom_corner_setup*")
        self.assertIn('<option value="__all__" selected>全部 Corner 最差</option>', index_html)
        self.assertIn('<option value="__func__">func 最差</option>', index_html)
        self.assertIn('<option value="__scanshift__">scanshift 最差</option>', index_html)
        self.assertIn('<option value="__scancapture__">scancapture 最差</option>', index_html)
        self.assertIn('<option value="__gc__">GC 最差</option>', index_html)
        self.assertIn('data-corner-filter="*custom_corner_setup*"', index_html)
        self.assertIn('<option value="*custom_corner_setup*">*custom_corner_setup*</option>', index_html)
        self.assertNotIn('<option value="old hard label">old hard label</option>', index_html)

    def test_configured_corner_board_adds_builtin_scope_worst_rows(self):
        statuses = [
            dash.TileStatus("soc", "Leader_SOC", "soc_bus", "Owner_C", "VALID", "P1", 80, "RED", "BLOCKING", "无对比", "test", 1, "-", "-", "v1", "-", "pt.rpt", "tile/soc_bus.html"),
        ]
        timing_by = {
            ("soc_bus", "v1"): [
                dash.TimingRow("soc_bus", "v1", "pt_func_clean_setup", "func", "internal", "setup", "reg2reg", 0.0100, 0.0, 0, "GREEN", 1, "func clean"),
                dash.TimingRow("soc_bus", "v1", "pt_func_bad_setup", "func", "internal", "setup", "reg2reg", -0.0700, -7.0, 70, "RED", 2, "func bad"),
                dash.TimingRow("soc_bus", "v1", "pt_scanshift_ssgnp0p675v0c_setup", "scan", "internal", "setup", "reg2reg", -0.0300, -3.0, 30, "ORANGE", 3, "shift"),
                dash.TimingRow("soc_bus", "v1", "pt_scancapture_ssgnp0p675v0c_setup", "scan", "internal", "setup", "reg2reg", -0.0500, -5.0, 50, "RED", 4, "capture"),
                dash.TimingRow("soc_bus", "v1", "pt_func_ssgnp0p675v0c_setup_gc", "gc", "internal", "setup", "reg2reg", -0.0900, -9.0, 90, "RED", 5, "gc ignored", policy_status="IGNORED_BY_POLICY"),
            ],
        }
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "representative_corners": {
                "board_path_groups": ["reg2reg"],
                "group_rules": {"soc": {"setup": {"include": []}}},
            },
        })

        rows = dash.build_configured_corner_board_rows(statuses, timing_by, cfg)
        by_filter = {row["corner_filter"]: row for row in rows}

        self.assertEqual(by_filter["__all__"]["corner"], "pt_func_bad_setup")
        self.assertEqual(by_filter["__func__"]["corner"], "pt_func_bad_setup")
        self.assertEqual(by_filter["__scanshift__"]["corner"], "pt_scanshift_ssgnp0p675v0c_setup")
        self.assertEqual(by_filter["__scancapture__"]["corner"], "pt_scancapture_ssgnp0p675v0c_setup")
        self.assertEqual(by_filter["__gc__"]["corner"], "pt_func_ssgnp0p675v0c_setup_gc")
        self.assertNotEqual(by_filter["__all__"]["corner"], by_filter["__gc__"]["corner"])
        self.assertEqual(by_filter["__scanshift__"]["corner_status"], "CURRENT")

        drv_by = {
            ("soc_bus", "v1"): [
                dash.DrvRow("soc_bus", "v1", "pt_func_ssgnp0p675v0c_setup_gc", "gc", "other", "max_cap", 7, "YELLOW", 6, "gc drv ignored", policy_status="IGNORED_BY_POLICY"),
            ],
        }
        drv_rows = dash.build_configured_drv_board_rows(rows, statuses, drv_by, cfg)
        gc_drv_row = next(row for row in drv_rows if row["corner_filter"] == "__gc__")
        self.assertEqual(gc_drv_row["max_cap"], 7)

    def test_configured_corner_include_accepts_space_separated_corners_without_label(self):
        statuses = [
            dash.TileStatus("soc", "Leader_SOC", "soc_bus", "Owner_C", "VALID", "P1", 80, "RED", "BLOCKING", "无对比", "test", 1, "-", "-", "v1", "-", "pt.rpt", "tile/soc_bus.html"),
        ]
        timing_by = {
            ("soc_bus", "v1"): [
                dash.TimingRow("soc_bus", "v1", "pt_func_ssgnp0p675v0c_cworst0c_t_setup", "func", "internal", "setup", "reg2reg", -0.0200, -2.0, 2, "YELLOW", 1, "first"),
                dash.TimingRow("soc_bus", "v1", "pt_func_ssgnp0p675v125c_cworst125c_t_setup", "func", "internal", "setup", "reg2reg", -0.1200, -12.0, 12, "RED", 2, "second"),
                dash.TimingRow("soc_bus", "v1", "pt_func_ffgnp0p935v0c_cbest0c_hold", "func", "internal", "hold", "reg2reg", -0.0300, -3.0, 3, "YELLOW", 3, "hold"),
            ],
        }
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "output": {"auto_refresh_seconds": 0},
            "representative_corners": {
                "board_path_groups": ["reg2reg"],
                "group_rules": {
                    "soc": {
                        "setup": {
                            "include": [
                                "pt_func_ssgnp0p675v0c_cworst0c_t_setup pt_func_ssgnp0p675v125c_cworst125c_t_setup"
                            ],
                        },
                        "hold": {
                            "include": [
                                "pt_func_ssgnp0p675v0c_cworst0c_hold pt_func_ffgnp0p935v0c_cbest0c_hold "
                            ],
                        },
                    }
                },
            },
        })

        rows = dash.build_configured_corner_board_rows(statuses, timing_by, cfg)
        options = dash.configured_corner_filter_options(cfg)
        builtin_filters = {value for value, _label in dash.BUILTIN_CORNER_SCOPES}
        setup_rows = [row for row in rows if row["check"] == "setup" and row["corner_filter"] not in builtin_filters]
        hold_rows = [row for row in rows if row["check"] == "hold" and row["corner_filter"] not in builtin_filters]

        self.assertEqual(options, [
            "pt_func_ssgnp0p675v0c_cworst0c_t_setup",
            "pt_func_ssgnp0p675v125c_cworst125c_t_setup",
            "pt_func_ssgnp0p675v0c_cworst0c_hold",
            "pt_func_ffgnp0p935v0c_cbest0c_hold",
        ])
        self.assertEqual({row["corner_filter"] for row in setup_rows}, {
            "pt_func_ssgnp0p675v0c_cworst0c_t_setup",
            "pt_func_ssgnp0p675v125c_cworst125c_t_setup",
        })
        self.assertEqual(next(row for row in setup_rows if row["corner_filter"].endswith("v125c_cworst125c_t_setup"))["corner"], "pt_func_ssgnp0p675v125c_cworst125c_t_setup")
        self.assertEqual(next(row for row in hold_rows if row["corner_filter"].endswith("ffgnp0p935v0c_cbest0c_hold"))["corner"], "pt_func_ffgnp0p935v0c_cbest0c_hold")

    def test_configured_corner_board_wildcard_default_is_single_worst_row(self):
        statuses = [
            dash.TileStatus(
                group="dnoc",
                group_leader="Leader_DNOC",
                tile="dnoc_core",
                owner="Owner_A",
                data="VALID",
                priority="P1",
                risk_score=80,
                risk_level="RED",
                signoff="BLOCKING",
                delta="无对比",
                primary_issue="test",
                issue_count=1,
                corner_distribution="-",
                drv_focus="-",
                selected_version="v1",
                previous_version="-",
                report_path="pt.rpt",
                detail_href="tile/dnoc_core.html",
            )
        ]
        timing_by = {
            ("dnoc_core", "v1"): [
                dash.TimingRow("dnoc_core", "v1", "pt_func_a_setup", "func", "internal", "setup", "reg2reg", -0.0100, -1.0, 1, "YELLOW", 1, "a"),
                dash.TimingRow("dnoc_core", "v1", "pt_func_b_setup", "func", "internal", "setup", "reg2reg", -0.2000, -20.0, 99, "RED", 2, "b"),
                dash.TimingRow("dnoc_core", "v1", "pt_func_a_hold", "func", "internal", "hold", "reg2reg", -0.0300, -2.0, 3, "YELLOW", 3, "hold"),
            ]
        }
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "representative_corners": {
                "board_path_groups": ["reg2reg"],
                "group_rules": {
                    "dnoc": {
                        "setup": {
                            "include": ["*"],
                        }
                    }
                },
            }
        })

        rows = dash.build_configured_corner_board_rows(statuses, timing_by, cfg)

        all_rows = [row for row in rows if row["corner_filter"] == "__all__"]
        builtin_filters = {value for value, _label in dash.BUILTIN_CORNER_SCOPES}
        configured_rows = [row for row in rows if row["corner_filter"] not in builtin_filters]
        self.assertEqual(len(all_rows), 1)
        self.assertEqual(all_rows[0]["corner"], "pt_func_b_setup")
        self.assertEqual(len(configured_rows), 1)
        self.assertEqual(configured_rows[0]["corner"], "pt_func_b_setup")
        self.assertNotIn("pt_func_a_hold", {row["corner"] for row in rows})

    def test_configured_corner_board_includes_setup_and_hold_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.load_config("config/tile_eco_dashboard.yaml"), {
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_configured_setup_hold",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            board_csv = (report_dir / "data" / "tile_configured_corner_board.csv").read_text(encoding="utf-8")
            drv_csv = (report_dir / "data" / "tile_configured_drv_board.csv").read_text(encoding="utf-8")
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn("group,tile,owner,report_date,check,corner_filter,corner,reg2reg", board_csv.splitlines()[0])
        self.assertIn("rep_reg2reg,source_version,corner_status", board_csv.splitlines()[0])
        self.assertIn("group,tile,owner,report_date,check,corner_filter,corner,clk_tran", drv_csv.splitlines()[0])
        self.assertIn("clk_deltaDelay,source_version,corner_status", drv_csv.splitlines()[0])
        self.assertIn("<th>日期</th>", index_html)
        self.assertNotIn("<th>Check</th>", index_html)
        self.assertIn('id="ccCheck"', index_html)
        self.assertIn('<option value="setup" selected>setup</option>', index_html)
        self.assertIn('data-check="setup"', index_html)
        self.assertIn('data-check="hold"', index_html)
        self.assertIn("filterConfiguredCorner();", index_html)
        self.assertIn("dnoc,dnoc_core,张工,", board_csv)
        self.assertIn(",setup,*tt0p75v85c*setup*,pt_func_tt0p75v85c", board_csv)
        self.assertIn(",hold,*ffgnp0p715v0c*hold*,pt_func_ffgnp0p715v0c", board_csv)
        self.assertIn("dpc,dpc_mem,刘工,", board_csv)
        self.assertIn(",setup,*tt0p75v85c*setup*,pt_func_tt0p75v85c", board_csv)
        self.assertIn(",hold,*ffgnp0p715v0c*hold*,MISSING_RULE_CORNER", board_csv)
        self.assertIn("soc,soc_bus,王工,", board_csv)
        self.assertIn(",setup,*ssgnp0p675*setup*,pt_func_ssgnp0p675", board_csv)
        self.assertGreaterEqual(len(board_csv.splitlines()) - 1, 12)

    def test_configured_corner_board_has_corner_filter_and_configured_drv_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.load_config("config/tile_eco_dashboard.yaml"), {
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_configured_drv_board",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            drv_csv = (report_dir / "data" / "tile_configured_drv_board.csv").read_text(encoding="utf-8")
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn('id="ccCorner"', index_html)
        self.assertIn('<option value="__all__" selected>全部 Corner 最差</option>', index_html)
        self.assertIn('<option value="*tt0p75v85c*setup*">*tt0p75v85c*setup*</option>', index_html)
        self.assertIn("指定 Corner DRV 表", index_html)
        self.assertIn('id="configuredDrvTable"', index_html)
        self.assertIn('href="data/tile_configured_drv_board.csv"', index_html)
        self.assertIn('download="tile_configured_drv_board.csv"', index_html)
        self.assertIn("group,tile,owner,report_date,check,corner_filter,corner,clk_tran,data_tran", drv_csv.splitlines()[0])
        self.assertIn("clk_deltaDelay,source_version,corner_status", drv_csv.splitlines()[0])
        self.assertIn("dpc,dpc_mem,刘工,", drv_csv)
        self.assertIn(",setup,*tt0p75v85c*setup*,pt_func_tt0p75v85c_setup,0,0", drv_csv)
        self.assertIn(",run_20260701_1710,CURRENT", drv_csv)
        self.assertIn("exportFilteredTableCsv('configuredDrvTable'", index_html)
        self.assertIn("<th>min_period</th>", index_html)

    def test_main_dashboard_uses_consistent_chinese_product_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.load_config("config/tile_eco_dashboard.yaml"), {
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_product_language",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn("Tile ECO 状态看板", index_html)
        self.assertIn("Group 概览", index_html)
        self.assertIn("指定 Corner 时序表", index_html)
        self.assertIn("指定 Corner DRV 表", index_html)
        self.assertIn("Tile 处理队列", index_html)
        self.assertIn("规则说明", index_html)
        self.assertIn("查看详情", index_html)
        self.assertIn("导出全部 CSV", index_html)
        self.assertIn("导出当前筛选", index_html)
        self.assertIn("<th>数据问题</th>", index_html)
        self.assertIn("<th>最差排序分</th>", index_html)
        self.assertIn("<th>主问题</th>", index_html)
        self.assertIn("<th>负责人</th>", index_html)
        self.assertIn("全部等级", index_html)
        self.assertIn("全部 Corner", index_html)
        self.assertIn("搜索 tile / 负责人 / corner", index_html)
        self.assertIn("sticky-key", index_html)
        self.assertNotIn("Configured Corner Board", index_html)
        self.assertNotIn("Configured DRV Board", index_html)
        self.assertNotIn("Tile Worklist", index_html)
        self.assertNotIn("Open Detail", index_html)
        self.assertNotIn("Export CSV", index_html)
        self.assertNotIn("Data Issue", index_html)
        self.assertNotIn("Worst Risk", index_html)
        self.assertNotIn("Top Issue", index_html)
        self.assertNotIn("Primary Issue", index_html)
        self.assertNotIn("Corner Distribution", index_html)

    def test_main_dashboard_prioritizes_worklist_and_excel_friendly_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.load_config("config/tile_eco_dashboard.yaml"), {
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_layout_and_csv",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            index_html = (report_dir / "index.html").read_text(encoding="utf-8")
            board_bytes = (report_dir / "data" / "tile_configured_corner_board.csv").read_bytes()
            current_status = (report_dir / "data" / "tile_current_status.csv").read_text(encoding="utf-8-sig")

        self.assertLess(index_html.index('id="worklist"'), index_html.index('id="configured-corner"'))
        self.assertLess(index_html.index('href="#worklist"'), index_html.index('href="#configured-corner"'))
        self.assertTrue(board_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn('const bom="\\ufeff"', index_html)
        self.assertIn("张工", current_status)
        self.assertIn(".configured-key", index_html)
        self.assertIn(".configured-key th:nth-child(2)", index_html)
        self.assertIn(".configured-key th:nth-child(2),.configured-key td:nth-child(2){left:64px;min-width:118px}", index_html)
        self.assertIn(".configured-key th:nth-child(4),.configured-key td:nth-child(4){left:266px;min-width:92px;max-width:92px}", index_html)
        self.assertNotIn(".configured-key th:nth-child(4),.configured-key td:nth-child(4){left:266px;min-width:248px}", index_html)
        self.assertIn("left:72px", index_html)
        self.assertIn('id="tileTable" class="sticky-key worklist-key"', index_html)
        self.assertIn(".worklist-key th:nth-child(4)", index_html)
        self.assertIn("left:300px", index_html)
        self.assertNotIn("min-width:310px", index_html)
        self.assertIn(".mainissue{max-width:560px", index_html)
        self.assertNotIn("<th>签核</th>", index_html)
        self.assertNotIn("<th>问题数</th>", index_html)
        self.assertLess(index_html.index("<th>主因</th>"), index_html.index("<th>DRV 关注</th>"))
        self.assertLess(index_html.index("<th>DRV 关注</th>"), index_html.index("<th>Corner 分布</th>"))
        self.assertIn('class="issue-number"', index_html)
        self.assertIn('CLK ORANGE: clk_tran=<span class="issue-number">86</span>', index_html)

    def test_legacy_v4_entrypoint_is_removed(self):
        self.assertFalse(Path("tile_eco_dashboard_v4.py").exists())

    def test_configured_corner_board_reports_missing_rule_corner(self):
        rows = dash.build_configured_corner_board_rows(
            [dash.TileStatus("dnoc", "Leader_DNOC", "dnoc_core", "Owner_A", "VALID", "OK", 0, "GREEN", "CLEAN", "持平", "clean", 0, "FUNC GREEN", "DRV OK", "v2", "-", "pt.rpt", "tile/dnoc_core.html")],
            {("dnoc_core", "v2"): [
                dash.TimingRow("dnoc_core", "v2", "pt_func_tt0p75v85c_setup", "func", "internal", "setup", "reg2reg", 0.0100, 0.0000, 0, "GREEN", 1, "raw"),
            ]},
            dash.deep_merge(dash.DEFAULT_CONFIG, {
                "representative_corners": {
                    "group_rules": {
                        "dnoc": {"setup": {"label": "missing setup", "include": ["*not_present*"]}},
                    }
                }
            }),
        )

        all_row = next(row for row in rows if row["corner_filter"] == "__all__")
        missing_row = next(row for row in rows if row["corner_filter"] == "*not_present*")
        self.assertEqual(all_row["corner"], "pt_func_tt0p75v85c_setup")
        self.assertEqual(missing_row["corner"], "MISSING_RULE_CORNER")
        self.assertEqual(missing_row["reg2reg"], "-")

    def test_dashboard_csv_and_html_keep_four_decimal_places(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
                "input": {
                    "tile_root": "sample_input",
                    "tile_list": "config/tile.list",
                },
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_four_decimals",
                    "auto_refresh_seconds": 0,
                },
            })

            report_dir = dash.build_dashboard(cfg)
            timing_csv = (report_dir / "data" / "tile_timing_long.csv").read_text(encoding="utf-8")
            version_csv = (report_dir / "data" / "tile_version_quality.csv").read_text(encoding="utf-8")
            detail_html = (report_dir / "tile" / "dnoc_core.html").read_text(encoding="utf-8")

        self.assertIn("-0.0038,-0.0056,3", timing_csv)
        self.assertIn("0.0000,0.0000,0", timing_csv)
        self.assertIn("-0.1420,-24.0000", version_csv)
        self.assertIn("version,report_time,version_sort_key", version_csv.splitlines()[0])
        expected_report_time = dash.report_time_from_mtime(
            Path("sample_input/dnoc_core/v20260701_1830/pt.rpt").stat().st_mtime
        )
        self.assertIn(f"v20260701_1830,{expected_report_time}", version_csv)
        self.assertNotIn("v20260701_1830,20260701_1830,", version_csv)
        self.assertIn("<th>报告时间</th>", detail_html)
        self.assertIn("-0.0038", detail_html)
        self.assertIn("-0.0056", detail_html)

    def test_main_dashboard_tile_click_opens_detail_without_mini_summary(self):
        status = dash.TileStatus(
            group="dnoc",
            group_leader="Leader_DNOC",
            tile="dnoc_core",
            owner="Owner_A",
            data="VALID",
            priority="P1",
            risk_score=72,
            risk_level="ORANGE",
            signoff="BLOCKING",
            delta="worse",
            primary_issue="internal/func/hold/reg2reg",
            issue_count=1,
            corner_distribution="FUNC RED 1",
            drv_focus="CLK ORANGE",
            selected_version="v2",
            previous_version="v1",
            report_path="sample_input/dnoc_core/v2/pt.rpt",
            detail_href="tile/dnoc_core.html",
        )

        with tempfile.TemporaryDirectory() as tmp:
            snapshot_dir = Path(tmp) / "latest"
            snapshot_dir.mkdir()
            dash.write_index_html(snapshot_dir, dash.DEFAULT_CONFIG, [status], [{
                "group": "dnoc",
                "group_leader": "Leader_DNOC",
                "tile_count": 1,
                "p0": 0,
                "p1": 1,
                "blocking": 1,
                "data_issue": 0,
                "gc_red": 0,
                "external": 0,
                "clock_drv": 1,
                "worst_risk": 72,
                "top_issue": "internal/func/hold/reg2reg",
            }], {})
            html = (snapshot_dir / "index.html").read_text(encoding="utf-8")

        self.assertIn('href="tile/dnoc_core.html"><b>dnoc_core</b></a>', html)
        self.assertNotIn("Selected Tile Mini Summary", html)
        self.assertNotIn("showMini(", html)
        self.assertNotIn('href="#mini"', html)

    def test_policy_file_can_override_risk_scoring_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = root / "policy.json"
            cfg_path = root / "dashboard.json"
            policy.write_text(json.dumps({
                "policy": {
                    "risk_score": {
                        "primary_issue": {
                            "severity_points": {"RED": 40, "ORANGE": 10, "YELLOW": 1, "GREEN": 0},
                            "max_points": 45,
                            "internal_func_red_bonus": 0,
                            "extreme_wns_bonus": 0,
                        },
                        "issue_diversity": {"thresholds": [{"min": 1, "points": 0}]},
                        "corner_spread": {"thresholds": [{"min": 1, "points": 0}]},
                        "gc_special": {"red_points": 0, "worsening_red_points": 0},
                        "drv_score": {
                            "clock": {"RED": 0, "ORANGE": 0, "YELLOW": 0},
                            "other": {"RED": 0, "ORANGE": 0, "YELLOW": 0},
                        },
                        "delta_score": {"primary_worse": 0, "any_worse": 0, "any_better": 0},
                    }
                }
            }), encoding="utf-8")
            cfg_path.write_text(json.dumps({"policy_file": "policy.json"}), encoding="utf-8")
            cfg = dash.load_config(str(cfg_path))

        cluster = dash.IssueCluster(
            tile="dnoc_core",
            version="v2",
            issue_key="internal/func/setup/reg2reg",
            timing_scope="internal",
            corner_class="func",
            check_type="setup",
            path_group="reg2reg",
            severity="RED",
            corners=1,
            worst_wns=-0.0200,
            worst_tns=-1.0000,
            max_num=1,
            delta_status="持平",
            delta_detail="",
            rep_corner="pt_func_setup",
        )

        score, priority, _signoff, score_rows, _primary = dash.risk_and_priority("VALID", [cluster], [], cfg)

        self.assertEqual(score, 40)
        self.assertEqual(priority, "P2")
        self.assertIn(["Primary Issue", 40, "internal/func/setup/reg2reg"], score_rows)

    def test_policy_can_disable_gc_special_scoring_and_priority_override(self):
        cfg = dash.deep_merge(dash.DEFAULT_CONFIG, {
            "policy": {
                "risk_score": {
                    "gc_special": {"enabled": False}
                }
            }
        })
        cluster = dash.IssueCluster(
            tile="dnoc_core",
            version="v2",
            issue_key="internal/gc/hold/reg2reg",
            timing_scope="internal",
            corner_class="gc",
            check_type="hold",
            path_group="reg2reg",
            severity="RED",
            corners=1,
            worst_wns=-0.0200,
            worst_tns=-1.0000,
            max_num=1,
            delta_status="持平",
            delta_detail="",
            rep_corner="pt_gc_hold",
        )

        score, priority, _signoff, score_rows, _primary = dash.risk_and_priority("VALID", [cluster], [], cfg)

        self.assertEqual(score, 33)
        self.assertEqual(priority, "P3")
        self.assertIn(["GC Special", 0, "disabled"], score_rows)

    def test_debug_parse_report_text_shows_header_and_row_counts(self):
        report_path = Path("sample_input/dnoc_core/v20260701_1830/pt.rpt").resolve()

        text = dash.debug_parse_report_text(report_path, dash.DEFAULT_CONFIG, max_events=40)

        self.assertIn("report:", text)
        self.assertIn("SECTION drv", text)
        self.assertIn("SECTION timing", text)
        self.assertIn("timing_path_groups:", text)
        self.assertIn("reg2reg", text)
        self.assertIn("parse_result: timing_rows=30 drv_rows=4 quality=VALID", text)

    def test_tile_detail_report_paths_are_clickable_file_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            rpt = Path(tmp) / "sample_input" / "soc_bus" / "run_20260701_1600" / "pt.rpt"
            rpt.parent.mkdir(parents=True)
            rpt.write_text("pt_timing_status\n", encoding="utf-8")
            status = dash.TileStatus(
                group="soc",
                group_leader="Leader_SOC",
                tile="soc_bus",
                owner="Owner_C",
                data="VALID",
                priority="P3",
                risk_score=32,
                risk_level="YELLOW",
                signoff="NOT_CLEAN",
                delta="no-compare",
                primary_issue="external/func/setup/reg2out",
                issue_count=1,
                corner_distribution="FUNC ORANGE 1",
                drv_focus="PHYSICAL YELLOW",
                selected_version="run_20260701_1600",
                previous_version="-",
                report_path=str(rpt),
                detail_href="tile/soc_bus.html",
            )
            version = dash.VersionSummary(
                tile="soc_bus",
                group="soc",
                group_leader="Leader_SOC",
                owner="Owner_C",
                version="run_20260701_1600",
                version_sort_key="202607011600",
                report_path=str(rpt),
                quality_status="VALID",
                quality_reason="OK",
                corner_count=1,
                timing_rows=1,
                drv_rows=0,
                worst_wns=-0.220,
                worst_tns=-80.0,
                max_num=300,
                fail_corner_count=1,
                red_row_count=0,
                orange_row_count=1,
            )
            snapshot_dir = Path(tmp) / "snapshots" / "unit"

            dash.write_tile_html(snapshot_dir, dash.DEFAULT_CONFIG, status, [], [], [], [version], [])
            html = (snapshot_dir / "tile" / "soc_bus.html").read_text(encoding="utf-8")

        expected = rpt.as_uri()
        self.assertIn(f'href="{expected}"', html)
        self.assertIn(">pt.rpt</a>", html)
        self.assertGreaterEqual(html.count(f'href="{expected}"'), 2)

    def test_tile_detail_timing_summary_includes_v3_delta_and_rule_columns(self):
        status = dash.TileStatus(
            group="dnoc",
            group_leader="Leader_DNOC",
            tile="dnoc_core",
            owner="Owner_A",
            data="VALID",
            priority="P1",
            risk_score=72,
            risk_level="ORANGE",
            signoff="BLOCKING",
            delta="worse",
            primary_issue="internal/func/hold/reg2reg",
            issue_count=1,
            corner_distribution="FUNC RED 1",
            drv_focus="CLK ORANGE",
            selected_version="v2",
            previous_version="v1",
            report_path="sample_input/dnoc_core/v2/pt.rpt",
            detail_href="tile/dnoc_core.html",
        )
        current = dash.TimingRow(
            tile="dnoc_core",
            version="v2",
            corner="pt_func_ff_hold",
            corner_class="func",
            timing_scope="internal",
            check_type="hold",
            path_group="reg2reg",
            wns=-0.050,
            tns=-2.0,
            num=12,
            severity="ORANGE",
            source_line=10,
            raw="hold pt_func_ff_hold reg2reg -0.050 -2.0 12",
        )
        previous = dash.TimingRow(
            tile="dnoc_core",
            version="v1",
            corner="pt_func_ff_hold",
            corner_class="func",
            timing_scope="internal",
            check_type="hold",
            path_group="reg2reg",
            wns=-0.100,
            tns=-3.0,
            num=20,
            severity="RED",
            source_line=8,
            raw="hold pt_func_ff_hold reg2reg -0.100 -3.0 20",
        )

        with tempfile.TemporaryDirectory() as tmp:
            snapshot_dir = Path(tmp) / "snapshots" / "unit"
            dash.write_tile_html(
                snapshot_dir,
                dash.DEFAULT_CONFIG,
                status,
                [],
                [current],
                [],
                [],
                [],
                prev_timing_rows=[previous],
            )
            html = (snapshot_dir / "tile" / "dnoc_core.html").read_text(encoding="utf-8")

        self.assertIn("Delta WNS", html)
        self.assertIn("Delta NUM", html)
        self.assertIn("命中规则", html)
        self.assertIn('id="tfGroup"', html)
        self.assertIn('<option value="reg2reg">reg2reg</option>', html)
        self.assertIn("+0.050", html)
        self.assertIn("-8", html)


if __name__ == "__main__":
    unittest.main()
