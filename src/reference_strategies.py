"""Simple reference strategies for backtests. They size the opportunity; none is meant for submission.

A strategy is a function strategy(history, periods) -> bid table. `history` holds the prices known
before the bid window, and `periods` the start times of the periods to bid for. Any settings come
after those two arguments; fix them with functools.partial.

perfect_foresight is not a strategy: it reads the prices it is scored on, to give an upper bound.
"""

import numpy as np
import pandas as pd

from src import battery, timing
from src import rules as rule_config
from src.bids import bid_table
from src.planning import ALWAYS_CLEAR, best_schedule, schedule_bids


def all_in(history, periods, product, rules=None):
    """Offer all 100 MW as one product at $0.00, every period."""
    active = rules or rule_config.DEFAULT
    band = active.discharge_band() if product == "Energy" else 1
    return bid_table(periods, product, band, ALWAYS_CLEAR, battery.POWER_MW)


def fixed_arbitrage(history, periods, hours=2, split=None, rules=None):
    """Each day, charge in the `hours` cheapest hours and discharge in the `hours` dearest, at full power.

    Cheapest and dearest use the average energy price of each trading period in `history`. The bids
    always clear, so the SOC plan below is what happens, provided EMA splits the round-trip loss the
    way `split` assumes. MW not used for energy go to regulation at $0.00.
    """
    active = rules or rule_config.DEFAULT
    split = active.evaluation_split if split is None else split
    average = history.groupby("period")["energy_price"].mean().sort_values()
    n = 2 * hours  # trading periods
    period = timing.trading_period(periods)
    # ask for full power in those periods; the battery delivers what fits within its SOC limits
    asked_mw = np.select([period.isin(average.index[:n]), period.isin(average.index[-n:])],
                         [-battery.POWER_MW, battery.POWER_MW], default=0.0)
    energy_mw, _ = battery.run(asked_mw, split)
    return schedule_bids(periods, pd.DataFrame({"energy_mw": energy_mw,
                                                "regulation_mw": battery.POWER_MW - np.abs(energy_mw)}),
                         rules=active)


def threshold_arbitrage(history, periods, mw=50.0, rules=None):
    """Every period, offer to charge `mw` below the 25th percentile of past energy prices and to
    discharge `mw` above the 75th. Ignores SOC on purpose, to show what bidding blind does."""
    active = rules or rule_config.DEFAULT
    low, high = history["energy_price"].quantile([0.25, 0.75]).round(2)
    return pd.concat([
        bid_table(periods, "Energy", 1, low, -mw),
        bid_table(periods, "Energy", active.discharge_band(charge_bands=1), high, mw),
    ], ignore_index=True)


def perfect_foresight(prices, split=None, headroom=None, rules=None):
    """Upper bound: the most revenue possible if every price in `prices` were known in advance.

    Not a strategy: it reads the prices it is scored on. Its bids always clear, so evaluate() reproduces
    the best schedule, apart from rounding the reserve MW down (`rules.reserve_decimals`).
    """
    active = rules or rule_config.DEFAULT
    return schedule_bids(prices["period_sgt"], best_schedule(prices, split, headroom, rules=active),
                         rules=active)
