"""Our bidding strategies: plan for an average day (average_day_plan), or hold reserves at one SOC all month
(hold_plan), and price the reserves for shortages where the market may run short (price_for_shortages).

Like the reference strategies, each is a function strategy(history, periods) -> bid table, with its settings
fixed by functools.partial. Their energy bids always clear, so we know what the battery will do, and its SOC,
without seeing any outcome.
"""

import numpy as np
import pandas as pd

from src import battery, timing
from src import rules as rule_config
from src.bids import PRODUCTS, RESERVES
from src.clearing import SHORTFALL_PENALTIES
from src.data_loading import expected_net_demand
from src.outages import project_outage_mw, published_schedule
from src.planning import best_schedule, schedule_bids
from src.projection import reserve_requirements

# price_for_shortages: a period may run short if its projected margin is under this (MW). Chosen on Jul-Aug with EMA's
# own net demand forecast, where 4 of the 20 periods projected under 150 MW ran short, and none of the 27 projected at
# 150-250 MW did. Our forecast (bid_forecasts) projects the margin more closely, so 150 MW is now on the safe side
# (notebook strategies/02, section 2). Strategy 03 uses 116 MW, the same break-even rule applied to our forecast.
MAY_RUN_SHORT_MW = 150.0
# There, the reserves are offered just under the lowest shortfall price, primary's $750, instead of at $0.00.
SHORTAGE_OFFER_PRICE = SHORTFALL_PENALTIES["Primary Reserve"] - 0.01
# hold_plan: the least SOC that backs 100 MW of reserves for a whole period (FAQ 8), 59.23 MWh. Any more would back
# no more, and would leave less room to charge, if regulation needs it (RC386, a setting in src/rules.py).
HOLD_SOC_MWH = battery.SOC_MIN_MWH + battery.POWER_MW * battery.PERIOD_HOURS / battery.DISCHARGE_EFFICIENCY


def average_day_plan(history, periods, forecasts=None, rules=None):
    """Bid the best schedule for typical prices. With `forecasts`, also don't charge in tight periods.

    1. Forecast each price as its median in `history` at that time of day (average_day_prices).
    2. Plan the best schedule for those prices (best_schedule), with SOC behind every reserve.
    3. If `forecasts` (bid_forecasts) is given, cancel the charging planned in tight periods. A period
       is tight if its tightness_mw is at or above tight_level. `forecasts` must cover both `periods`
       and the past shortages in `history`, as bid_forecasts() does.
    4. Re-run the battery, so it sells only the energy it still has, then choose the best reserves around
       that energy.
    """
    active = rules or rule_config.DEFAULT
    timing.check_increasing(periods)

    prices = average_day_prices(history, periods)
    energy_mw = best_schedule(prices, rules=active)["energy_mw"]
    if forecasts is not None:
        tightness = tightness_mw(forecasts)
        tight = tightness.loc[periods] >= tight_level(history, tightness)
        energy_mw = np.where(tight, np.maximum(energy_mw, 0), energy_mw)
    energy_mw, _ = battery.run(energy_mw)
    return schedule_bids(periods, best_schedule(prices, energy_mw, rules=active), rules=active)


def average_day_prices(history, periods):
    """Price forecast for `periods`: each price's median in `history` for the same trading period (1-48).

    The median is the price on a typical day, so one big price jump barely moves it. With a mean, one
    event can change when we trade on every day. But the median can be well below the average price,
    as it is at night, so it can make buying look cheaper than it is on average.
    """
    median = history.groupby("period")[[f"{key}_price" for key in PRODUCTS.values()]].median()
    return median.loc[timing.trading_period(periods)]


def hold_plan(history, periods, rules=None):
    """Hold reserves in every period, and trade no energy after the first.

    1. Charge once, in the first period, from the starting SOC to HOLD_SOC_MWH, which backs 100 MW of reserves.
    2. Hold the reserves that pay most at typical prices (average_day_prices), around that energy (best_schedule).
       With room to charge (RC386, a setting in src/rules.py, off by default), that is regulation up to its limit
       at that SOC, and contingency for the rest.
    Bids always clear (schedule_bids), so the SOC is known without seeing any outcome.
    """
    active = rules or rule_config.DEFAULT
    timing.check_increasing(periods)
    energy_mw = np.zeros(len(periods))
    energy_mw[0] = -(HOLD_SOC_MWH - battery.SOC_START_MWH) / (battery.CHARGE_EFFICIENCY * battery.PERIOD_HOURS)
    prices = average_day_prices(history, periods)
    return schedule_bids(periods, best_schedule(prices, energy_mw, rules=active), rules=active)


def is_shortage(history):
    """Whether each period in `history` was a shortage: without enough capacity for demand and all the
    reserves, so its capacity margin is negative (notebook 01, section 3)."""
    return history["raw_capacity_margin_mw"] < 0


def tightness_mw(forecasts):
    """How tight the market is forecast to be in each period: net demand plus the capacity known to be
    out (MW). `forecasts` comes from bid_forecasts(); returns a Series indexed by period_sgt."""
    return expected_net_demand(forecasts) + forecasts.set_index("period_sgt")["known_outage_mw_at_issue"]


def tight_level(history, tightness):
    """The tightness at which we call a period tight: the lowest in any past shortage (MW).

    With no shortage in `history` (is_shortage) this is NaN, so no period is tight.
    A shortage missing from `tightness` raises a KeyError on purpose. Skipping it could raise the level,
    or turn the rule off, without us noticing.
    """
    shortages = history.loc[is_shortage(history), "period_sgt"]
    return tightness.loc[shortages].min()


def projected_margin_mw(forecasts, periods, capacities, outage_rules):
    """The capacity margin (MW) each of `periods` is projected to have, from what is published by its gate closure:
    the plants' capacity, less forecast net demand, the MW projected to be out and the reserve requirements.
    Below 0, the market runs short.

    `forecasts` is bid_forecasts(): those out by each period's gate closure give its net demand
    (expected_net_demand), and the MW out in the latest of them adds any derating to the outage schedule
    (project_outage_mw). `capacities` and `outage_rules` are the plants' capacities and the outage schedule
    (published_schedule in src/outages.py). The requirements follow their clock (reserve_requirements in
    src/projection.py).
    Returns a Series indexed by period_sgt.
    """
    times = timing.to_sgt(periods)
    net_demand = expected_net_demand(forecasts).loc[times].to_numpy()
    out_mw = project_outage_mw(times, capacities, outage_rules, forecasts=forecasts).to_numpy()
    requirements = reserve_requirements(times).sum(axis=1).to_numpy()
    return pd.Series(capacities.sum() - net_demand - out_mw - requirements, index=times, name="margin_mw")


def price_for_shortages(history, periods, forecasts, stacks, base=average_day_plan, below_mw=MAY_RUN_SHORT_MW):
    """Bid as `base` does, but where the market may run short, offer the reserves just under the shortfall price.

    1. Project each period's capacity margin (projected_margin_mw), with the outage schedule fitted on the
       offer `stacks` published by gate closure for the first period (published_schedule).
    2. A period may run short if its margin is under `below_mw`. There, `base`'s reserves are offered at
       SHORTAGE_OFFER_PRICE ($749.99) instead of $0.00. If the market runs short by less than they would cover,
       they clear on the MW short, at about $750, instead of ending the shortage. If it runs shorter, they all
       clear, as at $0.00. If it doesn't run short, they don't clear.
    The energy bids are `base`'s, so the SOC is too. `forecasts` is bid_forecasts(), and `stacks` is all EMA's
    offer stacks (load_stacks(ALL_STACKS)), of which only those published by the first gate closure are used.
    """
    times = timing.to_sgt(periods)
    timing.check_increasing(times)
    capacities, outage_rules = published_schedule(stacks, times[0])
    margin = projected_margin_mw(forecasts, times, capacities, outage_rules)
    bids = base(history, periods)
    priced = bids["period_sgt"].isin(margin.index[margin < below_mw]) & bids["product"].isin(list(RESERVES))
    bids.loc[priced, "price"] = SHORTAGE_OFFER_PRICE
    return bids
