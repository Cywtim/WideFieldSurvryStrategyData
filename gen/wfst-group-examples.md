# WFST examples with 24 and 96 wide groups

The [24-group profile](../wfst24/project.json) and [96-group profile](../wfst96/project.json) use the same telescope, programs, pointing centers, filters, revisit settings, dither policy and exposure recipes as the [48-group reference](../wfst/project.json). The project identifier remains WFST so the same historical exposures can be used with all three profiles. The profile revision and group versions distinguish their schedules.

| Profile | WF IDs | WF fields per group | DH IDs in original order | Excluded DH IDs in the default recipe |
|---|---|---|---|---|
| wfst24 | 0–23 | 41–73 | 24–27 | 24, 25 |
| wfst | 0–47 | 19–42 | 48–51 | 48, 49 |
| wfst96 | 0–95 | 9–21 | 96–99 | 96, 97 |

All three layouts contain the same 1,323 WF fields. The 24-group version pairs intact reference groups by minimizing the total great-circle distance between the paired group centroids. The 96-group version splits each reference group into two nearly equal subsets along its widest chord, using the Traveller bisection rule. Reference WF group G has children 2G and 2G+1. For the new native routes, the center is the traversable member nearest the group centroid, and the start is the westernmost traversable member along the local east axis.

For DH, each of the 108 fields keeps its original siblings, center, start and target name. Reference group 48 becomes the first DH group, 49 the second, and so on. The DH name map, excluded groups and migrated history use these same new IDs. NEP, M31 and temporary-target catalogs are copied exactly. A temp binding label such as 8 identifies an exposure sequence independently of the WF and DH routing group IDs.

## Run the examples

Run commands from the Data root with the current Strategy package and its full dependencies installed. For a source checkout, add the absolute path of that checkout to PYTHONPATH. The traveller command requires the traveller branch. Keep the reference wfst directory beside the examples. Common read-only geometry and the shared log adapter use relative paths to it. Each example owns its editable catalogs, recipe, observing archive, logs, rotation snapshots and trial outputs.

After a fresh clone, restore the operational wfst nightly archive, import audit, source selections and migrated DH history in the reference project. Initialize each example once:

```sh
python gen/wfst_group_examples.py restore --groups 24
python gen/wfst_group_examples.py restore --groups 96
python -m wfst_strategy --profile wfst24/project.json validate
python -m wfst_strategy --profile wfst96/project.json validate
```

Restore copies the source archive and selections into the example and runs the normal WFST importer. Each band's WF coverage matrix is calculated from individual nightly records with the new membership. Qualifying pointing/filter history comes from the ordinary exposure ledger. The four DH seed rows retain their values under the new IDs. WF high-altitude rotation starts fresh for each new layout. No reference approved lists or 48-group rotation snapshots are imported. The examples then accept nightly updates independently with the usual logs update command.

For a one-night Traveller comparison, use the same reference allocation, date and cadence for both profiles. The catalog layout selects the membership published by each example. Selecting bisect would subdivide it a second time. Use a new output directory for each run.

```sh
for project in wfst24 wfst96; do
  python -m wfst_strategy --profile "$project/project.json" traveller \
    --night 2026-12-09 --nights 1 --cadence 3 5 --layout catalog \
    --template wfst/obs/261209 --output-dir "$project/trials/my-layout-comparison"
done
```

The telescope profiles retain the reference WFST cadence of 4–7 nights. The 3–5 night window above is a trial override. To run the complete period planner with all programs, use `plan-night` and the example's profile as usual. To regenerate the static layouts from a copy of the reference data, run `python gen/wfst_group_examples.py create --groups 24` or `--groups 96`; creation requires the corresponding output directory to be absent.
