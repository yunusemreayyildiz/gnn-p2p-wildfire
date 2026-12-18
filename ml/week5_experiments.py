"""Hafta 5 deneyleri (schemas.yaml v0.1, toy_multiverse).

Çalıştırma (proje kökünden):
    python -m ml.week5_experiments raw_history --data_dir generated/toy_multiverse
    python -m ml.week5_experiments robustness  --data_dir generated/toy_multiverse

raw_history  : "Kazancı sağlayan eğilim mi (fark), yoksa geçmiş değerin kendisi mi (ham t-1, t-2)?"
robustness   : Girdilere kontrollü gürültü ve eksik gözlem eklenince zamanlı ve zamansız
               modelin PR-AUC'si nasıl bozuluyor?

Her iki deney de Hafta 4'teki düzeni izler:
- 20 senaryo, fire_id düzeyinde 5 katlı çapraz doğrulama (her turda 4 test, 4 doğrulama, 12 eğitim).
- Etiket: H = 60 s, yalnızca t anında hâlâ bağlı (etiket satırı olan) ve canlı düğümler.
- Ana ölçü PR-AUC (eşikten bağımsız). Eşik seçimi bu deneylerde gerekmez.
- Sızıntı: zamansal özellikler yalnızca geçmiş ve bugünü kullanır; ardışık olmayan adım "eksik" sayılır.
- Model: LightGBM (evaluate_baselines.py'deki ayarlarla). LightGBM kurulu değilse
  scikit-learn HistGradientBoosting'e düşer ve bunu çıktıda açıkça yazar.

Varsayımlar (Hafta 4 kodunu görmediğim için):
- Katlar: fire_id'ler fold_seed ile karıştırılıp 5 gruba bölünür; tur k'da test = grup k,
  doğrulama = grup (k+1) mod 5 (PR-AUC için kullanılmaz, yalnızca eğitim boyutunu 12'de tutar).
  Bu, Hafta 4'te kullandığın bölmeyle birebir aynı olmayabilir. Mutlak değerler biraz oynayabilir,
  kıyaslamalar aynı katlarda yapıldığı için geçerlidir.
- Eksik değerler imputasyon olmadan doğrudan modele verilir (LightGBM/HistGB NaN'i yerel işler).
- rm3 = son 3 gözlemin ortalaması ve üçü de varsa hesaplanır; biri eksikse NaN.
"""
from __future__ import annotations

import argparse
import warnings
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

try:  # LightGBM varsa onu kullan (Hafta 3-4 ile aynı model).
    from lightgbm import LGBMClassifier

    BACKEND = "lightgbm"
except ImportError:  # sandbox / LightGBM'siz ortam
    from sklearn.ensemble import HistGradientBoostingClassifier

    LGBMClassifier = None
    BACKEND = "sklearn-HistGradientBoosting (YEDEK: LightGBM bulunamadı)"

# evaluate_baselines.FEATURE_COLUMNS ile aynı 13 özellik
BASE_FEATURES = [
    "battery_j", "tx_energy_j", "hop_to_sink", "n_neighbors", "rssi_mean_dbm",
    "snr_mean_db", "pdr_window", "pkts_tx", "pkts_rx", "pkts_fwd", "pkts_drop",
    "queue_len", "latency_mean_s",
]
# Hafta 4'te zamansal özellik üretilen 7 sütun
HIST_COLS = [
    "pdr_window", "rssi_mean_dbm", "snr_mean_db", "n_neighbors", "hop_to_sink",
    "queue_len", "pkts_drop",
]
# Gürültü eklenen sürekli sinyal sütunları (sayaçlara gürültü eklenmez)
NOISY_COLS = ["rssi_mean_dbm", "snr_mean_db", "pdr_window", "latency_mean_s"]
KEYS = ["scenario_id", "node_id", "t"]


# ----------------------------------------------------------------------------
# Veri
# ----------------------------------------------------------------------------
def load_tables(data_dir: str | Path, reader: Callable = pd.read_parquet):
    """scenario_manifest, network_telemetry ve link_failure_labels tablolarını okur."""
    d = Path(data_dir)
    manifest = None
    for name in ["scenario_manifest.parquet", "manifest.parquet"]:
        if (d / name).exists():
            manifest = reader(d / name)
            break
    if manifest is None:
        for name in ["manifest.csv", "scenario_manifest.csv"]:
            if (d / name).exists():
                manifest = pd.read_csv(d / name)
                break
    if manifest is None:
        raise FileNotFoundError(f"Manifest bulunamadı: {d}")
    telemetry = reader(d / "telemetry" / "network_telemetry.parquet")
    labels = reader(d / "labels" / "link_failure_labels.parquet")
    return manifest, telemetry, labels


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype("float64")


def prepare(manifest, telemetry, labels, horizon_s: float = 60.0) -> pd.DataFrame:
    """Tüm telemetri satırlarını (geçmiş özellikleri için gerekli) etiketle birleştirir.

    `is_eval` = etiket satırı olan ve canlı düğümler (evaluate_baselines ile aynı küme).
    """
    tel = telemetry.copy()
    for c in BASE_FEATURES:
        tel[c] = _num(tel[c])
    tel["is_alive"] = tel["is_alive"].astype(bool)
    tel["t"] = tel["t"].astype("float64")

    h = pd.to_numeric(labels["horizon_s"], errors="coerce")
    lab = labels.loc[np.isclose(h, float(horizon_s), rtol=0, atol=1e-4), KEYS + ["y_disconnect"]].copy()
    if lab.empty:
        raise ValueError(f"horizon_s={horizon_s} için etiket yok.")
    lab["t"] = lab["t"].astype("float64")
    lab["y"] = lab["y_disconnect"].astype(bool).astype(int)
    lab = lab.drop(columns="y_disconnect")

    tel = tel.sort_values(KEYS).reset_index(drop=True)
    tel = tel.merge(lab, on=KEYS, how="left", validate="one_to_one")
    tel["is_eval"] = tel["y"].notna() & tel["is_alive"]
    tel = tel.merge(manifest[["scenario_id", "fire_id"]], on="scenario_id", how="left", validate="many_to_one")
    if tel["fire_id"].isna().any():
        raise ValueError("Manifest'te karşılığı olmayan scenario_id var.")
    return tel


def add_history_features(tel: pd.DataFrame) -> pd.DataFrame:
    """Geçmiş özellikleri üretir. Yalnızca geçmiş ve bugünü kullanır.

    Son ek anlamları (x = bugünkü değer):
        _l1, _l2 : ham x(t-1), x(t-2)           _d1, _d2 : x(t) - x(t-1), x(t) - x(t-2)
        _rm3     : (x(t) + x(t-1) + x(t-2)) / 3
    t-k adımı tam k*örnekleme aralığı kadar gerideyse geçerlidir; değilse (zaman boşluğu) NaN.
    `tel` (düğüm, zaman) sırasında sıralı olmalıdır.
    """
    g = tel.groupby(["scenario_id", "node_id"], sort=False)
    dt = g["t"].diff()
    cadence = float(dt[dt > 0].median())
    t = tel["t"].to_numpy(float)
    out: dict[str, np.ndarray] = {}
    for k in (1, 2):
        lag_t = g["t"].shift(k).to_numpy(float)
        ok = np.isclose(t - lag_t, k * cadence, rtol=0.05, atol=0.05 * cadence)
        for c in HIST_COLS:
            lag = np.where(ok, g[c].shift(k).to_numpy(float), np.nan)
            out[f"{c}_l{k}"] = lag
            out[f"{c}_d{k}"] = tel[c].to_numpy(float) - lag
    for c in HIST_COLS:
        out[f"{c}_rm3"] = (tel[c].to_numpy(float) + out[f"{c}_l1"] + out[f"{c}_l2"]) / 3.0
    return pd.DataFrame(out, index=tel.index)


def build_features(tel: pd.DataFrame) -> pd.DataFrame:
    """13 temel özellik + tüm geçmiş özellikleri (7 sütun x 5 türev = 35)."""
    return pd.concat([tel[BASE_FEATURES], add_history_features(tel)], axis=1)


def feature_cols(suffixes: list[str]) -> list[str]:
    return BASE_FEATURES + [f"{c}_{s}" for s in suffixes for c in HIST_COLS]


# ----------------------------------------------------------------------------
# Katlar ve model
# ----------------------------------------------------------------------------
def make_folds(manifest: pd.DataFrame, n_folds: int = 5, fold_seed: int = 0) -> list[dict]:
    """fire_id düzeyinde katlar. Tur k: test = grup k, doğrulama = grup (k+1) mod n."""
    fires = np.array(sorted(manifest["fire_id"].unique()))
    if len(fires) < n_folds:
        raise ValueError("Kat sayısı fire_id sayısından büyük.")
    groups = np.array_split(fires[np.random.default_rng(fold_seed).permutation(len(fires))], n_folds)
    folds = []
    for k in range(n_folds):
        test, val = groups[k], groups[(k + 1) % n_folds]
        train = np.concatenate([g for j, g in enumerate(groups) if j not in (k, (k + 1) % n_folds)])
        folds.append({"fold": k, "train": set(train), "val": set(val), "test": set(test)})
    return folds


def make_model(seed: int):
    if LGBMClassifier is not None:
        return LGBMClassifier(
            n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
            subsample=0.9, subsample_freq=1, colsample_bytree=0.9,
            class_weight="balanced", random_state=seed, n_jobs=-1, verbosity=-1,
        )
    return HistGradientBoostingClassifier(
        max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
        class_weight="balanced", random_state=seed,
    )


def n_seeds_effective(requested: int) -> int:
    # HistGB bu ayarlarla deterministiktir; aynı sonucu tekrar eğitmek vakit kaybı olur.
    return requested if LGBMClassifier is not None else 1


def fit_predict(Xtr: np.ndarray, ytr: np.ndarray, Xte: np.ndarray, seed: int) -> np.ndarray:
    m = make_model(seed)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m.fit(Xtr, ytr)
        return m.predict_proba(Xte)[:, 1]


def ap(y: np.ndarray, p: np.ndarray) -> float:
    return float(average_precision_score(y, p)) if 0 < y.sum() < len(y) else float("nan")


def bootstrap_ap(scen: np.ndarray, y: np.ndarray, preds: dict[str, np.ndarray],
                 n_boot: int = 1000, seed: int = 0) -> dict[str, np.ndarray]:
    """Senaryoları yerine koyarak çekip havuzlanmış PR-AUC dağılımı (Hafta 4 Tablo 4 yöntemi)."""
    uniq = np.unique(scen)
    idx = {s: np.where(scen == s)[0] for s in uniq}
    rng = np.random.default_rng(seed)
    res = {k: np.full(n_boot, np.nan) for k in preds}
    for b in range(n_boot):
        draw = rng.choice(uniq, size=len(uniq), replace=True)
        ix = np.concatenate([idx[s] for s in draw])
        if y[ix].sum() == 0 or y[ix].sum() == len(ix):
            continue
        for k, p in preds.items():
            res[k][b] = average_precision_score(y[ix], p[ix])
    return res


# ----------------------------------------------------------------------------
# Deney 1: ham geçmiş mi, eğilim mi?
# ----------------------------------------------------------------------------
FEATURE_SETS = {
    "A zamansiz (13)": [],
    "B1 yalniz d1 (1 adim fark)": ["d1"],
    "B d1+d2 (fark)": ["d1", "d2"],
    "G yalniz d2 (2 adim = 20 s once)": ["d2"],
    "C yalniz rm3 (ortalama)": ["rm3"],
    "D d1+d2+rm3 (Hafta 4, 34)": ["d1", "d2", "rm3"],
    "E1 ham t-1": ["l1"],
    "E ham t-1,t-2": ["l1", "l2"],
    "F ham t-1,t-2 + d1,d2": ["l1", "l2", "d1", "d2"],
}
# (A, B) -> "A - B" farkı raporlanır
PAIRS = [
    ("D d1+d2+rm3 (Hafta 4, 34)", "A zamansiz (13)", "Hafta 4 sonucunun yeniden uretimi"),
    ("E ham t-1,t-2", "A zamansiz (13)", "ham gecmis zamansiza gore kazandiriyor mu?"),
    ("E ham t-1,t-2", "B d1+d2 (fark)", "ham gecmis - fark (asil soru)"),
    ("F ham t-1,t-2 + d1,d2", "B d1+d2 (fark)", "farka ham degerler eklemek"),
    ("B d1+d2 (fark)", "B1 yalniz d1 (1 adim fark)", "2. adim gecmis gerekli mi?"),
    ("B1 yalniz d1 (1 adim fark)", "G yalniz d2 (2 adim = 20 s once)",
     "10 s onceki referans - 20 s onceki referans (orneklemeyi seyreltmenin kabaca etkisi)"),
    ("G yalniz d2 (2 adim = 20 s once)", "A zamansiz (13)", "20 s onceki tek referans bile kazandiriyor mu?"),
    ("D d1+d2+rm3 (Hafta 4, 34)", "B d1+d2 (fark)", "farka rm3 eklemek"),
]


def run_raw_history(args) -> None:
    manifest, telemetry, labels = load_tables(args.data_dir, reader=_reader(args))
    tel = prepare(manifest, telemetry, labels, args.horizon)
    feats = build_features(tel)
    folds = make_folds(manifest, args.n_folds, args.fold_seed)
    ev = tel["is_eval"].to_numpy()
    y_all = tel["y"].fillna(0).to_numpy(int)
    scen_all = tel["scenario_id"].to_numpy()
    fire_all = tel["fire_id"].to_numpy()
    seeds = n_seeds_effective(args.seeds)

    print(f"Model: {BACKEND}; seed sayisi: {seeds}")
    print(f"Degerlendirme satiri: {int(ev.sum()):,}, pozitif: {int(y_all[ev].sum()):,}, "
          f"senaryo: {len(np.unique(scen_all[ev]))}\n")

    rows = []
    oof = {name: np.full(len(tel), np.nan) for name in FEATURE_SETS}
    for f in folds:
        tr = ev & np.isin(fire_all, list(f["train"]))
        te = ev & np.isin(fire_all, list(f["test"]))
        for name, suf in FEATURE_SETS.items():
            cols = feature_cols(suf)
            Xtr, Xte = feats.loc[tr, cols].to_numpy(float), feats.loc[te, cols].to_numpy(float)
            ps = [fit_predict(Xtr, y_all[tr], Xte, s) for s in range(seeds)]
            for s, p in enumerate(ps):
                rows.append({"set": name, "n_features": len(cols), "fold": f["fold"], "seed": s,
                             "pr_auc": ap(y_all[te], p)})
            oof[name][te] = np.mean(ps, axis=0)
        print(f"  tur {f['fold']} tamam (test {int(te.sum())} satir, {int(y_all[te].sum())} pozitif)")

    runs = pd.DataFrame(rows)
    per_fold = runs.groupby(["set", "n_features", "fold"], as_index=False)["pr_auc"].mean()
    summ = per_fold.groupby(["set", "n_features"], sort=False)["pr_auc"].agg(["mean", "std"]).reset_index()
    summ.columns = ["set", "n_features", "pr_auc_mean", "pr_auc_std_over_folds"]

    # Eşleştirilmiş farklar: tur bazında + senaryo bootstrap'ı (havuzlanmış OOF)
    mask = ev
    boot = bootstrap_ap(scen_all[mask], y_all[mask], {k: v[mask] for k, v in oof.items()},
                        n_boot=args.n_boot, seed=args.fold_seed)
    pair_rows = []
    pf = per_fold.pivot(index="fold", columns="set", values="pr_auc")
    for a, b, why in PAIRS:
        d = pf[a] - pf[b]
        bd = boot[a] - boot[b]
        lo, hi = np.nanpercentile(bd, [2.5, 97.5])
        pair_rows.append({
            "A": a, "B": b, "soru": why,
            "tur_ortalamasi_A-B": round(float(d.mean()), 4),
            "A>B olan tur": f"{int((d > 0).sum())}/{len(d)}",
            "bootstrap_fark": round(float(np.nanmean(bd)), 4),
            "ci95_alt": round(float(lo), 4), "ci95_ust": round(float(hi), 4),
        })
    pairs = pd.DataFrame(pair_rows)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    runs.to_csv(out / "week5_raw_history_runs.csv", index=False)
    summ.round(4).to_csv(out / "week5_raw_history_summary.csv", index=False)
    pairs.to_csv(out / "week5_raw_history_pairs.csv", index=False)

    pd.set_option("display.width", 220, "display.max_columns", None, "display.max_colwidth", 60)
    print("\n=== Ozellik kumesi basina CV PR-AUC (tur ortalamasi +- tur std) ===")
    print(summ.round(3).to_string(index=False))
    print("\n=== Eslestirilmis farklar (A - B) ===")
    print(pairs.drop(columns=["soru"]).to_string(index=False))
    print("\nSorular:")
    for _, r in pairs.iterrows():
        print(f"  {r['A']}  -  {r['B']}: {r['soru']}")
    print(f"\nKaydedildi: {out.resolve()}")
    if LGBMClassifier is None:
        print("\nUYARI: Bu kosu LightGBM ile degil HistGradientBoosting yedegi ile yapildi. "
              "Hafta 4 raporuna koyacagin sayilar icin komutu LightGBM'li ortaminda tekrar calistir.")


# ----------------------------------------------------------------------------
# Deney 2: gürültü ve eksik gözlem dayanıklılığı
# ----------------------------------------------------------------------------
def corrupt(tel: pd.DataFrame, alpha: float, p_loss: float, rng: np.random.Generator,
            scale: dict[str, float]) -> pd.DataFrame:
    """Temel özelliklere bozulma uygular (is_alive, etiket ve anahtarlar bozulmaz).

    alpha  : sinyal sütunlarına N(0, (alpha * sütun_std)^2) gürültü (PDR [0,1]'e kırpılır).
    p_loss : her (düğüm, t) telemetri satırı bağımsız olarak bu olasılıkla kaybolur ve
             13 özelliğin tümü NaN olur (paket hiç ulaşmamış gibi).
    Bozulma geçmiş özellikleri hesaplanmadan ÖNCE uygulanır; böylece kayıp ve gürültü
    farklara ve ortalamalara da yansır.
    """
    out = tel[["scenario_id", "node_id", "t"] + BASE_FEATURES].copy()
    n = len(out)
    if alpha > 0:
        for c in NOISY_COLS:
            out[c] = out[c] + rng.normal(0.0, alpha * scale[c], n)
        out["pdr_window"] = out["pdr_window"].clip(0.0, 1.0)
    if p_loss > 0:
        lost = rng.random(n) < p_loss
        out.loc[lost, BASE_FEATURES] = np.nan
    return out


def run_robustness(args) -> None:
    manifest, telemetry, labels = load_tables(args.data_dir, reader=_reader(args))
    tel = prepare(manifest, telemetry, labels, args.horizon)
    folds = make_folds(manifest, args.n_folds, args.fold_seed)
    ev = tel["is_eval"].to_numpy()
    y_all = tel["y"].fillna(0).to_numpy(int)
    fire_all = tel["fire_id"].to_numpy()
    seeds = n_seeds_effective(args.seeds)

    # Gürültü ölçeği: temiz verideki canlı satırların std'si (yalnızca bozulma büyüklüğünü belirler).
    alive = tel["is_alive"].to_numpy()
    scale = {c: float(np.nanstd(tel.loc[alive, c].to_numpy(float))) for c in NOISY_COLS}
    print(f"Model: {BACKEND}; seed: {seeds}; bozulma tekrari: {args.reps}")
    print("Gurultu olcegi (temiz std): " + ", ".join(f"{c}={v:.3g}" for c, v in scale.items()) + "\n")

    feats_clean = build_features(tel)
    models = {"zamansiz (13)": feature_cols([]), "zamanli (34)": feature_cols(["d1", "d2", "rm3"])}
    levels = [("temiz", 0.0, 0.0)]
    levels += [("gurultu", a, 0.0) for a in args.noise_levels if a > 0]
    levels += [("kayip", 0.0, p) for p in args.loss_levels if p > 0]

    rows = []
    for kind, alpha, p_loss in levels:
        reps = 1 if kind == "temiz" else args.reps
        for rep in range(reps):
            rng = np.random.default_rng(1000 * (rep + 1) + int(alpha * 100) + int(p_loss * 1000))
            if kind == "temiz":
                feats_bad = feats_clean
            else:
                feats_bad = build_features(corrupt(tel, alpha, p_loss, rng, scale))
            level = alpha if kind == "gurultu" else p_loss
            for f in folds:
                tr = ev & np.isin(fire_all, list(f["train"]))
                te = ev & np.isin(fire_all, list(f["test"]))
                for mname, cols in models.items():
                    Xte = feats_bad.loc[te, cols].to_numpy(float)
                    for mode, src in [("egitim temiz", feats_clean), ("egitim ayni bozuk", feats_bad)]:
                        if kind == "temiz" and mode == "egitim ayni bozuk":
                            continue
                        Xtr = src.loc[tr, cols].to_numpy(float)
                        ps = [fit_predict(Xtr, y_all[tr], Xte, s) for s in range(seeds)]
                        rows.append({"bozulma": kind, "duzey": level, "mod": mode, "model": mname,
                                     "fold": f["fold"], "rep": rep,
                                     "pr_auc": float(np.mean([ap(y_all[te], p) for p in ps]))})
            print(f"  {kind} duzey={level:g} rep={rep} tamam")

    runs = pd.DataFrame(rows)
    # 'temiz' satırı her iki eğitim modunun başlangıcıdır
    base = runs[runs["bozulma"] == "temiz"]
    both = pd.concat([base.assign(mod="egitim temiz"), base.assign(mod="egitim ayni bozuk")])
    runs_full = pd.concat([runs[runs["bozulma"] != "temiz"], both], ignore_index=True)

    per_fold = runs_full.groupby(["bozulma", "duzey", "mod", "model", "fold"], as_index=False)["pr_auc"].mean()
    wide = per_fold.pivot_table(index=["bozulma", "duzey", "mod", "fold"], columns="model", values="pr_auc").reset_index()
    wide["zaman_kazanci"] = wide["zamanli (34)"] - wide["zamansiz (13)"]
    summ = wide.groupby(["bozulma", "duzey", "mod"], as_index=False).agg(
        zamansiz=("zamansiz (13)", "mean"), zamanli=("zamanli (34)", "mean"),
        zaman_kazanci=("zaman_kazanci", "mean"), kazanc_std_turlar=("zaman_kazanci", "std"),
        kazanc_pozitif_tur=("zaman_kazanci", lambda s: f"{int((s > 0).sum())}/{len(s)}"),
    )
    order = {"temiz": 0, "gurultu": 1, "kayip": 2}
    summ = summ.sort_values(["mod", "bozulma", "duzey"], key=lambda c: c.map(order) if c.name == "bozulma" else c)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    runs_full.to_csv(out / "week5_robustness_runs.csv", index=False)
    summ.round(4).to_csv(out / "week5_robustness_summary.csv", index=False)

    pd.set_option("display.width", 220, "display.max_columns", None)
    print("\n=== Dayaniklilik: CV PR-AUC (tur ortalamasi) ===")
    print(summ.round(3).to_string(index=False))
    print(f"\nKaydedildi: {out.resolve()}")
    if LGBMClassifier is None:
        print("\nUYARI: Bu kosu LightGBM ile degil HistGradientBoosting yedegi ile yapildi. "
              "Rapora koyacagin sayilar icin komutu LightGBM'li ortaminda tekrar calistir.")


# ----------------------------------------------------------------------------
def _reader(args) -> Callable:
    return pd.read_pickle if getattr(args, "pickle_data", False) else pd.read_parquet


def main() -> None:
    ap_ = argparse.ArgumentParser(description="Hafta 5 deneyleri")
    sub = ap_.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--data_dir", default="generated/toy_multiverse")
        p.add_argument("--horizon", type=float, default=60.0)
        p.add_argument("--n_folds", type=int, default=5)
        p.add_argument("--fold_seed", type=int, default=0)
        p.add_argument("--seeds", type=int, default=3, help="LightGBM seed sayisi (yedek modelde 1)")
        p.add_argument("--out_dir", default=".")
        p.add_argument("--pickle_data", action="store_true", help="yalnizca parquet okunamayan sandbox icin")

    p1 = sub.add_parser("raw_history")
    common(p1)
    p1.add_argument("--n_boot", type=int, default=1000)
    p2 = sub.add_parser("robustness")
    common(p2)
    p2.add_argument("--reps", type=int, default=3, help="her bozulma duzeyi icin bagimsiz bozulma tekrari")
    p2.add_argument("--noise_levels", type=float, nargs="+", default=[0.25, 0.5, 1.0])
    p2.add_argument("--loss_levels", type=float, nargs="+", default=[0.1, 0.2, 0.3, 0.5])

    args = ap_.parse_args()
    {"raw_history": run_raw_history, "robustness": run_robustness}[args.cmd](args)


if __name__ == "__main__":
    main()