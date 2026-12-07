"""Deterministic synthetic data generator for Malaysian e-commerce orders.

Same SEED -> byte-identical dataset. Money is integer cents end-to-end.
Output: list[dict] customers and list[dict] orders, serialised to JSONL
so the Mongo loading step can be replayed independently.

Two integrity guarantees, both by construction:
- Every generated customer has at least one COMPLETED order (repair-after-draw
  in _generate_orders), so customer-level RFM covers all customers.
- Every order date falls on or after the customer's signup_date (each
  customer's day-sampling window starts at their signup date).

Both rules consume no additional RNG calls, so the dataset stays fully
deterministic per seed.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .constants import (
    ARCHETYPES, CAMPAIGN_DAYS, CATEGORY_MEAN_PRICE_CENTS, CATEGORY_WEIGHTS,
    CHANNELS, CHANNEL_WEIGHTS, FESTIVE_BOOST, MALAYSIAN_STATES,
    MONTH_FACTOR, ORDER_STATUSES, ORDER_STATUS_PROBS, STATE_WEIGHTS,
    WEEKDAY_FACTOR, is_festive,
)

# Fixed 2-year simulation window (deterministic, timezone: dates only).
START_DATE = date(2024, 1, 1)
END_DATE = date(2025, 12, 31)

_CATEGORY_NAMES = list(CATEGORY_MEAN_PRICE_CENTS)
_ARCHETYPE_NAMES = list(ARCHETYPES)
_VALID_STATUS = "completed"


def _all_days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def build_day_weights(days: list[date]) -> np.ndarray:
    """Per-day order-intensity weights: month seasonality x weekday x campaigns."""
    weights = []
    for d in days:
        w = MONTH_FACTOR[d.month] * WEEKDAY_FACTOR[d.weekday()]
        if (d.month, d.day) in CAMPAIGN_DAYS:
            w *= CAMPAIGN_DAYS[(d.month, d.day)]
        if is_festive(d):
            w *= FESTIVE_BOOST
        weights.append(w)
    return np.asarray(weights, dtype=float)


def _generate_customers(n: int, rng: np.random.Generator) -> list[dict]:
    states = np.asarray(MALAYSIAN_STATES)
    state_p = np.asarray(STATE_WEIGHTS, dtype=float)
    channels = np.asarray(CHANNELS)
    channel_p = np.asarray(CHANNEL_WEIGHTS, dtype=float)
    arch_p = np.asarray([ARCHETYPES[a]["share"] for a in _ARCHETYPE_NAMES], dtype=float)
    signup_lo = (START_DATE - timedelta(days=540)).toordinal()
    signup_hi = (END_DATE - timedelta(days=60)).toordinal()

    customers = []
    for i in range(n):
        archetype = str(rng.choice(_ARCHETYPE_NAMES, p=arch_p))
        customers.append({
            "customer_id": f"CUST-{i + 1:06d}",
            "state": str(rng.choice(states, p=state_p)),
            "channel": str(rng.choice(channels, p=channel_p)),
            "archetype": archetype,
            "signup_date": date.fromordinal(int(rng.integers(signup_lo, signup_hi))),
        })
    return customers


def _make_order(order_id: str, cust: dict, d: date,
                rng: np.random.Generator) -> dict:
    n_items = int(rng.integers(1, 4))  # 1..3 line items
    items, subtotal = [], 0
    for _ in range(n_items):
        cat = str(rng.choice(_CATEGORY_NAMES, p=np.asarray(CATEGORY_WEIGHTS, dtype=float)))
        mean = CATEGORY_MEAN_PRICE_CENTS[cat]
        price = max(100, int(round(float(rng.lognormal(np.log(mean), 0.5)))))
        qty = int(rng.integers(1, 4))
        items.append({"category": cat, "quantity": qty, "unit_price_cents": price})
        subtotal += qty * price

    shipping = int(rng.choice([0, 590, 790], p=[0.35, 0.40, 0.25]))
    discount = 0
    if rng.random() < 0.18:
        pct = float(rng.choice([0.05, 0.10]))
        discount = min(subtotal, int(round(subtotal * pct)))
    total = subtotal + shipping - discount  # always >= 0 by construction
    status = str(rng.choice(ORDER_STATUSES, p=np.asarray(ORDER_STATUS_PROBS, dtype=float)))

    return {
        "order_id": order_id,
        "customer_id": cust["customer_id"],
        "order_date": d,
        "channel": cust["channel"],          # deliberate denormalisation (see README)
        "state": cust["state"],
        "status": status,
        "items": items,
        "subtotal_cents": subtotal,
        "shipping_cents": shipping,
        "discount_cents": discount,
        "total_cents": total,
    }


def _generate_orders(customers: list[dict], days: list[date],
                     day_weights: np.ndarray, rng: np.random.Generator) -> list[dict]:
    orders, seq = [], 0
    for cust in customers:
        a = ARCHETYPES[cust["archetype"]]
        n = max(1, int(rng.poisson(a["lam"])))
        # Integrity: no order may predate the customer's signup. The sampling
        # window therefore starts at the signup date (index >= start_idx).
        # Signup dates are at most 540 days before START_DATE and at least 60
        # days before END_DATE, so every customer keeps >= 61 eligible days.
        start_idx = max(0, (cust["signup_date"] - days[0]).days)
        end_frac = float(rng.uniform(a["end_min"], a["end_max"]))
        end_idx = min(len(days) - 1,
                      max(start_idx, int(end_frac * (len(days) - 1))))
        w = day_weights[start_idx: end_idx + 1]
        p = w / w.sum()
        idxs = rng.choice(end_idx + 1 - start_idx, size=n, p=p) + start_idx
        cust_orders = []
        for idx in sorted(int(i) for i in idxs):
            seq += 1
            cust_orders.append(_make_order(f"ORD-{seq:08d}", cust, days[idx], rng))
        # RFM-grain guarantee: if the drawn statuses for this customer contain
        # no completed order, promote the first order to "completed". This is
        # a deterministic repair (no extra RNG calls), so seeds still map to
        # reproducible datasets.
        if not any(o["status"] == _VALID_STATUS for o in cust_orders):
            cust_orders[0]["status"] = _VALID_STATUS
        orders.extend(cust_orders)
    return orders


def generate_dataset(seed: int, n_customers: int) -> tuple[list[dict], list[dict]]:
    """Deterministic dataset: (customers, orders) as lists of plain dicts."""
    rng = np.random.default_rng(seed)
    days = _all_days(START_DATE, END_DATE)
    weights = build_day_weights(days)
    customers = _generate_customers(n_customers, rng)
    orders = _generate_orders(customers, days, weights, rng)
    return customers, orders


# --- JSONL serialisation -----------------------------------------------------
_DATE_FIELDS = {"order_date", "signup_date"}


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, default=str) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            for k in _DATE_FIELDS:
                if k in obj:
                    obj[k] = date.fromisoformat(obj[k])
            rows.append(obj)
    return rows
