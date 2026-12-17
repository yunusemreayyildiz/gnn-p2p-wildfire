"""Fire-model inputs on the common grid of config.yaml (fire-model-roadmap.md, phase 2).

  Grid             config.yaml `grid`: EPSG:32635, 30 m, upper-left origin, north-up
  Terrain          Copernicus DEM GLO-30 tiles -> elevation (bilinear), slope and aspect (Horn 1981)
  Fuel             ESA WorldCover 2020 (10 m) -> majority class per 30 m cell -> Scott & Burgan code via a
                   lookup table (fire_model/fuel_lookup_worldcover.csv). Codes not in fuel_models.yaml
                   (e.g. NB) do not burn. buffer_mask grows a cell mask by a distance, e.g. the reference
                   burned area for the reconstruction end rule (scripts/run_fire_model.py).
  Wind             ERA5-Land 10 m wind at the ignition point and time (data/processed/era5land/
                   ignition_point.csv from make_era5land_weather.py), u/v interpolated linearly in time;
                   midflame wind = wind adjustment factor * 10 m wind.

Raster I/O needs rasterio (requirements-data.txt); slope/aspect and the lookup are pure numpy.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------- grid
@dataclass(frozen=True)
class Grid:
    crs: str
    cell_size_m: float
    origin_x: float          # upper-left corner
    origin_y: float
    nrows: int
    ncols: int

    @classmethod
    def from_config(cls, cfg: dict) -> "Grid":
        g = cfg["grid"]
        return cls(g["crs"], float(g["cell_size_m"]), float(g["origin_x"]), float(g["origin_y"]),
                   int(g["nrows"]), int(g["ncols"]))

    @property
    def shape(self) -> tuple[int, int]:
        return self.nrows, self.ncols

    @property
    def transform(self):
        from rasterio.transform import from_origin
        return from_origin(self.origin_x, self.origin_y, self.cell_size_m, self.cell_size_m)

    def cell_of(self, x: float, y: float) -> tuple[int, int]:
        return int(np.floor((self.origin_y - y) / self.cell_size_m)), int(np.floor((x - self.origin_x) / self.cell_size_m))

    def centres(self) -> tuple[np.ndarray, np.ndarray]:
        """x (ncols,) and y (nrows,) of cell centres."""
        x = self.origin_x + (np.arange(self.ncols) + 0.5) * self.cell_size_m
        y = self.origin_y - (np.arange(self.nrows) + 0.5) * self.cell_size_m
        return x, y


def warp_to_grid(paths, grid: Grid, resampling: str, dtype="float32", nodata=np.nan) -> np.ndarray:
    """Reproject one or more rasters (e.g. DEM tiles) onto the grid; later files fill gaps left by earlier ones."""
    import rasterio
    from rasterio.warp import Resampling, reproject

    out = np.full(grid.shape, nodata, dtype=dtype)
    filled = np.zeros(grid.shape, dtype=bool)
    for p in paths:
        with rasterio.open(p) as src:
            dst = np.full(grid.shape, nodata, dtype=dtype)
            reproject(rasterio.band(src, 1), dst, dst_transform=grid.transform, dst_crs=grid.crs,
                      dst_nodata=nodata, resampling=getattr(Resampling, resampling))
        valid = ~np.isnan(dst) if np.issubdtype(np.dtype(dtype), np.floating) else dst != nodata
        take = valid & ~filled
        out[take] = dst[take]
        filled |= valid
    return out


# --------------------------------------------------------------------------- terrain
def slope_aspect(elevation_m: np.ndarray, cell_size_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Slope (degrees) and aspect (azimuth the slope faces, i.e. downslope, degrees clockwise from north).

    Horn (1981) 3 x 3 gradient on a north-up grid (row 0 = north); edges use the nearest values.
    Aspect is 0 where the ground is flat. NaN elevations propagate.
    """
    z = np.pad(np.asarray(elevation_m, dtype=float), 1, mode="edge")
    a, b, c = z[:-2, :-2], z[:-2, 1:-1], z[:-2, 2:]
    d, f = z[1:-1, :-2], z[1:-1, 2:]
    g, h, i = z[2:, :-2], z[2:, 1:-1], z[2:, 2:]
    dz_east = ((c + 2 * f + i) - (a + 2 * d + g)) / (8 * cell_size_m)
    dz_north = ((a + 2 * b + c) - (g + 2 * h + i)) / (8 * cell_size_m)
    slope = np.degrees(np.arctan(np.hypot(dz_east, dz_north)))
    aspect = np.degrees(np.arctan2(-dz_east, -dz_north)) % 360.0     # direction of steepest descent
    aspect = np.where(np.hypot(dz_east, dz_north) > 0, aspect, 0.0)
    return slope, aspect


# --------------------------------------------------------------------------- fuel
def read_fuel_lookup(path: Path) -> dict[int, str]:
    """class -> fuel code from a CSV with columns class, label, fuel_code (comment lines start with #)."""
    with open(path, encoding="utf-8") as fh:
        rows = csv.DictReader(line for line in fh if not line.lstrip().startswith("#"))
        return {int(r["class"]): r["fuel_code"].strip() for r in rows}


def map_fuel(classes: np.ndarray, lookup: dict[int, str], default: str = "NB") -> np.ndarray:
    """Array of fuel codes for an array of land-cover classes; unknown classes get `default`."""
    classes = np.asarray(classes)
    out = np.full(classes.shape, default, dtype="<U8")
    for k, code in lookup.items():
        out[classes == k] = code
    return out


def buffer_mask(mask: np.ndarray, buffer_m: float, cell_size_m: float) -> np.ndarray:
    """`mask` grown by `buffer_m`: a cell is in the result if its centre lies within buffer_m of the centre of a
    cell in `mask` (disc dilation). buffer_m = 0 returns a copy; buffer_m < 0 is an error."""
    if not buffer_m >= 0:
        raise ValueError(f"buffer_m must be >= 0, got {buffer_m}")
    mask = np.asarray(mask, dtype=bool)
    r = int(np.floor(buffer_m / cell_size_m))
    out = mask.copy()
    nr, nc = mask.shape
    for di in range(-r, r + 1):
        for dj in range(-r, r + 1):
            if (di == 0 and dj == 0) or (di * di + dj * dj) * cell_size_m ** 2 > buffer_m ** 2:
                continue
            src = mask[max(0, -di):nr - max(0, di), max(0, -dj):nc - max(0, dj)]
            out[max(0, di):nr - max(0, -di), max(0, dj):nc - max(0, -dj)] |= src
    return out


def majority_to_grid(path: Path, grid: Grid, nodata: int = 0) -> np.ndarray:
    """Categorical raster (e.g. WorldCover 10 m) onto the grid by majority (mode) resampling."""
    return warp_to_grid([path], grid, "mode", dtype="uint8", nodata=nodata)


# --------------------------------------------------------------------------- wind
def read_wind_series(csv_path: Path):
    """Hourly 10 m wind written by make_era5land_weather.py (columns t_s, u10, v10): rows with a missing value
    dropped, sorted by t_s, one row per t_s (first kept)."""
    import pandas as pd

    df = pd.read_csv(csv_path).dropna(subset=["t_s", "u10", "v10"]).sort_values("t_s", kind="stable")
    df = df.drop_duplicates(subset="t_s").reset_index(drop=True)
    if df.empty:
        raise ValueError(f"{csv_path}: no rows with t_s, u10 and v10")
    return df


def wind_from_series(df, t_s) -> tuple[np.ndarray, np.ndarray]:
    """10 m wind (speed m/s, direction FROM in degrees) at time(s) `t_s`; u/v interpolated linearly in time."""
    t = np.asarray(t_s, dtype=float)
    lo, hi = float(df["t_s"].iloc[0]), float(df["t_s"].iloc[-1])
    if t.size and not (lo <= t.min() and t.max() <= hi):
        raise ValueError(f"t_s {t.min():g}..{t.max():g} outside the wind series {lo:g}..{hi:g}")
    u = np.interp(t, df["t_s"], df["u10"])
    v = np.interp(t, df["t_s"], df["v10"])
    return np.hypot(u, v), np.degrees(np.arctan2(-u, -v)) % 360.0


def wind_at(csv_path: Path, t_s: float = 0.0) -> tuple[float, float]:
    """10 m wind (speed m/s, direction FROM in degrees) at `t_s` seconds from ignition (see read_wind_series)."""
    s, d = wind_from_series(read_wind_series(csv_path), t_s)
    return float(s), float(d)
