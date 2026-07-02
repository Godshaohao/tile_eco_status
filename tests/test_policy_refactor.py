import tempfile
import unittest
from pathlib import Path

import tile_eco_dashboard_v4 as dash


class PolicyRefactorTest(unittest.TestCase):
    def test_parse_model_render_modules_are_importable(self):
        import tile_eco_model as model
        import tile_eco_parse as parse
        import tile_eco_render as render

        self.assertTrue(callable(parse.parse_report))
        self.assertTrue(callable(model.build_dashboard_model))
        self.assertTrue(callable(render.write_index_html))

    def test_version_time_patterns_parse_version_id_before_mtime(self):
        parsed = dash.parse_time_from_text(
            "v20260701_1830",
            dash.DEFAULT_CONFIG["discover"]["version_time"]["patterns"],
        )

        self.assertEqual(parsed, "20260701_1830")

    def test_auto_snapshot_id_has_second_precision(self):
        self.assertRegex(dash.now_snapshot_id(), r"^\d{8}_\d{6}$")

    def test_existing_snapshot_is_not_silently_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dash.deep_merge(dash.load_config("config/tile_eco_dashboard.yaml"), {
                "output": {
                    "report_root": str(Path(tmp) / "reports"),
                    "snapshot_id": "unit_fixed_snapshot",
                    "auto_refresh_seconds": 0,
                }
            })

            first = dash.build_dashboard(cfg)
            second = dash.build_dashboard(cfg)

        self.assertEqual(first.name, "unit_fixed_snapshot")
        self.assertEqual(second.name, "unit_fixed_snapshot_01")
        self.assertNotEqual(first, second)

    def test_rules_file_loads_priority_and_score_explanations(self):
        self.assertTrue(Path("config/tile_eco_rules.yaml").exists())

        cfg = dash.load_config("config/tile_eco_dashboard.yaml")

        self.assertIn("priority_rules", cfg["policy"])
        self.assertIn("score_rules", cfg["policy"])
        self.assertTrue(cfg["policy"]["priority_rules"])
        self.assertTrue(cfg["policy"]["score_rules"])

    def test_priority_comes_from_explicit_rule_not_score_band_only(self):
        cfg = dash.load_config("config/tile_eco_dashboard.yaml")
        cfg = dash.deep_merge(cfg, {
            "policy": {
                "risk_score": {
                    "bands": {"p0": 101, "p1": 101, "p2": 101, "p3": 101}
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
            worst_wns=-0.064,
            worst_tns=-4.8,
            max_num=410,
            delta_status="恶化",
            delta_detail="Delta WNS=-0.011, Delta NUM=+90",
            rep_corner="pt_gc_hold",
        )

        _score, priority, _signoff, score_rows, _primary = dash.risk_and_priority(
            "VALID",
            [cluster],
            [],
            cfg,
        )

        self.assertEqual(priority, "P0")
        self.assertTrue(any(row[0] == "Priority Rule" and "gc_red_worse" in row[2] for row in score_rows))


if __name__ == "__main__":
    unittest.main()
