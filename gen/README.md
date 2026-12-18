# Generate a survey project

For a guided WFST-based example and a configuration worksheet, start with the [telescope configuration tutorial](telescope-configuration.md). It explains generic versus native scheduling capabilities before adapting the inputs to another telescope.

Describe your survey in a JSON file and supply target coordinates, a grid catalog, or exposure records. The generator writes the project profile, target list, grid catalogs, group assignments, and exposure log in a format that `WideFieldSurvryStrategy` can read. Install the engine once in the Python environment used by the generator. From the engine checkout, run `python -m pip install '.[full]'`. For source development, you can instead put your chosen engine checkout on Python's `PYTHONPATH`. The data tools use the importable package first. An adjacent checkout named `WideFieldSurvryStrategy` is a fallback when the package is unavailable.

## Run the example

From the root of this data checkout, check the example inputs and create the synthetic project in `demo_survey/`. The output directory must be new or empty. For your own project, pass your requirements file to `--spec` and choose an output directory such as a new `your_telescope/` directory. The repository does not maintain an empty telescope placeholder.

```sh
python3 gen/create_project.py --spec gen/example/requirements.json --dry-run
python3 gen/create_project.py --spec gen/example/requirements.json --output demo_survey
```

Open `demo_survey/survey-editor.html` directly in a browser. The generator prints its path under `editor` and builds it from the new telescope's programs, fields, groups, filters and time zone. The date picker starts on the telescope's local date. You can switch nights and save a separate draft for each. After editing a catalog or adding a saved night plan, refresh the same entry from the Data checkout:

```sh
python3 tools/temp_editor --profile demo_survey/project.json --no-open
```

For temporary targets, define a program with `kind: "temp"`. In its targets CSV, give members of a bound group the same nonnegative integer in `legacy_group` and leave independent targets blank. Rows supply the member order. To use your own column name, map it in the requirements, for example `"target_columns": {"legacy_group": "bundle_id"}`. The editor shows these bindings in the nightly draft.

From the same data repository root, validate the generated profile and run reports, maps, and schedules with the installed engine. Plotting and scheduling use the engine's full dependencies.

```sh
profile=demo_survey/project.json
python -m wfst_strategy --profile "$profile" validate
python -m wfst_strategy --profile "$profile" report --as-of 2023-12-01 --output output/example-report.json
python -m wfst_strategy --profile "$profile" map --as-of 2023-12-01 --band r --output output/example-r.png
python -m wfst_strategy --profile "$profile" plan --start 2023-12-09T02:00:00Z --end 2023-12-09T02:30:00Z --available-bands g r i --output output/example-draft.json
```

The example defines a three-band `Wide` program with six grid fields in two groups and a `Deep` program with one target specified by its own coordinates. [Example requirements](example/requirements.json)

Use the four sample exposure records to check how visits are counted. On the local observing night of December 1, `Wide/F000001` had one accepted g exposure and one accepted r exposure. Together they count as one visit, so the next visit is due December 4–5. `Deep/South-A` had one 60-second i exposure. Its visit requires two. [Target list](example/targets.csv) · [Raw observing log](example/observations.csv) · [Column and quality mapping](example/mapping.json)

## Define your own survey

Copy `example/` and edit the copy. Relative input paths inside the requirements JSON resolve from that file's directory. The CLI arguments `--spec` and `--output` accept absolute paths or paths relative to the current working directory.

| Input | What to specify |
|---|---|
| Project and observing rules | Set `project`, `revision`, `facility`, `instrument_id`, the IANA `timezone`, and the local `night_boundary_hour`. In `programs`, give each program its filters, exposure time, exposures per band, priority, revisit interval, and optional freshness window for coverage in each band. With `visit_rule=any`, an accepted exposure in any configured band qualifies that night as a visit. With `sequence`, all required exposures must be completed on the same observing night. |
| Grid fields | Set `version` for each entry in `grids`. Use `catalog` to import a CSV with `field_id,ra_deg,dec_deg` and ICRS coordinates in degrees. Use `catalog_columns` to map standard names to source columns. To generate a grid, set `region` to the starting RA, RA span, lower and upper Dec limits, and RA and Dec step sizes. RA advances from the start, excludes the end of the span, and can cross 0°. Dec advances from the lower limit and includes the upper limit when a step lands on it. The generator places one center at each included pole. The instrument determines the exposure footprint around each field center. |
| Groups | Within a grid, set `groups` to a CSV with `field_id,group` and assign each field to one group. Alternatively, set `group_count` to generate groups with balanced field counts. Both methods require a `group_version`. The group count can be at most the number of fields. Omit the group settings for an ungrouped grid. |
| Targets | Set a program's default `grid` and include the program in `all_grid_targets` to use every field as a target. Each target then inherits its field ID. For selected fields, supply `program,target_id,field_id` in the `targets` CSV. For independent targets, supply `program,target_id,ra_deg,dec_deg`. Use `target_columns` to map standard names to source columns, for example `{"target_id":"Name","ra_deg":"RA","dec_deg":"Dec"}`. Standard column names work directly. |
| Exposure history | Set `exposures` to one CSV path or a list of paths. The standard columns are `exposure_id,observed_at,program,target_id,band,seconds,quality`. For custom columns, set `exposure_mapping` to a mapping file and map source quality values to `accepted`, `rejected`, or `pending`. If you have no exposure history, omit the exposure input to create an empty log with its column headers. List only local observing nights with confirmed complete records in `complete_nights`. The default is an empty list. |
| Site and instrument | To schedule at the telescope's fixed location, set `latitude_deg`, `longitude_deg`, and `elevation_m` together in `site`. An omitted, null, or empty `site` selects the WFST default at Lenghu. In `instrument`, specify readout, slew, and filter-change times, minimum target altitude, maximum solar altitude for an exposure, and minimum angular separation from the Moon. Both sections are optional for historical statistics. The example values describe a synthetic observatory. |
| Nightly observing window | Set the optional top-level `night_sun_altitude_deg` to the solar altitude in degrees used to determine dusk and dawn at your site. WFST uses −19°. An explicit start or end time overrides the corresponding solar boundary for that plan. |

For ongoing nightly ingestion, add the adapter and the observatory's filename convention to your requirements. This example accepts `ChileCam_2026-12-02.txt` from a camera that dates its nightly logs with a four-digit year.

```json
{
  "nightly_log_adapter": "camera/read_night.py",
  "nightly_log_filename_pattern": "ChileCam_(?P<night>[0-9]{4}-[0-9]{2}-[0-9]{2})[.]txt",
  "nightly_log_date_format": "%Y-%m-%d"
}
```

The generator resolves the adapter path from the requirements file, copies the one Python entry script into `tools/` and creates `raw/nightly/` for originals. Put additional imported local modules alongside the generated entry script or install them in its Python environment. The filename pattern matches the entire filename case-insensitively. Its `night` group must parse with the supplied date format (default `%y%m%d`). The adapter defines the file contents, time convention, target mapping and quality rules for the telescope. Include any initial exposure history when building a new snapshot. The full WFST profile and its reader show how to support Excel, CSV and delimited text with the same observing columns. [WFST profile](../wfst/project.json) · [WFST import guide](../wfst/tools/log-import.md)

By default, the nightly PNG plots commanded pointing centers by filter. Set `"daily_plot_reference": "builtin:wfst"` to use the WFST field rectangles and extinction mask packaged with the engine. To supply your own compatible numeric NPZ, set the same key to its path in the requirements file. The generator archives that input and records a profile-relative path.

## Review and reproduce the output

Each output project contains `project.json`, `targets.csv`, `logs/exposures.csv`, and an `obs/` directory. A subsequent `plan` run fills `obs/YYMMDD/YYMMDD_daily_update.csv` and `obs/YYMMDD/YYMMDD_daily_update.png` with the exposure list and pointing map for the local observing night. Grid catalogs are written under `catalogs/`, and group assignments under `groups/` when configured. The original requirements are saved in `raw/requirements.json`, with input CSVs and mapping files under `raw/inputs/`. Pass `raw/replay.json` to `--spec` to rebuild the project in a new directory.

Each generated project includes Git ignore rules for the offline editor, trial outputs, and local observing logs. Directory markers preserve the log directories in a clone. Restore `logs/exposures.csv` from your data archive before running the survey. To rebuild instead, restore the original exposure inputs at the paths listed in `raw/replay.json` (relative to `raw/`) and run the generator with that replay file. The project checksum list covers the restored files as well.

The project’s `SHA256SUMS` covers the snapshot inputs, generated science tables and configuration. The refreshable editor is excluded. To verify them, run `sha256sum -c SHA256SUMS` from the output project's root directory. On macOS, use `shasum -a 256 -c SHA256SUMS`.

The generator preserves extra columns in standard-format exposure logs, including provenance fields such as `source_path`. To archive an external observing log, list it explicitly in the requirements file. When changing grids, check how historical exposures correspond to the new fields. The same field ID can represent different coordinates in different grids.

Run the generator regression tests from `WideFieldSurvryStrategyData/` with `python3 -m unittest discover -s gen/tests -v`.

## Create a project through DSH

You can describe a project to DSH in English. For example, “Build a grid from the RA and Dec columns in my table, split it into eight groups, and revisit each pointing in g and r every three to four nights. Save the project in my new directory.” Supply the column names, angular units, and exposure requirements. For scheduling, also provide the instrument parameters and any telescope site recorded in your project. DSH puts the requirements into the same JSON format and runs the generator.
