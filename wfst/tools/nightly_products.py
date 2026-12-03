"""Build WF group coverage and a sky map of quality-filtered, measured exposures."""

import csv
import json
import os
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import NamedTuple

import numpy as np


BAND_COLORS = {"g": "limegreen", "u": "dodgerblue", "r": "darkorange", "i": "red", "z": "purple"}
FIELD_IN_NAME = re.compile(r"WF(\d+)sci")
REGULAR_WF_NAME = re.compile(r"WF(\d+)sci(?:-[12])?")


class GroupCounts(NamedTuple):
    notebook: Counter
    regular: Counter
    fields: dict


def _path_component(value):
    if (not isinstance(value, str) or not value or value.startswith(".") or
            "/" in value or "\\" in value or any(ord(c) < 32 for c in value)):
        raise ValueError(f"Invalid WF group product filename component: {value!r}")
    return value


def capped_exposure_fraction(exposures, group_size):
    return min(exposures / group_size, 1.0)


class WFGroupCoverage:
    """Apply one version of the WF field membership to archive and single-night tables."""

    def __init__(self, root, profile):
        wf = profile["programs"]["WF"]
        self.bands = wf["bands"]
        self.grid_name = wf.get("grid")
        self.grid = profile["grids"][self.grid_name] if self.grid_name else {}
        self.members = {}
        if self.grid.get("groups"):
            with (root / self.grid["groups"]).open(encoding="utf-8-sig", newline="") as stream:
                self.members = {r["field_id"]: r["group"] for r in csv.DictReader(stream)}
        self.sizes = Counter(self.members.values())

    def count(self, rows):
        counts = GroupCounts(Counter(), Counter(), defaultdict(set))
        for row in rows:
            name, band = row["Object"].strip(), row["Filter"].strip()
            match = FIELD_IN_NAME.search(name)
            if not match or band not in self.bands or match[1] not in self.members:
                continue
            field = match[1]
            key = self.members[field], band
            counts.notebook[key] += 1
            if REGULAR_WF_NAME.fullmatch(name):
                counts.regular[key] += 1
                counts.fields[key].add(field)
        return counts

    def write_history(self, stage, history):
        """Write one group-by-evening-date matrix per band from selected archive rows."""
        if not self.sizes:
            return {}
        version = _path_component(self.grid["group_version"])
        nights = sorted(history, reverse=True)
        dates = [date.fromisoformat(night).strftime("%y%m%d") for night in nights]
        if len(set(dates)) != len(dates):
            raise ValueError("WF group date columns must be distinct in YYMMDD format")
        products = {}
        for band in self.bands:
            name = f"sci_summary_{_path_component(band)}.csv"
            path = stage / name
            # Distinct filter names can alias the same file on a case-insensitive volume.
            with path.open("x", encoding="utf-8", newline="") as out:
                writer = csv.writer(out, lineterminator="\n")
                writer.writerow(["group", *dates])
                for group, size in self.sizes.items():
                    values = [capped_exposure_fraction(history[night][group, band], size)
                              if history[night][group, band] else "" for night in nights]
                    writer.writerow([group, *values])
            products[name] = f"logs/groups/{version}/{name}"
        return products


def write_group_coverage(path, root, profile, night, rows):
    groups = WFGroupCoverage(root, profile)
    counts = groups.count(rows)
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(("night", "grid", "grid_version", "group_version", "group", "band",
                         "group_size", "observed_exposures", "observed_fields", "field_fraction",
                         "notebook_exposures", "capped_exposure_fraction"))
        for band in groups.bands:
            for group, size in groups.sizes.items():
                key = group, band
                fields = len(counts.fields[key])
                writer.writerow((night, groups.grid_name, groups.grid["version"], groups.grid["group_version"],
                                 group, band, size, counts.regular[key], fields, fields / size,
                                 counts.notebook[key], capped_exposure_fraction(counts.notebook[key], size)))
    return {"wf_group_exposures": sum(counts.regular.values()),
            "notebook_group_exposures": sum(counts.notebook.values())}


def render_observed(path, night, points, reference):
    """Draw the notebook's centered rectangles from measured ICRS coordinates."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.collections import PatchCollection
    from matplotlib.colors import ListedColormap
    from matplotlib.figure import Figure
    from matplotlib.image import BboxImage
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle
    from wfst_strategy.plot_daily_plan import _field_boxes, _field_width, _project_mask

    with reference.open("rb") as stream, np.load(stream, allow_pickle=False) as data:
        mask = _project_mask(data["mask"])
        grid_ra, grid_dec, widths = (data[k] for k in ("grid_ra_deg", "grid_dec_deg", "width_deg"))
        height = float(data["height_deg"].item())

    fig = Figure(figsize=(10, 6), facecolor="white")
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111, projection="mollweide")
    fig.subplots_adjust(top=.85, bottom=.19, left=.075, right=.97)
    image = BboxImage(ax.bbox, origin="lower", interpolation="nearest",
                      cmap=ListedColormap(["white", (.86, .86, .86)]), zorder=0)
    image.set_data(mask)
    image.set_clim(0, 1)
    image.set_clip_path(ax.patch)
    ax.add_artist(image)

    handles = []
    for band, color in BAND_COLORS.items():
        patches = []
        for ra, dec in points[band]:
            width = _field_width(ra, dec, grid_ra, grid_dec, widths)
            # The observed coordinates are the centers of the field rectangles.
            bottom, top = max(-90, dec - height / 2), min(90, dec + height / 2)
            for left, low, right, high in _field_boxes(ra - width / 2, bottom, width, top - bottom):
                x, y, w, h = np.deg2rad((left, low, right - left, high - low))
                patches.append(Rectangle((x, y), w, h))
        if patches:
            ax.add_collection(PatchCollection(patches, edgecolor=color, facecolor="none",
                                              alpha=.45, linewidth=1, zorder=3))
        handles.append(Line2D([], [], color=color, label=f"{band} ({len(points[band])})"))
    ticks = np.arange(-150, 151, 30)
    ax.set_xticks(np.deg2rad(ticks))
    ax.set_xticklabels([f"{int((270 - x) % 360 / 15)}h" for x in ticks])
    ax.set_xlabel("Right ascension (ICRS, east to the left)")
    ax.set_ylabel("Declination")
    ax.tick_params(labelsize=8)
    ax.grid(True, color="#afb6b8", linewidth=.6)
    fig.suptitle(f"WFST observed exposures  ·  {night}", y=.97, fontsize=15)
    fig.text(.5, .894, "Ellipticity < 0.15     FWHM < 2.5     Background < 7000     N_Sources > 700",
             ha="center", fontsize=9)
    fig.legend(handles=handles, loc="lower center", ncol=len(handles), frameon=False)
    fig.savefig(path, format="png", dpi=150)


def write_products(stage, root, night, daily_csv, *, quality):
    from wfst_strategy.config import daily_plot_reference

    profile_path = Path(os.environ.get("SURVEY_STRATEGY_PROFILE", root / "project.json")).resolve()
    root = profile_path.parent
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    profile["_root"] = root
    with daily_csv.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))

    counts = write_group_coverage(stage / "group_coverage.csv", root, profile, night, rows)
    points = {band: [] for band in BAND_COLORS}
    for row in rows:
        band = row["Filter"].strip()
        if band in points and quality(row) == "accepted":
            ra, dec = float(row["RA"]), float(row["Dec"])
            if not (0 <= ra < 360 and -90 <= dec <= 90):
                raise ValueError(f"Invalid measured coordinates for {row['ID']}")
            points[band].append((ra, dec))
    reference = daily_plot_reference(profile) or root / "reference" / "sky" / "plan_map.npz"
    render_observed(stage / "observed.png", night, points, reference)
    counts["observed_map_by_band"] = {band: len(coords) for band, coords in points.items()}
    counts["observed_map_exposures"] = sum(counts["observed_map_by_band"].values())
    prefix = f"logs/nightly/{night:%y%m%d}"
    return {"group_coverage.csv": prefix + "_group_coverage.csv",
            "observed.png": prefix + "_observed.png"}, counts
