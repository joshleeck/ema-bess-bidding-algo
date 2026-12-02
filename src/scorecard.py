"""The standard tests every strategy is scored on, so that all our strategies are compared the same way.

Each strategy notebook in notebooks/strategies/ shows this table, and the README there collects them.
"""

from functools import partial

import pandas as pd

from src import battery
from src.backtest import backtest, compare, evaluate, split_window
from src.clearing import clear_market, clear_price_taker
from src.reference_strategies import all_in, perfect_foresight

# Strategies see the prices before START (Jul-Aug). At fixed prices they are scored up to FIXED_END
# (Sep-Oct). With the market cleared again, they are scored up to RECLEARED_END (1 Sep - 3 Oct): 3 Oct is
# the last day of the training offer stacks, and the later stacks are in EMA's test file, for November only.
START = "2026-09-01"
FIXED_END = "2026-11-01"
RECLEARED_END = "2026-10-04"
SPLIT = battery.SAFE_SPLIT  # all the round-trip loss on discharge: the worst case for SOC (notebook 02)


def scorecard(strategies, prices, stacks, start=START, fixed_end=FIXED_END, recleared_end=RECLEARED_END):
    """Total revenue ($) of each strategy in the four standard tests, with two reference rows for scale.

    `strategies` is {name: strategy}, each with its own settings (functools.partial). Each one sees the
    prices before `start`, and its bids are scored from `start`:
    - at fixed prices, up to `fixed_end`;
    - re-cleared: the market is cleared again with its bids (from `stacks`, load_stacks()), up to
      `recleared_end`. So the two cover different days: compare strategies within a column.
    Each is run without and with RC386's SOC limits on reserves, which EMA hasn't confirmed
    (`reserve_headroom` in src/rules.py).
    The reference rows are all regulation (100 MW at $0.00), and perfect foresight, which plans with the
    actual prices, and with RC386 in its tests. It's an upper bound only at fixed prices.
    The last column is the most SOC breach periods in any one test (see `summarise`).
    """
    tests = {  # how our bids clear, and the end of the window
        "fixed prices": (clear_price_taker, fixed_end),
        "re-cleared": (partial(clear_market, stacks=stacks, history=prices), recleared_end),
    }
    strategies = {"all regulation": partial(all_in, product="Regulation"), **strategies}
    revenue, breaches = {}, {}
    for test, (clear, end) in tests.items():
        _, window = split_window(prices, start, end)
        for headroom, rc386 in [(False, "without RC386"), (True, "with RC386")]:
            results = {name: backtest(strategy, prices, start, end, SPLIT, clear, headroom)
                       for name, strategy in strategies.items()}
            # perfect foresight isn't a strategy: it plans with the prices it is scored on
            best_bids = perfect_foresight(window, SPLIT, headroom)
            results["perfect foresight"] = evaluate(best_bids, window, SPLIT, clear, headroom)
            totals = compare(results)
            revenue[(test, rc386)] = totals["total revenue"]
            breaches[(test, rc386)] = totals["SOC breach periods"]
    table = pd.DataFrame(revenue)
    table[("SOC breach periods", "most in one test")] = pd.DataFrame(breaches).max(axis=1)
    return table
