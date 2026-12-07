"""scripts/run_fire_model.py: run identifiers and the dataset duration."""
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
