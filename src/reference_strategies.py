"""Simple reference strategies for backtests. They size the opportunity; none is meant for submission.

A strategy is a function strategy(history, periods) -> bid table. `history` holds the prices known
before the bid window, and `periods` the start times of the periods to bid for. Any settings come
after those two arguments; fix them with functools.partial.

perfect_foresight is not a strategy: it reads the prices it is scored on, to give an upper bound.
"""

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

from src import battery, timing
from src.bids import PRODUCTS, bid_table

# Bid prices that always cleared in the training data, so a planned schedule is what actually happens:
# charge whenever the energy price is below $5,000 (far above any price seen, max ~$2,058), and
# discharge or hold reserve whenever the price is above $0.00 (every price seen is positive).
ALWAYS_CHARGE = 5000.00
ALWAYS_CLEAR = 0.00


def all_in(history, periods, product):
    """Offer all 100 MW as one reserve product at $0.00, every period."""
    return bid_table(periods, product, 1, ALWAYS_CLEAR, battery.POWER_MW)


def fixed_arbitrage(history, periods, hours=2, split="even"):
    """Each day, charge in the `hours` cheapest hours and discharge in the `hours` dearest, at full power.

    Cheapest and dearest use the average energy price of each trading period in `history`. The bids
    always clear, so the SOC plan below is what happens, provided EMA splits the round-trip loss the
    way `split` assumes. MW not used for energy go to regulation at $0.00.
    """
    average = history.groupby("period")["energy_price"].mean().sort_values()
    n = 2 * hours  # trading periods
    charge_periods, discharge_periods = set(average.index[:n]), set(average.index[-n:])

    soc, energy_mw = battery.SOC_START_MWH, []
    for period in timing.trading_period(periods):
        if period in charge_periods:
            mw = -battery.max_charge_mw(soc, split)
        elif period in discharge_periods:
            mw = battery.max_discharge_mw(soc, split)
        else:
            mw = 0.0
        mw, soc = battery.step(soc, mw, split)
        energy_mw.append(mw)
    energy_mw = np.array(energy_mw)

    return pd.concat([
        bid_table(periods, "Energy", 1, ALWAYS_CHARGE, np.minimum(energy_mw, 0)),
        bid_table(periods, "Energy", 6, ALWAYS_CLEAR, np.maximum(energy_mw, 0)),
        bid_table(periods, "Regulation", 1, ALWAYS_CLEAR, battery.POWER_MW - np.abs(energy_mw)),
    ], ignore_index=True)


def threshold_arbitrage(history, periods, mw=50.0):
    """Every period, offer to charge `mw` below the 25th percentile of past energy prices and to
    discharge `mw` above the 75th. Ignores SOC on purpose, to show what bidding blind does."""
    low, high = history["energy_price"].quantile([0.25, 0.75]).round(2)
    return pd.concat([
        bid_table(periods, "Energy", 1, low, -mw),
        bid_table(periods, "Energy", 6, high, mw),
    ], ignore_index=True)


def perfect_foresight(prices, split="even"):
    """Upper bound: the most revenue possible if every price in `prices` were known in advance.

    Not a strategy: it reads the prices it is scored on. It solves one linear program over all the
    periods, then turns the best schedule into bids that always clear, so evaluate() reproduces it.
    Holding reserve doesn't use SOC, so each period's reserve MW go to whichever reserve pays most.
    """
    n = len(prices)
    hours = battery.PERIOD_HOURS
    charge_eff, discharge_eff = battery.EFFICIENCY_SPLITS[split]
    energy_price = prices["energy_price"].to_numpy()
    reserve_prices = pd.DataFrame({product: prices[f"{key}_price"].to_numpy()
                                   for product, key in PRODUCTS.items() if product != "Energy"})

    # Variables, n of each: charge MW, discharge MW, reserve MW, SOC at the end of the period (MWh).
    # Revenue = 0.5 h x (energy price x (discharge - charge) + best reserve price x reserve).
    revenue = hours * np.concatenate([-energy_price, energy_price, reserve_prices.max(axis=1).to_numpy(),
                                      np.zeros(n)])
    eye, zeros = sparse.identity(n), sparse.csr_matrix((n, n))
    # charge + discharge + reserve <= 100 MW, every period
    power = sparse.hstack([eye, eye, eye, zeros])
    # SOC[t] - SOC[t-1] = 0.5 h x (charge_eff x charge - discharge / discharge_eff), with SOC[-1] = start
    soc_balance = sparse.hstack([-hours * charge_eff * eye, hours / discharge_eff * eye, zeros,
                                 eye - sparse.eye(n, k=-1)])
    soc_start = np.zeros(n)
    soc_start[0] = battery.SOC_START_MWH
    bounds = [(0, battery.POWER_MW)] * (3 * n) + [(battery.SOC_MIN_MWH, battery.SOC_MAX_MWH)] * n

    # linprog minimises, so minimise minus the revenue
    lp = linprog(-revenue, A_ub=power, b_ub=np.full(n, battery.POWER_MW),
                 A_eq=soc_balance, b_eq=soc_start, bounds=bounds, method="highs")
    if not lp.success:
        raise RuntimeError(lp.message)
    charge, discharge, reserve, _ = np.split(lp.x.round(6), 4)  # rounding drops solver noise

    periods = prices["period_sgt"]
    return pd.concat([
        bid_table(periods, "Energy", 1, ALWAYS_CHARGE, -charge),
        bid_table(periods, "Energy", 6, ALWAYS_CLEAR, discharge),
        bid_table(periods, reserve_prices.idxmax(axis=1).to_numpy(), 1, ALWAYS_CLEAR, reserve),
    ], ignore_index=True)
