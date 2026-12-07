"""fire_model/rothermel.py: physical behaviour, and agreement with pyrothermel (Behave core) if installed."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.rothermel import Moisture, load_fuel_models, surface_fire  # noqa: E402

FM = load_fuel_models()
D1L1 = Moisture.scott_burgan(1, 1)


def ros(code, moisture=D1L1, **kw):
    return float(surface_fire(FM[code], moisture, **kw).ros_m_s)


# --------------------------------------------------------------------------- reference implementation
# (wind m/s, wind from deg, slope deg, aspect deg): aligned, cross and opposed wind/slope, flat, very high wind
CASES = [(0, 0, 0, 0), (2, 0, 0, 0), (5, 270, 0, 0), (3, 0, 20, 180), (3, 180, 20, 180),
         (4, 0, 25, 90), (8, 200, 10, 30), (15, 315, 35, 250), (30, 45, 0, 0)]
SCENARIOS = [(1, 1), (2, 2), (3, 3), (4, 4), (1, 3)]


@pytest.mark.parametrize("code", sorted(FM))
def test_matches_pyrothermel(code):
    pr = pytest.importorskip("pyrothermel")
    for d, lv in SCENARIOS:
        for u, wdir, slope, aspect in CASES:
            # pyrothermel metric preset: wind and spread rate in km/h, wind direction FROM, aspect = downslope
            run = pr.PyrothermelRun(pr.FuelModel.from_existing(code), pr.MoistureScenario.from_existing(d, lv),
                                    u * 3.6, wind_direction=wdir, slope=slope, aspect=aspect)
            ref = run.run_surface_fire_in_direction_of_max_spread()
            s = surface_fire(FM[code], Moisture.scott_burgan(d, lv), u, wdir, slope, aspect)
            case = (d, lv, u, wdir, slope, aspect)
            # tolerances as stated in docs/fire-model-roadmap.md (row 2); largest deviation seen over this grid with
            # pyrothermel 0.1.5: ROS 0.0043 %, flame length 0.0051 %, intensity 0.088 %, reaction intensity 0.081 %,
            # direction 0.00024 deg
            assert float(s.ros_m_s) * 3.6 == pytest.approx(ref["spread_rate"], rel=1e-4), case
            assert float(s.flame_length_m) == pytest.approx(ref["flame_length"], rel=1e-4), case
            assert float(s.intensity_kw_m) == pytest.approx(ref["fireline_intensity"], rel=1e-3), case
            assert float(s.reaction_intensity_kw_m2) == pytest.approx(ref["reaction_intensity"], rel=1e-3), case
            if u > 0 or slope > 0:
                diff = (float(s.dir_max_deg) - ref["direction"] + 180) % 360 - 180
                assert abs(diff) < 0.01, case


# --------------------------------------------------------------------------- physical behaviour
@pytest.mark.parametrize("code", sorted(FM))
def test_no_wind_no_slope_is_r0(code):
    s = surface_fire(FM[code], D1L1)
    assert float(s.ros_m_s) > 0
    assert float(s.ros_m_s) == pytest.approx(float(s.ros_no_wind_m_s))
    assert float(s.effective_wind_m_s) == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("code", sorted(FM))
def test_monotonic_in_wind_slope_and_moisture(code):
    by_wind = [ros(code, wind_m_s=u) for u in (0, 1, 3, 6, 10)]
    assert np.all(np.diff(by_wind) > 0)
    by_slope = [ros(code, slope_deg=s, aspect_deg=180) for s in (0, 10, 20, 30)]
    assert np.all(np.diff(by_slope) > 0)
    by_moist = [ros(code, Moisture.scott_burgan(d, 1), wind_m_s=2) for d in (1, 2, 3, 4)]
    assert np.all(np.diff(by_moist) < 0)


def test_directions():
    # wind from the west pushes the fire east
    assert float(surface_fire(FM["SH5"], D1L1, 3, 270).dir_max_deg) == pytest.approx(90)
    # a south-facing slope (aspect 180) burns upslope, to the north
    assert float(surface_fire(FM["SH5"], D1L1, 0, 0, 20, 180).dir_max_deg) % 360 == pytest.approx(0, abs=1e-9)
    # wind from the south on that slope: both push north, faster than either alone
    both = ros("SH5", wind_m_s=3, wind_from_deg=180, slope_deg=20, aspect_deg=180)
    assert both > ros("SH5", wind_m_s=3) and both > ros("SH5", slope_deg=20, aspect_deg=180)
    # wind straight downslope: direction between the two, never faster than aligned
    opposed = surface_fire(FM["SH5"], D1L1, 3, 0, 20, 180)
    assert float(opposed.ros_m_s) < both


def test_extinction():
    # dead fuel above the dead moisture of extinction and no live fuel: no spread
    wet = Moisture(0.30, 0.30, 0.30, 1.5, 1.5)
    assert ros("TL3", wet, wind_m_s=5) == 0.0
    s = surface_fire(FM["TL3"], wet, 5)
    assert float(s.intensity_kw_m) == 0.0 and float(s.flame_length_m) == 0.0


def test_dynamic_curing():
    # GR2: cured live herbs (moisture <= 0.30) burn as dead fuel, green ones (>= 1.20) stay live
    cured = Moisture(0.06, 0.07, 0.08, 0.30, 0.60)
    green = Moisture(0.06, 0.07, 0.08, 1.20, 0.60)
    assert ros("GR2", cured, wind_m_s=2) > 2 * ros("GR2", green, wind_m_s=2)
    # static models ignore live herb moisture
    assert ros("SH5", cured, wind_m_s=2) == ros("SH5", Moisture(0.06, 0.07, 0.08, 1.20, 0.60), wind_m_s=2)


def test_wind_limit():
    free = surface_fire(FM["TL3"], D1L1, 30)
    capped = surface_fire(FM["TL3"], D1L1, 30, wind_limit=True)
    assert float(capped.ros_m_s) < float(free.ros_m_s)
    # cap: effective wind = 0.9 * I_R with I_R in Btu/ft2/min and wind in ft/min
    i_r_btu = float(capped.reaction_intensity_kw_m2) / (1.05505585262 / 0.3048**2 / 60)
    assert float(capped.effective_wind_m_s) * 60 / 0.3048 == pytest.approx(0.9 * i_r_btu, rel=1e-9)
    # below the cap nothing changes
    low = surface_fire(FM["TL3"], D1L1, 1, wind_limit=True)
    assert float(low.ros_m_s) == pytest.approx(float(surface_fire(FM["TL3"], D1L1, 1).ros_m_s))


def test_flame_length_si_form():
    # Byram 0.45 I^0.46 (ft, Btu/ft/s) equals about 0.0775 I^0.46 (m, kW/m), the form in the roadmap
    s = surface_fire(FM["SH7"], D1L1, 4)
    assert float(s.flame_length_m) == pytest.approx(0.0775 * float(s.intensity_kw_m) ** 0.46, rel=5e-3)
    assert float(s.intensity_kw_m) == pytest.approx(float(s.heat_per_area_kj_m2) * float(s.ros_m_s))


def test_broadcasting_matches_scalar_calls():
    wind = np.array([0.0, 2.0, 5.0])
    slope = np.array([[0.0], [15.0], [30.0]])
    s = surface_fire(FM["TU5"], D1L1, wind, 90, slope, 200)
    assert s.ros_m_s.shape == (3, 3)
    for i, sl in enumerate(slope[:, 0]):
        for j, u in enumerate(wind):
            assert s.ros_m_s[i, j] == pytest.approx(ros("TU5", wind_m_s=u, wind_from_deg=90,
                                                       slope_deg=sl, aspect_deg=200))
    # moisture arrays broadcast too
    m = Moisture(np.array([0.03, 0.06, 0.09]), 0.04, 0.05, 0.3, 0.6)
    assert surface_fire(FM["TL8"], m).ros_m_s.shape == (3,)


def test_rejects_negative_inputs():
    with pytest.raises(ValueError):
        surface_fire(FM["SH5"], D1L1, wind_m_s=-1)
    with pytest.raises(ValueError):
        surface_fire(FM["SH5"], D1L1, slope_deg=-5)


def test_loader_matches_yaml_constants():
    m = FM["SH5"]
    assert m.sav_10h == pytest.approx(357.6) and m.sav_100h == pytest.approx(98.4)
    assert m.sav_live_herb == 0.0 and m.load_live_herb == 0.0
    assert set(FM) == {"GR2", "GS2", "SH5", "SH7", "TU5", "TL3", "TL5", "TL8"}
