"""GCN / GAT ile düğüm düzeyinde bağlantı kopması tahmini (schemas.yaml v0.1).

Çalıştırma (proje kökünden):
    python -m ml.gnn_model --data_dir generated/toy_multiverse --horizon 60 --seeds 3
    python -m ml.gnn_model --data_dir generated/toy_multiverse --horizon 120 --seeds 3

ÖNEMLİ: --horizon değeri, karşılaştırdığın baseline satırının H değeriyle aynı olmalı.
Aynı değer hem etiket süzmesine (link_failure_labels.horizon_s) hem de erken uyarı
(lead-time) hesabına (metrics.compute_lead_time_metrics) aktarılır.

Şemaya bağlı kalınan noktalar:
- Veri okuma: TelemetryDataLoader (scenario_manifest, network_telemetry, link_failure_labels)
- Split: scenario_manifest.split (fire_id düzeyinde; burada ayrıca doğrulanır)
- Topoloji: nodes tablosundaki x, y (dataset CRS, metre) ve role (sink)
- Girdi: yalnızca network_telemetry sütunları (+ is_sink, nodes.role'den); yangın/etiket/cause girdi olmaz
"""
from __future__ import annotations

import argparse
import copy
import random
from pathlib import Path
from typing import Any, Dict

import networkx as nx
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch_geometric.loader import DataLoader
from torch_geometric.nn import GCNConv, GATConv

from ml.data_loader import TelemetryDataLoader
from ml.graph_builder import NetworkGraphBuilder, FeatureScaler
from ml.metrics import compute_classification_metrics, compute_lead_time_metrics

# baseline_results.csv başlığından farklıysa burada eşle: {"Det Rate": "Detection Rate", ...}
COLUMN_RENAME: Dict[str, str] = {}

PRED_COLS = ["scenario_id", "node_id", "t", "y_true", "t_disconnect_s", "p"]


# 1. GNN Modelleri: GCN ve GAT Mimarileri

class LinkFailureGCN(nn.Module):
    """2 katmanlı Graph Convolutional Network."""

    def __init__(self, in_channels: int, hidden_channels: int = 32, dropout: float = 0.2):
        super().__init__()
        self.dropout = dropout
        self.conv1 = GCNConv(in_channels, hidden_channels)
        self.conv2 = GCNConv(hidden_channels, hidden_channels // 2)
        self.classifier = nn.Linear(hidden_channels // 2, 1)

    def forward(self, x, edge_index):
        h = F.relu(self.conv1(x, edge_index))
        h = F.dropout(h, p=self.dropout, training=self.training)
        h = F.relu(self.conv2(h, edge_index))
        return self.classifier(h).squeeze(-1)


class LinkFailureGAT(nn.Module):
    """2 katmanlı Graph Attention Network (komşulara öğrenilen dikkat ağırlıkları)."""

    def __init__(self, in_channels: int, hidden_channels: int = 32, heads: int = 2,
                 dropout: float = 0.2):
        super().__init__()
        self.dropout = dropout
        self.gat1 = GATConv(in_channels, hidden_channels // heads, heads=heads)
        self.gat2 = GATConv(hidden_channels, hidden_channels // 2, heads=1)
        self.classifier = nn.Linear(hidden_channels // 2, 1)

    def forward(self, x, edge_index):
        h = F.elu(self.gat1(x, edge_index))
        h = F.dropout(h, p=self.dropout, training=self.training)
        h = F.elu(self.gat2(h, edge_index))
        return self.classifier(h).squeeze(-1)


MODEL_FACTORIES = {
    "GCN": lambda in_ch: LinkFailureGCN(in_ch, hidden_channels=32),
    "GAT": lambda in_ch: LinkFailureGAT(in_ch, hidden_channels=32, heads=2),
}


# 2. Veri hazırlığı: topoloji (nodes tablosu) + anlık graflar

def check_split_integrity(manifest: pd.DataFrame) -> None:
    """schemas.yaml: split fire_id düzeyinde atanır; aynı fire_id iki split'e düşmemeli."""
    n_split = manifest.groupby("fire_id")["split"].nunique()
    bad = n_split[n_split > 1].index.tolist()
    if bad:
        raise ValueError(f"Split sızıntısı: aynı fire_id birden fazla split'te: {bad}")


class TopologyCache:
    """deployment_id başına nodes tablosundan iletişim grafını kurar (yarıçap kuralı)."""

    def __init__(self, loader: TelemetryDataLoader, manifest: pd.DataFrame,
                 comm_radius: float, nodes_root: str | None = None):
        self.loader = loader
        self.comm_radius = comm_radius
        self.nodes_root = nodes_root
        self.dep_of = dict(zip(manifest["scenario_id"], manifest["deployment_id"]))
        self._cache: Dict[str, nx.Graph] = {}

    def _read_nodes(self, deployment_id: str) -> pd.DataFrame:
        roots = [Path(self.nodes_root)] if self.nodes_root else []
        roots += [self.loader.nodes_dir, self.loader.data_dir / "deployments"]
        tried = []
        for root in roots:
            for p in (root / deployment_id / "nodes.csv",
                      root / f"{deployment_id}.csv",
                      root / f"nodes_{deployment_id}.csv"):
                tried.append(str(p))
                if p.exists():
                    return pd.read_csv(p)
        raise FileNotFoundError(
            f"nodes tablosu bulunamadı (deployment_id={deployment_id}). Denenen yollar:\n  "
            + "\n  ".join(tried) + "\n--nodes_root ile doğru klasörü ver."
        )

    def get(self, scenario_id: str) -> nx.Graph:
        dep = self.dep_of[scenario_id]
        if dep not in self._cache:
            nodes = self._read_nodes(dep)
            ids = nodes["node_id"].to_numpy(dtype=np.int64)
            roles = (nodes["role"].astype(str).to_numpy() if "role" in nodes.columns
                     else np.array([""] * len(nodes)))
            xy = nodes[["x", "y"]].to_numpy(dtype=np.float64)
            dist = np.linalg.norm(xy[:, None, :] - xy[None, :, :], axis=-1)
            iu, ju = np.where(np.triu(dist <= self.comm_radius, k=1))
            G = nx.Graph()
            for i, r in zip(ids, roles):
                G.add_node(int(i), role=str(r))
            G.add_edges_from((int(ids[i]), int(ids[j])) for i, j in zip(iu, ju))
            self._cache[dep] = G
        return self._cache[dep]


def make_graphs(df: pd.DataFrame, topo: TopologyCache, builder: NetworkGraphBuilder):
    graphs = []
    for (sc_id, t), g in df.groupby(["scenario_id", "t"], sort=True):
        data = builder.build_snapshot_graph(g, None, topo.get(sc_id))
        data.scenario_id = str(sc_id)
        data.t = torch.tensor([float(t)], dtype=torch.float64)
        graphs.append(data)
    return graphs


def select_mask(g, mode: str) -> torch.Tensor:
    """Kayıp ve değerlendirmeye giren düğümler (sink'ler hiçbir modda girmez).

    all       : sink dışındaki tüm düğümler
    alive     : t anında is_alive == True olanlar
    connected : is_alive ve hop_to_sink dolu (t anında hâlâ sink'e rotası olanlar)
    """
    if mode == "all":
        return ~g.is_sink
    if mode == "alive":
        return g.alive_mask
    if mode == "connected":
        return g.connected_mask
    raise ValueError(f"Bilinmeyen mask_mode: {mode}")


def split_summary(name: str, graphs, mode: str) -> int:
    n_all = sum(int((~g.is_sink).sum()) for g in graphs)
    kept = [select_mask(g, mode) for g in graphs]
    n_kept = sum(int(k.sum()) for k in kept)
    n_pos = sum(int((g.y[k] == 1).sum()) for g, k in zip(graphs, kept))
    n_scen = len({g.scenario_id for g in graphs})
    prev = n_pos / n_kept if n_kept else float("nan")
    print(f"  {name:5s}: {n_scen} senaryo, {len(graphs)} graf | maskeye giren {n_kept}/{n_all} "
          f"düğüm-örnek | {n_pos} pozitif (oran={prev:.2%})")
    return n_kept


# 3. Eğitim, eşik arama, değerlendirme

def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


@torch.no_grad()
def predict(model, graphs, mode: str, device: str = "cpu", batch_size: int = 32) -> pd.DataFrame:
    model.eval()
    frames = []
    for b in DataLoader(graphs, batch_size=batch_size, shuffle=False):
        b = b.to(device)
        probs = torch.sigmoid(model(b.x, b.edge_index))
        keep = select_mask(b, mode)
        if int(keep.sum()) == 0:
            continue
        gidx = b.batch[keep]
        gidx_np = gidx.detach().cpu().numpy()
        frames.append(pd.DataFrame({
            "scenario_id": [b.scenario_id[i] for i in gidx_np],
            "node_id": b.node_id[keep].detach().cpu().numpy().astype(np.int64),
            "t": b.t[gidx].detach().cpu().numpy().astype(np.float64),
            "y_true": b.y[keep].detach().cpu().numpy().astype(int),
            "t_disconnect_s": b.t_disc[keep].detach().cpu().numpy().astype(np.float64),
            "p": probs[keep].detach().cpu().numpy().astype(np.float64),
        }))
    if not frames:
        return pd.DataFrame(columns=PRED_COLS)
    return pd.concat(frames, ignore_index=True)


def train_model(model, train_graphs, val_graphs, mode, max_epochs=100, patience=10,
                lr=3e-3, batch_size=16, device="cpu"):
    ys = torch.cat([g.y[select_mask(g, mode)] for g in train_graphs]).float()
    n_pos = float((ys == 1).sum())
    n_neg = float((ys == 0).sum())
    pos_weight = torch.tensor([n_neg / max(1.0, n_pos)], dtype=torch.float32, device=device)

    model = model.to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-4)
    loader = DataLoader(train_graphs, batch_size=batch_size, shuffle=True)

    best_pr, best_state, bad, epoch = float("-inf"), None, 0, 0
    for epoch in range(1, max_epochs + 1):
        model.train()
        for b in loader:
            b = b.to(device)
            keep = select_mask(b, mode)
            if int(keep.sum()) == 0:
                continue
            opt.zero_grad()
            out = model(b.x, b.edge_index)
            loss = F.binary_cross_entropy_with_logits(
                out[keep], b.y[keep].float(), pos_weight=pos_weight
            )
            loss.backward()
            opt.step()

        # Erken durdurma: validation PR-AUC (eşikten bağımsız)
        val = predict(model, val_graphs, mode, device=device)
        if val.empty or val["y_true"].nunique() < 2:
            continue  # tek sınıf varsa PR-AUC anlamsız; tüm epoch'lar koşar
        pr = compute_classification_metrics(
            val["y_true"].to_numpy(), val["p"].to_numpy(), threshold=0.5
        )["pr_auc"]
        if pr > best_pr + 1e-4:
            best_pr, best_state, bad = pr, copy.deepcopy(model.state_dict()), 0
        else:
            bad += 1
            if bad >= patience:
                break
    if best_state is not None:
        model.load_state_dict(best_state)
    else:
        best_pr = float("nan")
    return best_pr, epoch


def pick_threshold(val: pd.DataFrame) -> float:
    """Eşik yalnızca validasyonda, F1'i maksimize edecek şekilde seçilir."""
    if val.empty or val["y_true"].sum() == 0:
        print("  UYARI: validasyonda pozitif yok, eşik 0.5 bırakıldı.")
        return 0.5
    best_th, best_f1 = 0.5, -1.0
    for th in np.arange(0.05, 0.96, 0.05):
        m = compute_classification_metrics(
            val["y_true"].to_numpy(), val["p"].to_numpy(), threshold=float(th)
        )
        if m["f1_score"] > best_f1:
            best_f1, best_th = m["f1_score"], float(th)
    return best_th


def run_once(name, seed, graphs, mode, horizon_s, max_epochs, patience,
             device="cpu") -> Dict[str, Any]:
    set_seed(seed)
    in_ch = graphs["train"][0].x.shape[1]
    model = MODEL_FACTORIES[name](in_ch)

    best_val_pr, last_epoch = train_model(
        model, graphs["train"], graphs["val"], mode, max_epochs, patience, device=device
    )
    val = predict(model, graphs["val"], mode, device=device)
    th = pick_threshold(val)

    test = predict(model, graphs["test"], mode, device=device)
    if test.empty:
        raise RuntimeError("Test split'inde maskeye giren düğüm yok; --mask_mode ve veriyi kontrol et.")
    m = compute_classification_metrics(
        test["y_true"].to_numpy(), test["p"].to_numpy(), threshold=th
    )

    eval_df = test[["scenario_id", "node_id", "t", "y_true", "t_disconnect_s"]].copy()
    eval_df["y_pred"] = (test["p"].to_numpy() >= th).astype(int)
    # horizon_s mutlaka aktarılır; metrics.py varsayılanı 60 s'dir
    lt = compute_lead_time_metrics(eval_df, horizon_s=float(horizon_s))

    return {
        "Model": name,
        "Seed": seed,
        "Threshold": round(th, 3),
        "Epochs": last_epoch,
        "Val PR-AUC": round(best_val_pr, 4),
        "N": m["n_samples"],
        "N_Pos": m["n_positives"],
        "Prevalence": m["prevalence"],
        "TP": f"{m['true_positives']}/{m['n_positives']}",
        "FAR": m["false_alarm_rate"],
        "Precision": m["precision"],
        "Recall": m["recall"],
        "F1": m["f1_score"],
        "PR-AUC": m["pr_auc"],
        "Events": lt["n_failing_nodes"],
        "Detected": lt["n_detected"],
        "Det Rate": lt["detection_rate"],
        "Avg Lead (s)": lt["avg_lead_time_s"],
        "Med Lead (s)": lt["median_lead_time_s"],
        "Lead/H": lt["avg_lead_frac_of_H"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", default="generated/toy_multiverse")
    ap.add_argument("--nodes_root", default=None,
                    help="nodes dosyalarının kök klasörü (varsayılan: <data_dir>/nodes, <data_dir>/deployments)")
    ap.add_argument("--horizon", type=float, default=60.0,
                    help="saniye; karşılaştırdığın baseline'ın H değeriyle aynı olmalı")
    ap.add_argument("--comm_radius", type=float, default=320.0,
                    help="metre; toy_simulator'daki iletişim yarıçapıyla aynı olmalı")
    ap.add_argument("--mask_mode", choices=["all", "alive", "connected"], default="connected")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--patience", type=int, default=10)
    ap.add_argument("--out", default="gnn_results.csv")
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    loader = TelemetryDataLoader(args.data_dir)
    manifest = loader.load_manifest()
    check_split_integrity(manifest)

    print(f"GNN deneyi: cihaz={device}, H={args.horizon:g}s, maske={args.mask_mode}")
    dfs = {s: loader.load_split_data(s, horizon_s=args.horizon) for s in ["train", "val", "test"]}
    for s, d in dfs.items():
        if d.empty:
            raise RuntimeError(f"{s} split'i boş. Veri yolunu ve horizon_s={args.horizon:g} değerini kontrol et.")

    # Ölçekleyici yalnızca TRAIN'e fit edilir (sızıntı yok)
    tr = dfs["train"]
    scaler = FeatureScaler().fit(tr[tr["is_alive"].astype(bool)])
    builder = NetworkGraphBuilder(scaler=scaler, use_sink_flag=True)
    topo = TopologyCache(loader, manifest, args.comm_radius, args.nodes_root)

    graphs = {s: make_graphs(d, topo, builder) for s, d in dfs.items()}
    n_sink = int(graphs["train"][0].is_sink.sum())
    print(f"Özellik sayısı: {builder.n_features} | graf başına sink sayısı: {n_sink}")
    if n_sink == 0:
        print("  UYARI: sink bulunamadı (nodes.role == 'sink' yok?). Sink komşuluğu öğrenilemez.")

    print("Split özeti (maskeye giren düğümler):")
    kept = {s: split_summary(s, graphs[s], args.mask_mode) for s in ["train", "val", "test"]}
    for s, n in kept.items():
        if n == 0:
            raise RuntimeError(f"{s} split'inde maskeye giren düğüm yok. --mask_mode alive/all dene.")

    rows = []
    for name in MODEL_FACTORIES:
        for seed in range(args.seeds):
            print(f"{name} (seed={seed}) eğitiliyor...")
            rows.append(run_once(name, seed, graphs, args.mask_mode, args.horizon,
                                 args.epochs, args.patience, device=device))

    df_runs = pd.DataFrame(rows)
    metric_cols = ["Threshold", "Val PR-AUC", "FAR", "Precision", "Recall", "F1",
                   "PR-AUC", "Det Rate", "Avg Lead (s)", "Med Lead (s)"]
    summary = df_runs.groupby("Model")[metric_cols].agg(["mean", "std"]).round(3)

    df_out = df_runs.rename(columns=COLUMN_RENAME)
    print("\n" + "=" * 110)
    print(f"GNN TEST SONUÇLARI (H={args.horizon:g}s, {args.seeds} seed, "
          f"test pozitif oranı: {df_runs['Prevalence'].iloc[0]:.2%})")
    print("=" * 110)
    print(df_out.round(3).to_string(index=False))
    print("\nOrtalama / std (seedler arası):")
    print(summary.to_string())
    df_out.to_csv(args.out, index=False)
    print(f"\nKaydedildi: {args.out}")


if __name__ == "__main__":
    main()
    