"""Nightly science program selection and native recurring target identity."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_data import load_project


class ScienceProgramTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = self.root / "project.json"
        self.rules = {
            "schema_version": 1, "project": "Test camera", "revision": "v1", "timezone": "UTC",
            "targets": "targets.csv", "instrument": {"min_altitude_deg": 27},
            "grids": {"tiles": {"catalog": "grid.csv", "groups": "groups.csv"}},
            "programs": {
                "Wide": {"kind": "wide", "bands": ["J", "H"], "grid": "tiles",
                         "exposure_seconds": 42, "exposures_per_band": 1},
                "Alerts": {"kind": "temp", "bands": ["H"], "exposure_seconds": 30, "exposures_per_band": 1},
                "Monitor": {"kind": "monitoring", "bands": ["K"], "exposure_seconds": 120, "exposures_per_band": 2},
            },
        }
        (self.root / "grid.csv").write_text("field_id,ra_deg,dec_deg\nF01,32,-10\nF02,33,-10\n")
        (self.root / "groups.csv").write_text("field_id,group\nF01,6\nF02,6\n")
        (self.root / "targets.csv").write_text("program,target_id,field_id,ra_deg,dec_deg,active\n"
                                               "Wide,F01,F01,,,true\nWide,F02,F02,,,true\n"
                                               "Monitor,a,,315.5,-44,true\nAlerts,t,,310,-42,true\n")

    def read(self, night):
        self.profile.write_text(json.dumps(self.rules))
        data = load_project(self.profile, night)
        return {p["id"]: p for p in data["sciencePrograms"]}, data["catalog"]

    def test_generic_programs_keep_their_filter_and_target_identity(self):
        science, temps = self.read("2026-12-04")
        self.assertEqual(set(science), {"Wide", "Monitor"})
        self.assertEqual([t["name"] for t in temps], ["t"])
        self.assertEqual(science["Wide"]["bands"], ["J", "H"])
        self.assertEqual([(g["id"], g["fields"]) for g in science["Wide"]["groups"]], [("6", 2)])
        self.assertIsNone(science["Monitor"]["inheritBandsFrom"])
        self.assertEqual(science["Monitor"]["bands"], ["K"])
        self.assertEqual(science["Monitor"]["count"], 2)
        t, = science["Monitor"]["targets"]
        self.assertEqual((t["id"], t["ra"], t["dec"]), ("a", 315.5, -44))

    def test_shared_grid_counts_distinct_active_fields_of_each_program(self):
        programs = self.rules["programs"]
        programs["Monitor"]["grid"] = "tiles"
        programs["Empty"] = dict(programs["Wide"])
        (self.root / "groups.csv").write_text("field_id,group\nF01,East\nF02,West\n")
        (self.root / "targets.csv").write_text(
            "program,target_id,field_id,grid,active\n"
            "Wide,primary,F01,,true\nWide,alias,F01,,true\nWide,retired,F02,,false\n"
            "Monitor,monitor-2,F02,tiles,true\n"
        )
        science, _ = self.read("2026-12-04")
        for name, group in (("Wide", "East"), ("Monitor", "West")):
            self.assertEqual(science[name]["fieldCount"], 1)
            self.assertEqual(science[name]["groups"], [{"id": group, "fields": 1, "enabled": True}])
        self.assertEqual((science["Empty"]["fieldCount"], science["Empty"]["groups"]), (0, []))

    def test_native_recurring_uses_recipe_pointings_once_and_nightly_coordinates(self):
        rules = self.rules["programs"]
        rules["WF"] = rules.pop("Wide")
        rules["DH"] = dict(rules["WF"], kind="deep", exposure_seconds=90)
        rules["EX.Pointings"] = {"kind": "recurring", "bands": ["J", "H"], "exposure_seconds": 30, "exposures_per_band": 1}
        self.rules["native"] = {"recipe": "recipe.json"}
        (self.root / "recipe.json").write_text(json.dumps({
            "wf_bands": ["J"], "dh_bands": ["H", "J"], "excluded_dh_groups": [6],
            "recurring_programs": ["EX.Pointings"], "recurring_catalog": "recurring.csv",
        }))
        (self.root / "recurring.csv").write_text(
            "program,target_id,source_name,ra_deg,dec_deg,odd_day_ra_delta_deg,odd_day_dec_delta_deg,"
            "exposure_seconds,legacy_group,mandatory,placement,cadence\n"
            "EX.Pointings,one,shared,359,-20,2,0.5,35,8,true,before,\n"
            "EX.Pointings,two,shared,175,-30,0,0,45,8,false,before,\n"
        )
        (self.root / "targets.csv").write_text("program,target_id,field_id,ra_deg,dec_deg,active\n"
                                               "EX.Pointings,one,,359,-20,false\nEX.Pointings,two,,175,-30,false\n")
        folder = self.root / "obs/261204"
        folder.mkdir(parents=True)
        (folder / "night-plan.json").write_text(json.dumps({
            "night": "2026-12-04", "project": self.rules["project"], "wf_bands": ["H"], "dh_bands": ["J", "H"],
        }))
        science, _ = self.read("2026-12-04")
        recurring = science["EX.Pointings"]
        self.assertEqual((recurring["inheritBandsFrom"], recurring["bands"]), ("WF", ["H"]))
        self.assertEqual(science["DH"]["bands"], ["J", "H"])
        self.assertFalse(science["DH"]["groups"][0]["enabled"])
        self.assertEqual([(r["id"], r["name"], r["ra"], r["seconds"], r["mandatory"]) for r in recurring["targets"]],
                         [("one", "shared", 359, 35, True), ("two", "shared", 175, 45, False)])
        odd, _ = self.read("2026-12-05")
        row = odd["EX.Pointings"]["targets"][0]
        self.assertEqual((row["ra"], row["dec"]), (1, -19.5))


if __name__ == "__main__":
    unittest.main()
