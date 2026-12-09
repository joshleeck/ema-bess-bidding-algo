"""Average Day Plan + Pricing for Shortages: the average-day plan with reserves priced for projected shortages."""

from src import battery, timing
from src import rules as rule_config
from src.bids import PRODUCTS, RESERVES
from src.outages import published_schedule
from src.planning import best_schedule, schedule_bids
from src.projection import projected_margin_mw

# A period may run short if its projected capacity margin is under this level (MW).
MAY_RUN_SHORT_MW = 150.0
# Offer reserves just under Primary Reserve's $750/MWh shortfall price.
LOWEST_SHORTFALL_PRICE = 750.0
SHORTAGE_OFFER_PRICE = LOWEST_SHORTFALL_PRICE - 0.01


def average_day_plan(history, periods, rules=None):
    """Bid the best schedule for typical prices.

    1. Forecast each price as its median in `history` at that time of day (average_day_prices).
    2. Plan the best schedule for those prices (best_schedule), with SOC behind every reserve.
    3. Run the battery through the planned energy schedule, then choose the best reserves around that energy.
    """
    active = rules or rule_config.DEFAULT
    timing.check_increasing(periods)

    prices = average_day_prices(history, periods)
    energy_mw = best_schedule(prices)["energy_mw"]
    energy_mw, _ = battery.run(energy_mw)
    return schedule_bids(periods, best_schedule(prices, energy_mw), rules=active)


def average_day_prices(history, periods):
    """Price forecast for `periods`: each price's median in `history` for the same trading period (1-48).

    The median is the price on a typical day. The median is used instead of the mean to avoid skew from extreme price
    jumps.
    """
    median = history.groupby("period")[[f"{key}_price" for key in PRODUCTS.values()]].median()
    return median.loc[timing.trading_period(periods)]


def price_for_shortages(history, periods, forecasts, stacks, below_mw=MAY_RUN_SHORT_MW):
    """Bid the average-day plan, pricing its reserves just under the shortfall price where capacity may run short.

    1. Project each period's capacity margin (projected_margin_mw), with the outage schedule fitted on the
       offer `stacks` published by gate closure for the first period (published_schedule).
    2. A period may run short if its margin is under `below_mw`. There, the plan's reserves are offered at
       SHORTAGE_OFFER_PRICE ($749.99) instead of $0.00. If the market runs short by less than they would cover,
       they clear on the MW short, at about $750, instead of ending the shortage. If it runs shorter, they all
       clear, as at $0.00. If it doesn't run short, they don't clear.
    The energy bids and SOC plan are unchanged. `forecasts` is bid_forecasts(), and `stacks` is the training offer
    stacks (load_stacks()), of which only those published by the first gate closure are used.
    """
    times = timing.to_sgt(periods)
    timing.check_increasing(times)
    capacities, outage_rules = published_schedule(stacks, times[0])
    margin = projected_margin_mw(forecasts, times, capacities, outage_rules)
    bids = average_day_plan(history, periods)
    priced = bids["period_sgt"].isin(margin.index[margin < below_mw]) & bids["product"].isin(list(RESERVES))
    bids.loc[priced, "price"] = SHORTAGE_OFFER_PRICE
    return bids
