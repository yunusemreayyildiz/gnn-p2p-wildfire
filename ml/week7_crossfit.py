"""Week 7: calibration with cross-fitting.

Usage (from project root):
    python -m ml.week7_crossfit --data_dir generated/toy_multiverse --out_dir out

WHY
---
In Week 6, the calibrator (Platt/isotonic) and threshold were fit on only 4 fires in the
validation set; isotonic was unstable on that little data (6.8% more expensive than the
validation threshold at 10:1, 0/5 folds).

METHOD (per outer fold; test = that fold's 4 fires, unchanged)
------
The outer fold's train+validation fires (16) are split into 4 inner groups. For each inner
group j, the model is trained on the other 12 fires (same training size as Week 6) and
predicts on group j and test.
  - Concatenating group predictions yields out-of-fold (OOF) scores for all 16 fires: the
    calibrator and threshold are fit on 16 fires instead of 4. No fire is in the training
    set of the model that produced its score.
  - Test score = average of the 4 inner models (the calibrator is applied to this score
    distribution).
Compared strategies (cost = (ratio*FN + FP)/N):
  h6_platt_rule    : Week 6 method (train on 12 fires, Platt on 4, 1/(1+ratio) rule)
  h6_raw_thresh    : Week 6 method (raw score, threshold selected on 4 fires)
  cf_raw_thresh    : threshold selected on OOF raw scores (16 fires)
  cf_platt_rule    : Platt + 1/(1+ratio) on OOF
  cf_iso_rule      : isotonic + 1/(1+ratio) on OOF
  oracle           : best single threshold on test (reference, unusable)
Note: cf_* test scores are the average of 4 models; h6_* is a single model. To isolate the
ensemble effect itself, test PR-AUC is reported for both (ap_single, ap_cf).

HYPOTHESES (written BEFORE the run)
-----------------------------------
C1. cf_iso_rule improves substantially over isotonic in h6 (Week 6: +6.8% over validation
    threshold at 10:1); i.e., isotonic's issue was scarce calibration data. Expected: the
    gap between cf_iso and cf_platt shrinks (|diff| < 3%).
C2. The cost difference between cf_platt_rule and h6_platt_rule is small (< 3%), because
    Platt has two parameters and was already fairly stable on 4 fires. The gain shows up as
    lower fold variability (fold std).
C3. No strategy can beat "oracle"; cf strategies get closer to oracle than h6 (especially at
    20:1, the 13% gap in Week 6).
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from ml.week5_experiments import BACKEND, ap, build_features
from ml.week6_experiments import (
    MODELS, RATIOS, best_threshold, cost_at, ece_brier, fit_isotonic, fit_platt, predict_mean,
    setup, simple_policy_cost,
)


def run(args) -> None:
    tel, folds, ev, y_all, fire_all, seeds = setup(args)
    feats = build_features(tel)
    print(f"Model: {BACKEND}; seed: {seeds}; fold_seed: {args.fold_seed}; ic grup: {args.inner}")
    rows, qual = [], []
    for f in folds:
        te = ev & np.isin(fire_all, list(f["test"]))
        pool = sorted(set(f["train"]) | set(f["val"]))
        rng = np.random.default_rng(args.fold_seed * 100 + f["fold"])
        groups = np.array_split(rng.permutation(pool), args.inner)
        yt = y_all[te]
        for mname, cols in MODELS.items():
            X = feats[cols].to_numpy(float)
            # --- Hafta 6 yöntemi (aynı bölme: train 12, val 4) ---
            tr = ev & np.isin(fire_all, list(f["train"]))
            va = ev & np.isin(fire_all, list(f["val"]))
            pv6, pt6 = predict_mean(X[tr], y_all[tr], [X[va], X[te]], seeds)
            yv6 = y_all[va]
            platt6 = fit_platt(pv6, yv6)(pt6) if 0 < yv6.sum() < len(yv6) else pt6
            # --- cross-fitting ---
            oof = np.full(len(tel), np.nan)
            pt_list = []
            for j, g in enumerate(groups):
                inn_va = ev & np.isin(fire_all, list(g))
                inn_tr = ev & np.isin(fire_all, [x for x in pool if x not in set(g)])
                pv, pt = predict_mean(X[inn_tr], y_all[inn_tr], [X[inn_va], X[te]], seeds)
                oof[inn_va] = pv
                pt_list.append(pt)
            pt_cf = np.mean(pt_list, axis=0)
            m = ev & ~np.isnan(oof)
            yo, po = y_all[m], oof[m]
            platt_cf = fit_platt(po, yo)(pt_cf)
            iso_cf = fit_isotonic(po, yo)(pt_cf)
            ap_t, ap_c = ap(yt, pt6), ap(yt, pt_cf)
            for cname, ct in [("ham_h6", pt6), ("platt_h6", platt6), ("ham_cf", pt_cf),
                              ("platt_cf", platt_cf), ("iso_cf", iso_cf)]:
                e, b, _ = ece_brier(yt, ct)
                qual.append({"model": mname, "skor": cname, "fold": f["fold"], "ece": e, "brier": b})
            for ratio in RATIOS:
                simple = simple_policy_cost(yt, ratio)
                thr_h6, _ = best_threshold(y_all[va], pv6, ratio)
                thr_cf, _ = best_threshold(yo, po, ratio)
                thr_o, _ = best_threshold(yt, pt_cf, ratio)
                thr_rule = 1.0 / (1.0 + ratio)
                strat = [
                    ("h6_platt_kural", platt6, thr_rule), ("h6_ham_esik", pt6, thr_h6),
                    ("cf_ham_esik", pt_cf, thr_cf), ("cf_platt_kural", platt_cf, thr_rule),
                    ("cf_iso_kural", iso_cf, thr_rule), ("oracle", pt_cf, thr_o),
                ]
                for sname, sc, thr in strat:
                    c, fn, fp, na = cost_at(yt, sc, thr, ratio)
                    rows.append({"model": mname, "oran": ratio, "strateji": sname, "fold": f["fold"],
                                 "esik": thr, "maliyet": c, "azalma": 1 - c / simple if simple > 0 else np.nan,
                                 "ap_tekil": ap_t, "ap_cf": ap_c})
        print(f"  tur {f['fold']} tamam")

    runs = pd.DataFrame(rows)
    out = Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
    runs.to_csv(out / "week7_crossfit_runs.csv", index=False)
    summ = runs.groupby(["model", "oran", "strateji"], sort=False).agg(
        maliyet=("maliyet", "mean"), maliyet_std_tur=("maliyet", "std"), esik=("esik", "mean"),
        azalma=("azalma", "mean")).reset_index()
    summ.round(4).to_csv(out / "week7_crossfit_summary.csv", index=False)
    q = pd.DataFrame(qual).groupby(["model", "skor"], sort=False)[["ece", "brier"]].mean().round(4)
    q.to_csv(out / "week7_crossfit_quality.csv")

    # eşleştirilmiş farklar (strateji - h6_platt_kural), tur bazında
    piv = runs.pivot_table(index=["model", "oran", "fold"], columns="strateji", values="maliyet").reset_index()
    pairs = []
    for sname in ["h6_ham_esik", "cf_ham_esik", "cf_platt_kural", "cf_iso_kural", "oracle"]:
        d = piv[sname] - piv["h6_platt_kural"]
        tmp = piv[["model", "oran"]].assign(fark=d)
        for (mn, r), g in tmp.groupby(["model", "oran"]):
            base = piv[(piv["model"] == mn) & (piv["oran"] == r)]["h6_platt_kural"].mean()
            pairs.append({"model": mn, "oran": r, "strateji": sname, "fark_vs_h6_platt": g["fark"].mean(),
                          "yuzde": 100 * g["fark"].mean() / base, "daha_ucuz_tur": f"{int((g['fark'] < 0).sum())}/{len(g)}"})
    pairs = pd.DataFrame(pairs)
    pairs.round(4).to_csv(out / "week7_crossfit_pairs.csv", index=False)

    pd.set_option("display.width", 220, "display.max_columns", None)
    print("\n=== Kalibrasyon kalitesi (test, tur ortalamasi) ===")
    print(q.to_string())
    for mname in MODELS:
        print(f"\n=== Maliyet ({mname}) ===")
        print(summ[summ["model"] == mname].pivot_table(index="oran", columns="strateji", values="maliyet")
              [["h6_platt_kural", "h6_ham_esik", "cf_ham_esik", "cf_platt_kural", "cf_iso_kural", "oracle"]].round(4).to_string())
        print(f"--- tur std ({mname}) ---")
        print(summ[summ["model"] == mname].pivot_table(index="oran", columns="strateji", values="maliyet_std_tur")
              [["h6_platt_kural", "cf_platt_kural", "cf_iso_kural"]].round(4).to_string())
        print(f"--- eslestirilmis fark vs h6_platt_kural ({mname}) ---")
        print(pairs[pairs["model"] == mname].drop(columns="model").round(4).to_string(index=False))
    print("\nTest PR-AUC: tekil model vs 4'lu topluluk")
    print(runs.drop_duplicates(["model", "fold"]).groupby("model")[["ap_tekil", "ap_cf"]].mean().round(4).to_string())
    print(f"\nKaydedildi: {out.resolve()}")


def main() -> None:
    p = argparse.ArgumentParser(description="Hafta 7: cross-fitting kalibrasyon")
    p.add_argument("--data_dir", default="generated/toy_multiverse")
    p.add_argument("--horizon", type=float, default=60.0)
    p.add_argument("--n_folds", type=int, default=5)
    p.add_argument("--fold_seed", type=int, default=0)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--out_dir", default=".")
    p.add_argument("--pickle_data", action="store_true")
    p.add_argument("--inner", type=int, default=4, help="iç grup sayısı (16 yangın -> 4'er yangın)")
    run(p.parse_args())


if __name__ == "__main__":
    main()