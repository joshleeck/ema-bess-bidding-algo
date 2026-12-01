"""Score bids the way EMA will: check them, clear them, deliver them within the SOC limits, add up revenue.

This is the evaluation side. It is the only code that reads the actual prices of the window being bid
for; strategies only ever see what came before the window.
"""

import pandas as pd

from src import battery, timing
from src import rules as rule_config
from src.bids import PRODUCTS, RESERVES, validate_bids
from src.clearing import clear_price_taker


def split_window(prices, start, end):
    """Split `prices` into (history before `start`, the window from `start` up to `end`).

    `start` and `end` are SGT dates such as "2026-09-01"; the window includes `start` and excludes `end`.
    The window's rows are numbered from 0, so they line up with the backtest results.
    """
    start, end = pd.Timestamp(start, tz=timing.TZ), pd.Timestamp(end, tz=timing.TZ)
    times = prices["period_sgt"]
    window = prices[(times >= start) & (times < end)].reset_index(drop=True)
    if window.empty:  # such as November, which has no prices: at fixed prices, any bids would earn $0
        raise ValueError(f"no prices from {start} up to {end}")
    return prices[times < start], window


def backtest(strategy, prices, start, end, split=None, clear=clear_price_taker,
             headroom=None, rules=None):
    """Bid with `strategy` for the window [start, end), then score the bids.

    The strategy gets the prices before `start` and the list of periods to bid for, as in November,
    when we bid without seeing any November outcome. The window's prices are used only for scoring.
    `clear` is how the bids clear (see `evaluate`). `headroom`, `split` and `rules` are for scoring
    and validation only: a strategy that plans with them takes its own (via functools.partial).
    """
    history, window = split_window(prices, start, end)
    bids = strategy(history, window["period_sgt"])
    return evaluate(bids, window, split, clear, headroom, rules)


def evaluate(bids, prices, split=None, clear=clear_price_taker, headroom=None, rules=None):
    """Score `bids` over the periods in `prices` (load_prices). Returns one row per period (see `settle`).

    `clear` is a function clear(bids, prices) that returns the clearing table. By default, our bids don't
    move prices. To clear the market again with them, pass
    partial(clear_market, stacks=load_stacks(), history=load_prices()).
    """
    active = rules or rule_config.DEFAULT
    breaches = validate_bids(bids, rules=active)
    if breaches:
        raise ValueError("invalid bids:\n" + "\n".join(breaches))
    return settle(clear(bids, prices), split, headroom, active)


def settle(cleared, split=None, headroom=None, rules=None):
    """Deliver the cleared MW period by period, as far as SOC allows, and work out revenue.

    The periods must be consecutive and in time order, because SOC carries over from one to the next.
    With `headroom`, the reserves are then cut to what SOC can back (battery.backed_share). Cuts come after
    clearing, so they don't move prices. If the market was cleared again with our bids, the prices are only
    approximate in any period with a cut.
    Takes the clearing table, replaces its MW with the MW delivered (energy) or backed (reserves), and adds:
        cleared_energy_mw   energy MW the market cleared
        soc_violation_mw    MW that were cut: energy and, with `headroom`, reserves
        soc_mwh             SOC at the end of the period
        {product}_revenue   price x MW x 0.5 h ($); charging is negative
        revenue             total for the period ($)
    """
    active = rules or rule_config.DEFAULT
    split = active.evaluation_split if split is None else split
    headroom = active.reserve_headroom if headroom is None else headroom

    timing.check_consecutive(cleared["period_sgt"])
    out = cleared.copy()
    out["cleared_energy_mw"] = out["energy_mw"]

    out["energy_mw"], out["soc_mwh"] = battery.run(out["cleared_energy_mw"], split)
    out["soc_violation_mw"] = (out["cleared_energy_mw"] - out["energy_mw"]).abs()
    if headroom:
        reserves = out[[f"{key}_mw" for key in RESERVES.values()]]
        backed = reserves.mul(battery.backed_share(reserves.to_numpy().T, out["soc_mwh"], split), axis=0)
        out[backed.columns] = backed
        out["soc_violation_mw"] += (reserves - backed).sum(axis=1)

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
