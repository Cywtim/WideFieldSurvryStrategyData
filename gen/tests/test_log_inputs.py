"""Exposure sources may be absent, raw local exports or canonical CSVs."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from log_inputs import EXPOSURE_COLUMNS, write_logs


class LogInputsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.dest = self.base / "logs" / "exposures.csv"
        self.record = {
            "exposure_id": "local-001", "observed_at": "2026-12-01T19:00:00Z",
            "program": "deep", "target_id": "M-1", "band": "z",
            "seconds": "35", "quality": "accepted",
        }

    def source(self, filename, fields, *rows):
        with (self.base / filename).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fields)
            writer.writeheader()
            writer.writerows(rows)
        return filename

    def build(self, sources, mapping=None):
        return write_logs(sources, mapping, self.dest, lambda s: self.base / s, project="test-night")

    def rows(self):
        with self.dest.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_no_logs(self):
        self.assertEqual(self.build([]), 0)
        self.assertEqual(self.dest.read_text().strip().split(","), list(EXPOSURE_COLUMNS))

    def test_merge_preserves_evidence_and_duplicate_ids(self):
        first = self.source("a.csv", [*EXPOSURE_COLUMNS, "project", "grid_version", "source_path"],
                            dict(self.record, project="test-night", grid_version="v2", source_path="../night01.csv"))
        second = self.source("b.csv", [*EXPOSURE_COLUMNS, "notes"], dict(self.record, notes="note,\n line"))
        self.assertEqual(self.build([first, second]), 2)
        a, b = self.rows()
        self.assertEqual((a["source_path"], a["grid_version"]), ("../night01.csv", "v2"))
        self.assertEqual((b["notes"], b["project"], b["grid_version"]), ("note,\n line", "test-night", ""))
        self.assertEqual(a["exposure_id"], b["exposure_id"])

    def test_mapping_and_naive_input_timezone(self):
        columns = {key: key.upper() for key in EXPOSURE_COLUMNS}
        (self.base / "spec.json").write_text(json.dumps({"columns": columns,
            "quality": {"good": "accepted"}, "timezone": "Asia/Shanghai"}))
        for name in ("one.csv", "two.csv"):
            raw = {columns[k]: v for k, v in self.record.items()}
            raw["QUALITY"], raw["OBSERVED_AT"] = "good", "2026-12-02T00:00:00"
            self.source(name, raw.keys(), raw)
        self.assertEqual(self.build(["one.csv", "two.csv"], "spec.json"), 2)
        self.assertEqual(self.rows()[0]["observed_at"], "2026-12-01T16:00:00+00:00")

    def test_invalid_second_file_and_existing_output(self):
        first = self.source("valid.csv", EXPOSURE_COLUMNS, self.record)
        broken = self.source("bad.csv", EXPOSURE_COLUMNS, dict(self.record, quality="unknown"))
        with self.assertRaisesRegex(ValueError, r"bad.csv, line 2"):
            self.build([first, broken])
        self.assertFalse(self.dest.exists())
        self.dest.write_text("old output")
        with self.assertRaises(FileExistsError):
            self.build(first)
        self.assertEqual(self.dest.read_text(), "old output")
