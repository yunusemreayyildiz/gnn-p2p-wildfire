"""
metrics.py - Erken Uyarı ve Sınıflandırma Metrikleri Modülü (v0.2)

schemas.yaml (v0.1) standardına uygun teleometri ve etiket tabloları üzerinde
model başarımını ve olay bazlı erken uyarı (lead-time) sürelerini hesaplar.
"""

from typing import Any, Dict, Sequence
import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)


def compute_classification_metrics(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float = 0.5,
) -> Dict[str, Any]:
    y_true = np.asarray(y_true)
    y_prob = np.asarray(y_prob)

    if len(y_true) == 0:
        raise ValueError("y_true boş olamaz.")
    if len(y_true) != len(y_prob):
        raise ValueError(
            f"y_true ({len(y_true)}) ve y_prob ({len(y_prob)}) aynı uzunlukta olmalıdır."
        )
    if not np.isfinite(y_prob).all():
        raise ValueError("y_prob NaN veya sonsuz değer içeremez.")
    if ((y_prob < 0.0) | (y_prob > 1.0)).any():
        raise ValueError("y_prob değerleri [0.0, 1.0] aralığında olmalıdır.")
    if not np.isfinite(threshold) or not (0.0 <= threshold <= 1.0):
        raise ValueError("threshold [0.0, 1.0] aralığında sonlu bir sayı olmalıdır.")

    y_true = y_true.astype(int)
    unique_labels = np.unique(y_true)
    if not np.isin(unique_labels, [0, 1]).all():
        raise ValueError("y_true yalnızca ikili (0 ve 1) değerler içerebilir.")

    y_pred = (y_prob >= threshold).astype(int)
    n_samples = int(len(y_true))
    n_pos = int(np.sum(y_true))
    prevalence = float(n_pos / max(1, n_samples))

    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()

    n_neg = tn + fp
    far = float(fp / n_neg) if n_neg > 0 else 0.0

    if 0 < n_pos < n_samples:
        pr_auc = float(average_precision_score(y_true, y_prob))
    elif n_pos == 0:
        pr_auc = 0.0
    else:
        pr_auc = 1.0

    prec = float(precision_score(y_true, y_pred, zero_division=0))
    rec = float(recall_score(y_true, y_pred, zero_division=0))
    f1 = float(f1_score(y_true, y_pred, zero_division=0))

    return {
        "n_samples": n_samples,
        "n_positives": n_pos,
        "prevalence": round(prevalence, 4),
        "pr_auc": round(pr_auc, 4),
        "f1_score": round(f1, 4),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "false_alarm_rate": round(far, 4),
        "true_positives": int(tp),
        "false_positives": int(fp),
        "false_negatives": int(fn),
        "true_negatives": int(tn),
    }


def compute_lead_time_metrics(
    df_eval: pd.DataFrame,
    horizon_s: float = 60.0,
    group_cols: Sequence[str] = ("scenario_id", "node_id"),
) -> Dict[str, Any]:
    if not np.isfinite(horizon_s) or horizon_s <= 0:
        raise ValueError("horizon_s pozitif ve sonlu bir sayı olmalıdır.")

    required_cols = {"scenario_id", "node_id", "t", "y_true", "y_pred", "t_disconnect_s"}
    missing = required_cols - set(df_eval.columns)
    if missing:
        raise ValueError(f"df_eval eksik sütunlar içeriyor: {missing}")

    if df_eval.empty:
        return {
            "n_failing_nodes": 0,
            "n_detected": 0,
            "detection_rate": 0.0,
            "avg_lead_time_s": 0.0,
            "median_lead_time_s": 0.0,
            "avg_lead_frac_of_H": 0.0,
        }

    lead_times = []
    n_failing = 0

    eval_df = df_eval.copy()
    eval_df["scenario_id"] = eval_df["scenario_id"].astype(str)
    eval_df["node_id"] = eval_df["node_id"].astype(int)

    for _, g in eval_df.groupby(list(group_cols)):
        g = g.sort_values("t")

        event_rows = g.loc[(g["y_true"].astype(int) == 1) & g["t_disconnect_s"].notna()]
        if event_rows.empty:
            continue

        t_disc_vals = event_rows["t_disconnect_s"].drop_duplicates()
        t_disc = float(t_disc_vals.iloc[0])

        window_start = t_disc - float(horizon_s)
        pre = g.loc[(g["t"] < t_disc) & (g["t"] >= window_start)]

        if pre.empty:
            continue
        n_failing += 1

        run_start = None
        hit_left_boundary = False
        t_values = pre["t"].values
        p_values = pre["y_pred"].values

        for idx in range(len(t_values) - 1, -1, -1):
            t_val = float(t_values[idx])
            p_val = int(p_values[idx])

            if p_val == 1:
                run_start = t_val
                if idx == 0:
                    hit_left_boundary = True
            else:
                break

        if run_start is None:
            continue

        if hit_left_boundary:
            lead_time = float(horizon_s)
        else:
            lead_time = min(t_disc - run_start, float(horizon_s))

        lead_times.append(lead_time)

    n_detected = len(lead_times)
    avg_lt = float(np.mean(lead_times)) if lead_times else 0.0
    med_lt = float(np.median(lead_times)) if lead_times else 0.0

    return {
        "n_failing_nodes": n_failing,
        "n_detected": n_detected,
        "detection_rate": round(n_detected / n_failing, 4) if n_failing > 0 else 0.0,
        "avg_lead_time_s": round(avg_lt, 2),
        "median_lead_time_s": round(med_lt, 2),
        "avg_lead_frac_of_H": round(avg_lt / horizon_s, 4) if horizon_s > 0 and lead_times else 0.0,
    }


if __name__ == "__main__":
    print("=" * 60)
    print("METRICS.PY KAPSAMLI SANITY CHECK TESTLERİ")
    print("=" * 60)

    y_t = np.array([0, 0, 0, 1, 1])
    y_p = np.array([0.1, 0.2, 0.8, 0.9, 0.7])
    res = compute_classification_metrics(y_t, y_p, threshold=0.5)
    assert res["true_positives"] == 2
    assert res["false_positives"] == 1
    assert res["false_negatives"] == 0
    assert res["true_negatives"] == 2
    print("[+] Test 1 (Sınıflandırma Metrikleri ve Doğrulama): GEÇTİ")

    rows = []

    def add_case(sc_id: str, node: int, t_disc: float, preds: list, pos_from: float):
        for i, t in enumerate(range(0, 110, 10)):
            rows.append({
                "scenario_id": str(sc_id),
                "node_id": int(node),
                "t": float(t),
                "y_true": int(t >= pos_from and t < t_disc),
                "y_pred": int(preds[i]),
                "t_disconnect_s": float(t_disc),
            })

    add_case("F01", 1, 50.0, [1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1], 20.0)
    add_case("F01", 2, 50.0, [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], 20.0)
    add_case("F01", 3, 90.0, [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], 40.0)
    add_case("F02", 1, 40.0, [0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1], 10.0)

    df_test = pd.DataFrame(rows)
    lt_res = compute_lead_time_metrics(df_test, horizon_s=60.0)

    assert lt_res["n_failing_nodes"] == 4
    assert lt_res["n_detected"] == 3
    assert abs(lt_res["detection_rate"] - 0.75) < 1e-4
    assert abs(lt_res["avg_lead_time_s"] - 30.0) < 1e-4
    assert abs(lt_res["avg_lead_frac_of_H"] - 0.5) < 1e-4
    print("[+] Test 2 (Erken Uyarı & Lead-Time Kapsamlı Test): GEÇTİ")

    empty_df = pd.DataFrame(columns=["scenario_id", "node_id", "t", "y_true", "y_pred", "t_disconnect_s"])
    empty_res = compute_lead_time_metrics(empty_df, horizon_s=60.0)
    assert empty_res["n_failing_nodes"] == 0
    assert empty_res["detection_rate"] == 0.0
    print("[+] Test 3 (Boş Veri Kümesi Güvenliği): GEÇTİ")
    print("=" * 60)
    print("TÜM SANITY CHECK TESTLERİ BAŞARIYLA TAMAMLANDI.")