# Milas 2021 hold-out: frozen model and metrics, fixed before the run

- Status: written 2026-12-14, before any Milas input was prepared or any Milas run was made. Roadmap phase 6, row 14.
- Result (2026-12-15): done. The calibration does not transfer; see [`fire-model-milas-holdout.md`](fire-model-milas-holdout.md).
- Purpose: measure how well the fire model calibrated on Marmaris 2021 predicts a fire it has not seen. This note
  fixes the model and the metrics in advance, so the result cannot be tuned after the fact.
- Frozen code: git tag `v0.1-calibrated` on the `main` commit that adds this note.

## 1. Rules

1. The model in section 2 is used unchanged. No setting, fuel mapping or code path of the fire model changes
   because of a Milas result.
2. If the model is changed after Milas results have been seen, Milas becomes a second calibration fire. Any claim of
   predictive skill then needs a new hold-out fire.
3. Milas inputs (section 3) are derived with the same methods as for Marmaris and fixed before the first model run.
   Ignition time and point are not adjusted to improve the fit.
4. Every Milas run records its code commit (`fire_run.json`, `sweep_meta.json`), and runs from a clean commit.
5. Bugs found while preparing Milas inputs may be fixed, but a fix that changes Marmaris results is reported with
   the Marmaris numbers before and after.

## 2. Frozen model (predictive mode)

The predictive model is the calibrated Marmaris model **without** the reconstruction steps, which use the
observation itself:

| Setting | Value | Where |
|---|---|---|
| Spread | Rothermel surface fire, elliptical minimum travel time, 30 m grid, stencil radius 4 (48 neighbours) | `fire_model/` |
| Fuel | ESA WorldCover → Scott & Burgan: tree cover SH5, shrubland SH5, grassland and cropland GR2, other NB | `fire_model/fuel_lookup_worldcover.csv` |
| Moisture | Scott & Burgan scenario D1L1, constant | `config.yaml` `moisture_scenario` |
| Wind | ERA5-Land 10 m wind at the ignition point, hourly; wind adjustment factor 0.5 | `weather: hourly`, `wind_adjustment_factor` |
| End rule | **none** (the reference mask is not used) | `--end-rule none` |
| Time warp | **none** (the VIIRS area growth is not used) | `--time-warp none` |
| Run length | last overpass in the window + 1 h (Marmaris: 50.6 h), as in the calibration sweep | `calibrate_fire_model.py` `Window.t_run_end` |

Marmaris result of this model (calibration sweep, reproduced at `7da7a2f`): window MAE 2.7 h, signed bias −2.2 h,
63 % of cells inside their VIIRS interval.

**Baseline** (to see whether the calibration transfers): the v0 model, i.e. tree cover TU5, constant wind at t0,
wind adjustment factor 0.4, otherwise as above. Marmaris: window MAE 22.4 h.

## 3. Milas inputs to prepare

Same sources and scripts as Marmaris (`docs/data-sources.md`), with the fire's own area of interest:

- Grid: 30 m, EPSG:32635 (Milas lies in UTM zone 35N), covering the reference burned area plus a margin.
- DEM (Copernicus GLO-30) and land cover (ESA WorldCover 2020).
- Ignition time `t0`: last clear SEVIRI scan without fire (as in `data-sources.md` 2.2). In Milas the first VIIRS
  detection comes hours after ignition, so the cross-check with VIIRS only bounds `t0` from above: `t0` rests on
  SEVIRI alone.
- VIIRS detections: nominal and high confidence only (the default of `scripts/make_viirs_arrival.py`; `--keep-low`
  is not used), as for Marmaris.
- Ignition point, fixed by rule on 2026-12-14 (main point revised the same day, after review), before the Milas
  SEVIRI data were seen and before any model run. The first Milas VIIRS overpass (k = 0, ending 2021-07-31
  23:16 UTC) already shows about 4,300 ha: the fire had burned for hours under changing wind, so the upwind end of
  that cluster, which located the ignition in Marmaris (first overpass about 30 min after ignition), has no
  particular link to the ignition here. The first SEVIRI fire pixel is the evidence closest in time to ignition.
  Three points are derived. All three are run and reported. The headline metrics come from point C only.
  - **C (main):** the first-overpass VIIRS detection nearest to the centre of the first SEVIRI fire pixel in the
    area of interest (highest FRP if several pixels share the first scan).
  - **A (sensitivity), the Marmaris method:** the upwind end of the first VIIRS cluster, i.e. the mean of the 3
    detections of the first overpass furthest towards the direction the wind comes from (Open-Meteo hourly 10 m
    wind at the hour of `t0`).
  - **B (sensitivity):** the mean position of all detections of the first overpass.

  Point C goes into `configs/milas_2021.yaml`; A and B into the overlays `configs/milas_2021_A.yaml` and
  `configs/milas_2021_B.yaml` (`base: milas_2021.yaml`, only `ignition.point` and the output paths differ), since
  `scripts/run_fire_model.py` reads one ignition point. All three are written before the first run. None of them is
  replaced or dropped after results are seen (rule 3). If A, B and C give different conclusions, the result note
  says so.
- ERA5-Land hourly 10 m wind at the ignition point, covering at least `t0` to the run end.
- VIIRS arrival intervals and overpasses (`scripts/make_viirs_arrival.py`).
- Reference burned area: own Sentinel-2 dNBR, as for Marmaris. It is used only for the deployment box and plots,
  not by the predictive model.

The literature dates differ (31 July – 11 August 2021 in the literature report; 1–8 August in
Coşkuner & Bilgili 2022). `t0` is taken from the satellite data, not from either.

## 4. Metrics

**Window:** VIIRS overpasses that end within 50 h of `t0` (Marmaris: k ≤ 4, 49.6 h). After about two days
suppression dominates, which the model does not represent.

**Primary metric**

- **Window MAE (h):** interval-censored arrival-time error on the cells VIIRS first saw within the window: 0 inside
  the interval, else the distance to the nearer bound. Cells the model has not reached by the end of the run count
  with the run end as their arrival. Same code as the calibration: `window_metrics()` in
  `scripts/calibrate_fire_model.py`.
- **Without the first overpass:** every cell VIIRS first saw at k = 0 has the interval [`t0`, end of k = 0]. In
  Milas these are about 4,300 ha, hours wide, so they score near zero error almost whatever the model does. The
  window MAE is therefore reported twice: on all window cells, and on the window cells first seen at k ≥ 1. **The
  verdict (section 5) uses the value without k = 0.** The Marmaris window MAE without k = 0 is computed with the
  frozen model and reported beside it (in Marmaris the first overpass came about 30 min after ignition, so the two
  values should be close; the thresholds stay as in section 5). Computed on 2026-12-14 (commit `ec1c4c0`, frozen
  settings, hourly wind): all cells 2.7 h (bias -2.2 h), without k = 0 2.9 h (bias -2.4 h, 88,504 cells).
  Code: `mae_after_k0_h` in `window_metrics()`; `scripts/evaluate_fire_model.py` prints both values for each run.

**Secondary metrics** (reported, not used for the verdict)

- Signed bias (h; + = model late) and fraction of cells inside their interval, on the same cells.
- Mean burned/unburned IoU over the overpasses in the window.
- Modelled / VIIRS burned area at the first night overpass.
- Head rate of spread at `t0` and front speed (cell size / |∇t|) on the reference cells, against the phase rates of
  spread published for this fire (Coşkuner & Bilgili 2022; 0.1–23.5 m/min, mean 4.9 m/min).

**Not used:** final burned area and IoU at the end of the fire. The model has no end mechanism, so these measure
the missing suppression (see the Marmaris validation note).

## 5. Verdict (fixed in advance)

All window MAE values in this section are the ones without k = 0 (section 4), for point C.

1. **Does the calibration transfer?** Yes if the frozen model's window MAE on Milas is lower than the baseline's.
2. **How well?** Compared with the Marmaris window MAE of 2.7 h:
   - ≤ 5.4 h (up to twice Marmaris): transfers well; SH5 for tree cover is supported as a regional choice.
   - 5.4–10.8 h: transfers partly; report which part of the fire (head, flanks, first night) causes the error.
   - \> 10.8 h, or worse than the baseline: SH5 is a Marmaris fit; the pine/maquis split
     (`docs/vegetation-split-plan.md`) or custom Turkish fuel models are needed before any claim of skill.
3. The sign of the bias is reported with the verdict: the literature reports 74.9 % crown fire in Milas, which a
   surface-only model is expected to underpredict (late arrivals).

## 6. Outputs

- `data/processed/milas_2021/fire_model/` (main ignition point), `fire_model_A/`, `fire_model_B/` (alternative
  points, `configs/milas_2021_A.yaml`, `_B.yaml`): inputs, arrival rasters, quick-look.
- `docs/fire-model-milas-holdout.md`: the result note, with the numbers of sections 4 and 5, the commit of every
  run, and any deviation from this plan.
