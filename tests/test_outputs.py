"""CSV/JSON output builders (no MongoDB needed).

`build_orders_clean` is exercised on BOTH input shapes:
- generator-raw rows (with an `items` array), and
- store/Mongo-fetch rows (already flattened to n_items/primary_category).
"""

from __future__ import annotations

import json

import pandas as pd

from ecomm_rfm.outputs import (
    build_customer_segments, build_monthly_sales, build_orders_clean,
    write_csv, write_data_quality,
)
from ecomm_rfm.rfm import compute_rfm_reference, snapshot_date_from


def _rfm(orders_df):
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    rfm["cluster"] = 0
    rfm["engagement_score"] = 0.5
    rfm["segment"] = "Loyal"
    return rfm, snapshot


def _as_store_rows(orders_df: pd.DataFrame) -> pd.DataFrame:
    """Mimic store.fetch_orders_df: flatten `items` -> n_items/primary_category."""
    df = orders_df.copy()
    df["n_items"] = df["items"].map(len).astype(int)
    df["primary_category"] = df["items"].map(lambda items: items[0]["category"])
    return df.drop(columns=["items"])


def test_build_orders_clean_columns(orders_df):
    clean = build_orders_clean(orders_df)
    expected = set([
        "order_id", "customer_id", "order_date", "order_year", "order_month",
        "month_start", "status", "is_valid", "channel", "state",
        "primary_category", "n_items", "subtotal_rm", "shipping_rm",
        "discount_rm", "total_rm",
    ])
    assert expected == set(clean.columns)
    assert clean["order_date"].str.match(r"^\d{4}-\d{2}-\d{2}$").all()
    assert clean["month_start"].str.match(r"^\d{4}-\d{2}-01$").all()
    assert clean["is_valid"].dtype == bool
    assert clean["is_valid"].sum() == (orders_df["status"] == "completed").sum()


def test_build_orders_clean_accepts_flattened_store_rows(orders_df):
    """The Mongo-fetch shape (no `items`, n_items/primary_category present)."""
    clean = build_orders_clean(_as_store_rows(orders_df))
    assert set(clean.columns) == set([
        "order_id", "customer_id", "order_date", "order_year", "order_month",
        "month_start", "status", "is_valid", "channel", "state",
        "primary_category", "n_items", "subtotal_rm", "shipping_rm",
        "discount_rm", "total_rm",
    ])


def test_build_orders_clean_raw_and_flat_inputs_agree(orders_df):
    """Both representations must yield identical output (derivation is
    deterministic and matches the store layer's flattening rule)."""
    from_raw = build_orders_clean(orders_df)
    from_flat = build_orders_clean(_as_store_rows(orders_df))
    pd.testing.assert_frame_equal(from_raw, from_flat)


def test_build_orders_clean_rejects_missing_columns(orders_df):
    """Neither `items` nor the flattened columns -> clear error, not KeyError."""
    stripped = orders_df.drop(columns=["items"])
    try:
        build_orders_clean(stripped)
    except ValueError as exc:
        assert "n_items" in str(exc) or "primary_category" in str(exc)
    else:
        raise AssertionError("expected ValueError for missing item columns")


def test_build_monthly_sales_matches_valid_totals(orders_df):
    monthly = build_monthly_sales(orders_df)
    assert {"month_start", "net_revenue_rm", "completed_orders",
            "cancelled_orders", "refunded_orders"} <= set(monthly.columns)
    valid_total = orders_df.loc[
        orders_df["status"] == "completed", "total_cents"].sum() / 100.0
    assert abs(monthly["net_revenue_rm"].sum() - valid_total) < 0.01
    assert monthly["completed_orders"].sum() + monthly["cancelled_orders"].sum() \
        + monthly["refunded_orders"].sum() == len(orders_df)


def test_build_customer_segments_shape(orders_df, customers_rows):
    rfm, snapshot = _rfm(orders_df)
    customers_df = pd.DataFrame(customers_rows)
    seg = build_customer_segments(rfm, customers_df, snapshot)
    assert {"segment", "state", "channel", "snapshot_date",
            "recency_days", "frequency", "monetary_rm"} <= set(seg.columns)
    assert seg["customer_id"].is_unique
    assert seg["snapshot_date"].nunique() == 1


def test_write_csv_and_json(tmp_path, orders_df, customers_rows):
    rfm, snapshot = _rfm(orders_df)
    seg = build_customer_segments(rfm, pd.DataFrame(customers_rows), snapshot)
    csv_path = write_csv(seg, tmp_path / "customer_segments.csv")
    assert csv_path.exists()
    back = pd.read_csv(csv_path)
    assert list(back["customer_id"]) == list(seg["customer_id"])

    report = {"passed": True, "n": 1}
    json_path = write_data_quality(report, tmp_path / "dq.json")
    with open(json_path, encoding="utf-8") as f:
        assert json.load(f) == report
