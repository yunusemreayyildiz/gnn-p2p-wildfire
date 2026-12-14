#!/usr/bin/env python3
"""SEVIRI FRP-PIXEL (LSA SAF, 15 min) over the AOI: fire pixels and FRP time series (data-sources.md, 2.2).

Reads the ListProduct HDF5 files from `fetch_data.py seviri`. Values are raw / SCALING_FACTOR;
ACQTIME is the actual scan time of the pixel (HHMM UTC), later than the slot time in the file name.

Outputs (data/processed/seviri/):
  pixels.csv          every fire pixel inside AOI + margin
  frp_timeseries.csv  one row per 15-min slot in the window: n_pixels, total FRP (MW)

Usage: python scripts/make_seviri_frp.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
FIELDS = ("LATITUDE", "LONGITUDE", "FRP", "FRP_UNCERTAINTY", "FIRE_CONFIDENCE", "PIXEL_SIZE", "PIXEL_VZA")


def scan_time(slot: pd.Timestamp, acqtime: int) -> pd.Timestamp:
    """Pixel scan time from the slot start and ACQTIME (HHMM); handles the scan crossing midnight."""
    t = slot.normalize() + pd.Timedelta(hours=acqtime // 100, minutes=acqtime % 100)
    return t + pd.Timedelta(days=1) if t < slot - pd.Timedelta(hours=1) else t


def read_list_product(path: Path, bbox, margin: float) -> pd.DataFrame:
    """Fire pixels of one ListProduct file inside bbox (+margin, degrees)."""
    import h5py

    w, s, e, n = bbox
    slot = pd.Timestamp(path.name[-12:], tz="UTC")
    with h5py.File(path, "r") as h:
        if "LATITUDE" not in h or h["LATITUDE"].shape[0] == 0:
            return pd.DataFrame()
        v = {k: h[k][:].astype("f8") / h[k].attrs["SCALING_FACTOR"] for k in FIELDS}
        sel = ((v["LATITUDE"] > s - margin) & (v["LATITUDE"] < n + margin)
               & (v["LONGITUDE"] > w - margin) & (v["LONGITUDE"] < e + margin))
        if not sel.any():
            return pd.DataFrame()
        df = pd.DataFrame({k.lower(): v[k][sel] for k in FIELDS})
        df["acqtime"] = h["ACQTIME"][:][sel].astype(int)
        df["abs_line"] = h["ABS_LINE"][:][sel].astype(int)
        df["abs_pixel"] = h["ABS_PIXEL"][:][sel].astype(int)
    df.insert(0, "slot_utc", slot)
    df.insert(1, "t_utc", [scan_time(slot, a) for a in df["acqtime"]])
    return df


def main() -> None:
    import fetch_data as fd

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="fire config (default: Marmaris)")
    ap.add_argument("--src", type=Path, help="default: <paths.raw>/seviri")
    ap.add_argument("--out", type=Path, help="default: <paths.processed>/seviri")
    ap.add_argument("--margin", type=float, default=0.05, help="degrees around the AOI (SEVIRI pixel ~3-4 km here)")
    a = ap.parse_args()
    cfg = fd.load_config(a.config)
    fd.set_event(cfg)
    a.src = a.src or fd.raw_dir(cfg, "seviri")
    a.out = a.out or ROOT / cfg.get("paths", {}).get("processed", "data/processed") / "seviri"

    bbox = fd.aoi_bbox()
    files = sorted(a.src.glob("HDF5_LSASAF_MSG_FRP-PIXEL-ListProduct_*"))
    if not files:
        raise SystemExit("run `python scripts/fetch_data.py seviri` first")
    pix = pd.concat([read_list_product(f, bbox, a.margin) for f in files], ignore_index=True)
    slots = pd.DataFrame({"slot_utc": [pd.Timestamp(f.name[-12:], tz="UTC") for f in files]})
    ts = slots.merge(pix.groupby("slot_utc").agg(n_pixels=("frp", "size"), frp_mw=("frp", "sum"),
                                                 first_scan_utc=("t_utc", "min")).reset_index(),
                     on="slot_utc", how="left").fillna({"n_pixels": 0, "frp_mw": 0.0})
    ts["n_pixels"] = ts["n_pixels"].astype(int)

    a.out.mkdir(parents=True, exist_ok=True)
    pix.to_csv(a.out / "pixels.csv", index=False)
    ts.to_csv(a.out / "frp_timeseries.csv", index=False)

    first = pix.sort_values("t_utc").iloc[0]
    prev = ts[ts["slot_utc"] < first["slot_utc"]]
    print(f"{len(files)} slots, {len(pix)} fire pixels in AOI, {int((ts.n_pixels > 0).sum())} slots with fire")
    print(f"first detection: scan {first['t_utc']:%Y-%m-%d %H:%M} UTC (slot {first['slot_utc']:%H:%M}), "
          f"FRP {pix[pix.slot_utc == first.slot_utc].frp.sum():.0f} MW at {first['latitude']:.2f}N {first['longitude']:.2f}E")
    print(f"slots without fire before it: {len(prev)} (from {prev.slot_utc.min():%Y-%m-%d %H:%M})")
    daily = ts.assign(day=ts.slot_utc.dt.date).groupby("day").agg(
        slots_fire=("n_pixels", lambda x: int((x > 0).sum())), frp_max_mw=("frp_mw", "max"),
        fre_tj=("frp_mw", lambda x: float(x.sum()) * 900 / 1e6))
    print(daily.round(1).to_string())
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
