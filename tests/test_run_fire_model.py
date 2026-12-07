"""scripts/run_fire_model.py: run identifiers."""
import sys
from pathlib import Path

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
