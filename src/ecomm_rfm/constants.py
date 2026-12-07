"""Domain constants for the synthetic Malaysian e-commerce dataset.

All monetary values are INTEGER CENTS (1 RM = 100 cents) to avoid
floating-point rounding problems. Conversion to ringgit happens only at
the CSV-output boundary, rounded to 2 decimal places.
"""

from datetime import date

# --- Geography ---------------------------------------------------------------
# 13 states + 3 federal territories of Malaysia.
MALAYSIAN_STATES = [
    "Johor", "Kedah", "Kelantan", "Melaka", "Negeri Sembilan", "Pahang",
    "Perak", "Perlis", "Pulau Pinang", "Sabah", "Sarawak", "Selangor",
    "Terengganu", "Kuala Lumpur", "Labuan", "Putrajaya",
]
# Weights sum to 1.0 (heavier populations: Selangor, KL, Johor).
STATE_WEIGHTS = [
    0.12, 0.04, 0.03, 0.03, 0.03, 0.03, 0.08, 0.01, 0.07, 0.06, 0.06,
    0.20, 0.03, 0.19, 0.01, 0.01,
]

# --- Channels / categories ---------------------------------------------------
CHANNELS = ["web", "android_app", "ios_app"]
CHANNEL_WEIGHTS = [0.45, 0.35, 0.20]

# Mean unit price in CENTS and share of line items. Weights sum to 1.0.
CATEGORY_MEAN_PRICE_CENTS = {
    "electronics": 29_900,
    "fashion": 7_900,
    "groceries": 1_500,
    "beauty": 5_500,
    "home_living": 12_500,
    "sports": 9_900,
}
CATEGORY_WEIGHTS = [0.18, 0.27, 0.20, 0.15, 0.12, 0.08]  # matches dict order

# --- Order lifecycle ---------------------------------------------------------
# "completed" is the only status that contributes to RFM (valid orders).
ORDER_STATUSES = ["completed", "cancelled", "refunded"]
ORDER_STATUS_PROBS = [0.88, 0.07, 0.05]

# --- Customer behaviour archetypes ------------------------------------------
# lam: Poisson mean of orders over the 2-year window.
# end_min/end_max: fraction of the window during which the customer is active
# (at_risk customers stop ordering early -> long recency by construction).
ARCHETYPES = {
    "loyal":       {"lam": 26, "end_min": 0.80, "end_max": 1.00, "share": 0.15},
    "regular":     {"lam": 12, "end_min": 0.55, "end_max": 0.95, "share": 0.30},
    "occasional":  {"lam": 4,  "end_min": 0.25, "end_max": 1.00, "share": 0.40},
    "at_risk":     {"lam": 7,  "end_min": 0.05, "end_max": 0.45, "share": 0.15},
}

# --- Seasonality -------------------------------------------------------------
# Monthly multipliers (index = calendar month).
MONTH_FACTOR = {
    1: 0.95, 2: 0.90, 3: 1.10, 4: 1.15, 5: 1.00, 6: 0.95,
    7: 0.98, 8: 0.95, 9: 1.00, 10: 1.05, 11: 1.25, 12: 1.20,
}
# Weekday multipliers (index = Python weekday(), Monday = 0).
WEEKDAY_FACTOR = {0: 0.90, 1: 0.95, 2: 1.00, 3: 1.05, 4: 1.15, 5: 1.25, 6: 1.10}
# Campaign mega-sale days (month, day) -> multiplier (11.11 / 12.12).
CAMPAIGN_DAYS = {(11, 11): 2.5, (12, 12): 2.5}
# Fixed Gregorian stand-in for the Ramadan/Hari Raya festive window
# (10 Mar - 8 Apr each year in the simulation), with a mild boost.
FESTIVE_BOOST = 1.35


def is_festive(d: date) -> bool:
    """True if the date falls in the simulated festive window (Mar 10 - Apr 8)."""
    return (d.month == 3 and d.day >= 10) or (d.month == 4 and d.day <= 8)
