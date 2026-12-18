"""Hafta 5 karar notu için analizler (schemas.yaml v0.1, toy_multiverse).

Çalıştırma (proje kökünden):
    python -m ml.week5_decision --data_dir generated/toy_multiverse

Cevaplanan sorular:
  1. Maliyet  : Bir kaçırılan kopma (FN), bir yanlış alarma (FP) kadar mı, 5, 10, 20 kat mı pahalı?
                Her oranda hangi eşik en ucuz, ve o eşik fold'lar arasında ne kadar oynuyor?
  2. Eşik     : Eşik DOĞRULAMA kümesinde seçilir, TEST kümesinde uygulanır (dürüst maliyet).
                "Test'te en iyi eşik" yalnızca üst sınır olarak raporlanır.
  3. Erken uyarı : Kopmaların kaçı, kopmadan en az L saniye önce uyarılıyor? (L = 10, 20, 30, 60)
  4. Ufuk (H) ve örnekleme aralığı: PR-AUC, H = 60/120 s ve telemetri 10/20/30 s'de nasıl değişiyor?

Tasarım notları:
- Katlar, ml.week5_experiments.make_folds ile aynıdır (tur k: test = grup k, doğrulama = grup k+1).
  Doğrulama senaryoları eğitime girmez; eşik seçimi için ayrılmıştır.
- Maliyet = (oran * FN + FP) / değerlendirme satırı sayısı. Her iki hata aynı birimde sayıldığı için
  yalnızca ORAN anlamlıdır (mutlak değer sıfırdan görecelidir). Değerlendirme: canlı ve hâlâ bağlı düğüm satırları.
- "Önemli azalma" = 1 - maliyet / min(hiç alarm verme, hep alarm ver). 0 = alarm sisteminin değeri yok.
- Örnekleme aralığı deneyinde telemetri seyreltilir (her 2. ya da 3. adım), özellikler seyreltilmiş
  veriden yeniden üretilir ve değerlendirme aynı satırlarda yapılır. Tam örnekleme ile model eğitilir,
  yalnızca aynı satırlarda ölçülür; böylece kıyas adildir (eğitim satırı sayısı farklıdır, bu da kıyası
  seyreltmeden yana hafifçe olumsuz yapar).
- PR-AUC farklı H'lerde doğrudan kıyaslanmaz (pozitif oranı değişir); "lift = PR-AUC / pozitif oranı" da verilir.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from ml.week5_experiments import (
    BACKEND, KEYS, LGBMClassifier, _reader, ap, build_features, feature_cols, fit_predict,
    load_tables, make_folds, n_seeds_effective, prepare,
)

MODELS = {"A zamansiz (13)": [], "E ham t-1,t-2": ["l1", "l2"]}
GRID = np.round(np.linspace(0.01, 0.99, 99), 2)
RATIOS = [1, 5, 10, 20]
LEADS = [0, 10, 20, 30, 60]


# ----------------------------------------------------------------------------
# Veri
# ----------------------------------------------------------------------------
def prepare_with_td(manifest, telemetry, labels, horizon: float) -> pd.DataFrame:
    """prepare() + gerçek kopma zamanı `td` (yalnızca y=1 satırlarında dolu)."""
    tel = prepare(manifest, telemetry, labels, horizon)
    h = pd.to_numeric(labels["horizon_s"], errors="coerce")
    lab = labels.loc[np.isclose(h, float(horizon), rtol=0, atol=1e-4), KEYS + ["t_disconnect_s"]].copy()
    lab["t"] = lab["t"].astype("float64")
    lab = lab.rename(columns={"t_disconnect_s": "td"})
    tel = tel.merge(lab, on=KEYS, how="left", validate="one_to_one")
    tel.loc[tel["y"] != 1, "td"] = np.nan
    return tel


def _cadence(tel: pd.DataFrame) -> float:
    dt = tel.groupby(["scenario_id", "node_id"], sort=False)["t"].diff()
    return float(dt[dt > 0].median())


def thin_mask(tel: pd.DataFrame, mult: int) -> np.ndarray:
    step = np.rint(tel["t"].to_numpy(float) / _cadence(tel)).astype(int)
    return (step % mult) == 0


# ----------------------------------------------------------------------------
# Tahminler
# ----------------------------------------------------------------------------
def fold_predictions(tel: pd.DataFrame, folds: list[dict], seeds: int) -> dict[str, list[dict]]:
    """Her tur için doğrulama ve test tahminleri (satır konumu = tel'in 0..n-1 sırası)."""
    ev = tel["is_eval"].to_numpy()
    y = tel["y"].fillna(0).to_numpy(int)
    fire = tel["fire_id"].to_numpy()
    feats = build_features(tel)
    out: dict[str, list[dict]] = {m: [] for m in MODELS}
    for f in folds:
        tr = ev & np.isin(fire, list(f["train"]))
        va = ev & np.isin(fire, list(f["val"]))
        te = ev & np.isin(fire, list(f["test"]))
        for m, suf in MODELS.items():
            cols = feature_cols(suf)
            Xev = np.vstack([feats.loc[va, cols].to_numpy(float), feats.loc[te, cols].to_numpy(float)])
            ps = np.mean([fit_predict(feats.loc[tr, cols].to_numpy(float), y[tr], Xev, s)
                          for s in range(seeds)], axis=0)
            nva = int(va.sum())
            out[m].append({"fold": f["fold"], "va": np.flatnonzero(va), "te": np.flatnonzero(te),
                           "p_va": ps[:nva], "p_te": ps[nva:]})
    return out


def pr_auc_by_fold(tel: pd.DataFrame, preds: list[dict], row_mask: np.ndarray | None = None) -> list[float]:
    y = tel["y"].fillna(0).to_numpy(int)
    res = []
    for r in preds:
        keep = np.ones(len(r["te"]), bool) if row_mask is None else row_mask[r["te"]]
        res.append(ap(y[r["te"]][keep], r["p_te"][keep]))
    return res


# ----------------------------------------------------------------------------
# Maliyet, eşik, erken uyarı
# ----------------------------------------------------------------------------
def _counts(y: np.ndarray, p: np.ndarray, thr: float) -> tuple[int, int, int, int]:
    alarm = p >= thr
    pos = y == 1
    return (int((alarm & pos).sum()), int((alarm & ~pos).sum()),
            int((~alarm & pos).sum()), int((~alarm & ~pos).sum()))


def choose_threshold(y: np.ndarray, p: np.ndarray, ratio: float) -> float:
    """Doğrulama kümesinde maliyeti en düşük eşik. Eşit çıkanların ortancası (kararlılık için)."""
    if y.sum() == 0:
        return 0.5
    cost = np.array([ratio * c[2] + c[1] for c in (_counts(y, p, t) for t in GRID)])
    best = np.flatnonzero(cost == cost.min())
    return float(GRID[best[len(best) // 2]])


def cost_and_lead(tel: pd.DataFrame, model: str, preds: list[dict], horizon: float):
    y = tel["y"].fillna(0).to_numpy(int)
    scen = tel["scenario_id"].to_numpy()
    node = tel["node_id"].to_numpy()
    tvec = tel["t"].to_numpy(float)
    td = tel["td"].to_numpy(float)
    cost_rows, curve_rows, lead_rows = [], [], []

    te_all = np.concatenate([r["te"] for r in preds])
    n, pos = len(te_all), int(y[te_all].sum())

    for ratio in RATIOS:
        tp = fp = fn = tn = 0
        thr_list, df_parts = [], []
        for r in preds:
            thr = choose_threshold(y[r["va"]], r["p_va"], ratio)
            thr_list.append(thr)
            c = _counts(y[r["te"]], r["p_te"], thr)
            tp, fp, fn, tn = tp + c[0], fp + c[1], fn + c[2], tn + c[3]
            df_parts.append(pd.DataFrame({
                "scen": scen[r["te"]], "node": node[r["te"]], "t": tvec[r["te"]],
                "y": y[r["te"]], "td": td[r["te"]], "alarm": r["p_te"] >= thr,
            }))
        cost = (ratio * fn + fp) / n
        trivial = min(ratio * pos, n - pos) / n
        # Eşiği doğrudan test'te seçmenin (ulaşılamaz) alt sınırı ve havuzlanmış eğri
        pooled = []
        for thr in GRID:
            cc = [_counts(y[r["te"]], r["p_te"], thr) for r in preds]
            tpg, fpg, fng = (sum(c[i] for c in cc) for i in (0, 1, 2))
            cg = (ratio * fng + fpg) / n
            pooled.append(cg)
            curve_rows.append({
                "horizon_s": horizon, "model": model, "oran_FN_FP": ratio, "esik": float(thr),
                "maliyet_satir_basina": cg,
                "recall": tpg / pos if pos else np.nan,
                "precision": tpg / (tpg + fpg) if (tpg + fpg) else np.nan,
            })
        cost_rows.append({
            "horizon_s": horizon, "model": model, "oran_FN_FP": ratio,
            "esik_ort": float(np.mean(thr_list)), "esik_min": float(min(thr_list)), "esik_maks": float(max(thr_list)),
            "recall": tp / pos if pos else np.nan,
            "precision": tp / (tp + fp) if (tp + fp) else np.nan,
            "alarm_orani": (tp + fp) / n,
            "maliyet": cost, "en_iyi_trivial": trivial,
            "azalma_vs_trivial": 1 - cost / trivial if trivial > 0 else np.nan,
            "oracle_esik": float(GRID[int(np.argmin(pooled))]), "oracle_maliyet": float(min(pooled)),
        })

        # Erken uyarı: olay = (senaryo, düğüm) çiftinin gerçek kopması
        d = pd.concat(df_parts, ignore_index=True)
        d = d[d["y"] == 1].assign(lead=lambda x: x["td"] - x["t"])
        d["lead_alarm"] = d["lead"].where(d["alarm"])
        ev = d.groupby(["scen", "node"])["lead_alarm"].max()  # alarm verilen en erken satırın uyarı süresi
        for L in [l for l in LEADS if l < horizon]:  # L >= H anlamsız: etiket penceresi H ile sınırlı
            lead_rows.append({
                "horizon_s": horizon, "model": model, "oran_FN_FP": ratio, "min_uyari_s": L,
                "olay_sayisi": int(len(ev)), "uyarilan_oran": float((ev >= L).sum() / len(ev)) if len(ev) else np.nan,
                "medyan_uyari_s": float(ev.median()) if ev.notna().any() else np.nan,
            })
    return cost_rows, curve_rows, lead_rows


# ----------------------------------------------------------------------------
def main() -> None:
    ap_ = argparse.ArgumentParser(description="Hafta 5 karar notu analizleri")
    ap_.add_argument("--data_dir", default="generated/toy_multiverse")
    ap_.add_argument("--horizons", type=float, nargs="+", default=[60.0, 120.0])
    ap_.add_argument("--intervals", type=int, nargs="+", default=[2, 3], help="seyreltme çarpanı (2 -> 20 s)")
    ap_.add_argument("--n_folds", type=int, default=5)
    ap_.add_argument("--fold_seed", type=int, default=0)
    ap_.add_argument("--seeds", type=int, default=3)
    ap_.add_argument("--out_dir", default=".")
    ap_.add_argument("--pickle_data", action="store_true", help="yalnizca parquet okunamayan sandbox icin")
    args = ap_.parse_args()

    manifest, telemetry, labels = load_tables(args.data_dir, reader=_reader(args))
    folds = make_folds(manifest, args.n_folds, args.fold_seed)
    seeds = n_seeds_effective(args.seeds)
    print(f"Model: {BACKEND}; seed: {seeds}\n")

    cost_all, curve_all, lead_all, hi_rows = [], [], [], []
    for H in args.horizons:
        tel = prepare_with_td(manifest, telemetry, labels, H)
        ev = tel["is_eval"].to_numpy()
        prev = float(tel.loc[ev, "y"].mean())
        cad = _cadence(tel)
        print(f"H={H:g} s: degerlendirme satiri {int(ev.sum()):,}, pozitif orani {prev:.3f}")

        preds = fold_predictions(tel, folds, seeds)
        for m in MODELS:
            c, cu, le = cost_and_lead(tel, m, preds[m], H)
            cost_all += c; curve_all += cu; lead_all += le
            for mult in [1] + list(args.intervals):
                row_mask = thin_mask(tel, mult) if mult > 1 else None
                vals = pr_auc_by_fold(tel, preds[m], row_mask)
                hi_rows.append({"horizon_s": H, "ornekleme_s": cad * mult, "model": m,
                                "egitim": "tam ornekleme (10 s), ayni satirlarda olculdu" if mult > 1 else "tam ornekleme",
                                "pr_auc": float(np.nanmean(vals)), "pr_auc_std": float(np.nanstd(vals, ddof=1)),
                                "pozitif_orani": prev, "lift": float(np.nanmean(vals)) / prev})

        # Seyreltilmiş telemetriyle eğitilen model (yalnızca birincil ufukta)
        if H == args.horizons[0]:
            for mult in args.intervals:
                tt = tel[thin_mask(tel, mult)].reset_index(drop=True)
                pt = fold_predictions(tt, folds, seeds)
                prev_t = float(tt.loc[tt["is_eval"], "y"].mean())
                for m in MODELS:
                    vals = pr_auc_by_fold(tt, pt[m])
                    hi_rows.append({"horizon_s": H, "ornekleme_s": cad * mult, "model": m,
                                    "egitim": f"seyreltilmis veriyle egitildi ({cad * mult:g} s)",
                                    "pr_auc": float(np.nanmean(vals)), "pr_auc_std": float(np.nanstd(vals, ddof=1)),
                                    "pozitif_orani": prev_t, "lift": float(np.nanmean(vals)) / prev_t})
        print(f"  H={H:g} tamam")

    cost, curve = pd.DataFrame(cost_all), pd.DataFrame(curve_all)
    lead, hi = pd.DataFrame(lead_all), pd.DataFrame(hi_rows)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cost.round(4).to_csv(out / "week5_decision_cost.csv", index=False)
    curve.round(5).to_csv(out / "week5_decision_curve.csv", index=False)
    lead.round(4).to_csv(out / "week5_decision_lead.csv", index=False)
    hi.round(4).to_csv(out / "week5_decision_horizon_interval.csv", index=False)

    pd.set_option("display.width", 230, "display.max_columns", None)
    h0 = args.horizons[0]
    print(f"\n=== 1-2) Maliyet (H={h0:g} s; esik dogrulamada secildi, testte uygulandi) ===")
    print(cost[cost["horizon_s"] == h0][["model", "oran_FN_FP", "esik_ort", "esik_min", "esik_maks", "recall",
                                         "precision", "alarm_orani", "maliyet", "en_iyi_trivial",
                                         "azalma_vs_trivial"]].round(3).to_string(index=False))
    print(f"\n=== 3) Erken uyari (H={h0:g} s): kopmalarin kaci en az L s once uyarildi ===")
    lw = lead[(lead["horizon_s"] == h0) & lead["oran_FN_FP"].isin([5, 10])]
    print(lw.pivot_table(index=["model", "oran_FN_FP"], columns="min_uyari_s", values="uyarilan_oran").round(3).to_string())
    print("\n=== 4) Ufuk ve ornekleme araligi ===")
    print(hi.round(3).to_string(index=False))
    print(f"\nKaydedildi: {out.resolve()}")
    if LGBMClassifier is None:
        print("\nUYARI: Bu kosu LightGBM ile degil HistGradientBoosting yedegi ile yapildi. "
              "Rapora koyacagin sayilar icin komutu LightGBM'li ortaminda tekrar calistir.")


if __name__ == "__main__":
    main()