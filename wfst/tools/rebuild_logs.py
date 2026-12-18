"""Build the WFST exposure snapshot from this bundle's local nightly archive."""
import argparse
import csv
import json
import math
import os
import posixpath
import re
import shlex
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

import numpy as np

from nightly_products import WFGroupCoverage
from wfst_strategy.dither_policy import wf_dither_policies, shifted_radians


ROOT = Path(__file__).resolve().parents[1]
ZONE = ZoneInfo("Asia/Shanghai")
TOLERANCE_DEG = 0.04
WORKBOOK_SUBSTITUTIONS = {
    "260415": "WFST_260415.csv contains the same observations as WFST_260416.csv. Use the original April 15 workbook."
}
DEFAULT_NIGHT_PATTERN = r"^WFST_(?P<night>[0-9]{6})\.(?:xlsx|csv|txt)$"
FORMAT_PRIORITY = (".xlsx", ".csv", ".txt")
REQUIRED_COLUMNS = {"ID", "Object", "Filter", "ExposureTime", "RA", "Dec"}
XLS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
# Common Excel/pandas representations of a missing coordinate.
MISSING_COORDINATE = {"", "#N/A", "#NA", "#N/A N/A", "N/A", "NA", "NULL", "NAN", "NONE",
                      "<NA>", "-NAN", "-1.#IND", "1.#IND", "-1.#QNAN", "1.#QNAN"}
FIELDS = ["exposure_id", "observed_at", "program", "target_id", "band", "seconds", "quality",
          "project", "grid", "grid_version", "source_path", "source_row", "source_object",
          "ra_deg", "dec_deg", "association_position", "separation_deg"]
DISPOSITIONS = ["accepted", "rejected", "pending", "focus", "unmapped_alias",
                "outside_geometry", "ambiguous_geometry", "unconfigured_band", "non_science", "duplicate"]


def check_columns(path, header):
    missing = REQUIRED_COLUMNS.difference(header)
    if missing or len(header) != len(set(header)):
        raise ValueError(f"{path.name}: expected distinct column names including {', '.join(sorted(REQUIRED_COLUMNS))}")


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        yield from csv.DictReader(source, strict=True)


def first_worksheet(book):
    workbook = ElementTree.fromstring(book.read("xl/workbook.xml"))
    rels = ElementTree.fromstring(book.read("xl/_rels/workbook.xml.rels"))
    paths = {r.get("Id"): r.get("Target") for r in rels
             if r.get("Type", "").endswith("/worksheet") and r.get("TargetMode") != "External"}
    for sheet in workbook.findall(XLS+"sheets/"+XLS+"sheet"):
        target = paths.get(sheet.get(REL+"id"))
        if target:
            return posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
    raise ValueError("workbook contains no worksheets")


def worksheet_table(path):
    """Read the first worksheet in tab order, preserving original spreadsheet row numbers."""
    with ZipFile(path) as book:
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            doc = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
            strings = ["".join(t.text or "" for t in node.iter(XLS+"t")) for node in doc.findall(XLS+"si")]
        sheet = ElementTree.fromstring(book.read(first_worksheet(book)))
    headers = None
    rows = []
    for row in sheet.findall(XLS+"sheetData/"+XLS+"row"):
        cells = {}
        for cell in row.findall(XLS+"c"):
            column = re.sub(r"\d", "", cell.attrib["r"])
            value = cell.findtext(XLS+"v", "")
            if cell.get("t") == "s" and value:
                value = strings[int(value)]
            if cell.get("t") == "inlineStr":
                value = "".join(t.text or "" for t in cell.iter(XLS+"t"))
            cells[column] = value
        if headers is None:
            headers = {column: value.strip() for column, value in cells.items() if value.strip()}
            check_columns(path, list(headers.values()))
        elif any(cells.values()):
            rows.append((int(row.attrib["r"]), {label: cells.get(col, "") for col, label in headers.items()}))
    if headers is None:
        raise ValueError(f"{path.name}: first worksheet has no header")
    return list(headers.values()), rows


def text_table(path):
    """Read a WFST table in UTF-8 and preserve line numbers in the submitted source."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        lines = enumerate(stream, 1)
        for header_line, first in lines:
            if first.strip():
                break
        else:
            raise ValueError(f"{path.name}: empty input; expected a WFST column header")

        delimiter = next((sep for sep in (",", "\t", "|") if sep in first), None)
        if delimiter:
            header = next(csv.reader([first], delimiter=delimiter, strict=True))
        elif path.suffix.lower() == ".txt":
            header = shlex.split(first)
        else:
            raise ValueError(f"{path.name}: use a comma, tab or pipe delimited header")
        header = [name.strip() for name in header]
        # Notebook exports contain a leading unused pandas index. Human-readable
        # pipe tables may instead frame each record with two outside separators.
        framed = delimiter == "|" and header[0] == header[-1] == ""
        if framed:
            header = header[1:-1]
        indexed = bool(header) and header[0] in ("", "Unnamed: 0")
        if indexed:
            header = header[1:]
        check_columns(path, header)

        rows = []
        if delimiter:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            def records():
                while True:
                    start = header_line + reader.line_num + 1
                    values = next(reader, None)
                    if values is None:
                        return
                    yield start, values
        else:
            def records():
                for line, content in lines:
                    if content.strip():
                        try:
                            yield line, shlex.split(content, comments=False)
                        except ValueError as exc:
                            raise ValueError(f"{path.name}:{line}: {exc}") from exc
        for number, values in records():
            if not values or len(values) == 1 and not values[0].strip():
                continue
            if framed:
                if values[0].strip() or values[-1].strip():
                    raise ValueError(f"{path.name}:{number}: missing outside pipe delimiter")
                values = values[1:-1]
            if indexed:
                values = values[1:]
            if delimiter is None and header[-1] == "Comment":
                # The notebook's optional final comment may contain free text.
                values = [*values[:len(header)-1], " ".join(values[len(header)-1:])]
            if len(values) != len(header):
                raise ValueError(f"{path.name}:{number}: row width differs from header; "
                                 "quote fields containing spaces and use quoted empty fields for whitespace tables")
            rows.append((number, dict(zip(header, values))))
        return header, rows


def nightly_table(path):
    if path.suffix.lower() == ".xlsx":
        return worksheet_table(path)
    return text_table(path)


def write_night_csv(path, header, records):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["", *header], lineterminator="\n")
        writer.writeheader()
        for line, row in records:
            writer.writerow({"": line - 2, **row})


def nightly_sources(root, profile, incoming):
    """Select one source per night. Explicit submissions persist across later replays."""
    archive = root / "raw/nightly"
    matcher = re.compile(profile.get("nightly_log_filename_pattern", DEFAULT_NIGHT_PATTERN), re.IGNORECASE)
    fmt = profile.get("nightly_log_date_format", "%y%m%d")
    if "night" not in matcher.groupindex:
        raise ValueError("nightly_log_filename_pattern needs a named 'night' group")

    def file_night(name):
        match = matcher.fullmatch(name)
        if not match:
            return None
        if Path(name).suffix.lower() not in FORMAT_PRIORITY:
            raise ValueError(f"Unsupported WFST file format: {name}")
        value = match["night"]
        night = datetime.strptime(value, fmt).date()
        if night.strftime(fmt) != value:
            raise ValueError(f"{name}: observing night does not match date format {fmt}")
        return night.isoformat()

    active_file = root / "logs/nightly_sources.json"
    pins = json.loads(active_file.read_text(encoding="utf-8")) if active_file.exists() else {}
    if not isinstance(pins, dict):
        raise ValueError(f"{active_file}: expected night-to-filename mapping")
    for night, name in pins.items():
        if not isinstance(name, str) or name != Path(name).name or file_night(name) != night:
            raise ValueError(f"{active_file}: invalid selection for {night}")
    incoming_night = None
    if incoming is not None:
        incoming_night = file_night(incoming.name)
        if not incoming_night:
            raise ValueError(f"{incoming.name}: filename must match {matcher.pattern}")
        if not incoming.is_file():
            raise ValueError(f"Missing input: {incoming}")

    by_night = defaultdict(dict)
    if archive.is_dir():
        for path in sorted(archive.iterdir()):
            if path.is_file():
                night = file_night(path.name)
                if night:
                    by_night[night][path.name] = path
    previous = None
    selected = {}
    for night in sorted(set(by_night) | set(pins) | ({incoming_night} if incoming_night else set())):
        available = by_night[night]
        active = pins.get(night)
        if active is None:
            for suffix in FORMAT_PRIORITY:
                names = [name for name, path in available.items() if path.suffix.lower() == suffix]
                if len(names) > 1:
                    raise ValueError(f"Ambiguous raw files for {night}: {', '.join(names)}")
                if names:
                    active = names[0]
                    break
        if night == incoming_night:
            if active and active != incoming.name:
                previous = f"raw/nightly/{active}"
            selected[night] = incoming
            pins[night] = incoming.name
        elif active in available:
            selected[night] = available[active]
        else:
            raise ValueError(f"Restore raw/nightly/{active}, the selected source for {night}")
    if not selected:
        raise ValueError("No archived nights")
    return selected, pins, previous


def separation(a, d, b, e):
    degrees = math.pi / 180
    value = (math.sin((e-d)*degrees/2)**2 +
             math.cos(d*degrees)*math.cos(e*degrees)*math.sin((b-a)*degrees/2)**2)
    return math.degrees(2 * math.asin(math.sqrt(max(0., min(1., value)))))


def target_positions(profile, root=None):
    """Associate only named members and documented nominal/dither positions."""
    root = ROOT if root is None else root
    aliases = defaultdict(list)
    fields = {}
    refs = {}
    for grid, ref in profile["grids"].items():
        refs[grid] = ref["version"]
        fields[grid] = {r["field_id"]: (float(r["ra_deg"]), float(r["dec_deg"]))
                        for r in csv_rows(root / ref["catalog"])}
    # Trusted local WFST dictionary; values are field width along RA, in radians.
    widths = np.load(root/"raw/grid/w_fov_changed.npy", allow_pickle=True).item()
    dither_policies = wf_dither_policies(profile)
    for target in csv_rows(root / profile["targets"]):
        program, key = target["program"], target["target_id"]
        if program not in ("WF", "DH"):
            continue
        grid = profile["programs"][program]["grid"]
        ra, dec = fields[grid][target["field_id"]]
        if program == "WF":
            base = f"WF{key}sci"
            nominal = ("nominal", ra, dec)
            dither_points = []
            for i, policy in enumerate(dither_policies):
                a, b = shifted_radians(math.radians(ra), math.radians(dec),
                                       widths[int(target["field_id"])], policy)
                label = "legacy-east-dither" if i == 0 else "configured-dither:" + json.dumps(policy, sort_keys=True, separators=(",", ":"))
                dither_points.append((label, math.degrees(a) % 360, math.degrees(b)))
            for suffix, points in (("", [nominal] + dither_points), ("-1", [nominal]), ("-2", dither_points)):
                aliases[base+suffix].append((program, key, grid, refs[grid], points))
        elif target["log_name"]:
            aliases[target["log_name"]].append((program, key, grid, refs[grid], [("corrected", ra, dec)]))
    active_targets = {(r["program"], r["target_id"]) for r in csv_rows(root / profile["targets"])}
    for ex in csv_rows(root/"catalogs/extra-notebook-v1/catalog.csv"):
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


def rebuild(output, incoming=None):
    # Build all outputs together before publishing the new snapshot directory.
    output = output.resolve()
    if output.exists():
        raise ValueError(f"Select a new output directory: {output}")
    profile_path = Path(os.environ.get("SURVEY_STRATEGY_PROFILE", ROOT / "project.json")).resolve()
    root = profile_path.parent
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    sources, pins, previous_archive = nightly_sources(root, profile, incoming)
    aliases = target_positions(profile, root)
    groups = WFGroupCoverage(root, profile)
    group_history = {}
    prior_audit = (root / profile["exposures"]).parent / "nightly_import.csv"
    if incoming is not None and prior_audit.is_file():
        previous = {date.fromisoformat(row["night"]).isoformat() for row in csv_rows(prior_audit)}
        missing = previous.difference(sources)
        if missing:
            raise ValueError(f"Restore raw files for previously imported nights: {', '.join(sorted(missing))}")
    seen, total = {}, Counter()
    programs = defaultdict(Counter)
    matched_positions = Counter()
    nightly = []
    substitutions = []
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        stage = Path(scratch)/"ready"
        stage.mkdir()
        # Nightly tables can acquire new columns. Spool the uncut rows while
        # discovering the ordered union of headers, then emit one cumulative CSV.
        raw_columns = {}
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", dir=scratch) as raw_rows, \
                (stage/"exposures.csv").open("w", newline="", encoding="utf-8") as log:
            writer = csv.DictWriter(log, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            for night, source in sorted(sources.items()):
                stamp = date.fromisoformat(night).strftime("%y%m%d")
                # This specific archived derivative is misdated. A corrected
                # submission must independently pass the exposure date check.
                if stamp in WORKBOOK_SUBSTITUTIONS and source.suffix.lower() != ".xlsx" and night not in pins:
                    raise ValueError(f"Restore WFST_{stamp}.xlsx: this night's archived CSV is incorrect")
                archive_path = (Path("raw/nightly") / source.name).as_posix()
                header, raw = nightly_table(source)
                raw_columns.update(dict.fromkeys(header))
                rows = [(line, row) for line, row in raw
                        if all(row[key].strip().upper() not in MISSING_COORDINATE for key in ("RA", "Dec"))]
                group_history[night] = groups.count(row for _, row in rows).notebook
                if source == incoming:
                    write_night_csv(stage / "night.csv", header, rows)
                counts = Counter()
                for line, row in rows:
                    raw_rows.write(json.dumps(row, ensure_ascii=False) + "\n")
                    exposure_id = row["ID"].strip()
                    if exposure_id and not exposure_id.startswith("SCI"):
                        counts["non_science"] += 1
                        continue
                    if not re.fullmatch(r"SCI\d{6}_\d{2}_\d{2}_\d{2}", exposure_id):
                        raise ValueError(f"Invalid WFST exposure ID {exposure_id!r} at {source.name}:{line}")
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
                                             project=profile["project"], source_path=archive_path, source_row=line))
                        programs[record["program"]][why] += 1
                        matched_positions[record["association_position"]] += 1
                n = sum(counts.values())
                total.update(counts)
                nightly.append(dict(night=night, source=archive_path, input_rows=n,
                                    skipped_missing_coordinates=len(raw) - len(rows),
                                    **{k:counts[k] for k in DISPOSITIONS}))
                stale_csv = root / "raw/nightly" / f"WFST_{stamp}.csv"
                if stamp in WORKBOOK_SUBSTITUTIONS and source.suffix.lower() == ".xlsx" and stale_csv.is_file():
                    substitutions.append(dict(archived_derivative=stale_csv.relative_to(root).as_posix(),
                                              canonical_source=archive_path,
                                              archived_derivative_rows=sum(1 for _ in csv_rows(stale_csv)),
                                              recovered_rows=n, reason=WORKBOOK_SUBSTITUTIONS[stamp]))
            raw_rows.seek(0)
            with (stage / "observations.csv").open("w", newline="", encoding="utf-8") as stream:
                observations = csv.DictWriter(stream, fieldnames=list(raw_columns), lineterminator="\n")
                observations.writeheader()
                observations.writerows(json.loads(line) for line in raw_rows)
        group_products = groups.write_history(stage, group_history)
        with (stage/"nightly_import.csv").open("w", encoding="utf-8", newline="") as csv_file:
            csv_writer = csv.DictWriter(csv_file, fieldnames=["night","source","input_rows",*DISPOSITIONS,"skipped_missing_coordinates"], lineterminator="\n")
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
        if incoming is not None:
            from nightly_products import write_products
            archive_path = Path("raw/nightly") / incoming.name
            added = next(item for item in nightly if item["source"] == archive_path.as_posix())
            products, counts = write_products(stage, root, date.fromisoformat(added["night"]),
                                              stage / "night.csv", quality=qc)
            stamp = date.fromisoformat(added["night"]).strftime("%y%m%d")
            (stage / "nightly_sources.json").write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            products.update(group_products)
            products.update({"night.csv": f"logs/nightly/{stamp}_observations.csv",
                             "nightly_sources.json": "logs/nightly_sources.json",
                             "observations.csv": "logs/observations.csv"})
            if previous_archive:
                summary["previous_archive_path"] = previous_archive
            summary.update(night=added["night"], archive_path=archive_path.as_posix(),
                           nightly_result=added, products=products, product_counts=counts)
        os.rename(stage, output)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="New directory for the rebuilt snapshot")
    parser.add_argument("--nightly-input", type=Path,
                        help="Overlay one WFST XLSX, CSV or TXT when preparing a new snapshot")
    args = parser.parse_args()
    try:
        print(json.dumps(rebuild(args.output_dir, args.nightly_input), indent=2))
    except (OSError, ValueError, KeyError, IndexError, BadZipFile, csv.Error, ElementTree.ParseError) as exc:
        parser.exit(2, f"WFST log import: {exc}\n")
