"""Build versioned pointing catalogs and optional partitions for a project."""
import csv
import math
import shutil
import unicodedata
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path


CATALOG = ("field_id", "ra_deg", "dec_deg")
MEMBERSHIP = ("field_id", "group")
REGION = ("ra_start_deg", "ra_span_deg", "dec_min_deg", "dec_max_deg",
          "ra_step_deg", "dec_step_deg")


def safe_component(value, label="name"):
    """Require a single portable component, retaining spaces and Unicode names."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{label} must be a nonempty name without surrounding whitespace")
    if value.endswith(".") or any(c in '/\\:<>"|?*' or ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f"Invalid {label}: {value!r}")
    stem = value.split(".", 1)[0].upper()
    if stem in {"CON", "PRN", "AUX", "NUL"} or (len(stem) == 4 and stem[:3] in {"LPT", "COM"} and stem[3] in "123456789"):
        raise ValueError(f"Reserved {label}: {value!r}")
    return value


def _input_path(value, archive):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a source file path")
    return Path(archive(value))


def _records(path, columns):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        try:
            header = reader.fieldnames or []
            if any(not key for key in header) or len(set(header)) != len(header):
                raise ValueError(f"{path}: header contains duplicate or empty column names")
            missing = set(columns) - set(header)
            if missing:
                raise ValueError(f"{path}: missing columns {sorted(missing)}")
            for row in reader:
                if None in row or any(v is None for v in row.values()):
                    raise ValueError(f"{path}:{reader.line_num}: row width differs from header")
                yield reader.line_num, row
        except csv.Error as exc:
            raise ValueError(f"{path}:{reader.line_num}: malformed CSV: {exc}") from exc


def _identifier(value):
    if not value or value != value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError(f"invalid identifier {value!r}")
    return value


def _catalog(path, mapping):
    if not isinstance(mapping, dict) or set(mapping) - set(CATALOG):
        raise ValueError(f"catalog_columns must map names from {CATALOG} to source columns")
    columns = {key: mapping.get(key, key) for key in CATALOG}
    if any(not isinstance(k, str) or not k.strip() for k in columns.values()) or len(set(columns.values())) != 3:
        raise ValueError("catalog_columns must select three distinct named source columns")
    fields = {}
    for line, row in _records(path, columns.values()):
        try:
            key = _identifier(row[columns["field_id"]])
            if key in fields:
                raise ValueError(f"duplicate field {key!r}")
            ra = float(row[columns["ra_deg"]])
            dec = float(row[columns["dec_deg"]])
            if not (0 <= ra < 360 and -90 <= dec <= 90):
                raise ValueError(f"expected ICRS degrees for {key}, got RA {ra}, Dec {dec}")
        except ValueError as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
        fields[key] = (ra, dec)
    if not fields:
        raise ValueError(f"{path}: empty catalog")
    return fields


def _degrees(value, name):
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{name} must be a finite number of degrees") from exc
    if not result.is_finite() or not math.isfinite(float(result)) or (result and float(result) == 0):
        raise ValueError(f"{name} must be a representable finite number of degrees")
    return Fraction(result)


def _region(spec, output_root):
    if not isinstance(spec, dict) or set(spec) != set(REGION):
        raise ValueError(f"region requires these keys: {', '.join(REGION)}")
    start, span, lo, hi, ra_step, dec_step = (_degrees(spec[name], name) for name in REGION)
    if not (0 <= start < 360 and 0 < span <= 360 and -90 <= lo <= hi <= 90):
        raise ValueError("Require 0 <= ra_start_deg < 360, 0 < ra_span_deg <= 360 and -90 <= dec_min_deg <= dec_max_deg <= 90")
    if ra_step <= 0 or dec_step <= 0:
        raise ValueError("Grid steps must be positive")
    # Exact decimal arithmetic prevents e.g. a 0.1 degree step from adding or
    # losing a row at a boundary before coordinates are exported as floats.
    cols = math.ceil(span / ra_step)
    rows = (hi - lo) // dec_step + 1
    last_dec = lo + (rows - 1) * dec_step
    poles = int(abs(lo) == 90) + int(rows > 1 and abs(last_dec) == 90)
    count = (rows - poles) * cols + poles
    if count * len("F000001,0,0\n") > shutil.disk_usage(output_root).free:
        raise ValueError(f"The generated catalog of {count} fields exceeds available disk space")
    fields = {}
    previous_dec = None
    for index in range(rows):
        dec = lo + dec_step * index
        dec_deg = float(dec)
        if dec_deg == previous_dec or (abs(dec_deg) == 90 and abs(dec) != 90):
            raise ValueError("Dec spacing cannot be resolved at the requested coordinate precision")
        previous_dec = dec_deg
        previous_ra = None
        for col in range(1 if abs(dec) == 90 else cols):
            ra = float((start + ra_step * col) % 360) % 360
            if ra == previous_ra or (col and ra == float(start) % 360):
                raise ValueError("RA spacing cannot be resolved at the requested coordinate precision")
            previous_ra = ra
            fields[f"F{len(fields) + 1:06d}"] = (ra, dec_deg)
    return fields


def _group_file(path, fields):
    groups = {}
    for line, row in _records(path, MEMBERSHIP):
        try:
            key = _identifier(row["field_id"])
            if key not in fields or key in groups:
                raise ValueError(f"unknown or repeated member {key!r}")
            groups[key] = _identifier(row["group"])
        except ValueError as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
    if len(groups) != len(fields):
        raise ValueError(f"{path}: {len(fields)-len(groups)} fields are missing from the group map")
    return groups


def _balanced_groups(fields, count):
    if type(count) is not int or not 1 <= count <= len(fields):
        raise ValueError(f"group_count must be a whole number in [1, {len(fields)}]")
    # Bisect in sky-vector coordinates so that 359 degrees and 1 degree can
    # be placed together, including for input catalogs in arbitrary row order.
    vectors = {}
    for key, (ra, dec) in fields.items():
        a, d = math.radians(ra), math.radians(dec)
        vectors[key] = (math.cos(d)*math.cos(a), math.cos(d)*math.sin(a), math.sin(d))
    size, extra = divmod(len(fields), count)
    groups = {}

    def divide(ids, first, stop):
        if stop - first == 1:
            groups.update((key, str(first)) for key in ids)
            return
        middle = (first + stop) // 2
        left_size = (middle - first)*size + min(extra, middle) - min(extra, first)
        spans = []
        for axis in range(3):
            values = [vectors[key][axis] for key in ids]
            spans.append(max(values) - min(values))
        axis = spans.index(max(spans))
        ids.sort(key=lambda key: (vectors[key][axis], key))
        divide(ids[:left_size], first, middle)
        divide(ids[left_size:], middle, stop)

    divide(list(fields), 0, count)
    return groups


def _write(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def build_grids(spec_grids, root, archive):
    """Return runtime grid references and the ordered field IDs in each catalog."""
    if not isinstance(spec_grids, dict):
        raise ValueError("grids must map each grid name to its specification")
    root = Path(root)
    refs, ids = {}, {}
    seen = set()
    for name, spec in spec_grids.items():
        safe_component(name, "grid name")
        portable = unicodedata.normalize("NFC", name).casefold()
        if portable in seen:
            raise ValueError(f"grid name {name!r} collides on a case-insensitive filesystem")
        seen.add(portable)
        allowed = {"version","catalog","catalog_columns","region","groups","group_count","group_version"}
        if not isinstance(spec, dict) or set(spec) - allowed:
            raise ValueError(f"{name}: invalid grid definition or unknown key")
        version = safe_component(spec.get("version"), "grid version")
        if ("catalog" in spec) == ("region" in spec):
            raise ValueError(f"{name}: select exactly one of catalog and region")
        if "catalog" in spec:
            fields = _catalog(_input_path(spec["catalog"], archive), spec.get("catalog_columns", {}))
        else:
            if "catalog_columns" in spec:
                raise ValueError(f"{name}: catalog_columns applies only to an imported catalog")
            fields = _region(spec["region"], root)
        grouping = [k for k in ("groups","group_count") if k in spec]
        if len(grouping) > 1 or bool(grouping) != ("group_version" in spec):
            raise ValueError(f"{name}: choose at most one group input and specify its group_version")
        ref = {"version": version, "catalog": f"catalogs/{name}/{version}/catalog.csv"}
        _write(root / ref["catalog"], CATALOG, ((k, *v) for k, v in fields.items()))
        if grouping:
            gv = safe_component(spec["group_version"], "group version")
            groups = (_group_file(_input_path(spec["groups"], archive), fields) if "groups" in spec
                      else _balanced_groups(fields, spec["group_count"]))
            ref.update(groups=f"groups/{name}/{gv}.csv", group_version=gv)
            _write(root / ref["groups"], MEMBERSHIP, ((k, groups[k]) for k in fields))
        refs[name] = ref
        ids[name] = list(fields)
    return refs, ids
