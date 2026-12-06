import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_seviri_frp as m  # noqa: E402


def test_scan_time_same_day():
    slot = pd.Timestamp("2021-07-29 10:15", tz="UTC")
    assert m.scan_time(slot, 1025) == pd.Timestamp("2021-07-29 10:25", tz="UTC")


def test_scan_time_crosses_midnight():
    slot = pd.Timestamp("2021-07-29 23:45", tz="UTC")
    assert m.scan_time(slot, 55) == pd.Timestamp("2021-07-30 00:55", tz="UTC")
