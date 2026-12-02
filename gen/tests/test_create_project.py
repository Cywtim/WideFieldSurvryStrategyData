"""Exercise the same generated profile and ledger used by the operator CLI."""
import csv
from datetime import date
import json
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
        shutil.copyfile(GEN.parent / ".gitignore", self.output / ".gitignore")
        subprocess.run(["git", "add", "."], cwd=self.output, check=True)
        listed = subprocess.check_output(["git", "ls-files", "-z"], cwd=self.output)
        tracked = set(listed.decode().split("\0"))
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
        for path in ("SHA256SUMS", "SHA256SUMS/requests.db", "project.json", "logs"):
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
