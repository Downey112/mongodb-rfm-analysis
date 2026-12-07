"""Determinism and structural invariants of the synthetic data generator."""

from __future__ import annotations

from datetime import date

from ecomm_rfm.constants import ORDER_STATUSES
from ecomm_rfm.generator import END_DATE, START_DATE, generate_dataset

# Same values as tests/conftest.py fixtures (kept local to avoid a
# `from tests.conftest import ...` import, which breaks collection because
# `tests` is not a package).
TEST_SEED = 7
TEST_CUSTOMERS = 40


def test_deterministic_same_seed():
    c1, o1 = generate_dataset(TEST_SEED, TEST_CUSTOMERS)
    c2, o2 = generate_dataset(TEST_SEED, TEST_CUSTOMERS)
    assert c1 == c2
    assert o1 == o2


def test_different_seed_changes_data():
    _, o1 = generate_dataset(1, 50)
    _, o2 = generate_dataset(2, 50)
    assert o1 != o2


def test_ids_unique_and_sequential(customers_rows, orders_rows):
    cust_ids = [c["customer_id"] for c in customers_rows]
    order_ids = [o["order_id"] for o in orders_rows]
    assert len(set(cust_ids)) == len(cust_ids) == TEST_CUSTOMERS
    assert len(set(order_ids)) == len(order_ids)
    assert order_ids == sorted(order_ids)


def test_order_dates_within_window(orders_rows):
    for o in orders_rows:
        assert START_DATE <= o["order_date"] <= END_DATE


def test_order_dates_on_or_after_signup(customers_rows, orders_rows):
    """Integrity: no order may predate the customer's signup date."""
    signup = {c["customer_id"]: c["signup_date"] for c in customers_rows}
    assert signup, "customers fixture is empty"
    for o in orders_rows:
        assert o["order_date"] >= signup[o["customer_id"]], (
            f"{o['order_id']} ({o['order_date']}) predates signup "
            f"({signup[o['customer_id']]}) of {o['customer_id']}"
        )


def test_statuses_valid_enum(orders_rows):
    assert {o["status"] for o in orders_rows} <= set(ORDER_STATUSES)


def test_every_customer_has_at_least_one_completed_order(customers_rows, orders_rows):
    """RFM-grain guarantee: no customer may be silently dropped from RFM."""
    completed = {o["customer_id"] for o in orders_rows if o["status"] == "completed"}
    all_customers = {c["customer_id"] for c in customers_rows}
    assert completed == all_customers


def test_money_is_integer_cents_and_totals_add_up(orders_rows):
    for o in orders_rows:
        assert isinstance(o["total_cents"], int)
        assert o["total_cents"] >= 0
        assert o["discount_cents"] <= o["subtotal_cents"]
        assert o["total_cents"] == (
            o["subtotal_cents"] + o["shipping_cents"] - o["discount_cents"]
        )
        assert len(o["items"]) >= 1
        for item in o["items"]:
            assert item["quantity"] >= 1
            assert item["unit_price_cents"] >= 100
            assert isinstance(item["unit_price_cents"], int)


def test_orders_reference_existing_customers(customers_rows, orders_rows):
    known = {c["customer_id"] for c in customers_rows}
    assert all(o["customer_id"] in known for o in orders_rows)


def test_signup_dates_are_dates(customers_rows):
    assert all(isinstance(c["signup_date"], date) for c in customers_rows)
