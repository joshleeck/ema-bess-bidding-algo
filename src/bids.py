"""The bid table: how bids are held in code, checked against the offer rules, and mapped to EMA's template.

In code, bids have one row per price band, with columns:
    period_sgt  start of the trading period (SGT)
    product     "Energy", "Primary Reserve", "Contingency Reserve" or "Regulation" (the template's names)
    band        1-10 for Energy, 1-5 for the reserve products
    price       $/MWh
    mw          MW offered in this band, not cumulative. Energy: negative = charge, positive = discharge.
The template's "Bid Submission" sheet holds the same bids with one row per period and product, and
the bands side by side (Price 1, Quantity 1, ..., Price 10, Quantity 10).
"""

import pandas as pd

from src import battery, timing

PRODUCTS = {  # template name -> short name used in column names, e.g. "primary_price"
    "Energy": "energy",
    "Primary Reserve": "primary",
    "Contingency Reserve": "contingency",
    "Regulation": "regulation",
}
MAX_BANDS = {"Energy": 10, "Primary Reserve": 5, "Contingency Reserve": 5, "Regulation": 5}
# The highest price for each product ($/MWh). Energy can also go down to minus its limit; the others can't
# go below $0. EMA's hackathon documents don't give these limits. They come from the Singapore market rules:
# RC383 5.2B.3 (energy), and Chapter 6 (1 Jul 2026) 5.3.4 (reserves) and 5.4.5 (regulation), with the values
# in Appendix 6J (1 Jan 2026), J.1.7 and J.2. If EMA uses different ones, change them here; for no maximum,
# use float("inf").
PRICE_LIMITS = {
    "Energy": 4500.00,
    "Primary Reserve": 4250.00,
    "Contingency Reserve": 3250.00,
    "Regulation": 300.00,
}
TEMPLATE_KEYS = ["Trading Date", "Trading Period", "Product"]


def bid_table(period_sgt, product, band, price, mw):
    """Bid table with one band per period.

    `period_sgt` lists the periods. Each other argument is either a single value (used for every
    period) or an array with one value per period. Bands offering 0 MW are left out: they offer nothing.
    """
    bids = pd.DataFrame({"period_sgt": pd.DatetimeIndex(period_sgt), "product": product,
                         "band": band, "price": price, "mw": mw})
    return bids[bids["mw"] != 0].reset_index(drop=True)


def validate_bids(bids, price_limits=PRICE_LIMITS):
    """Check bids against the offer rules. Returns a list of breaches; an empty list means valid.

    Rules come from the template's Instructions sheet and RC383 (Market Rules Chapter 6, section 5.2B).
    Three of them are our reading until EMA confirms:
    - the 100 MW limit counts charging and discharging bands together, plus all reserves;
    - charging uses bands 1-5 and discharging bands 6-10 (RC383; the template's own example puts
      discharging in bands 1-3);
    - prices are within `price_limits`, and reserve prices aren't negative (see PRICE_LIMITS).
    """
    bids = bids.reset_index(drop=True)
    energy = bids["product"] == "Energy"
    offered = bids[bids["mw"] != 0].sort_values("band")
    price_rise = offered.groupby(["period_sgt", "product"])["price"].diff()  # vs the band below
    period_mw = bids["mw"].abs().groupby(bids["period_sgt"]).transform("sum")
    cents = bids["price"] * 100

    breaches = {
        # blanks need their own rule: "<" and ">" are False for a blank, so most other rules miss them
        "blank value": bids.isna().any(axis=1),
        "infinite price or MW": bids[["price", "mw"]].isin([float("inf"), float("-inf")]).any(axis=1),
        "unknown product": ~bids["product"].isin(list(PRODUCTS)),
        "band number out of range": ~bids["band"].between(1, bids["product"].map(MAX_BANDS)),
        "band number not whole": bids["band"] % 1 != 0,
        "band listed twice": bids.duplicated(["period_sgt", "product", "band"]),
        "price not in whole cents": (cents - cents.round()).abs() > 1e-6,
        "price beyond the limit": bids["price"].abs() > bids["product"].map(price_limits),
        "0 MW band not priced at $0.00": (bids["mw"] == 0) & (bids["price"] != 0),
        "negative price in a reserve product": ~energy & (bids["price"] < 0),
        "negative MW in a reserve product": ~energy & (bids["mw"] < 0),
        "charging outside bands 1-5": energy & (bids["mw"] < 0) & (bids["band"] > 5),
        "discharging outside bands 6-10": energy & (bids["mw"] > 0) & (bids["band"] < 6),
        "prices not rising with band number": (price_rise <= 0).reindex(bids.index, fill_value=False),
        "energy + reserves over 100 MW": period_mw > battery.POWER_MW + 1e-6,
    }
    return [f"{rule}: {failed.sum()} rows, first at {bids.loc[failed, 'period_sgt'].iloc[0]}"
            for rule, failed in breaches.items() if failed.any()]


def to_template(bids):
    """Bid table -> the template's "Bid Submission" layout.

    Only (period, product) pairs that have bids get a row; filling in the empty rows is left to
    whoever writes the submission file.
    """
    times = pd.DatetimeIndex(bids["period_sgt"])
    keyed = bids.assign(**{
        "Trading Date": times.tz_localize(None).normalize(),
        "Trading Period": timing.trading_period(times),
        "Product": pd.Categorical(bids["product"], categories=list(PRODUCTS)),  # template's row order
    })
    wide = keyed.pivot(index=TEMPLATE_KEYS, columns="band", values=["price", "mw"])

    columns = {}  # (value, band) -> template column name, in the template's order
    for band in range(1, 11):
        columns[("price", band)] = f"Price {band} ($/MWh)"
        columns[("mw", band)] = f"Quantity {band} (MW)"
    wide = wide.reindex(columns=list(columns))
    wide.columns = list(columns.values())

    wide = wide.reset_index()
    wide["Product"] = wide["Product"].astype(str)
    return wide


def from_template(sheet):
    """The template's "Bid Submission" layout -> bid table.

    Empty bands are dropped. A band with only a price or only a quantity is kept, so validate_bids
    catches it.
    """
    period_sgt = timing.period_start(sheet["Trading Date"], sheet["Trading Period"])
    bands = []
    for band in range(1, 11):
        bands.append(pd.DataFrame({
            "period_sgt": period_sgt,
            "product": sheet["Product"].to_numpy(),
            "band": band,
            "price": sheet[f"Price {band} ($/MWh)"].to_numpy(),
            "mw": sheet[f"Quantity {band} (MW)"].to_numpy(),
        }))
    bids = pd.concat(bands, ignore_index=True)
    return bids.dropna(subset=["price", "mw"], how="all").reset_index(drop=True)
