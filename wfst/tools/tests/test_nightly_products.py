"""Track raw group counts and QC footprints independently of matched catalog rows."""

import csv
from datetime import date
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nightly_products import WFGroupCoverage, write_products
from rebuild_logs import qc


class NightlyProductsTests(unittest.TestCase):
    def test_counts_distinguish_names_fields_and_quality(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            grid = {"version": "v1", "group_version": "48", "groups": "groups.csv"}
            profile = {"programs": {"WF": {"grid": "wide", "bands": ["g", "r"]}},
                       "grids": {"wide": grid}, "daily_plot_reference": "builtin:wfst"}
            profile_path = root / "alternative-profile.json"
            profile_path.write_text(json.dumps(profile))
            (root / "groups.csv").write_text("field_id,group\n1,A\n2,A\n3,B\n")
            daily = root / "night.csv"
            daily.write_text("ID,Object,Filter,RA,Dec,Ellipticity,FWHM,Background,N_Sources\n"
                             "e1,WF1sci,g,10,20,0.1,2,500,900\n"
                             "e2,WF1sci-2,g,11,20,0.1,4,500,900\n"
                             "e3,focus-WF2sci,g,12,20,0.1,2,500,900\n"
                             "e4,independent,g,13,20,0.1,2,500,900\n"
                             "e5,WF3sci,w,15,20,0.1,2,500,900\n")
            with patch.dict(os.environ, {"SURVEY_STRATEGY_PROFILE": str(profile_path)}), \
                    patch("nightly_products.render_observed") as render:
                destinations, counts = write_products(root, root, date(2026, 12, 2), daily, quality=qc)
            with (root / "group_coverage.csv").open() as inp:
                groups = {(r["band"], r["group"]): r for r in csv.DictReader(inp)}
            self.assertEqual(len(groups), 4)
            self.assertEqual(groups["r", "B"]["observed_exposures"], "0")
            g = groups["g", "A"]
            self.assertEqual([int(g[c]) for c in ("observed_exposures", "observed_fields", "notebook_exposures")],
                             [2, 1, 3])
            self.assertEqual((float(g["field_fraction"]), float(g["capped_exposure_fraction"])), (.5, 1))
            self.assertEqual(render.call_args.args[2]["g"], [(10, 20), (12, 20), (13, 20)])
            self.assertEqual(counts["observed_map_exposures"], 3)
            self.assertEqual(destinations["observed.png"], "logs/nightly/261202_observed.png")

    def test_ungrouped_grid_still_updates(self):
        from nightly_products import write_group_coverage

        profile = {"programs": {"WF": {"grid": "wide", "bands": ["g"]}},
                   "grids": {"wide": {"version": "v2"}}}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            table = root / "summary.csv"
            counts = write_group_coverage(table, root, profile, date(2026, 12, 2), [])
            self.assertEqual(counts["wf_group_exposures"], 0)
            self.assertEqual(WFGroupCoverage(root, profile).write_history(root, {}), {})
            with table.open() as stream:
                report = csv.DictReader(stream)
                self.assertIn("observed_fields", report.fieldnames)
                self.assertEqual(list(report), [])

    def test_group_matrix_rejects_path_components(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "groups.csv").write_text("field_id,group\n1,A\n")
            for version, band in (("../archive", "g"), ("v1", "u/../../other")):
                profile = {"programs": {"WF": {"grid": "wide", "bands": [band]}},
                           "grids": {"wide": {"groups": "groups.csv", "group_version": version}}}
                with self.subTest(version=version, band=band), self.assertRaisesRegex(ValueError, "filename"):
                    WFGroupCoverage(root, profile).write_history(root, {})
