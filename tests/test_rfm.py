"""RFM contract tests (pure pandas, no MongoDB needed)."""

from __future__ import annotations

import pandas as pd
import pytest

from ecomm_rfm.rfm import (
    compute_rfm_reference, reconcile, snapshot_date_from,
)


def test_snapshot_is_one_day_after_max_valid_order(orders_df):
    snapshot = snapshot_date_from(orders_df)
    max_valid = orders_df.loc[orders_df["status"] == "completed", "order_date"].max().normalize()
    assert snapshot == max_valid + pd.Timedelta(days=1)


def test_one_row_per_customer_with_completed_orders(orders_df):
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    expected = set(
        orders_df.loc[orders_df["status"] == "completed", "customer_id"]
    )
    assert list(rfm["customer_id"]) == sorted(expected)
    assert rfm["customer_id"].is_unique


def test_rfm_covers_every_generated_customer(orders_df, customers_rows):
    """Every customer has >= 1 completed order by construction, so the
    one-row-per-customer RFM grain must include ALL generated customers."""
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    all_customers = {c["customer_id"] for c in customers_rows}
    assert set(rfm["customer_id"]) == all_customers
    assert len(rfm) == len(customers_rows)


def test_cancelled_and_refunded_excluded(orders_df):
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    invalid = orders_df[orders_df["status"] != "completed"]
    # No invalid order contributes to monetary or frequency.
    for cid in rfm["customer_id"]:
        rows = invalid[invalid["customer_id"] == cid]
        if len(rows):
            valid_total = orders_df[
                (orders_df["customer_id"] == cid)
                & (orders_df["status"] == "completed")
            ]["total_cents"].sum()
            assert rfm.loc[rfm["customer_id"] == cid, "monetary_cents"].iloc[0] == valid_total


def test_frequency_equals_distinct_valid_orders(orders_df):
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    valid = orders_df[orders_df["status"] == "completed"]
    counts = valid.groupby("customer_id")["order_id"].nunique()
    for cid in counts.index:
        assert rfm.loc[rfm["customer_id"] == cid, "frequency"].iloc[0] == counts[cid]


def test_recency_days_are_positive_integers(orders_df):
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    assert rfm["recency_days"].dtype.kind in "iu"
    assert (rfm["recency_days"] >= 1).all()


def test_reconcile_passes_when_consistent(orders_df):
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    result = reconcile(rfm, rfm.copy(), orders_df)
    assert result["passed"], result


def test_reconcile_detects_tampering(orders_df):
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    tampered = rfm.copy()
    tampered.loc[tampered.index[0], "monetary_cents"] += 1_000
    result = reconcile(tampered, rfm, orders_df)
    assert not result["passed"]
    assert result["monetary_cents_total_aggregation"] != result["monetary_cents_total_valid_orders"]


def test_no_valid_orders_raises():
    empty = pd.DataFrame(
        {"customer_id": ["C1"], "order_id": ["O1"],
         "order_date": pd.to_datetime(["2025-01-01"]),
         "status": ["refunded"], "total_cents": [100]}
    )
    with pytest.raises(ValueError):
        snapshot_date_from(empty)
