"""MongoDB storage layer: schema validation, indexes, synchronised loading, reads.

Design notes (see README for rationale):
- _id of each document equals the natural business key (customer_id / order_id),
  so re-running the loader upserts in place.
- Money stored as integer cents ($jsonSchema bsonType "int", minimum 0).
- `channel`/`state` are required on every order (exports depend on them) and
  are denormalised to avoid a $lookup in the RFM aggregation and reporting.
- load_dataset is a full SYNCHRONISATION: validate input -> upsert -> delete
  stale documents not present in the incoming natural-key sets. Deletion only
  happens after the upserts succeed, and never runs for an empty input list
  (so an accidental empty load cannot wipe the collections).
- Application-side validation (validate_dataset) runs BEFORE any write:
  line-item arithmetic and customer membership are checked in Python even
  though the server-side $jsonSchema cannot express them.
"""

from __future__ import annotations

from datetime import datetime, time

import pandas as pd
from pymongo import MongoClient, ReplaceOne

from .constants import CHANNELS, MALAYSIAN_STATES, ORDER_STATUSES

CUSTOMER_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["customer_id", "state", "channel", "archetype", "signup_date"],
        "properties": {
            "customer_id": {"bsonType": "string"},
            "state": {"enum": MALAYSIAN_STATES},
            "channel": {"enum": CHANNELS},
            "archetype": {"enum": ["loyal", "regular", "occasional", "at_risk"]},
            "signup_date": {"bsonType": "date"},
        },
    }
}

ORDER_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "order_id", "customer_id", "order_date", "status",
            "channel", "state",
            "items", "subtotal_cents", "shipping_cents", "discount_cents", "total_cents",
        ],
        "properties": {
            "order_id": {"bsonType": "string"},
            "customer_id": {"bsonType": "string"},
            "order_date": {"bsonType": "date"},
            "status": {"enum": ORDER_STATUSES},
            "channel": {"enum": CHANNELS},
            "state": {"enum": MALAYSIAN_STATES},
            "items": {
                "bsonType": "array",
                "minItems": 1,
                "items": {
                    "bsonType": "object",
                    "required": ["category", "quantity", "unit_price_cents"],
                    "properties": {
                        "category": {"bsonType": "string"},
                        "quantity": {"bsonType": "int", "minimum": 1},
                        "unit_price_cents": {"bsonType": "int", "minimum": 100},
                    },
                },
            },
            "subtotal_cents": {"bsonType": "int", "minimum": 0},
            "shipping_cents": {"bsonType": "int", "minimum": 0},
            "discount_cents": {"bsonType": "int", "minimum": 0},
            "total_cents": {"bsonType": "int", "minimum": 0},
        },
    }
}


# --- Application-side validation (runs before any write) ---------------------
def _order_arithmetic_problems(o: dict) -> list[str]:
    """Cross-field checks the $jsonSchema cannot express."""
    problems = []
    items = o.get("items") or []
    if not items:
        problems.append("items must contain at least one line item")
        items_total = 0
    else:
        items_total = sum(i["quantity"] * i["unit_price_cents"] for i in items)
    if o["subtotal_cents"] != items_total:
        problems.append(
            f"subtotal_cents {o['subtotal_cents']} != sum(quantity * unit_price_cents) "
            f"{items_total}"
        )
    if o["discount_cents"] > o["subtotal_cents"]:
        problems.append(
            f"discount_cents {o['discount_cents']} > subtotal_cents {o['subtotal_cents']}"
        )
    expected_total = o["subtotal_cents"] + o["shipping_cents"] - o["discount_cents"]
    if o["total_cents"] != expected_total:
        problems.append(
            f"total_cents {o['total_cents']} != subtotal + shipping - discount "
            f"({expected_total})"
        )
    return problems


def validate_dataset(customers: list[dict], orders: list[dict]) -> dict:
    """Validate the incoming dataset; raise ValueError on any violation.

    Checks:
    - every order's customer_id exists in the incoming customers (membership);
    - every order's money arithmetic is consistent (see _order_arithmetic_problems).

    Returns a small stats dict when everything is valid.
    """
    customer_ids = {c["customer_id"] for c in customers}
    orphans = [o["order_id"] for o in orders if o["customer_id"] not in customer_ids]
    if orphans:
        raise ValueError(
            f"{len(orphans)} incoming orders reference customer_ids absent from the "
            f"incoming customers (first 5: {orphans[:5]}); refusing to load."
        )
    arithmetic_errors = []
    for o in orders:
        problems = _order_arithmetic_problems(o)
        if problems:
            arithmetic_errors.append(f"order {o['order_id']}: " + "; ".join(problems))
    if arithmetic_errors:
        raise ValueError(
            f"{len(arithmetic_errors)} incoming orders fail money-arithmetic "
            f"validation (first 3: {arithmetic_errors[:3]}); refusing to load."
        )
    return {
        "customers": len(customers),
        "orders": len(orders),
        "orphan_orders": 0,
        "arithmetic_errors": 0,
    }


def get_client(uri: str, timeout_ms: int = 5000) -> MongoClient:
    return MongoClient(uri, serverSelectionTimeoutMS=timeout_ms)


def ensure_collections(db) -> None:
    """Create collections with validators, or refresh the validator if present."""
    for name, validator in (("customers", CUSTOMER_VALIDATOR), ("orders", ORDER_VALIDATOR)):
        if name not in db.list_collection_names():
            db.create_collection(name, validator=validator)
        else:
            db.command("collMod", name, validator=validator)


def ensure_indexes(db) -> None:
    """Indexes match the real access patterns:
    - orders (customer_id, order_date): RFM aggregation group-by-customer.
    - orders (order_date): time-range reporting / monthly sales.
    - orders (status, order_date): filtering valid orders by date window.
    - customers (signup_date), customers (state): cohort/geography lookups.
    """
    db.customers.create_index([("signup_date", 1)], name="idx_customers_signup_date")
    db.customers.create_index([("state", 1)], name="idx_customers_state")
    db.orders.create_index(
        [("customer_id", 1), ("order_date", 1)], name="idx_orders_customer_date"
    )
    db.orders.create_index([("order_date", 1)], name="idx_orders_order_date")
    db.orders.create_index([("status", 1), ("order_date", 1)], name="idx_orders_status_date")


def _customer_doc(c: dict) -> dict:
    doc = dict(c)
    doc["_id"] = doc["customer_id"]
    doc["signup_date"] = datetime.combine(doc["signup_date"], time.min)
    return doc


def _order_doc(o: dict) -> dict:
    doc = dict(o)
    doc["_id"] = doc["order_id"]
    doc["order_date"] = datetime.combine(doc["order_date"], time.min)
    return doc


def load_dataset(db, customers: list[dict], orders: list[dict]) -> dict:
    """Synchronised, idempotent load.

    Order of operations (failure never deletes or partially writes):
    1. validate_dataset(customers, orders) -- rejects orphans / bad arithmetic
       BEFORE any database write.
    2. bulk upsert by natural key (_id) -- re-runs replace, never duplicate.
    3. AFTER the upserts succeed, delete documents whose _id is not in the
       incoming key sets, so a smaller or new-seed load leaves no stale rows.
       Deletion is skipped for an empty input list (safety: an accidental
       empty load cannot wipe a collection).

    Returns per-collection stats including deleted_stale counts.
    """
    validate_dataset(customers, orders)

    cust_ids = [c["customer_id"] for c in customers]
    order_ids = [o["order_id"] for o in orders]
    cust_ops = [ReplaceOne({"_id": c["customer_id"]}, _customer_doc(c), upsert=True)
                for c in customers]
    order_ops = [ReplaceOne({"_id": o["order_id"]}, _order_doc(o), upsert=True)
                 for o in orders]
    c_res = db.customers.bulk_write(cust_ops, ordered=False) if cust_ops else None
    o_res = db.orders.bulk_write(order_ops, ordered=False) if order_ops else None

    # Stale cleanup: only after successful upserts, never for empty inputs.
    del_cust = (db.customers.delete_many({"_id": {"$nin": cust_ids}}).deleted_count
                if cust_ids else 0)
    del_ord = (db.orders.delete_many({"_id": {"$nin": order_ids}}).deleted_count
               if order_ids else 0)

    return {
        "customers": {
            "documents": len(customers),
            "matched": c_res.matched_count if c_res else 0,
            "upserted": c_res.upserted_count if c_res else 0,
            "modified": c_res.modified_count if c_res else 0,
            "deleted_stale": del_cust,
        },
        "orders": {
            "documents": len(orders),
            "matched": o_res.matched_count if o_res else 0,
            "upserted": o_res.upserted_count if o_res else 0,
            "modified": o_res.modified_count if o_res else 0,
            "deleted_stale": del_ord,
        },
    }


# --- Read paths --------------------------------------------------------------
def fetch_customers_df(db) -> pd.DataFrame:
    rows = [
        {
            "customer_id": d["customer_id"],
            "state": d["state"],
            "channel": d["channel"],
            "archetype": d["archetype"],
            "signup_date": d["signup_date"],
        }
        for d in db.customers.find({}, {"_id": 0})
    ]
    return pd.DataFrame(rows)


def fetch_orders_df(db) -> pd.DataFrame:
    rows = []
    for d in db.orders.find({}, {"_id": 0}):
        items = d["items"]
        rows.append({
            "order_id": d["order_id"],
            "customer_id": d["customer_id"],
            "order_date": d["order_date"],
            "status": d["status"],
            "channel": d.get("channel"),
            "state": d.get("state"),
            "n_items": len(items),
            "primary_category": items[0]["category"],
            "subtotal_cents": d["subtotal_cents"],
            "shipping_cents": d["shipping_cents"],
            "discount_cents": d["discount_cents"],
            "total_cents": d["total_cents"],
        })
    return pd.DataFrame(rows)
