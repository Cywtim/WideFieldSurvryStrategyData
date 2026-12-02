# Rebuild the exposure table from nightly logs

Restore the original nightly files to `wfst/raw/nightly/` after cloning. From the `wfst/` directory, run the command below with Python 3.9 or later and NumPy installed. Choose a new output directory, then verify the results before selecting the log path for scheduling.

```sh
python tools/rebuild_logs.py --output-dir logs-rebuilt
```

## Input files

The `raw/nightly/` directory contains the original `WFST_YYMMDD.xlsx` workbooks and their companion `.csv` files. The importer normally reads the CSVs, which already exclude rows without RA/Dec. The CSV for 2026-04-15 is byte-for-byte identical to the next day's CSV, so the importer reads SCI exposures with coordinates directly from the April 15 workbook. The archive retains both source formats. Empty tables and logs of uncertain completeness cannot establish that a night had zero visits. The import excludes historical cumulative snapshots named `obs_seq_all_*.csv`.

## Matching exposures to targets

The importer selects candidate targets by the name in the log, then calculates the great-circle separation between the logged coordinates and each candidate center. It retains a record when exactly one member matches within 0.04°. This tolerance identifies targets. Measuring the effective sky area requires separate footprint information.

- **WF.** The importer checks the nominal field center for names ending in `-1`, the eastward dither center for `-2`, and either center for a name without a suffix. The original script defines the offset as the archived RA width of each field multiplied by `1.02/3`.
- **DH.** The importer checks each name and corrected position against the current layout. Names unique to an older layout remain in the original logs. Exposures in bands outside the current profile appear only in the import audit.
- **EX.** The importer checks the original target names and member coordinates. Positions distinguish the two M31 members that share a name. For members with odd-day offsets in the notebook, the replay accepts either the base position or the known offset position. This identifies the pointing from the observation itself, independently of the date when the schedule was generated.

## Times and quality

The importer interprets the time in each SCI exposure ID in `Asia/Shanghai`, converts it to UTC, and checks that the observing night agrees with the source file date, using local noon as the boundary. It collapses duplicates with the same physical exposure ID and stops on conflicting records. The replay uses the quality thresholds in the notebook's plotting code. Missing or nonfinite metrics produce a `pending` result. The source table's `Comment` field is excluded from the quality filter. The observing team should confirm the exposure time zone, quality criteria, and log completeness for operational use.

The observer comment for exposure `SCI260720_22_15_23` on 2026-07-20 reports heavy cloud and a large FWHM. A power outage on the mountain prevented the fan from starting, and the observer expected the seeing to worsen. The original record is in the local files `WFST_260720.csv` and `WFST_260720.xlsx`. [Nightly log directory](../raw/nightly/)

## Output files

- `exposures.csv` contains all matched science exposures across all quality outcomes. Each `source_path` is relative to `wfst/`. The `source_row` is the CSV record number, counting the header, or the original worksheet row number.
- `nightly_import.csv` gives counts of included, skipped, and pending records for each night.
- `import_summary.json` records the thresholds, target matching method, derived sources replaced during import, and totals.

The totals cover exposures that can be verified against this catalog version. Use the original nightly logs to investigate other programs, previous DH layouts, or additional historical filters.
