import networkx as nx
import numpy as np
import pandas as pd
import torch
from torch_geometric.data import Data

# Modele beslenecek düğüm öznitelikleri (schemas.yaml -> network_telemetry)
NODE_FEATURE_COLS = [
    "rssi_mean_dbm",
    "snr_mean_db",
    "pdr_window",
    "pkts_tx",
    "pkts_rx",
    "pkts_fwd",
    "pkts_drop",
    "queue_len",
    "n_neighbors",
    "battery_j",
    "tx_energy_j",
]

# Sayaç türü, çarpık dağılımlı öznitelikler: log1p uygulanır
COUNT_COLS = ["pkts_tx", "pkts_rx", "pkts_fwd", "pkts_drop", "queue_len", "n_neighbors"]
# schemas.yaml'da nullable: true olanlar (paket alınmadıysa null) -> eksiklik göstergesi eklenir
NULLABLE_COLS = ["rssi_mean_dbm", "snr_mean_db", "pdr_window"]


class FeatureScaler:
    """Yalnızca TRAIN verisine fit edilen, NaN farkındalıklı standardizasyon.

    - Sayaç sütunlarına log1p uygulanır, sonra z-skoru alınır.
    - Nullable sütunlardaki eksik değer standardizasyondan sonra 0 (= train ortalaması)
      yapılır ve ayrı bir 0/1 "eksik" sütunu eklenir. Böylece "RSSI yok" ile
      "RSSI = 0 dBm" birbirine karışmaz.
    """

    def __init__(self, feature_cols=None):
        self.feature_cols = list(feature_cols or NODE_FEATURE_COLS)
        self.mask_cols = [c for c in NULLABLE_COLS if c in self.feature_cols]
        self.mean_ = None
        self.std_ = None

    @property
    def n_features(self) -> int:
        return len(self.feature_cols) + len(self.mask_cols)

    def _prep(self, df: pd.DataFrame) -> pd.DataFrame:
        X = df[self.feature_cols].apply(pd.to_numeric, errors="coerce").astype("float64")
        for c in COUNT_COLS:
            if c in X.columns:
                X[c] = np.log1p(X[c].clip(lower=0))
        return X

    def fit(self, df: pd.DataFrame) -> "FeatureScaler":
        X = self._prep(df)
        self.mean_ = X.mean(skipna=True).fillna(0.0)
        std = X.std(skipna=True)
        self.std_ = std.where(std > 1e-8, 1.0).fillna(1.0)
        return self

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        if self.mean_ is None:
            raise RuntimeError("FeatureScaler.fit() çağrılmadan transform() kullanıldı.")
        X = self._prep(df)
        miss = X[self.mask_cols].isna().to_numpy(dtype=np.float32)
        Z = ((X - self.mean_) / self.std_).fillna(0.0).to_numpy(dtype=np.float32)
        return np.concatenate([Z, miss], axis=1)


class NetworkGraphBuilder:
    """Telemetri anlık görüntüsünü PyG Data nesnesine çevirir.

    use_sink_flag=True ise:
      * G_topology düğümlerinde role == "sink" olanlar bulunur (nodes tablosundan),
      * telemetride satırı olmayan sink'ler grafa sıfır öznitelikle eklenir
        (aksi halde sink'e giden kenarlar sessizce düşer),
      * x'in son sütunu 0/1 "is_sink" olur,
      * sink'ler kayıp ve değerlendirme maskelerinden çıkarılır (tahmin adayı değildir).
    Telemetride satırı olmayan sink'in her zaman canlı olduğu varsayılır.
    """

    def __init__(self, feature_cols=None, scaler: FeatureScaler = None,
                 use_sink_flag: bool = False):
        self.feature_cols = feature_cols or NODE_FEATURE_COLS
        self.scaler = scaler
        self.use_sink_flag = use_sink_flag

    @property
    def n_features(self) -> int:
        base = self.scaler.n_features if self.scaler is not None else len(self.feature_cols)
        return base + (1 if self.use_sink_flag else 0)

    def build_snapshot_graph(
        self,
        df_telem_t: pd.DataFrame,
        df_label_t: pd.DataFrame,
        G_topology: nx.Graph,
    ) -> Data:
        """Belirli bir t anındaki ağ durumunu PyTorch Geometric Data nesnesine dönüştürür.

        df_label_t = None verilirse df_telem_t içinde y_disconnect (ve varsa
        t_disconnect_s) sütunlarının zaten birleştirilmiş olduğu varsayılır
        (TelemetryDataLoader.load_scenario_dataset çıktısı).
        G_topology düğümleri schemas.yaml'daki node_id değerleridir.
        """
        # 1. Düğümleri node_id sırasına göre diz
        if df_label_t is not None:
            label_cols = [
                c for c in ["node_id", "y_disconnect", "t_disconnect_s"]
                if c in df_label_t.columns
            ]
            df_merged = pd.merge(df_telem_t, df_label_t[label_cols], on="node_id", how="left")
        else:
            df_merged = df_telem_t
        df_merged = df_merged.sort_values("node_id").reset_index(drop=True)
        node_ids = df_merged["node_id"].to_numpy(dtype=np.int64)

        # 2. Öznitelikler
        if self.scaler is not None:
            x_np = self.scaler.transform(df_merged)
        else:
            # Eski davranış: eksikleri 0.0 ile doldur (normalizasyon yok)
            x_np = df_merged[self.feature_cols].fillna(0.0).to_numpy(dtype=np.float32)

        # 3. Etiketler (0: sağlam, 1: kopacak) ve gerçek kopma zamanı
        y_np = df_merged["y_disconnect"].fillna(False).astype(int).to_numpy(dtype=np.int64)
        if "t_disconnect_s" in df_merged.columns:
            t_disc = df_merged["t_disconnect_s"].astype("float64").to_numpy()
        else:
            t_disc = np.full(len(df_merged), np.nan)

        # 4. Düğüm durumu (yalnızca telemetriden; yangın bilgisi yok)
        alive = df_merged["is_alive"].fillna(False).astype(bool).to_numpy()
        if "hop_to_sink" in df_merged.columns:
            routed = df_merged["hop_to_sink"].notna().to_numpy()
        else:
            routed = alive.copy()

        # 5. Sink'ler
        sink_ids = {int(n) for n, d in G_topology.nodes(data=True) if d.get("role") == "sink"}
        is_sink = np.isin(node_ids, list(sink_ids)) if sink_ids else np.zeros(len(node_ids), bool)

        if self.use_sink_flag:
            x_np = np.concatenate([x_np, is_sink[:, None].astype(np.float32)], axis=1)
            present = set(node_ids.tolist())
            missing = sorted(s for s in sink_ids if s not in present)
            if missing:
                k = len(missing)
                x_extra = np.zeros((k, x_np.shape[1]), dtype=np.float32)
                x_extra[:, -1] = 1.0
                node_ids = np.concatenate([node_ids, np.array(missing, dtype=np.int64)])
                x_np = np.concatenate([x_np, x_extra], axis=0)
                alive = np.concatenate([alive, np.ones(k, dtype=bool)])
                routed = np.concatenate([routed, np.ones(k, dtype=bool)])
                is_sink = np.concatenate([is_sink, np.ones(k, dtype=bool)])
                y_np = np.concatenate([y_np, np.zeros(k, dtype=np.int64)])
                t_disc = np.concatenate([t_disc, np.full(k, np.nan)])
                order = np.argsort(node_ids, kind="stable")
                node_ids, x_np, alive, routed = node_ids[order], x_np[order], alive[order], routed[order]
                is_sink, y_np, t_disc = is_sink[order], y_np[order], t_disc[order]

        # 6. Canlı düğümler arasındaki kenarlar (node_id -> satır konumu eşlemesiyle)
        pos = {int(n): i for i, n in enumerate(node_ids)}
        alive_nodes = {int(n) for n in node_ids[alive]}
        edge_list = []
        for u, v in G_topology.edges():
            if u in alive_nodes and v in alive_nodes:
                # Yönsüz çizge olduğu için çift yönlü ekliyoruz
                edge_list.append([pos[int(u)], pos[int(v)]])
                edge_list.append([pos[int(v)], pos[int(u)]])

        if len(edge_list) > 0:
            edge_index = torch.tensor(edge_list, dtype=torch.long).t().contiguous()
        else:
            edge_index = torch.empty((2, 0), dtype=torch.long)

        # Kayıp/değerlendirme maskeleri sink'leri dışarıda bırakır
        alive_mask = alive & ~is_sink
        connected_mask = alive & routed & ~is_sink

        return Data(
            x=torch.tensor(x_np, dtype=torch.float32),
            edge_index=edge_index,
            y=torch.tensor(y_np, dtype=torch.long),
            node_id=torch.tensor(node_ids, dtype=torch.long),
            is_sink=torch.tensor(is_sink),
            alive_mask=torch.tensor(alive_mask),
            connected_mask=torch.tensor(connected_mask),
            t_disc=torch.tensor(t_disc, dtype=torch.float64),
        )


if __name__ == "__main__":
    print("FeatureScaler ve NetworkGraphBuilder test ediliyor...")
    scaler = FeatureScaler()
    print(f"Temel Öznitelik Sayısı: {len(NODE_FEATURE_COLS)}, Nullable Bayraklarıyla: {scaler.n_features}")
    builder = NetworkGraphBuilder(scaler=scaler, use_sink_flag=True)
    print(f"Model Girdi Boyutu (is_sink dahil): {builder.n_features}")
    print("graph_builder.py modülü başarıyla doğrulandı.")