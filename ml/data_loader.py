from pathlib import Path
from typing import Optional
import numpy as np
import pandas as pd


class TelemetryDataLoader:
    """schemas.yaml (v0.1) standardındaki tekil ve parçalı parquet dosyalarını yükler."""

    def __init__(self, data_dir: str = "generated/toy_multiverse"):
        self.data_dir = Path(data_dir)
        self.manifest_path = self._find_manifest()
        self.nodes_dir = self.data_dir / "deployments" if (self.data_dir / "deployments").exists() else self.data_dir / "nodes"
        self._df_telem_cache: Optional[pd.DataFrame] = None
        self._df_labels_cache: Optional[pd.DataFrame] = None

    def _find_manifest(self) -> Path:
        candidates = [
            self.data_dir / "scenario_manifest.parquet",
            self.data_dir / "manifest.parquet",
            self.data_dir / "manifest.csv",
            self.data_dir / "scenario_manifest.csv",
        ]
        for p in candidates:
            if p.exists():
                return p
        raise FileNotFoundError(f"Manifest dosyası bulunamadı: {self.data_dir}")

    def load_manifest(self) -> pd.DataFrame:
        if self.manifest_path.suffix == ".parquet":
            return pd.read_parquet(self.manifest_path)
        return pd.read_csv(self.manifest_path)

    def _load_all_telemetry(self) -> pd.DataFrame:
        if self._df_telem_cache is not None:
            return self._df_telem_cache
        p = self.data_dir / "telemetry" / "network_telemetry.parquet"
        if p.exists():
            self._df_telem_cache = pd.read_parquet(p)
            return self._df_telem_cache
        raise FileNotFoundError(f"Telemetri dosyası bulunamadı: {p}")

    def _load_all_labels(self) -> pd.DataFrame:
        if self._df_labels_cache is not None:
            return self._df_labels_cache
        p = self.data_dir / "labels" / "link_failure_labels.parquet"
        if p.exists():
            self._df_labels_cache = pd.read_parquet(p)
            return self._df_labels_cache
        raise FileNotFoundError(f"Etiket dosyası bulunamadı: {p}")

    def load_scenario_dataset(
        self, scenario_id: str, horizon_s: float = 60.0
    ) -> pd.DataFrame:
        df_telem = self._load_all_telemetry()
        df_labels = self._load_all_labels()

        sub_telem = df_telem[df_telem["scenario_id"] == scenario_id].copy()
        
        # float32/float64 uyumsuzluğunu önlemek için sayısal toleransla filtrele
        h_vals = pd.to_numeric(df_labels["horizon_s"], errors="coerce")
        h_mask = (df_labels["scenario_id"] == scenario_id) & np.isclose(h_vals, float(horizon_s), atol=1e-3)
        sub_labels = df_labels[h_mask].copy()

        merge_cols = ["scenario_id", "node_id", "t"]
        label_targets = ["y_disconnect", "t_disconnect_s"]

        return pd.merge(
            sub_telem,
            sub_labels[merge_cols + label_targets],
            on=merge_cols,
            how="inner",
        )

    def load_split_data(
        self, split: str = "train", horizon_s: float = 60.0
    ) -> pd.DataFrame:
        manifest = self.load_manifest()
        scenarios = set(manifest[manifest["split"] == split]["scenario_id"])

        df_telem = self._load_all_telemetry()
        df_labels = self._load_all_labels()

        sub_telem = df_telem[df_telem["scenario_id"].isin(scenarios)].copy()
        
        h_vals = pd.to_numeric(df_labels["horizon_s"], errors="coerce")
        h_mask = df_labels["scenario_id"].isin(scenarios) & np.isclose(h_vals, float(horizon_s), atol=1e-3)
        sub_labels = df_labels[h_mask].copy()

        merge_cols = ["scenario_id", "node_id", "t"]
        label_targets = ["y_disconnect", "t_disconnect_s"]

        merged = pd.merge(
            sub_telem,
            sub_labels[merge_cols + label_targets],
            on=merge_cols,
            how="inner",
        )
        return merged