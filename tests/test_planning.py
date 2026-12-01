import pytest
from helpers import periods, prices_table

from src.backtest import evaluate
from src.planning import best_schedule, schedule_bids


def test_a_plan_that_charges_and_discharges_at_once_is_refused():
    # Charging 90 MW for 0.5 h fills the battery. After that, it can still use energy by charging 1 MW and
    # discharging 0.85 MW at once, which leaves SOC the same. That uses only 0.15 MW, but takes up 1.85 MW
    # that could earn $10 as regulation. So it only pays below -$10 x 1.85 / 0.15 = -$123.33.
    energy_mw, _ = best_schedule(prices_table(energy=[-123.0], regulation=10.0), "all_on_discharge")
    assert energy_mw.tolist() == [-90.0]
    with pytest.raises(ValueError, match="in the same period"):
        best_schedule(prices_table(energy=[-124.0], regulation=10.0), "all_on_discharge")


def test_schedule_bids_always_clear_and_use_all_100_mw():
    prices = prices_table(energy=[2000.0, 100.0, 0.01], contingency=0.01, regulation=0.01)
    bids = schedule_bids(periods(3), [-40.0, 0.0, 30.0], ["Regulation", "Contingency Reserve", "Regulation"])
    results = evaluate(bids, prices)  # evaluate() also checks the bids against the offer rules
    assert results["energy_mw"].tolist() == [-40.0, 0.0, 30.0]
    assert results["regulation_mw"].tolist() == [60.0, 0.0, 70.0]
    assert results["contingency_mw"].tolist() == [0.0, 100.0, 0.0]
