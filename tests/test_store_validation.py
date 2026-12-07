"""Application-side load validation (no MongoDB needed).

Covers store.validate_dataset:
- line-item arithmetic (subtotal / discount / total consistency),
- customer membership (reject orders with unknown customer_id),
and the $jsonSchema contract (channel/state required on orders).
"""

from __future__ import annotations

import copy

import pytest

from ecomm_rfm.store import ORDER_VALIDATOR, validate_dataset


def test_generated_dataset_passes_validation(customers_rows, orders_rows):
    stats = validate_dataset(customers_rows, orders_rows)
    assert stats == {
        "customers": len(customers_rows),
        "orders": len(orders_rows),
        "orphan_orders": 0,
        "arithmetic_errors": 0,
    }


def test_rejects_order_with_unknown_customer(customers_rows, orders_rows):
    orphan = copy.deepcopy(orders_rows[0])
    orphan["customer_id"] = "CUST-DOES-NOT-EXIST"
    with pytest.raises(ValueError, match="customer_ids absent"):
        validate_dataset(customers_rows, orders_rows + [orphan])


def test_rejects_subtotal_mismatch(customers_rows, orders_rows):
    bad = copy.deepcopy(orders_rows[0])
    bad["subtotal_cents"] += 100  # no longer equals sum(qty * unit_price)
    with pytest.raises(ValueError, match="subtotal_cents"):
        validate_dataset(customers_rows, [bad])


def test_rejects_discount_greater_than_subtotal(customers_rows, orders_rows):
    bad = copy.deepcopy(orders_rows[0])
    # Keep total consistent so only the discount rule is violated.
    bad["discount_cents"] = bad["subtotal_cents"] + 1
    bad["total_cents"] = (
        bad["subtotal_cents"] + bad["shipping_cents"] - bad["discount_cents"]
    )
    with pytest.raises(ValueError, match="discount_cents"):
        validate_dataset(customers_rows, [bad])


def test_rejects_total_mismatch(customers_rows, orders_rows):
    bad = copy.deepcopy(orders_rows[0])
    bad["total_cents"] += 1
    with pytest.raises(ValueError, match="total_cents"):
        validate_dataset(customers_rows, [bad])


def test_rejects_empty_items(customers_rows, orders_rows):
    bad = copy.deepcopy(orders_rows[0])
    bad["items"] = []
    with pytest.raises(ValueError, match="at least one line item"):
        validate_dataset(customers_rows, [bad])


def test_order_validator_requires_channel_and_state():
    """Server-side schema: exports depend on channel/state, so both are required."""
    required = ORDER_VALIDATOR["$jsonSchema"]["required"]
    assert "channel" in required
    assert "state" in required
