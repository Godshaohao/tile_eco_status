import tempfile
import unittest
import tempfile
from pathlib import Path

import tile_eco_dashboard_v4 as dash


class TimingSummaryRenderTest(unittest.TestCase):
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
