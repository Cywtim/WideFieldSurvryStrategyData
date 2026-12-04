"""Build the nightly project editor from published telescope inputs."""

import csv
import json
import math
from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        yield from csv.DictReader(source)


def coordinates(ra, dec):
    ra, dec = float(ra), float(dec)
    if not (0 <= ra < 360 and -90 <= dec <= 90):
        raise ValueError(f"Invalid pointing in degrees: RA {ra}, Dec {dec}")
    return [ra, dec]


def local_stamp(value, zone):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError(f"A timestamp with a UTC offset is required: {value}")
    return stamp.astimezone(zone).replace(tzinfo=None).isoformat(timespec="seconds")


def load_grids(root, profile):
    grids = {}
    for name, ref in profile.get("grids", {}).items():
        fields = {}
        for row in rows(root / ref["catalog"]):
            field = row["field_id"]
            if not field or field in fields:
                raise ValueError(f"Missing or duplicate field ID in {name}: {field!r}")
            fields[field] = coordinates(row["ra_deg"], row["dec_deg"])
        grids[name] = fields
    return grids


def add_native_grid(root, native, grids, warnings):
    """Keep native nominal pointings separate from survey-specific corrected grids."""
    reference = native.get("geometry", {}).get("grid_dict.npy")
    if not reference:
        return None
    if not (root / reference).is_file():
        warnings.append(f"Native pointing grid {reference} is missing. Project CSV grids are available.")
        return None
    try:
        import numpy as np
    except ImportError:
        warnings.append("Install NumPy to include the full native pointing grid. Project CSV grids are available.")
        return None
    array = np.load(root / reference, allow_pickle=False, mmap_mode="r")
    for col in ("field_ID", "ra", "dec"):
        if col not in (array.dtype.names or ()):
            raise ValueError(f"{reference}: missing native pointing column {col}")
    name = "Native pointing grid"
    while name in grids:
        name += " (native)"
    fields = {}
    for field, ra, dec in zip(array["field_ID"], array["ra"], array["dec"]):
        key = str(int(field))
        if key in fields:
            raise ValueError(f"{reference}: duplicate native pointing {key}")
        fields[key] = coordinates(math.degrees(float(ra)), math.degrees(float(dec)))
    grids[name] = fields
    return name


def grid_memberships(root, references, grids):
    """Read the published field-to-group maps without changing either ID."""
    result = {}
    for grid, ref in references.items():
        members = {}
        if ref.get("groups"):
            for row in rows(root / ref["groups"]):
                field, group = row["field_id"], row["group"]
                if field not in grids[grid] or field in members or not group:
                    raise ValueError(f"Invalid group membership for {field!r} in grid {grid}")
                members[field] = group
            if members.keys() != grids[grid].keys():
                raise ValueError(f"Incomplete group map for grid {grid}")
        result[grid] = members
    return result


def science_target(row, rule, night, native, grids):
    if row.get("field_id"):
        grid = row.get("grid") or rule.get("grid")
        ra, dec = grids[grid][row["field_id"]]
    else:
        ra, dec = coordinates(row["ra_deg"], row["dec_deg"])
    if native and night.day % 2:
        ra, dec = coordinates((ra + float(row.get("odd_day_ra_delta_deg") or 0)) % 360,
                              dec + float(row.get("odd_day_dec_delta_deg") or 0))
    return dict(id=row["target_id"], name=row.get("source_name") or row.get("log_name") or row["target_id"],
                ra=ra, dec=dec, seconds=float(row.get("exposure_seconds") or rule["exposure_seconds"]),
                group=row.get("legacy_group") or row.get("group") or None,
                mandatory=(row.get("mandatory") or "false").strip().lower() == "true",
                enabled=native or (row.get("active") or "true").strip().lower() == "true")


def science_programs(root, profile, grids, targets, recurring, recipe, plan, spec, night, night_bands, band_source):
    programs = profile["programs"]
    wide = next((p for p, rule in programs.items() if rule["kind"] == "wide"), None)
    # The native night planner's WF/DH filter lists and DH exclusions belong
    # to those two programs specifically, even on a profile with additional surveys.
    if recipe and "WF" in programs:
        wide = "WF"
    settings = {**recipe, **plan.get("overrides", {})}
    active_recurring = set(settings.get("recurring_programs", []))
    recurring_ids = active_recurring | {row["program"] for row in recurring}
    memberships = grid_memberships(root, profile.get("grids", {}), grids)
    saved = spec.get("science_bands", {})
    wide_bands, wide_source = night_bands, band_source
    if not plan.get("wf_bands") and wide in saved:
        wide_bands, wide_source = saved[wide], "Saved night selection"
    elif not plan.get("wf_bands") and "wf_bands" in plan.get("overrides", {}):
        wide_bands, wide_source = settings["wf_bands"], "Saved recipe override"

    result = []
    for name, rule in programs.items():
        kind = rule["kind"]
        if kind == "temp":
            continue
        grid = rule.get("grid")
        native_recurring = bool(recipe.get("recurring_catalog")) and kind == "recurring" and name in recurring_ids
        enabled = not native_recurring or name in active_recurring
        inherits = wide if native_recurring else None
        excluded = set()
        bands, source = rule["bands"], "Project program defaults"
        if name == wide:
            bands, source = wide_bands, wide_source
        elif inherits is not None:
            bands, source = wide_bands, f"Follows {wide} filters"
        elif recipe and name == "DH":
            excluded = {str(g) for g in settings.get("excluded_dh_groups", [])}
            if plan.get("dh_bands"):
                bands, source = plan["dh_bands"], "Saved night plan"
            elif name in saved:
                bands, source = saved[name], "Saved night selection"
            elif "dh_bands" in settings:
                bands = settings["dh_bands"]
                source = "Saved recipe override" if "dh_bands" in plan.get("overrides", {}) else "Recipe defaults"
        elif name in saved:
            bands, source = saved[name], "Saved night selection"

        selected = [row for row in (recurring if native_recurring else targets) if row["program"] == name]
        if not grid:
            named_grids = {row["grid"] for row in selected if row.get("field_id") and row.get("grid")}
            if len(named_grids) == 1:
                grid = named_grids.pop()
        if grid and recipe and name in ("WF", "DH"):
            # These two native surveys schedule the published group layout directly.
            fields = grids[grid].keys()
        else:
            fields = {row["field_id"] for row in selected if row.get("field_id")
                      and (row.get("grid") or rule.get("grid")) == grid
                      and (row.get("active") or "true").strip().lower() == "true"}
        membership = memberships.get(grid, {})
        groups = Counter(membership[f] for f in fields) if membership else {}
        order = sorted(groups, key=int) if all(g.isdecimal() for g in groups) else sorted(groups)
        # A shared grid is already represented by its map. Resolve explicit grid
        # exceptions just like free-coordinate targets so mixed catalogs retain them.
        pointings = [science_target(row, rule, night, native_recurring, grids) for row in selected
                     if not row.get("field_id") or (row.get("grid") or rule.get("grid")) != grid]
        result.append(dict(id=name, kind=kind, grid=grid, fieldCount=len(fields),
                           allowedBands=list(dict.fromkeys([*rule["bands"], *bands])), bands=bands, bandSource=source,
                           inheritBandsFrom=inherits, seconds=float(rule["exposure_seconds"]),
                           count=int(rule["exposures_per_band"]), enabled=enabled,
                           groups=[dict(id=g, fields=groups[g], enabled=g not in excluded) for g in order],
                           targets=pointings))
    return result, wide


def load_project(profile_path, night, *, calendar_defaults=False):
    root = Path(profile_path).resolve().parent
    profile = read_json(Path(profile_path))
    if profile.get("schema_version") != 1:
        raise ValueError("The temp editor supports project schema version 1.")
    night = date.fromisoformat(str(night))
    zone = ZoneInfo(profile["timezone"])
    programs = profile["programs"]
    if not programs:
        raise ValueError("A project needs observing programs.")
    temp_rules = {name: rule for name, rule in programs.items() if rule["kind"] == "temp"}
    wide = next((rule for rule in programs.values() if rule["kind"] == "wide"), {})
    default = next(iter(temp_rules.values()), wide or next(iter(programs.values())))
    allowed = list(dict.fromkeys(band for rule in programs.values() for band in rule["bands"]))
    warnings = []
    native = profile.get("native", {})
    recipe = read_json(root / native["recipe"]) if native.get("recipe") else {}
    folder = root / "obs" / night.strftime("%y%m%d")
    plan_path = folder / "night-plan.json"
    plan = read_json(plan_path) if not calendar_defaults and plan_path.is_file() else {}
    if plan and (plan.get("night") != night.isoformat() or plan.get("project") != profile["project"]):
        raise ValueError(f"{plan_path} describes a different project or night.")
    spec_path = folder / "trial-input.json"
    spec = read_json(spec_path) if plan and spec_path.is_file() else {}

    if plan.get("wf_bands"):
        night_bands, band_source = plan["wf_bands"], "Saved night plan"
    elif recipe.get("wf_bands"):
        night_bands, band_source = recipe["wf_bands"], "Recipe default (draft; no saved band selection)"
        if recipe.get("wf_balance"):
            band_source = "Provisional recipe filters; the planner selects the nightly filters from observing history"
    else:
        night_bands = (wide or default)["bands"]
        band_source = "Project program defaults (draft)"
    if (not isinstance(night_bands, list) or not night_bands or
            any(not isinstance(b, str) or not b.strip() for b in night_bands) or len(set(night_bands)) != len(night_bands)):
        raise ValueError(f"Expected a list of distinct filters in {band_source}.")
    historical_bands = [b for b in night_bands if b not in allowed]
    if historical_bands:
        if not plan.get("wf_bands"):
            raise ValueError(f"Recipe filters absent from project programs: {historical_bands}")
        warnings.append("Saved night filters absent from the current profile were retained: " + ", ".join(historical_bands))
        allowed.extend(historical_bands)
    if plan.get("start_utc") and plan.get("end_utc"):
        start, end = (local_stamp(plan[key], zone) for key in ("start_utc", "end_utc"))
        source = "Saved night allocation"
    else:
        boundary = time(hour=int(profile.get("night_boundary_hour", 12)))
        start, end = (datetime.combine(night + timedelta(days=d), boundary).isoformat() for d in (0, 1))
        source = "Local observing-night bounds (visibility has not been calculated)"

    pp = profile.get("period_planning", {})
    temp_name = next(iter(temp_rules), "temp")
    limits = {**profile.get("instrument", {}), **pp.get("instrument", {}), **spec.get("instrument", {}),
              **pp.get("period_limits", {}).get(temp_name, {}), **spec.get("period_limits", {}).get(temp_name, {})}
    low, high = limits.get("min_altitude_deg", -90), limits.get("max_altitude_deg", 90)
    grids = load_grids(root, profile)
    native_grid = add_native_grid(root, native, grids, warnings)
    default_grid = native_grid or default.get("grid") or wide.get("grid") or next(iter(grids), None)
    excluded = set(plan.get("nightly_temp_selection", {}).get("excluded_target_ids", []))
    catalog = []
    reserved = set()

    def add(target, rule, name, grid_name, group, origin, target_bands, seconds, count, **extra):
        field = target.get("field_id") or None
        if field is not None:
            if grid_name not in grids or field not in grids[grid_name]:
                raise ValueError(f"{origin}: unknown grid field {grid_name!r}/{field!r} for {name}")
            ra, dec = grids[grid_name][field]
        else:
            ra, dec = coordinates(target["ra_deg"], target["dec_deg"])
        catalog.append(dict(name=name, targetId=name, program=rule, mode="grid" if field is not None else "coords",
                            gridName=grid_name if field is not None else None, field=field, ra=ra, dec=dec,
                            group=group, state="skip" if name in excluded else "default", order=len(catalog),
                            seconds=float(seconds), count=int(count), bands=list(target_bands), source=origin, **extra))

    project_targets = list(rows(root / profile["targets"]))
    for target in project_targets:
        program = target["program"]
        if program not in temp_rules or (target.get("active") or "true").strip().lower() == "false":
            continue
        rule = temp_rules[program]
        group = target.get("legacy_group")
        first = local_stamp(target["window_start"], zone) if target.get("window_start") else ""
        last = local_stamp(target["window_end"], zone) if target.get("window_end") else ""
        if not calendar_defaults and (first >= end or (last and last <= start)):
            continue
        add(target, program, target["target_id"], target.get("grid") or rule.get("grid"),
            int(group) if group else None, profile["targets"], rule["bands"],
            rule["exposure_seconds"], rule["exposures_per_band"],
            start=first if calendar_defaults else max(first, start) if first else "",
            end=last if calendar_defaults else min(last, end) if last else "")
    recurring = list(rows(root / recipe["recurring_catalog"])) if recipe.get("recurring_catalog") else []
    for row in recurring:
        if row.get("legacy_group"):
            reserved.add(int(row["legacy_group"]))
    optional_path = recipe.get("optional_temp_catalog")
    if optional_path:
        for row in rows(root / optional_path):
            if row["enabled"].strip().lower() != "true":
                continue
            if not calendar_defaults and row.get("window_start") and night < date.fromisoformat(row["window_start"]):
                continue
            if not calendar_defaults and row.get("window_end") and night > date.fromisoformat(row["window_end"]):
                continue
            # Nominal native fields can also be present in a wide grid's published CSV.
            grid_name = native_grid or wide.get("grid")
            if row.get("field_id") and not native_grid and row["field_id"] not in grids.get(grid_name, {}):
                ref = native.get("geometry", {}).get("grid_dict.npy")
                raise ValueError(
                    f"{optional_path}: native field {row['field_id']} for {row['source_name']} "
                    f"is absent from the published wide grid. Supply the native pointing file "
                    f"{ref or 'configured by native.geometry'} and install NumPy to resolve its coordinates."
                )
            group = row.get("legacy_group")
            add(row, temp_name, row["source_name"], grid_name, int(group) if group else None,
                optional_path, night_bands, row["exposure_seconds"], 1,
                **({"firstNight": row.get("window_start"), "lastNight": row.get("window_end")} if calendar_defaults else {}),
                placement=row.get("placement"), cadenceMinutes=float(row["cadence"]) if row.get("cadence") else None)
    counts = Counter(target["name"] for target in catalog)
    for target in catalog:
        if counts[target["name"]] > 1:
            target["name"] = f"{target['program']} / {target['name']}"
    if len(set(target["name"] for target in catalog)) != len(catalog):
        raise ValueError("Target display IDs are ambiguous between project catalogs.")
    temp_defaults = {name: dict(bands=rule["bands"], seconds=rule["exposure_seconds"],
                                count=rule["exposures_per_band"], gridName=rule.get("grid"))
                     for name, rule in temp_rules.items()}
    science, wide_id = science_programs(root, profile, grids, project_targets, recurring,
                                         recipe, plan, spec, night, night_bands, band_source)
    return dict(project=profile["project"], revision=profile["revision"], night=night.isoformat(),
                tempPrograms=list(temp_rules), tempProgramDefaults=temp_defaults,
                timezone=profile["timezone"], site=profile.get("site"), bands=allowed,
                nightBands=night_bands, bandSource=band_source, defaultBands=default["bands"], grids=grids,
                defaultGrid=default_grid, catalog=catalog, reservedGroups=sorted(reserved),
                defaultSeconds=default["exposure_seconds"], defaultCount=default["exposures_per_band"],
                limits=dict(low=low, high=high, moon=limits.get("min_moon_separation_deg"),
                            sun=limits.get("max_sun_altitude_deg")),
                window=dict(start=start, end=end, source=source), warnings=warnings,
                sciencePrograms=science, nativeTempBandProgram=wide_id if optional_path else None,
                nativeTempCatalog=optional_path)
