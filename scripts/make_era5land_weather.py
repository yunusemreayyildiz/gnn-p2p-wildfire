#!/usr/bin/env python3
"""ERA5-Land hourly weather for the Marmaris fire (data-sources.md, 4.3; fire-model-roadmap.md, phase 2).

Reads the monthly NetCDF files from `fetch_data.py era5land` and derives the fire-model inputs:
  t2m_c, d2m_c   2 m temperature and dewpoint (°C)
  rh_pct         relative humidity (%), Magnus formula (Alduchov & Eskridge 1996) from t2m and d2m
  ws10_ms        10 m wind speed (m/s)
  wd10_deg       10 m wind direction, meteorological: the direction the wind blows FROM (0 = N, 90 = E)
  precip_mm      hourly precipitation (mm), de-accumulated (tp is accumulated from 00 UTC; the 00 UTC value
                 holds the previous day's 24 h total)
  sp_hpa         surface pressure (hPa)
Sea cells are NaN (ERA5-Land is land-only).

Outputs (data/processed/era5land/):
  weather_grid.nc     derived variables on the 0.1° grid, every hour of the files
  ignition_point.csv  hourly series at the land cell nearest to ignition.point, with t_s = seconds from t0
Prints the conditions at t0 (linear interpolation in time; wind interpolated as u/v components).

Times are UTC; t_s uses ignition.t0_utc in config.yaml (provisional) or --t0; --t0 none skips t_s.

Usage: python scripts/make_era5land_weather.py
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent


def relative_humidity(t_c, td_c):
    """Relative humidity (%) from temperature and dewpoint (°C), Magnus formula, clipped to 0-100."""
    def es(t):
        return 6.1094 * np.exp(17.625 * t / (t + 243.04))
    return np.clip(100.0 * es(td_c) / es(t_c), 0.0, 100.0)


def wind_speed_dir(u, v):
    """Speed (m/s) and meteorological direction (degrees the wind blows FROM, 0-360) of u/v components."""
    speed = np.hypot(u, v)
    direction = np.mod(np.degrees(np.arctan2(-u, -v)), 360.0)
    return speed, direction


def deaccumulate(acc, hours):
    """Hourly amounts from ERA5-Land accumulations (accumulated from 00 UTC, reset after the 00 UTC step).

    acc: array with time on axis 0 (hourly, consecutive); hours: UTC hour of each step.
    01 UTC -> the value itself; any other hour -> difference to the previous step. The first step has no
    previous value and is NaN unless it is 01 UTC. Small negative differences (packing noise) become 0.
    """
    acc = np.asarray(acc, dtype="f8")
    hours = np.asarray(hours)
    out = np.full_like(acc, np.nan)
    out[1:] = acc[1:] - acc[:-1]
    first_hour = hours == 1
    out[first_hour] = acc[first_hour]
    return np.where(out < 0, 0.0, out)


def nearest_land_cell(lats, lons, land, lat, lon) -> tuple[int, int]:
    """Indices (i, j) of the land cell closest to (lat, lon); distance on a local equirectangular plane."""
    la, lo = np.meshgrid(lats, lons, indexing="ij")
    d2 = (la - lat) ** 2 + ((lo - lon) * np.cos(np.radians(lat))) ** 2
    d2 = np.where(land, d2, np.inf)
    if not np.isfinite(d2).any():
        raise ValueError("no land cell in the grid")
    i, j = np.unravel_index(np.argmin(d2), d2.shape)
    return int(i), int(j)


def load(files: list[Path]):
    """Raw monthly files -> one dataset with the derived variables (time coordinate: valid_time, UTC)."""
    import xarray as xr

    raw = xr.concat([xr.open_dataset(f, engine="h5netcdf") for f in files], dim="valid_time")
    raw = raw.sortby("valid_time").drop_vars(["number", "expver"], errors="ignore")
    step = np.diff(raw.valid_time.values).astype("timedelta64[s]").astype(int)
    if (step != 3600).any():
        raise SystemExit(f"time steps are not all 1 h: {sorted(set(step))} s")

    hours = raw.valid_time.dt.hour.values
    t_c, td_c = raw.t2m - 273.15, raw.d2m - 273.15
    ws, wd = wind_speed_dir(raw.u10, raw.v10)
    precip = deaccumulate(raw.tp.values, hours) * 1000.0
    land = raw.t2m.notnull().all("valid_time")

    out = xr.Dataset(
        {
            "t2m_c": t_c.assign_attrs(units="degC", long_name="2 m temperature"),
            "d2m_c": td_c.assign_attrs(units="degC", long_name="2 m dewpoint temperature"),
            "rh_pct": xr.apply_ufunc(relative_humidity, t_c, td_c)
                        .assign_attrs(units="%", long_name="relative humidity (Magnus)"),
            "u10": raw.u10.assign_attrs(units="m s-1"),
            "v10": raw.v10.assign_attrs(units="m s-1"),
            "ws10_ms": ws.assign_attrs(units="m s-1", long_name="10 m wind speed"),
            "wd10_deg": wd.assign_attrs(units="degree", long_name="10 m wind direction (from, 0 = N)"),
            "precip_mm": (raw.tp.dims, precip, {"units": "mm", "long_name": "hourly precipitation"}),
            "sp_hpa": (raw.sp / 100.0).assign_attrs(units="hPa", long_name="surface pressure"),
        },
        coords=raw.coords,
    )
    # derived values on sea cells are NaN like the inputs (wind/precip would otherwise be 0 or NaN-propagated)
    out = out.where(land)
    out["land"] = land.assign_attrs(long_name="ERA5-Land land cell (data present at every step)")
    out.attrs = {"source": "Copernicus CDS reanalysis-era5-land, hourly, 0.1°",
                 "licence": "CC BY 4.0; Muñoz Sabater (2019), doi:10.24381/cds.e2161bac",
                 "created_by": "scripts/make_era5land_weather.py"}
    return out


def at_time(point: pd.DataFrame, t: pd.Timestamp) -> pd.Series:
    """Linear interpolation of the point series at time t; wind via u/v, then speed/direction recomputed."""
    cols = ["t2m_c", "d2m_c", "rh_pct", "u10", "v10", "sp_hpa"]
    idx = point.index.union([t])
    s = point[cols].reindex(idx).interpolate("time").loc[t]
    s["rh_pct"] = relative_humidity(s["t2m_c"], s["d2m_c"])
    s["ws10_ms"], s["wd10_deg"] = wind_speed_dir(s["u10"], s["v10"])
    return s


def main() -> None:
    import sys
    sys.path.insert(0, str(ROOT))
    from fire_model.config import load_config, processed_dir, raw_dir

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="fire config (default: Marmaris)")
    ap.add_argument("--src", type=Path, help="default: <paths.raw>/era5land")
    ap.add_argument("--out", type=Path, help="default: <paths.processed>/era5land")
    ap.add_argument("--t0", help="ignition time (UTC, ISO 8601) (default: ignition.t0_utc in --config; 'none' to skip)")
    a = ap.parse_args()

    cfg = load_config(a.config)
    a.src = a.src or raw_dir(cfg, "era5land")
    a.out = a.out or processed_dir(cfg, "era5land")
    ign = cfg.get("ignition") or {}
    if a.t0 is None:
        a.t0 = ign.get("t0_utc")
    elif a.t0.lower() == "none":
        a.t0 = None
    t0 = None
    if a.t0:
        ts = pd.Timestamp(a.t0)
        t0 = (ts.tz_convert("UTC") if ts.tzinfo else ts.tz_localize("UTC")).tz_localize(None)
    pt = ign.get("point") or {}
    if "lat" not in pt or "lon" not in pt:
        raise SystemExit("ignition.point.lat / lon missing in config.yaml")

    files = sorted(a.src.glob("era5land_*.nc"))
    if not files:
        raise SystemExit("run `python scripts/fetch_data.py era5land` first")
    ds = load(files)

    i, j = nearest_land_cell(ds.latitude.values, ds.longitude.values, ds.land.values, pt["lat"], pt["lon"])
    cell_lat, cell_lon = float(ds.latitude[i]), float(ds.longitude[j])
    cols = ["t2m_c", "d2m_c", "rh_pct", "ws10_ms", "wd10_deg", "u10", "v10", "precip_mm", "sp_hpa"]
    point = ds[cols].isel(latitude=i, longitude=j).to_dataframe()[cols]
    point.index.name = "t_utc"

    a.out.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(a.out / "weather_grid.nc", engine="h5netcdf")
    csv = point.round(3)
    if t0 is not None:
        csv.insert(0, "t_s", (point.index - t0).total_seconds())
    csv.to_csv(a.out / "ignition_point.csv")

    km = np.hypot((cell_lat - pt["lat"]) * 111.2, (cell_lon - pt["lon"]) * 111.2 * np.cos(np.radians(pt["lat"])))
    print(f"{len(files)} files, {ds.sizes['valid_time']} hours "
          f"({point.index[0]:%Y-%m-%d %H:%M} to {point.index[-1]:%Y-%m-%d %H:%M} UTC), "
          f"{int(ds.land.sum())} of {ds.land.size} cells land")
    print(f"ignition point {pt['lat']:.4f} N {pt['lon']:.4f} E -> land cell {cell_lat:.1f} N {cell_lon:.1f} E ({km:.1f} km)")
    if t0 is not None:
        if not point.index[0] <= t0 <= point.index[-1]:
            raise SystemExit(f"t0 {t0} is outside the ERA5-Land period")
        s = at_time(point, t0)
        print(f"at t0 = {t0:%Y-%m-%d %H:%M} UTC ({ign.get('status', 'status unknown')}): "
              f"{s.t2m_c:.1f} °C, RH {s.rh_pct:.0f} %, wind {s.ws10_ms:.1f} m/s from {s.wd10_deg:.0f}°")
        day0 = t0.floor("D")
        win = point[(point.index >= day0 - pd.Timedelta(days=1)) & (point.index < day0 + pd.Timedelta(days=9))]
        win = win.astype("f8")
        daily = win.groupby(win.index.date).agg(
            t_max_c=("t2m_c", "max"), rh_min_pct=("rh_pct", "min"), ws_max_ms=("ws10_ms", "max"),
            precip_mm=("precip_mm", "sum"))
        print(daily.round(1).to_string())
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
