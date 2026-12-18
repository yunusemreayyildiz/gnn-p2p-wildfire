"""
gnn_temporal.py  (Hafta 4, Adim 4)

Soru: Zaman bilgisini (her dugumun son K adimlik gecmisi) sinir aglarina verince,
zamanli LightGBM'in AP ~0.92-0.93 seviyesine yaklasabiliyor muyuz? Graf yardim ediyor mu?

Tum modeller AYNI veri, AYNI split, AYNI egitim/esik/metrik kodunu (gnn_model.py'nin
kendi fonksiyonlari) kullanir. Degisen: (a) girdi artik "tek an" degil "K adimlik dizi",
(b) mimari.

    GRU      graf YOK. Dugumun kendi son K adimi -> GRU -> siniflandirici.
    MLPK     graf YOK. K adimi duzlestirip MLP'ye verir (GRU'nun "dizi yapisi"
             gercekten gerekli mi kontrolu; LightGBM'in fark ozelliklerine benzer bilgi).
    SAGEGRU  Hem kendi gecmisi (GRU) hem o anki komsuluk (GraphSAGE, yalnizca t anindaki
             graf uzerinde). Graf bilgisi + zaman bilgisi birlikte.

Dizi nasil kurulur (SIZINTI YOK): t anindaki graftaki her dugum icin, ayni senaryonun
t, t-1, ..., t-(K-1) anlarindaki ozellik satirlari yan yana konur. Yalnizca gecmis ve
bugun kullanilir. Bir adimda dugum yoksa (o an maskeye girmiyorsa / graf yoksa) o adim
sifir + "yok" bayragi olur. Senaryolar arasi bilgi akmaz.

Girdi sutunlari (x): [adim_0 (en eski) | ... | adim_(K-1) (bugun)], her adim = F ozellik + 1 bayrak
(1 = gercek gozlem, 0 = bos). Bu yuzden x genisligi K*(F+1).

Okuma rehberi (PR-AUC):
    GRU ~ MLP (zamansiz 0.75)          -> gecmis faydasiz (beklenmez; LightGBM +0.14 kazandi)
    GRU/MLPK ~ 0.90+                   -> sinir agi de zamani kullaniyor
    MLPK ~ GRU                         -> dizi yapisi gerekmiyor, "son birkac deger" yeterli
    SAGEGRU > GRU (fark > ~0.02)       -> graf zamanli modelde de katkida bulunuyor
    SAGEGRU ~ GRU                      -> bu veride graf ek bilgi vermiyor (toy simulator sinirlari)

Calistirma (proje kokunden):
    python -m ml.gnn_temporal --data_dir generated/toy_multiverse --horizon 60 --seeds 3 --k 3
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch_geometric.nn import SAGEConv

from ml import gnn_model as G


# ----------------------------------------------------------------------------------------
# Dizi kurucu (saf numpy; torch'a bagimli degil -> bagimsiz test edilebilir)
# ----------------------------------------------------------------------------------------
def step_key(t: float, cadence: float) -> int:
    return int(round(float(t) / cadence))


def sequence_array(cur_ids: np.ndarray, history: list, K: int, n_feat: int) -> np.ndarray:
    """cur_ids : t anindaki grafin dugum kimlikleri (N,)
    history  : uzunluk K; history[j] = (ids, x) ya da None.
               j=K-1 -> bugun (t), j=K-2 -> t-1, ..., j=0 -> t-(K-1).  x: (n_i, n_feat)
    Donus    : (N, K*(n_feat+1)); her adim = n_feat ozellik + 1 bayrak (1 = gercek gozlem).
    """
    N = len(cur_ids)
    D = n_feat + 1
    out = np.zeros((N, K, D), dtype=np.float32)
    for j, item in enumerate(history):
        if item is None:
            continue
        ids, x = item
        row_of = {int(i): r for r, i in enumerate(ids)}
        rows = np.array([row_of.get(int(i), -1) for i in cur_ids])
        ok = rows >= 0
        if ok.any():
            out[ok, j, :n_feat] = x[rows[ok]]
            out[ok, j, n_feat] = 1.0
    return out.reshape(N, K * D)


def estimate_cadence(graphs) -> float:
    by_sc: dict = {}
    for g in graphs:
        by_sc.setdefault(g.scenario_id, []).append(float(g.t.item()))
    diffs = []
    for ts in by_sc.values():
        ts = np.sort(np.unique(ts))
        if len(ts) > 1:
            diffs.extend(np.diff(ts).tolist())
    if not diffs:
        raise RuntimeError("Ornekleme araligi cikarilamadi.")
    return float(np.median(diffs))


def add_sequences(graphs, K: int, cadence: float):
    """Her graf icin x'i K adimlik diziyle degistirilmis KOPYALAR dondurur."""
    by_sc: dict = {}
    for g in graphs:
        by_sc.setdefault(g.scenario_id, {})[step_key(g.t.item(), cadence)] = g
    out = []
    for g in graphs:
        table = by_sc[g.scenario_id]
        key = step_key(g.t.item(), cadence)
        history = []
        for j in range(K):                       # j=0 en eski ... j=K-1 bugun
            lag = K - 1 - j
            gg = table.get(key - lag)
            history.append(None if gg is None else
                           (gg.node_id.detach().cpu().numpy(), gg.x.detach().cpu().numpy()))
        n_feat = g.x.shape[1]
        arr = sequence_array(g.node_id.detach().cpu().numpy(), history, K, n_feat)
        g2 = g.clone()
        g2.x = torch.from_numpy(arr)
        out.append(g2)
    return out


# ----------------------------------------------------------------------------------------
# Modeller
# ----------------------------------------------------------------------------------------
class LinkFailureGRU(nn.Module):
    """Graf yok. x: (N, K*D) -> (N, K, D) -> GRU -> son gizli durum -> siniflandirici."""

    def __init__(self, in_channels: int, K: int, hidden_channels: int = 32, dropout: float = 0.2):
        super().__init__()
        self.K, self.D, self.dropout = K, in_channels // K, dropout
        self.gru = nn.GRU(self.D, hidden_channels, batch_first=True)
        self.fc = nn.Linear(hidden_channels, hidden_channels // 2)
        self.classifier = nn.Linear(hidden_channels // 2, 1)

    def forward(self, x, edge_index):  # edge_index bilerek kullanilmaz
        seq = x.view(x.size(0), self.K, self.D)
        _, h = self.gru(seq)
        h = F.dropout(h[-1], p=self.dropout, training=self.training)
        h = F.relu(self.fc(h))
        return self.classifier(h).squeeze(-1)


class LinkFailureMLPK(nn.Module):
    """Graf yok. K adimi duzlestirip MLP'ye verir (GRU kontrolu)."""

    def __init__(self, in_channels: int, K: int, hidden_channels: int = 32, dropout: float = 0.2):
        super().__init__()
        self.dropout = dropout
        self.lin1 = nn.Linear(in_channels, hidden_channels)
        self.lin2 = nn.Linear(hidden_channels, hidden_channels // 2)
        self.classifier = nn.Linear(hidden_channels // 2, 1)

    def forward(self, x, edge_index):
        h = F.relu(self.lin1(x))
        h = F.dropout(h, p=self.dropout, training=self.training)
        h = F.relu(self.lin2(h))
        return self.classifier(h).squeeze(-1)


class LinkFailureSAGEGRU(nn.Module):
    """Kendi gecmisi (GRU) + o anki komsuluk (GraphSAGE, kendi ozelligi korunur) -> birlesik."""

    def __init__(self, in_channels: int, K: int, hidden_channels: int = 32, dropout: float = 0.2):
        super().__init__()
        self.K, self.D, self.dropout = K, in_channels // K, dropout
        self.F = self.D - 1
        self.gru = nn.GRU(self.D, hidden_channels, batch_first=True)
        self.conv1 = SAGEConv(self.F, hidden_channels)
        self.conv2 = SAGEConv(hidden_channels, hidden_channels // 2)
        self.fc = nn.Linear(hidden_channels + hidden_channels // 2, hidden_channels // 2)
        self.classifier = nn.Linear(hidden_channels // 2, 1)

    def forward(self, x, edge_index):
        seq = x.view(x.size(0), self.K, self.D)
        _, hg = self.gru(seq)                          # kendi gecmisi
        cur = seq[:, -1, :self.F]                      # bugunun ozellikleri (bayrak haric)
        s = F.relu(self.conv1(cur, edge_index))
        s = F.dropout(s, p=self.dropout, training=self.training)
        s = F.relu(self.conv2(s, edge_index))          # o anki komsuluk
        h = torch.cat([hg[-1], s], dim=-1)
        h = F.dropout(h, p=self.dropout, training=self.training)
        h = F.relu(self.fc(h))
        return self.classifier(h).squeeze(-1)


def build_factories(hidden: int, K: int, wanted: list[str]) -> dict:
    all_f = {
        "GRU": lambda c: LinkFailureGRU(c, K, hidden_channels=hidden),
        "MLPK": lambda c: LinkFailureMLPK(c, K, hidden_channels=hidden),
        "SAGEGRU": lambda c: LinkFailureSAGEGRU(c, K, hidden_channels=hidden),
    }
    unknown = [w for w in wanted if w not in all_f]
    if unknown:
        raise ValueError(f"Bilinmeyen model(ler): {unknown}; secenekler: {list(all_f)}")
    suffix = f"-K{K}" + ("" if hidden == 32 else f"-h{hidden}")
    return {w + suffix: all_f[w] for w in wanted}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", default="generated/toy_multiverse")
    ap.add_argument("--nodes_root", default=None)
    ap.add_argument("--horizon", type=float, default=60.0)
    ap.add_argument("--comm_radius", type=float, default=320.0)
    ap.add_argument("--mask_mode", choices=["all", "alive", "connected"], default="connected")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--patience", type=int, default=10)
    ap.add_argument("--hidden", type=int, default=32)
    ap.add_argument("--k", type=int, default=3, help="dizi uzunlugu (bugun dahil adim sayisi)")
    ap.add_argument("--models", nargs="+", default=["GRU", "MLPK", "SAGEGRU"])
    ap.add_argument("--out", default="gnn_temporal_results.csv")
    args = ap.parse_args()

    factories = build_factories(args.hidden, args.k, args.models)
    G.MODEL_FACTORIES.clear()
    G.MODEL_FACTORIES.update(factories)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    loader = G.TelemetryDataLoader(args.data_dir)
    manifest = loader.load_manifest()
    G.check_split_integrity(manifest)

    print(f"Zamansal deney: cihaz={device}, H={args.horizon:g}s, K={args.k}, "
          f"maske={args.mask_mode}, modeller={list(factories)}")
    dfs = {s: loader.load_split_data(s, horizon_s=args.horizon) for s in ("train", "val", "test")}
    for s, d in dfs.items():
        if d.empty:
            raise RuntimeError(f"{s} split'i bos.")

    tr = dfs["train"]
    scaler = G.FeatureScaler().fit(tr[tr["is_alive"].astype(bool)])
    builder = G.NetworkGraphBuilder(scaler=scaler, use_sink_flag=True)
    topo = G.TopologyCache(loader, manifest, args.comm_radius, args.nodes_root)
    base_graphs = {s: G.make_graphs(d, topo, builder) for s, d in dfs.items()}

    cadence = estimate_cadence(base_graphs["train"])
    print(f"Ornekleme araligi: {cadence:g} s")
    graphs = {s: add_sequences(gs, args.k, cadence) for s, gs in base_graphs.items()}

    # Kontrol: dizi adimlarinin ne kadari dolu? (bayrak sutunlari)
    n_feat = base_graphs["train"][0].x.shape[1]
    D = n_feat + 1
    for s in ("train", "val", "test"):
        xs = torch.cat([g.x[select_rows(g, args.mask_mode)] for g in graphs[s]])
        fl = xs.view(xs.size(0), args.k, D)[:, :, n_feat].mean(dim=0).tolist()
        print(f"  {s:5s} adim doluluk orani (en eski -> bugun): " + ", ".join(f"{v:.2f}" for v in fl))

    print("Split ozeti (maskeye giren dugumler):")
    for s in ("train", "val", "test"):
        G.split_summary(s, graphs[s], args.mask_mode)

    in_ch = graphs["train"][0].x.shape[1]
    print(f"\nGirdi genisligi: {in_ch} (= K*(F+1) = {args.k}*{D})")
    for name, fac in factories.items():
        n_par = sum(p.numel() for p in fac(in_ch).parameters())
        print(f"  {name:14s} parametre sayisi: {n_par:,}")

    rows = []
    for name in factories:
        for seed in range(args.seeds):
            print(f"{name} (seed={seed}) egitiliyor...")
            rows.append(G.run_once(name, seed, graphs, args.mask_mode, args.horizon,
                                   args.epochs, args.patience, device=device))

    runs = pd.DataFrame(rows)
    runs["Lift"] = runs["PR-AUC"] / runs["Prevalence"]
    cols = ["Threshold", "Val PR-AUC", "PR-AUC", "Lift", "F1", "FAR", "Precision", "Recall",
            "Det Rate", "Avg Lead (s)"]
    summary = runs.groupby("Model", sort=False)[cols].agg(["mean", "std"]).round(3)

    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 250)
    print("\n" + "=" * 110)
    print(f"ZAMANSAL GNN DENEYI (H={args.horizon:g}s, K={args.k}, {args.seeds} seed, "
          f"test pozitif orani {runs['Prevalence'].iloc[0]:.2%})")
    print("=" * 110)
    print(runs.round(3).to_string(index=False))
    print("\nOrtalama / std (seedler arasi):")
    print(summary.to_string())
    print("\nReferans (ayni test): zamansiz MLP 0.746-0.758 | SAGE 0.775 | LightGBM zamansiz 0.778 "
          "| LightGBM zamanli 0.919-0.927")
    runs.to_csv(args.out, index=False)
    print(f"\nKaydedildi: {args.out}")


def select_rows(g, mode: str):
    return G.select_mask(g, mode)


if __name__ == "__main__":
    main()