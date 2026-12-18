"""Exercise the same generated profile and ledger used by the operator CLI."""
import csv
from datetime import date
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

GEN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GEN))
from create_project import build, config, history


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / "inputs"
        shutil.copytree(GEN / "example", self.inputs)
        self.spec = self.inputs / "requirements.json"
        self.output = self.root / "data"

    def configure(self, edit):
        spec = json.loads(self.spec.read_text())
        edit(spec)
        self.spec.write_text(json.dumps(spec))

    def test_generated_editor_matches_refresh_and_preserves_target_bindings(self):
        def edit(spec):
            spec["programs"]["Alerts"] = dict(spec["programs"]["Deep"], kind="temp")
            spec["target_columns"] = {"legacy_group": "bundle_id"}
        self.configure(edit)
        targets = self.inputs / "targets.csv"
        with targets.open(newline="") as source:
            original = list(csv.reader(source))
        with targets.open("w", newline="") as dest:
            writer = csv.writer(dest)
            writer.writerow(original[0] + ["bundle_id"])
            writer.writerows(row + [""] for row in original[1:])
            writer.writerows([["Alerts", "T1", 45, -30, 8], ["Alerts", "T2", 46, -30, 8]])
        for spec, destination in [(self.spec, self.output), (self.output / "raw/replay.json", self.root / "replay")]:
            info = build(spec, destination)
            editor = Path(info["editor"])
            self.assertEqual(editor, destination / "survey-editor.html")
            original_page = editor.read_text()
            payload = re.search(r'<script id="project-data" type="application/json">(.*?)</script>', original_page)
            settings = json.loads(payload.group(1))["baseline"]
            self.assertEqual(settings["timezone"], "America/Santiago")
            self.assertEqual([(p["id"], p["bands"]) for p in settings["sciencePrograms"]],
                             [("Wide", ["g", "r", "i"]), ("Deep", ["i"])])
            self.assertEqual([(t["name"], t["group"]) for t in settings["catalog"]], [("T1", 8), ("T2", 8)])
            self.assertNotIn("survey-editor.html", (destination / "SHA256SUMS").read_text())
            subprocess.run([sys.executable, "-B", str(GEN.parent / "tools/temp_editor"), "--profile",
                            info["profile"], "--no-open"], capture_output=True, check=True)
            self.assertEqual(editor.read_text(), original_page)

    def test_bundled_plot_reference_survives_generation_and_replay(self):
        self.configure(lambda spec: spec.update(daily_plot_reference="builtin:wfst"))
        build(self.spec, self.output)
        replay = self.output / "raw/replay.json"
        self.assertEqual(json.loads(replay.read_text())["daily_plot_reference"], "builtin:wfst")
        replica = self.root / "replica"
        build(replay, replica)
        for root in (self.output, replica):
            self.assertEqual(json.loads((root / "project.json").read_text())["daily_plot_reference"], "builtin:wfst")
            self.assertEqual(list((root / "raw").rglob("*.npz")), [])

    def test_night_sun_altitude_is_preserved_and_validated(self):
        self.configure(lambda spec: spec.update(night_sun_altitude_deg=-18.5))
        build(self.spec, self.output)
        profile = json.loads((self.output / "project.json").read_text())
        self.assertEqual(profile["night_sun_altitude_deg"], -18.5)
        for invalid in [-91, 91, True]:
            with self.subTest(invalid=invalid):
                self.configure(lambda spec: spec.update(night_sun_altitude_deg=invalid))
                with self.assertRaisesRegex(ValueError, "night_sun_altitude_deg"):
                    build(self.spec, dry_run=True)

    def test_project_adapter_is_packaged_and_replays_without_running_it(self):
        adapter = self.inputs / "read_night.py"
        adapter.write_text("raise RuntimeError('adapter ran during generation')\n")
        pattern = r"camera_(?P<night>\d{4}-\d{2}-\d{2})\.fits"
        self.configure(lambda spec: spec.update(nightly_log_adapter=adapter.name,
                                                nightly_log_filename_pattern=pattern,
                                                nightly_log_date_format="%Y-%m-%d"))
        build(self.spec, dry_run=True)
        build(self.spec, self.output)
        adapter_source = adapter.read_bytes()
        self.inputs.rename(self.root / "old inputs")
        replica = self.root / "replica"
        build(self.output / "raw/replay.json", replica)
        for project in (self.output, replica):
            profile = json.loads((project / "project.json").read_text())
            self.assertEqual(profile["nightly_log_adapter"], "tools/read_night.py")
            self.assertEqual(profile["nightly_log_filename_pattern"], pattern)
            self.assertEqual(profile["nightly_log_date_format"], "%Y-%m-%d")
            self.assertEqual((project / profile["nightly_log_adapter"]).read_bytes(), adapter_source)
            self.assertTrue((project / "raw/nightly/.gitkeep").is_file())

    def test_build_then_replay_after_removing_original_inputs(self):
        self.output.mkdir()
        info = build(self.spec, self.output)
        self.assertEqual((info["targets"], info["exposure_rows"]), (7, 4))
        profile, targets = config.load(self.output / "project.json")
        result = history.report(profile, targets, self.output / profile["exposures"], date(2023, 12, 1))
        rows = {(r["program"], r["target_id"]):r for r in result["rows"]}
        first = rows["Wide", "F000001"]
        self.assertEqual((first["accepted_exposures"], first["visit_nights"], first["due_by"]), (2, 1, "2023-12-05"))
        self.assertEqual(rows["Deep", "South-A"]["visit_nights"], 0)
        self.inputs.rename(self.root / "moved")
        replica = self.root / "replica"
        build(self.output / "raw/replay.json", replica)
        for name in ("project.json","targets.csv","logs/exposures.csv","catalogs/tiles/v1/catalog.csv","groups/tiles/v1.csv"):
            self.assertEqual((self.output/name).read_bytes(), (replica/name).read_bytes())

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_git_keeps_log_directories_and_ignores_exposure_contents(self):
        original = self.inputs / "observations.csv"
        for filename in (".gitkeep", ".gitignore", "night [1].csv"):
            # Each variant carries identical exposure IDs, which the engine deduplicates.
            shutil.copyfile(original, self.inputs / filename)
        self.configure(lambda spec: spec.update(exposures=[".gitkeep", ".gitignore", "night [1].csv"]))
        build(self.spec, self.output)
        replay = json.loads((self.output / "raw/replay.json").read_text())
        subprocess.run(["git", "init", "-q"], cwd=self.output, check=True)
        self.assertTrue((self.output / ".gitignore").is_file())
        subprocess.run(["git", "add", "."], cwd=self.output, check=True)
        listed = subprocess.check_output(["git", "ls-files", "-z"], cwd=self.output)
        tracked = set(listed.decode().split("\0"))
        self.assertNotIn("survey-editor.html", tracked)
        self.assertIn("logs/.gitkeep", tracked)
        self.assertIn("obs/.gitkeep", tracked)
        self.assertNotIn("logs/exposures.csv", tracked)
        for relative in replay["exposures"]:
            path = Path("raw") / relative
            self.assertEqual((self.output / path).read_bytes(), original.read_bytes())
            self.assertNotIn(path.as_posix(), tracked)
            self.assertIn((path.parent / ".gitignore").as_posix(), tracked)
        for key in ("targets", "exposure_mapping"):
            self.assertIn(f"raw/{replay[key]}", tracked)

    def test_planning_configured_with_instrument_and_default_site(self):
        self.configure(lambda spec: spec.pop("site"))
        result = build(self.spec, self.output)
        self.assertTrue(result["planning_configured"])
        self.assertNotIn("site", json.loads((self.output / "project.json").read_text()))
        for empty in (None, {}):
            with self.subTest(site=empty):
                self.configure(lambda spec: spec.update(site=empty))
                self.assertTrue(build(self.spec, dry_run=True)["planning_configured"])

    def test_empty_history_and_mapped_coordinates(self):
        (self.inputs / "custom.csv").write_text("program,object,RA,Dec\nDeep,new,12,30\n")
        def edit(spec):
            for key in ("grids","all_grid_targets","exposures","exposure_mapping","site","instrument","complete_nights"):
                del spec[key]
            del spec["programs"]["Wide"]
            spec.update(targets="custom.csv",target_columns={"target_id":"object","ra_deg":"RA","dec_deg":"Dec"},
                        request_store="operations/temp.sqlite3")
        self.configure(edit)
        dry = build(self.spec, self.output, dry_run=True)
        self.assertFalse(self.output.exists())
        self.assertFalse(dry["planning_configured"])
        self.assertEqual(dry["complete_nights"], 0)
        build(self.spec, self.output)
        with (self.output / "logs/exposures.csv").open() as f:
            self.assertEqual(list(csv.DictReader(f)), [])
        profile, targets = config.load(self.output / "project.json")
        self.assertEqual((profile["request_store"], targets[0]["ra_deg"]), ("operations/temp.sqlite3", 12))

    def test_request_store_cannot_overlap_generated_files(self):
        for path in ("SHA256SUMS", "SHA256SUMS/requests.db", "project.json", "logs", "survey-editor.html"):
            with self.subTest(path=path):
                self.configure(lambda spec: spec.update(request_store=path))
                with self.assertRaisesRegex(ValueError, "collides"):
                    build(self.spec, self.output)
                self.assertFalse(self.output.exists())

    def test_invalid_input_and_existing_project(self):
        self.output.mkdir()
        with (self.inputs / "targets.csv").open("a") as f:
            f.write("Deep,South-A,50,-30\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            build(self.spec, self.output)
        self.assertEqual(list(self.output.iterdir()), [])
        marker = self.output / "project.json"
        marker.write_text("existing data")
        with self.assertRaisesRegex(ValueError, "empty"):
            build(self.spec, self.output)
        self.assertEqual(marker.read_text(), "existing data")
