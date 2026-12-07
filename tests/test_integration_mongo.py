"""Integration tests against a real MongoDB. Skip cleanly when unavailable.

Run with: uv run pytest tests/test_integration_mongo.py
Requires `docker compose up -d` (and matching .env credentials).
"""

from __future__ import annotations

import copy
import datetime

import pytest

pymongo = pytest.importorskip("pymongo")

from ecomm_rfm.config import Settings  # noqa: E402
from ecomm_rfm.generator import generate_dataset  # noqa: E402
from ecomm_rfm.rfm import (  # noqa: E402
    agg_to_rfm_frame, compute_rfm_reference, reconcile,
    run_rfm_aggregation, snapshot_date_from,
)
from ecomm_rfm.store import (  # noqa: E402
    ensure_collections, ensure_indexes, fetch_orders_df,
    get_client, load_dataset,
)

# Same values as tests/conftest.py fixtures (kept local to avoid a
# `from tests.conftest import ...` import, which breaks collection because
# `tests` is not a package).
TEST_SEED = 7
TEST_CUSTOMERS = 40


def _client_or_skip():
    settings = Settings.from_env()
    try:
        client = get_client(settings.mongo_uri, timeout_ms=2000)
        client.admin.command("ping")
    except Exception as exc:  # server down / wrong credentials
        pytest.skip(f"MongoDB not reachable at {settings.mongo_host}: {exc}")
    return client, settings


@pytest.fixture(scope="module")
def db():
    client, settings = _client_or_skip()
    db = client[settings.mongo_db + "_it"]
    db.drop_collection("customers")
    db.drop_collection("orders")
    ensure_collections(db)
    ensure_indexes(db)
    yield db
    client.close()


def _base_order():
    """A fully valid order document (channel and state included)."""
    return {
        "order_id": "ORD-TEST-BASE",
        "customer_id": "CUST-TEST-1",
        "order_date": datetime.datetime(2025, 6, 1),
        "status": "completed",
        "channel": "web",
        "state": "Selangor",
        "items": [{"category": "fashion", "quantity": 2, "unit_price_cents": 500}],
        "subtotal_cents": 1000, "shipping_cents": 0,
        "discount_cents": 0, "total_cents": 1000,
    }


def test_schema_validation_rejects_bad_status(db):
    bad = _base_order()
    bad["order_id"] = "ORD-TEST-1"
    bad["status"] = "unknown-status"
    with pytest.raises(pymongo.errors.WriteError):
        db.orders.insert_one(bad)


def test_schema_validation_rejects_negative_money(db):
    bad = _base_order()
    bad["order_id"] = "ORD-TEST-2"
    bad["total_cents"] = -5
    with pytest.raises(pymongo.errors.WriteError):
        db.orders.insert_one(bad)


def test_schema_validation_rejects_missing_channel(db):
    bad = _base_order()
    bad["order_id"] = "ORD-TEST-3"
    del bad["channel"]
    with pytest.raises(pymongo.errors.WriteError):
        db.orders.insert_one(bad)


def test_schema_validation_rejects_missing_state(db):
    bad = _base_order()
    bad["order_id"] = "ORD-TEST-4"
    del bad["state"]
    with pytest.raises(pymongo.errors.WriteError):
        db.orders.insert_one(bad)


def test_load_is_idempotent(db):
    customers, orders = generate_dataset(TEST_SEED, TEST_CUSTOMERS)
    load_dataset(db, customers, orders)
    assert db.customers.count_documents({}) == len(customers)
    assert db.orders.count_documents({}) == len(orders)
    # Re-load the same data: counts must not grow, nothing stale to delete.
    result = load_dataset(db, customers, orders)
    assert db.customers.count_documents({}) == len(customers)
    assert db.orders.count_documents({}) == len(orders)
    assert result["customers"]["deleted_stale"] == 0
    assert result["orders"]["deleted_stale"] == 0


def test_synchronized_load_removes_stale_documents(db):
    """A smaller/new-seed load must leave the database EXACTLY in sync:
    no stale customers or orders from the previous, larger load."""
    big_customers, big_orders = generate_dataset(TEST_SEED, TEST_CUSTOMERS)
    load_dataset(db, big_customers, big_orders)
    assert db.customers.count_documents({}) == len(big_customers)
    assert db.orders.count_documents({}) == len(big_orders)

    small_customers, small_orders = generate_dataset(TEST_SEED + 1, 12)
    result = load_dataset(db, small_customers, small_orders)

    # Exact replacement: the collections now contain exactly the new dataset.
    assert db.customers.count_documents({}) == len(small_customers)
    assert db.orders.count_documents({}) == len(small_orders)
    assert {d["_id"] for d in db.customers.find({}, {"_id": 1})} == {
        c["customer_id"] for c in small_customers
    }
    assert {d["_id"] for d in db.orders.find({}, {"_id": 1})} == {
        o["order_id"] for o in small_orders
    }
    # Stale counts are reported. Customer ids are sequential per dataset,
    # so 40 - 12 customers were stale; all extra orders were stale too.
    assert result["customers"]["deleted_stale"] == len(big_customers) - len(small_customers)
    assert result["orders"]["deleted_stale"] == len(big_orders) - len(small_orders)


def test_load_rejects_orphan_orders_and_leaves_db_untouched(db):
    """Validation runs BEFORE any write: a rejected load must not write or
    delete anything, and failure must never trigger the stale deletion."""
    customers, orders = generate_dataset(TEST_SEED, 10)
    load_dataset(db, customers, orders)
    n_cust = db.customers.count_documents({})
    n_ord = db.orders.count_documents({})

    orphan = copy.deepcopy(orders[0])
    orphan["order_id"] = "ORD-ORPHAN-1"
    orphan["customer_id"] = "CUST-DOES-NOT-EXIST"
    with pytest.raises(ValueError, match="customer_ids absent"):
        load_dataset(db, customers, orders + [orphan])

    # Nothing written, nothing deleted.
    assert db.customers.count_documents({}) == n_cust
    assert db.orders.count_documents({}) == n_ord


def test_load_rejects_arithmetic_mismatch_and_leaves_db_untouched(db):
    customers, orders = generate_dataset(TEST_SEED, 10)
    load_dataset(db, customers, orders)
    n_cust = db.customers.count_documents({})
    n_ord = db.orders.count_documents({})

    bad = copy.deepcopy(orders[0])
    bad["total_cents"] += 1  # breaks subtotal + shipping - discount
    with pytest.raises(ValueError, match="arithmetic"):
        load_dataset(db, customers, orders[:1] + [bad] + orders[1:])

    assert db.customers.count_documents({}) == n_cust
    assert db.orders.count_documents({}) == n_ord


def test_indexes_exist(db):
    names = {ix["name"] for ix in db.orders.list_indexes()}
    assert {"idx_orders_customer_date", "idx_orders_order_date",
            "idx_orders_status_date"} <= names
    cust_names = {ix["name"] for ix in db.customers.list_indexes()}
    assert {"idx_customers_signup_date", "idx_customers_state"} <= cust_names


def test_aggregation_reconciles_and_covers_all_customers(db):
    customers, orders = generate_dataset(TEST_SEED, TEST_CUSTOMERS)
    load_dataset(db, customers, orders)
    orders_df = fetch_orders_df(db)
    snapshot = snapshot_date_from(orders_df)
    rfm = agg_to_rfm_frame(run_rfm_aggregation(db), snapshot)
    reference = compute_rfm_reference(orders_df, snapshot)
    result = reconcile(rfm, reference, orders_df)
    assert result["passed"], result
    # RFM grain: one row per customer, every generated customer included.
    all_customers = {c["customer_id"] for c in customers}
    assert set(rfm["customer_id"]) == all_customers
    assert len(rfm) == len(customers)
