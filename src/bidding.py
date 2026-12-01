"""Our bidding strategy: plan for an average day, and don't charge when the market looks tight.

Like the reference strategies, it is a function strategy(history, periods) -> bid table, with its
settings fixed by functools.partial. Its bids always clear, so we know what the battery will do, and its
SOC, without seeing any outcome.
"""

import numpy as np

from src import battery, timing
from src import rules as rule_config
from src.bids import PRODUCTS
from src.planning import best_schedule, schedule_bids


def _apply_ramp_limits(energy_mw, up_share, down_share):
    """Clamp an energy schedule causally to optional up/down ramp limits (starting from 0 MW)."""
    up_mw = None if up_share is None else up_share * battery.POWER_MW
    down_mw = None if down_share is None else down_share * battery.POWER_MW
    prev, clamped = 0.0, []
    for mw in energy_mw:
        if up_mw is not None:
            mw = min(mw, prev + up_mw)
        if down_mw is not None:
            mw = max(mw, prev - down_mw)
        clamped.append(mw)
        prev = mw
    return clamped


def average_day_plan(history, periods, forecasts=None, split=None, headroom=None, rules=None):
    """Bid the best schedule for typical prices. With `forecasts`, also don't charge in tight periods.

    1. Forecast each price as its median in `history` at that time of day (average_day_prices).
    2. Plan the best schedule for those prices (best_schedule). With `headroom`, SOC can back its reserves;
       with battery ramp limits in `rules`, energy changes respect them.
    3. If `forecasts` (load_forecasts) is given, cancel the charging planned in tight periods. A period
       is tight if its tightness_mw is at or above tight_level. `forecasts` must cover both `periods`
       and the past shortages in `history`, as load_forecasts() does.
    4. Re-run the battery, so it sells only the energy it still has, then choose the best reserves around
       that energy.
    """
    active = rules or rule_config.DEFAULT
    split = active.planning_split if split is None else split
    headroom = active.reserve_headroom if headroom is None else headroom
    timing.check_increasing(periods)

    prices = average_day_prices(history, periods)
    energy_mw = best_schedule(prices, split, headroom, rules=active)["energy_mw"]
    if forecasts is not None:
        tightness = tightness_mw(forecasts)
        tight = tightness.loc[periods] >= tight_level(history, tightness)
        energy_mw = np.where(tight, np.maximum(energy_mw, 0), energy_mw)
        if active.battery_up_ramp_share is not None or active.battery_down_ramp_share is not None:
            energy_mw = _apply_ramp_limits(energy_mw, active.battery_up_ramp_share,
                                           active.battery_down_ramp_share)
    energy_mw, _ = battery.run(energy_mw, split)
    return schedule_bids(periods, best_schedule(prices, split, headroom, energy_mw, rules=active), rules=active)


def average_day_prices(history, periods):
    """Price forecast for `periods`: each price's median in `history` for the same trading period (1-48).

    The median is the price on a typical day, so one big price jump barely moves it. With a mean, one
    event can change when we trade on every day. But the median can be well below the average price,
    as it is at night, so it can make buying look cheaper than it is on average.
    """
    median = history.groupby("period")[[f"{key}_price" for key in PRODUCTS.values()]].median()
    return median.loc[timing.trading_period(periods)]


def is_shortage(history):
    """Whether each period in `history` was a shortage: without enough capacity for demand and all the
    reserves, so its capacity margin is negative (notebook 01, section 3)."""
    return history["raw_capacity_margin_mw"] < 0


def tightness_mw(forecasts):
    """How tight the market is forecast to be in each period: net demand plus the capacity known to be
    out (MW). `forecasts` comes from load_forecasts(); returns a Series indexed by period_sgt."""
    forecasts = forecasts.set_index("period_sgt")
    net_demand = forecasts["forecast_load_mw"] - forecasts["forecast_solar_mw"]
    return net_demand + forecasts["known_outage_mw_at_issue"]


def tight_level(history, tightness):
    """The tightness at which we call a period tight: the lowest in any past shortage (MW).

    With no shortage in `history` (is_shortage) this is NaN, so no period is tight.
    A shortage missing from `tightness` raises a KeyError on purpose. Skipping it could raise the level,
    or turn the rule off, without us noticing.
    """
    shortages = history.loc[is_shortage(history), "period_sgt"]
    return tightness.loc[shortages].min()
