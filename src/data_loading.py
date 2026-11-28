"""Read the EMA competition files.

The EMA files go in data/raw/ (see README, Setup). File names differ slightly between EMA's emails and
our zips (e.g. "(Part 1)training_market_clearing_prices.csv" vs "training_market_clearing_prices.csv"),
so files are found by the end of their name.
"""

from pathlib import Path

import pandas as pd

from src import timing

DATA = Path(__file__).resolve().parent.parent / "data"
TRAINING = DATA / "raw" / "Phase_1_Competition_Training_Datasets"
TEMPLATE = DATA / "BESS_Competition_Template.xlsx"


def find_file(folder, name_ending):
    """The one file in `folder` whose name ends with `name_ending`."""
    matches = list(folder.glob(f"*{name_ending}"))
    if len(matches) != 1:
        raise FileNotFoundError(f"expected one file ending in {name_ending!r} in {folder}, "
                                f"found {len(matches)} (unzip the EMA data first, see README)")
    return matches[0]


def load_prices():
    """Training clearing prices and system data, Jul-Oct 2026: one row per trading period, in time order.

    The four price columns are renamed energy_price, primary_price, contingency_price and
    regulation_price. Energy is in $/MWh; the reserve prices are $ per MW of capacity held per hour.
    """
    path = find_file(TRAINING, "training_market_clearing_prices.csv")
    prices = pd.read_csv(path, parse_dates=["period_sgt"])
    prices["period_sgt"] = prices["period_sgt"].dt.tz_convert(timing.TZ)
    prices = prices.rename(columns={
        "energy_price_sgd_mwh": "energy_price",
        "primary_price_sgd_mwh_equiv": "primary_price",
        "contingency_price_sgd_mwh_equiv": "contingency_price",
        "regulation_price_sgd_mwh_equiv": "regulation_price",
    })
    return prices.sort_values("period_sgt").reset_index(drop=True)
