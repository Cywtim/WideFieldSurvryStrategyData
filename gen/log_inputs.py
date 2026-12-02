"""Create the project exposure CSV from archived input files."""

import csv
import math
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from engine_support import history, import_csv

EXPOSURE_COLUMNS = history.EXPOSURE_COLUMNS


def _paths(sources):
    if sources is None:
        return []
    if isinstance(sources, str):
        sources = [sources]
    if not isinstance(sources, list) or any(not isinstance(p, str) or not p.strip() for p in sources):
        raise ValueError("Exposure sources must be a CSV path or a list of paths")
    return sources


def _header(reader, path):
    fields = reader.fieldnames or []
    if any(not key.strip() for key in fields) or len(fields) != len(set(fields)):
        raise ValueError(f"{path}: empty or duplicate column name")
    missing = set(EXPOSURE_COLUMNS) - set(fields)
    if missing:
        raise ValueError(f"{path}: missing exposure columns: {', '.join(sorted(missing))}")
    return fields


def _validate_row(row):
    if None in row or any(value is None for value in row.values()):
        raise ValueError("row width differs from header")
    for key in EXPOSURE_COLUMNS:
        if not row[key].strip():
            raise ValueError(f"empty {key}")
    if row["quality"].strip() not in {"accepted", "pending", "rejected"}:
        raise ValueError("invalid quality flag")
    seconds = float(row["seconds"])
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds must be finite and positive")
    stamp = datetime.fromisoformat(row["observed_at"].strip().replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("observed_at needs an explicit UTC offset")


def write_logs(sources, mapping, dest, archive, *, project=None):
    """Archive and combine exposure CSVs, returning the physical row count.

    Mapped CSVs use the engine's input mapping and canonical column set.
    Canonical inputs retain their optional fields. The profile validator handles
    target, grid and duplicate ID checks after the complete project is built.
    """
    source_paths = [Path(archive(p)) for p in _paths(sources)]
    if mapping is not None and (not isinstance(mapping, str) or not mapping.strip()):
        raise ValueError("The log mapping must be a JSON file path")
    mapping_file = Path(archive(mapping)) if mapping is not None else None
    dest = Path(dest)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"Exposure output already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as temp:
        scratch = Path(temp)
        inputs = []
        fields = list(EXPOSURE_COLUMNS)
        for idx, path in enumerate(source_paths):
            normalized = path
            if mapping_file is not None:
                normalized = scratch / f"normalized-{idx}.csv"
                import_csv.convert(path, mapping_file, normalized)
            with normalized.open(encoding="utf-8-sig", newline="") as handle:
                for col in _header(csv.DictReader(handle, strict=True), path):
                    if col not in fields:
                        fields.append(col)
            inputs.append((path, normalized))

        staged = scratch / "combined.csv"
        count = 0
        with staged.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fields, lineterminator="\n")
            writer.writeheader()
            for source, path in inputs:
                with path.open(encoding="utf-8-sig", newline="") as raw:
                    reader = csv.DictReader(raw, strict=True)
                    try:
                        for row in reader:
                            _validate_row(row)
                            if "project" in row and (not row["project"] or (project is not None and row["project"] != project)):
                                raise ValueError(f"unexpected project tag {row['project']!r}")
                            if "project" in fields and "project" not in row:
                                if not project:
                                    raise ValueError("merging tagged and untagged exposure tables requires the project ID")
                                row["project"] = project
                            writer.writerow(row)
                            count += 1
                    except (ValueError, csv.Error) as exc:
                        raise ValueError(f"{source}, line {reader.line_num}: {exc}") from exc
        # The archive may be shared across retries; an existing file wins.
        os.link(staged, dest)
    return count
