"""Download raw fire-model data for one fire (see docs/data-sources.md).

The fire comes from --config (default config.yaml = Marmaris 2021; e.g. configs/milas_2021.yaml): its `event`
block gives the EFFIS polygon (the AOI of every download) and the date windows, `paths.raw` the directory.
Every source writes to <paths.raw>/<source>/ and leaves a SOURCE.md next to the files. The global EFFIS layer
is downloaded once to data/raw/effis/ and shared by all fires.

    python scripts/fetch_data.py all
    python scripts/fetch_data.py dem openmeteo s2
    python scripts/fetch_data.py --config configs/milas_2021.yaml effis firms
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
import sys
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fire_model.config import load_config, raw_dir  # noqa: E402

EFFIS_LAYER = ROOT / "data" / "raw" / "effis"     # the whole EFFIS layer, shared by all fires
UTM = "EPSG:32635"
# Set from the config's `event` block by set_event() (defaults: Marmaris 2021, config.yaml).
# AOI source: the EFFIS burnt-area polygon of the fire (CC BY 4.0, no account), selected by its EFFIS id so the
# AOI does not depend on a bbox. Fetched automatically on first use (fetch_effis).
RAW = EFFIS_ID = EFFIS_FIRE = NAME = WINDOW = SEVIRI_WINDOW = CERRA_WINDOW = S2_WINDOWS = ERA5L_MONTHS = None


def set_event(cfg: dict) -> None:
    """Point the fetchers at the fire of `cfg` (its `event` and `paths.raw`)."""
    global RAW, EFFIS_ID, EFFIS_FIRE, NAME, WINDOW, SEVIRI_WINDOW, CERRA_WINDOW, S2_WINDOWS, ERA5L_MONTHS
    ev = cfg["event"]
    RAW = raw_dir(cfg)
    NAME = ev["name"]
    EFFIS_ID = str(ev["effis_id"]) if ev.get("effis_id") is not None else None
    EFFIS_FIRE = RAW / "effis" / f"effis_{NAME}.gpkg"
    WINDOW = tuple(ev["window"])
    SEVIRI_WINDOW = tuple(ev["seviri_window"])
    CERRA_WINDOW = SEVIRI_WINDOW     # day before ignition to last VIIRS activity
    S2_WINDOWS = dict(ev["s2_windows"])
    ERA5L_MONTHS = list(ev["era5land_months"])


set_event(load_config())


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines from the git-ignored .env into os.environ (no override)."""
    import os

    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def aoi_bbox(buffer_m: float = 5000) -> tuple[float, float, float, float]:
    """west, south, east, north (EPSG:4326) of the EFFIS burned area + buffer."""
    import geopandas as gpd

    if not EFFIS_FIRE.exists():
        print("[effis] needed for the AOI")
        fetch_effis()
    b = gpd.read_file(EFFIS_FIRE).to_crs(32635).buffer(buffer_m).to_crs(4326)
    w, s, e, n = b.total_bounds
    return tuple(round(float(v), 3) for v in (w, s, e, n))


def write_source(d: Path, **fields: str) -> None:
    fields.setdefault("accessed", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    fields.setdefault("command", "python scripts/fetch_data.py " + " ".join(sys.argv[1:]))
    lines = [f"# {d.name}", ""] + [f"- **{k}:** {v}" for k, v in fields.items()]
    (d / "SOURCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def download(url: str, out: Path, chunk: int = 1 << 20) -> Path:
    if out.exists() and out.stat().st_size > 0:
        print(f"  skip (exists) {out.relative_to(ROOT)}")
        return out
    tmp = out.with_suffix(out.suffix + ".part")
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        done = 0
        with open(tmp, "wb") as f:
            for c in r.iter_content(chunk):
                f.write(c)
                done += len(c)
                if total:
                    print(f"\r  {out.name}: {done / 1e6:7.1f} / {total / 1e6:.1f} MB", end="")
    print()
    tmp.replace(out)
    return out


# ------------------------------------------------------------------------- FIRMS
FIRMS_SOURCES = ("VIIRS_SNPP_SP", "VIIRS_NOAA20_SP")


def fetch_firms(bbox) -> None:
    import os

    key = os.environ.get("FIRMS_MAP_KEY", "")
    if not key:
        raise SystemExit("FIRMS_MAP_KEY is empty: put it in .env (FIRMS_MAP_KEY=...)")
    d = RAW / "firms"
    d.mkdir(parents=True, exist_ok=True)
    area = ",".join(map(str, bbox))
    start, end = dt.date.fromisoformat(WINDOW[0]), dt.date.fromisoformat(WINDOW[1])
    for src in FIRMS_SOURCES:
        day = start
        while day <= end:
            n = min(5, (end - day).days + 1)  # API allows 1-5 days per request
            url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{src}/{area}/{n}/{day}"
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            if not r.text.startswith("latitude"):
                raise SystemExit(f"FIRMS error for {src} {day}: {r.text[:200]}")
            out = d / f"{src}_{day}_{n}d.csv"
            out.write_text(r.text, encoding="utf-8")
            print(f"  firms {src} {day} +{n}d: {max(len(r.text.strip().splitlines()) - 1, 0)} detections")
            day += dt.timedelta(days=n)
    write_source(
        d,
        source="NASA FIRMS area API, VIIRS 375 m standard processing (" + ", ".join(FIRMS_SOURCES) + ")",
        url="https://firms.modaps.eosdis.nasa.gov/api/area/csv/<MAP_KEY>/<SOURCE>/" + area + "/<DAYS>/<DATE>",
        window=f"{WINDOW[0]} to {WINDOW[1]}",
        licence="NASA open data; cite FIRMS (https://earthdata.nasa.gov/firms)",
    )


# ------------------------------------------------------------- SEVIRI FRP (LSA SAF)
SEVIRI_URL = "https://datalsasaf.lsasvcs.ipma.pt/PRODUCTS/MSG/FRP-PIXEL/HDF5"
SEVIRI_DELAY_S = 2.0   # pause before every request: back-to-back downloads got the IP banned (CrowdSec, 2026-12-14)


def fetch_seviri(bbox) -> None:
    """15-min FRP-PIXEL ListProduct files (all fire pixels on the MSG disk, ~170 KB each)."""
    import os
    import re

    user, pw = os.environ.get("LSA_USER", ""), os.environ.get("LSA_PASSWORD", "")
    if not user or not pw:
        raise SystemExit("LSA_USER / LSA_PASSWORD are empty: put them in .env")
    d = RAW / "seviri"
    d.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.auth = (user, pw)
    day, end = dt.date.fromisoformat(SEVIRI_WINDOW[0]), dt.date.fromisoformat(SEVIRI_WINDOW[1])
    n_new = n_all = 0
    def get(url, timeout):
        time.sleep(SEVIRI_DELAY_S)
        r = s.get(url, timeout=timeout)
        if r.status_code in (403, 429):     # rate limit or ban: stop, never retry (retries extend a ban)
            raise SystemExit(f"LSA SAF answered {r.status_code} for {url}: stopped after {n_new} new files; "
                             "wait before trying again (files already downloaded are kept and skipped)")
        if r.status_code == 401:
            raise SystemExit("LSA SAF rejected the credentials (401): check LSA_USER / LSA_PASSWORD in .env")
        r.raise_for_status()
        return r

    while day <= end:
        url = f"{SEVIRI_URL}/{day:%Y/%m/%d}/"
        r = get(url, 60)
        names = sorted(set(re.findall(r"HDF5_LSASAF_MSG_FRP-PIXEL-ListProduct_MSG-Disk_\d{12}", r.text)))
        for name in names:
            out = d / name
            n_all += 1
            if out.exists() and out.stat().st_size > 0:
                continue
            f = get(url + name, 120)
            out.write_bytes(f.content)
            n_new += 1
        print(f"  seviri {day}: {len(names)} files")
        day += dt.timedelta(days=1)
    print(f"  seviri: {n_new} downloaded, {n_all} in window")
    write_source(
        d,
        source="EUMETSAT LSA SAF MSG FRP-PIXEL (LSA-502), ListProduct, MSG-Disk, 15 min",
        url=SEVIRI_URL + "/<YYYY>/<MM>/<DD>/",
        window=f"{SEVIRI_WINDOW[0]} to {SEVIRI_WINDOW[1]} (UTC days)",
        licence="CC BY 4.0, EUMETSAT LSA SAF; follow the attribution text in the LSA SAF data policy",
    )


# --------------------------------------------------------------- ERA5-Land (CDS)
ERA5L_VARS = ["2m_temperature", "2m_dewpoint_temperature", "10m_u_component_of_wind",
              "10m_v_component_of_wind", "total_precipitation", "surface_pressure"]
ERA5L_PAD = 0.2   # degrees around the AOI: the 0.1° grid needs a few points beyond the edge for interpolation


def _cds_client():
    import os

    import cdsapi

    url, key = os.environ.get("CDSAPI_URL", ""), os.environ.get("CDSAPI_KEY", "")
    if not key:
        raise SystemExit("CDSAPI_KEY is empty: put your CDS personal access token in .env")
    return cdsapi.Client(url=url or "https://cds.climate.copernicus.eu/api", key=key, quiet=True)


def _cds_jobs_client():
    """ecmwf-datastores client (the backend of cdsapi >= 0.7): needed to list and reuse submitted jobs."""
    import os

    from ecmwf.datastores import Client

    key = os.environ.get("CDSAPI_KEY", "")
    if not key:
        raise SystemExit("CDSAPI_KEY is empty: put your CDS personal access token in .env")
    return Client(url=os.environ.get("CDSAPI_URL") or "https://cds.climate.copernicus.eu/api", key=key)


def _cds_find_job(client, dataset: str, request: dict, limit: int = 50):
    """Most recent queued, running or successful job for the same dataset and request, or None."""
    def norm(r):
        return {k: sorted(v) if isinstance(v, list) else v for k, v in r.items()}
    for rid in client.get_jobs(limit=limit, sortby="-created").request_ids:
        remote = client.get_remote(rid)
        if (remote.collection_id == dataset and remote.status in ("accepted", "running", "successful")
                and norm(remote.request) == norm(request)):
            return remote
    return None


def fetch_era5land(bbox) -> None:
    """Hourly ERA5-Land, July-August 2021 (antecedent month for fuel moisture + the fire), NetCDF."""
    d = RAW / "era5land"
    d.mkdir(parents=True, exist_ok=True)
    w, s, e, n = bbox
    area = [round(n + ERA5L_PAD, 1), round(w - ERA5L_PAD, 1), round(s - ERA5L_PAD, 1), round(e + ERA5L_PAD, 1)]
    # One request per month: both months in one request exceed the CDS cost limit (403 "cost limits exceeded").
    client = None
    for month in ERA5L_MONTHS:
        out = d / f"era5land_2021-{month}.nc"
        request = {
            "variable": ERA5L_VARS,
            "year": "2021",
            "month": [month],
            "day": [f"{x:02d}" for x in range(1, 32)],
            "time": [f"{h:02d}:00" for h in range(24)],
            "data_format": "netcdf",
            "download_format": "unarchived",
            "area": area,   # N, W, S, E
        }
        if out.exists() and out.stat().st_size > 0:
            print(f"  skip (exists) {out.relative_to(ROOT)}")
        else:
            client = client or _cds_client()
            print(f"  era5land 2021-{month}: submitted, waiting in the CDS queue ...")
            try:
                client.retrieve("reanalysis-era5-land", request).download(str(out))
            except Exception as ex:  # most common: licence not accepted, or request too large
                raise SystemExit(f"CDS request failed: {ex}\n"
                                 "If it mentions licences/terms: open https://cds.climate.copernicus.eu/datasets/"
                                 "reanalysis-era5-land?tab=download, accept the licence at the bottom, rerun.")
        print(f"  era5land: {out.name} {out.stat().st_size / 1e6:.1f} MB, area N,W,S,E = {area}")
    write_source(d, source="Copernicus CDS reanalysis-era5-land, hourly, 0.1°", dataset="reanalysis-era5-land",
                 files=", ".join(f"era5land_2021-{m}.nc" for m in ERA5L_MONTHS) + " (one request per month)",
                 request=json.dumps(request | {"month": ERA5L_MONTHS, "day": "01-31", "time": "00-23h"}),
                 note="total_precipitation is accumulated from 00 UTC: difference consecutive hours",
                 licence="CC BY 4.0; cite Muñoz Sabater (2019), ERA5-Land hourly data, Copernicus C3S CDS, "
                         "doi:10.24381/cds.e2161bac")


# ------------------------------------------------------------------ CERRA (5.5 km regional reanalysis)
CERRA_VARS = ["2m_temperature", "2m_relative_humidity", "10m_wind_speed", "10m_wind_direction"]
CERRA_PAD = 0.1                # degrees around the AOI kept in the cropped table
CERRA_DATASET = "reanalysis-cerra-single-levels"


def _grib_crop(grib: Path, bbox, pad: float) -> "pd.DataFrame":
    """Cells of every GRIB message inside bbox + pad, as a long table (CERRA is on a Lambert grid: crop by lat/lon)."""
    import eccodes
    import numpy as np
    import pandas as pd

    w, s, e, n = bbox
    rows, sel = [], None
    with open(grib, "rb") as f:
        while (gid := eccodes.codes_grib_new_from_file(f)) is not None:
            try:
                if sel is None:
                    lat = eccodes.codes_get_array(gid, "latitudes")
                    lon = eccodes.codes_get_array(gid, "longitudes")
                    lon = np.where(lon > 180, lon - 360, lon)
                    sel = np.flatnonzero((lat > s - pad) & (lat < n + pad) & (lon > w - pad) & (lon < e + pad))
                    nx = eccodes.codes_get(gid, "Nx")
                vals = eccodes.codes_get_values(gid)[sel]
                t = pd.Timestamp(f"{eccodes.codes_get(gid, 'validityDate')}"
                                 f"{eccodes.codes_get(gid, 'validityTime'):04d}", tz="UTC")
                rows.append(pd.DataFrame({"time_utc": t, "var": eccodes.codes_get(gid, "shortName"),
                                          "iy": sel // nx, "ix": sel % nx,
                                          "lat": lat[sel].round(4), "lon": lon[sel].round(4), "value": vals}))
            finally:
                eccodes.codes_release(gid)
    return pd.concat(rows, ignore_index=True)


def fetch_cerra(bbox) -> None:
    """CERRA 3-hourly analysis over the fire window (GRIB, full domain), cropped to the AOI as CSV."""
    d = RAW / "cerra"
    d.mkdir(parents=True, exist_ok=True)
    days = pd_date_range(*CERRA_WINDOW)
    # CERRA has no area subsetting on the CDS: each file holds the whole European domain (1069 x 1069).
    # One request per month, because month x day is a cross product.
    # All months are submitted first so they wait in the queue in parallel. A matching job that is already
    # queued or finished on the CDS is reused, so rerunning after an interruption does not queue a new request.
    jobs, client = [], None
    for month in sorted({x[5:7] for x in days}):
        mdays = [x[8:10] for x in days if x[5:7] == month]
        out = d / f"cerra_2021-{month}-{mdays[0]}_{mdays[-1]}.grib"
        request = {
            "variable": CERRA_VARS,
            "level_type": "surface_or_atmosphere",
            "data_type": ["reanalysis"],
            "product_type": "analysis",
            "year": ["2021"],
            "month": [month],
            "day": mdays,
            "time": [f"{h:02d}:00" for h in range(0, 24, 3)],
            "data_format": "grib",
        }
        remote = None
        if out.exists() and out.stat().st_size > 0:
            print(f"  skip (exists) {out.relative_to(ROOT)}")
        else:
            client = client or _cds_jobs_client()
            remote = _cds_find_job(client, CERRA_DATASET, request)
            if remote is not None:
                print(f"  cerra 2021-{month}: reusing CDS job {remote.request_id} ({remote.status})")
            else:
                try:
                    remote = client.submit(CERRA_DATASET, request)
                except Exception as ex:
                    raise SystemExit(f"CDS request failed: {ex}\n"
                                     "If it mentions licences/terms: open https://cds.climate.copernicus.eu/datasets/"
                                     f"{CERRA_DATASET}?tab=download, accept the licence at the bottom, rerun.")
                print(f"  cerra 2021-{month}: submitted CDS job {remote.request_id}")
        jobs.append((out, remote))
    for out, remote in jobs:
        if remote is not None:
            print(f"  cerra: waiting for {remote.request_id} -> {out.name} (full domain) ...")
            remote.download(str(out))
        print(f"  cerra: {out.name} {out.stat().st_size / 1e6:.0f} MB")
    files = [out for out, _ in jobs]
    import pandas as pd

    tab = pd.concat([_grib_crop(f, bbox, CERRA_PAD) for f in files], ignore_index=True)
    csv = d / "cerra_aoi.csv"
    tab.to_csv(csv, index=False)
    print(f"  cerra: {csv.name}: {tab['var'].nunique()} variables, {tab.time_utc.nunique()} times, "
          f"{tab.groupby(['iy', 'ix']).ngroups} cells")
    write_source(d, source="Copernicus CDS reanalysis-cerra-single-levels, analysis, 3-hourly, 5.5 km Lambert grid",
                 dataset="reanalysis-cerra-single-levels", files=f"{', '.join(f.name for f in files)} (full domain), cerra_aoi.csv (AOI + "
                 f"{CERRA_PAD}°, long table: time_utc, var, iy, ix, lat, lon, value)",
                 request=json.dumps(request | {"month": "per file", "day": "per file"}),
                 note="10m_wind_direction is the direction the wind blows from (meteorological)",
                 licence="CC BY 4.0; cite Schimanke et al. (2021), CERRA sub-daily regional reanalysis data for "
                         "Europe on single levels, Copernicus C3S CDS, doi:10.24381/cds.622a565a")


def pd_date_range(start: str, end: str) -> list[str]:
    import pandas as pd

    return [x.strftime("%Y-%m-%d") for x in pd.date_range(start, end)]


# ------------------------------------------------------------------ ESA WorldCover
WC_URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/map/ESA_WorldCover_10m_2020_v100_{tile}_Map.tif"
WC_CLASSES = {10: "tree cover", 20: "shrubland", 30: "grassland", 40: "cropland", 50: "built-up",
              60: "bare / sparse vegetation", 70: "snow and ice", 80: "permanent water bodies",
              90: "herbaceous wetland", 95: "mangroves", 100: "moss and lichen"}


def fetch_worldcover(bbox, pad: float = 0.01) -> None:
    """ESA WorldCover 2020 v100 (10 m, pre-fire), windowed read of the AOI from the public COG tiles."""
    import rasterio
    from rasterio.windows import from_bounds

    d = RAW / "worldcover"
    d.mkdir(parents=True, exist_ok=True)
    w, s, e, n = bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad
    lat0, lon0 = int(np.floor(s / 3) * 3), int(np.floor(w / 3) * 3)
    if int(np.floor(n / 3) * 3) != lat0 or int(np.floor(e / 3) * 3) != lon0:
        raise SystemExit("AOI spans several WorldCover tiles: extend fetch_worldcover to mosaic them")
    tile = f"N{lat0:02d}E{lon0:03d}"
    url = WC_URL.format(tile=tile)
    out = d / f"worldcover_2020_v100_{tile}_aoi.tif"
    with rasterio.open(url) as src:
        win = from_bounds(w, s, e, n, src.transform).round_offsets().round_lengths()
        arr = src.read(1, window=win)
        prof = src.profile | {"height": arr.shape[0], "width": arr.shape[1],
                              "transform": src.window_transform(win), "compress": "deflate"}
        try:
            cmap = src.colormap(1)
        except ValueError:
            cmap = None
    with rasterio.open(out, "w", **prof) as dst:
        dst.write(arr, 1)
        if cmap:
            dst.write_colormap(1, cmap)
    vals, cnt = np.unique(arr, return_counts=True)
    print(f"  worldcover: {out.name} {arr.shape}, EPSG:4326, 10 m")
    for v, c in zip(vals, cnt):
        print(f"    {v:3d} {WC_CLASSES.get(int(v), '?'):26s} {100 * c / arr.size:5.1f} %")
    write_source(d, source="ESA WorldCover 10 m 2020 v100 (public AWS bucket esa-worldcover), AOI window",
                 url=url, aoi_bounds=f"{w:.3f},{s:.3f},{e:.3f},{n:.3f}",
                 classes="; ".join(f"{k} {v}" for k, v in WC_CLASSES.items()),
                 licence="CC BY 4.0; cite Zanaga, D. et al. (2021) ESA WorldCover 10 m 2020 v100, doi:10.5281/zenodo.5571936")


# --------------------------------------------------------------------------- DEM
def fetch_dem(bbox) -> None:
    d = RAW / "dem"
    d.mkdir(parents=True, exist_ok=True)
    w, s, e, n = bbox
    tiles = []
    for lat in range(int(np.floor(s)), int(np.floor(n)) + 1):
        for lon in range(int(np.floor(w)), int(np.floor(e)) + 1):
            t = f"Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM"
            download(f"https://copernicus-dem-30m.s3.amazonaws.com/{t}/{t}.tif", d / f"{t}.tif")
            tiles.append(t)
    write_source(
        d,
        source="Copernicus DEM GLO-30 (public AWS bucket copernicus-dem-30m, HTTPS)",
        tiles=", ".join(tiles),
        licence="Copernicus DEM licence (free, attribution: © DLR e.V. 2010-2014 and © Airbus 2014-2018, provided under COPERNICUS by the EU and ESA)",
    )


# ------------------------------------------------------------------- Open-Meteo
def fetch_openmeteo(bbox) -> None:
    d = RAW / "openmeteo"
    d.mkdir(parents=True, exist_ok=True)
    w, s, e, n = bbox
    lat, lon = round((s + n) / 2, 3), round((w + e) / 2, 3)
    url = (
        "https://archive-api.open-meteo.com/v1/archive"
        f"?latitude={lat}&longitude={lon}&start_date={WINDOW[0]}&end_date={WINDOW[1]}"
        "&hourly=temperature_2m,relative_humidity_2m,dew_point_2m,wind_speed_10m,"
        "wind_direction_10m,wind_gusts_10m,precipitation,soil_moisture_0_to_7cm"
        "&wind_speed_unit=ms&timezone=GMT"
    )
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    js = r.json()
    (d / f"{NAME}.json").write_text(json.dumps(js), encoding="utf-8")
    print(f"  openmeteo: {len(js['hourly']['time'])} hourly rows at ({lat}, {lon})")
    write_source(d, source="Open-Meteo historical weather API (ERA5/ERA5-Land based)", url=url,
                 licence="CC BY 4.0, non-commercial free tier; cite Open-Meteo and Copernicus")


# ------------------------------------------------------------------------ EFFIS
def fetch_effis(bbox=None) -> None:
    """EFFIS layer (shared, data/raw/effis/); the fire's polygon by id (AOI source) and all EFFIS polygons in
    the AOI, in <paths.raw>/effis/."""
    d = RAW / "effis"
    d.mkdir(parents=True, exist_ok=True)
    EFFIS_LAYER.mkdir(parents=True, exist_ok=True)
    url = "https://forest-fire.emergency.copernicus.eu/downloads/data.request.form/effis_layer.zip"
    shp = EFFIS_LAYER / "effis_layer" / "modis.ba.poly.shp"
    z = EFFIS_LAYER / "effis_layer.zip"
    if not shp.exists():
        z = download(url, z)
    write_source(d, source="EFFIS burnt areas database (whole layer, kept in data/raw/effis/)", url=url,
                 licence="CC BY 4.0, © European Union, 1995-2025")
    import zipfile

    import geopandas as gpd
    from shapely.geometry import box

    # The zip holds effis_layer/modis.ba.poly.shp (+ readme.txt). Extract it once: GDAL's /vsizip
    # fails on this repo path (non-ASCII "Masaüstü"), plain files work.
    if not shp.exists():
        zipfile.ZipFile(z).extractall(EFFIS_LAYER)
    if EFFIS_ID is None:
        raise SystemExit("event.effis_id is not set in the config: find the fire's polygon in "
                         f"{shp.relative_to(ROOT)} (id, FIREDATE, AREA_HA) and set it")
    m = gpd.read_file(shp, where=f"id = '{EFFIS_ID}'")
    if len(m) != 1:
        raise SystemExit(f"EFFIS id {EFFIS_ID}: expected 1 polygon, found {len(m)}")
    fd = str(m["FIREDATE"].iloc[0])[:10]
    if not WINDOW[0] <= fd <= WINDOW[1]:
        raise SystemExit(f"EFFIS id {EFFIS_ID}: FIREDATE {fd} outside {WINDOW} (layer changed?)")
    m.to_file(EFFIS_FIRE, driver="GPKG")
    for _, r in m.iterrows():
        print(f"  effis {NAME}: id {r['id']}, {r['FIREDATE']} -> {r['FINALDATE']}, {r['AREA_HA']} ha")
    if bbox is None:
        bbox = aoi_bbox()
    g = gpd.read_file(shp, bbox=gpd.GeoSeries([box(*bbox)], crs=4326))
    out = d / f"effis_{NAME}_aoi.gpkg"
    g.to_file(out, driver="GPKG")
    print(f"  effis: {len(g)} polygons in AOI -> {out.name}")


# -------------------------------------------------------------- Global Fire Atlas
def fetch_gfa(bbox, year: int = 2021) -> None:
    import zipfile

    import rasterio
    from rasterio.mask import mask
    from rasterio.warp import transform_geom
    from shapely.geometry import box, mapping

    d = RAW / "gfa"
    d.mkdir(parents=True, exist_ok=True)
    url = "https://zenodo.org/records/14065246/files/GeoTIFF_day_of_burn.zip?download=1"
    z = download(url, d / "GeoTIFF_day_of_burn.zip")
    with zipfile.ZipFile(z) as zf:
        name = next(n for n in zf.namelist() if n.endswith(f"_day_of_burn_{year}.tif"))
        tif = d / Path(name).name
        if not tif.exists():
            tif.write_bytes(zf.read(name))
    out = d / f"gfa_day_of_burn_{year}_aoi.tif"
    with rasterio.open(tif) as src:
        geom = transform_geom("EPSG:4326", src.crs, mapping(box(*bbox)))
        arr, tr = mask(src, [geom], crop=True)
        prof = src.profile | {"height": arr.shape[1], "width": arr.shape[2], "transform": tr,
                              "compress": "deflate"}
    with rasterio.open(out, "w", **prof) as dst:
        dst.write(arr)
    vals = arr[(arr > 0) & (arr < 367)] if arr.dtype.kind in "iu" else arr[arr > 0]
    print(f"  gfa: {out.name} {arr.shape[1:]}; burned pixels {vals.size}, "
          f"day-of-year range {vals.min() if vals.size else '-'}–{vals.max() if vals.size else '-'}")
    write_source(d, source="Global Fire Atlas, updated (Zenodo 14065246), day-of-burn rasters",
                 url=url, files=f"{tif.name} (global), {out.name} (AOI crop, MODIS sinusoidal 500 m)",
                 note="SHP_perimeters.zip (2.9 GB) not downloaded", licence="CC BY 4.0")


# ---------------------------------------------------------------- Sentinel-2 L2A
S2_BANDS = ("nir08", "swir16", "swir22", "scl")
STAC = "https://earth-search.aws.element84.com/v1/search"


def _s2_search(bbox, window) -> list[dict]:
    body = {"collections": ["sentinel-2-l2a"], "bbox": list(bbox), "datetime": window,
            "query": {"eo:cloud_cover": {"lt": 20}}, "limit": 200}
    r = requests.post(STAC, json=body, timeout=60)
    r.raise_for_status()
    return r.json()["features"]


def _s2_grid(bbox, res=20.0):
    from rasterio.transform import from_origin
    from rasterio.warp import transform_bounds

    x0, y0, x1, y1 = transform_bounds("EPSG:4326", UTM, *bbox)
    x0, y0 = np.floor(x0 / res) * res, np.floor(y0 / res) * res
    x1, y1 = np.ceil(x1 / res) * res, np.ceil(y1 / res) * res
    return from_origin(x0, y1, res, res), int((x1 - x0) / res), int((y1 - y0) / res)


S2_MIN_CLEAR = 0.97
S2_CLEAR_SCL = (2, 4, 5, 6, 11)  # dark area (burn scars land here), vegetation, bare soil, water, snow


def _s2_clear_fraction(items: list[dict], bbox, res: float = 200.0) -> float:
    """Fraction of the AOI grid covered by clear SCL pixels from any of the items (coarse grid)."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    transform, W, H = _s2_grid(bbox, res)
    scl = np.zeros((H, W), dtype="uint8")
    for it in items:
        with rasterio.open(it["assets"]["scl"]["href"]) as src, WarpedVRT(
            src, crs=UTM, transform=transform, width=W, height=H,
            resampling=Resampling.nearest, nodata=0
        ) as vrt:
            a = vrt.read(1)
        fill = (scl == 0) & (a != 0)
        scl[fill] = a[fill]
    return float(np.isin(scl, S2_CLEAR_SCL).mean())


def fetch_s2(bbox) -> None:
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    d = RAW / "s2"
    d.mkdir(parents=True, exist_ok=True)
    transform, W, H = _s2_grid(bbox)
    chosen = {}
    for label, window in S2_WINDOWS.items():
        # Earth Search holds several processing versions per tile/date (S2B_35SNA_20210726_0_L2A,
        # ..._1_L2A); keep only the newest one so tiles are not mixed across processing baselines.
        newest: dict[str, dict] = {}
        for it in _s2_search(bbox, window):
            key, ver = it["id"].rsplit("_", 2)[0], int(it["id"].rsplit("_", 2)[1])
            if key not in newest or ver > int(newest[key]["id"].rsplit("_", 2)[1]):
                newest[key] = it
        items = list(newest.values())
        by_date: dict[str, list[dict]] = {}
        for it in items:
            by_date.setdefault(it["properties"]["datetime"][:10], []).append(it)
        # pre: latest usable date; post: earliest usable date. Tile cloud cover is not enough:
        # the AOI sits at a swath edge on some orbits, so measure clear coverage of the AOI itself.
        date, best = None, -1.0
        for x in sorted(by_date, reverse=(label == "pre")):
            frac = _s2_clear_fraction(by_date[x], bbox)
            print(f"  s2 {label} candidate {x}: clear AOI fraction {frac:.3f}")
            if frac > best:
                date, best = x, frac
            if frac >= S2_MIN_CLEAR:
                break
        if date is None:
            print(f"  s2 {label}: no scenes in {window}")
            continue
        chosen[label] = (date, [i["id"] for i in by_date[date]], best)
        out = d / f"s2_{label}_{date}.tif"
        print(f"  s2 {label}: {date}, {len(by_date[date])} tile(s), clear fraction {best:.3f}")
        if out.exists():
            continue
        # Fill pixel by pixel from one item at a time (all bands from the same item).
        stack = np.zeros((len(S2_BANDS), H, W), dtype="uint16")
        for it in by_date[date]:
            arrs = []
            for band in S2_BANDS:
                rs = Resampling.nearest if band == "scl" else Resampling.bilinear
                with rasterio.open(it["assets"][band]["href"]) as src, WarpedVRT(
                    src, crs=UTM, transform=transform, width=W, height=H, resampling=rs, nodata=0
                ) as vrt:
                    arrs.append(vrt.read(1))
            arrs = np.stack(arrs)
            fill = (stack[-1] == 0) & (arrs[-1] != 0)
            stack[:, fill] = arrs[:, fill]
            print(f"    {it['id']} (boa_offset_applied={it['properties'].get('earthsearch:boa_offset_applied')})")
        with rasterio.open(out, "w", driver="GTiff", width=W, height=H, count=len(S2_BANDS),
                           dtype="uint16", crs=UTM, transform=transform, nodata=0,
                           compress="deflate", tiled=True) as dst:
            dst.write(stack)
            dst.descriptions = S2_BANDS
    write_source(
        d,
        source="Sentinel-2 L2A via Element84 Earth Search STAC (sentinel-2-l2a), clipped to AOI, 20 m, " + UTM,
        bands=", ".join(S2_BANDS) + " (uint16 DN, reflectance = DN/10000; scl = scene class)",
        scenes="; ".join(f"{k}: {v[0]} {v[1]} (clear AOI fraction {v[2]:.3f})" for k, v in chosen.items()),
        aoi=",".join(map(str, bbox)),
        licence="Copernicus Sentinel data 2021, free and open (Sentinel data legal notice)",
    )


SOURCES = {"worldcover": fetch_worldcover, "firms": fetch_firms, "seviri": fetch_seviri, "era5land": fetch_era5land, "cerra": fetch_cerra, "dem": fetch_dem, "openmeteo": fetch_openmeteo, "s2": fetch_s2,
           "effis": fetch_effis, "gfa": fetch_gfa}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sources", nargs="+", choices=[*SOURCES, "all"])
    p.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="fire config (default: Marmaris 2021)")
    args = p.parse_args()
    set_event(load_config(args.config))
    load_env()
    bbox = aoi_bbox()
    print(f"AOI (burned area + 5 km): {bbox}")
    for name in SOURCES if "all" in args.sources else args.sources:
        print(f"[{name}]")
        SOURCES[name](bbox)


if __name__ == "__main__":
    main()
