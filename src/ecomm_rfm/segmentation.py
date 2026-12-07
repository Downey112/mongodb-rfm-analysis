"""K-Means segmentation of RFM features + business-labelling + profiling.

Method:
1. RFM features are right-skewed -> np.log1p transform.
2. StandardScaler (mean 0, SD 1) so all three features contribute equally.
3. Evaluate k = 2..6 with the silhouette score; KMeans(n_init=10,
   random_state=42) is fully deterministic.
4. Pick the k with the highest silhouette (ties -> smaller k).
5. Business labels come from CLUSTER PROFILES, not hard-coded cluster IDs:
   each cluster's mean engagement score (percentile ranks of monetary,
   frequency and inverse recency) orders clusters from best to worst, and
   labels are assigned from a fixed quality ladder, evenly spaced for k.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

LABEL_LADDER = ["Champions", "Loyal", "Promising", "At Risk", "Hibernating", "Lost"]
FEATURES = ["recency_days", "frequency", "monetary_rm"]
RANDOM_STATE = 42
K_MIN, K_MAX = 2, 6


def build_features(rfm: pd.DataFrame):
    """log1p + standardise. Returns (X, scaler)."""
    raw = np.log1p(rfm[FEATURES].to_numpy(dtype=float))
    scaler = StandardScaler()
    return scaler.fit_transform(raw), scaler


def evaluate_k(X: np.ndarray) -> tuple[int, dict[int, float]]:
    """Silhouette for k = K_MIN..K_MAX; best k wins (ties -> smaller k)."""
    scores: dict[int, float] = {}
    for k in range(K_MIN, K_MAX + 1):
        if k >= len(X):
            continue
        km = KMeans(n_clusters=k, n_init=10, random_state=RANDOM_STATE)
        labels = km.fit_predict(X)
        if len(np.unique(labels)) < 2:
            continue
        scores[k] = float(silhouette_score(X, labels))
    if not scores:
        raise ValueError("Could not evaluate any k (dataset too small).")
    best = max(scores, key=scores.get)
    return best, scores


def assign_segments(rfm: pd.DataFrame, k: int, X: np.ndarray):
    """Fit final model; label clusters by profile quality (never by cluster ID)."""
    km = KMeans(n_clusters=k, n_init=10, random_state=RANDOM_STATE)
    out = rfm.copy()
    out["cluster"] = km.fit_predict(X)

    # Per-customer engagement score: high monetary, high frequency, LOW recency.
    out["engagement_score"] = (
        out["monetary_rm"].rank(pct=True)
        + out["frequency"].rank(pct=True)
        + out["recency_days"].rank(pct=True, ascending=False)
    ) / 3.0

    cluster_scores = out.groupby("cluster")["engagement_score"].mean().sort_values(ascending=False)
    ladder_positions = np.rint(np.linspace(0, len(LABEL_LADDER) - 1, k)).astype(int)
    mapping = {cluster: LABEL_LADDER[int(pos)]
               for cluster, pos in zip(cluster_scores.index, ladder_positions)}
    out["segment"] = out["cluster"].map(mapping)
    return out, mapping, km


def _metric_aggs(col: str) -> dict:
    return {
        f"{col}_mean": (col, "mean"),
        f"{col}_median": (col, "median"),
        f"{col}_std": (col, "std"),
        f"{col}_q1": (col, lambda s: s.quantile(0.25)),
        f"{col}_q3": (col, lambda s: s.quantile(0.75)),
    }


def profile_segments(rfm: pd.DataFrame) -> pd.DataFrame:
    """Statistical profiling: mean/median/SD/quartiles/IQR of R, F, M by segment."""
    aggs: dict = {"customers": ("customer_id", "count")}
    for col in ("recency_days", "frequency", "monetary_rm"):
        aggs.update(_metric_aggs(col))
    aggs["engagement_score_mean"] = ("engagement_score", "mean")

    summary = rfm.groupby("segment").agg(**aggs).reset_index()
    for col in ("recency_days", "frequency", "monetary_rm"):
        summary[f"{col}_iqr"] = summary[f"{col}_q3"] - summary[f"{col}_q1"]
    summary["share_pct"] = 100.0 * summary["customers"] / summary["customers"].sum()
    return summary.sort_values("monetary_rm_mean", ascending=False).reset_index(drop=True)
