from functools import partial

import pandas as pd
import pytest
from helpers import market_inputs, offers_table, prices_table

from src import battery
from src.backtest import backtest, evaluate, summarise
from src.bids import bid_table, no_bids
from src.clearing import clear_market
from src.reference_strategies import all_in, perfect_foresight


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
        bid_table(periods[1:], "Energy", 6, 0.0, 10.0),  # discharge 10 MW at $300: earns $1,500
        bid_table(periods, "Regulation", 1, 0.0, 90.0),  # 90 MW of regulation at $20: earns $900 a period
    ], ignore_index=True)
    results = evaluate(bids, prices, headroom=False)
    assert results["energy_revenue"].tolist() == [-500.0, 1500.0]
    assert results["regulation_revenue"].tolist() == [900.0, 900.0]


def test_revenue_uses_the_recleared_prices():
    # A covers 100 of the 110 MW at $20, and B the rest at $50. Our 20 MW replaces B, so the price
    # falls to $20.
    offers = offers_table(("A", "Energy", 20.0, 100.0, 100.0), ("B", "Energy", 50.0, 100.0, 100.0))
    stacks, system = market_inputs(offers, net_demand_mw=[110.0])
    prices = prices_table(energy=[50.0]).merge(system, on="period_sgt")
    bids = bid_table(prices["period_sgt"], "Energy", 6, 0.0, 20.0)
    recleared = evaluate(bids, prices, clear=partial(clear_market, stacks=stacks))
    assert evaluate(bids, prices)["revenue"].tolist() == pytest.approx([50 * 20 * 0.5])
    assert recleared["revenue"].tolist() == pytest.approx([20 * 20 * 0.5])


def test_energy_beyond_soc_limits_is_cut_back_and_flagged():
    # discharge 100 MW for 3 periods from 50 MWh: only (50 - 5) x 0.922 / 0.5 h = 82.98 MW fits, in period 1
    prices = prices_table(energy=[300.0, 300.0, 300.0])
    results = evaluate(bid_table(prices["period_sgt"], "Energy", 6, 0.0, 100.0), prices)
    assert results["energy_mw"].round(2).tolist() == [82.98, 0.0, 0.0]
    assert results["soc_violation_mw"].round(2).tolist() == [17.02, 100.0, 100.0]
    assert summarise(results)["SOC breach periods"] == 3


@pytest.mark.parametrize("headroom, paid_mw", [(True, 76.5), (False, 100.0)])
def test_with_headroom_only_reserves_that_soc_can_back_are_paid(headroom, paid_mw):
    # with all the loss on discharge, the 45 usable MWh can back 45 x 0.85 / 0.5 h = 76.5 MW of regulation
    prices = prices_table(energy=[100.0], regulation=20.0)
    bids = bid_table(prices["period_sgt"], "Regulation", 1, 0.0, 100.0)
    results = evaluate(bids, prices, "all_on_discharge", headroom=headroom).iloc[0]
    assert results["regulation_revenue"] == pytest.approx(20.0 * paid_mw * 0.5)
    assert results["soc_violation_mw"] == pytest.approx(100.0 - paid_mw)
    assert results["soc_mwh"] == battery.SOC_START_MWH  # holding regulation doesn't change SOC


@pytest.mark.parametrize("split", battery.EFFICIENCY_SPLITS)
def test_a_plan_made_with_headroom_is_never_cut(split):
    # selling at $500 leaves the battery nearly empty, with little SOC behind any reserves at $200
    prices = prices_table(energy=[100.0, 500.0, 200.0], primary=3.0, contingency=12.0, regulation=16.0)

    def breaches(planned_with_headroom):
        bids = perfect_foresight(prices, split, planned_with_headroom)
        return summarise(evaluate(bids, prices, split, headroom=True))["SOC breach periods"]

    assert breaches(True) == 0
    assert breaches(False) > 0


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


def test_perfect_foresight_charges_just_enough_to_discharge_at_full_power():
    # Prices $100 then $500. Discharging 100 MW for 0.5 h takes 50 / 0.922 = 54.23 MWh from the battery.
    # SOC starts at 50 MWh, 45 of it usable, so it first charges 9.23 MWh: 9.23 / (0.5 h x 0.922) = 20.03 MW.
    prices = prices_table(energy=[100.0, 500.0])
    results = evaluate(perfect_foresight(prices), prices)
    assert results["energy_mw"].round(2).tolist() == [-20.03, 100.0]
    assert results["revenue"].sum() == pytest.approx(0.5 * (500 * 100 - 100 * 20.0284), abs=0.01)
    assert summarise(results)["SOC breach periods"] == 0


def test_perfect_foresight_puts_spare_power_in_the_best_paid_reserve():
    prices = prices_table(energy=[0.0], primary=1.0, contingency=2.0, regulation=3.0)
    results = evaluate(perfect_foresight(prices, headroom=False), prices, headroom=False)
    mw = results[["energy_mw", "primary_mw", "contingency_mw", "regulation_mw"]].iloc[0]
    assert mw.tolist() == [0.0, 0.0, 0.0, 100.0]
