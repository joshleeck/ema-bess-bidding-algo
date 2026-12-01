"""Plan when to charge and discharge, and turn a plan into bids.

- best_schedule: prices -> the best energy MW for each period.
- schedule_bids: energy MW for each period -> a bid table that always clears.

Where the prices come from is up to the caller: the actual prices (perfect_foresight) or a forecast
(our strategy in bidding.py).
"""

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

from src import battery
from src.bids import PRICE_LIMITS, PRODUCTS, bid_table

# Bid prices that always cleared in the training data, so a planned schedule is what actually happens:
# charge whenever the energy price is below $4,500 (far above any price seen, max ~$2,058), and
# discharge or hold reserve whenever the price is above $0.00 (every price seen is positive).
# If the market is cleared again with our bids (clear_market), and the plants can't cover both demand and
# our charging, our charging bid sets the energy price. So would any price that always clears. What
# protects us is not charging when tight (average_day_plan).
ALWAYS_CHARGE = min(4500.00, PRICE_LIMITS["Energy"])  # lower if the limit is lower, but never higher
ALWAYS_CLEAR = 0.00


def best_schedule(prices, split="even"):
    """The schedule that would earn the most if `prices` turned out to be the actual prices.

    Returns the energy MW for each period (+ discharge, - charge), and the reserve product to offer the
    rest of the 100 MW in. It solves one linear program over all the periods. Holding reserve doesn't
    use SOC, so each period's reserve MW go to whichever reserve pays most.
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
    charge, discharge, _, _ = np.split(lp.x.round(6), 4)  # rounding drops solver noise
    # When energy prices are far enough below $0 (about -12 x the best reserve price), the LP can charge and
    # discharge at once, to waste energy. The market doesn't allow that (RC383 3.1.2b), and the net MW
    # wouldn't match the planned SOC. Every price seen is positive, so just stop.
    if (np.minimum(charge, discharge) > 0).any():
        raise ValueError("the best schedule charges and discharges in the same period")
    return discharge - charge, reserve_prices.idxmax(axis=1).to_numpy()


def schedule_bids(periods, energy_mw, reserve="Regulation"):
    """Bids that always clear: `energy_mw` in each period, and the rest of the 100 MW as `reserve`.

    Energy MW are + to discharge and - to charge. `reserve` is one product for every period, or an
    array with one per period.
    """
    return pd.concat([
        bid_table(periods, "Energy", 1, ALWAYS_CHARGE, np.minimum(energy_mw, 0)),
        bid_table(periods, "Energy", 6, ALWAYS_CLEAR, np.maximum(energy_mw, 0)),
        bid_table(periods, reserve, 1, ALWAYS_CLEAR, battery.POWER_MW - np.abs(energy_mw)),
    ], ignore_index=True)
