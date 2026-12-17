# Data sources for the fire model

Inputs, calibration references and validation data for the Rothermel + elliptical
cellular automaton fire model, starting with the **Marmaris 2021** test fire.

- Owner: fire model and environment data
- Links and licences last checked: 2026-12-05
- Status: draft. Items marked **[check]** were not confirmed at the source and must be verified before use.

## Conventions

- Raw downloads go to `data/raw/<source>/`. `data/*` is git-ignored: **never commit raw data**.
- Next to each download, write `data/raw/<source>/SOURCE.md` with the URL, access date,
  version/DOI, licence and the exact command used. This is what makes the fire inputs reproducible.
- Reproject every layer to the dataset CRS from `schemas/schemas.yaml` (`EPSG:32635`, still `TODO(decision)`).
- Keep raw timestamps in UTC. Convert to seconds from ignition (`t = 0`) only when building
  model inputs and validation tables. The ignition time of the real fire is itself derived (see 2.2).
- Extra Python packages for downloading and processing are in `requirements-data.txt`
  (`pip install -r requirements-data.txt`, includes `requirements.txt`). The snippets below also mention
  `pystac-client` and `rioxarray`; the scripts do not use them, so they are not listed there.

## 0. Area and time window

- **Time window (search window, not fire duration):** 2021-07-28 to 2021-08-12 UTC.
- **AOI:** the EFFIS burnt-area polygon of the fire (id 51942, section 2.4) plus a 5 km buffer, computed by
  `aoi_bbox()` in `scripts/fetch_data.py`, which all downloads use. EFFIS needs no account and is fetched
  automatically if missing, so the AOI no longer depends on the İTÜ layer:

  ```python
  import geopandas as gpd
  burned = gpd.read_file("data/raw/effis/effis_marmaris_2021.gpkg")
  aoi = burned.to_crs(32635).buffer(5000).to_crs(4326)
  print(",".join(f"{v:.3f}" for v in aoi.total_bounds))   # west,south,east,north
  ```

- **Result:** `AOI=28.065,36.654,28.350,36.893`. Our own Sentinel-2 polygon gives almost the same bounds
  (`28.061,36.654,28.351,36.894`).
- **Before 2026-12-06** the AOI came from the İTÜ GeoJSON: `28.064,36.654,28.352,37.076`. Its northern edge came
  from a single 0.08 ha patch about 20 km north of the fire. The raw downloads made before this date cover that
  larger box, a superset of the current AOI; re-running `fetch_data.py` gives smaller crops. SEVIRI outputs
  (`make_seviri_frp.py`) are identical with either AOI.
- **Provisional bbox** used in the snippets below (generous, covers Marmaris and the Bozburun peninsula):
  `BBOX=27.90,36.60,28.60,37.10` (west,south,east,north). Replace it everywhere once the real bounds are known.

## 1. Action checklist

| # | Item | Section | Status |
|---|---|---|---|
| 1 | Download FIRMS VIIRS S-NPP + NOAA-20 detections for the window | 2.1 | done (`fetch_data.py firms`; key in git-ignored `.env`): 1,590 detections, 36 overpasses, first 2021-07-29 10:43 UTC |
| 2 | Download EFFIS burnt areas, extract the Marmaris polygon | 2.4 | done (`fetch_data.py effis`; id 51942, 11,548 ha, IoU 0.87 vs İTÜ) |
| 3 | Ask İTÜ earth3bee for permission to use/redistribute the dNBR layer | 2.4 | open |
| 4 | Download Sentinel-2 L2A pre/post scenes, compute own dNBR and NDMI | 2.4, 4.4 | scenes done (`fetch_data.py s2`: 2021-07-23 / 2021-08-12); dNBR + burned polygon done (`make_burned_polygon.py`); NDMI todo |
| 5 | Download Global Fire Atlas day-of-burn and perimeters | 2.3 | day-of-burn done (`fetch_data.py gfa`); perimeters todo |
| 6 | Derive ignition time (`t = 0`) from SEVIRI FRP + first VIIRS detection | 2.2 | **provisional `t = 0` = 2021-07-29 10:10 UTC**; confirm the lower bound with OGM/press reports |
| 7 | Download Copernicus DEM tiles | 4.2 | done (`fetch_data.py dem`) |
| 8 | Download ERA5-Land hourly; check whether CERRA covers July–August 2021 | 4.3 | done: ERA5-Land July–August 2021 in `data/raw/era5land/`; CERRA covers the fire window on the CDS (checked 2026-12-14, see 4.3; not downloaded) |
| 9 | Official letter from the supervisor for MGM (MEVBİS) and OGM stand maps | 4.1, 4.3 | todo |
| 10 | E-mail the authors of the İzmir 2025 study for their progression data | 3 | todo |
| 11 | Open the FirEUrisk map and check whether it covers Muğla | 4.1 | done: does not cover Türkiye, dropped |
| 12 | Decide whether custom Turkish fuel models replace Scott & Burgan (schema impact) | 4.1 | open |

## 2. Validation data: the observed fire

### 2.1 VIIRS 375 m active fire detections (NASA FIRMS)

- **Role:** main reference for fire arrival time.
- **Licence:** NASA open data; cite FIRMS.
- **Access:** free MAP_KEY from the FIRMS API page (e-mail only). Limit: 5000 transactions per 10 minutes.
- **API:** `https://firms.modaps.eosdis.nasa.gov/api/area/csv/[MAP_KEY]/[SOURCE]/[west,south,east,north]/[DAY_RANGE]/[YYYY-MM-DD]`,
  where `DAY_RANGE` is 1–5. Use the standard-processing sources `VIIRS_SNPP_SP` and `VIIRS_NOAA20_SP`.
  The `/api/data_availability/` endpoint lists the dates available for each source.

```bash
export FIRMS_MAP_KEY=...            # do not commit the key
BBOX=27.90,36.60,28.60,37.10
mkdir -p data/raw/firms
for SRC in VIIRS_SNPP_SP VIIRS_NOAA20_SP; do
  for START in 2021-07-28 2021-08-02 2021-08-07 2021-08-12; do
    curl -sf "https://firms.modaps.eosdis.nasa.gov/api/area/csv/${FIRMS_MAP_KEY}/${SRC}/${BBOX}/5/${START}" \
      -o "data/raw/firms/${SRC}_${START}.csv"
  done
done
```

**Temporal resolution caveat.** In 2021 only S-NPP and NOAA-20 carried VIIRS (NOAA-21 was launched in
late 2022). The two fly about 50 minutes apart in the same orbit, so in practice there are
two observation clusters per day (around 01:30 and 13:30 local time), roughly 12 h apart.

**Processing recipe** (method of Coşkuner & Bilgili 2022, listed in section 3):

1. Keep nominal and high confidence detections (`confidence` in `n`, `h`).
2. Group detections into overpasses by `(acq_date, acq_time, satellite)`; merge S-NPP/NOAA-20 pairs that are less than about 1 h apart.
3. For each overpass `k`, build the cumulative burned mask: the union of all 375 m pixel footprints up to `k`
   (use `scan` and `track` for footprint size), then a concave hull.
4. A cell first covered at overpass `k` has an **interval-censored** arrival time in `(t_{k-1}, t_k]`.
5. **Arrival-time error:** 0 if the modelled arrival falls inside the interval, otherwise the distance to the nearer bound.
   Report the MAE of this error and also the burned/unburned agreement at each overpass time.

**Implementation:** `scripts/make_viirs_arrival.py` (tests in `tests/test_viirs_arrival.py`) writes
`data/processed/viirs_arrival/`: `arrival_interval.tif` (bounds as UTC epoch seconds, plus seconds from ignition
if `--t0` is given), `first_overpass.tif`, `overpasses.csv` and `cumulative_masks.gpkg`, all on the `config.yaml` grid.
`arrival_error()` and `overpass_agreement()` in the same file are the metrics for phase 5.

- Defaults: acquisitions ≤ 60 min apart form one overpass, timed at its last acquisition; concave hull ratio 0.3.
- Masks are **clipped to `reference.path` in `config.yaml`** by default: our own Sentinel-2 burned polygon (2.4), the same
  polygon that `make_ref_raster.py` turns into the IoU reference, so both metrics agree on which cells burned and the
  outputs are licence-clean. `--reference` takes any polygon file; `--no-clip` disables clipping. Unclipped, footprints
  and hulls over-cover by 3,700–7,300 ha (hull ratio 0.1–1.0), mostly at the coast and edges.
- Why not EFFIS: on the 30 m grid EFFIS and İTÜ disagree on about 1,500 ha (IoU 0.87), and EFFIS contains about
  1,000 ha that our own dNBR shows as unburned (< 0.1), mostly in the night 1 overpass (k = 1).
- Marmaris result: 14 overpasses, 2021-07-29 11:33 to 2021-08-05 00:31 UTC; 10,821 ha in total, 61 % (6,606 ha) first
  covered in the night of 29–30 July; interval width up to 13.2 h; with `t = 0` from `config.yaml` the 6,895 cells first
  seen at k = 0 get the interval (0, 4,980 s]; with `--t0 none` their lower bound stays open. Clipping to İTÜ instead gives nearly the same numbers (10,793 ha; 6,628 ha in night 1).

### 2.2 SEVIRI fire radiative power, 15 min (EUMETSAT LSA SAF, FRP-PIXEL, LSA-502)

- **Role:** ignition time (`t = 0`) and the timing of fire activity. Not usable for geometry: the pixel is 3 km at the
  sub-satellite point and coarser over Türkiye.
- **Access:** free registration at `https://lsa-saf.eumetsat.int` (Account → Register). Data server:
  `https://datalsasaf.lsasvcs.ipma.pt/PRODUCTS/MSG/FRP-PIXEL/HDF5/<YYYY>/<MM>/<DD>/`, one HDF5 `ListProduct` (fire pixels,
  ~170 KB) and one `QualityProduct` (3712 × 3712 flag image, ~0.5 MB) per 15-min slot. Credentials `LSA_USER` /
  `LSA_PASSWORD` in `.env`; `python scripts/fetch_data.py seviri` downloads the ListProducts for 2021-07-28 to 08-05 (864 files, 103 MB).
- **Licence:** CC BY 4.0 (EUMETSAT); use the attribution text given in the LSA SAF usage policy.
- **Ignition time:** first SEVIRI detection inside the AOI, cross-checked with the first VIIRS detection and
  OGM/press reports. Record the chosen value and its uncertainty in `SOURCE.md`; every `t` in the validation depends on it.

**Processing:** `scripts/make_seviri_frp.py` writes `data/processed/seviri/pixels.csv` and `frp_timeseries.csv`
(values = raw / `SCALING_FACTOR`; `ACQTIME` is the pixel scan time in HHMM UTC, about 10 min after the slot start here).

- **First detection:** slot 10:15, scan **2021-07-29 10:25 UTC**, 2 pixels around 36.79–36.84 N, 28.19–28.21 E,
  753 MW in total. The first VIIRS detection follows at 10:43 UTC. No AOI detection in the 137 earlier slots from 28 July 00:00.
- **Previous slot (10:00, scan ~10:10 UTC):** the `QUALITYFLAG` at the fire pixels is 10/11, unchanged since 09:00 and
  around them; it switches to 1 only where the fire is detected at 10:15. Reading: observed clear, no fire. **[check]** flag
  codes in the FRP-PIXEL product user manual (downloaded QualityProducts 09:00–10:15 are in `data/raw/seviri/quality/`).
- **What this bounds:** the fire existed by 10:25 UTC (hard upper bound for `t = 0`). The 10:10 non-detection only says
  the fire was below the SEVIRI detection limit then; 753 MW 15 min later points to ignition not long before, but the
  lower bound has to come from OGM/press reports.
- **Provisional decision (2026-12-05): `t = 0` = 2021-07-29 10:10 UTC**, the last clear SEVIRI scan without fire.
  Uncertainty: at most 15 min later (first detection 10:25); earlier by an unknown amount until OGM/press reports are checked.
  Stored in `config.yaml` → `ignition.t0_utc` (with `status: provisional`); `make_viirs_arrival.py` reads it by default
  (`--t0` overrides, `--t0 none` skips). Change it there once the reports are checked.
- **Ignition point (provisional, 2026-12-05):** `config.yaml` → `ignition.point`, x = 608670, y = 4076660 (EPSG:32635),
  36.82958 N, 28.21860 E, ± 1 km. Upwind (NW) end of the first VIIRS cluster (S-NPP 10:43 UTC, 23 nominal/high pixels over
  about 3 × 2.7 km), because the wind at 10 UTC came from 311° (Open-Meteo, 3 m/s, gusts 8 m/s, 39.5 °C, RH 14 %) and the
  fire had already grown downwind. Alternative: cluster centroid, 854 m to the SE. Both are inside the burned polygon on
  burnable cover (WorldCover shrubland / tree cover). The first night the fire then ran 7.4 km towards 206° (SSW).
- **Detection is intermittent:** zero detections at 12:00, 12:30 and 13:00 on 29 July and all of 3 August while VIIRS
  sees active fire (smoke, viewing angle, threshold). Use SEVIRI for timing of activity, never as evidence of no fire.
- Daily FRE (TJ, sum of 15-min FRP): 18.6 (29 Jul), 22.2, 25.1, 10.7, 4.5 (2 Aug), then ~0.

### 2.3 Global Fire Atlas, updated version (Zenodo record 14065246)

- **Content:** 2002 to August 2024 (the record's text is inconsistent about the exact end date). Per-fire perimeters
  and ignitions, plus daily 500 m rasters of day of burn, spread speed (km/day) and spread direction (8 classes).
- **Role:** independent, daily-resolution arrival-time reference; ROS distribution for other Turkish fires.
- **Licence:** CC BY 4.0. Rasters are in the MODIS sinusoidal projection, vectors in WGS84.

```bash
mkdir -p data/raw/gfa
for F in GeoTIFF_day_of_burn.zip SHP_perimeters.zip; do     # 0.9 GB and 2.9 GB
  curl -L -o "data/raw/gfa/${F}" "https://zenodo.org/records/14065246/files/${F}?download=1"
done
```

### 2.4 Final burned area (IoU reference)

**EFFIS burnt areas database** (manually mapped perimeters, fires of about 30 ha and larger)

```bash
mkdir -p data/raw/effis
curl -L -o data/raw/effis/effis_layer.zip \
  https://forest-fire.emergency.copernicus.eu/downloads/data.request.form/effis_layer.zip
# inspect fields before filtering by country/date:  ogrinfo -so -al /vsizip/data/raw/effis/effis_layer.zip
```

- Licence: CC BY 4.0, "© European Union, 1995-2025". Historic or raw perimeters not in the file can be asked for with the
  EFFIS data request form: `https://forest-fire.emergency.copernicus.eu/apps/data.request.form`.

**İTÜ earth3bee Sentinel-2 dNBR layer** (already downloaded as GeoJSON). Licence **not yet cleared**; do not
redistribute or publish derived figures until İTÜ answers.

**Own Sentinel-2 dNBR** (removes the dependency on the İTÜ licence):

```python
from pystac_client import Client
BBOX = [27.90, 36.60, 28.60, 37.10]
cat = Client.open("https://earth-search.aws.element84.com/v1")
for label, window in [("pre", "2021-07-01/2021-07-27"), ("post", "2021-08-10/2021-09-15")]:
    items = cat.search(collections=["sentinel-2-l2a"], bbox=BBOX, datetime=window,
                       query={"eo:cloud_cover": {"lt": 10}}).item_collection()
    for it in items:
        print(label, it.id, it.datetime.date(), it.properties["eo:cloud_cover"])
# assets: nir08 (B8A), swir16 (B11), swir22 (B12), scl
# NBR  = (nir08 - swir22) / (nir08 + swir22);  dNBR = NBR_pre - NBR_post
```

- Pick the latest clear pre-fire scene and the earliest clear post-fire scene after containment. Mask clouds and water with `scl`.
- Scenes from 2022 on carry the L2A reflectance offset (−1000); check the `earthsearch:boa_offset_applied` property before computing indices for other fires. **[check]**
- Licence: Copernicus Sentinel data, free and open (Sentinel data legal notice).

**Own burned polygon:** `scripts/make_burned_polygon.py` (tests in `tests/test_burned_polygon.py`) writes
`data/processed/burned_area/s2_burned_2021.gpkg` and the offset-corrected `dnbr_20m.tif`.

- Valid pixels: SCL vegetation, bare soil or dark area (2, 4, 5) in both scenes. Burn scars are often SCL 2, so it must stay in.
- Offset: median dNBR more than 3 km from any VIIRS footprint; −0.0001 for Marmaris (unburned p99 is 0.057).
- Threshold: dNBR > 0.1, the lower bound of low severity in Key & Benson (2006). Taken from the literature, not tuned
  against İTÜ. 0.27 (moderate-low) misses low-severity and understory burns: 8,285 ha instead of about 10,800 ha.
- Keep only 8-connected patches that touch a VIIRS footprint (removes about 190 ha of agricultural/phenological
  change far from the fire), then the `main.py` clean-up: drop parts < 1 ha, fill holes < 1 ha.
- Marmaris result: 10,851 ha, 12 parts. IoU 0.922 with İTÜ (450 ha own-only, 432 ha İTÜ-only) and 0.870 with EFFIS.
  Threshold 0.15 / 0.2 gives IoU 0.914 / 0.870 with İTÜ.
- **In use** as the IoU reference (`config.yaml` → `reference.path`, rasterised by `make_ref_raster.py`: 10,857 ha at
  burn fraction ≥ 0.5) and as the default clip in `make_viirs_arrival.py`. İTÜ stays a comparison layer only.

**Copernicus EMS Rapid Mapping:** the 2021 activation lists cover Greece, Albania and Algeria. No EMSR product
was found for Marmaris, so none is expected.

## 3. Calibration references from Türkiye

| Reference | What it gives | How to use it |
|---|---|---|
| Coşkuner & Bilgili (2022), *Kastamonu Univ. J. For. Fac.* 22(3): 236–246, [PDF](https://dergipark.org.tr/en/download/article-file/2815853) | Milas-Karacahisar fire, 1–8 Aug 2021, Muğla, ~12,764 ha. ROS from VIIRS (34 phases): 0.1–23.5 m/min, mean 4.9 m/min. Stand type maps; surface fuel load (TOVAG 2011) and crown fuel load (Baysal 2021) models for *Pinus brutia*. | Same week, province and species as Marmaris. Rothermel ROS outside this range points to wrong fuel or moisture parameters. Copy the VIIRS phase method for 2.1. |
| Coskuner, Papavasileiou, Giannaros, Benali & Bilgili (2026), *Fire* 9(2): 86, [link](https://www.mdpi.com/2571-6255/9/2/86) | Kuyucak and Kavakdere fires, Seferihisar, İzmir, 29–30 June 2025. Progression polygons from MTG FCI (~10 min), VIIRS/MODIS, Sentinel-2 and aerial photos; ROS per polygon pair. | Second validation fire with much finer time steps. Data available on request from the corresponding author. |
| Kucuk, Bilgili & Fernandes (2015), *Šumarski list* 139(11–12): 553–560, [link](https://hrcak.srce.hr/157019) | Nine custom Rothermel fuel models from Turkish experimental fires (low and tall maquis, Anatolian black pine, Turkish red pine and others). | Replace generic Scott & Burgan models for red pine and maquis cells (see 4.1 for the schema impact). |
| Globe-LFMC 2.0 (Yebra et al. 2024, *Sci. Data* 11: 332), [figshare](https://doi.org/10.6084/m9.figshare.c.6980418) | Over 280,000 live fuel moisture measurements from 15 countries. Türkiye: 661 observations, 45 sites, 2017–2022; most common species *Quercus coccifera*, *Cistus creticus*, *Pinus brutia*. Excel file with three sheets. | Calibrate the Sentinel-2 NDMI → live fuel moisture relation on the Turkish maquis and red pine samples. Licence: **[check]** on figshare. |

## 4. Model inputs

### 4.1 Fuel

| Source | Resolution | Notes |
|---|---|---|
| CORINE Land Cover 2018 (current README plan) | 100 m raster, 44 classes, MMU 25 ha, EPSG:3035 | Covers the EEA39 countries, Türkiye included. Download from the Copernicus Land Monitoring Service (login). Free, attribution required. |
| ESA WorldCover 2020 v100 (pre-fire), `fetch_data.py worldcover` | 10 m, 11 classes, EPSG:4326 | Public AWS COG, no account; AOI window in `data/raw/worldcover/`. CC BY 4.0 (Zanaga et al. 2021). Inside our burned polygon: tree cover 90.3 %, shrubland 7.1 %, grassland 1.7 %, other < 1 %. Sharp non-burnable mask (built-up, water, bare) but no conifer/broadleaf/sclerophyll split, so it complements CORINE rather than replacing it. Downloaded while the CLMS portal returned 503 (2026-12-05). |
| FirEUrisk European fuel map, [doi:10.21950/YABYCN](https://doi.org/10.21950/YABYCN) | 1 km, 20 fuel types | Table 5 of Aragoneses et al. (2023, *ESSD* 15: 1287) maps each type to Scott & Burgan models, separately for arid and humid climates. **Does not cover Türkiye** (checked 2026-12-05): not usable here. The Table 5 type → Scott & Burgan mapping can still guide our own CORINE lookup. |
| OGM stand type maps (meşcere haritası) | stand polygons | Tree species, development stage and crown closure. The only realistic high-resolution fuel source. Request from Muğla Regional Directorate of Forestry with an official letter. Check the CRS before reprojecting (older Turkish forestry data is often ED50-based). Assume no redistribution: keep it out of any public dataset release. |
| Pan-European canopy fuels (FIRE-RES, [Zenodo 17347074](https://zenodo.org/records/17347074)) | ~100 m, canopy bulk density, canopy base height | Files are restricted; coverage of Türkiye unknown. Only needed if crown fire is added. |

**Schema impact:** `nodes.fuel_model` is defined as a Scott & Burgan code. Using the custom Turkish models
(Kucuk et al. 2015) needs a separate `schema/...` PR reviewed by the whole team.

### 4.2 Terrain: Copernicus DEM GLO-30

- Free under the Copernicus licence; no AWS account needed. Tile names give the south-west corner.

```bash
mkdir -p data/raw/dem
for LAT in N36 N37; do for LON in E027 E028; do
  T=Copernicus_DSM_COG_10_${LAT}_00_${LON}_00_DEM
  aws s3 sync --no-sign-request "s3://copernicus-dem-30m/${T}/" "data/raw/dem/${T}/"
done; done
```

Derive slope and aspect after reprojecting to EPSG:32635.

### 4.3 Weather

**ERA5-Land** (0.1°, ~9 km, hourly, 1950–present, CC BY). Needs a CDS account, a token in `~/.cdsapirc`, and
the dataset licence accepted once on the CDS website. **[check]** the request keys against the "Show API request"
button on the CDS form; they have changed before.

```python
import cdsapi
W, S, E, N = 27.90, 36.60, 28.60, 37.10
request = {
    "variable": ["2m_temperature", "2m_dewpoint_temperature",
                 "10m_u_component_of_wind", "10m_v_component_of_wind",
                 "total_precipitation"],
    "year": "2021",
    "day": [f"{d:02d}" for d in range(1, 32)],
    "time": [f"{h:02d}:00" for h in range(24)],
    "data_format": "netcdf",
    "download_format": "unarchived",
    "area": [N, W, S, E],
}
# One request per month: both months in one request exceed the CDS cost limit (403 "cost limits exceeded").
for month in ["07", "08"]:
    cdsapi.Client().retrieve("reanalysis-era5-land", {**request, "month": [month]}).download(
        f"data/raw/era5land/era5land_2021-{month}.nc")
```

ERA5-Land precipitation is accumulated from 00 UTC; difference consecutive hours to get hourly values.

**Downloaded** (`python scripts/fetch_data.py era5land`): one request per month (a two-month request exceeds the
CDS cost limit), area N,W,S,E = 37.3, 27.9, 36.5, 28.6, variables above plus `surface_pressure`.
Files `era5land_2021-07.nc`, `era5land_2021-08.nc` (NetCDF4, `valid_time` in s since 1970, 9 × 8 cells, 34 of 72
are sea = NaN). Credentials come from `CDSAPI_URL` / `CDSAPI_KEY` in `.env`, not `~/.cdsapirc`.
Nearest land cell to the ignition point: 36.8 N, 28.2 E. At 10 UTC on 29 July: 33.4 °C, RH 32 %, wind 4.7 m/s from
310°; in the afternoon 6–7 m/s from ~300°; at night the wind turns N–NNE and drops to ~3 m/s. No precipitation from 28 July to 5 August.
Against Open-Meteo (36.87 N, 28.18 E, 272 m), 28 July – 5 August: ERA5-Land is 2.3 °C cooler, 14 % more humid, and
2.2 m/s windier on average (correlation T 0.92, RH 0.72, wind speed 0.42). The two point series differ in
location and model grid, so treat the spread as the weather input uncertainty.

**Processed** by `scripts/make_era5land_weather.py` (tests in `tests/test_era5land_weather.py`):
`data/processed/era5land/weather_grid.nc` (°C, RH from the Magnus formula, 10 m wind speed and direction it blows
from, de-accumulated hourly precipitation in mm, hPa; sea cells NaN) and `ignition_point.csv` (nearest land cell,
3.7 km from `ignition.point`, with `t_s` from `ignition.t0_utc`). At t0 (10:10 UTC, interpolated): 33.4 °C, RH 32 %,
4.8 m/s from 309°, the constant wind for roadmap phase 2.

**Open-Meteo historical API** (in the README plan; quickest for a point time series). Free for non-commercial use;
cite Open-Meteo and the underlying Copernicus data.

```bash
mkdir -p data/raw/openmeteo
curl -s "https://archive-api.open-meteo.com/v1/archive?latitude=36.85&longitude=28.27\
&start_date=2021-07-28&end_date=2021-08-12\
&hourly=temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m,precipitation\
&wind_speed_unit=ms&timezone=GMT" -o data/raw/openmeteo/marmaris_2021.json
```

**CERRA** (5.5 km; analysis every 3 h, hourly forecast steps 1–6; CC BY; GRIB2; dataset
`reanalysis-cerra-single-levels` on the CDS). **Coverage:** the CDS has the fire window, although Open-Meteo serves CERRA
only up to June 2021. Checked 2026-12-14: a one-field request (2 m temperature, analysis, 2021-07-28 12 UTC) returned
the full 1069 × 1069 domain with real values (262–321 K); the two `fetch_data.py cerra` jobs of 2026-12-05
(2021-07-28 to 07-31 and 08-01 to 08-05, four variables, analysis every 3 h) finished successfully on the CDS. Their
results have expired and were not kept locally; rerun `python scripts/fetch_data.py cerra` to get them again
(full domain per file, several hours in the CDS queue).

**MGM station data** (Marmaris, Köyceğiz, Muğla automatic stations; 10-min or hourly wind, temperature, humidity).
Paid through MEVBİS: `https://www.turkiye.gov.tr/mevbis-meteorolojik-veri-bilgi-satis-sunum-sistemi`.
Free orders require an official approval letter, so request through the university.

**Wind downscaling.** 5.5–9 km wind fields are too coarse for the Marmaris terrain. Downscale to 30–100 m on
the DEM with WindNinja (USFS, open source) before feeding wind to Rothermel.

### 4.4 Fuel moisture

- **Live fuel:** Sentinel-2 NDMI = (B8A − B11) / (B8A + B11), i.e. `(nir08 - swir16) / (nir08 + swir16)` with the
  STAC search in 2.4. Convert NDMI to live fuel moisture with a relation fitted on the Turkish Globe-LFMC 2.0 samples.
- **Dead fuel (1 h, 10 h, 100 h):** from temperature and relative humidity (Fosberg tables as in Rothermel 1983,
  or the Nelson model).

## 5. Multi-fire and ML datasets (optional, outside the core scope)

The GNN predicts network disconnection, not fire spread. These datasets matter only for validating the fire
model on more fires or for an ML surrogate of the CA.

| Dataset | Content | Use here | Access and licence |
|---|---|---|---|
| Mesogeos (Kondylatos et al., NeurIPS 2023) | Daily 1 km datacube, 2006–2022, extent 10.72°W–36.74°E, 30.07°N–47.7°N (Muğla is inside). Variables include `burned_areas`, `ignition_points`, ERA5-Land daily weather, DEM, MODIS NDVI/LAI/LST, land cover. Track B: final burned area from the ignition point. | Pick other Turkish fires as extra `fire_id`s for validation across the split; Track B is the same task as our IoU check. | Google Drive folder linked from `https://github.com/Orion-AI-Lab/mesogeos` (the S3 mirror is gone). CC BY 4.0. |
| Global Fire Atlas (2.3) | Per-fire daily spread speed and direction, 2002–2024 | ROS distribution of Turkish fires as a sanity check for Rothermel | See 2.3 |
| WildfireSpreadTS (Gerard et al., NeurIPS 2023), [Zenodo 8006177](https://zenodo.org/records/8006177) | 607 US fires, 2018–2021, 375 m, next-day spread, 23 input channels | Only for an ML surrogate; different fuels and climate | 48.4 GB, CC BY 4.0 |
| Sim2Real-Fire (Li et al., NeurIPS 2024), `https://github.com/TJU-IDVLab/Sim2Real-Fire` | Over 1 million simulated scenarios (FARSITE, WFDS, WRF-SFIRE) on US LANDFIRE inputs, plus about 1,000 real fires | Unit-test the CA against FARSITE-like behaviour; does not transfer to Muğla | Apache-2.0 |

## 6. Open items

- Licence answer from İTÜ for the dNBR layer (blocks any publication that uses it).
- Scott & Burgan vs custom Turkish fuel models (`nodes.fuel_model`, schema PR).
- Ignition time of the Marmaris fire and its uncertainty (defines `t = 0` for all validation times).
- Dataset CRS (`EPSG:32635`) is still marked `TODO(decision)` in the schema.

## References

- Andela, N. et al. (2019). The Global Fire Atlas of individual fire size, duration, speed and direction. *ESSD* 11: 529–552.
- Aragoneses, E. et al. (2023). Classification and mapping of European fuels using a hierarchical, multipurpose fuel classification system. *ESSD* 15: 1287.
- Coşkuner, K. A. & Bilgili, E. (2022). *Kastamonu University Journal of Forestry Faculty* 22(3): 236–246.
- Coskuner, K. A. et al. (2026). Fire behavior and propagation of twin wildfires in a Mediterranean landscape: a case study from İzmir, Türkiye. *Fire* 9(2): 86.
- Gerard, S., Zhao, Y. & Sullivan, J. (2023). WildfireSpreadTS. NeurIPS Datasets and Benchmarks.
- Kondylatos, S. et al. (2023). Mesogeos. NeurIPS Datasets and Benchmarks.
- Kucuk, O., Bilgili, E. & Fernandes, P. M. (2015). Fuel modelling and potential fire behavior in Turkey. *Šumarski list* 139: 553–560.
- Li, Y. et al. (2024). Sim2Real-Fire. NeurIPS Datasets and Benchmarks.
- Wooster, M. J. et al. (2015). LSA SAF Meteosat FRP products – Part 1. *ACP* 15: 13217–13239.
- Yebra, M. et al. (2024). Globe-LFMC 2.0. *Scientific Data* 11: 332.
