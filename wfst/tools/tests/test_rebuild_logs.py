"""Exercise the WFST reader with small first-sheet workbooks and an isolated archive."""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import rebuild_logs as logs


COLUMNS = ["ID", "Object", "Filter", "ExposureTime", "RA", "Dec",
           "FWHM", "Ellipticity", "Background", "N_Sources", "Comment"]


def exposure(identifier, name="field", ra="100", comment=""):
    return [identifier, name, "g", "30", ra, "0", "1", "0.1", "400", "1000", comment]


def workbook(path, rows):
    # Name the first tab sheet2 on disk, as happens after spreadsheet tabs move.
    doc = Element("worksheet", xmlns=logs.XLS[1:-1])
    data = SubElement(doc, "sheetData")
    for number, values in enumerate(rows, 1):
        row = SubElement(data, "row", r=str(number))
        for index, value in enumerate(values):
            ref = f"{chr(ord('A') + index)}{number}"
            cell = SubElement(row, "c", r=ref, t="inlineStr")
            SubElement(SubElement(cell, "is"), "t").text = value
    with ZipFile(path, "w") as book:
        book.writestr("xl/workbook.xml",
                      f'<workbook xmlns="{logs.XLS[1:-1]}" xmlns:r="{logs.REL[1:-1]}">'
                      '<sheets><sheet name="log" r:id="r2"/></sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels",
                      f'<Relationships><Relationship Id="r2" Type="{logs.REL[1:-1]}/worksheet" '
                      'Target="/xl/worksheets/sheet2.xml"/></Relationships>')
        book.writestr("xl/worksheets/sheet2.xml", tostring(doc, encoding="utf-8"))


class WFSTLogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = self.root / "raw" / "nightly"
        self.raw.mkdir(parents=True)
        self.incoming = self.root / "WFST_261202.xlsx"
        self.output = self.root / "candidate"
        self.root.joinpath("project.json").write_text(json.dumps(
            {"project": "WFST", "exposures": "logs/exposures.csv", "programs": {"WF": {"bands": ["g"]}}}))
        aliases = {"field": [("WF", "42", "wide", "v1", [("nominal", 100, 0)])]}
        self.enter(patch.object(logs, "ROOT", self.root))
        self.enter(patch.object(logs, "target_positions", return_value=aliases))
        # Group summaries and rendering have separate integration tests.
        products = ModuleType("nightly_products")
        products.write_products = lambda *args, **kwargs: ({}, {})
        self.enter(patch.dict(sys.modules, nightly_products=products))

    def enter(self, manager):
        manager.start()
        self.addCleanup(manager.stop)

    def csv(self, name, rows):
        with (self.raw / name).open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(["", *COLUMNS])
            for index, row in enumerate(rows):
                writer.writerow([index, *row])

    def test_overlay_priority_missing_coordinates_provenance_and_cumulative_output(self):
        self.csv("WFST_261201.csv", [exposure("SCI261201_22_00_00")])
        self.csv("WFST_261202.csv", [exposure("SCI261202_20_00_00", name="stale")])
        workbook(self.incoming, [COLUMNS, exposure("SCI261202_22_00_00", ra=""),
                                exposure("SCI261203_01_00_00"), exposure("DARK_1", name="dark")])
        summary = logs.rebuild(self.output, self.incoming)
        self.assertEqual(summary["archive_path"], "raw/nightly/WFST_261202.xlsx")
        night = summary["nightly_result"]
        self.assertEqual((night["input_rows"], night["accepted"], night["skipped_missing_coordinates"],
                          night["non_science"]), (2, 1, 1, 1))
        self.assertEqual(summary["ledger_rows"], 2)
        self.assertEqual([row["ID"] for row in logs.csv_rows(self.output / "observations.csv")],
                         ["SCI261201_22_00_00", "SCI261203_01_00_00", "DARK_1"])
        self.assertEqual([row[""] for row in logs.csv_rows(self.output / "night.csv")], ["1", "2"])
        self.assertEqual(list(logs.csv_rows(self.output / "exposures.csv"))[-1]["source_row"], "3")
        self.assertFalse((self.raw / self.incoming.name).exists())
        self.assertEqual(len(list(self.raw.iterdir())), 2)

    def test_group_matrices_replay_archived_nights_and_replace_corrected_cells(self):
        config_path = self.root / "project.json"
        profile = json.loads(config_path.read_text())
        profile["programs"]["WF"].update(grid="wide", bands=["g", "H-alpha"])
        profile["grids"] = {"wide": {"groups": "members.csv", "version": "v2", "group_version": "custom"}}
        config_path.write_text(json.dumps(profile))
        (self.root / "members.csv").write_text("field_id,group\n1,A\n2,A\n3,B\n")

        # The submitted middle night is newer than the empty night, older than
        # an existing archive night, and has a stale alternative CSV source.
        self.csv("WFST_261203.csv", [exposure("SCI261203_23_00_00", name="WF3sci")])
        self.csv("WFST_261201.csv", [])
        self.csv("WFST_261202.csv", [exposure("SCI261202_23_00_00", name="WF3sci")])
        incoming = exposure("SCI261202_23_01_00", name="WF2sci-M31")
        incoming[2] = "H-alpha"
        workbook(self.incoming, [COLUMNS, incoming, exposure("SCI261203_01_00_00", name="focus-WF1sci")])
        result = logs.rebuild(self.output, self.incoming)
        expected_columns = ["group", "261203", "261202", "261201"]
        def matrix(output, band):
            path = output / f"sci_summary_{band}.csv"
            with path.open() as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, expected_columns)
                return {r["group"]: [r[d] for d in expected_columns[1:]] for r in reader}

        self.assertEqual(result["products"]["sci_summary_H-alpha.csv"],
                         "logs/groups/custom/sci_summary_H-alpha.csv")
        self.assertEqual(matrix(self.output, "g"), {"A": ["", "0.5", ""], "B": ["1.0", "", ""]})
        self.assertEqual(matrix(self.output, "H-alpha"), {"A": ["", "0.5", ""], "B": ["", "", ""]})

        # Replace this night with a correctly declared empty workbook. Products
        # from a standalone replay must also reflect that choice after archiving.
        workbook(self.incoming, [COLUMNS])
        corrected = self.root / "corrected"
        logs.rebuild(corrected, self.incoming)
        shutil.copyfile(self.incoming, self.raw / self.incoming.name)
        replayed = self.root / "replayed"
        logs.rebuild(replayed)
        for band in ("g", "H-alpha"):
            self.assertEqual((corrected / f"sci_summary_{band}.csv").read_bytes(),
                             (replayed / f"sci_summary_{band}.csv").read_bytes())
            self.assertEqual(matrix(replayed, band)["A"], ["", "", ""])
        self.assertEqual(matrix(replayed, "g")["B"], ["1.0", "", ""])

    def test_correctly_declared_header_only_night(self):
        workbook(self.incoming, [COLUMNS])
        result = logs.rebuild(self.output, self.incoming)
        self.assertEqual((result["empty_sources"], result["nightly_result"]["input_rows"]), (1, 0))
        self.assertEqual(list(logs.csv_rows(self.output / "night.csv")), [])

    def test_archive_validation_and_conflicts_leave_no_snapshot(self):
        cases = [([], "no header"), ([["no", "survey", "columns"]], "distinct column"),
                 ([COLUMNS, exposure("SCI261201_21_00_00")], "Night mismatch"),
                 ([COLUMNS, exposure("SCIbad")], "Invalid WFST exposure ID"),
                 ([COLUMNS, exposure("SCI261202_21_00_00"), exposure("SCI261202_21_00_00", ra="101")],
                  "Conflicting exposure")]
        for rows, message in cases:
            with self.subTest(message=message):
                workbook(self.incoming, rows)
                with self.assertRaisesRegex(ValueError, message):
                    logs.rebuild(self.output, self.incoming)
                self.assertFalse(self.output.exists())

    def test_native_delimiters_and_notebook_csv_give_equivalent_exposures(self):
        data = [exposure("SCI261202_23_00_00", comment="field viewed at 22:00, 2026-12-02"),
                exposure("SCI261203_01_12_00", name="not a survey target")]
        workbook(self.incoming, [COLUMNS, *data])
        original = logs.rebuild(self.output, self.incoming)
        old_log = list(logs.csv_rows(self.output / "exposures.csv"))[0]
        for seq, (ext, delimiter, indexed) in enumerate((("csv", ",", False), ("csv", ",", True),
                                                       ("TXT", "\t", False), ("txt", "|", False))):
            with self.subTest(ext=ext, delimiter=delimiter, indexed=indexed):
                source = self.incoming.with_suffix("." + ext)
                with source.open("w", encoding="utf-8-sig", newline="") as stream:
                    stream.write("\n")
                    writer = csv.writer(stream, delimiter=delimiter)
                    writer.writerow(([""] if indexed else []) + COLUMNS)
                    for idx, row in enumerate(data):
                        writer.writerow(([idx] if indexed else []) + row)
                stage = self.root / f"candidate-{seq}"
                result = logs.rebuild(stage, source)
                self.assertEqual(result["dispositions"], original["dispositions"])
                new_log = list(logs.csv_rows(stage / "exposures.csv"))[0]
                for key in logs.FIELDS:
                    if key not in {"source_path", "source_row"}:
                        self.assertEqual(new_log[key], old_log[key], key)
                self.assertEqual(new_log["source_row"], "3")
                self.assertEqual(list(logs.csv_rows(stage / "night.csv"))[0]["Comment"], data[0][-1])
                self.assertEqual(result["products"]["night.csv"], "logs/nightly/261202_observations.csv")

    def test_whitespace_txt_and_quotes(self):
        source = self.incoming.with_suffix(".txt")
        source.write_text(" ".join(COLUMNS) + "\n"
                          + " ".join(exposure("SCI261202_22_00_00", comment="two words in comment")) + "\n"
                          + " ".join(exposure("SCI261202_22_01_00", name='"target with spaces"')) + "\n")
        _, rows = logs.nightly_table(source)
        self.assertEqual(rows[0][1]["Comment"], "two words in comment")
        self.assertEqual(rows[1][1]["Object"], "target with spaces")
        self.assertEqual(rows[1][1]["Comment"], "")
        self.assertEqual(logs.rebuild(self.output, source)["nightly_result"]["accepted"], 1)
        source.write_text("ID|Object|Filter\nnot|a|WFST header\n")
        with self.assertRaisesRegex(ValueError, "distinct column"):
            logs.rebuild(self.root / "invalid", source)
        self.assertFalse((self.root / "invalid").exists())

    def test_format_replacement_survives_next_night_and_offline_rebuild(self):
        workbook(self.raw / self.incoming.name, [COLUMNS, exposure("SCI261202_23_00_00")])
        source = self.incoming.with_suffix(".txt")
        source.write_text(" ".join(COLUMNS) + "\n" + " ".join(exposure("SCI261202_23_11_00")) + "\n")
        result = logs.rebuild(self.output, source)
        self.assertEqual(result["previous_archive_path"], "raw/nightly/WFST_261202.xlsx")
        self.assertEqual(result["archive_path"], "raw/nightly/WFST_261202.txt")
        (self.root / "logs").mkdir()
        shutil.copyfile(self.output / "nightly_sources.json", self.root / "logs/nightly_sources.json")
        shutil.copyfile(source, self.raw / source.name)
        for name, update in (("offline", None), ("following", self.root / "WFST_261203.csv")):
            if update:
                update.write_text(",".join(COLUMNS) + "\n")
            stage = self.root / name
            logs.rebuild(stage, update)
            self.assertEqual([r["exposure_id"] for r in logs.csv_rows(stage / "exposures.csv")],
                             ["SCI261202_23_11_00"])
        (self.raw / source.name).unlink()
        with self.assertRaisesRegex(ValueError, "Restore raw/nightly/WFST_261202.txt"):
            logs.rebuild(self.root / "lost")
        result = logs.rebuild(self.root / "restored", source)
        self.assertEqual(result["night"], "2026-12-02")

    def test_custom_profile_regex_and_bad_calendar(self):
        config = self.root / "alternative.json"
        profile = json.loads((self.root / "project.json").read_text())
        profile.update(nightly_log_filename_pattern=r"^Obs-(?P<night>[0-9-]{10})\.(?:CSV|TXT)$",
                       nightly_log_date_format="%Y-%m-%d")
        config.write_text(json.dumps(profile))
        with patch.dict(os.environ, {"SURVEY_STRATEGY_PROFILE": str(config)}):
            incoming = self.root / "obs-2026-12-02.CSV"
            incoming.write_text(",".join(COLUMNS) + "\n")
            result = logs.rebuild(self.output, incoming)
            self.assertEqual(result["archive_path"], "raw/nightly/obs-2026-12-02.CSV")
            with self.assertRaises(ValueError):
                logs.rebuild(self.root / "invalid", self.root / "obs-2026-02-30.txt")
            with self.assertRaisesRegex(ValueError, "filename must match"):
                logs.rebuild(self.root / "invalid", self.incoming)

    def test_update_preserves_prior_empty_nights(self):
        (self.root / "logs").mkdir()
        (self.root / "logs/nightly_import.csv").write_text("night,input_rows\n2026-12-01,0\n")
        workbook(self.incoming, [COLUMNS])
        with self.assertRaisesRegex(ValueError, "2026-12-01"):
            logs.rebuild(self.output, self.incoming)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
