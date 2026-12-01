"""Market clearing: which of our bids clear, and at what prices.

There are two ways to clear our bids:
- clear_price_taker (M0): at fixed prices, which our bids don't move.
- clear_market (M1 and M3): by clearing the market again, from the competitors' offers and our bids,
  the way EMA's engine appears to (notebook 03). Our bids can move the prices.

Both return a clearing table, so everything after clearing (SOC, revenue) works the same for either.
It has one row per period: the four prices ({key}_price) and the MW we cleared of each product
({key}_mw; energy is + when discharging and - when charging).
"""

import numpy as np
import pandas as pd
from scipy.optimize import linprog

from src import battery, timing
from src import rules as rule_config
from src.bids import PRODUCTS

# $ per MW of a reserve requirement left unmet. These are the reserve price caps (notebook 01, section 3).
SHORTFALL_PENALTIES = {"Primary Reserve": 750.0, "Contingency Reserve": 1000.0, "Regulation": 1200.0}

# Ramp limit (RC383 D.19.1.1): the most a synthetic plant's energy can rise from one period to the next, as
# a share of its available MW. EMA's stacks don't include ramp rates. This share reproduces EMA's prices in
# every period from 1 Jul to 3 Oct (notebook 03, section 4).
RAMP_SHARE = 0.42
# How many periods before the first one clear_market clears, to find what each plant was running at. A plant
# back from an outage can run at up to 42 % of its available MW, then 84 %, then all of it, so we use two.
# From every possible start (1 Jul - 3 Oct), that gives EMA's prices in the first period.
WARM_UP_PERIODS = 2

BATTERY = "BESS"  # our battery's facility_id, next to the competitors' plants
_UNSET = object()


def clear_price_taker(bids, prices):
    """Clear `bids` at the fixed prices in `prices`. Returns the clearing table for its periods.

    A charge band (MW < 0) clears when its price is above the market price. A discharge band or a
    reserve band (MW > 0) clears when its price is below the market price (RC383 section 3.1.2).
    Bands clear whole, and a band priced exactly at the market price does not clear.
    """
    price_columns = [f"{key}_price" for key in PRODUCTS.values()]
    cleared = prices[["period_sgt"] + price_columns].reset_index(drop=True)

    # the market price each band faces
    market = prices.melt(id_vars="period_sgt", value_vars=price_columns,
                         var_name="price_column", value_name="market_price")
    bands = bids.assign(price_column=bids["product"].map(PRODUCTS) + "_price")
    bands = bands.merge(market, on=["period_sgt", "price_column"])
    clears = np.where(bands["mw"] < 0,
                      bands["price"] > bands["market_price"],
                      bands["price"] < bands["market_price"])

    return add_cleared_mw(cleared, bands[clears])


def add_cleared_mw(table, cleared_bands):
    """Add the MW we cleared of each product ({key}_mw) to `table`, which has one row per period.

    `cleared_bands` holds our cleared bands (period_sgt, product), each with the MW cleared (mw).
    """
    cleared_mw = (cleared_bands
                  .pivot_table(index="period_sgt", columns="product", values="mw", aggfunc="sum")
                  .reindex(index=table["period_sgt"], columns=list(PRODUCTS))
                  .fillna(0.0))
    for product, key in PRODUCTS.items():
        table[f"{key}_mw"] = cleared_mw[product].to_numpy()
    return table


def clear_market(bids, system, stacks, ramp_share=RAMP_SHARE, history=None,
                 battery_up_ramp_share=_UNSET, battery_down_ramp_share=_UNSET, rules=None):
    """Clear each period in `system` again, from its offers in `stacks` (load_stacks) and our `bids`.

    `system` has one row per period, for consecutive periods in time order: period_sgt, net_demand_mw
    and the three reserve requirements ({key}_requirement_mw), as in load_prices(). Any prices in it
    are ignored. It needs at least one period, and every period must have offers in `stacks`.
    Periods are cleared in order, because a plant's energy can rise by at most `ramp_share` x its
    available MW from one period to the next. ramp_share=None turns the limit off.
    Our battery's optional ramp limits default to `rules.battery_up_ramp_share` and
    `rules.battery_down_ramp_share` (both None by default; see src/rules.py).
    The first period's limit depends on the periods before it. They come from `history`, which has rows
    like those in `system` and can be all of load_prices(): the last WARM_UP_PERIODS periods before
    `system` are cleared first, then left out of the result. With none, the first period has no limit.
    That matches EMA's prices on 1 Jul, where its run seems to start (notebook 03).
    Returns the clearing table, plus the MW of each reserve requirement left unmet (unmet_{key}_mw,
    named as in load_prices()). An empty bid table gives the market without us.
    """
    periods = system
    if history is not None:
        before = history[history["period_sgt"] < system["period_sgt"].min()]
        periods = pd.concat([before.tail(WARM_UP_PERIODS), system])
    timing.check_consecutive(periods["period_sgt"])
    # our bids join the offers as one more facility
    offers = pd.concat([stacks, bids.assign(facility_id=BATTERY)], ignore_index=True).groupby("period_sgt")
    rows, our_bands = [], []
    last_energy = None  # each facility's energy MW in the period before
    for _, period in periods.iterrows():
        period_offers = offers.get_group(period["period_sgt"])
        requirements = {reserve: period[f"{PRODUCTS[reserve]}_requirement_mw"]
                        for reserve in SHORTFALL_PENALTIES}
        outcome, accepted = clear_period(period_offers, period["net_demand_mw"], requirements,
                                         last_energy, ramp_share,
                                         battery_up_ramp_share=battery_up_ramp_share,
                                         battery_down_ramp_share=battery_down_ramp_share,
                                         rules=rules)
        energy_bands = period_offers["product"] == "Energy"
        last_energy = accepted[energy_bands].groupby(period_offers.loc[energy_bands, "facility_id"]).sum()
        rows.append({"period_sgt": period["period_sgt"], **outcome})
        ours = period_offers["facility_id"] == BATTERY
        our_bands.append(period_offers[ours].assign(mw=accepted[ours].round(6)))  # drops solver noise
    cleared = pd.DataFrame(rows).tail(len(system)).reset_index(drop=True)  # without the warm-up periods
    return add_cleared_mw(cleared, pd.concat(our_bands))


def clear_period(offers, net_demand_mw, requirements, last_energy=None, ramp_share=RAMP_SHARE,
                 battery_up_ramp_share=_UNSET, battery_down_ramp_share=_UNSET, rules=None):
    """Clear one trading period: find the cheapest way to meet demand and the reserve requirements.

    `offers` holds the period's price bands (facility_id, product, price, mw, available_mw), and
    `requirements` the MW needed of each reserve product. `last_energy` (facility_id -> MW) is each
    facility's energy in the period before; it turns on the ramp limits (a missing facility was at 0 MW).
    Our battery (BATTERY) isn't one of the synthetic plants: its bids already fit within 100 MW
    (validate_bids), and its ramp limits are controlled separately by `battery_up_ramp_share` and
    `battery_down_ramp_share` (defaulting to src/rules.py). When enabled, RC383 D.19.1.1A/D.19.1.2A
    violation slacks keep the LP feasible even if bids cannot meet the ramp (e.g. stopping a deep charge).
    The linear program (notebook 01, section 1, plus the ramp limits):

        minimise    price x MW accepted, summed over all bands,
                    + penalty x MW left unmet, summed over the three reserves
                    + violation penalty x battery ramp excess (only when a battery ramp limit is on)
        subject to  energy accepted = net demand
                    reserve accepted + unmet >= requirement, for each reserve
                    energy + reserves accepted <= available MW, for each synthetic plant
                    energy accepted <= last_energy + ramp_share x available MW, for each synthetic plant
                    energy_BESS - excess_up   <= last_energy_BESS + up_share x 100 MW   (if enabled)
                    energy_BESS + excess_down >= last_energy_BESS - down_share x 100 MW (if enabled)
                    0 <= MW accepted <= the band's MW, and unmet / excess >= 0
                    (a charging band's MW is negative, so: the band's MW <= MW accepted <= 0)

    Each price is the shadow price of a rule in the first two lines: how much the total cost would
    rise with 1 MW more demand, or with 1 MW more of that reserve's requirement.
    Returns the prices and unmet MW (named as in load_prices()), and the MW accepted from each band
    (a Series indexed like `offers`).
    """
    active = rules or rule_config.DEFAULT
    if battery_up_ramp_share is _UNSET:
        battery_up_ramp_share = active.battery_up_ramp_share
    if battery_down_ramp_share is _UNSET:
        battery_down_ramp_share = active.battery_down_ramp_share

    reserves = list(SHORTFALL_PENALTIES)
    product = offers["product"].to_numpy()
    plant = offers["facility_id"].to_numpy()
    available = offers.groupby("facility_id")["available_mw"].first().drop(BATTERY, errors="ignore")
    plants = available.index  # every facility except our battery

    # Optional BESS ramp rows: (sign on energy_BESS, RHS limit) with a slack variable each (RC383 D.19.1.1A/2A)
    bess_ramp = []
    if last_energy is not None:
        bess_last = float(last_energy.get(BATTERY, 0.0))
        if battery_up_ramp_share is not None:
            bess_ramp.append((1.0, bess_last + battery_up_ramp_share * battery.POWER_MW))
        if battery_down_ramp_share is not None:
            bess_ramp.append((-1.0, -(bess_last - battery_down_ramp_share * battery.POWER_MW)))

    n_res, n_ramp = len(reserves), len(bess_ramp)
    n_slacks = n_res + n_ramp
    prices = offers["price"].to_numpy()
    ramp_penalty = max(10_000.0, float(np.max(np.abs(prices), initial=0.0)) * 2 + 1000.0)

    # Variables: MW accepted from each band, then unmet MW per reserve, then optional battery ramp slacks.
    cost = np.concatenate([offers["price"], list(SHORTFALL_PENALTIES.values()), [ramp_penalty] * n_ramp])
    energy = np.append(product == "Energy", np.zeros(n_slacks))
    # One row per reserve. linprog takes only "<=" rules, so "accepted + unmet >= requirement" is
    # written as "-(accepted + unmet) <= -requirement", and its shadow price comes out negated.
    rules_ub = [-np.hstack([[product == r for r in reserves], np.eye(n_res), np.zeros((n_res, n_ramp))])]
    limits = [[-requirements[reserve] for reserve in reserves]]
    if len(plants) > 0:
        no_slacks = np.zeros((len(plants), n_slacks))
        # One row per plant: all its bands, energy and reserves together, against its available MW.
        rules_ub.append(np.hstack([[plant == p for p in plants], no_slacks]))
        limits.append(available)
        if last_energy is not None and ramp_share is not None:
            # One row per plant: its energy bands only, against its ramp limit.
            rules_ub.append(np.hstack([[(plant == p) & (product == "Energy") for p in plants], no_slacks]))
            limits.append(last_energy.reindex(plants, fill_value=0.0) + ramp_share * available)
    if bess_ramp:
        bess_energy = (plant == BATTERY) & (product == "Energy")
        for k, (sign, limit) in enumerate(bess_ramp):
            slack = np.zeros(n_slacks)
            slack[n_res + k] = -1.0  # -excess <= limit  <=>  sign * energy_BESS - excess <= limit
            rules_ub.append(np.concatenate([sign * bess_energy, slack])[None, :])
            limits.append([limit])

    lp = linprog(cost,
                 A_eq=[energy], b_eq=[net_demand_mw],
                 A_ub=np.vstack(rules_ub), b_ub=np.concatenate(limits),
                 bounds=[(min(mw, 0), max(mw, 0)) for mw in offers["mw"]] + [(0, None)] * n_slacks,
                 method="highs")
    if not lp.success:
        raise RuntimeError(lp.message)

    unmet = lp.x[len(offers):len(offers) + n_res].round(6)  # rounding drops solver noise
    outcome = {"energy_price": lp.eqlin.marginals[0]}
    for i, reserve in enumerate(reserves):
        outcome[f"{PRODUCTS[reserve]}_price"] = -lp.ineqlin.marginals[i]  # the reserve rows come first
    for i, reserve in enumerate(reserves):
        outcome[f"unmet_{PRODUCTS[reserve]}_mw"] = unmet[i]
    return outcome, pd.Series(lp.x[:len(offers)], index=offers.index)
