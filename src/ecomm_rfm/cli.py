"""Command line interface: `uv run ecomm-rfm <command>`.

Commands:
  generate  Simulate customers + orders, write JSONL to DATA_DIR/raw.
  load      Validate + synchronise JSONL into MongoDB (idempotent, removes stale).
  analyze   Run RFM aggregation, reconciliation, K-Means, write CSVs.
  all       generate -> load -> analyze.
"""

from __future__ import annotations

import argparse

from .config import Settings
from .generator import generate_dataset, read_jsonl, write_jsonl
from .pipeline import run_analysis
from .store import ensure_collections, ensure_indexes, get_client, load_dataset


def _cmd_generate(settings: Settings) -> None:
    print(f"[generate] seed={settings.seed} customers={settings.n_customers}")
    customers, orders = generate_dataset(settings.seed, settings.n_customers)
    write_jsonl(settings.customers_path, customers)
    write_jsonl(settings.orders_path, orders)
    print(f"[generate] wrote {len(customers)} customers -> {settings.customers_path}")
    print(f"[generate] wrote {len(orders)} orders     -> {settings.orders_path}")


def _cmd_load(settings: Settings) -> None:
    customers = read_jsonl(settings.customers_path)
    orders = read_jsonl(settings.orders_path)
    print(f"[load] read {len(customers)} customers / {len(orders)} orders from JSONL")
    client = get_client(settings.mongo_uri)
    try:
        client.admin.command("ping")  # fail fast with a clear error
        db = client[settings.mongo_db]
        ensure_collections(db)
        ensure_indexes(db)
        result = load_dataset(db, customers, orders)
        print(f"[load] database '{settings.mongo_db}' ready (schema + indexes applied)")
        print(f"[load] customers: {result['customers']}")
        print(f"[load] orders:     {result['orders']}")
        print("[load] synchronised: input validated (arithmetic + membership), "
              "upserted by natural key, stale documents removed after success.")
    finally:
        client.close()


def _cmd_analyze(settings: Settings) -> None:
    print("[analyze] running RFM pipeline ...")
    report = run_analysis(settings)
    print(f"[analyze] snapshot_date = {report['snapshot_date']}")
    print(f"[analyze] reconciliation passed = {report['reconciliation']['passed']}")
    print(f"[analyze] integrity: orphans={report['integrity']['orphan_order_customer_ids']}, "
          f"missing_attributes={report['integrity']['customers_missing_attributes']}")
    print(f"[analyze] k selected = {report['kmeans']['k_selected']} "
          f"(silhouette: {report['kmeans']['silhouette_by_k']})")
    for name, path in report["outputs"].items():
        print(f"[analyze] wrote {name} -> {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ecomm-rfm",
        description="E-Commerce Customer Behaviour & RFM Analysis pipeline.",
    )
    parser.add_argument("--seed", type=int, default=None, help="override SEED")
    parser.add_argument("--customers", type=int, default=None,
                        help="override N_CUSTOMERS")
    parser.add_argument("--output-dir", type=str, default=None,
                        help="override OUTPUT_DIR")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("generate", help="simulate data -> JSONL")
    sub.add_parser("load", help="validate + synchronise JSONL -> MongoDB")
    sub.add_parser("analyze", help="RFM + K-Means -> CSVs")
    sub.add_parser("all", help="generate + load + analyze")

    args = parser.parse_args(argv)
    settings = Settings.from_env(
        seed=args.seed, n_customers=args.customers,
        output_dir=args.output_dir,
    )

    if args.command in ("generate", "all"):
        _cmd_generate(settings)
    if args.command in ("load", "all"):
        _cmd_load(settings)
    if args.command in ("analyze", "all"):
        _cmd_analyze(settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
