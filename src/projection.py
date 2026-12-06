"""Project the market for periods that have no offer stacks or outcomes (November), so that bids can be scored
there: at the projected market's prices, or by clearing the market again with them (clear_market).

EMA keeps November's outcomes to score us, and its offer stacks end on 2 Nov. Clearing a period needs four
inputs. EMA's synthetic data follows simple rules for each of them (notebook 06):
1. The plants' offers (project_stacks). Each plant offers a fixed share of its available MW in each band, at
   its own price for that band, plus a markup that every plant adds, plus noise. The markup rises with
   utilisation: EMA's forecast of net demand (forecast_net_demand) over the plants' total available MW.
2. Each plant's available MW (plants_available). The forecasts give the total MW out in every period
   (known_outage_mw in src/outages.py). Which plants are out is guessed.
3. Net demand (project_system): each period's latest load forecast, issued 30 minutes before it, less the
   solar we expect (expected_net_demand).
4. The reserve requirements (reserve_requirements): fixed, except that contingency rises every 19 days.
project_market() puts them together, and clears the projected market without our bids for its prices.

This is for scoring only: it uses forecasts issued after gate closure in place of the actual outcome, so bids
must never use it. The one exception is reserve_requirements, which needs only the time: the requirements
follow a clock that Jul-Aug already shows, so bids may use it (price_for_shortages in src/bidding.py).
"""

import itertools

import numpy as np
import pandas as pd

from src import timing
from src.bids import PRODUCTS, no_bids
from src.clearing import clear_market
from src.data_loading import expected_net_demand, forecast_net_demand
from src.outages import TOLERANCE, known_outage_mw, plant_capacities, plant_periods

# 1. Offers. Every plant adds the same markup to its own price in each band: a flat markup, plus a slope
# ($/MWh per unit of utilisation) above KINK. Found in EMA's training offers, 1 Jul - 3 Oct, and checked on
# October's (notebook 06, sections 1 and 5).
KINK = 0.67
MARKUPS = {  # (product, band): (flat markup, slope)
    ("Energy", 1): (0.0, 0.0),
    ("Energy", 2): (12.0, 104.17),
    ("Energy", 3): (38.0, 416.67),
    ("Energy", 4): (105.0, 937.50),
    ("Energy", 5): (250.0, 1666.67),
    ("Primary Reserve", 1): (0.0, 12.50),
    ("Contingency Reserve", 1): (0.0, 43.75),
    ("Regulation", 1): (0.0, 68.75),
}
# Standard deviation of the random noise on each price ($/MWh). Each plant gets one draw per product and
# period, so its 5 energy bands move together.
NOISE_SD = {"Energy": 2.0, "Primary Reserve": 0.25, "Contingency Reserve": 0.25, "Regulation": 0.25}

# 2. Outages. A forced or planned outage takes out two plants at once. A derated plant keeps part of its
# capacity: 60-84 % of it in the training data, and 57 % once in October.
DERATED_SHARE = (0.55, 0.85)

# 4. Reserve requirements (MW). Contingency rises to EVENT_CONTINGENCY for 36 hours from 00:00 every 19 days.
REQUIREMENTS = {"Primary Reserve": 110.0, "Contingency Reserve": 480.0, "Regulation": 105.0}
EVENT_CONTINGENCY = 550.0
FIRST_EVENT = pd.Timestamp("2026-07-09", tz=timing.TZ)
EVENT_EVERY = pd.Timedelta(days=19)
EVENT_LENGTH = pd.Timedelta(hours=36)


def project_market(prices, stacks, forecasts, seed=0):
    """EMA's data with the market projected over the periods of `forecasts` after `prices` ends (November).

    `prices` is load_prices(), `stacks` EMA's offers (load_stacks(ALL_STACKS)) and `forecasts`
    load_forecasts(cutoff=pd.Timedelta(0)). Returns (prices, stacks) with the projected periods added. To
    `prices`: their net demand and requirements (project_system), and the prices and unmet MW of the projected
    market cleared without our bids. To `stacks`: their offers (project_stacks, with `seed`). So bids can be
    scored there as in any other window (backtest): at those prices, or by clearing the market again with them.
    """
    system = project_system(forecasts[forecasts["period_sgt"] > prices["period_sgt"].max()])
    stacks = pd.concat([stacks, project_stacks(stacks, forecasts, seed)], ignore_index=True)
    without_us = clear_market(no_bids(system["period_sgt"]), system, stacks, history=prices)
    our_mw = [f"{key}_mw" for key in PRODUCTS.values()]  # all 0, since we didn't bid
    projected = system.merge(without_us.drop(columns=our_mw), on="period_sgt")
    projected.insert(1, "period", timing.trading_period(projected["period_sgt"]))
    return pd.concat([prices, projected], ignore_index=True), stacks


def project_system(forecasts):
    """Net demand and the reserve requirements in each period of `forecasts`, in load_prices()' columns.

    `forecasts` is load_forecasts(cutoff=pd.Timedelta(0)). Each period's latest load forecast, less the solar we
    expect (expected_net_demand), stands in for its actual net demand. There are no prices, so score bids by
    clearing the market with them (clear_market).
    """
    system = expected_net_demand(forecasts).rename("net_demand_mw").reset_index()
    return system.join(reserve_requirements(system["period_sgt"]).reset_index(drop=True))


def reserve_requirements(periods):
    """The reserve requirements (MW) in each of `periods`, in load_prices()' columns: REQUIREMENTS, except that
    contingency is EVENT_CONTINGENCY for EVENT_LENGTH every EVENT_EVERY. Returns a table indexed by period_sgt."""
    times = timing.to_sgt(periods).rename("period_sgt")
    requirements = pd.DataFrame({f"{PRODUCTS[product]}_requirement_mw": mw for product, mw in REQUIREMENTS.items()},
                                index=times)
    event = (times - FIRST_EVENT) % EVENT_EVERY < EVENT_LENGTH
    requirements.loc[event, "contingency_requirement_mw"] = EVENT_CONTINGENCY
    return requirements


def project_stacks(stacks, forecasts, seed=0, noise_sd=NOISE_SD):
    """The plants' offers in each period of `forecasts` after `stacks` ends, in load_stacks()' columns
    (without outage_status).

    `stacks` (load_stacks()) are the offers so far. They give each plant's offers (plant_offers) and which
    plants are out when the projection starts. `forecasts` is load_forecasts(cutoff=pd.Timedelta(0)), and must
    go on from where `stacks` ends. `seed` makes the guesses of which plants are out, and the noise, repeatable.
    `noise_sd` is the noise's standard deviation for each product.
    """
    rng = np.random.default_rng(seed)
    net_demand = forecast_net_demand(forecasts)  # EMA's own forecast: its offers follow it (notebook 06)
    plants = plant_periods(stacks)
    last = plants["period_sgt"].max()
    periods = net_demand.index[net_demand.index > last]
    if periods.empty:
        raise ValueError(f"no forecasts after the offer stacks end ({last})")
    timing.check_consecutive([last, *periods])  # each period's outages carry on from the period before

    # 2. Available MW: the plants out are guessed from the total MW out
    capacity = plant_capacities(plants)
    start = plants[plants["period_sgt"] == last].set_index("facility_id")["available_mw"]
    available = plants_available(known_outage_mw(forecasts, periods), capacity, start, rng)

    # 1. Offers: each band's share of the plant's available MW, at its own price plus the markup and noise
    offers = available.stack().rename("available_mw").reset_index().merge(plant_offers(stacks, net_demand))
    use = utilisation(net_demand, available.sum(axis=1))
    draw = offers.groupby(["period_sgt", "facility_id", "product"]).ngroup()  # one per plant, product, period
    offers["mw"] = offers["share"] * offers["available_mw"]
    offers["price"] = (offers["own_price"]
                       + markup(offers["product"], offers["band"], use[offers["period_sgt"]])
                       + rng.standard_normal(draw.max() + 1)[draw] * offers["product"].map(noise_sd))
    columns = ["period_sgt", "facility_id", "product", "band", "price", "mw", "available_mw"]
    return offers[columns].sort_values(columns[:4]).reset_index(drop=True)


def utilisation(net_demand_mw, available_mw):
    """How much of the plants' capacity is needed: net demand over the plants' total available MW.

    Both are Series indexed by period_sgt. EMA's plants use each period's latest net demand forecast.
    """
    return net_demand_mw / available_mw


def markup(product, band, utilisation):
    """The markup every plant adds to its own price ($/MWh), for each product, band and utilisation."""
    flat, slope = np.array([MARKUPS[key] for key in zip(product, band)]).T
    return flat + slope * np.maximum(np.asarray(utilisation) - KINK, 0)


def plant_offers(stacks, net_demand_mw):
    """Each plant's offer in each band: the share of its available MW (share), and its own price (own_price).

    Both are medians over the periods of `stacks` (load_stacks()) that have a net demand in `net_demand_mw`
    (forecast_net_demand of each period's latest forecast), when the plant is available. Its own price is the
    offer price without the markup. Returns one row per facility_id, product and band.
    """
    total = plant_periods(stacks).groupby("period_sgt")["available_mw"].sum()
    use = utilisation(net_demand_mw, total).dropna()
    offers = stacks[stacks["period_sgt"].isin(use.index) & (stacks["available_mw"] > 0)]
    offers = offers.assign(
        share=offers["mw"] / offers["available_mw"],
        own_price=offers["price"] - markup(offers["product"], offers["band"], use[offers["period_sgt"]]),
    )
    return offers.groupby(["facility_id", "product", "band"])[["share", "own_price"]].median().reset_index()


def plants_available(out_mw, capacity, start, rng):
    """Each plant's available MW in each period, from the total MW out in it (`out_mw`, a Series by period).

    Outages work as in EMA's data: a forced or planned outage takes out two plants, and a derating leaves one
    plant with DERATED_SHARE of its capacity. Which plants are out isn't known. So when the MW out rise, the
    plants are picked at random (with `rng`) among those that fit: two available plants whose capacities add up
    to the rise or, if none do, one plant that the rise leaves with DERATED_SHARE of its capacity. When the MW
    out fall, the plants whose lost MW add up to the fall come back.
    `capacity` and `start` (each plant's available MW just before the first period) are Series by facility_id.
    Returns a table with one row per period and one column per plant.
    """
    available, rows = start.reindex(capacity.index).astype(float), []
    for period, total in out_mw.items():
        change = total - (capacity - available).sum()
        if change > TOLERANCE:  # plants go out
            full = capacity.index[available == capacity]
            pairs = [pair for pair in itertools.combinations(full, 2)
                     if abs(capacity[list(pair)].sum() - change) < TOLERANCE]
            derated = full[(1 - change / capacity[full]).between(*DERATED_SHARE)]
            if pairs:
                available[list(rng.choice(pairs))] = 0.0
            elif len(derated) > 0:
                plant = rng.choice(derated)
                available[plant] = capacity[plant] - change
            else:
                raise ValueError(f"no plants fit {change:.3f} MW going out in {period}")
        elif change < -TOLERANCE:  # plants come back
            lost = capacity - available
            down = lost.index[lost > TOLERANCE]
            back = next((list(group) for n in (1, 2, 3) for group in itertools.combinations(down, n)
                         if abs(lost[list(group)].sum() + change) < TOLERANCE), None)
            if back is None:
                raise ValueError(f"no plants out add up to {-change:.3f} MW coming back in {period}")
            available[back] = capacity[back]
        rows.append(available.copy())
    return pd.DataFrame(rows, index=out_mw.index).rename_axis(index="period_sgt", columns="facility_id")
