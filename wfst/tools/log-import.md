# Import a WFST nightly observing log

From the `wfst/` directory, pass one delivered file directly to the installed engine. This example uses the original Excel file for the night of December 2, 2026.

```sh
python -m wfst_strategy --profile project.json logs update /path/to/WFST_261202.xlsx
```

For CSV or plain text, use the same command with `/path/to/WFST_261202.csv` or `/path/to/WFST_261202.txt` as the input. The command archives the supplied bytes under `raw/nightly/` and refreshes the observing history. Running it again with the same file counts each exposure once. Once a source has been selected for a night, use `--replace` to apply a corrected version or switch to a different format for that night. On a switch of format, the archive retains both originals. Subsequent rebuilds use the choice recorded in `logs/nightly_sources.json`.

Inspect the nightly audit for coordinate-bearing input rows, matched science exposures, quality outcomes and skipped records. An exposure taken on the morning of December 3 belongs to December 2's file until the local noon boundary. Add a date to the profile's `complete_nights` when the observing team confirms complete records for that night.

## Input files

The full WFST profile matches the entire basename case-insensitively against `^WFST_(?P<night>[0-9]{6})\.(?:xlsx|csv|txt)$`. The `night` group captures the local evening date and `%y%m%d` maps `261202` to 2026-12-02. The file must contain one observing night in the WFST tabular layout. Supply the original column names, including `ID`, `Object`, `Filter`, `ExposureTime`, `RA` and `Dec`. Quality uses `Ellipticity`, `FWHM`, `Background` and `N_Sources`. The reader skips rows missing either RA or Dec when creating the observation tables.

| Format | Table layout |
|---|---|
| Excel (`.xlsx`) | Column names in the first worksheet, followed by observing records. |
| CSV (`.csv`) | UTF-8, with an optional byte-order mark. Use a header and records separated by commas, tabs or pipes. A leading unnamed pandas index column is accepted. |
| Plain text (`.txt`) | UTF-8, with an optional byte-order mark. Use commas, tabs, pipes or whitespace between fields. In whitespace tables, quote text fields that contain spaces. |

For a night without a recorded source selection, the importer uses the first available format in the order XLSX, CSV, then TXT. The archived April 15, 2026 CSV duplicates April 16. Restore the April 15 workbook to reproduce that historical night. Files named `obs_seq_all_*.csv` are earlier cumulative products.

## Rebuild a separate snapshot

After cloning, restore the nightly source archive to `raw/nightly/` and restore `logs/nightly_sources.json` if it records subsequent source choices. To inspect a standalone rebuild, run the following from `wfst/` with NumPy installed and a new output directory.

```sh
python tools/rebuild_logs.py --output-dir logs-rebuilt
```

## Matching exposures to targets

The importer selects candidate targets by the name in the log, then calculates the great-circle separation between the logged coordinates and each candidate center. It retains a record when exactly one member matches within 0.04°. This tolerance identifies targets. Measuring the effective sky area requires separate footprint information.

- **WF.** The importer checks the nominal field center for names ending in `-1`, the eastward dither center for `-2`, and either center for a name without a suffix. The original script defines the offset as the archived RA width of each field multiplied by `1.02/3`.
- **DH.** The importer checks each name and corrected position against the current layout. Names unique to an older layout remain in the original logs. Exposures in bands outside the current profile appear only in the import audit.
- **EX.** The importer checks the original target names and member coordinates. Positions distinguish the two M31 members that share a name. For members with odd-day offsets in the notebook, the replay accepts either the base position or the known offset position. This identifies the pointing from the observation itself, independently of the date when the schedule was generated.

## Times and quality

The importer interprets the time in each SCI exposure ID in `Asia/Shanghai`, converts it to UTC, and checks that the observing night agrees with the source file date, using local noon as the boundary. It collapses duplicates with the same physical exposure ID and stops on conflicting records. The replay uses the quality thresholds in the notebook's plotting code. Missing or nonfinite metrics produce a `pending` result. The source table's `Comment` field is excluded from the quality filter. The observing team should confirm the exposure time zone, quality criteria, and log completeness for operational use.

The observer comment for exposure `SCI260720_22_15_23` on 2026-07-20 reports heavy cloud and a large FWHM. A power outage on the mountain prevented the fan from starting, and the observer expected the seeing to worsen. The original record is in the local files `WFST_260720.csv` and `WFST_260720.xlsx`. [Nightly log directory](../raw/nightly/)

## Output files

- `raw/nightly/` preserves each original source file and `logs/nightly_sources.json` records the chosen filename for each explicitly selected night.
- `logs/nightly/YYMMDD_observations.csv` contains the coordinate-bearing records from the selected file, including focus and unmapped targets.
- `logs/observations.csv` combines the coordinate-bearing records in the available nightly archive, including focus exposures and targets outside the survey catalog.
- `logs/exposures.csv` contains all matched science exposures across all quality outcomes. Each `source_path` is relative to `wfst/`. The `source_row` refers to the record in the selected source table.
- `logs/nightly/YYMMDD_group_coverage.csv` summarizes the configured WF groups and bands before quality cuts. For regular WF identifiers, `observed_exposures` includes dithers and repeats, `observed_fields` counts distinct group members, and `field_fraction` divides that count by group size. `notebook_exposures` also counts names with an embedded `WF<number>sci` identifier, including qualifying focus and M31 labels. `capped_exposure_fraction` divides this notebook count by group size and caps the result at one.
- `logs/groups/<group_version>/sci_summary_<band>.csv` records WF coverage across all archived nights for each configured band. Each row is a group and each `YYMMDD` column is an observing night, newest first. The value matches the single-night table’s `capped_exposure_fraction`. Each coordinate-bearing record whose object name contains a WF field identifier in the group counts once before quality cuts, including repeats. Divide this count by the group size and cap the fraction at one. A blank means zero matching records for that group and band in the archived night. Only nights with an archived source have a column.
- The current group version is `dw4-wf48-v1`. Each nightly import rebuilds its matrices from the local source archive. When a project adopts a new group map and version, the next import recomputes the archived nights using that map and writes the matrices under the new version name.
- `logs/legacy/sci_list/` holds byte-for-byte copies of the notebook’s original `sci_summary_u.csv`, `sci_summary_g.csv` and `sci_summary_r.csv`, including their original date columns and blanks. This frozen snapshot preserves the historical group labels and is independent of the current import.
- `logs/nightly/YYMMDD_observed.png` plots recorded positions in g/u/r/i/z after the four quality cuts. Targets outside the survey catalog can appear on this observed map. The planning command writes its pointing map separately to `obs/YYMMDD/YYMMDD_daily_update.png` for the local observing night.
- `logs/nightly_import.csv` gives counts of included, skipped, and pending records for each night.
- `logs/import_summary.json` records the thresholds, target matching method, derived sources replaced during import, and totals.

The matched-exposure totals cover observations that can be verified against this catalog version. Use the original nightly logs to investigate other programs, previous DH layouts, or additional historical filters.

## Configurable two-position WF offsets

The profile `wf_dither` object sets `ra_fraction` (default 0.34), `dec_fraction` (default 0), and `dec_height_deg` (default 2.6). The reader shares the coordinate formula with Strategy. Nominal `-1` names keep the original position; shifted `-2` names accept the legacy position, the active configuration and configurations retained in `wf_dither_history`. Preserve each previously used nondefault object in that list when changing the active values. No update to an old cumulative ledger is required when keeping the default configuration. Use the matching Strategy release with `dither_policy` installed, or the Strategy CLI which supplies its package path.
