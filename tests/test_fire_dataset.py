"""End to end: synthetic world -> fire model -> nodes / fire_trace -> validate_dataset.py --fire-only."""
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import make_synthetic_fire_dataset as syn  # noqa: E402
import validate_dataset as vd  # noqa: E402
from fire_model.export import code_commit  # noqa: E402


def test_synthetic_fire_dataset_passes_fire_only_validation(tmp_path):
    summary = syn.build(tmp_path)
    assert sum(summary.values()) > 0                          # some nodes burn ...
    rep = vd.Report()
    vd.validate(tmp_path, rep, fire_only=True)
    assert rep.issues == {}                                   # no errors, no warnings
    assert vd.main([str(tmp_path), "--fire-only", "--strict"]) == 0

    ft = pd.read_parquet(tmp_path / "fire_trace.parquet")
    n_nodes = sum(len(pd.read_csv(p)) for p in (tmp_path / "nodes").glob("*.csv"))
    assert len(ft) == 2 * len(syn.FIRES) * n_nodes            # fire + random rows for every fire x node
    fails = ft.dropna(subset=["t_fail_s"]).groupby(["fire_id", "deployment_id", "failure_model"]).size()
    assert (fails.xs("fire", level=2) == fails.xs("random", level=2)).all()
    assert (ft.loc[ft.failure_model == "fire", "t_arrival_s"].dropna() <= syn.DURATION_S).all()


def test_fire_run_json(tmp_path):
    syn.build(tmp_path)
    info = json.loads((tmp_path / "fire_run.json").read_text(encoding="utf-8"))
    assert info["fire_ids"] == list(syn.FIRES) and info["deployment_ids"] == ["SD1", "SD2"]
    assert info["schema_version"] == vd.SCHEMA_VERSION and info["fire_seed"] is None
    assert info["code_commit_fire_model"] == code_commit()


def test_code_commit_format():
    c = code_commit()
    assert c == "unknown" or re.fullmatch(r"[0-9a-f]{40}(-dirty)?", c)
