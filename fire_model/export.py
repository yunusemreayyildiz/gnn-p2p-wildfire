"""Arrival-time grid -> `nodes` and `fire_trace` tables (fire-model-roadmap.md, phase 3; schemas/schemas.yaml).

  Deployment       seeded generator, `grid` (regular spacing) or `random` (uniform) inside a box; nodes on
                   cells whose fuel is in `exclude_fuels` (default: non-burnable, e.g. water, built-up) are
                   skipped. One sink. elevation_m and fuel_model are sampled from the node's cell.
                   Radio fields (tx_power_dbm, battery_init_j, sf_init) are placeholders for the network owner.
  fire rows        t_arrival_s = arrival time of the node's cell (null if not reached before `duration_s`);
                   flame_length_m = Byram (1959) L = 0.0775 I^0.46 (I kW/m, L m), with I = H * R(theta):
                   heat per unit area times the elliptical spread rate in the direction the fire came from
                   (predecessor cell on the fastest path; head direction at the ignition cell).
                   t_fail_s = max(0, t_arrival_s - fail_margin_s); fail_mode fire / none.
  random rows      same number of failures and the same multiset of failure times as the fire run, on nodes
                   drawn uniformly at random among the sensors; a sink keeps its fire-run fate (survives or
                   fails at the same time). t_arrival_s and flame_length_m null. The matching function is
                   swappable (open decision in schemas.yaml).

Writes <out>/nodes/<deployment_id>.csv and <out>/fire_trace.parquet (the layout of validate_dataset.py,
checked with --fire-only), plus <out>/fire_run.json: provenance for the network owner's scenario_manifest
(code_commit_fire_model, fire_seed) and the run settings.
"""
from __future__ import annotations

import json
import random
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import pandas as pd

from .inputs import Grid
from .spread import ros_in_direction

BYRAM_A, BYRAM_B = 0.0775, 0.46          # L [m] = A * I[kW/m]^B (Byram 1959, SI form of 0.45 I^0.46 ft, Btu/ft/s)


# --------------------------------------------------------------------------- flame length
def spread_azimuth(pred: np.ndarray) -> np.ndarray:
    """Azimuth (deg clockwise from north) from each cell's predecessor to the cell; NaN without predecessor."""
    nrows, ncols = pred.shape
    rr, cc = np.mgrid[:nrows, :ncols]
    has = pred >= 0
    pr, pc = np.divmod(np.where(has, pred, 0), ncols)
    az = np.degrees(np.arctan2(cc - pc, pr - rr)) % 360.0       # row index grows southwards
    return np.where(has, az, np.nan)


def byram_flame_length(intensity_kw_m):
    return BYRAM_A * np.asarray(intensity_kw_m, dtype=float) ** BYRAM_B


def flame_length_at_arrival(ros_head, dir_max_deg, lb, heat_kj_m2, pred) -> np.ndarray:
    """Flame length (m) of the front that reaches each cell; head-fire value where there is no predecessor."""
    az = spread_azimuth(pred)
    ros = np.where(np.isnan(az), ros_head,
                   ros_in_direction(ros_head, dir_max_deg, lb, np.where(np.isnan(az), 0.0, az)))
    return byram_flame_length(heat_kj_m2 * ros)


# --------------------------------------------------------------------------- deployment
@dataclass(frozen=True)
class Deployment:
    deployment_id: str
    box: tuple[float, float, float, float]          # xmin, ymin, xmax, ymax in the grid CRS
    layout: str = "grid"                             # grid | random
    spacing_m: float = 1000.0                        # grid layout
    n_nodes: int = 100                               # random layout
    seed: int = 0
    sink_xy: tuple[float, float] | None = None       # None: node furthest from `far_from`
    exclude_fuels: tuple[str, ...] = ("NB",)
    tx_power_dbm: float = 14.0                       # placeholders, owned by the network model
    battery_init_j: float = 2000.0
    sf_init: int | None = 9

    def __post_init__(self) -> None:
        xmin, ymin, xmax, ymax = self.box
        if not (xmax > xmin and ymax > ymin):
            raise ValueError(f"empty box {self.box}")
        if self.layout not in ("grid", "random"):
            raise ValueError(f"layout must be grid or random, not {self.layout!r}")
        if self.spacing_m <= 0 or self.n_nodes < 1:
            raise ValueError("spacing_m and n_nodes must be positive")


def _inside(grid: Grid, x, y) -> np.ndarray:
    x0, y1 = grid.origin_x, grid.origin_y
    x1, y0 = x0 + grid.ncols * grid.cell_size_m, y1 - grid.nrows * grid.cell_size_m
    return (x >= x0) & (x < x1) & (y > y0) & (y <= y1)


def _cells(grid: Grid, x, y) -> tuple[np.ndarray, np.ndarray]:
    r = np.floor((grid.origin_y - np.asarray(y)) / grid.cell_size_m).astype(int)
    c = np.floor((np.asarray(x) - grid.origin_x) / grid.cell_size_m).astype(int)
    return r, c


def deploy_nodes(dep: Deployment, grid: Grid, elevation: np.ndarray, fuel_codes: np.ndarray,
                 far_from: tuple[float, float] | None = None) -> pd.DataFrame:
    """Seeded node deployment as a `nodes` table (node_id 0..n-1, exactly one sink)."""
    xmin, ymin, xmax, ymax = dep.box
    excluded = np.isin(fuel_codes, dep.exclude_fuels)

    def ok(x, y):
        good = _inside(grid, x, y)
        r, c = _cells(grid, np.where(good, x, grid.origin_x), np.where(good, y, grid.origin_y))
        return good & ~excluded[np.clip(r, 0, grid.nrows - 1), np.clip(c, 0, grid.ncols - 1)]

    if dep.layout == "grid":
        nx, ny = int((xmax - xmin) // dep.spacing_m) + 1, int((ymax - ymin) // dep.spacing_m) + 1
        ox = xmin + ((xmax - xmin) - (nx - 1) * dep.spacing_m) / 2            # centre the lattice in the box
        oy = ymax - ((ymax - ymin) - (ny - 1) * dep.spacing_m) / 2
        gx, gy = np.meshgrid(ox + np.arange(nx) * dep.spacing_m, oy - np.arange(ny) * dep.spacing_m)
        x, y = gx.ravel(), gy.ravel()                                          # row-major, north to south
        keep = ok(x, y)
        x, y = x[keep], y[keep]
    else:
        rng = np.random.default_rng(dep.seed)
        xs, ys = [], []
        for _ in range(1000):
            if sum(map(len, xs)) >= dep.n_nodes:
                break
            cx, cy = rng.uniform(xmin, xmax, 4 * dep.n_nodes), rng.uniform(ymin, ymax, 4 * dep.n_nodes)
            keep = ok(cx, cy)
            xs.append(cx[keep])
            ys.append(cy[keep])
        x, y = np.concatenate(xs)[:dep.n_nodes].round(1), np.concatenate(ys)[:dep.n_nodes].round(1)
        if len(x) < dep.n_nodes:
            raise ValueError(f"only {len(x)} of {dep.n_nodes} nodes fit in the box outside {dep.exclude_fuels}")
    if len(x) < 2:
        raise ValueError(f"deployment {dep.deployment_id}: {len(x)} node(s); need a sink and at least one sensor")

    if dep.sink_xy is not None:
        sx, sy = dep.sink_xy
        if not ok(np.array([sx]), np.array([sy]))[0]:
            raise ValueError(f"sink {dep.sink_xy} is outside the grid or on an excluded fuel")
        x, y = np.concatenate([[sx], x]), np.concatenate([[sy], y])
    elif far_from is not None:
        i = int(np.argmax(np.hypot(x - far_from[0], y - far_from[1])))
        x, y = np.concatenate([[x[i]], np.delete(x, i)]), np.concatenate([[y[i]], np.delete(y, i)])
    # else: the first node is the sink

    r, c = _cells(grid, x, y)
    n = len(x)
    return pd.DataFrame(dict(
        deployment_id=dep.deployment_id, node_id=np.arange(n, dtype="int32"), x=x.astype(float),
        y=y.astype(float), elevation_m=np.round(elevation[r, c].astype("float32"), 1),
        role=["sink"] + ["sensor"] * (n - 1), fuel_model=fuel_codes[r, c].astype(str),
        tx_power_dbm=np.float32(dep.tx_power_dbm), battery_init_j=np.float32(dep.battery_init_j),
        sf_init=pd.array([dep.sf_init] * n, dtype="Int8")))


# --------------------------------------------------------------------------- fire_trace
def _row(fire_id, deployment_id, model, node_id, arr, flame, fail, mode) -> dict:
    return dict(fire_id=fire_id, deployment_id=deployment_id, failure_model=model, node_id=int(node_id),
                t_arrival_s=arr, flame_length_m=flame, t_fail_s=fail, fail_mode=mode)


def fire_rows(nodes: pd.DataFrame, grid: Grid, fire_id: str, arrival_s: np.ndarray, flame_m: np.ndarray,
              duration_s: float = np.inf, fail_margin_s: float = 0.0) -> list[dict]:
    """failure_model = fire rows: one per node."""
    if fail_margin_s < 0:
        raise ValueError("fail_margin_s must be >= 0")
    r, c = _cells(grid, nodes["x"].to_numpy(), nodes["y"].to_numpy())
    rows = []
    for dep, nid, t, fl in zip(nodes["deployment_id"], nodes["node_id"], arrival_s[r, c], flame_m[r, c]):
        if np.isfinite(t) and t <= duration_s:
            rows.append(_row(fire_id, dep, "fire", nid, float(t), float(fl), max(0.0, float(t) - fail_margin_s),
                             "fire"))
        else:
            rows.append(_row(fire_id, dep, "fire", nid, None, None, None, "none"))
    return rows


def sinks(nodes: pd.DataFrame) -> list[int]:
    """node_id of every node with role sink (the `keep` argument of random_rows)."""
    return [int(n) for n in nodes.loc[nodes["role"] == "sink", "node_id"]]


def same_count_same_times(node_ids: list[int], fail_times: list[float], rng: random.Random) -> dict[int, float]:
    """Random matching: as many failures as the fire run, same time multiset, nodes uniform at random."""
    chosen = rng.sample(sorted(node_ids), len(fail_times))
    times = list(fail_times)
    rng.shuffle(times)
    return dict(zip(chosen, times))


def random_rows(fire: list[dict], seed: int = 0,
                match: Callable[[list[int], list[float], random.Random], dict[int, float]] = same_count_same_times,
                keep: Iterable[int] = ()) -> list[dict]:
    """failure_model = random rows matched to the fire rows of one (fire_id, deployment_id).

    Nodes in `keep` (the sinks) are not drawn: each gets its fire-run t_fail_s (null if it survives the fire),
    and the remaining failure times are matched over the other nodes. A random run then never loses a sink
    the fire run keeps, which would cut delivery to zero for a reason the fire run does not have."""
    keys = {(r["fire_id"], r["deployment_id"]) for r in fire}
    if len(keys) != 1:
        raise ValueError(f"random_rows needs the fire rows of exactly one fire and deployment, got {sorted(keys)}")
    (fire_id, dep), = keys
    keep = {int(n) for n in keep}
    ids = [r["node_id"] for r in fire]
    if not keep <= set(ids):
        raise ValueError(f"keep has node ids not in the fire rows: {sorted(keep - set(ids))}")
    fail = {r["node_id"]: r["t_fail_s"] for r in fire if r["node_id"] in keep and r["t_fail_s"] is not None}
    fail |= match([n for n in ids if n not in keep],
                  [r["t_fail_s"] for r in fire if r["t_fail_s"] is not None and r["node_id"] not in keep],
                  random.Random(f"{seed}:{fire_id}:{dep}"))
    return [_row(fire_id, dep, "random", n, None, None, fail.get(n), "random" if n in fail else "none")
            for n in sorted(ids)]


def code_commit(repo: Path | None = None) -> str:
    """Git commit of the fire-model code, with "-dirty" if the working tree has changes; "unknown" without git."""
    repo = repo or Path(__file__).resolve().parent.parent
    try:
        run = lambda *a: subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, check=True).stdout
        sha = run("rev-parse", "HEAD").strip()
        dirty = run("status", "--porcelain", "--untracked-files=no").strip()
        return sha + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def write_dataset(out: Path, nodes: pd.DataFrame, rows: list[dict], run_info: dict | None = None) -> None:
    """<out>/nodes/<deployment_id>.csv and <out>/fire_trace.parquet with the generated pyarrow schemas;
    <out>/fire_run.json if run_info is given (code commit, schema version and creation time are added)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from generated.pyarrow_schemas import SCHEMA_VERSION, SCHEMAS

    (out / "nodes").mkdir(parents=True, exist_ok=True)
    cols = [f.name for f in SCHEMAS["nodes"]]
    for dep, df in nodes.groupby("deployment_id"):
        df[cols].to_csv(out / "nodes" / f"{dep}.csv", index=False)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMAS["fire_trace"]), out / "fire_trace.parquet")
    if run_info is not None:
        info = dict(code_commit_fire_model=code_commit(), fire_seed=None, schema_version=SCHEMA_VERSION,
                    created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **run_info)
        (out / "fire_run.json").write_text(json.dumps(info, indent=2, default=_json_default), encoding="utf-8")


def _json_default(v):
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, (tuple, Path)):
        return list(v) if isinstance(v, tuple) else str(v)
    raise TypeError(f"not JSON serialisable: {type(v)}")


def validate_fire_only(out: Path) -> int:
    """Run scripts/validate_dataset.py --fire-only on <out>; prints the report, returns the error count."""
    import sys
    scripts = str(Path(__file__).resolve().parent.parent / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import validate_dataset as vd

    rep = vd.Report()
    vd.validate(out, rep, fire_only=True)
    rep.print()
    return rep.total("error")
