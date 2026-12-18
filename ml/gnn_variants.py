"""
gnn_variants.py  (Hafta 4, Adim 3)

Soru: GNN'ler neden zamansiz LightGBM'in (AP ~0.78) cok gerisinde (GAT 0.55, GCN 0.34)?
Zaman bilgisi eksikligi mi, yoksa graf toplamasi / sinir agi mi?

Dort modeli AYNI veri, AYNI split, AYNI egitim/esik/metrik koduyla (gnn_model.py'nin
kendi fonksiyonlari) karsilastirir. Tek degisen sey model mimarisidir:

    MLP   graf YOK (kenarlar yok sayilir). Ayni ozellikler, GCN ile ayni katman boyutlari.
          -> "sinir agi tabular veride zayif mi?" kontrolu
    SAGE  GraphSAGE: out = W1 * x_i + W2 * ortalama(komsular). Kendi ozelligini ayri tutar.
          -> GCN'in "kendi sinyalini komsularla ortalayip seyreltme" hipotezi
    GCN   gnn_model.LinkFailureGCN (Hafta 3 ile ayni)
    GAT   gnn_model.LinkFailureGAT (Hafta 3 ile ayni)

Beklenen kontrol: GCN ve GAT satirlari gnn_results.csv'deki Hafta 3 sayilarina (yaklasik)
esit cikmali (ayni seed'ler; cihaz CPU/GPU farki kucuk sapma yaratabilir).

Okuma rehberi (AP = PR-AUC uzerinden; esik secimi F1'e bagli oldugu icin AP daha guvenilir):
    MLP ~ GCN/GAT          -> sorun sinir aginda (veri azligi, ayarlar), graf degil
    MLP >> GCN/GAT         -> graf toplamasi zarar veriyor
    SAGE > GCN             -> kendi ozelligini korumak onemli
    MLP/SAGE ~ 0.78        -> sinir agi yeterli; kalan fark grafin kullanimi
Referans (LightGBM, ayni test kumesi): zamansiz AP 0.778 (13 ozellik) / 0.777 (gnn11);
komsu ozetli zamansiz 0.831-0.834; zamanli 0.919-0.927.

Calistirma (proje kokunden):
    python -m ml.gnn_variants --data_dir generated/toy_multiverse --horizon 60 --seeds 3
"""
from __future__ import annotations

import argparse

import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch_geometric.nn import SAGEConv

from ml import gnn_model as G


class LinkFailureMLP(nn.Module):
    """Graf kullanmayan kontrol modeli. LinkFailureGCN ile ayni boyutlar: in -> h -> h/2 -> 1."""

    def __init__(self, in_channels: int, hidden_channels: int = 32, dropout: float = 0.2):
        super().__init__()
        self.dropout = dropout
        self.lin1 = nn.Linear(in_channels, hidden_channels)
        self.lin2 = nn.Linear(hidden_channels, hidden_channels // 2)
        self.classifier = nn.Linear(hidden_channels // 2, 1)

    def forward(self, x, edge_index):  # edge_index bilerek kullanilmaz
        h = F.relu(self.lin1(x))
        h = F.dropout(h, p=self.dropout, training=self.training)
        h = F.relu(self.lin2(h))
        return self.classifier(h).squeeze(-1)


class LinkFailureSAGE(nn.Module):
    """2 katmanli GraphSAGE (ortalama toplama; kendi ozelligi ayri agirlikla korunur)."""

    def __init__(self, in_channels: int, hidden_channels: int = 32, dropout: float = 0.2,
                 root_weight: bool = True):
        super().__init__()
        self.dropout = dropout
        # root_weight=False: kendi ozelligi ayri agirlikla korunmaz, yalnizca komsu ortalamasi
        # kullanilir (kontrol: "kendini korumak" gercekten farki yaratiyor mu?)
        self.conv1 = SAGEConv(in_channels, hidden_channels, root_weight=root_weight)
        self.conv2 = SAGEConv(hidden_channels, hidden_channels // 2, root_weight=root_weight)
        self.classifier = nn.Linear(hidden_channels // 2, 1)

    def forward(self, x, edge_index):
        h = F.relu(self.conv1(x, edge_index))
        h = F.dropout(h, p=self.dropout, training=self.training)
        h = F.relu(self.conv2(h, edge_index))
        return self.classifier(h).squeeze(-1)


def build_factories(hidden: int, wanted: list[str]) -> dict:
    suffix = "" if hidden == 32 else f"-h{hidden}"
    all_f = {
        "MLP": lambda c: LinkFailureMLP(c, hidden_channels=hidden),
        "SAGE": lambda c: LinkFailureSAGE(c, hidden_channels=hidden),
        "SAGE0": lambda c: LinkFailureSAGE(c, hidden_channels=hidden, root_weight=False),
        "GCN": lambda c: G.LinkFailureGCN(c, hidden_channels=hidden),
        "GAT": lambda c: G.LinkFailureGAT(c, hidden_channels=hidden, heads=2),
    }
    unknown = [w for w in wanted if w not in all_f]
    if unknown:
        raise ValueError(f"Bilinmeyen model(ler): {unknown}; secenekler: {list(all_f)}")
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
    ap.add_argument("--hidden", type=int, default=32, help="gizli boyut (GAT icin cift olmali)")
    ap.add_argument("--models", nargs="+", default=["MLP", "SAGE", "GCN", "GAT"])
    ap.add_argument("--out", default="gnn_variants_results.csv")
    args = ap.parse_args()

    # gnn_model.run_once, MODEL_FACTORIES'i modul seviyesinde okur; burada degistiriyoruz.
    factories = build_factories(args.hidden, args.models)
    G.MODEL_FACTORIES.clear()
    G.MODEL_FACTORIES.update(factories)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    loader = G.TelemetryDataLoader(args.data_dir)
    manifest = loader.load_manifest()
    G.check_split_integrity(manifest)

    print(f"Varyant deneyi: cihaz={device}, H={args.horizon:g}s, maske={args.mask_mode}, "
          f"modeller={list(factories)}")
    dfs = {s: loader.load_split_data(s, horizon_s=args.horizon) for s in ("train", "val", "test")}
    for s, d in dfs.items():
        if d.empty:
            raise RuntimeError(f"{s} split'i bos.")

    tr = dfs["train"]
    scaler = G.FeatureScaler().fit(tr[tr["is_alive"].astype(bool)])      # yalnizca TRAIN
    builder = G.NetworkGraphBuilder(scaler=scaler, use_sink_flag=True)
    topo = G.TopologyCache(loader, manifest, args.comm_radius, args.nodes_root)
    graphs = {s: G.make_graphs(d, topo, builder) for s, d in dfs.items()}

    print("Split ozeti (maskeye giren dugumler):")
    for s in ("train", "val", "test"):
        G.split_summary(s, graphs[s], args.mask_mode)

    in_ch = graphs["train"][0].x.shape[1]
    print(f"\nOzellik sayisi: {in_ch}")
    for name, fac in factories.items():
        n_par = sum(p.numel() for p in fac(in_ch).parameters())
        print(f"  {name:10s} parametre sayisi: {n_par:,}")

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
    print(f"GNN VARYANTLARI (H={args.horizon:g}s, {args.seeds} seed, "
          f"test pozitif orani {runs['Prevalence'].iloc[0]:.2%})")
    print("=" * 110)
    print(runs.round(3).to_string(index=False))
    print("\nOrtalama / std (seedler arasi):")
    print(summary.to_string())
    print("\nReferans (LightGBM, ayni test): zamansiz AP 0.778 | komsu ozetli 0.831-0.834 | zamanli 0.919-0.927")
    runs.to_csv(args.out, index=False)
    print(f"\nKaydedildi: {args.out}")


if __name__ == "__main__":
    main()