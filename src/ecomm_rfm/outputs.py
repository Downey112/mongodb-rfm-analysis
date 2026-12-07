"""Power BI-ready output files (CSV + JSON data quality report).

All CSVs are flat, header-row, comma-separated, UTF-8; dates are ISO
YYYY-MM-DD strings; money is ringgit rounded to 2 decimals. Slicer-friendly
fields: segment, state, channel, status, order_month, month_start, order_year.

Input contract: `build_orders_clean` accepts an orders DataFrame in either of
two shapes:
- "raw": generator rows, where line items live in an `items` array
  (list of {category, quantity, unit_price_cents});
- "flat": store/Mongo-fetch rows, already flattened to `n_items` (int) and
`primary_category` (str).
If the flat columns are absent but `items` is present, `n_items` and
`primary_category` are derived deterministically: len(items) and
items[0]["category'] -- identical to the store layer's flattening rule.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .rfm import VALID_STATUS, as_date

CUSTOMER_SEGMENT_COLUMNS = [
    "customer_id", "state", "channel", "archetype", "signup_date",
    "snapshot_date", "recency_days", "frequency", "monetary_rm",
    "monetary_cents", "cluster", "engagement_score", "segment",
]

ORDERS_CLEAN_COLUMNS = [
    "order_id", "customer_id", "order_date", "order_year", "order_month",
    "month_start", "status", "is_valid", "channel", "state",
    "primary_category", "n_items", "subtotal_rm", "shipping_rm",
    "discount_rm", "total_rm",
]


def _flatten_items_if_needed(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure n_items / primary_category exist, deriving them from `items`."""
    missing = [c for c in ("n_items", "primary_category") if c not in df.columns]
    if not missing:
        return df
    if "items" not in df.columns:
        raise ValueError(
            "orders frame must provide either flattened columns "
            "('n_items', 'primary_category') or an 'items' array column; "
            f"missing: {missing}, and no 'items' column is present."
        )
    if "n_items" in missing:
        df["n_items"] = df["items"].map(len).astype(int)
    if "primary_category" in missing:
        # Same rule as store.fetch_orders_df: category of the first line item.
        df["primary_category"] = df["items"].map(lambda items: items[0]["category"])
    return df


def build_customer_segments(rfm: pd.DataFrame, customers_df: pd.DataFrame,
                            snapshot) -> pd.DataFrame:
    merged = rfm.merge(customers_df, on="customer_id", how="left")
    merged["signup_date"] = merged["signup_date"].map(
        lambda v: as_date(v).isoformat() if pd.notna(v) else ""
    )
    merged["snapshot_date"] = as_date(snapshot).isoformat()
    merged["monetary_rm"] = merged["monetary_rm"].round(2)
    merged["engagement_score"] = merged["engagement_score"].round(4)
    return merged[CUSTOMER_SEGMENT_COLUMNS].sort_values("customer_id").reset_index(drop=True)


def build_orders_clean(orders_df: pd.DataFrame) -> pd.DataFrame:
    df = orders_df.copy()
    df = _flatten_items_if_needed(df)
    df["order_ts"] = pd.to_datetime(df["order_date"])
    df["order_date"] = df["order_ts"].dt.strftime("%Y-%m-%d")
    df["order_year"] = df["order_ts"].dt.year
    df["order_month"] = df["order_ts"].dt.strftime("%Y-%m")
    df["month_start"] = df["order_ts"].dt.to_period("M").dt.strftime("%Y-%m-01")
    df["is_valid"] = df["status"] == VALID_STATUS
    for col in ("subtotal", "shipping", "discount", "total"):
        df[f"{col}_rm"] = (df[f"{col}_cents"] / 100.0).round(2)
    return df[ORDERS_CLEAN_COLUMNS].sort_values("order_id").reset_index(drop=True)


def build_monthly_sales(orders_df: pd.DataFrame) -> pd.DataFrame:
    df = orders_df.copy()
    df["order_ts"] = pd.to_datetime(df["order_date"])
    df["month_start"] = df["order_ts"].dt.to_period("M").dt.strftime("%Y-%m-01")
    df["order_year"] = df["order_ts"].dt.year
    df["order_month"] = df["order_ts"].dt.strftime("%Y-%m")
    valid = df["status"] == VALID_STATUS
    out = df.groupby(["month_start", "order_year", "order_month"], as_index=False).agg(
        orders=("order_id", "count"),
        completed_orders=("status", lambda s: int((s == VALID_STATUS).sum())),
        cancelled_orders=("status", lambda s: int((s == "cancelled").sum())),
        refunded_orders=("status", lambda s: int((s == "refunded").sum())),
        unique_customers=("customer_id", "nunique"),
        net_revenue_cents=("total_cents", lambda s: int(s[valid.loc[s.index]].sum())),
    )
    out["net_revenue_rm"] = (out["net_revenue_cents"] / 100.0).round(2)
    out["avg_order_value_rm"] = (out["net_revenue_rm"] / out["completed_orders"]
                                 .replace(0, pd.NA)).round(2)
    return out[[
        "month_start", "order_year", "order_month", "orders", "completed_orders",
        "cancelled_orders", "refunded_orders", "unique_customers",
        "net_revenue_rm", "avg_order_value_rm",
    ]].sort_values("month_start").reset_index(drop=True)


def write_csv(df: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return path


def write_data_quality(report: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    return path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
