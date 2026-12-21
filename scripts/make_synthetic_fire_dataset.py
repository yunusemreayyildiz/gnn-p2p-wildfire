#!/usr/bin/env python3
"""Tiny synthetic fire dataset (nodes + fire_trace) from the real fire model, no raw data needed.

For CI (fire-model-roadmap.md, phase 4): the full chain Rothermel -> spread -> deployment -> export runs on
a 3 x 3 km analytic world, and the output must pass `validate_dataset.py --fire-only --strict`.

World: 30 m cells, a hill, TU5 forest with a GR2 meadow, a lake and a road with a gap (non-burnable).
Two fires (different wind and ignition) x two deployments (grid, random) -> 4 fire + 4 random groups.

Usage:
  python scripts/make_synthetic_fire_dataset.py data_synthetic_fire
  python scripts/validate_dataset.py data_synthetic_fire --fire-only --strict
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.export import (Deployment, deploy_nodes, fire_rows, flame_length_at_arrival,  # noqa: E402
                               random_rows, sinks, write_dataset)
from fire_model.inputs import Grid, slope_aspect  # noqa: E402
from fire_model.rothermel import Moisture, load_fuel_models  # noqa: E402
from fire_model.spread import arrival_time, surface_fire_grid  # noqa: E402

N = 101
GRID = Grid("EPSG:32635", 30.0, 600000.0, 4070000.0, N, N)
DURATION_S = 6 * 3600.0
FIRES = {   # fire_id: (midflame wind m/s, wind from deg, ignition (row, col))
    "SYN01": (3.0, 250.0, (60, 15)),
    "SYN02": (1.5, 0.0, (15, 50)),
}


def world():
    rr, cc = np.mgrid[:N, :N]
    elev = 100.0 + 120.0 * np.exp(-((rr - 50) ** 2 + (cc - 65) ** 2) / (2 * 18.0 ** 2))      # hill
    codes = np.full((N, N), "TU5")
    codes[(rr > 70) & (cc < 40)] = "GR2"                                                      # meadow
    codes[np.hypot(rr - 35, cc - 30) < 7] = "NB"                                              # lake
    codes[(cc == 80) & (np.abs(rr - 50) > 4)] = "NB"                                          # road with a gap
    return elev, codes


def build(out: Path, radius: int = 4) -> dict:
    """Write the dataset to `out`; returns {fire_id: number of fire failures per deployment}."""
    elev, codes = world()
    slope, aspect = slope_aspect(elev, GRID.cell_size_m)
    models = load_fuel_models()
    moisture = Moisture.scott_burgan(1, 1)
    x0, y1 = GRID.origin_x, GRID.origin_y
    box = (x0 + 60, y1 - N * GRID.cell_size_m + 60, x0 + N * GRID.cell_size_m - 60, y1 - 60)
    deps = [Deployment("SD1", box, "grid", spacing_m=400.0),
            Deployment("SD2", box, "random", n_nodes=30, seed=7)]
    nodes = [deploy_nodes(d, GRID, elev, codes, far_from=(x0 + 450, y1 - 1800)) for d in deps]

    rows, summary = [], {}
    for fire_id, (wind, wfrom, ign) in FIRES.items():
        ros, dmax, lb, heat = surface_fire_grid(codes, models, moisture, wind_m_s=wind, wind_from_deg=wfrom,
                                                slope_deg=slope, aspect_deg=aspect, with_heat=True)
        t, pred = arrival_time(ros, dmax, lb, GRID.cell_size_m, [ign], radius, return_predecessors=True)
        flame = flame_length_at_arrival(ros, dmax, lb, heat, pred)
        for d, nd in zip(deps, nodes):
            fire = fire_rows(nd, GRID, fire_id, t, flame, DURATION_S)
            rows += fire + random_rows(fire, seed=0, keep=sinks(nd))
            summary[(fire_id, d.deployment_id)] = sum(r["fail_mode"] == "fire" for r in fire)

    import pandas as pd
    info = dict(fire_ids=list(FIRES), deployment_ids=[d.deployment_id for d in deps], status="synthetic test data",
                description="analytic 3 x 3 km world (scripts/make_synthetic_fire_dataset.py)", crs=GRID.crs,
                t0_utc=None, duration_s=DURATION_S, fail_margin_s=0.0,
                random_matching="same count, same failure-time multiset, sensors uniform at random; sinks keep their fire-run fate", random_seed=0)
    write_dataset(out, pd.concat(nodes, ignore_index=True), rows, info)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    for (fid, dep), k in build(a.out).items():
        print(f"{fid} / {dep}: {k} nodes fail")
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
