from functools import partial

import pandas as pd
import pytest
from helpers import market_inputs, offers_table, prices_table

from src import battery
from src import rules as rule_config
from src.backtest import backtest, evaluate, summarise
from src.bids import bid_table, no_bids
from src.clearing import clear_market
from src.reference_strategies import all_in, perfect_foresight

EVEN = 0.85**0.5  # charging and discharging efficiency: the loss is split evenly, 92.2 % each way (FAQ 7)


def test_no_bids_earn_nothing():
    prices = prices_table(energy=[100.0, 200.0], regulation=20.0)
    results = evaluate(no_bids(prices["period_sgt"]), prices)
    assert results["revenue"].sum() == 0
    assert (results["soc_mwh"] == battery.SOC_START_MWH).all()


def test_revenue_is_price_times_mw_times_half_an_hour():
    prices = prices_table(energy=[100.0, 300.0], regulation=20.0)
    periods = prices["period_sgt"]
    bids = pd.concat([
        bid_table(periods[:1], "Energy", 1, 200.0, -10.0),  # charge 10 MW at $100: pays $500
        bid_table(periods[1:], "Energy", 1, 0.0, 10.0),  # discharge 10 MW at $300: earns $1,500
        bid_table(periods, "Regulation", 1, 0.0, 40.0),  # 40 MW of regulation at $20: earns $400 a period
    ], ignore_index=True)
    results = evaluate(bids, prices)
    assert results["energy_revenue"].tolist() == [-500.0, 1500.0]
    assert results["regulation_revenue"].tolist() == [400.0, 400.0]
    assert summarise(results)["SOC breach periods"] == 0


def test_revenue_uses_the_recleared_prices():
    # A covers 100 of the 110 MW at $20, and B the rest at $50. Our 20 MW replaces B, so the price
    # falls to $20.
    offers = offers_table(("A", "Energy", 20.0, 100.0, 100.0), ("B", "Energy", 50.0, 100.0, 100.0))
    stacks, system = market_inputs(offers, net_demand_mw=[110.0])
    prices = prices_table(energy=[50.0]).merge(system, on="period_sgt")
    bids = bid_table(prices["period_sgt"], "Energy", 1, 0.0, 20.0)
    recleared = evaluate(bids, prices, clear=partial(clear_market, stacks=stacks))
    assert evaluate(bids, prices)["revenue"].tolist() == pytest.approx([50 * 20 * 0.5])
    assert recleared["revenue"].tolist() == pytest.approx([20 * 20 * 0.5])


def test_energy_beyond_soc_limits_is_cut_back_and_flagged():
    # discharge 100 MW for 3 periods from 50 MWh: only (50 - 5) x 0.922 / 0.5 h = 82.98 MW fits, in period 1
    prices = prices_table(energy=[300.0, 300.0, 300.0])
    results = evaluate(bid_table(prices["period_sgt"], "Energy", 1, 0.0, 100.0), prices)
    assert results["energy_mw"].round(2).tolist() == [82.98, 0.0, 0.0]
    assert results["soc_violation_mw"].round(2).tolist() == [17.02, 100.0, 100.0]
    assert summarise(results)["SOC breach periods"] == 3


def test_only_reserves_that_soc_can_back_are_paid():
    # FAQ 8-9: the 45 usable MWh can back 45 x 0.922 / 0.5 h = 82.98 MW of regulation; the rest is cut
    prices = prices_table(energy=[100.0], regulation=20.0)
    bids = bid_table(prices["period_sgt"], "Regulation", 1, 0.0, 100.0)
    results = evaluate(bids, prices).iloc[0]
    paid_mw = 45 * EVEN / 0.5
    assert results["regulation_revenue"] == pytest.approx(20.0 * paid_mw * 0.5)
    assert results["soc_violation_mw"] == pytest.approx(100.0 - paid_mw)
    assert results["soc_mwh"] == battery.SOC_START_MWH  # holding regulation doesn't change SOC


def test_reserves_are_cut_to_fit_within_100_mw_with_the_energy():
    # FAQ 12: offering to charge or discharge 60 MW, with 160 MW of reserves, is a valid offer. If the battery
    # discharges, only 40 MW of the reserves fit. The first period fills the battery, so SOC isn't the limit.
    prices = prices_table(energy=[100.0, 300.0], primary=5.0, contingency=5.0)
    periods = prices["period_sgt"]
    bids = pd.concat([
        bid_table(periods[:1], "Energy", 1, 4500.0, -45 / (0.5 * EVEN)),  # fills the battery: 97.62 MW
        bid_table(periods[1:], "Energy", 1, 200.0, -60.0),  # charges only below $200
        bid_table(periods[1:], "Energy", 2, 250.0, 60.0),  # discharges above $250
        bid_table(periods[1:], "Primary Reserve", 1, 0.0, 80.0),
        bid_table(periods[1:], "Contingency Reserve", 1, 0.0, 80.0),
    ], ignore_index=True)
    results = evaluate(bids, prices).iloc[1]
    assert results[["energy_mw", "primary_mw", "contingency_mw"]].tolist() == pytest.approx([60.0, 20.0, 20.0])
    assert results["soc_violation_mw"] == pytest.approx(120.0)


def test_a_charge_the_full_battery_cannot_take_makes_no_room_for_reserves():
    # FAQ 12 counts the energy scheduled, within the SOC limits. A full battery can't charge, so only 100 MW of
    # the 150 MW of contingency fit, though offering to charge 100 MW made room for 200 MW in the offer.
    prices = prices_table(energy=[100.0, 100.0], contingency=5.0)
    periods = prices["period_sgt"]
    bids = pd.concat([
        bid_table(periods, "Energy", 1, 4500.0, -100.0),  # the first period fills the battery: 97.62 MW fit
        bid_table(periods[1:], "Contingency Reserve", 1, 0.0, 150.0),
    ], ignore_index=True)
    results = evaluate(bids, prices).iloc[1]
    assert results[["energy_mw", "contingency_mw"]].tolist() == pytest.approx([0.0, 100.0])


def test_a_plan_made_without_room_to_charge_is_cut_if_that_is_checked():
    # The best plan fills the battery at $100 and sells at $500 and $200. Without room to charge, it holds
    # regulation ($16) while filling up, rather than contingency ($12): a full battery can't hold regulation
    # (regulation_room_to_charge). A plan made with that rule is never cut, whether it's checked or not.
    prices = prices_table(energy=[100.0, 500.0, 200.0], primary=3.0, contingency=12.0, regulation=16.0)
    without = rule_config.DEFAULT.replace(regulation_room_to_charge=False)

    def breaches(planned_with, scored_with):
        bids = perfect_foresight(prices, rules=planned_with)
        return summarise(evaluate(bids, prices, rules=scored_with))["SOC breach periods"]

    assert breaches(rule_config.DEFAULT, rule_config.DEFAULT) == 0
    assert breaches(rule_config.DEFAULT, without) == 0
    assert breaches(without, without) == 0
    assert breaches(without, rule_config.DEFAULT) == 1


def test_invalid_bids_are_refused():
    prices = prices_table(energy=[100.0])
    with pytest.raises(ValueError, match="over 100 MW"):
        evaluate(bid_table(prices["period_sgt"], "Regulation", 1, 0.0, 101.0), prices)


@pytest.mark.parametrize("rows", [[1, 0, 2], [0, 2], [0, 0, 1]])  # out of order, one missing, one repeated
def test_periods_that_are_not_consecutive_are_refused(rows):
    prices = prices_table(energy=[100.0, 200.0, 300.0]).iloc[rows]
    with pytest.raises(ValueError, match="one or more consecutive periods"):
        evaluate(no_bids(prices["period_sgt"]), prices)


def test_a_window_without_prices_is_refused():
    prices = prices_table(energy=[100.0])  # 1 Nov only
    with pytest.raises(ValueError, match="no prices"):
        backtest(partial(all_in, product="Regulation"), prices, "2026-12-01", "2027-01-01")


def test_a_strategy_sees_only_the_prices_published_by_gate_closure():
    # FAQ 17: bids for 02:00 are final at 00:55, when only the 00:00 price is out (at 00:30, when its period ends)
    seen = []

    def strategy(history, periods):
        seen.extend(history["period_sgt"])
        return no_bids(periods)

    backtest(strategy, prices_table(energy=[100.0] * 5), "2026-11-01 02:00", "2026-11-01 02:30")
    assert seen == [pd.Timestamp("2026-11-01 00:00", tz="Asia/Singapore")]


def test_perfect_foresight_charges_just_enough_to_discharge_at_full_power():
    # Prices $100 then $500. Discharging 100 MW for 0.5 h takes 50 / 0.922 = 54.23 MWh from the battery.
    # SOC starts at 50 MWh, 45 of it usable, so it first charges 9.23 MWh: 9.23 / (0.5 h x 0.922) = 20.03 MW.
    prices = prices_table(energy=[100.0, 500.0])
    results = evaluate(perfect_foresight(prices), prices)
    assert results["energy_mw"].round(2).tolist() == [-20.03, 100.0]
    assert results["revenue"].sum() == pytest.approx(0.5 * (500 * 100 - 100 * 20.0284), abs=0.01)
    assert summarise(results)["SOC breach periods"] == 0


def test_perfect_foresight_puts_what_soc_can_back_in_the_best_paid_reserve():
    # At 50 MWh, SOC backs 82.98 MW of reserves (FAQ 8), offered as 82.9 MW: reserve MW have 1 decimal place.
    # Energy at $1 is worth less than any reserve, and charging backs nothing in the same period.
    prices = prices_table(energy=[1.0], primary=1.5, contingency=2.0, regulation=3.0)
    results = evaluate(perfect_foresight(prices), prices)
    mw = results[["energy_mw", "primary_mw", "contingency_mw", "regulation_mw"]].iloc[0]
    assert mw.tolist() == [0.0, 0.0, 0.0, 82.9]
