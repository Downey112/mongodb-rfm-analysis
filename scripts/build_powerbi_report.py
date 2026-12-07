"""Build the PBIR report (pages, visuals, theme) for the RFM dashboard.

Design: "Songket Ledger" -- a warm paper canvas with deep indigo ink and a
gold thread, like a merchant's ledger bound in songket. Georgia carries the
headings (editorial, serif), Bahnschrift (Windows' DIN-style face)
carries every number, Segoe UI carries labels. All three ship with Windows;
the Power BI Service substitutes a standard sans for Bahnschrift.

Segment colour is fixed everywhere: Champions = teal, Lost = hibiscus red.
Colour is never the only signal: segment names are always printed beside it.

Run after build_powerbi_model.py:

    uv run python scripts/build_powerbi_report.py
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
OUTPUT = PROJECT / "data" / "output"
REPORT = PROJECT / "powerbi" / "MongoDBRFM.Report"
PAGES = REPORT / "definition" / "pages"
THEME = REPORT / "StaticResources" / "RegisteredResources" / "MongoDBRFM.json"

# --------------------------------------------------------------------------
# Design tokens (contrast ratios measured against the surface they sit on)
# --------------------------------------------------------------------------
PAPER = "#F4EEE1"       # page canvas
CARD = "#FFFCF5"        # card surface
INK = "#1C2240"         # primary text, 14.9:1 on CARD, 13.4:1 on PAPER
INK_SOFT = "#454B6B"    # secondary text, 8.3:1 on CARD
RULE = "#E2D6BD"        # card borders, gridlines
GOLD = "#A8761A"        # gold thread: bars, rules (3.6:1 on CARD, graphics)
GOLD_TEXT = "#7A5200"   # gold text on paper/cards, 6.6:1 on CARD
GOLD_LIGHT = "#E9C77B"  # gold text on the indigo band, 9.5:1 on INK
CREAM = "#F4EEE1"       # text on the indigo band, 13.4:1 on INK
TEAL = "#0E6B5C"        # Champions, 6.3:1 on CARD
HIBISCUS = "#B0362F"    # Lost, 5.6:1 on CARD

SERIF = "Georgia"
NUMBERS = "Bahnschrift"
SANS = "Segoe UI"
SANS_BOLD = "Segoe UI Semibold"

SEGMENT_COLOURS = {"Champions": TEAL, "Lost": HIBISCUS}

VISUAL_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.3.0/schema.json"


# --------------------------------------------------------------------------
# Small JSON helpers
# --------------------------------------------------------------------------
def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def literal(value: str) -> dict:
    return {"expr": {"Literal": {"Value": value}}}


def text(value: str) -> dict:
    return literal("'" + value.replace("'", "''") + "'")


def colour(hex_value: str) -> dict:
    return {"solid": {"color": text(hex_value)}}


def ref(kind: str, entity: str, prop: str) -> dict:
    return {kind: {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}}


def field(kind: str, entity: str, prop: str, display: str | None = None, active: bool = False) -> dict:
    value = {"field": ref(kind, entity, prop), "queryRef": f"{entity}.{prop}", "nativeQueryRef": prop}
    if display:
        value["displayName"] = display
    if active:
        value["active"] = True
    return value


def container(name: str, x: int, y: int, w: int, h: int, z: int, visual: dict) -> dict:
    return {
        "$schema": VISUAL_SCHEMA,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "height": h, "width": w, "tabOrder": z},
        "visual": visual,
    }


def card_frame(title: str | None, subtitle: str | None, alt: str) -> dict:
    """Rounded paper-white card with a soft shadow and a serif title."""
    vco = {
        "background": [{"properties": {"show": literal("true"), "color": colour(CARD), "transparency": literal("0D")}}],
        "border": [{"properties": {"show": literal("true"), "color": colour(RULE), "radius": literal("14D")}}],
        "dropShadow": [{"properties": {"show": literal("true"), "color": colour("#7A6A48"), "transparency": literal("82D"),
                                       "preset": text("Custom"), "shadowBlur": literal("12D"), "shadowDistance": literal("3D"),
                                       "angle": literal("90D")}}],
        "padding": [{"properties": {"top": literal("12D"), "bottom": literal("10D"), "left": literal("16D"), "right": literal("16D")}}],
        "general": [{"properties": {"altText": text(alt)}}],
    }
    if title:
        vco["title"] = [{"properties": {"show": literal("true"), "text": text(title), "fontFamily": text(SERIF),
                                        "fontSize": literal("13D"), "fontColor": colour(INK), "bold": literal("true")}}]
    else:
        vco["title"] = [{"properties": {"show": literal("false")}}]
    if subtitle:
        vco["subTitle"] = [{"properties": {"show": literal("true"), "text": text(subtitle), "fontFamily": text(SANS),
                                           "fontSize": literal("9D"), "fontColor": colour(INK_SOFT)}}]
    return vco


# --------------------------------------------------------------------------
# Visual builders
# --------------------------------------------------------------------------
def textbox(name: str, x: int, y: int, w: int, h: int, z: int,
            lines: list[tuple[str, int, str, str]], fill: str | None = None, radius: int = 0,
            pad: int = 0) -> dict:
    """lines: (text, size in pt, colour, font family)."""
    paragraphs = []
    for value, size, col, family in lines:
        style = {"fontFamily": family, "fontSize": f"{size}pt", "color": col}
        if family in (SERIF, SANS_BOLD, NUMBERS):
            style["fontWeight"] = "bold" if family == SERIF else "normal"
        paragraphs.append({"textRuns": [{"value": value, "textStyle": style}]})
    vco = {
        "title": [{"properties": {"show": literal("false")}}],
        "padding": [{"properties": {k: literal(f"{pad}D") for k in ("top", "bottom", "left", "right")}}],
    }
    if fill:
        vco["background"] = [{"properties": {"show": literal("true"), "color": colour(fill), "transparency": literal("0D")}}]
        if radius:
            vco["border"] = [{"properties": {"show": literal("true"), "color": colour(RULE), "radius": literal(f"{radius}D")}}]
        else:
            vco["border"] = [{"properties": {"show": literal("false")}}]
    else:
        vco["background"] = [{"properties": {"show": literal("false")}}]
        vco["border"] = [{"properties": {"show": literal("false")}}]
    return container(name, x, y, w, h, z, {
        "visualType": "textbox",
        "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
        "visualContainerObjects": vco,
        "drillFilterOtherVisuals": True,
    })


def kpi(name: str, label: str, entity: str, measure: str, note: str,
        x: int, y: int, w: int, h: int, z: int, accent: str = INK) -> dict:
    return container(name, x, y, w, h, z, {
        "visualType": "card",
        "query": {"queryState": {"Values": {"projections": [field("Measure", entity, measure)]}}},
        "objects": {
            "labels": [{"properties": {"fontSize": literal("28D"), "fontFamily": text(NUMBERS), "color": colour(accent),
                                       "labelDisplayUnits": literal("1D")}}],
            "categoryLabels": [{"properties": {"show": literal("false")}}],
        },
        "visualContainerObjects": card_frame(label, None, f"Headline number: {label}. {note}"),
        "drillFilterOtherVisuals": True,
    })


def slicer(name: str, label: str, entity: str, column: str, x: int, y: int, w: int, h: int, z: int) -> dict:
    return container(name, x, y, w, h, z, {
        "visualType": "slicer",
        "query": {"queryState": {"Values": {"projections": [field("Column", entity, column, label, True)]}}},
        "objects": {
            "data": [{"properties": {"mode": text("Dropdown")}}],
            "header": [{"properties": {"show": literal("true"), "text": text(label), "fontFamily": text(SANS_BOLD),
                                       "fontSize": literal("9D"), "fontColor": colour(GOLD_LIGHT)}}],
            "items": [{"properties": {"fontFamily": text(SANS), "fontSize": literal("10D"), "fontColor": colour(INK),
                                      "background": colour(CREAM)}}],
        },
        "visualContainerObjects": {
            "title": [{"properties": {"show": literal("false")}}],
            "background": [{"properties": {"show": literal("false")}}],
            "border": [{"properties": {"show": literal("false")}}],
            "padding": [{"properties": {k: literal("0D") for k in ("top", "bottom", "left", "right")}}],
            "general": [{"properties": {"altText": text(f"Filter the page by {label}.")}}],
        },
        "drillFilterOtherVisuals": True,
    })


def segment_selectors(entity: str, column: str) -> list[dict]:
    rules = []
    for segment, col in SEGMENT_COLOURS.items():
        rules.append({
            "properties": {"fill": colour(col)},
            "selector": {"data": [{"scopeId": {"Comparison": {
                "ComparisonKind": 0,
                "Left": ref("Column", entity, column),
                "Right": {"Literal": {"Value": f"'{segment}'"}},
            }}}]},
        })
    return rules


def bar(name: str, title: str, cat_entity: str, cat_prop: str, value_entity: str, measure: str,
        x: int, y: int, w: int, h: int, z: int, *, horizontal: bool = True, subtitle: str | None = None,
        fill: str = GOLD, by_segment: bool = False, sort_by_value: bool = True) -> dict:
    data_point = [{"properties": {"fill": colour(fill)}}]
    if by_segment:
        data_point += segment_selectors(cat_entity, cat_prop)
    query: dict = {"queryState": {
        "Category": {"projections": [field("Column", cat_entity, cat_prop, active=True)]},
        "Y": {"projections": [field("Measure", value_entity, measure)]},
    }}
    if sort_by_value:
        query["sortDefinition"] = {"sort": [{"field": ref("Measure", value_entity, measure), "direction": "Descending"}]}
    else:
        query["sortDefinition"] = {"sort": [{"field": ref("Column", cat_entity, cat_prop), "direction": "Ascending"}]}
    return container(name, x, y, w, h, z, {
        "visualType": "clusteredBarChart" if horizontal else "clusteredColumnChart",
        "query": query,
        "objects": {
            "dataPoint": data_point,
            "categoryAxis": [{"properties": {"maxMarginFactor": literal("40L")}}],
            "labels": [{"properties": {"show": literal("true"), "labelDisplayUnits": literal("1D"),
                                       "fontFamily": text(NUMBERS), "fontSize": literal("9D"), "color": colour(INK),
                                       "labelPosition": text("OutsideEnd")}}],
        },
        "visualContainerObjects": card_frame(title, subtitle, f"{'Bar' if horizontal else 'Column'} chart: {title}."),
        "drillFilterOtherVisuals": True,
    })


def area(name: str, title: str, cat_entity: str, cat_prop: str, value_entity: str, measure: str,
         x: int, y: int, w: int, h: int, z: int, subtitle: str) -> dict:
    return container(name, x, y, w, h, z, {
        "visualType": "areaChart",
        "query": {
            "queryState": {
                "Category": {"projections": [field("Column", cat_entity, cat_prop, active=True)]},
                "Y": {"projections": [field("Measure", value_entity, measure)]},
            },
            "sortDefinition": {"sort": [{"field": ref("Column", cat_entity, cat_prop), "direction": "Ascending"}]},
        },
        "objects": {
            "dataPoint": [{"properties": {"fill": colour(INK)}}],
            "lineStyles": [{"properties": {"strokeWidth": literal("3D"), "showMarker": literal("true"),
                                           "markerShape": text("circle"), "markerSize": literal("4D")}}],
            "labels": [{"properties": {"show": literal("false")}}],
        },
        "visualContainerObjects": card_frame(title, subtitle, f"Area chart: {title}, one point per month."),
        "drillFilterOtherVisuals": True,
    })


def table(name: str, title: str, columns: list[tuple[str, str, str, str]], x: int, y: int, w: int, h: int, z: int,
          subtitle: str | None = None, widths: list[int] | None = None) -> dict:
    """columns: (kind, entity, property, header label); widths: optional pixel width per column."""
    width_rules = [{"properties": {"value": literal(f"{px}D")}, "selector": {"metadata": f"{e}.{p}"}}
                   for (_, e, p, _), px in zip(columns, widths or [])]
    return container(name, x, y, w, h, z, {
        "visualType": "tableEx",
        "query": {"queryState": {"Values": {"projections": [field(k, e, p, label) for k, e, p, label in columns]}}},
        "objects": {
            "total": [{"properties": {"totals": literal("false")}}],
            "columnHeaders": [{"properties": {"wordWrap": literal("true"), "fontSize": literal("9D")}}],
            "values": [{"properties": {"fontSize": literal("9D")}}],
            **({"columnWidth": width_rules} if width_rules else {}),
        },
        "visualContainerObjects": card_frame(title, subtitle, f"Table: {title}."),
        "drillFilterOtherVisuals": True,
    })


# --------------------------------------------------------------------------
# Page scaffolding
# --------------------------------------------------------------------------
def write_visual(page: str, d: dict) -> None:
    write_json(PAGES / page / "visuals" / d["name"] / "visual.json", d)


def make_page(name: str, display: str) -> None:
    write_json(PAGES / name / "page.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.0.0/schema.json",
        "name": name,
        "displayName": display,
        "displayOption": "FitToPage",
        "height": 720,
        "width": 1280,
        "objects": {
            "background": [{"properties": {"color": colour(PAPER), "transparency": literal("0D")}}],
            "outspace": [{"properties": {"color": colour(PAPER), "transparency": literal("0D")}}],
        },
    })


def page_band(page: str, number: int, eyebrow: str, title: str, subtitle: str) -> None:
    """Full-width indigo band with a gold thread underneath, like a ledger spine."""
    write_visual(page, textbox("band", 0, 0, 1280, 92, 10, [], fill=INK))
    write_visual(page, textbox("band_thread", 0, 92, 1280, 4, 11, [], fill=GOLD))
    write_visual(page, textbox("header", 28, 12, 620, 76, 100, [
        (f"{number:02d}  ·  {eyebrow.upper()}", 8, GOLD_LIGHT, SANS_BOLD),
        (title, 24, CREAM, SERIF),
        (subtitle, 9, GOLD_LIGHT, SANS),
    ]))


def slicer_row(page: str, items: list[tuple[str, str, str, str]], z0: int) -> None:
    """Slicers sit on the band, right-aligned."""
    width, gap = 150, 12
    x = 1280 - 28 - len(items) * width - (len(items) - 1) * gap
    for i, (name, label, entity, column) in enumerate(items):
        xi = x + i * (width + gap)
        write_visual(page, slicer(name, label, entity, column, xi, 18, width, 62, z0 + 100 + i))


def footer(page: str, note: str) -> None:
    write_visual(page, textbox("footer", 28, 696, 1224, 20, 9000, [(note, 8, INK_SOFT, SANS)]))


# --------------------------------------------------------------------------
# Numbers quoted in narrative text are read from the pipeline outputs, so
# the prose cannot drift from the data.
# --------------------------------------------------------------------------
def segment_facts() -> dict[str, dict[str, float]]:
    facts: dict[str, dict[str, float]] = {}
    with (OUTPUT / "customer_segments.csv").open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            f = facts.setdefault(row["segment"], {"customers": 0, "revenue": 0.0})
            f["customers"] += 1
            f["revenue"] += float(row["monetary_rm"])
    total = sum(f["revenue"] for f in facts.values())
    for f in facts.values():
        f["share"] = f["revenue"] / total if total else 0.0
    return facts


def run_facts() -> dict:
    return json.loads((OUTPUT / "data_quality_report.json").read_text(encoding="utf-8"))


def pretty_date(iso: str) -> str:
    from datetime import date
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"


# --------------------------------------------------------------------------
# Theme
# --------------------------------------------------------------------------
def theme() -> dict:
    axis = {"labelColor": {"solid": {"color": INK_SOFT}}, "fontSize": 9, "fontFamily": SANS, "showAxisTitle": False}
    value_axis = {**axis, "gridlineShow": True, "gridlineColor": {"solid": {"color": RULE}}, "gridlineStyle": "dotted"}
    return {
        "name": "Songket Ledger",
        "dataColors": [INK, GOLD, TEAL, HIBISCUS, "#5B6FA8", "#8C6D3F", "#3E8E7E", "#C2793A"],
        "background": CARD,
        "foreground": INK,
        "tableAccent": GOLD,
        "good": TEAL,
        "neutral": INK_SOFT,
        "bad": HIBISCUS,
        "maximum": INK,
        "center": GOLD,
        "minimum": CARD,
        "textClasses": {
            "callout": {"fontSize": 28, "fontFace": NUMBERS, "color": INK},
            "title": {"fontSize": 13, "fontFace": SERIF, "color": INK},
            "header": {"fontSize": 10, "fontFace": SANS_BOLD, "color": INK},
            "label": {"fontSize": 9, "fontFace": SANS, "color": INK_SOFT},
        },
        "visualStyles": {
            "page": {"*": {
                "background": [{"color": {"solid": {"color": PAPER}}, "transparency": 0}],
                "outspace": [{"color": {"solid": {"color": PAPER}}, "transparency": 0}],
            }},
            "*": {"*": {
                "background": [{"show": True, "color": {"solid": {"color": CARD}}, "transparency": 0}],
                "border": [{"show": True, "color": {"solid": {"color": RULE}}, "radius": 14}],
                "title": [{"show": True, "fontColor": {"solid": {"color": INK}}, "fontSize": 13,
                           "fontFamily": SERIF, "alignment": "left"}],
                "subTitle": [{"fontColor": {"solid": {"color": INK_SOFT}}, "fontSize": 9, "fontFamily": SANS}],
            }},
            "card": {"*": {"labels": [{"color": {"solid": {"color": INK}}, "fontSize": 28, "fontFamily": NUMBERS}]}},
            "clusteredBarChart": {"*": {"categoryAxis": [axis], "valueAxis": [{**axis, "show": False}]}},
            "clusteredColumnChart": {"*": {"categoryAxis": [axis], "valueAxis": [value_axis]}},
            "areaChart": {"*": {"categoryAxis": [{**axis, "gridlineShow": False}], "valueAxis": [value_axis],
                                "legend": [{"show": False}]}},
            "tableEx": {"*": {
                "grid": [{"gridHorizontal": True, "gridHorizontalColor": {"solid": {"color": RULE}},
                          "gridVertical": False, "rowPadding": 4, "outlineColor": {"solid": {"color": RULE}}}],
                "columnHeaders": [{"fontColor": {"solid": {"color": CREAM}}, "fontSize": 10, "fontFamily": SANS_BOLD,
                                   "backColor": {"solid": {"color": INK}}}],
                "values": [{"fontSize": 10, "fontFamily": SANS, "fontColorPrimary": {"solid": {"color": INK}},
                            "backColorPrimary": {"solid": {"color": CARD}},
                            "backColorSecondary": {"solid": {"color": "#F8F2E6"}}}],
            }},
        },
    }


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
def build_report() -> None:
    facts = segment_facts()
    run = run_facts()
    period = f"{pretty_date(run['order_date_min'])} to {pretty_date(run['order_date_max'])}"
    champions = facts.get("Champions", {"customers": 0, "share": 0.0})
    lost = facts.get("Lost", {"customers": 0, "share": 0.0})
    k = run["kmeans"]["k_selected"]

    if PAGES.exists():
        shutil.rmtree(PAGES)
    PAGES.mkdir(parents=True)

    write_json(REPORT / "definition/version.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
        "version": "2.0.0",
    })
    write_json(PAGES / "pages.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.0.0/schema.json",
        "pageOrder": ["overview", "segments", "model_check"],
        "activePageName": "overview",
    })
    for name, display in [("overview", "Executive Overview"), ("segments", "Customer Segments"),
                          ("model_check", "Model & Data Quality")]:
        make_page(name, display)

    # ---------------- 01 Executive Overview ----------------
    page_band("overview", 1, "The ledger", "Executive Overview",
              f"Completed orders only  ·  {period}  ·  simulated Malaysian shop")
    slicer_row("overview", [
        ("slicer_month", "Month", "Dates", "Month"),
        ("slicer_state", "State", "Customers", "State"),
        ("slicer_channel", "Sales Channel", "Customers", "Sales Channel"),
        ("slicer_segment", "Segment", "Customers", "Segment"),
    ], 200)

    kpis = [
        ("kpi_revenue", "Net Revenue (RM)", "Orders", "Net Revenue (RM)", "Completed orders after discounts, plus shipping."),
        ("kpi_completed", "Completed Orders", "Orders", "Completed Orders", "Cancelled and refunded orders excluded."),
        ("kpi_customers", "Customers Who Bought", "Orders", "Unique Customers", "Customers with at least one completed order."),
        ("kpi_aov", "Average Order Value (RM)", "Orders", "Average Order Value (RM)", "Net revenue divided by completed orders."),
    ]
    for i, (name, label, entity, measure, note) in enumerate(kpis):
        write_visual("overview", kpi(name, label, entity, measure, note, 28 + i * 310, 116, 292, 92, 1000 + i))

    write_visual("overview", area("chart_monthly", "Revenue month by month (RM)", "Monthly Sales", "Month",
                                  "Monthly Sales", "Monthly Revenue (RM)", 28, 228, 756, 236, 2000,
                                  "Net revenue from completed orders"))
    write_visual("overview", bar("chart_segment", "Customers in each segment", "Customers", "Segment", "Customers",
                                 "Number of Customers", 800, 228, 452, 236, 2100, by_segment=True,
                                 subtitle="Teal = Champions, red = Lost"))
    write_visual("overview", bar("chart_state", "Revenue by state (RM)", "Customers", "State", "Orders",
                                 "Net Revenue (RM)", 28, 482, 470, 206, 2200, subtitle="Where the money comes from"))
    write_visual("overview", bar("chart_channel", "Revenue by sales channel (RM)", "Customers", "Sales Channel", "Orders",
                                 "Net Revenue (RM)", 514, 482, 356, 206, 2300, fill=INK))
    write_visual("overview", textbox("notes_overview", 886, 482, 366, 206, 2400, [
        ("Reading the ledger", 13, INK, SERIF),
        (f"Champions are {champions['customers']:,} customers bringing in {champions['share']:.0%} of revenue. "
         f"Lost are {lost['customers']:,} customers with {lost['share']:.0%}.", 10, INK_SOFT, SANS),
        ("Keep Champions close with early access and referrals. Win Lost customers back with small, "
         "time-boxed offers, and test them against a holdout group.", 10, INK_SOFT, SANS),
        ("Every figure here matches the MongoDB aggregation and an independent pandas check.", 9, GOLD_TEXT, SANS_BOLD),
    ], fill=CARD, radius=14, pad=16))
    footer("overview", "Data are simulated. Revenue patterns describe the simulation and are not evidence of cause and effect.")

    # ---------------- 02 Customer Segments ----------------
    page_band("segments", 2, "Who buys", "Customer Segments",
              "Recency, frequency and spend per customer, grouped by K means clustering")
    slicer_row("segments", [
        ("slicer_state", "State", "Customers", "State"),
        ("slicer_channel", "Sales Channel", "Customers", "Sales Channel"),
        ("slicer_segment", "Segment", "Customers", "Segment"),
    ], 300)

    write_visual("segments", bar("chart_recency", "Days since last order", "Segment Summary", "Segment",
                                 "Segment Summary", "Average Days Since Last Order", 28, 116, 400, 196, 2000,
                                 by_segment=True, subtitle="Average per segment. Fewer days = more recent"))
    write_visual("segments", bar("chart_frequency", "Orders per customer", "Segment Summary", "Segment",
                                 "Segment Summary", "Average Orders per Customer", 440, 116, 400, 196, 2100,
                                 by_segment=True, subtitle="Average completed orders per customer"))
    write_visual("segments", bar("chart_monetary", "Spend per customer (RM)", "Segment Summary", "Segment",
                                 "Segment Summary", "Average Spend per Customer (RM)", 852, 116, 400, 196, 2200,
                                 by_segment=True, subtitle="Average net spend per customer"))

    write_visual("segments", table("table_profile", "Segment profile", [
        ("Column", "Segment Summary", "Segment", "Segment"),
        ("Column", "Segment Summary", "Customers in Segment", "Customers"),
        ("Column", "Segment Summary", "Percent of Customers", "Share %"),
        ("Column", "Segment Summary", "Median Days Since Last Order", "Median Days Since Order"),
        ("Column", "Segment Summary", "Median Orders per Customer", "Median Orders"),
        ("Column", "Segment Summary", "Median Spend (RM)", "Median Spend (RM)"),
    ], 28, 330, 500, 358, 2300, "Medians resist a few very large spenders", widths=[80, 70, 55, 80, 65, 80]))
    write_visual("segments", table("table_customers", "Customer detail", [
        ("Column", "Customers", "Customer ID", "Customer ID"),
        ("Column", "Customers", "Segment", "Segment"),
        ("Column", "Customers", "State", "State"),
        ("Column", "Customers", "Days Since Last Order", "Days Since Order"),
        ("Column", "Customers", "Number of Orders", "Orders"),
        ("Column", "Customers", "Total Spend (RM)", "Spend (RM)"),
    ], 540, 330, 468, 358, 2400, "One row per customer", widths=[80, 70, 86, 58, 50, 70]))

    write_visual("segments", textbox("action_champions", 1020, 330, 232, 172, 2500, [
        ("Champions", 15, TEAL, SERIF),
        (f"{champions['customers']:,} customers  ·  {champions['share']:.0%} of revenue", 9, INK_SOFT, SANS_BOLD),
        ("Reward them. Try referral perks and early access, not blanket discounts that eat margin.", 10, INK, SANS),
    ], fill=CARD, radius=14, pad=14))
    write_visual("segments", textbox("action_lost", 1020, 516, 232, 172, 2600, [
        ("Lost", 15, HIBISCUS, SERIF),
        (f"{lost['customers']:,} customers  ·  {lost['share']:.0%} of revenue", 9, INK_SOFT, SANS_BOLD),
        ("Win them back with a short trial offer, keep a holdout group, and stop offers that do not pay back.", 10, INK, SANS),
    ], fill=CARD, radius=14, pad=14))
    footer("segments", "Segment names come from each cluster's profile, never from a fixed cluster number.")

    # ---------------- 03 Model & Data Quality ----------------
    page_band("model_check", 3, "Can we trust it", "Model & Data Quality",
              f"K means on log scaled RFM  ·  2 to 6 segments tried  ·  {k} chosen by silhouette score")

    dq = [
        ("kpi_k", "Segments chosen", "Data Quality", "Segments Chosen", "Number of clusters with the best silhouette score.", INK),
        ("kpi_orphans", "Unknown customer orders", "Data Quality", "Unknown Customer Orders", "Should be zero.", TEAL),
        ("kpi_missing", "Missing state or channel", "Data Quality", "Orders Missing State or Channel", "Should be zero.", TEAL),
        ("kpi_attributes", "Customers missing details", "Data Quality", "Customers Missing Attributes", "Should be zero.", TEAL),
    ]
    for i, (name, label, entity, measure, note, accent) in enumerate(dq):
        write_visual("model_check", kpi(name, label, entity, measure, note, 28 + i * 310, 116, 292, 92, 1000 + i, accent))

    write_visual("model_check", bar("chart_silhouette", "How well separated are the segments?",
                                    "Silhouette by Segment Count", "Segments Tried", "Silhouette by Segment Count",
                                    "Silhouette Score", 28, 228, 420, 250, 2000, horizontal=False, fill=GOLD,
                                    sort_by_value=False, subtitle=f"Silhouette score, higher is better. {k} segments wins"))
    write_visual("model_check", bar("chart_status", "Order status mix", "Order Status Mix", "Order Status",
                                    "Order Status Mix", "Orders by Status", 464, 228, 290, 250, 2100, fill=INK,
                                    subtitle="Only completed orders count towards RFM"))
    write_visual("model_check", table("table_dq", "Integrity checks", [
        ("Column", "Data Quality", "Check Group", "Group"),
        ("Column", "Data Quality", "Check", "Check"),
        ("Column", "Data Quality", "Result", "Result"),
    ], 770, 228, 482, 460, 2200, "Every check runs on each pipeline run"))

    write_visual("model_check", textbox("notes_limits", 28, 496, 726, 192, 2300, [
        ("What this pipeline proves", 13, TEAL, SERIF),
        ("MongoDB enforces the schema and indexes, loads stay in sync, and the RFM aggregation matches an "
         "independent pandas recalculation to the sen. The segmentation is reproducible.", 10, INK_SOFT, SANS),
        ("What it does not prove", 13, HIBISCUS, SERIF),
        ("The data are simulated. Segments describe past buying behaviour, not how customers will respond to "
         "an offer. Test any action with a controlled experiment before rolling it out.", 10, INK_SOFT, SANS),
    ], fill=CARD, radius=14, pad=16))
    footer("model_check", "Preparation: log transform, then standard scaling. Fixed random state, so every run gives the same segments.")

    # ---------------- Theme + report metadata ----------------
    write_json(THEME, theme())
    write_json(REPORT / "definition/report.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.0.0/schema.json",
        "themeCollection": {"customTheme": {"name": "MongoDBRFM.json",
                                            "reportVersionAtImport": {"visual": "2.3.0", "report": "3.0.0", "page": "2.0.0"},
                                            "type": "RegisteredResources"}},
        "resourcePackages": [{"name": "RegisteredResources", "type": "RegisteredResources",
                              "items": [{"name": "MongoDBRFM.json", "path": "MongoDBRFM.json", "type": "CustomTheme"}]}],
        "settings": {"useEnhancedTooltips": True},
    })


if __name__ == "__main__":
    build_report()
    print(f"Built report at {REPORT}")
