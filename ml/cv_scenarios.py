"""
cv_scenarios.py  (Hafta 4, Adim 5)

Soru: Hafta 4'te gordugumuz kucuk farklar (ornegin SAGEGRU - GRU ~ +0.01 AP, komsu
ozellikleri ~ +0.008 AP) SENARYO DEGISKENLIGI icinde kaybolur mu?
Tek test kumesi yalnizca 4 senaryodan olusuyor; seed'ler yalnizca model rastgeleligini olcer.

Yontem: senaryo (fire_id) duzeyinde K-katli capraz dogrulama.
  - fire_id'ler karistirilip K gruba bolunur (20 senaryo, K=5 -> 4'er senaryo).
  - Katman f:  TEST = grup f,  VAL = grup (f+1) % K,  TRAIN = kalanlar (12 senaryo).
    Boyutlar orijinal 12/4/4 bolmeyle ayni. Her senaryo tam bir kez test olur.
  - Ayni fire_id asla iki parcaya dusmez (sizinti yok).
  - Olcekleyici (scaler) ve esik yalnizca o katmanin train / val verisinden ogrenilir.

Modeller (hepsi ayni katmanlarda, ayni esik secimiyle):
    LGB-base13        LightGBM, anlik 13 ozellik                (zamansiz)
    LGB-temporal      + gecmisten fark/ortalama ozellikleri      (zamanli)
    LGB-temporal+nbr  + komsu ozetleri                          (zamanli + elle graf)
    GRU-K<k>          grafsiz GRU                               (torch)
    MLPK-K<k>         grafsiz duz MLP, K adim                   (torch, istege bagli)
    SAGEGRU-K<k>      GRU + GraphSAGE                           (torch)

Cikti:
  1) Katman basina AP tablosu ve model ortalamasi +- std (katmanlar arasi)
  2) Ciftli (paired) farklar: ortalama fark, kac katmanda pozitif, eslesmis t
  3) Out-of-fold tahminlerle (20 senaryonun hepsi tam bir kez test) SENARYO BOOTSTRAP:
     AP farki icin %95 aralik ve P(fark > 0)
  4) Esik bazli metrikler (F1 esigi validasyondan), yalnizca bilgi icin
Dosyalar: <prefix>_folds.csv (katman x model x seed metrikleri), <prefix>_oof.csv (tahminler)

Calistirma (proje kokunden):
    python -m ml.cv_scenarios --data_dir generated/toy_multiverse --horizon 60

Hizli deneme:  --folds 5 --max_folds 1 --seeds 1 --boot 100
Yalnizca LightGBM:  --no_torch      Yalnizca torch:  --no_lgb
"""
from __future__ import annotations

import argparse
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

KEY = ["scenario_id", "node_id", "t"]
THR_GRID = np.arange(0.10, 0.9901, 0.01)


# ----------------------------------------------------------------------------------------
# Saf yardimcilar (torch / lightgbm gerektirmez; ayri test edilebilir)
# ----------------------------------------------------------------------------------------
def make_folds(fire_ids, n_folds: int, seed: int) -> list[dict]:
    """fire_id'leri n_folds gruba boler; her katman icin train/val/test fire_id listeleri."""
    ids = sorted(set(map(str, fire_ids)))
    if len(ids) < max(3, n_folds):
        raise ValueError(f"{len(ids)} fire_id, {n_folds} katman icin yetersiz.")
    rng = np.random.RandomState(seed)
    ids = list(rng.permutation(ids))
    groups = [list(g) for g in np.array_split(np.array(ids, dtype=object), n_folds)]
    out = []
    for f in range(n_folds):
        te, va = groups[f], groups[(f + 1) % n_folds]
        tr = [i for g in range(n_folds) if g not in (f, (f + 1) % n_folds) for i in groups[g]]
        out.append({"fold": f, "train": tr, "val": list(va), "test": list(te)})
    return out


def average_precision(y, s) -> float:
    """sklearn.average_precision_score ile ayni tanim (esit skorlar tek esik sayilir)."""
    y = np.asarray(y).astype(int)
    s = np.asarray(s, dtype=float)
    n_pos = int(y.sum())
    if n_pos == 0:
        return float("nan")
    order = np.argsort(-s, kind="mergesort")
    ys, ss = y[order], s[order]
    tp = np.cumsum(ys)
    fp = np.cumsum(1 - ys)
    last = np.r_[np.where(np.diff(ss) != 0)[0], len(ss) - 1]
    tp, fp = tp[last], fp[last]
    prec = tp / (tp + fp)
    rec = tp / n_pos
    return float(np.sum(np.diff(np.r_[0.0, rec]) * prec))


def _confusion(y, pred):
    y = np.asarray(y).astype(int)
    pred = np.asarray(pred).astype(int)
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    tn = int(((pred == 0) & (y == 0)).sum())
    return tp, fp, fn, tn


def best_f1_threshold(y_val, p_val, grid=THR_GRID) -> tuple[float, float]:
    best_t, best_f = 0.5, -1.0
    for t in grid:
        tp, fp, fn, _ = _confusion(y_val, np.asarray(p_val) >= t)
        f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
        if f1 > best_f + 1e-12:
            best_t, best_f = float(t), f1
    return best_t, best_f


def evaluate_fold_model(pv: pd.DataFrame, pt: pd.DataFrame, horizon_s: float, lead_fn) -> dict:
    """pv/pt: scenario_id,node_id,t,y_true,t_disconnect_s,p. Esik val'de secilir, test'te olculur."""
    thr, val_f1 = best_f1_threshold(pv["y_true"].to_numpy(), pv["p"].to_numpy())
    y = pt["y_true"].to_numpy().astype(int)
    p = pt["p"].to_numpy(dtype=float)
    pred = (p >= thr).astype(int)
    tp, fp, fn, tn = _confusion(y, pred)
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else float("nan")
    f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
    far = fp / (fp + tn) if (fp + tn) else float("nan")
    ev = pt[["scenario_id", "node_id", "t", "t_disconnect_s"]].copy()
    ev["y_true"] = y
    ev["y_pred"] = pred
    lt = lead_fn(ev, horizon_s=float(horizon_s))
    return {
        "N": len(pt), "N_Pos": int(y.sum()), "Prevalence": float(y.mean()),
        "Threshold": round(thr, 3), "Val F1": round(val_f1, 4),
        "AP": average_precision(y, p), "F1": f1, "Precision": prec, "Recall": rec, "FAR": far,
        "Det Rate": lt["detection_rate"], "Avg Lead (s)": lt["avg_lead_time_s"],
        "Events": lt["n_failing_nodes"],
    }


def paired_table(folds_df: pd.DataFrame, pairs: list[tuple[str, str]]) -> pd.DataFrame:
    """Katman bazinda eslesmis AP farklari (A - B)."""
    ap = folds_df.groupby(["Fold", "Model"])["AP"].mean().unstack("Model")
    rows = []
    for a, b in pairs:
        if a not in ap or b not in ap:
            continue
        d = (ap[a] - ap[b]).dropna()
        n = len(d)
        sd = float(d.std(ddof=1)) if n > 1 else float("nan")
        t = float(d.mean() / (sd / np.sqrt(n))) if n > 1 and sd > 0 else float("nan")
        rows.append({"A - B": f"{a}  -  {b}", "Ort. fark": d.mean(), "Std": sd,
                     "Katman (A>B)": f"{int((d > 0).sum())}/{n}", "Eslesmis t": t,
                     "Min": d.min(), "Max": d.max()})
    return pd.DataFrame(rows)


def scenario_bootstrap(wide: pd.DataFrame, models: list[str], pairs, n_boot: int, seed: int = 0):
    """wide: scenario_id, y_true, <model>=olasilik (out-of-fold). Senaryolar yerine koyarak orneklenir."""
    rng = np.random.RandomState(seed)
    scen = wide["scenario_id"].to_numpy()
    uniq = np.unique(scen)
    idx_of = {s: np.where(scen == s)[0] for s in uniq}
    y = wide["y_true"].to_numpy().astype(int)
    P = {m: wide[m].to_numpy(dtype=float) for m in models}
    point = {m: average_precision(y, P[m]) for m in models}
    aps = {m: np.empty(n_boot) for m in models}
    for b in range(n_boot):
        samp = rng.choice(uniq, size=len(uniq), replace=True)
        idx = np.concatenate([idx_of[s] for s in samp])
        yb = y[idx]
        for m in models:
            aps[m][b] = average_precision(yb, P[m][idx])
    ci_rows = [{"Model": m, "AP (OOF, havuz)": point[m],
                "%95 alt": np.nanpercentile(aps[m], 2.5), "%95 ust": np.nanpercentile(aps[m], 97.5)}
               for m in models]
    diff_rows = []
    for a, b in pairs:
        if a not in aps or b not in aps:
            continue
        d = aps[a] - aps[b]
        diff_rows.append({"A - B": f"{a}  -  {b}", "Nokta fark": point[a] - point[b],
                          "%95 alt": np.nanpercentile(d, 2.5), "%95 ust": np.nanpercentile(d, 97.5),
                          "P(fark>0)": float(np.nanmean(d > 0))})
    return pd.DataFrame(ci_rows), pd.DataFrame(diff_rows)


def default_pairs(model_names: list[str]) -> list[tuple[str, str]]:
    def find(prefix):
        return next((m for m in model_names if m.startswith(prefix)), None)
    lb, lt, ln = find("LGB-base13"), find("LGB-temporal"), find("LGB-temporal+nbr")
    lt = next((m for m in model_names if m == "LGB-temporal"), None)
    gru, mlpk, sg = find("GRU"), find("MLPK"), find("SAGEGRU")
    cand = [(lt, lb), (ln, lt), (gru, lt), (sg, gru), (sg, lt), (sg, ln), (gru, mlpk), (sg, mlpk)]
    return [(a, b) for a, b in cand if a and b]


def analyze(folds_df: pd.DataFrame, oof_df: pd.DataFrame, horizon_s: float, n_boot: int, out_prefix: str):
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 250)
    models = list(dict.fromkeys(folds_df["Model"]))

    print("\n" + "=" * 100)
    print(f"1) KATMAN BAZINDA PR-AUC (test = o katmanin 4 senaryosu; seed ortalamasi)")
    print("=" * 100)
    ap_tab = folds_df.groupby(["Model", "Fold"])["AP"].mean().unstack("Fold").reindex(models)
    ap_tab["ORT"] = ap_tab.mean(axis=1)
    ap_tab["STD(katman)"] = ap_tab.drop(columns="ORT").std(axis=1, ddof=1)
    print(ap_tab.round(3).to_string())
    prev = folds_df.groupby("Fold")[["N", "N_Pos", "Prevalence"]].first()
    print("\nKatman test boyutlari (ilk model):")
    print(prev.round(3).T.to_string())

    pairs = default_pairs(models)
    print("\n" + "=" * 100)
    print("2) KATMAN BAZINDA ESLESMIS FARKLAR (A - B, AP)  [5 katmanda t-degeri kaba bir ipucudur]")
    print("=" * 100)
    pt = paired_table(folds_df, pairs)
    print(pt.round(4).to_string(index=False) if len(pt) else "(cift yok)")

    # out-of-fold tahminler: her model icin ilk seed
    wide = None
    for m in models:
        sub = oof_df[oof_df["Model"] == m]
        first = sub[sub["Seed"] == sub["Seed"].iloc[0]]
        part = first[KEY + ["y_true", "p"]].rename(columns={"p": m})
        wide = part if wide is None else wide.merge(part.drop(columns="y_true"), on=KEY, how="inner")
    n_all = oof_df[oof_df["Model"] == models[0]].drop_duplicates(KEY + ["Seed"]).shape[0]
    print(f"\nOOF birlesik satir: {len(wide)} | senaryo: {wide['scenario_id'].nunique()} "
          f"| pozitif: {int(wide['y_true'].sum())}")

    print("\n" + "=" * 100)
    print(f"3) SENARYO BOOTSTRAP ({n_boot} tekrar; her tekrarda 20 senaryo yerine koyarak cekilir)")
    print("   Not: AP tum out-of-fold tahminlerde havuzlanir; modeller katmanlar arasi esik/olcek")
    print("   farki tasiyabilir, bu yuzden katman tablosuyla birlikte okunmali.")
    print("=" * 100)
    ci, dd = scenario_bootstrap(wide, models, pairs, n_boot)
    print(ci.round(4).to_string(index=False))
    print()
    print(dd.round(4).to_string(index=False) if len(dd) else "(cift yok)")

    print("\n" + "=" * 100)
    print("4) ESIK BAZLI METRIKLER (katmanlar arasi ortalama +- std; esik her katmanda val F1 ile secildi)")
    print("   Bilgi icin: esik secimi kararsiz oldugundan karar AP'ye gore verilmeli.")
    print("=" * 100)
    cols = ["F1", "Precision", "Recall", "FAR", "Det Rate", "Avg Lead (s)"]
    per_fold = folds_df.groupby(["Model", "Fold"])[cols].mean()
    summ = per_fold.groupby("Model", sort=False).agg(["mean", "std"]).round(3).reindex(models)
    print(summ.to_string())

    if len(dd):
        print("\nOKUMA REHBERI:")
        print("  %95 araligi 0'i icermiyor ve katmanlarin cogunda ayni isaret -> fark senaryo")
        print("  degiskenligine ragmen gorunuyor. Aralik 0'i iceriyorsa fark kanitlanmis degildir;")
        print("  raporda 'esdeger / ayristirilamadi' diye yazilmali.")

    folds_df.to_csv(f"{out_prefix}_folds.csv", index=False)
    oof_df.to_csv(f"{out_prefix}_oof.csv", index=False)
    print(f"\nKaydedildi: {out_prefix}_folds.csv, {out_prefix}_oof.csv")


# ----------------------------------------------------------------------------------------
# Model kosulari
# ----------------------------------------------------------------------------------------
def _fmt_pred(df: pd.DataFrame, p: np.ndarray, ycol="y_disconnect") -> pd.DataFrame:
    out = df[KEY + ["t_disconnect_s"]].copy()
    out["y_true"] = df[ycol].to_numpy().astype(int)
    out["p"] = np.asarray(p, dtype=float)
    return out.reset_index(drop=True)


def prepare_lgb_frame(data_dir: str, horizon_s: float, comm_radius: float):
    """Tum senaryolar icin: temporal + komsu ozellikli tek tablo (alive satirlar, etiketli)."""
    try:
        from ml import evaluate_baselines as eb
        from ml.ablation_temporal import add_temporal_features, TEMPORAL_COLS
        from ml.ablation_temporal_v2 import neighbor_features, select_temporal, NBR_COLS
    except ImportError:
        import evaluate_baselines as eb
        from ablation_temporal import add_temporal_features, TEMPORAL_COLS
        from ablation_temporal_v2 import neighbor_features, select_temporal, NBR_COLS

    d = Path(data_dir)
    tr, va, te = eb.load_multiverse_splits(data_dir, horizon_s, include_dead=True)
    full = pd.concat([tr, va, te], ignore_index=True)
    manifest = eb._read_manifest(d)
    telemetry = pd.read_parquet(d / "telemetry" / "network_telemetry.parquet")
    nbr = neighbor_features(telemetry, manifest, d, comm_radius)
    full = pd.concat([full, add_temporal_features(full)], axis=1)
    n0 = len(full)
    full = full.merge(nbr, on=KEY, how="left")
    assert len(full) == n0, "komsu birlestirmesi satir sayisini degistirdi"
    full = full.loc[full["is_alive"].astype(bool)].reset_index(drop=True)
    full["scenario_id"] = full["scenario_id"].astype(str)

    base13 = list(eb.FEATURE_COLUMNS)
    tcols = [c for c in full.columns
             if any(c.startswith(b + "_d") or c.startswith(b + "_rm") for b in TEMPORAL_COLS)]
    temporal = select_temporal(tcols, "both", TEMPORAL_COLS)
    feature_sets = {
        "LGB-base13": base13,
        "LGB-temporal": base13 + temporal,
        "LGB-temporal+nbr": base13 + temporal + NBR_COLS,
    }
    return full, feature_sets, manifest


def run_lgb_fold(full, feature_sets, split_ids, lgb_seeds, horizon_s, lead_fn, fold):
    from sklearn.impute import SimpleImputer
    from lightgbm import LGBMClassifier

    sc = full["scenario_id"]
    tr = full[sc.isin(split_ids["train"])]
    va = full[sc.isin(split_ids["val"])]
    te = full[sc.isin(split_ids["test"])]
    rows, oof = [], []
    for name, cols in feature_sets.items():
        imp = SimpleImputer(strategy="median").fit(tr[cols])
        Xtr, Xva, Xte = imp.transform(tr[cols]), imp.transform(va[cols]), imp.transform(te[cols])
        for seed in lgb_seeds:
            m = LGBMClassifier(
                n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
                subsample=0.9, subsample_freq=1, colsample_bytree=0.9,
                class_weight="balanced", random_state=seed, n_jobs=-1, verbosity=-1,
            )
            m.fit(Xtr, tr["y_disconnect"].to_numpy(dtype=np.int8))
            pv = _fmt_pred(va, m.predict_proba(Xva)[:, 1])
            pt = _fmt_pred(te, m.predict_proba(Xte)[:, 1])
            r = evaluate_fold_model(pv, pt, horizon_s, lead_fn)
            rows.append({"Fold": fold, "Model": name, "Seed": seed, **r})
            oof.append(pt.assign(Fold=fold, Model=name, Seed=seed))
        print(f"    [fold {fold}] {name} tamam", flush=True)
    return rows, oof


def prepare_torch_frame(args):
    from ml import gnn_model as G
    loader = G.TelemetryDataLoader(args.data_dir)
    manifest = loader.load_manifest()
    dfs = [loader.load_split_data(s, horizon_s=args.horizon) for s in ("train", "val", "test")]
    full = pd.concat(dfs, ignore_index=True)
    full["scenario_id"] = full["scenario_id"].astype(str)
    return G, loader, manifest, full


def run_torch_fold(G, loader, manifest, full, split_ids, args, factories_fn, cadence_box, fold,
                   lead_fn, device):
    import torch  # noqa: F401
    from ml.gnn_temporal import add_sequences, estimate_cadence

    sc = full["scenario_id"]
    sub = {s: full[sc.isin(split_ids[s])] for s in ("train", "val", "test")}
    tr = sub["train"]
    scaler = G.FeatureScaler().fit(tr[tr["is_alive"].astype(bool)])          # yalnizca bu katmanin train'i
    builder = G.NetworkGraphBuilder(scaler=scaler, use_sink_flag=True)
    topo = G.TopologyCache(loader, manifest, args.comm_radius, args.nodes_root)
    base = {s: G.make_graphs(d, topo, builder) for s, d in sub.items()}
    if cadence_box[0] is None:
        cadence_box[0] = estimate_cadence(base["train"])
    graphs = {s: add_sequences(g, args.k, cadence_box[0]) for s, g in base.items()}
    in_ch = graphs["train"][0].x.shape[1]
    factories = factories_fn(args.hidden, args.k, args.models)

    rows, oof = [], []
    for name, fac in factories.items():
        for seed in range(args.seeds):
            G.set_seed(seed)
            model = fac(in_ch)
            best_pr, last_ep = G.train_model(model, graphs["train"], graphs["val"], args.mask_mode,
                                             max_epochs=args.epochs, patience=args.patience,
                                             device=device)
            pv = G.predict(model, graphs["val"], args.mask_mode, device=device)
            pt = G.predict(model, graphs["test"], args.mask_mode, device=device)
            pv["scenario_id"] = pv["scenario_id"].astype(str)
            pt["scenario_id"] = pt["scenario_id"].astype(str)
            r = evaluate_fold_model(pv, pt, args.horizon, lead_fn)
            r.update({"Epochs": last_ep, "Val PR-AUC": round(float(best_pr), 4)})
            rows.append({"Fold": fold, "Model": name, "Seed": seed, **r})
            oof.append(pt[KEY + ["t_disconnect_s", "y_true", "p"]].assign(Fold=fold, Model=name, Seed=seed))
            print(f"    [fold {fold}] {name} seed={seed} AP={r['AP']:.3f} (val PR-AUC {best_pr:.3f})",
                  flush=True)
    return rows, oof


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", default="generated/toy_multiverse")
    ap.add_argument("--nodes_root", default=None)
    ap.add_argument("--horizon", type=float, default=60.0)
    ap.add_argument("--comm_radius", type=float, default=320.0)
    ap.add_argument("--mask_mode", choices=["all", "alive", "connected"], default="connected")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--fold_seed", type=int, default=0, help="fire_id karistirma tohumu")
    ap.add_argument("--max_folds", type=int, default=None, help="yalnizca ilk N katmani kos (deneme)")
    ap.add_argument("--seeds", type=int, default=2, help="torch modelleri icin seed sayisi")
    ap.add_argument("--lgb_seeds", type=int, nargs="+", default=[42])
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--patience", type=int, default=10)
    ap.add_argument("--hidden", type=int, default=32)
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--models", nargs="+", default=["GRU", "SAGEGRU"], help="GRU MLPK SAGEGRU")
    ap.add_argument("--no_torch", action="store_true")
    ap.add_argument("--no_lgb", action="store_true")
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--out_prefix", default="cv")
    args = ap.parse_args()

    try:
        from ml.metrics import compute_lead_time_metrics as lead_fn
    except ImportError:
        from metrics import compute_lead_time_metrics as lead_fn

    lgb_pack = None
    if not args.no_lgb:
        full_lgb, feature_sets, manifest = prepare_lgb_frame(args.data_dir, args.horizon, args.comm_radius)
    torch_pack = None
    device = "cpu"
    if not args.no_torch:
        import torch
        from ml.gnn_temporal import build_factories
        device = "cuda" if torch.cuda.is_available() else "cpu"
        G, loader, manifest_t, full_t = prepare_torch_frame(args)
        manifest = manifest_t if args.no_lgb else manifest
    if args.no_lgb and args.no_torch:
        raise SystemExit("--no_lgb ve --no_torch birlikte verilemez.")

    manifest = manifest.copy()
    manifest["scenario_id"] = manifest["scenario_id"].astype(str)
    manifest["fire_id"] = manifest["fire_id"].astype(str)
    folds = make_folds(manifest["fire_id"].unique(), args.folds, args.fold_seed)
    fire_to_sc = manifest.groupby("fire_id")["scenario_id"].apply(list).to_dict()
    plan = []
    for f in folds:
        sp = {s: sorted(i for fid in f[s] for i in fire_to_sc[fid]) for s in ("train", "val", "test")}
        plan.append((f["fold"], sp))
        print(f"Katman {f['fold']}: train {len(sp['train'])} | val {len(sp['val'])} | test {len(sp['test'])} senaryo "
              f"| test = {sp['test']}")
    # Sizinti kontrolu: katman icinde parcalar ayrik olmali
    for k, sp in plan:
        assert not (set(sp["train"]) & set(sp["val"])) and not (set(sp["train"]) & set(sp["test"])) \
            and not (set(sp["val"]) & set(sp["test"])), "parcalar kesisiyor"
    all_test = [s for _, sp in plan for s in sp["test"]]
    assert len(all_test) == len(set(all_test)), "bir senaryo birden fazla kez test olmus"

    rows, oof = [], []
    cadence_box = [None]
    for fold, sp in plan:
        if args.max_folds is not None and fold >= args.max_folds:
            break
        print(f"\n=== Katman {fold} ===", flush=True)
        if not args.no_lgb:
            r, o = run_lgb_fold(full_lgb, feature_sets, sp, args.lgb_seeds, args.horizon, lead_fn, fold)
            rows += r
            oof += o
        if not args.no_torch:
            r, o = run_torch_fold(G, loader, manifest_t, full_t, sp, args, build_factories,
                                  cadence_box, fold, lead_fn, device)
            rows += r
            oof += o

    folds_df = pd.DataFrame(rows)
    oof_df = pd.concat(oof, ignore_index=True)
    analyze(folds_df, oof_df, args.horizon, args.boot, args.out_prefix)


if __name__ == "__main__":
    main()