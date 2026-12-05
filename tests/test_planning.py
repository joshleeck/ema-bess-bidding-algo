import pandas as pd
import pytest
from helpers import periods, prices_table

from src.backtest import evaluate
from src.planning import best_schedule, schedule_bids
from src.rules import Rules

EVEN = 0.85**0.5  # charging and discharging efficiency: the loss is split evenly, 92.2 % each way (FAQ 7)


def test_a_plan_that_charges_and_discharges_at_once_is_refused():
    # Below $0, buying energy pays. Charging 100 MW for 0.5 h from 50 MWh would add 46.1 MWh, 1.1 more than fits,
    # so the LP buys more by also discharging 2.03 MW at once. The market doesn't allow that (FAQ 12).
    with pytest.raises(ValueError, match="in the same period"):
        best_schedule(prices_table(energy=[-1.0]))


def test_schedule_bids_always_clear_and_use_all_100_mw():
    # SOC can back all these reserves: the plan is what's delivered (evaluate() also checks the offer rules)
    prices = prices_table(energy=[2000.0, 100.0, 0.01], contingency=0.01, regulation=0.01)
    schedule = pd.DataFrame({"energy_mw": [-40.0, 0.0, 30.0], "contingency_mw": [0.0, 100.0, 0.0],
                             "regulation_mw": [50.0, 0.0, 70.0]})
    results = evaluate(schedule_bids(periods(3), schedule), prices)
    assert results["energy_mw"].tolist() == [-40.0, 0.0, 30.0]
    assert results["regulation_mw"].tolist() == [50.0, 0.0, 70.0]
    assert results["contingency_mw"].tolist() == [0.0, 100.0, 0.0]


def test_schedule_bids_round_reserves_down():
    schedule = pd.DataFrame({"energy_mw": [0.0, 0.0], "regulation_mw": [76.58, 22.9999999]})
    assert schedule_bids(periods(2), schedule, reserve_decimals=1)["mw"].tolist() == [76.5, 23.0]  # 22.9999999 is solver noise


def test_reserves_can_be_planned_around_given_energy():
    # The battery starts at 50 MWh and stays there. Regulation pays most, so it gets what SOC can back:
    # 45 usable MWh x 0.922 / 0.5 h = 82.98 MW. Nothing is left for contingency.
    prices = prices_table(energy=[500.0], contingency=12.0, regulation=16.0)
    plan = best_schedule(prices, energy_mw=[0.0]).iloc[0]
    assert plan["energy_mw"] == 0.0
    assert plan["regulation_mw"] == pytest.approx(45 * EVEN / 0.5)
    assert plan["contingency_mw"] == pytest.approx(0.0)


def test_best_schedule_uses_current_soc_for_reserve_backing():
    prices = prices_table(energy=[500.0], contingency=12.0, regulation=16.0)
    plan = best_schedule(prices, energy_mw=[0.0], initial_soc=20.0).iloc[0]
    assert plan["regulation_mw"] == pytest.approx(15 * EVEN / 0.5)


def test_best_schedule_can_hold_a_terminal_soc_target():
    plan = best_schedule(prices_table(energy=[100.0]), initial_soc=20.0, terminal_soc=30.0)
    expected_energy = (20.0 - 30.0) / (EVEN * 0.5)
    assert plan["energy_mw"].iloc[0] == pytest.approx(expected_energy)


def test_charging_backs_no_reserves_in_the_same_period():
    # Our reading of FAQ 8: charging isn't counted, so SOC at the start must back the reserves too. Selling
    # 82.98 MW empties the battery to 5 MWh, so it can't hold primary while charging 20 MW next. The period
    # after, the 20 x 0.5 h x 0.922 = 9.22 MWh it charged backs 9.22 x 0.922 / 0.5 h = 17 MW.
    prices = prices_table(energy=[500.0, 100.0, 100.0], primary=3.0)
    plan = best_schedule(prices, energy_mw=[45 * EVEN / 0.5, -20.0, 0.0])
    assert plan["primary_mw"].tolist() == pytest.approx([0.0, 0.0, 17.0])


def test_best_schedule_rounds_energy_to_6_decimals():
    # So our bids don't depend on the solver's last digits, which could differ on EMA's computer. Here it
    # buys just enough to sell 100 MW next: selling 50 MWh takes 50 / 0.922 = 54.23 MWh, 9.23 more than the
    # 45 usable, which takes 9.23 / (0.922 x 0.5 h) = 20.0283528... MW.
    energy = best_schedule(prices_table(energy=[10.0, 500.0]))["energy_mw"]
    assert energy.tolist() == [-20.028353, 100.0]


def test_bids_at_6_decimals_never_exceed_100_mw():
    # Regression test: rounding every MW from the LP to 6 decimals, reserves included, pushed one of
    # these periods to 100.000001 MW. validate_bids allows 0.000001 MW for float noise, so check the total
    # (charging counts as negative, FAQ 11-12).
    prices = prices_table(energy=[274.0, 323.0, 189.0, 319.0, 518.0, 145.0, 389.0],
                          primary=[11.0, 13.0, 25.0, 2.0, 11.0, 1.0, 2.0],
                          contingency=[6.0, 29.0, 28.0, 4.0, 27.0, 6.0, 9.0],
                          regulation=[15.0, 10.0, 36.0, 27.0, 18.0, 39.0, 13.0])
    rules = Rules(reserve_decimals=6)
    bids = schedule_bids(prices["period_sgt"], best_schedule(prices, rules=rules), rules=rules)
    assert bids["mw"].groupby(bids["period_sgt"]).sum().max() <= 100.0 + 1e-9
