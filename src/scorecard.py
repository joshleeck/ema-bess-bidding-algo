"""The standard tests every strategy is scored on, so that all our strategies are compared the same way.

Each strategy notebook in notebooks/strategies/ shows this table, and the README there collects them.
"""

from functools import partial

import pandas as pd

from src import battery
from src.backtest import backtest, compare, evaluate, split_window
from src.clearing import clear_market, clear_price_taker
from src.reference_strategies import all_in, perfect_foresight

# Each test scores a strategy's bids over a window, after it has seen the prices before the window.
# - Sep-Oct: strategies see Jul-Aug. Re-cleared, the window ends on 3 Oct, the last day of the training offer
#   stacks: the later ones, in EMA's test file, are kept for November.
# - November, the month EMA scores: strategies see Jul-Oct. EMA keeps November's outcomes, so its market is
#   projected (project_market() in src/projection.py). Its fixed prices are the projected ones, without our bids.
START, FIXED_END = "2026-09-01", "2026-11-01"  # Sep-Oct
TESTS = {  # name: (the window's first day, the day after its last, how our bids clear)
    "Sep-Oct, fixed prices": (START, FIXED_END, "fixed prices"),
    "1 Sep - 3 Oct, re-cleared": (START, "2026-10-04", "re-cleared"),
    "November (projected), fixed prices": ("2026-11-01", "2026-12-01", "fixed prices"),
    "November (projected), re-cleared": ("2026-11-01", "2026-12-01", "re-cleared"),
}
SPLIT = battery.SAFE_SPLIT  # all the round-trip loss on discharge: the worst case for SOC (notebook 02)


def scorecard(strategies, prices, stacks, tests=TESTS):
    """Total revenue ($) of each strategy in each of `tests`, with two reference rows for scale.

    `strategies` is {name: strategy}, each with its own settings (functools.partial). `prices` and `stacks` are
    EMA's, with November's market projected (project_market()). In each test, a strategy sees the prices before
    the window, and its bids are scored over the window:
    - at fixed prices, as if our bids don't move prices;
    - or re-cleared: the market is cleared again with our bids in it, from `stacks`.
    Each is run without and with RC386's SOC limits on reserves, which EMA hasn't confirmed
    (`reserve_headroom` in src/rules.py). The tests cover different days: compare strategies within a column.
    The reference rows are all regulation (100 MW at $0.00), and perfect foresight, which plans with the
    window's prices, and with RC386 in its tests. It's an upper bound only at fixed prices.
    The last column is the most SOC breach periods in any one test (see `summarise`).
    """
    clears = {"fixed prices": clear_price_taker,
              "re-cleared": partial(clear_market, stacks=stacks, history=prices)}
    strategies = {"all regulation": partial(all_in, product="Regulation"), **strategies}
    revenue, breaches = {}, {}
    for test, (start, end, clearing) in tests.items():
        _, window = split_window(prices, start, end)
        clear = clears[clearing]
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
