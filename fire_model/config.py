"""Load config.yaml, or a per-fire overlay of it.

A fire other than Marmaris 2021 has its own small config (e.g. configs/milas_2021.yaml) that names the base file
with `base:` and overrides only what differs: the event (dates, EFFIS id), the data paths, the grid, the reference
and the ignition. Everything else, in particular the frozen fire-model settings, comes from the base, so the
fires cannot drift apart.

Merge rule: mappings merge key by key, recursively; any other value (list, scalar, null) in the overlay replaces
the base value. `base` is resolved relative to the overlay file and may itself have a base.

Data directories: `paths.raw` and `paths.processed` (default data/raw and data/processed, i.e. Marmaris).
raw_dir(cfg, "firms") and processed_dir(cfg, "viirs_arrival") give the per-source directories.
"""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "config.yaml"


def merge(base: dict, over: dict) -> dict:
    """Recursive merge of `over` into a copy of `base` (see module doc)."""
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: Path | str | None = None, _seen: tuple = ()) -> dict:
    """Config at `path` (default config.yaml) with its `base` chain merged in; `base` is removed from the result."""
    path = Path(path) if path else DEFAULT
    path = path if path.is_absolute() else (Path.cwd() / path)
    path = path.resolve()
    if path in _seen:
        raise ValueError(f"config base cycle: {' -> '.join(map(str, _seen + (path,)))}")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    base = cfg.pop("base", None)
    if base is None:
        return cfg
    return merge(load_config(path.parent / base, _seen + (path,)), cfg)


def raw_dir(cfg: dict, source: str = "") -> Path:
    """Raw-data directory of the config's fire (paths.raw, default data/raw), optionally of one source."""
    d = ROOT / cfg.get("paths", {}).get("raw", "data/raw")
    return d / source if source else d


def processed_dir(cfg: dict, name: str = "") -> Path:
    """Processed-data directory of the config's fire (paths.processed, default data/processed)."""
    d = ROOT / cfg.get("paths", {}).get("processed", "data/processed")
    return d / name if name else d
