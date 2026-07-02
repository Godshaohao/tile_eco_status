import json
import unittest
import tempfile
from pathlib import Path

import tile_eco_dashboard_v4 as dash


class TimingSummaryRenderTest(unittest.TestCase):
    def test_version_time_is_parsed_from_version_id_not_file_mtime(self):
        patterns = dash.DEFAULT_CONFIG["discover"]["version_time"]["patterns"]

        self.assertEqual(dash.parse_time_from_text("v20260701_1830", patterns), "20260701_1830")
        self.assertEqual(dash.parse_time_from_text("run_20260701_1600", patterns), "20260701_1600")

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

        timing, drv, _summary = dash.parse_report(info, dash.DEFAULT_CONFIG)

        self.assertTrue(any(r.acceptance == "FAIL" for r in timing))
        self.assertTrue(all(r.trigger_rule and r.trigger_rule != "-" for r in timing))
        self.assertTrue(any(r.acceptance == "FAIL" for r in drv if r.count > 0))
        self.assertTrue(all(r.trigger_rule and r.trigger_rule != "-" for r in drv))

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
        self.assertIn("Representative Setup/Hold Corner", detail)
        self.assertIn("manual_override", rep_csv)
        self.assertIn("Clock DRV Summary", detail)
        self.assertIn("Full DRV Summary", detail)
        self.assertIn("clk_tran", drv_csv)
        self.assertIn("Acceptance", detail)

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

        self.assertIn("dnoc_core,Owner_A,VALID,P1", current_status)
        self.assertIn("v20260701_1830,v20260701_1500", current_status)
        self.assertIn("dnoc_core,v20260701_1830,20260701_1830", selection)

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
        self.assertIn("Rule Hit", html)
        self.assertIn('id="tfGroup"', html)
        self.assertIn('<option value="reg2reg">reg2reg</option>', html)
        self.assertIn("+0.050", html)
        self.assertIn("-8", html)


if __name__ == "__main__":
    unittest.main()
