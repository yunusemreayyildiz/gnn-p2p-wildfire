import lightgbm as lgb
import numpy as np
import pandas as pd
from ml.data_loader import TelemetryDataLoader
from ml.metrics import compute_classification_metrics, compute_lead_time

# Modelin girdi olarak alacağı telemetri öznitelikleri (Leakage kurallarına tam uyumlu)
FEATURE_COLS = [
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


class TabularGBMBaseline:

    def __init__(self):
        # Dengesiz sınıf dağılımına uygun basit bir LightGBM sınıflandırıcısı
        self.model = lgb.LGBMClassifier(
            n_estimators=50,
            max_depth=3,
            learning_rate=0.05,
            class_weight="balanced",
            random_state=42,
            verbose=-1,
        )

    def fit(self, df_train: pd.DataFrame):
        X = df_train[FEATURE_COLS]
        y = df_train["y_disconnect"].astype(int)
        self.model.fit(X, y)

    def predict_proba(self, df_test: pd.DataFrame) -> np.ndarray:
        X = df_test[FEATURE_COLS]
        # Pozitif sınıf (kopma) olasılığını döndür
        return self.model.predict_proba(X)[:, 1]


if __name__ == "__main__":
    loader = TelemetryDataLoader("data_mock")
    horizon = 120.0

    # 1. Eğitim ve Test verilerini yükle
    train_df = loader.load_split_data(split="train", horizon_s=horizon)
    test_df = loader.load_split_data(split="test", horizon_s=horizon)

    # Mock veride test kümesinde pozitif etiket olmadığından,
    # pipeline'ın çalıştığını ve erken uyarı ürettiğini görmek için train kümesinde test ediyoruz
    eval_df = train_df.copy()

    # 2. Modeli Eğit
    gbm = TabularGBMBaseline()
    gbm.fit(train_df)

    # 3. Tahmin Üret
    y_probs = gbm.predict_proba(eval_df)
    y_true = eval_df["y_disconnect"].astype(int).values

    # 4. Metrikleri Hesapla
    metrics = compute_classification_metrics(y_true, y_probs, threshold=0.5)

    eval_df["y_pred"] = (y_probs >= 0.5).astype(int)
    lead_time = compute_lead_time(eval_df, horizon_s=horizon)
    metrics["avg_lead_time_s"] = lead_time

    print(f"\n=== LIGHTGBM BASELINE SONUÇLARI (H={horizon}s) ===")
    for k, v in metrics.items():
        print(f"{k}: {v}")