# WideFieldSurvryStrategyData

This WFST snapshot contains the original nightly logs, field catalogs, exposure history, and survey configuration used to replay those observations. It was prepared on 2026-12-02. The survey profile uses relative paths, so you can move the whole data directory to a Linux server or a shared drive. [WFST project profile](wfst/project.json)

To create a profile from your own fields and observing rules, see the [project generator guide](gen/README.md).

## Logs in a Git checkout

Git preserves the `wfst/raw/nightly/` and `wfst/logs/` directories with `.gitkeep` files. To run the WFST example below after cloning, copy `exposures.csv` from your data archive into `wfst/logs/`. For a complete copy of the snapshot, restore the nightly CSV/XLSX files to `wfst/raw/nightly/` and the two import summaries to `wfst/logs/` before checking `SHA256SUMS`. The generator example includes a small synthetic log and can run immediately. [Generator example](gen/README.md)

## Getting started

Run these commands from the root of the adjacent `WideFieldSurvryStrategy` code repository. Scheduling and plotting require its `full` dependencies. If you keep the data elsewhere, set `profile` to the absolute path to the profile.

```sh
profile=../WideFieldSurvryStrategyData/wfst/project.json
python -m wfst_strategy --profile "$profile" validate
python -m wfst_strategy --profile "$profile" report --since 2026-11-25 --as-of 2026-12-01 --output output/wfst-week.json
python -m wfst_strategy.plot_sky_map --input output/wfst-week.json --band r --output output/wfst-r.png
python -m wfst_strategy --profile "$profile" plan --start 2026-12-02T22:00:00+08:00 --end 2026-12-02T22:30:00+08:00 --available-bands u g r --output output/wfst-draft.json
```

The last command drafts a half-hour schedule using the time window and available filters you specify. The project stores new `temp` requests in `wfst/state/requests.sqlite3` inside the data directory.

## Fields, groups, and targets

| Resource | Contents and provenance |
|---|---|
| [WF fields](wfst/catalogs/wf-grid-v1/catalog.csv) and [WF groups](wfst/groups/wf-dw4-48.csv) | The original full grid contains 6,015 field IDs. The WF catalog contains the 1,323 distinct fields in groups 0–47 of `set_2layer_DW_4.npy`. Coordinates are in ICRS degrees, converted from radians in the source. |
| [Corrected DH fields](wfst/catalogs/dh-corrected-v1/catalog.csv) and [DH groups](wfst/groups/dh-dw4-4.csv) | Groups 48–51 contain 27 fields each. The numeric IDs were matched to member names using `dh_names_DW_4.npy`, and the pointings came from `DHugr_pointing_new.txt`. The full catalog includes groups that were omitted on individual nights. |
| [Original grid files](wfst/raw/grid/) | Archived from `WFST/data/` in the original project. These files contain the original fields, DW_4 group membership and centers, the active mask, DH names and corrections, and the field widths used for WF dithers. |
| [Special-program catalog](wfst/catalogs/extra-notebook-v1/catalog.csv) | The full-night scheduling cell in `notebooks/WFST_daily_update_full_night.ipynb` supplied the coordinates, exposure times, placement, grouping, and required-member flags for 5 NEP members and 12 M31 members. On odd-numbered days of the month, the notebook adds 0.031 radians to the RA of 10 M31 members. The table records the base positions and odd-day offsets separately. Two M31 entries share a display name and have distinct target IDs. |
| [Historical temporary-target candidates](wfst/catalogs/extra-notebook-v1/temp_candidates.csv) | The same notebook lists 13 candidates with no explicit validity windows. They are archived here for reference. Set an observing window before registering a live request. |
| [Survey target table](wfst/targets.csv) | Contains 1,448 targets across WF, DH, EX.NEP, and EX.M31. All 17 EX targets are available for historical reporting and have `active=false` for scheduling. The first scheduler handles members individually and cannot fully reproduce the notebook's linked sequences or date-dependent M31 pointings. |
| [Extinction map](wfst/reference/sky/EBV_SFD98_1_512.fits) | A reference for plotting, archived from the original project. The current field-frequency map uses the catalog and exposure records. |

The original notebook also used DW_2 files to summarize past observations. This exposure-by-exposure replay uses positions checked against the DW_4 targets. To determine which scheduling groups were used on a particular night, consult that night's schedule. [Three archived DW_2 source files](wfst/raw/grid/archived-dw2/)

Group membership and field coordinates have independent versions. The source material documents 48 WF groups. To use an official 96-group mapping, add the new table under `groups/` and update `groups` and `group_version` in the profile. If pointings also change, create a new grid version and recheck the assignments of historical exposures.

## Exposure history and survey rules

The archive contains 304 XLSX/CSV pairs spanning 2026-02-01 through 2026-12-01. The source selected for each night contributed a combined 109,549 records with coordinates. Of those, 75,452 unique exposures passed the program, filter, and positional matching checks. The replay classified 62,864 as accepted, 12,585 as rejected, and 3 as pending. The other records comprised 3,089 focus exposures, 29,563 unmatched target names, 1,020 positions outside the matching tolerance, and 425 exposures in filters outside the program recipe. The original files retain these records. Of the selected input tables, 25 had no exposure rows.

The nightly audit records the counts for each night. The summary records totals, source substitutions, and matching tolerances. The import guide explains how to build a new snapshot from the original files. The local files are `wfst/logs/nightly_import.csv` and `wfst/logs/import_summary.json`. [Import guide](wfst/tools/log-import.md)

The original nightly files came from `WFST/data/wfstlog/`. The XLSX and CSV for a given date represent the same source. The replay interprets the local time in each exposure ID in `Asia/Shanghai`, converts it to UTC, and uses local noon as the observing-night boundary. The observing team has yet to confirm log completeness and official quality decisions night by night. The profile therefore leaves `complete_nights` empty, and reported frequencies are lower bounds. [Exposure log directory](wfst/logs/) · [Original nightly log directory](wfst/raw/nightly/)

For this replay, an `accepted` exposure met all four strict thresholds in the notebook's plotting code (`Ellipticity < 0.15`, `FWHM < 2.5`, `Background < 7000`, and `N_Sources > 700`). The plot title gives a source-count threshold of 800. The import statistics account for missing quality measurements, unreliable positional matches, and filters outside the program recipe. Matching exposure centers to current fields or known dithers establishes target identity. An exact sky-area measurement requires the camera footprint. See `wfst/logs/import_summary.json` for the snapshot totals.

The WF replay uses u/g/r, a revisit interval of 3–4 local observing nights, and a four-night freshness window for each band. The DH trial uses the initial example's 1–2-night revisit interval and requires one exposure of at least 90 seconds per band for a complete visit. Shorter accepted exposures count toward the exposure frequency. The site is Lenghu. Filter-change, slew, and readout times, geometric limits, and priorities come from the initial trial profile. Use site-confirmed parameters and the night's allocated time window for operational scheduling.

The `raw/grid/` and `raw/nightly/` directories preserve the originals. The derived CSV for 2026-04-15 duplicates the CSV for 2026-04-16. The original XLSX workbooks contain different records for those two nights, so the replay uses the April 15 workbook for April 15. The exposure history is built from individual nightly records. Group percentages, schedule files, and cumulative snapshots are excluded.

From the root of the data directory, check the snapshot's integrity with `shasum -a 256 -c SHA256SUMS` or, on Linux, `sha256sum -c SHA256SUMS`. The SHA-256 digest of the original notebook is `a6d789623509da0171ac038cbd07c438723a8430fcfef031ee648af43216f5dc`.
