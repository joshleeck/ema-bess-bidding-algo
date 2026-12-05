"""Score bids the way EMA will: check them, clear them, deliver them within the battery's limits, add up revenue.

This is the evaluation side. It is the only code that reads the actual prices of the window being bid
for; strategies only ever see the prices published by the window's first gate closure (FAQ 17).
"""

import pandas as pd

from src import battery, timing
from src import rules as rule_config
from src.bids import PRODUCTS, RESERVES, validate_bids
from src.clearing import clear_price_taker
from src.data_loading import available_prices


def split_window(prices, start, end):
    """Split `prices` into (history, the window from `start` up to `end`).

    History is what a strategy may see when it bids for the window: the prices published by gate closure for
    its first period (available_prices). That leaves out the last 3 periods before `start`.
    `start` and `end` are SGT dates such as "2026-09-01"; the window includes `start` and excludes `end`.
    The window's rows are numbered from 0, so they line up with the backtest results.
    """
    start, end = pd.Timestamp(start, tz=timing.TZ), pd.Timestamp(end, tz=timing.TZ)
    times = prices["period_sgt"]
    window = prices[(times >= start) & (times < end)].reset_index(drop=True)
    if window.empty:  # such as November, which has no prices: at fixed prices, any bids would earn $0
        raise ValueError(f"no prices from {start} up to {end}")
    return available_prices(prices, start), window


def backtest(strategy, prices, start, end, clear=clear_price_taker, rules=None):
    """Bid with `strategy` for the window [start, end), then score the bids.

    The strategy gets the prices published by gate closure for the window's first period (split_window) and
    the list of periods to bid for, as in November, when we bid without seeing any November outcome (FAQ 6).
    The window's prices are used only for scoring.
    `clear` is how the bids clear (see `evaluate`). `rules` is for checking and scoring only: a strategy that
    plans with other rules takes its own (via functools.partial).
    """
    history, window = split_window(prices, start, end)
    bids = strategy(history, window["period_sgt"])
    return evaluate(bids, window, clear, rules)


def evaluate(bids, prices, clear=clear_price_taker, rules=None):
    """Score `bids` over the periods in `prices` (load_prices). Returns one row per period (see `settle`).

    `clear` is a function clear(bids, prices) that returns the clearing table. By default, our bids don't
    move prices, which is quick. EMA clears the market again with our bids in it (FAQ 3): to do that too, pass
    partial(clear_market, stacks=load_stacks(), history=load_prices()).
    """
    active = rules or rule_config.DEFAULT
    breaches = validate_bids(bids, rules=active)
    if breaches:
        raise ValueError("invalid bids:\n" + "\n".join(breaches))
    return settle(clear(bids, prices), active)


def settle(cleared, rules=None):
    """Deliver the cleared MW period by period, within EMA's limits, and work out revenue.

    The periods must be consecutive and in time order, because SOC carries over from one to the next.
    Energy is delivered as far as SOC allows. The reserves are then cut to what fits within 100 MW with the
    energy, and what SOC can back (battery.backed_share). EMA also limits what doesn't fit, rather than
    penalising it (FAQ 9), but doesn't say in what order: here energy comes first, then all the reserves are cut
    by the same share. Cuts come after clearing, so they don't move prices: if the market was cleared again
    with our bids, the prices are only approximate in any period with a cut.
    Takes the clearing table, replaces its MW with the MW delivered (energy) or held (reserves), and adds:
        cleared_energy_mw   energy MW the market cleared
        soc_violation_mw    MW that were cut, energy and reserves
        soc_mwh             SOC at the end of the period
        {product}_revenue   price x MW x 0.5 h ($); charging is negative
        revenue             total for the period ($)
    """
    active = rules or rule_config.DEFAULT
    timing.check_consecutive(cleared["period_sgt"])
    out = cleared.copy()
    out["cleared_energy_mw"] = out["energy_mw"]

    out["energy_mw"], out["soc_mwh"] = battery.run(out["cleared_energy_mw"])
    reserves = out[[f"{key}_mw" for key in RESERVES.values()]]
    share = battery.backed_share(reserves.to_numpy().T, out["energy_mw"], out["soc_mwh"],
                                 active.regulation_room_to_charge)
    out[reserves.columns] = reserves.mul(share, axis=0)
    out["soc_violation_mw"] = ((out["cleared_energy_mw"] - out["energy_mw"]).abs()
                               + (reserves - out[reserves.columns]).sum(axis=1))

    for key in PRODUCTS.values():
        out[f"{key}_revenue"] = out[f"{key}_price"] * out[f"{key}_mw"] * battery.PERIOD_HOURS
    out["revenue"] = out[[f"{key}_revenue" for key in PRODUCTS.values()]].sum(axis=1)
    return out


def summarise(results):
    """Totals for one backtest: revenue by product ($), SOC breaches, energy discharged, revenue per day."""
    totals = {f"{key} revenue": results[f"{key}_revenue"].sum() for key in PRODUCTS.values()}
    totals["total revenue"] = results["revenue"].sum()
    totals["SOC breach periods"] = (results["soc_violation_mw"] > 0.001).sum()  # less is solver noise
    totals["MWh discharged"] = results["energy_mw"].clip(lower=0).sum() * battery.PERIOD_HOURS
    totals["revenue per day"] = totals["total revenue"] / results["period_sgt"].dt.date.nunique()
    return pd.Series(totals)


def compare(results):
    """The totals (see `summarise`) of several backtests, one row each. `results` is {name: results}."""
    return pd.DataFrame({name: summarise(r) for name, r in results.items()}).T
