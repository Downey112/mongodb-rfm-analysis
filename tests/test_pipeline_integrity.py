"""Pure-pandas tests for the analysis-time referential-integrity helper.

Exercises pipeline.check_referential_integrity without MongoDB, so the
suite stays non-brittle.
"""

from __future__ import annotations

import pandas as pd
import pytest

from ecomm_rfm.pipeline import check_referential_integrity
from ecomm_rfm.rfm import compute_rfm_reference, snapshot_date_from


def _customers_df(ids):
    return pd.DataFrame({
        "customer_id": ids,
        "state": ["Selangor"] * len(ids),
        "channel": ["web"] * len(ids),
        "archetype": ["regular"] * len(ids),
    })


def test_clean_data_reports_zeros(orders_df, customers_rows):
    customers_df = pd.DataFrame(customers_rows)
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    result = check_referential_integrity(orders_df, customers_df, rfm)
    assert result["orphan_order_customer_ids"] == 0
    assert result["orphan_examples"] == []
    assert result["customers_missing_attributes"] == 0


def test_detects_orphan_orders(orders_df, customers_rows):
    """One order references a customer absent from the customers collection."""
    customers_df = pd.DataFrame(customers_rows)
    orphan_order = orders_df.iloc[[0]].copy()
    orphan_order["customer_id"] = "CUST-GHOST-999"
    tainted = pd.concat([orders_df, orphan_order], ignore_index=True)
    snapshot = snapshot_date_from(orders_df)  # snapshot from clean data is fine
    rfm = compute_rfm_reference(orders_df, snapshot)
    result = check_referential_integrity(tainted, customers_df, rfm)
    assert result["orphan_order_customer_ids"] == 1
    assert "CUST-GHOST-999" in result["orphan_examples"]


def test_detects_customers_missing_attributes(orders_df, customers_rows):
    """An RFM customer with no matching customers row loses state/channel/etc."""
    customers_df = pd.DataFrame(customers_rows)
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    ghost = rfm.iloc[[0]].copy()
    ghost["customer_id"] = "CUST-MISSING-999"
    tainted = pd.concat([rfm, ghost], ignore_index=True)
    result = check_referential_integrity(orders_df, customers_df, tainted)
    assert result["customers_missing_attributes"] == 1
    assert result["orphan_order_customer_ids"] == 0


def test_report_fields_always_present(orders_df, customers_rows):
    """The data-quality contract: keys exist even when everything is clean."""
    customers_df = pd.DataFrame(customers_rows)
    snapshot = snapshot_date_from(orders_df)
    rfm = compute_rfm_reference(orders_df, snapshot)
    result = check_referential_integrity(orders_df, customers_df, rfm)
    assert set(result) == {
        "orphan_order_customer_ids", "orphan_examples",
        "customers_missing_attributes",
    }
