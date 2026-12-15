# Fire model hold-out: Milas 2021, frozen Marmaris model

- Status: result of the pre-registered hold-out (`docs/milas-holdout-plan.md`), run 2026-12-15. Roadmap phase 6,
  row 14.
- **Verdict: the calibration does not transfer.** On Milas, the frozen model scores a window MAE of 16.8 h
  without the first-overpass cells, against 4.3 h for the v0 baseline. That is above the 10.8 h band, so tree cover
  SH5 is a Marmaris fit (plan, section 5). The model is early, not late: it spreads far too fast.
- Nothing in the model was changed after these results were seen (plan, rule 1).

## Runs

All four runs come from the merge commit `130fa99` (PR #16). Every run uses `--end-rule none --time-warp none`.

| Run | Config | Settings | Dataset `fire_run.json` commit |
|---|---|---|---|
| **C (main)** | `configs/milas_2021.yaml` | frozen model: SH5 / SH5, D1L1, hourly ERA5-Land wind, WAF 0.5 | `130fa99` |
| A | `configs/milas_2021_A.yaml` | frozen model, ignition point A | `130fa99` |
| B | `configs/milas_2021_B.yaml` | frozen model, ignition point B | `90122eb` (see Deviations) |
| v0 baseline | `configs/milas_2021.yaml` | tree cover TU5, constant wind at t0, WAF 0.4, ignition point C | `130fa99` |

Inputs:
- `t0` is 2021-07-31 12:55 UTC, the last SEVIRI scan without fire. The first SEVIRI detection is at 13:10 UTC.
- The ignition points come from the rule fixed in the plan, section 3:

  | Point | x, y (EPSG:32635) | Distance from C |
  |---|---|---|
  | C | 562720, 4106149 | – |
  | A | 564038, 4105870 | 1.3 km |
  | B | 564750, 4100013 | 6.2 km |

- VIIRS: 14 overpasses. The metric window is k ≤ 3, i.e. the overpasses that end within 50 h of `t0`; the last
  one ends at 47.0 h. The run end is 48.0 h.

Reproduce, from a clean checkout of `130fa99`:

```bash
git show 862b379:fire_model/fuel_lookup_worldcover.csv > fuel_lookup_worldcover_v0_862b379.csv   # v0 lookup
python scripts/run_fire_model.py --config configs/milas_2021.yaml --end-rule none --time-warp none \
    --weather constant --waf 0.4 --lookup fuel_lookup_worldcover_v0_862b379.csv                      # baseline
python scripts/run_fire_model.py --config configs/milas_2021.yaml --end-rule none --time-warp none   # C, ~6 min
python scripts/run_fire_model.py --config configs/milas_2021_A.yaml --end-rule none --time-warp none
python scripts/run_fire_model.py --config configs/milas_2021_B.yaml --end-rule none --time-warp none
python scripts/evaluate_fire_model.py --config configs/milas_2021.yaml      # also _A.yaml, _B.yaml
```

The baseline must run before C, because both write `spread_30m.tif` to the same folder. The outputs are in
`data/processed/milas_2021/fire_model{,_A,_B}/` and `validation/` (`metrics.json`, `overpasses.csv`, plots).

## Results

### Primary metric

Window MAE, interval-censored, on the overpasses k ≤ 3. The verdict uses the value without k = 0 (plan,
section 4). Negative bias means the model is early.

| Run | MAE without k = 0 | Bias without k = 0 | MAE, all cells | Bias, all cells | Inside interval |
|---|---|---|---|---|---|
| **C, frozen model (main)** | **16.8 h** | **−16.5 h** | 9.7 h | −9.4 h | 43 % |
| A, frozen model | 16.7 h | −16.5 h | 9.6 h | −9.3 h | 43 % |
| B, frozen model | 14.4 h | −14.1 h | 9.0 h | −7.3 h | 35 % |
| v0 baseline (C) | 4.3 h | −4.0 h | 3.2 h | −1.5 h | 49 % |
| *Marmaris, frozen model* | *2.9 h* | *−2.4 h* | *2.7 h* | *−2.2 h* | *63 %* |

Cell counts:
- Without k = 0: 63,522 cells.
- All cells: 111,027 cells, of which 47,505 were first seen at k = 0, with intervals up to 12 h wide.

Unreached by the run end: 0.7 % of the window cells in every run.

### Secondary metrics

Burned area at each overpass. VIIRS is cumulative. The model is the area with arrival ≤ the end of the overpass.

| Overpass (end, h after t0) | VIIRS | C, frozen | B, frozen | v0 baseline |
|---|---|---|---|---|
| k = 0 (12.0 h) | 4,275 ha | 19,550 ha | 9,770 ha | 5,971 ha |
| k = 1 (22.5 h) | 5,902 ha | 33,723 ha | 19,633 ha | 17,701 ha |
| k = 2 (35.7 h) | 8,807 ha | 41,552 ha | 29,825 ha | 31,468 ha |
| k = 3 (47.0 h) | 9,992 ha | 42,760 ha | 36,695 ha | 38,134 ha |

42,760 ha is every burnable cell of the grid. The dNBR reference is 15,209 ha.

| Run | Mean IoU, k ≤ 3 | IoU at k = 1 | Area ratio at k = 1 (model / VIIRS) |
|---|---|---|---|
| C, frozen | 0.21 | 0.17 | 5.7 |
| A, frozen | 0.21 | 0.17 | 5.7 |
| B, frozen | 0.28 | 0.28 | 3.3 |
| v0 baseline | 0.28 | 0.33 | 3.0 |

Rate of spread, against the published Milas range (Coşkuner & Bilgili 2022: 0.1–23.5 m/min, mean 4.9 m/min):
- Head ROS at `t0` on the reference cells, frozen model, median: 38 m/min at C and A, 51 m/min at B. Above
  23.5 m/min on 98–100 % of the cells.
- Front speed of the hourly runs, median: 15.9 m/min at C, 14.9 at A, 6.1 at B. Above 23.5 m/min on 33 %, 27 % and
  9 % of the cells.
- Front speed of the v0 baseline, median: 4.0 m/min. Above 23.5 m/min on 2 % of the cells.

## Verdict (plan, section 5)

1. **Does the calibration transfer?** No. The frozen model scores 16.8 h, the v0 baseline 4.3 h: the calibration
   made Milas worse.
2. **How well?** 16.8 h is above the 10.8 h band (nearly six times the Marmaris 2.9 h without k = 0). SH5 for tree cover
   is a Marmaris fit. The pine/maquis split (`docs/vegetation-split-plan.md`) or custom Turkish fuel models are
   needed before any claim of predictive skill.
3. **Sign of the bias:** negative (−16.5 h), the model is early. The plan expected late arrivals, since the
   literature reports 74.9 % crown fire in Milas and a surface-only model should underpredict. The opposite
   happens: by 12 h the frozen model has burned 4.6 times the VIIRS area.

The ignition point does not change the verdict:
- A gives the same result as C.
- B, 6 km further into the fire, is less wrong (14.4 h) but still above 10.8 h and far behind the baseline.

## Reading

Why the frozen model is too fast here. These are hypotheses to test; none of them was tuned on Milas.

- **Fuel.** SH5 (high-load dry-climate shrub) spreads much faster than TU5 at the same wind. In
  Marmaris it fitted the observed growth (constant-wind window MAE 4.3–4.5 h against 21–22 h for TU5). In Milas the same fuel runs ahead of the fire. Both fires are mapped
  to one class, WorldCover tree cover, so the fitted fuel cannot tell the two stands apart.
- **Wind adjustment factor.** 0.5 (frozen) against 0.4 (baseline). This raises the midflame wind by 25 %, a
  smaller effect than the fuel change.
- **Wind.** ERA5-Land 10 m wind in the first 48 h:
  - Milas: mean 5.3 m/s, range 3.1–8.1;
  - Marmaris: mean 4.6 m/s, range 2.6–7.6.

  Slightly stronger in Milas, but not enough on its own to explain a 4–6× area overshoot.
- **Suppression.** The model has none. Any suppression in the first two days slows the observed fire but not
  the model. The 50 h window limits this effect, but does not remove it. The suppression record for Milas has not
  been checked.
- **Why the baseline scores better.** The v0 baseline is also early (−4.0 h). Its better score comes from TU5
  being slow enough to roughly follow the observed growth. It is not evidence that TU5 is the right fuel: on
  Marmaris the same baseline scored 22.4 h.

Taken together: one fuel model fitted on one fire does not carry over, even to a neighbouring fire in the same
province and the same week. This is the hold-out result the plan was written to detect.

## Deviations from the plan

- **Commit of run B.** During run B the working tree was switched to the branch `docs/fix-stale-paths`, and commit
  `90122eb` was made on it. That commit changes documentation only (`docs/data-sources.md`,
  `docs/fire-model-roadmap.md`, `docs/milas-holdout-plan.md`). The fire-model code of run B is therefore identical
  to `130fa99`, but its `fire_run.json` records `90122eb`.
- **Point A and the wind source.** Point A follows the rule: Open-Meteo wind at the hour of `t0`, 13° (from the
  north-north-east), 3.9 m/s. The model itself runs on ERA5-Land, which gives 313° (from the north-west), 5.5 m/s,
  at `t0`. A and C are 1.3 km apart and give the same result, so this has no effect on the verdict.
- **SEVIRI window.** The Milas SEVIRI window was cut to 30 July – 1 August after the download was blocked. The
  block came from the shared Cloudflare WARP exit IP. This window covers everything `t0` and point C need.

## Next steps (not part of the hold-out)

- Report Milas as a negative transfer result: the calibrated model is a Marmaris reconstruction, not a predictive
  model.
- Any refit now uses two fires. Milas then becomes a second calibration fire (plan, rule 2), and a claim of
  predictive skill needs a third fire.
- The pine/maquis split (`docs/vegetation-split-plan.md`) is the first candidate: it gives the fuel model a
  stand type to work with, instead of one class for all tree cover.
