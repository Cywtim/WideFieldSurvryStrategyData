"""Build the WFST exposure snapshot from this bundle's local nightly archive."""
import argparse
import csv
import json
import math
import os
import re
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
ZONE = ZoneInfo("Asia/Shanghai")
TOLERANCE_DEG = 0.04
WORKBOOK_SUBSTITUTIONS = {
    "260415": "WFST_260415.csv contains the same observations as WFST_260416.csv. Use the original April 15 workbook."
}
FIELDS = ["exposure_id", "observed_at", "program", "target_id", "band", "seconds", "quality",
          "project", "grid", "grid_version", "source_path", "source_row", "source_object",
          "ra_deg", "dec_deg", "association_position", "separation_deg"]
DISPOSITIONS = ["accepted", "rejected", "pending", "focus", "unmapped_alias",
                "outside_geometry", "ambiguous_geometry", "unconfigured_band", "duplicate"]


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        yield from csv.DictReader(source)


def worksheet_rows(path):
    # The reviewed replacement workbook uses the first worksheet and one header row.
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(path) as book:
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            doc = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
            strings = ["".join(t.text or "" for t in node.iter(ns+"t")) for node in doc.findall(ns+"si")]
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
    headers = {}
    for row in sheet.find(ns+"sheetData"):
        cells = {}
        for cell in row.findall(ns+"c"):
            column = re.sub(r"\d", "", cell.get("r"))
            value = cell.findtext(ns+"v", "")
            if cell.get("t") == "s" and value:
                value = strings[int(value)]
            if cell.get("t") == "inlineStr":
                value = "".join(t.text or "" for t in cell.iter(ns+"t"))
            cells[column] = value
        if not headers:
            headers = cells
            continue
        record = {label: cells.get(column, "") for column, label in headers.items()}
        if record.get("ID", "").startswith("SCI") and record.get("RA") and record.get("Dec"):
            yield int(row.get("r")), record


def separation(a, d, b, e):
    degrees = math.pi / 180
    value = (math.sin((e-d)*degrees/2)**2 +
             math.cos(d*degrees)*math.cos(e*degrees)*math.sin((b-a)*degrees/2)**2)
    return math.degrees(2 * math.asin(math.sqrt(max(0., min(1., value)))))


def target_positions(profile):
    """Associate only named members and documented nominal/dither positions."""
    aliases = defaultdict(list)
    fields = {}
    refs = {}
    for grid, ref in profile["grids"].items():
        refs[grid] = ref["version"]
        fields[grid] = {r["field_id"]: (float(r["ra_deg"]), float(r["dec_deg"]))
                        for r in csv_rows(ROOT / ref["catalog"])}
    # Trusted local WFST dictionary; values are field width along RA, in radians.
    widths = np.load(ROOT/"raw/grid/w_fov_changed.npy", allow_pickle=True).item()
    for target in csv_rows(ROOT / profile["targets"]):
        program, key = target["program"], target["target_id"]
        if program not in ("WF", "DH"):
            continue
        grid = profile["programs"][program]["grid"]
        ra, dec = fields[grid][target["field_id"]]
        if program == "WF":
            shifted = (ra + math.degrees(widths[int(target["field_id"])] * 1.02 / 3)) % 360
            base = f"WF{key}sci"
            nominal = ("nominal", ra, dec)
            dither = ("legacy-east-dither", shifted, dec)
            for suffix, points in (("", [nominal, dither]), ("-1", [nominal]), ("-2", [dither])):
                aliases[base+suffix].append((program, key, grid, refs[grid], points))
        elif target["log_name"]:
            aliases[target["log_name"]].append((program, key, grid, refs[grid], [("corrected", ra, dec)]))
    active_targets = {(r["program"], r["target_id"]) for r in csv_rows(ROOT / profile["targets"])}
    for ex in csv_rows(ROOT/"catalogs/extra-notebook-v1/catalog.csv"):
        program, key = ex["program"], ex["target_id"]
        if (program, key) not in active_targets:
            continue
        ra, dec = float(ex["ra_deg"]), float(ex["dec_deg"])
        points = [("base", ra, dec)]
        dra, ddec = float(ex["odd_day_ra_delta_deg"]), float(ex["odd_day_dec_delta_deg"])
        if dra or ddec:
            points.append(("notebook-odd-offset", (ra+dra)%360, dec+ddec))
        aliases[ex["source_name"]].append((program, key, "", "", points))
    return aliases


def qc(row):
    try:
        e, f, sky, stars = [float(row[k]) for k in ("Ellipticity","FWHM","Background","N_Sources")]
    except (KeyError, TypeError, ValueError):
        return "pending"
    if not all(map(math.isfinite, (e, f, sky, stars))):
        return "pending"
    return "accepted" if e < .15 and f < 2.5 and sky < 7000 and stars > 700 else "rejected"


def classify(row, aliases, policy):
    name = row["Object"].strip()
    if name.lower().startswith("focus"):
        return "focus", None
    if name not in aliases:
        return "unmapped_alias", None
    ra, dec = float(row["RA"]), float(row["Dec"])
    if not (math.isfinite(ra) and 0 <= ra < 360 and -90 <= dec <= 90):
        return "outside_geometry", None
    matches = []
    for program, key, grid, version, points in aliases[name]:
        delta, position = min((separation(ra, dec, a, d), label) for label, a, d in points)
        if delta <= TOLERANCE_DEG:
            matches.append((program, key, grid, version, position, delta))
    if not matches:
        return "outside_geometry", None
    if len(matches) != 1:
        return "ambiguous_geometry", None
    program, key, grid, version, position, delta = matches[0]
    band = row["Filter"].strip()
    if band not in policy[program]["bands"]:
        return "unconfigured_band", None
    seconds = float(row["ExposureTime"])
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid exposure duration")
    quality = qc(row)
    return quality, dict(program=program, target_id=key, band=band, seconds=seconds,
                         quality=quality, grid=grid, grid_version=version,
                         source_object=name, ra_deg=row["RA"], dec_deg=row["Dec"],
                         association_position=position, separation_deg=f"{delta:.8f}")


def rebuild(output):
    # Build all outputs together before publishing the new snapshot directory.
    output = output.resolve()
    if output.exists():
        raise ValueError(f"Select a new output directory: {output}")
    profile = json.loads((ROOT/"project.json").read_text(encoding="utf-8"))
    aliases = target_positions(profile)
    sources = sorted(f for f in (ROOT/"raw/nightly").glob("WFST_*.csv") if re.fullmatch(r"WFST_\d{6}", f.stem))
    if not sources:
        raise ValueError("No archived nights")
    seen, total = {}, Counter()
    programs = defaultdict(Counter)
    matched_positions = Counter()
    nightly = []
    substitutions = []
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        stage = Path(scratch)/"ready"
        stage.mkdir()
        with (stage/"exposures.csv").open("w", newline="", encoding="utf-8") as log:
            writer = csv.DictWriter(log, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            for nominal in sources:
                stamp = nominal.stem[5:]
                source = nominal
                if stamp in WORKBOOK_SUBSTITUTIONS:
                    source = nominal.with_suffix(".xlsx")
                    rows = worksheet_rows(source)
                else:
                    rows = enumerate(csv_rows(source), 2)
                counts = Counter()
                for line, row in rows:
                    exposure_id = row["ID"].strip()
                    when = datetime.strptime(exposure_id, "SCI%y%m%d_%H_%M_%S").replace(tzinfo=ZONE)
                    observing_night = (when - timedelta(hours=12)).strftime("%y%m%d")
                    if observing_night != stamp:
                        raise ValueError(f"Night mismatch at {source.name}:{line}")
                    identity = tuple(row.get(k) for k in ("Object","Filter","ExposureTime","RA","Dec","Ellipticity","FWHM","Background","N_Sources"))
                    if exposure_id in seen:
                        if seen[exposure_id] != identity:
                            raise ValueError(f"Conflicting exposure {exposure_id} at {source.name}:{line}")
                        counts["duplicate"] += 1
                        continue
                    seen[exposure_id] = identity
                    why, record = classify(row, aliases, profile["programs"])
                    counts[why] += 1
                    if record:
                        writer.writerow(dict(record, exposure_id=exposure_id,
                                             observed_at=when.astimezone(timezone.utc).isoformat(),
                                             project=profile["project"], source_path=source.relative_to(ROOT).as_posix(), source_row=line))
                        programs[record["program"]][why] += 1
                        matched_positions[record["association_position"]] += 1
                n = sum(counts.values())
                total.update(counts)
                nightly.append(dict(night=datetime.strptime(stamp, "%y%m%d").date().isoformat(),
                                    source=source.relative_to(ROOT).as_posix(), input_rows=n,
                                    **{k:counts[k] for k in DISPOSITIONS}))
                if stamp in WORKBOOK_SUBSTITUTIONS:
                    substitutions.append(dict(archived_derivative=nominal.relative_to(ROOT).as_posix(),
                                              canonical_source=source.relative_to(ROOT).as_posix(),
                                              archived_derivative_rows=sum(1 for _ in csv_rows(nominal)),
                                              recovered_rows=n, reason=WORKBOOK_SUBSTITUTIONS[stamp]))
        with (stage/"nightly_import.csv").open("w", encoding="utf-8", newline="") as csv_file:
            csv_writer = csv.DictWriter(csv_file, fieldnames=["night","source","input_rows",*DISPOSITIONS], lineterminator="\n")
            csv_writer.writeheader()
            csv_writer.writerows(nightly)
        summary = dict(project=profile["project"], first_night=nightly[0]["night"], last_night=nightly[-1]["night"],
                       archived_nights=len(nightly), selected_input_rows=sum(total.values()),
                       empty_sources=sum(r["input_rows"] == 0 for r in nightly),
                       ledger_rows=sum(total[k] for k in ("accepted","rejected","pending")),
                       dispositions={k:total[k] for k in DISPOSITIONS}, matched_by_program=programs,
                       matched_positions=matched_positions, substitutions=substitutions,
                       association_tolerance_deg=TOLERANCE_DEG, id_timezone=str(ZONE),
                       quality_rule="Notebook plotting cuts: Ellipticity < 0.15, FWHM < 2.5, Background < 7000, N_Sources > 700. Missing or nonfinite evidence is pending.")
        (stage/"import_summary.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
        os.rename(stage, output)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="New directory for the rebuilt snapshot")
    print(json.dumps(rebuild(parser.parse_args().output_dir), indent=2))
