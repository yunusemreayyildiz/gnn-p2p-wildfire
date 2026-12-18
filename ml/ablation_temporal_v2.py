"""
ablation_temporal_v2.py  (Hafta 4, Adim 2)

ablation_temporal.py'in (v1) devami. v1'in acik biraktigi uc soruyu yanitlar:

 1. ADIL OZELLIK KUMESI: LightGBM, 13 ozellik goruyor (hop_to_sink ve latency_mean_s dahil);
    GNN ise graph_builder.NODE_FEATURE_COLS'taki 11 ozelligi goruyor. Burada LightGBM
    "gnn11" kumesiyle de kosulur.
 2. TREND MI, YUMUSATMA MI?: zamansal ozellikler ayri ayri eklenir
    (sadece son-3 ortalamasi "rm3", sadece fark "d1/d2", ikisi birden).
 3. GRAF BILGISI: GNN olmadan, ayni radyo-komsuluk bilgisini (comm_radius icindeki
    komsularin ayni t'deki ozeti) LightGBM'e elle ozellik olarak verir ("nbr").
    Bu, GCN/GAT'in 1 sicramali bilgisinin elle hesaplanmis karsiligidir.

Ek olarak:
- Esik izgarasi 0.10-0.99 (v1'de ust sinir 0.90 idi ve 5 seed'in 3'u sinira dayanmisti).
- Erken uyari yalnizca metrics.compute_lead_time_metrics (continuous-run) ile olculur.
- Pozitifler kopma NEDENine gore ayrilir (cause = fire / topology): recall her ikisi icin
  ayri raporlanir. "cause" yalnizca hata analizi icindir, hicbir zaman girdi degildir.
- Calisma noktasi tablosu: farkli esiklerde FAR/recall/tespit + maliyet (FN = --cost-ratio x FP).

Sizinti guvenceleri:
- Zamansal ozellikler yalnizca gecmise bakar (v1'de test edildi).
- Komsu ozellikleri ayni t'deki telemetriden hesaplanir; gelecege bakmaz.
- Komsuluk, nodes.csv koordinatlarindan comm_radius kuraliyla kurulur (simulatordeki ile ayni: 320 m).
- Etiket/cause/fire_trace hicbir ozellik kumesine girmez.

Konum: evaluate_baselines.py ve ablation_temporal.py ile ayni klasor (ml/).
Calistirma (proje kokunden):
    python -m ml.ablation_temporal_v2 --data-dir generated/toy_multiverse --horizon-s 60 --seeds 5
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from ml.ablation_temporal import add_temporal_features, TEMPORAL_COLS
except ImportError:  # betik dogrudan ml/ icinden calistirilirsa
    from ablation_temporal import add_temporal_features, TEMPORAL_COLS

# graph_builder.NODE_FEATURE_COLS ile ayni (GNN'in gordugu ham ozellikler)
GNN11 = [
    "rssi_mean_dbm", "snr_mean_db", "pdr_window", "pkts_tx", "pkts_rx", "pkts_fwd",
    "pkts_drop", "queue_len", "n_neighbors", "battery_j", "tx_energy_j",
]
NBR_COLS = [
    "nbr_n_alive", "nbr_n_dead", "adj_sink",
    "nbr_rssi_mean", "nbr_rssi_min", "nbr_snr_mean", "nbr_pdr_mean", "nbr_pdr_min",
]
KEY = ["scenario_id", "node_id", "t"]
LEGACY_GRID = np.arange(0.10, 0.901, 0.025)  # v1 / evaluate_baselines izgarasi
NEW_GRID = np.arange(0.10, 0.9901, 0.01)


# --------------------------------------------------------------------------
# Ozellik secimi
# --------------------------------------------------------------------------
def select_temporal(all_cols: list[str], kind: str, allowed_bases: list[str]) -> list[str]:
    """Zamansal sutunlardan secim. kind: 'rm' (ortalama) | 'd' (fark) | 'both'."""
    out = []
    for c in all_cols:
        base, suffix = c[: c.rindex("_")], c[c.rindex("_") + 1:]
        if base not in allowed_bases:
            continue
        is_rm = suffix.startswith("rm")
        is_d = suffix.startswith("d") and suffix[1:].isdigit()
        if (kind == "rm" and is_rm) or (kind == "d" and is_d) or (kind == "both" and (is_rm or is_d)):
            out.append(c)
    return out


# --------------------------------------------------------------------------
# Komsu (graf bilgili tabular) ozellikler
# --------------------------------------------------------------------------
def _read_nodes(data_dir: Path, deployment_id: str) -> pd.DataFrame:
    for p in (data_dir / "deployments" / deployment_id / "nodes.csv",
              data_dir / "nodes" / deployment_id / "nodes.csv"):
        if p.exists():
            return pd.read_csv(p)
    raise FileNotFoundError(f"nodes.csv bulunamadi: deployment_id={deployment_id} ({data_dir})")


def neighbor_features(
    telemetry: pd.DataFrame,
    manifest: pd.DataFrame,
    data_dir: Path,
    comm_radius: float = 320.0,
) -> pd.DataFrame:
    """Her (scenario_id, node_id, t) icin, radyo komsularinin AYNI t'deki ozeti.

    Komsuluk: nodes.csv koordinatlarinda mesafe <= comm_radius (gnn_model.TopologyCache ile ayni).
    Sink telemetride satir uretmez; her zaman canli sayilir ve komsu sayisina dahildir,
    ama RSSI/SNR/PDR istatistiklerine katkisi yoktur.
    """
    dep_of = dict(zip(manifest["scenario_id"], manifest["deployment_id"]))
    parts = []
    for sc, tel in telemetry.groupby("scenario_id", sort=False):
        nodes = _read_nodes(Path(data_dir), dep_of[sc]).sort_values("node_id")
        ids = nodes["node_id"].to_numpy(dtype=np.int64)
        xy = nodes[["x", "y"]].to_numpy(dtype=float)
        is_sink = (nodes["role"].astype(str) == "sink").to_numpy()
        dist = np.linalg.norm(xy[:, None, :] - xy[None, :, :], axis=-1)
        A = (dist <= comm_radius) & ~np.eye(len(ids), dtype=bool)      # (N, N)

        ts = np.sort(tel["t"].unique())

        def grid(col: str) -> np.ndarray:
            piv = tel.pivot(index="t", columns="node_id", values=col)
            return piv.reindex(index=ts, columns=ids).to_numpy(dtype=float)

        alive_raw = grid("is_alive")
        alive = np.where(np.isnan(alive_raw), is_sink[None, :], alive_raw > 0.5)   # (T, N)
        Aal = A[None, :, :] & alive[:, None, :]                                    # (T, N, N)
        out = {
            "nbr_n_alive": Aal.sum(axis=2),
            "nbr_n_dead": (A[None, :, :] & ~alive[:, None, :]).sum(axis=2),
            "adj_sink": np.broadcast_to((A & is_sink[None, :]).any(axis=1)[None, :], alive.shape),
        }
        for name, col in (("rssi", "rssi_mean_dbm"), ("snr", "snr_mean_db"), ("pdr", "pdr_window")):
            v = grid(col)
            ok = Aal & ~np.isnan(v)[:, None, :]
            cnt = ok.sum(axis=2)
            total = np.where(ok, v[:, None, :], 0.0).sum(axis=2)
            out[f"nbr_{name}_mean"] = np.where(cnt > 0, total / np.maximum(cnt, 1), np.nan)
            if name in ("rssi", "pdr"):
                mn = np.where(ok, v[:, None, :], np.inf).min(axis=2)
                out[f"nbr_{name}_min"] = np.where(cnt > 0, mn, np.nan)

        T, N = alive.shape
        df = pd.DataFrame({
            "scenario_id": sc,
            "node_id": np.tile(ids, T).astype("int32"),
            "t": np.repeat(ts, N).astype("float64"),
        })
        for k in NBR_COLS:
            df[k] = np.asarray(out[k], dtype=float).reshape(-1)
        parts.append(df)
    return pd.concat(parts, ignore_index=True)


# --------------------------------------------------------------------------
# Ana akis
# --------------------------------------------------------------------------
def _import_project():
    try:
        import evaluate_baselines as eb
    except ImportError:
        from ml import evaluate_baselines as eb
    try:
        from ml.metrics import compute_lead_time_metrics
    except ImportError:
        from metrics import compute_lead_time_metrics
    return eb, compute_lead_time_metrics


def run(data_dir: str, horizon_s: float, n_seeds: int, comm_radius: float,
        cost_ratio: float, out_prefix: str) -> None:
    eb, compute_lead_time_metrics = _import_project()
    from sklearn.impute import SimpleImputer
    from lightgbm import LGBMClassifier

    d = Path(data_dir)
    tr, va, te = eb.load_multiverse_splits(data_dir, horizon_s, include_dead=True)
    manifest = eb._read_manifest(d)
    telemetry = pd.read_parquet(d / "telemetry" / "network_telemetry.parquet")
    nbr = neighbor_features(telemetry, manifest, d, comm_radius)

    labels = pd.read_parquet(d / "labels" / "link_failure_labels.parquet")
    hv = pd.to_numeric(labels["horizon_s"], errors="coerce")
    labels = labels.loc[np.isclose(hv, float(horizon_s), atol=1e-3), KEY + ["cause"]]

    frames = {}
    for name, f in (("train", tr), ("val", va), ("test", te)):
        f = pd.concat([f, add_temporal_features(f)], axis=1)
        n0 = len(f)
        f = f.merge(nbr, on=KEY, how="left").merge(labels, on=KEY, how="left")
        assert len(f) == n0, "merge satir sayisini degistirdi"
        frames[name] = f.loc[f["is_alive"].astype(bool)].reset_index(drop=True)
    tr, va, te = frames["train"], frames["val"], frames["test"]

    base13 = list(eb.FEATURE_COLUMNS)
    assert set(GNN11) <= set(base13), "GNN11 BASE13'un alt kumesi degil"
    tcols = [c for c in tr.columns
             if any(c.startswith(b + "_d") or c.startswith(b + "_rm") for b in TEMPORAL_COLS)]
    t13 = lambda kind: select_temporal(tcols, kind, TEMPORAL_COLS)                       # noqa: E731
    t11 = lambda kind: select_temporal(tcols, kind, [c for c in TEMPORAL_COLS if c in GNN11])  # noqa: E731

    variants = {
        "A1 base13":                    base13,
        "A2 base13 + rm3":              base13 + t13("rm"),
        "A3 base13 + d1/d2":            base13 + t13("d"),
        "A4 base13 + rm3 + d":          base13 + t13("both"),
        "B1 gnn11":                     GNN11,
        "B2 gnn11 + rm3 + d":           GNN11 + t11("both"),
        "C1 base13 + nbr":              base13 + NBR_COLS,
        "C2 base13 + rm3 + d + nbr":    base13 + t13("both") + NBR_COLS,
        "C3 gnn11 + nbr":               GNN11 + NBR_COLS,
        "C4 gnn11 + rm3 + d + nbr":     GNN11 + t11("both") + NBR_COLS,
    }

    y_tr = tr["y_disconnect"].to_numpy(dtype=np.int8)
    y_va = va["y_disconnect"].to_numpy(dtype=np.int8)
    y_te = te["y_disconnect"].to_numpy(dtype=np.int8)
    prevalence = float(y_te.mean())
    cause = te["cause"].to_numpy(dtype=object)
    pos_fire = (y_te == 1) & (cause == "fire")
    pos_topo = (y_te == 1) & (cause == "topology")
    ev_base = te[["scenario_id", "node_id", "t", "t_disconnect_s"]].copy()

    print(f"Test satiri: {len(te)} (beklenen 2152), pozitif: {int(y_te.sum())} (beklenen 143)")
    print(f"Test pozitifleri nedene gore: fire={int(pos_fire.sum())}, topology={int(pos_topo.sum())}")
    print(f"Komsu yaricapi: {comm_radius:g} m | maliyet orani FN:FP = {cost_ratio:g}:1\n")

    def score_at(thr: float, prob: np.ndarray) -> dict:
        pred = (prob >= thr).astype(np.int8)
        m = eb._classification_metrics(y_te, pred, prob)
        ev = ev_base.copy()
        ev["y_pred"] = pred
        lt = compute_lead_time_metrics(ev.assign(y_true=y_te.astype(int)), horizon_s=horizon_s)
        return {
            "Threshold": round(float(thr), 3), "FAR": m["FAR (FPR)"], "Precision": m["Precision"],
            "Recall": m["Recall"], "F1": m["F1"], "AP": m["AP"], "Lift": m["AP"] / prevalence,
            "TP": m["TP"], "FP": m["FP"], "FN": m["FN"],
            "Recall|fire": float(pred[pos_fire].mean()) if pos_fire.any() else np.nan,
            "Recall|topology": float(pred[pos_topo].mean()) if pos_topo.any() else np.nan,
            "Det": lt["detection_rate"], "Lead (s)": lt["avg_lead_time_s"],
            "Cost": cost_ratio * m["FN"] + m["FP"],
        }

    seeds = [eb.RANDOM_SEED] + list(range(max(0, n_seeds - 1)))
    rows, kept_probs, importance = [], {}, None
    for vname, cols in variants.items():
        imp = SimpleImputer(strategy="median").fit(tr[cols])
        Xtr, Xva, Xte = imp.transform(tr[cols]), imp.transform(va[cols]), imp.transform(te[cols])
        for seed in seeds:
            lgbm = LGBMClassifier(
                n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
                subsample=0.9, subsample_freq=1, colsample_bytree=0.9,
                class_weight="balanced", random_state=seed, n_jobs=-1, verbosity=-1,
            )
            lgbm.fit(Xtr, y_tr)
            p_va, p_te = lgbm.predict_proba(Xva)[:, 1], lgbm.predict_proba(Xte)[:, 1]
            thr, val_f1 = eb._threshold_for_best_f1(y_va, p_va, NEW_GRID)
            row = {"Variant": vname, "Seed": seed, "N feat": len(cols), "Val F1": round(val_f1, 4),
                   **score_at(thr, p_te)}
            rows.append(row)
            if seed == eb.RANDOM_SEED:
                kept_probs[vname] = p_te
                if vname == "A1 base13":  # v1/Hafta 3 ile birebir kontrol (eski izgara)
                    t0, _ = eb._threshold_for_best_f1(y_va, p_va, LEGACY_GRID)
                    chk = score_at(t0, p_te)
                    print(f"KONTROL (A1, seed 42, ESKI izgara): esik={t0:.3f} F1={chk['F1']:.4f} "
                          f"AP={chk['AP']:.4f}  -> Hafta 3 degerleri: F1=0.6838 AP=0.7708\n")
                if vname == "C2 base13 + rm3 + d + nbr":
                    try:
                        names = list(imp.get_feature_names_out(cols))
                    except Exception:
                        names = [f"f{i}" for i in range(Xtr.shape[1])]
                    gain = lgbm.booster_.feature_importance(importance_type="gain")
                    importance = pd.Series(gain, index=names).sort_values(ascending=False)
        print(f"  tamam: {vname} ({len(cols)} ozellik)")

    runs = pd.DataFrame(rows)
    show = ["Threshold", "FAR", "Precision", "Recall", "F1", "AP", "Lift",
            "Recall|fire", "Recall|topology", "Det", "Lead (s)", "Cost"]
    summary = runs.groupby("Variant", sort=False)[show].agg(["mean", "std"]).round(3)

    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 260)
    print("\n" + "=" * 110)
    print(f"ABLATION v2 (LightGBM, {len(seeds)} seed, H={horizon_s:g}s, esik izgarasi 0.10-0.99)")
    print("=" * 110)
    compact = runs.groupby("Variant", sort=False)[["F1", "AP", "Lift", "FAR", "Recall",
                                                    "Recall|fire", "Recall|topology", "Det", "Lead (s)"]].mean().round(3)
    compact["AP std"] = runs.groupby("Variant", sort=False)["AP"].std().round(3).to_numpy()
    print(compact.to_string())
    print("\nTam tablo (ortalama / std):")
    print(summary.to_string())

    # Calisma noktasi tablosu (seed 42)
    print("\n" + "=" * 110)
    print(f"CALISMA NOKTASI TABLOSU (seed 42; Cost = {cost_ratio:g} x FN + FP, kucuk iyi)")
    print("=" * 110)
    sweep = []
    for vname in ("A1 base13", "A4 base13 + rm3 + d", "C2 base13 + rm3 + d + nbr"):
        for thr in (0.3, 0.5, 0.7, 0.8, 0.9, 0.95, 0.98):
            r = score_at(thr, kept_probs[vname])
            sweep.append({"Variant": vname, **{k: (round(v, 3) if isinstance(v, float) else v)
                                               for k, v in r.items()
                                               if k in ("Threshold", "FAR", "Precision", "Recall", "Det",
                                                        "Lead (s)", "TP", "FP", "FN", "Cost")}})
    sweep_df = pd.DataFrame(sweep)
    print(sweep_df.to_string(index=False))

    if importance is not None:
        print("\nC2 (seed 42) en onemli 15 ozellik (gain orani):")
        print((importance / importance.sum()).head(15).round(3).to_string())

    runs.to_csv(f"{out_prefix}_runs.csv", index=False)
    summary.to_csv(f"{out_prefix}_summary.csv")
    sweep_df.to_csv(f"{out_prefix}_sweep.csv", index=False)
    print(f"\nKaydedildi: {out_prefix}_runs.csv, {out_prefix}_summary.csv, {out_prefix}_sweep.csv")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="generated/toy_multiverse")
    ap.add_argument("--horizon-s", type=float, default=60.0)
    ap.add_argument("--seeds", type=int, default=5, help="LightGBM seed sayisi (ilki 42)")
    ap.add_argument("--comm-radius", type=float, default=320.0, help="metre; toy_simulator ile ayni")
    ap.add_argument("--cost-ratio", type=float, default=10.0,
                    help="kacirilan kopmanin (FN) yanlis alarmdan (FP) kac kat pahali oldugu varsayimi")
    ap.add_argument("--out-prefix", default="ablation_v2")
    a = ap.parse_args()
    run(a.data_dir, a.horizon_s, a.seeds, a.comm_radius, a.cost_ratio, a.out_prefix)