"""Small hand-made inputs shared by the tests."""

import pandas as pd

from src import rules as rule_config
from src import timing
from src.outages import PeriodicOutageRule, scheduled_events

# Rules with and without room to charge for regulation (RC386, src/rules.py). Tests that depend on it pass one of
# these, so they don't depend on the default.
WITH_ROOM = rule_config.DEFAULT.replace(regulation_room_to_charge=True)
NO_ROOM = rule_config.DEFAULT.replace(regulation_room_to_charge=False)

# Three 500 MW plants. Every 6 hours from 1 Jul, one is out on a forced outage from 02:00 to 03:00, and the next
# one on a planned outage from 04:00 to 05:00.
PLANTS = {"SYN_CCGT_001": 500.0, "SYN_CCGT_002": 500.0, "SYN_CCGT_003": 500.0}
OUTAGE_RULES = tuple(PeriodicOutageRule(kind, pd.Timestamp(start, tz=timing.TZ), pd.Timedelta(hours=6),
                                        pd.Timedelta(hours=1), tuple(PLANTS), (offset,), 1)
                     for kind, start, offset in [("forced", "2026-07-01 02:00", 0), ("planned", "2026-07-01 04:00", 1)])


def periods(n):
    """Start times of n consecutive trading periods from 1 Nov 2026 00:00 SGT."""
    return pd.date_range("2026-11-01", periods=n, freq=timing.PERIOD_LENGTH, tz=timing.TZ)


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


def outage_stacks(times, capacities, rules):
    """Offer stacks for `times`: one energy band per plant ({facility_id: MW}), offering all its capacity, except
    while one of `rules` (PeriodicOutageRule) takes it out."""
    stacks = pd.DataFrame([(time, plant, "Energy", 1, 50.0, mw, mw, "none")
                           for time in times for plant, mw in capacities.items()],
                          columns=["period_sgt", "facility_id", "product", "band", "price", "mw", "available_mw",
                                   "outage_status"])
    for _, event in scheduled_events(rules, times[0], times[-1] + timing.PERIOD_LENGTH).iterrows():
        out = stacks["period_sgt"].between(event["start"], event["end"], inclusive="left")
        out &= stacks["facility_id"].isin(event["facilities"])
        stacks.loc[out, ["mw", "available_mw", "outage_status"]] = [0.0, 0.0, event["kind"]]
    return stacks
