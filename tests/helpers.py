"""Small hand-made inputs shared by the tests."""

import pandas as pd

from src import timing
from src.bids import bid_table


def periods(n):
    """Start times of n consecutive trading periods from 1 Nov 2026 00:00 SGT."""
    return pd.date_range("2026-11-01", periods=n, freq=timing.PERIOD_LENGTH, tz=timing.TZ)


def no_bids(times):
    """An empty bid table (bid_table leaves out 0 MW bands)."""
    return bid_table(times, "Energy", 6, 0.0, 0.0)


def offers_table(*offers):
    """One period's offer stack, from (facility_id, product, price, mw, available_mw) tuples."""
    return pd.DataFrame(offers, columns=["facility_id", "product", "price", "mw", "available_mw"])


def market_inputs(offers, net_demand_mw):
    """clear_market's inputs for consecutive periods, one per net demand: the same `offers` (offers_table)
    in every period, and no reserve requirements."""
    times = periods(len(net_demand_mw))
    stacks = pd.concat([offers.assign(period_sgt=t) for t in times], ignore_index=True)
    system = pd.DataFrame({"period_sgt": times, "net_demand_mw": net_demand_mw, "primary_requirement_mw": 0.0,
                           "contingency_requirement_mw": 0.0, "regulation_requirement_mw": 0.0})
    return stacks, system


def prices_table(energy, primary=0.0, contingency=0.0, regulation=0.0):
    """Clearing prices for consecutive periods from 1 Nov 2026 00:00 SGT, one period per energy price."""
    times = periods(len(energy))
    return pd.DataFrame({
        "period_sgt": times,
        "period": timing.trading_period(times),
        "energy_price": energy,
        "primary_price": primary,
        "contingency_price": contingency,
        "regulation_price": regulation,
    })
