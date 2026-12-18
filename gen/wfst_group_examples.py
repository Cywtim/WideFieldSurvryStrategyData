"""Create a complete WFST example with 24 or 96 wide groups, or restore its local history."""

import argparse
import csv
import filecmp
import json
import os
import shutil
import subprocess
import sys
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import csc_matrix


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def read_table(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_members(path, membership):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x", newline="", encoding="utf-8") as stream:
        out = csv.writer(stream, lineterminator="\n")
        out.writerow(["field_id", "group"])
        out.writerows(sorted(membership.items()))


def normalized(vector):
    return vector / np.linalg.norm(vector)


def make_wide(count, members, coords):
    """Merge entire groups by minimum total centroid separation, or bisect each widest chord."""
    fields_by_group = [np.array(sorted(members[g]), dtype=int) for g in range(48)]
    if count == 96:
        result = {}
        for g, fields in enumerate(fields_by_group):
            points = coords[fields]
            i, j = np.unravel_index(np.argmin(points @ points.T), (len(fields), len(fields)))
            order = np.argsort(points @ (points[i] - points[j]), kind="stable")
            for side, part in enumerate(np.array_split(fields[order], 2)):
                result[2 * g + side] = sorted(part.tolist())
        return result

    centers = np.array([normalized(coords[fields].mean(axis=0)) for fields in fields_by_group])
    pairs = list(combinations(range(48), 2))
    first, second = np.array(pairs).T
    incidence = csc_matrix(
        (np.ones(2 * len(pairs)), (np.r_[first, second], np.tile(np.arange(len(pairs)), 2))),
        shape=(48, len(pairs)),
    )
    angles = np.arccos(np.clip(np.sum(centers[first] * centers[second], axis=1), -1, 1))
    fit = milp(
        angles,
        integrality=np.ones(len(pairs)),
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(incidence, 1, 1),
        options={"mip_rel_gap": 0.0},
    )
    if not fit.success:
        raise ValueError(f"Cannot pair the 48 WF groups: {fit.message}")
    selected = [pair for pair, value in zip(pairs, fit.x) if value > 0.5]
    if sorted(i for pair in selected for i in pair) != list(range(48)):
        raise ValueError("Invalid WF group matching")
    return {k: sorted([*members[i], *members[j]]) for k, (i, j) in enumerate(selected)}


def create(source, dest, count):
    if dest.exists():
        raise ValueError(f"Choose a new directory: {dest}")
    profile = read_json(source / "project.json")
    native = profile["native"]
    geometry = native["geometry"]
    old = np.load(source / geometry["set_2layer_DW_4.npy"], allow_pickle=True).item()
    if set(old) != set(range(52)):
        raise ValueError("Expected the reference layout with 48 WF groups followed by four DH groups")
    wide = profile["grids"][profile["programs"]["WF"]["grid"]]
    deep = profile["grids"][profile["programs"]["DH"]["grid"]]
    catalogs = {
        int(r["field_id"]): (float(r["ra_deg"]), float(r["dec_deg"]))
        for r in read_table(source / wide["catalog"])
    }
    reference = {int(r["field_id"]): int(r["group"]) for r in read_table(source / wide["groups"])}
    if (
        reference != {int(f): g for g in range(48) for f in old[g]}
        or reference.keys() != catalogs.keys()
    ):
        raise ValueError("WF catalog, native geometry, and CSV membership disagree")
    fields = np.array(sorted(catalogs))
    ra, dec = np.deg2rad([catalogs[i] for i in fields]).T
    vectors = np.zeros((max(fields) + 1, 3))
    vectors[fields] = np.stack(
        (np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)), axis=-1
    )
    groups = make_wide(count, old, vectors)
    old_wf_centers = np.load(source / geometry["id_centers_2layer_DW_4.npy"])
    old_starts = np.load(source / geometry["id_starts_2layer_DW_4.npy"])
    mask = set(np.load(source / geometry["idset_galaxymask_DW_4.npy"]).tolist())
    centers, starts = [], []
    for ids in groups.values():
        center = normalized(vectors[ids].mean(axis=0))
        available = np.array([i for i in ids if i in mask])
        if not len(available):
            raise ValueError(f"No traversable field in group containing {ids[0]}")
        centers.append(available[np.argmax(vectors[available] @ center)])
        east = np.array([-center[1], center[0], 0.0])
        starts.append(available[np.argmin(vectors[available] @ east)])
    wf_members = {int(f): g for g, ids in groups.items() for f in ids}
    dh_members = {int(f): count + g - 48 for g in range(48, 52) for f in old[g]}
    if any(
        dh_members[int(r["field_id"])] != int(r["group"]) + count - 48
        for r in read_table(source / deep["groups"])
    ):
        raise ValueError("DH reference geometry disagrees with the CSV")
    groups.update({count + i: list(old[48 + i]) for i in range(4)})
    wf_version, dh_version = f"dw4-wf{count}-v1", f"dw4-dh4-after-wf{count}-v1"
    recipe = read_json(source / native["recipe"])
    recipe["excluded_dh_groups"] = [g + count - 48 for g in recipe["excluded_dh_groups"]]
    shared = os.path.relpath(source, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "layout"
        raw = stage / "raw/grid"
        raw.mkdir(parents=True)
        for name, payload in [
            ("set_2layer_DW_4.npy", groups),
            ("id_centers_2layer_DW_4.npy", np.r_[centers, old_wf_centers[48:]]),
            ("id_starts_2layer_DW_4.npy", np.r_[starts, old_starts[48:]]),
        ]:
            np.save(raw / name, payload)
        names_key = "dh_names_DW_4.npy"
        names = np.load(source / geometry[names_key], allow_pickle=True).item()
        names["by_group"] = {g + count - 48: value for g, value in names["by_group"].items()}
        names["by_id"] = {
            f: (name, label, g + count - 48) for f, (name, label, g) in names["by_id"].items()
        }
        np.save(raw / names_key, names)
        for name, path in list(geometry.items()):
            if (raw / name).is_file():
                geometry[name] = f"raw/grid/{name}"
            elif name == "w_fov_changed.npy":
                # The WFST log adapter also reads this path directly.
                shutil.copyfile(source / path, raw / name)
                geometry[name] = f"raw/grid/{name}"
            else:
                geometry[name] = (Path(shared) / path).as_posix()
        for ref, membership, version, filename in (
            (wide, wf_members, wf_version, f"wf-dw4-{count}.csv"),
            (deep, dh_members, dh_version, f"dh-after-wf{count}.csv"),
        ):
            ref.update(groups=f"groups/{filename}", group_version=version)
            write_members(stage / ref["groups"], membership)
        shutil.copytree(source / "catalogs", stage / "catalogs")
        shutil.copyfile(source / profile["targets"], stage / profile["targets"])
        (stage / "tools").mkdir()
        # A regular local entry point is required by Strategy's nightly importer.
        wrapper = f'''"""Run the shared WFST adapter against this example's private archive."""
import os
from pathlib import Path
import runpy
import sys

root = Path(__file__).resolve().parents[1]
adapter = root / {shared!r} / "tools" / "rebuild_logs.py"
os.environ.setdefault("SURVEY_STRATEGY_PROFILE", str(root / "project.json"))
sys.path.insert(0, str(adapter.parent))
runpy.run_path(str(adapter), run_name="__main__")
'''
        (stage / profile["nightly_log_adapter"]).write_text(wrapper)
        native["group_versions"] = {"WF": wf_version, "DH": dh_version}
        native["rotation_seed"] = None
        native["dh_history_seed"]["group_version"] = dh_version
        profile["revision"] += f"-wf{count}"
        write_json(stage / "project.json", profile)
        write_json(stage / native["recipe"], recipe)
        for directory in (
            "raw/nightly",
            f"logs/groups/{wf_version}",
            native["dh_history_seed"]["directory"],
            "obs",
        ):
            marker = stage / directory / ".gitkeep"
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        (stage / "README.md").write_text(
            f"# WFST with {count} wide groups\n\nWF groups are numbered 0–{count-1}. "
            f"The original four DH groups follow as {count}–{count+3}, in their original order. "
            "See the [layout and history guide](../gen/wfst-group-examples.md).\n"
        )
        stage.rename(dest)


def restore(source, dest):
    """Bootstrap the example's private archive, then use the regular Strategy importer."""
    if source == dest or (dest / "logs/exposures.csv").exists():
        raise ValueError(
            "Restore is for a fresh example. Update an existing archive with Strategy logs update."
        )
    base = read_json(source / "project.json")
    profile = read_json(dest / "project.json")
    deep = profile["grids"][profile["programs"]["DH"]["grid"]]
    if (
        base["project"] != profile["project"]
        or deep["group_version"] == base["native"]["group_versions"]["DH"]
    ):
        raise ValueError("Expected a derived WFST layout with renumbered DH groups")
    ref_members = {
        r["field_id"]: int(r["group"]) for r in read_table(source / base["grids"]["deep"]["groups"])
    }
    translated = {ref_members[r["field_id"]]: int(r["group"]) for r in read_table(dest / deep["groups"])}
    seed = profile["native"]["dh_history_seed"]
    seed_dir = dest / seed["directory"]
    seed_dir.mkdir(parents=True, exist_ok=True)
    for band in seed["bands"]:
        name = f"sci_summary_{band}.csv"
        with (source / base["native"]["dh_history_seed"]["directory"] / name).open(newline="") as inp:
            reader = csv.reader(inp)
            header = next(reader)
            rows = [[translated[int(row[0])], *row[1:]] for row in reader if int(row[0]) in translated]
        if {r[0] for r in rows} != set(translated.values()) or len(rows) != len(translated):
            raise ValueError(f"Incomplete DH migration seed: {name}")
        with (seed_dir / name).open("w", newline="") as out:
            csv.writer(out, lineterminator="\n").writerows([header, *rows])
    audit = read_table(source / "logs/nightly_import.csv")
    latest = max(audit, key=lambda r: r["night"])
    for row in audit:
        if not (source / row["source"]).is_file():
            raise ValueError(f"Missing canonical archive input: {row['source']}")
    for path in sorted((source / "raw/nightly").iterdir()):
        if path.is_file() and not path.name.startswith("."):
            target = dest / "raw/nightly" / path.name
            if target.exists() and not filecmp.cmp(path, target, shallow=False):
                raise ValueError(f"Existing local input differs: {target}")
            shutil.copyfile(path, target)
    pins = source / "logs/nightly_sources.json"
    if pins.is_file():
        shutil.copyfile(pins, dest / "logs/nightly_sources.json")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "wfst_strategy",
            "--profile",
            str(dest / "project.json"),
            "logs",
            "update",
            str(dest / latest["source"]),
        ],
        check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "restore"))
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1] / "wfst")
    parser.add_argument("--groups", type=int, required=True, choices=(24, 96))
    args = parser.parse_args()
    src = args.source.resolve()
    output = src.parent / f"wfst{args.groups}"
    if args.action == "create":
        create(src, output, args.groups)
    else:
        restore(src, output)
