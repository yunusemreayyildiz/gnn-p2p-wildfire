import numpy as np
import pandas as pd
from ml.data_loader import TelemetryDataLoader
from ml.metrics import compute_classification_metrics, compute_lead_time

class PersistenceBaseline:
    """
    En temel referans model.
    Geçmiş/gelecek öğrenmez; mevcut t anındaki anlık kopukluk durumunu
    gelecek H ufku için doğrudan tahmin olarak verir.
    """
    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        # Bir düğüm anlık olarak şu durumlarda kopuk sayılır:
        is_dead = (df["is_alive"] == False)
        no_route = df["hop_to_sink"].isna()
        no_neighbors = (df["n_neighbors"] == 0)
        
        # Bu şartlardan biri bile varsa şu an kopuktur (Olasılık: 1.0, yoksa 0.0)
        current_disconnected = is_dead | no_route | no_neighbors
        return current_disconnected.astype(float).values

if __name__ == "__main__":
    loader = TelemetryDataLoader("data_mock")
    
    # Test kümesini yükleyelim (H=120s için)
    test_df = loader.load_split_data(split="train", horizon_s=120.0)
    
    # Mock veri setinde test split'i boş ise train üzerinden gösterelim
    if len(test_df) == 0:
        print("Bilgi: Test verisi boş olduğu için gösterim amaçlı train verisi kullanılıyor.")
        test_df = loader.load_split_data(split="train", horizon_s=120.0)
        
    model = PersistenceBaseline()
    
    # 1. Tahminleri üret
    y_probs = model.predict_proba(test_df)
    y_true = test_df["y_disconnect"].astype(int).values
    
    # 2. Metrikleri hesapla
    metrics = compute_classification_metrics(y_true, y_probs, threshold=0.5)
    
    # 3. Lead Time hesabı
    test_df["y_pred"] = (y_probs >= 0.5).astype(int)
    lead_time = compute_lead_time(test_df, horizon_s=120.0)
    metrics["avg_lead_time_s"] = lead_time
    
    print("\n=== PERSISTENCE BASELINE SONUÇLARI (H=120s) ===")
    for k, v in metrics.items():
        print(f"{k}: {v}")