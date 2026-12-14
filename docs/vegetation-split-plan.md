# Plan: split WorldCover tree cover into pine and maquis

Status: proposal (2026-12-07). Owner: to be assigned.

## Why

ESA WorldCover puts 90 % of the Marmaris burned area in one class, "tree cover". The fire model therefore gives
all of it one fuel model. The calibration sweep (phase 6 of [`fire-model-roadmap.md`](fire-model-roadmap.md))
showed that this one choice dominates the arrival-time error: TU5 21–22 h, SH5 4.3–4.5 h (constant wind). SH5 is
now used for all tree cover, but it is a fitted value. Splitting the class into red-pine stands and tall maquis
would let each get its own fuel model, calibrated separately and checked on the Milas 2021 hold-out.

A perfect split does not choose the fuel models by itself: it gives two parameters to fit instead of one, so the
hold-out becomes more important, not less.

## Step 1: existing products, no training (about one day)

Try these first; they may be enough.

| Source | What it separates | Resolution | Notes |
|---|---|---|---|
| Global canopy height 2020 (Lang et al. 2023, ETH, GEDI + Sentinel-2) | height | 10 m | Pine stands about 10–20 m, maquis 1–4 m: a height threshold may split the class on its own. |
| Meta/WRI canopy height (Tolan et al. 2024) | height | 1 m | Finer, but the image date varies by tile; check it is pre-fire. |
| Copernicus HRL Forest Type 2018 | coniferous / broadleaf | 10 m | CLMS login; check coverage of Türkiye. |
| CORINE 2018 | 312 coniferous, 313 mixed, 323 sclerophyllous | 100 m, MMU 25 ha | CLMS login (see [`data-sources.md`](data-sources.md), 4.1). |

Deliverable: a `tree_split_30m.tif` on the model grid (pine / maquis / unknown) and a two-class fuel lookup.
Then rerun the calibration sweep with separate tree and maquis fuels and compare against the one-class SH5 run.

## Step 2: learned classifier (only if step 1 is not good enough)

- **Inputs (pre-fire only, 2020 to spring 2021):** Sentinel-2 L2A time series (red-edge and SWIR bands),
  Sentinel-1 backscatter, canopy height. Never use post-fire imagery.
- **Labels:** OGM stand maps (meşcere haritası) if the official request succeeds; otherwise CORINE or HRL as
  noisy labels. OGM data must stay out of any public release.
- **Models, in this order:**
  1. Random forest or LightGBM on per-pixel time-series features. This is the baseline every other model must beat.
  2. Temporal or spatial deep models: TempCNN, U-TAE, or a U-Net on image patches.
  3. A small classifier on foundation-model embeddings (Prithvi-EO-2.0, or the Google Satellite Embedding
     dataset): works with few labels.
- **Evaluation:** spatial blocks for train/test, with the Marmaris and Milas burned areas held out entirely
  (same idea as the `event_id` split in the fire dataset). Report per-class precision and recall, not only accuracy.

## Done when

- The split raster exists for Marmaris and Milas on the model grid.
- The calibration sweep with two tree-cover fuels has been run and compared with one-class SH5.
- The choice (keep SH5 everywhere, or two fuels) is recorded in the roadmap and in `fuel_lookup_worldcover.csv`.
