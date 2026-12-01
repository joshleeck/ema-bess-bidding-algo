"""Plan when to charge, when to discharge and which reserves to hold, and turn a plan into bids.

A schedule is a table with one row per period: the MW of each product, in columns named as in the clearing
table ({key}_mw; energy is + when discharging and - when charging).
- best_schedule: prices -> the best schedule.
- schedule_bids: a schedule -> a bid table that always clears.

Where the prices come from is up to the caller: the actual prices (perfect_foresight) or a forecast
(our strategy in bidding.py).
"""

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

from src import battery
from src.bids import PRICE_LIMITS, RESERVE_DECIMALS, RESERVES, bid_table

# Bid prices that always cleared in the training data, so a planned schedule is what actually happens:
# charge whenever the energy price is below $4,500 (far above any price seen, max ~$2,058), and
# discharge or hold reserve whenever the price is above $0.00 (every price seen is positive).
# If the market is cleared again with our bids (clear_market), and the plants can't cover both demand and
# our charging, our charging bid sets the energy price. So would any price that always clears. What
# protects us is not charging when tight (average_day_plan).
ALWAYS_CHARGE = min(4500.00, PRICE_LIMITS["Energy"])  # lower if the limit is lower, but never higher
ALWAYS_CLEAR = 0.00


def best_schedule(prices, split="even", headroom=battery.RESERVE_HEADROOM, energy_mw=None):
    """The schedule that would earn the most if `prices` turned out to be the actual prices.

    It solves one linear program over all the periods. With `headroom`, SOC can back all the reserves
    (battery.reserve_limits). If `energy_mw` is given, the energy is fixed and only the reserves are chosen.
    """
    n = len(prices)
    hours = battery.PERIOD_HOURS
    charge_eff, discharge_eff = battery.EFFICIENCY_SPLITS[split]
    energy_price = prices["energy_price"].to_numpy()
    reserve_prices = [prices[f"{key}_price"].to_numpy() for key in RESERVES.values()]

    # Variables, n of each: charge MW, discharge MW, the MW of each of the three reserves (in the order of
    # RESERVES), and SOC at the end of the period (MWh).
    # Revenue = 0.5 h x (energy price x (discharge - charge) + each reserve's price x its MW).
    revenue = hours * np.concatenate([-energy_price, energy_price, *reserve_prices, np.zeros(n)])
    eye, zeros = sparse.identity(n), sparse.csr_matrix((n, n))
    previous = sparse.eye(n, k=-1)  # picks SOC[t-1]; before the first period, SOC is soc_start
    soc_start = np.zeros(n)
    soc_start[0] = battery.SOC_START_MWH
    # charge + discharge + reserves <= 100 MW, every period
    rules = [sparse.hstack([eye, eye, eye, eye, eye, zeros])]
    limits = [np.full(n, battery.POWER_MW)]
    if headroom:
        # MWh the reserves need - start x SOC[t-1] - end x SOC[t] <= constant, every period
        for mwh_per_mw, start, end, constant in battery.reserve_limits(split):
            rules.append(sparse.hstack([zeros, zeros, *[mwh * eye for mwh in mwh_per_mw],
                                        -start * previous - end * eye]))
            limits.append(start * soc_start + constant)
    # SOC[t] - SOC[t-1] = 0.5 h x (charge_eff x charge - discharge / discharge_eff)
    soc_balance = sparse.hstack([-hours * charge_eff * eye, hours / discharge_eff * eye,
                                 zeros, zeros, zeros, eye - previous])
    bounds = [(0, battery.POWER_MW)] * (5 * n) + [(battery.SOC_MIN_MWH, battery.SOC_MAX_MWH)] * n
    if energy_mw is not None:  # each charge and discharge can only be what's given
        given = np.concatenate([-np.minimum(energy_mw, 0), np.maximum(energy_mw, 0)])
        bounds[:2 * n] = zip(given, given)

    # linprog minimises, so minimise minus the revenue
    lp = linprog(-revenue, A_ub=sparse.vstack(rules), b_ub=np.concatenate(limits),
                 A_eq=soc_balance, b_eq=soc_start, bounds=bounds, method="highs")
    if not lp.success:
        raise RuntimeError(lp.message)
    charge, discharge, *reserves, _ = np.split(lp.x.round(6), 6)  # rounding drops solver noise
    # When energy prices are far enough below $0, the LP can charge and discharge at once, to waste energy
    # (without `headroom`, about -12 x the best reserve price). The market doesn't allow that (RC383 3.1.2b),
    # and the net MW wouldn't match the planned SOC. Every price seen is positive, so just stop.
    if (np.minimum(charge, discharge) > 0).any():
        raise ValueError("the best schedule charges and discharges in the same period")
    schedule = {"energy_mw": discharge - charge if energy_mw is None else energy_mw}
    for key, mw in zip(RESERVES.values(), reserves):
        schedule[f"{key}_mw"] = mw
    return pd.DataFrame(schedule)


def schedule_bids(periods, schedule):
    """Bids that always clear, offering each product's MW in `schedule`.

    Reserve products without a column aren't offered. Reserve MW are rounded down to RESERVE_DECIMALS, which
    keeps them within the SOC and power limits.
    """
    energy_mw = schedule["energy_mw"].to_numpy()
    bids = [bid_table(periods, "Energy", 1, ALWAYS_CHARGE, np.minimum(energy_mw, 0)),
            bid_table(periods, "Energy", 6, ALWAYS_CLEAR, np.maximum(energy_mw, 0))]
    scale = 10**RESERVE_DECIMALS
    for product, key in RESERVES.items():
        if f"{key}_mw" in schedule:
            # 1e-6 so that solver noise, such as 22.9999999 for 23, isn't rounded down to 22.9
            mw = np.floor(schedule[f"{key}_mw"].to_numpy() * scale + 1e-6) / scale
            bids.append(bid_table(periods, product, 1, ALWAYS_CLEAR, mw))
    return pd.concat(bids, ignore_index=True)
