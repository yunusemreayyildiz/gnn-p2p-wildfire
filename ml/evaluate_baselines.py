"""
evaluate_baselines.py

Evaluate simple baselines, a logistic regression and a LightGBM model for
predicting future loss of sink reachability, using the schema in
schemas.yaml (v0.1).

Expected files under --data-dir:
    scenario_manifest.parquet (or manifest.csv as a fallback)
    telemetry/network_telemetry.parquet
    labels/link_failure_labels.parquet

Example:
    python evaluate_baselines.py --data-dir generated/toy_multiverse --horizon-s 60

Methodological choices:
- Split is taken from scenario_manifest.split; split integrity is checked at
  fire_id level.
- Labels are joined by scenario_id, node_id, t and the requested horizon_s.
- Only currently alive nodes are evaluated (unless --include-dead is supplied).
- Fire-derived fields and label fields are never model features.
- Validation chooses the decision threshold (Logistic Regression, LightGBM);
  test is used only once for reporting.
- All models are evaluated on the exact same test rows, so the event catalog
  (Events) is identical for every model.
- Lead time is event-based and reported next to detection rate. It is computed
  only over detected events, so it must always be read together with
  Detection rate and FAR (FPR): an over-alarming model inflates lead time.
"""

from __future__ import annotations
# dosyanın başına
from ml.metrics import compute_lead_time_metrics 

import argparse
import warnings
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, confusion_matrix, f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


# Features permitted by schemas.yaml's network_telemetry table.
# Deliberately excludes y_disconnect, t_disconnect_s, horizon_s, cause,
# fire_id, t_arrival_s, flame_length_m, and all other fire-derived fields.
FEATURE_COLUMNS = [
    "battery_j",
    "tx_energy_j",
    "hop_to_sink",
    "n_neighbors",
    "rssi_mean_dbm",
    "snr_mean_db",
    "pdr_window",
    "pkts_tx",
    "pkts_rx",
    "pkts_fwd",
    "pkts_drop",
    "queue_len",
    "latency_mean_s",
]

KEY_COLUMNS = ["scenario_id", "node_id", "t"]
RANDOM_SEED = 42
TIME_TOL = 1e-6  # tolerance for float32-stored timestamps


def _read_manifest(data_dir: Path) -> pd.DataFrame:
    """Read the manifest, preferring the schema-aligned Parquet filename."""
    candidates = [
        data_dir / "scenario_manifest.parquet",
        data_dir / "manifest.parquet",
        data_dir / "manifest.csv",
        data_dir / "scenario_manifest.csv",
    ]
    for path in candidates:
        if path.exists():
            if path.suffix == ".parquet":
                return pd.read_parquet(path)
            return pd.read_csv(path)
    raise FileNotFoundError(
        "Manifest not found. Expected scenario_manifest.parquet or manifest.csv "
        f"under: {data_dir}"
    )


def _require_columns(df: pd.DataFrame, columns: Iterable[str], name: str) -> None:
    missing = sorted(set(columns) - set(df.columns))
    if missing:
        raise ValueError(f"{name} is missing required columns: {missing}")


def _validate_binary_labels(series: pd.Series, name: str = "y_disconnect") -> pd.Series:
    """Validate raw values before conversion, so values such as 0.5 are not silently truncated."""
    if series.isna().any():
        raise ValueError(f"{name} contains missing labels.")
    valid = series.isin([True, False, 0, 1])
    if not bool(valid.all()):
        bad = series.loc[~valid].head(5).tolist()
        raise ValueError(f"{name} must contain only boolean/0/1 values. Examples: {bad}")
    return series.astype(bool).astype(np.int8)


def load_multiverse_splits(
    data_dir: str | Path,
    horizon_s: float,
    include_dead: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load, validate, join and split the schema-defined tables."""
    data_dir = Path(data_dir)
    telemetry_path = data_dir / "telemetry" / "network_telemetry.parquet"
    labels_path = data_dir / "labels" / "link_failure_labels.parquet"

    if not telemetry_path.exists():
        raise FileNotFoundError(f"Telemetry Parquet not found: {telemetry_path}")
    if not labels_path.exists():
        raise FileNotFoundError(f"Labels Parquet not found: {labels_path}")

    manifest = _read_manifest(data_dir)
    telemetry = pd.read_parquet(telemetry_path)
    labels = pd.read_parquet(labels_path)

    _require_columns(manifest, ["scenario_id", "split", "fire_id"], "scenario_manifest")
    _require_columns(
        telemetry,
        ["scenario_id", "node_id", "t", "is_alive", *FEATURE_COLUMNS],
        "network_telemetry",
    )
    _require_columns(
        labels,
        ["scenario_id", "node_id", "t", "horizon_s", "y_disconnect", "t_disconnect_s"],
        "link_failure_labels",
    )

    if manifest["scenario_id"].duplicated().any():
        raise ValueError("scenario_manifest must contain exactly one row per scenario_id.")
    if manifest["split"].isna().any():
        raise ValueError("scenario_manifest contains rows with missing split.")

    unknown_splits = set(manifest["split"].unique()) - {"train", "val", "test"}
    if unknown_splits:
        raise ValueError(f"Unexpected split values in manifest: {sorted(unknown_splits)}")

    # The schema requires the split to be assigned at fire_id level.
    fire_split_counts = manifest.groupby("fire_id", dropna=False)["split"].nunique(dropna=False)
    leaking_fire_ids = fire_split_counts[fire_split_counts > 1].index.tolist()
    if leaking_fire_ids:
        raise ValueError(
            "Split leakage: at least one fire_id appears in multiple splits. "
            f"Examples: {leaking_fire_ids[:5]}"
        )

    if not np.isfinite(float(horizon_s)) or horizon_s <= 0:
        raise ValueError("horizon_s must be a finite positive number.")

    # Select one target horizon before joining. Small tolerance handles float32 storage.
    horizon_values = pd.to_numeric(labels["horizon_s"], errors="coerce")
    horizon_mask = np.isclose(horizon_values, float(horizon_s), rtol=0, atol=1e-4)
    if not horizon_mask.any():
        available = sorted(horizon_values.dropna().unique().tolist())
        raise ValueError(
            f"No labels found for horizon_s={horizon_s}. Available horizons: {available}"
        )
    labels = labels.loc[horizon_mask].copy()

    label_key = [*KEY_COLUMNS, "horizon_s"]
    if labels.duplicated(label_key).any():
        raise ValueError(f"link_failure_labels has duplicate primary keys: {label_key}")
    if telemetry.duplicated(KEY_COLUMNS).any():
        raise ValueError(f"network_telemetry has duplicate primary keys: {KEY_COLUMNS}")

    labels["y_disconnect"] = _validate_binary_labels(labels["y_disconnect"])
    # Labels are deliberately kept separate from feature selection below.
    labels_for_join = labels[
        [*KEY_COLUMNS, "horizon_s", "y_disconnect", "t_disconnect_s"]
    ].copy()

    joined = telemetry.merge(
        labels_for_join,
        on=KEY_COLUMNS,
        how="inner",
        validate="one_to_one",
    )
    if joined.empty:
        raise ValueError("Telemetry and labels produced no matching rows.")

    joined = joined.merge(
        manifest[["scenario_id", "split", "fire_id"]],
        on="scenario_id",
        how="left",
        validate="many_to_one",
    )
    if joined["split"].isna().any():
        missing_scenarios = joined.loc[joined["split"].isna(), "scenario_id"].unique()[:5]
        raise ValueError(
            "Some joined rows have no scenario_manifest entry. "
            f"Examples: {missing_scenarios.tolist()}"
        )

    if not include_dead:
        # At prediction time, a node that is already dead is not a meaningful
        # candidate for predicting its future loss of reachability.
        joined = joined.loc[joined["is_alive"].astype(bool)].copy()

    if joined.empty:
        raise ValueError("No rows remain after applying the current-node-alive filter.")

    # Convert feature columns to numeric and reject infinities. Nulls are allowed;
    # imputation is fitted on training data only.
    for col in FEATURE_COLUMNS:
        joined[col] = pd.to_numeric(joined[col], errors="coerce")
        if np.isinf(joined[col].to_numpy(dtype=float, na_value=np.nan)).any():
            raise ValueError(f"Feature '{col}' contains +/- infinity.")

    train = joined.loc[joined["split"] == "train"].copy()
    val = joined.loc[joined["split"] == "val"].copy()
    test = joined.loc[joined["split"] == "test"].copy()

    for split_name, frame in [("train", train), ("val", val), ("test", test)]:
        if frame.empty:
            raise ValueError(f"The {split_name} split is empty after filtering.")
    if train["y_disconnect"].nunique() < 2:
        raise ValueError("Training split must contain both positive and negative labels.")
    if val["y_disconnect"].nunique() < 2:
        warnings.warn(
            "Validation split contains only one class; threshold selection may be unstable.",
            RuntimeWarning,
        )
    if test["y_disconnect"].nunique() < 2:
        warnings.warn(
            "Test split contains only one class; some metrics (FAR/AP) may be undefined.",
            RuntimeWarning,
        )

    return train, val, test


def _classification_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_score: np.ndarray,
) -> dict[str, float | int]:
    """Compute classification metrics from predictions and continuous/binary scores."""
    y_true = np.asarray(y_true, dtype=np.int8)
    y_pred = np.asarray(y_pred, dtype=np.int8)
    y_score = np.asarray(y_score, dtype=float)

    if not (len(y_true) == len(y_pred) == len(y_score)):
        raise ValueError("y_true, y_pred and y_score must have the same length.")
    if len(y_true) == 0:
        raise ValueError("Cannot evaluate an empty test set.")
    if not np.isfinite(y_score).all() or ((y_score < 0) | (y_score > 1)).any():
        raise ValueError("y_score must contain finite values in [0, 1].")

    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    n_pos = int((y_true == 1).sum())
    n_neg = int((y_true == 0).sum())

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    far = fp / n_neg if n_neg else np.nan
    ap = average_precision_score(y_true, y_score) if n_pos else np.nan

    return {
        "N": int(len(y_true)),
        "N_Pos": n_pos,
        "Prevalence": n_pos / len(y_true),
        "TP": int(tp),
        "FP": int(fp),
        "TN": int(tn),
        "FN": int(fn),
        "FAR (FPR)": float(far),
        "Precision": float(precision),
        "Recall": float(recall),
        "F1": float(f1_score(y_true, y_pred, zero_division=0)),
        "AP": float(ap),
    }


def _lead_time_metrics(
    evaluation_rows: pd.DataFrame,
    horizon_s: float,
    prediction_col: str = "y_pred",
) -> dict[str, float | int]:
    """
    Event-based lead time.

    Event catalog: every distinct (scenario_id, node_id, t_disconnect_s) with a
    finite t_disconnect_s among the evaluated rows. Because all models share the
    same test rows, the catalog and therefore `Events` are identical across models.

    Detection window for an event: rows of the same node with
        t_disconnect_s - horizon_s <= t < t_disconnect_s.
    An event is "detected" if at least one row in that window is an alarm.
    An event with no rows in its window counts as missed (it stays in Events).

    Reported lead times (both computed over detected events only):
      - first-alarm lead  = t_disconnect_s - (earliest alarm in the window)
        -> how early the system first warned. Columns: "Avg lead (s)",
           "Median lead (s)", "Avg lead / H".
      - last-alarm lead   = t_disconnect_s - (latest alarm in the window)
        -> how much warning remained at the last alarm.
           Column: "Avg last-alarm lead (s)".
    No alarm-persistence rule is applied: a single isolated alarm counts.
    Lead time must be read together with Detection rate and FAR (FPR).
    """
    required = ["scenario_id", "node_id", "t", "t_disconnect_s", prediction_col]
    _require_columns(evaluation_rows, required, "evaluation rows")

    df = evaluation_rows[required].copy()
    df["t"] = pd.to_numeric(df["t"], errors="coerce")
    df["t_disconnect_s"] = pd.to_numeric(df["t_disconnect_s"], errors="coerce")
    df = df.loc[np.isfinite(df["t"])].copy()

    events = df.loc[
        np.isfinite(df["t_disconnect_s"]), ["scenario_id", "node_id", "t_disconnect_s"]
    ].drop_duplicates()

    # Pre-group rows per node once, so each event is a cheap array slice
    # instead of a full-frame filter.
    df = df.sort_values(["scenario_id", "node_id", "t"])
    node_rows: dict[tuple, tuple[np.ndarray, np.ndarray]] = {}
    for key, grp in df.groupby(["scenario_id", "node_id"], sort=False):
        node_rows[key] = (
            grp["t"].to_numpy(dtype=float),
            grp[prediction_col].to_numpy().astype(bool),
        )

    event_count = 0
    detected_count = 0
    first_leads: list[float] = []
    last_leads: list[float] = []

    for ev in events.itertuples(index=False):
        event_count += 1
        rows = node_rows.get((ev.scenario_id, ev.node_id))
        if rows is None:
            continue
        t_arr, alarm_arr = rows
        t_d = float(ev.t_disconnect_s)
        in_window = (t_arr >= t_d - horizon_s - TIME_TOL) & (t_arr < t_d - TIME_TOL)
        alarm_times = t_arr[in_window & alarm_arr]
        if alarm_times.size:
            detected_count += 1
            first_leads.append(t_d - float(alarm_times.min()))
            last_leads.append(t_d - float(alarm_times.max()))

    return {
        "Events": int(event_count),
        "Detected events": int(detected_count),
        "Detection rate": detected_count / event_count if event_count else np.nan,
        "Avg lead (s)": float(np.mean(first_leads)) if first_leads else np.nan,
        "Median lead (s)": float(np.median(first_leads)) if first_leads else np.nan,
        "Avg lead / H": float(np.mean(first_leads) / horizon_s) if first_leads else np.nan,
        "Avg last-alarm lead (s)": float(np.mean(last_leads)) if last_leads else np.nan,
    }


def _threshold_for_best_f1(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    candidates: Iterable[float] | None = None,
) -> tuple[float, float]:
    """Choose threshold on validation data only. Ties resolve toward the higher threshold."""
    if candidates is None:
        candidates = np.arange(0.10, 0.901, 0.025)
    best_threshold = 0.5
    best_f1 = -1.0
    for threshold in candidates:
        pred = (y_prob >= threshold).astype(np.int8)
        score = f1_score(y_true, pred, zero_division=0)
        if score > best_f1 or (np.isclose(score, best_f1) and threshold > best_threshold):
            best_f1 = float(score)
            best_threshold = float(threshold)
    return best_threshold, best_f1


def _pdr_trend_scores(
    df: pd.DataFrame,
    drop_threshold: float = 0.15,
    window_steps: int = 2,
) -> np.ndarray:
    """
    Return a binary score for a PDR-drop heuristic.

    Alarm if PDR has dropped by at least drop_threshold relative to
    window_steps observations earlier. Missing current/lagged PDR values do
    not trigger an alarm. Gaps in time are not silently treated as adjacent
    observations. The result is aligned with the row order of `df`.
    """
    if "pdr_window" not in df.columns:
        raise ValueError("PDR trend baseline requires 'pdr_window'.")
    if window_steps < 1:
        raise ValueError("window_steps must be >= 1.")

    work = df[["scenario_id", "node_id", "t", "pdr_window"]].copy()
    work["_row_order"] = np.arange(len(work))
    work = work.sort_values(["scenario_id", "node_id", "t"]).copy()
    grouped = work.groupby(["scenario_id", "node_id"], sort=False)

    lag_pdr = grouped["pdr_window"].shift(window_steps)
    lag_t = grouped["t"].shift(window_steps)
    time_gap = work["t"] - lag_t

    # Estimate the nominal sampling cadence from positive within-node intervals.
    diffs = grouped["t"].diff()
    positive_diffs = diffs.loc[diffs > 0]
    if positive_diffs.empty:
        raise ValueError("Cannot infer sampling interval for PDR trend baseline.")
    cadence = float(positive_diffs.median())
    expected_gap = cadence * window_steps
    contiguous = np.isclose(
        time_gap, expected_gap, rtol=0.05, atol=max(1e-6, cadence * 0.05)
    )

    pdr_now = pd.to_numeric(work["pdr_window"], errors="coerce")
    pdr_old = pd.to_numeric(lag_pdr, errors="coerce")
    drop = pdr_old - pdr_now
    alarm = contiguous & pdr_now.notna() & pdr_old.notna() & (drop >= drop_threshold)
    work["score"] = alarm.astype(np.float32)
    return work.sort_values("_row_order")["score"].to_numpy(dtype=float)


def run_benchmark(
    data_dir: str | Path = "generated/toy_multiverse",
    horizon_s: float = 60.0,
    output_csv: str | Path = "baseline_results.csv",
    include_dead: bool = False,
) -> pd.DataFrame:
    train, val, test = load_multiverse_splits(
        data_dir=data_dir,
        horizon_s=horizon_s,
        include_dead=include_dead,
    )

    # Shared test cohort, established once. No model-specific row dropping.
    X_train = train[FEATURE_COLUMNS].copy()
    X_val = val[FEATURE_COLUMNS].copy()
    X_test = test[FEATURE_COLUMNS].copy()
    y_train = train["y_disconnect"].to_numpy(dtype=np.int8)
    y_val = val["y_disconnect"].to_numpy(dtype=np.int8)
    y_test = test["y_disconnect"].to_numpy(dtype=np.int8)

    print("=== Dataset summary ===")
    for name, frame in [("Train", train), ("Validation", val), ("Test", test)]:
        positives = int(frame["y_disconnect"].sum())
        print(
            f"{name}: rows={len(frame):,}, positives={positives:,}, "
            f"prevalence={positives / len(frame):.4f}, "
            f"scenarios={frame['scenario_id'].nunique():,}"
        )
    print(f"Feature columns ({len(FEATURE_COLUMNS)}): {', '.join(FEATURE_COLUMNS)}")
    print(f"Prediction horizon: {horizon_s:g} s")
    print(f"Test cohort is fixed: {len(test):,} rows\n")

    # Train-only imputation for LightGBM (logistic regression imputes inside its pipeline).
    imputer = SimpleImputer(strategy="median")
    X_train_imp = imputer.fit_transform(X_train)
    X_val_imp = imputer.transform(X_val)
    X_test_imp = imputer.transform(X_test)

    # Test rows retain metadata only for evaluation/lead-time, never as features.
    test_eval = test[["scenario_id", "node_id", "t", "t_disconnect_s"]].copy()

    result_rows: list[dict[str, object]] = []

    def record_model(
        model_name: str,
        y_pred: np.ndarray,
        y_score: np.ndarray,
        threshold: float | str,
        note: str = "",
    ) -> None:
        y_pred = np.asarray(y_pred, dtype=np.int8)
        y_score = np.asarray(y_score, dtype=float)
        metrics = _classification_metrics(y_test, y_pred, y_score)
        eval_rows = test_eval.copy()
        eval_rows["y_pred"] = y_pred
        eval_rows["y_true"] = y_test.astype(int)
        lt = compute_lead_time_metrics(eval_rows, horizon_s=horizon_s)
        lead = {
            "Events": lt["n_failing_nodes"],
            "Detected events": lt["n_detected"],
            "Detection rate": lt["detection_rate"],
            "Avg lead (s)": lt["avg_lead_time_s"],
            "Median lead (s)": lt["median_lead_time_s"],
            "Avg lead / H": lt["avg_lead_frac_of_H"],
            "Avg last-alarm lead (s)": np.nan,
        }

        result_rows.append(
            {
                "Model": model_name,
                "Threshold": threshold,
                **metrics,
                **lead,
                "Note": note,
            }
        )

    # Baseline 1: predict a disconnection for every row. Maximum recall and
    # detection rate, worst specificity; reference only.
    record_model(
        "All-positive",
        np.ones(len(test), dtype=np.int8),
        np.ones(len(test), dtype=float),
        threshold="always",
        note="Reference baseline; predicts every row as positive.",
    )

    # Baseline 2: reproducible random scores.
    rng = np.random.default_rng(RANDOM_SEED)
    random_scores = rng.random(len(test))
    record_model(
        "Random (seed=42)",
        (random_scores >= 0.5).astype(np.int8),
        random_scores,
        threshold=0.5,
        note="Random scores; expected performance is prevalence-dependent.",
    )

    # Baseline 3: PDR threshold. Missing PDR is treated as no alarm.
    pdr_test = pd.to_numeric(test["pdr_window"], errors="coerce")
    pdr_alarm = (pdr_test.notna() & (pdr_test < 0.70)).to_numpy(dtype=np.int8)
    record_model(
        "PDR threshold (<0.70)",
        pdr_alarm,
        pdr_alarm.astype(float),
        threshold=0.70,
        note="Missing PDR -> no alarm; AP uses binary heuristic scores.",
    )

    # Baseline 4: PDR drop over two observations; binary heuristic.
    trend_scores = _pdr_trend_scores(test, drop_threshold=0.15, window_steps=2)
    record_model(
        "PDR trend (drop>=0.15 over 2 steps)",
        trend_scores.astype(np.int8),
        trend_scores,
        threshold="rule",
        note="Requires a contiguous time gap; missing PDR -> no alarm.",
    )

    # Logistic regression; threshold chosen on validation only.
    logistic = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            (
                "classifier",
                LogisticRegression(
                    max_iter=2000,
                    class_weight="balanced",
                    random_state=RANDOM_SEED,
                ),
            ),
        ]
    )
    logistic.fit(X_train, y_train)
    logistic_val_prob = logistic.predict_proba(X_val)[:, 1]
    logistic_threshold, logistic_val_f1 = _threshold_for_best_f1(y_val, logistic_val_prob)
    logistic_test_prob = logistic.predict_proba(X_test)[:, 1]
    record_model(
        "Logistic Regression",
        (logistic_test_prob >= logistic_threshold).astype(np.int8),
        logistic_test_prob,
        threshold=round(logistic_threshold, 4),
        note=f"Threshold chosen on validation (F1={logistic_val_f1:.4f}).",
    )

    # LightGBM; threshold chosen on validation only.
    try:
        from lightgbm import LGBMClassifier
    except ImportError as exc:
        raise ImportError(
            "LightGBM is not installed. Install it with `pip install lightgbm`, "
            "or remove the LightGBM section if you intentionally do not use it."
        ) from exc

    lgbm = LGBMClassifier(
        n_estimators=300,
        learning_rate=0.05,
        num_leaves=31,
        max_depth=-1,
        subsample=0.9,
        subsample_freq=1,  # without this, `subsample` is silently ignored by LightGBM
        colsample_bytree=0.9,
        class_weight="balanced",
        random_state=RANDOM_SEED,
        n_jobs=-1,
        verbosity=-1,
    )
    lgbm.fit(X_train_imp, y_train)
    lgbm_val_prob = lgbm.predict_proba(X_val_imp)[:, 1]
    lgbm_threshold, lgbm_val_f1 = _threshold_for_best_f1(y_val, lgbm_val_prob)
    lgbm_test_prob = lgbm.predict_proba(X_test_imp)[:, 1]
    record_model(
        "LightGBM",
        (lgbm_test_prob >= lgbm_threshold).astype(np.int8),
        lgbm_test_prob,
        threshold=round(lgbm_threshold, 4),
        note=f"Threshold chosen on validation (F1={lgbm_val_f1:.4f}).",
    )

    results = pd.DataFrame(result_rows)
    results = results[
        [
            "Model", "Threshold", "N", "N_Pos", "Prevalence",
            "TP", "FP", "TN", "FN", "FAR (FPR)", "Precision", "Recall",
            "F1", "AP", "Events", "Detected events", "Detection rate",
            "Avg lead (s)", "Median lead (s)", "Avg lead / H",
            "Avg last-alarm lead (s)", "Note",
        ]
    ]

    output_path = Path(output_csv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(output_path, index=False)

    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 240)
    print("=== Test results ===")
    print(results.to_string(index=False, float_format=lambda x: f"{x:.4f}"))
    print(f"\nSaved results to: {output_path.resolve()}")
    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate baseline and ML models for future sink-reachability loss."
    )
    parser.add_argument(
        "--data-dir",
        default="generated/toy_multiverse",
        help="Dataset root directory (default: generated/toy_multiverse).",
    )
    parser.add_argument(
        "--horizon-s",
        type=float,
        default=60.0,
        help="Target horizon in seconds; must match link_failure_labels.horizon_s.",
    )
    parser.add_argument(
        "--output-csv",
        default="baseline_results.csv",
        help="Path for the test-results CSV.",
    )
    parser.add_argument(
        "--include-dead",
        action="store_true",
        help="Include rows where is_alive=False. Normally these are excluded.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run_benchmark(
        data_dir=args.data_dir,
        horizon_s=args.horizon_s,
        output_csv=args.output_csv,
        include_dead=args.include_dead,
    )
