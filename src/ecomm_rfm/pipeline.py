"""End-to-end analysis pipeline: MongoDB -> aggregation -> reconciliation ->
referential-integrity checks -> K-Means segmentation -> profiling ->
Power BI CSVs + data quality report.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import outputs as out
from .config import Settings
from .rfm import (
    agg_to_rfm_frame, compute_rfm_reference, reconcile, run_rfm_aggregation,
    snapshot_date_from,
)
from .segmentation import assign_segments, build_features, evaluate_k, profile_segments
from .store import fetch_customers_df, fetch_orders_df, get_client

_ATTRIBUTE_COLUMNS = ["state", "channel", "archetype"]


def check_referential_integrity(orders_df: pd.DataFrame,
                                customers_df: pd.DataFrame,
                                rfm: pd.DataFrame) -> dict:
    """Pure helper (no I/O): protect customer/order membership at analysis time.

    - Orphan orders: order rows whose customer_id is not in the customers
      collection.
    - Missing customer attributes: RFM rows that lose state/channel/archetype
      after the left-merge with customers (i.e. no matching customer row).

    Returns counts (and up to 5 example orphan ids) even when everything is
    clean, so the data-quality report always records these fields.
    """
    known_customers = set(customers_df["customer_id"])
    orphan_ids = sorted(set(orders_df["customer_id"]) - known_customers)
    merged = rfm[["customer_id"]].merge(
        customers_df[["customer_id", *_ATTRIBUTE_COLUMNS]],
        on="customer_id", how="left",
    )
    missing_attributes = int(merged[_ATTRIBUTE_COLUMNS].isna().any(axis=1).sum())
    return {
        "orphan_order_customer_ids": len(orphan_ids),
        "orphan_examples": orphan_ids[:5],
        "customers_missing_attributes": missing_attributes,
    }


def run_analysis(settings: Settings) -> dict:
    client = get_client(settings.mongo_uri)
    try:
        db = client[settings.mongo_db]

        orders_df = fetch_orders_df(db)
        customers_df = fetch_customers_df(db)
        if orders_df.empty or customers_df.empty:
            raise RuntimeError(
                "MongoDB collections are empty. Run `ecomm-rfm load` (or `all`) first."
            )

        snapshot = snapshot_date_from(orders_df)

        # 1) RFM from the MongoDB aggregation pipeline.
        agg_rows = run_rfm_aggregation(db)
        rfm = agg_to_rfm_frame(agg_rows, snapshot)

        # 2) Reconcile against an independent pandas computation + raw valid totals.
        reference = compute_rfm_reference(orders_df, snapshot)
        reconciliation = reconcile(rfm, reference, orders_df)
        if not reconciliation["passed"]:
            raise RuntimeError(f"RFM reconciliation failed: {reconciliation}")

        # 3) Referential integrity: fail clearly on orphans / missing attributes.
        integrity = check_referential_integrity(orders_df, customers_df, rfm)
        if integrity["orphan_order_customer_ids"] or integrity["customers_missing_attributes"]:
            raise RuntimeError(
                "Referential integrity failed: "
                f"{integrity['orphan_order_customer_ids']} orphan order customer_ids "
                f"(examples: {integrity['orphan_examples']}), "
                f"{integrity['customers_missing_attributes']} RFM customers missing "
                "state/channel/archetype after the customers merge."
            )

        # 4) K-Means segmentation.
        X, _scaler = build_features(rfm)
        best_k, silhouette_scores = evaluate_k(X)
        rfm, label_mapping, _model = assign_segments(rfm, best_k, X)

        # 5) Statistical profiling by segment.
        segment_summary = profile_segments(rfm)

        # 6) Power BI outputs.
        out_dir = Path(settings.output_dir)
        files = {}
        files["customer_segments"] = str(out.write_csv(
            out.build_customer_segments(rfm, customers_df, snapshot),
            out_dir / "customer_segments.csv"))
        files["segment_summary"] = str(out.write_csv(
            segment_summary, out_dir / "segment_summary.csv"))
        files["monthly_sales"] = str(out.write_csv(
            out.build_monthly_sales(orders_df), out_dir / "monthly_sales.csv"))
        files["orders_clean"] = str(out.write_csv(
            out.build_orders_clean(orders_df), out_dir / "orders_clean.csv"))

        # 7) Data quality report (integrity fields always recorded, even at 0).
        status_counts = orders_df["status"].value_counts().to_dict()
        report = {
            "generated_at": out.utc_now_iso(),
            "seed": settings.seed,
            "n_customers": int(len(customers_df)),
            "n_orders": int(len(orders_df)),
            "status_counts": {str(k): int(v) for k, v in status_counts.items()},
            "order_date_min": str(orders_df["order_date"].min().date()),
            "order_date_max": str(orders_df["order_date"].max().date()),
            "snapshot_date": snapshot.date().isoformat(),
            "rfm_contract": {
                "valid_status": "completed",
                "excluded_statuses": ["cancelled", "refunded"],
                "recency_definition": "days from last valid order to snapshot_date "
                                      "(snapshot = max valid order date + 1 day)",
                "frequency_definition": "count of distinct valid orders",
                "monetary_definition": "sum of total_cents over valid orders (net revenue)",
            },
            "customers_with_zero_valid_orders": int(
                len(customers_df) - len(rfm)),
            "orders_with_negative_total": int(
                (orders_df["total_cents"] < 0).sum()),
            "orders_with_missing_state_or_channel": int(
                orders_df[["state", "channel"]].isna().any(axis=1).sum()),
            "integrity": integrity,
            "reconciliation": reconciliation,
            "kmeans": {
                "k_selected": int(best_k),
                "silhouette_by_k": {str(k): round(v, 4)
                                    for k, v in silhouette_scores.items()},
                "cluster_to_segment_mapping": {str(k): v for k, v in label_mapping.items()},
                "random_state": 42,
                "preprocessing": ["log1p", "StandardScaler"],
            },
            "outputs": files,
        }
        files["data_quality_report"] = str(out.write_data_quality(
            report, out_dir / "data_quality_report.json"))
        report["outputs"] = files
        out.write_data_quality(report, out_dir / "data_quality_report.json")

        return report
    finally:
        client.close()
