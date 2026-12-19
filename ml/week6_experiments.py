"""Week 6 experiments (schemas.yaml v0.1, toy_multiverse).

Usage (from project root):
    python -m ml.week6_experiments calibration --data_dir generated/toy_multiverse
    python -m ml.week6_experiments augment     --data_dir generated/toy_multiverse

calibration : Model scores are not true probabilities (class_weight="balanced"). Fits
              Platt / isotonic calibration on the validation set and measures the effect
              of the 1/(1+ratio) threshold rule on test cost.
augment     : When noise and row loss are added to the training data (augmentation), how
              much does PR-AUC recover on corrupted test data, and how much do we lose
              on clean data?

Same data layout as Week 5: 20 scenarios, 5-fold CV at the fire_id level (round k: test = group k,
validation = group (k+1) mod 5), H = 60 s, alive + labeled rows only. Model, folds,
features, and the corruption function are reused as-is from week5_experiments.py.

Temporal model = raw t-1, t-2 set ("E"; Week 5 recommendation), non-temporal = 13 base features ("A").
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

from ml.week5_experiments import (
    BACKEND, LGBMClassifier, NOISY_COLS, _reader, ap, build_features, corrupt, feature_cols,
    fit_predict, load_tables, make_folds, n_seeds_effective, prepare,
)

MODELS = {"zamansiz (A, 13)": feature_cols([]), "zamanli (E, ham t-1,t-2)": feature_cols(["l1", "l2"])}
RATIOS = [1, 5, 10, 20]
THR_GRID = np.unique(np.r_[np.linspace(0.005, 0.995, 199), 0.5])


# ----------------------------------------------------------------------------
# Ortak yardımcılar
# ----------------------------------------------------------------------------
def predict_mean(Xtr, ytr, Xte_list, seeds):
    """Aynı modeli seeds kadar eğitir, her Xte için ortalama olasılık döndürür."""
    outs = [np.zeros(len(X)) for X in Xte_list]
    for s in range(seeds):
        from ml.week5_experiments import make_model
        import warnings
        m = make_model(s)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m.fit(Xtr, ytr)
            for i, X in enumerate(Xte_list):
                outs[i] += m.predict_proba(X)[:, 1] / seeds
    return outs


def cost_at(y, p, thr, ratio):
    """Satır başına maliyet = (oran*FN + FP)/N."""
    pred = p >= thr
    fn = int(np.sum((y == 1) & ~pred))
    fp = int(np.sum((y == 0) & pred))
    return (ratio * fn + fp) / len(y), fn, fp, int(pred.sum())


def best_threshold(y, p, ratio):
    costs = np.array([cost_at(y, p, t, ratio)[0] for t in THR_GRID])
    # eşitlikte en yüksek eşik (daha az alarm)
    best = np.flatnonzero(costs == costs.min())[-1]
    return float(THR_GRID[best]), float(costs[best])


def simple_policy_cost(y, ratio):
    never = ratio * y.sum() / len(y)
    always = (len(y) - y.sum()) / len(y)
    return float(min(never, always))


def ece_brier(y, p, n_bins=10):
    bins = np.minimum((p * n_bins).astype(int), n_bins - 1)
    ece, rows = 0.0, []
    for b in range(n_bins):
        m = bins == b
        if m.sum() == 0:
            continue
        conf, acc = float(p[m].mean()), float(y[m].mean())
        ece += m.mean() * abs(conf - acc)
        rows.append({"bin": b, "n": int(m.sum()), "ort_tahmin": conf, "gercek_oran": acc})
    return float(ece), float(np.mean((p - y) ** 2)), rows


def fit_platt(pv, yv):
    z = np.log(np.clip(pv, 1e-6, 1 - 1e-6) / (1 - np.clip(pv, 1e-6, 1 - 1e-6))).reshape(-1, 1)
    lr = LogisticRegression(C=1e6, max_iter=1000).fit(z, yv)

    def f(p):
        q = np.clip(p, 1e-6, 1 - 1e-6)
        return lr.predict_proba(np.log(q / (1 - q)).reshape(-1, 1))[:, 1]
    return f


def fit_isotonic(pv, yv):
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(pv, yv)
    return iso.predict


def setup(args):
    manifest, telemetry, labels = load_tables(args.data_dir, reader=_reader(args))
    tel = prepare(manifest, telemetry, labels, args.horizon)
    folds = make_folds(manifest, args.n_folds, args.fold_seed)
    ev = tel["is_eval"].to_numpy()
    y_all = tel["y"].fillna(0).to_numpy(int)
    fire_all = tel["fire_id"].to_numpy()
    return tel, folds, ev, y_all, fire_all, n_seeds_effective(args.seeds)


# ----------------------------------------------------------------------------
# Deney 1: kalibrasyon
# ----------------------------------------------------------------------------
def run_calibration(args) -> None:
    tel, folds, ev, y_all, fire_all, seeds = setup(args)
    feats = build_features(tel)
    print(f"Model: {BACKEND}; seed: {seeds}")
    rows, rel_rows = [], []
    for f in folds:
        tr = ev & np.isin(fire_all, list(f["train"]))
        va = ev & np.isin(fire_all, list(f["val"]))
        te = ev & np.isin(fire_all, list(f["test"]))
        for mname, cols in MODELS.items():
            Xtr = feats.loc[tr, cols].to_numpy(float)
            pv, pt = predict_mean(Xtr, y_all[tr], [feats.loc[va, cols].to_numpy(float),
                                                    feats.loc[te, cols].to_numpy(float)], seeds)
            yv, yt = y_all[va], y_all[te]
            cal = {"ham skor": (pv, pt)}
            if 0 < yv.sum() < len(yv):
                cal["Platt"] = tuple(fit_platt(pv, yv)(x) for x in (pv, pt))
                cal["isotonic"] = tuple(fit_isotonic(pv, yv)(x) for x in (pv, pt))
            for cname, (cv, ct) in cal.items():
                ece, brier, rel = ece_brier(yt, ct)
                for r in rel:
                    rel_rows.append({"model": mname, "kalibrasyon": cname, "fold": f["fold"], **r})
                for ratio in RATIOS:
                    simple = simple_policy_cost(yt, ratio)
                    # yöntem 1: eşik doğrulamada seçilir (Hafta 5 yöntemi)
                    thr_v, _ = best_threshold(yv, cv, ratio)
                    # yöntem 2: 1/(1+oran) kuralı (yalnızca kalibre skorlarla anlamlı)
                    thr_r = 1.0 / (1.0 + ratio)
                    # referans: test'te bilinseydi en iyi tek eşik (oracle)
                    thr_o, c_o = best_threshold(yt, ct, ratio)
                    for strat, thr in [("dogrulamada secilen esik", thr_v), ("1/(1+oran) kurali", thr_r),
                                       ("sabit 0.5", 0.5), ("oracle (test'te en iyi)", thr_o)]:
                        c, fn, fp, na = cost_at(yt, ct, thr, ratio)
                        rows.append({
                            "model": mname, "kalibrasyon": cname, "oran": ratio, "strateji": strat,
                            "fold": f["fold"], "esik": thr, "maliyet": c,
                            "basit_politika": simple, "azalma": 1 - c / simple if simple > 0 else np.nan,
                            "recall": 1 - fn / max(1, yt.sum()), "precision": (yt.sum() - fn) / max(1, na),
                            "alarm_orani": na / len(yt), "ece": ece, "brier": brier,
                        })
        print(f"  tur {f['fold']} tamam")

    runs = pd.DataFrame(rows)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    runs.to_csv(out / "week6_calibration_runs.csv", index=False)
    pd.DataFrame(rel_rows).to_csv(out / "week6_calibration_reliability.csv", index=False)

    keys = ["model", "kalibrasyon", "oran", "strateji"]
    summ = runs.groupby(keys, sort=False).agg(
        esik=("esik", "mean"), esik_min=("esik", "min"), esik_max=("esik", "max"),
        maliyet=("maliyet", "mean"), azalma=("azalma", "mean"),
        recall=("recall", "mean"), precision=("precision", "mean"), alarm=("alarm_orani", "mean"),
    ).reset_index()
    summ.round(4).to_csv(out / "week6_calibration_summary.csv", index=False)

    qual = runs.drop_duplicates(["model", "kalibrasyon", "fold"]).groupby(["model", "kalibrasyon"], sort=False)[
        ["ece", "brier"]].agg(["mean", "std"]).round(4)
    pd.set_option("display.width", 220, "display.max_columns", None)
    print("\n=== Kalibrasyon kalitesi (test, tur ortalamasi) ===")
    print(qual.to_string())
    for mname in MODELS:
        print(f"\n=== Maliyet ({mname}) ===")
        s = summ[(summ["model"] == mname)]
        piv = s.pivot_table(index=["oran", "strateji"], columns="kalibrasyon", values="maliyet", sort=False)
        print(piv.round(4).to_string())
    print(f"\nKaydedildi: {out.resolve()}")


# ----------------------------------------------------------------------------
# Deney 2: eğitimde bozulma artırma
# ----------------------------------------------------------------------------
TEST_CONDITIONS = [("temiz", 0.0, 0.0)] + [("gurultu", a, 0.0) for a in (0.25, 0.5, 1.0)] + \
                  [("kayip", 0.0, p) for p in (0.1, 0.2, 0.3, 0.5)]
# Eğitime eklenen bozuk kopyalar (temiz kopya her zaman vardır)
AUG_COPIES = [(0.25, 0.0), (0.5, 0.0), (0.0, 0.1), (0.0, 0.2), (0.0, 0.3)]


def run_augment(args) -> None:
    tel, folds, ev, y_all, fire_all, seeds = setup(args)
    alive = tel["is_alive"].to_numpy()
    scale = {c: float(np.nanstd(tel.loc[alive, c].to_numpy(float))) for c in NOISY_COLS}
    feats_clean = build_features(tel)
    print(f"Model: {BACKEND}; seed: {seeds}; test tekrari: {args.reps}")

    # Test bozulmaları: (kosul, rep) -> özellik tablosu. Eğitim bozulmaları ayrı rastgele tohumlarla.
    test_feats = {}
    for kind, a, p in TEST_CONDITIONS:
        for rep in range(1 if kind == "temiz" else args.reps):
            if kind == "temiz":
                test_feats[(kind, a, p, rep)] = feats_clean
            else:
                rng = np.random.default_rng(5000 + 1000 * rep + int(a * 100) + int(p * 1000))
                test_feats[(kind, a, p, rep)] = build_features(corrupt(tel, a, p, rng, scale))
    aug_feats = []
    for j, (a, p) in enumerate(AUG_COPIES):
        rng = np.random.default_rng(90000 + j)
        aug_feats.append(build_features(corrupt(tel, a, p, rng, scale)))

    rows = []
    for f in folds:
        tr = ev & np.isin(fire_all, list(f["train"]))
        te = ev & np.isin(fire_all, list(f["test"]))
        for mname, cols in MODELS.items():
            Xc = feats_clean.loc[tr, cols].to_numpy(float)
            X_aug = np.vstack([Xc] + [fa.loc[tr, cols].to_numpy(float) for fa in aug_feats])
            y_aug = np.concatenate([y_all[tr]] * (1 + len(aug_feats)))
            keys = list(test_feats.keys())
            Xtes = [test_feats[k].loc[te, cols].to_numpy(float) for k in keys]
            p_clean = predict_mean(Xc, y_all[tr], Xtes, seeds)
            p_aug = predict_mean(X_aug, y_aug, Xtes, seeds)
            for k, pc, pa in zip(keys, p_clean, p_aug):
                kind, a, p, rep = k
                lvl = a if kind == "gurultu" else p
                row = {"model": mname, "bozulma": kind, "duzey": lvl, "rep": rep, "fold": f["fold"],
                       "egitim_temiz": ap(y_all[te], pc), "egitim_augment": ap(y_all[te], pa)}
                # Üst referans: eğitim tam test bozulmasıyla aynı (Hafta 5 'eğitim aynı bozuk')
                if kind != "temiz":
                    Xm = test_feats[k].loc[tr, cols].to_numpy(float)
                    row["egitim_ayni_bozuk"] = ap(y_all[te], predict_mean(Xm, y_all[tr], [test_feats[k].loc[te, cols].to_numpy(float)], seeds)[0])
                else:
                    row["egitim_ayni_bozuk"] = row["egitim_temiz"]
                rows.append(row)
        print(f"  tur {f['fold']} tamam")

    runs = pd.DataFrame(rows)
    per_fold = runs.groupby(["model", "bozulma", "duzey", "fold"], as_index=False)[
        ["egitim_temiz", "egitim_augment", "egitim_ayni_bozuk"]].mean()
    per_fold["augment_kazanci"] = per_fold["egitim_augment"] - per_fold["egitim_temiz"]
    summ = per_fold.groupby(["model", "bozulma", "duzey"], sort=False).agg(
        egitim_temiz=("egitim_temiz", "mean"), egitim_augment=("egitim_augment", "mean"),
        egitim_ayni_bozuk=("egitim_ayni_bozuk", "mean"),
        augment_kazanci=("augment_kazanci", "mean"), kazanc_std=("augment_kazanci", "std"),
        kazanc_pozitif_tur=("augment_kazanci", lambda s: f"{int((s > 0).sum())}/{len(s)}"),
    ).reset_index()
    order = {"temiz": 0, "gurultu": 1, "kayip": 2}
    summ = summ.sort_values(["model", "bozulma", "duzey"], key=lambda c: c.map(order) if c.name == "bozulma" else c)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    runs.to_csv(out / "week6_augment_runs.csv", index=False)
    summ.round(4).to_csv(out / "week6_augment_summary.csv", index=False)
    pd.set_option("display.width", 220, "display.max_columns", None)
    print("\n=== Augmentation: PR-AUC (tur ortalamasi) ===")
    print(summ.round(3).to_string(index=False))
    print(f"\nKaydedildi: {out.resolve()}")


def main() -> None:
    ap_ = argparse.ArgumentParser(description="Hafta 6 deneyleri")
    sub = ap_.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--data_dir", default="generated/toy_multiverse")
        p.add_argument("--horizon", type=float, default=60.0)
        p.add_argument("--n_folds", type=int, default=5)
        p.add_argument("--fold_seed", type=int, default=0)
        p.add_argument("--seeds", type=int, default=3)
        p.add_argument("--out_dir", default=".")
        p.add_argument("--pickle_data", action="store_true")

    common(sub.add_parser("calibration"))
    p2 = sub.add_parser("augment")
    common(p2)
    p2.add_argument("--reps", type=int, default=2, help="test bozulması tekrar sayısı")
    args = ap_.parse_args()
    {"calibration": run_calibration, "augment": run_augment}[args.cmd](args)


if __name__ == "__main__":
    main()
