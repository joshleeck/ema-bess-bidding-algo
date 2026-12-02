import pandas as pd
import pytest
from helpers import periods, prices_table

from src.backtest import evaluate
from src.planning import best_schedule, schedule_bids
from src.rules import Rules


def test_a_plan_that_charges_and_discharges_at_once_is_refused():
    # Charging 90 MW for 0.5 h fills the battery. After that, it can still use energy by charging 1 MW and
    # discharging 0.85 MW at once, which leaves SOC the same. That uses only 0.15 MW, but takes up 1.85 MW
    # that could earn $10 as regulation. So it only pays below -$10 x 1.85 / 0.15 = -$123.33.
    plan = best_schedule(prices_table(energy=[-123.0], regulation=10.0), "all_on_discharge", headroom=False)
    assert plan["energy_mw"].tolist() == [-90.0]
    with pytest.raises(ValueError, match="in the same period"):
        best_schedule(prices_table(energy=[-124.0], regulation=10.0), "all_on_discharge", headroom=False)


def test_schedule_bids_always_clear_and_use_all_100_mw():
    prices = prices_table(energy=[2000.0, 100.0, 0.01], contingency=0.01, regulation=0.01)
    schedule = pd.DataFrame({"energy_mw": [-40.0, 0.0, 30.0], "contingency_mw": [0.0, 100.0, 0.0],
                             "regulation_mw": [60.0, 0.0, 70.0]})
    bids = schedule_bids(periods(3), schedule)
    results = evaluate(bids, prices, headroom=False)  # evaluate() also checks the bids against the offer rules
    assert results["energy_mw"].tolist() == [-40.0, 0.0, 30.0]
    assert results["regulation_mw"].tolist() == [60.0, 0.0, 70.0]
    assert results["contingency_mw"].tolist() == [0.0, 100.0, 0.0]


def test_schedule_bids_round_reserves_down():
    schedule = pd.DataFrame({"energy_mw": [0.0, 0.0], "regulation_mw": [76.58, 22.9999999]})
    assert schedule_bids(periods(2), schedule, reserve_decimals=1)["mw"].tolist() == [76.5, 23.0]  # 22.9999999 is solver noise


@pytest.mark.parametrize("headroom", [True, False])
def test_reserves_can_be_planned_around_given_energy(headroom):
    # The battery starts at 50 MWh and stays there. Regulation pays most, so it gets all 100 MW, or with
    # headroom, what SOC can back: 45 usable MWh x 0.85 / 0.5 h = 76.5 MW. Nothing is left for contingency.
    prices = prices_table(energy=[500.0], contingency=12.0, regulation=16.0)
    plan = best_schedule(prices, "all_on_discharge", headroom, energy_mw=[0.0]).iloc[0]
    assert plan["energy_mw"] == 0.0
    assert plan["regulation_mw"] == pytest.approx(76.5 if headroom else 100.0)
    assert plan["contingency_mw"] == pytest.approx(0.0)


def test_primary_needs_soc_in_the_first_10_minutes_of_charging():
    # Selling 76.5 MW takes 45 MWh and empties the battery to 5 MWh. Charging 20 MW then takes it to 15 MWh,
    # but after 10 min it has only 5 + 10 / 3 = 8.33 MWh. The 3.33 above the limit back
    # 3.33 x 0.85 / (10 / 60 h) = 17 MW of primary. The 10 at the end would back 51 MW.
    prices = prices_table(energy=[500.0, 100.0], primary=3.0)
    plan = best_schedule(prices, "all_on_discharge", headroom=True, energy_mw=[76.5, -20.0])
    assert plan["primary_mw"].tolist() == pytest.approx([0.0, 17.0])


def test_best_schedule_rounds_energy_to_6_decimals():
    # So our bids don't depend on the solver's last digits, which could differ on EMA's computer. Here it
    # buys just enough to sell 100 MW next: selling 50 MWh takes 50 / 0.922 = 54.23 MWh, 9.23 more than the
    # 45 usable, which takes 9.23 / (0.922 x 0.5 h) = 20.0283528... MW.
    energy = best_schedule(prices_table(energy=[10.0, 500.0]), "even", headroom=False)["energy_mw"]
    assert energy.tolist() == [-20.028353, 100.0]


def test_bids_at_6_decimals_never_exceed_100_mw():
    # Regression test: rounding every MW from the LP to 6 decimals, reserves included, pushed one of
    # these periods to 100.000001 MW. validate_bids allows 0.000001 MW for float noise, so check the total.
    prices = prices_table(energy=[274.0, 323.0, 189.0, 319.0, 518.0, 145.0, 389.0],
                          primary=[11.0, 13.0, 25.0, 2.0, 11.0, 1.0, 2.0],
                          contingency=[6.0, 29.0, 28.0, 4.0, 27.0, 6.0, 9.0],
                          regulation=[15.0, 10.0, 36.0, 27.0, 18.0, 39.0, 13.0])
    rules = Rules(reserve_decimals=6, reserve_headroom=True)
    bids = schedule_bids(prices["period_sgt"], best_schedule(prices, "even", rules=rules), rules=rules)
    assert bids["mw"].abs().groupby(bids["period_sgt"]).sum().max() <= 100.0 + 1e-9
