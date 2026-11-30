"""Our bidding strategy: plan for an average day, and don't charge when the market looks tight.

Like the reference strategies, it is a function strategy(history, periods) -> bid table, with its
settings fixed by functools.partial. Its bids always clear, so we know what the battery will do, and its
SOC, without seeing any outcome.
"""

import numpy as np

from src import battery, timing
from src.bids import PRODUCTS
from src.planning import best_schedule, schedule_bids


def average_day_plan(history, periods, forecasts=None, split=battery.SAFE_SPLIT):
    """Bid the best schedule for average prices. With `forecasts`, also don't charge in tight periods.

    1. Forecast each price as its average in `history` at that time of day (average_day_prices).
    2. Plan the best schedule for those prices (best_schedule).
    3. If `forecasts` (load_forecasts) is given, cancel the charging planned in tight periods. A period
       is tight if its tightness_mw is at or above tight_level. Then re-run the battery, so later
       periods sell only the energy it still has. `forecasts` must cover both `periods` and the past
       shortages in `history`, as load_forecasts() does.
    """
    energy_mw, reserve = best_schedule(average_day_prices(history, periods), split)
    if forecasts is not None:
        tightness = tightness_mw(forecasts)
        tight = tightness.loc[periods] >= tight_level(history, tightness)
        energy_mw = np.where(tight, np.maximum(energy_mw, 0), energy_mw)
        energy_mw, _ = battery.run(energy_mw, split)
    return schedule_bids(periods, energy_mw, reserve)


def average_day_prices(history, periods):
    """Price forecast for `periods`: each price's average in `history` for the same trading period (1-48)."""
    average = history.groupby("period")[[f"{key}_price" for key in PRODUCTS.values()]].mean()
    return average.loc[timing.trading_period(periods)]


def tightness_mw(forecasts):
    """How tight the market is forecast to be in each period: net demand plus the capacity known to be
    out (MW). `forecasts` comes from load_forecasts(); returns a Series indexed by period_sgt."""
    forecasts = forecasts.set_index("period_sgt")
    net_demand = forecasts["forecast_load_mw"] - forecasts["forecast_solar_mw"]
    return net_demand + forecasts["known_outage_mw_at_issue"]


def tight_level(history, tightness):
    """The tightness at which we call a period tight: the lowest in any past shortage (MW).

    A shortage is a period without enough capacity for demand and all the reserves: its capacity margin
    is negative (notebook 01, section 3). With no shortage in `history` this is NaN, so no period is tight.
    A shortage missing from `tightness` raises a KeyError on purpose. Skipping it could raise the level,
    or turn the rule off, without us noticing.
    """
    shortages = history.loc[history["raw_capacity_margin_mw"] < 0, "period_sgt"]
    return tightness.loc[shortages].min()
