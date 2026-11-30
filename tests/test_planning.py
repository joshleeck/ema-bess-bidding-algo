from helpers import periods, prices_table

from src.backtest import evaluate
from src.planning import schedule_bids


def test_schedule_bids_always_clear_and_use_all_100_mw():
    prices = prices_table(energy=[2000.0, 100.0, 0.01], contingency=0.01, regulation=0.01)
    bids = schedule_bids(periods(3), [-40.0, 0.0, 30.0], ["Regulation", "Contingency Reserve", "Regulation"])
    results = evaluate(bids, prices)  # evaluate() also checks the bids against the offer rules
    assert results["energy_mw"].tolist() == [-40.0, 0.0, 30.0]
    assert results["regulation_mw"].tolist() == [60.0, 0.0, 70.0]
    assert results["contingency_mw"].tolist() == [0.0, 100.0, 0.0]
