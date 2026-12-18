"""Generate a self-contained imaging-survey data project from a JSON spec and local files."""

import argparse
import copy
import csv
import hashlib
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from engine_support import config, history
from grid_inputs import build_grids
from log_inputs import write_logs

DATA_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DATA_ROOT / "tools" / "temp_editor"))
from editor_page import EDITOR_FILENAME, render as render_editor

BUILTIN_WFST_REFERENCE = "builtin:wfst"
PROFILE = ("project", "revision", "facility", "instrument_id", "timezone", "programs")
INPUT_OPTIONS = {"schema_version", "site", "instrument", "night_boundary_hour", "complete_nights",
                 "grids", "targets", "target_columns", "all_grid_targets", "exposures",
                 "exposure_mapping", "request_store", "daily_plot_reference", "night_sun_altitude_deg",
                 "nightly_log_adapter", "nightly_log_filename_pattern", "nightly_log_date_format"}
POLICY = {"kind", "bands", "exposure_seconds", "exposures_per_band", "cadence_nights",
          "freshness_nights", "visit_rule", "priority", "grid"}
TARGET = ("program", "target_id", "field_id", "grid", "ra_deg", "dec_deg", "log_name", "active",
          "window_start", "window_end", "dither_east_arcsec", "dither_north_arcsec", "legacy_group")
PLANNING = {
    "site": {"latitude_deg": (-90, 90), "longitude_deg": (-360, 360), "elevation_m": (-1000, 10000)},
    "instrument": {"readout_seconds": (0, 86400), "filter_change_seconds": (0, 86400),
                   "slew_seconds": (0, 86400), "min_altitude_deg": (-90, 90),
                   "max_sun_altitude_deg": (-90, 90), "min_moon_separation_deg": (0, 180)},
}


def unique_keys(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise ValueError(f"Repeated JSON key: {name}")
        obj[name] = value
    return obj


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def prepare_profile(spec):
    if not isinstance(spec, dict):
        raise ValueError("Requirements must be a JSON object")
    unknown = set(spec) - set(PROFILE) - INPUT_OPTIONS
    if unknown:
        raise ValueError(f"Unsupported requirements: {sorted(unknown)}")
    if type(spec.get("schema_version", 1)) is not int or spec.get("schema_version", 1) != 1:
        raise ValueError("Only schema_version 1 is supported")
    profile = {k: spec[k] for k in PROFILE}
    if not isinstance(profile["programs"], dict):
        raise ValueError("programs must map names to observing recipes")
    for name, rule in profile["programs"].items():
        if not name.strip() or not isinstance(rule, dict) or set(rule) - POLICY:
            raise ValueError(f"Invalid program name or unrecognized policy field for {name!r}")
    store = spec.get("request_store", "state/requests.sqlite3")
    if (not isinstance(store, str) or not store.strip() or not Path(store).name or store.endswith("/")
            or Path(store).is_absolute() or PureWindowsPath(store).drive
            or "\\" in store or ".." in Path(store).parts):
        raise ValueError("request_store must be a file path inside the new project")
    profile.update(schema_version=1, targets="targets.csv", exposures="logs/exposures.csv",
                   request_store=store,
                   night_boundary_hour=spec.get("night_boundary_hour", 12),
                   complete_nights=spec.get("complete_nights", []))
    if not isinstance(profile["complete_nights"], list):
        raise ValueError("complete_nights must be a list of observing nights")
    for key in ("nightly_log_filename_pattern", "nightly_log_date_format"):
        if key in spec:
            profile[key] = spec[key]
    if "night_sun_altitude_deg" in spec:
        profile["night_sun_altitude_deg"] = config.numeric(
            spec["night_sun_altitude_deg"], "night_sun_altitude_deg", -90, 90)
    for section, fields in PLANNING.items():
        if section in spec:
            values = spec[section]
            if section == "site" and (values is None or values == {}):
                continue
            if not isinstance(values, dict) or set(values) != set(fields):
                raise ValueError(f"{section} requires these fields: {', '.join(fields)}")
            profile[section] = {key: config.numeric(values[key], key, *bounds)
                                for key, bounds in fields.items()}
    return profile


def archive_inputs(spec, source_dir, raw):
    """Copy each source once; return a spec with paths relative to raw/replay.json."""
    replay = copy.deepcopy(spec)
    copies = {}

    def archive(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Expected a path to a local input file")
        source = (source_dir / Path(value).expanduser()).resolve(strict=True)
        if not source.is_file():
            raise ValueError(f"Expected a regular file: {source}")
        if source not in copies:
            # Numbered directories keep same-name files from different sources distinct.
            if any(c in source.name for c in ("\n", "\r", "\\")):
                raise ValueError(f"Unsupported input basename: {source.name!r}")
            # An input named like a Git control file must remain ordinary data.
            control_names = {".git", ".gitignore", ".gitattributes", ".gitmodules"}
            basename = "source-data" if source.name.casefold() in control_names else source.name
            relative = Path("inputs") / f"{len(copies)+1:04d}" / basename
            dest = raw / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
            copies[source] = relative.as_posix()
        return copies[source]

    def archive_exposure(value):
        relative = archive(value)
        # Tracking the rule itself preserves the directory in a fresh clone.
        ignore = (raw / relative).parent / ".gitignore"
        ignore.write_text("/*\n!/.gitignore\n", encoding="utf-8")
        return relative

    grids = replay.get("grids", {})
    if not isinstance(grids, dict):
        raise ValueError("grids must be a JSON object")
    for name, grid in grids.items():
        if not isinstance(grid, dict):
            raise ValueError(f"Invalid grid {name!r}")
        for key in ("catalog", "groups"):
            if key in grid:
                grid[key] = archive(grid[key])
    for key in ("targets", "exposure_mapping", "nightly_log_adapter"):
        if replay.get(key) is not None:
            replay[key] = archive(replay[key])
    reference = replay.get("daily_plot_reference")
    if reference is not None and reference != BUILTIN_WFST_REFERENCE:
        replay["daily_plot_reference"] = archive(reference)
    logs = replay.get("exposures")
    if logs is not None:
        if isinstance(logs, str):
            replay["exposures"] = archive_exposure(logs)
        elif isinstance(logs, list):
            replay["exposures"] = [archive_exposure(path) for path in logs]
        else:
            raise ValueError("exposures must be a path or a list of paths")
    write_json(raw / "replay.json", replay)
    return replay


def write_targets(spec, fields, dest, resolve):
    grid_programs = spec.get("all_grid_targets", [])
    if not isinstance(grid_programs, list) or any(not isinstance(p, str) for p in grid_programs) or len(set(grid_programs)) != len(grid_programs):
        raise ValueError("all_grid_targets must list distinct program names")
    mapping = spec.get("target_columns", {})
    if not isinstance(mapping, dict) or set(mapping) - set(TARGET) or any(not isinstance(v, str) or not v.strip() for v in mapping.values()):
        raise ValueError("target_columns must map supported target fields to source column names")
    if mapping and not spec.get("targets"):
        raise ValueError("target_columns requires a targets CSV")
    with dest.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=TARGET, lineterminator="\n")
        writer.writeheader()
        for name in grid_programs:
            rule = spec["programs"].get(name)
            if not rule or rule.get("grid") not in fields:
                raise ValueError(f"all_grid_targets: {name!r} needs a configured default grid")
            for key in fields[rule["grid"]]:
                writer.writerow({"program": name, "target_id": key, "field_id": key})
        if spec.get("targets") is None:
            return
        path = resolve(spec["targets"])
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source, strict=True)
            header = reader.fieldnames or []
            if not all(header) or len(set(header)) != len(header):
                raise ValueError(f"{path}: blank or repeated column name")
            cols = {key: mapping.get(key, key) for key in TARGET
                    if key in mapping or key in header}
            if len(set(cols.values())) != len(cols) or not set(cols.values()) <= set(header) or not {"program", "target_id"} <= set(cols):
                raise ValueError(f"{path}: missing program/target_id or invalid target column mapping")
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"{path}:{reader.line_num}: unexpected number of columns")
                target = {key: row[value] for key, value in cols.items()}
                group = target.get("legacy_group", "").strip()
                if group and (not group.isascii() or not group.isdecimal() or int(group) > 2**53 - 1):
                    raise ValueError(f"{path}:{reader.line_num}: expected a nonnegative integer legacy_group")
                target["legacy_group"] = group
                writer.writerow(target)


def write_manifest(root):
    with (root / "SHA256SUMS").open("x", encoding="utf-8") as manifest:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path == root / "SHA256SUMS":
                continue
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(block)
            manifest.write(f"{digest.hexdigest()}  {path.relative_to(root).as_posix()}\n")


def generate(source, stage, *, published_profile=None):
    source = Path(source).resolve(strict=True)
    raw = stage / "raw"
    raw.mkdir()
    shutil.copyfile(source, raw / "requirements.json")
    original = json.loads((raw / "requirements.json").read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    profile = prepare_profile(original)
    spec = archive_inputs(original, source.parent, raw)
    reference = spec.get("daily_plot_reference")
    if reference == BUILTIN_WFST_REFERENCE:
        profile["daily_plot_reference"] = reference
    elif reference is not None:
        profile["daily_plot_reference"] = (Path("raw") / reference).as_posix()
    adapter = spec.get("nightly_log_adapter")
    if adapter is not None:
        source_adapter = raw / adapter
        if source_adapter.suffix != ".py":
            raise ValueError("nightly_log_adapter must name a Python (.py) script")
        destination = Path("tools") / source_adapter.name
        (stage / destination.parent).mkdir()
        shutil.copyfile(source_adapter, stage / destination)
        profile["nightly_log_adapter"] = destination.as_posix()
        (raw / "nightly").mkdir()
        (raw / "nightly" / ".gitkeep").touch()
    refs, fields = build_grids(spec.get("grids", {}), stage, raw.joinpath)
    profile["grids"] = refs
    write_targets(spec, fields, stage / profile["targets"], raw.joinpath)
    count = write_logs(spec.get("exposures"), spec.get("exposure_mapping"), stage / profile["exposures"],
                       raw.joinpath, project=profile["project"])
    (stage / profile["exposures"]).with_name(".gitkeep").touch()
    (stage / "obs").mkdir()
    (stage / "obs" / ".gitkeep").touch()
    write_json(stage / "project.json", profile)
    checked, targets = config.load(stage / "project.json")
    history.validate_exposures(checked, targets, stage / profile["exposures"])
    store = stage / profile["request_store"]
    shutil.copyfile(DATA_ROOT / ".gitignore", stage / ".gitignore")
    # The editor is regenerated as local catalogs and night plans change.
    write_manifest(stage)
    render_editor(stage / "project.json", published_profile=published_profile)
    if store.exists() or any(p.is_file() for p in store.parents):
        raise ValueError("request_store collides with a generated project input")
    return {"project": profile["project"], "revision": profile["revision"],
            "programs": list(profile["programs"]), "targets": len(targets),
            "targets_by_program": dict(Counter(t["program"] for t in targets)),
            "grid_fields": {k: len(v) for k, v in fields.items()},
            "exposure_rows": count, "complete_nights": len(profile["complete_nights"]),
            "planning_configured": "instrument" in profile}


def build(spec, output=None, *, dry_run=False):
    if not dry_run and output is None:
        raise ValueError("Supply --output or use --dry-run")
    parent = None
    if not dry_run:
        output = Path(output).expanduser().absolute()
        if output.is_symlink() or (output.exists() and (not output.is_dir() or any(output.iterdir()))):
            raise ValueError(f"Choose a new or empty output directory: {output}")
        parent = output.parent
        parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as scratch:
        stage = Path(scratch) / "project"
        stage.mkdir()
        result = generate(spec, stage, published_profile=None if dry_run else output / "project.json")
        if not dry_run:
            # POSIX rename publishes the entire validated tree, even over an empty dir,
            # and fails if a concurrent builder has already filled the destination.
            os.rename(stage, output)
    result.update(status="checked" if dry_run else "created")
    if not dry_run:
        result["profile"] = str(output / "project.json")
        result["editor"] = str(output / EDITOR_FILENAME)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, type=Path, help="Requirements JSON, with inputs relative to this file")
    parser.add_argument("--output", type=Path, help="New or empty project directory")
    parser.add_argument("--dry-run", action="store_true", help="Build and validate in a temporary directory")
    args = parser.parse_args()
    try:
        result = build(args.spec, args.output, dry_run=args.dry_run)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, csv.Error) as exc:
        parser.exit(2, f"create_project: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
