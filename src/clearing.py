"""Market clearing.

- clear_price_taker (M0): our bids clear against historical prices and don't move them.
- clear_market (M1): re-runs the market from the competitors' offer stacks, the way EMA's engine
  appears to (notebook 03). A later milestone adds our bids to it. It will then also return the MW
  our bids cleared, like clear_price_taker, so everything downstream (SOC, revenue) stays unchanged.
"""

import numpy as np
import pandas as pd
from scipy.optimize import linprog

from src import timing
from src.bids import PRODUCTS

# $ per MW of a reserve requirement left unmet. These are the reserve price caps (notebook 01, section 3).
SHORTFALL_PENALTIES = {"Primary Reserve": 750.0, "Contingency Reserve": 1000.0, "Regulation": 1200.0}

# Ramp limit (RC383 D.19.1.1): the most a plant's energy can rise from one period to the next, as a share
# of its available MW. EMA's stacks don't include ramp rates. This share reproduces EMA's prices in every
# period from 1 Jul to 3 Oct (notebook 03, section 4).
RAMP_SHARE = 0.42


def clear_price_taker(bids, prices):
    """Clear `bids` against the fixed prices in `prices`.

    Returns one row per period in `prices`, with its four prices ({product}_price) and the MW
    cleared for each product ({product}_mw; energy is + when discharging and - when charging).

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

    cleared_mw = (bands[clears]
                  .pivot_table(index="period_sgt", columns="product", values="mw", aggfunc="sum")
                  .reindex(index=cleared["period_sgt"], columns=list(PRODUCTS))
                  .fillna(0.0))
    for product, key in PRODUCTS.items():
        cleared[f"{key}_mw"] = cleared_mw[product].to_numpy()
    return cleared


def clear_market(stacks, system, ramp_share=RAMP_SHARE):
    """Clear each period in `system` using its offers in `stacks` (load_stacks), and price the outcome.

    `system` has one row per period, for consecutive periods in time order: period_sgt, net_demand_mw
    and the three reserve requirements ({key}_requirement_mw), as in load_prices(). Every period in it
    must have offers in `stacks`.
    Periods are cleared in order, because a plant's energy can rise by at most `ramp_share` x its
    available MW from one period to the next. The first period has no ramp limit, and
    ramp_share=None turns the limit off.
    Returns one row per period with the four prices ({key}_price) and the MW of each reserve
    requirement left unmet (unmet_{key}_mw), named as in load_prices().
    """
    if (system["period_sgt"].diff().iloc[1:] != timing.PERIOD_LENGTH).any():
        raise ValueError("system must hold consecutive periods, in time order")
    offers = stacks.groupby("period_sgt")
    rows = []
    last_energy = None  # each plant's energy MW in the period before
    for _, period in system.iterrows():
        period_offers = offers.get_group(period["period_sgt"])
        requirements = {reserve: period[f"{PRODUCTS[reserve]}_requirement_mw"]
                        for reserve in SHORTFALL_PENALTIES}
        outcome, accepted = clear_period(period_offers, period["net_demand_mw"], requirements,
                                         last_energy, ramp_share)
        energy_bands = period_offers["product"] == "Energy"
        last_energy = accepted[energy_bands].groupby(period_offers.loc[energy_bands, "facility_id"]).sum()
        rows.append({"period_sgt": period["period_sgt"], **outcome})
    return pd.DataFrame(rows)


def clear_period(offers, net_demand_mw, requirements, last_energy=None, ramp_share=RAMP_SHARE):
    """Clear one trading period: find the cheapest way to meet demand and the reserve requirements.

    `offers` holds the period's price bands (facility_id, product, price, mw, available_mw), and
    `requirements` the MW needed of each reserve product. `last_energy` (facility_id -> MW) is each
    plant's energy in the period before; it turns on the ramp limit (a plant missing from it was at
    0 MW). The linear program (notebook 01, section 1, plus the ramp limit):

        minimise    price x MW accepted, summed over all bands,
                    + penalty x MW left unmet, summed over the three reserves
        subject to  energy accepted = net demand
                    reserve accepted + unmet >= requirement, for each reserve
                    energy + reserves accepted <= available MW, for each plant
                    energy accepted <= last_energy + ramp_share x available MW, for each plant
                    0 <= MW accepted <= the band's MW, and unmet >= 0

    Each price is the shadow price of a rule in the first two lines: how much the total cost would
    rise with 1 MW more demand, or with 1 MW more of that reserve's requirement.
    Returns the prices and unmet MW (named as in load_prices()), and the MW accepted from each band
    (a Series indexed like `offers`).
    """
    reserves = list(SHORTFALL_PENALTIES)
    product = offers["product"].to_numpy()
    plant = offers["facility_id"].to_numpy()
    plants = np.unique(plant)
    available = offers.groupby("facility_id")["available_mw"].first().loc[plants]
    no_unmet = np.zeros((len(plants), len(reserves)))  # plant rows don't involve the unmet MW

    # Variables: MW accepted from each band, then MW left unmet for each reserve. Each rule is a row
    # of coefficients on them: 1 where a variable counts towards the rule, 0 elsewhere.
    cost = np.concatenate([offers["price"], list(SHORTFALL_PENALTIES.values())])
    energy = np.append(product == "Energy", np.zeros(len(reserves)))
    # One row per reserve. linprog takes only "<=" rules, so "accepted + unmet >= requirement" is
    # written as "-(accepted + unmet) <= -requirement", and its shadow price comes out negated.
    rules = [-np.hstack([[product == reserve for reserve in reserves], np.eye(len(reserves))])]
    limits = [[-requirements[reserve] for reserve in reserves]]
    # One row per plant: all its bands, energy and reserves together, against its available MW.
    rules.append(np.hstack([[plant == p for p in plants], no_unmet]))
    limits.append(available)
    if last_energy is not None and ramp_share is not None:
        # One row per plant: its energy bands only, against its ramp limit.
        rules.append(np.hstack([[(plant == p) & (product == "Energy") for p in plants], no_unmet]))
        limits.append(last_energy.reindex(plants, fill_value=0.0) + ramp_share * available)

    lp = linprog(cost,
                 A_eq=[energy], b_eq=[net_demand_mw],
                 A_ub=np.vstack(rules), b_ub=np.concatenate(limits),
                 bounds=[(0, mw) for mw in offers["mw"]] + [(0, None)] * len(reserves),
                 method="highs")
    if not lp.success:
        raise RuntimeError(lp.message)

    unmet = lp.x[len(offers):].round(6)  # rounding drops solver noise
    outcome = {"energy_price": lp.eqlin.marginals[0]}
    for i, reserve in enumerate(reserves):
        outcome[f"{PRODUCTS[reserve]}_price"] = -lp.ineqlin.marginals[i]  # the reserve rows come first
    for i, reserve in enumerate(reserves):
        outcome[f"unmet_{PRODUCTS[reserve]}_mw"] = unmet[i]
    return outcome, pd.Series(lp.x[:len(offers)], index=offers.index)
