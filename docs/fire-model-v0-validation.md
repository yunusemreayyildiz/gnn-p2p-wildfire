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
