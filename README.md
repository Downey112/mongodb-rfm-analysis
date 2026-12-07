# E-Commerce Customer Behaviour & RFM Analysis (Malaysia)

Final-year Statistics portfolio project. End-to-end analytics pipeline:

```
deterministic synthetic orders (Python/NumPy)
        |
        v  JSONL (data/raw)  -- validated before load --
MongoDB (Docker, schema validation, indexes, synchronised loads)
        |
        v  MongoDB aggregation pipeline
customer-level RFM  --reconciled against-->  independent pandas check
        |
        v  referential-integrity checks (orphans / missing attributes)
        |
        v  log1p -> StandardScaler -> K-Means (silhouette, k=2..6)
customer segments + statistical profiles
        |
        v
Power BI-ready CSVs + data quality report (data/output/)
```

No web app is required: the deliverables are the pipeline, tests, generated
analytics files, and the included three-page Power BI Project.

---

## 1. Prerequisites (Windows)

- Docker Desktop (for MongoDB)
- Python 3.11+ managed by [uv](https://docs.astral.sh/uv/)

## 2. Setup (exact commands)

Open PowerShell in the project root (`mongodb-rfm-analysis/`):

```powershell
# 1) configure environment (copy, then edit the password if you like)
Copy-Item .env.example .env

# 2) install Python dependencies (creates .venv automatically)
uv sync

# 3) start MongoDB (reads .env; healthcheck included)
docker compose up -d

# 4) check the database is healthy
docker compose ps

# 5) run the whole pipeline: generate -> load -> analyze
uv run ecomm-rfm all
```

Outputs land in `data/output/`:

| File | Grain | Key fields |
|---|---|---|
| `customer_segments.csv` | one row per customer | `segment`, `state`, `channel`, `recency_days`, `frequency`, `monetary_rm`, `snapshot_date`, `cluster`, `engagement_score` |
| `segment_summary.csv` | one row per segment | count, share %, mean/median/SD/Q1/Q3/IQR of R, F, M |
| `monthly_sales.csv` | one row per month | `month_start`, `order_month`, net revenue RM, order counts by status, AOV |
| `orders_clean.csv` | one row per order | `order_date`, `order_month`, `month_start`, `status`, `is_valid`, `state`, `channel`, `primary_category`, money in RM |
| `data_quality_report.json` | run report | counts, status mix, integrity + reconciliation results, chosen k, silhouette by k, output paths |

### Other commands

```powershell
uv run ecomm-rfm generate --seed 42 --customers 1200   # just simulate data
uv run ecomm-rfm load                                   # validate + synchronise Mongo
uv run ecomm-rfm analyze                                # RFM + K-Means + CSVs
uv run ecomm-rfm all --customers 500 --seed 99          # quick rerun
uv run pytest                                           # unit + integration tests
uv run pytest tests/test_integration_mongo.py           # Mongo tests skip if DB is down
```

### Loading is a synchronisation, not just an upsert

`ecomm-rfm load` makes the collections **exactly match** the incoming
dataset, in this order:

1. **Validate first** (application-side, before any write):
   - every order's money arithmetic must be consistent:
     `subtotal_cents == sum(quantity * unit_price_cents)`,
     `discount_cents <= subtotal_cents`,
     `total_cents == subtotal + shipping - discount`;
   - every order's `customer_id` must exist in the incoming customers.
   A rejected load writes and deletes nothing.
2. **Upsert** each document by natural key (`_id` = `customer_id` /
   `order_id`), so re-runs replace rows rather than duplicate them.
3. **Delete stale documents** whose natural key is not in the incoming
   dataset — only *after* the upserts succeed, so a failed load can never
   delete data. Deletion is also skipped when the incoming list is empty,
   so an accidental empty load cannot wipe a collection.

Deleted-stale counts are reported by the CLI for both collections. So
loading a smaller or new-seed dataset leaves no stale customers or orders
behind to contaminate the analysis. Changing `SEED` produces a different
but fully reproducible dataset.

## 3. Metric definitions (the RFM contract)

| Metric | Definition |
|---|---|
| Valid order | `status == "completed"`. Cancelled and refunded orders are excluded from all RFM metrics. |
| Snapshot date | `max(valid order_date) + 1 day`, computed per run (never "today", so results are reproducible). |
| Recency | Whole days from the customer's last valid order date to the snapshot date (smaller = better). |
| Frequency | Count of **distinct valid orders** per customer (one order document = one order). |
| Monetary | Sum of `total_cents` over valid orders = net revenue (subtotal + shipping − discount), in cents; exported as RM. |

**Customer coverage.** The RFM output is one row per customer. The synthetic
generator guarantees every generated customer has at least one completed
order (a repair-after-draw rule promotes the first order if no drawn status
is "completed") and that no order predates the customer's signup date, so
no customer is silently dropped from RFM. In real data you would need an
explicit policy for customers with zero valid orders (e.g. exclude them and
report the count — `data_quality_report.json` tracks
`customers_with_zero_valid_orders` for exactly this reason).

**Integrity at analysis time.** `analyze` fails loudly if:
- the MongoDB aggregation does not reconcile with an independent pandas
  recomputation of RFM and the valid-order totals; or
- any order in Mongo references a customer_id absent from the customers
  collection (orphan orders); or
- any RFM customer loses `state`/`channel`/`archetype` after the merge with
  the customers collection (missing attributes).

The data-quality report always records these counts
(`integrity.orphan_order_customer_ids`,
`integrity.customers_missing_attributes`) — including when they are zero —
alongside the reconciliation details.

## 4. Data model (MongoDB)

```
customers                         orders
-----------                        ------------------------------------------------
_id  = customer_id (string)        _id      = order_id (string)
state      (enum, 16 MY states)    customer_id -> customers._id (logical FK)
channel    (enum)                  order_date (date)
archetype  (enum, simulation)      status     (enum: completed|cancelled|refunded)
signup_date (date)                 channel, state (REQUIRED, denormalised)
                                   items[]    {category, quantity, unit_price_cents}
                                   subtotal_cents / shipping_cents /
                                   discount_cents / total_cents (int cents)
```

- **Money is integer cents** (`bsonType: "int", minimum: 0`) end to end;
  conversion to ringgit happens only in the CSV export layer, rounded to 2 dp.
- **Schema validation** (`$jsonSchema`) enforces enums, required fields
  (including `channel` and `state` on every order, which the CSV exports
  depend on) and non-negative money; invalid documents are rejected by the
  server. Cross-field arithmetic and customer membership cannot be expressed
  in `$jsonSchema`, so they are enforced application-side in
  `validate_dataset` before any write.
- **Indexes** match the access patterns:
  - `orders (customer_id, order_date)` — RFM aggregation grouping.
  - `orders (order_date)` — monthly/time-range reporting.
  - `orders (status, order_date)` — valid-order filtering by date.
  - `customers (signup_date)`, `customers (state)` — cohort and geography.
- `channel`/`state` are denormalised onto orders deliberately: the RFM
  aggregation and the reporting exports then need no `$lookup`, and the
  CSVs carry slicer fields without a join step. This is a measured
  trade-off, not a habit.

## 5. Segmentation method (what to say in an interview)

1. RFM features are right-skewed (monetary especially) → `np.log1p`.
2. `StandardScaler` (mean 0, SD 1) so Recency/Frequency/Monetary contribute
   equally to Euclidean distance.
3. K-Means for `k = 2..6`, `n_init=10`, `random_state=42` (deterministic).
   The chosen `k` maximises the **silhouette score**; ties go to smaller `k`.
4. **Business labels come from cluster profiles, never hard-coded cluster
   IDs**: each cluster's mean engagement score (average of percentile ranks
   of monetary, frequency and inverse recency) orders clusters best→worst;
   labels are then drawn from a fixed ladder
   (Champions, Loyal, Promising, At Risk, Hibernating, Lost), evenly spaced
   for the chosen `k`. Renumbering clusters cannot rename your business
   segments.
5. `segment_summary.csv` profiles each segment: count, share, mean, median,
   SD, Q1, Q3 and IQR of R, F, M.

## 6. Power BI dashboard

The report, **Songket Ledger**, has a cream paper background, an indigo band
with a gold thread, Georgia titles and Bahnschrift numbers. Champions are teal
and Lost is red. Every name a reader sees is plain English with no underscores
or dashes (`iOS App`, `Completed`, `CUST000001`, months as `Jan 2024`); the
pipeline's CSVs keep their snake_case headers and Power Query renames them.

Power Query needs an absolute folder path, so the committed `DataRoot`
parameter is a placeholder. After running the pipeline, point it at your clone
and open the report:

```powershell
uv run python scripts/set_data_root.py            # uses this clone's data/output
uv run python scripts/set_data_root.py --path <dir>   # or any other folder
```

Then open `powerbi/MongoDBRFM.pbip` in Power BI Desktop and select
**Refresh now**. (You can also set `DataRoot` in Power BI under
**Transform data > Edit parameters**.)

The report has three pages:

1. **Executive Overview**: valid revenue, completed orders, unique
   customers, average order value, monthly trend, segment mix, state and
   channel revenue, with month/state/channel/segment slicers.
2. **Customer Segments**: R/F/M comparisons, segment profiles, customer
   detail and concrete actions for Champions and Lost customers.
3. **Model & Data Quality**: silhouette scores for k=2..6, the selected k,
   reconciliation and integrity checks, status mix, methodology and
   limitations.

The model relationships are `Customers (1) → Orders (*)`,
`Dates (1) → Orders (*)` and `Dates (1) → MonthlySales (*)`, all one-way
dimension-to-fact filtering. Auto date/time is off.

The model and report are generated, so edit the scripts rather than the PBIP
JSON/TMDL. Both are deterministic (running twice changes nothing):

```powershell
uv run python scripts/build_powerbi_model.py    # TMDL tables, renames, measures
uv run python scripts/build_powerbi_report.py   # pages, visuals, theme
```

Close Power BI Desktop before rebuilding (a save from an open session
overwrites the new files), then reopen and select **Refresh now**.

## 7. Testing

```powershell
uv run pytest                # everything; Mongo tests skip if DB is down
docker compose up -d         # start Mongo first to include integration tests
uv run pytest tests/test_integration_mongo.py -v
```

- Unit (no MongoDB): generator determinism; money invariants; no order
  predating signup; every-customer-has-a-completed-order; RFM contract
  (exclusions, snapshot, one row per customer, full coverage);
  application-side load validation (arithmetic and membership rejection,
  channel/state required by the schema); reconciliation tampering
  detection; analysis-time integrity helper (orphan/missing detection,
  report fields always present); k-selection and label assignment logic;
  output schemas in both input shapes.
- Integration (skip cleanly without Mongo): schema validation rejects bad
  status, negative money, and orders missing `channel` or `state`;
  idempotent double-load; **synchronised load removes stale documents**
  (larger-then-smaller load leaves the DB exactly matching the smaller
  dataset); rejected loads (orphan orders, arithmetic mismatch) leave the
  database completely untouched; index existence; aggregation ≡ pandas
  reference and full customer coverage.

## 8. Project structure

```
mongodb-rfm-analysis/
├── docker-compose.yml      # MongoDB 7 + healthcheck + named volume
├── pyproject.toml          # uv-managed package, deps, entry point
├── .env.example / .gitignore
├── src/ecomm_rfm/
│   ├── constants.py        # states, channels, categories, seasonality
│   ├── config.py           # env-driven settings, no committed secrets
│   ├── generator.py        # deterministic simulator -> JSONL
│   ├── store.py            # schema, indexes, validation, sync load, reads
│   ├── rfm.py              # aggregation pipeline + reconciliation
│   ├── segmentation.py     # log1p, scaling, K-Means, labels, profiling
│   ├── outputs.py          # Power BI CSVs + data quality JSON
│   ├── pipeline.py         # orchestration + integrity checks
│   └── cli.py              # `ecomm-rfm` command
├── powerbi/                # PBIP report + TMDL semantic model
├── scripts/
│   ├── build_powerbi_model.py   # TMDL semantic model with readable names
│   ├── build_powerbi_report.py  # PBIR report pages + Songket Ledger theme
│   └── set_data_root.py         # points DataRoot at this clone's data/output
└── tests/                  # pytest; integration skips without Mongo
```

## 9. Limitations (be honest in the interview)

- **Synthetic data.** Distributions (Poisson order counts, lognormal prices,
  archetype mixes) are assumptions, not market research; segment sizes and
  the chosen `k` reflect the simulator, not real Malaysian consumer data.
- **Completion-rate and date repairs.** Promoting a customer's first order
  to "completed" slightly inflates the completed share for low-frequency
  customers; clamping each customer's order window to their signup date
  slightly shortens late signups' histories. Without them, some customers
  would drop out of the RFM grain or orders would predate signups.
- **Sync deletion uses `$nin`.** Fine at this scale (~10⁴ orders); at much
  larger scale a diff-based approach (fetch existing keys, delete the
  difference) would avoid a full collection scan.
- **Festive window is a Gregorian stand-in.** Ramadan moves ~11 days earlier
  each year; the simulation uses a fixed 10 Mar–8 Apr boost for simplicity.
- **No time-of-day / timezone modelling.** Dates only; Malaysia is UTC+8 but
  order timestamps are midnight-normalised.
- **Local-dev security.** MongoDB runs in Docker with credentials from `.env`
  (never committed), bound to `127.0.0.1`. It is not a hardened production
  database: no TLS, no user roles, no backup policy.
- **K-Means assumptions.** Spherical, similarly-sized clusters in scaled
  log-space; silhouette is one heuristic (elbow/inertia and business
  interpretability are legitimate alternatives).
- **Scale.** ~1,000s of customers / ~10,000s of orders; aggregation uses
  `allowDiskUse` but the project is not load-tested.
- **No drift monitoring.** Data quality is checked at run time, not
  continuously.
