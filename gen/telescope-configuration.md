# Build a telescope configuration from WFST inputs

This tutorial creates a separate survey project using the current WFST coordinate catalogs. It explains which tables to provide, how the generator resolves paths, and where telescope-specific scheduling requires additional work. All commands run from the Data repository root with Strategy installed in the active Python environment. Neither checkout needs a fixed name or location.

## 1. Choose the required level of compatibility

| Desired result | Supported route |
|---|---|
| A portable profile, grids, targets, exposure history and editor | `gen/create_project.py` |
| Validation, frequency reports, sky maps and a generic nightly draft | Strategy `validate`, `report`, `map`, `plan` |
| WFST's period sequencing, dithers, independent temp insertion, per-pointing/filter revisit selection and monthly soft balance | Existing WFST native profile and `plan-night`, with matching geometry, recipe and history |

The generator does not accept `native`, `period_planning`, `wf_balance`, or a program-level `placement` key. A generated generic project does not inherit the native planner by using program names such as WF or DH. Its validation confirms input consistency; it does not prove operational readiness or feasibility of all science requirements.

## 2. Prepare the configuration worksheet

Write the survey requirements in JSON. Supply coordinate and membership tables as CSV. The requirements file is the generator input; the generated `project.json` is the runtime configuration. They are different schemas.

| Requirement | JSON key or table | WFST-based example | What another telescope must decide |
|---|---|---|---|
| Identity | `project`, `revision`, `facility`, `instrument_id` | A separate tutorial project at Lenghu | Stable identifiers and a configuration revision |
| Clock | `timezone`, `night_boundary_hour` | `Asia/Shanghai`, local noon | IANA time zone and observing-night boundary |
| Observatory | `site` | Latitude 38.60638°, longitude 93.8972°, elevation 4163 m | Actual fixed telescope location, east-positive longitude |
| Night boundaries | `night_sun_altitude_deg` | −19° | Solar altitude used to calculate dusk and dawn |
| Exposure limits | `instrument` | Readout 8 s, filter change 40 s, slew 15 s, minimum altitude 28°, maximum solar altitude −16°, Moon separation 25° | Measured overheads and approved observing limits |
| Science programs | `programs` | WF, DH, EX.NEP, EX.M31, temp | Available filters, exposure recipes, visit definition, priority and cadence |
| Pointings | `grids.<name>.catalog` | WF and corrected DH catalogs | Unique field IDs and ICRS coordinates in degrees |
| Survey groups | `grids.<name>.groups` and `group_version` | 48 WF groups and four DH groups | Membership table or generated group count |
| Target selection | `all_grid_targets`, `targets` | All WF/DH fields plus a small special-target table | Full grids, selected fields or independent coordinates |
| History | `exposures`, optionally `exposure_mapping` | Omitted in this tutorial | Actual exposure records with quality decisions |
| Log ingestion | `nightly_log_adapter`, filename pattern and date format | Requires a telescope-specific reader | Source columns, timestamp convention, quality criteria and target matching |

The example copies the generic WFST instrument settings. Native WFST period planning separately uses a 300-second filter-change allowance and additional period limits. Do not use the tutorial's generic schedule as a replacement for a native WFST observing list.

If you supply `site`, include all three keys. If you supply `instrument`, include all six keys shown in the example. An absent site falls back to Lenghu; always provide the real site when configuring another telescope.

## 3. Inspect the runnable example

Open [requirements.json](wfst-example/requirements.json) and [targets.csv](wfst-example/targets.csv).

The example imports the existing 1,323 WF fields in 48 groups and 108 corrected DH fields in four groups. It selects every WF and DH field through `all_grid_targets`. The supplementary table contains one NEP member, one M31 member, the five temp members 2250/2251/2252/2384/2383, and LRD. These are real coordinates or field references from the Data catalogs; the special-program selection is deliberately incomplete. It is a configuration example, not a full WFST operational clone.

WF retains the current operational 4–7-night configuration. The earlier 3–5-night theoretical requirement is not silently applied. The tutorial temp recipe uses u/g and 30-second exposures. No observing history or nightly-log adapter is included, so the generated ledger is empty and no historical visit is credited. No private nightly file is required to run the example.

A grid CSV has this schema:

```csv
field_id,ra_deg,dec_deg
field-A,20.0,13.0
field-B,22.0,13.0
```

These two rows illustrate the format only. Use measured or designed pointing coordinates for your telescope. RA must be in [0,360), Dec in [−90,90]. Convert radians or sexagesimal strings before using these columns. Treat field IDs as strings.

A membership CSV assigns each field exactly once:

```csv
field_id,group
field-A,0
field-B,0
```

A target references either a grid field or independent coordinates. For example, the tutorial binds five temp members using `grid=wide`, their respective `field_id`, and the same `legacy_group=8`. LRD has independent RA/Dec and a blank group. CSV row order supplies the member order.

**Grid groups and temp groups serve different purposes.** Grid membership partitions the survey footprint. `legacy_group` expresses a temp bundle. The editor preserves and displays that bundle; generic `plan` does not thereby acquire the native WFST all-or-none, consecutive-in-each-filter scheduling guarantee. Verify that behavior in the scheduling backend before using a bundle operationally.

`visit_rule="any"` means any qualifying configured band can complete a generic program visit. `visit_rule="sequence"` requires the configured exposures in all required bands on the same observing night. Merely setting `[3,5]` with `any` does not impose a separate 3–5-night deadline on every filter. WFST's native per-field/filter handling is an additional scheduling capability.

## 4. Generate and validate a separate project

Install Strategy with its full dependencies from your chosen Strategy checkout:

```sh
python -m pip install '.[full]'
```

Then, from Data:

```sh
python gen/create_project.py --spec gen/wfst-example/requirements.json --dry-run
python gen/create_project.py --spec gen/wfst-example/requirements.json --output /tmp/wfst-config-tutorial
python -m wfst_strategy --profile /tmp/wfst-config-tutorial/project.json validate
python tools/temp_editor --profile /tmp/wfst-config-tutorial/project.json --no-open
```

Use a new or empty output directory. Expected result: 1,439 targets, two grids and zero exposure rows. The generator also creates `survey-editor.html`; open it locally to inspect programs, fields and temp groups. Browser edits remain nightly drafts. Exporting a draft does not update the catalogs or execute a schedule.

The output contains:

```text
project.json                 Runtime profile
targets.csv                  Selected targets
catalogs/                    Versioned coordinate catalogs
groups/                      Versioned memberships
logs/exposures.csv           Initially empty exposure ledger
obs/                         Destination for generated observing lists
raw/requirements.json        Original input specification
raw/inputs/                  Archived input files
raw/replay.json               Portable rebuild specification
survey-editor.html           Generated offline editor
SHA256SUMS                   Snapshot checksums
```

For ongoing ingestion, `raw/nightly/` is created when an adapter is configured. Trial outputs belong under the generated project's `trials/<run>/`; they are separate from official `obs/YYMMDD/` products.

Input paths in a requirements JSON resolve relative to that JSON. Paths in a generated profile resolve relative to the profile. CLI `--output` paths resolve relative to the shell's working directory. The example's `../../wfst/...` paths only locate source catalogs during generation; the generator archives those inputs and writes local runtime paths. Moving the completed project does not require moving the original WFST directory with it.

Rebuild from the archived inputs into another new directory:

```sh
python gen/create_project.py --spec /tmp/wfst-config-tutorial/raw/replay.json --output /tmp/wfst-config-rebuilt
```

## 5. Adapt the example to another telescope

Copy the example directory before editing it. If you move the requirements JSON, update its input paths. Replace site, time zone, instrument overheads, filters and science recipes. Replace both coordinate catalogs and their group tables with your own, or use the generator's `region` option described in the [generator reference](README.md#define-your-own-survey). Remove any WFST-specific target rows and `daily_plot_reference: "builtin:wfst"` when they no longer describe your telescope. Omitting that plotting reference uses the generic pointing plot.

For 96 automatically generated WF groups, replace the `wide` grid's `groups` path with:

```json
"group_count": 96,
"group_version": "wf-96-tutorial-v1"
```

Keep `version` unchanged only if the pointing coordinates and identities are unchanged. Supply either `groups` or `group_count`. Automatic grouping balances field counts; it does not optimize visibility, slew time or cadence. Alternatively, provide your own `field_id,group` table. Changing the native WFST group count also requires corresponding native membership, centers, start fields, group histories and versioned state; editing this generic JSON alone is insufficient.

Set cadence and freshness according to the science requirements. `freshness_nights` is a coverage reporting window. Neither cadence nor freshness creates observing time when visibility or resource constraints prevent a visit.

## 6. Add real logs

For a normalized initial ledger, provide a CSV with:

```text
exposure_id,observed_at,program,target_id,band,seconds,quality
```

Use unique exposure IDs, explicit timestamp offsets, matching program/target IDs and `accepted`, `rejected` or `pending` quality. Set `exposures` to its path. Use `exposure_mapping` for different source columns or quality labels. Only put confirmed complete observing nights in `complete_nights`; an empty list leaves completeness unconfirmed.

For nightly Excel, CSV or text files, provide a reader through `nightly_log_adapter`, a filename regex with a named `night` group, and `nightly_log_date_format`. The generator copies the adapter entry script, not all its dependencies. Adapt the reader's content parsing and matching rules to your instrument. The [WFST import guide](../wfst/tools/log-import.md) documents the existing implementation; copying its filename regex alone does not make another camera's files compatible.

After configuring and checking the adapter, import a delivered nightly original with:

```sh
python -m wfst_strategy --profile /path/to/telescope/project.json logs update /path/to/delivered-log.xlsx
```

Placing a file under `raw/nightly/` alone does not update the ledger. Inspect the import audit and accepted/rejected/unmatched counts before scheduling the next night.

## 7. Run a draft and review operational readiness

For a generic draft, choose an observing-night date explicitly:

```sh
profile=/tmp/wfst-config-tutorial/project.json
night=2026-12-08  # Example only: replace with the intended local observing night.
python -m wfst_strategy --profile "$profile" plan --night "$night" --output /tmp/wfst-config-draft.json
```

The date is an example, not a project default. `plan` without `--night` selects the current night at the site. Explicit start/end arguments override the corresponding solar boundary. This generic command also writes its CSV and PNG under the selected project's `obs/YYMMDD/`, so use the separate tutorial project for experimentation.

Before operating another telescope, review coordinate units, field identities, complete exposure recipes, overheads, visibility, Moon restrictions, history quality and time-zone boundaries. Check that the chosen backend implements any required per-filter cadence, temp binding, dithers and period sequencing. A successful `validate` or generated draft alone does not establish these properties.

For the complete WFST operational configuration, read [project.json](../wfst/project.json), [native_recipe.json](../wfst/native_recipe.json), and the [native input inventory](../README.md#build-a-wfst-period-plan). Existing WFST uses separate recurring and optional-temp catalogs. Its generator tutorial does not reproduce NEP/M31 grouped patterns, odd-day offsets, native geometry, rotation history, or the 30-night candidate comparison.
