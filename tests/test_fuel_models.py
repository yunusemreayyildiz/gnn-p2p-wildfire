"""Checks fire_model/fuel_models.yaml against Scott & Burgan (2005) GTR-153 and, if installed, pyrothermel."""
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
DOC = yaml.safe_load((ROOT / "fire_model" / "fuel_models.yaml").read_text(encoding="utf-8"))
MODELS = DOC["models"]
CONST = DOC["constants"]

# Exact unit definitions
LB_KG = 0.45359237
FT_M = 0.3048
T_AC = 2000 * LB_KG / (43560 * FT_M**2)   # short ton per acre -> kg/m2
LB_FT2 = LB_KG / FT_M**2                  # lb/ft2 -> kg/m2
INV_FT = 1 / FT_M                         # 1/ft -> 1/m
BTU_LB = 2.326                            # Btu/lb -> kJ/kg (IT Btu)

# GTR-153 Table 7, imperial units, transcribed independently of the YAML:
# depth ft, Mx %, loads t/ac (1h, 10h, 100h, live herb, live woody), SAV 1/ft (1h, live herb, live woody)
GTR153 = {
    "GR2": (102, True, 1.0, 15, (0.10, 0, 0, 1.00, 0), (2000, 1800, None)),
    "GS2": (122, True, 1.5, 15, (0.50, 0.50, 0, 0.60, 1.00), (2000, 1800, 1800)),
    "SH5": (145, False, 6.0, 15, (3.60, 2.10, 0, 0, 2.90), (750, None, 1600)),
    "SH7": (147, False, 6.0, 15, (3.50, 5.30, 2.20, 0, 3.40), (750, None, 1600)),
    "TU5": (165, False, 1.0, 25, (4.00, 4.00, 3.00, 0, 3.00), (1500, None, 750)),
    "TL3": (183, False, 0.3, 20, (0.50, 2.20, 2.80, 0, 0), (2000, None, None)),
    "TL5": (185, False, 0.6, 25, (1.15, 2.50, 4.40, 0, 0), (2000, None, None)),
    "TL8": (188, False, 0.3, 35, (5.80, 1.40, 1.10, 0, 0), (1800, None, None)),
}
LOAD_KEYS = ("dead_1h", "dead_10h", "dead_100h", "live_herb", "live_woody")
SAV_KEYS = ("dead_1h", "live_herb", "live_woody")
REL = 1e-4


def test_conversion_factors():
    # Rounded factors quoted in the literature report's unit table
    assert T_AC == pytest.approx(0.2242, abs=1e-4)
    assert LB_FT2 == pytest.approx(4.882, abs=1e-3)
    assert INV_FT == pytest.approx(3.281, abs=1e-3)
    assert 8000 * BTU_LB == pytest.approx(18608.0)


def test_model_set():
    assert set(MODELS) == set(GTR153)
    assert "TL9" not in MODELS  # broadleaf litter, not for Pinus brutia


@pytest.mark.parametrize("code", sorted(GTR153))
def test_matches_gtr153(code):
    number, dynamic, depth_ft, mx_pct, loads_tac, sav_ft = GTR153[code]
    m = MODELS[code]
    assert m["number"] == number
    assert m["dynamic"] is dynamic
    assert m["depth_m"] == pytest.approx(depth_ft * FT_M, rel=REL)
    assert m["mx_dead_frac"] == pytest.approx(mx_pct / 100, rel=REL)
    for key, v in zip(LOAD_KEYS, loads_tac):
        assert m["load_kg_m2"][key] == pytest.approx(v * T_AC, rel=REL, abs=1e-6), key
    for key, v in zip(SAV_KEYS, sav_ft):
        if v is None:
            assert m["sav_m_inv"][key] is None, key
        else:
            assert m["sav_m_inv"][key] == pytest.approx(v * INV_FT, rel=REL), key


@pytest.mark.parametrize("code", sorted(MODELS))
def test_internal_consistency(code):
    m = MODELS[code]
    loads = m["load_kg_m2"]
    assert set(loads) == set(LOAD_KEYS) and set(m["sav_m_inv"]) == set(SAV_KEYS)
    assert all(v >= 0 for v in loads.values())
    assert 0 < m["mx_dead_frac"] < 1 and m["depth_m"] > 0
    # Dynamic exactly when there is a live herbaceous load (S&B 2005)
    assert m["dynamic"] is (loads["live_herb"] > 0)
    # A SAV is given exactly for the 1-h and live classes that carry load
    assert m["sav_m_inv"]["dead_1h"] > 0
    for live in ("live_herb", "live_woody"):
        assert (m["sav_m_inv"][live] is not None) is (loads[live] > 0), live


def test_constants():
    assert CONST["heat_content_kj_kg"] == pytest.approx(8000 * BTU_LB)
    assert CONST["sav_dead_10h_m_inv"] == pytest.approx(109 * INV_FT, abs=0.05)
    assert CONST["sav_dead_100h_m_inv"] == pytest.approx(30 * INV_FT, abs=0.05)
    assert CONST["particle_density_kg_m3"] == pytest.approx(32 * LB_KG / FT_M**3, abs=0.05)


@pytest.mark.parametrize("code", sorted(MODELS))
def test_matches_pyrothermel(code):
    pyro = pytest.importorskip("pyrothermel")
    ref = pyro.FuelModel.from_existing(code, "metric")  # SAV in cm2/cm3 = 1/cm
    m = MODELS[code]
    rel = 1e-3
    assert ref.code == code
    assert bool(ref.is_dynamic) is m["dynamic"]
    assert ref.fuel_bed_depth == pytest.approx(m["depth_m"], rel=rel)
    assert ref.moisture_of_extinction_dead == pytest.approx(m["mx_dead_frac"], rel=rel)
    assert ref.heat_of_combustion_dead == pytest.approx(CONST["heat_content_kj_kg"], rel=rel)
    assert ref.heat_of_combustion_live == pytest.approx(CONST["heat_content_kj_kg"], rel=rel)
    loads = m["load_kg_m2"]
    assert ref.fuel_load_one_hour == pytest.approx(loads["dead_1h"], rel=rel, abs=1e-5)
    assert ref.fuel_load_ten_hour == pytest.approx(loads["dead_10h"], rel=rel, abs=1e-5)
    assert ref.fuel_load_hundred_hour == pytest.approx(loads["dead_100h"], rel=rel, abs=1e-5)
    assert ref.fuel_load_live_herbaceous == pytest.approx(loads["live_herb"], rel=rel, abs=1e-5)
    assert ref.fuel_load_live_woody == pytest.approx(loads["live_woody"], rel=rel, abs=1e-5)
    sav = m["sav_m_inv"]
    assert ref.savr_one_hour * 100 == pytest.approx(sav["dead_1h"], rel=rel)
    if sav["live_herb"] is not None:
        assert ref.savr_live_herbaceous * 100 == pytest.approx(sav["live_herb"], rel=rel)
    if sav["live_woody"] is not None:
        assert ref.savr_live_woody * 100 == pytest.approx(sav["live_woody"], rel=rel)
