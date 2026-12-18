# WideFieldSurvryStrategyData

This repository contains telescope project directories and shared tools. The WFST snapshot contains the original nightly logs, field catalogs, exposure history, and survey configuration used to replay those observations. It was prepared on 2026-12-02. The survey profile uses relative paths, so you can move the whole data directory to a Linux server or a shared drive. [WFST project profile](wfst/project.json)

To create a profile from your own fields and observing rules, see the [project generator guide](gen/README.md).

Two complete WFST examples provide alternative WF partitions over the same 1,323 pointings. The four DH groups follow the WF IDs in each profile. [24-group profile](wfst24/project.json) · [96-group profile](wfst96/project.json) · [Layout and history guide](gen/wfst-group-examples.md)

## Directory responsibilities

| Path | Responsibility |
|---|---|
| `gen/` | Create a telescope project from user requirements and input tables. `gen/example/` contains synthetic inputs; new telescope directories are created on demand. |
| `tools/temp_editor/` | Shared offline editor source for any compatible telescope profile. |
| `<telescope>/tools/` | Telescope-specific adapters, including WFST nightly log import. |
| `<telescope>/raw/nightly/` | Original delivered observing logs. Preserve these sources even when two nights have identical empty files. |
| `<telescope>/raw/grid/` | Native geometry inputs and their provenance. |
| `<telescope>/catalogs/`, `groups/`, `targets.csv` | Standardized pointings, group membership and program target assignments. |
| `<telescope>/logs/` | Imported cumulative histories, nightly products and audit records. |
| `<telescope>/obs/YYMMDD/` | Canonical official lists, period files, maps and rotation snapshots. No flat copies are maintained in `obs/`. |
| `<telescope>/trials/<run>/` | Independent trial outputs and comparisons, ignored by Git. All WFST trials previously under `obs/trials/` have moved here. |
| `<telescope>/survey-editor.html` | Current generated editor, ignored by Git. |
| `wfst/trials/archive/temp-editor/` | Historical dated editor export, preserved locally. |
| `wfst/archive/legacy-obs/` | Superseded flat-layout output that differs from the canonical dated output. The old December 3 map is retained here. |

WFST's `logs/groups/` and `logs/legacy/sci_list/` have separate roles: the former holds current WF group histories; the latter is the migrated DH history seed. The active profile still references a traversal mask under `raw/grid/archived-dw2/`. The directory name does not imply that every file in it is unused. Preserve both dependencies when copying or reorganizing a project.

The archived `reference/sky/plan_map.npz` matches the engine's packaged plotting reference. The operational profile uses `builtin:wfst`; the Data copy supports archive reconstruction and fallback use. `observations.csv` retains coordinate-bearing records, while `exposures.csv` is the matched science ledger with quality decisions. These products are intentionally separate.

## Edit the nightly survey draft

Use the shared [nightly survey editor](tools/temp_editor/) with any telescope's `project.json`. From the Data checkout, open a browser draft for the local observing night:

```sh
python3 tools/temp_editor --profile wfst/project.json
```

The command builds and opens `wfst/survey-editor.html`. Open that same file on subsequent nights. The date picker starts on today's date in the telescope's time zone. Select another date to load that night's saved plan or the project defaults. Drafts are stored separately for each night. Run the command again after changing project catalogs or receiving another saved night plan. The page works offline.

Pass another telescope's profile to generate its editor there. Use `--night YYYY-MM-DD` to open a specific date or `--no-open` to build the editor on a headless machine. Use `--night YYYY-MM-DD --output /path/to/night.html` to export a portable snapshot of one night. Python 3.9 or later reads JSON and CSV inputs. NumPy enables native binary pointing grids.

Open a science program to edit its nightly participation, filters and exposure recipe. Grid programs expose their pointing groups. Recurring programs list their own target IDs and coordinates. For WFST, `EX.NEP` and `EX.M31` are separate programs in the EX family and follow the WF filters for that night. The shared page reads the selected telescope's program list.

Open **Temp** to edit temporary targets. Use **Temp group** to join a group, create one, or keep a target independent. The member list previews the order within each filter. A saved night plan supplies its actual bands, allocation and exclusions when available. Other nights show the configured defaults and the local observing-night bounds. Changes stay in the browser draft for that project and night. **Export draft JSON** downloads the edits for review. The editor leaves the project's catalogs and observing lists untouched. Exported drafts record science and temp changes together. Applying the draft to the scheduler is a separate step.

## Logs in a Git checkout

Git preserves the `wfst/raw/nightly/` and `wfst/logs/` directories with `.gitkeep` files. To run the WFST example below after cloning, copy `exposures.csv` from your data archive into `wfst/logs/`. For a complete copy of the snapshot, restore the nightly CSV/XLSX files to `wfst/raw/nightly/` and the two import summaries to `wfst/logs/` before checking `SHA256SUMS`. The generator example includes a small synthetic log and can run immediately. [Generator example](gen/README.md)

## Configure another telescope

Follow the [telescope configuration tutorial](gen/telescope-configuration.md) for a field-by-field worksheet, a runnable example using real WFST grids, temp group definitions, a 96-group variant, log ingestion and the distinction between generic and native WFST scheduling. [Example requirements](gen/wfst-example/requirements.json) · [Example targets](gen/wfst-example/targets.csv)

## Getting started

Install the engine once in your Python environment by running `python -m pip install '.[full]'` from the root of any `WideFieldSurvryStrategy` checkout. Then run the commands below from this data repository's root. Both checkouts can be renamed or moved independently. From another working directory, pass an absolute profile path or a path relative to that directory.

```sh
profile=wfst/project.json
python -m wfst_strategy --profile "$profile" validate
python -m wfst_strategy --profile "$profile" report --since 2026-11-25 --as-of 2026-12-01 --output output/wfst-week.json
python -m wfst_strategy.plot_sky_map --input output/wfst-week.json --band r --output output/wfst-r.png
python -m wfst_strategy --profile "$profile" plan --start 2026-12-02T22:00:00+08:00 --end 2026-12-02T22:30:00+08:00 --available-bands u g r --output output/wfst-draft.json
```

The last command saves the half-hour WFST draft in `wfst/obs/261202/261202_daily_update.csv` and its planned pointing map in `wfst/obs/261202/261202_daily_update.png`. The directory and filenames use the local observing-night date in the selected telescope’s time zone. A rerun updates an existing generic draft for that night. The JSON draft also goes to the specified `--output` path, relative to the working directory in this example. The project stores new `temp` requests in `wfst/state/requests.sqlite3` inside the data directory.

### Build a WFST period plan

Install the strategy engine with its WFST scheduling dependencies and select this profile from any working directory. Restore the group histories and rotation seed listed below when working from a fresh clone. Generate a trial in a new directory with the desired bands for each program.

```sh
survey-strategy --profile /path/to/wfst/project.json plan-night --night 2026-12-03 \
  --wf-bands u r --dh-bands u g r --output-dir /path/to/wfst/trials/new-run
```

The example fixes WF to u and r. Omit `--wf-bands` for automatic comparison of complete schedules across the configured filter sets. The operational WFST cadence is 4 to 7 nights per pointing and filter, based on the last accepted observation. The recipe explicitly uses `wf_balance.monthly_constraint_mode: "soft"`: monthly history informs preferences and diagnostics but supplies no per-exposure quota or final rejection cap. After timing and visibility checks, candidate ranking preserves critical revisit service and due visits, then prefers a smaller nightly WF filter-count range, more same-pointing pairs, more WF exposures and a smaller monthly range. Some revisit obligations can remain unserved and must be reported.

Each active field and filter contributes at most once per local observing night to the WF visit count. `window_nights: 30` includes the planned night, with the previous 29 nights supplying retained history. `bands_per_night` controls automatic filter count, `bands` supplies the pool, `same_night_pair_bands` selects the paired filters, and `nightly_balance` enables nightly-count comparison. The current pairing is u/g. Explicit `monthly_constraint_mode: "hard"` restores the historical monthly-cap policy. Set `wf_balance` to `null` to use the fixed WF filter recipe and native repeat score. Inspect `night-plan.json` for the effective mode, selected filters, nightly counts, pairing, per-filter revisit omissions and projected monthly counts. Projected accepted visits assume successful execution and quality acceptance.

For a new official night, omit `--output-dir` to publish numbered period CSVs, a period index, the merged CSV, maps, and a rotation snapshot in `obs/YYMMDD/`. The dated directory uses the local observing night of the selected telescope. The profile provides the site and timezone. The native recipe selects the nightly WF/DH settings, recurring NEP and M31 programs, and the project's optional temporary-target catalog. The engine and data can live in independently named directories. Install Strategy into the active Python environment and select this Data project with `--profile`; no fixed sibling location is required. New trial outputs must be outside the entire `obs/` tree. Strategy uses earlier `obs/YYMMDD/rotation.json` snapshots for approved rotation state and ignores snapshots in `trials/`, including migrated old trials. [WFST recipe](wfst/native_recipe.json)

Each new WFST night considers enabled entries in `optional_temp_catalog`. The catalog path is relative to the telescope project directory. Set a row's `enabled` value to `false` to suspend it or `true` to resume it. The thirteen rows restored from the notebook have open observing windows and use the night's WF filters. The scheduler applies their configured group, proximity, placement and exposure settings. A candidate can therefore receive fewer visits than the number of selected filters. To add a required visit for a particular night, provide a request in `--spec` or select a registered request with `--temp TARGET_ID`. Naming an additional target keeps the project's optional candidates in consideration. [WFST optional candidates](wfst/catalogs/extra-notebook-v1/temp_candidates.csv)

| Input or state | Location relative to `wfst/` | Role |
| --- | --- | --- |
| Site, geometry and program selection | `project.json`, `native_recipe.json` | `native.geometry` maps the driver's logical filenames to local files. Its `group_versions` identify the matching WF and DH memberships. |
| Pointings, group centers and starting fields, active mask, DH corrections and field widths | `raw/grid/` | The DW_4 layout supplies membership, centers and start fields. The night driver uses `archived-dw2/idset_galaxymask_DW.npy` as its traversal mask. Six entries differ from the later DW_4 mask. |
| Galactic extinction map | `reference/sky/EBV_SFD98_1_512.fits` | Shared native plotting input. The compressed `plan_map.npz` also supports the report and daily-map tools. |
| Observing history, locally restored or rebuilt | `logs/groups/<WF group version>/sci_summary_{u,g,r}.csv`, `logs/exposures.csv` | The matrices drive WF cadence and dither choices. Subsequent matched DH ledger exposures continue the DH dither history. |
| Migrated DH history through 2026-12-02 | `logs/legacy/sci_list/sci_summary_{u,g,r}.csv` | The Dec 3 replay uses the four DH rows in each archived table. For later dates, each night's matched DH exposures in a group and band are divided by the group size and capped at one. Only nights strictly earlier than the planned night contribute. |
| Initial high-altitude rotation | `logs/native/rotation_seed.json` | The Dec 2 migration seed contains the ten last-pick timestamps available before Dec 3. Entries dated Dec 3 were excluded. A fresh start can set `native.rotation_seed` to `null`. |
| Approved planner state | `obs/YYMMDD/rotation.json` | Plans consume the latest earlier snapshot for the active WF group version. A trial writes its state in its own output directory. Actual exposure history is updated separately from delivered observing logs. |

Back up `raw/nightly/` and `logs/` separately from Git. The WFST group matrices and exposure ledger can be rebuilt from the nightly files. The two migration inputs, `logs/legacy/sci_list/` and `logs/native/rotation_seed.json`, must be included in a backup for reproducible replay.

The [2026-12-03 period index](wfst/obs/261203/index.csv) covers all 517 approved exposures. The two row-index columns in the final CSV reset at each period boundary. Matching these indices, shutter times, filters and pointings to the archived notebook run recovers 34, 81, 81, 114, 193 and 14 exposures in periods 0 through 5. Period 0 omits the twelve M31 r-band exposures removed from the final list. Periods 1 through 5 retain the original native CSVs. The period maps use the final commanded coordinates, including the DH pointing corrections.

### Update the WFST log

From the data repository root, pass the delivered nightly file directly to the installed engine. WFST accepts Excel (.xlsx), CSV and delimited text (.txt) with the WFST observing-log columns.

```sh
python -m wfst_strategy --profile wfst/project.json logs update /path/to/WFST_261202.xlsx
```

The update archives the original file in `wfst/raw/nightly/` and refreshes two cumulative histories inside the WFST data directory.

- `wfst/logs/observations.csv` contains the individual observations with measured coordinates from the archived nights.
- `wfst/logs/groups/<group_version>/sci_summary_<band>.csv` contains one WF group per row and one archived night per date column, newest first. The current `dw4-wf48-v1` tables cover u, g and r. Through 2026-12-02 they cover 48 groups across 305 archived nights.

The per-night observation table, group coverage table and observed pointing map go in `wfst/logs/nightly/`. The legacy notebook snapshot for u, g and r is archived separately under `wfst/logs/legacy/sci_list/`. [Nightly log guide](wfst/tools/log-import.md#output-files)

### Historical replay for the December 1 observing night

The archived allocation ran from 03:23:17 through 07:03:35 China Standard Time (UTC+08:00) on December 2, 2026, with the g and r filters. The local observing-night date is December 1, hence the `261201` filenames. These files show a draft generated by replaying that allocation with the current planner. [Replay exposure list](wfst/obs/261201/261201_daily_update.csv) · [Replay sky map](wfst/obs/261201/261201_daily_update.png)

## Fields, groups, and targets

| Resource | Contents and provenance |
|---|---|
| [WF fields](wfst/catalogs/wf-grid-v1/catalog.csv) and [WF groups](wfst/groups/wf-dw4-48.csv) | The original full grid contains 6,015 field IDs. The WF catalog contains the 1,323 distinct fields in groups 0–47 of `set_2layer_DW_4.npy`. Coordinates are in ICRS degrees, converted from radians in the source. |
| [Corrected DH fields](wfst/catalogs/dh-corrected-v1/catalog.csv) and [DH groups](wfst/groups/dh-dw4-4.csv) | Groups 48–51 contain 27 fields each. The numeric IDs were matched to member names using `dh_names_DW_4.npy`, and the pointings came from `DHugr_pointing_new.txt`. The full catalog includes groups that were omitted on individual nights. |
| [Original grid files](wfst/raw/grid/) | Archived from `WFST/data/` in the original project. These files contain the original fields, DW_4 group membership and centers, the active mask, DH names and corrections, and the field widths used for WF dithers. |
| [Special-program catalog](wfst/catalogs/extra-notebook-v1/catalog.csv) | The full-night scheduling cell in `notebooks/WFST_daily_update_full_night.ipynb` supplied the coordinates, exposure times, placement, grouping, and required-member flags for 5 NEP members and 12 M31 members. On odd-numbered days of the month, the notebook adds 0.031 radians to the RA of 10 M31 members. The table records the base positions and odd-day offsets separately. Two M31 entries share a display name and have distinct target IDs. |
| [Optional temporary-target candidates](wfst/catalogs/extra-notebook-v1/temp_candidates.csv) | The same notebook supplies 12 grid fields and the sky coordinates of LRD. Each row preserves its exposure duration, group, maximum separation and placement. The `enabled` column controls nightly participation. |
| [Survey target table](wfst/targets.csv) | Contains 1,448 targets across WF, DH, EX.NEP, and EX.M31. All 17 EX members are available for reporting. Their `active=false` flag applies to the generic field planner. The native period planner reads the grouped members of NEP and M31 from the recurring catalog when their programs are enabled in the recipe. |
| [SFD extinction map](wfst/reference/sky/EBV_SFD98_1_512.fits) and [nightly plotting reference](wfst/reference/sky/plan_map.npz) | The plotting reference stores the mask derived from the archived SFD FITS map and the geometry used for the original WFST field rectangles. The data archive retains this copy of the plotting reference. The WFST profile uses `"daily_plot_reference": "builtin:wfst"` to load the copy packaged with the strategy engine. |

To regenerate the reference, run `python -m wfst_strategy.build_plan_map --data-dir wfst --output output/plan_map-review.npz` from the data repository root with the engine and Healpy installed. The builder reads the archived FITS, grid, and width files. The existing `wfst/tools/build_plan_map.py` command also calls this engine module. [Archive rebuild script](wfst/tools/build_plan_map.py)

The original notebook also used DW_2 files to summarize past observations. This exposure-by-exposure replay uses positions checked against the DW_4 targets. To determine which scheduling groups were used on a particular night, consult that night's schedule. [Three archived DW_2 source files](wfst/raw/grid/archived-dw2/)

Group membership and field coordinates have independent versions. The source material documents 48 WF groups. To use an official 96-group mapping, add the new table under `groups/` and update `groups` and `group_version` in the profile. If pointings also change, create a new grid version and recheck the assignments of historical exposures. For a native WFST run, provide the corresponding membership, start fields, centers and DH mapping in `native.geometry`, update `native.group_versions`, and regenerate group histories. Bind new DH history and WF rotation seeds to their respective group versions.

## Exposure history and survey rules

The original 2026-12-02 snapshot contains 304 XLSX/CSV pairs spanning 2026-02-01 through 2026-12-01. The source selected for each night contributed a combined 109,549 records with coordinates. Of those, 75,452 unique exposures passed the program, filter, and positional matching checks. The replay classified 62,864 as accepted, 12,585 as rejected, and 3 as pending. The other records comprised 3,089 focus exposures, 29,563 unmatched target names, 1,020 positions outside the matching tolerance, and 425 exposures in filters outside the program recipe. The original files retain these records. Of the selected input tables, 25 had no exposure rows.

The nightly audit records the counts for each night. The summary records totals, source substitutions, and matching tolerances. The import guide explains how to build a new snapshot from the original files. The local files are `wfst/logs/nightly_import.csv` and `wfst/logs/import_summary.json`. [Import guide](wfst/tools/log-import.md)

The original nightly files came from `WFST/data/wfstlog/`. The XLSX and CSV for a given date represent the same source. The replay interprets the local time in each exposure ID in `Asia/Shanghai`, converts it to UTC, and uses local noon as the observing-night boundary. The observing team has yet to confirm log completeness and official quality decisions night by night. The profile therefore leaves `complete_nights` empty, and reported frequencies are lower bounds. [Exposure log directory](wfst/logs/) · [Original nightly log directory](wfst/raw/nightly/)

For this replay, an `accepted` exposure met all four strict thresholds in the notebook's plotting code (`Ellipticity < 0.15`, `FWHM < 2.5`, `Background < 7000`, and `N_Sources > 700`). The plot title gives a source-count threshold of 800. The import statistics account for missing quality measurements, unreliable positional matches, and filters outside the program recipe. Matching exposure centers to current fields or known dithers establishes target identity. An exact sky-area measurement requires the camera footprint. See `wfst/logs/import_summary.json` for the snapshot totals.

The current WF profile uses u/g/r, a revisit interval of 4 to 7 local observing nights and a seven-night freshness window. These settings supersede the original snapshot's 3-to-4-night WF example. The DH profile uses a 1-to-2-night interval and one exposure of at least 90 seconds per band for a complete visit. Shorter accepted exposures still count toward exposure frequency. The site is Lenghu. Read the selected profile and native recipe for the instrument limits, program recipes and nightly planning rules.

The `raw/grid/` and `raw/nightly/` directories preserve the originals. The derived CSV for 2026-04-15 duplicates the CSV for 2026-04-16. The original XLSX workbooks contain different records for those two nights, so the replay uses the April 15 workbook for April 15. The exposure history is built from individual nightly records. Group percentages, schedule files, and cumulative snapshots are excluded.

The raw and derived log hashes in `SHA256SUMS` identify the original snapshot. A nightly update changes the working log hashes. To check a restored copy of the snapshot, run `shasum -a 256 -c SHA256SUMS` or, on Linux, `sha256sum -c SHA256SUMS`. The SHA-256 digest of the original notebook is `a6d789623509da0171ac038cbd07c438723a8430fcfef031ee648af43216f5dc`.
