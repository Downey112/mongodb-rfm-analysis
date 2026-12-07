"""Shared fixtures. Unit tests need no MongoDB; integration tests skip cleanly."""

from __future__ import annotations

import os

import pandas as pd
import pytest

# Default env for tests (does not require a running Mongo).
os.environ.setdefault("MONGO_USERNAME", "")
os.environ.setdefault("MONGO_DB", "ecomm_rfm_test")

from ecomm_rfm.generator import generate_dataset  # noqa: E402
from ecomm_rfm.rfm import orders_frame  # noqa: E402

TEST_SEED = 7
TEST_CUSTOMERS = 40


@pytest.fixture(scope="session")
def small_dataset():
    return generate_dataset(TEST_SEED, TEST_CUSTOMERS)


@pytest.fixture()
def customers_rows(small_dataset):
    return small_dataset[0]


@pytest.fixture()
def orders_rows(small_dataset):
    return small_dataset[1]


@pytest.fixture()
def orders_df(orders_rows):
    return orders_frame(orders_rows)
