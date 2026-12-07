"""Elliptical fire spread on a grid and fire arrival time by minimum travel time (Dijkstra).

Chain (literature report, "1B'den 2B'ye"):
  1. Per cell: head-fire rate of spread R_head, direction of maximum spread theta_max and effective wind
     speed from Rothermel (fire_model/rothermel.py, `surface_fire_grid` below).
  2. Length-to-breadth ratio LB from the effective wind (Anderson 1983, capped at 8 as in Behave) and
     eccentricity e = sqrt(LB^2 - 1) / LB.
  3. Rate of spread in any direction from the ignition point at the rear focus of the ellipse:
         R(gamma) = R_head (1 - e) / (1 - e cos gamma),   gamma = azimuth - theta_max
     (same as Behave's spread in a direction of interest; R(0) = R_head, R(pi) = R_back).
  4. Grid graph: cells are nodes; edges go to every cell (dr, dc) with max(|dr|, |dc|) <= radius and
     gcd(|dr|, |dc|) = 1 (radius 1: 8 neighbours, 2: 16, 3: 32, 4: 48). The travel time of a move of length d
     along azimuth alpha sums the time spent in every cell the segment crosses:
         dt = d * sum_q f_q / R_q(alpha),   f_q = fraction of the segment inside cell q
     For orthogonal and diagonal moves this is the report's (d/2)/R_i + (d/2)/R_j.
  5. Arrival time = shortest travel time from the ignition cells (Dijkstra), as in FlamMap MTT
     (Finney 2002). Weather is constant during one call of `arrival_time`.
  6. Changing weather (`arrival_time_unsteady`): piecewise-constant fields, one Dijkstra per interval
     [t_i, t_i+1) on a window around the burning front. A move under way at an interval boundary keeps the
     fraction already covered and finishes at the new interval's speed (time-dependent minimum travel time);
     with constant fields the result equals `arrival_time`.

Stencil bias. A grid path can only approximate a straight line, and the elliptical spread rate falls off
quickly away from the head direction, so the head spreads too slowly when theta_max lies between stencil
directions. The relative error grows roughly as 1 / (1 - e). Measured worst case over all wind directions
(homogeneous fuel, point ignition; widths stay within 3 % with radius 4):

    LB      radius 2 (16)   radius 3 (32)   radius 4 (48, default)
    1.5        -8 %            -5 %            -2 %
    2         -15 %            -9 %            -4 %
    3         -28 %           -18 %            -9 %
    4         -41 %           -29 %           -15 %

There is no bias when theta_max is a stencil direction (e.g. wind along a grid axis).
tests/test_spread.py pins these bounds.

Grid convention: 2-D arrays, row 0 is the northern edge (north-up raster, as GeoTIFFs on the config.yaml
grid); azimuths in degrees clockwise from north. Times in seconds, `inf` where the fire never arrives.

Barriers: a cell burns only if R_head > 0 there. A move may not pass through a non-burnable cell, and where
it passes exactly through a cell corner, at least one of the two other cells at that corner must burn.
So a one-cell-wide line of non-burnable cells (road, river) stops the fire, also when it runs diagonally.
"""
from __future__ import annotations

import math
from fractions import Fraction
from functools import lru_cache

import numpy as np
from scipy.sparse import coo_array
from scipy.sparse.csgraph import dijkstra

from .rothermel import FuelModel, Moisture, surface_fire

LB_MAX = 8.0
STENCIL_RADIUS = 4


# --------------------------------------------------------------------------- ellipse
def length_to_breadth(effective_wind_m_s, lb_max: float = LB_MAX):
    """Anderson (1983) length-to-breadth ratio; effective midflame wind in m/s. LB = 1 without wind."""
    u = np.asarray(effective_wind_m_s, dtype=float)
    lb = 0.936 * np.exp(0.2566 * u) + 0.461 * np.exp(-0.1548 * u) - 0.397
    return np.clip(lb, 1.0, lb_max)


def eccentricity(lb):
    lb = np.asarray(lb, dtype=float)
    return np.sqrt(lb**2 - 1.0) / lb


def ros_in_direction(ros_head, dir_max_deg, lb, azimuth_deg):
    """Rate of spread from the ignition point (rear focus) towards `azimuth_deg`."""
    e = eccentricity(lb)
    gamma = np.radians(np.asarray(azimuth_deg, dtype=float) - np.asarray(dir_max_deg, dtype=float))
    return np.asarray(ros_head, dtype=float) * (1.0 - e) / (1.0 - e * np.cos(gamma))


# --------------------------------------------------------------------------- Rothermel on a grid
def surface_fire_grid(fuel_codes, models: dict[str, FuelModel], moisture: Moisture, wind_m_s=0.0,
                      wind_from_deg=0.0, slope_deg=0.0, aspect_deg=0.0, with_heat: bool = False, **kw):
    """Rothermel head fire for a grid of fuel model codes. Codes not in `models` (e.g. "NB") do not burn.

    Weather, terrain and moisture inputs are scalars or arrays of the grid shape.
    Returns ros_m_s, dir_max_deg, lb (arrays of the grid shape; ros 0 and lb 1 where nothing burns);
    with_heat=True appends heat per unit area (kJ/m2), so that Byram intensity in any direction is H * R.
    """
    codes = np.asarray(fuel_codes)
    shape = codes.shape

    def grid(v):
        return np.broadcast_to(np.asarray(v, dtype=float), shape)

    wind, wfrom, slope, aspect = grid(wind_m_s), grid(wind_from_deg), grid(slope_deg), grid(aspect_deg)
    moist = [grid(v) for v in (moisture.dead_1h, moisture.dead_10h, moisture.dead_100h,
                               moisture.live_herb, moisture.live_woody)]
    ros = np.zeros(shape)
    dir_max = np.zeros(shape)
    u_eff = np.zeros(shape)
    heat = np.zeros(shape)
    for code in np.unique(codes):
        if code not in models:
            continue
        m = codes == code
        s = surface_fire(models[code], Moisture(*(v[m] for v in moist)), wind[m], wfrom[m], slope[m],
                         aspect[m], **kw)
        ros[m], dir_max[m], u_eff[m] = s.ros_m_s, s.dir_max_deg, s.effective_wind_m_s
        heat[m] = s.heat_per_area_kj_m2
    if with_heat:
        return ros, dir_max, length_to_breadth(u_eff), heat
    return ros, dir_max, length_to_breadth(u_eff)


# --------------------------------------------------------------------------- stencil geometry
def stencil(radius: int = STENCIL_RADIUS) -> list[tuple[int, int]]:
    """Moves (d_row, d_col), d_row > 0 is south: all primitive offsets within the square of `radius`."""
    if radius < 1:
        raise ValueError("radius must be >= 1")
    return [(dr, dc) for dr in range(-radius, radius + 1) for dc in range(-radius, radius + 1)
            if (dr, dc) != (0, 0) and math.gcd(abs(dr), abs(dc)) == 1]


@lru_cache(maxsize=None)
def crossed_cells(dr: int, dc: int):
    """Cells crossed by the segment from the centre of (0, 0) to the centre of (dr, dc).

    Returns (cells, corners): cells = [(q_row, q_col, fraction of the segment inside)], start and end
    cells included; corners = [((r1, c1), (r2, c2))] the two side cells where the segment passes exactly
    through a cell corner. Exact rational arithmetic, so corners are found reliably.
    """
    row_t = {Fraction(2 * k + 1, 2 * abs(dr)) for k in range(abs(dr))}   # crossings of row boundaries
    col_t = {Fraction(2 * k + 1, 2 * abs(dc)) for k in range(abs(dc))}
    ts = sorted({Fraction(0), Fraction(1)} | row_t | col_t)
    cells = []
    for a, b in zip(ts[:-1], ts[1:]):
        m = (a + b) / 2
        cells.append((math.floor(m * dr + Fraction(1, 2)), math.floor(m * dc + Fraction(1, 2)), float(b - a)))
    sr, sc = (dr > 0) - (dr < 0), (dc > 0) - (dc < 0)
    corners = []
    for t in sorted(row_t & col_t):
        # cell just before the corner; the corner is at its (sr, sc) side, so t*dr - sr/2 is an integer
        r0, c0 = int(t * dr - Fraction(sr, 2)), int(t * dc - Fraction(sc, 2))
        corners.append(((r0 + sr, c0), (r0, c0 + sc)))
    return cells, corners


def _window(a, dr, dc, qr=0, qc=0):
    """a[r + qr, c + qc] for every source cell (r, c) whose move (dr, dc) stays inside the grid."""
    nr, nc = a.shape
    rs, re = max(0, -dr), nr - max(0, dr)
    cs, ce = max(0, -dc), nc - max(0, dc)
    return a[rs + qr:re + qr, cs + qc:ce + qc]


# --------------------------------------------------------------------------- travel-time graph
def travel_time_graph(ros_head, dir_max_deg, lb, cell_size_m: float, radius: int = STENCIL_RADIUS,
                      fmt: str = "csr"):
    """Sparse directed graph (n_cells x n_cells) of travel times in seconds between cells (fmt csr or coo)."""
    ros_head = np.asarray(ros_head, dtype=float)
    shape = ros_head.shape
    dir_max = np.broadcast_to(np.asarray(dir_max_deg, dtype=float), shape)
    lb = np.broadcast_to(np.asarray(lb, dtype=float), shape)
    burnable = ros_head > 0
    e = eccentricity(lb)
    r_back_num = ros_head * (1.0 - e)                 # R(gamma) = R_head (1 - e) / (1 - e cos gamma)
    dmax_rad = np.radians(dir_max)
    idx = np.arange(ros_head.size).reshape(shape)
    rows, cols, data = [], [], []
    for dr, dc in stencil(radius):
        if abs(dr) >= shape[0] or abs(dc) >= shape[1]:
            continue
        cells, corners = crossed_cells(dr, dc)
        azimuth = np.degrees(np.arctan2(dc, -dr))      # east = +col, north = -row
        r_all = np.where(burnable, r_back_num / (1.0 - e * np.cos(np.radians(azimuth) - dmax_rad)), 1.0)
        ok = np.ones(_window(idx, dr, dc).shape, dtype=bool)
        slowness = np.zeros(ok.shape)
        for qr, qc, f in cells:
            ok &= _window(burnable, dr, dc, qr, qc)
            slowness += f / _window(r_all, dr, dc, qr, qc)
        for (ar, ac), (br, bc) in corners:
            ok &= _window(burnable, dr, dc, ar, ac) | _window(burnable, dr, dc, br, bc)
        rows.append(_window(idx, dr, dc)[ok])
        cols.append(_window(idx, dr, dc, dr, dc)[ok])
        data.append(cell_size_m * math.hypot(dr, dc) * slowness[ok])
    n = ros_head.size
    g = coo_array((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n))
    return g if fmt == "coo" else g.tocsr()


def arrival_time(ros_head, dir_max_deg, lb, cell_size_m: float, ignition_cells, radius: int = STENCIL_RADIUS,
                 return_predecessors: bool = False):
    """Fire arrival time (s) in every cell; `inf` where the fire never arrives.

    ignition_cells: list of (row, col), all ignited at t = 0. Ignition cells must be burnable.
    return_predecessors=True also returns, per cell, the flat index (row * ncols + col) of the cell the fire
    came from on the fastest path; -1 for ignition and unreached cells.
    """
    ros_head = np.asarray(ros_head, dtype=float)
    if ros_head.ndim != 2:
        raise ValueError("ros_head must be a 2-D grid")
    cells = [tuple(int(v) for v in c) for c in ignition_cells]
    if not cells:
        raise ValueError("no ignition cells")
    for r, c in cells:
        if not (0 <= r < ros_head.shape[0] and 0 <= c < ros_head.shape[1]):
            raise ValueError(f"ignition cell {(r, c)} outside the grid {ros_head.shape}")
        if not ros_head[r, c] > 0:
            raise ValueError(f"ignition cell {(r, c)} does not burn (ros 0)")
    g = travel_time_graph(ros_head, dir_max_deg, lb, cell_size_m, radius)
    src = [r * ros_head.shape[1] + c for r, c in cells]
    if not return_predecessors:
        return dijkstra(g, directed=True, indices=src, min_only=True).reshape(ros_head.shape)
    t, pred, _ = dijkstra(g, directed=True, indices=src, min_only=True, return_predecessors=True)
    pred = np.where(pred < 0, -1, pred)
    return t.reshape(ros_head.shape), pred.reshape(ros_head.shape)


def arrival_time_unsteady(fields, breaks_s, t_end_s: float, cell_size_m: float, ignition_cells,
                          radius: int = STENCIL_RADIUS, on_step=None):
    """Arrival time (s) and predecessors under piecewise-constant weather.

    fields(i) -> (ros_head, dir_max_deg, lb, ...) valid on [breaks_s[i], breaks_s[i + 1]) (the last interval
    runs to t_end_s); extra tuple elements (e.g. heat per area) are passed on to on_step. breaks_s[0] must be 0.
    on_step(i, new_cells_mask, fields_tuple, pred) is called after each interval, e.g. to record flame lengths;
    new_cells_mask is exactly the cells with interval == i, so interval 0 includes the ignition cells.
    Returns (t, pred, interval): arrival time (inf beyond t_end_s), predecessor flat index (-1 for ignition
    and unreached cells), index of the interval in which each cell ignited (-1 unreached).

    Each move from a burned cell b to an unburned cell c keeps its progress p (fraction of the move done).
    During an interval of length dt the move advances by dt / w, with w its travel time under that
    interval's fields; it completes at start + (1 - p) * w. With constant fields this is exactly the
    Dijkstra minimum travel time (t_b + w), however the time axis is split.
    """
    from scipy.ndimage import binary_dilation

    breaks = [float(b) for b in breaks_s]
    if not breaks or breaks[0] != 0 or any(b1 <= b0 for b0, b1 in zip(breaks, breaks[1:])):
        raise ValueError("breaks_s must start at 0 and increase")
    first = fields(0)
    shape = np.asarray(first[0]).shape
    nr, nc = shape
    cells = [tuple(int(v) for v in c) for c in ignition_cells]
    if not cells:
        raise ValueError("no ignition cells")
    t = np.full(shape, np.inf)
    pred = np.full(shape, -1, dtype=np.int64)
    interval = np.full(shape, -1, dtype=np.int16)
    for r, c in cells:
        if not (0 <= r < nr and 0 <= c < nc) or not np.asarray(first[0])[r, c] > 0:
            raise ValueError(f"ignition cell {(r, c)} outside the grid or not burnable")
        t[r, c] = 0.0
        interval[r, c] = 0
    ignited = interval == 0                          # reported as new in interval 0's on_step
    window = np.ones((2 * radius + 1, 2 * radius + 1), dtype=bool)
    prog_keys = np.zeros(0, dtype=np.int64)        # sorted keys b * size + c of moves in progress
    prog_vals = np.zeros(0)
    size = nr * nc

    for i, start in enumerate(breaks):
        if start >= t_end_s:
            break
        end = min(breaks[i + 1] if i + 1 < len(breaks) else t_end_s, t_end_s)
        f = first if i == 0 else fields(i)
        ros, dmax, lb = (np.broadcast_to(np.asarray(v, dtype=float), shape) for v in f[:3])
        burned = np.isfinite(t)
        front = burned & binary_dilation(~burned & (ros > 0), structure=window)
        if not front.any():
            if on_step is not None:
                on_step(i, ignited.copy() if i == 0 else np.zeros(shape, dtype=bool), f, pred)
            continue
        fr, fc = np.nonzero(front)
        reach = int(np.ceil((end - start) * ros.max() / cell_size_m)) + radius     # cells reachable by `end`
        r0, r1 = max(0, int(fr.min()) - reach), min(nr, int(fr.max()) + reach + 1)
        c0, c1 = max(0, int(fc.min()) - reach), min(nc, int(fc.max()) + reach + 1)
        sub = (slice(r0, r1), slice(c0, c1))
        wr, wc = r1 - r0, c1 - c0
        n = wr * wc
        g = travel_time_graph(ros[sub], dmax[sub], lb[sub], cell_size_m, radius, fmt="coo")
        b_sub = burned[sub].ravel()
        gl = lambda k: (r0 + k // wc) * nc + (c0 + k % wc)                      # window -> global flat index

        # moves from burned cells: complete at start + (1 - p) * w  (p = progress so far, 0 for new moves)
        out_b = b_sub[g.row] & ~b_sub[g.col]
        keys = gl(g.row[out_b]).astype(np.int64) * size + gl(g.col[out_b])
        w = g.data[out_b]
        p = _lookup(prog_keys, prog_vals, keys)
        cand = (1.0 - p) * w                                                     # relative to start
        tgt = g.col[out_b]
        best = np.full(n, np.inf)
        np.minimum.at(best, tgt, cand)
        is_best = cand <= best[tgt]
        best_src = np.full(n, -1, dtype=np.int64)
        best_src[tgt[is_best]] = gl(g.row[out_b][is_best])
        has = np.isfinite(best)

        # Dijkstra over unburned cells, fed by a super source n
        inner = ~b_sub[g.row] & ~b_sub[g.col]
        tg = np.nonzero(has)[0]
        G = coo_array((np.concatenate([g.data[inner], best[tg]]),
                       (np.concatenate([g.row[inner], np.full(len(tg), n)]), np.concatenate([g.col[inner], tg]))),
                      shape=(n + 1, n + 1)).tocsr()
        d, pp = dijkstra(G, directed=True, indices=n, limit=end - start, return_predecessors=True)
        tt = start + d[:n]
        new = ~b_sub & (tt <= end)
        pg = np.where(pp[:n] == n, best_src, np.where(pp[:n] >= 0, gl(np.maximum(pp[:n], 0)), -1))
        t_sub, pred_sub, int_sub = t[sub], pred[sub], interval[sub]               # views
        nr_, nc_ = np.divmod(np.nonzero(new)[0], wc)
        t_sub[nr_, nc_] = tt[new]
        pred_sub[nr_, nc_] = pg[new]
        int_sub[nr_, nc_] = i

        # progress of moves still under way at `end`: from cells burned now to cells still unburned
        now = b_sub | new
        t_now = t_sub.ravel()
        live = now[g.row] & ~now[g.col]
        keys = gl(g.row[live]).astype(np.int64) * size + gl(g.col[live])
        p0 = _lookup(prog_keys, prog_vals, keys)
        p = p0 + (end - np.maximum(start, t_now[g.row[live]])) / g.data[live]
        order = np.argsort(keys)
        prog_keys, prog_vals = keys[order], np.minimum(p[order], 1.0)
        if on_step is not None:
            full = ignited.copy() if i == 0 else np.zeros(shape, dtype=bool)
            full[sub] |= new.reshape(wr, wc)
            on_step(i, full, f, pred)
    return t, pred, interval


def _lookup(keys_sorted: np.ndarray, vals: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """vals for keys found in keys_sorted, 0 elsewhere."""
    if len(keys_sorted) == 0:
        return np.zeros(len(keys))
    pos = np.clip(np.searchsorted(keys_sorted, keys), 0, len(keys_sorted) - 1)
    return np.where(keys_sorted[pos] == keys, vals[pos], 0.0)


def cell_of(x: float, y: float, origin_x: float, origin_y: float, cell_size_m: float) -> tuple[int, int]:
    """(row, col) of the cell containing map point (x, y); origin is the upper-left corner (config.yaml)."""
    return int(np.floor((origin_y - y) / cell_size_m)), int(np.floor((x - origin_x) / cell_size_m))
