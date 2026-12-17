"""Time warp: stretch modelled arrival times so the burned-area growth follows an observed growth curve.

The calibrated model reaches the right footprint but too fast (it fills the reference mask in about 24 h; the
real Marmaris fire grew until about day 3). The warp keeps where and in which order the model burns, and changes
only when: a cell that the model burns when a fraction f of its final area has burned gets the time at which the
observed fire had burned the same fraction f of its final area.

  f(t)        = model area burned by t / model final area   (empirical CDF of the finite arrival times)
  F_obs(t)    = observed cumulative area / observed final area, piecewise linear between (0, 0) and the
                overpass points (t_k, A_k)
  t_warped    = F_obs^-1(f(t))

The mapping is monotone, so causality along the spread (a cell never burns before the cell it was reached from)
is kept, except that cells with equal f share one time. Fractions, not absolute areas, are matched, so the model
and the observation may have different final areas. Cells never reached (inf) stay inf.

Consequence: arrival-time error against the same VIIRS observations is no longer a validation (the growth curve
comes from them); spatial differences within one time slice remain model output.
"""
from __future__ import annotations

import numpy as np


def observed_growth(t_s, area) -> tuple[np.ndarray, np.ndarray]:
    """Observed growth as (times, fractions of the final area), starting at (0, 0) and strictly increasing in
    fraction: overpasses that add no area are dropped (the first time a fraction is reached is kept)."""
    t = np.asarray(t_s, dtype=float)
    a = np.asarray(area, dtype=float)
    if t.shape != a.shape or t.size == 0:
        raise ValueError("t_s and area must be non-empty and of equal length")
    if not (np.isfinite(t).all() and np.isfinite(a).all()):
        raise ValueError("observation times and areas must be finite (an unparseable time or a missing area?)")
    if np.any(a < 0):
        raise ValueError("observed areas must be >= 0")
    order = np.argsort(t, kind="stable")
    t, a = t[order], a[order]
    if t[0] <= 0 or not (a > 0).any():
        raise ValueError("observation times must be > 0 (after ignition) with some area burned")
    if np.any(np.diff(a) < 0):
        raise ValueError("observed cumulative area must not decrease")
    frac = a / a[-1]
    ts, fs = [0.0], [0.0]
    for ti, fi in zip(t, frac):
        if fi > fs[-1]:
            ts.append(float(ti))
            fs.append(float(fi))
    return np.array(ts), np.array(fs)


def model_fraction(t: np.ndarray) -> np.ndarray:
    """Fraction of the model's final burned area burned by each cell's arrival time (ties share the larger
    fraction); NaN where the cell is never reached."""
    t = np.asarray(t, dtype=float)
    out = np.full(t.shape, np.nan)
    reached = np.isfinite(t)
    vals = np.sort(t[reached])
    if vals.size:
        out[reached] = np.searchsorted(vals, t[reached], side="right") / vals.size
    return out


def warp_to_growth(t: np.ndarray, obs_t_s, obs_area) -> np.ndarray:
    """Arrival times (s) warped so the model's area-fraction growth follows the observed one (see module doc).
    The ignition (t = 0) stays at 0; never-reached cells stay inf."""
    t = np.asarray(t, dtype=float)
    ts, fs = observed_growth(obs_t_s, obs_area)
    f = model_fraction(t)
    out = np.full(t.shape, np.inf)
    reached = np.isfinite(t)
    out[reached] = np.interp(f[reached], fs, ts)
    out[reached & (t <= 0)] = 0.0
    return out
