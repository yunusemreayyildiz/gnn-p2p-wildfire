"""fire_model/config.py: config overlays for fires other than Marmaris."""
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fire_model.config import load_config, merge, processed_dir, raw_dir  # noqa: E402


def test_merge_is_recursive_for_mappings_only():
    base = {"a": {"x": 1, "y": [1, 2]}, "b": 1, "c": {"k": 1}}
    out = merge(base, {"a": {"y": [3]}, "c": None, "d": 2})
    assert out == {"a": {"x": 1, "y": [3]}, "b": 1, "c": None, "d": 2}
    assert base["a"]["y"] == [1, 2]                                    # base not modified


def test_default_config_is_marmaris_with_default_paths():
    cfg = load_config()
    assert cfg["event"]["id"] == "MAR2021" and "base" not in cfg
    assert raw_dir(cfg, "firms") == ROOT / "data/raw/firms"
    assert processed_dir(cfg, "viirs_arrival") == ROOT / "data/processed/viirs_arrival"


def test_milas_overlay_keeps_the_frozen_fire_model_settings():
    base, milas = load_config(), load_config(ROOT / "configs/milas_2021.yaml")
    assert milas["event"]["id"] == "MIL2021" and milas["event"]["effis_id"] == "51941"
    assert raw_dir(milas) == ROOT / "data/raw/milas_2021"
    frozen = ("fuel_lookup", "moisture_scenario", "wind_adjustment_factor", "stencil_radius", "weather")
    for k in frozen:                                                   # docs/milas-holdout-plan.md, section 2
        assert milas["fire_model"][k] == base["fire_model"][k], k
    assert milas["fire_model"]["end_rule"] == "none"                   # no reference mask: hold-out stays blind
    assert milas["fire_model"]["time_warp"] == "none"                  # no VIIRS area warp
    assert milas["fire_model"]["export"]["fire_id"].startswith("MIL2021")
    assert milas["fire_model"]["export"]["deployment"] == base["fire_model"]["export"]["deployment"]


def test_base_chain_and_cycle(tmp_path):
    (tmp_path / "a.yaml").write_text(yaml.safe_dump({"x": 1, "n": {"p": 1}}), encoding="utf-8")
    (tmp_path / "b.yaml").write_text(yaml.safe_dump({"base": "a.yaml", "n": {"q": 2}}), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(yaml.safe_dump({"base": "b.yaml", "x": 3}), encoding="utf-8")
    assert load_config(tmp_path / "c.yaml") == {"x": 3, "n": {"p": 1, "q": 2}}
    (tmp_path / "d.yaml").write_text(yaml.safe_dump({"base": "e.yaml"}), encoding="utf-8")
    (tmp_path / "e.yaml").write_text(yaml.safe_dump({"base": "d.yaml"}), encoding="utf-8")
    with pytest.raises(ValueError, match="cycle"):
        load_config(tmp_path / "d.yaml")
