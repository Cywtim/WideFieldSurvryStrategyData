"""Project-scoped data and nightly settings for the shared temp editor."""

import json
import re
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_data import load_project


class ProjectDataTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.profile = self.root / "project.json"
        profile = {
            "schema_version": 1, "project": "South", "revision": "a", "timezone": "Pacific/Honolulu",
            "night_boundary_hour": 14, "instrument": {"min_altitude_deg": 24},
            "targets": "sources.csv",
            "grids": {"north": {"catalog": "north.csv"}, "south": {"catalog": "south.csv"}},
            "programs": {
                "survey": {"kind": "wide", "bands": ["J", "H"], "grid": "north",
                           "exposure_seconds": 20, "exposures_per_band": 1},
                "alerts": {"kind": "temp", "bands": ["H"], "grid": "south",
                           "exposure_seconds": 45, "exposures_per_band": 2},
            },
        }
        self.profile.write_text(json.dumps(profile))
        for name, dec in (("north", "15"), ("south", "-40")):
            (self.root / f"{name}.csv").write_text(f"field_id,ra_deg,dec_deg\nN01,80,{dec}\n")
        (self.root / "sources.csv").write_text(
            "program,target_id,field_id,ra_deg,dec_deg,active\n"
            "survey,survey-field,N01,,,true\n"
            "alerts,active-alert,N01,,,true\n"
            "alerts,disabled-alert,,10,-4,false\n"
        )

    def test_named_grid_and_program_recipe(self):
        data = load_project(self.profile, "2026-12-04")
        self.assertEqual(data["grids"]["north"]["N01"], [80, 15])
        self.assertEqual(data["grids"]["south"]["N01"], [80, -40])
        self.assertEqual(len(data["catalog"]), 1)
        target, = data["catalog"]
        self.assertEqual((target["name"], target["field"], target["gridName"], target["dec"]),
                         ("active-alert", "N01", "south", -40))
        self.assertEqual((target["bands"], target["seconds"], target["count"]), (["H"], 45, 2))
        self.assertEqual((data["bands"], data["nightBands"], data["reservedGroups"]), (["J", "H"], ["J", "H"], []))
        self.assertEqual(data["window"]["start"], "2026-12-04T14:00:00")

    def test_saved_bands_window_and_exclusion_apply_only_to_the_selected_night(self):
        folder = self.root / "obs/261204"
        folder.mkdir(parents=True)
        (folder / "night-plan.json").write_text(json.dumps({
            "project": "South", "night": "2026-12-04", "wf_bands": ["J"],
            "start_utc": "2026-12-05T05:00:00Z", "end_utc": "2026-12-05T15:00:00Z",
            "nightly_temp_selection": {"excluded_target_ids": ["active-alert"]},
        }))
        data = load_project(self.profile, "2026-12-04")
        self.assertEqual(data["nightBands"], ["J"])
        self.assertEqual(data["window"]["start"], "2026-12-04T19:00:00")
        self.assertEqual(data["window"]["end"], "2026-12-05T05:00:00")
        self.assertEqual(data["catalog"][0]["state"], "skip")
        self.assertEqual(load_project(self.profile, "2026-12-05")["catalog"][0]["state"], "default")

    def test_stable_entry_and_explicit_snapshot(self):
        cli = [sys.executable, "-B", str(Path(__file__).resolve().parents[1]), "--profile", str(self.profile)]
        folder = self.root / "obs/261204"
        folder.mkdir(parents=True)
        (folder / "night-plan.json").write_text(json.dumps({
            "project": "South", "night": "2026-12-04", "wf_bands": ["H"],
        }))
        def payload(path):
            match = re.search(r'<script id="project-data" type="application/json">(.*?)</script>', path.read_text())
            return json.loads(match.group(1))

        result = subprocess.run(cli + ["--night", "2026-12-05", "--no-open"], capture_output=True, text=True, check=True)
        entry = self.root / "survey-editor.html"
        self.assertIn(entry.resolve().as_uri() + "#night=2026-12-05", result.stdout)
        bundle = payload(entry)
        self.assertEqual(bundle["baseline"]["nightBands"], ["J", "H"])
        self.assertEqual(bundle["nights"]["2026-12-04"]["nightBands"], ["H"])
        self.assertFalse((self.root / "obs/trials").exists())
        snapshot = self.root / "dec04.html"
        subprocess.run(cli + ["--output", str(snapshot), "--night", "2026-12-04"], capture_output=True, check=True)
        self.assertEqual(payload(snapshot)["night"], "2026-12-04")

    def test_coordinate_only_project(self):
        profile = json.loads(self.profile.read_text())
        profile.pop("grids")
        profile["programs"].pop("survey")
        profile["programs"]["alerts"].pop("grid")
        self.profile.write_text(json.dumps(profile))
        (self.root / "sources.csv").write_text("program,target_id,ra_deg,dec_deg\nalerts,coord,66,-15\n")
        data = load_project(self.profile, "2026-12-04")
        self.assertIsNone(data["defaultGrid"])
        self.assertEqual(data["grids"], {})
        self.assertEqual((data["catalog"][0]["ra"], data["catalog"][0]["dec"]), (66, -15))
        self.assertEqual(data["bands"], ["H"])


if __name__ == "__main__":
    unittest.main()
