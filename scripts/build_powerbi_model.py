"""Write the Power BI semantic model (TMDL) with plain-English names.

The pipeline's CSV/JSON outputs keep their snake_case headers (the tests and
the MongoDB code depend on them). This script renames everything a report
reader can see inside Power Query instead:

* every column gets a readable name (no underscores or dashes);
* category values are relabelled (``ios_app`` -> ``iOS App``,
  ``completed`` -> ``Completed``, ``CUST-000001`` -> ``CUST000001``);
* months appear as ``Jan 2024`` and sort by date, not as ``2024-01``;
* measures get descriptive names;
* Power BI's hidden auto date/time tables are switched off.

Run it after changing the model, then rebuild the report:

    uv run python scripts/build_powerbi_model.py
    uv run python scripts/build_powerbi_report.py

The output is deterministic, so running it twice changes nothing.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
MODEL = PROJECT / "powerbi" / "MongoDBRFM.SemanticModel"
DEFINITION = MODEL / "definition"
TABLES = DEFINITION / "tables"


# --------------------------------------------------------------------------
# Model specification
# --------------------------------------------------------------------------
@dataclass
class Column:
    name: str
    data_type: str                 # string | int64 | double | dateTime | boolean
    fmt: str | None = None
    summarize: str = "none"
    key: bool = False
    hidden: bool = False
    sort_by: str | None = None
    description: str | None = None


@dataclass
class Measure:
    name: str
    expression: str
    fmt: str
    description: str | None = None


@dataclass
class Table:
    name: str
    tag: int                        # lineage tag base (keeps tags stable)
    columns: list[Column]
    measures: list[Measure]
    m: str
    description: str | None = None
    extra: list[str] = field(default_factory=list)


# Shared Power Query helpers, inlined into each partition that needs them.
CHANNEL_MAP = '{{"ios_app", "iOS App"}, {"android_app", "Android App"}, {"web", "Website"}}'
CATEGORY_MAP = ('{{"beauty", "Beauty"}, {"electronics", "Electronics"}, {"fashion", "Fashion"}, '
                '{"groceries", "Groceries"}, {"home_living", "Home & Living"}, {"sports", "Sports"}}')
SHOPPER_MAP = ('{{"at_risk", "At Risk"}, {"loyal", "Loyal"}, {"occasional", "Occasional"}, '
               '{"regular", "Regular"}}')
STATUS_MAP = '{{"completed", "Completed"}, {"cancelled", "Cancelled"}, {"refunded", "Refunded"}}'

# Relabel a text column through a lookup list; unknown values fall back to
# Proper Case with underscores/dashes replaced, so new categories stay readable.
RELABEL_FN = (
    "Relabel = (value as nullable text, pairs as list) as nullable text =>\n"
    "        let\n"
    "            hit = List.Select(pairs, each _{0} = value)\n"
    "        in\n"
    "            if value = null then null\n"
    "            else if List.Count(hit) > 0 then hit{0}{1}\n"
    "            else Text.Proper(Text.Replace(Text.Replace(value, \"_\", \" \"), \"-\", \" \")),"
)


def m_block(lines: list[str]) -> str:
    return "\n".join(lines)


CUSTOMERS_M = m_block([
    "let",
    '    Source = Csv.Document(File.Contents(DataRoot & "\\customer_segments.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
    "    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
    "    Typed = Table.TransformColumnTypes(Promoted, {",
    '        {"customer_id", type text}, {"state", type text}, {"channel", type text}, {"archetype", type text},',
    '        {"signup_date", type date}, {"snapshot_date", type date},',
    '        {"recency_days", Int64.Type}, {"frequency", Int64.Type}, {"monetary_rm", type number},',
    '        {"monetary_cents", Int64.Type}, {"cluster", type text}, {"engagement_score", type number}, {"segment", type text}',
    "    }),",
    "    " + RELABEL_FN,
    "    Relabelled = Table.TransformColumns(Typed, {",
    '        {"customer_id", each Text.Replace(_, "-", ""), type text},',
    f'        {{"channel", each Relabel(_, {CHANNEL_MAP}), type text}},',
    f'        {{"archetype", each Relabel(_, {SHOPPER_MAP}), type text}},',
    '        {"cluster", each "Cluster " & _, type text}',
    "    }),",
    "    Renamed = Table.RenameColumns(Relabelled, {",
    '        {"customer_id", "Customer ID"}, {"state", "State"}, {"channel", "Sales Channel"},',
    '        {"archetype", "Shopper Type"}, {"signup_date", "Signup Date"}, {"snapshot_date", "Snapshot Date"},',
    '        {"recency_days", "Days Since Last Order"}, {"frequency", "Number of Orders"},',
    '        {"monetary_rm", "Total Spend (RM)"}, {"monetary_cents", "Total Spend (sen)"},',
    '        {"cluster", "Cluster"}, {"engagement_score", "Engagement Score"}, {"segment", "Segment"}',
    "    })",
    "in",
    "    Renamed",
])

ORDERS_M = m_block([
    "let",
    '    Source = Csv.Document(File.Contents(DataRoot & "\\orders_clean.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
    "    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
    "    Typed = Table.TransformColumnTypes(Promoted, {",
    '        {"order_id", type text}, {"customer_id", type text}, {"order_date", type date},',
    '        {"order_year", Int64.Type}, {"order_month", type text}, {"month_start", type date},',
    '        {"status", type text}, {"is_valid", type logical}, {"channel", type text}, {"state", type text},',
    '        {"primary_category", type text}, {"n_items", Int64.Type}, {"subtotal_rm", type number},',
    '        {"shipping_rm", type number}, {"discount_rm", type number}, {"total_rm", type number}',
    "    }),",
    "    " + RELABEL_FN,
    "    Relabelled = Table.TransformColumns(Typed, {",
    '        {"order_id", each Text.Replace(_, "-", ""), type text},',
    '        {"customer_id", each Text.Replace(_, "-", ""), type text},',
    f'        {{"status", each Relabel(_, {STATUS_MAP}), type text}},',
    f'        {{"channel", each Relabel(_, {CHANNEL_MAP}), type text}},',
    f'        {{"primary_category", each Relabel(_, {CATEGORY_MAP}), type text}}',
    "    }),",
    '    MonthLabel = Table.TransformColumns(Relabelled, {{"order_month", each Date.ToText(Date.FromText(_ & "-01"), "MMM yyyy", "en-US"), type text}}),',
    '    ValidLabel = Table.AddColumn(MonthLabel, "Counts Towards RFM", each if [is_valid] then "Yes" else "No", type text),',
    '    NoFlag = Table.RemoveColumns(ValidLabel, {"is_valid"}),',
    "    Renamed = Table.RenameColumns(NoFlag, {",
    '        {"order_id", "Order ID"}, {"customer_id", "Customer ID"}, {"order_date", "Order Date"},',
    '        {"order_year", "Order Year"}, {"order_month", "Order Month"}, {"month_start", "Month Start"},',
    '        {"status", "Order Status"}, {"channel", "Sales Channel"}, {"state", "State"},',
    '        {"primary_category", "Main Category"}, {"n_items", "Items in Order"}, {"subtotal_rm", "Subtotal (RM)"},',
    '        {"shipping_rm", "Shipping (RM)"}, {"discount_rm", "Discount (RM)"}, {"total_rm", "Order Total (RM)"}',
    "    })",
    "in",
    "    Renamed",
])

MONTHLY_M = m_block([
    "let",
    '    Source = Csv.Document(File.Contents(DataRoot & "\\monthly_sales.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
    "    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
    "    Typed = Table.TransformColumnTypes(Promoted, {",
    '        {"month_start", type date}, {"order_year", Int64.Type}, {"order_month", type text},',
    '        {"orders", Int64.Type}, {"completed_orders", Int64.Type}, {"cancelled_orders", Int64.Type},',
    '        {"refunded_orders", Int64.Type}, {"unique_customers", Int64.Type},',
    '        {"net_revenue_rm", type number}, {"avg_order_value_rm", type number}',
    "    }),",
    '    MonthLabel = Table.TransformColumns(Typed, {{"order_month", each Date.ToText(Date.FromText(_ & "-01"), "MMM yyyy", "en-US"), type text}}),',
    "    Renamed = Table.RenameColumns(MonthLabel, {",
    '        {"month_start", "Month Start"}, {"order_year", "Year"}, {"order_month", "Month"},',
    '        {"orders", "Orders Placed"}, {"completed_orders", "Orders Completed"},',
    '        {"cancelled_orders", "Orders Cancelled"}, {"refunded_orders", "Orders Refunded"},',
    '        {"unique_customers", "Customers Who Bought"}, {"net_revenue_rm", "Revenue (RM)"},',
    '        {"avg_order_value_rm", "Average Basket (RM)"}',
    "    })",
    "in",
    "    Renamed",
])

SEGMENT_M = m_block([
    "let",
    '    Source = Csv.Document(File.Contents(DataRoot & "\\segment_summary.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
    "    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
    "    Typed = Table.TransformColumnTypes(Promoted, {",
    '        {"segment", type text}, {"customers", Int64.Type},',
    '        {"recency_days_mean", type number}, {"recency_days_median", type number}, {"recency_days_std", type number},',
    '        {"recency_days_q1", type number}, {"recency_days_q3", type number},',
    '        {"frequency_mean", type number}, {"frequency_median", type number}, {"frequency_std", type number},',
    '        {"frequency_q1", type number}, {"frequency_q3", type number},',
    '        {"monetary_rm_mean", type number}, {"monetary_rm_median", type number}, {"monetary_rm_std", type number},',
    '        {"monetary_rm_q1", type number}, {"monetary_rm_q3", type number},',
    '        {"engagement_score_mean", type number}, {"recency_days_iqr", type number},',
    '        {"frequency_iqr", type number}, {"monetary_rm_iqr", type number}, {"share_pct", type number}',
    "    }),",
    "    Renamed = Table.RenameColumns(Typed, {",
    '        {"segment", "Segment"}, {"customers", "Customers in Segment"},',
    '        {"recency_days_mean", "Mean Days Since Last Order"}, {"recency_days_median", "Median Days Since Last Order"},',
    '        {"recency_days_std", "Std Dev Days Since Last Order"}, {"recency_days_q1", "Q1 Days Since Last Order"},',
    '        {"recency_days_q3", "Q3 Days Since Last Order"}, {"recency_days_iqr", "IQR Days Since Last Order"},',
    '        {"frequency_mean", "Mean Orders per Customer"}, {"frequency_median", "Median Orders per Customer"},',
    '        {"frequency_std", "Std Dev Orders per Customer"}, {"frequency_q1", "Q1 Orders per Customer"},',
    '        {"frequency_q3", "Q3 Orders per Customer"}, {"frequency_iqr", "IQR Orders per Customer"},',
    '        {"monetary_rm_mean", "Mean Spend (RM)"}, {"monetary_rm_median", "Median Spend (RM)"},',
    '        {"monetary_rm_std", "Std Dev Spend (RM)"}, {"monetary_rm_q1", "Q1 Spend (RM)"},',
    '        {"monetary_rm_q3", "Q3 Spend (RM)"}, {"monetary_rm_iqr", "IQR Spend (RM)"},',
    '        {"engagement_score_mean", "Mean Engagement Score"}, {"share_pct", "Percent of Customers"}',
    "    })",
    "in",
    "    Renamed",
])

DATES_M = m_block([
    "let",
    "    Start = #date(2024, 1, 1),",
    "    End = #date(2025, 12, 31),",
    "    DayCount = Duration.Days(End - Start) + 1,",
    "    DateList = List.Dates(Start, DayCount, #duration(1, 0, 0, 0)),",
    '    ToTable = Table.FromList(DateList, Splitter.SplitByNothing(), {"Date"}),',
    '    TypedDate = Table.TransformColumnTypes(ToTable, {{"Date", type date}}),',
    '    AddYear = Table.AddColumn(TypedDate, "Year", each Date.Year([Date]), Int64.Type),',
    '    AddMonth = Table.AddColumn(AddYear, "Month", each Date.ToText([Date], "MMM yyyy", "en-US"), type text),',
    '    AddMonthOrder = Table.AddColumn(AddMonth, "Month Order", each Date.Year([Date]) * 100 + Date.Month([Date]), Int64.Type)',
    "in",
    "    AddMonthOrder",
])


def dq_row(group: str, check: str, value: str, num: str = "null") -> str:
    return f'        [Check Group = "{group}", Check = "{check}", Result = {value}, #"Numeric Result" = {num}]'


def dq_num(group: str, check: str, expr: str) -> str:
    return dq_row(group, check, f"Text.From({expr})", expr)


def dq_date(group: str, check: str, expr: str) -> str:
    return dq_row(group, check, f'Date.ToText(Date.FromText({expr}), "d MMM yyyy", "en-US")')


DQ_ROWS = [
    dq_row("Run", "Report generated", 'DateTime.ToText(DateTimeZone.RemoveZone(DateTimeZone.FromText(Report[generated_at])), "d MMM yyyy, h:mm tt", "en-US") & " UTC"'),
    dq_num("Run", "Random seed", "Report[seed]"),
    dq_num("Run", "Customers generated", "Report[n_customers]"),
    dq_num("Run", "Orders generated", "Report[n_orders]"),
    dq_date("Coverage", "First order date", "Report[order_date_min]"),
    dq_date("Coverage", "Last order date", "Report[order_date_max]"),
    dq_date("Coverage", "Snapshot date", "Report[snapshot_date]"),
    dq_num("Data Quality", "Customers with no completed order", "Report[customers_with_zero_valid_orders]"),
    dq_num("Data Quality", "Orders with a negative total", "Report[orders_with_negative_total]"),
    dq_num("Data Quality", "Orders missing state or channel", "Report[orders_with_missing_state_or_channel]"),
    dq_num("Data Quality", "Orders pointing to an unknown customer", "Integrity[orphan_order_customer_ids]"),
    dq_num("Data Quality", "Customers missing attributes", "Integrity[customers_missing_attributes]"),
    dq_num("Reconciliation", "Customers in MongoDB result", "Recon[customers_aggregation]"),
    dq_num("Reconciliation", "Customers in pandas check", "Recon[customers_reference]"),
    dq_num("Reconciliation", "Customers missing from either side", "Recon[customers_missing_from_either_side]"),
    dq_num("Reconciliation", "Order count difference", "Recon[frequency_abs_diff_sum]"),
    dq_num("Reconciliation", "Recency difference (days)", "Recon[recency_abs_diff_sum]"),
    dq_num("Reconciliation", "Spend difference (sen)", "Recon[monetary_cents_abs_diff_sum]"),
    dq_row("Reconciliation", "Revenue in MongoDB result (RM)", 'Number.ToText(Recon[monetary_cents_total_aggregation] / 100, "N2", "en-US")', "Recon[monetary_cents_total_aggregation] / 100"),
    dq_row("Reconciliation", "Revenue in pandas check (RM)", 'Number.ToText(Recon[monetary_cents_total_reference] / 100, "N2", "en-US")', "Recon[monetary_cents_total_reference] / 100"),
    dq_row("Reconciliation", "Revenue in raw valid orders (RM)", 'Number.ToText(Recon[monetary_cents_total_valid_orders] / 100, "N2", "en-US")', "Recon[monetary_cents_total_valid_orders] / 100"),
    dq_row("Reconciliation", "Reconciliation result", 'if Recon[passed] then "Passed" else "Failed"'),
    dq_num("Clustering", "Number of segments chosen (k)", "Kmeans[k_selected]"),
    dq_num("Clustering", "Random state", "Kmeans[random_state]"),
    dq_row("Clustering", "Preparation steps", '"Log transform, then standard scaling"'),
    dq_row("Clustering", "Cluster to segment mapping",
           'Text.Combine(List.Transform(Record.FieldNames(Kmeans[cluster_to_segment_mapping]), '
           'each "Cluster " & _ & " = " & Record.Field(Kmeans[cluster_to_segment_mapping], _)), ", ")'),
]

DQ_M = m_block([
    "let",
    '    Source = Json.Document(File.Contents(DataRoot & "\\data_quality_report.json")),',
    "    Report = Source,",
    "    Kmeans = Report[kmeans],",
    "    Recon = Report[reconciliation],",
    "    Integrity = Report[integrity],",
    "    Rows = Table.FromRecords({",
    ",\n".join(DQ_ROWS),
    '    }, type table [Check Group = text, Check = text, Result = text, #"Numeric Result" = nullable number])',
    "in",
    "    Rows",
])

SILHOUETTE_M = m_block([
    "let",
    '    Source = Json.Document(File.Contents(DataRoot & "\\data_quality_report.json")),',
    "    Scores = Record.ToTable(Source[kmeans][silhouette_by_k]),",
    '    Renamed = Table.RenameColumns(Scores, {{"Name", "Number of Segments"}, {"Value", "Silhouette"}}),',
    '    Typed = Table.TransformColumnTypes(Renamed, {{"Number of Segments", Int64.Type}, {"Silhouette", type number}}),',
    '    Label = Table.AddColumn(Typed, "Segments Tried", each Text.From([Number of Segments]) & " segments", type text)',
    "in",
    "    Label",
])

STATUS_M = m_block([
    "let",
    '    Source = Json.Document(File.Contents(DataRoot & "\\data_quality_report.json")),',
    "    Counts = Record.ToTable(Source[status_counts]),",
    '    Renamed = Table.RenameColumns(Counts, {{"Name", "Order Status"}, {"Value", "Number of Orders"}}),',
    '    Proper = Table.TransformColumns(Renamed, {{"Order Status", Text.Proper, type text}}),',
    '    Typed = Table.TransformColumnTypes(Proper, {{"Number of Orders", Int64.Type}})',
    "in",
    "    Typed",
])

VALID = 'Orders[Order Status] = "Completed"'

TABLES_SPEC: list[Table] = [
    Table("Customers", 0x10, [
        Column("Customer ID", "string", key=True),
        Column("State", "string"),
        Column("Sales Channel", "string"),
        Column("Shopper Type", "string", description="Behaviour type the simulator used to generate the customer."),
        Column("Signup Date", "dateTime", "d mmm yyyy"),
        Column("Snapshot Date", "dateTime", "d mmm yyyy"),
        Column("Days Since Last Order", "int64", "#,0", "sum", description="Recency: days from the last completed order to the snapshot date."),
        Column("Number of Orders", "int64", "#,0", "sum", description="Frequency: distinct completed orders."),
        Column("Total Spend (RM)", "double", "#,0.00", "sum", description="Monetary: net revenue from completed orders."),
        Column("Total Spend (sen)", "int64", "#,0", "sum", hidden=True),
        Column("Cluster", "string"),
        Column("Engagement Score", "double", "0.000", "average"),
        Column("Segment", "string"),
    ], [
        Measure("Number of Customers", "COUNTROWS(Customers)", "#,0"),
        Measure("Share of Customers", "DIVIDE(COUNTROWS(Customers), CALCULATE(COUNTROWS(Customers), ALL(Customers[Segment])))", "0.0%"),
        Measure("Average Engagement Score", "AVERAGE(Customers[Engagement Score])", "0.000"),
        Measure("Champion Customers", 'CALCULATE(COUNTROWS(Customers), Customers[Segment] = "Champions")', "#,0"),
        Measure("Lost Customers", 'CALCULATE(COUNTROWS(Customers), Customers[Segment] = "Lost")', "#,0"),
    ], CUSTOMERS_M),
    Table("Orders", 0x30, [
        Column("Order ID", "string", key=True),
        Column("Customer ID", "string"),
        Column("Order Date", "dateTime", "d mmm yyyy"),
        Column("Order Year", "int64", "0"),
        Column("Order Month", "string", sort_by="Month Start"),
        Column("Month Start", "dateTime", "mmm yyyy", hidden=True),
        Column("Order Status", "string"),
        Column("Sales Channel", "string"),
        Column("State", "string"),
        Column("Main Category", "string"),
        Column("Items in Order", "int64", "#,0", "sum"),
        Column("Subtotal (RM)", "double", "#,0.00", "sum"),
        Column("Shipping (RM)", "double", "#,0.00", "sum"),
        Column("Discount (RM)", "double", "#,0.00", "sum"),
        Column("Order Total (RM)", "double", "#,0.00", "sum"),
        Column("Counts Towards RFM", "string", description="Yes for completed orders; cancelled and refunded orders are excluded."),
    ], [
        Measure("Net Revenue (RM)", f"CALCULATE(SUM(Orders[Order Total (RM)]), {VALID})", "#,0.00"),
        Measure("Completed Orders", f"CALCULATE(COUNTROWS(Orders), {VALID})", "#,0"),
        Measure("Unique Customers", f"CALCULATE(DISTINCTCOUNT(Orders[Customer ID]), {VALID})", "#,0"),
        Measure("Average Order Value (RM)", "DIVIDE([Net Revenue (RM)], [Completed Orders])", "#,0.00"),
        Measure("Total Orders", "COUNTROWS(Orders)", "#,0"),
        Measure("Completion Rate", "DIVIDE([Completed Orders], [Total Orders])", "0.0%"),
        Measure("Cancelled Orders", 'CALCULATE(COUNTROWS(Orders), Orders[Order Status] = "Cancelled")', "#,0"),
        Measure("Refunded Orders", 'CALCULATE(COUNTROWS(Orders), Orders[Order Status] = "Refunded")', "#,0"),
        Measure("Share of Revenue", "DIVIDE([Net Revenue (RM)], CALCULATE([Net Revenue (RM)], ALL(Customers[Segment])))", "0.0%"),
    ], ORDERS_M),
    Table("Monthly Sales", 0x60, [
        Column("Month Start", "dateTime", "mmm yyyy", key=True, hidden=True),
        Column("Year", "int64", "0"),
        Column("Month", "string", sort_by="Month Start"),
        Column("Orders Placed", "int64", "#,0", "sum"),
        Column("Orders Completed", "int64", "#,0", "sum"),
        Column("Orders Cancelled", "int64", "#,0", "sum"),
        Column("Orders Refunded", "int64", "#,0", "sum"),
        Column("Customers Who Bought", "int64", "#,0", "sum"),
        Column("Revenue (RM)", "double", "#,0.00", "sum"),
        Column("Average Basket (RM)", "double", "#,0.00", "average"),
    ], [
        Measure("Monthly Revenue (RM)", "SUM('Monthly Sales'[Revenue (RM)])", "#,0.00"),
        Measure("Monthly Completed Orders", "SUM('Monthly Sales'[Orders Completed])", "#,0"),
        Measure("Monthly Orders Placed", "SUM('Monthly Sales'[Orders Placed])", "#,0"),
        Measure("Monthly Buying Customers", "SUM('Monthly Sales'[Customers Who Bought])", "#,0"),
    ], MONTHLY_M),
    Table("Segment Summary", 0x80, [
        Column("Segment", "string", key=True),
        Column("Customers in Segment", "int64", "#,0", "sum"),
        Column("Mean Days Since Last Order", "double", "#,0.0", "average"),
        Column("Median Days Since Last Order", "double", "#,0.0", "average"),
        Column("Std Dev Days Since Last Order", "double", "#,0.0", "average"),
        Column("Q1 Days Since Last Order", "double", "#,0.0", "average"),
        Column("Q3 Days Since Last Order", "double", "#,0.0", "average"),
        Column("Mean Orders per Customer", "double", "#,0.0", "average"),
        Column("Median Orders per Customer", "double", "#,0.0", "average"),
        Column("Std Dev Orders per Customer", "double", "#,0.0", "average"),
        Column("Q1 Orders per Customer", "double", "#,0.0", "average"),
        Column("Q3 Orders per Customer", "double", "#,0.0", "average"),
        Column("Mean Spend (RM)", "double", "#,0.00", "average"),
        Column("Median Spend (RM)", "double", "#,0.00", "average"),
        Column("Std Dev Spend (RM)", "double", "#,0.00", "average"),
        Column("Q1 Spend (RM)", "double", "#,0.00", "average"),
        Column("Q3 Spend (RM)", "double", "#,0.00", "average"),
        Column("Mean Engagement Score", "double", "0.000", "average"),
        Column("IQR Days Since Last Order", "double", "#,0.0", "average"),
        Column("IQR Orders per Customer", "double", "#,0.0", "average"),
        Column("IQR Spend (RM)", "double", "#,0.00", "average"),
        Column("Percent of Customers", "double", "0.0", "average"),
    ], [
        Measure("Average Days Since Last Order", "AVERAGE('Segment Summary'[Mean Days Since Last Order])", "#,0.0"),
        Measure("Average Orders per Customer", "AVERAGE('Segment Summary'[Mean Orders per Customer])", "#,0.0"),
        Measure("Average Spend per Customer (RM)", "AVERAGE('Segment Summary'[Mean Spend (RM)])", "#,0.00"),
        Measure("Segment Engagement Score", "AVERAGE('Segment Summary'[Mean Engagement Score])", "0.000"),
        Measure("Customers in Segments", "SUM('Segment Summary'[Customers in Segment])", "#,0"),
    ], SEGMENT_M),
    Table("Dates", 0x02, [
        Column("Date", "dateTime", "d mmm yyyy", key=True),
        Column("Year", "int64", "0"),
        Column("Month", "string", sort_by="Month Order"),
        Column("Month Order", "int64", "0", hidden=True),
    ], [], DATES_M, extra=["dataCategory: Time"]),
    Table("Data Quality", 0xD0, [
        Column("Check Group", "string"),
        Column("Check", "string", key=True),
        Column("Result", "string"),
        Column("Numeric Result", "double", "#,0.####", "sum", hidden=True),
    ], [
        Measure("Segments Chosen", 'CALCULATE(MAX(\'Data Quality\'[Numeric Result]), \'Data Quality\'[Check] = "Number of segments chosen (k)")', "0"),
        Measure("Unknown Customer Orders", 'CALCULATE(MAX(\'Data Quality\'[Numeric Result]), \'Data Quality\'[Check] = "Orders pointing to an unknown customer")', "#,0"),
        Measure("Orders Missing State or Channel", 'CALCULATE(MAX(\'Data Quality\'[Numeric Result]), \'Data Quality\'[Check] = "Orders missing state or channel")', "#,0"),
        Measure("Customers Missing Attributes", 'CALCULATE(MAX(\'Data Quality\'[Numeric Result]), \'Data Quality\'[Check] = "Customers missing attributes")', "#,0"),
    ], DQ_M),
    Table("Silhouette by Segment Count", 0xC0, [
        Column("Number of Segments", "int64", "0", key=True),
        Column("Silhouette", "double", "0.000", "average"),
        Column("Segments Tried", "string", sort_by="Number of Segments"),
    ], [
        Measure("Silhouette Score", "MAX('Silhouette by Segment Count'[Silhouette])", "0.000"),
    ], SILHOUETTE_M),
    Table("Order Status Mix", 0xB0, [
        Column("Order Status", "string", key=True),
        Column("Number of Orders", "int64", "#,0", "sum"),
    ], [
        Measure("Orders by Status", "SUM('Order Status Mix'[Number of Orders])", "#,0"),
    ], STATUS_M),
]

RELATIONSHIPS = [
    ("Customers to Orders", "Orders", "Customer ID", "Customers", "Customer ID"),
    ("Dates to Orders", "Orders", "Order Date", "Dates", "Date"),
    ("Dates to Monthly Sales", "Monthly Sales", "Month Start", "Dates", "Date"),
]


# --------------------------------------------------------------------------
# TMDL writer
# --------------------------------------------------------------------------
def q(name: str) -> str:
    """Quote a TMDL object name when it is not a plain identifier."""
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else "'" + name.replace("'", "''") + "'"


def tag(base: int, offset: int) -> str:
    return f"10000000-0000-0000-0000-{base + offset:012x}"


def render_table(t: Table) -> str:
    out = [f"table {q(t.name)}", f"\tlineageTag: {tag(t.tag, 0)}"]
    out += [f"\t{line}" for line in t.extra]
    out.append("")
    for i, m in enumerate(t.measures):
        if m.description:
            out.append(f"\t/// {m.description}")
        out.append(f"\tmeasure {q(m.name)} = {m.expression}")
        out.append(f"\t\tformatString: {m.fmt}")
        out.append(f"\t\tlineageTag: {tag(t.tag, 0x40 + i)}")
        out.append("")
    for i, c in enumerate(t.columns):
        if c.description:
            out.append(f"\t/// {c.description}")
        out.append(f"\tcolumn {q(c.name)}")
        out.append(f"\t\tdataType: {c.data_type}")
        if c.key:
            out.append("\t\tisKey")
        if c.hidden:
            out.append("\t\tisHidden")
        if c.fmt:
            out.append(f"\t\tformatString: {c.fmt}")
        out.append(f"\t\tlineageTag: {tag(t.tag, 1 + i)}")
        out.append(f"\t\tsummarizeBy: {c.summarize}")
        out.append(f"\t\tsourceColumn: {c.name}")
        if c.sort_by:
            out.append(f"\t\tsortByColumn: {q(c.sort_by)}")
        if c.data_type == "dateTime":
            out.append("")
            out.append("\t\tannotation UnderlyingDateTimeDataType = Date")
        out.append("")
    out.append(f"\tpartition {q(t.name)} = m")
    out.append("\t\tmode: import")
    out.append("\t\tsource =")
    out += ["\t\t\t\t" + line for line in t.m.splitlines()]
    out.append("")
    return "\n".join(out)


def render_relationships() -> str:
    out = []
    for name, from_t, from_c, to_t, to_c in RELATIONSHIPS:
        out.append(f"relationship {q(name)}")
        out.append(f"\tfromColumn: {q(from_t)}.{q(from_c)}")
        out.append(f"\ttoColumn: {q(to_t)}.{q(to_c)}")
        out.append("")
    return "\n".join(out)


def render_model() -> str:
    order = [t.name for t in TABLES_SPEC] + ["DataRoot"]
    lines = [
        "model Model",
        "\tculture: en-US",
        "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tsourceQueryCulture: en-US",
        "\tdataAccessOptions",
        "\t\tlegacyRedirects",
        "\t\treturnErrorValuesAsNull",
        "",
        "annotation PBI_QueryGroups = []",
        "",
        "annotation PBI_QueryOrder = [" + ",".join(f'"{n}"' for n in order) + "]",
        "",
        "annotation __PBI_TimeIntelligenceEnabled = 0",
        "",
        'annotation PBI_ProTooling = ["DevMode"]',
        "",
    ]
    lines += [f"ref table {q(t.name)}" for t in TABLES_SPEC]
    lines.append("")
    return "\n".join(lines)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def build_model() -> None:
    if TABLES.exists():
        shutil.rmtree(TABLES)
    # Linguistic metadata (Q&A synonyms) still lists the old names; Power BI
    # regenerates it, so drop it rather than ship stale terms.
    shutil.rmtree(DEFINITION / "cultures", ignore_errors=True)
    # Cached data would hold the old column names until the next refresh.
    (MODEL / ".pbi" / "cache.abf").unlink(missing_ok=True)

    for t in TABLES_SPEC:
        write(TABLES / f"{t.name}.tmdl", render_table(t))
    write(DEFINITION / "relationships.tmdl", render_relationships())
    write(DEFINITION / "model.tmdl", render_model())


if __name__ == "__main__":
    build_model()
    print(f"Built semantic model at {MODEL}")
