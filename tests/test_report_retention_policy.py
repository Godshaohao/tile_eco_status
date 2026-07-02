import csv
import tempfile
import unittest
from pathlib import Path

import tile_eco_dashboard_v4 as dash


class ReportRetentionPolicyTest(unittest.TestCase):
    def _config(self, tmp: str, **output_overrides):
        output = {
            "report_root": str(Path(tmp) / "reports"),
            "snapshot_id": "20260702_1840",
            "auto_refresh_seconds": 0,
        }
        output.update(output_overrides)
        return dash.deep_merge(dash.DEFAULT_CONFIG, {
            "input": {
                "tile_root": "sample_input",
                "tile_list": "config/tile.list",
            },
            "output": output,
        })

    def test_default_run_refreshes_latest_and_daily_without_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._config(tmp)

            out_dir = dash.build_dashboard(cfg)
            report_root = Path(tmp) / "reports"

            self.assertEqual(out_dir, report_root / "latest")
            self.assertTrue((report_root / "latest" / "index.html").exists())
            self.assertTrue((report_root / "daily" / "20260702" / "index.html").exists())
            self.assertFalse((report_root / "snapshots" / "20260702_1840").exists())
            self.assertIn("url=latest/index.html", (report_root / "latest.html").read_text(encoding="utf-8"))

    def test_history_manifest_are_daily_not_every_run_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_root = Path(tmp) / "reports"

            dash.build_dashboard(self._config(tmp, snapshot_id="20260702_1840"))
            dash.build_dashboard(self._config(tmp, snapshot_id="20260702_1850"))

            with (report_root / "manifest.csv").open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["date"] for r in rows], ["20260702"])
            self.assertEqual(rows[0]["timestamp"], "20260702_1850")
            self.assertEqual(rows[0]["path"], "daily/20260702/index.html")
            self.assertIn("daily/20260702/index.html", (report_root / "history.html").read_text(encoding="utf-8"))

    def test_run_metrics_appends_every_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_root = Path(tmp) / "reports"

            dash.build_dashboard(self._config(tmp, snapshot_id="20260702_1840"))
            dash.build_dashboard(self._config(tmp, snapshot_id="20260702_1850"))

            with (report_root / "run_metrics.csv").open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["timestamp"] for r in rows], ["20260702_1840", "20260702_1850"])
            self.assertIn("worst_group", rows[0])
            self.assertIn("worst_risk", rows[0])

    def test_daily_manifest_overwrites_legacy_snapshot_manifest_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_root = Path(tmp) / "reports"
            report_root.mkdir()
            (report_root / "manifest.csv").write_text(
                "snapshot_id,datetime,path,total_tiles,p0,p1,blocking,data_issue,gc_red,external,worst_group,worst_tile\n"
                "old,2026-07-02T10:10:00,snapshots/old/index.html,2,1,1,1,0,0,0,dnoc,dnoc_core\n",
                encoding="utf-8",
            )

            dash.build_dashboard(self._config(tmp, snapshot_id="20260702_1850"))

            with (report_root / "manifest.csv").open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["date"] for r in rows], ["20260702"])
            self.assertEqual(rows[0]["path"], "daily/20260702/index.html")
            self.assertNotIn("snapshot_id", rows[0])

    def test_archive_flag_writes_manual_snapshot_in_addition_to_latest_daily(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._config(tmp, archive=True)

            out_dir = dash.build_dashboard(cfg)
            report_root = Path(tmp) / "reports"

            self.assertEqual(out_dir, report_root / "latest")
            self.assertTrue((report_root / "snapshots" / "20260702_1840" / "index.html").exists())
            self.assertTrue((report_root / "latest" / "index.html").exists())
            self.assertTrue((report_root / "daily" / "20260702" / "index.html").exists())


if __name__ == "__main__":
    unittest.main()
