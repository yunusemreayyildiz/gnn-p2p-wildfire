# Fire model roadmap: first real `fire_trace`

- Owner: fire model and environment data
- Horizon: about 4 weeks
- Status: v0 done, fire side paused after the Milas hold-out (2026-12-15); checklist updated 2026-12-24
- Data sources: see [`data-sources.md`](data-sources.md)

## Goal

Run an **uncalibrated** Rothermel + elliptical cellular automaton end to end on the Marmaris 2021 area,
produce a real `fire_trace` and `nodes`, and get a dataset that passes `scripts/validate_dataset.py`
with zero errors. The rest of the team can then work on real fire-driven failures instead of mock data.

**Validator constraint.** `validate_dataset.py` requires `scenario_manifest`, `nodes/`, `fire_trace` **and** one
`network_telemetry` file per scenario, and checks that `random` failure counts match the `fire` runs
(`check_failure_count_fairness`). The fire model alone cannot satisfy this; see phase 4.

## Phase 0: decisions and skeleton (1–2 days)

- Grid: 30 m (DEM native); resolution is a config parameter (60 m fallback).
- CRS `EPSG:32635`; time in seconds from ignition (`t = 0`), as in `schemas/schemas.yaml`.
- Defaults for open decisions, all configurable, never hard-coded:
  - `t_fail_s = t_arrival_s`
  - random-failure matching: same failure count, times sampled from the fire run
- Layout:

  ```
  fire_model/
    rothermel.py      # single-cell rate of spread (ROS), pure numpy
    fuel_models.yaml  # Scott & Burgan parameters in SI (done: 8 models selected for Muğla)
    spread.py         # elliptical spread + arrival-time grid
    inputs.py         # DEM, fuel, wind rasters onto one common grid
    export.py         # arrival-time raster -> fire_trace / nodes
  config.yaml         # repo root: grid, reference polygon, ignition time and point (done)
  scripts/run_fire_model.py
  tests/test_fire_model_*.py
  ```

- Branch `feat/fire-model-core`; one small PR per phase. `main` stays green.
  The data pipeline, validation references and fuel table were done on `feat/fire-trace-mock`.
  Both branches and `feat/validator-fire-only` are merged into `main` (PR #1, 2026-12-07) and deleted.

## Phase 1: core model on a synthetic world (week 1)

**Rothermel (single cell)**

- Add the Scott & Burgan parameter table (RMRS-GTR-153). Done: `fire_model/fuel_models.yaml` holds 8 models
  (GR2, GS2, SH5, SH7, TU5, TL3, TL5, TL8), checked against GTR-153 and pyrothermel in `tests/test_fuel_models.py`.
- `ros(fuel, moisture, wind_midflame, slope)` returns head-fire ROS, direction of maximum spread and Byram intensity.
- Test against BehavePlus values or a reference implementation (e.g. pyretechnics, **[check]**) for a few input
  combinations, tolerance 5 %. Use the reference only in tests, not as a model dependency.

**Elliptical spread and arrival time**

- Length-to-breadth ratio from midflame wind (Anderson 1983); ROS at any angle from the ellipse geometry.
- Proposed implementation: travel time between cells on a **16-neighbour stencil**, arrival-time raster by
  Dijkstra (minimum travel time, as in FlamMap MTT). Fast, gives `t_arrival_s` directly, still a grid
  (cellular) model. An 8-neighbour stencil produces octagonal fire shapes.
- **As built (`fire_model/spread.py`):** configurable stencil radius, default 4 (48 neighbours); a move's
  travel time integrates over every cell it crosses. 16 neighbours turned out too coarse for elongated
  ellipses: when the head direction falls between stencil directions, the head spreads too slowly, by up to
  15 % at LB 2 and 41 % at LB 4. With 48 neighbours the worst case is 4 % at LB 2, 9 % at LB 3 and 15 % at
  LB 4 (table in the `spread.py` docstring). Full 755 x 723 grid: about 5 s. If high LB matters, the
  alternative is an anisotropic eikonal solver (ordered upwind / level set) instead of grid Dijkstra.

**Tests (the most valuable part of this phase)**

| Case | Expected |
|---|---|
| Flat, no wind | Circle |
| Flat, constant wind | Ellipse with the expected length-to-breadth ratio (within 10 %) |
| Slope | Faster upslope than downslope |
| Non-burnable cell | Fire does not cross it |
| Any case | Arrival time increases monotonically from ignition |

**Done when:** `pytest` is green and a synthetic run produces an arrival-time raster and a quick-look plot.

## Phase 2: Marmaris inputs (week 2)

- **Terrain:** Copernicus DEM reprojected to `EPSG:32635` at 30 m; slope and aspect.
- **Fuel:** CORINE 2018 → Scott & Burgan via a lookup table kept in the repo (`fire_model/fuel_lookup.csv`).
  Forest → TL/TU, maquis → SH, agriculture → GR; urban and water non-burnable.
- **Wind:** constant speed and direction from ERA5-Land at ignition time (hourly wind comes in phase 5).
- **Moisture:** fixed values from a Scott & Burgan dry scenario (e.g. D1L1).
- **Ignition point:** first VIIRS detection or a hand-picked point; stored in `config.yaml`.

**Done when:** a Marmaris arrival-time GeoTIFF exists and looks plausible against the dNBR layer in QGIS.

**As built (`fire_model/inputs.py`, `scripts/run_fire_model.py`, settings in `config.yaml` `fire_model`):**
fuel comes from ESA WorldCover (`fire_model/fuel_lookup_worldcover.csv`: tree cover TU5 in v0, SH5 since
phase 6; shrubland SH5, grassland/cropland GR2), not CORINE, which needs a CLMS login. WorldCover cannot separate pine from maquis.
Wind: ERA5-Land at the ignition point at t0, 4.8 m/s from 309°, WAF 0.4. Moisture D1L1. Runtime about 5 s.

First look (2026-12-06), before any calibration: the fire runs south-east as observed, but far too slowly:
600 ha after 12 h against about 6,600 ha seen by VIIRS after 13 h, and the modelled area reaches the
reference area (10,857 ha) only after 63 h. Shape IoU at that moment: 0.54; the western lobes of the
reference are not reached. Likely causes, for phase 5: constant 10 UTC wind (it strengthened during the day;
gusts 8 m/s), WAF 0.4, TU5 for all tree cover, no crown fire and no spotting.

## Phase 3: `fire_trace` and `nodes` export (week 3, first half)

- **`nodes`:** simple seeded deployment generator (grid or random), at least one sink; `elevation_m` and
  `fuel_model` sampled from the rasters. Agree the format and who owns deployment generation with the network owner.
- **`fire_trace`, `failure_model = fire`:**
  - `t_arrival_s` = arrival time at the node's cell; `null` if never reached
  - `flame_length_m` from Byram: L = 0.0775 · I^0.46 (I in kW/m, L in m)
  - `t_fail_s = t_arrival_s` (configurable); `fail_mode` = `fire` or `none`
- **`fire_trace`, `failure_model = random`:** same failure count, times sampled from the fire run;
  `t_arrival_s` and `flame_length_m` null. Keep the matching function swappable (open decision).
- **Done when:** rows validate against the Pydantic models in `generated/models.py`.

**As built (2026-12-06).** `fire_model/export.py`, called by `scripts/run_fire_model.py`; settings in
`config.yaml`, `fire_model.export`. Output: `nodes/D1.csv` and `fire_trace.parquet` in
`data/processed/data_fire_v0_<run>/` (first written to `data/processed/fire_model/dataset/`; see below).

- Deployment: `grid` (spacing) or `random` (count, seed) inside a box (default: reference burned-area bounds
  + 1 km). Nodes on non-burnable cells (water, built-up, bare) are skipped. One sink, by default the node
  furthest from the ignition point. Radio fields are the mock placeholders (14 dBm, 2000 J, SF 9).
- Flame length at arrival: I = H · R(θ), with θ the direction the fire came from (Dijkstra predecessor
  cell), so flanking and backing fires get shorter flames than the head. At the head this equals the Rothermel
  intensity, and 0.0775 · I^0.46 matches `rothermel.py` within 0.1 % (`tests/test_export.py`).
- Fire duration: `duration: reference_area` cuts the run when the modelled area equals the reference area
  (63.1 h in v0). Without a cut, constant weather burns every connected burnable cell.
- `fail_margin_s` (default 0) gives `t_fail_s = max(0, t_arrival_s − margin)`.
- Random matching: same count and same multiset of failure times, sensors uniform at random; a sink keeps its fire-run fate (it survives in both runs or fails at the same time in both).
  `random_rows(match=...)` takes another matching function.
- v0 result: 239 nodes on a 1 km grid, 108 fail. Flame length median 2.2 m, max 3.7 m.
  0 errors from the validator's schema, key and fire_trace checks; the Pydantic models accept every row.
- Still open with the network owner: deployment format and ownership, density, sink placement, radio fields.

## Phase 4: pass the validator (week 3, second half)

Pick one option with the team:

- **A (preferred):** a separate PR adding a `--fire-only` mode to `validate_dataset.py` that runs the manifest,
  nodes and fire_trace checks and skips telemetry. Reviewed by the whole team, since the validator is shared.
- **B:** ship the real `fire_trace` and `nodes` with telemetry stubs adapted from `make_mock_dataset.py`,
  to be replaced by the network model output.

Also:

- `python scripts/run_fire_model.py fire_model/config.yaml <out_dir>` writes manifest, nodes and fire_trace in one command.
- CI job: generate a tiny synthetic scenario, then validate it.

**Done when:** the validator reports 0 errors and `data_fire_v0_<weather>/` is handed to the network owner.

**As built (2026-12-06).** Option A: `validate_dataset.py --fire-only` (branch `feat/validator-fire-only`, merged into `main` with PR #1 on 2026-12-07).

- `python scripts/run_fire_model.py [out_dir]` runs the model, writes the dataset (default
  `data/processed/data_fire_v0_<weather>/`, git-ignored) and validates it with `--fire-only`. It exits with 1 on errors.
  The weather mode (`constant` / `hourly`) is appended to the config's `out` and `fire_id`, so the two modes never
  overwrite each other. They are still the same real fire (terrain, ignition, deployment): `fire_run.json` gives
  `event_id` (`MAR2021`), and every fire_id of one event must go in the same split, or train and test share a fire.
- `fire_run.json` next to the tables gives the network owner what the manifest needs from the fire side:
  - `code_commit_fire_model`, with `-dirty` if the run used uncommitted code (hand over clean runs only);
  - `fire_seed: null` (the model is deterministic);
  - the fire, event and deployment ids, and the split rule (one split per `event_id`);
  - t0, CRS, grid, duration rule and every model setting.
- CI: `scripts/make_synthetic_fire_dataset.py` (3 × 3 km analytic world, 2 fires × 2 deployments, about 1 s)
  followed by `validate_dataset.py --fire-only --strict`. The same chain is covered by `tests/test_fire_dataset.py`.
- Hand-over: zip `data/processed/data_fire_v0_<run>/` (`<run>` = weather, plus `_refmask` and `_warp`), made from a clean commit (`fire_run.json` without `-dirty`).
  The network owner adds `scenario_manifest.parquet` (fire_id `MAR2021_v0_<run>`, e.g. `MAR2021_v0_hourly_refmask_warp`, deployment `D1`, failure models
  `fire` and `random`, protocol, seed, split; the same split for every fire_id of event `MAR2021`) and `network_telemetry/`. Then the full validator runs without
  `--fire-only`.

## Phase 5: first measurement, no calibration (week 4)

- Final burned area: IoU against dNBR.
- VIIRS overpasses: burned/unburned agreement and interval-censored arrival-time error (`data-sources.md`, 2.1).
- Modelled ROS against the Milas 2021 range (0.1–23.5 m/min).
- Add hourly wind and report its effect separately.

**Done when:** a one-page "v0 validation" note exists. A poor score is acceptable; it is the calibration baseline.

**As built (2026-12-06).** Note: [`fire-model-v0-validation.md`](fire-model-v0-validation.md).

- `scripts/evaluate_fire_model.py` computes the metrics; `tests/test_evaluate_fire_model.py` tests it.
- Hourly wind: `run_fire_model.py --weather hourly` (config `fire_model.weather`, `t_end_h`).
  It uses `spread.arrival_time_unsteady`: one Dijkstra per hour on a window around the front. A move under way
  at an hour boundary keeps its progress. With constant fields the result equals `arrival_time`
  (`tests/test_spread.py`). A 168 h run takes about 8 min.
- Result in one line: about 3–4 times too slow in the first 15 h, and no end to the spread.
  Hourly wind halves the arrival bias (+21 h → +12 h).

## Phase 6: calibration (started 2026-12-06)

- First pass done: `scripts/calibrate_fire_model.py`. Results are in the calibration section of
  [`fire-model-v0-validation.md`](fire-model-v0-validation.md).
  - Tree cover as SH5 with hourly wind matches the first-night timing: window MAE 2.6 h, against 18–22 h for v0.
    Reproduced exactly from the clean commit `7da7a2f` on 2026-12-07 (all 27 runs, every metric; see the
    provenance note in the validation note). Runs record their commit in `sweep_meta.json`.
  - Nothing slows the fire after day 1: by 24 h it covers 2.2 times the reference area.
- Decided 2026-12-07: tree cover is SH5 in `fuel_lookup_worldcover.csv` for now (provisional; revisit after a
  pine/maquis split, see [`vegetation-split-plan.md`](vegetation-split-plan.md), and after the Milas hold-out).
- Decided 2026-12-14: end rule and weather mode for the hand-over.
  - Weather: hourly; wind adjustment factor 0.5 (0.5–0.6 best in the sweep with hourly wind).
  - End rule: reconstruction mode (`end_rule: reference_mask`): only cells within `mask_buffer_m` = 60 m of the
    reference burned area can burn. The dataset runs to `t_end_h` (`duration: run_end`).
    Final-area IoU is no longer a validation; the VIIRS arrival-time error still is.
  - Rejected: a time cut keeps only the first ~14 h and the area outside the reference; a physical slow-down
    (hourly fuel moisture, suppression) is the v1 path, together with the Milas hold-out.
  - Result (2026-12-14): see the reconstruction section of the validation note. The fire fills the mask by about
    24 h, while the real fire grew until about day 3, so day 2+ cells burn early.
  - Time warp (2026-12-14, `time_warp: viirs_area`): arrival times are stretched so the area growth follows the
    VIIRS cumulative area. Signed arrival bias −13.2 h → −0.5 h; node failures now spread over 0–152 h. A per-cell
    clamp to the VIIRS intervals is the next step if the remaining order errors matter.
- Paused 2026-12-15: the Milas hold-out failed (row 14), so no further calibration on Marmaris alone. A second
  pass needs the pine/maquis split, recalibration on two fires and a third hold-out fire, and is only worth it
  if the model is to be presented as predictive. Until then it is a reconstruction model.
- Hold-out: Milas 2021, before any claim of predictive skill.
  Model and metrics frozen in advance (2026-12-14): [`milas-holdout-plan.md`](milas-holdout-plan.md), tag
  `v0.1-calibrated`.
- Hand-over: `data/processed/data_fire_v0/` was written at commit `4ad983a` with the v0 settings (tree cover TU5,
  constant wind, reference-area cut at 63.1 h), which run about 3–4 times too slow on day 1. Regenerate it from a
  clean commit with the decided settings and hand that version over instead. Runs now write
  `data_fire_v0_<weather>/` with fire_id `MAR2021_v0_<weather>`; the old `data_fire_v0/` is stale.

## Out of scope for v0

Crown fire, suppression, hourly moisture, OGM fuel data, NDMI live fuel moisture. Calibration was out of scope
for v0 itself; it is now phase 6.

## Risks

- **Rothermel units.** The original equations use ft, lb and Btu. Compute in one unit system internally and
  convert only at input and output. This is the most common bug source.
- **Midflame wind.** 10 m wind needs a wind adjustment factor (e.g. 0.4); keep it in `config.yaml`.
- **Ignition point and `t = 0`.** Record both with their uncertainty in `data/raw/.../SOURCE.md`; every
  validation time depends on them.

## Checklist

| # | Task | Phase | Status |
|---|---|---|---|
| 1 | Skeleton, config, branch | 0 | done: `config.yaml`, `fire_model/` (rothermel, spread, inputs, export); merged into `main` (PR #1) |
| 2 | Scott & Burgan table + Rothermel ROS + reference tests | 1 | done: `fuel_models.yaml` (8 models, SI) + `rothermel.py` (vectorised, SI); ROS and flame length within 0.01 % of pyrothermel, direction within 0.01°, fireline and reaction intensity within 0.1 % (asserted in `tests/test_rothermel.py`) |
| 3 | Elliptical spread + 16-neighbour Dijkstra + shape tests | 1 | done: `spread.py` (48-neighbour default, see phase 1 note) + `tests/test_spread.py` (circle, ellipse, slope, barriers, causality, bias bounds, Behave direction-of-interest); quick-look plot: `scripts/run_synthetic_spread.py` |
| 4 | DEM, CORINE lookup, ERA5-Land wind, fixed moisture on one grid | 2 | done with WorldCover instead of CORINE (CLMS login): `fire_model/inputs.py` (grid, slope/aspect, fuel lookup, wind at t0) + `tests/test_inputs.py` |
| 5 | Marmaris arrival-time GeoTIFF | 2 | done: `scripts/run_fire_model.py` -> `data/processed/fire_model/arrival_<weather>_30m.tif` + `quicklook_<weather>.png` (an older `arrival_30m.tif` is stale); v0 far too slow (see phase 2 note) |
| 6 | Deployment generator + `nodes` export | 3 | done: `fire_model/export.py` (grid / random, seeded, one sink); format and ownership still to agree with the network owner |
| 7 | `fire_trace` export (fire + matched random) | 3 | done: `fire_model/export.py` + `tests/test_export.py`; Marmaris v0 written by `run_fire_model.py` |
| 8 | Validator option A or B agreed and implemented | 4 | done: option A, `--fire-only`, merged into `main` (PR #1) |
| 9 | `run_fire_model.py` + CI job | 4 | done: one command writes and validates the dataset; CI validates a synthetic dataset |
| 10 | Hand over `data_fire_v0_<run>/` | 4 | done: `data_fire_v0_hourly_refmask_warp/` (hourly wind, reference mask, time warp) from clean commit `5beae8a`, with `TESLIM.md`; sent to the network owner (confirmed 2026-12-15). Regenerated from `4c188d9` after PR #21 (the random run no longer fails the sink; `nodes` and fire rows unchanged) and re-sent 2026-12-21 |
| 11 | v0 validation note (IoU, arrival error, ROS check) | 5 | done: `docs/fire-model-v0-validation.md` + `scripts/evaluate_fire_model.py`; hourly wind added |
| 12 | Calibration sweep (wind adjustment factor × fuels) | 6 | done, stopped after the first pass (2026-12-15): `scripts/calibrate_fire_model.py` + `tests/test_calibrate_fire_model.py`; best: hourly wind, tree cover SH5, window MAE 2.6 h (reproduced at `7da7a2f`) |
| 13 | Decide tree-cover fuel and end rule | 6 | done: fuel SH5, provisional (2026-12-07); end rule reference mask + 60 m, weather hourly (2026-12-14) |
| 14 | Hold-out run on Milas 2021 | 6 | done: the calibration does not transfer: window MAE without k = 0 16.8 h against 4.3 h for the v0 baseline ([`fire-model-milas-holdout.md`](fire-model-milas-holdout.md), runs from `130fa99`) |
