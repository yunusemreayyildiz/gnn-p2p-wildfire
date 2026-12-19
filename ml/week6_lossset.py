"""Feature-set comparison under row loss (Week 5 'D' set vs. Week 6 'E' set) within the same run.

The Week 5 robustness experiment used D (d1+d2+rm3, 34 features), whereas the Week 6 augmentation
experiment used E (raw t-1, t-2, 27 features). Because the two sets were evaluated in separate
experiments, they could not be compared directly. Here, train = test degradation (Week 5
'same-corrupted training' mode), and A, D, and E are evaluated together across the same tiers.

    python -m ml.week6_lossset --data_dir generated/toy_multiverse --out_dir out
"""
import argparse
from pathlib import Path
import numpy as np, pandas as pd
from ml.week5_experiments import (NOISY_COLS, _reader, ap, build_features, corrupt, feature_cols)
from ml.week6_experiments import predict_mean, setup

SETS = {"A zamansiz (13)": [], "D d1+d2+rm3 (34)": ["d1", "d2", "rm3"], "E ham t-1,t-2 (27)": ["l1", "l2"],
        "B d1+d2 (27)": ["d1", "d2"]}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data_dir", default="generated/toy_multiverse"); p.add_argument("--horizon", type=float, default=60.0)
    p.add_argument("--n_folds", type=int, default=5); p.add_argument("--fold_seed", type=int, default=0)
    p.add_argument("--seeds", type=int, default=3); p.add_argument("--out_dir", default="."); p.add_argument("--pickle_data", action="store_true")
    p.add_argument("--reps", type=int, default=2); p.add_argument("--loss_levels", type=float, nargs="+", default=[0.1, 0.3, 0.5])
    a = p.parse_args()
    tel, folds, ev, y_all, fire_all, seeds = setup(a)
    scale = {c: float(np.nanstd(tel.loc[tel["is_alive"].to_numpy(), c].to_numpy(float))) for c in NOISY_COLS}
    rows = []
    for loss in [0.0] + a.loss_levels:
        for rep in range(1 if loss == 0 else a.reps):
            rng = np.random.default_rng(7000 + 1000 * rep + int(loss * 1000))
            fb = build_features(tel) if loss == 0 else build_features(corrupt(tel, 0.0, loss, rng, scale))
            for f in folds:
                tr = ev & np.isin(fire_all, list(f["train"])); te = ev & np.isin(fire_all, list(f["test"]))
                for name, suf in SETS.items():
                    cols = feature_cols(suf)
                    pr = predict_mean(fb.loc[tr, cols].to_numpy(float), y_all[tr], [fb.loc[te, cols].to_numpy(float)], seeds)[0]
                    rows.append({"kayip": loss, "rep": rep, "fold": f["fold"], "set": name, "pr_auc": ap(y_all[te], pr)})
        print(f"  kayip {loss} tamam")
    d = pd.DataFrame(rows).groupby(["kayip", "fold", "set"], as_index=False)["pr_auc"].mean()
    w = d.pivot_table(index=["kayip", "fold"], columns="set", values="pr_auc").reset_index()
    w["E-D"] = w["E ham t-1,t-2 (27)"] - w["D d1+d2+rm3 (34)"]; w["E-B"] = w["E ham t-1,t-2 (27)"] - w["B d1+d2 (27)"]
    s = w.groupby("kayip").agg(**{k: (k, "mean") for k in SETS}, E_D=("E-D", "mean"), E_D_pozitif_tur=("E-D", lambda x: f"{int((x>0).sum())}/{len(x)}"),
                               E_B=("E-B", "mean"), E_B_pozitif_tur=("E-B", lambda x: f"{int((x>0).sum())}/{len(x)}")).reset_index()
    out = Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    s.round(4).to_csv(out / "week6_lossset_summary.csv", index=False)
    pd.set_option("display.width", 220, "display.max_columns", None)
    print(s.round(3).to_string(index=False))
if __name__ == "__main__":
    main()