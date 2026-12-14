"""scripts/run_fire_model.py: run identifiers, dataset duration, hourly wind and stencil radius."""
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import run_fire_model as rfm  # noqa: E402


def test_constant_and_hourly_runs_get_distinct_fire_id_and_dataset():
    ex = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["fire_model"]["export"]
    fid_c, ds_c = rfm.run_ids(ex, "constant")
    fid_h, ds_h = rfm.run_ids(ex, "hourly")
    # splits are assigned per fire_id, and a run must not overwrite the other weather mode's dataset
    assert fid_c != fid_h and ds_c != ds_h
    assert fid_c == f"{ex['fire_id']}_constant" and fid_h == f"{ex['fire_id']}_hourly"
    assert ds_c == rfm.ROOT / f"{ex['out']}_constant" and ds_h == rfm.ROOT / f"{ex['out']}_hourly"


def test_variants_with_different_times_get_distinct_fire_id_and_dataset():
    ex = {"fire_id": "F", "out": "data/processed/d"}
    ids = {rfm.run_ids(ex, "hourly", None, er, w) for er in ("none", "reference_mask") for w in ("none", "viirs_area")}
    assert len({fid for fid, _ in ids}) == 4 and len({ds for _, ds in ids}) == 4
    assert rfm.run_ids(ex, "hourly", None, "reference_mask", "viirs_area") == (
        "F_hourly_refmask_warp", rfm.ROOT / "data/processed/d_hourly_refmask_warp")


def test_explicit_out_dir_is_used_as_given(tmp_path):
    fid, ds = rfm.run_ids({"fire_id": "F", "out": "unused"}, "hourly", tmp_path / "mine")
    assert ds == tmp_path / "mine" and fid == "F_hourly"


# --------------------------------------------------------------------------- export duration
def _arrival():
    t = np.full((10, 10), np.inf)
    t[:2, :] = np.arange(20, dtype=float).reshape(2, 10) * 100.0     # 20 cells reached, at 0 ... 1900 s
    return t


def test_export_duration_numeric_and_reference_area():
    t = _arrival()
    assert rfm.export_duration(3600, None, None, t, 30.0, None) == 3600.0
    ref = np.zeros((10, 10), dtype=bool)
    ref[5:, :] = True                                                  # 50 cells
    assert rfm.export_duration("reference_area", ref, 1234.5, t, 30.0, 7200.0) == 1234.5


def test_export_duration_missing_raster_vs_fire_too_small():
    t = _arrival()
    with pytest.raises(SystemExit, match="make_ref_raster"):
        rfm.export_duration("reference_area", None, None, t, 30.0, 7200.0)
    ref = np.ones((10, 10), dtype=bool)                                # 100 cells > 20 reached
    # hourly: the run was cut at t_end; must not point at the (existing) raster
    with pytest.raises(SystemExit) as e:
        rfm.export_duration("reference_area", ref, None, t, 30.0, 7200.0)
    msg = str(e.value)
    assert "make_ref_raster" not in msg and "t_end = 2 h" in msg and "t_end_h" in msg
    assert "burns 2 ha" in msg and "reference 9 ha" in msg             # 20 and 100 cells of 0.09 ha
    # constant weather: no t_end to raise
    with pytest.raises(SystemExit) as e:
        rfm.export_duration("reference_area", ref, None, t, 30.0, None)
    assert "before it stops" in str(e.value) and "t_end_h" not in str(e.value)


# --------------------------------------------------------------------------- hourly wind
def _write(p, rows):
    p.write_text("t_s,u10,v10\n" + "".join(f"{t},{u},{v}\n" for t, u, v in rows), encoding="utf-8")
    return p


def test_hourly_wind_uses_the_cleaned_series(tmp_path):
    clean = [(-1800, 4, 0), (1800, 0, 4), (5400, -4, 0), (9000, 0, -4)]
    messy = [clean[2], (3600, "", 1), clean[0], clean[3], clean[1], (5400, 9, 9)]   # unsorted, NaN, repeat
    b_ref, w_ref = rfm.hourly_wind(_write(tmp_path / "clean.csv", clean), 7200.0)
    breaks, winds = rfm.hourly_wind(_write(tmp_path / "messy.csv", messy), 7200.0)
    assert breaks == b_ref == [0.0, 1800.0, 5400.0]                  # starts at 0 and increases
    assert np.allclose(winds, w_ref)
    mids = [900.0, 3600.0, 6300.0]
    assert np.allclose(winds, [rfm.wind_at(tmp_path / "clean.csv", m) for m in mids])
    from fire_model.spread import arrival_time_unsteady              # accepted by the spread model
    ros = np.full((5, 5), 0.01)
    arrival_time_unsteady(lambda i: (ros, winds[i][1], 1.0), breaks, 7200.0, 30.0, [(2, 2)], 1)


def test_hourly_wind_rejects_a_run_beyond_the_series(tmp_path):
    p = _write(tmp_path / "w.csv", [(-1800, 4, 0), (1800, 0, 4), (5400, -4, 0)])
    with pytest.raises(SystemExit, match="t_end_h"):
        rfm.hourly_wind(p, 7200.0)                                    # series ends at 1.5 h
    late = _write(tmp_path / "late.csv", [(600, 4, 0), (4200, 0, 4)])
    with pytest.raises(SystemExit, match="covers"):
        rfm.hourly_wind(late, 3600.0)                                 # starts after ignition


# --------------------------------------------------------------------------- stencil radius
def test_stencil_radius_zero_is_rejected_not_replaced():
    fm = {"stencil_radius": 4}
    assert rfm.stencil_radius(None, fm) == 4                          # not given: config
    assert rfm.stencil_radius(2, fm) == 2
    with pytest.raises(SystemExit, match="--radius must be >= 1, got 0"):
        rfm.stencil_radius(0, fm)                                     # used to fall back to 4 silently
    with pytest.raises(SystemExit, match="--radius"):
        rfm.stencil_radius(-1, fm)
    with pytest.raises(SystemExit, match="config fire_model.stencil_radius"):
        rfm.stencil_radius(None, {"stencil_radius": 0})


def test_hourly_t_end_must_be_positive():
    assert rfm.hourly_t_end_s({}) == 168 * 3600.0                     # default
    assert rfm.hourly_t_end_s({"t_end_h": 2}) == 7200.0
    for bad in (0, -1):                                               # 0: no interval runs, ignition flame NaN
        with pytest.raises(SystemExit, match="t_end_h must be > 0"):
            rfm.hourly_t_end_s({"t_end_h": bad})


def test_config_has_an_event_id_for_split_grouping():
    ex = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["fire_model"]["export"]
    # weather variants get different fire_ids but share the event, which decides the split
    assert ex["event_id"] and ex["fire_id"].startswith(ex["event_id"])


# --------------------------------------------------------------------------- end rule
def test_export_duration_run_end():
    t = _arrival()                                                    # last arrival 1900 s
    assert rfm.export_duration("run_end", None, None, t, 30.0, 7200.0) == 7200.0     # hourly: t_end
    assert rfm.export_duration("run_end", None, None, t, 30.0, None) == 1900.0       # constant: fire stops
    assert rfm.export_duration("run_end", None, None, np.full((2, 2), np.inf), 30.0, None) == 0.0


def test_end_rule_of():
    assert rfm.end_rule_of(None, {}) == ("none", 0.0)
    fm = {"end_rule": "reference_mask", "mask_buffer_m": 60}
    assert rfm.end_rule_of(None, fm) == ("reference_mask", 60.0)
    assert rfm.end_rule_of("none", fm) == ("none", 60.0)              # --end-rule wins
    with pytest.raises(SystemExit, match="end_rule must be one of"):
        rfm.end_rule_of(None, {"end_rule": "time_cut"})
    with pytest.raises(SystemExit, match="mask_buffer_m must be >= 0"):
        rfm.end_rule_of(None, {"end_rule": "reference_mask", "mask_buffer_m": -30})


def test_masked_run_keeps_the_unmasked_raster_name():
    assert rfm.run_name("hourly", "none") == "hourly"
    assert rfm.run_name("hourly", "reference_mask") == "hourly_refmask"
    assert "reconstruction" in rfm.run_status("hourly", "reference_mask")


def test_reference_mask_stops_the_fire_at_the_buffer():
    from fire_model.rothermel import Moisture, load_fuel_models
    from fire_model.spread import arrival_time, surface_fire_grid

    codes = np.full((9, 30), "SH5", dtype="<U8")
    ref = np.zeros(codes.shape, dtype=bool)
    ref[3:6, 2:10] = True                                             # reference: columns 2-9
    masked, allowed = rfm.apply_reference_mask(codes, ref, 60.0, 30.0)
    assert allowed[4, :12].all() and not allowed[4, 12:].any()        # buffer: 2 cells
    assert (masked[~allowed] == "NB").all() and (masked[allowed] == "SH5").all()
    ros, dmax, lb = surface_fire_grid(masked, load_fuel_models(), Moisture.scott_burgan(1, 1), wind_m_s=2.0,
                                      wind_from_deg=270.0, slope_deg=np.zeros(codes.shape),
                                      aspect_deg=np.zeros(codes.shape))
    t = arrival_time(ros, dmax, lb, 30.0, [(4, 4)], 2)
    assert np.isfinite(t[allowed]).all() and not np.isfinite(t[~allowed]).any()
    with pytest.raises(SystemExit, match="make_ref_raster"):
        rfm.apply_reference_mask(codes, None, 60.0, 30.0)


def test_config_hands_over_the_decided_run():
    fm = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["fire_model"]
    assert fm["weather"] == "hourly" and fm["end_rule"] == "reference_mask"
    assert fm["export"]["duration"] == "run_end"


# --------------------------------------------------------------------------- time warp
def test_time_warp_of_and_names():
    assert rfm.time_warp_of(None, {}) == "none"
    assert rfm.time_warp_of(None, {"time_warp": "viirs_area"}) == "viirs_area"
    assert rfm.time_warp_of("none", {"time_warp": "viirs_area"}) == "none"
    with pytest.raises(SystemExit, match="time_warp must be one of"):
        rfm.time_warp_of(None, {"time_warp": "viirs_cells"})
    assert rfm.run_name("hourly", "reference_mask", "viirs_area") == "hourly_refmask_warp"
    assert rfm.run_name("hourly", "reference_mask") == "hourly_refmask"     # unwarped raster keeps its name
    assert "VIIRS area growth" in rfm.run_status("hourly", "reference_mask", "viirs_area")


def test_observed_growth_table(tmp_path):
    p = tmp_path / "overpasses.csv"
    p.write_text("k,t_end_utc,cum_cells_ha\n0,2021-07-29T11:10:00+00:00,600.0\n1,2021-07-30T10:10:00+00:00,6600.0\n",
                 encoding="utf-8")
    t, a = rfm.observed_growth_table({"ignition": {"t0_utc": "2021-07-29T10:10:00Z"}}, p)
    assert t.tolist() == [3600.0, 86400.0] and a.tolist() == [600.0, 6600.0]
    t_naive, _ = rfm.observed_growth_table({"ignition": {"t0_utc": "2021-07-29T10:10:00"}}, p)   # naive t0 = UTC
    assert t_naive.tolist() == [3600.0, 86400.0]
    with pytest.raises(SystemExit, match="make_viirs_arrival"):
        rfm.observed_growth_table({"ignition": {"t0_utc": "2021-07-29T10:10:00Z"}}, tmp_path / "missing.csv")


def test_config_warps_the_hand_over():
    fm = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["fire_model"]
    assert fm["time_warp"] == "viirs_area"


def test_quicklook_draws_cells_burned_after_72_h(tmp_path, monkeypatch):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    captured = {}
    real = plt.Axes.imshow

    def spy(self, X, *args, **kw):
        captured["img"], captured["vmax"] = np.array(X), kw.get("vmax")
        return real(self, X, *args, **kw)

    monkeypatch.setattr(plt.Axes, "imshow", spy)
    monkeypatch.setattr(rfm, "ROOT", tmp_path)
    grid = rfm.Grid.from_config(yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")))
    t = np.full(grid.shape, np.inf)
    t[0, :20] = np.linspace(0, 150 * 3600, 20)              # a warped run: cells burn until 150 h
    rfm.quicklook(grid, t, (0, 0), None, None, None, tmp_path / "q.png", "test")
    assert np.isfinite(captured["img"]).sum() == 20 and captured["vmax"] == pytest.approx(150)
