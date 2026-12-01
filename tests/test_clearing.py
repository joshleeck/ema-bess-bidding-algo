import pandas as pd
import pytest
from helpers import market_inputs, no_bids, offers_table, prices_table

from src.bids import bid_table
from src.clearing import RAMP_SHARE, clear_market, clear_period, clear_price_taker
from src.rules import Rules

NO_RESERVES = {"Primary Reserve": 0.0, "Contingency Reserve": 0.0, "Regulation": 0.0}


def test_rc383_example_clears_the_same_both_ways():
    # RC383 section 3.1.2: charge -1 MW at -$200, $0 and $200; discharge +1 MW at $400 and $600
    market_prices = [-300.0, -100.0, 100.0, 300.0, 500.0, 800.0]
    # To re-clear: one big plant, which sets a different one of these prices in each period
    stacks, system = market_inputs(offers_table(("A", "Energy", 0.0, 1000.0, 1000.0)), [100.0] * 6)
    stacks["price"] = market_prices
    periods = system["period_sgt"]
    bids = pd.concat([
        bid_table(periods, "Energy", 1, -200.0, -1.0),
        bid_table(periods, "Energy", 2, 0.0, -1.0),
        bid_table(periods, "Energy", 3, 200.0, -1.0),
        bid_table(periods, "Energy", 6, 400.0, 1.0),
        bid_table(periods, "Energy", 7, 600.0, 1.0),
    ], ignore_index=True)
    recleared = clear_market(bids, system, stacks)
    assert recleared["energy_price"].tolist() == pytest.approx(market_prices)
    for table in (clear_price_taker(bids, prices_table(energy=market_prices)), recleared):
        assert table["energy_mw"].tolist() == [-3, -2, -1, 0, 1, 2]


def test_reserve_band_clears_only_below_the_price():
    prices = prices_table(energy=[100.0], regulation=10.0)
    periods = prices["period_sgt"]
    bids = pd.concat([
        bid_table(periods, "Regulation", 1, 9.99, 20.0),  # below the price: clears
        bid_table(periods, "Regulation", 2, 10.00, 30.0),  # at the price: does not clear
        bid_table(periods, "Regulation", 3, 10.01, 40.0),  # above the price: does not clear
    ], ignore_index=True)
    assert clear_price_taker(bids, prices)["regulation_mw"].tolist() == [20.0]


def test_periods_without_bids_clear_nothing():
    prices = prices_table(energy=[100.0, 200.0])
    bids = bid_table(prices["period_sgt"][:1], "Energy", 6, 50.0, 10.0)
    assert clear_price_taker(bids, prices)["energy_mw"].tolist() == [10.0, 0.0]


# clear_period and clear_market: small markets worked out by hand


def test_prices_are_the_last_offers_needed_when_plants_have_room():
    offers = offers_table(
        ("A", "Energy", 20.0, 60.0, 100.0),
        ("A", "Energy", 40.0, 40.0, 100.0),
        ("A", "Regulation", 5.0, 30.0, 100.0),
        ("B", "Energy", 30.0, 100.0, 100.0),
        ("B", "Regulation", 8.0, 30.0, 100.0),
    )
    outcome, _ = clear_period(offers, net_demand_mw=100.0, requirements={**NO_RESERVES, "Regulation": 20.0})
    # energy: A's 60 MW at $20, then 40 MW of B's $30 band. Regulation: 20 MW of A's $5 band, which
    # fits in A's 40 MW to spare.
    assert outcome["energy_price"] == pytest.approx(30.0)
    assert outcome["regulation_price"] == pytest.approx(5.0)
    assert outcome["unmet_regulation_mw"] == 0.0


def test_reserve_price_includes_the_energy_margin_it_gives_up():
    # A is the cheapest for both energy and regulation but can't do all of both; B is dear for both
    offers = offers_table(
        ("A", "Energy", 10.0, 100.0, 100.0),
        ("A", "Regulation", 1.0, 50.0, 100.0),
        ("B", "Energy", 50.0, 100.0, 100.0),
        ("B", "Regulation", 60.0, 50.0, 100.0),
    )
    outcome, _ = clear_period(offers, net_demand_mw=120.0, requirements={**NO_RESERVES, "Regulation": 30.0})
    # Cheapest: A holds the 30 MW of regulation and runs 70 MW of energy; B runs 50 MW. 1 MW more
    # regulation on A means 1 MW less of A's $10 energy, replaced by B's $50: $1 + $40, not A's $1 offer.
    assert outcome["energy_price"] == pytest.approx(50.0)
    assert outcome["regulation_price"] == pytest.approx(41.0)


def test_shortfall_falls_on_the_cheapest_penalty_and_lifts_the_other_prices():
    # one plant with 40 MW to spare after energy, against 60 MW of reserve requirements
    offers = offers_table(
        ("A", "Energy", 10.0, 100.0, 100.0),
        ("A", "Primary Reserve", 2.0, 50.0, 100.0),
        ("A", "Contingency Reserve", 3.0, 50.0, 100.0),
    )
    requirements = {**NO_RESERVES, "Primary Reserve": 30.0, "Contingency Reserve": 30.0}
    outcome, _ = clear_period(offers, net_demand_mw=60.0, requirements=requirements)
    assert outcome["unmet_primary_mw"] == pytest.approx(20.0)  # primary has the cheapest penalty, $750
    assert outcome["unmet_contingency_mw"] == pytest.approx(0.0)
    assert outcome["primary_price"] == pytest.approx(750.0)
    # 1 MW more of contingency, or of energy, takes 1 MW from primary ($2), so 1 MW more of it is unmet
    assert outcome["contingency_price"] == pytest.approx(3.0 - 2.0 + 750.0)
    assert outcome["energy_price"] == pytest.approx(10.0 - 2.0 + 750.0)


def test_demand_beyond_all_energy_offers_cannot_clear():
    offers = offers_table(("A", "Energy", 10.0, 100.0, 100.0))
    with pytest.raises(RuntimeError):
        clear_period(offers, net_demand_mw=150.0, requirements=NO_RESERVES)


def test_ramp_limit_caps_energy_but_not_reserves():
    offers = offers_table(
        ("A", "Energy", 50.0, 100.0, 100.0),
        ("B", "Energy", 10.0, 100.0, 100.0),
        ("B", "Regulation", 1.0, 60.0, 100.0),
    )
    outcome, accepted = clear_period(offers, net_demand_mw=100.0,
                                     requirements={**NO_RESERVES, "Regulation": 50.0},
                                     last_energy=pd.Series({"A": 100.0}), ramp_share=0.4)
    # B was at 0 MW (it isn't in last_energy), so it runs only 0.4 x 100 = 40 MW of energy. It still
    # holds the 50 MW of regulation, 90 of its 100 MW in all. A runs the other 60 MW of energy.
    assert accepted.tolist() == pytest.approx([60.0, 40.0, 50.0])
    assert outcome["energy_price"] == pytest.approx(50.0)
    assert outcome["regulation_price"] == pytest.approx(1.0)


def test_clear_market_clears_each_period_with_its_own_demand():
    offers = offers_table(("A", "Energy", 20.0, 60.0, 100.0), ("B", "Energy", 30.0, 100.0, 100.0))
    stacks, system = market_inputs(offers, net_demand_mw=[150.0, 50.0])
    outcome = clear_market(no_bids(system["period_sgt"]), system, stacks)
    assert list(outcome.columns) == ["period_sgt", "energy_price", "primary_price", "contingency_price",
                                     "regulation_price", "unmet_primary_mw", "unmet_contingency_mw",
                                     "unmet_regulation_mw",  # these are all named as in load_prices()
                                     "energy_mw", "primary_mw", "contingency_mw", "regulation_mw"]
    assert (outcome[["energy_mw", "primary_mw", "contingency_mw", "regulation_mw"]] == 0.0).all(axis=None)
    assert outcome["period_sgt"].tolist() == system["period_sgt"].tolist()
    assert outcome["energy_price"].tolist() == pytest.approx([30.0, 20.0])


def test_ramp_limit_holds_back_a_plant_that_was_off():
    offers = offers_table(
        ("A", "Energy", 20.0, 100.0, 100.0),
        ("B", "Energy", 30.0, 100.0, 100.0),
        ("C", "Energy", 50.0, 100.0, 100.0),
    )
    stacks, system = market_inputs(offers, net_demand_mw=[90.0, 160.0])
    without_us = no_bids(system["period_sgt"])
    # Period 1: A alone runs 90 MW. Period 2: B was at 0 MW, so it can run only RAMP_SHARE x 100 MW
    # (42 MW) instead of 60 MW, and C runs the rest and sets the price.
    assert RAMP_SHARE * 100.0 < 60.0
    limited = clear_market(without_us, system, stacks)
    assert limited["energy_price"].tolist() == pytest.approx([20.0, 50.0])
    no_limit = clear_market(without_us, system, stacks, ramp_share=None)
    assert no_limit["energy_price"].tolist() == pytest.approx([20.0, 30.0])
    # Period 2 on its own: it has the same limit only if `history` includes period 1.
    with_history = clear_market(without_us, system.iloc[1:], stacks, history=system)
    assert with_history["energy_price"].tolist() == pytest.approx([50.0])
    without_history = clear_market(without_us, system.iloc[1:], stacks)
    assert without_history["energy_price"].tolist() == pytest.approx([30.0])


@pytest.mark.parametrize("rows", [[0, 2], []])  # 00:00 and 01:00, and no periods at all
def test_clear_market_needs_consecutive_periods(rows):
    offers = offers_table(("A", "Energy", 20.0, 100.0, 100.0))
    stacks, system = market_inputs(offers, net_demand_mw=[50.0, 50.0, 50.0])
    with pytest.raises(ValueError, match="one or more consecutive periods"):
        clear_market(no_bids(system["period_sgt"]), system.iloc[rows], stacks)


# clear_market with our bids in it


def test_our_charging_raises_the_price_and_can_clear_in_part():
    offers = offers_table(("A", "Energy", 20.0, 100.0, 200.0), ("A", "Energy", 50.0, 100.0, 200.0))
    stacks, system = market_inputs(offers, net_demand_mw=[80.0])
    without_us = clear_market(no_bids(system["period_sgt"]), system, stacks)
    with_us = clear_market(bid_table(system["period_sgt"], "Energy", 1, 30.0, -40.0), system, stacks)
    # A has 20 MW left at $20, so we charge 20 MW. More would cost $50, above our $30 bid, so our bid
    # is the last one needed and sets the price.
    assert without_us["energy_price"].tolist() == pytest.approx([20.0])
    assert with_us["energy_mw"].tolist() == pytest.approx([-20.0])
    assert with_us["energy_price"].tolist() == pytest.approx([30.0])


def test_our_reserve_can_end_a_shortage():
    offers = offers_table(("A", "Energy", 10.0, 100.0, 200.0), ("A", "Regulation", 5.0, 30.0, 200.0))
    stacks, system = market_inputs(offers, net_demand_mw=[60.0])
    system["regulation_requirement_mw"] = 50.0
    without_us = clear_market(no_bids(system["period_sgt"]), system, stacks)
    with_us = clear_market(bid_table(system["period_sgt"], "Regulation", 1, 1.0, 40.0), system, stacks)
    # Without us, A's 30 MW leaves 20 MW unmet, so the price is the penalty. With our 40 MW at $1,
    # 10 MW of A's $5 offer is enough, and it sets the price.
    assert without_us["unmet_regulation_mw"].tolist() == pytest.approx([20.0])
    assert without_us["regulation_price"].tolist() == pytest.approx([1200.0])
    assert with_us["unmet_regulation_mw"].tolist() == pytest.approx([0.0])
    assert with_us["regulation_mw"].tolist() == pytest.approx([40.0])
    assert with_us["regulation_price"].tolist() == pytest.approx([5.0])


def test_our_battery_has_no_ramp_limit():
    # from charging 100 MW to discharging 100 MW: a plant with 100 MW available could rise by only 42 MW
    offers = offers_table(("A", "Energy", 20.0, 500.0, 500.0))
    stacks, system = market_inputs(offers, net_demand_mw=[200.0, 200.0])
    times = system["period_sgt"]
    bids = pd.concat([bid_table(times[:1], "Energy", 1, 5000.0, -100.0),
                      bid_table(times[1:], "Energy", 6, 0.0, 100.0)], ignore_index=True)
    assert clear_market(bids, system, stacks)["energy_mw"].tolist() == pytest.approx([-100.0, 100.0])


def test_optional_battery_up_ramp_caps_discharge_and_stays_feasible_on_charge_stop():
    offers = offers_table(("A", "Energy", 20.0, 500.0, 500.0))
    stacks, system = market_inputs(offers, net_demand_mw=[200.0, 200.0, 200.0])
    times = system["period_sgt"]
    rules = Rules(battery_up_ramp_share=0.42)

    # Period 1: idle (0 MW). Period 2: bids +100 MW discharge -> capped at 42 MW.
    # Period 3: bids +100 MW discharge -> can rise another 42 MW to 84 MW.
    bids = bid_table(times[1:], "Energy", 6, 0.0, 100.0)
    cleared = clear_market(bids, system, stacks, rules=rules)
    assert cleared["energy_mw"].tolist() == pytest.approx([0.0, 42.0, 84.0])
    assert cleared["energy_price"].tolist() == pytest.approx([20.0, 20.0, 20.0])

    # Stopping a -100 MW charge with no charging bid in period 2 cannot meet -100 + 42 = -58 MW;
    # RC383 D.19.1.1A violation slack keeps the LP feasible without distorting the $20 market price.
    stop_charge = bid_table(times[:1], "Energy", 1, 4500.0, -100.0)
    cleared_stop = clear_market(stop_charge, system.iloc[:2], stacks, rules=rules)
    assert cleared_stop["energy_mw"].tolist() == pytest.approx([-100.0, 0.0])
    assert cleared_stop["energy_price"].tolist() == pytest.approx([20.0, 20.0])


def test_optional_battery_down_ramp_caps_fall():
    offers = offers_table(("A", "Energy", 20.0, 500.0, 500.0))
    stacks, system = market_inputs(offers, net_demand_mw=[200.0, 200.0])
    times = system["period_sgt"]
    rules = Rules(battery_down_ramp_share=0.42)
    # Period 1: discharges 100 MW. Period 2: offers to charge -100 MW (no discharge bid) ->
    # down-ramp wants >= +58 MW, so LP holds at 0 MW via slack rather than charging further.
    bids = pd.concat([bid_table(times[:1], "Energy", 6, 0.0, 100.0),
                      bid_table(times[1:], "Energy", 1, 4500.0, -100.0)], ignore_index=True)
    cleared = clear_market(bids, system, stacks, rules=rules)
    assert cleared["energy_mw"].tolist() == pytest.approx([100.0, 0.0])
    assert cleared["energy_price"].tolist() == pytest.approx([20.0, 20.0])
