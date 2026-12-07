"""The standard tests every strategy is scored on, so that all our strategies are compared the same way.

Each strategy notebook in notebooks/strategies/ shows this table, and the README there collects them.
"""

from functools import partial

import pandas as pd

from src.backtest import backtest, compare, evaluate, split_window
from src.clearing import clear_market
from src.reference_strategies import all_in, perfect_foresight

# Each test scores a strategy's bids over a window, after it has seen the prices published by gate closure for the
# window's first period (FAQ 17), the way EMA scores them: by clearing the market again with our bids in it (FAQ 3),
# within EMA's limits.
# - 1 Sep - 3 Oct: strategies see Jul-Aug. The window ends on 3 Oct, the last day of the training offer stacks:
#   the later ones, in EMA's test file, are kept for November.
# - November, the month EMA scores: strategies see Jul-Oct. EMA keeps November's outcomes, so its market is
#   projected (project_market() in src/projection.py).
TESTS = {  # name: (the window's first day, the day after its last)
    "1 Sep - 3 Oct": ("2026-09-01", "2026-10-04"),
    "November (projected)": ("2026-11-01", "2026-12-01"),
}


def scorecard(strategies, prices, stacks, tests=TESTS, rules=None):
    """Total revenue ($) of each strategy in each of `tests`, with two reference rows for scale.

    `strategies` is {name: strategy}, each with its own settings (functools.partial), including the rules it plans
    with. `prices` and `stacks` are EMA's, with November's market projected (project_market()). In each test, a
    strategy sees the prices published by gate closure for the window's first period (split_window), and its bids
    are scored over the window by clearing the market again with them, from `stacks`.
    `rules` are those EMA scores with (src/rules.py; ours by default). Perfect foresight also plans with them.
    The tests cover different days: compare strategies within a column.
    The reference rows are all regulation (100 MW at $0.00), and perfect foresight, which plans with the
    window's prices. It isn't an upper bound here: its bids move the prices it planned with.
    The last column is the most SOC breach periods in any one test (see `summarise`).
    """
    clear = partial(clear_market, stacks=stacks, history=prices)
    strategies = {"all regulation": partial(all_in, product="Regulation"), **strategies}
    revenue, breaches = {}, {}
    for test, (start, end) in tests.items():
        _, window = split_window(prices, start, end)
        results = {name: backtest(strategy, prices, start, end, clear, rules) for name, strategy in strategies.items()}
        # perfect foresight isn't a strategy: it plans with the prices it is scored on
        results["perfect foresight"] = evaluate(perfect_foresight(window, rules=rules), window, clear, rules)
        totals = compare(results)
        revenue[test] = totals["total revenue"]
        breaches[test] = totals["SOC breach periods"]
    table = pd.DataFrame(revenue)
    table["most SOC breach periods in a test"] = pd.DataFrame(breaches).max(axis=1)
    return table
