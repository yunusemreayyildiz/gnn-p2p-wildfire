"""Round-level paired cost differences for the calibration experiment (A - B, negative = A cheaper).

    python -m ml.week6_pairs out/week6_calibration_runs.csv
"""
import sys
from pathlib import Path
import numpy as np, pandas as pd

PAIRS = [
    ("Platt + 1/(1+oran)  -  ham + dogrulamada esik", ("Platt", "1/(1+oran) kurali"), ("ham skor", "dogrulamada secilen esik")),
    ("isotonic + 1/(1+oran)  -  ham + dogrulamada esik", ("isotonic", "1/(1+oran) kurali"), ("ham skor", "dogrulamada secilen esik")),
    ("Platt + 1/(1+oran)  -  ham + 1/(1+oran)", ("Platt", "1/(1+oran) kurali"), ("ham skor", "1/(1+oran) kurali")),
    ("Platt + 1/(1+oran)  -  oracle", ("Platt", "1/(1+oran) kurali"), ("Platt", "oracle (test'te en iyi)")),
]


def get(d, model, cal, strat):
    s = d[(d.model == model) & (d.kalibrasyon == cal) & (d.strateji == strat)]
    return s.pivot(index="fold", columns="oran", values="maliyet")


def main():
    d = pd.read_csv(sys.argv[1] if len(sys.argv) > 1 else "out/week6_calibration_runs.csv")
    rows = []
    for model in d.model.unique():
        for name, a, b in PAIRS:
            A, B = get(d, model, *a), get(d, model, *b)
            for r in A.columns:
                diff = A[r] - B[r]
                rows.append({"model": model, "karsilastirma": name, "oran": r,
                             "ort_fark": diff.mean(), "A_daha_ucuz_tur": f"{int((diff < 0).sum())}/{len(diff)}",
                             "goreli_%": 100 * diff.mean() / B[r].mean()})
    out = pd.DataFrame(rows)
    pd.set_option("display.width", 220, "display.max_colwidth", 60)
    print(out.round(4).to_string(index=False))
    Path("out").mkdir(exist_ok=True)
    out.round(4).to_csv("out/week6_calibration_pairs.csv", index=False)


if __name__ == "__main__":
    main()