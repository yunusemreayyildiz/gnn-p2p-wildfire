"""Rothermel (1972) surface fire spread with the Albini (1976) revisions, as implemented in Behave.

Inputs and outputs are SI (fire_model/fuel_models.yaml, "Birim kuralları" in the literature report):
loads kg/m2, SAV 1/m, depth m, heat content kJ/kg, moisture as a fraction, wind m/s, angles in degrees,
rate of spread m/s, intensity kW/m, flame length m.

Rothermel's empirical correlations were fitted with SAV in 1/ft and wind in ft/min. They are kept in that
form and fed through two explicit conversions (`_sav_ft`, `_wind_ft_min`); everything else stays SI.
Rate-type terms that the original gives per minute are divided by 60.

All weather and terrain inputs broadcast (scalars or numpy arrays of any common shape); the fuel model is
a single model per call. Mixed-fuel grids call `surface_fire` once per fuel model on the masked cells.

Directions are azimuths in degrees clockwise from north:
  wind_from_deg  direction the wind blows FROM (meteorological, as wd10_deg in make_era5land_weather.py)
  aspect_deg     direction the slope faces (downslope), as computed from a DEM
  dir_max_deg    direction the head fire spreads TOWARDS

References: Rothermel (1972) INT-115; Albini (1976) INT-30; Scott & Burgan (2005) RMRS-GTR-153 (dynamic
fuel load transfer); Andrews (2018) RMRS-GTR-371 (summary of the equations).
Tested against pyrothermel (Behave core) in tests/test_rothermel.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import numpy as np
import yaml

FUEL_MODELS_YAML = Path(__file__).resolve().parent / "fuel_models.yaml"

FT_M = 0.3048                      # m per ft
BTU_LB_KJ_KG = 2.326               # kJ/kg per Btu/lb
BTU_KJ = 1.05505585262             # kJ per IT Btu
BTU_FT_S_KW_M = BTU_KJ / FT_M      # kW/m per Btu/ft/s
BTU_FT2_MIN_KW_M2 = BTU_KJ / FT_M**2 / 60.0   # kW/m2 per Btu/ft2/min


# --------------------------------------------------------------------------- fuel models
@dataclass(frozen=True)
class FuelModel:
    """One Scott & Burgan fuel model in SI units (see fuel_models.yaml)."""
    code: str
    number: int
    name: str
    dynamic: bool
    depth_m: float
    mx_dead: float
    # loads kg/m2: dead 1 h, 10 h, 100 h, live herbaceous, live woody
    load_1h: float
    load_10h: float
    load_100h: float
    load_live_herb: float
    load_live_woody: float
    # SAV 1/m; 0 where the class has no load
    sav_1h: float
    sav_10h: float
    sav_100h: float
    sav_live_herb: float
    sav_live_woody: float
    heat_kj_kg: float
    particle_density_kg_m3: float
    mineral_total: float
    mineral_effective: float


def load_fuel_models(path: Path = FUEL_MODELS_YAML) -> dict[str, FuelModel]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    c = doc["constants"]
    out = {}
    for code, m in doc["models"].items():
        w, s = m["load_kg_m2"], m["sav_m_inv"]
        out[code] = FuelModel(
            code=code, number=m["number"], name=m["name"], dynamic=m["dynamic"],
            depth_m=m["depth_m"], mx_dead=m["mx_dead_frac"],
            load_1h=w["dead_1h"], load_10h=w["dead_10h"], load_100h=w["dead_100h"],
            load_live_herb=w["live_herb"], load_live_woody=w["live_woody"],
            sav_1h=s["dead_1h"], sav_10h=c["sav_dead_10h_m_inv"], sav_100h=c["sav_dead_100h_m_inv"],
            sav_live_herb=s["live_herb"] or 0.0, sav_live_woody=s["live_woody"] or 0.0,
            heat_kj_kg=c["heat_content_kj_kg"], particle_density_kg_m3=c["particle_density_kg_m3"],
            mineral_total=c["mineral_total_frac"], mineral_effective=c["mineral_effective_frac"],
        )
    return out


@dataclass(frozen=True)
class Moisture:
    """Fuel moisture as a fraction of dry mass; each field a scalar or an array."""
    dead_1h: float | np.ndarray
    dead_10h: float | np.ndarray
    dead_100h: float | np.ndarray
    live_herb: float | np.ndarray
    live_woody: float | np.ndarray

    @classmethod
    def scott_burgan(cls, dead: int, live: int) -> "Moisture":
        """Scott & Burgan (2005) moisture scenarios: dead 1-4 (D1..D4), live 1-4 (L1..L4)."""
        d = {1: (0.03, 0.04, 0.05), 2: (0.06, 0.07, 0.08), 3: (0.09, 0.10, 0.11), 4: (0.12, 0.13, 0.14)}[dead]
        lv = {1: (0.30, 0.60), 2: (0.60, 0.90), 3: (0.90, 1.20), 4: (1.20, 1.50)}[live]
        return cls(*d, *lv)


class SurfaceFire(NamedTuple):
    ros_m_s: np.ndarray                  # head-fire rate of spread
    dir_max_deg: np.ndarray              # azimuth of maximum spread (towards)
    intensity_kw_m: np.ndarray           # Byram fireline intensity at the head
    flame_length_m: np.ndarray           # Byram (1959) flame length at the head
    reaction_intensity_kw_m2: np.ndarray
    heat_per_area_kj_m2: np.ndarray
    ros_no_wind_m_s: np.ndarray          # R0: no wind, no slope
    effective_wind_m_s: np.ndarray       # midflame wind that alone gives the combined wind + slope effect


# --------------------------------------------------------------------------- helpers
def _sav_ft(sav_m_inv):
    """SAV 1/m -> 1/ft, the unit of Rothermel's empirical correlations."""
    return np.asarray(sav_m_inv, dtype=float) * FT_M


def _wind_ft_min(wind_m_s):
    return np.asarray(wind_m_s, dtype=float) * 60.0 / FT_M


def _wind_m_s(wind_ft_min):
    return np.asarray(wind_ft_min, dtype=float) * FT_M / 60.0


def _div(a, b):
    """a / b with 0 where b == 0."""
    a, b = np.broadcast_arrays(np.asarray(a, dtype=float), np.asarray(b, dtype=float))
    out = np.zeros_like(a)
    np.divide(a, b, out=out, where=b != 0)
    return out


def _exp_neg_over_sav(k, sav_ft):
    """exp(-k / sigma) with 0 for sigma == 0 (class without particles)."""
    return np.exp(-k / np.where(sav_ft > 0, sav_ft, np.inf))


def _size_class(sav_ft):
    """Behave size classes for the net-load weighting (Albini 1976): 0 = finest."""
    return np.digitize(-np.asarray(sav_ft), -np.array([1200.0, 192.0, 96.0, 48.0, 16.0]), right=True)


def _cured_fraction(m_live_herb):
    """Dynamic models: fraction of the live herbaceous load moved to dead (Scott & Burgan 2005; Behave).

    1 at moisture <= 0.30, 0 at >= 1.20 (clipped linear form, as in Behave: 0.001 at exactly 1.20).
    """
    m = np.asarray(m_live_herb, dtype=float)
    return np.clip(1.333 - 1.11 * m, 0.0, 1.0)


def _moisture_damping(m, mx):
    """Rothermel moisture damping; exactly 0 at or above the moisture of extinction."""
    r = _div(m, mx)
    eta = 1.0 - 2.59 * r + 5.11 * r**2 - 3.52 * r**3
    return np.where(r >= 1.0, 0.0, np.clip(eta, 0.0, 1.0))


def _category(loads, savs, moists, rho_p, mineral_total):
    """Weighted properties of one category (dead or live). Particle axis first."""
    area = savs * loads / rho_p                       # surface area per unit bed area, per particle
    area_cat = area.sum(axis=0)
    f = _div(area, area_cat)                          # f_ij
    # net-load weights g_ij: f summed over the particles in the same size class
    cls = _size_class(_sav_ft(savs.reshape(len(savs), -1)[:, 0]))   # SAV is constant per particle
    same = (cls[:, None] == cls[None, :]).astype(float)
    g = np.tensordot(same, f, axes=1)
    return {
        "area": area_cat,
        "sav": (f * savs).sum(axis=0),
        "moisture": (f * moists).sum(axis=0),
        "net_load": (g * loads).sum(axis=0) * (1.0 - mineral_total),
        "heat_sink": (f * _exp_neg_over_sav(138.0, _sav_ft(savs)) * (250.0 + 1116.0 * moists)).sum(axis=0)
                     * BTU_LB_KJ_KG,      # Q_ig in kJ/kg, weighted by f_ij and the heating number
        "load": loads.sum(axis=0),
    }


# --------------------------------------------------------------------------- model
def surface_fire(fuel: FuelModel, moisture: Moisture, wind_m_s=0.0, wind_from_deg=0.0,
                 slope_deg=0.0, aspect_deg=0.0, wind_limit: bool = False) -> SurfaceFire:
    """Head-fire spread for one fuel model.

    wind_m_s: midflame wind speed (apply the wind adjustment factor to 10 m wind before calling).
    wind_limit: cap the effective wind at 0.9 * I_R (Rothermel 1972). Off by default, as in Behave
                (Andrews et al. 2013 recommend not applying it).
    """
    m1, m10, m100, mlh, mlw, u, wfrom, slope, aspect = np.broadcast_arrays(
        *(np.asarray(v, dtype=float) for v in (moisture.dead_1h, moisture.dead_10h, moisture.dead_100h,
                                                 moisture.live_herb, moisture.live_woody,
                                                 wind_m_s, wind_from_deg, slope_deg, aspect_deg)))
    if np.any(u < 0) or np.any(slope < 0):
        raise ValueError("wind_m_s and slope_deg must be >= 0")
    shape = m1.shape
    ones = np.ones(shape)

    # Dynamic load transfer: cured live herb becomes dead herb with the 1 h moisture and the live herb SAV.
    cured = _cured_fraction(mlh) if fuel.dynamic else np.zeros(shape)
    w_dead_herb = fuel.load_live_herb * cured
    w_live_herb = fuel.load_live_herb * (1.0 - cured)

    def stack(*xs):
        return np.stack([np.asarray(x, dtype=float) * ones for x in xs])

    dead_w = stack(fuel.load_1h, fuel.load_10h, fuel.load_100h, w_dead_herb)
    dead_s = stack(fuel.sav_1h, fuel.sav_10h, fuel.sav_100h, fuel.sav_live_herb)
    dead_m = stack(m1, m10, m100, m1)
    live_w = stack(w_live_herb, fuel.load_live_woody)
    live_s = stack(fuel.sav_live_herb, fuel.sav_live_woody)
    live_m = stack(mlh, mlw)
    # classes without SAV carry no load (fuel_models.yaml); keep them out of every weighting
    dead_w = np.where(dead_s > 0, dead_w, 0.0)
    live_w = np.where(live_s > 0, live_w, 0.0)

    rho_p = fuel.particle_density_kg_m3
    d = _category(dead_w, dead_s, dead_m, rho_p, fuel.mineral_total)
    lv = _category(live_w, live_s, live_m, rho_p, fuel.mineral_total)
    area_total = d["area"] + lv["area"]
    f_dead, f_live = _div(d["area"], area_total), _div(lv["area"], area_total)
    sav = f_dead * d["sav"] + f_live * lv["sav"]                     # characteristic SAV, 1/m
    s_ft = _sav_ft(sav)

    # Live moisture of extinction (Rothermel 1972; Albini 1976)
    fine_dead_w = (dead_w * _exp_neg_over_sav(138.0, _sav_ft(dead_s))).sum(axis=0)
    fine_live_w = (live_w * _exp_neg_over_sav(500.0, _sav_ft(live_s))).sum(axis=0)
    m_fine_dead = _div((dead_w * _exp_neg_over_sav(138.0, _sav_ft(dead_s)) * dead_m).sum(axis=0), fine_dead_w)
    mx_live = 2.9 * _div(fine_dead_w, fine_live_w) * (1.0 - m_fine_dead / fuel.mx_dead) - 0.226
    mx_live = np.maximum(mx_live, fuel.mx_dead)

    eta_s = min(0.174 * fuel.mineral_effective ** -0.19, 1.0)
    eta_m_dead = _moisture_damping(d["moisture"], fuel.mx_dead)
    eta_m_live = _moisture_damping(lv["moisture"], mx_live)

    # Packing ratio and reaction velocity (Albini 1976 exponent A)
    rho_b = (d["load"] + lv["load"]) / fuel.depth_m                 # kg/m3
    beta = rho_b / rho_p
    beta_op = 3.348 * s_ft ** -0.8189
    ratio = beta / beta_op
    gamma_max = s_ft**1.5 / (495.0 + 0.0594 * s_ft**1.5)              # 1/min
    a = 133.0 * s_ft ** -0.7913
    gamma = gamma_max * ratio**a * np.exp(a * (1.0 - ratio)) / 60.0   # 1/s

    i_r = gamma * fuel.heat_kj_kg * eta_s * (d["net_load"] * eta_m_dead + lv["net_load"] * eta_m_live)  # kW/m2
    xi = np.exp((0.792 + 0.681 * np.sqrt(s_ft)) * (beta + 0.1)) / (192.0 + 0.2595 * s_ft)
    heat_sink = rho_b * (f_dead * d["heat_sink"] + f_live * lv["heat_sink"])   # kJ/m3
    r0 = _div(i_r * xi, heat_sink)                                    # m/s

    # Wind and slope factors; vector sum of the two spread components (Behave)
    c = 7.47 * np.exp(-0.133 * s_ft**0.55)
    b = 0.02526 * s_ft**0.54
    e = 0.715 * np.exp(-3.59e-4 * s_ft)
    phi_w = c * _wind_ft_min(u) ** b * ratio**-e
    phi_s = 5.275 * beta**-0.3 * np.tan(np.radians(slope)) ** 2

    upslope = (aspect + 180.0) % 360.0
    split = np.radians((wfrom + 180.0) - upslope)                    # wind (towards) relative to upslope
    x = phi_s + phi_w * np.cos(split)
    y = phi_w * np.sin(split)
    phi = np.hypot(x, y)
    dir_max = (upslope + np.degrees(np.arctan2(y, x))) % 360.0

    u_eff_ft_min = (phi * ratio**e / c) ** (1.0 / b)
    if wind_limit:
        u_lim = 0.9 * i_r / BTU_FT2_MIN_KW_M2                         # ft/min, with I_R in Btu/ft2/min
        over = u_eff_ft_min > u_lim
        u_eff_ft_min = np.where(over, u_lim, u_eff_ft_min)
        phi = np.where(over, c * u_lim**b * ratio**-e, phi)

    ros = r0 * (1.0 + phi)
    heat_per_area = i_r * 384.0 / s_ft * 60.0                        # I_R * residence time (384/sigma min)
    intensity = heat_per_area * ros
    flame = 0.45 * FT_M * (intensity / BTU_FT_S_KW_M) ** 0.46          # Byram (1959), 0.45 I^0.46 in ft, Btu/ft/s
    return SurfaceFire(ros, dir_max, intensity, flame, i_r, heat_per_area, r0, _wind_m_s(u_eff_ft_min))
