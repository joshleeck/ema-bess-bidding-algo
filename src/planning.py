"""Plan when to charge, when to discharge and which reserves to hold, and turn a plan into bids.

A schedule is a table with one row per period: the MW of each product, in columns named as in the clearing
table ({key}_mw; energy is + when discharging and - when charging).
- best_schedule: prices -> the best schedule.
- schedule_bids: a schedule -> a bid table that always clears.

The strategy supplies historical time-of-day median prices from `src/bidding.py`.
"""

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

from src import battery
from src import rules as rule_config
from src.bids import MAX_PRICE, MIN_PRICE, RESERVES, bid_table

# Charge at the highest permitted price and offer discharging and reserves at $0.00 (unless in anticipation of
# shortage), so the planned quantities clear under the strategy's price assumptions.
ALWAYS_CHARGE, ALWAYS_CLEAR = MAX_PRICE, MIN_PRICE
_UNSET = object()


def best_schedule(prices, energy_mw=None):
    """The schedule that would earn the most if `prices` turned out to be the actual prices.

    It solves one linear program over all the periods, within EMA's limits: energy (charging counts as negative)
    and reserves within 100 MW, and SOC behind all the reserves (battery.reserve_limits). If `energy_mw` is
    given, the energy is fixed and only the reserves are chosen. SOC starts at battery.SOC_START_MWH.
    """
    n = len(prices)
    if n == 0:
        raise ValueError("needs at least one period")
    hours = battery.PERIOD_HOURS
    charge_eff, discharge_eff = battery.CHARGE_EFFICIENCY, battery.DISCHARGE_EFFICIENCY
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
    # discharge - charge + reserves <= 100 MW, every period (FAQ 11-12)
    constraints = [sparse.hstack([-eye, eye, eye, eye, eye, zeros])]
    limits = [np.full(n, battery.POWER_MW)]
    # MWh the reserves need - start x SOC[t-1] - end x SOC[t] <= constant, every period
    for mwh_per_mw, start, end, constant in battery.reserve_limits():
        constraints.append(sparse.hstack([zeros, zeros, *[mwh * eye for mwh in mwh_per_mw],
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
    lp = linprog(-revenue, A_ub=sparse.vstack(constraints), b_ub=np.concatenate(limits),
                 A_eq=soc_balance, b_eq=soc_start, bounds=bounds, method="highs")
    if not lp.success:
        raise RuntimeError(lp.message)
    # Energy is rounded to 6 decimals, so our bids don't depend on the solver's last digits (EMA must be
    # able to reproduce them exactly). Reserves are only cleared of solver noise: schedule_bids rounds them
    # down to `reserve_decimals`, which keeps the total within 100 MW.
    x = np.where(np.abs(lp.x) < 1e-9, 0.0, lp.x)
    charge, discharge, *reserves, _ = np.split(x, 6)
    charge, discharge = charge.round(6), discharge.round(6)
    # The LP can charge and discharge at once. That wastes energy, but buys more of it without raising SOC, and
    # makes room for more reserve (charging counts as negative). It pays only if the energy price is below $0, or
    # a reserve pays more than energy. The market doesn't allow it (FAQ 12), and the net MW wouldn't match the
    # planned SOC, so need to catch this.
    if (np.minimum(charge, discharge) > 1e-6).any():
        raise ValueError("the best schedule charges and discharges in the same period")
    schedule = {"energy_mw": discharge - charge if energy_mw is None else np.asarray(energy_mw, dtype=float)}
    for key, mw in zip(RESERVES.values(), reserves):
        schedule[f"{key}_mw"] = mw
    return pd.DataFrame(schedule)


def schedule_bids(periods, schedule, rules=None, reserve_decimals=_UNSET):
    """Bids that always clear, offering each product's MW in `schedule`, each in band 1.

    Reserve products without a column aren't offered. Reserve MW are rounded down to
    `rules.reserve_decimals` (unless None), which keeps them within the SOC and power limits.
    """
    active = rules or rule_config.DEFAULT
    decimals = active.reserve_decimals if reserve_decimals is _UNSET else reserve_decimals
    energy_mw = schedule["energy_mw"].to_numpy()
    energy_mw = np.where(np.abs(energy_mw) < 1e-9, 0.0, energy_mw)
    bids = [  # a period either charges or discharges, so it has at most one energy band
        bid_table(periods, "Energy", 1, ALWAYS_CHARGE, np.minimum(energy_mw, 0)),
        bid_table(periods, "Energy", 1, ALWAYS_CLEAR, np.maximum(energy_mw, 0)),
    ]
    for product, key in RESERVES.items():
        if f"{key}_mw" in schedule:
            mw = schedule[f"{key}_mw"].to_numpy()
            if decimals is not None:
                scale = 10**decimals
                # 1e-6 so that solver noise, such as 22.9999999 for 23, isn't rounded down to 22.9
                mw = np.floor(mw * scale + 1e-6) / scale
            else:
                mw = np.where(mw < 1e-9, 0.0, mw)
            bids.append(bid_table(periods, product, 1, ALWAYS_CLEAR, mw))
    return pd.concat(bids, ignore_index=True)
