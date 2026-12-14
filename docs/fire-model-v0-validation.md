# Fire model v0 validation: Marmaris 2021, no calibration

- Status: baseline measurement (2026-12-06), roadmap phase 5. A poor score is expected; this is the starting
  point for calibration.
- Reproduce:
  ```bash
  python scripts/run_fire_model.py --weather constant --no-export
  python scripts/run_fire_model.py --weather hourly --no-export      # about 8 min
  python scripts/evaluate_fire_model.py
  ```
  Outputs go to `data/processed/fire_model/validation/` (`metrics.json`, `overpasses.csv`, `growth.png`,
  `arrival_error_*.png`).

## Setup

- Model: Rothermel surface fire with elliptical spread and minimum travel time, on a 30 m grid.
  No crown fire, no spotting, no suppression and no burnout or extinction.
- Fuels: WorldCover mapped to Scott & Burgan models (tree cover → TU5, shrubland → SH5, grassland and cropland → GR2).
- Moisture: Scott & Burgan scenario D1L1 (very dry dead fuel, fully cured live fuel).
- Wind: wind adjustment factor 0.4. t0 = 2021-07-29 10:10 UTC.
- Two runs:
  - **constant:** 10 m wind at t0, 4.8 m/s from 309°;
  - **hourly:** ERA5-Land 10 m wind at the ignition point, one value per hour (`arrival_time_unsteady`).
- References:
  - own Sentinel-2 dNBR burned area: 10,857 ha;
  - VIIRS: 14 overpasses up to 158 h after t0, giving per-cell arrival intervals (`data-sources.md`, 2.1).

## Results

| Metric | constant | hourly |
|---|---|---|
| Area after 12 h (VIIRS: 6,606 ha at 14.6 h) | 602 ha | 731 ha |
| Time until the modelled area equals the reference area | 63.1 h | 53.1 h |
| IoU at that time | 0.540 | 0.577 |
| Area at the last overpass (158 h) | 27,615 ha | 28,212 ha |
| IoU / precision / recall at 158 h | 0.39 / 0.39 / 1.00 | 0.38 / 0.38 / 1.00 |
| Overpass IoU: mean (peak, overpass) | 0.37 (0.54, k = 5) | 0.38 (0.60, k = 4) |
| Arrival error vs VIIRS intervals: MAE / median | 25.9 h / 21.0 h | 18.4 h / 15.3 h |
| Signed mean error (+ = model late) | +21.5 h | +12.2 h |
| Cells inside / late / early | 8 % / 82 % / 9 % | 13 % / 72 % / 14 % |
| Modelled front speed in the reference: median / p90 (m/min) | 1.8 / 4.5 | 2.2 / 5.2 |

ROS check against Milas 2021 (VIIRS, 0.1–23.5 m/min, mean 4.9; Coşkuner & Bilgili 2022):

- Head ROS at t0 on reference cells: median 4.3, mean 5.9, p90 7.9 m/min; 3.6 % of cells above 23.5.
- Front speed over the burned area: about 2 m/min.

Both fall inside the Milas range. But Marmaris itself was faster. In the first 14.6 h, VIIRS saw cells
12.5 km from the ignition (90th percentile; 15.5 km at most, towards 201°). That is an average head rate of
14–18 m/min.

495 cells (45 ha) observed burning are never reached. All of them are on WorldCover classes mapped to
non-burnable: 349 bare or sparse vegetation, 124 built-up, 20 water, 2 wetland.

## Reading

1. **Too slow in the first day.** At 14.6 h the model has 12–15 % of the area VIIRS saw. The head rate is about
   3–4 times too low. That run is the first afternoon and night, with ERA5 wind of 6–7 m/s and then NNE wind
   at night that pushes the fire SSW. Hourly wind halves the signed bias (+21 h → +12 h) and raises the peak
   overpass IoU from 0.54 to 0.60, but does not fix the speed.
2. **No end.** After about 50 h the observed growth nearly stops (8,586 ha at 50 h, 10,821 ha at 158 h). The model keeps
   burning every connected burnable cell: 28,000 ha by 158 h, recall 1.0, precision 0.38. Any comparison
   after about day 3 measures the missing suppression and extinction, not spread.
3. **Shape.** At equal area, IoU is 0.54–0.58. The error map shows the pattern: late cells (red)
   dominate the centre and south; early cells (blue) are at the far western and eastern lobes, which the
   model reaches by slow, steady growth while the real fire got there late.

## Calibration candidates (phase 6, not done here)

Ordered by expected effect on the first-day speed:

- wind adjustment factor (0.4 → 0.5–0.6, open-canopy shrub);
- fuel for tree cover (TU5 → TL8 or SH7 for red pine with maquis);
- crown fire or a spotting term;
- an end rule (time cut at containment, or a weather-based stop).

Keep the ignition time and point uncertainty in mind (`config.yaml`: at most 15 min later; point ± 1 km).
They shift arrival times by less than an hour and do not explain a 3–4× speed gap.

## Calibration sweep, first pass (2026-12-06)

`scripts/calibrate_fire_model.py` runs a grid search; results are in
`data/processed/fire_model/calibration/sweep.csv`.

Provenance of the numbers in this section:

- `sweep.csv` was written on 2026-12-06 at 15:39 (UTC+3) by `python scripts/calibrate_fire_model.py` with the
  default settings below (27 runs). The code was not committed yet: it was committed about 20 minutes later as
  `4c9ebfd`, and the output records no commit.
- Rerun on 2026-12-07 from the clean commit `7da7a2f` with the same default settings, written to
  `calibration/rerun_7da7a2f/` (`sweep.csv` + `sweep_meta.json`, which records the commit without `-dirty`).
  All 27 runs match the old `sweep.csv` exactly in every metric (MAE, bias, fraction inside, IoU, area ratio,
  unreached fraction); only the run times differ. The numbers below are therefore traceable to `7da7a2f`.
- `sweep_meta.json` stores the code commit (`-dirty` for uncommitted code), the command and every setting;
  new sweeps should be quoted with that commit.

- Parameters:
  - wind adjustment factor: 0.4, 0.5, 0.6;
  - tree-cover fuel: TU5, TL8, SH7, SH5;
  - shrubland fuel: SH5, SH7.
- Window: VIIRS overpasses k ≤ 4 (first 49.6 h).
- Objective: arrival-time MAE on the cells first seen in that window. Cells the model has not reached by the end
  of the run count with the run end as their arrival.
- Procedure: 24 runs with constant wind, then the best 3 again with hourly wind.

Findings:

- **The tree-cover fuel dominates.**
  - With constant wind, tree cover as TU5 gives a window MAE of 21–22 h, TL8 27 h, SH7 6–8 h and SH5 4.3–4.5 h.
  - Shrubland SH5 vs SH7 changes it by ≤ 1.3 h.
- **The wind adjustment factor barely matters (≤ 1 h).** The first-night run went SSW, across the t0 wind.
  A higher factor lengthens the ellipse and slows the flanks, so it does not help in that direction.
- **Best: hourly wind, factor 0.5–0.6, tree cover and shrubland both SH5.**
  - Window MAE 2.6–2.7 h; 62–68 % of the cells inside their VIIRS interval; bias −2.2 h.
  - Area at 14.6 h about 2× VIIRS: the fire also spreads outside the reference.
- **Full horizon** (hourly wind, factor 0.5, tree cover SH5, run to 168 h):

  | Metric | Value |
  |---|---|
  | Arrival error: MAE / median | 13.6 h / 0.0 h |
  | Cells inside their interval | 50 % |
  | Cells early / late | 39 % / 11 % |
  | Area burnt after 12 h | 7,817 ha |
  | Area burnt after 24 h | 24,330 ha |
  | IoU at equal area (13.7 h) | 0.55 |
  | Front speed: median / p90 | 10.9 / 25.5 m/min |

**Conclusion.** One fuel change fixes the first-night speed. The remaining error is structural: the real fire
slowed from day 2 (suppression, fuel breaks, overnight moisture recovery), and the model has no mechanism for that.

Caveats:

- SH5 for tree cover is a fitted value, not a fuel survey. It is plausible for *Pinus brutia* over dense maquis,
  but the Kucuk et al. (2015) custom models are the physically grounded alternative.
- One fire with no hold-out: these numbers measure fit, not predictive skill. Milas 2021 (same week and
  province) is the natural hold-out.

## Reconstruction mode: reference mask (2026-12-14)

Hand-over setting (roadmap phase 6): hourly wind, wind adjustment factor 0.5, tree cover and shrubland SH5, and
only cells within 60 m of the reference burned area can burn (`end_rule: reference_mask`, 12,368 ha).
Reproduce:

```bash
python scripts/run_fire_model.py                     # config defaults; about 4 min
python scripts/evaluate_fire_model.py --runs data/processed/fire_model/arrival_hourly_refmask_30m.tif \
    data/processed/fire_model/calibrated/arrival_calibrated_hourly_30m.tif --out data/processed/fire_model/validation_refmask
```

| Metric | Unmasked (SH5, hourly) | Reference mask |
|---|---|---|
| Area after 12 h / 24 h / 48 h | 7,817 / 24,330 ha / – | 6,561 / 12,193 / 12,193 ha |
| Area at the last overpass (158 h) | 28,346 ha | 12,193 ha |
| IoU / precision / recall at 158 h | 0.38 / 0.38 / 1.00 | 0.88 / 0.89 / 1.00 (not a validation: masked) |
| Overpass IoU, mean | 0.36 | 0.76 |
| Arrival error vs VIIRS: MAE / median / signed mean | 13.6 / 0.0 / −13.4 h | 13.5 / 0.0 / −13.2 h |
| Cells inside / late / early | 50 / 11 / 39 % | 50 / 11 / 39 % |

Reading:

- The mask removes the burning outside the reference: the footprint is right by construction.
- It does not change the timing. The fire fills the mask by about 24 h; the real fire grew until about day 3
  (8,586 ha at 50 h). Cells VIIRS first saw on day 2 or later burn early, which gives the −13 h signed error.
- For the network model this means that every fire failure falls in the first day. Lead-time results on this
  dataset describe a fast fire. A per-cell clamp of arrival times to the VIIRS intervals, or the physical slow-down
  planned for v1, would spread the failures over the real three days. The time warp below does it first.
- Run with the deployment of `config.yaml` (grid, 1 km): 239 nodes, 120 fail (all inside the mask).

## Time warp to the VIIRS area growth (2026-12-14)

Hand-over setting since 2026-12-14 (`time_warp: viirs_area`, `fire_model/timewarp.py`). Each arrival time is mapped
to the time at which the observed fire had burned the same fraction of its final area: VIIRS cumulative area at each
overpass, linear in between. Where and in which order cells burn stays as modelled; only the clock changes.
Reproduce:

```bash
python scripts/run_fire_model.py                     # writes arrival_hourly_refmask_30m.tif and ..._warp_30m.tif
python scripts/evaluate_fire_model.py --runs data/processed/fire_model/arrival_hourly_refmask_warp_30m.tif \
    data/processed/fire_model/arrival_hourly_refmask_30m.tif --out data/processed/fire_model/validation_warp
```

| Metric | Reference mask | Mask + time warp |
|---|---|---|
| Area after 12 h / 24 h / 48 h | 6,561 / 12,193 / 12,193 ha | 6,131 / 8,442 / 9,623 ha |
| Overpass IoU, mean | 0.76 | 0.80 |
| Arrival error vs VIIRS: MAE / median / signed mean | 13.5 / 0.0 / −13.2 h | 10.0 / 0.5 / −0.5 h |
| Cells inside / late / early | 50 / 11 / 39 % | 48 / 21 / 31 % |
| Front speed: median / p90 (m/min) | 10.3 / 25.0 | 3.9 / 15.6 |
| Fire failures (239 nodes, 120 fail): first 24 h / after 24 h | 120 / 0 | 83 / 37 (last at 152.5 h) |

Reading:

- The warp removes the overall bias (−13.2 h → −0.5 h) and spreads the node failures over the observed six days.
  The median front speed, 3.9 m/min, is now close to the Milas 2021 mean (4.9 m/min).
- It cannot fix the order: 52 % of the cells are still outside their VIIRS interval, now in both directions
  (21 % late, 31 % early). Those are places the model reaches earlier or later than its neighbours in the real fire.
  A per-cell clamp to the VIIRS intervals would address them.
- The growth curve comes from the same VIIRS data, so these arrival errors are no longer a validation. The
  model's predictive skill is measured only on Milas 2021 without the mask and the warp.
- Flame lengths are still those of the unwarped run (the fire behaviour at arrival), not recomputed for the new times.
- The warped clock is not consistent with the hourly weather. The spread used the ERA5-Land wind at the modelled
  time: a cell modelled at hour 10 and warped to hour 60 keeps the hour-10 wind direction, spread rate and flame
  length. The front speed above (3.9 m/min) is measured on the stretched clock, not computed by Rothermel for the
  weather at that time, so it is a consequence of the warp and should not be cited as model output.
