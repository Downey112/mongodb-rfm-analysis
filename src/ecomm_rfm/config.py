"""Environment-driven configuration. No secrets are ever hard-coded."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

# Loads .env if present; safe no-op otherwise.
load_dotenv()


@dataclass(frozen=True)
class Settings:
    mongo_username: str
    mongo_password: str
    mongo_host: str
    mongo_port: int
    mongo_db: str
    seed: int
    n_customers: int
    data_dir: Path
    output_dir: Path

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        values = {
            "mongo_username": os.environ.get("MONGO_USERNAME", ""),
            "mongo_password": os.environ.get("MONGO_PASSWORD", ""),
            "mongo_host": os.environ.get("MONGO_HOST", "127.0.0.1"),
            "mongo_port": int(os.environ.get("MONGO_PORT", "27017")),
            "mongo_db": os.environ.get("MONGO_DB", "ecomm_rfm"),
            "seed": int(os.environ.get("SEED", "42")),
            "n_customers": int(os.environ.get("N_CUSTOMERS", "1200")),
            "data_dir": Path(os.environ.get("DATA_DIR", "data")),
            "output_dir": Path(os.environ.get("OUTPUT_DIR", "data/output")),
        }
        values.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**values)

    @property
    def mongo_uri(self) -> str:
        """Auth against the 'admin' database (where the root user lives)."""
        if self.mongo_username:
            return (
                f"mongodb://{quote_plus(self.mongo_username)}:"
                f"{quote_plus(self.mongo_password)}@"
                f"{self.mongo_host}:{self.mongo_port}/?authSource=admin"
            )
        return f"mongodb://{self.mongo_host}:{self.mongo_port}"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def customers_path(self) -> Path:
        return self.raw_dir / "customers.jsonl"

    @property
    def orders_path(self) -> Path:
        return self.raw_dir / "orders.jsonl"
