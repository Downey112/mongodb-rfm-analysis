"""RFM contract and reconciliation.

RFM CONTRACT (one row per customer):
- Only orders with status == "completed" are VALID. Cancelled/refunded excluded.
- snapshot_date = max valid order_date + 1 day.
- Recency   = (snapshot_date - last valid order date) in whole days.
- Frequency = count of DISTINCT valid orders (one order document == one order).
- Monetary  = sum of total_cents over valid orders (net revenue in cents).

The MongoDB aggregation computes RFM; an independent pandas implementation on
the raw orders is used to RECONCILE the aggregation, plus a global check of
monetary totals against the valid order totals.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

VALID_STATUS = "completed"

# Runs against the `orders` collection (uses idx_orders_status_date prefix).
RFM_AGGREGATION = [
    {"$match": {"status": {"$eq": VALID_STATUS}}},
    {"$group": {
        "_id": "$customer_id",
        "last_order_date": {"$max": "$order_date"},
        "frequency": {"$sum": 1},
        "monetary_cents": {"$sum": "$total_cents"},
    }},
    {"$project": {
        "_id": 0,
        "customer_id": "$_id",
        "last_order_date": 1,
        "frequency": 1,
        "monetary_cents": 1,
    }},
]


def run_rfm_aggregation(db) -> list[dict]:
    return list(db.orders.aggregate(RFM_AGGREGATION, allowDiskUse=True))


def orders_frame(rows: list[dict]) -> pd.DataFrame:
    """Generator rows -> DataFrame with order_date as pandas datetime."""
    df = pd.DataFrame(rows)
    if not df.empty:
        df["order_date"] = pd.to_datetime(df["order_date"])
    return df


def snapshot_date_from(orders_df: pd.DataFrame) -> pd.Timestamp:
    valid = orders_df.loc[orders_df["status"] == VALID_STATUS, "order_date"]
    if valid.empty:
        raise ValueError("No valid (completed) orders found; cannot define snapshot date.")
    return valid.max().normalize() + pd.Timedelta(days=1)


def _finalise(df: pd.DataFrame, snapshot: pd.Timestamp) -> pd.DataFrame:
    df = df.copy()
    df["last_order_date"] = pd.to_datetime(df["last_order_date"])
    df["recency_days"] = (snapshot - df["last_order_date"].dt.normalize()).dt.days
    df["monetary_rm"] = df["monetary_cents"] / 100.0
    return df[["customer_id", "last_order_date", "recency_days",
               "frequency", "monetary_cents", "monetary_rm"]]


def agg_to_rfm_frame(rows: list[dict], snapshot: pd.Timestamp) -> pd.DataFrame:
    """MongoDB aggregation output -> canonical RFM frame."""
    return _finalise(pd.DataFrame(rows), snapshot)


def compute_rfm_reference(orders_df: pd.DataFrame, snapshot: pd.Timestamp) -> pd.DataFrame:
    """Independent pandas implementation of the same RFM contract (for reconciliation)."""
    valid = orders_df.loc[orders_df["status"] == VALID_STATUS]
    if valid.empty:
        return pd.DataFrame(columns=["customer_id", "last_order_date", "recency_days",
                                     "frequency", "monetary_cents", "monetary_rm"])
    ref = (valid.groupby("customer_id")
                .agg(last_order_date=("order_date", "max"),
                     frequency=("order_id", "count"),
                     monetary_cents=("total_cents", "sum"))
                .reset_index())
    return _finalise(ref, snapshot)


def reconcile(rfm: pd.DataFrame, reference: pd.DataFrame,
              orders_df: pd.DataFrame) -> dict:
    """Verify aggregation against the independent reference and raw valid totals."""
    left = rfm[["customer_id", "recency_days", "frequency", "monetary_cents"]]
    right = reference[["customer_id", "recency_days", "frequency", "monetary_cents"]]
    m = left.merge(right, on="customer_id", how="outer",
                   suffixes=("_agg", "_ref"), indicator=True)
    m = m.fillna({"recency_days_agg": 0, "recency_days_ref": 0,
                  "frequency_agg": 0, "frequency_ref": 0,
                  "monetary_cents_agg": 0, "monetary_cents_ref": 0})
    valid = orders_df.loc[orders_df["status"] == VALID_STATUS, "total_cents"]
    raw_valid_total = int(valid.sum())

    result = {
        "customers_aggregation": int(len(rfm)),
        "customers_reference": int(len(reference)),
        "customers_missing_from_either_side": int((m["_merge"] != "both").sum()),
        "frequency_abs_diff_sum": int((m["frequency_agg"] - m["frequency_ref"]).abs().sum()),
        "recency_abs_diff_sum": int((m["recency_days_agg"] - m["recency_days_ref"]).abs().sum()),
        "monetary_cents_abs_diff_sum": int((m["monetary_cents_agg"] - m["monetary_cents_ref"]).abs().sum()),
        "monetary_cents_total_aggregation": int(rfm["monetary_cents"].sum()),
        "monetary_cents_total_reference": int(reference["monetary_cents"].sum()),
        "monetary_cents_total_valid_orders": raw_valid_total,
    }
    result["passed"] = (
        result["customers_missing_from_either_side"] == 0
        and result["frequency_abs_diff_sum"] == 0
        and result["recency_abs_diff_sum"] == 0
        and result["monetary_cents_abs_diff_sum"] == 0
        and result["monetary_cents_total_aggregation"] == raw_valid_total
        and result["monetary_cents_total_reference"] == raw_valid_total
    )
    return result


def as_date(x) -> date:
    """Normalise pandas Timestamp / datetime / date -> datetime.date."""
    if isinstance(x, pd.Timestamp):
        return x.date()
    if isinstance(x, date):
        return x
    return pd.Timestamp(x).date()
