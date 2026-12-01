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
from src import rules as rule_config
from src.bids import RESERVES, bid_table

# Bid prices that always cleared in the training data, so a planned schedule is what actually happens:
# charge whenever the energy price is below $4,500 (far above any price seen, max ~$2,058), and
# discharge or hold reserve whenever the price is above $0.00 (every price seen is positive).
# If the market is cleared again with our bids (clear_market), and the plants can't cover both demand and
# our charging, our charging bid sets the energy price. So would any price that always clears. What
# protects us is not charging when tight (average_day_plan).
DEFAULT_CHARGE_PRICE = 4500.00
ALWAYS_CLEAR = 0.00
_UNSET = object()


def always_charge_price(rules=None):
    """Charging bid price that always clears while staying within the active Energy price limit."""
    active = rules or rule_config.DEFAULT
    return min(DEFAULT_CHARGE_PRICE, active.price_limits["Energy"])


ALWAYS_CHARGE = always_charge_price()


def best_schedule(prices, split=None, headroom=None, energy_mw=None, rules=None,
                  up_ramp_share=_UNSET, down_ramp_share=_UNSET):
    """The schedule that would earn the most if `prices` turned out to be the actual prices.

    It solves one linear program over all the periods. With `headroom`, SOC can back all the reserves
    (battery.reserve_limits). With `up_ramp_share` / `down_ramp_share`, energy changes from one period
    to the next (starting from 0 MW before period 0) stay within those shares of rated power.
    If `energy_mw` is given, the energy is fixed and only the reserves are chosen.
    """
    active = rules or rule_config.DEFAULT
    split = active.evaluation_split if split is None else split
    headroom = active.reserve_headroom if headroom is None else headroom
    up_ramp_share = active.battery_up_ramp_share if up_ramp_share is _UNSET else up_ramp_share
    down_ramp_share = active.battery_down_ramp_share if down_ramp_share is _UNSET else down_ramp_share

    n = len(prices)
    if n == 0:
        raise ValueError("needs at least one period")
    hours = battery.PERIOD_HOURS
    charge_eff, discharge_eff = battery.EFFICIENCY_SPLITS[split]
    energy_price = prices["energy_price"].to_numpy()
    reserve_prices = [prices[f"{key}_price"].to_numpy() for key in RESERVES.values()]

    # Variables, n of each: charge MW, discharge MW, the MW of each of the three reserves (in the order of
    # RESERVES), and SOC at the end of the period (MWh).
    # Revenue = 0.5 h x (energy price x (discharge - charge) + each reserve's price x its MW).
    revenue = hours * np.concatenate([-energy_price, energy_price, *reserve_prices, np.zeros(n)])
    eye, zeros = sparse.identity(n), sparse.csr_matrix((n, n))
    previous = sparse.eye(n, k=-1)  # picks value[t-1]; before period 0, SOC is soc_start and energy is 0
    step_diff = eye - previous
    soc_start = np.zeros(n)
    soc_start[0] = battery.SOC_START_MWH
    # charge + discharge + reserves <= 100 MW, every period
    constraints = [sparse.hstack([eye, eye, eye, eye, eye, zeros])]
    limits = [np.full(n, battery.POWER_MW)]
    if headroom:
        # MWh the reserves need - start x SOC[t-1] - end x SOC[t] <= constant, every period
        for mwh_per_mw, start, end, constant in battery.reserve_limits(split):
            constraints.append(sparse.hstack([zeros, zeros, *[mwh * eye for mwh in mwh_per_mw],
                                              -start * previous - end * eye]))
            limits.append(start * soc_start + constant)
    if energy_mw is None and up_ramp_share is not None:
        # (discharge[t] - charge[t]) - (discharge[t-1] - charge[t-1]) <= up_ramp_share x 100 MW
        constraints.append(sparse.hstack([-step_diff, step_diff, zeros, zeros, zeros, zeros]))
        limits.append(np.full(n, up_ramp_share * battery.POWER_MW))
    if energy_mw is None and down_ramp_share is not None:
        # (discharge[t-1] - charge[t-1]) - (discharge[t] - charge[t]) <= down_ramp_share x 100 MW
        constraints.append(sparse.hstack([step_diff, -step_diff, zeros, zeros, zeros, zeros]))
        limits.append(np.full(n, down_ramp_share * battery.POWER_MW))
    # SOC[t] - SOC[t-1] = 0.5 h x (charge_eff x charge - discharge / discharge_eff)
    soc_balance = sparse.hstack([-hours * charge_eff * eye, hours / discharge_eff * eye,
                                 zeros, zeros, zeros, step_diff])
    bounds = [(0, battery.POWER_MW)] * (5 * n) + [(battery.SOC_MIN_MWH, battery.SOC_MAX_MWH)] * n
    if energy_mw is not None:  # each charge and discharge can only be what's given
        given = np.concatenate([-np.minimum(energy_mw, 0), np.maximum(energy_mw, 0)])
        bounds[:2 * n] = zip(given, given)

    # linprog minimises, so minimise minus the revenue
    lp = linprog(-revenue, A_ub=sparse.vstack(constraints), b_ub=np.concatenate(limits),
                 A_eq=soc_balance, b_eq=soc_start, bounds=bounds, method="highs")
    if not lp.success:
        raise RuntimeError(lp.message)
    # Drop tiny solver noise without rounding values up (rounding up can push product sums past 100 MW).
    x = np.where(np.abs(lp.x) < 1e-9, 0.0, lp.x)
    charge, discharge, *reserves, _ = np.split(x, 6)
    # When energy prices are far enough below $0, the LP can charge and discharge at once, to waste energy
    # (without `headroom`, about -12 x the best reserve price). The market doesn't allow that (RC383 3.1.2b),
    # and the net MW wouldn't match the planned SOC. Every price seen is positive, so just stop.
    if (np.minimum(charge, discharge) > 1e-6).any():
        raise ValueError("the best schedule charges and discharges in the same period")
    schedule = {"energy_mw": discharge - charge if energy_mw is None else np.asarray(energy_mw, dtype=float)}
    for key, mw in zip(RESERVES.values(), reserves):
        schedule[f"{key}_mw"] = mw
    return pd.DataFrame(schedule)


def schedule_bids(periods, schedule, rules=None, reserve_decimals=_UNSET):
    """Bids that always clear, offering each product's MW in `schedule`.

    Reserve products without a column aren't offered. Reserve MW are rounded down to
    `rules.reserve_decimals` (unless None), which keeps them within the SOC and power limits.
    Energy discharging uses band 6 under RC383 band numbering, or band 1 when toggled off.
    """
    active = rules or rule_config.DEFAULT
    decimals = active.reserve_decimals if reserve_decimals is _UNSET else reserve_decimals
    energy_mw = schedule["energy_mw"].to_numpy()
    energy_mw = np.where(np.abs(energy_mw) < 1e-9, 0.0, energy_mw)
    bids = [
        bid_table(periods, "Energy", 1, always_charge_price(active), np.minimum(energy_mw, 0)),
        bid_table(periods, "Energy", active.discharge_band(), ALWAYS_CLEAR, np.maximum(energy_mw, 0)),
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
