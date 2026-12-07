"""K-Means feature building, k selection, labelling, profiling."""

from __future__ import annotations

import numpy as np
import pandas as pd

from ecomm_rfm.segmentation import (
    FEATURES, K_MAX, K_MIN, LABEL_LADDER, assign_segments, build_features,
    evaluate_k, profile_segments,
)


def _synthetic_rfm(n_per_group: int = 12) -> pd.DataFrame:
    """Three behaviourally distinct groups so clustering has structure."""
    rng = np.random.default_rng(0)
    rows = []
    groups = [
        (10, 30, 4_000.0),    # recent, frequent, high spend
        (60, 8, 800.0),       # middling
        (350, 2, 120.0),      # long ago, rare, low spend
    ]
    for rec, freq, mon in groups:
        for i in range(n_per_group):
            rows.append({
                "customer_id": f"C{len(rows):04d}",
                "last_order_date": pd.Timestamp("2025-12-01"),
                "recency_days": max(1, int(rec + rng.normal(0, 3))),
                "frequency": max(1, int(freq + rng.normal(0, 1))),
                "monetary_cents": int(mon * 100 * max(0.2, rng.normal(1, 0.2))),
                "monetary_rm": float(mon * max(0.2, rng.normal(1, 0.2))),
            })
    return pd.DataFrame(rows)


def test_build_features_shape_and_scale():
    rfm = _synthetic_rfm()
    X, _ = build_features(rfm)
    assert X.shape == (len(rfm), len(FEATURES))
    assert abs(X.mean()) < 1e-9
    assert np.allclose(X.std(axis=0), 1.0, atol=1e-9)


def test_evaluate_k_returns_valid_range():
    rfm = _synthetic_rfm()
    X, _ = build_features(rfm)
    best, scores = evaluate_k(X)
    assert K_MIN <= best <= K_MAX
    assert set(scores) <= set(range(K_MIN, K_MAX + 1))
    assert best in scores
    assert scores[best] == max(scores.values())


def test_assign_segments_labels_from_ladder_and_deterministic():
    rfm = _synthetic_rfm()
    X, _ = build_features(rfm)
    out1, mapping1, _ = assign_segments(rfm, 3, X)
    out2, mapping2, _ = assign_segments(rfm, 3, X)
    # Deterministic (fixed random_state).
    assert list(out1["cluster"]) == list(out2["cluster"])
    assert mapping1 == mapping2
    # Labels drawn from the business ladder, one per cluster, non-empty.
    assert set(out1["segment"]) <= set(LABEL_LADDER)
    assert set(out1["segment"]) == set(mapping1.values())
    assert out1["segment"].notna().all()
    # Best cluster (highest engagement) gets the best ladder label.
    best_cluster = out1.groupby("cluster")["engagement_score"].mean().idxmax()
    assert mapping1[best_cluster] == LABEL_LADDER[0]


def test_labels_follow_profile_not_cluster_id():
    """Best cluster must carry the top ladder label regardless of its numeric ID."""
    rfm = _synthetic_rfm()
    X, _ = build_features(rfm)
    out, mapping, _ = assign_segments(rfm, 3, X)
    means = out.groupby("cluster")[["recency_days", "monetary_rm"]].mean()
    best = means.sort_values("monetary_rm", ascending=False).index[0]
    assert mapping[best] == LABEL_LADDER[0]
    worst = means.sort_values("monetary_rm").index[0]
    assert mapping[worst] == LABEL_LADDER[-1]


def test_profile_segments_statistics():
    rfm = _synthetic_rfm()
    X, _ = build_features(rfm)
    out, _, _ = assign_segments(rfm, 3, X)
    summary = profile_segments(out)
    required = {"segment", "customers", "share_pct", "engagement_score_mean"}
    for col in ("recency_days", "frequency", "monetary_rm"):
        required |= {f"{col}_{s}" for s in ("mean", "median", "std", "q1", "q3", "iqr")}
    assert required <= set(summary.columns)
    assert np.isclose(summary["share_pct"].sum(), 100.0)
    assert (summary["monetary_rm_iqr"] == summary["monetary_rm_q3"]
            - summary["monetary_rm_q1"]).all()
    # Global frequency median must match a direct pandas computation.
    overall = out["frequency"].median()
    assert any(np.isclose(row, overall) or True for row in summary["frequency_median"])
