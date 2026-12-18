"""
ablation_temporal.py  (Hafta 4, Adim 1)

Soru: Zamansal bilgi, grafsiz (tabular) modellerde de kazanc sagliyor mu?

evaluate_baselines.py'daki LightGBM ve Lojistik Regresyon, ayni veri, ayni split,
ayni test satirlari ve ayni esik secimi (validasyonda F1) ile iki ozellik kumesinde
kosulur:
    base      : evaluate_baselines.FEATURE_COLUMNS (anlik)
    temporal  : base + her dugumun gecmisinden turetilmis ozellikler (fark, kayan ortalama)

Sizinti guvenceleri:
- Zamansal ozellikler yalnizca GECMIS satirlardan (t, t-1, t-2 ...) hesaplanir; gelecege bakmaz.
- Gruplama (scenario_id, node_id) icindedir, senaryolar arasi bilgi akmaz.
- Zaman bosluklari (eksik satir) sessizce bitisik sayilmaz; bosluk varsa o gecikme NaN olur.
- Olu dugum satirlari ozellik hesaplanirken kullanilir, sonra degerlendirmeden cikarilir
  (evaluate_baselines ile ayni test kumesi: ayni satirlar, ayni sira).

Bu dosyayi evaluate_baselines.py ile ayni klasore koyun (ml/ altindaysa
`python -m ml.ablation_temporal ...`).

Cikti: her model icin hem "any-alarm" hem "continuous-run" erken uyari tanimi.
Rapordaki iki dosya farkli tanim kullandigi icin ikisi de raporlanir.

Calistirma:
    python ablation_temporal.py --data-dir generated/toy_multiverse --horizon-s 60 --seeds 5
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

# Zamansal ozellik uretilecek sutunlar (schemas.yaml network_telemetry; yangin bilgisi yok).
TEMPORAL_COLS = [
    "pdr_window",
    "rssi_mean_dbm",
    "snr_mean_db",
    "n_neighbors",
    "hop_to_sink",
    "queue_len",
    "pkts_drop",
]
LAGS = (1, 2)  # fark ozellikleri: x_t - x_(t-1), x_t - x_(t-2); kayan ortalama penceresi = 3


def add_temporal_features(
    df: pd.DataFrame,
    cols: list[str] = TEMPORAL_COLS,
    lags: tuple[int, ...] = LAGS,
    tol: float = 0.05,
) -> pd.DataFrame:
    """Her (scenario_id, node_id) icin yalnizca gecmise bakan ozellikler uretir.

    Uretilen sutunlar (her col icin): <col>_d<k> (x_t - x_(t-k)) ve <col>_rm<W>
    (son W gozlemin ortalamasi, W = max(lags)+1). Sonuc, `df` ile ayni index ve ayni satir
    sirasindadir (satir sirasi LightGBM'in subsample davranisini etkiledigi icin korunur).
    """
    need = ["scenario_id", "node_id", "t", *cols]
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise ValueError(f"Eksik sutunlar: {missing}")

    work = df[need].copy()
    work["t"] = pd.to_numeric(work["t"], errors="coerce")
    for c in cols:
        work[c] = pd.to_numeric(work[c], errors="coerce")
    work["_pos"] = np.arange(len(work))
    work = work.sort_values(["scenario_id", "node_id", "t"], kind="stable")
    g = work.groupby(["scenario_id", "node_id"], sort=False)

    diffs = g["t"].diff()
    pos = diffs[diffs > 0]
    if pos.empty:
        raise ValueError("Ornekleme araligi cikarilamadi (ayni dugum icin tek gozlem?).")
    cadence = float(pos.median())

    max_lag = max(lags)
    window = max_lag + 1

    # k adim onceki gozlem yalnizca zaman farki tam k*cadence ise gecerlidir.
    valid = {}
    for k in range(1, max_lag + 1):
        gap = (work["t"] - g["t"].shift(k)).to_numpy()
        valid[k] = np.isclose(gap, k * cadence, rtol=0.0, atol=cadence * tol)

    out: dict[str, np.ndarray] = {}
    for c in cols:
        x = work[c]
        lagged = {0: x.to_numpy(dtype=float)}
        for k in range(1, max_lag + 1):
            xk = g[c].shift(k).to_numpy(dtype=float)
            lagged[k] = np.where(valid[k], xk, np.nan)
        for k in lags:
            out[f"{c}_d{k}"] = lagged[0] - lagged[k]
        stack = np.vstack([lagged[k] for k in range(window)])
        with np.errstate(all="ignore"):
            cnt = np.sum(~np.isnan(stack), axis=0)
            tot = np.nansum(stack, axis=0)
            out[f"{c}_rm{window}"] = np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)

    res = pd.DataFrame(out)
    res["_pos"] = work["_pos"].to_numpy()
    res = res.sort_values("_pos").drop(columns="_pos")
    res.index = df.index
    return res


def _import_project():
    """Proje modullerini hem duz hem paket yapisinda dene."""
    try:
        import evaluate_baselines as eb
    except ImportError:
        from ml import evaluate_baselines as eb
    try:
        from ml.metrics import compute_lead_time_metrics
    except ImportError:
        from metrics import compute_lead_time_metrics
    return eb, compute_lead_time_metrics


def run(data_dir: str, horizon_s: float, n_seeds: int, out_prefix: str) -> None:
    eb, compute_lead_time_metrics = _import_project()
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler
    from lightgbm import LGBMClassifier

    # include_dead=True: gecmis satirlar ozellik hesabinda lazim; sonra olu satirlari cikaracagiz.
    tr_all, va_all, te_all = eb.load_multiverse_splits(data_dir, horizon_s, include_dead=True)

    frames: dict[str, pd.DataFrame] = {}
    for name, f in (("train", tr_all), ("val", va_all), ("test", te_all)):
        feats = add_temporal_features(f)
        f = pd.concat([f, feats], axis=1)
        frames[name] = f.loc[f["is_alive"].astype(bool)].copy()
    tr, va, te = frames["train"], frames["val"], frames["test"]
    temporal_cols = [c for c in tr.columns if any(c.startswith(f"{b}_d") or c.startswith(f"{b}_rm")
                                                   for b in TEMPORAL_COLS)]
    base_cols = list(eb.FEATURE_COLUMNS)
    feature_sets = {"base": base_cols, "temporal": base_cols + temporal_cols}

    print(f"Test satiri: {len(te)} (evaluate_baselines ile ayni olmali), pozitif: {int(te['y_disconnect'].sum())}")
    print(f"Ozellik sayisi: base={len(base_cols)}, temporal={len(feature_sets['temporal'])}\n")

    y_tr = tr["y_disconnect"].to_numpy(dtype=np.int8)
    y_va = va["y_disconnect"].to_numpy(dtype=np.int8)
    y_te = te["y_disconnect"].to_numpy(dtype=np.int8)
    prevalence = float(y_te.mean())
    ev_base = te[["scenario_id", "node_id", "t", "t_disconnect_s"]].copy()

    def evaluate(model_name, fset, seed, prob_va, prob_te):
        thr, val_f1 = eb._threshold_for_best_f1(y_va, prob_va)
        pred = (prob_te >= thr).astype(np.int8)
        m = eb._classification_metrics(y_te, pred, prob_te)
        ev = ev_base.copy()
        ev["y_pred"] = pred
        a = eb._lead_time_metrics(ev, horizon_s=horizon_s)              # any-alarm tanimi
        c = compute_lead_time_metrics(ev.assign(y_true=y_te.astype(int)),  # continuous-run tanimi
                                      horizon_s=horizon_s)
        return {
            "Features": fset, "Model": model_name, "Seed": seed,
            "Threshold": round(thr, 3), "Val F1": round(val_f1, 4),
            "FAR": m["FAR (FPR)"], "Precision": m["Precision"], "Recall": m["Recall"],
            "F1": m["F1"], "AP": m["AP"], "Lift": m["AP"] / prevalence,
            "Events": a["Events"],
            "Det (any-alarm)": a["Detection rate"], "Lead any (s)": a["Avg lead (s)"],
            "Det (continuous)": c["detection_rate"], "Lead cont (s)": c["avg_lead_time_s"],
        }

    rows = []
    seeds = [eb.RANDOM_SEED] + list(range(max(0, n_seeds - 1)))  # ilk seed 42: baseline ile birebir
    importances = None
    for fset, cols in feature_sets.items():
        # Lojistik Regresyon (deterministik, tek kosum)
        lr = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("classifier", LogisticRegression(max_iter=2000, class_weight="balanced",
                                              random_state=eb.RANDOM_SEED)),
        ])
        lr.fit(tr[cols], y_tr)
        rows.append(evaluate("LogReg", fset, eb.RANDOM_SEED,
                             lr.predict_proba(va[cols])[:, 1], lr.predict_proba(te[cols])[:, 1]))

        # LightGBM (evaluate_baselines ile ayni hiperparametreler; seed degisir)
        imp = SimpleImputer(strategy="median").fit(tr[cols])
        Xtr, Xva, Xte = imp.transform(tr[cols]), imp.transform(va[cols]), imp.transform(te[cols])
        for seed in seeds:
            lgbm = LGBMClassifier(
                n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
                subsample=0.9, subsample_freq=1, colsample_bytree=0.9,
                class_weight="balanced", random_state=seed, n_jobs=-1, verbosity=-1,
            )
            lgbm.fit(Xtr, y_tr)
            rows.append(evaluate("LightGBM", fset, seed,
                                 lgbm.predict_proba(Xva)[:, 1], lgbm.predict_proba(Xte)[:, 1]))
            if fset == "temporal" and seed == eb.RANDOM_SEED:
                try:
                    names = list(imp.get_feature_names_out(cols))
                except Exception:
                    names = [f"f{i}" for i in range(Xtr.shape[1])]
                gain = lgbm.booster_.feature_importance(importance_type="gain")
                importances = pd.Series(gain, index=names).sort_values(ascending=False)

    runs = pd.DataFrame(rows)
    metric_cols = ["Threshold", "FAR", "Precision", "Recall", "F1", "AP", "Lift",
                   "Det (any-alarm)", "Lead any (s)", "Det (continuous)", "Lead cont (s)"]
    summary = runs.groupby(["Model", "Features"])[metric_cols].agg(["mean", "std"]).round(3)

    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 250)
    print("=" * 100)
    print(f"ZAMANSAL OZELLIK ABLATION (H={horizon_s:g}s, test pozitif orani {prevalence:.2%})")
    print("=" * 100)
    print(runs.round(3).to_string(index=False))
    print("\nOrtalama / std (LightGBM icin seedler arasi; LogReg tek kosum):")
    print(summary.to_string())
    if importances is not None:
        print("\nLightGBM (temporal, seed 42) en onemli 12 ozellik (gain):")
        print((importances / importances.sum()).head(12).round(3).to_string())

    runs.to_csv(f"{out_prefix}_runs.csv", index=False)
    summary.to_csv(f"{out_prefix}_summary.csv")
    print(f"\nKaydedildi: {out_prefix}_runs.csv, {out_prefix}_summary.csv")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="generated/toy_multiverse")
    ap.add_argument("--horizon-s", type=float, default=60.0)
    ap.add_argument("--seeds", type=int, default=5, help="LightGBM seed sayisi (ilki 42)")
    ap.add_argument("--out-prefix", default="ablation_temporal")
    a = ap.parse_args()
    run(a.data_dir, a.horizon_s, a.seeds, a.out_prefix)